"""The ancilla-free kick forms on the full board, scope by scope (COMPAT #8-#11, #16, #17; lane K's `KScopes`).

Lean (DL14, `AF.KickLower.KScopes.ofDecl`) gives every phase product of the run a SCOPE and every scope a kick form or
none (the plain AF lowering): the default is the leaf's / primitive's form (`KickForm.formOf`), a catalytic QFT family
sets its transforms' twiddles to AF-B2r with an automatic threshold, a catalytic phase step sets its products to AF-B2r at
its `maxLeafBits` (automatic when absent), and any other set step (Ross-Selinger or a method) leaves them plain. On a full
board `adaptiveB3` leaves the run plain (the PP board is its scope). `scopes_of` is that function.

The full board's census is the scoped sum of `shave_kick`'s census over the AF sites of the run (`scoped_roots`):
  J5       Step 1 / 5 (controlled, (data, work)), Step 2 / 4 (the square+strip leaves of each macro site, unsigned), and the
           QFTs' signed twiddles by family (work, data + 1, scratch; the exponent IQFT on the coherent readout)
  hybrid   the products by root (load = Step 1, subtract = Step 2, unload = Step 5; P3 / P4 = `hybridSite`), the AF
           Cooley-Tukey transforms by family (qft1/qft5 work, qft2 data, cmp* comparator; cmpLowM is the a = -M member,
           route A, the same census), and the coherent readout's exponent IQFT (signed twiddles)
Unkicked sites keep their plain AF price (Ross-Selinger at the rest share). One gradient per run (CONSTRUCTION §1.1):
  only AF-B2u scopes   b = `full_board_primitive.divide`'s width (`price_full`'s rule), catalyst b - 3, carries b - 3
  any AF-B2r scope     Lean's `KRec.chooseB2r` over the kicked census (`shave_kick.choose_b2r`; AF-B2u scopes at m* above
                       every width), the claim the B2 share; catalyst W, carries W - 2 (Lean's layout for any B2r scope,
                       `ShaveKickBoards`: `lay.car.width = W - 2`, opened whole around each site; register kicks or not)
Q is the window rule of `shave_kick.windows`, with the windows a kick does not reach left at their plain extras.
With every scope kicked by one form this is `shave_kick.price_full` exactly (the tests hold the two equal).

Lean prints the full board's forms and thresholds (`shave_kick_full_board`), not its W or Q (`params_status`: K4's);
`check_full_document` holds the printed forms to these scopes. A tree prints the same blocks on its boards
(`TreeCell.attestKick`: `tree-j5-*` / `tree-hybrid-*`), priced here on the tree's AF law (`ShavedTreeProvider.bands`).

THE a = -M ROUTE (COMPAT #24, at `.grow`'s bar). Beside the hybrid and a catalytic `comparator` family a B route replaces
the cmpLowM member's route-A census by its own (`shave_route.scaled_member_census`: B-Y the kick-form grid leaf per node,
B-ext grow's exact multiplier plus the grid, B-pp one AND and one site kick per partial product), on the same gradient,
with its windows; Lean holds the route as a declaration (`KickDoc.attestRoute`: `shave_kick_full_board.scaled_route`).
"""
from __future__ import annotations

from collections import Counter
from fractions import Fraction
from typing import Any, Dict, Optional, Tuple

from . import shave_kick as K

SCOPES = ("product", "step1", "step2", "step4", "step5", "qftData", "qftWork", "qftScratch", "qftExponent",
          "qftComparator", "hybridSite")
FAMILY_SCOPE = {"data": "qftData", "work": "qftWork", "scratch": "qftScratch", "exponent": "qftExponent",
                "comparator": "qftComparator"}
STEP_SCOPES = ("step1", "step2", "step4", "step5")
#: The scopes of each full board (`KickDoc.fullBoardScopes`).
BOARD_SCOPES = {"j5": ("step1", "step2", "step4", "step5", "qftData", "qftWork", "qftScratch"),
                "hybrid": ("step1", "step2", "step5", "qftData", "qftWork", "qftComparator", "hybridSite")}
#: The hybrid's census slots by scope (`hybrid_census.TERM_ORDER`; Lean `afProviderK`).
HYBRID_SLOT_SCOPE = {"load": "step1", "subtract": "step2", "unload": "step5", "site3": "hybridSite",
                     "site4Low": "hybridSite", "site4High": "hybridSite", "qft1": "qftWork", "qft5": "qftWork",
                     "qft2": "qftData", "cmpWide": "qftComparator", "cmpCarry": "qftComparator", "cmpAccum": "qftComparator",
                     "cmpLow": "qftComparator", "cmpLowM": "qftComparator"}
#: The hybrid's a = -M member (`shave_route.CMP_SCALED`), the one a declared route builds.
SCALED_SLOT = "cmpLowM"
ROUTES = ("A", "B-Y", "B-ext", "B-pp")


def board_scopes(circuit: str, readout: str):
    return BOARD_SCOPES[circuit] + (("qftExponent",) if readout == "coherent" else ())


def _is_catalytic(v) -> bool:
    return isinstance(v, dict) and v.get("backend") == "catalytic"


#: COMPLETION_STATUS #27k: a kick form on the tree's HRS-PP-hybrid was refused by name until lane K's tree-hybrid kick statement
#: existed (Lean `ShaveRule.shaveTreeHybridKick`), word for word (the gate's copy: `policy_source.SHAVE_TREE_HYBRID_KICK_REFUSAL`)
#: The switch that lifts it (the gate's twin: `policy_source.SHAVE_TREE_HYBRID_KICK_OPEN`), set at DL19 (7b07dd5fb, frozen and
#: uploaded): Lean retires the rule and prints K2's certificates (`shave_ir.TREE_KICK_CERTIFICATES`; flag / cuts / driver
#: derived). The text is kept as the record.
TREE_HYBRID_KICK_OPEN = True
TREE_HYBRID_KICK_REFUSAL = ("submittedOverflow := .shave together with submittedComparator := .hrsPPHybrid and a kick form "
                            "(submittedPrimitive := .catalyticB2, a uniform or cma submittedPhaseLeaf, or a catalytic QFT family "
                            "or phase-product step) is not available on a tree in this version (R:shave-tree-hybrid-kick, "
                            "Shor.ShaveRule.shaveTreeHybridKick): no tree-hybrid kick circuit is certified yet. Remove the kick "
                            "form, or remove submittedComparator.")


#: DL18 (8af0e74e6, `HANDOVER_SUBS_CERT18`; the texts as `forshor_shave_menu_pilot` prints them on wb-frozen-DL18): the
#: kick-form full board's certificate. Certified only where a statement covers the printed configuration (K5: P-AF16 /
#: P-AF16h, the policy board's plain J5 and plain hybrid); the board's Q stays derived (its peak statements are open).
_KICK_TAIL = (", for every scope set and parameters with ScopesOK sigma p and every instance with KickSizeOK: success >= the "
              "reference's - 2 epsOf(the circuit's ledger)")
KICK_FULL_STATUS = {
    ("j5", "coherent"): ("certified: Shor.AF.j5_coherent_kick : KickCert.J5CoherentKickCorrectStmt P (K5, P-AF16; the circuit "
                         "Shor.AF.KickBoards.j5CoherentK, every policy, every QSemantics)" + _KICK_TAIL),
    ("j5", "semiclassical"): ("certified: Shor.AF.j5_semiclassical_kick : KickCert.J5SemiclassicalKickCorrectStmt P (K5, P-AF16; "
                              "the circuit Shor.AF.KickBoards.j5SemiclassicalK, every policy, every QSemantics)" + _KICK_TAIL),
    ("hybrid", "semiclassical"): ("certified: Shor.AF.hybrid_measured_kick : KickCert.HybridMeasuredKickCorrectStmt P (K5, "
                                  "P-AF16h; the circuit IR.HRSHybrid.ShaveKick.afMeasuredHybridK, every policy, odd N, the "
                                  "hybrid's model semantics)" + _KICK_TAIL),
    # no DL18 pilot cell prints the coherent hybrid in kick form: the measured text's pattern (the doc's own is held at intake)
    ("hybrid", "coherent"): ("certified: Shor.AF.hybrid_coherent_kick : KickCert.HybridCoherentKickCorrectStmt P (K5, "
                             "P-AF16h; the circuit IR.HRSHybrid.ShaveKick.afCoherentHybridK, every policy, odd N, the "
                             "hybrid's model semantics)" + _KICK_TAIL),
}
# Exact historical strings used to verify older documents. Never infer a current proof from these.
KICK_TREE_J5_STATUS = ("derived (not Lean-certified): the tree's J5 in kick form has no statement yet (lowerer "
                       "Shor.AF.KickBoards.j5TreeSemiclassicalK); the unkicked circuit's theorem does not cover it")
KICK_VARIANT_STATUS = "derived: the printed hybrid variant must match its own lowerer and pinned theorem"
KICK_PEAK = ("derived: the kick-form board's peak statements (KickCert.J5CoherentKickPeak2048Stmt, "
             "J5SemiclassicalKickPeak2048Stmt, HybridCoherentKickPeak2048Stmt, HybridMeasuredKickPeak2048Stmt) are stated, "
             "not proved")
#: ... and the kicked product (PP and tree; `KickDoc.ppKickCertificate`)
PP_KICK_CERTIFICATE = {
    "covers": ("the kicked product prodOps through the form's realisation, every policy, tree, form and parameters "
               "(LayoutFits): within pi * boundG of the exact phase product (AF-B3: equal)"),
    "peak": ("Shor.AF.pp_kick_peak : KickLower.PPKickPeakStmt bounds the product's peak by x + z + |cat| + |car| (AF-B2u, "
             "AF-B2r); the printed Q is derived"),
    "status": "certified: Shor.AF.prod_approx : KickLower.ProdApproxStmt qs"}


def kick_certificate(pp, circuit: str, readout: str) -> Dict[str, str]:
    """A local estimate cannot substitute the J5 certificate for the hybrid or its variants."""
    if circuit == "hybrid" and getattr(pp, "scaled_route", "A") != "A":
        return {"peak": "derived", "status": "derived: declaration-only scaled comparator route"}
    if circuit == "hybrid" and pp.hybrid_cuts:
        # full_circuit_check validates this exact printed configuration, including the tree promotion switch.
        status = (pp.ir_agreement or {}).get("certificate") or "derived"
        return {"peak": "derived", "status": status}
    historical = ((pp.ir_agreement or {}).get("qubitLabel") or {}).get("theorem") == "none (derived)"
    if getattr(pp, "tree", None) is not None:
        status = KICK_TREE_J5_STATUS if circuit == "j5" and historical else "derived: requires the pinned tree circuit proof"
    elif circuit == "hybrid" and getattr(pp, "hybrid_variant", "plain") != "plain":
        status = KICK_VARIANT_STATUS
    else:
        status = KICK_FULL_STATUS[(circuit, readout)]
    return {"peak": KICK_PEAK if historical else "derived: the printed scope, layout and proof must agree", "status": status}


def scopes_of(primitive=None, leaf=None, design: Optional[Dict[str, Any]] = None, *, standalone: bool,
              circuit: Optional[str] = None) -> Dict[str, Optional[Tuple[str, int]]]:
    """Lean's `KScopes.ofDecl standalone p l d`: {scope: (form, m*) or None}. `primitive` is a backend string (or the
    compiled selector), `leaf` a `phase_leaf.Leaf` (or None), `design` the flat compiled design (families -> QftChoice,
    steps -> phase backend). m* 0 is AUTO. When `circuit` is given, enforces `check_hybrid_step4`."""
    if circuit is not None:
        check_hybrid_step4(circuit, design)
    backend = primitive.get("backend") if isinstance(primitive, dict) else primitive
    form = getattr(leaf, "form", None)
    kbits = getattr(leaf, "max_leaf_bits", None)
    dflt = K.form_of(backend, form, kbits) if (backend or form in ("uniform", "cma")) else None
    if dflt is not None and dflt[0] == "b3" and not standalone:
        dflt = None
    design = design or {}
    out = {}
    for s in SCOPES:
        if s in STEP_SCOPES and s in design:
            v = design[s]
            if _is_catalytic(v):
                out[s] = ("b2r", int(v.get("max_leaf_bits") or 0))
            elif v is None:
                out[s] = dflt
            else:
                out[s] = None                      # Ross-Selinger or a method: the plain AF lowering
        elif s.startswith("qft"):
            fam = next((f for f, sc in FAMILY_SCOPE.items() if sc == s), None)
            v = design.get(fam) if fam else None
            out[s] = ("b2r", 0) if _is_catalytic(v) else dflt
        else:
            out[s] = dflt
    return out


def any_kicked(scopes, circuit: str, readout: str) -> bool:
    return any(scopes.get(s) for s in board_scopes(circuit, readout))


# ---------------------------------------------------------------------------------------------- the run's AF sites by scope

def scoped_roots(pp, circuit: str, readout: str, *, bands=None) -> Tuple[Counter, Dict[str, Any]]:
    """(Counter of (scope, kind, a, b, signed, controlled) -> calls over the run, the run's plain parts:
    `ownBase`, `ownRotations`, `rsExtra` (the feed-forward or gradient rotations), `baseRegisters`)."""
    from . import shave_provider as sp
    fa = pp.fa
    core = fa.core(fa.HERO_N)
    w = dict(core.widths)
    dW, wW, sW, xW = w["yW"], w["workW"], w["scratchW"], w["xW"]
    roots: Counter = Counter()
    if circuit == "j5":
        step_of = {("cphase_product", dW + 1, wW + 1): "step1", ("cphase_product", dW + 2, wW + 1): "step5",
                   ("phase_product", wW + 1, dW + 2): "step2", ("phase_product", wW + 1, sW + 1): "step4"}
        qft_of = {wW: "qftWork", dW + 1: "qftData", sW: "qftScratch", xW: "qftExponent"}
        for site, k in core.raw_sites:
            name = site[0][len("balanced_"):] if site[0].startswith("balanced_") else site[0]
            if name == "qft":
                if readout == "semiclassical" and int(site[1]) == xW and k == 1:
                    continue
                scope = qft_of[int(site[1])]
                tw: Counter = Counter()
                fa._qft_twiddles(site[1], k, tw)
                for (_n, x, z), m in tw.items():
                    roots[(scope, "qft", int(x), int(z), True, False)] += m
                continue
            scope = step_of[(name, int(site[1]), int(site[2]))]
            for sub, m in pp.expand_sites(((site, 1),), core.balanced_doc, core.widths):
                roots[(scope, "site", int(sub[1]), int(sub[2]), False, sub[0] == "af_cphase_product")] += k * m
        own = pp.f.cc.split(pp.f.attrs.evolve(core, policy=pp.lp, convention=pp.spec, raw_sites=()))
        full = pp.coherent(0.01)
        plain = {"ownBase": int(own.base), "ownRotations": int(own.rot),
                 "rsExtra": xW - 1 if readout == "semiclassical" else 0,
                 "baseRegisters": full["peak_base_registers"] - (xW - 1 if readout == "semiclassical" else 0)}
        return roots, plain
    from . import hybrid_census as hc
    # #17h: the provider already checked the merged cut ledger and counted the flag/borrowed skeleton.
    # Reuse the census (not the unkicked synthesis price). A classic or leading-bit plan has no middleK.
    cut_run = pp.hybrid(0.01, readout) if pp.hybrid_cuts else None
    if cut_run:
        hcore, rows = cut_run["core"], cut_run["census"]
    else:
        hcore = sp.hybrid_core(pp, dW, wW)
        rows = hcore["rows"]
    own_base = xW * (hcore["toffoliT"] + hcore["gradientT"])
    own_rotations = xW * hcore["gradientRotations"]
    direct_rotations = Counter()
    scaled = []
    for r in rows:
        t, a, b, k = r["template"], int(r["xw"]), int(r["zw"]), xW * int(r["perRound"])
        scope = HYBRID_SLOT_SCOPE[r["slot"]]
        if t in sp.HYBRID_PRODUCTS:
            # P3 and P4 share a kick scope but only P4 belongs to the Step 4 synthesis override.
            kind = "site4" if r["slot"] in ("site4Low", "site4High") else "site"
            roots[(scope, kind, a - 1, b - 1, False, t == "cphase_product")] += k
        elif t in sp.HYBRID_TRANSFORMS or t == "approx_qft":
            # the a = -M member (`ctm`) apart, so that a declared B route can replace it (`price_scoped`)
            kind = "ctm" if r["slot"] == SCALED_SLOT else "ct"
            if kind == "ctm":
                scaled = scaled + [(a, k)]
            elif bands and r["family"] in bands and "includedInCutLedger" not in bands[r["family"]]:
                # A family band is disjoint from every declared cut. LowM above is always exact.
                r = dict(r, template="approx_qft", t=bands[r["family"]]["cut"])
            for lo, hi, m in sp.hybrid_twiddles(r):
                roots[(scope, kind, lo, hi, False, False)] += k * m
        elif t in ("leading_qft", "classic_qft"):
            own_base += k * r["TBase"]
            own_rotations += k * r["rotations"]
            direct_rotations[r["family"]] += k * r["rotations"]
        else:
            raise ValueError(f"R:shave-design: unknown kick-form hybrid template {t!r}")
    if readout == "coherent":
        tw: Counter = Counter()
        fa._qft_twiddles(xW, 1, tw)
        for (_n, x, z), m in tw.items():
            if bands and "exponent" in bands:
                cap = bands["exponent"]["cut"] + 1  # signed halves include one extension bit each
                x, z = min(x, cap), min(z, cap)
            roots[("qftExponent", "qft", int(x), int(z), True, False)] += m
    plain = {"ownBase": own_base, "ownRotations": own_rotations,
             "rsExtra": xW - 1 if readout == "semiclassical" else 0,
             "baseRegisters": hc.coherent_base(xW, dW, wW) if readout == "coherent" else hc.measured_base(dW, wW),
             "scaledMember": scaled}
    if cut_run:
        plain["cutLedger"] = cut_run["cutLedger"]
        plain["gradientT"] = xW * hcore["gradientT"]
        plain["directRotations"] = direct_rotations
    return roots, plain


def _plain_cost(pp, kind, a, b, signed, ctrl) -> Tuple[int, int]:
    """(Lean-literal T base, rotations) of one plain AF call."""
    from . import shave_law
    c = shave_law.call_child(a, b, signed, signed, pp.bands, pp.cfg, ctrl)
    base, rot, _ = shave_law.base_and_rotations(c, pp.currency)
    return int(base), int(rot)


def _scoped_census(pp, roots, scopes, mstar_auto: int):
    acc, win = Counter(), {"ctrl_kick": False, "qft_kick": False, "any": False}
    for (scope, kind, a, b, signed, ctrl), k in roots.items():
        f = scopes.get(scope)
        if not f:
            continue
        ms = K.INF if f[0] == "b2u" else (f[1] or mstar_auto)
        c = K.census(a, b, signed, signed, pp.bands, ms, ctrl)
        for key, v in c.items():
            acc[key] += k * v
        if c["SITE"] or K.regs_of(c):
            win["any"] = True
            win["ctrl_kick"] |= ctrl
            win["qft_kick"] |= kind == "qft"
    return acc, win


def _windows(circuit, readout, carries, win, qft_present):
    w = {}
    if win["any"]:
        w["kick (carries)"] = carries
    if win["ctrl_kick"]:
        t = 0 if circuit == "j5" else 1
        w["controlled site (t + carries)" if t else "controlled site (scratch[0]-hosted t; carries)"] = t + carries
    if qft_present:
        w["QFT twiddle (2 extension bits" + (" + carries)" if win["qft_kick"] else ")")] = 2 + (carries if win["qft_kick"] else 0)
    if circuit == "j5":
        w["Step 3"] = 3
    if not w:
        w["plain"] = 0
    return w


def check_hybrid_step4(circuit: str, design: Optional[Dict[str, Any]]) -> None:
    """Refuse an explicit catalytic `step4` on the HRS-PP-hybrid: the hybrid replaces J5's scratch-comparator Step 4
    product (`BOARD_SCOPES['hybrid']` has no `step4` scope), so catalytic `step4` is invalid on `'hybrid'`. Raises
    ValueError (`R:shave-hybrid`)."""
    if circuit == "hybrid" and _is_catalytic((design or {}).get("step4")):
        from .shave_provider import refuse
        refuse("R:shave-hybrid", "a catalytic step4 names the scratch comparator's product, which the HRS-PP-hybrid "
                                 "removes (BOARD_SCOPES['hybrid'] has no step4 scope)")


def check_route(route: str, circuit: str, scopes, design: Optional[Dict[str, Any]] = None) -> None:
    """COMPAT #24: a B route is priced beside the hybrid and a catalytic `comparator` family
    (ForShor@183ae1ce:ForShor/Extensions/HRSHybrid/AFKickRouteDoc.lean:91); route A always. Also enforces
    `check_hybrid_step4`. Raises ValueError (`R:shave-hybrid`)."""
    from .shave_provider import refuse
    check_hybrid_step4(circuit, design)
    if route not in ROUTES:
        refuse("R:shave-hybrid", f"route {route!r} for the a = -M member is not one of {list(ROUTES)}")
    if route == "A":
        return
    if circuit != "hybrid":
        refuse("R:shave-hybrid", f"route {route} builds the HRS-PP-hybrid's a = -M member; this row prices J5")
    if not _is_catalytic((design or {}).get("comparator")) or not scopes.get("qftComparator"):
        refuse("R:shave-hybrid", f"route {route} builds the a = -M member under a catalytic comparator family, and the "
                                 "design has none (ForShor@183ae1ce:ForShor/Extensions/HRSHybrid/AFKickRouteDoc.lean:91)")


def _member_census(pp, scaled, route: str, ms: int):
    """(kick census, exact ANDs, windows) of the declared route's a = -M members (`shave_route.scaled_member_census`),
    times their calls."""
    from . import shave_route
    acc, ands, win = Counter(), 0, {}
    for n, k in scaled:
        c, a, w = shave_route.scaled_member_census(n, route, pp.bands, ms)
        for key, v in c.items():
            acc[key] += k * v
        ands += k * a
        win.update(w)
    return acc, ands, win


#: M1 #18 (mixed): the certificate of J5 + the approximate-QFT driver in kick form (Lean DL19 `shaveDriverDoc`:
#: `AFSym.Driver.kickCertificate`, derived; no theorem composes the driver core `j5AqftCoreRK` with the kick forms)
DRIVER_KICK_STATUS = ("derived (not Lean-certified): J5 with the approximate-QFT driver in kick form (Hybrid.J5Aqft.j5AqftCoreRK): "
                      "no theorem composes the driver core with the kick forms yet")
DRIVER_KICK_PEAK = ("derived: no named theorem bounds the peak of the driver core in kick form (the mixed run); "
                    "Hybrid.J5Aqft.j5AqftR_peakA covers the unkicked driver core only")


#: Lane D4's full-run peak theorems for J5 + the driver in kick form (`lanes/D4/run20/D4_run20.patch`, `Hybrid.J5Aqft`): for an
#: admissible 2048-bit policy, one-qubit negation, EVERY scope in one non-B3 form f (`hσ : ∀ s, σ s = some f`) and
#: 4 <= W <= 64 (workspace and `Fits` on the Lean side), with C = catW f W, R = carW f W (`ShaveKickCert.catW` / `carW`):
#:   measured   peak <= 8796 + C + max 3 (2 + R); <= 8796 + C + max 3 R when every role is approximated; = the first when
#:              dataCarry stays exact
#:   coherent   peak = referenceXWidth + 8795 + C + max 3 (2 + R) for every fitting driver (the exponent IQFT attains 2 + R)
#: Not in a pinned build, and Lean prints no numeric W for the mixed run, so no label rests on them yet: the table of
#: printed names below is empty and the Q stays derived. `driver_peak_eligibility` records which one would cover the
#: priced run and its right-hand side at the run's own census (never at an assumed W).
D4_PEAKS = {"semiclassical": "Hybrid.J5Aqft.j5AqftK_semiclassical_peak2048",
            "coherent": "Hybrid.J5Aqft.j5AqftK_coherent_peak2048"}
#: the D4 theorems a pinned ForShor build prints on the mixed label (empty: none yet)
DRIVER_KICK_PEAK_PRINTED: Dict[str, str] = {}
ALL_ROLES = ("work", "dataCarry", "scratch")


#: B20fit (lane B, `lanes/B/dl20/laneB_B20fit_onG20.patch`, `treeShaveDriverDoc`): the tree's J5 + the driver in kick form
#: (T-20jk, `Hybrid.J5Aqft.j5AqftTreeCoreRK`) names lanes D1tree / D2tree / D4tree's measured error estimate where D4tree's
#: applicability test holds (`TreeMenu.Eligible`: semiclassical readout, reference multiplier, no banded family, a driver
#: passing R:aqft-parameter, one non-B3 kick form on every scope), `derived` otherwise. It is an error estimate, not a peak:
#: the Q stays derived either way.
TREE_DRIVER_KICK_MEASURED = "Hybrid.J5Aqft.KickCert.j5AqftTreeK_measured"
TREE_DRIVER_MEASURED_BRIDGE = "Hybrid.J5Aqft.KickCert.TreeMenu.measured"


#: The tree mixed run's kick lowerer (B20fit, `treeShaveDriverDoc`): the driver core in kick form through the tree lowerer.
#: A print naming another lowerer (the plain tree J5 kick core, the policy board's `j5AqftCoreRK`, the unkicked
#: `j5AqftTreeCoreR`, or the banded `…RKB` on an unbanded run) is stale and is refused
TREE_DRIVER_KICK_LOWERER = "Hybrid.J5Aqft.j5AqftTreeCoreRK"
#: The policy board's mixed run (DL19 `shaveDriverDoc`; lane D4 `HANDOVER_D4_PolicyFit.md`): `j5AqftCoreRK` with the driver's
#: roles only, `j5AqftCoreRKB` (`BandMerge.kicked_core`) when a banded family is replaced too. G20 summarises PP-19bk as
#: `…RK` while its band record and `kick_ir` build `…RKB`: the printed name must be the construction priced.
DRIVER_KICK_LOWERER = "Hybrid.J5Aqft.j5AqftCoreRK"
DRIVER_BAND_KICK_LOWERER = "Hybrid.J5Aqft.j5AqftCoreRKB"


def mixed_lowerer(*, tree: bool, banded: bool) -> str:
    """The lowerer a mixed run's printed kick block must name (`shave_kick_full_board.lowerer`, its first word)."""
    return (TREE_DRIVER_KICK_LOWERER if tree else DRIVER_KICK_LOWERER) + ("B" if banded else "")


def check_mixed_lowerer(printed: Optional[Dict[str, Any]], *, tree: bool, banded: bool) -> None:
    """Raises ValueError (`R:shave-ir`) unless the printed kick block names the mixed construction priced."""
    want = mixed_lowerer(tree=tree, banded=banded)
    low = str((printed or {}).get("lowerer", ""))
    if low.split(" ", 1)[0] != want:
        raise ValueError(f"R:shave-ir: the printed kick lowerer {low[:90]!r} is not the construction priced, {want!r}: "
                         "a stale or mismatched print")
#: `Hybrid.J5Aqft.KickCert.TreePilot.t20jk_peak` (lane D4tree, `T20JK_PEAK.md`, module sha256 `d2989842…`): live set
#: restored and peak = 8792 + 2 W on `j5AqftTreeSemiclassicalK pilotP pilotT uniformScopes p scratch40` for every
#: 4 <= W <= 64 and any g, where pilotP / pilotT are `TreePolicySubmission.policy` of the build checked: the SHIPPED tree.
#: Its subject is that tree, so a print of another tree that names it inherits a substitution: the subject is held here by
#: the tree's canonical digest (`ShavedTreeProvider.canonical_digest` of `dl10_tree_template_j5_semiclassical.json`).
T20JK_PEAK = "Hybrid.J5Aqft.KickCert.TreePilot.t20jk_peak"
T20JK_SUBJECT_DIGEST = "7e779dc42856e8d37a66a781063dad8c53c80f485e679d0ff32f299c884ea90f"
T20JK_PRINTED_PEAK = "Hybrid.J5Aqft.KickCert.TreeMenu.t20jk_printed_peak"


#: D4tree `HANDOVER_RESOLVED_GUARD.md` (`B20fit_resolved_guard.patch`, sha256 `d94e5eb8…`):
#: `Hybrid.J5Aqft.KickCert.TreeMenu.t20jk_covered_peak c hc inst hN p hw` holds for ANY resolved TreeCell `c` passing the
#: executable guard `t20jkCovered` (`Submission/ShaveJ5AqftTreeLabelGuard.lean`): `.shave`, semiclassical, scratch
#: comparator, the Ross-Selinger primitive with the uniform leaf, the reference full run with no override, the ACTUAL
#: `c.policy.policy.negation = .oneQubit`, the driver exactly `{ scratch := .directCT 40 }`, no approximate-CT cut; and the
#: printer's `t20jkPeakAllowed`: TreeMenu.Eligible, 4 <= W <= 64, q = 8792 + 2 W and the label's Q = q. Its subject is the
#: resolved cell's own tree (no policy identity). The old pilot name stays shipped-tree only (`T20JK_SUBJECT_DIGEST`).
T20JK_COVERED_PEAK = "Hybrid.J5Aqft.KickCert.TreeMenu.t20jk_covered_peak"
T20JK_PEAK_SUBJECTS = {T20JK_PEAK: "the shipped tree (TreePolicySubmission.policy, by digest)",
                       T20JK_COVERED_PEAK: "the resolved cell's own tree (the bound raw record)"}


def raw_negation_bit(raw: Any) -> Optional[bool]:
    """The tree record's `scratch_negation` read strictly (D4tree `FROM_D4TREE_NEGATION.md`): exactly `False` is `.oneQubit`,
    exactly `True` is `.scratch`; absent, null, 0 / 1, a string or a non-object record is None (not established). Never read
    from a canonicalised provider (its digest omits the bit), the label, the charge or the kick Q."""
    if not isinstance(raw, dict) or "scratch_negation" not in raw:
        return None
    bit = raw["scratch_negation"]
    return bit if type(bit) is bool else None


def one_qubit_negation(document_raw: Any, provider_raw: Any) -> Optional[bool]:
    """Whether the actual one-qubit negation is established for a tree mixed-run citation: the printed document's bit and
    the bound record's bit both exactly `False` (the ordinary verifier passes one raw object to both). True when both are
    False; False when both are established and either is True or they disagree; None when either is not established."""
    d, p = raw_negation_bit(document_raw), raw_negation_bit(provider_raw)
    if d is None or p is None:
        return None
    return d is False and p is False


def t20jk_peak_coverage(pp, readout: str, scopes, driver_rows, block: Dict[str, Any], *, theorem: str = T20JK_PEAK,
                        banded: bool = False, design=None, fallback=None, leaf_uniform: Optional[bool] = None,
                        negation_one_qubit: Optional[bool] = None, eligible: Optional[bool] = None,
                        label_q: Optional[Tuple[Any, ...]] = None) -> Dict[str, Any]:
    """Whether the cited tree mixed-run peak covers this priced run, guard by guard, dispatched by the cited name: every
    guard of `t20jkCovered` / `t20jkPeakAllowed` the price can establish from the bound record, the source's declarations
    and its own figures, and for the pilot name its subject, the shipped tree. A guard passed as None (not established) is
    not covered. The verified print bridge applies only to the resolved name, never the old fixed-tree pilot."""
    from .shave_provider import pinned_theorems
    W = int((block.get("params") or {}).get("W") or 0)
    roles = sorted((r["role"], r["choice"], int(r["parameter"])) for r in driver_rows)
    hyps: Dict[str, bool] = {}
    if theorem == T20JK_PEAK:
        hyps["the shipped tree (the pilot theorem's subject, TreePolicySubmission.policy)"] = \
            getattr(pp, "canonical_digest", None) == T20JK_SUBJECT_DIGEST
    elif theorem != T20JK_COVERED_PEAK:
        hyps[f"a tree mixed-run peak this route knows ({theorem!r} is not one)"] = False
    hyps.update({
        "the actual one-qubit negation (raw.scratch_negation exactly false, printed and bound)": negation_one_qubit is True,
        "semiclassical readout": readout == "semiclassical",
        "the Ross-Selinger primitive with the uniform leaf (the source's declarations)": leaf_uniform is True,
        "AF-B2u on every scope (KScopes.ofDecl)": all((scopes.get(s) or ("",))[0] == "b2u" for s in SCOPES),
        "the reference full run (no banded family, no family or synthesis override)": not banded and not design
        and not fallback,
        "the driver exactly scratch directCT 40 (work and dataCarry exact)": roles == [("scratch", "directCT", 40)],
        "TreeMenu.Eligible (the measured-error eligibility)": eligible is True,
        "4 <= W <= 64": 4 <= W <= 64,
        "the price's Q = 8792 + 2 W": block.get("qubits") == 8792 + 2 * W,
        "the label's Q (qubits, lean_qubits) = the price's": label_q == (block.get("qubits"), block.get("qubits"))})
    ok = all(hyps.values())
    pinned = theorem == T20JK_COVERED_PEAK and {theorem, T20JK_PRINTED_PEAK} <= pinned_theorems()
    return {"theorem": theorem, "subject": T20JK_PEAK_SUBJECTS.get(theorem), "covered": ok, "hypotheses": hyps, "W": W,
            "rhs": 8792 + 2 * W, "why": [k for k, v in hyps.items() if not v],
            "pinned": T20JK_PRINTED_PEAK if pinned else None,
            "leanSide": "inst, Is2048Bit N, the gradient offset: in Lean; JSON parsing and the choice of W: the price's"}


def tree_driver_kick_eligibility(readout: str, scopes, *, banded: bool = False,
                                 multiplier: str = "reference") -> Dict[str, Any]:
    """Lean's `TreeMenu.Eligible` (B20fit's `treeShaveDriverDoc`, `eligible`) at the priced scopes: which certificate the
    tree's J5 + driver kick document may name (`TREE_DRIVER_KICK_MEASURED`, or `derived`) and whether a pinned build
    proves it. R:aqft-parameter is the driver price's own check."""
    from .shave_provider import pinned_theorems
    forms = {scopes.get(s) for s in SCOPES}
    f = next(iter(forms)) if len(forms) == 1 else None
    hyps = {"semiclassical readout": readout == "semiclassical", "no banded family": not banded,
            "reference multiplier": multiplier == "reference",
            "one non-B3 kick form on every scope (m* included)": f is not None and f[0] != "b3"}
    ok = all(hyps.values())
    pinned = ok and {TREE_DRIVER_KICK_MEASURED, TREE_DRIVER_MEASURED_BRIDGE} <= pinned_theorems()
    return {"certificate": TREE_DRIVER_KICK_MEASURED if ok else None, "eligible": ok, "hypotheses": hyps,
            "pinned": TREE_DRIVER_MEASURED_BRIDGE if pinned else None,
            "kind": "error estimate (not a peak)"}


def _lean_cat_car(form: Tuple[str, int], W: int) -> Tuple[int, int]:
    """`ShaveKickCert.catW` / `carW`: AF-B2u W - 3 / W - 3; AF-B2r W / W - 2 (the layout's carries, register kicks or not)."""
    return (W - 3, W - 3) if form[0] == "b2u" else (W, W - 2)


def driver_peak_eligibility(pp, readout: str, scopes, roles, params: Dict[str, Any], base_registers: int,
                            priced_q: int, banded=()) -> Dict[str, Any]:
    """Which of lane D4's mixed-run peak theorems covers this priced run, and its right-hand side at the run's own W (from
    the census, `price_scoped`): `eligible` with the theorem, `exact` or `upper`, the RHS and whether the priced Q is it;
    or the failed hypotheses. The status this sets is never a certification (`DRIVER_KICK_PEAK_PRINTED` is empty)."""
    forms = {scopes.get(s) for s in SCOPES}
    f = next(iter(forms)) if len(forms) == 1 else None
    W = params.get("W")
    hyps = {"policyBoard": getattr(pp, "tree", None) is None, "n2048": getattr(pp, "n", 2048) == 2048,
            "oneForm (every scope, one form, m* included)": f is not None, "notB3": f is not None and f[0] != "b3",
            "4 <= W <= 64": W is not None and 4 <= int(W) <= 64,
            "no banded family (D4's runs replace the driver's roles only)": not banded}
    out: Dict[str, Any] = {"theorem": D4_PEAKS[readout], "hypotheses": hyps,
                           "leanSide": "admissible policy, one-qubit negation (`.shave` canonicalises the negation), "
                                       "workspace and Fits: discharged in Lean"}
    if not all(hyps.values()):
        out.update(eligible=False, why=sorted(k for k, v in hyps.items() if not v))
        return out
    C, R = _lean_cat_car(f, int(W))
    if readout == "coherent":
        kind, window, base_lean = "exact", max(3, 2 + R), int(dict(pp.fa.core(pp.fa.HERO_N).widths)["xW"]) + 8795
    else:
        all_approx = set(roles) == set(ALL_ROLES)
        kind = "exact" if "dataCarry" not in roles else "upper"
        window, base_lean = (max(3, R) if all_approx else max(3, 2 + R)), 8796
    rhs = base_lean + C + window
    agrees = priced_q == rhs if kind == "exact" else priced_q <= rhs
    out.update(eligible=True, kind=kind, form=f[0], W=int(W), C=C, R=R, rhs=rhs, baseLean=base_lean,
               basePriced=int(base_registers), agrees=bool(agrees and base_lean == int(base_registers)),
               printed=DRIVER_KICK_PEAK_PRINTED.get(D4_PEAKS[readout]))
    return out


def _whole_transform_sites(pp, w: int, calls: int) -> int:
    tw: Counter = Counter()
    pp.fa._qft_twiddles(w, calls, tw)
    return sum(m * K.census(int(x), int(z), True, True, pp.bands, K.INF, False)["SITE"] for (_n, x, z), m in tw.items())


def _driver_part(pp, readout: str, roots: Counter, driver: Optional[Dict[str, Any]], band: Optional[Dict[str, Any]] = None):
    """M1 #18 (Lean `Hybrid.J5Aqft.j5LowerRK`; with bands `driverBandDocK` / `j5AqftCoreRKB`): an approximated role's QFT
    sites are the driver's circuit, and an approximate Ross-Selinger family's are its banded AF QFT (`shave_qft_band`, the
    same `bands_of` the band's own price reads); neither is kicked. Returns (the roots without the replaced families,
    {scope: role or band}, the replacements' Lean-literal base and rotations at all their calls, the per-family record).
    Each replaced family is removed exactly once: the removed kick sites are the exact family's whole transform (its
    twiddles at all its calls), its replacement is added once per call, and a family both roles and a band name is refused
    (Lean's `aqftNotStacked`)."""
    from . import shave_aqft_driver as sad
    rows = list((driver or {}).get("rows") or [])
    replaced = {sad.WINDOW[r["role"]]: ("driver", r) for r in rows}
    if len(replaced) != len(rows):
        raise ValueError("R:shave-aqft: two driver roles name one QFT family")
    for fam, b in (band or {}).items():
        scope = FAMILY_SCOPE[fam]
        if scope in replaced:
            raise ValueError(f"R:shave-aqft: QFT family {fam!r} is banded and built by the driver's role: the same transforms "
                             f"twice (Lean's OptIn.aqftNotStacked)")
        if len(b["entries"]) != 1:
            raise ValueError(f"R:shave-design: the banded family {fam!r} holds {len(b['entries'])} J5 transforms")
        replaced[scope] = ("band", {"family": fam, **b})
    removed_sites: Counter = Counter()
    for key, k in roots.items():
        if key[0] in replaced:
            if key[1] != "qft":
                raise AssertionError(f"the replaced family {key[0]} holds a non-QFT site {key!r}")
            removed_sites[key[0]] += k * K.census(key[2], key[3], key[4], key[4], pp.bands, K.INF, key[5])["SITE"]
    base = rot = 0
    rec = []
    for scope, (kind, r) in replaced.items():
        if kind == "driver":
            w, calls = r["width"], r["calls"]
            cost = sad.role_site_cost(pp, r)
            s_base, s_rot, _ = cost["siteCost"]
            entry = {"replacedBy": "driver", "role": r["role"], "family": r["family"], "choice": r["choice"],
                     ("m" if r["choice"] == "classic" else "t"): r["parameter"], "template": cost["template"],
                     "window": sad.SITE_WINDOW[r["choice"]]}
        else:
            x = r["entries"][0]
            w, calls = x["width"], x["calls"]
            s_base, s_rot, _ = x["truncCost"]
            entry = {"replacedBy": "band", "family": r["family"], "maxError": r["maxError"], "cut": r["cut"],
                     "allowance": str(r["allowance"]), "template": "shave_qft_band_ext", "window": 2}
        whole = _whole_transform_sites(pp, w, calls)
        if removed_sites[scope] != whole or whole == 0:
            raise AssertionError(f"the {entry['replacedBy']}'s {entry['family']} family is not removed exactly once from the "
                                 f"kick census ({removed_sites[scope]} kick sites removed, the transform holds {whole})")
        base += calls * int(s_base)
        rot += calls * int(s_rot)
        rec.append({**entry, "scope": scope, "width": w, "calls": calls, "removedKickSites": int(whole),
                    "TBase": int(s_base), "rotations": int(s_rot)})
    kept = Counter({key: k for key, k in roots.items() if key[0] not in replaced})
    return kept, replaced, base, rot, rec


def price_scoped(pp, circuit: str, readout: str, scopes: Dict[str, Optional[Tuple[str, int]]], *,
                 delta_key: str = K.SHAVE_DELTA, route: str = "A", driver: Optional[Dict[str, Any]] = None,
                 band: Optional[Dict[str, Any]] = None, cut_design=None) -> Dict[str, Any]:
    """The full board's AF row with the kick scopes `scopes` (`scopes_of`) and the a = -M route `route` (`check_route`
    first): T (Lean-literal; a B-ext multiplier's exact ANDs in the contract currency, 4 T each), Q (board), the gradient
    and the census. Derived (K5 pending).

    `driver` (M1 #18, J5 only): `{"rows": shave_aqft_driver.rows(...), "allowance": its ledger}`. The approximated roles'
    families leave the kick census and are the driver's circuit (`_driver_part`); the allowance is claimed before the
    B2 share (`full_board_primitive.divide`); every other line (W / g / m*, carries, windows) is this function's own.
    `band` (with the driver): `shave_qft_band.bands_of(...)`, the approximate families' bands; they leave the kick census the
    same way, their banded transforms enter once, and their allowances are claimed with the driver's."""
    from . import full_board_primitive as fbp
    from .mapping import DELTA_VALUES
    K.check_delta(delta_key)
    kicked = {s: scopes.get(s) for s in board_scopes(circuit, readout) if scopes.get(s)}
    if not kicked:
        raise ValueError("no scope of this board is kicked")
    if any(f[0] == "b3" for f in kicked.values()):
        K.refuse("R:shave-primitive", "adaptiveB3 kicks no full-board scope (Lean `KScopes.ofDecl false`): the full run is the plain lowering")
    bands = (cut_design or {}).get("bands", {})
    roots, plain = scoped_roots(pp, circuit, readout, bands=bands)
    drv = None
    if band and driver is None:
        raise ValueError("R:shave-design: a kick form beside a Ross-Selinger approximate QFT family is priced beside the "
                         "approximate-QFT driver only (an open composition cell without it)")
    if driver is not None:
        if circuit != "j5" or route != "A":
            raise ValueError("R:shave-aqft: the approximate-QFT driver beside a kick form is J5's (the hybrid's driver is its cuts)")
        roots, replaced, d_base, d_rot, d_rec = _driver_part(pp, readout, roots, driver, band)
        kicked = {s: f for s, f in kicked.items() if s not in replaced}
        if not kicked:
            raise ValueError("no scope of this board is kicked beside the driver")
        claimed = Fraction(driver["allowance"]) + sum((b["allowance"] for b in (band or {}).values()), Fraction(0))
        drv = {"base": d_base, "rot": d_rot, "roles": d_rec, "claimed": claimed, "banded": sorted(band or {})}
    scaled = plain.get("scaledMember") or []
    if route != "A":
        if "qftComparator" not in kicked:
            raise ValueError("R:shave-hybrid: a B route is priced beside a kicked comparator family only")
        roots = Counter({key: k for key, k in roots.items() if key[1] != "ctm"})
    else:
        scaled = []
    member_cache = {}

    def member(ms):
        if ms not in member_cache:
            member_cache[ms] = _member_census(pp, scaled, route, ms) if scaled else (Counter(), 0, {})
        return member_cache[ms]

    def with_member(census, ms):
        c, win = census
        m = member(ms)[0]
        if not m:
            return c, win
        c = Counter(c)
        for key, v in m.items():
            c[key] += v
        win = dict(win, any=True, ctrl_kick=win["ctrl_kick"] or bool(m.get("AND")))
        return c, win
    base_plain, R_rs = plain["ownBase"], plain["ownRotations"] + plain["rsExtra"]
    if drv is not None:
        base_plain, R_rs = base_plain + drv["base"], R_rs + drv["rot"]          # the driver's circuit, once per call
    counts = Counter(plain.get("directRotations"))
    family = {scope: name for name, scope in FAMILY_SCOPE.items()}
    for (scope, kind, a, b, signed, ctrl), k in roots.items():
        if scope in kicked:
            continue
        tb, tr = _plain_cost(pp, kind, a, b, signed, ctrl)
        base_plain, R_rs = base_plain + k * tb, R_rs + k * tr
        if cut_design:
            site = "step4" if kind == "site4" else family.get(scope, scope)
            counts[site] += k * tr
    delta = DELTA_VALUES[delta_key]
    c_u, win_u = with_member(_scoped_census(pp, roots, {s: ("b2u", K.INF) for s in kicked}, K.INF), K.INF)
    # lane Bpy (M1 #18): the J5 driver's ledger; CutsPrice (#17h): the hybrid's cut ledger, carved once (never both: the
    # driver beside the hybrid is its cuts)
    ledger = plain.get("cutLedger")
    family_claim = Fraction(0)
    if drv is not None:
        claimed = drv["claimed"]
    else:
        claimed = Fraction(ledger["total"]) if ledger else Fraction(0)
        family_claim = sum((Fraction(b["allowance"]) for b in bands.values()), Fraction(0))
        # CutsPrice WorkBand: a folded family already contributes its Lean bound through cutAllowanceW(effective);
        # top it up to the declared ceiling (the unused slack only), never a second full charge
        included = sum((Fraction(b.get("includedInCutLedger", 0)) for b in bands.values()), Fraction(0))
        claimed += family_claim - included
    dv = fbp.divide(delta, sites=c_u["SITE"], rs_rotations=R_rs, claimed=claimed, b_f=0)
    share, prep, rate = dv["b2Share"], dv["prep"], dv["rate"]
    qft_present = circuit == "j5" or readout == "coherent"
    out = {"schema": "forshor.shave-kick-price/v1", "board": "full", "circuit": circuit, "readout": readout,
           "delta": delta_key, "rule": K.RULE + "+scoped", "qubitConvention": "board", "qubitsStatus": "derived",
           "tCurrency": "lean-literal", "scopes": {s: {"form": f[0], "mstar": ("auto" if f[0] == "b2r" and not f[1] else
                                                                          None if f[0] == "b2u" else f[1])}
                                                 for s, f in sorted(kicked.items())},
           "rsRotations": int(R_rs), "rsRate": rate, "plainBase": int(base_plain), "baseRegisters": plain["baseRegisters"],
           "transient": dict(K.TRANSIENT_HOST[circuit]),
           "certificate": kick_certificate(pp, circuit, readout)}
    xW = dict(pp.fa.core(pp.fa.HERO_N).widths)["xW"]
    out["exponent"] = {"exponentBits": xW, "registerWidth": xW if readout == "coherent" else 1}
    if all(f[0] == "b2u" for f in kicked.values()):
        c, win, b = c_u, win_u, dv["b2"]
        ms = K.INF
        T = base_plain + 4 * (c["TOF"] + 2 * c["AND"]) + c["SITE"] * K.site_T(b) + R_rs * rate + dv["prepT"]
        cat, car = b - 3, b - 3
        # runLayout sees the whole declaration even when only B2u scopes reach this board's census.
        if ledger and any(f and f[0] == "b2r" for f in scopes.values()):
            cat, car = b, K.B2R_CARRIES(b)
        params = {"form": "AF-B2u", "b": b, "W": b, "g": 0, "mstar": None, "prepT": dv["prepT"]}
    else:
        cache = {}

        def cen(ms):
            # m* is the AUTO threshold of the b2r scopes at (W, g); declared ones keep theirs
            if ms not in cache:
                cache[ms] = with_member(_scoped_census(pp, roots, kicked, ms), ms)
            return cache[ms][0]

        chosen = K.choose_b2r(cen, None, share)
        if chosen is None:
            K.refuse("R:shave-leaf", "no gradient width W and guard slack g fit the B2 share")
        W, g, ms = chosen
        c, win = cache[ms]
        pT = K._prep_upper(W, prep)
        T = base_plain + 4 * (c["TOF"] + 2 * c["AND"]) + K.phase_T_b2r(c, W, g) + R_rs * rate + pT
        # audit/b2r-carries (2026-12-14): the layout's carries are W - 2 for any B2r scope, independent of the register
        # census (`KickLower` zero-extends all of `lay.car` around each site); W - 3 undercounted by one with no register kick
        # (a declared threshold above every width, e.g. 8,192: K2's exact peak 8,892 / 12,984)
        cat, car = W, K.B2R_CARRIES(W)
        params = {"form": "AF-B2r" if all(f[0] == "b2r" for f in kicked.values()) else "AF-B2u + AF-B2r",
                  "b": None, "W": W, "g": g, "mstar": ms, "prepT": pT,
                  "rounding": str(K.rounding_b2r(c, W, g)), "share": str(share)}
    if ledger:
        # divide sizes a site-only reference. The chosen census (including register kicks) spends its own rounding.
        rounding = K.rounding_b2r(c, params["W"], params["g"])
        total = claimed + prep + rounding + dv["synthesis"]
        if rounding > share or total > dv["pool"]:
            raise ValueError("R:shave-hybrid: cut and kick ledger exceeds the synthesis budget")
        out.update(approxCT=pp.hybrid_cuts.to_json(), hybridStep3=pp.hybrid_step3, cutLedger=dict(ledger),
                   inPlaceToffoli=(base_plain - plain["gradientT"]) // 4 + c["TOF"] + 2 * c["AND"],
                   CNOT=c["CNOT"], regs=sorted([m, s, n] for (_, m, s), n in K.regs_of(c).items()),
                   budget={"pool": str(dv["pool"]), "claimed": str(claimed), "prep": str(prep), "b2Share": str(share),
                           "rounding": str(rounding), "synthesis": str(dv["synthesis"]), "total": str(total)},
                   eps=dv["eps"])
        if cut_design:
            counts["rest"] = R_rs - sum(counts.values())
            if counts["rest"] != plain["rsExtra"] + plain["ownRotations"] - sum(plain["directRotations"].values()):
                raise AssertionError("hybrid synthesis sites do not partition the residual rotations")
            out.update(rotationCounts=dict(counts), qftBand=bands)
            out["budget"].update(cutClaim=ledger["total"], bandClaim=str(family_claim), synthesisBudget=str(dv["rest"]))
            if included:
                out["budget"].update(cutClaim=str(Fraction(ledger["total"]) - included),
                                     effectiveCutBound=ledger["total"], foldedWorkBound=str(included),
                                     bandSlack=str(family_claim - included))
    exact_ands, route_win = member(ms)[1], member(ms)[2]
    T += 4 * exact_ands
    w = _windows(circuit, readout, car, win, qft_present)
    if drv is not None:
        for r in drv["roles"]:
            w[(f"driver {r['role']} site ({r['choice']})" if r["replacedBy"] == "driver"
               else f"banded {r['family']} QFT (2 extension bits)")] = r["window"]
        out["certificate"] = {"peak": DRIVER_KICK_PEAK, "status": DRIVER_KICK_STATUS}
        out["driver"] = {"rule": "M1 #18: Hybrid.J5Aqft.j5LowerRK (the approximated roles' QFT sites are the driver's "
                                 "circuit, unkicked; every other scope as declared)",
                         "roles": [r for r in drv["roles"] if r["replacedBy"] == "driver"],
                         "bands": [r for r in drv["roles"] if r["replacedBy"] == "band"],
                         "replacedScopes": sorted(r["scope"] for r in drv["roles"]),
                         "claimed": str(drv["claimed"]), "TBase": int(drv["base"]), "rotations": int(drv["rot"])}
    if route_win.get("ctrl"):
        w["B-pp partial product (t + carries)"] = 1 + car
    if "extension" in route_win:
        w["B-ext rows (extension + carries)"] = route_win["extension"] + car
        w["B-ext multiplier (grow's workspace)"] = route_win["multiplier"]
    if route != "A":
        from . import shave_route
        out["scaledRoute"] = {"route": route, "member": SCALED_SLOT, "rule": shave_route.RULE, "exactAnds": int(exact_ands),
                              "status": "derived; Lean holds the route as a declaration (KickDoc.attestRoute), as at .grow"}
    q = plain["baseRegisters"] + cat + max(w.values())
    top = max(w, key=w.get)
    if drv is not None:
        out["driver"]["peakEligibility"] = driver_peak_eligibility(
            pp, readout, scopes, [r["role"] for r in drv["roles"] if r["replacedBy"] == "driver"], params,
            plain["baseRegisters"], q, banded=drv["banded"])
    out.update(params=params, sites=c["SITE"], AND=c["AND"], TOF=c["TOF"], regKicks=sum(K.regs_of(c).values()),
               registers=sorted([m, signed, count] for (_, m, signed), count in K.regs_of(c).items()),
               prepBudget=str(prep),
               T=T, tStrict=T + c["SITE"], tKind="deterministic", rankedT=T, rankedTKind="deterministic", tDeterministic=T,
               qubits=q, qubitsStrict=q + 1, catalystQubits=cat, carries=car, windows=w, peakWindow=top,
               label=K.LABEL + (K.LABEL_T if top.startswith("controlled site (t") else ""))
    return out


# ---------------------------------------------------------------------------------------------- the printed blocks

def _mstar_printed(f):
    if f is None:
        return None
    if f[0] == "b2r":
        return "auto (mstar_for(W, g))" if not f[1] else f[1]
    return None


#: G20 (`KickBoardQ.windowListMixed`) prints the mixed run's windows as D4's walk splits them
MIXED_WINDOW_PREFIXES = ("multiplication ", "exponent ")


def _mixed_windows(printed: Dict[str, int], priced: Dict[str, Any]) -> Tuple[Dict[str, int], Dict[str, int]]:
    """M1 #18: (printed, priced) windows of a mixed run in one form. G20 prints D4's split windows: `multiplication …` (the
    multiplication walk, `core_walk`) and `exponent …` (the coherent exponent IQFT, `exponent_walk`), beside Step 3; the price
    merges a kind into one window and adds its driver's and bands' sites (`driver …`, `banded …`). Each printed kind is
    read without its prefix, at its largest value; the price's driver / band windows are not printed, so they are held
    here instead: each strictly below the price's peak (never the figure), then left out of the comparison."""
    def kind(k: str) -> str:
        for pre in MIXED_WINDOW_PREFIXES:
            if k.startswith(pre):
                return k[len(pre):]
        return k
    got: Dict[str, int] = {}
    for k, v in (printed or {}).items():
        got[kind(k)] = max(int(v), got.get(kind(k), 0))
    w = dict(priced.get("windows") or {})
    peak = max(w.values()) if w else 0
    extra = {k: v for k, v in w.items() if k.startswith(("driver ", "banded "))}
    if any(v >= peak for v in extra.values()):
        return got, {**w, "(a driver / band window reaches the peak)": peak}
    return got, {k: int(v) for k, v in w.items() if k not in extra}


def check_full_document(block: Dict[str, Any], scopes, circuit: str, readout: str, *, tree: bool = False,
                        route: str = "A", priced: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """The printed `shave_kick_full_board` (Lean `KickDoc.fullBoardKickJson`, a tree's `tree-*` board) against the scopes
    priced: the board label, the forms and thresholds of every kicked scope, the transient's host, and the declared a = -M
    route (`scaled_route`, absent for A). Raises ValueError (`R:shave-ir`)."""
    if not isinstance(block, dict) or block.get("schema") != "forshor.shave-kick/v1":
        raise ValueError("R:shave-ir: the document's shave_kick_full_board is not a forshor.shave-kick/v1 block")
    printed_route = block.get("scaled_route")
    if (printed_route is None) != (route == "A") or (printed_route is not None and (
            not isinstance(printed_route, dict) or printed_route.get("route") != route
            or printed_route.get("member") != SCALED_SLOT)):
        raise ValueError(f"R:shave-ir: the printed full-board kick block's a = -M route ({printed_route!r}) is not the "
                         f"declared route {route!r}")
    want_board = ("tree-" if tree else "") + ("hybrid-" if circuit == "hybrid" else "j5-") + readout
    kicked = {s: scopes.get(s) for s in board_scopes(circuit, readout) if scopes.get(s)}
    want_forms = {s: f[0] for s, f in kicked.items()}
    want_mstar = {s: _mstar_printed(f) for s, f in kicked.items()}
    got = {"board": block.get("board"), "forms": block.get("forms"), "mstar": block.get("mstar"),
           "transient": (block.get("transient") or {}).get("host")}
    want = {"board": want_board, "forms": want_forms, "mstar": want_mstar, "transient": K.TRANSIENT_HOST[circuit]["host"]}
    # PREAUDIT B2 / M3 (the Lean printer fix, in progress): once the block prints the full board's Q, W and g, they are held to
    # the price; a DL18 block prints the forms only (`params_status` pending, `qubits` with no number)
    # lane G (G19, `KickBoardDoc`): the block prints the board's W, g, m* (auto), census and Q (`qubits.Q` / `strict`)
    q_printed = (block.get("qubits") or {}).get("Q")
    params = block.get("params") if isinstance(block.get("params"), dict) else {}
    if priced is not None:
        pp_ = priced.get("params") or {}
        if "cutLedger" in priced:
            qubits = block.get("qubits") or {}
            budget = priced["budget"]
            if "foldedWorkBound" in budget:
                if "effective_cuts" in block:
                    got["effective_cuts"], want["effective_cuts"] = block["effective_cuts"], priced["approxCT"]
                if "rounding" in block:
                    for key, field in (("claimed", "claimed"), ("claim", "b2Share"), ("bound", "rounding")):
                        try:
                            value = block["rounding"][key]
                            got[key] = Fraction(value["num"], value["den"])
                        except (KeyError, TypeError, ZeroDivisionError) as error:
                            raise ValueError("R:shave-ir: malformed work-band rounding ledger") from error
                        want[key] = Fraction(budget[field])
            if "delta" in block:
                got["delta"], want["delta"] = block["delta"], priced["delta"]
            if block.get("status") == "refused" or ("Q" in qubits and q_printed is None):
                raise ValueError("R:shave-ir: the printer declined to price this cut hybrid's kick form")
            for key, field in (("base", "baseRegisters"), ("catalyst", "catalystQubits")):
                if key in qubits:
                    got[key], want[key] = qubits[key], priced[field]
        if q_printed is not None:
            got["Q"], want["Q"] = q_printed, priced.get("qubits")
            got["strict"], want["strict"] = (block.get("qubits") or {}).get("strict"), priced.get("qubitsStrict")
            # audit/b2r-carries: the printed carries and windows are the layout's (W - 2 for any B2r scope)
            for k in ("carries", "windows"):
                if (block.get("qubits") or {}).get(k) is not None:
                    got[k], want[k] = block["qubits"][k], priced.get(k)
                    if k == "windows" and priced.get("driver"):
                        got[k], want[k] = _mixed_windows(block["qubits"][k], priced)
        for k in ("W", "g"):
            v = block.get(k, params.get(k))
            if v is not None:
                got[k], want[k] = v, pp_.get(k, priced.get(k))
        if block.get("mstar_auto") is not None:
            got["mstar_auto"], want["mstar_auto"] = block["mstar_auto"], pp_.get("mstar")
        cen = block.get("census") if isinstance(block.get("census"), dict) else None
        if cen is not None:
            if "cutLedger" in priced:
                if "cnot" in cen:
                    got["census.cnot"], want["census.cnot"] = cen["cnot"], priced["CNOT"]
                if "kregs" in cen:
                    try:
                        got["census.kregs"] = sorted([r["m"], r["signed"], r["count"]] for r in cen["kregs"])
                    except (KeyError, TypeError) as error:
                        raise ValueError("R:shave-ir: malformed cut hybrid register census") from error
                    want["census.kregs"] = priced["regs"]
            for k, pk in (("sites", "sites"), ("and", "AND"), ("toffoli", "TOF")):
                if cen.get(k) is not None:
                    got[f"census.{k}"], want[f"census.{k}"] = cen[k], priced.get(pk)
    bad = {k: (got[k], want[k]) for k in want if got[k] != want[k]}
    if bad:
        raise ValueError(f"R:shave-ir: the printed full-board kick forms disagree with the scopes priced: {bad}")
    return {"verified": True, "checked": sorted(want) + (["scaled_route"] if route != "A" else []),
            "paramsStatus": block.get("params_status"), "printsQ": q_printed is not None}


#: K3 (the reader for `kick_ir`, `forshor.kick-ir/v1`): the kick ops a printed kicked product uses beside the AF set
KICK_OPS = ("KICK", "KREG", "AND")


def kick_ir_census(kick_ir: Dict[str, Any], n: int = 2048) -> Dict[str, Any]:
    """The census of a printed `kick_ir` (Lean `KickLower.lowerPhaseProductK` as IR, symbolic) at the board's call
    `entry(n, n)`, counted structurally with the engine's own `ir_v1` instantiator (`shave_ir.Counter_`): sites (`KICK`),
    register kicks (`KREG`, by register width and sign), ANDs, Toffolis and CNOTs. Raises ValueError (`R:shave-ir`)."""
    from collections import Counter as _C
    from . import shave_ir
    ir_v1 = shave_ir._ir()
    if not isinstance(kick_ir, dict) or kick_ir.get("kick_schema") != "forshor.kick-ir/v1":
        raise ValueError("R:shave-ir: the kicked product's kick_ir is not a forshor.kick-ir/v1 document")
    try:
        doc = ir_v1.parse_doc(kick_ir)
    except (ir_v1.IRv1Error, KeyError, TypeError, ValueError) as error:
        raise ValueError(f"R:shave-ir: the kicked product's kick_ir does not parse: {error}") from None

    class _KickCounter(shave_ir.Counter_):
        def node(self, env, nd):
            if nd[0] == "op" and nd[1] in KICK_OPS:
                self.ops.add(nd[1])
                if nd[1] != "KREG":
                    return {nd[1]: 1}
                reg = self.inst.r(env, nd[2][0])
                return {"KREG": 1, f"KREG:{len(reg.active)}:{int(bool(nd[5] and nd[5][0]))}": 1}
            return super().node(env, nd)

    counter = _KickCounter(doc)
    t = doc.template(doc.entry)
    try:
        got = counter.node(ir_v1._Env({"xw": int(n), "zw": int(n)}, {}, shave_ir._canon_regs(ir_v1, [n, n], False), t.table),
                           t.body)
    except ir_v1.IRv1Error as error:
        raise ValueError(f"R:shave-ir: the kicked product's kick_ir does not evaluate at {n} x {n}: {error}") from None
    if counter.ops - shave_ir.AF_OPS - set(KICK_OPS):
        raise ValueError(f"R:shave-ir: the kick_ir uses ops {sorted(counter.ops - shave_ir.AF_OPS - set(KICK_OPS))}")
    regs = _C()
    for k, v in got.items():
        if k.startswith("KREG:"):
            _tag, m, signed = k.split(":")
            regs[(int(m), bool(int(signed)))] += int(v)
    return {"entry": doc.entry, "sites": int(got.get("KICK", 0)), "and": int(got.get("AND", 0)),
            "toffoli": int(got.get("toffoli", 0)), "cnot": int(got.get("cnot", 0)),
            "kregs": sorted([m, s_, c] for (m, s_), c in regs.items())}


def check_pp_document(block: Dict[str, Any], priced: Dict[str, Any], *, n: int = 2048) -> Dict[str, Any]:
    """The printed `shave_kick` (Lean `KickDoc.kickJson "pp"`) against the PP board's kick price: the form, m*, W, g, the
    census (sites, ANDs, Toffolis, register kicks) and Q. A printed refusal (`status: refused`) refuses. Raises
    ValueError (`R:shave-ir`, or `R:shave-leaf` for a printed refusal)."""
    if not isinstance(block, dict) or block.get("schema") != "forshor.shave-kick/v1":
        raise ValueError("R:shave-ir: the document's shave_kick is not a forshor.shave-kick/v1 block")
    if block.get("status") == "refused":
        K.refuse("R:shave-leaf", f"Lean prints the PhaseProduct board's kick form refused: {block.get('why')}")
    form = {"AF-B2u": "b2u", "AF-B2r": "b2r", "AF-B3": "b3"}[priced["form"]]
    cen = block.get("census") or {}
    kregs = sorted([[e.get("m"), e.get("signed"), e.get("count")] for e in cen.get("kregs") or []])
    checks = {"form": ((block.get("forms") or {}).get("product"), form),
              "mstar": ((block.get("mstar") or {}).get("product"), priced.get("mstar") if form == "b2r" else None),
              "W": (block.get("W"), priced.get("W", priced.get("b"))),
              "g": (block.get("g"), priced.get("g", 0 if form == "b2u" else None)),
              "sites": (cen.get("sites"), priced["sites"]), "toffoli": (cen.get("toffoli"), priced["TOF"]),
              "cnot": (cen.get("cnot"), priced["CNOT"]),
              "and": (cen.get("and"), priced.get("AND", 0)),
              "kregs": (kregs, sorted(priced.get("regs", []))),
              "Q": ((block.get("qubits") or {}).get("Q"), priced["qubits"])}
    ki = block.get("kick_ir")
    if isinstance(ki, dict) and ki.get("representation") == "symbolic" and "templates" in ki:
        # K3: the printed IR's own count at the board's call is the printed census (and so the price)
        irc = kick_ir_census(ki, n)
        checks.update({"kick_ir.sites": (irc["sites"], cen.get("sites")), "kick_ir.and": (irc["and"], cen.get("and")),
                       "kick_ir.toffoli": (irc["toffoli"], cen.get("toffoli")), "kick_ir.cnot": (irc["cnot"], cen.get("cnot")),
                       "kick_ir.kregs": (irc["kregs"], kregs)})
    bad = {k: v for k, v in checks.items() if v[0] != v[1]}
    if bad:
        raise ValueError(f"R:shave-ir: the printed PhaseProduct kick block disagrees with the price: {bad}")
    return {"verified": True, "checked": sorted(checks)}


# ---------------------------------------------------------------------------------------------- the declaration and the blocks

def backend_of(primitive) -> Optional[str]:
    if primitive in (None, False, {}):
        return None
    return primitive.get("backend") if isinstance(primitive, dict) else primitive


def kick_leaf(leaf) -> bool:
    return getattr(leaf, "form", None) in ("uniform", "cma")


def kick_design_of(design) -> Tuple[Dict[str, Any], Optional[Dict[str, Any]]]:
    """(the catalytic families and steps of a flat compiled design, the rest or None)."""
    if not design:
        return {}, None
    kick = {k: v for k, v in design.items() if _is_catalytic(v)}
    rest = {k: v for k, v in design.items() if k not in kick}
    return kick, (rest or None)


def declares_kick(primitive=None, leaf=None, kick_design=None) -> bool:
    return bool(backend_of(primitive) in ("catalytic-b2", "catalyticB2", "adaptive-b3", "adaptiveB3") or kick_leaf(leaf)
                or kick_design)


def pp_decl(primitive, leaf) -> Optional[Dict[str, Any]]:
    """The PhaseProduct board's kick declaration (`KScopes.ofDecl true p l {} .product`): form, m*, the cma ceiling."""
    f = scopes_of(backend_of(primitive), leaf, None, standalone=True)["product"]
    if f is None:
        return None
    out = {"form": f[0], "mstar": f[1] if f[0] == "b2r" else K.INF, "ceiling": None,
           "declaration": ({"primitive": backend_of(primitive)} if backend_of(primitive) else
                           {"leaf": getattr(leaf, "form", None)})}
    if getattr(leaf, "form", None) == "cma" and not backend_of(primitive):
        out["ceiling"] = leaf.allowance
        out["declaration"].update(maxError=leaf.max_error, maxLeafBits=leaf.max_leaf_bits, rest=leaf.rest)
    return out


def pp_block(pp, n: int, decl: Dict[str, Any], *, delta_key: str, printed: Optional[Dict[str, Any]] = None
             ) -> Dict[str, Any]:
    """The PhaseProduct board's `afKick` block (`shave_kick.price_pp` = Lean `ppKick` at n x n), and the printed
    `shave_kick` held to it when the document carries one."""
    form = decl["form"]
    r = K.price_pp(pp.bands, n, form, delta_key=delta_key, mstar=decl["mstar"] if form == "b2r" else K.INF,
                   ceiling=decl["ceiling"])
    kind = "expectedAdaptive" if r["tKind"] == "expectedAdaptive" else "deterministic"
    block = {"schema": "forshor.shave-kick-price/v1", "board": "pp", "declaration": decl["declaration"],
             "form": r["form"], "rankedT": r["T"], "rankedTKind": kind,
             "tDeterministic": r["T"] if kind == "deterministic" else None,
             "tExpectedAdaptive": r["T"] if kind == "expectedAdaptive" else None,
             "qubits": r["qubits"], "qubitsStrict": r["qubitsStrict"], "qubitsStatus": "derived",
             "label": K.LABEL, "certificate": dict(PP_KICK_CERTIFICATE),
             "params": {k: (str(v) if isinstance(v, Fraction) else v) for k, v in r.items()
                        if k not in ("T", "qubits", "qubitsStrict", "label", "tKind")}}
    if printed is not None:
        block["printed"] = check_pp_document(printed, r, n=n)
    return block


def full_block(pp, circuit: str, readout: str, scopes, *, delta_key: str, printed: Optional[Dict[str, Any]] = None,
               driver: Optional[Dict[str, Any]] = None, band: Optional[Dict[str, Any]] = None,
               route: str = "A", tree: bool = False, cut_design=None) -> Dict[str, Any]:
    block = price_scoped(pp, circuit, readout, scopes, delta_key=delta_key, route=route, driver=driver, band=band,
                         cut_design=cut_design)
    block["tExpectedAdaptive"] = None
    if printed is not None:
        # M1 #18: a mixed run's printed block is the driver's (`kick_ir.driver`, Lean `driverBandKickIr`); a kick-only
        # block names no driver. The printed forms are the declaration's (`KScopes.ofDecl`), the replaced families included
        ki = printed.get("kick_ir") if isinstance(printed.get("kick_ir"), dict) else {}
        if (ki.get("driver") is not None) != (driver is not None):
            raise ValueError("R:shave-ir: the printed full-board kick block " + ("names no approximate-QFT driver, and the "
                             "row declares one" if driver is not None else "names an approximate-QFT driver the row does "
                             "not declare"))
        block["printed"] = check_full_document(printed, scopes, circuit, readout, tree=tree, route=route, priced=block)
        if driver is not None and isinstance(printed.get("driver_scopes"), dict):
            # G20: the printed claims (`driver_scopes.claimed`: the driver's ledger and each band's allowance, exact rationals)
            # are the ones the price claimed
            def fr(x):
                return Fraction(int(x["num"]), int(x["den"])) if isinstance(x, dict) else Fraction(str(x))
            got = {k: fr(v) for k, v in (printed["driver_scopes"].get("claimed") or {}).items()}
            want = {"driver": Fraction(driver["allowance"]),
                    **{f: Fraction(b["allowance"]) for f, b in (band or {}).items()}}
            if got != want:
                raise ValueError(f"R:shave-ir: the printed claims {sorted((k, str(v)) for k, v in got.items())} are not the "
                                 f"price's {sorted((k, str(v)) for k, v in want.items())}")
            block["printed"]["checked"] = sorted(block["printed"]["checked"] + ["driver_scopes.claimed"])
    return block


#: The compositions this route does not price yet beside a kick form (Lean admits them: open cells, refused by name).
def check_composition(*, fallback=None, rotations_leaf=None, qft_design=None, quotient=None) -> None:
    from .shave_provider import refuse
    if quotient:
        from . import shave_quotient
        shave_quotient.refuse_kick("a kick-form leaf, primitive, family or step is not printed beside a quotient-stream profile")
    for given, what in ((fallback, "synthesis methods"), (rotations_leaf, "a rotations leaf"),
                        (qft_design, "a Ross-Selinger approximate QFT family (the A4 band)")):
        if given:
            refuse("R:shave-design", f"a kick form beside {what} is not priced yet (an open composition cell)")
