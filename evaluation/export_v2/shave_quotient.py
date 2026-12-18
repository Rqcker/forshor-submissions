"""The ancilla-free quotient-stream full board.

The five `quotient-*` profiles beside `.shave` (Lean: `Shor.ShaveRule.shaveQuotient`). The circuit is the J5 round
with Steps 3 and 4 replaced and no scratch register:
  * Steps 1, 2 and 5 and the data/work QFTs: J5's own AF sites (`ShavedProvider.site_cost`, the circuit Lean emits);
  * Steps 3 and 4: W1. This is the synthesis bench's quotient stream (in-place modular doubling; the quotient digit is
    the remainder's LSB; a first-difference index), with every temporary borrowed dirty from the idle work register:
    Haener-Roetteler-Svore CARRY and offset, the Takahashi adder, Barenco MCX. Lean: `AF.Quotient.step3` / `step4`;
    statements `Step3Stmt` / `Step4Stmt`; census `AF.Quotient.Census` (this module's `census_*` is the same recursion).

The exact circuit peaks at Step 4. Catalytic families add a resident gradient and their largest live carry
window. A controlled kick also needs one transient from the first controlled site. Only a matching printed
configuration at the pinned verifier may claim the corresponding bound; a banded run stays derived.
"""
from __future__ import annotations

from functools import lru_cache
from typing import Any, Dict, Optional

#: The four kick / banded labels (lane Q, QUOTIENT_LABELS_HANDOFF.md; Lean `AF.Quotient.Kick`): (kicked families, banded
#: families, fallback scopes). A kicked family's twiddles are AF-B2r (lane K's `KickLower.familyForm`, automatic m*), a
#: banded family is A4's truncated twiddles (its ceiling claimed first), a fallback scope's rotations take the fallback rate.
KICK_LABELS = {
    "quotient-catalytic": (("data", "work"), (), ()),
    "quotient-banded-data-catalytic-work": (("work",), ("data",), ()),
    "quotient-fallback-data-catalytic-work": (("work",), ("data",), ("data",)),
    "quotient-step2-fallback": (("data", "work"), (), ("step2",)),
}
#: A banded family's ceiling in these labels (the profile's fixed `approximate 25e-5`).
BAND_CEILING = "25e-5"
PRICED = ("quotient-exact",) + tuple(KICK_LABELS)
PENDING: Dict[str, str] = {}
PROFILES = PRICED + tuple(PENDING)
MODEL_ID = "shave-quotient-w1/v1"


# ---------------------------------------------------------------- the W1 census (= AF.Quotient.Census, lane Q qs_census)

def _mcx(k: int) -> int:
    return 4 * (k - 2) if k > 2 else int(k == 2)


def _ctrl_tof(c: bool) -> int:
    return _mcx(3) if c else 1


def _chain(i: int, k0: int) -> int:
    return 2 * max(i - 1, 0) + k0


@lru_cache(maxsize=None)
def census_carry(n: int, k: int, c: bool) -> int:
    k &= (1 << n) - 1
    k0, ktop = k & 1, (k >> (n - 1)) & 1
    if n == 1:
        return int(c and k0)
    pre = int(c and ktop)
    if n == 2:
        return pre + k0 * _ctrl_tof(c)
    return pre + 2 * _ctrl_tof(c) + 2 * _chain(n - 2, k0)


def census_ge(n: int, C: int, c: bool = False) -> int:
    return 0 if C <= 0 or C >= 1 << n else census_carry(n, (1 << n) - C, c)


def _increment(n: int) -> int:
    return 0 if n == 1 else 2 * (2 * n - 2)


@lru_cache(maxsize=None)
def census_offset(n: int, c_: int, c: bool) -> int:
    c_ &= (1 << n) - 1
    if c_ == 0 or n == 1:
        return 0
    L = (n + 1) // 2
    cL, cH = c_ & ((1 << L) - 1), c_ >> L
    t = 2 * census_carry(L, cL, c) + 2 * _increment(n - L + 1) if cL else 0
    return t + census_offset(L, cL, c) + census_offset(n - L, cH, c)


def index_width(m: int) -> int:
    return m.bit_length()


def census_round(N: int, d: int, m: int) -> Dict[str, int]:
    half = (N + 1) // 2
    ib = index_width(m)
    visit = census_ge(d - 1, half) + census_offset(d - 1, -half, True) + _mcx(ib) + _mcx(ib + 1)
    s3 = census_ge(d, N) + census_offset(d, -N, True)
    s4 = 2 * census_ge(d, N) + 2 * m * visit + 1
    return {"step3Toffoli": s3, "step4Toffoli": s4, "visitToffoli": visit, "toffoli": s3 + s4,
            "persistentClean": 2 + ib}


def _carry_ub(n: int, c: bool) -> int:
    if n == 1:
        return int(c)
    if n == 2:
        return int(c) + _ctrl_tof(c)
    return int(c) + 2 * _ctrl_tof(c) + 2 * _chain(n - 2, 1)


@lru_cache(maxsize=None)
def _offset_ub(n: int, c: bool) -> int:
    if n <= 1:
        return 0
    L = (n + 1) // 2
    return 2 * _carry_ub(L, c) + 2 * _increment(n - L + 1) + _offset_ub(L, c) + _offset_ub(n - L, c)


def census_round_ub(d: int, m: int) -> Dict[str, int]:
    """The modulus-free bound (every constant bit set): Lean `Census.step3UB` / `step4UB` (`BoundStmt`, `Numerals2048Stmt`)."""
    ib = index_width(m)
    visit = _carry_ub(d - 1, False) + _offset_ub(d - 1, True) + _mcx(ib) + _mcx(ib + 1)
    s3 = _carry_ub(d, False) + _offset_ub(d, True)
    s4 = 2 * _carry_ub(d, False) + 2 * m * visit + 1
    return {"step3Toffoli": s3, "step4Toffoli": s4, "visitToffoli": visit, "toffoli": s3 + s4,
            "persistentClean": 2 + ib, "bound": "modulus-free"}


# ---------------------------------------------------------------- the board

def check_profile(profile: str) -> None:
    from .shave_provider import refuse
    if profile in PENDING:
        refuse("R:shave-quotient-pending", f"{profile}: {PENDING[profile]} is not priced beside .shave yet")
    if profile not in PRICED:
        refuse("R:shave-design", f"{profile!r} is not a quotient-stream profile")


def kept_sites(d: int, wW: int):
    """The J5 round's sites the topology keeps, per round (the Step-4 product pair and the four scratch QFTs go)."""
    return (("cphase_product", d, wW + 1), ("phase_product", wW + 1, d + 1), ("cphase_product", d + 1, wW + 1),
            ("qft", d, 0), ("qft", d, 0), ("qft", wW, 0), ("qft", wW, 0))


def _shave_quotient(pp, delta: float, *, readout: str = "semiclassical", profile: str = "quotient-exact",
                    modulus: int = None, steps: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """The quotient-stream run in the keys `_shave_hybrid` returns. The Steps 3/4 census depends on the modulus's bits;
    the published row prices the modulus-free bound (`modulus=None`, as J5 and the hybrid are priced for every N); a
    given `modulus` prices that instance exactly."""
    from .shave_provider import STRICT_EXTRA_QUBITS, STRICT_T_PER_TOFFOLI, mf_peak_extra, refuse
    check_profile(profile)
    if readout != "semiclassical":
        refuse("R:shave-design", "a quotient-stream profile is priced beside the semiclassical readout only (OptIn.semiclassicalOnly)")
    if steps is not None:
        if modulus is not None:
            raise ValueError("the controlled quotient-stream run is priced on the modulus-free census only")
        return _shave_quotient_steps(pp, delta, profile=profile, dflt=steps["dflt"])
    if profile in KICK_LABELS:
        return _shave_quotient_kick(pp, delta, profile=profile)
    sc = pp.f.sc
    core_ = pp.fa.core(pp.fa.HERO_N)
    w = dict(core_.widths)
    d, wW, R = w["yW"] + 1, w["workW"], w["xW"]          # dataCarry = data + 1
    if pp.circuit != "j5":
        raise ValueError("the quotient-stream board keeps J5's sites; price it on ShavedProvider(circuit='j5')")
    base_round = rot_round = 0
    for site, k in pp.expand_sites(tuple((s, 1) for s in kept_sites(d, wW)), None, None):   # J5: square+strip leaves
        c = pp.site_cost(site, pp.impl)
        base_round, rot_round = base_round + k * int(c.base), rot_round + k * int(c.rot)
    cen = census_round(modulus, d, wW) if modulus is not None else census_round_ub(d, wW)
    arith_T = 4 * cen["toffoli"]                           # Lean-literal: 4 T per Toffoli
    base = R * (base_round + arith_T)
    rotations = R * rot_round + (R - 1)
    rate = sc.ts_per_rotation(delta, rotations)
    eps = sc.rotation_eps(delta, rotations)
    q_extra = int(pp.qft_peak(d, pp.impl))
    windows = [["step1", 0, True], ["qftWork", int(pp.qft_peak(wW, pp.impl)), True], ["qftData", q_extra, True],
               ["step2", 0, True], ["step3", 0, False], ["step4", cen["persistentClean"], False], ["step5", 0, True],
               ["feedForward", 0, R > 1]]
    hbase = 1 + d + wW + 1
    peak = max(t for _n, t, _r in windows)
    qubits = hbase + peak
    # W1 and all retained AF products/twiddles have only in-place Toffolis in their 4-T base.
    in_place = base // 4
    return {"mode": "quotient-stream-measured", "pricingRule": MODEL_ID, "model": MODEL_ID, "readout": readout,
            "profile": profile, "route": "shave", "T": base + rotations * rate, "TBase": int(base),
            "rotations": int(rotations), "tPerRotation": rate, "eps": eps, "rounds": R, "feedForwardRotations": R - 1,
            "tStrict": base + rotations * rate + STRICT_T_PER_TOFFOLI * in_place, "inPlaceToffoli": int(in_place),
            "census": {**cen, "arithTPerRound": arith_T, "sitesPerRound": {"TBase": base_round, "rotations": rot_round}},
            "qubits": qubits, "qubitsStrict": qubits + STRICT_EXTRA_QUBITS,
            "qubitsMixedFallback": hbase + mf_peak_extra(windows),
            "qubitsStrictMixedFallback": hbase + mf_peak_extra(windows) + STRICT_EXTRA_QUBITS, "windows": windows,
            "exponent": {"exponentBits": R, "registerWidth": 1},
            "qubitsRule": "control 1 + dataCarry d + work w + flag 1, plus Step 4's window (valid, greater, index): "
                          "W1 borrows every other temporary dirty from the work register",
            # DL18: P-Q4 proved (the printed label and certificate name the theorems)
            **_plain_certificates(pp)}


# ---------------------------------------------------------------- the four kick / banded labels (lane Q hand-off)

KICK_MODEL_ID = "shave-quotient-w1-kick/v1"
KICK_LABEL = "ancilla-free PhaseProduct arithmetic (A\u2020, catalyst register)"


def _shave_quotient_kick(pp, delta: float, *, profile: str) -> Dict[str, Any]:
    """A kick / banded quotient-stream label (`AF.Quotient.quotientSemiclassicalK`: J5's kick circuit with Steps 3-4 W1).

    T = the kept J5 sites that are not kicked (RS, or the fallback rate where the label names it) + W1 (4 T per Toffoli)
    + the kicked twiddles' kick census (4 (TOF + 2 AND) + the AF-B2r phase T) + the gradient preparation, the pool divided
    once (`full_board_primitive.divide`: a banded family's ceiling claimed first, then the B2 share). W, g and m* by Lean's
    rule (`KRec.chooseB2r`): per g in [0, 4] the smallest W in [4, 64] whose rounding fits the share, then the least phase
    T + 4 TOF, ties to the smaller g. Q = base 4,398 + the catalyst W + the larger of Step 4's window (2 + indexWidth) and a
    kicked twiddle's (2 extension bits + W - 2 carries); no kicked site is controlled (only twiddles), so no clean
    transient. Derived (P-Q5 staged)."""
    from collections import Counter
    from fractions import Fraction
    from . import fallback_overlay, full_board_primitive as fbp, qft_overlay, shave_kick as K, shave_law, shave_qft_band as B
    from .shave_provider import STRICT_EXTRA_QUBITS, STRICT_T_PER_TOFFOLI
    from .mapping import DELTA_VALUES, DESIGN_DELTA
    kicked, banded, fallback = KICK_LABELS[profile]
    if float(delta) != DELTA_VALUES[DESIGN_DELTA]:
        raise ValueError("a quotient-stream kick label is priced at delta 1e-2 only")
    w = dict(pp.fa.core(pp.fa.HERO_N).widths)
    d, wW, R = w["yW"] + 1, w["workW"], w["xW"]
    width = {"data": d, "work": wW}
    cen = census_round_ub(d, wW)
    arith_T = 4 * cen["toffoli"]
    steps = dict(zip(("step1", "step2", "step5"), kept_sites(d, wW)[:3]))

    def cost(site):
        b = r = 0
        for sub, k in pp.expand_sites(((site, 1),), None, None):
            c = pp.site_cost(sub, pp.impl)
            b, r = b + k * int(c.base), r + k * int(c.rot)
        return b, r

    roots = Counter()
    for f in kicked:                                       # two transforms of each kicked family per round
        tw = Counter()
        pp.fa._qft_twiddles(width[f], 2 * R, tw)
        for (_n, x, z), m in tw.items():
            roots[("qft", int(x), int(z), True, False)] += m
    base_round, rot = 0, {"rs": 0, "fallback": 0}
    for step, site in steps.items():
        b, r = cost(site)
        base_round += b
        rot["fallback" if step in fallback else "rs"] += R * r
    claimed, band = Fraction(0), {}
    for f in ("data", "work"):
        if f in kicked:
            continue
        if f in banded:
            allowance = qft_overlay.allowance_of(f, BAND_CEILING)
            calls = 2 * R
            c_ = B.cut(width[f], calls, allowance)
            t_base, t_rot, _t = shave_law.base_and_rotations(B.census(pp, width[f], c_, "j5"), pp.currency)
            base_round += 2 * t_base
            rot["fallback" if f in fallback else "rs"] += calls * t_rot
            claimed += allowance
            band[f] = {"cut": c_, "errorBound": qft_overlay._upper_float(B.family_error(width[f], calls, c_)),
                       "allowance": str(allowance)}
        else:
            b, r = cost(("qft", width[f], 0))
            base_round += 2 * b
            rot["fallback" if f in fallback else "rs"] += 2 * R * r
    rot["rs"] += R - 1                                     # the feed-forward phases
    n_rot = rot["rs"] + rot["fallback"]
    c_u, _win = K.board_census(pp, roots, K.INF)
    dv = fbp.divide(delta, sites=c_u["SITE"], rs_rotations=n_rot, claimed=claimed, b_f=0)
    share, prep, rest = dv["b2Share"], dv["prep"], dv["rest"]
    eps = qft_overlay._lower_float(rest / n_rot)
    rate_rs, rate_fb = pp.f.sc.ts_per_rotation_eps(eps), fallback_overlay.fallback_rate(eps)
    own_base = R * (base_round + arith_T)
    best, cache = None, {}
    for g in range(0, 5):                                  # Lean's `KRec.chooseB2r`
        for W in range(4, 65):
            ms = K.mstar_of(0, W, g)
            if ms not in cache:
                cache[ms] = K.board_census(pp, roots, ms)
            c, win = cache[ms]
            if K.rounding_b2r(c, W, g) > share:
                continue
            obj = K.phase_T_b2r(c, W, g) + 4 * c["TOF"]
            if best is None or obj < best["obj"]:
                pT = K._prep_upper(W, prep)
                T = (4 * (c["TOF"] + 2 * c["AND"]) + own_base + K.phase_T_b2r(c, W, g) + rot["rs"] * rate_rs
                     + rot["fallback"] * rate_fb + pT)
                best = {"W": W, "g": g, "mstar": ms, "T": T, "obj": obj, "sites": c["SITE"], "AND": c["AND"],
                        "TOF": c["TOF"], "regKicks": sum(K.regs_of(c).values()), "ctrlKick": win["ctrl_kick"],
                        "registers": [[width, signed, count] for (_, width, signed), count in sorted(K.regs_of(c).items())],
                        "rounding": str(K.rounding_b2r(c, W, g)), "prepT": pT}
            break
    if best is None:
        refuse_kick("no gradient width W in [4, 64] and slack g in [0, 4] fit the B2 share")
    if best["ctrlKick"]:
        raise AssertionError("a quotient-stream label kicks only twiddles: no kicked site is controlled")
    W = best["W"]
    catW, carW = W, W - 2                                  # KickLower.runLayout, AF-B2r
    hbase = 1 + d + wW + 1
    win = {"step4 (valid, greater, index)": 2 + index_width(wW), "kicked twiddle (2 extension bits + carries)": 2 + carW,
           "unkicked twiddle (2 extension bits)": 2}
    q = hbase + catW + max(win.values())
    mf_win = dict(win)
    if fallback:                                           # a fallback rotation's measured ancilla where the window rotates
        mf_win["unkicked twiddle (2 extension bits)"] = 3
        mf_win["AF site (+0)"] = 1
    q_mf = hbase + catW + max(mf_win.values())
    # own_base covers W1 and the un-kicked AF sites only. Kick AND pairs are not in-place Toffolis.
    in_place = own_base // 4 + best["TOF"]
    return {"mode": "quotient-stream-measured", "pricingRule": KICK_MODEL_ID, "model": KICK_MODEL_ID, "readout": "semiclassical",
            "profile": profile, "route": "shave", "T": best["T"], "tKind": "expected" if fallback else "deterministic",
            "TBase": int(own_base + 4 * (best["TOF"] + 2 * best["AND"])), "rotations": int(n_rot), "eps": eps,
            "tPerRotation": rate_rs, "tPerRotationFallback": rate_fb if fallback else None, "rounds": R,
            "feedForwardRotations": R - 1, "tStrict": best["T"] + best["sites"],
            "tStrictRule": "T + 1 per site kick",
            "inPlaceToffoli": int(in_place), "t7": best["T"] + STRICT_T_PER_TOFFOLI * in_place,
            "t7Rule": "T + 3 per in-place Toffoli (7-T Toffolis) at the same Q",
            "kick": {"form": "AF-B2r", "families": list(kicked), "W": W, "g": best["g"], "mstar": best["mstar"],
                     "sites": best["sites"], "regKicks": best["regKicks"], "AND": best["AND"], "TOF": best["TOF"],
                     "registers": best["registers"], "prepBudget": str(prep),
                     "rounding": best["rounding"], "share": str(share), "prepT": best["prepT"], "catalyst": catW,
                     "carries": carW, "rule": "KRec.chooseB2r: g in [0, 4], smallest fitting W, least phase T + 4 TOF"},
            "band": band, "fallbackScopes": list(fallback), "rotationsBy": rot, "claimed": str(claimed),
            "census": {**cen, "arithTPerRound": arith_T},
            "qubits": q, "qubitsStrict": q + STRICT_EXTRA_QUBITS, "qubitsMixedFallback": q_mf,
            "qubitsStrictMixedFallback": q_mf + STRICT_EXTRA_QUBITS,
            "windows": [[k, v, False] for k, v in win.items()], "peakWindow": max(win, key=win.get),
            "exponent": {"exponentBits": R, "registerWidth": 1},
            "label": KICK_LABEL + (", plus one measured ancilla" if fallback else ""),
            "synthesis": "fallback" if fallback else "ross-selinger",
            "qubitsRule": "control 1 + dataCarry d + work w + flag 1 = 4,398, the catalyst W, and the larger of Step 4's "
                          "window (2 + indexWidth) and a kicked twiddle's (2 extension bits + W - 2 carries)",
            **_kick_certificates(pp, W, band, profile)}


# ---------------------------------------------------------------- the controlled quotient: Steps 1, 2, 5 in kick form

STEPS_MODEL_ID = "shave-quotient-w1-kick-steps/v1"
# The unbanded theorem bounds the live layout from above. A local estimate alone never grants a proof.
STEPS_CORRECT_STAGED = {False: "Shor.AF.Quotient.quotientSemiclassicalKickCorrectAny",
                        True: "Shor.AF.Quotient.quotientTreeSemiclassicalKickCorrectAny"}
STEPS_PEAK_STAGED = {False: "Shor.AF.Quotient.quotientSemiclassicalKickStepsPeak2048",
                     True: "Shor.AF.Quotient.quotientTreeSemiclassicalKickStepsPeak2048"}
#: The profiles' families (`FullRunDesign.quotient*`): catalytic families are AF-B2r at the automatic threshold
#: (`familyForm`); a Ross-Selinger family (exact or banded) takes the default form; `quotientStep2Fallback`'s
#: `step2 := some .fallback` leaves Step 2 unkicked (`stepForm`: any set non-catalytic step is the plain lowering).
CATALYTIC_FAMILIES = {"quotient-exact": (), "quotient-catalytic": ("data", "work"),
                      "quotient-banded-data-catalytic-work": ("work",),
                      "quotient-fallback-data-catalytic-work": ("work",), "quotient-step2-fallback": ("data", "work")}
STEP_OVERRIDES = {"quotient-step2-fallback": {"step2": "fallback"}}
#: The banded Ross-Selinger families (`ShaveRule.approxFamilies`), their ceiling claimed first; and the families whose
#: rotations a profile sends to the fallback method (moot when the family is kicked: a kicked twiddle has no rotation).
BANDED_FAMILIES = {"quotient-banded-data-catalytic-work": ("data",), "quotient-fallback-data-catalytic-work": ("data",)}
FALLBACK_FAMILIES = {"quotient-fallback-data-catalytic-work": ("data",)}
BAND_SHAPES = ("clipped", "full")
#: Lean's `KickLower.bigMstar` (above every register width), as an AF-B2u choice records m*
BIG_MSTAR = 2 ** 30


def steps_request(primitive=None, leaf=None) -> Optional[Dict[str, Any]]:
    """The default form of the controlled products; AF-B3 leaves the full board unkicked."""
    dflt = steps_default(primitive, leaf)
    return None if dflt is None else {"dflt": dflt}


def steps_default(primitive=None, leaf=None) -> Optional[tuple]:
    """The default kick form a declaration puts on the full board (`KickForm.formOf (effectivePrimitive p l) l`, AF-B3
    leaving a full board unkicked): ("b2u", INF), ("b2r", k) with k 0 meaning the automatic threshold, or None. QAdmission
    (`HANDOFF.md`): on `.shave` beside the five profiles, a cma leaf with an omitted or positive `max_leaf_bits` (`some 0`
    is invalid, as `phase_leaf.parse` holds it), uniform, or the catalyticB2 primitive. A rotations leaf
    other than the default stays refused: it is not a kick form, and it names a rotations exception."""
    from . import shave_kick as K
    form = getattr(leaf, "form", None)
    if leaf is not None and form not in ("uniform", "cma"):
        refuse_kick(f"a {form} PhaseProduct leaf is not priced beside a quotient-stream profile")
    if form == "cma" and getattr(leaf, "max_leaf_bits", None) is not None and int(leaf.max_leaf_bits) < 1:
        from .phase_leaf import refuse as leaf_refuse
        leaf_refuse("R:leaf-max-leaf-bits", "maxLeafBits must be positive (some 0 is invalid, not automatic)")
    backend = primitive.get("backend") if isinstance(primitive, dict) else primitive
    f = K.form_of(backend, form, getattr(leaf, "max_leaf_bits", None)) if (backend or form) else None
    return None if (f is None or f[0] == "b3") else f


def steps_scopes(profile: str, dflt: tuple) -> Dict[str, Optional[tuple]]:
    """`KScopes.ofDecl false prim l d` on the quotient board's kept scopes (Steps 1, 2, 5 and the data / work families)."""
    out = {s: dflt for s in ("step1", "step2", "step5")}
    for s in STEP_OVERRIDES.get(profile, {}):
        out[s] = None
    for fam, scope in (("data", "qftData"), ("work", "qftWork")):
        out[scope] = ("b2r", 0) if fam in CATALYTIC_FAMILIES[profile] else dflt
    return out


def _shave_quotient_steps(pp, delta: float, *, profile: str, dflt: tuple, band_shape: str = "clipped") -> Dict[str, Any]:
    """The controlled quotient-stream run: J5's kick-form Steps 1, 2 and 5 (Steps 1 and 5 controlled) and its data / work
    QFT families in the declaration's scopes (`steps_scopes`), Steps 3-4 W1 (lane Q `QKICK_STEPS_LOCK.md`, Q23's
    `Kick.choose` with `stepsCensus`).

    * W, g, m*: `KRec.chooseB2r` over the census of every kicked product of the run (each kicked family's twiddles, two
      transforms per round, and each kicked kept site, 4,095 rounds), at the full board's B2 share after the banded
      families' ceilings. When every scope is AF-B2u: `KRec.chooseB2u` over the site count (`full_board_primitive.divide`).
    * A banded family (approximate Ross-Selinger) under a kick default is kicked on the shape the circuit emits:
      `shave_qft_band`'s node product on the top `min(lo, c)` / `min(hi, c)` bits of its halves, each zero-extended by one
      (`AFQftBand.qftBandTemplate`; audit/quotient21 item 2). `band_shape="full"` is a diagnostic only: Q23's full
      twiddle shapes.
    * Q = 4,398 + 1 (the transient t on scratch[0], outside the quotient board's base set, live from Step 1's first
      controlled kicked site) + catalyst + max(Step 4's 14, a kicked twiddle's 2 + carries, a kicked site's carries).
      (catalyst, carries) = (W, W - 2) with any AF-B2r scope (`runLayout`), else (b - 3, b - 3).
    * T: the unkicked kept sites (`quotient-step2-fallback`'s Step 2, at the fallback rate), W1 (4 T per Toffoli), the
      kick census (4 (TOF + 2 AND) + the phase T), the feed-forward rotations and the gradient preparation.

    Returns a derived estimate. `bind_steps_price` checks the actual printed scope and proof before labeling it."""
    from fractions import Fraction
    from collections import Counter
    from . import fallback_overlay, full_board_primitive as fbp, qft_overlay, shave_kick as K, shave_kick_scoped as sks, \
        shave_qft_band as B
    from .shave_provider import STRICT_EXTRA_QUBITS, STRICT_T_PER_TOFFOLI
    from .mapping import DELTA_VALUES, DESIGN_DELTA
    check_profile(profile)
    if band_shape not in BAND_SHAPES:
        raise ValueError(f"band_shape {band_shape!r}")
    if float(delta) != DELTA_VALUES[DESIGN_DELTA]:
        raise ValueError("a quotient-stream kick label is priced at delta 1e-2 only")
    w = dict(pp.fa.core(pp.fa.HERO_N).widths)
    d, wW, R = w["yW"] + 1, w["workW"], w["xW"]
    width = {"data": d, "work": wW}
    cen = census_round_ub(d, wW)
    arith_T = 4 * cen["toffoli"]
    scopes = steps_scopes(profile, dflt)
    banded = BANDED_FAMILIES.get(profile, ())
    roots, band, claimed = Counter(), {}, Fraction(0)
    for fam, scope in (("data", "qftData"), ("work", "qftWork")):
        cut = None
        if fam in banded:
            allowance = qft_overlay.allowance_of(fam, BAND_CEILING)
            cut = B.cut(width[fam], 2 * R, allowance)
            claimed += allowance
            band[fam] = {"cut": cut, "shape": band_shape, "allowance": str(allowance),
                         "errorBound": qft_overlay._upper_float(B.family_error(width[fam], 2 * R, cut)),
                         "kicked": scopes[scope] is not None}
        tw = Counter()
        pp.fa._qft_twiddles(width[fam], 2 * R, tw)
        for (_n, x, z), m in tw.items():
            if cut is not None and band_shape == "clipped":
                x, z = min(int(x), cut + 1), min(int(z), cut + 1)
            roots[(scope, "qft", int(x), int(z), True, False)] += m
    plain_base, rot = 0, {"rs": R - 1, "fallback": 0}            # the feed-forward phases
    for step, site in zip(("step1", "step2", "step5"), kept_sites(d, wW)[:3]):
        if scopes[step] is None:
            b = r = 0
            for sub, k in pp.expand_sites(((site, 1),), None, None):
                c = pp.site_cost(sub, pp.impl)
                b, r = b + k * int(c.base), r + k * int(c.rot)
            plain_base += b
            rot["fallback" if STEP_OVERRIDES.get(profile, {}).get(step) == "fallback" else "rs"] += R * r
            continue
        for sub, k in pp.expand_sites(((site, 1),), None, None):
            roots[(step, "site", int(sub[1]), int(sub[2]), False, sub[0] == "af_cphase_product")] += R * k
    if any(scopes[s] is None for s in ("qftData", "qftWork")):
        raise AssertionError("a kick default kicks every family of a quotient profile")
    kicked = {s: f for s, f in scopes.items() if f is not None}
    n_rot = rot["rs"] + rot["fallback"]
    c_u, win_u = sks._scoped_census(pp, roots, {s: ("b2u", K.INF) for s in kicked}, K.INF)
    dv = fbp.divide(delta, sites=c_u["SITE"], rs_rotations=n_rot, claimed=claimed, b_f=0)
    share, prep, rest = dv["b2Share"], dv["prep"], dv["rest"]
    eps = qft_overlay._lower_float(rest / n_rot)
    rate_rs, rate_fb = pp.f.sc.ts_per_rotation_eps(eps), fallback_overlay.fallback_rate(eps)
    own_base = R * (plain_base + arith_T)
    rot_T = rot["rs"] * rate_rs + rot["fallback"] * rate_fb
    any_b2r = any(f[0] == "b2r" for f in kicked.values())
    if not any_b2r:
        c, win, b = c_u, win_u, dv["b2"]
        W, g, ms, prepT = b, 0, BIG_MSTAR, dv["prepT"]
        phase_T = c["SITE"] * K.site_T(b)
        cat, car = b - 3, b - 3
        rule, rounding = "KRec.chooseB2u: the smallest b whose site rounding fits the B2 share", None
    else:
        cache = {}

        def census_at(m):
            if m not in cache:
                cache[m] = sks._scoped_census(pp, roots, kicked, m)
            return cache[m][0]
        chosen = K.choose_b2r(census_at, None, share)
        if chosen is None:
            refuse_kick("no gradient width W <= 64 fits the quotient board's kicked products")
        W, g, ms = chosen
        c, win = cache[ms]
        prepT = K._prep_upper(W, prep)
        phase_T = K.phase_T_b2r(c, W, g)
        cat, car = W, K.B2R_CARRIES(W)
        rule = "KRec.chooseB2r: g in [0, 4], smallest fitting W, least phase T + 4 TOF"
        rounding = str(K.rounding_b2r(c, W, g))
    if not win["ctrl_kick"]:
        raise AssertionError("Steps 1 and 5 are controlled kicked sites on every quotient profile")
    T = 4 * (c["TOF"] + 2 * c["AND"]) + own_base + phase_T + rot_T + prepT
    hbase = 1 + d + wW + 1
    win_q = {"step4 (valid, greater, index)": 2 + index_width(wW), "kicked twiddle (2 extension bits + carries)": 2 + car,
             "kicked site (carries)": car}
    q = hbase + 1 + cat + max(win_q.values())
    mf_win = dict(win_q)
    if rot["fallback"]:
        mf_win["unkicked site (the fallback's measured ancilla)"] = 1
    q_mf = hbase + 1 + cat + max(mf_win.values())
    # FreezeCost/strict (quotient HANDOFF): own_base is W1 and the un-kicked AF sites, every 4-T unit an in-place Toffoli;
    # the kick's TOF are in-place, its AND pairs are not. The strict T is the owner's site-kick rule (T + 1 per site kick,
    # the final census's sites; register kicks take none); the 7-T alternative at the same Q is `t7`, never both.
    in_place = own_base // 4 + c["TOF"]
    tree = getattr(pp, "tree", None) is not None
    fallback = bool(rot["fallback"])
    return {"mode": "quotient-stream-measured", "pricingRule": STEPS_MODEL_ID, "model": STEPS_MODEL_ID,
            "readout": "semiclassical", "profile": profile, "route": "shave", "T": T,
            "tKind": "expected" if fallback else "deterministic", "TBase": int(own_base + 4 * (c["TOF"] + 2 * c["AND"])),
            "rotations": int(n_rot), "eps": eps, "tPerRotation": rate_rs, "tPerRotationFallback": rate_fb if fallback else None,
            "rounds": R, "feedForwardRotations": R - 1, "tStrict": T + c["SITE"], "tStrictRule": "T + 1 per site kick",
            "inPlaceToffoli": int(in_place), "t7": T + STRICT_T_PER_TOFFOLI * in_place,
            "t7Rule": "T + 3 per in-place Toffoli (7-T Toffolis) at the same Q",
            "kick": {"form": "AF-B2u" if not any_b2r else "AF-B2r catalyst (scopes in their own forms)",
                     "steps": True, "scopes": {s: (None if f is None else {"form": f[0], "mstar": (
                         None if f[0] == "b2u" else "auto" if not f[1] else f[1])}) for s, f in sorted(scopes.items())},
                     "W": W, "g": g, "mstar": ms, "sites": c["SITE"], "regKicks": sum(K.regs_of(c).values()),
                     "registers": [[width, signed, count] for (_, width, signed), count in sorted(K.regs_of(c).items())],
                     "prepBudget": str(prep), "CNOT": c["CNOT"],
                     "AND": c["AND"], "TOF": c["TOF"], "rounding": rounding, "share": str(share), "prepT": prepT,
                     "catalyst": cat, "carries": car, "transient": "scratch[0] (KickBoards.scratchHost), live from Step 1",
                     "rule": rule},
            "band": band, "fallbackScopes": sorted(STEP_OVERRIDES.get(profile, {})), "rotationsBy": rot,
            "claimed": str(claimed), "census": {**cen, "arithTPerRound": arith_T},
            "qubits": q, "qubitsStrict": q + STRICT_EXTRA_QUBITS, "qubitsMixedFallback": q_mf,
            "qubitsStrictMixedFallback": q_mf + STRICT_EXTRA_QUBITS,
            "windows": [[k, v, False] for k, v in win_q.items()], "peakWindow": max(win_q, key=win_q.get),
            "exponent": {"exponentBits": R, "registerWidth": 1},
            "label": KICK_LABEL + (", plus one measured ancilla" if fallback else ""),
            "synthesis": "fallback" if fallback else "ross-selinger",
            "qubitsRule": "control 1 + dataCarry d + work w + flag 1 = 4,398, the transient 1 (scratch[0], live from the "
                          "first controlled kicked site), the catalyst, and the larger of Step 4's window (2 + indexWidth) "
                          "and a kicked twiddle's (2 extension bits + the carries)",
            **_steps_certificates(tree, bool(band))}


def _steps_certificates(tree: bool, banded: bool) -> Dict[str, Any]:
    stmt = STEPS_PEAK_STAGED[tree]
    why = ("a banded family: the theorems state the exact-QFT circuit" if banded else
           "the controlled quotient needs a matching print and verified theorem pin")
    return {"certificate": "derived", "peakTheorem": None, "theoremPlain": stmt,
            "status": f"derived (not Lean-certified): {why}"}


def bind_steps_price(agreement, priced, *, tree):
    """Bind the measured print before granting correctness or a Q upper bound."""
    from fractions import Fraction
    from .shave_kick import PI_UP
    from .shave_provider import pinned_theorems
    document = agreement.get("quotientKickDocument")
    if not document:
        raise ValueError("R:shave-ir: the controlled quotient has no kick document")
    checked = check_steps_document(document, priced)
    lab = document["qubit_label"]
    block = document["shave_kick_full_board"]
    kick = priced["kick"]
    expected_rounding = (Fraction(kick["rounding"]) if kick["rounding"] is not None
                         else PI_UP * kick["sites"] / (1 << kick["W"]))
    try:
        rounding = Fraction(block["params"]["rounding"])
    except (KeyError, ValueError, TypeError, ZeroDivisionError) as error:
        raise ValueError("R:shave-ir: malformed controlled quotient rounding") from error
    if (rounding != expected_rounding or rounding > Fraction(kick["share"])
            or lab.get("qubits_strict") != priced["qubitsStrict"] or lab["kick"].get("form") != kick["form"]):
        raise ValueError("R:shave-ir: wrong controlled quotient rounding, form or strict price")
    board = "tree-quotient-semiclassical" if tree else "quotient-semiclassical"
    core = "quotientTreeSemiclassicalK" if tree else "quotientSemiclassicalK"
    if (block.get("board") != board or not str(block.get("lowerer")).startswith(f"Shor.AF.Quotient.{core} (")
            or "scratch[0]" not in str(lab["kick"].get("transient"))):
        raise ValueError("R:shave-ir: wrong controlled quotient lowerer or transient")
    correct, peak = STEPS_CORRECT_STAGED[tree], STEPS_PEAK_STAGED[tree]
    if priced["band"]:
        if agreement.get("certificate") != "derived" or lab.get("theorem") != "none (derived)" or lab.get("theorem_plain") != peak:
            raise ValueError("R:shave-ir: a banded quotient cannot cite the exact circuit")
        return checked
    if not {correct, peak} <= pinned_theorems():
        raise ValueError("R:shave-pending: the verifier does not offer the controlled quotient theorems")
    status = str(lab.get("lean_qubits_status", ""))
    if (agreement.get("certificate") != correct or lab.get("theorem") != peak
            or not status.startswith(f"Lean-certified upper bound: Q <= {priced['qubits']}, {peak} :")
            or not str((block.get("certificate") or {}).get("status", "")).startswith(f"certified: {correct} :")):
        raise ValueError("R:shave-ir: controlled quotient correctness or peak is for another circuit")
    priced.update(certificate=correct, peakTheorem=peak, status=status)
    return checked


def check_steps_document(document: Dict[str, Any], priced: Dict[str, Any]) -> Dict[str, Any]:
    """A controlled quotient print against its price (printed = priced): `qubit_label.qubits` (top level, or `full_board`'s
    on a tree), `shave_kick_full_board.params.{W, g, mstar, kicked_steps, census.sites}`, `.qubits.Q`, and the label's
    `kick.{catalyst, carries}`. A banded run whose printed site census is not the clipped one is refused here: that is
    the difference audit/quotient21 item 2 records. Raises ValueError (`R:shave-ir`)."""
    if not isinstance(document, dict) or not isinstance(document.get("full_board", {}), dict):
        raise ValueError("R:shave-ir: invalid controlled quotient document")
    lab = document.get("qubit_label") or document.get("full_board", {}).get("qubit_label") or {}
    blk = document.get("shave_kick_full_board") or {}
    if not isinstance(lab, dict) or not isinstance(blk, dict):
        raise ValueError("R:shave-ir: invalid controlled quotient label or price")
    params = blk.get("params") or {}
    lk = lab.get("kick") or {}
    if not all(isinstance(part, dict) for part in (params, lk, blk.get("qubits"), blk.get("certificate", {}))):
        raise ValueError("R:shave-ir: malformed controlled quotient price")
    k = priced["kick"]
    census = params.get("census") or {}
    regs = census.get("kregs") if isinstance(census, dict) else None
    if not isinstance(regs, list) or not all(isinstance(r, dict) and type(r.get("signed")) is bool and
                                             type(r.get("m")) is int and type(r.get("count")) is int for r in regs):
        raise ValueError("R:shave-ir: missing or malformed quotient register census")
    from fractions import Fraction
    try:
        share = Fraction(params["b2_share"])
        claimed = Fraction(params["claimed"])
    except (KeyError, ValueError, TypeError, ZeroDivisionError) as error:
        raise ValueError("R:shave-ir: invalid quotient budget") from error
    got = {"qubit_label.qubits": lab.get("qubits"), "W": params.get("W"), "g": params.get("g"),
           "mstar": params.get("mstar"), "kicked_steps": params.get("kicked_steps"),
           "forms": blk.get("forms"), "share": share, "claimed": claimed,
           "registers": sorted([r["m"], r["signed"], r["count"]] for r in regs),
           "census.and": census.get("and"), "census.toffoli": census.get("toffoli"), "census.cnot": census.get("cnot"),
           "census.sites": census.get("sites"), "catalyst": lk.get("catalyst"),
           "carries": lk.get("carries"), "shave_kick_full_board.qubits.Q": (blk.get("qubits") or {}).get("Q")}
    want = {"qubit_label.qubits": priced["qubits"], "W": k["W"], "g": k["g"], "mstar": k["mstar"], "kicked_steps": True,
            "forms": {scope: form["form"] for scope, form in k["scopes"].items() if form is not None},
            "share": Fraction(k["share"]), "claimed": Fraction(priced["claimed"]), "registers": k["registers"],
            "census.and": k["AND"], "census.toffoli": k["TOF"], "census.cnot": k["CNOT"],
            "census.sites": k["sites"], "catalyst": k["catalyst"], "carries": k["carries"],
            "shave_kick_full_board.qubits.Q": priced["qubits"]}
    bad = {key: (got[key], want[key]) for key in want if type(got[key]) is not type(want[key]) or got[key] != want[key]}
    if bad:
        raise ValueError(f"R:shave-ir: the printed controlled quotient-stream label disagrees with its price: {bad}")
    return {"verified": True, "checked": sorted(want)}


#: DL18 (8af0e74e6, `HANDOVER_SUBS_CERT18`): the quotient boards' certificates and labels, refreshed from pending
PLAIN_CERTIFICATE = {False: "Shor.AF.Quotient.quotientSemiclassicalCorrect", True: "Shor.AF.Quotient.quotientTreeSemiclassicalCorrect"}
PLAIN_PEAK = {False: "Shor.AF.Quotient.quotientPeak2048", True: "Shor.AF.Quotient.quotientTreePeak2048"}
KICK_PEAK_THEOREM = "Shor.AF.Quotient.quotientSemiclassicalKickPeak2048"
#: DL19 (cross19 audit; P-Q5 C1, its tree twin, and the tree peak): the kick-form quotient boards' theorems, policy / tree
KICK_PEAK = {False: KICK_PEAK_THEOREM, True: "Shor.AF.Quotient.quotientTreeSemiclassicalKickPeak2048"}
KICK_CORRECT = {False: "Shor.AF.Quotient.quotientSemiclassicalKickCorrect",
                True: "Shor.AF.Quotient.quotientTreeSemiclassicalKickCorrect"}
#: the profiles whose printed kick correctness subs takes: P-Q5 C1's premise `familiesOnly` (only the data and work
#: families kicked) on the exact-QFT circuit. quotientCatalytic, and quotientStep2Fallback (Step 2 un-kicked: still
#: familiesOnly; DL21's `certOf` prints C1 for it, lane Q's cross19 #3 / Q20c in the kick block too). A banded profile
#: is derived and never inherits it (the circuit differs; DL21's print of C1 there is an over-claim, refused).
KICK_CORRECT_PROFILES = ("quotient-catalytic", "quotient-step2-fallback")


def _plain_certificates(pp) -> Dict[str, Any]:
    tree = getattr(pp, "tree", None) is not None
    stmt = "QuotientTreePeak2048Stmt P t" if tree else "QuotientPeak2048Stmt P"
    return {"certificate": PLAIN_CERTIFICATE[tree], "peakTheorem": PLAIN_PEAK[tree],
            "status": f"Lean-certified: {PLAIN_PEAK[tree]} : {stmt} (P-Q4)"}


def _kick_certificates(pp, W: int, band, profile: Optional[str] = None) -> Dict[str, Any]:
    """The kick label: correctness `quotient[Tree]SemiclassicalKickCorrect` (P-Q5 C1, DL19) for the profile Lean prints it
    for (`KICK_CORRECT_PROFILES`), else derived; the kick peak `quotient[Tree]SemiclassicalKickPeak2048` (P-Q5 C2, and the
    tree twin) where it covers the choice: the one-qubit negation (no scratch negation canonicalised), a kick profile whose
    scopes are the profile's (no banded family: a banded run is derived), 4 <= W <= 64."""
    tree = getattr(pp, "tree", None) is not None
    covered = ("negation" not in (getattr(pp, "canonicalised", None) or {}) and not band and 4 <= int(W) <= 64)
    peak = KICK_PEAK[tree]
    stmt = "QuotientTreeSemiclassicalKickPeak2048Stmt P t" if tree else "QuotientSemiclassicalKickPeak2048Stmt P"
    cert = KICK_CORRECT[tree] if (profile in KICK_CORRECT_PROFILES and not band) else "derived"
    return {"certificate": cert, "peakTheorem": peak if covered else None,
            "status": (f"Lean-certified: {peak} : {stmt} (P-Q5 C2)" if covered
                       else "derived (not Lean-certified): the kick peak QuotientSemiclassicalKickPeak2048Stmt covers the "
                            "policy board with the one-qubit negation, the profile's own scopes and 4 <= W <= 64 only; "
                            "QuotientSemiclassicalKickCorrectStmt is stated, not proved")}


def refuse_kick(detail: str):
    from .shave_provider import refuse
    refuse("R:shave-quotient-kick", detail)


def check_kick_document(document: Dict[str, Any], priced: Dict[str, Any]) -> Dict[str, Any]:
    """A kick / banded quotient label's printed figures against the price (hand-off rule: printed = priced): the label's
    `qubit_label.qubits`, `shave_kick_full_board.params.{W, g, mstar}` and `.qubits.Q`. Raises ValueError (`R:shave-ir`)."""
    lab = document.get("qubit_label") or {}
    blk = document.get("shave_kick_full_board") or {}
    params = blk.get("params") or {}
    got = {"qubit_label.qubits": lab.get("qubits"), "W": params.get("W"), "g": params.get("g"),
           "mstar": params.get("mstar"), "shave_kick_full_board.qubits.Q": (blk.get("qubits") or {}).get("Q")}
    want = {"qubit_label.qubits": priced["qubits"], "W": priced["kick"]["W"], "g": priced["kick"]["g"],
            "mstar": priced["kick"]["mstar"], "shave_kick_full_board.qubits.Q": priced["qubits"]}
    bad = {k: (got[k], want[k]) for k in want if got[k] != want[k]}
    # cross19 #3 (Q20c): the kick block's own certificate status. A certified claim must name the price's certificate;
    # `derived` (or an older print's "stated, not proved") under a certified price is an under-claim, priced as printed
    status = (blk.get("certificate") or {}).get("status") if isinstance(blk.get("certificate"), dict) else None
    if status is not None:
        cert = priced.get("certificate", "derived")
        if str(status).startswith("certified: ") and (cert == "derived" or not str(status).startswith(f"certified: {cert} :")):
            bad["shave_kick_full_board.certificate.status"] = (status, cert)
        want["shave_kick_full_board.certificate.status"] = cert
    if bad:
        raise ValueError(f"R:shave-ir: the printed quotient-stream kick label disagrees with its price: {bad}")
    return {"verified": True, "checked": sorted(want)}


# ---------------------------------------------------------------- the printed document (COMPAT #12, O-7)

#: Small instances at which the printed W1 templates are instantiated by the engine's interpreter.
IR_SAMPLES = ((5, 4, 4), (7, 4, 5), (11, 5, 6), (13, 5, 7))


def ir_agreement(shave_ir: Dict[str, Any]) -> Dict[str, Any]:
    """The quotient-stream `shave_ir` (ForShor `AFSym.Quotient.quotientDoc`) against this module's census, with the
    engine's own `forshor.ir/v1` reader (`l2q_full.ir_v1`). The entry is `shave_quotient_readout_round`; J5's rounds
    (`shave_shor`, `shave_readout_round`) are absent; the round takes no scratch register; and at `IR_SAMPLES`
    `shave_q_step3` / `shave_q_step4` instantiate to X / CNOT / Toffoli with exactly `census_round`'s Toffolis. Raises
    `ValueError` (`R:shave-ir`) on any disagreement."""
    from . import engine
    engine.load()
    from l2q_full import ir_v1
    doc = ir_v1.parse_doc(shave_ir)
    if doc.entry != "shave_quotient_readout_round":
        raise ValueError(f"R:shave-ir: the quotient-stream document's entry is {doc.entry!r}")
    if {"shave_shor", "shave_readout_round"} & set(doc.templates):
        raise ValueError("R:shave-ir: the quotient-stream document prints J5's rounds")
    oracle = ir_v1.Oracle()
    rows = []
    for N, d, m in IR_SAMPLES:
        ib = index_width(m)
        regs = {"d": ir_v1.ExtReg(tuple(range(d))), "w": ir_v1.ExtReg(tuple(range(d, d + m))),
                "flag": ir_v1.ExtReg((d + m,)), "valid": ir_v1.ExtReg((d + m + 1,)),
                "greater": ir_v1.ExtReg((d + m + 2,)), "idx": ir_v1.ExtReg(tuple(range(d + m + 3, d + m + 3 + ib)))}
        got = {}
        for t in ("shave_q_step3", "shave_q_step4"):
            leaves = ir_v1.instantiate(doc, t, oracle, w={"N": N, "d": d, "m": m}, r=regs, fuel=10 ** 6)
            got[t] = _count_tof(leaves)
        want = census_round(N, d, m)
        rows.append({"N": N, "d": d, "m": m, "step3Toffoli": got["shave_q_step3"], "step4Toffoli": got["shave_q_step4"]})
        if (got["shave_q_step3"], got["shave_q_step4"]) != (want["step3Toffoli"], want["step4Toffoli"]):
            raise ValueError(f"R:shave-ir: the printed W1 templates count {got} Toffolis at {(N, d, m)}, the census {want}")
    return {"entry": doc.entry, "samples": rows, "agrees": True}


def _count_tof(leaves) -> int:
    n = 0
    for lf in leaves:
        if lf["op"] == "Toffoli":
            n += 1
        elif lf["op"] == "adj":
            n += _count_tof(lf["body"])
        elif lf["op"] not in ("X", "CNOT"):
            raise ValueError(f"R:shave-ir: the W1 templates hold a {lf['op']!r} gate")
    return n
