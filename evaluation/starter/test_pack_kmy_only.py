#!/usr/bin/env python3
"""The pack starts from the KMY (2024) tables and gives away nothing of the archive.

    python test_pack_kmy_only.py PACK_ZIP [--python PY]

Run it from a checkout of this repository (it needs the repository's own engine data to know what the archive is).
Supports both default lightweight ForShor-Rust packs (no vendored `engine/`) and `--legacy-engine` packs.
Exit status 1 on any failure.
"""
from __future__ import annotations

import argparse
import glob
import json
import os
import re
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
ENGINE = REPO / "evaluation" / "engine"
DATA = ENGINE / "data"


def norm_op(o):
    if isinstance(o, dict):
        n = o.get("op")
        if n == "addScaled":
            return ("addScaled", o["dst"], o["src"], -1 if o.get("negSrc") else 1, o["shift"])
        if n in ("shiftL", "shiftR"):
            return (n, o.get("i", o.get("reg")), o.get("n", o.get("shift", o.get("by"))))
        if n in ("negate", "phaseProduct"):
            return (n, o.get("i"))
        return None
    if isinstance(o, list) and o and isinstance(o[0], str):
        if o[0] == "addScaled":
            return ("addScaled", o[1], o[2], -1 if (o[3] is True or o[3] == -1) else 1, o[4])
        if o[0] in ("shiftL", "shiftR"):
            return (o[0], o[1], o[2])
        if o[0] in ("negate", "phaseProduct"):
            return (o[0], o[1])
    if isinstance(o, list) and o and type(o[0]) is int:
        if o[0] == 3 and len(o) == 5:
            return ("addScaled", o[1], o[2], -1 if o[3] else 1, o[4])
        if o[0] == 0 and len(o) == 3:
            return ("shiftL", o[1], o[2])
        if o[0] == 1 and len(o) == 3:
            return ("shiftR", o[1], o[2])
        if o[0] == 2 and len(o) == 2:
            return ("negate", o[1])
        if o[0] == 4 and len(o) == 2:
            return ("phaseProduct", o[1])
    return None


def op_sequence(ops):
    out = tuple(norm_op(o) for o in ops)
    return out if len(out) >= 4 and None not in out else None


def lean_sequences(text):
    seqs = []
    for m in re.finditer(r"def\s+\w+Ops\s*:\s*Prog[^:]*:=\s*\[(.*?)\]\s*\n\s*\n", text, re.S):
        ops = []
        for line in re.split(r"\n\s*,\s*|\[\s*|\n", m.group(1)):
            mm = re.match(r"\s*valid_ops\.(\w+)\s*(.*)", line)
            if not mm:
                continue
            name, args = mm.group(1), mm.group(2).split()
            if name == "addScaled":
                ops.append(("addScaled", int(args[0]), int(args[1]), -1 if args[2] == "true" else 1, int(args[3])))
            elif name in ("shiftL", "shiftR"):
                ops.append((name, int(args[0]), int(args[1])))
            elif name in ("negate", "phaseProduct"):
                ops.append((name, int(args[0])))
        if len(ops) >= 4:
            seqs.append(tuple(ops))
    return seqs


def run_check(zip_path: Path, python: str = sys.executable) -> list[str]:
    bad: list[str] = []

    def fail(msg):
        bad.append(msg)

    if str(ENGINE) not in sys.path:
        sys.path.insert(0, str(ENGINE))
    import site_engine  # noqa: F401
    from site_engine import library as lib
    from tcost import tables as tt

    kmy = {r["table"].digest: r["id"] for r in lib.kmy_tables()}
    secrets = {}
    for s in lib.submissions():
        secrets[s.id] = "archive submission id"
        secrets[s.sha] = "archive submission sha"
        for d in s.tables:
            if d not in kmy:
                secrets[d] = "archive table digest"
    for r in lib.personal_tables():
        if r["table"].digest not in kmy:
            secrets[r["table"].digest] = "DP-library table digest"
        secrets[r["id"]] = "DP-library id"
    for d in sorted(glob.glob(str(DATA / "forshor_submitted" / "S*"))):
        if re.fullmatch(r"S[0-9a-f]{12}", Path(d).name):
            secrets[Path(d).name] = "seeded planner policy id"
    for kind in ("sto_archive", "sto_accepted", "sto_submitted"):
        for d in glob.glob(str(DATA / kind / "*")):
            if re.fullmatch(r"P?[0-9a-f]{12,64}", Path(d).name):
                secrets[Path(d).name.lstrip("P")] = "archive directory name"
    secrets = {k: v for k, v in secrets.items() if len(k) >= 10}
    print(f"looking for {len(secrets)} archive identifiers in the pack")

    tmp = Path(tempfile.mkdtemp())
    zipfile.ZipFile(zip_path).extractall(tmp)
    pack = tmp / "forshor-challenge-starter"
    has_legacy_engine = (pack / "engine").is_dir()

    # 1. nothing of the archive anywhere in the pack
    files = [f for f in sorted(pack.rglob("*")) if f.is_file()]
    for f in files:
        text = f.read_text(errors="ignore")
        for k, what in secrets.items():
            if k in text:
                fail(f"{f.relative_to(pack)}: contains a {what} ({k[:16]}...)")
        if "BestKnown" in f.name:
            fail(f"{f.relative_to(pack)}: BestKnown is the archive's champion list")

    env = {**os.environ, "PYTHONDONTWRITEBYTECODE": "1"}
    if has_legacy_engine:
        # 2. the data directory is KMY's tables only
        data = pack / "engine" / "data"
        want = {"kmy_tables", "personal_tables", "README.md"}
        got = {p.name for p in data.iterdir()}
        if got != want:
            fail(f"engine/data holds {sorted(got)}, expected {sorted(want)}")
        if json.loads((data / "personal_tables" / "tables.json").read_text()) != []:
            fail("engine/data/personal_tables/tables.json is not an empty list")
        if json.loads((data / "kmy_tables" / "operations.json").read_text()) != json.loads((DATA / "kmy_tables" / "operations.json").read_text()):
            fail("the pack's KMY tables differ from the repository's")
        probe = subprocess.run([python, "-B", "-c", (
            "import sys; sys.path.insert(0, 'engine'); import site_engine\n"
            "from site_engine import library as lib\n"
            "print(len(lib.submissions()), len(lib.personal_tables()), len(lib.kmy_tables()), len(lib.champion_tables()))")],
            cwd=pack, env=env, capture_output=True, text=True)
        if probe.returncode != 0 or probe.stdout.split() != ["0", "0", "3", "0"]:
            fail(f"the pack's library should hold 0 archive submissions, 0 DP tables, 3 KMY tables and 0 champions: {probe.stdout.strip()} {probe.stderr[-200:]}")

        # 3. every policy file uses KMY's tables
        for f in sorted((pack / "examples").glob("*.policy.json")) + sorted((pack / "templates").glob("*_policy.json")):
            doc = json.loads(f.read_text())
            if "bands" not in doc or not isinstance(doc["bands"], list) or not doc["bands"] or "operations" not in doc["bands"][0]:
                continue
            for P in tt.checked_policies(tt.policy_docs(doc)):
                for b in P.bands:
                    if b.table.digest not in kmy:
                        fail(f"{f.relative_to(pack)}: a band uses a table that is not one of KMY's")
        for lean in ("starting_pp.Policy.lean", "starting_ptp.Policy.lean"):
            if not (pack / "examples" / lean).is_file():
                fail(f"examples/{lean} is missing")

    # 3b. no table of the archive or DP library hides under another name (checks JSON, native ops, and Lean)
    kmy_seqs = {op_sequence([list(o) for o in r["table"].to_json()["operations"]]) for r in lib.kmy_tables()}
    archive_seqs = {}
    for s_ in lib.submissions():
        for T in s_.tables.values():
            archive_seqs.setdefault(op_sequence([list(o) for o in T.to_json()["operations"]]), f"archive {s_.id}")
    for r in lib.personal_tables():
        archive_seqs.setdefault(op_sequence([list(o) for o in r["table"].to_json()["operations"]]), f"DP {r['id']}")
    archive_seqs = {k: v for k, v in archive_seqs.items() if k is not None and k not in kmy_seqs}

    def scan_json(o, rel):
        if isinstance(o, list):
            sq = op_sequence(o)
            if sq in archive_seqs:
                fail(f"{rel}: a table equal to {archive_seqs[sq]} (same operations)")
            for v in o:
                scan_json(v, rel)
        elif isinstance(o, dict):
            for v in o.values():
                scan_json(v, rel)

    for f in files:
        rel = f.relative_to(pack)
        if "vendor" in rel.parts:
            continue
        if f.suffix == ".json":
            try:
                scan_json(json.loads(f.read_text()), str(rel))
            except ValueError:
                pass
        elif f.suffix == ".lean":
            for sq in lean_sequences(f.read_text()):
                if sq in archive_seqs:
                    fail(f"{rel}: a Lean table equal to {archive_seqs[sq]} (same operations)")

    # 4. the unzipped pack's own commands
    run = lambda *c: subprocess.run([python, "-B", "starter.py", *c], cwd=pack, env=env, capture_output=True, text=True)
    for tpl in ("pp_submission.json", "ptp_submission.json", "full_design_submission.json", "tree_submission.json", "ancilla_free_submission.json"):
        r = run("emit", f"templates/{tpl}")
        if r.returncode != 0:
            fail(f"starter.py emit templates/{tpl}: {r.stderr[-300:]}")
    if has_legacy_engine:
        r = run("examples", "--check", "--legacy-compat")
        if r.returncode != 0 or "every example matches its pinned output" not in r.stdout:
            fail("starter.py examples --check --legacy-compat: " + (r.stdout[-400:] + r.stderr[-400:]))
        out = tmp / "starting.json"
        r = run("price", "examples/starting_pp.policy.json", "--legacy-compat", "--json", str(out))
        if r.returncode != 0:
            fail("starter.py price on the PhaseProduct starting policy: " + r.stderr[-300:])
        else:
            got = json.loads(out.read_text())["policies"][0]
            rank = got["board"]["rank_on_board"]
            if not rank or rank["rank"] != 2 or rank["of"] != 2:
                fail(f"the starting policy should tie with the snapshot's one row and rank after it (rank 2 of 2), got {rank}")
        r = run("template", "examples/starting_pp.policy.json")
        if r.returncode != 0 or "namespace PolicySubmission" not in r.stdout:
            fail("starter.py template did not write a PhaseProduct submission file: " + r.stderr[-300:])
        r = run("template", "examples/starting_ptp.policy.json")
        if r.returncode != 0 or "namespace PTPPolicySubmission" not in r.stdout:
            fail("starter.py template did not write a PhaseTripleProduct submission file: " + r.stderr[-300:])

    print(f"{len(files)} files checked; {len(bad)} problems")
    for b in bad:
        print("  ", b)
    return bad


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("zip", type=Path)
    ap.add_argument("--python", default=sys.executable)
    a = ap.parse_args(argv)
    return 1 if run_check(a.zip, a.python) else 0


if __name__ == "__main__":
    raise SystemExit(main())
