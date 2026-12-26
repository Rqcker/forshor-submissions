"""`submittedPrimitive := .adaptiveB3` on the full order-finding board, beside the frozen catalytic one.

WHY THIS MODULE EXISTS. `full_board_primitive` (frozen) prices catalyticB2 on the full run and refuses adaptiveB3 by
name: it derives no B3 projection. The probe has a circuit there all the same -- one repeat-until-success probe against
the pinned word atlas at every phase site catalyticB2 kicks -- so a refusal for want of a derivation refuses a real,
priceable circuit. This module derives it, the way `adaptive_b3_overlay` forked `primitive_overlay`: the frozen file is
byte-identical, its census is imported and not copied, and only the division of the pool and the qubit frame change.

THE CENSUS IS THE FROZEN ONE. The sites, the run's own base T, the Ross-Selinger remainder, the designed families'
claims and the live-qubit timeline are `full_board_primitive`'s own projection of the same run with catalyticB2 (the
same sites: every PhaseProduct-leaf rotation it would kick). `_agrees_with_frozen` checks, block for block, that the
census this module prices is that projection's census, so the fork is never a second opinion about the run.

THE POOL, DIVIDED ONCE (the verifier binary's rule for B3 on a grow tree)
-----------------------------------------------------------------------------------------------------
  pool     = ROTATION_FRACTION delta                       (delta / 2)
  claimed  = the designed families' allowances (and on the hybrid its b_CT and b_cmp), as `full_board_primitive`'s
  atlas    = S / 225000000000                              (the pinned atlas's certified loss over the S sites)
             refused by name when it does not fit what the claims leave (`R:kick-b3-atlas`): no circuit built from the
             atlas meets the budget, a statement about the atlas at this delta
  prep     = min(pool / 10, (pool - claimed - atlas) / 2) when a catalytic family's gradient exists, else 0
  eps      = (pool - claimed - atlas - prep) / R_rs, rounded down
  T        = TBase + ceil(S 114001 / 100) + R_rs ts_per_rotation_eps(eps) + catalyst_prep_T(b_f, prep)
  qubits   = the run's frame + b_f (a catalytic family's register, else none) + the probe on every B3-bearing timeline
             term (one qubit, measured and reset, live only at its site)

The T is an expectation (`rankedTKind: "expectedAdaptive"`): ranked as what it is, never presented as a worst case.
Synthesis methods on QFT families and steps compose with it as they do with catalyticB2 (`expected_with`). Beside
catalytic phase-product steps the census is catalyticB2's composed one (`steps_compose.project_primitive`: a step wins its
sites, the probe takes every leaf rotation left, the gradient is the steps' and families' one register); beside forshor_aqft's
driver on the reference multiplication it is catalyticB2's driver-patched one (`aqft_primitive.project`: a driver-built
family is not a site, its rotations stay Ross-Selinger, the driver's allowance is the one claim). Either way only the
division and the frame below change.

The frozen B2 projection divides its own pool before this module re-divides it; its only refusals there are a claim set
that fills the pool (which refuses B3 too) and widths no real census reaches (a B2 width above 64 bits), so the census is
never withheld from B3 by a division B3 does not make.

FAIL CLOSED. Every refusal is a `full_board_primitive.PrimitiveRefused` whose message starts with its class.
"""
from __future__ import annotations

from fractions import Fraction
from hashlib import sha256
from pathlib import Path
from typing import Any, Dict

from . import adaptive_b3_overlay as ab3
from . import full_board_primitive as fbp
from . import qft_overlay

RULE = "full-board-primitive-b3-v1"
BACKEND = "adaptive-b3"
SELECTION = {"schema": fbp.SELECTION_SCHEMA, "scope": "pp", "backend": BACKEND}
B2_SELECTION = dict(SELECTION, backend="catalytic-b2")
SITE_DEN = 225_000_000_000
AQFT_MODE = "full-board-primitive-b3-aqft-reference-measured"
AQFT_COHERENT_MODE = "full-board-primitive-b3-aqft-reference-coherent"
QUBIT_RULE = "base + max(native peak + design excess, every B3-bearing timeline term + 1) + b_f"
POOL_RULE = ("atlas = S / 225000000000 after the claims; prep = min(pool/10, (pool - claimed - atlas)/2) only beside a "
             "catalytic family's gradient; the rest is the synthesis budget")
PANEL_KEYS = ("mode", "pricingRule", "ruleSha256", "primitive", "backend", "tKind", "rankedTKind", "T", "rankedT",
              "tExpectedAdaptive", "TBase", "rotations", "b3Sites", "b3PhaseT", "rsRotations", "tPerRotation", "eps",
              "workspaceQubits", "catalystQubits", "qubits")


def rule_fingerprint() -> str:
    h = sha256(Path(__file__).read_bytes())
    for name in ("full_board_primitive.py", "adaptive_b3_overlay.py", "aqft_primitive.py"):
        h.update(b"\0" + name.encode() + b"\0")
        h.update((Path(__file__).parent / name).read_bytes())
    return h.hexdigest()


def is_b3(selection) -> bool:
    return selection == SELECTION


def _check_selection(selection) -> None:
    fbp.need(is_b3(selection), "R:primitive-selector",
             f"expected exactly the attested PhaseProduct selector {SELECTION!r}; got {selection!r}")


def _atlas(sites: int, pool: Fraction, claimed: Fraction) -> Fraction:
    """The atlas's certified loss over the census, or the refusal when it does not fit what the claims leave."""
    claim = Fraction(int(sites), SITE_DEN)
    left = pool - claimed
    if claim >= left:
        most = int(left * SITE_DEN) if left > 0 else 0
        fbp.refuse("R:kick-b3-atlas",
                   f"{sites} kick sites; the B3 atlas certifies at most {most} per run (1/225000000000 each, total "
                   f"within delta/2); required_ppb={-(-int(sites) // 225)}. No circuit built from this atlas keeps "
                   "its error within the budget; use .catalyticB2, or the ancilla-free lowering's B3 kick form")
    return claim


def _divide(fa, d2: Dict[str, Any], sites: int, rs: int, b_f: int) -> Dict[str, Any]:
    """The one division of the pool for B3, from the frozen B2 projection's own pool and claims."""
    pool, claimed = Fraction(d2["pool"]), Fraction(d2["claimed"])
    atlas = _atlas(sites, pool, claimed)
    avail = pool - claimed - atlas
    prep, prep_t = Fraction(0), 0.0
    if b_f:
        prep = min(pool / 10, avail / 2)
        fbp.need(0 < prep / (b_f - 3) < 1, "R:catalyst", f"a gradient of resolution {b_f} against a budget {float(prep)!r}")
        prep_t = float(fbp._spec().catalyst_prep_T(b_f, float(prep)))
    rest = avail - prep
    if rs:
        fbp.need(rest > 0, "R:budget", "no budget left for the run's rotations after the atlas and the preparation")
        eps = qft_overlay._lower_float(rest / rs)
        rate = fa.sc.ts_per_rotation_eps(eps)
    else:
        eps, rate = None, 0.0
    synthesis = rs * Fraction(eps) if rs else Fraction(0)
    total = claimed + atlas + prep + synthesis
    fbp.need(total <= pool, "R:ledger", f"the error ledger {float(total)!r} exceeds the pool {float(pool)!r}")
    return {"delta": d2["delta"], "pool": pool, "claimed": claimed, "atlas": atlas, "prep": prep, "prepT": prep_t,
            "rest": rest, "eps": eps, "rate": rate, "synthesis": synthesis, "total": total}


def _budget_json(d: Dict[str, Any]) -> Dict[str, Any]:
    return {"delta": d["delta"], "pool": str(d["pool"]), "claimed": str(d["claimed"]), "prepBudget": str(d["prep"]),
            "atlasClaim": str(d["atlas"]), "synthesisBudget": str(d["rest"]), "poolRule": POOL_RULE,
            "ledger": {"b3Atlas": str(d["atlas"]), "gradientPrepare": str(d["prep"]), "synthesis": str(d["synthesis"]),
                       "total": str(d["total"])}}


def _agrees_with_frozen(b2: Dict[str, Any], block: Dict[str, Any]) -> None:
    """The census this rule prices is the frozen projection's: the same sites, base, remainder and claims."""
    same = (block["b3Sites"] == b2["b2Sites"] and block["TBase"] == b2["TBase"] and block["rotations"] == b2["rotations"]
            and block["rsRotations"] == b2["rsRotations"]
            and block["budget"]["claimed"] == b2["budget"]["claimed"]
            and block["timeline"]["peakExtra"] == b2["timeline"]["peakExtra"])
    fbp.need(same, "R:primitive-sites", "this rule and the rule it extends disagree about the run's census")


def _block(b2: Dict[str, Any], d: Dict[str, Any], mode: str, sites: int, rs: int, qubits: int, extra: int,
           register: int, terms: Dict[str, int], bearing, with_probe: Dict[str, int], new_peak: int) -> Dict[str, Any]:
    phase_t = ab3.expected_T(sites)
    T = int(b2["TBase"]) + phase_t + rs * d["rate"] + d["prepT"]
    block = {
        "mode": mode, "pricingRule": RULE, "ruleSha256": rule_fingerprint(), "componentRules": fbp.component_rules(),
        "frozenRule": {"pricingRule": fbp.RULE, "ruleSha256": fbp.rule_fingerprint()}, "epoch": fbp.EPOCH,
        "primitive": "adaptiveB3", "backend": BACKEND, "board": "full",
        "tKind": "expectedAdaptive", "rankedTKind": "expectedAdaptive", "T": T, "rankedT": T, "tDeterministic": None,
        "tExpectedAdaptive": T, "TBase": int(b2["TBase"]), "rotations": int(b2["rotations"]), "b3Sites": sites,
        "b3PhaseT": phase_t, "b3PhaseTExact": str(ab3.PER_SITE * sites), "rsRotations": rs, "tPerRotation": d["rate"],
        "eps": d["eps"], "siteRule": fbp.SITE_RULE, "sites": [dict(r, b3Sites=r.get("b2Sites", r.get("b2SitesPerCall")))
                                                              for r in b2["sites"]],
        "families": b2["families"], "atlas": dict(ab3.ATLAS),
        "catalyst": {"bFamilies": register or None, "registerQubits": register, "prepBudget": str(d["prep"]),
                     "prepT": d["prepT"]},
        "budget": _budget_json(d),
        "timeline": {"terms": {str(k): v for k, v in terms.items()}, "withB3": {str(k): v for k, v in with_probe.items()},
                     "b3Bearing": [str(k) for k in bearing], "peakExtra": int(b2["timeline"]["peakExtra"]),
                     "newPeakExtra": new_peak},
        "workspaceQubits": extra, "catalystQubits": register, "qubits": qubits, "qubitRule": QUBIT_RULE,
        "keptScopes": b2.get("keptScopes", []),
        "tNote": "T = TBase + ceil(b3Sites 114001/100) + rsRotations * tPerRotation + catalyst.prepT (an expectation)",
    }
    _agrees_with_frozen(b2, block)
    return block


def _from_reference_b2(b2: Dict[str, Any], mode: str) -> Dict[str, Any]:
    """B3 on a reference-run census (plain, or with a design): the frozen B2
    projection's census, its pool re-divided for the atlas, its frame re-drawn with the probe where B2 held its carries."""
    sites, rs = int(b2["b2Sites"]), int(b2["rsRotations"])
    b_f = int(b2["catalyst"]["bFamilies"] or 0)
    d = _divide(fbp._fa(), b2["budget"], sites, rs, b_f)
    carries = int(b2["catalyst"]["b2"]) - 3
    bearing = list(b2["timeline"]["b2Bearing"])
    terms = {k: int(v) - (carries if k in bearing else 0) for k, v in b2["timeline"]["withB2"].items()}
    with_probe = {k: v + (1 if k in bearing else 0) for k, v in terms.items()}
    new_peak = max(with_probe.values())
    extra = max(0, new_peak - int(b2["timeline"]["peakExtra"]))
    q0 = int(b2["qubits"]) - int(b2["catalystQubits"]) - int(b2["workspaceQubits"])
    block = _block(b2, d, mode, sites, rs, q0 + b_f + extra, extra, b_f, terms, bearing, with_probe, new_peak)
    if "phaseSteps" in b2:
        block["phaseSteps"] = b2["phaseSteps"]
    return block


def project_reference(policy, coherent, selection, *, design=None, measured: bool = False, keep_rs=()) -> Dict[str, Any]:
    """adaptiveB3 on the reference run (coherent, or measured), with or without a design (QFT families, catalytic
    phase-product steps): the census is the catalyticB2 projection's (`steps_compose.project_primitive`, which is
    `full_board_primitive.project_reference` itself without a step)."""
    _check_selection(selection)
    from . import steps_compose
    b2 = steps_compose.project_primitive(policy, coherent, B2_SELECTION, design=design, measured=measured,
                                         keep_rs=keep_rs)
    return _from_reference_b2(b2, "full-board-primitive-b3-reference-" + ("measured" if measured else "coherent"))


def project_aqft(policy, coherent, aqft_block, selection, *, design=None, fallback=None, keep_rs=()) -> Dict[str, Any]:
    """adaptiveB3 beside forshor_aqft's driver on the reference run (measured or coherent): the census is catalyticB2's beside the
    same driver (`aqft_primitive.project`, which refuses by name what it does not price), re-divided for the atlas, the
    probe where B2 held its carries."""
    _check_selection(selection)
    from . import aqft_primitive
    b2 = aqft_primitive.project(policy, coherent, aqft_block, B2_SELECTION, design=design, fallback=fallback,
                                keep_rs=keep_rs)
    block = _from_reference_b2(b2, AQFT_MODE if b2["mode"] == aqft_primitive.MODE else AQFT_COHERENT_MODE)
    block["driverFamilies"] = b2["driverFamilies"]
    return block


def project_hybrid(policy, coherent, bound, selection, *, design=None, scaled_route=None, keep_rs=()) -> Dict[str, Any]:
    """adaptiveB3 on the HRS-PP-hybrid run: the frozen catalyticB2 hybrid projection's census, re-divided for the atlas,
    the probe on every B3-bearing slot's term."""
    _check_selection(selection)
    if getattr(bound, "phase_steps", None):
        from . import steps_compose          # catalytic Steps 1/2/5 beside the hybrid: catalyticB2's composed census
        b2 = steps_compose.project_primitive_hybrid(policy, coherent, bound, B2_SELECTION, keep_rs=keep_rs)
    else:
        b2 = fbp.project_hybrid(policy, coherent, bound, B2_SELECTION, design=design, scaled_route=scaled_route,
                                keep_rs=keep_rs)
    sites, rs = int(b2["b2Sites"]), int(b2["rsRotations"])
    b_f = int(b2["catalyst"]["bFamilies"] or 0)
    d = _divide(fbp._fa(), b2["budget"], sites, rs, b_f)
    bearing = list(b2["timeline"]["b2Bearing"])
    terms = {k: int(v) for k, v in b2["timeline"]["designedTerms"].items()}
    with_probe = {k: v + (1 if k in bearing else 0) for k, v in terms.items()}
    # The frozen projection's other peak candidates: the hybrid's own workspace beside the run's peak, and (coherent)
    # the exponent IQFT, which holds one probe where B2 held its carries.
    from . import comparator_overlay as co
    h = co.project(policy, coherent, bound, design=design, scaled_route=scaled_route)
    candidates = [int(bound.peak_extra) + int(h["workspaceQubits"]), *with_probe.values()]
    if bound.readout == "coherent":
        candidates.append(int(bound.exponent_qft_peak) + 1)
    new_peak = max(candidates)
    block = _block(b2, d, "full-board-primitive-b3-hybrid-" + bound.readout, sites, rs,
                   int(bound.base) + new_peak + b_f, new_peak - int(bound.peak_extra), b_f, terms, bearing, with_probe,
                   new_peak)
    block["hybridWithoutPrimitive"] = b2["hybridWithoutPrimitive"]
    if "phaseSteps" in b2:
        block["phaseSteps"] = b2["phaseSteps"]
    return block


def expected_with(policy, coherent, view_full, rotations):
    """(`fullRun.expected`, `fullRun.synthesis`) for synthesis methods beside adaptiveB3: the composition is the one beside
    catalyticB2 (`steps_compose.expected_with`), on this projection. Expectations add, so an expected base plus the
    methods' expected terms is the run's expected T; the kept rotations are priced at this projection's eps, which is
    what the division above left them. The composers read the projection's numbers only (T, qubits, rsRotations,
    tPerRotation, eps, budget, keptScopes, phaseSteps); their guard names catalyticB2, the one full-board primitive when
    they were written, so they are handed this projection's numbers under that guard's key and nothing else."""
    from . import steps_compose
    prim = view_full["primitive"]
    fbp.need(prim.get("pricingRule") == RULE, "R:primitive-expected", "not an adaptiveB3 full-board projection")
    frame = dict(prim, primitive="catalyticB2")
    return steps_compose.expected_with(policy, coherent, dict(view_full, primitive=frame), rotations)


def panel_block(result: Dict[str, Any]) -> Dict[str, Any]:
    """The re-derivable summary of a projection, for a panel's `fullRun.primitive` (as `full_board_primitive.panel_block`
    for catalyticB2): every number the price is made of, and the exact ledger."""
    c, b = result["catalyst"], result["budget"]
    out = {k: result[k] for k in PANEL_KEYS}
    out["catalyst"] = {"bFamilies": c["bFamilies"], "registerQubits": c["registerQubits"], "prepBudget": c["prepBudget"],
                       "prepT": c["prepT"]}
    out["budget"] = {"delta": b["delta"], "pool": b["pool"], "claimed": b["claimed"], "prepBudget": b["prepBudget"],
                     "atlasClaim": b["atlasClaim"], "synthesisBudget": b["synthesisBudget"],
                     "ledger": dict(b["ledger"])}
    out["timeline"] = {"peakExtra": result["timeline"]["peakExtra"], "newPeakExtra": result["timeline"]["newPeakExtra"]}
    return out
