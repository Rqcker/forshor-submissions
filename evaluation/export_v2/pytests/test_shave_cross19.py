"""The cross19 audit (build_scope/audit/cross19/RESULTS.md): Lean's DL19 prints, unedited (the hash of each is the audit's),
through the real intake (`intake_v2.shave_document`; the tree route's `shave_tree_priced`). Predictions locked first
(build_scope/m6/cross19/PREDICTIONS.md).

- #36 PTP-15k (non-dyadic PTP, catalyticB2): the kick block prints its form by the wire name `b2u` (`AFKickDoc.formLabel`);
  the port compared the display label `AF-B2u`. The row's correctness is P-AF18's `ptpKick_run` (lowerK), never the
  rotation circuit's `correct_shave` the document's top level names.
- PQ-cat / TQ-cat: DL19 proves `quotient[Tree]SemiclassicalKickCorrect` (P-Q5 C1) and the tree kick peak; the price takes
  each for its own board and the profile Lean prints it for only. PQ-band / TQ-band never inherit it."""
import copy
import gzip
import hashlib
import json
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
DATA = HERE / "data" / "shave" / "cross19"
#: the audit's hashes (sha256 of the print, stripped, first 16 hex): these are the very documents it ran
AUDIT = {"PTP-15k": "af469d190ed799b2", "PQ-cat": "66b468de294a00c4", "TQ-cat": "47007e7de49b3d67",
         "PQ-band": "8c47fa2d0670b781", "TQ-band": "5959a0b8d8eb4afa"}


def _raw(cell):
    return gzip.decompress((DATA / f"{cell}.json.gz").read_bytes())


def _doc(cell):
    return json.loads(_raw(cell))


def test_the_fixtures_are_the_audit_s_unedited_prints():
    for cell, h in AUDIT.items():
        assert hashlib.sha256(_raw(cell).strip()).hexdigest()[:16] == h, cell


def _ptp(eng, doc):
    import intake_v2
    from export_v2 import mapping, pricing
    p = intake_v2.shave_document(eng, copy.deepcopy(doc), "ptp")
    v = pricing.price_views(p, "x", "1e-2", ["ptp"], primitive=doc["submitted_primitive"])["ptp"]
    return v, mapping.standalone_price_of(p.panel(v, board="ptp", epoch="e", row_id="r" * 44, delta="1e-2", verification={}))


@pytest.mark.slow
def test_ptp_15k_binds_with_the_wire_form_and_the_kick_certificate():
    import intake_v2
    from export_v2 import engine
    eng = engine.load()
    doc = _doc("PTP-15k")
    assert doc["shave_kick"]["forms"]["product"] == "b2u" and doc["certificate"] == "PTPPolicySubmission.correct_shave"
    v, row = _ptp(eng, doc)
    assert (row["qubits"], row["T"]) == (6219, 93885025245.9803)
    sh = v["shave"]
    # PTPscope20: this DL19 print's label headlines the rotation circuit's shaved_card <= 6,144, not ptpKick_peak at 6,219,
    # so the kick bound is not granted (derived); its top-level correct_shave is the dyadic template's, cited on a
    # non-dyadic table with no board check: derived. The kick block's status names P-AF18's ptpKick_run.
    assert sh["qubitsStatus"] == "derived" and "qubitsBound" not in sh
    assert (sh["certificate"], sh["certificatePlain"]) == ("Shor.PTP.AF.PTPKick.ptpKick_run", "derived")
    for bad in ("AF-B2u", "b2r"):                      # the display label, another form: refused (negative controls)
        d = copy.deepcopy(doc)
        d["shave_kick"]["forms"]["product"] = bad
        with pytest.raises((ValueError, intake_v2.Refused), match="form"):
            _ptp(eng, d)
    d = copy.deepcopy(doc)                             # a kick block that does not state P-AF18 certified: derived
    d["shave_kick"]["certificate"]["status"] = "derived (not Lean-certified): edited"
    assert _ptp(eng, d)[0]["shave"]["certificate"] == "derived"


def _pq(eng, doc):
    import intake_v2
    from export_v2 import fallback_overlay, mapping, pricing, request
    p = intake_v2.shave_document(eng, copy.deepcopy(doc), "pp")
    base, _methods = fallback_overlay.split_rotations(doc["submitted_full_run"])
    v = pricing.price_views(p, "x", "1e-2", ["full"], measured=True, design=request._shave_design_of(base))["full"]
    row = mapping.ranked_price_of(p.panel(v, board="full", epoch="e", row_id="r" * 44, delta="1e-2",
                                          verification={})["fullRun"])
    return v, row


@pytest.mark.slow
def test_the_quotient_kick_certificates_bind_for_their_own_board_and_profile_only():
    from dl18_b2 import B2_REFUSAL, relabelled
    from export_v2 import engine
    from tree_route import verify
    eng = engine.load()
    v, row = _pq(eng, _doc("PQ-cat"))
    assert (row["qubits"], v["shave"]["qubitsStatus"], v["shave"]["certificate"]) == (
        4490, "lean-certified", "Shor.AF.Quotient.quotientSemiclassicalKickCorrect")
    provider, rec = verify.shave_tree_priced(_doc("TQ-cat"), "full", None)
    p = rec["prices"]["1e-2"]
    assert (p["qubits"], p["qubitsStatus"], provider.ir_agreement["certificate"]) == (
        4490, "lean-certified", "Shor.AF.Quotient.quotientTreeSemiclassicalKickCorrect")
    # the other board's theorem: refused
    d = _doc("PQ-cat")
    d["certificate"] = "Shor.AF.Quotient.quotientTreeSemiclassicalKickCorrect"
    with pytest.raises(ValueError, match="R:shave-full-circuit"):
        _pq(eng, d)
    d = _doc("TQ-cat")
    d["full_board"]["certificate"] = "Shor.AF.Quotient.quotientSemiclassicalKickCorrect"
    with pytest.raises(verify.Stop):
        verify.shave_tree_priced(d, "full", None)
    # the banded profile: refused as printed (B2: its label headlines Lean-certified beside none (derived)); relabelled it
    # is derived, and the exact-family certificate (outer, or the quotient_kick block's) is never inherited
    with pytest.raises(ValueError, match=B2_REFUSAL):
        _pq(eng, _doc("PQ-band"))
    with pytest.raises(verify.Stop) as stop:
        verify.shave_tree_priced(_doc("TQ-band"), "full", None)
    assert B2_REFUSAL in str(stop.value.args[-1])
    band = relabelled(_doc("PQ-band"))
    assert band["quotient_kick"]["certificate"] == "Shor.AF.Quotient.quotientSemiclassicalKickCorrect"
    v, row = _pq(eng, band)
    assert (row["qubits"], v["shave"]["qubitsStatus"], v["shave"]["certificate"], v["full"]["quotient"]["certificate"]) == (
        4488, "derived", "derived", "derived")
    provider, rec = verify.shave_tree_priced(relabelled(_doc("TQ-band")), "full", None)
    assert (rec["prices"]["1e-2"]["qubits"], rec["prices"]["1e-2"]["qubitsStatus"], provider.ir_agreement["certificate"]) == (
        4488, "derived", "derived")
    band["certificate"] = "Shor.AF.Quotient.quotientSemiclassicalKickCorrect"
    with pytest.raises(ValueError, match="R:shave-full-circuit"):
        _pq(eng, band)
