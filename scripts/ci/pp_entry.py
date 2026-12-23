"""Fetch the PhaseProduct-board entry an order-finding submission names, for the verifier to reuse.

An order-finding submission declares the PhaseProduct-board entry it takes as its input,
`def phaseProductEntry : String := "<40 hex>"` (`policy_source.declared_pp_entry`). This tool reads that id from the
submitted file (lexically; nothing is run) and copies the entry's archived files from the `submission-results` branch
into `--out`, in the layout `evaluation/export_v2/pp_input.py` reads:

    lookup.json         {"schema": "forshor.pp-entry-lookup/v1", "id", "found", "archiveCommit"}
    entry.json          the entry of `leaderboard/policy-submissions.json`          (found only)
    verification.json   `results/policy-submissions/<id>/verification.json`          (found only)
    policy.json         `results/policy-submissions/<id>/policy.json`                (found only)

It never fails the job: a file that names no entry, or one the source gate refuses, writes nothing, and a fetch that
fails writes nothing either (the verifier then runs the mirror as it always has, and the publish job still decides the
rule from the archive itself). It only reads public data; `GH_TOKEN`, when set, raises the API rate limit.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Callable, Dict, Optional

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parents[1]), str(HERE)]

import policy_source  # noqa: E402

LOOKUP_SCHEMA = "forshor.pp-entry-lookup/v1"
REPOSITORY = "zapatacomputing/forshor-submissions"
BRANCH = "submission-results"
INDEX_PATH = "leaderboard/policy-submissions.json"
ENTRY_DIR = "results/policy-submissions"
HEAD = re.compile(r"[0-9a-f]{40}")

Fetch = Callable[[str, bool], bytes]     # (url, raw file contents?) -> body


def github_fetch(token: Optional[str]) -> Fetch:
    def fetch(url: str, raw: bool) -> bytes:
        request = urllib.request.Request(url, headers={"Accept": "application/vnd.github.raw+json" if raw else "application/vnd.github+json",
                                                       "X-GitHub-Api-Version": "2022-11-28",
                                                       **({"Authorization": f"Bearer {token}"} if token else {})})
        with urllib.request.urlopen(request, timeout=30) as response:
            return response.read()
    return fetch


def declared_entry_from_source(source: str, *, is_json: bool = False) -> Optional[str]:
    """Read `phaseProductEntry` from either `Submission/policy.json` or `Policy.lean`."""
    if is_json:
        try:
            doc = json.loads(source)
        except ValueError as error:
            print(f"pp_entry: JSON source could not be parsed, nothing fetched: {error}", file=sys.stderr)
            return None
        if not isinstance(doc, dict) or "phaseProductEntry" not in doc:
            return None
        val = doc.get("phaseProductEntry")
        if isinstance(val, str) and HEAD.fullmatch(val):
            return val
        print(f"pp_entry: invalid JSON phaseProductEntry {val!r}, nothing fetched", file=sys.stderr)
        return None
    try:
        return policy_source.declared_pp_entry(source)
    except ValueError as error:
        print(f"pp_entry: the declaration is refused by the source gate, nothing fetched: {error}", file=sys.stderr)
        return None


def fetch_entry(source: str, out: Path, fetch: Fetch, repository: str = REPOSITORY, ref: str = BRANCH, *, is_json: bool = False) -> Optional[Dict[str, Any]]:
    """Write the bundle for the entry `source` names into `out`; return the lookup, or None when nothing was written."""
    declared = declared_entry_from_source(source, is_json=is_json)
    if declared is None:
        return None
    api = f"https://api.github.com/repos/{repository}"

    def read(path: str, commit: str) -> bytes:
        return fetch(f"{api}/contents/{path}?ref={commit}", True)

    try:
        commit = json.loads(fetch(f"{api}/commits/{ref}", False).decode()).get("sha")
        if not (isinstance(commit, str) and HEAD.fullmatch(commit)):
            print("pp_entry: the archive branch has no commit id; the verifier runs without the entry", file=sys.stderr)
            return None
        # Every file at the commit read first, not at the branch, which an archive push may move between two reads.
        index = json.loads(read(INDEX_PATH, commit).decode())
        entry = next((p for p in index.get("policies", []) if p.get("policy_id") == declared), None)
        files = {}
        if entry is not None:
            for name in ("verification", "policy"):
                files[name] = json.loads(read(f"{ENTRY_DIR}/{declared}/{name}.json", commit).decode())
    except (urllib.error.URLError, OSError, ValueError, AttributeError) as error:
        print(f"pp_entry: could not read the archive ({type(error).__name__}: {error}); the verifier runs without the entry",
              file=sys.stderr)
        return None
    out.mkdir(parents=True, exist_ok=True)
    lookup = {"schema": LOOKUP_SCHEMA, "id": declared, "found": entry is not None, "archiveCommit": commit}
    if entry is not None:
        (out / "entry.json").write_text(json.dumps(entry, indent=1) + "\n")
        for name, doc in files.items():
            (out / f"{name}.json").write_text(json.dumps(doc, indent=1) + "\n")
    (out / "lookup.json").write_text(json.dumps(lookup, indent=1) + "\n")     # last: its presence means the bundle is complete
    return lookup


def main(argv: Optional[list] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = parser.add_subparsers(dest="command", required=True)
    fetch = sub.add_parser("fetch", help="copy the named PhaseProduct entry's archived files into --out")
    fetch.add_argument("--source", type=Path, required=True, help="the submitted Policy.lean")
    fetch.add_argument("--out", type=Path, required=True)
    fetch.add_argument("--repository", default=REPOSITORY)
    fetch.add_argument("--ref", default=BRANCH)
    args = parser.parse_args(argv)
    try:
        source = args.source.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as error:
        print(f"pp_entry: {args.source} could not be read: {error}", file=sys.stderr)
        return 0
    lookup = fetch_entry(
        source,
        args.out,
        github_fetch(os.environ.get("GH_TOKEN")),
        args.repository,
        args.ref,
        is_json=args.source.suffix == ".json",
    )
    if lookup is not None:
        print(f"pp_entry: {lookup['id'][:12]} {'found' if lookup['found'] else 'NOT found'} on {args.ref} @ {lookup['archiveCommit'][:12]}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
