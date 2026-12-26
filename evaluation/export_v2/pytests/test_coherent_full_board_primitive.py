"""catalyticB2 on the coherent reference run, on a band policy: one verdict with a tree of the same bands.

The verifier job (`scripts/policy_verifier.py`) asks for the readout route's build whenever the file declares the
full-board primitive in its shipped form, whatever the readout, so the receipt carries the primitive's qualification and
the publisher prices it: the PhaseProduct row repriced with the primitive at every delta, and the full row with the
`fullRun.primitive` block. A tree of the same bands gets the same verdict and the same primitive blocks and rows
(`tree_route/tests/test_tree_band_agreement.py`).

WHAT IS REAL: the verifier job's own `run` and argv, `intake_v2` behind it, the readout-route bindings, the publisher,
the engine and the overlays; the recorded design-free coherent `--balanced --readout submitted` export of the shipped
template policy (`data/design_free_coherent_submitted.json.gz`) and the template source ForShor compiled for it. ADDED:
the `submitted_primitive` key and its declaration (ForShor prints exactly this key for that line, `PolicyTests`; these
bytes were not printed by it). STOOD IN FOR: ForShor's build, the STO mirror, the publisher, and the catalyst
preparation synthesiser (the recorded words, or the tree tests' stand-in words where the two routes are compared).
"""
from __future__ import annotations

import gzip
import json
import sys
from pathlib import Path

import pytest

import _hybrid_support as S
import test_full_board_primitive_publication as FBP
import test_hybrid_publication as H
import test_two_job_flow as TJ

import intake_v2
from export_v2 import mapping

pytestmark = pytest.mark.slow
REPO = Path(__file__).resolve().parents[3]
DESIGN_FREE = S.DATA / "design_free_coherent_submitted.json.gz"
COMPARATOR_IMPORT = "import ForShor.ShorVerification.Framework.ComparatorChoice\n"
COMPARATOR_LINE = "\ndef submittedComparator : Shor.ComparatorChoice := .hrsPPHybrid\n"


def plain():
    """The plain coherent policy: the design-free export and the template source without any selector."""
    doc = json.loads(gzip.decompress(DESIGN_FREE.read_bytes()))
    text = H.source("A").decode()
    assert text.count(COMPARATOR_IMPORT) == 1 and text.count(COMPARATOR_LINE) == 1
    return doc, text.replace(COMPARATOR_IMPORT, "").replace(COMPARATOR_LINE, "\n")


def coherent_b2(selection=FBP.B2):
    doc, text = plain()
    return FBP.with_primitive(None, selection, doc=doc, text=text.encode())


def shim(tmp_path: Path, doc: dict, preparation) -> list:
    """The verifier job's intake command as the job runs it (`intake_v2.main` in a separate process on the argv
    `policy_verifier` built), with ForShor's build, the STO mirror and the catalyst synthesiser stood in for."""
    (tmp_path / "printed.json").write_text(json.dumps(doc))
    (tmp_path / "prep.json").write_text(json.dumps(preparation))
    script = tmp_path / "intake_shim.py"
    script.write_text(
        "import json, sys\n"
        f"sys.path.insert(0, {str(REPO / 'evaluation')!r})\n"
        "import intake_v2\n"
        "from export_v2 import evidence\n"
        f"open({str(tmp_path / 'argv.json')!r}, 'w').write(json.dumps(sys.argv[1:]))\n"
        f"document = json.load(open({str(tmp_path / 'printed.json')!r}))\n"
        f"preparation = json.load(open({str(tmp_path / 'prep.json')!r}))\n"
        "intake_v2.forshor_build = lambda *a, **kw: document\n"
        "intake_v2.b2_preparation_result = lambda P: preparation\n"
        "evidence.run_mirror = lambda *a, **kw: {'record': {'verdict': 'accepted'}}\n"
        f"evidence.stomirror_from_envelope = lambda *a: ({TJ.MIRROR!r}, None)\n"
        "raise SystemExit(intake_v2.main(sys.argv[1:]))\n")
    return [sys.executable, str(script)]


def verifier_job(tmp_path: Path, doc: dict, text: str):
    import policy_verifier as pv
    repo = tmp_path / "repo"
    (repo / "TableGeneration/Submission").mkdir(parents=True)
    (repo / pv.SUBMISSION).write_text(text)
    (tmp_path / "forshor").mkdir()
    out = tmp_path / "out"
    code = pv.run(repo, out, get_changed_files=lambda r: (True, [pv.SUBMISSION], "Compared base...head."),
                  env={"FORSHOR_TREE": str(tmp_path / "forshor"), "STO_TREE": str(tmp_path),
                       "TABLE_GEN_LOGIN": "tester", "ENGINE_PYTHON": sys.executable},
                  intake=shim(tmp_path, doc, FBP.PREP))
    result = json.loads((out / "table-generation-submission-result.json").read_text())
    receipt = json.loads((out / "verification.json").read_text()) if (out / "verification.json").is_file() else None
    log = (out / "policy-verifier.log").read_text() if (out / "policy-verifier.log").is_file() else ""
    return code, result, receipt, json.loads((tmp_path / "argv.json").read_text()), log


def assert_b2_on_both_boards(priced):
    """The PhaseProduct row repriced with catalyticB2 at every delta and the full row with its block at every delta."""
    assert {(p["board"], p["delta"]) for p in priced} == {(b, d) for b in ("pp", "full") for d in mapping.DELTA_KEYS}
    for p in priced:
        if p["board"] == "pp":
            assert p["panel"]["primitive"]["primitive"] == "catalyticB2"
            assert p["row"]["T"] == p["panel"]["primitive"]["rankedT"]
        else:
            block = p["panel"]["fullRun"]["primitive"]
            assert block["primitive"] == "catalyticB2" and block["mode"] == "full-board-primitive-reference-coherent"
            assert p["row"]["T"] == block["T"]


def test_the_verifier_job_takes_the_readout_build_and_the_publisher_publishes_both_boards(TJ_publisher, tmp_path):
    """The two-job flow on plain coherent catalyticB2. Red before the verifier job asked for the readout route's build
    for the primitive: the intake ran the ordinary route and refused the declaration (`submittedPrimitive is not accepted
    for a scored submission`), so no receipt existed."""
    doc, text = coherent_b2()
    code, result, receipt, argv, log = verifier_job(tmp_path, doc, text.decode())
    assert "--qualify-readout" in argv
    assert (code, result["status"]) == (0, "success"), log
    assert receipt["localReadoutQualification"] == {"mode": "coherent", "evidence": None}
    assert receipt["localFullBoardPrimitiveQualification"]["primitive"] == "catalyticB2"
    assert receipt["printed"]["submitted_primitive"] == FBP.B2

    stamped = TJ.stamped(receipt)
    out = intake_v2.publish_verification(stamped, login="tester", pull=TJ.PULL, url="http://x", token="t",
                                         workdir=tmp_path / "publish", head_sha=TJ.HEAD, run_id=TJ.RUN,
                                         origin=TJ.origin_for(stamped), log=lambda s: None)
    assert out["published"] and out["boards"] == ["full", "pp"]
    payload = TJ_publisher.sent[-1]
    assert payload["archive"]["primitive"] == FBP.B2
    assert_b2_on_both_boards(payload["priced"])
    # the same tables and words as the hybrid catalyticB2 test: the PhaseProduct row is the one primitive price
    assert {p["delta"]: p for p in payload["priced"] if p["board"] == "pp"}["1e-2"]["row"]["T"] == 26478500


@pytest.fixture
def TJ_publisher(monkeypatch):
    """`test_two_job_flow`'s publisher: the live state and the ledger's write stood in for."""
    from export_v2 import epoch, evidence
    from types import SimpleNamespace
    model, sent = epoch.model_of(), []

    def request_json(url, token, payload=None):
        if url.endswith("/v2/state"):
            return {"epoch": "e", "model": model, "baseGeneration": "1", "nextNumbers": {"tester": 1},
                    "completedEvaluations": {}, "submissionIds": ["f" * 40],
                    "publication": {"updatedAt": TJ.FROZEN_CLOCK, "snapshotId": "s" * 64}}
        if url.endswith("/results/v2/dashboard.json"):
            return {"publication": {"archiveCommit": "a" * 40}}
        sent.append(json.loads(json.dumps(payload)))
        return {"snapshotId": "n" * 64, "published": True}

    monkeypatch.setattr(intake_v2, "request_json", request_json)
    monkeypatch.setattr(intake_v2, "_now", lambda: TJ.FROZEN_CLOCK)
    monkeypatch.setattr(evidence.EvidenceStore, "stomirror", lambda self, *a: (TJ.MIRROR, None))
    monkeypatch.setattr(evidence, "stomirror_from_envelope", lambda *a: (TJ.MIRROR, None))
    return SimpleNamespace(sent=sent)


def test_a_policy_without_a_primitive_takes_the_build_it_always_did(tmp_path):
    """No selector: the command has no `--qualify-readout`, as before (`test_policy_verifier` holds it byte-identical)."""
    doc, text = plain()
    *_, argv, _ = verifier_job(tmp_path, doc, text)
    assert "--qualify-readout" not in argv


def test_adaptive_b3_on_the_reference_run_is_verified_and_bound_to_its_own_rule(tmp_path):
    """adaptiveB3 on the reference full run takes the readout route's build and the verifier job binds it to its own
    pricing rule (`full_board_b3`); the price itself is the publisher's (the atlas bound is checked there,
    `test_full_board_primitive_publication`). Fails if the job refuses it for want of a derivation."""
    from export_v2 import full_board_b3 as fb3
    doc, text = coherent_b2(FBP.B3)
    code, result, receipt, argv, log = verifier_job(tmp_path, doc, text.decode())
    assert "--qualify-readout" in argv and (code, result["status"]) == (0, "success")
    q = receipt["localFullBoardPrimitiveQualification"]
    assert (q["primitive"], q["pricingRule"], q["ruleSha256"]) == ("adaptiveB3", fb3.RULE, fb3.rule_fingerprint())