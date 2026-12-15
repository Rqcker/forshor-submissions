"""DL18 (af/build18 `8af0e74e6`, wb-frozen-DL18): the printed `.shave` documents' certificate fields, pinned.

`data/shave/dl18/dl18_certificates.json` holds every accepted `.shave` pilot cell's certificate, certificate status, label
theorem / theorem_plain / lean_qubits_status and kick blocks, read off `forshor_shave_menu_pilot <cell>` on the frozen
workbench (the template policy and tree). Five whole documents (`*.json.gz`) are bound and priced end to end. The rule
(`HANDOVER_SUBS_CERT18`, `build18/CERT_COVERAGE.md`): "certified" with the theorem's name only where the printed
document names a covering theorem (kick-form J5 and plain hybrid on the policy board, the quotient boards, the PP kick's
product); everything the document marks derived stays derived, and every kick-form board's Q stays derived.
"""
import gzip
import json
from pathlib import Path

import pytest

import sys as _sys
_sys.path.insert(0, str(Path(__file__).resolve().parent))      # `dl18_b2`

DATA = Path(__file__).resolve().parent / "data" / "shave" / "dl18"
CELLS = json.loads((DATA / "dl18_certificates.json").read_text())["cells"]
TEMPLATE = Path(__file__).resolve().parent / "data" / "shave" / "template_b15" / "template_pp.policy.json"


def _doc(cell):
    # PREAUDIT B2: a DL18 kick-form / banded print is refused as printed (`test_dl18_s_kick_and_banded_labels_are_refused_
    # as_printed`); bound here as the fixed printer labels it (`dl18_b2.relabelled`)
    from dl18_b2 import relabelled
    return relabelled(json.loads(gzip.decompress((DATA / f"{cell}.json.gz").read_bytes())))


def _circuit(cfg):
    return "hybrid" if cfg.get("submitted_comparator") else "j5"


def _banded(cfg):
    qft = ((cfg.get("submitted_full_run") or {}).get("design") or {}).get("qft") or {}
    return any((v or {}).get("target") == "approximate" for v in qft.values())


def test_every_printed_kick_block_is_the_route_s_certificate():
    from export_v2 import shave_kick_scoped as sks
    seen = 0
    for cell, c in CELLS.items():
        for _board, cert in (c["kick_full_board_certificates"] or {}).items():
            ro = c["config"]["submitted_readout"]
            want = (sks.KICK_TREE_J5_STATUS if c["tree"] else sks.KICK_FULL_STATUS[(_circuit(c["config"]), ro)])
            assert cert == {"peak": sks.KICK_PEAK, "status": want}, cell
            assert (want.startswith("certified: ") and c["certificate"] == cert["status"].split(" ")[1]) or \
                (want.startswith("derived") and c["certificate"] == "derived"), cell
            seen += 1
    assert seen == 11


def test_every_printed_pp_kick_certificate_is_the_route_s():
    from export_v2 import shave_kick_scoped as sks
    got = [cell for cell, c in CELLS.items() if c["shave_kick_certificate"]]
    assert got and all(CELLS[cell]["shave_kick_certificate"] == sks.PP_KICK_CERTIFICATE for cell in got)
    assert all(CELLS[cell]["pp_certificate"].startswith("certified: Shor.AF.prod_approx") for cell in got)


def test_a_label_names_no_theorem_exactly_under_a_kick_form_or_banded_qfts():
    for cell, c in CELLS.items():
        kicked = bool(c["kick_full_board_certificates"])
        none = c["label"].get("theorem") == "none (derived)"
        assert none == (kicked or _banded(c["config"])), cell
        if none:
            assert c["label"]["lean_qubits_status"].startswith("derived (not Lean-certified)") and c["label"]["theorem_plain"]
            if not kicked:
                assert c["certificate"] == "derived"                                  # a banded run: nothing composes it


#: the full board's figures at n = 2048 (a pilot cell at another width, PP-14's 17,290, is not a 2048 row this route prices)
BOARD_FIGURES = {12893, 8799, 8495, 8496, 4399, 4400, 4412}


def label_off_board(c):
    return c["label"].get("lean_qubits") not in BOARD_FIGURES


def test_every_printed_label_and_certificate_passes_the_route_s_check():
    from export_v2 import shave_ir
    checked = 0
    for cell, c in CELLS.items():
        cfg = c["config"]
        if (cfg.get("submitted_phase_leaf") or {}).get("form") == "signed_product":
            continue                                       # #101: held with its charge (test_shave_provider's template pins)
        if label_off_board(c):
            continue
        cmp_ = "hybrid" if cfg.get("submitted_comparator") else "scratch"
        variant = ("cut" if cfg.get("submitted_hybrid_approx_ct") else "flag" if cfg.get("submitted_hybrid_step3") else "plain")
        label = c["label"]
        why = shave_ir.full_circuit_check(label, cfg["submitted_readout"], cmp_, label["lean_qubits"],
                                          certificate=c["certificate"], tree=c["tree"],
                                          variant=variant if cmp_ == "hybrid" else None,
                                          kick=bool(c["kick_full_board_certificates"]), band=_banded(cfg))
        assert why is None, (cell, why)
        if c["kick_full_board_certificates"] and not c["tree"]:
            # the OVER case CERT_COVERAGE found: the plain circuit's theorem on a kick-form run is refused
            plain = (shave_ir.CERTIFICATES[(cmp_, cfg["submitted_readout"])])
            assert "certified by" in shave_ir.full_circuit_check(label, cfg["submitted_readout"], cmp_, label["lean_qubits"],
                                                                 certificate=plain, tree=False, kick=True)
        checked += 1
    assert checked >= 40


CASES = {
    # cell: (pricing keywords, Q, status, shave.certificate, the kick block's status prefix)
    "F-8": ({"measured": True, "design": {"data": {"backend": "catalytic", "target": "exact"}}}, 8886, "derived",
            "Shor.AF.j5_semiclassical_kick", "certified: Shor.AF.j5_semiclassical_kick"),
    "K-3": ({"measured": True, "hybrid": True, "design": {"comparator": {"backend": "catalytic", "target": "exact"}}}, 4493,
            "derived", "Shor.AF.hybrid_measured_kick", "certified: Shor.AF.hybrid_measured_kick"),
    "F-13": ({"measured": True, "design": {f: {"backend": "ross_selinger", "max_error": "25e-5", "target": "approximate"}
                                           for f in ("data", "scratch", "work")}}, 8799, "derived", "derived", None),
    "PP-19jm": ({"measured": True, "aqft": {"schema": "forshor.aqft-driver/v1", "scratch": {"choice": "directCT", "t": 40}}},
                # PREAUDIT m1 (owner ruling 2026-12-13): derived until a named theorem composes j5AqftR_peakA with J5's
                8799, "derived", "Hybrid.J5Aqft.j5AqftR_measured", None),
}


@pytest.mark.slow
@pytest.mark.parametrize("cell", sorted(CASES))
def test_a_dl18_document_binds_and_prices_with_its_certificate(cell):
    from export_v2 import engine, pricing, shave_ir, shave_provider as sp
    kw, q, status, cert, kick = CASES[cell]
    eng = engine.load()
    pp = sp.ShavedProvider(eng.tables.Policy.from_json(json.loads(TEMPLATE.read_text())))
    doc = _doc(cell)
    pp.ir_agreement = shave_ir.check(doc, pp, roots=[(False, 2048, 2048), (True, 2048, 2048)])
    v = pricing.price_views(pp, "x", "1e-2", ["full"], **kw)["full"]
    assert (v["shave"]["qubits"], v["shave"]["qubitsStatus"], v["shave"]["certificate"]) == (q, status, cert)
    if kick:
        printed = doc["shave_kick_full_board"]["certificate"]
        assert v["full"]["afKick"]["certificate"] == printed and printed["status"].startswith(kick)
    # the same document with the plain circuit's certificate (the pre-DL18 OVER) is refused
    if kick:
        bad = json.loads(json.dumps(doc))
        bad["certificate"] = shave_ir.CERTIFICATES[("hybrid" if kw.get("hybrid") else "scratch", "semiclassical")]
        pp.ir_agreement = shave_ir.check(bad, pp, roots=[(False, 2048, 2048), (True, 2048, 2048)])
        with pytest.raises(ValueError, match="R:shave-full-circuit"):
            pricing.price_views(pp, "x", "1e-2", ["full"], **kw)


@pytest.mark.slow
def test_the_tree_s_j5_in_kick_form_is_derived():
    from export_v2 import engine, pricing, shave_ir, shave_provider as sp
    engine.load()
    doc = _doc("T-4")
    pt = sp.ShavedTreeProvider.of_raw(doc["raw"])
    pt.ir_agreement = shave_ir.tree_agreement(doc, pt)
    v = pricing.price_views(pt, "x", "1e-2", ["full"], primitive=doc["submitted_primitive"])["full"]
    assert (v["shave"]["qubitsStatus"], v["shave"]["certificate"]) == ("derived", "derived")
    assert v["full"]["afKick"]["certificate"] == doc["shave_kick_full_board"]["certificate"]


@pytest.mark.parametrize("path", ["T-4.json.gz", "bpy/j5-uniform-semi.json.gz", "bpy/tree-j5-uniform-semi.json.gz"])
def test_the_kick_ir_reader_counts_the_printed_census(path):
    # K3 (M6w): the printed kicked product's `kick_ir` (forshor.kick-ir/v1, symbolic), counted at the board's call with the
    # engine's own instantiator, is the printed census: sites, ANDs, Toffolis, CNOTs and register kicks
    from export_v2 import shave_kick_scoped as sks
    doc = json.loads(gzip.decompress((DATA / path).read_bytes()))
    sk = doc["shave_kick"]
    got, cen = sks.kick_ir_census(sk["kick_ir"]), sk["census"]
    assert (got["sites"], got["and"], got["toffoli"], got["cnot"]) == (cen["sites"], cen["and"], cen["toffoli"], cen["cnot"])
    assert got["kregs"] == sorted([e["m"], e["signed"], e["count"]] for e in cen["kregs"])
    # a printed IR that drops a kick is seen
    bad = json.loads(json.dumps(sk["kick_ir"]))

    def drop_one(n):
        if isinstance(n, dict):
            if n.get("op") == "KICK":
                return {"op": "seq", "body": []}
            return {k: drop_one(v) for k, v in n.items()}
        return [drop_one(v) for v in n] if isinstance(n, list) else n
    leaf = next(t for t in bad["templates"] if t["name"] in ("kick_leaf", "kick_tree_leaf") or t["name"].endswith("_leaf"))
    leaf["body"] = drop_one(leaf["body"])
    assert sks.kick_ir_census(bad)["sites"] < got["sites"]


def test_dl18_s_kick_and_banded_labels_are_refused_as_printed():
    # PREAUDIT B2: every DL18 kick-form or banded full-board print headlines `qubits_status` "Lean-certified" beside
    # `theorem: none (derived)`; the checker refuses each (printed != priced) until Lean's printer labels them derived
    import sys
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from dl18_b2 import B2_REFUSAL, labels, needs_relabel
    from export_v2 import shave_ir
    seen = 0
    for path in sorted(DATA.rglob("*.json.gz")):
        doc = json.loads(gzip.decompress(path.read_bytes()))
        if not needs_relabel(doc):
            continue
        for lab in labels(doc):
            if lab.get("theorem") != "none (derived)":
                continue
            why = shave_ir.full_circuit_check(lab, doc.get("submitted_readout", "coherent"),
                                              "hybrid" if doc.get("submitted_comparator") else "scratch",
                                              lab.get("lean_qubits", 0), kick=True)
            assert why is not None and B2_REFUSAL in why, (path.name, why)
            seen += 1
    assert seen >= 15


@pytest.mark.slow
@pytest.mark.parametrize("cell, board, leaf, q, status", [
    ("T-11", "full", None, 8799, "lean-certified"),     # synthesis-only design (synthesis := direct: no measured ancilla;
                                                        # the label names j5TreeSemiclassical_peak2048, as Lean prints it)
    ("T-13", "full", None, 8799, "derived"),            # a banded data family
    ("T-16h", "pp", {"form": "signed_product"}, 5459, "derived"),     # the tree hybrid + #101's PP board (charge 1,363)
    ("T-16h", "full", {"form": "signed_product"}, 9858, "derived")])
def test_the_tree_route_binds_dl18_s_tree_prints(cell, board, leaf, q, status):
    # PREAUDIT M2: the tree route refused these Lean prints (T-11 / T-13: only kick or quotient designs were passed; T-16h's PP
    # board: the tree agreement did not record `pp_qubit_label.signed_product_leaf`)
    from tree_route import verify
    _provider, rec = verify.shave_tree_priced(_doc(cell), board, leaf)
    p = rec["prices"]["1e-2"]
    assert (p["qubits"], p["qubitsStatus"]) == (q, status), (cell, board)
