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
        reverify = metadata.get("reverify") is True
        if not head_is_current(metadata):
            return superseded()
        # Ask the publisher first, so a request it refuses is refused with nothing archived (see rust_preflight.py).
        from rust_preflight import preflight_outcome
        outcome = preflight_outcome(metadata, url, os.environ["PUBLISHER_TOKEN"], verification=Path("artifacts/verification.json").resolve(),
                                    archive=Path("archive").resolve(), binary=Path(os.environ["FORSHOR_RUST_BIN"]), reverify=reverify)
        if outcome is not None:
            if outcome["kind"] == "verdict":
                Path("publication-result.json").write_text(json.dumps({"refused": True, "stage": "publisher", "reason": outcome["reason"]}))
                print(f"Rejected before archiving: {outcome['reason']}", file=sys.stderr)
            else:
                # Not a verdict: nothing is archived and the submission stays recoverable (a waiting design resumes by itself once its
                # entry is published, pr_publication.js `resumeWaiting`; anything else is re-run by a maintainer).
                deferred = {"failed": True, "stage": "publisher", "deferred": "dependency" if outcome["kind"] == "dependency" else "contract",
                            "error": outcome["reason"]}
                if outcome.get("waitsFor"):
                    deferred["waitsFor"] = outcome["waitsFor"]
                Path("publication-result.json").write_text(json.dumps(deferred))
                print(f"Could not complete before archiving (not a verdict): {outcome['reason']}", file=sys.stderr)
            return 1
        if not head_is_current(metadata):
            return superseded()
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
        if reverify:
            command.append("--reverify")
        # intake_rust re-reads the pull request's head right before its archive write and before each send (G24, `head_is_current`).
        command.extend(["--head-check-pull", str(metadata["pullRequest"])])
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


def head_is_current(metadata, fetch=None) -> bool:
    """Whether the pull request's head is still the verified commit (a push after `inspect` must not publish the old head). Only a moved
    head is False: any failure to read it is left to the next check (the publisher's own idempotence keys stay the backstop)."""
    head = pull_head(metadata["pullRequest"], fetch=fetch)
    return head is None or head == metadata["headSha"]


def pull_head(pull, fetch=None):
    """The pull request's current head commit from GitHub, or None when it cannot be read."""
    import urllib.request
    token = os.environ.get("GH_TOKEN")
    if fetch is None:
        if not token:
            return None

        def fetch(url):
            request = urllib.request.Request(url, headers={"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json"})
            with urllib.request.urlopen(request, timeout=30) as response:
                return json.load(response)
    try:
        head = fetch(f"https://api.github.com/repos/zapatacomputing/forshor-submissions/pulls/{int(pull)}")["head"]["sha"]
    except Exception:  # noqa: BLE001
        return None
    return head if isinstance(head, str) and re.fullmatch(r"[a-f0-9]{40}", head) else None


def superseded() -> int:
    Path("publication-result.json").write_text(json.dumps({"failed": True, "superseded": True, "stage": "superseded",
                                                           "error": "the pull request has a newer commit; this older result is not published"}))
    print("Superseded: the pull request has a newer commit; not publishing the older one", file=sys.stderr)
    return 1


def rust_entry_catalog(verification_path, archive, out):
    """The `--catalog` overlay for the PhaseProduct entry a ForShor-Rust verification names (`pp_entry.archive_catalog`), or None."""
    binary = os.environ.get("FORSHOR_RUST_BIN")
    try:
        record = json.loads(Path(verification_path).read_text())
    except (OSError, ValueError):
        return None
    # A record that parses but is not an object is a defect, not "no entry": pricing without the entry would publish a
    # different design, so it surfaces instead of being read as no catalogue.
    if not isinstance(record, dict):
        raise TypeError(f"{verification_path}: a verification record is a JSON object, not {type(record).__name__}")
    source, is_json = record.get("sourceText"), record.get("sourceFormat") != "Policy.lean"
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
