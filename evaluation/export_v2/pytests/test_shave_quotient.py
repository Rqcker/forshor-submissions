"""COMPAT #12 (lane Q, W1): the ancilla-free quotient-stream board.

* The census is the same recursion as lane Q's (`build_scope/lanes/Q/src/qs_census.py`), which was checked against the
  explicit gate lists, Qualtran's QECGatesCost and Lean's `AF.Quotient.Census` cells. The pins below are its 2048-bit
  values.
* Q per BUILD_SCOPE §1b: 4,412 under both RS and MF (Step 4's +14 window does not rotate), strict 4,413.
* The kept sites are J5's, priced by the provider the J5 row uses; the pending profiles are refused by name.
"""
import json
import math
import random
from pathlib import Path

import pytest

from export_v2 import engine, shave_provider as sp, shave_quotient as sq

AF_PP = json.loads((Path(__file__).parent / "data" / "shave" / "af_pp_2048.policy.json").read_text())


def lane_q_modulus(seed: int = 2048) -> int:
    r = random.Random(seed)
    return r.getrandbits(2048) | (1 << 2047) | 1


@pytest.fixture(scope="module")
def pp():
    eng = engine.load()
    return sp.ShavedProvider(eng.tables.Policy.from_json(AF_PP))


def test_census_pins():
    N = lane_q_modulus()
    c = sq.census_round(N, 2049, 2347)
    assert (c["step3Toffoli"], c["visitToffoli"], c["step4Toffoli"], c["persistentClean"]) == (166244, 166152, 779933865, 14)


def test_census_small_widths():
    # lane Q's explicit-list counts (tests/test_qs_census.py) at three small instances
    assert [sq.census_round(N, d, m)["toffoli"] for N, d, m in ((5, 4, 4), (7, 4, 5), (11, 5, 6))] == [397, 199, 533]


@pytest.mark.slow
def test_board(pp):
    q = sq._shave_quotient(pp, 0.01, modulus=lane_q_modulus())
    assert (q["qubits"], q["qubitsMixedFallback"], q["qubitsStrict"]) == (4412, 4412, 4413)
    assert q["rounds"] == 4095 and q["feedForwardRotations"] == 4094
    assert math.isclose(q["T"], 2.8598e13, rel_tol=2e-4), q["T"]
    assert q["rotations"] == 114394185359
    ub = sq._shave_quotient(pp, 0.01)
    assert sq.census_round_ub(2049, 2347)["toffoli"] == 178276 + 836740653
    assert math.isclose(ub["T"], 2.9529e13, rel_tol=2e-4) and ub["T"] >= q["T"] and ub["qubits"] == 4412
    # W1 plus the retained J5 products and four QFTs, including both Toffolis per CCPhase.
    for row, base in ((q, 12888973040580), (ub, 13819665312180)):
        assert row["TBase"] == base == 4 * row["inPlaceToffoli"]
        assert row["tStrict"] == row["T"] + 3 * (base // 4)


@pytest.mark.slow
@pytest.mark.parametrize("profile", sorted(sq.KICK_LABELS))
def test_quotient_strict_is_site_only(pp, profile):
    view = pp.full_view(2048, 0.01, "1e-2", "AfPp2048", measured=True, quotient=profile)
    q = view["full"]["quotient"]
    kick = q["kick"]
    assert kick["regKicks"] > 0 and kick["sites"] > 0
    for block in (q, view["shave"]):
        assert block["tStrictRule"] == "T + 1 per site kick"
        assert block["tStrict"] == q["T"] + kick["sites"]
        assert block["t7"] == q["T"] + 3 * (q["TBase"] // 4 - 2 * kick["AND"])


@pytest.mark.slow
def test_quotient_and_pairs_are_not_in_place(pp, monkeypatch):
    from export_v2 import shave_kick
    real = shave_kick.board_census

    def plus_and(*args):
        counts, windows = real(*args)
        counts["AND"] += 1  # Accounting control only: current twiddles are uncontrolled.
        return counts, windows

    monkeypatch.setattr(shave_kick, "board_census", plus_and)
    row = sq._shave_quotient(pp, 0.01, profile="quotient-catalytic")
    assert row["kick"]["AND"] == 1 and row["inPlaceToffoli"] * 4 == row["TBase"] - 8


def test_pending_profiles_refused(pp):
    for profile in sq.PENDING:
        with pytest.raises(ValueError, match="R:shave-quotient-pending"):
            sq.check_profile(profile)
    with pytest.raises(ValueError, match="R:shave-design"):
        sq.check_profile("split-step4-kicks")


@pytest.mark.slow
def test_full_view_ranks_the_quotient_board(pp):
    from export_v2.shave_provider import SHAVE_DELTA
    view = pp.full_view(2048, 0.01, SHAVE_DELTA, "AfPp2048", measured=True, quotient="quotient-exact")
    sh = view["shave"]
    # DL18: P-Q4 proved, the label names Shor.AF.Quotient.quotientPeak2048 (Lean-certified)
    assert (sh["qubits"], sh["qubitsStrict"], sh["circuit"], sh["qubitsStatus"]) == (4412, 4413, "quotient", "lean-certified")
    assert view["full"]["quotient"]["peakTheorem"] == "Shor.AF.Quotient.quotientPeak2048"
    assert view["full"]["quotient"]["certificate"] == "Shor.AF.Quotient.quotientSemiclassicalCorrect"
    assert sh["exponent"] == {"exponentBits": 4095, "registerWidth": 1}
    assert sh["proofs"]["quotient"]["label"] is None                 # P-Q4 is a statement, not a shipped theorem
    assert sh["rsMf"]["qubitsMixedFallback"] == 4412
    assert sh["j5"]["qubits"] == 8799
    with pytest.raises(ValueError, match="R:shave-design"):
        pp.full_view(2048, 0.01, SHAVE_DELTA, "AfPp2048", measured=False, quotient="quotient-exact")


def test_printed_document_agrees_with_the_census(monkeypatch):
    # the document ForShor prints for a quotient-stream profile (lane Q `cells/QDocJson.lean`, smallPolicy)
    doc = json.loads((Path(__file__).parent / "data" / "shave" / "quotient_doc_small.json").read_text())
    r = sq.ir_agreement(doc)
    assert r["agrees"] and len(r["samples"]) == 4
    # negative controls: J5's document is not a quotient-stream one, and a census one Toffoli off is caught
    j5 = dict(doc, entry="shave_q_step3")
    with pytest.raises(ValueError, match="R:shave-ir"):
        sq.ir_agreement(j5)
    real = sq.census_round
    monkeypatch.setattr(sq, "census_round", lambda N, d, m: dict(real(N, d, m), step4Toffoli=real(N, d, m)["step4Toffoli"] + 1))
    with pytest.raises(ValueError, match="R:shave-ir"):
        sq.ir_agreement(doc)


@pytest.mark.slow
def test_tree_board_ranks_the_quotient_board():
    # `.grow` admits the profiles on a tree, so `.shave` does: the tree's AF sites (ofTreeShaved) with W1 Steps 3-4
    from export_v2 import tree_overlay
    from export_v2.shave_provider import SHAVE_DELTA, ShavedTreeProvider
    raw = json.loads((Path(__file__).resolve().parents[2] / "tree_route" / "fixtures" / "ref_mixed.json").read_text())["raw"]
    tp = ShavedTreeProvider.of_raw(raw)
    view = tp.full_view(2048, 0.01, SHAVE_DELTA, "tree", measured=True, quotient="quotient-exact")
    sh = view["shave"]
    assert (sh["qubits"], sh["circuit"], sh["qubitsStatus"]) == (4412, "quotient", "lean-certified")      # DL18
    q = view["full"]["quotient"]
    assert sh["tStrict"] == q["T"] + 3 * (q["TBase"] // 4)
    assert view["full"]["quotient"]["peakTheorem"] == "Shor.AF.Quotient.quotientTreePeak2048"
    assert sh["proofs"]["quotient"]["label"] is None


def test_quotient_certificate_and_labels():
    from export_v2 import shave_ir
    # DL18 (P-Q4 proved): the quotient boards' certificates are named; a print before DL18 says pending (an under-claim)
    assert shave_ir.CERTIFICATES[("quotient", "semiclassical")] == "Shor.AF.Quotient.quotientSemiclassicalCorrect"
    assert shave_ir.TREE_CERTIFICATES[("quotient", "semiclassical")] == "Shor.AF.Quotient.quotientTreeSemiclassicalCorrect"
    assert "pending" in shave_ir.PRINTED_CERTIFICATES["Shor.AF.Quotient.quotientSemiclassicalCorrect"]
    for thm in ("Shor.AF.Quotient.quotientPeak2048", "Shor.AF.Quotient.quotientTreePeak2048"):
        assert shave_ir.LABEL_CIRCUITS[thm] == ("quotient", "semiclassical", 4412)
    for thm in ("Shor.AF.Quotient.QuotientPeak2048Stmt", "Shor.AF.Quotient.QuotientTreePeak2048Stmt"):
        assert shave_ir.LABEL_CIRCUITS[thm] == ("quotient", "semiclassical", 4412)
