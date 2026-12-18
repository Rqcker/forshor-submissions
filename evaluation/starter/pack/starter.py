#!/usr/bin/env python3
"""ForShor quantum circuit optimization: minimize Q x T for one order-finding run in the multiplicative group of integers modulo N, or for a standalone PhaseProduct or PhaseTripleProduct.

    python starter.py price POLICY.json [--n 2048] [--delta 0.01] [--no-full] [--json OUT.json]
        PP or PTP banded policy (site policy JSON). Board T at EXACT widths (the board derives them; a declared
        width ladder is ignored, with a notice), both engines, the exact ladder; Q, the live-qubit peak, and the
        score Q x T, with where it would rank among the pack's starting policies (not the live board);
        ForShor's scanned widths as a labelled cross-check; for PP also the full order-finding run on ForShor's
        exact-width IR (exact register widths, balanced split for unequal operands), with upstream ForShor's
        scanned-width IR as a cross-check. A policy that asks for a negation method other than the default is refused.
    python starter.py forshor-doc policy.json [--delta 0.01] [--source Policy.lean] [--json OUT.json]
        ForShor's printed policy document (`lake exe forshor_policy_submission --balanced > policy.json`): the full run priced from the document's own IR and from the converted policy; the two must
        agree (the site's harness stage 5). An exact-width document ("exact" width rule) is checked on the board's IR, an
        upstream (scanned-width) document on upstream's IR, the board's cross-check.
        A semiclassical document (`--balanced --readout submitted`, with or without a per-family QFT design) is priced as the
        boards price it: each board's row T and Q at the four deltas (or at --delta), the readout alone and the readout with the
        design, the catalyst register, and the rule fingerprints the published panel carries. Whatever hosted intake refuses
        is refused by name, with no price. `--source` also checks the export against your Policy.lean.
    python starter.py template POLICY.json [--out Policy.lean] [--forshor FORSHOR_DIR | --lib ForShor]
        a PP site policy written as the submission file, TableGeneration/Submission/Policy.lean (ForShor's PolicyTemplate format). The imports name
        ForShor's Lean library, `ForShor`. `--forshor` checks it against your ForShor checkout. A PhaseProduct file ends with the
        bit-sliced adder declaration `def slicedAdd : Bool := true` (a new submission's default: every shifted add is priced as one
        adder of width `w2 - sh`); delete it to price shifted adds the legacy way. A PhaseTripleProduct file has no such line.
    python starter.py lean-input POLICY.json [--out policy.lean-input.json]
        the input document of the policy check (PP) / the PhaseTripleProduct harness (PTP) Lean checkers.
    python starter.py examples [--check]
        price every example; --check compares with the pinned outputs in examples/expected/.

Lean decides correctness; nothing here runs Lean. The T counts are Qualtran's (the site's engine, vendored in
engine/, sources and sha256 in MANIFEST.json); they are counted in Python, not proved in Lean.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import re
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

HERE = Path(__file__).resolve().parent
ENGINE = Path(os.environ.get("FORSHOR_STARTER_ENGINE", HERE / "engine")).resolve()
sys.path.insert(0, str(ENGINE))
sys.path.insert(0, str(HERE / "harness"))
sys.path.append(str(HERE))                  # export_v2/: the boards' readout and QFT design rules

import site_engine  # noqa: E402,F401  (binds the vendored Qualtran before anything imports qualtran)
from site_engine import DEFAULT_DELTA, SITE_MODEL_VERSION  # noqa: E402
from site_engine import crosscheck as xc  # noqa: E402
from site_engine import frontier as fr  # noqa: E402
from site_engine import library as lib  # noqa: E402
from tcost import score as ts  # noqa: E402
from tcost import tables as tt  # noqa: E402
from policy_options import check_coherent_export, check_table_options  # noqa: E402

N = 2048
SCHEMA = "forshor-starter.price/1"
EXAMPLES = HERE / "examples"

#: The site's intake (`site_engine/intake.py`, PLAN_v2 Stage 13): keys a submitter might use to declare widths. The
#: PP and PTP boards derive exact widths themselves and ignore these; never a rejection. Kept identical (tested).
WIDTH_KEYS = ("declared_ladder", "ladder", "width_ladder", "widths", "child_width", "child_widths", "exact_ladder",
              "scan_ladder", "ladder_2048", "width_rule")
IGNORED_WIDTHS_NOTICE = ("This policy declares a width ladder or widths ({keys}). The board ignores them: it derives the "
                         "exact widths itself (the least width at which every reachable register value and child operand "
                         "fits, floor limbs) and prices at those.")
#: The site's label for Q (`site_engine/frontier.py`, `policy_view.py`): the live-qubit peak, a formula over the policy's widths. The board
#: shows a more specific label for the nine PhaseProduct and six PhaseTripleProduct policies whose peak ForShor has checked in Lean.
QUBITS_LABEL = fr.QUBITS_LABEL_PEAK
BOARD_SNAPSHOT = EXAMPLES / "board_snapshot.json"
TRUST = ("T counted in Python (Qualtran), not proved in Lean; Q is the live-qubit peak, a formula over the policy's widths, not a Lean-proved "
         "count for your own policy. Lean certifies a policy's tables, thresholds and widths: through the policy check for PhaseProduct, "
         "and through ForShor's PhaseTripleProduct checks for PhaseTripleProduct; for the full run through ForShor's own check. "
         "The full-run census comes from ForShor's IR, matched to the compiled circuit at sampled widths, not proved at n = 2048.")


class StarterError(ValueError):
    pass


# ------------------------------------------------------------------------------------------------- helpers
def declared_width_keys(doc: Any) -> List[str]:
    found = set()

    def walk(x):
        if isinstance(x, dict):
            for k, v in x.items():
                if k in WIDTH_KEYS:
                    found.add(k)
                walk(v)
        elif isinstance(x, list):
            for v in x:
                walk(v)
    walk(doc)
    return sorted(found)


def accept_point_order_alias(x: Any, where: str = "policy") -> Any:
    """Return a copy of `x` in which every `pointOrder` key is spelled `point_order`.

    The site's panel files (`policyJson`) spell a band's key `pointOrder`; the engine and this pack's format spell it
    `point_order`. Both are accepted so a policy downloaded from the site prices as it is. A band that carries both
    spellings with different values is refused, because the pack cannot know which one is meant.
    """
    if isinstance(x, list):
        return [accept_point_order_alias(v, where) for v in x]
    if not isinstance(x, dict):
        return x
    out = {k: accept_point_order_alias(v, where) for k, v in x.items()}
    if "pointOrder" in out:
        camel = out.pop("pointOrder")
        if "point_order" in out and out["point_order"] != camel:
            raise StarterError(f"{where}: a band has both `pointOrder` and `point_order` with different values; keep one")
        out.setdefault("point_order", camel)
    return out


def accepted_policies(docs) -> list:
    """`Policy.from_json` of each doc (each band's table is checked as it is read), refusing what the boards refuse: no policy, or a
    policy with no bands (Lean reads `[]` as "not entered"; `Policy.leaf` is the schoolbook baseline). Unlike the engine's
    `checked_policies` it allows different tables of the same k in different bands, as the boards and both Lean checks do."""
    pols = [tt.Policy.from_json(d) for d in docs]
    if not pols:
        raise tt.TableError("no policy in the document")
    for p in pols:
        if not p.bands:
            raise tt.TableError(f"{p.name or p.mode}: no bands (not entered); Policy.leaf is the schoolbook baseline")
    return pols


def read_json(path: Path) -> Any:
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except json.JSONDecodeError as e:
        raise StarterError(f"{path}: not valid JSON: {e.msg} (line {e.lineno})") from None
    except UnicodeDecodeError:
        raise StarterError(f"{path}: file must be UTF-8") from None
    except OSError as e:
        raise StarterError(f"cannot read {path}: {e.strerror}") from None


def load(path: Path) -> tuple:
    doc = accept_point_order_alias(read_json(path), str(path))
    check_negation(doc)
    try:
        check_table_options(doc)
        pols = accepted_policies(tt.policy_docs(doc))
    except tt.TableError as e:
        raise StarterError(f"{path}: not an accepted policy: {e}")
    except (KeyError, TypeError, ValueError) as e:
        raise StarterError(f"{path}: malformed policy: {type(e).__name__}: {e}")
    return doc, pols


def ladder(P: tt.Policy, n: int) -> List[Dict[str, Any]]:
    """Level by level: width, k, table id (archive id, DP id, KMY id, or "pasted"). As the site's frontier."""
    origin = lib.table_origin()
    rows, w = [], n
    for T in tt.chain_for(P, n):
        rows.append({"width": w, "k": T.k, "table": origin.get(T.digest, "pasted"), "digest": T.digest[:12]})
        w = T.child_width(w, P.widths)
    rows.append({"width": w, "k": None, "table": "leaf", "digest": None})
    return rows


def ladder_str(rows) -> str:
    return " -> ".join(f"{r['width']}:{r['k'] if r['k'] else 'leaf'}" for r in rows)


def board_price(P: tt.Policy, n: int, delta: float) -> Dict[str, Any]:
    s = ts.score_policy(P, n, delta)
    cx = xc.cross_check(P, n, delta, tcost_score=s)
    g, tb = s["gate_counts"], s["t_breakdown"]
    rows = ladder(P, n)
    out = {"widths": P.widths, "T": s["t_count"], "ladder": [[r["width"], r["k"]] for r in rows],
           "ladder_str": ladder_str(rows), "tables": [r["table"] for r in rows if r["k"]],
           "rotations": g["rotation"], "toffoli_class": g["and"] + g["toffoli"] + g["cswap"],
           "ts_per_rotation": tb["ts_per_rotation"], "eps": tb["rotation_eps"],
           "engine2_T": cx["engine2"]["T"], "engines_agree": cx["agree"]}
    out["qubits"] = fr.live_peak_qubits(P, int(n))
    out["qubits_label"] = QUBITS_LABEL
    out["score"] = out["qubits"] * out["T"]
    if P.mode == tt.PAIR:
        rx, rz = xc.to_l2q(P).reserve_need(int(n), int(n))
        out["qubits_static_layout"] = 2 * int(n) + rx + rz       # a cross-check: every child slot gets a private workspace
    return out


def full_price(P: tt.Policy, n: int, delta: float, rule: Optional[str] = None) -> Dict[str, Any]:
    """The site's one full-run pricer (`site_engine.fullalg.price_full`). Default: the board, ForShor's exact-width IR
    (exact widths, balanced split), with upstream ForShor's scanned-width IR as a labelled cross-check.
    ``rule="scan"``: upstream's IR as the headline (what an upstream document is checked on)."""
    from site_engine import fullalg as fa
    r = fa.price_full(P, n, delta, detail=False, rule=rule)
    keep = ("T", "rotations", "T_per_rotation", "eps", "toffoli", "cnot", "ladder_str", "work_width",
            "m_bits", "lean_grid_leaf_T", "literal_lean_T", "trial_count", "end_to_end")
    out = {k: r[k] for k in keep if k in r}
    out.update(qubits=r["qubits_peak"], qubits_label=QUBITS_LABEL, qubits_static_layout=r["qubits_layout"], peak_extra=r["peak_extra"],
               negation=r["negate"], score=r["qubits_peak"] * r["T"])
    out.update(model=r["model"], tier=r["tier"], census_trust=r["census_trust"], width_rule=r["width_rule"],
               ir=("ForShor IR at exact widths (balanced split)" if r["width_rule"] != "scan"
                   else "upstream ForShor IR (scanned widths, no balanced split)"))
    sc = r.get("cross_checks", {}).get("forshor_scan_ir")
    if sc:
        out["forshor_scan_ir"] = {k: sc[k] for k in ("T", "qubits", "ladder_str", "label")}
    return out


def rank_on_board(board: str, score: float, n: int, delta: float) -> Optional[Dict[str, Any]]:
    """Where `score` (Q x T) would stand among the pack's starting policies (`examples/board_snapshot.json`, delta = 0.01, n = 2048 only).
    It is not the live board, which the page shows. Lower is better; a tie ranks with the earlier row, as the board does."""
    if n != N or delta != DEFAULT_DELTA or not BOARD_SNAPSHOT.is_file():
        return None
    snap = json.loads(BOARD_SNAPSHOT.read_text())
    rows = snap["boards"].get(board) or []
    if not rows:
        return None
    ahead = sum(1 for r in rows if r["score"] <= score)
    return {"rank": ahead + 1, "of": len(rows) + 1, "best_score": min(r["score"] for r in rows), "snapshot": snap["built"],
            "note": "against the pack's starting policies only (examples/board_snapshot.json), not the live board; the page shows the live board"}


def price_policy(P: tt.Policy, n: int, delta: float, full: bool) -> Dict[str, Any]:
    try:
        xc.to_l2q(P)                    # the site's intake: exact Toom-Cook identity of every table (PP and PTP)
    except Exception as e:  # noqa: BLE001
        raise StarterError(f"{P.name or P.mode}: a table fails the Toom-Cook check: {e}")
    E = P.with_widths("exact")
    rec = {"name": P.name, "mode": P.mode,
           "bands": [{"threshold": b.threshold, "k": b.table.k, "digest": b.table.digest[:12]} for b in P.bands],
           "board": board_price(E, n, delta)}
    rec["board"]["rank_on_board"] = rank_on_board("pp" if P.mode == tt.PAIR else "ptp", rec["board"]["score"], n, delta)
    S = P.with_widths("scan")
    sc = board_price(S, n, delta)
    rec["scan_cross_check"] = {"label": "ForShor scanned widths: a cross-check, not the board's price",
                               **{k: sc[k] for k in ("T", "ladder_str", "engine2_T", "engines_agree")}}
    if P.mode == tt.PAIR:
        rec["scan_cross_check"]["qubits_lean_static"] = sc["qubits_static_layout"]
        if full:
            rec["full_run"] = full_price(P, n, delta)
            rec["full_run"]["rank_on_board"] = rank_on_board("full", rec["full_run"]["score"], n, delta)
            kmax = max((b.table.k for b in P.bands), default=0)
            rec["full_run"]["forshor_check"] = (
                {"possible": True, "note": "every band has k <= 8: `starter.py template` writes the submission file Policy.lean for it"} if kmax <= 8 else
                {"possible": False, "note": f"a band has k = {kmax}: submissions take 1 < k <= 8, so this policy is priced on the full board but cannot be submitted as a Lean file"})
    return rec


def engine_info() -> Dict[str, Any]:
    man = HERE / "MANIFEST.json"
    return {"site_model": SITE_MODEL_VERSION,
            "manifest_sha256": hashlib.sha256(man.read_bytes()).hexdigest() if man.is_file() else None}


NEGATION_REFUSAL = ("the policy asks for negation {m!r}. ForShor's policies carry an optional `negation` (`oneQubit`, the default, or `scratch`), but "
                    "this pack prices every policy under the default `oneQubit`, so it prints no number for any other method. The hosted check prices "
                    "`negation := .scratch` from a `Policy.lean`, on one board, in a file with no other option. "
                    "Remove the key (or set it to \"oneQubit\") to price the policy here.")


def check_negation(doc: Any) -> None:
    def walk(x):
        if isinstance(x, dict):
            if "negation" in x and x["negation"] != "oneQubit":
                raise StarterError(NEGATION_REFUSAL.format(m=x["negation"]))
            for v in x.values():
                walk(v)
        elif isinstance(x, list):
            for v in x:
                walk(v)
    walk(doc)


def price(path: Path, n: int = N, delta: float = DEFAULT_DELTA, full: bool = True) -> Dict[str, Any]:
    doc, pols = load(path)
    keys = declared_width_keys(doc)
    return {"schema": SCHEMA, "input": Path(path).name, "n": n, "delta": delta,
            "declared_widths_ignored": keys,
            "widths_notice": IGNORED_WIDTHS_NOTICE.format(keys=", ".join(keys)) if keys else None,
            "policies": [price_policy(P, n, delta, full) for P in pols], "trust": TRUST}


# --------------------------------------------------------------------------------------- ForShor documents
FORSHOR_SCHEMA = "forshor.policy-submission/v1"


def _pt(p: Dict[str, Any]) -> str:
    """ForShor point dict -> site spelling (as the site's harness/forshor_verify.py). frac 0 is infinity."""
    if p["kind"] == "int":
        return str(int(p["z"]))
    m = int(p["m"])
    return "inf" if m == 0 else f"{1 if m > 0 else -1}/{abs(m)}"


def policy_from_doc(doc: Dict[str, Any], name: str = "forshor-policy") -> tt.Policy:
    bands = [tt.Band(int(b["threshold"]), tt.Table.from_json({"mode": tt.PAIR, "k": int(b["k"]),
                                                              "point_order": [_pt(p) for p in b["points"]],
                                                              "operations": b["ops"]})) for b in doc["bands"]]
    return tt.Policy(mode=tt.PAIR, bands=tuple(bands), name=name)


def read_source(path: Optional[Path]) -> Optional[str]:
    if path is None:
        return None
    try:
        return Path(path).read_text(encoding="utf-8")
    except UnicodeDecodeError:
        raise StarterError(f"{path}: file must be UTF-8") from None
    except OSError as e:
        raise StarterError(f"cannot read {path}: {e.strerror}") from None


LEAF_EXPORT_REFUSAL = ("the export carries a PhaseProduct leaf (submitted_phase_leaf), and this pack's local pricing does not "
                       "price one (it would price the export without it). Check the file with `./forshor check` and read its "
                       "price on the boards")


def check_source_binding(path: Path, source: Optional[str], doc: Dict[str, Any]) -> None:
    """With the submitted Policy.lean: hosted intake's check that the export names a full-run design exactly when the file
    declares one (and the source gate's rules for that declaration)."""
    if source is None:
        return
    from scripts.ci.policy_source import declared_leaf
    try:
        leaf = declared_leaf(source)
    except ValueError as error:          # a leaf declaration the source gate refuses, named as the gate names it
        raise StarterError(f"{path}: {error}") from None
    if leaf is not None:
        # Local pricing has no PhaseProduct leaf (no `phase_leaf` or `full_leaf_overlay` in this pack): pricing the
        # export without it would print a number that is not the submission's price.
        raise StarterError(f"{path}: submittedPhaseLeaf is declared, and this pack's local pricing does not price a "
                           "PhaseProduct leaf (it would price the file without it). Check the file with `./forshor check` "
                           "and read its price on the boards")
    import intake_v2
    try:
        intake_v2.check_full_run_binding(source, doc)
    except intake_v2.Refused as error:
        raise StarterError(f"{path}: {error.reason}") from None


def forshor_doc(path: Path, delta: Optional[float] = None, source_path: Optional[Path] = None) -> Dict[str, Any]:
    from site_engine import fullalg as fa
    doc = read_json(path)
    if not isinstance(doc, dict):
        raise StarterError(f"{path}: expected a ForShor policy document (JSON object)")
    source = read_source(source_path)
    if doc.get("schema") == MEASURED_SCHEMA:
        return measured_doc(path, doc, delta, source, source_path)
    if doc.get("schema") != FORSHOR_SCHEMA:
        raise StarterError(f"{path}: schema {doc.get('schema')!r} is not {FORSHOR_SCHEMA!r} or {MEASURED_SCHEMA!r} (a ForShor policy document)")
    delta = DEFAULT_DELTA if delta is None else delta
    try:
        check_coherent_export(doc)
    except ValueError as error:
        raise StarterError(f"{path}: {error}") from error
    check_source_binding(path, source, doc)
    check_negation(doc)
    rule = fa.doc_width_rule(doc)          # "exact": exact-width document (board IR); "scan": the default scan (cross-check IR)
    ref = json.loads((fa.REFERENCE_SCAN if rule == "scan" else fa.REFERENCE).read_text())
    fixed = {"benchmark": ("bits", "trial_count"), "precision": ("eta", "m")}
    diffs = [f"{s}.{f}: {doc.get(s, {}).get(f)!r} != {ref[s][f]!r}" for s, fs in fixed.items() for f in fs
             if doc.get(s, {}).get(f) != ref[s][f]]
    P = policy_from_doc(doc, Path(path).stem)
    for b in P.bands:
        if not 2 <= b.table.k <= 8:
            raise StarterError(f"band k = {b.table.k}: submissions take 1 < k <= 8")
    xc.to_l2q(P)
    r = full_price(P, N, delta, rule=rule)
    if rule != "scan":
        r["rank_on_board"] = rank_on_board("full", r["score"], N, delta)
    t_doc = float(fa.price_document(doc, N, delta)["T"])
    return {"schema": SCHEMA, "input": Path(path).name, "n": N, "delta": delta, "width_rule": rule,
            "fixed_values_match_forshor": not diffs, "fixed_value_differences": diffs,
            "bands": [{"threshold": b.threshold, "k": b.table.k, "digest": b.table.digest[:12]} for b in P.bands],
            "full_run": r, "T_document": t_doc, "conversion_agrees": t_doc == float(r["T"]), "trust": TRUST}


# ------------------------------------------------------------------------- the semiclassical readout
MEASURED_SCHEMA = "forshor.policy-submission-semiclassical/v1"
MEASURED_TRUST = ("The readout and the QFT design are priced by the boards' own rules, copied into export_v2/ byte for byte (their sha256 "
                  "values are the rule fingerprints above, which the published panel carries). T is counted in Python, not proved in Lean. "
                  "The PhaseProduct board row does not change with the readout or a design. A QFT design is priced on the full "
                  "order-finding board at delta 0.01 only; the other deltas carry the readout alone. So are synthesis methods; their T is "
                  "an expected T (fallback and mixed fallback by the KLMPP mean-T laws, direct by its measured mean, upper 95%). "
                  "Nothing here checks the policy "
                  "itself: `./forshor check` runs the Lean build and the policy check.")


def _measured_deltas(delta: Optional[float]) -> List[str]:
    from export_v2 import mapping
    if delta is None:
        return list(mapping.DELTA_KEYS)
    for key, value in mapping.DELTA_VALUES.items():
        if value == delta:
            return [key]
    raise StarterError("a semiclassical readout is priced at the boards' deltas only: 0.01, 3e-4, 1e-4 or 1e-6 "
                       f"(or leave out --delta for all four); got {delta!r}")


def measured_doc(path: Path, doc: Dict[str, Any], delta: Optional[float], source: Optional[str],
                 source_path: Optional[Path]) -> Dict[str, Any]:
    """A semiclassical export (`--balanced --readout submitted`), with or without a per-family QFT design, priced as the
    published request prices it: the same gates in the same order, then the eight panels' rows (`request.build_measured_request`)."""
    import intake_v2
    from policy_options import check_measured_full_run_export
    from export_v2 import epoch, full_run_design, mapping, pricing, readout_overlay, readout_qft_overlay
    from export_v2 import engine as rules_engine
    from export_v2.canon import epoch_of

    deltas = _measured_deltas(delta)
    try:
        if intake_v2.PRIMITIVE_KEY in doc:
            raise ValueError(intake_v2.PRIMITIVE_EXPORT_REFUSAL)
        if "submitted_phase_leaf" in doc:     # `export_v2.phase_leaf.LEAF_KEY`, which this pack does not vendor
            raise ValueError(LEAF_EXPORT_REFUSAL)
        check_measured_full_run_export(doc)
        check_source_binding(path, source, doc)
        from export_v2 import fallback_overlay
        selection, synthesis = fallback_overlay.split_rotations(full_run_design.selection_of(doc))
        readout_qft_overlay.design_of_measured(selection)
        eng = rules_engine.load()
        policy = intake_v2.policy_from_document(eng, doc)
        model = epoch.model_of()
        if policy.mode != eng.tables.PAIR or epoch_of(model) != readout_overlay.EPOCH:
            raise ValueError("measured pricing supports only PhaseProduct under the current epoch")
        evidence = readout_overlay.bind_compiled_readout(policy, doc, verifier_pin=readout_overlay.VERIFIER_PIN,
                                                         lean_source=(source or "").encode("utf-8"))
        design = full_run_design.design_of(selection)
        verification = {"stoMirror": None, "forshorPolicy": None, "readout": evidence}
        rows = []
        for key in deltas:
            views = pricing.price_views(policy, "Submission", key, ["pp", "full"], measured=True,
                                        **({"design": design} if design and key == mapping.DESIGN_DELTA else {}),
                                        **({"fallback": synthesis} if synthesis and key == mapping.DESIGN_DELTA else {}))
            for board in ("pp", "full"):
                panel = mapping.panel_of(views[board], epoch=epoch_of(model), row_id="local", board=board, delta=key,
                                         verification=verification)
                row = mapping.row_of(panel, origin="submission", name="local", created_at="", pull_request_url=None,
                                     submission_id=None, detail="")
                out = {"board": board, "delta": key, "T": row["T"], "qubits": row["qubits"], "score": row["T"] * row["qubits"],
                       "ladder": row["ladderLabel"]}
                if board == "full":
                    run = panel["fullRun"]
                    out.update(priced_by="expected" if "expected" in run else "readoutQft" if "readoutQft" in run else "readout",
                               coherent={"T": run["T"], "qubits": run["qubits"]},
                               readout=run["readout"], **({"readoutQft": run["readoutQft"]} if "readoutQft" in run else {}),
                               **({"expected": run["expected"], "synthesis": run["synthesis"]} if "expected" in run else {}))
                if key == mapping.DESIGN_DELTA:
                    out["rank_on_board"] = rank_on_board(board, out["score"], N, DEFAULT_DELTA)
                rows.append(out)
    except StarterError:
        raise
    except (KeyError, TypeError, AttributeError, IndexError) as error:
        raise StarterError(f"{path}: malformed or unsupported ForShor policy document: {type(error).__name__}: {error}") from None
    except ValueError as error:
        raise StarterError(f"{path}: {error}") from None
    composed = next((r["readoutQft"] for r in rows if "readoutQft" in r), None)
    return {"schema": SCHEMA, "input": Path(path).name, "n": N, "route": "semiclassical", "deltas": deltas,
            "source": None if source is None else {"file": Path(source_path).name, "sha256": evidence["sourceSha256"],
                                                   "bound": True},
            "bands": [{"threshold": b.threshold, "k": b.table.k, "digest": b.table.digest[:12]} for b in policy.bands],
            "design": design, "synthesis": synthesis or None, "epoch": epoch_of(model), "verifier_pin": evidence["verifierPin"],
            "rules": {"readout": evidence["ruleSha256"],
                      "readoutQft": composed["ruleSha256"] if composed else None,
                      "componentRules": composed["componentRules"] if composed else None,
                      **({"phase": composed["phaseSteps"]["ruleSha256"]} if composed and "phaseSteps" in composed else {})},
            "rows": rows, "trust": MEASURED_TRUST}


# ------------------------------------------------------------------------------------------- Lean inputs
def submission_policy(path: Path) -> tt.Policy:
    _, pols = load(path)
    if len(pols) != 1:
        raise StarterError(f"{path}: expected one policy, found {len(pols)}")
    policy = pols[0]
    # Keep in sync with the hosted intake and the publisher's results contract.
    if len(policy.bands) > 256:
        raise StarterError(f"{path}: a submission may contain at most 256 bands; found {len(policy.bands)}")
    for band in policy.bands:
        if not 2 <= band.table.k <= 8:
            raise StarterError(f"{path}: band at threshold {band.threshold} has k = {band.table.k}; submissions take 2 <= k <= 8")
    return policy


def lean_input(path: Path) -> Dict[str, Any]:
    """The policy check / PhaseTripleProduct harness input: mode, name, bands {threshold, k, point_order, operations} (as the site's
    harness/sto_policy_verify.to_mirror; nothing else is copied, so a declared ladder never reaches Lean)."""
    P = submission_policy(path)
    return {"name": str(P.name)[:200], "mode": P.mode,
            "bands": [{"threshold": b["threshold"], "k": b["k"], "point_order": b["point_order"], "operations": b["operations"]}
                      for b in P.to_json()["bands"]]}


def ancilla_free_provider(policy):
    from export_v2.shave_provider import ShavedProvider, ShavedPTPProvider
    try:
        xc.to_l2q(policy)
        return ShavedProvider(policy) if policy.mode == tt.PAIR else ShavedPTPProvider(policy)
    except (TypeError, ValueError) as error:
        raise StarterError(f"cannot lower this policy without overflow wires: {error}") from error


def ancilla_free_price(path: Path, n: int, delta: float, full: bool, *, semiclassical: bool = False) -> dict:
    """The plain banded route. Local estimates do not carry hosted proof records."""
    if n != N or delta != DEFAULT_DELTA:
        raise StarterError("ancilla-free pricing requires n = 2048 and delta = 0.01")
    policy = submission_policy(path)
    pair = policy.mode == tt.PAIR
    if semiclassical and not pair:
        raise StarterError("--semiclassical requires a PhaseProduct policy")
    if semiclassical and not full:
        raise StarterError("--semiclassical cannot be combined with --no-full")
    provider = ancilla_free_provider(policy)
    single = provider.price_pp(n, delta) if pair else provider.price_ptp(n, delta)

    def row(board, qubits, cost, strict, strict_qubits):
        return {"board": board, "qubits": qubits, "qubitsStrict": strict_qubits,
                "upperBound": board == "ptp", "T": cost, "tStrict": strict, "score": qubits * cost}

    rows = [row("pp" if pair else "ptp", single["qubits"], single[provider.currency]["T"], single["tStrict"], single["qubitsStrict"])]
    if semiclassical:
        from export_v2.shave_provider import SHAVE_DELTA
        try:
            view = provider.full_view(n, delta, SHAVE_DELTA, "Submission", measured=True)
        except ValueError as error:
            raise StarterError(f"cannot price semiclassical readout: {error}") from error
        # The top-level full T is the coherent comparison. Strict counts also change with the readout.
        measured, shave = view["full"]["readout"], view["shave"]
        rows.append(row("full", measured["qubits"], measured["T"], shave["tStrict"], shave["qubitsStrict"]))
    elif pair and full:
        from export_v2.shave_provider import STRICT_EXTRA_QUBITS, STRICT_T_PER_TOFFOLI
        run = provider.coherent(delta)
        rows.append(row("full", run["qubits_peak"], run["T"], run["T"] + STRICT_T_PER_TOFFOLI * run["inPlaceToffoli"],
                        run["qubits_peak"] + STRICT_EXTRA_QUBITS))
    return {"schema": "forshor-starter.ancilla-free/1", "overflow": "shave", "mode": policy.mode,
            **({"readout": "semiclassical"} if semiclassical else {}),
            "n": n, "delta": delta, "canonicalDigest": provider.canonical_digest, "rows": rows,
            "trust": "Local Python estimate for the plain method. Not a Lean check, an accepted entry or a rank."}


def template(path: Path, lib: Optional[str] = None, forshor: Optional[Path] = None, sliced_add: bool = False,
             *, ancilla_free: bool = False, semiclassical: bool = False, phase_product_entry: Optional[str] = None) -> str:
    """The submission file for a policy. `sliced_add` (opt-in; only the `template` command passes True) appends the
    bit-sliced adder declaration to a PhaseProduct file, so a NEW submission defaults to pricing every shifted add as one
    adder of width `w2 - sh`; delete the declaration to price them the legacy way. A programmatic call without it is
    unchanged."""
    import policy_to_template as ptt
    policy = submission_policy(path)
    if semiclassical:
        if not ancilla_free or policy.mode != tt.PAIR:
            raise StarterError("--semiclassical requires --ancilla-free and a PhaseProduct policy")
        if not re.fullmatch(r"[0-9a-f]{40}", phase_product_entry or ""):
            raise StarterError("--semiclassical requires --phase-product-entry with 40 lowercase hex digits")
    elif phase_product_entry is not None:
        raise StarterError("--phase-product-entry requires --semiclassical")
    try:
        name = ptt.library_of(forshor) if forshor else (lib or ptt.DEFAULT_LIB)
        if not ancilla_free:
            return ptt.template_text(policy, name, sliced_add=sliced_add)
        ancilla_free_provider(policy)  # reject unsupported point sets before writing a file
        namespace = "PolicySubmission" if policy.mode == tt.PAIR else "PTPPolicySubmission"
        source = ptt.template_text(policy, name, sliced_add=False)
        end = f"end {namespace}"
        if not source.rstrip().endswith(end):
            raise StarterError("unexpected template namespace")
        imports = f"import {name}.ShorVerification.Framework.OverflowMode\n"
        selectors = "def submittedOverflow : Shor.OverflowMode := .shave\n\n"
        if semiclassical:
            from scripts.ci.policy_source import MEASURED_READOUT_FORM
            selectors += f'{MEASURED_READOUT_FORM}\ndef phaseProductEntry : String := "{phase_product_entry}"\n'
        return imports + source.rstrip().removesuffix(end) + selectors + end + "\n"
    except ptt.TemplateError as e:
        raise StarterError(f"cannot write a ForShor policy: {e}")


# ------------------------------------------------------------------------------------------------ report
def _f(x) -> str:
    return "-" if x is None else f"{x:,.0f}" if isinstance(x, (int, float)) else str(x)


def _design_str(design: Optional[Dict[str, Any]]) -> str:
    if not design:
        return "no QFT design (every QFT exact, Ross-Selinger)"
    return "; ".join(f"{family} {v['backend']}" + (f" {v['target']}" if "target" in v else "")
                     + (f" {v['max_error']}" if v.get("max_error") else "")
                     for family, v in sorted(design.items()) if v)


def _t(x) -> str:
    return f"{x:,.2f}"


def _show_synthesis(x: Dict[str, Any]) -> None:
    """The synthesis methods' expected price under a full-board row, and what each method's rate is."""
    e, sy = x.get("expected"), x.get("synthesis")
    if not e:
        return
    print(f"{'':27}with the synthesis methods  expected {_t(e['T'])} T, {_f(e['qubits'])} qubits   <- the row")
    for m, st in sorted(sy["methods"].items()):
        why = (f"KLMPP law {st['law']}" if st["kind"] == "law" else
               f"measured mean {st['mean']:.3f} over {_f(st['n'])} certified words, upper 95%"
               + (", table provisional" if st.get("provisional") else ""))
        print(f"{'':29}{m:<15} {st['rate']:.3f} T per rotation ({why})")
    for t in e["terms"]:
        print(f"{'':29}{t['scope']:<22} {_f(t['sites'])} rotations, expected T {t['T']:+,.0f}")
    if sy["qubitsExtraUnproved"]:
        print(f"{'':29}+1 measured ancilla in Q (not part of the count Lean proves)")


def show_measured(r: Dict[str, Any]) -> None:
    print(f"{r['input']}: semiclassical readout, n = {r['n']}, engine model {r['epoch']}")
    print(f"  QFT design: {_design_str(r['design'])}")
    if r.get("synthesis"):
        print("  synthesis methods: " + ", ".join(f"{k} {v}" for k, v in sorted(r["synthesis"].items())))
    print("  bands " + ", ".join(f"{x['threshold']}:k{x['k']}" for x in r["bands"]))
    if r["source"]:
        print(f"  source {r['source']['file']}: the export's full-run design is the one the file declares")
    else:
        print("  no --source given: the export is not checked against your Policy.lean")
    for x in r["rows"]:
        board = "PhaseProduct board" if x["board"] == "pp" else "full order finding"
        print(f"\n  {board:<19} delta {x['delta']:<5} {_t(x['T'])} T, Q {_f(x['qubits'])} qubits, score Q x T = {x['score']:.6e}")
        _show_rank(x.get("rank_on_board"), "this board")
        if x["board"] != "full":
            continue
        ro = x["readout"]
        print(f"{'':27}coherent readout        {_t(x['coherent']['T'])} T, {_f(x['coherent']['qubits'])} qubits (the engine's run, for comparison)")
        print(f"{'':27}semiclassical readout   {_t(ro['T'])} T, {_f(ro['qubits'])} qubits"
              + ("   <- the row" if x["priced_by"] == "readout" else ""))
        rq = x.get("readoutQft")
        if rq is not None:
            print(f"{'':27}readout + QFT design    {_t(rq['T'])} T, {_f(rq['qubits'])} qubits"
                  + ("   <- the row" if x["priced_by"] == "readoutQft" else ""))
        _show_synthesis(x)
        if rq is None:
            continue
        for family, f in sorted(rq["families"].items()):
            what = f"approximate, allowance {f['maxError']}" if f["target"] == "approximate" else "exact"
            how = {"banded": lambda: f", band k = {f['kMax']}, error bound {f['errorBound']:.3g}",
                   "bandedMerged": lambda: f", band k = {f['kMax']} (needs a catalyst of {f['b']} qubits), "
                                           f"error bound {f['errorBound']:.3g}"}
            print(f"{'':29}{family:<8} width {f['width']}: {f['backend']}, {what}{how.get(f['construction'], str)()}")
        for step, ps in (rq.get("phaseSteps") or {}).get("steps", {}).items():
            print(f"{'':29}{step:<8} catalytic phase products, allowance {ps['maxError']}: W = {ps['W']}, G = {ps['G']}, "
                  f"{_f(ps['ands'])} ANDs for {_f(ps['leaves'])} leaves, error bound {ps['errorBound']:.3g}")
            print(f"{'':38}{_f(ps['sitesRemoved'])} rotations removed, shell {ps['shellDeltaT']:+,} T, "
                  f"{ps['leafQubits']} live qubits at a leaf")
        budget = rq.get("budget")
        if budget:
            phase = f" (phase-product steps {budget['phaseAllowances']})" if budget.get("phaseAllowances") else ""
            print(f"{'':29}error budget: pool {budget['pool']} = allowances {budget['allowances']}{phase} + catalyst "
                  f"preparation {budget['prepBudget']} + synthesis {budget['synthesisBudget']}")
        cat = rq.get("catalyst")
        if cat:
            print(f"{'':29}catalyst register b = {cat['b']} qubits (added to Q), preparation {_t(cat['prepT'])} T"
                  + (f"; {_f(rq['workspaceQubits'])} workspace qubits added beyond the readout's peak"
                     if rq.get("workspaceQubits") else ""))
    rules = r["rules"]
    print("\n  rule fingerprints (sha256, as the published panel carries them)")
    print(f"    readout                 {rules['readout']}")
    if rules["readoutQft"]:
        print(f"    readout + QFT design    {rules['readoutQft']}")
        print(f"    QFT design (component)  {rules['componentRules']['qft']}")
        if rules.get("phase"):
            print(f"    phase-product steps     {rules['phase']}")
    print("\n" + r["trust"])


def show(r: Dict[str, Any]) -> None:
    if r.get("schema") == "forshor-starter.ancilla-free/1":
        readout = f", {r['readout']} readout" if "readout" in r else ""
        print(f"Ancilla-free {r['mode']}{readout} · n = {r['n']}, delta = {r['delta']}")
        for row in r["rows"]:
            relation = "<=" if row["upperBound"] else "="
            print(f"  {row['board']}: Q {relation} {_f(row['qubits'])}, T = {_t(row['T'])}, Q x T = {row['score']:.6e}")
            print(f"    strict: Q {relation} {_f(row['qubitsStrict'])} or {_t(row['tStrict'])} T at the original width")
        print(r["trust"])
        return
    if r.get("route") == "semiclassical":
        return show_measured(r)
    print(f"{r['input']}: n = {r['n']}, delta = {r['delta']}")
    if r.get("widths_notice"):
        print("  NOTICE  " + r["widths_notice"])
    for p in r.get("policies", []):
        b = p["board"]
        print(f"\n{p['name'] or '(unnamed)'} · {p['mode']} · bands " +
              ", ".join(f"{x['threshold']}:k{x['k']}" for x in p["bands"]))
        print(f"  board (exact widths)     {_f(b['T'])} T   ladder {b['ladder_str']}")
        print(f"                           rotations {_f(b['rotations'])} x {b['ts_per_rotation']:.4f} T, "
              f"Toffoli-class {_f(b['toffoli_class'])} x 4 T; engine 2 {_f(b['engine2_T'])} T "
              f"({'agree' if b['engines_agree'] else 'DISAGREE'})")
        print(f"                           Q {_f(b['qubits'])} qubits ({b['qubits_label']}); score Q x T = {b['score']:.6e}"
              + (f"; static layout {_f(b['qubits_static_layout'])}" if "qubits_static_layout" in b else ""))
        _show_rank(b.get("rank_on_board"), "this board")
        s = p["scan_cross_check"]
        print(f"  cross-check (scanned)    {_f(s['T'])} T   ladder {s['ladder_str']}" +
              (f"   Lean static qubits {_f(s['qubits_lean_static'])}" if "qubits_lean_static" in s else ""))
        if "full_run" in p:
            _show_full(p["full_run"])
    if "T_document" in r:
        print("  bands " + ", ".join(f"{x['threshold']}:k{x['k']}" for x in r["bands"]))
        if not r["fixed_values_match_forshor"]:
            print("  WARNING fixed values differ from ForShor's current document: " + "; ".join(r["fixed_value_differences"]))
        _show_full(r["full_run"])
        print(f"  document priced from its own IR: {_f(r['T_document'])} T "
              f"({'agrees' if r['conversion_agrees'] else 'DIFFERS'} with the converted policy)")
    print("\n" + r["trust"])


def _show_rank(r: Optional[Dict[str, Any]], what: str) -> None:
    if r:
        print(f"                           would rank {r['rank']} of {r['of']} among the pack's starting policies on {what} "
              f"(best score {r['best_score']:.6e}; snapshot {r['snapshot']}); this is not the live board, which the page shows")


def _show_full(f: Dict[str, Any]) -> None:
    print(f"  full order finding       single run {_f(f['T'])} T, Q {_f(f['qubits'])} qubits ({f.get('qubits_label', QUBITS_LABEL)}; "
          f"static layout {_f(f.get('qubits_static_layout'))}), score Q x T = {f['score']:.6e}, work width {f.get('work_width')}")
    _show_rank(f.get("rank_on_board"), "the full order-finding board")
    if f.get("forshor_check") and not f["forshor_check"]["possible"]:
        print("                           NOTE " + f["forshor_check"]["note"])
    print(f"                           main ladder {f['ladder_str']} ({f.get('ir', '')})")
    print(f"                           cross-checks (not the score): Lean grid leaf {_f(f['lean_grid_leaf_T'])} T, "
          f"literal Lean (Cuccaro) {_f(f['literal_lean_T'])} T")
    if "forshor_scan_ir" in f:
        s = f["forshor_scan_ir"]
        print(f"                           cross-check, upstream ForShor IR (scanned widths, no split): {_f(s['T'])} T, "
              f"{_f(s['qubits'])} qubits, ladder {s['ladder_str']}")


# ------------------------------------------------------------------------------------------------ examples
def example_list() -> List[Dict[str, Any]]:
    return json.loads((EXAMPLES / "examples.json").read_text())["examples"]


def run_example(e: Dict[str, Any]) -> Dict[str, Any]:
    p = EXAMPLES / e["file"]
    if e["kind"] == "forshor-doc":
        return forshor_doc(p, source_path=EXAMPLES / e["source"] if e.get("source") else None)
    return price(p, full=e.get("full", True))


def _close(a, b, path="") -> List[str]:
    if isinstance(a, dict) and isinstance(b, dict):
        out = [f"{path}.{k}: missing" for k in b if k not in a]
        for k in b:
            if k in a:
                out += _close(a[k], b[k], f"{path}.{k}")
        return out
    if isinstance(a, list) and isinstance(b, list):
        if len(a) != len(b):
            return [f"{path}: length {len(a)} != {len(b)}"]
        return [m for i, (x, y) in enumerate(zip(a, b)) for m in _close(x, y, f"{path}[{i}]")]
    if isinstance(a, float) or isinstance(b, float):
        if isinstance(a, (int, float)) and isinstance(b, (int, float)) and math.isclose(a, b, rel_tol=1e-12):
            return []
    return [] if a == b else [f"{path}: {a!r} != {b!r}"]


IGNORED_IN_CHECK = ("trust",)


def examples(check: bool, write: bool = False) -> int:
    bad = 0
    for e in example_list():
        r = run_example(e)
        if write:                    # the pack builder pins the outputs (dist/build_starter_pack.py --pin)
            (EXAMPLES / "expected").mkdir(exist_ok=True)
            (EXAMPLES / "expected" / e["expected"]).write_text(json.dumps(r, indent=1) + "\n")
        show(r)
        if check:
            want = json.loads((EXAMPLES / "expected" / e["expected"]).read_text())
            diff = _close({k: v for k, v in r.items() if k not in IGNORED_IN_CHECK},
                          {k: v for k, v in want.items() if k not in IGNORED_IN_CHECK})
            print(f"  => {'MATCHES' if not diff else 'DIFFERS FROM'} examples/expected/{e['expected']}")
            for d in diff[:20]:
                print("     " + d)
            bad += bool(diff)
        print("-" * 100)
    if check:
        print("every example matches its pinned output" if not bad else f"{bad} example(s) differ")
    return 1 if bad else 0


# ---------------------------------------------------------------------------------------------------- main
def _emit(obj: Any, out: Optional[str]) -> None:
    text = obj if isinstance(obj, str) else json.dumps(obj, indent=1) + "\n"
    if out:
        Path(out).write_text(text)
        print(f"wrote {out}", file=sys.stderr)
    else:
        sys.stdout.write(text)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    a1 = sub.add_parser("price", help="price a PP or PTP banded policy (exact widths; PP: full run too)")
    a1.add_argument("policy", type=Path)
    a1.add_argument("--n", type=int, default=N)
    a1.add_argument("--delta", type=float, default=DEFAULT_DELTA)
    a1.add_argument("--no-full", action="store_true", help="skip the full order-finding run (PP)")
    a1.add_argument("--json", help="also write the result as JSON here")
    a2 = sub.add_parser("forshor-doc", help="price ForShor's printed policy.json (full run; a semiclassical readout and a QFT design too)")
    a2.add_argument("doc", type=Path)
    a2.add_argument("--delta", type=float, default=None,
                    help="default 0.01; a semiclassical readout prices all four of the boards' deltas unless one is given")
    a2.add_argument("--source", type=Path, help="your Policy.lean: check that the export's full-run design is the one the file declares")
    a2.add_argument("--json")
    a3 = sub.add_parser("template", help="a PP policy as the submission file Policy.lean (ForShor's PolicyTemplate format)")
    a3.add_argument("policy", type=Path)
    a3.add_argument("--out")
    for command in (a1, a3):
        command.add_argument("--ancilla-free", action="store_true",
                             help="use plain internal borrowing (.shave) for one banded PP or PTP policy")
        command.add_argument("--semiclassical", action="store_true",
                             help="select measured full order finding for --ancilla-free PhaseProduct")
    a3.add_argument("--phase-product-entry", help="matching PhaseProduct board entry, required for --semiclassical")
    g3 = a3.add_mutually_exclusive_group()
    g3.add_argument("--lib", choices=("ForShor",), help="ForShor's Lean library name (ForShor; the only one at the pinned commit)")
    g3.add_argument("--forshor", type=Path, help="your ForShor checkout; the library name is read off it")
    a4 = sub.add_parser("lean-input", help="the policy check / PhaseTripleProduct harness input document")
    a4.add_argument("policy", type=Path)
    a4.add_argument("--out")
    a5 = sub.add_parser("examples", help="price every example (--check: compare with examples/expected/)")
    a5.add_argument("--check", action="store_true")
    a5.add_argument("--write-expected", action="store_true", help=argparse.SUPPRESS)
    a = ap.parse_args(argv)
    try:
        if a.cmd in {"price", "forshor-doc"} and a.delta is not None and not (math.isfinite(a.delta) and 1e-15 <= a.delta < 1):
            raise StarterError("delta must be in [1e-15, 1)")
        if a.cmd == "price":
            if not 16 <= a.n <= 1 << 15:
                raise StarterError("n must be in [16, 32768]")
            if a.semiclassical and not a.ancilla_free:
                raise StarterError("--semiclassical requires --ancilla-free")
            if a.ancilla_free:
                r = ancilla_free_price(a.policy, a.n, a.delta, full=not a.no_full, semiclassical=a.semiclassical)
            else:
                r = price(a.policy, a.n, a.delta, full=not a.no_full)
            show(r)
            if a.json:
                _emit(r, a.json)
        elif a.cmd == "forshor-doc":
            try:
                r = forshor_doc(a.doc, a.delta, a.source)
            except StarterError:
                raise
            except (KeyError, TypeError, ValueError, AttributeError, IndexError, OverflowError) as e:
                raise StarterError(f"{a.doc}: malformed or unsupported ForShor policy document: {e}") from None
            show(r)
            if a.json:
                _emit(r, a.json)
            return 0 if r.get("conversion_agrees", True) else 1
        elif a.cmd == "template":
            _emit(template(a.policy, a.lib, a.forshor, sliced_add=True, ancilla_free=a.ancilla_free,
                           semiclassical=a.semiclassical, phase_product_entry=a.phase_product_entry), a.out)
        elif a.cmd == "lean-input":
            _emit(lean_input(a.policy), a.out)
        elif a.cmd == "examples":
            return examples(a.check, a.write_expected)
    except StarterError as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
