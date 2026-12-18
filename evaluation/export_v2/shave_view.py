"""An ancilla-free (shaved) row's board views, in the shape `mapping.panel_of` reads: the same panel and row a band policy gets.

The bands' own fields (tables, trust, policy JSON, width rule) are the engine's view of the bands; every field that describes
the circuit is the AF lowering's (`shave_provider.ShavedProvider`): T, the gate census, the recursion by depth, Q, and the
`shave` block (`ShavedProvider.shave_block`). Nothing here is specific to a frozen overlay, and nothing under
`evaluation/engine` changes.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from fractions import Fraction
from typing import Any, Dict, Optional

from . import engine, shave_law

PP_QUBITS_LABEL = "live-qubit peak of the ancilla-free lowering (evaluated; the ancilla-free peak theorem is not yet cited)"
PP_QUBITS_RULE = ("The live-qubit peak of one signed phase product lowered ancilla-free (ForShor PhaseProductLowerer.ofPolicyShaved): "
                  "its two operand registers and nothing else, Q = 2n, under the board's convention that a Toffoli holds no "
                  "qubit. Every in-place add borrows the top bit of its own destination, no Negate or AddScaled is emitted, and "
                  "the leaf is a CPhase grid. The strict count (a 4-T Toffoli with its clean ancilla) is Q + 1, published beside it.")
FULL_QUBITS_LABEL = ("live-qubit peak of ForShor's ancilla-free reference circuit (J5 square+strip sites, "
                     "ReferenceAF.circuitOf); Lean states 12,893 coherent / 8,799 semiclassical at 2048 (Ross-Selinger)")
#: What a mixed-fallback rotation does to an AF row's Q, stated wherever the row's Q is shown (owner ruling 2026-12-10).
RS_MF_NOTE = ("At exponent_bits 4,095 (register_width 4,095 coherent, 1 semiclassical). Lean's labels state the Ross-Selinger peak. A mixed-fallback (or fallback) rotation holds one measured ancilla "
              "only while it runs (fallback_overlay.QUBIT_RULE), so the MF peak is the maximum over the run's windows of "
              "transient + 1 where a rotation runs: J5's peak is the Step-3 comparator's +3, which has no rotation, and its "
              "rotating windows reach at most +3 (a QFT twiddle's 2 extension bits + 1), so J5 stays 12,893 / 8,799; every "
              "measured AF hybrid window is +0 and rotates, so it is 4,400; the coherent AF hybrid peaks in the inverse exponent "
              "QFT's +2 window, which rotates, so 8,495 becomes 8,496. The `.rotations .mixedFallback` leaf and, beside the AF "
              "hybrid, the global mixed fallback are priced; their T is an expected T, their Q derived, not Lean-certified")


def _t(counts: Dict[str, int], pp, delta: float, eps=None) -> Dict[str, Any]:
    import sto_currency as currency
    base, rot, tof = shave_law.base_and_rotations(counts, pp.currency)
    c = {"t": 0, "toffoli": tof, "and": 0, "cswap": 0, "rotation": rot}
    return currency.t_count(c, eps=eps) if eps is not None and rot else currency.t_count(c, delta=delta)


def gate_counts(counts: Dict[str, int], currency: str) -> Dict[str, int]:
    """A census of AF primitives in the engine's gate-count keys (`fullalg._gate_counts`)."""
    base, rot, tof = shave_law.base_and_rotations(counts, currency)
    cnot = counts.get("CNOT", 0) + 2 * counts.get("CP", 0) + 2 * counts.get("CCP", 0)
    return {"and": 0, "toffoli": int(tof), "cswap": 0, "t": 0, "rotation": int(rot), "clifford": int(cnot),
            "measurement": 0, "cnot": int(cnot)}


def pp_view(pp, n: int, delta: float, title: str, **options) -> Dict[str, Any]:
    """The PhaseProduct board's view of the AF row of `pp` (a `ShavedProvider`), in `policy_view.view`'s keys plus `shave`."""
    if options:
        raise ValueError(f"an ancilla-free PhaseProduct row takes no further option here: {sorted(options)}")
    eng = engine.load()
    from .pricing import _all_tables
    P = pp.policy.with_widths("exact")
    base = eng.policy_view.view(P, n, delta, title)
    priced = pp.price_pp(n, delta)
    main = priced[pp.currency]
    t = main["t_breakdown"]
    calls = pp.walk(n)
    by_depth: Dict[int, Counter] = defaultdict(Counter)
    for depth, _kind, _wx, _wz, _k, _p, m, own, _ctx in calls:
        for key, v in own.items():
            by_depth[depth][key] += m * v
    depth = max(c[0] for c in calls)
    eps = t["rotation_eps"]
    levels, used = [], set()
    for d in range(depth + 1):
        here = [c for c in calls if c[0] == d]
        nodes = [c for c in here if c[1] == "node"]
        counts = dict(by_depth[d])
        _, rot, _ = shave_law.base_and_rotations(counts, pp.currency)
        T_d = _t(counts, pp, delta, eps)["t_count"]
        if nodes:
            widest = max(nodes, key=lambda c: (max(c[2], c[3]), c[2] + c[3]))
            _, _, wx, wz, k, _pts, _m, _own, ctx = widest
            used |= {pp.band_index_at(c[2], c[3], c[8]) for c in nodes}
            kids = shave_law.children(wx, wz, True, True, ctx, pp.cfg)
            band = base["bands"][pp.band_index_at(wx, wz, ctx)]
            levels.append({"level": d, "width": max(wx, wz), "k": k, "table": band["table"], "digest": band["digest"],
                           "child_width": max(max(cx, cz) for cx, cz, _x, _z in kids[2]) if kids else None,
                           "children": 2 * k - 1, "nodes": sum(c[6] for c in nodes),
                           "adders": None, "rotations": int(rot), "T": T_d})
        else:
            w = max(max(c[2], c[3]) for c in here)
            levels.append({"level": d, "width": w, "k": None, "table": "CPhase-grid leaf", "digest": None, "child_width": None,
                           "children": None, "nodes": sum(c[6] for c in here), "adders": 0, "rotations": int(rot), "T": T_d})
    leaves = [c for c in calls if c[1] == "leaf"]
    leaf_counts: Counter = Counter()
    for c in leaves:
        for key, v in c[7].items():
            leaf_counts[key] += c[6] * v
    ladder_str = " -> ".join(f"{l['width']}:{l['k'] or 'leaf'}" for l in levels)
    bands = [dict(b, used_at_n=i in used) for i, b in enumerate(base["bands"])]
    view = {
        "trust": base["trust"], "title": title, "mode": P.mode, "n": n, "delta": delta,
        "T": t["t_count"], "engine2_T": None, "agree": False,
        "window": [n, n], "ladder_str": ladder_str, "depth": depth, "leaf_width": max(max(c[2], c[3]) for c in leaves),
        "leaf_calls": sum(c[6] for c in leaves), "gate_counts": gate_counts(priced["counts"], pp.currency), "t_breakdown": t,
        "widths": "exact", "width_rule": base["width_rule"], "qubits": priced["qubits"], "qubits_label": PP_QUBITS_LABEL,
        "qubits_label_band": base["qubits_label"], "qubits_rule_band": base["qubits_rule"],
        "qubits_static": None, "qubits_qualtran_peak": None, "qubits_rule": PP_QUBITS_RULE, "qubits_lean_static": None,
        "scan_cross_check": None,
        "leaf_share": (_t(dict(leaf_counts), pp, delta, eps)["t_count"] / t["t_count"]) if t["t_count"] else 0.0,
        "grid_leaf_cross_check": None, "bands": bands, "levels": levels, "tables": _all_tables(eng, P),
        "policy_json": base["policy_json"],
        "shave": pp.shave_block("pp", delta=delta, priced={
            "qubits": priced["qubits"], "tStrict": priced["tStrict"], "inPlaceToffoli": main["inPlaceToffoli"],
            "rotations": main["rotations"], "eps": main["eps"],
            "other": {k: priced[shave_law_other(pp)][k] for k in ("T", "rotations", "tPerRotation")}
                     | {"currency": shave_law_other(pp)}}),
    }
    return view


def shave_law_other(pp) -> str:
    from .shave_provider import OTHER_CURRENCY
    return OTHER_CURRENCY[pp.currency]


def _one_qubit_negation(pp) -> Optional[bool]:
    """Whether the policy board's resolved negation is the one-qubit one: the template's default unless the submission
    declares `negation := .scratch` (bound at intake and canonicalised away from the AF circuit, `canonicalise`: recorded
    in `pp.canonicalised`). A declared scratch negation is never the one-qubit negation, whatever the canonical form. The
    tree's bit is its raw record's (`shave_kick_scoped.one_qubit_negation`); this reader is the policy board's only."""
    if getattr(pp, "tree", None) is not None:
        return None
    return "negation" not in (getattr(pp, "canonicalised", None) or {})


def full_view(pp, n: int, delta: float, delta_key: str, title: str, **hooks) -> Dict[str, Any]:
    """The full board's view of the AF row: the PhaseProduct fields of `pp_view`, and `full` from the AF coherent run
    (`ShavedProvider.coherent`) with the overlay hooks a band policy's full board takes (`pricing.full_hooks`), called with
    the provider. Only the hooks the AF route admits reach here (`check_request`)."""
    from . import pricing, shave_ir
    from .shave_provider import (STRICT_EXTRA_QUBITS, STRICT_T_PER_TOFFOLI, check_synthesis_design, is_af_hybrid,
                                 proof_record, refuse)
    check_request(hooks)
    hybrid = hooks.pop("hybrid", None)
    fallback = hooks.pop("fallback", None)
    leaf = hooks.pop("leaf", None)
    qft_design = hooks.pop("qft", None)
    # COMPAT #24: a declared B route is priced by the kick scopes beside a catalytic comparator family (`check_route`)
    route = getattr(pp, "scaled_route", "A") or "A"
    if route != "A" and not hooks.get("af_kick"):
        refuse("R:shave-hybrid", f"route {route} builds the a = -M member under a catalytic comparator family, and the "
                                 "design has none (ForShor@183ae1ce:ForShor/Extensions/HRSHybrid/AFKickRouteDoc.lean:91)")
    quotient = hooks.pop("quotient", None)
    quotient_steps = hooks.pop("quotient_steps", None)                                      # the controlled quotient
    signed_product = hooks.pop("shell_leaf", False)        # upstream #101 (`shave_signed_product`)
    af_kick = hooks.pop("af_kick", None)                                                     # K4
    cut_design = (af_kick or {}).get("cutDesign")
    methods = cut_design["methods"] if cut_design else fallback
    aqft_driver = hooks.pop("aqft_driver", None)                                             # COMPAT #18
    if quotient and (hybrid is not None or leaf is not None or fallback or qft_design):
        refuse("R:shave-design", "a quotient-stream profile is its own full-run design: no hybrid, leaf method, synthesis "
                                 "method or QFT family beside it (Lean: OptIn.comparatorMultiplier, leafAttestable)")
    # COMPAT #15 (M6w): an approximate family beside a rotations leaf on J5 is composed (the leaf on the banded run's
    # synthesis budget; Lean DL18 prints it, derived); beside synthesis methods, or on the hybrid, it is not yet
    if qft_design and (fallback or (leaf is not None and (hybrid or pp.comparator == "hybrid"))):
        refuse("R:shave-design", "an approximate Ross-Selinger family is not composed with a rotations leaf or synthesis "
                                 "methods yet")
    from .shave_provider import (CHANNEL_METHODS, LEAF_QUBITS_STATUS, _leaf_rid, leaf_method, mf_leaf_block, window_q)
    method = leaf_method(leaf)
    if leaf is not None and method is None:
        refuse(_leaf_rid(leaf))
    if leaf is not None and fallback:
        refuse("R:shave-synthesis", "one method per rotation: a rotations leaf or a synthesis-only design, not both")
    if hybrid is not None and not is_af_hybrid(hybrid):
        raise ValueError("an ancilla-free row's HRS-PP-hybrid is the ancilla-free hybrid its own document prints")
    binding = getattr(hybrid, "evidence", None)
    hybrid = bool(hybrid) or pp.comparator == "hybrid"
    readout = "semiclassical" if hooks.get("measured") else "coherent"
    variant = getattr(pp, "hybrid_variant", "plain")
    if variant != "plain" and not hybrid:
        refuse("R:shave-hybrid", "the flag-carry Step 3 and the approximate-CT cuts are the HRS-PP-hybrid's options; this "
                                 "row prices J5")
    if fallback:
        check_synthesis_design(fallback, measured=readout == "semiclassical", hybrid=hybrid)
    if pp.circuit != "j5":
        raise ValueError("the full board prices ForShor's J5 circuit; the balanced drop-in is a reference figure only "
                         "(ShavedProvider(circuit='dropin').coherent)")
    fa = pp.fa
    full = pp.coherent(delta)
    view = pp_view(pp, n, delta, title)
    view["shave"] = pp.shave_block("full", delta=delta, priced={
        "qubits": full["qubits_peak"], "tStrict": full["T"] + STRICT_T_PER_TOFFOLI * full["inPlaceToffoli"],
        "inPlaceToffoli": full["inPlaceToffoli"], "rotations": full["rotations"], "eps": full["eps"],
        "other": full["otherCurrency"]})
    core = fa.core(n)
    roots: Counter = Counter()
    for site, k in core.raw_sites:
        for sub, m in pp.expand_sites(((site, 1),), core.balanced_doc, core.widths):
            if sub[0] == "qft":
                fa._qft_twiddles(sub[1], k * m, roots)
            else:
                roots[sub] += k * m
    tpr = full["T_per_rotation"]
    usage, used = [], {}
    for (name, a, b), k in sorted(roots.items(), key=lambda kv: -max(kv[0][1], kv[0][2])):
        s = pp.site_cost((name, a, b), pp.impl).scale(k)
        lad = pp.ladder(a, b)
        usage.append({"W": f"{a}x{b}" if a != b else str(a), "xw": a, "zw": b, "site": name, "count": k,
                      "T": s.base + s.rot * tpr, "ladder": lad,
                      "ladder_str": " -> ".join(f"{x['W']}:{x['k'] or 'leaf'}" for x in lad)})
        for x in lad:
            if x["k"]:
                e = used.setdefault(x["digest"] or x["table"], {"id": x["table"], "digest": x["digest"], "k": x["k"],
                                                                "widths": set(), "roots": 0})
                e["widths"].add(x["W"])
        for key in dict.fromkeys(x["digest"] or x["table"] for x in lad if x["k"]):
            used[key]["roots"] += k
    pp_T = sum(u["T"] for u in usage) or 1.0
    for u in usage:
        u["share"] = u["T"] / pp_T
    tables_used = sorted(({**e, "widths": sorted(e["widths"], reverse=True)} for e in used.values()),
                         key=lambda e: (-e["k"], e["id"]))
    whole = dict(full, label=" + ".join(dict.fromkeys(t["id"] for t in tables_used)) or "leaf")
    view["full"] = {k: whole.get(k) for k in pricing.FULL_KEYS}
    pricing.full_hooks(pp, full, view["full"], delta_key, **hooks)
    q_j5 = view["full"]["readout"]["qubits"] if "readout" in view["full"] else full["qubits_peak"]
    label = (pp.ir_agreement or {}).get("qubitLabel")
    if hybrid:
        view["full"]["hybrid"] = pp.hybrid(delta, readout)
        if binding is not None:
            if binding["selection"]["readout"] != readout or binding["irSha256"] != pp.full_ir_digest:
                refuse("R:shave-binding", "the comparator is bound to a different readout or circuit")
            view["full"]["hybrid"] = dict(view["full"]["hybrid"], evidence=binding)
    if quotient:
        from . import shave_quotient
        if readout != "semiclassical":
            refuse("R:shave-design", "a quotient-stream profile is priced beside the semiclassical readout only")
        view["full"]["quotient"] = shave_quotient._shave_quotient(pp, delta, readout=readout, profile=quotient,
                                                                  steps=quotient_steps)
    q_ranked = view["full"]["hybrid"]["qubits"] if hybrid else (view["full"]["quotient"]["qubits"] if quotient else q_j5)
    ia = pp.ir_agreement or {}
    steps_check = None
    if quotient_steps and ia:
        steps_check = shave_quotient.bind_steps_price(ia, view["full"]["quotient"], tree=getattr(pp, "tree", None) is not None)
    q_mf = (view["full"]["hybrid"]["qubitsMixedFallback"] if hybrid else
            view["full"]["quotient"]["qubitsMixedFallback"] if quotient else pp.mf_qubits(readout, delta))
    xW = full["widths"]["xW"]
    sp_best = None
    if signed_product:
        from . import shave_signed_product
        sp_best = shave_signed_product.run_top(pp, readout, hybrid)
    # DL18: whether the printed run is in kick form (a kicked scope on this board, or a quotient kick label) or banded; its
    # label then names no theorem and its certificate is the kick form's or `derived` (`shave_ir.full_circuit_check`)
    kicked = bool(quotient and "kick" in view["full"]["quotient"])
    if af_kick:
        from . import shave_kick_scoped as _sks_k
        _kick_circuit = "hybrid" if hybrid else "j5"
        kicked = _sks_k.any_kicked(_sks_k.scopes_of(af_kick.get("primitive"), af_kick.get("leaf"), af_kick.get("design"),
                                                    standalone=False, circuit=_kick_circuit), _kick_circuit, readout)
    # the label's synthesis (`AFSym.synthesisOf`) and whether a measured method is set anywhere (`scopedMeasured`)
    from .shave_provider import SYNTHESIS_OF
    label_synthesis = SYNTHESIS_OF[method or (methods or {}).get("global") or "ross_selinger"]
    label_measured = method in CHANNEL_METHODS or any(m in CHANNEL_METHODS for m in (methods or {}).values())
    # AFRecords.labelJson prints the blanket channel allowance whenever any
    # scope is measured. Check that bound exactly; the selected schedule's
    # live peak below can be smaller when fallback runs only off peak.
    if quotient:
        label_measured = "fallback" in quotient
    if cut_design and not kicked:
        refuse("R:shave-design", "the cut hybrid has no active kick scope")
    tree_kick = None
    if aqft_driver is not None and kicked and getattr(pp, "tree", None) is not None and not hybrid and not quotient:
        # M1 #18 on the tree (T-20jk, B20fit): which certificate the tree's J5 + driver kick document may name
        tree_kick = _sks_k.tree_driver_kick_eligibility(
            readout, _sks_k.scopes_of(af_kick.get("primitive"), af_kick.get("leaf"), af_kick.get("design"), standalone=False),
            banded=bool(qft_design), multiplier=getattr(pp, "multiplier", "reference"))
    if (why := shave_ir.full_circuit_check(label, readout, "hybrid" if hybrid else "quotient" if quotient else "scratch",
                                           q_ranked, priced_mf=q_mf,
                                           certificate=ia.get("certificate") if ia.get("certificateStatus") else None,
                                           exponent_width=xW, tree=getattr(pp, "tree", None) is not None,
                                           synthesis=label_synthesis, measured=label_measured,
                                           variant=variant if hybrid else None,
                                           signed_charge=sp_best["k"] if sp_best else None,
                                           kick=kicked, scaled_route=route, band=bool(qft_design or (cut_design or {}).get("bands")),
                                           tree_driver=aqft_driver is not None and getattr(pp, "tree", None) is not None,
                                           quotient_certificate=(view["full"].get("quotient") or {}).get("certificate")
                                           if quotient else None,
                                           kick_lowerer=(((pp.ir_agreement or {}).get("kickDocument") or {})
                                                         .get("shave_kick_full_board") or {}).get("lowerer"),
                                           driver=bool(aqft_driver is not None and (kicked or qft_design)),
                                           driver_certificate=(tree_kick or {}).get("certificate"))) \
            is not None:
        raise ValueError(why)
    if quotient and kicked and ia.get("certificate") == shave_ir.DERIVED:
        view["full"]["quotient"]["certificate"] = shave_ir.DERIVED          # an older print's under-claim, as printed
    if "readout" in view["full"]:
        # the ranked price is the measured readout's: the block states its Q, and its strict T without the exponent IQFT's
        r = view["full"]["readout"]
        iqft_tof = shave_law.base_and_rotations(pp.qft_census(full["widths"]["xW"])[0], pp.currency)[2]
        tof = full["inPlaceToffoli"] - iqft_tof
        from .shave_provider import STRICT_EXTRA_QUBITS, STRICT_T_PER_TOFFOLI
        view["shave"].update(qubits=r["qubits"], qubitsStrict=r["qubits"] + STRICT_EXTRA_QUBITS,
                             tStrict=r["T"] + STRICT_T_PER_TOFFOLI * tof, inPlaceToffoli=tof,
                             rotations=r["rotations"], eps=r["eps"], readout="semiclassical")
    view["shave"]["circuit"] = "j5"
    view["shave"]["proofs"] = {"full": proof_record(pp.proof_board("full"), q_j5, pp.n, readout=readout)}
    if hybrid:
        # The ranked price is the AF hybrid's (`mapping`: hybrid ?? readout): its Q and T replace J5's in the block, and J5
        # stays beside it as the run the readout block prices.
        h = view["full"]["hybrid"]
        view["shave"].update(qubits=h["qubits"], qubitsStrict=h["qubitsStrict"], tStrict=h["T"] + STRICT_T_PER_TOFFOLI *
                             h["inPlaceToffoli"], inPlaceToffoli=h["inPlaceToffoli"], rotations=h["rotations"], eps=h["eps"],
                             otherCurrency=h["otherCurrency"], readout="semiclassical", comparator="HRS-PP-hybrid",
                             circuit="hybrid", j5={"qubits": q_j5, "T": (view["full"]["readout"] if "readout" in view["full"]
                                                                          else full)["T"]})
        if readout == "coherent":
            view["shave"].update(readout="coherent")
        view["shave"]["proofs"]["hybrid"] = proof_record(pp.proof_board("hybrid"), h["qubits"], pp.n, readout=readout, variant=variant)
    if quotient:
        # COMPAT #12: the ranked price is the quotient-stream board's; J5 stays beside it as the run the readout block prices
        qb = view["full"]["quotient"]
        view["shave"].update(qubits=qb["qubits"], qubitsStrict=qb["qubitsStrict"], tStrict=qb["tStrict"],
                             inPlaceToffoli=qb["inPlaceToffoli"], rotations=qb["rotations"], eps=qb["eps"],
                             readout="semiclassical", comparator="quotient-stream", circuit="quotient", profile=quotient,
                             j5={"qubits": q_j5, "T": view["full"]["readout"]["T"]})
        if "kick" in qb:
            view["shave"].update(tStrictRule=qb["tStrictRule"], t7=qb["t7"], t7Rule=qb["t7Rule"])
        view["shave"]["proofs"]["quotient"] = proof_record(pp.proof_board("quotient"), qb["qubits"], pp.n, readout=readout)
    drv_bands = None
    if qft_design and aqft_driver is not None and not hybrid:
        # M1 #18: bands beside J5's driver (PP-19b / PP-19bk): computed once (`shave_qft_band.bands_of`) and charged by the
        # driver's price (no kick) or the mixed run's (kick), never also by the band's own price
        from . import shave_qft_band
        try:
            drv_bands = shave_qft_band.bands_of(pp, view["full"], full, qft_design, readout=readout, hybrid=False)
        except ValueError as error:
            refuse("R:shave-design", str(error))
        if (why := shave_qft_band.check_record(ia.get("qftBand"), drv_bands)) is not None:
            raise ValueError(why)
    if qft_design and drv_bands is None:
        # COMPAT A4: the approximate Ross-Selinger families as truncated AF twiddles (`shave_qft_band`): the census patch on
        # the ranked block and one division of the pool; Q unchanged
        from . import shave_qft_band
        try:
            band = shave_qft_band.price(pp, view["full"], full, qft_design, readout=readout, hybrid=hybrid,
                                        delta_key=delta_key)
        except ValueError as error:
            refuse("R:shave-design", str(error))
        if hybrid:
            h = view["full"]["hybrid"] = dict(view["full"]["hybrid"])       # never the provider's cached run
            h.update(T=band["T"], TBase=band["TBase"], rotations=band["rotations"], tPerRotation=band["tPerRotation"],
                     eps=band["eps"], inPlaceToffoli=band["inPlaceToffoli"], qftDesign=band)
            tof = h["inPlaceToffoli"]
        elif readout == "semiclassical":
            view["full"]["readoutQft"] = dict(band, qubits=view["full"]["readout"]["qubits"],
                                              readoutTBase=view["full"]["readout"]["TBase"],
                                              readoutRotations=view["full"]["readout"]["rotations"])
            tof = view["shave"]["inPlaceToffoli"] + band["inPlaceToffoliDelta"]
        else:
            view["full"]["qft"] = band
            tof = band["inPlaceToffoli"]
        view["shave"].update(tStrict=band["T"] + STRICT_T_PER_TOFFOLI * tof, inPlaceToffoli=int(tof),
                             rotations=band["rotations"], eps=band["eps"],
                             qftBand={f: {"cut": v["cut"], "maxError": v["maxError"], "errorBound": v["errorBound"]}
                                      for f, v in band["families"].items()})
    drv = None
    if aqft_driver is not None:
        # COMPAT #18 (lane B, build 16): J5 with the approximate-QFT driver, the repaired core `j5AqftCoreR`: the driver's
        # census patch on the ranked block and one division of the pool with its allowance carved; Q J5's (derived with
        # arithmeticCT on the scratch, P-AF21q pending)
        from . import shave_aqft_driver as sad
        # B20 (M1 group 3): a synthesis-only design beside the driver is priced below (`fallback`, on the driver's block)
        # M1 #18: a kick form or a band beside the driver is the mixed run / the banded driver run (J5, the policy board)
        # T-20jk: the tree's J5 + driver in kick form is priced (no band; `shave_kick_scoped`, `driver=`, tree=True)
        # audit/entry20 #5: a band beside the tree driver is the tree's banded driver run (T-20jb), in kick form too
        # (D2tree's treeband cell, `j5AqftTreeCoreRKB`)
        if hybrid or quotient or signed_product:
            sad.refuse_beside()
        drv = sad.price(pp, view["full"], full, aqft_driver, readout=readout, delta_key=delta_key,
                        windows=pp.peak_windows(readout, delta), band=drv_bands)
        drv.update(readout=readout, qubits=int(q_j5), qubitsMixedFallback=int(q_mf))
        if label is not None and getattr(pp, "tree", None) is not None:
            # B20 (M1 group 2): the tree's driver run is derived (no tree twin of P-AF21 / P-AF21p): its label names no
            # theorem (`theorem_plain` the tree J5's, checked by `full_circuit_check`)
            # T-20jk: a mixed run's label may cite the tree's own exact peak (`TreePilot.t20jk_peak`); its coverage is
            # checked at the price's W below (`shave_kick_scoped.t20jk_peak_coverage`)
            if label.get("theorem") != shave_ir.LABEL_NONE and not (
                    tree_kick is not None and label.get("theorem") in shave_ir.TREE_DRIVER_KICK_PEAKS):
                raise ValueError(f"R:shave-full-circuit: the document's label is {label.get('theorem')!r}, and the tree's J5 "
                                 "with the approximate-QFT driver is derived (no tree theorem covers the driver core)")
            drv.update(peakTheorem=None, qubitsStatus="derived", certificate=shave_ir.DERIVED,
                       qubitsStatusReason=str(label.get("lean_qubits_status", "")))
            if tree_kick is not None:
                printed_cert = ia.get("certificate")
                if tree_kick["pinned"] and printed_cert == tree_kick["certificate"]:
                    drv["certificate"] = printed_cert
                drv["treeKickCertificate"] = {**tree_kick, "printed": printed_cert,
                                              "status": drv["certificate"]}
        elif label is not None:
            # DL18 names `j5AqftR_peakA` for every role choice; a build-16 print names `j5AqftR_peak`, or the pending
            # statement with arithmeticCT on the scratch (its Q derived)
            got = label.get("theorem")
            if (kicked or qft_design) and got == shave_ir.LABEL_NONE:
                # M1 #18: the mixed / banded driver run's label names none; the plain core's theorem moved to theorem_plain,
                # which must be printed (DL19's PP-19bk overwrote it with none: lane G's label helper)
                got = label.get("theorem_plain")
                if got in (None, shave_ir.LABEL_NONE):
                    raise ValueError("R:shave-full-circuit: the document's label names no theorem and no theorem_plain: the "
                                     "driver core's theorem (Hybrid.J5Aqft.j5AqftR_peakA) is lost from the label")
            allowed = ({sad.PEAK_THEOREM_A, sad.PEAK_STATEMENT_A} if sad.scratch_banded(aqft_driver)
                       else {sad.PEAK_THEOREM_A, sad.PEAK_THEOREM})
            if getattr(pp, "tree", None) is None:
                allowed |= {sad.PEAK_THEOREM_RUN, sad.PEAK_THEOREM_RUN_ONE_QUBIT}   # B20 / B20fit: the run bound's label
            if got not in allowed:
                raise ValueError(f"R:shave-full-circuit: the document's label is {got!r}, and the row prices J5 with the "
                                 f"approximate-QFT driver ({' or '.join(sorted(allowed))})")
            drv.update(peakTheorem=got, qubitsStatus=sad.PRINTED_PEAKS[got])
        if getattr(pp, "tree", None) is None:
            if (why := sad.check_record(ia.get("aqftDriver"), drv, readout, required=bool(ia))) is not None:
                raise ValueError(why)
        else:
            # audit/entry20 #4: the tree's record is held to the tree's construction and certificate; checked last (below),
            # once every other printed field has bound
            tree_record = {"banded": bool(qft_design), "kicked": bool(af_kick and kicked),
                           "certificates": {shave_ir.DERIVED} | ({_sks_k.TREE_DRIVER_KICK_MEASURED}
                                                                 if (tree_kick or {}).get("eligible") else set())}
        view["full"]["afAqft"] = drv
        tof_drv = drv["inPlaceToffoli"] - (full["inPlaceToffoli"] - view["shave"]["inPlaceToffoli"])
        view["shave"].update(tStrict=drv["T"] + STRICT_T_PER_TOFFOLI * tof_drv, inPlaceToffoli=int(tof_drv),
                             rotations=drv["rotations"], eps=drv["eps"],
                             aqftDriver={"roles": [{k: r[k] for k in ("role", "choice", "width", "calls", "template")}
                                                   for r in drv["roles"]],
                                         "allowanceUpper": drv["budget"]["allowanceUpper"], "release": drv["release"],
                                         "certificate": drv["certificate"], "peakTheorem": drv["peakTheorem"]})
        view["shave"]["proofs"]["aqftDriver"] = {"label": drv["peakTheorem"], "certificate": drv["certificate"],
                                                 "status": drv["qubitsStatus"]}
    if fallback:
        # A synthesis-only full-run design (COMPAT A3): the synthesis methods' own expected-T price on the ranked block
        # (`fallback_overlay`: the per-scope rotations of the AF run's own census, the laws / table at the run's eps), with Q
        # the window-derived one: + 1 only where a fallback or mixed-fallback rotation runs in the peak window (the hybrid
        # 4,400 / 8,496; J5 unchanged, its Step-3 peak has no rotation).
        from . import expected_t, fallback_overlay
        rotations = dict(fallback)
        channel = any(m in CHANNEL_METHODS for m in rotations.values())
        if readout == "coherent":
            from . import coherent_synthesis
            if drv is not None:
                refuse("R:shave-synthesis", "coherent synthesis requires a native QFT census")
            if not hybrid:
                # Match full_run_of's live base before expected-T reconciliation
                # on the raw view, too. The static layout stays in qubits_layout.
                view["full"]["qubits"] = q_j5
            expected, synthesis = coherent_synthesis.priced_of(pp, full, view["full"], rotations)
            view["full"].update(expected=expected, synthesis=synthesis)
        else:
            if drv is not None:
                # B20 (M1 group 3, `aqft_expected`'s composition): the driver block is the base; every rotation of the
                # driver-patched census keeps the driver's tolerance and is re-rated by its method; a method on a family a
                # driver role builds is refused (Lean `aqftSynthesis`; `sad.synthesis_detail`)
                base, detail = sad.synthesis_detail(pp, full, drv, rotations, qubits=q_j5)
            else:
                base, detail = fallback_overlay._detail(pp, full, view["full"], rotations)
            q_design = ((view["full"]["hybrid"]["qubitsMixedFallback"] if channel else view["full"]["hybrid"]["qubits"])
                        if hybrid else (pp.mf_qubits(readout, delta) if channel else q_j5))
            terms = fallback_overlay.terms(detail)
            extra = q_design - int(base["qubits"])
            for t in terms:
                t["qubits"] = 0
            for t in terms:
                if extra and t["method"] in ("rotation-fallback", "rotation-mixed-fallback"):
                    t["qubits"], extra = extra, 0
            if extra:
                raise AssertionError(f"the design's window-derived Q {q_design} has no channel term to carry it")
            expected = expected_t.compose({"T": base["T"], "qubits": base["qubits"]}, terms)
            if abs(expected["T"] - detail["tExpected"]) > 1e-9 * detail["tExpected"]:
                raise AssertionError("the published terms do not reproduce the priced expected T")
            view["full"]["expected"] = expected
            view["full"]["synthesis"] = fallback_overlay.synthesis_of(detail, rotations)
        view["shave"].update(qubits=expected["qubits"], qubitsStrict=expected["qubits"] + STRICT_EXTRA_QUBITS,
                             tStrict=expected["T"] + STRICT_T_PER_TOFFOLI * view["shave"]["inPlaceToffoli"],
                             rotationMethods=dict(sorted(rotations.items())), tKind="expected")
        key = "hybrid" if hybrid else "full"
        if channel:
            why = "The synthesis peak is derived from the live windows."
            if expected["qubits"] == q_ranked + 1:
                why += " The peak window uses one measured ancilla (+1 qubit)."
            view["shave"]["proofs"][key] = {"label": None, "why": why,
                                              "lean": view["shave"]["proofs"][key]}
    if leaf is not None:
        # `.rotations m`: every phase-product rotation (the AF sites, the QFT twiddles, the hybrid's CT) is re-synthesised by
        # m at the run's tolerance; the feed-forward phases and the hybrid's gradients stay Ross-Selinger. Q is the
        # window-derived one (+ 1 for fallback / mixed fallback where the peak window rotates; direct + 0).
        if hybrid:
            base = view["full"]["hybrid"]
            R, R_pp, rs, eps = base["rotations"], base["rounds"] * base["core"]["sitesRotations"], base["tPerRotation"], base["eps"]
            R_pp += int(base.get("iqftRotations", 0))       # the coherent hybrid's exponent IQFT twiddles are products too
            q_leaf = base["qubitsMixedFallback"] if method in CHANNEL_METHODS else base["qubits"]
        elif drv is not None:
            base = drv
            R, rs, eps = base["rotations"], base["tPerRotation"], base["eps"]
            R_pp = R - ((full["widths"]["xW"] - 1) if readout == "semiclassical" else
                        sum(int(p_["rotations"]) for p_ in full["parts"] if p_["site"] == "own"))
            q_leaf = pp.mf_qubits(readout, delta) if method in CHANNEL_METHODS else q_j5
        elif readout == "semiclassical":
            base = view["full"]["readout"]
            R, rs, eps = base["rotations"], base["tPerRotation"], base["eps"]
            R_pp = R - (full["widths"]["xW"] - 1)
            q_leaf = pp.mf_qubits(readout, delta) if method in CHANNEL_METHODS else q_j5
        else:
            base = {"T": full["T"], "qubits": full["qubits_peak"]}
            R, rs, eps = full["rotations"], full["T_per_rotation"], full["eps"]
            R_pp = R - sum(int(p_["rotations"]) for p_ in full["parts"] if p_["site"] == "own")
            q_leaf = pp.mf_qubits(readout, delta) if method in CHANNEL_METHODS else q_j5
        pool = Fraction(drv["budget"]["synthesisBudget"]) if drv else None
        if qft_design and not hybrid:
            # #15: the leaf re-synthesises the banded run's phase-product rotations (a truncated twiddle is a phase product;
            # the band changes nothing else), at the banded run's tolerance, on its synthesis budget (the pool less the
            # families' allowances)
            R_pp -= R - int(band["rotations"])
            R, rs, eps = int(band["rotations"]), band["tPerRotation"], band["eps"]
            base = {"T": band["T"], "qubits": base["qubits"]}
            pool = Fraction(band["budget"]["synthesisBudget"])
        view["full"]["leaf"] = mf_leaf_block(base_T=base["T"], base_qubits=base["qubits"], rotations=R, mf_rotations=R_pp,
                                             delta_key=delta_key, rs_rate=rs, rs_eps=eps, qubits=q_leaf,
                                             **({"pool": pool} if pool is not None else {}),
                                             sites={"phaseProducts": int(R_pp), "rossSelinger": int(R - R_pp)}, method=method)
        view["shave"].update(qubits=q_leaf, qubitsStrict=q_leaf + STRICT_EXTRA_QUBITS, rotationMethod=method,
                             tStrict=view["full"]["leaf"]["rankedT"] + STRICT_T_PER_TOFFOLI * view["shave"]["inPlaceToffoli"],
                             tKind="expected", qubitsStatusRule=LEAF_QUBITS_STATUS)
        key = "hybrid" if hybrid else "full"
        if method in CHANNEL_METHODS:
            view["shave"]["proofs"][key] = {"label": None, "why": f"the {method} Q is derived per window (not Lean-certified); "
                                                                  "the theorem states the Ross-Selinger circuit",
                                            "lean": view["shave"]["proofs"][key]}
    view["shave"]["rsMf"] = {"note": RS_MF_NOTE,
                             "qubitsMixedFallback": q_mf,
                             "windows": (view["full"]["hybrid"]["windows"] if hybrid else view["full"]["quotient"]["windows"]
                                         if quotient else pp.peak_windows(readout, delta)),
                             "priced": method or (("mixed" if len(set(fallback.values())) > 1 else next(iter(fallback.values())))
                                                  if fallback else "ross_selinger")}
    # the canonical label scheme: the ranked Q of the row's synthesis, strict on the same synthesis, the RS Q, the status,
    # the per-circuit clean qubits and chip, and Lean's exponent pair (8,496 / 12,894 are ambiguous without it)
    from .shave_provider import finalize_block
    finalize_block(view["shave"], circuit="hybrid" if hybrid else "quotient" if quotient else "j5", readout=readout,
                   method=method, methods=dict(methods) if methods else None, qubits_rs=q_ranked, exponent_bits=xW,
                   widths=full["widths"])
    if drv is not None and drv["qubitsStatus"] == "derived":
        view["shave"]["qubitsStatus"] = "derived"          # a build-16 print: arithmeticCT on the scratch, P-AF21q pending
    elif drv is not None and view["shave"]["qubitsStatus"] == "lean-certified":
        # PREAUDIT m1: a core-level <= is certified only through a named composition (`sad.BOUND_THEOREMS`), as an upper bound
        bound = sad.BOUND_THEOREMS.get(drv.get("peakTheorem"))
        if bound is not None and not sad.bound_covers(
                label, int(view["shave"]["qubits"]), tree=getattr(pp, "tree", None) is not None, kick=bool(af_kick),
                band=bool(qft_design), hybrid=bool(hybrid),
                channel=bool(set(dict(fallback or {}).values()) & set(CHANNEL_METHODS)) or method in CHANNEL_METHODS,
                readout=readout, one_qubit=_one_qubit_negation(pp),
                exponent_register=(view["shave"].get("exponent") or {}).get("registerWidth")):
            bound = None
        if bound is None:
            drv["qubitsStatus"] = view["shave"]["qubitsStatus"] = "derived"
            drv["qubitsStatusReason"] = sad.BOUND_PENDING
        else:
            from .shave_provider import set_upper_bound
            drv["qubitsStatus"] = "lean-upper-bound"
            set_upper_bound(view["shave"], int(view["shave"]["qubits"]), bound)
    if qft_design:
        # DL18: no theorem composes the run with banded AF QFTs (the label names none; `theorem_plain` is the exact-QFT's)
        view["shave"]["qubitsStatus"] = "derived"
    if (kicked and not quotient) or qft_design:
        # ... and no proof record labels a kick-form or banded Q with the unkicked, exact-QFT circuit's peak theorem (the record
        # stays beside it as `lean`, as the window-Q methods' do): once the pin ships that theorem it would read kernel-checked
        what = "kick-form" if kicked and not quotient else "banded"
        for key in [k for k in ("full", "hybrid") if k in view["shave"]["proofs"]]:
            rec = view["shave"]["proofs"][key]
            if isinstance(rec, dict) and "lean" not in rec:
                view["shave"]["proofs"][key] = {"label": None, "why": f"the {what} circuit's Q is derived (not Lean-certified):"
                                                " the theorem states the unkicked, exact-QFT circuit", "lean": rec}
    if quotient:
        # DL18: P-Q4 / P-Q5 C2 proved; the quotient board's Q is Lean-certified where its label names the theorem
        view["shave"]["qubitsStatus"] = ("derived" if str(view["full"]["quotient"]["status"]).startswith("derived")
                                         else "lean-certified")
        # ... and only where the printed label names that theorem (an older print naming the statement is an under-claim)
        pk = view["full"]["quotient"].get("peakTheorem")
        # (a DL18 print names the statement as its theorem and cites the theorem in its status: the same coverage)
        named = label is None or label.get("theorem") == pk or (
            pk is not None and str(label.get("theorem", "")).endswith("Stmt")
            and str(label.get("qubits_status", "")).startswith(f"Lean-certified: {pk} :"))
        if not named:
            view["shave"]["qubitsStatus"] = "derived"
        qb = view["full"]["quotient"]
        if "kick" in qb:
            # lane Q's kick / banded labels: the hand-off's chip, synthesis and kick figures; printed = priced
            view["shave"].update(label=qb["label"], synthesis=qb["synthesis"], kick=qb["kick"], band=qb["band"],
                                 qubitsStrict=qb["qubitsStrict"])
            printed = (pp.ir_agreement or {}).get("quotientKickDocument")
            from . import shave_quotient
            if quotient_steps is not None:
                if steps_check:
                    view["shave"]["kickDocument"] = steps_check
                    if qb["peakTheorem"] and not label_measured:
                        from .shave_provider import set_upper_bound
                        set_upper_bound(view["shave"], qb["qubits"], qb["peakTheorem"])
                    else:
                        view["shave"]["qubitsStatus"] = "derived"
            elif printed is not None:
                view["shave"]["kickDocument"] = shave_quotient.check_kick_document(printed, qb)
    if af_kick:
        # K4 (COMPAT #8-#10, #16, #17): the kick scopes Lean admits (`KScopes.ofDecl false p l d`), priced on this board's
        # circuit (J5, or the AF hybrid); derived unless the printed peak is verified. The `shave_kick_full_board` is
        # held to the scopes.
        from . import shave_kick_scoped as sks
        from .shave_provider import ShavedTreeProvider
        circuit = "hybrid" if hybrid else "j5"
        scopes = sks.scopes_of(af_kick.get("primitive"), af_kick.get("leaf"), af_kick.get("design"), standalone=False,
                               circuit=circuit)
        sks.check_route(route, circuit, scopes, af_kick.get("design"))                       # COMPAT #24
        if sks.any_kicked(scopes, circuit, readout):
            printed = ((pp.ir_agreement or {}).get("kickDocument") or {}).get("shave_kick_full_board")
            mixed = None
            if drv is not None:
                # M1 #18: the mixed run (`Hybrid.J5Aqft.j5LowerRK`): the driver's roles leave the kick census, its circuit and
                # allowance enter the price once (`price_scoped`'s `driver=`)
                mixed = {"rows": sad.rows(full, sad.driver_of(aqft_driver)),
                         "allowance": sad.ledger(sad.rows(full, sad.driver_of(aqft_driver)))}
            kb = sks.full_block(pp, circuit, readout, scopes, delta_key=delta_key, printed=printed, route=route,
                                tree=isinstance(pp, ShavedTreeProvider), driver=mixed, band=drv_bands,
                                cut_design=cut_design)
            if route != "A" and printed is not None:
                # B routes attest a declaration. A's lowerer and proofs cannot certify that declaration.
                if (ia.get("certificate") != shave_ir.DERIVED or (label or {}).get("theorem") != shave_ir.LABEL_NONE
                        or printed.get("lowerer") != f"declaration-only: {route} (no kick lowerer)"):
                    raise ValueError("R:shave-ir: a scaled B route must be declaration-only and derived")
            if mixed is not None:
                drv.update(qubitsStatus="derived", qubitsStatusReason=sks.DRIVER_KICK_PEAK, rankedBy="afKick (the mixed run)")
                if view["shave"].get("certificate") is None:
                    # no print binds this price (an offline row): no theorem composes the driver core with K5 or a band
                    view["shave"]["certificate"] = shave_ir.DERIVED
            if mixed is not None and printed is not None:
                # the printed kick lowerer is the mixed construction priced: `j5AqftCoreRK`, `…RKB` with a band (PP-19bk;
                # G20 prints `…RK` there), the tree's `j5AqftTreeCoreRK`; a stale or mismatched name is refused
                sks.check_mixed_lowerer(printed, tree=tree_kick is not None, banded=bool(drv_bands))
            if mixed is not None and tree_kick is not None:
                # Error and peak use different bridges. The shipped-tree pilot has no resolved print bridge.
                if label is not None and label.get("theorem") in shave_ir.TREE_DRIVER_KICK_PEAKS:
                    # D4tree's resolved guard: dispatched by the cited name; every guard from the bound record (the raw
                    # tree's negation), the source's declarations (primitive, leaf, design, methods) and the figures
                    raw = getattr(pp, "raw", None)
                    cov = sks.t20jk_peak_coverage(
                        pp, readout, scopes, mixed["rows"], kb, theorem=label["theorem"], banded=bool(qft_design),
                        design=af_kick.get("design"), fallback=fallback,
                        leaf_uniform=getattr(af_kick.get("leaf"), "form", None) == "uniform" and not af_kick.get("primitive"),
                        negation_one_qubit=sks.one_qubit_negation(ia.get("documentRaw"), raw),
                        eligible=(tree_kick or {}).get("eligible"),
                        label_q=(label.get("qubits"), label.get("lean_qubits")))
                    if not cov["covered"]:
                        raise ValueError(f"R:shave-full-circuit: the document's label cites {cov['theorem']} outside its "
                                         f"conditions: {'; '.join(cov['why'])}")
                    drv.update(peakTheorem=cov["theorem"], treeKickPeak=cov, qubitsStatusReason="No pinned print bridge")
            view["full"]["afKick"] = kb
            if (printed is not None and route == "A" and not drv and not qft_design
                    and (label or {}).get("theorem") in shave_ir.KICK_PEAK_PILOT_NAMES):
                # The outer check has already bound the exact circuit, variant and readout.
                # Do not copy raw status text or name a different board's theorem here.
                from .shave_provider import pinned_theorems
                certificate = ia.get("certificate")
                if certificate in pinned_theorems():
                    kb["certificate"]["status"] = f"certified: {certificate}"
            if (why := shave_ir.kick_headline_check(label, kb["qubits"], kb["qubitsStrict"])) is not None:
                raise ValueError(why)                       # lane G (G19): the printed kick-form Q is this price
            view["shave"].update(qubits=kb["qubits"], qubitsStrict=kb["qubitsStrict"], qubitsStatus="derived",
                                 tStrict=kb["tStrict"], tStrictRule="T + 1 per site kick",
                                 label=kb["label"], tKind="deterministic",
                                 kick={"scopes": kb["scopes"], "params": kb["params"], "windows": kb["windows"],
                                       "peakWindow": kb["peakWindow"], "certificate": kb["certificate"],
                                       "transient": kb["transient"]})
            pil = shave_ir.kick_peak_pilot(
                label, tree=isinstance(pp, ShavedTreeProvider), comparator="hybrid" if hybrid else "scratch",
                readout=readout, scopes=kb.get("scopes"), q=int(kb["qubits"]),
                board_scopes=sks.board_scopes(circuit, readout), variant=variant if hybrid else None,
                lowerer=(printed or {}).get("lowerer"), params=kb["params"])
            if pil is not None:
                if not (pil["matches"] and pil["bridged"] and pil["kindMatches"] and pil["qMatches"]):
                    raise ValueError(f"R:shave-full-circuit: the document's label cites {pil['theorem']!r} off its "
                                     f"configuration (scope map, bridge or reading): {pil}")
                # A pinned inequality justifies the bound only. Never set `exact` for it.
                st = "derived"
                if pil["promoted"]:
                    st = "lean-certified" if pil["exact"] else "lean-certified-upper-bound"
                    if not (printed and printed.get("W") == kb["params"]["W"] and 4 <= printed["W"] <= 64
                            and kb["printed"]["printsQ"]):
                        raise ValueError("R:shave-full-circuit: a verified kick peak requires the printed W and Q")
                    if pil["theorem"] in shave_ir.TREE_PARTIAL_LAYOUTS and printed.get("g") != kb["params"]["g"]:
                        raise ValueError("R:shave-full-circuit: a specialized tree kick peak requires its printed guard slack")
                    if pil["theorem"] == "Shor.AF.SF17p.j5_semiclassical_partial" and not _one_qubit_negation(pp):
                        raise ValueError("R:shave-full-circuit: the partial J5 peak requires one-qubit negation")
                    kb["qubitsStatus"] = st
                    kb["certificate"]["peak"] = pil["theorem"]
                    base_key = "hybrid" if hybrid else "full"
                    view["shave"]["proofs"][base_key]["why"] = (
                        "The nested theorem describes the reference circuit. The kick-form peak is bound separately by "
                        + pil["theorem"] + ".")
                view["shave"].update(qubitsStatus=st, kickPeakPilot={**pil, "status": st})
                if st == "lean-certified-upper-bound":
                    from .shave_provider import set_upper_bound
                    set_upper_bound(view["shave"], int(kb["qubits"]), pil["theorem"])
            if "cutLedger" in kb:
                view["shave"].update(inPlaceToffoli=kb["inPlaceToffoli"],
                                     rotations=kb["rsRotations"], eps=kb["eps"], qubitsRossSelinger=kb["qubits"])
            if cut_design:
                from . import shave_cut_design
                # The comparison above describes the plain hybrid. Only un-kicked rotations can use a
                # measured ancilla, and only the residual exponent IQFT has extension bits.
                peak = max(kb["windows"].values())
                mf_window = 3 if kb["rotationCounts"].get("exponent") else 1
                view["shave"]["rsMf"] = {"priced": view["shave"]["synthesis"], "windows": kb["windows"],
                                       "qubitsMixedFallback": kb["qubits"] + max(0, mf_window - peak),
                                       "note": "One measured ancilla in rotation windows only; kick carries are closed there."}
                if cut_design["bands"]:
                    view["shave"]["qftBand"] = cut_design["bands"]
                if methods:
                    shave_cut_design.synthesize(view, kb, methods)
            elif hybrid and isinstance(pp, ShavedTreeProvider):
                # #17h (staged; Tree17hPeak.md): the tree variant's kick-form peak, an equality on its exact coverage only
                # (independent of the certificate)
                peak = shave_ir.tree_variant_kick_peak(
                    variant, readout, label, int(kb["qubits"]),
                    leaf_only=af_kick.get("leaf") is not None and not af_kick.get("primitive") and not af_kick.get("design"),
                    W=int(kb["params"]["W"]), lowerer=(printed or {}).get("lowerer"))
                if peak is not None:
                    view["shave"].update(qubitsStatus="lean-certified", kickPeakTheorem=peak)
                    kb["certificate"]["peak"] = peak
    if label is not None and (sp_best is not None or isinstance(label, dict) and "signed_product_leaf" in label):
        from . import shave_signed_product
        if (why := shave_signed_product.check_printed(label.get("signed_product_leaf"), sp_best, "qubit_label")):
            raise ValueError(why)
    if sp_best is not None:
        from . import shave_signed_product
        shave_signed_product.apply(view, sp_best, board="full")
    if drv is not None and getattr(pp, "tree", None) is not None:
        if (why := sad.check_record(ia.get("aqftDriver"), drv, readout, required=bool(ia), tree=tree_record,
                                    board_certificate=ia.get("certificate"))) is not None:
            raise ValueError(why)
        if tree_kick and printed is not None:
            if drv["certificate"] == sks.TREE_DRIVER_KICK_MEASURED:
                kb["certificate"]["status"] = f"certified (error estimate, not a peak): {drv['certificate']}"
            cov = drv.get("treeKickPeak")
            if cov and cov["pinned"]:
                status = label.get("lean_qubits_status")
                if not (printed.get("W") == cov["W"] and kb["printed"]["printsQ"] and isinstance(status, str)
                        and status.startswith(f"Lean-certified: Q = {cov['rhs']} = 8792 + 2W at Lean's W = {cov['W']}: {cov['theorem']} ")
                        and status == ia["aqftDriver"].get("peak_certificate") == (printed.get("certificate") or {}).get("peak")):
                    raise ValueError("R:shave-full-circuit: inconsistent resolved tree driver peak or printed width")
                kb["certificate"]["peak"] = cov["theorem"]
                # drv.qubits is the un-kicked comparison, not the certified peak of the mixed run.
                kb["qubitsStatus"] = view["shave"]["qubitsStatus"] = "lean-certified"
                drv["qubitsStatusReason"] = "The tree driver comparison is derived. The mixed peak is certified separately."
                view["shave"]["aqftDriver"]["peakTheorem"] = cov["theorem"]
                view["shave"]["proofs"]["aqftDriver"].update(label=cov["theorem"], status="lean-certified")
                view["shave"]["proofs"]["full"]["why"] = "The reference peak excludes the driver. See the resolved tree driver peak."
    view["usage"], view["tables_used"] = usage, tables_used
    return view


#: The full-board hooks the AF route prices: the semiclassical readout, the AF hybrid (semiclassical, as built) and, beside it,
#: the global mixed fallback (`full_view` validates the last two). Every other hook is refused by its own `R:shave-*` id.
ADMITTED_HOOKS = ("measured", "hybrid", "fallback", "leaf", "qft", "quotient", "quotient_steps", "shell_leaf", "af_kick",
                  "aqft_driver")
HOOK_REFUSALS = {"design": "R:shave-design", "full_primitive": "R:shave-primitive",
                 "aqft": "R:shave-aqft", "sliced": None}


def check_request(hooks: Dict[str, Any]) -> None:
    from .shave_provider import refuse
    for key, value in hooks.items():
        if key in ADMITTED_HOOKS or value in (None, False, {}):
            continue
        rid = HOOK_REFUSALS.get(key)
        if key == "sliced":
            raise ValueError("an ancilla-free row canonicalises the bit-sliced adder before pricing; `sliced` never reaches the view")
        if rid is None:
            raise ValueError(f"unknown full-board hook {key!r}")
        refuse(rid)


# ---------------------------------------------------------------- the PhaseTripleProduct board

PTP_QUBITS_LABEL = "live-qubit peak of the ancilla-free PhaseTripleProduct (operand registers only)"
PTP_QUBITS_RULE = ("The live-qubit peak of one PhaseTripleProduct lowered ancilla-free (ForShor PTP.AF.lower with the "
                   "ancilla-free PhaseProduct lowerer for its slices): its three operand registers and nothing else, Q = 3n, "
                   "under the board's convention that a Toffoli holds no qubit. The strict count (a 4-T Toffoli with its clean "
                   "ancilla) is Q + 1, published beside it.")


def ptp_view(pp, n: int, delta: float, title: str) -> Dict[str, Any]:
    """The PhaseTripleProduct board's view of the AF row of `pp` (a `ShavedPTPProvider`), in `policy_view.view`'s keys plus
    `shave`."""
    eng = engine.load()
    from .pricing import _all_tables
    P = pp.policy.with_widths("exact")
    base = eng.policy_view.view(P, n, delta, title)
    priced = pp.price_ptp(n, delta)
    t = priced[pp.currency]["t_breakdown"]
    eps = t["rotation_eps"]
    calls = pp.walk(n)
    by_depth: Dict[int, Counter] = defaultdict(Counter)
    for depth, _kind, _w, _k, m, own in calls:
        for key, v in own.items():
            by_depth[depth][key] += m * v
    depth = max(c[0] for c in calls)
    levels, used = [], set()
    for d in range(depth + 1):
        here = [c for c in calls if c[0] == d]
        nodes = [c for c in here if c[1] == "node"]
        counts = dict(by_depth[d])
        _, rot, _ = shave_law.base_and_rotations(counts, pp.currency)
        T_d = _t(counts, pp, delta, eps)["t_count"]
        if nodes:
            w = max(c[2] for c in nodes)
            k = next(c[3] for c in nodes if c[2] == w)
            i = next(i for i, (th, _k, _p) in enumerate(pp.tbands) if th <= w)
            used |= {next(i for i, (th, _k, _p) in enumerate(pp.tbands) if th <= c[2]) for c in nodes}
            band = base["bands"][i]
            levels.append({"level": d, "width": w, "k": k, "table": band["table"], "digest": band["digest"],
                           "child_width": None, "children": 3 * k - 2, "nodes": sum(c[4] for c in nodes), "adders": None,
                           "rotations": int(rot), "T": T_d})
        else:
            levels.append({"level": d, "width": max(c[2] for c in here), "k": None, "table": "ancilla-free PTP leaf",
                           "digest": None, "child_width": None, "children": None, "nodes": sum(c[4] for c in here),
                           "adders": 0, "rotations": int(rot), "T": T_d})
    leaves = [c for c in calls if c[1] == "leaf"]
    leaf_counts: Counter = Counter()
    for c in leaves:
        for key, v in c[5].items():
            leaf_counts[key] += c[4] * v
    return {
        "trust": base["trust"], "title": title, "mode": P.mode, "n": n, "delta": delta,
        "T": t["t_count"], "engine2_T": None, "agree": False,
        "window": [n, n], "ladder_str": " -> ".join(f"{l['width']}:{l['k'] or 'leaf'}" for l in levels), "depth": depth,
        "leaf_width": max(c[2] for c in leaves), "leaf_calls": sum(c[4] for c in leaves),
        "gate_counts": gate_counts(priced["counts"], pp.currency), "t_breakdown": t, "widths": "exact",
        "width_rule": base["width_rule"], "qubits": priced["qubits"], "qubits_label": PTP_QUBITS_LABEL,
        "qubits_label_band": base["qubits_label"], "qubits_rule_band": base["qubits_rule"],
        "qubits_static": None, "qubits_qualtran_peak": None, "qubits_rule": PTP_QUBITS_RULE, "qubits_lean_static": None,
        "scan_cross_check": None,
        "leaf_share": (_t(dict(leaf_counts), pp, delta, eps)["t_count"] / t["t_count"]) if t["t_count"] else 0.0,
        "grid_leaf_cross_check": None,
        "bands": [dict(b, used_at_n=i in used) for i, b in enumerate(base["bands"])], "levels": levels,
        "tables": _all_tables(eng, P), "policy_json": base["policy_json"],
        "shave": pp.shave_block(priced),
    }
