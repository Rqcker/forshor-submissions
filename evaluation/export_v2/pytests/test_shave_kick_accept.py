"""K4 acceptance (COMPAT #8-#11, #16, #17): the kick forms Lean DL14 admits beside `.shave`, priced scope by scope.

The fixture `data/shave/kick_dl14.jsonl` is DL14's own print (`wb-frozen-DL14` `824d65984`, `AF.KickDoc.ppKick` /
`kickJson` / `fullBoardKickJson`, the functions `PolicyCell.attestShave` merges; lane Bpy `print14/PrintDL14_kick.lean`,
`kick_ir` stripped): the PhaseProduct board's `shave_kick` (W, g, m*, the census, Q) and every full board's
`shave_kick_full_board` (forms, thresholds, transient), for ten declarations on AfPp2048 and RefPp2048."""
import json
from fractions import Fraction
from pathlib import Path

import pytest

from export_v2 import shave_kick as K, shave_kick_scoped as S

DATA = Path(__file__).resolve().parent / "data" / "shave"
PRINTED = [json.loads(line) for line in open(DATA / "kick_dl14.jsonl")]
BOARD = {"j5-coherent": ("j5", "coherent"), "j5-semiclassical": ("j5", "semiclassical"),
         "hybrid-semiclassical": ("hybrid", "semiclassical"), "hybrid-coherent": ("hybrid", "coherent")}


class _Leaf:
    def __init__(self, form, max_error=None, max_leaf_bits=None, rest="ross_selinger"):
        self.form, self.max_error, self.max_leaf_bits, self.rest = form, max_error, max_leaf_bits, rest

    @property
    def allowance(self):
        u, s_ = self.max_error.split("e-")
        return Fraction(int(u), 10 ** int(s_))


CAT_EXACT = {"backend": "catalytic", "target": "exact"}
CAT_APX = {"backend": "catalytic", "target": "approximate", "max_error": "25e-5"}
#: The print's declarations (`PrintDL14_kick.lean` `decls`) in this route's terms: (primitive, leaf, flat design).
DECLS = {"catalyticB2": ("catalytic-b2", None, None), "adaptiveB3": ("adaptive-b3", None, None),
         "uniform": (None, _Leaf("uniform"), None), "cma25-13": (None, _Leaf("cma", "25e-5", 13), None),
         "cma25": (None, _Leaf("cma", "25e-5"), None), "data-catalytic-exact": (None, None, {"data": CAT_EXACT}),
         "work-catalytic-apx": (None, None, {"work": CAT_APX}),
         "comparator-catalytic-exact": (None, None, {"comparator": CAT_EXACT}),
         "step1-catalytic": (None, None, {"step1": {"backend": "catalytic", "max_error": "25e-5"}}),
         "step2-catalytic-13": (None, None, {"step2": {"backend": "catalytic", "max_error": "25e-5", "max_leaf_bits": 13}})}


def _bands(policy):
    from export_v2 import shave_law
    path = {"AfPp2048": "af_pp_2048.policy.json"}.get(policy)
    if path is None:
        pytest.skip("only AfPp2048's policy JSON is a fixture here")
    return shave_law.bands_of(json.load(open(DATA / path)))


@pytest.mark.parametrize("row", [r for r in PRINTED if r["policy"] == "AfPp2048"], ids=lambda r: r["decl"])
def test_the_pp_board_equals_lean_s_printed_kick_block(row):
    prim, leaf, _design = DECLS[row["decl"]]
    decl = S.pp_decl(prim, leaf)
    if row["shave_kick"] is None:
        assert decl is None
        return
    r = K.price_pp(_bands(row["policy"]), 2048, decl["form"], mstar=decl["mstar"] if decl["form"] == "b2r" else K.INF,
                   ceiling=decl["ceiling"], prep_T=lambda b, budget: 0.0)
    assert S.check_pp_document(row["shave_kick"], r)["verified"]


@pytest.mark.parametrize("row", PRINTED, ids=lambda r: f"{r['policy']}-{r['decl']}")
def test_the_full_board_scopes_equal_lean_s_printed_forms(row):
    prim, leaf, design = DECLS[row["decl"]]
    scopes = S.scopes_of(prim, leaf, design, standalone=False)
    printed = row["shave_kick_full_board"]
    for board, (circuit, readout) in BOARD.items():
        if board in printed:
            assert S.check_full_document(printed[board], scopes, circuit, readout)["verified"]
        else:
            assert not S.any_kicked(scopes, circuit, readout)


def test_a_disagreeing_print_is_refused():
    row = next(r for r in PRINTED if r["policy"] == "AfPp2048" and r["decl"] == "cma25-13")
    bad = json.loads(json.dumps(row["shave_kick"]))
    bad["W"] += 1
    r = K.price_pp(_bands("AfPp2048"), 2048, "b2r", mstar=13, ceiling=Fraction(25, 100000), prep_T=lambda b, x: 0.0)
    with pytest.raises(ValueError, match="R:shave-ir"):
        S.check_pp_document(bad, r)
    scopes = S.scopes_of(None, _Leaf("cma", "25e-5", 13), None, standalone=False)
    fb = json.loads(json.dumps(row["shave_kick_full_board"]["j5-semiclassical"]))
    fb["mstar"]["step2"] = 14
    with pytest.raises(ValueError, match="R:shave-ir"):
        S.check_full_document(fb, scopes, "j5", "semiclassical")
    with pytest.raises(ValueError, match="R:shave-leaf"):
        S.check_pp_document({"schema": "forshor.shave-kick/v1", "status": "refused", "why": "no gradient width W <= 64 fits the claim"}, r)


def test_scopes_follow_lean_s_of_decl():
    sc = S.scopes_of("catalytic-b2", None, {"data": CAT_EXACT, "step2": {"backend": "ross_selinger"}}, standalone=False)
    assert sc["step1"] == ("b2u", K.INF) and sc["qftData"] == ("b2r", 0) and sc["step2"] is None
    assert S.scopes_of("adaptive-b3", None, None, standalone=False)["step1"] is None          # a standalone primitive
    assert S.scopes_of("adaptive-b3", None, None, standalone=True)["product"] == ("b3", K.INF)
    assert S.scopes_of(None, _Leaf("rotations"), None, standalone=False) == {s: None for s in S.SCOPES}


# ---------------------------------------------------------------------------------------------- the engine

@pytest.fixture(scope="module")
def providers():
    from export_v2 import engine, shave_provider as sp
    eng = engine.load()
    pol = eng.tables.Policy.from_json(json.load(open(DATA / "af_pp_2048.policy.json")))
    return {"j5": sp.ShavedProvider(pol), "hybrid": sp.ShavedProvider(pol, comparator="hybrid")}


@pytest.mark.slow
@pytest.mark.parametrize("circuit,readout", [("j5", "coherent"), ("j5", "semiclassical"), ("hybrid", "semiclassical"),
                                             ("hybrid", "coherent")])
def test_every_scope_in_b2u_is_price_full(providers, circuit, readout):
    """With every scope kicked by AF-B2u the scoped pricer is `price_full` exactly (B2B3 §3b, the K5 statements' Q)."""
    pp = providers[circuit]
    got = S.price_scoped(pp, circuit, readout, S.scopes_of(None, _Leaf("uniform"), None, standalone=False))
    want = K.price_full(pp, circuit, readout, "b2u")
    assert (got["qubits"], got["params"]["b"], got["sites"]) == (want["qubits"], want["b"], want["sites"])
    assert abs(got["T"] - want["T"]) <= 1e-12 * want["T"]


@pytest.mark.slow
@pytest.mark.parametrize("circuit,readout,Q,W", [("j5", "coherent", 12984, 47), ("j5", "semiclassical", 8892, 48),
                                                 ("hybrid", "semiclassical", 4496, 49), ("hybrid", "coherent", 8591, 49)])
def test_every_scope_in_b2r_takes_lean_s_choose_b2r(providers, circuit, readout, Q, W):
    """AF-B2r everywhere: Lean's `KRec.chooseB2r` (g in [0, 4]) picks g = 4 at B2B3's W and Q; T is 1.0-1.6% below
    `price_full`'s g in [0, 3] grid."""
    pp = providers[circuit]
    got = S.price_scoped(pp, circuit, readout, S.scopes_of(None, _Leaf("cma", "25e-5"), None, standalone=False))
    want = K.price_full(pp, circuit, readout, "b2r")
    assert (got["qubits"], got["params"]["W"], got["params"]["g"]) == (Q, W, 4) == (want["qubits"], want["W"], 4)
    assert 0.98 * want["T"] < got["T"] <= want["T"]


@pytest.mark.slow
@pytest.mark.parametrize("circuit,readout,design,Q,W", [
    ("j5", "semiclassical", {"data": CAT_EXACT}, 8884, 44),
    ("j5", "coherent", {"exponent": CAT_EXACT}, 12956, 33),
    ("j5", "semiclassical", {"step2": {"backend": "catalytic", "max_error": "75e-5"}}, 8882, 44),
    ("hybrid", "semiclassical", {"comparator": CAT_EXACT}, 4491, 47)])
def test_families_and_steps(providers, circuit, readout, design, Q, W):
    pp = providers[circuit]
    got = S.price_scoped(pp, circuit, readout, S.scopes_of(None, None, design, standalone=False))
    assert (got["qubits"], got["params"]["W"]) == (Q, W)
    assert got["qubits"] == got["baseRegisters"] + got["catalystQubits"] + got["windows"][got["peakWindow"]]


@pytest.mark.slow
def test_the_panels_rank_the_kick_price(providers):
    from export_v2 import mapping, phase_leaf, pricing, primitive_overlay as po, steps_compose
    for kw, pp_q, full_q in (({"primitive": {"schema": po.SELECTION_SCHEMA, "scope": "pp", "backend": "catalytic-b2"}}, 4152, 8888),
                             ({"leaf": phase_leaf.Leaf("cma", max_error="25e-5")}, 4162, 8892),
                             ({"design": {"step2": {"backend": "catalytic", "max_error": "75e-5"}}}, 4096, 8882)):
        v = pricing.price_views(providers["j5"], "t", "1e-2", ["pp", "full"], measured=True, **kw)
        for board, q in (("pp", pp_q), ("full", full_q)):
            panel = mapping.panel_of(v[board], epoch="e", row_id="r", board=board, delta="1e-2", verification={})
            price = steps_compose.ranked_price_of(panel["fullRun"]) if panel["fullRun"] else mapping.standalone_price_of(panel)
            assert price["qubits"] == q and v[board]["shave"]["qubits"] == q
            if q not in (4096,):
                assert v[board]["shave"]["qubitsStatus"] == "derived"


@pytest.mark.slow
def test_compositions_not_priced_yet_are_refused_by_name(providers):
    from export_v2 import phase_leaf, pricing
    pp = providers["j5"]
    for kw in ({"fallback": {"global": "fallback"}},
               {"design": {"data": CAT_EXACT, "work": {"backend": "ross_selinger", "target": "approximate",
                                                        "max_error": "25e-5"}}}):
        with pytest.raises(ValueError, match="R:shave-design"):
            pricing.price_views(pp, "t", "1e-2", ["full"], measured=True, leaf=phase_leaf.Leaf("uniform"), **kw)
    with pytest.raises(ValueError, match="R:shave-delta"):
        pricing.price_views(pp, "t", "1e-6", ["pp"], leaf=phase_leaf.Leaf("uniform"))
