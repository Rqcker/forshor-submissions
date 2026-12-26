#!/usr/bin/env python3
"""Pytest suite verifying the ForShor-Rust starter pack (`Submission/policy.json`, SHA-256 binary checks,
fail-closed `emit`, `price`, `verify`, `examples`, lightweight build, and `--legacy-engine` backwards compatibility)."""
from __future__ import annotations

import hashlib
import json
import os
import stat
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
PACK_SRC = HERE / "pack"
STARTER = PACK_SRC / "starter.py"
TEMPLATES = PACK_SRC / "templates"

NATIVE_TEMPLATES = (
    "pp_submission.json",
    "ptp_submission.json",
    "full_design_submission.json",
    "tree_submission.json",
    "ancilla_free_submission.json",
    "compose_extended_submission.json",
    "compose_on_entry_submission.json",
)


def _env() -> dict[str, str]:
    return {
        "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
        "HOME": os.environ.get("HOME", "/tmp"),
        "PYTHONDONTWRITEBYTECODE": "1",
    }


def _run_starter(*args, cwd: Path = PACK_SRC, env: dict[str, str] | None = None, starter: Path = STARTER):
    return subprocess.run(
        [sys.executable, "-I", "-B", str(starter), *map(str, args)],
        cwd=cwd,
        env=env or _env(),
        capture_output=True,
        text=True,
        timeout=180,
    )


def _make_mock_forshor_binary(dest: Path) -> tuple[Path, str]:
    """Deterministic Python-shebang mock of `forshor` CLI (--clean, --seal, --verify) for CI-portable tests."""
    script = f"""#!{sys.executable} -B
import hashlib, json, sys
from pathlib import Path

args = [a for a in sys.argv[1:] if a != "--clean"]
raw = sys.stdin.buffer.read()

def eval_payload(b: bytes) -> dict:
    doc = json.loads(b.decode("utf-8"))
    for wk in ("schema", "title", "legacyCompat"):
        if wk in doc:
            sys.stderr.write(f"E:parse-unknown-field: wrapper key {{wk}} leaked to forshor CLI\\n")
            sys.exit(1)
    board = doc.get("board", "pp")
    if board == "compose":
        return {{
            "ok": True,
            "board": "compose",
            "state": "composition_evaluation",
            "edition": "mock-edition-0000",
            "profile": "ForShor-Rust/v1.1.0@00000000:183ae1ce:" + str(doc.get("delta", "1e-2")),
            "input_sha256": hashlib.sha256(b.strip()).hexdigest(),
            "binding_sha256": hashlib.sha256(b"bind:" + b.strip()).hexdigest(),
            "plan_sha256": hashlib.sha256(b"plan:" + b.strip()).hexdigest(),
            "plan": {{}},
            "evaluations": [{{
                "instances": [{{
                    "Q_live": 6963,
                    "Q": 7844,
                    "charges": {{"base_T": "689420391660", "rotations": "1877807294"}},
                    "price": {{"T_model": 1883171041933.95, "kind": "model_only", "aggregation": "deterministic_model"}},
                }}]
            }}],
        }}
    ov = (doc.get("request") or {{}}).get("overflow", "grow")
    q = 4096 if ov == "shave" else (6339 if board == "ptp" else (9190 if board == "full" else 4181))
    t = 284352171.15 if ov == "shave" else (97630311.03 if board == "ptp" else (1852329226519.03 if board == "full" else 14073729.82))
    return {{
        "ok": True,
        "board": board,
        "stage": "resolved",
        "state": "native_product",
        "edition": "mock-edition-0000",
        "profile": "ForShor-Rust/v1.1.0@00000000:183ae1ce:" + str(doc.get("delta", "1e-2")),
        "input_sha256": hashlib.sha256(b.strip()).hexdigest(),
        "binding_sha256": hashlib.sha256(b"bind:" + b.strip()).hexdigest(),
        "bill": {{"Q": q, "T": t, "T_kind": "FIT", "rotations": 1234, "base_T": 4000, "delta": doc.get("delta", "1e-2")}},
        "product": {{"matrix_proofs": 1}},
        "resolved": {{}},
    }}

if args == ["--seal"]:
    rep = eval_payload(raw)
    seal = b"FS5\\x00" + hashlib.sha256(raw).hexdigest().encode("ascii") + b"|" + json.dumps(rep, sort_keys=True).encode("utf-8")
    sys.stdout.buffer.write(seal)
    sys.exit(0)
if len(args) == 2 and args[0] == "--verify":
    rec = Path(args[1]).read_bytes()
    rep = eval_payload(raw)
    want = b"FS5\\x00" + hashlib.sha256(raw).hexdigest().encode("ascii") + b"|" + json.dumps(rep, sort_keys=True).encode("utf-8")
    if rec != want:
        sys.stderr.write("E:receipt-mismatch\\n")
        sys.exit(1)
    sys.stdout.write("MATCH\\n")
    sys.exit(0)
if not args:
    for line in raw.splitlines():
        if line.strip():
            sys.stdout.write(json.dumps(eval_payload(line), sort_keys=True) + "\\n")
    sys.exit(0)
sys.stderr.write("unexpected args\\n")
sys.exit(2)
"""
    dest.write_text(script, encoding="utf-8")
    dest.chmod(stat.S_IRWXU | stat.S_IRGRP | stat.S_IXGRP | stat.S_IROTH | stat.S_IXOTH)
    return dest, hashlib.sha256(dest.read_bytes()).hexdigest()


def test_agent_rules_check_zero_problems():
    sys.path.insert(0, str(HERE))
    import agent_rules_check
    text = (REPO / agent_rules_check.DOC).read_text(encoding="utf-8")
    assert agent_rules_check.problems(text, REPO) == []


@pytest.mark.parametrize("template_name", NATIVE_TEMPLATES)
def test_emit_canonical_native_templates(template_name: str, tmp_path: Path):
    src = TEMPLATES / template_name
    out = tmp_path / "policy.json"
    res = _run_starter("emit", src, "--out", out)
    assert res.returncode == 0, res.stderr
    assert "input_sha256:" in res.stderr
    parsed = json.loads(out.read_text(encoding="utf-8"))
    assert parsed["board"] in ("pp", "ptp", "full", "compose")
    # Re-emitting canonical output must be byte-identical
    out2 = tmp_path / "policy2.json"
    res2 = _run_starter("emit", out, "--out", out2)
    assert res2.returncode == 0, res2.stderr
    assert out.read_bytes() == out2.read_bytes()


def test_emit_fail_closed_negative_controls(tmp_path: Path):
    base = json.loads((TEMPLATES / "pp_submission.json").read_text(encoding="utf-8"))

    # 1. Unknown top-level key
    bad = tmp_path / "unknown_top.json"
    bad.write_text(json.dumps({**base, "extra_field": 1}), encoding="utf-8")
    r = _run_starter("emit", bad)
    assert r.returncode == 1 and "E:parse-unknown-field" in r.stderr and "Traceback" not in r.stderr

    # 2. Unknown nested key in request
    bad_req = tmp_path / "unknown_req.json"
    bad_req.write_text(json.dumps({**base, "request": {**base["request"], "declared_ladder": [[2048, 3]]}}), encoding="utf-8")
    r = _run_starter("emit", bad_req)
    assert r.returncode == 1 and "E:parse-unknown-field" in r.stderr

    # 3. Duplicate key at top level and nested level
    dup_top = tmp_path / "dup_top.json"
    dup_top.write_text('{"board":"pp","board":"pp","request":{},"submitted":{}}', encoding="utf-8")
    r = _run_starter("emit", dup_top)
    assert r.returncode == 1 and "E:parse-duplicate-key" in r.stderr

    dup_nested = tmp_path / "dup_nested.json"
    dup_nested.write_text('{"board":"pp","request":{"mode":"PhaseProduct","mode":"PhaseProduct"},"submitted":{}}', encoding="utf-8")
    r = _run_starter("emit", dup_nested)
    assert r.returncode == 1 and "E:parse-duplicate-key" in r.stderr

    # 4. Floating-point literal forbidden
    flt = tmp_path / "float.json"
    flt.write_text(json.dumps(base).replace('"threshold": 81', '"threshold": 81.0'), encoding="utf-8")
    r = _run_starter("emit", flt)
    assert r.returncode == 1 and "E:parse-float" in r.stderr

    flt_delta = tmp_path / "float_delta.json"
    flt_delta.write_text('{"board":"pp","delta":0.01,"request":{},"submitted":{}}', encoding="utf-8")
    r = _run_starter("emit", flt_delta)
    assert r.returncode == 1 and "E:parse-float" in r.stderr

    # 5. Reserved serde private token rejected
    serde_priv = tmp_path / "serde_priv.json"
    serde_priv.write_text('{"$serde_json::private::Number":"1","board":"pp","request":{},"submitted":{}}', encoding="utf-8")
    r = _run_starter("emit", serde_priv)
    assert r.returncode == 1 and "E:parse-private-token" in r.stderr

    # 6. Oversized > 2 MiB rejected
    big = tmp_path / "oversized.json"
    big.write_bytes(b" " * (2 * 1024 * 1024 + 10) + b"{}")
    r = _run_starter("emit", big)
    assert r.returncode == 1 and "E:parse-oversized" in r.stderr

    # 7. --hosted rejects local-only experiment: true
    r = _run_starter("emit", TEMPLATES / "full_design_submission.json", "--hosted")
    assert r.returncode == 1 and "local-only" in r.stderr

    # 8. Full-board design without phaseProductEntry or experiment refused
    full_doc = json.loads((TEMPLATES / "full_design_submission.json").read_text(encoding="utf-8"))
    del full_doc["experiment"]
    missing_parent = tmp_path / "missing_parent.json"
    missing_parent.write_text(json.dumps(full_doc), encoding="utf-8")
    r = _run_starter("emit", missing_parent)
    assert r.returncode == 1 and "missing_phase_product_entry" in r.stderr

    # 9. Valid phaseProductEntry passes --hosted
    full_doc["phaseProductEntry"] = "a" * 40
    valid_hosted = tmp_path / "valid_hosted.json"
    valid_hosted.write_text(json.dumps(full_doc), encoding="utf-8")
    r = _run_starter("emit", valid_hosted, "--hosted")
    assert r.returncode == 0, r.stderr

    # 10. Non-canonical max_error ("250e-6") rejected
    full_doc["submitted"]["submitted_full_run"]["design"]["qft"]["data"]["max_error"] = "250e-6"
    bad_me = tmp_path / "bad_me.json"
    bad_me.write_text(json.dumps(full_doc), encoding="utf-8")
    r = _run_starter("emit", bad_me, "--hosted")
    assert r.returncode == 1 and "noncanonical" in r.stderr


def test_emit_from_table_conversion(tmp_path: Path):
    kmy = json.loads((REPO / "evaluation/engine/data/kmy_tables/operations.json").read_text(encoding="utf-8"))["targets"][0]
    table_doc = {
        "name": "kmy-pp",
        "mode": "PhaseProduct",
        "bands": [{"threshold": 81, "k": 3, "pointOrder": kmy["point_order"], "operations": kmy["operations"]}],
    }
    src = tmp_path / "table.json"
    src.write_text(json.dumps(table_doc), encoding="utf-8")
    out = tmp_path / "emitted.json"
    r = _run_starter("emit", src, "--from-table", "--board", "pp", "--ancilla-free", "--out", out)
    assert r.returncode == 0, r.stderr
    emitted = json.loads(out.read_text(encoding="utf-8"))
    assert emitted["board"] == "pp"
    assert emitted["request"]["overflow"] == "shave"
    assert emitted["request"]["bands"][0]["points"] == [[False, 0], [False, 1], [True, 0], [False, -1], [False, -2]]

    # Design key in table JSON is still refused
    bad_table = tmp_path / "bad_table.json"
    bad_table.write_text(json.dumps({**table_doc, "readout": "semiclassical"}), encoding="utf-8")
    r2 = _run_starter("emit", bad_table, "--from-table")
    assert r2.returncode == 1 and "table policy JSON cannot select circuit design options" in r2.stderr


def test_binary_sha256_fail_closed_and_mock_e2e(tmp_path: Path):
    mock_bin, bin_sha = _make_mock_forshor_binary(tmp_path / "forshor")

    # 1. Exact SHA-256 passes price, verify (--seal & --receipt), and examples --check
    out_price = tmp_path / "price.json"
    r = _run_starter("price", TEMPLATES / "pp_submission.json", "--binary", mock_bin, "--binary-sha256", bin_sha, "--json", out_price)
    assert r.returncode == 0, r.stderr
    priced = json.loads(out_price.read_text(encoding="utf-8"))
    assert priced["schema"] == "forshor-starter.rust-price/1"
    assert priced["binary_sha256"] == bin_sha
    assert priced["result"]["Q"] == 4181
    assert "full_run" in priced

    receipt = tmp_path / "receipt.fs5"
    out_verify = tmp_path / "verify.json"
    r = _run_starter("verify", TEMPLATES / "pp_submission.json", "--binary", mock_bin, "--binary-sha256", bin_sha, "--seal", receipt, "--json", out_verify)
    assert r.returncode == 0, r.stderr
    assert receipt.is_file() and json.loads(out_verify.read_text())["verified"] is True

    # Re-verify against saved receipt
    r = _run_starter("verify", TEMPLATES / "pp_submission.json", "--binary", mock_bin, "--binary-sha256", bin_sha, "--receipt", receipt)
    assert r.returncode == 0, r.stderr

    # Tampered receipt fails closed
    tampered = tmp_path / "tampered.fs5"
    tampered.write_bytes(receipt.read_bytes() + b"tamper")
    r = _run_starter("verify", TEMPLATES / "pp_submission.json", "--binary", mock_bin, "--binary-sha256", bin_sha, "--receipt", tampered)
    assert r.returncode == 1 and "E:receipt-mismatch" in r.stderr

    # Wrong binary SHA-256 fails closed
    wrong_sha = "0" * 64
    r = _run_starter("price", TEMPLATES / "pp_submission.json", "--binary", mock_bin, "--binary-sha256", wrong_sha)
    assert r.returncode == 1 and "SHA-256 mismatch" in r.stderr

    # Symlink binary fails closed
    link_bin = tmp_path / "forshor-link"
    link_bin.symlink_to(mock_bin)
    r = _run_starter("price", TEMPLATES / "pp_submission.json", "--binary", link_bin)
    assert r.returncode == 1 and "not a symlink" in r.stderr

    # Auto-fetch refuses fail-closed when pin target has unpinned checksums
    placeholder_pin = json.loads((PACK_SRC / "forshor-rust.pin.json").read_text(encoding="utf-8"))
    for spec in placeholder_pin["targets"].values():
        spec["tarball_sha256"] = "UNPINNED_TARGET"
        spec["binary_sha256"] = "UNPINNED_TARGET"
    placeholder_pin_path = tmp_path / "placeholder-pin.json"
    placeholder_pin_path.write_text(json.dumps(placeholder_pin), encoding="utf-8")
    r = _run_starter("price", TEMPLATES / "pp_submission.json", "--pin", placeholder_pin_path)
    assert r.returncode == 1 and "auto-fetch refused fail-closed" in r.stderr

    # examples --check passes via mock binary
    r = _run_starter("examples", "--check", "--binary", mock_bin, "--binary-sha256", bin_sha)
    assert r.returncode == 0 and "every example matches its pinned output" in r.stdout

    # Canonical wrapper fields (`schema`, `title`, `legacyCompat`) pass emit/price/verify
    # and are stripped before reaching the `forshor` CLI stdin.
    base_pp = json.loads((TEMPLATES / "pp_submission.json").read_text(encoding="utf-8"))
    wrapped_pp = {
        "schema": "forshor-rust.submission/v1",
        "title": "Wrapped PP test",
        "legacyCompat": {"sourceFormat": "Policy.lean", "leanSha256": "a" * 64, "namespace": "PolicySubmission"},
        **base_pp,
    }
    wrapped_in = tmp_path / "wrapped_pp.json"
    wrapped_in.write_text(json.dumps(wrapped_pp), encoding="utf-8")
    r_emit = _run_starter("emit", wrapped_in, "--delta", "3e-4")
    assert r_emit.returncode == 0, r_emit.stderr
    assert json.loads(r_emit.stdout)["delta"] == "3e-4"
    r_ver = _run_starter("verify", wrapped_in, "--binary", mock_bin, "--binary-sha256", bin_sha)
    assert r_ver.returncode == 0, r_ver.stderr


def test_build_lightweight_forshor_rust_pack(tmp_path: Path):
    mock_bin, bin_sha = _make_mock_forshor_binary(tmp_path / "forshor")
    dist = tmp_path / "dist"
    res = subprocess.run(
        [sys.executable, "-B", str(HERE / "build_starter_pack.py"), "--out", str(dist), "--binary", str(mock_bin), "--allow-dirty"],
        cwd=REPO,
        env={**_env(), "FORSHOR_RUST_SHA256": bin_sha},
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert res.returncode == 0, res.stdout + res.stderr
    pack = dist / "forshor-challenge-starter"
    zip_file = dist / "forshor-challenge-starter.zip"
    assert pack.is_dir() and zip_file.is_file()
    assert not (pack / "engine").exists(), "default ForShor-Rust pack must not vendor evaluation/engine/"
    assert (dist / "forshor-skill.md").read_bytes() == (pack / "SKILL.md").read_bytes()
    manifest = json.loads((pack / "MANIFEST.json").read_text(encoding="utf-8"))
    assert manifest["mode"] == "forshor-rust"
    assert manifest["epoch"] == "forshor-rust-v1"
    assert manifest["legacy_epoch"] == "ab1f8887b1b50e56"
    assert manifest["pinnedRustExamples"] is True

    # Verify every file in MANIFEST.json matches its recorded sha256
    for entry in manifest["files"]:
        fp = pack / entry["path"]
        assert fp.is_file(), entry["path"]
        assert hashlib.sha256(fp.read_bytes()).hexdigest() == entry["sha256"], entry["path"]

    # Run test_pack_docs against the built pack
    sys.path.insert(0, str(HERE))
    import test_pack_docs
    bad = test_pack_docs.check_pack_docs(pack)
    assert not bad, "\n".join(bad)

    # Run unzipped pack standalone with zero third-party deps
    unzipped = tmp_path / "unzipped"
    zipfile.ZipFile(zip_file).extractall(unzipped)
    unpacked = unzipped / "forshor-challenge-starter"
    r = _run_starter("examples", "--check", "--binary", mock_bin, "--binary-sha256", bin_sha, cwd=unpacked, starter=unpacked / "starter.py")
    assert r.returncode == 0 and "every example matches its pinned output" in r.stdout

    # --legacy-compat fails cleanly on lightweight pack (no engine/ bundled)
    r_leg = _run_starter("examples", "--check", "--legacy-compat", cwd=unpacked, starter=unpacked / "starter.py")
    assert r_leg.returncode == 1 and "legacy Python/Qualtran engine is not bundled" in r_leg.stderr


def test_extended_starter_emit_k64_bands_4096_compose_and_refusals(tmp_path: Path):
    """Extended starter CLI coverage: compose template (--hosted), k<=64, 4096 bands, extended options & refusals."""
    mock_bin, bin_sha = _make_mock_forshor_binary(tmp_path / "forshor")

    # 1. Canonical compose_extended_submission.json passes emit --hosted, price, and verify --hosted --seal!
    comp_tpl = TEMPLATES / "compose_extended_submission.json"
    r_emit = _run_starter("emit", comp_tpl, "--hosted")
    assert r_emit.returncode == 0, r_emit.stderr
    assert json.loads(r_emit.stdout)["board"] == "compose"
    r_price = _run_starter("price", comp_tpl, "--binary", mock_bin, "--binary-sha256", bin_sha)
    assert r_price.returncode == 0, r_price.stderr
    r_ver = _run_starter("verify", comp_tpl, "--hosted", "--seal", tmp_path / "comp.fs5", "--binary", mock_bin, "--binary-sha256", bin_sha)
    assert r_ver.returncode == 0, r_ver.stderr

    # 2. Native k = 64 (127-point PP) passes emit --hosted; k = 65 refuses!
    pts64 = [[False, 0], [True, 0]]
    v = 1
    while len(pts64) < 127:
        pts64.append([False, v])
        if len(pts64) < 127:
            pts64.append([False, -v])
        v += 1
    k64_doc = {
        "board": "pp",
        "request": {
            "mode": "PhaseProduct",
            "bands": [{"threshold": 256, "k": 64, "points": pts64, "ops": [[4, i % 64] for i in range(127)]}],
        },
        "submitted": {},
    }
    k64_p = tmp_path / "k64.json"
    k64_p.write_text(json.dumps(k64_doc), encoding="utf-8")
    assert _run_starter("emit", k64_p, "--hosted").returncode == 0

    k65_doc = json.loads(json.dumps(k64_doc))
    k65_doc["request"]["bands"][0]["k"] = 65
    k65_p = tmp_path / "k65.json"
    k65_p.write_text(json.dumps(k65_doc), encoding="utf-8")
    r65 = _run_starter("emit", k65_p, "--hosted")
    assert r65.returncode == 1 and "Traceback" not in r65.stderr

    # 3. 300 bands passes emit --hosted; 4097 bands refuses!
    k2_pts = [[False, 0], [False, -1], [False, 1]]
    k2_ops = [[4, 0], [2, 1], [3, 0, 1, 0, 0], [4, 0], [2, 1], [3, 0, 1, 0, 0], [3, 0, 1, 0, 0], [4, 0], [3, 0, 1, 1, 0]]
    b300_p = tmp_path / "b300.json"
    b300_p.write_text(json.dumps({
        "board": "pp",
        "request": {"mode": "PhaseProduct", "bands": [{"threshold": 1000 - i, "k": 2, "points": k2_pts, "ops": k2_ops} for i in range(300)]},
        "submitted": {},
    }), encoding="utf-8")
    assert _run_starter("emit", b300_p, "--hosted").returncode == 0

    b4097_p = tmp_path / "b4097.json"
    b4097_p.write_text(json.dumps({
        "board": "pp",
        "request": {"mode": "PhaseProduct", "bands": [{"threshold": 5000 - i, "k": 2, "points": k2_pts, "ops": k2_ops} for i in range(4097)]},
        "submitted": {},
    }), encoding="utf-8")
    r4097 = _run_starter("emit", b4097_p, "--hosted")
    assert r4097.returncode == 1 and "4096" in r4097.stderr and "Traceback" not in r4097.stderr

    # 4. Extended standalone product axes & principled refusals via starter.py emit --hosted
    pp_base = json.loads((TEMPLATES / "pp_submission.json").read_text(encoding="utf-8"))
    ptp_base = json.loads((TEMPLATES / "ptp_submission.json").read_text(encoding="utf-8"))
    for name, ok_doc in (
        ("pp_modmul", {**pp_base, "request": {**pp_base["request"], "pp_modmul_score": True}}),
        ("pp_scan", {**pp_base, "request": {**pp_base["request"], "exact_widths": False}}),
        ("ptp_uniform", {**ptp_base, "submitted": {"submitted_phase_leaf": {"schema": "forshor.phase-leaf/v1", "form": "uniform"}}}),
        # hwp and load_free_leaf_p on the standalone (uncontrolled) products: measured uncompute and mixed rounding allowed.
        ("pp_hwp_measured", {**pp_base, "submitted": {"submitted_phase_leaf": {"schema": "forshor.phase-leaf/v1", "form": "hwp", "r_cap": 8, "measured_uncompute": True}}}),
        ("ptp_hwp", {**ptp_base, "submitted": {"submitted_phase_leaf": {"schema": "forshor.phase-leaf/v1", "form": "hwp"}}}),
        ("pp_lf_mixed", {**pp_base, "submitted": {"submitted_phase_leaf": {"schema": "forshor.phase-leaf/v1", "form": "load_free_leaf_p", "catalyst_bits": 32, "mixed_rounding": True, "fresh_rng": True}}}),
        ("ptp_lf", {**ptp_base, "submitted": {"submitted_phase_leaf": {"schema": "forshor.phase-leaf/v1", "form": "load_free_leaf_p", "catalyst_bits": 32, "mixed_rounding": False, "fresh_rng": True}}}),
    ):
        p = tmp_path / f"ok_{name}.json"
        p.write_text(json.dumps(ok_doc), encoding="utf-8")
        r = _run_starter("emit", p, "--hosted")
        assert r.returncode == 0, f"{name}: {r.stderr}"

    full_ppe = {**pp_base, "board": "full", "phaseProductEntry": "a" * 40}
    for name, bad_doc, needle in (
        ("sliced_scratch", {**pp_base, "request": {**pp_base["request"], "sliced_add": True, "scratch_negation": True}}, "sliced_options"),
        ("shave_sliced", {**pp_base, "request": {**pp_base["request"], "overflow": "shave", "sliced_add": True}}, "shave_options"),
        ("shave_scratch", {**pp_base, "request": {**pp_base["request"], "overflow": "shave", "scratch_negation": True}}, "shave_options"),
        ("ptp_squarer", {**ptp_base, "request": {**ptp_base["request"], "ptp_squarer_a2z": True}}, "ptp_squarer_a2z_refused"),
        ("ptp_unequal_ab", {**ptp_base, "request": {**ptp_base["request"], "ptp_squarer_a2z": True, "widths": [128, 64, 128]}}, "ptp_squarer_a2z_refused"),
        ("hwp_meas_bad", {**full_ppe, "submitted": {"submitted_readout": "semiclassical", "submitted_phase_leaf": {"schema": "forshor.phase-leaf/v1", "form": "hwp", "r_cap": 8, "measured_uncompute": True}}}, "measure_under_control"),
        ("pp_lf_seed_bad", {**pp_base, "submitted": {"submitted_phase_leaf": {"schema": "forshor.phase-leaf/v1", "form": "load_free_leaf_p", "catalyst_bits": 32, "mixed_rounding": True, "fresh_rng": False}}}, "seed_not_fresh"),
        ("lf_seed_bad", {**full_ppe, "submitted": {"submitted_readout": "semiclassical", "submitted_phase_leaf": {"schema": "forshor.phase-leaf/v1", "form": "load_free_leaf_p", "catalyst_bits": 32, "mixed_rounding": True, "fresh_rng": False}}}, "seed_not_fresh"),
        ("hrs_mult_bad", {**full_ppe, "multiplier": "quotient_stream", "submitted": {"submitted_readout": "semiclassical", "submitted_comparator": "HRS-PP-hybrid"}}, "comparator_multiplier_conflict"),
        ("q_scratch_bad", {"board": "compose", "contract_version": 1, "multiplier": "quotient_stream", "fourier": {"scratch": {"choice": "exact"}}, "modules": {"m": "leaf"}, "use": {"default": "m"}}, "quotient_has_no_scratch"),
        # split_step_compare is priced outside ForShor-Rust's refinement check: refused by name, on full and in compose (RULE-283).
        ("full_split", {**full_ppe, "multiplier": "split_step_compare", "submitted": {"submitted_readout": "semiclassical"}}, "split_step_compare_not_offered: the split_step_compare multiplier topology"),
        ("full_split_hrs", {**full_ppe, "multiplier": "splitCompare", "submitted": {"submitted_readout": "semiclassical", "submitted_comparator": "HRS-PP-hybrid"}}, "split_step_compare_not_offered: "),
        ("compose_split_profile", {"board": "compose", "contract_version": 1, "multiplier": {"topology": "split_step_compare", "profile": "split-step4-kicks"}, "modules": {"m": "leaf"}, "use": {"default": "m"}}, "split_step_compare_not_offered: the split_step_compare multiplier topology"),
        ("compose_split_camel", {"board": "compose", "contract_version": 1, "multiplier": "splitStep2FallbackStep4Kicks", "modules": {"m": "leaf"}, "use": {"default": "m"}}, "split_step_compare_not_offered: "),
        # adaptive_b3 is not a leaf (a ForShor-Rust primitive selector): refused by name on every board and in compose.
        ("pp_b3", {**pp_base, "submitted": {"submitted_phase_leaf": {"schema": "forshor.phase-leaf/v1", "form": "adaptive_b3"}}}, "adaptive_b3_not_a_leaf: adaptive_b3 is not a leaf;"),
        ("ptp_b3", {**ptp_base, "submitted": {"submitted_phase_leaf": {"schema": "forshor.phase-leaf/v1", "form": "adaptive_b3"}}}, "adaptive_b3_not_a_leaf: adaptive_b3 is not a leaf;"),
        ("full_b3", {**full_ppe, "submitted": {"submitted_readout": "semiclassical", "submitted_phase_leaf": {"schema": "forshor.phase-leaf/v1", "form": "adaptive_b3"}}}, "adaptive_b3_not_a_leaf: adaptive_b3 is not a leaf;"),
        ("compose_b3", {"board": "compose", "contract_version": 1, "leaf": {"form": "adaptive_b3"}, "modules": {"m": "leaf"}, "use": {"default": "m"}}, "adaptive_b3_not_a_leaf: adaptive_b3 is not a leaf;"),
    ):
        p = tmp_path / f"bad_{name}.json"
        p.write_text(json.dumps(bad_doc), encoding="utf-8")
        r = _run_starter("emit", p, "--hosted")
        assert r.returncode == 1 and needle in r.stderr and "Traceback" not in r.stderr, f"{name}: {r.stderr}"


def test_starter_cli_prevalidators_k12_full_limits_and_delta_floor(tmp_path: Path):
    """Starter CLI end-to-end checks for k=12 full auto-scoring, point/shift/ops/mlowgate/iqft/delta limits."""
    mock_bin, bin_sha = _make_mock_forshor_binary(tmp_path / "mock-forshor")
    pp_base = json.loads((TEMPLATES / "pp_submission.json").read_text(encoding="utf-8"))
    ppe = "a" * 40

    # board='pp' with k = 12 auto-scores BOTH pp (result) AND full (full_run) via starter.py price!
    pts12 = [[False, 0], [True, 0]]
    v = 1
    while len(pts12) < 23:
        pts12.append([False, v])
        if len(pts12) < 23:
            pts12.append([False, -v])
        v += 1
    k12_doc = {
        "board": "pp",
        "request": {
            "mode": "PhaseProduct",
            "bands": [{"threshold": 128, "k": 12, "points": pts12, "ops": [[4, i % 12] for i in range(23)]}],
        },
        "submitted": {},
    }
    k12_p = tmp_path / "k12.json"
    k12_p.write_text(json.dumps(k12_doc), encoding="utf-8")
    k12_json = tmp_path / "k12_out.json"
    r_k12 = _run_starter("price", k12_p, "--json", k12_json, "--binary", mock_bin, "--binary-sha256", bin_sha)
    assert r_k12.returncode == 0, r_k12.stderr
    k12_out = json.loads(k12_json.read_text(encoding="utf-8"))
    assert k12_out["board"] == "pp" and "full_run" in k12_out and k12_out["full_run"]["Q"] > 0

    # > 1024-bit point refused by starter.py emit.
    bad_pt_doc = json.loads(json.dumps(pp_base))
    bad_pt_doc["request"]["bands"][-1]["points"][-1] = [False, 1 << 1024]
    bad_pt_p = tmp_path / "bad_pt.json"
    bad_pt_p.write_text(json.dumps(bad_pt_doc), encoding="utf-8")
    r_pt = _run_starter("emit", bad_pt_p)
    assert r_pt.returncode == 1 and "1024-bit" in r_pt.stderr and "Traceback" not in r_pt.stderr

    # shift = 4097 refused on shiftL and addScaled.
    for tag, bad_op in (("shiftl", [0, 0, 4097]), ("addscaled", [3, 0, 1, 0, 4097])):
        bad_sh_doc = json.loads(json.dumps(pp_base))
        bad_sh_doc["request"]["bands"][-1]["ops"].insert(0, bad_op)
        bad_sh_p = tmp_path / f"bad_sh_{tag}.json"
        bad_sh_p.write_text(json.dumps(bad_sh_doc), encoding="utf-8")
        r_sh = _run_starter("emit", bad_sh_p)
        assert r_sh.returncode == 1 and "4096" in r_sh.stderr and "Traceback" not in r_sh.stderr

    # mlowgate j = 16385 refused, parity_iqft word volume > 2*65536 refused, scale > 60 refused.
    ml_doc = {
        "schema": "forshor.mlowgate/v1",
        "bit_order": "lsb_first",
        "angle_unit": "pi",
        "record": "rec[i] = outcome (0 or 1) of the i-th measureReset node executed (absolute slot, oldest first, 0-based); each measureReset appends one slot",
        "ff_angle_rule": "ffPhase(q, j) applies Phase(q, theta) with theta = -(sum_{i=0}^{j-1} rec[i] / 2^(j-i)) in units of pi (a dyadic rational; a missing slot counts as 0)",
        "num_measurements": 16385,
        "meta": {"control": 0, "rounds": 16385},
        "circuit": {"op": "seq", "body": [{"op": "measureReset", "q": 0}] * 16385 + [{"op": "ffPhase", "q": 0, "j": 16385}]},
    }
    ml_p = tmp_path / "bad_ml_j.json"
    ml_p.write_text(
        json.dumps({
            "board": "full",
            "phaseProductEntry": ppe,
            "mlowgate": ml_doc,
            "request": pp_base["request"],
            "submitted": {"submitted_readout": "semiclassical"},
        }),
        encoding="utf-8",
    )
    r_ml = _run_starter("emit", ml_p)
    assert r_ml.returncode == 1 and "mlowgate_ff_j_limit" in r_ml.stderr and "Traceback" not in r_ml.stderr

    iqft_p = tmp_path / "bad_iqft_vol.json"
    iqft_p.write_text(
        json.dumps({
            "board": "full",
            "phaseProductEntry": ppe,
            "power_order": "descending",
            "parity_iqft": {"cutoff": 2, "words": [{"d": 2, "negative": "t" * 65537}]},
            "request": pp_base["request"],
            "submitted": {},
        }),
        encoding="utf-8",
    )
    r_iq = _run_starter("emit", iqft_p)
    assert r_iq.returncode == 1 and "iqft_word_volume" in r_iq.stderr and "Traceback" not in r_iq.stderr

    bad_sc_p = tmp_path / "bad_scale61.json"
    bad_sc_p.write_text(
        json.dumps({
            "board": "full",
            "phaseProductEntry": ppe,
            "request": pp_base["request"],
            "submitted": {
                "submitted_readout": "semiclassical",
                "submitted_full_run": {
                    "schema": "forshor.full-run-selection/v1",
                    "design": {
                        "schema": "forshor.design-local/v1",
                        "qft": {"data": {"backend": "ross_selinger", "target": "approximate", "max_error": "1e-61"}},
                    },
                },
            },
        }),
        encoding="utf-8",
    )
    r_sc = _run_starter("emit", bad_sc_p)
    assert r_sc.returncode == 1 and "scale <= 60" in r_sc.stderr and "Traceback" not in r_sc.stderr

    # CLI --delta floor extends down to 1e-60: 1e-20 & 1e-60 succeed, 1e-61 refuses!
    pp_p = tmp_path / "pp_plain.json"
    pp_p.write_text(json.dumps(pp_base), encoding="utf-8")
    for ok_delta in ("1e-20", "1e-60"):
        out_p = tmp_path / f"price_{ok_delta}.json"
        r_ok = _run_starter(
            "price", pp_p, "--delta", ok_delta, "--json", out_p, "--binary", mock_bin, "--binary-sha256", bin_sha
        )
        assert r_ok.returncode == 0, f"--delta {ok_delta}: {r_ok.stderr}"
        assert json.loads(out_p.read_text(encoding="utf-8"))["delta"] == ok_delta

    r_too_small = _run_starter(
        "price", pp_p, "--delta", "1e-61", "--binary", mock_bin, "--binary-sha256", bin_sha
    )
    assert r_too_small.returncode == 1 and "1e-60" in r_too_small.stderr and "Traceback" not in r_too_small.stderr


def test_real_local_forshor_binary_if_available():
    env_bin = os.environ.get("FORSHOR_RUST_TEST_BIN") or os.environ.get("FORSHOR_RUST_BIN")
    if not env_bin:
        pytest.skip("set FORSHOR_RUST_TEST_BIN to exercise a live ForShor-Rust binary")
    real_bin = Path(env_bin)
    if not (real_bin.is_file() and os.access(real_bin, os.X_OK)):
        pytest.skip(f"ForShor-Rust binary not executable: {real_bin}")
    bin_sha = hashlib.sha256(real_bin.read_bytes()).hexdigest()
    r = _run_starter("examples", "--check", "--binary", real_bin, "--binary-sha256", bin_sha)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "every example matches its pinned output" in r.stdout
