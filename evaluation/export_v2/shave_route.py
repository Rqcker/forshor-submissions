"""The comparator's a = -M transform beside the ancilla-free HRS-PP-hybrid under a catalytic `comparator` family
(`submittedScaledCatalyticRoute`, COMPAT #24 / B8), at the `.grow` bar.

THE `.grow` BAR. Lean holds the route as a label only (`ScaledCatalyticRoute.attest`; `OptIn.scaledRouteOn`,
`comparatorFamilyExactOn`): no circuit, no proof. The price is `comparator_overlay.scaled_route_cost` (exact on the shared
b = n gradient, 0 rotations, T = 4 per And) with the route's workspace on the `cmpLowM` term of the timeline.

WHAT `.shave` CHANGES, PER ROUTE. `.shave` lowers PhaseProducts; it changes no gate that is not inside one.

  A      MulOddConst(n, -M mod 2^n), then the board's exact catalytic QFT: no PhaseProduct inside. Under `.shave` the gates
         are grow's; the AF part is only the hybrid around it (base d + w + 4). Price = grow's.
  B-ext  the right half zero-extended and multiplied in place, then unscaled merged rows into the gradient: no PhaseProduct
         inside. Price = grow's; its zero-extension bits are clean transients of the cmpLowM window (A†).
  B-pp   one AND of a partial product's two bits into a clean transient t, one constant kick into the gradient, the AND
         undone: this IS the AF-B2 site kick in the `and` form (one site per partial product), already ancilla-free apart
         from t and the kick's carries. Price = grow's in the contract currency (the AND with measured uncompute); in the
         Lean-literal currency of `AF.KickForm.realise` (the AND a Toffoli on both sides) + 4 T per partial product.
  B-Y    the CT recursion with "the board's leaf" at every node. Grow's board leaf is `LeafY` (signed halves zero-extended,
         workspace 3n + 1: not ancilla-free). The `.shave` board's leaf is the CPhase grid, so the AF route is the CT
         recursion with the kick-form CPhase-grid leaf (`AF.KickForm.leafK`, B2u site form) on the unextended halves
         (lo, hi) = (floor(m/2), ceil(m/2)) of every node (`shave_law.ct_twiddles`). The policy's evaluation-interpolation
         body is NOT used: its taps carry the table's interpolation denominators (1/3, 1/90, ...), which no finite gradient
         realises exactly, and the a = -M member is exact only (Lean `comparatorFamilyExact`). The grid's kick turns are
         dyadic with at most m + 1 bits (the parity identity halves each tap), so the site kicks are exact on a gradient of
         W = n + 1 qubits, one more than grow's b = n (`check_exact` below; W = n fails, the negative control).

QUBITS (BUILD_SCOPE §1b window rule): the AF hybrid's base + the resident gradient + the max over windows. The route's window
is grow's workspace for A, B-ext and B-pp (the same gates), and for AF-B-Y its kicks' carries W - 3 = n - 2 (no t: the
transform is uncontrolled). The full-board Q also needs the catalytic `comparator` family's a = 1 members under `.shave`
(COMPAT #16, package K): this module prices the a = -M member only.

Standard library only, except `grow_route_cost` (the engine, through `comparator_overlay`).
"""
from __future__ import annotations

from collections import Counter
from fractions import Fraction
from itertools import product
from typing import Any, Dict

from . import shave_law

RULE = "shave-scaled-route/v1"
ROUTES = ("A", "B-Y", "B-ext", "B-pp")
AND_T = 4


def site_T(W: int) -> int:
    return AND_T * (W - 3) + 1


def node_sizes(n: int) -> Counter:
    """The split nodes (size >= 2) of the CT recursion on n qubits, with multiplicity (`comparator_overlay.node_sizes`)."""
    out, todo = Counter(), Counter({int(n): 1})
    while todo:
        m = max(todo)
        k = todo.pop(m)
        if m < 2:
            continue
        out[m] += k
        for h in (m // 2, m - m // 2):
            todo[h] += k
    return out


def grid_leaf_census(lo: int, hi: int) -> Counter:
    """The kick-form CPhase-grid leaf on (lo, hi), unsigned, uncontrolled, site form (`shave_kick._leaf`, m* above every
    width): lo blocks of (1 site + hi parity sites + 2 hi CNOT), then hi deferred partner sites."""
    c = Counter()
    if lo and hi:
        c["SITE"] += lo * (1 + hi) + hi
        c["CNOT"] += 2 * lo * hi
    return c


def b_y_census(n: int) -> Counter:
    c = Counter()
    for (lo, hi), k in shave_law.ct_twiddles(int(n)).items():
        for key, v in grid_leaf_census(lo, hi).items():
            c[key] += k * v
    return c


def b_pp_pairs(n: int) -> int:
    """The partial products of the a = -M transform: sum over the split nodes of l r."""
    return sum(k * (m // 2) * (m - m // 2) for m, k in node_sizes(n).items())


def grow_route_cost(n: int, route: str) -> Dict[str, Any]:
    """Grow's price of the a = -M transform on n qubits (`comparator_overlay.scaled_route_cost`, the engine)."""
    from . import comparator_overlay
    return dict(comparator_overlay.scaled_route_cost(int(n), route))


def af_route_cost(n: int, route: str, *, grow: Dict[str, Any] = None) -> Dict[str, Any]:
    """The a = -M transform on n qubits under `.shave` (see the module docstring): T in the contract currency (grow's,
    T = 4 per And; a site kick 4 (W - 3) + 1) and in Lean's literal one, the gradient it needs, its window, its AF sites."""
    n = int(n)
    if route not in ROUTES:
        raise ValueError(f"R:shave-hybrid: route {route!r} is not one of {list(ROUTES)}")
    if route == "B-Y":
        c = b_y_census(n)
        W = n + 1
        T = c["SITE"] * site_T(W)
        return {"route": route, "rule": RULE, "construction": "AF-B-Y: the CT recursion with the kick-form CPhase-grid leaf "
                "on the unextended halves of every node (B2u site form), exact on W = n + 1",
                "gradient": W, "sites": c["SITE"], "cnot": c["CNOT"], "TContract": T, "TLeanLiteral": T,
                "windowQubits": W - 3, "window": "the site kicks' carries W - 3; no t (uncontrolled)", "rotations": 0,
                "errorBound": 0, "growRoute": "LeafY at every node (workspace 3n + 1), replaced: not ancilla-free"}
    g = grow if grow is not None else grow_route_cost(n, route)
    ands = int(g["ands"])
    pairs = b_pp_pairs(n) if route == "B-pp" else 0
    return {"route": route, "rule": RULE, "construction": ("grow's gates (no PhaseProduct inside; `.shave` lowers products "
            "only)" if route != "B-pp" else "grow's gates, read as AF-B2 site kicks in the `and` form: one site per partial "
            "product"), "gradient": int(g["b"]), "sites": pairs, "ands": ands, "TContract": AND_T * ands,
            "TLeanLiteral": AND_T * (ands + pairs), "windowQubits": int(g["workspace"]),
            "window": "grow's workspace, clean transients of the cmpLowM window (A†)", "rotations": 0, "errorBound": 0,
            "growRealization": g.get("realization")}


# ---------------------------------------------------------------------------------------------- the exact-phase oracle

def _round_half_up(x: Fraction, W: int) -> Fraction:
    """A kick's turn on a W-qubit gradient: x rounded half up to a multiple of 2^-W."""
    s = x * (1 << W)
    return Fraction((s.numerator * 2 + s.denominator) // (2 * s.denominator), 1 << W)


def grid_leaf_turn(A: int, B: int, lo: int, hi: int, a: int, m: int, W: int) -> Fraction:
    """The total turn the kick-form grid leaf applies on input (A, B): for each bit i of A the tap block
    theta_i A_i val(B), theta_i = a 2^i / 2^m turns, written by the parity identity
    theta b val(R) = theta/2 [b sum w + val(R) - val(R xor b^m)]: per partner bit p a kick of -theta_i w_p / 2 on (B_p xor A_i),
    one kick of theta_i sum w / 2 on A_i, and the deferred theta_i w_p / 2 on B_p merged over the instance. Every kick is
    rounded to W bits separately (one gradient add each)."""
    t = Fraction(0)
    Bb = [(B >> p) & 1 for p in range(hi)]
    deferred = [Fraction(0)] * hi
    for i in range(lo):
        th = Fraction(a * (1 << i), 1 << m)
        Ai = (A >> i) & 1
        for p in range(hi):
            if Bb[p] ^ Ai:
                t += _round_half_up(-th * (1 << p) / 2, W)
            deferred[p] += th * (1 << p) / 2
        if Ai:
            t += _round_half_up(th * ((1 << hi) - 1) / 2, W)
    for p in range(hi):
        if Bb[p]:
            t += _round_half_up(deferred[p], W)
    return t


def pp_kick_turn(A: int, B: int, lo: int, hi: int, a: int, m: int, W: int) -> Fraction:
    """B-pp: one kick of a 2^(i+k) / 2^m turns per partial product A_i B_k = 1, each rounded to W bits."""
    t = Fraction(0)
    for i, k in product(range(lo), range(hi)):
        if (A >> i) & 1 and (B >> k) & 1:
            t += _round_half_up(Fraction(a * (1 << (i + k)), 1 << m), W)
    return t


def check_exact(n: int, a: int, W: int, route: str = "B-Y") -> Dict[str, Any]:
    """Every split node of the CT recursion on n qubits, every input (A, B): the route's kicks give the twiddle's turn
    a val(A) val(B) / 2^m exactly (mod 1). Returns the counts."""
    f = grid_leaf_turn if route == "B-Y" else pp_kick_turn
    total = bad = 0
    for (lo, hi), _k in shave_law.ct_twiddles(n).items():
        m = lo + hi
        for A in range(1 << lo):
            for B in range(1 << hi):
                total += 1
                if (f(A, B, lo, hi, a, m, W) - Fraction(a * A * B, 1 << m)) % 1 != 0:
                    bad += 1
    return {"n": n, "a": a, "W": W, "route": route, "inputs": total, "exact": total - bad}


# ---------------------------------------------------------------------------------------------- the AF hybrid's full board
#
# Coordinator ruling (2026-12-11): under `.shave` a catalytic `comparator` QFT family takes the kick-form AF twiddles, as every
# catalytic family does in package K (COMPAT #16; lane K CONSTRUCTION §1.2: `⟨catalytic, _⟩` -> b2r with AUTO m*, one gradient
# per run, every kicked scope on the same W and g). So beside the AF hybrid:
#
#   a = 1 members (cmpWide, cmpCarry, cmpAccum, cmpLow)   their AF Cooley-Tukey twiddles (`shave_law.ct_twiddles`, unsigned AF
#                                                         products lowered by the policy) in kick form, b2r AUTO
#   a = -M member (cmpLowM), by route:
#     A      the AF hybrid's own `Hybrid.scaledCT (afMiddle L) a` in kick form: the a = 1 census with the twiddle constants
#            scaled by a (no multiplier: a kick's constant absorbs a; the census is the a = 1 member's, `census_scaledQFT`)
#     B-Y    the CT recursion with the kick-form CPhase-grid leaf (`leafK`) at every node, unextended halves
#     B-ext  grow's in-place multiply of the zero-extended right half (exact, done and undone: 2 sum_{i<r}
#            ctrl_add_const_ands(m - 1 - i) per node, contract currency), then the kick-form grid of (l, m) per node
#     B-pp   one AND of the partial product into t and one site kick on t per partial product (`and` form)
#   every other site                                      plain AF, Ross-Selinger at the rest share
#
# Error: `full_board_primitive.divide` with the kicked sites (claims 0: exact CT), b2r searched over (W, g) as
# `shave_kick.price_full`. Every comparator kick, the a = -M member's included, is rounded on the shared W-bit gradient and
# charged to the B2 share (lane K's reading of an exact catalytic target: a ledger entry, CONSTRUCTION §1.2).
# Q: the hybrid's base + W + the max over windows: kick carries; t + carries where B-pp kicks; B-ext's extension bits + carries
# and its multiplier's workspace (grow's); the coherent readout's exponent IQFT (plain AF): its 2 extension bits.

CMP_A1 = ("cmpWide", "cmpCarry", "cmpAccum", "cmpLow")
CMP_SCALED = "cmpLowM"


def scaled_member_census(n: int, route: str, bands, mstar: int):
    """(kick census, exact contract ANDs, extra windows) of ONE a = -M transform on n qubits by `route` under `.shave`."""
    from . import shave_kick as K
    n = int(n)
    c, ands, win = Counter(), 0, {}
    if route == "A":
        for (lo, hi), k in shave_law.ct_twiddles(n).items():
            for key, v in K.census(lo, hi, False, False, bands, mstar, False).items():
                c[key] += k * v
    elif route == "B-Y":
        for (lo, hi), k in shave_law.ct_twiddles(n).items():
            for key, v in K._leaf(lo, hi, False, False, mstar).items():
                c[key] += k * v
    elif route == "B-pp":
        pairs = b_pp_pairs(n)
        c["SITE"] += pairs
        c["AND"] += pairs
        win["ctrl"] = True
    elif route == "B-ext":
        from .comparator_overlay import _cat
        cat, _leaf_mod = _cat()
        for m, k in node_sizes(n).items():
            lo, r = m // 2, m - m // 2
            ands += k * 2 * sum(cat.ctrl_add_const_ands(m - 1 - i, 1) for i in range(r))
            for key, v in K._leaf(lo, m, False, False, mstar).items():
                c[key] += k * v
        win["extension"] = n // 2
        win["multiplier"] = int(grow_route_cost(n, "B-ext")["workspace"])
    else:
        raise ValueError(f"R:shave-hybrid: route {route!r} is not one of {list(ROUTES)}")
    return c, ands, win


def price_hybrid(pp, readout: str, route: str = "A", *, delta_key: str = "1e-2") -> Dict[str, Any]:
    """The AF hybrid with a catalytic `comparator` family (kick form) and the a = -M route `route`: T (Lean-literal for the
    kicks and the AF sites, contract for B-ext's exact multiplier), Q by the window rule. Derived; not offered until the
    Lean rules admit the family and the route under `.shave`."""
    from . import full_board_primitive as fbp, hybrid_census as hc, shave_kick as K, shave_provider as sp
    from .mapping import DELTA_VALUES
    K.check_delta(delta_key)
    if readout not in ("semiclassical", "coherent"):
        raise ValueError(f"unknown readout {readout!r}")
    fa = pp.fa
    w = dict(fa.core(fa.HERO_N).widths)
    d, wW, R = w["yW"], w["workW"], w["xW"]
    core = sp.hybrid_core(pp, d, wW)
    kicked = set(CMP_A1) | {CMP_SCALED}
    plain = [r for r in core["rows"] if r["slot"] not in kicked]
    base = R * (sum(r["perRound"] * r["TBase"] for r in plain) + core["toffoliT"] + core["gradientT"])
    R_rs = R * (sum(r["perRound"] * r["rotations"] for r in plain) + core["gradientRotations"])
    if readout == "semiclassical":
        R_rs += R - 1
    else:
        iq = pp.tcost(pp.qft_census(R)[0])
        base, R_rs = base + int(iq.base), R_rs + int(iq.rot)
    a1 = [r for r in core["rows"] if r["slot"] in CMP_A1]
    (scaled,) = [r for r in core["rows"] if r["slot"] == CMP_SCALED]
    n_scaled, k_scaled = int(scaled["xw"]), R * int(scaled["perRound"])
    cache = {}

    def at(ms):
        if ms not in cache:
            acc = Counter()
            for r in a1:
                for (lo, hi), m in shave_law.ct_twiddles(int(r["xw"])).items():
                    for key, v in K.census(lo, hi, False, False, pp.bands, ms, False).items():
                        acc[key] += R * int(r["perRound"]) * m * v
            c, ands, win = scaled_member_census(n_scaled, route, pp.bands, ms)
            for key, v in c.items():
                acc[key] += k_scaled * v
            cache[ms] = (acc, k_scaled * ands, win)
        return cache[ms]

    c_u, _, _ = at(K.INF)
    delta = DELTA_VALUES[delta_key]
    dv = fbp.divide(delta, sites=c_u["SITE"], rs_rotations=R_rs, claimed=Fraction(0), b_f=0)
    share, prep, rate, b2 = dv["b2Share"], dv["prep"], dv["rate"], dv["b2"]
    hbase = hc.coherent_base(R, d, wW) if readout == "coherent" else hc.measured_base(d, wW)
    best = None
    for g in range(0, 4):
        for W in range(max(b2 - 8, 8), b2 + 14):
            ms = K.mstar_for(W, g)
            c, ands, win = at(ms)
            if K.rounding_b2r(c, W, g) > share:
                continue
            T = base + 4 * (c["TOF"] + 2 * c["AND"]) + AND_T * ands + K.phase_T_b2r(c, W, g) + R_rs * rate \
                + K._prep_upper(W, prep)
            if best is None or T < best["T"]:
                regs = K.regs_of(c)
                car = W - 2 if regs else W - 3
                windows = {"kick (carries)": car}
                if win.get("ctrl"):
                    windows["B-pp partial product (t + carries)"] = 1 + car
                if "extension" in win:
                    windows["B-ext rows (extension + carries)"] = win["extension"] + car
                    windows["B-ext multiplier (grow's workspace)"] = win["multiplier"]
                if readout == "coherent":
                    windows["exponent IQFT (2 extension bits, plain AF)"] = 2
                top = max(windows, key=windows.get)
                q = hbase + W + windows[top]
                best = {"board": "full", "circuit": "hybrid", "readout": readout, "route": route, "rule": RULE,
                        "delta": delta_key, "family": "comparator: catalytic, kick form (b2r, AUTO m*)", "W": W, "g": g,
                        "mstar": ms, "sites": c["SITE"], "regKicks": sum(regs.values()), "AND": c["AND"],
                        "TOF": c["TOF"], "exactAnds": ands, "rsRotations": R_rs, "rsRate": rate, "T": T,
                        "tStrict": T + c["SITE"], "tKind": "deterministic", "qubits": q, "qubitsStrict": q + 1,
                        "qubitsStatus": "derived", "baseRegisters": hbase, "catalystQubits": W, "carries": car,
                        "windows": windows, "peakWindow": top,
                        "label": "ancilla-free PhaseProduct arithmetic (A†, catalyst register)"
                                 + (", plus one clean qubit (owner ruling)" if top.startswith("B-pp") else ""),
                        "exponent": {"exponentBits": R, "registerWidth": R if readout == "coherent" else 1}}
            break
    if best is None:
        raise ValueError("R:shave-hybrid: no gradient width W and guard slack g fit the B2 share")
    return best
