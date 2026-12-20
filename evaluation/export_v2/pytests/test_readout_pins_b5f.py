"""The sixth recorded readout pair (`export_v2/readout_pins.py`): the pin before the move to ForShor ef6ae76 (the F4 + selective kick +
signed-product leaf Lean tip), ForShor b5f9485 with the readout rule fingerprint ac8417a2.

Kept apart from `test_readout_pins.py` because the operational-pin move rewrites every occurrence of the replaced pin in that file, and
this pair IS the replaced pin of the move that recorded it. The evidence set of this pair is the two measured receipts archived under it up to `submission-results` cd12b84 (heads a6c11c7e3091 and e90b15ac5141); a receipt archived under it later is added to `RECORDED_READOUT_EVIDENCE` by the same ledger step. The rule is tested on a synthetic evidence object: a verification made now
that names the recorded pair is refused, evidence bound to another source is refused, and evidence the ledger does not list is refused.

    python -m pytest export_v2/pytests/test_readout_pins_b5f.py -q     (from evaluation/)
"""
import copy
from pathlib import Path
import sys

import pytest

EVAL = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(EVAL))
from export_v2 import readout_pins  # noqa: E402

B5F = ("b5f9485a850a89c046c5c73a21929c4d4a000a2b", "ac8417a2e9bdb22fe477d83ef05714c27252cfee575735afef4e101168998af2")


def evidence_under(pair, source="1" * 64):
    return {"verifierPin": pair[0], "ruleSha256": pair[1], "sourceSha256": source, "marker": "synthetic"}


def test_the_b5f9485_pair_is_recorded_and_is_not_the_current_pair():
    # Fails if the pair is dropped from the ledger, or is still the operational pin after the move.
    assert B5F in readout_pins.RECORDED_READOUT_PAIRS
    assert readout_pins.current_pair() != B5F
    assert readout_pins.current_pair()[0] == "c5c1a0fc9c9284d80be5788d0b41892f4fd9bb04"


def test_evidence_under_the_recorded_pair_is_not_admitted_for_a_new_verification():
    # Fails if a verification made now may name the replaced pair, or a stored object the ledger does not list is admitted.
    stored = evidence_under(B5F)
    cur = readout_pins.current_pair()
    derived = {**stored, "verifierPin": cur[0], "ruleSha256": cur[1]}
    assert readout_pins.is_recorded(stored)
    for stored_evidence in (False, True):
        with pytest.raises(ValueError) as caught:
            readout_pins.admit(stored, derived, stored_evidence=stored_evidence)
        assert str(caught.value) == readout_pins.RECORDED_ONLY


def test_a_listed_object_is_admitted_unchanged_and_one_bound_to_another_source_is_not(monkeypatch):
    # Fails if the ledger admits an object bound to a source other than the one re-derived, or refuses a listed one.
    stored = evidence_under(B5F)
    cur = readout_pins.current_pair()
    derived = {**stored, "verifierPin": cur[0], "ruleSha256": cur[1]}
    monkeypatch.setattr(readout_pins, "RECORDED_READOUT_EVIDENCE", readout_pins.RECORDED_READOUT_EVIDENCE | {readout_pins.evidence_sha256(stored)})
    assert readout_pins.admit(stored, derived, stored_evidence=True) == stored
    other = copy.deepcopy(stored)
    other["sourceSha256"] = "0" * 64
    monkeypatch.setattr(readout_pins, "RECORDED_READOUT_EVIDENCE", readout_pins.RECORDED_READOUT_EVIDENCE | {readout_pins.evidence_sha256(other)})
    with pytest.raises(ValueError) as caught:
        readout_pins.admit(other, derived, stored_evidence=True)
    assert str(caught.value) == readout_pins.NOT_BOUND


def test_the_two_receipts_archived_under_the_pair_are_listed():
    # Fails if either measured evidence object archived under the pair (heads a6c11c7e3091, e90b15ac5141) is dropped from the ledger.
    for digest in ("766840f53516c7e8448b7da55e0f46242e415dc0211105c19d8a948bc28a90bc",
                   "9ef118051f263d1f56ee64c8f3d0c298f70dc641f01ec6e237a35655a6fba125"):
        assert digest in readout_pins.RECORDED_READOUT_EVIDENCE
