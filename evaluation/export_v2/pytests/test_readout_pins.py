"""The back-compatible readout pin rule (`export_v2/readout_pins.py`, `recorded-readout-evidence-v1`).

Fixtures: measured receipts as archived on `origin/submission-results` (`results/policy-submissions/<head>/
verification.json` and its `Policy.lean`, gzip -9n), all verified at the earlier pin (verifierPin 3a2b878, ruleSha256
892db5df): 7ad16dbe4eaf (9904f4a, full-run design), and two archived after it, up to `RECORDED_SNAPSHOT` 86b6457:
0e578e269f75 (PR #181, full-run design) and 5e80c115160c (PR #170, no full-run design). Both ways: an archived receipt
is admitted as stored evidence and prices exactly as the earlier publisher priced it; a new verification naming the old
pair, an unknown pair, and evidence never archived are refused. Each test names the production change that fails it.

    python -m pytest export_v2/pytests/test_readout_pins.py -q --runslow     (from evaluation/)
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
HEAD = "7ad16dbe4eaf2a4751d40aa2a966631e727812ba"
OLD = ("3a2b878c7e6194e182e10ad9bc06dec90e027a06", "892db5df3fba435e93509499862f804dc95d65faaa21aace116775f735f70903")
NEW = ("c5c1a0fc9c9284d80be5788d0b41892f4fd9bb04", "6bcf7fd2018efda5fc6b0053d1285ca3842e3923183343b943d790b5c7c56e74")
#: canonical sha256 of `request["priced"]` (rows and panels, every board and delta) for this receipt, as the earlier
#: publisher (forshor-submissions 471ba21 at ForShor 3a2b878) priced it offline (its recorded pricing of head
#: 7ad16dbe4eaf): the archived receipt must still price to exactly these bytes.
PRE_E10_PRICED_SHA256 = "26da4de9bc1af2618697cc4e5e80a1a4af03f384062f279c7d3ab1359d3d727b"
#: The catalytic phase-product step moved the QFT design rule (qft-design-axis-v4 -> v5) and the composed readout rule
#: (readout-qft-compose-v3 -> v4) and both files' bytes, and no number. A stored receipt republishes with the original
#: two ids and two file hashes (`readout_pins.as_recorded_design`), so the byte-identity checks below compare the request
#: as published, with no mapping. Transcribed by hand from the earlier publisher, independently of the module.
PRE_CMA_RULES = {"qft": ("qft-design-axis-v4", "bd0a5b1fbccf408f16a388389ae7928d6201de69a6d46d40eed38af2dd29f465"),
                 "composed": ("readout-qft-compose-v3", "1ade694346e2954fdecc22bc552d7886f14a97644f14750b368759a17e71f879")}


def labels_of(priced):
    """Every design rule id and rule-file sha256 string in `priced`."""
    from export_v2 import qft_overlay, readout_qft_overlay
    known = {qft_overlay.RULE, qft_overlay.rule_fingerprint(), readout_qft_overlay.RULE, readout_qft_overlay.rule_fingerprint(),
             *[v for pair in PRE_CMA_RULES.values() for v in pair]}
    out = set()

    def walk(o):
        if isinstance(o, dict):
            [walk(v) for v in o.values()]
        elif isinstance(o, list):
            [walk(v) for v in o]
        elif isinstance(o, str) and o in known:
            out.add(o)
    walk(priced)
    return out


def test_the_recorded_design_rules_are_the_earlier_publishers():
    # Fails if the module's record of the earlier labels drifts from the hand transcription, or names the current rules.
    from export_v2 import qft_overlay, readout_qft_overlay
    assert readout_pins.RECORDED_DESIGN_RULES == PRE_CMA_RULES
    assert PRE_CMA_RULES["qft"][0] != qft_overlay.RULE and PRE_CMA_RULES["composed"][0] != readout_qft_overlay.RULE
    assert PRE_CMA_RULES["qft"][1] != qft_overlay.rule_fingerprint()
    assert PRE_CMA_RULES["composed"][1] != readout_qft_overlay.rule_fingerprint()


def test_as_recorded_design_maps_exactly_the_four_values():
    # Fails if the relabelling touches anything but the two current rule ids and their two file hashes.
    from export_v2 import qft_overlay, readout_qft_overlay
    view = {"full": {"full": {"readoutQft": {"pricingRule": readout_qft_overlay.RULE,
                                             "ruleSha256": readout_qft_overlay.rule_fingerprint(), "T": 1.5,
                                             "design": {"pricingRule": qft_overlay.RULE,
                                                        "ruleSha256": qft_overlay.rule_fingerprint(),
                                                        "families": ["data", qft_overlay.RULE]}}}}}
    out = readout_pins.as_recorded_design(view)
    rq = out["full"]["full"]["readoutQft"]
    assert (rq["pricingRule"], rq["ruleSha256"]) == PRE_CMA_RULES["composed"]
    assert (rq["design"]["pricingRule"], rq["design"]["ruleSha256"]) == PRE_CMA_RULES["qft"]
    assert rq["T"] == 1.5 and rq["design"]["families"] == ["data", PRE_CMA_RULES["qft"][0]]
    assert view["full"]["full"]["readoutQft"]["pricingRule"] == readout_qft_overlay.RULE   # the input is not mutated


def test_a_stored_receipt_with_phase_steps_is_refused_not_relabelled():
    # Fails if a view carrying catalytic phase-product steps (which no earlier publisher priced) is given the old labels.
    with pytest.raises(ValueError, match="catalytic phase-product step"):
        readout_pins.as_recorded_design({"full": {"full": {"readoutQft": {"phaseSteps": {"step2": {}}}}}})


#: The ledger as first read at 9904f4a (8 objects): the receipts below were archived after it and are refused by it.
R2_LEDGER_9904F4A = frozenset({
    "45d5d241b8e3d8f207fde310b34b3b2d6eb538056e6f605864cd506417096568", "5fcea3e451e737ec9e8eda0bcd6dca1195fe6378f0c3471ef67700806da21910",
    "758da98d81c35c7d37bf3213d50a6cfad97d1a5692edc9838a9f040607656719", "8af52c0b89355c391be21b9c147200fc0783645627100ad086845ab1f7acd3e6",
    "9aacec34df8f855fcc16ed48c1ee282abf440c2f828546135507ff04ed86d6e8", "b4bdc9fcf2536d806f14a63d0b1225d91d763088b37fe5a155aa50c9cd5a7be8",
    "c83c056a9195fbb262ea687c4c1a8f067ec4118585e5f894852390e26e631a1f", "d75e19ad0adbdd0952186a2995e957b1c01ef4f88d5042462d4a801d209db8e8",
})
#: Receipts archived after 9904f4a (up to 86b6457): head, pull, full-run design, and the canonical sha256 of
#: `request["priced"]` as the earlier publisher (forshor-submissions 1e629e7, pin 3a2b878) priced it offline
#: (one file per receipt, `<head12>.json`).
LATER = {
    "0e578e269f75": ("0e578e269f7594dcc78b9040aa4e1ba793e2557c", 181, True,
                     "e0b57e466fb80eaae52a06f04796b8f78cd59b61ad0f59052361c9a653c82753"),
    "5e80c115160c": ("5e80c115160cd03f2b0eba7ea2efa1a4972ee292", 170, False,
                     "e5906f0ac235f6fc58a25c4d492d4c82682440d18bd6bc9de2b8a39fe19e4d22"),
}


def load_archived(head12):
    v = json.loads(gzip.decompress((DATA / f"archived_measured_{head12}.verification.json.gz").read_bytes()))
    lean = gzip.decompress((DATA / f"archived_measured_{head12}.Policy.lean.gz").read_bytes())
    assert hashlib.sha256(lean).hexdigest() == v["leanSha256"]
    v["leanSource"] = lean.decode("utf-8")              # the archive strips it (`archive_policy.py`); restored by digest
    return v, engine.load().tables.Policy.from_json(intake_v2.normalise(v["policy"]))


@pytest.fixture(scope="module", params=sorted(LATER))
def later(request):
    return (request.param, *load_archived(request.param))


@pytest.fixture(scope="module")
def archived():
    v = json.loads(gzip.decompress((DATA / f"archived_measured_{HEAD[:12]}.verification.json.gz").read_bytes()))
    lean = gzip.decompress((DATA / f"archived_measured_{HEAD[:12]}.Policy.lean.gz").read_bytes())
    assert hashlib.sha256(lean).hexdigest() == v["leanSha256"]
    v["leanSource"] = lean.decode("utf-8")              # the archive strips it (`archive_policy.py`); restored by digest
    return v


@pytest.fixture(scope="module")
def policy(archived):
    return engine.load().tables.Policy.from_json(intake_v2.normalise(archived["policy"]))


def test_the_two_pairs():
    # Fails if the current pin or readout rule moves without this literal, or the recorded pair is edited.
    assert readout_pins.current_pair() == NEW
    assert OLD in readout_pins.RECORDED_READOUT_PAIRS     # the exact set, with the ca93410 pair, is in test_readout_pins_ca.py


def test_the_ledger_is_the_snapshot():
    # Append the exact evidence archived under ef6ae76 (21 objects at a2d62f3) and under 183ae1c (1 at 5d48a39),
    # preserving earlier objects.
    assert readout_pins.RECORDED_SNAPSHOT == "5d48a396a5dfc07dae0ef6b1ac73699f9f6b1dad"
    assert len(readout_pins.RECORDED_READOUT_EVIDENCE) == 75
    assert R2_LEDGER_9904F4A < readout_pins.RECORDED_READOUT_EVIDENCE


def test_the_archived_receipt_names_the_old_pair_and_is_a_recorded_evidence(archived):
    evidence = archived["localReadoutQualification"]["evidence"]
    assert readout_pins.pair_of(evidence) == OLD
    assert readout_pins.evidence_sha256(evidence) in readout_pins.RECORDED_READOUT_EVIDENCE


def test_an_archived_receipt_is_admitted_as_stored_evidence(archived, policy):
    # Fails if the publisher stops accepting a receipt archived before the pin move, or admits it with its pair
    # rewritten (the published panels would then no longer match the archive).
    readout = intake_v2.bind_measured_readout(archived, policy, archived["printed"], stored=True)
    assert readout == archived["localReadoutQualification"]["evidence"]
    assert readout_pins.pair_of(readout) == OLD


def test_a_new_verification_claiming_the_old_pair_is_refused(archived, policy):
    # Fails if a verification made in this run (`qualified_in_run`, `stored=False`) may name the earlier pin.
    with pytest.raises(intake_v2.Refused) as caught:
        intake_v2.bind_measured_readout(archived, policy, archived["printed"], stored=False)
    assert (caught.value.stage, caught.value.reason) == ("forshor", readout_pins.RECORDED_ONLY)


@pytest.mark.parametrize("pair", [("0" * 40, OLD[1]), (OLD[0], "0" * 64), (NEW[0], OLD[1]), (OLD[0], NEW[1])])
def test_an_unknown_pair_is_refused_with_the_standing_message(archived, policy, pair):
    # Fails if any pair other than the current and the recorded one is admitted, mixed halves included.
    v = copy.deepcopy(archived)
    v["localReadoutQualification"]["evidence"].update(verifierPin=pair[0], ruleSha256=pair[1])
    for stored in (True, False):
        with pytest.raises(intake_v2.Refused) as caught:
            intake_v2.bind_measured_readout(v, policy, v["printed"], stored=stored)
        assert caught.value.reason == readout_pins.NOT_BOUND == \
            "the qualified readout evidence does not bind this source and this verifier"


def test_old_pair_evidence_that_was_never_archived_is_refused(archived, policy, monkeypatch):
    # Fails if the recorded pair alone (without the archived-evidence ledger) admits a receipt.
    monkeypatch.setattr(readout_pins, "RECORDED_READOUT_EVIDENCE", frozenset())
    with pytest.raises(intake_v2.Refused) as caught:
        intake_v2.bind_measured_readout(archived, policy, archived["printed"], stored=True)
    assert caught.value.reason == readout_pins.RECORDED_ONLY


def test_old_pair_evidence_that_binds_another_source_is_refused(archived, policy, monkeypatch):
    # Fails if condition 4 is dropped: an archived-looking evidence must still equal the re-derived one but for the pin.
    v = copy.deepcopy(archived)
    v["localReadoutQualification"]["evidence"]["sourceSha256"] = "0" * 64
    monkeypatch.setattr(readout_pins, "RECORDED_READOUT_EVIDENCE",
                        readout_pins.RECORDED_READOUT_EVIDENCE | {readout_pins.evidence_sha256(v["localReadoutQualification"]["evidence"])})
    with pytest.raises(intake_v2.Refused) as caught:
        intake_v2.bind_measured_readout(v, policy, v["printed"], stored=True)
    assert caught.value.reason == readout_pins.NOT_BOUND


def test_current_pair_evidence_is_admitted_on_both_routes(archived, policy):
    # The ordinary case is unchanged: the re-derived evidence itself, stored or made in this run.
    derived = readout_overlay.bind_compiled_readout(policy, archived["printed"], verifier_pin=readout_overlay.VERIFIER_PIN,
                                                     lean_source=archived["leanSource"].encode("utf-8"))
    assert readout_pins.pair_of(derived) == NEW
    v = copy.deepcopy(archived)
    v["localReadoutQualification"]["evidence"] = derived
    for stored in (True, False):
        assert intake_v2.bind_measured_readout(v, policy, v["printed"], stored=stored) == derived
    # ... and the derived evidence differs from the archived one in the pair ONLY
    old = archived["localReadoutQualification"]["evidence"]
    assert {k for k in derived if derived[k] != old[k]} == {"verifierPin", "ruleSha256"}


def test_the_readout_binding_itself_still_refuses_the_old_pin(archived, policy):
    # The overlay is not relaxed: a NEW binding at the old pin is refused by `bind_compiled_readout`.
    with pytest.raises(ValueError, match="^readout requires the pinned verifier build$"):
        readout_overlay.bind_compiled_readout(policy, archived["printed"], verifier_pin=OLD[0],
                                              lean_source=archived["leanSource"].encode("utf-8"))


@pytest.mark.slow
def test_the_archived_receipt_prices_byte_identically_to_the_pre_e10_publisher(archived, policy):
    # Fails if a stored receipt is priced or published with the new pair (on `verification.readout` or on the composed
    # design price's `componentRules.readout`), or with any other byte moved.
    from export_v2 import epoch, request
    from export_v2.evidence import EvidenceStore
    readout = intake_v2.bind_measured_readout(archived, policy, archived["printed"], stored=True)
    common = dict(model=epoch.model_of(), store=EvidenceStore(envelope=archived["envelope"]), head_sha=HEAD,
                  pull_number=160, github_login=archived["login"], run_id="0", submitted_at="2026-01-01T00:00:00Z",
                  evaluated_at="2026-01-01T00:00:00Z", archive_commit="0" * 40, accepted_ids=[HEAD], number=0,
                  evaluation_key=hashlib.sha256(f"{HEAD}:0:160".encode()).hexdigest(), base_generation="")
    req = request.build_measured_request(intake_v2.normalise(archived["policy"]), compiled=archived["printed"],
                                         verifier_pin=readout_overlay.VERIFIER_PIN, stored_evidence=readout,
                                         lean_source=archived["leanSource"].encode("utf-8"), **common)
    priced = json.loads(json.dumps(req["priced"], default=str))
    # Byte-identical as published: the original design labels, no mapping.
    assert hashlib.sha256(canonical_json(priced).encode()).hexdigest() == PRE_E10_PRICED_SHA256
    recorded = {v for pair in PRE_CMA_RULES.values() for v in pair}
    assert labels_of(priced) <= recorded and PRE_CMA_RULES["composed"][0] in labels_of(priced)   # no current label
    full = [p for p in priced if p["board"] == "full" and p["delta"] == "1e-2"][0]["panel"]
    assert full["fullRun"]["readoutQft"]["componentRules"]["readout"] == OLD[1]
    assert readout_pins.pair_of(full["verification"]["readout"]) == OLD


# Receipts archived after the first snapshot (9904f4a .. RECORDED_SNAPSHOT 86b6457).

def test_a_later_receipt_names_the_old_pair_and_is_a_recorded_evidence(later):
    # Fails if a receipt archived between 9904f4a and 86b6457 is missing from the ledger.
    head12, v, _ = later
    evidence = v["localReadoutQualification"]["evidence"]
    assert readout_pins.pair_of(evidence) == OLD
    assert readout_pins.evidence_sha256(evidence) in readout_pins.RECORDED_READOUT_EVIDENCE
    assert readout_pins.evidence_sha256(evidence) not in R2_LEDGER_9904F4A


def test_a_later_receipt_is_admitted_as_stored_evidence(later):
    # Fails if the publisher refuses a receipt archived at the old pin after 9904f4a, or rewrites its pair.
    head12, v, policy = later
    readout = intake_v2.bind_measured_readout(v, policy, v["printed"], stored=True)
    assert readout == v["localReadoutQualification"]["evidence"]
    assert readout_pins.pair_of(readout) == OLD


def test_a_later_receipt_offered_as_a_new_verification_is_refused(later):
    # Fails if extending the ledger let a verification made in this run name the old pair (condition 2).
    head12, v, policy = later
    with pytest.raises(intake_v2.Refused) as caught:
        intake_v2.bind_measured_readout(v, policy, v["printed"], stored=False)
    assert (caught.value.stage, caught.value.reason) == ("forshor", readout_pins.RECORDED_ONLY)


def test_a_later_receipt_was_refused_by_the_9904f4a_ledger(later, monkeypatch):
    # The ledger extension, pinned: with the first ledger the same stored receipt is refused, so the extension is what admits it.
    head12, v, policy = later
    monkeypatch.setattr(readout_pins, "RECORDED_READOUT_EVIDENCE", R2_LEDGER_9904F4A)
    with pytest.raises(intake_v2.Refused) as caught:
        intake_v2.bind_measured_readout(v, policy, v["printed"], stored=True)
    assert caught.value.reason == readout_pins.RECORDED_ONLY


def test_a_later_receipt_binding_another_source_is_refused(later, monkeypatch):
    # Fails if condition 4 is dropped for the later receipts (the ledger admits the archived object, not its shape).
    head12, v, policy = later
    v = copy.deepcopy(v)
    v["localReadoutQualification"]["evidence"]["sourceSha256"] = "0" * 64
    monkeypatch.setattr(readout_pins, "RECORDED_READOUT_EVIDENCE",
                        readout_pins.RECORDED_READOUT_EVIDENCE | {readout_pins.evidence_sha256(v["localReadoutQualification"]["evidence"])})
    with pytest.raises(intake_v2.Refused) as caught:
        intake_v2.bind_measured_readout(v, policy, v["printed"], stored=True)
    assert caught.value.reason == readout_pins.NOT_BOUND


@pytest.mark.slow
def test_a_later_receipt_prices_byte_identically_to_the_pre_e10_publisher(later):
    # Fails if a later stored receipt is priced or published with the new pair, or with any other byte moved.
    from export_v2 import epoch, request
    from export_v2.evidence import EvidenceStore
    head12, v, policy = later
    head, pull, full_run, pre_e10 = LATER[head12]
    readout = intake_v2.bind_measured_readout(v, policy, v["printed"], stored=True)
    common = dict(model=epoch.model_of(), store=EvidenceStore(envelope=v["envelope"]), head_sha=head,
                  pull_number=pull, github_login=v["login"], run_id="0", submitted_at="2026-01-01T00:00:00Z",
                  evaluated_at="2026-01-01T00:00:00Z", archive_commit="0" * 40, accepted_ids=[head], number=0,
                  evaluation_key=hashlib.sha256(f"{head}:0:{pull}".encode()).hexdigest(), base_generation="")
    req = request.build_measured_request(intake_v2.normalise(v["policy"]), compiled=v["printed"],
                                         verifier_pin=readout_overlay.VERIFIER_PIN, stored_evidence=readout,
                                         lean_source=v["leanSource"].encode("utf-8"), **common)
    priced = json.loads(json.dumps(req["priced"], default=str))
    assert hashlib.sha256(canonical_json(priced).encode()).hexdigest() == pre_e10
    recorded = {v for pair in PRE_CMA_RULES.values() for v in pair}
    assert labels_of(priced) <= recorded                                   # no current label on a stored receipt
    assert (PRE_CMA_RULES["composed"][0] in labels_of(priced)) == full_run
    panels = [p["panel"] for p in priced]
    assert {readout_pins.pair_of(p["verification"]["readout"]) for p in panels} == {OLD}
    rules = {p["fullRun"]["readoutQft"]["componentRules"]["readout"] for p in panels if (p.get("fullRun") or {}).get("readoutQft")}
    assert rules == ({OLD[1]} if full_run else set())

