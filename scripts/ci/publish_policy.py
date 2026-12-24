"""Trusted v2 publishing entrypoint; source identity comes from publication.js."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import re
import subprocess
import sys

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "evaluation"))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--rust", action="store_true", help="Publish a verified ForShor-Rust policy (rust-policy)")
    args = parser.parse_args()
    from publish import request_json
    from publish_v2 import already_published
    metadata = json.loads(Path("evaluation-metadata.json").read_text())
    kind = metadata.get("kind")
    if kind not in ("policy", "rust-policy"):
        raise ValueError("Missing trusted policy publication metadata")
    url = os.environ["PUBLISHER_URL"].rstrip("/")
    if args.check:
        state = request_json(url + "/v2/state", os.environ["PUBLISHER_TOKEN"])
        metadata["epoch"] = state["epoch"]
        Path("evaluation-metadata.json").write_text(json.dumps(metadata))
        done = already_published(state, metadata)
        with open(os.environ["GITHUB_OUTPUT"], "a") as output:
            output.write(f"complete={'true' if done else 'false'}\n")
        if done:
            Path("publication-result.json").write_text(json.dumps({"schema": "forshor.publication/v2", "kind": kind,
                "alreadyPublished": True, "evaluationKey": metadata["evaluationKey"], "policy": {
                    "headSha": metadata["headSha"], "login": metadata["githubLogin"], "pull": metadata["pullRequest"],
                    "digest": metadata["policyDigest"]}}))
        return 0
    if args.rust or kind == "rust-policy":
        # Ask the publisher first, so a request it refuses is refused with nothing archived (see rust_preflight.py).
        from rust_preflight import preflight
        reason = preflight(metadata, url, os.environ["PUBLISHER_TOKEN"], verification=Path("artifacts/verification.json").resolve(),
                           archive=Path("archive").resolve(), binary=Path(os.environ["FORSHOR_RUST_BIN"]))
        if reason is not None:
            Path("publication-result.json").write_text(json.dumps({"refused": True, "stage": "publisher", "reason": reason}))
            print(f"Rejected before archiving: {reason}", file=sys.stderr)
            return 1
        command = [
            sys.executable, "-B", str(REPO / "evaluation/rust_v2/intake_rust.py"),
            "--publish-from", "artifacts/verification.json",
            "--login", metadata["githubLogin"],
            "--pull", str(metadata["pullRequest"]),
            "--head-sha", metadata["headSha"],
            "--run-id", metadata["runId"],
            "--publisher-url", url,
            "--archive", "archive",
            "--workdir", "policy-publication-work",
            "--out", "publication-result.json",
            "--sidecar-out", "publication-sidecar.json",
        ]
        # The cold re-verify runs the binary again: a design that names a PhaseProduct entry published after the binary
        # was built needs that entry's catalogue row here too, from the archive this job publishes to (as the verify job).
        catalog = rust_entry_catalog(Path("artifacts/verification.json"), Path("archive"), Path("pp-entry-catalog.json"))
        if catalog is not None:
            command.extend(["--catalog", str(catalog)])
        code = subprocess.run(command, cwd=REPO).returncode
        surface_publisher_rejection(Path("publication-result.json"))
        return code
    # `--trusted-origin` is where the trusted workflow supplies the origin the receipt cannot supply for itself: the
    # publisher re-derives this checkout's verification identity and re-fetches the artifact the receipt's
    # ciVerification stamp names, and the COMPARISON is what authorises. It is unconditional because it is inert for
    # every ordinary submission -- only a receipt carrying a qualified readout reaches the check at all -- and because
    # the alternative, deciding here whether the receipt is measured, would be trusting the receipt to say so.
    command = [os.environ["ENGINE_PYTHON"], str(REPO / "evaluation/intake_v2.py"),
               "--publish-from", "artifacts/verification.json", "--login", metadata["githubLogin"],
               "--pull", str(metadata["pullRequest"]), "--head-sha", metadata["headSha"], "--run-id", metadata["runId"],
               "--trusted-origin",
               "--publisher-url", url, "--archive", "archive", "--workdir", "policy-publication-work", "--out", "publication-result.json"]
    if metadata.get("organizerBaseline"):
        command.extend(["--organizer-baseline", metadata["organizerBaseline"]])
    code = subprocess.run(command, cwd=REPO).returncode
    surface_publisher_rejection(Path("publication-result.json"))
    return code


def rust_entry_catalog(verification_path, archive, out):
    """The `--catalog` overlay for the PhaseProduct entry a ForShor-Rust verification names (`pp_entry.archive_catalog`), or None."""
    binary = os.environ.get("FORSHOR_RUST_BIN")
    try:
        record = json.loads(Path(verification_path).read_text())
        source, is_json = record.get("sourceText"), record.get("sourceFormat") != "Policy.lean"
    except (OSError, ValueError, AttributeError):
        return None
    if not (binary and isinstance(source, str)):
        return None
    sys.path.insert(0, str(REPO / "scripts" / "ci"))
    import pp_entry
    return pp_entry.archive_catalog(Path(archive), source, Path(binary), Path(out), is_json=is_json)


#: What `intake_v2.py` writes when the publisher rejects the request: its `failed` result carries the exception's class and message,
#: and `publish.PublisherRejected` puts the publisher's typed reason after the status. The pull request notice shows a refusal's
#: reason but only a generic "did not finish" for a failure, and a rejection is not a failure to retry.
REJECTED = re.compile(r"^PublisherRejected: Publisher rejected the request: HTTP 4\d\d: (?P<reason>.+)$", re.S)


def surface_publisher_rejection(path):
    """Rewrite a publisher rejection that carries a reason as a refusal at stage `publisher`; leave every other result alone."""
    try:
        result = json.loads(path.read_text())
    except (OSError, ValueError):
        return
    match = REJECTED.match(result.get("error", "")) if isinstance(result, dict) and result.get("failed") is True else None
    if match:
        path.write_text(json.dumps({"refused": True, "stage": "publisher", "reason": match["reason"].strip()}))


if __name__ == "__main__":
    raise SystemExit(main())
