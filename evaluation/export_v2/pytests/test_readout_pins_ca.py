"""The second recorded readout pair (`export_v2/readout_pins.py`): the pin before the PhaseProduct leaf, ForShor ca93410.

Kept apart from `test_readout_pins.py` because the operational-pin move rewrites every occurrence of the replaced pin in
that file, and this pair IS the replaced pin of the move that recorded it. Fixtures: measured receipts as archived on
`origin/submission-results` (verification.json and Policy.lean, gzip -9n), verified at ca93410 (ruleSha256 ea5949aa):
820fad6d926e (PR with a comparator) and b0e25da72356 (approximate QFT). Both ways: an archived receipt is admitted as
stored evidence and prices as the earlier publisher priced it; a verification made now naming the pair is refused.

    python -m pytest export_v2/pytests/test_readout_pins_ca.py -q --runslow     (from evaluation/)
"""
import copy
import gzip
import hashlib
import json
from pathlib import Path
import sys

import pytest

EVAL = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(EVAL))
import intake_v2  # noqa: E402
from export_v2 import engine, readout_overlay, readout_pins  # noqa: E402
from export_v2.canon import canonical_json  # noqa: E402

DATA = Path(__file__).parent / "data"
OLD = ("3a2b878c7e6194e182e10ad9bc06dec90e027a06", "892db5df3fba435e93509499862f804dc95d65faaa21aace116775f735f70903")
CA = ("ca934108f733b51cd5c5098cb131074c346cf6ca", "ea5949aadea3fde89a0904f412396a14f1192ebc3d3da1e145588a590564ec38")
THREE = ("3ed5646037137fe27be2c25c07d350c784424fb1", "f3092cf75699273d750a4f930787a158a1d097ccf38db754f7e6f048c399b604")
SIXTWO = ("624ea86ce73cf508fa0906be05190beb9d5f8570", "85b9e94cc62b15e6c1e135d0556bff4844347ab5998529d6469c4d323abd734f")
B5F = ("b5f9485a850a89c046c5c73a21929c4d4a000a2b", "ac8417a2e9bdb22fe477d83ef05714c27252cfee575735afef4e101168998af2")
NINETY = ("99f671f8f1d08b25c78e2b51b736c3524e3f9998", "bce6ca07cc9388898f047ec62a42df3ab3abcb5862a74548274a97908d119994")
PRE_CMA_COMPOSED = "readout-qft-compose-v3"


def load_archived(head12):
    v = json.loads(gzip.decompress((DATA / f"archived_measured_{head12}.verification.json.gz").read_bytes()))
    lean = gzip.decompress((DATA / f"archived_measured_{head12}.Policy.lean.gz").read_bytes())
    assert hashlib.sha256(lean).hexdigest() == v["leanSha256"]
    v["leanSource"] = lean.decode("utf-8")              # the archive strips it (`archive_policy.py`); restored by digest
    return v, engine.load().tables.Policy.from_json(intake_v2.normalise(v["policy"]))


def test_the_eight_recorded_pairs_exclude_the_operational_pin():
    # Fails if a pair is added or dropped without this literal (the 3ed5646 pair is covered in test_readout_pins_3e.py, the 99f671f pair in test_readout_pins_99.py).
    previous = ("ef6ae76d97062a3e91202e2aa4d1173ac68892d0", "d766cdf7856f12caf763ae49bf12929bd11a260ca7b105cb3636fc766694e512")
    before_windowed = ("183ae1cec4b2fc27a1a115dcbf8b2b74638e8cc2", "88ee5a27a7b4cdcdf2456770453d9c8e45024b57003b61cf173634d00b26b2ab")
    assert set(readout_pins.RECORDED_READOUT_PAIRS) == {OLD, CA, THREE, NINETY, SIXTWO, B5F, previous, before_windowed}
    assert readout_pins.current_pair() not in readout_pins.RECORDED_READOUT_PAIRS

#: head -> (pull number used offline, canonical sha256 of `request["priced"]` as the publisher at forshor-submissions
#: 36a00e7 (ForShor ca93410, where this pair was the current one) priced it offline, or None where that publisher
#: needs its comparator route). Measured offline on a 36a00e7 checkout, and on this tree's stored route.
CA_RECEIPTS = {
    "820fad6d926e": ("820fad6d926efa3aa2ccb437598fa960788fb5f1", None),
    "b0e25da72356": ("b0e25da72356b6cbf6f178a7b2ce38dace2ae66e",
                     "4ceb01b5bff52c602f752890ce6b4284490d138d6a5a148ee7284dd6810618f2"),
}


@pytest.fixture(scope="module", params=sorted(CA_RECEIPTS))
def ca(request):
    return (request.param, *load_archived(request.param))


def test_a_ca93410_receipt_names_the_recorded_pair_and_is_a_recorded_evidence(ca):
    # Fails if a receipt archived under the ca93410 pair is missing from the ledger, or the pair is not recorded.
    head12, v, _ = ca
    evidence = v["localReadoutQualification"]["evidence"]
    assert readout_pins.pair_of(evidence) == CA and readout_pins.is_recorded(evidence)
    assert readout_pins.evidence_sha256(evidence) in readout_pins.RECORDED_READOUT_EVIDENCE


def test_a_ca93410_receipt_is_admitted_as_stored_evidence_and_refused_as_new(ca):
    # Fails if the publisher refuses a stored ca93410 receipt, rewrites its pair, or lets a verification made now name it.
    head12, v, policy = ca
    readout = intake_v2.bind_measured_readout(v, policy, v["printed"], stored=True)
    assert readout == v["localReadoutQualification"]["evidence"] and readout_pins.pair_of(readout) == CA
    with pytest.raises(intake_v2.Refused) as caught:
        intake_v2.bind_measured_readout(v, policy, v["printed"], stored=False)
    assert (caught.value.stage, caught.value.reason) == ("forshor", readout_pins.RECORDED_ONLY)


def test_a_ca93410_receipt_binding_another_source_is_refused(ca, monkeypatch):
    # Fails if condition 4 is dropped for the ca93410 pair (the ledger admits the archived object, not its shape).
    head12, v, policy = ca
    v = copy.deepcopy(v)
    v["localReadoutQualification"]["evidence"]["sourceSha256"] = "0" * 64
    monkeypatch.setattr(readout_pins, "RECORDED_READOUT_EVIDENCE",
                        readout_pins.RECORDED_READOUT_EVIDENCE | {readout_pins.evidence_sha256(v["localReadoutQualification"]["evidence"])})
    with pytest.raises(intake_v2.Refused) as caught:
        intake_v2.bind_measured_readout(v, policy, v["printed"], stored=True)
    assert caught.value.reason == readout_pins.NOT_BOUND


def test_the_design_rules_are_relabelled_for_the_first_pin_only():
    # The ca93410 publisher already carried the current design rules (its rule files equal this release's), so its
    # receipts keep the current labels: fails if `as_recorded_design` relabels them with the first pair's.
    from export_v2 import qft_overlay, readout_qft_overlay
    view = {"full": {"full": {"readoutQft": {"pricingRule": readout_qft_overlay.RULE,
                                             "ruleSha256": readout_qft_overlay.rule_fingerprint(),
                                             "design": {"pricingRule": qft_overlay.RULE, "ruleSha256": qft_overlay.rule_fingerprint()}}}}}
    assert readout_pins.as_recorded_design(view, CA[0]) == view
    assert readout_pins.as_recorded_design(view, OLD[0])["full"]["full"]["readoutQft"]["pricingRule"] == PRE_CMA_COMPOSED


@pytest.mark.slow
def test_a_ca93410_receipt_prices_byte_identically_to_the_ca93410_publisher(ca):
    # Fails if a stored ca93410 receipt is priced or published with the new pair, or with any other byte moved.
    from export_v2 import epoch, request
    from export_v2.evidence import EvidenceStore
    head12, v, policy = ca
    head, pre_move = CA_RECEIPTS[head12]
    if pre_move is None:
        pytest.skip("this receipt carries a comparator: the offline measured route does not price it")
    readout = intake_v2.bind_measured_readout(v, policy, v["printed"], stored=True)
    common = dict(model=epoch.model_of(), store=EvidenceStore(envelope=v["envelope"]), head_sha=head,
                  pull_number=1, github_login=v["login"], run_id="0", submitted_at="2026-01-01T00:00:00Z",
                  evaluated_at="2026-01-01T00:00:00Z", archive_commit="0" * 40, accepted_ids=[head], number=0,
                  evaluation_key=hashlib.sha256(f"{head}:0:1".encode()).hexdigest(), base_generation="")
    req = request.build_measured_request(intake_v2.normalise(v["policy"]), compiled=v["printed"],
                                         verifier_pin=readout_overlay.VERIFIER_PIN, stored_evidence=readout,
                                         lean_source=v["leanSource"].encode("utf-8"), **common)
    priced = json.loads(json.dumps(req["priced"], default=str))
    assert hashlib.sha256(canonical_json(priced).encode()).hexdigest() == pre_move
    assert {readout_pins.pair_of(p["panel"]["verification"]["readout"]) for p in priced} == {CA}
