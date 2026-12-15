"""PREAUDIT_DL18 B2: DL18's kick-form and banded full-board labels headline the unkicked (exact-QFT) figure with
`qubits_status` "Lean-certified" beside `theorem: none (derived)`, so `shave_ir.full_circuit_check` refuses them (printed !=
priced). The Lean printer fix (in progress) labels them derived. Tests that bind such a DL18 print take `relabelled(doc)`,
the document as the fixed printer will label it, after asserting that the print itself is refused."""
import copy

B2_REFUSAL = "printed as certified"


def _fix(label):
    if isinstance(label, dict) and label.get("theorem") == "none (derived)" and \
            str(label.get("qubits_status", "")).lower().startswith(("lean-certified", "certified")):
        label["qubits_status"] = label.get("lean_qubits_status") or "derived (not Lean-certified)"
        return True
    return False


def needs_relabel(doc) -> bool:
    return any(_fix(copy.deepcopy(lab)) for lab in labels(doc))


def labels(doc):
    out = [doc.get("qubit_label")]
    if isinstance(doc.get("full_board"), dict):
        out.append(doc["full_board"].get("qubit_label"))
    return [lab for lab in out if isinstance(lab, dict)]


def relabelled(doc):
    """`doc` with every kick-form / banded label's `qubits_status` derived, as the fixed printer will print it."""
    out = copy.deepcopy(doc)
    for lab in labels(out):
        _fix(lab)
    return out
