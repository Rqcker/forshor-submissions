"""adaptiveB3 on the full order-finding board (`export_v2/full_board_b3.py`).

The census is the frozen catalyticB2 projection's (`full_board_primitive`, `steps_compose`, `aqft_primitive`): this file
checks the seam only -- the same sites, the atlas's claim on the pool, the one division of what is left, the probe in
the qubit frame -- and the refusal where the atlas cannot certify the run's sites within delta/2.

The board's reference census has 5,180,402,331 phase sites, more than the 1,125,000,000 the atlas certifies at the
largest board delta, so a priced block is only reachable on a smaller census. The tests that check the priced arithmetic
scale the atlas's per-site loss down (`atlas_scaled`), which changes how many sites fit and nothing in the formulas.
Every test names the production change that would fail it.
"""
from fractions import Fraction
import math

import pytest

import _hybrid_support as S
from export_v2 import (adaptive_b3_overlay as ab3, comparator_overlay as co, engine, full_board_b3 as fb3,
                       full_board_primitive as fbp, hybrid_census as hc, mapping, pricing)

pytestmark = pytest.mark.slow
B2 = {"schema": "forshor.primitive-selection/v1", "scope": "pp", "backend": "catalytic-b2"}
B3 = dict(B2, backend="adaptive-b3")
CAT_DATA = {"data": {"backend": "catalytic", "target": "approximate", "max_error": "25e-5"}}


@pytest.fixture(scope="module")
def ref():
    eng = engine.load()
    P = eng.library.sto_reference_policies()[eng.tables.PAIR].with_widths("exact")
    return P, eng.fullalg.price_full(P, 2048, 1e-2, detail=True)


@pytest.fixture
def atlas_scaled(monkeypatch):
    """A 100x smaller per-site loss, so the reference census fits the pool and the priced arithmetic is reachable."""
    monkeypatch.setattr(fb3, "SITE_DEN", 100 * fb3.SITE_DEN)
    return Fraction(1, fb3.SITE_DEN)


def _ledger_partitions_the_pool(r):
    b, led = r["budget"], r["budget"]["ledger"]
    pool, claimed, atlas, prep = (Fraction(b[k]) for k in ("pool", "claimed", "atlasClaim", "prepBudget"))
    assert Fraction(led["b3Atlas"]) == atlas and Fraction(led["gradientPrepare"]) == prep
    assert Fraction(b["synthesisBudget"]) == pool - claimed - atlas - prep
    assert Fraction(led["total"]) == claimed + atlas + prep + Fraction(led["synthesis"]) <= pool
    if r["rsRotations"]:
        assert r["rsRotations"] * Fraction(r["eps"]) == Fraction(led["synthesis"]) <= Fraction(b["synthesisBudget"])


# --------------------------------------------------------------------------- the atlas bound
@pytest.mark.parametrize("measured", [False, True])
def test_the_board_census_exceeds_the_atlas_and_says_by_how_much(ref, measured):
    """At delta = 1e-2 the pool is 1/200: the atlas certifies floor(225e9 / 200) = 1,125,000,000 sites, the census has
    more. Fails if the refusal is dropped (an uncertified price), names another class, or misstates its figures."""
    P, full = ref
    b2 = fbp.project_reference(P, full, B2, measured=measured)
    with pytest.raises(fbp.PrimitiveRefused, match="^R:kick-b3-atlas") as caught:
        fb3.project_reference(P, full, B3, measured=measured)
    text = str(caught.value)
    assert f"{b2['b2Sites']} kick sites" in text and "certifies at most 1125000000 per run" in text
    assert f"required_ppb={math.ceil(b2['b2Sites'] / 225)}" in text


def test_the_atlas_refusal_is_the_binarys_sentence():
    """The harness and ForShor-Rust word the bound the same way (the binary's `kick_b3_atlas`: sites, the most the atlas
    certifies, the ppb the sites would need). Fails if either side's figures drift from the other's formula."""
    with pytest.raises(fbp.PrimitiveRefused) as caught:
        fb3._atlas(1_125_000_000, Fraction(1, 200), Fraction(0))
    assert str(caught.value).startswith("R:kick-b3-atlas: 1125000000 kick sites; the B3 atlas certifies at most "
                                         "1125000000 per run (1/225000000000 each, total within delta/2); "
                                         "required_ppb=5000000.")
    assert fb3._atlas(1_124_999_999, Fraction(1, 200), Fraction(0)) == Fraction(1_124_999_999, 225_000_000_000)


# --------------------------------------------------------------------------- the census is the frozen one
@pytest.mark.parametrize("measured", [False, True])
def test_b3_prices_b2s_sites_with_the_probe(ref, atlas_scaled, measured):
    """The same sites, base and remainder as catalyticB2's projection; the phase charge is the atlas's expected T rounded
    up once over the census; no gradient without a catalytic family; the probe (one qubit, live at its site) where B2
    held its b2 - 3 carries and its register. Fails on a restated census, a per-site rounding, a gradient B3 does not
    use, or a frame that keeps B2's register or carries."""
    P, full = ref
    b2 = fbp.project_reference(P, full, B2, measured=measured)
    r = fb3.project_reference(P, full, B3, measured=measured)
    assert (r["b3Sites"], r["TBase"], r["rotations"], r["rsRotations"]) == (
        b2["b2Sites"], b2["TBase"], b2["rotations"], b2["rsRotations"])
    assert r["b3PhaseT"] == ab3.expected_T(r["b3Sites"]) == -(-r["b3Sites"] * 114001 // 100)
    assert Fraction(r["budget"]["atlasClaim"]) == r["b3Sites"] * atlas_scaled
    assert r["catalyst"] == {"bFamilies": None, "registerQubits": 0, "prepBudget": "0", "prepT": 0.0}
    assert r["T"] == r["TBase"] + r["b3PhaseT"] + r["rsRotations"] * r["tPerRotation"]
    assert (r["tKind"], r["rankedTKind"], r["tDeterministic"], r["tExpectedAdaptive"]) == (
        "expectedAdaptive", "expectedAdaptive", None, r["T"])
    q0 = b2["qubits"] - b2["catalystQubits"] - b2["workspaceQubits"]
    assert r["qubits"] == q0 + r["workspaceQubits"] and r["workspaceQubits"] <= 1
    assert r["timeline"]["newPeakExtra"] == max(r["timeline"]["withB3"].values())
    _ledger_partitions_the_pool(r)


def test_a_catalytic_family_keeps_its_gradient_beside_b3(ref, atlas_scaled):
    """A catalytic QFT family's register stays and is prepared once from what the claims and the atlas leave:
    min(pool/10, (pool - claimed - atlas)/2). Fails if the family's claim is dropped, the preparation is sized before
    the atlas's claim, or B3 widens the register."""
    P, full = ref
    b2 = fbp.project_reference(P, full, B2, design=CAT_DATA, measured=True)
    r = fb3.project_reference(P, full, B3, design=CAT_DATA, measured=True)
    b = r["budget"]
    pool, claimed, atlas = Fraction(b["pool"]), Fraction(b["claimed"]), Fraction(b["atlasClaim"])
    assert claimed == Fraction(b2["budget"]["claimed"]) > 0
    assert Fraction(b["prepBudget"]) == min(pool / 10, (pool - claimed - atlas) / 2)
    assert r["catalyst"]["bFamilies"] == b2["catalyst"]["bFamilies"] == r["catalystQubits"]
    _ledger_partitions_the_pool(r)


@pytest.mark.parametrize("readout", ["measured", "coherent"])
def test_b3_on_the_hybrid_is_its_census_with_the_probe(monkeypatch, readout):
    """The hybrid's product rows (and the coherent exponent IQFT) are B3's sites, as they are B2's; b_CT and b_cmp stay
    claims; the peak is the hybrid's workspace, a site's term plus the probe, or the coherent IQFT plus the probe. Fails
    on a site set or claim set that is not the frozen hybrid projection's, or a frame that keeps B2's carries."""
    monkeypatch.setattr(fb3, "SITE_DEN", 10_000 * fb3.SITE_DEN)     # this census has 2.9e11 sites
    P, coh = S.sp2("exact"), S.coherent_of("sp2")
    b = hc.port_binding(S.lp_of(P), readout=readout)
    b2 = fbp.project_hybrid(P, coh, b, B2)
    r = fb3.project_hybrid(P, coh, b, B3)
    h = co.project(P, coh, b)
    assert (r["b3Sites"], r["TBase"], r["rsRotations"]) == (b2["b2Sites"], b2["TBase"], b2["rsRotations"])
    assert r["budget"]["claimed"] == b2["budget"]["claimed"]
    cands = [b.peak_extra + h["workspaceQubits"]] + [v + (1 if k in r["timeline"]["b3Bearing"] else 0)
                                                     for k, v in b2["timeline"]["designedTerms"].items()]
    if readout == "coherent":
        cands.append(b.exponent_qft_peak + 1)
    assert r["qubits"] == b.base + max(cands) + (r["catalyst"]["bFamilies"] or 0)
    assert r["T"] == pytest.approx(r["TBase"] + r["b3PhaseT"] + r["rsRotations"] * r["tPerRotation"]
                                   + r["catalyst"]["prepT"], rel=1e-15)
    _ledger_partitions_the_pool(r)


# --------------------------------------------------------------------------- the pipeline ranks it as an expectation
def test_the_pipeline_ranks_b3_as_an_expected_t(atlas_scaled):
    """`price_views` takes the selector to this rule; the ranked price is its T and its row is marked expected.
    Fails if the route sends B3 to the frozen catalytic module, ranks it without its kind, or refuses it as built
    nowhere."""
    eng = engine.load()
    v = pricing.price_views(eng.library.sto_reference_policies()[eng.tables.PAIR], "t", "1e-2", ["full"], measured=True,
                            full_primitive=B3)["full"]
    prim = v["full"]["primitive"]
    assert prim["pricingRule"] == fb3.RULE and prim["rankedTKind"] == "expectedAdaptive"
    f = mapping.full_run_of(v)
    assert mapping.ranked_price_of(f)["T"] == prim["T"]
    bad = dict(prim, pricingRule=fbp.RULE)
    with pytest.raises(ValueError, match="priced by its own rule"):
        mapping.ranked_price_of(dict(f, primitive=bad))


def test_a_synthesis_method_beside_b3_adds_its_term_to_the_expected_base(atlas_scaled):
    """A method on the data QFT keeps that family's rotations as rotations (one method per site), priced at B3's own
    eps; the expected price is B3's T plus the method's term. Fails if the data sites are probed, the term is priced at
    another tolerance, or the base is not B3's projection."""
    eng = engine.load()
    P = eng.library.sto_reference_policies()[eng.tables.PAIR]
    v = pricing.price_views(P, "t", "1e-2", ["full"], measured=True, full_primitive=B3,
                            fallback={"data": "fallback"})["full"]
    prim, exp = v["full"]["primitive"], v["full"]["expected"]
    assert prim["keptScopes"] == ["data"] and prim["pricingRule"] == fb3.RULE
    assert exp["baseT"] == prim["T"] and exp["baseQubits"] == prim["qubits"]
    assert exp["T"] == pytest.approx(prim["T"] + sum(t["T"] for t in exp["terms"]), rel=1e-12)
    assert v["full"]["synthesis"]["eps"] == prim["eps"]


# --------------------------------------------------------------------------- beside a catalytic step, beside the driver
STEP2 = {"step2": {"backend": "catalytic", "max_error": "5e-4"}}
DRIVER = {"schema": "forshor.aqft-driver/v1", "work": {"choice": "directCT", "t": 85}}


def test_b3_beside_a_catalytic_step_probes_what_the_step_leaves(ref, atlas_scaled):
    """Lean's catalyticStepPrimitive is discharged: the step takes its own leaves (exact additions into the run's gradient)
    and the probe takes every phase site catalyticB2 would kick beside the same step. Fails if the step's sites are probed
    too, if the step's allowance is not a claim on the pool, or if the step's gradient is dropped beside B3."""
    from export_v2 import steps_compose as sc
    P, full = ref
    b2 = sc.project_primitive(P, full, B2, design=STEP2, measured=True)
    r = fb3.project_reference(P, full, B3, design=STEP2, measured=True)
    plain = fb3.project_reference(P, full, B3, measured=True)
    assert r["b3Sites"] == b2["b2Sites"] < plain["b3Sites"]
    assert Fraction(r["budget"]["claimed"]) == Fraction(b2["budget"]["claimed"]) > 0
    assert r["catalyst"]["bFamilies"] == b2["catalyst"]["bFamilies"] and r["catalyst"]["bFamilies"] is not None
    assert r["mode"] == "full-board-primitive-b3-reference-measured"
    _ledger_partitions_the_pool(r)


def test_b3_beside_the_driver_probes_what_the_driver_does_not_build(atlas_scaled):
    """Lean's aqftExclusive is discharged: the driver rebuilds its families' transforms and the probe takes every other
    phase site, the sites catalyticB2 kicks beside the same driver; the driver's allowance is claimed first. Fails if
    `price_views` refuses the pair, sends it to the frozen catalytic module, or probes the driver's own transforms."""
    eng = engine.load()
    P = eng.library.sto_reference_policies()[eng.tables.PAIR]
    b2 = pricing.price_views(P, "t", "1e-2", ["full"], measured=True, aqft=DRIVER, full_primitive=B2)["full"]["full"]
    v = pricing.price_views(P, "t", "1e-2", ["full"], measured=True, aqft=DRIVER, full_primitive=B3)["full"]["full"]
    r = v["primitive"]
    assert (r["mode"], r["pricingRule"], r["rankedTKind"]) == (fb3.AQFT_MODE, fb3.RULE, "expectedAdaptive")
    assert r["b3Sites"] == b2["primitive"]["b2Sites"] and r["TBase"] == v["aqft"]["TBase"]
    assert Fraction(r["budget"]["claimed"]) == Fraction(v["aqft"]["budget"]["allowance"])
    assert r["rsRotations"] == b2["primitive"]["rsRotations"] and r["catalyst"]["bFamilies"] is None
    assert mapping.ranked_price_of(v)["T"] == r["T"]
    _ledger_partitions_the_pool(r)


def test_b3_beside_the_driver_at_the_pinned_atlas_is_the_atlas_refusal():
    """Without the scaled atlas the board's census beside the driver still exceeds what the atlas certifies at 1e-2: the
    one refusal is the mathematical one, `R:kick-b3-atlas`. Fails if the pair is refused by any other name."""
    eng = engine.load()
    P = eng.library.sto_reference_policies()[eng.tables.PAIR]
    with pytest.raises(fbp.PrimitiveRefused, match="^R:kick-b3-atlas"):
        pricing.price_views(P, "t", "1e-2", ["full"], measured=True, aqft=DRIVER, full_primitive=B3)


# --------------------------------------------------------------------------- the fork
def test_the_rule_hashes_the_frozen_modules_it_extends_and_checks_agreement(ref, atlas_scaled):
    """The fingerprint covers this file and the frozen ones it reads; a census that is not the frozen projection's is
    refused. Fails if the fork stops hashing what it depends on or stops checking that it agrees."""
    P, full = ref
    assert fb3.rule_fingerprint() != fbp.rule_fingerprint() and len(fb3.rule_fingerprint()) == 64
    real = fbp.project_reference
    r = fb3.project_reference(P, full, B3, measured=True)
    block = dict(r, timeline=dict(r["timeline"], peakExtra=r["timeline"]["peakExtra"] + 1))
    with pytest.raises(fbp.PrimitiveRefused, match="^R:primitive-sites"):
        fb3._agrees_with_frozen(real(P, full, B2, measured=True), block)
    with pytest.raises(fbp.PrimitiveRefused, match="^R:primitive-selector"):
        fb3.project_reference(P, full, B2)
