"""Price one policy with the engine: the raw views `mapping.panel_of` turns into panels."""
from __future__ import annotations

import json
from typing import Any, Callable, Dict, Iterable, Optional

from . import engine
from .mapping import DELTA_VALUES, DESIGN_DELTA, HYBRID_DELTA

N = 2048
FULL_KEYS = ("n", "T", "T_base", "rotations", "T_per_rotation", "eps", "toffoli", "clifford", "cnot", "qubits", "layout",
             "qubits_layout", "qubits_peak", "peak_base_registers", "peak_extra", "negate", "ladder_str",
             "label", "main_label", "parts", "cross_checks", "lean_grid_leaf_T", "literal_lean_T", "work_width", "widths", "m_bits",
             "precision_rule", "census_trust", "trial_count", "end_to_end")


def _all_tables(eng: Any, P: Any) -> list:
    """Every distinct table of the policy (by digest), arity descending, ties in band order. The engine's view keeps one table per
    arity, which drops tables when two bands use different tables of the same `k` (for example, a policy with 11 tables over 7
    arities), while its trust counts every distinct table, and the contract requires the two to agree. For a policy with one table
    per arity this is the engine's own list, in the same order, so panels already published are unchanged. Kept here, outside
    `evaluation/engine`, so the fix does not move `engineRevision` (and so the epoch)."""
    seen: Dict[str, Any] = {}
    for b in P.bands:
        seen.setdefault(b.table.digest, b.table)
    return [eng.policy_view.table_view(t) for t in sorted(seen.values(), key=lambda t: -t.k)]


def _fix_bands_used(view: Dict[str, Any]) -> None:
    """`bands[].used_at_n` from the levels the view itself priced: a band is used at n when its table is on the chain. The engine
    derives it from one table per arity, so a second table of the same k that is on the chain was marked unused. Same meaning,
    computed by digest; kept outside `evaluation/engine` for the same reason as `_all_tables`."""
    used = {l["digest"] for l in view["levels"] if l.get("digest")}
    for b in view["bands"]:
        b["used_at_n"] = b["digest"] in used


def price_views(policy: Any, title: str, delta_key: str, boards: Iterable[str], *, measured: bool = False,
                design: Optional[Dict[str, Any]] = None, pricer: Optional[Callable[..., Any]] = None,
                primitive: Optional[Dict[str, Any]] = None,
                preparation: Optional[Any] = None, hybrid: Optional[Any] = None,
                full_primitive: Optional[Dict[str, Any]] = None,
                fallback: Optional[Dict[str, str]] = None,
                aqft: Optional[Dict[str, Any]] = None,
                leaf: Optional[Any] = None,
                sliced: Optional[Dict[str, str]] = None,
                board_q: bool = False,   # freeing:F3 (the PhaseTripleProduct primitive row's Q convention)
                negation: Optional[Dict[str, str]] = None,      # freeing:I1
                kick: Optional[Dict[str, int]] = None) -> Dict[str, Dict[str, Any]]:      # freeing:H3
    """Views for a `tcost` Policy at one delta: 'pp' or 'ptp' is the single-product view; 'full' adds the whole run's pricing.
    The policy is priced at the exact widths the boards use.

    `design` is the compiled full-run QFT design (`full_run_design.design_of`), or None for no design at all, which is the
    engine's default and reproduces every published price byte for byte: the full-run pricer is ALWAYS called with exactly
    the arguments it was called with before this parameter existed, not with `design=None`, and with None nothing else
    happens either. `pricer` replaces `fullalg.price_full` (a test seam).

    A design is NEVER passed to the full-run pricer. The design axis is priced by an out-of-engine OVERLAY
    (`qft_overlay.project`, substituting each designed family's census from in-epoch constructions) precisely because any edit
    to `evaluation/engine` -- including an additive `design=` parameter, including a comment -- moves `dataFingerprint` and
    `engineRevision` and so the epoch (`qft_overlay` module docstring: appending one comment line to `site_engine/fullalg.py`
    moves ab1f8887b1b50e56 to d3bda33d5ddd5dca). So the engine prices the coherent reference exactly as it always did, the
    design is applied on top of that frozen result -- mirroring the `measured` readout hook directly above -- and the
    overlay's answer is reported as `view["full"]["qft"]`. `fullalg.price_full` has no `design` parameter and must not grow
    one.

    `primitive` is the compiled `submitted_primitive` selector and `preparation` its attested catalyst words,
    for the STANDALONE B2/B3 primitive on the single-product boards. Both default to None, and with None the
    single-product branch is the plain call -- no key is added to the view, so every panel ever published is
    byte-identical. Like `measured` and `design`, the primitive is priced OUTSIDE the engine, by
    `primitive_overlay.project`, on top of the frozen default view; the engine's own default price in that view is not
    touched, which is what keeps the default panels' digests unmoved.

    `hybrid` is the bound HRS-PP-hybrid census (`comparator_overlay.bind_compiled_hybrid`), or None. With None nothing
    is added. `fallback` is a synthesis-method selection `{site: method}` (`fallback_overlay.split_rotations`: QFT
    families, steps and `global`; fallback, mixed fallback, direct), or None; with one, at `DESIGN_DELTA` only, the full
    board's view gains `full["expected"]` and `full["synthesis"]` (`fallback_overlay.priced_of`) on top of the
    deterministic blocks below. With None nothing is added.
    With a hybrid, the full board's view gains `full["hybrid"] = comparator_overlay.project(...)` on top of the
    frozen coherent result, exactly as `readout` is added; a hybrid is priced at `HYBRID_DELTA` only (its full-board row
    exists there alone), it carries its own design, so a reference `design` beside it is refused, and a measured
    hybrid is priced beside the measured `readout` block it starts from.

    `full_primitive` is the same compiled selector for the FULL order-finding board: catalyticB2 priced by
    `full_board_primitive` on top of the frozen full view (`project_reference` with the design and the readout of this
    call; `project_hybrid` beside a `hybrid`), the pool divided once and the run's one phase gradient shared. It
    defaults to None, and with None the full branch is the plain call (no key is added). With synthesis
    methods as well (`fallback`), the scopes the methods name stay rotations in the primitive's projection (one method
    per site), and the methods' terms are priced on the primitive's own tolerance and rate
    (`full_board_primitive.expected_with`); a global method beside the primitive prices the rotations it does not kick
    (`full_leaf_overlay.expected_with`)."""
    # shave begin -- an ancilla-free PhaseTripleProduct row is priced by its own provider and view (`shave_provider`)
    from . import shave_provider as _shave
    if isinstance(policy, _shave.ShavedPTPProvider):
        return _shave.price_ptp_views(policy, title, delta_key, boards, measured=measured, design=design, primitive=primitive,
                                      hybrid=hybrid, full_primitive=full_primitive, fallback=fallback, aqft=aqft, leaf=leaf,
                                      sliced=sliced, negation=negation, board_q=board_q, preparation=preparation, pricer=pricer)
    # shave end
    eng = engine.load()
    delta = DELTA_VALUES[delta_key]
    from . import pp_provider
    # A PhaseProduct provider other than a band policy (a tree) is priced through the same guards and hooks below; only
    # the two views come from its own recursion (`tree_view`).
    pp = policy if isinstance(policy, pp_provider.PhaseProduct) and policy.route != "policy" else None
    if isinstance(policy, pp_provider.BandProvider):
        policy = policy.policy
    P = policy.with_widths("exact") if pp is None else None
    boards = list(boards)
    # shave begin -- the ancilla-free PhaseProduct (`shave_provider`): the scratch negation and the bit-sliced adder name gates the
    # AF circuit lacks, so both are canonicalised to the default and `negation_overlay` / `sliced_add_overlay` are bypassed
    # explicitly (BUILD_SCOPE §3.7); every option the route does not price yet is refused by its `R:shave-*` id
    if pp is not None and pp.route == "shave":
        from . import shave_provider
        shave_provider.check_delta(delta_key)               # COMPAT A7: delta 1e-2 only
        # COMPAT A4: exact Ross-Selinger families are the reference; approximate ones are the full board's banded twiddles
        quotient = design["quotient"] if isinstance(design, dict) and set(design) == {"quotient"} else None   # COMPAT #12
        quotient_steps = quotient_pp_kick = None
        if quotient:
            from . import shave_quotient
            shave_quotient.check_profile(quotient)
            if primitive or full_primitive or (leaf is not None and getattr(leaf, "form", None) in ("uniform", "cma")):
                default = primitive or full_primitive
                quotient_steps = shave_quotient.steps_request(default, leaf)
                # the PhaseProduct board keeps the declaration's own kick (`ppKick`, standalone: AF-B3 included)
                from . import shave_kick_scoped as _sks_q
                quotient_pp_kick = {"primitive": _sks_q.backend_of(default), "leaf": leaf}
                primitive = full_primitive = None
                leaf = None
            design = None
        # K4 (COMPAT #8-#11, #16, #17): the kick forms Lean admits beside `.shave` -- a catalytic primitive, a uniform /
        # cma leaf, catalytic QFT families and phase steps -- are priced by `shave_kick_scoped`, scope by scope
        from . import shave_kick_scoped as _sks
        declared = design or {}
        if "full" in boards and getattr(pp, "cut_selection", None) is not None and pp.cut_selection != (declared, fallback or {}):
            shave_provider.refuse("R:shave-design", "cut hybrid methods or families disagree with the print")
        if getattr(pp, "original_work_cuts", None) is not None and set(declared) == {"work"}:
            # The two work transforms have already been lowered as effective cuts. The hybrid ledger
            # reserves their family ceiling, so the generic QFT overlay must not replace them again.
            design = None
        kick_design, design = _sks.kick_design_of(design)
        kick_primitive = primitive or full_primitive
        kick_leaf = leaf if _sks.kick_leaf(leaf) else None
        af_kick = None
        if _sks.declares_kick(kick_primitive, kick_leaf, kick_design):
            if quotient:
                _sks.check_composition(quotient=quotient)
            af_kick = {"primitive": _sks.backend_of(kick_primitive), "leaf": kick_leaf, "design": kick_design,
                       "delta_key": delta_key}
            if getattr(pp, "hybrid_cuts", None) and "full" in boards and (hybrid or pp.comparator == "hybrid"):
                from . import shave_cut_design
                if fallback or any(isinstance(v, dict) and v.get("target") == "approximate" for v in declared.values()):
                    shave_provider.reference_design(design)
                    try:
                        plan = shave_cut_design.resolve(pp, declared, fallback, measured)
                    except ValueError as error:
                        shave_provider.refuse("R:shave-design", str(error))
                    # Explicit step methods override a default kick leaf (KScopes.ofDecl). Other methods
                    # change only the price of surviving rotations, never a family or leaf's kick form.
                    overrides = {s: {"backend": m} for s, m in plan["methods"].items() if s in _sks.STEP_SCOPES}
                    af_kick.update(cutDesign=plan, design={**kick_design, **overrides})
                    design = fallback = None
            # M1 #18: beside J5's driver a band on a family it leaves exact is priced with the kick forms (the mixed run)
            _driver_j5 = aqft is not None and hybrid is None and pp.comparator != "hybrid"
            _sks.check_composition(fallback=fallback, rotations_leaf=leaf if kick_leaf is None else None,
                                   qft_design=None if _driver_j5 else shave_provider.reference_design(design))
            # #27k: no tree-hybrid kick statement exists (lane K); adaptiveB3's full run stays plain (`ofDecl`)
            if not _sks.TREE_HYBRID_KICK_OPEN and getattr(pp, "tree", None) is not None and (
                    hybrid is not None or getattr(pp, "comparator", None) == "hybrid") and (
                    kick_leaf is not None or kick_design or af_kick["primitive"] not in (None, "adaptive-b3")):
                raise ValueError(_sks.TREE_HYBRID_KICK_REFUSAL)
            primitive = full_primitive = None
            leaf = None if kick_leaf is not None else leaf
        qft_design = design if shave_provider.reference_design(design) else None
        design = None
        # upstream #101: the signed-product leaf on an AF row is a label charge (`shave_signed_product`), not a rotations leaf
        from . import signed_product_leaf as _spl_af
        signed_af = leaf is not None and _spl_af.is_form(leaf)
        if signed_af:
            if primitive or quotient:
                shave_provider.refuse("R:shave-leaf", "the signed-product leaf takes no primitive and no quotient-stream profile")
            leaf = None
        # COMPAT #18 (lane B, build 16): the approximate-QFT driver beside J5 is the repaired core (`shave_aqft_driver`),
        # printed beside the reference full run, the Ross-Selinger primitive and a rotations leaf only (Lean's rc 3 otherwise)
        aqft_j5 = None
        if aqft is not None and hybrid is None and pp.comparator != "hybrid":
            from . import shave_aqft_driver
            shave_aqft_driver.driver_of(aqft)
            # B20 (M1 groups 2 and 3): the tree's J5 takes the driver (Lean `treeShaveDriverDoc`, derived), and a
            # synthesis-only design is priced beside it (`shave_aqft_driver.synthesis_detail`)
            # M1 #18 (Lean DL19 `shaveDriverDoc`): a kick form or a band beside the policy's J5 driver is the mixed run
            # (`shave_kick_scoped`, `driver=` / `band=`), on the families the driver leaves exact; on a tree too: the kick
            # form (T-20jk, `j5AqftTreeCoreRK`), a band (T-20jb, `…RB`) and both (D2tree's treeband cell, `…RKB`). A
            # band or kick family on a family the driver builds stays refused (`check_kick_beside`, Lean aqftNotStacked)
            if (quotient or signed_af or design
                    or (leaf is not None and af_kick is None and shave_provider.leaf_method(leaf) is None)):
                shave_aqft_driver.refuse_beside()
            if af_kick is not None:
                shave_aqft_driver.check_kick_beside(aqft, af_kick)
            aqft_j5, aqft = aqft, None
        pp.canonicalised.update(shave_provider.canonicalise(negation=negation, sliced=sliced))
        negation = sliced = None
        shave_provider.check_request(boards=boards, measured=measured, design=design, primitive=primitive, hybrid=hybrid,
                                     full_primitive=full_primitive, fallback=fallback, aqft=aqft, leaf=leaf,
                                     board_q=board_q)
        if (hybrid is not None or pp.comparator == "hybrid") and delta_key != HYBRID_DELTA and "full" in boards:
            raise ValueError(f"an HRS-PP-hybrid full-board row is priced at delta {HYBRID_DELTA} only, not {delta_key}")
        # the AF hybrid and its mixed fallback are the AF row's own (`shave_view.full_view`), not the grow-mode hooks below
        shave_hooks = {**({"hybrid": hybrid} if hybrid is not None else {}), **({"fallback": fallback} if fallback else {}),
                       **({"shell_leaf": True} if signed_af else {}),
                       **({"qft": qft_design} if qft_design else {}),
                       **({"quotient": quotient} if quotient else {}),
                       **({"quotient_steps": quotient_steps} if quotient and quotient_steps else {}),
                       **({"leaf": leaf} if leaf is not None else {}),
                       **({"af_kick": af_kick} if af_kick else {}),
                       **({"aqft_driver": aqft_j5} if aqft_j5 is not None else {})}
        shave_leaf = ({"leaf": leaf, "delta_key": delta_key} if leaf is not None else {}) | (
            {"shell_leaf": True} if signed_af else {})
        if af_kick:
            shave_leaf = {**shave_leaf, "af_kick": af_kick, "delta_key": delta_key}
        elif quotient_pp_kick:
            shave_leaf = {**shave_leaf, "af_kick": quotient_pp_kick, "delta_key": delta_key}
        hybrid = fallback = leaf = None
    # shave end
    # freeing:I1 begin
    if negation is not None:
        # the scratch negation (`negation_overlay`): the single-product boards only, beside no other option; refused by name otherwise
        from . import negation_overlay
        negation_overlay.check_request(negation, boards=boards, readout=measured, hybrid=hybrid, aqft=aqft,
                                       primitive=primitive, full_primitive=full_primitive, fallback=fallback, design=design,
                                       leaf=leaf, sliced=sliced)
    # freeing:I1 end
    if sliced is not None:
        from . import sliced_add_overlay
        # freeing:D1 begin
        from . import sliced_v2
        sliced_v2.check_request(sliced, boards=boards, tree=pp is not None, hybrid=hybrid, aqft=aqft,
                                primitive=primitive, full_primitive=full_primitive, fallback=fallback, design=design,
                                leaf=leaf)
        # freeing:D1 end
    if hybrid is not None:
        # A precondition on the caller, as the design's below: a hybrid's full-board row exists at HYBRID_DELTA only
        # (`request._build_request` leaves the full board out of the other three deltas).
        if delta_key != HYBRID_DELTA:
            raise ValueError(f"an HRS-PP-hybrid full-board row is priced at delta {HYBRID_DELTA} only, not {delta_key}")
        if design is not None:
            raise ValueError("the HRS-PP-hybrid comparator carries its own design; no reference design or standalone "
                             "primitive is priced beside it")
        if "full" not in boards:
            raise ValueError("the HRS-PP-hybrid comparator belongs to the full order-finding board, which is not being priced")
        if measured != (hybrid.readout == "measured"):
            raise ValueError("a measured hybrid is priced beside the measured readout, a coherent one never")
    if design is not None:
        # The QFT design surface is qualified at one precision only. This stays a
        # PRECONDITION on the caller, not a silent drop: scoping the design to the panel it belongs to is
        # `request._build_request`'s job (it asks for `design=` at `DESIGN_DELTA` and asks for the other three deltas
        # with no `design` keyword at all, which is the call 792464f made), and a design arriving here at another
        # delta is a programming error. Dropping it instead would price one thing and report another.
        if delta_key != DESIGN_DELTA:
            raise ValueError(f"a full-run design is priced at delta {DESIGN_DELTA} only, not {delta_key}")
        if "full" not in boards:
            raise ValueError("a full-run design belongs to the full order-finding board, which is not being priced")
        # A measured readout WITH a design is priced by ONE rule, `readout_qft_overlay.project`:
        # both census patches applied together and the synthesis pool divided once over the joint
        # rotation total. The two single overlays are never stacked, and a measured view never carries `qft`.
    if aqft is not None:
        # forshor_aqft's driver on the reference multiplication, priced on the measured run at every delta by
        # `aqft_overlay.project` on top of the frozen view (`view["full"]["aqft"]`). With no driver nothing here runs. On
        # the hybrid the driver is its cuts (`aqft_overlay.fold_into_hybrid`) and is priced by the `hybrid` hook instead.
        if "full" not in boards or hybrid is not None:
            raise ValueError("an aqft driver on the reference multiplication is priced on the full board, and never "
                             "beside a hybrid (whose cuts carry it)")
    price_full = pricer or eng.fullalg.price_full
    out: Dict[str, Dict[str, Any]] = {}
    for board in boards:
        # shave begin
        if pp is not None and pp.route == "shave":
            if board == "full":
                out[board] = pp.full_view(N, delta, delta_key, f"{title}, full order finding, n = {N}", measured=measured,
                                          **shave_hooks)
            else:
                out[board] = pp.pp_view(N, delta, title, **shave_leaf)
            continue
        # shave end
        if pp is not None:
            from . import tree_view
            title_here = f"{title}, full order finding, n = {N}" if board == "full" else title
            if board == "full":
                view = tree_view.full_view(pp, N, delta, delta_key, title_here, measured=measured, design=design,
                                           hybrid=hybrid, full_primitive=full_primitive, fallback=fallback, aqft=aqft,
                                           **({"leaf": leaf} if leaf is not None else {}),
                                           **({"kick": kick} if kick else {}),      # freeing:H3
                                           # freeing:D3 begin
                                           **({"sliced": sliced} if sliced is not None else {}))
                                           # freeing:D3 end
            else:
                view = tree_view.pp_view(pp.raw, N, delta, title_here,
                                         **({"negation": negation} if negation is not None else {}),      # freeing:I1
                                         **({"sliced": sliced} if sliced is not None else {}))   # freeing:D3
                if primitive:
                    from .primitive_overlay import project
                    if (primitive or {}).get("backend") == "adaptive-b3":
                        # The adaptive probe's expected T is rounded up ONCE over the census, as the verifier binary
                        # charges it; the frozen overlay refuses a census that leaves a remainder (`adaptive_b3_overlay`).
                        from .adaptive_b3_overlay import project
                    view["primitive"] = project(pp, view, primitive, preparation=preparation)
                if leaf is not None:
                    from .pp_leaf_overlay import project as leaf_project
                    # freeing:SP begin -- the signed-product leaf form has its own PhaseProduct-board pricer
                    from . import signed_product_leaf as _spl
                    if _spl.is_form(leaf):
                        from .signed_product_overlay import price_pp as leaf_project
                    # freeing:SP end
                    _leaf_delta(leaf, delta_key)
                    view["leaf"] = leaf_project(pp, view, leaf, delta_key)
            out[board] = view
        elif board == "full":
            if P.mode != eng.tables.PAIR:
                raise ValueError("only a PhaseProduct policy is priced on the full order-finding board")
            full = price_full(P, N, delta, detail=True)
            view = eng.policy_view.view(P, N, delta, f"{title}, full order finding, n = {N}")
            if sliced is not None:
                # the panel's own single-product numbers are priced under the option too (the board path)
                sliced_add_overlay.adjust_view(P, view, sliced)
            view["full"] = {k: full.get(k) for k in FULL_KEYS}
            full_hooks(P, full, view["full"], delta_key, measured=measured, design=design, hybrid=hybrid,
                       full_primitive=full_primitive, fallback=fallback, aqft=aqft,
                       **({"leaf": leaf} if leaf is not None else {}),
                       **({"kick": kick} if kick else {}),      # freeing:H3
                       **({"sliced": sliced} if sliced is not None else {}))
            view["usage"], view["tables_used"] = full.get("usage"), full.get("tables_used")
            view["tables"] = _all_tables(eng, P)
            _fix_bands_used(view)
            out[board] = view
        else:
            want = eng.tables.PAIR if board == "pp" else eng.tables.TRIPLE
            if P.mode != want:
                raise ValueError(f"a {P.mode} policy does not belong on the {board} board")
            view = eng.policy_view.view(P, N, delta, title)
            if negation is not None:                                           # freeing:I1
                negation_overlay.adjust_view(P, view, negation)                # freeing:I1
            if sliced is not None:
                # freeing:D4 begin
                from . import sliced_v2
                sliced_v2.adjust_view(P, view, sliced)
                # freeing:D4 end
            if primitive:
                # The standalone primitive's hook. The same shape as the two full-board hooks
                # above: the engine prices the default exactly as it always did, and the overlay is applied
                # ON TOP of that frozen view, so a request naming no primitive is byte-identical. The
                # overlay prices the standalone B2/B3 primitive on the single-product boards only, which is
                # why the hook is here and not in the `full` branch.
                from .primitive_overlay import project
                # freeing:F3 begin
                if board_q:
                    # A published PhaseTripleProduct B2 row: the board's Q plus the catalyst's slots (`ptp_primitive_overlay`),
                    # not the standalone layout's own peak. The local qualification route does not pass the flag.
                    from .ptp_primitive_overlay import project
                # freeing:F3 end
                if (primitive or {}).get("backend") == "adaptive-b3":
                    # The adaptive probe: its expected T is rounded up once over the census (`adaptive_b3_overlay`), and
                    # it keeps no resident catalyst, so a published row's Q is the board's own.
                    from .adaptive_b3_overlay import project as _b3
                    project = (lambda *a, **kw: _b3(*a, board_q=True, **kw)) if board_q else _b3
                view["primitive"] = project(P, view, primitive, preparation=preparation)
                if sliced is not None:
                    # freeing:D5 begin
                    from . import sliced_v2
                    sliced_v2.correct_primitive(P, view, primitive)
                    # freeing:D5 end
            if leaf is not None:
                # The PhaseProduct leaf's hook, beside the primitive's and of the same shape: the overlay is applied on
                # top of the frozen default view, and with no leaf nothing here runs.
                # freeing:F2 begin
                if board not in ("pp", "ptp"):
                # freeing:F2 end
                    raise ValueError("R:leaf-ptp: a PhaseProduct leaf is not offered on the PhaseTripleProduct board")
                from .pp_leaf_overlay import project as leaf_project
                # freeing:SP begin
                from . import signed_product_leaf as _spl
                if _spl.is_form(leaf):
                    if board == "ptp":
                        raise ValueError(f"{_spl.CLASS}-ptp: the {_spl.LABEL} is not offered on the PhaseTripleProduct board")
                    from .signed_product_overlay import price_pp as leaf_project
                # freeing:SP end
                # freeing:F2 begin
                if board == "ptp":
                    # The PhaseTripleProduct board's own rule (a `rotations` method, `ptp_leaf_overlay`), the same shape of hook.
                    from .ptp_leaf_overlay import project as leaf_project
                # freeing:F2 end
                _leaf_delta(leaf, delta_key)
                view["leaf"] = leaf_project(P, view, leaf, delta_key)
            # freeing:F2 begin
            if board == "ptp" and ("leaf" in view or board_q):
                # The owner-approved wording of a PhaseTripleProduct option row's Q (rows F2 and F3: Table 13's PhaseTripleProduct
                # option row); with `N2_APPROVED` false this changes nothing.
                from .ptp_leaf_overlay import qubit_words
                if (words := qubit_words(view)) is not None:
                    view["qubits_label"], view["qubits_rule"] = words
            # freeing:F2 end
            view["tables"] = _all_tables(eng, P)
            _fix_bands_used(view)
            out[board] = view
    return out


def _leaf_delta(leaf, delta_key: str) -> None:
    """A rotations or cma leaf is priced on the PhaseProduct board at `DESIGN_DELTA` only, as on the full board (the
    uniform leaf is catalyticB2, priced at every delta)."""
    from .phase_leaf import Leaf
    from .signed_product_leaf import leaf_of_selection       # freeing:SP (the same reader, with the signed-product form added)
    form = (leaf if isinstance(leaf, Leaf) else leaf_of_selection(leaf)).form
    if form != "uniform" and delta_key != DESIGN_DELTA:
        raise ValueError(f"R:leaf-delta: a {form} PhaseProduct leaf is priced at delta {DESIGN_DELTA} only, not "
                         f"{delta_key}")


def full_hooks(P: Any, full: Dict[str, Any], view_full: Dict[str, Any], delta_key: str, *, measured: bool = False,
               design: Optional[Dict[str, Any]] = None, hybrid: Optional[Any] = None,
               full_primitive: Optional[Dict[str, Any]] = None, fallback: Optional[Dict[str, str]] = None,
               aqft: Optional[Dict[str, Any]] = None, leaf: Optional[Any] = None,
               sliced: Optional[Dict[str, str]] = None, kick: Optional[Dict[str, int]] = None) -> None:      # freeing:H3
    """The full board's overlay hooks on the frozen coherent result `full` of `P` (a policy or a PhaseProduct provider,
    `pp_provider`), written into `view_full`: the readout, the approximate-QFT driver, the QFT design, the composed pair,
    the hybrid comparator, the full-board primitive and the expected price. `price_views` calls it for a band policy; a
    tree submission's full board calls it with its provider (`tree_route.publish`), so both are priced by the same
    hooks.

    With a declared PhaseProduct leaf (`leaf`, a rotations or cma `phase_leaf.Leaf`), the deterministic hooks run as
    without it, and then `full_leaf_overlay.project` prices the leaf at every PhaseProduct leaf site on top of them,
    with the synthesis methods (`fallback`) handed to it: one division of the pool over every claim. The standalone
    synthesis-method hook does not run beside a leaf (the leaf's block carries the methods' terms).

    `sliced` (`sliced_add_overlay`; None: nothing changes, byte for byte) prices every shifted `addScaled` as one adder of
    width `w2 - sh`: the coherent result `full` (and `view_full`, from its keys) is corrected IN PLACE first, and `P` is
    wrapped (`SlicedProvider`) so the readout and the QFT design see the same sliced currency; both before the hooks below.
    Combinations the option does not compose with are refused by name (`R:sliced-...`)."""
    # freeing:H3 begin -- the selective kick is priced on top of the run's own measured price: every hook runs without it, then the
    # kick block (`kick_overlay`) is added last (it refuses by name every pair it does not price)
    if kick:
        from . import kick_overlay
        kick_overlay.check_beside(sliced=sliced, leaf=leaf, full_primitive=full_primitive, hybrid=hybrid, aqft=aqft,
                                  fallback=fallback, design=design, measured=measured)
        full_hooks(P, full, view_full, delta_key, measured=measured, design=design, hybrid=hybrid, full_primitive=full_primitive,
                   fallback=fallback, aqft=aqft)
        view_full["kick"] = kick_overlay.project_full(P, full, view_full, kick, measured=measured, design=design,
                                                      hybrid=hybrid, fallback=fallback, aqft=aqft)
        return
    # freeing:H3 end
    # freeing:SP begin -- the signed-product leaf is the run's own price (every hook runs without a leaf, then the plain price is
    # ranked) with the shell at every leaf site and its qubits charged: the leaf block is added last
    _spl = None
    if leaf is not None:                      # the pack's pricing rules carry no leaf module: nothing is imported without a leaf
        from . import signed_product_leaf as _spl
    if _spl is not None and _spl.is_form(leaf):
        if sliced is not None:
            raise ValueError(f"{_spl.CLASS}-design: the sliced adder is not priced beside the {_spl.LABEL}")
        full_hooks(P, full, view_full, delta_key, measured=measured, design=design, hybrid=hybrid, full_primitive=full_primitive,
                   fallback=fallback, aqft=aqft)
        from . import signed_product_overlay
        view_full["leaf"] = signed_product_overlay.project_full(P, full, view_full, leaf, design=design, measured=measured,
                                                                hybrid=hybrid, fallback=fallback, aqft=aqft)
        return
    # freeing:SP end
    if sliced is not None:
        from . import sliced_add_overlay
        # freeing:D1 begin
        from . import sliced_v2
        sliced_v2.check_request(sliced, tree=getattr(P, "route", "policy") == "tree", hybrid=hybrid, aqft=aqft,
                                full_primitive=full_primitive, fallback=fallback, design=design, leaf=leaf)
        # freeing:D1 end
        if "slicedAdd" not in full:
            # freeing:D3 begin
            from . import sliced_v2
            adjusted, _ann = sliced_v2.adjust_full(P, full, sliced)
            # freeing:D3 end
            full.update(adjusted)
            for key in view_full:
                if key in adjusted:
                    view_full[key] = adjusted[key]
        view_full["slicedAdd"] = full["slicedAdd"]
        # freeing:D3 begin
        from . import sliced_v2
        P = sliced_v2.wrap(P, sliced)
        # freeing:D3 end
    if measured:
        from .readout_overlay import project
        view_full["readout"] = project(P, full)
    if aqft is not None:
        from .aqft_overlay import project as aqft_project
        # freeing:C2 begin
        from . import steps_compose
        if steps_compose.steps_of(design):
            if not measured:
                raise ValueError("R:semiclassical: an approximate-QFT driver beside a catalytic phase-product step is priced on "
                                 "the semiclassical readout only")
            aqft_project = lambda P_, full_, aqft_, design_, measured=True: steps_compose.project_driver(P_, full_, aqft_, design_)
        # freeing:C2 end
        view_full["aqft"] = aqft_project(P, full, aqft, design, measured=measured)
    if design is not None and aqft is not None:
        pass                    # the design is priced inside the driver's block (one division)
    elif design is not None and measured:
        from .readout_qft_overlay import project
        # freeing:H2 begin
        from .phase_grid_ext import priced as _lower_edge_priced
        view_full["readoutQft"] = _lower_edge_priced(project, P, full, design)
        # freeing:H2 end
    elif design is not None:
        from .qft_overlay import project
        # freeing:G1 begin
        from . import coherent_design_overlay
        if coherent_design_overlay.applies(design):
            project = coherent_design_overlay.project
        # freeing:G1 end
        view_full["qft"] = project(P, full, design)
    if hybrid is not None:
        from .comparator_overlay import project
        # freeing:HC begin -- shapes the old module refuses are priced by the fork; every shape it accepts stays its own
        from .hybrid_compose import project
        # freeing:HC end
        # freeing:A1 begin -- catalytic Steps 1/2/5 beside the hybrid; the projection under them is the fork's (which is the old
        # module's own for every shape the old module accepts)
        from . import steps_compose
        if getattr(hybrid, "phase_steps", None):
            if leaf is not None:
                raise ValueError("R:cmp-catalytic-step: a catalytic phase-product step beside the HRS-PP-hybrid is not priced "
                                 "beside a PhaseProduct leaf")
            _fork_project = project
            project = lambda P_, full_, bound_: steps_compose.hybrid_project(P_, full_, bound_, project_fn=_fork_project)   # freeing:integration
        # freeing:A1 end
        # As JSON: the block holds the bound census's own evidence object, which every delta's block shares.
        view_full["hybrid"] = json.loads(json.dumps(project(P, full, hybrid)))
    if leaf is not None:
        if full_primitive is not None:
            raise ValueError("R:leaf-twice: a PhaseProduct leaf and a full-board primitive are not priced together")
        # freeing:C4 begin
        if aqft is not None:
            from .aqft_leaf import project as _aqft_leaf_project
            view_full["leaf"] = json.loads(json.dumps(_aqft_leaf_project(P, full, view_full, leaf, design=design,
                                                                         measured=measured, fallback=fallback)))
            return
        # freeing:C4 end
        from . import full_leaf_overlay
        # freeing:G3 begin
        from . import coherent_leaf_overlay
        if coherent_leaf_overlay.applies(measured=measured, hybrid=hybrid, fallback=fallback):
            view_full["leaf"] = json.loads(json.dumps(coherent_leaf_overlay.project(
                P, full, view_full, leaf, design=design, fallback=fallback)))
            return
        # freeing:G3 end
        # freeing:H5 begin -- a leaf beside the hybrid whose methods name `step4`: the fork; every other request is the frozen price
        if hybrid is not None and fallback and fallback.get("step4", "ross_selinger") != "ross_selinger":
            from . import hybrid_compose
            view_full["leaf"] = json.loads(json.dumps(hybrid_compose.leaf_project(
                P, full, view_full, leaf, design=design, measured=measured, hybrid=hybrid, fallback=fallback)))
            return
        # freeing:H5 end
        # freeing:H2 begin
        from .phase_grid_ext import priced as _lower_edge_priced
        view_full["leaf"] = json.loads(json.dumps(_lower_edge_priced(
            full_leaf_overlay.project, P, full, view_full, leaf, design=design, measured=measured, hybrid=hybrid,
            fallback=fallback)))
        # freeing:H2 end
        return
    # freeing:G2 begin
    if fallback and delta_key == DESIGN_DELTA and not measured and full_primitive is None \
            and (hybrid is None or "exponent" in fallback):
        # A synthesis method on the coherent reference run, or on the exponent IQFT beside the coherent hybrid: refused
        # below today; every other coherent hybrid method design is priced below exactly as before.
        from . import coherent_synthesis
        expected, synthesis = coherent_synthesis.priced_of(P, full, view_full, fallback)
        view_full["expected"] = json.loads(json.dumps(expected))
        view_full["synthesis"] = json.loads(json.dumps(synthesis))
        return
    # freeing:G2 end
    if fallback and (delta_key != DESIGN_DELTA or not (measured or (hybrid is not None and hybrid.readout == "coherent"))):
        raise ValueError(f"a rotation-fallback design is priced beside the semiclassical readout or the "
                         f"coherent HRS-PP-hybrid at delta {DESIGN_DELTA} only, not {delta_key}")
    if full_primitive is not None:
        # The full-board primitive's hook, on top of the frozen full result like the hooks above: the composed
        # price (readout, design or hybrid, and the primitive in one census, one division of the pool, one
        # gradient). The sites a synthesis method names stay rotations (`keep_rs`): one method per site.
        from . import full_board_primitive as fbp
        keep = fbp.kept_scopes(fallback)
        # adaptiveB3 (`full_board_b3`): the same census, its own division of the pool and frame
        from . import full_board_b3 as fb3
        b3 = fb3.is_b3(dict(full_primitive))
        # freeing:C5 begin
        if aqft is not None:       # either primitive beside the driver: adaptiveB3 re-divides catalyticB2's census
            from . import aqft_primitive
            project = fb3.project_aqft if b3 else aqft_primitive.project
            view_full["primitive"] = json.loads(json.dumps(project(
                P, full, view_full["aqft"], dict(full_primitive) if b3 else full_primitive, design=design,
                fallback=fallback, keep_rs=keep)))
            if fallback:
                # the methods on this projection (`aqft_primitive.expected_with`), at DESIGN_DELTA on the measured run
                if delta_key != DESIGN_DELTA or not measured:
                    raise ValueError(f"a synthesis-method design is priced beside the semiclassical readout at delta "
                                     f"{DESIGN_DELTA} only, not {delta_key}")
                expected, synthesis = aqft_primitive.expected_with(P, full, view_full, fallback)
                view_full["expected"] = json.loads(json.dumps(expected))
                view_full["synthesis"] = json.loads(json.dumps(synthesis))
            return
        # freeing:C5 end
        # freeing:C3 freeing:H6 begin
        from . import steps_compose
        keep = sorted(set(keep) | set(getattr(full_primitive, "rs_steps", ())))
        if hybrid is not None and getattr(hybrid, "phase_steps", None) and not b3:
            # catalytic Steps 1/2/5 beside the hybrid: the steps win their slots, B2 owns the rest (one division)
            view_full["primitive"] = json.loads(json.dumps(
                steps_compose.project_primitive_hybrid(P, full, hybrid, full_primitive, keep_rs=keep)))
        elif b3:
            view_full["primitive"] = json.loads(json.dumps(
                fb3.project_hybrid(P, full, hybrid, dict(full_primitive), keep_rs=keep) if hybrid is not None else
                fb3.project_reference(P, full, dict(full_primitive), design=design, measured=measured, keep_rs=keep)))
        else:
            view_full["primitive"] = json.loads(json.dumps(
                fbp.project_hybrid(P, full, hybrid, full_primitive, keep_rs=keep) if hybrid is not None else
                steps_compose.project_primitive(P, full, full_primitive, design=design, measured=measured, keep_rs=keep)))
        # freeing:C3 freeing:H6 end
        if fallback:
            # As without the primitive: beside the semiclassical readout, or beside the coherent HRS-PP-hybrid (B2's
            # hybrid projection holds the exponent IQFT's rotations it does not kick), at DESIGN_DELTA only.
            if delta_key != DESIGN_DELTA or not (measured or (hybrid is not None and hybrid.readout == "coherent")):
                raise ValueError(f"a synthesis-method design is priced beside the semiclassical readout or the coherent "
                                 f"HRS-PP-hybrid at delta {DESIGN_DELTA} only, not {delta_key}")
            from .steps_compose import expected_with       # freeing:H7 (full_leaf_overlay.expected_with when no step is composed)
            if b3:
                expected_with = fb3.expected_with
            expected, synthesis = expected_with(P, full, view_full, fallback)
            view_full["expected"] = json.loads(json.dumps(expected))
            view_full["synthesis"] = json.loads(json.dumps(synthesis))
    elif fallback:
        # Beside the semiclassical readout, or beside the coherent HRS-PP-hybrid (whose base census holds the
        # exponent IQFT); the coherent reference run offers no method.
        if delta_key != DESIGN_DELTA or not (measured or (hybrid is not None and hybrid.readout == "coherent")):
            raise ValueError(f"a rotation-fallback design is priced beside the semiclassical readout or the "
                             f"coherent HRS-PP-hybrid at delta {DESIGN_DELTA} only, not {delta_key}")
        from .steps_compose import priced_of       # freeing:E3 (fallback_overlay.priced_of for every run it prices)
        # freeing:C4 begin
        if aqft is not None:
            from .aqft_expected import priced_of
        # freeing:C4 end
        expected, synthesis = priced_of(P, full, view_full, fallback)
        view_full["expected"] = json.loads(json.dumps(expected))
        view_full["synthesis"] = json.loads(json.dumps(synthesis))
        # freeing:E2 begin
        from .synthesis_note import annotate as _note
        view_full["synthesis"] = _note(view_full["synthesis"], view_full.get("hybrid") or view_full.get("readoutQft")
                                       or view_full.get("readout"))
        # freeing:E2 end
