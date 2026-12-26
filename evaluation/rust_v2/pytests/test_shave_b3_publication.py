"""An ancilla-free adaptiveB3 submission, through the intake and the publication path, on the pinned verifier's replies.

The replies are the verifier's own (`data/shave_b3_replay.json.gz`, keyed by the canonical request; the circuit IR is
supplied as in the compose replay). The PhaseProduct entry at overflow "shave" selects `adaptive-b3`:

* on the PhaseProduct board it is the walk's B3 kick at every tap site, an expected T rounded up once. Its probe sites fit
  what the atlas certifies at 1e-2 but not at 1e-6, so the board's delta rule publishes it at 1e-2 alone (a tighter
  preset the atlas does not fund is not priced, as for any other error budget);
* on the Order Finding board the primitive kicks no scope of the ancilla-free run (ForShor `KScopes.ofDecl false`), so
  the full run is priced as the plain walk at all four presets.

The PhaseProduct panel is the plain walk's census, with the primitive's price beside it (`shave.rustPrimitive`).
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


def _replay_runner():
    recorded = json.loads(gzip.decompress((DATA / "shave_b3_replay.json.gz").read_bytes()))
    calls: list[Dict[str, Any]] = []

    def runner(_binary: Path, payload: Dict[str, Any], _catalog: Path | None = None):
        calls.append(payload)
        key = epoch_rust.sha256_canonical(payload)
        assert key in recorded, f"no recorded ForShor-Rust reply for {payload.get('board')} request {key[:12]}"
        env, res = copy.deepcopy(recorded[key])
        if res is None:
            raise export_site_v2.ForShorRefusal.from_envelope(env, payload)
        res.setdefault("circuit_ir", base._sample_circuit_ir())
        return env, res

    return runner, calls


def test_shave_b3_entry_is_verified_archived_and_published(tmp_path: Path):
    runner, calls = _replay_runner()
    src = tmp_path / "policy.json"
    src.write_bytes((DATA / "shave_b3_submission.json").read_bytes())
    dummy_bin = tmp_path / "forshor"
    dummy_bin.write_bytes(b"replayed-binary")

    # 1. Intake.
    v_out, r_out = tmp_path / "v.json", tmp_path / "r.json"
    res = intake_rust.verify_only(source_path=src, binary=dummy_bin, login="alice", verification_out=v_out,
                                  result_out=r_out, runner=runner)
    assert res["verified"] is True and res["policy"]["boards"] == ["pp", "full"]
    v_doc = json.loads(v_out.read_text(encoding="utf-8"))
    bills = v_doc["bills"]
    # The atlas funds the probe sites at 1e-2 only: the PhaseProduct board publishes that preset alone.
    assert sorted(bills) == ["full/1e-2", "full/1e-4", "full/1e-6", "full/3e-4", "pp/1e-2"]
    refused = [c for c in calls if c["board"] == "pp" and c.get("delta") == "1e-6"]
    assert refused, "the 1e-6 preset was asked and refused by the atlas"
    pp = bills["pp/1e-2"]
    assert pp["state"] == "native_product" and pp["T"] == int(pp["T"])           # an expectation, rounded up once
    # The full run is the plain walk: the four presets share one register file and the T grows as delta tightens.
    full = [bills[f"full/{d}"] for d in ("1e-2", "3e-4", "1e-4", "1e-6")]
    assert len({b["Q"] for b in full}) == 1 and [b["T"] for b in full] == sorted(b["T"] for b in full)
    assert all(b["state"] == "native_shave" for b in full)

    # 2. Publication: the cold re-verify and the publish request.
    arch_dir = tmp_path / "archive"
    (arch_dir / "leaderboard").mkdir(parents=True)
    (arch_dir / "leaderboard/policy-submissions.json").write_text(
        json.dumps({"schema": "forshor.policy-archive/v1", "policies": []}) + "\n", encoding="utf-8")
    model = epoch_rust.forshor_rust_model(
        epoch_rust.load_pin(), commit=v_doc["forshorRust"]["commit"], edition=v_doc["forshorRust"]["edition"],
        binary_sha256=v_doc["forshorRust"]["binarySha256"])
    sent: list[Dict[str, Any]] = []
    receipt = intake_rust.publish_from(
        verification_path=v_out, binary=dummy_bin, login="alice", pull=9, head_sha="e" * 40, run_id="90",
        archive_checkout=arch_dir, out_path=tmp_path / "pub.json", mode_profile="rust_v21", runner=runner,
        fetch_state=lambda: {
            "epoch": epoch_rust.epoch_of(model), "model": model, "baseGeneration": "1", "completedEvaluations": {},
            "retiredSubmissionIds": [], "nextNumbers": {}, "publication": {"updatedAt": "2026-12-26T00:00:00.000Z"}},
        send_request=lambda payload: sent.append(payload) or {"snapshotId": "d" * 64, "alreadyPublished": False},
        local_archive_only=True)
    assert sorted(receipt["boards"]) == ["full", "pp"]
    assert len(sent) == 1
    pub = sent[0]
    rows = {(item["board"], item["delta"]): item for item in pub["priced"]}
    assert sorted(rows) == sorted([("pp", "1e-2")] + [("full", d) for d in ("1e-2", "3e-4", "1e-4", "1e-6")])
    archived = json.loads((arch_dir / "leaderboard/policy-submissions.json").read_text(encoding="utf-8"))["policies"]
    assert sorted(archived[-1]["boards"]) == ["full", "pp"]

    pp_item = rows[("pp", "1e-2")]
    assert pp_item["row"]["T"] == pp["T"] and pp_item["row"]["qubits"] == pp["Q"]
    assert pp_item["row"].get("tKind") == "expected"
    # The panel is the plain walk; the B3 probe sits beside it and is the row's price.
    prim = pp_item["panel"]["shave"]["rustPrimitive"]
    assert prim["backend"] == "adaptive-b3" and prim["tKind"] == "expected"
    assert prim["rankedT"] == pp["T"] and prim["qubits"] == pp["Q"] == pp_item["panel"]["qubits"] + prim["probeQubits"]
    assert prim["phaseT"] == -(-prim["sites"] * 114001 // 100)
    assert pp_item["panel"]["T"] < pp_item["row"]["T"]
    for d in ("1e-2", "3e-4", "1e-4", "1e-6"):
        item = rows[("full", d)]
        assert math.isclose(item["row"]["T"], bills[f"full/{d}"]["T"], rel_tol=1e-12)
        assert item["row"]["qubits"] == bills[f"full/{d}"]["Q"]
        assert item["row"].get("tKind") != "expected"
        assert "rustPrimitive" not in item["panel"]["shave"]


CATALYTIC_B2_BILL = {  # ForShor-Rust's bill for the same entry with catalytic-b2, PhaseProduct board, delta 1e-2:
    # on an ancilla-free walk the primitive is the walk's own B2u kick form, which merges the walk's three rotations per
    # controlled phase into one kick per pair parity and one per qubit's merged phase.
    "Q": 4152, "T": 185730961.22927672, "T_kind": "FIT", "base": 2024096, "controlled": False,
    "counts": {"and": 0, "rotation": 0, "toffoli": 506024},
    "kick": {"W": 31, "carries": 28, "catalyst": 28, "form": "b2u", "phase_T": 183705682,
             "prep_T": 1183.2292767287636, "sites": 1625714},
}
# The same primitive on the PhaseTripleProduct walk, which kicks each of the walk's rotations and recounts its
# preparation from the pinned words.
PTP_B2_BILL = {
    "Q": 6218, "T": 116302703251.0, "T_kind": "deterministic",
    "attribution": {"arithmetic_T": 1235588976, "bits": 40, "carries": 37, "method": "catalytic-b2",
                    "overflow": "shave", "phase_T": 115067113692, "prep_T": 583, "prep_budget": "1/400",
                    "resident": 37, "rounding_share": "1/400", "sites": 772262508},
}
WALK = {"tBreakdown": {"tFromToffoliClass": 2024096}, "gateCounts": {"rotation": 3931308}}
PTP_WALK = {"tBreakdown": {"tFromToffoliClass": 1235588976}, "gateCounts": {"rotation": 772262508}}


def test_catalytic_b2_on_the_walk_is_re_derived_from_its_census():
    blk = export_site_v2.build_af_primitive_block(WALK, CATALYTIC_B2_BILL, "pp", "1e-2")
    assert (blk["form"], blk["qubits"], blk["rankedT"], blk["tKind"]) == ("AF-B2u", 4096 + 28 + 28, 185730961.22927672, "deterministic")
    assert blk["sites"] < WALK["gateCounts"]["rotation"]                      # the kick form merges the walk's rotations
    assert blk["roundingShare"] == blk["prepBudget"] == "1/400"
    for path, value in ((("kick", "phase_T"), 183705683), (("kick", "W"), 30), (("kick", "sites"), 3931309),
                        (("kick", "prep_T"), 574.0), (("counts", "toffoli"), 506025), (("Q",), 4151), (("T",), 185730962.0),
                        (("controlled",), True)):
        bill = copy.deepcopy(CATALYTIC_B2_BILL)
        target = bill
        for k in path[:-1]:
            target = target[k]
        target[path[-1]] = value
        with pytest.raises(RuntimeError):
            export_site_v2.build_af_primitive_block(WALK, bill, "pp", "1e-2")
    with pytest.raises(RuntimeError):
        export_site_v2.build_af_primitive_block(WALK, CATALYTIC_B2_BILL, "ptp", "1e-2")


def test_catalytic_b2_on_the_triple_product_walk_kicks_each_rotation():
    blk = export_site_v2.build_af_primitive_block(PTP_WALK, PTP_B2_BILL, "ptp", "1e-2")
    assert (blk["form"], blk["qubits"], blk["rankedT"]) == ("AF-B2u", 3 * 2048 + 37 + 37, 116302703251)
    assert blk["sites"] == PTP_WALK["gateCounts"]["rotation"]
    for path, value in ((("attribution", "phase_T"), 115067113693), (("attribution", "bits"), 39),
                        (("attribution", "rounding_share"), "1/200"), (("Q",), 6217), (("T_kind",), "expected")):
        bill = copy.deepcopy(PTP_B2_BILL)
        target = bill
        for k in path[:-1]:
            target = target[k]
        target[path[-1]] = value
        with pytest.raises(RuntimeError):
            export_site_v2.build_af_primitive_block(PTP_WALK, bill, "ptp", "1e-2")
