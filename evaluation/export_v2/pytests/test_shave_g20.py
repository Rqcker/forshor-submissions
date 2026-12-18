"""Lane G's G20 printer (lanes/lean/HANDOVER_G20.md): `lanes/G/print20/*.out`, the unedited one-line outputs of
`Shor.MenuPilot.run` on DL19 + G20 + K2 / Q overlays (SHA256SUMS), through the real route (`shave_document`; the tree's
`shave_tree_priced`). Predictions locked first (build_scope/m6/g20/PREDICTIONS.md).

- G20 cites the kick-form boards' peaks (`Shor.AF.*_kick_peak`) beside their bridges (`KickBoardQ.*_printed`). They are
  PILOT coverage: printed over overlays, not in the pin (DL20 a04a5f3d6 ships the peaks and the policy bridges, not the tree
  bridges). The price binds them as derived, recording the citation (`kickPeakPilot`), until the theorem is promoted;
  cited off its configuration (board, comparator, readout, scope map, bridge, reading) the print is refused.
- #24 on the kick-form hybrid: G20 prints a numeric Q and census for the routes, and they are NOT this route's: PH-Y's
  census, PH-ext / TH-ext's Q (no B-ext rows / multiplier window), TH-pp's Q (no B-pp window). Refused as printed
  (printed != priced; reported to lane G)."""
import gzip
import hashlib
import json
from pathlib import Path

import pytest

DATA = Path(__file__).resolve().parent / "data" / "shave" / "g20"


def _raw(cell):
    return gzip.decompress((DATA / f"{cell}.json.gz").read_bytes())


def _doc(cell):
    return json.loads(_raw(cell))


def test_the_fixtures_are_lane_g_s_unedited_prints():
    sums = dict(reversed(line.split()) for line in (DATA / "SHA256SUMS").read_text().splitlines() if line.strip())
    for name, h in sums.items():
        assert hashlib.sha256(_raw(name[:-4])).hexdigest() == h, name


#: cell: (Q, status, certificate, the pilot citation or None)
TREE = {"T-4": (12980, "lean-certified", "Shor.AF.j5_tree_coherent_kick", "Shor.AF.j5_tree_coherent_kick_peak"),
        "T-17u": (8587, "lean-certified", "Shor.AF.tree_hybrid_coherent_kick", "Shor.AF.tree_hybrid_coherent_kick_peak"),
        "T-17b": (8587, "lean-certified", "Shor.AF.tree_hybrid_coherent_kick", "Shor.AF.tree_hybrid_coherent_kick_peak"),
        "T-17c": (8591, "lean-certified", "Shor.AF.tree_hybrid_coherent_kick", "Shor.AF.tree_hybrid_coherent_kick_peak"),
        "T-17s": (4486, "derived", "Shor.AF.tree_hybrid_measured_kick", None),
        "T-17f": (4493, "derived", "Shor.AF.tree_hybrid_measured_kick", None),
        "TQ-band": (4488, "derived", "derived", None)}


def _tree(doc):
    from tree_route import verify
    leaf = doc.get("submitted_phase_leaf")
    p, rec = verify.shave_tree_priced(doc, "full", {"form": leaf["form"]} if leaf else None)
    pr = rec["prices"]["1e-2"]
    return p, pr


@pytest.mark.slow
@pytest.mark.parametrize("cell", sorted(TREE))
def test_a_g20_tree_print_binds_at_the_verifier_pin(cell):
    q, status, cert, pilot = TREE[cell]
    doc = _doc(cell)
    assert doc["full_board"]["qubit_label"]["theorem"] == (pilot or "none (derived)")
    p, pr = _tree(doc)
    assert (pr["qubits"], pr["qubitsStatus"], p.ir_agreement["certificate"]) == (q, status, cert)


@pytest.mark.slow
def test_a_pilot_citation_binds_only_on_its_configuration_and_reads_certified_once_promoted(monkeypatch):
    import copy
    from export_v2 import shave_provider
    from tree_route import verify
    doc = _doc("T-4")
    # the bridge dropped from the printed status: refused
    bad = copy.deepcopy(doc)
    lab = bad["full_board"]["qubit_label"]
    lab["lean_qubits_status"] = lab["lean_qubits_status"].replace("Shor.AF.KickBoardQ.j5TreeCoh_printed", "(no bridge)")
    with pytest.raises(verify.Stop):
        _tree(bad)
    # another board's peak (the policy J5's) on this tree print: refused
    bad = copy.deepcopy(doc)
    bad["full_board"]["qubit_label"]["theorem"] = "Shor.AF.j5_coherent_kick_peak"
    with pytest.raises(verify.Stop):
        _tree(bad)
    # an upper-bound reading of an exact entry: refused
    bad = copy.deepcopy(doc)
    lab = bad["full_board"]["qubit_label"]
    lab["lean_qubits_status"] = "Lean-certified upper bound: " + lab["lean_qubits_status"]
    with pytest.raises(verify.Stop):
        _tree(bad)
    _p, pr = _tree(doc)
    assert (pr["qubits"], pr["qubitsStatus"]) == (12980, "lean-certified")
    # A theorem without its printing bridge is not enough.
    monkeypatch.setattr(shave_provider, "pinned_theorems", lambda: frozenset({"Shor.AF.j5_tree_coherent_kick_peak"}))
    assert _tree(doc)[1]["qubitsStatus"] == "derived"


def test_the_partial_tree_cells_are_staged_with_their_exact_scope_maps_and_readings():
    from export_v2 import shave_ir as I
    lab = lambda thm, status, q: {"theorem": thm, "lean_qubits": q, "lean_qubits_status": status}
    s17 = {"step1": {"form": "b2r", "mstar": 13}}
    f17 = {"qftComparator": {"form": "b2r", "mstar": "auto"}}
    kw = dict(tree=True, comparator="hybrid", readout="semiclassical",
              lowerer="Shor.IR.HRSHybrid.ShaveKick.afTreeMeasuredHybridK / afTreeCoherentHybridK")
    # T-17s: Q = 4,486 exact (hyb_T17s_peak); T-17f: Q <= 4,493 only (hyb_T17f_peak's upper bound)
    ok_s = I.kick_peak_pilot(lab("Shor.AF.SF17p.hyb_T17s_peak", "Lean-certified: =", 4486), scopes=s17, q=4486,
                             params={"W": 44, "g": 3}, **kw)
    ok_f = I.kick_peak_pilot(lab("Shor.AF.SF17p.hyb_T17f_peak", "Lean-certified upper bound: Q <= 4,493", 4493),
                             scopes=f17, q=4493, params={"W": 48, "g": 4}, **kw)
    assert all(x["matches"] and x["kindMatches"] and x["qMatches"] and x["promoted"] for x in (ok_s, ok_f))
    assert ok_s["exact"] and not ok_f["exact"] and ok_f["kind"] == "upper"
    for params in ({"W": 44, "g": 4}, {"W": 45, "g": 3}, None):
        assert not I.kick_peak_pilot(lab(ok_s["theorem"], "Lean-certified: =", 4486), scopes=s17, q=4486,
                                     params=params, **kw)["matches"]
    # the swapped maps, the other reading, another Q: not matched
    assert not I.kick_peak_pilot(lab("Shor.AF.SF17p.hyb_T17s_peak", "Lean-certified: =", 4486), scopes=f17, **kw)["matches"]
    assert not I.kick_peak_pilot(lab("Shor.AF.SF17p.hyb_T17f_peak", "Lean-certified: =", 4493), scopes=f17, **kw)["kindMatches"]
    assert not I.kick_peak_pilot(lab("Shor.AF.SF17p.hyb_T17s_peak", "Lean-certified: =", 4487), scopes=s17, q=4486, **kw)["qMatches"]
    assert not I.kick_peak_pilot(lab("Shor.AF.SF17p.hyb_T17s_peak", "Lean-certified: =", 4486), scopes=s17,
                                 tree=False, comparator="hybrid", readout="semiclassical")["matches"]


def test_ranking_cannot_read_a_pinned_upper_bound_as_an_equality():
    from export_v2 import mapping
    block = {"board": "full", "schema": "forshor.shave-kick-price/v1", "rankedTKind": "deterministic",
             "rankedT": 1, "tDeterministic": 1, "qubits": 4493, "qubitsStatus": "lean-certified-upper-bound",
             "printed": {"verified": True, "printsQ": True}, "certificate": {"peak": "Shor.AF.SF17p.hyb_T17f_peak"}}
    assert mapping.check_af_kick_block(block)["qubits"] == 4493
    for bad in ({"qubitsStatus": "lean-certified"}, {"board": "pp"}, {"printed": {"verified": True}},
                {"certificate": {"peak": "Shor.AF.SF17p.hyb_T17s_peak"}}):
        with pytest.raises(ValueError, match="pinned Q theorem"):
            mapping.check_af_kick_block({**block, **bad})


@pytest.mark.slow
@pytest.mark.parametrize("cell, why", [("PH-Y", "census.sites"), ("PH-ext", "'Q': (4493, 10313)"),
                                       ("TH-ext", "'Q': (4493, 10313)"), ("TH-pp", "'Q': (4493, 4494)")])
def test_g20_s_route_figures_are_not_this_route_s_and_are_refused_as_printed(cell, why):
    import copy
    import intake_v2
    from export_v2 import engine, fallback_overlay, phase_leaf, pricing, request
    from tree_route import verify
    doc = _doc(cell)
    # COMPAT #24 (ForShor@183ae1ce `KickDoc.attestRoute`): every cell here is a B route, which is declaration-only and
    # derived, so the print's route-A kick certificate is refused first (R:shave-full-circuit), before the figure check
    compat24 = "R:shave-full-circuit"
    if "full_board" in doc:
        with pytest.raises(verify.Stop) as e:
            _tree(doc)
        assert compat24 in str(e.value.args[-1]) and "certified by 'derived'" in str(e.value.args[-1])
        return
    eng = engine.load()
    p = intake_v2.shave_document(eng, copy.deepcopy(doc), "pp")
    intake_v2.bind_shave_hybrid_options(p, doc, None)
    intake_v2.bind_shave_route(p, doc, None)
    base, _m = fallback_overlay.split_rotations(doc["submitted_full_run"])
    kw = {"measured": True, "hybrid": True, "design": request._shave_design_of(base)}
    if doc.get("submitted_phase_leaf"):
        kw["leaf"] = phase_leaf.parse_leaf(doc)
    with pytest.raises(ValueError, match=compat24) as e:
        pricing.price_views(p, "x", "1e-2", ["full"], **kw)
    assert "certified by 'derived'" in str(e.value)


@pytest.mark.slow
def test_pq_band_now_prints_derived_and_binds_as_printed():
    import copy
    import intake_v2
    from export_v2 import engine, fallback_overlay, mapping, pricing, request
    eng = engine.load()
    doc = _doc("PQ-band")
    p = intake_v2.shave_document(eng, copy.deepcopy(doc), "pp")
    base, _m = fallback_overlay.split_rotations(doc["submitted_full_run"])
    v = pricing.price_views(p, "x", "1e-2", ["full"], measured=True, design=request._shave_design_of(base))["full"]
    row = mapping.ranked_price_of(p.panel(v, board="full", epoch="e", row_id="r" * 44, delta="1e-2", verification={})["fullRun"])
    assert (row["qubits"], v["shave"]["qubitsStatus"], v["shave"]["certificate"]) == (4488, "derived", "derived")


def test_the_workband_comparator_cut_peak_is_an_upper_bound_on_its_exact_coverage_only():
    # D1tree WorkBand.md: cut_comparator_peak_le (policy) / tree_cut_comparator_peak_le (tree): the comparator-only cut
    # hybrid at the effective record, upper bound only, beside the cut lowerer; never the plain variant, never an equality
    from export_v2 import shave_ir as I
    low = "Shor.IR.HRSHybrid.ShaveKick.afCutMeasuredHybridLK"
    cmp_ = {"qftComparator": {"form": "b2r", "mstar": "auto"}}
    for tree, thm in ((False, "Shor.AF.SF17h.cut_comparator_peak_le"), (True, "Shor.AF.SF17h.tree_cut_comparator_peak_le")):
        lab = {"theorem": thm, "lean_qubits": 4493, "lean_qubits_status": "Lean-certified upper bound: Q <= 4,493"}
        lab["lean_qubits_status"] += " " + I.KICK_PEAK_STAGED[thm]["bridge"]
        args = "P t (ofTreeShaved P t)" if tree else "P .bands (ofPolicyShaved P)"
        kw = dict(tree=tree, comparator="hybrid", readout="semiclassical", scopes=cmp_, q=4493, variant="cut",
                  lowerer=f"{low} ({args} sigma p a flag)")
        ok = I.kick_peak_pilot(lab, **kw)
        assert ok["matches"] and ok["kindMatches"] and ok["qMatches"] and ok["promoted"] and ok["bridged"] and not ok["exact"]
        for bad in ({"variant": "plain"}, {"variant": "flag"}, {"lowerer": "Shor.IR.HRSHybrid.ShaveKick.afMeasuredHybridK"},
                    {"tree": not tree}, {"scopes": {"step1": {"form": "b2r", "mstar": 13}}}, {"readout": "coherent"}):
            assert not I.kick_peak_pilot(lab, **{**kw, **bad})["matches"], bad
        eq = {**lab, "lean_qubits_status": "Lean-certified: Q = 4,493"}           # an equality reading: refused
        assert not I.kick_peak_pilot(eq, **kw)["kindMatches"]
