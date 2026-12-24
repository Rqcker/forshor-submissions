#!/usr/bin/env python3
"""Build the ForShor Challenge starter pack from this repository.

Default (lightweight ForShor-Rust starter pack — zero Python/Qualtran engine, zero Lean trees):

    python evaluation/starter/build_starter_pack.py [--out DIR] [--binary PATH] [--no-zip] [--allow-dirty]

Historical Epoch `ab1f8887b1b50e56` replay build (vendors `evaluation/engine` minus archive + `vendor/vendor.json`):

    python evaluation/starter/build_starter_pack.py --legacy-engine [--seed PATH/epoch-input.json] [--out DIR] [--python PY] [--no-zip] [--allow-dirty]

Both modes start from the Kahanamoku-Meyer and Yao (2024) tables (plus ForShor's shipped Toom-3/Karatsuba tree template)
and nothing else: NO archive table, DP-library table, seeded planner policy, or reference archive policy is included.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import zipfile
from datetime import date
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
ENGINE = REPO / "evaluation" / "engine"
SRC = HERE / "pack"
EXCLUDE_DIRS = {"tests", "cache", "__pycache__", ".pytest_cache", ".cache"}
EXCLUDE_FILES = {"requirements.txt", "README.md"}

VENDOR = HERE / "vendor" / "vendor.json"
VENDOR_RUST = HERE / "vendor" / "vendor_rust.json"
WORDING = HERE / "engine_wording.json"


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def git(*args: str) -> str:
    return subprocess.check_output(["git", *args], cwd=REPO, text=True).strip()


# The archive's data: every table, seeded policy and pinned run the engine's library loaders read, except KMY's three tables. None of it goes into the pack.
ARCHIVE_DATA_DIRS = {"sto_archive", "sto_accepted", "sto_submitted", "forshor_submitted", "table_sto_mirror", "personal_tables"}
ARCHIVE_DATA_FILES = {"BestKnown.STO-main.lean", "reference_policies.json", "sto_replay.json", "table_sto_mirror_runs.json"}
PACK_DATA_README = """# Data in this pack

Only the three explicit tables of Kahanamoku-Meyer and Yao (2024), arXiv:2403.18006v4, Appendix "Parallel sequences" (PhaseProduct k = 3;
PhaseTripleProduct k = 3 and k = 4): `kmy_tables/operations.json`.

The challenge starts from these tables. The engine's library loaders look for other table collections (an archive, a DP library, seeded policies);
there are none here, and `personal_tables/tables.json` is deliberately an empty list so those loaders return nothing.
"""

ARCHIVE_ENGINE_DIRS = {ENGINE / "tcost" / "certification", ENGINE / "fullalg" / "data" / "dp2048.policy.json"}


def copy_engine(dest: Path) -> None:
    def keep(dirpath: str, names):
        drop = [n for n in names if n in EXCLUDE_DIRS or n.endswith(".pyc") or (Path(dirpath) == ENGINE and n in EXCLUDE_FILES)]
        drop += [n for n in names if Path(dirpath, n) in ARCHIVE_ENGINE_DIRS]
        if Path(dirpath) == ENGINE / "data":
            drop += [n for n in names if n in ARCHIVE_DATA_DIRS or n in ARCHIVE_DATA_FILES]
        return drop
    shutil.copytree(ENGINE, dest, ignore=keep)
    (dest / "data" / "personal_tables").mkdir()
    (dest / "data" / "personal_tables" / "tables.json").write_text("[]\n", encoding="utf-8")
    (dest / "data" / "README.md").write_text(PACK_DATA_README, encoding="utf-8")


PATH_SCRUBS = [(re.compile(r"/Users/[A-Za-z0-9._-]+/Desktop/github_packages"), "$TREES"), (re.compile(r"~/Desktop/github_packages"), "$TREES"),
               (re.compile(r"~/Desktop"), "$TREES"), (re.compile(r"/Users/[A-Za-z0-9._-]+/Desktop"), "$TREES"), (re.compile(r"/Users/[A-Za-z0-9._-]+"), "$HOME")]
TEXT_SUFFIXES = {".json", ".md", ".py", ".txt", ".lean", ".yaml", ".yml", ".toml", ".cfg", ".lock", ".csv", ".sh", ""}


def archive_ids() -> list:
    ids = set()
    for kind in ("sto_archive", "sto_accepted", "sto_submitted", "forshor_submitted"):
        for d in (ENGINE / "data" / kind).glob("*"):
            m = re.fullmatch(r"[PS]?([0-9a-f]{12,64})", d.name)
            if d.is_dir() and m:
                h = m.group(1)
                ids |= {d.name, h, h[:12], "P" + h[:12], "S" + h[:12]}
    return sorted(ids, key=len, reverse=True)


def scrub_archive_ids(pack: Path) -> int:
    pattern = re.compile("|".join(re.escape(i) for i in archive_ids()))
    changed = 0
    for f in (pack / "engine").rglob("*"):
        if not f.is_file() or f.suffix not in {".py", ".md"} or "data" in f.relative_to(pack / "engine").parts[:1]:
            continue
        try:
            text = f.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue
        new = pattern.sub("an archive submission", text)
        if new != text:
            f.write_text(new, encoding="utf-8")
            changed += 1
    return changed


def reword_engine(pack: Path) -> int:
    passages = json.loads(WORDING.read_text(encoding="utf-8"))["rewordings"]
    missing = []
    for p in passages:
        f = pack / "engine" / p["file"]
        text = f.read_text(encoding="utf-8")
        if p["old"] not in text:
            missing.append(f"{p['file']}: {p['old'][:80]!r}")
            continue
        f.write_text(text.replace(p["old"], p["new"]), encoding="utf-8")
    if missing:
        raise SystemExit("evaluation/starter/engine_wording.json no longer matches the engine's text; update it (passages not found):\n  " + "\n  ".join(missing))
    return len(passages)


def scrub_paths(pack: Path) -> int:
    changed = 0
    for f in pack.rglob("*"):
        if not f.is_file() or f.suffix not in TEXT_SUFFIXES:
            continue
        try:
            text = f.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue
        new = text
        for pattern, repl in PATH_SCRUBS:
            new = pattern.sub(repl, new)
        if new != text:
            f.write_text(new, encoding="utf-8")
            changed += 1
    return changed


def top_level_segments(source: str) -> dict:
    import ast
    lines = source.splitlines(keepends=True)
    out = {}
    for node in ast.parse(source).body:
        if isinstance(node, (ast.FunctionDef, ast.ClassDef)):
            names = [node.name]
        elif isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
            names = [node.targets[0].id]
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            names = [node.target.id]
        else:
            continue
        start = min([node.lineno] + [d.lineno for d in getattr(node, "decorator_list", [])])
        for name in names:
            out[name] = "".join(lines[start - 1:node.end_lineno])
    return out


def extract_module(spec: dict) -> str:
    source = (REPO / spec["source"]).read_text(encoding="utf-8")
    lines = set(source.splitlines())
    missing = [h for h in spec["header"] if h not in lines]
    if missing:
        raise SystemExit(f"{spec['source']}: header lines not in the source: {missing}")
    segments = top_level_segments(source)
    absent = [n for n in spec["names"] if n not in segments]
    if absent:
        raise SystemExit(f"{spec['source']}: no top-level definition named {absent}")
    ordered = sorted(spec["names"], key=lambda n: source.index(segments[n]))
    return ('"""' + spec["doc"] + '"""\n' + "\n".join(spec["header"]) + "\n\n\n"
            + "\n\n".join(segments[n].rstrip("\n") + "\n" for n in ordered))


def vendor_rules(pack: Path, python: str) -> dict:
    spec = json.loads(VENDOR.read_text(encoding="utf-8"))
    copied = {}
    for item in spec["files"] + spec["written"]:
        dest = pack / item["dest"]
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(REPO / item["source"], dest)
        copied[item["dest"]] = item["source"]
    for item in spec["extracts"]:
        dest = pack / item["dest"]
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(extract_module(item), encoding="utf-8")
        copied[item["dest"]] = item["source"] + " (extract)"
    for dest in copied:
        text = (pack / dest).read_text(encoding="utf-8")
        if any(pattern.search(text) for pattern, _ in PATH_SCRUBS):
            raise SystemExit(f"{dest}: a vendored rule names a local path, and its bytes may not be changed")
    env = {**os.environ, "PYTHONDONTWRITEBYTECODE": "1"}
    model = json.loads(subprocess.run([python, "-B", "-c", "import json; from export_v2 import epoch; print(json.dumps(epoch.model_of()))"],
                                      cwd=REPO / "evaluation", env=env, check=True, capture_output=True, text=True).stdout)
    fingerprint = subprocess.run([python, "-B", "-c", "import sys; sys.path.insert(0, 'engine'); import site_engine; from site_engine import full_frontier; "
                                  "print(full_frontier.fingerprint())"], cwd=pack, env=env, check=True, capture_output=True, text=True).stdout.strip()
    (pack / "export_v2" / "model.json").write_text(json.dumps({"model": model, "packEngineFingerprint": fingerprint}, indent=1) + "\n", encoding="utf-8")
    check = subprocess.run([python, "-I", "-B", "-c", "import sys; sys.path[:0] = ['.', 'engine']; import site_engine; "
                            "from export_v2 import canon, epoch, readout_overlay, qft_overlay, readout_qft_overlay; "
                            "e = canon.epoch_of(epoch.model_of()); "
                            "assert e == readout_overlay.EPOCH == qft_overlay.EPOCH == readout_qft_overlay.EPOCH, e; print(e)"],
                           cwd=pack, env=env, capture_output=True, text=True)
    if check.returncode != 0:
        raise SystemExit("the pack's pricing rules do not accept the boards' engine model:\n" + check.stderr[-2000:])
    for p in pack.rglob("__pycache__"):
        shutil.rmtree(p)
    return {"epoch": check.stdout.strip(), "files": copied}


CANONICAL_RUST_PIN = REPO / "evaluation" / "rust_v2" / "forshor-rust.pin.json"


def project_starter_pin(canonical_pin: dict) -> dict:
    """Deterministically project `evaluation/rust_v2/forshor-rust.pin.json` (`forshor-rust.pin/v1`)
    into the starter-pack pin format (`forshor-rust.starter-pin/v1`). The pack ships the release CI runs: the pin's
    compatible `verifier` release when it has one (`epoch_rust.verifier_view`), else the epoch-defining release."""
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "rust_v2"))
    import epoch_rust

    canonical_pin = epoch_rust.verifier_view(canonical_pin)
    repo = str(canonical_pin["repo"]).rstrip("/")
    release = str(canonical_pin.get("releaseTag") or f"v{canonical_pin['version']}")
    base_url = f"{repo}/releases/download/{release}"
    targets_out = {}
    for triple, spec in canonical_pin["targets"].items():
        url = str(spec["url"])
        expected_prefix = f"{base_url}/"
        if not url.startswith(expected_prefix):
            raise SystemExit(f"canonical pin target {triple!r} URL {url!r} does not match {expected_prefix!r}")
        asset = url[len(expected_prefix):]
        targets_out[triple] = {
            "asset": asset,
            "binary": str(spec.get("binaryPath") or "forshor"),
            "tarball_sha256": str(spec["tarballSha256"]),
            "binary_sha256": str(spec["binarySha256"]),
        }
    return {
        "schema": "forshor-rust.starter-pin/v1",
        "repo": repo,
        "release": release,
        "epoch": "forshor-rust-v1",
        "legacy_epoch": str(canonical_pin["legacyEpoch"]),
        "commit": str(canonical_pin["commit"]),
        "edition": str(canonical_pin["edition"]),
        "d1_sources_sha256": str(canonical_pin.get("d1SourcesSha256") or ("0" * 64)),
        "release_base_url": base_url,
        "provenance_asset": "PROVENANCE.json",
        "checksums_asset": "SHA256SUMS.txt",
        "targets": targets_out,
        "assurance": {
            "crates": 65,
            "verus_crates": int(canonical_pin["verusCrates"]),
            "s5_kernels": [str(k["crate"]) for k in canonical_pin["s5Kernels"]],
            "qualtran_crosscheck": "CompiledCircuitIrBloq",
        },
    }


def vendor_rust_files(pack: Path) -> dict:
    spec = json.loads(VENDOR_RUST.read_text(encoding="utf-8"))
    copied = {}
    for item in spec["files"]:
        dest = pack / item["dest"]
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(REPO / item["source"], dest)
        copied[item["dest"]] = item["source"]
    if CANONICAL_RUST_PIN.is_file():
        canonical_pin = json.loads(CANONICAL_RUST_PIN.read_text(encoding="utf-8"))
        projected = project_starter_pin(canonical_pin)
        (pack / "forshor-rust.pin.json").write_text(json.dumps(projected, indent=1) + "\n", encoding="utf-8")
        copied["forshor-rust.pin.json"] = "evaluation/rust_v2/forshor-rust.pin.json (projected)"
    return {"epoch": spec["epoch"], "legacy_epoch": spec["legacy_epoch"], "repo": spec["repo"], "files": copied}


def snapshot(seed_path: Path) -> dict:
    seed = json.loads(seed_path.read_text(encoding="utf-8"))
    if seed.get("schema") != "forshor.epoch-input/v2":
        raise SystemExit(f"{seed_path}: not an exporter epoch input")
    boards = {}
    for key, rows in seed["rows"].items():
        board, delta = key.split("/")
        if delta != "1e-2":
            continue
        boards[board] = sorted(({"name": r["name"], "rowId": r["rowId"], "T": r["T"], "qubits": r["qubits"], "score": r["T"] * r["qubits"],
                                 "stoMirror": r["trust"]["stoMirror"]} for r in rows), key=lambda r: (r["score"], r["name"]))
    model = seed["model"]
    return {"built": date.today().isoformat(), "delta": "1e-2", "n": 2048, "source": "forshor.epoch-input/v2 (the results seed)",
            "forshorPin": model["forshor"]["pin"], "negation": model.get("negation"), "updatedAt": seed["updatedAt"],
            "note": "Rows of the results boards at delta = 0.01 when the pack was built. The page shows the live boards; score = Q x T, lower is better.",
            "boards": boards}


GEN_STARTING = r"""
import json, sys
sys.path.insert(0, "engine")
import site_engine  # noqa: F401
from site_engine import library as lib
from site_engine import frontier as fr
from tcost import planner as tp, tables as tt


def canonical(P, name):
    bands = []
    for b in P.bands:
        if bands and bands[-1].table.digest == b.table.digest:
            bands[-1] = tt.Band(b.threshold, b.table)
        else:
            bands.append(b)
    return tt.Policy(mode=P.mode, bands=tuple(bands), name=name, widths=P.widths)


out = {}
for key, mode in (("pp", tt.PAIR), ("ptp", tt.TRIPLE)):
    P, _ = tp.optimal_policy(lib.milestone_tables("kmy", mode), mode, 2048, 0.01)
    Q = canonical(P, "Starting policy " + mode)
    out[key] = {"policy": Q.to_json(), "scan_ladder": [[w, k] for w, k in Q.with_widths("scan").ladder(2048)], "ladder": fr.ladder_str(fr._ladder(Q.with_widths("exact"), 2048))}
print(json.dumps(out))
"""

HOW = {"PhaseProduct": "A PhaseProduct banded policy: bands widest first, thresholds strictly decreasing; a band serves every width w >= its threshold down to the next band's threshold; below the last threshold the leaf. Different bands may use different tables of the same k. point_order is the order the program consumes the points ('0', '1', '-1', '2', '1/2', 'inf', ...); operations are [\"addScaled\", dst, src, sign(+1/-1), shift], [\"negate\", i], [\"shiftL\", i, n], [\"shiftR\", i, n], [\"phaseProduct\", i]. Do not declare widths: the board derives the exact ladder. This starting policy is the planner's optimum over the table of Kahanamoku-Meyer and Yao (2024) (one band); replace the table and thresholds with yours, and add bands with other tables. This file prices as it stands (python starter.py price).",
       "PhaseTripleProduct": "A PhaseTripleProduct banded policy (a table evaluates at 3k - 2 points): bands widest first, thresholds strictly decreasing; a band serves every width w >= its threshold down to the next band's threshold; below the last threshold the leaf. Different bands may use different tables of the same k. point_order is the order the program consumes the points ('0', '1', '-1', '2', '1/2', 'inf', ...); operations are [\"addScaled\", dst, src, sign(+1/-1), shift], [\"negate\", i], [\"shiftL\", i, n], [\"shiftR\", i, n], [\"phaseProduct\", i]. Do not declare widths: the board derives the exact ladder. This starting policy is the planner's optimum over the two tables of Kahanamoku-Meyer and Yao (2024) (one band); replace the tables and thresholds with yours, and add bands with other tables. This file prices as it stands (python starter.py price)."}


def write_starting_inputs(pack: Path, python: str) -> dict:
    env = {**os.environ, "PYTHONDONTWRITEBYTECODE": "1"}
    r = subprocess.run([python, "-B", "-c", GEN_STARTING], cwd=pack, env=env, check=True, capture_output=True, text=True)
    gen = json.loads(r.stdout.strip().splitlines()[-1])
    dump = lambda path, doc: path.write_text(json.dumps(doc, indent=1) + "\n", encoding="utf-8")
    for key, stem in (("pp", "starting_pp"), ("ptp", "starting_ptp")):
        pol = gen[key]["policy"]
        dump(pack / "examples" / f"{stem}.policy.json", pol)
        dump(pack / "templates" / f"{key}_policy.json", {"_how": HOW[pol["mode"]], **{**pol, "name": f"my {key.upper()} policy"}})
    ladder = {"declared_ladder": gen["pp"]["scan_ladder"]}
    dump(pack / "examples" / "declared_ladder_ignored.policy.json",
         {"name": "Starting policy PhaseProduct, with a declared ladder", "mode": gen["pp"]["policy"]["mode"], **ladder, "bands": gen["pp"]["policy"]["bands"]})
    return gen


EDIT_ME = ("""/-- **Edit me.** The policy: bands widest first, each a threshold and a table. The default negation is one
qubit; add `negation := .scratch` to ask for the other construction (priced on this board, in a file with no other option). -/
""")


def write_ptp_template(pack: Path, gen: dict) -> None:
    body = (pack / "examples" / "starting_ptp.Policy.lean").read_text(encoding="utf-8")
    pol = gen["ptp"]["policy"]
    header = (HERE / "ptp_template_header.txt").read_text(encoding="utf-8").rstrip("\n").replace("@@LADDER@@", gen["ptp"]["ladder"]).replace("@@OPS@@", str(len(pol["bands"][0]["operations"])))
    i = body.index("/-!")
    j = body.index("-/", i) + 2
    text = body[:i] + header + body[j:]
    assert "def policy : PTP.PTPPolicy where" in text
    text = text.replace("def policy : PTP.PTPPolicy where", EDIT_ME + "def policy : PTP.PTPPolicy where", 1)
    (pack / "templates" / "ptp.Policy.lean").write_text(text, encoding="utf-8")


def forshor_pin() -> str:
    for pkg in json.loads((REPO / "lake-manifest.json").read_text(encoding="utf-8"))["packages"]:
        if pkg.get("name") == "Fast_multiplication":
            return pkg["rev"]
    raise SystemExit("lake-manifest.json has no Fast_multiplication (ForShor) package")


def starting_snapshot(pack: Path, python: str) -> dict:
    env = {**os.environ, "PYTHONDONTWRITEBYTECODE": "1"}
    rows = {}
    for board, stem, extra in (("pp", "starting_pp", ["--no-full"]), ("full", "starting_pp", []), ("ptp", "starting_ptp", ["--no-full"])):
        out = pack / f".price-{board}.json"
        subprocess.run([python, "-B", str(pack / "starter.py"), "price", str(pack / "examples" / f"{stem}.policy.json"), "--legacy-compat", "--json", str(out), *extra],
                       cwd=pack, env=env, check=True, capture_output=True, text=True)
        got = json.loads(out.read_text(encoding="utf-8"))["policies"][0]
        out.unlink()
        pr = got["full_run"] if board == "full" else got["board"]
        rows[board] = [{"name": got["name"], "rowId": hashlib.sha256(json.dumps(got["bands"]).encode()).hexdigest()[:12], "T": pr["T"], "qubits": pr["qubits"],
                        "score": pr["T"] * pr["qubits"], "stoMirror": "none"}]
    return {"built": date.today().isoformat(), "delta": "1e-2", "n": 2048, "source": "the starting policies priced by the pack's own engine",
            "forshorPin": forshor_pin(), "negation": "incrementer", "updatedAt": None,
            "note": "The starting rows of the boards at delta = 0.01 when the pack was built: policies built from the tables in the “Parallel sequences” appendix of Kahanamoku-Meyer and Yao (2024). The page shows the live boards; score = Q x T, lower is better.",
            "boards": rows}


def _copy_pack_tree(dest: Path) -> None:
    def keep(_dirpath: str, names):
        return [n for n in names if n in EXCLUDE_DIRS or n.endswith(".pyc")]
    shutil.copytree(SRC, dest, ignore=keep)


def _finalize_pack(pack: Path, out_dir: Path, manifest: dict, *, no_zip: bool) -> None:
    for p in pack.rglob("__pycache__"):
        shutil.rmtree(p)
    files = sorted(p for p in pack.rglob("*") if p.is_file() and p.name != "MANIFEST.json")
    manifest["files"] = [{"path": str(p.relative_to(pack)), "sha256": sha256(p), "bytes": p.stat().st_size} for p in files]
    (pack / "MANIFEST.json").write_text(json.dumps(manifest, indent=1) + "\n", encoding="utf-8")
    shutil.copy(pack / "SKILL.md", out_dir / "forshor-skill.md")
    print(f"pack: {pack} ({len(files) + 1} files)")
    if not no_zip:
        z = out_dir / "forshor-challenge-starter.zip"
        with zipfile.ZipFile(z, "w", zipfile.ZIP_DEFLATED) as zf:
            for p in sorted(pack.rglob("*")):
                if p.is_file():
                    zf.write(p, p.relative_to(out_dir))
        print(f"zip: {z} ({z.stat().st_size / 1e6:.2f} MB)")


def build_rust_pack(a: argparse.Namespace) -> int:
    if not a.allow_dirty:
        rust_sources = [x["source"] for x in json.loads(VENDOR_RUST.read_text(encoding="utf-8"))["files"]]
        dirty = git("status", "--porcelain", "--", "evaluation/starter", *rust_sources)
        if dirty:
            raise SystemExit("the pack's source is not committed, so its manifest could not name the commit it was built from:\n" + dirty + "\n(commit it, or pass --allow-dirty for a trial build)")
    a.out.mkdir(parents=True, exist_ok=True)
    pack = a.out / "forshor-challenge-starter"
    if pack.exists():
        shutil.rmtree(pack)
    _copy_pack_tree(pack)
    print(f"local paths scrubbed in {scrub_paths(pack)} files")
    vr = vendor_rust_files(pack)
    print(f"ForShor-Rust starter pack: epoch {vr['epoch']} (legacy epoch {vr['legacy_epoch']}), {len(vr['files'])} vendored file(s)")

    pin = json.loads((pack / "forshor-rust.pin.json").read_text(encoding="utf-8"))
    binary = a.binary or (Path(os.environ["FORSHOR_RUST_BIN"]) if os.environ.get("FORSHOR_RUST_BIN") else None)
    pinned_rust_examples = False
    if binary is not None:
        env = {**os.environ, "PYTHONDONTWRITEBYTECODE": "1"}
        subprocess.run([a.python, "-B", str(pack / "starter.py"), "examples", "--write-expected", "--binary", str(binary)],
                       cwd=pack, env=env, check=True, capture_output=True, text=True)
        check = subprocess.run([a.python, "-B", str(pack / "starter.py"), "examples", "--check", "--binary", str(binary)],
                               cwd=pack, env=env, capture_output=True, text=True)
        if check.returncode != 0:
            print(check.stdout[-2000:], check.stderr[-2000:])
            raise SystemExit("the pack's ForShor-Rust examples do not match the outputs it just pinned")
        pinned_rust_examples = True
        print("ForShor-Rust examples: pinned and verified against binary")

    manifest = {
        "schema": "forshor-starter.manifest/2",
        "mode": "forshor-rust",
        "built": date.today().isoformat(),
        "epoch": vr["epoch"],
        "legacy_epoch": vr["legacy_epoch"],
        "forshorRustRepo": vr["repo"],
        "forshorRustRelease": pin.get("release"),
        "pinnedRustExamples": pinned_rust_examples,
        "exporter_commit": git("rev-parse", "HEAD"),
        "origins": {
            "pack": "evaluation/starter/pack (hand-written)",
            "vendor_rust": vr,
        },
        "archive": "none: native templates use KMY (2024) tables and ForShor's shipped reference tree only",
    }
    _finalize_pack(pack, a.out, manifest, no_zip=a.no_zip)
    return 0


def build_legacy_pack(a: argparse.Namespace) -> int:
    vendored = sorted({x["source"] for k in ("files", "extracts") for x in json.loads(VENDOR.read_text(encoding="utf-8"))[k]})
    dirty = git("status", "--porcelain", "--", "evaluation/starter", "evaluation/engine", *vendored)
    if dirty and not a.allow_dirty:
        raise SystemExit("the pack's source is not committed, so its manifest could not name the commit it was built from:\n" + dirty + "\n(commit it, or pass --allow-dirty for a trial build)")
    a.out.mkdir(parents=True, exist_ok=True)
    pack = a.out / "forshor-challenge-starter"
    if pack.exists():
        shutil.rmtree(pack)
    _copy_pack_tree(pack)
    copy_engine(pack / "engine")
    print(f"local paths scrubbed in {scrub_paths(pack)} files; archive ids scrubbed from {scrub_archive_ids(pack)} engine source files")
    print(f"engine wording: {reword_engine(pack)} passages reworded")
    rules = vendor_rules(pack, a.python)
    print(f"pricing rules: {len(rules['files'])} files from the repository, engine model {rules['epoch']}")
    origins = {"pack": "evaluation/starter/pack (hand-written)", "engine": f"evaluation/engine at {git('rev-parse', '--short', 'HEAD')} (tests, caches excluded)",
               "rules": {"epoch": rules["epoch"], "files": rules["files"]}}

    env = {**os.environ, "PYTHONDONTWRITEBYTECODE": "1"}
    run = lambda *c: subprocess.run([a.python, "-B", str(pack / "starter.py"), *c], cwd=pack, env=env, check=True, capture_output=True, text=True)
    gen = write_starting_inputs(pack, a.python)
    snap = snapshot(a.seed) if a.seed else starting_snapshot(pack, a.python)
    (pack / "examples" / "board_snapshot.json").write_text(json.dumps(snap, indent=1) + "\n", encoding="utf-8")
    (pack / "examples" / "starting_pp.Policy.lean").write_text(run("template", "examples/starting_pp.policy.json").stdout, encoding="utf-8")
    (pack / "examples" / "starting_ptp.Policy.lean").write_text(run("template", "examples/starting_ptp.policy.json").stdout, encoding="utf-8")
    write_ptp_template(pack, gen)
    for mode, name in (("pp", "phase-product"), ("ptp", "phase-triple-product")):
        example = run("template", f"examples/starting_{mode}.policy.json", "--ancilla-free").stdout
        (pack / "templates" / f"ancilla-free-{name}.Policy.lean").write_text(example, encoding="utf-8")
    for name, policy in (("pp_policy", "templates/pp_policy.json"), ("ptp_policy", "templates/ptp_policy.json")):
        (pack / "templates" / f"{name}.lean-input.json").write_text(run("lean-input", policy).stdout, encoding="utf-8")
    run("examples", "--write-expected", "--legacy-compat")
    check = subprocess.run([a.python, "-B", str(pack / "starter.py"), "examples", "--check", "--legacy-compat"], cwd=pack, env=env, capture_output=True, text=True)
    if check.returncode != 0:
        print(check.stdout[-2000:], check.stderr[-2000:])
        raise SystemExit("the pack's own examples do not match the outputs it just pinned")

    manifest = {"schema": "forshor-starter.manifest/1", "mode": "legacy-engine", "built": snap["built"], "forshorPin": snap["forshorPin"],
                "epoch_input_updatedAt": snap["updatedAt"], "exporter_commit": git("rev-parse", "HEAD"),
                "engine_revision": git("log", "-1", "--format=%H", "--", "evaluation/engine"), "origins": origins,
                "archive": "none: the pack's engine/data holds only the KMY (2024) tables"}
    _finalize_pack(pack, a.out, manifest, no_zip=a.no_zip)
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--legacy-engine", action="store_true", help="build the historical Epoch ab1f8887b1b50e56 pack with vendored evaluation/engine")
    ap.add_argument("--binary", type=Path, help="optional ForShor-Rust binary to pin examples/expected_rust/*.json in default mode")
    ap.add_argument("--seed", type=Path, help="[--legacy-engine] a results seed (`--kmy-only`) for board_snapshot.json")
    ap.add_argument("--out", type=Path, default=REPO / "dist-starter", help="output directory (default: dist-starter/ at the repo root)")
    ap.add_argument("--no-zip", action="store_true")
    ap.add_argument("--allow-dirty", action="store_true", help="build from uncommitted source (a trial; the manifest's commit will not describe it)")
    ap.add_argument("--python", default=sys.executable, help="python interpreter for pinning example outputs")
    a = ap.parse_args(argv)
    if a.legacy_engine:
        return build_legacy_pack(a)
    return build_rust_pack(a)


if __name__ == "__main__":
    raise SystemExit(main())
