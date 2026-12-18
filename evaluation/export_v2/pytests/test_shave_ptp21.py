"""#36's production path (lanes/lean/HANDOVER_PTPscope20.md, "B21 production follow-up"): AF20's `PTPPolicyMain` printed v1
for `.shave`; PTPscope's AF21 repair restores `ptpMainWith PTPCell.shipped`. Its unmodified production prints
(`production/{Plain,Kick,Measured,Grow}.json`, sha256 prefixes 8717b3e2 / 3cef5901 / e9444852 / 077fb4dc) of the
submitted non-dyadic `PTPPolicySubmission.policy` (the point 3, threshold 80; the sources beside them), through the real
route: `policy_from_lean` (the build stood in for by the printed document) -> `shave_document` -> price, and the
general-kernel evidence (`point_rule.kernel_block`, `require_general_kernel`). Predictions locked first (m6/ptp21).

The template path certifies: `board_check` is `PTPPolicySubmission.check` on the submitted term, the certificate the
template's instance (`correct_shave`; the kick's `ptpKick_diag` with `PTPPolicySubmission.correct_kick`). A pilot board
check (a library policy's, PTPscope20) is not that path. Genuine controls: the pilot board check, another ladder in the
evidence, a library instance."""
import copy
import gzip
import hashlib
import json
import sys
import tempfile
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[2]))
DATA = HERE / "data" / "shave" / "ptp21"
HANDOVER = {"Plain": "8717b3e2f2bad0c6", "Kick": "3cef5901eb3c38d3", "Measured": "e9444852a915d6bd", "Grow": "077fb4dc3e835383"}
#: cell: (route qualify_readout, Q, strict, status, certificate)
CELLS = {"Plain": (False, 6144, 6145, "lean-certified-upper-bound", "PTPPolicySubmission.correct_shave"),
         "Kick": (True, 6219, 6220, "lean-certified-upper-bound", "Shor.PTP.AF.PTPKick.ptpKick_diag"),
         "Measured": (True, 6145, 6146, "derived", "PTPPolicySubmission.correct_shave")}


def _raw(cell):
    return gzip.decompress((DATA / f"{cell}.json.gz").read_bytes())


def test_the_fixtures_are_the_unmodified_production_prints():
    for cell, h in HANDOVER.items():
        assert hashlib.sha256(_raw(cell)).hexdigest()[:16] == h, cell


def test_batched_triple_leaves_match_iteration_and_decline_irregular_inputs():
    from itertools import product
    from export_v2 import shave_ir

    ir = shave_ir._ir()
    doc = ir.parse_doc(json.loads(_raw('Plain'))['shave_ptp_ir'])
    counter = shave_ir.Counter_(doc)
    leaves = [t for t in doc.templates.values() if t.name.startswith('shave_ptp_leaf_')]
    assert len(leaves) == 8
    for t in leaves:
        for sizes in product((1, 2, 3, 5), repeat=3):
            regs = shave_ir._canon_regs(ir, list(sizes), False)
            env = ir._Env(dict(zip(t.wParams, sizes)), {}, regs, t.table)
            assert counter._ptp_leaf(env, t.body) == counter.node(env, t.body)

    signed = doc.template('shave_ptp_leaf_sss')
    regs = shave_ir._canon_regs(ir, [3, 3, 3], False)
    env = ir._Env({'xw': 3, 'yw': 3, 'zw': 3}, {}, regs, signed.table)
    # A different gate only on the final bit must not be counted as a uniform sweep.
    raw = next(t for t in json.loads(_raw('Plain'))['shave_ptp_ir']['templates'] if t['name'] == signed.name)
    last = raw['body']['body'][0]['body']['body']['body'][1]['body']
    while last['op'] == 'cond':
        last = last['then']
    last.update(op='CNOT', angle=None)
    altered = ir.parse_template(raw).body
    assert counter._ptp_leaf(env, altered) is None
    assert counter.node(env, altered) != counter.node(env, signed.body)
    env.w['zw'] = 4
    assert counter._ptp_leaf(env, signed.body) is None
    env.w['zw'] = 3
    regs['z'] = regs['x']
    assert counter._ptp_leaf(env, signed.body) is None


@pytest.mark.parametrize('alias_first', [False, True])
@pytest.mark.parametrize('overlap', ['x', 'y'])
def test_same_width_calls_with_different_wire_aliases_do_not_share_counts(alias_first, overlap):
    from export_v2 import shave_ir

    ir = shave_ir._ir()
    doc = ir.parse_doc(json.loads(_raw('Plain'))['shave_ptp_ir'])
    counter = shave_ir.Counter_(doc)
    leaf = doc.template('shave_ptp_leaf_sss')
    widths = dict.fromkeys(leaf.wParams, 3)
    regs = shave_ir._canon_regs(ir, [4, 4, 4], False)
    aliased = dict(regs, z=regs[overlap])
    call = ('call', leaf.name, tuple(('var', w) for w in leaf.wParams),
            tuple(('var', a) for a in leaf.aParams), tuple(('var', r) for r in leaf.rParams))
    results = []
    for inputs in ((aliased, regs) if alias_first else (regs, aliased)):
        env = ir._Env(widths, {}, inputs, leaf.table)
        literal = counter.node(env, leaf.body)
        assert counter.node(env, call) == literal
        results.append(literal)
    assert results[0] != results[1]
    # The same overlap on fresh wires should reuse one of those two keys.
    renamed = {name: ir.ExtReg(tuple(w + 100 for w in reg.active)) for name, reg in aliased.items()}
    assert counter.node(ir._Env(widths, {}, renamed, leaf.table), call) == results[0 if alias_first else 1]
    assert len(counter.memo) == 2


def test_tap_ignores_unused_operands_but_keeps_qubit_intersections():
    from export_v2 import shave_ir

    ir = shave_ir._ir()
    doc = ir.parse_doc(json.loads(_raw('Plain'))['shave_ptp_ir'])
    tap = doc.template('shave_ptp_band_0_uuu_p2_xb_tx')
    assert [tap.rParams[i] for i in shave_ir._referenced_params(tap)] == ['ctrl', 'z', 'b']
    counter = shave_ir.Counter_(doc)
    regs = shave_ir._canon_regs(ir, [4, 4, 4], False)
    regs['ctrl'] = ir.ExtReg((0,))
    widths = {w: 4 if w.endswith('w') else 2 for w in tap.wParams}
    call = ('call', tap.name, tuple(('var', w) for w in tap.wParams),
            tuple(('var', a) for a in tap.aParams), tuple(('var', r) for r in tap.rParams))
    for wire, entries in [(4, 1), (5, 1), (6, 1), (8, 2), (0, 3)]:
        env = ir._Env(widths, {}, dict(regs, b=ir.ExtReg((wire,))), tap.table)
        assert counter.node(env, call) == counter.node(env, tap.body)
        assert len(counter.memo) == entries
    parent = doc.template('shave_ptp')
    assert shave_ir._referenced_params(parent) == (0, 1, 2)  # arguments of a nested call


def test_reserve_aliases_have_distinct_shapes():
    from export_v2 import shave_ir

    reg = shave_ir._ir().ExtReg
    assert shave_ir._wire_aliases([reg((4,), (5,)), reg((6,))]) == ()
    assert shave_ir._wire_aliases([reg((4,), (5,)), reg((5,))]) == ((2, 1),)
    assert shave_ir._wire_aliases([reg((4,), (5,)), reg((4,))]) == ((2, 0),)


def _real(eng, cell, monkeypatch, qr):
    import intake_v2
    doc = json.loads(_raw(cell))
    monkeypatch.setattr(intake_v2, "forshor_build", lambda *a, **k: copy.deepcopy(doc))
    tmp = Path(tempfile.mkdtemp())
    return intake_v2.policy_from_lean(eng, (DATA / f"{cell}.lean").read_text(), tmp, tmp / "w", qualify_readout=qr)


@pytest.mark.slow
@pytest.mark.parametrize("pinned", [False, True])
@pytest.mark.parametrize("cell", sorted(CELLS) + ["Grow"])
def test_the_production_prints_take_the_template_path(cell, pinned, monkeypatch):
    # The positive path runs against the real pin. The negative lacks the checked ladder.
    import intake_v2
    from export_v2 import engine, mapping, phase_leaf, point_rule, pricing
    from export_v2 import shave_provider as sp
    monkeypatch.setattr(sp, "PTP_TEMPLATE_PATH_PINNED", pinned)        # owner ruling A': off on live main
    if not pinned:
        incomplete = sp.pinned_theorems() - {point_rule.PTP_LADDER}
        monkeypatch.setattr(sp, "pinned_theorems", lambda: incomplete)
    eng = engine.load()
    qr = CELLS.get(cell, (False,))[0]
    pj, printed = _real(eng, cell, monkeypatch, qr)
    P = eng.tables.Policy.from_json(pj)
    cross = point_rule.check_policy(pj, point_rule.BOARD_WIDTH)
    assert cross["verdict"] == "accepted" and point_rule.non_dyadic_points(pj["bands"])
    ev = {"forshorCommit": "a" * 40, "exactLadder": cross["exact_ladder"]}
    intake_v2.require_general_kernel(eng, P, printed, ev)            # PTPPolicySubmission.check on these bands
    # genuine controls: another ladder in the evidence; the PTPscope20 pilot's board check (a library policy's)
    bad = [dict(r) for r in ev["exactLadder"]]
    bad[0]["width"] += 1
    with pytest.raises(intake_v2.Refused, match="points"):
        intake_v2.require_general_kernel(eng, P, printed, {**ev, "exactLadder": bad})
    pilot = copy.deepcopy(printed)
    pilot["board_check"] = {**pilot["board_check"], "theorem": "PolicySubmission.Policies.NonDyadicPtp.check",
                            "statement": "PolicySubmission.Policies.NonDyadicPtp.policy.check = true"}
    with pytest.raises(intake_v2.Refused, match="points"):
        intake_v2.require_general_kernel(eng, P, pilot, ev)
    if cell == "Grow":
        assert printed["schema"] == "forshor.ptp-policy-submission/v1"
        return
    _qr, q, strict, status, cert = CELLS[cell]
    p = intake_v2.shave_document(eng, copy.deepcopy(printed), "ptp", (DATA / f"{cell}.lean").read_text())
    kw = {}
    if printed.get("submitted_primitive"):
        kw["primitive"] = printed["submitted_primitive"]
    if printed.get("submitted_phase_leaf"):
        kw["leaf"] = phase_leaf.parse_leaf(printed)
    v = pricing.price_views(p, "x", "1e-2", ["ptp"], **kw)["ptp"]
    row = mapping.standalone_price_of(p.panel(v, board="ptp", epoch="e", row_id="r" * 44, delta="1e-2", verification={}))
    assert (row["qubits"], v["shave"]["qubitsStrict"], v["shave"]["qubitsStatus"], v["shave"]["certificate"]) == (
        q, strict, status, cert if pinned else "derived")
    if not pinned:
        return
    if cell == "Kick":
        assert printed["certificate_instance"] == "PTPPolicySubmission.correct_kick"
        assert printed["shave_kick"]["transient"] == {"host": "fresh", "qubit": 6218}
        for transient in (None, {}, {"host": "dirty", "qubit": 6218}, {"host": "fresh", "qubit": 6217},
                          {"host": "fresh", "qubit": 6218.0}, {"host": "fresh", "qubit": True}):
            d = copy.deepcopy(printed)
            if transient is None:
                del d["shave_kick"]["transient"]
            else:
                d["shave_kick"]["transient"] = transient
            with pytest.raises(intake_v2.Refused, match="R:shave-ir: .*fresh transient"):
                intake_v2.shave_document(eng, d, "ptp")
        # a library policy's instance, or the pilot's board check, beside the production print: derived
        for edit in (lambda d: d.update(certificate_instance="PolicySubmission.Policies.NonDyadicPtp.correct_kick"),
                     lambda d: d["board_check"].update(theorem="PolicySubmission.Policies.NonDyadicPtp.check")):
            d = copy.deepcopy(printed)
            edit(d)
            p2 = intake_v2.shave_document(eng, d, "ptp")
            v2 = pricing.price_views(p2, "x", "1e-2", ["ptp"], **kw)["ptp"]
            assert v2["shave"]["certificate"] == "derived"
