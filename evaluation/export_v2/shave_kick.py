"""The ancilla-free PhaseProduct's kick forms (COMPAT A6, package K4): AF-B2u, AF-B2r and AF-B3 priced on the AF circuit.

ForShor maps a declaration to a kick form by `AF.KickForm.formOf` (`form_of` below): `catalyticB2` -> b2u, `adaptiveB3` -> b3,
the `uniform` leaf -> b2u, the `cma _ (some k) _` leaf -> b2r k (batching threshold m* = k), `cma _ none _` -> b2r 0
(AUTO m*). The kick form keeps the AF node unchanged (departures, borrowed carry, returns, signed children with
compensation taps) and replaces only the tap emission (`AF.KickForm.nodeOpsK` / `realise`, no U-4, controlled taps in the `and` form on one clean transient t):

  tap block theta b val(R), |R| = m   m x [CNOT(b->p) KICK(p) CNOT(b->p)] + KICK(b) + the deferred theta/2 val(R), when m < m*;
                                      fan-out, KREG(R xor b), un-fan, KICK(b), deferred KREG(R) when m >= m*
  controlled ('and')                  AND(c, b -> t), the block on t, AND undone (Lean `realise`: a Toffoli on both sides)
  CPhase-grid leaf                    w_x blocks against Z

CENSUS (`census`): TOF and CNOT (the AF adders, `shave_law`'s, unchanged, plus fan-out and parity CNOT pairs), SITE (site
kicks), AND (controlled blocks), ("REG", m, signed) (register kicks of an m-bit register). It is a line-for-line port of the
campaign's `b2b3/b2law.py` (equal to the emitted kick-form gates of `af_kick.py` on all 93 oracle shapes) onto `shave_law`'s
plan / side / split / node_plan, with `shave_law`'s child bound (`AF.Rec.callChildCost`) and tree contexts. With m* above every
width and no control, SITE == CP + LIN of `shave_law` (the merged-currency rotation count); the tests hold that.

GADGETS (`b2b3/kick.py`, checked there gate by gate at small W): a site kick costs 4 (W - 3) + 1 T (the B2 contract;
the strict column adds 1 T per site); a register kick 4 ands*(W, G) T (`pp_cma`'s worst case over every constant) with
W - 2 carries; an AF-B3 probe the atlas's 1,140.01 expected T (`primitive_overlay.B3_ATLAS`).

CURRENCY. Lean-literal: T_base = 4 (TOF + 2 AND) (+ the template's own arithmetic on the full board), since `realise` writes the
AND of the `and` form as a Toffoli on both sides; the contract form (AND with measured uncompute, 4 (TOF + AND)) is given beside.

ERROR AND BUDGET (delta = 1e-2 only, `R:shave-delta`; pool = ROTATION_FRACTION delta):
  PP board, b2u / b2r auto   rounding <= pool / 2 and the catalyst preparation <= pool / 2 (`primitive_overlay.uniform_b`)
  PP board, cma ceiling c    0 < c < pool (else `R:shave-leaf`; `pp_cma`'s budget rule); rounding <= c;
                             prep = min(pool / 10, (pool - c) / 2)
                             (`pp_cma.divide`'s rule)
  full board                 `full_board_primitive.divide` with the AF sites (claims 0: J5 and the exact-CT hybrid cut nothing)
  rounding                   2 PI_UP (SITE / 2 + sum units*) / 2^W (`RoundingStmt`); b2u: PI_UP SITE / 2^b
  AF-B3                      SITE eps_atlas <= delta / 2, else refused; Lean `exclusive` refuses it on the full board

QUBITS (BUILD_SCOPE §1b window rule; the catalyst is a third register class, A†): base registers + the resident catalyst
(b - 3 | W | 0) + the maximum over windows of the window's transients: carries (b - 3 | W - 2 on the full board, any B2r
scope (audit/b2r-carries); on the PP board W - 3 with no register kick |
the probe 1) in every kicking window, t in a controlled window, the QFT twiddles' 2 extension bits, J5's Step-3 window 3.

Standard library only at import; the full board imports the engine lazily through the provider.
"""
from __future__ import annotations

from collections import Counter
from fractions import Fraction
from functools import lru_cache
from typing import Any, Dict, Optional, Tuple

from . import shave_law

RULE = "shave-kick/v1"
PI_UP = Fraction("3.14159265358979323846264338328")
#: `primitive_overlay.B3_ATLAS` (`phaseExpectedTUpper`, `siteAllowance`); the tests hold the two equal.
B3_T = Fraction(114001, 100)
B3_EPS = Fraction(1, 225000000000)
#: The engine's `currency.ROTATION_FRACTION` (the tests hold the two equal).
ROTATION_FRACTION = Fraction(1, 2)
SHAVE_DELTA = "1e-2"
INF = 10 ** 9
FORMS = ("b2u", "b2r", "b3")
FORM_LABEL = {"b2u": "AF-B2u", "b2r": "AF-B2r", "b3": "AF-B3"}
#: the printed (wire) spelling of each form in a `forshor.shave-kick/v1` block's `forms` (Lean `AFKickDoc.formLabel`)
WIRE_FORM = {"b2u": "b2u", "b2r": "b2r", "b3": "b3"}
AND_T = 4
LABEL = "ancilla-free PhaseProduct arithmetic (A†, catalyst register)"
LABEL_T = ", plus one clean qubit (owner ruling)"
REFUSALS = {
    "R:shave-delta": "an ancilla-free row is priced and published at delta 1e-2 only",
    "R:shave-leaf": "the ancilla-free kick form of this leaf or primitive is not priced: Lean `AF.KickForm.formOf` names "
                    "none, or the cma ceiling is not an allowance below the rotation pool (`pp_cma`'s rule) that covers "
                    "the rounding claim, or no gradient width within 64 bits fits the claim",
    "R:shave-primitive": "adaptiveB3 kicks the single-product boards only (Lean `KScopes.ofDecl`); its atlas must fit delta / 2",
}


def b3_T(sites: int) -> int:
    """The atlas's expected T over `sites` probe sites, rounded UP ONCE over the whole census.

    `B3_T` is 114001/100 per site, so the census's expectation is a whole number of T only when the site count is a
    multiple of 100. A circuit cannot run a fraction of a T gate: the expectation is charged as one ceiling over the
    census, the way the verifier binary charges it -- never per site (which would overcharge by up to one T a site),
    and never refused for leaving a remainder."""
    exact = B3_T * int(sites)
    return -(-exact.numerator // exact.denominator)


def b3_fits(sites: int, delta) -> bool:
    """Whether the pinned atlas's certified per-site loss over `sites` sites fits the rotation pool (delta / 2)."""
    return int(sites) * B3_EPS <= Fraction(delta) * ROTATION_FRACTION


def refuse(rid: str, detail: str = "") -> None:
    raise ValueError(f"{rid}: {REFUSALS[rid]}" + (f" ({detail})" if detail else ""))


def check_delta(delta_key) -> Fraction:
    if delta_key != SHAVE_DELTA:
        refuse("R:shave-delta", f"not {delta_key}")
    return Fraction(SHAVE_DELTA)


# ---------------------------------------------------------------------------------------------- the declaration

PRIMITIVES = {None: "rossSelinger", "ross_selinger": "rossSelinger", "rossSelinger": "rossSelinger",
              "catalytic-b2": "catalyticB2", "catalyticB2": "catalyticB2", "adaptive-b3": "adaptiveB3",
              "adaptiveB3": "adaptiveB3"}


def form_of(primitive=None, leaf_form: Optional[str] = None, max_leaf_bits: Optional[int] = None) -> Optional[Tuple[str, int]]:
    """Lean `AF.KickForm.formOf p l` with `Form.cfg`'s threshold: (form, m*) or None (the default rotations leaf). m* = 0
    (`cma _ none _`, and every catalytic family or step without a cutoff) means AUTO: m* = mstar_for(W, g), lane K's
    `KScopes.ofDecl` (CONSTRUCTION §1.2; 0 is free because `.grow` refuses maxLeafBits = 0)."""
    p = PRIMITIVES.get(primitive)
    if p is None:
        raise ValueError(f"unknown primitive {primitive!r}")
    if p == "catalyticB2":
        return "b2u", INF
    if p == "adaptiveB3":
        return "b3", INF
    if leaf_form == "uniform":
        return "b2u", INF
    if leaf_form == "cma":
        return "b2r", int(max_leaf_bits) if max_leaf_bits is not None else 0
    return None


# ---------------------------------------------------------------------------------------------- the census (b2law, ported)

def _add(c: Counter, d) -> None:
    for k, v in d.items():
        c[k] += v


def _reg(c: Counter, m: int, s: bool, mstar: int, mult: int = 1) -> None:
    if m >= mstar:
        c[("REG", m, bool(s))] += mult
    else:
        c["SITE"] += m * mult


def _ublock(c: Counter, regs, mstar: int, mult: int) -> None:
    c["SITE"] += mult
    for m, s in regs:
        c["CNOT"] += 2 * m * mult
        _reg(c, m, s, mstar, mult)


def _inst(blocks, union, ctrl: bool, mstar: int) -> Counter:
    """One tap instance: blocks [(count, regs)], union = the distinct partner registers; controlled taps in the `and` form."""
    blocks = [(n, [r for r in regs if r[0] > 0]) for n, regs in blocks]
    blocks = [(n, regs) for n, regs in blocks if n and regs]
    union = [r for r in union if r[0] > 0]
    c = Counter()
    if not blocks:
        return c
    for n, regs in blocks:
        _ublock(c, regs, mstar, n)
        if ctrl:
            c["AND"] += n
    for m, s in union:
        _reg(c, m, s, mstar)
    return c


def _leaf(wx, wz, sz, ctrl, mstar) -> Counter:
    if not (wx and wz):
        return Counter()
    return _inst([(wx, [(wz, sz)])], [(wz, sz)], ctrl, mstar)


def _comp(wx, wz, sx, sz, ctrl, mstar) -> Counter:
    if not sx and not sz:
        return _inst([(1, [(wz - 1, False)]), (1, [(wx - 1, False)])], [(wz - 1, False), (wx - 1, False)], ctrl, mstar)
    if not sx:
        return _inst([(1, [(wz, True)])], [(wz, True)], ctrl, mstar)
    if not sz:
        return _inst([(1, [(wx, True)])], [(wx, True)], ctrl, mstar)
    return Counter()


def _freeze(c: Counter):
    return tuple(sorted(((k, v) for k, v in c.items() if v), key=repr))


@lru_cache(maxsize=1 << 16)
def _call_child(wx, wz, sx, sz, bands, mstar, ctrl, bound):
    if wx == 0 or wz == 0:
        return ()
    c = _comp(wx, wz, sx, sz, ctrl, mstar)
    if bound is not None and max(wx, wz) >= bound:
        _add(c, _leaf(wx, wz, True, ctrl, mstar))
    else:
        _add(c, dict(_pp(wx, wz, True, True, bands, mstar, ctrl)))
    return _freeze(c)


@lru_cache(maxsize=1 << 16)
def _pp(wx, wz, sx, sz, bands, mstar, ctrl):
    if wx == 0 or wz == 0:
        return ()
    plan_ = shave_law.node_plan(bands, wx, wz)
    if plan_ is None:
        return _freeze(_leaf(wx, wz, sz, ctrl, mstar))
    k, pts, kids = plan_
    W = min(wx // k, wz // k)
    xl, fx = shave_law.split(wx, sx, k, W)
    zl, fz = shave_law.split(wz, sz, k, W)
    bound = max(wx, wz)
    c = Counter()
    for pt, kid in zip(pts, kids):
        r = shave_law.row(pt, k)
        supp = [j for j, v in enumerate(r) if v]
        if len(supp) == 1:
            j = supp[0]
            _add(c, dict(_call_child(xl[j], zl[j], fx[j], fz[j], kid, mstar, ctrl, bound)))
            continue
        dx, tx = shave_law.plan(r, fx)
        mdx, nbx, acx, _st, _nadd = shave_law.side(xl, fx, dx, tx, "internal", True)
        regs_x = [(zl[j], fz[j]) for j in supp]
        c["TOF"] += acx["TOF"]
        c["CNOT"] += acx["CNOT"]
        _add(c, _inst([(nbx, regs_x)], regs_x, ctrl, mstar))
        dz, tz = shave_law.plan(r, fz)
        _mdz, nbz, acz = shave_law.side(zl, fz, dz, tz, "internal")
        c["TOF"] += acz["TOF"]
        c["CNOT"] += acz["CNOT"]
        _add(c, _inst([(nbz, [(mdx, False)])], [(mdx, False)], ctrl, mstar))
        _add(c, dict(_call_child(mdx, _mdz, False, False, kid, mstar, ctrl, bound)))
    return _freeze(c)


def census(wx, wz, sx, sz, bands, mstar: int = INF, ctrl: bool = False, bound: Optional[int] = None) -> Counter:
    """The kick-form census of one child call (compensation taps and the signed product) on (wx, wz), signedness (sx, sz)."""
    return Counter(dict(_call_child(int(wx), int(wz), bool(sx), bool(sz), bands, int(mstar), bool(ctrl),
                                    None if bound is None else int(bound))))


def clear() -> None:
    _call_child.cache_clear()
    _pp.cache_clear()


def B2R_CARRIES(W: int) -> int:
    """The full board's AF-B2r carries: Lean's layout `lay.car.width = W - 2` for any B2r scope (`ShaveKickBoards`),
    whatever the register census (audit/b2r-carries: K2's exact peaks)."""
    return W - 2


def regs_of(c) -> Dict[tuple, int]:
    return {k: v for k, v in c.items() if isinstance(k, tuple)}


# ---------------------------------------------------------------------------------------------- the gadgets (kick.py)

def site_T(W: int) -> int:
    """One site kick at gradient width W: 4 (W - 3) + 1 (the B2 contract's worst-case carry path)."""
    return AND_T * (W - 3) + 1


def _tail(v: int) -> int:
    if v <= 0:
        return 0
    t = (v + 1) // 2
    return t * v - t * (t - 1)


def ands_star(W: int, G: int) -> int:
    """`pp_cma`'s exact worst-case Ands of one register kick over every constant (W >= 3)."""
    if W < 3:
        return 0
    return (G // 2 + 1) * (W - 2) + _tail(W - 4 + (G % 2))


def units_star(m: int, signed: bool, G: int) -> Fraction:
    """Worst-case certified error units (2^-W turn) of one register kick, tau rounding included (`cma_error_le`)."""
    e = (m - 2 - G) if signed else (m - 1 - G)
    return Fraction(2) ** e + (G + 1) // 2


def G_of(m: int, signed: bool, g: int) -> int:
    return max(0, m - (2 if signed else 1) - g)


def reg_T(m: int, signed: bool, W: int, g: int) -> int:
    return AND_T * ands_star(W, G_of(m, signed, g))


AUTO = 0


def mstar_of(mstar: Optional[int], W: int, g: int) -> int:
    """The batching threshold at (W, g): the declared one, or `mstar_for` when it is AUTO (0) or None."""
    return mstar_for(W, g) if not mstar else int(mstar)


def mstar_for(W: int, g: int) -> int:
    """The smallest width whose register kick is cheaper than its m site kicks (both signednesses)."""
    for m in range(1, 4096):
        if reg_T(m, False, W, g) < m * site_T(W) and reg_T(m, True, W, g) < m * site_T(W):
            return m
    return INF


def rounding_b2r(c, W: int, g: int) -> Fraction:
    units = Fraction(c["SITE"], 2) + sum(n * units_star(m, s, G_of(m, s, g)) for (_, m, s), n in regs_of(c).items())
    return 2 * PI_UP * units / (1 << W)


def phase_T_b2r(c, W: int, g: int) -> int:
    return c["SITE"] * site_T(W) + sum(n * reg_T(m, s, W, g) for (_, m, s), n in regs_of(c).items())


# ---------------------------------------------------------------------------------------------- the PhaseProduct board

def _prep_upper(b: int, budget: Fraction) -> float:
    from .qft_overlay import _catalysis
    cs, _ = _catalysis()
    return float(cs.catalyst_prep_T(b, float(budget)))


def choose_b2r(cen, declared: Optional[int], claim: Fraction) -> Optional[Tuple[int, int, int]]:
    """Lean's `KRec.chooseB2r` (`AF/KickCensus.lean`, DL14), line for line: per g in [0, 4] the smallest W in [4, 64] whose
    rounding fits `claim` (m* the declared threshold, or `mstar_for(W, g)` when none), then the least deterministic phase
    T + 4 TOF over the g's (ties: the smaller g). `cen(m*)` is the census at a threshold. Returns (W, g, m*) or None."""
    best = None
    for g in range(0, 5):
        for W in range(4, 65):
            ms = declared if declared else mstar_for(W, g)
            c = cen(ms)
            if rounding_b2r(c, W, g) <= claim:
                obj = phase_T_b2r(c, W, g) + 4 * c["TOF"]
                if best is None or obj < best[0]:
                    best = (obj, W, g, ms)
                break
    return None if best is None else best[1:]


def price_pp(bands, n: int, form: str, *, delta_key: str = SHAVE_DELTA, mstar: Optional[int] = INF,
             ceiling: Optional[Fraction] = None, prep_T=None) -> Dict[str, Any]:
    """One signed AF phase product on two n-bit operands in kick form `form` (Lean's `KickDoc.ppKick` at n x n). `mstar`
    is the declared batching threshold (b2r; 0 or None: AUTO, m* = mstar_for(W, g)); `ceiling` the cma leaf's error ceiling
    (b2r: the claim; otherwise pool / 2); `prep_T(b, budget)` the catalyst preparation's T (default: the engine's
    Ross-Selinger allowance; Lean prints no preparation). b2u: Lean's `chooseB2u`; b2r: Lean's `chooseB2r` (`choose_b2r`)."""
    delta = check_delta(delta_key)
    if form not in FORMS:
        refuse("R:shave-leaf", repr(form))
    prep_T = prep_T or _prep_upper
    pool = ROTATION_FRACTION * delta
    half = pool / 2
    n = int(n)
    base = {"board": "pp", "n": n, "delta": delta_key, "rule": RULE, "form": FORM_LABEL[form], "qubitConvention": "board",
            "qubitsStatus": "derived", "label": LABEL, "tCurrency": "lean-literal"}
    if form in ("b2u", "b3"):
        c = census(n, n, True, True, bands, INF, False)
        S, tof = c["SITE"], c["TOF"]
        if form == "b3":
            ledger = S * B3_EPS
            if ledger > delta / 2:
                refuse("R:shave-primitive", f"the atlas ledger {float(ledger):.3e} exceeds delta / 2")
            T = 4 * tof + b3_T(S)
            q = 2 * n + 1
            return {**base, "sites": S, "TOF": tof, "CNOT": c["CNOT"], "T": float(T), "tKind": "expectedAdaptive", "qubits": q,
                    "qubitsStrict": q + 1, "atlasLedger": str(ledger), "probe": 1, "catalystQubits": 0, "carries": 0}
        b = next((b for b in range(4, 65) if PI_UP * S / (1 << b) <= half), None)
        if b is None:
            refuse("R:shave-leaf", "no catalyst width within 64 bits")
        pT = prep_T(b, half)
        T = 4 * tof + S * site_T(b) + pT
        q = 2 * n + 2 * (b - 3)
        return {**base, "b": b, "sites": S, "TOF": tof, "CNOT": c["CNOT"], "phaseT": S * site_T(b), "prepT": pT, "T": T,
                "tStrict": T + S,
                "tKind": "deterministic", "qubits": q, "qubitsStrict": q + 1, "catalystQubits": b - 3, "carries": b - 3,
                "rounding": str(PI_UP * S / (1 << b)), "budget": {"pool": str(pool), "rounding": str(half), "prep": str(half)}}
    # b2r
    if ceiling is not None:
        ceiling = Fraction(ceiling)
        if not 0 < ceiling < pool:
            refuse("R:shave-leaf", f"ceiling {ceiling} against the pool {pool}")
        claim, prep = ceiling, min(pool / 10, (pool - ceiling) / 2)
    else:
        claim, prep = half, half
    cache = {}

    def cen(ms):
        if ms not in cache:
            cache[ms] = census(n, n, True, True, bands, ms, False)
        return cache[ms]

    chosen = choose_b2r(cen, int(mstar) if mstar and mstar < INF else None, claim)
    if chosen is None:
        refuse("R:shave-leaf", "no gradient width W and guard slack g fit the claim (Lean prints the block refused)")
    W, g, ms = chosen
    c = cen(ms)
    rnd = rounding_b2r(c, W, g)
    pT = prep_T(W, prep)
    T = 4 * c["TOF"] + phase_T_b2r(c, W, g) + pT
    regs = regs_of(c)
    car = W - 2 if regs else W - 3
    q = 2 * n + W + car
    return {**base, "W": W, "g": g, "mstar": ms, "mstarDeclared": bool(mstar) and mstar < INF, "sites": c["SITE"],
            "regKicks": sum(regs.values()), "regs": sorted([[m, s_, k] for (_, m, s_), k in regs.items()]),
            "AND": c["AND"], "TOF": c["TOF"], "CNOT": c["CNOT"], "phaseT": phase_T_b2r(c, W, g), "prepT": pT,
            "T": T, "tStrict": T + c["SITE"], "tKind": "deterministic", "qubits": q, "qubitsStrict": q + 1,
            "catalystQubits": W, "carries": car, "rounding": str(rnd),
            "budget": {"pool": str(pool), "claim": str(claim), "prep": str(prep),
                       "claimRule": "the cma ceiling" if ceiling is not None else "pool / 2"},
            "rule": RULE + " (KRec.chooseB2r)"}


# ---------------------------------------------------------------------------------------------- the PhaseTripleProduct board
#
# Lane B (B-PTP, `PTP.AF.PTPKick`): the kick-form PTP is P-AF6's circuit with every slice the kick-form product realised
# under its control bit and the leaf's three grids each a `leafK` grid. `ptp_census` is a line-for-line port of
# `KickCensus.ptpCensus` (width-only, from lane K's pieces, which `_leaf` / `_inst` / `_call_child` port above):
#   leaf3C    wx wy one-row grids `1 x Z` (2 CNOT each) + the `X x Z` and `Y x Z` grids, uncontrolled
#   point3C   a single-entry row: the limb triple; otherwise the three sides' adders, per departure bit of x one controlled
#             two-row product (multi2C), of y one register-row product (regRowC), of z one child call, then the residues

def _multi2(mstar, pbands, r, wsy, wsz, gy, gz) -> Counter:
    """`multi2C true`: the two-row product of the y and z limbs (both sides' adders, the x-side taps against the z limbs of
    the row's support, the z-side taps against the y residue, the child on the residues), controlled."""
    dy, ty = shave_law.plan(r, gy)
    mdy, ny, acy = shave_law.side(wsy, gy, dy, ty, "internal")
    dz, tz = shave_law.plan(r, gz)
    mdz, nz, acz = shave_law.side(wsz, gz, dz, tz, "internal")
    regs = [(wsz[j], gz[j]) for j, v in enumerate(r) if v]
    c = Counter({"TOF": acy["TOF"] + acz["TOF"], "CNOT": acy["CNOT"] + acz["CNOT"]})
    _add(c, _inst([(ny, regs)], regs, True, mstar))
    _add(c, _inst([(nz, [(mdy, False)])], [(mdy, False)], True, mstar))
    _add(c, dict(_call_child(mdy, mdz, False, False, pbands, mstar, True, None)))
    return c


def _reg_row(mstar, pbands, wX, sX, r, wsz, gz) -> Counter:
    """`regRowC true`: a register of wX bits against the z row."""
    dz, tz = shave_law.plan(r, gz)
    mdz, nz, acz = shave_law.side(wsz, gz, dz, tz, "internal")
    c = Counter({"TOF": acz["TOF"], "CNOT": acz["CNOT"]})
    _add(c, _inst([(nz, [(wX, sX)])], [(wX, sX)], True, mstar))
    _add(c, dict(_call_child(wX, mdz, sX, False, pbands, mstar, True, None)))
    return c


def _leaf3(mstar, wx, wy, wz, fz) -> Counter:
    c = Counter()
    one = _leaf(1, wz, fz, False, mstar)
    for k, v in one.items():
        c[k] += wx * wy * v
    c["CNOT"] += 2 * wx * wy
    _add(c, _leaf(wx, wz, fz, False, mstar))
    _add(c, _leaf(wy, wz, fz, False, mstar))
    return c


@lru_cache(maxsize=1 << 16)
def _ptp(wx, wy, wz, fx, fy, fz, tbands, pbands, mstar):
    if 0 in (wx, wy, wz):
        return ()
    T = shave_law._choose3(tbands, max(wx, wy, wz))
    W = min(wx // T[0], wy // T[0], wz // T[0]) if T else 0
    if not T or W < 1:
        return _freeze(_leaf3(mstar, wx, wy, wz, fz))
    k, pts = T
    xl, gx = shave_law.split(wx, fx, k, W)
    yl, gy = shave_law.split(wy, fy, k, W)
    zl, gz = shave_law.split(wz, fz, k, W)
    c = Counter()
    for pt in pts:
        r = shave_law.row(pt, k)
        supp = [j for j, v in enumerate(r) if v]
        if len(supp) == 1:
            j = supp[0]
            _add(c, dict(_ptp(xl[j], yl[j], zl[j], gx[j], gy[j], gz[j], tbands, pbands, mstar)))
            continue
        sides = []
        for wl, fl in ((xl, gx), (yl, gy), (zl, gz)):
            d, terms = shave_law.plan(r, fl)
            sides.append(shave_law.side(wl, fl, d, terms, "internal"))
        (mx, nx, acx), (my, ny, acy), (mz, nz, acz) = sides
        for ac in (acx, acy, acz):
            c["TOF"] += ac["TOF"]
            c["CNOT"] += ac["CNOT"]
        for n, part in ((nx, _multi2(mstar, pbands, r, yl, zl, gy, gz)), (ny, _reg_row(mstar, pbands, mx, False, r, zl, gz)),
                        (nz, Counter(dict(_call_child(mx, my, False, False, pbands, mstar, True, None))))):
            for key, v in part.items():
                c[key] += n * v
        _add(c, dict(_ptp(mx, my, mz, False, False, False, tbands, pbands, mstar)))
    return _freeze(c)


def ptp_census(tbands, pbands, n: int, mstar: int = INF) -> Counter:
    """`PTPKick.ptpCensus Pt Pp mstar n n n`: the kick-form PTP's census (signed operands at the top)."""
    return Counter(dict(_ptp(int(n), int(n), int(n), True, True, True, tbands, pbands, int(mstar))))


#: DL18 (`HANDOVER_SUBS_CERT18`): the kick-form PTP's certificate (P-AF18 run 1); its peak bound is by hand, Q derived
PTP_KICK_STATUS = ("certified: Shor.PTP.AF.PTPKick.ptpKick_run, ptpKick_ket, ptpKick_diag (P-AF18 run 1); the peak bound "
                   "Shor.PTP.AF.PTPKick.ptpKick_peak (by hand)")


def price_ptp(tbands, pbands, n: int, form: str, *, delta_key: str = SHAVE_DELTA, prep_T=None) -> Dict[str, Any]:
    """The PTP board's kick choice (`PTPKick.ptpKick`) and its price: b2u (`catalyticB2`) on the smallest gradient whose
    rounding pi S / 2^b fits pool / 2, the preparation in the other half; b3 (`adaptiveB3`) the atlas's expected T, its
    ledger S eps_atlas <= delta / 2. Q = 3n + 1 (the slices' `and` transient, fresh) + the catalyst and its carries.
    T Lean-literal: 4 (TOF + 2 AND) + the phase kicks (+ the preparation)."""
    delta = check_delta(delta_key)
    if form not in ("b2u", "b3"):
        refuse("R:shave-primitive", f"the PhaseTripleProduct takes catalyticB2 (b2u) or adaptiveB3 (b3), not {form!r}")
    prep_T = prep_T or _prep_upper
    pool = ROTATION_FRACTION * delta
    half = pool / 2
    c = ptp_census(tbands, pbands, n, INF)
    S, tof, ands = c["SITE"], c["TOF"], c["AND"]
    base_T = 4 * (tof + 2 * ands)
    out = {"board": "ptp", "n": int(n), "delta": delta_key, "rule": RULE + "+ptp", "form": FORM_LABEL[form],
           "qubitConvention": "board", "qubitsStatus": "derived", "tCurrency": "lean-literal", "sites": S, "TOF": tof,
           "AND": ands, "certificate": {"status": PTP_KICK_STATUS}}
    if form == "b3":
        ledger = S * B3_EPS
        if ledger > delta / 2:
            refuse("R:shave-primitive", f"the atlas ledger {float(ledger):.3e} exceeds delta / 2")
        q = 3 * int(n) + 1
        return {**out, "T": float(base_T + b3_T(S)), "tKind": "expectedAdaptive", "qubits": q, "qubitsStrict": q + 1,
                "atlasLedger": str(ledger), "catalystQubits": 0, "carries": 0}
    b = next((b for b in range(4, 65) if PI_UP * S / (1 << b) <= half), None)
    if b is None:
        refuse("R:shave-primitive", "no catalyst width within 64 bits fits the rounding claim")
    pT = prep_T(b, half)
    T = base_T + S * site_T(b) + pT
    q = 3 * int(n) + 1 + 2 * (b - 3)
    return {**out, "b": b, "phaseT": S * site_T(b), "prepT": pT, "T": T, "tStrict": T + S, "tKind": "deterministic",
            "qubits": q, "qubitsStrict": q + 1, "catalystQubits": b - 3, "carries": b - 3,
            "rounding": str(PI_UP * S / (1 << b)), "budget": {"pool": str(pool), "rounding": str(half), "prep": str(half)}}


def check_ptp_document(block: Dict[str, Any], tbands, pbands, n: int, form: str) -> Dict[str, Any]:
    """A PTP `.shave` document's `shave_kick` block (lane B, `KickCensus.kickJsonPTP`) against this port: the form, the census
    (sites, ANDs, Toffolis), gradient width, Q and transient placement. Returns the agreement record; raises ValueError on any difference."""
    if not isinstance(block, dict) or block.get("schema") != "forshor.shave-kick/v1" or block.get("board") != "ptp":
        raise ValueError("the PhaseTripleProduct document's shave_kick block is not a forshor.shave-kick/v1 ptp block")
    want = price_ptp(tbands, pbands, n, form)
    # PTPKick.layout uses KLayout.above (3*n) catW carW none. The last
    # board wire is fresh even for adaptive B3 with no gradient registers.
    transient = block.get("transient")
    if (not isinstance(transient, dict) or transient.get("host") != "fresh"
            or type(transient.get("qubit")) is not int or transient["qubit"] != want["qubits"] - 1):
        raise ValueError("the printed kick-form PTP disagrees with the port: expected a fresh transient at Q - 1")
    got_form = (block.get("forms") or {}).get("product")
    census_ = block.get("census") or {}
    # Lean prints the form by its wire name (`AFKickDoc.formLabel`: "b2u" / "b2r" / "b3", as every kick block's `forms`),
    # not the display label (`FORM_LABEL`, the chip's): the cross19 audit's PTP-15k stop
    checks = {"form": (got_form, WIRE_FORM[form]), "sites": (census_.get("sites"), want["sites"]),
              "and": (census_.get("and"), want["AND"]), "toffoli": (census_.get("toffoli"), want["TOF"]),
              "W": (block.get("W"), want.get("b")), "Q": ((block.get("qubits") or {}).get("Q"), want["qubits"])}
    bad = {k: v for k, v in checks.items() if v[0] != v[1]}
    if bad:
        raise ValueError(f"the printed kick-form PTP disagrees with the port: {bad}")
    cert = block.get("certificate") if isinstance(block.get("certificate"), dict) else {}
    return {"verified": True, "checked": sorted([*checks, "transient"]), "form": FORM_LABEL[form], "Q": want["qubits"],
            "certificateStatus": cert.get("status")}


# ---------------------------------------------------------------------------------------------- the full board

def j5_roots(pp, readout: str) -> Counter:
    """J5's AF sites as priced by `ShavedProvider` (`_expand_j5`): ((kind, a, b, signed, controlled), count) over the run;
    the exponent IQFT's twiddles only on the coherent readout (the semiclassical readout removes it)."""
    fa = pp.fa
    core = fa.core(fa.HERO_N)
    xW = dict(core.widths)["xW"]
    roots: Counter = Counter()
    for site, k in core.raw_sites:
        for sub, m in pp.expand_sites(((site, 1),), core.balanced_doc, core.widths):
            if sub[0] == "qft":
                if readout == "semiclassical" and int(sub[1]) == xW and k * m == 1:
                    continue
                tw: Counter = Counter()
                fa._qft_twiddles(sub[1], k * m, tw)
                for (_name, x, z), mm in tw.items():
                    roots[("qft", int(x), int(z), True, False)] += mm
            else:
                roots[("site", int(sub[1]), int(sub[2]), False, sub[0] == "af_cphase_product")] += k * m
    return roots


def hybrid_roots(pp, readout: str) -> Counter:
    """The AF hybrid's sites (`hybrid_core`): products on (a - 1, b - 1) unsigned, the AF CT's (lo, hi) twiddles, xW rounds;
    the coherent readout's exponent IQFT twiddles (signed, the lowerer's own QFT)."""
    from . import shave_provider as sp
    fa = pp.fa
    w = dict(fa.core(fa.HERO_N).widths)
    d, wW, R = w["yW"], w["workW"], w["xW"]
    core = sp.hybrid_core(pp, d, wW)
    roots: Counter = Counter()
    for r in core["rows"]:
        t, a, b, k = r["template"], int(r["xw"]), int(r["zw"]), R * int(r["perRound"])
        if t in sp.HYBRID_PRODUCTS:
            roots[("site", a - 1, b - 1, False, t == "cphase_product")] += k
        elif t in sp.HYBRID_TRANSFORMS or t == "approx_qft":
            for lo, hi, m in sp.hybrid_twiddles(r):
                roots[("ct", lo, hi, False, False)] += k * m
    if readout == "coherent":
        tw: Counter = Counter()
        fa._qft_twiddles(R, 1, tw)
        for (_name, x, z), m in tw.items():
            roots[("qft", int(x), int(z), True, False)] += m
    return roots


def board_census(pp, roots: Counter, mstar: int) -> Tuple[Counter, Dict[str, bool]]:
    acc, win = Counter(), {"ctrl_kick": False, "qft_kick": False}
    for (kind, a, b, signed, ctrl), k in roots.items():
        c = census(a, b, signed, signed, pp.bands, mstar, ctrl)
        for key, v in c.items():
            acc[key] += k * v
        if c["SITE"] or regs_of(c):
            win["ctrl_kick"] |= ctrl
            win["qft_kick"] |= kind == "qft"
    return acc, win


#: Where the controlled taps' `and` transient t lives (lane K T5, af/lane-K f0d858067, Lean build 13): J5 hosts it on
#: scratch[0] (clean at Steps 1 and 5 on every state; it was the flag, which T5 found dirty after Step 4), inside J5's base
#: registers; the AF hybrid allocates a fresh qubit; the PhaseProduct board's products are uncontrolled (unused). As the
#: printed `shave_kick_full_board.transient` reads.
TRANSIENT_HOST = {"j5": {"host": "scratch", "qubit": "scratch[0]"}, "hybrid": {"host": "fresh", "qubit": None},
                  "pp": {"host": "unused", "qubit": None}}


def windows(circuit: str, carries: int, win: Dict[str, bool], transient: Optional[int] = None) -> Dict[str, int]:
    """The live extras per window. The controlled window holds t only where t is not in the base: 0 on J5 (scratch[0]-hosted),
    1 on the hybrid (fresh)."""
    if transient is None:
        transient = 0 if circuit == "j5" else 1
    w = {"site (carries)": carries}
    if win["ctrl_kick"]:
        w["controlled site (t + carries)" if transient else "controlled site (scratch[0]-hosted t; carries)"] = transient + carries
    if win["qft_kick"]:
        w["QFT twiddle (2 extension bits + carries)"] = 2 + carries
    if circuit == "j5":
        w["Step 3"] = 3
    return w


def price_full(pp, circuit: str, readout: str, form: str, *, delta_key: str = SHAVE_DELTA, mstar: Optional[int] = None,
               record_b3: bool = True) -> Dict[str, Any]:
    """The full board's AF row in kick form: J5 (`circuit = "j5"`) or the AF hybrid (`"hybrid"`), coherent or semiclassical.
    `mstar` 0 or None searches m* by (W, g) (AUTO; the B2B3 rule), a positive int is the declared cma `maxLeafBits`.

    b3 (`adaptiveB3`) is a RANKED form here: its T is the atlas's expected count over the run's probe sites, rounded up
    once (`b3_T`), and it is priced wherever the atlas's certified loss fits the rotation pool (`b3_fits`). An expected
    count is ranked as what it is -- the row carries `tKind: "expectedAdaptive"` -- not withheld. `record_b3` is kept
    for callers that pass it and no longer gates the price."""
    from . import full_board_primitive as fbp
    from .mapping import DELTA_VALUES
    check_delta(delta_key)
    if form not in FORMS:
        refuse("R:shave-leaf", repr(form))
    if circuit == "hybrid" and pp.hybrid_cuts:
        # #17h uses the same single budget and threshold search as the ranked, scoped route.
        from . import shave_kick_scoped as scoped
        scopes = {s: (form, mstar or 0) for s in scoped.SCOPES}
        price = scoped.price_scoped(pp, circuit, readout, scopes, delta_key=delta_key)
        params = price["params"]
        price.update(params, ownBase=price["plainBase"], tContract=price["T"] - AND_T * price["AND"])
        if form == "b2r":
            price.update(mstar=mstar_of(mstar, params["W"], params["g"]), mstarDeclared=bool(mstar))
        return price
    fa, sc = pp.fa, pp.f.sc
    delta = DELTA_VALUES[delta_key]
    if circuit == "j5":
        full = pp.coherent(delta)
        roots = j5_roots(pp, readout)
        from .tree_overlay import _full  # noqa: F401  (the engine is loaded by the provider)
        core = fa.core(fa.HERO_N)
        own = pp.f.cc.split(pp.f.attrs.evolve(core, policy=pp.lp, convention=pp.spec, raw_sites=()))
        own_base, own_rot = int(own.base), int(own.rot)
        R = full["widths"]["xW"]
        R_rs = own_rot + (R - 1 if readout == "semiclassical" else 0)
        base_regs = full["peak_base_registers"] - (R - 1 if readout == "semiclassical" else 0)
    elif circuit == "hybrid":
        from . import hybrid_census as hc, shave_provider as sp
        w = dict(fa.core(fa.HERO_N).widths)
        d, wW, R = w["yW"], w["workW"], w["xW"]
        core = sp.hybrid_core(pp, d, wW)
        roots = hybrid_roots(pp, readout)
        own_base = R * (core["toffoliT"] + core["gradientT"])
        R_rs = R * core["gradientRotations"] + (R - 1 if readout == "semiclassical" else 0)
        base_regs = hc.coherent_base(R, d, wW) if readout == "coherent" else hc.measured_base(d, wW)
    else:
        raise ValueError(f"unknown full-board circuit {circuit!r}")
    c_u, win_u = board_census(pp, roots, INF)
    S = c_u["SITE"]
    dv = fbp.divide(delta, sites=S, rs_rotations=R_rs, claimed=Fraction(0), b_f=0)
    prep, share, rate = dv["prep"], dv["b2Share"], dv["rate"]
    out = {"board": "full", "circuit": circuit, "readout": readout, "delta": delta_key, "rule": RULE, "form": FORM_LABEL[form],
           "qubitConvention": "board", "qubitsStatus": "derived", "tCurrency": "lean-literal", "rsRotations": R_rs,
           "rsRate": rate, "ownBase": own_base, "baseRegisters": base_regs,
           "exponent": {"exponentBits": R, "registerWidth": R if readout == "coherent" else 1},
           "transient": dict(TRANSIENT_HOST[circuit])}
    if form in ("b2u", "b3"):
        tb_lean = 4 * (c_u["TOF"] + 2 * c_u["AND"]) + own_base
        tb_contract = 4 * (c_u["TOF"] + c_u["AND"]) + own_base
        if form == "b3":
            # The probe's own certified loss is a claim on the same pool as the feed-forward rotations: a run whose
            # census does not fit the pinned atlas has no price here, whatever its T would be.
            if not b3_fits(S, DELTA_VALUES[delta_key]):
                refuse("R:shave-primitive", f"the pinned atlas's certified loss over {S} probe sites exceeds the "
                                            f"rotation pool at delta {delta_key}")
            T = tb_lean + b3_T(S) + R_rs * rate
            w = windows(circuit, 1, win_u)
            q = base_regs + max(w.values())
            return {**out, "sites": S, "AND": c_u["AND"], "TOF": c_u["TOF"], "T": T, "tKind": "expectedAdaptive",
                    "qubits": q, "windows": w,
                    "atlasLedger": float(S * B3_EPS), "atlasFits": b3_fits(S, DELTA_VALUES[delta_key]),
                    "phaseExpectedT": b3_T(S)}
        b = dv["b2"]
        T = tb_lean + S * site_T(b) + R_rs * rate + dv["prepT"]
        w = windows(circuit, b - 3, win_u)
        q = base_regs + (b - 3) + max(w.values())
        return {**out, "b": b, "sites": S, "AND": c_u["AND"], "TOF": c_u["TOF"], "T": T, "tContract": T - tb_lean + tb_contract,
                "tStrict": T + S, "tKind": "deterministic", "qubits": q, "qubitsStrict": q + 1, "windows": w,
                "peakWindow": max(w, key=w.get), "catalystQubits": b - 3, "carries": b - 3, "prepT": dv["prepT"],
                "label": LABEL + (LABEL_T if max(w, key=w.get).startswith("controlled") else "")}
    b2 = dv["b2"]
    best, cache = None, {}
    for g in range(0, 4):
        for W in range(max(b2 - 8, 8), b2 + 14):
            ms = mstar_of(mstar, W, g)
            if ms not in cache:
                cache[ms] = board_census(pp, roots, ms)
            c, win = cache[ms]
            if rounding_b2r(c, W, g) > share:
                continue
            tbr = 4 * (c["TOF"] + 2 * c["AND"]) + own_base
            pT = _prep_upper(W, prep)
            T = tbr + phase_T_b2r(c, W, g) + R_rs * rate + pT
            if best is None or T < best["T"]:
                regs = regs_of(c)
                car = B2R_CARRIES(W)                   # audit/b2r-carries: the layout's W - 2, register kicks or not
                w = windows(circuit, car, win)
                q = base_regs + W + max(w.values())
                best = {**out, "W": W, "g": g, "mstar": ms, "mstarDeclared": bool(mstar), "sites": c["SITE"],
                        "regKicks": sum(regs.values()), "AND": c["AND"], "TOF": c["TOF"], "T": T,
                        "tContract": T - tbr + 4 * (c["TOF"] + c["AND"]) + own_base, "tStrict": T + c["SITE"],
                        "tKind": "deterministic", "qubits": q, "qubitsStrict": q + 1, "windows": w,
                        "peakWindow": max(w, key=w.get), "catalystQubits": W, "carries": car, "prepT": pT,
                        "label": LABEL + (LABEL_T if max(w, key=w.get).startswith("controlled") else "")}
            break
    if best is None:
        refuse("R:shave-leaf", "no gradient width W and guard slack g fit the B2 share")
    return best
