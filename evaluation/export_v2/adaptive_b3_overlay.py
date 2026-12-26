"""`.adaptiveB3` on the standalone boards: the atlas's expected T, rounded up ONCE over the census.

WHY THIS MODULE EXISTS. `primitive_overlay` prices the adaptive probe at `sites * 114001/100` and refuses the price
outright unless that product is a whole number -- that is, unless the policy's site census happens to be a multiple of
100. A circuit cannot run 114001/100 of a T gate either: the expectation is a number of T gates only once it is rounded,
and the verifier binary rounds it UP ONCE over the whole census (`ceil(sites * 114001 / 100)`). The frozen module's
remainder check therefore refuses a real, priceable circuit for a property of the arithmetic, and no census that leaves a
remainder is priced at all. This module prices those censuses, by the binary's rule.

WHAT IT KEEPS. The schedule, the live-qubit peak, the atlas and every refusal are `primitive_overlay`'s own, imported
and not copied. Only the one line that turns the census into T changes. Where the frozen module also prices a census
(the remainder is zero) this module's price is checked against it block for block (`_agrees_with_frozen`), so the fork
is a strict extension of the rule it forks and never a second opinion about the same number.

WHAT IT ADDS. The atlas certifies a per-site loss (`siteAllowance`); over the census that loss is a claim on the run's
rotation pool, exactly as B2's rounding is. A census whose claim does not fit is refused by name -- a statement about
the pinned atlas at that delta, never about whether an expected T may be ranked. It may: the block carries
`rankedTKind: "expectedAdaptive"`, so whatever reads `rankedT` is told which kind of number it got.
"""
from __future__ import annotations

from fractions import Fraction
from hashlib import sha256
from pathlib import Path
from typing import Any, Dict, Optional

from . import engine, primitive_overlay

RULE = "standalone-b3-expected-rounded/v1"
EPOCH = primitive_overlay.EPOCH
BACKEND = "adaptive-b3"
#: The pinned atlas, from the module this one forks (never a second copy of the numbers).
ATLAS = primitive_overlay.B3_ATLAS
PER_SITE = Fraction(ATLAS["phaseExpectedTUpper"])
SITE_ALLOWANCE = Fraction(ATLAS["siteAllowance"])


def rule_fingerprint() -> str:
    h = sha256(Path(__file__).read_bytes())
    h.update(b"\0primitive_overlay.py\0")
    h.update((Path(__file__).parent / "primitive_overlay.py").read_bytes())
    return h.hexdigest()


def _refuse(board: str, why: str):
    raise ValueError(f"adaptiveB3 on the {board} board: {why}")


def expected_T(sites: int) -> int:
    """The census's expected T, rounded up once (the verifier binary's `ceil(sites * 114001 / 100)`)."""
    exact = PER_SITE * int(sites)
    return -(-exact.numerator // exact.denominator)


def atlas_claim(sites: int) -> Fraction:
    """The pinned atlas's certified loss over the census: the probe's claim on the run's rotation pool."""
    return int(sites) * SITE_ALLOWANCE


def rotation_pool(delta) -> Fraction:
    eng = engine.load()
    return Fraction(delta) * Fraction(str(eng.tcost.currency.ROTATION_FRACTION))


def _agrees_with_frozen(policy, view, selection, block) -> None:
    """Where the frozen module prices this census too, the two agree on every field."""
    exact = PER_SITE * int(block["sites"])
    if exact.denominator != 1:
        return                                  # the census the frozen module refuses: nothing to compare
    frozen = primitive_overlay.project(policy, view, selection)
    same = {k: v for k, v in frozen.items() if k not in ("pricingRule", "ruleSha256", "detail")}
    mine = {k: v for k, v in block.items() if k in same}
    if mine != same:
        _refuse(block["board"], "this rule and the rule it extends disagree about a census both of them price")


def project(policy, view: Dict[str, Any], selection: Dict[str, Any], *, preparation: Optional[Dict[str, str]] = None,
            board_q: bool = False) -> Dict[str, Any]:
    """Price `.adaptiveB3` on a PhaseProduct or PhaseTripleProduct view. `board_q` restates `qubits` as the board's own
    Q (a published triple-board row), which for the probe is the board's Q unchanged: the probe measures and resets, so
    it keeps no register of its own between sites."""
    eng = engine.load()
    backend = selection.get("backend") if isinstance(selection, dict) else None
    board = {eng.tables.PAIR: "pp", eng.tables.TRIPLE: "ptp"}.get(view.get("mode"), str(view.get("mode")))
    if backend != BACKEND:
        _refuse(board, f"this rule prices the adaptive probe only, not {backend!r}")
    if preparation is not None:
        _refuse(board, "the adaptive probe prepares no resident catalyst")
    # Every other precondition -- the engine model, the benchmark, the delta, the selector's exact shape, the layout
    # against the priced ladder -- is the frozen module's, run here by pricing a catalyticB2 census first would cost a
    # second schedule; instead the same checks are re-run through its own helpers.
    from . import pp_provider
    primitive_overlay.project(policy, view, dict(selection, backend="catalytic-b2"),
                              preparation=_null_preparation(policy, view))
    sched = primitive_overlay._schedule(
        eng, policy if isinstance(policy, pp_provider.PhaseProduct) else policy.with_widths("exact"), view["n"])
    sites = int(sched["sites"])
    claim = atlas_claim(sites)
    pool = rotation_pool(view["delta"])
    if claim > pool:
        _refuse(board, f"the pinned atlas's certified loss over {sites} probe sites, {float(claim):.3e}, exceeds the "
                       f"rotation pool {float(pool):.3e} at this delta")
    phase_t = expected_T(sites)
    total = sched["arithmeticT"] + phase_t
    qubits = int(view["qubits"]) if board_q else primitive_overlay._peak(sched, 0)
    block = {"primitive": "adaptiveB3", "backend": BACKEND, "board": board, "pricingRule": RULE,
             "ruleSha256": rule_fingerprint(), "sites": sites, "arithmeticT": sched["arithmeticT"],
             "arithmeticMeasurements": sched["arithmeticMeasurements"], "qubits": qubits,
             "tKind": "expectedAdaptive", "rankedT": total, "rankedTKind": "expectedAdaptive",
             "tDeterministic": None, "tExpectedAdaptive": total,
             "detail": {**ATLAS, "phaseExpectedT": phase_t, "phaseExpectedTExact": str(PER_SITE * sites),
                        "rounding": "the census's expected T, rounded up once",
                        "atlasClaim": str(claim), "rotationPool": str(pool),
                        "probeMeasurementsResets": sites}}
    if not board_q:
        _agrees_with_frozen(policy, view, selection, block)
    return block


def _null_preparation(policy, view):
    """The catalyticB2 preconditions are re-run with a preparation the frozen module accepts, so that a selector, a
    benchmark or a delta it refuses is refused here too, with its own sentence."""
    from l2q_full.catalysis import spec     # noqa: F401  (the engine is loaded by the caller)
    from . import pp_provider
    eng = engine.load()
    sched = primitive_overlay._schedule(
        eng, policy if isinstance(policy, pp_provider.PhaseProduct) else policy.with_widths("exact"), view["n"])
    b, _ = primitive_overlay.uniform_b(sched["sites"], Fraction(str(view["delta"])))
    return {f"{(1 << j) - 1}/{1 << j}": "H" for j in range(4, b + 1)}
