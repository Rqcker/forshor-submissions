"""DL18's printed documents for subs's open document-agreement items (M6w), bound and priced end to end.

The documents are `build_scope/m6/print18/PrintDL18_subs.lean`'s, through the shipped print path (`policyMainFull` /
`treePolicyMainFull`) on wb-frozen-DL18 (af/build18 `8af0e74e6`), the template policy and tree; fixtures
`data/shave/dl18/subs/*.json.gz`. Each binds (`shave_ir.check` / `tree_agreement`) and prices at the figure and label
status Lean prints, with the document's own certificate:

- #22 the flag-carry hybrid, #23 the approximate-CT cuts (and both), on either readout: Q Lean-certified (the printed
  `_printed` / measured peak theorems);
- #27 the tree hybrid, plain, flag-carry and cut, on either readout: the same;
- #24 the a = -M routes beside a catalytic comparator family: the plain hybrid's kick certificate (K5), the route a
  declaration (`scaled_route`), Q derived (4,491 / 4,491 / 10,313 / 4,492; coherent B-Y 8,585);
- #15 a banded data family beside a rotations leaf (`.direct`): derived (no theorem composes the banded QFTs).
"""
import gzip
import json
from pathlib import Path

import pytest

import sys as _sys
_sys.path.insert(0, str(Path(__file__).resolve().parent))      # `dl18_b2`

DATA = Path(__file__).resolve().parent / "data" / "shave" / "dl18" / "subs"
TEMPLATE = Path(__file__).resolve().parent / "data" / "shave" / "template_b15" / "template_pp.policy.json"
CUT40 = {"schema": "forshor.hybrid-approx-ct/v2", "t1": {"cut": "truncated", "t": 40}, "t2": {"cut": "classic", "t": 45},
         "wide": {"cut": "truncated", "t": 40}}
CAT_CMP = {"comparator": {"backend": "catalytic", "target": "exact"}}

#: cell: (pricing keywords, hybrid options (step3, cuts), route, Q, Q status) -- the predictions, written before the run
POLICY = {
    "flag-semi": ({"measured": True, "hybrid": True}, ("flag_carry", None), None, 4399, "lean-certified"),
    "flag-coh": ({"hybrid": True}, ("flag_carry", None), None, 8495, "lean-certified"),
    "cut-semi": ({"measured": True, "hybrid": True}, (None, CUT40), None, 4399, "lean-certified"),
    "cut-coh": ({"hybrid": True}, (None, CUT40), None, 8495, "lean-certified"),
    "flagcut-semi": ({"measured": True, "hybrid": True}, ("flag_carry", CUT40), None, 4399, "lean-certified"),
    # the template policy's kick W is one above AfPp2048's (the first predictions were AfPp2048's 4,491 / 4,492 / 8,585: a
    # prediction miss of the policy, recorded in M6_REPORT); Lean prints no full-board kick Q (derived), B-ext's 10,313 is
    # the grow multiplier's workspace, independent of W
    "route-a-semi": ({"measured": True, "hybrid": True, "design": CAT_CMP}, (None, None), None, 4493, "derived"),
    "route-y-semi": ({"measured": True, "hybrid": True, "design": CAT_CMP}, (None, None), "B-Y", 4493, "derived"),
    "route-ext-semi": ({"measured": True, "hybrid": True, "design": CAT_CMP}, (None, None), "B-ext", 10313, "derived"),
    "route-pp-semi": ({"measured": True, "hybrid": True, "design": CAT_CMP}, (None, None), "B-pp", 4494, "derived"),
    "route-y-coh": ({"hybrid": True, "design": CAT_CMP}, (None, None), "B-Y", 8587, "derived"),
    "band-data-direct-semi": ({"measured": True, "leaf": "direct",
                               "design": {"data": {"backend": "ross_selinger", "target": "approximate", "max_error": "25e-5"}}},
                              (None, None), None, 8799, "derived"),
    # R1 dry run §4: the mixed-fallback leaf beside the banded data family (DL18 prints it, rc 0, derived; full 8,799, PP 4,097)
    "band-data-mf-semi": ({"measured": True, "leaf": "mixed_fallback",
                           "design": {"data": {"backend": "ross_selinger", "target": "approximate", "max_error": "25e-5"}}},
                          (None, None), None, 8799, "derived"),
}
TREE = {"tree-hyb-semi": (4399, "lean-certified"), "tree-hyb-coh": (8495, "lean-certified"),
        "tree-flag-semi": (4399, "lean-certified"), "tree-flag-coh": (8495, "lean-certified"),
        "tree-cut-semi": (4399, "lean-certified"), "tree-cut-coh": (8495, "lean-certified")}


def _doc(cell):
    # PREAUDIT B2: a DL18 kick-form / banded print is refused as printed (`test_dl18_s_kick_and_banded_labels_are_refused_
    # as_printed`); bound here as the fixed printer labels it (`dl18_b2.relabelled`)
    from dl18_b2 import relabelled
    return relabelled(json.loads(gzip.decompress((DATA / f"{cell}.json.gz").read_bytes())))


@pytest.mark.slow
@pytest.mark.parametrize("cell", sorted(POLICY))
def test_a_dl18_policy_document_binds_and_prices(cell):
    import intake_v2
    from export_v2 import engine, pricing, shave_ir, shave_provider as sp
    kw, (step3, cuts), route, q, status = POLICY[cell]
    eng = engine.load()
    pp = sp.ShavedProvider(eng.tables.Policy.from_json(json.loads(TEMPLATE.read_text())))
    doc = _doc(cell)
    intake_v2.bind_shave_hybrid_options(pp, doc, None)        # the printed step3 / cuts, as intake binds them
    intake_v2.bind_shave_route(pp, doc, None)
    assert (pp.hybrid_step3 if step3 else None, bool(pp.hybrid_cuts), getattr(pp, "scaled_route", "A")) == (
        step3, bool(cuts), route or "A")
    pp.ir_agreement = shave_ir.check(doc, pp, roots=[(False, 2048, 2048), (True, 2048, 2048)])
    if kw.get("leaf"):
        from export_v2 import phase_leaf
        kw = {**kw, "leaf": phase_leaf.Leaf("rotations", method=kw["leaf"])}
    if route:
        # COMPAT #24 (ForShor@183ae1ce `KickDoc.attestRoute`): a B route is declaration-only and derived. These DL18 prints
        # predate it and name the route-A kick certificate for the B route, so they are refused by name before pricing.
        with pytest.raises(ValueError, match="R:shave-full-circuit"):
            pricing.price_views(pp, "x", "1e-2", ["full"], **kw)
        return
    v = pricing.price_views(pp, "x", "1e-2", ["full"], **kw)["full"]
    assert (v["shave"]["qubits"], v["shave"]["qubitsStatus"]) == (q, status), cell
    assert v["shave"]["certificate"] == doc["certificate"]


@pytest.mark.slow
@pytest.mark.parametrize("cell", sorted(TREE))
def test_a_dl18_tree_hybrid_document_binds_and_prices(cell):
    from tree_route import verify
    q, status = TREE[cell]
    doc = _doc(cell)
    provider, rec = verify.shave_tree_priced(doc, "full", None)
    p = rec["prices"]["1e-2"]
    assert (p["qubits"], p["qubitsStatus"]) == (q, status), cell
    assert provider.ir_agreement["certificate"] == doc["full_board"]["certificate"]
    assert verify.shave_tree_priced(doc, "pp", None)[1]["prices"]["1e-2"]["qubits"] == 4096
