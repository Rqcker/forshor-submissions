"""M1 #18 supplement (lane Bpy): T-20jk, the tree's J5 + the approximate-QFT driver in kick form, on the real tree route.

The predictions were locked before this code: `lanes/Bpy/PREDICT_T20JK.md`, sha256 `7208bffc…`. They come from the
actual tree, `dl10_tree_template_j5_semiclassical.json`, the shipped tree T-20jk prints as `raw`:
- W 48, g 0;
- Q 8,888 = 8792 + 2 W (D4tree `t20jk_peak`);
- the census and T below.

The prints are used unedited:
- `b20fit/T-20jk.json.gz` is lane B's delivered print: `lanes/Bpy/b20fit/T-20jk.json` byte for byte (sha `9509de3d…`;
  B20fit-on-G20 `68e49b70`). Its label cites `TreePilot.t20jk_peak`, with `theorem_plain` the tree J5's. It binds. The
  citation holds on its exact coverage, with the shipped tree as its subject. No pinned build proves it, so the Q stays
  derived.
- `b20fit/T-20jk-153413a0.json.gz` is lane Bpy's earlier print of B20fit `153413a0` (label `none (derived)`). It also
  binds, derived.
- `dl19_g20/T-20jk.json.gz` is G20's original, the refusal control. Its label lost `theorem_plain`, its driver
  certificate is the policy core's, and its `kick_ir` is omitted.

In-memory copies of B's print are negative controls only, never a pass."""
import gzip
import json
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
SHAVE = HERE / "data" / "shave"
Q, STRICT, W, SITES, AND, TOF = 8888, 8889, 48, 101_948_673_645, 475_740_720, 23_021_369_280
T = 20161348000884.027
CLAIMED = 1.1798838372004238e-05
PEAK = "Hybrid.J5Aqft.KickCert.TreePilot.t20jk_peak"
PLAIN = "Shor.PhaseProductLowerer.ReferenceAF.j5TreeSemiclassical_peak2048"
TREE_K = "Hybrid.J5Aqft.KickCert.j5AqftTreeK_measured"


def _doc(where, name="T-20jk"):
    return json.loads(gzip.decompress((SHAVE / where / f"{name}.json.gz").read_bytes()))


@pytest.fixture(scope="module")
def eng():
    from export_v2 import engine
    return engine.load()


#: the source's leaf declaration the T-20jk cell carries (`t20jkCell`: `leaf := .uniform`, the Ross-Selinger primitive), as
#: the tree route passes it (`shave_tree_priced(…, leaf)`); None is a source declaring `submittedPrimitive := .catalyticB2`
UNIFORM = {"form": "uniform"}


def _route(doc, leaf=UNIFORM):
    from tree_route import verify
    return verify.shave_tree_priced(doc, "full", leaf)


def _tree_view(doc):
    """The tree route's own pricing call (`shave_tree_priced`'s hooks), returning (provider, view)."""
    import intake_v2
    from export_v2 import pricing
    from tree_route import verify
    provider = intake_v2.shave_tree_document(doc, doc["raw"])
    from export_v2 import phase_leaf
    hooks = {"measured": True, "leaf": phase_leaf.parse_leaf(doc) or phase_leaf.Leaf("uniform"),
             **verify._tree_kick_options(doc, "full", UNIFORM)}
    return provider, pricing.price_views(provider, "tree (shave)", "1e-2", ["full"], **hooks)["full"]


def _refused(doc, rid, leaf=UNIFORM):
    from tree_route import verify
    with pytest.raises(verify.Stop) as stop:
        _route(doc, leaf)
    assert rid in str(stop.value.args[-1]), stop.value.args[-1]
    return str(stop.value.args[-1])


def test_b_s_delivered_print_holds_the_locked_predictions_as_printed():
    d = _doc("b20fit")
    fb, lab = d["shave_kick_full_board"], d["full_board"]["qubit_label"]
    assert (fb["W"], fb["g"], fb["qubits"]["Q"], fb["qubits"]["strict"]) == (W, 0, Q, STRICT) and Q == 8792 + 2 * W
    assert (fb["census"]["sites"], fb["census"]["and"], fb["census"]["toffoli"]) == (SITES, AND, TOF)
    assert (lab["theorem"], lab["theorem_plain"], lab["qubits"], lab["qubits_plain"]) == (PEAK, PLAIN, Q, 8799)
    assert d["full_board"]["certificate"] == d["aqft_driver"]["certificate"] == TREE_K
    assert fb["lowerer"].startswith("Hybrid.J5Aqft.j5AqftTreeCoreRK ") and fb["kick_ir"]["representation"] == "symbolic"


#: audit/entry20 #4: every current tree driver print's `aqft_driver` record names the POLICY core (`j5AqftCoreR`). The tree
#: record is checked last (`shave_view.full_view`), so this refusal, and no other, means every other printed field bound.
RECORD_REFUSAL = "the tree's driver record names the circuit \"Hybrid.J5Aqft.j5AqftCoreR"
#: (fixture dir, name): the tree driver kick prints, all unedited
PRINTS = [("b20fit", "T-20jk"), ("b20fit", "T-20jk-153413a0"), ("guard", "T-20jk"), ("guard", "ALT-oneQubit")]


def _record_only(doc, leaf=UNIFORM):
    """The real tree route (`shave_tree_priced`) on `doc`: refused, and only for the record's provenance."""
    msg = _refused(doc, "R:shave-aqft", leaf)
    assert RECORD_REFUSAL in msg, msg
    return msg


def _price_only(doc):
    """The tree's own price of a print's cell with no document, through the production functions the view prices with:
    `ShavedTreeProvider.of_raw`, `shave_aqft_driver.driver_of` / `rows` / `ledger`, `shave_kick_scoped.scopes_of` /
    `price_scoped`. Returns (provider, block, rows, scopes)."""
    from export_v2 import phase_leaf, shave_aqft_driver as D, shave_kick_scoped as S, shave_provider as sp
    tp = sp.ShavedTreeProvider.of_raw(doc["raw"])
    scopes = S.scopes_of(None, phase_leaf.Leaf("uniform"), None, standalone=False)
    rs = D.rows(tp.coherent(0.01), D.driver_of(doc["submitted_aqft_driver"]))
    return tp, S.price_scoped(tp, "j5", "semiclassical", scopes, driver={"rows": rs, "allowance": D.ledger(rs)}), rs, scopes


@pytest.mark.parametrize("where,name", PRINTS)
def test_every_tree_driver_kick_print_binds_up_to_its_record_and_is_refused_for_it(where, name):
    _record_only(_doc(where, name))


def test_b_s_delivered_print_numbers_are_the_tree_s_own_price():
    from fractions import Fraction
    d = _doc("b20fit")
    _tp, m, _rs, _sc = _price_only(d)
    fb = d["shave_kick_full_board"]
    assert (m["qubits"], m["qubitsStrict"], m["params"]["W"], m["params"]["g"]) == (Q, STRICT, W, 0) == \
        (fb["qubits"]["Q"], fb["qubits"]["strict"], fb["W"], fb["g"])
    assert (m["sites"], m["AND"], m["TOF"], m["catalystQubits"], m["carries"]) == (SITES, AND, TOF, W - 3, W - 3)
    assert (fb["census"]["sites"], fb["census"]["and"], fb["census"]["toffoli"]) == (SITES, AND, TOF)
    assert m["T"] == pytest.approx(T, rel=1e-12) and float(Fraction(m["driver"]["claimed"])) == CLAIMED
    assert m["driver"]["replacedScopes"] == ["qftScratch"]


def test_b_s_kick_ir_counts_the_census():
    """The printed symbolic tree `kick_ir` (`treeDriverKickIr`), counted by the engine's instantiator: one measured round's
    kick sites x 4095 rounds = the printed census = the price."""
    from test_shave_mixed_driver import _ir_round_sites
    assert _ir_round_sites(_doc("b20fit"), "kick_readout_round") * 4095 == SITES


def test_g20_s_original_is_refused_as_printed():
    assert "theorem_plain" in _refused(_doc("dl19_g20"), "R:shave-full-circuit")


STALE = {"the policy board's mixed core": "Hybrid.J5Aqft.j5AqftCoreRK (per multiplication; J5's core in kick form)",
         "the unkicked tree driver core": "Hybrid.J5Aqft.j5AqftTreeCoreR (per multiplication; through ofTreeShaved)",
         "the banded core on an unbanded run": "Hybrid.J5Aqft.j5AqftTreeCoreRKB (per multiplication; banded)",
         "the plain tree J5 kick core": "Shor.AF.KickLower.lowerGateK P t (ofTreeShaved P t)"}


@pytest.mark.parametrize("what", list(STALE))
def test_a_stale_kick_lowerer_is_refused(what):
    d = _doc("b20fit")
    d["shave_kick_full_board"]["lowerer"] = STALE[what]
    assert "stale" in _refused(d, "R:shave-ir")


@pytest.mark.parametrize("cert,aqft,rid", [
    ("Hybrid.J5Aqft.j5AqftR_measured", "Hybrid.J5Aqft.j5AqftR_measured", "R:shave-full-circuit"),     # the policy core's
    ("Hybrid.J5Aqft.j5AqftK_semiclassical_peak2048", None, "R:shave-full-circuit"),                  # D4's policy run
    ("Shor.PhaseProductLowerer.ReferenceAF.j5Tree_semiclassical_correct", None, "R:shave-full-circuit"),  # plain tree J5
    (TREE_K, "derived", "R:shave-aqft")])                                    # the driver record not the board's
def test_a_wrong_certificate_is_refused(cert, aqft, rid):
    d = _doc("b20fit")
    d["full_board"]["certificate"] = cert
    d["aqft_driver"]["certificate"] = aqft or cert
    _refused(d, rid)


@pytest.mark.parametrize("field,name", [
    ("theorem", "Hybrid.J5Aqft.j5AqftK_semiclassical_peak2048"),                # D4's policy-board mixed peak
    ("theorem", "Hybrid.J5Aqft.j5AqftR_runPeak2048"),                           # B20's policy run bound
    ("theorem_plain", "Shor.PhaseProductLowerer.ReferenceAF.j5Semiclassical_peak2048"),   # the policy J5's
    ("theorem_plain", "none (derived)")])
def test_no_policy_theorem_is_substituted_on_the_tree_label(field, name):
    d = _doc("b20fit")
    d["full_board"]["qubit_label"][field] = name
    _refused(d, "R:shave-full-circuit")


GUARDS = dict(leaf_uniform=True, negation_one_qubit=True, eligible=True, label_q=(Q, Q))


def test_tree_peak_and_error_require_their_own_print_bridges(monkeypatch):
    from export_v2 import shave_kick_scoped as S, shave_provider as sp
    tp, kb, rows, scopes = _price_only(_doc("b20fit"))
    names = {S.T20JK_COVERED_PEAK, S.TREE_DRIVER_KICK_MEASURED}
    monkeypatch.setattr(sp, "pinned_theorems", lambda: frozenset(names))

    def peak():
        return S.t20jk_peak_coverage(tp, "semiclassical", scopes, rows, kb, theorem=S.T20JK_COVERED_PEAK, **GUARDS)

    assert peak()["pinned"] is None
    names.add(S.TREE_DRIVER_MEASURED_BRIDGE)
    assert S.tree_driver_kick_eligibility("semiclassical", scopes)["pinned"] == S.TREE_DRIVER_MEASURED_BRIDGE
    assert peak()["pinned"] is None
    names.add(S.T20JK_PRINTED_PEAK)
    assert peak()["pinned"] == S.T20JK_PRINTED_PEAK
    assert S.t20jk_peak_coverage(tp, "semiclassical", scopes, rows, kb, **GUARDS)["pinned"] is None


def test_the_pilot_citation_s_subject_is_the_shipped_tree_only():
    """`TreePilot.t20jk_peak` is stated for `TreePolicySubmission.policy` of the build checked (the shipped tree). The same
    priced run on another tree is not covered under that name, its subject first; every other guard is required too."""
    from export_v2 import shave_kick_scoped as S, shave_provider as sp
    tp, kb, rows, scopes = _price_only(_doc("b20fit"))
    other = sp.ShavedTreeProvider.of_raw(json.loads((SHAVE / "dl11_sample_tree_hybrid_measured.json").read_text())["raw"])
    cov = S.t20jk_peak_coverage(other, "semiclassical", scopes, rows, kb, **GUARDS)
    assert not cov["covered"] and cov["why"] == ["the shipped tree (the pilot theorem's subject, TreePolicySubmission.policy)"]
    assert S.t20jk_peak_coverage(tp, "semiclassical", scopes, rows, kb, **GUARDS)["covered"]
    assert S.t20jk_peak_coverage(other, "semiclassical", scopes, rows, kb, theorem=S.T20JK_COVERED_PEAK, **GUARDS)["covered"]
    for name in (S.T20JK_PEAK, S.T20JK_COVERED_PEAK):
        for change in ({"negation_one_qubit": False}, {"negation_one_qubit": None}, {"leaf_uniform": False},
                       {"eligible": False}, {"label_q": (Q, Q + 1)}, {"label_q": None}, {"design": {"work": "x"}},
                       {"fallback": {"global": "mixed_fallback"}}, {"banded": True}):
            assert not S.t20jk_peak_coverage(tp, "semiclassical", scopes, rows, kb, theorem=name,
                                             **{**GUARDS, **change})["covered"], (name, change)
        assert not S.t20jk_peak_coverage(tp, "coherent", scopes, rows, kb, theorem=name, **GUARDS)["covered"]
        assert not S.t20jk_peak_coverage(tp, "semiclassical", scopes, rows, {**kb, "params": {"W": 65}}, theorem=name,
                                         **GUARDS)["covered"]
        assert not S.t20jk_peak_coverage(tp, "semiclassical", scopes, rows, {**kb, "qubits": Q + 1}, theorem=name,
                                         **{**GUARDS, "label_q": (Q + 1, Q + 1)})["covered"]
        assert not S.t20jk_peak_coverage(tp, "semiclassical", scopes,
                                         rows + [{"role": "work", "choice": "directCT", "parameter": 40}], kb, theorem=name,
                                         **GUARDS)["covered"]
    assert not S.t20jk_peak_coverage(tp, "semiclassical", scopes, rows, kb, theorem="Hybrid.J5Aqft.other",
                                     **GUARDS)["covered"]


def test_the_pilot_citation_needs_the_uniform_leaf_declared():
    """A source declaring `submittedPrimitive := .catalyticB2` (the rotations leaf) prints the same selector, and Lean's guard
    is false for it (`t20jkCovered`: the Ross-Selinger primitive with the uniform leaf): refused when cited."""
    assert "uniform leaf" in _refused(_doc("b20fit"), "R:shave-full-circuit", leaf=None)


@pytest.mark.parametrize("what", ["claim + 1", "window + 1", "sites + 1", "W + 1", "kick_ir names no driver"])
def test_b_s_print_altered_numbers_are_refused(what):
    d = _doc("b20fit")
    fb = d["shave_kick_full_board"]
    if what == "claim + 1":
        fb["driver_scopes"]["claimed"]["driver"]["num"] = str(int(fb["driver_scopes"]["claimed"]["driver"]["num"]) + 1)
    elif what == "window + 1":
        fb["qubits"]["windows"]["multiplication kick (carries)"] += 1
    elif what == "sites + 1":
        fb["census"]["sites"] += 1
    elif what == "W + 1":
        fb["W"] += 1
    else:
        fb["kick_ir"].pop("driver")
    _refused(d, "R:shave-ir")


def test_b_s_print_against_the_wrong_policy_is_refused(eng):
    """The document bound to another tree's record (DL11's sample tree) fails the tree law; read as a policy board's
    document it is not one."""
    import intake_v2
    other = json.loads((SHAVE / "dl11_sample_tree_hybrid_measured.json").read_text())["raw"]
    d = _doc("b20fit")
    assert other != d["raw"]
    with pytest.raises(intake_v2.Refused):
        intake_v2.shave_tree_document(d, other)
    with pytest.raises((intake_v2.Refused, ValueError, KeyError)):
        intake_v2.shave_document(eng, d, "pp")


def test_a_band_beside_the_tree_driver_in_kick_form_is_the_treeband_cell():
    """Patch 0007: no longer refused by name; its price and print are D2tree's treeband cell (`test_shave_tree_kick_band.py`).
    Offline (no document) the shipped tree's price is the locked one."""
    from export_v2 import pricing, phase_leaf
    from export_v2.shave_provider import ShavedTreeProvider
    d = _doc("b20fit")
    band = {"backend": "ross_selinger", "target": "approximate", "max_error": "25e-5"}
    v = pricing.price_views(ShavedTreeProvider.of_raw(d["raw"]), "t", "1e-2", ["full"], aqft=d["submitted_aqft_driver"],
                            leaf=phase_leaf.Leaf("uniform"), measured=True, design={"work": band})["full"]
    assert (v["full"]["afKick"]["qubits"], v["full"]["afKick"]["params"]["W"], v["shave"]["qubitsStatus"]) == (8886, 47, "derived")


# ------------------------------------------------- D4tree's resolved guard: `TreeMenu.t20jk_covered_peak` (patch 0005)
#: The only authoritative fixtures for the new name (D4tree `FROM_D4TREE_NEGATION.md`): `guard/*.json.gz`, the document
#: lines of `lanes/Bpy/guardprint/GuardPrint3.check.log`. `GuardPrint3.lean` (sha256 `0ad74f0b…`) is D4tree's verified
#: `GuardPrinter.lean` (`faea9dfe…`) byte for byte, plus three `treePolicyMainFull` calls, run on qBraid wb-frozen-DL19 (rc 0).
#: The cells are the shipped T-20jk, and the bands-only tree `[1]` with `negation := .oneQubit` / `.scratch`.
COVERED = "Hybrid.J5Aqft.KickCert.TreeMenu.t20jk_covered_peak"
GUARD_CELLS = {"T-20jk": (COVERED, False, 48, 8888, 101_948_673_645),
               "ALT-oneQubit": (COVERED, False, 47, 8886, 93_620_131_605),
               "ALT-scratch": ("none (derived)", True, 47, 8886, 93_620_131_605)}


def _guard(name):
    return _doc("guard", name)


def _view_with(doc, provider_raw, leaf=UNIFORM):
    """Pricing with the printed document and a separately supplied bound record (`shave_tree_document(doc, raw)`)."""
    import intake_v2
    from export_v2 import phase_leaf, pricing
    from tree_route import verify
    provider = intake_v2.shave_tree_document(doc, provider_raw)
    hooks = {"measured": True, "leaf": phase_leaf.Leaf("uniform"), **verify._tree_kick_options(doc, "full", leaf)}
    return pricing.price_views(provider, "tree (shave)", "1e-2", ["full"], **hooks)["full"]


def test_guardprint3_fixtures_are_the_print_unedited():
    import hashlib
    sums = {rest.split(" ", 1)[0]: h for h, rest in (line.split("  ", 1)
                                                      for line in (SHAVE / "guard" / "SHA256SUMS").read_text().splitlines())}
    for name, (thm, bit, w, q, sites) in GUARD_CELLS.items():
        line = gzip.decompress((SHAVE / "guard" / f"{name}.json.gz").read_bytes())
        assert hashlib.sha256(line).hexdigest() == sums[name]
        d = json.loads(line)
        lab, fb = d["full_board"]["qubit_label"], d["shave_kick_full_board"]
        assert (lab["theorem"], d["raw"]["scratch_negation"], fb["W"], fb["qubits"]["Q"], fb["census"]["sites"]) == \
            (thm, bit, w, q, sites) and type(d["raw"]["scratch_negation"]) is bool
        assert lab["theorem_plain"] == PLAIN and fb["lowerer"].split(" ", 1)[0] == "Hybrid.J5Aqft.j5AqftTreeCoreRK"
    assert _guard("ALT-oneQubit")["raw"]["tree"] == [1] != _guard("T-20jk")["raw"]["tree"]


@pytest.mark.parametrize("name", ["T-20jk", "ALT-oneQubit"])
def test_the_resolved_citation_covers_any_qualifying_tree(name):
    """The new name holds on the resolved cell's own tree (no shipped-tree identity), every guard established from the
    print (the printed and bound `scratch_negation` both exactly false, the label's Q, the declared uniform leaf); the tree's
    own price is the print's. The route refuses the print only for its record (above)."""
    from export_v2 import shave_kick_scoped as S
    _thm, _bit, w, q, _sites = GUARD_CELLS[name]
    d = _guard(name)
    tp, m, rs, scopes = _price_only(d)
    assert (m["qubits"], m["params"]["W"]) == (q, w) == (d["shave_kick_full_board"]["qubits"]["Q"], d["shave_kick_full_board"]["W"])
    lab = d["full_board"]["qubit_label"]
    cov = S.t20jk_peak_coverage(tp, "semiclassical", scopes, rs, m, theorem=lab["theorem"], leaf_uniform=True,
                                negation_one_qubit=S.one_qubit_negation(d["raw"], tp.raw), eligible=True,
                                label_q=(lab["qubits"], lab["lean_qubits"]))
    assert cov["covered"] and cov["theorem"] == COVERED and cov["subject"].startswith("the resolved cell's own tree")
    assert not any("shipped" in k for k in cov["hypotheses"]) and cov["W"] == w
    assert cov["pinned"] == "Hybrid.J5Aqft.KickCert.TreeMenu.t20jk_printed_peak"


def test_the_pilot_name_on_the_alternate_tree_is_refused_by_its_subject():
    d = _guard("ALT-oneQubit")
    d["full_board"]["qubit_label"]["theorem"] = PEAK                   # the old, shipped-only theorem
    assert "the shipped tree" in _refused(d, "R:shave-full-circuit")


def test_the_scratch_alternate_is_a_regression_control():
    """ALT-scratch (`negation := .scratch`): the boards require the one-qubit negation (`tree_route.board`), and its
    printed label (derived, plain figure 13,196 under the scratch negation) is not this route's full-board price: refused
    as printed, and refused citing the new name."""
    from tree_route import board
    with pytest.raises(board.BoardRefused):
        board.check(_guard("ALT-scratch")["raw"], "full")
    _refused(_guard("ALT-scratch"), "R:shave-full-circuit")
    d = _guard("ALT-scratch")
    d["full_board"]["qubit_label"]["theorem"] = COVERED
    _refused(d, "R:shave-full-circuit")


@pytest.mark.parametrize("bit", ["absent", None, 0, 1, "false", True])
def test_the_new_citation_needs_the_printed_bit_exactly_false(bit):
    """`raw.scratch_negation` read strictly from the printed document, the bound record supplied separately (and
    correct): absent, null, 0 / 1, a string or true does not establish the one-qubit negation."""
    good = _guard("T-20jk")["raw"]
    d = _guard("T-20jk")
    if bit == "absent":
        d["raw"].pop("scratch_negation")
    else:
        d["raw"]["scratch_negation"] = bit
    with pytest.raises(ValueError, match="one-qubit negation"):
        _view_with(d, good)


def test_the_new_citation_needs_the_bound_bit_false_too():
    """The bound record's bit must agree: a record with the scratch negation beside a printed false is not established."""
    bad = dict(_guard("T-20jk")["raw"], scratch_negation=True)
    with pytest.raises(ValueError, match="one-qubit negation"):
        _view_with(_guard("T-20jk"), bad)


@pytest.mark.parametrize("bit", ["absent", None, 0, "false"])
def test_the_real_route_refuses_a_malformed_bit_at_the_mirror(bit):
    """On the real route the record's shape is checked first (`mirror.validate_raw`: exactly four fields, boolean options)."""
    from tree_route import mirror
    d = _guard("T-20jk")
    if bit == "absent":
        d["raw"].pop("scratch_negation")
    else:
        d["raw"]["scratch_negation"] = bit
    with pytest.raises(mirror.BadDocument, match="unexpected fields|options must be booleans"):
        _route(d)


def test_the_old_pilot_theorem_keeps_its_subject_pin_and_the_negation():
    """B's delivered print (pilot name, the shipped tree): with the bound record's bit true it is not covered, refused by
    the negation guard before the record."""
    bad = dict(_doc("b20fit")["raw"], scratch_negation=True)
    with pytest.raises(ValueError, match="one-qubit negation"):
        _view_with(_doc("b20fit"), bad)


def test_the_new_citation_needs_the_uniform_leaf_declared():
    assert "uniform leaf" in _refused(_guard("T-20jk"), "R:shave-full-circuit", leaf=None)


def test_the_negation_bit_reader_is_strict():
    from export_v2 import shave_kick_scoped as S
    assert (S.raw_negation_bit({"scratch_negation": False}), S.raw_negation_bit({"scratch_negation": True})) == (False, True)
    for raw in ({}, {"scratch_negation": None}, {"scratch_negation": 0}, {"scratch_negation": 1},
                {"scratch_negation": "false"}, None, []):
        assert S.raw_negation_bit(raw) is None
    f, t = {"scratch_negation": False}, {"scratch_negation": True}
    assert (S.one_qubit_negation(f, f), S.one_qubit_negation(f, t), S.one_qubit_negation(t, f)) == (True, False, False)
    assert S.one_qubit_negation({}, f) is None and S.one_qubit_negation(f, {"scratch_negation": 0}) is None


def test_the_scratch_bit_alone_is_rejected_at_identical_numbers():
    """ALT-oneQubit and ALT-scratch print the same kick figures (W 47, Q 8,886, the same census); only the negation differs.
    ALT-oneQubit passes every check up to its record; the same document with the bit set to true, printed and bound, is
    refused by the negation guard (which runs before the record)."""
    a, s = _guard("ALT-oneQubit"), _guard("ALT-scratch")
    ka, ks = a["shave_kick_full_board"], s["shave_kick_full_board"]
    assert (ka["W"], ka["g"], ka["qubits"]["Q"], ka["census"]) == (ks["W"], ks["g"], ks["qubits"]["Q"], ks["census"])
    assert (a["raw"]["tree"], a["raw"]["bands"]) == (s["raw"]["tree"], s["raw"]["bands"])
    assert (a["raw"]["scratch_negation"], s["raw"]["scratch_negation"]) == (False, True)
    with pytest.raises(ValueError, match="names the circuit"):
        _view_with(a, a["raw"])
    t = _guard("ALT-oneQubit")
    t["raw"]["scratch_negation"] = True
    with pytest.raises(ValueError, match="one-qubit negation"):
        _view_with(t, dict(t["raw"]))




# ------------------------------------------------- the wire (D4tree FROM_D4TREE_NEGATION: the universal theorem ends at the
# in-memory `Lean.Json`; the merged, compressed, framed and externally decoded document is checked on these three prints)
def _wire(name):
    """The GuardPrint3 document line exactly as printed (`Json.compress`, no LF), decompressed from the fixture."""
    return gzip.decompress((SHAVE / "guard" / f"{name}.json.gz").read_bytes())


def _record_of(line: bytes):
    """The tree route's record of one executable run printing `line` (stdout framing as the route reads it)."""
    return {"returncode": 0, "stdout": "some build output\n" + line.decode("utf-8") + "\n", "stderr": ""}


@pytest.mark.parametrize("name", list(GUARD_CELLS))
def test_the_wire_carries_the_bit_as_one_json_literal(name):
    from tree_route import verify
    bit = GUARD_CELLS[name][1]
    b = _wire(name)
    assert b.count(b'"scratch_negation":') == 1
    assert (b'"scratch_negation":' + (b"true" if bit else b"false")) in b           # a JSON literal, not "false" / 0 / null
    d = json.loads(b, object_pairs_hook=verify._no_repeated_keys)                    # strict external decoding
    assert type(d["raw"]["scratch_negation"]) is bool and d["raw"]["scratch_negation"] is bit
    assert verify._document(_record_of(b)) == d                                       # the route's own framing and decoding


def test_the_alternates_differ_in_the_raw_bit_only_and_the_shipped_raw_is_b_s():
    a, s, t = (json.loads(_wire(n)) for n in ("ALT-oneQubit", "ALT-scratch", "T-20jk"))
    assert {k for k in a["raw"] if a["raw"][k] != s["raw"][k]} == {"scratch_negation"}
    assert t["raw"] == _doc("b20fit")["raw"]


@pytest.mark.parametrize("name", ["T-20jk", "ALT-oneQubit"])
def test_the_decoded_wire_reaches_the_record_check_on_the_real_route(name):
    """Decoded by the route itself (`_document`), then routed: everything binds, including the strict bit, and the only
    refusal is the record's provenance (audit/entry20 #4)."""
    from tree_route import verify
    _record_only(verify._document(_record_of(_wire(name))))


def test_the_decoded_scratch_wire_is_refused():
    from tree_route import verify
    _refused(verify._document(_record_of(_wire("ALT-scratch"))), "R:shave-full-circuit")


@pytest.mark.parametrize("variant", ["repeated false-then-true", "repeated true-then-false"])
def test_a_repeated_bit_on_the_wire_does_not_decode(variant):
    from tree_route import verify
    b = _wire("T-20jk")
    first, second = (b"false", b"true") if variant.startswith("repeated false") else (b"true", b"false")
    b = b.replace(b'"scratch_negation":false', b'"scratch_negation":' + first + b',"scratch_negation":' + second, 1)
    with pytest.raises(verify.Stop) as stop:
        verify._document(_record_of(b))
    assert "repeated key" in str(stop.value.args[-1])


@pytest.mark.parametrize("literal", [b'"false"', b"0", b"null", b'"true"', b"1"])
def test_a_non_boolean_bit_on_the_wire_is_refused_at_the_mirror(literal):
    from tree_route import mirror, verify
    b = _wire("T-20jk").replace(b'"scratch_negation":false', b'"scratch_negation":' + literal, 1)
    d = verify._document(_record_of(b))
    with pytest.raises(mirror.BadDocument, match="options must be booleans"):
        _route(d)
