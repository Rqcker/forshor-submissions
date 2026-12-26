"""Rule-freeing, row group D: the OFFERED MENU of the bit-sliced adder, every option beside it, accepted or refused by name.

The expected outcome of each combination is written down here from the rule (the option is priced beside the coherent run, the
semiclassical readout, the QFT design, the composed design, the HRS-PP-hybrid comparator, an approximate-QFT driver, the
catalyticB2 primitive on a band policy, a PhaseTripleProduct policy on its own board and a tree beside the coherent/readout/design
routes, and a rotations or cma PhaseProduct leaf on a band policy; it is refused by `R:sliced-<kind>` beside a malformed leaf
or one on the PhaseTripleProduct board or a tree, a synthesis method, any other primitive, a primitive on the
PhaseTripleProduct board and a tree beside anything else), and compared with the guards of every layer that decides it:
the overlay guard (`sliced_v2.check_request`), the request guard (`sliced_v2.check_sliced_request`) and the compiled-export guard
(`intake_v2.check_sliced_beside`). The claim is about this menu and its refusals, not about every legal policy. The source gate's
lexical decisions for the same pairs are covered by the freed-shape corpus (`scripts/ci/test_freeing_corpus.py`).
"""
import sys
from pathlib import Path
from types import SimpleNamespace as NS

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
sys.path.insert(0, str(Path(__file__).parent))
from export_v2 import sliced_add_overlay as sao, sliced_v2  # noqa: E402

DECL = {"declaration": "slicedAdd", "sourceSha256": "ab" * 32}
B2 = {"schema": "forshor.primitive-selection/v1", "scope": "pp", "backend": "catalytic-b2"}
B3 = {"schema": "forshor.primitive-selection/v1", "scope": "pp", "backend": "adaptive-b3"}
OK = None
ROT = {"schema": "forshor.phase-leaf/v1", "form": "rotations", "method": "fallback"}
CMA = {"schema": "forshor.phase-leaf/v1", "form": "cma", "max_error": "25e-5"}
#: (case, overlay-guard kwargs, expected refusal id or None)
OVERLAY = [
    ("alone", {}, OK),
    ("hybrid", dict(hybrid={}), OK),
    ("aqft", dict(aqft={}), OK),
    ("hybrid+aqft", dict(hybrid={}, aqft={}), OK),
    ("B2 full-board", dict(full_primitive=B2), OK),
    ("B2 primitive", dict(primitive=B2), OK),
    ("hybrid+B2", dict(hybrid={}, full_primitive=B2), OK),
    ("B3 full-board", dict(full_primitive=B3), OK),
    ("B3 primitive", dict(primitive=B3), OK),
    ("unscoped primitive", dict(primitive={"backend": "x"}), "R:sliced-primitive"),
    ("leaf", dict(leaf={}), "R:sliced-leaf"),
    ("rotations leaf", dict(leaf=ROT), OK),
    ("cma leaf", dict(leaf=CMA), OK),
    ("ptp+rotations leaf", dict(boards=["ptp"], leaf=ROT), "R:sliced-leaf"),
    ("tree+rotations leaf", dict(tree=True, leaf=ROT), "R:sliced-leaf"),
    ("synthesis", dict(fallback={"x": 1}), "R:sliced-synthesis"),
    ("ptp", dict(boards=["ptp"]), OK),
    ("ptp+hybrid", dict(boards=["ptp"], hybrid={}), "R:sliced-ptp"),
    ("ptp+aqft", dict(boards=["ptp"], aqft={}), "R:sliced-ptp"),
    ("ptp+B2 full-board", dict(boards=["ptp"], full_primitive=B2), "R:sliced-ptp"),
    ("ptp+primitive", dict(boards=["ptp"], primitive=B2), "R:sliced-primitive"),
    ("ptp+leaf", dict(boards=["ptp"], leaf={}), "R:sliced-leaf"),
    ("ptp+synthesis", dict(boards=["ptp"], fallback={"x": 1}), "R:sliced-synthesis"),
    ("tree", dict(tree=True), OK),
    ("tree+design", dict(tree=True, design={}), OK),
    ("tree+hybrid", dict(tree=True, hybrid={}), "R:sliced-hybrid"),
    ("tree+aqft", dict(tree=True, aqft={}), "R:sliced-aqft"),
    ("tree+B2 full-board", dict(tree=True, full_primitive=B2), "R:sliced-full-primitive"),
    ("tree+B2 primitive", dict(tree=True, primitive=B2), "R:sliced-primitive"),
    ("tree+leaf", dict(tree=True, leaf={}), "R:sliced-leaf"),
    ("tree+synthesis", dict(tree=True, fallback={"x": 1}), "R:sliced-synthesis"),
]
BASE = dict(boards=(), tree=False, hybrid=None, aqft=None, primitive=None, full_primitive=None, fallback=None, design=None, leaf=None)
PTP = NS(mode="ptp")
#: (case, request-guard kwargs, expected refusal id or None)
REQUEST = [
    ("alone", {}, OK),
    ("hybrid", dict(hybrid={}), OK),
    ("aqft", dict(aqft={}), OK),
    ("B2 full-board", dict(full_primitive=B2), OK),
    ("B3 full-board", dict(full_primitive=B3), OK),
    ("standalone primitive", dict(primitive=B2), "R:sliced-primitive"),
    ("leaf", dict(leaf={}), "R:sliced-leaf"),
    ("rotations leaf", dict(leaf=ROT), OK),
    ("cma leaf", dict(leaf=CMA), OK),
    ("ptp+rotations leaf", dict(policy=PTP, leaf=ROT), "R:sliced-ptp"),
    ("synthesis", dict(fallback={"x": 1}), "R:sliced-synthesis"),
    ("ptp", dict(policy=PTP), OK),
    ("ptp+hybrid", dict(policy=PTP, hybrid={}), "R:sliced-ptp"),
    ("ptp+aqft", dict(policy=PTP, aqft={}), "R:sliced-ptp"),
    ("ptp+B2 full-board", dict(policy=PTP, full_primitive=B2), "R:sliced-ptp"),
    ("ptp+primitive", dict(policy=PTP, primitive=B2), "R:sliced-primitive"),
    ("tree", dict(provider=object()), OK),
    ("tree+hybrid", dict(provider=object(), hybrid={}), "R:sliced-hybrid"),
    ("tree+aqft", dict(provider=object(), aqft={}), "R:sliced-aqft"),
    ("tree+B2 full-board", dict(provider=object(), full_primitive=B2), "R:sliced-full-primitive"),
]
REQ_BASE = dict(policy=NS(mode="pair"), pair="pair", hybrid=None, primitive=None, full_primitive=None, aqft=None, aqft_hybrid=None,
                fallback=None, provider=None)
#: (case, compiled-export keys, expected refusal id or None); the keys are the real export keys
EXPORT = [
    ("none", lambda m: {}, OK),
    ("hybrid keys", lambda m: {m.COMPARATOR_KEY: {}}, OK),
    ("aqft key", lambda m: {m.AQFT_KEY: {}}, OK),
    ("B2 primitive", lambda m: {m.PRIMITIVE_KEY: B2}, OK),
    ("B3 primitive", lambda m: {m.PRIMITIVE_KEY: B3}, OK),
    ("unscoped primitive", lambda m: {m.PRIMITIVE_KEY: {"backend": "catalytic-b2"}}, "R:sliced-primitive"),
    ("leaf", lambda m: {m.LEAF_KEY: {}}, "R:sliced-leaf"),
    ("rotations leaf", lambda m: {m.LEAF_KEY: ROT}, OK),
    ("cma leaf", lambda m: {m.LEAF_KEY: CMA}, OK),
]


def outcome(call, **kw):
    try:
        call(**kw)
    except Exception as error:                                   # the guards raise ValueError / Refused
        return str(error)
    return None


def mismatches(table, call, base):
    bad = []
    for case, kw, want in table:
        got = outcome(call, **{**base, **kw})
        if (want is None) != (got is None) or (want is not None and want not in got):
            bad.append((case, want, got and got[:90]))
    return bad


def test_the_overlay_guard_serves_exactly_the_menu():
    assert mismatches(OVERLAY, lambda **kw: sliced_v2.check_request(DECL, **kw), BASE) == []


def test_the_request_guard_serves_exactly_the_menu():
    assert mismatches(REQUEST, lambda **kw: sliced_v2.check_sliced_request(DECL, **kw), REQ_BASE) == []


def test_the_compiled_export_guard_serves_exactly_the_menu():
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    import intake_v2 as m
    bad = []
    for case, keys, want in EXPORT:
        got = outcome(lambda printed: m.check_sliced_beside(printed), printed=keys(m))
        if (want is None) != (got is None) or (want is not None and want not in got):
            bad.append((case, want, got and got[:90]))
    assert bad == []


def test_the_freed_pairs_of_the_menu_were_refused_by_the_frozen_guards():
    """The pairs this menu accepts beyond the frozen v1 guard are exactly the freed ones: hybrid, aqft, B2, ptp, tree, a rotations
    or cma leaf (the rest
    of the table is accepted by v1 as well, and every refusal above is still v1's own refusal), and adaptiveB3 beside B2."""
    freed = []
    for case, kw, want in OVERLAY:
        v1 = outcome(lambda **k: sao.check_request(DECL, **k), **{**BASE, **kw})
        if want is None and v1 is not None:
            freed.append(case)
    assert set(freed) == {"hybrid", "aqft", "hybrid+aqft", "B2 full-board", "B2 primitive", "hybrid+B2", "B3 full-board",
                          "B3 primitive", "ptp", "tree", "tree+design", "rotations leaf", "cma leaf"}


def test_a_leaking_guard_is_caught_by_the_matrix(monkeypatch):
    """NEGATIVE CONTROL: with the frozen guard gone, every refusal it alone makes (all but the PhaseTripleProduct-board pairs,
    which `sliced_v2` refuses itself) fails the table."""
    monkeypatch.setattr(sao, "check_request", lambda *a, **k: None)
    bad = mismatches(OVERLAY, lambda **kw: sliced_v2.check_request(DECL, **kw), BASE)
    assert {c for c, _w, _g in bad} == {c for c, _k, w in OVERLAY if w} - {"ptp+primitive", "ptp+hybrid", "ptp+aqft", "ptp+B2 full-board",
                                                                       "ptp+leaf", "ptp+rotations leaf"}
