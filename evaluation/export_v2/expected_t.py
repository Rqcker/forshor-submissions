"""The expected-T price of a full run: one shape for every method whose T is an expectation.

Expected-T results are published, labelled "expected T" and ranked by expected T. The methods
are the synthesis methods (`fallback_overlay`: KLMPP fallback and mixed fallback by the engine's laws, and certified
Ross-Selinger words priced by their measured mean, at a site's rotations), the phase-step fallback (fallback words at a
modular-multiplication step's phase sites). adaptiveB3 is not one of them: on the full board it is the projection itself (`full_board_b3`), not a term. Each producer
hands this module
its TERMS; `compose` adds them to the deterministic price the panel would otherwise rank and returns the block the panel
carries as `fullRun.expected`. The site's contract (`results-v2.ts` `expectedTSchema`, `checkPanel`) is the same shape,
key for key.

  fullRun.expected = {tKind: "expected", T, qubits, baseT, baseQubits, methods, terms}
  term             = {method, scope, sites, T, qubits, rule, ruleSha256, basis}

  T      = baseT + sum(term.T)          (a term's T is signed: expected minus deterministic, for its scope)
  qubits = baseQubits + sum(term.qubits)
  methods = the terms' distinct methods, sorted

`mapping.ranked_price_of` ranks this block first, and `mapping.row_of` marks the row `tKind: "expected"` exactly then.
"""
from __future__ import annotations

import math
from typing import Any, Dict, List

METHODS = ("phase-step-fallback", "rotation-direct", "rotation-fallback", "rotation-mixed-fallback")
TKIND = "expected"
KEYS = ("tKind", "T", "qubits", "baseT", "baseQubits", "methods", "terms")
TERM_KEYS = ("method", "scope", "sites", "T", "qubits", "rule", "ruleSha256", "basis")


def term(*, method: str, scope: str, sites: int, T: float, qubits: int, rule: str, ruleSha256: str,
         basis: str) -> Dict[str, Any]:
    """One re-synthesised scope's contribution, validated."""
    if method not in METHODS:
        raise ValueError(f"expected-T method {method!r} is not one of {list(METHODS)}")
    if not (isinstance(sites, int) and sites >= 1 and isinstance(qubits, int) and qubits >= 0):
        raise ValueError(f"expected-T term {scope!r}: sites must be positive and qubits non-negative integers")
    if not (isinstance(T, (int, float)) and math.isfinite(T)):
        raise ValueError(f"expected-T term {scope!r}: T must be a finite number")
    if not (len(scope) <= 80 and len(rule) <= 80 and len(basis) <= 400 and len(ruleSha256) == 64):
        raise ValueError(f"expected-T term {scope!r}: a text field is too long or the sha256 is not 64 hex digits")
    return {"method": method, "scope": scope, "sites": sites, "T": float(T), "qubits": qubits, "rule": rule,
            "ruleSha256": ruleSha256, "basis": basis}


def compose(base: Dict[str, Any], terms: List[Dict[str, Any]]) -> Dict[str, Any]:
    """`fullRun.expected` from the deterministic ranked price `base` (its `T` and `qubits`) and the terms."""
    if not 1 <= len(terms) <= 16:
        raise ValueError("an expected price needs 1 to 16 terms")
    for t in terms:
        if set(t) != set(TERM_KEYS):
            raise ValueError(f"an expected-T term has keys {sorted(t)}, not {sorted(TERM_KEYS)}")
    T = float(base["T"]) + math.fsum(t["T"] for t in terms)
    if not (math.isfinite(T) and T > 0):
        raise ValueError(f"an expected T of {T!r} is not a positive count")
    return {"tKind": TKIND, "T": T, "qubits": int(base["qubits"]) + sum(t["qubits"] for t in terms),
            "baseT": float(base["T"]), "baseQubits": int(base["qubits"]),
            "methods": sorted({t["method"] for t in terms}), "terms": [dict(t) for t in terms]}


def check(block: Dict[str, Any], base: Dict[str, Any]) -> Dict[str, Any]:
    """The site's arithmetic, restated: a block that does not hold it is refused before it is ranked."""
    if set(block) != set(KEYS) or block["tKind"] != TKIND:
        raise ValueError("not a fullRun.expected block")
    rebuilt = compose(base, block["terms"])
    if not (math.isclose(rebuilt["T"], block["T"], rel_tol=1e-12) and rebuilt["qubits"] == block["qubits"]
            and rebuilt["methods"] == block["methods"] and math.isclose(block["baseT"], float(base["T"]), rel_tol=1e-12)
            and block["baseQubits"] == int(base["qubits"])):
        raise ValueError("a fullRun.expected block does not add up from the deterministic price it starts from")
    return block
