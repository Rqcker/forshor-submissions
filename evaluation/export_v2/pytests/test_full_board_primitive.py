"""catalyticB2 on the full order-finding board (`export_v2/full_board_primitive.py`).

ONE check per module. The module (catalyticB2 per phase site) is `primitive_overlay`'s, judged by
`test_primitive_overlay.py` and cited, not re-run here. This file checks the SEAM: the sites it plugs into, the one
shared gradient and the one division of the pool, and the frame of its register and carries, on the reference run
(coherent, measured, with a design) and on the hybrid. 
Every test names the production change that would fail it.
"""
from fractions import Fraction
import json
from pathlib import Path

import pytest

import _hybrid_support as S
from export_v2 import (comparator_overlay as co, engine, full_board_primitive as fbp, hybrid_census as hc, mapping,
                       pricing, primitive_overlay, qft_overlay, readout_overlay, readout_qft_overlay)

pytestmark = pytest.mark.slow
B2 = {"schema": "forshor.primitive-selection/v1", "scope": "pp", "backend": "catalytic-b2"}
B3 = dict(B2, backend="adaptive-b3")
CAT_DATA = {"data": {"backend": "catalytic", "target": "approximate", "max_error": "25e-5"}}
RS_WORK = {"work": {"backend": "ross_selinger", "target": "approximate", "max_error": "25e-5"}}
CAT_CMP = {"comparator": {"backend": "catalytic", "target": "exact"}}


@pytest.fixture(scope="module")
def ref():
    eng = engine.load()
    P = eng.library.sto_reference_policies()[eng.tables.PAIR].with_widths("exact")
    return P, eng.fullalg.price_full(P, 2048, 1e-2, detail=True)


def _spec():
    engine.load()
    from l2q_full.catalysis import spec
    return spec


# --------------------------------------------------------------------------- the sites are the PP-leaf rotations
def test_every_coherent_rotation_is_a_phase_product_leaf_and_takes_b2(ref):
    """Coherent reference: PolicyQFT is recursive with policy twiddle products and Hadamard leaves, so every rotation is a
    product leaf. Fails if a part is left out of the site set, or a non-product rotation is put in it."""
    P, full = ref
    r = fbp.project_reference(P, full, B2)
    assert r["b2Sites"] == full["rotations"] == 5180402331 and r["rsRotations"] == 0
    assert {p["site"] for p in r["sites"]} == {"balanced_cphase_product", "balanced_phase_product", "qft"}
    assert sum(p["b2Sites"] for p in r["sites"]) == r["b2Sites"]


def test_a_full_board_product_row_has_the_standalone_boards_site_census(ref):
    """Row by row: the Step 2 part (balanced into one 2348 x 2348 product per call) holds exactly the phase sites the
    standalone B2 schedule counts for that product, priced at the same per-site T. Fails if the seam counts a site the
    standalone module would not (or charges it differently)."""
    P, full = ref
    eng = engine.load()
    import tcost.bloqs  # noqa: F401  (the standalone schedule reads eng.tcost.bloqs)
    step2 = next(p for p in full["parts"] if p["part"].startswith("Step 2"))
    assert step2["balanced_into"] == [{"site": "phase_product", "xw": 2348, "zw": 2348, "count": 1}]
    sched = primitive_overlay._schedule(eng, P, 2348)
    assert int(step2["rotations"]) == step2["count"] * sched["sites"]
    r = fbp.project_reference(P, full, B2)
    b = r["catalyst"]["b2"]
    assert r["b2SiteT"] == _spec().AND_T * (b - 3) + 1
    total, _q, detail = primitive_overlay._catalytic_b2(sched, Fraction(1, 100))
    assert detail["phaseT"] == sched["sites"] * (_spec().AND_T * (detail["b"] - 3) + 1)


def test_the_measured_feed_forward_phases_stay_ross_selinger(ref):
    """Measured: the exponent IQFT is gone, its xW - 1 feed-forward phases are not products. Fails if they are kicked."""
    P, full = ref
    r = fbp.project_reference(P, full, B2, measured=True)
    m = readout_overlay.project(P, full)
    assert r["rsRotations"] == int(m["rounds"]) - 1 == 4094
    assert r["b2Sites"] == int(m["rotations"]) - 4094


def test_a_designed_family_leaves_the_site_set(ref):
    """A catalytic family has no rotation; a banded family's rotations are Draper CPhase rotations and stay RS. Fails if a
    designed family's sites are still kicked, or its band rotations are."""
    P, full = ref
    q = readout_qft_overlay.project(P, full, RS_WORK)
    r = fbp.project_reference(P, full, B2, design=RS_WORK, measured=True)
    band = q["families"]["work"]["bandedRotations"] * q["families"]["work"]["count"]
    assert r["rsRotations"] == 4094 + band and r["rotations"] == q["rotations"]
    c = fbp.project_reference(P, full, B2, design=CAT_DATA, measured=True)
    data_w = full["widths"]["yW"] + 1
    assert all(p["xw"] != data_w for p in c["sites"] if p["site"] == "qft")


# --------------------------------------------------------------------------- the price, exactly
def test_the_coherent_price_is_the_closed_form(ref):
    """Fails on any change to the pool rule, the b2 rule, the per-site T, the prep or the qubit frame."""
    P, full = ref
    r = fbp.project_reference(P, full, B2)
    pool = Fraction(1, 200)
    prep = min(pool / 10, pool / 2)
    S_ = 5180402331
    b = next(b for b in range(4, 65) if fbp.PI_UP * S_ / (1 << b) <= pool - prep)
    assert b == 42 and r["catalyst"]["b2"] == 42
    prep_t = _spec().catalyst_prep_T(42, float(prep))
    assert r["T"] == full["T_base"] + S_ * 157 + 0.0 + prep_t
    assert r["qubits"] == 13496 + 39 + 39 and r["catalystQubits"] == 39 and r["workspaceQubits"] == 39
    assert Fraction(r["budget"]["ledger"]["total"]) <= pool


@pytest.mark.parametrize("delta", ["1e-2", "3e-4", "1e-4", "1e-6"])
def test_b2_alone_prices_at_every_delta_and_its_ledger_closes(delta):
    """B2 is not a design (only designs are restricted to 1e-2): every delta. Fails if the ledger leaves the pool."""
    eng = engine.load()
    P = eng.library.sto_reference_policies()[eng.tables.PAIR].with_widths("exact")
    full = eng.fullalg.price_full(P, 2048, mapping.DELTA_VALUES[delta], detail=True)
    r = fbp.project_reference(P, full, B2, measured=True)
    assert Fraction(r["budget"]["ledger"]["total"]) <= Fraction(r["budget"]["pool"])
    assert r["tKind"] == r["rankedTKind"] == "deterministic" and r["tDeterministic"] == r["T"]


def test_a_design_off_1e_2_is_refused(ref):
    eng = engine.load()
    P = ref[0]
    full = eng.fullalg.price_full(P, 2048, 1e-4, detail=True)
    with pytest.raises(fbp.PrimitiveRefused, match="R:design-delta"):
        fbp.project_reference(P, full, B2, design=CAT_DATA, measured=True)


# --------------------------------------------------------------------------- ONE gradient, sized once, prepared once
def test_one_gradient_is_shared_with_a_catalytic_family(ref):
    """G = max(b_f, b2), not b_f + (b2 - 3); one prep at the max resolution. Mutants: a separate register per user, a
    second preparation."""
    P, full = ref
    q = readout_qft_overlay.project(P, full, CAT_DATA)
    r = fbp.project_reference(P, full, B2, design=CAT_DATA, measured=True)
    b_f, b2 = q["catalyst"]["b"], r["catalyst"]["b2"]
    assert b_f == 39 and b2 == 43
    assert r["catalystQubits"] == max(b_f, b2) == 43
    assert r["catalystQubits"] != b_f + (b2 - 3)                                   # mutant: separate gradients
    prep = Fraction(r["budget"]["prepBudget"])
    assert r["catalyst"]["prepT"] == _spec().catalyst_prep_T(43, float(prep))
    T_twice = r["T"] + q["catalyst"]["prepT"]                                      # mutant: prepared twice
    assert r["T"] != T_twice
    assert r["qubits"] == q["readoutQubits"] + 43 + r["workspaceQubits"]


def test_the_pool_is_divided_once(ref):
    """B2's rounding is a claim beside the family allowances: claimed + rounding + prep + R_rs eps <= pool, one prep."""
    P, full = ref
    r = fbp.project_reference(P, full, B2, design=CAT_DATA, measured=True)
    b = r["budget"]
    pool, claimed, prep = Fraction(b["pool"]), Fraction(b["claimed"]), Fraction(b["prepBudget"])
    assert claimed == Fraction(25, 100000) and prep == min(pool / 10, (pool - claimed) / 2)
    assert Fraction(b["b2Share"]) == (pool - claimed - prep) / 2
    assert Fraction(b["ledger"]["total"]) == (claimed + Fraction(b["ledger"]["b2Rounding"]) + prep
                                              + Fraction(b["ledger"]["synthesis"]))
    assert Fraction(b["ledger"]["total"]) <= pool


# --------------------------------------------------------------------------- the frame of the carries
def test_the_carries_are_charged_once_on_the_peak_term_not_per_site(ref):
    """Mutant: resident slots per site would charge (b2 - 3) per B2-bearing phase; the frame charges the max once."""
    P, full = ref
    r = fbp.project_reference(P, full, B2, measured=True)
    carries = r["catalyst"]["b2"] - 3
    t = r["timeline"]
    assert t["newPeakExtra"] == t["peakExtra"] + carries
    assert "4" not in t["b2Bearing"]                                  # Step 3's constant comparison holds no product
    per_site = len(t["b2Bearing"]) * carries
    assert r["workspaceQubits"] == carries != per_site


# --------------------------------------------------------------------------- the hybrid
def _hybrid(policy_name, readout, design=None):
    P = S.sp2("exact") if policy_name == "sp2" else S.template_policy()
    coh = S.coherent_of(policy_name)
    b = hc.port_binding(S.lp_of(P), readout=readout)
    return co.project(P, coh, b, design=design), fbp.project_hybrid(P, coh, b, B2, design=design), b


@pytest.mark.parametrize("readout", ["measured", "coherent"])
def test_hybrid_sites_are_its_product_rows_and_the_census_is_the_overlays(readout):
    """The census (TBase, rotations) is comparator_overlay's own; the sites are R x the product rows (+ the coherent
    IQFT); the remainder is the gradient phases (and the feed-forward). Fails on a restated census or a wrong site set."""
    h, r, b = _hybrid("sp2", readout)
    assert (r["TBase"], r["rotations"]) == (h["TBase"], h["rotations"])
    core = sum(x["perRound"] * x["rotations"] for x in h["census"] if x["template"] in fbp.HYBRID_B2_TEMPLATES)
    iq = h["iqftRotations"] if readout == "coherent" else 0
    assert r["b2Sites"] == b.rounds * core + iq
    ff = b.rounds - 1 if readout == "measured" else 0
    assert r["rsRotations"] == b.rounds * h["core"]["gradientRotations"] + ff


def test_hybrid_exact_qubits_frame():
    h, r, b = _hybrid("sp2", "measured")
    c = r["catalyst"]["b2"] - 3
    assert r["catalystQubits"] == c and r["qubits"] == h["qubits"] + c + c


def test_hybrid_catalytic_comparator_shares_its_route_gradient():
    """Route A's gradient is b = w - v = 2347 bits: B2 adds into its top b2 bits, so no register qubit is added and the
    carries stay under the route's term. Mutant: a separate B2 register (+ b2 - 3)."""
    h, r, b = _hybrid("sp2", "measured", CAT_CMP)
    assert h["catalyst"]["b"] == 2347 and r["catalystQubits"] == 2347
    assert r["qubits"] == h["qubits"]
    assert r["qubits"] != h["qubits"] + r["catalyst"]["b2"] - 3
    assert not ({"cmpWide", "cmpCarry", "cmpAccum", "cmpLow", "cmpLowM"} & {x["slot"] for x in r["sites"]})


def test_hybrid_ledger_keeps_the_ct_claims():
    P = S.template_policy()
    coh = S.coherent_of("template")
    b = hc.port_binding(S.lp_of(P), readout="measured", cutoffs=hc.Cutoffs(85, 85, 85))
    h = co.project(P, coh, b)
    r = fbp.project_hybrid(P, coh, b, B2)
    assert Fraction(r["budget"]["ledger"]["hybridCT"]) == Fraction(h["budget"]["ledger"]["hybridCT"]) > 0
    assert Fraction(r["budget"]["claimed"]) >= Fraction(h["budget"]["ledger"]["hybridCT"])
    assert Fraction(r["budget"]["ledger"]["total"]) <= Fraction(r["budget"]["pool"])


@pytest.mark.parametrize("key", ["B", "A", "H"])
def test_a_compiled_hybrid_export_with_b2_prices_through_price_run(key):
    """The document route: the selector bound, the census bound without it, the export's own design."""
    P, coh = S.template_policy(), S.coherent_of("template")
    d = S.doc(key)
    d["submitted_primitive"] = dict(B2)
    p = fbp.price_run(P, coh, d, verifier_pin=readout_overlay.VERIFIER_PIN, lean_source=b"source")
    b = hc.bind_compiled_hybrid(P, S.doc(key), verifier_pin=readout_overlay.VERIFIER_PIN, lean_source=b"source")
    q = fbp.project_hybrid(P, coh, hc.port_binding(S.lp_of(P), readout=b.readout, cutoffs=b.cutoffs), B2,
                           design=b.design, scaled_route=None if b.scaled_route == "A" else b.scaled_route)
    assert (p["T"], p["qubits"]) == (q["T"], q["qubits"])
    # without the selector the route is the comparator overlay's, unchanged
    assert fbp.price_run(P, coh, S.doc(key), verifier_pin=readout_overlay.VERIFIER_PIN,
                         lean_source=b"source")["ruleSha256"] == co.rule_fingerprint()
    # and the hybrid binder alone still refuses a primitive (R:exclusive) for every other caller
    with pytest.raises(hc.HybridRefused, match="R:exclusive"):
        hc.bind_compiled_hybrid(P, d, verifier_pin=readout_overlay.VERIFIER_PIN, lean_source=b"source")


# --------------------------------------------------------------------------- adaptiveB3 is its own rule's
def test_adaptive_b3_is_not_this_modules_and_the_pipeline_takes_it_to_its_own(ref):
    """This frozen module prices catalyticB2 and still refuses adaptiveB3 by name; the pipeline hands adaptiveB3 to
    `full_board_b3` (its own rule, `test_full_board_b3.py`), so the ranked route never sees this refusal. Fails if the
    frozen module starts pricing B3 itself, or the pipeline still routes B3 here."""
    P, full = ref
    for measured in (False, True):
        with pytest.raises(fbp.PrimitiveRefused, match="^R:exclusive"):
            fbp.project_reference(P, full, B3, measured=measured)
    with pytest.raises(fbp.PrimitiveRefused, match="^R:kick-b3-atlas"):
        pricing.price_views(P, "t", "1e-2", ["full"], measured=True, full_primitive=B3)
    from export_v2 import expected_t      # never a term of an expected full-run price: it is the projection itself
    with pytest.raises(ValueError, match="is not one of"):
        expected_t.term(method="adaptive-b3", scope="pp:leaves", sites=1, T=1.0, qubits=0, rule="r", ruleSha256="0" * 64,
                        basis="b")


def test_b2_with_a_rotation_fallback_is_one_composition(ref):
    """Item 3: B2 (a fixed-T change) with an expected-T rotation fallback on `data`: the data QFT's rotations stay
    rotations in the B2 projection (one method per site), the pool is divided once (B2's), and the fallback term is
    priced on B2's own rate and tolerance. Fails if the data sites are kicked, the pool divided twice, or the term
    priced on the plain readout's rate."""
    from export_v2 import fallback_overlay as fo
    eng = engine.load()
    P = eng.library.sto_reference_policies()[eng.tables.PAIR]
    v = pricing.price_views(P, "t", "1e-2", ["full"], measured=True, full_primitive=B2, fallback={"data": "fallback"})["full"]
    prim, exp = v["full"]["primitive"], v["full"]["expected"]
    assert prim["keptScopes"] == ["data"]
    data_w = v["full"]["widths"]["yW"] + 1
    assert all(p["xw"] != data_w for p in prim["sites"] if p["site"] == "qft")
    data_rot = next(p["rotations"] for p in v["full"]["parts"] if p["site"] == "qft" and p["xw"] == data_w)
    assert prim["rsRotations"] == 4094 + data_rot
    assert exp["baseT"] == prim["T"] and exp["methods"] == ["rotation-fallback"]
    fb = fo.fallback_rate(prim["eps"])
    assert abs(exp["terms"][0]["T"] - data_rot * (fb - prim["tPerRotation"])) <= 1e-6 * abs(exp["terms"][0]["T"])
    assert exp["qubits"] == prim["qubits"] + 1
    f = mapping.full_run_of(v)
    assert mapping.ranked_price_of(f)["T"] == exp["T"]
    # one division: B2's ledger holds the kept rotations at its own eps
    assert Fraction(prim["budget"]["ledger"]["synthesis"]) == prim["rsRotations"] * Fraction(prim["eps"])


def test_b2_plus_fallback_on_a_scope_the_projection_did_not_keep_is_refused(ref):
    eng = engine.load()
    P = eng.library.sto_reference_policies()[eng.tables.PAIR].with_widths("exact")
    full = eng.fullalg.price_full(P, 2048, 1e-2, detail=True)
    view = {"primitive": fbp.project_reference(P, full, B2, measured=True), **{k: full[k] for k in ("T", "qubits_peak")}}
    with pytest.raises(fbp.PrimitiveRefused, match="^R:primitive-expected"):
        fbp.expected_with(P, full, view, {"data": "fallback"})


def test_an_expected_t_is_ranked_as_one_and_never_collapsed():
    """mapping.ranked_price_of reads a primitive block by its own kind: a deterministic one is catalyticB2's, an expected one
    adaptiveB3's under its own rule. Fails if an expected T is read as deterministic, both kinds are offered, or a kind is
    accepted from the other primitive's rule."""
    det = {"T": 1.0, "tKind": "deterministic", "rankedTKind": "deterministic", "tDeterministic": 1.0, "tExpectedAdaptive": None}
    assert mapping.ranked_price_of({"T": 2.0, "primitive": det}) is det
    expected = {"T": 1.0, "tKind": "expectedAdaptive", "rankedTKind": "expectedAdaptive", "tExpectedAdaptive": 1.0,
                "tDeterministic": None}
    for bad in ({**det, "tExpectedAdaptive": 1.0}, {**det, "rankedTKind": "expectedAdaptive"},
                {**expected, "tExpectedAdaptive": None}, {**expected, "tKind": "deterministic"}):
        with pytest.raises(ValueError, match="kind"):
            mapping.ranked_price_of({"T": 2.0, "primitive": bad})
    with pytest.raises(ValueError, match="its own rule"):      # an expected T is adaptiveB3's, priced by its own rule
        mapping.ranked_price_of({"T": 2.0, "primitive": expected})
    from export_v2 import full_board_b3 as fb3
    b3 = {**expected, "primitive": "adaptiveB3", "pricingRule": fb3.RULE}
    assert mapping.ranked_price_of({"T": 2.0, "primitive": b3}) is b3
    with pytest.raises(ValueError, match="its own rule"):      # and catalyticB2's T is never an expectation
        mapping.ranked_price_of({"T": 2.0, "primitive": {**det, "primitive": "adaptiveB3", "pricingRule": fb3.RULE}})


def test_b2_reprices_the_phaseproduct_row_from_its_certified_preparation_words():
    """The recorded certified preparation (`data/b2_preparation_template.json.gz`, b2_prep_driver at the
    template policy's four (b, budget)) binds and prices the PhaseProduct row with B2; at 1e-2 it reproduces the
    standalone qualification's recorded 26,478,500 T. A result for another b or budget, or another driver, is refused."""
    import gzip
    from export_v2 import b2_preparation as bp
    P = S.template_policy()
    result = json.loads(gzip.decompress((Path(__file__).parent / "data" / "b2_preparation_template.json.gz").read_bytes()))
    words = bp.bind(result, P)
    v = pricing.price_views(P, "t", "1e-2", ["pp"], primitive=B2, preparation=words["1e-2"])["pp"]
    assert v["primitive"]["rankedT"] == 26478500 and v["primitive"]["tKind"] == "deterministic"
    bad = json.loads(json.dumps(result))
    bad["cases"]["1e-2"]["b"] = 27
    with pytest.raises(bp.PreparationRefused, match="R:b2-preparation"):
        bp.bind(bad, P)
    bad = json.loads(json.dumps(result))
    bad["provenance"]["driverSha256"] = "0" * 64
    with pytest.raises(bp.PreparationRefused, match="another version"):
        bp.bind(bad, P)


@pytest.mark.parametrize("bad", [dict(B2, scope="ptp"), dict(B2, backend="other"), {**B2, "x": 1}, None])
def test_a_malformed_selector_is_refused(ref, bad):
    with pytest.raises(fbp.PrimitiveRefused, match="R:primitive-selector"):
        fbp.project_reference(*ref, bad)


# --------------------------------------------------------------------------- the pricing hook, default unchanged
def test_the_full_branch_hook_is_opt_in_and_ranked(ref):
    """Without `full_primitive` the full view is exactly the call it always was (no key); with it the composed price is
    ranked. Fails if the hook fires by default or the ranking ignores it."""
    eng = engine.load()
    P = eng.library.sto_reference_policies()[eng.tables.PAIR]
    plain = pricing.price_views(P, "t", "1e-2", ["full"], measured=True)
    again = pricing.price_views(P, "t", "1e-2", ["full"], measured=True, full_primitive=None)
    assert plain == again and "primitive" not in plain["full"]["full"]
    v = pricing.price_views(P, "t", "1e-2", ["full"], measured=True, design=CAT_DATA, full_primitive=B2)
    full = v["full"]["full"]
    assert full["primitive"]["mode"] == "full-board-primitive-reference-measured"
    assert mapping.ranked_price_of(full) is full["primitive"]
    assert full["readout"] == plain["full"]["full"]["readout"] and "readoutQft" in full



def test_the_panel_carries_the_re_derivable_block_and_ranks_it(ref):
    """`mapping.panel_of` maps the projection to `fullRun.primitive` (`panel_block`) and the row ranks it. Fails if the
    panel drops the block, or the row ranks the readout instead."""
    eng = engine.load()
    P = eng.library.sto_reference_policies()[eng.tables.PAIR]
    v = pricing.price_views(P, "t", "1e-2", ["full"], measured=True, full_primitive=B2)
    f = mapping.full_run_of(v["full"])
    block = f["primitive"]
    assert set(block) == set(fbp.PANEL_KEYS) | {"catalyst", "budget", "timeline"}
    assert block["T"] == v["full"]["full"]["primitive"]["T"] and mapping.ranked_price_of(f) is block
    assert "primitive" not in mapping.full_run_of(pricing.price_views(P, "t", "1e-2", ["full"], measured=True)["full"])


def test_a_step2_fallback_beside_b2_is_priced_at_the_b2_projections_tolerance():
    """Step 2's sites stay rotations in the B2 projection, so its term is the law at B2's eps less B2's own rate. Fails
    if the plain readout's eps is used."""
    from export_v2 import fallback_overlay
    P = S.template_policy()
    eng = engine.load()
    full = eng.fullalg.price_full(P.with_widths("exact"), 2048, 1e-2, detail=True)
    v = pricing.price_views(P, "t", "1e-2", ["full"], measured=True, full_primitive=B2, fallback={"step2": "fallback"})
    b2, exp = v["full"]["full"]["primitive"], v["full"]["full"]["expected"]
    sites = fallback_overlay._step_parts(full)["step2"]
    assert b2["keptScopes"] == ["step2"] and b2["eps"] != readout_overlay.project(P, full)["eps"]
    assert exp["terms"][0]["T"] == pytest.approx(
        sites * (fallback_overlay.fallback_rate(float(b2["eps"])) - float(b2["tPerRotation"])), rel=1e-9)
