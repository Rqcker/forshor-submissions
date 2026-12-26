#!/usr/bin/env python3
"""Operator epoch migration: ask the publisher to move the live board to the ForShor-Rust epoch pinned on main.

The publisher re-keys the bundle that is live when it is called and checks full parity (every submission, row, Q, T, rank and
attribution) before it writes anything; this script only sends the pinned model and the two epochs it must find. A dry run
(the default) writes nothing and returns the parity report. Run from `publish-results.yml` (workflow_dispatch on main).

  python3 -I scripts/ci/migrate_epoch.py [--real]      # PUBLISHER_URL, PUBLISHER_TOKEN; summary to GITHUB_STEP_SUMMARY

A re-pricing migration (a release that changes prices) moves every row to the price the pinned release gives it. Its input
(`forshor.reprice-epoch-input/v2`, built off-site from the live snapshot and the pinned release, tens of MB) is staged in the
publisher first (`POST /v2/migrate-epoch/stage`); this script then names it by digest and names the live snapshot it was built
from, and the publisher checks every row, submission and attribution again before any write:

  REPRICE_INPUT_SHA256=<64 hex> REPRICE_LEGACY_SNAPSHOT=<64 hex> python3 -I scripts/ci/migrate_epoch.py [--real]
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


HEX64 = __import__("re").compile(r"^[0-9a-f]{64}$")


def build_reprice_request(dry_run: bool, input_sha256: str, legacy_snapshot: str, pin_path: Path | None = None) -> dict:
    """A re-pricing migration to the pinned release: the staged input (by digest) and the live epoch and snapshot it replaces."""
    if not HEX64.match(input_sha256 or "") or not HEX64.match(legacy_snapshot or ""):
        raise ValueError("a re-pricing migration needs the staged input's sha256 and the live snapshot id (64 lowercase hex each)")
    preserve = build_request(dry_run, pin_path)
    return {"schema": "forshor.reprice-epoch/v2", "mode": "reprice", "expectedLegacyEpoch": preserve["expectedLegacyEpoch"],
            "expectedLegacySnapshot": legacy_snapshot, "expectedTargetEpoch": preserve["expectedTargetEpoch"],
            "inputSha256": input_sha256, "dryRun": bool(dry_run), "_model": preserve["model"]}


def post(url: str, token: str, body: dict, timeout: float = 330) -> tuple[int, dict]:
    body = {k: v for k, v in body.items() if not k.startswith("_")}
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
    model = request.get("model") or request["_model"]
    kind = "Re-pricing epoch migration" if request.get("mode") == "reprice" else "Epoch migration"
    lines = [f"## {kind} ({mode}): {request['expectedLegacyEpoch']} -> {request['expectedTargetEpoch']}", "",
             f"ForShor-Rust {model['forshorRust']['version']} (`{model['forshorRust']['commit'][:12]}`), HTTP {status}", ""]
    if status != 200:
        lines += ["**Refused; nothing was changed by this call.**", "", f"Reason: `{result.get('reason', result.get('error', '?'))}`"]
        return "\n".join(lines) + "\n"
    if request.get("mode") == "reprice":
        r = result.get("repricing") or {}
        lines += [f"- migrated: **{result.get('migrated')}**; input `{request['inputSha256']}`; from snapshot `{request['expectedLegacySnapshot']}`",
                  f"- rows: {r.get('rows')}; submissions: {r.get('submissions')}; prices changed: {r.get('pricesChanged')}; "
                  f"archived prices: {r.get('archivedPrices')}; refused: {r.get('refused')}; stranded: {r.get('stranded')}",
                  f"- uploaded: {len(result.get('uploadedPaths') or [])}"]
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
        sha, snap = os.environ.get("REPRICE_INPUT_SHA256", "").strip(), os.environ.get("REPRICE_LEGACY_SNAPSHOT", "").strip()
        request = build_reprice_request(not args.real, sha, snap) if (sha or snap) else build_request(dry_run=not args.real)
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
    status, result = post(os.environ["PUBLISHER_URL"], os.environ["PUBLISHER_TOKEN"], request,
                          timeout=600 if request.get("mode") == "reprice" else 330)
    text = summary(status, request, result)
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as out:
            out.write(text)
    print(text)
    Path("migration-result.json").write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    return 0 if status == 200 else 1


if __name__ == "__main__":
    raise SystemExit(main())
