"""The ancilla-free (shaved) PhaseProduct provider (`export_v2/shave_provider.py`, `shave_law.py`, `shave_view.py`).

Pins, at n = 2048 and delta = 1e-2, for the AF-tuned reference `AfPp2048` (campaign MT draft: Toom-4 >= 1025, Toom-3 >= 74,
Karatsuba >= 44) and ForShor's `RefPp2048` (`policies/ref_pp_2048.json`):

  * the primitive counts equal lane A's oracle law (`build_scope/oracle/costlaw.py`, which equals the emitted gates on every
    oracle case) and the merged currency's LIN rule (`build_scope/tables/afcost.py`); the numbers below were produced by
    `build_scope/m6/law_crosscheck.py`, which also holds the port equal to both on 240 configurations;
  * Q, T, R and the one global eps = 0.5 delta / R on the PhaseProduct board, and the same on the full order-finding board:
    ForShor's J5 circuit (`ReferenceAF.circuitOf`, 12,893 coherent / 8,799 semiclassical, owner ruling 2026-12-10), the
    balanced drop-in for reference only (13,191 / 9,097), and the AF HRS-PP-hybrid (4,399 Ross-Selinger, 4,400 mixed
    fallback);
  * the grow-mode `BandProvider` is untouched (`of(P)` and `of(P, "grow")` are today's provider, byte for byte);
  * every refusal by its `R:shave-*` id, the canonicalised options, and the identity keys.
"""
from __future__ import annotations

import json
import math
import sys
from pathlib import Path

import pytest

EVALUATION = Path(__file__).resolve().parents[2]
for _p in (EVALUATION, EVALUATION.parent):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

from export_v2 import shave_law  # noqa: E402

DATA = Path(__file__).resolve().parent / "data" / "shave"
AF_PP = json.loads((DATA / "af_pp_2048.policy.json").read_text())
REF_PP = json.loads((EVALUATION.parent / "policies" / "ref_pp_2048.json").read_text())
DELTA = 1e-2
N = 2048
#: The operational pin before the local lift (no `SHAVE_PINS` entry); every label assertion of this module is stated
#: there (`_at_the_former_pin`); `test_live_pin_*` states the live pin's.
FORMER_PIN = "ef6ae76d97062a3e91202e2aa4d1173ac68892d0"


@pytest.fixture(autouse=True)
def _at_the_former_pin(monkeypatch, request):
    if request.node.name.startswith("test_live_pin_"):
        return
    import scripts.ci.policy_source as ps
    monkeypatch.setattr(ps, "pinned_forshor_ref", lambda: FORMER_PIN)

#: `build_scope/m6/law_crosscheck.py` (costlaw.py + afcost.py), the construction ForShor lowers (`ofPolicyShaved`, `AF.nodeOps`:
#: S children, ccp, internal borrow, U-4 OFF).
LAW = {
    "AfPp2048": {"TOF": 246296, "CNOT": 494360, "CP": 865403, "CCP": 0, "LIN": 147504, "NL": 525,
                 "lean": (985184, 2596209, 246296), "merged": (985184, 1012907, 246296)},
    "RefPp2048": {"TOF": 234628, "CNOT": 471196, "CP": 1446471, "CCP": 0, "LIN": 172194, "NL": 891,
                  "lean": (938512, 4339413, 234628), "merged": (938512, 1618665, 234628)},
}
#: The same with U-4 on (`shave_law.U4`, priced only on request): `build_scope/tables/out/final.json`'s AfPp2048 row.
LAW_U4 = {"AfPp2048": {"TOF": 246296, "CNOT": 494360, "CP": 750766, "CCP": 0, "LIN": 119949, "NL": 525}}
#: The same circuit's T in the two currencies (Ross-Selinger at the board's rate); AfPp2048's are `final.json`'s U-4-off row
#: (lean RS 234350313.97241014, merged RS 87802783.97878423).
T_PP = {"AfPp2048": {"lean": 234350313.97241014, "merged": 87802783.97878423},
        "RefPp2048": {"lean": 400883736.74643195, "merged": 143042657.80774885}}
#: The ancilla-free PhaseTripleProduct at 2048^3, slices lowered by AfPp2048 (`shave_provider.PTP_SLICE_POLICY`), U-4 off:
#: `law_crosscheck.py` (both equal to costlaw.ptp).
LAW_PTP = {"AfPtp2048": {"TOF": 30319548, "CNOT": 64378518, "CP": 15817483, "CCP": 105524404, "NL": 229231,
                         "lean": (965473424, 575074469, 241368356), "T": 66434720789.40038,
                         "ladder": "2048:3 -> 684:3 -> 229:3 -> 77:2 -> 39:2 -> 20:2 -> 10:leaf"},
           "RefPtp2048": {"TOF": 54802620, "CNOT": 113561956, "CP": 76442268, "CCP": 331668020, "NL": 78688,
                          "lean": (2872554640, 1887666904, 718138660), "T": 227727237614.25815,
                          "ladder": "2048:6 -> 343:2 -> 172:2 -> 86:2 -> 43:leaf"}}
AF_PTP = json.loads((DATA / "af_ptp_2048.policy.json").read_text())
REF_PTP = json.loads((EVALUATION.parent / "policies" / "ref_ptp_2048.json").read_text())
PTP_POLICIES = {"AfPtp2048": AF_PTP, "RefPtp2048": REF_PTP}
POLICIES = {"AfPp2048": AF_PP, "RefPp2048": REF_PP}


# ------------------------------------------------------------------------------------------------ the law (no engine)

@pytest.mark.parametrize("name", sorted(LAW))
def test_the_law_equals_the_oracle_law_at_2048(name):
    bands = shave_law.bands_of(POLICIES[name])
    c = shave_law.call_child(N, N, True, True, bands, shave_law.SHIPPED, False)
    assert {k: c.get(k, 0) for k in shave_law.KEYS} == {k: LAW[name][k] for k in shave_law.KEYS}
    for cur in shave_law.CURRENCIES:
        assert shave_law.base_and_rotations(c, cur) == LAW[name][cur]


def test_the_u4_construction_is_priced_on_request_only():
    c = shave_law.call_child(N, N, True, True, shave_law.bands_of(AF_PP), shave_law.U4, False)
    assert {k: c.get(k, 0) for k in shave_law.KEYS} == LAW_U4["AfPp2048"]
    assert shave_law.SHIPPED.merge is False and shave_law.U4.merge is True


@pytest.mark.parametrize("name", sorted(LAW_PTP))
def test_the_ptp_law_equals_the_oracle_law_at_2048(name):
    c = shave_law.ptp(N, N, N, True, True, True, shave_law.ptp_bands_of(PTP_POLICIES[name]),
                      shave_law.bands_of({"mode": "PhaseProduct", "bands": [
                          {"threshold": 1025, "k": 4, "point_order": ["0", "inf", "1", "-1", "2", "1/2", "-1/2"]},
                          {"threshold": 74, "k": 3, "point_order": ["0", "inf", "1", "-1", "1/2"]},
                          {"threshold": 44, "k": 2, "point_order": ["0", "inf", "1"]}]}), shave_law.SHIPPED)
    assert {k: c.get(k, 0) for k in ("TOF", "CNOT", "CP", "CCP", "NL")} == {k: LAW_PTP[name][k] for k in ("TOF", "CNOT", "CP", "CCP", "NL")}
    assert shave_law.base_and_rotations(c, "lean") == LAW_PTP[name]["lean"]


def test_a_leaf_that_is_not_narrower_than_its_node_is_the_leaf():
    # ForShor's `AF.Rec.callChildCost` / `AF.opPlan` fallback: never a recursion at the node's own width.
    bands = shave_law.bands_of(AF_PP)
    leaf = shave_law.leaf(5, 7, False, "ccp")
    assert shave_law.call_child(5, 7, True, True, bands, shave_law.SHIPPED, False, bound=7) == leaf
    assert shave_law.call_child(5, 7, False, True, bands, shave_law.SHIPPED, False, bound=7) == \
        shave_law.taps(1, 7, False, "ccp") + leaf


def test_the_lean_resources_are_forshors_tap_cost():
    # AF.Rec.tapCost: CPhase = 2 CNOT + 3 rz; CCPhase = 2 CNOT + 2 Toffoli + 5 rz.
    assert shave_law.resources({"CP": 1}) == {"h": 0, "x": 0, "cnot": 2, "toffoli": 0, "rz": 3}
    assert shave_law.resources({"CCP": 1, "TOF": 1, "CNOT": 1}) == {"h": 0, "x": 0, "cnot": 3, "toffoli": 3, "rz": 5}


def test_the_lean_currency_is_the_literal_lowgate_expansion():
    # CPhase = 3 Phase + 2 CNOT, CCPhase = 2 Toffoli + 5 Phase (`ir_v1`'s expansion): what the IR agreement will compare.
    assert shave_law.base_and_rotations({"CP": 7, "CCP": 2, "TOF": 3}, "lean") == (4 * (3 + 4), 3 * 7 + 5 * 2, 7)
    assert shave_law.base_and_rotations({"CP": 7, "CCP": 2, "TOF": 3, "LIN": 5}, "merged") == (28, 7 + 2 + 5, 7)
    with pytest.raises(ValueError):
        shave_law.base_and_rotations({}, "board")


def test_the_af_ladder_is_the_one_the_tables_report_records():
    # TABLES_REPORT §3.3: 2048 Toom-4; 512 and 511 Toom-3; 172..169 Toom-3; 58..55 Karatsuba; 29..26 leaf.
    bands = shave_law.bands_of(AF_PP)
    level, seen = {(N, N, True, True)}, []
    while level:
        widths, nxt = set(), set()
        for call in level:
            ch = shave_law.children(*call, bands, shave_law.SHIPPED)
            widths.add((max(call[:2]), ch[0] if ch else None))
            for cx, cz, _sx, _sz in (ch[2] if ch else ()):
                if cx and cz:
                    nxt.add((cx, cz, True, True))
        seen.append(sorted(widths))
        level = nxt
    tops = [(max(w for w, _ in d), min(w for w, _ in d), {k for _, k in d}) for d in seen]
    assert tops[0] == (2048, 2048, {4})
    assert tops[1][0] == 512 and tops[1][2] == {3}
    assert tops[2][0] == 172 and tops[2][2] == {3}
    assert tops[3][0] == 58 and tops[3][2] == {2}
    assert tops[4][0] == 29 and tops[4][2] == {None} and tops[4][1] >= 26


def test_the_canonical_digest_is_a_function_of_the_points_alone():
    bands = shave_law.bands_of(AF_PP)
    reordered_ops = json.loads(json.dumps(AF_PP))
    for b in reordered_ops["bands"]:
        b["operations"] = list(reversed(b["operations"]))
    assert shave_law.canonical_digest(shave_law.bands_of(reordered_ops)) == shave_law.canonical_digest(bands)
    moved = json.loads(json.dumps(AF_PP))
    moved["bands"][0]["threshold"] = 1024
    assert shave_law.canonical_digest(shave_law.bands_of(moved)) != shave_law.canonical_digest(bands)
    assert len(shave_law.canonical_digest(bands)) == 64


def test_a_point_and_a_table_parse_as_forshor_defines_them():
    assert [shave_law.parse_point(p) for p in ("0", "-2", "inf", "1/2", "-1/4")] == [
        ("int", 0), ("int", -2), ("frac", 0), ("frac", 2), ("frac", -4)]
    assert shave_law.row(("frac", 2), 3) == (4, 2, 1) and shave_law.row(("int", -2), 3) == (1, -2, 4)
    with pytest.raises(ValueError):
        shave_law.parse_point("2/3")
    assert shave_law.shaveable_table(2, [("int", 0), ("frac", 0), ("int", 1)]) is None
    assert "points" in shave_law.shaveable_table(2, [("int", 0), ("int", 1)])


# ------------------------------------------------------------------------------------------------ the provider (engine)

@pytest.fixture(scope="module")
def eng():
    from export_v2 import engine
    return engine.load()


@pytest.fixture(scope="module")
def providers(eng):
    from export_v2 import pp_provider
    return {name: pp_provider.of(eng.tables.Policy.from_json(doc), "shave") for name, doc in POLICIES.items()}


@pytest.mark.parametrize("name", sorted(LAW))
def test_pp_board_q_t_r_eps(providers, eng, name):
    pp = providers[name]
    sc = eng.fullalg.sc
    r = pp.price_pp(N, DELTA)
    base, R, tof = LAW[name]["lean"]
    assert r["qubits"] == 2 * N and r["qubitsStrict"] == 2 * N + 1
    assert r["lean"]["rotations"] == R and r["lean"]["TBase"] == base and r["lean"]["inPlaceToffoli"] == tof
    assert r["lean"]["eps"] == 0.5 * DELTA / R == sc.rotation_eps(DELTA, R)
    assert r["lean"]["T"] == base + R * sc.ts_per_rotation(DELTA, R)
    assert math.isclose(r["lean"]["T"], T_PP[name]["lean"], rel_tol=1e-12)
    assert math.isclose(r["merged"]["T"], T_PP[name]["merged"], rel_tol=1e-12)
    assert r["tStrict"] == r["lean"]["T"] + 3 * tof


def test_the_interface_answers_need_zero(providers):
    pp = providers["AfPp2048"]
    impl = pp.impl
    assert pp.reserve_need(2049, 2348) == (0, 0)
    assert pp.qft_workspace_need(1) == (0, 0) and pp.qft_workspace_need(2049) == (1, 1)
    assert pp.peak_reserve(2048, 2048, impl) == 0
    assert pp.qft_peak(4398, impl) == 2
    assert pp.site_peak(2049, 2348, impl) == 299            # the balanced split's padding (the drop-in's, C §0.7)
    # J5: every macro site unextended and ancilla-free (0); the Step-3 comparator's 3 is the peak
    assert pp.phase_peaks(2048, 2347, 4398, impl) == [0, 2, 2, 0, 3, 2, 0, 0]
    dropin = _dropin(pp)
    assert dropin.phase_peaks(2048, 2347, 4398, impl) == [301, 2, 2, 300, 3, 2, 298, 300]
    with pytest.raises(ValueError, match="one-qubit negation"):
        pp.peak_reserve(2048, 2048, "legacy")


def _dropin(pp):
    from export_v2 import shave_provider
    return shave_provider.ShavedProvider(pp.policy, circuit="dropin")


#: ForShor's J5 circuit at AfPp2048 (lean currency, RS, U-4 off): `build_scope/m6/j5_crosscheck.py` holds its sites equal to
#: lane A's `costlaw.rect(rho=1)` and the gate-emitting `oracle/rect.py`.
J5 = {"coherent": (12893, 3, 185366890776, 317212783155, 45182107127312.336),
      "semiclassical": (8799, 3, 185364171720, 317204670509, 45180917637118.31)}
HYBRID = {"qubits": 4399, "TBase": 276735816630, "rotations": 662141364884, "T": 96363399063726.98,
          "mf": (4400, 19606938816609.36)}


def test_the_full_board_runs_j5(providers, eng):
    pp = providers["AfPp2048"]
    c = pp.coherent(DELTA)
    q, extra, base, R, T = J5["coherent"]
    assert (c["route"], c["circuit"], c["qubits_peak"], c["peak_extra"]) == ("shave", "j5", q, extra)
    assert c["layout"]["total"] == 12898            # Lean: 12,898 allocated, 12,893 ever live
    assert (c["T_base"], c["rotations"]) == (base, R) and math.isclose(c["T"], T, rel_tol=1e-12)
    assert c["T"] == c["T_base"] + c["rotations"] * eng.fullalg.sc.ts_per_rotation(DELTA, c["rotations"])
    assert math.isclose(sum(p["T"] for p in c["parts"]), c["T"], rel_tol=1e-12)
    core = eng.fullalg.core(N)
    sites = {s for s, _ in pp.expand_sites(core.raw_sites, core.balanced_doc, core.widths) if s[0] != "qft"}
    # every macro site is square+strip on its unextended registers: squares only, the widest the data/work ones
    assert all(a == b for _n, a, b in sites) and {n for n, _a, _b in sites} == {"af_phase_product", "af_cphase_product"}
    assert ("af_phase_product", 2347, 2347) in sites and ("af_cphase_product", 2048, 2048) in sites
    assert shave_law.strip_shape(2347, 4398) == ((2347, 2347, False, False),) + tuple(
        x for x in shave_law.strip_shape(2051, 2347))


def test_the_dropin_is_a_reference_figure(providers, eng):
    pp = _dropin(providers["AfPp2048"])
    c = pp.coherent(DELTA)
    assert c["route"] == "shave" and c["circuit"] == "dropin" and c["qubits_peak"] == 13191 and c["peak_extra"] == 301
    assert c["eps"] == 0.5 * DELTA / c["rotations"]
    assert c["T"] == c["T_base"] + c["rotations"] * eng.fullalg.sc.ts_per_rotation(DELTA, c["rotations"])
    assert math.isclose(sum(p["T"] for p in c["parts"]), c["T"], rel_tol=1e-12)
    assert sum(p["rotations"] for p in c["parts"]) == c["rotations"]
    # pinned (the drop-in: the template's signed sites, unconditionally balanced, every product lowered ancilla-free)
    assert (c["T_base"], c["rotations"]) == (172464659616, 307231879950)
    assert math.isclose(c["T"], 43709836273299.35, rel_tol=1e-12)
    # every balanced call split by the default plan the Q states (2348^2 products, never the unpadded call)
    assert {s for s, _ in pp.expand_sites(eng.fullalg.core(N).raw_sites, eng.fullalg.core(N).balanced_doc,
                                          eng.fullalg.core(N).widths) if s[0] != "qft"} == {
        ("cphase_product", 2348, 2348), ("phase_product", 2348, 2348)}
    from export_v2 import pricing
    with pytest.raises(ValueError, match="reference figure only"):
        pricing.price_views(pp, "x", "1e-2", ["full"])


def _views(pp, boards, **kw):
    from export_v2 import pricing
    return pricing.price_views(pp, "Submission shave", "1e-2", boards, **kw)


def _panel(pp, view, board):
    return pp.panel(view, board=board, epoch="e", row_id="r" * 40, delta="1e-2", verification={})


def test_census_row_pp_board(providers):
    pp = providers["AfPp2048"]
    panel = _panel(pp, _views(pp, ["pp"])["pp"], "pp")
    assert (panel["qubits"], panel["T"]) == (4096, T_PP["AfPp2048"]["lean"])
    assert panel["ladderLabel"] == "2048:4 -> 512:3 -> 172:3 -> 58:2 -> 29:leaf" and panel["leafCalls"] == 525
    assert s_proof(panel) == {"label": None, "package": "P-AF3",
                              "theorems": ["Shor.PhaseProductLowerer.ofPolicyShaved_signedPhaseProductQubits"],
                              "why": "the pinned verifier does not ship this theorem yet"}
    assert math.isclose(sum(l["T"] for l in panel["levels"]), panel["T"], rel_tol=1e-12)
    tb = panel["tBreakdown"]
    assert tb["rotationEps"] == 0.5 * DELTA / LAW["AfPp2048"]["lean"][1]
    s = panel["shave"]
    assert (s["mode"], s["borrow"], s["qubitConvention"], s["qubitsStrict"], s["label"], s["holdsClean"]) == (
        "shave", "internal", "board", 4097, "ancilla-free", [])
    assert s["canonicalDigest"] == shave_law.canonical_digest(shave_law.bands_of(AF_PP))
    assert panel["costCheck"] == {"claim": "counted-in-python-not-proved-in-lean", "engines": ["shave-census"], "agree": False}


def _row(pp, view):
    from export_v2 import mapping
    return mapping.row_of(_panel(pp, view, "full"), origin="o", name="n", created_at="c", pull_request_url=None,
                          submission_id=None, detail="d")


def test_census_row_full_board_coherent(providers):
    pp = providers["AfPp2048"]
    view = _views(pp, ["full"])["full"]
    f = _panel(pp, view, "full")["fullRun"]
    q, extra, _base, R, T = J5["coherent"]
    assert (f["qubits"], f["peakExtra"], f["rotations"]) == (q, extra, R)
    assert math.isclose(f["T"], T, rel_tol=1e-12) and f["eps"] == 0.5 * DELTA / f["rotations"]
    assert (_row(pp, view)["qubits"], view["shave"]["circuit"]) == (12893, "j5")
    assert view["shave"]["proofs"]["full"]["theorems"] == ["Shor.PhaseProductLowerer.ReferenceAF.j5CoherentPeak2048"]
    assert view["shave"]["rsMf"]["qubitsMixedFallback"] == 12893         # derived per window: see the MF tests


def test_census_row_full_board_semiclassical_readout(providers):
    pp = providers["AfPp2048"]
    view = _views(pp, ["full"], measured=True)["full"]
    r = view["full"]["readout"]
    q, extra, base, R, T = J5["semiclassical"]
    assert (r["qubits"], r["peakExtra"], r["rounds"], r["rotations"], r["TBase"]) == (q, extra, 4095, R, base)
    assert math.isclose(r["T"], T, rel_tol=1e-12)
    assert r["eps"] == 0.5 * DELTA / r["rotations"]
    s = view["shave"]
    assert (s["qubits"], s["qubitsStrict"], s["readout"]) == (8799, 8800, "semiclassical")
    assert s["label"] == "ancilla-free PhaseProduct arithmetic"
    assert _row(pp, view)["qubits"] == 8799
    # P-AF7b states exactly this circuit and Q; the label waits for the pin
    assert s["proofs"]["full"] == {"label": None, "package": "P-AF7b",
                                   "theorems": ["Shor.PhaseProductLowerer.ReferenceAF.j5SemiclassicalPeak2048"],
                                   "why": "the pinned verifier does not ship this theorem yet"}


def test_census_row_full_board_af_hybrid(providers, eng):
    pp = providers["AfPp2048"]
    h = pp.hybrid(DELTA)
    assert (h["qubits"], h["TBase"], h["rotations"]) == (HYBRID["qubits"], HYBRID["TBase"], HYBRID["rotations"])
    assert math.isclose(h["T"], HYBRID["T"], rel_tol=1e-12)
    assert h["T"] == h["TBase"] + h["rotations"] * eng.fullalg.sc.ts_per_rotation(DELTA, h["rotations"])
    assert h["rounds"] == 4095 and h["timeline"]["peakExtra"] == 0 and h["qubitsMixedFallback"] == 4400
    # the per-round core: every product unextended and unsigned, every transform the AF CT
    assert {(r["template"], r["afXw"], r["afZw"]) for r in h["census"] if "product" in r["template"]} == {
        ("cphase_product", 2048, 2347), ("phase_product", 2347, 2049), ("phase_product", 1, 2049),
        ("cphase_product", 2049, 2347)}
    view = _views(pp, ["full"], measured=True, hybrid=True)["full"]
    row = _row(pp, view)
    assert (row["qubits"], "tKind" in row) == (4399, False) and math.isclose(row["T"], HYBRID["T"], rel_tol=1e-12)
    s = view["shave"]
    assert (s["qubits"], s["circuit"], s["comparator"], s["j5"]["qubits"]) == (4399, "hybrid", "HRS-PP-hybrid", 8799)
    assert s["proofs"]["hybrid"]["theorems"] == ["Hybrid.AFProvider.afPeak2048_shaved"]
    # the global mixed fallback: one measured ancilla (4,400) and an expected T
    view = _views(pp, ["full"], measured=True, hybrid=True, fallback={"global": "mixed_fallback"})["full"]
    row = _row(pp, view)
    assert (row["qubits"], row["tKind"]) == (4400, "expected") and math.isclose(row["T"], HYBRID["mf"][1], rel_tol=1e-12)
    rsmf, sh = view["shave"]["rsMf"], view["shave"]
    assert (sh["qubitsRossSelinger"], rsmf["qubitsMixedFallback"], rsmf["priced"]) == (4399, 4400, "mixed_fallback")
    # the canonical label scheme (BUILD_SCOPE §1b): strict on the same synthesis, the MF chip, the status, the exponent pair
    assert (sh["qubits"], sh["qubitsStrict"], sh["synthesis"], sh["qubitsStatus"]) == (4400, 4401, "mixed-fallback", "derived")
    assert sh["label"] == "ancilla-free PhaseProduct arithmetic, plus one measured ancilla"
    assert sh["holdsClean"] == ["the flag", "the carry", "the Step-4 helper"]
    assert sh["exponent"] == {"exponentBits": 4095, "registerWidth": 1}
    assert rsmf["windows"] == pp.hybrid(DELTA)["windows"] and "J5 stays 12,893 / 8,799" in rsmf["note"]
    assert "+1" in view["shave"]["proofs"]["hybrid"]["why"]


@pytest.mark.parametrize("readout, rs", [("coherent", 12893), ("semiclassical", 8799)])
def test_j5_under_the_mixed_fallback_keeps_its_peak(providers, readout, rs):
    # the MF ancilla is live only while a rotation runs: J5's peak window (the Step-3 comparator, +3) has none, and every
    # rotating window reaches at most +3 (a QFT twiddle's 2 extension bits + the ancilla)
    from export_v2 import shave_provider as sp
    pp = providers["AfPp2048"]
    w = {n: (t, r) for n, t, r in pp.peak_windows(readout)}
    assert w["step3"] == (3, False) and w["qftScratch"] == (2, True) and w["step1"] == (0, True)
    assert max(t + r for t, r in w.values()) == 3 == sp.mf_peak_extra(pp.peak_windows(readout))
    assert pp.mf_qubits(readout) == rs
    view = _views(pp, ["full"], **({"measured": True} if readout == "semiclassical" else {}))["full"]
    assert (view["shave"]["qubitsRossSelinger"], view["shave"]["rsMf"]["qubitsMixedFallback"]) == (rs, rs)


def test_the_af_hybrid_under_the_mixed_fallback_gains_one(providers):
    # every AF hybrid window is +0 and rotates, so the ancilla raises the peak by one
    from export_v2 import shave_provider as sp
    h = providers["AfPp2048"].hybrid(DELTA)
    assert all(t == 0 for _n, t, _r in h["windows"]) and any(r for _n, _t, r in h["windows"])
    assert sp.mf_peak_extra(h["windows"]) == 1 and (h["qubits"], h["qubitsMixedFallback"]) == (4399, 4400)


def test_mf_peak_extra_is_the_window_maximum():
    from export_v2 import shave_provider as sp
    assert sp.mf_peak_extra([["a", 3, False], ["b", 2, True]]) == 3
    assert sp.mf_peak_extra([["a", 3, True], ["b", 2, True]]) == 4
    assert sp.mf_peak_extra([["a", 0, True]]) == 1 and sp.mf_peak_extra([["a", 2, False]]) == 2


@pytest.mark.parametrize("kw, why", [
    ({"hybrid": object(), "measured": True}, "grow-mode hybrid census"),
    ({"hybrid": True, "measured": True, "fallback": {"scratch": "fallback"}}, "R:shave-synthesis: .*'scratch' beside"),
    ({"measured": True, "fallback": {"comparator": "fallback"}}, "R:shave-synthesis: .*'comparator' names"),
    ({"fallback": {"step3": "mixed_fallback"}}, "R:shave-synthesis"),
    ({"measured": True, "fallback": {"exponent": "fallback"}}, "R:shave-synthesis: .*'exponent'"),
    ({"measured": True, "fallback": {"global": "kitaev"}}, "R:shave-synthesis: .*'global': 'kitaev'"),
])
def test_the_af_hybrid_is_offered_as_built_only(providers, kw, why):
    with pytest.raises(ValueError, match=why):
        _views(providers["AfPp2048"], ["full"], **kw)
    from export_v2 import pricing
    with pytest.raises(ValueError, match="R:shave-delta"):
        pricing.price_views(providers["AfPp2048"], "x", "1e-4", ["full"], measured=True, hybrid=True)


def test_grow_mode_band_provider_is_byte_identical(eng):
    from export_v2 import pp_provider
    P = eng.tables.Policy.from_json(REF_PP)
    a, b, c = pp_provider.of(P), pp_provider.of(P, "grow"), pp_provider.of(P, None)
    assert type(a) is pp_provider.BandProvider and a == b == c
    ref = eng.fullalg.price_full(P, N, DELTA, detail=True)
    assert json.dumps(b.coherent(DELTA), sort_keys=True) == json.dumps(ref, sort_keys=True)
    with pytest.raises(ValueError, match="unknown overflow"):
        pp_provider.of(P, "trim")


def test_the_shave_provider_is_its_own_cache_key(providers, eng):
    from export_v2 import pp_provider
    pp = providers["AfPp2048"]
    band = pp_provider.of(eng.tables.Policy.from_json(AF_PP))
    assert pp.route == "shave" and pp != band and pp.to_json()["mode"] == "shave:PhaseProduct"
    assert pp.to_json() != band.to_json()
    assert pp_provider.of(pp, "shave") is pp and pp_provider.of(pp) is pp


def test_scratch_negation_and_the_sliced_adder_are_canonicalised(eng):
    from export_v2 import pp_provider
    P = eng.tables.Policy.from_json(AF_PP)
    plain = pp_provider.of(P, "shave")
    other = pp_provider.of(P, "shave")
    sha = "0" * 64
    want = _views(plain, ["pp"])["pp"]
    got = _views(other, ["pp"], negation={"method": "scratch", "sourceSha256": sha},
                 sliced={"declaration": "slicedAdd", "sourceSha256": sha})["pp"]
    assert "scratchNegation" not in got and "slicedAdd" not in got
    assert set(got["shave"]["canonicalised"]) == {"negation", "adder"}
    assert {k: v for k, v in got.items() if k != "shave"} == {k: v for k, v in want.items() if k != "shave"}
    assert {k: v for k, v in got["shave"].items() if k != "canonicalised"} == \
        {k: v for k, v in want["shave"].items() if k != "canonicalised"}


@pytest.mark.parametrize("kw, rid", [
    ({"design": {"data": {"backend": "ross_selinger", "target": "bogus"}}}, "R:shave-design"),
    ({"aqft": {"schema": "x"}}, "R:aqft-format"),                         # COMPAT #18: a driver is read as at .grow
    # B20 (M1 group 3) and lane Bpy (M1 #18): synthesis designs, bands and kick forms beside the driver are priced; a
    # quotient-stream profile beside it is not
    ({"aqft": {"schema": "forshor.aqft-driver/v1", "scratch": {"choice": "directCT", "t": 40}},
      "design": {"quotient": "quotient-exact"}, "measured": True}, "R:shave-aqft"),
    # ... and a method on a family a driver role builds names rotations the run no longer has (Lean `aqftSynthesis`)
    ({"aqft": {"schema": "forshor.aqft-driver/v1", "scratch": {"choice": "directCT", "t": 40}},
      "fallback": {"scratch": "fallback"}, "measured": True}, "R:aqft-synthesis"),
    ({"fallback": {"step4": "ross_selinger"}}, "R:shave-synthesis"),
    ({"primitive": {"backend": "catalytic-b2"}, "fallback": {"global": "fallback"}}, "R:shave-design"),   # K4: an open cell
    ({"leaf": {"form": "rotations"}}, "R:shave-leaf-rotations"),
    ({"leaf": {"form": "cma"}}, "R:shave-leaf"),
])
def test_each_option_not_priced_beside_it_is_refused_by_name(providers, kw, rid):
    with pytest.raises(ValueError, match=rid):
        _views(providers["AfPp2048"], ["full"], **kw)


def test_the_route_refuses_the_ptp_board_the_leaf_census_and_the_standalone_primitive(providers, eng):
    from export_v2 import mapping, shave_provider
    pp = providers["AfPp2048"]
    with pytest.raises(ValueError, match="R:shave-ptp"):
        shave_provider.check_request(boards=["ptp"])
    with pytest.raises(ValueError, match="R:shave-leaf-rotations"):
        pp.leaf_census(None, "step1", None)
    with pytest.raises(ValueError, match="R:shave-primitive"):
        pp.standalone_schedule(eng, N)
    view = _views(pp, ["pp"])["pp"]
    with pytest.raises(ValueError, match="R:shave-lean-peak"):
        mapping.panel_of(view, epoch="e", row_id="r", board="pp", delta="1e-2", verification={}, lean_peak=True)
    for text in shave_provider.REFUSALS.values():
        for word in ("bug", "broken", "wrong", "incorrect", "unsound"):
            assert word not in text.lower()


def test_the_overflow_record_of_a_printed_document():
    from export_v2 import shave_provider as sp
    rec = {"schema": sp.OVERFLOW_SCHEMA, "mode": "shave", "borrow": "internal"}
    assert sp.overflow_of({sp.OVERFLOW_KEY: rec}) == "shave"
    assert sp.overflow_of({}) is None and sp.overflow_of({sp.OVERFLOW_KEY: {**rec, "mode": "grow"}}) is None
    for bad in ({**rec, "borrow": "external"}, {**rec, "schema": "x"}, "shave"):
        with pytest.raises(ValueError):
            sp.overflow_of({sp.OVERFLOW_KEY: bad})


def s_proof(panel):
    return panel["shave"]["proofs"]["pp"]


# ------------------------------------------------------------------------------------------------ the PhaseTripleProduct board

@pytest.fixture(scope="module")
def ptp_providers(eng):
    from export_v2 import shave_provider
    return {name: shave_provider.ShavedPTPProvider(eng.tables.Policy.from_json(doc)) for name, doc in PTP_POLICIES.items()}


@pytest.mark.parametrize("name", sorted(LAW_PTP))
def test_census_row_ptp_board(ptp_providers, eng, name):
    pp = ptp_providers[name]
    from export_v2 import pricing
    view = pricing.price_views(pp, "Submission shave ptp", "1e-2", ["ptp"])["ptp"]
    base, R, tof = LAW_PTP[name]["lean"]
    sc = eng.fullalg.sc
    assert view["qubits"] == 3 * N and view["shave"]["qubitsStrict"] == 3 * N + 1
    assert view["T"] == base + R * sc.ts_per_rotation(DELTA, R) and math.isclose(view["T"], LAW_PTP[name]["T"], rel_tol=1e-12)
    assert view["t_breakdown"]["rotation_eps"] == 0.5 * DELTA / R
    assert view["shave"]["tStrict"] == view["T"] + 3 * tof
    assert view["ladder_str"] == LAW_PTP[name]["ladder"]
    assert math.isclose(sum(l["T"] for l in view["levels"]), view["T"], rel_tol=1e-12)
    assert view["shave"]["slicePolicy"]["name"] == "AfPp2048" and "provisional" not in view["shave"]["slicePolicy"]
    assert view["shave"]["proofs"]["ptp"]["package"] == "P-AF6" and view["shave"]["proofs"]["ptp"]["label"] is None
    panel = pp.panel(view, board="ptp", epoch="e", row_id="r" * 40, delta="1e-2", verification={})
    assert panel["shave"]["mode"] == "shave" and panel["qubits"] == 6144


def test_the_ptp_row_canonicalises_and_refuses_by_name(ptp_providers):
    from export_v2 import pricing
    pp = ptp_providers["AfPtp2048"]
    sha = "0" * 64
    v = pricing.price_views(pp, "x", "1e-2", ["ptp"], sliced={"declaration": "slicedAdd", "sourceSha256": sha},
                            negation={"method": "scratch", "sourceSha256": sha})["ptp"]
    assert set(v["shave"]["canonicalised"]) == {"negation", "adder"} and "slicedAdd" not in v
    # the kick-form primitives are priced (lane B, `test_the_ptp_kick_primitives_are_priced_and_ranked`); others are refused
    for kw, rid in (({"primitive": {"backend": "kitaev"}}, "R:shave-primitive"), ({"leaf": {"form": "uniform"}}, "R:shave-leaf"),
                    ({"leaf": {"form": "rotations"}}, "R:shave-leaf-rotations")):
        with pytest.raises(ValueError, match=rid):
            pricing.price_views(pp, "x", "1e-2", ["ptp"], **kw)
    with pytest.raises(ValueError, match="ptp board only"):
        pricing.price_views(pp, "x", "1e-2", ["pp"])


def test_proof_labels_name_the_lean_theorems_and_apply_only_at_a_pin_that_ships_them(monkeypatch):
    from export_v2 import shave_provider as sp
    import scripts.ci.policy_source as ps
    assert sp.proof_record("pp", 4096, N)["label"] is None
    ref = ps.pinned_forshor_ref()
    theorems = [t for v in sp.PROOF_LABELS.values() for t in v["theorems"]]
    monkeypatch.setitem(ps.SHAVE_PINS, ref, {"boards": ["pp", "full", "ptp"], "theorems": theorems})
    assert sp.proof_record("pp", 4096, N)["label"] == "kernel-checked"
    assert sp.proof_record("ptp", 6144, N)["label"] == "kernel-checked"
    assert sp.proof_record("pp", 4097, N)["label"] is None                 # a Q the theorem does not state
    assert sp.proof_record("full", 12893, N)["label"] == "kernel-checked"   # J5, coherent
    assert sp.proof_record("full", 8799, N, readout="semiclassical")["label"] == "kernel-checked"
    assert sp.proof_record("full", 13191, N)["label"] is None              # not J5's Q
    assert sp.proof_record("full-dropin", 13191, N)["label"] is None       # the drop-in: no theorem states its peak
    assert sp.proof_record("hybrid", 4399, N, readout="semiclassical")["label"] == "kernel-checked"
    assert sp.proof_record("hybrid", 4400, N, readout="semiclassical")["label"] is None   # the MF ancilla is not in P-AF9
    assert {v["package"] for v in sp.PROOF_LABELS.values()} == {"P-AF3", "P-AF4", "P-AF6", "P-AF7b", "P-AF9", "P-AF14",
                                                                "P-AF12 (tree)", "P-AF14 (tree)", "P-AF9 (tree)",
                                                                "B1", "B1 (tree)", "B2", "B2 (tree)",
                                                                "P-Q4", "P-Q4 (tree)"}
    # lane B's variants label only their own circuit (the plain hybrid's proof never labels a flag-carry or cut row)
    assert sp.proof_record("hybrid", 4399, N, readout="semiclassical", variant="cut")["theorems"] == [
        "Shor.IR.HRSHybrid.ShaveCert.afCutPeak2048_shaved"]
    assert sp.proof_record("hybrid", 8495, N, readout="coherent", variant="flag")["theorems"] == [
        "Shor.IR.HRSHybrid.ShaveCert.afFlagHybrid_coherent_peak2048"]
    # the quotient-stream board's label: P-Q4 proved at DL18 (HANDOVER_SUBS_PINS19: the theorems, not the statements), so
    # kernel-checked at a pin that ships them, policy and tree
    assert sp.proof_record("quotient", 4412, N, readout="semiclassical")["label"] == "kernel-checked"
    assert sp.proof_record("quotient-tree", 4412, N, readout="semiclassical")["theorems"] == [
        "Shor.AF.Quotient.quotientTreePeak2048"]
    assert sp.proof_record("hybrid", 8495, N, readout="coherent")["label"] == "kernel-checked"   # P-AF14 proved (DL10)
    assert sp.proof_record("full-tree", 8799, N, readout="semiclassical")["label"] == "kernel-checked"
    assert sp.proof_record("hybrid-tree", 8495, N, readout="coherent")["label"] == "kernel-checked"
    assert sp.proof_record("pp-tree", 4096, N)["label"] == "kernel-checked"



# ------------------------------------------------------------------------------------------------ the mixed-fallback leaf

def _mf():
    from export_v2 import phase_leaf
    return phase_leaf.Leaf("rotations", method="mixed_fallback")


#: `.rotations .mixedFallback` under `.shave`: every phase-product rotation re-synthesised by the mixed fallback at the run's
#: tolerance, Q derived per window (J5 = Qualtran census / T-report §4.7: 9.2674e12 / 9.2672e12 at 12,893 / 8,799).
MF_LEAF = {"pp": (4097, 52064221.59542352), "coherent": (12893, 9267414254455.758),
           "semiclassical": (8799, 9267173524509.71), "hybrid": (4400, 19608882708038.438), "ptp": (6145, 14654434382.312119)}


def test_the_mixed_fallback_leaf_on_the_phaseproduct_board(providers):
    from export_v2 import mapping
    pp = providers["AfPp2048"]
    view = _views(pp, ["pp"], leaf=_mf())["pp"]
    price = mapping.standalone_price_of(_panel(pp, view, "pp"))
    assert (price["qubits"], view["leaf"]["tKind"]) == (MF_LEAF["pp"][0], "expected")
    assert math.isclose(price["T"], MF_LEAF["pp"][1], rel_tol=1e-12)
    assert view["leaf"]["params"]["qubitsStatus"].startswith("derived (not Lean-certified)")
    assert view["shave"]["rsMf"]["qubitsMixedFallback"] == 4097
    sh = view["shave"]
    assert sh["tStrict"] == price["T"] + 3 * 246296
    assert (sh["qubits"], sh["qubitsStrict"], sh["qubitsRossSelinger"], sh["label"]) == (
        4097, 4098, 4096, "ancilla-free, plus one measured ancilla")


@pytest.mark.parametrize("case, kw", [("coherent", {}), ("semiclassical", {"measured": True}),
                                      ("hybrid", {"measured": True, "hybrid": True})])
def test_the_mixed_fallback_leaf_on_the_full_board(providers, case, kw):
    pp = providers["AfPp2048"]
    view = _views(pp, ["full"], leaf=_mf(), **kw)["full"]
    row = _row(pp, view)
    q, T = MF_LEAF[case]
    assert (row["qubits"], row["tKind"]) == (q, "expected") and math.isclose(row["T"], T, rel_tol=1e-12)
    s = view["shave"]
    assert s["tStrict"] == row["T"] + 3 * s["inPlaceToffoli"]
    assert s["qubitsStatus"] == "derived" and s["proofs"]["hybrid" if case == "hybrid" else "full"]["label"] is None
    assert s["qubitsStrict"] == q + 1 and s["label"].endswith(", plus one measured ancilla")
    leaf = view["full"]["leaf"]
    assert leaf["sites"]["phaseProducts"] + leaf["sites"]["rossSelinger"] == leaf["params"]["runRotations"]
    if case == "semiclassical":
        assert leaf["sites"]["rossSelinger"] == 4094              # the feed-forward phases stay Ross-Selinger


def test_the_mixed_fallback_leaf_on_the_ptp_board(eng):
    from export_v2 import pricing, shave_provider
    pt = shave_provider.ShavedPTPProvider(eng.tables.Policy.from_json(PTP_POLICIES["AfPtp2048"]))
    view = pricing.price_views(pt, "x", "1e-2", ["ptp"], leaf=_mf())["ptp"]
    assert view["leaf"]["qubits"] == MF_LEAF["ptp"][0] and math.isclose(view["leaf"]["rankedT"], MF_LEAF["ptp"][1], rel_tol=1e-12)
    assert view["shave"]["tStrict"] == view["leaf"]["rankedT"] + 3 * 241368356


def test_two_methods_stay_refused(providers):
    from export_v2 import phase_leaf
    for leaf in (_mf(), phase_leaf.Leaf("rotations", method="direct")):
        with pytest.raises(ValueError, match="R:shave-synthesis: .*one method per rotation"):
            _views(providers["AfPp2048"], ["full"], measured=True, hybrid=True, leaf=leaf,
                   fallback={"global": "mixed_fallback"})


# ------------------------------------------------------------------------------------------------ COMPAT A1/A2: every rotations leaf

#: `.rotations m` under `.shave` at delta 1e-2 (M6f): a fallback ancilla is live only while a rotation runs (+1 where the peak
#: window rotates: PP, PTP, the hybrid; J5's Step-3 peak has none), a direct rotation holds none; T expected at the run's eps.
LEAF_METHODS = {
    ("pp", "fallback"): (4097, 90659245.5822382, "derived"), ("pp", "direct"): (4096, 225856876.45879915, "lean-certified"),
    ("semiclassical", "fallback"): (8799, 16662876331654.91, "derived"),
    ("semiclassical", "direct"): (8799, 43965804108900.01, "lean-certified"),
    ("hybrid", "direct"): (4399, 93655090171813.23, "lean-certified"),
    ("ptp", "fallback"): (6145, 25443702583.28071, "derived"), ("ptp", "direct"): (6144, 64248660184.758766, "lean-certified-upper-bound"),
}


@pytest.mark.parametrize("case, method", sorted(LEAF_METHODS))
def test_every_rotations_leaf_is_priced(providers, eng, case, method):
    from export_v2 import mapping, phase_leaf, pricing, shave_provider
    leaf = phase_leaf.Leaf("rotations", method=method)
    q, T, status = LEAF_METHODS[(case, method)]
    if case == "ptp":
        pt = shave_provider.ShavedPTPProvider(eng.tables.Policy.from_json(PTP_POLICIES["AfPtp2048"]))
        view = pricing.price_views(pt, "x", "1e-2", ["ptp"], leaf=leaf)["ptp"]
        got_q, got_T = view["leaf"]["qubits"], view["leaf"]["rankedT"]
    elif case == "pp":
        pp = providers["AfPp2048"]
        view = _views(pp, ["pp"], leaf=leaf)["pp"]
        price = mapping.standalone_price_of(_panel(pp, view, "pp"))
        got_q, got_T = price["qubits"], price["T"]
    else:
        pp = providers["AfPp2048"]
        view = _views(pp, ["full"], leaf=leaf, measured=True, **({"hybrid": True} if case == "hybrid" else {}))["full"]
        row = _row(pp, view)
        got_q, got_T = row["qubits"], row["T"]
    sh = view["shave"]
    assert got_q == q and math.isclose(got_T, T, rel_tol=1e-12)
    assert (sh["synthesis"], sh["qubitsStatus"], sh["qubits"], sh["qubitsStrict"]) == (method, status, q, q + 1)
    assert sh["label"].endswith(", plus one measured ancilla") == (method == "fallback")


# ------------------------------------------------------------------------------------------------ COMPAT A3: synthesis-only designs

#: a full-run design that differs from the reference only by synthesis methods, priced by `fallback_overlay` on the AF run's
#: own census beside the semiclassical readout (or the hybrid); Q window-derived.
DESIGNS = {
    "data-fallback": ({"data": "fallback"}, False, 8799, 43149320426920.86, "fallback"),
    "global-mf": ({"global": "mixed_fallback"}, False, 8799, 9267173060989.203, "mixed-fallback"),
    "step2-direct": ({"step2": "direct"}, False, 8799, 45124522088325.64, "direct"),
    "hybrid-global-mf": ({"global": "mixed_fallback"}, True, 4400, 19606938816609.36, "mixed-fallback"),
}


@pytest.mark.parametrize("name", sorted(DESIGNS))
def test_a_synthesis_only_design_is_priced(providers, name):
    rotations, hybrid, q, T, synthesis = DESIGNS[name]
    pp = providers["AfPp2048"]
    view = _views(pp, ["full"], measured=True, fallback=dict(rotations), **({"hybrid": True} if hybrid else {}))["full"]
    row = _row(pp, view)
    assert row["qubits"] == q and row["tKind"] == "expected" and math.isclose(row["T"], T, rel_tol=1e-12)
    sh = view["shave"]
    assert sh["synthesis"] == synthesis and sh["synthesisMethods"] == rotations and sh["qubitsStrict"] == q + 1
    assert sh["qubitsStatus"] == ("lean-certified" if synthesis == "direct" else "derived")


# ------------------------------------------------------------------------------------------------ COMPAT A4: QFT families

def test_an_exact_ross_selinger_family_is_the_reference(providers):
    pp = providers["AfPp2048"]
    exact = {"data": {"backend": "ross_selinger", "target": "exact"}, "work": None}
    want = _row(pp, _views(pp, ["full"], measured=True)["full"])
    got = _row(pp, _views(pp, ["full"], measured=True, design=exact)["full"])
    assert (got["qubits"], got["T"]) == (want["qubits"], want["T"]) == (8799, want["T"])
    # K4: a catalytic family is the kick form of its twiddles (`shave_kick_scoped`), ranked and derived
    kick = _views(pp, ["full"], measured=True, design={"data": {"backend": "catalytic", "target": "exact"}})["full"]
    assert kick["full"]["afKick"]["qubits"] == 8884 and kick["shave"]["qubitsStatus"] == "derived"


def test_the_truncated_twiddle_drops_exactly_the_pairs_outside_its_top_bits():
    from fractions import Fraction
    from export_v2 import shave_qft_band as band
    for lo in range(1, 8):
        for hi in (lo, lo + 1):
            for c in range(1, 10):
                a, b, m = min(lo, c), min(hi, c), lo + hi
                brute = sum(Fraction(1 << (i + j), 1 << m) for i in range(lo) for j in range(hi) if i < lo - a or j < hi - b)
                assert band.node_error(lo, hi, c) == brute
                assert band.node_error(lo, hi, c) >= band.node_error(lo, hi, c + 1)
            assert band.node_error(lo, hi, hi) == 0
    allowance = Fraction(25, 10 ** 5)
    for w, calls, want in ((2049, 8190, 34), (2347, 8190, 35), (4398, 16380, 36), (4095, 1, 23)):
        c = band.cut(w, calls, allowance)
        assert c == want and band.family_error(w, calls, c) <= allowance < band.family_error(w, calls, c - 1)


RSA = {"backend": "ross_selinger", "target": "approximate", "max_error": "25e-5"}
#: (kwargs, design, Q, T) at AfPp2048, delta 1e-2: Q unchanged on every circuit; T of the banded run (shave-qft-band/v1)
BANDS = {
    "j5-semiclassical-data": ({"measured": True}, {"data": RSA}, 8799, 4.235864e13),
    "j5-semiclassical-all": ({"measured": True}, {"data": RSA, "work": RSA, "scratch": RSA}, 8799, 1.931605e13),
    "j5-coherent-data-exponent": ({}, {"data": RSA, "exponent": RSA}, 12893, 4.243006e13),
    "hybrid-measured-comparator-data": ({"measured": True, "hybrid": True}, {"comparator": RSA, "data": RSA}, 4399, 7.527352e13),
    "hybrid-coherent-exponent-work": ({"hybrid": True}, {"exponent": RSA, "work": RSA}, 8495, 9.296524e13),
}


@pytest.mark.parametrize("name", sorted(BANDS))
def test_an_approximate_ross_selinger_family_is_priced_as_truncated_twiddles(providers, name):
    from fractions import Fraction
    kw, design, q, T = BANDS[name]
    pp = providers["AfPp2048"]
    plain = _row(pp, _views(pp, ["full"], **kw)["full"])
    view = _views(pp, ["full"], design=design, **kw)["full"]
    row = _row(pp, view)
    assert row["qubits"] == plain["qubits"] == q and math.isclose(row["T"], T, rel_tol=1e-6) and row["T"] < plain["T"]
    sh = view["shave"]
    assert sorted(sh["qftBand"]) == sorted(design) and sh["qubits"] == q and sh["qubitsStrict"] == q + 1
    band = (view["full"]["hybrid"]["qftDesign"] if kw.get("hybrid") else
            view["full"]["readoutQft"] if kw.get("measured") else view["full"]["qft"])
    ledger = Fraction(band["budget"]["allowances"]) + band["rotations"] * Fraction(band["eps"])
    assert ledger <= Fraction(1, 2) * Fraction("1e-2")
    assert all(f["errorBound"] <= 25e-5 for f in band["families"].values())
    assert sh["rotations"] == band["rotations"] and sh["tStrict"] > row["T"]


@pytest.mark.parametrize("kw, design, why", [
    ({"measured": True}, {"exponent": RSA}, "'exponent': the semiclassical readout"),
    ({"measured": True, "hybrid": True}, {"scratch": RSA}, "'scratch' beside the HRS-PP-hybrid"),
    ({"measured": True}, {"comparator": RSA}, "'comparator' names"),
    ({"measured": True}, {"data": {**RSA, "max_error": "0.1"}}, "max_error"),
    # (the mixed-fallback leaf beside a banded family on J5 is composed since #15, `71473a6`; Lean DL18 prints it, derived:
    # `test_shave_dl18_subs[band-data-mf-semi]`, and `test_a_mixed_fallback_leaf_beside_a_band_is_priced` below)
    ({"measured": True, "hybrid": True, "leaf": "mf"}, {"data": RSA}, "not composed"),
    ({"measured": True, "fallback": {"global": "direct"}}, {"data": RSA}, "not composed"),
])
def test_a_band_the_route_does_not_price_is_refused_by_name(providers, kw, design, why):
    kw = {**kw, **({"leaf": _mf()} if kw.get("leaf") else {})}
    with pytest.raises(ValueError, match=f"R:shave-design: .*{why}"):
        _views(providers["AfPp2048"], ["full"], design=design, **kw)


def test_a_mixed_fallback_leaf_beside_a_band_is_priced(providers):
    # #15 (M6w): the leaf on the banded run's synthesis budget; J5's semiclassical peak has no rotation, so Q stays 8,799,
    # derived (Lean DL18 band-data-mf-semi prints the same); the band lowers the leaf row's T
    pp = providers["AfPp2048"]
    leaf = _views(pp, ["full"], measured=True, leaf=_mf())["full"]
    view = _views(pp, ["full"], measured=True, leaf=_mf(), design={"data": RSA})["full"]
    row = _row(pp, view)
    assert (row["qubits"], view["shave"]["qubitsStatus"]) == (8799, "derived")
    assert view["shave"]["rotationMethod"] == "mixed_fallback" and row["T"] < _row(pp, leaf)["T"]


# ------------------------------------------------------------------------------------------------ COMPAT A7: delta 1e-2 only

@pytest.mark.parametrize("delta", ["3e-4", "1e-4", "1e-6"])
def test_an_af_row_is_priced_at_delta_1e2_only(providers, eng, delta):
    """Owner 2026-12-11: the global tolerance is delta = 1e-2 only. Every AF board refuses another delta by `R:shave-delta`
    (before any other check, the hybrid's included); grow-mode rows are priced at every delta as before."""
    from export_v2 import pp_provider, pricing, shave_provider
    pp = providers["AfPp2048"]
    pt = shave_provider.ShavedPTPProvider(eng.tables.Policy.from_json(PTP_POLICIES["AfPtp2048"]))
    for prov, boards, kw in ((pp, ["pp"], {}), (pp, ["full"], {}), (pp, ["full"], {"measured": True}),
                             (pp, ["full"], {"measured": True, "hybrid": True}), (pp, ["pp", "full"], {"leaf": _mf()}),
                             (pt, ["ptp"], {})):
        with pytest.raises(ValueError, match="R:shave-delta"):
            pricing.price_views(prov, "x", delta, boards, **kw)
    assert shave_provider.SHAVE_DELTA == "1e-2" and "R:shave-delta" in shave_provider.REFUSALS
    band = pp_provider.of(eng.tables.Policy.from_json(AF_PP))
    assert pricing.price_views(band, "x", delta, ["pp"])["pp"]["qubits"] > 0      # grow: unchanged


def test_an_af_request_publishes_its_delta_1e2_panels_only(providers):
    from export_v2 import request
    from export_v2.pytests.test_design_price_plumbing import _request_args
    args = _request_args(AF_PP)
    req = request._build_request(AF_PP, provider=providers["AfPp2048"], **args)
    assert [(p["board"], p["delta"]) for p in req["priced"]] == [("pp", "1e-2"), ("full", "1e-2")]
    assert req["archive"]["overflow"] == "shave"



# ------------------------------------------------------------------------------------------------ the coherent AF hybrid

#: Lean 6d2aa31fc: `AFHybridCoherentPeak2048Stmt` = xW + 4398 + 2 = 8,495 at exponent width 4,095 (a statement, P-AF14); the
#: inverse exponent QFT's +2 window is the peak and rotates, so MF is 8,496 (derived).
COHERENT_HYBRID = {"qubits": 8495, "mf": 8496, "T": 96364615039889.58, "TBase": 276738535686, "rotations": 662149477530,
                   "T_mf_global": 19607184575137.156, "T_mf_leaf": 19609127992737.547}


def test_the_coherent_af_hybrid(providers, eng):
    pp = providers["AfPp2048"]
    h = pp.hybrid(DELTA, "coherent")
    c = COHERENT_HYBRID
    assert (h["qubits"], h["qubitsMixedFallback"], h["TBase"], h["rotations"]) == (c["qubits"], c["mf"], c["TBase"], c["rotations"])
    assert h["windows"][-1] == ["exponentQft", 2, True] and h["mode"] == "hrs-pp-hybrid-coherent"
    assert h["exponent"] == {"exponentBits": 4095, "registerWidth": 4095}
    assert (h["qubitsStrict"], h["qubitsStrictMixedFallback"]) == (8496, 8497)
    view = _views(pp, ["full"], hybrid=True)["full"]
    row = _row(pp, view)
    assert row["qubits"] == 8495 and math.isclose(row["T"], c["T"], rel_tol=1e-12) and "readout" not in view["full"]
    s = view["shave"]
    assert (s["readout"], s["exponent"]) == ("coherent", {"exponentBits": 4095, "registerWidth": 4095})
    assert s["holdsClean"][-1] == "the inverse exponent QFT's two extension bits (the peak)"
    assert s["proofs"]["hybrid"]["package"] == "P-AF14" and s["proofs"]["hybrid"]["theorems"] == [
        "Shor.IR.HRSHybrid.ShaveCert.afHybrid_coherent_peak2048"]
    assert s["inPlaceToffoli"] == pp.hybrid(DELTA, "semiclassical")["inPlaceToffoli"] + h["iqftTBase"] // 4
    assert s["tStrict"] == row["T"] + 3 * 69184631874
    for kw, T in (({"fallback": {"global": "mixed_fallback"}}, c["T_mf_global"]), ({"leaf": _mf()}, c["T_mf_leaf"])):
        view = _views(pp, ["full"], hybrid=True, **kw)["full"]
        row = _row(pp, view)
        assert view["shave"]["tStrict"] == row["T"] + 3 * 69184631874
        assert (row["qubits"], row["tKind"]) == (8496, "expected") and math.isclose(row["T"], T, rel_tol=1e-12)


def test_every_full_board_panel_states_the_exponent_width(providers):
    pp = providers["AfPp2048"]
    for kw, reg in (({}, 4095), ({"measured": True}, 1), ({"measured": True, "hybrid": True}, 1), ({"hybrid": True}, 4095)):
        s = _views(pp, ["full"], **kw)["full"]["shave"]
        assert s["exponent"] == {"exponentBits": 4095, "registerWidth": reg} and "exponentWidth" not in s["rsMf"]


def test_an_af_request_prices_its_qft_families_on_the_delta_1e2_full_panel(providers):
    from export_v2 import full_run_design as frd, request
    from export_v2.pytests.test_design_price_plumbing import _request_args
    sel = {"schema": frd.SELECTION_SCHEMA, frd.DESIGN_KEY: {"qft": {"data": RSA, "exponent": RSA}}}
    req = request._build_request(AF_PP, provider=providers["AfPp2048"], full_run=sel, **_request_args(AF_PP))
    assert [(p["board"], p["delta"]) for p in req["priced"]] == [("pp", "1e-2"), ("full", "1e-2")]
    run = req["priced"][1]["panel"]["fullRun"]
    assert "qft" not in run and sorted(run["afBand"]["families"]) == ["data", "exponent"]
    with pytest.raises(ValueError, match="R:shave-design"):
        request._build_request(AF_PP, provider=providers["AfPp2048"],
                               full_run={"schema": frd.SELECTION_SCHEMA, frd.DESIGN_KEY: {"modmul": "quotientStream"}},
                               **_request_args(AF_PP))
    # K4: a catalytic family reaches the full panel as the kick form of its twiddles
    req = request._build_request(AF_PP, provider=providers["AfPp2048"],
                                 full_run={"schema": frd.SELECTION_SCHEMA,
                                           frd.DESIGN_KEY: {"qft": {"data": {"backend": "catalytic", "target": "exact"}}}},
                                 **_request_args(AF_PP))
    full = [p for p in req["priced"] if p["board"] == "full"][0]["panel"]["fullRun"]
    assert full["afKick"]["scopes"] == {"qftData": {"form": "b2r", "mstar": "auto"}} and full["afKick"]["qubitsStatus"] == "derived"


# ------------------------------------------------------------------------------------------------ lane B: flag-carry, cuts

CUTS_T = {"schema": "forshor.hybrid-approx-ct/v2", **{k: {"cut": "truncated", "t": 40}
                                                      for k in ("t1", "t2", "t5", "wide", "carry", "accum", "low")}}
CUTS_LC = {"schema": "forshor.hybrid-approx-ct/v2", "t1": {"cut": "leading_bit", "t": 40}, "t2": {"cut": "classic", "t": 45}}


def _variant(eng, step3=None, cuts=None):
    from export_v2 import shave_provider as sp
    pp = sp.ShavedProvider(eng.tables.Policy.from_json(AF_PP))
    pp.set_hybrid(step3=step3, cuts=cuts)
    return pp


@pytest.mark.parametrize("readout, q", [("semiclassical", 4399), ("coherent", 8495)])
def test_the_flag_carry_step3_keeps_q_and_drops_two_wide_transforms(providers, eng, readout, q):
    plain = providers["AfPp2048"].hybrid(DELTA, readout)
    pp = _variant(eng, step3="flag_carry")
    h = pp.hybrid(DELTA, readout)
    assert (h["qubits"], h["qubitsMixedFallback"]) == (q, q + 1) and h["hybridStep3"] == "flag_carry"
    wide = [r for r in h["census"] if r["slot"] == "cmpWide"]
    assert sum(r["perRound"] for r in wide) == 2 and h["T"] < plain["T"]
    assert h["ops"]["CNOT"] == 0 and h["ops"]["phase_gradient"] == [{"n": 2050, "calls": 1}]
    assert providers["AfPp2048"].hybrid(DELTA, readout) == plain               # the default's cache is untouched
    kw = {"measured": True} if readout == "semiclassical" else {}
    row = _row(pp, _views(pp, ["full"], hybrid=True, **kw)["full"])
    assert row["qubits"] == q and math.isclose(row["T"], h["T"], rel_tol=1e-15)


def test_the_borrowed_helper_and_no_cuts_are_the_default(providers, eng):
    pp = _variant(eng, step3="borrowed_helper", cuts=None)
    assert json.dumps(pp.hybrid(DELTA), sort_keys=True) == json.dumps(providers["AfPp2048"].hybrid(DELTA), sort_keys=True)


@pytest.mark.parametrize("step3", [None, "flag_carry"])
@pytest.mark.parametrize("readout, q", [("semiclassical", 4399), ("coherent", 8495)])
def test_approximate_ct_cuts_are_priced_with_lean_s_ledger(providers, eng, step3, readout, q):
    from fractions import Fraction
    from export_v2 import comparator_overlay as co, shave_provider as sp
    plain = _variant(eng, step3=step3).hybrid(DELTA, readout)
    h = _variant(eng, step3=step3, cuts=CUTS_T).hybrid(DELTA, readout)
    assert h["qubits"] == q and h["T"] < plain["T"] and h["rotations"] < plain["rotations"]
    led = h["cutLedger"]
    d, w = 2048, 2347
    want = sp.cut_allowance_w(CUTS_T, step3 == "flag_carry", d, w)
    assert Fraction(led["perRound"]) == want == sum((r["perRound"] * co.row_bound(r) for r in h["census"] if co.row_cut(r)),
                                                    Fraction(0))
    assert Fraction(led["total"]) == 4095 * want and led["formula"].startswith("cut(t1,w) + 2 cut(t2,d+1)")
    assert Fraction(led["total"]) + h["rotations"] * Fraction(h["eps"]) <= Fraction(1, 2) * Fraction("1e-2")
    assert {r["template"] for r in h["census"] if r["family"] in ("work", "data")} == {"approx_qft"}
    assert {r["template"] for r in h["census"] if r["slot"] == "cmpLowM"} == {"scaled_qft"}        # a = -M stays exact


def test_the_leading_bit_and_classic_cuts_are_direct_cphase_plans(eng):
    from export_v2 import aqft_overlay, shave_law, shave_provider as sp
    pp = _variant(eng, cuts=CUTS_LC)
    h = pp.hybrid(DELTA)
    rows = {r["slot"]: r for r in h["census"]}
    assert rows["qft1"]["template"] == "leading_qft" and rows["qft2"]["template"] == "classic_qft"
    lead = sp.hybrid_row_census(pp, rows["qft1"])
    assert lead["CP"] == sum(m * min(lo, 40) * min(hi, 40) for (lo, hi), m in shave_law.ct_twiddles(2347).items())
    assert sp.hybrid_row_census(pp, rows["qft2"])["CP"] == aqft_overlay.trunc_cp_count(2049, 45)
    assert h["qubits"] == 4399


def test_a_cut_ledger_over_the_pool_and_a_cut_without_the_hybrid_are_refused(providers, eng):
    over = {"schema": "forshor.hybrid-approx-ct/v2", **{k: {"cut": "truncated", "t": 20} for k in ("t1", "t2", "t5")}}
    with pytest.raises(ValueError, match=r"cut ledger .*\(R:shave-hybrid, Shor.IR.HRSHybrid.Shave.cutLedgerFits\)"):
        _variant(eng, cuts=over).hybrid(DELTA)
    pp = _variant(eng, cuts=CUTS_T)
    with pytest.raises(ValueError, match="R:shave-hybrid"):
        _views(pp, ["full"], measured=True)                                   # J5 has no hybrid transforms to cut
    with pytest.raises(ValueError, match="R:hybrid-approx-ct"):
        _variant(eng, cuts={"schema": "forshor.hybrid-approx-ct/v2", "lowM": {"cut": "truncated", "t": 4}})
    with pytest.raises(ValueError, match="unknown hybrid Step 3"):
        _variant(eng, step3="leafY")


@pytest.mark.parametrize("step3, cuts, readout, theorem, certificate", [
    ("flag_carry", None, "semiclassical", "afFlagPeak2048_shaved", "afFlagHybrid_measured_correct"),
    ("flag_carry", None, "coherent", "afFlagHybrid_coherent_peak2048", "afFlagHybrid_coherent_correct"),
    (None, CUTS_T, "semiclassical", "afCutPeak2048_shaved", "afCutHybrid_measured"),
    ("flag_carry", CUTS_T, "coherent", "afCutHybrid_coherent_peak2048", "afCutHybrid_coherent"),
])
def test_the_variant_s_label_and_certificate_are_lane_b_s(step3, cuts, readout, theorem, certificate):
    from export_v2 import shave_ir
    variant = shave_ir.hybrid_variant(step3, cuts)
    label = {**V2_LABEL_HYBRID, "theorem": f"Shor.IR.HRSHybrid.ShaveCert.{theorem}",
             "qubits": 4399 if readout == "semiclassical" else 8495,
             "lean_qubits": 4399 if readout == "semiclassical" else 8495}
    q = label["qubits"]
    cert = f"Shor.IR.HRSHybrid.ShaveCert.{certificate}"
    assert shave_ir.full_circuit_check(label, readout, "hybrid", q, certificate=cert, variant=variant) is None
    # the plain hybrid's label or certificate is not the variant's, and the variant's is not the plain hybrid's
    plain = {**label, "theorem": "Hybrid.AFProvider.afPeak2048_shaved" if readout == "semiclassical"
             else "Shor.IR.HRSHybrid.ShaveCert.afHybrid_coherent_peak2048"}
    assert "R:shave-full-circuit" in shave_ir.full_circuit_check(plain, readout, "hybrid", q, variant=variant)
    assert "R:shave-full-circuit" in shave_ir.full_circuit_check(label, readout, "hybrid", q, variant="plain")
    assert "R:shave-full-circuit" in shave_ir.full_circuit_check(
        plain, readout, "hybrid", q, certificate=cert, variant="plain")


V2_LABEL_HYBRID = {"design": "HRS-PP-hybrid comparator", "convention": "board", "scope": "n = 2048"}


# ------------------------------------------------------------------------------------------------ lane Q: quotient-stream W1

def test_the_quotient_stream_board_is_the_ranked_price_of_its_panel(providers):
    """Lane Q's view carries `full.quotient`; the panel must carry it and rank it (M6j: without the pass-through the panel
    ranked J5's measured readout, 8,799)."""
    pp = providers["AfPp2048"]
    view = _views(pp, ["full"], measured=True, design={"quotient": "quotient-exact"})["full"]
    row = _row(pp, view)
    assert row["qubits"] == 4412 and math.isclose(row["T"], 2.953e13, rel_tol=1e-3)
    assert view["shave"]["circuit"] == "quotient" and view["shave"]["qubitsStatus"] == "lean-certified"    # DL18 (P-Q4)
    with pytest.raises(ValueError, match="R:shave-design"):
        _views(pp, ["full"], measured=True, design={"quotient": "quotient-teleported"})        # not a profile
    with pytest.raises(ValueError, match="R:shave-design"):
        _views(pp, ["full"], design={"quotient": "quotient-exact"})                   # the coherent readout
    with pytest.raises(ValueError, match="R:shave-design"):
        _views(pp, ["full"], measured=True, hybrid=True, design={"quotient": "quotient-exact"})


# ------------------------------------------------------------------------------------------------ lane B: kick-form PTP, driver

PRIM = {b: {"schema": "forshor.primitive-selection/v1", "scope": "ptp", "backend": b} for b in ("catalytic-b2", "adaptive-b3")}
#: (Q, b) per policy and backend; AfPtp2048 = lane B's KickCensus figures (158,468,338 sites, 4,388,157 ANDs, W = 38)
PTP_KICK = {("AfPtp2048", "catalytic-b2"): (6215, 38), ("RefPtp2048", "catalytic-b2"): (6219, 40)}   # lane B agrees (DL13)


def test_the_kick_form_ptp_census_is_lane_b_s(eng):
    from export_v2 import shave_kick, shave_provider as sp
    pt = sp.ShavedPTPProvider(eng.tables.Policy.from_json(PTP_POLICIES["AfPtp2048"]))
    c = shave_kick.ptp_census(pt.tbands, pt.pbands, N)
    assert (c["SITE"], c["AND"], c["TOF"]) == (158468338, 4388157, LAW_PTP["AfPtp2048"]["TOF"])
    k = shave_kick.price_ptp(pt.tbands, pt.pbands, N, "b2u")
    assert (k["b"], k["qubits"]) == (38, 6215) and float(Fraction_(k["rounding"])) == pytest.approx(1.811e-3, rel=1e-3)
    # the printed block: agrees; any field off by one refuses
    block = {"schema": "forshor.shave-kick/v1", "board": "ptp", "forms": {"product": "b2u"}, "W": 38,      # Lean's wire name
             "transient": {"host": "fresh", "qubit": 6214},
             "census": {"sites": 158468338, "and": 4388157, "toffoli": c["TOF"]}, "qubits": {"Q": 6215}}
    assert shave_kick.check_ptp_document(block, pt.tbands, pt.pbands, N, "b2u")["verified"]
    # the display label (cross19: never printed) and another form are refused, as is any field off by one
    for key, bad in (("forms", {"product": "AF-B2u"}), ("forms", {"product": "b2r"}), ("W", 37), ("qubits", {"Q": 6216}),
                     ("census", {**block["census"], "and": 4388158})):
        with pytest.raises(ValueError, match="disagrees"):
            shave_kick.check_ptp_document({**block, key: bad}, pt.tbands, pt.pbands, N, "b2u")


def Fraction_(s):
    from fractions import Fraction
    return Fraction(s)


@pytest.mark.parametrize("name, backend", sorted(PTP_KICK))
def test_the_ptp_kick_primitives_are_priced_and_ranked(eng, name, backend):
    from export_v2 import mapping, pricing, shave_kick, shave_provider as sp
    pt = sp.ShavedPTPProvider(eng.tables.Policy.from_json(PTP_POLICIES[name]))
    view = pricing.price_views(pt, "x", "1e-2", ["ptp"], primitive=PRIM[backend])["ptp"]
    price = mapping.standalone_price_of(pt.panel(view, board="ptp", epoch="e", row_id="r" * 44, delta="1e-2",
                                                 verification={}))
    q, b = PTP_KICK[(name, backend)]
    assert price["qubits"] == q and view["shave"]["kick"]["b"] == b
    assert view["primitive"]["rankedTKind"] == ("deterministic" if backend == "catalytic-b2" else "expectedAdaptive")
    sh = view["shave"]
    assert sh["tStrict"] == price["T"] + sh["kick"]["sites"]
    # PREAUDIT m1 (owner ruling 2026-12-13): AF-B2u's Q is ptpKick_peak's bound; AF-B3 is outside it (f != .b3)
    status = "lean-certified-upper-bound" if backend == "catalytic-b2" else "derived"
    assert (sh["qubitsStatus"], sh["qubitsStrict"], sh["label"]) == (status, q + 1, shave_kick.LABEL + shave_kick.LABEL_T)
    if backend == "catalytic-b2":
        assert sh["qubitsBound"]["theorem"] == "Shor.PTP.AF.PTPKick.ptpKick_peak" and sh["qubitsBound"]["Q"] == q
        assert sh["qubitsBound"]["label"] == f"Lean-certified upper bound: Q \u2264 {q:,} (Shor.PTP.AF.PTPKick.ptpKick_peak)"
    with pytest.raises(ValueError, match="R:shave-primitive"):
        pricing.price_views(pt, "x", "1e-2", ["ptp"], primitive=PRIM[backend], leaf=_mf())
    # adaptiveB3 ranks on the triple board too: the AF-B3 kick form, priced, with its kind on the row
    b3 = pricing.price_views(pt, "x", "1e-2", ["ptp"], primitive=PRIM["adaptive-b3"])["ptp"]
    assert b3["primitive"]["backend"] == "adaptive-b3"
    assert b3["primitive"]["rankedTKind"] == "expectedAdaptive"
    assert b3["primitive"]["tExpectedAdaptive"] == b3["primitive"]["rankedT"] > 0
    assert b3["shave"]["kick"]["form"] == shave_kick.FORM_LABEL["b3"] and b3["shave"]["kick"]["b"] is None
    # the probe measures and resets, so it keeps no catalyst between sites
    assert b3["primitive"]["qubits"] < view["primitive"]["qubits"]
    assert b3["shave"]["tStrict"] == b3["primitive"]["rankedT"]


def test_the_driver_beside_the_hybrid_is_bound_as_its_cuts(eng):
    import intake_v2
    from export_v2 import shave_provider as sp
    pp = sp.ShavedProvider(eng.tables.Policy.from_json(AF_PP))
    merged = {"schema": "forshor.hybrid-approx-ct/v2", "t1": {"cut": "leading_bit", "t": 40}, "t5": {"cut": "leading_bit", "t": 40}}
    driver = {"schema": "forshor.aqft-driver/v1", "work": {"choice": "directCT", "t": 40}}
    block = {"submitted_aqft_driver": driver, "submitted_hybrid_approx_ct": merged,
             "cut_ledger": {"declaration": merged}}
    src = ("namespace PolicySubmission\n\ndef submittedComparator : Shor.ComparatorChoice := .hrsPPHybrid\n"
           "def submittedAqftDriver : Shor.AqftDriver := { work := .directCT 40 }\n\nend PolicySubmission\n")
    try:
        intake_v2.bind_shave_hybrid_options(pp, block, src)
    except intake_v2.Refused as error:            # the driver's compiled shape is aqft_overlay's: report it, never pass silently
        pytest.fail(str(error))
    assert pp.hybrid_variant == "cut" and pp.hybrid(DELTA)["qubits"] == 4399
    with pytest.raises(intake_v2.Refused, match="R:shave-hybrid"):
        intake_v2.bind_shave_hybrid_options(pp, {**block, "submitted_hybrid_approx_ct": {**merged, "t1": {"cut": "truncated", "t": 40}},
                                                 "cut_ledger": {"declaration": {**merged, "t1": {"cut": "truncated", "t": 40}}}}, src)


# ------------------------------------------------------------------------------------------------ lane Q: the kick labels

#: lane Q's hand-off (`lanes/Q/kick_labels.json`, Lean `AF.Quotient.Kick`): (Q, W, g, m*, kicked sites, T) at AfPp2048
QUOTIENT_KICK = {
    "quotient-catalytic": (4490, 46, 4, 19, 1247599080, 25246770928071.414),
    "quotient-banded-data-catalytic-work": (4488, 45, 4, 19, 600761070, 24461567258762.863),
    "quotient-fallback-data-catalytic-work": (4488, 45, 4, 19, 600761070, 24209365450689.656),
    "quotient-step2-fallback": (4490, 46, 4, 19, 1247599080, 23958067800493.863),
}


@pytest.mark.parametrize("label", sorted(QUOTIENT_KICK))
def test_the_quotient_kick_labels_price_at_lean_s_printed_figures(providers, label):
    from export_v2 import shave_quotient as SQ
    q, W, g, ms, sites, T = QUOTIENT_KICK[label]
    pp = providers["AfPp2048"]
    view = _views(pp, ["full"], measured=True, design={"quotient": label})["full"]
    row = _row(pp, view)
    qb = view["full"]["quotient"]
    assert (row["qubits"], qb["kick"]["W"], qb["kick"]["g"], qb["kick"]["mstar"], qb["kick"]["sites"]) == (q, W, g, ms, sites)
    assert math.isclose(row["T"], T, rel_tol=1e-12) and q == 4398 + W + max(14, W)
    fb = "fallback" in label
    sh = view["shave"]
    assert sh["label"] == SQ.KICK_LABEL + (", plus one measured ancilla" if fb else "") and "clean qubit" not in sh["label"]
    # DL18: the kick peak (P-Q5 C2) covers the profile's own scopes at 4 <= W <= 64 on the policy board; a profile with a
    # banded family (the banded-data and the fallback-data profiles) is derived (no theorem composes the banded QFTs)
    covered = label in ("quotient-catalytic", "quotient-step2-fallback")
    assert (sh["qubitsStrict"], sh["qubitsStatus"], qb["qubitsMixedFallback"]) == (
        q + 1, "lean-certified" if covered else "derived", q)
    assert qb["peakTheorem"] == ("Shor.AF.Quotient.quotientSemiclassicalKickPeak2048" if covered else None)
    # DL19 (cross19): P-Q5 C1 proves quotientSemiclassicalKickCorrect, on its premise familiesOnly and the exact-QFT circuit:
    # quotient-catalytic and quotient-step2-fallback (Step 2 un-kicked; cross19 #3); a banded profile is derived
    c1 = "Shor.AF.Quotient.quotientSemiclassicalKickCorrect"
    assert qb["certificate"] == (c1 if covered else "derived")
    # the kick block's certificate status (Q20c): a certified claim binds only to the price's own certificate
    stat = {"status": f"certified: {c1} : QuotientSemiclassicalKickCorrectStmt P (P-Q5 C1; ...)"}
    blk = {"params": {"W": W, "g": g, "mstar": ms}, "qubits": {"Q": q}, "certificate": stat}
    if covered:
        assert SQ.check_kick_document({"qubit_label": {"qubits": q}, "shave_kick_full_board": blk}, qb)["verified"]
    else:
        with pytest.raises(ValueError, match="certificate.status"):
            SQ.check_kick_document({"qubit_label": {"qubits": q}, "shave_kick_full_board": blk}, qb)
    under = {**blk, "certificate": {"status": "derived (not Lean-certified): stated, not proved"}}
    assert SQ.check_kick_document({"qubit_label": {"qubits": q}, "shave_kick_full_board": under}, qb)["verified"]
    printed = {"qubit_label": {"qubits": q}, "shave_kick_full_board": {"params": {"W": W, "g": g, "mstar": ms},
                                                                       "qubits": {"Q": q}}}
    assert SQ.check_kick_document(printed, qb)["verified"]
    with pytest.raises(ValueError, match="R:shave-ir"):
        SQ.check_kick_document({**printed, "shave_kick_full_board": {"params": {"W": W - 1, "g": g, "mstar": ms},
                                                                     "qubits": {"Q": q}}}, qb)


def test_a_kick_leaf_or_primitive_beside_a_quotient_profile_charges_controlled_sites(providers):
    from export_v2 import phase_leaf
    pp = providers["AfPp2048"]
    for profile in ("quotient-catalytic", "quotient-exact"):
        by_primitive = _views(pp, ["full"], measured=True, design={"quotient": profile}, primitive={"backend": "catalytic-b2"})
        by_leaf = _views(pp, ["full"], measured=True, design={"quotient": profile}, leaf=phase_leaf.Leaf("uniform"))
        q = by_leaf["full"]["full"]["quotient"]
        assert by_primitive["full"]["full"]["quotient"] == q
        assert q["kick"]["steps"] and q["kick"]["AND"] > 0
        assert q["qubits"] == 4399 + q["kick"]["catalyst"] + max(14, 2 + q["kick"]["carries"])


@pytest.mark.parametrize("cuts, flag, ledger", [
    # lane B's figures (FROM_B_subs_2026-12-12): PP-17c (flag, t2 leadingBit 8, wide 8, low 8) 4,095 x 12; PP-19h (work classic
    # 8 -> t1 = t5) 4,095 x 4; PP-17 (t1 truncated 8) 4,095 x 2
    ({"schema": "forshor.hybrid-approx-ct/v2", "t2": {"cut": "leading_bit", "t": 8}, "wide": {"cut": "truncated", "t": 8},
      "low": {"cut": "truncated", "t": 8}}, "flag_carry", "49140+ (= 4095 rounds x cutAllowanceW 12/1)"),
    ({"schema": "forshor.hybrid-approx-ct/v2", "t1": {"cut": "classic", "t": 8}, "t5": {"cut": "classic", "t": 8}}, None,
     "16380+ (= 4095 rounds x cutAllowanceW 4/1)"),
    ({"schema": "forshor.hybrid-approx-ct/v2", "t1": {"cut": "truncated", "t": 8}}, None,
     "8190+ (= 4095 rounds x cutAllowanceW 2/1)"),
])
def test_a_cut_ledger_over_the_pool_is_refused_with_lean_s_message(eng, cuts, flag, ledger):
    from export_v2 import shave_provider as sp
    with pytest.raises(ValueError) as refused:
        _variant(eng, step3=flag, cuts=cuts).hybrid(DELTA)
    assert str(refused.value) == sp.CUT_LEDGER_REFUSAL.split("{floor}")[0] + ledger + sp.CUT_LEDGER_REFUSAL.split("{den})")[1]


#: lane Q's BOARDS_Q15 (Lean `AF.Quotient.Kick.choose P t` per board, `Emit/Tests/ShaveQuotientKickBoards.lean`): (Q, W, g, m*,
#: kicked sites) on RefPp2048 and on the tree template (tree_route/fixtures/ref_mixed.json, TreePolicySubmission's)
QUOTIENT_KICK_BOARDS = {
    ("RefPp2048", "quotient-catalytic"): (4488, 45, 3, 20, 1837729530),
    ("RefPp2048", "quotient-banded-data-catalytic-work"): (4488, 45, 4, 19, 616354830),
    ("RefPp2048", "quotient-fallback-data-catalytic-work"): (4488, 45, 4, 19, 616354830),
    ("RefPp2048", "quotient-step2-fallback"): (4488, 45, 3, 20, 1837729530),
    ("tree", "quotient-catalytic"): (4490, 46, 4, 19, 16870130550),
    ("tree", "quotient-banded-data-catalytic-work"): (4488, 45, 4, 19, 9231391260),
    ("tree", "quotient-fallback-data-catalytic-work"): (4488, 45, 4, 19, 9231391260),
    ("tree", "quotient-step2-fallback"): (4490, 46, 4, 19, 16870130550),
}


@pytest.mark.parametrize("board, label", sorted(QUOTIENT_KICK_BOARDS))
def test_the_quotient_kick_labels_price_at_lean_s_figures_on_every_board(providers, board, label):
    from export_v2 import shave_provider as sp, shave_quotient as SQ
    if board == "tree":
        raw = json.loads((EVALUATION / "tree_route" / "fixtures" / "ref_mixed.json").read_text())["raw"]
        pp = sp.ShavedTreeProvider.of_raw(raw)
    else:
        pp = providers[board]
    r = SQ._shave_quotient(pp, DELTA, profile=label)
    k = r["kick"]
    assert (r["qubits"], k["W"], k["g"], k["mstar"], k["sites"]) == QUOTIENT_KICK_BOARDS[(board, label)]
    assert r["qubits"] == 4398 + k["W"] + max(14, k["W"])


# ------------------------------------------------------------------------------------------------ upstream #101: signedProduct

#: Lean af/build15 fa7b8257e (`build_scope/build15/SIGNED_PRODUCT_FIGURES.md`, cells PP-30a... / PP-30r... / T-16...): the
#: ranked Q with the leaf, (pp, J5 semiclassical, J5 coherent, hybrid measured, hybrid coherent)
SP_Q = {"AfPp2048": (4155, 8885, 12979, 4486, 8582), "RefPp2048": (4141, 8875, 12969, 4476, 8570)}
#: (top leaf w, its live offset, K) per row, as the figures file prints them
SP_TOP = {"AfPp2048": ((29, 0, 0), (43, 2, 3), (43, 2, 3), (43, 0, 0), (43, 2, 2)),
          "RefPp2048": ((22, 0, 0), (38, 2, 3), (38, 2, 3), (38, 0, 0), (38, 0, 2))}
SP_CASES = (("pp", {}), ("full", {"measured": True}), ("full", {}), ("full", {"measured": True, "hybrid": True}),
            ("full", {"hybrid": True}))


@pytest.mark.parametrize("name", sorted(SP_Q))
def test_the_signed_product_leaf_adds_what_its_leaves_raise_the_peak_by(providers, name):
    from export_v2 import mapping, pricing, shave_signed_product as ssp, signed_product_leaf as spl
    pp = providers[name]
    for (board, kw), q, (w, live, K) in zip(SP_CASES, SP_Q[name], SP_TOP[name]):
        plain = pricing.price_views(pp, "x", "1e-2", [board], **kw)[board]
        view = pricing.price_views(pp, "x", "1e-2", [board], leaf=spl.SignedProductLeaf(), **kw)[board]
        price = (_row(pp, view) if board == "full" else mapping.standalone_price_of(_panel(pp, view, board)))
        base = (_row(pp, plain) if board == "full" else mapping.standalone_price_of(_panel(pp, plain, board)))
        assert (price["qubits"], price["T"]) == (q, base["T"]), (board, kw)        # T: the printed circuit's
        sh = view["shave"]
        b = sh["signedProductLeaf"]
        assert (b["qubits"], b["leaf"]["lx"], b["liveOffset"], b["peakWindow"]) == (q - base["qubits"], w, live, K)
        assert b["charge"] == 2 * w + 1 and sh["qubitsStatus"] == "derived" and sh["qubitsStrict"] == q + 1
        assert sh["label"].endswith(", " + ssp.chip({"k": b["qubits"], "c": b["charge"], "lx": w, "lz": w, "live": live,
                                                     "K": K}))


def test_the_signed_product_chip_is_lean_s():
    from export_v2.shave_signed_product import chip
    assert chip({"k": 86, "c": 87, "lx": 43, "lz": 43, "live": 2, "K": 3}) == \
        "plus 86 clean qubits (signedProduct leaf, w = 43: 2w + 1 = 87, run 1 below the board's peak)"
    assert chip({"k": 87, "c": 87, "lx": 43, "lz": 43, "live": 0, "K": 0}) == \
        "plus 2w + 1 = 87 clean qubits (signedProduct leaf, w = 43)"


def test_the_template_tree_s_signed_product_charges_are_lean_s():
    import json
    from pathlib import Path
    from export_v2 import shave_provider as sp, shave_signed_product as ssp
    raw = json.loads((Path(__file__).resolve().parents[2] / "tree_route" / "fixtures" / "ref_mixed.json").read_text())["raw"]
    pt = sp.ShavedTreeProvider.of_raw(raw)
    assert ssp.product_top(pt, N)["k"] == 1363                                     # T-16...: shave_tree, w = 681
    got = {(ro, h): ssp.run_top(pt, ro, h) for ro in ("coherent", "semiclassical") for h in (False, True)}
    assert {k: (v["k"], v["lx"], v["live"], v["K"]) for k, v in got.items()} == {
        ("coherent", False): (1560, 781, 0, 3), ("semiclassical", False): (1560, 781, 0, 3),   # T-16 / T-16m
        ("coherent", True): (1363, 682, 0, 2), ("semiclassical", True): (1365, 682, 0, 0)}     # T-16h / T-16hm


def test_the_signed_product_label_is_held_to_the_run_s_charge():
    from export_v2 import shave_ir
    label = {"design": "J5", "theorem": "Shor.PhaseProductLowerer.ReferenceAF.j5SemiclassicalPeak2048", "lean_qubits": 8799,
             "qubits": 8799 + 86, "signed_product_leaf": {"qubits": 86, "charge": 87, "leaf": {"lx": 43, "lz": 43},
                                                          "live_offset": 2, "peak_window": 3}}
    assert shave_ir.full_circuit_check(label, "semiclassical", "scratch", 8799, signed_charge=86) is None
    assert "charge is 86" in shave_ir.full_circuit_check(label, "semiclassical", "scratch", 8799, signed_charge=87)
    assert "charge is None" in shave_ir.full_circuit_check({**label, "signed_product_leaf": None, "qubits": 8799},
                                                           "semiclassical", "scratch", 8799, signed_charge=86)


def test_the_signed_product_leaf_is_refused_on_the_ptp_board(eng):
    from export_v2 import pricing, shave_provider as sp, shave_signed_product as ssp, signed_product_leaf as spl
    pt = sp.ShavedPTPProvider(eng.tables.Policy.from_json(PTP_POLICIES["AfPtp2048"]))
    with pytest.raises(ValueError) as e:
        pricing.price_views(pt, "x", "1e-2", ["ptp"], leaf=spl.SignedProductLeaf())
    assert str(e.value) == ssp.PTP_REFUSAL                                           # Lean's `leaf_ptp`, word for word


# ------------------------------------------------------------------- COMPAT #18: the approximate-QFT driver beside J5 (B16)

AQ = "forshor.aqft-driver/v1"
#: Lean build 16 (`ShaveMenuPilot`, `ShaveJ5AqftDocTests`): the cells, their readout, Q (J5's) and the printed allowance
DRIVER_CELLS = {
    "PP-19j": ({"work": ("directCT", 40), "dataCarry": ("directCT", 40), "scratch": ("directCT", 40)}, "coherent", 12893,
               "17605e-9"),
    "PP-19jm": ({"scratch": ("directCT", 40)}, "semiclassical", 8799, "11799e-9"),
    "PP-19a": ({"work": ("arithmeticCT", 40)}, "coherent", 12893, "2903e-9"),
    "PP-19as": ({"scratch": ("arithmeticCT", 40)}, "coherent", 12893, "11799e-9"),
}
#: this route's ranked T (a regression pin: the driver's census patch, one division of the pool)
DRIVER_T = {"AfPp2048": {"PP-19j": 19080046574470, "PP-19jm": 25442819495269, "PP-19a": 41659400222156,
                         "PP-19as": 25701486482798},
            "RefPp2048": {"PP-19j": 28257348884616, "PP-19jm": 34414016502758, "PP-19a": 55191528001844,
                          "PP-19as": 34601691282361}}


def _driver(roles):
    return {"schema": AQ, **{r: {"choice": c, ("m" if c == "classic" else "t"): p} for r, (c, p) in roles.items()}}


@pytest.mark.parametrize("name", sorted(POLICIES))
def test_the_j5_driver_keeps_j5_s_q_and_lowers_t(providers, name):
    from export_v2 import pricing
    pp = providers[name]
    for cell, (roles, readout, q, allowance) in DRIVER_CELLS.items():
        kw = {"measured": True} if readout == "semiclassical" else {}
        plain = _row(pp, pricing.price_views(pp, "x", "1e-2", ["full"], **kw)["full"])
        view = pricing.price_views(pp, "x", "1e-2", ["pp", "full"], aqft=_driver(roles), **kw)
        price = _row(pp, view["full"])
        assert price["qubits"] == plain["qubits"] == q, cell
        assert price["T"] < plain["T"] and abs(price["T"] - DRIVER_T[name][cell]) < 1, cell
        blk = view["full"]["full"]["afAqft"]
        assert blk["budget"]["allowanceUpper"] == allowance and blk["readout"] == readout
        assert [(r["role"], r["width"], r["calls"]) for r in blk["roles"]] == [
            (r, {"work": 2347, "dataCarry": 2049, "scratch": 4398}[r], {"scratch": 16380}.get(r, 8190)) for r in
            ("work", "dataCarry", "scratch") if r in roles]
        # DL18: j5AqftR_peakA covers every role choice, but bounds the core by J5's core only; owner ruling 2026-12-13
        # (PREAUDIT m1): derived until a named theorem composes it with J5's peak theorem
        assert view["full"]["shave"]["qubitsStatus"] == "derived" and blk["qubitsStatus"] == "derived", cell
        assert "no named theorem composes" in blk["qubitsStatusReason"] and "qubitsBound" not in view["full"]["shave"]
        assert blk["peakTheorem"] == "Hybrid.J5Aqft.j5AqftR_peakA"
        # the PhaseProduct board is the plain one
        assert _panel(pp, view["pp"], "pp")["shave"] == _panel(pp, pricing.price_views(pp, "x", "1e-2", ["pp"])["pp"],
                                                               "pp")["shave"], cell


def test_the_j5_driver_s_printer_refusals_are_lean_s(providers):
    from export_v2 import pricing, phase_leaf, shave_aqft_driver as D
    pp = providers["AfPp2048"]
    with pytest.raises(ValueError) as e:
        pricing.price_views(pp, "x", "1e-2", ["full"], aqft=_driver({"work": ("classic", 8)}))
    assert str(e.value) == D.BUDGET_REFUSAL.format(floor=16380)
    # kick + driver is priced since lane Bpy's M1 #18 (test_shave_mixed_driver); a quotient profile beside it is not
    with pytest.raises(ValueError) as e:
        pricing.price_views(pp, "x", "1e-2", ["full"], aqft=_driver({"scratch": ("directCT", 40)}), measured=True,
                            design={"quotient": "quotient-exact"})
    assert str(e.value) == D.BESIDE_REFUSAL


def test_a_synthesis_only_design_beside_the_j5_driver_is_priced_on_the_driver_s_block(providers):
    # B20 (M1 group 3; .grow's aqft_expected composition): every rotation of the driver-patched census at the driver's eps,
    # re-rated by the method; Q J5's (Step 3 sets the peak: + 0 even under a measured method), derived without a label
    from export_v2 import expected_t, pricing
    pp = providers["AfPp2048"]
    drv = _driver({"scratch": ("directCT", 40)})
    alone = pricing.price_views(pp, "x", "1e-2", ["full"], aqft=drv, measured=True)["full"]
    for method in ("direct", "mixed_fallback", "fallback"):
        view = pricing.price_views(pp, "x", "1e-2", ["full"], aqft=drv, measured=True, fallback={"global": method})["full"]
        syn, exp = view["full"]["synthesis"], view["full"]["expected"]
        blk = alone["full"]["afAqft"]
        assert (syn["eps"], syn["tPerRotationRossSelinger"]) == (blk["eps"], blk["tPerRotation"]), method
        assert syn["sites"]["rest"]["rotations"] == blk["rotations"] and _row(pp, view)["qubits"] == 8799, method
        rate = syn["sites"]["rest"]["tPerRotation"]
        assert abs(exp["T"] - (blk["T"] + blk["rotations"] * (rate - blk["tPerRotation"]))) <= 1e-9 * exp["T"], method
        assert view["shave"]["qubitsStatus"] == "derived", method


def test_a_rotations_leaf_beside_the_j5_driver_is_priced_on_its_pool(providers):
    from export_v2 import pricing, phase_leaf
    pp = providers["AfPp2048"]
    drv = _driver({"scratch": ("directCT", 40)})
    alone = pricing.price_views(pp, "x", "1e-2", ["full"], aqft=drv, measured=True)["full"]
    view = pricing.price_views(pp, "x", "1e-2", ["full"], aqft=drv, measured=True,
                               leaf=phase_leaf.Leaf("rotations", method="direct"))["full"]
    leaf = view["full"]["leaf"]
    assert leaf["params"]["baseT"] == alone["full"]["afAqft"]["T"] and leaf["ledger"]["closes"]
    assert leaf["ledger"]["pool"] == alone["full"]["afAqft"]["budget"]["synthesisBudget"]
    assert _row(pp, view)["qubits"] == 8799


def test_the_printed_driver_record_is_held_to_the_price(providers):
    from export_v2 import pricing, shave_aqft_driver as D
    pp = providers["AfPp2048"]
    blk = pricing.price_views(pp, "x", "1e-2", ["full"], aqft=_driver({"scratch": ("directCT", 40)}),
                              measured=True)["full"]["full"]["afAqft"]
    rec = {"schema": D.RECORD_SCHEMA, "pool": "1/200", "allowance_upper": "11799e-9",
           "certificate": "Hybrid.J5Aqft.j5AqftR_measured",
           "roles": [{"role": "scratch", "family": "scratch", "choice": {"choice": "directCT", "t": 40}, "width": 4398,
                      "calls": 16380, "template": "leading_qft",
                      # audit/entry20 #4 (Bpy 0006): the per-call bound and its rule are part of the bound record
                      "bound_per_call_upper": "1e-9", "bound_rule": "ctBound"}]}
    assert D.check_record(rec, blk, "semiclassical") is None
    nob = {**rec, "roles": [{k: v for k, v in rec["roles"][0].items() if k != "bound_per_call_upper"}]}
    assert "bound per call" in D.check_record(nob, blk, "semiclassical")
    assert "allowance" in D.check_record({**rec, "allowance_upper": "11800e-9"}, blk, "semiclassical")
    bad = {**rec, "roles": [{**rec["roles"][0], "calls": 8190}]}
    assert "roles" in D.check_record(bad, blk, "semiclassical")
    assert "choice" in D.check_record({**rec, "roles": [{**rec["roles"][0], "choice": {"choice": "directCT", "t": 41}}]},
                                      blk, "semiclassical")


def test_the_core_twin_s_shave_routing_refusal_runs_the_original():
    import sys
    from pathlib import Path
    sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "scripts"))
    from tree_copy import misrouted
    assert misrouted(2, "forshor_policy_submission_core: the ancilla-free J5 document with the approximate-QFT driver is "
                        "printed by forshor_policy_submission (it needs ApproxQFT's bound)")
    assert not misrouted(3, "printed by forshor_policy_submission") and not misrouted(2, "something else")


def test_a_printed_signed_product_block_is_held_to_the_priced_charge():
    from export_v2.shave_signed_product import check_printed
    ch = {"k": 86, "c": 87, "lx": 43, "lz": 43, "live": 2, "K": 3}
    printed = {"qubits": 86, "charge": 87, "leaf": {"lx": 43, "lz": 43}, "live_offset": 2, "peak_window": 3, "rule": "r"}
    assert check_printed(printed, ch, "qubit_label") is None and check_printed(None, None, "x") is None
    assert "prices" in check_printed({**printed, "qubits": 87}, ch, "qubit_label")          # the pre-fa7b8257e +87
    assert "prices" in check_printed({**printed, "live_offset": 0}, ch, "qubit_label")
    assert "no signed-product leaf" in check_printed(printed, None, "pp_qubit_label")
    assert check_printed(None, ch, "qubit_label") is not None


# ------------------------------------------------- #101 on the template policy (PolicyTemplate; af/build15 657981bb5 prints)

TEMPLATE = Path(__file__).resolve().parent / "data" / "shave" / "template_b15"
#: SIGNED_PRODUCT_FIGURES.md / HANDOVER_SUBS_TEMPLATE.md: (cell, pricing keywords, run Q); the product is 4,121 (w 12)
TEMPLATE_CELLS = (("PP-30", {}, 12919), ("PP-30m", {"measured": True}, 8825), ("PP-30h", {"hybrid": True}, 8522),
                  ("PP-30hm", {"measured": True, "hybrid": True}, 4426))


@pytest.mark.parametrize("cell, kw, q", TEMPLATE_CELLS)
def test_the_template_policy_s_signed_product_cells_are_lean_s_printed_documents(eng, cell, kw, q):
    import json
    from export_v2 import mapping, pricing, shave_ir, shave_provider as sp, signed_product_leaf as spl
    pp = sp.ShavedProvider(eng.tables.Policy.from_json(json.loads((TEMPLATE / "template_pp.policy.json").read_text())))
    doc = json.loads((TEMPLATE / f"shave_template_{cell}.json").read_text())
    pp.ir_agreement = shave_ir.check(doc, pp, roots=[(False, N, N), (True, N, N)])
    v = pricing.price_views(pp, "x", "1e-2", ["pp", "full"], leaf=spl.SignedProductLeaf(), **kw)
    full, prod = _row(pp, v["full"]), mapping.standalone_price_of(_panel(pp, v["pp"], "pp"))
    assert (prod["qubits"], full["qubits"]) == (4121, q)
    assert v["full"]["shave"]["qubitsStrict"] == q + 1 == doc["qubit_label"]["qubits_strict"]
    assert v["full"]["shave"]["label"] == doc["qubit_label"]["label"]                # the chip, word for word
    assert v["pp"]["shave"]["signedProductLeaf"]["leaf"] == {"lx": 12, "lz": 12}
    # a print that disagrees is refused: the pre-fa7b8257e charge on the run's label
    bad = json.loads(json.dumps(doc))
    bad["qubit_label"]["signed_product_leaf"]["qubits"] += 1
    pp.ir_agreement = shave_ir.check(bad, pp, roots=[(False, N, N), (True, N, N)])
    with pytest.raises(ValueError, match="R:shave-full-circuit"):
        pricing.price_views(pp, "x", "1e-2", ["full"], leaf=spl.SignedProductLeaf(), **kw)


def test_a_kick_form_on_the_tree_hybrid_is_priced_derived_since_dl19(monkeypatch):
    # #27k: lifted at DL19 (7b07dd5fb; K2's tree kick certificates, peaks derived): the pricer prices the tree hybrid's kick
    # forms, Q derived; with the switch closed (a pre-DL19 pin) it refuses them by Lean's text
    import json
    from export_v2 import phase_leaf, pricing, shave_kick_scoped as sks, shave_provider as sp
    raw = json.loads((Path(__file__).resolve().parents[2] / "tree_route" / "fixtures" / "ref_mixed.json").read_text())["raw"]
    pt = sp.ShavedTreeProvider.of_raw(raw)
    kws = ({"primitive": {"schema": "forshor.primitive-selection/v1", "scope": "pp", "backend": "catalytic-b2"}},
           {"leaf": phase_leaf.Leaf("uniform")})
    for kw in kws:
        v = pricing.price_views(pt, "x", "1e-2", ["full"], measured=True, hybrid=True, **kw)["full"]
        assert v["shave"]["qubitsStatus"] == "derived" and "afKick" in v["full"]
    monkeypatch.setattr(sks, "TREE_HYBRID_KICK_OPEN", False)
    for kw in kws:
        with pytest.raises(ValueError) as e:
            pricing.price_views(pt, "x", "1e-2", ["full"], measured=True, hybrid=True, **kw)
        assert str(e.value) == sks.TREE_HYBRID_KICK_REFUSAL


def test_a_banded_family_beside_a_rotations_leaf_is_priced_on_the_banded_budget(providers):
    # COMPAT #15 (M6w; Lean DL18 prints it, derived): the leaf re-synthesises the banded run's phase-product rotations at the
    # banded run's tolerance, on its synthesis budget; Q the window rule's; the composition is derived
    from export_v2 import phase_leaf, pricing
    pp = providers["AfPp2048"]
    band = {"data": {"backend": "ross_selinger", "target": "approximate", "max_error": "25e-5"}}
    alone = pricing.price_views(pp, "x", "1e-2", ["full"], measured=True, design=band)["full"]
    for method, q in (("direct", 8799), ("fallback", 8799)):
        v = pricing.price_views(pp, "x", "1e-2", ["full"], measured=True, design=band,
                                leaf=phase_leaf.Leaf("rotations", method=method))["full"]
        b, lf = alone["full"]["readoutQft"], v["full"]["leaf"]
        assert lf["params"]["baseT"] == b["T"] and lf["ledger"]["pool"] == b["budget"]["synthesisBudget"]
        assert lf["ledger"]["closes"] and lf["params"]["runRotations"] == b["rotations"]
        assert _row(pp, v)["qubits"] == q and v["shave"]["qubitsStatus"] == "derived"
    with pytest.raises(ValueError, match="R:shave-design"):
        pricing.price_views(pp, "x", "1e-2", ["full"], measured=True, design=band, fallback={"global": "fallback"})


def test_the_ancilla_free_ptp_prices_on_general_points(eng):
    # #36 (upstream #99, M6w): a PhaseTripleProduct policy on general points (3 and -3; `ptp_general_support.nondyadic_policy`)
    # is priced on the AF route: P-AF6 is generic in the points (Q 3n = 6,144, Lean-certified); every point row has a +-1
    # entry, so the table shaves. A regression pin on T; Lean's printed document for such a policy is the lean lane's PTP-14
    # cell (open), so no document binds yet.
    from export_v2 import mapping, phase_leaf, pricing, shave_provider as sp
    nd = json.loads((Path(__file__).resolve().parent / "data" / "shave" / "nd_ptp_2048.policy.json").read_text())
    assert any(p in ("3", "-3") for b in nd["bands"] for p in b["point_order"])
    pt = sp.ShavedPTPProvider(eng.tables.Policy.from_json(nd))
    for kw, q, T, status in (({}, 6144, 236535677726.73196, "lean-certified-upper-bound"),
                             ({"leaf": phase_leaf.Leaf("rotations", method="fallback")}, 6145, 89892688614.04367, "derived")):
        v = pricing.price_views(pt, "x", "1e-2", ["ptp"], **kw)["ptp"]
        r = mapping.standalone_price_of(_panel(pt, v, "ptp"))
        assert (r["qubits"], v["shave"]["qubitsStatus"]) == (q, status) and math.isclose(r["T"], T, rel_tol=1e-12)


def test_live_pin_ships_every_label_theorem():
    """At the live pin (the local lift): the entry ships every theorem a label names."""
    from export_v2 import shave_provider as sp
    import scripts.ci.policy_source as ps
    entry = ps.SHAVE_PINS[ps.pinned_forshor_ref()]
    assert {t for v in sp.PROOF_LABELS.values() for t in v["theorems"]} <= set(entry["theorems"])
    assert sp.proof_record("pp", 4096, N)["label"] == "kernel-checked"


def test_catalytic_step4_on_hybrid_is_refused_in_shave_kick_scoped(providers):
    """Defense-in-depth: catalytic `step4` is invalid on `'hybrid'` (`BOARD_SCOPES['hybrid']` has no `step4` scope)
    while staying allowed on `'j5'`, and non-catalytic `step4` methods / default kick leaves on `'hybrid'` stay valid."""
    from export_v2 import phase_leaf, pricing, shave_kick_scoped as sks
    cat_step4 = {"step4": {"backend": "catalytic", "max_error": "1e-3"}}
    cat_step1_and_4 = {"step1": {"backend": "catalytic", "max_error": "1e-3"}, **cat_step4}
    for design in (cat_step4, cat_step1_and_4):
        with pytest.raises(ValueError, match="R:shave-hybrid"):
            sks.check_hybrid_step4("hybrid", design)
        with pytest.raises(ValueError, match="R:shave-hybrid"):
            sks.scopes_of(None, None, design, standalone=False, circuit="hybrid")
        with pytest.raises(ValueError, match="R:shave-hybrid"):
            sks.check_route("A", "hybrid", {}, design)
    # Controls: catalytic step4 on j5, non-catalytic step4 method on hybrid, and uniform/catalyticB2 leaf on hybrid
    assert sks.scopes_of(None, None, cat_step4, standalone=False, circuit="j5")["step4"] == ("b2r", 0)
    assert sks.scopes_of(None, None, {"step4": {"backend": "direct"}}, standalone=False, circuit="hybrid")["step4"] is None
    assert sks.scopes_of("catalytic-b2", None, None, standalone=False, circuit="hybrid")["hybridSite"] == ("b2u", sks.K.INF)
    assert sks.scopes_of(None, phase_leaf.Leaf("uniform"), None, standalone=False, circuit="hybrid")["hybridSite"] == ("b2u", sks.K.INF)
    # End-to-end through pricing.price_views on plain AF hybrid (no hybrid_cuts)
    pp = providers["AfPp2048"]
    with pytest.raises(ValueError, match="R:shave-hybrid"):
        pricing.price_views(pp, "x", "1e-2", ["full"], measured=True, hybrid=True, design=cat_step4)


def test_compat_02_route_refusal_cites_af_kick_route_doc(providers):
    """COMPAT-02 diagnostic clarity: B-route refusal cites AFKickRouteDoc.lean:91, not obsolete scaledRouteNeedsCatalytic."""
    from export_v2 import pricing, shave_kick_scoped as sks, shave_provider as sp
    want = "ForShor@183ae1ce:ForShor/Extensions/HRSHybrid/AFKickRouteDoc.lean:91"
    with pytest.raises(ValueError, match=r"R:shave-hybrid") as exc:
        sks.check_route("B-Y", "hybrid", {}, {})
    assert want in str(exc.value) and "scaledRouteNeedsCatalytic" not in str(exc.value)
    pp = sp.ShavedProvider(providers["AfPp2048"].policy, comparator="hybrid")
    pp.scaled_route = "B-ext"
    with pytest.raises(ValueError, match=r"R:shave-hybrid") as exc2:
        pricing.price_views(pp, "x", "1e-2", ["full"], measured=True, hybrid=True)
    assert want in str(exc2.value) and "scaledRouteNeedsCatalytic" not in str(exc2.value)
