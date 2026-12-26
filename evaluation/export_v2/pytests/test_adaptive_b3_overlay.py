"""Run from evaluation/: python -m pytest export_v2/pytests/test_adaptive_b3_overlay.py -q --runslow

`adaptive_b3_overlay` prices `.adaptiveB3` the way the verifier binary charges it: the atlas's expectation over the
census, rounded UP ONCE. The module it forks refuses any census whose expectation leaves a remainder -- most of them --
and that refusal is about the arithmetic of 114001/100, not about the circuit. These checks hold the fork to three
things: it rounds once, it agrees with the frozen rule wherever that rule also prices, and it keeps the atlas's own
claim inside the run's rotation pool.
"""
from fractions import Fraction
import gzip
import json
from hashlib import sha256
from pathlib import Path
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from export_v2 import adaptive_b3_overlay as b3, engine, pricing, primitive_overlay as frozen  # noqa: E402
from export_v2.mapping import DELTA_VALUES                                                     # noqa: E402

DATA = Path(__file__).parent / "data"


@pytest.fixture(scope="module")
def receipts():
    return json.loads(gzip.decompress((DATA / "primitive_receipts_3a2b878.json.gz").read_bytes()))


def _policy(document, board):
    from intake_v2 import policy_from_document, policy_from_ptp_document

    convert = policy_from_document if board == "pp" else policy_from_ptp_document
    return convert(engine.load(), document)


# ------------------------------------------------------------------ the rounding rule (no engine)

def test_the_expectation_is_rounded_up_once_over_the_whole_census():
    assert b3.PER_SITE == Fraction(114001, 100)
    assert b3.expected_T(100) == 114001                      # a census that closes is unchanged
    assert b3.expected_T(1) == 1141                          # 1140.01 T cannot be run: one ceiling
    assert b3.expected_T(101) == 115142                      # ... and the ceiling is over the census, not per site
    assert b3.expected_T(1012907) == -(-114001 * 1012907 // 100) == 1154724110
    # Rounding per site would charge up to one T a site more; the census's own ceiling never does.
    assert b3.expected_T(1012907) < 1012907 * -(-114001 // 100)


def test_the_atlas_and_its_claim_are_the_pinned_ones():
    assert b3.ATLAS is frozen.B3_ATLAS
    assert b3.SITE_ALLOWANCE == Fraction(1, 225000000000)
    assert b3.atlas_claim(1000) == 1000 * b3.SITE_ALLOWANCE


def test_rule_fingerprint_covers_this_module_and_the_one_it_forks():
    h = sha256(Path(b3.__file__).read_bytes())
    h.update(b"\0primitive_overlay.py\0")
    h.update((Path(frozen.__file__)).read_bytes())
    assert b3.rule_fingerprint() == h.hexdigest()
    assert b3.rule_fingerprint() != frozen.rule_fingerprint()


# ------------------------------------------------------------------------------ against the engine

@pytest.mark.slow
@pytest.mark.parametrize("name, board", [("b3-pp", "pp"), ("b3-ptp", "ptp")])
def test_a_census_the_frozen_rule_refuses_is_priced_here(receipts, name, board):
    policy = _policy(receipts[name]["compiled"], board)
    view = pricing.price_views(policy, f"b3 {board}", "1e-2", [board])[board]
    selection = receipts[name]["compiled"]["submitted_primitive"]
    block = b3.project(policy, view, selection)
    sites = block["sites"]
    assert block["primitive"] == "adaptiveB3" and block["rankedTKind"] == "expectedAdaptive"
    assert block["tDeterministic"] is None and block["tExpectedAdaptive"] == block["rankedT"]
    assert block["detail"]["phaseExpectedT"] == b3.expected_T(sites)
    assert block["rankedT"] == block["arithmeticT"] + b3.expected_T(sites)
    exact = Fraction(block["detail"]["phaseExpectedTExact"])
    if exact.denominator != 1:
        # the frozen rule refuses this very census, for the remainder alone
        with pytest.raises(ValueError, match="does not close over this site census"):
            frozen.project(policy, view, selection)
        assert 0 < b3.expected_T(sites) - exact < 1


@pytest.mark.slow
@pytest.mark.parametrize("board", ["pp", "ptp"])
def test_the_probe_keeps_no_catalyst_and_its_claim_fits_the_pool(receipts, board):
    name = f"b3-{board}"
    policy = _policy(receipts[name]["compiled"], board)
    for delta_key in DELTA_VALUES:
        view = pricing.price_views(policy, f"b3 {board}", delta_key, [board])[board]
        selection = receipts[name]["compiled"]["submitted_primitive"]
        claim = b3.atlas_claim(frozen._schedule(
            engine.load(), policy if board == "pp" else policy.with_widths("exact"), view["n"])["sites"])
        pool = b3.rotation_pool(view["delta"])
        if claim > pool:
            with pytest.raises(ValueError, match="exceeds the rotation pool"):
                b3.project(policy, view, selection)
            continue
        block = b3.project(policy, view, selection)
        assert Fraction(block["detail"]["atlasClaim"]) == claim <= Fraction(block["detail"]["rotationPool"])
        assert block["detail"]["probeMeasurementsResets"] == block["sites"]
        # no resident catalyst: the board's own Q, when a published row asks for the board convention
        assert b3.project(policy, view, selection, board_q=True)["qubits"] == int(view["qubits"])


@pytest.mark.slow
def test_a_preparation_and_another_backend_are_refused(receipts):
    policy = _policy(receipts["b3-pp"]["compiled"], "pp")
    view = pricing.price_views(policy, "b3 pp", "1e-2", ["pp"])["pp"]
    selection = receipts["b3-pp"]["compiled"]["submitted_primitive"]
    with pytest.raises(ValueError, match="prepares no resident catalyst"):
        b3.project(policy, view, selection, preparation={"15/16": "T"})
    with pytest.raises(ValueError, match="prices the adaptive probe only"):
        b3.project(policy, view, dict(selection, backend="catalytic-b2"))


@pytest.mark.slow
def test_the_default_price_is_untouched(receipts):
    """The fork adds a file: a view priced with no primitive is the same object it always was."""
    policy = _policy(receipts["b3-pp"]["compiled"], "pp")
    before = pricing.price_views(policy, "b3 pp", "1e-2", ["pp"])["pp"]
    after = pricing.price_views(policy, "b3 pp", "1e-2", ["pp"],
                                primitive=receipts["b3-pp"]["compiled"]["submitted_primitive"])["pp"]
    assert "primitive" not in before
    assert {k: v for k, v in after.items() if k != "primitive"} == before
    assert after["primitive"]["pricingRule"] == b3.RULE
