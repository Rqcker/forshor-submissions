"""A catalytic phase-product step beside the HRS-PP-hybrid, catalyticB2 and a rotation fallback.

`qft_overlay.parse_design` admits a catalytic step key, so every pricer that takes a flat design and does not price the
step itself must refuse it by name rather than drop it. These are the three: the hybrid's design check (Lean's
`Shor.OptIn.comparatorCatalyticStep`), catalyticB2 on the reference board (Lean's `Shor.OptIn.catalyticStepPrimitive`)
and the rotation fallback (Lean's `FullRunDesign.body?` has no body for a step and a rotation backend together). The
intake's hybrid binding refuses a `phase_product` body key before any of them. Every test names the production change
that would fail it.
"""
import pytest

import _hybrid_support as S  # noqa: F401  (puts evaluation/ on the path, as the other seam tests do)
import intake_v2
from export_v2 import comparator_overlay as co, fallback_overlay as fo, full_board_primitive as fbp, steps_compose as C

STEP2 = {"backend": "catalytic", "max_error": "1e-3"}
SEL = "forshor.full-run-selection/v1"
BODY = "forshor.design-local/v1"


def test_the_hybrid_design_check_refuses_a_catalytic_step():
    """Fails if `comparator_overlay.check_design` prices a hybrid design whose catalytic step it would silently drop."""
    for design in ({"step2": STEP2}, {"comparator": {"backend": "catalytic", "target": "exact"}, "step4": STEP2}):
        with pytest.raises(co.ComparatorRefused, match="R:cmp-catalytic-step"):
            co.check_design(design, "measured", None)


def test_the_hybrid_binding_refuses_a_phase_product_body():
    """Fails if the intake's hybrid binding reads a design body that carries `phase_product` beside its QFT families."""
    printed = {intake_v2.FULL_RUN_KEY: {"schema": SEL, "design": {
        "schema": BODY, "qft": {"comparator": {"backend": "catalytic", "target": "exact"}},
        "phase_product": {"step2": STEP2}}}}
    with pytest.raises(intake_v2.Refused, match="QFT families only"):
        intake_v2._hybrid_design_of(printed)


def test_the_rotation_fallback_refuses_a_catalytic_step():
    """Fails if the fallback route prices a design whose catalytic step it was never qualified with."""
    selection = {"schema": SEL, "design": {"schema": BODY, "qft": {"scratch": {"rotation_backend": "fallback"}},
                                           "phase_product": {"step2": STEP2}}}
    with pytest.raises(fo.FallbackRefused, match="R:fallback-catalytic-step"):
        fo.price_reference(None, None, selection)


@pytest.mark.slow
def test_catalytic_b2_refuses_a_catalytic_step():
    """Fails if catalyticB2 on the reference board prices a design with a catalytic step (the step's census would be
    dropped and its leaves kicked as rotations)."""
    P = S.template_policy()
    coherent = S.coherent_of("template")
    b2 = {"schema": "forshor.primitive-selection/v1", "scope": "pp", "backend": "catalytic-b2"}
    with pytest.raises(fbp.PrimitiveRefused, match="R:catalytic-step-primitive"):
        fbp.project_reference(P, coherent, b2, design={"step2": STEP2}, measured=True)


# ---------------------------------------------------------------- catalyticB2 beside a catalytic step, at verification
B2 = {"schema": "forshor.primitive-selection/v1", "scope": "pp", "backend": "catalytic-b2"}
B2_LINE = "def submittedPrimitive : Shor.PrimitiveSynthesis := .catalyticB2\n"
MEASURED = "def submittedDesign : Shor.SubmissionDesign := { readout := .semiclassical }\n"
CEILING = "⟨1, 3, by decide, by decide, by decide⟩"


def _measured():
    import gzip
    import json
    return json.loads(gzip.decompress((S.DATA / "readout_submitted_931bbf1.json.gz").read_bytes()))["document"]


def _step(step, value=STEP2):
    return {intake_v2.FULL_RUN_KEY: {"schema": SEL, "design": {"schema": BODY, "phase_product": {step: dict(value)}}}}


def test_a_primitive_beside_a_catalytic_step_is_left_to_the_steps_composition():
    """Lean's `Shor.OptIn.catalyticStepPrimitive` is discharged for every pair. Fails if the composed check refuses either
    priced primitive beside a catalytic step on the reference run, if the base check (which runs no composition) admits
    the pair, or if the pair beside the HRS-PP-hybrid or a driver is admitted."""
    b3 = {**B2, "backend": "adaptive-b3"}
    for sel in (B2, b3):
        doc = {**_measured(), "submitted_primitive": dict(sel)}
        for step in ("step1", "step2", "step4", "step5"):
            intake_v2.check_full_board_primitive_beside_composed({**doc, **_step(step)})
            with pytest.raises(intake_v2.Refused) as caught:
                intake_v2.check_full_board_primitive_beside({**doc, **_step(step)})
            assert (caught.value.stage, caught.value.reason) == ("format", intake_v2.PRIMITIVE_CATALYTIC_STEP_REFUSAL)
            with pytest.raises(intake_v2.Refused) as caught:
                intake_v2.check_full_board_primitive_beside_composed(
                    {**doc, "submitted_comparator": intake_v2.COMPARATOR_LABEL, **_step(step)})
            assert caught.value.reason == C.PRIMITIVE_STEP_HYBRID_REFUSAL
            with pytest.raises(intake_v2.Refused) as caught:
                intake_v2.check_full_board_primitive_beside_composed(
                    {**doc, "submitted_aqft_driver": {"schema": "forshor.aqft-driver/v1", "work": {"choice": "directCT", "t": 85}},
                     **_step(step)})
            assert caught.value.reason == C.PRIMITIVE_STEP_DRIVER_REFUSAL
        intake_v2.check_full_board_primitive_beside({**doc, **_step("step2", {"backend": "ross_selinger"})})
    intake_v2.check_full_board_primitive_beside({**_measured(), **_step("step2")})


def test_the_verifier_route_admits_the_pair_on_the_reference_run_and_refuses_the_rest(tmp_path, monkeypatch):
    """freeing:C3. The compiled document ForShor prints for a file that declares catalyticB2 beside a catalytic step passes the
    verifier route now (the step wins its sites, B2 owns the rest: `steps_compose.project_primitive`); the same file without the
    primitive passes as before; so does adaptiveB3 beside the step. Still refused by name through the same route: the pair beside the
    HRS-PP-hybrid. Fails if `policy_from_lean` goes back to the unmodified `check_full_board_primitive_beside`."""
    head = ("import ForShor.ShorVerification.Framework.Policy\nimport ForShor.ShorVerification.Framework.PrimitiveSynthesis\n"
            "import ForShor.ShorVerification.Framework.FullRunDesign\nnamespace PolicySubmission\n")
    design = f"def submittedFullRunDesign : Shor.FullRunDesign := {{ step2 := some (.catalytic {CEILING}) }}\n"
    source = head + MEASURED + design + B2_LINE + "def points := #[1, 2, 3]\nend PolicySubmission\n"
    compiled = {**_measured(), **_step("step2")}
    from export_v2 import engine
    for primitive in (True, False):
        doc = {**compiled, "submitted_primitive": dict(B2)} if primitive else compiled
        monkeypatch.setattr(intake_v2, "forshor_build", lambda *a, **k: json_copy(doc))
        text = source if primitive else source.replace(B2_LINE, "")
        intake_v2.policy_from_lean(engine.load(), text, tmp_path, tmp_path / "w", qualify_readout=True)
    # negative controls: the old refusal, by name, beside the hybrid and beside another primitive
    with pytest.raises(intake_v2.Refused) as caught:
        intake_v2.check_full_board_primitive_beside_composed({**_measured(), "submitted_primitive": dict(B2),
                                                              "submitted_comparator": intake_v2.COMPARATOR_LABEL, **_step("step2")})
    assert caught.value.reason.startswith("R:")
    intake_v2.check_full_board_primitive_beside_composed(
        {**_measured(), "submitted_primitive": {**B2, "backend": "adaptive-b3"}, **_step("step2")})


def json_copy(value):
    import json
    return json.loads(json.dumps(value))
