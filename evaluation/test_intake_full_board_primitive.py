"""The intake admits `submittedPrimitive := .catalyticB2` on the readout route (the full board's) and binds it for
`export_v2.full_board_primitive`, `.adaptiveB3` by `export_v2.full_board_b3`; every other route
keeps the standing primitive refusals byte-identical. No Lean runs: the compiled selector is
written exactly as ForShor prints it (`PrimitiveSynthesis.attest .catalyticB2 .pp`). Each test names the production
change that would fail it.

    python -m pytest test_intake_full_board_primitive.py -q      (from evaluation/)
"""
import copy
import gzip
import json
from pathlib import Path
import sys
import types

import pytest

EVAL = Path(__file__).resolve().parent
sys.path.insert(0, str(EVAL))
sys.path.insert(0, str(EVAL.parent))
sys.path.insert(0, str(EVAL / "starter" / "pack" / "harness"))
import intake_v2  # noqa: E402

B2_LINE = "def submittedPrimitive : Shor.PrimitiveSynthesis := .catalyticB2"
B3_LINE = "def submittedPrimitive : Shor.PrimitiveSynthesis := .adaptiveB3"
MEASURED = ("def submittedDesign : Shor.SubmissionDesign := { readout := .semiclassical }\n")
B2 = {"schema": "forshor.primitive-selection/v1", "scope": "pp", "backend": "catalytic-b2"}
B3 = dict(B2, backend="adaptive-b3")


def source(*body):
    return ("import ForShor.ShorVerification.Framework.Policy\nimport ForShor.ShorVerification.Framework.PrimitiveSynthesis\n"
            "namespace PolicySubmission\n" + "".join(b + "\n" for b in body) + "def points := #[1, 2, 3]\n"
            "end PolicySubmission\n")


@pytest.fixture(scope="module")
def measured_doc():
    data = EVAL / "export_v2" / "pytests" / "data" / "readout_submitted_931bbf1.json.gz"
    return json.loads(gzip.decompress(data.read_bytes()))["document"]


# ---- the recogniser

def test_the_shipped_b2_form_is_recognised_and_nothing_else():
    # Fails if another spelling of the selector is admitted to the full board, or the shipped one is not.
    assert intake_v2.full_board_primitive_declared(source(MEASURED, B2_LINE)) == "catalyticB2"
    assert not intake_v2.full_board_primitive_declared(source(MEASURED))
    assert not intake_v2.full_board_primitive_declared(
        source(MEASURED, "def submittedPrimitive : Shor.PrimitiveSynthesis := .rossSelinger"))
    for other in ("private " + B2_LINE, "  " + B2_LINE, B2_LINE + " -- x\ndef y := submittedPrimitive",
                  "def submittedPrimitive : Shor.PrimitiveSynthesis :=\n  .catalyticB2"):
        assert not intake_v2.full_board_primitive_declared(source(MEASURED, other)), other
    outside = source(MEASURED).replace("end PolicySubmission\n", "end PolicySubmission\n" + B2_LINE + "\n")
    assert not intake_v2.full_board_primitive_declared(outside)


def test_adaptive_b3_on_a_reference_full_run_is_built_and_bound(measured_doc, tmp_path, monkeypatch):
    # B3 is a full-board declaration like B2 (the recogniser names it), and the reference run is a route that prices it
    # (`export_v2.full_board_b3`): the source is built and its compiled selector bound, as B2's is. Fails if the route
    # refuses it before the build, or binds it to another rule than its own.
    from export_v2 import full_board_b3 as fb3
    assert intake_v2.full_board_primitive_declared(source(MEASURED, B3_LINE)) == "adaptiveB3"
    assert not hasattr(intake_v2, "FULL_BOARD_B3_UNDERIVED")
    doc = {**copy.deepcopy(measured_doc), "submitted_primitive": dict(B3)}
    monkeypatch.setattr(intake_v2, "forshor_build", lambda *a, **k: copy.deepcopy(doc))
    _policy, printed = intake_v2.policy_from_lean(_eng(), source(MEASURED, B3_LINE), Path("/nonexistent"), tmp_path,
                                                  qualify_readout=True)
    assert printed["submitted_primitive"] == B3
    bound = intake_v2.bind_full_board_primitive(printed, source(MEASURED, B3_LINE))
    assert (bound["primitive"], bound["pricingRule"], bound["ruleSha256"]) == ("adaptiveB3", fb3.RULE,
                                                                                fb3.rule_fingerprint())
    # a compiled selector that is not the declared primitive's is still a binding mismatch
    with pytest.raises(intake_v2.Refused, match="does not match the submitted Lean file"):
        intake_v2.check_full_board_primitive_binding({"submitted_primitive": dict(B3)}, "catalyticB2")


# ---- the routes

def test_b2_on_the_readout_route_is_built_and_bound(measured_doc, tmp_path, monkeypatch):
    # Fails if the readout route refuses the shipped B2 form, or lets a doc whose selector differs through.
    doc = {**copy.deepcopy(measured_doc), "submitted_primitive": dict(B2)}
    monkeypatch.setattr(intake_v2, "forshor_build", lambda *a, **k: copy.deepcopy(doc))
    policy, printed = intake_v2.policy_from_lean(_eng(), source(MEASURED, B2_LINE),
                                                 Path("/nonexistent"), tmp_path, qualify_readout=True)
    assert printed["submitted_primitive"] == B2
    bad = {**copy.deepcopy(measured_doc), "submitted_primitive": dict(B2, backend="adaptive-b3")}
    monkeypatch.setattr(intake_v2, "forshor_build", lambda *a, **k: copy.deepcopy(bad))
    with pytest.raises(intake_v2.Refused, match="does not match the submitted Lean file"):
        intake_v2.policy_from_lean(_eng(), source(MEASURED, B2_LINE), Path("/nonexistent"), tmp_path, qualify_readout=True)
    none = copy.deepcopy(measured_doc)
    monkeypatch.setattr(intake_v2, "forshor_build", lambda *a, **k: copy.deepcopy(none))
    with pytest.raises(intake_v2.Refused, match=intake_v2.FULL_BOARD_PRIMITIVE_MISMATCH):
        intake_v2.policy_from_lean(_eng(), source(MEASURED, B2_LINE), Path("/nonexistent"), tmp_path, qualify_readout=True)


def test_every_other_route_keeps_the_standing_refusal(tmp_path, monkeypatch):
    # Fails if catalyticB2 on the full board widened the ordinary route: B2 there is still refused before any build, with the old message.
    monkeypatch.setattr(intake_v2, "forshor_build", lambda *a, **k: pytest.fail("built a refused source"))
    with pytest.raises(intake_v2.Refused, match=f"^format: {intake_v2.PRIMITIVE_SOURCE_REFUSAL}: line 4"):
        intake_v2.policy_from_lean(None, source(B2_LINE), Path("/nonexistent"), tmp_path)
    with pytest.raises(intake_v2.Refused, match=f"^format: {intake_v2.PRIMITIVE_SOURCE_REFUSAL}: line 4"):
        intake_v2.policy_from_lean(None, source(B3_LINE), Path("/nonexistent"), tmp_path)


def test_an_unshipped_b2_spelling_on_the_readout_route_keeps_the_old_refusal(tmp_path, monkeypatch):
    monkeypatch.setattr(intake_v2, "forshor_build", lambda *a, **k: pytest.fail("built a refused source"))
    with pytest.raises(intake_v2.Refused, match=f"^format: {intake_v2.PRIMITIVE_SOURCE_REFUSAL}"):
        intake_v2.policy_from_lean(None, source(MEASURED, "private " + B2_LINE), Path("/nonexistent"), tmp_path,
                                   qualify_readout=True)


def test_the_verifier_route_records_the_bound_primitive_and_strips_it_for_the_other_bindings(measured_doc, tmp_path,
                                                                                              monkeypatch):
    # Fails if the receipt does not carry the full-board evidence, or the comparator or readout binding sees the
    # primitive key.
    import export_v2.evidence
    from export_v2 import full_board_primitive as fbp
    eng = _eng()
    doc = {**copy.deepcopy(measured_doc), "submitted_primitive": dict(B2), "submitted_comparator": "HRS-PP-hybrid"}
    monkeypatch.setattr(intake_v2, "policy_from_lean",
                        lambda e, text, tree, wd, **kw: (intake_v2.policy_from_document(eng, measured_doc).to_json(), doc))
    monkeypatch.setattr(intake_v2, "bind_compiled_readout", lambda *a, **k: {"stub": True}, raising=False)
    import export_v2.readout_overlay as ro
    monkeypatch.setattr(ro, "bind_compiled_readout", lambda P, printed, **k: {"primitiveSeen": "submitted_primitive" in printed})
    monkeypatch.setattr(intake_v2, "bind_comparator", lambda P, printed, src: types.SimpleNamespace(
        evidence={"verdict": "A0", "primitiveSeen": "submitted_primitive" in printed}))
    # The stand-in binding has no census to price: the 1e-2 pool check is tested on real bindings (test_hybrid_publication).
    monkeypatch.setattr(intake_v2, "check_hybrid_pool", lambda *a: None)
    monkeypatch.setattr(export_v2.evidence, "stomirror_from_envelope", lambda *a: ({"ok": True}, None))
    # The verifier route makes the PhaseProduct row's preparation words (the synthesiser, stood in for here).
    monkeypatch.setattr(intake_v2, "b2_preparation_result", lambda P: {"stub": "words"})
    text = source(MEASURED, B2_LINE)
    out = intake_v2.verify_submission(None, lean_policy=text, login="t", tree=tmp_path, workdir=tmp_path / "w",
                                      forshor_tree=tmp_path, qualify_readout=True,
                                      run_mirror_fn=lambda *a, **k: {"record": {}}, log=lambda s: None)
    q = out["localFullBoardPrimitiveQualification"]
    assert q["primitive"] == "catalyticB2" and q["board"] == "full" and q["selection"] == B2
    assert q["pricingRule"] == fbp.RULE and q["ruleSha256"] == fbp.rule_fingerprint()
    assert out["localComparatorQualification"]["evidence"] == {"verdict": "A0", "primitiveSeen": False}
    # The readout evidence binds the document the publisher re-binds it on (without the primitive's key).
    assert out["localReadoutQualification"]["evidence"] == {"primitiveSeen": False}
    assert out["localFullBoardPrimitivePreparation"] == {"stub": "words"}


def test_a_full_board_primitive_receipt_is_not_published(measured_doc, tmp_path):
    # Fails if a primitive-bearing receipt reaches publication: the site's row and panel contract has no primitive field.
    v = {"printed": {**measured_doc, "submitted_primitive": dict(B2)}, "localFullBoardPrimitiveQualification": {}}
    with pytest.raises(intake_v2.Refused) as caught:
        intake_v2.publish_verification(v, login="t", pull=1, url="http://x", token="t", workdir=tmp_path,
                                       qualified_in_run=True)
    assert caught.value.stage == "format" and "primitive" in caught.value.reason


def _eng():
    from export_v2 import engine
    return engine.load()


# ---- a full-board primitive beside a driver (Lean's aqftExclusive, discharged for every pair); a global synthesis method beside it is
# priced (Lean's primitiveGlobalSynthesis, lifted at the source gate, the intake and the pricing together)

def _full_run(**body):
    return {"schema": "forshor.full-run-selection/v1", "design": {"schema": "forshor.design-local/v1", **body}}


def test_b2_beside_a_driver_is_refused_by_name_and_beside_a_global_method_admitted(measured_doc):
    # Fails if a compiled export naming catalyticB2 and a driver (on either multiplication) is admitted, or if a global,
    # family or step method beside B2 (priced by the composition, the global one on the rotations B2 does not kick) is
    # refused.
    doc = {**copy.deepcopy(measured_doc), "submitted_primitive": dict(B2)}
    intake_v2.check_full_board_primitive_beside(doc)
    driver = {"schema": "forshor.aqft-driver/v1", "work": {"choice": "directCT", "t": 85}}
    # freeing:C5 begin -- either priced primitive beside the driver on the reference multiplication is priced
    # (`export_v2.aqft_primitive`, `export_v2.full_board_b3.project_aqft`); Lean's aqftExclusive is discharged for every pair.
    # A selector naming neither primitive is the control that keeps `R:exclusive`.
    intake_v2.check_full_board_primitive_beside({**doc, "submitted_aqft_driver": driver})
    intake_v2.check_full_board_primitive_beside({**doc, "submitted_primitive": dict(B3), "submitted_aqft_driver": driver})
    with pytest.raises(intake_v2.Refused, match="R:exclusive") as caught:
        intake_v2.check_full_board_primitive_beside({**doc, "submitted_primitive": {**B2, "backend": "kitaev"},
                                                     "submitted_aqft_driver": driver})
    assert caught.value.reason == intake_v2.PRIMITIVE_AQFT_REFUSAL
    # freeing:C5 end
    # freeing:C1 -- beside the hybrid the driver is its cuts, carved from the pool once: admitted
    intake_v2.check_full_board_primitive_beside({**doc, "submitted_comparator": intake_v2.COMPARATOR_LABEL,
                                                 "submitted_aqft_driver": driver})
    for method in ("fallback", "mixed_fallback", "direct"):
        intake_v2.check_full_board_primitive_beside({**doc, "submitted_full_run": _full_run(synthesis={"global": method})})
    intake_v2.check_full_board_primitive_beside({**doc, "submitted_full_run": _full_run(synthesis={"global": "ross_selinger"})})
    intake_v2.check_full_board_primitive_beside(
        {**doc, "submitted_full_run": _full_run(qft={"data": {"rotation_backend": "fallback"}})})
    # without the primitive the same documents are not this rule's business
    intake_v2.check_full_board_primitive_beside({**measured_doc, "submitted_full_run": _full_run(synthesis={"global": "fallback"})})


def test_the_source_gate_refuses_the_same_pairs_by_name():
    # Fails if the pre-build gate admits catalyticB2 beside a driver, or refuses it beside a global synthesis method.
    from scripts.ci import policy_source as ps
    head = ("import ForShor.ShorVerification.Framework.ToomCookTable\nimport ForShor.ShorVerification.Framework.Policy\n"
            "import ForShor.ShorVerification.Submission.Decide\nimport ForShor.ShorVerification.Framework.PrimitiveSynthesis\n")
    full = "import ForShor.ShorVerification.Framework.FullRunDesign\n"
    design = "def submittedFullRunDesign : Shor.FullRunDesign :=\n  { synthesis := some .fallback }\n"
    src = f"{head}{full}namespace PolicySubmission\n{MEASURED}{design}{B2_LINE}\nend PolicySubmission\n"
    ps.validate(src)
    ps.validate(src.replace(B2_LINE + "\n", ""))
    ps.validate(src.replace("synthesis := some .fallback", "dataRotations := some .fallback"))
    driver = "def submittedAqftDriver : Shor.AqftDriver := { work := .directCT 85 }\n"
    aqft_src = (f"{head}import ForShor.ShorVerification.Framework.AqftDriver\nnamespace PolicySubmission\n{MEASURED}{driver}"
                f"{B2_LINE}\nend PolicySubmission\n")
    # freeing:C5 -- catalyticB2 beside a driver is priced (`export_v2.aqft_primitive`): admitted by the gate. adaptiveB3 beside a driver
    # beside a driver is admitted too (the test above); the gate does not refuse either.
    ps.validate(aqft_src)
    ps.validate(aqft_src.replace(B2_LINE + "\n", ""))
