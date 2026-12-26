"""catalyticB2 on the full board with synthesis methods on QFT families and steps, on ONE panel.

THE COMPOSITION UNDER TEST (`full_board_primitive.expected_with`):
  * B2's projection keeps every scope a method names as rotations (`keep_rs`): one method per site;
  * the pool is divided ONCE (B2's): B2's rounding, the gradient preparation, and every Ross-Selinger rotation -- the
    kept ones among them -- at one per-site eps (eps_B2); one gradient;
  * B2's fixed price is the deterministic base of `fullRun.expected`;
  * each term is priced by `fallback_overlay.project` on that base: `R_scope * (rate(eps_B2) - tPerRotation_B2)`, the
    rate being the engine's KLMPP law (`fair.fb_site_t`, `fair.mf_site_t`) or the pinned table (direct); one measured
    ancilla while a channel method is in flight.
A Step 4 method beside the hybrid is refused by name (the global method is priced, `full_leaf_overlay`); adaptiveB3
is priced by its own rule (`full_board_b3`).

WHAT IS REAL: the engine, the shipped template policy and the recorded compiled hybrid export B (`_hybrid_support`).
NOT REAL: the one-panel mixture of methods is priced at the pricing layer (no Lean export declares all of them together).
"""
from __future__ import annotations

from fractions import Fraction
import math

import pytest

import _hybrid_support as S
from export_v2 import (comparator_overlay as co, engine, fallback_overlay as fo, full_board_primitive as fbp, mapping,
                       pricing, readout_overlay)

pytestmark = pytest.mark.slow
B2 = {"schema": "forshor.primitive-selection/v1", "scope": "pp", "backend": "catalytic-b2"}
B3 = dict(B2, backend="adaptive-b3")
FB = lambda eps: 1.03 * math.log2(1 / (2 * eps)) + 5.75      # noqa: E731  KLMPP Table 1, fair.fb_site_t
MF = lambda eps: 0.53 * math.log2(1 / (2 * eps)) + 4.86      # noqa: E731  KLMPP Table 1, fair.mf_site_t
#: Two QFT families (fallback, mixed) and all four steps (both channel methods and direct) on the reference template.
EVERYTHING = {"data": "fallback", "scratch": "mixed_fallback", "step1": "fallback", "step2": "mixed_fallback",
              "step4": "direct", "step5": "mixed_fallback"}


@pytest.fixture(scope="module")
def tpl():
    eng = engine.load()
    P = S.template_policy()
    return P, eng.fullalg.price_full(P.with_widths("exact"), 2048, 1e-2, detail=True)


def law_of(method):
    return FB if method == "fallback" else MF


def test_b2_with_methods_on_one_reference_panel_is_one_composition(tpl):
    """Fails if a kept scope is kicked by B2, the pool is divided twice, a term is priced at the plain readout's eps, or
    the ancilla is charged more than once."""
    P, full = tpl
    views = pricing.price_views(P, "t", "1e-2", ["full"], measured=True, full_primitive=B2, fallback=EVERYTHING)["full"]
    v = views["full"]
    prim, exp = v["primitive"], v["expected"]
    assert prim["keptScopes"] == sorted(EVERYTHING)
    widths = full["widths"]
    fam = fo.reference_rotations(full, v["readout"], ["data", "scratch"])
    steps = fo._step_parts(full)
    kept = sum(c["rotations"] for c in fam.values()) + sum(steps.values())
    assert prim["rsRotations"] == (widths["xW"] - 1) + kept
    assert prim["b2Sites"] + prim["rsRotations"] == prim["rotations"]
    b, ledger = prim["budget"], prim["budget"]["ledger"]
    assert Fraction(ledger["synthesis"]) == prim["rsRotations"] * Fraction(prim["eps"])
    assert Fraction(ledger["total"]) <= Fraction(b["pool"])
    eps, rs = float(prim["eps"]), float(prim["tPerRotation"])
    assert eps != float(readout_overlay.project(P, full)["eps"])
    assert (exp["baseT"], exp["baseQubits"]) == (prim["T"], prim["qubits"])
    assert exp["methods"] == ["rotation-direct", "rotation-fallback", "rotation-mixed-fallback"]
    by = {t["scope"]: t for t in exp["terms"]}
    assert sorted(by) == ["qft:data", "qft:scratch", "step:step1", "step:step2", "step:step4", "step:step5"]
    for f in ("data", "scratch"):
        t = by[f"qft:{f}"]
        assert t["sites"] == fam[f]["rotations"] and t["T"] == pytest.approx(t["sites"] * (law_of(EVERYTHING[f])(eps) - rs),
                                                                            rel=1e-9)
    for s in ("step1", "step2", "step5"):
        t = by[f"step:{s}"]
        assert t["sites"] == steps[s] and t["T"] == pytest.approx(steps[s] * (law_of(EVERYTHING[s])(eps) - rs), rel=1e-9)
    assert by["step:step4"]["sites"] == steps["step4"]
    assert sum(t["qubits"] for t in exp["terms"]) == 1 and exp["qubits"] == prim["qubits"] + 1
    assert exp["T"] == pytest.approx(prim["T"] + sum(t["T"] for t in exp["terms"]), rel=1e-12)
    assert v["synthesis"]["eps"] == prim["eps"]
    assert mapping.ranked_price_of(mapping.full_run_of(views))["T"] == exp["T"]


def test_the_composition_is_b2s_not_the_plain_runs(tpl):
    """The same selection without B2 prices the same sites at another eps and rate."""
    P, full = tpl
    plain = pricing.price_views(P, "t", "1e-2", ["full"], measured=True, fallback=EVERYTHING)["full"]["full"]["expected"]
    mine = pricing.price_views(P, "t", "1e-2", ["full"], measured=True, full_primitive=B2,
                               fallback=EVERYTHING)["full"]["full"]["expected"]
    assert [(t["scope"], t["sites"], t["method"]) for t in plain["terms"]] == \
        [(t["scope"], t["sites"], t["method"]) for t in mine["terms"]]
    assert all(a["T"] != pytest.approx(b["T"], rel=1e-9) for a, b in zip(plain["terms"], mine["terms"]))


def test_the_global_method_beside_b2_is_priced(tpl):
    """No longer refused: the global method prices the rotations B2 does not kick, on B2's projection
    (`full_leaf_overlay.expected_with`; its own tests are `test_full_leaf_overlay.py`)."""
    P, _full = tpl
    v = pricing.price_views(P, "t", "1e-2", ["full"], measured=True, full_primitive=B2,
                            fallback={"global": "fallback"})["full"]["full"]
    assert v["synthesis"]["design"]["global"] == "fallback" and v["expected"]["baseT"] == v["primitive"]["T"]


def test_b2_on_the_hybrid_with_a_family_and_steps_1_2_5_is_one_composition(tpl):
    """The hybrid's Step 1, 2 and 5 slots and the data family stay rotations in B2's hybrid projection; the terms are
    priced at B2's eps over the hybrid's own census rows; Step 4 beside the hybrid is refused by name."""
    P, coh = tpl
    bound = co.bind_compiled_hybrid(P, S.raw("B"), verifier_pin=readout_overlay.VERIFIER_PIN, lean_source=b"s")
    sel = {"data": "fallback", "step1": "fallback", "step2": "mixed_fallback", "step5": "direct"}
    v = pricing.price_views(P, "t", "1e-2", ["full"], measured=True, hybrid=bound, full_primitive=B2,
                            fallback=sel)["full"]["full"]
    prim, exp, h = v["primitive"], v["expected"], v["hybrid"]
    assert prim["keptScopes"] == sorted(sel) and prim["mode"] == "full-board-primitive-hybrid-measured"
    assert not any(r["slot"] in ("load", "subtract", "unload") for r in prim["sites"])
    assert float(prim["eps"]) != float(h["eps"])
    steps = fo.hybrid_step_rotations(h, ["step1", "step2", "step5"])
    by = {t["scope"]: t for t in exp["terms"]}
    assert sorted(by) == ["qft:data", "step:step1", "step:step2", "step:step5"]
    assert all(by[f"step:{s}"]["sites"] == steps[s]["rotations"] for s in steps)
    alone = fbp.project_hybrid(P, coh, bound, B2)
    moved = fo.hybrid_rotations(h, ["data"])["data"]["rotations"] + sum(c["rotations"] for c in steps.values())
    assert prim["rsRotations"] == alone["rsRotations"] + moved and prim["b2Sites"] == alone["b2Sites"] - moved
    assert (exp["baseT"], exp["baseQubits"]) == (prim["T"], prim["qubits"]) and exp["qubits"] == prim["qubits"] + 1
    with pytest.raises(ValueError, match="R:cmp-step4-method"):
        fbp.project_hybrid(P, coh, bound, B2, keep_rs=["step4"])


def test_b3_beside_a_method_is_priced_by_its_own_rule(tpl):
    """adaptiveB3 beside a synthesis method is priced by `full_board_b3` (the composition is tested there); on this census
    its sites exceed what the atlas certifies, and the price says so. Fails if it is refused for want of a rule."""
    P, _full = tpl
    with pytest.raises(fbp.PrimitiveRefused, match="^R:kick-b3-atlas"):
        pricing.price_views(P, "t", "1e-2", ["full"], measured=True, full_primitive=B3, fallback={"step2": "fallback"})
