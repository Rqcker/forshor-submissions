"""Lane B's build 20 (lanes/lean/HANDOVER_B20.md; patch over DL19 7b07dd5fb): the J5 + approximate-QFT driver cells, printed
by the shipped print path (`ShaveMenuPilot.main` of lanes/B/dl20/chk/P20.lean on wb-frozen-DL19, no build), through the
real route: the policy cells via `policy_from_lean` (the build stood in for by the printed document) and `shave_document`;
the tree cells via the gate and `tree_route.verify.shave_tree_priced`. Predictions locked first
(build_scope/m6/b20/PREDICTIONS.md).

- m1: `Hybrid.J5Aqft.j5AqftR_runPeak2048` is a named run bound; the price reads "Lean-certified upper bound: Q <= X" only on
  its exact coverage (`shave_aqft_driver.bound_covers`): the policy board's plain J5 + driver, no kick, band or hybrid, no
  measured synthesis, the label naming the bound at the priced Q.
- M1 group 3: a synthesis-only design beside the driver (the driver block as the synthesis base).
- M1 group 2: the tree's J5 + driver, derived (no tree twin of P-AF21).
- Not here: kick + driver (Bpy's mixed run: `test_shave_t20jk.py` prices T-20jk), band + driver (open; T-20jb refused by name)."""
import copy
import gzip
import json
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parents[2]))
DATA = HERE / "data" / "shave" / "b20"
from test_primitive_gate import template  # noqa: E402,F401  (fixture)

RUN = "Hybrid.J5Aqft.j5AqftR_runPeak2048"
IMPORTS = ("import ForShor.ShorVerification.Framework.OverflowMode\n"
           "import ForShor.ShorVerification.Framework.AqftDriver\n")
FULL_IMPORT = "import ForShor.ShorVerification.Framework.FullRunDesign\n"
MEASURED = "def submittedDesign : Shor.SubmissionDesign := { readout := .semiclassical }"
SHAVE = "def submittedOverflow : Shor.OverflowMode := .shave"
#: cell: (driver, synthesis or None, readout, Q, status, certificate)
POLICY = {
    "PP-20jd": ("dataCarry := .arithmeticCT 45", "direct", "semiclassical", 8799, "lean-certified-upper-bound",
                "Hybrid.J5Aqft.j5AqftR_measured"),
    "PP-20jf": ("dataCarry := .arithmeticCT 45", "mixedFallback", "semiclassical", 8799, "derived",
                "Hybrid.J5Aqft.j5AqftR_measured"),
    "PP-19j": ("work := .directCT 40, dataCarry := .directCT 40, scratch := .directCT 40", None, "coherent", 12893,
               "lean-certified-upper-bound", "Hybrid.J5Aqft.j5AqftR_coherent"),
    "PP-19jm": ("scratch := .directCT 40", None, "semiclassical", 8799, "lean-certified-upper-bound",
                "Hybrid.J5Aqft.j5AqftR_measured"),
}


def _doc(cell):
    return json.loads(gzip.decompress((DATA / f"{cell}.json.gz").read_bytes()))


def _policy_source(template, driver, synthesis, readout):
    first = template.index("import ")
    text = template[:first] + IMPORTS + (FULL_IMPORT if synthesis else "") + template[first:]
    decl = ([MEASURED] if readout == "semiclassical" else []) + [
        f"def submittedAqftDriver : Shor.AqftDriver := {{ {driver} }}", SHAVE]
    if synthesis:
        decl.append(f"def submittedFullRunDesign : Shor.FullRunDesign := {{ synthesis := some .{synthesis} }}")
    end = "end PolicySubmission"
    return text.replace(end, "\n".join(decl) + f"\n\n{end}")


def _price_policy(eng, provider, printed, readout):
    from export_v2 import fallback_overlay, mapping, pricing, request
    kw = {"aqft": request.aqft_of(printed), **({"measured": True} if readout == "semiclassical" else {})}
    if printed.get("submitted_full_run"):
        base, methods = fallback_overlay.split_rotations(printed["submitted_full_run"])
        if base:
            kw["design"] = request._shave_design_of(base)
        if methods:
            kw["fallback"] = methods
    v = pricing.price_views(provider, "x", "1e-2", ["full"], **kw)["full"]
    row = mapping.ranked_price_of(provider.panel(v, board="full", epoch="e", row_id="r" * 44, delta="1e-2",
                                                 verification={})["fullRun"])
    return v, row


@pytest.mark.slow
@pytest.mark.parametrize("cell", sorted(POLICY))
def test_a_b20_policy_driver_print_binds_through_the_intake(cell, template, tmp_path, monkeypatch):
    import intake_v2
    from export_v2 import engine
    from scripts.ci import policy_source
    driver, synthesis, readout, q, status, cert = POLICY[cell]
    doc = _doc(cell)
    for name, module in list(sys.modules.items()):
        if name.endswith("policy_source") and hasattr(module, "shave_boards"):
            monkeypatch.setattr(module, "shave_boards", lambda: frozenset({"pp", "full"}))
            monkeypatch.setattr(module, "plain_shave_only", lambda: False)  # exercise the wider research menu
    monkeypatch.setattr(intake_v2, "forshor_build", lambda *a, **k: copy.deepcopy(doc))
    source = _policy_source(template, driver, synthesis, readout)
    policy_source.validate(source)
    eng = engine.load()
    _policy, printed = intake_v2.policy_from_lean(eng, source, tmp_path, tmp_path / "w", qualify_readout=True)
    provider = intake_v2.shave_document(eng, printed, "pp", source)
    v, row = _price_policy(eng, provider, printed, readout)
    assert (row["qubits"], v["shave"]["qubitsStatus"], v["shave"]["certificate"]) == (q, status, cert)
    assert v["full"]["afAqft"]["peakTheorem"] == RUN
    if status == "lean-certified-upper-bound":
        assert v["shave"]["qubitsBound"] == {"Q": q, "theorem": RUN,
                                             "label": f"Lean-certified upper bound: Q \u2264 {q:,} ({RUN})"}
    else:
        assert "qubitsBound" not in v["shave"]
    if synthesis:
        assert v["shave"]["tKind"] == "expected" and v["full"]["synthesis"]


@pytest.mark.slow
def test_the_run_bound_is_granted_on_its_exact_coverage_only():
    import intake_v2
    from export_v2 import engine
    eng = engine.load()
    doc = _doc("PP-19jm")
    # a label naming the bound at another figure: priced, but the bound is not granted (nor the plain certified reading)
    bad = copy.deepcopy(doc)
    bad["qubit_label"]["lean_qubits_status"] = "derived (not Lean-certified): edited"
    v, _row = _price_policy(eng, intake_v2.shave_document(eng, copy.deepcopy(bad), "pp"), bad, "semiclassical")
    assert v["shave"]["qubitsStatus"] == "derived" and "qubitsBound" not in v["shave"]
    # a label naming another theorem at J5's figure: a DL18 j5AqftR_peakA print stays derived (m1)
    old = copy.deepcopy(doc)
    old["qubit_label"]["theorem"] = "Hybrid.J5Aqft.j5AqftR_peakA"
    v, _row = _price_policy(eng, intake_v2.shave_document(eng, copy.deepcopy(old), "pp"), old, "semiclassical")
    assert v["shave"]["qubitsStatus"] == "derived" and "qubitsBound" not in v["shave"]


TREE_HEAD = ("import ForShor.ShorVerification.Framework.ToomCookTable\nimport ForShor.ShorVerification.Framework.Policy\n"
             "import ForShor.ShorVerification.Submission.Decide\nimport ForShor.ShorVerification.Framework.OverflowMode\n")
RSA = "⟨.rossSelinger, .approximate ⟨25, 5, by decide, by decide, by decide⟩⟩"


def _tree_source(body):
    imports = "".join(f"import ForShor.ShorVerification.Framework.{m}\n" for m, token in (
        ("AqftDriver", "submittedAqftDriver"), ("FullRunDesign", "submittedFullRunDesign"),
        ("PrimitiveSynthesis", "submittedPrimitive")) if token in body)
    return (TREE_HEAD + imports + "namespace TreePolicySubmission\n\nopen Shor Operations\n\n" + body + SHAVE + "\n"
            + "def policy : ShorTreeSubmission := Shor.ShorTreeSubmission.leaf\nend TreePolicySubmission\n")


#: the tree cells' declarations (P20.lean `t20j*Cell`)
TREE_SRC = {
    "T-20j": "def submittedAqftDriver : Shor.AqftDriver := { dataCarry := .arithmeticCT 45 }\n",
    "T-20jm": (MEASURED + "\ndef submittedFullRunDesign : Shor.FullRunDesign := { synthesis := some .mixedFallback }\n"
               "def submittedAqftDriver : Shor.AqftDriver := { work := .directCT 45 }\n"),
    "T-20jb": (MEASURED + f"\ndef submittedFullRunDesign : Shor.FullRunDesign := {{ scratch := some {RSA} }}\n"
               "def submittedAqftDriver : Shor.AqftDriver := { work := .directCT 40 }\n"),
    "T-20jk": (MEASURED + "\ndef submittedPrimitive : Shor.PrimitiveSynthesis := .catalyticB2\n"
               "def submittedAqftDriver : Shor.AqftDriver := { scratch := .directCT 40 }\n"),
    "T-20js": (MEASURED + f"\ndef submittedFullRunDesign : Shor.FullRunDesign := {{ work := some {RSA} }}\n"
               "def submittedAqftDriver : Shor.AqftDriver := { work := .directCT 40 }\n"),
}


@pytest.mark.slow
def test_the_tree_driver_cells_on_the_real_route(monkeypatch):
    from dl18_b2 import B2_REFUSAL, relabelled
    from scripts.ci import policy_source as ps
    from tree_route import verify
    monkeypatch.setattr(ps, "shave_boards", lambda: frozenset({"pp", "full", "ptp"}))   # an offering pin
    monkeypatch.setattr(ps, "plain_shave_only", lambda: False)  # exercise the wider research menu
    for cell in ("T-20j", "T-20jm", "T-20jb"):
        ps.validate(_tree_source(TREE_SRC[cell]))                              # the gate takes the tree driver (B20)
    with pytest.raises(ValueError, match="R:aqft-stacked"):                    # Lean: aqft_not_stacked (T-20js, rc 1)
        ps.validate(_tree_source(TREE_SRC["T-20js"]))
    assert json.loads((DATA / "T-20js.refusal.json").read_text())["refused"][0]["theorem"] == "aqft_not_stacked"
    # kick + driver on the tree (T-20jk): taken by the gate and priced (M1 #18 supplement, `test_shave_t20jk.py`)
    ps.validate(_tree_source(TREE_SRC["T-20jk"]))
    # T-20j: B20's tree driver label headlines "Lean-certified" beside none (derived): refused as printed (B2)
    with pytest.raises(verify.Stop) as stop:
        verify.shave_tree_priced(_doc("T-20j"), "full", None)
    assert B2_REFUSAL in str(stop.value.args[-1])
    # audit/entry20 #4: the plain (T-20j, T-20jm) and banded (T-20jb, entry20 #5: now composed on the tree) tree driver
    # runs bind every printed field, then are refused for their `aqft_driver` record, checked last: it names the policy
    # core (`j5AqftCoreR`) and its certificate (`j5AqftR_*`), not the tree's construction
    for cell, doc, core in (("T-20j", relabelled(_doc("T-20j")), "j5AqftTreeCoreR'"),
                            ("T-20jm", _doc("T-20jm"), "j5AqftTreeCoreR'"),
                            ("T-20jb", relabelled(_doc("T-20jb")), "j5AqftTreeCoreRB'")):
        with pytest.raises(verify.Stop) as stop:
            verify.shave_tree_priced(doc, "full", None)
        msg = str(stop.value.args[-1])
        assert "R:shave-aqft: the tree's driver record names the circuit \"Hybrid.J5Aqft.j5AqftCoreR" in msg and core in msg, cell


def test_the_one_qubit_run_bound_covers_its_exact_eligibility_only():
    # B20fit / DL21 (`Proofs/ShaveJ5AqftRun.lean`): j5AqftR_runPeak2048_oneQubit is the run bound at the one-qubit negation,
    # coherent only at a 4,095-qubit exponent register; not an alias of j5AqftR_peakA or the premise-carrying _menu
    from export_v2 import shave_aqft_driver as sad
    one = "Hybrid.J5Aqft.j5AqftR_runPeak2048_oneQubit"
    lab = lambda thm, q: {"theorem": thm, "lean_qubits": q,
                          "lean_qubits_status": f"Lean-certified upper bound: Q \u2264 {q:,} ({thm})"}
    base = dict(tree=False, kick=False, band=False, hybrid=False, channel=False)
    assert sad.bound_covers(lab(one, 8799), 8799, **base, readout="semiclassical", one_qubit=True)
    assert sad.bound_covers(lab(one, 12893), 12893, **base, readout="coherent", one_qubit=True, exponent_register=4095)
    # the negation not established / a scratch negation; another register width; the other readout's figure
    assert not sad.bound_covers(lab(one, 8799), 8799, **base, readout="semiclassical", one_qubit=None)
    assert not sad.bound_covers(lab(one, 8799), 8799, **base, readout="semiclassical", one_qubit=False)
    assert not sad.bound_covers(lab(one, 12893), 12893, **base, readout="coherent", one_qubit=True, exponent_register=4096)
    assert not sad.bound_covers(lab(one, 12893), 12893, **base, readout="coherent", one_qubit=True)
    assert not sad.bound_covers(lab(one, 12893), 12893, **base, readout="semiclassical", one_qubit=True)
    # a kick, a band, the tree, a measured synthesis: off its coverage
    for k in ("kick", "band", "tree", "channel", "hybrid"):
        assert not sad.bound_covers(lab(one, 8799), 8799, **{**base, k: True}, readout="semiclassical", one_qubit=True), k
    # core-only aliases are not bounds
    for alias in ("Hybrid.J5Aqft.j5AqftR_peakA", "Hybrid.J5Aqft.j5AqftR_runPeak2048_menu"):
        assert not sad.bound_covers(lab(alias, 8799), 8799, **base, readout="semiclassical", one_qubit=True), alias
    assert set(sad.BOUND_THEOREMS) == {"Hybrid.J5Aqft.j5AqftR_runPeak2048", one}
