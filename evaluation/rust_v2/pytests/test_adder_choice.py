"""The adder choice (`request.adder`: "cuccaro", the default, or "gidney"), end to end, and the exact gate trace under it.

ForShor-Rust v1.1.0 prices every Toom addition as ONE circuit of the declared kind (`tariffs::add_circuit`): Cuccaro 2004,
2e-3 Toffoli and 1 clean ancilla; Gidney 2018, e-1 ANDs and e-1 clean ancillas. The intake and the starter accept the field
(an explicit "cuccaro" is the omitted field), refuse any other value with `adder_not_offered`, and refuse "gidney" beside
the ancilla-free product. The exporter's gate trace re-derives the binary's Toffoli/AND counts by the law of the binary that
priced the bill (`gate_law_of_bill`) with no tolerance. The live cases run when FORSHOR_RUST_TEST_BIN names a v1.1.0 binary.
"""
from __future__ import annotations

import copy
import json
import os
from pathlib import Path
import sys
from typing import Any, Dict

import pytest

REPO_ROOT = Path(__file__).resolve().parents[3]
for _p in (str(REPO_ROOT / "evaluation"), str(REPO_ROOT / "evaluation" / "rust_v2"), str(REPO_ROOT / "evaluation" / "starter" / "pack"),
           str(Path(__file__).resolve().parent)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import export_site_v2 as ex  # noqa: E402
import intake_rust  # noqa: E402
import starter  # noqa: E402
from test_rust_v2 import _mock_forshor_runner, _sample_pp_submission  # noqa: E402

V110 = (1, 1, 0)
V102 = (1, 0, 2)


def _with_adder(doc: Dict[str, Any], adder: Any) -> Dict[str, Any]:
    out = copy.deepcopy(doc)
    if adder is not None:
        out["request"]["adder"] = adder
    return out


# ---------------------------------------------------------------- the per-operation laws
def test_gate_laws_match_the_binary_tariffs():
    cuccaro, gidney, legacy = ex.GateLaw("cuccaro"), ex.GateLaw("gidney"), ex.LEGACY_GATE_LAW
    for e in range(0, 40):
        assert cuccaro.add_units(e) == (0 if e < 2 else 2 * e - 3)
        assert gidney.add_units(e) == (0 if e < 2 else e - 1)
        assert legacy.add_units(e) == max(0, e - 1)
    # sliced: the effective width is width - shift
    assert cuccaro.add(20, 5, True) == 2 * 15 - 3 and cuccaro.add(20, 5, False) == 37
    assert gidney.add(20, 5, True) == 14 and gidney.add(3, 5, True) == 0
    # one-qubit negation: v1.1.0 prices the generated circuit's own counts at w <= 6
    assert [cuccaro.negation(w, False) for w in range(1, 9)] == [0, 0, 1, 9, 11, 23, 52, 68]
    assert [legacy.negation(w, False) for w in range(1, 9)] == [0, 0, 12, 20, 32, 44, 52, 68]
    assert all(law.negation(w, True) == max(0, 2 * w - 3) for law in (cuccaro, gidney, legacy) for w in range(1, 9))
    assert cuccaro.scratch_negation_delta_t(3) == 4 * (3 - 1) and legacy.scratch_negation_delta_t(3) == 4 * (3 - 12)
    with pytest.raises(ValueError, match="adder_not_offered"):
        ex.GateLaw("ripple")


def test_the_law_is_the_declared_adder_cross_checked_against_the_bill_and_the_release():
    req_c, req_g, req_none = {"adder": "cuccaro"}, {"adder": "gidney"}, {}
    assert ex.gate_law_of_bill(req_none, {"adder": "cuccaro"}, "w", V110).adder == "cuccaro"
    assert ex.gate_law_of_bill(req_g, {"adder": "gidney"}, "w", V110).adder == "gidney"
    # A v1.1.0 route whose bill does not repeat the adder (the sliced-add product engine) is priced by the declared adder.
    assert ex.gate_law_of_bill(req_g, {}, "w", V110).adder == "gidney"
    assert ex.gate_law_of_bill(req_none, {}, "w", V110).adder == "cuccaro"
    # A pre-v1.1.0 binary has one law and no adder choice.
    assert ex.gate_law_of_bill(req_none, {}, "w", V102) is ex.LEGACY_GATE_LAW
    assert ex.gate_law_of_bill(req_none, {}, "w", None) is ex.LEGACY_GATE_LAW
    for bad in ((req_g, {"adder": "cuccaro"}, V110), (req_c, {"adder": "gidney"}, None), (req_c, {}, V102),
                (req_g, {}, None), (req_none, {"adder": "cuccaro"}, V102), (req_none, {"adder": "ripple"}, V110)):
        with pytest.raises(RuntimeError):
            ex.gate_law_of_bill(*bad[:2], "w", bad[2])
    with pytest.raises(ValueError, match="adder_not_offered"):
        ex.gate_law_of_bill({"adder": "ripple"}, {}, "w", V110)


def test_binary_version_is_read_from_the_binary(tmp_path):
    assert ex.forshor_binary_version(tmp_path / "missing") is None
    plain = tmp_path / "plain"
    plain.write_bytes(b"not executable")
    assert ex.forshor_binary_version(plain) is None
    fake = tmp_path / "fake"
    fake.write_text('#!/bin/sh\necho \'{"version":"1.1.0","edition":"x"}\'\n')
    fake.chmod(0o755)
    assert ex.forshor_binary_version(fake) == (1, 1, 0)
    mute = tmp_path / "mute"
    mute.write_text("#!/bin/sh\necho nope\n")
    mute.chmod(0o755)
    with pytest.raises(RuntimeError, match="did not state a release version"):
        ex.forshor_binary_version(mute)


# ---------------------------------------------------------------- the exporter traces each adder exactly
@pytest.mark.parametrize("adder", [None, "cuccaro", "gidney"])
def test_export_traces_every_adder_exactly(tmp_path, adder):
    dummy = tmp_path / "forshor"
    dummy.write_bytes(b"mock")
    doc = _with_adder(_sample_pp_submission(), adder)
    pub, side = ex.export_publish_request(doc, dummy, mode_profile="rust_v21", runner=_mock_forshor_runner())
    assert pub["priced"]
    product_entries = [e for e in side["entries"] if e.get("adder") is not None]
    assert product_entries and {e["adder"] for e in product_entries} == {adder or "cuccaro"}


def test_a_bill_priced_by_another_adder_aborts_the_export(tmp_path):
    dummy = tmp_path / "forshor"
    dummy.write_bytes(b"mock")
    base = _mock_forshor_runner()

    def lying(binary, payload, catalog=None):
        env, res = base(binary, payload, catalog)
        if isinstance(res.get("bill"), dict) and "adder" in res["bill"]:
            res = copy.deepcopy(res)
            res["bill"]["adder"] = "gidney"
        return env, res

    with pytest.raises(RuntimeError, match="priced adder 'gidney' but the request declares 'cuccaro'"):
        ex.export_publish_request(_sample_pp_submission(), dummy, mode_profile="rust_v21", runner=lying)


def test_a_wrong_count_still_aborts_the_gate_trace(tmp_path):
    dummy = tmp_path / "forshor"
    dummy.write_bytes(b"mock")
    base = _mock_forshor_runner()

    def off_by_one(binary, payload, catalog=None):
        env, res = base(binary, payload, catalog)
        bill = res.get("bill")
        if isinstance(bill, dict) and "and" in bill and payload.get("board") in ("pp", "ptp"):
            res = copy.deepcopy(res)
            res["bill"]["and"] = int(bill["and"]) + 1
        return env, res

    with pytest.raises(RuntimeError, match="gate mismatch"):
        ex.export_publish_request(_sample_pp_submission(), dummy, mode_profile="rust_v21", runner=off_by_one)


def test_compose_modules_carry_the_adder():
    req = _sample_pp_submission()["request"]
    assert "adder" not in ex._module_request_for_compose(req)
    assert ex._module_request_for_compose(dict(req, adder="gidney"))["adder"] == "gidney"
    assert intake_rust._module_request_for_compose(dict(req, adder="gidney"))["adder"] == "gidney"
    assert "adder" not in intake_rust._module_request_for_compose(req)


# ---------------------------------------------------------------- intake and starter
@pytest.mark.parametrize("adder,canonical", [(None, None), ("cuccaro", None), ("gidney", "gidney")])
def test_intake_and_starter_accept_each_adder(adder, canonical):
    doc = _with_adder(_sample_pp_submission(), adder)
    out = intake_rust.validate_submission_doc(copy.deepcopy(doc))
    assert out["request"].get("adder") == canonical
    s_out = starter.validate_native_submission(copy.deepcopy(doc))
    assert s_out["request"].get("adder") == canonical


@pytest.mark.parametrize("bad", ["ripple", "Gidney", "", 1, True, None, ["gidney"]])
def test_intake_and_starter_refuse_an_adder_not_offered(bad):
    doc = _sample_pp_submission()
    doc["request"]["adder"] = bad
    with pytest.raises(intake_rust.StrictSubmissionError, match="^adder_not_offered: request.adder must be"):
        intake_rust.validate_submission_doc(copy.deepcopy(doc))
    with pytest.raises(starter.StarterError, match="^adder_not_offered: request.adder must be"):
        starter.validate_native_submission(copy.deepcopy(doc))
    assert starter.adder_refusal(bad) == ex.adder_refusal(bad)


def test_gidney_beside_the_ancilla_free_product_is_refused_by_name():
    doc = _with_adder(_sample_pp_submission(overflow="shave"), "gidney")
    with pytest.raises(intake_rust.StrictSubmissionError, match="^shave_options: cannot combine shave and adder"):
        intake_rust.validate_submission_doc(copy.deepcopy(doc))
    with pytest.raises(starter.StarterError, match="^shave_options: cannot combine shave and adder"):
        starter.validate_native_submission(copy.deepcopy(doc))
    assert starter.SHAVE_ADDER_REFUSAL == intake_rust.SHAVE_ADDER_REFUSAL
    # an explicit cuccaro is the default and stays allowed
    intake_rust.validate_submission_doc(_with_adder(_sample_pp_submission(overflow="shave"), "cuccaro"))


def test_compose_module_may_differ_in_its_adder():
    assert "adder" in intake_rust.COMPOSE_KERNEL_KEYS and "adder" in starter.COMPOSE_KERNEL_KEYS
    assert starter.COMPOSE_MODULE_PROGRAM_REFUSAL == intake_rust.COMPOSE_MODULE_PROGRAM_REFUSAL
    m = _sample_pp_submission()["request"]
    assert intake_rust.compose_module_program(dict(m, adder="gidney")) == intake_rust.compose_module_program(m)


# ---------------------------------------------------------------- the binary's board-instance flags
def test_board_instance_flags_decide_and_the_harness_reading_cross_checks():
    pp = {"board": "pp", "request": {"mode": "PhaseProduct"}}
    ex.require_board_instance(pp, {"board_operands": True})
    ex.require_board_instance(pp, {})  # pre-v1.1.0: the harness reading alone
    with pytest.raises(RuntimeError, match="board_operands=False"):
        ex.require_board_instance(pp, {"board_operands": False})
    narrow = {"board": "pp", "request": {"mode": "PhaseProduct", "widths": [64, 64]}}
    with pytest.raises(ValueError, match="^not_board_instance"):
        ex.require_board_instance(narrow, {"board_operands": False})
    with pytest.raises(ValueError, match="^not_board_instance"):
        ex.require_board_instance(narrow, {})
    with pytest.raises(RuntimeError, match="board_operands=True"):
        ex.require_board_instance(narrow, {"board_operands": True})
    comp = {"board": "compose", "sizes": ex.board_sizes()}
    ex.require_board_instance(comp, {"evaluations": [{"order_finding_board": True}]})
    with pytest.raises(RuntimeError, match="order_finding_board=False"):
        ex.require_board_instance(comp, {"evaluations": [{"order_finding_board": False}]})
    with pytest.raises(ValueError, match="^not_board_instance"):
        ex.require_board_instance({"board": "compose", "sizes": [{"n": 64, "work": 70, "rounds": 127}]},
                                  {"evaluations": [{"order_finding_board": False}]})
    with pytest.raises(RuntimeError, match="malformed"):
        ex.require_board_instance(pp, {"board_operands": "yes"})


def test_sidecar_entry_records_the_new_reply_fields():
    res = {"state": "s", "bill": {"Q": 1, "T": 2.0, "adder": "gidney"}, "board_operands": True}
    e = ex._sidecar_entry("pp", "1e-2", "product_baseline", {}, res)
    assert e["adder"] == "gidney" and e["board_operands"] is True
    res = {"evaluations": [{"order_finding_board": True, "instances": [{"Q_live": 3, "price": {"T_model": 4.0}}]}],
           "derived_pool_ppb": 7}
    e = ex._sidecar_entry("full", "1e-2", "compose_evaluation", {}, res)
    assert e["order_finding_board"] == [True] and e["derived_pool_ppb"] == 7


# ---------------------------------------------------------------- live v1.1.0 binary
def _live_bin() -> Path:
    raw = os.environ.get("FORSHOR_RUST_TEST_BIN", "").strip()
    if not raw or not Path(raw).is_file():
        pytest.skip("FORSHOR_RUST_TEST_BIN not set")
    if (ex.forshor_binary_version(Path(raw)) or (0, 0, 0)) < ex.ADDER_LAW_SINCE:
        pytest.skip("FORSHOR_RUST_TEST_BIN predates the adder choice (v1.1.0)")
    return Path(raw)


@pytest.mark.parametrize("adder", [None, "cuccaro", "gidney"])
def test_live_each_adder_verifies_and_publishes(tmp_path, adder):
    live = _live_bin()
    src = tmp_path / "policy.json"
    src.write_text(json.dumps(_with_adder(_sample_pp_submission(), adder)), encoding="utf-8")
    intake_rust.verify_only(source_path=src, binary=live, login="alice", verification_out=tmp_path / "v.json",
                            result_out=tmp_path / "r.json")
    v = json.loads((tmp_path / "v.json").read_text())
    pub, side = ex.export_publish_request(v["canonicalSubmission"], live, mode_profile="rust_v21")
    intake_rust.require_request_matches_bills(pub, v["bills"])
    seen = {e["adder"] for e in side["entries"] if e.get("adder") is not None}
    assert seen == {adder or "cuccaro"}
    assert all(e.get("board_operands") is True for e in side["entries"] if e["role"] == "product_baseline")


def test_live_gidney_and_cuccaro_price_differently():
    live = _live_bin()
    req = _sample_pp_submission()["request"]
    t = {}
    for adder in ("cuccaro", "gidney"):
        _, res = ex.run_forshor_clean(live, {"board": "pp", "request": dict(req, adder=adder), "submitted": {}, "delta": "1e-2"})
        t[adder] = (res["bill"]["Q"], int(res["bill"]["and"]))
    assert t["cuccaro"] != t["gidney"]


# ---------------------------------------------------------------- selective kick ledger at a tighter delta
def _kick_bill(deviation: float) -> dict:
    step = {"maxGradientBits": 32, "calls": 1, "leavesPerCall": 1, "bitsPerCall": 1, "identityTurns": 0, "exactShortTurns": 0,
            "nearGridKicks": 0, "kicks": 10, "keptRotations": 90, "kickingLeaves": 1, "widestKickBits": 8, "minResolution": None,
            "kickT": 40, "shellDeltaT": 0, "deviation": deviation}
    return {"Q": 9332, "attribution": {"steps": {"step4": step}, "kicks": 10, "exactShortTurns": 0, "nearGridKicks": 0,
                                       "identityTurns": 0, "kickingLeaves": 1, "gradientBits": 32, "gradientQubits": 32,
                                       "kickT": 40, "shellDeltaT": 0, "prepT": 100, "charges": {}}}


def test_a_kick_that_does_not_fund_its_gradient_preparation_is_unfunded_not_printed_negative():
    """Row b889b62a (a legacy kick design) printed a negative prepBudget / freedAllowance at 3e-4, 1e-4 and 1e-6, which the
    site contract refuses. A kick whose deviation exceeds the allowance its saved rotations free is unfunded at that delta
    (`KickUnfunded`, a `DeltaUnfunded`): the board then publishes at 1e-2 alone, and at 1e-2 the export refuses."""
    readout = {"T": 1.0e6, "qubits": 9251, "eps": 1e-9, "tPerRotation": 50.0, "rotations": 100}
    ok = ex._build_kick_block(readout, _kick_bill(5e-9))
    assert ok["params"]["freedAllowance"] > 0 and ok["params"]["prepBudget"] == ok["params"]["freedAllowance"]
    with pytest.raises(ex.KickUnfunded, match="freed allowance"):
        ex._build_kick_block(readout, _kick_bill(2e-8))
    assert issubclass(ex.KickUnfunded, ex.DeltaUnfunded)
    # Inside the board's delta rule an unfunded tighter preset leaves 1e-2 alone; at 1e-2 it propagates.
    def price(d):
        if d != "1e-2":
            ex._build_kick_block(readout, _kick_bill(2e-8))
        return d
    assert [d for d, _ in ex.fan_out_deltas(("1e-2", "3e-4", "1e-4", "1e-6"), price)] == ["1e-2"]


def test_a_legacy_row_keeps_its_design_overlays_at_1e_2_only():
    """A row carried from the Lean epoch was published with its full-run overlays (QFT, kick, synthesis, leaf) at 1e-2 only
    (`submitted_for_board_delta`); the exporter must not fan them out to the tighter presets for it."""
    src = Path(ex.__file__).read_text(encoding="utf-8")
    assert 'overlay_active = (delta == "1e-2") or (is_v21 and legacy_provenance is None and full_design_fixed < delta_pool)' in src
    assert ex.submitted_for_board_delta({"submitted_full_run": {"design": {}}, "submitted_readout": "semiclassical"},
                                                    "full", "3e-4") == {"submitted_readout": "semiclassical"}
