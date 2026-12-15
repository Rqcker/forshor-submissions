"""#36's PTP prints with the policy's own theorems (lanes/lean/HANDOVER_PTPscope20.md; wb-frozen-DL19 + G20 overlays +
PTPscope20, no build): PTP-15 / PTP-15k / PTP-15 MF on the non-dyadic policy, unedited (hashes = the handover's), through
the real intake (`intake_v2.shave_document` -> price -> panel). Predictions locked first (m6/ptpscope20/PREDICTIONS.md).

These are PILOT prints: their board check is a library policy's (`PolicySubmission.Policies.NonDyadicPtp.check`), not the
production template path (`PTPPolicySubmission.check`, test_shave_ptp21), so their policy-instance certificates read
derived (pilot coverage), the kick's too (its `ptpKick_diag` is cited at the library instance). The bound is granted only where the label names it at the priced Q; a measured synthesis is
never the RS bound."""
import copy
import gzip
import hashlib
import json
from pathlib import Path

import pytest

DATA = Path(__file__).resolve().parent / "data" / "shave" / "ptpscope20"
HANDOVER = {"PTP-15": "bdd73f01168b3272", "PTP-15k": "c9a6f4d55c53c0e1", "PTP-15-MF": "952f58f1f51eea81"}
ND = "PolicySubmission.Policies.NonDyadicPtp"
#: cell: (Q, strict, T, status, bound theorem, certificate)
CELLS = {"PTP-15": (6144, 6145, 148079518759.5195, "lean-certified-upper-bound", "Shor.PTP.AF.shaved_card", "derived"),
         "PTP-15k": (6219, 6220, 93885025245.9803, "lean-certified-upper-bound", "Shor.PTP.AF.PTPKick.ptpKick_peak",
                     "derived"),
         "PTP-15-MF": (6145, 6146, None, "derived", None, "derived")}


def _raw(cell):
    return gzip.decompress((DATA / f"{cell}.json.gz").read_bytes())


def _price(eng, doc):
    import intake_v2
    from export_v2 import mapping, phase_leaf, pricing
    p = intake_v2.shave_document(eng, copy.deepcopy(doc), "ptp")
    kw = {}
    if doc.get("submitted_primitive"):
        kw["primitive"] = doc["submitted_primitive"]
    if doc.get("submitted_phase_leaf"):
        kw["leaf"] = phase_leaf.parse_leaf(doc)
    v = pricing.price_views(p, "x", "1e-2", ["ptp"], **kw)["ptp"]
    row = mapping.standalone_price_of(p.panel(v, board="ptp", epoch="e", row_id="r" * 44, delta="1e-2", verification={}))
    return v["shave"], row


def test_the_fixtures_are_the_handover_s_unedited_prints():
    for cell, h in HANDOVER.items():
        assert hashlib.sha256(_raw(cell)).hexdigest()[:16] == h, cell


@pytest.mark.slow
@pytest.mark.parametrize("cell", sorted(CELLS))
def test_a_ptpscope20_print_prices_with_its_policy_s_theorems(cell):
    from export_v2 import engine
    eng = engine.load()
    doc = json.loads(_raw(cell))
    q, strict, T, status, bound, cert = CELLS[cell]
    sh, row = _price(eng, doc)
    assert (row["qubits"], sh["qubitsStrict"], sh["qubitsStatus"], sh["certificate"]) == (q, strict, status, cert)
    assert (sh.get("qubitsBound") or {}).get("theorem") == bound
    if T is not None:
        assert row["T"] == T
    if cell == "PTP-15k":
        assert doc["certificate_instance"] == f"{ND}.correct_kick" and sh["certificatePlain"] is None


@pytest.mark.slow
def test_the_negative_controls():
    import intake_v2
    from export_v2 import engine
    eng = engine.load()
    docs = {c: json.loads(_raw(c)) for c in CELLS}

    def edited(cell, f):
        d = copy.deepcopy(docs[cell])
        f(d)
        return d
    # 1. the wrong form spelling or form: refused
    for bad in ("AF-B2u", "b2r"):
        with pytest.raises((ValueError, intake_v2.Refused), match="form"):
            _price(eng, edited("PTP-15k", lambda d: d["shave_kick"]["forms"].update(product=bad)))
    # 2. the dyadic template's names on the non-dyadic board: derived
    sh, _ = _price(eng, edited("PTP-15", lambda d: d.update(certificate="PTPPolicySubmission.correct_shave")))
    assert sh["certificate"] == "derived"
    sh, _ = _price(eng, edited("PTP-15k", lambda d: d.update(certificate_instance="PTPPolicySubmission.correct_kick")))
    assert sh["certificate"] == "derived"
    # ... and another policy's instance than the one checked: derived
    sh, _ = _price(eng, edited("PTP-15k", lambda d: d.update(certificate_instance="PolicySubmission.Policies.AfPtp2048.correct_kick")))
    assert sh["certificate"] == "derived"
    # 3. a missing bound: the label not naming it (or not at this Q) leaves the Q derived
    for cell, f in (("PTP-15", lambda d: d["qubit_label"].pop("theorem")),
                    ("PTP-15k", lambda d: d["qubit_label"].update(lean_qubits_status="derived (not Lean-certified)")),
                    ("PTP-15k", lambda d: d["qubit_label"].update(lean_qubits=6144))):
        sh, _ = _price(eng, edited(cell, f))
        assert sh["qubitsStatus"] == "derived" and "qubitsBound" not in sh, cell
    # 4. the measured synthesis is never exact, nor the RS bound, whatever its label says
    sh, _ = _price(eng, edited("PTP-15-MF", lambda d: d["qubit_label"].update(qubits_status=d["qubit_label"]["lean_qubits_status"])))
    assert sh["qubitsStatus"] == "derived" and "qubitsBound" not in sh
