"""A rotations PhaseProduct leaf beside forshor_aqft's driver on the REFERENCE multiplication (rule-freeing row C4, RULE-139).

This module grants no publication authority and is NOT an epoch input. It edits no overlay: `aqft_overlay` (the driver block
is the base), `full_leaf_overlay` (its scope helpers and its block builder) and `fallback_overlay` are imported and reused,
never edited, so every price without a driver keeps its bytes.

THE COMPOSITION. The driver block has divided the pool once (its allowance carved, the rest over the driver-patched rotation
total R' at one tolerance eps); a rotations leaf keeps that tolerance, as it does beside every other base (`full_leaf_overlay`:
a channel is synthesised at diamond distance 2 eps, nothing is re-divided):

    tExpected = T_driver + sum over scopes R_scope (rate(method_scope, eps) - tPerRotation) + (prep_new - prep_old)

THE SITES. The leaf takes every PhaseProduct leaf site the driver left alone: the native QFT families no driver role builds
(their twiddle products) and the four steps (the frozen coherent parts; the driver builds Fourier transforms only). A family
a driver role builds is NOT a leaf site: its transforms are the driver's direct controlled phases (the census patch of
`aqft_overlay`), so its rotations are with the rest of the run (the feed-forward phases and those), priced by the global
method. A per-site field still overrides the leaf at its site; a method on a driver-built family is `R:aqft-synthesis`.

An arithmeticCT role is a driver-built family like the others (its table's middles are its own transforms' rotations, with
the rest of the run). Beside a full-run QFT design the base is the joint block and a designed family's band is a leaf site
as it is without the driver (`full_leaf_overlay`); on the coherent run the base is the driver's coherent block, the exponent
IQFT a native family (leaf sites) and there are no feed-forward phases; a method on the exponent IQFT beside the leaf is
refused there as without the driver (`coherent_leaf_overlay.EXPONENT_REFUSAL`).
The cma form and the uniform form (catalyticB2) beside a driver are refused by name (`R:leaf-aqft`): the uniform leaf is
catalyticB2, priced as the full-board primitive beside the driver (`aqft_primitive`).
"""
from __future__ import annotations

from hashlib import sha256
from pathlib import Path
from typing import Any, Dict

from . import aqft_expected as ae, aqft_overlay, fallback_overlay as fo, full_leaf_overlay as fl

ROUTE = "reference-measured"
RULE = "aqft-rotations-leaf-v1"


def rule_fingerprint() -> str:
    return sha256(Path(__file__).read_bytes()).hexdigest()


def _refuse(why: str):
    raise fl.LeafRefused(f"R:leaf-aqft: {why}")


def project(P, full, view_full, leaf, *, design=None, measured: bool = True, fallback=None) -> Dict[str, Any]:
    """The `fullRun["leaf"]` block of a rotations leaf on the driver-patched reference run (`view_full["aqft"]`)."""
    lf = fl.leaf_of(leaf)
    fl._check(full)
    if lf["form"] != "rotations":
        _refuse(f"a {lf['form']} PhaseProduct leaf beside an approximate-QFT driver on the reference multiplication is not "
                "priced; the rotations leaf is")
    block = view_full.get("aqft")
    if block is None or block.get("mode") not in (aqft_overlay.MODE, aqft_overlay.COHERENT_MODE) \
            or (block.get("mode") == aqft_overlay.MODE) != bool(measured):
        _refuse("a rotations leaf beside the driver is priced on the driver's reference block (measured or coherent)")
    measured = block["mode"] == aqft_overlay.MODE
    if any(k in view_full for k in ("primitive", "hybrid", "readoutQft", "qft")):
        _refuse("a rotations leaf beside the driver is priced on the driver block alone")
    if block.get("phaseSteps") or (block.get("design") or {}).get("phaseSteps"):
        _refuse("a rotations leaf beside the driver and a catalytic phase-product step is not priced: the step's leaves are "
                "the step's, not rotations a leaf can take")
    families_named, steps_named, glob = fl._split_fallback(fallback)
    if not measured and "exponent" in (fallback or {}):
        from .coherent_synthesis import EXPONENT
        from .coherent_leaf_overlay import EXPONENT_REFUSAL
        fl.need(EXPONENT not in (fallback or {}), *EXPONENT_REFUSAL.split(": ", 1))
    built = set(ae.driver_families(block))
    ae.check_methods(built, {**families_named, **steps_named, fo.GLOBAL: glob})
    shielded = sorted(f for f in families_named if f in built)         # explicit Ross-Selinger (methods were refused above)
    families_named = {f: m for f, m in families_named.items() if f not in built}
    designed = {f: e for f, e in ((block.get("design") or {}).get("families") or {}).items()
                if e.get("construction") != "native"}
    base = dict(ae.base_of(block), budget={**block["budget"], "allowances": block["budget"]["allowance"]})
    fams = fl._reference_family_rotations(full, designed, measured)
    step_rot = fo._step_parts(full)
    scopes: Dict[str, Dict[str, Any]] = {}
    leaf_keys, classes = [], {}
    for f, c in fams.items():
        if f in built:
            continue
        if f in families_named:
            scopes[f] = dict(c, method=families_named[f])
        else:
            scopes[f"qft:{f}"] = dict(c, method=lf["method"])
            leaf_keys.append(f"qft:{f}")
    for s in fl.STEPS:
        if s in steps_named:
            scopes[s] = {"rotations": step_rot[s], "method": steps_named[s], "construction": "coherent part"}
        else:
            scopes[s + ":leaf"] = {"rotations": step_rot[s], "method": lf["method"], "construction": "coherent part"}
            leaf_keys.append(s + ":leaf")
    driver_rot = sum(int(r["rotations"]) * int(r["calls"]) for r in block["roles"].values())
    other = (int(full["widths"]["xW"]) - 1 if measured else 0) + driver_rot
    for f in shielded:                        # an explicit Ross-Selinger keeps the driver's rotations at the run's rate
        n = ae.family_rotations(block, f)
        scopes[f] = {"rotations": n, "method": fo.DEFAULT, "construction": "driver"}
        other -= n
    fl._rest(scopes, other, glob)
    fl._partition(int(base["rotations"]), scopes, "the driver-patched reference run")
    for k in leaf_keys:
        classes[k.replace(":leaf", "")] = int(scopes[k]["rotations"])
    detail, terms = fl._methods_on(base, scopes, ROUTE, leaf_keys)
    return fl._rotations_block(lf, base, detail, terms, classes, leaf_keys, ROUTE)["leaf"]
