"""The ancilla-free kick forms (`shave_kick`, COMPAT A6 / K4): the census port, Lean's form map, the gadgets, the PP board and
the published full boards (B2B3 §3b, `build_scope/b2b3/out_price_b2_published.json`, reproduced exactly)."""
import json
from fractions import Fraction
from pathlib import Path

import pytest

from export_v2 import shave_kick as K, shave_law as L

DATA = Path(__file__).resolve().parent / "data" / "shave"
AF = L.bands_of(json.load(open(DATA / "af_pp_2048.policy.json")))
NOPREP = lambda b, budget: 0.0          # noqa: E731  (the engine's preparation allowance is priced in the slow tests)


def test_form_of_is_leans():
    assert K.form_of("catalyticB2") == ("b2u", K.INF)
    assert K.form_of("catalytic-b2", "cma", 7) == ("b2u", K.INF)
    assert K.form_of("adaptiveB3") == ("b3", K.INF)
    assert K.form_of(None, "uniform") == ("b2u", K.INF)
    assert K.form_of(None, "cma", 13) == ("b2r", 13)
    assert K.form_of(None, "cma", None) == ("b2r", 0)
    assert K.form_of(None, "rotations") is None
    with pytest.raises(ValueError):
        K.form_of("selectiveKick")


@pytest.mark.parametrize("wx,wz,sx,sz", [(2048, 2048, True, True), (2348, 2050, False, False), (700, 650, True, True),
                                         (90, 77, False, False), (44, 44, True, True), (31, 20, False, False)])
def test_site_census_is_the_merged_rotation_count(wx, wz, sx, sz):
    """Site form, uncontrolled: one site kick per merged-currency rotation (CP + LIN); the adders are the AF law's."""
    c = K.census(wx, wz, sx, sz, AF)
    s = L.call_child(wx, wz, sx, sz, AF, L.SHIPPED, False)
    assert c["SITE"] == s["CP"] + s["LIN"] and c["TOF"] == s["TOF"] and not c["AND"]


@pytest.mark.parametrize("wx,wz", [(2349, 2048), (300, 280), (45, 60)])
def test_controlled_census(wx, wz):
    """Controlled, `and` form: one AND per controlled block, and every CCPhase of the CCP form is one site (the CCP form's
    extra linear phase per controlled leaf is the control's own, which the `and` form does not need)."""
    c = K.census(wx, wz, False, False, AF, K.INF, True)
    s = L.call_child(wx, wz, False, False, AF, L.SHIPPED, True)
    assert c["SITE"] == s["CCP"] + s["LIN"] - s["NL"] and c["TOF"] == s["TOF"] and c["AND"] > 0


def test_batching_moves_sites_into_register_kicks():
    u, r = K.census(2048, 2048, True, True, AF), K.census(2048, 2048, True, True, AF, 13)
    regs = K.regs_of(r)
    assert r["TOF"] == u["TOF"] and r["CNOT"] == u["CNOT"]
    assert u["SITE"] - r["SITE"] == sum(n * m for (_, m, _s), n in regs.items())
    assert min(m for (_, m, _s) in regs) >= 13 and r["SITE"] < u["SITE"]


def test_gadgets():
    assert K.site_T(31) == 113 and K.ands_star(2, 5) == 0
    assert K.units_star(10, False, 3) == 2 ** 6 + 2 and K.units_star(10, True, 3) == 2 ** 5 + 2
    assert K.G_of(5, True, 9) == 0 and K.mstar_for(47, 3) == 21 and K.mstar_for(49, 3) == 22


def test_atlas_constants_are_primitive_overlays():
    from export_v2 import primitive_overlay as po
    assert K.B3_T == Fraction(po.B3_ATLAS["phaseExpectedTUpper"]) and K.B3_EPS == Fraction(po.B3_ATLAS["siteAllowance"])
    assert K.PI_UP == po.PI_UP


@pytest.mark.parametrize("dk", ["3e-4", "1e-4", "1e-6"])
def test_delta_1e2_only(dk):
    with pytest.raises(ValueError, match="R:shave-delta"):
        K.price_pp(AF, 2048, "b2u", delta_key=dk, prep_T=NOPREP)


def test_pp_board_af_pp_2048():
    """AfPp2048 in the Lean kick form (U-4 off): 1,012,907 sites, b = 31, Q 2n + 2(b - 3) = 4,152; AF-B3 4,097; the cma
    leaf (ceiling 25e-5, maxLeafBits 13) W = 34, Q 4,162."""
    u = K.price_pp(AF, 2048, "b2u", prep_T=NOPREP)
    assert (u["sites"], u["b"], u["qubits"], u["qubitsStrict"], u["TOF"]) == (1012907, 31, 4152, 4153, 246296)
    assert u["T"] == 4 * 246296 + 1012907 * 113 and u["tStrict"] == u["T"] + 1012907
    b3 = K.price_pp(AF, 2048, "b3", prep_T=NOPREP)
    assert b3["qubits"] == 4097 and b3["tKind"] == "expectedAdaptive"
    # the census's expectation is a number of T only once it is rounded, and it is rounded UP ONCE over the census
    assert b3["T"] == float(4 * 246296 + K.b3_T(1012907))
    assert K.b3_T(1012907) == -(-(114001 * 1012907) // 100) == 1154724110
    assert K.b3_T(100) == 114001 and K.b3_T(1) == 1141
    r = K.price_pp(AF, 2048, "b2r", mstar=13, ceiling=Fraction(25, 100000), prep_T=NOPREP)
    assert (r["W"], r["g"], r["mstar"], r["qubits"], r["sites"]) == (34, 3, 13, 4162, 18415)
    assert Fraction(r["rounding"]) <= Fraction(25, 100000)
    auto = K.price_pp(AF, 2048, "b2r", mstar=K.AUTO, ceiling=Fraction(25, 100000), prep_T=NOPREP)
    assert (auto["W"], auto["g"], auto["mstar"], auto["qubits"]) == (34, 3, K.mstar_for(34, 3), 4162)
    assert not auto["mstarDeclared"] and auto["T"] == r["T"]


@pytest.mark.parametrize("ceiling", [Fraction(5, 1000), Fraction(9, 1000), Fraction(0)])
def test_cma_ceiling_must_be_below_the_pool(ceiling):
    with pytest.raises(ValueError, match="R:shave-leaf"):
        K.price_pp(AF, 2048, "b2r", mstar=13, ceiling=ceiling, prep_T=NOPREP)


def test_b3_atlas_refusal():
    """The atlas refuses where S eps > delta / 2: a census of 2.25e9 sites would need 1e-2 >= 2 x 2.25e9 / 2.25e11."""
    assert Fraction(K.price_pp(AF, 2048, "b3", prep_T=NOPREP)["atlasLedger"]) == Fraction(1012907, 225000000000)
    big = ((1 << 20, 2, (("int", 0), ("frac", 0), ("int", 1))),)
    with pytest.raises(ValueError, match="R:shave-primitive"):
        K.price_pp(big, 1 << 17, "b3", prep_T=NOPREP)


# ---------------------------------------------------------------------------------------------- the engine

PUBLISHED = [  # B2B3 §3b (out_price_b2_published.json): (circuit, readout, form, Q, T, b or W, m*)
    ("j5", "coherent", "b2u", 12980, 20559585611804.17, 47, None),
    ("j5", "coherent", "b2r", 12984, 15658046393130.172, 47, 21),
    ("j5", "semiclassical", "b2u", 8888, 21021189258704.11, 48, None),
    ("j5", "semiclassical", "b2r", 8892, 16130611585814.107, 48, 21),
    ("hybrid", "semiclassical", "b2u", 4492, 42483466390126.05, 49, None),
    ("hybrid", "semiclassical", "b2r", 4496, 30723151496071.043, 49, 22),
    ("hybrid", "coherent", "b2u", 8587, 42484050909601.42, 49, None),
    ("hybrid", "coherent", "b2r", 8591, 30723609618432.42, 49, 22),
]


@pytest.fixture(scope="module")
def provider():
    from export_v2 import engine, shave_provider as sp
    eng = engine.load()
    return sp.ShavedProvider(eng.tables.Policy.from_json(json.load(open(DATA / "af_pp_2048.policy.json"))))


@pytest.mark.slow
def test_rotation_fraction_is_the_engines(provider):
    assert K.ROTATION_FRACTION == Fraction(str(provider.f.sc.ROTATION_FRACTION))


@pytest.mark.slow
@pytest.mark.parametrize("circuit,readout,form,Q,T,width,mstar", PUBLISHED)
def test_published_full_boards(provider, circuit, readout, form, Q, T, width, mstar):
    r = K.price_full(provider, circuit, readout, form)
    assert r["qubits"] == Q and r["qubitsStrict"] == Q + 1
    assert abs(r["T"] - T) <= 1e-9 * T
    assert r.get("b" if form == "b2u" else "W") == width and r.get("mstar") == mstar
    if circuit == "hybrid" and readout == "semiclassical":
        assert r["peakWindow"].startswith("controlled") and r["label"].endswith("(owner ruling)")


@pytest.mark.slow
def test_declared_mstar_reproduces_the_search(provider):
    """A cma leaf whose maxLeafBits is the searched m* prices the same row (F7)."""
    a = K.price_full(provider, "hybrid", "semiclassical", "b2r")
    b = K.price_full(provider, "hybrid", "semiclassical", "b2r", mstar=a["mstar"])
    assert (a["qubits"], a["T"], a["W"]) == (b["qubits"], b["T"], b["W"])


@pytest.mark.slow
@pytest.mark.parametrize("circuit", ["j5", "hybrid"])
def test_b3_refused_on_the_full_board(provider, circuit):
    with pytest.raises(ValueError, match="R:shave-primitive"):
        K.price_full(provider, circuit, "semiclassical", "b3")


@pytest.mark.slow
def test_pp_board_prep(provider):
    u = K.price_pp(AF, 2048, "b2u")
    assert u["qubits"] == 4152 and 0 < u["prepT"] < 2000 and abs(u["T"] - 115444858.22927673) < 1e-6


@pytest.mark.slow
def test_provider_hook(provider):
    """`ShavedProvider.kick_price` (hooks_shave_provider.patch): the PP board and J5 through the provider."""
    if not hasattr(provider, "kick_price"):
        pytest.skip("the provider hook is not applied")
    assert provider.kick_price("pp", "b3")["qubits"] == 4097
    assert provider.kick_price("full", "b2u", readout="coherent")["qubits"] == 12980
    with pytest.raises(ValueError, match="R:shave-delta"):
        provider.kick_price("pp", "b2u", delta_key="1e-6")


def test_t5_the_j5_transient_is_scratch0_hosted_and_the_hybrid_s_is_fresh():
    """Lane K T5 (af/lane-K f0d858067, build 13): J5's controlled kicks use scratch[0] (in the base), the hybrid a fresh
    qubit; as the printed `shave_kick_full_board.transient` reads. No Q moves: the QFT window 2 + r dominates."""
    from export_v2 import shave_kick as K
    assert K.TRANSIENT_HOST == {"j5": {"host": "scratch", "qubit": "scratch[0]"}, "hybrid": {"host": "fresh", "qubit": None},
                                "pp": {"host": "unused", "qubit": None}}
    win = {"ctrl_kick": True, "qft_kick": True}
    j5, hyb = K.windows("j5", 35, win), K.windows("hybrid", 35, win)
    assert j5["controlled site (scratch[0]-hosted t; carries)"] == 35 and hyb["controlled site (t + carries)"] == 36
    assert max(j5.values()) == max(hyb.values()) == 37
