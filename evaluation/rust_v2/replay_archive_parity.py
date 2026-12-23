#!/usr/bin/env python3
"""Full archive parity replay harness for the zero-downtime epoch cutover.

Compares every `(board, delta)` pair across a baseline snapshot and a replayed
ForShor-Rust snapshot (or live CLI replay), asserting:
  - exact row count parity (0 lost rows, 0 extra rows)
  - exact row ID set parity
  - `ΔQ == 0` for every row
  - `|ΔT| / max(1, |T|) <= 1e-12` for every row
  - exact rank order parity (`0` rank swaps)
  - exact attribution parity (`name`, `origin`, `pullRequestUrl`, `submissionId`, `overflow`, `tKind`)
  - optional 100% Qualtran `forshor.circuit_ir/v1` `Δ == 0` cross-check.
"""
from __future__ import annotations

import argparse
import json
import math
from pathlib import Path
import sys
from typing import Any, Dict, List, Optional, Tuple

sys.dont_write_bytecode = True

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import qualtran_crosscheck  # noqa: E402

BOARDS = ("pp", "ptp", "full")
DELTAS = ("1e-2", "3e-4", "1e-4", "1e-6")
DEFAULT_REL_TOL = 1e-12
ATTRIBUTION_FIELDS = ("name", "origin", "pullRequestUrl", "submissionId", "overflow", "tKind")


def _extract_board_rows(snapshot: Dict[str, Any]) -> Dict[Tuple[str, str], List[Dict[str, Any]]]:
    """Normalize either a `BundleV2` (`boards` keyed by path/board-delta) or `epoch-input/v2` (`rows`)."""
    out: Dict[Tuple[str, str], List[Dict[str, Any]]] = {}
    if isinstance(snapshot.get("rows"), dict):
        for key, rows in snapshot["rows"].items():
            if "/" in key:
                b, d = key.split("/", 1)
                out[(b, d)] = list(rows)
        return out
    if isinstance(snapshot.get("boards"), dict):
        for _, doc in snapshot["boards"].items():
            if isinstance(doc, dict) and doc.get("board") and doc.get("delta") and isinstance(doc.get("rows"), list):
                out[(str(doc["board"]), str(doc["delta"]))] = list(doc["rows"])
        return out
    raise ValueError("snapshot must contain either a 'rows' mapping or a 'boards' mapping")


def _rank_key(row: Dict[str, Any]) -> Tuple[float, int, str]:
    return (float(row["T"]), int(row["qubits"]), str(row["rowId"]))


def _attribution_of(row: Dict[str, Any]) -> Dict[str, Any]:
    return {field: row.get(field) for field in ATTRIBUTION_FIELDS}


def compare_snapshots(
    baseline: Dict[str, Any],
    replayed: Dict[str, Any],
    *,
    rel_tol: float = DEFAULT_REL_TOL,
    circuit_irs: Optional[Dict[str, Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    """Compare `replayed` against `baseline` across every `(board, delta)` pair."""
    base_rows = _extract_board_rows(baseline)
    rep_rows = _extract_board_rows(replayed)

    all_keys = sorted(set(base_rows.keys()) | set(rep_rows.keys()))
    findings: List[Dict[str, Any]] = []
    per_board_delta: Dict[str, Dict[str, Any]] = {}
    total_rows_checked = 0
    max_rel_t_err = 0.0
    max_abs_q_err = 0

    for bd in all_keys:
        board, delta = bd
        label = f"{board}/{delta}"
        b_list = base_rows.get(bd)
        r_list = rep_rows.get(bd)
        if b_list is None:
            findings.append({"boardDelta": label, "kind": "extra_board_delta", "detail": f"replayed has unexpected {label}"})
            continue
        if r_list is None:
            findings.append({"boardDelta": label, "kind": "missing_board_delta", "detail": f"replayed is missing {label}"})
            continue

        b_by_id = {str(r["rowId"]): r for r in b_list}
        r_by_id = {str(r["rowId"]): r for r in r_list}
        if len(b_by_id) != len(b_list):
            findings.append({"boardDelta": label, "kind": "baseline_duplicate_row_id", "detail": f"duplicate rowId in baseline {label}"})
        if len(r_by_id) != len(r_list):
            findings.append({"boardDelta": label, "kind": "replayed_duplicate_row_id", "detail": f"duplicate rowId in replayed {label}"})

        if len(b_list) != len(r_list):
            findings.append({
                "boardDelta": label,
                "kind": "row_count_mismatch",
                "baselineCount": len(b_list),
                "replayedCount": len(r_list),
            })

        missing_ids = sorted(set(b_by_id) - set(r_by_id))
        extra_ids = sorted(set(r_by_id) - set(b_by_id))
        if missing_ids:
            findings.append({"boardDelta": label, "kind": "missing_rows", "ids": missing_ids})
        if extra_ids:
            findings.append({"boardDelta": label, "kind": "extra_rows", "ids": extra_ids})

        bd_max_rel_t = 0.0
        bd_q_mismatches = 0
        bd_t_mismatches = 0
        bd_attr_mismatches = 0

        for rid in sorted(set(b_by_id) & set(r_by_id)):
            total_rows_checked += 1
            br, rr = b_by_id[rid], r_by_id[rid]
            bq, rq = int(br["qubits"]), int(rr["qubits"])
            dq = abs(rq - bq)
            if dq > max_abs_q_err:
                max_abs_q_err = dq
            if dq != 0:
                bd_q_mismatches += 1
                findings.append({
                    "boardDelta": label,
                    "kind": "qubits_mismatch",
                    "rowId": rid,
                    "baselineQ": bq,
                    "replayedQ": rq,
                    "deltaQ": rq - bq,
                })

            bt, rt = float(br["T"]), float(rr["T"])
            if not (math.isfinite(bt) and math.isfinite(rt)):
                bd_t_mismatches += 1
                findings.append({
                    "boardDelta": label,
                    "kind": "t_non_finite",
                    "rowId": rid,
                    "baselineT": bt,
                    "replayedT": rt,
                })
            else:
                denom = max(1.0, abs(bt))
                rel = abs(rt - bt) / denom
                if rel > bd_max_rel_t:
                    bd_max_rel_t = rel
                if rel > max_rel_t_err:
                    max_rel_t_err = rel
                if rel > rel_tol:
                    bd_t_mismatches += 1
                    findings.append({
                        "boardDelta": label,
                        "kind": "t_mismatch",
                        "rowId": rid,
                        "baselineT": bt,
                        "replayedT": rt,
                        "relDelta": rel,
                        "relTol": rel_tol,
                    })

            b_attr = _attribution_of(br)
            r_attr = _attribution_of(rr)
            if b_attr != r_attr:
                bd_attr_mismatches += 1
                findings.append({
                    "boardDelta": label,
                    "kind": "attribution_mismatch",
                    "rowId": rid,
                    "baseline": b_attr,
                    "replayed": r_attr,
                })

        # Rank order check on common rows (if exact sets match, this checks global rank order)
        base_order = [str(r["rowId"]) for r in sorted(b_list, key=_rank_key)]
        rep_order = [str(r["rowId"]) for r in sorted(r_list, key=_rank_key)]
        rank_swaps = 0
        if set(base_order) == set(rep_order) and base_order != rep_order:
            rank_swaps = sum(1 for a, b in zip(base_order, rep_order) if a != b)
            findings.append({
                "boardDelta": label,
                "kind": "rank_order_mismatch",
                "positionsDiffering": rank_swaps,
                "baselineOrder": base_order,
                "replayedOrder": rep_order,
            })

        per_board_delta[label] = {
            "baselineRows": len(b_list),
            "replayedRows": len(r_list),
            "missingIds": len(missing_ids),
            "extraIds": len(extra_ids),
            "qMismatches": bd_q_mismatches,
            "tMismatches": bd_t_mismatches,
            "attributionMismatches": bd_attr_mismatches,
            "rankPositionsDiffering": rank_swaps,
            "maxRelTDelta": bd_max_rel_t,
        }

    # Optional submission-level contributor attribution parity
    base_subs = baseline.get("submissions")
    rep_subs = replayed.get("submissions")
    if isinstance(base_subs, list) and isinstance(rep_subs, list):
        b_sub_map = {str(s["id"]): s for s in base_subs}
        r_sub_map = {str(s["id"]): s for s in rep_subs}
        if set(b_sub_map) != set(r_sub_map):
            findings.append({
                "kind": "submission_id_set_mismatch",
                "missing": sorted(set(b_sub_map) - set(r_sub_map)),
                "extra": sorted(set(r_sub_map) - set(b_sub_map)),
            })
        for sid in sorted(set(b_sub_map) & set(r_sub_map)):
            if b_sub_map[sid].get("contributors") != r_sub_map[sid].get("contributors"):
                findings.append({
                    "kind": "submission_contributors_mismatch",
                    "submissionId": sid,
                    "baseline": b_sub_map[sid].get("contributors"),
                    "replayed": r_sub_map[sid].get("contributors"),
                })

    # Optional Qualtran CircuitIr parity checks
    qualtran_checked = 0
    if circuit_irs:
        for row_key, ir_doc in sorted(circuit_irs.items()):
            try:
                qualtran_crosscheck.verify_circuit_ir(ir_doc)
                qualtran_checked += 1
            except qualtran_crosscheck.QualtranCrosscheckError as err:
                findings.append({
                    "kind": "qualtran_ir_mismatch",
                    "rowKey": row_key,
                    "code": err.code,
                    "detail": err.detail,
                })

    return {
        "schema": "forshor.archive-parity-report/v1",
        "ok": len(findings) == 0,
        "boardDeltaPairs": len(all_keys),
        "totalRowsChecked": total_rows_checked,
        "maxAbsQDelta": max_abs_q_err,
        "maxRelTDelta": max_rel_t_err,
        "relTol": rel_tol,
        "qualtranChecked": qualtran_checked,
        "findingCount": len(findings),
        "findings": findings,
        "perBoardDelta": per_board_delta,
    }


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--baseline", required=True, type=Path, help="Baseline snapshot JSON (frozen ab1f8887b1b50e56)")
    ap.add_argument("--replayed", required=True, type=Path, help="Replayed ForShor-Rust snapshot JSON")
    ap.add_argument("--circuit-irs", type=Path, default=None, help="Optional JSON mapping rowKey -> circuit_ir")
    ap.add_argument("--rel-tol", type=float, default=DEFAULT_REL_TOL)
    ap.add_argument("--out", type=Path, default=None, help="Optional output path for JSON parity report")
    args = ap.parse_args(argv)

    base = json.loads(args.baseline.read_text(encoding="utf-8"))
    rep = json.loads(args.replayed.read_text(encoding="utf-8"))
    irs = json.loads(args.circuit_irs.read_text(encoding="utf-8")) if args.circuit_irs else None
    report = compare_snapshots(base, rep, rel_tol=args.rel_tol, circuit_irs=irs)

    rendered = json.dumps(report, indent=2, sort_keys=True) + "\n"
    if args.out is not None:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(rendered, encoding="utf-8")
    else:
        sys.stdout.write(rendered)
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
