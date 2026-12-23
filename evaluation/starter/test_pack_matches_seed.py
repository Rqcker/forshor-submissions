#!/usr/bin/env python3
"""The pack prices every policy of the results seed to exactly the T and Q its rows show.

    python test_pack_matches_seed.py PACK_ZIP SEED_EPOCH_INPUT [--python PY]
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path


def run_check(zip_path: Path, seed_path: Path, python: str = sys.executable) -> list[str]:
    seed = json.loads(seed_path.read_text())
    rows = {(k.split("/")[0], r["rowId"]): r for k, rs in seed["rows"].items() if k.endswith("/1e-2") for r in rs}
    tmp = Path(tempfile.mkdtemp())
    zipfile.ZipFile(zip_path).extractall(tmp)
    pack = tmp / "forshor-challenge-starter"
    bad, checked = [], 0
    env = {**os.environ, "PYTHONDONTWRITEBYTECODE": "1"}
    for key, panel in sorted(seed["panels"].items()):
        if not key.endswith("-1e-2.json"):
            continue
        board, rid = panel["board"], panel["rowId"]
        pj = panel["policyJson"]
        doc = {"name": pj["name"], "mode": pj["mode"], "bands": [{"threshold": b["threshold"], "mode": b["mode"], "k": b["k"],
                                                                  "point_order": b["pointOrder"], "operations": b["operations"]} for b in pj["bands"]]}
        f = tmp / f"{board}-{rid}.policy.json"
        f.write_text(json.dumps(doc))
        out = tmp / f"{board}-{rid}.out.json"
        r = subprocess.run([python, "-B", str(pack / "starter.py"), "price", str(f), "--json", str(out), *([] if board == "full" else ["--no-full"])],
                           cwd=pack, env=env, capture_output=True, text=True)
        if r.returncode != 0:
            bad.append(f"{board} {rid}: starter.py failed: {r.stderr[-200:]}")
            continue
        got = json.loads(out.read_text())["policies"][0]
        row = rows[(board, rid)]
        t, q = (got["full_run"]["T"], got["full_run"]["qubits"]) if board == "full" else (got["board"]["T"], got["board"]["qubits"])
        ok = abs(t - row["T"]) <= 1e-9 * row["T"] and q == row["qubits"]
        checked += 1
        if not ok:
            bad.append(f"{board} {rid} ({row['name']}): pack T {t!r} Q {q} != seed row T {row['T']!r} Q {row['qubits']}")
    print(f"{checked} panels priced by the pack; {len(bad)} differ from the seed rows")
    for b in bad:
        print("  ", b)
    return bad


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("zip", type=Path)
    ap.add_argument("seed", type=Path)
    ap.add_argument("--python", default=sys.executable)
    a = ap.parse_args(argv)
    return 1 if run_check(a.zip, a.seed, a.python) else 0


if __name__ == "__main__":
    raise SystemExit(main())
