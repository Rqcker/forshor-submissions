"""Lane Bpy, patch 0007: the tree's J5 + driver (scratch directCT 40) + work band 25e-5 + uniform kick: D2tree's treeband
cell, `Hybrid.J5Aqft.j5AqftTreeCoreRKB`.

The predictions were locked before this code (`lanes/Bpy/PREDICT_TREE_KICK_BAND.md`, sha256 `53778e83…`). They come from
the actual tree, priced by library functions.

The fixture `treeband/tree_work35_scratch40.json.gz` is D2tree's file, unedited and byte for byte. It is
`treeShaveDriverDoc (mixedCell .shave)` from the DL19 qcheck overlay; the line without its LF has sha256 `45a6e91a…`.

On the real tree route every printed field binds:
- the RKB lowerer, the tree `kick_ir`, the census, W / g / Q and the windows;
- `qft_band` (cut 35 at 2347 × 8190);
- `driver_scopes.claimed` (the driver's ledger and the work allowance 1/4000, each once).

The record's provenance is then refused, last: its `aqft_driver.circuit` names the policy core (audit/entry20 #4, B's
printer). The same-family cell (the driver on `work` beside the work band) stays refused (`R:aqft-stacked`). Every
mutated copy is a refusal control."""
import gzip
import hashlib
import json
from fractions import Fraction
from pathlib import Path

import pytest

SHAVE = Path(__file__).resolve().parent / "data" / "shave"
BAND = {"backend": "ross_selinger", "target": "approximate", "max_error": "25e-5"}
W, Q, STRICT, SITES, AND, TOF = 47, 8886, 8887, 83_433_163_905, 475_740_720, 18_597_196_800
T = 1.755943999529039e13
LEDGER = 1.1798838372004238e-05
UNIFORM = {"form": "uniform"}


def _line():
    return gzip.decompress((SHAVE / "treeband" / "tree_work35_scratch40.json.gz").read_bytes())


def _doc():
    return json.loads(_line())


def _route_msg(doc):
    from tree_route import verify
    with pytest.raises(verify.Stop) as stop:
        verify.shave_tree_priced(doc, "full", UNIFORM)
    return str(stop.value.args[-1])


def _price_only():
    """The cell's price from the tree alone (no document): bands_of + price_scoped, as the locked predictions."""
    from export_v2 import (phase_leaf, pricing, shave_aqft_driver as D, shave_kick_scoped as S, shave_provider as sp,
                           shave_qft_band as QB)
    tp = sp.ShavedTreeProvider.of_raw(_doc()["raw"])
    full = tp.coherent(0.01)
    bands = QB.bands_of(tp, pricing.price_views(tp, "t", "1e-2", ["full"], measured=True)["full"]["full"], full,
                        {"work": BAND}, readout="semiclassical", hybrid=False)
    rs = D.rows(full, {"scratch": ("directCT", 40)})
    m = S.price_scoped(tp, "j5", "semiclassical", S.scopes_of(None, phase_leaf.Leaf("uniform"), None, standalone=False),
                       driver={"rows": rs, "allowance": D.ledger(rs)}, band=bands)
    return bands, D.ledger(rs), m


def test_the_fixture_is_d2tree_s_byte_for_byte():
    assert hashlib.sha256(_line().rstrip(b"\n")).hexdigest().startswith("45a6e91aef98b634")
    d = _doc()
    assert d["shave_kick_full_board"]["lowerer"].split(" ", 1)[0] == "Hybrid.J5Aqft.j5AqftTreeCoreRKB"
    assert d["raw"]["scratch_negation"] is False


def test_the_tree_s_own_price_is_the_locked_prediction_and_the_print():
    bands, ledger, m = _price_only()
    w = bands["work"]
    assert (w["cut"], w["allowance"], [(x["width"], x["calls"]) for x in w["entries"]]) == (35, Fraction(1, 4000),
                                                                                          [(2347, 8190)])
    assert float(ledger) == LEDGER and Fraction(m["driver"]["claimed"]) == ledger + Fraction(1, 4000)
    assert m["driver"]["replacedScopes"] == ["qftScratch", "qftWork"]
    assert (m["params"]["W"], m["params"]["g"], m["qubits"], m["qubitsStrict"]) == (W, 0, Q, STRICT)
    assert (m["sites"], m["AND"], m["TOF"], m["catalystQubits"], m["carries"]) == (SITES, AND, TOF, W - 3, W - 3)
    assert m["T"] == pytest.approx(T, rel=1e-12)
    assert m["windows"] == {"kick (carries)": 44, "controlled site (scratch[0]-hosted t; carries)": 44,
                            "QFT twiddle (2 extension bits + carries)": 46, "Step 3": 3,
                            "driver scratch site (directCT)": 1, "banded work QFT (2 extension bits)": 2}
    fb = _doc()["shave_kick_full_board"]
    assert (fb["W"], fb["g"], fb["qubits"]["Q"], fb["qubits"]["strict"]) == (W, 0, Q, STRICT)
    assert (fb["census"]["sites"], fb["census"]["and"], fb["census"]["toffoli"]) == (SITES, AND, TOF)
    c = {k: Fraction(int(v["num"]), int(v["den"])) for k, v in fb["driver_scopes"]["claimed"].items()}
    assert c == {"driver": ledger, "work": Fraction(1, 4000)}                        # the work allowance claimed once
    band = _doc()["qft_band"]["families"]
    assert [(f["family"], f["cut"], f["sites"]) for f in band] == [("work", 35, [{"calls": 8190, "w": 2347}])]


def test_the_printed_tree_kick_ir_counts_the_census():
    """The printed symbolic tree `kick_ir` at the printed `cut_work` (35): one measured round's kick sites x 4095."""
    from test_shave_mixed_driver import _ir_round_sites
    assert _ir_round_sites(_doc(), "kick_readout_round") * 4095 == SITES


def test_the_real_route_binds_every_field_and_refuses_only_the_record():
    msg = _route_msg(_doc())
    assert msg.startswith("refused at board: R:shave-aqft: the tree's driver record names the circuit \"Hybrid.J5Aqft.j5AqftCoreR")
    assert "'Hybrid.J5Aqft.j5AqftTreeCoreRKB'" in msg


@pytest.mark.parametrize("what,needle", [
    ("lowerer RK on the banded run", "is not the construction priced, 'Hybrid.J5Aqft.j5AqftTreeCoreRKB'"),
    ("claim without the band", "the printed claims"),
    ("the band claimed twice", "the printed claims"),
    ("cut + 1", "qft_band record"),
    ("cut - 1", "qft_band record"),
    ("window + 1", "R:shave-ir"),
    ("sites + 1", "R:shave-ir")])
def test_a_wrong_print_of_the_cell_is_refused(what, needle):
    d = _doc()
    fb = d["shave_kick_full_board"]
    if what.startswith("lowerer"):
        fb["lowerer"] = fb["lowerer"].replace("j5AqftTreeCoreRKB", "j5AqftTreeCoreRK", 1)
    elif what == "claim without the band":
        fb["driver_scopes"]["claimed"].pop("work")
    elif what == "the band claimed twice":
        x = fb["driver_scopes"]["claimed"]["work"]
        x["num"] = str(2 * int(x["num"]))
    elif what.startswith("cut"):
        d["qft_band"]["families"][0]["cut"] += 1 if what == "cut + 1" else -1
    elif what == "window + 1":
        fb["qubits"]["windows"]["multiplication kick (carries)"] += 1
    else:
        fb["census"]["sites"] += 1
    assert needle in _route_msg(d)


def test_the_same_family_cell_stays_refused():
    """D2tree's negative cell: the same work band with the driver on `work`: the driver and the band build the same
    transforms (Lean `aqft_not_stacked`)."""
    d = _doc()
    d["submitted_aqft_driver"] = {"schema": "forshor.aqft-driver/v1", "work": {"choice": "directCT", "t": 40}}
    assert "R:aqft-stacked" in _route_msg(d)
    from export_v2 import pricing, phase_leaf, shave_provider as sp
    with pytest.raises(ValueError, match="R:aqft-stacked|R:shave-aqft"):
        pricing.price_views(sp.ShavedTreeProvider.of_raw(d["raw"]), "t", "1e-2", ["full"], aqft=d["submitted_aqft_driver"],
                            leaf=phase_leaf.Leaf("uniform"), measured=True, design={"work": BAND})
