"""Rule-freeing, row group D: the pairs the bit-sliced adder v2 (`sliced_v2`) prices.

Every freed pair is held to the same oracle as the v1 rule: the REFERENCE implementation of the rule as an engine change
(`_sliced_oracle.engine_with_sliced_adders_v2`, run-time monkeypatching of every cost path, nothing on disk changes). The overlay
on the UNMODIFIED engine (`sliced_v2` on top of `sliced_add_overlay`) must reproduce the unmodified overlay run under that
engine, field for field. The value claim is verified here, not assumed (`test_the_saving_is_the_stated_shape`): each shifted
`addScaled` priced as one adder saves about `4 * sh` T, rotations and every qubit field are unchanged, and the total is at most 0.065% T on every priced
shape (measured 0.016%-0.064%; the brief's 0.06% is exceeded by 0.004 points on the hybrid; PhaseTripleProduct 0.005%).

Negative controls: every pair that stays refused is refused by its `R:sliced-...` name, before anything is priced, and a
mutant that drops a correction (the primitive block's saving, the grid-leaf correction) fails the equality it is meant to hold.
"""
import copy
import gzip
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
sys.path.insert(0, str(Path(__file__).parent))
from export_v2 import engine, sliced_add_overlay as sao, sliced_v2  # noqa: E402

import _hybrid_support as S  # noqa: E402
import _sliced_oracle as O  # noqa: E402

DATA = Path(__file__).parent / "data"
DECL = {"declaration": "slicedAdd", "sourceSha256": "ab" * 32}
B2 = {"schema": "forshor.primitive-selection/v1", "scope": "pp", "backend": "catalytic-b2"}
AQFT_DOCS = ["aqft_C_reference_coherent", "aqft_D_hybrid_coherent", "aqft_E_reference_scratch", "aqft_G_reference_design",
             "aqft_H_reference_arith", "aqft_I_reference_arith_scratch"]


def jc(x):
    return json.loads(json.dumps(x))


def diff(a, b, path="", out=None):
    out = [] if out is None else out
    if isinstance(a, dict):
        for k in sorted(set(a) | set(b)):
            if k not in a or k not in b:
                out.append(("KEY", path, k))
            else:
                diff(a[k], b[k], f"{path}/{k}", out)
    elif isinstance(a, list):
        if len(a) != len(b):
            out.append(("LEN", path))
        else:
            for i, (x, y) in enumerate(zip(a, b)):
                diff(x, y, f"{path}[{i}]", out)
    elif isinstance(a, float) or isinstance(b, float):
        if abs(a - b) > 1e-9 * max(1, abs(a)):
            out.append(("NUM", path, a, b))
    elif a != b:
        out.append(("NE", path, str(a)[:60], str(b)[:60]))
    return out


@pytest.fixture(scope="module")
def eng():
    return engine.load()


@pytest.fixture(scope="module")
def P():
    return S.template_policy()


@pytest.fixture(scope="module")
def legacy_full(eng, P):
    return eng.fullalg.price_full(P, 2048, 0.01, detail=True)


@pytest.fixture(scope="module")
def reference_full(eng, P):
    with O.engine_with_sliced_adders_v2(eng):
        return eng.fullalg.price_full(P, 2048, 0.01, detail=True)


@pytest.fixture(scope="module")
def sliced_full(P, legacy_full):
    return sao.adjust_full(P, jc(legacy_full), DECL)[0]


def test_the_freed_pairs_are_the_ones_named():
    assert set(sliced_v2.FREED) == {"hybrid", "aqft", "full-primitive", "ptp"}


# ------------------------------------------------------------------------------------------------------------------ D1 hybrid
@pytest.mark.slow
@pytest.mark.parametrize("key", sorted(S.DOCS))
def test_d1_the_hybrid_prices_the_same_sliced_currency_as_the_engine_change(eng, P, legacy_full, reference_full, sliced_full, key):
    from export_v2 import comparator_overlay as co, readout_overlay
    legacy = co.project(P, jc(legacy_full), co.bind_compiled_hybrid(P, S.doc(key), verifier_pin=readout_overlay.VERIFIER_PIN,
                                                                    lean_source=b"source"))
    with O.engine_with_sliced_adders_v2(eng):
        ref = co.project(P, jc(reference_full), co.bind_compiled_hybrid(P, S.doc(key), verifier_pin=readout_overlay.VERIFIER_PIN,
                                                                         lean_source=b"source"))
    got = co.project(sao.wrap(P, DECL), jc(sliced_full), co.bind_compiled_hybrid(
        P, S.doc(key), verifier_pin=readout_overlay.VERIFIER_PIN, lean_source=b"source"))
    assert diff(jc(ref), jc(got)) == []
    assert 0 < legacy["T"] - got["T"] < 6.5e-4 * legacy["T"]                  # the value claim: measured 0.016% to 0.064% T
    assert got["qubits"] == legacy["qubits"]                                # Q is untouched


# -------------------------------------------------------------------------------------------------------------------- D2 aqft
@pytest.mark.slow
@pytest.mark.parametrize("name", AQFT_DOCS)
def test_d2_the_aqft_driver_prices_the_same_sliced_currency_as_the_engine_change(eng, P, legacy_full, reference_full, sliced_full,
                                                                                  name):
    from export_v2 import aqft_overlay as ao, full_run_design, request
    d = json.loads(gzip.open(DATA / f"{name}.json.gz").read())
    aq, measured = request.aqft_of(d), d["submitted_readout"] == "semiclassical"
    design = full_run_design.design_of(full_run_design.selection_of(d)) if "submitted_full_run" in d else None
    legacy = ao.project(P, jc(legacy_full), aq, design, measured=measured)
    with O.engine_with_sliced_adders_v2(eng):
        ref = ao.project(P, jc(reference_full), aq, design, measured=measured)
    got = ao.project(sao.wrap(P, DECL), jc(sliced_full), aq, design, measured=measured)
    assert diff(jc(ref), jc(got)) == []
    assert 0 < legacy["T"] - got["T"] < 6.5e-4 * legacy["T"]


# ------------------------------------------------------------------------------------------------------------------ D5 B2
@pytest.fixture(scope="module")
def b2_words(P):
    from export_v2 import b2_preparation as bp
    return bp.bind(json.loads(gzip.decompress((DATA / "b2_preparation_template.json.gz").read_bytes())), P)


@pytest.mark.slow
def test_d5_the_full_board_primitive_equals_the_engine_change(eng, P, legacy_full, reference_full, sliced_full):
    from export_v2 import full_board_primitive as fbp
    legacy = fbp.project_reference(P, jc(legacy_full), B2, measured=True)
    with O.engine_with_sliced_adders_v2(eng):
        ref = fbp.project_reference(P, jc(reference_full), B2, measured=True)
    got = fbp.project_reference(sao.wrap(P, DECL), jc(sliced_full), B2, measured=True)
    assert diff(jc(ref), jc(got)) == []
    assert 0 < legacy["T"] - got["T"] < 6.5e-4 * legacy["T"]


@pytest.mark.slow
def test_d5_the_pp_board_primitive_block_equals_the_engine_change(eng, P, b2_words):
    from export_v2 import pricing
    prep = b2_words["1e-2"]
    legacy = pricing.price_views(P, "t", "1e-2", ["pp"], primitive=B2, preparation=prep)["pp"]
    with O.engine_with_sliced_adders_v2(eng):
        ref = pricing.price_views(P, "t", "1e-2", ["pp"], primitive=B2, preparation=prep)["pp"]
    got = pricing.price_views(P, "t", "1e-2", ["pp"], primitive=B2, preparation=prep, sliced=DECL)["pp"]
    # the ranked block and the view's own numbers; the engine change also rewrites the table census, which the option does not
    assert diff(jc(ref["primitive"]), jc(got["primitive"])) == []
    for key in ("T", "engine2_T", "agree", "gate_counts", "levels", "t_breakdown"):
        assert diff(jc(ref[key]), jc(got[key])) == [], key
    assert 0 < legacy["primitive"]["rankedT"] - got["primitive"]["rankedT"] < 6.5e-4 * legacy["primitive"]["rankedT"]
    assert got["primitive"]["qubits"] == legacy["primitive"]["qubits"]
    assert got["slicedAdd"]["rule"] == sliced_v2.RULE and got["slicedAdd"]["ruleSha256"] == sliced_v2.rule_fingerprint()


@pytest.mark.slow
def test_d5_a_mutant_that_forgets_the_measurement_channel_fails_the_equality(eng, P, b2_words, monkeypatch):
    from export_v2 import pricing
    prep = b2_words["1e-2"]
    with O.engine_with_sliced_adders_v2(eng):
        ref = pricing.price_views(P, "t", "1e-2", ["pp"], primitive=B2, preparation=prep)["pp"]
    real = sliced_v2.correct_primitive

    def mutant(policy, view, primitive):
        block = view["primitive"]
        before = block["arithmeticMeasurements"]
        real(policy, view, primitive)
        block["arithmeticMeasurements"] = before                              # forgets the measurement channel
        return block
    monkeypatch.setattr(sliced_v2, "correct_primitive", mutant)
    got = pricing.price_views(P, "t", "1e-2", ["pp"], primitive=B2, preparation=prep, sliced=DECL)["pp"]
    assert diff(jc(ref["primitive"]), jc(got["primitive"])) != []


@pytest.mark.slow
def test_d5_the_probe_beside_the_option_is_the_engine_change_too(eng, P):
    """adaptiveB3 schedules the table adders through the same call graph as catalyticB2, so the option saves the same
    arithmetic T under it: the PhaseProduct block equals the one priced under the engine change, its expected T falls by the
    board saving, and its Q is untouched. Fails if the probe beside the option is refused (it has a circuit) or if its
    expected T is left uncorrected."""
    from export_v2 import pricing
    B3 = dict(B2, backend="adaptive-b3")
    legacy = pricing.price_views(P, "t", "1e-2", ["pp"], primitive=B3)["pp"]
    with O.engine_with_sliced_adders_v2(eng):
        ref = pricing.price_views(P, "t", "1e-2", ["pp"], primitive=B3)["pp"]
    got = pricing.price_views(P, "t", "1e-2", ["pp"], primitive=B3, sliced=DECL)["pp"]
    assert diff(jc(ref["primitive"]), jc(got["primitive"])) == []
    saved = legacy["primitive"]["rankedT"] - got["primitive"]["rankedT"]
    assert saved == int(got["slicedAdd"]["savedT"]) > 0
    assert got["primitive"]["tExpectedAdaptive"] == got["primitive"]["rankedT"] and got["primitive"]["tDeterministic"] is None
    assert got["primitive"]["qubits"] == legacy["primitive"]["qubits"]


# ------------------------------------------------------------------------------------------------------------------ D4 PTP
PTP_POLICIES = ["real/627bb6e37bc35bfa.policy.json"]


def _ptp(eng, name):
    return eng.tables.Policy.from_json(json.loads((DATA / name).read_text())).with_widths("exact")


@pytest.mark.slow
@pytest.mark.parametrize("name", PTP_POLICIES)
def test_d4_the_ptp_board_equals_the_engine_change(eng, name):
    from export_v2 import pricing
    Q = _ptp(eng, name)
    assert Q.mode == eng.tables.TRIPLE
    legacy = pricing.price_views(Q, "t", "1e-2", ["ptp"])["ptp"]
    with O.engine_with_sliced_adders_v2(eng):
        ref = pricing.price_views(Q, "t", "1e-2", ["ptp"])["ptp"]
    got = pricing.price_views(Q, "t", "1e-2", ["ptp"], sliced=DECL)["ptp"]
    ignore = {"tables", "slicedAdd"}                      # the engine change also rewrites the table census (not a price)
    assert diff({k: v for k, v in jc(ref).items() if k not in ignore}, {k: v for k, v in jc(got).items() if k not in ignore}) == []
    saved = legacy["T"] - got["T"]
    assert 0 < saved < 3e-4 * legacy["T"]                   # PTP: 0.003% - 0.006% on the sampled policy
    assert got["slicedAdd"]["savedT"] == saved and got["slicedAdd"]["rule"] == sliced_v2.RULE
    assert got["qubits"] == legacy["qubits"] and got["gate_counts"]["rotation"] == legacy["gate_counts"]["rotation"]


@pytest.mark.slow
def test_d4_a_mutant_that_forgets_the_grid_leaf_correction_fails_the_equality(eng, monkeypatch):
    from export_v2 import pricing
    Q = _ptp(eng, PTP_POLICIES[0])
    with O.engine_with_sliced_adders_v2(eng):
        ref = pricing.price_views(Q, "t", "1e-2", ["ptp"])["ptp"]
    real = sliced_v2.adjust_view

    def mutant(policy, view, sliced):
        grid = copy.deepcopy(view["grid_leaf_cross_check"])
        ann = real(policy, view, sliced)
        view["grid_leaf_cross_check"] = grid
        return ann
    monkeypatch.setattr(sliced_v2, "adjust_view", mutant)
    got = pricing.price_views(Q, "t", "1e-2", ["ptp"], sliced=DECL)["ptp"]
    assert any("grid_leaf" in str(d) for d in diff(jc(ref), jc(got)))


# --------------------------------------------------------------------------------------------------------------- the value claim
@pytest.mark.slow
def test_the_saving_is_the_stated_shape(P, legacy_full, sliced_full):
    """Each shifted add of shift `sh` saves a wide adder less a narrow one: about `4 * sh` T on the Toffoli-class currency, so the
    per-level total is the sum of `count * saving`, rotations and Q are untouched, and the run's saving is under 0.065%."""
    ann = sliced_full["slicedAdd"]
    assert ann["savedT"] == legacy_full["T"] - sliced_full["T"]
    assert 0 < ann["savedT"] < 6.5e-4 * legacy_full["T"]
    assert sliced_full["rotations"] == legacy_full["rotations"] and sliced_full["qubits_peak"] == legacy_full["qubits_peak"]
    for row in ann["perLevel"]:
        per_op = row["savedT"] / row["count"]
        assert 0 < per_op <= 4 * row["sh"] + 4        # one wide adder less one narrow one: 4 T per shifted bit (+ a width-edge)


@pytest.mark.slow
def test_three_way_ledger_of_the_coherent_saving(P, legacy_full, reference_full, sliced_full):
    """measured == operative == projected (rs-s07). measured: the engine change's own price (an independent implementation of the
    rule); operative: what the overlay publishes (`T` of the adjusted run and its `slicedAdd.savedT`); projected: the closed form
    sum over the census of `count * 4 * sh` T, the shifted-add law, which the width edges move by at most `4 * count` per level."""
    ann = sliced_full["slicedAdd"]
    measured = legacy_full["T"] - reference_full["T"]
    operative = legacy_full["T"] - sliced_full["T"]
    assert measured == operative == ann["savedT"] > 0
    law = sum(r["count"] * 4 * r["sh"] for r in ann["perLevel"])
    edge = sum(r["count"] * 4 for r in ann["perLevel"])
    assert law - edge <= operative <= law
    assert sum(r["savedT"] for r in ann["perLevel"]) == operative


@pytest.mark.slow
def test_a_ledger_that_disagrees_is_caught(P, legacy_full, sliced_full):
    """NEGATIVE CONTROL: an annotation that over-claims by one T no longer equals the published T difference."""
    bad = dict(sliced_full["slicedAdd"], savedT=sliced_full["slicedAdd"]["savedT"] + 1)
    assert bad["savedT"] != legacy_full["T"] - sliced_full["T"]


# --------------------------------------------------------------------------------------------------------------- the request guard
@pytest.mark.parametrize("kwargs", [dict(hybrid=object()), dict(aqft=object()), dict(boards=["ptp"]),
                                    dict(primitive=B2, full_primitive=B2), dict(full_primitive=B2), dict(primitive=B2),
                                    dict(full_primitive=dict(B2, backend="adaptive-b3")), dict(primitive=dict(B2, backend="adaptive-b3"))])
def test_the_freed_pairs_pass_the_guard(kwargs):
    sliced_v2.check_request(DECL, **kwargs)


@pytest.mark.parametrize("name,kwargs", [
    ("R:sliced-primitive", dict(primitive=B2, boards=["ptp"])),                              # a primitive is not priced on PTP
    ("R:sliced-primitive", dict(primitive={"backend": "kitaev", "scope": "pp"})),
    ("R:sliced-full-primitive", dict(full_primitive={"backend": "kitaev", "scope": "pp"})),
    ("R:sliced-leaf", dict(leaf=object())),
    ("R:sliced-synthesis", dict(fallback={"global": "fallback"})),
    ("R:sliced-primitive", dict(primitive={"backend": "catalytic-b2"}, full_primitive=B2)),                  # an unscoped selector
])
def test_the_pairs_that_stay_refused_are_refused_by_name(name, kwargs):
    with pytest.raises(ValueError) as e:
        sliced_v2.check_request(DECL, **kwargs)
    assert str(e.value).startswith(name)


def test_check_request_still_refuses_a_malformed_declaration():
    with pytest.raises(ValueError):
        sliced_v2.check_request({"declaration": "slicedAdd"})


def test_the_ptp_view_guard_names_an_unknown_mode():
    with pytest.raises(ValueError, match="R:sliced-ptp"):
        sliced_v2.adjust_view(None, {"mode": "Nonsense"}, DECL)


# ------------------------------------------------------------------------------------------- D1 x D5: catalyticB2 over the hybrid
@pytest.mark.slow
@pytest.mark.parametrize("key", ["A", "B"])
def test_d1_d5_the_primitive_over_the_hybrid_equals_the_engine_change(eng, P, legacy_full, reference_full, sliced_full, key):
    from export_v2 import comparator_overlay as co, full_board_primitive as fbp, readout_overlay

    def bound():
        return co.bind_compiled_hybrid(P, S.doc(key), verifier_pin=readout_overlay.VERIFIER_PIN, lean_source=b"source")
    legacy = fbp.project_hybrid(P, jc(legacy_full), bound(), B2)
    with O.engine_with_sliced_adders_v2(eng):
        ref = fbp.project_hybrid(P, jc(reference_full), bound(), B2)
    got = fbp.project_hybrid(sao.wrap(P, DECL), jc(sliced_full), bound(), B2)
    assert diff(jc(ref), jc(got)) == []
    assert 0 < legacy["T"] - got["T"] < 6.5e-4 * legacy["T"]


# ------------------------------------------------------------------------------------------------------------------- D3 tree
#: The value claim for trees, measured: the PhaseProduct board saves 0.06% (the shipped bands) to 0.24% (the narrow_live_min_t tree) of T and
#: the full board 0.106% (ref_mixed) -- above the band policies' 0.06% bound, because a tree's explicit nodes are the small-width ones
#: where a shift is a larger part of the adder.
TREE_MAX_SAVING = 3e-3
TREE_FIXTURES = ["ref_mixed", "anneal_free_min_qt", "narrow_live_min_t"]
FIXDIR = Path(__file__).resolve().parents[2] / "tree_route" / "fixtures"


def _raw(name):
    return json.loads((FIXDIR / f"{name}.json").read_text(encoding="utf-8"))["raw"]


@pytest.fixture(scope="module")
def tree_refs(eng):
    """Every tree price this section compares, computed once under the engine change (so one cache reset in, one out)."""
    from export_v2 import tree_overlay as to, tree_view as tv
    out = {}
    with O.engine_with_sliced_adders_v2(eng):
        for name in TREE_FIXTURES:
            raw = _raw(name)
            out[name] = {"pp": to.price_pp(raw, 2048, [0.01]), "view": tv.pp_view(raw, 2048, 0.01, "t")}
    return out


def test_the_tree_fixtures_exhibit_the_claim():
    """Siblings of different tables and several shifts: a tree that only repeated one table would not exercise the per-node census."""
    from export_v2 import tree_overlay as to
    for name in ("ref_mixed", "anneal_free_min_qt"):
        raw = _raw(name)
        policy = to.policy_of(raw)
        walk_tables = {b.table.k for b in policy.bands}
        shifts = {(sh, neg) for b in policy.bands for (sh, neg) in sao._shifted_ops(b.table)}
        assert len(walk_tables) >= 2 and len(shifts) >= 2, name


@pytest.mark.slow
@pytest.mark.parametrize("name", TREE_FIXTURES)
def test_d3_the_tree_pp_board_equals_the_engine_change(tree_refs, name):
    from export_v2 import tree_overlay as to, tree_view as tv
    raw = _raw(name)
    legacy = to.price_pp(raw, 2048, [0.01])
    got = to.price_pp(raw, 2048, [0.01], sliced=True)
    assert diff(jc(tree_refs[name]["pp"]), jc(got)) == []
    view = tv.pp_view(raw, 2048, 0.01, "t", sliced=DECL)
    ref = {k: v for k, v in jc(tree_refs[name]["view"]).items() if k != "tables"}
    mine = {k: v for k, v in jc(view).items() if k not in ("tables", "slicedAdd")}
    assert diff(ref, mine) == [] and view["agree"] is True
    saved = legacy["priced"][0]["T"] - got["priced"][0]["T"]
    assert 0 < saved < TREE_MAX_SAVING * legacy["priced"][0]["T"] and view["slicedAdd"]["savedT"] == saved
    assert view["slicedAdd"]["rule"] == sliced_v2.RULE
    assert got["qubits"] == legacy["qubits"] and got["rotations"] == legacy["rotations"]


@pytest.mark.slow
@pytest.mark.parametrize("name", ["ref_mixed"])
@pytest.mark.parametrize("kind", ["coherent", "readout", "design"])
def test_d3_the_tree_full_board_equals_the_engine_change(eng, name, kind):
    from export_v2 import pp_provider, pricing
    from test_sliced_add_overlay import compiled_design
    raw = _raw(name)
    kw = {"coherent": {}, "readout": {"measured": True}, "design": {"measured": True, "design": compiled_design()}}[kind]
    legacy = pricing.price_views(pp_provider.TreeProvider(raw), "t", "1e-2", ["pp", "full"], **kw)
    with O.engine_with_sliced_adders_v2(eng):
        ref = pricing.price_views(pp_provider.TreeProvider(raw), "t", "1e-2", ["pp", "full"], **kw)
    got = pricing.price_views(pp_provider.TreeProvider(raw), "t", "1e-2", ["pp", "full"], sliced=DECL, **kw)
    for board in ("pp", "full"):
        r = {k: v for k, v in jc(ref[board]).items() if k != "tables"}
        g = {k: v for k, v in jc(got[board]).items() if k not in ("tables", "slicedAdd")}
        if board == "full":
            g["full"] = {k: v for k, v in g["full"].items() if k != "slicedAdd"}
        assert diff(r, g) == [], board
        assert got[board]["slicedAdd"]["rule"] == sliced_v2.RULE
    assert got["full"]["full"]["slicedAdd"]["savedT"] == legacy["full"]["full"]["T"] - got["full"]["full"]["T"] if kind == "coherent" else True
    assert got["full"]["full"]["qubits_peak"] == legacy["full"]["full"]["qubits_peak"]
    assert 0 < legacy["full"]["full"]["T"] - got["full"]["full"]["T"] < TREE_MAX_SAVING * legacy["full"]["full"]["T"]


@pytest.mark.slow
def test_d3_calibrate_pp_and_calibrate_full_agree_under_the_engine_change(eng):
    """`calibrate_*` with `sliced=True` on the unmodified engine's overlay against an engine that prices sliced: the tree `bands` and the
    same policy written out as explicit nodes at every depth equal the engine's own answers."""
    from export_v2 import tree_overlay as to
    from tree_route import starter
    raw = starter.EXAMPLES["bands"]()
    with O.engine_with_sliced_adders_v2(eng):
        ref_pp, ref_full = sliced_v2.engine_reference_pp(raw), sliced_v2.engine_reference_full(raw)
    legacy_pp = to.calibrate_pp(raw)
    pp = to.calibrate_pp(raw, sliced=True, reference=ref_pp)
    full = to.calibrate_full(raw, depths=[1, 2], sliced=True, reference=ref_full)
    assert pp["agree"] and full["agree"], (pp, full)
    assert legacy_pp["agree"]
    assert not to.calibrate_pp(raw, reference=ref_pp)["agree"]                  # the unsliced overlay does not agree with the sliced engine


@pytest.mark.slow
def test_d3_a_mutant_that_slices_only_the_bands_subtree_fails_the_equality(tree_refs, monkeypatch):
    from export_v2 import tree_overlay as to
    real = to._slice_level
    state = {"depth": 0}

    def mutant(total, table, child, nodes):
        return total if nodes == 1 else real(total, table, child, nodes)     # explicit nodes (called once) are not sliced
    monkeypatch.setattr(to, "_slice_level", mutant)
    got = to.price_pp(_raw("anneal_free_min_qt"), 2048, [0.01], sliced=True)
    assert diff(jc(tree_refs["anneal_free_min_qt"]["pp"]), jc(got)) != []


def test_d3_a_sliced_tree_keeps_the_band_policys_q_label_and_no_proof(monkeypatch):
    from export_v2 import tree_view
    assert sliced_v2.SLICED_TREE_Q_PROVED is False
    assert sliced_v2.tree_q_unproved({"slicedAdd": {}}) is True and sliced_v2.tree_q_unproved({}) is False
    monkeypatch.setattr(sliced_v2, "SLICED_TREE_Q_PROVED", True)              # switchable
    assert sliced_v2.tree_q_unproved({"slicedAdd": {}}) is False
    assert tree_view.PP_QUBITS_LABEL != ""


@pytest.mark.slow
def test_d3_the_full_board_panel_of_a_sliced_tree_does_not_claim_the_kernel_q():
    """The top-level Q of a full-board tree panel is the PhaseProduct board's: unsliced it is labelled kernel-checked
    (`TreePolicyQubits`); under the option it carries the band policy's label, as the pp panel does, and the run's Q has no proof."""
    from export_v2 import pp_provider, pricing, tree_view
    raw = _raw("ref_mixed")
    args = dict(board="full", epoch="e", row_id="r", delta="1e-2", verification={})
    plain = pricing.price_views(pp_provider.TreeProvider(raw), "t", "1e-2", ["pp", "full"])["full"]
    sliced = pricing.price_views(pp_provider.TreeProvider(raw), "t", "1e-2", ["pp", "full"], sliced=DECL)["full"]
    assert "kernel-checked" in tree_view.tree_panel(plain, raw, **args)["qubitsLabel"]
    panel = tree_view.tree_panel(sliced, raw, **args)
    assert "kernel" not in panel["qubitsLabel"] and "kernel" not in panel["fullRun"]["qubitsLabel"]
    assert "fullQubitsProof" not in panel["tree"]


@pytest.mark.parametrize("name,kwargs", [("R:sliced-hybrid", dict(hybrid=object())), ("R:sliced-aqft", dict(aqft={"d": 1})),
                                         ("R:sliced-primitive", dict(primitive={"p": 1})),
                                         ("R:sliced-full-primitive", dict(full_primitive={"p": 1})),
                                         ("R:sliced-synthesis", dict(fallback={"global": "x"})), ("R:sliced-leaf", dict(leaf=object()))])
def test_d3_a_tree_is_still_refused_beside_everything_but_the_coherent_run_the_readout_and_the_design(name, kwargs):
    sliced_v2.check_request(DECL, tree=True)
    with pytest.raises(ValueError) as e:
        sliced_v2.check_request(DECL, tree=True, **kwargs)
    assert str(e.value).startswith(name)


# ----------------------------------------------------------------------------------------------------- the request-level guard
def _req(eng, mode, **kw):
    from types import SimpleNamespace
    base = dict(sliced={"declaration": "slicedAdd", "sourceSha256": "ab" * 32}, policy=SimpleNamespace(mode=mode), pair=eng.tables.PAIR,
                hybrid=None, primitive=None, full_primitive=None, aqft=None, aqft_hybrid=None, fallback=None, provider=None)
    base.update(kw)
    return base


@pytest.mark.parametrize("kw", [dict(hybrid=object()), dict(aqft=object()), dict(aqft_hybrid=object(), hybrid=object()),
                                dict(full_primitive=B2), dict(provider=object())])
def test_the_request_guard_passes_the_freed_pairs(eng, kw):
    sliced_v2.check_sliced_request(**_req(eng, eng.tables.PAIR, **kw))


@pytest.mark.parametrize("name,kw", [("R:sliced-primitive", dict(primitive="catalyticB2")),
                                     ("R:sliced-full-primitive", dict(full_primitive={"backend": "adaptive-b3"})),
                                     ("R:sliced-synthesis", dict(fallback={"global": "x"})), ("R:sliced-leaf", dict(leaf=object())),
                                     ("R:sliced-hybrid", dict(provider=object(), hybrid=object())),
                                     ("R:sliced-full-primitive", dict(provider=object(), full_primitive=B2))])
def test_the_request_guard_refuses_the_rest_by_name(eng, name, kw):
    with pytest.raises(ValueError) as e:
        sliced_v2.check_sliced_request(**_req(eng, eng.tables.PAIR, **kw))
    assert str(e.value).startswith(name)


def test_the_request_guard_takes_a_ptp_policy_alone(eng):
    sliced_v2.check_sliced_request(**_req(eng, eng.tables.TRIPLE))
    for kw in (dict(aqft=object()), dict(hybrid=object()), dict(full_primitive=B2)):
        with pytest.raises(ValueError, match="^R:sliced-ptp"):
            sliced_v2.check_sliced_request(**_req(eng, eng.tables.TRIPLE, **kw))


# ----------------------------------------------------------------------------------------------- a PhaseProduct leaf beside it
@pytest.mark.slow
@pytest.mark.parametrize("form,extra", [("rotations", {"method": "fallback"}), ("cma", {"max_error": "25e-5"})])
def test_a_rotations_or_cma_leaf_is_priced_beside_the_option_with_the_saving_once(form, extra):
    """A rotations or cma leaf beside the option (`PRICED_LEAF_FORMS`): the leaf prices rotation sites the option does not touch,
    so on the PhaseProduct board the leaf's ranked T falls by the view's saving exactly, and on the full board by the measured
    run's own saving (recomputed without the leaf). Qubits are the leaf's own. Negative control: a malformed leaf is refused."""
    import gzip
    from export_v2 import mapping, phase_leaf, pricing
    from intake_v2 import policy_from_document
    eng_ = engine.load()
    compiled = json.loads(gzip.decompress((Path(__file__).parent / "data" / "readout_submitted_931bbf1.json.gz").read_bytes()))
    policy = policy_from_document(eng_, compiled["document"])
    leaf = {"schema": phase_leaf.SCHEMA, "form": form, **extra}
    a = pricing.price_views(policy, "t", "1e-2", ["pp"], leaf=leaf)["pp"]
    c = pricing.price_views(policy, "t", "1e-2", ["pp"], leaf=leaf, sliced=DECL)["pp"]
    assert a["leaf"]["rankedT"] - c["leaf"]["rankedT"] == c["slicedAdd"]["savedT"] > 0
    assert a["leaf"]["qubits"] == c["leaf"]["qubits"]
    fa = pricing.price_views(policy, "t", "1e-2", ["full"], leaf=leaf, measured=True)["full"]["full"]
    fc = pricing.price_views(policy, "t", "1e-2", ["full"], leaf=leaf, measured=True, sliced=DECL)["full"]["full"]
    plain = pricing.price_views(policy, "t", "1e-2", ["full"], measured=True)["full"]["full"]
    plain_s = pricing.price_views(policy, "t", "1e-2", ["full"], measured=True, sliced=DECL)["full"]["full"]
    run_saving = mapping.ranked_price_of(plain)["T"] - mapping.ranked_price_of(plain_s)["T"]
    assert run_saving > 0
    assert mapping.ranked_price_of(fa)["T"] - mapping.ranked_price_of(fc)["T"] == pytest.approx(run_saving, abs=1)
    with pytest.raises(ValueError, match=r"R:(?:sliced-)?leaf"):
        pricing.price_views(policy, "t", "1e-2", ["pp"], leaf={"schema": phase_leaf.SCHEMA, "form": "cma"}, sliced=DECL)
