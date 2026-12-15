"""Approximate Ross-Selinger QFT families on an ancilla-free row (COMPAT A4): the AF Cooley-Tukey twiddles, truncated.

THE TWIDDLES. An AF row's transform on w qubits is ForShor's Cooley-Tukey template: at every split node of size m >= 2
into halves lo = floor(m / 2), hi = m - lo, one twiddle exp(2 pi i A B / 2^m) with A < 2^lo, B < 2^hi, lowered as one AF
phase product (the J5 circuit: signed on (lo + 1, hi + 1), the extension bits from the register's reserve,
`shave_qft` / `fa._qft_twiddles`; the AF hybrid: unsigned on (lo, hi), `shave_ct` / `shave_law.ct_twiddles`). Writing
A = sum a_i 2^i, B = sum b_j 2^j, the twiddle is the product of the pair phases 2 pi 2^(i + j - m) a_i b_j, and over the
recursion every pair of the transform's qubits meets in exactly one twiddle: the pairs are the Draper ladder's controlled
phases, which a Coppersmith band drops by angle.

THE APPROXIMATION (`RULE`). At cut c, a node whose halves are both at most c is unchanged; any other node's twiddle is
the same AF product on the top a = min(lo, c) bits of A and the top b = min(hi, c) bits of B, with the coefficient
2 pi 2^((lo - a) + (hi - b)) / 2^m. Exactly the pairs with i >= lo - a and j >= hi - b are kept, so the dropped pairs
are those with i < lo - a or j < hi - b, and the dropped turns of the node are (exactly)

    D(lo, hi, c) = 2^-a + 2^-b - 2^-(a + b) - 2^-lo - 2^-hi + 2^-m          (>= 0; 0 when a = lo and b = hi).

A twiddle is diagonal with non-negative pair phases, so the truncated one differs from it in operator norm by at most the
largest phase it drops, 2 pi D (the all-ones input); the transform's gates are applied in sequence, so one call errs by at
most 2 pi sum_nodes D, and the family by 2 PI_UP calls sum_nodes D (PI_UP a rational upper bound on pi, as at `.grow`).
The cut is the smallest c whose bound fits the family's allowance (its `max_error`, the TOTAL over all of its calls, as
`qft_overlay` reads it); every kept pair is a superset of the band's at the same depth, so the bound is never above
`qft_overlay.omitted_turns`' order.

COST. Per call, T and rotations are the AF law's counts of the truncated twiddles (`shave_law`, the row's currency);
the census patch is (truncated - exact) x calls on the ranked block (the measured readout, the coherent run or the AF
hybrid), and the pool is divided once: rest = 0.5 delta - sum(allowances), eps = rest / R', T = TBase' + R' rate(eps).

QUBITS: UNCHANGED. A truncated twiddle is the same AF call form on a subset of its node's wires with the same extension
bits; an AF product touches only its operands (P-AF3), so no window's extra grows, and the untruncated nodes keep the
transform's window. Q, the strict Q and the mixed-fallback windows are the exact family's.

Not proved in Lean: Lean admits the choice (`ShaveRuleCore.shaveDesign`) and prints the exact circuit; the band is this
consumer's pricing choice on the same twiddles, as `.grow`'s banded ladder is (the design record carries no circuit proof
there either). Standard library plus the AF law; no engine edit.
"""
from __future__ import annotations

from collections import Counter
from fractions import Fraction
from functools import lru_cache
from typing import Any, Dict, Optional, Tuple

from . import shave_law

RULE = "shave-qft-band/v1"
BAND_RULE = ("c the smallest cut with 2 PI_UP calls sum_nodes D(lo, hi, c) <= the family's allowance; a node with a half "
             "wider than c is the AF twiddle on the top min(lo, c) x min(hi, c) bits")
FAMILIES = ("data", "work", "scratch", "exponent", "comparator")


def node_error(lo: int, hi: int, c: int) -> Fraction:
    """The turns one truncated twiddle drops (the module docstring's D)."""
    a, b, m = min(lo, c), min(hi, c), lo + hi
    if a == lo and b == hi:
        return Fraction(0)
    return (Fraction(1, 1 << a) + Fraction(1, 1 << b) - Fraction(1, 1 << (a + b)) - Fraction(1, 1 << lo)
            - Fraction(1, 1 << hi) + Fraction(1, 1 << m))


@lru_cache(maxsize=1 << 10)
def nodes(w: int) -> Tuple[Tuple[Tuple[int, int], int], ...]:
    """`((lo, hi), multiplicity)` of the split nodes of a transform on w qubits."""
    return tuple(sorted(shave_law.ct_twiddles(int(w)).items()))


@lru_cache(maxsize=1 << 12)
def call_error(w: int, c: int) -> Fraction:
    return sum((m * node_error(lo, hi, c) for (lo, hi), m in nodes(w)), Fraction(0))


def family_error(w: int, calls: int, c: int) -> Fraction:
    from .qft_overlay import PI_UP
    return 2 * PI_UP * int(calls) * call_error(int(w), int(c))


def cut(w: int, calls: int, allowance: Fraction) -> int:
    """The smallest cut whose bound fits `allowance`; the widest half (no truncation, error 0) at most."""
    return family_cut({w: calls}, allowance)


def family_cut(calls, allowance: Fraction) -> int:
    """One cutoff for a family, including members of different widths."""
    lo, hi = 1, max(h for w in calls for (_l, h), _m in nodes(w))
    while lo < hi:
        mid = (lo + hi) // 2
        if sum(family_error(w, n, mid) for w, n in calls.items()) <= allowance:
            hi = mid
        else:
            lo = mid + 1
    return lo


def census(pp, w: int, c: Optional[int], form: str) -> Counter:
    """The AF counts of one transform's twiddles on w qubits (c None: exact), in the row's circuit form: `j5` the signed
    product on the extended halves (`shave_qft`), `hybrid` the unsigned one (`shave_ct`)."""
    out = Counter()
    for (lo, hi), m in nodes(w):
        a, b = (lo, hi) if c is None else (min(lo, c), min(hi, c))
        part = pp.census(a + 1, b + 1, False) if form == "j5" else pp.using_census(a, b, False)
        for k, v in part.items():
            out[k] += m * v
    return out


def plan_of(design) -> Dict[str, str]:
    """`{family: max_error}` of the approximate Ross-Selinger families of a full-run design (`qft_overlay.parse_design`);
    exact Ross-Selinger families are the reference twiddles and drop out. Raises ValueError (a catalytic family)."""
    from . import qft_overlay
    out = {}
    if not hasattr(design or {}, "items"):
        raise ValueError(f"a QFT design is a mapping of families {list(FAMILIES)}, not {design!r}")
    for family, value in (design or {}).items():
        if family not in FAMILIES:
            raise ValueError(f"{family!r} is not a QFT family (known: {list(FAMILIES)})")
        if value is None:
            continue
        if not hasattr(value, "keys") or set(value) - {"backend", "target", "max_error"} or "backend" not in value \
                or value.get("target") not in qft_overlay.TARGETS:
            raise ValueError(f"{family!r}: {value!r} is not a QFT choice (backend, target, max_error)")
        if value["backend"] != "ross_selinger":
            raise ValueError(f"{family!r}: a {value['backend']} family is not offered beside the ancilla-free lowering yet")
        if value["target"] == "approximate":
            qft_overlay.allowance_of(family, value.get("max_error"))
            out[family] = value["max_error"]
        elif "max_error" in value:
            raise ValueError(f"{family!r}: an exact family takes no max_error")
    return out


def _sites(pp, view_full, full, plan, *, readout: str, hybrid: bool):
    """`{family: [(w, calls, form, row)]}`: the transforms each family's band applies to, with the exact counts they hold."""
    widths = full["widths"]
    out = {}
    if hybrid:
        h = view_full["hybrid"]
        rounds = int(h["rounds"])
        for family in plan:
            if family == "scratch":
                raise ValueError("'scratch' beside the HRS-PP-hybrid: the hybrid has no scratch transform")
            if family == "exponent":
                if readout != "coherent":
                    raise ValueError("'exponent': the semiclassical readout measures the exponent register; it has no "
                                     "inverse transform to band")
                out[family] = [(int(widths["xW"]), 1, "j5", {"TBase": h["iqftTBase"], "rotations": h["iqftRotations"]})]
                continue
            rows = [r for r in h["census"] if r["family"] == family and r["template"] == "qft"]
            if not rows:
                raise ValueError(f"{family!r}: the AF hybrid holds no transform of this family")
            out[family] = [(int(r["xw"]), rounds * int(r["perRound"]), "hybrid", r) for r in rows]
        return out
    width_of = {"data": widths["yW"] + 1, "work": widths["workW"], "scratch": widths["scratchW"], "exponent": widths["xW"]}
    for family in plan:
        if family == "comparator":
            raise ValueError("'comparator' names the HRS-PP-hybrid's transforms")
        if family == "exponent" and readout != "coherent":
            raise ValueError("'exponent': the semiclassical readout measures the exponent register; it has no inverse "
                             "transform to band")
        w = int(width_of[family])
        rows = [p for p in full["parts"] if p["site"] == "qft" and p["xw"] == w and p["zw"] == 0]
        if len(rows) != 1 or sum(1 for f, v in width_of.items() if v == w) != 1:
            raise ValueError(f"{family!r}: its transform at width {w} is not one part of the J5 run")
        out[family] = [(w, int(rows[0]["count"]), "j5", rows[0])]
    return out


def bands_of(pp, view_full, full, design, *, readout: str, hybrid: bool) -> Dict[str, Any]:
    """Each approximate family's band, computed once: `{family: {"maxError", "allowance", "cut", "error", "calls",
    "entries": [{"width", "calls", "form", "exact", "trunc", "exactCost", "truncCost", "row"}]}}`. `price` and the mixed run
    (J5 + the driver + kick forms, `shave_kick_scoped.price_scoped`'s `band=`) both read it, so a band is charged once.
    Raises ValueError (as `price`)."""
    plan = plan_of(design)
    out = {}
    for family, sites in _sites(pp, view_full, full, plan, readout=readout, hybrid=hybrid).items():
        allowance = allowance_of_family(family, plan[family])
        entries = []
        for w, k, form, row in sites:
            exact = census(pp, w, None, form)
            e = shave_law.base_and_rotations(exact, pp.currency)
            if int(row["rotations"]) != (e[1] * k if form == "j5" and "count" in row else e[1]):
                raise AssertionError(f"{family!r}: the run's transform at width {w} is not the AF law's exact twiddles")
            entries.append({"width": w, "calls": k, "form": form, "exact": exact, "exactCost": e, "row": row})
        # one cut per family: the bound over every call of the family (its transforms may differ in width)
        hi = max(max(h for (_l, h), _m in nodes(x["width"])) for x in entries)
        lo_c = 1
        while lo_c < hi:
            mid = (lo_c + hi) // 2
            if sum((family_error(x["width"], x["calls"], mid) for x in entries), Fraction(0)) <= allowance:
                hi = mid
            else:
                lo_c = mid + 1
        c = lo_c
        error = sum((family_error(x["width"], x["calls"], c) for x in entries), Fraction(0))
        if error > allowance:
            raise AssertionError(f"{family!r}: the band's bound exceeds its allowance")
        for x in entries:
            x["trunc"] = census(pp, x["width"], c, x["form"])
            x["truncCost"] = shave_law.base_and_rotations(x["trunc"], pp.currency)
        out[family] = {"maxError": plan[family], "allowance": allowance, "cut": c, "error": error,
                       "calls": sum(x["calls"] for x in entries), "entries": entries}
    return out


def allowance_of_family(family: str, max_error: str) -> Fraction:
    from .qft_overlay import allowance_of
    return allowance_of(family, max_error)


def check_record(printed: Optional[Dict[str, Any]], bands: Dict[str, Any]) -> Optional[str]:
    """M1 #18: the printed `qft_band` record (Lean `QftBand.bandRecordJson`) against the bands priced: each family, its cut,
    max_error and transforms (w, calls). None when they agree (or nothing is printed); the refusal otherwise."""
    if printed is None:
        return None
    got = sorted((f.get("family"), f.get("cut"), f.get("max_error"),
                  tuple(sorted((x.get("w"), x.get("calls")) for x in f.get("sites") or [])))
                 for f in (printed.get("families") or []) if isinstance(f, dict))
    want = sorted((fam, b["cut"], b["maxError"], tuple(sorted((x["width"], x["calls"]) for x in b["entries"])))
                  for fam, b in bands.items())
    if got != want:
        return f"R:shave-design: the document's qft_band record {got} is not the bands priced {want}"
    return None


def price(pp, view_full, full, design, *, readout: str, hybrid: bool, delta_key: str) -> Optional[Dict[str, Any]]:
    """The banded families' census patch on the ranked block and the one division of the pool: the block a panel ranks
    (`readoutQft` beside the measured readout, `qft` on the coherent run, or the hybrid's own numbers), or None for a design
    with no approximate family. Raises ValueError (refused by the caller as `R:shave-design`)."""
    from .qft_overlay import _lower_float, _upper_float, allowance_of
    plan = plan_of(design)
    if not plan:
        return None
    sc = pp.f.sc
    other = shave_law_other(pp)
    if hybrid:
        start = view_full["hybrid"]
        base, rot, tof = int(start["TBase"]), int(start["rotations"]), int(start["inPlaceToffoli"])
    elif readout == "semiclassical":
        start = view_full["readout"]
        base, rot = int(start["TBase"]), int(start["rotations"])
        tof = None
    else:
        start = full
        base, rot, tof = int(full["T_base"]), int(full["rotations"]), int(full["inPlaceToffoli"])
    families, claimed, bound, d_tof, d_other = {}, Fraction(0), Fraction(0), 0, [0, 0]
    for family, b in bands_of(pp, view_full, full, design, readout=readout, hybrid=hybrid).items():
        allowance, c, error, calls = b["allowance"], b["cut"], b["error"], b["calls"]
        per = []
        for x in b["entries"]:
            w, k, form, exact, trunc = x["width"], x["calls"], x["form"], x["exact"], x["trunc"]
            e_base, e_rot, e_tof = x["exactCost"]
            t_base, t_rot, t_tof = x["truncCost"]
            base += k * (t_base - e_base)
            rot += k * (t_rot - e_rot)
            d_tof += k * (t_tof - e_tof)
            o_e, o_t = (shave_law.base_and_rotations(x, other) for x in (exact, trunc))
            d_other[0] += k * (o_t[0] - o_e[0])
            d_other[1] += k * (o_t[1] - o_e[1])
            per.append({"width": w, "calls": k, "form": form, "exactTBase": e_base, "exactRotations": e_rot,
                        "bandedTBase": t_base, "bandedRotations": t_rot,
                        "truncatedNodes": sum(m for (l_, h_), m in nodes(w) if max(l_, h_) > c), "nodes": w - 1})
        claimed += allowance
        bound += error
        families[family] = {"backend": "ross_selinger", "target": "approximate", "maxError": plan[family],
                            "allowance": str(allowance), "cut": c, "calls": calls, "errorBound": _upper_float(error),
                            "transforms": per, "construction": "truncatedTwiddles",
                            "realization": "the AF Cooley-Tukey template with each twiddle on the top min(lo, c) x "
                                           "min(hi, c) bits of its halves (the same AF product form)"}
    pool = Fraction(sc.ROTATION_FRACTION) * Fraction(delta_key)
    rest = pool - claimed
    if rest <= 0:
        raise ValueError(f"the families' allowances {float(claimed)!r} leave no synthesis budget of the pool {float(pool)!r}")
    if base < 0 or rot < 1:
        raise AssertionError("the banded census is not a run")
    eps = _lower_float(rest / rot)
    rate = sc.ts_per_rotation_eps(eps)
    ledger = bound + rot * Fraction(eps)
    if not ledger <= pool:
        raise AssertionError(f"the error ledger {float(ledger)!r} exceeds the pool {float(pool)!r}")
    out = {"mode": "shave-qft-band", "pricingRule": RULE, "bandRule": BAND_RULE, "T": base + rot * rate, "TBase": int(base),
           "rotations": int(rot), "tPerRotation": rate, "eps": eps, "families": families,
           "substituted": sorted(families), "identity": False,
           "budget": {"delta": delta_key, "pool": str(pool), "allowances": str(claimed), "synthesisBudget": str(rest),
                      "ledger": {"qftApproximation": _upper_float(bound), "synthesis": float(rest)}},
           "inPlaceToffoliDelta": int(d_tof), "otherCurrencyDelta": {"TBase": int(d_other[0]), "rotations": int(d_other[1])},
           "qubitsNote": "unchanged: a truncated twiddle is the same AF product form on a subset of its node's wires"}
    if tof is not None:
        out["inPlaceToffoli"] = int(tof + d_tof)
    return out


def shave_law_other(pp) -> str:
    from .shave_provider import OTHER_CURRENCY
    return OTHER_CURRENCY[pp.currency]
