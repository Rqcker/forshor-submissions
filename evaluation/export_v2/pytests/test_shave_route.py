"""The a = -M routes beside the ancilla-free hybrid (`shave_route`, COMPAT #24): the exact-phase oracle, its negative
controls, and the prices against grow's (`comparator_overlay.scaled_route_cost`)."""
import pytest

from export_v2 import shave_route as R


@pytest.mark.parametrize("n", [3, 4, 5, 6, 7])
@pytest.mark.parametrize("a", [1, 3, -5, -1])
def test_b_y_grid_leaf_is_exact_on_n_plus_one(n, a):
    a %= 1 << n
    ok = R.check_exact(n, a, n + 1, "B-Y")
    assert ok["exact"] == ok["inputs"] > 0
    neg = R.check_exact(n, a, n, "B-Y")              # one bit short: the parity identity's halving is lost
    assert neg["exact"] < neg["inputs"]


@pytest.mark.parametrize("n", [3, 4, 5, 6, 7])
@pytest.mark.parametrize("a", [1, 3, -5, -1])
def test_b_pp_kicks_are_exact_on_n(n, a):
    a %= 1 << n
    ok = R.check_exact(n, a, n, "B-pp")
    assert ok["exact"] == ok["inputs"]
    neg = R.check_exact(n, a, n - 1, "B-pp")
    assert neg["exact"] < neg["inputs"]


def test_b_y_census():
    """Per split node (lo, hi): lo (1 + hi) + hi site kicks; at the hybrid's n = 2347: 2,779,446 sites on W = 2,348."""
    assert R.grid_leaf_census(3, 4) == {"SITE": 3 * 5 + 4, "CNOT": 24}
    c = R.af_route_cost(2347, "B-Y")
    assert (c["sites"], c["gradient"], c["windowQubits"]) == (2779446, 2348, 2345)
    assert c["TContract"] == 2779446 * (4 * (2348 - 3) + 1)
    assert R.b_pp_pairs(2347) == 2753031


def test_unknown_route():
    with pytest.raises(ValueError, match="R:shave-hybrid"):
        R.af_route_cost(16, "C")


@pytest.mark.slow
@pytest.mark.parametrize("route", ["A", "B-ext", "B-pp"])
def test_grow_gates_kept(route):
    """A, B-ext and B-pp contain no PhaseProduct: `.shave` keeps grow's gates, ANDs, gradient and workspace; B-pp's
    Lean-literal currency adds one Toffoli per partial product."""
    g = R.grow_route_cost(2347, route)
    c = R.af_route_cost(2347, route)
    assert c["ands"] == g["ands"] and c["TContract"] == 4 * g["ands"]
    assert c["gradient"] == g["b"] == 2347 and c["windowQubits"] == g["workspace"]
    assert c["TLeanLiteral"] == 4 * (g["ands"] + (R.b_pp_pairs(2347) if route == "B-pp" else 0))


HYBRID = [  # (readout, route, Q, peak window, W, T): the AF hybrid with a kick-form catalytic comparator family
    ("semiclassical", "A", 4491, "kick (carries)", 47, 8.2172e13),
    ("semiclassical", "B-Y", 4491, "kick (carries)", 47, 8.2856e13),
    ("semiclassical", "B-ext", 10313, "B-ext multiplier (grow's workspace)", 48, 8.5508e13),
    ("semiclassical", "B-pp", 4492, "B-pp partial product (t + carries)", 47, 8.4833e13),
    ("coherent", "A", 8585, "kick (carries)", 47, 8.2173e13),
    ("coherent", "B-pp", 8586, "B-pp partial product (t + carries)", 47, 8.4834e13),
]


@pytest.fixture(scope="module")
def provider():
    import json
    from pathlib import Path
    from export_v2 import engine, shave_provider as sp
    eng = engine.load()
    data = Path(__file__).resolve().parent / "data" / "shave" / "af_pp_2048.policy.json"
    return sp.ShavedProvider(eng.tables.Policy.from_json(json.load(open(data))))


@pytest.mark.slow
@pytest.mark.parametrize("readout,route,Q,top,W,T", HYBRID)
def test_af_hybrid_with_a_catalytic_comparator(provider, readout, route, Q, top, W, T):
    r = R.price_hybrid(provider, readout, route)
    assert (r["qubits"], r["peakWindow"], r["W"]) == (Q, top, W)
    assert abs(r["T"] - T) <= 1e-4 * T
    assert r["qubits"] == r["baseRegisters"] + r["W"] + r["windows"][top]
    assert r["label"].endswith("(owner ruling)") == (route == "B-pp")


@pytest.mark.slow
def test_kicked_comparator_leaves_the_other_rows_plain(provider):
    """Only the comparator family's transforms are kicked: the run's other rotations stay Ross-Selinger, so its RS count is
    the plain hybrid's less the comparator rows' rotations."""
    plain = provider.hybrid(0.01, "semiclassical")
    r = R.price_hybrid(provider, "semiclassical", "A")
    cmp_rot = sum(x["perRound"] * x["rotations"] for x in plain["census"] if x["slot"].startswith("cmp"))
    assert r["rsRotations"] == plain["rotations"] - plain["rounds"] * cmp_rot
