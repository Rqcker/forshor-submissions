"""Nonstacked family bands and rotation methods on a kicked, cut HRS hybrid."""
from collections import Counter
from dataclasses import replace
from fractions import Fraction
from types import SimpleNamespace

from . import fallback_overlay as fo, hybrid_census as hc, hybrid_compose, qft_overlay, shave_qft_band as band


def selection(document):
    """The compiled family/step choices and method overrides, using the grow hybrid splitters."""
    from . import request
    run = document.get("submitted_full_run")
    stripped, methods = split_run(run, document.get("submitted_readout") == "coherent")
    return request._shave_design_of(stripped) or {}, methods


def split_run(run, coherent):
    from . import coherent_synthesis
    split = coherent_synthesis.split_rotations if coherent else hybrid_compose.split_rotations
    stripped, methods = split(run, hybrid=True)
    # A printed RS step, even alone, overrides a kick leaf. The generic method split drops an all-RS map.
    body = run.get("design") if isinstance(run, dict) else None
    if isinstance(body, dict):
        for step, value in (body.get("phase_product") or {}).items():
            if value == {"backend": fo.DEFAULT}:
                methods[step] = fo.DEFAULT
    return stripped, methods


def original_work_cuts(document, effective):
    """Check the WorkBand bridge on the original selection, before treating t1/t5 as synthetic slots."""
    fb = document.get("full_board", document)
    record = document.get("qft_band", fb.get("qft_band"))
    if record is None:
        return None
    design, methods = selection(document)
    work = design.get("work") or {}
    if work.get("target") != "approximate" or work.get("backend") != "ross_selinger":
        return None
    if not isinstance(record, dict) or record.get("effective_cuts") != effective:
        raise ValueError("R:shave-ir: the work band must name the effective cut circuit")
    declared = record.get("declared_cuts")
    printed = document.get(hc.APPROX_CT_KEY)
    # A plain policy print emits the effective record. The outer tree and kick selections
    # retain the original declaration. Do not count the generated t1/t5 as user cuts.
    if printed != declared and not ("full_board" not in document and printed == effective):
        raise ValueError("R:shave-ir: the work band's declared cuts disagree with the selection")
    original = hc.Cutoffs.from_json(declared) if declared is not None else hc.Cutoffs()
    if original.t1 or original.t5 or "work" in (document.get("submitted_aqft_driver") or {}):
        raise ValueError("R:cmp-approx-stacked: the original work slots must both be free")
    kick = document.get("shave_kick_full_board")
    if (document.get("submitted_readout") != "semiclassical" or document.get("submitted_aqft_driver")
            or document.get(hc.SCALED_ROUTE_KEY, "A") != "A" or methods not in ({}, {"global": "direct"})
            or (not kick and set(design) != {"work"})
            or (kick and (set(design) != {"work", "comparator"}
                          or design["comparator"] != {"backend": "catalytic", "target": "exact"}
                          or kick.get("forms") != {"qftComparator": "b2r"}))):
        raise ValueError("R:shave-design: unsupported folded work-band configuration")
    resolved = hc.Cutoffs.from_json(effective)
    if not resolved.t1 or resolved.t1[0] != "truncated" or resolved != replace(original, t1=resolved.t1, t5=resolved.t1):
        raise ValueError("R:shave-ir: effective slots must add exactly the two work cuts")
    return original


def work_charge(pp, total, rounds, width):
    """The effective ledger already contains both work calls. Reserve only the remaining ceiling slack."""
    from . import comparator_overlay as co
    record = pp.cut_band_record
    work = pp.cut_selection[0]["work"]
    limit = qft_overlay.allowance_of("work", work["max_error"])
    cut = pp.hybrid_cuts.t1[1]
    bound = 2 * rounds * co.ct_bound(width, cut)
    claimed = total - bound + limit
    try:
        row, = record["families"]
        charge = record["charge"]
        if (row["family"] != "work" or row["max_error"] != work["max_error"] or row["cut"] != cut
                or row["sites"] != [{"w": width, "calls": 2 * rounds}] or cut < 1 or bound > limit
                or (cut > 1 and 2 * rounds * co.ct_bound(width, cut - 1) <= limit)
                or Fraction(row["bound"]) != bound or Fraction(charge["declared_ledger"]) != total - bound
                or Fraction(charge["effective_ledger"]) != total or Fraction(charge["claimed"]) != claimed):
            raise ValueError("R:shave-ir: the hybrid work band does not match its cutoff or single charge")
    except (TypeError, KeyError, ZeroDivisionError) as error:
        raise ValueError("R:shave-ir: malformed hybrid work-band ledger") from error
    return claimed


def resolve(pp, design, methods, measured):
    """Validate the design against *effective* cut slots, before selecting a kick width."""
    from .shave_kick_scoped import FAMILY_SCOPE, STEP_SCOPES
    design, methods = design or {}, methods or {}
    if not isinstance(methods, dict):
        raise ValueError("synthesis methods must be a scope map")
    for site, method in methods.items():
        if site not in (*fo.HYBRID_FAMILIES, *STEP_SCOPES, "exponent", "global") or method not in fo.METHODS:
            raise ValueError(f"unknown hybrid synthesis choice {site!r}: {method!r}")
        if site == "exponent" and measured:
            raise ValueError("R:fallback-exponent: the measured run has no exponent transform")
        if (design.get(site) or {}).get("backend") == "catalytic" and method != fo.DEFAULT:
            raise ValueError(f"R:fallback-catalytic: {site} is already catalytic")
    if (design.get("step4") or {}).get("backend") == "catalytic":
        raise ValueError("R:cmp-catalytic-step: the hybrid takes a Step 4 method only")
    if not measured and any((design.get(s) or {}).get("backend") == "catalytic" for s in STEP_SCOPES):
        raise ValueError("R:semiclassical: catalytic hybrid steps need the measured readout")
    families = {k: v for k, v in design.items() if k in FAMILY_SCOPE}
    if measured and "exponent" in families:
        raise ValueError("R:exponent-measured: the measured run has no exponent transform")
    driver = getattr(pp, "cut_driver_roles", ())
    if any((families.get(f) or {}).get("backend") == "catalytic" for f in driver):
        raise ValueError("R:aqft-stacked: the driver already builds this family")
    widths = dict(pp.fa.core(pp.fa.HERO_N).widths)
    rounds = widths["xW"]
    original = getattr(pp, "original_work_cuts", None)
    rows = hc.grouped(hc.expected_sites(widths["yW"], widths["workW"], balanced=False,
                                        cutoffs=original or pp.hybrid_cuts, step3=pp.hybrid_step3))
    # check_design only reads the slot rows. Passing the grow pool layout here would replace the AF census.
    admitted = hybrid_compose.check_design(families, "measured" if measured else "coherent",
                                           SimpleNamespace(rows=rows), getattr(pp, "scaled_route", "A"))
    bands = {}
    for family, (backend, target, ceiling) in admitted["plan"].items():
        if target != "approximate":
            continue
        # By slot, not width: data shares d+1 with the comparator and work shares w with LowM.
        # family_rows('comparator') excludes the exact scaled member, even on route A.
        calls = Counter()
        if family == "exponent":
            calls[rounds] = 1
        else:
            for row in hc.family_rows(rows, family):
                calls[row["xw"]] += rounds * row["perRound"]
        allowance = qft_overlay.allowance_of(family, ceiling)
        cut = band.family_cut(calls, allowance)
        error = sum(band.family_error(w, n, cut) for w, n in calls.items())
        bands[family] = {"backend": backend, "cut": cut, "maxError": ceiling, "allowance": str(allowance),
                         "bound": str(error), "sites": [{"width": w, "calls": n} for w, n in sorted(calls.items())]}
    printed = getattr(pp, "cut_band_record", None)
    if printed is not None:
        check_bands(printed, bands)
    if original:
        from . import comparator_overlay as co
        # work_ledger uses the Lean 44/7 bound, not the consumer's 2*PI_UP proxy. The two
        # selectors must agree before we can use the printed effective record.
        work = bands["work"]
        c, w = work["cut"], widths["workW"]
        bound = 2 * rounds * co.ct_bound(w, c)
        ceiling = Fraction(work["allowance"])
        if (pp.hybrid_cuts.t1 != ("truncated", c) or bound > ceiling
                or (c > 1 and 2 * rounds * co.ct_bound(w, c - 1) <= ceiling)):
            raise ValueError("R:shave-ir: effective work cut is not the least fitting Lean cutoff")
        work["includedInCutLedger"] = str(bound)
    return {"bands": bands, "methods": methods}


def check_bands(record, bands):
    """Hold numeric family records, when printed, to the widths and calls the kick census consumed."""
    want = {name: (b["cut"], b["maxError"], sorted((s["width"], s["calls"]) for s in b["sites"]))
            for name, b in bands.items() if b["backend"] == "ross_selinger"}
    try:
        rows = record["families"]
        got = {r["family"]: (r["cut"], r["max_error"], sorted((s["w"], s["calls"]) for s in r["sites"])) for r in rows}
    except (KeyError, TypeError) as error:
        raise ValueError("R:shave-ir: malformed hybrid band record") from error
    if len(got) != len(rows) or got != want:
        raise ValueError("R:shave-ir: printed hybrid bands disagree with the priced transforms")


def synthesize(view, kick, methods):
    """Re-rate only rotations left after kicking, plus global preparation, at the one division's tolerances."""
    from . import coherent_synthesis, expected_t
    counts = kick["rotationCounts"]
    sites = {s: {"method": method, "rotations": counts.get(s, 0)} for s, method in methods.items() if s != fo.GLOBAL}
    named = sum(site["rotations"] for site in sites.values())
    if methods.get(fo.GLOBAL, fo.DEFAULT) != fo.DEFAULT:
        sites[fo.REST] = {"method": methods[fo.GLOBAL], "rotations": kick["rsRotations"] - named}
    if not any(s["method"] != fo.DEFAULT and s["rotations"] for s in sites.values()) and fo.REST not in sites:
        # A leaf kick can leave no rotation at an explicitly named site. There is no expected term.
        return
    base = {"T": kick["T"], "qubits": kick["qubits"], "rotations": kick["rsRotations"], "eps": kick["eps"],
            "tPerRotation": kick["rsRate"], "budget": {"synthesisBudget": kick["budget"]["synthesisBudget"]},
            "catalyst": {"prepRotations": kick["params"]["W"] - 3, "prepBudget": kick["budget"]["prep"],
                         "prepT": kick["params"]["prepT"]}}
    detail = fo.project(base, sites, route=fo.HYBRID_ROUTES[view["full"]["hybrid"]["mode"]])
    terms = coherent_synthesis.terms(detail)
    # Carries are closed in synthesis windows. The plain exponent IQFT alone also has two extension bits.
    channel = detail["measuredAncillaQubits"]
    exponent = sites.get("exponent", sites.get(fo.REST, {}))
    exponent_channel = counts.get("exponent", 0) and exponent.get("method") in fo.CHANNELS
    extra = max(0, (3 if exponent_channel else channel) - max(kick["windows"].values()))
    for term in terms:
        term["qubits"] *= extra
    expected = expected_t.compose(base, terms)
    synthesis = fo.synthesis_of(detail, methods)
    synthesis["qubitsExtraUnproved"] = extra
    view["full"].update(expected=expected, synthesis=synthesis)
    view["shave"].update(tKind="expected", tStrict=expected["T"] + kick["sites"], rotationMethods=methods,
                         qubits=expected["qubits"], qubitsStrict=expected["qubits"] + 1)
