"""The steps-compose substrate: the reduction oracles bit for bit, an independent hand ledger, the new shapes, the mutants.

Every test names the production change in `export_v2/steps_compose.py` that would fail it. The policy is the recorded compiled
semiclassical fixture `readout_submitted_931bbf1` priced by the frozen engine at n = 2048, delta = 1e-2 (the design delta);
the hybrid tests use the shipped template policy of `_hybrid_support`.
"""
from fractions import Fraction
import gzip
from hashlib import sha256
import json
import math
from pathlib import Path

import pytest

from export_v2 import aqft_overlay, comparator_overlay as co, engine, phase_overlay, qft_overlay
from export_v2 import readout_qft_overlay as rq, steps_compose as sc
from intake_v2 import policy_from_document

DATA = Path(__file__).parent / "data"
RULES = Path(__file__).resolve().parents[2] / "starter" / "pack" / "AGENT_RULES.md"
CAT = {"backend": "catalytic", "target": "approximate", "max_error": "25e-5"}
CAT_EXACT = {"backend": "catalytic", "target": "exact"}
QFT3 = {f: CAT for f in ("data", "work", "scratch")}
DRIVER = {"schema": "forshor.aqft-driver/v1", "work": {"choice": "directCT", "t": 45},
          "dataCarry": {"choice": "directCT", "t": 45}}
#: the pack's priced numbers of the three step shapes (README / site: 1,020,219,052,649 / 911,356,757,401 / 871,127,669,212 T)
PACK = {"qft3": 1_020_219_052_649.46, "s2s4": 911_356_757_400.56, "all4": 871_127_669_212.26}


def st(max_error):
    return {"backend": "catalytic", "max_error": max_error}


DESIGNS = {
    "qft3": QFT3,
    "s2s4": {**QFT3, "step2": st("75e-5"), "step4": st("245e-5")},
    "all4": {**QFT3, **{s: st("1e-3") for s in ("step1", "step2", "step4", "step5")}},
    "s125": {s: st("1e-3") for s in ("step1", "step2", "step5")},
    "s2": {"step2": st("75e-5")},
    "none": None,
    "data-rs": {"data": {"backend": "ross_selinger", "target": "approximate", "max_error": "25e-5"}},
}


@pytest.fixture(scope="module")
def priced():
    eng = engine.load()
    compiled = json.loads(gzip.decompress((DATA / "readout_submitted_931bbf1.json.gz").read_bytes()))
    policy = policy_from_document(eng, compiled["document"]).with_widths("exact")
    return policy, eng.fullalg.price_full(policy, 2048, 1e-2, detail=True)


@pytest.fixture(scope="module")
def hybrid():
    import _hybrid_support as hs
    from export_v2 import hybrid_census as hc
    P = hs.template_policy()
    coh = hs.coherent_of("template")
    return P, coh, hc.port_binding(hs.lp_of(P), readout="measured"), hc.port_binding(hs.lp_of(P), readout="coherent")


def _same(x, y):
    skip = ("mode", "pricingRule", "ruleSha256", "componentRules")
    return [k for k in x if k not in skip and x[k] != y.get(k)]


# --------------------------------------------------------------------------- identity of the module


def test_the_module_is_new_and_leaves_every_composed_overlay_alone():
    """The fingerprint is these bytes; it is none of the overlays' (they are imported, never edited, so every price that
    existed keeps its bytes). Production change that would fail this: folding the ledger into a frozen overlay."""
    assert sc.rule_fingerprint() == sha256(Path(sc.__file__).read_bytes()).hexdigest()
    comp = sc.component_rules()
    assert sc.rule_fingerprint() not in comp.values() and len(set(comp.values())) == len(comp)
    from test_operational_pin import READOUT_RULE_SHA256
    assert comp["readout"] == READOUT_RULE_SHA256


def test_every_refusal_id_this_module_can_raise_is_a_named_rule():
    """`emitted_ids` scans git-tracked files: a refusal id absent from AGENT_RULES.md is a CI failure. Production change that
    would fail this: a refusal under a new `R:` id."""
    import re
    ids = set(re.findall(r'"(R:[a-z0-9-]+)"', Path(sc.__file__).read_text()))
    text = RULES.read_text()
    assert ids and all(i in text for i in ids), sorted(i for i in ids if i not in text)


# --------------------------------------------------------------------------- the pure ledger (no engine)


def test_divide_is_the_pool_division_and_refuses_an_overdrawn_pool():
    """`divide` on a hand-built claim: prep = min(pool/10, (pool-claimed)/2), eps = floor(rest/R'), ledger closed.
    Production change that would fail this: prep taken from the wrong base or the allowance not subtracted."""
    pool = Fraction(1, 200)
    claimed = Fraction(3, 1000)
    d = sc.divide(1e-2, 10_000_000, claimed=claimed, bounds=Fraction(2, 1000), catalytic=True)
    assert d["pool"] == pool and d["prep"] == min(pool / 10, (pool - claimed) / 2) == Fraction(1, 2000)
    assert d["rest"] == pool - claimed - d["prep"]
    assert Fraction(d["eps"]) * 10_000_000 <= d["rest"] < (Fraction(d["eps"]) + Fraction(1, 2**60)) * 10_000_000
    assert d["total"] == Fraction(2, 1000) + d["prep"] + 10_000_000 * Fraction(d["eps"]) <= pool
    with pytest.raises(sc.StepsRefused, match="R:budget"):
        sc.divide(1e-2, 10**7, claimed=pool, bounds=Fraction(0), catalytic=True)
    with pytest.raises(sc.StepsRefused, match="R:aqft-budget"):
        sc.divide(1e-2, 10**7, claimed=pool, bounds=Fraction(0), catalytic=True, budget_cls="R:aqft-budget")
    with pytest.raises(sc.StepsRefused, match="R:ledger"):          # bounds beyond the pool close nothing
        sc.divide(1e-2, 10**7, claimed=Fraction(1, 1000), bounds=Fraction(1, 100), catalytic=True)


def test_divide_without_a_catalyst_carves_no_preparation():
    d = sc.divide(1e-2, 10**7, claimed=Fraction(1, 1000), bounds=Fraction(1, 1000), catalytic=False)
    assert d["prep"] == 0 and d["rest"] == Fraction(1, 200) - Fraction(1, 1000)


def test_step_claims_refuses_a_bound_above_its_allowance():
    plan = {"step2": {"allowance": Fraction(1, 1000), "bound": Fraction(2, 1000), "maxError": "1e-3", "W": 20}}
    with pytest.raises(sc.StepsRefused, match="R:ledger"):
        sc.step_claims(plan)
    ok = {"step2": {"allowance": Fraction(1, 1000), "bound": Fraction(1, 1000), "maxError": "1e-3", "W": 20},
          "step5": {"allowance": Fraction(2, 1000), "bound": Fraction(1, 2000), "maxError": "2e-3", "W": 31}}
    assert sc.step_claims(ok) == (Fraction(3, 1000), Fraction(15, 10000), 31)


def test_catalyst_cost_refuses_a_width_below_the_minimum():
    with pytest.raises(sc.StepsRefused, match="R:catalyst"):
        sc.catalyst_cost(qft_overlay.B_MIN - 1, Fraction(1, 2000), "test")


def test_steps_of_and_families_of_split_a_flat_design():
    d = {"data": CAT, "step2": st("1e-3"), "step4": {"backend": "ross_selinger", "target": "exact"}}
    assert list(sc.steps_of(d)) == ["step2"]
    assert sc.families_of(d) == {"data": CAT}
    assert sc.families_of({"step2": st("1e-3")}) is None and sc.families_of(None) is None


# --------------------------------------------------------------------------- the reference route: the reduction oracle


@pytest.mark.slow
@pytest.mark.parametrize("label", list(DESIGNS))
def test_reference_route_equals_readout_qft_overlay_bit_for_bit(priced, label):
    """T, TBase, rotations, eps, qubits, the families, the catalyst and the step blocks equal `readout_qft_overlay.project`
    on every design it prices. Production change that would fail this: any drift of the ledger, the catalyst width or the
    qubit charge from the frozen overlay's."""
    policy, coh = priced
    x, y = rq.project(policy, coh, DESIGNS[label]), sc.project_reference(policy, coh, DESIGNS[label])
    assert _same(x, y) == [] and repr(x["T"]) == repr(y["T"]) and x["qubits"] == y["qubits"]
    assert y["pricingRule"] == sc.RULE and y["ruleSha256"] == sc.rule_fingerprint()


@pytest.mark.slow
@pytest.mark.parametrize("label", list(PACK))
def test_reference_route_reproduces_the_pack_numbers(priced, label):
    """The three published step shapes, to the cent (README / pack). Production change that would fail this: any change of
    the steps' census patch or of the division."""
    policy, coh = priced
    assert round(sc.project_reference(policy, coh, DESIGNS[label])["T"], 2) == PACK[label]


@pytest.mark.slow
def test_hand_ledger_of_a_steps_only_design(priced):
    """The ledger recomputed from the step blocks and exact arithmetic, independent of `divide`: allowance sum carved, prep
    = min(pool/10, (pool-claimed)/2), eps = largest float below rest/R', every bound counted, T = TBase + R' rate + prep T.
    Production change that would fail this: a bound that cancels, a step allowance not carved, a prep taken from the pool."""
    policy, coh = priced
    y = sc.project_reference(policy, coh, DESIGNS["s125"])
    pool = Fraction(1, 200)
    blocks = y["phaseSteps"]["steps"]
    allow = sum(Fraction(b["maxError"]) for b in blocks.values())
    assert Fraction(y["budget"]["phaseAllowances"]) == allow
    prep = min(pool / 10, (pool - allow) / 2)
    assert Fraction(y["budget"]["prepBudget"]) == prep and Fraction(y["budget"]["synthesisBudget"]) == pool - allow - prep
    eps = Fraction(y["eps"])
    assert eps * y["rotations"] <= pool - allow - prep and math.nextafter(float(eps), 1) * y["rotations"] > float(pool - allow - prep) * (1 - 1e-12)
    bound = sum(Fraction(b["bound"]) for b in blocks.values())
    assert bound + prep + y["rotations"] * eps <= pool
    assert y["T"] == y["TBase"] + y["rotations"] * y["tPerRotation"] + y["catalyst"]["T"]
    assert y["catalystQubits"] == y["catalyst"]["b"] == max(b["W"] for b in blocks.values())


@pytest.mark.slow
def test_raising_a_step_allowance_never_lowers_the_synthesis_budget_it_takes(priced):
    """Monotone control: a larger `max_error` carves more from the pool, so eps falls (more rotation cost). Production
    change that would fail this: a division that ignores the steps' allowances."""
    policy, coh = priced
    lo = sc.project_reference(policy, coh, {s: st("2e-4") for s in ("step1", "step2", "step5")})
    hi = sc.project_reference(policy, coh, {s: st("1e-3") for s in ("step1", "step2", "step5")})
    assert Fraction(hi["budget"]["synthesisBudget"]) < Fraction(lo["budget"]["synthesisBudget"]) and hi["eps"] < lo["eps"]


@pytest.mark.slow
def test_mutant_dropping_the_steps_claims_is_caught(priced, monkeypatch):
    """Negative control: with `step_claims` returning no allowance the one division no longer carves the steps; the frozen
    overlay's own division (asserted at every call) disagrees, so the call refuses by name."""
    policy, coh = priced
    real = sc.step_claims
    monkeypatch.setattr(sc, "step_claims", lambda plan: (Fraction(0), Fraction(0), real(plan)[2]))
    with pytest.raises(sc.StepsRefused, match="R:ledger"):
        sc.project_reference(policy, coh, DESIGNS["s125"])


def test_the_reference_refuses_a_foreign_coherent_result():
    with pytest.raises(sc.StepsRefused, match="R:(reference|epoch)"):
        sc._check_reference({"n": 7, "width_rule": "exact", "negate": None, "delta": 1e-2})


# --------------------------------------------------------------------------- the driver route


@pytest.mark.slow
@pytest.mark.parametrize("label,design", [
    ("driver", None),
    ("driver+data-rs", {"scratch": {"backend": "ross_selinger", "target": "approximate", "max_error": "25e-5"}}),
    ("driver+scratch-cat", {"scratch": CAT})])
def test_driver_route_equals_aqft_overlay_without_steps(priced, label, design):
    """Without steps the driver route IS `aqft_overlay.project`: T, qubits, roles, the design block and the Lean claims.
    Production change that would fail this: a drift of the joint division or of the role patch."""
    policy, coh = priced
    x, y = aqft_overlay.project(policy, coh, DRIVER, design), sc.project_driver(policy, coh, DRIVER, design)
    assert _same(x, y) == [] and repr(x["T"]) == repr(y["T"]) and x["qubits"] == y["qubits"]
    if "design" in x:
        assert _same(x["design"], y["design"]) == []


@pytest.mark.slow
def test_driver_beside_steps_charges_prep_carves_the_allowance_and_charges_the_leaf(priced):
    """The dishonest naive unblock prices a steps-only catalyst with preparation 0 (a free gradient), an uncarved allowance
    and no CMA qubits. Here: prep > 0 and exactly the pool rule, the steps' allowances inside the carved claim, the
    CMA leaf in the qubits, and no Lean peak statement. Production change that would fail this: any of the three omissions."""
    policy, coh = priced
    steps = {s: st("5e-4") for s in ("step1", "step2", "step5")}
    y = sc.project_driver(policy, coh, DRIVER, steps)
    b = y["design"]["budget"]
    pool = Fraction(1, 200)
    drv, st_all = Fraction(b["driverAllowance"]), Fraction(b["phaseAllowances"])
    assert st_all == 3 * Fraction(5, 10000) and drv > 0
    prep = Fraction(b["prepBudget"])
    assert prep > 0 and prep == min(pool / 10, (pool - drv - st_all) / 2)
    assert Fraction(b["synthesisBudget"]) == pool - drv - st_all - prep
    assert y["design"]["catalystQubits"] == y["design"]["catalyst"]["b"] >= max(p["W"] for p in y["design"]["phaseSteps"]["steps"].values())
    assert y["qubits"] == y["readoutQubits"] + y["design"]["catalystQubits"] + y["workspaceQubits"]
    assert "peak" not in y["lean"] and y["design"]["catalyst"]["T"] > 0
    base = aqft_overlay.project(policy, coh, DRIVER, None)
    assert y["T"] < base["T"] and y["qubits"] > base["qubits"]          # the steps buy T and cost the register


@pytest.mark.slow
def test_driver_beside_steps_overdrawn_pool_is_refused_by_the_aqft_class(priced):
    """The steps alone fit the pool (0.004999999 < 0.005) and the frozen design pricer accepts them; the driver's own allowance
    (1.8e-7) tips the joint claim over it. Production change that would fail this: the driver's allowance left out of the
    joint claim."""
    policy, coh = priced
    assert sc.project_reference(policy, coh, {"step1": st("1e-3"), "step2": st("1e-3"), "step5": st("2999999e-9")})["T"] > 0
    with pytest.raises(sc.StepsRefused, match="R:aqft-budget"):
        sc.project_driver(policy, coh, DRIVER, {"step1": st("1e-3"), "step2": st("1e-3"), "step5": st("2999999e-9")})


@pytest.mark.slow
def test_driver_beside_a_stacked_family_is_refused(priced):
    """The same transform built twice. Production change that would fail this: dropping `_check_driver_design`."""
    policy, coh = priced
    with pytest.raises(sc.StepsRefused, match="R:aqft-stacked"):
        sc.project_driver(policy, coh, DRIVER, {"work": CAT, "step2": st("1e-3")})


# --------------------------------------------------------------------------- the hybrid route


@pytest.mark.slow
def test_hybrid_without_steps_is_the_comparator_projection(hybrid):
    P, coh, measured, _ = hybrid
    h = co.project(P, coh, measured)
    assert sc.project_hybrid(P, coh, measured, None) == h and sc.project_hybrid(P, coh, measured, {}) == h


@pytest.mark.slow
def test_hybrid_steps_reproduce_the_probe_a1_gain(hybrid):
    """probe_A1: catalytic steps 1/2/5 at 2e-4 each beside the HRS comparator cut T by 1.413% for +130 qubits (4811 -> 4941,
    b = 44), one ledger. The hand ledger below is independent of `divide`. Production change that would fail this: the
    steps' allowances not joined to the comparator's claims, or the leaf not charged on its slot."""
    P, coh, measured, _ = hybrid
    h = co.project(P, coh, measured)
    y = sc.project_hybrid(P, coh, measured, {s: st("2e-4") for s in sc.HYBRID_STEPS})
    assert round(100 * (1 - y["T"] / h["T"]), 3) == 1.413 and (h["qubits"], y["qubits"]) == (4811, 4941)
    assert y["catalystQubits"] == 44 and round(y["T"], 2) == 3978796468273.19
    led = y["budget"]["ledger"]
    pool = Fraction(y["budget"]["pool"])
    claimed = Fraction(y["budget"]["allowances"]) + Fraction(led["hybridCT"]) + Fraction(led["comparator"])
    prep = min(pool / 10, (pool - claimed) / 2)
    assert Fraction(y["budget"]["prepBudget"]) == prep
    assert Fraction(y["budget"]["synthesisBudget"]) == pool - claimed - prep
    assert Fraction(led["total"]) <= pool
    assert y["T"] == y["TBase"] + y["rotations"] * y["tPerRotation"] + y["catalyst"]["T"]
    assert set(y["phaseSteps"]["steps"]) == set(sc.HYBRID_STEPS)
    tl = y["timeline"]
    for step, slot in sc.HYBRID_STEP_SLOT.items():        # each leaf is on its own slot's term, nowhere else
        assert tl["designedTerms"][slot] == h["timeline"]["designedTerms"][slot] + y["phaseSteps"]["steps"][step]["leafQubits"]


@pytest.mark.slow
def test_hybrid_step_slots_are_the_reference_steps_per_policy(hybrid):
    """`check_hybrid_slots` asserts, per policy, that the hybrid's load/subtract/unload rows hold the reference step's sites
    and calls. Negative control: a perturbed census row is refused `R:hybrid-census`."""
    import copy
    P, coh, measured, _ = hybrid
    h = co.project(P, coh, measured)
    plan = sc.plan_steps(P, coh, {s: st("2e-4") for s in sc.HYBRID_STEPS})
    assert set(sc.check_hybrid_slots(h, plan)) == set(sc.HYBRID_STEPS)
    bad = copy.deepcopy(h)
    row = next(r for r in bad["census"] if r["slot"] == "subtract")
    row["rotations"] = int(row["rotations"]) + 1
    with pytest.raises(sc.StepsRefused, match="R:hybrid-census"):
        sc.check_hybrid_slots(bad, plan)


@pytest.mark.slow
def test_hybrid_refuses_step4_the_coherent_readout_and_a_foreign_design(hybrid):
    """Step 4 is a different product on the hybrid; a catalytic step is semiclassical-only; the design is the bound
    census's own. Positive control: steps 1/2/5 are priced."""
    P, coh, measured, coherent = hybrid
    assert sc.project_hybrid(P, coh, measured, {"step1": st("2e-4")})["catalystQubits"] > 0
    with pytest.raises(sc.StepsRefused, match="R:cmp-step4-method"):
        sc.project_hybrid(P, coh, measured, {"step4": st("1e-3")})
    with pytest.raises(sc.StepsRefused, match="R:semiclassical"):
        sc.project_hybrid(P, coh, coherent, {"step1": st("2e-4")})
    with pytest.raises(sc.StepsRefused, match="R:cmp-step4-method"):
        sc.project_hybrid(P, coh, measured, {"step1": st("2e-4"), "data": CAT})


@pytest.mark.slow
def test_hybrid_more_allowance_carves_more_and_a_bigger_pool_claim_is_refused(hybrid):
    P, coh, measured, _ = hybrid
    a = sc.project_hybrid(P, coh, measured, {s: st("2e-4") for s in sc.HYBRID_STEPS})
    b = sc.project_hybrid(P, coh, measured, {s: st("6e-4") for s in sc.HYBRID_STEPS})
    assert Fraction(b["budget"]["synthesisBudget"]) < Fraction(a["budget"]["synthesisBudget"])
    with pytest.raises(sc.StepsRefused, match="R:budget"):
        sc.project_hybrid(P, coh, measured, {s: st("5e-3") for s in sc.HYBRID_STEPS})


# --------------------------------------------------------------------------- the document's steps (A1: hybrid)
SELECTION = {"schema": "forshor.full-run-selection/v1", "design": {
    "schema": "forshor.design-local/v1", "modmul": "reference",
    "qft": {"data": {"backend": "ross_selinger", "target": "exact"}},
    "phase_product": {"step1": {"backend": "catalytic", "max_error": "2e-4"}, "step2": {"backend": "ross_selinger"},
                      "step5": {"backend": "fallback"}}}}


def test_split_selection_sets_aside_catalytic_and_explicit_rs_steps_only():
    """Only the catalytic step and the explicit Ross-Selinger line are taken; the method, the family and the other keys stay.
    Production change that would fail this: taking a method step, or mutating the input selection."""
    import copy
    before = copy.deepcopy(SELECTION)
    rest, steps, rs = sc.split_selection(SELECTION)
    assert SELECTION == before
    assert steps == {"step1": {"backend": "catalytic", "max_error": "2e-4"}} and rs == ("step2",)
    assert rest["design"]["phase_product"] == {"step5": {"backend": "fallback"}}
    assert rest["design"]["qft"] == SELECTION["design"]["qft"]
    same, steps, rs = sc.split_selection({"schema": "x", "design": {"qft": {}}})
    assert steps == {} and rs == () and same == {"schema": "x", "design": {"qft": {}}}


def _hybrid_document(selection):
    return {"schema": "forshor.policy-submission/v1", "submitted_readout": "semiclassical",
            "submitted_comparator": "HRS-PP-hybrid", "submitted_full_run": selection}


def test_strip_document_carries_hybrid_steps_and_is_the_old_strip_without_them():
    """With a catalytic step beside the hybrid the stripped document holds none of it and carries it as `phase_steps`; with
    none, `strip_document` returns exactly what `fallback_overlay.strip_document` does (reduction). Step 4 is refused.
    Production change that would fail this: the step left in the document (the hybrid binder refuses the body) or lost."""
    from export_v2 import fallback_overlay as fo
    plain = _hybrid_document({"schema": "forshor.full-run-selection/v1", "design": {
        "schema": "forshor.design-local/v1", "modmul": "reference", "qft": {"data": {"backend": "ross_selinger", "target": "exact"}}}})
    assert sc.strip_document(plain, hybrid=True) == fo.strip_document(plain, hybrid=True)
    only = _hybrid_document({"schema": "forshor.full-run-selection/v1", "design": {
        "schema": "forshor.design-local/v1", "phase_product": {"step2": {"backend": "catalytic", "max_error": "2e-4"}}}})
    out, rotations = sc.strip_document(only, hybrid=True)
    assert "submitted_full_run" not in out and rotations == {}
    assert out.phase_steps == {"step2": {"backend": "catalytic", "max_error": "2e-4"}}
    both = _hybrid_document({"schema": "forshor.full-run-selection/v1", "design": {
        "schema": "forshor.design-local/v1", "phase_product": {"step2": {"backend": "catalytic", "max_error": "2e-4"}},
        "synthesis": {"global": "fallback"}}})
    out, rotations = sc.strip_document(both, hybrid=True)
    assert rotations == {"global": "fallback"} and out.phase_steps and "submitted_full_run" not in out
    off, _ = sc.strip_document(only, hybrid=False)
    assert off is only                                    # off the hybrid it is the old function's answer untouched
    four = _hybrid_document({"schema": "forshor.full-run-selection/v1", "design": {
        "schema": "forshor.design-local/v1", "phase_product": {"step4": {"backend": "catalytic", "max_error": "2e-4"}}}})
    with pytest.raises(sc.StepsRefused, match="R:cmp-step4-method"):
        sc.strip_document(four, hybrid=True)


def test_an_explicit_ross_selinger_step_beside_a_hybrid_catalytic_step_keeps_its_default_mark():
    """Review finding: the explicit Ross-Selinger line of another step is NOT removed by the catalytic split; it reaches
    `fallback_overlay.split_rotations`, which records it as the per-site default, so a global method stays off that step.
    Production change that would fail this: `split_selection` called without `keep_rs` in `strip_document` (the step then
    falls under the global method)."""
    from export_v2 import fallback_overlay as fo
    cat = {"backend": "catalytic", "max_error": "2e-4"}
    design = {"schema": "forshor.design-local/v1", "phase_product": {"step1": cat, "step2": {"backend": "ross_selinger"}},
              "synthesis": {"global": "fallback"}}
    doc = _hybrid_document({"schema": "forshor.full-run-selection/v1", "design": design})
    out, rotations = sc.strip_document(doc, hybrid=True)
    assert rotations == {"global": "fallback", "step2": "ross_selinger"} and out.phase_steps == {"step1": cat}
    # negative control: the same document without the catalytic step is the old function's answer, same rotations
    plain = _hybrid_document({"schema": "forshor.full-run-selection/v1", "design": {
        **design, "phase_product": {"step2": {"backend": "ross_selinger"}}}})
    assert fo.strip_document(plain, hybrid=True)[1] == rotations


def test_attach_steps_and_hybrid_project_without_steps_are_the_comparator_projection():
    class B:
        pass
    b = B()
    assert sc.attach_steps(b, {}) is b and not hasattr(b, "phase_steps")
    doc = sc.StrippedDocument()
    doc.phase_steps = {"step1": {"backend": "catalytic", "max_error": "2e-4"}}
    assert sc.attach_steps(b, doc).phase_steps == doc.phase_steps


@pytest.mark.slow
def test_hybrid_project_dispatches_on_the_bound_steps(hybrid):
    P, coh, measured, _ = hybrid
    base = co.project(P, coh, measured)
    assert sc.hybrid_project(P, coh, measured) == base
    import copy
    b = copy.copy(measured)
    b.phase_steps = {"step1": st("2e-4")}
    assert sc.hybrid_project(P, coh, b)["T"] < base["T"]


# --------------------------------------------------------------------------- E1: a catalytic step beside a synthesis method
@pytest.mark.slow
def test_e1_catalytic_step_beside_methods_is_one_expected_price_on_the_steps_base(priced):
    """Steps 1/2/5 catalytic + the global method, + a Step 4 method: the expected price is the steps' deterministic base plus
    the methods' terms, recomputed here by hand from `fallback_overlay`'s rates. Three-way: priced_of == the hand sum ==
    the production path `pricing.price_views`. Wide leaves (rotations the steps keep) are in the global method's `rest`.
    Production change that would fail this: the step's rotations counted twice or its catalyst preparation not re-priced."""
    import json
    from export_v2 import fallback_overlay as fo, pricing
    policy, coh = priced
    design = {s: st("5e-4") for s in ("step1", "step2", "step5")}
    base = json.loads(json.dumps(rq.project(policy, coh, design)))
    for rotations in ({"global": "fallback"}, {"step4": "mixed_fallback"}, {"global": "fallback", "step4": "mixed_fallback"}):
        block, syn = fo.priced_of(policy, coh, {"readoutQft": base}, rotations)
        eps = Fraction(base["budget"]["synthesisBudget"]) / base["rotations"]
        rs = base["tPerRotation"]
        named = {}
        if "step4" in rotations:
            named["step4"] = fo._step_parts(coh)["step4"]
        total_named = sum(named.values())
        want = base["T"]
        for step, count in named.items():
            rate = (fo.fallback_rate if rotations[step] == "fallback" else fo.mixed_fallback_rate)(float(eps))
            want += count * (rate - rs)
        if "global" in rotations:
            want += (base["rotations"] - total_named) * (fo.fallback_rate(float(eps)) - rs)
            n = base["catalyst"]["prepRotations"]
            prep_eps = Fraction(base["catalyst"]["prepBudget"]) / n
            want += (n * fo.fallback_rate(float(prep_eps)) + 1.0) - base["catalyst"]["prepT"]
        assert abs(block["T"] - want) <= 1e-9 * want, rotations
        assert syn["route"] == "reference-measured"
    views = pricing.price_views(policy, "x", "1e-2", ["full"], measured=True, design=design,
                                fallback={"global": "fallback"})["full"]["full"]
    again, _ = fo.priced_of(policy, coh, {"readoutQft": base}, {"global": "fallback"})
    assert views["expected"]["T"] == again["T"]


@pytest.mark.slow
def test_e1_method_on_a_catalytic_family_stays_refused_beside_a_step(priced):
    """E2 keep: a real method on a catalytic family names no rotation. Production change that would fail this: the E1 lift
    reaching the family."""
    import json
    from export_v2 import fallback_overlay as fo
    policy, coh = priced
    design = {"data": CAT, "step2": st("5e-4")}
    base = json.loads(json.dumps(rq.project(policy, coh, design)))
    with pytest.raises(fo.FallbackRefused, match="R:fallback-catalytic"):
        fo.priced_of(policy, coh, {"readoutQft": base}, {"data": "fallback"})


# --------------------------------------------------------------------------- C3 / H6: catalyticB2 beside steps
SEL = {"schema": "forshor.primitive-selection/v1", "scope": "pp", "backend": "catalytic-b2"}


@pytest.fixture(scope="module")
def b2(priced):
    from export_v2 import full_board_primitive as fbp
    policy, coh = priced
    return {"base": fbp.project_reference(policy, coh, SEL, measured=True)}


@pytest.mark.slow
def test_primitive_without_steps_is_full_board_primitive_exactly(priced, b2):
    """No catalytic step: the call IS `full_board_primitive.project_reference` (called, not restated)."""
    policy, coh = priced
    assert sc.project_primitive(policy, coh, SEL, design=None, measured=True) == b2["base"]


@pytest.mark.slow
def test_primitive_beside_steps_step_wins_its_sites_and_b2_owns_the_rest(priced, b2):
    """A step 2 beside B2: the step's sites leave the B2 set, the pool is divided once with the step's allowance as a claim,
    the register is the one gradient. Hand ledger independent of `divide`. Production change that would fail this: the
    step's parts still counted as B2 sites, the allowance not carved, or a second register."""
    policy, coh = priced
    y = sc.project_primitive(policy, coh, SEL, design={"step2": st("5e-4")}, measured=True)
    x = b2["base"]
    step2 = sc._reference_step_parts(coh)["step2"]
    assert y["b2Sites"] == x["b2Sites"] - step2 and y["rsRotations"] == x["rsRotations"]
    pool = Fraction(1, 200)
    claimed = Fraction(5, 10000)
    prep = min(pool / 10, (pool - claimed) / 2)
    assert Fraction(y["budget"]["prepBudget"]) == prep
    avail = pool - claimed - prep
    assert Fraction(y["budget"]["b2Share"]) == avail / 2
    led = y["budget"]["ledger"]
    assert Fraction(led["total"]) <= pool
    assert Fraction(led["total"]) == claimed + Fraction(led["b2Rounding"]) + prep + Fraction(led["synthesis"])
    assert y["catalyst"]["registerQubits"] == max(y["catalyst"]["b2"], y["phaseSteps"]["steps"]["step2"]["W"])
    assert y["T"] < x["T"] and y["T"] == y["TBase"] + y["b2Sites"] * y["b2SiteT"] + y["rsRotations"] * y["tPerRotation"] + y["catalyst"]["prepT"]
    assert y["catalyst"]["phaseSteps"] == ["step2"] and y["keptScopes"] == []


@pytest.mark.slow
def test_primitive_beside_all_steps_and_the_coherent_run(priced):
    """Steps 1/2/4/5 all catalytic: B2 keeps the QFT twiddles only. On the coherent run too (C3's second free shape)."""
    from export_v2 import full_board_primitive as fbp
    policy, coh = priced
    all4 = {s: st("5e-4") for s in ("step1", "step2", "step4", "step5")}
    y = sc.project_primitive(policy, coh, SEL, design=all4, measured=True)
    assert y["b2Sites"] > 0 and set(y["phaseSteps"]["steps"]) == set(all4)
    z = sc.project_primitive(policy, coh, SEL, design={"step1": st("2e-4"), "step5": st("2e-4")}, measured=False)
    assert z["mode"].endswith("coherent") and z["T"] < fbp.project_reference(policy, coh, SEL)["T"]


@pytest.mark.slow
def test_primitive_controls_adaptive_b3_and_a_step_kept_as_rotations_are_refused(priced):
    """adaptiveB3 stays refused (R:exclusive); a step cannot be both catalytic and kept (R:fallback-catalytic-step); B2 beside
    a step needs the design delta."""
    policy, coh = priced
    with pytest.raises(Exception, match="R:exclusive"):
        sc.project_primitive(policy, coh, dict(SEL, backend="adaptive-b3"), design={"step2": st("5e-4")}, measured=True)
    with pytest.raises(sc.StepsRefused, match="R:fallback-catalytic-step"):
        sc.project_primitive(policy, coh, SEL, design={"step2": st("5e-4")}, measured=True, keep_rs=("step2",))


@pytest.mark.slow
def test_h6_an_explicit_ross_selinger_step_beside_b2_keeps_its_rotations(priced, b2):
    """The step's rotations stay rotations (kept at the run's eps) instead of B2 kicks: a smaller B2 site set, the same
    ledger shape. Production change that would fail this: the override ignored (the step re-synthesised by B2)."""
    from export_v2 import full_board_primitive as fbp
    policy, coh = priced
    kept = fbp.project_reference(policy, coh, SEL, measured=True, keep_rs=("step1",))
    step1 = sc._reference_step_parts(coh)["step1"]
    x = b2["base"]
    assert kept["keptScopes"] == ["step1"] and kept["b2Sites"] == x["b2Sites"] - step1
    assert kept["rsRotations"] == x["rsRotations"] + step1
    assert kept["T"] != x["T"]


@pytest.mark.slow
def test_h7_global_method_beside_b2_with_a_catalytic_step_prices_what_is_left(priced):
    """Global method + B2 + a catalytic step: priced on the rotations B2 and the step leave (the feed-forward phases and
    the gradient's preparation). The hand count: rest = rsRotations - named - explicit, equal to the run's own non-leaf count."""
    import json
    from export_v2 import fallback_overlay as fo
    policy, coh = priced
    design = {"step2": st("5e-4")}
    prim = json.loads(json.dumps(sc.project_primitive(policy, coh, SEL, design=design, measured=True)))
    view = {"primitive": prim, "readoutQft": json.loads(json.dumps(rq.project(policy, coh, design)))}
    block, syn = sc.expected_with(policy, coh, view, {"global": "fallback"})
    assert syn["sites"]["rest"]["rotations"] == int(coh["widths"]["xW"]) - 1 == prim["rsRotations"]
    eps = Fraction(prim["budget"]["synthesisBudget"]) / prim["rsRotations"]
    want_delta = prim["rsRotations"] * (fo.fallback_rate(float(eps)) - prim["tPerRotation"])
    n = prim["catalyst"]["prepRotations"]
    assert abs(block["T"] - (prim["T"] + want_delta + (n * fo.fallback_rate(float(Fraction(prim["catalyst"]["prepBudget"]) / n)) + 1.0 - prim["catalyst"]["prepT"]))) <= 1e-6 * block["T"]
    # control: a mutant count (a kept step not subtracted) is refused by name
    bad = json.loads(json.dumps(view))
    bad["primitive"]["rsRotations"] += 5
    with pytest.raises(Exception, match="R:primitive-expected|R:fallback-census"):
        sc.expected_with(policy, coh, bad, {"global": "fallback"})


@pytest.mark.slow
def test_expected_with_is_the_leaf_overlays_without_steps(priced, b2):
    import json
    from export_v2 import full_leaf_overlay as flo
    policy, coh = priced
    view = {"primitive": json.loads(json.dumps(b2["base"])), "readout": json.loads(json.dumps(
        __import__("export_v2.readout_overlay", fromlist=["x"]).project(policy, coh)))}
    assert sc.expected_with(policy, coh, view, {"global": "direct"}) == flo.expected_with(policy, coh, view, {"global": "direct"})


# --------------------------------------------------------------------------- E3: an explicit Ross-Selinger family on a catalytic family
def _hybrid_base(design):
    import _hybrid_support as S
    from export_v2 import hybrid_census as hc
    bound = hc.port_binding(S.lp_of(S.sp2("exact")), readout="measured", cutoffs=hc.EXACT, balanced=True)
    coherent = S.coherent_of("sp2", 1e-2)
    return coherent, co.project(S.sp2("exact"), coherent, bound, design=design)


@pytest.mark.slow
@pytest.mark.parametrize("design,rotations", [
    ({"comparator": CAT_EXACT}, {"comparator": "ross_selinger", "global": "fallback"}),
    ({"data": CAT_EXACT}, {"data": "ross_selinger", "global": "mixed_fallback"}),
    ({"comparator": CAT_EXACT}, {"comparator": "ross_selinger", "step2": "fallback"})])
def test_e3_explicit_rs_on_a_catalytic_family_is_counted_not_refused(design, rotations):
    """`fallback_overlay.sites_of` refuses these (R:fallback-catalytic); the wrapper counts the explicit line (the family
    keeps no rotation of its own) so the global method cannot reach it. Accounting: named + rest = the run's rotations."""
    from export_v2 import fallback_overlay as fo
    coherent, base = _hybrid_base(design)
    with pytest.raises(fo.FallbackRefused, match="R:fallback-catalytic"):
        fo.sites_of(coherent, base, rotations, route="hybrid-measured")
    out = sc.sites_of(coherent, base, rotations, route="hybrid-measured")
    (family,) = [k for k, v in rotations.items() if v == "ross_selinger"]
    assert out[family]["method"] == "ross_selinger" and int(out[family]["rotations"]) >= 0
    if "global" in rotations:
        assert sum(int(v["rotations"]) for v in out.values()) == int(base["rotations"])


@pytest.mark.slow
def test_e3_controls_a_real_method_on_a_catalytic_family_and_the_neighbours_are_unchanged():
    from export_v2 import fallback_overlay as fo
    coherent, base = _hybrid_base({"comparator": CAT_EXACT})
    with pytest.raises(fo.FallbackRefused, match="R:fallback-catalytic"):
        sc.sites_of(coherent, base, {"comparator": "fallback"}, route="hybrid-measured")
    assert sc.sites_of(coherent, base, {"global": "fallback"}, route="hybrid-measured") == \
        fo.sites_of(coherent, base, {"global": "fallback"}, route="hybrid-measured")
    coherent, native = _hybrid_base(None)
    r = {"comparator": "ross_selinger", "global": "fallback"}
    assert sc.sites_of(coherent, native, r, route="hybrid-measured") == fo.sites_of(coherent, native, r, route="hybrid-measured")


# --------------------------------------------------------------------------- a primitive beside the hybrid's steps
@pytest.mark.slow
def test_primitive_beside_the_hybrid_and_a_catalytic_step_is_one_division(hybrid):
    """catalyticB2 beside the HRS-PP-hybrid and a catalytic step: the step wins its slot's sites (its census patch is the
    hybrid-with-steps one), B2 owns the rest, the step's allowance is a claim and the gradient at least its W. Recomputed from
    the hybrid without the step and the step's plan. Negative controls: Step 4 names a product the hybrid removes, the coherent
    readout, and a step kept as rotations."""
    import copy
    from export_v2 import full_board_primitive as fbp, full_board_b3 as fb3
    P, coh, measured, coherent = hybrid
    B2 = {"schema": "forshor.primitive-selection/v1", "scope": "pp", "backend": "catalytic-b2"}
    bound = copy.copy(measured)
    bound.phase_steps = {"step2": st("75e-5")}
    x = sc.project_primitive_hybrid(P, coh, bound, B2)
    plain = fbp.project_hybrid(P, coh, measured, B2)
    plan = sc.plan_steps(P, coh, bound.phase_steps)
    removed = int(plan["step2"]["sitesRemoved"])
    d_base, d_rot = sc.census_delta(plan)
    assert x["b2Sites"] == plain["b2Sites"] - removed and x["rsRotations"] == plain["rsRotations"]
    assert x["TBase"] == plain["TBase"] + d_base and x["rotations"] == plain["rotations"] - d_rot
    assert Fraction(x["budget"]["claimed"]) == Fraction(plain["budget"]["claimed"]) + plan["step2"]["allowance"]
    assert x["catalyst"]["bResolution"] >= plan["step2"]["W"] and x["catalyst"]["phaseSteps"] == ["step2"]
    assert x["T"] == pytest.approx(x["TBase"] + x["b2Sites"] * x["b2SiteT"] + x["rsRotations"] * x["tPerRotation"]
                                   + x["catalyst"]["prepT"])
    led = x["budget"]["ledger"]
    assert Fraction(led["total"]) <= Fraction(x["budget"]["pool"])
    assert x["timeline"]["designedTerms"]["subtract"] == plain["timeline"]["designedTerms"]["subtract"] + plan["step2"]["leafQubits"]
    assert x["T"] < plain["T"]
    b3 = {**B2, "backend": "adaptive-b3"}
    with pytest.raises(fbp.PrimitiveRefused, match=r"^R:kick-b3-atlas"):           # B3 on B2's composed census: the atlas
        fb3.project_hybrid(P, coh, bound, b3)
    bad = copy.copy(measured)
    bad.phase_steps = {"step4": st("75e-5")}
    with pytest.raises(sc.StepsRefused, match="R:cmp-step4-method"):
        sc.project_primitive_hybrid(P, coh, bad, B2)
    cbound = copy.copy(coherent)
    cbound.phase_steps = {"step2": st("75e-5")}
    with pytest.raises(sc.StepsRefused, match="R:semiclassical"):
        sc.project_primitive_hybrid(P, coh, cbound, B2)
    with pytest.raises(sc.StepsRefused, match="R:fallback-catalytic-step"):
        sc.project_primitive_hybrid(P, coh, bound, B2, keep_rs=("step2",))
