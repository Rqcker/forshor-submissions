"""A tree submission's publication seam: the verification record, its re-check, and the publish request built from it.

Short seam checks (no Lean, no STO run): the record comes from `verify.verify` with a scripted lake and a policy-check
envelope written for the bands, so every number in the request is the real pricing. The request is the one
`intake_v2.publish_tree_verification` sends (the network stood in for: `published`). `TREE_PUBLISH_OUT=path` also writes
it, for a site-side round trip.
"""
from __future__ import annotations

import copy
import hashlib
import json
import os
import sys
from pathlib import Path

import pytest

EVALUATION = Path(__file__).resolve().parents[2]
REPO = EVALUATION.parent
for p in (EVALUATION, REPO):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

from tree_route import publish, starter, verify  # noqa: E402
from tree_route.tests.test_tree_route import FakeLake, document, fixture  # noqa: E402


def envelope_for(policy_json, model):
    """A policy-check envelope accepting `policy_json` at `model` (`export_v2.evidence.stomirror_from_envelope`'s shape)."""
    from export_v2.canon import policy_digest
    h = hashlib.sha256(json.dumps(policy_json, sort_keys=True).encode()).hexdigest()
    return {"schema": "forshor.mirror-evidence/v1", "harness": "check_banded_policy", "policyDigest": policy_digest(policy_json),
            "policyFile": {"sha256": h},
            "record": {"verdict": "accepted", "widths_rule": "exact", "target_width": model["n"], "mode": policy_json["mode"],
                       "bands": [{"threshold": b["threshold"], "k": b["k"]} for b in policy_json["bands"]], "policy_sha256": h},
            "tree": {"lean": model["lean"], "forshorPin": model["forshor"]["pin"], "stoBase": model["sto"]["commit"][:7]}}


def board_tables_field(rule=None):
    """`board_tables` as ForShor's TreePolicyMain prints it, for a palette of point rule `rule` (default general)."""
    from export_v2 import point_rule
    return {"point_rule": rule or point_rule.GENERAL, "theorem": point_rule.BOARD_TABLES,
            "statement": point_rule.BOARD_TABLES_STATEMENT,
            "checks": "every band's table passes STO's per-table contract without validPoint?"}


def evidence_for(raw, policy_json, model, out_dir):
    """The palette's evidence as `verify.bands_evidence` builds it: ForShor's kernel record for every palette, dyadic or
    not (`evidence.tree_general_envelope`, with the pin files of an STO tree at the model's pins written to a scratch
    directory)."""
    from export_v2 import evidence, point_rule, tree_overlay
    from export_v2.readout_overlay import VERIFIER_PIN
    from tree_route import lean_modules
    sto = Path(out_dir) / "sto"
    sto.mkdir(parents=True, exist_ok=True)
    (sto / "lean-toolchain").write_text(model["lean"] + "\n")
    (sto / "lake-manifest.json").write_text(json.dumps({"packages": [{"name": "ForShor", "rev": model["forshor"]["pin"]}]}))
    (sto / "PROVENANCE.md").write_text(f"upstream `main` at `{model['sto']['commit'][:7]}`\n")
    source = lean_modules.widths_source(2048, tree_overlay.width_code(raw, 2048))
    rule = point_rule.policy_rule(policy_json)
    kernel = point_rule.tree_kernel_block(board_tables_field(rule), VERIFIER_PIN,
                                          hashlib.sha256(source.encode()).hexdigest(), rule)
    return evidence.tree_general_envelope(policy_json, sto, Path(out_dir) / "evidence", kernel)


def tree_source(raw, imports=(), declarations=()):
    """The source of the tree `raw`, with the selector declarations (and the framework imports they need) a submission
    adds before `end TreePolicySubmission`."""
    text = starter.template(raw)
    anchor = "import ForShor.ShorVerification.Submission.Decide\n"
    text = text.replace(anchor, anchor + "".join(f"import {m}\n" for m in imports), 1)
    body, tail = text.rsplit("\nend TreePolicySubmission", 1)
    return (body + "\n".join(("", *declarations, "")) + "\nend TreePolicySubmission" + tail)


def record_for(tmp_path, raw, extra_doc=None, source=None, printed=None):
    """The verification record of `raw`. The scripted lake prints `printed` (a document ForShor printed) when given, else the
    tree's own data with `extra_doc`'s keys and the palette's `board_tables`."""
    from export_v2 import epoch, point_rule
    model = epoch.model_of()
    if printed is not None:
        doc = copy.deepcopy(printed)
    else:
        doc = dict(document(raw), **(extra_doc or {}))
        doc["board_tables"] = board_tables_field(point_rule.policy_rule(publish.policy_json_of(raw)))
    lake = FakeLake(tmp_path / "tree", doc)
    source = (source or starter.template(raw)).encode("utf-8")
    v = verify.verify(source, forshor_tree=None, workdir=tmp_path / "work", lake=lake,
                      mirror_fn=lambda policy_json, *a, **k: evidence_for(raw, policy_json, model, tmp_path / "mirror"))
    v.update(login="someone", model=model, createdAt="2026-12-01T00:00:00Z")
    return v, model


HEAD = "ab" * 20
AT = "2026-12-01T00:00:00Z"


def published(v, model, monkeypatch, **kw):
    """`(request, archive axes)` of a tree record published through `intake_v2.publish_tree_verification`, the real
    publication function, with only the network stood in for: the publisher's state and the ledger's write (as the band
    policies' publication tests do)."""
    import intake_v2
    from export_v2 import canon
    sent, archived = [], []

    def request_json(url, token, payload=None):
        if url.endswith("/v2/state"):
            return {"epoch": canon.epoch_of(model), "model": model, "baseGeneration": "1", "nextNumbers": {"someone": 1},
                    "completedEvaluations": {}, "submissionIds": [], "publication": {"updatedAt": AT, "snapshotId": "s" * 64}}
        sent.append(payload)
        return {"snapshotId": "n" * 64, "published": True}

    def write(record, check=None, **axes):
        archived.append(axes)
        return {"path": "p", "commit": "e" * 40, "added": True, "duplicates": [], "primitiveFrom": None,
                "boards": ["full", "pp"]}

    monkeypatch.setattr(intake_v2, "request_json", request_json)
    monkeypatch.setattr(intake_v2, "_now", lambda: AT)
    intake_v2.publish_tree_verification(v, login="someone", pull=7, url="http://publisher.invalid", token="t",
                                        head_sha=HEAD, run_id="1", archive_commit="e" * 40, archive_write=write,
                                        qualified_in_run=True, log=lambda s: None, **kw)
    return json.loads(json.dumps(sent[-1])), archived[-1]


def request_of(v, model, monkeypatch):
    return published(v, model, monkeypatch)[0]


@pytest.mark.slow
@pytest.mark.engine
def test_a_tree_record_that_carries_a_summary_publishes_and_one_with_a_broken_summary_is_refused(tmp_path, monkeypatch):
    """The summary rides in the tree's record like a band policy's (`verify.verify(summary=...)`); the same consistency rule as the band route's
    (`intake_v2.publish_verification`) holds it: all three keys, the text within the rules, the hash and byte count equal to it."""
    import intake_v2
    raw = fixture("ref_mixed")["raw"]
    v, model = record_for(tmp_path, raw)
    text = "A summary for the tree.\n"
    v.update(summarySource=text, summarySha256=hashlib.sha256(text.encode()).hexdigest(), summaryBytes=len(text.encode()))
    req, _ = published(v, model, monkeypatch)
    assert req["priced"], "a tree that carries its summary is published"
    broken = dict(v, summarySha256="0" * 64)
    with pytest.raises(intake_v2.Refused, match="summary"):
        published(broken, model, monkeypatch)
    partial = {k: x for k, x in v.items() if k != "summaryBytes"}
    with pytest.raises(intake_v2.Refused, match="summary"):
        published(partial, model, monkeypatch)


@pytest.mark.slow
@pytest.mark.engine
def test_a_tree_record_is_publishable_and_its_request_ranks_its_numbers(tmp_path, monkeypatch):
    raw = fixture("ref_mixed")["raw"]
    v, model = record_for(tmp_path, raw)
    assert v["status"] == "success" and v["publishable"], v.get("detail")
    req = request_of(v, model, monkeypatch)
    assert {(p["board"], p["delta"]) for p in req["priced"]} == {(b, d) for b in ("pp", "full")
                                                                for d in ("1e-2", "3e-4", "1e-4", "1e-6")}
    pp = next(p for p in req["priced"] if p["board"] == "pp" and p["delta"] == "1e-2")
    rec = fixture("ref_mixed")["recorded"]
    assert pp["row"]["T"] == rec["priced"][0]["T"] and pp["row"]["qubits"] == rec["qubits"] == 4213
    assert pp["panel"]["qubitsLabel"].startswith("live-qubit peak (kernel-checked")
    assert pp["panel"]["tree"]["root"]["kind"] == "node" and pp["row"]["trust"]["stoMirror"] == "accepted"
    # a dyadic palette is the kernel's too, never STO's band-ladder threshold rule
    assert v["envelope"]["harness"] == "forshor_tree_check"
    assert pp["panel"]["verification"]["stoMirror"]["pointRule"] == "dyadic-sto"
    full = next(p for p in req["priced"] if p["board"] == "full" and p["delta"] == "1e-2")
    assert "kernel-checked" in full["panel"]["fullRun"]["qubitsLabel"] and full["panel"]["fullRun"]["toffoli"] > 0
    # the full board's Q is the balanced circuit's, proved for this tree (TreePolicyFullQubits.fullQubits)
    proof = full["panel"]["tree"]["fullQubitsProof"]
    assert proof["theorem"] == "TreePolicyFullQubits.fullQubits" and proof["extra"] == 416
    assert full["panel"]["fullRun"]["qubits"] == 4095 + 8795 + 416 == 13306
    assert "fullQubitsProof" not in pp["panel"]["tree"]
    assert set(full["panel"]["fullRun"]["crossChecks"]) == {"leanGridLeaf", "literalLean", "forshorScanIr"}
    assert full["row"]["qubits"] == full["panel"]["fullRun"]["qubits"]
    if os.environ.get("TREE_PUBLISH_OUT"):
        Path(os.environ["TREE_PUBLISH_OUT"]).write_text(json.dumps({"tree": req, "band": band_request(model)}))


@pytest.mark.slow
@pytest.mark.engine
def test_the_panel_refuses_a_proof_module_that_states_another_peak_than_the_one_it_prices(tmp_path, monkeypatch):
    """The module's extra must be the priced peak's: the publisher builds the label from the module it was handed, and a
    module that states another extra is refused, never labelled."""
    from export_v2 import pp_provider
    raw = fixture("ref_mixed")["raw"]
    v, model = record_for(tmp_path, raw)
    seen = []
    real = pp_provider.TreeProvider.panel

    def other(self, view, **kw):
        self.proofs = {**self.proofs, "fullQubits": {**self.proofs["fullQubits"], "extra": self.proofs["fullQubits"]["extra"] + 1}}
        seen.append(1)
        return real(self, view, **kw)

    monkeypatch.setattr(pp_provider.TreeProvider, "panel", other)
    with pytest.raises(ValueError, match="proof module states extra"):
        published(v, model, monkeypatch)
    assert seen


def band_request(model):
    """The publish request of the tree's bands as a band policy, at the same epoch: the rows a tree ranks among."""
    from export_v2 import request
    from export_v2.evidence import EvidenceStore
    policy = publish.policy_json_of(fixture("ref_mixed")["raw"])
    head = "cd" * 20
    return request.build_request(policy, model=model, store=EvidenceStore(envelope=envelope_for(policy, model)),
                                 head_sha=head, pull_number=8, github_login="other", run_id="2",
                                 submitted_at="2026-11-30T00:00:00Z", evaluated_at="2026-11-30T00:00:00Z",
                                 archive_commit="0" * 40, accepted_ids=[head], number=1, evaluation_key="f" * 64,
                                 base_generation="")


@pytest.mark.slow
@pytest.mark.engine
def test_a_non_dyadic_tree_publishes(tmp_path, monkeypatch):
    raw = fixture("anneal_free_min_qt")["raw"]
    v, model = record_for(tmp_path, raw)
    assert v["status"] == "success" and v["claim"]["pointRule"] == "general-kernel"
    assert v["envelope"]["harness"] == "forshor_tree_check"
    pp = request_of(v, model, monkeypatch)["priced"][0]
    assert pp["panel"]["verification"]["stoMirror"]["pointRule"] == "general-kernel"
    assert pp["row"]["qubits"] == fixture("anneal_free_min_qt")["recorded"]["qubits"]


@pytest.mark.slow
@pytest.mark.engine
def test_a_proved_q_without_its_proof_module_is_refused(tmp_path):
    """Negative control: the row presents the PhaseProduct board's Q as kernel-checked, so a record without the module
    that proves it, or whose module states another number, is refused by name."""
    from export_v2.evidence import EvidenceStore
    v, model = record_for(tmp_path, fixture("ref_mixed")["raw"])
    store = EvidenceStore(envelope=v["envelope"])
    bare = copy.deepcopy(v)
    del bare["qubitsProof"]
    with pytest.raises(publish.TreeRefused, match="proof module"):
        publish.check_record(bare, model=model, store=store)
    other = copy.deepcopy(v)
    other["qubitsProof"]["extra"] -= 1
    with pytest.raises(publish.TreeRefused, match="does not state"):
        publish.check_record(other, model=model, store=store)
    no_full = copy.deepcopy(v)
    del no_full["fullQubitsProof"]
    with pytest.raises(publish.TreeRefused, match="full-board Q"):
        publish.check_record(no_full, model=model, store=store)
    other_full = copy.deepcopy(v)
    other_full["fullQubitsProof"]["extra"] += 1
    with pytest.raises(publish.TreeRefused, match="does not state"):
        publish.check_record(other_full, model=model, store=store)
    no_evidence = copy.deepcopy(v)
    with pytest.raises(publish.TreeRefused, match="policy-check evidence"):
        publish.check_record(no_evidence, model=model, store=EvidenceStore(envelope=None))


def test_the_kernel_record_names_the_palette_s_own_point_rule():
    """A tree's palette is the kernel's whatever its points; the record must name the palette's own rule."""
    from export_v2 import point_rule
    pin, sha = "a" * 40, "b" * 64
    for rule in (point_rule.DYADIC, point_rule.GENERAL):
        assert point_rule.tree_kernel_block(board_tables_field(rule), pin, sha, rule)["theorems"] == \
            list(point_rule.TREE_THEOREMS)
    with pytest.raises(point_rule.PointRuleError, match="point rule"):
        point_rule.tree_kernel_block(board_tables_field(point_rule.GENERAL), pin, sha, point_rule.DYADIC)
    with pytest.raises(point_rule.PointRuleError, match="no board_tables"):
        point_rule.tree_kernel_block(None, pin, sha, point_rule.DYADIC)



@pytest.mark.slow
@pytest.mark.engine
def test_the_re_check_and_the_request_ignore_the_telemetry_key(tmp_path, monkeypatch):
    """`telemetry` (the per-stage peaks, `verify.verify`) is data: a record with it, without it (every record verified before it existed) and with other
    figures publishes the same request."""
    from export_v2.evidence import EvidenceStore
    raw = fixture("ref_mixed")["raw"]
    v, model = record_for(tmp_path, raw)
    assert v["telemetry"]["stages"]["kernel"]["peakTotalMiB"] == 1001                      # the scripted lake's figure
    older = {k: x for k, x in v.items() if k != "telemetry"}
    other = dict(v, telemetry={"capMiB": 1, "leanMemoryMiB": 1, "stages": {}, "extra": [1, 2, 3]})
    for record in (v, older, other):
        publish.check_record(record, model=model, store=EvidenceStore(envelope=record["envelope"]))
    requests = [request_of(r, model, monkeypatch) for r in (v, older, other)]
    for r in requests:
        r["evaluation"].pop("evaluatedAt")                                                  # the wall clock of the call
    assert requests[0] == requests[1] == requests[2]


@pytest.mark.slow
@pytest.mark.engine
def test_a_record_verified_with_the_earlier_widths_text_still_publishes(tmp_path, monkeypatch):
    """The widths module gained `set_option maxRecDepth` (large trees overran the default limit). A record already verified with
    the text before that change (its source, its hash and the palette's kernel record all name that text) must still be
    accepted, and a record whose source is neither text must still be refused."""
    from export_v2.evidence import EvidenceStore
    from tree_route import lean_modules
    raw = fixture("ref_mixed")["raw"]
    current = lean_modules.widths_source
    with monkeypatch.context() as m:                       # the record as the verifier produced it before the change
        m.setattr(lean_modules, "widths_source", lambda n, code, legacy=True: current(n, code, legacy=True))
        old, model = record_for(tmp_path / "old", raw)
    assert "maxRecDepth" not in old["widthsProof"]["source"]
    publish.check_record(old, model=model, store=EvidenceStore(envelope=old["envelope"]))
    new, model = record_for(tmp_path / "new", raw)
    assert "maxRecDepth" in new["widthsProof"]["source"]
    publish.check_record(new, model=model, store=EvidenceStore(envelope=new["envelope"]))
    other = copy.deepcopy(old)
    other["widthsProof"]["source"] += "\n-- tampered\n"
    other["widthsProof"]["sha256"] = hashlib.sha256(other["widthsProof"]["source"].encode()).hexdigest()
    with pytest.raises(publish.TreeRefused, match="widths"):
        publish.check_record(other, model=model, store=EvidenceStore(envelope=other["envelope"]))


@pytest.mark.slow
@pytest.mark.engine
def test_the_axiom_report_is_re_checked_at_publication(tmp_path):
    """`check_record` read the report's KEYS only: a record with `sorryAx` on a module, a malformed value or no `docBinding` was accepted. It now holds
    the report to `verify.check_axioms`, the check the verifier made, and every record that check lets through is still accepted."""
    from export_v2.evidence import EvidenceStore
    raw = fixture("ref_mixed")["raw"]
    v, model = record_for(tmp_path, raw)

    def check(record):
        return publish.check_record(record, model=model, store=EvidenceStore(envelope=record["envelope"]))

    def mutated(change):
        record = copy.deepcopy(v)
        change(record["axioms"], record)
        return record

    def refused(change, stage="axioms", match=None):
        with pytest.raises(publish.TreeRefused, match=match) as caught:
            check(mutated(change))
        assert caught.value.stage == stage, caught.value

    assert check(v)["raw"] == raw                                                    # the record as the verifier wrote it
    refused(lambda a, r: a.__setitem__("TreePolicyWidths.widths", ["propext", "sorryAx"]), match="sorryAx")
    refused(lambda a, r: a.__setitem__("TreePolicyFullQubits.fullQubits", ["Lean.ofReduceBool"]), match="ofReduceBool")
    refused(lambda a, r: a.__setitem__("Other.thm", ["Lean.trustCompiler"]), match="trustCompiler")        # a key beyond the required ones
    refused(lambda a, r: a.pop("TreePolicyAudit.docBinding"), match="docBinding")
    for bad in ("propext", None, [["propext"]], [1], {"propext": 1}):
        refused(lambda a, r, bad=bad: a.__setitem__("TreePolicyAudit.docBinding", bad), match="malformed")
    refused(lambda a, r: r.__setitem__("axioms", ["TreePolicyAudit.docBinding"] + [k for k in a]), match="malformed")
    # earlier refusals keep their stage: the qubit, width and full-qubit keys are still reported by their own stage first
    refused(lambda a, r: a.pop("TreePolicyQubits.qubits"), stage="qubits")
    refused(lambda a, r: a.pop("TreePolicyWidths.widths"), stage="widths")
    refused(lambda a, r: a.pop("TreePolicyFullQubits.fullQubits"), stage="full-qubits")
    # controls: what is still accepted
    check(mutated(lambda a, r: a.__setitem__("TreePolicyAudit.docBinding", [])))                   # no axioms at all
    check(mutated(lambda a, r: a.__setitem__("TreePolicyAudit.docBinding", ["propext", "Quot.sound", "Classical.choice"])))      # any order
    check(mutated(lambda a, r: a.__setitem__("Extra.theorem", ["propext"])))                       # an extra key on allowed axioms
    check(mutated(lambda a, r: r.update(unknownKey=[1, 2], stages={**r["stages"], "x": 1.5})))     # an unknown top-level key


# ---------------------------------------------------------------------------------------------- the ancilla-free tree (COMPAT A5)

SHAVE_DATA = EVALUATION / "export_v2" / "pytests" / "data" / "shave"


SHAVE_DECL = ("def submittedOverflow : Shor.OverflowMode := .shave",)


def offer_shave(monkeypatch, boards):
    """The pin's `.shave` boards (`policy_source.shave_boards`), on every loaded copy of the gate module."""
    import scripts.ci.policy_source  # noqa: F401
    for name, module in list(sys.modules.items()):
        if name.endswith("policy_source") and hasattr(module, "shave_boards"):
            monkeypatch.setattr(module, "shave_boards", lambda: frozenset(boards))


def shave_record(tmp_path, name, monkeypatch):
    """The verification record of a printed ancilla-free tree document, its source declaring `.shave` (verified at a pin
    that offers it)."""
    doc = json.loads((SHAVE_DATA / f"{name}.json").read_text())
    source = tree_source(doc["raw"], imports=("ForShor.ShorVerification.Framework.OverflowMode",), declarations=SHAVE_DECL)
    out = record_for(tmp_path, doc["raw"], printed=doc, source=source)
    offer_shave(monkeypatch, ())
    return out


@pytest.mark.engine
@pytest.mark.parametrize("name, board_q", [("dl10_tree_template_j5_semiclassical", 4096)])
def test_a_shave_tree_record_names_its_policy_and_board_and_waits_for_the_pin(tmp_path, monkeypatch, name, board_q):
    """The ancilla-free tree's verification record carries what publication re-checks (policy, point rules, the bound
    prices at delta 1e-2 only); publication refuses it by `R:shave-pending` while the pin does not offer `.shave` on the
    tree, and by `R:shave-tree-palette` once it does, until the shave tree document prints `board_tables`."""
    import intake_v2
    v, model = shave_record(tmp_path, name, monkeypatch)
    assert v["status"] == "success", (v.get("phase"), v.get("detail"))
    assert v["route_variant"] == "shave" and v["publishable"] is False
    assert v["policy"] == publish.policy_json_of(v["printed"]["raw"]) and v["pointRules"]
    assert list(v["shave"]["prices"]) == ["1e-2"] and v["shave"]["prices"]["1e-2"]["qubits"] == board_q
    with pytest.raises(intake_v2.Refused, match="R:shave-pending"):
        published(v, model, monkeypatch)
    offer_shave(monkeypatch, {"pp", "full"})
    with pytest.raises(intake_v2.Refused, match="R:shave-tree-palette"):
        published(v, model, monkeypatch)


@pytest.mark.engine
def test_a_shave_tree_record_is_re_checked_from_nothing_it_claims(tmp_path, monkeypatch):
    from export_v2 import epoch
    v, model = shave_record(tmp_path, "dl10_tree_template_j5_semiclassical", monkeypatch)
    store = type("S", (), {"stomirror": staticmethod(lambda *a: (None, "no envelope"))})()
    checked = publish.check_shave_record(v, model=model, store=store, need_palette=False)
    assert checked["provider"].route == "shave" and checked["prices"] == v["shave"]["prices"]
    for broken in (lambda d: d["shave"]["prices"]["1e-2"].update(qubits=4097),
                   lambda d: d["shave"]["prices"].update({"3e-4": d["shave"]["prices"]["1e-2"]}),
                   lambda d: d.update(digest="0" * 64),
                   lambda d: d.update(policy={"mode": "x"}),
                   lambda d: d.update(route_variant=None)):
        bad = copy.deepcopy(v)
        broken(bad)
        with pytest.raises(publish.TreeRefused):
            publish.check_shave_record(bad, model=epoch.model_of(), store=store, need_palette=False)
    with pytest.raises(publish.TreeRefused, match="R:shave-tree-palette"):
        publish.check_shave_record(v, model=model, store=store)


@pytest.mark.engine
def test_a_shave_tree_is_held_to_the_board_rules(tmp_path, monkeypatch):
    # the lane's DL11 sample tree is not on exact widths: the board refuses it as it refuses a grow tree
    v, _ = shave_record(tmp_path, "dl11_sample_tree_hybrid_measured", monkeypatch)
    assert (v["status"], v["phase"]) == ("refused", "board") and "widthRule := .exact" in v["detail"]


@pytest.mark.engine
def test_a_dl18_shave_tree_with_board_tables_carries_its_palette_evidence_and_publishes(tmp_path, monkeypatch):
    """COMPAT A5 (M6w): DL18's shave tree document prints `board_tables`, so the record carries the palette's envelope (the
    kernel block binds the printed circuit: a shave tree builds no widths module) and publication re-checks it and
    proceeds; a record whose palette names another circuit is refused."""
    import gzip
    import intake_v2
    from export_v2.evidence import EvidenceStore
    doc = json.loads(gzip.decompress((SHAVE_DATA / "dl18" / "T-3.json.gz").read_bytes()))       # the pilot T-3: tree J5, coherent
    assert "board_tables" in doc
    source = tree_source(doc["raw"], imports=("ForShor.ShorVerification.Framework.OverflowMode",), declarations=SHAVE_DECL)
    from export_v2 import epoch, evidence, point_rule
    from export_v2.readout_overlay import VERIFIER_PIN
    model = epoch.model_of()

    def shave_evidence(policy_json, *a, **k):
        # `verify.bands_evidence` for a shave tree at a real STO checkout: the kernel block binds the printed circuit
        sto = tmp_path / "mirror" / "sto"
        sto.mkdir(parents=True, exist_ok=True)
        (sto / "lean-toolchain").write_text(model["lean"] + "\n")
        (sto / "lake-manifest.json").write_text(json.dumps({"packages": [{"name": "ForShor", "rev": model["forshor"]["pin"]}]}))
        (sto / "PROVENANCE.md").write_text(f"upstream `main` at `{model['sto']['commit'][:7]}`\n")
        rule = point_rule.policy_rule(policy_json)
        kernel = point_rule.tree_kernel_block(doc["board_tables"], VERIFIER_PIN, verify.shave_palette_binding(doc), rule,
                                              shave=True)
        return evidence.tree_general_envelope(policy_json, sto, tmp_path / "mirror" / "evidence", kernel)
    v = verify.verify(source.encode("utf-8"), forshor_tree=None, workdir=tmp_path / "work",
                      lake=FakeLake(tmp_path / "tree", copy.deepcopy(doc)), mirror_fn=shave_evidence)
    v.update(login="someone", model=model, createdAt="2026-12-01T00:00:00Z")
    assert v["status"] == "success" and v["route_variant"] == "shave" and v.get("envelope") is not None
    checked = publish.check_shave_record(v, model=model, store=EvidenceStore(envelope=v["envelope"]))
    assert checked["mirror"] is not None and checked["prices"] == v["shave"]["prices"]
    assert v["publishable"] and checked["mirror"]["claim"] == point_rule.SHAVE_TREE_CLAIM
    assert checked["mirror"]["kernel"]["theorems"] == [point_rule.BOARD_TABLES]
    assert checked["mirror"]["kernel"]["shaveIrSha256"] == verify.shave_palette_binding(doc)
    request, _axes = published(v, model, monkeypatch)
    assert request is not None
    bad = copy.deepcopy(v)
    bad["printed"]["shave_ir"] = {"tampered": True}
    if (bad.get("envelope") or {}).get("record", {}).get("kernel") is not None:
        with pytest.raises(publish.TreeRefused):
            publish.check_shave_record(bad, model=model, store=EvidenceStore(envelope=bad["envelope"]))
