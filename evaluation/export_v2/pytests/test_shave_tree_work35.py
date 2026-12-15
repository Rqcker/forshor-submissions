"""Lane Bpy, patch 0008 (tests only): D4tree's `Hybrid.J5Aqft.KickCert.TreeWorkBand.work35_scratch40`
(`lanes/D4tree/treeband/HANDOVER_TREE_WORK35.md`), checked independently against D2tree's original tree document.

**The theorem.** On `TreeBandCells.mixedCell .shave` at W 47, g 0, the measured `j5AqftTreeCoreRKB` circuit has 4095
measurements and total board peak 8,886 = 8796 + 44 + max 3 (2 + 44). Its ℓ¹ bound charges the scratch driver's
4095 × 4 × ctBound(4398, 40) and the work cap 1/4000 **once**.

**What this file checks**, from the unedited document (gzip sha256 `14d9c047…`, line incl. LF `71847847…`), by the
price's own functions:
- that S prices the same parameters, Q and decomposition;
- that the work debit enters S's claim exactly once, the printed claim being the same rational.

This is a cross-check only. Nothing is cited or promoted: the theorem is in no pinned build, and the print's label is
`none (derived)`. The pin is not changed."""
import gzip
import hashlib
import json
from fractions import Fraction
from pathlib import Path

SHAVE = Path(__file__).resolve().parent / "data" / "shave"
BAND = {"backend": "ross_selinger", "target": "approximate", "max_error": "25e-5"}


def _gz():
    return (SHAVE / "treeband" / "tree_work35_scratch40.json.gz").read_bytes()


def _priced(d):
    from export_v2 import (phase_leaf, pricing, shave_aqft_driver as D, shave_kick_scoped as S, shave_provider as sp,
                           shave_qft_band as QB)
    tp = sp.ShavedTreeProvider.of_raw(d["raw"])
    full = tp.coherent(0.01)
    bands = QB.bands_of(tp, pricing.price_views(tp, "t", "1e-2", ["full"], measured=True)["full"]["full"], full,
                        {"work": BAND}, readout="semiclassical", hybrid=False)
    rs = D.rows(full, {"scratch": ("directCT", 40)})
    m = S.price_scoped(tp, "j5", "semiclassical", S.scopes_of(None, phase_leaf.Leaf("uniform"), None, standalone=False),
                       driver={"rows": rs, "allowance": D.ledger(rs)}, band=bands)
    return full, bands, rs, m


def test_the_original_document_is_d4tree_s_input():
    assert hashlib.sha256(_gz()).hexdigest() == "14d9c047350716ce44b1ae8d4a872a7348b89b150694d7997600eafe821dcb13"
    assert hashlib.sha256(gzip.decompress(_gz())).hexdigest() == \
        "71847847f59895c33c44956c7a91beca0292ff60d8303a10260bc7fffbf75176"


def test_s_prices_the_theorem_s_instance_and_peak():
    from export_v2 import shave_aqft_driver as D
    d = json.loads(gzip.decompress(_gz()))
    full, bands, rs, m = _priced(d)
    assert full["widths"]["xW"] == 4095 and d["full_board"]["qubit_label"]["exponent"]["exponent_bits"] == 4095
    assert [(r["role"], r["width"], r["calls"], r["parameter"]) for r in rs] == [("scratch", 4398, 16380, 40)]
    assert [(x["width"], x["calls"]) for x in bands["work"]["entries"]] == [(2347, 8190)] and bands["work"]["cut"] == 35
    assert (m["params"]["W"], m["params"]["g"]) == (47, 0)
    assert (m["catalystQubits"], m["carries"], m["baseRegisters"]) == (44, 44, 8796)
    assert m["qubits"] == 8796 + 44 + max(3, 2 + 44) == 8886 == d["shave_kick_full_board"]["qubits"]["Q"]
    assert D.ledger(rs) == 4095 * 4 * D.bound("directCT", 4398, 40)


def test_the_work_debit_is_charged_once():
    from export_v2 import shave_aqft_driver as D
    d = json.loads(gzip.decompress(_gz()))
    _full, bands, rs, m = _priced(d)
    claimed = Fraction(m["driver"]["claimed"])
    assert claimed == D.ledger(rs) + Fraction(1, 4000) and bands["work"]["error"] <= Fraction(1, 4000)
    printed = {k: Fraction(int(v["num"]), int(v["den"]))
               for k, v in d["shave_kick_full_board"]["driver_scopes"]["claimed"].items()}
    assert printed == {"driver": D.ledger(rs), "work": Fraction(1, 4000)}
    rc = d["shave_kick_full_board"]["rounding"]["claimed"]
    assert Fraction(int(rc["num"]), int(rc["den"])) == claimed


def test_nothing_is_promoted():
    d = json.loads(gzip.decompress(_gz()))
    assert d["full_board"]["qubit_label"]["theorem"] == "none (derived)"
    assert d["full_board"]["certificate"] == d["aqft_driver"]["certificate"] == "derived"
