"""PREAUDIT_DL18 B1: J5 + the approximate-QFT driver documents through the real intake path.

`policy_from_lean` (the verifier route, `--qualify-readout`: a `.shave` driver takes it, `policy_verifier.submitted_shave_aqft`)
builds the file (stood in for: ForShor's printed DL18 document, `forshor_build`) and binds the document with
`shave_document`; the driver beside the scratch comparator is J5's, not the hybrid's cuts (`bind_shave_hybrid_options`).
Each of the four Lean-printed cells PP-19j / PP-19jm / PP-19a / PP-19as (wb-frozen-DL18, the template policy) binds, and the
provider then prices it at J5's Q with the document's `aqft_driver` record held to the price. The tests before this one
called `shave_ir.check` directly and missed the intake's refusal."""
import copy
import gzip
import json
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parents[2]))           # the repository root (`scripts.ci.policy_source`)
DATA = HERE / "data" / "shave" / "dl18"
from test_primitive_gate import template  # noqa: E402,F401  (fixture)

IMPORTS = ("import ForShor.ShorVerification.Framework.OverflowMode\n"
           "import ForShor.ShorVerification.Framework.AqftDriver\n")
MEASURED = "def submittedDesign : Shor.SubmissionDesign := { readout := .semiclassical }"
SHAVE = "def submittedOverflow : Shor.OverflowMode := .shave"
CELLS = {   # cell: (driver body, readout, Q)
    "PP-19j": ("work := .directCT 40, dataCarry := .directCT 40, scratch := .directCT 40", "coherent", 12893),
    "PP-19jm": ("scratch := .directCT 40", "semiclassical", 8799),
    "PP-19a": ("work := .arithmeticCT 40", "coherent", 12893),
    "PP-19as": ("scratch := .arithmeticCT 40", "coherent", 12893),
}


def _source(template, driver, readout):
    first = template.index("import ")
    text = template[:first] + IMPORTS + template[first:]
    decl = ([MEASURED] if readout == "semiclassical" else []) + [
        f"def submittedAqftDriver : Shor.AqftDriver := {{ {driver} }}", SHAVE]
    end = "end PolicySubmission"
    assert text.count(end) == 1
    return text.replace(end, "\n".join(decl) + f"\n\n{end}")


@pytest.mark.slow
@pytest.mark.parametrize("cell", sorted(CELLS))
def test_a_j5_driver_document_binds_through_the_intake_and_prices(cell, template, tmp_path, monkeypatch):
    import intake_v2
    from export_v2 import engine, mapping, pricing, request
    from scripts.ci import policy_source
    driver, readout, q = CELLS[cell]
    doc = json.loads(gzip.decompress((DATA / f"{cell}.json.gz").read_bytes()))
    for name, module in list(sys.modules.items()):
        if name.endswith("policy_source") and hasattr(module, "shave_boards"):
            monkeypatch.setattr(module, "shave_boards", lambda: frozenset({"pp", "full"}))
            monkeypatch.setattr(module, "plain_shave_only", lambda: False)  # exercise the wider research menu
    monkeypatch.setattr(intake_v2, "forshor_build", lambda *a, **k: copy.deepcopy(doc))
    source = _source(template, driver, readout)
    policy_source.validate(source)
    eng = engine.load()
    policy_json, printed = intake_v2.policy_from_lean(eng, source, tmp_path, tmp_path / "w", qualify_readout=True)
    provider = intake_v2.shave_document(eng, printed, "pp", source)
    from export_v2.shave_provider import HYBRID_STEP3_DEFAULT
    assert provider.comparator == "scratch" and not provider.hybrid_cuts and provider.hybrid_step3 == HYBRID_STEP3_DEFAULT
    v = pricing.price_views(provider, "x", "1e-2", ["full"], aqft=request.aqft_of(printed),
                            **({"measured": True} if readout == "semiclassical" else {}))["full"]
    row = mapping.ranked_price_of(provider.panel(v, board="full", epoch="e", row_id="r" * 44, delta="1e-2",
                                                 verification={})["fullRun"])
    assert row["qubits"] == q and v["shave"]["certificate"] == printed["certificate"]
    assert v["full"]["afAqft"]["budget"]["allowanceUpper"] == printed["aqft_driver"]["allowance_upper"]
    # the hybrid's reading of the same driver stays where it was: beside the hybrid comparator it is the cuts
    hybrid_doc = {**copy.deepcopy(printed), "submitted_comparator": intake_v2.COMPARATOR_LABEL}
    with pytest.raises(intake_v2.Refused, match="R:shave-hybrid"):
        intake_v2.bind_shave_hybrid_options(type("P", (), {"set_hybrid": lambda *a, **k: None})(), hybrid_doc, None)
