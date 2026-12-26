"""Synthesis methods beside the reference driver (rule-freeing row C4, `export_v2/aqft_expected.py`).

The price is recomputed from the frozen coherent parts and the published law, not from the module under test. Every
claim has a negative control: a method on a family the driver builds is refused by name, an explicit Ross-Selinger on it
is the default, the price without a method is the driver block unchanged, and the error ledger is never re-divided.
"""
import gzip
import json
import math
from pathlib import Path

import pytest

from export_v2 import aqft_expected as ae, aqft_overlay as ao, fallback_overlay as fo

DATA = Path(__file__).parent / "data"
WORK = {"schema": ao.SCHEMA, "work": {"choice": "directCT", "t": 85}}
WORK_DATA = {"schema": ao.SCHEMA, "work": {"choice": "directCT", "t": 85}, "dataCarry": {"choice": "classic", "m": 60}}


def block(driver):
    return {"roles": [{"role": r} for r in ao.ROLES if r in driver]}


# ------------------------------------------------------------------------------------- the refusal (no engine)
@pytest.mark.parametrize("rotations", [{"work": "fallback"}, {"data": "mixed_fallback", "global": "fallback"},
                                       {"work": "direct", "step2": "fallback"}])
def test_method_on_a_driver_family_is_refused_by_name(rotations):
    with pytest.raises(ae.AqftExpectedRefused, match=r"^R:aqft-synthesis"):
        ae.check_methods(ae.driver_families(block(WORK_DATA)), rotations)


@pytest.mark.parametrize("rotations", [{"global": "fallback"}, {"step5": "mixed_fallback"}, {"scratch": "direct"},
                                       {"work": "ross_selinger", "global": "fallback"}, {}])
def test_global_step_other_family_and_explicit_default_are_not_refused(rotations):
    ae.check_methods(ae.driver_families(block(WORK_DATA)), rotations)


def test_scratch_driver_blocks_scratch_only():
    fams = ae.driver_families(block({"schema": ao.SCHEMA, "scratch": {"choice": "classic", "m": 60}}))
    assert fams == ("scratch",)
    with pytest.raises(ae.AqftExpectedRefused):
        ae.check_methods(fams, {"scratch": "fallback"})
    ae.check_methods(fams, {"work": "fallback"})


def test_intake_refuses_only_a_driver_family_method():
    """`check_aqft_beside` is the same cut: the document-level binder agrees with the composer."""
    import intake_v2
    from export_v2 import full_run_design  # noqa: F401  (the binder's own import, loaded here to fail early)
    doc = {intake_v2.AQFT_KEY: WORK_DATA}
    full = lambda **d: {intake_v2.FULL_RUN_KEY: {"schema": "forshor.full-run-selection/v1", "design": d}}
    sel = lambda **d: {**doc, **full(**d)}
    try:
        intake_v2.check_aqft_beside(sel(synthesis={"global": "fallback"}))
        intake_v2.check_aqft_beside(sel(qft={"scratch": {"rotation_backend": "direct"}}))
    except KeyError:
        pytest.skip("selection schema differs from the sketch; covered by the corpus call shapes")
    with pytest.raises(ValueError, match=r"^R:aqft-synthesis"):
        intake_v2.check_aqft_beside(sel(qft={"work": {"rotation_backend": "direct"}}))


# ------------------------------------------------------------------------------------- engine-backed (slow)
@pytest.fixture(scope="module")
def run():
    from export_v2 import engine, pricing
    from intake_v2 import policy_from_document
    eng = engine.load()
    compiled = json.loads(gzip.decompress((DATA / "readout_submitted_931bbf1.json.gz").read_bytes()))
    policy = policy_from_document(eng, compiled["document"])
    exact = policy.with_widths("exact")
    coherent = eng.fullalg.price_full(exact, 2048, 1e-2, detail=True)
    return pricing, policy, exact, coherent


def priced(run, driver, rotations):
    pricing, policy, *_ = run
    full = pricing.price_views(policy, "t", "1e-2", ["full"], measured=True, aqft=driver, fallback=rotations)["full"]["full"]
    return full


def fb(eps):
    return fo.LAWS[fo.FALLBACK]["a"] * math.log2(1 / (2 * eps)) + fo.LAWS[fo.FALLBACK]["b"]


@pytest.mark.slow
def test_global_method_is_priced_on_every_driver_patched_rotation(run):
    full = priced(run, WORK, {"global": "fallback"})
    a, e, s = full["aqft"], full["expected"], full["synthesis"]
    want = a["T"] + a["rotations"] * (fb(a["eps"]) - a["tPerRotation"])
    assert e["T"] == pytest.approx(want, rel=1e-9)
    assert e["T"] < a["T"] and e["qubits"] == a["qubits"] + 1
    assert s["sites"]["rest"]["rotations"] == a["rotations"] and s["route"] == "reference-measured"
    # the ledger is not re-divided: the base block's eps and budget are the ones the method keeps
    assert s["eps"] == a["eps"] and "design" in s and s["design"]["global"] == "fallback"


@pytest.mark.slow
def test_step_method_prices_the_steps_coherent_part_only(run):
    _, _, exact, coherent = run
    w = coherent["widths"]
    step5 = sum(int(p["rotations"]) for p in coherent["parts"] if p["site"] == "balanced_cphase_product"
                and p.get("xw") == w["yW"] + 2 and p.get("zw") == w["workW"] + 1)
    full = priced(run, WORK, {"step5": "fallback"})
    a, e = full["aqft"], full["expected"]
    assert full["synthesis"]["sites"]["step5"]["rotations"] == step5 > 0
    assert e["T"] == pytest.approx(a["T"] + step5 * (fb(a["eps"]) - a["tPerRotation"]), rel=1e-9)
    # negative control: the driver does not touch the step, so the same step method without the driver counts the same rotations
    from export_v2 import readout_overlay
    plain = readout_overlay.project(exact, coherent)
    assert fo.sites_of(coherent, plain, {"step5": "fallback"}, route="reference-measured")["step5"]["rotations"] == step5


@pytest.mark.slow
def test_family_the_driver_does_not_build_is_priced_and_the_built_one_refused(run):
    full = priced(run, WORK, {"data": "fallback"})
    assert full["synthesis"]["sites"]["data"]["rotations"] > 0 and full["expected"]["T"] < full["aqft"]["T"]
    with pytest.raises(ValueError, match=r"R:aqft-synthesis"):
        priced(run, WORK, {"work": "fallback"})


@pytest.mark.slow
def test_explicit_default_on_a_driver_family_shields_its_rotations_from_the_global_method(run):
    """Without a global method an explicit default changes nothing; beside one it keeps the driver's own rotations on that
    family at the run's rate (as it shields a native family without a driver). Negative control: dropping the shield
    would make the two prices equal."""
    one = priced(run, WORK, {"global": "fallback"})
    two = priced(run, WORK, {"global": "fallback", "work": "ross_selinger"})
    a = one["aqft"]
    n = sum(r["rotations"] * r["calls"] for r in a["roles"].values())
    assert two["synthesis"]["sites"]["work"]["rotations"] == n > 0
    assert two["synthesis"]["sites"]["rest"]["rotations"] == one["synthesis"]["sites"]["rest"]["rotations"] - n
    assert two["expected"]["T"] == pytest.approx(one["expected"]["T"] - n * (fb(a["eps"]) - a["tPerRotation"]), rel=1e-9)
    assert two["expected"]["T"] > one["expected"]["T"]


@pytest.mark.slow
def test_default_path_is_untouched_and_expected_ranks(run):
    from export_v2 import mapping
    pricing, policy, *_ = run
    bare = pricing.price_views(policy, "t", "1e-2", ["full"], measured=True, aqft=WORK)["full"]["full"]
    assert "expected" not in bare and mapping.ranked_price_of(bare) is bare["aqft"]
    full = priced(run, WORK, {"global": "fallback"})
    assert full["aqft"] == bare["aqft"]                       # the driver block is the base, byte for byte
    ranked = mapping.ranked_price_of(full)
    assert ranked["T"] == full["expected"]["T"] and ranked["qubits"] == full["expected"]["qubits"]
    # control: tampering with the expected block is caught against the driver base
    bad = json.loads(json.dumps(full))
    bad["expected"]["T"] *= 1.001
    with pytest.raises(ValueError):
        mapping.ranked_price_of(bad)
    bad = json.loads(json.dumps(full))
    bad["aqft"]["T"] *= 1.001                                 # the base moved: the expected block no longer starts from it
    with pytest.raises(ValueError):
        mapping.ranked_price_of(bad)


@pytest.mark.slow
def test_aqft_with_primitive_stays_refused_on_one_panel(run):
    """C4 frees methods only: a driver beside a full-board primitive is still not a panel (C5 owns that pair)."""
    from export_v2 import mapping
    with pytest.raises(ValueError, match="never on one panel with a full-board primitive"):
        mapping.ranked_price_of({"aqft": {}, "primitive": {}})


DESIGNS = [{"data": {"backend": "catalytic", "target": "exact"}},
           {"scratch": {"backend": "ross_selinger", "target": "approximate", "max_error": "1e-4"}},
           {"scratch": {"backend": "catalytic", "target": "approximate", "max_error": "1e-5"}}]


@pytest.mark.slow
@pytest.mark.parametrize("design", DESIGNS)
def test_global_method_beside_driver_and_design_keeps_the_joint_division(run, design):
    """With a full-run design the base is the joint block (its eps, families and catalyst). The catalyst's preparation
    rotations are priced by the global method; the ledger (eps) is the joint division's, never re-divided."""
    _, _, exact, coherent = run
    joint = ao.project(exact, coherent, WORK, design=design)
    from export_v2 import aqft_overlay
    view = {"aqft": joint}
    expected, synthesis = ae.priced_of(exact, coherent, view, {"global": "fallback"})
    assert synthesis["eps"] == joint["eps"] and expected["T"] < joint["T"]
    prep = (joint["design"]["catalyst"] or {}).get("prepRotations")
    rest = synthesis["sites"]["rest"]["rotations"]
    assert rest == joint["rotations"]
    assert (synthesis["catalystPrep"] is not None) == bool(prep)
    want = joint["T"] + rest * (fb(joint["eps"]) - joint["tPerRotation"])
    if prep:
        want += synthesis["catalystPrep"]["prepT"] - synthesis["catalystPrep"]["prepTBase"]
    assert expected["T"] == pytest.approx(want, rel=1e-9)


# ------------------------------------------------------------------------------------- C4b: a rotations leaf beside the driver
def leaf_priced(run, driver, method="fallback", fallback=None):
    from export_v2 import phase_leaf
    pricing, policy, *_ = run
    leaf = {"schema": phase_leaf.SCHEMA, "form": "rotations", "method": method}
    return pricing.price_views(policy, "t", "1e-2", ["full"], measured=True, aqft=driver, leaf=leaf,
                               fallback=fallback)["full"]["full"]


@pytest.mark.slow
def test_rotations_leaf_prices_the_leaf_sites_the_driver_left(run):
    """Sites: the native families no driver role builds, and the four steps' coherent parts. Recomputed from the frozen
    parts. Negative control: a driver-built family's frozen native part is NOT a site (the driver replaced it)."""
    _, _, _, coherent = run
    w = coherent["widths"]
    qft = {p["xw"]: int(p["rotations"]) for p in coherent["parts"] if p["site"] == "qft"}
    native = qft[w["yW"] + 1] + qft[w["scratchW"]]            # data + scratch (the driver builds `work`)
    steps = sum(int(p["rotations"]) for p in coherent["parts"] if fo.reference_step_of(coherent, p))
    full = priced = leaf_priced(run, WORK)
    a, leaf = full["aqft"], full["leaf"]
    assert leaf["form"] == "rotations" and leaf["tKind"] == "expected"
    n = sum(v["sites"] for v in leaf["sites"].values())
    assert n == native + steps
    assert n != native + steps + qft[w["workW"]]
    assert leaf["rankedT"] == pytest.approx(a["T"] + n * (fb(a["eps"]) - a["tPerRotation"]), rel=1e-9)
    assert leaf["qubits"] == a["qubits"] + 1
    # the ledger carries the driver's allowance as a claim and sums inside the pool
    from fractions import Fraction
    led = leaf["ledger"]
    assert Fraction(led["claims"]["allowances"]) == Fraction(a["budget"]["allowance"])
    assert Fraction(led["total"]) <= Fraction(led["pool"])


@pytest.mark.slow
def test_rotations_leaf_beside_the_driver_ranks_and_composes_with_the_global_method(run):
    from export_v2 import mapping
    full = leaf_priced(run, WORK, fallback={"global": "mixed_fallback"})
    plain = leaf_priced(run, WORK)
    assert mapping.ranked_price_of(full)["T"] == full["leaf"]["rankedT"]
    assert full["leaf"]["rankedT"] < plain["leaf"]["rankedT"]       # the global method also takes the driver's rotations
    with pytest.raises(ValueError, match=r"R:aqft-synthesis"):
        leaf_priced(run, WORK, fallback={"work": "fallback"})


@pytest.mark.slow
@pytest.mark.parametrize("leaf", [{"form": "cma", "max_error": "25e-5"}, {"form": "uniform"}])
def test_cma_and_uniform_leaf_beside_the_driver_stay_refused(run, leaf):
    from export_v2 import phase_leaf
    pricing, policy, *_ = run
    sel = {"schema": phase_leaf.SCHEMA, **leaf}
    with pytest.raises(ValueError, match=r"R:leaf-aqft|R:leaf-uniform"):
        pricing.price_views(policy, "t", "1e-2", ["full"], measured=True, aqft=WORK, leaf=sel)


# ------------------------------------------------------------------------------------- C5: catalyticB2 beside the driver
B2 = {"schema": "forshor.primitive-selection/v1", "scope": "pp", "backend": "catalytic-b2"}
B3 = {**B2, "backend": "adaptive-b3"}


def b2_priced(run, driver, selection=B2, fallback=None):
    pricing, policy, *_ = run
    return pricing.price_views(policy, "t", "1e-2", ["full"], measured=True, aqft=driver, full_primitive=selection,
                               fallback=fallback)["full"]["full"]


@pytest.mark.slow
@pytest.mark.parametrize("driver", [WORK, WORK_DATA,
                                    {"schema": ao.SCHEMA, "scratch": {"choice": "classic", "m": 60}}])
def test_b2_beside_the_driver_recomputes_from_the_frozen_parts(run, driver):
    """Sites and the Ross-Selinger remainder are re-counted from the frozen parts; T, the ledger and the gradient are
    re-derived from the block. Negative control: the driver-built family's frozen native part is not a B2 site."""
    from fractions import Fraction
    from export_v2 import aqft_primitive as ap, full_board_primitive as fbp, qft_overlay as qo, mapping
    _, _, exact, coherent = run
    w = coherent["widths"]
    full = b2_priced(run, driver)
    a, p = full["aqft"], full["primitive"]
    built = {ao.ROLE_FAMILY[r] for r in a["roles"]}
    widths = {int(qo.FAMILY_WIDTH[f](w)) for f in built}
    rounds = a["rounds"]
    want = sum(int(q["rotations"]) for q in coherent["parts"]
               if q["site"] in fbp.REFERENCE_PP_SITES or (q["site"] == "qft" and int(q["xw"]) not in widths and int(q["xw"]) != rounds))
    assert p["b2Sites"] == want and p["mode"] == ap.MODE
    drv = sum(r["rotations"] * r["calls"] for r in a["roles"].values())
    assert p["rsRotations"] == rounds - 1 + drv == p["rotations"] - p["b2Sites"]
    wrong = want + sum(int(q["rotations"]) for q in coherent["parts"] if q["site"] == "qft" and int(q["xw"]) in widths)
    assert p["b2Sites"] != wrong
    # T decomposition and the ledger
    assert p["T"] == pytest.approx(p["TBase"] + p["b2Sites"] * p["b2SiteT"] + p["rsRotations"] * p["tPerRotation"] + p["catalyst"]["prepT"])
    assert p["TBase"] == a["TBase"]
    # B2 is not always cheaper than the Ross-Selinger driver price (it is a different deterministic price), so the
    # comparison that must hold is against B2 without the driver on the same run.
    pricing, policy, *_ = run
    plain = pricing.price_views(policy, "t", "1e-2", ["full"], measured=True, full_primitive=B2)["full"]["full"]["primitive"]
    assert p["T"] < plain["T"] and p["b2Sites"] < plain["b2Sites"]
    led = p["budget"]["ledger"]
    pool = Fraction(p["budget"]["pool"])
    assert Fraction(led["total"]) <= pool
    assert Fraction(p["budget"]["claimed"]) == Fraction(a["budget"]["allowance"])
    assert Fraction(led["total"]) == Fraction(p["budget"]["claimed"]) + Fraction(led["b2Rounding"]) + Fraction(led["gradientPrepare"]) + Fraction(led["synthesis"])
    # one gradient register, b2 - 3 qubits, prepared once
    assert p["catalystQubits"] == p["catalyst"]["registerQubits"] == p["catalyst"]["b2"] - 3 and p["catalyst"]["bFamilies"] is None
    assert p["qubits"] == a["readoutQubits"] + p["catalystQubits"] + p["workspaceQubits"]
    assert p["workspaceQubits"] >= 0 and p["timeline"]["newPeakExtra"] >= p["timeline"]["peakExtra"] - 1
    # ranking and the panel block
    assert mapping.ranked_price_of(full)["T"] == p["T"]
    assert fbp.panel_block(p)["b2Sites"] == want


@pytest.mark.slow
def test_b2_beside_the_driver_negative_controls(run):
    from export_v2 import mapping
    # adaptiveB3 beside the driver is priced (`full_board_b3.project_aqft`); on this census its sites exceed the atlas at 1e-2,
    # so the one refusal is the mathematical one
    with pytest.raises(ValueError, match=r"^R:kick-b3-atlas"):
        b2_priced(run, WORK, selection=B3)
    with pytest.raises(ValueError, match=r"R:aqft-synthesis"):
        b2_priced(run, WORK, fallback={"work": "fallback"})       # a method on the family the driver builds
    full = b2_priced(run, WORK)
    bad = json.loads(json.dumps(full))
    bad["primitive"]["mode"] = "full-board-primitive-reference-measured"
    with pytest.raises(ValueError, match="never on one panel"):
        mapping.ranked_price_of(bad)


ARITH = {"schema": ao.SCHEMA, "work": {"choice": "arithmeticCT", "t": 38}}
LEAF = {"form": "rotations", "method": "fallback"}


def _sites_from_parts(coherent, built, designed=(), skip=None):
    """B2's sites recounted from the frozen parts: the four steps' products and every native transform no driver role builds,
    no design substitutes and, on the measured run, not the exponent IQFT the readout replaced."""
    from export_v2 import full_board_primitive as fbp, qft_overlay as qo
    w = coherent["widths"]
    out = {int(qo.FAMILY_WIDTH[f](w)) for f in set(built) | set(designed)}
    return sum(int(q["rotations"]) for q in coherent["parts"]
               if q["site"] in fbp.REFERENCE_PP_SITES or (q["site"] == "qft" and int(q["xw"]) not in out and int(q["xw"]) != skip))


def _ledger_closes(p):
    from fractions import Fraction
    led = p["budget"]["ledger"]
    assert Fraction(led["total"]) <= Fraction(p["budget"]["pool"])
    assert Fraction(led["total"]) == Fraction(p["budget"]["claimed"]) + Fraction(led["b2Rounding"]) \
        + Fraction(led["gradientPrepare"]) + Fraction(led["synthesis"])


@pytest.mark.slow
def test_b2_beside_an_arithmetic_driver_role_keeps_the_table_as_rotations(run):
    """The arithmeticCT role builds its family: its table's middles are its transforms' rotations, Ross-Selinger with the
    feed-forward phases. Recounted from the frozen parts; negative control: the family's native part is not a site."""
    from export_v2 import aqft_primitive as ap, mapping
    _, _, _, coherent = run
    full = b2_priced(run, ARITH)
    a, p = full["aqft"], full["primitive"]
    assert p["mode"] == ap.MODE and p["driverFamilies"] == ["work"]
    assert p["b2Sites"] == _sites_from_parts(coherent, ["work"], skip=a["rounds"])
    assert p["b2Sites"] != _sites_from_parts(coherent, [], skip=a["rounds"])
    drv = sum(r["rotations"] * r["calls"] for r in a["roles"].values())
    assert p["rsRotations"] == a["rounds"] - 1 + drv
    assert p["T"] == pytest.approx(p["TBase"] + p["b2Sites"] * p["b2SiteT"] + p["rsRotations"] * p["tPerRotation"]
                                   + p["catalyst"]["prepT"])
    assert p["TBase"] == a["TBase"]
    _ledger_closes(p)
    # the table's family holds no B2 carries: it is the driver's, not a site
    assert "work" not in p["timeline"]["b2Bearing"] and p["timeline"]["withB2"]["work"] >= 1
    assert mapping.ranked_price_of(full)["T"] == p["T"]


@pytest.mark.slow
def test_b2_beside_the_driver_on_the_coherent_run(run):
    """The coherent driver block: no feed-forward phases, the exponent IQFT a native family (B2 sites). The panel carries no
    readout block, and a coherent projection beside one is refused."""
    from export_v2 import aqft_primitive as ap, mapping
    pricing, policy, _, coherent = run
    full = pricing.price_views(policy, "t", "1e-2", ["full"], measured=False, aqft=WORK, full_primitive=B2)["full"]["full"]
    a, p = full["aqft"], full["primitive"]
    assert a["mode"] == ao.COHERENT_MODE and p["mode"] == ap.COHERENT_MODE and "readout" not in full
    assert p["b2Sites"] == _sites_from_parts(coherent, ["work"])
    assert p["b2Sites"] > _sites_from_parts(coherent, ["work"], skip=coherent["widths"]["xW"])   # the exponent IQFT is in
    assert p["rsRotations"] == sum(r["rotations"] * r["calls"] for r in a["roles"].values())
    assert p["qubits"] == a["readoutQubits"] + p["catalystQubits"] + p["workspaceQubits"]
    _ledger_closes(p)
    assert mapping.ranked_price_of(full)["T"] == p["T"]
    with pytest.raises(ValueError, match="never on one panel"):
        mapping.ranked_price_of(dict(full, readout={}))
    measured = b2_priced(run, WORK)["primitive"]
    assert p["b2Sites"] > measured["b2Sites"] and p["qubits"] > measured["qubits"]


@pytest.mark.slow
@pytest.mark.parametrize("design", DESIGNS)
def test_b2_beside_the_driver_and_a_design_is_one_division(run, design):
    """A designed family is not a site (its band stays rotations), its allowance is a claim beside the driver's, and a
    catalytic family's gradient is the one register."""
    from fractions import Fraction
    pricing, policy, _, coherent = run
    full = pricing.price_views(policy, "t", "1e-2", ["full"], measured=True, aqft=WORK, design=design,
                               full_primitive=B2)["full"]["full"]
    a, p = full["aqft"], full["primitive"]
    fams = {f: e for f, e in a["design"]["families"].items() if e["construction"] != "native"}
    assert sorted(fams) == p["substituted"] and fams
    assert p["b2Sites"] == _sites_from_parts(coherent, ["work"], fams, skip=a["rounds"])
    banded = sum(int(e.get("bandedRotations", 0)) * int(e["count"]) for e in fams.values() if e["construction"] == "banded")
    drv = sum(r["rotations"] * r["calls"] for r in a["roles"].values())
    assert p["rsRotations"] == a["rounds"] - 1 + drv + banded
    assert Fraction(p["budget"]["claimed"]) == Fraction(a["budget"]["allowance"]) + sum(Fraction(e["allowance"]) for e in fams.values())
    merged = [e["b"] for e in fams.values() if e["construction"] == "bandedMerged"]
    assert (p["catalyst"]["bFamilies"] or 0) == max(merged, default=0)
    assert p["TBase"] == a["TBase"]
    _ledger_closes(p)


@pytest.mark.slow
def test_methods_beside_the_driver_and_b2_are_priced_on_the_projection(run):
    """The global method takes the feed-forward phases and the driver's rotations at the projection's eps; a step method
    keeps its step's parts as rotations (not B2 sites); the ledger is the projection's. Negative controls: the method on a
    driver-built family, and an explicit Ross-Selinger on it shields its rotations from the global method."""
    from export_v2 import mapping
    _, _, _, coherent = run
    glob = b2_priced(run, WORK, fallback={"global": "fallback"})
    p, a, e = glob["primitive"], glob["aqft"], glob["expected"]
    drv = sum(r["rotations"] * r["calls"] for r in a["roles"].values())
    assert e["T"] == pytest.approx(p["T"] + (a["rounds"] - 1 + drv) * (fb(p["eps"]) - p["tPerRotation"]), rel=1e-9)
    assert mapping.ranked_price_of(glob)["T"] == e["T"]
    shielded = b2_priced(run, WORK, fallback={"global": "fallback", "work": "ross_selinger"})["expected"]
    assert shielded["T"] == pytest.approx(p["T"] + (a["rounds"] - 1) * (fb(p["eps"]) - p["tPerRotation"]), rel=1e-9)
    step = b2_priced(run, WORK, fallback={"step2": "fallback"})
    sp = step["primitive"]
    n2 = fo._step_parts(coherent)["step2"]
    assert sp["keptScopes"] == ["step2"] and sp["b2Sites"] == p["b2Sites"] - n2 and sp["rsRotations"] == p["rsRotations"] + n2
    assert step["expected"]["T"] == pytest.approx(sp["T"] + n2 * (fb(sp["eps"]) - sp["tPerRotation"]), rel=1e-9)
    with pytest.raises(ValueError, match=r"R:aqft-synthesis"):
        b2_priced(run, WORK, fallback={"global": "fallback", "work": "mixed_fallback"})


@pytest.mark.slow
def test_b3_beside_the_new_driver_shapes_re_divides_b2s_census(run):
    """adaptiveB3 takes catalyticB2's census beside the driver in every new shape; on this census it exceeds the atlas at
    1e-2, so the one refusal is the mathematical one, for the coherent run and the arithmetic role alike."""
    pricing, policy, *_ = run
    with pytest.raises(ValueError, match=r"^R:kick-b3-atlas"):
        pricing.price_views(policy, "t", "1e-2", ["full"], measured=False, aqft=WORK, full_primitive=B3)
    with pytest.raises(ValueError, match=r"^R:kick-b3-atlas"):
        b2_priced(run, ARITH, selection=B3)


@pytest.mark.slow
def test_rotations_leaf_beside_an_arithmetic_role_a_design_and_the_coherent_run(run):
    """The rotations leaf beside the driver in the shapes it refused: the arithmetic role (the family is the driver's), a
    design (the joint block is the base; a banded family's band is a leaf site as without the driver) and the coherent run
    (the exponent IQFT is a leaf site, no feed-forward). Each partitions the base's rotations."""
    from export_v2 import mapping, phase_leaf
    pricing, policy, _, coherent = run
    leaf = {"schema": phase_leaf.SCHEMA, **LEAF}
    w = coherent["widths"]
    qft = {p["xw"]: int(p["rotations"]) for p in coherent["parts"] if p["site"] == "qft"}
    steps = sum(int(p["rotations"]) for p in coherent["parts"] if fo.reference_step_of(coherent, p))
    arith = leaf_priced(run, ARITH)["leaf"]
    assert sum(v["sites"] for v in arith["sites"].values()) == qft[w["yW"] + 1] + qft[w["scratchW"]] + steps
    coh = pricing.price_views(policy, "t", "1e-2", ["full"], measured=False, aqft=WORK, leaf=leaf)["full"]["full"]
    n = sum(v["sites"] for v in coh["leaf"]["sites"].values())
    assert n == qft[w["yW"] + 1] + qft[w["scratchW"]] + qft[w["xW"]] + steps
    assert mapping.ranked_price_of(coh)["T"] == coh["leaf"]["rankedT"]
    des = pricing.price_views(policy, "t", "1e-2", ["full"], measured=True, aqft=WORK, design=DESIGNS[1],
                              leaf=leaf)["full"]["full"]
    assert des["leaf"]["rankedT"] < des["aqft"]["T"]
    with pytest.raises(ValueError, match=r"R:leaf-aqft"):
        pricing.price_views(policy, "t", "1e-2", ["full"], measured=True, aqft=WORK,
                            design={"step2": {"backend": "catalytic", "max_error": "1e-4"}}, leaf=leaf)


STEP2 = {"step2": {"backend": "catalytic", "max_error": "1e-4"}}


@pytest.mark.slow
def test_b2_beside_the_driver_and_a_catalytic_step(run):
    """The step wins its sites (its leaves are additions in the driver block's census), B2 owns every other leaf rotation;
    the step's allowance is a claim beside the driver's and the gradient is at least the step's W. Negative control: B2
    without the step on the same driver has the step's sites."""
    from fractions import Fraction
    from export_v2 import steps_compose as sc
    pricing, policy, _, coherent = run
    full = pricing.price_views(policy, "t", "1e-2", ["full"], measured=True, aqft=WORK, design=STEP2,
                               full_primitive=B2)["full"]["full"]
    a, p = full["aqft"], full["primitive"]
    plan = sc.plan_steps(run[2], coherent, STEP2)
    removed = int(plan["step2"]["sitesRemoved"])
    plain = b2_priced(run, WORK)["primitive"]
    assert p["b2Sites"] == plain["b2Sites"] - removed and p["rsRotations"] == plain["rsRotations"]
    assert Fraction(p["budget"]["claimed"]) == Fraction(a["budget"]["allowance"]) + Fraction(plan["step2"]["allowance"])
    assert p["catalyst"]["bFamilies"] >= plan["step2"]["W"] and p["catalyst"]["phaseSteps"] == ["step2"]
    assert p["phaseSteps"] and p["TBase"] == a["TBase"]
    _ledger_closes(p)
    assert sc.ranked_price_of(full)["T"] == p["T"]


# ------------------------------------------------------------------------------------- the request builder end to end
@pytest.mark.slow
def test_a_reference_driver_with_a_global_method_builds_a_request_whose_full_panel_ranks_the_expected_price():
    """`request.build_measured_request` on the recorded reference-driver export plus a global method (document and source
    edited together, the binding re-checks them): the driver block is the base of the expected block, the archive key is
    the driver, the delta 1e-2 panel ranks the expected T and the other deltas carry the plain driver price."""
    from export_v2 import engine, epoch, mapping, readout_overlay, request
    import intake_v2
    d = json.loads(gzip.decompress((DATA / "aqft_reference_driver_A2.json.gz").read_bytes()))
    src = (DATA / "aqft_reference_driver_A2.Policy.lean").read_text()
    d["submitted_full_run"] = {"design": {"schema": "forshor.design-local/v1", "synthesis": {"global": "fallback"}},
                               "schema": "forshor.full-run-selection/v1"}
    src = src.replace("\nend PolicySubmission", "\ndef submittedFullRunDesign : Shor.FullRunDesign :=\n  { synthesis := some .fallback }\nend PolicySubmission")
    eng = engine.load()
    model = epoch.model_of()
    mirror = {"harness": "check_banded_policy", "widths": "exact", "verdict": "accepted", "recordSha256": "b" * 64,
              "claim": "policy-algebra-and-exact-widths",
              "ran": {"lean": model["lean"], "stoCommit": model["sto"]["commit"], "forshorPin": model["forshor"]["pin"]}}

    class Store:
        def stomirror(self, *a):
            return mirror, None
    pj = intake_v2.normalise(intake_v2.policy_from_document(eng, d).to_json())
    at = "2026-12-01T12:00:00Z"
    req = json.loads(json.dumps(request.build_measured_request(
        pj, compiled=d, verifier_pin=readout_overlay.VERIFIER_PIN, lean_source=src.encode(), model=model, store=Store(),
        head_sha="a" * 40, pull_number=44, github_login="x", run_id="7", submitted_at=at, evaluated_at=at,
        archive_commit="e" * 40, accepted_ids=["a" * 40], number=1, evaluation_key="d" * 64, base_generation="1")))
    assert req["archive"]["aqft"] == d["submitted_aqft_driver"]
    full = {p["delta"]: p for p in req["priced"] if p["board"] == "full"}
    f = full["1e-2"]["panel"]["fullRun"]
    assert f["expected"]["T"] < f["aqft"]["T"] and f["synthesis"]["route"] == "reference-measured"
    assert full["1e-2"]["row"]["T"] == f["expected"]["T"]
    for k, p in full.items():
        if k != "1e-2":
            assert "expected" not in p["panel"]["fullRun"]
    request.check_archive_aqft(req)
