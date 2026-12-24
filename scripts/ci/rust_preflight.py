"""Ask the publisher whether it would accept a verified ForShor-Rust policy BEFORE anything is archived.

`intake_rust.publish_from` reads the publisher's state and prices the request before its append-only archive write, but some rules
need the ledger itself (a compose design's PhaseProduct-board input must be the same policy; duplicate and
variant keys; ...): only the publisher can decide them, and before this check it did so after the archive write, so a refused
submission stayed archived and counted as a prior submission. Here the same `publish_from` runs once with a scratch copy of the
archive index (nothing committed or pushed) and sends the finished request to the publisher's read-only `POST /v2/check`, which runs
every check `/v2/publish` runs and writes nothing. A refusal there ends the publication with nothing archived; anything else (an
older publisher without the route, a transport failure, an intake verdict the real run will give again) leaves the decision to the
real run. The real run then re-checks everything against the then-current ledger.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

REPO = Path(__file__).resolve().parents[2]
for sub in ("evaluation/rust_v2", "evaluation", "scripts/ci"):
    if str(REPO / sub) not in sys.path:
        sys.path.insert(0, str(REPO / sub))


#: `"experiment": true` prices a full-board design against a stand-in PhaseProduct entry, for local runs only: it has no
#: published input, so it is refused here, by name, before anything is archived.
EXPERIMENT = ('experiment_not_publishable: "experiment": true prices the design against a stand-in PhaseProduct entry and is for '
              'local runs only; replace it with "phaseProductEntry": "<40 lowercase hex>", the id of the published PhaseProduct-board '
              'entry whose policy the design repeats, and submit again')


def archive_view(archive: Path, head_sha: str) -> Tuple[List[str], str]:
    """The accepted ids and revision of the trusted archive checkout as it is (the publish job checked it out just now), with this
    submission among the ids, as they will be once the real run has archived it."""
    from archive_policy import policy_ids
    index = json.loads((archive / "leaderboard/results.json").read_text())
    revision = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=archive, text=True).strip()
    return sorted({p["policy_id"] for p in index["policies"]} | set(policy_ids(archive)) | {head_sha}), revision


def scratch_archive(archive: Path, head_sha: str, into: Path) -> Path:
    """A throwaway copy of what the archive write reads: the policy index and this head's folder, if it is already there."""
    from archive_policy import DIR, INDEX_PATH
    target = into / "archive"
    (target / INDEX_PATH).parent.mkdir(parents=True, exist_ok=True)
    if (archive / INDEX_PATH).exists():
        shutil.copyfile(archive / INDEX_PATH, target / INDEX_PATH)
    if (archive / DIR / head_sha).is_dir():
        shutil.copytree(archive / DIR / head_sha, target / DIR / head_sha)
    return target


def preflight(metadata: Dict[str, Any], url: str, token: str, *, verification: Path, archive: Path, binary: Path,
              send: Optional[Callable[[Dict[str, Any]], Dict[str, Any]]] = None,
              fetch_state: Optional[Callable[[], Dict[str, Any]]] = None) -> Optional[str]:
    """The publisher's refusal reason, or None when it would accept (or cannot say)."""
    record = json.loads(verification.read_text())
    if (record.get("canonicalSubmission") or {}).get("experiment") is True:
        return EXPERIMENT
    import intake_rust
    from publish import PublisherRejected, request_json
    base = url.rstrip("/")
    send = send or (lambda payload: request_json(base + "/v2/check", token, payload))
    fetch_state = fetch_state or (lambda: request_json(base + "/v2/state", token))
    with tempfile.TemporaryDirectory(prefix="rust-preflight-") as tmp:
        work = Path(tmp)
        try:
            intake_rust.publish_from(
                verification_path=verification, binary=binary, login=metadata["githubLogin"], pull=int(metadata["pullRequest"]),
                head_sha=metadata["headSha"], run_id=str(metadata["runId"]),
                archive_checkout=scratch_archive(archive, metadata["headSha"], work), out_path=work / "check-result.json",
                fetch_state=fetch_state, send_request=send, local_archive_only=True, refresh_archive_fn=lambda: archive_view(archive, metadata["headSha"]))
        except PublisherRejected as error:
            if error.code == 404:   # a publisher without the check route: the real run decides, as before
                print("rust_preflight: the publisher has no /v2/check; publishing without the pre-archive check", file=sys.stderr)
                return None
            return error.reason or str(error)
        except Exception as error:  # noqa: BLE001 -- not a publisher verdict: the real run decides (and reports) it
            print(f"rust_preflight: no verdict ({type(error).__name__}); the publishing run decides", file=sys.stderr)
            return None
    return None
