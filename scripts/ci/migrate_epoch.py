#!/usr/bin/env python3
"""Operator epoch migration: ask the publisher to move the live board to the ForShor-Rust epoch pinned on main.

The publisher re-keys the bundle that is live when it is called and checks full parity (every submission, row, Q, T, rank and
attribution) before it writes anything; this script only sends the pinned model and the two epochs it must find. A dry run
(the default) writes nothing and returns the parity report. Run from `publish-results.yml` (workflow_dispatch on main).

  python3 -I scripts/ci/migrate_epoch.py [--real]      # PUBLISHER_URL, PUBLISHER_TOKEN; summary to GITHUB_STEP_SUMMARY
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import sys
import urllib.error
import urllib.request

sys.dont_write_bytecode = True
REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "evaluation" / "rust_v2"))
import epoch_rust  # noqa: E402

# The live Lean epoch this migration replaces. A publisher that holds any other live epoch refuses the call.
EXPECTED_LEGACY_EPOCH = "ab1f8887b1b50e56"


def build_request(dry_run: bool, pin_path: Path | None = None) -> dict:
    """The request body: the model the pin on this checkout describes, and the epochs it must move between."""
    model = epoch_rust.forshor_rust_model(pin_path=pin_path)
    if model["legacyEpoch"] != EXPECTED_LEGACY_EPOCH:
        raise ValueError(f"pinned model migrates from {model['legacyEpoch']}, expected {EXPECTED_LEGACY_EPOCH}")
    return {"schema": "forshor.migrate-epoch/v2", "model": model, "expectedLegacyEpoch": EXPECTED_LEGACY_EPOCH,
            "expectedTargetEpoch": epoch_rust.epoch_of(model), "dryRun": bool(dry_run)}


def post(url: str, token: str, body: dict, timeout: float = 330) -> tuple[int, dict]:
    request = urllib.request.Request(url.rstrip("/") + "/v2/migrate-epoch", data=json.dumps(body).encode(), method="POST",
                                     headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return response.status, json.load(response)
    except urllib.error.HTTPError as error:
        try:
            return error.code, json.load(error)
        except ValueError:
            return error.code, {"error": f"HTTP {error.code}"}


def summary(status: int, request: dict, result: dict) -> str:
    mode = "Dry run" if request["dryRun"] else "Real run"
    lines = [f"## Epoch migration ({mode}): {request['expectedLegacyEpoch']} -> {request['expectedTargetEpoch']}", "",
             f"ForShor-Rust {request['model']['forshorRust']['version']} (`{request['model']['forshorRust']['commit'][:12]}`), HTTP {status}", ""]
    if status != 200:
        lines += ["**Refused; nothing was changed by this call.**", "", f"Reason: `{result.get('reason', result.get('error', '?'))}`"]
        return "\n".join(lines) + "\n"
    parity = result["parity"]
    lines += [f"- migrated: **{result['migrated']}** (pointer generation read: {result['generation']})",
              f"- legacy snapshot `{parity['legacySnapshotId']}`", f"- target snapshot `{parity['targetSnapshotId']}`",
              f"- submissions: {parity['submissionCount']}; immutable assets: {parity['assetCount']}; uploaded: {len(result['uploadedPaths'])}", "",
              "| board | delta | rows | max dQ | max rel dT | rank swaps |", "| --- | --- | ---: | ---: | ---: | ---: |"]
    for b in parity["boards"]:
        lines.append(f"| {b['board']} | {b['delta']} | {b['rowCount']} | {b['maxDeltaQ']} | {b['maxRelDeltaT']} | {b['rankSwaps']} |")
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--real", action="store_true", help="Write and move the pointer (default: dry run)")
    args = parser.parse_args(argv)
    request = build_request(dry_run=not args.real)
    print(json.dumps({"dryRun": request["dryRun"], "legacyEpoch": request["expectedLegacyEpoch"],
                      "targetEpoch": request["expectedTargetEpoch"]}))
    status, result = post(os.environ["PUBLISHER_URL"], os.environ["PUBLISHER_TOKEN"], request)
    text = summary(status, request, result)
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as out:
            out.write(text)
    print(text)
    Path("migration-result.json").write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    return 0 if status == 200 else 1


if __name__ == "__main__":
    raise SystemExit(main())
