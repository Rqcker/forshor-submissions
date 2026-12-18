"""The controlled quotient: Steps 1, 2 and 5 in kick form beside a quotient-stream profile (lane Q `QKICK_STEPS_LOCK.md`,
QAdmission `HANDOFF.md`, audit/quotient21). Predictions: `build_scope/m6/quotient_steps/PREDICTIONS.md` (88541fd2).

* The oracle is Q's choice, Q23 `P_T.check.log` (`AF.Quotient.Kick.choose` with `stepsCensus`; a candidate, not an original
  print; rc 0). Subs reproduces every non-banded tuple (W, g, m*, kicked sites, catalyst, carries, Q) on both boards.
* A banded data family is kicked on the clipped shape the circuit emits (`AFQftBand.qftBandTemplate`); Q23 enumerates the
  full twiddle shapes. On the full shapes subs reproduces Q23's banded tuples too (`band_shape="full"`, diagnostic only), so
  the shape is the only difference (audit/quotient21 item 2). The price uses the clipped shape.
* Local estimates have no proof label. Verification additionally binds the real scoped print and verifier pin.
"""
import json
import sys
from pathlib import Path

import pytest

EVALUATION = Path(__file__).resolve().parents[2]
for _p in (EVALUATION, EVALUATION.parent):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

from export_v2 import engine, phase_leaf, shave_provider as sp, shave_quotient as sq  # noqa: E402

DELTA = 0.01
PROFILES = {"exact": "quotient-exact", "catalytic": "quotient-catalytic", "banded": "quotient-banded-data-catalytic-work",
            "fallback": "quotient-fallback-data-catalytic-work", "step2fb": "quotient-step2-fallback"}
CMA = phase_leaf.Leaf("cma", max_error="25e-5")
CMA13 = phase_leaf.Leaf("cma", max_error="25e-5", max_leaf_bits=13)
LEAVES = {"catalyticB2": ("catalytic-b2", None), "uniform": (None, phase_leaf.Leaf("uniform")), "cma": (None, CMA),
          "cma13": (None, CMA13)}
BIG = 2 ** 30

#: Q23 `P_T.check.log` (lanes/Q/cells/q23, 2026-12-14): (W, g, m*, kicked sites, catalyst, carries, Q). The banded and
#: fallback rows are Q23's full-shape census.
Q23 = {
    ("policy", "catalyticB2", "exact"): (46, 0, BIG, 36791285895, 43, 43, 4487),
    ("policy", "catalyticB2", "catalytic"): (46, 4, 19, 18531017505, 46, 44, 4491),
    ("policy", "catalyticB2", "banded"): (46, 4, 19, 26621943075, 46, 44, 4491),
    ("policy", "catalyticB2", "fallback"): (46, 4, 19, 26621943075, 46, 44, 4491),
    ("policy", "catalyticB2", "step2fb"): (46, 4, 19, 12781997865, 46, 44, 4491),
    ("policy", "cma", "exact"): (46, 3, 20, 1640141685, 46, 44, 4491),
    ("policy", "cma", "catalytic"): (46, 3, 20, 1640141685, 46, 44, 4491),
    ("policy", "cma", "banded"): (46, 3, 20, 1640141685, 46, 44, 4491),
    ("policy", "cma", "fallback"): (46, 3, 20, 1640141685, 46, 44, 4491),
    ("policy", "cma", "step2fb"): (46, 3, 20, 1532115585, 46, 44, 4491),
    ("policy", "cma13", "exact"): (46, 3, 20, 1411517835, 46, 44, 4491),
    ("policy", "cma13", "catalytic"): (46, 3, 20, 1638036855, 46, 44, 4491),
    ("policy", "cma13", "banded"): (47, 4, 20, 1476874035, 47, 45, 4493),
    ("policy", "cma13", "fallback"): (47, 4, 20, 1476874035, 47, 45, 4493),
    ("policy", "cma13", "step2fb"): (46, 3, 20, 1530010755, 46, 44, 4491),
    ("tree", "catalyticB2", "exact"): (47, 0, BIG, 63268466625, 44, 44, 4489),
    ("tree", "catalyticB2", "catalytic"): (47, 4, 20, 47053085625, 47, 45, 4493),
    ("tree", "catalyticB2", "banded"): (47, 4, 20, 54083938545, 47, 45, 4493),
    ("tree", "catalyticB2", "fallback"): (47, 4, 20, 54083938545, 47, 45, 4493),
    ("tree", "catalyticB2", "step2fb"): (47, 4, 20, 37127841660, 47, 45, 4493),
    ("tree", "cma", "exact"): (47, 4, 20, 26149912425, 47, 45, 4493),
    ("tree", "cma", "catalytic"): (47, 4, 20, 26149912425, 47, 45, 4493),
    ("tree", "cma", "banded"): (47, 4, 20, 26149912425, 47, 45, 4493),
    ("tree", "cma", "fallback"): (47, 4, 20, 26149912425, 47, 45, 4493),
    ("tree", "cma", "step2fb"): (47, 4, 20, 23167675440, 47, 45, 4493),
    ("tree", "cma13", "exact"): (47, 4, 20, 19500123825, 47, 45, 4493),
    ("tree", "cma13", "catalytic"): (47, 4, 20, 24512371065, 47, 45, 4493),
    ("tree", "cma13", "banded"): (47, 4, 20, 22246754985, 47, 45, 4493),
    ("tree", "cma13", "fallback"): (47, 4, 20, 22246754985, 47, 45, 4493),
    ("tree", "cma13", "step2fb"): (47, 4, 20, 22070502090, 47, 45, 4493),
}
#: Subs' clipped-shape banded figures (derived; no Lean oracle yet: Q23's choice is the full shape). Same tuple layout.
CLIPPED = {
    ("policy", "catalyticB2"): (46, 4, 19, 18992810655, 46, 44, 4491),
    ("policy", "cma"): (46, 3, 20, 1487078775, 46, 44, 4491),
    ("policy", "cma13"): (46, 3, 20, 1324433565, 46, 44, 4491),
    ("tree", "catalyticB2"): (47, 4, 20, 42414834735, 47, 45, 4493),
    ("tree", "cma"): (47, 4, 20, 21511661535, 47, 45, 4493),
    ("tree", "cma13"): (47, 4, 20, 19748698515, 47, 45, 4493),
}


@pytest.fixture(scope="module")
def boards():
    eng = engine.load()
    pol = sp.ShavedProvider(eng.tables.Policy.from_json(
        json.loads((Path(__file__).parent / "data" / "shave" / "af_pp_2048.policy.json").read_text())))
    tree = sp.ShavedTreeProvider.of_raw(
        json.loads((EVALUATION / "tree_route" / "fixtures" / "ref_mixed.json").read_text())["raw"])
    return {"policy": pol, "tree": tree}


def _price(boards, board, leaf, profile, shape="clipped"):
    prim, lf = LEAVES[leaf]
    return sq._shave_quotient_steps(boards[board], DELTA, profile=PROFILES[profile], dflt=sq.steps_default(prim, lf),
                                    band_shape=shape)


def _tuple(r):
    k = r["kick"]
    return (k["W"], k["g"], k["mstar"], k["sites"], k["catalyst"], k["carries"], r["qubits"])


@pytest.mark.parametrize("board, leaf, profile", sorted(k for k in Q23 if k[2] not in ("banded", "fallback")))
def test_the_non_banded_cells_reproduce_q23_s_choice(boards, board, leaf, profile):
    r = _price(boards, board, leaf, profile)
    assert _tuple(r) == Q23[(board, leaf, profile)]
    if leaf == "catalyticB2":                                  # `.uniform` is `.catalyticB2`'s form (B2u)
        assert _tuple(_price(boards, board, "uniform", profile)) == Q23[(board, leaf, profile)]


@pytest.mark.parametrize("board, leaf", sorted(CLIPPED))
def test_a_banded_family_is_kicked_on_the_clipped_shape(boards, board, leaf):
    for profile in ("banded", "fallback"):
        full = _price(boards, board, leaf, profile, "full")
        assert _tuple(full) == Q23[(board, leaf, profile)]            # Q23's shape: the only difference
        r = _price(boards, board, leaf, profile)
        assert _tuple(r) == CLIPPED[(board, leaf)]
        assert r["kick"]["sites"] < full["kick"]["sites"] and r["kick"]["W"] <= full["kick"]["W"]
        assert r["qubits"] <= full["qubits"]
        assert r["band"]["data"]["cut"] == 34 and r["band"]["data"]["shape"] == "clipped" and r["band"]["data"]["kicked"]
        assert r["claimed"] == "1/4000"
        assert r["certificate"] == "derived" and r["status"].startswith("derived (not Lean-certified): a banded family")
    # the fallback-data profile's data family is kicked: no rotation is left for its fallback method
    fb, bd = _price(boards, board, leaf, "fallback"), _price(boards, board, leaf, "banded")
    assert (fb["T"], fb["tKind"], fb["label"]) == (bd["T"], "deterministic", sq.KICK_LABEL)
    assert _tuple(_price(boards, board, "uniform" if leaf == "catalyticB2" else leaf, "banded")) == CLIPPED[(board, leaf)]


@pytest.mark.parametrize("board", ["policy", "tree"])
@pytest.mark.parametrize("leaf", ["catalyticB2", "cma", "cma13"])
def test_step2_fallback_leaves_step2_unkicked_and_keeps_steps_1_and_5(boards, board, leaf):
    from collections import Counter
    from export_v2 import shave_kick as K, shave_kick_scoped as sks
    pp = boards[board]
    prim, lf = LEAVES[leaf]
    dflt = sq.steps_default(prim, lf)
    s2 = sq.steps_scopes("quotient-step2-fallback", dflt)
    cat = sq.steps_scopes("quotient-catalytic", dflt)
    assert s2["step2"] is None and cat["step2"] == dflt
    assert {k: v for k, v in s2.items() if k != "step2"} == {k: v for k, v in cat.items() if k != "step2"}
    a, b = _price(boards, board, leaf, "catalytic"), _price(boards, board, leaf, "step2fb")
    assert b["kick"]["scopes"]["step2"] is None and b["kick"]["scopes"]["step1"] is not None
    assert b["rotationsBy"]["fallback"] > 0 and b["tKind"] == "expected" and b["label"].endswith("plus one measured ancilla")
    assert b["qubits"] == a["qubits"] and b["qubitsMixedFallback"] == b["qubits"]
    if (a["kick"]["W"], a["kick"]["g"], a["kick"]["mstar"]) == (b["kick"]["W"], b["kick"]["g"], b["kick"]["mstar"]):
        w = dict(pp.fa.core(pp.fa.HERO_N).widths)
        d, wW, R = w["yW"] + 1, w["workW"], w["xW"]
        roots = Counter()
        for sub, k in pp.expand_sites(((sq.kept_sites(d, wW)[1], 1),), None, None):
            roots[("step2", "site", int(sub[1]), int(sub[2]), False, sub[0] == "af_cphase_product")] += R * k
        c, _ = sks._scoped_census(pp, roots, {"step2": dflt}, a["kick"]["mstar"])
        assert a["kick"]["sites"] - b["kick"]["sites"] == c["SITE"] and c["SITE"] % R == 0


@pytest.mark.parametrize("board, leaf, profile", sorted(Q23))
def test_the_law_and_the_derived_status(boards, board, leaf, profile):
    r = _price(boards, board, leaf, profile)
    k = r["kick"]
    assert r["qubits"] == 4399 + k["catalyst"] + max(14, 2 + k["carries"])
    b2r = any(v and v["form"] == "b2r" for v in k["scopes"].values())
    assert (k["catalyst"], k["carries"]) == ((k["W"], k["W"] - 2) if b2r else (k["W"] - 3, k["W"] - 3))
    assert r["qubitsMixedFallback"] == r["qubits"] and r["qubitsStrict"] == r["qubits"] + 1
    tree = board == "tree"
    assert r["certificate"] == "derived" and r["peakTheorem"] is None
    assert r["theoremPlain"] == sq.STEPS_PEAK_STAGED[tree] and r["status"].startswith("derived (not Lean-certified)")


def test_admission():
    assert sq.steps_default(None, CMA) == ("b2r", 0) and sq.steps_default(None, CMA13) == ("b2r", 13)
    assert sq.steps_default("catalytic-b2", None) == sq.steps_default(None, phase_leaf.Leaf("uniform")) == ("b2u", 10 ** 9)
    assert sq.steps_default("adaptive-b3", None) is None              # AF-B3 leaves a full board unkicked
    with pytest.raises(phase_leaf.LeafRefused, match="^R:leaf-max-leaf-bits"):
        sq.steps_default(None, phase_leaf.Leaf("cma", max_error="25e-5", max_leaf_bits=0))
    with pytest.raises(ValueError, match="^R:shave-quotient-kick"):
        sq.steps_default(None, phase_leaf.Leaf("rotations", method="mixed_fallback"))


def _views(pp, **kw):
    from export_v2 import pricing
    return pricing.price_views(pp, "Submission shave", "1e-2", ["full"], measured=True, **kw)


def test_a_local_price_without_a_print_is_not_a_peak_certificate(boards):
    pp = boards["policy"]
    for kw in ({"primitive": {"backend": "catalytic-b2"}}, {"leaf": CMA}, {"leaf": phase_leaf.Leaf("uniform")}):
        view = _views(pp, design={"quotient": "quotient-catalytic"}, **kw)["full"]
        assert view["shave"]["qubitsStatus"] == "derived"
        assert "qubitsBound" not in view["shave"]


@pytest.mark.parametrize("board", ["policy", "tree"])
def test_the_controlled_run_uses_the_actual_scopes(boards, board):
    pp = boards[board]
    view = _views(pp, design={"quotient": "quotient-step2-fallback"}, leaf=CMA13)["full"]
    qb = view["full"]["quotient"]
    assert qb["pricingRule"] == sq.STEPS_MODEL_ID and _tuple(qb) == Q23[(board, "cma13", "step2fb")]
    sh = view["shave"]
    assert (sh["qubits"], sh["qubitsStrict"], sh["qubitsStatus"]) == (qb["qubits"], qb["qubits"] + 1, "derived")
    assert sh["profile"] == "quotient-step2-fallback" and sh["kick"]["steps"]
    # adaptiveB3 leaves the full board unkicked: the profile's own families-only price
    b3 = _views(pp, design={"quotient": "quotient-catalytic"}, primitive={"backend": "adaptive-b3"})["full"]
    plain = _views(pp, design={"quotient": "quotient-catalytic"})["full"]
    assert b3["full"]["quotient"] == plain["full"]["quotient"]


def test_a_controlled_print_is_held_to_every_chosen_figure(boards):
    r = _price(boards, "policy", "cma13", "banded")
    k = r["kick"]
    printed = {"qubit_label": {"qubits": r["qubits"], "kick": {"catalyst": k["catalyst"], "carries": k["carries"]}},
               "shave_kick_full_board": {
                   "forms": {scope: f["form"] for scope, f in k["scopes"].items() if f},
                   "params": {"W": k["W"], "g": k["g"], "mstar": k["mstar"], "kicked_steps": True,
                              "claimed": r["claimed"], "b2_share": k["share"],
                              "census": {"sites": k["sites"], "toffoli": k["TOF"], "and": k["AND"], "cnot": k["CNOT"],
                                         "kregs": [{"m": m, "signed": s, "count": n} for m, s, n in k["registers"]]}},
                   "qubits": {"Q": r["qubits"]}}}
    assert sq.check_steps_document(printed, r)["verified"]
    for key in ("sites", "and", "toffoli", "cnot"):
        bad = json.loads(json.dumps(printed))
        bad["shave_kick_full_board"]["params"]["census"][key] += 1
        with pytest.raises(ValueError, match="R:shave-ir"):
            sq.check_steps_document(bad, r)
    for mutate in (lambda b: b["forms"].pop("step2"),
                   lambda b: b["params"]["census"]["kregs"][0].update(count=0),
                   lambda b: b["params"].update(b2_share="1/2")):
        bad = json.loads(json.dumps(printed))
        mutate(bad["shave_kick_full_board"])
        with pytest.raises(ValueError, match="R:shave-ir"):
            sq.check_steps_document(bad, r)
    # Q23's banded print (the full-shape census, W 47 / Q 4,493) is refused: the clipped census is the circuit's
    q23 = Q23[("policy", "cma13", "banded")]
    full_shape = {"qubit_label": {"qubits": q23[6], "kick": {"catalyst": q23[4], "carries": q23[5]}},
                  "shave_kick_full_board": {"params": {"W": q23[0], "g": q23[1], "mstar": q23[2], "kicked_steps": True,
                                                       "census": {"site": q23[3]}}, "qubits": {"Q": q23[6]}}}
    with pytest.raises(ValueError, match="R:shave-ir"):
        sq.check_steps_document(full_shape, r)
    for key in ("kicked_steps", "census"):
        bad = json.loads(json.dumps(printed))
        bad["shave_kick_full_board"]["params"].pop(key)
        with pytest.raises(ValueError, match="R:shave-ir"):
            sq.check_steps_document(bad, r)


def test_the_pp_board_keeps_the_declaration_s_own_kick(boards):
    # the controlled quotient is the full board's; the PhaseProduct board prices the same declaration's kick (`ppKick`)
    from export_v2 import pricing
    pp = boards["policy"]
    for kw in ({"leaf": CMA13}, {"primitive": {"backend": "adaptive-b3"}}):
        both = pricing.price_views(pp, "Submission shave", "1e-2", ["pp", "full"], measured=True,
                                   design={"quotient": "quotient-catalytic"}, **kw)
        alone = pricing.price_views(pp, "Submission shave", "1e-2", ["pp"], **kw)
        assert both["pp"]["afKick"] == alone["pp"]["afKick"] and both["pp"]["shave"]["qubits"] == alone["pp"]["shave"]["qubits"]


@pytest.mark.parametrize("board, leaf, profile", sorted(Q23))
def test_the_strict_t_of_the_controlled_run(boards, board, leaf, profile):
    # FreezeCost/strict (quotient HANDOFF): T + 1 per site kick of the final census (register kicks and the gradient take
    # none); the 7-T alternative `t7` counts W1 and the un-kicked AF sites' in-place Toffolis plus the kick's TOF, never
    # its AND pairs; ranked T and Q are untouched
    from export_v2.shave_provider import STRICT_T_PER_TOFFOLI
    r = _price(boards, board, leaf, profile)
    k = r["kick"]
    assert r["tStrict"] == r["T"] + k["sites"] and r["tStrictRule"] == "T + 1 per site kick"
    own = r["TBase"] - 4 * (k["TOF"] + 2 * k["AND"])
    assert own % 4 == 0 and r["inPlaceToffoli"] == own // 4 + k["TOF"]
    assert r["t7"] == r["T"] + STRICT_T_PER_TOFFOLI * r["inPlaceToffoli"]
    # the controlled sites are kicked: Steps 1 and 5 add to the AND pairs (controlled taps), which T7 excludes
    assert k["AND"] > 0
    if profile == "step2fb":                                   # Step 2 is un-kicked: its base enters the in-place count
        cat = _price(boards, board, leaf, "catalytic")
        assert r["inPlaceToffoli"] - k["TOF"] > cat["inPlaceToffoli"] - cat["kick"]["TOF"]


def test_the_view_publishes_the_controlled_strict_fields(boards):
    view = _views(boards["tree"], design={"quotient": "quotient-catalytic"}, leaf=CMA)["full"]
    qb, sh = view["full"]["quotient"], view["shave"]
    assert (sh["tStrict"], sh["tStrictRule"], sh["t7"], sh["qubitsStrict"]) == (
        qb["tStrict"], "T + 1 per site kick", qb["t7"], qb["qubits"] + 1)
