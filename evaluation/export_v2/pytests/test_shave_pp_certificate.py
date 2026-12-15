"""A PP panel cites its own product, never its companion order-finding run."""
import gzip
import json
from pathlib import Path

import pytest

DATA = Path(__file__).parent / "data" / "shave"


def document(cell):
    return json.loads(gzip.decompress((DATA / (cell + ".json.gz")).read_bytes()))


@pytest.mark.slow
@pytest.mark.parametrize("cell", ["dl18/T-3", "dl18/T-16h", "g20/T-4", "dl18/bpy/j5-plain-semi", "g19/PP-4"])
def test_product_and_run_have_separate_certificates(cell):
    import intake_v2
    from export_v2 import engine, pricing
    from tree_route import verify

    doc = document(cell)
    leaf = doc.get("submitted_phase_leaf")
    if "raw" in doc:
        provider, record = verify.shave_tree_priced(doc, "pp", leaf)
        assert record["irAgreement"]["certificate"] == doc["pp_certificate"]
    else:
        provider = intake_v2.shave_document(engine.load(), doc, "pp")
    hooks = {}
    if leaf:
        hooks["leaf"] = intake_v2.compiled_leaf(doc)
    if "submitted_primitive" in doc:
        hooks["primitive"] = doc["submitted_primitive"]
    standalone = pricing.price_views(provider, cell, "1e-2", ["pp"], **hooks)["pp"]
    if doc.get("submitted_comparator"):
        hooks["hybrid"] = True
    both = pricing.price_views(provider, cell, "1e-2", ["full", "pp"], measured=doc["submitted_readout"] == "semiclassical", **hooks)
    full = doc.get("full_board", doc)
    assert both["full"]["shave"]["certificate"] == full["certificate"] == provider.ir_agreement["certificate"]
    assert both["full"]["shave"]["certificateStatus"] == full["certificate_status"]
    for view in (standalone, both["pp"]):
        panel = provider.panel(view, board="pp", epoch="e", row_id="0" * 40, delta="1e-2", verification={})
        sh = panel["shave"]
        assert sh["certificate"] == sh["irAgreement"]["certificate"] == doc["pp_certificate"] != full["certificate"]
        assert sh["certificateStatus"] is None and "certificateStatus" not in sh["irAgreement"]
        if leaf or "shave_kick" in doc:
            assert sh["qubitsStatus"] == "derived"
        if "shave_kick" in doc:
            assert "prod_approx" in sh["certificate"] and panel["afKick"]["printed"]["verified"]


@pytest.mark.parametrize("cell", ["dl18/T-3", "dl18/bpy/j5-plain-semi"])
def test_no_pp_proof_from_equal_qubits_or_a_run_name(cell):
    from export_v2 import engine, pricing, shave_provider

    doc = document(cell)
    if "raw" in doc:
        provider = shave_provider.ShavedTreeProvider.of_raw(doc["raw"])
        field = "ppSubviewCertificate"
    else:
        policy = json.loads((DATA / "template_b15/template_pp.policy.json").read_bytes())
        provider = shave_provider.ShavedProvider(engine.load().tables.Policy.from_json(policy))
        field = "ppCertificate"
    run = doc.get("full_board", doc)
    envelope = {"schema": doc["schema"], "certificate": run["certificate"], "certificateStatus": run["certificate_status"]}
    for source in (None, envelope, {**envelope, field: run["certificate"]}):
        provider.ir_agreement = source
        sh = pricing.price_views(provider, cell, "1e-2", ["pp"])["pp"]["shave"]
        assert sh["qubits"] == 4096 and sh["certificate"] is None and sh["certificateStatus"] is None
