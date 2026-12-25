"""Publication robustness: a verified ForShor-Rust submission reaches the board whatever release archived it, the
compatible-release parity gate grows with the board, and a verification that did not run under main's identity is
verified again under main's rules instead of being stranded."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List

import pytest

import test_rust_v2 as base  # noqa: E402  (same directory; sets sys.path for the intake modules)
import archive_policy  # noqa: E402
import epoch_rust  # noqa: E402
import export_site_v2  # noqa: E402
import intake_rust  # noqa: E402

# These cases are about a compatible verifier release (one that re-prices every row of the live epoch identically): they
# run against main's pin from before the v1.1.0 move, which names one (v1.0.1's epoch served by v1.0.3, superseding v1.0.2).
PIN = epoch_rust.load_pin(base.V103_PIN_FIXTURE)


@pytest.fixture(autouse=True)
def compatible_release_pin(monkeypatch: pytest.MonkeyPatch) -> None:
    load = epoch_rust.load_pin
    monkeypatch.setattr(epoch_rust, "load_pin", lambda pin_path=None: load(pin_path if pin_path is not None else base.V103_PIN_FIXTURE))


VERIFIER = epoch_rust.verifier_release(PIN)
VERIFIER_LINUX = VERIFIER["targets"]["x86_64-unknown-linux-gnu"]["binarySha256"]
OWN = f"{PIN['commit']}:{PIN['edition']}"
COVERED = epoch_rust.parity_covered_rows(PIN)
# The release that archived #428 and #429 before the epoch migration (not a release of the live epoch).
V100 = {"commit": "00b50d8" + "0" * 33, "edition": "1" * 64, "binarySha256": "3f8039dd" + "0" * 56, "version": "1.0.0"}


@pytest.fixture
def ci_binary(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A stand-in for the pinned verifier binary CI installs: its sha is the compatible release's Linux binary."""
    path = tmp_path / "forshor"
    path.write_bytes(b"ci-verifier")
    real = export_site_v2.sha256_file
    monkeypatch.setattr(export_site_v2, "sha256_file", lambda p: VERIFIER_LINUX if Path(p) == path else real(p))
    return path


def _verify(tmp_path: Path, binary: Path, runner, doc: Dict[str, Any] | None = None) -> Path:
    src = tmp_path / "policy.json"
    src.write_text(json.dumps(doc or base._sample_pp_submission()), encoding="utf-8")
    out = tmp_path / "verification.json"
    intake_rust.verify_only(source_path=src, binary=binary, login="alice", verification_out=out,
                            result_out=tmp_path / "r.json", runner=runner)
    return out


def _restamp(path: Path, release: Dict[str, str], **extra: Any) -> Dict[str, Any]:
    v = json.loads(path.read_text(encoding="utf-8"))
    v["forshorRust"].update({k: release[k] for k in ("commit", "edition", "binarySha256", "version")})
    v.update(extra)
    v["seal"] = intake_rust.compute_seal(v)
    path.write_text(json.dumps(v), encoding="utf-8")
    return v


def _archive(tmp_path: Path) -> Path:
    arch = tmp_path / "archive"
    (arch / "leaderboard").mkdir(parents=True)
    (arch / "leaderboard/policy-submissions.json").write_text(
        json.dumps({"schema": "forshor.policy-archive/v1", "policies": []}) + "\n", encoding="utf-8")
    return arch


def _live_state(extra_rows: Dict[str, str] | None = None) -> Dict[str, Any]:
    model = epoch_rust.forshor_rust_model(PIN)
    rel_of = {r: OWN for r in COVERED}
    rel_of.update(extra_rows or {})
    return {"epoch": epoch_rust.epoch_of(model), "model": model, "baseGeneration": "3", "completedEvaluations": {},
            "retiredSubmissionIds": [], "nextNumbers": {}, "publication": {"updatedAt": "2026-12-25T00:00:00.000Z"},
            "submissionIds": sorted(rel_of), "rustReleaseOf": rel_of}


def _publish(tmp_path: Path, ver: Path, binary: Path, runner, state: Dict[str, Any], sent: List[Dict[str, Any]],
             head: str = "4" * 40, **kw: Any) -> Dict[str, Any]:
    return intake_rust.publish_from(
        verification_path=ver, binary=binary, login="alice", pull=428, head_sha=head, run_id="51455934003",
        archive_checkout=kw.pop("archive", None) or _archive(tmp_path), out_path=tmp_path / "pub.json", runner=runner,
        fetch_state=lambda: state, send_request=lambda r: sent.append(r) or {"snapshotId": "c" * 64},
        local_archive_only=True, **kw)


def _stamps(request: Dict[str, Any]) -> set:
    out = set()
    for item in request["priced"]:
        fr = item["panel"]["verification"]["forshorRust"]
        out.add((fr.get("commit"), fr.get("edition")))
    return out


def test_archived_record_of_an_older_release_publishes_stamped_by_the_release_that_re_priced_it(tmp_path, ci_binary):
    """#428/#429: a record archived under ForShor-Rust 1.0.0 whose every bill the pinned verifier re-prices identically
    publishes into the live epoch, its rows naming the release that re-priced them (not ModelMismatch forever)."""
    runner = base._mock_forshor_runner(include_circuit_ir=True)
    ver = _verify(tmp_path, ci_binary, runner)
    _restamp(ver, V100)
    sent: List[Dict[str, Any]] = []
    receipt = _publish(tmp_path, ver, ci_binary, runner, _live_state(), sent)
    assert receipt["snapshotId"] == "c" * 64 and len(sent) == 1
    assert _stamps(sent[0]) == {(VERIFIER["commit"], VERIFIER["edition"])}
    assert receipt["reverified"] is False


def test_a_binary_the_epoch_does_not_accept_is_our_failure_not_a_verdict(tmp_path):
    runner = base._mock_forshor_runner(include_circuit_ir=True)
    stray = tmp_path / "forshor"
    stray.write_bytes(b"some other build")
    ver = _verify(tmp_path, stray, runner)
    _restamp(ver, V100)
    with pytest.raises(RuntimeError, match="not a ForShor-Rust release the pinned epoch accepts") as err:
        _publish(tmp_path, ver, stray, runner, _live_state(), [])
    assert not isinstance(err.value, intake_rust.StrictSubmissionError)


def _archive_row(arch: Path, ver: Path, head: str) -> None:
    v = json.loads(ver.read_text(encoding="utf-8"))
    assert archive_policy.write_rust_policy(arch, v, login="alice", pull=1, head_sha=head, run_id="9", source=v["sourceText"])


def test_parity_gate_covers_a_row_the_report_predates_by_re_pricing_its_archived_bills(tmp_path, ci_binary):
    """G19: one own-release row outside the pinned report does not close the compatible release: its archived bills are
    re-priced and, identical, cover it (no re-pin, so no fingerprint move)."""
    runner = base._mock_forshor_runner(include_circuit_ir=True)
    arch = _archive(tmp_path)
    late = "a" * 40
    (tmp_path / "late").mkdir()
    _archive_row(arch, _verify(tmp_path / "late", ci_binary, runner), late)
    ver = _verify(tmp_path, ci_binary, runner)
    sent: List[Dict[str, Any]] = []
    _publish(tmp_path, ver, ci_binary, runner, _live_state({late: OWN}), sent, archive=arch)
    assert len(sent) == 1


def test_parity_gap_is_reported_as_could_not_complete_with_nothing_archived(tmp_path, ci_binary):
    runner = base._mock_forshor_runner(include_circuit_ir=True)
    arch = _archive(tmp_path)
    index = (arch / "leaderboard/policy-submissions.json").read_bytes()
    ver = _verify(tmp_path, ci_binary, runner)
    with pytest.raises(epoch_rust.ParityNotCovered) as err:
        _publish(tmp_path, ver, ci_binary, runner, _live_state({"b" * 40: OWN}), [], archive=arch)
    assert not isinstance(err.value, intake_rust.StrictSubmissionError)
    assert not str(err.value).startswith("Rejected")
    assert (arch / "leaderboard/policy-submissions.json").read_bytes() == index


def test_parity_gap_main_writes_failed_not_refused(tmp_path, monkeypatch):
    def boom(**_kw):
        raise epoch_rust.ParityNotCovered("compatible_release_parity: no parity for 1 row(s)")
    monkeypatch.setattr(intake_rust, "publish_from", boom)
    out = tmp_path / "out.json"
    code = intake_rust.main(["--publish-from", str(tmp_path / "v.json"), "--binary", str(tmp_path / "forshor"),
                             "--login", "alice", "--head-sha", "4" * 40, "--out", str(out)])
    doc = json.loads(out.read_text())
    assert code == 2 and doc.get("failed") is True and "refused" not in doc


def test_reverify_publishes_mains_own_verification_of_the_exact_source(tmp_path, ci_binary):
    """E4: a verification that ran under rules main no longer uses (or none at all) carries only its exact source; the
    publish step verifies it again under main's rules and publishes that verification."""
    runner = base._mock_forshor_runner(include_circuit_ir=True)
    good = json.loads(_verify(tmp_path, ci_binary, runner).read_text(encoding="utf-8"))
    stub = {k: good[k] for k in ("schema", "login", "sourceFormat", "sourceText", "sourceSha256")}
    stub["ciVerification"] = {"schema": "forshor-verification/v1", "key": "1" * 64, "headSha": "4" * 40,
                              "fingerprint": "2" * 64, "runId": "51714007697", "runAttempt": 1, "pullRequest": 482}
    ver = tmp_path / "stub.json"
    ver.write_text(json.dumps(stub), encoding="utf-8")
    with pytest.raises(ValueError):   # without re-verification the stub is not a verification
        _publish(tmp_path, ver, ci_binary, runner, _live_state(), [])
    sent: List[Dict[str, Any]] = []
    arch = _archive(tmp_path / "x")
    receipt = _publish(tmp_path, ver, ci_binary, runner, _live_state(), sent, reverify=True, archive=arch)
    assert receipt["reverified"] is True and len(sent) == 1
    stored = json.loads((arch / archive_policy.DIR / ("4" * 40) / "verification.json").read_text(encoding="utf-8"))
    assert stored["bills"] == good["bills"] and stored["ciVerification"] == stub["ciVerification"]
    intake_rust.verify_seal(stored)


def test_a_record_whose_price_a_new_release_moves_is_verified_again_not_stranded(tmp_path, ci_binary):
    """At an epoch change that moves a price, an archived record of the old release no longer re-prices identically: it is
    verified again under main's rules and published at the new price, instead of failing the cold re-verify forever."""
    runner = base._mock_forshor_runner(include_circuit_ir=True)
    ver = _verify(tmp_path, ci_binary, runner)
    v = json.loads(ver.read_text(encoding="utf-8"))
    moved = {k: dict(b, T=b["T"] * 0.9) for k, b in v["bills"].items()}
    _restamp(ver, V100, bills=moved)
    sent: List[Dict[str, Any]] = []
    receipt = _publish(tmp_path, ver, ci_binary, runner, _live_state(), sent)
    assert receipt["reverified"] is True and len(sent) == 1
    # The same release disagreeing with its own record is not an epoch change: it stays an error.
    _restamp(ver, {**VERIFIER, "binarySha256": VERIFIER_LINUX}, bills=moved)
    with pytest.raises(ValueError, match="cold re-verify T mismatch"):
        _publish(tmp_path, ver, ci_binary, runner, _live_state(), [], archive=_archive(tmp_path / "again"))


def test_a_push_during_publication_stops_it_before_the_archive_write_and_before_any_send(tmp_path, ci_binary):
    """G24: the head is re-read right before the archive write and before every send; a moved head publishes nothing."""
    runner = base._mock_forshor_runner(include_circuit_ir=True)
    ver = _verify(tmp_path, ci_binary, runner)
    arch = _archive(tmp_path)
    index = (arch / "leaderboard/policy-submissions.json").read_bytes()
    sent: List[Dict[str, Any]] = []
    with pytest.raises(intake_rust.Superseded):
        _publish(tmp_path, ver, ci_binary, runner, _live_state(), sent, archive=arch, head_current=lambda: False)
    assert sent == [] and (arch / "leaderboard/policy-submissions.json").read_bytes() == index
    answers = iter([True, False])   # current at the archive write, moved before the send
    with pytest.raises(intake_rust.Superseded):
        _publish(tmp_path, ver, ci_binary, runner, _live_state(), sent, archive=_archive(tmp_path / "b"), head_current=lambda: next(answers))
    assert sent == []


REPRICE = epoch_rust.parity_reprice_rows(PIN)
COMPAT = f"{VERIFIER['commit']}:{VERIFIER['edition']}"


def test_ordinary_publication_waits_while_a_compatible_release_reprice_is_pending(tmp_path, ci_binary):
    """Amended compatible-release rule: while a row the compatible verifier re-prices still shows its earlier price, an
    ordinary publication under that verifier does not go out ("could not complete", nothing archived); once every such row
    names the compatible release (or left the board) it does."""
    if not REPRICE:
        pytest.skip("the pinned compatible release changes no row's price")
    runner = base._mock_forshor_runner(include_circuit_ir=True)
    arch = _archive(tmp_path)
    index = (arch / "leaderboard/policy-submissions.json").read_bytes()
    ver = _verify(tmp_path, ci_binary, runner)
    pending = {r: e["pricedBy"] for r, e in REPRICE.items()}
    with pytest.raises(epoch_rust.ParityNotCovered, match="compatible_release_reprice_pending") as err:
        _publish(tmp_path, ver, ci_binary, runner, _live_state(pending), [], archive=arch)
    assert not isinstance(err.value, intake_rust.StrictSubmissionError)
    assert (arch / "leaderboard/policy-submissions.json").read_bytes() == index
    sent: List[Dict[str, Any]] = []
    _publish(tmp_path, ver, ci_binary, runner, _live_state({r: COMPAT for r in REPRICE}), sent, archive=arch)
    assert len(sent) == 1


def test_a_reprice_that_misses_the_reports_new_price_is_our_failure_with_nothing_sent(tmp_path, ci_binary):
    """The operator re-price of a reprice-set row goes through while others are pending, but must land on the report's new
    price: the mock verifier's price is not it, so nothing is archived or sent and the failure is ours, not a verdict."""
    if not REPRICE:
        pytest.skip("the pinned compatible release changes no row's price")
    runner = base._mock_forshor_runner(include_circuit_ir=True)
    arch = _archive(tmp_path)
    index = (arch / "leaderboard/policy-submissions.json").read_bytes()
    rid = sorted(REPRICE)[0]
    ver = _verify(tmp_path, ci_binary, runner)
    sent: List[Dict[str, Any]] = []
    with pytest.raises(RuntimeError, match="compatible_release_reprice_mismatch") as err:
        _publish(tmp_path, ver, ci_binary, runner, _live_state({r: e["pricedBy"] for r, e in REPRICE.items()}), sent,
                 head=rid, archive=arch, reprice=True)
    assert not isinstance(err.value, (intake_rust.StrictSubmissionError, epoch_rust.ParityNotCovered))
    assert sent == [] and (arch / "leaderboard/policy-submissions.json").read_bytes() == index
