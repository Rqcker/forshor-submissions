"""audit/entry20 #4 (lane Bpy, patch 0006): the J5 driver's printed `aqft_driver` record is required and bound, on both
boards.

The record is held to the price role by role: role, family, width, calls, template, choice and its parameter, the
per-call bound (upper decimal and rule), the allowance's upper decimal and the pool. On a tree it is also held to the
tree's own construction:
- the circuit is `j5AqftTreeCoreR`, `…RB` with a band, or `…RK` in kick form;
- the certificate is `full_board.certificate`: `derived`, or the tree kick estimate;
- the peak certificate states no policy theorem.

The tree record is checked last, so a print that binds everything else is refused only for it. Every current tree
driver print names the policy core. The hybrid's driver-merged cuts are not a J5 driver and carry no record
(`test_shave_driver_merge.py`, `test_shave_cuts_kick.py`).

The fixtures are unedited prints. Every mutated copy below is a refusal control, never a pass."""
import copy
import gzip
import json
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
SHAVE = HERE / "data" / "shave"


def _doc(rel):
    return json.loads(gzip.decompress((SHAVE / f"{rel}.json.gz").read_bytes()))


@pytest.fixture(scope="module")
def eng():
    from export_v2 import engine
    return engine.load()


def _tree(doc):
    from tree_route import verify
    with pytest.raises(verify.Stop) as stop:
        verify.shave_tree_priced(doc, "full", None)
    return str(stop.value.args[-1])


def _t20j():
    from dl18_b2 import relabelled
    return relabelled(_doc("b20/T-20j"))


def test_the_tree_record_of_t20j_is_refused_for_its_policy_core_last():
    msg = _tree(_t20j())
    assert "names the circuit \"Hybrid.J5Aqft.j5AqftCoreR" in msg and "'Hybrid.J5Aqft.j5AqftTreeCoreR'" in msg


@pytest.mark.parametrize("what,needle", [
    ("missing", "prints no aqft_driver record"),
    ("allowance 91e-9 -> 0", "the document's allowance '0'"),                  # entry20's executed control
    ("allowance + 1e-9", "the document's allowance"),
    ("pool", "pool"),
    ("a role scoped away", "roles"),
    ("a role added", "roles"),
    ("calls + 1", "roles"),
    ("width + 1", "roles"),
    ("no choice", "choice"),
    ("no method", "choice"),
    ("scalar choice", "choice"),
    ("float parameter", "choice"),
    ("choice parameter", "choice"),
    ("per-call bound", "bound per call"),
    ("bound rule", "bound per call"),
    ("schema", "is not a forshor.shave-aqft-driver/v1 record")])
def test_a_missing_scoped_or_wrong_tree_record_is_refused_before_its_provenance(what, needle):
    d = _t20j()
    r = d["aqft_driver"]
    if what == "missing":
        d.pop("aqft_driver")
    elif what.startswith("allowance 91e-9"):
        assert r["allowance_upper"] == "91e-9"
        r["allowance_upper"] = "0"
    elif what == "allowance + 1e-9":
        r["allowance_upper"] = "92e-9"
    elif what == "pool":
        r["pool"] = "1/100"
    elif what == "a role scoped away":
        r["roles"] = []
    elif what == "a role added":
        r["roles"] = r["roles"] + [dict(r["roles"][0], role="work", family="work")]
    elif what == "calls + 1":
        r["roles"][0]["calls"] += 1
    elif what == "width + 1":
        r["roles"][0]["width"] += 1
    elif what == "no choice":
        del r["roles"][0]["choice"]
    elif what == "no method":
        del r["roles"][0]["choice"]["choice"]
    elif what == "scalar choice":
        r["roles"][0]["choice"] = "arithmeticCT"
    elif what == "float parameter":
        c = r["roles"][0]["choice"]
        c["t"] = float(c["t"])
    elif what == "choice parameter":
        c = r["roles"][0]["choice"]
        k = "t" if "t" in c else "m"
        c[k] += 1
    elif what == "per-call bound":
        r["roles"][0]["bound_per_call_upper"] = "0"
    elif what == "bound rule":
        r["roles"][0]["bound_rule"] = "truncBound" if r["roles"][0]["bound_rule"] == "ctBound" else "ctBound"
    else:
        r["schema"] = "forshor.shave-aqft-driver/v0"
    msg = _tree(d)
    assert "R:shave-aqft" in msg and needle in msg, msg


@pytest.mark.parametrize("field,value", [
    ("circuit", "Hybrid.J5Aqft.j5AqftTreeCoreRK (the kick core on an unkicked run)"),
    ("circuit", "Hybrid.J5Aqft.j5AqftTreeCoreRB (the banded core on an unbanded run)"),
    ("certificate", "Hybrid.J5Aqft.j5AqftR_coherent"),
    ("certificate", "Hybrid.J5Aqft.KickCert.j5AqftTreeK_measured"),           # the kick estimate on an unkicked run
    ("peak_certificate", "Hybrid.J5Aqft.j5AqftR_peakA : J5AqftPeakRAStmt P")])
def test_the_tree_record_s_provenance_must_be_the_tree_s(field, value):
    d = _t20j()
    d["aqft_driver"]["circuit"] = "Hybrid.J5Aqft.j5AqftTreeCoreR (per multiplication; through ofTreeShaved)"
    d["aqft_driver"]["certificate"] = d["full_board"]["certificate"]
    d["aqft_driver"]["peak_certificate"] = "derived (not Lean-certified): the tree's J5 figure"
    d["aqft_driver"][field] = value
    assert "R:shave-aqft: the tree's driver record" in _tree(d)


# ---------------------------------------------------------------------------------------------- the policy board

def _policy(eng, d):
    import intake_v2
    from export_v2 import mapping, pricing, phase_leaf
    pp = intake_v2.shave_document(eng, d, "pp")
    view = pricing.price_views(pp, "x", "1e-2", ["full"], aqft=d["submitted_aqft_driver"], leaf=phase_leaf.Leaf("uniform"),
                               measured=True)["full"]
    return view, mapping.ranked_price_of(pp.panel(view, board="full", epoch="e", row_id="r" * 40, delta="1e-2",
                                                  verification={})["fullRun"])


def test_the_policy_record_binds_role_by_role(eng):
    """G20's PP-19km (unedited) binds, its record included: every role's per-call bound is the price's."""
    d = _doc("dl19_g20/PP-19km")
    view, ranked = _policy(eng, d)
    assert ranked["qubits"] == 8886
    for x, r in zip(d["aqft_driver"]["roles"], view["full"]["afAqft"]["roles"]):
        assert (x["bound_per_call_upper"], x["bound_rule"]) == (r["boundPerCallUpper"], r["boundRule"])


@pytest.mark.parametrize("what", ["missing", "allowance 0", "per-call bound", "calls + 1"])
def test_a_missing_or_wrong_policy_record_is_refused(eng, what):
    d = _doc("dl19_g20/PP-19km")
    r = d["aqft_driver"]
    if what == "missing":
        d.pop("aqft_driver")
    elif what == "allowance 0":
        r["allowance_upper"] = "0"
    elif what == "per-call bound":
        r["roles"][-1]["bound_per_call_upper"] = "0"
    else:
        r["roles"][0]["calls"] += 1
    with pytest.raises(ValueError, match="R:shave-aqft"):
        _policy(eng, d)


def test_an_offline_price_needs_no_record(eng):
    """No printed document (the template policy): nothing to bind, so no record is asked for."""
    from export_v2 import pricing, phase_leaf, shave_provider as sp
    pol = json.loads((SHAVE / "template_b15" / "template_pp.policy.json").read_text())
    pp = sp.ShavedProvider(eng.tables.Policy.from_json(pol))
    v = pricing.price_views(pp, "x", "1e-2", ["full"], aqft=_doc("dl19_g20/PP-19km")["submitted_aqft_driver"],
                            leaf=phase_leaf.Leaf("uniform"), measured=True)["full"]
    assert v["full"]["afKick"]["qubits"] == 8886
