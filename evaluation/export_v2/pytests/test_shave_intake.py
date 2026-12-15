"""The ancilla-free PhaseProduct's intake and request hooks: the archive keys a request derives from its panels, the
canonicalised request, and the intake's recogniser and binding (refused by name, `R:shave-pending`, until the verifier pin
ships the AF lowerer)."""
from __future__ import annotations

import json
import math
import sys
from pathlib import Path

import pytest

EVALUATION = Path(__file__).resolve().parents[2]
if str(EVALUATION) not in sys.path:
    sys.path.insert(0, str(EVALUATION))

AF_PP = json.loads((Path(__file__).resolve().parent / "data" / "shave" / "af_pp_2048.policy.json").read_text())


@pytest.fixture(scope="module")
def shaved():
    from export_v2 import engine, pp_provider
    return pp_provider.of(engine.load().tables.Policy.from_json(AF_PP), "shave")


def test_the_request_derives_the_archive_keys_from_the_panels():
    from export_v2 import request
    d = "ab" * 32
    block = {"mode": "shave", "canonicalDigest": d}
    priced = [{"board": b, "panel": {"shave": block}} for b in ("pp", "full")]
    assert request.archive_overflow_of(priced) == {"overflow": "shave", "shaveCanonicalDigest": d}
    assert request.archive_overflow_of([{"board": "pp", "panel": {}}]) is None
    with pytest.raises(ValueError, match="R:shave-panels"):
        request.archive_overflow_of(priced + [{"board": "pp", "panel": {}}])
    with pytest.raises(ValueError, match="R:shave-panels"):
        request.archive_overflow_of([priced[0], {"board": "full", "panel": {"shave": {**block, "canonicalDigest": "cd" * 32}}}])


def test_the_request_takes_an_af_row_canonicalised_and_without_the_grow_ir_record(shaved):
    from export_v2 import request
    pp = shaved
    request.check_shave_request(pp, forshor=None, sliced=None, negation=None)
    with pytest.raises(ValueError, match="canonicalises"):
        request.check_shave_request(pp, forshor=None, sliced={"declaration": "slicedAdd"}, negation=None)
    with pytest.raises(ValueError, match="R:shave-ir"):
        request.check_shave_request(pp, forshor={"verified": True}, sliced=None, negation=None)
    request.check_shave_request(None, forshor={"verified": True}, sliced={"x": 1}, negation=None)   # any other row: unchanged


def test_the_intake_refuses_the_route_by_name_until_the_pin_ships_it(monkeypatch):
    import intake_v2
    import scripts.ci.policy_source as ps
    monkeypatch.setattr(ps, "pinned_forshor_ref", lambda: "ef6ae76d97062a3e91202e2aa4d1173ac68892d0")   # a pin with no SHAVE_PINS entry
    src = ("import ForShor.ShorVerification.Framework.Policy\nimport ForShor.ShorVerification.Framework.OverflowMode\n"
           "namespace PolicySubmission\n\ndef submittedOverflow : Shor.OverflowMode := .shave\n\nend PolicySubmission\n")
    with pytest.raises(intake_v2.Refused, match="R:shave-pending"):
        intake_v2.overflow_declared(src)
    assert intake_v2.overflow_declared("namespace PolicySubmission\nend PolicySubmission\n") is None
    intake_v2.check_overflow_binding({}, None)
    with pytest.raises(intake_v2.Refused, match="R:shave-binding"):
        intake_v2.check_overflow_binding({"submitted_overflow": {"schema": "forshor.overflow/v1", "mode": "shave",
                                                                 "borrow": "internal"}}, None)


# ------------------------------------------------------------------------------------------------ the IR agreement (C §3.3)

FIXTURE_POLICY = json.loads((Path(__file__).resolve().parent / "data" / "shave" / "fixture_policy.json").read_text())
FIXTURE_DOC = json.loads((Path(__file__).resolve().parent / "data" / "shave" / "fixture_document.json").read_text())
ROOTS = [(False, 12, 12), (True, 12, 12)]


@pytest.fixture(scope="module")
def small():
    from export_v2 import engine, shave_provider
    return shave_provider.ShavedProvider(engine.load().tables.Policy.from_json(FIXTURE_POLICY))


def _doc(**edits):
    d = json.loads(json.dumps(FIXTURE_DOC))
    for k, v in edits.items():
        d[k] = v
    return d


def test_the_printed_ir_agrees_with_the_law(small):
    # The fixture is made by lane A's gate EMITTER (oracle/pp_af.py), not by the law the provider prices.
    from export_v2 import shave_ir
    rec = shave_ir.agreement(FIXTURE_DOC, small, roots=ROOTS)
    assert rec["verified"] and rec["irCensusAgrees"] and rec["certificate"] == "PolicySubmission.correct_shave"
    assert {(r["controlled"], r["wx"], r["wz"]) for r in rec["roots"]} == set(ROOTS)
    assert "shave_product(12, 12)" in rec["sampled"] and "shave_cproduct_w12_12" in rec["sampled"]


def _drop_one_cphase(d):
    for t in d["shave_ir"]["templates"]:
        if t["name"] == "shave_product_w12_12":
            body = t["body"]["body"]
            i = next(i for i, g in enumerate(body) if g["op"] == "CPhase")
            del body[i]
    return d


@pytest.mark.parametrize("mutate, why", [
    (lambda d: _drop_one_cphase(d), "the IR counts"),
    (lambda d: {**d, "shave_census": [{**d["shave_census"][0], "rz": 0}, d["shave_census"][1]]}, "the IR counts"),
    (lambda d: {**d, "shave_census": [{**d["shave_census"][0], "census_agrees": False}, d["shave_census"][1]]}, "own census"),
    (lambda d: {**d, "lowerer": "Shor.PhaseProductLowerer.ofPolicy"}, "ancilla-free lowerer"),
    (lambda d: {**d, "schema": "forshor.policy-submission/v1"}, "forshor.shave/v1"),
    (lambda d: {**d, "shave_census": d["shave_census"][:1]}, "no census row"),
    (lambda d: {**d, "shave_ir": {**d["shave_ir"], "opaque": [{"name": "nextWidth", "arity": 2}]}}, "opaque"),
])
def test_every_disagreement_refuses_the_row(small, mutate, why):
    from export_v2 import shave_ir
    with pytest.raises(shave_ir.ShaveIRMismatch, match=rf"R:shave-ir: .*{why}"):
        shave_ir.agreement(mutate(_doc()), small, roots=ROOTS)


def test_an_op_outside_the_af_set_and_an_unextracted_width_are_refused(small):
    from export_v2 import shave_ir
    d = _doc()
    for t in d["shave_ir"]["templates"]:
        if t["name"] == "shave_product_w12_12":
            t["body"]["body"].append({"op": "Negate", "regs": ["x"], "nats": [], "flags": []})
    with pytest.raises(shave_ir.ShaveIRMismatch, match="Negate"):
        shave_ir.agreement(d, small, roots=ROOTS)
    d = _doc(shave_census=FIXTURE_DOC["shave_census"] + [{**FIXTURE_DOC["shave_census"][0], "wx": 11}])
    with pytest.raises(shave_ir.ShaveIRMismatch, match="not extracted"):
        shave_ir.agreement(d, small)


def test_a_hierarchical_document_is_counted_through_its_calls():
    # ForShor's own shape: one template per visited signature, children called, leaves as naive_leaf with literal widths.
    from export_v2 import shave_ir
    ir_v1 = shave_ir._ir()
    leaf = next(t for t in FIXTURE_DOC["shave_ir"]["templates"] if t["name"] == "naive_leaf")
    cp = {"op": "CPhase", "regs": ["x[0]", "z[0]"], "nats": [], "flags": [], "angle": "phi"}
    child = {"name": "shave_product_w2_2", "wParams": [], "aParams": ["phi"], "rParams": ["x", "z"],
             "body": {"op": "seq", "body": [cp, {"op": "CNOT", "regs": ["x[0]", "x[1]"], "nats": [], "flags": []}]}}
    root = {"name": "shave_product_w4_4", "wParams": [], "aParams": ["phi"], "rParams": ["x", "z"],
            "body": {"op": "seq", "body": [
                {"op": "Toffoli", "regs": ["x[0]", "x[1]", "z[0]"], "nats": [], "flags": []},
                {"op": "call", "template": "shave_product_w2_2", "wArgs": [], "aArgs": ["phi"],
                 "rArgs": ["x.active[0:2]", "z.active[0:2]"]},
                {"op": "call", "template": "shave_product_w2_2", "wArgs": [], "aArgs": ["phi"],
                 "rArgs": ["x.active[2:4]", "z.active[2:4]"]},
                {"op": "call", "template": "naive_leaf", "wArgs": ["2", "3"], "aArgs": ["phi"],
                 "rArgs": ["x.active[0:2]", "z.active[0:3]"]}]}}
    doc = ir_v1.parse_doc({"schema": "forshor.ir/v1", "templates": [leaf, child, root], "opaque": [], "entry": "shave_product_w4_4"})
    counts = shave_ir.structural(doc)
    assert counts["shave_product_w2_2"] == {"CP": 1, "CNOT": 1}
    assert counts["shave_product_w4_4"] == {"TOF": 1, "CP": 2 + 6, "CNOT": 2}
    got = ir_v1.lowgate_resources(ir_v1.instantiate(doc, "shave_product_w4_4", ir_v1.Oracle(), w={},
                                                    a={"phi": __import__("fractions").Fraction(1, 3)},
                                                    r={"x": ir_v1.ExtReg((0, 1, 2, 3)), "z": ir_v1.ExtReg((4, 5, 6, 7))}))
    assert got == shave_ir._resources(counts["shave_product_w4_4"])


def test_the_intake_checks_a_shave_document_and_refuses_a_mismatch():
    import intake_v2
    from export_v2 import engine
    eng = engine.load()

    def forshor_bands(policy):
        out = []
        for b in policy["bands"]:
            pts = []
            for p in b["point_order"]:
                pts.append({"kind": "frac", "m": 0} if p == "inf" else
                           {"kind": "frac", "m": int(p.split("/")[0]) * int(p.split("/")[1])} if "/" in p else
                           {"kind": "int", "z": int(p)})
            out.append({"threshold": b["threshold"], "k": b["k"], "points": pts, "ops": b["operations"]})
        return out
    doc = _doc(bands=forshor_bands(FIXTURE_POLICY))
    real = intake_v2.SHAVE_ROOTS
    intake_v2.SHAVE_ROOTS = tuple(ROOTS)
    try:
        provider = intake_v2.shave_document(eng, doc, "pp")
        assert provider.ir_agreement["verified"] and provider.route == "shave"
        with pytest.raises(intake_v2.Refused, match="R:shave-ir"):
            intake_v2.shave_document(eng, _drop_one_cphase(json.loads(json.dumps(doc))), "pp")
        with pytest.raises(intake_v2.Refused, match="names no policy bands"):
            intake_v2.shave_document(eng, _doc(), "pp")
    finally:
        intake_v2.SHAVE_ROOTS = real


def test_forshors_own_overflow_string_is_read():
    from export_v2 import shave_provider as sp
    assert sp.overflow_of({"schema": "forshor.shave/v1", "submitted_overflow": "shave"}) == "shave"
    with pytest.raises(ValueError):
        sp.overflow_of({"schema": "forshor.policy-submission/v1", "submitted_overflow": "shave"})


def test_the_ptp_census_agreement():
    # No ForShor PTP document exists yet (its printing is in progress): the rows below are the law's own, so this pins the
    # checker's refusals, not the law.
    from export_v2 import engine, shave_ir, shave_law, shave_provider
    eng = engine.load()
    pp = shave_provider.ShavedPTPProvider(eng.tables.Policy.from_json(
        json.loads((Path(__file__).resolve().parent / "data" / "shave" / "af_ptp_2048.policy.json").read_text())))
    row = {"wx": 2048, "wy": 2048, "wz": 2048, **shave_law.resources(pp.census(2048)), "census_agrees": True}
    doc = {"schema": "forshor.shave/v1", "submitted_overflow": "shave", "lowerer": "Shor.PTP.AF.lower", "shave_census": [row]}
    assert shave_ir.ptp_agreement(doc, pp)["verified"]
    with pytest.raises(shave_ir.ShaveIRMismatch, match="PTP law prices"):
        shave_ir.ptp_agreement({**doc, "shave_census": [{**row, "rz": row["rz"] - 1}]}, pp)
    with pytest.raises(shave_ir.ShaveIRMismatch, match="board's call"):
        shave_ir.ptp_agreement({**doc, "shave_census": [{**row, "wx": 2047, **shave_law.resources(
            shave_law.ptp(2047, 2048, 2048, True, True, True, pp.tbands, pp.pbands, pp.cfg))}]}, pp)


# ------------------------------------------------------------------------------------------------ forshor.shave/v2 and the printed PTP form

DATA = Path(__file__).resolve().parent / "data" / "shave"
V2_DOC = json.loads((DATA / "fixture_document_v2.json").read_text())
PTP_POLICY = json.loads((DATA / "fixture_ptp_policy.json").read_text())
PTP_DOC = json.loads((DATA / "fixture_ptp_document.json").read_text())
#: The keys ForShor's printers write at wb/forshor-af a1a4746fa (= wb-frozen-DL7): `Emit/Reflect/AFSymbolic.lean`
#: `shaveDocumentJson` and `qubitLabel`; `PTPPolicyMain.policyDoc` merged with `Emit/Reflect/AFPTPTargets.lean` `shaveJson`.
V2_KEYS = {"schema", "submitted_overflow", "certificate", "lowerer", "coeff_convention", "shave_census", "qubit_label", "shave_ir"}
V2_ROW_KEYS = {"controlled", "wx", "wz", "h", "x", "cnot", "toffoli", "rz"}
V2_LABEL_KEYS = {"design", "qubits", "scope", "theorem"}
PTP_KEYS = {"schema", "negation", "bands", "benchmark", "checks", "submitted_overflow", "certificate", "pp_lowerer",
            "coeff_convention", "pp_points", "shave_ptp_ir"}


def test_the_fixtures_carry_the_keys_forshor_prints():
    assert set(V2_DOC) - {"fixture"} == V2_KEYS
    assert all(set(r) == V2_ROW_KEYS for r in V2_DOC["shave_census"])        # no census_agrees in v2
    assert set(V2_DOC["qubit_label"]) == V2_LABEL_KEYS
    assert set(PTP_DOC) - {"fixture"} == PTP_KEYS
    assert PTP_DOC["shave_ptp_ir"]["entry"] == "shave_ptp"
    assert all(t["name"].startswith(("shave_ptp", "naive_")) for t in PTP_DOC["shave_ptp_ir"]["templates"])


def test_a_v2_document_agrees_through_its_dispatcher_and_the_builtin_pow(small):
    from export_v2 import shave_ir
    rec = shave_ir.check(V2_DOC, small, roots=ROOTS, samples=[(12, 12)])
    assert rec["schema"] == "forshor.shave/v2" and rec["verified"]
    assert rec["sampled"] == ["shave_product(12, 12)", "shave_cproduct(12, 12)"]
    assert rec["qubitLabel"]["qubits"] == 12893


@pytest.mark.parametrize("mutate, why", [
    (lambda d: {**d, "shave_census": [{**d["shave_census"][0], "cnot": 1}, d["shave_census"][1]]}, "the document prints"),
    (lambda d: {**d, "lowerer": "Shor.PhaseProductLowerer.ofPolicy"}, "ancilla-free lowerer"),
    (lambda d: {**d, "shave_census": d["shave_census"][1:]}, "no census row"),
    (lambda d: {**d, "shave_ir": {**d["shave_ir"], "opaque": [{"name": "nextWidth", "arity": 2}]}}, "beyond the engine's builtins"),
    (lambda d: {**d, "shave_census": [{**d["shave_census"][0], "census_agrees": False}, d["shave_census"][1]]}, "own census"),
])
def test_every_v2_disagreement_refuses(small, mutate, why):
    from export_v2 import shave_ir
    with pytest.raises(shave_ir.ShaveIRMismatch, match=rf"R:shave-ir: .*{why}"):
        shave_ir.check(mutate(json.loads(json.dumps(V2_DOC))), small, roots=ROOTS, samples=[(12, 12)])


def test_a_v2_ir_change_and_an_unrouted_sample_width_refuse(small):
    from export_v2 import shave_ir
    d = json.loads(json.dumps(V2_DOC))
    _drop_one_cphase(d)
    with pytest.raises(shave_ir.ShaveIRMismatch, match="the IR counts"):
        shave_ir.check(d, small, roots=ROOTS, samples=[(12, 12)])
    with pytest.raises(shave_ir.ShaveIRMismatch, match="shave_width_not_extracted"):
        shave_ir.check(V2_DOC, small, roots=ROOTS, samples=[(13, 13)])
    d = json.loads(json.dumps(V2_DOC))
    for t in d["shave_ir"]["templates"]:
        if t["name"] == "shave_product_w12_12":
            t["body"]["body"].append({"op": "Negate", "regs": ["x"], "nats": [], "flags": []})
    with pytest.raises(shave_ir.ShaveIRMismatch):
        shave_ir.check(d, small, roots=ROOTS, samples=[(12, 12)])


def test_the_full_board_admits_the_circuit_its_label_states(small):
    # ForShor's .shave document labels J5 (12,893 coherent / 8,799 semiclassical) or the AF hybrid (4,399); the route prices
    # the same circuit and admits a row only when its Q is the label's (owner ruling 2026-12-10)
    from export_v2 import pricing, shave_ir
    small.ir_agreement = shave_ir.check(V2_DOC, small, roots=ROOTS, samples=[(12, 12)])
    try:
        view = pricing.price_views(small, "x", "1e-2", ["full"])["full"]
        assert view["shave"]["qubits"] == 12893 and view["shave"]["circuit"] == "j5"
        with pytest.raises(ValueError, match=r"R:shave-full-circuit: .*coherentTarget2048.*coherent readout\), and the row "
                                             r"asks for .* semiclassical readout"):
            pricing.price_views(small, "x", "1e-2", ["full"], measured=True)
        with pytest.raises(ValueError, match=r"R:shave-full-circuit: .*coherentTarget2048.*asks for the ancilla-free HRS-PP"):
            pricing.price_views(small, "x", "1e-2", ["full"], measured=True, hybrid=True)
        assert pricing.price_views(small, "x", "1e-2", ["pp"])["pp"]["shave"]["irAgreement"]["verified"]
    finally:
        small.ir_agreement = None
    label = V2_DOC["qubit_label"]
    assert shave_ir.full_circuit_check(None, "coherent", "scratch", 1) is None
    assert shave_ir.full_circuit_check(label, "coherent", "scratch", 12893) is None
    assert "13,191" in shave_ir.full_circuit_check(label, "coherent", "scratch", 13191)       # the drop-in's Q
    assert "12894" in shave_ir.full_circuit_check({**label, "qubits": 12894}, "coherent", "scratch", 12893)
    semi = {**label, "qubits": 8799, "theorem": "Shor.PhaseProductLowerer.ReferenceAF.semiclassical2048"}
    assert shave_ir.full_circuit_check(semi, "semiclassical", "scratch", 8799) is None
    hyb = {**label, "qubits": 4399, "theorem": "Hybrid.AFP9.afBench2048"}
    assert shave_ir.full_circuit_check(hyb, "semiclassical", "hybrid", 4399) is None
    assert "4,400" in shave_ir.full_circuit_check(hyb, "semiclassical", "hybrid", 4400)
    assert "names no" in shave_ir.full_circuit_check({"theorem": "x"}, "coherent", "scratch", 12893)


def _a2_label(base, lean, synthesis, extra, measured, scoped=False):
    """A label as Lean 161f6a2e9 prints it (`AFSym.labelJson`: `synthesis`, `synthesis_scoped`, `synthesis_ancilla`;
    `mixed_fallback` kept, non-zero under mixed fallback only)."""
    q = lean + (extra if measured else 0)
    return {**base, "lean_qubits": lean, "qubits": q, "synthesis": synthesis, "synthesis_scoped": scoped,
            "synthesis_ancilla": {"qubits": extra if measured else 0, "measured": measured},
            "mixed_fallback": {"qubits": extra if synthesis == "mixed-fallback" else 0}}


def test_the_full_board_label_names_its_synthesis():
    # COMPAT A2: a fallback / direct leaf is printed as itself; the row's synthesis and measured ancilla must be the label's
    from export_v2 import shave_ir
    hyb = {**V2_DOC["qubit_label"], "theorem": "Hybrid.AFP9.afBench2048"}
    fb = _a2_label(hyb, 4399, "fallback", 1, True)
    assert shave_ir.full_circuit_check(fb, "semiclassical", "hybrid", 4399, priced_mf=4400, synthesis="fallback",
                                       measured=True) is None
    assert "label is for 'ross-selinger'" in shave_ir.full_circuit_check(
        _a2_label(hyb, 4399, "ross-selinger", 1, False), "semiclassical", "hybrid", 4399, synthesis="fallback", measured=True)
    direct = _a2_label(hyb, 4399, "direct", 1, False)
    assert shave_ir.full_circuit_check(direct, "semiclassical", "hybrid", 4399, priced_mf=4400, synthesis="direct",
                                       measured=False) is None
    assert "not measured" in shave_ir.full_circuit_check(direct, "semiclassical", "hybrid", 4399, synthesis="direct",
                                                         measured=True)
    assert "derives" in shave_ir.full_circuit_check(fb, "semiclassical", "hybrid", 4399, priced_mf=4401, synthesis="fallback",
                                                    measured=True)
    # J5 under a per-family measured method: its peak window has no rotation (+0), the label RS-named and scoped
    semi = {**V2_DOC["qubit_label"], "theorem": "Shor.PhaseProductLowerer.ReferenceAF.semiclassical2048"}
    scoped = _a2_label(semi, 8799, "ross-selinger", 0, True, scoped=True)
    assert shave_ir.full_circuit_check(scoped, "semiclassical", "scratch", 8799, priced_mf=8799, synthesis="ross-selinger",
                                       measured=True) is None


def _using_template(controlled):
    # `AFSym.usingTemplate 1 1` at equal widths: the unsigned child call's compensation taps (the top bit of each operand
    # against the other's lower bits), then the dispatcher
    ctrl = ["ctrl"] if controlled else []
    op = "CCPhase" if controlled else "CPhase"
    return {"name": "shave_cusing" if controlled else "shave_using", "wParams": ["xw", "zw"], "aParams": ["phi"],
            "rParams": ctrl + ["x", "z"], "provenance": "fixture",
            "body": {"op": "seq", "body": [
                {"op": "loop", "var": "j", "lo": "0", "hi": "(zw - 1)",
                 "body": {"op": op, "regs": ctrl + ["x[(xw - 1)]", "z[j]"], "nats": [], "flags": [], "angle": "phi"}},
                {"op": "loop", "var": "i", "lo": "0", "hi": "(xw - 1)",
                 "body": {"op": op, "regs": ctrl + ["z[(zw - 1)]", "x[i]"], "nats": [], "flags": [], "angle": "phi"}},
                {"op": "call", "template": "shave_cproduct" if controlled else "shave_product", "wArgs": ["xw", "zw"],
                 "aArgs": ["phi"], "rArgs": ctrl + ["x", "z"]}]}}


def test_the_full_board_sites_are_counted_against_the_law(small, monkeypatch):
    from export_v2 import shave_ir
    d = json.loads(json.dumps(V2_DOC))
    d["shave_ir"]["templates"] += [_using_template(False), _using_template(True)]
    monkeypatch.setattr(shave_ir, "_site_widths", lambda p: (None, [(False, 12, 12), (True, 12, 12)], []))
    rec = shave_ir.check(d, small, roots=ROOTS, samples=[(12, 12)])
    assert rec["fullBoardSites"]["checked"] == ["shave_using(12, 12)", "shave_cusing(12, 12)"]
    assert rec["fullBoardSites"]["notInDocument"] == ["shave_qft"]
    for t in d["shave_ir"]["templates"]:
        if t["name"] == "shave_using":
            t["body"]["body"][0]["hi"] = "zw"                  # one tap too many
    with pytest.raises(shave_ir.ShaveIRMismatch, match=r"shave_using\(12, 12\) counts .* square\+strip law"):
        shave_ir.check(d, small, roots=ROOTS, samples=[(12, 12)])
    assert shave_ir.check(V2_DOC, small, roots=ROOTS, samples=[(12, 12)])["fullBoardSites"]["notInDocument"] == [
        "shave_using", "shave_qft"]


def test_the_hybrid_core_is_read_off_its_body(small, monkeypatch):
    from export_v2 import shave_ir
    d = json.loads(json.dumps(V2_DOC))
    core = {"name": shave_ir.HYBRID_CORE, "wParams": ["c", "N", "d", "w"], "aParams": [],
            "rParams": ["ctrl", "data", "work", "flag"], "provenance": "fixture",
            "body": {"op": "seq", "body": [
                {"op": "loop", "var": "i", "lo": "0", "hi": "w", "body": {"op": "H", "regs": ["work[i]"], "nats": [], "flags": []}},
                {"op": "call", "template": "shave_cunsigned", "wArgs": ["d", "w"], "aArgs": [], "rArgs": []}]}}
    d["shave_ir"]["templates"].append(core)

    class _Core:
        widths = (("xW", 4095), ("yW", 2048), ("workW", 2347), ("scratchW", 4398))
    monkeypatch.setattr(shave_ir, "_site_widths", lambda p: (_Core, [], []))
    with pytest.raises(shave_ir.ShaveIRMismatch, match=r"shave_hybrid_core's calls at \(d, w\) = \(2048, 2347\) are "
                                                       r"\{\('shave_cunsigned', \(2048, 2347\)\): 1\}"):
        shave_ir.check(d, small, roots=ROOTS, samples=[(12, 12)])


@pytest.fixture(scope="module")
def small_ptp():
    from export_v2 import engine, shave_provider
    return shave_provider.ShavedPTPProvider(engine.load().tables.Policy.from_json(PTP_POLICY))


def test_the_printed_ptp_document_agrees_template_by_template(small_ptp):
    from export_v2 import shave_ir
    rec = shave_ir.ptp_agreement_printed(PTP_DOC, small_ptp, n=9)
    assert rec["verified"] and rec["slicePolicy"] == "AfPp2048" and rec["sampled"] == ["shave_ptp_w9_9_9_sss"]


@pytest.mark.parametrize("mutate, why", [
    (lambda d: {**d, "pp_lowerer": "Shor.PhaseProductLowerer.ofPolicyShaved PolicySubmission.Policies.RefPp2048.policy.policy"},
     "this route prices them with AfPp2048"),
    (lambda d: {**d, "pp_points": 14}, "15 concatenated points"),
    (lambda d: {**d, "shave_ptp_ir": {**d["shave_ptp_ir"], "entry": "shave_ptp_w9_9_9_sss"}}, "not shave_ptp"),
    (lambda d: {**d, "submitted_overflow": "grow"}, "ancilla-free"),
    (lambda d: {k: v for k, v in d.items() if k != "shave_ptp_ir"}, "no shave_ptp_ir"),
])
def test_every_ptp_disagreement_refuses(small_ptp, mutate, why):
    from export_v2 import shave_ir
    with pytest.raises(shave_ir.ShaveIRMismatch, match=why):
        shave_ir.ptp_agreement_printed(mutate(json.loads(json.dumps(PTP_DOC))), small_ptp, n=9)


def test_a_ptp_ir_change_refuses(small_ptp):
    from export_v2 import shave_ir
    d = json.loads(json.dumps(PTP_DOC))
    body = d["shave_ptp_ir"]["templates"][1]["body"]["body"]
    del body[next(i for i, g in enumerate(body) if g["op"] == "CCPhase")]
    with pytest.raises(shave_ir.ShaveIRMismatch, match="ancilla-free PTP law prices"):
        shave_ir.ptp_agreement_printed(d, small_ptp, n=9)


def test_the_intake_reads_the_printed_ptp_document():
    import intake_v2
    from export_v2 import engine, shave_provider
    assert shave_provider.overflow_of(PTP_DOC) == "shave"
    real = intake_v2.SHAVE_PTP_N
    intake_v2.SHAVE_PTP_N = 9
    try:
        provider = intake_v2.shave_document(engine.load(), PTP_DOC, "ptp")
        assert provider.ir_agreement["board"] == "ptp" and provider.route == "shave"
        with pytest.raises(intake_v2.Refused, match="R:shave-ir"):
            intake_v2.shave_document(engine.load(), {**PTP_DOC, "pp_points": 3}, "ptp")
    finally:
        intake_v2.SHAVE_PTP_N = real


# ------------------------------------------------------------------------------------------------ DL8 (54f9d6ab1) shapes

def _dl8(tag):
    return json.loads((DATA / f"fixture_dl8_{tag}.json").read_text())


@pytest.mark.parametrize("tag, readout, hybrid, mf, rs, q_mf", [
    ("j5_coherent", "coherent", False, False, 12893, 12893),
    ("j5_semiclassical_mf", "semiclassical", False, True, 8799, 8799),       # J5's MF figure is the RS one
    ("hybrid_semiclassical", "semiclassical", True, False, 4399, 4400),
    ("hybrid_semiclassical_mf", "semiclassical", True, True, 4399, 4400),    # the hybrid's MF adds the ancilla
])
def test_dl8_labels_and_certificates_agree_with_the_price(tag, readout, hybrid, mf, rs, q_mf):
    from export_v2 import shave_ir
    d = _dl8(tag)
    cmp = "hybrid" if hybrid else "scratch"
    assert d["certificate_status"].startswith("proved (P-AF13)" if hybrid else "proved (P-AF12)")
    assert shave_ir.full_circuit_check(d["qubit_label"], readout, cmp, rs, priced_mf=q_mf, certificate=d["certificate"]) is None
    assert d["qubit_label"]["qubits"] == (q_mf if mf else rs)
    # an MF label against another derived figure, a wrong certificate, a wrong Lean figure: refused by name
    if mf:
        assert "derives" in shave_ir.full_circuit_check(d["qubit_label"], readout, cmp, rs, priced_mf=q_mf + 1)
    assert "certified by" in shave_ir.full_circuit_check(d["qubit_label"], readout, cmp, rs, certificate="PolicySubmission.correct_shave")
    assert "R:shave-full-circuit" in shave_ir.full_circuit_check(d["qubit_label"], readout, cmp, rs + 1)


def test_dl8_the_coherent_hybrid_states_no_peak():
    from export_v2 import shave_ir
    d = _dl8("hybrid_coherent")
    assert d["qubit_label"]["qubits"] is None
    assert "states no peak" in shave_ir.full_circuit_check(d["qubit_label"], "coherent", "hybrid", 4399)


def test_dl8_full_board_document_is_checked_and_priced(small):
    from export_v2 import pricing, shave_ir
    d = _dl8("j5_coherent")
    small.ir_agreement = shave_ir.check(d, small, roots=ROOTS, samples=[(12, 12)])
    try:
        assert small.ir_agreement["certificateStatus"].startswith("proved (P-AF12)")
        view = pricing.price_views(small, "x", "1e-2", ["full"])["full"]
        assert view["shave"]["qubits"] == 12893
        small.ir_agreement = shave_ir.check(_dl8("hybrid_semiclassical_mf"), small, roots=ROOTS, samples=[(12, 12)])
        view = pricing.price_views(small, "x", "1e-2", ["full"], measured=True, hybrid=True,
                                   fallback={"global": "mixed_fallback"})["full"]
        assert view["shave"]["qubits"] == 4400 and view["full"]["expected"]["qubits"] == 4400
        small.ir_agreement = shave_ir.check({**d, "certificate": "PolicySubmission.correct_shave"}, small, roots=ROOTS,
                                            samples=[(12, 12)])
        with pytest.raises(ValueError, match="certified by Shor.PhaseProductLowerer.ReferenceAF.j5_coherent_correct"):
            pricing.price_views(small, "x", "1e-2", ["full"])
    finally:
        small.ir_agreement = None


def test_dl8_the_ptp_document_carries_schema_lowerer_and_census(small_ptp):
    from export_v2 import shave_ir
    d = _dl8("ptp_document")
    rec = shave_ir.ptp_agreement_printed(d, small_ptp, n=9)
    assert rec["documentForm"] == "dl8" and rec["lowerer"] == "Shor.PTP.AF.lower"
    for mutate, why in [
        (lambda x: {**x, "lowerer": "Shor.PTP.lower"}, "not Shor.PTP.AF.lower"),
        (lambda x: {**x, "shave_census": [{**x["shave_census"][0], "census_agrees": False}]}, "agreed count"),
        (lambda x: {**x, "shave_census": [{**x["shave_census"][0], "rz": 1}]}, "census prints"),
        (lambda x: {**x, "shave_census": []}, "one row"),
    ]:
        with pytest.raises(shave_ir.ShaveIRMismatch, match=why):
            shave_ir.ptp_agreement_printed(mutate(json.loads(json.dumps(d))), small_ptp, n=9)


def test_dl8_ptp_pp_calls_the_document_does_not_carry_are_priced_by_the_law(small_ptp):
    # DL8's PTP IR calls the PP dispatchers at literal widths without carrying them (`AFPTPCensus.docCount3`)
    from export_v2 import shave_ir
    d = _dl8("ptp_document")
    t = next(t for t in d["shave_ptp_ir"]["templates"] if t["name"].startswith("shave_ptp_w"))
    t["body"]["body"].append({"op": "call", "template": "shave_cproduct", "wArgs": ["3", "3"], "aArgs": ["phi"],
                              "rArgs": ["x[0]", "y", "z"]})
    with pytest.raises(shave_ir.ShaveIRMismatch, match="ancilla-free PTP law prices"):
        shave_ir.ptp_agreement_printed(d, small_ptp, n=9)


def test_dl8_a_tree_document_selects_the_ancilla_free_lowering():
    from export_v2 import shave_provider
    assert shave_provider.overflow_of(_dl8("tree")) == "shave"


# ------------------------------------------------------------------------------------------------ real DL8 documents
# Printed from wb/wb-frozen-DL8 (ForShor 54f9d6ab1) by the campaign's build_scope/m6/print/PrintDL8_*.lean, exactly as the
# executables build them (`AFSym.fullBoardDocumentJson`, `AFPTPIR.shaveJson3` merged into `policyDoc`); all of DL8's printed
# documents are checked by build_scope/m6/print/check_printed.py (check_printed.json).

def _real(name):
    return json.loads((DATA / f"dl8_{name}.json").read_text())


@pytest.fixture(scope="module")
def af2048():
    from export_v2 import engine, shave_provider
    return shave_provider.ShavedProvider(engine.load().tables.Policy.from_json(json.loads((DATA / "af_pp_2048.policy.json").read_text())))


def test_real_dl8_j5_document_agrees_and_labels_the_priced_q(af2048):
    import intake_v2
    from export_v2 import shave_ir
    d = _real("full_AfPp2048_j5_coherent")
    rec = shave_ir.check(d, af2048, roots=intake_v2.SHAVE_ROOTS, samples=intake_v2.SHAVE_V2_SAMPLES)
    assert rec["certificateStatus"] == "statement (Prop); proof open, package P-AF12"
    assert len(rec["fullBoardSites"]["checked"]) == 8 and not rec["fullBoardSites"]["notInDocument"]
    c = af2048.coherent(0.01)
    assert shave_ir.full_circuit_check(rec["qubitLabel"], "coherent", "scratch", c["qubits_peak"],
                                       priced_mf=af2048.mf_qubits("coherent")) is None
    # P-AF12 is proved (DL10): DL8's statement name is refused, the theorem's is expected
    assert "certified by Shor.PhaseProductLowerer.ReferenceAF.j5_coherent_correct" in shave_ir.full_circuit_check(
        rec["qubitLabel"], "coherent", "scratch", c["qubits_peak"], certificate=d["certificate"])
    assert rec["qubitLabel"]["lean_qubits"] == c["qubits_peak"] == 12893


def test_real_dl8_hybrid_mf_document_agrees_and_labels_4400(af2048):
    import intake_v2
    from export_v2 import shave_ir
    d = _real("full_AfPp2048_hybrid_semiclassical_mf")
    rec = shave_ir.check(d, af2048, roots=intake_v2.SHAVE_ROOTS, samples=intake_v2.SHAVE_V2_SAMPLES)
    assert rec["fullBoardSites"]["hybridCore"]["ops"] == {"H": 4694, "CNOT": 2, "X": 5, "Toffoli": 2}
    h = af2048.hybrid(0.01)
    assert (rec["qubitLabel"]["lean_qubits"], rec["qubitLabel"]["qubits"]) == (h["qubits"], h["qubitsMixedFallback"]) == (4399, 4400)
    assert shave_ir.full_circuit_check(rec["qubitLabel"], "semiclassical", "hybrid", h["qubits"],
                                       priced_mf=h["qubitsMixedFallback"]) is None
    # P-AF13 is proved: DL8 printed the statement's name, Lean 6d2aa31fc prints the theorem's, and the route expects that
    assert d["certificate"] == "Shor.IR.HRSHybrid.ShaveCert.AFHybridMeasuredCorrectStmt"
    assert "certified by Shor.IR.HRSHybrid.ShaveCert.afHybrid_measured_correct" in shave_ir.full_circuit_check(
        rec["qubitLabel"], "semiclassical", "hybrid", h["qubits"], priced_mf=h["qubitsMixedFallback"],
        certificate=d["certificate"])


def test_real_dl8_ptp_document_agrees_at_n12():
    from export_v2 import engine, shave_ir, shave_provider
    pt = shave_provider.ShavedPTPProvider(engine.load().tables.Policy.from_json(
        json.loads((DATA / "af_ptp_2048.policy.json").read_text())))
    rec = shave_ir.ptp_agreement_printed(_real("ptp_AfPtp2048_n12"), pt, n=12)
    assert rec["documentForm"] == "dl8" and rec["roots"][0]["wx"] == 12 and rec["sampled"]



# ------------------------------------------------------------------------------------------------ trees (real DL8 document)

TREE_RAW = json.loads((Path(__file__).resolve().parents[2] / "tree_route" / "fixtures" / "ref_mixed.json").read_text())["raw"]


@pytest.fixture(scope="module")
def tree_af():
    from export_v2 import shave_provider
    return shave_provider.ShavedTreeProvider.of_raw(TREE_RAW)


def test_the_real_dl8_tree_document_agrees_with_the_tree_law(tree_af):
    # `dl8_tree_template.json`: ForShor's tree template (TreePolicyTemplate = tree_route/fixtures/ref_mixed.json) printed by
    # DL8's `AFSym.treeDocumentJson`; its shave_tree / shave_ctree count is the tree law's, and differs from the bands' alone
    from export_v2 import shave_ir, shave_law
    assert tree_af.tree == ("node", 0, ("bands", ("node", 1, ("bands", "leaf", "bands")), "bands", "leaf",
                                        ("node", 0, ("bands",) * 5)))
    d = _real("tree_template")
    rec = shave_ir.tree_agreement(d, tree_af, samples=[(12, 12), (45, 45), (60, 47)])
    assert rec["roots"][0]["rz"] == 4724112 and rec["roots"][1]["toffoli"] == 3541856 and len(rec["sampled"]) == 6
    assert rec["ppCertificate"] == shave_ir.TREE_CERTIFICATE
    bands_only = shave_law.call_child(2048, 2048, True, True, tree_af.policy_bands, tree_af.cfg, False)
    assert shave_law.resources(bands_only) != {k: rec["roots"][0][k] for k in ("h", "x", "cnot", "toffoli", "rz")}
    for mutate, why in [(lambda x: {**x, "lowerer": "Shor.PhaseProductLowerer.ofTree"}, "not Shor.PhaseProductLowerer.ofTreeShaved"),
                        (lambda x: {**x, "schema": "forshor.shave/v2"}, "not a forshor.shave-tree/v1")]:
        with pytest.raises(shave_ir.ShaveIRMismatch, match=why):
            shave_ir.tree_agreement(mutate(d), tree_af, samples=[(12, 12)])
    other = shave_provider_of_tree(("node", 1, ("bands", "bands", "bands")))
    with pytest.raises(shave_ir.ShaveIRMismatch, match="tree's ancilla-free law prices"):
        shave_ir.tree_agreement(d, other, samples=[(12, 12)])


def shave_provider_of_tree(tree):
    from export_v2 import shave_provider
    return shave_provider.ShavedTreeProvider(shave_provider_tree_policy(), tree)


def shave_provider_tree_policy():
    from export_v2 import tree_overlay
    return tree_overlay.policy_of(TREE_RAW)


def test_a_tree_prices_both_boards(tree_af):
    from export_v2 import pricing
    view = pricing.price_views(tree_af, "x", "1e-2", ["pp"])["pp"]
    panel = tree_af.panel(view, board="pp", epoch="e", row_id="r" * 40, delta="1e-2", verification={})
    assert panel["qubits"] == 4096 and math.isclose(panel["T"], 438751228.5279659, rel_tol=1e-12)
    assert view["shave"]["proofs"]["pp"]["package"] == "P-AF4"
    assert tree_af.to_json()["mode"] == "shave-tree:PhaseProduct" and tree_af.to_json()["bands"]["tree"][0] == "node"
    full = pricing.price_views(tree_af, "x", "1e-2", ["full"])["full"]           # J5 through the tree lowerer
    assert full["shave"]["qubits"] == 12893 and full["shave"]["proofs"]["full"]["package"] == "P-AF12 (tree)"
    hyb = pricing.price_views(tree_af, "x", "1e-2", ["full"], measured=True, hybrid=True)["full"]
    assert hyb["shave"]["qubits"] == 4399 and hyb["shave"]["proofs"]["hybrid"]["package"] == "P-AF9 (tree)"


def test_the_intake_binds_a_tree_document_to_its_record():
    import intake_v2
    d = _real("tree_template")
    with pytest.raises(intake_v2.Refused, match="R:shave-tree-record"):
        intake_v2.shave_tree_document(d, None)
    provider = intake_v2.shave_tree_document(d, TREE_RAW)
    assert provider.ir_agreement["verified"] and provider.route == "shave"
    with pytest.raises(intake_v2.Refused, match="R:shave-ir"):
        intake_v2.shave_tree_document({**d, "lowerer": "x"}, TREE_RAW)


def test_the_tree_route_stops_by_name_on_a_shave_tree_document():
    from tree_route import verify
    stdout = (DATA / "dl8_tree_template.json").read_text().strip()
    with pytest.raises(verify.Stop, match="R:shave-tree-record"):
        verify._document({"returncode": 0, "stdout": stdout + "\n", "stderr": ""})



@pytest.mark.parametrize("mf", [False, True])
def test_r13_the_coherent_hybrid_label_is_checked(mf):
    # Lean 6d2aa31fc: the coherent hybrid's label (8,495, P-AF14 statement; MF 8,496 derived), the proved P-AF13 certificate
    from export_v2 import shave_ir
    d = json.loads((DATA / f"fixture_r13_hybrid_coherent{'_mf' if mf else ''}.json").read_text())
    assert d["qubit_label"]["lean_qubits_status"].endswith("P-AF14") and d["certificate_status"].startswith("proved (P-AF13)")
    assert shave_ir.full_circuit_check(d["qubit_label"], "coherent", "hybrid", 8495, priced_mf=8496,
                                       certificate=d["certificate"], exponent_width=4095) is None
    assert "8,495" in shave_ir.full_circuit_check(d["qubit_label"], "coherent", "hybrid", 8493)
    assert "exponent width" in shave_ir.full_circuit_check({**d["qubit_label"], "exponent_width": 4096}, "coherent",
                                                           "hybrid", 8495, exponent_width=4095)



# ------------------------------------------------------------------------------------------------ DL10 / DL11 real documents

def test_real_dl10_documents_are_admitted_end_to_end():
    # the policy from the document's own `bands` (points only), the agreement, the label = the row's Q, proved certificates
    import intake_v2
    from export_v2 import engine, mapping, phase_leaf, pricing
    eng = engine.load()
    for name, kw, q in (("full_AfPp2048_j5_coherent", {}, 12893),
                        ("full_AfPp2048_hybrid_coherent_mf", {"hybrid": True, "leaf": phase_leaf.Leaf("rotations", method="mixed_fallback")}, 8496)):
        d = _real10(name)
        pp = intake_v2.shave_document(eng, d, "pp")
        assert d["certificate_status"].startswith("proved") and d["qubit_label"]["exponent"]["exponent_bits"] == 4095
        view = pricing.price_views(pp, "x", "1e-2", ["full"], **kw)["full"]
        panel = pp.panel(view, board="full", epoch="e", row_id="r" * 40, delta="1e-2", verification={})
        assert mapping.ranked_price_of(panel["fullRun"])["qubits"] == d["qubit_label"]["qubits"] == q


def _real10(name):
    return json.loads((DATA / f"dl10_{name}.json").read_text())


def test_real_dl10_tree_and_dl11_tree_hybrid_are_bound_and_priced():
    from tree_route import verify
    got = verify._shave_tree(_real10("tree_template_j5_semiclassical"), "full")
    assert list(got["prices"]) == ["1e-2"]                  # COMPAT A7: an AF row at delta 1e-2 only
    assert got["prices"]["1e-2"]["qubits"] == 8799 and got["irAgreement"]["certificateStatus"].startswith("proved")
    with pytest.raises(verify.Stop, match=r"R:shave-tree: .*HRS-PP-hybrid comparator has no ancilla-free tree form"):
        verify._shave_tree(_real10("tree_template_hybrid_refused"), "full")        # DL10 printed it refused
    sample = json.loads((DATA / "dl11_sample_tree_hybrid_measured.json").read_text())
    got = verify._shave_tree(sample, "full")
    assert got["prices"]["1e-2"]["qubits"] == 4399 and got["irAgreement"]["fullBoard"]["sites"]["hybridCore"]["calls"] == 9
    assert got["irAgreement"]["certificate"] == "Shor.IR.HRSHybrid.ShaveCert.afTreeHybrid_measured_correct"
