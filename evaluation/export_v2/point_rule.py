"""The boards' point rule: which admission path a PhaseProduct table takes, decided by its interpolation points.

    from export_v2 import point_rule
    point_rule.policy_rule(policy_json)          # "dyadic-sto" or "general-kernel"
    point_rule.point_gate(bands)                 # per band: [{"band": i, "pointRule": ...}], any point spelling
    point_rule.table_problems(mode, k, points, ops)   # STO's table contract without its point clause
    point_rule.check_policy(policy_json, n)      # the Python cross-check of the general path (never a verdict)
    point_rule.kernel_block(board_check, pin)    # ForShor's kernel record, read from the document it printed
    point_rule.ladder_module(ladder)             # the Lean file that pins the exact ladder (`lean_lib PolicyBoardLadder`)

THE RULE
-----------------------------------------------------------------------------------------------------
STO's table contract (`TableGeneration/RecursiveCost/BandedPolicy/Defs.lean`, `PolicyTable.check`) is six conjuncts:

    2 <= k  &&  length pts = pointCount mode k  &&  (pts.map normalizePoint).Nodup  &&  pts.all validPoint?
            &&  progConsumesPts? start ops pts  &&  safeProg? ops  &&  returnsToStartCheck ops start

`validPoint?` (`TableGeneration/Spec.lean`) admits 0, infinity and signed powers of two and their reciprocals. It is the
only conjunct that looks at what a point is, and no proof of STO's mirror uses it (each discards it when it unpacks
`check`); the exact width (`Tight.lean`) reads only the program. The costing never reads a point at all: a level costs
the table's operation census at the exact child width.

  * `dyadic-sto`: every point of every band passes `validPoint?`. The policy takes exactly the path it always took: the
    STO mirror (`scripts/check_banded_policy.py`, kernel-checked `policy.check = true` and the exact-width theorems).
    Nothing here runs and nothing is added to its evidence, so its records and receipts are byte-identical.
  * `general-kernel`: some point is not dyadic (3, -3, 1/3, 5, ...). The verdict is ForShor's kernel's, in the
    submission's own build: `PolicySubmission.board_check : Shor.Board.obligation policy.policy = true` (ForShor
    `Submission/BoardCheck.lean`: every band passes STO's contract without `validPoint?`, the exact-width threshold rule
    holds at 2048, the compiler's exact widths are the board's), and `PolicySubmission.board_ladder`, which pins the
    exact ladder to a literal (`ladder_module`, built as `lean_lib PolicyBoardLadder`). ForShor's document carries the
    first as `board_check` (`kernel_block`). This module's Python mirror of the same contract and rule
    (`check_policy`) runs beside it as a cross-check only: a disagreement is a tool failure, never a pass, and a record
    without the kernel's fields is refused. The record and the evidence say `pointRule: "general-kernel"`.

A PhaseTripleProduct policy takes the same split (`PTP_FLAVOUR`). ForShor's own PhaseTripleProduct contract
(`Implementation/PhaseTripleProduct/Proofs/Table/Contract.lean`) is STO's table contract on `3k - 2` points without
`validPoint?` (that clause is the benchmark's dyadic rule, which no proof of the development uses), so the submission's own
build kernel-checks `PTPPolicySubmission.check` (the tables and the strict decrease of the thresholds) and
`PTPPolicySubmission.chain_exact` (the exact-width threshold rule from 2048) for any points, and `lean_lib
PTPPolicyBoardLadder` pins the exact ladder to a literal (`board_ladder`). A policy whose points are all dyadic still takes
STO's PhaseTripleProduct mirror (`scripts/check_ptp_policy.py`) with the evidence it always had.

Points are accepted in every spelling the pipeline uses: the site's strings ("3", "-1/3", "inf"), the engine's pairs
(("int", z) / ("frac", m)), ForShor's printed dicts ({"kind": "int", "z": z} / {"kind": "frac", "m": m}) and the tree
route's printed pairs ([is_reciprocal, value]). `frac m` is the point 1/m and `frac 0` is infinity.
"""
from __future__ import annotations

import hashlib
import importlib.util
import json
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

DYADIC = "dyadic-sto"
GENERAL = "general-kernel"
#: The envelope's `harness` and the evidence's `claim` on the general path (the STO mirror's are
#: `check_banded_policy` / `policy-algebra-and-exact-widths`, unchanged).
HARNESS = "forshor_board_check"
CLAIM = "policy-algebra-and-exact-widths-by-forshor-kernel"
TOOL = "export_v2/point_rule.py"
#: What the kernel proved, in the submission's build (`board_check`) and in `lean_lib PolicyBoardLadder` (`board_ladder`).
BOARD_CHECK = "PolicySubmission.board_check"
BOARD_LADDER = "PolicySubmission.board_ladder"
KERNEL_THEOREMS = (BOARD_CHECK, BOARD_LADDER)
#: The PhaseTripleProduct board's general path differs from the PhaseProduct one in the names it carries, not in its logic: the
#: harness and claim the evidence names, the theorems the submission's build proved (`check` and `chain_exact` are ForShor's own
#: PhaseTripleProduct check, which carries no point clause; `board_ladder` is `lean_lib PTPPolicyBoardLadder`), the statement of the
#: first, and the ForShor library that builds the ladder module. The PhaseProduct constants above are unchanged, so its records are too.
PTP_HARNESS = "forshor_ptp_board_check"
PTP_CLAIM = "ptp-policy-algebra-and-exact-widths-by-forshor-kernel"
PTP_CHECK = "PTPPolicySubmission.check"
PTP_CHAIN = "PTPPolicySubmission.chain_exact"
PTP_LADDER = "PTPPolicySubmission.board_ladder"
PTP_KERNEL_THEOREMS = (PTP_CHECK, PTP_CHAIN, PTP_LADDER)
PTP_CHECK_STATEMENT = "PTPPolicySubmission.policy.check = true"
BOARD_CHECK_STATEMENT = "Shor.Board.obligation PolicySubmission.policy.policy = true"
BOARD_WIDTH = 2048
PAIR, TRIPLE = "PhaseProduct", "PhaseTripleProduct"
#: Per mode: the evidence's harness and claim, the kernel's theorems and statement, the ladder module's library (`lean_lib`) and
#: its file's name inside ForShor's `Submission/`, and the document field ForShor prints (`board_check`, PhaseProduct only prints the ladder).
FLAVOUR = {
    PAIR: {"harness": HARNESS, "claim": CLAIM, "theorems": KERNEL_THEOREMS, "statement": BOARD_CHECK_STATEMENT,
           "library": "PolicyBoardLadder", "check": BOARD_CHECK, "printsLadder": True, "namespace": "PolicySubmission"},
    TRIPLE: {"harness": PTP_HARNESS, "claim": PTP_CLAIM, "theorems": PTP_KERNEL_THEOREMS, "statement": PTP_CHECK_STATEMENT,
             "library": "PTPPolicyBoardLadder", "check": PTP_CHECK, "printsLadder": False, "namespace": "PTPPolicySubmission"},
}
OP_ARITY = {"shiftL": 2, "shiftR": 2, "negate": 1, "addScaled": 4, "phaseProduct": 1}
_TREE_OPS = {0: "shiftL", 1: "shiftR", 2: "negate", 3: "addScaled", 4: "phaseProduct"}
_SCRIPTS = Path(__file__).resolve().parents[2] / "scripts"


class PointRuleError(ValueError):
    """An input that is not a point or an operation in any of the accepted spellings."""


# ----------------------------------------------------------------------------- points

Point = Tuple[str, int]


def point_of(p: Any) -> Point:
    """("int", z) or ("frac", m) for a point in any accepted spelling (not normalised)."""
    if isinstance(p, dict):
        if p.get("kind") == "int":
            return ("int", int(p["z"]))
        if p.get("kind") == "frac":
            return ("frac", int(p["m"]))
        raise PointRuleError(f"unreadable point {p!r}")
    if isinstance(p, (list, tuple)) and len(p) == 2:
        tag, v = p
        if type(tag) is bool:                                   # the tree route's [is_reciprocal, value]
            return ("frac" if tag else "int", int(v))
        if tag in ("int", "frac"):
            return (str(tag), int(v))
        raise PointRuleError(f"unreadable point {p!r}")
    s = str(p).strip()
    try:
        if s == "inf":
            return ("frac", 0)
        if "/" in s:
            num, den = s.split("/")
            if int(num) not in (1, -1):
                raise PointRuleError(f"point {s!r}: only 1/m and -1/m are table points")
            return ("frac", int(num) * int(den))
        return ("int", int(s))
    except ValueError as error:
        raise PointRuleError(f"unreadable point {p!r}") from error


def normalize_point(p: Any) -> Point:
    """Spec.lean `normalizePoint`: frac 1 -> int 1, frac -1 -> int -1, everything else unchanged."""
    kind, v = point_of(p)
    return ("int", v) if kind == "frac" and v in (1, -1) else (kind, v)


def valid_point(p: Any) -> bool:
    """Spec.lean `validPoint?`: the value (int z, or m of frac m) is 0 or a signed power of two."""
    v = abs(point_of(p)[1])
    return v == 0 or v & (v - 1) == 0


def point_text(p: Any) -> str:
    kind, v = point_of(p)
    if kind == "int":
        return str(v)
    return "inf" if v == 0 else f"{'-' if v < 0 else ''}1/{abs(v)}"


def _band_points(band: Dict[str, Any]) -> list:
    for key in ("point_order", "pointOrder", "points"):
        if key in band:
            return list(band[key])
    if isinstance(band.get("table"), dict):
        return _band_points(band["table"])
    raise PointRuleError("a band without points")


def _band_ops(band: Dict[str, Any]) -> list:
    for key in ("operations", "ops"):
        if key in band:
            return list(band[key])
    if isinstance(band.get("table"), dict):
        return _band_ops(band["table"])
    raise PointRuleError("a band without operations")


def table_rule(points: Iterable[Any]) -> str:
    """`dyadic-sto` when every point passes `validPoint?`, else `general-kernel`."""
    return DYADIC if all(valid_point(p) for p in points) else GENERAL


def point_gate(bands: Sequence[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """The gate, per band: `[{"band": i, "pointRule": "dyadic-sto" | "general-kernel"}]`. `bands` in any accepted
    spelling: a policy's bands (`point_order`), ForShor's printed bands or the tree route's raw bands (`points`)."""
    return [{"band": i, "pointRule": table_rule(_band_points(b))} for i, b in enumerate(bands)]


def policy_rule(policy_json: Dict[str, Any]) -> str:
    """`general-kernel` when any band of the policy has a non-dyadic point, else `dyadic-sto` (the STO mirror's path)."""
    return GENERAL if any(r["pointRule"] == GENERAL for r in point_gate(policy_json.get("bands") or [])) else DYADIC


def non_dyadic_points(bands: Sequence[Dict[str, Any]]) -> List[str]:
    """Every point that leaves the STO path, as `band i, point j = p` (both counted from 0)."""
    return [f"band {i}, point {j} = {point_text(p)}"
            for i, b in enumerate(bands) for j, p in enumerate(_band_points(b)) if not valid_point(p)]


# ----------------------------------------------------------------------------- the dyadic-only engine helpers

class NonDyadicRefused(PointRuleError):
    """A pricer whose leaf costs assume dyadic points was asked to price a table on a non-dyadic point."""


#: Engine helpers that cost a phase-product leaf from the class "dyadic, resolution at most the root's", or that assume
#: every Toom weight c_l(2^m) is an integer. With dyadic points c_l(2^m) is an integer, so a dyadic root turn stays
#: dyadic down the recursion; with a point such as 3 or 1/3 it is not (denominators 5, 7, 19, ... appear), the leaves
#: are generic, and a class bound would under-price them. No board pricer uses them today (the phase-step catalysis
#: prices exact turns, `leaf_census`); `pytests/test_dyadic_tripwire.py` holds every call site in `export_v2` and the
#: intake to `require_dyadic_for` or to a stated reason why the call does not read a policy's tables.
DYADIC_ONLY_HELPERS = {
    "child_turn": "l2q_full/catalysis/spec.py: a child's turn is the parent's times c_l(2^m), dyadic only if that is an integer",
    "leaf_turn": "l2q_full/catalysis/spec.py: the leaf turn along a path of Toom weights",
    "leaf_class_cost": "l2q_full/catalysis/spec.py: the worst case over a class 'dyadic, resolution <= res'",
    "leaf_cost_class": "l2q_full/catalysis/leaf.py: the same class cost, by kind 'dyadic' or 'generic'",
    "child_losses": "Clifford_plus_T_scaling/tcount/leaf_census.py: bits each child loses, v2(c_l(2^m)) of an integer weight",
    "leaf_resolutions": "Clifford_plus_T_scaling/tcount/leaf_census.py: the resolution walk on integer weights",
    "LeafCensus": "Clifford_plus_T_scaling/tcount/leaf_census.py: the merged-catalysis census by turn class",
    "grid_profile": "Clifford_plus_T_scaling/tcount/fair.py: the dyadic site grid (res - i - j per site)",
}
#: Engine modules whose censuses carry the class (the production catalysis census and its wiring).
DYADIC_ONLY_MODULES = ("catalysis.budget", "catalysis.wiring_pp", "catalysis.wiring_stack", "tcount.leaf_census",
                       "tcount.catalysis", "rotation_histogram")


def require_dyadic_for(policy: Any, consumer: str) -> None:
    """Refuse, by name, a policy with a non-dyadic point before `consumer` prices it with a dyadic-only helper
    (`DYADIC_ONLY_HELPERS`). `policy` is policy JSON or the engine's `tcost` Policy."""
    if isinstance(policy, dict):
        bands = policy.get("bands") or []
    else:
        bands = [{"point_order": list(b.table.point_order)} for b in policy.bands]
    bad = non_dyadic_points(bands)
    if bad:
        raise NonDyadicRefused(
            f"{consumer} prices phase-product leaves with the leaf-turn class 'dyadic, resolution at most the root's', "
            f"which holds only when every Toom weight c_l(2^m) is an integer; a table on a non-dyadic point breaks that "
            f"({'; '.join(bad[:3])}{' and more' if len(bad) > 3 else ''}), so the table is refused rather than "
            "under-priced")


# ----------------------------------------------------------------------------- operations

def op_of(o: Any) -> tuple:
    """("shiftL"|"shiftR", i, n) | ("negate", i) | ("addScaled", dst, src, negSrc, shift) | ("phaseProduct", i), from the
    site's lists (sign +-1), the engine's dicts, ForShor's printed dicts or the tree route's numeric codes."""
    if isinstance(o, dict):
        kind = o.get("op")
        if kind == "addScaled":
            return (kind, int(o["dst"]), int(o["src"]), bool(o.get("negSrc", False)), int(o.get("shift", 0)))
        if kind in ("shiftL", "shiftR"):
            return (kind, int(o["i"]), int(o.get("n", o.get("by", 0))))
        if kind in ("negate", "phaseProduct"):
            return (kind, int(o["i"]))
        raise PointRuleError(f"unreadable operation {o!r}")
    if not isinstance(o, (list, tuple)) or not o:
        raise PointRuleError(f"unreadable operation {o!r}")
    kind = _TREE_OPS.get(o[0]) if type(o[0]) is int else o[0]
    if kind not in OP_ARITY or len(o) != 1 + OP_ARITY[kind]:
        raise PointRuleError(f"unreadable operation {o!r}")
    if kind == "addScaled":
        neg = o[3]
        if type(o[0]) is int:                                   # tree codes: [3, dst, src, negSrc (0/1), shift]
            neg = bool(neg)
        elif neg in (1, -1) and type(neg) is int:
            neg = neg == -1
        else:
            raise PointRuleError(f"addScaled sign must be +1 or -1, got {neg!r}")
        return (kind, int(o[1]), int(o[2]), neg, int(o[4]))
    return (kind, *(int(x) for x in o[1:]))


def _site_op(op: tuple) -> list:
    if op[0] == "addScaled":
        return ["addScaled", op[1], op[2], -1 if op[3] else 1, op[4]]
    return list(op)


# ----------------------------------------------------------------------------- STO's contract without validPoint?

def point_count(mode: str, k: int) -> int:
    """Spec.lean `ProductMode.pointCount`: 2k - 1 (PhaseProduct), 3k - 2 (PhaseTripleProduct)."""
    if mode == PAIR:
        return 2 * k - 1
    if mode == TRIPLE:
        return 3 * k - 2
    raise PointRuleError(f"unknown mode {mode!r}")


def expected_row(k: int, p: Point) -> List[int]:
    """Language.lean `expectedRow`: int z -> z^j; frac m -> m^(k-1-j)."""
    kind, v = p
    return [v ** j for j in range(k)] if kind == "int" else [v ** (k - 1 - j) for j in range(k)]


def _apply(state: List[List[int]], op: tuple) -> Optional[List[List[int]]]:
    """Language.lean `applyOp?`: the new state, or None for an inexact right shift."""
    kind = op[0]
    out = [row[:] for row in state]
    if kind == "shiftL":
        out[op[1]] = [c * 2 ** op[2] for c in state[op[1]]]
    elif kind == "shiftR":
        m = 2 ** op[2]
        if any(c % m for c in state[op[1]]):
            return None
        out[op[1]] = [c // m for c in state[op[1]]]
    elif kind == "negate":
        out[op[1]] = [-c for c in state[op[1]]]
    elif kind == "addScaled":
        _, d, s, neg, sh = op
        sign = -1 if neg else 1
        out[d] = [a + sign * b * 2 ** sh for a, b in zip(state[d], state[s])]
    return out


def table_problems(mode: str, k: int, points: Sequence[Any], ops: Sequence[Any]) -> List[str]:
    """Every conjunct of `PolicyTable.check mode T` except `T.pts.all validPoint?` that fails, as one sentence each
    (empty when the table passes). A transcription of Defs.lean / Language.lean, sharing no code with the engine."""
    if type(k) is not int or k < 2:
        return [f"k = {k}: the contract needs k >= 2"]
    problems: List[str] = []
    try:
        pts = [point_of(p) for p in points]
        prog = [op_of(o) for o in ops]
    except PointRuleError as error:
        return [str(error)]
    for index, op in enumerate(prog):
        regs = op[1:3] if op[0] == "addScaled" else op[1:2]
        if any(not 0 <= r < k for r in regs):
            return [f"operation {index} {_site_op(op)}: register out of range for k = {k}"]
        if op[0] in ("shiftL", "shiftR") and op[2] < 0 or op[0] == "addScaled" and op[4] < 0:
            return [f"operation {index} {_site_op(op)}: a negative shift"]
    want = point_count(mode, k)
    if len(pts) != want:
        problems.append(f"point count: {len(pts)} points, {mode} k = {k} needs {want}")
    normal = [normalize_point(p) for p in pts]
    if len(set(normal)) != len(normal):
        dup = sorted({point_text(p) for p in normal if normal.count(p) > 1})
        problems.append(f"points not distinct after normalization: {', '.join(dup)}")
    # progConsumesPts?: replay, matching each phaseProduct's register against the next point's row
    start = [[int(i == j) for j in range(k)] for i in range(k)]
    state, remaining, consumed = start, list(pts), True
    for index, op in enumerate(prog):
        if op[0] == "phaseProduct":
            if not remaining:
                problems.append(f"consumption: phaseProduct {index} on r{op[1]} has no point left")
                consumed = False
                break
            pt = remaining.pop(0)
            if state[op[1]] != expected_row(k, pt):
                problems.append(f"consumption: phaseProduct {index} finds r{op[1]} = {state[op[1]]}, the row of point "
                                f"{point_text(pt)} is {expected_row(k, pt)}")
                consumed = False
                break
            continue
        nxt = _apply(state, op)
        if nxt is None:
            problems.append(f"consumption: operation {index} {_site_op(op)} is an inexact right shift")
            consumed = False
            break
        state = nxt
    if consumed and remaining:
        problems.append(f"consumption: {len(remaining)} point(s) never consumed")
    # safeProg?: every addScaled has dst != src
    bad = [i for i, op in enumerate(prog) if op[0] == "addScaled" and op[1] == op[2]]
    if bad:
        problems.append(f"safety: addScaled with dst = src at operation(s) {bad}")
    # returnsToStartCheck: run? the whole program (phaseProduct is the identity), then compare with the start
    state = start
    for op in prog:
        state = _apply(state, op) if state is not None else None
    if state is None:
        problems.append("return: the program has an inexact right shift")
    elif state != start:
        problems.append("return: the program does not return to the start state")
    return problems


def sorted_desc(thresholds: Sequence[int]) -> bool:
    """Defs.lean `sortedDesc`: thresholds strictly decrease."""
    return all(b < a for a, b in zip(thresholds, thresholds[1:]))


def admit_tables(bands: Sequence[Dict[str, Any]], mode: str = PAIR) -> Dict[str, Any]:
    """The gate for a route that runs ForShor's kernel check itself and no STO mirror (the tree route): per band its point
    rule and the STO contract without `validPoint?`, for every band whatever its rule.

        {"pointRule": "dyadic-sto" | "general-kernel",      # general when any band is
         "bands": [{"band": i, "pointRule": ..., "problems": [...]}],
         "admissible": bool}                                  # no band has a problem

    `bands` in any accepted spelling (the tree route's raw bands: `points` as [is_reciprocal, value], `ops` as codes)."""
    out = []
    for gate, band in zip(point_gate(bands), bands):
        problems = table_problems(mode, band.get("k"), _band_points(band), _band_ops(band))
        out.append({**gate, "problems": problems})
    rule = GENERAL if any(b["pointRule"] == GENERAL for b in out) else DYADIC
    return {"pointRule": rule, "bands": out, "admissible": not any(b["problems"] for b in out)}


# ----------------------------------------------------------------------------- exact widths and the threshold rule

def _exact_width_module():
    """`scripts/exact_width.py` (the transcription of Tight.lean the STO harness already uses in its fast mode), loaded by
    path so that `scripts/` never enters `sys.path`."""
    mod = globals().get("_EXACT_WIDTH")
    if mod is None:
        spec = importlib.util.spec_from_file_location("_point_rule_exact_width", _SCRIPTS / "exact_width.py")
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        globals()["_EXACT_WIDTH"] = mod
    return mod


def _site_bands(policy_json: Dict[str, Any]) -> List[Dict[str, Any]]:
    return [{"threshold": int(b["threshold"]), "k": int(b["k"]), "operations": [_site_op(op_of(o)) for o in _band_ops(b)]}
            for b in policy_json["bands"]]


def exact_ladder(policy_json: Dict[str, Any], n: int) -> List[Dict[str, Optional[int]]]:
    """`BandedPolicy.ladderTight P n`: [{"width", "k"}], the last rung the leaf (k None)."""
    return _exact_width_module().exact_ladder({"bands": _site_bands(policy_json)}, n)


def threshold_failure(policy_json: Dict[str, Any], n: int) -> Optional[Dict[str, Any]]:
    """The first rung of the exact-width recursion from `n` that breaks `chainContractsTight` (a band chosen at a width
    below its k, or one that does not shrink the width), as `check_banded_policy.threshold_failure_py` reports it; None
    when the rule holds."""
    ew = _exact_width_module()
    bands = _site_bands(policy_json)
    w = n
    while True:
        b = ew.choose(bands, w)
        if b is None:
            return None
        child = ew.exact_width(b["k"], b["operations"], w)
        if w < b["k"]:
            return {"kind": "degenerate_limbs", "band": bands.index(b), "threshold": b["threshold"], "k": b["k"], "width": w, "child_width": child}
        if not child < w:
            return {"kind": "no_shrink", "band": bands.index(b), "threshold": b["threshold"], "k": b["k"], "width": w, "child_width": child}
        w = child


def threshold_reason(f: Dict[str, Any], n: int) -> str:
    """`check_banded_policy.threshold_reason`, the same sentence (a test holds the two equal)."""
    why = (f"the width is below k, so its lower limbs (width {f['width']} // {f['k']} = 0) are degenerate"
           if f["kind"] == "degenerate_limbs" else
           f"it does not shrink the width (exact child width {f['child_width']} >= {f['width']})")
    return (f"threshold too low: band {f['band']} (threshold {f['threshold']}, k = {f['k']}) is applied at width "
            f"{f['width']} on the exact-width recursion from {n}, where its exact child width is {f['child_width']}: "
            f"{why} (BandedPolicy.chainContractsTight {n} = false)")


# ----------------------------------------------------------------------------- the general path's record

def policy_bytes(policy_json: Dict[str, Any]) -> bytes:
    """The bytes of the policy file the mirror hashes (`evidence.run_mirror` writes the same)."""
    return json.dumps(policy_json, indent=1, ensure_ascii=False).encode("utf-8")


def check_policy(policy_json: Dict[str, Any], n: int, *, policy_sha256: Optional[str] = None) -> Dict[str, Any]:
    """The Python cross-check of the general path, in the STO mirror record's shape (`verdict`, `mode`, `bands`,
    `target_width`, `widths_rule`, `exact_ladder`, `rejection` {stage, reason, detail}) plus `pointRule` and the
    per-band gate. It is never the verdict: ForShor's kernel decides (`kernel_record`), and this must agree with it. It
    is a pure function of the policy and `n` (no clock, no paths), so a publisher re-derives it and compares.

    Refusals use the STO mirror's stages and sentences: `check` ("thresholds not strictly decreasing" / "band(s) [i]
    fail STO's table contract"), `threshold` (`threshold_reason`). A dyadic policy is refused at `points`: it takes the
    STO mirror, never this path. A PhaseTripleProduct policy is held to the same contract with `3k - 2` points
    (`point_count`), and its ladder is the same function of the program (`PTP.ptpTightWidth` is the PhaseProduct exact
    width: both read one operand's box and nothing else)."""
    mode = policy_json.get("mode")
    bands = policy_json.get("bands") or []
    rec: Dict[str, Any] = {
        "tool": TOOL, "pointRule": GENERAL,
        "policy_sha256": policy_sha256 or hashlib.sha256(policy_bytes(policy_json)).hexdigest(),
        "target_width": n, "widths_rule": "exact", "verdict": None, "mode": mode,
        "bands": [{"threshold": b.get("threshold"), "k": b.get("k")} for b in bands],
    }

    def reject(stage: str, reason: str, detail: Any = "") -> Dict[str, Any]:
        rec["verdict"] = "rejected"
        rec["rejection"] = {"stage": stage, "reason": reason,
                            "detail": detail if isinstance(detail, str) else json.dumps(detail, ensure_ascii=False)}
        return rec

    try:
        gate = point_gate(bands)
    except PointRuleError as error:
        return reject("parse", str(error))
    rec["pointRules"] = gate
    if mode not in FLAVOUR:
        return reject("parse", f"unknown mode {mode!r}")
    if all(g["pointRule"] == DYADIC for g in gate):
        return reject("points", "every point is dyadic: this policy is checked by the STO mirror "
                                f"({'check_ptp_policy' if mode == TRIPLE else 'check_banded_policy'}), not by the general path")
    if not bands:
        return reject("check", "a policy needs at least one band")
    problems = {}
    for i, b in enumerate(bands):
        try:
            got = table_problems(mode, b.get("k"), _band_points(b), _band_ops(b))
        except PointRuleError as error:
            got = [str(error)]
        if got:
            problems[i] = got
    thresholds = [b.get("threshold") for b in bands]
    if not all(type(t) is int and t >= 0 for t in thresholds):
        return reject("parse", "band thresholds must be non-negative integers")
    if not sorted_desc(thresholds):
        return reject("check", "thresholds not strictly decreasing", {"thresholds": thresholds})
    if problems:
        bad = sorted(problems)
        first = problems[bad[0]][0]
        return reject("check", f"band(s) {bad} fail STO's table contract (without its point clause): band {bad[0]}: {first}",
                      {"problems": {str(i): p for i, p in problems.items()}})
    rec["exact_ladder"] = exact_ladder(policy_json, n)
    f = threshold_failure(policy_json, n)
    if f is not None:
        return reject("threshold", threshold_reason(f, n), {"failure": f, "exact": rec["exact_ladder"]})
    rec["verdict"] = "accepted"
    return rec


# ----------------------------------------------------------------------------- the kernel's record

def ladder_module(ladder: Sequence[Dict[str, Optional[int]]], mode: str = PAIR) -> str:
    """ForShor's `Submission/PolicyBoardLadder.lean` (PhaseTripleProduct: `Submission/PTPPolicyBoardLadder.lean`) for this
    exact ladder: `board_ladder` states that `Shor.Board.ladder policy.policy 2048` (PhaseTripleProduct:
    `policy.ladderX 2048`) is this literal, by `decide +kernel`, and the axiom audit. The ladder comes from the
    cross-check (`check_policy`), and the build is what checks it: a literal that is not the kernel's ladder does not build."""
    rungs = []
    for r in ladder:
        w, k = r["width"], r["k"]
        if type(w) is not int or w < 0 or not (k is None or (type(k) is int and k >= 0)):
            raise PointRuleError(f"not a ladder rung: {r!r}")
        rungs.append(f"({w}, {'none' if k is None else f'some {k}'})")
    if mode == TRIPLE:
        return ("import ForShor.ShorVerification.Submission.PTPPolicyCheck\n\n"
                "/-! The submitted PhaseTripleProduct policy's exact ladder at the board width, written by the submissions verifier. -/\n\n"
                "namespace PTPPolicySubmission\n\n"
                "theorem board_ladder :\n"
                f"    _root_.PTPPolicySubmission.policy.ladderX _root_.PTPPolicySubmission.target =\n      [{', '.join(rungs)}] := by\n"
                "  decide +kernel\n\n"
                "#assert_axioms _root_.PTPPolicySubmission.board_ladder\n\n"
                "end PTPPolicySubmission\n")
    return ("import ForShor.ShorVerification.Submission.PolicyCheck\n\n"
            "/-! The submitted policy's exact ladder at the board width, written by the submissions verifier. -/\n\n"
            "namespace PolicySubmission\n\n"
            "theorem board_ladder :\n"
            f"    Shor.Board.ladder policy.policy Shor.Board.boardWidth =\n      [{', '.join(rungs)}] := by\n"
            "  decide +kernel\n\n"
            "#assert_axioms _root_.PolicySubmission.board_ladder\n\n"
            "end PolicySubmission\n")


def kernel_block(board_check: Any, forshor_commit: str, mode: str = PAIR,
                 ladder: Optional[Sequence[Dict[str, Optional[int]]]] = None) -> Dict[str, Any]:
    """ForShor's kernel record of a non-dyadic policy, from the `board_check` field its document carries, in the
    evidence's spelling (`theorems` gains `board_ladder` once `lean_lib PolicyBoardLadder` has built). Raises
    `PointRuleError` when the field is absent or is not exactly what ForShor's `PolicyMain.boardCheckFields` prints.

    PhaseTripleProduct (`mode`): the document's `board_check` names `PTPPolicySubmission.check` and carries no ladder (the
    submission's own `check` and `chain_exact` are the kernel's verdict on the tables and the threshold rule); the exact
    ladder is `ladder`, the cross-check's, and `lean_lib PTPPolicyBoardLadder` is what proves it equal to the kernel's."""
    if not isinstance(board_check, dict):
        raise PointRuleError("ForShor's document carries no board_check: the verifier that compiled it does not "
                             "kernel-check tables on non-dyadic points")
    flavour = FLAVOUR.get(mode)
    if flavour is None:
        raise PointRuleError(f"unknown mode {mode!r}")
    want = {"point_rule", "theorem", "statement", "checks", "width"} | ({"exact_ladder"} if flavour["printsLadder"] else set())
    if set(board_check) != want:
        raise PointRuleError(f"board_check has fields {sorted(board_check)}, not {sorted(want)}")
    if (board_check["point_rule"], board_check["theorem"], board_check["statement"], board_check["width"]) != \
            (GENERAL, flavour["check"], flavour["statement"], BOARD_WIDTH):
        raise PointRuleError(f"board_check does not name the general rule, {flavour['check']} and its "
                             "statement at width 2048")
    if not flavour["printsLadder"]:
        board_check = {**board_check, "exact_ladder": ladder}
    ladder = board_check["exact_ladder"]
    if not isinstance(ladder, list) or not ladder or not all(
            isinstance(r, dict) and set(r) == {"width", "k"} and type(r["width"]) is int
            and (r["k"] is None or type(r["k"]) is int) for r in ladder) or ladder[-1]["k"] is not None:
        raise PointRuleError("board_check's exact_ladder is not a ladder ending at the leaf")
    if not (isinstance(forshor_commit, str) and len(forshor_commit) == 40):
        raise PointRuleError("the ForShor commit the kernel ran at is not a full commit id")
    return {"forshorCommit": forshor_commit, "theorems": [flavour["check"]], "statement": flavour["statement"],
            "width": BOARD_WIDTH, "exactLadder": [{"width": r["width"], "k": r["k"]} for r in ladder]}


def kernel_record(policy_json: Dict[str, Any], kernel: Dict[str, Any], cross: Dict[str, Any],
                  policy_sha256: str) -> Dict[str, Any]:
    """The general path's record: the kernel's verdict (`kernel`, with both theorems) and the Python cross-check
    (`crossCheck`), in the STO mirror record's shape. Only an accepted cross-check that agrees with the kernel's ladder
    is ever recorded (`check_kernel_record`)."""
    return {"tool": FLAVOUR.get(policy_json.get("mode"), FLAVOUR[PAIR])["harness"], "pointRule": GENERAL, "policy_sha256": policy_sha256,
            "target_width": BOARD_WIDTH, "widths_rule": "exact", "verdict": "accepted", "mode": policy_json.get("mode"),
            "bands": [{"threshold": b.get("threshold"), "k": b.get("k")} for b in policy_json.get("bands") or []],
            "exact_ladder": kernel["exactLadder"], "kernel": kernel, "crossCheck": cross}


def _kernel_pin_ok(commit: Any, pinned: str) -> bool:
    """Whether a kernel record built at ForShor `commit` is accepted under the pinned verifier `pinned`: the pin itself,
    or the verifier pin of a recorded earlier readout pair (`readout_pins.RECORDED_READOUT_PAIRS`). A published
    row keeps the kernel proof it was published with after the pin moves; a record at any other revision is refused."""
    from .readout_pins import RECORDED_READOUT_PAIRS
    return commit == pinned or any(commit == pin for pin, _ in RECORDED_READOUT_PAIRS)


def check_kernel_record(rec: Any, policy_json: Dict[str, Any], n: int, forshor_commit: str) -> Optional[str]:
    """Why `rec` is not a general-path record for `policy_json` at width `n` from the kernel at `forshor_commit`, or None.
    The kernel's fields must be complete (both theorems, the pinned commit, the board width, a ladder), and the
    cross-check must be the one re-derived here, accepted, with the kernel's ladder: a record without the kernel's
    proof, or whose cross-check disagrees with it, is refused."""
    flavour = FLAVOUR.get(policy_json.get("mode"))
    if flavour is None or not isinstance(rec, dict) or rec.get("tool") != flavour["harness"] or rec.get("pointRule") != GENERAL:
        return "not a general-path record"
    kernel = rec.get("kernel")
    if not isinstance(kernel, dict) or set(kernel) != {"forshorCommit", "theorems", "statement", "width", "exactLadder",
                                                       "ladderModuleSha256"}:
        return "the record carries no complete kernel proof (board_check and board_ladder)"
    if kernel["theorems"] != list(flavour["theorems"]) or kernel["statement"] != flavour["statement"] \
            or kernel["width"] != n or n != BOARD_WIDTH:
        return ("the kernel record does not name board_check and board_ladder at the board width" if policy_json.get("mode") == PAIR
                else "the kernel record does not name check, chain_exact and board_ladder at the board width")
    if not _kernel_pin_ok(kernel["forshorCommit"], forshor_commit):
        return f"the kernel ran at ForShor {str(kernel['forshorCommit'])[:9]}, not the pinned verifier {forshor_commit[:9]}"
    if kernel["ladderModuleSha256"] != hashlib.sha256(ladder_module(kernel["exactLadder"], policy_json.get("mode")).encode()).hexdigest():
        return "the ladder module the kernel built is not the one for the recorded ladder"
    cross = check_policy(policy_json, n, policy_sha256=rec.get("policy_sha256"))
    if rec.get("crossCheck") != cross:
        return "the record's cross-check is not the one re-derived for this policy"
    if cross["verdict"] != "accepted" or cross["exact_ladder"] != kernel["exactLadder"]:
        return "the Python cross-check disagrees with the kernel's verdict or ladder"
    if rec != kernel_record(policy_json, kernel, cross, rec.get("policy_sha256")):
        return "the record is not the general path's record for this kernel proof"
    return None


def priced_widths_agree(policy_json: Dict[str, Any], ladder: Sequence[Dict[str, Optional[int]]]) -> bool:
    """Whether the engine the boards price with (`tcost.tables.Table.exact_width`, the vendored STO exact width) takes
    the same exact ladder as this record: the ranked price is then the op census at the widths admitted here."""
    from . import engine
    P = engine.load().tables.Policy.from_json(policy_json)
    return [{"width": w, "k": k} for w, k in P.ladder(int(ladder[0]["width"]))] == list(ladder)


# ----------------------------------------------------------------------------- the tree route's kernel record

#: A tree has no width-keyed chain, so its palette's kernel record, dyadic or not, is the per-table obligation
#: (`TreePolicySubmission.board_tables`, `Shor.Board.tableObligation`) and the widths of the tree's calls
#: (`TreePolicyWidths.widths`, `Shor.Tree.widthCode`), both decided by ForShor's kernel in the submission's build.
TREE_HARNESS = "forshor_tree_check"
TREE_CLAIM = "tree-palette-and-widths-by-forshor-kernel"
SHAVE_TREE_CLAIM = "tree-palette-by-forshor-kernel-and-printed-af-ir"
BOARD_TABLES = "TreePolicySubmission.board_tables"
TREE_WIDTHS = "TreePolicyWidths.widths"
TREE_THEOREMS = (BOARD_TABLES, TREE_WIDTHS)
BOARD_TABLES_STATEMENT = ("Shor.Board.tableObligation (Shor.ShorTreeSubmission.policy TreePolicySubmission.policy) "
                          "= true")


def tree_kernel_block(board_tables: Any, forshor_commit: str, widths_module_sha256: str,
                      point_rule: Optional[str] = None, *, shave: bool = False) -> Dict[str, Any]:
    """ForShor's kernel record of a tree's palette (dyadic or not), from the `board_tables` field its document carries
    (`TreePolicyMain.boardTables`) and the sha256 of the widths module the kernel built. `point_rule` is the palette's
    own (`policy_rule`), which the document must name. Raises `PointRuleError` when the field is absent or is not
    exactly what ForShor prints."""
    if not isinstance(board_tables, dict):
        raise PointRuleError("ForShor's tree document carries no board_tables: the verifier that compiled it does not "
                             "kernel-check tables on non-dyadic points")
    if set(board_tables) != {"point_rule", "theorem", "statement", "checks"}:
        raise PointRuleError(f"board_tables has fields {sorted(board_tables)}, not the four ForShor prints")
    if board_tables["point_rule"] not in (DYADIC, GENERAL) or \
            (point_rule is not None and board_tables["point_rule"] != point_rule):
        raise PointRuleError(f"board_tables names the point rule {board_tables['point_rule']!r}, not this palette's "
                             f"{point_rule!r}")
    if (board_tables["theorem"], board_tables["statement"]) != (BOARD_TABLES, BOARD_TABLES_STATEMENT):
        raise PointRuleError("board_tables does not name TreePolicySubmission.board_tables and its statement")
    if not (isinstance(forshor_commit, str) and len(forshor_commit) == 40):
        raise PointRuleError("the ForShor commit the kernel ran at is not a full commit id")
    if not (isinstance(widths_module_sha256, str) and len(widths_module_sha256) == 64):
        raise PointRuleError("the widths module's sha256 is not a sha256")
    if shave:
        # Shaved trees check the palette and print the circuit. There is no generated widths module.
        return {"forshorCommit": forshor_commit, "theorems": [BOARD_TABLES], "statement": BOARD_TABLES_STATEMENT,
                "width": BOARD_WIDTH, "shaveIrSha256": widths_module_sha256}
    return {"forshorCommit": forshor_commit, "theorems": list(TREE_THEOREMS), "statement": BOARD_TABLES_STATEMENT,
            "width": BOARD_WIDTH, "widthsModuleSha256": widths_module_sha256}


def tree_cross_check(policy_json: Dict[str, Any], policy_sha256: str) -> Dict[str, Any]:
    """The Python cross-check of a tree's palette: STO's per-table contract without its point clause on every band
    (`admit_tables`), dyadic or not. Never the verdict; it must agree with the kernel's."""
    bands = policy_json.get("bands") or []
    admitted = admit_tables(bands, policy_json.get("mode") or PAIR)
    return {"tool": TOOL, "pointRule": admitted["pointRule"], "policy_sha256": policy_sha256, "mode": policy_json.get("mode"),
            "bands": [{"threshold": b.get("threshold"), "k": b.get("k")} for b in bands], "tables": admitted["bands"],
            "verdict": "accepted" if admitted["admissible"] else "rejected"}


def tree_kernel_record(policy_json: Dict[str, Any], kernel: Dict[str, Any], cross: Dict[str, Any],
                       policy_sha256: str) -> Dict[str, Any]:
    """The tree route's record: the kernel's verdict and the cross-check that agreed with it. `pointRule` is the
    palette's own; the evidence is the kernel's either way."""
    return {"tool": TREE_HARNESS, "pointRule": cross["pointRule"], "policy_sha256": policy_sha256,
            "target_width": BOARD_WIDTH,
            "widths_rule": "exact", "verdict": "accepted", "mode": policy_json.get("mode"),
            "bands": [{"threshold": b.get("threshold"), "k": b.get("k")} for b in policy_json.get("bands") or []],
            "kernel": kernel, "crossCheck": cross}


def check_tree_kernel_record(rec: Any, policy_json: Dict[str, Any], forshor_commit: str,
                             widths_module_sha256: Optional[str] = None) -> Optional[str]:
    """Why `rec` is not a tree route general record for `policy_json` from the kernel at `forshor_commit`, or None. With
    `widths_module_sha256` the kernel's widths module must also be that one."""
    if not isinstance(rec, dict) or rec.get("tool") != TREE_HARNESS:
        return "not a tree route record"
    if rec.get("pointRule") != policy_rule(policy_json):
        return "the record's point rule is not this palette's"
    kernel = rec.get("kernel")
    shave = isinstance(kernel, dict) and "shaveIrSha256" in kernel
    binding = "shaveIrSha256" if shave else "widthsModuleSha256"
    if not isinstance(kernel, dict) or set(kernel) != {"forshorCommit", "theorems", "statement", "width", binding}:
        return "the record carries no complete kernel proof (board_tables and the tree's binding)"
    if shave and (widths_module_sha256 is not None or not isinstance(kernel[binding], str) or len(kernel[binding]) != 64
                  or any(c not in '0123456789abcdef' for c in kernel[binding])):
        return "invalid AF tree binding: the printed circuit digest cannot replace a widths proof"
    if kernel["theorems"] != ([BOARD_TABLES] if shave else list(TREE_THEOREMS)) or kernel["statement"] != BOARD_TABLES_STATEMENT \
            or kernel["width"] != BOARD_WIDTH:
        return "the kernel record does not name board_tables and the tree's widths at the board width"
    if not _kernel_pin_ok(kernel["forshorCommit"], forshor_commit):
        return f"the kernel ran at ForShor {str(kernel['forshorCommit'])[:9]}, not the pinned verifier {forshor_commit[:9]}"
    if widths_module_sha256 is not None and kernel["widthsModuleSha256"] != widths_module_sha256:
        return "the widths module the kernel built is not this tree's"
    cross = tree_cross_check(policy_json, rec.get("policy_sha256"))
    if rec.get("crossCheck") != cross or cross["verdict"] != "accepted":
        return "the Python cross-check is not the one re-derived for this palette, or disagrees with the kernel"
    if rec != tree_kernel_record(policy_json, kernel, cross, rec.get("policy_sha256")):
        return "the record is not the tree route's record for this kernel proof"
    return None
