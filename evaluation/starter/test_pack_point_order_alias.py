#!/usr/bin/env python3
"""`starter.py` accepts the site's `pointOrder` spelling as well as `point_order`.

    python test_pack_point_order_alias.py PACK_DIR [--python PY]
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path


def run_check(pack: Path, python: str = sys.executable) -> list[str]:
    pack = pack.resolve()
    tmp = Path(tempfile.mkdtemp())
    bad: list[str] = []
    env = {**os.environ, "PYTHONDONTWRITEBYTECODE": "1"}

    def run(policy: dict, name: str):
        f = tmp / f"{name}.json"
        f.write_text(json.dumps(policy))
        out = tmp / f"{name}.out.json"
        r = subprocess.run([python, "-I", "-B", str(pack / "starter.py"), "price", str(f), "--no-full", "--json", str(out)],
                           capture_output=True, text=True, cwd=pack, env=env)
        return r, (json.loads(out.read_text()) if r.returncode == 0 and out.exists() else None)

    def respell(policy: dict, key_from: str, key_to: str) -> dict:
        p = json.loads(json.dumps(policy))
        for b in p["bands"]:
            b[key_to] = b.pop(key_from)
        return p

    for template in ("pp_policy.json", "ptp_policy.json"):
        base = json.loads((pack / "templates" / template).read_text())
        snake_run, snake = run(base, f"{template}.snake")
        camel_run, camel = run(respell(base, "point_order", "pointOrder"), f"{template}.camel")
        if snake is None:
            bad.append(f"{template}: the snake_case template does not price: {snake_run.stderr.strip()[-200:]}")
            continue
        if camel is None:
            bad.append(f"{template}: the pointOrder spelling does not price: {camel_run.stderr.strip()[-200:]}")
            continue
        for o in (snake, camel):
            o["input"] = None
        if snake != camel:
            bad.append(f"{template}: the two spellings priced differently")

        conflict = respell(base, "point_order", "pointOrder")
        conflict["bands"][0]["point_order"] = base["bands"][0]["point_order"][:-1]
        r, _ = run(conflict, f"{template}.conflict")
        if r.returncode == 0 or "pointOrder" not in (r.stdout + r.stderr):
            bad.append(f"{template}: a band with both spellings and different values was not refused")

        neither = respell(base, "point_order", "something_else")
        r, _ = run(neither, f"{template}.neither")
        if r.returncode == 0:
            bad.append(f"{template}: a band with no point order was accepted")

    print("point_order alias: " + ("FAILED\n  " + "\n  ".join(bad) if bad else "ok (pointOrder and point_order price identically; a conflict and a missing key are refused)"))
    return bad


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("pack", type=Path)
    ap.add_argument("--python", default=sys.executable)
    a = ap.parse_args(argv)
    return 1 if run_check(a.pack, a.python) else 0


if __name__ == "__main__":
    raise SystemExit(main())
