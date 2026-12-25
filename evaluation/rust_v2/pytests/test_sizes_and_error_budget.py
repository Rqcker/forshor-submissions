"""Owner ruling (2026-12-24): an order-finding design is priced at the board's sizes, and its error ledger stays strictly below delta / 2.

1. `sizes` is omitted (the board's instance) or exactly `[{"n": 2048, "work": 2347, "rounds": 4095}]`; anything else is
   `sizes_not_board`, in the intake, the starter pack and the exporter.
2. The rotation pool and every fixed reservation share delta / 2 (the synthesis pool of every route, SUBMISSION_FORMAT
   section 1, `export_v2/pytests/test_synthesis_error_budget.py`): an omitted `pool_ppb` is delta / 2 less the reservations less
   1 ppb; a declared pool whose ledger reaches delta / 2, or reservations that alone reach it, are `error_budget_exceeded`; ForShor-Rust's
   own `combined_ceiling_ppb` is checked after pricing, and a fanned-out delta it does not fit is not priced.
3. A PhaseTripleProduct tree is `ptp_tree_refused` up front (ForShor-Rust prices trees on PhaseProduct only).
"""
from __future__ import annotations

import copy
import json
from pathlib import Path
import sys
from typing import Any, Dict

import pytest

REPO_ROOT = Path(__file__).resolve().parents[3]
for _p in (str(REPO_ROOT / "evaluation"), str(REPO_ROOT / "evaluation" / "rust_v2"), str(REPO_ROOT / "evaluation" / "starter" / "pack")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import export_site_v2  # noqa: E402
import intake_rust  # noqa: E402
import starter  # noqa: E402

TEMPLATES = REPO_ROOT / "evaluation" / "starter" / "pack" / "templates"
BOARD = [{"n": 2048, "work": 2347, "rounds": 4095}]


def _template(name: str) -> Dict[str, Any]:
    return json.loads((TEMPLATES / name).read_text(encoding="utf-8"))


def _compose(**over: Any) -> Dict[str, Any]:
    doc = _template("compose_extended_submission.json")
    doc.update(over)
    return doc


@pytest.mark.parametrize("sizes", [
    [{"n": 1024, "work": 1323, "rounds": 2047}],
    [{"n": 2048, "work": 2060, "rounds": 4095}],
    [{"n": 2048, "work": 2347}],
    BOARD + BOARD,
])
def test_sizes_other_than_the_board_are_refused(sizes):
    for validate, err in ((intake_rust.validate_submission_doc, intake_rust.StrictSubmissionError),
                          (lambda d: starter.build_cli_payload(starter.validate_native_submission(d)), starter.StarterError)):
        with pytest.raises(err, match="^sizes_not_board: "):
            validate(_compose(sizes=sizes))
    with pytest.raises(ValueError, match="^sizes_not_board: "):
        export_site_v2._build_compose_cli_request({**_compose(), "sizes": sizes}, "1e-2")


def test_board_sizes_and_omitted_sizes_price_the_same_instance():
    with_sizes = intake_rust.validate_submission_doc(_compose(sizes=copy.deepcopy(BOARD)))
    without = intake_rust.validate_submission_doc({k: v for k, v in _compose().items() if k != "sizes"})
    for c in (with_sizes, without):
        assert intake_rust._build_cli_request(c, "full", "1e-2", is_shave=False)["sizes"] == BOARD
    assert export_site_v2.board_sizes() == BOARD


def test_an_omitted_pool_is_half_delta_less_the_reservations_less_one():
    c = intake_rust.validate_submission_doc(_compose())
    reserved = 400  # the template's 4e-7 Fourier reservation
    for delta, cap in (("1e-2", 5_000_000), ("3e-4", 150_000), ("1e-4", 50_000), ("1e-6", 500)):
        cli = intake_rust._build_cli_request(c, "full", delta, is_shave=False)
        assert cli["pool_ppb"] == cap - reserved - 1
        assert export_site_v2._build_compose_cli_request(_compose(), delta)["pool_ppb"] == cap - reserved - 1
    assert starter.build_cli_payload(starter.validate_native_submission(_compose()))["pool_ppb"] == 5_000_000 - reserved - 1


def _with_fourier(max_error: str, **over: Any) -> Dict[str, Any]:
    doc = _compose(**over)
    doc["fourier"] = {"data": {"backend": "catalytic", "target": "approximate", "max_error": max_error}}
    return doc


@pytest.mark.parametrize("doc,needle", [
    (_with_fourier("9e-1"), "fixed error reservations alone total 900000000 ppb"),         # 0.9 on one family
    (_with_fourier("536897e-8"), "fixed error reservations alone total 5368970 ppb"),     # #451's three families
    (_with_fourier("2e-3", pool_ppb=3_500_000), "totals 5500000 ppb (rotation pool_ppb 3500000 + fixed reservations 2000000)"),
    # Strictly below: a ledger of exactly delta / 2 is refused.
    (_with_fourier("2e-3", pool_ppb=3_000_000), "totals 5000000 ppb (rotation pool_ppb 3000000 + fixed reservations 2000000)"),
])
def test_a_ledger_over_half_delta_is_refused_at_intake(doc, needle):
    c = intake_rust.validate_submission_doc(doc)
    with pytest.raises(intake_rust.StrictSubmissionError, match="^error_budget_exceeded: ") as err:
        intake_rust._deltas_for_intake_board(c, "full")
    assert needle in str(err.value) and "delta / 2 = 5000000 ppb" in str(err.value)
    with pytest.raises(starter.StarterError, match="^error_budget_exceeded: "):
        starter.build_cli_payload(starter.validate_native_submission(doc))
    with pytest.raises(ValueError, match="^error_budget_exceeded: "):
        export_site_v2._deltas_for_rust_v1(doc, "full")


def test_a_declared_pool_that_fits_is_kept_and_tighter_deltas_get_the_rest():
    c = intake_rust.validate_submission_doc(_with_fourier("2e-3", pool_ppb=2_990_000))
    assert intake_rust._deltas_for_intake_board(c, "full") == ("1e-2",)  # 2e-3 alone exceeds 3e-4 / 2
    assert intake_rust._build_cli_request(c, "full", "1e-2", is_shave=False)["pool_ppb"] == 2_990_000


def _runner(extra_ppb: int, seen: list):
    """A ForShor-Rust stand-in whose combined ceiling is the pool + the template's reservation + `extra_ppb` (driver cuts)."""
    def run(_binary: Path, payload: Dict[str, Any], _catalog=None):
        seen.append(payload["pool_ppb"])
        res = {"ok": True, "board": "compose", "state": "composition_evaluation", "edition": "e" * 64,
               "input_sha256": "0" * 64,
               "evaluations": [{"instances": [{
                   "Q_live": 6000, "Q": 7000, "charges": {"base_T": "1000000", "rotations": "50000"},
                   "price": {"T_model": 1.5e12, "kind": "model_only", "aggregation": "deterministic_model"},
                   "error": {"combined_ceiling_ppb": payload["pool_ppb"] + 400 + extra_ppb}}]}],
               "circuit_ir": _sample_ir()}
        env = {"schema": "forshor.envelope/v2", "ok": True, "board": "compose", "status": "accepted", "c_post": "UNPRICED",
               "assurance_grade": "S5", "cost_basis": "FIT", "edition": "e" * 64, "input_sha256": "0" * 64, "result": res}
        return env, res
    return run


def _sample_ir():
    from test_rust_v2 import _sample_circuit_ir  # noqa: PLC0415
    return _sample_circuit_ir(engine_id="forshor_rust_compose")


def test_charges_beyond_the_declared_values_come_out_of_an_omitted_pool(tmp_path):
    seen: list = []
    src = TEMPLATES / "compose_extended_submission.json"
    out = intake_rust.verify_only(source_path=src, binary=tmp_path / "forshor", login="alice",
                                  verification_out=tmp_path / "v.json", result_out=tmp_path / "r.json",
                                  runner=_runner(100, seen))
    assert out["verified"] is True
    # Each delta is priced once at delta / 2 - 400 - 1, then again with the 100 ppb the binary charges beyond it, so the
    # ceiling is delta / 2 - 1.
    assert seen == [4_999_599, 4_999_499, 149_599, 149_499, 49_599, 49_499, 99]
    bills = json.loads((tmp_path / "v.json").read_text())["bills"]
    assert sorted(bills) == ["full/1e-2", "full/1e-4", "full/3e-4"]  # 1e-6: no pool left after 500 ppb of charges


@pytest.mark.parametrize("pool", [4_999_599, 4_999_500])  # ceilings 5,000,099 and exactly 5,000,000
def test_a_declared_pool_whose_binary_ceiling_reaches_half_delta_is_refused(tmp_path, pool):
    src = tmp_path / "policy.json"
    src.write_text(json.dumps(_compose(pool_ppb=pool)), encoding="utf-8")
    with pytest.raises(intake_rust.StrictSubmissionError, match="^error_budget_exceeded: ForShor-Rust's combined error ceiling"):
        intake_rust.verify_only(source_path=src, binary=tmp_path / "forshor", login="alice",
                                verification_out=tmp_path / "v.json", result_out=tmp_path / "r.json", runner=_runner(100, []))


def test_a_declared_pool_whose_binary_ceiling_is_one_below_half_delta_is_accepted(tmp_path):
    src = tmp_path / "policy.json"
    src.write_text(json.dumps(_compose(pool_ppb=4_999_499)), encoding="utf-8")  # ceiling 4,999,999
    out = intake_rust.verify_only(source_path=src, binary=tmp_path / "forshor", login="alice",
                                  verification_out=tmp_path / "v.json", result_out=tmp_path / "r.json", runner=_runner(100, []))
    assert out["verified"] is True


def test_a_phase_triple_product_tree_is_refused_up_front():
    doc = _template("ptp_submission.json")
    k = doc["request"]["bands"][0]["k"]
    doc["request"]["tree"] = [2, 0, 3 * k - 2] + [1] * (3 * k - 2)
    with pytest.raises(intake_rust.StrictSubmissionError, match="^ptp_tree_refused: "):
        intake_rust.validate_submission_doc(doc)


def test_a_composed_design_whose_fanned_out_deltas_do_not_all_fit_publishes_at_1e_2_alone(tmp_path):
    """A board prices all four deltas or only 1e-2 (results-v2 `parsePublishRequest`); 1e-6 does not fit here."""
    doc = json.loads((TEMPLATES / "compose_extended_submission.json").read_text(encoding="utf-8"))
    binary = tmp_path / "forshor"
    binary.write_bytes(b"mock-binary")
    from test_rust_v2 import _mock_forshor_runner  # noqa: PLC0415
    compose, other = _runner(100, []), _mock_forshor_runner(include_circuit_ir=True)

    def run(b: Path, payload: Dict[str, Any], catalog=None):
        return (compose if "pool_ppb" in payload else other)(b, payload, catalog)

    pub, sidecar = export_site_v2.export_publish_request(doc, binary, mode_profile="rust_v21", runner=run)
    assert sorted({p["delta"] for p in pub["priced"]}) == ["1e-2"]
    assert all(e.get("delta") in (None, "1e-2") for e in sidecar.get("entries", []))


def test_a_composed_designs_plain_product_request_carries_no_module_leaf_options():
    """`leaf_method` (and the cma options) on the default module are priced in the order-finding run, not by the plain product."""
    doc = _compose()
    default = doc["use"]["default"]
    doc["modules"][default] = {**doc["modules"][default], "leaf_method": "signed"}
    product = export_site_v2._compose_product_module(doc)
    assert product is not None and "leaf_method" not in product
    assert doc["modules"][default]["leaf_method"] == "signed"
    assert {k: v for k, v in doc["modules"][default].items() if k != "leaf_method"} == product
