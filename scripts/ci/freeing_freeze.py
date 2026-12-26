"""Freeze manifest of the fingerprinted overlays (rule-freeing workstream WS-V, stage S0). Standard library only.

WHY. Every priced panel carries `ruleSha256`, the sha256 of the BYTES of the overlay that priced it
(`rule_fingerprint()`), and the composites carry their components' (`componentRules`). The site pins the readout pair as a
literal. So an in-place edit of one of these files, a comment included, rotates published fingerprints and cannot be told
apart from a price change. The rule-freeing change set therefore adds new modules and forks only: the old module is the
byte-for-byte oracle (DOSSIER.md, "Hard rules").

WHAT IS FROZEN (policy of each path, `MODULES`; the manifest `freeing_data/freeze_manifest.json` holds the bytes' sha256 at
the base commit 3fb02c0):

  frozen          any byte change fails: the 14 fingerprinted modules except the three below, the five files that are hashed
                  INSIDE a fingerprint (hybrid_census, phase_rounds, cma_leaf, phase_leaf, data/board_instance.json), and
                  the trees evaluation/engine/** and TableGeneration/** (an edit there is an epoch migration, not a change), except
                  the two files a submission carries by design (`EXEMPT`: TableGeneration/Submission/Policy.lean and summary.tex).
  pin-literal     readout_overlay.py and primitive_overlay.py: only the 40-hex literal of `VERIFIER_PIN = "..."` may change
                  (the repin tool at the pin move). Compared by the sha256 of the file with that literal blanked.
  registered-edit fallback_overlay.py: one edit is allowed, and only if its resulting sha256 is registered in
                  `freeing_data/registered_edits.json` BEFORE the edit is made.

`rule_inputs` below states, from the code, which bytes each `rule_fingerprint()` hashes; `test_freeing_freeze` compares that
statement with the real functions, so a fingerprinted file missing from this manifest fails the test.

    python scripts/ci/freeing_freeze.py record      # rewrite the manifest from the working tree (base commit only)
    python scripts/ci/freeing_freeze.py check       # exit 1 on any forbidden change
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
DATA = HERE / "freeing_data"
MANIFEST = DATA / "freeze_manifest.json"
REGISTERED = DATA / "registered_edits.json"
BASE_COMMIT = "3fb02c0d255366a9273272b5ef5e7778fa993aad"
SCHEMA = "freeing.freeze-manifest/v1"
EXPORT = "evaluation/export_v2/"

FROZEN, PIN_LITERAL, REGISTERED_EDIT = "frozen", "pin-literal", "registered-edit"
#: path -> policy. The 14 fingerprinted modules (lane J, row F), then the files hashed inside a fingerprint.
MODULES = {
    EXPORT + "readout_overlay.py": PIN_LITERAL,
    EXPORT + "primitive_overlay.py": PIN_LITERAL,
    EXPORT + "fallback_overlay.py": REGISTERED_EDIT,
    EXPORT + "readout_qft_overlay.py": FROZEN,
    EXPORT + "qft_overlay.py": FROZEN,
    EXPORT + "comparator_overlay.py": FROZEN,
    EXPORT + "aqft_overlay.py": FROZEN,
    EXPORT + "full_leaf_overlay.py": FROZEN,
    EXPORT + "full_board_primitive.py": FROZEN,
    EXPORT + "phase_overlay.py": FROZEN,
    EXPORT + "leaf_census.py": FROZEN,
    EXPORT + "pp_cma.py": FROZEN,
    EXPORT + "pp_leaf_overlay.py": FROZEN,
    EXPORT + "sliced_add_overlay.py": FROZEN,
    # hashed inside a fingerprint above
    EXPORT + "hybrid_census.py": FROZEN,        # comparator `componentRules.census`
    EXPORT + "phase_rounds.py": FROZEN,         # phase_overlay
    EXPORT + "cma_leaf.py": FROZEN,             # phase_overlay
    EXPORT + "phase_leaf.py": FROZEN,           # pp_leaf_overlay
    EXPORT + "data/board_instance.json": FROZEN,  # leaf_census
    # byte-hashed and STAMPED into published or verified output without a `rule_fingerprint` (found by the S0 review)
    EXPORT + "sampled_fallback.py": FROZEN,     # `pricer_fingerprint()` is `priced_by.sha256` of the sampled-fallback price
    EXPORT + "step2_sampled_contract.json": FROZEN,  # `contract_digest` is stamped into sampled-fallback prices
    EXPORT + "data/synthesis/pin.json": FROZEN,      # the pinned synthesis table the direct-synthesis price reads
    EXPORT + "data/synthesis/table-v1.json": FROZEN,
    EXPORT + "canon.py": FROZEN,                # canonical JSON: policy digests, row ids and the epoch id are hashes of its output
    "evaluation/tree_route/lean_modules.py": FROZEN,   # generated Lean text whose sha256 is stamped (widthsModuleSha256, full.sha256)
    EXPORT + "b2_prep_driver.py": FROZEN,       # `provenance.driverSha256`, re-checked against archived receipts (b2_preparation)
}
#: Frozen files that are not one of the 14 fingerprinted modules: hashed inside a fingerprint or stamped into output.
NOT_FINGERPRINTED = {EXPORT + n for n in ("hybrid_census.py", "phase_rounds.py", "cma_leaf.py", "phase_leaf.py", "data/board_instance.json",
                                          "sampled_fallback.py", "b2_prep_driver.py", "step2_sampled_contract.json",
                                          "data/synthesis/pin.json", "data/synthesis/table-v1.json", "canon.py")} \
    | {"evaluation/tree_route/lean_modules.py"}
#: The 14 modules with a `rule_fingerprint()`.
FINGERPRINTED = tuple(m for m in MODULES if m not in NOT_FINGERPRINTED)
#: Trees under the epoch lock: an edit is an epoch migration (flag it, do not make it).
TREES = ("evaluation/engine", "TableGeneration")
#: Files inside a locked tree that a submission carries by design: the submitted policy is the one input of a verification run,
#: not an input of the epoch, and the optional summary (`summary.tex`, published verbatim beside the policy) is the submitter's own
#: write-up. Left out of the tree digest and of the git cross-check, so a submission pull request (which edits or adds exactly
#: these files) does not read as an epoch migration. Every other file under the trees stays locked.
EXEMPT = ("TableGeneration/Submission/Policy.lean", "TableGeneration/Submission/summary.tex")
#: Single files that are part of the Lean/epoch lock.
LOCKED_FILES = ("TableGeneration.lean", "lean-toolchain", "lake-manifest.json", "lakefile.lean")
#: Reported, never failing: files the additive branches are expected to edit or that a pin move edits (the price replay and
#: the gate surface are their guards). Their hashes are recorded so a reviewer sees what moved.
WATCHED = ("evaluation/export_v2/point_rule.py", "evaluation/export_v2/epoch.py", "evaluation/export_v2/phase_cache.py", "evaluation/export_v2/b2_preparation.py",
           "evaluation/export_v2/synthesis_table.py", "evaluation/export_v2/mapping.py", "evaluation/export_v2/request.py", "evaluation/export_v2/pricing.py",
           "evaluation/export_v2/readout_pins.py", "evaluation/archive_policy.py", "evaluation/publish_v2.py",
           "evaluation/intake_v2.py", "scripts/ci/policy_source.py", "evaluation/policy-trees.json",
           "evaluation/starter/pack/harness/policy_options.py")

PIN_LINE = re.compile(rb'^(VERIFIER_PIN = ")[0-9a-f]{40}(")$', re.M)
PIN_PLACEHOLDER = rb"\1<pin>\2"


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def normalised_pin(data: bytes) -> bytes:
    """The module bytes with the `VERIFIER_PIN` literal blanked. Exactly one such line must exist."""
    out, n = PIN_LINE.subn(PIN_PLACEHOLDER, data)
    if n != 1:
        raise ValueError(f"expected exactly one `VERIFIER_PIN = \"<40 hex>\"` line, found {n}")
    return out


def tree_digest(root: Path, rel: str) -> dict:
    """`{files, sha256}` over every entry under `rel`, sorted: files (relative path, executable bit, sha256), symlinks (their
    target), and empty directories. Skipped: `__pycache__` directories' `.pyc`/`.pyo` files, `.pytest_cache`, a `.git` at the
    top of the tree, `.DS_Store`. A `.pyc` anywhere else (an importable sourceless module) and a `.py` inside `__pycache__`
    count."""
    entries = []
    base = root / rel
    for dirpath, dirnames, filenames in os.walk(base):
        here = Path(dirpath)
        dirnames[:] = sorted(d for d in dirnames if d != ".pytest_cache" and not (here == base and d == ".git"))
        for d in list(dirnames):
            if (here / d).is_symlink():
                entries.append(f"l\0{(here / d).relative_to(base).as_posix()}\0{os.readlink(here / d)}\n")
                dirnames.remove(d)
        if not dirnames and not filenames and here != base:
            entries.append(f"d\0{here.relative_to(base).as_posix()}\n")
        in_cache = here.name == "__pycache__"
        for name in sorted(filenames):
            p = here / name
            if name == ".DS_Store" or (in_cache and name.endswith((".pyc", ".pyo"))):
                continue
            if p.relative_to(root).as_posix() in EXEMPT:
                continue
            if p.is_symlink():
                entries.append(f"l\0{p.relative_to(base).as_posix()}\0{os.readlink(p)}\n")
                continue
            mode = "x" if os.access(p, os.X_OK) else "-"
            entries.append(f"f\0{p.relative_to(base).as_posix()}\0{mode}\0{sha(p.read_bytes())}\n")
    return {"files": len(entries), "sha256": sha("".join(entries).encode())}


def snapshot(root: Path = ROOT) -> dict:
    mods = {}
    for rel, policy in MODULES.items():
        data = (root / rel).read_bytes()
        mods[rel] = {"policy": policy, "sha256": sha(data)}
        if policy == PIN_LITERAL:
            mods[rel]["normalisedSha256"] = sha(normalised_pin(data))
    return {"modules": mods, "trees": {t: tree_digest(root, t) for t in TREES},
            "lockedFiles": {f: sha((root / f).read_bytes()) for f in LOCKED_FILES},
            "watched": {f: sha((root / f).read_bytes()) for f in WATCHED if (root / f).exists()}}


def rule_inputs(root: Path = ROOT) -> dict:
    """Which files each overlay's `rule_fingerprint()` hashes, stated here from the code (the test compares this with the
    functions themselves): `{overlay path: [paths whose bytes enter it]}` (component fingerprints are not listed: they
    are the other overlays' own)."""
    e = EXPORT
    own = {m: [m] for m in FINGERPRINTED}
    own[e + "phase_overlay.py"] = [e + "phase_overlay.py", e + "phase_rounds.py", e + "cma_leaf.py", e + "leaf_census.py",
                                   e + "data/board_instance.json"]
    own[e + "pp_leaf_overlay.py"] = [e + "pp_leaf_overlay.py", e + "phase_leaf.py", e + "pp_cma.py"]
    own[e + "comparator_overlay.py"] = [e + "comparator_overlay.py", e + "hybrid_census.py"]   # census enters componentRules
    own[e + "leaf_census.py"] = [e + "leaf_census.py", e + "data/board_instance.json"]
    return own


#: export_v2 modules that read file bytes through `__file__` and are NOT in MODULES, each with the reason it needs no freeze.
#: A new module that reads bytes must be listed here or in MODULES (a test enumerates them).
BYTE_READERS_EXEMPT = {
    EXPORT + "b2_preparation.py": "hashes b2_prep_driver.py, which is frozen",
    EXPORT + "hybrid_compose.py": "new fork module (freeing:HC): its rule_fingerprint hashes its own bytes and names the frozen comparator_overlay's as a component; nothing it hashes is a frozen module's edit",
    EXPORT + "aqft_expected.py": "own rule_fingerprint over its own bytes: a new module (freeing C4), composes frozen overlays, edits none",
    EXPORT + "aqft_leaf.py": "own rule_fingerprint over its own bytes: a new module (freeing C4), composes frozen overlays, edits none",
    EXPORT + "aqft_primitive.py": "own rule_fingerprint over its own bytes: a new module (freeing C5), composes frozen overlays, edits none",
    EXPORT + "phase_grid_ext.py": "own rule_fingerprint over its own bytes: a new module (freeing H2), retries the stock route, edits none",
    EXPORT + "epoch.py": "reads lean-toolchain and lake-manifest.json (locked) and the frontier cache",
    EXPORT + "phase_cache.py": "cache key over phase_rounds, leaf_census, phase_overlay and board_instance (all frozen); a miss re-enumerates",
    # freeing:H3 begin
    EXPORT + "kick_overlay.py": "new module (the selective kick's pricer, freeing H3): own rule_fingerprint over its own bytes and the frozen overlays' fingerprints it composes; reads no frozen byte and edits no frozen module",
    # freeing:H3 end
    EXPORT + "ptp_leaf_overlay.py": "row F2: hashes itself and pp_leaf_overlay.py and phase_leaf.py, both frozen",
    EXPORT + "ptp_primitive_overlay.py": "row F3: hashes itself and primitive_overlay.py, which is frozen",
    # freeing:B3R -- the adaptive primitive's own pricer, beside the frozen catalytic one
    EXPORT + "adaptive_b3_overlay.py": "row B3R: hashes its own bytes and primitive_overlay.py's, which is frozen; it "
                                       "prices the adaptive arm the frozen overlay never priced and edits no frozen byte",
    # the adaptive primitive on the full board, beside the frozen catalytic one
    EXPORT + "full_board_b3.py": "hashes its own bytes and those of full_board_primitive.py (frozen) and "
                                 "adaptive_b3_overlay.py and aqft_primitive.py; it re-divides the frozen projection's pool "
                                 "for the adaptive arm "
                                 "the frozen module never priced and edits no frozen byte",
    EXPORT + "receipt_origin.py": "reads the repository state for the receipt stamp, not a price input",
    EXPORT + "synthesis_table.py": "self-checks the table against pin.json (both frozen)",
    EXPORT + "negation_overlay.py": "hashes its own bytes for the scratch-negation annotation's ruleSha256 (row I1)",   # freeing:I1
    # freeing:A1 begin
    EXPORT + "steps_compose.py": "a new producer module (the rule-freeing steps composers): fingerprints its own bytes, which are a verification-identity input flipped once at the integration, not a frozen price input",
    # freeing:A1 end
    # freeing:D begin
    EXPORT + "sliced_v2.py": "new module (rule-freeing, row group D): its own bytes and the frozen sliced_add_overlay's are the "
                             "`ruleSha256` stamped on the v2 sliced annotation, so editing it re-stamps what it prices",
    # freeing:D end
    # freeing:SP begin
    EXPORT + "signed_product_leaf.py": "new module (the signed-product leaf form): hashes its own bytes into `signed_product_overlay`'s ruleSha256; reads no frozen byte and edits no frozen module",
    EXPORT + "signed_product_overlay.py": "new module (the signed-product leaf's pricer): own rule_fingerprint over its own bytes and signed_product_leaf.py's; composes frozen overlays, edits none",
    # freeing:SP end
}


def byte_readers(root: Path = ROOT) -> set:
    """export_v2 modules (not tests) whose text uses `__file__` and reads or opens a file."""
    found = set()
    for path in sorted((root / EXPORT).glob("*.py")):
        if path.name.startswith("test_"):
            continue
        text = path.read_text()
        if "__file__" in text and re.search(r"read_bytes|read_text|open\(", text):
            found.add(path.relative_to(root).as_posix())
    return found


def load_manifest() -> dict:
    return json.loads(MANIFEST.read_text())


def registered() -> dict:
    return json.loads(REGISTERED.read_text()) if REGISTERED.exists() else {}


def violations(root: Path = ROOT, manifest: dict | None = None, registered_edits: dict | None = None, *, trees: bool = True) -> list:
    """Every forbidden change of the tree at `root` against the manifest, as strings. Empty means clean."""
    manifest = manifest or load_manifest()
    registered_edits = registered() if registered_edits is None else registered_edits
    out = []
    for rel, rec in manifest["modules"].items():
        path = root / rel
        if not path.exists():
            out.append(f"{rel}: missing")
            continue
        data = path.read_bytes()
        policy = rec["policy"]
        if rel.endswith(".py"):
            stem = path.with_suffix("")
            shadows = ([stem.name + "/"] if stem.is_dir() else []) + sorted(f.name for f in path.parent.glob(stem.name + ".*")
                                                                          if f.suffix in (".so", ".pyd", ".pyc", ".pyo"))
            if shadows:
                out.append(f"{rel}: shadowed by {shadows} (a package or compiled module of the same name is imported in its place)")
        if policy == FROZEN:
            if sha(data) != rec["sha256"]:
                out.append(f"{rel}: frozen module edited in place (a new module or fork is the only allowed change)")
        elif policy == PIN_LITERAL:
            try:
                same = sha(normalised_pin(data)) == rec["normalisedSha256"]
            except ValueError as e:
                out.append(f"{rel}: {e}")
                continue
            if not same:
                out.append(f"{rel}: edited beyond the VERIFIER_PIN literal")
        elif policy == REGISTERED_EDIT:
            if len(registered_edits.get(rel, [])) > 1:
                out.append(f"{rel}: more than one registered edit ({len(registered_edits[rel])}); the allowance is ONE edit")
            if sha(data) != rec["sha256"] and sha(data) not in registered_edits.get(rel, []):
                out.append(f"{rel}: edited, and the resulting sha256 {sha(data)[:16]}... is not registered in registered_edits.json")
    if trees:
        for rel, rec in manifest["trees"].items():
            now = tree_digest(root, rel)
            if now != rec:
                out.append(f"{rel}/**: changed ({rec['files']} -> {now['files']} files): an edit here is an epoch migration, flag it")
        for rel, h in manifest["lockedFiles"].items():
            if sha((root / rel).read_bytes()) != h:
                out.append(f"{rel}: changed (epoch lock)")
    return out


def git_cross_check(root: Path = ROOT, base: str = BASE_COMMIT) -> list | None:
    """The same question asked of git: paths changed since the base commit among the frozen ones. None when git or the
    base commit is not available (a shallow hosted checkout)."""
    try:
        subprocess.run(["git", "-C", str(root), "cat-file", "-e", f"{base}^{{commit}}"], check=True, capture_output=True)
    except (OSError, subprocess.CalledProcessError):
        return None
    reg = registered()
    paths = [r for r, p in MODULES.items() if p == FROZEN or (p == REGISTERED_EDIT and sha((root / r).read_bytes()) not in reg.get(r, []))]
    paths += list(TREES) + list(LOCKED_FILES)
    skip = [f":(exclude){e}" for e in EXEMPT]
    out = subprocess.run(["git", "-C", str(root), "diff", "--name-only", base, "--", *paths, *skip], capture_output=True, text=True, check=True)
    untracked = subprocess.run(["git", "-C", str(root), "ls-files", "--others", "--exclude-standard", "--", *TREES, *skip],
                               capture_output=True, text=True, check=True)
    return sorted(set(out.stdout.split()) | {p for p in untracked.stdout.split() if "__pycache__" not in p})


def require_base(paths, root: Path = ROOT, base: str = BASE_COMMIT) -> None:
    """Refuse (SystemExit) a baseline re-record unless `paths` are byte-identical to the base commit and have no untracked
    files: a baseline recorded after a freeing edit would accept that edit as the new truth."""
    changed = subprocess.run(["git", "-C", str(root), "diff", "--name-only", base, "--", *paths], capture_output=True, text=True).stdout.split()
    untracked = subprocess.run(["git", "-C", str(root), "ls-files", "--others", "--exclude-standard", "--", *paths],
                               capture_output=True, text=True).stdout.split()
    if changed or untracked:
        raise SystemExit(f"refusing to re-record: {sorted(set(changed) | set(untracked))[:6]} differ from the base commit {base[:7]}")


def watched_report(root: Path = ROOT, manifest: dict | None = None) -> dict:
    """Which watched files differ from the base: informational (the gate digest and the price replay guard them)."""
    manifest = manifest or load_manifest()
    return {f: "changed" for f, h in manifest["watched"].items()
            if not (root / f).exists() or sha((root / f).read_bytes()) != h}


def main(argv=None) -> int:
    mode = (argv or sys.argv[1:] or ["check"])[0]
    if mode == "record":
        subprocess.run(["git", "-C", str(ROOT), "diff", "--quiet", BASE_COMMIT, "--", *MODULES, *TREES], check=True)
        DATA.mkdir(exist_ok=True)
        snap = snapshot()
        MANIFEST.write_text(json.dumps({"schema": SCHEMA, "baseCommit": BASE_COMMIT, **snap}, indent=1, sort_keys=True) + "\n")
        if not REGISTERED.exists():
            REGISTERED.write_text(json.dumps({EXPORT + "fallback_overlay.py": []}, indent=1) + "\n")
        print(f"recorded {len(snap['modules'])} modules, {len(snap['trees'])} trees to {MANIFEST}")
        return 0
    found = violations()
    for f in found:
        print("FORBIDDEN", f)
    cross = git_cross_check()
    if cross:
        print("git reports changed frozen paths since", BASE_COMMIT[:7], ":", *cross)
        found = found + [f"git: {p} differs from the base commit" for p in cross]
    for f in watched_report():
        print("watched, changed:", f)
    print("freeze manifest:", "CLEAN" if not found else f"{len(found)} violation(s)")
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
