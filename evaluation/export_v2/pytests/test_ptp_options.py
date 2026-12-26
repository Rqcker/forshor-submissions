"""The PhaseTripleProduct options of the rule-freeing rows F2 (a `rotations m` leaf) and F3 (`.catalyticB2`): the route
(`export_v2.ptp_route`), the leaf's price (`ptp_leaf_overlay`), the B2 row's Q (`ptp_primitive_overlay`), the verification
receipt and the publish request, with the refusals that must stay refused.

WHAT IS REAL: the recorded compiled PhaseTripleProduct B2 export and its recorded standalone price
(`data/primitive_receipts_3a2b878.json.gz`, `b2-ptp`), every gate, binding, overlay and the request; the engine prices every
row. ADDED: the `submitted_phase_leaf` key and the `def submittedPhaseLeaf ...` line (the contract's compiled form; these
bytes were not printed by ForShor, whose `PTPLeafRule` is in the F2 commit). STOOD IN FOR: ForShor's build (it prints the
document), the STO mirror, the catalyst synthesiser (the recorded words), the publisher and the archive writer.

No Lean runs. The slow tests price with the engine: `pytest --runslow`.
"""
from __future__ import annotations

import copy
import gzip
import json
import sys
from fractions import Fraction
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

import test_hybrid_publication as H
from test_hybrid_publication import ctx  # noqa: F401  (fixture)
import test_primitive_gate as G
from test_primitive_gate import receipts, template  # noqa: F401  (fixtures)

import intake_v2
from export_v2 import (b2_preparation, canon, engine, epoch, evidence, mapping, phase_leaf as L, pricing, primitive_overlay,
                       ptp_leaf_overlay, ptp_primitive_overlay, ptp_route, request)
from export_v2.mapping import DELTA_VALUES
from scripts.ci import policy_source

PTP = "PTPPolicySubmission"
B2_LINE = G.SELECTED["catalytic-b2"]
LEAF_IMPORT = "import ForShor.ShorVerification.Framework.PhaseLeaf\n"
METHODS = {"fallback": ".fallback", "mixed_fallback": ".mixedFallback", "direct": ".direct"}
HEAD = H.HEAD


def leaf_line(method):
    return f"def submittedPhaseLeaf : Shor.PhaseLeaf := .rotations {METHODS.get(method, '.rossSelinger')}"


def ptp_source_of(template, *lines):
    """`template` re-namespaced to the PhaseTripleProduct board with each declaration inside it."""
    text = template.replace("PolicySubmission", PTP)
    for line in lines:
        text = text.replace(f"end {PTP}", f"{line}\n\nend {PTP}")
    if any("submittedPhaseLeaf" in line for line in lines) and LEAF_IMPORT not in text:
        first = text.index("import ")
        text = text[:first] + LEAF_IMPORT + text[first:]
    return text


def leaf_selection(method):
    return {"schema": L.SCHEMA, "form": "rotations", "method": method}


def plain_doc(receipts):
    doc = copy.deepcopy(receipts["b2-ptp"]["compiled"])
    doc.pop("submitted_primitive")
    return doc


def leaf_doc(receipts, method):
    doc = plain_doc(receipts)
    doc[L.LEAF_KEY] = leaf_selection(method)
    return doc


def b2_doc(receipts):
    return copy.deepcopy(receipts["b2-ptp"]["compiled"])


def policy_of(receipts):
    return intake_v2.policy_from_ptp_document(engine.load(), plain_doc(receipts))


def preparation_of(receipts, policy):
    """What `b2_preparation.run_driver` returns for this policy, made from the recorded attested words."""
    wants = b2_preparation.cases(policy)
    banks = G._banks(receipts["b2-ptp"])
    return {"schema": b2_preparation.SCHEMA,
            "provenance": {"driverSha256": b2_preparation.sha256(b2_preparation.DRIVER.read_bytes()).hexdigest()},
            "cases": {key: {"b": c["b"], "budget": c["budget"], "metric": "op_projective", "words": banks[key],
                            "wordTolerance": str(Fraction(c["budget"]) / (c["b"] - 3))} for key, c in wants.items()}}


@pytest.fixture
def built(monkeypatch):
    """ForShor's build stands in: `policy_from_lean` gets the document the test names."""
    def use(doc):
        monkeypatch.setattr(intake_v2, "forshor_build", lambda *a, **kw: copy.deepcopy(doc))
    return use


def from_lean(text, readout=True, tmp_path=Path("/nonexistent")):
    return intake_v2.policy_from_lean(engine.load(), text, tmp_path, tmp_path, qualify_readout=readout)


# ---------------------------------------------------------------- the source side, no engine priced

def test_the_two_options_are_told_apart_from_the_source(template):
    """`option_of` reads the source with the gate's own recognisers. Red if the leaf or the B2 line stops being seen on the
    PhaseTripleProduct namespace (the F2/F3 gate hunks)."""
    assert ptp_route.option_of(ptp_source_of(template, leaf_line("fallback"))) == "leaf"
    assert ptp_route.option_of(ptp_source_of(template, B2_LINE)) == "primitive"
    assert ptp_route.option_of(ptp_source_of(template)) is None
    # the explicit default leaf and the explicit default primitive are omission
    assert ptp_route.option_of(ptp_source_of(template, leaf_line("rossSelinger"))) is None
    assert ptp_route.option_of(ptp_source_of(template, G.EXPLICIT_DEFAULT)) is None


def test_adaptive_b3_on_ptp_is_the_primitive_not_a_route_option(template):
    """B3 on the triple board is the primitive (the AF-B3 kick form, RULE-277): `declared_full_board_primitive` names it
    on this namespace as it names catalyticB2, and the PTP route, which carries the leaf and B2 options, does not."""
    text = ptp_source_of(template, G.SELECTED["adaptive-b3"])
    assert policy_source.declared_full_board_primitive(text) == "adaptiveB3"
    assert ptp_route.option_of(text) is None
    assert not ptp_route.admits(text)


@pytest.mark.parametrize("extra", [
    "def submittedDesign : Shor.SubmissionDesign := { readout := .semiclassical }",
    "def submittedDesign : Shor.SubmissionDesign where\n  readout := .semiclassical"])
def test_the_semiclassical_readout_on_ptp_stays_refused_with_the_old_words(template, extra, built):
    """RULE-091: a measured readout beside a PTP option is not admitted by the route: `admits` is False and the intake
    gives the refusal it always gave. Red if the route is opened for anything but the two options."""
    for option in (leaf_line("fallback"), B2_LINE):
        text = ptp_source_of(template, option, extra)
        assert not ptp_route.admits(text)
        built({})
        with pytest.raises(intake_v2.Refused) as refused:
            from_lean(text)
        if option == B2_LINE:      # the primitive's standing refusal comes first, as it did before the option existed
            assert refused.value.reason.startswith(intake_v2.PRIMITIVE_SOURCE_REFUSAL)
        else:
            assert refused.value.reason == "readout qualification only supports PhaseProduct (asked for at intake)"


def test_a_plain_ptp_source_on_the_readout_route_is_refused_as_before(template, built):
    built({})
    with pytest.raises(intake_v2.Refused) as refused:
        from_lean(ptp_source_of(template))
    assert refused.value.reason == "readout qualification only supports PhaseProduct (asked for at intake)"


def test_the_ordinary_route_keeps_refusing_both_options(template, built):
    """Without the readout route's slot the standing refusals hold, with their own words and before any build."""
    built({})
    with pytest.raises(intake_v2.Refused) as refused:
        from_lean(ptp_source_of(template, leaf_line("fallback")), readout=False)
    assert refused.value.reason.startswith(intake_v2.LEAF_SOURCE_REFUSAL)
    with pytest.raises(intake_v2.Refused) as refused:
        from_lean(ptp_source_of(template, B2_LINE), readout=False)
    assert refused.value.reason.startswith(intake_v2.PRIMITIVE_SOURCE_REFUSAL)


def test_the_leaf_is_bound_to_the_source(template, receipts, built):
    """The printed leaf is the one the file declares, and the document keeps no other selection."""
    text = ptp_source_of(template, leaf_line("fallback"))
    built(leaf_doc(receipts, "fallback"))
    policy_json, printed = from_lean(text)
    assert printed[L.LEAF_KEY] == leaf_selection("fallback") and policy_json["mode"] == engine.load().tables.TRIPLE
    for doc, why in ((leaf_doc(receipts, "direct"), "declares"), (plain_doc(receipts), "names none")):
        built(doc)
        with pytest.raises(intake_v2.Refused) as refused:
            from_lean(text)
        assert intake_v2.LEAF_BINDING_MISMATCH in refused.value.reason and why in refused.value.reason
    undeclared = leaf_doc(receipts, "fallback")
    built(undeclared)
    with pytest.raises(intake_v2.Refused) as refused:
        from_lean(ptp_source_of(template))                        # no option at all: the route is not even entered
    assert refused.value.reason == "readout qualification only supports PhaseProduct (asked for at intake)"


@pytest.mark.parametrize("bad,cls", [
    ({"schema": L.SCHEMA, "form": "uniform"}, "R:leaf-malformed"),   # `.uniform` prints no leaf key at all
    ({"schema": L.SCHEMA, "form": "cma", "max_error": "25e-5", "max_leaf_bits": 24, "rest": "mixed_fallback"}, "R:leaf-ptp"),
])
def test_a_document_naming_a_phase_product_leaf_is_refused_by_name(template, receipts, built, bad, cls):
    """A `uniform` or `cma` leaf on a PhaseTripleProduct document is refused by `phase_leaf`'s own class, however the
    source reads (a negative control for `ptp_leaf_overlay.parse_leaf`)."""
    doc = plain_doc(receipts)
    doc[L.LEAF_KEY] = bad
    built(doc)
    with pytest.raises(intake_v2.Refused) as refused:
        from_lean(ptp_source_of(template, leaf_line("fallback")))
    assert cls in refused.value.reason


def test_a_document_naming_both_a_leaf_and_a_primitive_is_refused(template, receipts, built):
    doc = leaf_doc(receipts, "fallback")
    doc["submitted_primitive"] = ptp_route.SELECTION
    built(doc)
    with pytest.raises(intake_v2.Refused) as refused:
        from_lean(ptp_source_of(template, leaf_line("fallback")))
    assert "R:leaf-twice" in refused.value.reason


def test_the_b2_selector_is_bound_to_the_ptp_scope(template, receipts, built):
    text = ptp_source_of(template, B2_LINE)
    built(b2_doc(receipts))
    _, printed = from_lean(text)
    assert printed["submitted_primitive"] == ptp_route.SELECTION
    wrong = b2_doc(receipts)
    wrong["submitted_primitive"]["scope"] = "pp"                   # the PhaseProduct selector on a PhaseTripleProduct file
    built(wrong)
    with pytest.raises(intake_v2.Refused) as refused:
        from_lean(text)
    assert intake_v2.FULL_BOARD_PRIMITIVE_MISMATCH in refused.value.reason
    built(plain_doc(receipts))                                     # the export names no selector
    with pytest.raises(intake_v2.Refused) as refused:
        from_lean(text)
    assert "names none" in refused.value.reason


def test_a_selector_the_file_does_not_declare_is_refused(template, receipts, built):
    """Source and export must agree both ways: a primitive in the export beside a leaf-only (or empty) declaration."""
    doc = b2_doc(receipts)
    built(doc)
    with pytest.raises(intake_v2.Refused) as refused:
        from_lean(ptp_source_of(template, leaf_line("fallback")))
    assert intake_v2.LEAF_BINDING_MISMATCH in refused.value.reason or "R:leaf-twice" in refused.value.reason


def test_a_ptp_source_never_takes_the_readout_arguments(template, tmp_path, monkeypatch):
    """The PhaseTripleProduct executable has no readout argument: the build for a PTP option is the plain PTP build, and a
    PhaseProduct source keeps `--readout submitted`. Red if `--readout` reaches the PTP command, and red if the PhaseProduct
    command loses it (the control: the executable command is reached in both runs)."""
    import types

    def run(kind):
        seen = []

        def fake_lake(cmd, *a, **kw):
            seen.append(list(cmd))
            if cmd[:2] == ["lake", "build"]:
                return types.SimpleNamespace(returncode=0)
            raise intake_v2.Refused("forshor", "stop")

        monkeypatch.setattr(intake_v2, "_pinned_verifier_or_refused", lambda *a, **kw: None)
        monkeypatch.setattr(intake_v2, "_guarded_lake", fake_lake)
        monkeypatch.setattr(intake_v2.guard, "run", lambda *a, **kw: {"outcome": "ok", "returncode": 0, "stdout": "", "stderr": ""})
        tree = tmp_path / kind / "tree"
        tree.mkdir(parents=True)

        def copy_lean_tree(src, dst):          # the copy the build works in, with the files the build looks for
            submission = Path(dst) / "ForShor" / "ShorVerification" / "Submission"
            submission.mkdir(parents=True)
            (submission / "PTPPolicyCheck.lean").write_text("")

        monkeypatch.setattr(intake_v2, "refuse_attribute_flood", lambda *a, **kw: None)
        import tree_copy
        monkeypatch.setattr(tree_copy, "copy_lean_tree", copy_lean_tree)
        with pytest.raises(intake_v2.Refused, match="stop"):
            intake_v2._forshor_build(tree, "x", tmp_path / kind, 10, kind, True, False, None, intake_v2.Deadline())
        return [cmd for cmd in seen if cmd[:2] != ["lake", "build"]]

    ptp, pp = run("ptp"), run("pp")
    assert ptp and pp, "the executable command was never reached"
    assert all("--readout" not in cmd for cmd in ptp), ptp
    assert any("--readout" in cmd and "submitted" in cmd for cmd in pp), pp


# ---------------------------------------------------------------- the leaf's price (engine)

@pytest.fixture(scope="module")
def default_view(receipts):
    policy = policy_of(receipts)
    P = engine.load().tables.Policy.from_json(policy.to_json()) if hasattr(policy, "to_json") else policy
    view = pricing.price_views(P, "ptp fixture", "1e-2", ["ptp"])["ptp"]
    return P, view


@pytest.mark.slow
@pytest.mark.parametrize("method", ["fallback", "mixed_fallback", "direct"])
def test_the_leaf_price_is_the_engine_price_with_the_methods_rate(method, default_view):
    """T = T_engine + R (rate - tPerRotation_engine), from the engine's own census and the method's expected rate; an
    expected T for every method; Q is the board's, plus one measured ancilla for the two channels."""
    from export_v2 import pp_leaf_overlay
    P, view = default_view
    block = ptp_leaf_overlay.project(P, view, L.Leaf("rotations", method=method), "1e-2")
    mapping.check_leaf_block(block, "ptp")
    assert block["rule"] == ptp_leaf_overlay.RULE and block["tKind"] == "expected" and block["form"] == "rotations"
    assert block["params"]["ruleSha256"] == f"sha256:{ptp_leaf_overlay.rule_fingerprint()}"
    assert block["params"]["qubitConvention"] == "board_q_plus_extra"
    assert block["rankedT"] != view["T"], "a rotations method other than Ross-Selinger moves T"
    if method == "direct":
        assert "qubits" not in block
    else:
        assert block["qubits"] == view["qubits"] + 1
    # the closed form, from the engine's own numbers
    sites = view["t_breakdown"]["t_from_rotations"] / view["t_breakdown"]["ts_per_rotation"]
    assert sites == view["gate_counts"]["rotation"]
    assert block["rankedT"] < view["T"] if method != "direct" else abs(block["rankedT"] - view["T"]) < 0.01 * view["T"]
    # the formula itself, with the method's rate from the frozen rate law: the sites are priced at the method's rate instead of
    # Ross-Selinger's, and nothing else moves
    from export_v2 import fallback_overlay
    rate = fallback_overlay.method_rates([method], view["t_breakdown"]["rotation_eps"])[method]["rate"]
    assert block["rankedT"] == pytest.approx(view["T"] + sites * (rate - view["t_breakdown"]["ts_per_rotation"]), rel=1e-12)


@pytest.mark.slow
def test_the_default_view_is_not_touched_by_the_leaf_route(default_view):
    """The reduction oracle in miniature: pricing the same policy with and without the leaf leaves the default view's
    numbers as they were, and a view priced without the keyword has no `leaf` or `primitive` block."""
    P, view = default_view
    again = pricing.price_views(P, "ptp fixture", "1e-2", ["ptp"])["ptp"]
    assert again["T"] == view["T"] and again["qubits"] == view["qubits"]
    assert "leaf" not in again and "primitive" not in again
    with_leaf = pricing.price_views(P, "ptp fixture", "1e-2", ["ptp"], leaf=L.Leaf("rotations", method="direct"))["ptp"]
    assert with_leaf["T"] == view["T"] and with_leaf["qubits"] == view["qubits"]       # the leaf sits beside the default price
    assert with_leaf["leaf"]["rankedT"] != view["T"]


@pytest.mark.slow
def test_a_leaf_is_priced_at_the_design_delta_only(default_view):
    P, _ = default_view
    with pytest.raises(ValueError, match="R:leaf-delta"):
        pricing.price_views(P, "x", "3e-4", ["ptp"], leaf=L.Leaf("rotations", method="fallback"))


@pytest.mark.slow
def test_the_leaf_route_refuses_a_view_that_is_not_the_triple_board(default_view):
    P, view = default_view
    bad = dict(view, mode=engine.load().tables.PAIR)
    with pytest.raises(L.LeafRefused, match="R:leaf-route"):
        ptp_leaf_overlay.project(P, bad, L.Leaf("rotations", method="fallback"), "1e-2")
    with pytest.raises(L.LeafRefused, match="R:leaf-ptp"):
        ptp_leaf_overlay.project(P, view, L.Leaf("uniform"), "1e-2")


@pytest.mark.slow
def test_the_n2_wording_is_the_approved_table_13_row_and_is_switchable(default_view, monkeypatch):
    """The Table 13 row's words are on (owner approval 2026-12-08): the leaf panel says the row's Q is the board's Q plus the option's
    extra qubits, a priced count. With the switch off the panel keeps the engine's label."""
    P, view = default_view
    assert ptp_leaf_overlay.N2_APPROVED is True
    on = pricing.price_views(P, "x", "1e-2", ["ptp"], leaf=L.Leaf("rotations", method="fallback"))["ptp"]
    assert on["qubits_label"] == ptp_leaf_overlay.N2_QUBITS_LABEL
    assert on["qubits_rule"].endswith(ptp_leaf_overlay.N2_QUBITS_RULE_SENTENCE)
    assert "not proved in Lean" in on["qubits_label"] and "proved in Lean" not in on["qubits_rule"].replace("not proved in Lean", "")
    monkeypatch.setattr(ptp_leaf_overlay, "N2_APPROVED", False)
    off = pricing.price_views(P, "x", "1e-2", ["ptp"], leaf=L.Leaf("rotations", method="fallback"))["ptp"]
    assert off["qubits_label"] == view["qubits_label"] and off["qubits_rule"] == view["qubits_rule"]


@pytest.mark.slow
def test_the_n2_wording_reaches_the_b2_panel_too(receipts, default_view, monkeypatch):
    """The same switch carries the option-row wording to a B2 request (`board_q`): on, N2's; off, the engine's words."""
    P, view = default_view
    selection = receipts["b2-ptp"]["compiled"]["submitted_primitive"]
    words = G._preparation(receipts["b2-ptp"])

    def priced():
        return pricing.price_views(P, "x", "1e-2", ["ptp"], primitive=selection, preparation=words, board_q=True)["ptp"]
    on = priced()
    assert on["qubits_label"] == ptp_leaf_overlay.N2_QUBITS_LABEL and on["primitive"]["qubits"] == 6365
    monkeypatch.setattr(ptp_leaf_overlay, "N2_APPROVED", False)
    off = priced()
    assert off["qubits_label"] == view["qubits_label"] and off["primitive"]["qubits"] == 6365


# ---------------------------------------------------------------- the B2 row's Q (engine)

@pytest.mark.slow
def test_the_b2_row_is_the_boards_q_plus_the_catalyst_slots_with_the_same_t(receipts, default_view):
    """F3's Q convention, from the recorded b2-ptp case: the standalone price's T is unchanged, and Q is the board's own
    plus the b - 3 resident slots (6,342 + 23), not the standalone layout's 7,614."""
    P, view = default_view
    selection = receipts["b2-ptp"]["compiled"]["submitted_primitive"]
    words = G._preparation(receipts["b2-ptp"])
    local = primitive_overlay.project(P, view, selection, preparation=words)
    option = ptp_primitive_overlay.project(P, view, selection, preparation=words)
    assert local["qubits"] == 7614 and local["rankedT"] == 97329643
    assert option["rankedT"] == local["rankedT"] and option["detail"] == local["detail"]
    assert view["qubits"] == 6342
    assert option["qubits"] == view["qubits"] + local["detail"]["residentSlots"] == 6365
    assert option["ruleSha256"] == ptp_primitive_overlay.rule_fingerprint() and option["ruleSha256"] != local["ruleSha256"]
    assert option["pricingRule"] == "standalone-primitive-pricing-v1"


@pytest.mark.slow
def test_the_b2_option_refuses_what_it_does_not_price(receipts, default_view):
    P, view = default_view
    selection = receipts["b2-ptp"]["compiled"]["submitted_primitive"]
    with pytest.raises(ValueError, match="R:ptp-primitive-route"):
        ptp_primitive_overlay.project(P, dict(view, mode=engine.load().tables.PAIR), selection)
    b3 = dict(selection, backend="adaptive-b3")
    with pytest.raises(ValueError, match="R:ptp-primitive-route"):
        ptp_primitive_overlay.project(P, view, b3)


@pytest.mark.slow
def test_the_local_qualification_route_keeps_the_standalone_q(receipts, default_view):
    """`board_q` is the published row's convention only: the local route's price (7,614) is byte-identical to before."""
    P, _ = default_view
    selection = receipts["b2-ptp"]["compiled"]["submitted_primitive"]
    words = G._preparation(receipts["b2-ptp"])
    local = pricing.price_views(P, "x", "1e-2", ["ptp"], primitive=selection, preparation=words)["ptp"]
    assert local["primitive"]["qubits"] == 7614
    option = pricing.price_views(P, "x", "1e-2", ["ptp"], primitive=selection, preparation=words, board_q=True)["ptp"]
    assert option["primitive"]["qubits"] == 6365 and option["primitive"]["rankedT"] == local["primitive"]["rankedT"]


# ---------------------------------------------------------------- verification and publication, end to end (engine)

@pytest.fixture
def ptp_publisher(ctx, monkeypatch):
    sent, archived = [], []

    def request_json(url, token, payload=None):
        if url.endswith("/v2/state"):
            return {"epoch": canon.epoch_of(ctx["model"]), "model": ctx["model"], "baseGeneration": "1",
                    "nextNumbers": {H.LOGIN: 1}, "completedEvaluations": {}, "submissionIds": [],
                    "publication": {"updatedAt": H.AT, "snapshotId": "s" * 64}}
        sent.append(payload)
        return {"snapshotId": "n" * 64, "published": True}

    monkeypatch.setattr(intake_v2, "request_json", request_json)
    monkeypatch.setattr(intake_v2, "_now", lambda: H.AT)
    monkeypatch.setattr(evidence, "stomirror_from_envelope", lambda *a: (ctx["mirror"], None))
    monkeypatch.setattr(evidence.EvidenceStore, "stomirror", lambda self, *a: (ctx["mirror"], None))

    def write(v, check=None, **kind):
        archived.append(kind)
        return {"path": "p", "commit": "e" * 40, "added": True, "duplicates": [], "primitiveFrom": None, "boards": ["ptp"]}

    def publish(v, tmp_path, **kw):
        return intake_v2.publish_verification(v, login=H.LOGIN, pull=43, url="http://publisher", token="t", workdir=tmp_path,
                                              head_sha=HEAD, run_id="7", archive_commit="e" * 40, archive_write=write,
                                              qualified_in_run=True, log=lambda s: None, **kw)
    return type("Publisher", (), {"sent": sent, "archived": archived, "publish": staticmethod(publish)})


def verified(monkeypatch, tmp_path, doc, text, receipts, policy=None):
    monkeypatch.setattr(intake_v2, "forshor_build", lambda *a, **kw: copy.deepcopy(doc))
    prepared = preparation_of(receipts, policy_of(receipts))
    monkeypatch.setattr(intake_v2, "b2_preparation_result", lambda P: copy.deepcopy(prepared))
    v = intake_v2.verify_submission(None, lean_policy=text, login=H.LOGIN, tree=tmp_path, workdir=tmp_path / "verify",
                                    forshor_tree=tmp_path, qualify_readout=True,
                                    run_mirror_fn=lambda *a, **kw: {"record": {}}, log=lambda s: None)
    v = json.loads(json.dumps(v))
    v["createdAt"] = H.AT
    return v


@pytest.mark.slow
@pytest.mark.parametrize("method", ["fallback", "mixed_fallback", "direct"])
def test_a_ptp_leaf_is_verified_and_published_on_the_ptp_board(method, ctx, ptp_publisher, receipts, template, monkeypatch, tmp_path):
    text = ptp_source_of(template, leaf_line(method))
    policy_source.validate(text)                                                 # the CI source gate admits the file
    v = verified(monkeypatch, tmp_path, leaf_doc(receipts, method), text, receipts)
    assert v["board"] == "ptp" and v["forshor"] is None
    assert v["localReadoutQualification"] == {"mode": "coherent", "evidence": None}   # the trusted-origin marker
    qualification = v["localPhaseLeafQualification"]
    assert qualification["board"] == "ptp" and qualification["leaf"] == leaf_selection(method)
    assert qualification["pricingRule"] == ptp_leaf_overlay.RULE and qualification["publishable"] is True
    assert "localPtpPrimitiveQualification" not in v
    ptp_publisher.publish(v, tmp_path)
    sent = ptp_publisher.sent[-1]
    assert [(p["board"], p["delta"]) for p in sent["priced"]] == [("ptp", mapping.DESIGN_DELTA)]
    assert sent["submission"]["boards"] == ["ptp"] and "primitive" not in sent["archive"]
    priced = sent["priced"][0]
    block = priced["panel"]["leaf"]
    assert block["method"] == method and block["rule"] == ptp_leaf_overlay.RULE and block["tKind"] == "expected"
    assert priced["row"]["T"] == block["rankedT"] and priced["row"]["qubits"] == block.get("qubits", priced["panel"]["qubits"])
    assert priced["row"]["tKind"] == "expected" and "primitive" not in priced["panel"]
    assert priced["panel"]["fullRun"] is None and "primitive" not in sent["submission"]["verification"]
    assert ptp_publisher.archived[-1]["leaf"] == leaf_selection(method)
    assert ptp_publisher.archived[-1]["primitive"] is None


@pytest.mark.slow
def test_a_ptp_b2_is_verified_and_published_as_the_boards_q_plus_the_slots(ctx, ptp_publisher, receipts, template, monkeypatch, tmp_path):
    text = ptp_source_of(template, B2_LINE)
    policy_source.validate(text)
    v = verified(monkeypatch, tmp_path, b2_doc(receipts), text, receipts)
    record = v[ptp_route.PRIMITIVE_RECORD_KEY]
    assert record["primitive"] == "catalyticB2" and record["board"] == "ptp" and record["selection"] == ptp_route.SELECTION
    assert record["pricingRule"] == "standalone-primitive-pricing-v1" and record["ruleSha256"] == ptp_primitive_overlay.rule_fingerprint()
    assert "localPhaseLeafQualification" not in v and "localPrimitiveQualification" not in v
    ptp_publisher.publish(v, tmp_path)
    sent = ptp_publisher.sent[-1]
    assert [(p["board"], p["delta"]) for p in sent["priced"]] == [("ptp", d) for d in mapping.DELTA_KEYS]
    assert sent["submission"]["boards"] == ["ptp"] and "primitive" not in sent["archive"]
    assert "primitive" not in sent["submission"]["verification"]
    first = next(p for p in sent["priced"] if p["delta"] == "1e-2")
    assert first["row"]["T"] == 97329643 and first["row"]["qubits"] == 6342 + 23
    assert first["panel"]["primitive"]["qubits"] == 6365 and first["panel"]["qubits"] == 6342
    for priced in sent["priced"]:
        block = priced["panel"]["primitive"]
        assert block["primitive"] == "catalyticB2" and block["board"] == "ptp" and priced["row"]["qubits"] == block["qubits"]
        assert block["qubits"] == priced["panel"]["qubits"] + block["detail"]["residentSlots"]
        assert priced["row"]["T"] == block["rankedT"] and "leaf" not in priced["panel"]
    assert ptp_publisher.archived[-1]["primitive"] == "catalyticB2" and "leaf" not in ptp_publisher.archived[-1]


@pytest.mark.slow
def test_a_tampered_b2_receipt_is_refused_at_publication(ctx, ptp_publisher, receipts, template, monkeypatch, tmp_path):
    text = ptp_source_of(template, B2_LINE)
    v = verified(monkeypatch, tmp_path, b2_doc(receipts), text, receipts)

    def refused(change, needle):
        w = copy.deepcopy(v)
        change(w)
        with pytest.raises(intake_v2.Refused) as caught:
            ptp_publisher.publish(w, tmp_path)
        assert needle in caught.value.reason, caught.value.reason

    refused(lambda w: w[ptp_route.PRIMITIVE_RECORD_KEY].update(ruleSha256="0" * 64), "re-derived")
    refused(lambda w: w.pop(ptp_route.PRIMITIVE_RECORD_KEY), ptp_route.STANDING_REFUSAL)
    refused(lambda w: w[ptp_route.PREPARATION_KEY]["cases"]["1e-2"].update(b=3), "preparation")
    refused(lambda w: w.pop(ptp_route.PREPARATION_KEY), "preparation")
    refused(lambda w: w["printed"].pop("submitted_primitive"), ptp_route.STANDING_REFUSAL)


@pytest.mark.slow
def test_a_tampered_leaf_receipt_is_refused_at_publication(ctx, ptp_publisher, receipts, template, monkeypatch, tmp_path):
    text = ptp_source_of(template, leaf_line("fallback"))
    v = verified(monkeypatch, tmp_path, leaf_doc(receipts, "fallback"), text, receipts)

    def refused(change, needle):
        w = copy.deepcopy(v)
        change(w)
        with pytest.raises(intake_v2.Refused) as caught:
            ptp_publisher.publish(w, tmp_path)
        assert needle in caught.value.reason, caught.value.reason

    refused(lambda w: w["localPhaseLeafQualification"].update(ruleSha256="0" * 64), "re-derived")
    refused(lambda w: w["printed"][L.LEAF_KEY].update(method="direct"), intake_v2.LEAF_BINDING_MISMATCH)
    refused(lambda w: w["printed"].pop(L.LEAF_KEY), intake_v2.LEAF_BINDING_MISMATCH)
    refused(lambda w: w["printed"].update(submitted_primitive=ptp_route.SELECTION), "R:leaf-twice")


@pytest.mark.slow
def test_a_qualified_ptp_receipt_needs_a_trusted_origin(ctx, ptp_publisher, receipts, template, monkeypatch, tmp_path):
    """The qualified-route marker holds the PhaseTripleProduct receipt to the same origin rule a PhaseProduct leaf has:
    published only from the run that produced it, or with an origin the publisher can establish."""
    text = ptp_source_of(template, leaf_line("fallback"))
    v = verified(monkeypatch, tmp_path, leaf_doc(receipts, "fallback"), text, receipts)
    with pytest.raises(intake_v2.Refused, match="trusted verification run"):
        intake_v2.publish_verification(v, login=H.LOGIN, pull=43, url="http://publisher", token="t", workdir=tmp_path,
                                       head_sha=HEAD, run_id="7", archive_commit="e" * 40, log=lambda s: None)


@pytest.mark.slow
@pytest.mark.parametrize("option", ["leaf", "b2"])
def test_a_receipt_that_sheds_the_marker_is_still_held_to_the_origin_rule(option, ctx, ptp_publisher, receipts, template, monkeypatch, tmp_path):
    """Removing `localReadoutQualification` from a PhaseTripleProduct option receipt does not remove the origin check: the
    option is what holds the receipt to it. Red if the origin rule is keyed on the marker alone."""
    if option == "leaf":
        text, doc = ptp_source_of(template, leaf_line("fallback")), leaf_doc(receipts, "fallback")
    else:
        text, doc = ptp_source_of(template, B2_LINE), b2_doc(receipts)
    v = verified(monkeypatch, tmp_path, doc, text, receipts)
    v.pop("localReadoutQualification")
    with pytest.raises(intake_v2.Refused, match="trusted verification run"):
        intake_v2.publish_verification(v, login=H.LOGIN, pull=43, url="http://publisher", token="t", workdir=tmp_path,
                                       head_sha=HEAD, run_id="7", archive_commit="e" * 40, log=lambda s: None)


@pytest.mark.slow
@pytest.mark.parametrize("policy", [{}, None, "x"])
def test_a_b2_receipt_with_no_policy_is_refused_not_a_crash(policy, ctx, ptp_publisher, receipts, template, monkeypatch, tmp_path):
    text = ptp_source_of(template, B2_LINE)
    v = verified(monkeypatch, tmp_path, b2_doc(receipts), text, receipts)
    v["policy"] = policy
    with pytest.raises(intake_v2.Refused):
        ptp_publisher.publish(v, tmp_path)


@pytest.mark.slow
def test_a_plain_ptp_policy_prices_as_it_always_did(ptp_publisher, receipts, template, monkeypatch, tmp_path, ctx):
    """The reduction oracle at the request level: a plain PhaseTripleProduct submission (no option, ordinary route) still
    prices the one `ptp` board at four deltas with no leaf, no primitive and the engine's own Q."""
    text = ptp_source_of(template)
    monkeypatch.setattr(intake_v2, "forshor_build", lambda *a, **kw: plain_doc(receipts))
    v = intake_v2.verify_submission(None, lean_policy=text, login=H.LOGIN, tree=tmp_path, workdir=tmp_path / "verify",
                                    forshor_tree=tmp_path, run_mirror_fn=lambda *a, **kw: {"record": {}}, log=lambda s: None)
    v = json.loads(json.dumps(v))
    assert not any(k.startswith("local") for k in v)
    ptp_publisher.publish(v, tmp_path)
    sent = ptp_publisher.sent[-1]
    assert [(p["board"], p["delta"]) for p in sent["priced"]] == [("ptp", d) for d in mapping.DELTA_KEYS]
    assert all("leaf" not in p["panel"] and "primitive" not in p["panel"] for p in sent["priced"])
    assert next(p for p in sent["priced"] if p["delta"] == "1e-2")["row"]["qubits"] == 6342


# ---------------------------------------------------------------- the archive of the site side (row I6)

SITE_ARCHIVE = Path(__file__).resolve().parents[4] / "subs-site" / "evaluation" / "archive_policy.py"


@pytest.mark.skipif(not SITE_ARCHIVE.exists(), reason="the site-side archive module is not beside this clone")
def test_the_archive_keeps_the_plain_leaf_and_b2_rows_of_one_policy(tmp_path):
    """I6, producer half: the keys this producer passes (`leaf=` for a rotations leaf, `primitive="catalyticB2"` for B2) are the
    ones the site-side archive stores side by side with the plain entry; a repeat of the same leaf is refused."""
    import importlib.util
    spec = importlib.util.spec_from_file_location("archive_policy_site", SITE_ARCHIVE)
    ap = importlib.util.module_from_spec(spec)
    sys.modules["archive_policy_site"] = ap
    spec.loader.exec_module(ap)
    src = "-- policy\n"
    v = {"leanSha256": ap.sha256(src), "leanSource": src, "digest": "d1", "mode": "PhaseTripleProduct", "board": "ptp",
         "createdAt": "2026-01-01T00:00:00Z", "policy": {}}
    (tmp_path / "leaderboard").mkdir()
    plans = [{}, {"leaf": leaf_selection("fallback")}, {"leaf": leaf_selection("direct")}, {"primitive": "catalyticB2"}]
    for i, kw in enumerate(plans):
        assert ap.write_policy(tmp_path, v, login="alice", pull=7 + i, head_sha=("%x" % (i + 1)) * 40, run_id=str(i), source=src, **kw)
    with pytest.raises(Exception, match="already submitted"):
        ap.write_policy(tmp_path, v, login="alice", pull=20, head_sha="f" * 40, run_id="9", source=src, leaf=leaf_selection("fallback"))
    index = json.loads((tmp_path / "leaderboard" / "policy-submissions.json").read_text())["policies"]
    assert len(index) == 4
