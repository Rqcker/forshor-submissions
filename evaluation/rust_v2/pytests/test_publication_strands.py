"""Entries the verifier prices, through the intake and the publication path, on the pinned verifier's replies.

Each entry is verified (`verify_only`) and published (`publish_from`) on the pinned verifier's recorded replies
(`data/full_strand_*_replay.json.gz`, keyed by the canonical request), and every published row must be the price its
verification sealed:

* a catalytic Step 2 on the reference run whose max_error funds 1e-2 only: the intake prices the full run's design at
  1e-2 alone (`submitted_for_board_delta`), so the tighter presets publish the run without it;
* catalytic-b2 beside the HRS-PP-hybrid, alone and beside a catalytic Step 2: the verifier bills it per comparator slot,
  and the publisher prices it as `fullRun.primitive` from those rows;
* catalytic-b2 and the uniform leaf (its kick form) on the ancilla-free PhaseTripleProduct walk: the verifier prices the
  walk's B2u kick form (one clean transient beside the kick's own qubits); the panel stays the plain walk and the kick sits
  beside it as `shave.rustPrimitive`.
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


def _replay_runner(stem: str):
    recorded = json.loads(gzip.decompress((DATA / f"{stem}_replay.json.gz").read_bytes()))

    def runner(_binary: Path, payload: Dict[str, Any], _catalog: Path | None = None):
        key = epoch_rust.sha256_canonical(payload)
        assert key in recorded, f"no recorded ForShor-Rust reply for {payload.get('board')} request {key[:12]}"
        env, res = copy.deepcopy(recorded[key])
        if res is None:
            raise export_site_v2.ForShorRefusal.from_envelope(env, payload)
        res.setdefault("circuit_ir", base._sample_circuit_ir())
        return env, res

    return runner


def _verify_and_publish(tmp_path: Path, stem: str):
    runner = _replay_runner(stem)
    src = tmp_path / "policy.json"
    src.write_bytes((DATA / f"{stem}_submission.json").read_bytes())
    dummy_bin = tmp_path / "forshor"
    dummy_bin.write_bytes(b"replayed-binary")
    v_out = tmp_path / "v.json"
    res = intake_rust.verify_only(source_path=src, binary=dummy_bin, login="alice", verification_out=v_out,
                                  result_out=tmp_path / "r.json", runner=runner)
    assert res["verified"] is True
    v_doc = json.loads(v_out.read_text(encoding="utf-8"))
    arch_dir = tmp_path / "archive"
    (arch_dir / "leaderboard").mkdir(parents=True)
    (arch_dir / "leaderboard/policy-submissions.json").write_text(
        json.dumps({"schema": "forshor.policy-archive/v1", "policies": []}) + "\n", encoding="utf-8")
    model = epoch_rust.forshor_rust_model(
        epoch_rust.load_pin(), commit=v_doc["forshorRust"]["commit"], edition=v_doc["forshorRust"]["edition"],
        binary_sha256=v_doc["forshorRust"]["binarySha256"])
    sent: list[Dict[str, Any]] = []
    intake_rust.publish_from(
        verification_path=v_out, binary=dummy_bin, login="alice", pull=9, head_sha="e" * 40, run_id="90",
        archive_checkout=arch_dir, out_path=tmp_path / "pub.json", mode_profile="rust_v21", runner=runner,
        fetch_state=lambda: {
            "epoch": epoch_rust.epoch_of(model), "model": model, "baseGeneration": "1", "completedEvaluations": {},
            "retiredSubmissionIds": [], "rustReleaseOf": {}, "submissionIds": [], "nextNumbers": {},
            "publication": {"updatedAt": "2026-12-26T00:00:00.000Z"}},
        send_request=lambda payload: sent.append(payload) or {"snapshotId": "d" * 64, "alreadyPublished": False},
        local_archive_only=True)
    assert len(sent) == 1
    return v_doc["bills"], {(item["board"], item["delta"]): item for item in sent[0]["priced"]}


def _assert_sealed(bills, rows, deltas):
    assert sorted(rows) == sorted(("full", d) for d in deltas)
    for d in deltas:
        row = rows[("full", d)]["row"]
        assert row["qubits"] == bills[f"full/{d}"]["Q"]
        assert math.isclose(float(row["T"]), float(bills[f"full/{d}"]["T"]), rel_tol=1e-9)


def test_a_design_funded_at_1e_2_only_publishes_every_preset_at_its_sealed_price(tmp_path: Path):
    bills, rows = _verify_and_publish(tmp_path, "full_strand_x_step2")
    _assert_sealed(bills, rows, DELTAS)
    for d in DELTAS:
        run = rows[("full", d)]["panel"]["fullRun"]
        assert bool((run.get("readoutQft") or {}).get("phaseSteps")) == (d == "1e-2")


@pytest.mark.parametrize("stem", ["full_strand_b2_hyb", "full_strand_b2_hyb_step2"])
def test_catalytic_b2_beside_the_hybrid_publishes_at_its_sealed_price(tmp_path: Path, stem: str):
    bills, rows = _verify_and_publish(tmp_path, stem)
    deltas = tuple(d for d in DELTAS if f"full/{d}" in bills)
    _assert_sealed(bills, rows, deltas)
    for d in deltas:
        run = rows[("full", d)]["panel"]["fullRun"]
        assert run["primitive"]["primitive"] == "catalyticB2" and "hybrid" in run
        assert rows[("full", d)]["row"]["T"] == run["primitive"]["rankedT"]


def test_a_per_slot_b2_bill_that_does_not_add_up_is_refused():
    recorded = json.loads(gzip.decompress((DATA / "full_strand_b2_hyb_replay.json.gz").read_bytes()))
    bill = next(res["bill"] for _env, res in recorded.values()
                if res and isinstance(res["bill"].get("attribution"), list)
                and any(r.get("owner") == "B2" for r in res["bill"]["attribution"]))
    export_site_v2._b2_summary_of_slots(bill)
    b2_rows = [i for i, r in enumerate(bill["attribution"]) if r.get("owner") == "B2"]
    mutations = [
        lambda b: b["attribution"][b2_rows[0]].__setitem__("b2_phase_T", b["attribution"][b2_rows[0]]["b2_phase_T"] + 1),
        lambda b: b["attribution"][b2_rows[0]].__setitem__("b2_sites", b["attribution"][b2_rows[0]]["b2_sites"] - 1),
        lambda b: b.__setitem__("catalyst", b["catalyst"] + 1),
        lambda b: b["attribution"][b2_rows[0]].__setitem__("method", "ross_selinger"),
        lambda b: [r.__setitem__("owner", "reference") for r in b["attribution"]],
    ]
    for mutate in mutations:
        b = copy.deepcopy(bill)
        mutate(b)
        with pytest.raises(RuntimeError):
            export_site_v2._b2_summary_of_slots(b)


@pytest.mark.parametrize("stem", ["af_ptp_kick_b2", "af_ptp_kick_uniform"])
def test_the_kick_on_the_ancilla_free_triple_product_walk_publishes_at_its_sealed_price(tmp_path: Path, stem: str):
    bills, rows = _verify_and_publish(tmp_path, stem)
    assert sorted(rows) == sorted(("ptp", d) for d in DELTAS)
    for d in DELTAS:
        item = rows[("ptp", d)]
        prim = item["panel"]["shave"]["rustPrimitive"]
        # v1.1.0 prices it as the walk's B2u kick form: the slices' `and` blocks hold one clean transient beside the kick.
        assert prim["form"] == "AF-B2u" and prim["transientQubits"] == 1
        assert item["row"]["qubits"] == bills[f"ptp/{d}"]["Q"] == 3 * 2048 + 1 + prim["residentSlots"] + prim["carries"]
        assert item["row"]["T"] == prim["rankedT"] and math.isclose(item["row"]["T"], float(bills[f"ptp/{d}"]["T"]), rel_tol=1e-9)
        assert item["panel"]["shave"]["qubits"] == item["panel"]["qubits"]
    assert [rows[("ptp", d)]["row"]["qubits"] for d in DELTAS] == [6223, 6233, 6237, 6249]


def test_a_walk_kick_bill_that_does_not_add_up_is_refused(tmp_path: Path):
    _bills, rows = _verify_and_publish(tmp_path, "af_ptp_kick_b2")
    panel = rows[("ptp", "1e-2")]["panel"]
    recorded = json.loads(gzip.decompress((DATA / "af_ptp_kick_b2_replay.json.gz").read_bytes()))
    bill = next(res["bill"] for _env, res in recorded.values()
                if res and (res["bill"].get("kick") or {}).get("form") == "b2u" and res["bill"].get("delta") in (None, "1e-2"))
    export_site_v2.build_af_primitive_block(panel, bill, "ptp", "1e-2")
    mutations = [
        lambda b: b["kick"].__setitem__("phase_T", b["kick"]["phase_T"] + 1),
        lambda b: b["kick"].__setitem__("carries", b["kick"]["carries"] - 1),
        lambda b: b["kick"].__setitem__("transient", 0),
        lambda b: b["kick"].__setitem__("kick_ands", b["kick"]["kick_ands"] + 1),
        lambda b: b.__setitem__("Q", b["Q"] - 1),
        lambda b: b["kick"].__setitem__("prep_T", b["kick"]["prep_T"] + 1),
    ]
    for mutate in mutations:
        b = copy.deepcopy(bill)
        mutate(b)
        with pytest.raises(RuntimeError):
            export_site_v2.build_af_primitive_block(panel, b, "ptp", "1e-2")
