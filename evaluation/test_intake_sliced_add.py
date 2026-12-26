"""The bit-sliced adder declaration: `def slicedAdd : Bool := true`, an inert lexical declaration in `Policy.lean`.

Lean elaborates it and ForShor ignores it, so there is no compiled key and the VERIFIED SOURCE is its only evidence. These tests
pin the channel end to end WITHOUT the pricing: the intake reads the declaration from the source at verification and again at
publication (`sliced_declared`, `sliced_binding`, the receipt's `localSlicedAddQualification`), refuses what the sliced price does
not compose with by name (`R:sliced-*`), hands the pricer `sliced={"declaration", "sourceSha256"}` and derives the archive's `adder`
axis from the priced panels (`request.archive_adder_of`); the archive keeps a legacy row and a sliced row of one policy and readout
as two prices, not a repeat; the starter writes the declaration only when `starter.py template` asks for it.

THE PRICER IS A FAKE HERE. `pricing.price_views(..., sliced=)` and the annotation it puts on a panel (`fullRun.slicedAdd` on the full
board, `slicedAdd` on a single-product board) belong to `export_v2/sliced_add_overlay.py`; the request tests below replace
`pricing.price_views` and the two `mapping` panel builders with doubles that record the call and carry the annotation, so what is
pinned is this module's side of the interface. When the option is ABSENT the request, its keys and its archive block are byte for byte
what they were: the absent-option tests compare against a request built with no `sliced` argument at all and against the exact
`price_views` call, and the real-engine byte identities stay with `export_v2/pytests/test_design_price_plumbing.py`.

    python -m pytest test_intake_sliced_add.py -q      (from evaluation/)
"""
import hashlib
import json
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

EVAL = Path(__file__).resolve().parent
sys.path.insert(0, str(EVAL))
sys.path.insert(0, str(EVAL.parent))
sys.path.insert(0, str(EVAL / "starter" / "pack" / "harness"))
import archive_policy as ap  # noqa: E402
import intake_v2  # noqa: E402
import policy_options  # noqa: E402
from export_v2 import engine, epoch, mapping, pricing, request  # noqa: E402
from scripts.ci import policy_source  # noqa: E402

engine.load()                  # puts the vendored engine on sys.path, which the pack's converter imports
import policy_to_template as ptt  # noqa: E402

DATA = EVAL / "export_v2" / "pytests" / "data" / "real"
PP_POLICY = DATA / "1bc92ac6e1e82ba3.policy.json"
PTP_POLICY = DATA / "627bb6e37bc35bfa.policy.json"
HEAD = ('import ForShor.ShorVerification.Framework.ToomCookTable\nimport ForShor.ShorVerification.Framework.Policy\n'
        'import ForShor.ShorVerification.Submission.Decide\n')
MEASURED = 'def submittedDesign : Shor.SubmissionDesign := { readout := .semiclassical }\n'
SLICED = "def slicedAdd : Bool := true\n"


def source(body, head=HEAD, namespace="PolicySubmission"):
    return f"{head}namespace {namespace}\ndef points := #[1, 2, 3]\n{body}end {namespace}\n"


# ---------------------------------------------------------------------------------------------------- the declaration
def test_the_intake_reads_the_one_shipped_form_and_binds_the_source():
    text = source(SLICED)
    assert intake_v2.sliced_declared(text) is True
    assert intake_v2.sliced_binding(text) == {"declaration": "slicedAdd", "sourceSha256": hashlib.sha256(text.encode()).hexdigest()}
    for absent in (source(""), source(MEASURED), source("-- def slicedAdd : Bool := true\n")):
        assert intake_v2.sliced_declared(absent) is False and intake_v2.sliced_binding(absent) is None


def test_the_binding_names_the_exact_file():
    a, b = source(SLICED), source(SLICED + "-- other comment\n")
    assert intake_v2.sliced_binding(a)["sourceSha256"] != intake_v2.sliced_binding(b)["sourceSha256"]


@pytest.mark.parametrize("body, id_", [
    ("def slicedAdd : Bool := false\n", "R:sliced-form"),
    ("private def slicedAdd : Bool := true\n", "R:sliced-form"),
    (SLICED + SLICED, "R:sliced-twice"),
    (SLICED + "def y : Bool := slicedAdd\n", "R:sliced-form"),
])
def test_a_wrong_form_is_refused_by_name_with_the_gates_own_message(body, id_):
    with pytest.raises(intake_v2.Refused, match=rf"slicedAdd is not accepted as written: line \d+, .*{id_}"):
        intake_v2.sliced_declared(source(body))
    with pytest.raises(ValueError, match=id_):                      # the gate and the intake cannot disagree
        policy_source.declared_sliced_add(source(body))


def test_the_ptp_and_tree_namespaces_are_priced():
    # freeing:D4 -- a PhaseTripleProduct policy takes the option, declared inside its own namespace
    assert intake_v2.sliced_declared(source(SLICED, namespace="PTPPolicySubmission")) is True
    # freeing:D3 -- a tree takes the option, declared inside its own namespace
    assert intake_v2.sliced_declared(source(SLICED, namespace="TreePolicySubmission")) is True
    with pytest.raises(intake_v2.Refused, match="R:sliced-hybrid"):                 # a tree is priced beside the coherent run, the readout and the design only
        intake_v2.sliced_declared(source(SLICED + "def submittedComparator : Shor.ComparatorChoice := .hrsPPHybrid\n" + MEASURED,
                                         head=HEAD + "import ForShor.ShorVerification.Framework.ComparatorChoice\n",
                                         namespace="TreePolicySubmission"))


@pytest.mark.parametrize("body, head, id_", [
    (MEASURED + "def submittedPrimitive : Shor.PrimitiveSynthesis := .catalyticB2\ndef x := 1\ndef submittedPrimitive : Shor.PrimitiveSynthesis := .catalyticB2\n",
     "PrimitiveSynthesis", "R:sliced-full-primitive"),                     # a catalyticB2 line declared twice is not the published form
    ("def submittedPrimitive : Shor.PrimitiveSynthesis := .adaptiveB3\ndef x := 1\ndef submittedPrimitive : Shor.PrimitiveSynthesis := .adaptiveB3\n",
     "PrimitiveSynthesis", "R:sliced-primitive"),                          # an adaptiveB3 line declared twice is not the published form
    (MEASURED + "def submittedFullRunDesign : Shor.FullRunDesign :=\n  { dataRotations := some .fallback }\n", "FullRunDesign",
     "R:sliced-synthesis"),
    (MEASURED + "def submittedFullRunDesign : Shor.FullRunDesign :=\n  { step2 := some (.catalytic ⟨75, 5, by decide, by decide, by decide⟩) }\n",
     "FullRunDesign", "R:sliced-phase-step"),
])
def test_it_is_refused_beside_every_option_the_price_does_not_compose_with(body, head, id_):
    text = source(SLICED + body, head=HEAD + f"import ForShor.ShorVerification.Framework.{head}\n")
    with pytest.raises(intake_v2.Refused, match=rf"{id_}"):
        intake_v2.sliced_declared(text)


@pytest.mark.parametrize("body, head", [
    ("def submittedComparator : Shor.ComparatorChoice := .hrsPPHybrid\n" + MEASURED, "ComparatorChoice"),        # freeing:D1
    (MEASURED + "def submittedAqftDriver : Shor.AqftDriver := { work := .directCT 85 }\n", "AqftDriver"),     # freeing:D2
    (MEASURED + "def submittedPrimitive : Shor.PrimitiveSynthesis := .catalyticB2\n", "PrimitiveSynthesis"),  # freeing:D5
    (MEASURED + "def submittedPrimitive : Shor.PrimitiveSynthesis := .adaptiveB3\n", "PrimitiveSynthesis"),   # the probe: same call graph
])
def test_the_freed_pairs_are_read_as_declared_with_the_option(body, head):
    text = source(SLICED + body, head=HEAD + f"import ForShor.ShorVerification.Framework.{head}\n")
    assert intake_v2.sliced_declared(text) is True
    assert policy_source.declared_sliced_add(text) is True


@pytest.mark.parametrize("value", [".rotations .fallback", ".uniform", ".cma ⟨25, 5, by decide, by decide, by decide⟩"])
def test_it_is_admitted_beside_every_priced_phase_product_leaf_form(value):
    """A rotations or cma leaf is priced under the option (`sliced_v2.PRICED_LEAF_FORMS`: the leaf's sites are rotations the
    option does not touch), and the uniform leaf is catalyticB2, priced beside it (freeing:D5)."""
    text = source(SLICED + MEASURED + f"def submittedPhaseLeaf : Shor.PhaseLeaf := {value}\n",
                  head=HEAD + "import ForShor.ShorVerification.Framework.PhaseLeaf\n")
    assert intake_v2.sliced_declared(text) is True


def test_verification_takes_a_leaf_beside_a_sliced_adder_to_the_build(tmp_path):
    text = source(SLICED + MEASURED + "def submittedPhaseLeaf : Shor.PhaseLeaf := .rotations .fallback\n",
                  head=HEAD + "import ForShor.ShorVerification.Framework.PhaseLeaf\n")
    with pytest.raises(RuntimeError, match="needs ForShor's build"):       # accepted by the source reading: the build is next
        intake_v2.policy_from_lean(None, text, None, tmp_path, qualify_readout=True)


def test_verification_refuses_before_any_build_on_every_route_it_does_not_take(tmp_path):
    """`policy_from_lean` decides from the source alone, before ForShor is built (no checkout is given, and none is needed)."""
    text = source(SLICED + "def submittedPrimitive : Shor.PrimitiveSynthesis := .adaptiveB3\n",
                  head=HEAD + "import ForShor.ShorVerification.Framework.PrimitiveSynthesis\n")
    with pytest.raises(intake_v2.Refused, match="R:sliced-primitive"):
        intake_v2.policy_from_lean(None, text, None, tmp_path, qualify_primitive=True)
    with pytest.raises(intake_v2.Refused, match="R:sliced-primitive"):
        intake_v2.policy_from_lean(None, source(SLICED), None, tmp_path, qualify_primitive=True)
    ptp = source(SLICED, namespace="PTPPolicySubmission")          # freeing:D4: accepted by the source reading, so the build is the next step
    with pytest.raises(RuntimeError, match="needs ForShor's build"):
        intake_v2.policy_from_lean(None, ptp, None, tmp_path)


def test_a_compiled_export_that_names_a_refused_option_is_refused_by_name():
    """Defence in depth after the lexical gate: the export must not carry what the file cannot declare beside the option."""
    intake_v2.check_sliced_beside({"schema": "forshor.policy-submission/v1", "submitted_readout": "coherent"})
    intake_v2.check_sliced_beside(None)
    # freeing:D1, D2, D5 -- the hybrid's keys, a driver and catalyticB2 are priced under the option
    for key in (intake_v2.COMPARATOR_KEY, intake_v2.AQFT_KEY, "hybrid"):
        intake_v2.check_sliced_beside({key: {}})
    intake_v2.check_sliced_beside({intake_v2.PRIMITIVE_KEY: {"scope": "pp", "backend": "catalytic-b2"}})
    intake_v2.check_sliced_beside({intake_v2.PRIMITIVE_KEY: {"scope": "pp", "backend": "adaptive-b3"}})
    with pytest.raises(intake_v2.Refused, match="R:sliced-full-primitive"):
        intake_v2.check_sliced_beside({intake_v2.PRIMITIVE_KEY: {"scope": "pp", "backend": "kitaev"}})
    with pytest.raises(intake_v2.Refused, match="R:sliced-primitive"):
        intake_v2.check_sliced_beside({intake_v2.PRIMITIVE_KEY: {"scope": "ptp"}})
    with pytest.raises(intake_v2.Refused, match="R:sliced-leaf"):            # malformed: no ceiling
        intake_v2.check_sliced_beside({intake_v2.LEAF_KEY: {"form": "cma"}})
    with pytest.raises(intake_v2.Refused, match="R:sliced-leaf"):            # the signed-product leaf is not priced under it
        intake_v2.check_sliced_beside({intake_v2.LEAF_KEY: {"schema": "forshor.phase-leaf/v1", "form": "signed_product"}})
    intake_v2.check_sliced_beside({intake_v2.LEAF_KEY: {"schema": "forshor.phase-leaf/v1", "form": "rotations", "method": "fallback"}})
    intake_v2.check_sliced_beside({intake_v2.LEAF_KEY: {"schema": "forshor.phase-leaf/v1", "form": "cma", "max_error": "25e-5"}})
    step = {"schema": "forshor.full-run-selection/v1", "design": {"schema": "forshor.design-local/v1",
                                                                  "phase_product": {"step2": {"backend": "catalytic"}}}}
    with pytest.raises(intake_v2.Refused, match="R:sliced-phase-step"):
        intake_v2.check_sliced_beside({intake_v2.FULL_RUN_KEY: step})


# ---------------------------------------------------------------------------------------------------- the receipt
def publish(v, tmp_path):
    return intake_v2.publish_verification(v, login="tester", pull=1, url="http://unused", token="unused", workdir=tmp_path)


def test_a_receipt_must_carry_the_declaration_exactly_when_the_verified_source_declares_it(tmp_path, monkeypatch):
    monkeypatch.setattr(intake_v2, "request_json", lambda *a, **kw: pytest.fail("refused before any publisher request"))
    declared, plain = source(SLICED), source("")
    binding = intake_v2.sliced_binding(declared)
    for v in ({"leanSource": declared},                                                    # the receipt dropped it
              {"leanSource": plain, intake_v2.SLICED_KEY: binding},                        # the receipt invented it
              {"leanSource": declared, intake_v2.SLICED_KEY: {**binding, "sourceSha256": "0" * 64}},   # another file's hash
              {"leanSource": declared, intake_v2.SLICED_KEY: {**binding, "declaration": "other"}},
              {intake_v2.SLICED_KEY: binding}):                                           # and no source at all
        with pytest.raises(intake_v2.Refused, match="this bit-sliced adder result is not published: the receipt's localSlicedAddQualification"):
            publish(v, tmp_path)


def test_a_receipt_of_a_source_that_does_not_declare_it_is_not_asked_about_it(tmp_path, monkeypatch):
    """No declaration, no key: the publication gate reaches the checks it has always reached."""
    monkeypatch.setattr(intake_v2, "request_json", lambda *a, **kw: pytest.fail("no publisher request"))
    text = f"namespace PolicySubmission\ndef submittedDesign := .coherent\nend PolicySubmission\n"
    with pytest.raises(intake_v2.Refused, match="submittedDesign is not accepted"):
        publish({"leanSource": text}, tmp_path)


def test_the_publisher_refuses_the_declaration_beside_a_tree_or_a_compiled_hybrid_before_pricing(tmp_path, monkeypatch):
    monkeypatch.setattr(intake_v2, "request_json", lambda *a, **kw: pytest.fail("refused before any publisher request"))
    declared = source(SLICED)
    binding = intake_v2.sliced_binding(declared)
    # the compiled export names a driver the file does not declare: the sliced check names the pair before the binding gate does
    v = {"leanSource": declared, intake_v2.SLICED_KEY: binding, "printed": {intake_v2.AQFT_KEY: {}}}
    with pytest.raises(intake_v2.Refused):
        publish(v, tmp_path)


# ---------------------------------------------------------------------------------------------------- the request
@pytest.fixture(scope="module")
def policy_json():
    return json.loads(PP_POLICY.read_text())


@pytest.fixture(scope="module")
def eng():
    return engine.load()


def request_args():
    model = epoch.model_of()
    mirror = {"harness": "check_banded_policy", "widths": "exact", "verdict": "accepted", "recordSha256": "b" * 64,
              "claim": "policy-algebra-and-exact-widths",
              "ran": {"lean": model["lean"], "stoCommit": model["sto"]["commit"], "forshorPin": model["forshor"]["pin"]}}
    return dict(model=model, store=SimpleNamespace(stomirror=lambda *a: (mirror, None)), head_sha="a" * 40, pull_number=42,
                github_login="slicedfixture", run_id="9001", submitted_at="2026-11-23T12:00:00Z",
                evaluated_at="2026-11-23T12:01:00Z", archive_commit="c" * 40, accepted_ids=["a" * 40],
                evaluation_key="d" * 64, base_generation="1", number=1)


SHA = hashlib.sha256(b"a source").hexdigest()
SLICED_ARG = {"declaration": "slicedAdd", "sourceSha256": SHA}


def annotation(sha=SHA):
    return {"rule": "sliced-shifted-add-v1", "ruleSha256": "e" * 64, "declaration": "slicedAdd", "sourceSha256": sha,
            "savedT": 1.0, "savedClifford": 1, "savedCnot": 1, "perLevel": []}


@pytest.fixture
def fake_pricer(monkeypatch):
    """`price_views` and the panel builders replaced by doubles that record the call and carry the pricer's annotation."""
    calls = []

    def price_views(P, name, delta, boards, **kw):
        calls.append({"delta": delta, "boards": list(boards), "kw": kw})
        return {b: {"board": b, **({"slicedAdd": annotation()} if "sliced" in kw else {})} for b in boards}

    def panel_of(view, *, epoch, row_id, board, delta, verification):
        block = {"slicedAdd": view["slicedAdd"]} if "slicedAdd" in view else {}
        return {"board": board, "delta": delta, "fullRun": block if board == "full" else None,
                **({} if board == "full" else block)}

    monkeypatch.setattr(pricing, "price_views", price_views)
    monkeypatch.setattr(mapping, "panel_of", panel_of)
    monkeypatch.setattr(mapping, "row_of", lambda panel, **kw: {"name": kw["name"], "board": panel["board"]})
    return calls


def test_without_the_option_the_request_is_the_one_it_always_built(policy_json, fake_pricer):
    plain = request._build_request(policy_json, **request_args())
    none = request._build_request(policy_json, sliced=None, **request_args())
    assert plain == none
    assert [(c["delta"], tuple(c["boards"])) for c in fake_pricer[:4]] == [(d, ("pp", "full")) for d in mapping.DELTA_KEYS]
    assert all(c["kw"] == {} for c in fake_pricer), "no keyword at all: the exact call every earlier request made"
    assert "adder" not in plain["archive"] and set(plain["archive"]) == {"policyId", "runId", "pullRequestNumber", "acceptedIds"}
    assert all("slicedAdd" not in json.dumps(p) for p in plain["priced"])
    assert request.archive_adder_of(plain["priced"]) is None
    request.check_archive_adder(plain)


def test_the_declaration_reaches_every_delta_and_board_and_the_archive_axis_is_derived_from_the_panels(policy_json, fake_pricer):
    req = request._build_request(policy_json, sliced=SLICED_ARG, **request_args())
    assert len(fake_pricer) == 4 and all(c["kw"] == {"sliced": SLICED_ARG} and c["boards"] == ["pp", "full"] for c in fake_pricer)
    assert len(req["priced"]) == 8
    assert req["archive"]["adder"] == request.SLICED_ADDER == ap.ADDER_SLICED == "sliced"
    for item in req["priced"]:
        block = item["panel"]["fullRun"]["slicedAdd"] if item["board"] == "full" else item["panel"]["slicedAdd"]
        assert block["sourceSha256"] == SHA
    request.check_archive_adder(req)
    # it is the only key the option adds to the archive block
    assert set(req["archive"]) == {"policyId", "runId", "pullRequestNumber", "acceptedIds", "adder"}


def test_a_request_whose_panels_do_not_all_carry_the_annotation_is_refused(policy_json, fake_pricer, monkeypatch):
    real = mapping.panel_of

    def half(view, **kw):
        panel = real(view, **kw)
        if kw["board"] == "pp" and kw["delta"] == "3e-4":
            panel.pop("slicedAdd")
        return panel
    monkeypatch.setattr(mapping, "panel_of", half)
    with pytest.raises(ValueError, match="R:sliced-panels"):
        request._build_request(policy_json, sliced=SLICED_ARG, **request_args())


def test_a_pricer_that_priced_a_different_source_is_refused(policy_json, fake_pricer, monkeypatch):
    monkeypatch.setattr(pricing, "price_views", lambda P, name, delta, boards, **kw: {
        b: {"board": b, "slicedAdd": annotation("f" * 64)} for b in boards})
    with pytest.raises(ValueError, match="R:sliced-source"):
        request._build_request(policy_json, sliced=SLICED_ARG, **request_args())


def test_a_pricer_that_ignored_the_declaration_is_refused(policy_json, fake_pricer, monkeypatch):
    monkeypatch.setattr(pricing, "price_views", lambda P, name, delta, boards, **kw: {b: {"board": b} for b in boards})
    with pytest.raises(ValueError, match="R:sliced-unpriced"):
        request._build_request(policy_json, sliced=SLICED_ARG, **request_args())


def test_the_archive_key_cannot_be_forged_or_dropped(policy_json, fake_pricer):
    req = request._build_request(policy_json, sliced=SLICED_ARG, **request_args())
    dropped = json.loads(json.dumps(req))
    del dropped["archive"]["adder"]
    with pytest.raises(ValueError, match="needs its archive index key"):
        request.check_archive_adder(dropped)
    forged = json.loads(json.dumps(req))
    forged["archive"]["adder"] = "legacy"
    with pytest.raises(ValueError, match="not the adder style"):
        request.check_archive_adder(forged)
    plain = request._build_request(policy_json, **request_args()) if False else json.loads(json.dumps(req))
    for item in plain["priced"]:
        (item["panel"]["fullRun"] if item["board"] == "full" else item["panel"]).pop("slicedAdd")
    with pytest.raises(ValueError, match="records an adder style that no priced panel carries"):
        request.check_archive_adder(plain)
    bad = json.loads(json.dumps(req))
    bad["priced"][0]["panel"]["slicedAdd"]["declaration"] = "other"
    with pytest.raises(ValueError, match="R:sliced-form"):
        request.archive_adder_of(bad["priced"])


@pytest.mark.parametrize("kw, id_", [
    (dict(full_primitive={"backend": "adaptive-b3"}, pp_preparation=None), "R:sliced-full-primitive"),
    (dict(primitive="adaptiveB3"), "R:sliced-primitive"), (dict(fallback={"data": "fallback"}), "R:sliced-synthesis"),
    (dict(provider=SimpleNamespace(), hybrid=object()), "R:sliced-hybrid"),                       # freeing:D3: a tree is not itself refused
])
def test_the_request_refuses_the_pairs_by_name_before_pricing(policy_json, fake_pricer, kw, id_):
    with pytest.raises(ValueError, match=id_):
        request._build_request(policy_json, sliced=SLICED_ARG, **request_args(), **kw)
    assert fake_pricer == [], "nothing is priced for a refused request"


def test_the_request_prices_a_ptp_policy_alone_and_refuses_a_malformed_declaration(fake_pricer):
    # freeing:D4 -- a PhaseTripleProduct policy takes the option on its own board
    req = request._build_request(json.loads(PTP_POLICY.read_text()), sliced=SLICED_ARG, **request_args())
    assert all(c["boards"] == ["ptp"] and c["kw"] == {"sliced": SLICED_ARG} for c in fake_pricer[:4])
    assert req["archive"]["adder"] == "sliced"
    fake_pricer.clear()
    with pytest.raises(ValueError, match="R:sliced-ptp"):
        request._build_request(json.loads(PTP_POLICY.read_text()), sliced=SLICED_ARG, **request_args(), aqft={"schema": "forshor.aqft-driver/v1"})
    pp = json.loads(PP_POLICY.read_text())
    for bad in ({"declaration": "slicedAdd"}, {**SLICED_ARG, "extra": 1}, {**SLICED_ARG, "declaration": "x"},
                {**SLICED_ARG, "sourceSha256": "abc"}, "slicedAdd"):
        with pytest.raises(ValueError, match="R:sliced-form"):
            request._build_request(pp, sliced=bad, **request_args())
    assert fake_pricer == []


def test_the_coherent_and_measured_builders_pass_the_declaration_on_and_only_when_present(policy_json, monkeypatch):
    seen = []
    monkeypatch.setattr(request, "_build_request", lambda policy_json, **kw: seen.append(kw) or {})
    common = dict(model={}, store=None, head_sha="a" * 40, pull_number=1, github_login="t", run_id="1", submitted_at="", evaluated_at="",
                  archive_commit="", accepted_ids=[], evaluation_key="", base_generation="", number=0)
    request.build_request(policy_json, **common)
    request.build_request(policy_json, sliced=SLICED_ARG, **common)
    assert "sliced" not in seen[0] and seen[1]["sliced"] == SLICED_ARG


# ---------------------------------------------------------------------------------------------------- the archive
SRC_A, SRC_B, SRC_C, SRC_D = ("namespace PolicySubmission\n-- " + n + "\n" for n in "abcd")
HEAD_A, HEAD_B, HEAD_C, HEAD_D = "ab" * 20, "cd" * 20, "ef" * 20, "12" * 20


def verification(text, digest="d" * 16, created="2026-11-08T10:00:00Z"):
    return {"digest": digest, "mode": "pair", "board": "pp", "policy": {"bands": []}, "createdAt": created,
            "envelope": {"record": {"verdict": "accepted"}}, "leanSource": text, "leanSha256": ap.sha256(text)}


def plain(tmp_path):
    checkout = tmp_path / "archive"
    (checkout / ap.INDEX_PATH).parent.mkdir(parents=True)
    return checkout


def put(checkout, head, text, day, **kw):
    return ap.write_policy(checkout, verification(text, created=f"2026-11-{day}T10:00:00Z"), login="tester", pull=7, head_sha=head,
                           run_id="99", source=text, **kw)


def entry(checkout, head):
    return next(p for p in ap.read_index(checkout)["policies"] if p["policy_id"] == head)


def test_the_adder_axis_is_absent_for_the_legacy_price_and_an_entry_without_it_reads_as_legacy(tmp_path):
    assert ap.KIND_DEFAULT["adder"] is None and ap.AXIS_BOARD["adder"] == "all"
    checkout = plain(tmp_path)
    put(checkout, HEAD_A, SRC_A, "08")
    assert "adder" not in entry(checkout, HEAD_A) and ap.entry_kind(entry(checkout, HEAD_A))["adder"] is None
    assert ap._kind_text(dict(ap.KIND_DEFAULT)) == str({"readout": "coherent", "primitive": None, "design": None}), \
        "a refusal still reads as it always did"


def test_a_sliced_entry_records_the_axis_on_both_boards(tmp_path):
    checkout = plain(tmp_path)
    put(checkout, HEAD_A, SRC_A, "08", adder="sliced")
    e = entry(checkout, HEAD_A)
    assert e["adder"] == "sliced" and e["readout"] == "coherent" and e["boards"] == ["pp", "full"]
    assert ap.entry_kind(e)["adder"] == "sliced"


@pytest.mark.parametrize("first, second", [(None, "sliced"), ("sliced", None)])
def test_a_legacy_row_and_a_sliced_row_of_one_policy_and_readout_are_two_prices_not_a_repeat(tmp_path, first, second):
    checkout = plain(tmp_path)
    put(checkout, HEAD_A, SRC_A, "08", **({"adder": first} if first else {}))
    repeats = []
    assert put(checkout, HEAD_B, SRC_B, "09", duplicates=repeats, **({"adder": second} if second else {}), variant=(v := {})) is True
    assert v == {"boards": ["pp", "full"], "primitiveFrom": None}, "the two prices share no board: neither is a variant of the other"
    assert [r["policyId"] for r in repeats] == [], "your own other price is not even reported as a repeat"
    assert ("adder" in entry(checkout, HEAD_B)) is (second == "sliced")
    assert ("adder" in entry(checkout, HEAD_A)) is (first == "sliced")


def test_the_second_price_of_a_semiclassical_policy_is_not_a_repeat_either(tmp_path, monkeypatch):
    # As the archive holds them from before an order-finding design named its PhaseProduct entry: two first
    # submissions, each on both boards.
    checkout = plain(tmp_path)
    with monkeypatch.context() as before:
        before.setattr(ap, "order_finding_axes", lambda kind: [])
        put(checkout, HEAD_A, SRC_A, "08", readout="semiclassical")
        assert put(checkout, HEAD_B, SRC_B, "09", readout="semiclassical", adder="sliced") is True
    assert entry(checkout, HEAD_B)["boards"] == ["pp", "full"] and entry(checkout, HEAD_B)["adder"] == "sliced"
    # Now: each semiclassical row takes the PhaseProduct entry of its own price, and the second is still not a repeat.
    checkout = plain(tmp_path / "now")
    put(checkout, HEAD_A, SRC_A, "08")
    put(checkout, HEAD_B, SRC_B, "09", adder="sliced")
    put(checkout, HEAD_C, SRC_C, "10", readout="semiclassical", pp_entry=HEAD_A)
    with pytest.raises(ap.PPInputRefused, match="R:pp-input-missing"):
        put(checkout, HEAD_D, SRC_D, "11", readout="semiclassical", adder="sliced")
    planned = {}
    assert put(checkout, HEAD_D, SRC_D, "11", readout="semiclassical", adder="sliced", pp_entry=HEAD_B, variant=planned) is True
    assert planned["primitiveFrom"] == HEAD_B and entry(checkout, HEAD_D)[ap.PP_ENTRY_KEY] == HEAD_B
    assert entry(checkout, HEAD_D)["boards"] == ["full"] and entry(checkout, HEAD_D)["adder"] == "sliced"


def test_the_same_style_is_still_a_repeat_and_the_variant_rules_hold_within_a_style(tmp_path):
    checkout = plain(tmp_path)
    put(checkout, HEAD_A, SRC_A, "08", adder="sliced")
    before = (checkout / ap.INDEX_PATH).read_bytes()
    with pytest.raises(ap.DuplicatePolicy, match="already submitted"):
        put(checkout, HEAD_B, SRC_B, "09", adder="sliced")
    assert (checkout / ap.INDEX_PATH).read_bytes() == before, "the refused repeat wrote nothing"
    # the legacy side as well: a legacy repeat of a legacy row is refused though a sliced row exists between them
    checkout = plain(tmp_path / "two")
    put(checkout, HEAD_A, SRC_A, "08")
    put(checkout, HEAD_B, SRC_B, "09", adder="sliced")
    with pytest.raises(ap.DuplicatePolicy, match="already submitted"):
        put(checkout, HEAD_C, SRC_C, "10")
    # a sliced semiclassical row after a sliced coherent one is a full-board variant of THAT row, not of the legacy
    # one: it names that row as its PhaseProduct entry, and the legacy row is priced with another adder
    with pytest.raises(ap.PPInputRefused, match="R:pp-input-kind"):
        put(checkout, HEAD_C, SRC_C, "10", readout="semiclassical", adder="sliced", pp_entry=HEAD_A)
    v = {}
    assert put(checkout, HEAD_C, SRC_C, "10", readout="semiclassical", adder="sliced", variant=v, pp_entry=HEAD_B) is True
    assert v == {"boards": ["full"], "primitiveFrom": HEAD_B}


def test_the_archive_axis_is_refused_beside_what_the_sliced_price_does_not_compose_with(tmp_path):
    checkout = plain(tmp_path)
    for kw in ({"comparator": {"comparator": "x"}}, {"aqft": {"schema": ap.AQFT_SCHEMA}}, {"synthesis": {"data": "fallback"}}):
        with pytest.raises(ap.ArchiveRefused):
            put(checkout, HEAD_A, SRC_A, "08", adder="sliced", **kw)
    with pytest.raises(ap.ArchiveRefused, match="unknown adder style"):
        put(checkout, HEAD_A, SRC_A, "08", adder="legacy")
    assert ap.read_index(checkout)["policies"] == []
    # the sliced adder is a PhaseProduct and PhaseTripleProduct option; the archive records it beside a primitive too
    for board in ("pp", "ptp"):
        assert ap.plan_readout_variant({"policies": []}, digest="d", login="t", head_sha=HEAD_A, readout="coherent", adder="sliced", board=board) is None
    with pytest.raises(ap.ArchiveRefused, match="PhaseProduct entry"):
        ap.plan_readout_variant({"policies": []}, digest="d", login="t", head_sha=HEAD_A, readout="coherent", adder="sliced", board="full")
    # freeing:D4 -- beside anything else than the PhaseTripleProduct options (an aqft driver here) a ptp entry is still refused
    with pytest.raises(ap.ArchiveRefused):
        ap.plan_readout_variant({"policies": []}, digest="d", login="t", head_sha=HEAD_A, readout="coherent", adder="sliced", board="ptp",
                                aqft={"schema": ap.AQFT_SCHEMA})


def test_an_archived_sliced_entry_reruns_as_the_same_result_and_refuses_another(tmp_path):
    checkout = plain(tmp_path)
    put(checkout, HEAD_A, SRC_A, "08", adder="sliced")
    assert put(checkout, HEAD_A, SRC_A, "08", adder="sliced") is False
    with pytest.raises(ap.ArchiveRefused, match="already archived as a different result"):
        put(checkout, HEAD_A, SRC_A, "08")


def test_check_entry_admits_only_the_sliced_value(tmp_path):
    ap.check_entry({"adder": "sliced"})
    with pytest.raises(ap.ArchiveRefused, match="unknown adder style"):
        ap.check_entry({"adder": None})
    with pytest.raises(ap.ArchiveRefused, match="unknown adder style"):
        ap.check_entry({"adder": "legacy"})


def test_the_default_archive_call_is_byte_identical_to_what_the_archive_already_held(tmp_path):
    """A call that names no adder writes the entry it always wrote: no `adder` key, no `readout`, no `boards`."""
    a, b = plain(tmp_path / "a"), plain(tmp_path / "b")
    put(a, HEAD_A, SRC_A, "08")
    put(b, HEAD_A, SRC_A, "08", adder=None)
    assert (a / ap.INDEX_PATH).read_bytes() == (b / ap.INDEX_PATH).read_bytes()
    e = entry(a, HEAD_A)
    assert set(e) == {"policy_id", "digest", "mode", "board", "sha256", "path", "source"}


# ---------------------------------------------------------------------------------------------------- the starter
@pytest.fixture(scope="module")
def policies(eng):
    return eng.tables.Policy.from_json(json.loads(PP_POLICY.read_text())), eng.tables.Policy.from_json(json.loads(PTP_POLICY.read_text()))


def test_the_default_template_call_is_unchanged_and_the_opt_in_appends_the_one_declaration(policies):
    pp, ptp = policies
    default = ptt.template_text(pp, "ForShor")
    assert default == ptt.template_text(pp, "ForShor", None) == ptt.template_text(pp, "ForShor", None, sliced_add=False)
    assert "slicedAdd" not in default, "hosted intake builds the verifier's Lean text with this call"
    sliced = ptt.template_text(pp, "ForShor", sliced_add=True)
    assert sliced == default.replace("\nend PolicySubmission\n", ptt.SLICED_ADD_BLOCK + "\nend PolicySubmission\n")
    assert sliced.count("def slicedAdd") == 1 and ptt.SLICED_ADD_FORM == policy_source.SHIPPED_SLICED_FORM
    # the declaration the starter writes is the one the gate and the intake recognise, and nothing else changes
    policy_source.validate(sliced)
    assert policy_source.declared_sliced_add(sliced) is True and intake_v2.sliced_declared(sliced) is True
    policy_source.validate(default)
    assert policy_source.declared_sliced_add(default) is False
    # the scratch-negation template takes it as well, and a PhaseTripleProduct file has no such option
    assert "negation := .scratch" in ptt.template_text(pp, "ForShor", "scratch", sliced_add=True)
    assert ptt.template_text(ptp, "ForShor", sliced_add=True) == ptt.template_text(ptp, "ForShor")
    assert "slicedAdd" not in ptt.template_text(ptp, "ForShor", sliced_add=True)


def test_only_the_template_command_passes_the_opt_in():
    starter = EVAL / "starter" / "pack" / "starter.py"
    env = {"FORSHOR_STARTER_ENGINE": str(EVAL / "engine"), "PATH": "/usr/bin:/bin"}
    run = lambda path: subprocess.run([sys.executable, str(starter), "template", str(path)], capture_output=True, text=True, env=env)
    pp, ptp = run(PP_POLICY), run(PTP_POLICY)
    assert pp.returncode == 0, pp.stderr[-400:]
    assert pp.stdout.rstrip().endswith("def slicedAdd : Bool := true\n\nend PolicySubmission")
    policy_source.validate(pp.stdout)
    assert ptp.returncode == 0 and "slicedAdd" not in ptp.stdout and "namespace PTPPolicySubmission" in ptp.stdout
    # the function itself defaults to the legacy text: a programmatic call is unchanged
    code = ("import sys; sys.argv=['starter.py']; import starter; "
            f"a = starter.template(__import__('pathlib').Path({str(PP_POLICY)!r})); "
            f"b = starter.template(__import__('pathlib').Path({str(PP_POLICY)!r}), sliced_add=True); "
            "assert 'slicedAdd' not in a and 'slicedAdd' in b and b.startswith(a[:200]); print('ok')")
    probe = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, env=env, cwd=starter.parent)
    assert probe.stdout.strip() == "ok", probe.stderr[-400:]


def test_table_json_cannot_carry_the_option():
    assert {"slicedAdd", "sliced_add"} <= policy_options.DESIGN_KEYS
    policy = json.loads(PP_POLICY.read_text())
    for key in ("slicedAdd", "sliced_add"):
        for doc in ({**policy, key: True}, {"policies": [{**policy, key: True}]},
                    {**policy, "bands": [{**policy["bands"][0], key: True}, *policy["bands"][1:]]}):
            with pytest.raises(intake_v2.Refused, match=rf"table policy JSON cannot select.*{key}"):
                intake_v2.normalise(doc)


def test_the_vendored_pack_carries_the_overlay_and_the_gate_byte_for_byte():
    vendor = json.loads((EVAL / "starter" / "vendor" / "vendor.json").read_text())
    sources = {f["source"]: f["dest"] for f in vendor["files"]}
    assert sources["evaluation/export_v2/sliced_add_overlay.py"] == "export_v2/sliced_add_overlay.py"
    assert sources["scripts/ci/policy_source.py"] == "scripts/ci/policy_source.py"
    assert (EVAL / "export_v2" / "sliced_add_overlay.py").is_file()
