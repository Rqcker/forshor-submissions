"""Full-board compositions ForShor-Rust prices, through the intake and the publication path, on the verifier's replies.

Each entry is verified (`verify_only`) and published (`publish_from`) on the pinned verifier's recorded replies, and every
published row must be the price its verification sealed:

* catalytic-b2 beside the HRS-PP-hybrid, alone and beside a catalytic Step 2: the verifier bills it per comparator slot
  (B2 owns the slots it kicks, at one width, on the gradient the steps share) and the publisher prices it as `fullRun.primitive`;
* catalytic-b2 beside the approximate-QFT driver and a catalytic Step 2, and beside the driver and a global fallback method:
  B2 kicks the driver's own controlled phases too, and the method re-synthesises B2's gradient preparation;
* a fallback method on the family the driver builds: it synthesises the driver's own controlled phases;
* a catalytic Step 2 on the reference run, whose max_error funds 1e-2 only: the design is priced at 1e-2 and the tighter
  presets publish the run without it, exactly as the intake scoped and sealed them.
"""
from __future__ import annotations

import math
from pathlib import Path

import pytest

from test_af_kick_publication import verify_and_publish

DELTAS = ("1e-2", "3e-4", "1e-4", "1e-6")
CASES = {
    "b2_hyb": ("hybrid", DELTAS),
    "b2_hyb_step2": ("hybrid", DELTAS),
    "b2_drv_step2": ("aqft", ("1e-2",)),
    "b2_drv_globalfb": ("aqft", ("1e-2",)),
    "drv_workfb": ("aqft", ("1e-2",)),
    "x_step2": (None, DELTAS),
}


@pytest.mark.parametrize("name", sorted(CASES))
def test_composition_publishes_at_its_sealed_price(tmp_path: Path, name: str):
    beside, deltas = CASES[name]
    bills, rows = verify_and_publish(tmp_path, f"full_compose_{name}")
    assert sorted(rows) == sorted(("full", d) for d in deltas)
    for d in deltas:
        item = rows[("full", d)]
        assert item["row"]["qubits"] == bills[f"full/{d}"]["Q"]
        assert math.isclose(item["row"]["T"], bills[f"full/{d}"]["T"], rel_tol=1e-9)
        run = item["panel"]["fullRun"]
        if name.startswith("b2_"):
            prim = run["primitive"]
            assert prim["primitive"] == "catalyticB2"
            assert "synthesis" in run or item["row"]["T"] == prim["rankedT"]
            assert beside in run
        if name == "drv_workfb":
            assert run["synthesis"]["sites"]["work"]["rotations"] == sum(r["rotations"] * r["calls"] for r in run["aqft"]["roles"])
        if name == "x_step2":
            stepped = "readoutQft" in run and bool(run["readoutQft"].get("phaseSteps"))
            assert stepped == (d == "1e-2")
