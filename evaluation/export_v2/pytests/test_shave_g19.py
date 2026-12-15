"""Lane G's printer fix (G19, `lanes/lean/HANDOVER_G19.md`; prints from `forshor_shave_menu_pilot` on DL18 + G19, the
template policy and tree): the kick-form full board prints its Q, W, g, m*, census and a derived label, the headline
`qubits` the kick-form board's and the plain figure in `qubits_plain`. Each print binds through the real intake
(`intake_v2.shave_document`, the tree route for K-6) and prices at exactly the printed Q, W, g, m* and census
(`shave_kick_scoped.check_full_document`, `shave_ir.kick_headline_check`); a print whose headline Q is not the price is
refused. The banded prints (F-5, F-13) read derived and price as they print."""
import copy
import gzip
import json
from pathlib import Path

import pytest

DATA = Path(__file__).resolve().parent / "data" / "shave" / "g19"
CAT = {"backend": "catalytic", "target": "exact"}
B2 = {"schema": "forshor.primitive-selection/v1", "scope": "pp", "backend": "catalytic-b2"}
RSA = {"backend": "ross_selinger", "target": "approximate", "max_error": "25e-5"}
#: cell: (pricing keywords (`leaf` built from the document), the printed headline Q -- the prediction, = lane G's table)
CELLS = {
    "PP-4": ({"primitive": B2}, 12980), "PP-6": ({"primitive": B2}, 12980), "PP-7": ({"leaf": True}, 12984),
    "K-1": ({"leaf": True}, 12986),
    "K-2": ({"measured": True, "design": {"step1": {"backend": "catalytic", "max_error": "25e-5", "max_leaf_bits": 13}}}, 8882),
    "K-3": ({"measured": True, "hybrid": True, "design": {"comparator": CAT}}, 4493),
    "K-7": ({"measured": True, "primitive": B2}, 8888), "F-8": ({"measured": True, "design": {"data": CAT}}, 8886),
    "F-5": ({"measured": True, "design": {"data": RSA}}, 8799),
    "F-13": ({"measured": True, "design": {f: RSA for f in ("data", "work", "scratch")}}, 8799),
}


def _doc(cell):
    return json.loads(gzip.decompress((DATA / f"{cell}.json.gz").read_bytes()))


def _price(provider, doc, kw):
    from export_v2 import mapping, phase_leaf, pricing
    kw = dict(kw)
    if kw.pop("leaf", None):
        kw["leaf"] = phase_leaf.parse_leaf(doc)
    v = pricing.price_views(provider, "x", "1e-2", ["full"], **kw)["full"]
    row = mapping.ranked_price_of(provider.panel(v, board="full", epoch="e", row_id="r" * 44, delta="1e-2",
                                                 verification={})["fullRun"])
    return v, row


@pytest.mark.slow
@pytest.mark.parametrize("cell", sorted(CELLS))
def test_a_g19_print_binds_through_the_intake_and_prices_at_its_printed_q(cell):
    import intake_v2
    from export_v2 import engine
    kw, q = CELLS[cell]
    doc = _doc(cell)
    eng = engine.load()
    provider = intake_v2.shave_document(eng, copy.deepcopy(doc), "pp")
    v, row = _price(provider, doc, kw)
    lab = doc["qubit_label"]
    assert (row["qubits"], v["shave"]["qubitsStatus"]) == (q, "derived") == (lab["qubits"], "derived")
    assert lab["qubits_status"].startswith("derived")
    kb = doc.get("shave_kick_full_board")
    if kb:
        assert kb["qubits"]["Q"] == q and v["full"]["afKick"]["printed"]["printsQ"]
        assert "census.sites" in v["full"]["afKick"]["printed"]["checked"]
        # the same print with another headline Q, or another printed W, is refused
        for mutate in (lambda d: d["qubit_label"].update(qubits=q + 1, lean_qubits=q + 1),
                       lambda d: d["shave_kick_full_board"].update(W=d["shave_kick_full_board"]["W"] + 1)):
            bad = copy.deepcopy(doc)
            mutate(bad)
            provider = intake_v2.shave_document(eng, bad, "pp")
            with pytest.raises(ValueError, match="R:shave-(full-circuit|ir)"):
                _price(provider, bad, kw)


@pytest.mark.slow
def test_the_g19_tree_kick_print_binds_on_the_tree_route():
    from tree_route import verify
    doc = _doc("K-6")
    _provider, rec = verify.shave_tree_priced(doc, "full", {"form": "cma"})
    p = rec["prices"]["1e-2"]
    assert (p["qubits"], p["qubitsStatus"]) == (12986, "derived") == (doc["full_board"]["qubit_label"]["qubits"], "derived")
