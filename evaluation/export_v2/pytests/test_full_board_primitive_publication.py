"""catalyticB2 on the full board publication: a full-board catalyticB2 result is published as `fullRun.primitive` (ranked first, fixed T) with
`archive.primitive`; the archive records its `fullPrimitive` axis with its T kind; the publisher publishes a qualified
receipt and refuses an unqualified or un-rederived one; adaptiveB3 is priced by its own rule (`full_board_b3`),
and where its sites exceed what the atlas certifies its request and publication name that bound (`R:kick-b3-atlas`).

WHAT IS REAL: the recorded compiled hybrid exports and the Lean sources ForShor compiled to print them (T1's fixtures,
`test_hybrid_publication`), the engine and every overlay. ADDED: the `submitted_primitive` key and the
`def submittedPrimitive ... := .catalyticB2` line (ForShor prints exactly this key for that line, `PolicyTests`; these
bytes were not printed by it). STOOD IN FOR: the STO mirror and the publisher, as in `test_hybrid_publication`.
"""
from __future__ import annotations

import copy
import json

import pytest

import _hybrid_support as S
import test_hybrid_publication as H
from test_hybrid_publication import ctx, publisher  # noqa: F401  (fixtures)

import archive_policy as ap
import intake_v2
from export_v2 import engine, full_board_primitive as fbp, mapping, readout_overlay, request

pytestmark = pytest.mark.slow
#: The template policy's catalyst preparation words (b2_prep_driver.py, the certified synthesiser), at its four (b, budget).
PREP = json.loads(__import__("gzip").decompress((H.DATA / "b2_preparation_template.json.gz").read_bytes()))


def words(ctx):  # noqa: F811
    from export_v2 import b2_preparation
    return b2_preparation.bind(PREP, S.template_policy())
B2 = {"schema": "forshor.primitive-selection/v1", "scope": "pp", "backend": "catalytic-b2"}
B3 = dict(B2, backend="adaptive-b3")
LINE = {"catalytic-b2": "def submittedPrimitive : Shor.PrimitiveSynthesis := .catalyticB2",
        "adaptive-b3": "def submittedPrimitive : Shor.PrimitiveSynthesis := .adaptiveB3"}
IMPORT = "import ForShor.ShorVerification.Framework.PrimitiveSynthesis\n"


def with_primitive(key, selection=B2, doc=None, text=None):
    doc = copy.deepcopy(doc or S.raw(key))
    doc["submitted_primitive"] = dict(selection)
    text = (text or H.source(key)).decode()
    if IMPORT not in text:
        first = text.index("import ")
        text = text[:first] + IMPORT + text[first:]
    body, tail = text.rsplit("\n\nend PolicySubmission", 1)
    return doc, (body + "\n" + LINE[selection["backend"]] + "\n\nend PolicySubmission" + tail).encode()


@pytest.fixture(scope="module")
def built(ctx):  # noqa: F811
    out = {}
    for key in ("B", "A"):
        doc, text = with_primitive(key)
        out[key] = (H.hybrid_request(ctx, key, doc=doc, text=text, pp_preparation=words(ctx)), H.hybrid_request(ctx, key))
    return out


def test_the_source_line_is_the_shipped_form(ctx):  # noqa: F811
    _doc, text = with_primitive("B")
    assert intake_v2.full_board_primitive_declared(text.decode()) == "catalyticB2"


@pytest.mark.parametrize("key", ["B", "A"])
def test_a_b2_hybrid_request_prices_its_1e2_full_panel_and_carries_its_key(built, key):
    """Fails if a full panel lacks the block, the row is not ranked on it, the key is missing, or a PP row moves."""
    req, plain = built[key]
    assert req["archive"]["primitive"] == B2 and req["archive"]["comparator"] == plain["archive"]["comparator"]
    assert "primitive" not in plain["archive"]
    full = [p for p in req["priced"] if p["board"] == "full"]
    assert [p["delta"] for p in full] == [mapping.HYBRID_DELTA]     # a hybrid's full row is priced at 1e-2 only
    assert sorted(p["delta"] for p in req["priced"] if p["board"] == "pp") == sorted(mapping.DELTA_KEYS)
    for p in full:
        block = p["panel"]["fullRun"]["primitive"]
        assert block["primitive"] == "catalyticB2" and block["mode"].startswith("full-board-primitive-hybrid-")
        assert (p["row"]["T"], p["row"]["qubits"]) == (block["T"], block["qubits"])
        assert set(block) == set(fbp.PANEL_KEYS) | {"catalyst", "budget", "timeline"}
    # The PhaseProduct row is repriced with B2 (the panel gains the standalone B2 block and ranks it); every
    # other number of the PhaseProduct panel is the plain one (the verification differs only in the source hash).
    bare = lambda p: {k: v for k, v in p["panel"].items() if k not in ("verification", "primitive")}  # noqa: E731
    pp = {p["delta"]: p for p in req["priced"] if p["board"] == "pp"}
    pp_plain = {p["delta"]: p for p in plain["priced"] if p["board"] == "pp"}
    for d, p in pp.items():
        assert bare(p) == bare(pp_plain[d])
        assert p["panel"]["primitive"]["primitive"] == "catalyticB2" and p["row"]["T"] == p["panel"]["primitive"]["rankedT"]
        # The row ranks the primitive's own Q; the panel's `qubits` stays the engine's number, labelled as a band policy's is
        # (a formula, never Lean-proved for a submission): the tree route carries the same label beside the primitive.
        assert p["row"]["qubits"] == p["panel"]["primitive"]["qubits"] != p["panel"]["qubits"]
        assert p["panel"]["qubitsLabel"] == engine.load().frontier.QUBITS_LABEL_PEAK
    assert pp["1e-2"]["row"]["T"] == 26478500
    full_plain = {p["delta"]: p for p in plain["priced"] if p["board"] == "full"}
    for p in full:
        strip = lambda f: {k: (H.price_of(v) if k == "hybrid" else v) for k, v in f.items() if k != "primitive"}  # noqa: E731
        assert strip(p["panel"]["fullRun"]) == strip(full_plain[p["delta"]]["panel"]["fullRun"])


def test_a_b2_reference_measured_request_is_published_too(ctx):  # noqa: F811
    """No hybrid: the measured reference run with B2 (the plain measured export of the same policy)."""
    doc, text = with_primitive("B", doc=intake_v2.without_comparator(S.raw("B")))
    pj = H.policy_json_of(ctx, doc)
    req = json.loads(json.dumps(request.build_measured_request(
        pj, compiled=doc, verifier_pin=readout_overlay.VERIFIER_PIN, lean_source=text, pp_preparation=words(ctx),
        **ctx["common"])))
    assert req["archive"]["primitive"] == B2 and "comparator" not in req["archive"]
    for p in req["priced"]:
        if p["board"] == "full":
            block = p["panel"]["fullRun"]["primitive"]
            assert block["mode"] == "full-board-primitive-reference-measured"
            assert p["row"]["T"] == block["T"]


def test_b3_on_a_hybrid_request_is_priced_by_its_own_rule(ctx):  # noqa: F811
    """A full-board adaptiveB3 request is priced by `full_board_b3`: on this hybrid census the probe sites exceed what the
    atlas certifies within delta/2, so the request names that bound; B2's preparation words are not B3's; the archive key
    of a B3 panel set is B3's selector."""
    doc, text = with_primitive("B", B3)
    with pytest.raises(ValueError, match="^R:kick-b3-atlas"):
        H.hybrid_request(ctx, "B", doc=doc, text=text)
    with pytest.raises(ValueError, match="reprice the PhaseProduct row of a catalyticB2 submission only"):
        H.hybrid_request(ctx, "B", doc=doc, text=text, pp_preparation=words(ctx))
    assert request.archive_primitive_of([{"board": "full", "panel": {"fullRun": {"primitive": {
        "primitive": "adaptiveB3", "backend": "adaptive-b3"}}}}]) == B3


def test_b2_without_its_preparation_words_is_refused(ctx):  # noqa: F811
    doc, text = with_primitive("B")
    with pytest.raises(ValueError, match="reprices its PhaseProduct row"):
        H.hybrid_request(ctx, "B", doc=doc, text=text)


def test_the_archive_key_rule(built):
    req, _ = built["B"]
    assert request.archive_primitive_of(req["priced"]) == B2
    partial = copy.deepcopy(req["priced"])
    extra = copy.deepcopy(next(p for p in partial if p["board"] == "full"))
    del extra["panel"]["fullRun"]["primitive"]
    partial.append(extra)
    with pytest.raises(ValueError, match="every full-run panel or on none"):
        request.archive_primitive_of(partial)


# ---------------------------------------------------------------- the archive axis (no engine)
def test_the_archive_records_the_full_primitive_axis_with_its_kind(tmp_path):
    entry = {"policy_id": "a" * 40, "fullPrimitive": "catalyticB2", "fullPrimitiveTKind": "deterministic"}
    assert ap.check_entry(dict(entry)) == entry
    with pytest.raises(ap.ArchiveRefused, match="never the same claim"):
        ap.check_entry({**entry, "fullPrimitiveTKind": "expectedAdaptive"})
    b3 = {"policy_id": "a" * 40, "fullPrimitive": "adaptiveB3", "fullPrimitiveTKind": "expectedAdaptive"}
    assert ap.check_entry(dict(b3)) == b3               # adaptiveB3's full-board T is an expectation, and says so
    with pytest.raises(ap.ArchiveRefused, match="never the same claim"):
        ap.check_entry({**b3, "fullPrimitiveTKind": "deterministic"})
    # catalyticB2 re-prices the PhaseProduct row at every delta as well as the full run: its axis is both boards.
    assert ap.KIND_DEFAULT["fullPrimitive"] is None and ap.AXIS_BOARD["fullPrimitive"] == "both"
    assert ap._kind_text(dict(ap.KIND_DEFAULT)) == str({"readout": "coherent", "primitive": None, "design": None})
    assert ap.variant_boards("pp", {**ap.KIND_DEFAULT, "fullPrimitive": "catalyticB2"}, ap.KIND_DEFAULT) == ["pp", "full"]


# ---------------------------------------------------------------- the publisher, end to end
def full_receipt(ctx, key, selection=B2, doc=None, text=None):  # noqa: F811
    if doc is None:
        doc, text = with_primitive(key, selection)
    v = H.receipt(ctx, key, doc=doc, text=text)
    if selection["backend"] == "catalytic-b2":
        v["localFullBoardPrimitivePreparation"] = PREP
    return json.loads(json.dumps(v))


def reference_measured():
    """Export B as the plain measured reference run with catalyticB2: no comparator in the export or in its source."""
    hybrid = b"def submittedComparator : Shor.ComparatorChoice := .hrsPPHybrid\n"
    text = H.source("B")
    assert text.count(hybrid) == 1
    return with_primitive("B", doc=intake_v2.without_comparator(S.raw("B")), text=text.replace(hybrid, b""))


def verified(ctx, monkeypatch, tmp_path, doc, text):  # noqa: F811
    """The receipt the verifier route itself writes (`verify_submission`, readout route) for this export and source.
    Stood in for: ForShor's build (it prints `doc`), the STO mirror and the B2 synthesiser (the recorded words)."""
    monkeypatch.setattr(intake_v2, "forshor_build", lambda *a, **kw: copy.deepcopy(doc))
    monkeypatch.setattr(intake_v2, "b2_preparation_result", lambda P: copy.deepcopy(PREP))
    v = intake_v2.verify_submission(None, lean_policy=text.decode(), login=H.LOGIN, tree=tmp_path,
                                    workdir=tmp_path / "verify", forshor_tree=tmp_path, qualify_readout=True,
                                    run_mirror_fn=lambda *a, **kw: {"record": {}}, log=lambda s: None)
    return json.loads(json.dumps(v))


MEASURED_B2 = {"reference": reference_measured, "hybrid": lambda: with_primitive("B")}


@pytest.mark.parametrize("case", sorted(MEASURED_B2))
def test_the_publisher_publishes_a_measured_b2_receipt_the_verifier_wrote(ctx, publisher, monkeypatch, tmp_path, case):  # noqa: F811
    """Fails if the verifier route and the publisher bind the readout evidence on different documents (one with the
    primitive's key, one without): every measured catalyticB2 receipt would then be refused at publication."""
    doc, text = MEASURED_B2[case]()
    v = verified(ctx, monkeypatch, tmp_path, doc, text)
    assert v["printed"]["submitted_primitive"] == B2 and v["localReadoutQualification"]["evidence"] is not None
    publisher.publish(v, tmp_path)
    payload = json.loads(json.dumps(publisher.sent[-1]))
    if case == "hybrid":
        req = H.hybrid_request(ctx, "B", doc=doc, text=text, pp_preparation=words(ctx))
    else:
        req = json.loads(json.dumps(request.build_measured_request(
            H.policy_json_of(ctx, doc), compiled=doc, verifier_pin=readout_overlay.VERIFIER_PIN, lean_source=text,
            pp_preparation=words(ctx), **ctx["common"])))
    assert payload["priced"] == req["priced"] and payload["archive"]["primitive"] == B2
    assert payload["submission"]["verification"]["readout"] == v["localReadoutQualification"]["evidence"]
    assert publisher.archived[-1]["full_primitive"] == "catalyticB2" and publisher.archived[-1]["readout"] == "semiclassical"


@pytest.mark.parametrize("case", sorted(MEASURED_B2))
def test_the_receipt_helper_is_the_verifier_routes_receipt(ctx, publisher, monkeypatch, tmp_path, case):  # noqa: F811
    """The receipts the publisher tests here are built from are the verifier route's own, byte for byte (the
    `publisher` fixture fixes the clock). Fails if `H.receipt` binds anything on another document than the verifier."""
    doc, text = MEASURED_B2[case]()
    assert full_receipt(ctx, "B", doc=doc, text=text) == verified(ctx, monkeypatch, tmp_path, doc, text)


@pytest.mark.parametrize("key", ["B", "A"])
def test_the_publisher_publishes_a_qualified_b2_result(ctx, built, publisher, tmp_path, key):  # noqa: F811
    """Fails if the publisher refuses the qualified receipt, prices it without the primitive, or archives no axis."""
    publisher.publish(full_receipt(ctx, key), tmp_path)
    payload = json.loads(json.dumps(publisher.sent[-1]))
    req, _ = built[key]
    assert payload["priced"] == req["priced"] and payload["archive"]["primitive"] == B2
    assert publisher.archived[-1]["full_primitive"] == "catalyticB2" and publisher.archived[-1]["primitive"] == "catalyticB2"


def test_the_publisher_refuses_an_unqualified_or_unrederived_primitive(ctx, publisher, tmp_path):  # noqa: F811
    v = full_receipt(ctx, "B")
    del v["localFullBoardPrimitiveQualification"]
    with pytest.raises(intake_v2.Refused, match="local only"):
        publisher.publish(v, tmp_path)
    v = full_receipt(ctx, "B")
    v["localFullBoardPrimitiveQualification"]["sourceSha256"] = "0" * 64
    with pytest.raises(intake_v2.Refused, match="re-derived"):
        publisher.publish(v, tmp_path)
    v = full_receipt(ctx, "B")
    del v["localFullBoardPrimitivePreparation"]
    with pytest.raises(intake_v2.Refused, match="R:b2-preparation"):
        publisher.publish(v, tmp_path)
    assert not publisher.sent


@pytest.mark.parametrize("case", ["reference", "hybrid"])
def test_the_publisher_prices_b3_with_its_own_rule_and_names_the_atlas_bound(ctx, publisher, monkeypatch, tmp_path,
                                                                            case):  # noqa: F811
    """.adaptiveB3 on a reference or hybrid run is priced by its own rule (`full_board_b3`), not refused for want of a
    derivation: the reference receipt binds that rule and is priced at publication, the hybrid's selection is priced at
    verification. These runs have more phase sites than the atlas certifies within delta/2, so the price is the atlas's
    refusal with its figures, and nothing is sent."""
    from export_v2 import full_board_b3 as fb3
    doc, text = MEASURED_B2[case]()
    doc = dict(doc, submitted_primitive=dict(B3))
    text = text.replace(LINE["catalytic-b2"].encode(), LINE["adaptive-b3"].encode())
    atlas = "R:kick-b3-atlas: [0-9]+ kick sites; the B3 atlas certifies at most"
    if case == "hybrid":        # the hybrid's selection is priced at verification (its one full row, at 1e-2)
        with pytest.raises(intake_v2.Refused, match=atlas):
            verified(ctx, monkeypatch, tmp_path, doc, text)
        return
    v = verified(ctx, monkeypatch, tmp_path, doc, text)
    assert v["localFullBoardPrimitiveQualification"]["pricingRule"] == fb3.RULE
    with pytest.raises(Exception, match=atlas):
        publisher.publish(v, tmp_path)
    assert not publisher.sent


# ---------------------------------------------------------------- B2 beside the coherent exponent-only design
#: The real coherent export with the exponent design `{ exponent := ⟨.catalytic, .exact⟩ }` (test_exponent_coherent_exports).
COHERENT_DESIGN = "coherent_exponent_cat_exact"


def coherent_design_receipt(ctx):  # noqa: F811
    import gzip
    import hashlib
    from export_v2 import canon
    doc = json.loads(gzip.decompress((H.DATA / f"{COHERENT_DESIGN}.json.gz").read_bytes()))
    text = gzip.decompress((H.DATA / f"{COHERENT_DESIGN}.Policy.lean.gz").read_bytes())
    doc, text = with_primitive(None, doc=doc, text=text)
    pj = H.policy_json_of(ctx, doc)
    v = {"schema": intake_v2.VERIFICATION_SCHEMA, "digest": canon.policy_digest(pj), "mode": pj["mode"], "board": "pp",
         "policy": pj, "printed": doc, "envelope": {"record": {}}, "model": ctx["model"], "login": H.LOGIN,
         "createdAt": H.AT, "forshor": H.forshor_of(ctx, intake_v2.without_full_run(intake_v2.without_primitive(doc))),
         "leanSource": text.decode(), "leanSha256": hashlib.sha256(text).hexdigest(),
         "localReadoutQualification": {"mode": "coherent", "evidence": None},
         "localFullBoardPrimitiveQualification": intake_v2.bind_full_board_primitive(doc, text.decode()),
         "localFullBoardPrimitivePreparation": PREP}
    return json.loads(json.dumps(v)), doc


def test_b2_beside_the_coherent_exponent_design_prices_both(ctx, publisher, tmp_path):  # noqa: F811
    """The publisher prices catalyticB2 WITH the declared coherent exponent design (one census, one division:
    `full_board_primitive.project_reference(design=...)`), at the design's delta, and archives the same design. Fails if
    the design is dropped from the B2 price (the panel would carry no `qft` block and the design-free B2 T)."""
    from export_v2 import engine, full_run_design
    v, doc = coherent_design_receipt(ctx)
    assert intake_v2.full_board_primitive_declared(v["leanSource"]) == "catalyticB2"
    assert intake_v2.coherent_design_declared(v["leanSource"])
    publisher.publish(v, tmp_path)
    payload = json.loads(json.dumps(publisher.sent[-1]))
    design = full_run_design.design_of(full_run_design.selection_of(intake_v2.without_primitive(doc)))
    assert publisher.archived[-1]["design"] == design and publisher.archived[-1]["full_primitive"] == "catalyticB2"
    full = {p["delta"]: p for p in payload["priced"] if p["board"] == "full"}
    at = full[mapping.DESIGN_DELTA]["panel"]["fullRun"]
    assert "qft" in at and at["primitive"]["mode"] == "full-board-primitive-reference-coherent"
    eng = engine.load()
    P = eng.tables.Policy.from_json(v["policy"]).with_widths("exact")
    res = eng.fullalg.price_full(P, 2048, mapping.DELTA_VALUES[mapping.DESIGN_DELTA], detail=True)
    with_design = json.loads(json.dumps(fbp.project_reference(P, res, B2, design=design, measured=False)))
    without = json.loads(json.dumps(fbp.project_reference(P, res, B2, measured=False)))
    assert (at["primitive"]["T"], at["primitive"]["qubits"]) == (with_design["T"], with_design["qubits"])
    assert with_design["T"] != without["T"] and at["primitive"]["catalyst"]["bFamilies"] is not None
    assert full[mapping.DESIGN_DELTA]["row"]["T"] == with_design["T"]
    for delta, p in full.items():                       # the other deltas are design-free, as for every design
        assert delta == mapping.DESIGN_DELTA or "qft" not in p["panel"]["fullRun"]


def test_b2_beside_a_driver_on_the_coherent_run_is_priced(ctx, publisher, tmp_path):  # noqa: F811
    """A driver beside B2 on the coherent run is priced (`aqft_primitive`'s coherent projection on the driver's coherent block):
    the panel's primitive is the driver's own coherent projection and the row ranks its T. Negative control: the same panel
    with a readout block beside it is not one this pipeline builds."""
    import hashlib
    v, _doc = coherent_design_receipt(ctx)
    v["printed"]["submitted_aqft_driver"] = {"schema": "forshor.aqft-driver/v1", "work": {"choice": "directCT", "t": 85}}
    v["localAqftQualification"] = {"driver": v["printed"]["submitted_aqft_driver"], "multiplication": "reference"}
    text = v["leanSource"]
    first = text.index("import ")
    text = text[:first] + "import ForShor.ShorVerification.Framework.AqftDriver\n" + text[first:]
    body, tail = text.rsplit("\n\nend PolicySubmission", 1)
    text = body + "\ndef submittedAqftDriver : Shor.AqftDriver := { work := .directCT 85 }\n\nend PolicySubmission" + tail
    v["leanSource"], v["leanSha256"] = text, hashlib.sha256(text.encode()).hexdigest()
    v["localFullBoardPrimitiveQualification"] = intake_v2.bind_full_board_primitive(v["printed"], text)
    publisher.publish(v, tmp_path)
    payload = json.loads(json.dumps(publisher.sent[-1]))
    full = {p["delta"]: p for p in payload["priced"] if p["board"] == "full"}
    at = full[mapping.DESIGN_DELTA]["panel"]["fullRun"]
    assert at["aqft"]["mode"] == "coherent-with-aqft-driver" and "readout" not in at
    assert at["primitive"]["mode"] == "full-board-primitive-aqft-reference-coherent"
    assert full[mapping.DESIGN_DELTA]["row"]["T"] == at["primitive"]["T"]
    with pytest.raises(ValueError, match="never on one panel"):
        mapping.ranked_price_of(dict(at, readout={}))


def test_a_hybrid_driver_beside_b2_is_no_longer_refused_on_the_request(ctx):  # noqa: F811
    """freeing:C1 -- on the hybrid the driver is its cuts, carved from the pool once, so the request builder no longer refuses
    the driver's key beside a full-board primitive with `R:exclusive` (the stand-in hybrid below fails later, in the pricer);
    a standalone primitive beside the hybrid is still refused first."""
    doc, text = with_primitive("B")
    driver = {"schema": "forshor.aqft-driver/v1", "work": {"choice": "directCT", "t": 85}}
    with pytest.raises(Exception) as caught:
        request._build_request(H.policy_json_of(ctx, doc), **ctx["common"], hybrid=object(), full_primitive=B2,
                               pp_preparation=words(ctx), aqft_hybrid=driver)
    assert "R:exclusive" not in str(caught.value)
    with pytest.raises(ValueError, match="hybrid"):
        request._build_request(H.policy_json_of(ctx, doc), **ctx["common"], hybrid=object(), primitive=B2,
                               aqft_hybrid=driver)


def test_a_pricer_refusal_is_reported_as_a_refusal(ctx, publisher, tmp_path, monkeypatch):  # noqa: F811
    """A pricer's named refusal (`R:<id>: ...`) raised while the publisher prices is the submitter's `Refused`, not a
    crash of the publish job; any other error is still the job's own failure."""
    def named(*a, **k):
        raise fbp.PrimitiveRefused("R:primitive-global-synthesis: stand-in")
    monkeypatch.setattr(request, "build_hybrid_request", named)
    with pytest.raises(intake_v2.Refused, match="R:primitive-global-synthesis") as caught:
        publisher.publish(full_receipt(ctx, "B"), tmp_path)
    assert caught.value.stage == "format" and not publisher.sent

    def broken(*a, **k):
        raise ValueError("an internal inconsistency")
    monkeypatch.setattr(request, "build_hybrid_request", broken)
    with pytest.raises(ValueError, match="internal inconsistency"):
        publisher.publish(full_receipt(ctx, "B"), tmp_path)
