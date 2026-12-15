"""K4 on the tree board and the a = -M routes beside `.shave` (COMPAT #24).

The fixtures are af/build15's own print (`54b38857b`, lane Bpy `print15/PrintB15_treekick.lean` and `PrintB15_treeq.lean`,
`kick_ir` stripped) on the shipped tree template (`TreePolicySubmission.policy`, the record of
`dl10_tree_template_j5_semiclassical.json`):
  * `treekick_b15.jsonl`: `TreeCell.attestKick`'s `shave_kick` (the tree's PhaseProduct board: W, g, m*, the census, Q) and
    every full board's `shave_kick_full_board` (`tree-j5-*` / `tree-hybrid-*`: forms, thresholds, transient), seven
    declarations;
  * `treeq_b15.jsonl`: lane Q's kick quotient labels on the tree board (`AF.Quotient.Kick.attest` with `tree`):
    `full_board.qubit_label` and `shave_kick_full_board`'s W, g, m* and Q, the four kick profiles, semiclassical.
The routes' printed block is `KickDoc.attestRoute`'s (lanes/lean/Bpy16_routes.patch, cells `Emit/Tests/ShaveRoute`)."""
import json
from pathlib import Path

import pytest

from export_v2 import shave_kick as K, shave_kick_scoped as S

DATA = Path(__file__).resolve().parent / "data" / "shave"
TREE = [json.loads(line) for line in open(DATA / "treekick_b15.jsonl")]
TREEQ = [json.loads(line) for line in open(DATA / "treeq_b15.jsonl")]
DL14 = [json.loads(line) for line in open(DATA / "kick_dl14.jsonl")]
CAT_EXACT = {"backend": "catalytic", "target": "exact"}


class _Leaf:
    def __init__(self, form, max_error=None, max_leaf_bits=None, rest="ross_selinger"):
        self.form, self.max_error, self.max_leaf_bits, self.rest = form, max_error, max_leaf_bits, rest

    @property
    def allowance(self):
        from fractions import Fraction
        u, s_ = self.max_error.split("e-")
        return Fraction(int(u), 10 ** int(s_))


#: The tree print's declarations (`PrintB15_treekick.lean` `fast` / `auto`): (primitive, leaf, flat design).
DECLS = {"catalyticB2": ("catalytic-b2", None, None), "adaptiveB3": ("adaptive-b3", None, None),
         "cma25-13": (None, _Leaf("cma", "25e-5", 13), None), "cma25": (None, _Leaf("cma", "25e-5"), None),
         "data-catalytic-exact": (None, None, {"data": CAT_EXACT}),
         "comparator-catalytic-exact": (None, None, {"comparator": CAT_EXACT}),
         "step2-catalytic-13": (None, None, {"step2": {"backend": "catalytic", "max_error": "25e-5", "max_leaf_bits": 13}})}
#: Lean's printed tree PhaseProduct figures (form, W, g, m*, Q).
TREE_PP = {"catalyticB2": ("b2u", 32, 0, None, 4154), "adaptiveB3": ("b3", None, None, None, 4097),
           "cma25-13": ("b2r", 35, 4, 13, 4164), "cma25": ("b2r", 35, 4, 14, 4164)}
#: Lane Q's tree kick labels as Lean prints them (W, g, m*, Q).
TREE_Q = {"quotient-catalytic": (46, 4, 19, 4490), "quotient-banded-data-catalytic-work": (45, 4, 19, 4488),
          "quotient-fallback-data-catalytic-work": (45, 4, 19, 4488), "quotient-step2-fallback": (46, 4, 19, 4490)}


@pytest.fixture(scope="module")
def tree():
    from export_v2 import engine, shave_provider as sp
    engine.load()
    raw = json.loads((DATA / "dl10_tree_template_j5_semiclassical.json").read_text())["raw"]
    return sp.ShavedTreeProvider.of_raw(raw)


@pytest.fixture(scope="module")
def af():
    from export_v2 import engine, shave_provider as sp
    eng = engine.load()
    return sp.ShavedProvider(eng.tables.Policy.from_json(json.load(open(DATA / "af_pp_2048.policy.json"))))


# ---------------------------------------------------------------------------------------------- the tree board

@pytest.mark.parametrize("row", [r for r in TREE if r["shave_kick"]], ids=lambda r: r["decl"])
def test_the_tree_pp_board_equals_lean_s_printed_kick_block(tree, row):
    prim, leaf, _ = DECLS[row["decl"]]
    decl = S.pp_decl(prim, leaf)
    r = K.price_pp(tree.bands, 2048, decl["form"], mstar=decl["mstar"] if decl["form"] == "b2r" else K.INF,
                   ceiling=decl["ceiling"], prep_T=lambda b, budget: 0.0)
    assert S.check_pp_document(row["shave_kick"], r)["verified"]
    form, W, g, mstar, Q = TREE_PP[row["decl"]]
    blk = row["shave_kick"]
    assert (blk["forms"]["product"], blk.get("W"), blk.get("g"), blk["mstar"]["product"], blk["qubits"]["Q"]) == \
        (form, W, g, mstar, Q)
    assert r["qubits"] == Q and r.get("W", r.get("b")) == W        # (and the census: `check_pp_document`)


def test_every_tree_declaration_prints_its_kicked_full_boards(tree):
    seen = 0
    for row in TREE:
        prim, leaf, design = DECLS[row["decl"]]
        scopes = S.scopes_of(prim, leaf, design, standalone=False)
        boards = {f"tree-{c}-{ro}" for c in ("j5", "hybrid") for ro in ("coherent", "semiclassical")
                  if S.any_kicked(scopes, c, ro)}
        assert set(row["shave_kick_full_board"]) == boards, row["decl"]
        for name, block in row["shave_kick_full_board"].items():
            _, circuit, readout = name.split("-")
            assert S.check_full_document(block, scopes, circuit, readout, tree=True)["verified"]
            with pytest.raises(ValueError, match="R:shave-ir"):
                S.check_full_document(block, scopes, circuit, readout)          # a policy's board label
            seen += 1
    assert seen == 22


@pytest.mark.parametrize("row", TREEQ, ids=lambda r: r["profile"])
def test_the_tree_quotient_kick_labels_equal_lean_s_print(tree, row):
    from export_v2 import shave_quotient as SQ
    priced = SQ._shave_quotient_kick(tree, 0.01, profile=row["profile"])
    doc = {"qubit_label": row["qubit_label"], "shave_kick_full_board": {"params": row["params"], "qubits": row["qubits"]}}
    assert SQ.check_kick_document(doc, priced)["verified"]
    assert (row["params"]["W"], row["params"]["g"], row["params"]["mstar"], row["qubits"]["Q"]) == TREE_Q[row["profile"]]
    assert row["board"] == "tree-quotient-semiclassical"


def test_the_tree_full_board_is_priced_through_pricing_with_its_printed_block(tree):
    from export_v2 import pricing, shave_provider as sp
    row = next(r for r in TREE if r["decl"] == "catalyticB2")
    tp = sp.ShavedTreeProvider(tree.policy, tree.tree, raw=tree.raw)
    tp.ir_agreement = {"kickDocument": {"shave_kick": row["shave_kick"],
                                        "shave_kick_full_board": row["shave_kick_full_board"]["tree-j5-semiclassical"]}}
    sel = {"schema": "forshor.primitive-selection/v1", "scope": "pp", "backend": "catalytic-b2"}
    full = pricing.price_views(tp, "tree", "1e-2", ["full"], measured=True, full_primitive=sel)["full"]
    kb = full["full"]["afKick"]
    assert kb["printed"]["verified"] and kb["circuit"] == "j5" and kb["qubitsStatus"] == "derived"
    pp = pricing.price_views(tp, "tree", "1e-2", ["pp"], primitive=sel)["pp"]
    assert pp["shave"]["qubits"] == 4154


def test_the_tree_route_reads_the_kick_declarations_from_the_document():
    from export_v2 import full_run_design as frd
    from tree_route.verify import _tree_kick_options as opts
    b2 = {"schema": "forshor.primitive-selection/v1", "scope": "pp", "backend": "catalytic-b2"}
    b3 = dict(b2, backend="adaptive-b3")
    assert opts({"submitted_primitive": b2}, "pp") == {"primitive": b2}
    assert opts({"submitted_primitive": b2}, "full") == {"full_primitive": b2}
    assert opts({"submitted_primitive": b3}, "pp") == {"primitive": b3}
    assert opts({"submitted_primitive": b3}, "full") == {}                 # Lean `ofDecl`: the full run plain
    assert opts({"submitted_primitive": b2}, "pp", {"form": "uniform"}) == {}          # the uniform leaf's selector
    kick = {"schema": frd.SELECTION_SCHEMA, frd.DESIGN_KEY: {frd.QFT_KEY: {"data": CAT_EXACT}}}
    assert opts({frd.KEY: kick}, "full") == {"design": {"data": CAT_EXACT}}
    assert opts({frd.KEY: kick}, "pp") == {}
    prof = {"schema": frd.SELECTION_SCHEMA, frd.PROFILE_KEY: "quotient-catalytic"}
    assert opts({frd.KEY: prof}, "full") == {"design": {"quotient": "quotient-catalytic"}}
    rs = {"schema": frd.SELECTION_SCHEMA, frd.DESIGN_KEY: {frd.QFT_KEY: {"data": {"backend": "ross_selinger", "target": "exact"}}}}
    assert opts({frd.KEY: rs}, "full") == {}                                # not a kick design: the route it had


def test_kick_documents_reads_a_tree_s_label_from_its_full_board():
    import intake_v2
    q = TREEQ[0]
    doc = {"full_board": {"qubit_label": q["qubit_label"]}, "shave_kick_full_board": {"board": q["board"]}}
    assert intake_v2.kick_documents(doc)["quotientKickDocument"]["qubit_label"] == q["qubit_label"]
    row = TREE[0]
    doc = {"shave_kick": row["shave_kick"], "shave_kick_full_board": row["shave_kick_full_board"]["tree-j5-coherent"]}
    assert set(intake_v2.kick_documents(doc)["kickDocument"]) == {"shave_kick", "shave_kick_full_board"}
    assert intake_v2.kick_documents({}) == {}


# ---------------------------------------------------------------------------------------------- the a = -M routes

def _route_block(route):
    row = next(r for r in DL14 if r["policy"] == "AfPp2048" and r["decl"] == "comparator-catalytic-exact")
    block = dict(row["shave_kick_full_board"]["hybrid-semiclassical"])
    if route != "A":
        block["scaled_route"] = {"member": "cmpLowM", "route": route, "status": "declaration-only, as at .grow"}
    return block


@pytest.mark.parametrize("route,Q", [("A", 4491), ("B-Y", 4491), ("B-ext", 10313), ("B-pp", 4492)])
def test_each_route_is_priced_beside_a_catalytic_comparator_family(af, route, Q):
    from export_v2 import shave_route as R
    scopes = S.scopes_of(None, None, {"comparator": CAT_EXACT}, standalone=False)
    S.check_route(route, "hybrid", scopes, {"comparator": CAT_EXACT})
    b = S.full_block(af, "hybrid", "semiclassical", scopes, delta_key="1e-2", printed=_route_block(route), route=route)
    assert b["qubits"] == Q and b["printed"]["verified"]
    if route == "A":
        assert "scaledRoute" not in b
        return
    assert b["scaledRoute"]["route"] == route and b["scaledRoute"]["member"] == "cmpLowM"
    grid = R.price_hybrid(af, "semiclassical", route)               # shave_route's own (W, g) grid, g in [0, 3]
    if b["params"]["g"] <= 3:
        assert (b["T"], b["qubits"], b["params"]["W"]) == (grid["T"], grid["qubits"], grid["W"])
    else:
        assert b["T"] <= grid["T"]                                    # Lean's chooseB2r searches g = 4 too


def test_route_a_prices_as_before_the_route_was_split(af):
    scopes = S.scopes_of(None, None, {"comparator": CAT_EXACT}, standalone=False)
    a = S.price_scoped(af, "hybrid", "semiclassical", scopes)
    y = S.price_scoped(af, "hybrid", "semiclassical", scopes, route="B-Y")
    assert a["qubits"] == 4491 and a["T"] < y["T"]


def test_a_route_is_refused_where_grow_refuses_it():
    scopes = S.scopes_of(None, None, {"comparator": CAT_EXACT}, standalone=False)
    with pytest.raises(ValueError, match="R:shave-hybrid"):
        S.check_route("B-Y", "j5", scopes, {"comparator": CAT_EXACT})
    data = {"data": CAT_EXACT}
    with pytest.raises(ValueError, match="R:shave-hybrid"):
        S.check_route("B-pp", "hybrid", S.scopes_of(None, None, data, standalone=False), data)
    with pytest.raises(ValueError, match="R:shave-hybrid"):
        S.check_route("C", "hybrid", scopes, {"comparator": CAT_EXACT})
    S.check_route("A", "j5", scopes, None)


@pytest.mark.parametrize("printed,declared", [("B-Y", "A"), ("A", "B-Y"), ("B-pp", "B-Y")])
def test_the_printed_route_must_be_the_declared_one(printed, declared):
    scopes = S.scopes_of(None, None, {"comparator": CAT_EXACT}, standalone=False)
    with pytest.raises(ValueError, match="R:shave-ir"):
        S.check_full_document(_route_block(printed), scopes, "hybrid", "semiclassical", route=declared)


def test_a_route_without_a_kick_is_refused_on_the_full_board(af):
    from export_v2 import pricing, shave_provider as sp
    pp = sp.ShavedProvider(af.policy)
    pp.comparator, pp.scaled_route = "hybrid", "B-Y"
    with pytest.raises(ValueError, match="R:shave-hybrid"):
        pricing.price_views(pp, "af", "1e-2", ["full"], measured=True)


def test_the_route_is_bound_from_the_document_and_the_source():
    import intake_v2

    class P:
        scaled_route = "A"
    p = P()
    intake_v2.bind_shave_route(p, {"submitted_scaled_catalytic_route": "B-ext"}, None)
    assert p.scaled_route == "B-ext"
    intake_v2.bind_shave_route(p, {}, None)
    assert p.scaled_route == "A"
    with pytest.raises(intake_v2.Refused, match="R:shave-hybrid"):
        intake_v2.bind_shave_route(p, {"submitted_scaled_catalytic_route": "A"}, None)
    source = ("namespace PolicySubmission\n\nopen Shor\n\n"
              "def submittedComparator : Shor.ComparatorChoice := .hrsPPHybrid\n"
              "def submittedScaledCatalyticRoute : Shor.ScaledCatalyticRoute := .leafY\n\nend PolicySubmission\n")
    intake_v2.bind_shave_route(p, {"submitted_scaled_catalytic_route": "B-Y"}, source)
    with pytest.raises(intake_v2.Refused, match="R:shave-binding"):
        intake_v2.bind_shave_route(p, {}, source)
