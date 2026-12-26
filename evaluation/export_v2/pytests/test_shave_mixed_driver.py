"""M1 #18 (mixed): J5 + the approximate-QFT driver + kick forms, priced and bound (lane Bpy).

The fixtures `data/shave/dl19_mixed/*.json.gz` are DL19's own prints (`wb-frozen-DL19` `7b07dd5fb`, lane Bpy
`print19/PrintDL19_mixed.lean`, the executables' path `shaveDriverDoc`) of the pilots PP-19ku / PP-19kc / PP-19km
(`ShaveMenuPilot.lean:184-187`), and the same drivers without the kick form (`-plain`, the controls).

The predictions were locked before this code (`lanes/Bpy/PREDICT_MIXED.md`, sha256 `513593c7...`). Lean's own printed
`kick_ir` counts the same kick sites as the price, so each replaced family leaves the census exactly once. Lane D4's
mixed-run peak theorems (`lanes/D4/run20`) give the priced Q at the run's own W.

DL19 prints the mixed label as `qubits_status` "Lean-certified" beside `theorem: none (derived)`. PREAUDIT B2 refuses
that, and it stays refused: no derived figure is taken as certified. The binding cells take the print with that one field
in CERT18's form."""
import copy
import gzip
import json
from pathlib import Path

import pytest

DATA = Path(__file__).resolve().parent / "data" / "shave" / "dl19_mixed"
B2 = {"schema": "forshor.primitive-selection/v1", "scope": "pp", "backend": "catalytic-b2"}
#: pilot -> (price options, Q, strict, W, kick sites, replaced scopes, the D4 theorem kind)
PILOTS = {
    "PP-19ku": ("uniform", {}, 12980, 12981, 47, 93_625_144_971, ["qftScratch"], "exact"),
    "PP-19kc": ("b2", {}, 12982, 12983, 48, 167_166_840_471, ["qftWork"], "exact"),
    "PP-19km": ("uniform", {"measured": True}, 8886, 8887, 47, 76_427_323_245, ["qftScratch", "qftWork"], "exact"),
}


def _doc(name, relabel=False):
    d = json.loads(gzip.decompress((DATA / f"{name}.json.gz").read_bytes()))
    if relabel:
        d = copy.deepcopy(d)
        d["qubit_label"]["qubits_status"] = "derived (not Lean-certified)"
    return d


def _kw(kind, extra):
    from export_v2 import phase_leaf
    return {**({"leaf": phase_leaf.Leaf("uniform")} if kind == "uniform" else {"full_primitive": B2}), **extra}


@pytest.fixture(scope="module")
def eng():
    from export_v2 import engine
    return engine.load()


def _price(eng, name, doc, kind, extra):
    import intake_v2
    from export_v2 import mapping, pricing
    pp = intake_v2.shave_document(eng, doc, "pp")
    view = pricing.price_views(pp, "x", "1e-2", ["full"], aqft=doc["submitted_aqft_driver"], **_kw(kind, extra))["full"]
    panel = pp.panel(view, board="full", epoch="e", row_id="r" * 40, delta="1e-2", verification={})
    return pp, view, mapping.ranked_price_of(panel["fullRun"])


@pytest.mark.parametrize("name", list(PILOTS))
def test_dl19_s_mixed_label_is_refused_as_printed(eng, name):
    """The negative control: DL19's label headlines the plain driver's figure as Lean-certified beside `none (derived)`."""
    kind, extra = PILOTS[name][:2]
    with pytest.raises(ValueError, match="printed as certified"):
        _price(eng, name, _doc(name), kind, extra)


@pytest.mark.parametrize("name", list(PILOTS))
def test_the_mixed_run_binds_and_prices_as_predicted(eng, name):
    kind, extra, Q, strict, W, sites, replaced, d4 = PILOTS[name]
    _pp, view, ranked = _price(eng, name, _doc(name, relabel=True), kind, extra)
    kb = view["full"]["afKick"]
    assert (ranked["qubits"], kb["qubitsStrict"], kb["params"]["W"], kb["params"]["g"], kb["sites"]) == (Q, strict, W, 0, sites)
    assert kb["driver"]["replacedScopes"] == replaced and not set(replaced) & set(kb["scopes"])
    assert kb["printed"]["verified"] and kb["peakWindow"] == "QFT twiddle (2 extension bits + carries)"
    sh = view["shave"]
    assert (sh["certificate"], sh["qubitsStatus"], kb["certificate"]["status"].split(" ")[0]) == ("derived", "derived", "derived")
    assert all(rec.get("label") is None for k, rec in sh["proofs"].items() if k in ("full", "hybrid"))
    e = kb["driver"]["peakEligibility"]
    assert e["eligible"] and e["kind"] == d4 and e["rhs"] == Q and e["agrees"] and e["printed"] is None
    plain = view["full"]["afAqft"]                  # the same driver unkicked: the record held, and T above the mixed run
    assert plain["T"] > ranked["T"]


def test_the_controls_price_as_before(eng):
    """The same drivers without a kick form: J5 + driver as before (its own figure, no kick block)."""
    import intake_v2
    from export_v2 import pricing
    for name, Q in (("PP-19ku-plain", 12893), ("PP-19kc-plain", 12893), ("PP-19km-plain", 8799)):
        d = _doc(name)
        pp = intake_v2.shave_document(eng, d, "pp")
        view = pricing.price_views(pp, "x", "1e-2", ["full"], aqft=d["submitted_aqft_driver"],
                                   **({"measured": True} if "km" in name else {}))["full"]
        assert "afKick" not in view["full"] and view["shave"]["qubits"] == Q


def test_lean_s_kick_ir_counts_the_census_measured():
    """Lean's printed mixed `kick_ir` (`driverBandKickIr`), counted by the engine's instantiator: one measured round's kick
    sites x 4095 rounds = the price's (each replaced family removed once). The coherent runs: `--runslow`."""
    assert _ir_round_sites(_doc("PP-19km"), "kick_readout_round") * 4095 == PILOTS["PP-19km"][5]


@pytest.mark.slow
@pytest.mark.parametrize("name", ["PP-19ku", "PP-19kc"])
def test_lean_s_kick_ir_counts_the_census_coherent(name):
    assert _ir_round_sites(_doc(name), "kick_shor") == PILOTS[name][5]


def _ir_round_sites(d, entry):
    from export_v2 import shave_ir as I
    ir = I._ir()
    ki = dict(d["shave_kick_full_board"]["kick_ir"], entry=entry)
    doc = ir.parse_doc(ki)
    t = doc.template(entry)

    class KC(I.Counter_):
        def node(self, env, nd):
            if nd[0] == "op" and nd[1] in ("KICK", "KREG", "AND"):
                return {nd[1]: 1}
            return super().node(env, nd)
    q = [0]

    def reg(n, cap):
        r = ir.ExtReg(tuple(range(q[0], q[0] + n)), tuple(range(q[0] + n, q[0] + n + cap)))
        q[0] += n + cap
        return r
    N = (1 << 2047) + 1
    common = {"a": 2, "N": N, "yW": 2048, "yCap": 4, "workW": 2347, "workCap": 4, "scratchW": 4398, "scratchCap": 4}
    if entry == "kick_shor":
        w = {**common, "xW": 4095, "xCap": 4}
        regs = {"x": reg(4095, 4), "y": reg(2048, 4), "work": reg(2347, 4), "scratch": reg(4398, 4), "flag": reg(1, 0)}
    else:
        w = {**common, "rounds": 4095, "j": 0}
        regs = {"ctrl": reg(1, 0), "y": reg(2048, 4), "work": reg(2347, 4), "scratch": reg(4398, 4), "flag": reg(1, 0)}
    for f in (d.get("qft_band") or {}).get("families") or []:
        w[f["cut_param"]] = f["cut"]                 # the printed band cut (`cut_<family>`)
    return int(KC(doc).node(ir._Env(w, {}, regs, t.table), t.body).get("KICK", 0))


# ---------------------------------------------------------------------------------------------- the bindings

@pytest.mark.parametrize("what", ["no driver in kick_ir", "a form dropped", "a certified claim", "the driver record"])
def test_the_printed_document_is_held_to_the_mixed_price(eng, what):
    d = _doc("PP-19km", relabel=True)
    if what == "no driver in kick_ir":
        d["shave_kick_full_board"]["kick_ir"].pop("driver")
    elif what == "a form dropped":
        d["shave_kick_full_board"]["forms"].pop("qftScratch")
    elif what == "a certified claim":
        d["certificate"] = "Shor.AF.j5_semiclassical_kick"
    else:
        d["aqft_driver"]["roles"][0]["calls"] += 1
    with pytest.raises(ValueError, match="R:shave-ir|R:shave-full-circuit|R:shave-aqft"):
        _price(eng, "PP-19km", d, "uniform", {"measured": True})


def test_a_driver_block_priced_without_the_driver_is_refused(af):
    """A kick-only price (no `driver=`) against Lean's mixed block (`kick_ir.driver`): refused, and the reverse."""
    from export_v2 import phase_leaf, shave_kick_scoped as S
    scopes = S.scopes_of(None, phase_leaf.Leaf("uniform"), None, standalone=False)
    blk = _doc("PP-19km", relabel=True)["shave_kick_full_board"]
    with pytest.raises(ValueError, match="names an approximate-QFT driver the row does not declare"):
        S.full_block(af, "j5", "semiclassical", scopes, delta_key="1e-2", printed=blk)
    _m, rs = _mixed(af, "semiclassical", {"work": ("directCT", 40), "scratch": ("arithmeticCT", 40)})
    from export_v2 import shave_aqft_driver as D
    plain = dict(blk, kick_ir={k: v for k, v in blk["kick_ir"].items() if k != "driver"})
    with pytest.raises(ValueError, match="names no approximate-QFT driver"):
        S.full_block(af, "j5", "semiclassical", scopes, delta_key="1e-2", printed=plain,
                     driver={"rows": rs, "allowance": D.ledger(rs)})


def test_stacking_is_refused_as_lean_refuses_it_and_adaptive_b3_is_admitted():
    """Lean's aqftNotStacked refuses a catalytic family on a family the driver builds; aqftExclusive is discharged for every
    pair, so adaptiveB3 beside the driver is admitted (its scopes are `scopes_of`'s). Fails if either changes."""
    from export_v2 import shave_aqft_driver as D
    body = {"schema": "forshor.aqft-driver/v1", "scratch": {"choice": "directCT", "t": 40}}
    with pytest.raises(ValueError, match="aqftNotStacked"):
        D.check_kick_beside(body, {"design": {"scratch": {"backend": "catalytic", "target": "exact"}}, "primitive": None})
    D.check_kick_beside(body, {"design": {}, "primitive": "adaptive-b3"})
    D.check_kick_beside(body, {"design": {"data": {"backend": "catalytic", "target": "exact"}}, "primitive": None})


# ---------------------------------------------------------------------------------------------- exactly once; D4's law

@pytest.fixture(scope="module")
def af(eng):
    from export_v2 import shave_provider as sp
    pol = json.loads((DATA.parent / "template_b15" / "template_pp.policy.json").read_text())
    return sp.ShavedProvider(eng.tables.Policy.from_json(pol))


def _mixed(af, readout, roles):
    from export_v2 import phase_leaf, shave_aqft_driver as D, shave_kick_scoped as S
    scopes = S.scopes_of(None, phase_leaf.Leaf("uniform"), None, standalone=False)
    rs = D.rows(af.coherent(0.01), roles)
    return S.price_scoped(af, "j5", readout, scopes, driver={"rows": rs, "allowance": D.ledger(rs)}), rs


def test_a_replaced_family_counted_twice_or_not_at_all_is_refused(af):
    from export_v2 import shave_aqft_driver as D, shave_kick_scoped as S, phase_leaf
    scopes = S.scopes_of(None, phase_leaf.Leaf("uniform"), None, standalone=False)
    rs = D.rows(af.coherent(0.01), {"scratch": ("directCT", 40)})
    bad = [dict(rs[0], calls=rs[0]["calls"] + 1)]
    with pytest.raises(AssertionError, match="exactly once"):
        S.price_scoped(af, "j5", "coherent", scopes, driver={"rows": bad, "allowance": D.ledger(rs)})
    m, _ = _mixed(af, "coherent", {"scratch": ("directCT", 40)})
    k = S.price_scoped(af, "j5", "coherent", scopes)
    assert k["sites"] - m["sites"] == m["driver"]["roles"][0]["removedKickSites"] == 90_734_503_860


ALL3 = {"work": ("directCT", 40), "dataCarry": ("directCT", 40), "scratch": ("directCT", 40)}


def test_d4_s_law_every_role_approximated(af):
    """D4: measured, every role approximated: <= 8796 + C + max 3 R (no QFT carry window); coherent: the exponent IQFT still
    attains 2 + R (= for every fitting driver)."""
    m, _ = _mixed(af, "semiclassical", ALL3)
    e = m["driver"]["peakEligibility"]
    assert m["peakWindow"] != "QFT twiddle (2 extension bits + carries)" and (e["kind"], e["agrees"]) == ("upper", True)
    assert m["qubits"] == 8796 + e["C"] + max(3, e["R"])
    c, _ = _mixed(af, "coherent", ALL3)
    e = c["driver"]["peakEligibility"]
    assert c["peakWindow"] == "QFT twiddle (2 extension bits + carries)" and (e["kind"], e["agrees"]) == ("exact", True)
    assert c["qubits"] == 4095 + 8795 + e["C"] + max(3, 2 + e["R"])


def test_eligibility_needs_one_form_on_every_scope(af):
    from export_v2 import phase_leaf, shave_aqft_driver as D, shave_kick_scoped as S
    scopes = S.scopes_of(None, phase_leaf.Leaf("uniform"), {"data": {"backend": "catalytic", "target": "exact"}},
                         standalone=False)
    rs = D.rows(af.coherent(0.01), {"scratch": ("directCT", 40)})
    m = S.price_scoped(af, "j5", "coherent", scopes, driver={"rows": rs, "allowance": D.ledger(rs)})
    e = m["driver"]["peakEligibility"]
    assert e["eligible"] is False and any("oneForm" in w for w in e["why"]) and m["qubitsStatus"] == "derived"


# ---------------------------------------------------------------------------------------------- driver + band (+ kick)

BAND = {"backend": "ross_selinger", "target": "approximate", "max_error": "25e-5"}


def _band_doc(name, *, relabel=True, plain=True):
    d = _doc(name, relabel=relabel)
    if plain and d["qubit_label"].get("theorem_plain") == "none (derived)":
        # audit/cross19 #4: DL19's second `setFullBoardCert` overwrites theorem_plain (lane G's label helper restores it)
        d["qubit_label"]["theorem_plain"] = "Hybrid.J5Aqft.j5AqftR_peakA"
    return d


def _price_band(eng, d, **kw):
    import intake_v2
    from export_v2 import mapping, pricing
    pp = intake_v2.shave_document(eng, d, "pp")
    view = pricing.price_views(pp, "x", "1e-2", ["full"], aqft=d["submitted_aqft_driver"], **kw)["full"]
    panel = pp.panel(view, board="full", epoch="e", row_id="r" * 40, delta="1e-2", verification={})
    return view, mapping.ranked_price_of(panel["fullRun"])


def test_pp19b_the_driver_beside_a_band_it_leaves_exact(eng):
    """PP-19b (work directCT 40, scratch banded at 25e-5): the driver's price with the band's patch, its allowance claimed
    once beside the driver's; Q J5's 8,799 derived (no theorem composes the band with the driver core)."""
    from fractions import Fraction
    view, ranked = _price_band(eng, _band_doc("PP-19b"), measured=True, design={"scratch": BAND})
    drv = view["full"]["afAqft"]
    assert ranked["qubits"] == 8799 and view["shave"]["qubitsStatus"] == "derived" and view["shave"]["certificate"] == "derived"
    band, = drv["bands"]
    assert {k: v for k, v in band.items() if k != "transforms"} == {
        "family": "scratch", "maxError": "25e-5", "cut": 36, "allowance": "1/4000", "calls": 16380}
    tx, = band["transforms"]
    assert (tx["width"], tx["calls"]) == (4398, 16380)
    for field, key in (("TBase", "TBase"), ("rotations", "Rotations")):
        delta = sum(r["calls"] * (r[field] - r["exact" + key]) for r in drv["roles"])
        delta += tx["calls"] * (tx["banded" + key] - tx["exact" + key])
        assert drv["readout" + key] + delta == drv[field]
    assert Fraction(drv["budget"]["claimed"]) == Fraction(drv["budget"]["allowance"]) + Fraction(1, 4000)
    assert "qft" not in view["full"]                              # the band's own price is not charged a second time
    assert ranked["T"] == drv["T"]


def _template_pp(eng):
    """The PP-19 cells' policy (the template), with no printed document: a price no print binds."""
    from export_v2 import shave_provider as sp
    pol = json.loads((DATA.parent / "template_b15" / "template_pp.policy.json").read_text())
    return sp.ShavedProvider(eng.tables.Policy.from_json(pol))


def test_pp19bk_driver_band_and_kick_on_compatible_roles(eng):
    """PP-19bk (uniform leaf, scratch directCT 40, work banded): the mixed run with the band, priced with no binding print
    (every PP-19bk print so far names the stale lowerer `j5AqftCoreRK`; G is correcting it). Both replaced families leave the
    kick census once (Lean's printed kick_ir counts the same sites), the band and the driver are claimed once, and no D4
    theorem covers a band in S (eligibility recorded, not certified)."""
    from fractions import Fraction
    from export_v2 import mapping, phase_leaf, pricing
    pp = _template_pp(eng)
    view = pricing.price_views(pp, "x", "1e-2", ["full"], aqft=_doc("PP-19bk")["submitted_aqft_driver"],
                               leaf=phase_leaf.Leaf("uniform"), measured=True, design={"work": BAND})["full"]
    ranked = mapping.ranked_price_of(pp.panel(view, board="full", epoch="e", row_id="r" * 40, delta="1e-2",
                                              verification={})["fullRun"])
    kb = view["full"]["afKick"]
    assert (ranked["qubits"], kb["params"]["W"], kb["sites"]) == (8886, 47, 76_427_323_245)
    assert kb["driver"]["replacedScopes"] == ["qftScratch", "qftWork"]
    assert [(b["family"], b["cut"]) for b in kb["driver"]["bands"]] == [("work", 35)]
    assert Fraction(kb["driver"]["claimed"]) == Fraction(view["full"]["afAqft"]["budget"]["allowance"]) + Fraction(1, 4000)
    e = kb["driver"]["peakEligibility"]
    assert e["eligible"] is False and any("banded" in w for w in e["why"])
    assert (view["shave"]["qubitsStatus"], view["shave"]["certificate"]) == ("derived", "derived") and "qft" not in view["full"]
    assert _ir_round_sites(_doc("PP-19bk"), "kick_readout_round") * 4095 == kb["sites"]


def test_pp19bk_as_printed_loses_its_theorem_plain_and_is_refused(eng):
    from export_v2 import phase_leaf
    for d in (_doc("PP-19bk"), _band_doc("PP-19bk", plain=False)):
        with pytest.raises(ValueError, match="R:shave-full-circuit"):
            _price_band(eng, d, leaf=phase_leaf.Leaf("uniform"), measured=True, design={"work": BAND})


def test_a_band_record_other_than_the_priced_one_is_refused(eng):
    d = _band_doc("PP-19b")
    d["qft_band"]["families"][0]["cut"] += 1
    with pytest.raises(ValueError, match="qft_band record"):
        _price_band(eng, d, measured=True, design={"scratch": BAND})


def test_a_band_on_the_driver_s_family_is_refused(af):
    """PP-19bs's shape (driver and band on `work`): Lean's aqftNotStacked; refused by both prices."""
    from export_v2 import phase_leaf, shave_aqft_driver as D, shave_kick_scoped as S, shave_qft_band as B
    full = af.coherent(0.01)
    view_full = {"readout": af.readout_view(0.01)} if hasattr(af, "readout_view") else None
    bands = B.bands_of(af, view_full, full, {"work": BAND}, readout="semiclassical", hybrid=False)
    rs = D.rows(full, {"work": ("directCT", 40)})
    scopes = S.scopes_of(None, phase_leaf.Leaf("uniform"), None, standalone=False)
    with pytest.raises(ValueError, match="aqftNotStacked"):
        S.price_scoped(af, "j5", "semiclassical", scopes, driver={"rows": rs, "allowance": D.ledger(rs)}, band=bands)


# ---------------------------------------------------------------------------------------------- the tree (D2tree), not offered

@pytest.fixture(scope="module")
def tree_af(eng):
    from export_v2 import shave_provider as sp
    raw = json.loads((DATA.parent / "dl10_tree_template_j5_semiclassical.json").read_text())["raw"]
    return sp.ShavedTreeProvider.of_raw(raw)


@pytest.mark.parametrize("readout,roles,Q,W,kind", [
    ("coherent", {"scratch": ("directCT", 40)}, 12982, 48, "="),
    ("coherent", {"work": ("directCT", 40)}, 12982, 48, "="),
    ("semiclassical", {"work": ("directCT", 40), "scratch": ("arithmeticCT", 40)}, 8886, 47, "="),
    ("semiclassical", ALL3, 8884, 47, "<="),
    ("coherent", ALL3, 12980, 47, "=")])
def test_the_tree_mixed_run_meets_d2tree_s_walk_law_and_stays_uncertified(tree_af, readout, roles, Q, W, kind):
    """`lanes/D2tree/HANDOVER_TREE_RUN_PEAK.md` (TreeKickWalk; final checks pending): with L = the base set and the catalyst
    (counted once), R the carries, S = 3: measured <= L + max S (2 + R) (= with dataCarry exact; <= L + max S R with every
    role approximated); coherent = L + (2 + R), the exponent IQFT attaining it. Its eligibility is never a certification (the
    tree's T-20jk print binds on the pricing path: `test_shave_t20jk.py`)."""
    from export_v2 import phase_leaf, shave_aqft_driver as D, shave_kick_scoped as S
    scopes = S.scopes_of(None, phase_leaf.Leaf("uniform"), None, standalone=False)
    rs = D.rows(tree_af.coherent(0.01), roles)
    m = S.price_scoped(tree_af, "j5", readout, scopes, driver={"rows": rs, "allowance": D.ledger(rs)})
    L, R = m["baseRegisters"] + m["catalystQubits"], m["carries"]
    law = L + (2 + R) if readout == "coherent" else L + (max(3, R) if len(roles) == 3 else max(3, 2 + R))
    assert (m["qubits"], m["params"]["W"]) == (Q, W) and m["qubits"] == law
    assert m["baseRegisters"] == (4095 + 8795 if readout == "coherent" else 8796)      # the active exponent / one control
    e = m["driver"]["peakEligibility"]
    assert e["eligible"] is False and any("policyBoard" in w for w in e["why"]) and m["qubitsStatus"] == "derived"
    assert kind in ("=", "<=")


def test_a_band_beside_the_tree_driver_is_priced_on_the_pricing_path(tree_af):
    """Patch 0007 (D2tree's treeband cell): a band beside the tree driver in kick form is the tree's `j5AqftTreeCoreRKB`
    run, priced offline at the locked figures (`lanes/Bpy/PREDICT_TREE_KICK_BAND.md`); its print binds up to its record
    (`test_shave_tree_kick_band.py`)."""
    from export_v2 import phase_leaf, pricing
    body = {"schema": "forshor.aqft-driver/v1", "scratch": {"choice": "directCT", "t": 40}}
    v = pricing.price_views(tree_af, "t", "1e-2", ["full"], aqft=body, leaf=phase_leaf.Leaf("uniform"), measured=True,
                            design={"work": BAND})["full"]
    kb = v["full"]["afKick"]
    assert (kb["qubits"], kb["params"]["W"], kb["sites"], kb["driver"]["replacedScopes"]) == \
        (8886, 47, 83_433_163_905, ["qftScratch", "qftWork"])


def test_t20jk_the_tree_s_exact_peak_at_the_independently_chosen_w(tree_af):
    """`lanes/D4tree/T20JK_PEAK.md`: `TreePilot.t20jk_peak` proves peak = 8792 + 2 W for T-20jk (the shipped tree, measured,
    uniform, scratch directCT 40), for every 4 <= W <= 64 and any g. The price chooses W from its own census (48: the share
    is (9/2000 - the driver's allowance) / 2, and W = 47 misses it by 1.4%), and its Q is that law at that W. A cross-check
    only: no label (the tree's mixed run is not offered; lane G prints no numeric W for it yet)."""
    from export_v2 import phase_leaf, shave_aqft_driver as D, shave_kick_scoped as S
    scopes = S.scopes_of(None, phase_leaf.Leaf("uniform"), None, standalone=False)
    rs = D.rows(tree_af.coherent(0.01), {"scratch": ("directCT", 40)})
    m = S.price_scoped(tree_af, "j5", "semiclassical", scopes, driver={"rows": rs, "allowance": D.ledger(rs)})
    W = m["params"]["W"]
    assert (W, m["params"]["g"], m["qubits"]) == (48, 0, 8792 + 2 * 48)
    assert (m["catalystQubits"], m["carries"]) == (W - 3, W - 3)          # `j5Run_lay`: W - 3 bits each, the catalyst once
    assert m["qubitsStatus"] == "derived" and m["driver"]["peakEligibility"]["eligible"] is False


# ---------------------------------------------------------------------------------------------- G20's unedited prints

G20 = Path(__file__).resolve().parent / "data" / "shave" / "dl19_g20"
#: lane G's G20 printer (`lanes/lean/HANDOVER_G20.md`; DL19 + G20 + K2 / Q overlays, `MenuPilot.run`): the documents exactly
#: as printed (`dl19_g20/SHA256SUMS`, the JSON line of `lanes/G/chk/fx20/<cell>.check.log`). No field is edited.
G20_CELLS = {
    "PP-19ku": ("uniform", {}, 12980, 12981, 47, 93_625_144_971, 28_607_116_240, 18303495668051.477),
    "PP-19kc": ("b2", {}, 12982, 12983, 48, 167_166_840_471, 51_042_147_040, 30885109706480.785),
    "PP-19km": ("uniform", {"measured": True}, 8886, 8887, 47, 76_427_323_245, 23_322_663_000, 16579598376933.89),
}
#: PP-19bk as G20 prints it: refused (its kick lowerer is named `j5AqftCoreRK`; the construction is `j5AqftCoreRKB`)
G20_BK = ("uniform", {"measured": True, "design": {"work": BAND}})


def _g20(name):
    return json.loads(gzip.decompress((G20 / f"{name}.json.gz").read_bytes()))


@pytest.mark.parametrize("name", list(G20_CELLS))
def test_g20_s_unedited_mixed_documents_bind_and_hold_to_the_price(eng, name):
    """Every printed number (Q, strict, W, g, carries, D4's split windows, the census's sites / ANDs / Toffolis, the
    driver's ledger) is the price's; the kick lowerer is the construction priced (`j5AqftCoreRK`); `theorem_plain` is
    printed (B20's run bound: G's relabel helper); certificate and Q derived."""
    kind, extra, Q, strict, W, sites, tof, T = G20_CELLS[name]
    d = _g20(name)
    assert d["qubit_label"]["theorem_plain"] == "Hybrid.J5Aqft.j5AqftR_runPeak2048" and d["certificate"] == "derived"
    _pp, view, ranked = _price(eng, name, d, kind, extra)
    kb = view["full"]["afKick"]
    assert (ranked["qubits"], kb["qubitsStrict"], kb["params"]["W"], kb["params"]["g"], kb["sites"], kb["TOF"], kb["AND"]) == \
        (Q, strict, W, 0, sites, tof, 583_803_675)
    assert ranked["T"] == pytest.approx(T, rel=1e-12)
    assert {"Q", "strict", "W", "g", "windows", "census.sites", "census.and", "census.toffoli",
            "driver_scopes.claimed"} <= set(kb["printed"]["checked"])
    assert (view["shave"]["qubitsStatus"], view["shave"]["certificate"]) == ("derived", "derived")


def test_g20_s_pp19bk_names_the_stale_lowerer_and_is_refused(eng):
    """`lanes/lean/HANDOVER_D4_PolicyFit.md`: G20's PP-19bk summary names `j5AqftCoreRK`; its band record and `kick_ir` build
    `j5AqftCoreRKB` (lane G is correcting the printer). Refused at the pin, unedited; the rating stays derived meanwhile."""
    d = _g20("PP-19bk")
    assert d["shave_kick_full_board"]["lowerer"].split(" ", 1)[0] == "Hybrid.J5Aqft.j5AqftCoreRK"
    with pytest.raises(ValueError, match=r"R:shave-ir: the printed kick lowerer .* 'Hybrid\.J5Aqft\.j5AqftCoreRKB'"):
        _price(eng, "PP-19bk", d, *G20_BK)


@pytest.mark.parametrize("name,lowerer", [
    ("PP-19km", "Hybrid.J5Aqft.j5AqftCoreRKB (per multiplication; banded)"),      # the banded name on an unbanded run
    ("PP-19ku", "Hybrid.J5Aqft.j5AqftTreeCoreRK (per multiplication; the tree's)"),  # the tree's on the policy board
    ("PP-19kc", "Shor.AF.KickLower.lowerGateK (J5's kick core, no driver)"),        # the plain kick core
    ("PP-19km", None)])                                                            # none printed
def test_a_mismatched_mixed_lowerer_is_refused(eng, name, lowerer):
    d = _g20(name)
    if lowerer is None:
        d["shave_kick_full_board"].pop("lowerer")
    else:
        d["shave_kick_full_board"]["lowerer"] = lowerer
    kind, extra = G20_CELLS[name][:2]
    with pytest.raises(ValueError, match="R:shave-ir: the printed kick lowerer"):
        _price(eng, name, d, kind, extra)


def test_g20_s_pp19b_binds_without_a_kick(eng):
    view, ranked = _price_band(eng, _g20("PP-19b"), measured=True, design={"scratch": BAND})
    assert (ranked["qubits"], view["shave"]["qubitsStatus"]) == (8799, "derived") and "afKick" not in view["full"]


@pytest.mark.parametrize("what", ["claimed", "window", "census"])
def test_g20_s_printed_numbers_are_held(eng, what):
    d = _g20("PP-19km")
    blk = d["shave_kick_full_board"]
    if what == "claimed":
        c = blk["driver_scopes"]["claimed"]["driver"]
        c["num"] = str(int(c["num"]) + 1) if isinstance(c, dict) else c
    elif what == "window":
        blk["qubits"]["windows"]["multiplication kick (carries)"] += 1
    else:
        blk["census"]["sites"] += 1
    with pytest.raises(ValueError, match="R:shave-ir"):
        _price(eng, "PP-19km", d, "uniform", {"measured": True})


def test_g20_s_t20jk_agrees_with_the_tree_price_and_loses_theorem_plain(tree_af):
    """T-20jk (the tree, not offered in S): G20 prints W 48, Q 8,888, 101,948,673,645 sites = the tree price, and the
    D4tree law 8792 + 2 W. Its label's theorem_plain is `none (derived)`: `treeShaveDriverDoc` still calls
    `setFullBoardCert` (lane B, per HANDOVER_G20)."""
    d = _g20("T-20jk")
    blk = d["shave_kick_full_board"]
    assert (blk["W"], blk["g"], blk["qubits"]["Q"], blk["census"]["sites"]) == (48, 0, 8888, 101_948_673_645)
    lab = d.get("qubit_label") or (d.get("full_board") or {}).get("qubit_label")
    assert lab["theorem_plain"] == "none (derived)"
