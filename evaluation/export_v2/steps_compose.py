"""Catalytic phase-product steps composed with the other constructions, on the measured run: ONE substrate, ONE ledger.

This module does not grant publication authority by itself and is NOT an epoch input (it lives in `export_v2` for the
reason `qft_overlay` does). It edits none of the overlays it composes: `phase_overlay` (the steps' plan), `qft_overlay`
(the families' census patch), `readout_overlay` (the measured census), `aqft_overlay` (the driver's per-role cost and
bound), `comparator_overlay` (the hybrid projection), `full_board_primitive` (catalyticB2's sites and division) and
`fallback_overlay` are imported, never edited, so every price that existed before keeps its bytes and its fingerprint.

WHY A COMPOSE MODULE. Each overlay prices a census PATCH and then divides the synthesis pool itself. A catalytic step is a
third kind of claim (its allowance, its gradient width, its leaf's qubits), and every route that refused it did so
because that route's division could not see the claim: `aqft_overlay.joint_division` recomputes `claimed` from the
families only (a steps-only catalyst would get preparation 0, i.e. a free gradient), its qubit charge omits the leaf
(`site_excess(leaf=)`), and the hybrid's `ledger` has no argument for it. This module is the only NEW caller of
`phase_overlay.phase_plan` and the only place that divides the pool for these shapes (`divide`), so a claim is carved
once and a qubit is charged once, whatever the route.

THE LEDGER (`divide`), the same arithmetic as `qft_overlay.price_design`, `comparator_overlay.ledger` and
`aqft_overlay.joint_division` (each reproduced bit for bit below, `pytests/test_steps_compose.py`):

    pool     = ROTATION_FRACTION * delta
    claimed  = driver allowance + the families' allowances + the steps' allowances (+ the hybrid's b_CT and b_cmp)
    prep     = min(pool / 10, (pool - claimed) / 2) when a catalyst exists (a catalytic family or any catalytic step)
    rest     = pool - claimed - prep > 0,   eps = floor_float(rest / R'),   T = TBase' + R' rate(eps) + catalyst.T
    ledger   = sum(bounds) + prep + R' eps <= pool        (every bound counted on every occurrence, no cancellation)
    catalyst = one register of b = max(the families' k_max + 1, every step's W) qubits, prepared once

THE ROUTES
-----------------------------------------------------------------------------------------------------
reference   `project_reference`: measured readout + QFT families + catalytic steps (+ the driver). Without a driver this
            IS `readout_qft_overlay.project` (the REDUCTION ORACLE: T, TBase, rotations, eps, qubits and the step blocks
            equal it bit for bit, on the pack's 1,020,219,052,649 / 911,356,757,400 / 871,127,669,212 T shapes).
driver      `project_driver`: `aqft_overlay`'s role patch, then the same census patch and the ONE division with the
            driver's allowance, the families' and the steps' carved together; the CMA leaf's qubits and the gradient
            are charged; the Lean peak claim is dropped (no Lean peak statement covers a catalytic step).
hybrid      `project_hybrid`: the hybrid projection of `comparator_overlay` (or a fork of it, `project_fn`) is the census
            and layout; the steps' patch and claims are added to ITS claims and the pool is divided once. The hybrid's
            Steps 1, 2 and 5 ARE the reference's macros (`hybrid_census.PP_SLOT_TAG`: R1, R2, R5: the same shapes, call
            counts and angles; `check_hybrid_slots` asserts the site count of every step per policy, never assumed).
            Step 4 is a different product on the hybrid and is refused.
primitive   `project_primitive`: catalyticB2 on the reference run beside catalytic steps (a step wins its sites; B2 owns
            the rest) and beside an explicit Ross-Selinger step (an override: that step's rotations stay rotations).

Every refusal is a `StepsRefused` (a `QftOverlayRefused`, so a `ValueError`) whose message starts with an existing rule
id. A request this module cannot price is refused by name, never priced at the default.
"""
from __future__ import annotations

from fractions import Fraction
from hashlib import sha256
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

from . import aqft_overlay, engine, epoch, phase_overlay, pp_provider, qft_overlay, readout_overlay, readout_qft_overlay
from .canon import epoch_of
from .mapping import DELTA_VALUES, DESIGN_DELTA

EPOCH = "ab1f8887b1b50e56"
RULE = "steps-compose-v1"
MODE = "semiclassical-readout-with-qft-design"
DRIVER_MODE = "semiclassical-readout-with-aqft-driver"
HYBRID_STEPS = ("step1", "step2", "step5")
#: The hybrid's census slot of each step it shares with the reference (`fallback_overlay.HYBRID_STEP_SLOTS`), which is also
#: the term of its live-qubit timeline the step's CMA leaf is charged to.
HYBRID_STEP_SLOT = {"step1": "load", "step2": "subtract", "step5": "unload"}
LEDGER_RULE = ("claimed = driver + families + steps (+ b_CT + b_cmp); prep = min(pool / 10, (pool - claimed) / 2) when a "
               "catalyst exists; rest = pool - claimed - prep, divided once over R'; ledger = sum(bounds) + prep + R' eps "
               "<= pool")
QUBIT_NOTE = ("the CMA leaf's transient is charged on its step's timeline phase (n + max(2 lz + 1, q + W - 2) above the "
              "operands), the gradient register once at max(families' b, steps' W)")


TNOTE = ("T = TBase + rotations * tPerRotation + catalyst.T, with TBase = readoutTBase + sum(families: (designed "
         "base - exactTBase) * count) and rotations = readoutRotations + sum(families: (designed rotations - "
         "exactRotations) * count); tPerRotation divides the synthesis budget (the pool less the families' "
         "allowances and the gradient's preparation) once over that joint total")
QUBITS_NOTE = ("the measured circuit's qubits (readoutQubits) plus catalystQubits and workspaceQubits: whatever the "
               "design's QFT sites (a catalytic family's 2 k_max addition temporaries per call) add to the measured "
               "live-qubit peak; where they stay under the peak set by the other steps they add nothing")


class StepsRefused(qft_overlay.QftOverlayRefused):
    """A composition this module will not price. It is never priced at the default."""

    @property
    def cls(self) -> str:
        return str(self).split(": ", 1)[0]


def refuse(cls: str, why: str):
    raise StepsRefused(f"{cls}: {why}")


def need(condition, cls: str, why: str) -> None:
    if not condition:
        refuse(cls, why)


def _qft_refuse(message):
    refuse("R:qft-design", message)


def rule_fingerprint() -> str:
    """This rule's identity: the sha256 of these bytes (a new module: no published panel carries it yet)."""
    return sha256(Path(__file__).read_bytes()).hexdigest()


def component_rules() -> Dict[str, str]:
    from . import comparator_overlay
    return {"readout": readout_overlay.rule_fingerprint(), "qft": qft_overlay.rule_fingerprint(),
            "phase": phase_overlay.rule_fingerprint(), "aqft": aqft_overlay.rule_fingerprint(),
            "comparator": comparator_overlay.rule_fingerprint()}


def _fa():
    return engine.load().fullalg


# ============================================================================ the plan: the ONLY caller of phase_plan
def plan_steps(policy, coherent, design) -> Dict[str, Dict[str, Any]]:
    """`{step: plan}` for the catalytic steps a flat design names (`phase_overlay.phase_plan`, the single-shape rule, or the
    per-shape rule for a step that declares `max_leaf_bits`), `{}` for none. The one call of `phase_plan` outside the
    frozen overlays: every composed route plans its steps here, once."""
    allowances = phase_overlay.parse_phase(design)
    if not allowances:
        return {}
    return phase_overlay.phase_plan(policy, coherent, allowances, refuse=_qft_refuse,
                                    cutoffs=phase_overlay.parse_cutoffs(design))


def steps_of(design) -> Dict[str, Any]:
    """The catalytic steps of a flat design, `{step: value}`, in step order."""
    return {s: design[s] for s in phase_overlay.STEPS if design and s in design and phase_overlay.is_catalytic_step(design[s])}


def families_of(design) -> Optional[Dict[str, Any]]:
    """The design without its catalytic steps (what `qft_overlay.parse_design` sees as families), None when nothing is left."""
    if not design:
        return None
    rest = {k: v for k, v in design.items() if k not in phase_overlay.STEPS}
    return rest or None


# ============================================================================ the ledger: the ONE division
def divide(delta: float, rotations: int, *, claimed: Fraction, bounds: Fraction, catalytic: bool,
           identity: bool = False, cls: str = "R:ledger", budget_cls: str = "R:budget") -> Dict[str, Any]:
    """The one division of the synthesis pool over the joint rotation total `rotations`.

    `claimed` is every allowance carved from the pool, `bounds` every error bound the run's constructions state (their sum
    plus the preparation and `R' eps` must close inside the pool), `catalytic` that a catalyst register exists (the
    preparation is then carved). `identity` (nothing carved, no catalyst) is the engine's own float division, as on every
    default panel."""
    fa = _fa()
    delta_key, delta_exact = qft_overlay._delta_exact(delta)
    pool = Fraction(fa.sc.ROTATION_FRACTION) * delta_exact
    if identity:
        return {"identity": True, "pool": pool, "delta": delta_key, "prep": Fraction(0), "rest": pool,
                "rate": fa.sc.ts_per_rotation(delta, rotations), "eps": fa.sc.rotation_eps(delta, rotations),
                "total": None}
    prep = min(pool / 10, (pool - claimed) / 2) if catalytic else Fraction(0)
    rest = pool - claimed - prep
    need(rest > 0, budget_cls, f"the allowances {float(claimed)!r} leave no synthesis budget out of the pool {float(pool)!r} "
                               f"(half of delta {delta_key}); it is refused, not priced")
    eps = qft_overlay._lower_float(rest / rotations)
    rate = fa.sc.ts_per_rotation_eps(eps)
    total = bounds + prep + rotations * Fraction(eps)
    need(total <= pool <= delta_exact, cls, f"the error ledger {float(total)!r} exceeds the pool {float(pool)!r}")
    return {"identity": False, "pool": pool, "delta": delta_key, "prep": prep, "rest": rest, "rate": rate, "eps": eps,
            "total": total}


def catalyst_cost(b: int, prep: Fraction, users: str) -> float:
    """`catalyst_prep_T(b, prep)`: b - 3 Ross-Selinger rotations against the preparation budget, plus 1 T."""
    cs, _cat = qft_overlay._catalysis()
    need(b >= qft_overlay.B_MIN, "R:catalyst", f"{users}: a catalyst of {b} qubits is below {qft_overlay.B_MIN}")
    need(0 < prep / (b - 3) < 1, "R:catalyst",
         f"{users}: a catalyst of width {b} would prepare {b - 3} rotations against a budget of {float(prep)!r}, which is "
         f"not a usable per-rotation tolerance")
    prep_t = float(cs.catalyst_prep_T(b, float(prep)))
    need(prep_t > 0.0, "R:catalyst", f"{users}: catalyst_prep_T({b}) is {prep_t!r}")
    return prep_t


def step_claims(phase_plan: Dict[str, Dict[str, Any]]) -> Tuple[Fraction, Fraction, int]:
    """`(allowances, bounds, widest W)` of the planned steps; every bound must fit its own allowance."""
    claimed, bounds, w = Fraction(0), Fraction(0), 0
    for step, p in phase_plan.items():
        need(p["bound"] <= p["allowance"], "R:ledger",
             f"phase-product step {step!r}: its error bound {float(p['bound'])!r} exceeds its max_error {p['maxError']!r}")
        claimed += p["allowance"]
        bounds += p["bound"]
        w = max(w, p["W"])
    return claimed, bounds, w


def census_delta(phase_plan: Dict[str, Dict[str, Any]]) -> Tuple[int, int]:
    """`(T_base added, rotations removed)` by the steps: `price_design`'s patch (shell delta + 4 Ands, the sites)."""
    return (sum(p["shellDeltaT"] + p["rowsT"] for p in phase_plan.values()),
            sum(p["sitesRemoved"] for p in phase_plan.values()))


def _check_reference(coherent) -> None:
    fa = _fa()
    need(epoch_of(epoch.model_of()) == EPOCH, "R:epoch",
         f"the composed steps rule is qualified against engine model {EPOCH} only; this tree's model is "
         f"{epoch_of(epoch.model_of())}, so the combination is reported as unpriced")
    need(coherent["n"] == fa.HERO_N and coherent["width_rule"] == "exact" and coherent["negate"] == fa.HEADLINE.negate
         and coherent["delta"] in DELTA_VALUES.values(), "R:reference",
         "the composed steps rule requires the current exact reference price")
    need("parts" in coherent and coherent["parts"], "R:reference",
         "the composed steps rule needs the per-part census; price with detail=True")
    need("qubits_peak" in coherent and "qubits" in coherent, "R:reference",
         "the composed steps rule restates a qubit total, so it needs the coherent result's own `qubits_peak` and `qubits`")


# ============================================================================ the reference route (measured)
def _split_design(design) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    """`(family plan, phase allowances)` of a flat design, validated by the repo's own parsers (one validator)."""
    plan = readout_qft_overlay.check_design_under_readout(design)
    return plan, phase_overlay.parse_phase(design)


def _driver_patch(policy, coherent, driver, base: int, rotations: int, rounds: int) -> Dict[str, Any]:
    """`aqft_overlay.project`'s role patch on the measured census, restated from its own helpers (`role_cost`,
    `role_bound`): each approximated role's native `PolicyQFT(w)` replaced at all its calls."""
    fa = _fa()
    lp = pp_provider.of(policy)
    spec = fa.HEADLINE.with_(negate=coherent["negate"])
    sites = qft_overlay._family_sites(fa, coherent, [aqft_overlay.ROLE_FAMILY[r] for r in driver])
    roles, allowance = {}, Fraction(0)
    for role, (choice, p) in driver.items():
        w, count, row = sites[aqft_overlay.ROLE_FAMILY[role]]
        need(count == aqft_overlay.CALLS_PER_ROUND[role] * rounds, "R:aqft-census",
             f"{role}: {count} QFT calls at width {w}, expected {aqft_overlay.CALLS_PER_ROUND[role]} per round x {rounds} rounds")
        exact = lp.qft_cost(w, spec)
        scaled = exact.scale(count)
        need(int(row["rotations"]) == scaled.rot and row["T"] == scaled.base + scaled.rot * coherent["T_per_rotation"],
             "R:aqft-census", f"{role}: the coherent part at width {w} disagrees with PolicyQFT({w})")
        b1, r1 = aqft_overlay.role_cost(choice, w, p, lp, coherent["negate"])
        bound = aqft_overlay.role_bound(choice, w, p)
        base += (b1 - int(exact.base)) * count
        rotations += (r1 - int(exact.rot)) * count
        allowance += bound * count
        roles[role] = {"choice": choice, ("m" if choice == "classic" else "t"): p, "family": aqft_overlay.ROLE_FAMILY[role],
                       "width": w, "calls": count, "exactTBase": int(exact.base), "exactRotations": int(exact.rot),
                       "TBase": b1, "rotations": r1, "boundPerCall": str(bound),
                       "boundRule": "truncBound" if choice == "classic" else "ctBound"}
    need(base >= 0 and rotations >= 1, "R:aqft-census", f"invalid census (T_base={base}, rotations={rotations})")
    site_term = {r: (aqft_overlay.comparator_overlay.hc.approx_qft_peak(lp, sites[aqft_overlay.ROLE_FAMILY[r]][0], p)
                     if c == "arithmeticCT" else 1) for r, (c, p) in driver.items()}
    return {"base": base, "rotations": rotations, "allowance": allowance, "roles": roles, "siteTerm": site_term}


def _check_driver_design(driver, plan) -> None:
    """A designed (non-native) family on a role the driver builds is the same transform built twice (`R:aqft-stacked`)."""
    for role in driver:
        f = aqft_overlay.ROLE_FAMILY[role]
        need(f not in plan or plan[f][:2] == ("ross_selinger", "exact"), "R:aqft-stacked",
             f"the driver's {role} role and the design's {f!r} family ({plan.get(f)!r}) build the same transforms")


def _reference(policy, coherent, design, driver=None) -> Dict[str, Any]:
    """The census, claims and entries of the measured run with the design's families, its catalytic steps and, with
    `driver`, the driver's roles: everything but the division and the qubits."""
    _check_reference(coherent)
    fa = _fa()
    plan, steps = _split_design(design)
    if driver is not None:
        _check_driver_design(driver, plan)
    phase_plan = plan_steps(policy, coherent, design) if steps else {}
    measured = readout_overlay.project(policy, coherent)
    base, rotations, peak_extra = int(measured["TBase"]), int(measured["rotations"]), measured["peakExtra"]
    rounds = int(measured["rounds"])
    drv = None
    if driver is not None:
        drv = _driver_patch(policy, coherent, driver, base, rotations, rounds)
        base, rotations = drv["base"], drv["rotations"]
    j = None
    if plan or phase_plan:
        j = qft_overlay.price_design(policy, coherent, plan, base=base, rotations=rotations, peak_extra=peak_extra,
                                     refuse=_qft_refuse, skip_width=rounds, phase_plan=phase_plan or None)
        if j["identity"]:
            j = None                            # every family native, no step: nothing substituted
        else:
            base, rotations = int(j["TBase"]), int(j["rotations"])
    return {"measured": measured, "plan": plan, "steps": steps, "phasePlan": phase_plan, "driver": drv, "joint": j,
            "base": base, "rotations": rotations, "peakExtra": peak_extra, "rounds": rounds,
            "driverSpec": driver}


def _claims(ctx: Dict[str, Any]) -> Dict[str, Any]:
    """The claims of a `_reference` context: allowances, exact bounds, the catalyst's width. Family bounds are the exact
    band errors of the entries (`qft_overlay.band_error`), as `aqft_overlay.joint_division` takes them."""
    j = ctx["joint"]
    designed = {} if j is None else {f: e for f, e in j["families"].items() if e["construction"] != "native"}
    fam_claimed = sum((Fraction(e["allowance"]) for e in designed.values()), Fraction(0))
    fam_bounds = sum((qft_overlay.band_error(e["width"], e["count"], e["kMax"] + 1) for e in designed.values()), Fraction(0))
    st_claimed, st_bounds, st_w = step_claims(ctx["phasePlan"])
    drv_allowance = ctx["driver"]["allowance"] if ctx["driver"] else Fraction(0)
    b = max([e["b"] for e in designed.values() if e["construction"] == "bandedMerged"] + [st_w, 0])
    return {"designed": designed, "famClaimed": fam_claimed, "famBounds": fam_bounds, "stClaimed": st_claimed,
            "stBounds": st_bounds, "driverAllowance": drv_allowance, "b": b,
            "catalytic": bool(j and j["catalysed"]) or bool(ctx["phasePlan"]),
            "claimed": drv_allowance + fam_claimed + st_claimed,
            "bounds": drv_allowance + fam_bounds + st_bounds}


def _price_reference(policy, coherent, ctx: Dict[str, Any]) -> Dict[str, Any]:
    fa = _fa()
    c = _claims(ctx)
    j = ctx["joint"]
    identity = j is None and ctx["driver"] is None
    div = divide(coherent["delta"], ctx["rotations"], claimed=c["claimed"], bounds=c["bounds"], catalytic=c["catalytic"],
                 identity=identity, cls="R:aqft-budget" if ctx["driver"] else "R:ledger",
                 budget_cls="R:aqft-budget" if ctx["driver"] else "R:budget")
    prep_t, catalyst = 0.0, None
    if c["catalytic"]:
        need(j is not None and j["catalyst"] is not None, "R:catalyst", "a catalyst is carved but the census patch holds none")
        users = "QFT families and phase-product steps " + str(sorted(c["designed"]) + sorted(ctx["phasePlan"]))
        prep_t = catalyst_cost(c["b"], div["prep"], users)
        catalyst = {**j["catalyst"], "b": c["b"], "registerQubits": c["b"], "prepBudget": str(div["prep"]),
                    "prepRotations": c["b"] - 3, "prepT": prep_t, "T": prep_t}
        if ctx["phasePlan"]:
            catalyst.update(phaseSteps=sorted(ctx["phasePlan"]),
                            bRule=qft_overlay.B_RULE + "; and at least every catalytic phase-product step's W")
    T = ctx["base"] + ctx["rotations"] * div["rate"] + prep_t
    # the qubits: the timeline's sites with the families' workspace, the driver's site terms and the steps' leaf
    extra = 0
    sites = qft_overlay._site_extras(fa, policy, coherent, True)
    workspace: Dict[Any, Optional[int]] = {}
    if ctx["driver"] is not None:
        for role, (choice, _p) in ctx["driverSpec"].items():
            workspace[aqft_overlay.ROLE_FAMILY[role]] = ctx["driver"]["siteTerm"][role]
    if j is not None:
        workspace.update(aqft_overlay.design_workspace(j))
    leaf = {phase_overlay.STEP_PHASE[s]: p["leafQubits"] for s, p in ctx["phasePlan"].items()}
    if workspace or leaf:
        extra = qft_overlay.site_excess(sites, ctx["peakExtra"], workspace,
                                        lambda cond, msg: need(cond, "R:qubits", msg), leaf=leaf)
    for step, p in ctx["phasePlan"].items():
        p["phase"] = phase_overlay.STEP_PHASE[step]
        p["phaseExtra"] = sites[p["phase"]]
    return {"claims": c, "division": div, "T": T, "catalyst": catalyst, "prepT": prep_t, "workspaceQubits": extra,
            "catalystQubits": c["b"] if c["catalytic"] else 0}


def project_reference(policy, coherent, design) -> Dict[str, Any]:
    """The measured run with the design's QFT families and catalytic steps, priced by the one ledger. The REDUCTION ORACLE:
    for every design `readout_qft_overlay.project` prices, T, TBase, rotations, eps, tPerRotation, qubits, the families, the
    catalyst and the step blocks equal its own (`pytests/test_steps_compose.py`). Raises `StepsRefused`."""
    ctx = _reference(policy, coherent, design)
    priced = _price_reference(policy, coherent, ctx)
    m, j, div, c = ctx["measured"], ctx["joint"], priced["division"], priced["claims"]
    if j is not None:
        # The frozen overlay's own division is the same arithmetic when no driver carves a claim: a drift is a defect here
        # or there, caught at every call rather than assumed.
        need(priced["T"] == j["T"] and div["eps"] == j["eps"] and div["rate"] == j["tPerRotation"], "R:ledger",
             f"the one-division ledger disagrees with qft_overlay.price_design (T {priced['T']!r} vs {j['T']!r})")
        need(priced["workspaceQubits"] == j["workspaceQubits"] and priced["catalystQubits"] == j["catalystQubits"],
             "R:qubits", "the composed qubit charge disagrees with qft_overlay.price_design")
    qubits = int(m["qubits"]) + priced["catalystQubits"] + priced["workspaceQubits"]
    out = {
        "mode": MODE, "pricingRule": RULE, "ruleSha256": rule_fingerprint(), "componentRules": component_rules(),
        "epoch": EPOCH,
        "T": priced["T"], "TBase": ctx["base"], "rotations": ctx["rotations"], "tPerRotation": div["rate"], "eps": div["eps"],
        "rounds": m["rounds"], "iqftTBase": m["iqftTBase"], "iqftRotations": m["iqftRotations"],
        "feedForwardRotations": int(m["rounds"]) - 1, "readoutTBase": m["TBase"], "readoutRotations": m["rotations"],
        "families": j["families"] if j else {}, "substituted": j["substituted"] if j else [],
        "catalysed": j["catalysed"] if j else [], "catalyst": priced["catalyst"], "identity": div["identity"],
        "budget": None if div["identity"] else _budget(div, c, ctx),
        "peakExtra": m["peakExtra"], "readoutQubits": m["qubits"], "catalystQubits": priced["catalystQubits"],
        "workspaceQubits": priced["workspaceQubits"], "qubits": qubits,
        "tNote": TNOTE, "qubitsNote": QUBITS_NOTE,
    }
    if ctx["phasePlan"]:
        out["phaseSteps"] = phase_overlay.block_of(ctx["phasePlan"], qft_overlay._upper_float)
    return out


def _budget(div: Dict[str, Any], c: Dict[str, Any], ctx: Dict[str, Any], *, driver: bool = False) -> Dict[str, Any]:
    """`qft_overlay.price_design`'s budget block (and, beside a driver, `aqft_overlay.design_block`'s) from the one ledger."""
    allowances = c["famClaimed"] + c["stClaimed"]
    budget = {"delta": div["delta"], "pool": str(div["pool"]), "allowances": str(c["claimed"] if not driver else allowances),
              "prepBudget": str(div["prep"]), "synthesisBudget": str(div["rest"]), "prepRule": qft_overlay.PREP_RULE,
              "bandRule": qft_overlay.BAND_RULE,
              "ledger": {"qftApproximation": qft_overlay._upper_float(c["famBounds"]),
                         "gradientPrepare": float(div["prep"]), "synthesis": float(div["rest"])}}
    if driver:
        budget["driverAllowance"] = str(c["driverAllowance"])
        budget["ledger"] = {"qftApproximation": qft_overlay._upper_float(c["famBounds"]),
                            "driverApproximation": qft_overlay._upper_float(c["driverAllowance"]),
                            "gradientPrepare": float(div["prep"]), "synthesis": float(div["rest"])}
    if ctx["phasePlan"]:
        budget["phaseAllowances"] = str(c["stClaimed"])
        budget["ledger"]["phaseApproximation"] = qft_overlay._upper_float(c["stBounds"])
    return budget


# ============================================================================ the driver route (measured)
def project_driver(policy, coherent, driver_body, design=None) -> Dict[str, Any]:
    """`aqft_overlay.project`'s driver on the measured run beside a full-run design (families on the other roles, and
    catalytic steps): ONE division of the pool carves the driver's allowance, the families' and the steps' together and the
    gradient's preparation once; the CMA leaf's qubits and the gradient register are charged; the Lean peak claim is
    dropped when a step is present (no Lean peak statement covers a catalytic step's leaf). Without steps this IS
    `aqft_overlay.project` (the reduction oracle, bit for bit); callers dispatch here only for the shapes it refuses.
    Raises `StepsRefused` or `AqftOverlayRefused`."""
    fa = _fa()
    driver = aqft_overlay.parse_driver(driver_body)
    aqft_overlay.check_reference(driver)
    ctx = _reference(policy, coherent, design, driver=driver)
    priced = _price_reference(policy, coherent, ctx)
    m, div, c = ctx["measured"], priced["division"], priced["claims"]
    drv, j = ctx["driver"], ctx["joint"]
    delta_key, pool = div["delta"], div["pool"]
    start_qubits = int(m["qubits"])
    timeline = qft_overlay._site_extras(fa, policy, coherent, True)
    lean = dict(timeline)
    for role, (cch, _p) in driver.items():
        lean[aqft_overlay.ROLE_FAMILY[role]] = drv["siteTerm"][role] if cch == "arithmeticCT" else 0
    qubits = start_qubits + priced["catalystQubits"] + priced["workspaceQubits"]
    steps = bool(ctx["phasePlan"])
    lean_block = ({"error": "Hybrid.aqftLowSpec / aqftMeasured_dist",
                   "peak": "Hybrid.AqftPeak.aqftCore_factAll / aqftMeasured_factAll"} | {"over": aqft_overlay.LEAN_OVER}
                  if not steps else {"error": "Hybrid.aqftLowSpec / aqftMeasured_dist", "over": aqft_overlay.LEAN_OVER})
    out = {
        "mode": DRIVER_MODE, "pricingRule": RULE, "ruleSha256": rule_fingerprint(), "componentRules": component_rules(),
        "epoch": EPOCH, "T": priced["T"], "TBase": int(ctx["base"]), "rotations": int(ctx["rotations"]),
        "tPerRotation": div["rate"], "eps": div["eps"], "rounds": ctx["rounds"], "roles": drv["roles"],
        "readoutTBase": int(m["TBase"]), "readoutRotations": int(m["rotations"]),
        "budget": {"delta": delta_key, "pool": str(pool), "allowance": str(c["driverAllowance"]),
                   "synthesisBudget": str(div["rest"]),
                   "ledger": {"qftApproximation": qft_overlay._upper_float(c["driverAllowance"]),
                              "synthesis": float(div["rest"])}},
        "peakExtra": ctx["peakExtra"], "leanPeakExtra": max(lean.values()), "readoutQubits": start_qubits,
        "workspaceQubits": priced["workspaceQubits"], "qubits": qubits, "lean": lean_block,
        "tNote": "T = TBase + rotations * tPerRotation, TBase/rotations the measured census with each approximated role's "
                 "PolicyQFT(w) replaced at all its calls; tPerRotation divides (pool - allowance) over rotations",
        "qubitsNote": "the measured circuit's qubits plus whatever one And temporary at an approximated QFT site adds over "
                      "its peak extra (leanPeakExtra is the timeline with those sites at 0)",
    }
    if j is not None:
        out["design"] = {
            "pricingRule": qft_overlay.RULE, "ruleSha256": qft_overlay.rule_fingerprint(),
            "T": priced["T"], "TBase": j["TBase"] if not steps else int(ctx["base"]),
            "rotations": j["rotations"] if not steps else int(ctx["rotations"]), "tPerRotation": div["rate"],
            "eps": div["eps"], "families": j["families"], "substituted": j["substituted"], "catalysed": j["catalysed"],
            "catalyst": priced["catalyst"], "identity": j["identity"], "budget": _budget(div, c, ctx, driver=True),
            "catalystQubits": priced["catalystQubits"], "workspaceQubits": priced["workspaceQubits"]}
        if steps:
            out["design"]["phaseSteps"] = phase_overlay.block_of(ctx["phasePlan"], qft_overlay._upper_float)
        if steps:
            out["tNote"] = ("T = TBase + rotations * tPerRotation + design.catalyst.T: the measured census with each "
                            "approximated role's PolicyQFT(w) replaced (the driver), each designed family substituted "
                            "(qft_overlay.price_design) and each catalytic phase-product step's leaves replaced by additions "
                            "into the shared gradient; tPerRotation divides the pool less ALL ledgers (the driver's "
                            "allowance, the families' and the steps' allowances) and the gradient's preparation once over "
                            "that joint total")
            out["qubitsNote"] += ("; plus the design's catalyst register, its sites' workspace (qft_overlay.site_excess) and "
                                  "the CMA leaf's transient")
        else:
            out["tNote"] = ("T = TBase + rotations * tPerRotation + design.catalyst.T: the measured census with each "
                            "approximated role's PolicyQFT(w) replaced (the driver) and each designed family substituted "
                            "(qft_overlay.price_design); tPerRotation divides the pool less BOTH ledgers (the driver's "
                            "allowance, the families' allowances) and the gradient's preparation once over that joint total")
            out["qubitsNote"] += "; plus the design's catalyst register and its sites' workspace (qft_overlay.site_excess)"
        out["budget"]["synthesisBudget"] = str(div["rest"])
        out["budget"]["ledger"]["synthesis"] = float(div["rest"])
    return out


# ============================================================================ the hybrid route (measured or coherent)
def check_hybrid_slots(h: Dict[str, Any], phase_plan: Dict[str, Dict[str, Any]]) -> Dict[str, Dict[str, int]]:
    """Per policy, not per template: each step's rotation sites on the hybrid's census slots equal the reference step's
    census (`sitesRemoved` + `rotationSites`), and its calls equal the rounds. The hybrid's R1/R2/R5 are the reference's
    Step 1/2/5 macros; this asserts it for the submitted policy before the step's patch is applied to the hybrid."""
    R = int(h["rounds"])
    out = {}
    for step, p in phase_plan.items():
        need(step in HYBRID_STEP_SLOT, "R:cmp-step4-method",
             f"a catalytic {step} names the scratch comparator's work x scratch product, which the hybrid removes; "
             "beside the hybrid catalytic steps take Steps 1, 2 and 5")
        rows = [r for r in h["census"] if r["slot"] == HYBRID_STEP_SLOT[step]]
        need(rows, "R:hybrid-census", f"the hybrid's {step} has no census row")
        sites = sum(R * int(r["perRound"]) * int(r["rotations"]) for r in rows)
        calls = sum(R * int(r["perRound"]) for r in rows)
        total = int(p["sitesRemoved"]) + int(p.get("rotationSites", 0))
        need(sites == total and calls == int(p["calls"]), "R:hybrid-census",
             f"the hybrid's {step} holds {sites} rotation sites in {calls} calls, the reference's {step} census "
             f"{total} in {p['calls']}: the two are not the same product, so the step is not priced beside the hybrid")
        out[step] = {"sites": sites, "calls": calls}
    return out


def project_hybrid(policy, coherent, bound, design, *, project_fn=None) -> Dict[str, Any]:
    """The hybrid run (`bound`, measured or coherent) with catalytic Steps 1, 2 and 5 (`design`'s steps; its families, if
    any, are `bound.design`'s and are refused here). The hybrid projection is priced first for its census and layout
    (`project_fn`: `comparator_overlay.project`, or a fork of it); the steps' claims join ITS claims and the pool is
    divided once, so with no steps this is that projection, bit for bit. Catalytic steps are semiclassical-only, as on the
    reference run. Raises `StepsRefused` or the projection's own refusals."""
    from . import comparator_overlay as co
    fa = _fa()
    project_fn = project_fn or co.project
    h = project_fn(policy, coherent, bound)
    steps = phase_overlay.parse_phase(design) if design else {}
    if not steps:
        return h
    need(bound.readout == "measured", "R:semiclassical",
         "a catalytic phase-product step is priced beside the semiclassical readout only; the coherent hybrid is refused "
         "rather than priced without it")
    need(set(design) <= set(phase_overlay.STEPS), "R:cmp-step4-method",
         f"the hybrid's design is the bound census's own; the steps' design names {sorted(set(design) - set(phase_overlay.STEPS))}")
    need(h["budget"]["delta"] == DESIGN_DELTA, "R:design-delta",
         f"a catalytic step is qualified at delta {DESIGN_DELTA} only, not {h['budget']['delta']}")
    for step in steps:
        need(step in HYBRID_STEP_SLOT, "R:cmp-step4-method",
             f"a catalytic {step} names the scratch comparator's work x scratch product, which the hybrid removes; beside "
             "the hybrid catalytic steps take Steps 1, 2 and 5")
    phase_plan = plan_steps(policy, coherent, design)
    check_hybrid_slots(h, phase_plan)
    st_claimed, st_bounds, st_w = step_claims(phase_plan)
    d_base, d_rot = census_delta(phase_plan)
    led = h["budget"]["ledger"]
    b_ct, b_cmp = Fraction(led["hybridCT"]), Fraction(led["comparator"])
    fam_claimed = Fraction(h["budget"]["allowances"])
    fam_bounds = sum((Fraction(v) for v in led["qftFamilies"].values()), Fraction(0))
    catalytic = h["catalyst"] is not None
    b_fam = int(h["catalyst"]["b"]) if catalytic else 0
    # The hybrid's own division is reproduced first from its own claims: the ledger below is the same arithmetic plus the
    # steps', and a hybrid projection whose division this arithmetic does not reproduce is refused, not patched.
    own = divide(coherent["delta"], int(h["rotations"]), claimed=fam_claimed + b_ct + b_cmp,
                 bounds=fam_bounds + b_ct + b_cmp, catalytic=catalytic, identity=bool(h["identity"]))
    need(own["rate"] == h["tPerRotation"] and own["eps"] == h["eps"], "R:ledger",
         "the one-division ledger does not reproduce the hybrid projection's own division")
    base, rotations = int(h["TBase"]) + d_base, int(h["rotations"]) - d_rot
    need(base >= 0 and rotations >= 1, "R:hybrid-census", f"invalid census ({base}, {rotations})")
    div = divide(coherent["delta"], rotations, claimed=fam_claimed + b_ct + b_cmp + st_claimed,
                 bounds=fam_bounds + b_ct + b_cmp + st_bounds, catalytic=True)
    b = max(b_fam, st_w)
    users = f"hybrid families {sorted(h['families'])} and phase-product steps {sorted(phase_plan)}"
    prep_t = catalyst_cost(b, div["prep"], users)
    T = base + rotations * div["rate"] + prep_t
    # qubits: the hybrid's own timeline, with each step's CMA leaf on its slot's term
    tl = h["timeline"]
    terms = dict(tl["terms"])
    designed = dict(tl["designedTerms"])
    leaf = {HYBRID_STEP_SLOT[s]: p["leafQubits"] for s, p in phase_plan.items()}
    new_terms = dict(designed)
    for slot, qubits in leaf.items():
        need(slot in terms, "R:qubits", f"the hybrid's timeline has no term {slot!r}")
        new_terms[slot] = designed[slot] + qubits
    sites = dict(terms)
    if bound.readout == "coherent":
        sites["exponent"] = int(bound.exponent_qft_peak)
    peak = max(sites.values())
    # `comparator_overlay.project` measures its families' workspace against the native peak; the families' workspace is
    # already inside `designedTerms`, so the combined excess is the new maximum over the design's terms less that peak.
    excess = max(0, max(new_terms.values()) - peak)
    for step, p in phase_plan.items():
        p["phase"] = HYBRID_STEP_SLOT[step]
        p["phaseExtra"] = int(terms[HYBRID_STEP_SLOT[step]])
    qubits = bound.base + bound.peak_extra + excess + b
    layout = dict(h["layout"])
    layout["registers"] = {k: v for k, v in layout["registers"].items() if k != "catalyst"}
    layout["registers"]["catalyst"] = b
    layout["total"] = layout["staticTotal"] + b + excess
    catalyst = {"backend": "catalytic", "families": sorted(h["families"]), "b": b, "registerQubits": b,
                "prepBudget": str(div["prep"]), "prepRotations": b - 3, "prepT": prep_t, "T": prep_t,
                "phaseSteps": sorted(phase_plan),
                "bRule": "b = max over the catalytic members of k_max + 1 (the a = -M member contributes n = w - v), and at "
                         "least every catalytic phase-product step's W"}
    out = dict(h)
    out.update({
        "pricingRule": RULE, "ruleSha256": rule_fingerprint(),
        "componentRules": {**h["componentRules"], "steps": rule_fingerprint(), "phase": phase_overlay.rule_fingerprint()},
        "T": T, "TBase": int(base), "rotations": int(rotations), "tPerRotation": div["rate"], "eps": div["eps"],
        "timeline": {**tl, "designedTerms": new_terms},
        "qubits": qubits, "workspaceQubits": excess, "catalystQubits": b, "layout": layout, "catalyst": catalyst,
        "identity": False,
        "budget": {"delta": div["delta"], "reserved": h["budget"]["reserved"], "pool": str(div["pool"]),
                   "allowances": str(fam_claimed + st_claimed), "prepBudget": str(div["prep"]),
                   "synthesisBudget": str(div["rest"]), "phaseAllowances": str(st_claimed),
                   "ledger": {**led, "gradientPrepare": str(div["prep"]),
                              "synthesis": str(rotations * Fraction(div["eps"])), "total": str(div["total"]),
                              "phaseApproximation": str(st_bounds)}},
        "phaseSteps": phase_overlay.block_of(phase_plan, qft_overlay._upper_float),
    })
    return out


def project_primitive_hybrid(policy, coherent, bound, selection, *, keep_rs=()) -> Dict[str, Any]:
    """catalyticB2 on the HRS-PP-hybrid run beside catalytic Steps 1, 2 and 5 (`bound.phase_steps`): a step wins its slot's
    sites (its leaves become additions into the shared gradient, `project_hybrid`'s patch) and B2 owns the step's residual
    leaves and every other PhaseProduct-leaf rotation of the hybrid. It starts from `full_board_primitive.project_hybrid`
    on the same run without the steps (called, not restated): the steps' removed sites leave B2's census, their census
    patch joins the base, their allowances join the claims and the gradient is sized once (`max(b_f, b2)`, b_f at least
    every step's W); each step's CMA leaf is charged on its slot's term. Semiclassical only, at DESIGN_DELTA, as the
    steps beside the hybrid without a primitive."""
    from . import comparator_overlay as co, full_board_primitive as fbp
    design = getattr(bound, "phase_steps", None) or {}
    steps = phase_overlay.parse_phase(design) if design else {}
    need(steps, "R:primitive-sites", "no catalytic phase-product step beside the hybrid")
    need(bound.readout == "measured", "R:semiclassical",
         "a catalytic phase-product step is priced beside the semiclassical readout only")
    for step in steps:
        need(step in HYBRID_STEP_SLOT, "R:cmp-step4-method",
             f"a catalytic {step} names the scratch comparator's work x scratch product, which the hybrid removes; beside "
             "the hybrid catalytic steps take Steps 1, 2 and 5")
    need(not (set(keep_rs) & set(steps)), "R:fallback-catalytic-step",
         f"the phase-product step(s) {sorted(set(keep_rs) & set(steps))} are catalytic and also kept as rotations")
    b2 = fbp.project_hybrid(policy, coherent, bound, selection, keep_rs=keep_rs)
    need(b2["budget"]["delta"] == DESIGN_DELTA, "R:design-delta",
         f"a catalytic step is qualified at delta {DESIGN_DELTA} only, not {b2['budget']['delta']}")
    h = co.project(policy, coherent, bound)
    phase_plan = plan_steps(policy, coherent, design)
    check_hybrid_slots(h, phase_plan)
    bearing = list(b2["timeline"]["b2Bearing"])
    for step in phase_plan:
        need(HYBRID_STEP_SLOT[step] in bearing, "R:primitive-sites",
             f"the hybrid's {step} slot holds no catalyticB2 site, so the step has nothing to win from it")
    removed = sum(int(p["sitesRemoved"]) for p in phase_plan.values())
    d_base, d_rot = census_delta(phase_plan)
    need(d_rot == removed, "R:primitive-sites", "the steps' census patch is not the sites they remove")
    sites = int(b2["b2Sites"]) - removed
    rotations = int(b2["rotations"]) - d_rot
    rs = rotations - sites
    need(rs == int(b2["rsRotations"]) and sites >= 1, "R:primitive-sites",
         "the steps moved rotations the primitive does not kick")
    st_claimed, st_bounds, st_w = step_claims(phase_plan)
    claimed = Fraction(b2["budget"]["claimed"]) + st_claimed
    b_f = max(int(b2["catalyst"]["bFamilies"] or 0), st_w)
    d = fbp.divide(coherent["delta"], sites=sites, rs_rotations=rs, claimed=claimed, b_f=b_f)
    base = int(b2["TBase"]) + d_base
    T = base + sites * d["perSiteT"] + rs * d["rate"] + d["prepT"]
    terms = dict(b2["timeline"]["designedTerms"])
    for step, p in phase_plan.items():
        slot = HYBRID_STEP_SLOT[step]
        need(slot in terms, "R:qubits", f"the hybrid's timeline has no term {slot!r}")
        terms[slot] = int(terms[slot]) + int(p["leafQubits"])
        p["phase"], p["phaseExtra"] = slot, int(h["timeline"]["terms"][slot])
    full_slots = {HYBRID_STEP_SLOT[s] for s, p in phase_plan.items() if not int(p.get("rotationSites", 0))}
    bearing = [k for k in bearing if k not in full_slots]
    with_carries = {k: int(v) + (d["carries"] if k in bearing else 0) for k, v in terms.items()}
    new_peak = max([int(bound.peak_extra) + int(h["workspaceQubits"]), *with_carries.values()])
    qubits = int(bound.base) + new_peak + d["registerQubits"]
    layout = dict(b2["layout"])
    layout["registers"] = dict(layout["registers"], catalyst=d["registerQubits"])
    layout["total"] = layout["staticTotal"] + d["registerQubits"] + int(h["workspaceQubits"])
    catalyst = fbp._catalyst_json(d, b_f, list(b2["catalyst"]["users"]) + sorted(phase_plan))
    catalyst["phaseSteps"] = sorted(phase_plan)
    ledger = {k: v for k, v in b2["budget"]["ledger"].items()
              if k in ("hybridCT", "comparator", "qftFamilies")}
    ledger.update(phaseApproximation=str(st_bounds), phaseAllowances=str(st_claimed))
    rows = [dict(r) for r in b2["sites"]]
    out = dict(b2)
    out.update({
        "componentRules": {**b2["componentRules"], "steps": rule_fingerprint(), "phase": phase_overlay.rule_fingerprint()},
        "T": T, "rankedT": T, "tDeterministic": T, "TBase": base, "rotations": rotations, "b2Sites": sites,
        "b2SiteT": d["perSiteT"], "b2T": sites * d["perSiteT"], "rsRotations": rs, "tPerRotation": d["rate"],
        "eps": d["eps"], "sites": rows, "catalyst": catalyst, "budget": fbp._budget_json(d, ledger),
        "timeline": {**b2["timeline"], "designedTerms": terms, "withB2": with_carries, "b2Bearing": bearing,
                     "newPeakExtra": new_peak},
        "workspaceQubits": new_peak - int(bound.peak_extra), "catalystQubits": d["registerQubits"], "qubits": qubits,
        "layout": layout, "phaseSteps": phase_overlay.block_of(phase_plan, qft_overlay._upper_float),
        "stepsRemovedSites": removed,
        "tNote": "T = TBase + b2Sites * b2SiteT + rsRotations * tPerRotation + catalyst.prepT; the catalytic steps' leaves are "
                 "additions into the shared gradient (TBase), B2 owns every other PhaseProduct-leaf rotation of the hybrid",
    })
    return out


# ============================================================================ the document's steps (hybrid, B2)
class StrippedDocument(dict):
    """A compiled export without its catalytic steps (the hybrid binder reads QFT families only), carrying the steps it set
    aside as `phase_steps` (a flat design `{step: {backend, max_error[, max_leaf_bits]}}`) for the bind that follows."""
    phase_steps: Optional[Dict[str, Any]] = None


def split_selection(selection, *, keep_rs: bool = False) -> Tuple[Any, Dict[str, Any], Tuple[str, ...]]:
    """`(selection without its catalytic and explicit Ross-Selinger steps, catalytic steps, explicit RS steps)` for a raw
    compiled `submitted_full_run` selection. Nothing else is touched: the families, the synthesis methods and the other
    steps stay for their own converters. A selection with none of the two is returned itself. With `keep_rs` the explicit
    Ross-Selinger steps are reported but left in the selection (`fallback_overlay.split_rotations` records them as the
    per-site default, which keeps a global method off them)."""
    import copy
    body = selection.get("design") if isinstance(selection, dict) else None
    pp = body.get("phase_product") if isinstance(body, dict) else None
    if not isinstance(pp, dict):
        return selection, {}, ()
    steps, rs = {}, []
    for step in phase_overlay.STEPS:
        value = pp.get(step)
        if isinstance(value, dict) and value.get("backend") == "catalytic":
            steps[step] = copy.deepcopy(value)
        elif isinstance(value, dict) and value == {"backend": "ross_selinger"}:
            rs.append(step)
    if not steps and not rs:
        return selection, {}, ()
    out = copy.deepcopy(selection)
    inner = out["design"]
    for step in list(steps) + ([] if keep_rs else rs):
        del inner["phase_product"][step]
    if not inner["phase_product"]:
        del inner["phase_product"]
    return out, steps, tuple(rs)


def _has_body(selection) -> bool:
    body = selection.get("design") if isinstance(selection, dict) else None
    return isinstance(body, dict) and any(body.get(k) for k in ("qft", "phase_product", "synthesis"))


def design_of_steps(steps: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """The flat step design (`full_run_design.design_of`'s own value rules, so one validator) of the catalytic steps a split set aside."""
    from . import full_run_design
    if not steps:
        return None
    try:
        return full_run_design.design_of({"schema": full_run_design.SELECTION_SCHEMA, "design": {
            "schema": full_run_design.DESIGN_SCHEMA, full_run_design.PHASE_KEY: steps}})
    except ValueError as error:
        refuse("R:qft-design", str(error))


def strip_document(document, *, hybrid: bool):
    """`fallback_overlay.strip_document` with, beside the HRS-PP-hybrid, the catalytic steps 1, 2 and 5 set aside too: the
    stripped document is a `StrippedDocument` carrying them as `phase_steps`. With no catalytic step this IS
    `fallback_overlay.strip_document`, bit for bit; off the hybrid it always is. Step 4 beside the hybrid is refused
    (`R:cmp-step4-method`): on the hybrid it is a different product."""
    from . import fallback_overlay as fo
    if not hybrid or not isinstance(document, dict) or "submitted_full_run" not in document:
        return fo.strip_document(document, hybrid=hybrid)
    # freeing:integration begin -- beside the hybrid the synthesis split is hybrid_compose's (a Step 4 method is kept, A2)
    from . import hybrid_compose as hc_
    remainder, steps, _rs = split_selection(document["submitted_full_run"], keep_rs=True)
    if not steps:
        return hc_.strip_document(document, hybrid=hybrid)
    # freeing:integration end
    need("step4" not in steps, "R:cmp-step4-method",
         "a catalytic step4 names the scratch comparator's work x scratch product, which the hybrid removes; beside the "
         "hybrid catalytic steps take Steps 1, 2 and 5")
    need(document.get("submitted_readout") == "semiclassical", "R:semiclassical",
         "a catalytic phase-product step beside the HRS-PP-hybrid is priced on the semiclassical readout only: the coherent "
         "readout refuses it")
    flat = design_of_steps(steps)
    doc = dict(document)
    if _has_body(remainder):
        doc["submitted_full_run"] = remainder
    else:
        del doc["submitted_full_run"]
    out, rotations = hc_.strip_document(doc, hybrid=True)    # freeing:integration
    out = StrippedDocument(out)
    out.phase_steps = flat
    return out, rotations


def attach_steps(bound, document):
    """`bound` carrying the catalytic steps `strip_document` set aside from `document` (None when it set none): the one object
    `hybrid_project` prices. Returns `bound` itself."""
    steps = getattr(document, "phase_steps", None)
    if steps:
        bound.phase_steps = steps
    return bound


def hybrid_project(policy, coherent, bound, *, project_fn=None, **kwargs):
    """`comparator_overlay.project` for a bound hybrid; with catalytic steps on it (`attach_steps`) `project_hybrid`. Without
    them it is that call exactly. `project_fn` (freeing:integration) is the projection under the steps: the dispatcher
    `hybrid_compose.project` at the integration, whose answer is the old module's own for every shape it accepts."""
    from . import comparator_overlay as co
    steps = getattr(bound, "phase_steps", None)
    if not steps:
        return (project_fn or co.project)(policy, coherent, bound, **kwargs)
    need(not kwargs, "R:hybrid-selection", "a hybrid bound with catalytic steps carries its own design and route")
    return project_hybrid(policy, coherent, bound, steps, project_fn=project_fn)


# ============================================================================ catalyticB2 beside catalytic steps (reference run)
def _reference_step_parts(coherent) -> Dict[str, int]:
    """`{step: rotations}` of the reference multiplier's four step parts, off the frozen coherent census."""
    from . import fallback_overlay as fo
    out = {s: 0 for s in phase_overlay.STEPS}
    for part in coherent["parts"]:
        step = fo.reference_step_of(coherent, part)
        if step is not None:
            out[step] += int(part["rotations"])
    return out


def project_primitive(policy, coherent, selection, *, design=None, measured: bool = False, keep_rs=()) -> Dict[str, Any]:
    """catalyticB2 on the reference run beside catalytic phase-product steps: a step wins its sites (its leaves become
    additions into the shared gradient, `phase_overlay`'s patch) and B2 owns every other PhaseProduct-leaf rotation, the
    residual leaves of a step with a leaf-width cutoff included. ONE census, ONE division of the pool: the steps'
    allowances join the families' as claims, the gradient is sized once (`max(b_f, b2)`, b_f at least every step's W), and
    each step's CMA leaf is charged on its own phase. `keep_rs` as `full_board_primitive.project_reference`'s (QFT
    families and steps a synthesis method or an explicit Ross-Selinger line keeps as rotations).

    Without a catalytic step this is `full_board_primitive.project_reference` itself (called, not restated). A catalytic
    step that is also in `keep_rs` is refused (`R:fallback-catalytic-step`): a step is one construction."""
    from . import full_board_primitive as fbp, fallback_overlay as fo
    steps = steps_of(design)
    if not steps:
        return fbp.project_reference(policy, coherent, selection, design=design, measured=measured, keep_rs=keep_rs)
    fa = _fa()
    fbp._check(fa, coherent)
    primitive = fbp.primitive_of(selection)
    need(not (set(keep_rs) & set(steps)), "R:fallback-catalytic-step",
         f"the phase-product step(s) {sorted(set(keep_rs) & set(steps))} are catalytic and also kept as rotations")
    families = families_of(design)
    from . import readout_qft_overlay
    plan = readout_qft_overlay.check_design_under_readout(families) if measured else qft_overlay.parse_design(families)
    delta_key = [k for k, v in DELTA_VALUES.items() if v == coherent["delta"]][0]
    need(delta_key == DESIGN_DELTA, "R:design-delta",
         f"a catalytic phase-product step is qualified at delta {DESIGN_DELTA} only, not {delta_key}")
    designed = sorted(f for f, v in plan.items() if v[:2] != ("ross_selinger", "exact"))
    phase_plan = plan_steps(policy, coherent, design)
    if measured:
        rm = readout_overlay.project(policy, coherent)
        base0, rot0, peak_extra, q0 = int(rm["TBase"]), int(rm["rotations"]), int(rm["peakExtra"]), int(rm["qubits"])
        skip = int(rm["rounds"])
    else:
        base0, rot0 = int(coherent["T_base"]), int(coherent["rotations"])
        peak_extra, q0, skip = int(coherent["peak_extra"]), int(coherent["qubits_peak"]), None
    try:
        j = qft_overlay.price_design(policy, coherent, plan, base=base0, rotations=rot0, peak_extra=peak_extra,
                                     skip_width=skip, phase_plan=phase_plan)
    except qft_overlay.QftOverlayRefused as error:
        refuse("R:qft-design", str(error))
    base, rotations = int(j["TBase"]), int(j["rotations"])
    widths = coherent["widths"]
    designed_widths = {int(qft_overlay.FAMILY_WIDTH[f](widths)): f for f in designed}
    kept = set(keep_rs)
    need(kept <= set(qft_overlay.FAMILY_WIDTH) | set(fbp.REFERENCE_STEPS), "R:primitive-expected",
         f"the expected-T scopes {sorted(kept)} must be QFT families or the steps {list(fbp.REFERENCE_STEPS)}")
    kept_widths = {int(qft_overlay.FAMILY_WIDTH[f](widths)) for f in kept if f in qft_overlay.FAMILY_WIDTH and f not in designed}
    kept_steps = {f for f in kept if f in fbp.REFERENCE_STEPS}
    step_parts = _reference_step_parts(coherent)
    residual = 0
    for step, p in phase_plan.items():
        need(step_parts[step] == int(p["sitesRemoved"]) + int(p.get("rotationSites", 0)), "R:primitive-sites",
             f"the {step} census holds {step_parts[step]} rotations, the step's plan {p['sitesRemoved']} removed and "
             f"{p.get('rotationSites', 0)} kept")
        residual += int(p.get("rotationSites", 0))
    kept_rotations, sites, rows = 0, residual, []
    for step, p in phase_plan.items():
        if int(p.get("rotationSites", 0)):
            rows.append({"part": f"{step} residual leaves", "site": "phase_product", "xw": None, "count": 1,
                         "b2Sites": int(p["rotationSites"])})
    for p in coherent["parts"]:
        step_of = fo.reference_step_of(coherent, p)
        if step_of in phase_plan:
            continue                                   # a catalytic step: its leaves are additions, its residual is counted above
        if (p["site"] == "qft" and int(p["xw"]) in kept_widths) or step_of in kept_steps:
            kept_rotations += int(p["rotations"])
            continue
        if p["site"] in fbp.REFERENCE_PP_SITES or (p["site"] == "qft" and int(p["xw"]) not in designed_widths
                                                   and int(p["xw"]) != skip):
            sites += int(p["rotations"])
            rows.append({"part": p["part"], "site": p["site"], "xw": p["xw"], "count": p["count"],
                         "b2Sites": int(p["rotations"])})
    rs = rotations - sites
    expected_rs = (skip - 1 if measured else 0) + kept_rotations + sum(
        int(e.get("bandedRotations", 0)) * int(e["count"]) for e in j["families"].values() if e.get("construction") == "banded")
    need(rs == expected_rs, "R:primitive-sites",
         f"the census's Ross-Selinger remainder {rs} is not the feed-forward, kept and banded rotations {expected_rs}")
    st_claimed, st_bounds, st_w = step_claims(phase_plan)
    claimed = sum((Fraction(e["allowance"]) for f, e in j["families"].items() if f in designed), Fraction(0)) + st_claimed
    b_f = max(int(j["catalyst"]["b"]) if j["catalyst"] else 0, st_w)
    d = fbp.divide(coherent["delta"], sites=sites, rs_rotations=rs, claimed=claimed, b_f=b_f)
    T = base + sites * d["perSiteT"] + rs * d["rate"] + d["prepT"]
    native = qft_overlay._site_extras(fa, policy, coherent, measured)
    need(max(native.values()) == peak_extra, "R:qubits", "the live-qubit timeline does not reproduce the run's peak extra")
    terms = dict(native)
    for f, e in j["families"].items():
        if f in designed:
            terms[f] = max(terms[f], 1) if e.get("construction") == "banded" else int(e["workspaceQubits"])
    leaf = {phase_overlay.STEP_PHASE[s]: p["leafQubits"] for s, p in phase_plan.items()}
    for phase, q in leaf.items():
        terms[phase] = native[phase] + q
    full_steps = {phase_overlay.STEP_PHASE[s] for s, p in phase_plan.items() if not int(p.get("rotationSites", 0))}
    bearing = [k for k in terms if (k in fbp.REFERENCE_PP_PHASES and k not in full_steps)
               or (isinstance(k, str) and k not in designed)]
    with_carries = {k: terms[k] + (d["carries"] if k in bearing else 0) for k in terms}
    new_peak = max(with_carries.values())
    extra = max(0, new_peak - peak_extra)
    qubits = q0 + d["registerQubits"] + extra
    for step, p in phase_plan.items():
        p["phase"] = phase_overlay.STEP_PHASE[step]
        p["phaseExtra"] = native[p["phase"]]
    catalyst = fbp._catalyst_json(d, b_f, ["b2"] + j["catalysed"] + sorted(phase_plan))
    catalyst["phaseSteps"] = sorted(phase_plan)
    return {
        "mode": "full-board-primitive-reference-" + ("measured" if measured else "coherent"), "pricingRule": RULE,
        "ruleSha256": rule_fingerprint(), "componentRules": {**fbp.component_rules(), "steps": rule_fingerprint(),
                                                            "phase": phase_overlay.rule_fingerprint()},
        "epoch": EPOCH, "primitive": primitive, "backend": selection["backend"], "board": "full", "tKind": "deterministic",
        "rankedTKind": "deterministic", "T": T, "rankedT": T, "tDeterministic": T, "TBase": base, "rotations": rotations,
        "b2Sites": sites, "b2SiteT": d["perSiteT"], "b2T": sites * d["perSiteT"], "rsRotations": rs,
        "tPerRotation": d["rate"], "eps": d["eps"], "siteRule": fbp.SITE_RULE, "sites": rows, "families": j["families"],
        "substituted": designed, "catalyst": catalyst,
        "budget": fbp._budget_json(d, {"qftFamilies": {f: j["families"][f]["allowance"] for f in designed},
                                       "phaseApproximation": str(st_bounds), "phaseAllowances": str(st_claimed)}),
        "timeline": {"native": {str(k): v for k, v in native.items()}, "withB2": {str(k): v for k, v in with_carries.items()},
                     "b2Bearing": [str(k) for k in bearing], "peakExtra": peak_extra, "newPeakExtra": new_peak},
        "workspaceQubits": extra, "catalystQubits": d["registerQubits"], "qubits": qubits, "qubitRule": fbp.QUBIT_RULE,
        "tNote": "T = TBase + b2Sites * b2SiteT + rsRotations * tPerRotation + catalyst.prepT; the catalytic steps' leaves are "
                 "additions into the shared gradient (TBase), B2 owns every other PhaseProduct-leaf rotation",
        "phaseSteps": phase_overlay.block_of(phase_plan, qft_overlay._upper_float), "keptScopes": sorted(keep_rs),
    }


# ============================================================================ synthesis methods beside catalyticB2 (steps, RS overrides)
def _rs_kept(prim, rotations) -> Tuple[str, ...]:
    """The scopes the primitive projection kept as rotations that no synthesis method names: the explicit Ross-Selinger steps."""
    from . import full_board_primitive as fbp
    methods = set(fbp.kept_scopes(rotations))
    return tuple(sorted(set(prim.get("keptScopes", [])) - methods))


def _coherent_hybrid(view_full) -> bool:
    """Whether the primitive projection sits on the HRS-PP-hybrid beside the coherent readout (the route `full_leaf_overlay` names `hybrid-coherent`)."""
    return "hybrid" in view_full and view_full["hybrid"].get("mode") != "hrs-pp-hybrid-measured"


def _methods_without_global(policy, coherent, view_full, rotations) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    """`full_board_primitive.expected_with` (synthesis methods on QFT families and steps, no global method), with the route of the run named from the
    hybrid's own mode. `full_board_primitive.expected_with` labels every hybrid `hybrid-measured`; the coherent hybrid's price re-derives under its own
    label, so beside the coherent hybrid this is that function's body with `hybrid-coherent`, and on every other run it IS that function (its bytes and
    its published rule are untouched)."""
    from . import expected_t, fallback_overlay as fo, full_board_primitive as fbp
    if not _coherent_hybrid(view_full):
        return fbp.expected_with(policy, coherent, view_full, rotations)
    prim = view_full["primitive"]
    rotations = dict(rotations or {})
    need(prim["primitive"] == "catalyticB2", "R:primitive-expected", "only catalyticB2 is a full-board primitive")
    assert rotations.get(fo.GLOBAL, fo.DEFAULT) == fo.DEFAULT       # both callers hold this: a global method is `full_leaf_overlay.expected_with`'s
    need(fbp.kept_scopes(rotations) == list(prim.get("keptScopes", [])), "R:primitive-expected",
         f"the synthesis scopes {fbp.kept_scopes(rotations)} are not the ones the primitive projection kept as rotations "
         f"({prim.get('keptScopes')})")
    route = "hybrid-coherent"
    census = view_full["hybrid"]
    named = {k: v for k, v in rotations.items() if k != fo.GLOBAL}
    counts = fo.sites_of(coherent, census, named, route=route)
    base = {"T": prim["T"], "qubits": prim["qubits"], "rotations": prim["rsRotations"],
            "tPerRotation": prim["tPerRotation"], "eps": prim["eps"], "budget": prim["budget"], "mode": prim["mode"]}
    kept = sum(int(c["rotations"]) for c in counts.values() if c["method"] != fo.DEFAULT)
    need(kept <= int(prim["rsRotations"]), "R:primitive-expected",
         f"the synthesis scopes' {kept} rotations are not among the primitive projection's {prim['rsRotations']} "
         "Ross-Selinger rotations")
    detail = fo.project(base, counts, route=route)
    block = expected_t.compose({"T": base["T"], "qubits": base["qubits"]}, fo.terms(detail))
    need(abs(block["T"] - detail["tExpected"]) <= 1e-9 * detail["tExpected"] and block["qubits"] == detail["qubits"],
         "R:fallback-census", "the published terms do not reproduce the priced expected T")
    return block, fo.synthesis_of(detail, rotations)


def expected_with(policy, coherent, view_full, rotations) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    """`full_leaf_overlay.expected_with` for a primitive projection that may hold catalytic steps and explicit Ross-Selinger
    steps (`project_primitive`, `keep_rs`). With neither it IS that function. Without a global method the methods' terms are
    `full_board_primitive.expected_with`'s on the same projection (the kept Ross-Selinger steps stay at the primitive's
    own rate, so they add no term). With a global method the pair is priced on what is left: the projection's Ross-Selinger
    rotations less the scopes named by a method and the explicit Ross-Selinger steps and families, checked against the run's
    own count of non-leaf rotations (`R:primitive-expected` otherwise). The global method does not reach a catalytic step
    (it has no rotation) nor an explicit Ross-Selinger step (one method per site)."""
    from . import expected_t, fallback_overlay as fo, full_board_primitive as fbp, full_leaf_overlay as flo
    prim = view_full["primitive"]
    rs_steps = _rs_kept(prim, rotations)
    if not rs_steps and not prim.get("phaseSteps"):
        if _coherent_hybrid(view_full) and dict(rotations or {}).get(fo.GLOBAL, fo.DEFAULT) == fo.DEFAULT:
            return _methods_without_global(policy, coherent, view_full, rotations)       # the coherent hybrid names its own route
        return flo.expected_with(policy, coherent, view_full, rotations)
    rotations = dict(rotations or {})
    need(prim["primitive"] == "catalyticB2", "R:primitive-expected", "only catalyticB2 is a full-board primitive")
    need(all(s in phase_overlay.STEPS for s in rs_steps), "R:primitive-expected",
         f"the primitive kept {list(rs_steps)} as rotations, which are not phase-product steps")
    glob = rotations.get(fo.GLOBAL, fo.DEFAULT)
    if glob == fo.DEFAULT:
        narrowed = dict(view_full, primitive=dict(prim, keptScopes=sorted(fbp.kept_scopes(rotations))))
        return _methods_without_global(policy, coherent, narrowed, rotations)
    hybrid = "hybrid" in view_full
    route = ("hybrid-measured" if view_full["hybrid"].get("mode") == "hrs-pp-hybrid-measured" else "hybrid-coherent") \
        if hybrid else "reference-measured"
    census = view_full["hybrid"] if hybrid else (view_full.get("readoutQft") or view_full.get("readout"))
    need(census is not None, "R:fallback-route", "a full-run design is offered beside the semiclassical readout only")
    named = {k: v for k, v in rotations.items() if k != fo.GLOBAL and v != fo.DEFAULT}
    counts = fo.sites_of(coherent, census, named, route=route) if named else {}
    kept = sum(int(c["rotations"]) for c in counts.values())
    explicit = sum(flo._rs_pool_of_explicit(coherent, census, prim, k, hybrid=hybrid)
                   for k, v in rotations.items() if k != fo.GLOBAL and v == fo.DEFAULT and k not in rs_steps)
    if hybrid:
        explicit += sum(int(c["rotations"]) for c in fo.hybrid_step_rotations(census, list(rs_steps)).values()) if rs_steps else 0
    else:
        parts = _reference_step_parts(coherent)
        explicit += sum(parts[s] for s in rs_steps)
    rest = int(prim["rsRotations"]) - kept - explicit
    if hybrid:
        R = int(census["rounds"])
        from . import hybrid_census as hc
        names = (set(rotations) | set(rs_steps)) - {fo.GLOBAL}
        taken = {s for f in names if f in fo.HYBRID_FAMILIES for s in hc.QFT_FAMILY_SLOTS[f]
                 + (hc.QFT_FAMILY_SLOTS["cmpScaled"] if f == "comparator" else ())}
        taken |= {s for st in names if st in fo.STEPS for s in fo.HYBRID_STEP_SLOTS[st]}
        members = {m["slot"] for e in (census.get("families") or {}).values() for m in e["members"]}
        want = R * int(census["core"]["gradientRotations"]) + (R - 1 if route == "hybrid-measured" else 0)
        want += sum(R * int(r["perRound"]) * int(r["rotations"]) for r in census["census"]
                    if r["slot"] not in taken and r["slot"] not in members and r["template"] not in fbp.HYBRID_B2_TEMPLATES)
        want += sum(int(m.get("bandedRotations", 0)) * int(m["count"]) for f, e in (census.get("families") or {}).items()
                    if f not in names for m in e["members"] if m.get("construction") == "banded")
    else:
        want = int(coherent["widths"]["xW"]) - 1 + sum(
            int(e["bandedRotations"]) * int(e["count"]) for f, e in (prim.get("families") or {}).items()
            if f not in rotations and e.get("construction") == "banded")
    need(rest == want and rest >= 0, "R:primitive-expected",
         f"the global method's {rest} rotations are not the run's {want} non-leaf rotations")
    counts[fo.REST] = {"rotations": rest, "method": glob, "construction": "every rotation catalyticB2 does not kick"}
    base = {"T": prim["T"], "qubits": prim["qubits"], "rotations": prim["rsRotations"],
            "tPerRotation": prim["tPerRotation"], "eps": prim["eps"], "budget": prim["budget"], "mode": prim["mode"],
            "catalyst": prim["catalyst"]}
    detail = fo.project(base, counts, route=route)
    block = expected_t.compose({"T": base["T"], "qubits": base["qubits"]}, fo.terms(detail))
    need(abs(block["T"] - detail["tExpected"]) <= 1e-9 * detail["tExpected"] and block["qubits"] == detail["qubits"],
         "R:fallback-census", "the published terms do not reproduce the priced expected T")
    return block, fo.synthesis_of(detail, rotations)


# ============================================================================ E3: an explicit Ross-Selinger family on a catalytic one
def _quiet_hybrid(base, family) -> Dict[str, Any]:
    """The rotations an explicit Ross-Selinger HYBRID family keeps: the census rows of its slots that its designed members do
    not own (a catalytic member has none; a banded member keeps its band). A family with no row is 0, not an error."""
    from . import hybrid_census as hc
    R = int(base["rounds"])
    slots = hc.QFT_FAMILY_SLOTS[family] + (hc.QFT_FAMILY_SLOTS["cmpScaled"] if family == "comparator" else ())
    members = ((base.get("families") or {}).get(family) or {}).get("members", [])
    owned = {m["slot"] for m in members}
    rot = sum(int(m.get("bandedRotations", 0)) * int(m["count"]) for m in members if m.get("construction") == "banded")
    rot += sum(R * int(r["perRound"]) * int(r["rotations"]) for r in base["census"]
               if r["slot"] in slots and r["slot"] not in owned)
    return {"rotations": rot, "construction": "explicit Ross-Selinger"}


def sites_of(coherent, base, rotations, *, route: str) -> Dict[str, Dict[str, Any]]:
    """`fallback_overlay.sites_of`, with an explicit Ross-Selinger HYBRID family whose designed members are catalytic
    counted instead of refused (`R:fallback-catalytic` is for a real method on such a family; an explicit Ross-Selinger line
    names no method, so it only fences the family off from the global method). Everything else, and any run without such a
    family, is `fallback_overlay.sites_of` itself."""
    from . import fallback_overlay as fo
    designed = base.get("families") or {}
    quiet = sorted(f for f, m in rotations.items() if m == fo.DEFAULT and f in fo.HYBRID_FAMILIES
                   and route.startswith("hybrid") and f in designed
                   and any(m_.get("construction") != "banded" or m_.get("a") == "-M" for m_ in designed[f].get("members", [])))
    if not quiet:
        return fo.sites_of(coherent, base, rotations, route=route)
    others = {k: v for k, v in rotations.items() if k not in quiet and k != fo.GLOBAL}
    out = fo.sites_of(coherent, base, others, route=route) if others else {}
    for f in quiet:
        out[f] = dict(_quiet_hybrid(base, f), method=fo.DEFAULT)
    named = sum(int(v["rotations"]) for v in out.values())
    total = int(base["rotations"])
    need(named <= total, "R:fallback-census", f"the named sites' {named} rotations are not part of the run's {total}")
    if rotations.get(fo.GLOBAL, fo.DEFAULT) != fo.DEFAULT:
        out[fo.REST] = {"rotations": total - named, "method": rotations[fo.GLOBAL], "construction": "every other rotation"}
    return out


def priced_of(policy, coherent, view_full, rotations):
    """`fallback_overlay.priced_of` with `sites_of` above (E3). Identical for every run `fallback_overlay.sites_of` prices."""
    from . import expected_t, fallback_overlay as fo
    base = view_full.get("hybrid") or view_full.get("readoutQft") or view_full.get("readout")
    need(base is not None, "R:fallback-route",
         "a full-run design is offered beside the semiclassical readout, or beside the coherent HRS-PP-hybrid")
    if "hybrid" in view_full:
        route = fo.HYBRID_ROUTES.get(view_full["hybrid"].get("mode"))
        need(route is not None, "R:fallback-route", "a hybrid's synthesis price starts from its measured or coherent run")
    else:
        route = "reference-measured"
    detail = fo.project(base, sites_of(coherent, base, dict(rotations), route=route), route=route)
    block = expected_t.compose({"T": base["T"], "qubits": base["qubits"]}, fo.terms(detail))
    need(abs(block["T"] - detail["tExpected"]) <= 1e-9 * detail["tExpected"] and block["qubits"] == detail["qubits"],
         "R:fallback-census", "the published terms do not reproduce the priced expected T")
    return block, fo.synthesis_of(detail, rotations)


# ============================================================================ intake checks beside a driver / a primitive
def _document_steps(printed) -> Dict[str, Any]:
    """The catalytic steps of a compiled export's selection, `{step: value}` (empty for none)."""
    sel = printed.get("submitted_full_run") if isinstance(printed, dict) else None
    return split_selection(sel)[1]


def check_aqft_beside(printed) -> None:
    """`intake_v2.check_aqft_beside` with the catalytic steps admitted (C2): the steps and the driver are priced in one
    division (`project_driver`). Still refused, by the same ids: a synthesis method beside the reference driver
    (`R:aqft-synthesis`); a catalytic Step 4 beside the hybrid (`R:cmp-step4-method`, A1); a catalytic step beside the
    coherent readout (`R:semiclassical`: a step is priced on the measured run). Raises ValueError."""
    if "submitted_full_run" not in printed:
        return
    from . import fallback_overlay, full_run_design
    steps = _document_steps(printed)
    hybrid = printed.get("submitted_comparator") == "HRS-PP-hybrid"
    if steps:
        need(printed.get("submitted_readout") == "semiclassical", "R:semiclassical",
             "an approximate-QFT driver beside a catalytic phase-product step is priced on the semiclassical readout only")
        need(not (hybrid and "step4" in steps), "R:cmp-step4-method",
             "a catalytic step4 beside the HRS-PP-hybrid names the scratch comparator's product, which the hybrid removes")
    selection = full_run_design.selection_of(printed)
    _rest, methods = fallback_overlay.split_rotations(selection, hybrid=hybrid)
    if methods and not hybrid:
        raise ValueError(f"R:aqft-synthesis: an approximate-QFT driver beside a synthesis method ({methods}): the "
                         "methods re-synthesise the run's rotation sites, and the driver's transforms have their own "
                         "rotation inventory and division of the pool; the two are not priced together")


def compiled_aqft(printed):
    """`intake_v2.compiled_aqft` beside catalytic steps (C2): the same recognised driver, checked by `check_aqft_beside`
    above and, on the reference multiplication, against the design's families with the steps set aside (`R:aqft-stacked`
    is the design's own). Without a catalytic step this IS `intake_v2.compiled_aqft`. Raises `Refused`."""
    import intake_v2
    if not isinstance(printed, dict) or intake_v2.AQFT_KEY not in printed or not _document_steps(printed):
        return intake_v2.compiled_aqft(printed)
    from . import aqft_overlay, full_run_design
    try:
        driver = aqft_overlay.parse_driver(printed[intake_v2.AQFT_KEY])
        check_aqft_beside(printed)
        if printed.get(intake_v2.COMPARATOR_KEY) == intake_v2.COMPARATOR_LABEL:
            aqft_overlay.fold_into_hybrid(printed)
        else:
            aqft_overlay.check_reference(driver)
            flat = full_run_design.design_of(full_run_design.selection_of(printed))
            aqft_overlay.design_plan(driver, families_of(flat), printed.get("submitted_readout") == "semiclassical")
    except ValueError as error:
        raise intake_v2.Refused("format", str(error)) from error
    return printed[intake_v2.AQFT_KEY]


#: A primitive beside a catalytic phase-product step AND the HRS-PP-hybrid or the approximate-QFT driver is priced
#: (`project_primitive_hybrid`; `aqft_primitive.project` on `project_driver`'s block). Both sentences are kept for the
#: freed-shape corpus.
PRIMITIVE_STEP_HYBRID_REFUSAL = (
    "R:cmp-catalytic-step: submittedPrimitive beside the HRS-PP-hybrid and a catalytic phase-product step is not priced "
    "(Shor.OptIn.comparatorCatalyticStep): remove submittedPrimitive, or the catalytic step")
PRIMITIVE_STEP_DRIVER_REFUSAL = (
    "R:aqft-catalytic-step: submittedPrimitive beside the approximate-QFT driver and a catalytic phase-product step is not "
    "priced (Shor.OptIn.aqftCatalyticStep): remove submittedPrimitive, the driver, or the catalytic step")


def check_full_board_primitive_beside(document) -> None:
    """`intake_v2.check_full_board_primitive_beside` with a catalytic step admitted beside either priced primitive on the
    reference run (C3: the step wins its sites, the primitive owns the rest: `project_primitive`, and adaptiveB3's re-division
    of it, `full_board_b3.project_reference`); the base check alone, which runs no composition, refuses the pair
    (`R:catalytic-step-primitive`). Beside a catalytic step and a driver the primitive is priced on the driver's block
    (`aqft_primitive`), beside a step and the HRS-PP-hybrid on the hybrid's (`project_primitive_hybrid`). Raises `Refused`."""
    import intake_v2
    if not isinstance(document, dict) or intake_v2.PRIMITIVE_KEY not in document or not _document_steps(document):
        return intake_v2.check_full_board_primitive_beside(document)
    sel = document[intake_v2.PRIMITIVE_KEY]
    if isinstance(sel, dict) and sel.get("backend") in intake_v2.PRIMED_BACKENDS:
        return None
    return intake_v2.check_full_board_primitive_beside(document)


class PrimitiveSelection(dict):
    """A compiled `submitted_primitive` selector (equal, as a dict, to the plain selector) carrying the explicit Ross-Selinger
    steps its document names (`rs_steps`): the primitive's `keep_rs`."""
    rs_steps: Tuple[str, ...] = ()


def carry_rs_steps(selector, compiled):
    """`selector` carrying the explicit Ross-Selinger steps of `compiled`'s selection (H6), or `selector` itself when it has
    none. Only steps are carried: an explicit Ross-Selinger family beside B2 keeps its old reading."""
    if not isinstance(selector, dict):
        return selector
    _rest, _steps, rs = split_selection(compiled.get("submitted_full_run") if isinstance(compiled, dict) else None)
    if not rs:
        return selector
    out = PrimitiveSelection(selector)
    out.rs_steps = tuple(rs)
    return out


def ranked_price_of(full):
    """`mapping.ranked_price_of`, beside a driver panel that carries catalytic steps (C2): such a panel is one this module
    composed (its rule is on the driver block and on its design block), and its ranked price is the driver block's own T and
    qubits, exactly as for a driver panel without steps. Any other panel, and every panel without steps, is
    `mapping.ranked_price_of` itself."""
    from . import mapping
    if not (isinstance(full, dict) and "aqft" in full and mapping._aqft_phase_steps(full)):
        return mapping.ranked_price_of(full)
    block = full["aqft"]
    design = block.get("design") or {}
    need(block.get("pricingRule") == RULE and design.get("phaseSteps") and block.get("T") == design.get("T"),
         "R:aqft-catalytic-step", "an aqft driver panel carries catalytic phase-product steps that this pipeline did not compose")
    prim = full.get("primitive")
    need(prim is None or (prim.get("phaseSteps") and str(prim.get("mode", "")).endswith("-aqft-reference-measured")),
         "R:aqft-catalytic-step", "beside a driver and catalytic steps a full-board primitive is the driver's own projection "
         "(`aqft_primitive.project`), which carries the steps")
    need(prim is not None or "expected" not in full, "R:aqft-catalytic-step",
         "an aqft driver price with catalytic steps carries an expected price only on its full-board primitive")
    view = dict(full, aqft={k: v for k, v in block.items() if k != "design"})
    return mapping.ranked_price_of(view)
