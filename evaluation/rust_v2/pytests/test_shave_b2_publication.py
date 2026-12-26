"""An ancilla-free catalytic-b2 submission, through the intake and the publication path, on the pinned verifier's replies.

The replies are the verifier's own (`data/shave_b2_replay.json.gz`, keyed by the canonical request; the circuit IR is
supplied as in the compose replay). The entry is the one `test_shave_b3_publication` submits, with `catalytic-b2`
selected on the PhaseProduct board: there the primitive is the walk's own B2u kick form (ForShor
`KickForm.formOf .catalyticB2 = formOf .rossSelinger .uniform = .b2u`), which spends one kick on each pair parity and
one on each qubit's merged phase where the plain walk spends three rotations on each controlled phase. It is funded at
every preset, so all four publish; the panel stays the plain walk's census with the kick's price beside it
(`shave.rustPrimitive`).
"""
from __future__ import annotations

import copy
import gzip
import json
from pathlib import Path
from typing import Any, Dict

import test_rust_v2 as base  # noqa: E402  (same directory; sets sys.path for the intake modules)
import epoch_rust  # noqa: E402
import export_site_v2  # noqa: E402
import intake_rust  # noqa: E402

DATA = Path(__file__).resolve().parent / "data"
DELTAS = ("1e-2", "3e-4", "1e-4", "1e-6")


def _replay_runner():
    recorded = json.loads(gzip.decompress((DATA / "shave_b2_replay.json.gz").read_bytes()))

    def runner(_binary: Path, payload: Dict[str, Any], _catalog: Path | None = None):
        key = epoch_rust.sha256_canonical(payload)
        assert key in recorded, f"no recorded ForShor-Rust reply for {payload.get('board')} request {key[:12]}"
        env, res = copy.deepcopy(recorded[key])
        if res is None:
            raise export_site_v2.ForShorRefusal.from_envelope(env, payload)
        res.setdefault("circuit_ir", base._sample_circuit_ir())
        return env, res

    return runner


def test_catalytic_b2_entry_publishes_its_kick_form_at_every_preset(tmp_path: Path):
    runner = _replay_runner()
    src = tmp_path / "policy.json"
    src.write_bytes((DATA / "shave_b2_submission.json").read_bytes())
    dummy_bin = tmp_path / "forshor"
    dummy_bin.write_bytes(b"replayed-binary")

    # 1. Intake.
    v_out, r_out = tmp_path / "v.json", tmp_path / "r.json"
    res = intake_rust.verify_only(source_path=src, binary=dummy_bin, login="alice", verification_out=v_out,
                                  result_out=r_out, runner=runner)
    assert res["verified"] is True and res["policy"]["boards"] == ["pp", "full"]
    v_doc = json.loads(v_out.read_text(encoding="utf-8"))
    bills = v_doc["bills"]
    assert sorted(bills) == sorted([f"pp/{d}" for d in DELTAS] + [f"full/{d}" for d in DELTAS])
    pp = [bills[f"pp/{d}"] for d in DELTAS]
    assert all(b["state"] == "native_product" for b in pp)
    # One kick per pair parity and one per qubit's merged phase against three rotations a controlled phase: the walk's
    # own census alone would cost the plain walk's 362,633,484.8 T at 1e-2.
    assert pp[0]["T"] < 2e8 and [b["T"] for b in pp] == sorted(b["T"] for b in pp)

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
    rows = {(item["board"], item["delta"]): item for item in sent[0]["priced"]}
    assert sorted(rows) == sorted([(b, d) for b in ("full", "pp") for d in DELTAS])

    for d in DELTAS:
        item = rows[("pp", d)]
        bill = bills[f"pp/{d}"]
        prim = item["panel"]["shave"]["rustPrimitive"]
        assert item["row"]["T"] == bill["T"] and item["row"]["qubits"] == bill["Q"]
        assert item["row"].get("tKind") != "expected"
        assert prim["backend"] == "catalytic-b2" and prim["form"] == "AF-B2u" and prim["tKind"] == "deterministic"
        assert prim["rankedT"] == bill["T"] and prim["qubits"] == bill["Q"]
        assert prim["sites"] < item["panel"]["gateCounts"]["rotation"]
        assert prim["phaseT"] == prim["sites"] * (4 * prim["residentSlots"] + 1)
        assert item["panel"]["T"] > item["row"]["T"]                 # the kick is the saving, not a surcharge
        assert "rustPrimitive" not in rows[("full", d)]["panel"]["shave"]
