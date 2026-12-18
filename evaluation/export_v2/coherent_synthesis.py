"""Synthesis methods on the COHERENT run (freeing row G2): the reference multiplier's, and the exponent IQFT's, on both
coherent routes.

`fallback_overlay` prices the methods (fallback, mixed fallback, direct) beside the semiclassical readout and beside the
coherent HRS-PP-hybrid, and refuses two things there that are not about the circuit: the coherent REFERENCE run offers no
method, and `exponentRotations` is refused on every route because the semiclassical run has no exponent register.
On the coherent run the exponent register's inverse QFT is a site like the three other QFT families: one call at width
xW, its rotations a census row of the frozen coherent run (`qft_overlay.FAMILY_WIDTH["exponent"]`) or of the hybrid's
census (`iqftRotations`). This module adds exactly those two routes, on top of `fallback_overlay`'s own pricing
(`fallback_overlay.project` is called, never copied; `fallback_overlay.py` is untouched, so its published `ruleSha256`
stays what it was):

  reference-coherent   the plain coherent price, or `fullRun.qft` (the coherent design of `qft_overlay` /
                       `coherent_design_overlay`) as the base; sites: data, work, scratch, exponent, the four steps, rest;
  hybrid-coherent      only when the exponent site is named (`exponentRotations`): the coherent hybrid's own projection as
                       the base, `fallback_overlay.sites_of`'s sites plus the exponent site. A coherent hybrid with no
                       exponent method is `fallback_overlay.priced_of` exactly as before and never reaches this module.

One census, one division of the pool, the error ledger unchanged: a method re-synthesises the rotations of the site it
names at the base's own per-rotation tolerance (`fallback_overlay` module docstring), the exponent IQFT's rotations
included, and the global method reaches them when `exponent` is not named. The exponent site's rotations are the
native IQFT's (`PolicyQFT(xW)`), or the designed band's when the base banded it; a catalytic exponent family has no
synthesised rotation (`R:fallback-catalytic`), exactly as a catalytic data family. A catalytic phase-product step beside a
method (one ledger holds both: the step's allowance and the gradient's preparation are the base's, the methods re-price
only the rotations the base still holds) is priced when the base carries it; whether the combination is OFFERED is the gate's.

Published shape: `fullRun.expected` and `fullRun.synthesis` as for the measured routes; `synthesis.route` is
`reference-coherent` or `hybrid-coherent`, the exponent site is named `exponent` (scope `qft:exponent`), and the
synthesis key a duplicate check reads (`duplicate_key`) names `exponent` only when the design names it.
"""
from __future__ import annotations

import copy
from typing import Any, Dict, Optional, Tuple

from . import expected_t, fallback_overlay as fo, mapping, qft_overlay

EXPONENT = "exponent"
ROUTES = ("reference-coherent", "hybrid-coherent")
#: The sites a coherent route's synthesis price may carry: the semiclassical routes' sites and `exponent`.
SITES = {"reference-coherent": fo.REFERENCE_FAMILIES + (EXPONENT,) + fo.STEPS + (fo.REST,),
         "hybrid-coherent": fo.HYBRID_FAMILIES + (EXPONENT,) + ("step1", "step2", "step5", fo.REST)}
#: The one scope label the base module does not have.
EXPONENT_SCOPE = "qft:exponent"


# ============================================================================ the selection
def _split(selection, hybrid):
    """`fallback_overlay.split_rotations`, except that beside the hybrid a method on `step4` is kept (freeing:A2: the hybrid's own
    P4 sites, `hybrid_compose.split_rotations`; every other selection is the frozen split's answer)."""    # freeing:integration
    if hybrid:
        from . import hybrid_compose
        return hybrid_compose.split_rotations(selection, hybrid=True)
    return fo.split_rotations(selection, hybrid=False)


def split_rotations(selection, *, hybrid: bool = False) -> Tuple[Any, Dict[str, str]]:
    """`fallback_overlay.split_rotations` for a selection beside the COHERENT readout: the same split and refusals, with
    the exponent family's `rotation_backend` accepted as the `exponent` site. A selection that names no exponent rotation
    backend is `fallback_overlay.split_rotations`' answer itself."""
    qft = ((selection.get("design") or {}).get("qft") if fo._mapping(selection) and fo._mapping(selection.get("design"))
           else None)
    value = qft.get(EXPONENT) if fo._mapping(qft) else None
    if not (fo._mapping(value) and fo.ROTATION_FIELD in value):
        return _split(selection, hybrid)
    method = fo._method(value[fo.ROTATION_FIELD], "QFT family 'exponent' rotation_backend")
    rest = {k: v for k, v in value.items() if k != fo.ROTATION_FIELD}
    fo.need(method == fo.DEFAULT or rest.get("backend") != "catalytic", "R:fallback-catalytic",
            "QFT family 'exponent' is catalytic: its kept phases are exact additions into the shared gradient, so it has "
            "no synthesised rotation for a synthesis method")
    work = copy.deepcopy(dict(selection))
    if rest:
        work["design"]["qft"][EXPONENT] = rest
    else:
        del work["design"]["qft"][EXPONENT]
    stripped, rotations = _split(work, hybrid)
    rotations = dict(rotations, **{EXPONENT: method})
    if all(m == fo.DEFAULT for m in rotations.values()):
        return stripped, {}
    return stripped, dict(sorted(rotations.items()))


def strip_document(document, *, hybrid: bool):
    """`fallback_overlay.strip_document` with `split_rotations` above."""
    selection = document.get("submitted_full_run")
    stripped, rotations = split_rotations(selection, hybrid=hybrid)
    if stripped is selection:
        return document, {}
    out = dict(document)
    body = stripped["design"]
    if body.get("qft") or any(k not in ("schema", "qft", "modmul") for k in body):
        out["submitted_full_run"] = stripped
    else:
        del out["submitted_full_run"]
    return out, rotations


def duplicate_key(rotations: Optional[Dict[str, str]], *, hybrid: bool = False) -> Optional[Dict[str, str]]:
    """`fallback_overlay.duplicate_key` for a coherent run: the resolved methods of every site the route offers, and the
    exponent's only when the design names it (an unnamed exponent resolves like `rest`, so the key of every design that
    was priced before is unchanged)."""
    key = fo.duplicate_key(rotations, hybrid=hybrid)
    glob = (rotations or {}).get(fo.GLOBAL, fo.DEFAULT)
    named = (rotations or {}).get(EXPONENT, glob)
    if named == glob:
        return key          # an exponent that resolves like the rest of the run is the design without it
    return dict(key or {site: fo.DEFAULT for site in
                        (fo.HYBRID_FAMILIES if hybrid else fo.REFERENCE_FAMILIES) + fo.STEPS + (fo.REST,)},
                **{EXPONENT: named})


# ============================================================================ the sites
def _plain_base(coherent) -> Dict[str, Any]:
    """The coherent run as a base projection, in the keys `fallback_overlay.project` reads."""
    return {"T": coherent["T"], "rotations": int(coherent["rotations"]), "tPerRotation": coherent["T_per_rotation"],
            "eps": coherent["eps"], "mode": "coherent-reference"}


def base_of(coherent, view_full) -> Tuple[Dict[str, Any], str]:
    """`(base projection, route)` for a coherent full-run view holding its deterministic blocks: the hybrid's block,
    `fullRun.qft` (the design), or the plain coherent price. A view that holds the measured readout is not this module's."""
    fo.need("readout" not in view_full and "readoutQft" not in view_full, "R:fallback-route",
            "a coherent synthesis price starts from the coherent run, not the semiclassical readout")
    if "hybrid" in view_full:
        route = fo.HYBRID_ROUTES.get(view_full["hybrid"].get("mode"))
        fo.need(route == "hybrid-coherent", "R:fallback-route", "a coherent synthesis price starts from the coherent hybrid")
        return view_full["hybrid"], route
    base = dict(view_full["qft"]) if "qft" in view_full else _plain_base(coherent)
    plain = {k: v for k, v in view_full.items() if k not in ("expected", "synthesis")}
    # freeing:integration begin -- the published panel's `qubits` is the live peak (`mapping.full_run_of`: `qubits_peak`), and the
    # publisher ranks the deterministic price from THAT panel; the engine view's own `qubits` is the static layout total. The base
    # of the expected block is the number the publisher re-derives, or `expected_t.check` refuses a block it was handed.
    if "qubits_peak" in plain:
        plain["qubits"] = plain["qubits_peak"]
    # freeing:integration end
    ranked = mapping._deterministic_price_of(plain)
    fo.need(ranked["T"] == base["T"], "R:fallback-route", "the ranked plain price is not the base projection's")
    base["qubits"] = int(ranked["qubits"])
    return base, "reference-coherent"


def exponent_rotations(coherent, base, route) -> Dict[str, Any]:
    """The exponent IQFT's synthesised rotations on the run `base` prices: the designed band's, or the native IQFT's.
    Refuses, by name, a catalytic exponent family (no rotation) and a run that has none."""
    if route == "hybrid-coherent":
        entry = (base.get("families") or {}).get(EXPONENT)
        if entry is not None:
            (member,) = entry["members"]
            fo.need(member.get("construction") == "banded", "R:fallback-catalytic",
                    f"QFT family 'exponent' is built as {member.get('construction')!r}: no synthesised rotation")
            rot, construction = int(member["bandedRotations"]) * int(member["count"]), "banded"
        else:
            rot, construction = int(base["iqftRotations"]), "native"
        width = int(base["rounds"])
    else:
        c = fo.reference_rotations(coherent, base, [EXPONENT])[EXPONENT]
        rot, construction, width = c["rotations"], c["construction"], c["width"]
    fo.need(rot >= 1, "R:fallback-census", "the exponent IQFT has no synthesised rotation")
    return {"rotations": rot, "construction": construction, "width": width, "count": 1}


def sites_of(coherent, base, rotations, *, route: str) -> Dict[str, Dict[str, Any]]:
    """`fallback_overlay.sites_of` for a coherent route, with the `exponent` site. The exponent's rotations are named (and
    so left out of `rest`) only when the design names the site; otherwise the global method reaches them as part of `rest`."""
    if EXPONENT not in rotations:
        return fo.sites_of(coherent, base, rotations, route=route)
    exp = exponent_rotations(coherent, base, route)
    others = {k: v for k, v in rotations.items() if k != EXPONENT}
    out = fo.sites_of(coherent, dict(base, rotations=int(base["rotations"]) - exp["rotations"]), others, route=route) \
        if others else {}
    out[EXPONENT] = dict(exp, method=rotations[EXPONENT])
    named = sum(int(v["rotations"]) for k, v in out.items() if k != fo.REST)
    fo.need(named <= int(base["rotations"]), "R:fallback-census",
            f"the named sites' {named} rotations are not part of the run's {int(base['rotations'])}")
    return out


# ============================================================================ the price
def terms(detail) -> list:
    """`fallback_overlay.terms` with the exponent site (scope `qft:exponent`) between the families and the steps."""
    rs = detail["tPerRotationRossSelinger"]
    sites = detail["sites"]
    order = [f for f in fo.REFERENCE_FAMILIES + ("comparator", EXPONENT) if f in sites] + \
        [s for s in fo.STEPS if s in sites] + ([fo.REST] if fo.REST in sites else [])
    out, charged = [], False
    for site in order:
        c = sites[site]
        if c["method"] == fo.DEFAULT or not int(c["rotations"]):
            continue
        q = int(c["method"] in fo.CHANNELS and not charged and site == detail.get("afPeakScope", site))
        charged |= bool(q)
        scope = EXPONENT_SCOPE if site == EXPONENT else fo.SCOPE[site]
        out.append(expected_t.term(method=fo.TERM_METHOD[c["method"]], scope=scope, sites=int(c["rotations"]),
                                   T=int(c["rotations"]) * (c["tPerRotation"] - rs), qubits=q, rule=fo.RULE,
                                   ruleSha256=detail["ruleSha256"], basis=fo.BASIS[c["method"]]))
    prep = detail.get("catalystPrep")
    if prep:
        q = int(prep["method"] in fo.CHANNELS and not charged and "afPeakScope" not in detail)
        out.append(expected_t.term(method=fo.TERM_METHOD[prep["method"]], scope="catalyst:preparation",
                                   sites=int(prep["rotations"]), T=prep["deltaT"], qubits=q, rule=fo.RULE,
                                   ruleSha256=detail["ruleSha256"], basis=fo.BASIS[prep["method"]]))
    return out


def _af_peak_scope(windows, rotations):
    # AF J5 normally peaks at Step 3, which has no rotations. The measured
    # ancilla is live only in a rotating window using a channel method.
    scopes = {"qftData": "data", "qftWork": "work", "qftScratch": "scratch",
              "exponentQft": EXPONENT}
    default = rotations.get(fo.GLOBAL, fo.DEFAULT)
    peak = max(width for _, width, _ in windows)
    # HRS can instead peak during the exponent IQFT. Charge the winning scope
    # (or the global remainder), even if an earlier window also used fallback.
    for name, width, rotating in windows:
        site = scopes.get(name, name)
        if width == peak and rotating and rotations.get(site, default) in fo.CHANNELS:
            return site if site in rotations else fo.REST
    return None


def _af_channel_extra(windows, rotations):
    return int(_af_peak_scope(windows, rotations) is not None)


def priced_of(policy, coherent, view_full, rotations) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    """`(fullRun.expected, fullRun.synthesis)` of a coherent run's synthesis design, on a view that already holds its
    deterministic blocks (`pricing.full_hooks`)."""
    base, route = base_of(coherent, view_full)
    steps = sorted(s for s in (base.get("phaseSteps") or {}).get("steps", {}))
    fo.need(not (steps and any(v != fo.DEFAULT for v in rotations.values())), "R:fallback-catalytic-step",
            f"a synthesis method with the catalytic phase-product step(s) {steps}: the two are not priced together")
    detail = fo.project(base, sites_of(coherent, base, rotations, route=route), route=route)
    from .shave_provider import ShavedProvider
    if isinstance(policy, ShavedProvider):
        windows = (base["windows"] if route == "hybrid-coherent" else
                   policy.peak_windows("coherent", coherent["delta"]))
        peak_scope = _af_peak_scope(windows, rotations)
        extra = int(peak_scope is not None)
        detail.update(qubits=int(base["qubits"]) + extra, measuredAncillaQubits=extra, afPeakScope=peak_scope)
    block = expected_t.compose({"T": base["T"], "qubits": base["qubits"]}, terms(detail))
    fo.need(abs(block["T"] - detail["tExpected"]) <= 1e-9 * detail["tExpected"] and block["qubits"] == detail["qubits"],
            "R:fallback-census", "the published terms do not reproduce the priced expected T")
    return block, fo.synthesis_of(detail, rotations)
