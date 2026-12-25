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
import subprocess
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
    except (urllib.error.URLError, OSError, ValueError) as error:
        # Only a failure to read the archive (network, file, JSON) means "no entry"; a malformed record raises.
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


# ---------------------------------------------------------------- the ForShor-Rust catalogue overlay
#: A ForShor-Rust `board: "full"` design names its PhaseProduct entry (`phaseProductEntry`), and the pinned binary binds the
#: design to that entry's request, adder, leaf and primitive (`bound_parent`). It looks the entry up in the catalogue it was
#: built with, then in a `--catalog` overlay: an entry published after the binary was built is in neither, and the binary
#: answers `unknown_head` for a design that names it. `catalog` writes the overlay row for the fetched entry, from its
#: archived ForShor-Rust verification (the request and declarations it was verified with, and its PhaseProduct price), so
#: the binary binds the design to it exactly as to a built-in entry: a design with a different request, adder, leaf or
#: primitive is still refused (`pp_input_policy`), and the publisher still decides its input rules from the archive.
#: An entry the binary already holds gets no row (an overlay that shadows a built-in entry is refused by the binary).
CATALOG_QUALIFICATION = "submission-results archive (pp_entry catalog)"


def catalog_row(policy_id: str, verification: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """The overlay row for a PhaseProduct-board entry verified by ForShor-Rust, or None for any other record."""
    if not (HEAD.fullmatch(policy_id) and isinstance(verification, dict) and verification.get("route") == "rust_v2"):
        return None
    sub = verification.get("canonicalSubmission")
    bill = (verification.get("bills") or {}).get("pp/1e-2")
    if not (isinstance(sub, dict) and sub.get("board") in ("pp", "full") and isinstance(sub.get("request"), dict)
            and sub["request"].get("mode") == "PhaseProduct" and isinstance(bill, dict) and "pp" in (verification.get("boards") or [])):
        return None
    request = sub["request"]
    submitted = {k: v for k, v in (sub.get("submitted") or {}).items() if k in ("submitted_phase_leaf", "submitted_primitive")}
    return {"id": policy_id, "route": "tree" if "tree" in request else "band", "digest": str(verification.get("digest", "")),
            "methods": {"adder": "sliced" if request.get("sliced_add") is True else "plain"}, "qualification": CATALOG_QUALIFICATION,
            "request": request, "submitted": submitted, "prices": {"pp": {"Q": bill.get("Q"), "T": bill.get("T")}}}


def _head_lookup(binary: Path, policy_id: str, catalog: Optional[Path] = None) -> Optional[Dict[str, Any]]:
    """The binary's answer to `{"board": "pp", "head": id}` (with `catalog` as its overlay), or None if it gave none."""
    cmd = [str(binary), "--clean", "--envelope-v2", *(["--catalog", str(catalog)] if catalog else [])]
    try:
        proc = subprocess.run(cmd, input=json.dumps({"board": "pp", "head": policy_id}).encode(), capture_output=True, timeout=60)
        answer = json.loads(proc.stdout.decode().splitlines()[0]) if proc.returncode == 0 and proc.stdout.strip() else None
    except (OSError, subprocess.SubprocessError, ValueError, IndexError):
        return None
    return answer if isinstance(answer, dict) else None


def _require_record(verification: Any, where: Path) -> None:
    """An archived verification that parses but is not a JSON object is a defect: it raises instead of reading as an
    entry with no overlay (which would price the design without its PhaseProduct entry)."""
    if not isinstance(verification, dict):
        raise TypeError(f"{where}: an archived verification record is a JSON object, not {type(verification).__name__}")


def write_catalog(entry_dir: Path, binary: Path, out: Path) -> Optional[Path]:
    """Write the overlay for the entry fetched into `entry_dir` (`fetch`) at `out`; return `out`, or None when the binary
    needs none (no entry, an entry it already holds, or one this route did not verify) or would not take it."""
    try:
        lookup = json.loads((entry_dir / "lookup.json").read_text())
        if not (isinstance(lookup, dict) and lookup.get("found") is True):
            return None
        verification = json.loads((entry_dir / "verification.json").read_text())
    except (OSError, ValueError):
        return None
    _require_record(verification, entry_dir / "verification.json")
    return write_catalog_for(str(lookup.get("id", "")), verification, binary, out)


def write_catalog_for(policy_id: str, verification: Dict[str, Any], binary: Path, out: Path) -> Optional[Path]:
    """`write_catalog` for an entry's id and archived verification record."""
    row = catalog_row(policy_id, verification)
    if row is None:
        return None
    bare = _head_lookup(binary, policy_id)
    if not (isinstance(bare, dict) and (bare.get("refusal") or {}).get("reason") == "unknown_head"):
        return None                     # built in (or the binary did not answer): the overlay is not needed
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps([row], sort_keys=True) + "\n")
    held = _head_lookup(binary, policy_id, out)
    if not (isinstance(held, dict) and held.get("ok") is True):
        out.unlink(missing_ok=True)
        return None
    return out


def archive_catalog(archive: Path, source: str, binary: Path, out: Path, *, is_json: bool = True) -> Optional[Path]:
    """The overlay for the entry `source` names, read from a checkout of the `submission-results` branch (the publish job's)."""
    declared = declared_entry_from_source(source, is_json=is_json)
    if declared is None:
        return None
    try:
        verification = json.loads((archive / ENTRY_DIR / declared / "verification.json").read_text())
    except (OSError, ValueError):
        return None
    _require_record(verification, archive / ENTRY_DIR / declared / "verification.json")
    return write_catalog_for(declared, verification, binary, out)


def catalog_for_source(source: str, binary: Path, out_dir: Path, *, is_json: bool, fetch: Optional[Fetch] = None,
                       existing: Optional[Path] = None) -> Optional[Path]:
    """The `--catalog` overlay the verifier needs for exactly the entry `source` names (the file being verified, in
    either format), or None when it needs none. A caller's overlay (`existing`, e.g. one an earlier CI step wrote) is kept
    when it already holds that entry's row; otherwise the entry is fetched from the archive and its row written under
    `out_dir`. A failure to read (network, file, JSON, the binary not answering) means no overlay, and the binary runs
    exactly as without one; a programming error or a malformed record raises (it would otherwise be read as "no entry")."""
    try:
        declared = declared_entry_from_source(source, is_json=is_json)
        if declared is None:
            return None
        if existing is not None:
            try:
                rows = json.loads(Path(existing).read_text())
            except (OSError, ValueError):
                rows = None
            if isinstance(rows, list) and any(isinstance(r, dict) and r.get("id") == declared for r in rows):
                return Path(existing)
        bundle = Path(out_dir) / "pp-entry"
        if fetch_entry(source, bundle, fetch or github_fetch(os.environ.get("GH_TOKEN")), is_json=is_json) is None:
            return None
        return write_catalog(bundle, Path(binary), Path(out_dir) / "pp-entry-catalog.json")
    except (urllib.error.URLError, OSError, ValueError, subprocess.SubprocessError) as error:
        print(f"pp_entry: no catalog overlay ({type(error).__name__}: {error})", file=sys.stderr)
        return None


def main(argv: Optional[list] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = parser.add_subparsers(dest="command", required=True)
    fetch = sub.add_parser("fetch", help="copy the named PhaseProduct entry's archived files into --out")
    fetch.add_argument("--source", type=Path, required=True, help="the submitted Policy.lean")
    fetch.add_argument("--out", type=Path, required=True)
    fetch.add_argument("--repository", default=REPOSITORY)
    fetch.add_argument("--ref", default=BRANCH)
    catalog = sub.add_parser("catalog", help="write the ForShor-Rust --catalog overlay for the fetched entry, when the binary needs one")
    catalog.add_argument("--entry", type=Path, required=True, help="the directory `fetch` wrote")
    catalog.add_argument("--binary", type=Path, required=True, help="the pinned forshor binary")
    catalog.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)
    if args.command == "catalog":
        written = write_catalog(args.entry, args.binary, args.out)
        print(f"pp_entry: catalog overlay {'written to ' + str(written) if written else 'not needed'}")
        if written and os.environ.get("GITHUB_ENV"):
            with open(os.environ["GITHUB_ENV"], "a", encoding="utf-8") as env:
                env.write(f"FORSHOR_RUST_CATALOG={written}\n")
        return 0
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
