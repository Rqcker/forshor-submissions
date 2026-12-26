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

# The live epoch this migration replaces: the ForShor-Rust epoch of the v1.0.1 model (served by its compatible releases
# v1.0.2 and then v1.0.3, which supersedes it), which replaced the Lean epoch ab1f8887b1b50e56. A publisher that holds any other live epoch refuses the call.
# Every Rust model still names the Lean epoch it descends from (`model.legacyEpoch`, epoch_rust.LEGACY_EPOCH).
EXPECTED_LIVE_EPOCH = "ea4e888f79dda488"
# Kept for readers of the earlier constant: the root of the Rust lineage, not the epoch this call moves from.
EXPECTED_LEGACY_EPOCH = epoch_rust.LEGACY_EPOCH


class PlaceholderPin(ValueError):
    """The pin still carries a value only the owner or the published release can supply."""


def require_release_pin(pin: dict) -> None:
    """Refuse to migrate to a model built from placeholders: its epoch would name a binary nobody published."""
    left = list(pin.get("ownerPlaceholders") or [])
    left += [f"targets.{t}.sha256Placeholder" for t, spec in (pin.get("targets") or {}).items()
             if isinstance(spec, dict) and spec.get("sha256Placeholder") and f"targets.{t}.sha256Placeholder" not in left]
    for key in ("commitPlaceholder", "editionPlaceholder"):
        if pin.get(key):
            left.append(key)
    # A value still written as a placeholder counts whether or not `ownerPlaceholders` lists it.
    def literal(value, where):
        if isinstance(value, dict):
            for k, v in value.items():
                literal(v, f"{where}.{k}" if where else k)
        elif isinstance(value, list):
            for i, v in enumerate(value):
                literal(v, f"{where}[{i}]")
        elif isinstance(value, str) and "OWNER-PLACEHOLDER" in value and not where.startswith("ownerPlaceholders"):
            left.append(where)
    literal(pin, "")
    if left:
        raise PlaceholderPin("the pin still carries owner placeholders (" + ", ".join(sorted(set(left))) + "): fill them "
                             "from the published release and remove `ownerPlaceholders` before migrating")


def build_request(dry_run: bool, pin_path: Path | None = None) -> dict:
    """The request body: the model the pin on this checkout describes, and the epochs it must move between."""
    pin = epoch_rust.load_pin(pin_path)
    require_release_pin(pin)
    model = epoch_rust.forshor_rust_model(pin)
    if model["legacyEpoch"] != epoch_rust.LEGACY_EPOCH:
        raise ValueError(f"pinned model descends from {model['legacyEpoch']}, expected {epoch_rust.LEGACY_EPOCH}")
    target = epoch_rust.epoch_of(model)
    if target == EXPECTED_LIVE_EPOCH:
        raise ValueError(f"the pinned model is the live epoch {EXPECTED_LIVE_EPOCH}: there is nothing to migrate")
    return {"schema": "forshor.migrate-epoch/v2", "model": model, "expectedLegacyEpoch": EXPECTED_LIVE_EPOCH,
            "expectedTargetEpoch": target, "dryRun": bool(dry_run)}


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
    try:
        request = build_request(dry_run=not args.real)
    except ValueError as error:   # a placeholder pin or a model that is not a migration: nothing is sent
        text = f"## Epoch migration not sent\n\n**Refused before calling the publisher; nothing was changed.**\n\nReason: `{error}`\n"
        if os.environ.get("GITHUB_STEP_SUMMARY"):
            with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as out:
                out.write(text)
        print(text)
        Path("migration-result.json").write_text(json.dumps({"sent": False, "reason": str(error)}, indent=2) + "\n", encoding="utf-8")
        return 1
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
