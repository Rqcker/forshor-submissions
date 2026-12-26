"""A grow-tree adaptive-b3 submission whose order-finding row the pinned atlas does not certify.

The replies are the verifier's own (`data/grow_b3_replay.json.gz`, keyed by the canonical request). The submission is a
PhaseProduct tree with `adaptive-b3` selected: one repeat-until-success probe at every signed-product leaf rotation. A
PhaseProduct submission is also ranked on the Order Finding board, which runs the same entry inside a full
order-finding run; that run has far more phase sites than the entry, and the atlas certifies `1/225000000000` a site
within delta / 2, so it refuses there (`kick_b3_atlas`).

The boards that price publish: the PhaseProduct row at all four presets with the probe's price beside the tree's census
(`panel.rustPrimitive`), and the order-finding row is not published, with the refusal's own figures recorded on the
sealed verification, in the result document and in the publish request (`submission.skippedBoards`).
"""
from __future__ import annotations

import copy
import gzip
import json
import math
from pathlib import Path
from typing import Any, Dict

import pytest

import test_rust_v2 as base  # noqa: E402  (same directory; sets sys.path for the intake modules)
import epoch_rust  # noqa: E402
import export_site_v2  # noqa: E402
import intake_rust  # noqa: E402

DATA = Path(__file__).resolve().parent / "data"
DELTAS = ("1e-2", "3e-4", "1e-4", "1e-6")
SKIP = {"rule": "b3-atlas-board-skip/v1", "board": "full", "reason": "kick_b3_atlas",
        "sites": 12158719300, "atlasMaxSites": 1125000000, "requiredPpb": 54038753}


def _replay_runner():
    recorded = json.loads(gzip.decompress((DATA / "grow_b3_replay.json.gz").read_bytes()))

    def runner(_binary: Path, payload: Dict[str, Any], _catalog: Path | None = None):
        key = epoch_rust.sha256_canonical(payload)
        assert key in recorded, f"no recorded ForShor-Rust reply for {payload.get('board')} request {key[:12]}"
        env, res = copy.deepcopy(recorded[key])
        if res is None:
            raise export_site_v2.ForShorRefusal.from_envelope(env, payload)
        res.setdefault("circuit_ir", base._sample_circuit_ir())
        return env, res

    return runner


def _verify(tmp_path: Path, runner) -> tuple[Dict[str, Any], Dict[str, Any]]:
    src = tmp_path / "policy.json"
    src.write_bytes((DATA / "grow_b3_submission.json").read_bytes())
    dummy_bin = tmp_path / "forshor"
    dummy_bin.write_bytes(b"replayed-binary")
    v_out, r_out = tmp_path / "v.json", tmp_path / "r.json"
    res = intake_rust.verify_only(source_path=src, binary=dummy_bin, login="alice", verification_out=v_out,
                                  result_out=r_out, runner=runner)
    return res, json.loads(v_out.read_text(encoding="utf-8"))


def test_the_atlas_refusal_on_the_order_finding_run_leaves_that_row_unpublished(tmp_path: Path):
    runner = _replay_runner()
    res, v_doc = _verify(tmp_path, runner)

    # 1. Intake: the PhaseProduct board prices at every preset, the order-finding row is recorded as not published.
    assert res["verified"] is True and res["policy"]["boards"] == ["pp"]
    assert res["policy"]["skippedBoards"] == [SKIP] == v_doc["skippedBoards"]
    assert sorted(v_doc["bills"]) == sorted(f"pp/{d}" for d in DELTAS)
    # The figures are the atlas's own: at most floor(225000000000 * delta / 2) sites at 1e-2, and above that the run
    # would need ceil(sites / 225) parts per billion.
    assert SKIP["atlasMaxSites"] == 225_000_000_000 // 200
    assert SKIP["sites"] > SKIP["atlasMaxSites"] and SKIP["requiredPpb"] == math.ceil(SKIP["sites"] / 225)

    # 2. Publication.
    arch_dir = tmp_path / "archive"
    (arch_dir / "leaderboard").mkdir(parents=True)
    (arch_dir / "leaderboard/policy-submissions.json").write_text(
        json.dumps({"schema": "forshor.policy-archive/v1", "policies": []}) + "\n", encoding="utf-8")
    model = epoch_rust.forshor_rust_model(
        epoch_rust.load_pin(), commit=v_doc["forshorRust"]["commit"], edition=v_doc["forshorRust"]["edition"],
        binary_sha256=v_doc["forshorRust"]["binarySha256"])
    sent: list[Dict[str, Any]] = []
    receipt = intake_rust.publish_from(
        verification_path=tmp_path / "v.json", binary=tmp_path / "forshor", login="alice", pull=9, head_sha="e" * 40,
        run_id="90", archive_checkout=arch_dir, out_path=tmp_path / "pub.json", mode_profile="rust_v21", runner=runner,
        fetch_state=lambda: {
            "epoch": epoch_rust.epoch_of(model), "model": model, "baseGeneration": "1", "completedEvaluations": {},
            "retiredSubmissionIds": [], "nextNumbers": {}, "publication": {"updatedAt": "2026-12-26T00:00:00.000Z"}},
        send_request=lambda payload: sent.append(payload) or {"snapshotId": "d" * 64, "alreadyPublished": False},
        local_archive_only=True)
    assert receipt["boards"] == ["pp"]
    pub = sent[0]
    assert pub["submission"]["boards"] == ["pp"] and pub["submission"]["skippedBoards"] == [SKIP]
    assert sorted((i["board"], i["delta"]) for i in pub["priced"]) == sorted(("pp", d) for d in DELTAS)
    for item in pub["priced"]:
        prim = item["panel"]["rustPrimitive"]
        bill = v_doc["bills"][f"pp/{item['delta']}"]
        assert item["row"]["T"] == bill["T"] == prim["rankedT"] and item["row"]["qubits"] == bill["Q"] == prim["qubits"]
        assert item["row"]["tKind"] == "expected" and prim["backend"] == "adaptive-b3"
        assert prim["sites"] == item["panel"]["gateCounts"]["rotation"]
        assert prim["phaseT"] == math.ceil(prim["sites"] * 114001 / 100)
        assert prim["arithmeticT"] == item["panel"]["tBreakdown"]["tFromToffoliClass"] - prim["leafSavingT"]


def test_a_board_the_binary_prices_is_never_skipped(tmp_path: Path):
    runner = _replay_runner()
    _, v_doc = _verify(tmp_path, runner)
    doc = json.loads((DATA / "grow_b3_submission.json").read_text(encoding="utf-8"))
    for bad in ({**SKIP, "board": "pp"}, {**SKIP, "sites": SKIP["atlasMaxSites"] - 1},
                {**SKIP, "requiredPpb": SKIP["requiredPpb"] + 1}, {**SKIP, "rule": "made-up/v1"}):
        with pytest.raises(RuntimeError):
            export_site_v2.export_publish_request(doc, tmp_path / "forshor", mode_profile="rust_v21",
                                                  github_login="alice", runner=runner, skipped_boards=[bad],
                                                  sealed_deltas={"pp": list(DELTAS)})


def test_the_result_says_which_row_is_not_published(tmp_path: Path):
    """The participant's own result names the row that is not published and why, beside the acceptance."""
    import sys
    sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "scripts"))
    import rust_verifier  # noqa: E402

    runner = _replay_runner()
    res, _ = _verify(tmp_path, runner)
    sentence = rust_verifier.unpublished_rows(res["policy"])
    assert "order-finding row not published" in sentence
    assert f"{SKIP['sites']:,}" in sentence and f"{SKIP['atlasMaxSites']:,}" in sentence
    assert "boards that price are published" in sentence
    assert rust_verifier.unpublished_rows({"skippedBoards": []}) == ""


def test_the_refusal_figures_are_the_atlas_s_own():
    exc = export_site_v2.ForShorRefusal(
        "forshor refused request: {}", code="E:kick_b3_atlas", refusal_class="REJECTION", reason="kick_b3_atlas",
        detail="... This design: kick_sites=12158719300, atlas_max_sites=1125000000, required_ppb=54038753.",
        board="full", delta="1e-2")
    assert export_site_v2.b3_atlas_figures(exc) == {"sites": SKIP["sites"], "atlasMaxSites": SKIP["atlasMaxSites"],
                                                    "requiredPpb": SKIP["requiredPpb"]}
    for detail in ("... kick_sites=12158719300, atlas_max_sites=1125000001, required_ppb=54038753.",
                   "... kick_sites=12158719300, atlas_max_sites=1125000000, required_ppb=54038752.",
                   "... kick_sites=1125000000, atlas_max_sites=1125000000, required_ppb=5000000."):
        bad = export_site_v2.ForShorRefusal("x", code="E:kick_b3_atlas", refusal_class="REJECTION",
                                            reason="kick_b3_atlas", detail=detail, board="full", delta="1e-2")
        with pytest.raises(RuntimeError):
            export_site_v2.b3_atlas_figures(bad)
    # A release that states no figures is not read as one that states zero.
    quiet = export_site_v2.ForShorRefusal("x", code="E:kick_b3_atlas", refusal_class="REJECTION",
                                          reason="kick_b3_atlas", detail="no figures here", board="full", delta="1e-2")
    assert export_site_v2.b3_atlas_figures(quiet) is None
