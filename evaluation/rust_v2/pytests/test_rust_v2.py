"""Comprehensive unit, negative-control, and dual-format tests for `evaluation/rust_v2/`
and the ForShor-Rust intake, verifier, environment, and archive parity pipeline.
"""
from __future__ import annotations

import copy
import hashlib
import io
import json
import math
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import tarfile
import tempfile
from typing import Any, Dict, Tuple

import pytest

sys.dont_write_bytecode = True

REPO_ROOT = Path(__file__).resolve().parents[3]
EVAL_DIR = REPO_ROOT / "evaluation"
RUST_V2_DIR = EVAL_DIR / "rust_v2"
# Main's pin before the v1.1.0 move (epoch ea4e888f79dda488 = v1.0.1, served by its compatible verifier v1.0.3, which
# supersedes v1.0.2), frozen so the compatible-release machinery keeps its tests after the live pin names a release with no
# compatible verifier. Its parity reports stay committed beside the live pin (evaluation/rust_v2/data/).
V103_PIN_FIXTURE = Path(__file__).resolve().parent / "data" / "pin-epoch-ea4e888f-v1.0.1-verifier-v1.0.3.json"
SCRIPTS_DIR = REPO_ROOT / "scripts"
SCRIPTS_CI_DIR = SCRIPTS_DIR / "ci"

for _p in (str(REPO_ROOT), str(EVAL_DIR), str(RUST_V2_DIR), str(SCRIPTS_DIR), str(SCRIPTS_CI_DIR)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import archive_policy  # noqa: E402
import epoch_rust  # noqa: E402
import export_site_v2  # noqa: E402
import intake_rust  # noqa: E402
import legacy_lean_bridge  # noqa: E402
import policy_verifier  # noqa: E402
import qualtran_crosscheck  # noqa: E402
import replay_archive_parity  # noqa: E402
import rust_environment  # noqa: E402
import rust_verifier  # noqa: E402


# ---------------------------------------------------------------- helpers & fixtures
def _sample_pp_submission(*, overflow: str = "grow", sliced: bool = False, phase_entry: str | None = None) -> Dict[str, Any]:
    doc: Dict[str, Any] = {
        "schema": "forshor-rust.submission/v1",
        "board": "full" if phase_entry else "pp",
        "title": "Test PP k=3/k=2 submission",
        "request": {
            "mode": "PhaseProduct",
            "bands": [
                {
                    "threshold": 40,
                    "k": 3,
                    "points": [[False, 0], [False, -1], [False, 1], [False, -2], [False, 2]],
                    "ops": [
                        [4, 0],
                        [3, 0, 1, 1, 0], [3, 0, 2, 0, 0], [4, 0],
                        [3, 0, 2, 1, 0], [3, 0, 1, 0, 0], [3, 0, 1, 0, 0], [3, 0, 2, 0, 0], [4, 0],
                        [3, 0, 2, 1, 0], [3, 0, 1, 1, 0], [3, 0, 1, 1, 1], [3, 0, 2, 0, 2], [4, 0],
                        [3, 0, 2, 1, 2], [3, 0, 1, 0, 1], [3, 0, 1, 0, 1], [3, 0, 2, 0, 2], [4, 0],
                        [3, 0, 2, 1, 2], [3, 0, 1, 1, 1],
                    ],
                },
                {
                    "threshold": 14,
                    "k": 2,
                    "points": [[False, 0], [False, -1], [False, 1]],
                    "ops": [
                        [4, 0], [2, 1], [3, 0, 1, 0, 0],
                        [4, 0], [2, 1], [3, 0, 1, 0, 0], [3, 0, 1, 0, 0],
                        [4, 0], [3, 0, 1, 1, 0],
                    ],
                },
            ],
            "exact_widths": True,
            "scratch_negation": False,
            "overflow": overflow,
        },
        "submitted": {},
    }
    if sliced:
        doc["request"]["sliced_add"] = True
    if phase_entry:
        doc["phaseProductEntry"] = phase_entry
    return doc


def _sample_ptp_submission() -> Dict[str, Any]:
    return {
        "schema": "forshor-rust.submission/v1",
        "board": "ptp",
        "title": "Test PTP k=2 submission",
        "request": {
            "mode": "PhaseTripleProduct",
            "bands": [
                {
                    "threshold": 14,
                    "k": 2,
                    "points": [[False, 0], [False, -1], [False, 1], [True, 0]],
                    "ops": [
                        [4, 0], [4, 1], [3, 0, 1, 0, 0], [4, 0],
                        [3, 0, 1, 1, 1], [4, 0], [3, 0, 1, 0, 0],
                    ],
                }
            ],
            "exact_widths": True,
            "scratch_negation": False,
            "overflow": "grow",
        },
        "submitted": {},
    }


def _sample_circuit_ir(*, engine_id: str = "forshor-rust-pp-test") -> Dict[str, Any]:
    ops = [
        qualtran_crosscheck.make_quantum_op_ir(
            "stage1_window0_rns_mul", "w0_absorb", 64, "acc",
            repeat_count=1, toffoli_and_each=0, rotations_each=0, live_ancilla_peak=0,
        ),
        qualtran_crosscheck.make_quantum_op_ir(
            "cuccaro_add", "toom_add", 64, "acc", ctrl0_reg="ctrl0",
            repeat_count=10, toffoli_and_each=126, rotations_each=0, live_ancilla_peak=32,
        ),
        qualtran_crosscheck.make_quantum_op_ir(
            "ordered_two_ctrl_mod_step", "mod_step", 64, "acc",
            ctrl0_reg="c0", ctrl1_reg="c1",
            repeat_count=4, toffoli_and_each=2, rotations_each=0, live_ancilla_peak=16,
            ordered_ctrl_sense="c0_then_c1",
        ),
        qualtran_crosscheck.make_quantum_op_ir(
            "semiclassical_qft", "readout_qft", 64, "exp",
            repeat_count=1, toffoli_and_each=0, rotations_each=63, live_ancilla_peak=0,
            ordered_ctrl_sense="none", under_coherent_control=False,
        ),
    ]
    return qualtran_crosscheck.build_circuit_ir(engine_id, persistent_qubits=4096, t_per_rot=50, ops=ops)


def _mock_forshor_runner(
    *,
    include_circuit_ir: bool = True,
    edition: str = "e" * 64,
    echo_adder: bool = True,
) -> export_site_v2.CliRunner:
    """Deterministic in-process mock of `forshor --clean --envelope-v2` matching exact panel math."""
    sample_ir = _sample_circuit_ir() if include_circuit_ir else None

    def _run(_binary: Path, payload: Dict[str, Any], _catalog: Path | None = None) -> Tuple[Dict[str, Any], Dict[str, Any]]:
        board = payload["board"]
        req = payload["request"]
        delta = payload.get("delta", "1e-2")
        delta_val = export_site_v2.DELTA_VALUES[delta]
        compiled = export_site_v2.CompiledPolicy(req, title="mock")
        in_sha = epoch_rust.sha256_canonical(payload)

        if board in ("pp", "ptp"):
            if compiled.shave:
                rots = 12000
                tof = 8000
                base_t = 4 * tof
                eps = 0.5 * delta_val / rots
                rate = max(1.0, export_site_v2.ross_selinger_t(eps))
                tot_t = base_t + rots * rate
                q_val = 6144 if board == "ptp" else 4096
                bill: Dict[str, Any] = {
                    "Q": q_val,
                    "T": tot_t,
                    "base": base_t,
                    "rotation_eps": eps,
                    "ts_per_rotation": rate,
                    "counts": {
                        "toffoli": tof,
                        "and": 0,
                        "rotation": rots,
                        "clifford": 0,
                        "cnot": 4000,
                        "measurement": 0,
                    },
                }
            else:
                # Trace exact grow counts so export_site_v2.trace_levels_grow agrees identically: by the v1.1.0 law of the
                # declared adder when the mock echoes it (as ForShor-Rust >= v1.1.0 does), else by the pre-v1.1.0 law.
                law = (export_site_v2.GateLaw(export_site_v2.declared_adder(req)) if echo_adder
                       else export_site_v2.LEGACY_GATE_LAW)
                w = 2048
                nodes = 1
                total_tof = 0
                total_and = 0
                while True:
                    sel = compiled.select_band(w)
                    if sel is None:
                        tl, al, rl = export_site_v2._tariff_leaf(w, compiled.triple)
                        total_tof += nodes * tl
                        total_and += nodes * al
                        rots = nodes * rl
                        break
                    rec, cw = sel
                    k = rec["k"]
                    children = (3 * k - 2) if compiled.triple else (2 * k - 1)
                    t_node = 0
                    a_node = 0
                    for op in rec["wireOps"]:
                        if op[0] == 2:
                            t_node += law.negation(cw, compiled.scratch)
                        elif op[0] == 3:
                            a_node += law.add(cw, op[4], compiled.sliced)
                    total_tof += nodes * compiled.sides * t_node
                    total_and += nodes * compiled.sides * a_node
                    nodes *= children
                    w = cw
                base_t = 4 * (total_tof + total_and)
                eps = 0.5 * delta_val / rots
                rate = max(1.0, export_site_v2.ross_selinger_t(eps))
                tot_t = float(base_t) + rots * rate
                q_val = 6500 if board == "ptp" else 4400
                bill = {
                    "Q": q_val,
                    "T": tot_t,
                    "T_num": str(int(round(tot_t * 1000))),
                    "T_den": "1000",
                    "base_T": base_t,
                    "toffoli": total_tof,
                    "and": total_and,
                    "rotations": rots,
                }
                if echo_adder:
                    bill["adder"] = law.adder
        else:
            # Full order finding mock matching coherent baseline + semiclassical readout math
            widths = {"xW": 4095, "yW": 2048, "workW": 2347, "scratchW": 4398}
            iqft_base = 100_000
            iqft_rots = 200_000
            core_base = 5_000_000
            core_rots = 1_000_000
            is_semi = (payload.get("submitted") or {}).get("submitted_readout") == "semiclassical"
            if is_semi:
                base_t = core_base
                rots = core_rots + (widths["xW"] - 1)
                peak_extra = 250
                q_val = 1 + (widths["yW"] + 1) + widths["workW"] + widths["scratchW"] + 1 + peak_extra
            else:
                base_t = core_base + iqft_base
                rots = core_rots + iqft_rots
                peak_extra = 300
                q_val = widths["xW"] + (widths["yW"] + 1) + widths["workW"] + widths["scratchW"] + 1 + peak_extra
            eps = 0.5 * delta_val / rots
            rate = max(1.0, export_site_v2.ross_selinger_t(eps))
            tot_t = float(base_t) + rots * rate
            bill = {
                "Q": q_val,
                "T": tot_t,
                "T_num": str(int(round(tot_t * 1000))),
                "T_den": "1000",
                "base_T": base_t,
                "rotations": rots,
                "peak_extra": peak_extra,
                "widths": widths,
                "parts": [
                    {"site": "qft", "xw": widths["xW"], "zw": 0, "count": 1, "base": iqft_base, "rotations": iqft_rots, "description": "exponent IQFT"},
                    {"site": "balanced_phase_product", "xw": widths["workW"] + 1, "zw": widths["yW"] + 2, "count": 4095, "base": core_base, "rotations": core_rots, "description": "step2 product"},
                ],
            }

        res: Dict[str, Any] = {
            "ok": True,
            "state": "verified",
            "edition": edition,
            "input_sha256": in_sha,
            "profile": f"ForShor-Rust/v1.1.0@{edition[:8]}:183ae1ce:{delta}",
            "binding_sha256": hashlib.sha256(f"{board}:{delta}:{in_sha}".encode()).hexdigest(),
            "bill": bill,
        }
        if sample_ir is not None:
            res["circuit_ir"] = sample_ir
        env = {
            "schema": "forshor.envelope/v2",
            "ok": True,
            "board": board,
            "status": "verified",
            "c_post": "UNPRICED",
            "assurance_grade": "S5",
            "cost_basis": "FIT",
            "edition": edition,
            "input_sha256": in_sha,
            "profile": "ForShor-Rust/v1.1.0",
            "used_fallback": False,
            "result": res,
        }
        return env, res

    return _run


def _write_mock_forshor_executable(
    path: Path,
    *,
    commit: str | None = "0" * 40,
    edition: str = "e" * 64,
    bad_provenance: bool = False,
    version: str | None = None,
) -> Path:
    """Create a runnable mock `forshor` CLI executable implementing `--provenance` and `--clean --envelope-v2`
    (its version is the live pin's unless given)."""
    ver_str = "9.9.9" if bad_provenance else (version or str(epoch_rust.load_pin()["version"]))
    verus_cnt = 15 if bad_provenance else 16
    prov_lines = [
        '        "repo": "https://github.com/zapatacomputing/ForShor-Rust",',
        f'        "version": {ver_str!r},',
        f'        "edition": {edition!r},',
        f'        "verus_crates": {verus_cnt},',
        '        "s5_kernels": 6,',
        '        "boards": ["pp", "ptp", "full"],',
    ]
    if commit is not None:
        prov_lines.append(f'        "git_commit": {commit!r},')
    prov_body = "\n".join(prov_lines)
    script = f"""#!{sys.executable}
import hashlib, json, math, sys
sys.dont_write_bytecode = True
sys.path.insert(0, {str(RUST_V2_DIR)!r})
sys.path.insert(0, {str(RUST_V2_DIR / 'pytests')!r})

if "--provenance" in sys.argv:
    prov = {{
{prov_body}
    }}
    print(json.dumps(prov, sort_keys=True))
    sys.exit(0)

import test_rust_v2
runner = test_rust_v2._mock_forshor_runner(include_circuit_ir=True, edition={edition!r})
line = sys.stdin.readline()
payload = json.loads(line)
env, _ = runner(None, payload, None)
print(json.dumps(env, sort_keys=True))
"""
    path.write_text(script, encoding="utf-8")
    path.chmod(stat.S_IRUSR | stat.S_IWUSR | stat.S_IXUSR)
    return path


# ---------------------------------------------------------------- 1. Pin & rust_environment
def test_pin_descriptor_contents_and_s5_modules():
    """The pin names ForShor-Rust v1.1.0: its commit, the edition the binary itself reports (--version, --provenance and
    every reply) and the build's staged sources, filled from the release build. Values only the published release can
    supply are owner placeholders, listed in `ownerPlaceholders`, flagged `sha256Placeholder` per target so the installer
    refuses to download against them, and refused by the epoch migration (scripts/ci/migrate_epoch.py)."""
    pin = epoch_rust.load_pin()
    assert pin["schema"] == "forshor-rust.pin/v1"
    assert pin["repo"] == "https://github.com/zapatacomputing/ForShor-Rust"
    assert pin["version"] == "1.1.0"
    assert pin["releaseTag"] == "v1.1.0"
    assert pin["verus"] == "0.2026.12.13.c2ee748"
    assert pin["verusCrates"] == 16
    assert pin["lean"] == "leanprover/lean4:v4.36.0"
    assert pin["legacyEpoch"] == "ab1f8887b1b50e56"
    assert re.fullmatch(r"[0-9a-f]{40}", pin["commit"])
    assert re.fullmatch(r"[0-9a-f]{64}", pin["edition"]) and re.fullmatch(r"[0-9a-f]{64}", pin["d1SourcesSha256"])
    assert pin["edition"] != pin["d1SourcesSha256"]
    # v1.1.0 descends from v1.0.3 and keeps quotient_stream's verified lowering: its edition is in the priced set.
    assert pin["edition"] in epoch_rust.QUOTIENT_STREAM_PRICED_EDITIONS
    assert pin["provenanceCheck"]["expectedVersion"] == "1.1.0"
    # v1.1.0 re-prices the board (the adder law and the one-qubit negation table), so it is the epoch-defining release,
    # not a compatible verifier of the v1.0.1 epoch.
    assert "verifier" not in pin
    assert set(pin["targets"].keys()) == {
        "x86_64-unknown-linux-gnu",
        "aarch64-apple-darwin",
    }
    placeholders = set(pin.get("ownerPlaceholders") or ())
    for triple, spec in pin["targets"].items():
        assert spec["url"] == (
            f"https://github.com/zapatacomputing/ForShor-Rust/releases/download/v1.1.0/"
            f"forshor-rust-v1.1.0-{triple}.tar.gz"
        )
        for field in ("tarballSha256", "binarySha256"):
            if f"targets.{triple}.{field}" in placeholders:
                assert spec.get("sha256Placeholder") is True and str(spec[field]).startswith("OWNER-PLACEHOLDER")
            else:
                assert re.fullmatch(r"[0-9a-f]{64}", spec[field])
        if spec.get("sha256Placeholder"):
            with pytest.raises(rust_environment.RustEnvironmentError):
                rust_environment.install_pinned_binary(dest_dir=Path(tempfile.mkdtemp()) / "inst", target=triple,
                                                       downloader=lambda *_: pytest.fail("a placeholder pin must not download"))
    for key in placeholders:
        node = pin
        for part in key.split("."):
            node = node[part]
        assert node is True or str(node).startswith("OWNER-PLACEHOLDER"), key

    crates = {k["crate"]: k["sfCheckModule"] for k in pin["s5Kernels"]}
    assert crates == {
        "order_finding_s5": "OrderFindingS5",
        "gadget_dag_core": "GadgetDagCore",
        "f2_phase_verus": "F2PhaseVerus",
        "rns_arith_s5_core": "RnsArithS5Core",
        "forshor-kernel-op-ir": "SFCheck_1cfce483",
        "forshor-kernel-toomcook-fast": "SFCheck_7af78413",
    }
    kernel_shas = {k["crate"]: k["sourceSha256"] for k in pin["s5Kernels"]}
    assert kernel_shas == {
        "order_finding_s5": "5f0cb4fb486485ab7a550f33cb389d4ea4831699b5b99fca47e36e07745dc027",
        "gadget_dag_core": "d7f4816a3e21339b6ccc4efbf72f173171c600ccc4317bef41d897bc06a9c83c",
        "f2_phase_verus": "97f6dd1e030483ae4f358cd860f5f68648c6596967029e169164ad34f28970ee",
        "rns_arith_s5_core": "c6c05c08fde90a099411c489e1f1539a61943b1efe9133890abf3a96013a83d4",
        "forshor-kernel-op-ir": "c5bd56cbfbe6a35bd400e65baef4ac106966d977f98a4a46b49710d3f1e58bb1",
        "forshor-kernel-toomcook-fast": "dfb0fdf73698c233b6636c283c86703738190b3cdb7dc5504cae399b2473f38a",
    }
    op_ir_entry = next(k for k in pin["s5Kernels"] if k["crate"] == "forshor-kernel-op-ir")
    assert op_ir_entry["sfCheckLogSha256"] == "abc304adcf5ce7aa42a97e261a6a0ef32c8d0ea6876a3dba49acd2746954bad8"
    assert op_ir_entry["theorems"] == 40
    assert all(k["sorryCount"] == 0 for k in pin["s5Kernels"])


def test_canonical_and_starter_pin_files_in_sync():
    """Canonical pin and starter-pack pin use distinct schemas and stay 100% synced."""
    sys.path.insert(0, str(EVAL_DIR / "starter"))
    import build_starter_pack

    # The pack ships the release CI runs (the compatible verifier when the pin names one).
    canonical = epoch_rust.verifier_view(epoch_rust.load_pin())
    starter_pin = json.loads((EVAL_DIR / "starter" / "pack" / "forshor-rust.pin.json").read_text(encoding="utf-8"))
    assert canonical["schema"] == "forshor-rust.pin/v1"
    assert starter_pin["schema"] == "forshor-rust.starter-pin/v1"
    assert starter_pin == build_starter_pack.project_starter_pin(epoch_rust.load_pin())
    assert starter_pin["repo"] == canonical["repo"]
    assert starter_pin["release"] == f"v{canonical['version']}"
    assert starter_pin["commit"] == canonical["commit"]
    assert starter_pin["edition"] == canonical["edition"]
    assert starter_pin["d1_sources_sha256"] == canonical["d1SourcesSha256"]
    assert set(starter_pin["targets"].keys()) == set(canonical["targets"].keys())
    for triple, c_spec in canonical["targets"].items():
        s_spec = starter_pin["targets"][triple]
        assert s_spec["asset"] == f"forshor-rust-v{canonical['version']}-{triple}.tar.gz"
        assert f"{starter_pin['release_base_url']}/{s_spec['asset']}" == c_spec["url"]
        assert s_spec["tarball_sha256"] == c_spec["tarballSha256"]
        assert s_spec["binary_sha256"] == c_spec["binarySha256"]


def test_rust_environment_refuses_unpinned_and_verifies_real_tarball(tmp_path: Path):
    # Refuses unlisted target fail-closed
    with pytest.raises(rust_environment.RustEnvironmentError, match="not in pin targets"):
        rust_environment.install_pinned_binary(dest_dir=tmp_path / "inst", target="riscv64gc-unknown-linux-gnu")

    # Build a mock binary & tarball, compute real SHA-256s, and verify full install + cache hit!
    commit = "1" * 40
    edition = "2" * 64
    bin_src = _write_mock_forshor_executable(tmp_path / "forshor", commit=commit, edition=edition)
    bin_sha = rust_environment.sha256_file(bin_src)

    tar_path = tmp_path / "forshor-release.tar.gz"
    with tarfile.open(tar_path, "w:gz") as tf:
        tf.add(bin_src, arcname="forshor")
    tar_sha = rust_environment.sha256_file(tar_path)

    triple = rust_environment.detect_target_triple()
    pin = copy.deepcopy(epoch_rust.load_pin())
    pin.pop("verifier", None)  # this pin defines another epoch; the live pin's compatible release is not one of its
    pin["commit"] = commit
    pin["edition"] = edition
    pin["targets"][triple] = {
        "url": f"https://github.com/zapatacomputing/ForShor-Rust/releases/download/v1.0.0/forshor-rust-v1.0.0-{triple}.tar.gz",
        "tarballSha256": tar_sha,
        "binaryPath": "forshor",
        "binarySha256": bin_sha,
    }
    pin_file = tmp_path / "pin.json"
    pin_file.write_text(json.dumps(pin), encoding="utf-8")

    # Refuses unpinned target checksum fail-closed
    unpinned = copy.deepcopy(pin)
    unpinned["targets"][triple]["tarballSha256"] = "UNPINNED_TARGET"
    unpinned["targets"][triple]["binarySha256"] = "UNPINNED_TARGET"
    unpinned_file = tmp_path / "unpinned.json"
    unpinned_file.write_text(json.dumps(unpinned), encoding="utf-8")
    with pytest.raises(rust_environment.RustEnvironmentError, match="not a valid 64-hex SHA-256"):
        rust_environment.install_pinned_binary(pin_path=unpinned_file, dest_dir=tmp_path / "inst_unpinned", target=triple)

    def fake_download(_url: str, dest: Path) -> None:
        dest.write_bytes(tar_path.read_bytes())

    dest_dir = tmp_path / "installed"
    res = rust_environment.install_pinned_binary(
        pin_path=pin_file, dest_dir=dest_dir, target=triple, downloader=fake_download
    )
    assert res["source"] == "release"
    assert res["binarySha256"] == bin_sha
    assert res["provenance"]["verus_crates"] == 16
    assert res["provenance"]["s5_kernels"] == 6

    # Second call hits cache with zero download!
    def fail_download(_url: str, _dest: Path) -> None:
        raise AssertionError("should have hit cache")

    res2 = rust_environment.install_pinned_binary(
        pin_path=pin_file, dest_dir=dest_dir, target=triple, downloader=fail_download
    )
    assert res2["source"] == "cache"

    # Negative: tampered tarball SHA-256 rejected
    pin_bad = copy.deepcopy(pin)
    pin_bad["targets"][triple]["tarballSha256"] = "f" * 64
    pin_bad_file = tmp_path / "pin_bad.json"
    pin_bad_file.write_text(json.dumps(pin_bad), encoding="utf-8")
    with pytest.raises(rust_environment.RustEnvironmentError, match="tarball SHA-256 mismatch"):
        rust_environment.install_pinned_binary(
            pin_path=pin_bad_file, dest_dir=tmp_path / "bad_inst", target=triple, downloader=fake_download
        )

    # Negative: bad --provenance rejected
    bad_bin = _write_mock_forshor_executable(tmp_path / "forshor_bad", commit=commit, edition=edition, bad_provenance=True)
    with pytest.raises(rust_environment.RustEnvironmentError, match="provenance version mismatch"):
        rust_environment.verify_provenance(bad_bin, pin)

    # Real `forshor --provenance` omits `git_commit` (content-addressed edition only):
    # MUST pass strict pin verification!
    content_addr_bin = _write_mock_forshor_executable(tmp_path / "forshor_content_addr", commit=None, edition=edition)
    prov_ok = rust_environment.verify_provenance(content_addr_bin, pin)
    assert "git_commit" not in prov_ok
    assert prov_ok["edition"] == edition
    assert prov_ok["boards"] == ["pp", "ptp", "full"]

    # Negative: edition mismatch is still rejected when git_commit is absent
    bad_ed_bin = _write_mock_forshor_executable(tmp_path / "forshor_bad_ed", commit=None, edition="9" * 64)
    with pytest.raises(rust_environment.RustEnvironmentError, match="provenance edition mismatch"):
        rust_environment.verify_provenance(bad_ed_bin, pin)

    # Negative: when git_commit IS present and mismatches, it is rejected
    bad_commit_bin = _write_mock_forshor_executable(tmp_path / "forshor_bad_commit", commit="f" * 40, edition=edition)
    with pytest.raises(rust_environment.RustEnvironmentError, match="provenance git_commit mismatch"):
        rust_environment.verify_provenance(bad_commit_bin, pin)

    # `verify-binary` fails closed on unpinned target checksum unless --allow-placeholder is passed
    unpinned_pin = copy.deepcopy(pin)
    unpinned_pin["commitPlaceholder"] = True
    unpinned_pin["editionPlaceholder"] = True
    unpinned_pin["targets"][triple]["sha256Placeholder"] = True
    unpinned_pin["targets"][triple]["binarySha256"] = "UNPINNED_TARGET"
    unpinned_pin_file = tmp_path / "unpinned_pin.json"
    unpinned_pin_file.write_text(json.dumps(unpinned_pin), encoding="utf-8")
    assert rust_environment.main([
        "verify-binary", "--pin", str(unpinned_pin_file), "--binary", str(content_addr_bin), "--target", triple,
    ]) == 1
    assert rust_environment.main([
        "verify-binary", "--pin", str(unpinned_pin_file), "--binary", str(content_addr_bin), "--target", triple, "--allow-placeholder",
    ]) == 0
    # Real pin passes verify-binary without --allow-placeholder
    assert rust_environment.main(["verify-binary", "--pin", str(pin_file), "--binary", str(bin_src), "--target", triple]) == 0
    # Mismatched binary against real pin fails closed
    assert rust_environment.main(["verify-binary", "--pin", str(pin_file), "--binary", str(content_addr_bin), "--target", triple]) == 1
    # Mismatched binary against repo's stamped x86_64-unknown-linux-gnu and aarch64-apple-darwin pins fails closed
    assert rust_environment.main(["verify-binary", "--binary", str(content_addr_bin), "--target", "x86_64-unknown-linux-gnu"]) == 1
    assert rust_environment.main(["verify-binary", "--binary", str(content_addr_bin), "--target", "aarch64-apple-darwin"]) == 1


# ---------------------------------------------------------------- 2. epoch_rust determinism & seeding
def test_epoch_rust_determinism_and_epoch_input_seeding():
    m1 = epoch_rust.forshor_rust_model(commit="a" * 40, edition="b" * 64)
    m2 = epoch_rust.forshor_rust_model(commit="a" * 40, edition="b" * 64)
    assert m1 == m2
    assert m1["id"] == "forshor-rust-v1"
    assert m1["legacyEpoch"] == "ab1f8887b1b50e56"
    e1 = epoch_rust.rust_epoch_of(m1)
    assert len(e1) == 16 and e1 == epoch_rust.epoch_of(m2)
    assert e1 != epoch_rust.LEGACY_EPOCH

    m3 = epoch_rust.forshor_rust_model(commit="c" * 40, edition="b" * 64)
    assert epoch_rust.rust_epoch_of(m3) != e1

    # Seed from legacy snapshot
    old_ep = epoch_rust.LEGACY_EPOCH
    legacy_snap = {
        "rows": {
            "pp/1e-2": [
                {
                    "rowId": "row1",
                    "origin": "submission",
                    "name": "alice_sub1",
                    "T": 12345.0,
                    "qubits": 4400,
                    "detail": f"/results/v2/e/{old_ep}/policies/row1/pp-1e-2.json",
                }
            ]
        },
        "benchmarks": {"pp/1e-2": []},
        "submissions": [{"id": "row1", "contributors": [{"githubLogin": "alice"}]}],
        "charts": {
            f"/results/v2/e/{old_ep}/library/chart/pp-1e-2.json": {
                "schema": "forshor.chart/v2",
                "epoch": old_ep,
                "board": "pp",
                "delta": "1e-2",
                "series": {},
            }
        },
        "panels": {
            f"/results/v2/e/{old_ep}/policies/row1/pp-1e-2.json": {
                "schema": "forshor.policy/v2",
                "epoch": old_ep,
                "rowId": "row1",
                "board": "pp",
                "delta": "1e-2",
                "T": 12345.0,
                "agree": True,
                "engine2T": 12345.0,
                "verification": {"stoMirror": {"harness": "check_banded_policy"}, "forshorPolicy": None},
                "costCheck": {"claim": "counted-in-python-not-proved-in-lean", "engines": ["tcost", "forshor_qualtran"], "agree": True},
                "fullRun": {"qft": {"epoch": old_ep}, "readoutQft": {"epoch": old_ep}, "hybrid": {"epoch": old_ep}, "aqft": {"epoch": old_ep}},
            }
        },
    }
    seeded = epoch_rust.seed_epoch_input_from_snapshot(
        legacy_snap,
        model=m1,
        archive_commit="1" * 40,
        publisher_commit="2" * 40,
        updated_at="2026-12-22T12:00:00Z",
    )
    assert seeded["schema"] == "forshor.epoch-input/v2"
    assert seeded["model"] == m1
    assert len(seeded["sourceDigest"]) == 64
    new_detail = f"/results/v2/e/{e1}/policies/row1/pp-1e-2.json"
    assert seeded["rows"]["pp/1e-2"][0]["detail"] == new_detail
    assert seeded["rows"]["pp/1e-2"][0]["trust"] == {
        "stoMirror": "none",
        "forshorPolicy": "none",
        "cost": "verus-rust-and-qualtran",
        "forshorRust": "verified-s5",
    }
    migrated_panel = seeded["panels"][new_detail]
    assert migrated_panel["epoch"] == e1
    assert migrated_panel["verification"]["stoMirror"] is None
    assert migrated_panel["verification"]["forshorPolicy"] is None
    assert migrated_panel["verification"]["forshorRust"]["edition"] == m1["forshorRust"]["edition"]
    assert migrated_panel["costCheck"]["claim"] == "verus-rust-and-qualtran"
    assert migrated_panel["costCheck"]["circuitIrSha256"] == migrated_panel["verification"]["forshorRust"]["circuitIrSha256"]
    for nk in ("qft", "readoutQft", "hybrid", "aqft"):
        assert migrated_panel["fullRun"][nk]["epoch"] == e1
    assert seeded["submissions"][0]["verification"] == migrated_panel["verification"]
    assert seeded["charts"][f"/results/v2/e/{e1}/library/chart/pp-1e-2.json"]["epoch"] == e1


# ---------------------------------------------------------------- 3. Strict JSON negative controls
def test_strict_submission_json_accepts_valid_and_rejects_adversarial():
    valid = _sample_pp_submission()
    parsed = intake_rust.parse_strict_submission_json(json.dumps(valid).encode("utf-8"))
    assert parsed["board"] == "pp"
    assert parsed["request"]["mode"] == "PhaseProduct"

    # Unknown top-level key
    bad_top = copy.deepcopy(valid)
    bad_top["smuggled"] = 1
    with pytest.raises(intake_rust.StrictSubmissionError, match="unknown top-level"):
        intake_rust.parse_strict_submission_json(json.dumps(bad_top).encode("utf-8"))

    # Unknown request key
    bad_req = copy.deepcopy(valid)
    bad_req["request"]["c_post"] = "UNPRICED"
    with pytest.raises(intake_rust.StrictSubmissionError, match="request contains unknown"):
        intake_rust.parse_strict_submission_json(json.dumps(bad_req).encode("utf-8"))

    # Floating-point literal rejected
    float_json = json.dumps(valid).replace('"threshold": 40', '"threshold": 40.0').encode("utf-8")
    with pytest.raises(intake_rust.StrictSubmissionError, match="floating-point"):
        intake_rust.parse_strict_submission_json(float_json)

    # Scientific notation float literal rejected
    sci_json = json.dumps(valid).replace('"threshold": 40', '"threshold": 4e1').encode("utf-8")
    with pytest.raises(intake_rust.StrictSubmissionError, match="floating-point"):
        intake_rust.parse_strict_submission_json(sci_json)

    # Duplicate keys rejected
    dup_json = b'{"board": "pp", "board": "ptp", "request": {}}'
    with pytest.raises(intake_rust.StrictSubmissionError, match="duplicate JSON"):
        intake_rust.parse_strict_submission_json(dup_json)

    # Oversized (> 2 MiB) rejected BEFORE stripping/parsing
    oversized = b"{" + b" " * intake_rust.MAX_SUBMISSION_BYTES + b"}"
    with pytest.raises(intake_rust.StrictSubmissionError, match="2 MiB"):
        intake_rust.parse_strict_submission_json(oversized)
    oversized_ws = b" " * (intake_rust.MAX_SUBMISSION_BYTES + 1)
    with pytest.raises(intake_rust.StrictSubmissionError, match="2 MiB"):
        intake_rust.parse_strict_submission_json(oversized_ws)

    # Non-descending thresholds rejected
    bad_thresh = copy.deepcopy(valid)
    bad_thresh["request"]["bands"][1]["threshold"] = 40
    with pytest.raises(intake_rust.StrictSubmissionError, match="strictly decrease"):
        intake_rust.parse_strict_submission_json(json.dumps(bad_thresh).encode("utf-8"))

    # Boolean-as-integer rejected
    bad_bool = copy.deepcopy(valid)
    bad_bool["request"]["bands"][0]["k"] = True
    with pytest.raises(intake_rust.StrictSubmissionError, match="must be an integer"):
        intake_rust.parse_strict_submission_json(json.dumps(bad_bool).encode("utf-8"))


# ---------------------------------------------------------------- 4. legacy_lean_bridge round-trips & refusals
def test_legacy_lean_bridge_roundtrips_canonical_templates():
    # PP template with slicedAdd
    pp_doc = legacy_lean_bridge.translate_lean_file(REPO_ROOT / "evaluation/starter/pack/templates/Policy.lean")
    pp_val = intake_rust.validate_submission_doc(pp_doc)
    assert pp_val["board"] == "pp"
    assert pp_val["request"]["mode"] == "PhaseProduct"
    assert pp_val["request"]["sliced_add"] is True
    assert len(pp_val["request"]["bands"]) == 2
    assert pp_val["legacyCompat"]["namespace"] == "PolicySubmission"

    # PP ancilla-free shave reference
    pp_shave = legacy_lean_bridge.translate_lean_file(REPO_ROOT / "docs/references/ancilla-free-phase-product.lean")
    assert pp_shave["request"]["overflow"] == "shave"

    # PTP ancilla-free shave reference
    ptp_shave = legacy_lean_bridge.translate_lean_file(REPO_ROOT / "docs/references/ancilla-free-phase-triple-product.lean")
    assert ptp_shave["board"] == "ptp"
    assert ptp_shave["request"]["mode"] == "PhaseTripleProduct"
    assert ptp_shave["request"]["overflow"] == "shave"
    assert ptp_shave["request"]["bands"][0]["k"] == 4

    # Tree template
    tree_doc = legacy_lean_bridge.translate_lean_file(REPO_ROOT / "evaluation/starter/pack/templates/tree.Policy.lean")
    tree_val = intake_rust.validate_submission_doc(tree_doc)
    assert tree_val["board"] == "pp"
    assert tree_val["request"]["tree"][:3] == [2, 0, 5]
    assert tree_val["legacyCompat"]["namespace"] == "TreePolicySubmission"

    # Readout + QFT design example
    rd_doc = legacy_lean_bridge.translate_lean_file(
        REPO_ROOT / "evaluation/starter/pack/examples/forshor_readout_design.Policy.lean"
    )
    assert rd_doc["board"] == "full"
    assert rd_doc["submitted"]["submitted_readout"] == "semiclassical"
    assert rd_doc["submitted"]["submitted_full_run"]["design"]["qft"]["data"] == {
        "backend": "ross_selinger",
        "target": "approximate",
        "max_error": "25e-5",
    }

    # Add phaseProductEntry + HRS-PP-hybrid + scratch negation
    base_lean = (REPO_ROOT / "evaluation/starter/pack/templates/Policy.lean").read_text(encoding="utf-8")
    entry_sha = "ab" * 20
    extra_lean = base_lean.replace(
        "def slicedAdd : Bool := true",
        f'def phaseProductEntry : String := "{entry_sha}"\n'
        "def submittedDesign : Shor.SubmissionDesign := { readout := .semiclassical }\n"
        "def submittedComparator : Shor.ComparatorChoice := .hrsPPHybrid\n",
    )
    hyb_doc = legacy_lean_bridge.translate_lean_source(extra_lean)
    assert hyb_doc["board"] == "full"
    assert hyb_doc["phaseProductEntry"] == entry_sha
    assert hyb_doc["submitted"]["submitted_comparator"] == "HRS-PP-hybrid"
    assert hyb_doc["submitted"]["submitted_readout"] == "semiclassical"


@pytest.mark.parametrize(
    "snippet",
    [
        "def helper (n : Nat) : Nat := n + 1",
        "def band0Pts : List Point := List.map Point.int [0, -1, 1]",
        "#eval IO.println 1",
        "theorem bad : True := by simp",
        "axiom evil : False",
        "macro \"x\" : term => `(1)",
        "theorem s : True := by sorry",
        "def badK : ℕ := if true then 2 else 3",
        "def badMatch : ℕ := match 0 with | 0 => 2 | _ => 3",
        "def badFun : ℕ := (fun _ => 2) 0",
        "/- unclosed block comment",
    ],
)
def test_legacy_lean_bridge_refuses_non_canonical_lean_constructs(snippet: str):
    lean_src = f"namespace PolicySubmission\n{snippet}\nend PolicySubmission\n"
    with pytest.raises(legacy_lean_bridge.LegacyBridgeRejected) as exc:
        legacy_lean_bridge.translate_lean_source(lean_src)
    msg = str(exc.value)
    assert msg.startswith("Rejected: ")
    assert "Submission/policy.json" in msg


def test_legacy_lean_bridge_extended_constructs_and_nested_comments():
    """Explicit unit coverage for extended Lean syntactic constructs and nested Lean comment stripping."""
    base_lean = (REPO_ROOT / "evaluation/starter/pack/templates/Policy.lean").read_text(encoding="utf-8")
    base_no_sliced = base_lean.replace("def slicedAdd : Bool := true\n", "")

    # 1. Depth-counted nested block comments `/-! ... /- ... -/ ... -/` + trailing `--` comments
    #    containing verbatim example `def submitted*` lines MUST NOT leak into selectors.
    doc_comment = (
        "/-! Module documentation with nested comment:\n"
        "def submittedComparator : Shor.ComparatorChoice := .hrsPPHybrid   -- default .scratch\n"
        "/- nested inner block comment\n"
        "def submittedScaledCatalyticRoute : Shor.ScaledCatalyticRoute := .extendedHalf\n"
        "def submittedHybridApproxCT : Shor.HybridApproxCT := { wide := some 33 }\n"
        "-/\n"
        "def submittedHybridStep3 : Shor.HybridStep3 := .flagCarry\n"
        "-/\n"
    )
    clean_doc = legacy_lean_bridge.translate_lean_source(doc_comment + base_no_sliced)
    assert clean_doc["board"] == "pp"
    assert clean_doc["submitted"] == {}

    # 2. `where` readout + multiline 28-digit ErrorCeiling + synthesis + hybrid approx CT + flagCarry + scaled route
    entry_sha = "cd" * 20
    hybrid_src = base_no_sliced.replace(
        "end PolicySubmission",
        "def submittedDesign : Shor.SubmissionDesign where\n"
        "  readout := .semiclassical   -- trailing comment\n"
        "def submittedComparator : Shor.ComparatorChoice := .hrsPPHybrid   -- default .scratch\n"
        "def submittedHybridStep3 : Shor.HybridStep3 := .flagCarry\n"
        "def submittedHybridApproxCT : Shor.HybridApproxCT := { wide := some 32, carry := some 33, t1 := some (.truncated 85), t2 := some (.leadingBit 40), t5 := some (.classic 20) }\n"
        "def submittedScaledCatalyticRoute : Shor.ScaledCatalyticRoute := .extendedHalf\n"
        "def submittedFullRunDesign : Shor.FullRunDesign :=\n"
        "  { data := some ⟨.catalytic, .approximate ⟨376287673892000874273422154, 30, by decide, by decide, by decide⟩⟩,\n"
        "    work := some ⟨.catalytic, .approximate ⟨1632077582582320209908305638, 30, by decide, by decide, by decide⟩⟩,\n"
        "    synthesis := some .mixedFallback }\n"
        "def submittedPhaseLeaf : Shor.PhaseLeaf := .signedProduct\n"
        f'def phaseProductEntry : String := "{entry_sha}"\n'
        "end PolicySubmission",
    )
    hyb = intake_rust.validate_submission_doc(legacy_lean_bridge.translate_lean_source(hybrid_src))
    assert hyb["board"] == "full"
    assert hyb["phaseProductEntry"] == entry_sha
    assert hyb["submitted"]["submitted_readout"] == "semiclassical"
    assert hyb["submitted"]["submitted_comparator"] == "HRS-PP-hybrid"
    assert hyb["submitted"]["submitted_hybrid_step3"] == "flag_carry"
    assert hyb["submitted"]["submitted_scaled_catalytic_route"] == "B-ext"
    assert hyb["submitted"]["submitted_hybrid_approx_ct"] == {
        "schema": "forshor.hybrid-approx-ct/v2",
        "wide": {"cut": "truncated", "t": 32},
        "carry": {"cut": "truncated", "t": 33},
        "t1": {"cut": "truncated", "t": 85},
        "t2": {"cut": "leading_bit", "t": 40},
        "t5": {"cut": "classic", "m": 20},
    }
    assert hyb["submitted"]["submitted_full_run"]["design"]["qft"]["data"]["max_error"] == "376287673892000874273422154e-30"
    assert hyb["submitted"]["submitted_full_run"]["design"]["qft"]["work"]["max_error"] == "1632077582582320209908305638e-30"
    assert hyb["submitted"]["submitted_full_run"]["design"]["synthesis"] == {"global": "mixed_fallback"}
    assert hyb["submitted"]["submitted_phase_leaf"] == {"schema": "forshor.phase-leaf/v1", "form": "signed_product"}

    # 3. `.selectiveKick { maxGradientBits := 32 }`
    kick_src = base_no_sliced.replace(
        "end PolicySubmission",
        "def submittedDesign : Shor.SubmissionDesign := { readout := .semiclassical }\n"
        "def submittedFullRunDesign : Shor.FullRunDesign := { step4 := some (.selectiveKick { maxGradientBits := 32 }) }\n"
        "end PolicySubmission",
    )
    kick = intake_rust.validate_submission_doc(legacy_lean_bridge.translate_lean_source(kick_src))
    assert kick["board"] == "full"
    assert kick["submitted"]["submitted_full_run"]["design"]["phase_product"] == {
        "step4": {"backend": "selective_kick", "max_gradient_bits": 32}
    }

    # 4. `submittedAqftDriver` followed by `open Shor Operations` + `submittedPhaseLeaf := .rotations .mixedFallback`
    aqft_src = base_no_sliced.replace(
        "namespace PolicySubmission\n",
        "namespace PolicySubmission\n"
        "def submittedDesign : Shor.SubmissionDesign := { readout := .semiclassical }\n"
        "def submittedAqftDriver : Shor.AqftDriver := { work := .arithmeticCT 46, dataCarry := .arithmeticCT 46, scratch := .arithmeticCT 45 }\n"
        "open Shor Operations\n",
        1,
    )
    aqft_doc = intake_rust.validate_submission_doc(legacy_lean_bridge.translate_lean_source(aqft_src))
    assert aqft_doc["board"] == "full"
    assert aqft_doc["submitted"]["submitted_aqft_driver"] == {
        "schema": "forshor.aqft-driver/v1",
        "work": {"choice": "arithmeticCT", "t": 46},
        "dataCarry": {"choice": "arithmeticCT", "t": 46},
        "scratch": {"choice": "arithmeticCT", "t": 45},
    }

    # 5. `submittedPhaseLeaf := .rotations .mixedFallback` & `submittedPrimitive := .catalyticB2`
    rot_leaf_src = base_no_sliced.replace(
        "end PolicySubmission",
        "def submittedPhaseLeaf : Shor.PhaseLeaf := .rotations .mixedFallback\nend PolicySubmission",
    )
    rot_leaf = intake_rust.validate_submission_doc(legacy_lean_bridge.translate_lean_source(rot_leaf_src))
    assert rot_leaf["submitted"]["submitted_phase_leaf"] == {
        "schema": "forshor.phase-leaf/v1",
        "form": "rotations",
        "method": "mixed_fallback",
    }

    b2_src = base_no_sliced.replace(
        "end PolicySubmission",
        "def submittedPrimitive : Shor.PrimitiveSynthesis := .catalyticB2\nend PolicySubmission",
    )
    b2 = intake_rust.validate_submission_doc(legacy_lean_bridge.translate_lean_source(b2_src))
    assert b2["submitted"]["submitted_primitive"] == {
        "schema": "forshor.primitive-selection/v1",
        "backend": "catalytic-b2",
        "scope": "pp",
    }

    # 6. `PTP.PTPTable := ⟨k, pts, ops⟩` tuple form + `slicedAdd`
    ptp_src = (
        "namespace PTPPolicySubmission\n"
        "abbrev t0K : ℕ := 2\n"
        "def t0Pts : List Point := [Point.int 0, Point.int (-1), Point.int 1, Point.inf]\n"
        "def t0Ops : Prog t0K := [valid_ops.phaseProduct 0, valid_ops.phaseProduct 1, valid_ops.addScaled 0 1 false 0, valid_ops.phaseProduct 0, valid_ops.addScaled 0 1 true 1, valid_ops.phaseProduct 0, valid_ops.addScaled 0 1 false 0]\n"
        "theorem t0Hpts : t0Pts.length = PTP.pointCount t0K := by decide\n"
        "def tbl0 : PTP.PTPTable := ⟨t0K, t0Pts, t0Ops⟩\n"
        "def policy : PTP.PTPPolicy where\n"
        "  bands := [⟨1024, tbl0⟩]\n"
        "def slicedAdd : Bool := true\n"
        "end PTPPolicySubmission\n"
    )
    ptp_doc = intake_rust.validate_submission_doc(legacy_lean_bridge.translate_lean_source(ptp_src))
    assert ptp_doc["board"] == "ptp"
    assert ptp_doc["request"]["mode"] == "PhaseTripleProduct"
    assert ptp_doc["request"]["sliced_add"] is True
    assert ptp_doc["request"]["bands"][0]["threshold"] == 1024

    # 7. All ShorLoweringTree child functors: `![...]`, `(fun _ => ...)`, nested `match i.1 with`, and `(fun i => if i.val = k then A else B)`
    tree_base = (REPO_ROOT / "evaluation/starter/pack/templates/tree.Policy.lean").read_text(encoding="utf-8")
    tree_prefix = tree_base[: tree_base.index("def tree : ShorLoweringTree")]
    tree_nested_src = (
        tree_prefix
        + "def subLeaf : ShorLoweringTree := .node 1 3 (fun _ => .leaf)\n"
        + "def subIf : ShorLoweringTree := .node 1 3 (fun i => if i.val = 1 then subLeaf else .leaf)\n"
        + "def tree : ShorLoweringTree := .node 0 5 (fun i => match i.1 with "
        + "| 0 => .node 1 3 (fun i => match i.1 with | 1 => subLeaf | _ => .leaf) "
        + "| 2 => subIf "
        + "| _ => .leaf)\n"
        + "def policy : ShorTreeSubmission where\n"
        + "  bands := bands\n"
        + "  tree := tree\n"
        + "end TreePolicySubmission\n"
    )
    tree_doc = intake_rust.validate_submission_doc(legacy_lean_bridge.translate_lean_source(tree_nested_src))
    assert tree_doc["board"] == "pp"
    # Verify exact decoded children of root `.node 0 5`:
    # child 0: [2, 1, 3, 0, 2, 1, 3, 0, 0, 0, 0]
    # child 1: [0]
    # child 2 (subIf): [2, 1, 3, 0, 2, 1, 3, 0, 0, 0, 0]
    # child 3: [0]
    # child 4: [0]
    sub_leaf_wire = [2, 1, 3, 0, 0, 0]
    expected_nested = [2, 0, 5] + [2, 1, 3, 0, *sub_leaf_wire, 0] + [0] + [2, 1, 3, 0, *sub_leaf_wire, 0] + [0, 0]
    assert tree_doc["request"]["tree"] == expected_nested

    # 8. Malformed tree lambda still fails closed
    bad_tree_src = (
        tree_prefix
        + "def tree : ShorLoweringTree := .node 0 5 (fun i => if i.val + 1 = 2 then .leaf else .bands)\n"
        + "def policy : ShorTreeSubmission where\n"
        + "  bands := bands\n"
        + "  tree := tree\n"
        + "end TreePolicySubmission\n"
    )
    with pytest.raises(legacy_lean_bridge.LegacyBridgeRejected, match="Rejected:"):
        legacy_lean_bridge.translate_lean_source(bad_tree_src)


def test_legacy_lean_bridge_live_207_archived_policies():
    """Translate ALL 207 real archived `Policy.lean` files on `origin/submission-results` (zero Lean!)."""
    ref = "origin/submission-results"
    chk = subprocess.run(
        ["git", "rev-parse", "--verify", "--quiet", ref],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    if chk.returncode != 0:
        pytest.skip(f"{ref} ref not present in this checkout (shallow CI clone)")

    ls = subprocess.check_output(
        ["git", "ls-tree", "-r", "--name-only", ref],
        cwd=REPO_ROOT,
        text=True,
    ).splitlines()
    lean_paths = sorted(p for p in ls if p.startswith("results/policy-submissions/") and p.endswith("/Policy.lean"))
    assert len(lean_paths) >= 207, f"expected at least 207 archived Policy.lean files, found {len(lean_paths)}"

    # Batch-fetch Policy.lean, policy.json, and verification.json for every archived submission via git cat-file --batch.
    specs = []
    for p in lean_paths:
        base = p[: -len("Policy.lean")]
        specs.append(f"{ref}:{p}")
        specs.append(f"{ref}:{base}policy.json")
        specs.append(f"{ref}:{base}verification.json")

    proc = subprocess.Popen(
        ["git", "cat-file", "--batch"],
        cwd=REPO_ROOT,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    out_bytes, err_bytes = proc.communicate(("\n".join(specs) + "\n").encode("utf-8"))
    assert proc.returncode == 0, err_bytes.decode("utf-8", errors="replace")

    blobs = []
    pos = 0
    for _ in specs:
        nl = out_bytes.index(b"\n", pos)
        parts = out_bytes[pos:nl].decode("utf-8").split()
        size = int(parts[2])
        pos = nl + 1
        blobs.append(out_bytes[pos : pos + size].decode("utf-8"))
        pos += size + 1

    translated = 0
    exact_band_matches = 0
    shave_canonical_ops = 0
    counts = {
        "ptp": 0,
        "pp": 0,
        "full": 0,
        "tree": 0,
        "phaseProductEntry": 0,
        "semiclassical": 0,
        "hybrid": 0,
        "aqft": 0,
        "sliced_add": 0,
        "phase_leaf": 0,
        "primitive": 0,
        "full_run": 0,
        "shave": 0,
    }

    for idx, p in enumerate(lean_paths):
        pid = p.split("/")[-2]
        src = blobs[3 * idx]
        pj = json.loads(blobs[3 * idx + 1])
        vj = json.loads(blobs[3 * idx + 2])

        doc = legacy_lean_bridge.translate_lean_source(src)
        validated = intake_rust.validate_submission_doc(doc)
        translated += 1

        req = validated["request"]
        sub = validated["submitted"]
        board = validated["board"]
        counts[board] += 1

        # Exact source hash & mode match
        assert validated["legacyCompat"]["leanSha256"] == vj["leanSha256"], f"{pid}: leanSha256 mismatch"
        assert req["mode"] == vj["mode"] == pj["mode"], f"{pid}: mode mismatch"

        # Exact phaseProductEntry match
        vj_ppe = (vj.get("ppEntry") or {}).get("id") if isinstance(vj.get("ppEntry"), dict) else vj.get("ppEntry")
        assert validated.get("phaseProductEntry") == vj_ppe, f"{pid}: phaseProductEntry mismatch"
        if vj_ppe is not None:
            counts["phaseProductEntry"] += 1

        # Exact tree route match
        is_tree = vj.get("route") == "tree"
        assert ("tree" in req) == is_tree, f"{pid}: tree presence mismatch"
        if is_tree:
            counts["tree"] += 1

        # Exact bands match against archived policy.json (206 exact + 1 `.shave` canonicalized ops)
        compiled = export_site_v2.CompiledPolicy(req, title=pid)
        our_bands = [
            {"threshold": b["threshold"], "mode": b["mode"], "k": b["k"], "point_order": b["pointOrder"], "operations": b["operations"]}
            for b in compiled.policy_json["bands"]
        ]
        pj_bands = [
            {"threshold": b["threshold"], "mode": b["mode"], "k": b["k"], "point_order": b.get("point_order", b.get("pointOrder")), "operations": b["operations"]}
            for b in pj["policy"]["bands"]
        ]
        if our_bands == pj_bands:
            exact_band_matches += 1
        elif req["overflow"] == "shave":
            assert [(b["threshold"], b["k"], b["point_order"]) for b in our_bands] == [
                (b["threshold"], b["k"], b["point_order"]) for b in pj_bands
            ], f"{pid}: shave band points/thresholds mismatch"
            shave_canonical_ops += 1
        else:
            raise AssertionError(f"{pid}: translated bands differ from archived policy.json")

        # Exact selector agreement against archived verification.json
        vj_semi = isinstance(vj.get("localReadoutQualification"), dict) and vj["localReadoutQualification"].get("mode") == "semiclassical"
        assert (sub.get("submitted_readout") == "semiclassical") == vj_semi, f"{pid}: readout mismatch"
        assert (sub.get("submitted_comparator") == "HRS-PP-hybrid") == ("localComparatorQualification" in vj), f"{pid}: comparator mismatch"
        assert ("submitted_aqft_driver" in sub) == ("localAqftQualification" in vj), f"{pid}: aqft mismatch"
        assert (req.get("sliced_add") is True) == ("localSlicedAddQualification" in vj), f"{pid}: sliced_add mismatch"
        assert ("submitted_phase_leaf" in sub) == ("localPhaseLeafQualification" in vj), f"{pid}: phase_leaf mismatch"
        assert ("submitted_primitive" in sub) == ("localFullBoardPrimitiveQualification" in vj), f"{pid}: primitive mismatch"

        # Expected board assignment consistency
        has_of_design = (
            vj_semi
            or ("localComparatorQualification" in vj)
            or ("submitted_full_run" in sub)
            or ("localAqftQualification" in vj)
            or (vj_ppe is not None)
        )
        expected_board = "ptp" if req["mode"] == "PhaseTripleProduct" else ("full" if has_of_design else "pp")
        assert board == expected_board, f"{pid}: board {board!r} != expected {expected_board!r}"

        if vj_semi:
            counts["semiclassical"] += 1
        if "localComparatorQualification" in vj:
            counts["hybrid"] += 1
        if "localAqftQualification" in vj:
            counts["aqft"] += 1
        if req.get("sliced_add") is True:
            counts["sliced_add"] += 1
        if "submitted_phase_leaf" in sub:
            counts["phase_leaf"] += 1
        if "submitted_primitive" in sub:
            counts["primitive"] += 1
        if "submitted_full_run" in sub:
            counts["full_run"] += 1
        if req["overflow"] == "shave":
            counts["shave"] += 1

    assert translated == len(lean_paths)
    assert exact_band_matches + shave_canonical_ops == len(lean_paths)
    assert counts["ptp"] >= 43
    assert counts["tree"] >= 58
    assert counts["phaseProductEntry"] >= 29
    assert counts["semiclassical"] >= 86
    assert counts["hybrid"] >= 41
    assert counts["aqft"] >= 11
    assert counts["sliced_add"] >= 14
    assert counts["phase_leaf"] >= 75
    assert counts["primitive"] >= 2
    assert counts["full_run"] >= 63
    assert counts["shave"] >= 1


# ---------------------------------------------------------------- 5. qualtran_crosscheck
def test_qualtran_crosscheck_valid_and_negative_controls():
    ir = _sample_circuit_ir()
    summary = qualtran_crosscheck.verify_circuit_ir(ir)
    assert summary["exact_match"] is True
    assert summary["delta_q"] == 0
    assert summary["delta_toffoli_and"] == 0
    assert summary["delta_rot"] == 0
    assert summary["delta_t"] == 0

    cc = qualtran_crosscheck.build_cost_check_v21(summary)
    assert cc == {
        "claim": "verus-rust-and-qualtran",
        "engines": ["forshor-rust", "qualtran-ir-compiler"],
        "agree": True,
        "circuitIrSha256": ir["circuit_ir_sha256"],
        "deltaQ": 0,
        "deltaToffoliAnd": 0,
        "deltaRot": 0,
        "deltaT": 0,
    }

    # Q mismatch
    bad_q = copy.deepcopy(ir)
    bad_q["live_qubits"] += 1
    with pytest.raises(qualtran_crosscheck.QualtranCrosscheckError, match="E:ir-cost-mismatch"):
        qualtran_crosscheck.verify_circuit_ir(bad_q)

    # T mismatch
    bad_t = copy.deepcopy(ir)
    bad_t["total_t_per_shot"] += 4
    with pytest.raises(qualtran_crosscheck.QualtranCrosscheckError, match="E:ir-cost-mismatch"):
        qualtran_crosscheck.verify_circuit_ir(bad_t)

    # Tampered SHA-256
    bad_sha = copy.deepcopy(ir)
    bad_sha["circuit_ir_sha256"] = "0" * 64
    with pytest.raises(qualtran_crosscheck.QualtranCrosscheckError, match="E:ir-sha256-mismatch"):
        qualtran_crosscheck.verify_circuit_ir(bad_sha)

    # Register aliasing
    aliased_ops = copy.deepcopy(ir["ops"])
    aliased_ops[1]["ctrl0_reg"] = aliased_ops[1]["target_reg"]
    bad_alias = qualtran_crosscheck.build_circuit_ir("alias", 4096, 50, aliased_ops)
    with pytest.raises(qualtran_crosscheck.QualtranCrosscheckError, match="E:ir-register-aliasing"):
        qualtran_crosscheck.verify_circuit_ir(bad_alias)

    # Swapped ordered two-control sense
    swapped_ops = copy.deepcopy(ir["ops"])
    swapped_ops[2]["ordered_ctrl_sense"] = "c1_then_c0"
    bad_swap = qualtran_crosscheck.build_circuit_ir("swap", 4096, 50, swapped_ops)
    with pytest.raises(qualtran_crosscheck.QualtranCrosscheckError, match="E:ir-ordered-ctrl-swapped"):
        qualtran_crosscheck.verify_circuit_ir(bad_swap)

    # Measurement under coherent control
    meas_ops = copy.deepcopy(ir["ops"])
    meas_ops[3]["under_coherent_control"] = True
    bad_meas = qualtran_crosscheck.build_circuit_ir("meas", 4096, 50, meas_ops)
    with pytest.raises(qualtran_crosscheck.QualtranCrosscheckError, match="E:ir-measure-under-control"):
        qualtran_crosscheck.verify_circuit_ir(bad_meas)


# ---------------------------------------------------------------- 6. export_site_v2 legacy & forshor-rust-v1 profiles
def test_export_site_v2_legacy_and_rust_v1_with_firewall(tmp_path: Path):
    runner = _mock_forshor_runner(include_circuit_ir=True)
    dummy_bin = tmp_path / "forshor"
    dummy_bin.write_bytes(b"mock-binary")
    sub = _sample_pp_submission()

    # Legacy profile (ab1f8887b1b50e56)
    pub_a, sc_a = export_site_v2.export_publish_request(sub, dummy_bin, mode_profile="legacy", runner=runner)
    assert export_site_v2.epoch_of(pub_a["model"]) == "ab1f8887b1b50e56"
    assert len(pub_a["priced"]) == 8  # {pp, full} x 4 deltas
    assert pub_a["priced"][0]["row"]["trust"]["cost"] == "python-not-proved-in-lean"
    assert sc_a["c_post"] == "UNPRICED"
    assert all("T_num" in e and "T_den" in e for e in sc_a["entries"])
    export_site_v2.assert_firewall_clean(pub_a)

    # forshor-rust-v1 profile (forshorRustModelSchema)
    qt_sum = qualtran_crosscheck.verify_circuit_ir(_sample_circuit_ir())
    pub_b, sc_b = export_site_v2.export_publish_request(
        sub,
        dummy_bin,
        mode_profile="rust_v21",
        runner=runner,
        qualtran_summary=qt_sum,
    )
    assert pub_b["model"]["id"] == "forshor-rust-v1"
    assert pub_b["model"]["legacyEpoch"] == "ab1f8887b1b50e56"
    m_fr = pub_b["model"]["forshorRust"]
    assert set(m_fr.keys()) == {
        "repo", "version", "commit", "binarySha256", "edition", "verusVersion", "leanToolchain", "s5Kernels",
    }
    assert len(m_fr["s5Kernels"]) == 6
    fr = pub_b["submission"]["verification"]["forshorRust"]
    assert fr["schema"] == "forshor-rust.verification/v1"
    assert fr["repo"] == "https://github.com/zapatacomputing/ForShor-Rust"
    assert fr["assuranceGrade"] == "S5"
    assert len(fr["s5Modules"]) == 6
    p0 = pub_b["priced"][0]
    assert p0["row"]["trust"]["cost"] == "verus-rust-and-qualtran"
    assert p0["row"]["trust"]["forshorRust"] == "verified-s5"
    assert export_site_v2._trust_of({"forshorRust": {"assuranceGrade": "S4"}})["forshorRust"] == "verified-s4"
    assert export_site_v2._trust_of({"forshorRust": {"assuranceGrade": "S2"}})["forshorRust"] == "verified-s2"
    assert export_site_v2._trust_of({"forshorRust": {"assuranceGrade": "S0"}})["forshorRust"] == "none"
    assert p0["panel"]["costCheck"]["claim"] == "verus-rust-and-qualtran"
    assert p0["panel"]["costCheck"]["deltaQ"] == 0
    assert p0["panel"]["costCheck"]["deltaT"] == 0
    assert sc_b["c_post"] == "UNPRICED"
    export_site_v2.assert_firewall_clean(pub_b, allow_rust_v21_edition=True)

    # Firewall catches smuggled c_post or T_num
    smuggled = copy.deepcopy(pub_b)
    smuggled["priced"][0]["panel"]["c_post"] = "UNPRICED"
    with pytest.raises(ValueError, match="firewall breach"):
        export_site_v2.assert_firewall_clean(smuggled, allow_rust_v21_edition=True)


# ---------------------------------------------------------------- 7. intake_rust end-to-end
def test_intake_rust_verify_only_and_publish_from_end_to_end(tmp_path: Path):
    runner = _mock_forshor_runner(include_circuit_ir=True)
    dummy_bin = tmp_path / "forshor"
    dummy_bin.write_bytes(b"mock-binary")
    key_file = tmp_path / "seal.key"
    key_file.write_text("0123456789abcdef" * 4 + "\n", encoding="utf-8")

    # Prepare Submission/policy.json + Submission/summary.tex
    sub_file = tmp_path / "policy.json"
    sub_file.write_text(json.dumps(_sample_pp_submission(), indent=2), encoding="utf-8")
    sum_file = tmp_path / "summary.tex"
    sum_file.write_text("\\section{Test} Zero-Lean Rust policy.\n", encoding="utf-8")

    ver_out = tmp_path / "verification.json"
    res_out = tmp_path / "intake-result.json"
    v_res = intake_rust.verify_only(
        source_path=sub_file,
        binary=dummy_bin,
        login="alice",
        verification_out=ver_out,
        result_out=res_out,
        summary_path=sum_file,
        seal_key_file=key_file,
        require_circuit_ir=True,
        runner=runner,
    )
    assert v_res["verified"] is True
    assert v_res["policy"]["qualtranAgree"] is True
    v_doc = json.loads(ver_out.read_text(encoding="utf-8"))
    assert v_doc["schema"] == "forshor.rust-policy-verification/v1"
    assert v_doc["seal"]["method"] == "hmac-sha256"
    assert v_doc["summarySha256"] == hashlib.sha256(sum_file.read_bytes()).hexdigest()

    # Prepare a mock archive checkout seeded with a legacy historical entry (must remain byte-identical!)
    arch_dir = tmp_path / "archive"
    (arch_dir / "leaderboard").mkdir(parents=True)
    historical_entry = {
        "policy_id": "9" * 40,
        "digest": "8" * 64,
        "mode": "PhaseProduct",
        "board": "pp",
        "sha256": "7" * 64,
        "path": f"results/policy-submissions/{'9' * 40}",
        "source": {
            "repository": "zapatacomputing/forshor-submissions",
            "pr_number": 1,
            "github_login": "legacy_user",
            "run_id": "10",
            "created_at": "2026-11-15T00:00:00Z",
        },
    }
    (arch_dir / "leaderboard/policy-submissions.json").write_text(
        json.dumps({"schema": "forshor.policy-archive/v1", "policies": [historical_entry]}, indent=1) + "\n",
        encoding="utf-8",
    )

    pin = epoch_rust.load_pin()
    expected_model = epoch_rust.forshor_rust_model(
        pin,
        commit=v_doc["forshorRust"]["commit"],
        edition=v_doc["forshorRust"]["edition"],
        binary_sha256=v_doc["forshorRust"]["binarySha256"],
    )
    expected_epoch = epoch_rust.epoch_of(expected_model)
    sent_payloads = []

    def fake_fetch_state() -> Dict[str, Any]:
        return {
            "epoch": expected_epoch,
            "model": expected_model,
            "baseGeneration": "42",
            "completedEvaluations": {},
            "retiredSubmissionIds": [],
            "nextNumbers": {"alice": 3},
            "publication": {"updatedAt": "2026-12-22T12:00:00.000Z"},
        }

    def fake_send(payload: Dict[str, Any]) -> Dict[str, Any]:
        sent_payloads.append(payload)
        return {"snapshotId": "d" * 64, "alreadyPublished": False}

    pub_out = tmp_path / "publication-result.json"
    sidecar_out = tmp_path / "publication-sidecar.json"
    head_sha = "a" * 40
    receipt = intake_rust.publish_from(
        verification_path=ver_out,
        binary=dummy_bin,
        login="alice",
        pull=77,
        head_sha=head_sha,
        run_id="999",
        archive_checkout=arch_dir,
        out_path=pub_out,
        mode_profile="rust_v21",
        sidecar_out=sidecar_out,
        seal_key_file=key_file,
        runner=runner,
        fetch_state=fake_fetch_state,
        send_request=fake_send,
        local_archive_only=True,
    )
    assert receipt["snapshotId"] == "d" * 64
    assert len(sent_payloads) == 1
    assert sent_payloads[0]["priced"][0]["row"]["name"] == "alice_sub3"

    # Historical archive entry preserved untouched alongside new append-only entry!
    updated_index = json.loads((arch_dir / "leaderboard/policy-submissions.json").read_text(encoding="utf-8"))
    assert len(updated_index["policies"]) == 2
    assert updated_index["policies"][0] == historical_entry
    assert updated_index["policies"][1]["policy_id"] == head_sha
    assert (arch_dir / f"results/policy-submissions/{head_sha}/Submission.policy.json").is_file()
    assert (arch_dir / f"results/policy-submissions/{head_sha}/summary.tex").is_file()

    # Negative: tampered seal refused on cold re-verify
    tampered = copy.deepcopy(v_doc)
    tampered["bills"]["pp/1e-2"]["Q"] = 999999
    tampered_path = tmp_path / "tampered_verification.json"
    tampered_path.write_text(json.dumps(tampered), encoding="utf-8")
    with pytest.raises(ValueError, match="seal digest mismatch"):
        intake_rust.publish_from(
            verification_path=tampered_path,
            binary=dummy_bin,
            login="alice",
            pull=77,
            head_sha="b" * 40,
            run_id="1000",
            archive_checkout=arch_dir,
            out_path=tmp_path / "tampered_pub.json",
            mode_profile="rust_v21",
            seal_key_file=key_file,
            runner=runner,
            fetch_state=fake_fetch_state,
            send_request=fake_send,
            local_archive_only=True,
        )

    # Negative: HMAC downgrade attack (forged sha256-content seal when key is configured) MUST be rejected!
    downgraded = copy.deepcopy(v_doc)
    downgraded["seal"] = intake_rust.compute_seal(downgraded, key_bytes=None)
    assert downgraded["seal"]["method"] == "sha256-content"
    with pytest.raises(ValueError, match="seal key configured; refusing unsigned sha256-content seal"):
        intake_rust.verify_seal(downgraded, key_bytes=b"configured-hmac-key")
    downgraded_path = tmp_path / "downgraded_verification.json"
    downgraded_path.write_text(json.dumps(downgraded), encoding="utf-8")
    with pytest.raises(ValueError, match="seal key configured; refusing unsigned sha256-content seal"):
        intake_rust.publish_from(
            verification_path=downgraded_path,
            binary=dummy_bin,
            login="alice",
            pull=77,
            head_sha="c" * 40,
            run_id="1001",
            archive_checkout=arch_dir,
            out_path=tmp_path / "downgraded_pub.json",
            mode_profile="rust_v21",
            seal_key_file=key_file,
            runner=runner,
            fetch_state=fake_fetch_state,
            send_request=fake_send,
            local_archive_only=True,
        )

    # Symlink rejected before reading
    sym_sub = tmp_path / "sym_policy.json"
    sym_sub.symlink_to(sub_file)
    with pytest.raises(intake_rust.StrictSubmissionError, match="symbolic link"):
        intake_rust.verify_only(
            source_path=sym_sub,
            binary=dummy_bin,
            login="alice",
            verification_out=tmp_path / "sym_ver.json",
            result_out=tmp_path / "sym_res.json",
            runner=runner,
        )

    # Oversized file (> 2 MiB) rejected before reading
    big_sub = tmp_path / "big_policy.json"
    big_sub.write_bytes(b" " * (intake_rust.MAX_SUBMISSION_BYTES + 16))
    with pytest.raises(intake_rust.StrictSubmissionError, match="limit is"):
        intake_rust.verify_only(
            source_path=big_sub,
            binary=dummy_bin,
            login="alice",
            verification_out=tmp_path / "big_ver.json",
            result_out=tmp_path / "big_res.json",
            runner=runner,
        )

    # When Qualtran did NOT run (no circuit_ir emitted), the bill has no cross-check: refused as not priced,
    # and no verification record is written.
    no_ir_runner = _mock_forshor_runner(include_circuit_ir=False)
    no_ir_ver = tmp_path / "no_ir_ver.json"
    no_ir_res_path = tmp_path / "no_ir_res.json"
    with pytest.raises(intake_rust.StrictSubmissionError, match=r"^not_priced: .*no Qualtran cross-check"):
        intake_rust.verify_only(
            source_path=sub_file,
            binary=dummy_bin,
            login="alice",
            verification_out=no_ir_ver,
            result_out=no_ir_res_path,
            require_circuit_ir=False,
            runner=no_ir_runner,
        )
    assert not no_ir_ver.exists() and not no_ir_res_path.exists()


def test_unified_submission_schema_between_starter_and_intake_rust(tmp_path: Path):
    """Every starter template, emit --delta, and canonical wrapper passes BOTH starter.py and intake_rust.py."""
    sys.path.insert(0, str(EVAL_DIR / "starter" / "pack"))
    import starter

    templates_dir = EVAL_DIR / "starter" / "pack" / "templates"
    json_templates = sorted(templates_dir.glob("*.json"))
    assert len(json_templates) >= 6

    for tpl_path in json_templates:
        raw = tpl_path.read_bytes()
        # Both starter.py and intake_rust.py accept every template!
        allow_exp = tpl_path.name == "full_design_submission.json"
        s_doc = starter.validate_native_submission(
            starter.parse_strict_submission_bytes(raw, tpl_path.name),
            allow_experiment=allow_exp,
        )
        i_doc = intake_rust.parse_strict_submission_json(raw, allow_experiment=allow_exp)
        assert s_doc["board"] == i_doc["board"]
        if s_doc["board"] == "compose":
            assert s_doc["modules"] == i_doc["modules"]
            assert s_doc["use"] == i_doc["use"]
        else:
            assert s_doc["request"]["mode"] == i_doc["request"]["mode"]

    # starter.py emit --delta 3e-4 output passes both validators
    emitted_delta = tmp_path / "emitted_delta.json"
    rc = starter.main(["emit", str(templates_dir / "pp_submission.json"), "--delta", "3e-4", "--out", str(emitted_delta)])
    assert rc == 0
    delta_raw = emitted_delta.read_bytes()
    s_delta = starter.validate_native_submission(starter.parse_strict_submission_bytes(delta_raw))
    i_delta = intake_rust.parse_strict_submission_json(delta_raw)
    assert s_delta["delta"] == "3e-4" and i_delta["delta"] == "3e-4"

    # Canonical wrapper with schema/title/legacyCompat passes BOTH and starter strips wrapper keys before CLI
    wrapped = _sample_pp_submission()
    wrapped["legacyCompat"] = {"sourceFormat": "Policy.lean", "leanSha256": "a" * 64, "namespace": "PolicySubmission"}
    wrapped["request"]["slice_policy"] = "AfPp2048"
    wrapped["request"]["forest"] = [[0]]
    wrapped["request"]["trees"] = {"main": [1]}
    w_raw = json.dumps(wrapped).encode("utf-8")
    s_wrap = starter.validate_native_submission(starter.parse_strict_submission_bytes(w_raw))
    i_wrap = intake_rust.parse_strict_submission_json(w_raw)
    assert s_wrap["schema"] == "forshor-rust.submission/v1"
    assert i_wrap["schema"] == "forshor-rust.submission/v1"
    assert i_wrap["request"]["slice_policy"] == "AfPp2048"
    stripped = starter._strip_wrapper_keys(s_wrap)
    for k in ("schema", "title", "legacyCompat"):
        assert k not in stripped


def test_legacy_lean_bridge_hardening_duplicates_unknown_types_and_outside_text():
    """Reject duplicate defs, unrecognized def/abbrev types, and rogue text outside namespace ... end."""
    base_lean = (REPO_ROOT / "evaluation/starter/pack/templates/Policy.lean").read_text(encoding="utf-8")

    # 1. Duplicate def/abbrev name
    dup_src = base_lean.replace(
        "abbrev band0K : ℕ := 3",
        "abbrev band0K : ℕ := 3\nabbrev band0K : ℕ := 2",
    )
    with pytest.raises(legacy_lean_bridge.LegacyBridgeRejected, match="duplicate declaration"):
        legacy_lean_bridge.translate_lean_source(dup_src)

    # 2. Unrecognized def type inside namespace
    unk_src = base_lean.replace(
        "end PolicySubmission",
        "def sneaky : List Nat := [1, 2, 3]\nend PolicySubmission",
    )
    with pytest.raises(legacy_lean_bridge.LegacyBridgeRejected, match="unrecognized declaration"):
        legacy_lean_bridge.translate_lean_source(unk_src)

    # 3. Rogue Bool def not named slicedAdd
    rogue_bool_src = base_lean.replace(
        "end PolicySubmission",
        "def rogueFlag : Bool := true\nend PolicySubmission",
    )
    with pytest.raises(legacy_lean_bridge.LegacyBridgeRejected, match="unrecognized declaration"):
        legacy_lean_bridge.translate_lean_source(rogue_bool_src)

    # 4. Rogue top-level declaration before namespace
    rogue_before = "def outsideBefore : Nat := 1\n" + base_lean
    with pytest.raises(legacy_lean_bridge.LegacyBridgeRejected, match="before namespace"):
        legacy_lean_bridge.translate_lean_source(rogue_before)

    # 5. Rogue top-level declaration after end
    rogue_after = base_lean + "\ntheorem outsideAfter : True := trivial\n"
    with pytest.raises(legacy_lean_bridge.LegacyBridgeRejected, match="after end"):
        legacy_lean_bridge.translate_lean_source(rogue_after)

    # 6. Missing closing end
    missing_end = base_lean.replace("end PolicySubmission", "")
    with pytest.raises(legacy_lean_bridge.LegacyBridgeRejected, match="missing closing"):
        legacy_lean_bridge.translate_lean_source(missing_end)


# ---------------------------------------------------------------- 8. replay_archive_parity
def test_replay_archive_parity_pass_and_negative_controls():
    snap = {
        "rows": {
            "pp/1e-2": [
                {"rowId": "r1", "origin": "submission", "name": "alice_sub1", "T": 1000.0, "qubits": 4096, "pullRequestUrl": "https://example/1", "submissionId": "r1"},
                {"rowId": "r2", "origin": "submission", "name": "bob_sub1", "T": 2000.0, "qubits": 4200, "pullRequestUrl": "https://example/2", "submissionId": "r2"},
            ],
            "ptp/1e-2": [
                {"rowId": "r3", "origin": "submission", "name": "carol_sub1", "T": 3000.0, "qubits": 6144, "pullRequestUrl": "https://example/3", "submissionId": "r3"},
            ],
        },
        "submissions": [
            {"id": "r1", "contributors": [{"githubLogin": "alice"}]},
            {"id": "r2", "contributors": [{"githubLogin": "bob"}]},
            {"id": "r3", "contributors": [{"githubLogin": "carol"}]},
        ],
    }
    irs = {"r1": _sample_circuit_ir(engine_id="r1")}
    ok_rep = replay_archive_parity.compare_snapshots(snap, copy.deepcopy(snap), circuit_irs=irs)
    assert ok_rep["ok"] is True
    assert ok_rep["totalRowsChecked"] == 3
    assert ok_rep["qualtranChecked"] == 1

    # Negative: ΔQ != 0
    bad_q = copy.deepcopy(snap)
    bad_q["rows"]["pp/1e-2"][0]["qubits"] = 4097
    r_q = replay_archive_parity.compare_snapshots(snap, bad_q)
    assert r_q["ok"] is False
    assert any(f["kind"] == "qubits_mismatch" for f in r_q["findings"])

    # Negative: |ΔT|/T > 1e-12 and rank swap
    bad_t = copy.deepcopy(snap)
    bad_t["rows"]["pp/1e-2"][0]["T"] = 2500.0
    r_t = replay_archive_parity.compare_snapshots(snap, bad_t)
    assert r_t["ok"] is False
    assert any(f["kind"] == "t_mismatch" for f in r_t["findings"])
    assert any(f["kind"] == "rank_order_mismatch" for f in r_t["findings"])

    # Negative: lost row
    bad_drop = copy.deepcopy(snap)
    bad_drop["rows"]["pp/1e-2"].pop()
    r_d = replay_archive_parity.compare_snapshots(snap, bad_drop)
    assert r_d["ok"] is False
    assert any(f["kind"] == "missing_rows" for f in r_d["findings"])

    # Negative: attribution diff
    bad_attr = copy.deepcopy(snap)
    bad_attr["rows"]["pp/1e-2"][0]["name"] = "mallory_sub1"
    r_a = replay_archive_parity.compare_snapshots(snap, bad_attr)
    assert r_a["ok"] is False
    assert any(f["kind"] == "attribution_mismatch" for f in r_a["findings"])


# ---------------------------------------------------------------- 9. scripts/rust_verifier.py allowlist & FAULT_SENTENCES
def test_rust_verifier_fault_sentences_allowlist_and_dual_format(tmp_path: Path):
    # Exact FAULT_SENTENCES parity with scripts/policy_verifier.py
    assert rust_verifier.FAULT_SENTENCES == policy_verifier.FAULT_SENTENCES

    repo = tmp_path / "sub_repo"
    (repo / "Submission").mkdir(parents=True)
    (repo / "Submission/policy.json").write_text(json.dumps(_sample_pp_submission()), encoding="utf-8")
    mock_bin = _write_mock_forshor_executable(tmp_path / "forshor")

    # Reject extra file outside allowlist
    out_extra = tmp_path / "out_extra"
    rc = rust_verifier.run(
        repo,
        out_extra,
        get_changed_files=lambda _r: (True, ["Submission/policy.json", "README.md"], "diff"),
        env={"FORSHOR_RUST_BIN": str(mock_bin), "TABLE_GEN_LOGIN": "alice"},
    )
    assert rc == 1
    res_extra = json.loads((out_extra / "table-generation-submission-result.json").read_text(encoding="utf-8"))
    assert res_extra["checks"][0]["name"] == "changed files"
    assert res_extra["checks"][0]["details"].startswith("only Submission/policy.json")

    # Reject summary alone
    out_sum_only = tmp_path / "out_sum_only"
    rc = rust_verifier.run(
        repo,
        out_sum_only,
        get_changed_files=lambda _r: (True, ["Submission/summary.tex"], "diff"),
        env={"FORSHOR_RUST_BIN": str(mock_bin), "TABLE_GEN_LOGIN": "alice"},
    )
    assert rc == 1
    res_sum = json.loads((out_sum_only / "table-generation-submission-result.json").read_text(encoding="utf-8"))
    assert res_sum["checks"][0]["details"].startswith("a submission needs a policy")

    # Full native Submission/policy.json verification with mock CLI executable!
    out_ok = tmp_path / "out_ok"
    rc = rust_verifier.run(
        repo,
        out_ok,
        get_changed_files=lambda _r: (True, ["Submission/policy.json"], "diff"),
        env={"FORSHOR_RUST_BIN": str(mock_bin), "TABLE_GEN_LOGIN": "alice", "PYTHONDONTWRITEBYTECODE": "1"},
    )
    assert rc == 0, (out_ok / "rust-verifier.log").read_text(encoding="utf-8") if (out_ok / "rust-verifier.log").exists() else ""
    res_ok = json.loads((out_ok / "table-generation-submission-result.json").read_text(encoding="utf-8"))
    assert res_ok["status"] == "success"
    assert res_ok["kind"] == "rust-policy"
    assert res_ok["verification"] == "verification.json"
    assert (out_ok / "verification.json").is_file()

    # Full --legacy-compat TableGeneration/Submission/Policy.lean verification (ZERO Lean!)
    legacy_repo = tmp_path / "legacy_repo"
    (legacy_repo / "TableGeneration/Submission").mkdir(parents=True)
    tpl = (REPO_ROOT / "evaluation/starter/pack/templates/Policy.lean").read_text(encoding="utf-8")
    (legacy_repo / "TableGeneration/Submission/Policy.lean").write_text(tpl, encoding="utf-8")
    out_leg = tmp_path / "out_leg"
    rc_leg = rust_verifier.run(
        legacy_repo,
        out_leg,
        get_changed_files=lambda _r: (True, ["TableGeneration/Submission/Policy.lean"], "diff"),
        env={"FORSHOR_RUST_BIN": str(mock_bin), "TABLE_GEN_LOGIN": "alice", "PYTHONDONTWRITEBYTECODE": "1"},
        legacy_compat=True,
    )
    assert rc_leg == 0, (out_leg / "rust-verifier.log").read_text(encoding="utf-8") if (out_leg / "rust-verifier.log").exists() else ""
    res_leg = json.loads((out_leg / "table-generation-submission-result.json").read_text(encoding="utf-8"))
    assert res_leg["status"] == "success"
    assert res_leg["legacyCompat"] is True
    v_leg = json.loads((out_leg / "verification.json").read_text(encoding="utf-8"))
    assert v_leg["sourceFormat"] == "Policy.lean"


def test_intake_state_pp_entry_json_and_verifier_cli_dispatch(tmp_path: Path):
    import pp_entry

    # intake-state.json keeps rustIntake=staged and legacyLeanCompat=open
    intake_state = json.loads((REPO_ROOT / "scripts/ci/intake-state.json").read_text(encoding="utf-8"))
    assert intake_state["rustIntake"] == "staged"
    assert intake_state["legacyLeanCompat"] == "open"

    # pp_entry supports JSON Submission/policy.json phaseProductEntry extraction
    entry_id = "ab" * 20
    sub_with_entry = _sample_pp_submission(phase_entry=entry_id)
    assert pp_entry.declared_entry_from_source(json.dumps(sub_with_entry), is_json=True) == entry_id
    assert pp_entry.declared_entry_from_source(json.dumps(_sample_pp_submission()), is_json=True) is None
    assert pp_entry.declared_entry_from_source('{"phaseProductEntry": "NOT_HEX"}', is_json=True) is None

    # scripts/verifier.py dispatches Submission/policy.json in preflight & full modes without Lean
    sub_repo = tmp_path / "git_sub"
    (sub_repo / "Submission").mkdir(parents=True)
    subprocess.run(["git", "init", "-q", "-b", "main"], cwd=sub_repo, check=True)
    subprocess.run(["git", "config", "user.name", "t"], cwd=sub_repo, check=True)
    subprocess.run(["git", "config", "user.email", "t@invalid"], cwd=sub_repo, check=True)
    (sub_repo / "README.md").write_text("base\n", encoding="utf-8")
    subprocess.run(["git", "add", "README.md"], cwd=sub_repo, check=True)
    subprocess.run(["git", "commit", "-qm", "base"], cwd=sub_repo, check=True)
    base_sha = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=sub_repo, text=True).strip()

    (sub_repo / "Submission/policy.json").write_text(json.dumps(_sample_pp_submission()), encoding="utf-8")
    subprocess.run(["git", "add", "Submission/policy.json"], cwd=sub_repo, check=True)
    subprocess.run(["git", "commit", "-qm", "add rust policy"], cwd=sub_repo, check=True)
    head_sha = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=sub_repo, text=True).strip()

    mock_bin = _write_mock_forshor_executable(tmp_path / "forshor_cli")
    env = {
        **os.environ,
        "PYTHONDONTWRITEBYTECODE": "1",
        "FORSHOR_RUST_BIN": str(mock_bin),
        "TABLE_GEN_BASE_SHA": base_sha,
        "TABLE_GEN_HEAD_SHA": head_sha,
        "TABLE_GEN_LOGIN": "alice",
    }
    pre = subprocess.run(
        [sys.executable, "-B", str(SCRIPTS_DIR / "verifier.py"), "--repo", str(sub_repo), "--out-dir", "art_pre", "--preflight-only"],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert pre.returncode == 0, pre.stdout + pre.stderr
    pre_doc = json.loads((sub_repo / "art_pre/table-generation-submission-result.json").read_text(encoding="utf-8"))
    assert pre_doc["kind"] == "rust-policy"
    assert pre_doc["phase"] == "preflight"
    assert pre_doc["status"] == "success"

    full = subprocess.run(
        [sys.executable, "-B", str(SCRIPTS_DIR / "verifier.py"), "--repo", str(sub_repo), "--out-dir", "art_full"],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert full.returncode == 0, full.stdout + full.stderr
    full_doc = json.loads((sub_repo / "art_full/table-generation-submission-result.json").read_text(encoding="utf-8"))
    assert full_doc["kind"] == "rust-policy"
    assert full_doc["phase"] == "full"
    assert full_doc["status"] == "success"
    assert (sub_repo / "art_full/verification.json").is_file()


# ---------------------------------------------------------------- 10. Regression tests for CircuitIr, readout pins, delta scoping, and live parity
def test_qualtran_crosscheck_toffoli_to_t_and_adder_guards():
    """Bind toffoli_to_t into SHA-256 + enforce gidney/cuccaro semantic guards."""
    ir4 = _sample_circuit_ir()
    ir7 = qualtran_crosscheck.build_circuit_ir("ccx7-test", 4096, 50, ir4["ops"], toffoli_to_t=7)
    assert ir4["circuit_ir_sha256"] != ir7["circuit_ir_sha256"]
    assert ir7["toffoli_to_t"] == 7
    s4 = qualtran_crosscheck.verify_circuit_ir(ir4)
    s7 = qualtran_crosscheck.verify_circuit_ir(ir7)
    assert s4["toffoli_to_t"] == 4 and s7["toffoli_to_t"] == 7

    # Tampering toffoli_to_t invalidates SHA-256
    bad_mult = copy.deepcopy(ir4)
    bad_mult["toffoli_to_t"] = 7
    with pytest.raises(qualtran_crosscheck.QualtranCrosscheckError, match="E:ir-sha256-mismatch"):
        qualtran_crosscheck.verify_circuit_ir(bad_mult)

    # 2-control gidney_add forbidden (E:ir-measure-under-control)
    two_ctrl_gidney = [
        qualtran_crosscheck.make_quantum_op_ir(
            "gidney_add", "bad_2ctrl", 32, "acc", ctrl0_reg="c0", ctrl1_reg="c1",
            repeat_count=1, toffoli_and_each=31, rotations_each=0, live_ancilla_peak=31,
            ordered_ctrl_sense="none", under_coherent_control=False,
        )
    ]
    bad_g2 = qualtran_crosscheck.build_circuit_ir("g2", 64, 0, two_ctrl_gidney)
    with pytest.raises(qualtran_crosscheck.QualtranCrosscheckError, match="E:ir-measure-under-control"):
        qualtran_crosscheck.verify_circuit_ir(bad_g2)

    # gidney_add cost underflow (< width_bits - 1)
    under_gidney = [
        qualtran_crosscheck.make_quantum_op_ir(
            "gidney_add", "under_g", 32, "acc", ctrl0_reg="c0",
            repeat_count=1, toffoli_and_each=30, rotations_each=0, live_ancilla_peak=31,
            ordered_ctrl_sense="none", under_coherent_control=False,
        )
    ]
    bad_ug = qualtran_crosscheck.build_circuit_ir("ug", 64, 0, under_gidney)
    with pytest.raises(qualtran_crosscheck.QualtranCrosscheckError, match="E:ir-cost-underflow"):
        qualtran_crosscheck.verify_circuit_ir(bad_ug)

    # cuccaro_add cost underflow (< 2*(width_bits - 1))
    under_cuccaro = [
        qualtran_crosscheck.make_quantum_op_ir(
            "cuccaro_add", "under_c", 32, "acc", ctrl0_reg="c0",
            repeat_count=1, toffoli_and_each=61, rotations_each=0, live_ancilla_peak=1,
            ordered_ctrl_sense="none", under_coherent_control=False,
        )
    ]
    bad_uc = qualtran_crosscheck.build_circuit_ir("uc", 64, 0, under_cuccaro)
    with pytest.raises(qualtran_crosscheck.QualtranCrosscheckError, match="E:ir-cost-underflow"):
        qualtran_crosscheck.verify_circuit_ir(bad_uc)


def test_export_site_v2_readout_pin_edition_and_primitive_from(tmp_path: Path):
    """Current readout pin pair, strict pinned model edition, fail-closed primitive_from."""
    # Exact current readout pair
    assert export_site_v2.REFERENCE_READOUT["ruleSha256"] == "ef3fcdf1f0f6b5ea5887527de840ee4444e0bdc9a127f9f8e85eefc9669b514e"
    assert export_site_v2.REFERENCE_READOUT["verifierPin"] == "6230a6a4981a3395f9d195edd571e5e3b91863c9"

    dummy_bin = tmp_path / "forshor"
    dummy_bin.write_bytes(b"mock-binary")
    # Dynamic catalog-mixed edition from CLI NEVER overwrites pinned active_model edition!
    pinned_edition = "a" * 64
    dynamic_catalog_edition = "f" * 64
    pinned_model = epoch_rust.forshor_rust_model(edition=pinned_edition, binary_sha256="b" * 64)
    runner = _mock_forshor_runner(include_circuit_ir=True, edition=dynamic_catalog_edition)
    pub, _ = export_site_v2.export_publish_request(
        _sample_pp_submission(),
        dummy_bin,
        mode_profile="rust_v21",
        model=pinned_model,
        runner=runner,
    )
    assert pub["model"]["forshorRust"]["edition"] == pinned_edition
    assert pub["submission"]["verification"]["forshorRust"]["edition"] == pinned_edition

    # Invalid or self-referencing primitive_from raises ValueError instead of fabricating a fake SHA!
    sub = _sample_pp_submission()
    with pytest.raises(ValueError, match="40 lowercase hex"):
        export_site_v2.export_publish_request(
            sub, dummy_bin, mode_profile="rust_v21", primitive_from="not-a-hex-sha", runner=runner,
        )
    same_sha = "c" * 40
    with pytest.raises(ValueError, match="must not self-reference"):
        export_site_v2.export_publish_request(
            sub, dummy_bin, mode_profile="rust_v21", head_sha=same_sha, primitive_from=same_sha, runner=runner,
        )


def test_intake_rust_delta_scoping_ppe_and_primitive_forwarding(tmp_path: Path):
    """Delta-scoping of submitted_full_run, phaseProductEntry forwarding, and catalytic-b2 on pp & full."""
    seen_payloads: list[dict[str, Any]] = []
    base_runner = _mock_forshor_runner(include_circuit_ir=True)

    def recording_runner(binary: Path, payload: Dict[str, Any], catalog: Path | None = None):
        seen_payloads.append(copy.deepcopy(payload))
        return base_runner(binary, payload, catalog)

    dummy_bin = tmp_path / "forshor"
    dummy_bin.write_bytes(b"mock-binary")

    # 1. Full design with phaseProductEntry + submitted_full_run QFT design + readout
    ppe = "d" * 40
    sub_full = _sample_pp_submission(phase_entry=ppe)
    sub_full["submitted"] = {
        "submitted_readout": "semiclassical",
        "submitted_full_run": {
            "schema": "forshor.full-run-selection/v1",
            "design": {
                "schema": "forshor.design-local/v1",
                "qft": {"data": {"backend": "ross_selinger", "target": "approximate", "max_error": "25e-5"}},
            },
        },
    }
    sub_file = tmp_path / "full_design.json"
    sub_file.write_text(json.dumps(sub_full), encoding="utf-8")
    intake_rust.verify_only(
        source_path=sub_file,
        binary=dummy_bin,
        login="alice",
        verification_out=tmp_path / "ver_full.json",
        result_out=tmp_path / "res_full.json",
        runner=recording_runner,
    )
    assert len(seen_payloads) == 4
    by_delta = {p["delta"]: p for p in seen_payloads}
    assert "submitted_full_run" in by_delta["1e-2"]["submitted"]
    for d in ("3e-4", "1e-4", "1e-6"):
        assert "submitted_full_run" not in by_delta[d]["submitted"]
        assert by_delta[d]["submitted"]["submitted_readout"] == "semiclassical"
    for p in seen_payloads:
        assert p.get("phaseProductEntry") == ppe
        assert "experiment" not in p

    # 2. PP submission with catalytic-b2 forwards submitted_primitive on BOTH pp and full across all 4 deltas!
    seen_payloads.clear()
    sub_prim = _sample_pp_submission()
    sub_prim["submitted"] = {
        "submitted_primitive": {
            "schema": "forshor.primitive-selection/v1",
            "backend": "catalytic-b2",
            "scope": "pp",
        }
    }
    prim_file = tmp_path / "prim.json"
    prim_file.write_text(json.dumps(sub_prim), encoding="utf-8")
    intake_rust.verify_only(
        source_path=prim_file,
        binary=dummy_bin,
        login="alice",
        verification_out=tmp_path / "ver_prim.json",
        result_out=tmp_path / "res_prim.json",
        runner=recording_runner,
    )
    assert len(seen_payloads) == 8  # {pp, full} x 4 deltas
    assert all("submitted_primitive" in p["submitted"] for p in seen_payloads)


def test_live_binary_tree_primitive_aqft_sliced_and_standalone_ir(tmp_path: Path):
    """Live binary verification of standalone circuit_ir, tree export, catalytic-b2, aqft & sliced."""
    test_bin_env = os.environ.get("FORSHOR_RUST_TEST_BIN", "").strip()
    if not test_bin_env or not Path(test_bin_env).is_file():
        pytest.skip("FORSHOR_RUST_TEST_BIN not set")
    live_bin = Path(test_bin_env)

    # Standalone qualtran_crosscheck WITHOUT FORSHOR_RUST_IR_COMPILER verifies live binary circuit_ir!
    tpl_pp = json.loads((REPO_ROOT / "evaluation/starter/pack/templates/pp_submission.json").read_text(encoding="utf-8"))
    # The binary takes the canonical request (an explicit default adder is the omitted field, as the intake writes it).
    canon_req = {k: v for k, v in tpl_pp["request"].items() if not (k == "adder" and v == export_site_v2.DEFAULT_ADDER)}
    env, res = export_site_v2.run_forshor_clean(live_bin, {"board": "pp", "request": canon_req, "submitted": {}, "delta": "1e-2"})
    assert isinstance(res.get("circuit_ir"), dict)
    old_env = os.environ.pop("FORSHOR_RUST_IR_COMPILER", None)
    try:
        qt_sum = qualtran_crosscheck.verify_circuit_ir(res["circuit_ir"])
        assert qt_sum["verifier_backend"] == "structural-cost-verifier"
        assert qt_sum["exact_match"] is True
        assert qt_sum["delta_q"] == 0 and qt_sum["delta_t"] == 0
    finally:
        if old_env is not None:
            os.environ["FORSHOR_RUST_IR_COMPILER"] = old_env

    # Live tree template export emits panel.tree with 0 rotation/gate mismatch!
    tpl_tree = json.loads((REPO_ROOT / "evaluation/starter/pack/templates/tree_submission.json").read_text(encoding="utf-8"))
    pub_tree, _ = export_site_v2.export_publish_request(tpl_tree, live_bin, mode_profile="rust_v21")
    pp_1e2 = next(p for p in pub_tree["priced"] if p["board"] == "pp" and p["delta"] == "1e-2")
    full_1e2 = next(p for p in pub_tree["priced"] if p["board"] == "full" and p["delta"] == "1e-2")
    assert pp_1e2["panel"]["tree"]["schema"] == "forshor.policy-tree/v1"
    assert "TreePolicyQubits.qubits" in pp_1e2["panel"]["qubitsLabel"]
    assert "fullQubitsProof" in full_1e2["panel"]["tree"]
    assert "TreePolicyFullQubits.fullQubits" in full_1e2["panel"]["fullRun"]["qubitsLabel"]


# ---------------------------------------------------------------- 11. Starter submission, synthesis backends, and leaf export parity
def _main_side_bytes(rel: str) -> bytes:
    """A file as main has it: the working file, or on a pull_request run main's side of the merge commit (its first parent)."""
    if os.environ.get("GITHUB_EVENT_NAME") == "pull_request":
        parents = subprocess.run(["git", "rev-list", "--parents", "-n", "1", "HEAD"], cwd=REPO_ROOT,
                                 capture_output=True, text=True, check=True).stdout.split()
        if len(parents) == 3:
            return subprocess.run(["git", "show", f"{parents[1]}:{rel}"], cwd=REPO_ROOT, capture_output=True, check=True).stdout
    return (REPO_ROOT / rel).read_bytes()


def test_seeded_root_submission_policy_json_and_modified_routing():
    """Main's root `Submission/policy.json` is valid hosted JSON matching the starter template and routes cleanly.

    On a submission pull request the file is the participant's own policy, so the seed and the template are read from
    main's side of the merge commit the pull_request run checks out (its first parent)."""
    sub_path = REPO_ROOT / "Submission" / "policy.json"
    assert sub_path.is_file() and not sub_path.is_symlink()
    raw = _main_side_bytes("Submission/policy.json")
    assert raw == _main_side_bytes("evaluation/starter/pack/templates/pp_submission.json")

    parsed = intake_rust.parse_strict_submission_json(raw)
    validated = intake_rust.validate_submission_doc(parsed, allow_experiment=False)
    assert validated["schema"] == "forshor-rust.submission/v1"
    assert validated["board"] == "pp"
    assert validated["request"]["mode"] == "PhaseProduct"
    assert validated["request"]["exact_widths"] is True
    assert validated["request"]["overflow"] == "grow"
    assert validated["request"]["bands"][0]["k"] == 3
    assert validated["request"]["bands"][0]["threshold"] == 81
    assert "experiment" not in validated

    # Editing an existing Submission/policy.json routes to rust_verifier; editing only Policy.lean stays legacy.
    assert rust_verifier.applies(
        REPO_ROOT,
        get_changed_files=lambda _r: (True, ["Submission/policy.json"], "diff"),
    ) is True
    assert rust_verifier.applies(
        REPO_ROOT,
        get_changed_files=lambda _r: (True, ["TableGeneration/Submission/Policy.lean"], "diff"),
    ) is False
    assert rust_verifier.applies(
        REPO_ROOT,
        get_changed_files=lambda _r: (True, ["Submission/policy.json", "TableGeneration/Submission/Policy.lean"], "diff"),
    ) is True


def test_step_only_phase_product_backend_synthesis_detection_and_export(tmp_path: Path):
    """Step-only `phase_product.<step>.backend` overrides without `synthesis.global` are detected and exported."""
    # Positive detection for backend and legacy rotation_backend spellings without synthesis.global
    for step_spec in (
        {"backend": "fallback"},
        {"backend": "mixed_fallback"},
        {"backend": "direct"},
        {"rotation_backend": "fallback"},
    ):
        sub_only = {
            "submitted_full_run": {
                "schema": "forshor.full-run-selection/v1",
                "design": {
                    "schema": "forshor.design-local/v1",
                    "qft": {},
                    "phase_product": {"step2": step_spec},
                },
            }
        }
        assert export_site_v2._has_synthesis_design(sub_only) is True

    # Negative controls: catalytic, selective_kick, and ross_selinger do NOT trigger synthesis expected-T export
    for non_synth in (
        {"backend": "catalytic", "max_error": "25e-5"},
        {"backend": "selective_kick", "max_gradient_bits": 32},
        {"backend": "ross_selinger"},
    ):
        sub_non = {
            "submitted_full_run": {
                "schema": "forshor.full-run-selection/v1",
                "design": {
                    "schema": "forshor.design-local/v1",
                    "qft": {},
                    "phase_product": {"step2": non_synth},
                },
            }
        }
        assert export_site_v2._has_synthesis_design(sub_non) is False

    # End-to-end export_publish_request for step-only phase_product.step2.backend = "fallback"
    base_runner = _mock_forshor_runner(include_circuit_ir=True)

    def synth_step_runner(binary: Path, payload: Dict[str, Any], catalog: Path | None = None):
        env, res = base_runner(binary, payload, catalog)
        sub = payload.get("submitted") or {}
        pp_steps = ((sub.get("submitted_full_run") or {}).get("design") or {}).get("phase_product") or {}
        step2_m = export_site_v2._step_synthesis_method(pp_steps.get("step2"))
        if payload["board"] == "full" and step2_m in export_site_v2.SYNTHESIS_LAWS:
            bill = copy.deepcopy(res["bill"])
            delta_val = export_site_v2.DELTA_VALUES[payload.get("delta", "1e-2")]
            base_rots = int(bill["rotations"])
            base_eps = 0.5 * delta_val / base_rots
            rs_rate = max(1.0, export_site_v2.ross_selinger_t(base_eps))
            a, b = export_site_v2.SYNTHESIS_LAWS[step2_m]
            m_rate = a * math.log2(1.0 / (2.0 * base_eps)) + b
            step2_rots = int(bill["parts"][1]["rotations"])
            bill["T"] = float(bill["T"]) + step2_rots * (m_rate - rs_rate)
            bill["Q"] = int(bill["Q"]) + 1
            bill["T_kind"] = "expected"
            res = {**res, "bill": bill}
            env = {**env, "result": res}
        return env, res

    dummy_bin = tmp_path / "forshor"
    dummy_bin.write_bytes(b"mock-binary")
    ppe = "e" * 40
    sub_doc = _sample_pp_submission(phase_entry=ppe)
    sub_doc["submitted"] = {
        "submitted_readout": "semiclassical",
        "submitted_full_run": {
            "schema": "forshor.full-run-selection/v1",
            "design": {
                "schema": "forshor.design-local/v1",
                "qft": {},
                "phase_product": {"step2": {"backend": "fallback"}},
            },
        },
    }
    pub, _ = export_site_v2.export_publish_request(
        sub_doc,
        dummy_bin,
        mode_profile="rust_v21",
        runner=synth_step_runner,
    )
    export_site_v2.assert_firewall_clean(pub, allow_rust_v21_edition=True)
    full_1e2 = next(p for p in pub["priced"] if p["board"] == "full" and p["delta"] == "1e-2")
    fr = full_1e2["panel"]["fullRun"]
    assert "synthesis" in fr and "expected" in fr
    syn = fr["synthesis"]
    exp = fr["expected"]
    assert syn["pricingRule"] == "synthesis-methods-v1"
    assert syn["route"] == "reference-measured"
    assert syn["design"] == {"global": None, "sites": {"step2": "fallback"}}
    assert set(syn["sites"].keys()) == {"step2"}
    assert "rest" not in syn["sites"]
    assert syn["sites"]["step2"]["method"] == "fallback"
    assert syn["sites"]["step2"]["rotations"] == 1_000_000
    assert set(syn["methods"].keys()) == {"fallback"}
    assert syn["qubitsExtraUnproved"] == 1
    assert exp["tKind"] == "expected"
    assert exp["methods"] == ["rotation-fallback"]
    assert len(exp["terms"]) == 1
    assert exp["terms"][0]["scope"] == "step:step2"
    assert exp["terms"][0]["qubits"] == 1
    assert full_1e2["row"]["tKind"] == "expected"
    assert math.isclose(full_1e2["row"]["T"], exp["T"], rel_tol=1e-12)
    assert full_1e2["row"]["qubits"] == exp["qubits"]


def test_signed_product_and_uniform_leaf_export_in_build_leaf_block(tmp_path: Path):
    """`_build_leaf_block` and `export_publish_request` export schema-valid `signed_product` and `uniform` blocks."""
    # 1. signed_product on standalone PP board
    w = 13
    m_leaves = 6561
    saving_pp = m_leaves * (24 * w - 16)
    base_pp_t = 24_921_215.5
    base_pp_q = 4207
    extra_pp_q = 0
    pp_leaf_bill = {
        "Q": base_pp_q + extra_pp_q,
        "T": base_pp_t - saving_pp,
        "T_kind": "deterministic",
        "attribution": {
            "method": "signed_product",
            "shapes": {str(w): m_leaves},
            "shell_saving_T": saving_pp,
            "base_T": 18_000_000,
            "extra_Q": extra_pp_q,
            "rotations": m_leaves * 2 * w,
        },
    }
    pp_blk = export_site_v2._build_leaf_block(
        {"schema": "forshor.phase-leaf/v1", "form": "signed_product"},
        "pp",
        "1e-2",
        pp_leaf_bill,
        base_block={"T": base_pp_t, "qubits": base_pp_q},
    )
    assert pp_blk["schema"] == "forshor.phase-leaf-price/v1"
    assert pp_blk["form"] == "signed_product"
    assert pp_blk["rule"] == "signed-product-leaf-v1"
    assert pp_blk["tKind"] == "deterministic"
    assert pp_blk["ledger"] == {"rule": "run_ledger_unchanged"}
    assert "sites" not in pp_blk
    assert "qubits" not in pp_blk  # extraQubits == 0 -> baseQubits
    p_pp = pp_blk["params"]
    assert p_pp["baseT"] == base_pp_t
    assert p_pp["baseQubits"] == base_pp_q
    assert p_pp["shellDeltaT"] == -saving_pp
    assert p_pp["extraQubits"] == 0
    assert p_pp["qubitRule"] == "largest_leaf_charge_per_phase"
    assert p_pp["ruleSha256"].startswith("sha256:") and len(p_pp["ruleSha256"]) == 71
    assert p_pp["shapes"] == [
        {"lx": 13, "lz": 13, "leaves": 6561, "shellT": 16 * 13 * 13, "boardT": 16 * 13 * 13 + 24 * 13 - 16}
    ]
    assert math.isclose(pp_blk["rankedT"], p_pp["baseT"] + p_pp["shellDeltaT"], rel_tol=1e-12)

    # 2. signed_product on full board (with ForShor-Rust shell_sites + compiled policy walk)
    sub_doc = _sample_pp_submission()
    compiled = export_site_v2.CompiledPolicy(sub_doc["request"], title="signed-test")
    widths = {"xW": 4095, "yW": 2048, "workW": 2347, "scratchW": 4398}
    full_run_stub: Dict[str, Any] = {
        "widths": widths,
        "parts": [],
        "readout": {"T": 3_000_000_000_000.0, "qubits": 9000},
    }
    shell_sites: Dict[str, Any] = {}
    sites_meta: Dict[str, Any] = {}
    total_saving = 0
    widest_charge = 0
    for sname, calls in (
        ("step1", 4095),
        ("step2", 4095),
        ("step4", 8190),
        ("step5", 4095),
        ("data", 8190),
        ("work", 8190),
        ("scratch", 16380),
    ):
        shapes_map = export_site_v2._trace_full_site_shapes(compiled, full_run_stub, sname)
        s_rows = export_site_v2._normalize_signed_product_shapes(shapes_map)
        site_save = calls * sum(s["leaves"] * (s["boardT"] - s["shellT"]) for s in s_rows)
        site_charge = max(export_site_v2._signed_product_leaf_charge(s["lx"], s["lz"]) for s in s_rows)
        total_saving += site_save
        widest_charge = max(widest_charge, site_charge)
        shell_sites[sname] = {"saving_T": site_save, "native_peak": 100, "transient_extra": site_charge}
        sites_meta[sname] = {"count": calls}

    base_full_t = 3_000_000_000_000.0
    base_full_q = 9000
    extra_full_q = min(15, widest_charge)
    full_leaf_bill = {
        "Q": base_full_q + extra_full_q,
        "T": base_full_t - total_saving,
        "T_kind": "deterministic",
        "attribution": {
            "readout": "semiclassical",
            "shell_saving_T": total_saving,
            "shell_sites": shell_sites,
            "sites": sites_meta,
        },
    }
    full_blk = export_site_v2._build_leaf_block(
        {"schema": "forshor.phase-leaf/v1", "form": "signed_product"},
        "full",
        "1e-2",
        full_leaf_bill,
        base_block={"T": base_full_t, "qubits": base_full_q},
        full_run=full_run_stub,
        compiled=compiled,
    )
    assert full_blk["schema"] == "forshor.phase-leaf-price/v1"
    assert full_blk["form"] == "signed_product"
    assert full_blk["rule"] == "signed-product-leaf-v1"
    assert full_blk["tKind"] == "deterministic"
    assert full_blk["qubits"] == base_full_q + extra_full_q
    assert full_blk["ledger"] == {"rule": "run_ledger_unchanged"}
    p_full = full_blk["params"]
    assert p_full["route"] == "reference-measured"
    assert p_full["baseExpected"] is False
    assert p_full["shellDeltaT"] == -total_saving
    assert p_full["extraQubits"] == extra_full_q
    assert p_full["qubitRule"] == "largest_leaf_charge_per_phase"
    expected_site_keys = {"step1", "step2", "step4", "step5", "qft_data", "qft_work", "qft_scratch"}
    assert set(full_blk["sites"].keys()) == expected_site_keys
    assert {k for k in p_full if k.startswith("shapes_")} == {f"shapes_{s}" for s in expected_site_keys}
    assert sum(rec["deltaT"] for rec in full_blk["sites"].values()) == p_full["shellDeltaT"]
    for sk, rec in full_blk["sites"].items():
        assert set(rec.keys()) == {"calls", "controlled", "deltaT", "leaves", "charge"}
        assert rec["controlled"] is (sk in ("step1", "step5"))
        shs = p_full[f"shapes_{sk}"]
        assert rec["leaves"] == rec["calls"] * sum(s["leaves"] for s in shs)
        assert rec["deltaT"] == rec["calls"] * sum(s["leaves"] * (s["shellT"] - s["boardT"]) for s in shs)
        assert rec["charge"] == max(export_site_v2._signed_product_leaf_charge(s["lx"], s["lz"]) for s in shs)

    # signed_product on ptp is refused
    with pytest.raises(ValueError, match="R:signed-product-ptp"):
        export_site_v2._build_leaf_block(
            {"schema": "forshor.phase-leaf/v1", "form": "signed_product"},
            "ptp",
            "1e-2",
            pp_leaf_bill,
        )

    # 3. uniform leaf on pp in _build_leaf_block (maps cleanly to primitiveSchema catalyticB2, no ValueError!)
    b2_bits = 30
    b2_sites = 112_500
    arith_t = 12_000_000
    phase_t = b2_sites * (4 * (b2_bits - 3) + 1)
    prep_t = 1500
    pp_uniform_bill = {
        "Q": 4450,
        "T": float(arith_t + phase_t + prep_t),
        "T_kind": "deterministic",
        "attribution": {
            "method": "catalytic-b2",
            "sites": b2_sites,
            "bits": b2_bits,
            "resident": b2_bits - 3,
            "arithmetic_T": arith_t,
            "phase_T": phase_t,
            "prep_T": prep_t,
        },
    }
    uni_pp_blk = export_site_v2._build_leaf_block(
        {"schema": "forshor.phase-leaf/v1", "form": "uniform"},
        "pp",
        "1e-2",
        pp_uniform_bill,
        panel={"gateCounts": {"measurement": 100}},
    )
    assert uni_pp_blk["backend"] == "catalytic-b2"
    assert uni_pp_blk["primitive"] == "catalyticB2"
    assert uni_pp_blk["board"] == "pp"
    assert uni_pp_blk["tKind"] == "deterministic"
    assert uni_pp_blk["rankedTKind"] == "deterministic"
    assert uni_pp_blk["rankedT"] == arith_t + phase_t + prep_t
    assert uni_pp_blk["tDeterministic"] == arith_t + phase_t + prep_t
    assert uni_pp_blk["tExpectedAdaptive"] is None
    assert uni_pp_blk["detail"]["angleRule"] == "standalone-angle-uniform-b2/v1"
    assert uni_pp_blk["detail"]["b"] == b2_bits
    assert uni_pp_blk["detail"]["residentSlots"] == b2_bits - 3

    # 4. uniform leaf on full in _build_leaf_block (maps cleanly to fullPrimitiveB2Schema, no ValueError!)
    full_b2 = 34
    full_b2_sites = 1_000_000
    full_rs_rots = 4094
    full_t_base = 5_000_000
    full_phase_t = full_b2_sites * (4 * (full_b2 - 3) + 1)
    pool_f = export_site_v2.DELTA_EXACT["1e-2"] / 2
    prep_f = pool_f / 10
    avail_f = pool_f - prep_f
    synth_f = avail_f - avail_f / 2
    eps_f = export_site_v2.floor_double(synth_f / full_rs_rots)
    rs_rate_f = max(1.0, export_site_v2.ross_selinger_t(eps_f))
    full_prep_t = 2000.0
    full_tot_t = float(full_t_base + full_phase_t + full_rs_rots * rs_rate_f + full_prep_t)
    full_uniform_bill = {
        "Q": 9000 + (full_b2 - 3) + 12,
        "T": full_tot_t,
        "T_kind": "deterministic",
        "attribution": {
            "readout": "semiclassical",
            "base_T": full_t_base + full_phase_t,
            "rotations": full_rs_rots,
            "prep_T": full_prep_t,
            "registers": 8750,
            "peak_extra": 250,
            "B2": {"b": full_b2, "sites": full_b2_sites, "phase_T": full_phase_t},
        },
    }
    uni_full_blk = export_site_v2._build_leaf_block(
        {"schema": "forshor.phase-leaf/v1", "form": "uniform"},
        "full",
        "1e-2",
        full_uniform_bill,
    )
    assert uni_full_blk["primitive"] == "catalyticB2"
    assert uni_full_blk["backend"] == "catalytic-b2"
    assert uni_full_blk["mode"] == "full-board-primitive-reference-measured"
    assert uni_full_blk["pricingRule"] == "full-board-primitive-b2-v1"
    assert uni_full_blk["tKind"] == "deterministic"
    assert uni_full_blk["rankedTKind"] == "deterministic"
    assert uni_full_blk["b2Sites"] == full_b2_sites
    assert uni_full_blk["rsRotations"] == full_rs_rots
    assert uni_full_blk["catalyst"]["b2"] == full_b2
    assert math.isclose(uni_full_blk["rankedT"], full_tot_t, rel_tol=1e-12)

    # 5. End-to-end normalize_uniform_leaf in export_publish_request & intake_rust: publishes primitive blocks, no leaf block!
    norm = export_site_v2.normalize_uniform_leaf(
        {"submitted_phase_leaf": {"schema": "forshor.phase-leaf/v1", "form": "uniform"}},
        "PhaseProduct",
    )
    assert norm == {
        "submitted_primitive": {
            "schema": "forshor.primitive-selection/v1",
            "scope": "pp",
            "backend": "catalytic-b2",
        }
    }


def test_plain_board_full_without_phase_product_entry_parity_between_intake_and_export(tmp_path: Path):
    """Plain `board: "full"` without `phaseProductEntry` or full-only overlays resolves identically to `['pp', 'full']`."""
    runner = _mock_forshor_runner(include_circuit_ir=True)
    dummy_bin = tmp_path / "forshor"
    dummy_bin.write_bytes(b"mock-binary")

    plain_full = _sample_pp_submission()
    plain_full["board"] = "full"
    plain_full["submitted"] = {}
    assert "phaseProductEntry" not in plain_full

    # Both resolve_boards, intake_rust.verify_only, and export_site_v2.export_publish_request agree 100%!
    resolved_boards, resolved_parent = export_site_v2.resolve_boards(plain_full)
    assert resolved_boards == ["pp", "full"]
    assert resolved_parent is None

    sub_file = tmp_path / "plain_full.json"
    sub_file.write_text(json.dumps(plain_full, indent=2), encoding="utf-8")
    ver_out = tmp_path / "ver.json"
    res_out = tmp_path / "res.json"
    v_res = intake_rust.verify_only(
        source_path=sub_file,
        binary=dummy_bin,
        login="alice",
        verification_out=ver_out,
        result_out=res_out,
        runner=runner,
    )
    assert v_res["verified"] is True
    assert v_res["policy"]["boards"] == ["pp", "full"]
    v_doc = json.loads(ver_out.read_text(encoding="utf-8"))
    assert v_doc["boards"] == ["pp", "full"]
    assert sorted(v_doc["bills"].keys()) == sorted(
        f"{b}/{d}" for b in ("pp", "full") for d in export_site_v2.DELTA_KEYS
    )

    pub_req, sidecar = export_site_v2.export_publish_request(
        plain_full,
        dummy_bin,
        mode_profile="rust_v21",
        runner=runner,
    )
    export_site_v2.assert_firewall_clean(pub_req, allow_rust_v21_edition=True)
    assert pub_req["submission"]["boards"] == ["pp", "full"]
    assert "primitiveFrom" not in pub_req["submission"]
    assert sidecar["boards"] == ["pp", "full"]
    assert len(pub_req["priced"]) == 8  # {pp, full} x 4 deltas

    # Contrast: full with explicit phaseProductEntry OR full-only overlay stays ["full"] in BOTH!
    ppe = "f" * 40
    with_ppe = _sample_pp_submission(phase_entry=ppe)
    assert export_site_v2.resolve_boards(with_ppe) == (["full"], ppe)
    step_full = copy.deepcopy(plain_full)
    step_full["submitted"] = {
        "submitted_full_run": {
            "schema": "forshor.full-run-selection/v1",
            "design": {
                "schema": "forshor.design-local/v1",
                "qft": {},
                "phase_product": {"step2": {"backend": "fallback"}},
            },
        }
    }
    step_boards, step_parent = export_site_v2.resolve_boards(step_full)
    assert step_boards == ["full"] and step_parent is not None


# ---------------------------------------------------------------- 12. Extended Search Space, k<=64, 4096 bands & Live Parity
def _make_synthetic_pp_band(k: int, threshold: int = 128, *, with_inv_cert: bool = False) -> Dict[str, Any]:
    """Build a syntactically valid PP band of arity `k` with `2*k - 1` distinct points & checkpoints."""
    n_pts = 2 * k - 1
    pts: list[list[Any]] = [[False, 0], [True, 0]]
    v = 1
    while len(pts) < n_pts:
        pts.append([False, v])
        if len(pts) < n_pts:
            pts.append([False, -v])
        v += 1
    ops = [[4, i % k] for i in range(n_pts)]
    band: Dict[str, Any] = {"threshold": threshold, "k": k, "points": pts, "ops": ops}
    if with_inv_cert:
        dim = n_pts
        band["inv_cert"] = {
            "inv_t_flat": [1 if r == c else 0 for r in range(dim) for c in range(dim)],
            "scale_d": 1,
        }
    return band


def _sample_mlowgate_doc(*, noncausal: bool = False, nested_meas: bool = False) -> Dict[str, Any]:
    body: list[Dict[str, Any]] = [
        {"op": "H", "q": 0},
        {"op": "Toffoli", "c1": 0, "c2": 1, "target": 2},
        {"op": "ffPhase", "q": 0, "j": 1 if noncausal else 0},
        {"op": "H", "q": 0},
        {"op": "measureReset", "q": 0},
    ]
    if nested_meas:
        body[0] = {"op": "seq", "body": [{"op": "measureReset", "q": 0}]}
    return {
        "schema": intake_rust.MLOWGATE_SCHEMA,
        "bit_order": "lsb_first",
        "angle_unit": "pi",
        "record": intake_rust.MLOWGATE_RECORD_TEXT,
        "ff_angle_rule": intake_rust.MLOWGATE_FF_RULE_TEXT,
        "num_measurements": 1,
        "meta": {"control": 0, "rounds": 1},
        "circuit": {"op": "seq", "body": body},
    }


def test_extended_arity_k64_band_cap_4096_and_inv_cert():
    """Native `2 <= k <= 64` (bands & tree, with/without `inv_cert`) and `1..4096` bands across intake_rust & starter."""
    sys.path.insert(0, str(EVAL_DIR / "starter" / "pack"))
    import starter

    # 1. k = 64 (127-point PP) without inv_cert AND with inv_cert AND with tree passes BOTH validators!
    for use_cert in (False, True):
        band64 = _make_synthetic_pp_band(64, threshold=256, with_inv_cert=use_cert)
        sub64 = {
            "schema": "forshor-rust.submission/v1",
            "board": "pp",
            "request": {
                "mode": "PhaseProduct",
                "bands": [band64],
                "exact_widths": True,
                "scratch_negation": False,
                "overflow": "grow",
            },
            "submitted": {},
        }
        v_in = intake_rust.validate_submission_doc(sub64, allow_experiment=False)
        v_st = starter.validate_native_submission(sub64, allow_experiment=False)
        assert v_in["request"]["bands"][0]["k"] == 64
        assert v_st["request"]["bands"][0]["k"] == 64
        assert ("inv_cert" in v_in["request"]["bands"][0]) is use_cert

    # k = 64 tree (`2 * 64 - 1 = 127` leaf children) passes BOTH!
    tree64 = [2, 0, 127] + [0] * 127
    sub64_tree = {
        "board": "pp",
        "request": {"mode": "PhaseProduct", "bands": [_make_synthetic_pp_band(64, 256)], "tree": tree64},
        "submitted": {},
    }
    assert intake_rust.validate_submission_doc(sub64_tree, allow_experiment=False)["request"]["tree"] == tree64
    assert starter.validate_native_submission(sub64_tree, allow_experiment=False)["request"]["tree"] == tree64

    # 2. k = 65 (with or without inv_cert) and k = 1 REFUSED by BOTH!
    for bad_k in (1, 65):
        bad_band = _make_synthetic_pp_band(max(2, bad_k), threshold=256)
        bad_band["k"] = bad_k
        bad_doc = {"board": "pp", "request": {"mode": "PhaseProduct", "bands": [bad_band]}, "submitted": {}}
        with pytest.raises(intake_rust.StrictSubmissionError):
            intake_rust.validate_submission_doc(bad_doc)
        with pytest.raises(starter.StarterError):
            starter.validate_native_submission(bad_doc)

    # 3. Malformed inv_cert (scale_d=0, wrong length, unknown key) REFUSED by BOTH!
    base_cert = _make_synthetic_pp_band(4, 32, with_inv_cert=True)
    for mut in (
        lambda c: c.update(scale_d=0),
        lambda c: c.update(inv_t_flat=[1, 0, 0]),
        lambda c: c.update(extra=1),
        lambda c: c.update(scale_d="1"),
    ):
        b_mut = copy.deepcopy(base_cert)
        mut(b_mut["inv_cert"])
        d_mut = {"board": "pp", "request": {"mode": "PhaseProduct", "bands": [b_mut]}, "submitted": {}}
        with pytest.raises(intake_rust.StrictSubmissionError):
            intake_rust.validate_submission_doc(d_mut)
        with pytest.raises(starter.StarterError):
            starter.validate_native_submission(d_mut)

    # 4. 300 bands passes BOTH; 4097 bands REFUSED by BOTH!
    k2_pts = [[False, 0], [False, -1], [False, 1]]
    k2_ops = [[4, 0], [2, 1], [3, 0, 1, 0, 0], [4, 0], [2, 1], [3, 0, 1, 0, 0], [3, 0, 1, 0, 0], [4, 0], [3, 0, 1, 1, 0]]
    bands_300 = [{"threshold": 1000 - i, "k": 2, "points": k2_pts, "ops": k2_ops} for i in range(300)]
    doc_300 = {"board": "pp", "request": {"mode": "PhaseProduct", "bands": bands_300}, "submitted": {}}
    assert len(intake_rust.validate_submission_doc(doc_300, allow_experiment=False)["request"]["bands"]) == 300
    assert len(starter.validate_native_submission(doc_300, allow_experiment=False)["request"]["bands"]) == 300

    bands_4097 = [{"threshold": 5000 - i, "k": 2, "points": k2_pts, "ops": k2_ops} for i in range(4097)]
    doc_4097 = {"board": "pp", "request": {"mode": "PhaseProduct", "bands": bands_4097}, "submitted": {}}
    with pytest.raises(intake_rust.StrictSubmissionError, match="4096"):
        intake_rust.validate_submission_doc(doc_4097)
    with pytest.raises(starter.StarterError, match="4096"):
        starter.validate_native_submission(doc_4097)


def test_compose_auto_routing_and_4delta_fanout(tmp_path: Path):
    """All compose-unlocked full axes auto-route cleanly to `board: 'compose'` with full 4-delta fan-out."""
    sys.path.insert(0, str(EVAL_DIR / "starter" / "pack"))
    import starter

    ppe = "b" * 40
    base_full = _sample_pp_submission(phase_entry=ppe)

    # Every compose-unlocked full axis must validate in BOTH validators and auto-route to board="compose"!
    auto_cases: list[tuple[str, Dict[str, Any]]] = [
        ("scratch_neg_full", {**base_full, "request": {**base_full["request"], "scratch_negation": True}}),
        ("step1_ctrl_kick", {**base_full, "submitted": {
            "submitted_readout": "semiclassical",
            "submitted_full_run": {"schema": "forshor.full-run-selection/v1", "design": {
                "schema": "forshor.design-local/v1", "qft": {},
                "phase_product": {"step1": {"backend": "selective_kick", "max_gradient_bits": 16}},
            }},
        }}),
        ("step5_ctrl_kick", {**base_full, "submitted": {
            "submitted_readout": "semiclassical",
            "submitted_full_run": {"schema": "forshor.full-run-selection/v1", "design": {
                "schema": "forshor.design-local/v1", "qft": {},
                "phase_product": {"step5": {"backend": "selective_kick", "max_gradient_bits": 16}},
            }},
        }}),
        ("hrs_cat_step4", {**base_full, "submitted": {
            "submitted_readout": "semiclassical",
            "submitted_comparator": "HRS-PP-hybrid",
            "submitted_full_run": {"schema": "forshor.full-run-selection/v1", "design": {
                "schema": "forshor.design-local/v1", "qft": {},
                "phase_product": {"step4": {"backend": "catalytic", "max_error": "2e-7"}},
            }},
        }}),
        ("hrs_7slot_4pow7", {**base_full, "submitted": {
            "submitted_readout": "semiclassical",
            "submitted_comparator": "HRS-PP-hybrid",
            "submitted_hybrid_step3": "flag_carry",
            "submitted_scaled_catalytic_route": "B-ext",
            "submitted_hybrid_approx_ct": {
                "schema": "forshor.hybrid-approx-ct/v2",
                "t1": {"cut": "truncated", "t": 40},
                "t2": {"cut": "leading_bit", "t": 40},
                "t5": {"cut": "classic", "m": 40},
                "wide": {"cut": "leading_bit", "t": 40},
                "carry": {"cut": "classic", "m": 40},
                "accum": {"cut": "truncated", "t": 40},
                "low": {"cut": "classic", "m": 40},
            },
        }}),
        ("quotient_stream", {**base_full, "multiplier": "quotient_stream", "submitted": {"submitted_readout": "semiclassical"}}),
        ("leaf_hwp", {**base_full, "submitted": {"submitted_readout": "semiclassical", "submitted_phase_leaf": {"schema": "forshor.phase-leaf/v1", "form": "hwp", "r_cap": 8, "measured_uncompute": False}}}),
        ("leaf_load_free", {**base_full, "submitted": {"submitted_readout": "semiclassical", "submitted_phase_leaf": {"schema": "forshor.phase-leaf/v1", "form": "load_free_leaf_p", "catalyst_bits": 40, "mixed_rounding": True, "fresh_rng": True}}}),
        ("primitive_adaptive_b3", {**base_full, "submitted": {"submitted_readout": "semiclassical", "submitted_primitive": {"schema": "forshor.primitive-selection/v1", "scope": "pp", "backend": "adaptive-b3"}}}),
        ("mlowgate", {**base_full, "mlowgate": _sample_mlowgate_doc(), "submitted": {"submitted_readout": "semiclassical"}}),
        ("parity_iqft", {**base_full, "power_order": "descending", "parity_iqft": {"cutoff": 2, "words": [{"d": 2, "negative": "t"}]}, "submitted": {}}),
    ]

    for label, doc in auto_cases:
        v_in = intake_rust.validate_submission_doc(doc, allow_experiment=False)
        v_st = starter.validate_native_submission(doc, allow_experiment=False)
        assert intake_rust.needs_compose_route(v_in) is True, label
        assert starter.needs_compose_route(v_st) is True, label
        cli_in = intake_rust._build_cli_request(v_in, "full", "3e-4", is_shave=False)
        cli_st = starter.build_cli_payload({**v_st, "delta": "3e-4"})
        assert cli_in["board"] == "compose" and cli_in["contract_version"] == 1, label
        assert cli_st["board"] == "compose" and cli_st["contract_version"] == 1, label
        # The rotation pool is delta / 2 less the design's fixed reservations less 1 ppb (the error budget, strictly
        # below delta / 2), the same in both.
        reserved = math.ceil(intake_rust._fixed_reserved_fraction(v_in) * 1_000_000_000)
        assert cli_in["pool_ppb"] == cli_st["pool_ppb"] == 150_000 - reserved - 1, label
        if label in ("step1_ctrl_kick", "step5_ctrl_kick"):
            assert "modulus" in cli_in["transforms"] and "base" in cli_in["transforms"]
        if label == "parity_iqft":
            assert "iqft" in cli_in and "parity_iqft" not in cli_in

    # An ancilla-free design the composed wire format prices with a catalytic uncontrolled step is offered (its census is
    # printed); catalysis on a controlled step stays refused up front (compose_ancilla_free_not_offered).
    def shave_cat(step: str) -> Dict[str, Any]:
        return {**base_full, "request": {**base_full["request"], "overflow": "shave"}, "submitted": {
            "submitted_readout": "semiclassical",
            "submitted_full_run": {"schema": "forshor.full-run-selection/v1", "design": {
                "schema": "forshor.design-local/v1", "qft": {}, "phase_product": {step: {"backend": "catalytic", "max_error": "2e-7"}}}}}}
    intake_rust.validate_submission_doc(shave_cat("step2"), allow_experiment=False)
    starter.validate_native_submission(shave_cat("step2"), allow_experiment=False)
    with pytest.raises(intake_rust.StrictSubmissionError, match="^compose_ancilla_free_not_offered: "):
        intake_rust.validate_submission_doc(shave_cat("step1"), allow_experiment=False)
    with pytest.raises(starter.StarterError, match="^compose_ancilla_free_not_offered: "):
        starter.validate_native_submission(shave_cat("step1"), allow_experiment=False)

    # Product extended axes: pp_modmul_score, ptp_squarer_a2z, exact_widths=False, uniform/adaptive_b3 on ptp
    pp_mm = _sample_pp_submission()
    pp_mm["request"]["pp_modmul_score"] = True
    assert intake_rust.validate_submission_doc(pp_mm, allow_experiment=False)["request"]["pp_modmul_score"] is True
    assert starter.validate_native_submission(pp_mm, allow_experiment=False)["request"]["pp_modmul_score"] is True

    pp_scan = _sample_pp_submission()
    pp_scan["request"]["exact_widths"] = False
    assert intake_rust.validate_submission_doc(pp_scan, allow_experiment=False)["request"]["exact_widths"] is False
    assert starter.validate_native_submission(pp_scan, allow_experiment=False)["request"]["exact_widths"] is False

    # An A^2 Z squarer is not the board's circuit: refused by both intake and the starter pack.
    ptp_sq = _sample_ptp_submission()
    ptp_sq["request"]["ptp_squarer_a2z"] = True
    ptp_sq["request"]["widths"] = [80, 80, 66]
    with pytest.raises(intake_rust.StrictSubmissionError, match="^ptp_squarer_a2z_refused: "):
        intake_rust.validate_submission_doc(ptp_sq, allow_experiment=False)
    with pytest.raises(starter.StarterError, match="^ptp_squarer_a2z_refused: "):
        starter.validate_native_submission(ptp_sq, allow_experiment=False)

    ptp_lf = _sample_ptp_submission()
    ptp_lf["submitted"] = {"submitted_phase_leaf": {"schema": "forshor.phase-leaf/v1", "form": "uniform"}}
    assert intake_rust.validate_submission_doc(ptp_lf, allow_experiment=False)["submitted"]["submitted_phase_leaf"]["form"] == "uniform"
    assert starter.validate_native_submission(ptp_lf, allow_experiment=False)["submitted"]["submitted_phase_leaf"]["form"] == "uniform"

    # adaptive_b3 is not a leaf (ForShor-Rust offers adaptive-b3 only as a primitive selector): the intake and the starter
    # pack refuse it by name, with one sentence, on every board and as a compose leaf.
    assert intake_rust.ADAPTIVE_B3_LEAF_REFUSAL == starter.ADAPTIVE_B3_LEAF_REFUSAL
    b3_leaf = {"schema": "forshor.phase-leaf/v1", "form": "adaptive_b3"}
    b3_docs = {
        "pp": {**_sample_pp_submission(), "submitted": {"submitted_phase_leaf": b3_leaf}},
        "ptp": {**_sample_ptp_submission(), "submitted": {"submitted_phase_leaf": b3_leaf}},
        "full": {**base_full, "submitted": {"submitted_readout": "semiclassical", "submitted_phase_leaf": b3_leaf}},
        "compose": {**json.loads((REPO_ROOT / "evaluation/starter/pack/templates/compose_extended_submission.json").read_text(encoding="utf-8")),
                    "leaf": {"form": "adaptive_b3"}},
    }
    for board, doc in b3_docs.items():
        with pytest.raises(intake_rust.StrictSubmissionError) as e_in:
            intake_rust.validate_submission_doc(doc, allow_experiment=False)
        assert str(e_in.value) == intake_rust.ADAPTIVE_B3_LEAF_REFUSAL, board
        with pytest.raises(starter.StarterError) as e_st:
            starter.validate_native_submission(doc, allow_experiment=False)
        assert str(e_st.value) == starter.ADAPTIVE_B3_LEAF_REFUSAL, board

    # Verify full 4-delta fan-out on shave PP, HRS full, and direct board="compose" via verify_only + rust_verifier!
    compose_tpl_path = REPO_ROOT / "evaluation/starter/pack/templates/compose_extended_submission.json"
    seen_pools: list[int] = []

    def compose_mock_runner(_binary: Path, payload: Dict[str, Any], _catalog: Path | None = None):
        seen_pools.append(payload.get("pool_ppb", -1))
        cir = _sample_circuit_ir(engine_id="forshor_rust_compose")
        res = {
            "ok": True,
            "board": "compose",
            "state": "composition_evaluation",
            "edition": "e" * 64,
            "input_sha256": epoch_rust.sha256_canonical(payload),
            "evaluations": [{
                "instances": [{
                    "Q_live": 6963,
                    "Q": 7844,
                    "charges": {"base_T": "1000000", "rotations": "50000"},
                    "price": {"T_model": 1_883_171_041_933.95, "kind": "model_only", "aggregation": "deterministic_model"},
                    # ForShor-Rust's combined ceiling: the pool plus the template's 4e-7 Fourier reservation.
                    "error": {"combined_ceiling_ppb": payload["pool_ppb"] + 400},
                }]
            }],
            "circuit_ir": cir,
        }
        env = {
            "schema": "forshor.envelope/v2",
            "ok": True,
            "board": "compose",
            "status": "accepted",
            "c_post": "UNPRICED",
            "assurance_grade": "S5",
            "cost_basis": "FIT",
            "edition": "e" * 64,
            "input_sha256": res["input_sha256"],
            "result": res,
        }
        return env, res

    dummy_bin = tmp_path / "forshor"
    dummy_bin.write_bytes(b"mock-binary")
    v_out = tmp_path / "comp_ver.json"
    r_out = tmp_path / "comp_res.json"
    c_res = intake_rust.verify_only(
        source_path=compose_tpl_path,
        binary=dummy_bin,
        login="alice",
        verification_out=v_out,
        result_out=r_out,
        require_circuit_ir=True,
        runner=compose_mock_runner,
    )
    assert c_res["verified"] is True
    assert c_res["policy"]["board"] == "compose"
    assert c_res["policy"]["mode"] == "Compose"
    assert c_res["policy"]["qualtranAgree"] is True
    # delta / 2 less the template's 400 ppb of reservations less 1 ppb, at every delta (the error budget).
    assert seen_pools == [4_999_599, 149_599, 49_599, 99]
    v_doc = json.loads(v_out.read_text(encoding="utf-8"))
    # `compose` is the wire format sent to the binary; the result is billed (and published) on the Order Finding board.
    assert v_doc["boards"] == ["full"]
    assert sorted(v_doc["bills"].keys()) == ["full/1e-2", "full/1e-4", "full/1e-6", "full/3e-4"]
    assert all(b["cli_board"] == "compose" for b in v_doc["bills"].values())
    assert v_doc["bills"]["full/1e-2"]["Q"] == 6963
    assert v_doc["bills"]["full/1e-2"]["Q_disjoint"] == 7844

    # rust_verifier preflight accepts board="compose" cleanly!
    comp_repo = tmp_path / "comp_repo"
    (comp_repo / "Submission").mkdir(parents=True)
    (comp_repo / "Submission/policy.json").write_bytes(compose_tpl_path.read_bytes())
    pre_out = tmp_path / "comp_pre"
    rc = rust_verifier.run(
        comp_repo,
        pre_out,
        get_changed_files=lambda _r: (True, ["Submission/policy.json"], "diff"),
        preflight=True,
    )
    assert rc == 0
    pre_res = json.loads((pre_out / "table-generation-submission-result.json").read_text(encoding="utf-8"))
    assert pre_res["status"] == "success"
    assert "compose, 1 module(s)" in pre_res["checks"][1]["details"]


def test_extended_principled_refusals_fail_closed():
    """Every principled extended conflict refuses fail-closed identically in BOTH intake_rust and starter."""
    sys.path.insert(0, str(EVAL_DIR / "starter" / "pack"))
    import starter

    pp = _sample_pp_submission()
    ptp = _sample_ptp_submission()
    full = _sample_pp_submission(phase_entry="c" * 40)

    bad_cases: list[tuple[str, Dict[str, Any], str]] = [
        ("sliced_and_scratch", {**pp, "request": {**pp["request"], "sliced_add": True, "scratch_negation": True}}, "sliced_options"),
        ("shave_and_sliced", {**pp, "request": {**pp["request"], "overflow": "shave", "sliced_add": True}}, "shave_options"),
        ("shave_and_scratch", {**pp, "request": {**pp["request"], "overflow": "shave", "scratch_negation": True}}, "shave_options"),
        ("shave_and_scan", {**pp, "request": {**pp["request"], "overflow": "shave", "exact_widths": False}}, "shave_options"),
        ("mixed_shave_and_sliced", {**pp, "request": {**pp["request"], "overflow": ["grow", "shave"], "sliced_add": True}}, "shave_options"),
        ("grow_af_node_opt", {**pp, "request": {**pp["request"], "external_borrow": "external"}}, "shave_node_options"),
        ("mixed_ov_kick_form", {**pp, "request": {**pp["request"], "overflow": ["grow", "shave"], "kick_form": "b2u"}}, "mixed_overflow_kick_form"),
        ("pp_modmul_on_ptp", {**ptp, "request": {**ptp["request"], "pp_modmul_score": True}}, "pp_modmul_requires_pp"),
        ("ptp_squarer_on_pp", {**pp, "request": {**pp["request"], "ptp_squarer_a2z": True}}, "ptp_squarer_a2z_refused"),
        ("ptp_squarer_on_ptp", {**ptp, "request": {**ptp["request"], "ptp_squarer_a2z": True}}, "ptp_squarer_a2z_refused"),
        ("ptp_squarer_unequal_ab", {**ptp, "request": {**ptp["request"], "ptp_squarer_a2z": True, "widths": [128, 64, 128]}}, "ptp_squarer_a2z_refused"),
        ("ptp_squarer_mixed_ov", {**ptp, "request": {**ptp["request"], "ptp_squarer_a2z": True, "overflow": ["grow", "shave"]}}, "ptp_squarer_a2z_refused"),
        ("hwp_measured_uncompute_full", {**full, "submitted": {"submitted_readout": "semiclassical", "submitted_phase_leaf": {"schema": "forshor.phase-leaf/v1", "form": "hwp", "r_cap": 8, "measured_uncompute": True}}}, "measure_under_control"),
        ("load_free_seed_not_fresh_full", {**full, "submitted": {"submitted_readout": "semiclassical", "submitted_phase_leaf": {"schema": "forshor.phase-leaf/v1", "form": "load_free_leaf_p", "catalyst_bits": 32, "mixed_rounding": True, "fresh_rng": False}}}, "seed_not_fresh"),
        ("hrs_plus_quotient_full", {**full, "multiplier": "quotient_stream", "submitted": {"submitted_readout": "semiclassical", "submitted_comparator": "HRS-PP-hybrid"}}, "comparator_multiplier_conflict"),
        # split_step_compare is not offered (RULE-283): refused by name before it can meet the HRS comparator.
        ("hrs_plus_split_full", {**full, "multiplier": "split_step_compare", "submitted": {"submitted_readout": "semiclassical", "submitted_comparator": "HRS-PP-hybrid"}}, "split_step_compare_not_offered"),
        ("quotient_scratch_qft_full", {**full, "multiplier": "quotient_stream", "submitted": {"submitted_readout": "semiclassical", "submitted_full_run": {"schema": "forshor.full-run-selection/v1", "design": {"schema": "forshor.design-local/v1", "qft": {"scratch": {"backend": "ross_selinger", "target": "exact"}}}}}}, "quotient_has_no_scratch"),
        ("quotient_scratch_driver_full", {**full, "multiplier": "quotient_stream", "submitted": {"submitted_readout": "semiclassical", "submitted_aqft_driver": {"schema": "forshor.aqft-driver/v1", "scratch": {"choice": "classic", "m": 32}}}}, "quotient_has_no_scratch"),
        ("noncausal_semi_asc", {**full, "power_order": "ascending", "submitted": {"submitted_readout": "semiclassical"}}, "noncausal_feedback_order"),
        ("semi_with_parity_iqft", {**full, "parity_iqft": {"cutoff": 2, "words": [{"d": 2, "negative": "t"}]}, "submitted": {"submitted_readout": "semiclassical"}}, "measured_has_no_iqft"),
        ("mlowgate_noncausal", {**full, "mlowgate": _sample_mlowgate_doc(noncausal=True), "submitted": {"submitted_readout": "semiclassical"}}, "mlowgate_noncausal_ffphase"),
        ("mlowgate_nested_meas", {**full, "mlowgate": _sample_mlowgate_doc(nested_meas=True), "submitted": {"submitted_readout": "semiclassical"}}, "mlowgate_nested_measurement"),
        ("compose_missing_cv", {"board": "compose", "multiplier": "quotient_stream", "modules": {"m": "leaf"}, "use": {"default": "m"}}, "contract_version_required"),
        ("compose_hwp_meas_bad", {"board": "compose", "contract_version": 1, "leaf": {"form": "hwp", "r_cap": 8, "measured_uncompute": True}, "modules": {"m": "leaf"}, "use": {"default": "m"}}, "measure_under_control"),
        ("compose_lf_seed_bad", {"board": "compose", "contract_version": 1, "leaf": {"form": "load_free_leaf_p", "catalyst_bits": 32, "mixed_rounding": True, "fresh_rng": False}, "modules": {"m": "leaf"}, "use": {"default": "m"}}, "seed_not_fresh"),
        ("compose_hrs_mult_bad", {"board": "compose", "contract_version": 1, "comparator": {"kind": "hrs"}, "multiplier": "quotient_stream", "modules": {"m": "leaf"}, "use": {"default": "m"}}, "comparator_multiplier_conflict"),
        ("compose_q_scratch_bad", {"board": "compose", "contract_version": 1, "multiplier": "quotient-exact", "fourier": {"scratch": {"choice": "exact"}}, "modules": {"m": "leaf"}, "use": {"default": "m"}}, "quotient_has_no_scratch"),
        ("exclusive_prim_leaf", {**pp, "submitted": {"submitted_primitive": {"schema": "forshor.primitive-selection/v1", "backend": "catalytic-b2", "scope": "pp"}, "submitted_phase_leaf": {"schema": "forshor.phase-leaf/v1", "form": "uniform"}}}, "exclusive_primitive_leaf"),
        ("cma_rest_no_cut", {**pp, "submitted": {"submitted_phase_leaf": {"schema": "forshor.phase-leaf/v1", "form": "cma", "max_error": "25e-5", "rest": "fallback"}}}, "cma_rest_without_cutoff"),
    ]

    for label, bad_doc, want_substr in bad_cases:
        with pytest.raises(intake_rust.StrictSubmissionError, match=want_substr):
            intake_rust.validate_submission_doc(bad_doc)
        with pytest.raises(starter.StarterError, match=want_substr):
            starter.validate_native_submission(bad_doc)


def test_extended_live_forshor_rust_binary_parity(tmp_path: Path):
    """Live end-to-end parity against the real ForShor-Rust binary across every extended axis + 4 deltas + Qualtran."""
    test_bin_env = os.environ.get("FORSHOR_RUST_TEST_BIN", "").strip()
    if not test_bin_env or not Path(test_bin_env).is_file():
        pytest.skip("FORSHOR_RUST_TEST_BIN not set")
    live_bin = Path(test_bin_env)
    tpl_dir = REPO_ROOT / "evaluation/starter/pack/templates"
    pp_tpl = json.loads((tpl_dir / "pp_submission.json").read_text(encoding="utf-8"))
    ptp_tpl = json.loads((tpl_dir / "ptp_submission.json").read_text(encoding="utf-8"))
    ppe = "a" * 40

    live_docs: list[tuple[str, Dict[str, Any], int]] = [
        ("compose_template", json.loads((tpl_dir / "compose_extended_submission.json").read_text(encoding="utf-8")), 4),
        ("pp_modmul_score", {**pp_tpl, "request": {**pp_tpl["request"], "pp_modmul_score": True}}, 4),
        ("pp_exact_widths_false", {**pp_tpl, "request": {**pp_tpl["request"], "exact_widths": False}}, 4),
        ("pp_shave_4d", {**pp_tpl, "request": {**pp_tpl["request"], "overflow": "shave"}}, 8),
        ("ptp_uniform_4d", {**ptp_tpl, "submitted": {"submitted_phase_leaf": {"schema": "forshor.phase-leaf/v1", "form": "uniform"}}}, 4),
        ("ptp_shave_b2u", {**ptp_tpl, "request": {**ptp_tpl["request"], "overflow": "shave", "kick_form": "b2u"}}, 4),
        ("ptp_shave_b3_small", {**ptp_tpl, "request": {**ptp_tpl["request"], "overflow": "shave", "kick_form": "b3", "widths": [16, 16, 16]}}, 4),
        ("full_scratch_neg", {"board": "full", "phaseProductEntry": ppe, "request": {**pp_tpl["request"], "scratch_negation": True}, "submitted": {"submitted_readout": "semiclassical"}}, 4),
        ("full_step1_kick", {"board": "full", "phaseProductEntry": ppe, "request": pp_tpl["request"], "submitted": {"submitted_readout": "semiclassical", "submitted_full_run": {"schema": "forshor.full-run-selection/v1", "design": {"schema": "forshor.design-local/v1", "qft": {}, "phase_product": {"step1": {"backend": "selective_kick", "max_gradient_bits": 16}}}}}}, 4),
        ("full_step5_kick", {"board": "full", "phaseProductEntry": ppe, "request": pp_tpl["request"], "submitted": {"submitted_readout": "semiclassical", "submitted_full_run": {"schema": "forshor.full-run-selection/v1", "design": {"schema": "forshor.design-local/v1", "qft": {}, "phase_product": {"step5": {"backend": "selective_kick", "max_gradient_bits": 16}}}}}}, 4),
        ("full_shave_cat_step2", {"board": "full", "phaseProductEntry": ppe, "request": {**pp_tpl["request"], "overflow": "shave"}, "submitted": {"submitted_readout": "semiclassical", "submitted_full_run": {"schema": "forshor.full-run-selection/v1", "design": {"schema": "forshor.design-local/v1", "qft": {}, "phase_product": {"step2": {"backend": "catalytic", "max_error": "2e-7"}}}}}}, 4),
        ("full_hrs_cat_step4", {"board": "full", "phaseProductEntry": ppe, "request": pp_tpl["request"], "submitted": {"submitted_readout": "semiclassical", "submitted_comparator": "HRS-PP-hybrid", "submitted_full_run": {"schema": "forshor.full-run-selection/v1", "design": {"schema": "forshor.design-local/v1", "qft": {}, "phase_product": {"step4": {"backend": "catalytic", "max_error": "2e-7"}}}}}}, 4),
        ("full_hrs_7slots", {"board": "full", "phaseProductEntry": ppe, "request": pp_tpl["request"], "submitted": {"submitted_readout": "semiclassical", "submitted_comparator": "HRS-PP-hybrid", "submitted_hybrid_step3": "flag_carry", "submitted_scaled_catalytic_route": "B-ext", "submitted_hybrid_approx_ct": {"schema": "forshor.hybrid-approx-ct/v2", "t1": {"cut": "truncated", "t": 40}, "t2": {"cut": "leading_bit", "t": 40}, "t5": {"cut": "classic", "m": 40}, "wide": {"cut": "leading_bit", "t": 40}, "carry": {"cut": "classic", "m": 40}, "accum": {"cut": "truncated", "t": 40}, "low": {"cut": "classic", "m": 40}}}}, 4),
        ("full_quotient_stream", {"board": "full", "phaseProductEntry": ppe, "multiplier": "quotient_stream", "request": pp_tpl["request"], "submitted": {"submitted_readout": "semiclassical"}}, 4),
        ("full_load_free_leaf", {"board": "full", "phaseProductEntry": ppe, "request": pp_tpl["request"], "submitted": {"submitted_readout": "semiclassical", "submitted_phase_leaf": {"schema": "forshor.phase-leaf/v1", "form": "load_free_leaf_p", "catalyst_bits": 40, "mixed_rounding": True, "fresh_rng": True}}}, 4),
        ("full_mlowgate", {"board": "full", "phaseProductEntry": ppe, "mlowgate": _sample_mlowgate_doc(), "request": pp_tpl["request"], "submitted": {"submitted_readout": "semiclassical"}}, 4),
        ("full_parity_iqft", {"board": "full", "phaseProductEntry": ppe, "power_order": "descending", "parity_iqft": {"cutoff": 2, "words": [{"d": 2, "negative": "t"}]}, "sizes": [{"n": 16, "work": 24, "rounds": 8}], "request": pp_tpl["request"], "submitted": {}}, 4),
        ("full_adaptive_b3_primitive_small", {"board": "full", "phaseProductEntry": ppe, "sizes": [{"n": 16, "work": 24, "rounds": 8}], "request": pp_tpl["request"], "submitted": {"submitted_readout": "semiclassical", "submitted_primitive": {"schema": "forshor.primitive-selection/v1", "scope": "pp", "backend": "adaptive-b3"}}}, 4),
    ]

    for label, doc, min_bills in live_docs:
        sub_p = tmp_path / f"{label}.json"
        sub_p.write_text(json.dumps(doc), encoding="utf-8")
        v_p = tmp_path / f"{label}.ver.json"
        r_p = tmp_path / f"{label}.res.json"
        res = intake_rust.verify_only(
            source_path=sub_p,
            binary=live_bin,
            login="compose-tester",
            verification_out=v_p,
            result_out=r_p,
            require_circuit_ir=True,
        )
        assert res["verified"] is True, label
        assert res["policy"]["qualtranAgree"] is True, label
        v_doc = json.loads(v_p.read_text(encoding="utf-8"))
        assert len(v_doc["bills"]) == min_bills, f"{label}: got bills {list(v_doc['bills'])}"
        for bkey, bval in v_doc["bills"].items():
            assert isinstance(bval["Q"], int) and bval["Q"] > 0, f"{label} {bkey}: {bval}"
            assert isinstance(bval["T"], (int, float)) and bval["T"] > 0, f"{label} {bkey}: {bval}"


def test_iterative_tree_validation_deep_and_wide_over_8191_entries(tmp_path: Path):
    """Zero-recursion iterative tree validators handle > 8,191-entry and > 2,000-depth trees without RecursionError."""
    sys.path.insert(0, str(EVAL_DIR / "starter" / "pack"))
    import starter

    k2_band = {
        "threshold": 14,
        "k": 2,
        "points": [[False, 0], [False, -1], [False, 1]],
        "ops": [
            [4, 0], [2, 1], [3, 0, 1, 0, 0],
            [4, 0], [2, 1], [3, 0, 1, 0, 0], [3, 0, 1, 0, 0],
            [4, 0], [3, 0, 1, 1, 0],
        ],
    }

    # 1. Deep right-leaning chain (depth 2,200 > Python default recursion limit 1,000; 11,001 entries > 8,191!)
    deep_tree: list[int] = []
    for _ in range(2200):
        deep_tree.extend([2, 0, 3, 0, 0])
    deep_tree.append(0)
    assert len(deep_tree) == 11001

    # 2. Balanced depth-8 ternary tree (3,280 internal nodes + 6,561 leaves = 16,401 entries > 8,191!)
    bal_tree: list[int] = [0]
    for _ in range(8):
        bal_tree = [2, 0, 3] + bal_tree + bal_tree + bal_tree
    assert len(bal_tree) == 16401

    for label, tree in (("deep_11001", deep_tree), ("balanced_16401", bal_tree)):
        doc = {
            "schema": "forshor-rust.submission/v1",
            "board": "pp",
            "request": {
                "mode": "PhaseProduct",
                "bands": [k2_band],
                "tree": tree,
                "exact_widths": True,
                "scratch_negation": False,
                "overflow": "grow",
            },
            "submitted": {},
        }
        v_in = intake_rust.validate_submission_doc(doc, allow_experiment=False)
        v_st = starter.validate_native_submission(doc, allow_experiment=False)
        assert len(v_in["request"]["tree"]) == len(tree), label
        assert len(v_st["request"]["tree"]) == len(tree), label

        # export_site_v2 iterative parser also handles deep & wide trees without RecursionError!
        compiled = export_site_v2.CompiledPolicy(v_in["request"], title=label)
        assert compiled.has_tree and compiled.tree_ast is not None

    # Negative controls on deep tree: truncated & trailing tokens still fail closed without RecursionError!
    trunc_doc = {
        "board": "pp",
        "request": {"mode": "PhaseProduct", "bands": [k2_band], "tree": deep_tree[:-1]},
        "submitted": {},
    }
    with pytest.raises(intake_rust.StrictSubmissionError, match="truncated"):
        intake_rust.validate_submission_doc(trunc_doc)
    with pytest.raises(starter.StarterError, match="truncated"):
        starter.validate_native_submission(trunc_doc)

    trail_doc = {
        "board": "pp",
        "request": {"mode": "PhaseProduct", "bands": [k2_band], "tree": deep_tree + [0]},
        "submitted": {},
    }
    with pytest.raises(intake_rust.StrictSubmissionError, match="trailing"):
        intake_rust.validate_submission_doc(trail_doc)
    with pytest.raises(starter.StarterError, match="trailing"):
        starter.validate_native_submission(trail_doc)

    # Live ForShor-Rust binary verification on BOTH > 8,191-entry trees (if FORSHOR_RUST_TEST_BIN is set)!
    test_bin_env = os.environ.get("FORSHOR_RUST_TEST_BIN", "").strip()
    if test_bin_env and Path(test_bin_env).is_file():
        live_bin = Path(test_bin_env)
        for label, tree in (("deep_11001", deep_tree), ("balanced_16401", bal_tree)):
            cli_req = {
                "board": "pp",
                "request": {
                    "mode": "PhaseProduct",
                    "bands": [k2_band],
                    "tree": tree,
                    "exact_widths": True,
                    "scratch_negation": False,
                    "overflow": "grow",
                },
                "submitted": {},
                "delta": "1e-2",
            }
            env, res = export_site_v2.run_forshor_clean(live_bin, cli_req)
            assert env["ok"] is True, label
            assert res["bill"]["Q"] > 0 and res["bill"]["T"] > 0, label


def test_live_emitters_and_compose_export_site_v2(tmp_path: Path):
    """Live end-to-end verification of all synced emitters + forshor-rust-v1 compose export_site_v2."""
    test_bin_env = os.environ.get("FORSHOR_RUST_TEST_BIN", "").strip()
    if not test_bin_env or not Path(test_bin_env).is_file():
        pytest.skip("FORSHOR_RUST_TEST_BIN not set")
    live_bin = Path(test_bin_env)
    tpl_dir = REPO_ROOT / "evaluation/starter/pack/templates"
    pp_tpl = json.loads((tpl_dir / "pp_submission.json").read_text(encoding="utf-8"))
    ptp_tpl = json.loads((tpl_dir / "ptp_submission.json").read_text(encoding="utf-8"))
    comp_tpl = json.loads((tpl_dir / "compose_extended_submission.json").read_text(encoding="utf-8"))
    ppe = "a" * 40

    # 1. Legacy & forshor-rust-v1 checks across synced emitter options:
    #    - slicedAdd
    sliced_sub = {**pp_tpl, "request": {**pp_tpl["request"], "sliced_add": True}}
    pub_sl, _ = export_site_v2.export_publish_request(sliced_sub, live_bin, mode_profile="rust_v21")
    export_site_v2.assert_firewall_clean(pub_sl, allow_rust_v21_edition=True)
    assert pub_sl["archive"]["adder"] == "sliced"
    assert any(p["board"] == "pp" and "slicedAdd" in p["panel"] for p in pub_sl["priced"])
    assert any(p["board"] == "full" and "slicedAdd" in p["panel"]["fullRun"] for p in pub_sl["priced"])

    #    - scratchNegation on PP
    scratch_pp = {**pp_tpl, "request": {**pp_tpl["request"], "scratch_negation": True}}
    pub_sc, _ = export_site_v2.export_publish_request(scratch_pp, live_bin, mode_profile="rust_v21")
    export_site_v2.assert_firewall_clean(pub_sc, allow_rust_v21_edition=True)
    assert pub_sc["submission"]["boards"] == ["pp"]
    assert pub_sc["archive"]["negation"] == "scratch"
    assert all("scratchNegation" in p["panel"] for p in pub_sc["priced"])

    #    - 4-delta catalyticB2 primitive / uniform leaf
    uni_sub = {**pp_tpl, "submitted": {"submitted_phase_leaf": {"schema": "forshor.phase-leaf/v1", "form": "uniform"}}}
    pub_uni, _ = export_site_v2.export_publish_request(uni_sub, live_bin, mode_profile="rust_v21")
    export_site_v2.assert_firewall_clean(pub_uni, allow_rust_v21_edition=True)
    assert len(pub_uni["priced"]) == 8  # {pp, full} x 4 deltas
    assert all("primitive" in (p["panel"]["fullRun"] if p["board"] == "full" else p["panel"]) for p in pub_uni["priced"])

    #    - AQFT driver across 4 deltas
    aqft_sub = {
        "board": "full",
        "phaseProductEntry": ppe,
        "request": pp_tpl["request"],
        "submitted": {
            "submitted_readout": "semiclassical",
            "submitted_aqft_driver": {
                "schema": "forshor.aqft-driver/v1",
                "work": {"choice": "arithmeticCT", "t": 46},
                "dataCarry": {"choice": "arithmeticCT", "t": 46},
                "scratch": {"choice": "arithmeticCT", "t": 45},
            },
        },
    }
    pub_aq, _ = export_site_v2.export_publish_request(aqft_sub, live_bin, mode_profile="rust_v21")
    export_site_v2.assert_firewall_clean(pub_aq, allow_rust_v21_edition=True)
    assert len(pub_aq["priced"]) == 4
    assert all("aqft" in p["panel"]["fullRun"] for p in pub_aq["priced"])

    #    - direct synthesis table lookup + step-level backend
    dir_sub = {
        "board": "full",
        "phaseProductEntry": ppe,
        "request": pp_tpl["request"],
        "submitted": {
            "submitted_readout": "semiclassical",
            "submitted_full_run": {
                "schema": "forshor.full-run-selection/v1",
                "design": {
                    "schema": "forshor.design-local/v1",
                    "qft": {},
                    "phase_product": {"step2": {"backend": "direct"}},
                },
            },
        },
    }
    pub_dir, _ = export_site_v2.export_publish_request(dir_sub, live_bin, mode_profile="rust_v21")
    export_site_v2.assert_firewall_clean(pub_dir, allow_rust_v21_edition=True)
    assert len(pub_dir["priced"]) == 4  # 4-delta design fan-out in forshor-rust-v1!
    assert all("direct" in p["panel"]["fullRun"]["synthesis"]["methods"] for p in pub_dir["priced"])

    #    - catalytic step2 + CMA Merkle openings
    cat_sub = {
        "board": "full",
        "phaseProductEntry": ppe,
        "request": pp_tpl["request"],
        "submitted": {
            "submitted_readout": "semiclassical",
            "submitted_full_run": {
                "schema": "forshor.full-run-selection/v1",
                "design": {
                    "schema": "forshor.design-local/v1",
                    "qft": {},
                    "phase_product": {"step2": {"backend": "catalytic", "max_error": "2e-7"}},
                },
            },
        },
    }
    pub_cat, _ = export_site_v2.export_publish_request(cat_sub, live_bin, mode_profile="legacy")
    export_site_v2.assert_firewall_clean(pub_cat)
    cat_1e2 = next(p for p in pub_cat["priced"] if p["delta"] == "1e-2")
    ps2 = cat_1e2["panel"]["fullRun"]["readoutQft"]["phaseSteps"]["steps"]["step2"]
    assert len(ps2["root"]) == 64 and len(ps2["openings"]) == 32

    #    - HRS cuts & signed_product leaf
    hrs_cut_sub = {
        "board": "full",
        "phaseProductEntry": ppe,
        "request": pp_tpl["request"],
        "submitted": {
            "submitted_readout": "semiclassical",
            "submitted_comparator": "HRS-PP-hybrid",
            "submitted_hybrid_step3": "flag_carry",
            "submitted_hybrid_approx_ct": {
                "schema": "forshor.hybrid-approx-ct/v2",
                "t1": {"cut": "truncated", "t": 40},
                "wide": {"cut": "truncated", "t": 40},
            },
            "submitted_phase_leaf": {"schema": "forshor.phase-leaf/v1", "form": "signed_product"},
        },
    }
    pub_hrs, _ = export_site_v2.export_publish_request(hrs_cut_sub, live_bin, mode_profile="legacy")
    export_site_v2.assert_firewall_clean(pub_hrs)
    assert len(pub_hrs["priced"]) == 1
    assert pub_hrs["priced"][0]["panel"]["fullRun"]["hybrid"]["step3"] == "flag_carry"
    assert pub_hrs["priced"][0]["panel"]["fullRun"]["leaf"]["form"] == "signed_product"

    #    - Non-default shave (shave + rotations leaf)
    shave_rot = {
        **pp_tpl,
        "request": {**pp_tpl["request"], "overflow": "shave"},
        "submitted": {"submitted_phase_leaf": {"schema": "forshor.phase-leaf/v1", "form": "rotations", "method": "direct"}},
    }
    pub_sh, _ = export_site_v2.export_publish_request(shave_rot, live_bin, mode_profile="legacy")
    export_site_v2.assert_firewall_clean(pub_sh)
    assert all(p["panel"]["shave"]["synthesis"] == "direct" for p in pub_sh["priced"])

    # 2. forshor-rust-v1 compose exports (composeSpec, scratch_negation on full, step1 kick, 4^7 HRS cuts,
    #    quotient_stream, load_free_leaf_p, mlowgate, pp_modmul_score; ptp_squarer_a2z and split_step_compare are refused everywhere)!
    compose_cases: list[tuple[str, Dict[str, Any], int, str]] = [
        ("compose_tpl", comp_tpl, 4, "composeSpec"),
        ("full_scratch", {"board": "full", "phaseProductEntry": ppe, "request": {**pp_tpl["request"], "scratch_negation": True}, "submitted": {"submitted_readout": "semiclassical"}}, 4, "composeSpec"),
        ("full_step1_kick", {"board": "full", "phaseProductEntry": ppe, "request": pp_tpl["request"], "submitted": {"submitted_readout": "semiclassical", "submitted_full_run": {"schema": "forshor.full-run-selection/v1", "design": {"schema": "forshor.design-local/v1", "qft": {}, "phase_product": {"step1": {"backend": "selective_kick", "max_gradient_bits": 16}}}}}}, 4, "composeSpec"),
        ("full_hrs_4pow7", {"board": "full", "phaseProductEntry": ppe, "request": pp_tpl["request"], "submitted": {"submitted_readout": "semiclassical", "submitted_comparator": "HRS-PP-hybrid", "submitted_hybrid_step3": "flag_carry", "submitted_scaled_catalytic_route": "B-ext", "submitted_hybrid_approx_ct": {"schema": "forshor.hybrid-approx-ct/v2", "t1": {"cut": "truncated", "t": 40}, "t2": {"cut": "leading_bit", "t": 40}, "t5": {"cut": "classic", "m": 40}, "wide": {"cut": "leading_bit", "t": 40}, "carry": {"cut": "classic", "m": 40}, "accum": {"cut": "truncated", "t": 40}, "low": {"cut": "classic", "m": 40}}}}, 4, "composeSpec"),
        ("full_quotient", {"board": "full", "phaseProductEntry": ppe, "multiplier": "quotient_stream", "request": pp_tpl["request"], "submitted": {"submitted_readout": "semiclassical"}}, 4, "composeSpec"),
        ("full_load_free", {"board": "full", "phaseProductEntry": ppe, "request": pp_tpl["request"], "submitted": {"submitted_readout": "semiclassical", "submitted_phase_leaf": {"schema": "forshor.phase-leaf/v1", "form": "load_free_leaf_p", "catalyst_bits": 40, "mixed_rounding": True, "fresh_rng": True}}}, 4, "composeSpec"),
        ("full_mlowgate", {"board": "full", "phaseProductEntry": ppe, "mlowgate": _sample_mlowgate_doc(), "request": pp_tpl["request"], "submitted": {"submitted_readout": "semiclassical"}}, 4, "composeSpec"),
        ("pp_modmul", {**pp_tpl, "request": {**pp_tpl["request"], "pp_modmul_score": True}}, 4, "ppModmulScore"),
    ]
    for label, doc, want_panels, want_key in compose_cases:
        pub, sc = export_site_v2.export_publish_request(doc, live_bin, mode_profile="rust_v21")
        export_site_v2.assert_firewall_clean(pub, allow_rust_v21_edition=True)
        assert len(pub["priced"]) == want_panels, f"{label}: got {len(pub['priced'])} panels"
        assert all(want_key in item["panel"] for item in pub["priced"]), f"{label}: missing {want_key}"
        # A compose-priced panel also records the product baseline its panel fields describe.
        compose_roles = [e for e in sc["entries"] if e["role"] == "compose_evaluation"]
        assert sc["mode_profile"] == "rust_v21" and len(compose_roles or sc["entries"]) == want_panels, label
        assert "compose" not in {p["board"] for p in pub["priced"]} | set(pub["submission"]["boards"]), label


def test_direct_ext72_lookup_and_profile_gating():
    """forshor-rust-v1 unlocks (56, 72] DIRECT_EXT_72_CERTIFIED + directExt72 metadata; legacy stays pinned at 56 bits."""
    from fractions import Fraction

    # Every row in DIRECT_EXT_72_CERTIFIED satisfies 4 * ceil(log2(den)) + 10.
    assert len(export_site_v2.DIRECT_EXT_72_CERTIFIED) == 64
    for den, t_bound in export_site_v2.DIRECT_EXT_72_CERTIFIED:
        assert t_bound == 4 * (den - 1).bit_length() + 10

    # 1. Exact 56-bit boundary (eps_dia = 2^-56) hits base pinned table with NO directExt72 block.
    r56 = export_site_v2.lookup_direct_rate(Fraction(1, 1 << 57), allow_ext72=True)
    assert "directExt72" not in r56
    assert r56["tableFileSha256"] == export_site_v2.SYNTHESIS_TABLE_FILE_SHA256

    # 2. 64-bit diamond tolerance (eps_op = 2^-65 -> eps_dia = 2^-64):
    #    legacy (allow_ext72=False) refuses; forshor-rust-v1 (allow_ext72=True) returns 4*64 + 10 = 266 + directExt72!
    eps_64 = Fraction(1, 1 << 65)
    with pytest.raises(ValueError, match="finer than pinned direct synthesis table"):
        export_site_v2.lookup_direct_rate(eps_64)
    r64 = export_site_v2.lookup_direct_rate(eps_64, allow_ext72=True)
    assert r64["rate"] == 266.0 and r64["upper"] == 266.0
    assert r64["gridEps"] == f"1/{1 << 64}"
    ext64 = r64["directExt72"]
    assert ext64["enabled"] is True
    assert ext64["log2InvEps"] == 64.0
    assert len(ext64["tableSha256"]) == 64 and ext64["tableSha256"] == export_site_v2.DIRECT_EXT_72_TABLE_SHA256

    # 3. 72-bit ceiling (eps_dia = 2^-72) succeeds on forshor-rust-v1; 73-bit (eps_dia = 2^-73) refuses.
    r72 = export_site_v2.lookup_direct_rate(Fraction(1, 1 << 73), allow_ext72=True)
    assert r72["rate"] == 298.0 and r72["directExt72"]["log2InvEps"] == 72.0
    with pytest.raises(ValueError, match="finer than extended 72-bit"):
        export_site_v2.lookup_direct_rate(Fraction(1, 1 << 74), allow_ext72=True)

    # 4. _build_leaf_block collects directExt72 metadata cleanly on forshor-rust-v1 and refuses on legacy.
    leaf_decl = {"schema": "forshor.phase-leaf/v1", "form": "rotations", "method": "direct"}
    huge_rots = 1 << 57  # with delta=1e-2 (pool=1/200), eps_dia = 1/(100 * 2^57) ~ 2^-63.64 in (56, 72]
    leaf_bill = {
        "T": float(huge_rots) * 266.0,
        "Q": 4181,
        "attribution": {"rotations": huge_rots, "base_T": 0, "per_rotation_epsilon": 0.005 / huge_rots},
        "error_budget": {"per_use_down": 0.005 / huge_rots},
    }
    with pytest.raises(ValueError, match="finer than pinned direct synthesis table"):
        export_site_v2._build_leaf_block(leaf_decl, "pp", "1e-2", leaf_bill)
    ext_records: list[dict[str, Any]] = []
    blk = export_site_v2._build_leaf_block(
        leaf_decl, "pp", "1e-2", leaf_bill, allow_ext72=True, direct_ext72_out=ext_records
    )
    assert blk["params"]["rate"] == 266.0
    assert len(ext_records) == 1 and 56.0 < ext_records[0]["log2InvEps"] <= 72.0
    target_panel: dict[str, Any] = {}
    export_site_v2._attach_direct_ext72(target_panel, ext_records)
    assert target_panel["composeSpec"]["directExt72"]["enabled"] is True
    assert 56.0 < target_panel["composeSpec"]["directExt72"]["log2InvEps"] <= 72.0


def test_cma_catalytic_extended_w_rust_v1_vs_legacy():
    """forshor-rust-v1 supports CMA catalytic gradient width W <= 256; legacy stays strictly [w_edge, 64]."""
    from fractions import Fraction

    subs = [{"mult": "1", "lx": 4, "lz": 4, "levels": []}]
    scale = Fraction(export_site_v2.PHASE_INSTANCE_N, 1 << 16)

    # 1. Core builder: W = 128 succeeds with w_upper=256 (forshor-rust-v1) and refuses with default w_upper=64 (legacy).
    with pytest.raises(ValueError, match="exceeds grid upper edge 64"):
        export_site_v2._build_single_phase_step_core(
            "step2", "1e-35", 2, subs, 128, 6, 32, 0, 8, scale, 3, 0
        )
    core128 = export_site_v2._build_single_phase_step_core(
        "step2", "1e-35", 2, subs, 128, 6, 32, 0, 8, scale, 3, 0, w_upper=256
    )
    assert core128["W"] == 128
    assert core128["grid"]["W"] == [32, 256]
    assert core128["turnBits"] == 256 + 8 + 1
    assert len(core128["root"]) == 64 and core128["rowsT"] == 4 * core128["ands"]

    # 2. _build_phase_steps_block: W = 128 allowed on forshor-rust-v1 (allow_extended_w=True), refused on legacy and W = 257!
    sub = _sample_pp_submission()
    compiled = export_site_v2.CompiledPolicy(sub["request"], title="extended W test")
    f_baseline = {
        "widths": {"workW": 12, "yW": 10, "scratchW": 12, "xW": 20},
        "parts": [
            {
                "site": "balanced_phase_product",
                "xw": 13,
                "zw": 12,
                "count": 2,
                "balancedInto": [{"xw": 12, "zw": 12, "count": 1}],
            }
        ],
    }
    phase_spec = {"step2": {"backend": "catalytic", "max_error": "1e-35"}}
    changes_128 = {"step2": {"W": 128, "G": 20, "leaf_qubits": 160, "workspace": 160}}
    with pytest.raises(ValueError, match="legacy upper edge 64"):
        export_site_v2._build_phase_steps_block(phase_spec, compiled, f_baseline, changes_128, 0, allow_extended_w=False)
    blk128 = export_site_v2._build_phase_steps_block(
        phase_spec, compiled, f_baseline, changes_128, 0, allow_extended_w=True
    )
    assert blk128["steps"]["step2"]["W"] == 128
    assert blk128["steps"]["step2"]["grid"]["W"] == [32, 256]
    assert "[32, 256]" in blk128["choiceRule"]

    changes_257 = {"step2": {"W": 257, "G": 20, "leaf_qubits": 300, "workspace": 300}}
    with pytest.raises(ValueError, match="ceiling 256"):
        export_site_v2._build_phase_steps_block(phase_spec, compiled, f_baseline, changes_257, 0, allow_extended_w=True)


def test_mlowgate_depth_256_and_panel_tree_depth_64():
    """mlowgate nesting depth cap stays at 256; export_site_v2 caps panel.tree depth at <= 64."""
    sys.path.insert(0, str(EVAL_DIR / "starter" / "pack"))
    import starter

    assert intake_rust._MLOWGATE_MAX_DEPTH == 256
    assert starter._MLOWGATE_MAX_DEPTH == 256
    assert export_site_v2.MAX_TREE_DEPTH == 64

    # 1. mlowgate adj nesting: depth 256 passes BOTH, depth 257 refuses BOTH.
    def _nested_mlowgate(depth: int) -> Dict[str, Any]:
        node: Dict[str, Any] = {"op": "H", "q": 0}
        for _ in range(depth - 1):
            node = {"op": "adj", "body": node}
        doc = _sample_mlowgate_doc()
        doc["circuit"]["body"] = [node, {"op": "measureReset", "q": 0}]
        doc["num_measurements"] = 1
        doc["meta"]["rounds"] = 1
        return {
            "board": "full",
            "phaseProductEntry": "a" * 40,
            "mlowgate": doc,
            "request": _sample_pp_submission()["request"],
            "submitted": {"submitted_readout": "semiclassical"},
        }

    assert intake_rust.validate_submission_doc(_nested_mlowgate(256))["board"] == "full"
    assert starter.validate_native_submission(_nested_mlowgate(256))["board"] == "full"
    with pytest.raises(intake_rust.StrictSubmissionError, match="mlowgate_nesting_depth"):
        intake_rust.validate_submission_doc(_nested_mlowgate(257))
    with pytest.raises(starter.StarterError, match="mlowgate_nesting_depth"):
        starter.validate_native_submission(_nested_mlowgate(257))

    # 2. panel.tree depth: depth 64 succeeds; depth 65 raises ValueError in build_policy_tree.
    k2_band = {
        "threshold": 14,
        "k": 2,
        "points": [[False, 0], [False, -1], [False, 1]],
        "ops": [
            [4, 0], [2, 1], [3, 0, 1, 0, 0],
            [4, 0], [2, 1], [3, 0, 1, 0, 0], [3, 0, 1, 0, 0],
            [4, 0], [3, 0, 1, 1, 0],
        ],
    }

    def _chain_tree(depth: int) -> list[int]:
        t: list[int] = []
        for _ in range(depth):
            t.extend([2, 0, 3, 0, 0])
        t.append(0)
        return t

    for depth, should_pass in ((64, True), (65, False)):
        req = {
            "mode": "PhaseProduct",
            "bands": [k2_band],
            "tree": _chain_tree(depth),
            "exact_widths": True,
            "scratch_negation": False,
            "overflow": "grow",
        }
        compiled = export_site_v2.CompiledPolicy(req, title=f"depth-{depth}")
        # Patch band_widths to shrink slowly (w -> w - 1) so every level up to `depth` expands into panel.tree.
        compiled.band_widths = lambda _b, xw, _zw: (xw - 1, [xw - 1, xw - 1, xw - 1])  # type: ignore[method-assign]
        if should_pass:
            pt = compiled.build_policy_tree(2048)
            assert pt["schema"] == "forshor.policy-tree/v1"
        else:
            with pytest.raises(ValueError, match="MAX_TREE_DEPTH"):
                compiled.build_policy_tree(2048)


def test_pp_k12_and_inv_cert_resolve_both_pp_and_full():
    """board='pp' policies with k = 9..64 or inv_cert cleanly resolve to ['pp', 'full'] everywhere."""
    for k, with_cert in ((12, False), (12, True), (64, False)):
        sub = {
            "board": "pp",
            "request": {
                "mode": "PhaseProduct",
                "bands": [_make_synthetic_pp_band(k, threshold=256, with_inv_cert=with_cert)],
                "exact_widths": True,
                "scratch_negation": False,
                "overflow": "grow",
            },
            "submitted": {},
        }
        assert intake_rust._is_standalone_only_pp_request(sub["request"]) is False
        assert export_site_v2._is_standalone_only_pp_request(sub["request"]) is False
        assert intake_rust._resolve_intake_boards(sub, {}) == (["pp", "full"], None)
        assert export_site_v2.resolve_boards(sub) == (["pp", "full"], None)

    # Genuine standalone-only options still resolve strictly to ['pp'].
    for opt in ({"exact_widths": False}, {"pp_modmul_score": True}, {"scratch_negation": True}):
        sub_so = {
            "board": "pp",
            "request": {**_sample_pp_submission()["request"], **opt},
            "submitted": {},
        }
        assert intake_rust._resolve_intake_boards(sub_so, {}) == (["pp"], None)
        assert export_site_v2.resolve_boards(sub_so) == (["pp"], None)


def test_prevalidator_alignment_intake_and_starter():
    """Point size, shift <= 4096, combined ops <= 262,144, mlowgate j, parity_iqft volume, and delta/max_error bounds."""
    sys.path.insert(0, str(EVAL_DIR / "starter" / "pack"))
    import starter

    base_pp = _sample_pp_submission()
    ppe = "c" * 40

    # --- Point integer <= 1024 bits & <= 310 chars ---
    for ok_pt in ((1 << 1024) - 1, -((1 << 1024) - 1)):
        doc_ok = copy.deepcopy(base_pp)
        doc_ok["request"]["bands"][1]["points"][2] = [False, ok_pt]
        assert intake_rust.validate_submission_doc(doc_ok)["board"] == "pp"
        assert starter.validate_native_submission(doc_ok)["board"] == "pp"

    for bad_pt in (1 << 1024, -(1 << 1024), 1 << 5000):
        doc_bad = copy.deepcopy(base_pp)
        doc_bad["request"]["bands"][1]["points"][2] = [False, bad_pt]
        with pytest.raises(intake_rust.StrictSubmissionError, match="1024-bit"):
            intake_rust.validate_submission_doc(doc_bad)
        with pytest.raises(starter.StarterError, match="1024-bit"):
            starter.validate_native_submission(doc_bad)

    # --- Single shift <= 4096 on shiftL / shiftR / addScaled + combined ops <= 262_144 ---
    for ok_op in ([0, 0, 4096], [1, 0, 4096], [3, 0, 1, 0, 4096]):
        doc_s_ok = copy.deepcopy(base_pp)
        doc_s_ok["request"]["bands"][1]["ops"].insert(0, ok_op)
        assert intake_rust.validate_submission_doc(doc_s_ok)["board"] == "pp"
        assert starter.validate_native_submission(doc_s_ok)["board"] == "pp"

    for bad_op in ([0, 0, 4097], [1, 0, 4097], [3, 0, 1, 0, 4097]):
        doc_s_bad = copy.deepcopy(base_pp)
        doc_s_bad["request"]["bands"][1]["ops"].insert(0, bad_op)
        with pytest.raises(intake_rust.StrictSubmissionError, match="4096"):
            intake_rust.validate_submission_doc(doc_s_bad)
        with pytest.raises(starter.StarterError, match="4096"):
            starter.validate_native_submission(doc_s_bad)

    # Combined ops across bands > 262_144 (5 bands * 53_000 ops = 265_000 > 262_144).
    big_ops = [[4, 0], [4, 0], [4, 0]] + [[2, 1]] * 52_997
    big_bands = [
        {"threshold": 500 - i, "k": 2, "points": [[False, 0], [False, -1], [False, 1]], "ops": big_ops}
        for i in range(5)
    ]
    doc_ops_bad = {"board": "pp", "request": {"mode": "PhaseProduct", "bands": big_bands}, "submitted": {}}
    with pytest.raises(intake_rust.StrictSubmissionError, match="262144"):
        intake_rust.validate_submission_doc(doc_ops_bad)
    with pytest.raises(starter.StarterError, match="262144"):
        starter.validate_native_submission(doc_ops_bad)

    # --- mlowgate j <= 16384, parity_iqft word volume <= 2*65536, delta/max_error bounds & 1e-60 floor ---
    ml_j_bad = _sample_mlowgate_doc()
    ml_j_bad["num_measurements"] = 16385
    ml_j_bad["meta"]["rounds"] = 16385
    ml_j_bad["circuit"]["body"] = [{"op": "measureReset", "q": 0}] * 16385 + [{"op": "ffPhase", "q": 0, "j": 16385}]
    doc_ml_j = {
        "board": "full",
        "phaseProductEntry": ppe,
        "mlowgate": ml_j_bad,
        "request": base_pp["request"],
        "submitted": {"submitted_readout": "semiclassical"},
    }
    with pytest.raises(intake_rust.StrictSubmissionError, match="mlowgate_ff_j_limit"):
        intake_rust.validate_submission_doc(doc_ml_j)
    with pytest.raises(starter.StarterError, match="mlowgate_ff_j_limit"):
        starter.validate_native_submission(doc_ml_j)

    doc_iqft_vol = {
        "board": "full",
        "phaseProductEntry": ppe,
        "power_order": "descending",
        "parity_iqft": {"cutoff": 2, "words": [{"d": 2, "negative": "t" * 65537}]},
        "request": base_pp["request"],
        "submitted": {},
    }
    with pytest.raises(intake_rust.StrictSubmissionError, match="iqft_word_volume"):
        intake_rust.validate_submission_doc(doc_iqft_vol)
    with pytest.raises(starter.StarterError, match="iqft_word_volume"):
        starter.validate_native_submission(doc_iqft_vol)

    # delta/max_error: scale <= 60, len <= 80, digits <= 128; 1e-20 & 1e-60 accepted; 1e-61 & len>80 refused.
    for ok_d in ("1e-20", "1e-60"):
        assert intake_rust._check_delta_str(ok_d, "delta") == ok_d
        assert starter._check_delta_str(ok_d, "delta") == ok_d
        assert intake_rust._check_canonical_max_error(ok_d, "max_error") == ok_d
        assert starter._check_canonical_max_error(ok_d, "max_error") == ok_d

    for bad_d in ("1e-61", "1e-999999999", "1/" + "9" * 79, "1" * 81):
        with pytest.raises(intake_rust.StrictSubmissionError):
            intake_rust._check_delta_str(bad_d, "delta")
        with pytest.raises(starter.StarterError):
            starter._check_delta_str(bad_d, "delta")
        with pytest.raises(intake_rust.StrictSubmissionError):
            intake_rust._check_canonical_max_error(bad_d, "max_error")
        with pytest.raises(starter.StarterError):
            starter._check_canonical_max_error(bad_d, "max_error")

    assert starter._parse_delta_arg("1e-20") == (1e-20, "1e-20")
    assert starter._parse_delta_arg("1e-60") == (1e-60, "1e-60")
    with pytest.raises(starter.StarterError, match="1e-60"):
        starter._parse_delta_arg("1e-61")



# ---------------------------------------------------------------- owner rulings 2026-12-23
def _fake_forshor_bin(tmp_path: Path, envelope: Dict[str, Any], name: str = "forshor-fake") -> Path:
    """An executable that answers every request with one fixed `forshor.envelope/v2` line (exit 0)."""
    exe = tmp_path / name
    exe.write_text(
        "#!" + sys.executable + "\nimport sys\nsys.stdin.read()\nsys.stdout.write("
        + repr(json.dumps(envelope, sort_keys=True) + "\n") + ")\n",
        encoding="utf-8",
    )
    exe.chmod(0o755)
    return exe


def _refusal_envelope(klass: str, code: str, reason: str) -> Dict[str, Any]:
    return {
        "schema": "forshor.envelope/v2", "ok": False, "status": "refused", "board": "pp", "result": None,
        "refusal": {"class": klass, "code": code, "reason": reason},
        "assurance_grade": "UNGRADED", "c_post": "UNPRICED", "cost_basis": "UNPRICED",
        "edition": "e" * 64, "input_sha256": "f" * 64, "profile": "ForShor-Rust/v1.1.0", "used_fallback": False,
    }


def _run_rust_verifier(tmp_path: Path, fake_bin: Path) -> Dict[str, Any]:
    repo = tmp_path / "repo"
    (repo / "Submission").mkdir(parents=True)
    (repo / "Submission/policy.json").write_text(json.dumps(_sample_pp_submission()), encoding="utf-8")
    out = tmp_path / "out"
    rc = rust_verifier.run(
        repo,
        out,
        get_changed_files=lambda _r: (True, ["Submission/policy.json"], "1 file"),
        env={**os.environ, "FORSHOR_RUST_BIN": str(fake_bin), "TABLE_GEN_LOGIN": "alice"},
    )
    assert rc == 1
    return json.loads((out / "table-generation-submission-result.json").read_text(encoding="utf-8"))


def test_binary_rejection_is_reported_as_rejected_with_reason_and_code(tmp_path: Path):
    """A ForShor-Rust REJECTION is a verdict: `Rejected: <reason> (<code>)`, never "a tool failed"."""
    fake = _fake_forshor_bin(tmp_path, _refusal_envelope("REJECTION", "E:inv_cert", "inv_cert"))
    sub = tmp_path / "policy.json"
    sub.write_text(json.dumps(_sample_pp_submission()), encoding="utf-8")
    out = tmp_path / "intake-result.json"
    rc = intake_rust.main(["--verify-only", "--policy", str(sub), "--binary", str(fake), "--login", "alice",
                           "--verification-out", str(tmp_path / "v.json"), "--out", str(out)])
    assert rc == 1
    doc = json.loads(out.read_text(encoding="utf-8"))
    assert doc["refused"] is True and doc["fault"] == "verdict" and doc["code"] == "E:inv_cert"
    assert doc["reason"] == "ForShor-Rust refused the policy on board pp at delta 1e-2: inv_cert (E:inv_cert)"
    assert not (tmp_path / "v.json").exists()

    result = _run_rust_verifier(tmp_path, fake)
    failed = [c for c in result["checks"] if c["status"] != "success"]
    assert len(failed) == 1 and failed[0]["name"] == "rust-policy"
    assert failed[0]["details"].startswith("Rejected: ForShor-Rust refused the policy on board pp")
    assert "(E:inv_cert)" in failed[0]["details"]
    assert not failed[0]["details"].startswith(rust_verifier.TOOL_FAILED)
    assert not failed[0]["details"].startswith(rust_verifier.NOT_A_VERDICT)


def test_binary_unsupported_is_a_verdict_limit_and_stop_are_not(tmp_path: Path):
    for klass, want_verdict in (("UNSUPPORTED", True), ("LIMIT", False), ("STOP", False)):
        sub_dir = tmp_path / klass
        sub_dir.mkdir()
        fake = _fake_forshor_bin(sub_dir, _refusal_envelope(klass, f"E:{klass.lower()}-x", f"{klass.lower()}_x"))
        result = _run_rust_verifier(sub_dir, fake)
        failed = [c for c in result["checks"] if c["status"] != "success"][0]
        if want_verdict:
            assert failed["name"] == "rust-policy" and failed["details"].startswith("Rejected: "), klass
        else:
            assert failed["name"] == "verification", klass
            assert failed["details"].startswith(rust_verifier.FAULT_SENTENCES["deterministic"]), klass


def test_forshor_refusal_keeps_secondary_budget_skip_text():
    """`ForShorRefusal` stays a RuntimeError whose text carries the refusal JSON (secondary-delta budget skip)."""
    err = export_site_v2.ForShorRefusal.from_envelope(
        _refusal_envelope("REJECTION", "E:error_limit", "error_limit"), {"board": "full", "delta": "1e-6"})
    assert isinstance(err, RuntimeError) and "error_limit" in str(err)
    assert str(err).startswith("forshor refused request: ")
    assert err.is_verdict and err.sentence() == "ForShor-Rust refused the policy on board full at delta 1e-6: error_limit (E:error_limit)"
    # The binary's participant sentence (refusal.detail) is shown as is, with its code.
    env = _refusal_envelope("REJECTION", "E:a2z_not_phase_triple_product", "a2z_not_phase_triple_product")
    env["refusal"]["detail"] = "This design squares one register (an A^2 Z circuit) instead of multiplying three registers, so it is not a PhaseTripleProduct; remove \"ptp_squarer_a2z\"."
    err = export_site_v2.ForShorRefusal.from_envelope(env, {"board": "ptp", "delta": "1e-2"})
    assert err.sentence() == env["refusal"]["detail"] + " (E:a2z_not_phase_triple_product)"
    for code in ("E:unpriced_leaf", "E:unpriced_result"):
        e2 = export_site_v2.ForShorRefusal.from_envelope(_refusal_envelope("REJECTION", code, code[2:]), {"board": "full"})
        assert e2.is_verdict and e2.code == code


def test_unpriced_binary_result_is_refused_before_any_record(tmp_path: Path):
    """`verified` never goes with a bill that lacks Q or T (e.g. state needs_derivation)."""
    base = _mock_forshor_runner(include_circuit_ir=True)

    def unpriced(binary, payload, catalog=None):
        env, res = base(binary, payload, catalog)
        res = copy.deepcopy(res)
        res["state"] = "needs_derivation"
        res["bill"] = None
        return env, res

    sub = tmp_path / "policy.json"
    sub.write_text(json.dumps(_sample_pp_submission()), encoding="utf-8")
    dummy = tmp_path / "forshor"
    dummy.write_bytes(b"mock")
    with pytest.raises(intake_rust.StrictSubmissionError, match=r"^not_priced: .*state needs_derivation"):
        intake_rust.verify_only(source_path=sub, binary=dummy, login="alice", verification_out=tmp_path / "v.json",
                                result_out=tmp_path / "r.json", runner=unpriced)
    assert not (tmp_path / "v.json").exists() and not (tmp_path / "r.json").exists()

    def no_t(binary, payload, catalog=None):
        env, res = base(binary, payload, catalog)
        res = copy.deepcopy(res)
        res["bill"] = {k: v for k, v in res["bill"].items() if k not in ("T", "T_num", "T_den", "T_ceil")}
        return env, res

    with pytest.raises(intake_rust.StrictSubmissionError, match=r"^not_priced: .*no T"):
        intake_rust.verify_only(source_path=sub, binary=dummy, login="alice", verification_out=tmp_path / "v.json",
                                result_out=tmp_path / "r.json", runner=no_t)


def test_require_publishable_record_refuses_unpriced_or_unchecked():
    good = {"bills": {"pp/1e-2": {"Q": 4096, "T": 1.5e7, "state": "native_product"}},
            "qualtranCheck": {"checked": True, "agree": True}, "canonicalSubmission": {"board": "pp"}}
    intake_rust.require_publishable_record(good)
    for mutate, want in (
        (lambda d: d["bills"]["pp/1e-2"].update(Q=None, T=None, state="needs_derivation"), "state needs_derivation"),
        (lambda d: d["bills"]["pp/1e-2"].update(T=None), "no T"),
        (lambda d: d["bills"]["pp/1e-2"].update(Q=True), "no Q"),
        (lambda d: d.update(bills={}), "no bill"),
        (lambda d: d["qualtranCheck"].update(checked=False, agree=None), "no Qualtran cross-check"),
    ):
        bad = copy.deepcopy(good)
        mutate(bad)
        with pytest.raises(intake_rust.StrictSubmissionError, match=f"^not_priced: .*{want}"):
            intake_rust.require_publishable_record(bad)
    bad = copy.deepcopy(good)
    bad["canonicalSubmission"] = {"board": "ptp", "request": {"ptp_squarer_a2z": True}}
    with pytest.raises(intake_rust.StrictSubmissionError, match="^ptp_squarer_a2z_refused: "):
        intake_rust.require_publishable_record(bad)


def test_a2z_refused_in_schema_modules_and_binary_result(tmp_path: Path):
    for doc in (
        {**_sample_ptp_submission(), "request": {**_sample_ptp_submission()["request"], "ptp_squarer_a2z": True}},
        {**_sample_pp_submission(), "request": {**_sample_pp_submission()["request"], "ptp_squarer_a2z": True}},
    ):
        with pytest.raises(intake_rust.StrictSubmissionError, match="^ptp_squarer_a2z_refused: "):
            intake_rust.validate_submission_doc(doc)
    # `false` is the default circuit and stays accepted (dropped from the canonical form).
    ok = {**_sample_ptp_submission(), "request": {**_sample_ptp_submission()["request"], "ptp_squarer_a2z": False}}
    assert "ptp_squarer_a2z" not in intake_rust.validate_submission_doc(ok)["request"]

    base = _mock_forshor_runner(include_circuit_ir=True)

    def a2z_result(binary, payload, catalog=None):
        env, res = base(binary, payload, catalog)
        res = copy.deepcopy(res)
        res["product"] = {"route_scope": "ptp_squarer_a2z"}
        return env, res

    sub = tmp_path / "policy.json"
    sub.write_text(json.dumps(_sample_ptp_submission()), encoding="utf-8")
    dummy = tmp_path / "forshor"
    dummy.write_bytes(b"mock")
    with pytest.raises(intake_rust.StrictSubmissionError, match="^ptp_squarer_a2z_refused: "):
        intake_rust.verify_only(source_path=sub, binary=dummy, login="alice", verification_out=tmp_path / "v.json",
                                result_out=tmp_path / "r.json", runner=a2z_result)


def test_inv_cert_survives_intake_in_bands_and_compose_modules():
    """`inv_cert` is allowed (product bands and compose modules): never refused or stripped by intake."""
    cert5 = {"inv_t_flat": [1 if i % 6 == 0 else 0 for i in range(25)], "scale_d": 1}   # k = 3 -> 5 x 5
    pp = _sample_pp_submission()
    assert pp["request"]["bands"][0]["k"] == 3
    pp["request"]["bands"][0]["inv_cert"] = cert5
    got = intake_rust.validate_submission_doc(pp)
    assert got["request"]["bands"][0]["inv_cert"] == cert5

    comp = json.loads((REPO_ROOT / "evaluation/starter/pack/templates/compose_extended_submission.json").read_text(encoding="utf-8"))
    mod = comp["modules"]["kmy3_scratch"]
    assert mod["bands"][0]["k"] == 3
    mod["bands"][0]["inv_cert"] = cert5
    got_c = intake_rust.validate_submission_doc(comp)
    assert got_c["modules"]["kmy3_scratch"]["bands"][0]["inv_cert"] == cert5
    cli = intake_rust.build_compose_cli_request(got_c, "1e-2")
    assert json.dumps(cert5, sort_keys=True) in json.dumps(cli, sort_keys=True)


def test_publish_from_checks_publishability_before_archiving(tmp_path: Path):
    """A live epoch built for another model is refused with NOTHING archived (no orphan entry)."""
    runner = _mock_forshor_runner(include_circuit_ir=True)
    dummy_bin = tmp_path / "forshor"
    dummy_bin.write_bytes(b"mock-binary")
    sub_file = tmp_path / "policy.json"
    sub_file.write_text(json.dumps(_sample_pp_submission()), encoding="utf-8")
    ver_out = tmp_path / "verification.json"
    intake_rust.verify_only(source_path=sub_file, binary=dummy_bin, login="alice", verification_out=ver_out,
                            result_out=tmp_path / "r.json", runner=runner)
    arch_dir = tmp_path / "archive"
    (arch_dir / "leaderboard").mkdir(parents=True)
    index_path = arch_dir / "leaderboard/policy-submissions.json"
    index_path.write_text(json.dumps({"schema": "forshor.policy-archive/v1", "policies": []}) + "\n", encoding="utf-8")
    before = index_path.read_bytes()
    sent: list = []

    def other_model_state() -> Dict[str, Any]:
        return {"epoch": "deadbeef", "model": {"not": "this checkout's model"}, "baseGeneration": "1",
                "completedEvaluations": {}, "retiredSubmissionIds": [], "nextNumbers": {},
                "publication": {"updatedAt": "2026-12-22T12:00:00.000Z"}}

    import publish_v2
    with pytest.raises(publish_v2.ModelMismatch):
        intake_rust.publish_from(verification_path=ver_out, binary=dummy_bin, login="alice", pull=5, head_sha="e" * 40,
                                 run_id="7", archive_checkout=arch_dir, out_path=tmp_path / "pub.json",
                                 runner=runner, fetch_state=other_model_state, send_request=sent.append,
                                 local_archive_only=True)
    assert index_path.read_bytes() == before
    assert not (arch_dir / f"results/policy-submissions/{'e' * 40}").exists()
    assert sent == []

    def retired_state() -> Dict[str, Any]:
        st = other_model_state()
        st["retiredSubmissionIds"] = ["e" * 40]
        return st

    with pytest.raises(ValueError, match="retired"):
        intake_rust.publish_from(verification_path=ver_out, binary=dummy_bin, login="alice", pull=5, head_sha="e" * 40,
                                 run_id="7", archive_checkout=arch_dir, out_path=tmp_path / "pub.json",
                                 runner=runner, fetch_state=retired_state, send_request=sent.append,
                                 local_archive_only=True)
    assert index_path.read_bytes() == before


def test_already_archived_unpublished_entry_resumes_after_epoch_migration(tmp_path: Path):
    """Idempotent resume: an entry archived for the same head + verification identity (stranded by a refused publish)
    publishes on the maintainer's recovery once the epoch matches, without a resubmission and without a second entry."""
    runner = _mock_forshor_runner(include_circuit_ir=True)
    dummy_bin = tmp_path / "forshor"
    dummy_bin.write_bytes(b"mock-binary")
    sub_file = tmp_path / "policy.json"
    sub_file.write_text(json.dumps(_sample_pp_submission()), encoding="utf-8")
    ver_out = tmp_path / "verification.json"
    intake_rust.verify_only(source_path=sub_file, binary=dummy_bin, login="alice", verification_out=ver_out,
                            result_out=tmp_path / "r.json", runner=runner)
    v = json.loads(ver_out.read_text(encoding="utf-8"))
    head = "f" * 40
    # What the trusted workflow (policy_publication.js prepareRust) adds before intake: the CI verification identity.
    v["ciVerification"] = {"schema": "forshor-verification/v1", "key": "1" * 64, "headSha": head,
                           "fingerprint": "2" * 64, "runId": "41", "runAttempt": 1, "pullRequest": 9}
    ver_out.write_text(json.dumps(v), encoding="utf-8")

    arch_dir = tmp_path / "archive"
    (arch_dir / "leaderboard").mkdir(parents=True)
    index_path = arch_dir / "leaderboard/policy-submissions.json"
    index_path.write_text(json.dumps({"schema": "forshor.policy-archive/v1", "policies": []}) + "\n", encoding="utf-8")
    # The stranded state: archived by the earlier ordering, never published.
    assert archive_policy.write_rust_policy(arch_dir, v, login="alice", pull=9, head_sha=head, run_id="41",
                                            source=v["sourceText"], summary=None) is True
    stranded = {p: p.read_bytes() for p in sorted(arch_dir.rglob("*")) if p.is_file()}

    pin = epoch_rust.load_pin()
    model = epoch_rust.forshor_rust_model(pin, commit=v["forshorRust"]["commit"], edition=v["forshorRust"]["edition"],
                                          binary_sha256=v["forshorRust"]["binarySha256"])
    sent: list = []

    def migrated_state() -> Dict[str, Any]:
        return {"epoch": epoch_rust.epoch_of(model), "model": model, "baseGeneration": "7", "completedEvaluations": {},
                "retiredSubmissionIds": [], "nextNumbers": {"alice": 2},
                "publication": {"updatedAt": "2026-12-24T00:00:00.000Z"}}

    def send(payload: Dict[str, Any]) -> Dict[str, Any]:
        sent.append(payload)
        return {"snapshotId": "c" * 64, "updatedAt": "2026-12-24T00:00:01.000Z"}

    receipt = intake_rust.publish_from(verification_path=ver_out, binary=dummy_bin, login="alice", pull=9, head_sha=head,
                                       run_id="41", archive_checkout=arch_dir, out_path=tmp_path / "pub.json",
                                       runner=runner, fetch_state=migrated_state, send_request=send,
                                       local_archive_only=True)
    assert receipt["snapshotId"] == "c" * 64 and len(sent) == 1
    assert sent[0]["priced"][0]["row"]["name"] == "alice_sub2"
    assert {p: p.read_bytes() for p in sorted(arch_dir.rglob("*")) if p.is_file()} == stranded, "no second archive entry"


# ---------------------------------------------------------------- compose designs publish on the Order Finding board
COMPOSE_REPLAY_DIR = Path(__file__).resolve().parent / "data"


def _compose_replay_runner():
    """Replays pinned ForShor-Rust v1.0.0 responses recorded for `data/compose_full_board_cases.json` (circuit_ir stripped)."""
    import gzip

    recorded = json.loads(gzip.decompress((COMPOSE_REPLAY_DIR / "compose_full_board_replay.json.gz").read_bytes()))
    calls: list[Dict[str, Any]] = []

    def runner(_binary: Path, payload: Dict[str, Any], _catalog: Path | None = None):
        calls.append(payload)
        key = epoch_rust.sha256_canonical(payload)
        assert key in recorded, f"no recorded ForShor-Rust response for {payload.get('board')} request {key[:12]}"
        env, res = copy.deepcopy(recorded[key])
        # The recording strips circuit_ir to stay small; intake requires the Qualtran cross-check, so supply a valid IR.
        res.setdefault("circuit_ir", _sample_circuit_ir())
        return env, res

    return runner, calls


def _board_ids(obj: Any, out: set[str]) -> set[str]:
    if isinstance(obj, dict):
        for k, v in obj.items():
            if k == "board" and isinstance(v, str):
                out.add(v)
            elif k == "boards" and isinstance(v, list):
                out.update(x for x in v if isinstance(x, str))
            else:
                _board_ids(v, out)
    elif isinstance(obj, list):
        for v in obj:
            _board_ids(v, out)
    return out


@pytest.mark.parametrize("case", ["direct_compose", "full_auto_routed"])
def test_compose_designs_publish_on_order_finding_board(tmp_path: Path, case: str):
    """A design ForShor-Rust prices through its `board: "compose"` wire format (a direct compose submission, or a
    `board: "full"` submission auto-routed there) is billed, archived and published on the Order Finding board `full`,
    with the compose price unchanged as the row's T and Q; `compose` never appears as a published board id."""
    cases = json.loads((COMPOSE_REPLAY_DIR / "compose_full_board_cases.json").read_text(encoding="utf-8"))
    doc = cases[case]
    if doc["board"] == "compose":
        doc = {**doc, "phaseProductEntry": "8b148c44cfb775e85a647be93f7337ebad78d9cc"}  # the PhaseProduct entry the design builds on
    runner, calls = _compose_replay_runner()
    src = tmp_path / "policy.json"
    src.write_text(json.dumps(doc), encoding="utf-8")
    dummy_bin = tmp_path / "forshor"
    dummy_bin.write_bytes(b"replayed-binary")

    # 1. Intake: bills are keyed by the published board; the binary still receives the compose wire format.
    v_out, r_out = tmp_path / "v.json", tmp_path / "r.json"
    res = intake_rust.verify_only(
        source_path=src, binary=dummy_bin, login="alice", verification_out=v_out, result_out=r_out, runner=runner,
    )
    assert res["verified"] is True and res["policy"]["boards"] == ["full"]
    v_doc = json.loads(v_out.read_text(encoding="utf-8"))
    assert v_doc["boards"] == ["full"]
    assert sorted(v_doc["bills"]) == ["full/1e-2", "full/1e-4", "full/1e-6", "full/3e-4"]
    assert all(b["cli_board"] == "compose" for b in v_doc["bills"].values())
    assert {c["board"] for c in calls} == {"compose"}

    # 2. Publish: the cold re-verify and the publish request both target the Order Finding board.
    arch_dir = tmp_path / "archive"
    (arch_dir / "leaderboard").mkdir(parents=True)
    (arch_dir / "leaderboard/policy-submissions.json").write_text(
        json.dumps({"schema": "forshor.policy-archive/v1", "policies": []}) + "\n", encoding="utf-8",
    )
    model = epoch_rust.forshor_rust_model(
        epoch_rust.load_pin(), commit=v_doc["forshorRust"]["commit"], edition=v_doc["forshorRust"]["edition"],
        binary_sha256=v_doc["forshorRust"]["binarySha256"],
    )
    sent: list[Dict[str, Any]] = []
    receipt = intake_rust.publish_from(
        verification_path=v_out, binary=dummy_bin, login="alice", pull=7, head_sha="c" * 40, run_id="70",
        archive_checkout=arch_dir, out_path=tmp_path / "pub.json", mode_profile="rust_v21", runner=runner,
        fetch_state=lambda: {
            "epoch": epoch_rust.epoch_of(model), "model": model, "baseGeneration": "1", "completedEvaluations": {},
            "retiredSubmissionIds": [], "nextNumbers": {}, "publication": {"updatedAt": "2026-12-22T12:00:00.000Z"},
        },
        send_request=lambda payload: sent.append(payload) or {"snapshotId": "d" * 64, "alreadyPublished": False},
        local_archive_only=True,
    )
    assert receipt["boards"] == ["full"]
    assert len(sent) == 1
    pub = sent[0]
    assert _board_ids(pub, set()) == {"full"}, "compose is a wire format, never a published board id"
    assert pub["submission"]["boards"] == ["full"]
    assert sorted(p["delta"] for p in pub["priced"]) == sorted(["1e-2", "3e-4", "1e-4", "1e-6"])
    archived = json.loads((arch_dir / "leaderboard/policy-submissions.json").read_text(encoding="utf-8"))["policies"]
    assert archived[-1]["boards"] == ["full"]

    for item in pub["priced"]:
        panel, row = item["panel"], item["row"]
        assert item["board"] == "full" and panel["board"] == "full"
        assert row["detail"].endswith(f"/full-{item['delta']}.json")
        # The score is ForShor-Rust's compose price, unchanged: its T and its live-qubit peak.
        price = panel["composeSpec"]["price"]
        bill = v_doc["bills"][f"full/{item['delta']}"]
        assert row["T"] == price["tModel"] == bill["T"]
        assert row["qubits"] == price["qLive"] == bill["Q"]
        assert price["qDisjoint"] == bill["Q_disjoint"]
        assert panel["fullRun"] is None
        assert panel["composeSpec"]["schema"] == "forshor-rust.compose-spec/v1"
        # The panel describes the design's product policy, so its digest is that policy's (the PhaseProduct entry it varies).
        assert pub["submission"]["policyDigest"] == export_site_v2.policy_panel_digest(panel["policyJson"])
        assert len(panel["levels"]) == len(panel["ladder"])


def test_compose_without_phase_product_entry_is_rejected_before_any_record():
    """A hosted `board: "compose"` design names the PhaseProduct entry it builds on; without it, intake rejects at the schema."""
    import re
    sys.path.insert(0, str(EVAL_DIR / "starter" / "pack"))
    import starter

    tpl = json.loads((REPO_ROOT / "evaluation/starter/pack/templates/compose_extended_submission.json").read_text(encoding="utf-8"))
    assert re.fullmatch(r"[0-9a-f]{40}", tpl["phaseProductEntry"])
    assert intake_rust.validate_submission_doc(tpl, allow_experiment=False)["phaseProductEntry"] == tpl["phaseProductEntry"]
    bare = {k: v for k, v in tpl.items() if k != "phaseProductEntry"}
    for validate in (intake_rust.validate_submission_doc, starter.validate_native_submission):
        with pytest.raises(Exception) as err:
            validate(bare)
        assert str(err.value).startswith("phase_product_entry_missing: ")
        assert "phaseProductEntry" in str(err.value) and "PhaseProduct (pp) board" in str(err.value)
    # local exploration keeps working
    assert intake_rust.validate_submission_doc({**bare, "experiment": True})["experiment"] is True


def test_quotient_stream_multiplier_refused_by_name_under_a_release_that_misprices_it(tmp_path: Path, monkeypatch):
    """Under a ForShor-Rust release that does not price quotient_stream by the verified lowering, the quotient_stream topology
    and every quotient-* profile or alias that routes to the quotient-stream assembly is refused up front, with one sentence,
    by the intake (full and compose), the starter pack and the exporter; the reference multiplier stays offered, and the
    starter templates use it."""
    sys.path.insert(0, str(EVAL_DIR / "starter" / "pack"))
    import starter

    monkeypatch.setattr(epoch_rust, "quotient_stream_priced", lambda pin=None: False)
    monkeypatch.setattr(starter, "_quotient_stream_priced", lambda: False)

    sentence = intake_rust.QUOTIENT_STREAM_REFUSAL
    assert sentence.startswith("quotient_stream_unavailable: ")
    assert starter.QUOTIENT_STREAM_REFUSAL == export_site_v2.QUOTIENT_STREAM_REFUSAL == sentence
    quotient_tags = sorted(t for t, (topo, _) in intake_rust.MULTIPLIER_TAG_TO_TOPO.items() if topo == "quotient_stream")
    assert quotient_tags == sorted(t for t, topo in starter.MULTIPLIER_TAG_TO_TOPO.items() if topo == "quotient_stream")
    assert len(quotient_tags) == 12
    selectors: list[Any] = [*quotient_tags, {"topology": "quotient_stream"}, {"topology": "quotientStream"},
                            *({"profile": t} for t in quotient_tags), {"topology": "quotient_stream", "profile": "quotient-exact"}]
    tpl_dir = REPO_ROOT / "evaluation/starter/pack/templates"
    compose_tpl = json.loads((tpl_dir / "compose_on_entry_submission.json").read_text(encoding="utf-8"))
    full = {"board": "full", "phaseProductEntry": "a" * 40, "request": _sample_pp_submission()["request"],
            "submitted": {"submitted_readout": "semiclassical"}}
    for sel in selectors:
        for doc in ({**compose_tpl, "multiplier": sel}, {**full, "multiplier": sel}):
            with pytest.raises(intake_rust.StrictSubmissionError) as e_in:
                intake_rust.validate_submission_doc(doc, allow_experiment=False)
            assert str(e_in.value) == sentence, (sel, doc["board"])
            with pytest.raises(starter.StarterError) as e_st:
                starter.validate_native_submission(doc, allow_experiment=False)
            assert str(e_st.value) == sentence, (sel, doc["board"])
            raw = json.dumps(doc).encode()
            with pytest.raises(intake_rust.StrictSubmissionError, match="^quotient_stream_unavailable: "):
                intake_rust.parse_strict_submission_json(raw, allow_experiment=False)
        # The exporter neither routes one to the binary nor writes a composeSpec that names it.
        with pytest.raises(ValueError) as e_ex:
            export_site_v2._build_compose_cli_request({**full, "multiplier": sel}, "1e-2")
        assert str(e_ex.value) == sentence, sel
        with pytest.raises(ValueError) as e_spec:
            export_site_v2._site_compose_spec({"multiplier": sel}, delta="1e-2", rotations=0)
        assert str(e_spec.value) == sentence, sel

    # verify_only refuses before any call to the binary; the CLI records it as a verdict carrying the sentence.
    calls: list[Any] = []
    src = tmp_path / "policy.json"
    src.write_text(json.dumps({**compose_tpl, "multiplier": "quotient_stream"}), encoding="utf-8")
    dummy_bin = tmp_path / "forshor"
    dummy_bin.write_bytes(b"never-run")
    with pytest.raises(intake_rust.StrictSubmissionError) as e_v:
        intake_rust.verify_only(source_path=src, binary=dummy_bin, login="alice", verification_out=tmp_path / "v.json",
                                result_out=tmp_path / "r.json", runner=lambda *a, **k: calls.append(a))
    assert str(e_v.value) == sentence and not calls and not (tmp_path / "v.json").exists()

    # Still offered: reference (the templates).
    for name in ("compose_extended_submission.json", "compose_on_entry_submission.json"):
        tpl = json.loads((tpl_dir / name).read_text(encoding="utf-8"))
        assert tpl["multiplier"] == "reference", name
        intake_rust.validate_submission_doc(tpl, allow_experiment=False)
        starter.validate_native_submission(tpl, allow_experiment=False)
    for sel in ("reference", {"topology": "reference"}):
        intake_rust.validate_submission_doc({**compose_tpl, "multiplier": sel}, allow_experiment=False)
        starter.validate_native_submission({**compose_tpl, "multiplier": sel}, allow_experiment=False)


def test_split_step_compare_multiplier_refused_by_name_up_front(tmp_path: Path):
    """RULE-283 (owner ruling 2026-12-24): ForShor-Rust prices the split_step_compare multiplier outside its refinement check,
    so it is not offered until it is routed through that check. The topology, its alias and every split-* profile (camelCase
    forms included), as a string or an object, are refused up front with one sentence by the intake (full and compose), the
    starter pack and the exporter, before any work and on every ForShor-Rust release; reference and quotient_stream (under
    the release that prices it) stay offered."""
    from unittest.mock import patch

    sys.path.insert(0, str(EVAL_DIR / "starter" / "pack"))
    import starter

    sentence = intake_rust.SPLIT_STEP_COMPARE_REFUSAL
    assert sentence.startswith("split_step_compare_not_offered: ")
    assert starter.SPLIT_STEP_COMPARE_REFUSAL == export_site_v2.SPLIT_STEP_COMPARE_REFUSAL == sentence
    split_tags = sorted(t for t, (topo, _) in intake_rust.MULTIPLIER_TAG_TO_TOPO.items() if topo == "split_step_compare")
    assert split_tags == sorted(t for t, topo in starter.MULTIPLIER_TAG_TO_TOPO.items() if topo == "split_step_compare")
    assert split_tags == sorted(["split_step_compare", "splitCompare", "split-step4-kicks", "splitStep4Kicks",
                                 "split-step2-fallback-step4-kicks", "splitStep2FallbackStep4Kicks"])
    selectors: list[Any] = [*split_tags, {"topology": "split_step_compare"}, {"topology": "splitCompare"},
                            *({"profile": t} for t in split_tags),
                            {"topology": "split_step_compare", "profile": "split-step4-kicks"},
                            # named in either field, even beside a disagreeing topology: refused by name, not as a disagreement
                            {"topology": "reference", "profile": "split-step2-fallback-step4-kicks"}]
    tpl_dir = REPO_ROOT / "evaluation/starter/pack/templates"
    compose_tpl = json.loads((tpl_dir / "compose_on_entry_submission.json").read_text(encoding="utf-8"))
    full = {"board": "full", "phaseProductEntry": "a" * 40, "request": _sample_pp_submission()["request"],
            "submitted": {"submitted_readout": "semiclassical"}}
    hrs_full = {**full, "submitted": {"submitted_readout": "semiclassical", "submitted_comparator": "HRS-PP-hybrid"}}
    hrs_compose = {**compose_tpl, "comparator": {"kind": "hrs"}}
    for pin_prices_quotient in (True, False):
        with patch.object(epoch_rust, "quotient_stream_priced", lambda pin=None, v=pin_prices_quotient: v), \
                patch.object(starter, "_quotient_stream_priced", lambda v=pin_prices_quotient: v):
            for sel in selectors:
                for doc in ({**compose_tpl, "multiplier": sel}, {**full, "multiplier": sel},
                            {**hrs_full, "multiplier": sel}, {**hrs_compose, "multiplier": sel}):
                    with pytest.raises(intake_rust.StrictSubmissionError) as e_in:
                        intake_rust.validate_submission_doc(doc, allow_experiment=False)
                    assert str(e_in.value) == sentence, (sel, doc["board"])
                    with pytest.raises(starter.StarterError) as e_st:
                        starter.validate_native_submission(doc, allow_experiment=False)
                    assert str(e_st.value) == sentence, (sel, doc["board"])
                    with pytest.raises(intake_rust.StrictSubmissionError, match="^split_step_compare_not_offered: "):
                        intake_rust.parse_strict_submission_json(json.dumps(doc).encode(), allow_experiment=False)
                # The exporter neither routes one to the binary nor writes a composeSpec that names it.
                with pytest.raises(ValueError) as e_ex:
                    export_site_v2._build_compose_cli_request({**full, "multiplier": sel}, "1e-2")
                assert str(e_ex.value) == sentence, sel
                with pytest.raises(ValueError) as e_spec:
                    export_site_v2._site_compose_spec({"multiplier": sel}, delta="1e-2", rotations=0)
                assert str(e_spec.value) == sentence, sel

    # verify_only refuses before any call to the binary; the CLI records it as a verdict carrying the sentence.
    calls: list[Any] = []
    src = tmp_path / "policy.json"
    src.write_text(json.dumps({**full, "multiplier": "split_step_compare"}), encoding="utf-8")
    dummy_bin = tmp_path / "forshor"
    dummy_bin.write_bytes(b"never-run")
    with pytest.raises(intake_rust.StrictSubmissionError) as e_v:
        intake_rust.verify_only(source_path=src, binary=dummy_bin, login="alice", verification_out=tmp_path / "v.json",
                                result_out=tmp_path / "r.json", runner=lambda *a, **k: calls.append(a))
    assert str(e_v.value) == sentence and not calls and not (tmp_path / "v.json").exists()

    # The HRS comparator conflict now names quotient_stream only (split_step_compare never reaches it).
    with patch.object(epoch_rust, "quotient_stream_priced", lambda pin=None: True), patch.object(starter, "_quotient_stream_priced", lambda: True):
        for doc in ({**hrs_full, "multiplier": "quotient_stream"}, {**hrs_compose, "multiplier": "quotient_stream"}):
            with pytest.raises(intake_rust.StrictSubmissionError) as e_c:
                intake_rust.validate_submission_doc(doc, allow_experiment=False)
            assert str(e_c.value).startswith("comparator_multiplier_conflict: ") and "split_step_compare" not in str(e_c.value)
            with pytest.raises(starter.StarterError) as e_cs:
                starter.validate_native_submission(doc, allow_experiment=False)
            assert str(e_cs.value).startswith("comparator_multiplier_conflict: ") and "split_step_compare" not in str(e_cs.value)

    # Still offered: reference.
    for sel in ("reference", {"topology": "reference"}):
        for doc in ({**compose_tpl, "multiplier": sel}, {**full, "multiplier": sel}):
            intake_rust.validate_submission_doc(doc, allow_experiment=False)
            starter.validate_native_submission(doc, allow_experiment=False)


def test_quotient_stream_multiplier_offered_with_the_release_that_prices_its_verified_lowering():
    """ForShor-Rust v1.0.2 and later price quotient_stream by the verified W1 lowering (Census.step3UB + step4UB Toffoli per
    round, 4 T each, clean peak 2 + indexWidth(w), no Step-4 product pair): with the pin's verifier on one, the intake, the
    exporter and the starter pack offer the topology and its profiles; the starter pack and the intake name the same releases."""
    sys.path.insert(0, str(EVAL_DIR / "starter" / "pack"))
    import starter

    pin = epoch_rust.load_pin(V103_PIN_FIXTURE)
    assert epoch_rust.verifier_release(pin)["version"] == "1.0.3"
    assert epoch_rust.quotient_stream_priced(pin) is True
    # v1.1.0 descends from v1.0.3 and keeps the verified lowering: the live pin and the pack's pin offer it too.
    live = epoch_rust.load_pin()
    assert epoch_rust.verifier_release(live)["version"] == "1.1.0"
    assert epoch_rust.quotient_stream_priced(live) is True and starter._quotient_stream_priced() is True
    assert starter.QUOTIENT_STREAM_PRICED_EDITIONS == epoch_rust.QUOTIENT_STREAM_PRICED_EDITIONS
    # The epoch-defining release (v1.0.1) alone does not price it.
    assert epoch_rust.quotient_stream_priced({k: v for k, v in pin.items() if k != "verifier"}) is False
    quotient_tags = sorted(t for t, (topo, _) in intake_rust.MULTIPLIER_TAG_TO_TOPO.items() if topo == "quotient_stream")
    compose_tpl = json.loads((REPO_ROOT / "evaluation/starter/pack/templates/compose_on_entry_submission.json").read_text(encoding="utf-8"))
    full = {"board": "full", "phaseProductEntry": "a" * 40, "request": _sample_pp_submission()["request"],
            "submitted": {"submitted_readout": "semiclassical"}}
    for sel in [*quotient_tags, {"topology": "quotient_stream"}, {"topology": "quotientStream"}]:
        for doc in ({**compose_tpl, "multiplier": sel}, {**full, "multiplier": sel}):
            intake_rust.validate_submission_doc(doc, allow_experiment=False)
            starter.validate_native_submission(doc, allow_experiment=False)
        cli = export_site_v2._build_compose_cli_request({**full, "multiplier": sel}, "1e-2")
        assert cli["multiplier"] == sel
        assert export_site_v2._site_compose_spec({"multiplier": sel}, delta="1e-2", rotations=0)["multiplier"] == "quotient_stream"


# ---------------------------------------------------------------- Compatible verifier release (no epoch migration)
def test_compatible_verifier_release_keeps_the_epoch_and_names_the_release_that_priced_a_row(tmp_path: Path):
    raw = json.loads(V103_PIN_FIXTURE.read_text(encoding="utf-8"))
    without = {k: v for k, v in raw.items() if k != "verifier"}
    # The verifier block is not part of the model: the epoch string is byte-identical with and without it.
    assert epoch_rust.forshor_rust_model(raw) == epoch_rust.forshor_rust_model(without)
    assert epoch_rust.rust_epoch_of(epoch_rust.forshor_rust_model(raw)) == "ea4e888f79dda488"
    ver = raw["verifier"]
    assert ver["compatibleWith"] == "ea4e888f79dda488" and ver["version"] == "1.0.3"
    parity = (RUST_V2_DIR / ver["parity"]["report"]).read_bytes()
    assert hashlib.sha256(parity).hexdigest() == ver["parity"]["reportSha256"]
    report = json.loads(parity)
    assert report["schema"] == epoch_rust.PARITY_REPORT_SCHEMA_V3
    assert set(report["targets"]) == set(ver["targets"])
    for t in report["targets"].values():
        assert t["existing"]["priceDiffering"] == 0 and not t["uncovered"]
        assert set(t["rows"]) | set(t["reprice"]) == set(t["board"]["rustRows"]) and not set(t["rows"]) & set(t["reprice"])
        assert sorted(t["reprice"]) == ver["parity"]["reprice"]
    covered, reprice = epoch_rust.parity_covered_rows(raw), epoch_rust.parity_reprice_rows(raw)
    assert len(covered) + len(reprice) == ver["parity"]["rustRows"]
    # The release it follows stays bound to its own committed report; its rows stay in the epoch, but it prices no new row.
    (prev,) = ver["supersedes"]
    assert prev["version"] == "1.0.2"
    assert hashlib.sha256((RUST_V2_DIR / prev["parity"]["report"]).read_bytes()).hexdigest() == prev["parity"]["reportSha256"]
    assert [r["version"] for r in epoch_rust.superseded_releases(raw)] == ["1.0.2"]
    pbin = prev["targets"]["x86_64-unknown-linux-gnu"]["binarySha256"]
    assert epoch_rust.release_of_binary(raw, pbin) is None

    rel = epoch_rust.verifier_release(raw)
    assert (rel["commit"], rel["edition"], rel["version"]) == (ver["commit"], ver["edition"], ver["version"])
    view = epoch_rust.verifier_view(raw)
    assert view["targets"] == ver["targets"] and view["commit"] == ver["commit"]
    assert epoch_rust.verifier_release(without)["commit"] == raw["commit"]

    accepted = epoch_rust.accepted_releases(raw)
    assert [r["commit"] for r in accepted] == [raw["commit"], ver["commit"]]
    assert accepted[0]["binaries"] == [raw["targets"]["x86_64-unknown-linux-gnu"]["binarySha256"]]
    vbin = next(iter(ver["targets"].values()))["binarySha256"]
    assert epoch_rust.require_accepted_release(raw, commit=ver["commit"], edition=ver["edition"], binary_sha256=vbin)
    for bad in ({"commit": ver["commit"], "edition": raw["edition"], "binary_sha256": vbin},
                {"commit": ver["commit"], "edition": ver["edition"], "binary_sha256": "0" * 64},
                {"commit": "a" * 40, "edition": ver["edition"], "binary_sha256": vbin}):
        with pytest.raises(ValueError, match="not a release this epoch accepts"):
            epoch_rust.require_accepted_release(raw, **bad)

    # A verifier claiming compatibility with another epoch, without zero-difference parity outside its reprice set, with an
    # unsorted reprice list, or with a broken supersedes chain, is refused fail-closed.
    for mutate, msg in ((lambda v: v.update(compatibleWith="0" * 16), "is compatible with epoch"),
                        (lambda v: v["parity"].update(differing=1), "parity evidence"),
                        (lambda v: v.pop("parity"), "exact keys"),
                        (lambda v: v["parity"].update(reprice=list(reversed(v["parity"]["reprice"]))), "sorted list"),
                        (lambda v: v["parity"].update(reprice=v["parity"]["reprice"][1:]), "list exactly the report's"),
                        (lambda v: v["supersedes"][0]["parity"].update(reportSha256="0" * 64), "does not match"),
                        (lambda v: v["supersedes"][0]["targets"]["x86_64-unknown-linux-gnu"].update(binarySha256="0" * 64),
                         "did not run its x86_64"),
                        (lambda v: v.pop("supersedes"), "needs a v3 report|did not run the epoch's own release and every"),
                        (lambda v: v["supersedes"].append(dict(v["supersedes"][0])), "names a release twice")):
        bad_pin = copy.deepcopy(raw)
        mutate(bad_pin["verifier"])
        with pytest.raises(ValueError, match=msg):
            epoch_rust.accepted_releases(bad_pin)
        f = tmp_path / "bad-pin.json"
        f.write_text(json.dumps(bad_pin), encoding="utf-8")
        with pytest.raises(rust_environment.RustEnvironmentError, match=msg):
            rust_environment.load_pin(f)


def test_compatible_release_needs_parity_over_every_rust_row_with_explicit_reprice_set(tmp_path: Path):
    """Owner rule (2026-12-24, decision 4), amended 2026-12-25: a compatible release may change the price of rows ONLY if every
    differing row is re-priced in the same operation, and every other row prices identically. The report must cover every
    ForShor-Rust-priced row of the epoch, each compared with the release that priced it; a differing row is allowed only in
    the explicit `reprice` set. Refused at pin load, and again before a row it priced is archived."""
    raw = json.loads(V103_PIN_FIXTURE.read_text(encoding="utf-8"))
    rel = raw["verifier"]["parity"]["report"]
    report = json.loads((RUST_V2_DIR / rel).read_text(encoding="utf-8"))

    def with_report(mutate, pin_mutate=None):
        rep = copy.deepcopy(report)
        mutate(rep)
        d = tmp_path / "rv2"
        (d / "data").mkdir(parents=True, exist_ok=True)
        body = json.dumps(rep).encode("utf-8")
        (d / rel).write_bytes(body)
        prev = raw["verifier"]["supersedes"][0]["parity"]["report"]
        (d / prev).write_bytes((RUST_V2_DIR / prev).read_bytes())
        pin = copy.deepcopy(raw)
        pin["verifier"]["parity"]["reportSha256"] = hashlib.sha256(body).hexdigest()
        if pin_mutate:
            pin_mutate(pin)
        (d / "forshor-rust.pin.json").write_text(json.dumps(pin), encoding="utf-8")
        return pin, d / "forshor-rust.pin.json"

    one = next(iter(report["targets"]))
    other = [t for t in report["targets"] if t != one][0]
    row = sorted(report["targets"][one]["rows"])[0]
    rp = sorted(report["targets"][one]["reprice"])[0]
    own = f"{raw['commit']}:{raw['edition']}"
    prev_key = f"{raw['verifier']['supersedes'][0]['commit']}:{raw['verifier']['supersedes'][0]['edition']}"

    def move_to_rows(r):
        r["targets"][one]["rows"][rp] = r["targets"][one]["reprice"].pop(rp)

    def bump_bill(r):
        b = next(iter(r["targets"][one]["reprice"][rp]["bills"].values()))
        b["new"] = {"Q": 1, "T": 1.0}

    cases = [
        (lambda r: r["targets"][one]["existing"].update(priceDiffering=1), "pricing identically"),
        (lambda r: r["targets"][one]["rows"].pop(row), "does not cover every"),
        (lambda r: r["targets"][one]["rows"][row].update(priceDiffering=1), "not reproduced identically"),
        (lambda r: r["targets"][one]["rows"][row].update(pricedBy="0" * 40 + ":" + "0" * 64), "not reproduced identically"),
        (lambda r: r["targets"][one]["uncovered"].append({"rowId": row}), "does not cover every"),
        (lambda r: r["targets"].pop(one), "has no run for target"),
        (lambda r: r["targets"][one]["new"].update(binarySha256="0" * 64), "compatible release's binary"),
        (lambda r: r["targets"][one]["baselines"][own].update(binarySha256="0" * 64), "epoch's own release and every"),
        (lambda r: r["targets"][one]["baselines"].pop(prev_key), "epoch's own release and every"),
        (lambda r: r.update(epoch="0" * 16), "for epoch"),
        (move_to_rows, "not reproduced identically"),
        (lambda r: r["targets"][one]["reprice"][rp].pop("bills"), "old and new bill"),
        (lambda r: r["targets"][one]["reprice"][rp].update(pricedBy=raw["verifier"]["commit"] + ":" + raw["verifier"]["edition"]),
         "name the release that priced"),
        (bump_bill, "disagree on the reprice set"),
        (lambda r: r["targets"][other]["reprice"].pop(rp), "does not cover every|disagree"),
        (lambda r: r.update(schema=epoch_rust.PARITY_REPORT_SCHEMA), "compares one release only"),
    ]
    for mutate, msg in cases:
        pin, pin_path = with_report(mutate)
        with pytest.raises(ValueError, match=msg):
            epoch_rust.parity_covered_rows(pin, pin_path=pin_path)
    pin, pin_path = with_report(lambda r: None)
    assert epoch_rust.parity_covered_rows(pin, pin_path=pin_path) == epoch_rust.parity_covered_rows(raw)
    # A report whose bytes do not match the pinned sha256, or a missing report, is refused.
    (pin_path.parent / rel).write_text("{}", encoding="utf-8")
    with pytest.raises(ValueError, match="does not match parity.reportSha256"):
        epoch_rust.parity_covered_rows(pin, pin_path=pin_path)
    (pin_path.parent / rel).unlink()
    with pytest.raises(ValueError, match="is missing"):
        epoch_rust.parity_covered_rows(pin, pin_path=pin_path)

    # Publish-time coverage against the publisher's state (`rustReleaseOf`).
    compat = f"{raw['verifier']['commit']}:{raw['verifier']['edition']}"
    covered = epoch_rust.parity_covered_rows(raw)
    reprice = sorted(epoch_rust.parity_reprice_rows(raw))
    half = len(covered) // 2
    base_rel = {**{i: own for i in covered[:half]}, **{i: prev_key for i in covered[half:]}}

    def state(extra):
        rel_of = {**base_rel, **extra}
        return {"submissionIds": sorted(rel_of), "rustReleaseOf": rel_of}

    # Every reprice row re-priced (it now names the compatible release) and a new row of the compatible release: covered.
    done = state({**{i: compat for i in reprice}, "f" * 40: compat})
    assert epoch_rust.require_parity_covers(raw, done) == []
    # A reprice row still at its earlier price holds every new publication ("could not complete"), but not the re-price.
    pending = state({**{i: compat for i in reprice[1:]}, reprice[0]: prev_key})
    with pytest.raises(epoch_rust.ParityNotCovered, match=rf"compatible_release_reprice_pending: .* \(first {reprice[0]}"):
        epoch_rust.require_parity_covers(raw, pending)
    epoch_rust.require_parity_covers(raw, pending, repricing=True)
    # A row retired from the board (absent from the state) needs nothing.
    epoch_rust.require_parity_covers(raw, state({i: compat for i in reprice[1:]}))
    # A row of an earlier release published after the battery: covered only by a re-price of its archived bills.
    for rel_k in (own, prev_key):
        late = state({**{i: compat for i in reprice}, "e" * 40: rel_k})
        with pytest.raises(epoch_rust.ParityNotCovered, match=r"compatible_release_parity: .* \(first eeee"):
            epoch_rust.require_parity_covers(raw, late)
        assert epoch_rust.require_parity_covers(raw, late, witness=lambda r: r == "e" * 40) == ["e" * 40]
    # A row priced by a release the pin does not name, or a state without `rustReleaseOf`, stops the release.
    with pytest.raises(epoch_rust.ParityNotCovered, match="does not name"):
        epoch_rust.require_parity_covers(raw, state({**{i: compat for i in reprice}, "d" * 40: "1" * 40 + ":" + "2" * 64}))
    with pytest.raises(ValueError, match="does not say which ForShor-Rust release"):
        epoch_rust.require_parity_covers(raw, {"submissionIds": covered})


def test_compatible_release_reprice_must_land_on_the_reports_new_price():
    """A re-price under the compatible verifier of a row its report lists must reproduce the report's new price exactly: any
    other price, or a price for a row the report says the release refuses, is our failure (RuntimeError), never a verdict."""
    raw = json.loads(V103_PIN_FIXTURE.read_text(encoding="utf-8"))
    reprice = epoch_rust.parity_reprice_rows(raw)
    priced_rows = [r for r, e in reprice.items() if all("refused" not in b["new"] for b in e["bills"].values())]
    refused_rows = [r for r, e in reprice.items() if any("refused" in b["new"] for b in e["bills"].values())]
    rid = priced_rows[0]
    good = {k: dict(b["new"]) for k, b in reprice[rid]["bills"].items()}
    epoch_rust.require_reprice_matches_report(raw, rid, good)
    epoch_rust.require_reprice_matches_report(raw, "9" * 40, {"full/1e-2": {"Q": 1, "T": 1.0}})   # not in the set: no check
    key = next(iter(good))
    for bad in ({**good, key: {**good[key], "T": good[key]["T"] + 1}}, {**good, key: {**good[key], "Q": good[key]["Q"] - 1}},
                {"pp/1e-2": {"Q": 1, "T": 1.0}}):
        with pytest.raises(RuntimeError, match="compatible_release_reprice_mismatch"):
            epoch_rust.require_reprice_matches_report(raw, rid, bad)
    for r in refused_rows:
        with pytest.raises(RuntimeError, match="refuses"):
            epoch_rust.require_reprice_matches_report(raw, r, {"full/1e-2": {"Q": 1, "T": 1.0}})


def test_upfront_refusals_batch2_name_their_rule_before_any_work():
    """Refused up front with one sentence each by the intake and the starter pack: a compose module whose PhaseProduct
    program differs from the default module's, an ancilla-free compose module, operand widths other than the board's,
    and merged controlled taps. The per-step tree, kernel and leaf options of a compose module stay free, and so does
    the adaptive-b3 primitive on the product boards, which the release prices and the boards rank."""
    sys.path.insert(0, str(EVAL_DIR / "starter" / "pack"))
    import starter

    for name in ("COMPOSE_MODULE_PROGRAM_REFUSAL", "TAP_MERGE_REFUSAL", "CATALYTIC_CUTOFF_REFUSAL"):
        assert getattr(starter, name) == getattr(intake_rust, name), name
    assert export_site_v2.CATALYTIC_CUTOFF_REFUSAL == intake_rust.CATALYTIC_CUTOFF_REFUSAL
    tpl_dir = REPO_ROOT / "evaluation/starter/pack/templates"
    pp = json.loads((tpl_dir / "pp_submission.json").read_text(encoding="utf-8"))
    ptp = json.loads((tpl_dir / "ptp_submission.json").read_text(encoding="utf-8"))
    compose = json.loads((tpl_dir / "compose_on_entry_submission.json").read_text(encoding="utf-8"))

    def refused(doc: Dict[str, Any], sentence: str) -> None:
        with pytest.raises(intake_rust.StrictSubmissionError) as e_in:
            intake_rust.validate_submission_doc(doc, allow_experiment=False)
        assert str(e_in.value) == sentence
        with pytest.raises(starter.StarterError) as e_st:
            starter.validate_native_submission(doc, allow_experiment=False)
        assert str(e_st.value) == sentence

    def accepted(doc: Dict[str, Any]) -> None:
        intake_rust.validate_submission_doc(doc, allow_experiment=False)
        starter.validate_native_submission(doc, allow_experiment=False)

    # 1. either primitive on pp / ptp: the adaptive probe ranks there, with its T stated as an expectation
    for board, doc in (("pp", pp), ("ptp", ptp)):
        prim = {"schema": "forshor.primitive-selection/v1", "backend": "adaptive-b3", "scope": board}
        accepted({**doc, "submitted": {"submitted_primitive": prim}})
        accepted({**doc, "submitted": {"submitted_primitive": {**prim, "backend": "catalytic-b2"}}})
        # it is still a primitive and never a leaf, and still exclusive with one
        refused({**doc, "submitted": {"submitted_phase_leaf": {"schema": "forshor.phase-leaf/v1", "form": "adaptive_b3"}}},
                intake_rust.ADAPTIVE_B3_LEAF_REFUSAL)

    # 2. compose modules run one program; kernels and leaf options may differ
    (mid, module), = compose["modules"].items()
    for other in ({**module, "bands": pp["request"]["bands"]}, {**module, "exact_widths": False}, {**module, "overflow": "shave"}, "leaf"):
        refused({**compose, "modules": {mid: module, "o": other}, "use": {"default": mid, "step2": "o"}},
                intake_rust.COMPOSE_MODULE_PROGRAM_REFUSAL)
    for other in ({**module, "sliced_add": True}, {**module, "scratch_negation": True}, {**module, "leaf_method": "signed"},
                  {**module, "exact_widths": True, "overflow": "grow"}, {**module, "tree": [0]}):
        accepted({**compose, "modules": {mid: module, "o": other}, "use": {"default": mid, "step2": "o"}})

    # 2b. an ancilla-free compose design is offered with the options whose census was measured (RULE-282): every module at
    # overflow "shave", the reference multiplier, a rotation-method leaf or none, catalysis and kicks on step2 / step4 and the
    # Fourier drivers. Per-node lists, other leaves and module leaf options, trees, primitives, other multipliers and controlled
    # kicks stay refused.
    shave_mod = {k: v for k, v in module.items() if k not in ("scratch_negation", "sliced_add")}
    shave_mod.update(overflow="shave", exact_widths=True)
    af_compose = {**compose, "modules": {mid: shave_mod}}
    accepted(af_compose)
    accepted({**af_compose, "modules": {mid: shave_mod, "b": dict(shave_mod)}, "use": {"default": mid, "step1": "b", "step5": "b"}})
    accepted({**af_compose, "transforms": {"modulus": "7", "selective_kick": {"step2": {"max_gradient_bits": 16}},
                                            "catalytic": {"step4": {"max_error": "1e-4"}}}})
    accepted({**af_compose, "multiplier": "reference"})
    # The quotient_stream multiplier, by its topology alone, is offered beside shave (owner ruling: RULE-282(e) lifted for
    # quotient_stream; its W1 Steps 3/4 are census sites of the same ancilla-free run). Its quotient-* profiles stay refused, and
    # split_step_compare stays refused everywhere by name (RULE-283).
    for qs in ("quotient_stream", "quotientStream", {"topology": "quotient_stream"}, {"topology": "quotientStream"}):
        accepted({**af_compose, "multiplier": qs})
    for prof in ("quotient-exact", "quotient-catalytic", {"topology": "quotient_stream", "profile": "quotient-exact"},
                 {"profile": "quotient-step2-fallback"}):
        refused({**af_compose, "multiplier": prof}, intake_rust.COMPOSE_ANCILLA_FREE_REFUSAL)
    for ssc in ("split_step_compare", "splitCompare", {"topology": "split_step_compare"}, "split-step4-kicks"):
        refused({**af_compose, "multiplier": ssc}, intake_rust.SPLIT_STEP_COMPARE_REFUSAL)
    for bad in ({**af_compose, "modules": {mid: {**shave_mod, "overflow": ["grow", "shave"]}}},
                {**af_compose, "modules": {mid: {**shave_mod, "leaf_method": "signed"}}},
                {**af_compose, "modules": {mid: {**shave_mod, "tree": [0]}}},
                {**af_compose, "leaf": {"schema": "forshor.phase-leaf/v1", "form": "signed_product"}},
                {**af_compose, "primitive": {"schema": "forshor.primitive-selection/v1", "backend": "catalytic-b2", "scope": "full"}},
                {**af_compose, "multiplier": "quotient_stream", "leaf": {"schema": "forshor.phase-leaf/v1", "form": "signed_product"}},
                {**af_compose, "multiplier": "quotient_stream", "transforms": {"modulus": "7", "base": "3",
                                                                               "selective_kick": {"step1": {"max_gradient_bits": 16}}}},
                {**af_compose, "transforms": {"modulus": "7", "base": "3", "selective_kick": {"step1": {"max_gradient_bits": 16}}}},
                {**af_compose, "transforms": {"modulus": "7", "base": "3", "catalytic": {"step5": {"max_error": "1e-4"}}}}):
        refused(bad, intake_rust.COMPOSE_ANCILLA_FREE_REFUSAL)
    accepted({**compose, "modules": {mid: {**module, "overflow": "grow"}}})
    assert starter.COMPOSE_ANCILLA_FREE_REFUSAL == intake_rust.COMPOSE_ANCILLA_FREE_REFUSAL
    # ... and the same gate holds a board "full" ancilla-free design the composed wire format prices
    af_req = {**pp["request"], "overflow": "shave"}
    af_full = {"board": "full", "phaseProductEntry": "a" * 40, "request": af_req, "submitted": {"submitted_readout": "semiclassical"}}
    accepted(af_full)
    def run_design(steps: Dict[str, Any]) -> Dict[str, Any]:
        return {**af_full, "submitted": {"submitted_readout": "semiclassical", "submitted_full_run": {
            "schema": "forshor.full-run-selection/v1", "design": {"schema": "forshor.design-local/v1", "qft": {}, "phase_product": steps}}}}
    for steps in ({"step2": {"backend": "selective_kick", "max_gradient_bits": 16}},
                  {"step2": {"backend": "catalytic", "max_error": "2e-7"}}):
        accepted(run_design(steps))
    for steps in ({"step1": {"backend": "selective_kick", "max_gradient_bits": 16}},
                  {"step5": {"backend": "catalytic", "max_error": "2e-7"}}):
        refused(run_design(steps), intake_rust.COMPOSE_ANCILLA_FREE_REFUSAL)
    accepted({**run_design({"step1": {"backend": "selective_kick", "max_gradient_bits": 16}}), "request": pp["request"]})
    # A board "full" ancilla-free design naming the quotient_stream multiplier routes to the composed wire format and is offered.
    accepted({**af_full, "multiplier": "quotient_stream"})
    refused({**af_full, "multiplier": "quotient-exact"}, intake_rust.COMPOSE_ANCILLA_FREE_REFUSAL)
    refused({**af_full, "multiplier": "split_step_compare"}, intake_rust.SPLIT_STEP_COMPARE_REFUSAL)
    refused({**run_design({"step5": {"backend": "selective_kick", "max_gradient_bits": 16}}), "multiplier": "quotient_stream"},
            intake_rust.COMPOSE_ANCILLA_FREE_REFUSAL)

    # 3. operand widths are the board's
    for doc, n_ops in ((pp, 2), (ptp, 3)):
        for key in ("widths", "operand_widths"):
            bad = [2048] * (n_ops - 1) + [2047]
            refused({**doc, "request": {**doc["request"], key: bad}},
                    intake_rust.widths_refusal(f"request.{key}", bad, doc["request"]["mode"]))
            accepted({**doc, "request": {**doc["request"], key: [2048] * n_ops}})
    assert intake_rust.widths_refusal("request.widths", [1, 2], "PhaseProduct").startswith("widths_not_board: ")

    # 4. merged controlled taps
    shave_pp = {**pp, "request": {**pp["request"], "overflow": "shave"}}
    for key in ("tap_merge", "u4_merge"):
        refused({**shave_pp, "request": {**shave_pp["request"], key: True}}, intake_rust.TAP_MERGE_REFUSAL)
        accepted({**shave_pp, "request": {**shave_pp["request"], key: False}})


def test_catalytic_cutoff_keeps_no_leaf_reads_the_step_geometry_without_the_cutoff():
    """A compose request whose every catalytic step keeps no leaf under its max_leaf_bits is detected from the request priced
    without its catalytic transform (the cutoff never reaches the binary); a cutoff that keeps one leaf passes."""
    tpl_dir = REPO_ROOT / "evaluation/starter/pack/templates"
    compose = json.loads((tpl_dir / "compose_on_entry_submission.json").read_text(encoding="utf-8"))
    (mid, module), = compose["modules"].items()
    side = 2348
    shapes = export_site_v2.CompiledPolicy(module, "t").trace_leaf_shapes_rect(side, side)
    narrowest = min(a + b for a, b in shapes)
    seen: list[Dict[str, Any]] = []

    def runner(binary: Path, payload: Dict[str, Any], catalog: Any = None):
        seen.append(payload)
        part = {"role": "step2", "reference": {"kernel": "grow", "xw": 2348, "zw": 2050, "expansion": [{"xw": side, "zw": side, "count": 1}]}}
        return {}, {"evaluations": [{"instances": [{"ledger": {"parts": [part], "evidence": {}}}]}]}

    def req(cut: int) -> Dict[str, Any]:
        return {"board": "compose", "modules": {mid: module}, "use": {"default": mid},
                "transforms": {"modulus": "7", "catalytic": {"step2": {"max_error": "1e-4", "max_leaf_bits": cut}}}}

    assert export_site_v2.catalytic_cutoff_keeps_no_leaf(Path("forshor"), req(narrowest - 1), runner=runner) is True
    assert export_site_v2.catalytic_cutoff_keeps_no_leaf(Path("forshor"), req(narrowest), runner=runner) is False
    assert all("transforms" not in p for p in seen)
    uncut = req(narrowest)
    del uncut["transforms"]["catalytic"]["step2"]["max_leaf_bits"]
    seen.clear()
    assert export_site_v2.catalytic_cutoff_keeps_no_leaf(Path("forshor"), uncut, runner=runner) is False and not seen


def test_shave_rotation_rate_names_the_tolerance_the_t_was_priced_at():
    """An ancilla-free product's panel tolerance and rate close the billed T: the bill's pair when it does, otherwise the
    pair at delta's per-rotation tolerance delta / 2 / rotations."""
    rots, base = 2393040, 1035072
    bill_eps, bill_rate = 0.5 * 1e-2 / rots, export_site_v2.ross_selinger_t(0.5 * 1e-2 / rots)
    assert export_site_v2._shave_rotation_rate("1e-2", base, rots, base + rots * bill_rate, bill_eps, bill_rate) == (bill_eps, bill_rate)
    eps = 0.5 * 3e-4 / rots
    rate = export_site_v2.ross_selinger_t(eps)
    got = export_site_v2._shave_rotation_rate("3e-4", base, rots, base + rots * rate, bill_eps, bill_rate)
    assert got == (eps, rate)
    # a T that neither pair closes keeps the bill's pair
    assert export_site_v2._shave_rotation_rate("3e-4", base, rots, 1.0, bill_eps, bill_rate) == (bill_eps, bill_rate)


def test_live_ancilla_free_compose_names_its_point_digest():
    """An ancilla-free compose design names its point program by the PhaseProduct route's canonical digest and prints the
    ancilla-free census ForShor-Rust priced it by (composeSpec.ancillaFree)."""
    test_bin_env = os.environ.get("FORSHOR_RUST_TEST_BIN", "").strip()
    if not test_bin_env or not Path(test_bin_env).is_file():
        pytest.skip("FORSHOR_RUST_TEST_BIN not set")
    live_bin = Path(test_bin_env)
    comp_tpl = json.loads((REPO_ROOT / "evaluation/starter/pack/templates/compose_extended_submission.json").read_text(encoding="utf-8"))

    comp_shave = json.loads(json.dumps(comp_tpl))
    for m in comp_shave["modules"].values():
        if isinstance(m, dict):
            m["overflow"] = "shave"
            m.pop("scratch_negation", None)
            m.pop("sliced_add", None)
    pub_cs, _ = export_site_v2.export_publish_request(comp_shave, live_bin, mode_profile="rust_v21")
    want = export_site_v2.shave_point_digest(export_site_v2.CompiledPolicy(export_site_v2._compose_product_module(comp_shave), title="t").policy_json)
    assert pub_cs["archive"]["overflow"] == pub_cs["submission"]["overflow"] == "shave"
    assert pub_cs["archive"]["shaveCanonicalDigest"] == pub_cs["submission"]["shaveCanonicalDigest"] == want
    for p in pub_cs["priced"]:
        census = p["panel"]["composeSpec"]["ancillaFree"]
        price = p["panel"]["composeSpec"]["price"]
        assert "shave" not in p["panel"] and census["canonicalDigest"] == want and census["borrow"] == "internal"
        assert sum(s_["baseT"] for s_ in census["sites"]) == price["baseT"]
        assert sum(s_["rotations"] for s_ in census["sites"]) == price["rotations"]
        assert all(s_["kernel"] == "internal_borrow" for s_ in census["sites"] if s_["xw"] is not None and s_["zw"])

    # The same ancilla-free design on the quotient_stream multiplier prints its census: the W1 Steps 3/4 (`own`) and the
    # eliminated scratch register are census sites, every product site stays on the ancilla-free kernel.
    comp_qs = {**comp_shave, "multiplier": "quotient_stream"}
    pub_qs, _ = export_site_v2.export_publish_request(comp_qs, live_bin, mode_profile="rust_v21")
    for p in pub_qs["priced"]:
        census = p["panel"]["composeSpec"]["ancillaFree"]
        price = p["panel"]["composeSpec"]["price"]
        assert p["panel"]["composeSpec"].get("multiplier") == "quotient_stream" and census["canonicalDigest"] == want
        assert sum(s_["baseT"] for s_ in census["sites"]) == price["baseT"]
        assert {s_["role"] for s_ in census["sites"]} >= {"own"} and "step4" not in {s_["role"] for s_ in census["sites"]}
        assert all(s_["kernel"] == "internal_borrow" for s_ in census["sites"] if s_["xw"] is not None and s_["zw"])


def test_compose_af_census_reads_the_ledger_and_refuses_what_is_not_a_circuit():
    """`composeSpec.ancillaFree` is one site per ForShor-Rust ledger part; a run whose product site is not on the ancilla-free
    kernel, has no Toffoli-class cost (the signed_product leaf beside shave measured base T 0 at the AF rotation count), or
    whose sites do not add up to its charges is refused as ancilla_free_census_mismatch."""
    def part(role, kernel, count, bt, rot, xw=None, zw=None, strip=None, pe=0):
        ref = {"kernel": kernel, **({"xw": xw, "zw": zw} if xw is not None else {}), **({"unsigned_strip": strip} if strip else {})}
        return {"role": role, "count": count, "base_T": str(count * bt), "rotations": str(count * rot), "phase_extra": pe,
                "per_call": {"base_T": str(bt), "rotations": str(rot)}, "reference": ref}

    def res(parts, base_t=None, rots=None):
        bt = sum(int(p["base_T"]) for p in parts) if base_t is None else base_t
        rt = sum(int(p["rotations"]) for p in parts) if rots is None else rots
        return {"evaluations": [{"instances": [{"ledger": {"parts": parts}, "charges": {"base_T": str(bt), "rotations": str(rt)}}]}]}

    good = [part("step1", "internal_borrow", 4095, 10562600, 5818325, 2049, 2348, [2048, 2347]),
            part("data", "internal_borrow", 8190, 700352, 2562213, 2049, 0, None, 2),
            part("feedback", "one_rotation", 4094, 0, 1)]
    census = export_site_v2.compose_af_census(res(good), "d" * 64)
    assert census["schema"] == export_site_v2.COMPOSE_AF_CENSUS_SCHEMA and census["canonicalDigest"] == "d" * 64
    assert [s_["role"] for s_ in census["sites"]] == ["step1", "data", "feedback"]
    assert census["sites"][0] == {"role": "step1", "kernel": "internal_borrow", "controlled": False, "xw": 2049, "zw": 2348,
                                  "unsignedStrip": [2048, 2347], "count": 4095, "baseT": 4095 * 10562600,
                                  "rotations": 4095 * 5818325, "perCallBaseT": 10562600, "perCallRotations": 5818325, "phaseExtra": 0}
    assert "canonicalDigest" not in export_site_v2.compose_af_census(res(good), None)
    for bad in ([part("step1", "grow", 4095, 10562600, 5818325, 2049, 2348)] + good[1:],
                [part("step1", "internal_borrow", 4095, 0, 5818325, 2049, 2348, [2048, 2347])] + good[1:],
                [part("step1", "internal_borrow", 4095, 10562600, 5818325, 2049, 2348)] + good[1:],
                good[1:]):
        with pytest.raises(ValueError, match="^ancilla_free_census_mismatch: "):
            export_site_v2.compose_af_census(res(bad), None)
    with pytest.raises(ValueError, match="^ancilla_free_census_mismatch: "):
        export_site_v2.compose_af_census(res(good, base_t=1), None)
    with pytest.raises(ValueError, match="^ancilla_free_census_mismatch: "):
        export_site_v2.compose_af_census({"evaluations": []}, None)


def test_derived_pool_fit_is_shared_by_verify_and_cold_reverify(monkeypatch):
    """A composed run whose undeclared pool leaves ForShor-Rust's ceiling at delta / 2 is re-priced once with the excess given
    up; the verification and the publish step's cold re-verify both price through `_price_compose_fitting_pool` (the
    exporter's `price_compose_fitting_pool`), so the cold bill is the recorded one (it was 5.11849655851e13 cold vs
    5.11849659029e13 recorded before)."""
    import inspect
    calls: list[int] = []
    monkeypatch.setattr(export_site_v2, "compose_error_ceiling_ppb", lambda res: res["ceiling"])

    def runner(binary, req, catalog=None):
        calls.append(req["pool_ppb"])
        return {}, {"ceiling": 4_999_999 if req["pool_ppb"] < 4_999_999 else 5_000_000}

    sub = {"board": "compose"}
    req = {"board": "compose", "pool_ppb": 4_999_999}
    out_req, _, out_res, ceiling, refit = intake_rust._price_compose_fitting_pool(sub, "1e-2", req, Path("forshor"), None, runner)
    assert out_req["pool_ppb"] == 4_999_998 and ceiling == 4_999_999 and calls == [4_999_999, 4_999_998]
    assert refit == {"delta": "1e-2", "trigger": "combined_ceiling", "suppliedPoolPpb": 4_999_999, "requiredPpb": 5_000_000,
                     "targetPpb": 4_999_999, "refittedPoolPpb": 4_999_998, "ceilingPpb": 4_999_999}
    # A declared pool at the declared delta is the participant's: never re-priced.
    calls.clear()
    declared = {"board": "compose", "pool_ppb": 4_999_999}
    out_req, _, _, ceiling, refit = intake_rust._price_compose_fitting_pool(declared, "1e-2", req, Path("forshor"), None, runner)
    assert out_req is req and calls == [4_999_999] and ceiling == 5_000_000 and refit is None
    src = inspect.getsource(intake_rust)
    assert src.count("_price_compose_fitting_pool(") == 3  # definition, verification, cold re-verify
    assert "_fit_derived_pool" not in src


def _error_limit_refusal(required: int, payload: dict) -> "export_site_v2.ForShorRefusal":
    """The envelope ForShor-Rust v1.1.0 returns for an over-budget composed ledger (its `required_ppb` only in the sentence)."""
    env = {"ok": False, "status": "refused", "refusal": {
        "class": "REJECTION", "code": "E:error_limit", "reason": "error_limit",
        "detail": ("The design's additional-loss ledger (rotation pool, Fourier and catalytic reservations, preparations and "
                   f"IQFT) totals {required} ppb, not strictly below delta/2; lower pool_ppb or a max_error so the ledger "
                   f"fits (required_ppb={required})."),
    }}
    return export_site_v2.ForShorRefusal.from_envelope(env, payload)


def test_required_ppb_is_read_from_the_refusal():
    exc = _error_limit_refusal(5_000_226, {"board": "compose"})
    assert exc.reason == "error_limit" and exc.required_ppb == 5_000_226
    # The bare reply's field agrees with the sentence; a disagreement or two values is a defect, never a guess.
    assert export_site_v2.parse_required_ppb("error_limit", "x (required_ppb=7)", 7) == 7
    with pytest.raises(RuntimeError, match="sentence but"):
        export_site_v2.parse_required_ppb("error_limit", "x (required_ppb=7)", 8)
    with pytest.raises(RuntimeError, match="several required_ppb"):
        export_site_v2.parse_required_ppb("error_limit", "required_ppb=7 required_ppb=9")
    with pytest.raises(RuntimeError, match="malformed"):
        export_site_v2.parse_required_ppb("error_limit", None, "7")
    # Only an error_limit refusal carries one.
    assert export_site_v2.parse_required_ppb("schema", "required_ppb=7") is None
    assert export_site_v2.parse_required_ppb("error_limit", "no number here") is None


def test_error_limit_refusal_refits_a_derived_pool_once():
    """ForShor-Rust v1.1.0 refuses an over-budget ledger at 1e-2 and states required_ppb: a harness-derived pool gives up
    exactly the excess and the run is sent once more; the re-fit is recorded."""
    calls: list[int] = []

    def send(req):
        calls.append(req["pool_ppb"])
        total = req["pool_ppb"] + 277  # the fixed reservations the binary charges beyond the declared max_error values
        if total >= 5_000_000:
            raise _error_limit_refusal(total, req)
        return {}, {"evaluations": [{"instances": [{"error": {"combined_ceiling_ppb": total}}]}], "derived_pool_ppb": None}

    sub = {"board": "compose"}
    req = {"board": "compose", "pool_ppb": 4_999_949}
    out_req, _, res, ceiling, refit = export_site_v2.price_compose_fitting_pool(sub, "1e-2", req, send)
    assert calls == [4_999_949, 4_999_722] and out_req["pool_ppb"] == 4_999_722 and ceiling == 4_999_999
    assert refit == {"delta": "1e-2", "trigger": "error_limit_refusal", "suppliedPoolPpb": 4_999_949, "requiredPpb": 5_000_226,
                     "targetPpb": 4_999_999, "refittedPoolPpb": 4_999_722, "ceilingPpb": 4_999_999}
    assert req["pool_ppb"] == 4_999_949  # the caller's request is not mutated

    # A declared pool (at the declared delta) is the participant's number: its refusal stands, no re-fit.
    calls.clear()
    with pytest.raises(export_site_v2.ForShorRefusal) as ei:
        export_site_v2.price_compose_fitting_pool({"board": "compose", "pool_ppb": 4_999_949}, "1e-2", req, send)
    assert ei.value.reason == "error_limit" and calls == [4_999_949]

    # ... but at a delta the participant did not declare the pool is the harness's again.
    calls.clear()
    out_req, *_ = export_site_v2.price_compose_fitting_pool(
        {"board": "compose", "pool_ppb": 4_999_949, "delta": "3e-4"}, "1e-2", req, send)
    assert calls == [4_999_949, 4_999_722]

    # Bounded: a second refusal after the one re-fit propagates (it is never re-fitted again).
    calls.clear()

    def always_over(req):
        calls.append(req["pool_ppb"])
        raise _error_limit_refusal(req["pool_ppb"] + 600, req)  # refused whatever pool it is sent

    with pytest.raises(export_site_v2.ForShorRefusal):
        export_site_v2.price_compose_fitting_pool(sub, "1e-2", req, always_over)
    assert calls == [4_999_949, 4_999_399]

    # A refusal for another reason is never re-fitted.
    def schema(req):
        raise export_site_v2.ForShorRefusal.from_envelope(
            {"ok": False, "refusal": {"class": "REJECTION", "code": "E:schema", "reason": "schema"}}, req)

    with pytest.raises(export_site_v2.ForShorRefusal, match="schema"):
        export_site_v2.price_compose_fitting_pool(sub, "1e-2", req, schema)

    # Fixed reservations that alone exceed the budget: no pool can fund it, the refusal stands.
    def hopeless(req):
        raise _error_limit_refusal(req["pool_ppb"] + 6_000_000, req)

    calls.clear()
    with pytest.raises(export_site_v2.ForShorRefusal):
        export_site_v2.price_compose_fitting_pool(sub, "1e-2", req, hopeless)


def test_refit_respects_a_declared_limit_and_a_binary_derived_pool_is_refused():
    def send(req):
        total = req["pool_ppb"] + 1_000
        return {}, {"evaluations": [{"instances": [{"error": {"combined_ceiling_ppb": total}}]}]}

    req = {"board": "compose", "pool_ppb": 4_000_000, "limit_ppb": 3_000_000}
    out_req, _, _, ceiling, refit = export_site_v2.price_compose_fitting_pool({"board": "compose"}, "1e-2", req, send)
    assert out_req["pool_ppb"] == 2_999_000 and ceiling == 3_000_000 and refit["targetPpb"] == 3_000_000

    def derived_reply(req):
        return {}, {"evaluations": [], "derived_pool_ppb": 123}

    with pytest.raises(RuntimeError, match="derived pool_ppb=123"):
        export_site_v2.price_compose_fitting_pool({"board": "compose"}, "1e-2", {"board": "compose", "pool_ppb": 5}, derived_reply)


def test_refusal_sentences_say_what_the_pinned_release_offers():
    """The leaf menu in the adaptive_b3 refusal and the quotient_stream refusal are true under the pinned verifier: every leaf
    the sentence offers "on any board" is accepted by the intake on the PhaseProduct and PhaseTripleProduct boards, and the
    quotient_stream sentence names the release condition instead of claiming no board offers it."""
    sys.path.insert(0, str(EVAL_DIR / "starter" / "pack"))
    import starter

    sentence = intake_rust.ADAPTIVE_B3_LEAF_REFUSAL
    assert sentence == starter.ADAPTIVE_B3_LEAF_REFUSAL
    assert "in an order-finding design" not in sentence
    any_board = sentence.split("choose a leaf the board offers: ", 1)[1].split(" on any board", 1)[0]
    forms = [f.strip() for f in any_board.replace(" or ", ", ").split(",") if f.strip()]
    assert set(forms) == {"rotations", "uniform", "hwp", "load_free_leaf_p"}
    leaves = {"rotations": {"form": "rotations", "method": "fallback"}, "uniform": {"form": "uniform"},
              "hwp": {"form": "hwp"}, "load_free_leaf_p": {"form": "load_free_leaf_p", "catalyst_bits": 32}}
    for form in forms:
        for doc in (_sample_pp_submission(), _sample_ptp_submission()):
            doc["submitted"] = {"submitted_phase_leaf": {"schema": "forshor.phase-leaf/v1", **leaves[form]}}
            got = intake_rust.validate_submission_doc(doc, allow_experiment=False)
            assert got["submitted"]["submitted_phase_leaf"]["form"] == form, (form, doc["board"])

    q = intake_rust.QUOTIENT_STREAM_REFUSAL
    assert q == starter.QUOTIENT_STREAM_REFUSAL == export_site_v2.QUOTIENT_STREAM_REFUSAL
    assert "not offered on any board" not in q and "release" in q
    assert epoch_rust.quotient_stream_priced() is True        # the pinned verifier offers it, so intake never prints the sentence
