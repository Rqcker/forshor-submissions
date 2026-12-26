"""catalytic-b2 on an ancilla-free entry, through the intake and the publication path, on the pinned verifier's replies.

The replies are the verifier's own (`data/af_kick_*_replay.json.gz`, keyed by the canonical request; the circuit IR is
supplied as in the compose replay):

* the PhaseProduct starter entry at overflow "shave" with the catalytic-b2 primitive: on the PhaseProduct board the
  primitive is that walk's own B2u kick form (`shave.rustPrimitive`), one kick on each pair parity and one on each
  qubit's merged phase where the plain walk spends three rotations on a controlled phase; on the Order Finding board it is
  the B2u kick at every tap site of the ancilla-free J5 run (ForShor `KickForm.formOf .catalyticB2 = .b2u`, the form a
  uniform leaf selects), published beside the plain run as `fullRun.afPrimitive` at the price its verification sealed;
* the PhaseTripleProduct starter entry at overflow "shave" with the catalytic-b2 primitive: that walk's own B2u kick form
  too (ForShor `PTPKick.ptpKick`, `shave.rustPrimitive`): 3 x 2048 operand qubits, the slices' one fresh transient (their
  controlled blocks are carried by the `and` form), and the catalyst with its carries.
"""
from __future__ import annotations

import copy
import gzip
import json
from pathlib import Path
from typing import Any, Dict

import pytest

import test_rust_v2 as base  # noqa: E402  (same directory; sets sys.path for the intake modules)
import epoch_rust  # noqa: E402
import export_site_v2  # noqa: E402
import intake_rust  # noqa: E402

DATA = Path(__file__).resolve().parent / "data"
DELTAS = ("1e-2", "3e-4", "1e-4", "1e-6")


def replay_runner(stem: str):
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


def verify_and_publish(tmp_path: Path, stem: str):
    """verify_only then publish_from for `data/<stem>_submission.json` on its recorded replies: (sealed bills, sent rows)."""
    runner = replay_runner(stem)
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
            "retiredSubmissionIds": [], "nextNumbers": {}, "publication": {"updatedAt": "2026-12-26T00:00:00.000Z"}},
        send_request=lambda payload: sent.append(payload) or {"snapshotId": "d" * 64, "alreadyPublished": False},
        local_archive_only=True)
    assert len(sent) == 1
    return v_doc["bills"], {(item["board"], item["delta"]): item for item in sent[0]["priced"]}


def test_pp_entry_publishes_the_kicked_full_run_its_verification_sealed(tmp_path: Path):
    bills, rows = verify_and_publish(tmp_path, "af_kick_pp")
    assert sorted(rows) == sorted([("pp", d) for d in DELTAS] + [("full", d) for d in DELTAS])
    for d in DELTAS:
        pp = rows[("pp", d)]
        assert pp["row"]["qubits"] == bills[f"pp/{d}"]["Q"] and pp["row"]["T"] == bills[f"pp/{d}"]["T"]
        assert pp["panel"]["shave"]["rustPrimitive"]["form"] == "AF-B2u"
        assert pp["panel"]["shave"]["rustPrimitive"]["sites"] < pp["panel"]["gateCounts"]["rotation"]
        full = rows[("full", d)]
        k = full["panel"]["fullRun"]["afPrimitive"]
        assert full["row"]["qubits"] == bills[f"full/{d}"]["Q"] == k["qubits"]
        assert full["row"]["T"] == bills[f"full/{d}"]["T"] == k["rankedT"]
        # The plain run stays the census: the kick adds its resident catalyst and its carries and removes every rotation.
        plain = full["panel"]["fullRun"]
        assert k["qubits"] == plain["qubits"] - plain["peakExtra"] + 2 + k["carries"] + k["catalystQubits"]
        assert k["rankedT"] < plain["T"] and full["panel"]["shave"]["qubits"] == plain["qubits"]


def test_ptp_entry_publishes_the_kick_on_the_three_operand_walk(tmp_path: Path):
    bills, rows = verify_and_publish(tmp_path, "af_kick_ptp")
    assert sorted(rows) == sorted(("ptp", d) for d in DELTAS)
    for d in DELTAS:
        item = rows[("ptp", d)]
        prim = item["panel"]["shave"]["rustPrimitive"]
        assert prim["form"] == "AF-B2u" and prim["transientQubits"] == 1 and prim["kickAnds"] > 0
        assert item["row"]["qubits"] == bills[f"ptp/{d}"]["Q"] == 3 * 2048 + 1 + prim["residentSlots"] + prim["carries"]
        assert item["row"]["T"] == bills[f"ptp/{d}"]["T"] == prim["rankedT"]
        # The kick form merges the walk's rotations; the plain walk stays the panel's census.
        assert prim["sites"] < item["panel"]["gateCounts"]["rotation"] and item["row"]["T"] < item["panel"]["T"]


def _full_bill():
    recorded = json.loads(gzip.decompress((DATA / "af_kick_pp_replay.json.gz").read_bytes()))
    for env, res in recorded.values():
        if res and (res.get("bill") or {}).get("kick", {}).get("form") == "b2u" and res["bill"].get("circuit") == "j5":
            if res["bill"].get("delta") == "1e-2":
                return res["bill"]
    raise AssertionError("no recorded B2u J5 bill")


def _plain_run(tmp_path: Path):
    _, rows = verify_and_publish(tmp_path, "af_kick_pp")
    run = copy.deepcopy(rows[("full", "1e-2")]["panel"]["fullRun"])
    run.pop("afPrimitive")
    return run


def test_a_kicked_run_bill_that_does_not_add_up_aborts_the_export(tmp_path: Path):
    bill, run = _full_bill(), _plain_run(tmp_path)
    export_site_v2.build_af_run_kick_block(run, bill, "1e-2")
    mutations = [
        lambda b: b["kick"].__setitem__("sites", b["kick"]["sites"] + 1),
        lambda b: b["parts"][0].__setitem__("base", b["parts"][0]["base"] + 1),
        lambda b: b["kick"].__setitem__("carries", b["kick"]["carries"] - 1),
        lambda b: b["phasePeaks"].__setitem__(1, b["phasePeaks"][1] - 1),
        lambda b: b.__setitem__("Q", b["Q"] - 1),
        lambda b: b["kick"].__setitem__("rounding_share", "1/100000000000000"),
        lambda b: b["parts"].pop(0),
        lambda b: b.__setitem__("primitive", None),
    ]
    for mutate in mutations:
        b = copy.deepcopy(bill)
        mutate(b)
        with pytest.raises((RuntimeError, KeyError, TypeError, AttributeError)):
            export_site_v2.build_af_run_kick_block(run, b, "1e-2")
