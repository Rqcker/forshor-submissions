"""S3-fix of the rule-freeing integration: the verifier checks that used to be publication failures, and the scratch negation's IR agreement.

  * RN00: `intake_v2.forshor_record` prices the policy under the negation method the printed document names. The fixture
    `data/negation/scratch_print_C-X-none.json.gz` is the checked-in REAL ForShor print of the coherent reference policy
    (`leaf_prints/policy/C-X-none`) with the two fields ForShor's printer sets from the policy's `negation` option
    (`negationFields` in `PolicyMainShared.lean`: `negation` and `negate_charge`, the latter copied from the print's own
    `negate_charge_by_method["scratch"]`); the IR, bands and every other field are the real print's. A fresh REAL print was taken at S4 and is
    `data/negation/scratch_print_real_RN00.json.gz` (see the test below): it equals this fixture but for `submitted_readout`.
  * Driver pairs: `intake_v2.check_driver_composed` refuses, by the publisher's own names, the pairs beside an approximate-QFT driver that
    the publisher's pricing refuses, so none of them is met at publication. Each refusal has its control that stays accepted.

    PYTHONPATH=. python -m pytest export_v2/pytests/test_freeing_fix.py -q --runslow      (from evaluation/)
"""
import copy
import gzip
import json
from pathlib import Path

import pytest

import intake_v2
from export_v2 import engine

DATA = Path(__file__).parent / "data"


def gz(name):
    d = json.loads(gzip.decompress((DATA / (name + ".json.gz")).read_bytes()))
    return d["document"] if isinstance(d, dict) and "document" in d and "bands" not in d else d


# ============================================================================ RN00
@pytest.fixture(scope="module")
def eng():
    return engine.load()


@pytest.mark.slow
def test_a_scratch_print_agrees_with_the_policy_priced_under_its_negation(eng):
    """Production change that would fail this: pricing the policy without `negation=` (the IR's scratch price is lower, so the two never agreed)."""
    doc = gz("negation/scratch_print_C-X-none")
    assert doc["negation"] == "scratch"
    P = intake_v2.policy_from_document(eng, doc).with_widths("exact")
    record = intake_v2.forshor_record(eng, P, doc, "pin")
    assert record["verified"] and record["irPriceAgrees"] and record["bandsAgree"]


@pytest.mark.slow
def test_a_real_scratch_print_agrees_and_equals_the_derived_fixture_but_for_the_readout_key(eng):
    """S4: `data/negation/scratch_print_real_RN00.json.gz` is a REAL print (ForShor e5d27d2, `forshor_policy_submission_core --balanced`, no
    `--readout submitted`) of the coherent reference policy with `negation := .scratch`. The derived fixture above equals it field for field
    except `submitted_readout`, which the derived fixture inherits from its parent print (that print ran with `--readout submitted`)."""
    real = gz("negation/scratch_print_real_RN00")
    derived = gz("negation/scratch_print_C-X-none")
    assert real["negation"] == "scratch"
    assert {k: v for k, v in derived.items() if k != "submitted_readout"} == real
    P = intake_v2.policy_from_document(eng, real).with_widths("exact")
    record = intake_v2.forshor_record(eng, P, real, "pin")
    assert record["verified"] and record["irPriceAgrees"] and record["bandsAgree"]


@pytest.mark.slow
def test_the_plain_print_is_unchanged_and_a_disagreeing_negation_is_refused(eng):
    plain = gz("leaf_prints/policy/C-X-none")
    P = intake_v2.policy_from_document(eng, plain).with_widths("exact")
    assert intake_v2.forshor_record(eng, P, plain, "pin")["verified"]
    # a document that names a method nobody prices is refused by name, not priced as the default
    bogus = dict(plain, negation="halfQubit")
    with pytest.raises(intake_v2.Refused, match="negation method"):
        intake_v2.forshor_record(eng, P, bogus, "pin")
    # control: the scratch document is NOT the plain policy's price (the check is not vacuous)
    scratch = gz("negation/scratch_print_C-X-none")
    from site_engine import fullalg as fa            # noqa: E402 (the engine dir is on sys.path after `forshor_record`)
    assert float(fa.price_document(scratch, 2048, 0.01)["T"]) < float(fa.price_document(plain, 2048, 0.01)["T"])


# ============================================================================ driver pairs
B2 = {"schema": "forshor.primitive-selection/v1", "scope": "pp", "backend": "catalytic-b2"}
DRIVER = {"schema": "forshor.aqft-driver/v1", "work": {"choice": "directCT", "t": 85}}
ROT_LEAF = {"form": "rotations", "method": "fallback", "schema": "forshor.phase-leaf/v1"}


def design(**body):
    return {"schema": "forshor.full-run-selection/v1", "design": {"schema": "forshor.design-local/v1", **body}}


FAMILY = {"qft": {"data": {"backend": "catalytic", "target": "exact"}}}
STEP = {"phase_product": {"step1": {"backend": "catalytic", "max_error": "1e-3"}}}
METHOD = {"synthesis": {"global": "fallback"}}
EXPONENT = {"qft": {"exponent": {"backend": "catalytic", "target": "exact"}}}


@pytest.fixture(scope="module")
def measured():
    return {**copy.deepcopy(gz("aqft_reference_driver_A")), "submitted_aqft_driver": DRIVER}


@pytest.fixture(scope="module")
def coherent():
    return {**copy.deepcopy(gz("leaf_prints/policy/C-X-none")), "submitted_aqft_driver": DRIVER}


def refused(document, cls):
    with pytest.raises(intake_v2.Refused, match=cls):
        intake_v2.check_driver_composed(document)


def test_b2_beside_a_driver_and_a_design_a_step_or_a_method(measured):
    """Either primitive beside a driver is priced with QFT families, catalytic steps and synthesis methods
    (`aqft_primitive.project`, `aqft_primitive.expected_with`): the gate admits each. A method on the family a driver role
    builds is refused by the pricer (`R:aqft-synthesis`, `test_aqft_expected`)."""
    for sel in (B2, {**B2, "backend": "adaptive-b3"}):
        base = {**measured, "submitted_primitive": sel}
        intake_v2.check_driver_composed(base)
        intake_v2.check_driver_composed({**base, "submitted_full_run": design(**{"phase_product": {"step2": {"backend": "ross_selinger"}}})})
        for body in (FAMILY, STEP, METHOD):
            intake_v2.check_driver_composed({**base, "submitted_full_run": design(**body)})


def test_a_rotations_leaf_beside_a_driver_and_a_design(measured):
    """`aqft_leaf.project`: a rotations leaf beside a driver takes QFT families; a catalytic step stays refused (R:leaf-aqft)."""
    base = {**measured, "submitted_phase_leaf": ROT_LEAF}
    intake_v2.check_driver_composed(base)                                        # control: the leaf beside a driver alone is priced
    intake_v2.check_driver_composed({**base, "submitted_full_run": design(**FAMILY)})
    refused({**base, "submitted_full_run": design(**STEP)}, "R:leaf-aqft")


def test_a_driver_beside_the_coherent_readout_takes_families_a_primitive_and_a_leaf(coherent):
    """A driver beside the coherent readout is priced with the QFT families (`aqft_overlay.project`, measured=False), either
    primitive (`aqft_primitive`'s coherent projection) and a rotations leaf; a catalytic step, and a method without a leaf,
    are priced on the semiclassical readout only (R:semiclassical)."""
    intake_v2.check_driver_composed({**coherent, "submitted_full_run": design(**EXPONENT)})      # control: the base-priced pair
    intake_v2.check_driver_composed({**coherent, "submitted_full_run": design(**FAMILY)})
    intake_v2.check_driver_composed({**coherent, "submitted_full_run": design(**EXPONENT), "submitted_primitive": B2})
    intake_v2.check_driver_composed({**coherent, "submitted_full_run": design(**EXPONENT), "submitted_phase_leaf": ROT_LEAF})
    intake_v2.check_driver_composed({**coherent, "submitted_full_run": design(**METHOD), "submitted_phase_leaf": ROT_LEAF})
    refused({**coherent, "submitted_full_run": design(**METHOD)}, "R:semiclassical")
    refused({**coherent, "submitted_full_run": design(**STEP)}, "R:semiclassical")


def test_the_hybrid_driver_is_not_this_rules_business(measured):
    hybrid = {**measured, "submitted_comparator": intake_v2.COMPARATOR_LABEL, "submitted_primitive": B2,
              "submitted_full_run": design(**FAMILY)}
    intake_v2.check_driver_composed(hybrid)
