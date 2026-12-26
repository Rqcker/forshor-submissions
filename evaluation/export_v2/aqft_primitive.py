"""`submittedPrimitive := .catalyticB2` beside forshor_aqft's driver on the REFERENCE multiplication (rule-freeing row C5, RULE-130).

This module grants no publication authority and is NOT an epoch input. It edits no overlay: `aqft_overlay` (the driver's
census patch, allowance and site terms), `full_board_primitive` (B2's division of the pool, gradient and per-site T) and
`qft_overlay` (the live-qubit timeline) are imported and reused, never edited.

THE COMPOSITION (one census, one division of the pool, one gradient). `aqft_overlay.project` has patched the measured census
(each approximated role's `PolicyQFT(w)` replaced at all its calls by direct controlled phases) and carved the driver's
allowance. B2 then takes every PhaseProduct-leaf rotation the driver left alone, exactly as `full_board_primitive` names them:

  SITES      the Step 1/2/4/5 product parts and every native QFT part NOT built by a driver role. A driver-built family is
             not a site: its transforms are the driver's direct controlled phases (the census patch), so their rotations
             stay Ross-Selinger at the run's rate, with the feed-forward phases. The census must partition (checked):
             rs = sites-free rotations = (rounds - 1) + the driver's own rotations.
  POOL       claimed = the driver's allowance; `full_board_primitive.divide` carves prep and B2's share and divides the rest
             over the Ross-Selinger rotations (b_f = 0: no catalytic family).
  GRADIENT   one register of b2 - 3 qubits, prepared once (`divide`).
  TIMELINE   the driver's sites hold their own term (`aqft_overlay`: one And temporary for a direct-phase site, the table's
             peak for arithmeticCT) in place of the native one; every other timeline site that holds a B2 site is charged
             B2's b2 - 3 carries (an upper bound, `full_board_primitive`'s rule).

T = TBase' + S (AND_T (b2 - 3) + 1) + R_rs ts_per_rotation_eps(eps) + catalyst_prep_T, TBase' the driver's census.

ALSO PRICED. An arithmeticCT role is a driver-built family like the others: its table's middles are its transforms' own
rotations, Ross-Selinger at the run's rate (the role's term holds the table's peak). A full-run QFT design on the other
families is the joint block's census: a designed family is not a site (its band stays rotations), its allowance is a claim
and a catalytic family's gradient is the one register (b_f). The coherent run is the driver's coherent block: no
feed-forward phases, the exponent IQFT a native family (sites, unless designed). Catalytic phase-product steps are the
driver block's own (`steps_compose.project_driver`): a step wins its sites, the primitive owns its residual leaves and every
other PhaseProduct-leaf rotation, the steps' allowances are claims and the gradient is sized at least every step's W.
Synthesis methods keep the scopes they name as rotations and are priced on this projection (`expected_with`); a method on a
driver-built family is refused by name.
"""
from __future__ import annotations

from fractions import Fraction
from hashlib import sha256
from pathlib import Path
from typing import Any, Dict

from . import aqft_expected as ae, aqft_overlay, engine, full_board_primitive as fbp, pp_provider, qft_overlay

RULE = "full-board-primitive-b2-aqft-v1"
MODE = "full-board-primitive-aqft-reference-measured"
COHERENT_MODE = "full-board-primitive-aqft-reference-coherent"
REFUSAL = "R:exclusive"


def rule_fingerprint() -> str:
    return sha256(Path(__file__).read_bytes()).hexdigest()


def _built(aqft_block) -> set:
    return {aqft_overlay.ROLE_FAMILY[r] for r in aqft_block["roles"]}


def _designed(aqft_block) -> Dict[str, Any]:
    """The design's substituted families beside the driver (`aqft_overlay.project`'s joint block), {} without one."""
    fams = (aqft_block.get("design") or {}).get("families") or {}
    return {f: e for f, e in fams.items() if e.get("construction") != "native"}


def _driver_rotations(aqft_block, families=None) -> int:
    return sum(int(r["rotations"]) * int(r["calls"]) for r in aqft_block["roles"].values()
               if families is None or r["family"] in families)


def _banded_rotations(designed, families=None) -> int:
    return sum(int(e.get("bandedRotations", 0)) * int(e["count"]) for f, e in designed.items()
               if e.get("construction") == "banded" and (families is None or f in families))


def check_methods(aqft_block, rotations) -> None:
    """A method on a family a driver role builds names rotations the run no longer has (`aqft_expected`'s rule)."""
    from . import fallback_overlay as fo
    taken = sorted(f for f in _built(aqft_block) if dict(rotations or {}).get(f, fo.DEFAULT) != fo.DEFAULT)
    if taken:
        fbp.refuse(ae.BLOCKED, f"an approximate-QFT driver beside a synthesis method on {taken}: the driver replaces those "
                               "families' transforms; a global method, a step method or a method on a family the driver "
                               "does not build is priced")


def project(policy, coherent, aqft_block, selection, *, design=None, fallback=None, keep_rs=()) -> Dict[str, Any]:
    """catalyticB2 on the driver-patched reference run (measured or coherent); `aqft_block` is `aqft_overlay.project`'s
    result, with the design's families beside the driver when it priced one. `keep_rs`: the scopes a synthesis method
    names (QFT families the driver does not build, steps), kept as rotations (one method per site)."""
    fa = engine.load().fullalg
    fbp._check(fa, coherent)
    primitive = fbp.primitive_of(selection)
    measured = aqft_block.get("mode") == aqft_overlay.MODE
    if not measured and aqft_block.get("mode") != aqft_overlay.COHERENT_MODE:
        fbp.refuse(REFUSAL, "catalyticB2 beside the driver is priced on the driver's reference run (measured or coherent)")
    check_methods(aqft_block, fallback)
    roles = aqft_block["roles"]
    built = _built(aqft_block)
    designed = _designed(aqft_block)
    from . import fallback_overlay as fo
    widths = coherent["widths"]
    built_widths = {int(qft_overlay.FAMILY_WIDTH[f](widths)) for f in built}
    designed_widths = {int(qft_overlay.FAMILY_WIDTH[f](widths)) for f in designed}
    kept = set(keep_rs)
    fbp.need(kept <= set(qft_overlay.FAMILY_WIDTH) | set(fbp.REFERENCE_STEPS) and not (kept & built), "R:primitive-expected",
             f"the expected-T scopes {sorted(kept)} must be QFT families the driver does not build or the steps")
    kept_widths = {int(qft_overlay.FAMILY_WIDTH[f](widths)) for f in kept if f in qft_overlay.FAMILY_WIDTH and f not in designed}
    kept_steps = {f for f in kept if f in fbp.REFERENCE_STEPS}
    rounds = int(aqft_block["rounds"])
    skip = rounds if measured else None
    base, rotations, peak_extra = int(aqft_block["TBase"]), int(aqft_block["rotations"]), int(aqft_block["peakExtra"])
    # Catalytic phase-product steps (`steps_compose.project_driver` priced them into the driver block): a step wins its
    # sites (its leaves are additions into the shared gradient), the primitive owns its residual leaves and every other
    # PhaseProduct-leaf rotation, as `steps_compose.project_primitive` composes them without the driver.
    from . import phase_overlay, steps_compose
    phase_plan = steps_compose.plan_steps(policy, coherent, design) if steps_compose.steps_of(design) else {}
    fbp.need(bool(phase_plan) == bool((aqft_block.get("design") or {}).get("phaseSteps")), "R:primitive-sites",
             "the driver block and the design disagree about the catalytic phase-product steps")
    fbp.need(not (kept & set(phase_plan)), "R:fallback-catalytic-step",
             f"the phase-product step(s) {sorted(kept & set(phase_plan))} are catalytic and also kept as rotations")
    step_parts = fo._step_parts(coherent)
    residual, rows = 0, []
    for step, p in phase_plan.items():
        fbp.need(step_parts[step] == int(p["sitesRemoved"]) + int(p.get("rotationSites", 0)), "R:primitive-sites",
                 f"the {step} census holds {step_parts[step]} rotations, the step's plan {p['sitesRemoved']} removed and "
                 f"{p.get('rotationSites', 0)} kept")
        residual += int(p.get("rotationSites", 0))
        if int(p.get("rotationSites", 0)):
            rows.append({"part": f"{step} residual leaves", "site": "phase_product", "xw": None, "count": 1,
                         "b2Sites": int(p["rotationSites"])})
    sites, kept_rotations = residual, 0
    for p in coherent["parts"]:
        if fo.reference_step_of(coherent, p) in phase_plan:
            continue                                   # a catalytic step: its leaves are additions, its residual is above
        if (p["site"] == "qft" and int(p["xw"]) in kept_widths) or fo.reference_step_of(coherent, p) in kept_steps:
            kept_rotations += int(p["rotations"])
            continue
        native_qft = (p["site"] == "qft" and int(p["xw"]) not in built_widths | designed_widths
                      and int(p["xw"]) != skip)
        if p["site"] in fbp.REFERENCE_PP_SITES or native_qft:
            sites += int(p["rotations"])
            rows.append({"part": p["part"], "site": p["site"], "xw": p["xw"], "count": p["count"],
                         "b2Sites": int(p["rotations"])})
    rs = rotations - sites
    driver_rot = _driver_rotations(aqft_block)
    want = (rounds - 1 if measured else 0) + driver_rot + kept_rotations + _banded_rotations(designed)
    fbp.need(rs == want, "R:primitive-sites",
             f"the census's Ross-Selinger remainder {rs} is not the feed-forward, driver, kept and banded rotations {want}")
    claimed_design = sum((Fraction(e["allowance"]) for e in designed.values()), Fraction(0))
    st_claimed, st_bounds, st_w = steps_compose.step_claims(phase_plan)
    claimed = Fraction(aqft_block["budget"]["allowance"]) + claimed_design + st_claimed
    b_f = max([int(e["b"]) for e in designed.values() if e["construction"] == "bandedMerged"] + [st_w, 0])
    d = fbp.divide(coherent["delta"], sites=sites, rs_rotations=rs, claimed=claimed, b_f=b_f)
    T = base + sites * d["perSiteT"] + rs * d["rate"] + d["prepT"]

    lp = pp_provider.of(policy)
    native = qft_overlay._site_extras(fa, policy, coherent, measured)
    fbp.need(max(native.values()) == peak_extra, "R:qubits",
             "the live-qubit timeline does not reproduce the run's peak extra")
    terms = dict(native)
    for role, r in roles.items():
        f = aqft_overlay.ROLE_FAMILY[role]
        terms[f] = (aqft_overlay.comparator_overlay.hc.approx_qft_peak(lp, int(r["width"]), int(r["t"]))
                    if r["choice"] == "arithmeticCT" else 1)
    for f, w in aqft_overlay.design_workspace({"families": designed}).items():
        terms[f] = max(terms[f], 1) if w is None else int(w)
    for step, p in phase_plan.items():
        terms[phase_overlay.STEP_PHASE[step]] = native[phase_overlay.STEP_PHASE[step]] + int(p["leafQubits"])
    full_steps = {phase_overlay.STEP_PHASE[s] for s, p in phase_plan.items() if not int(p.get("rotationSites", 0))}
    bearing = [k for k in terms if (k in fbp.REFERENCE_PP_PHASES and k not in full_steps)
               or (isinstance(k, str) and k not in built | set(designed))]
    with_carries = {k: terms[k] + (d["carries"] if k in bearing else 0) for k in terms}
    new_peak = max(with_carries.values())
    extra = max(0, new_peak - peak_extra)
    qubits = int(aqft_block["readoutQubits"]) + d["registerQubits"] + extra
    ledger_extra = {"driverAllowance": str(aqft_block["budget"]["allowance"])}
    if designed:
        ledger_extra["qftFamilies"] = {f: e["allowance"] for f, e in designed.items()}
    if phase_plan:
        ledger_extra.update(phaseApproximation=str(st_bounds), phaseAllowances=str(st_claimed))
        for step, p in phase_plan.items():
            p["phase"] = phase_overlay.STEP_PHASE[step]
            p["phaseExtra"] = native[p["phase"]]
    users = ["b2"] + (sorted(f for f, e in designed.items() if e["construction"] == "bandedMerged")) + sorted(phase_plan)
    catalyst = fbp._catalyst_json(d, b_f, users)
    if phase_plan:
        catalyst["phaseSteps"] = sorted(phase_plan)
    out = {
        "mode": MODE if measured else COHERENT_MODE, "pricingRule": RULE, "ruleSha256": rule_fingerprint(),
        "componentRules": {"driver": aqft_overlay.rule_fingerprint(), "primitive": fbp.rule_fingerprint()},
        "epoch": fbp.EPOCH, "primitive": primitive, "backend": selection["backend"], "board": "full",
        "tKind": "deterministic", "rankedTKind": "deterministic", "T": T, "rankedT": T, "tDeterministic": T,
        "TBase": base, "rotations": rotations, "b2Sites": sites, "b2SiteT": d["perSiteT"], "b2T": sites * d["perSiteT"],
        "rsRotations": rs, "tPerRotation": d["rate"], "eps": d["eps"], "siteRule": fbp.SITE_RULE, "sites": rows,
        "families": designed, "substituted": sorted(designed), "driverFamilies": sorted(built),
        "keptScopes": sorted(kept), "catalyst": catalyst,
        "budget": fbp._budget_json(d, ledger_extra),
        "timeline": {"native": {str(k): v for k, v in native.items()}, "withB2": {str(k): v for k, v in with_carries.items()},
                     "b2Bearing": [str(k) for k in bearing], "peakExtra": peak_extra, "newPeakExtra": new_peak},
        "workspaceQubits": extra, "catalystQubits": d["registerQubits"], "qubits": qubits, "qubitRule": fbp.QUBIT_RULE,
        "tNote": "T = TBase + b2Sites * b2SiteT + rsRotations * tPerRotation + catalyst.prepT, TBase the driver's census",
    }
    if phase_plan:
        out["phaseSteps"] = phase_overlay.block_of(phase_plan, qft_overlay._upper_float)
    return out


def expected_with(policy, coherent, view_full, rotations):
    """(`fullRun.expected`, `fullRun.synthesis`) for synthesis methods beside the driver and a full-board primitive. The
    projection kept every scope a method names as rotations at its own eps (`keep_rs`); each method's term is priced on
    that base by `fallback_overlay.project`, the global one on every rotation the primitive does not kick and no named
    scope takes: the feed-forward phases, the driver's rotations (less a driver-built family an explicit Ross-Selinger
    shields) and a banded family's band. The ledger is the projection's, unchanged."""
    from . import expected_t, fallback_overlay as fo
    prim, a = view_full["primitive"], view_full["aqft"]
    rotations = dict(rotations or {})
    check_methods(a, rotations)
    fbp.need(fbp.kept_scopes(rotations) == list(prim.get("keptScopes", [])), "R:primitive-expected",
             f"the synthesis scopes {fbp.kept_scopes(rotations)} are not the ones the projection kept ({prim.get('keptScopes')})")
    measured = a.get("mode") == aqft_overlay.MODE
    fbp.need(measured, "R:fallback-route", "a synthesis method beside the driver is priced on the semiclassical readout")
    built, designed = _built(a), _designed(a)
    widths = coherent["widths"]
    steps = fo._step_parts(coherent)

    def count(scope: str) -> int:
        if scope in fo.STEPS:
            return steps[scope]
        if scope in built:
            return _driver_rotations(a, {scope})
        if scope in designed:
            return _banded_rotations(designed, {scope})
        w = int(qft_overlay.FAMILY_WIDTH[scope](widths))
        return sum(int(p["rotations"]) for p in coherent["parts"] if p["site"] == "qft" and int(p["xw"]) == w)

    named = {k: v for k, v in rotations.items() if k != fo.GLOBAL}
    counts = {k: {"rotations": count(k), "method": v, "construction": "driver" if k in built else "coherent part"}
              for k, v in named.items() if v != fo.DEFAULT}
    glob = rotations.get(fo.GLOBAL, fo.DEFAULT)
    if glob != fo.DEFAULT:
        shielded = {k for k, v in named.items() if v == fo.DEFAULT}
        rest = int(prim["rsRotations"]) - sum(c["rotations"] for c in counts.values()) \
            - sum(count(k) for k in shielded if k in built or k in designed)
        want = int(a["rounds"]) - 1 + _driver_rotations(a, built - set(named)) \
            + _banded_rotations(designed, set(designed) - set(named))
        fbp.need(rest == want and rest >= 0, "R:primitive-expected",
                 f"the global method's {rest} rotations are not the run's {want} non-leaf rotations")
        counts[fo.REST] = {"rotations": rest, "method": glob, "construction": "every rotation the primitive does not kick"}
    base = {"T": prim["T"], "qubits": prim["qubits"], "rotations": prim["rsRotations"],
            "tPerRotation": prim["tPerRotation"], "eps": prim["eps"], "budget": prim["budget"], "mode": prim["mode"]}
    detail = fo.project(base, counts, route="reference-measured")
    block = expected_t.compose({"T": base["T"], "qubits": base["qubits"]}, fo.terms(detail))
    fbp.need(abs(block["T"] - detail["tExpected"]) <= 1e-9 * detail["tExpected"] and block["qubits"] == detail["qubits"],
             "R:fallback-census", "the published terms do not reproduce the priced expected T")
    return block, fo.synthesis_of(detail, rotations)
