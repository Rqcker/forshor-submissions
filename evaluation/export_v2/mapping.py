"""Engine output -> contract-v2 documents. The publisher's own fixture builder builds the same panels from the same raw engine
views, and `pytests/test_mapping.py` checks this module reproduces them exactly against a committed golden document."""
from __future__ import annotations

import re
from typing import Any, Dict, List, Optional

Raw = Dict[str, Any]
BOARDS = ("full", "pp", "ptp")
DELTA_KEYS = ("1e-2", "3e-4", "1e-4", "1e-6")
DELTA_VALUES = {"1e-2": 0.01, "3e-4": 3e-4, "1e-4": 1e-4, "1e-6": 1e-6}

#: The one delta the full-run QFT design surface is qualified at. A publish request
#: prices all four of `DELTA_KEYS`; the design applies to THIS panel and the other three are priced as the design-free
#: panels of the same policy that they are -- the same policy at a different precision, which is what every published
#: panel is -- rather than refusing the whole request. `pricing.price_views` and `request._build_request` share this name
#: so the scope is stated once.
DESIGN_DELTA = "1e-2"

#: The one delta an HRS-PP-hybrid submission's FULL-board row is priced, ranked and published at. Its error allowances
#: (the approximate CT's cuts, the comparator term, the design families) are held to this delta's rotation pool only, so
#: the hybrid has no full-board row at the other three deltas -- no substitute price there, design-free or otherwise.
#: Its PhaseProduct rows are priced at all four deltas as for every PhaseProduct policy.
HYBRID_DELTA = DESIGN_DELTA

#: The numbers a board shows for a row, and so the only ones an overlay can override in `ranked_price_of`. An overlay
#: that prices some of them (the QFT projection prices `T`) leaves the rest at the engine's; one that prices none of
#: them cannot move a published row at all.
SHOWN = ("T", "qubits")


def ladder_of(label: str) -> List[Dict[str, Optional[int]]]:
    """'2048:8 -> 279:3 -> 35:leaf' -> [{width, k}], with k None for the base case."""
    out = []
    for part in label.split(" -> "):
        width, k = part.split(":")
        out.append({"width": int(width), "k": None if k == "leaf" else int(k)})
    return out


def _static_layout(s: Optional[Raw]) -> Optional[Raw]:
    return None if not s else {"w": s["w"], "reserveX": s["reserve_x"], "reserveZ": s["reserve_z"], "qubits": s["qubits"]}


def _full_check(c: Raw) -> Raw:
    return {"T": c["T"], "TBase": c["T_base"], "rotations": c["rotations"], "tPerRotation": c["T_per_rotation"],
            "eps": c["eps"], "label": c["label"]}


def _table_step(x: Raw) -> Raw:
    return {"W": x["W"], "k": x.get("k"), "table": x.get("table"), "digest": x.get("digest")}


# The full run's qubit count is the live-qubit peak, not the static layout. The publisher's fixture builder carries the same two
# strings, and the golden test holds them equal once golden.json has been regenerated from that builder.
#
# The text depends on ONE per-row fact, `leanPeak`: has Lean's kernel evaluated the peak for THIS policy (same method, same width rule as the
# epoch's)? It defaults to False, so a row keeps "Lean has not evaluated it on this policy" unless epoch.LEAN_PEAK lists it.
PIN = "21e129aeefc0fd1bbb8fa63402f5799af2490788"   # the ForShor merge commit of PR #80 (on top of #79's eb00c5a): the epoch's pin
_PEAK_LABEL_HEAD = "live-qubit peak of the balanced order-finding circuit (a port of ForShor's orderFindingQubitsU, "
_PEAK_RULE_HEAD = (
    "The registers (exponent, data with its carry bit, work, scratch) and the flag, 12,890 qubits at n = 2048, plus the largest number of "
    "extra qubits any step of the unconditionally balanced order-finding circuit needs: ForShor's Policy.orderFindingQubitsU "
    "(QubitCount/Statement.lean). A negation is the register's complement plus Gidney's one-clean-ancilla increment gate (ForShor's `oneQubit` "
    "negation method, the model's `negation: \"incrementer\"`), charged as ONE clean qubit with Lean's counts per w-bit negation: Toffoli "
    "12w - 28 (even w) or 10w - 18 (odd w), CNOT 17w - 22 or 17w - 5, X 5w - 3 or 5w + 1 (exact for w >= 7, upper bounds below), at ForShor "
    + PIN + ", so the Step 3 scratch no longer binds. Computed by a Python port that reproduces Lean's evaluation for ForShor's "
    "standard-table policies and Lean's kernel-checked anchor (13,449 qubits for constant k = 2 at scanned widths, 4096 exponent qubits); ")
_PEAK_RULE_TAIL = " It is not the static layout allocation, which is kept in layout.total."


# `leanPeak` is False (the port's number, not Lean-evaluated) or evidence for one PhaseProduct policy: True (the generic wording) or a dict
# {"module": "Row<id>Exact", "n": N, "ci": bool}: the kernel-checked theorem `Shor.QubitCount.PolicyNumeralsBoard.<module>.balanced_exact_oneQubit`
# (in ForShor main at the pin) says the balanced peak adds N qubits to the registers, and `ci` says whether ForShor's CI builds that module
# (library PolicyNumeralsBoardExact, at most 12.1 GB) or only a developer machine checked it (library PolicyNumeralsBoardExactHeavy, 13 to 15 GB,
# not in CI). The label differs only by that split.


def _lean_peak_local(lean_peak: Any) -> bool:
    return isinstance(lean_peak, dict) and not lean_peak.get("ci", True)


def peak_label(lean_peak: Any = False) -> str:
    if not lean_peak:
        return _PEAK_LABEL_HEAD + "not Lean-evaluated on this policy)"
    # at most 200 characters (the contract's limit): the full statement is in the rule
    return _PEAK_LABEL_HEAD + "Lean-evaluated on this policy; " + ("kernel-checked on a developer machine only, not in ForShor CI)" if _lean_peak_local(lean_peak) else "kernel-checked, built in ForShor CI)")


def peak_rule(lean_peak: Any = False) -> str:
    if not lean_peak:
        evidence = "Lean has not evaluated it on this policy."
    else:
        evidence = ("Lean's kernel has evaluated this policy's peak, and the port equals it: "
                    + (f"the theorem Shor.QubitCount.PolicyNumeralsBoard.{lean_peak['module']}.balanced_exact_oneQubit (ReferenceBalancedPeakIs: exact width "
                       f"rule, the negation method oneQubit) gives {lean_peak['n']} extra qubits, and 4095 + 8795 + {lean_peak['n']} is this Q (4095 exponent "
                       "qubits; the registers above with 4096 exponent qubits are one more). " if isinstance(lean_peak, dict) else "")
                    + "The theorem is in ForShor's main branch at the pin. "
                    + ("ForShor's CI builds this module (library PolicyNumeralsBoardExact)." if not _lean_peak_local(lean_peak) else
                       "It was kernel-checked on a developer machine only: the module needs 13 to 15 GB, lives in the library PolicyNumeralsBoardExactHeavy "
                       "and is not built by ForShor's CI."))
    return _PEAK_RULE_HEAD + evidence + _PEAK_RULE_TAIL


PEAK_LABEL = peak_label()   # the default (leanPeak = False) texts
PEAK_RULE = peak_rule()

# A PhaseTripleProduct panel's Q (view["qubits_label"] / view["qubits_rule"], the engine's wording) says "formula, not Lean-proved". For a
# board row whose Q EQUALS the kernel-checked ForShor peak (`leanPeak` = True; epoch.LEAN_PEAK["ptp"]) the wording changes, and only the wording.
PTP_LEAN_LABEL = "live-qubit peak (equals ForShor's kernel-checked upper bound ptp_peak_qubits_exact)"
_PTP_FORMULA_SENTENCE = "It is a formula, not a Lean-proved count."


def ptp_lean_rule(engine_rule: str, row_id: str) -> str:
    """The engine's PhaseTripleProduct rule with its 'formula, not Lean-proved' sentence replaced by the Lean statement for this board row."""
    if engine_rule.count(_PTP_FORMULA_SENTENCE) != 1:
        raise ValueError("the engine's PhaseTripleProduct qubit rule no longer has the sentence this wording replaces")
    return engine_rule.replace(_PTP_FORMULA_SENTENCE, (
        "For this policy the number equals ForShor's ptpPeakQubits = 3n + ptpWsTD + ptpCleanAncD at the exact widths (n = 2048), which the "
        f"kernel-checked theorem Peak.Board.Row{row_id}.peak_oneQubit_exact (ForShor {PIN}) states as an upper bound on the qubit count of a "
        "circuit following this policy: a bound the framework proves on an existential circuit, not a count of a circuit built here. No "
        "table of this policy negates, so ForShor's scratch method gives the same number."))


def _full_primitive_block(result: Raw) -> Raw:
    from . import full_board_b3
    from .full_board_primitive import panel_block
    if result.get("pricingRule") == full_board_b3.RULE:
        return full_board_b3.panel_block(result)
    return panel_block(result)


def _aqft_block(result: Raw) -> Raw:
    from .aqft_overlay import panel_block
    return panel_block(result)


#: The blocks a full-run panel carries when its ranked price is not the engine's own: a measured readout, a QFT design,
#: both, the HRS-PP-hybrid, the approximate-QFT driver, catalyticB2, the synthesis methods (and the catalytic steps,
#: which ride on the readout and design blocks) and the PhaseProduct leaf. Each re-prices the whole run, and its qubit
#: count with it.
DESIGN_BLOCKS = ("readout", "qft", "readoutQft", "hybrid", "aqft", "primitive", "expected", "synthesis", "leaf",
                 "quotient", "kick", "afKick", "afAqft")                                                                 # shave (#12, K4); freeing:H3


def reference_circuit_priced(full: Raw) -> bool:
    """Whether the full-board price is the plain balanced reference circuit's: no design block, so the ranked Q is the engine's own
    live peak. A proof of that peak (Lean's `ReferenceBalancedPeakIs`, for a band policy's board row or for a tree's own module) is
    about that circuit and no other."""
    return not any(key in full for key in DESIGN_BLOCKS)


#: The blocks the bit-sliced adder option (`sliced_add_overlay`, `fullRun.slicedAdd`) composes with nothing of. Each prices table
#: arithmetic from a census or a schedule of its own, which the option does not slice; `pricing.price_views` refuses them
#: beside the option, and a panel that carries both was not built by this pipeline, so its ranked price is refused too.
SLICED_REFUSED_BLOCKS = (("leaf", "R:sliced-leaf"), ("hybrid", "R:sliced-hybrid"), ("aqft", "R:sliced-aqft"), ("primitive", "R:sliced-full-primitive"),
                         ("expected", "R:sliced-synthesis"), ("synthesis", "R:sliced-synthesis"),
                         ("kick", "R:sliced-kick"))      # freeing:H3
# freeing:D1 begin
SLICED_REFUSED_BLOCKS = tuple(entry for entry in SLICED_REFUSED_BLOCKS if entry[0] != "hybrid")
# freeing:D1 end
# freeing:D2 begin
SLICED_REFUSED_BLOCKS = tuple(entry for entry in SLICED_REFUSED_BLOCKS if entry[0] != "aqft")
# freeing:D2 end
# freeing:D5 begin
SLICED_REFUSED_BLOCKS = tuple(entry for entry in SLICED_REFUSED_BLOCKS if entry[0] != "primitive")
# freeing:D5 end
# A PhaseProduct leaf (rotations, cma) beside the option: the leaf block prices its sites on the full run the option has
# corrected, through the sliced provider, so its T carries the option's saving once.
SLICED_REFUSED_BLOCKS = tuple(entry for entry in SLICED_REFUSED_BLOCKS if entry[0] != "leaf")


def check_sliced_blocks(full: Raw) -> None:
    """Refuse, by name, a full-run block set that carries the bit-sliced adder annotation beside a block it does not compose with."""
    if "slicedAdd" not in full:
        return
    for key, name in SLICED_REFUSED_BLOCKS:
        if key in full:
            raise ValueError(f"{name}: the bit-sliced adder is not priced beside the `{key}` block; no route of this pipeline "
                             "composes them")


def full_run_of(view: Raw, lean_peak: Any = False) -> Raw:
    f = view["full"]
    if "slicedAdd" in f:
        check_sliced_blocks(f)
        if lean_peak:
            raise ValueError("R:sliced-lean-peak: a full-board Q is labelled as Lean-evaluated only for the circuit Lean's proof "
                             "states, and a bit-sliced adder circuit is a different one")
    if lean_peak and not reference_circuit_priced(f):
        raise ValueError("a full-board Q is labelled as Lean-evaluated only for the plain balanced reference circuit, and this "
                         "panel prices a design (" + ", ".join(k for k in DESIGN_BLOCKS if k in f) + ")")
    cc = f["cross_checks"]
    return {
        "T": f["T"], "TBase": f["T_base"], "rotations": f["rotations"], "tPerRotation": f["T_per_rotation"], "eps": f["eps"],
        **({"readout": f["readout"]} if "readout" in f else {}),
        # Same shape as `readout` directly above: present only when `price_views` was given a full-run design, so every
        # panel priced without one -- which is every panel ever published -- is byte-identical. The panel keeps the
        # engine's own coherent price in `T` beside it; which of the two a BOARD shows is `ranked_price_of`, and that is
        # the projection's T, exactly as it is `readout`'s for the measured route.
        **({"qft": f["qft"]} if "qft" in f else {}),
        # A measured readout priced together with a QFT design (`readout_qft_overlay`): present only on that panel,
        # beside the readout-only `readout` block it starts from, and never beside `qft`.
        **({"readoutQft": f["readoutQft"]} if "readoutQft" in f else {}),
        # The expected price, present only on a panel priced with an expected-T method (`expected_t`).
        **({"expected": f["expected"]} if "expected" in f else {}),
        # The synthesis methods the expected price was priced with (`fallback_overlay.synthesis_of`), beside it.
        **({"synthesis": f["synthesis"]} if "synthesis" in f else {}),
        # The HRS-PP-hybrid comparator's price (`comparator_overlay.project`): present only when `price_views` was given
        # a bound hybrid, so every other panel is byte-identical. Never beside `qft` or `readoutQft`; a measured hybrid
        # sits beside the `readout` block it starts from (`ranked_price_of`).
        **({"hybrid": f["hybrid"]} if "hybrid" in f else {}),
        # shave (COMPAT #12, lane Q): the ancilla-free quotient-stream board's price (`shave_quotient`), present only on
        # that AF panel, beside the measured `readout` block it starts from; the ranked price when present.
        **({"quotient": f["quotient"]} if "quotient" in f else {}),
        # shave (COMPAT #8-#10, #16, #17; K4): the ancilla-free kick forms' price (`shave_kick_scoped.price_scoped`),
        # present only on an AF panel that declares a kick form; the ranked price when present.
        **({"afKick": f["afKick"]} if "afKick" in f else {}),
        # shave (COMPAT #18, lane B build 16): the approximate-QFT driver beside J5 (`shave_aqft_driver.price`), present only
        # on an AF panel that declares one, beside the measured `readout` block it starts from; the ranked price when present.
        **({"afAqft": f["afAqft"]} if "afAqft" in f else {}),
        # The bit-sliced adder option's evidence (`sliced_add_overlay.annotation`): present only when `price_views` was given
        # the declaration, so every other panel is byte-identical. The ranked block's own T is already sliced; this block
        # is the declaration, the rule and what it saved, never a price of its own (`ranked_price_of` does not read it).
        **({"slicedAdd": f["slicedAdd"]} if "slicedAdd" in f else {}),
        # catalyticB2 on the full board (`full_board_primitive.panel_block`), present only when `price_views` was
        # given `full_primitive`; the ranked price when present (`ranked_price_of`).
        **({"primitive": _full_primitive_block(f["primitive"])} if "primitive" in f else {}),
        # forshor_aqft's driver on the reference multiplication (`aqft_overlay.panel_block`), present only when
        # `price_views` was given `aqft`; beside the `readout` block it starts from, and the ranked price (`ranked_price_of`).
        **({"aqft": _aqft_block(f["aqft"])} if "aqft" in f else {}),
        # The declared PhaseProduct leaf on the full board (`full_leaf_overlay.project`), present only when
        # `price_views` was given a leaf; the ranked price when present (`ranked_price_of`).
        **({"leaf": f["leaf"]} if "leaf" in f else {}),
        # The selective kick on Steps 2 and 4 (`kick_overlay.project_full`), present only when `price_views` was given one; the ranked
        # price when present (`ranked_price_of`).
        **({"kick": f["kick"]} if "kick" in f else {}),      # freeing:H3
        "toffoli": f["toffoli"], "clifford": f["clifford"], "cnot": f["cnot"],
        "qubits": f["qubits_peak"], "qubitsLayout": f["qubits_layout"], "peakExtra": f["peak_extra"],
        "qubitsLabel": peak_label(lean_peak), "qubitsRule": peak_rule(lean_peak),
        "ladder": ladder_of(f["ladder_str"]), "ladderLabel": f["ladder_str"], "label": f["label"], "mainLabel": f["main_label"],
        "layout": {
            "total": f["layout"]["total"], "flag": f["layout"]["flag"], "rule": f["layout"]["rule"],
            "registers": [{"register": r["register"], "active": r["active"], "reserve": r["reserve"], "reserveSetBy": r["reserve_set_by"]}
                          for r in f["layout"]["registers"]],
        },
        "parts": [{
            "part": p["part"], "site": p["site"], "xw": p.get("xw"), "zw": p.get("zw"), "count": p["count"], "T": p["T"],
            "rotations": p["rotations"], "leanStaticQubits": p.get("lean_static_qubits"), "reserve": p.get("reserve"),
            "share": p["share"],
            "balancedInto": ([{"site": b["site"], "xw": b["xw"], "zw": b["zw"], "count": b["count"]} for b in p["balanced_into"]]
                             if p.get("balanced_into") else None),
            "ladder": [_table_step(x) for x in p["ladder"]] if p.get("ladder") else None,
        } for p in f["parts"]],
        "crossChecks": {
            "leanGridLeaf": _full_check(cc["lean_grid_leaf"]),
            "literalLean": _full_check(cc["literal_lean"]),
            "forshorScanIr": {**_full_check(cc["forshor_scan_ir"]), "qubits": cc["forshor_scan_ir"]["qubits"],
                              "ladderLabel": cc["forshor_scan_ir"]["ladder_str"]},
        },
        "leanGridLeafT": f["lean_grid_leaf_T"], "literalLeanT": f["literal_lean_T"],
        "workWidth": f["work_width"], "widths": f["widths"], "mBits": f["m_bits"], "precisionRule": f["precision_rule"],
        "censusTrust": f["census_trust"], "trialCount": f["trial_count"], "endToEnd": f["end_to_end"],
        "usage": [{"W": str(u["W"]), "xw": u["xw"], "zw": u["zw"], "site": u["site"], "count": u["count"], "T": u["T"],
                   "share": u["share"], "ladderLabel": u["ladder_str"], "ladder": [_table_step(x) for x in u["ladder"]]}
                  for u in view["usage"]],
        "tablesUsed": [{"id": t["id"], "digest": t["digest"], "k": t["k"], "widths": t["widths"], "roots": t["roots"]}
                       for t in view["tables_used"]],
    }


def weighted_cost_of(operations) -> int:
    """STO's weighted cost of a table, `arithmetic_operation_count + 5 * parallel_phase_product_layer_count` (ShorTableOptimization BENCHMARK.md), from its operations:
    every operation that is not a phaseProduct is arithmetic (addScaled, negate, shiftL, shiftR), and a layer is a maximal run of consecutive phaseProduct operations.
    The engine reads the value from the STO archive's verification results, which exist only for archived tables; a table a participant wrote has none, and the
    contract requires a number. This reproduces the archived value for all 98 archived tables that have one (a test checks it), so a table without one gets the same
    measure computed here, not a made-up number."""
    arithmetic = layers = 0
    in_run = False
    for op in operations:
        is_phase = op[0] == "phaseProduct"
        arithmetic += not is_phase
        layers += is_phase and not in_run
        in_run = is_phase
    return arithmetic + 5 * layers


def panel_of(view: Raw, *, epoch: str, row_id: str, board: str, delta: str, verification: Raw, lean_peak: Any = False) -> Raw:
    """One `forshor.policy/v2` document from an engine `policy_view` (plus `full`, `usage`, `tables_used` for the full board).
    `lean_peak`: Lean's kernel has evaluated this policy's qubit peak (per row; False until a manifest says so); only the qubit label and
    rule depend on it: the full run's (PhaseProduct) and, on the PhaseTripleProduct board, the panel's own."""
    qubits_label, qubits_rule = view["qubits_label"], view["qubits_rule"]
    if lean_peak and ("primitive" in view or "leaf" in view):
        raise ValueError("a panel's Q is labelled as Lean-evaluated only for the plain circuit its proof states, and this panel "
                         "prices a standalone primitive: the primitive's own Q is the ranked one")
    if "slicedAdd" in view:
        # freeing:D4 begin
        if board == "ptp" and lean_peak:
            raise ValueError("R:sliced-lean-peak: a PhaseTripleProduct Q is labelled as Lean-evaluated only for the circuit Lean's "
                             "proof states, and a bit-sliced adder circuit is a different one")
        # freeing:D4 end
        # freeing:D5 begin
        if "primitive" in view and view["primitive"].get("backend") not in ("catalytic-b2", "adaptive-b3"):
            raise ValueError("R:sliced-primitive: the bit-sliced adder is priced beside catalyticB2 or adaptiveB3 only")
        # freeing:D5 end
    # freeing:I1 begin
    if "scratchNegation" in view:
        if board == "full":
            raise ValueError("R:negation-full: the scratch negation is not priced on the full order-finding board")
        if lean_peak:
            raise ValueError("R:negation-lean-peak: a Q is labelled as Lean-evaluated only for the circuit Lean's proof states, "
                             "and a scratch-negation circuit is a different one")
    # freeing:I1 end
    # shave begin
    if "shave" in view and lean_peak:
        raise ValueError("R:shave-lean-peak: an ancilla-free Q is labelled Lean-evaluated only by the ancilla-free peak theorem, "
                         "never by a grow-mode proof (LEAN_PEAK)")
    # shave end
    if lean_peak and board == "ptp":
        qubits_label, qubits_rule = PTP_LEAN_LABEL, ptp_lean_rule(qubits_rule, row_id)
    sc, gl = view.get("scan_cross_check"), view.get("grid_leaf_cross_check")
    tb = view["t_breakdown"]
    return {
        "schema": "forshor.policy/v2", "epoch": epoch, "rowId": row_id, "board": board, "delta": delta,
        "title": view["title"], "T": view["T"], "ladder": ladder_of(view["ladder_str"]), "ladderLabel": view["ladder_str"],
        "depth": view["depth"], "leafWidth": view["leaf_width"], "leafCalls": view["leaf_calls"], "leafShare": view["leaf_share"],
        "widthRule": view["width_rule"], "widths": view["widths"], "window": view["window"], "agree": view["agree"],
        "engine2T": view["engine2_T"], "qubits": view["qubits"], "qubitsLabel": qubits_label,
        "qubitsRule": qubits_rule, "qubitsStatic": _static_layout(view.get("qubits_static")),
        "qubitsLeanStatic": _static_layout(view.get("qubits_lean_static")),
        "qubitsQualtranPeak": view.get("qubits_qualtran_peak"),
        "levels": [{
            "level": l["level"], "width": l["width"], "k": l.get("k"), "table": l["table"], "digest": l.get("digest"),
            "childWidth": l.get("child_width"), "children": l.get("children"), "nodes": l["nodes"], "adders": l.get("adders"),
            "rotations": l["rotations"], "T": l["T"],
        } for l in view["levels"]],
        "bands": [{"threshold": b["threshold"], "k": b["k"], "table": b["table"], "digest": b["digest"], "usedAtN": b["used_at_n"]}
                  for b in view["bands"]],
        "tables": [{
            "k": t["k"], "digest": t["digest"], "points": t["points"], "operations": t["operations"], "pointCount": t["point_count"],
            "census": t["census"], "weightedCost": t["weighted_cost"] if t["weighted_cost"] is not None else weighted_cost_of(t["operations"]),
            "source": {"id": t["source"]["id"], "kind": t["source"]["kind"], "status": t["source"]["status"],
                       "pr": t["source"].get("pr"), "createdAt": t["source"].get("created_at")},
            "checkLevel": t["level"], "checkers": t["checkers"], "checkedBy": t["checked_by"],
        } for t in view["tables"]],
        "gateCounts": view["gate_counts"],
        "tBreakdown": {"tCount": tb["t_count"], "tFromToffoliClass": tb["t_from_toffoli_class"], "tFromRotations": tb["t_from_rotations"],
                       "tsPerRotation": tb["ts_per_rotation"], "rotationEps": tb["rotation_eps"], "delta": tb["delta"]},
        "tableTrust": view["trust"],
        "scanCrossCheck": None if not sc else {
            "label": sc["label"], "text": sc["text"], "T": sc["T"], "rotations": sc["rotations"], "ladderLabel": sc["ladder_str"],
            "agree": sc["agree"], "engine2T": sc["engine2_T"], "qubitsLeanStatic": sc.get("qubits_lean_static"),
            "qubitsRule": sc.get("qubits_rule")},
        "gridLeafCrossCheck": None if not gl else {
            "label": gl["label"], "text": gl["text"], "T": gl["T"], "rotations": gl["rotations"], "and": gl["and"],
            "toffoli": gl["toffoli"], "engine2T": gl["engine2_T"], "agree": gl["agree"]},
        "policyJson": {
            "name": view["policy_json"]["name"], "mode": view["policy_json"]["mode"],
            "bands": [{"threshold": b["threshold"], "mode": b["mode"], "k": b["k"], "pointOrder": b["point_order"],
                       "operations": b["operations"]} for b in view["policy_json"]["bands"]],
        },
        "verification": verification,
        "costCheck": (shave_cost_check(view["shave"]) if "shave" in view else      # shave
                      {"claim": "counted-in-python-not-proved-in-lean", "engines": ["tcost", "forshor_qualtran"], "agree": bool(view["agree"])}),
        "fullRun": full_run_of(view, lean_peak) if board == "full" else None,
        # The standalone primitive price, verbatim as `primitive_overlay.project` returned it. The same shape as
        # `fullRun.readout` and `fullRun.qft` -- present only when `price_views` was given a primitive, absent on every
        # panel priced without one, which is every panel ever published, so no published panel's bytes move. It sits at
        # panel level and not inside `fullRun` because the overlay prices the SINGLE-PRODUCT boards, whose `fullRun` is
        # null. It carries `tKind` / `rankedTKind` and exactly one of `tDeterministic` / `tExpectedAdaptive`: B3's price
        # is an unconditional EXPECTATION and nothing may read it as a worst case (see `standalone_price_of`).
        **({"primitive": view["primitive"]} if "primitive" in view else {}),
        # The declared PhaseProduct leaf's price (`pp_leaf_overlay.project`), verbatim, beside the panel's own default
        # price: present only when `price_views` was given a leaf, so every other panel is byte-identical.
        **({"leaf": view["leaf"]} if "leaf" in view else {}),
        # The bit-sliced adder option's evidence for the single-product numbers above (`sliced_add_overlay.adjust_view`):
        # present only when `price_views` was given the declaration, absent on every panel ever published.
        **({"slicedAdd": view["slicedAdd"]} if "slicedAdd" in view else {}),
        # The scratch negation's evidence for the numbers above (`negation_overlay.adjust_view`): present only when `price_views` was given
        # the declaration, absent on every panel ever published.                                                          # freeing:I1
        **({"scratchNegation": view["scratchNegation"]} if "scratchNegation" in view else {}),                            # freeing:I1
        # The ancilla-free PhaseProduct's block (`shave_provider.ShavedProvider.shave_block`): its convention, strict counts,
        # canonicalised options and proof records. Present only on an ancilla-free row, so no other panel's bytes move.  # shave
        **({"shave": view["shave"]} if "shave" in view else {}),                                                         # shave
        # The ancilla-free kick form on the PhaseProduct board (`shave_kick.price_pp`): present only on an AF panel that   # shave (K4)
        # declares one; the ranked price when present (`standalone_price_of`).
        **({"afKick": view["afKick"]} if "afKick" in view else {}),                                                       # shave (K4)
    }


def check_af_kick_block(block: Raw) -> Raw:
    """An ancilla-free kick price (`forshor.shave-kick-price/v1`; `shave_kick` / `shave_kick_scoped`): it names its T's kind
    and prices exactly that one. A stronger Q label requires the appropriate pinned full-board peak and print."""
    if not isinstance(block, dict) or block.get("schema") != "forshor.shave-kick-price/v1":
        raise ValueError("an ancilla-free kick price is a forshor.shave-kick-price/v1 block")
    kind = block.get("rankedTKind")
    priced = {"deterministic": block.get("tDeterministic"), "expectedAdaptive": block.get("tExpectedAdaptive")}
    if kind not in priced or priced[kind] != block.get("rankedT") or any(v is not None for k, v in priced.items() if k != kind):
        raise ValueError("an ancilla-free kick price names its T's kind and prices exactly that one")
    if type(block.get("qubits")) is not int:
        raise ValueError("an ancilla-free kick price carries an integer Q")
    if block.get("qubitsStatus") != "derived":
        from . import shave_ir, shave_kick_scoped, shave_provider
        theorem = (block.get("certificate") or {}).get("peak")
        proof = shave_ir.KICK_PEAK_STAGED.get(theorem, {})
        if theorem == shave_kick_scoped.T20JK_COVERED_PEAK:
            proof = {"kind": "exact", "bridge": shave_kick_scoped.T20JK_PRINTED_PEAK}
        printed = block.get("printed") or {}
        pin = shave_provider.pinned_theorems()
        expected = "lean-certified" if proof.get("kind") == "exact" else shave_provider.UPPER_BOUND_STATUS
        if not (block.get("board") == "full" and printed.get("verified") and printed.get("printsQ")
                and proof and theorem in pin and (not proof.get("bridge") or proof["bridge"] in pin)
                and block.get("qubitsStatus") == expected):
            raise ValueError("an ancilla-free kick price needs a matching printed and pinned Q theorem")
    return {"T": block["rankedT"], "qubits": block["qubits"], "tKind": kind}


def shave_cost_check(shave: Raw) -> Raw:
    """An ancilla-free row's cost check (C §3.3): the AF census against the Lean-printed AF IR, once verification has run that
    agreement (`shave.irAgreement`); until then the claim says the census is Python's alone."""
    ir = shave.get("irAgreement")
    if ir is None:
        return {"claim": "counted-in-python-not-proved-in-lean", "engines": ["shave-census"], "agree": False}
    out = {"claim": "counted-in-python-checked-against-lean-ir", "engines": ["shave-census", "forshor-ir"], "agree": bool(ir)}
    if shave.get("circuit") in ("j5", "hybrid", "quotient"):
        # the full board's reach (HG4 lens B S13): the sites are checked, their multiplicities are the engine template's
        out["scope"] = ("per-site counts checked against Lean's printed IR; site multiplicities from the engine template "
                        "(Lean agreement at N = 15)")
    return out


def trust_of(verification: Raw) -> Raw:
    """The row's trust summary, derived from (and equal to) the evidence."""
    fp = verification.get("forshorPolicy")
    return {"stoMirror": "accepted" if verification.get("stoMirror") else "none",
            "forshorPolicy": "none" if not fp else ("verified" if fp["verified"] else "not-verified"),
            "cost": "python-not-proved-in-lean"}


def _aqft_phase_steps(full: Raw) -> bool:
    """Whether a driver panel carries catalytic phase-product steps where the driver route would put them: in its own
    design block (`fullRun.aqft.design`: the catalyst's `phaseSteps`, the budget's `phaseAllowances`), or a composed
    `readoutQft.phaseSteps` beside it."""
    design = (full.get("aqft") or {}).get("design") or {}
    return bool(design.get("phaseSteps") or (design.get("catalyst") or {}).get("phaseSteps")
                or (design.get("budget") or {}).get("phaseAllowances")
                or (full.get("readoutQft") or {}).get("phaseSteps"))


def ranked_price_of(full: Raw) -> Raw:
    """The numbers a full-run board shows: the overlay's price when a panel carries one, the engine's own otherwise.

    `readout` replaces T and qubits outright, because `readout_overlay.project` returns both for the measured circuit.
    A band-only `qft` prices T ONLY: `qft_overlay.project` does not re-derive a qubit count, and the engine's frozen
    layout total is a sound UPPER bound on the banded run's qubits (banding removes a QFT's phase-product workspace), so
    the ranked qubits stays the engine's own number and only T comes from the projection. A projection that DOES model a
    qubit count carries `qubits` and that number is ranked instead: the Coppersmith band can only lower the count, but
    the catalytic arm adds a catalyst register, which RAISES it and makes the engine's total no longer a bound, so the
    catalytic projection offers `qubits`. With neither overlay key this
    returns the panel's own full-run block unchanged -- the object itself -- which is what every published row was
    built from.

    A MEASURED READOUT WITH A DESIGN is ranked from `readoutQft`, the one composed price
    (`readout_qft_overlay.project`): both census patches applied together and the pool divided
    once over the joint rotation total. It replaces T and qubits outright, as `readout` does, and it is only ever
    present beside the readout-only `readout` block it starts from.

    THE UNCOMPOSED PAIR IS STILL REFUSED. A panel carrying `readout` and `qft` side by side holds two finals, each
    re-derived from the same frozen coherent census; the synthesis rate `sto_currency.ts_per_rotation(delta, R)` is
    nonlinear in the rotation total, so they cannot be combined, and on the exponent register they contradict each
    other about one site. `pricing.price_views` never builds that view (a measured design prices `readoutQft`), so a
    panel that carries it was not built by this pipeline and its ranked price is refused rather than guessed.

    THE HRS-PP-HYBRID COMPARATOR is ranked before all of these (the site's `checkPanel` order:
    `hybrid ?? readoutQft ?? readout ?? qft`): `comparator_overlay.project` re-prices the whole run with the streamed
    comparator in place of the scratch one -- census, one pool division, the 14-term timeline -- and returns T and
    qubits, so it replaces both outright, as `readout` does. It holds its own design and is never beside `qft` or
    `readoutQft`; a measured hybrid starts from the measured `readout` block beside it, and a coherent one has none.

    AN EXPECTED PRICE (`fullRun.expected`: the synthesis methods; `expected_t`) is
    ranked before everything: it starts from the deterministic price the rest of this function would rank and adds its
    terms, and it replaces T and qubits outright. It is checked against that base here (the site re-derives every
    term from its law and the panel's census), and `row_of` marks the row's T `tKind: "expected"` exactly when it is
    ranked.

    A PHASEPRODUCT LEAF (`fullRun.leaf`, `full_leaf_overlay`) is ranked before all of these: it prices the leaf at every
    PhaseProduct leaf site on top of the blocks beside it, with the pool divided once, so its `rankedT` replaces T, and
    its `qubits` the price's Q when it offers one (otherwise the Q is the deterministic price it starts from). It is
    never beside a full-board primitive (the uniform leaf is that primitive), and beside an expected price its own T is
    expected."""
    check_sliced_blocks(full)
    if "afKick" in full:                                                                     # shave (K4)
        base = check_af_kick_block(full["afKick"])
        if "cutLedger" in full["afKick"] and "expected" in full:
            from . import expected_t
            return expected_t.check(full["expected"], base)
        return full["afKick"]
    if "kick" in full:      # freeing:H3
        return _kick_price_of(full["kick"], {k: v for k, v in full.items() if k != "kick"}, full)
    if "leaf" in full:
        return _leaf_price_of(full["leaf"], {k: v for k, v in full.items() if k != "leaf"}, full)
    # freeing:C4 begin
    # freeing:C5 begin
    if "aqft" in full and "primitive" in full:
        mode = full["primitive"].get("mode")
        coherent = mode in ("full-board-primitive-aqft-reference-coherent", "full-board-primitive-b3-aqft-reference-coherent")
        if mode not in ("full-board-primitive-aqft-reference-measured", "full-board-primitive-b3-aqft-reference-measured") \
                and not coherent or coherent == ("readout" in full) or (coherent and "expected" in full):
            raise ValueError("an aqft driver price is never on one panel with a full-board primitive other than the driver's "
                             "own projection (beside the readout it starts from, measured; beside none, coherent; an "
                             "expected price only on the measured run)")
    # freeing:C5 end
    # freeing:C4 end
    if "aqft" in full and _aqft_phase_steps(full):
        raise ValueError("R:aqft-catalytic-step: an aqft driver price never carries catalytic phase-product steps: "
                         "`aqft_overlay.design_plan` refuses them, so no route of this pipeline composes them")
    if "expected" in full:
        from . import expected_t
        base = _deterministic_price_of({k: v for k, v in full.items() if k != "expected"})
        return expected_t.check(full["expected"], base)
    return _deterministic_price_of(full, ranked=True)


def _deterministic_price_of(full: Raw, *, ranked: bool = False) -> Raw:
    """The price a full run ranks without `fullRun.expected`: the full-board primitive (catalyticB2's deterministic T, or
    adaptiveB3's expected one, which says so by its `rankedTKind`) first, then the hybrid, the composed readout + design, the readout, the
    design, the run's own."""
    if "primitive" in full:
        # The full-board primitive projection composes the readout, the design and the hybrid (one census, one
        # division of the pool, one gradient). Its T says which kind of number it is: `tDeterministic`, equal to T,
        # named by `rankedTKind`: catalyticB2's deterministic, adaptiveB3's an expectation (`full_board_b3`).
        result = full["primitive"]
        kind = result.get("rankedTKind")
        priced = {"deterministic": result.get("tDeterministic"), "expectedAdaptive": result.get("tExpectedAdaptive")}
        if kind not in priced or priced[kind] != result.get("T") or result.get("tKind") != kind \
                or any(v is not None for k, v in priced.items() if k != kind):
            raise ValueError("a full-board primitive price must name its T's kind and price exactly that one: a "
                             "deterministic T and an expected T are never read as the same number")
        from . import full_board_b3 as fb3
        b3 = result.get("primitive") == "adaptiveB3"
        if (kind == "expectedAdaptive") != b3 or (b3 and result.get("pricingRule") != fb3.RULE) \
                or result.get("primitive", "catalyticB2") not in ("catalyticB2", "adaptiveB3"):
            raise ValueError("a full-board primitive is catalyticB2 with a deterministic T or adaptiveB3 with an expected "
                             f"one, priced by its own rule ({fb3.RULE} for adaptiveB3)")
        if "hybrid" in full and not str(result.get("mode", "")).startswith("full-board-primitive-hybrid-"):
            raise ValueError("a full-board primitive beside a hybrid must be the hybrid's own projection")
        return result
    if "afAqft" in full:                                                                     # shave (COMPAT #18)
        measured = full["afAqft"].get("readout") == "semiclassical"
        if measured != ("readout" in full) or any(k in full for k in ("qft", "readoutQft", "hybrid", "aqft", "quotient")):
            raise ValueError("an ancilla-free driver price sits beside the measured readout block it starts from (a coherent "
                             "one beside none), and never beside a QFT design projection, a hybrid or a quotient stream")
        return full["afAqft"]
    if "aqft" in full:
        # The driver's price composes the measured readout (one census patch, one division of the pool), so it
        # replaces T and qubits outright, and it sits beside the `readout` block it starts from, never beside a design
        # projection or a hybrid (on the hybrid the driver is the hybrid's cuts).
        measured = full["aqft"].get("mode") == "semiclassical-readout-with-aqft-driver"
        if measured != ("readout" in full) or any(k in full for k in ("qft", "readoutQft", "hybrid")):
            raise ValueError("an aqft driver price sits beside the readout block it starts from (a coherent one beside "
                             "none), and never beside a QFT design projection or a hybrid")
        return full["aqft"]
    if "quotient" in full:                                                                   # shave (COMPAT #12)
        if "readout" not in full or any(k in full for k in ("qft", "readoutQft", "hybrid")):
            raise ValueError("an ancilla-free quotient-stream price sits beside the measured readout block it starts from, "
                             "and never beside a QFT design projection or a hybrid")
        return full["quotient"]
    if "hybrid" in full:
        hybrid = full["hybrid"]
        if "qft" in full or "readoutQft" in full:
            raise ValueError("an HRS-PP-hybrid price carries its own design and is never beside a `qft` or `readoutQft` "
                             "projection")
        if (hybrid.get("mode") == "hrs-pp-hybrid-measured") != ("readout" in full):
            raise ValueError("a measured HRS-PP-hybrid price sits beside the readout block it starts from, a coherent "
                             "one never does")
        return hybrid
    if "readoutQft" in full:
        if "readout" not in full or "qft" in full:
            raise ValueError("a composed readout + QFT design price must sit beside the readout-only `readout` block "
                             "and never beside a coherent `qft` projection")
        return full["readoutQft"]
    if "readout" in full and "qft" in full:
        raise ValueError(
            "a full-run panel carries both a measured readout and a coherent QFT design projection: the two overlays do "
            "not compose by stacking (each re-prices the whole run from the same frozen coherent census and returns a "
            "final price, the per-rotation synthesis rate is nonlinear in the rotation total, and on the exponent "
            "register the readout removes the very QFT a design bands), so the ranked price is refused, not guessed; a "
            "measured design is priced as `readoutQft`")
    if "readout" in full:
        return full["readout"]
    if "qft" in full:
        # Every number the projection prices overrides the engine's; every number it does not keeps the engine's. The
        # projection is the price, exactly as `readout` is for the measured route --
        # but unlike `readout` it does not necessarily price the whole row, so it overlays rather than replaces.
        return {**full, **{key: full["qft"][key] for key in SHOWN if key in full["qft"]}}
    return full


#: The kinds of number a priced leaf's T is.
LEAF_T_KINDS = ("deterministic", "expected")


#: The keys a priced leaf block may carry (the results contract's `leafPriceSchema`, a closed object).
LEAF_BLOCK_KEYS = {"schema", "form", "method", "rule", "rankedT", "tKind", "params", "ledger", "sites", "qubits"}


# freeing:SP begin -- the results contract's leaf-record grammar (`leafRecord` of the site's results-v2 contract), for the form whose
# records are new: a record of scalars, lists of scalars, records of those, or lists of such records; a string is an exact rational,
# a ceiling in e-notation or a label that starts with a letter; keys start with a letter. Prose is not a scalar.
_LEAF_KEY = re.compile(r"^[A-Za-z][A-Za-z0-9_]{0,39}$")
_LEAF_STR = (re.compile(r"^(0|[1-9][0-9]*)(/[1-9][0-9]*)?$"), re.compile(r"^[0-9]+e-[0-9]+$"), re.compile(r"^[A-Za-z][A-Za-z0-9_.:+-]{0,79}$"))


def _leaf_scalar_ok(v) -> bool:
    if v is None or isinstance(v, bool):
        return True
    if isinstance(v, (int, float)):
        return v == v and v not in (float("inf"), float("-inf"))
    return isinstance(v, str) and len(v) <= 20000 and any(r.match(v) for r in _LEAF_STR)


def _leaf_list_ok(v) -> bool:
    return isinstance(v, list) and len(v) <= 256 and all(_leaf_scalar_ok(x) for x in v)


def _leaf_keyed_ok(v, value) -> bool:
    return isinstance(v, dict) and len(v) <= 64 and all(isinstance(k, str) and _LEAF_KEY.match(k) and value(x) for k, x in v.items())


def _leaf_record1_ok(v) -> bool:
    return _leaf_keyed_ok(v, lambda x: _leaf_scalar_ok(x) or _leaf_list_ok(x))


def _leaf_value_ok(v) -> bool:
    return _leaf_scalar_ok(v) or _leaf_list_ok(v) or _leaf_record1_ok(v) or (
        isinstance(v, list) and len(v) <= 256 and all(_leaf_record1_ok(x) for x in v))


def leaf_record_ok(v) -> bool:
    return _leaf_keyed_ok(v, _leaf_value_ok)
# freeing:SP end



def check_leaf_block(block: Raw, board: str) -> Raw:
    """A priced leaf block (`phase_leaf.PRICE_SCHEMA`) in the results contract's shape: a rotations or cma leaf (a method
    on rotations only), its T's kind, a positive rankedT, an optional integer Q, its params and ledger, and `sites` on
    the full board only."""
    from .phase_leaf import PRICE_SCHEMA, PRINTED_FORMS, PRINTED_METHODS
    from .signed_product_leaf import FORM as SHELL_FORM         # freeing:SP
    if not isinstance(block, dict) or block.get("schema") != PRICE_SCHEMA or block.get("form") not in (*PRINTED_FORMS, SHELL_FORM) \
            or not set(block) <= LEAF_BLOCK_KEYS:
        raise ValueError(f"a priced PhaseProduct leaf is a {PRICE_SCHEMA} block of a rotations or cma leaf, with only "
                         f"the keys {sorted(LEAF_BLOCK_KEYS)}")
    if ("method" in block) != (block["form"] == "rotations") or block.get("method", PRINTED_METHODS[0]) not in PRINTED_METHODS:
        raise ValueError("a rotations leaf names its method, a cma leaf names none (its rest is a parameter)")
    if block.get("tKind") not in LEAF_T_KINDS:
        raise ValueError("a priced PhaseProduct leaf names its T's kind (deterministic or expected)")
    if block["form"] == "rotations" and block["tKind"] != "expected":
        raise ValueError(f"a {block['method']} leaf prices an expected T and is never published as a deterministic one")
    if ("sites" in block) != (board == "full"):
        raise ValueError("a leaf price splits its sites by class on the full board, and only there")
    ranked, qubits = block.get("rankedT"), block.get("qubits", 1)
    if isinstance(ranked, bool) or not isinstance(ranked, (int, float)) or not ranked > 0 \
            or type(qubits) is not int or qubits < 1 or not isinstance(block.get("params"), dict) \
            or not isinstance(block.get("ledger"), dict):
        raise ValueError("a priced PhaseProduct leaf carries a positive rankedT, an integer qubits when it has one, and "
                         "its params and ledger")
    if block["form"] == SHELL_FORM:      # freeing:SP begin
        p = block["params"]
        for part in ("params", "ledger", "sites"):
            if part in block and not leaf_record_ok(block[part]):
                raise ValueError(f"a signed-product leaf's {part} is not in the results contract's leaf-record grammar")
        ints = ("shellDeltaT", "extraQubits", "baseQubits")
        if any(type(p.get(k)) is not int for k in ints) or not p["shellDeltaT"] < 0 or p["extraQubits"] < 0 \
                or block.get("qubits", p["baseQubits"]) != p["baseQubits"] + p["extraQubits"]:
            raise ValueError("a signed-product leaf's price carries its shell T saving (negative), its extra qubits and its base "
                             "qubits, and its Q is the base plus the extra")
        if block["tKind"] == "expected" and not p.get("baseExpected"):
            raise ValueError("a signed-product leaf's T is expected only when the run's own price is")
        if block["tKind"] == "deterministic" and p.get("baseExpected"):
            raise ValueError("a signed-product leaf beside an expected run price is an expected T")
    if block["form"] == "cma":      # freeing:SP end
        p = block["params"]
        if not isinstance(p.get("maxError"), str) or MAX_ERROR.fullmatch(p["maxError"]) is None \
                or not int(MAX_ERROR.fullmatch(p["maxError"]).group(1)) > 0:
            raise ValueError("a CMA leaf's max_error is a positive ceiling '<units>e-<scale>'")
        if "rest" in p and "maxLeafBits" not in p:
            raise ValueError("a CMA leaf's rest method is for leaves wider than its max_leaf_bits, so it needs one")
        terms = p.get("terms")
        if terms is not None and not (isinstance(terms, list) and terms):
            raise ValueError("a CMA leaf's method terms are a non-empty list, or absent")
        if board != "full" and terms is not None:
            raise ValueError("a PhaseProduct leaf price carries no method terms: a synthesis method is the full run's")
        kind = leaf_declared_kind(leaf_declaration_of(block))
        want = "expected" if kind == "expected" or terms else "deterministic"
        if block["tKind"] != want:
            raise ValueError(f"a CMA leaf's price is its declaration's kind of T ({kind}), or expected on the full board "
                             f"when it carries a synthesis method's terms (here {want})")
    return block


#: A compiled ceiling.
MAX_ERROR = re.compile(r"([0-9]+)e-([0-9]+)")


def leaf_declared_kind(label: Raw) -> str:
    """A leaf declaration's own kind of T (`phase_leaf.Leaf.declared_kind`), read off its label: a rotations leaf, or a
    cma leaf keeping its wide leaves as rotations by a method, is expected."""
    return "expected" if label["form"] == "rotations" or ("maxLeafBits" in label and "rest" in label) else "deterministic"


def check_leaf_pairing(blocks: List[Raw]) -> Optional[Raw]:
    """The leaf blocks of one submission's PhaseProduct and full panels: on every one or on none, all priced from one
    declaration (in canonical form), each stating its declaration's kind of T except a full block made expected by a
    synthesis method's terms. Returns the declaration, or None for no leaf. Raises `ValueError`."""
    present = [b for b in blocks if b is not None]
    if not present:
        return None
    if len(present) != len(blocks):
        raise ValueError("a PhaseProduct leaf is priced on every PhaseProduct and full panel of a submission or on none")
    label = leaf_declaration_of(present[0])
    if any(leaf_declaration_of(b) != label for b in present):
        raise ValueError("the panels' PhaseProduct leaf prices were priced from different leaf declarations")
    kind = leaf_declared_kind(label)
    if not all(b.get("tKind") == kind or ((b.get("params") or {}).get("terms") and b.get("tKind") == "expected")
               or ((b.get("params") or {}).get("baseExpected") and b.get("tKind") == "expected")      # freeing:SP
               for b in present):
        raise ValueError(f"every leaf price of a submission states its declaration's kind of T ({kind}) on both boards, "
                         "unless a full block carries a synthesis method's terms")
    return label


def leaf_declaration_of(block: Raw) -> Raw:
    """The declaration a leaf block was priced from, as the results contract reads it (`leafDeclarationOf`): the form
    and method, or for a cma leaf its maxError, maxLeafBits and rest. The same on every panel of one submission."""
    from .phase_leaf import canonical_ceiling
    if block["form"] == "rotations":
        return {"form": "rotations", "method": block["method"]}
    from .signed_product_leaf import FORM as SHELL_FORM      # freeing:SP
    if block["form"] == SHELL_FORM:
        return {"form": SHELL_FORM}
    p = block["params"]
    return {"form": "cma", "maxError": canonical_ceiling(p["maxError"]), **({"maxLeafBits": p["maxLeafBits"]} if "maxLeafBits" in p else {}),
            **({"rest": p["rest"]} if "rest" in p else {})}


# freeing:H3 begin -- the selective kick's block (`kick_overlay`), in the results contract's record grammar: keys that start with a
# letter, scalars (finite numbers, booleans, a label that starts with a letter), lists of scalars and records of those
KICK_SCHEMA = "forshor.kick-price/v1"
KICK_BLOCK_KEYS = {"schema", "rule", "rankedT", "tKind", "params", "ledger", "steps", "charges", "qubits"}
KICK_STEPS = ("step2", "step4")
_KICK_KEY = re.compile(r"^[A-Za-z][A-Za-z0-9_]{0,39}$")
_KICK_LABEL = re.compile(r"^[A-Za-z][A-Za-z0-9_.:+-]{0,79}$")


def _kick_scalar_ok(v) -> bool:
    if v is None or isinstance(v, bool):
        return True
    if isinstance(v, (int, float)):
        return v == v and v not in (float("inf"), float("-inf"))
    return isinstance(v, str) and _KICK_LABEL.match(v) is not None


def _kick_record_ok(v, depth: int = 0) -> bool:
    return isinstance(v, dict) and len(v) <= 64 and all(
        isinstance(k, str) and _KICK_KEY.match(k) and (_kick_scalar_ok(x) or (depth < 2 and _kick_record_ok(x, depth + 1)))
        for k, x in v.items())


def check_kick_block(block: Raw) -> Raw:
    """A priced selective-kick block (`kick_overlay.PRICE_SCHEMA`) in the results contract's shape: the schema, its rule, a positive
    rankedT of kind `deterministic`, an integer qubits, the params, ledger, per-step records and phase charges, only those keys, and
    its arithmetic: the ranked T is the base T plus the kick's delta, the qubits are the base plus the gradient register and the
    peak extra, and the step records add to the totals."""
    if not isinstance(block, dict) or block.get("schema") != KICK_SCHEMA or not set(block) <= KICK_BLOCK_KEYS \
            or not {"rule", "rankedT", "tKind", "params", "ledger", "steps", "qubits"} <= set(block):
        raise ValueError(f"a priced selective kick is a {KICK_SCHEMA} block with only the keys {sorted(KICK_BLOCK_KEYS)}")
    p, steps = block["params"], block["steps"]
    for part in ("params", "ledger", "steps", "charges"):
        if part in block and not _kick_record_ok(block[part]):
            raise ValueError(f"a selective kick's {part} is not in the results contract's record grammar")
    if block["tKind"] != "deterministic" or not isinstance(block["rankedT"], (int, float)) or isinstance(block["rankedT"], bool) \
            or not block["rankedT"] > 0 or type(block["qubits"]) is not int or not set(steps) <= set(KICK_STEPS) or not steps:
        raise ValueError("a selective kick prices a positive deterministic rankedT, an integer qubits, on Step 2 and Step 4 only")
    ints = ("kicks", "identityTurns", "exactShortTurns", "nearGridKicks", "kickingLeaves", "gradientBits", "gradientQubits",
            "peakExtraQubits", "baseQubits", "rotationsSaved", "rotationsKept", "kickT", "shellDeltaT")
    if any(type(p.get(k)) is not int or p[k] < 0 for k in ints if k != "shellDeltaT") or type(p.get("shellDeltaT")) is not int \
            or p["shellDeltaT"] > 0:
        raise ValueError("a selective kick's counts are non-negative integers and its shell saving is not positive")
    if p["kicks"] != p["exactShortTurns"] + p["nearGridKicks"] or p["rotationsSaved"] != p["kicks"] + p["identityTurns"] \
            or any(sum(r[k] for r in steps.values()) != p[k] for k in ("kicks", "identityTurns", "exactShortTurns", "nearGridKicks",
                                                                         "kickingLeaves")):
        raise ValueError("a selective kick's step records do not add to its totals")
    if (p["kicks"] == 0) != (p["gradientQubits"] == 0) or p["gradientQubits"] != p["gradientBits"]:
        raise ValueError("a selective kick's gradient register is its widest kick's bits, and exists exactly when a kick is taken")
    if block["qubits"] != p["baseQubits"] + p["gradientQubits"] + p["peakExtraQubits"]:
        raise ValueError("a selective kick's qubits are the base plus the gradient register plus the peak extra")
    if block["rankedT"] != float(p["baseT"]) + p["deltaT"]:
        raise ValueError("a selective kick's ranked T is its base T plus its delta")
    if abs(p["deltaT"] - (-p["rotationSavedT"] + p["kickT"] + p["prepT"] + p["shellDeltaT"])) > 1e-6 * max(1.0, abs(p["deltaT"])):
        raise ValueError("a selective kick's delta T is its saved rotations, its kicks, its preparation and its shell")
    if block["ledger"]["spent"] > block["ledger"]["pool"] * (1 + 1e-9):
        raise ValueError("a selective kick spends more than the synthesis pool")
    return block


def _kick_price_of(block: Raw, rest: Raw, full: Raw) -> Raw:
    if any(k in rest for k in ("primitive", "leaf", "expected", "hybrid", "aqft", "qft", "readoutQft")) or "readout" not in rest:
        raise ValueError("R:kick-design: a selective kick price is on the measured reference run alone, beside no other price block")
    check_kick_block(block)
    base = _deterministic_price_of(rest)
    if block["params"]["baseT"] != float(base["T"]) or block["params"]["baseQubits"] != int(base["qubits"]):
        raise ValueError("a selective kick price was not priced on top of this panel's own measured price")
    return {**full, "T": block["rankedT"], "qubits": block["qubits"]}
# freeing:H3 end


def _leaf_price_of(block: Raw, rest: Raw, full: Raw) -> Raw:
    if "primitive" in rest:
        raise ValueError("R:leaf-twice: a PhaseProduct leaf price is never on one panel with a full-board primitive: the "
                         "uniform leaf is the primitive")
    check_leaf_block(block, "full")
    if "expected" in rest and block["tKind"] != "expected":
        raise ValueError("a leaf price beside an expected price is an expected T")
    base = _deterministic_price_of(rest)
    return {**full, "T": block["rankedT"], "qubits": block.get("qubits", base["qubits"])}


def leaf_t_kind(panel: Raw) -> Optional[str]:
    """The T kind of the leaf a panel ranks (its PhaseProduct `leaf` or its full run's), or None without one."""
    block = (panel.get("fullRun") or {}).get("leaf") if panel.get("fullRun") else panel.get("leaf")
    return None if block is None else block.get("tKind")


def standalone_price_of(panel: Raw) -> Raw:
    """The numbers a SINGLE-PRODUCT board shows: the standalone primitive's price when the panel carries one, the
    engine's own otherwise. The counterpart of `ranked_price_of` for the pp and ptp boards, whose `fullRun` is null.

    Like `readout`, a primitive price replaces T and qubits outright, because `primitive_overlay.project` returns both
    for the standalone circuit; the panel keeps the engine's own default price in the rest of its fields, as a
    design-bearing full-run panel keeps the coherent comparison beside `qft`.

    THE PRIMITIVE OVERLAY'S STRUCTURAL GUARANTEE IS RE-ASSERTED HERE, and this is the one place it could be lost. A row's `T` is a bare
    number with no kind beside it, and the two standalone primitives do not price the same kind of number: catalyticB2's
    T is DETERMINISTIC while adaptiveB3's 143,366,613 is an UNCONDITIONAL EXPECTATION over repeat-until-success probes.
    Substituting `rankedT` alone would let every consumer of a row read an expectation as the worst case that every
    other row's T is. So the substitution refuses a result that does not carry its own kind -- `rankedTKind` set, no
    bare `T`, and exactly one of `tDeterministic` / `tExpectedAdaptive` -- and the kind itself stays on the panel beside
    the row (`panel["primitive"]["rankedTKind"]`), which is the only place the pair can carry it: the published row schema
    is CLOSED and names no field for it, so a row that grows any key is rejected outright rather than ignored, and the row
    may not carry one (the accepted key set is pinned executably as `SITE_ROW_FIELDS` in
    `pytests/test_design_price_plumbing.py`). A primitive panel is consequently NOT publishable, which is exactly
    what the route promises -- it never publishes."""
    if "afKick" in panel:                                                                     # shave (K4)
        if panel.get("primitive") or "leaf" in panel:
            raise ValueError("an ancilla-free kick price is the PhaseProduct panel's only phase form")
        price = check_af_kick_block(panel["afKick"])
        return {**panel, "T": price["T"], "qubits": price["qubits"]}
    result = panel.get("primitive")
    if "leaf" in panel:
        # The declared PhaseProduct leaf replaces T and qubits outright, as a primitive does; the uniform leaf IS the
        # primitive, so the two are never on one panel.
        if result:
            raise ValueError("R:leaf-twice: a PhaseProduct panel prices a leaf or the catalyticB2 primitive, never both")
        block = check_leaf_block(panel["leaf"], panel.get("board", "pp"))
        return {**panel, "T": block["rankedT"], "qubits": block.get("qubits", panel["qubits"])}
    if not result:
        return panel
    if "T" in result:
        raise ValueError("a standalone primitive result must not carry a bare T: the row would read the number "
                         "without its kind, and adaptiveB3's T is an expectation, not a worst case")
    if not result.get("rankedTKind"):
        raise ValueError("a standalone primitive result names no kind for its ranked T; a deterministic T and an "
                         "expected T must never be read as the same number")
    priced = [value for value in (result.get("tDeterministic"), result.get("tExpectedAdaptive")) if value is not None]
    if len(priced) != 1 or priced[0] != result["rankedT"]:
        raise ValueError("a standalone primitive result must price exactly one of tDeterministic and "
                         "tExpectedAdaptive, and it must be the ranked T")
    return {**panel, "T": result["rankedT"], "qubits": result["qubits"]}


def row_of(panel: Raw, *, origin: str, name: str, created_at: str, pull_request_url: Optional[str], submission_id: Optional[str],
           detail: str) -> Raw:
    """A ledger row (no rank): the numbers a board shows, taken from the panel they came from."""
    full = panel["fullRun"]
    label = full["ladderLabel"] if full else panel["ladderLabel"]
    # freeing:C2 begin
    from . import steps_compose
    price = steps_compose.ranked_price_of(full) if full else standalone_price_of(panel)
    # freeing:C2 end
    return {
        "rowId": panel["rowId"], "origin": origin, "name": name, "T": price["T"],
        # The row's T is the expected T exactly when its panel ranks an expected price: a full run's `expected` block,
        # or a PhaseProduct leaf (on either board) whose T is an expectation.
        **({"tKind": "expected"} if (full and "expected" in full) or leaf_t_kind(panel) == "expected"
           or ((full or panel).get("afKick") or {}).get("rankedTKind") == "expectedAdaptive"
           or ((full or {}).get("primitive") or {}).get("rankedTKind") == "expectedAdaptive"
           or ((full or {}).get("quotient") or {}).get("tKind") == "expected" else {}),
        "qubits": price["qubits"], "ladder": ladder_of(label), "ladderLabel": label,
        "createdAt": created_at, "pullRequestUrl": pull_request_url, "submissionId": submission_id,
        "trust": trust_of(panel["verification"]), "detail": detail,
    }


def panel_path(epoch: str, row_id: str, board: str, delta: str) -> str:
    return f"/results/v2/e/{epoch}/policies/{row_id}/{board}-{delta}.json"


def chart_path(epoch: str, board: str, delta: str) -> str:
    return f"/results/v2/e/{epoch}/library/chart/{board}-{delta}.json"


def chart_of(series: Raw, *, epoch: str, board: str, delta: str) -> Raw:
    """The reference library for one board and delta, cut to what a chart draws."""
    return {"schema": "forshor.chart/v2", "epoch": epoch, "board": board, "delta": delta, "series": {
        name: [{"n": p["n"], "T": p["T"], "ladderLabel": p.get("ladder_str")} for p in series.get(name, [])]
        for name in ("reference", "kmy", "champions", "all_sto")}}


def benchmarks_of(series: Raw, n: int = 2048) -> List[Raw]:
    out = []
    for key, label, note in (("kmy", "Benchmark from the Kahanamoku-Meyer and Yao tables", "The planner's optimum over the explicit tables of Kahanamoku-Meyer and Yao, priced by the same engine."),
                             ("reference", "STO reference policy", "ShorTableOptimization's reference policy, priced by the same engine.")):
        p = next((x for x in series.get(key, []) if x["n"] == n), None)
        if p:
            out.append({"id": key, "label": label, "T": p["T"], "ladderLabel": p.get("ladder_str"), "note": note})
    return out
