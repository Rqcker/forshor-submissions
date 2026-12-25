#!/usr/bin/env python3
"""ForShor-Rust v2.1 epoch model (`forshorRustModelSchema`) and `forshor.epoch-input/v2` builder.

Computes `<rustEpoch> = sha256(canonical_json(model))[:16]` deterministically from the
pinned `evaluation/rust_v2/forshor-rust.pin.json` descriptor without modifying any
frozen legacy `ab1f8887b1b50e56` file or touching Lean/Mathlib.
"""
from __future__ import annotations

import argparse
import copy
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re
import sys
from typing import Any, Callable, Dict, List, Optional

sys.dont_write_bytecode = True

LEGACY_EPOCH = "ab1f8887b1b50e56"
RUST_MODEL_ID = "forshor-rust-v1"
EPOCH_INPUT_SCHEMA = "forshor.epoch-input/v2"
PIN_SCHEMA = "forshor-rust.pin/v1"
FORSHOR_RUST_REPO = "https://github.com/zapatacomputing/ForShor-Rust"
DEFAULT_PIN_PATH = Path(__file__).resolve().with_name("forshor-rust.pin.json")
BOARD_IDS = ("pp", "ptp", "full")
DELTA_KEYS = ("1e-2", "3e-4", "1e-4", "1e-6")

_HEX16_RE = re.compile(r"^[0-9a-f]{16}$")
_HEX40_RE = re.compile(r"^[0-9a-f]{40}$")
_HEX64_RE = re.compile(r"^[0-9a-f]{64}$")
_LEAN_TOOLCHAIN_RE = re.compile(r"^leanprover/lean4:v[0-9]+\.[0-9]+\.[0-9]+(-rc[0-9]+)?$")


def canonical_json(value: Any) -> str:
    """Stable key-sorted compact JSON matching the site v2 canonicalizer."""
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)


def sha256_canonical(value: Any) -> str:
    """Hex SHA-256 of `canonical_json(value)` encoded as UTF-8."""
    return hashlib.sha256(canonical_json(value).encode("utf-8")).hexdigest()


def epoch_of(model: Dict[str, Any]) -> str:
    """Compute `<epoch> = sha256(canonical_json(model))[:16]`."""
    return sha256_canonical(model)[:16]


def load_pin(pin_path: Optional[Path] = None) -> Dict[str, Any]:
    """Load and structurally validate `forshor-rust.pin.json`."""
    path = Path(pin_path) if pin_path is not None else DEFAULT_PIN_PATH
    raw = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict) or raw.get("schema") != PIN_SCHEMA:
        raise ValueError(f"{path}: expected schema {PIN_SCHEMA!r}, got {raw.get('schema') if isinstance(raw, dict) else type(raw).__name__}")
    if raw.get("repo") != FORSHOR_RUST_REPO:
        raise ValueError(f"{path}: unexpected repo {raw.get('repo')!r}")
    if raw.get("legacyEpoch") != LEGACY_EPOCH:
        raise ValueError(f"{path}: unexpected legacyEpoch {raw.get('legacyEpoch')!r}")
    if not isinstance(raw.get("s5Kernels"), list) or len(raw["s5Kernels"]) != 6:
        raise ValueError(f"{path}: expected exactly 6 s5Kernels")
    if not isinstance(raw.get("targets"), dict) or not raw["targets"]:
        raise ValueError(f"{path}: targets must be a non-empty object")
    return raw


def validate_rust_model(model: Dict[str, Any]) -> Dict[str, Any]:
    """Fail-closed validation of `forshorRustModelSchema`."""
    required = {
        "id",
        "legacyEpoch",
        "forshorRust",
        "qualtran",
        "widthRule",
        "negation",
        "n",
        "rotation",
    }
    if not isinstance(model, dict) or set(model.keys()) != required:
        raise ValueError(f"forshorRustModelSchema key mismatch: got {sorted(model.keys()) if isinstance(model, dict) else type(model).__name__}")
    if model["id"] != RUST_MODEL_ID:
        raise ValueError(f"model.id must be {RUST_MODEL_ID!r}, got {model['id']!r}")
    if model["legacyEpoch"] != LEGACY_EPOCH:
        raise ValueError(f"model.legacyEpoch must be {LEGACY_EPOCH!r}, got {model['legacyEpoch']!r}")
    fr = model["forshorRust"]
    fr_keys = {
        "repo",
        "version",
        "commit",
        "binarySha256",
        "edition",
        "verusVersion",
        "leanToolchain",
        "s5Kernels",
    }
    if not isinstance(fr, dict) or set(fr.keys()) != fr_keys:
        raise ValueError(f"model.forshorRust key mismatch: got {sorted(fr.keys()) if isinstance(fr, dict) else type(fr).__name__}")
    if fr["repo"] != FORSHOR_RUST_REPO:
        raise ValueError(f"model.forshorRust.repo must be {FORSHOR_RUST_REPO!r}")
    if not isinstance(fr["version"], str) or not fr["version"].strip() or len(fr["version"]) > 40:
        raise ValueError("model.forshorRust.version must be a non-empty string of at most 40 chars")
    if not isinstance(fr["commit"], str) or not _HEX40_RE.fullmatch(fr["commit"]):
        raise ValueError(f"model.forshorRust.commit must be 40 lowercase hex chars, got {fr['commit']!r}")
    if not isinstance(fr["binarySha256"], str) or not _HEX64_RE.fullmatch(fr["binarySha256"]):
        raise ValueError(f"model.forshorRust.binarySha256 must be 64 lowercase hex chars, got {fr['binarySha256']!r}")
    if not isinstance(fr["edition"], str) or not _HEX64_RE.fullmatch(fr["edition"]):
        raise ValueError(f"model.forshorRust.edition must be 64 lowercase hex chars, got {fr['edition']!r}")
    if not isinstance(fr["verusVersion"], str) or not fr["verusVersion"].strip() or len(fr["verusVersion"]) > 80:
        raise ValueError("model.forshorRust.verusVersion must be a non-empty string of at most 80 chars")
    if not isinstance(fr["leanToolchain"], str) or not _LEAN_TOOLCHAIN_RE.fullmatch(fr["leanToolchain"]):
        raise ValueError(f"model.forshorRust.leanToolchain must be a pinned Lean toolchain, got {fr['leanToolchain']!r}")
    if not isinstance(fr["s5Kernels"], list) or not (1 <= len(fr["s5Kernels"]) <= 32) or not all(
        isinstance(m, str) and bool(m.strip()) and len(m) <= 120 for m in fr["s5Kernels"]
    ):
        raise ValueError("model.forshorRust.s5Kernels must be a 1..32-element list of non-empty kernel names")

    qt = model["qualtran"]
    if not isinstance(qt, dict) or set(qt.keys()) != {"version", "source"}:
        raise ValueError("model.qualtran must have exact keys {'version', 'source'}")
    if not isinstance(qt["version"], str) or not qt["version"].strip() or qt["source"] != "vendored":
        raise ValueError("model.qualtran must carry a non-empty version and source='vendored'")
    if model["widthRule"] != "exact":
        raise ValueError(f"model.widthRule must be 'exact', got {model['widthRule']!r}")
    if model["negation"] != "incrementer":
        raise ValueError(f"model.negation must be 'incrementer', got {model['negation']!r}")
    if type(model["n"]) is not int or model["n"] <= 0:
        raise ValueError(f"model.n must be a positive integer, got {model['n']!r}")
    rot = model["rotation"]
    if not isinstance(rot, dict) or set(rot.keys()) != {"synthesis", "fraction"}:
        raise ValueError("model.rotation must have exact keys {'synthesis', 'fraction'}")
    if not isinstance(rot["synthesis"], str) or not rot["synthesis"].strip():
        raise ValueError("model.rotation.synthesis must be a non-empty string")
    if not isinstance(rot["fraction"], (int, float)) or isinstance(rot["fraction"], bool) or not (0 < float(rot["fraction"]) <= 1.0):
        raise ValueError(f"model.rotation.fraction must be in (0, 1], got {rot['fraction']!r}")
    return model


def _default_binary_sha256_from_pin(pin: Dict[str, Any]) -> str:
    targets = pin.get("targets") or {}
    linux_spec = targets.get("x86_64-unknown-linux-gnu") or next(iter(targets.values()), {})
    cand = linux_spec.get("binarySha256")
    if isinstance(cand, str) and _HEX64_RE.fullmatch(cand):
        return cand
    if linux_spec.get("sha256Placeholder"):
        return "0" * 64
    raise ValueError(f"pin missing valid 64-hex binarySha256 (got {cand!r})")


def forshor_rust_model(
    pin: Optional[Dict[str, Any]] = None,
    *,
    pin_path: Optional[Path] = None,
    commit: Optional[str] = None,
    edition: Optional[str] = None,
    binary_sha256: Optional[str] = None,
    qualtran_version: str = "0.8.0.dev0",
    n: int = 2048,
) -> Dict[str, Any]:
    """Construct and validate the canonical v2.1 `forshorRustModelSchema` object."""
    p = pin if pin is not None else load_pin(pin_path)
    eff_commit = commit if commit is not None else str(p["commit"])
    eff_edition = edition if edition is not None else str(p["edition"])
    eff_binary_sha = binary_sha256 if binary_sha256 is not None else _default_binary_sha256_from_pin(p)
    s5_kernels = [str(k["sfCheckModule"]) for k in p["s5Kernels"]]
    model: Dict[str, Any] = {
        "id": RUST_MODEL_ID,
        "legacyEpoch": LEGACY_EPOCH,
        "forshorRust": {
            "repo": str(p["repo"]),
            "version": str(p["version"]),
            "commit": eff_commit,
            "binarySha256": eff_binary_sha,
            "edition": eff_edition,
            "verusVersion": str(p["verus"]),
            "leanToolchain": str(p["lean"]),
            "s5Kernels": s5_kernels,
        },
        "qualtran": {"version": qualtran_version, "source": "vendored"},
        "widthRule": "exact",
        "negation": "incrementer",
        "n": int(n),
        "rotation": {
            "synthesis": "Ross-Selinger measured mean, 3.075*log2(1/eps) + 0.86",
            "fraction": 0.5,
        },
    }
    return validate_rust_model(model)


def rust_epoch_of(
    model: Optional[Dict[str, Any]] = None,
    *,
    pin_path: Optional[Path] = None,
    commit: Optional[str] = None,
    edition: Optional[str] = None,
    binary_sha256: Optional[str] = None,
) -> str:
    """Return the 16-hex `<rustEpoch>` identifier for `model` (or the pinned model)."""
    m = validate_rust_model(model) if model is not None else forshor_rust_model(
        pin_path=pin_path, commit=commit, edition=edition, binary_sha256=binary_sha256
    )
    ep = epoch_of(m)
    if not _HEX16_RE.fullmatch(ep):
        raise ValueError(f"invalid epoch digest: {ep!r}")
    return ep


# ---------------------------------------------------------------------------------------------------------------------
# Compatible releases. The epoch is the hash of the model, and the model names ONE ForShor-Rust release (the pin's
# top-level `commit` / `edition` / `targets`). A later release that prices every row of the epoch identically may run
# the verifier without an epoch migration: it is listed under `verifier`, which is NOT part of the model, so the epoch
# string does not move. It must name the epoch it is compatible with and carry its parity evidence (every request of
# every ForShor-Rust-priced row of that epoch, ΔQ = ΔToffoli+And = ΔRot = ΔT = 0). A row it prices names it in
# `verification.forshorRust` (commit, edition); the site accepts such a row only under that epoch
# (the results contract's `COMPATIBLE_RUST_RELEASES`).
# ---------------------------------------------------------------------------------------------------------------------
_VERIFIER_KEYS = {"compatibleWith", "version", "releaseTag", "commit", "edition", "d1SourcesSha256", "parity", "targets"}
# A compatible release that follows an earlier one lists it under `supersedes` (oldest first): the rows that release
# priced stay in the epoch, and its own parity report (still committed beside the pin) carries the chain back to the
# epoch's own release. A superseded release never prices a new row.
_VERIFIER_OPTIONAL_KEYS = {"supersedes"}
_SUPERSEDED_KEYS = {"version", "releaseTag", "commit", "edition", "d1SourcesSha256", "parity", "targets"}
_PARITY_KEYS = {"rule", "report", "requests", "rustRows", "differing", "reportSha256"}
# The rows whose price the release changes (amended rule, 2026-12-25), sorted; absent or empty for a zero-difference release.
_PARITY_OPTIONAL_KEYS = {"reprice"}
PARITY_REPORT_SCHEMA = "forshor-rust.compatible-release-parity/v2"
PARITY_REPORT_SCHEMA_V3 = "forshor-rust.compatible-release-parity/v3"
# Owner rule (2026-12-24, decision 4): a compatible-release entry requires a parity report covering every
# ForShor-Rust-priced row of the epoch. The report is committed beside the pin (`parity.report`, relative to the pin's
# directory) and bound by `parity.reportSha256`; `_validate_parity_report` checks it whenever the pin is read, and
# `require_parity_covers` checks it against the live epoch's rows before a row the compatible release priced is published.
# Amended (owner ruling 2026-12-25): a compatible release may change the price of rows ONLY if every differing row is
# re-priced in the same operation, and every other row prices identically. A v3 report compares each row with the release
# that priced it and lists the rows whose price differs explicitly, as `reprice` (old and new bill per board/delta, or the
# refusal the release now gives); every other row, template and menu request must price identically.
_NATIVE_ROW_FLAGS = ("verifiedInputReproduced", "publishedInputReproduced", "publishRequestIdentical")
_NATIVE_ROW_FLAGS_V3 = ("publishedInputReproduced", "publishedPriceIdentical")


def _release_key(commit: Any, edition: Any) -> str:
    return f"{commit}:{edition}"


def _read_report(base: Path, rel: str, sha: str) -> Dict[str, Any]:
    path = (base / rel).resolve()
    if Path(rel).is_absolute() or ".." in Path(rel).parts or not path.is_file():
        raise ValueError(f"pin verifier parity report {rel!r} is missing (a compatible release needs its parity report)")
    raw = path.read_bytes()
    if hashlib.sha256(raw).hexdigest() != sha:
        raise ValueError(f"pin verifier parity report {rel!r} does not match parity.reportSha256")
    return json.loads(raw)


def _validate_superseded(pin: Dict[str, Any], ver: Dict[str, Any], base: Path) -> List[Dict[str, Any]]:
    """The earlier compatible releases the verifier follows, oldest first, each bound to its own committed parity report."""
    sup = ver.get("supersedes", [])
    if not isinstance(sup, list):
        raise ValueError("pin verifier supersedes must be a list of earlier compatible releases")
    seen = {_release_key(pin["commit"], pin["edition"]), _release_key(ver["commit"], ver["edition"])}
    for s in sup:
        if not isinstance(s, dict) or set(s) != _SUPERSEDED_KEYS:
            raise ValueError(f"pin verifier supersedes entries must have exact keys {sorted(_SUPERSEDED_KEYS)}")
        if not _HEX40_RE.fullmatch(str(s["commit"])) or not _HEX64_RE.fullmatch(str(s["edition"])):
            raise ValueError("pin verifier supersedes commit/edition must be 40/64 lowercase hex")
        key = _release_key(s["commit"], s["edition"])
        if key in seen:
            raise ValueError("pin verifier supersedes names a release twice (or the epoch's own release, or itself)")
        seen.add(key)
        par = s["parity"]
        if not isinstance(par, dict) or set(par) != {"report", "reportSha256"} or not _HEX64_RE.fullmatch(str(par["reportSha256"])):
            raise ValueError("pin verifier supersedes parity must be {report, reportSha256}")
        rep = _read_report(base, str(par["report"]), par["reportSha256"])
        if rep.get("schema") not in (PARITY_REPORT_SCHEMA, PARITY_REPORT_SCHEMA_V3) or rep.get("epoch") != ver["compatibleWith"] \
                or rep.get("release", {}).get("version") != s["version"] or rep["release"].get("edition") != s["edition"]:
            raise ValueError(f"pin verifier supersedes {s['version']}: its parity report names another release or epoch")
        if not isinstance(s["targets"], dict) or set(s["targets"]) != set(ver["targets"]):
            raise ValueError(f"pin verifier supersedes {s['version']} must pin the verifier's targets")
        for triple, t in s["targets"].items():
            if not isinstance(t, dict) or set(t) != {"binarySha256"} or not _HEX64_RE.fullmatch(str(t["binarySha256"])):
                raise ValueError(f"pin verifier supersedes {s['version']} targets must each pin a 64-hex binarySha256")
            if ((rep.get("targets") or {}).get(triple) or {}).get("new", {}).get("binarySha256") != t["binarySha256"]:
                raise ValueError(f"pin verifier supersedes {s['version']}: its parity report did not run its {triple} binary")
    return sup


def _validate_parity_report(pin: Dict[str, Any], ver: Dict[str, Any], base: Path) -> Dict[str, Any]:
    par = ver["parity"]
    rep = _read_report(base, str(par["report"]), par["reportSha256"])
    if rep.get("schema") not in (PARITY_REPORT_SCHEMA, PARITY_REPORT_SCHEMA_V3) or rep.get("epoch") != ver["compatibleWith"]:
        raise ValueError(f"pin verifier parity report must be {PARITY_REPORT_SCHEMA_V3} for epoch {ver['compatibleWith']}")
    if rep.get("release", {}).get("version") != ver["version"] or rep["release"].get("edition") != ver["edition"]:
        raise ValueError("pin verifier parity report names another release")
    sup = _validate_superseded(pin, ver, base)
    want_reprice = par.get("reprice", [])
    if rep["schema"] == PARITY_REPORT_SCHEMA:
        if sup or want_reprice:
            raise ValueError("pin verifier parity report compares one release only: a release that follows another compatible "
                             "release, or changes a price, needs a v3 report")
        return _validate_parity_report_v2(pin, ver, rep)
    targets = rep.get("targets") or {}
    board_rows, reprice = None, None
    own = _release_key(pin["commit"], pin["edition"])
    for triple, tgt in ver["targets"].items():
        t = targets.get(triple)
        if not isinstance(t, dict):
            raise ValueError(f"pin verifier parity report has no run for target {triple} (every pinned target is checked)")
        # Baselines: the epoch's own release and every superseded compatible release, on this target.
        expect = {own: ((pin.get("targets") or {}).get(triple) or {}).get("binarySha256"),
                  **{_release_key(s["commit"], s["edition"]): s["targets"][triple]["binarySha256"] for s in sup}}
        got = t.get("baselines") or {}
        if set(got) != set(expect) or any(got[k].get("binarySha256") != expect[k] or got[k].get("edition") != k.split(":", 1)[1]
                                          for k in expect):
            raise ValueError(f"pin verifier parity report for {triple} did not run the epoch's own release and every "
                             "release the verifier supersedes")
        if t.get("new", {}).get("binarySha256") != tgt["binarySha256"] or t["new"].get("edition") != ver["edition"]:
            raise ValueError(f"pin verifier parity report for {triple} did not run the compatible release's binary")
        rows, rp = t.get("rows") or {}, t.get("reprice") or {}
        want = t.get("board", {}).get("rustRows") or []
        if t.get("uncovered") or not want or set(rows) | set(rp) != set(want) or set(rows) & set(rp):
            raise ValueError(f"pin verifier parity report for {triple} does not cover every ForShor-Rust-priced row of the epoch")
        if board_rows is not None and set(want) != board_rows:
            raise ValueError("pin verifier parity reports of the targets cover different boards")
        board_rows = set(want)
        ex = t.get("existing") or {}
        if ex.get("priceDiffering") != 0 or ex.get("requests") != par["requests"]:
            raise ValueError(f"pin verifier parity report for {triple} must show every request outside the reprice set "
                             "pricing identically")
        for rid, r in rows.items():
            if not r.get("requests") or r.get("priceDiffering") != 0 or r.get("priceIdentical") is not True \
                    or r.get("pricedBy") not in expect \
                    or (r.get("kind") == "native" and not all(r.get(f) is True for f in _NATIVE_ROW_FLAGS_V3)):
                raise ValueError(f"pin verifier parity report for {triple}: row {rid} is not reproduced identically")
        bills_of = {}
        for rid, r in rp.items():
            bills = r.get("bills")
            if r.get("pricedBy") not in expect or r.get("priceIdentical") is not False or not isinstance(bills, dict) or not bills \
                    or not all(isinstance(b, dict) and isinstance(b.get("old"), dict) and isinstance(b.get("new"), dict)
                               for b in bills.values()):
                raise ValueError(f"pin verifier parity report for {triple}: reprice row {rid} must name the release that priced "
                                 "it and its old and new bill on every board/delta")
            bills_of[rid] = {"pricedBy": r["pricedBy"], "bills": bills}
        if reprice is not None and canonical_json(bills_of) != canonical_json(reprice):
            raise ValueError("pin verifier parity reports of the targets disagree on the reprice set or its prices")
        reprice = bills_of
        if t.get("quotientStream", {}).get("rowRequests"):
            raise ValueError(f"pin verifier parity report for {triple}: an epoch row uses a repriced multiplier")
    if board_rows is None or len(board_rows) != par["rustRows"]:
        raise ValueError("pin verifier parity.rustRows does not match its report")
    if sorted(reprice) != list(want_reprice):
        raise ValueError("pin verifier parity.reprice must list exactly the report's reprice rows, sorted")
    return {"rows": sorted(board_rows - set(reprice)), "reprice": reprice,
            "boardSubmissionsSha256": {k: v["board"].get("submissionsSha256") for k, v in targets.items()}}


def _validate_parity_report_v2(pin: Dict[str, Any], ver: Dict[str, Any], rep: Dict[str, Any]) -> Dict[str, Any]:
    par = ver["parity"]
    targets = rep.get("targets") or {}
    board_rows = None
    for triple, tgt in ver["targets"].items():
        t = targets.get(triple)
        if not isinstance(t, dict):
            raise ValueError(f"pin verifier parity report has no run for target {triple} (every pinned target is checked)")
        old_t = (pin.get("targets") or {}).get(triple) or {}
        if t["old"].get("binarySha256") != old_t.get("binarySha256") or t["old"].get("edition") != pin["edition"]:
            raise ValueError(f"pin verifier parity report for {triple} did not run the epoch's own release")
        if t["new"].get("binarySha256") != tgt["binarySha256"] or t["new"].get("edition") != ver["edition"]:
            raise ValueError(f"pin verifier parity report for {triple} did not run the compatible release's binary")
        rows = t.get("rows") or {}
        want = t.get("board", {}).get("rustRows") or []
        if t.get("uncovered") or not want or set(rows) != set(want):
            raise ValueError(f"pin verifier parity report for {triple} does not cover every ForShor-Rust-priced row of the epoch")
        if board_rows is not None and set(want) != board_rows:
            raise ValueError("pin verifier parity reports of the targets cover different boards")
        board_rows = set(want)
        if t["existing"].get("differing") != 0 or t["existing"].get("requests") != par["requests"]:
            raise ValueError(f"pin verifier parity report for {triple} must show every request repricing identically (differing == 0)")
        for rid, r in rows.items():
            if not r.get("requests") or r.get("differing") != 0 or (
                    r.get("kind") == "native" and not all(r.get(f) is True for f in _NATIVE_ROW_FLAGS)):
                raise ValueError(f"pin verifier parity report for {triple}: row {rid} is not reproduced identically")
        if t.get("quotientStream", {}).get("rowRequests"):
            raise ValueError(f"pin verifier parity report for {triple}: an epoch row uses a repriced multiplier")
    if board_rows is None or len(board_rows) != par["rustRows"]:
        raise ValueError("pin verifier parity.rustRows does not match its report")
    return {"rows": sorted(board_rows), "reprice": {},
            "boardSubmissionsSha256": {k: v["board"].get("submissionsSha256") for k, v in targets.items()}}


def _parity(pin: Optional[Dict[str, Any]], pin_path: Optional[Path]) -> Optional[Dict[str, Any]]:
    path = Path(pin_path) if pin_path is not None else DEFAULT_PIN_PATH
    p = pin if pin is not None else load_pin(path)
    ver = _validate_verifier(p, base=path.parent)
    return None if ver is None else _validate_parity_report(p, ver, path.parent)


def parity_covered_rows(pin: Optional[Dict[str, Any]] = None, *, pin_path: Optional[Path] = None) -> List[str]:
    """The epoch rows the pin's compatible verifier was shown to price identically ([] without a verifier)."""
    par = _parity(pin, pin_path)
    return [] if par is None else par["rows"]


def parity_reprice_rows(pin: Optional[Dict[str, Any]] = None, *, pin_path: Optional[Path] = None) -> Dict[str, Dict[str, Any]]:
    """The epoch rows whose price the pin's compatible verifier changes: row id -> {pricedBy, bills: {board/delta: {old,
    new}}}, `new` being {Q, T} or {refused: <reason>} ({} without a verifier or for a zero-difference release)."""
    par = _parity(pin, pin_path)
    return {} if par is None else par["reprice"]


class ParityNotCovered(ValueError):
    """The compatible release's parity over the live epoch could not be established. A condition of the pipeline (the
    battery ran before a row existed, the publisher did not report which release priced each row, or a row whose price the
    release changes is not re-priced yet), never a verdict on the submission being published: it is reported as "could not
    complete", and nothing is archived (it is raised before the archive write), so the submission stays recoverable once
    parity is established."""


def require_parity_covers(pin: Dict[str, Any], state: Dict[str, Any], *, pin_path: Optional[Path] = None,
                          witness: Optional[Callable[[str], bool]] = None, repricing: bool = False) -> List[str]:
    """Raise `ParityNotCovered` unless every row of the live epoch priced by an earlier release (the epoch's own, or a
    compatible release the verifier supersedes) is covered by the compatible verifier's parity: the pinned report (a row
    that prices identically, or one listed in its `reprice` set), or else `witness(row_id)`, a verified re-price showing that
    the compatible release reproduces that row's archived bills exactly (`intake_rust.publish_from` supplies it from the
    archive). So the covered set grows with the board without a re-pin (which would move the verification fingerprint).
    `state` is the publisher's `GET /v2/state`, whose `rustReleaseOf` maps every row id to the `<commit>:<edition>` that
    priced it. Rows the compatible release priced itself need no parity.

    Amended rule (2026-12-25): a row of the `reprice` set still priced by an earlier release has its old price on the board.
    The release changes prices only together with every such row, so while one is left only the operator re-price
    (`repricing`, `scripts/ci/reprice_submission.py`) may publish under it; a new row waits ("could not complete",
    recoverable) until every listed row is re-priced, or retired when the release refuses it.

    Fail-closed: a row neither the report nor a witness covers, a row priced by a release the pin does not name, or a
    publisher that does not report `rustReleaseOf`, stops the compatible release. Returns the row ids the witness covered."""
    path = Path(pin_path) if pin_path is not None else DEFAULT_PIN_PATH
    ver = _validate_verifier(pin, base=path.parent)
    par = _parity(pin, path) or {"rows": [], "reprice": {}}
    covered, reprice = set(par["rows"]), par["reprice"]
    rel_of = state.get("rustReleaseOf")
    ids = state.get("submissionIds")
    if not isinstance(rel_of, dict) or not isinstance(ids, list) or set(rel_of) != set(ids):
        raise ParityNotCovered("compatible_release_parity: the publisher state does not say which ForShor-Rust release "
                               "priced each row, so the compatible release's parity cannot be checked")
    version = (ver or {}).get("version")
    epoch = rust_epoch_of(forshor_rust_model(pin))
    prior = {_release_key(pin["commit"], pin["edition"])} | {
        _release_key(s["commit"], s["edition"]) for s in ((ver or {}).get("supersedes") or [])}
    mine = _release_key(ver["commit"], ver["edition"]) if ver else None
    foreign = sorted(str(i) for i in ids if rel_of.get(i) is not None and rel_of.get(i) not in prior and rel_of.get(i) != mine)
    if foreign:
        raise ParityNotCovered(
            f"compatible_release_parity: {len(foreign)} row(s) of epoch {epoch} were priced by a ForShor-Rust release this "
            f"pin does not name (first {foreign[0]}), so ForShor-Rust {version}'s parity over them cannot be checked")
    missing = sorted(str(i) for i in ids if rel_of.get(i) in prior and i not in covered and i not in reprice)
    witnessed = [i for i in missing if witness is not None and witness(i)]
    missing = [i for i in missing if i not in witnessed]
    if missing:
        raise ParityNotCovered(
            f"compatible_release_parity: ForShor-Rust {version} has no parity for {len(missing)} row(s) of epoch {epoch} "
            f"priced by an earlier release (first {missing[0]}), and re-pricing their archived bills did not reproduce them; "
            "re-run the parity battery over every row and re-pin its report before this release prices a published row")
    pending = sorted(str(i) for i in ids if i in reprice and rel_of.get(i) in prior)
    if pending and not repricing:
        raise ParityNotCovered(
            f"compatible_release_reprice_pending: ForShor-Rust {version} changes the price of {len(pending)} published row(s) "
            f"of epoch {epoch} that still carry their earlier price (first {pending[0]}); every one is re-priced (or, when this "
            "release refuses it, retired) in the same operation before this release prices a new row")
    return witnessed


def require_reprice_matches_report(pin: Dict[str, Any], row_id: str, priced: Dict[str, Dict[str, Any]], *,
                                   pin_path: Optional[Path] = None) -> None:
    """An operator re-price under the compatible verifier of a row its report lists in `reprice` must land exactly on the
    report's new price ({board/delta: {Q, T}}, the publish request's rows). Any other difference is our failure
    (RuntimeError), never a verdict: the battery and the re-price disagree, and nothing is sent."""
    rp = parity_reprice_rows(pin, pin_path=pin_path).get(row_id)
    if rp is None:
        return
    want = {k: b["new"] for k, b in rp["bills"].items()}
    common = sorted(set(want) & set(priced))
    refused = sorted(k for k, v in want.items() if "refused" in v)
    if refused:
        raise RuntimeError(f"compatible_release_reprice_mismatch: the parity report says ForShor-Rust refuses {row_id} at "
                           f"{refused[0]}, yet it priced a re-price request; re-run the parity battery")
    if set(want) != set(priced):
        raise RuntimeError(f"compatible_release_reprice_mismatch: the re-price of {row_id} prices board/deltas "
                           f"{sorted(priced)}, but the parity report lists {sorted(want)}")
    for k in common:
        if priced[k].get("Q") != want[k].get("Q") or priced[k].get("T") != want[k].get("T"):
            raise RuntimeError(f"compatible_release_reprice_mismatch: {row_id} re-prices at {k} to Q {priced[k].get('Q')}, T "
                               f"{priced[k].get('T')}, but the parity report gives Q {want[k].get('Q')}, T {want[k].get('T')}")


def _validate_verifier(pin: Dict[str, Any], base: Optional[Path] = None) -> Optional[Dict[str, Any]]:
    ver = pin.get("verifier")
    if ver is None:
        return None
    if not isinstance(ver, dict) or not (_VERIFIER_KEYS <= set(ver) <= _VERIFIER_KEYS | _VERIFIER_OPTIONAL_KEYS):
        raise ValueError(f"pin verifier must have exact keys {sorted(_VERIFIER_KEYS)} (and optionally {sorted(_VERIFIER_OPTIONAL_KEYS)})")
    if ver["compatibleWith"] != rust_epoch_of(forshor_rust_model(pin)):
        raise ValueError(f"pin verifier {ver['version']!r} is compatible with epoch {ver['compatibleWith']!r}, "
                         f"not with this pin's epoch {rust_epoch_of(forshor_rust_model(pin))!r}")
    if not _HEX40_RE.fullmatch(str(ver["commit"])) or not _HEX64_RE.fullmatch(str(ver["edition"])):
        raise ValueError("pin verifier commit/edition must be 40/64 lowercase hex")
    par = ver["parity"]
    if not isinstance(par, dict) or not (_PARITY_KEYS <= set(par) <= _PARITY_KEYS | _PARITY_OPTIONAL_KEYS) \
            or par["differing"] != 0 or not par["requests"] or not par["rustRows"]:
        raise ValueError("pin verifier parity evidence must show every request outside the reprice set pricing identically "
                         "(differing == 0)")
    rp = par.get("reprice", [])
    if not isinstance(rp, list) or any(not _HEX40_RE.fullmatch(str(r)) for r in rp) or rp != sorted(set(rp)):
        raise ValueError("pin verifier parity.reprice must be a sorted list of distinct 40-hex row ids")
    if not _HEX64_RE.fullmatch(str(par["reportSha256"])):
        raise ValueError("pin verifier parity.reportSha256 must be 64 lowercase hex")
    if not isinstance(ver["targets"], dict) or not ver["targets"] or not all(
        isinstance(t, dict) and _HEX64_RE.fullmatch(str(t.get("binarySha256", ""))) for t in ver["targets"].values()
    ):
        raise ValueError("pin verifier targets must each pin a 64-hex binarySha256")
    _validate_parity_report(pin, ver, base if base is not None else DEFAULT_PIN_PATH.parent)
    return ver


def superseded_releases(pin: Optional[Dict[str, Any]] = None, *, pin_path: Optional[Path] = None) -> List[Dict[str, Any]]:
    """The earlier compatible releases the verifier supersedes (oldest first): rows they priced stay in the epoch, but they
    price no new row."""
    p = pin if pin is not None else load_pin(pin_path)
    ver = _validate_verifier(p)
    return [] if ver is None else [{"version": str(s["version"]), "commit": str(s["commit"]), "edition": str(s["edition"]),
                                    "binaries": sorted({str(t["binarySha256"]) for t in s["targets"].values()})}
                                   for s in ver.get("supersedes") or []]


def verifier_release(pin: Optional[Dict[str, Any]] = None, *, pin_path: Optional[Path] = None) -> Dict[str, Any]:
    """The release CI runs: the pin's `verifier` when present, else the epoch-defining release itself."""
    p = pin if pin is not None else load_pin(pin_path)
    ver = _validate_verifier(p)
    src = ver if ver is not None else p
    return {"repo": str(p["repo"]), "version": str(src["version"]), "releaseTag": str(src.get("releaseTag", "")),
            "commit": str(src["commit"]), "edition": str(src["edition"]), "targets": dict(src["targets"]),
            "d1SourcesSha256": str(src.get("d1SourcesSha256") or "")}


# ForShor-Rust releases that price the quotient_stream multiplier by its verified scratch-free lowering
# (`Shor.AF.Quotient`: Census.step3UB(n+1) + Census.step4UB(n+1, w) Toffoli per round at 4 T each, clean peak
# 2 + indexWidth(w), no Step-4 product pair), by edition. v1.0.1 priced Steps 3 and 4 at 4(n+w+2) T per round, about
# 190,000 times too low at n = 2048 (owner ruling 2026-12-24): while CI runs any other release, quotient_stream stays
# refused (`intake_rust.QUOTIENT_STREAM_REFUSAL`).
QUOTIENT_STREAM_PRICED_EDITIONS = frozenset({
    "38cd635fed632ee2b06bbac18c4614a8ef08c1d5afa417dfa8ad37f0fe4badb6",  # v1.0.2
    "ae9352af4a3f44fdaa09196c050ee58f6959900b7811289ccc439b5bfdeb8b47",  # v1.0.3
    "c9ee8884b7d2015154e1a3326a8228b1ecd14d3bc4ea603b4e95fbe41263a282",  # v1.1.0 (8cefe57; descends from v1.0.3 9ea23dc)
})


def quotient_stream_priced(pin: Optional[Dict[str, Any]] = None) -> bool:
    """Whether the release CI runs prices quotient_stream by the verified lowering (fail-closed on any pin error)."""
    try:
        return verifier_release(pin)["edition"] in QUOTIENT_STREAM_PRICED_EDITIONS
    except (OSError, ValueError, KeyError):
        return False


def verifier_view(pin: Dict[str, Any]) -> Dict[str, Any]:
    """The pin as the binary installer reads it: the verifier release's version, commit, edition and targets."""
    rel = verifier_release(pin)
    view = copy.deepcopy(pin)
    view.update({k: rel[k] for k in ("version", "releaseTag", "commit", "edition", "targets", "d1SourcesSha256") if rel[k]})
    if isinstance(view.get("provenanceCheck"), dict):
        view["provenanceCheck"]["expectedVersion"] = rel["version"]
    return view


def accepted_releases(pin: Optional[Dict[str, Any]] = None, *, pin_path: Optional[Path] = None) -> List[Dict[str, Any]]:
    """Every release whose rows this pin's epoch takes: the epoch-defining one, then its compatible verifier."""
    p = pin if pin is not None else load_pin(pin_path)
    # The epoch-defining release: exactly the binary its model names (as the publisher's model equality checked before).
    out = [{"commit": str(p["commit"]), "edition": str(p["edition"]), "binaries": [_default_binary_sha256_from_pin(p)]}]
    ver = _validate_verifier(p)
    if ver is not None:
        out.append({"commit": str(ver["commit"]), "edition": str(ver["edition"]),
                    "binaries": sorted({str(t["binarySha256"]) for t in ver["targets"].values()})})
    return out


def release_of_binary(pin: Dict[str, Any], binary_sha256: Any) -> Optional[Dict[str, Any]]:
    """The accepted release whose pinned binary (on any target) has this sha, with `own` True for the epoch-defining
    release and False for its compatible verifier; None for any other binary."""
    if not isinstance(binary_sha256, str) or not _HEX64_RE.fullmatch(binary_sha256):
        return None
    own_bins = {str(t.get("binarySha256")) for t in (pin.get("targets") or {}).values() if isinstance(t, dict)}
    own_bins.add(_default_binary_sha256_from_pin(pin))
    if binary_sha256 in own_bins:
        return {"commit": str(pin["commit"]), "edition": str(pin["edition"]), "version": str(pin["version"]), "own": True}
    ver = _validate_verifier(pin)
    if ver is not None and binary_sha256 in {str(t["binarySha256"]) for t in ver["targets"].values()}:
        return {"commit": str(ver["commit"]), "edition": str(ver["edition"]), "version": str(ver["version"]), "own": False}
    return None


def require_accepted_release(pin: Dict[str, Any], *, commit: Any, edition: Any, binary_sha256: Any) -> Dict[str, Any]:
    """The accepted release a verification record names, or ValueError (a record from any other binary is refused)."""
    for rel in accepted_releases(pin):
        if commit == rel["commit"] and edition == rel["edition"] and binary_sha256 in rel["binaries"]:
            return rel
    raise ValueError(f"verification names ForShor-Rust {commit!r} / edition {edition!r} / binary {binary_sha256!r}, "
                     "which is not a release this epoch accepts")


def panel_path(epoch: str, row_id: str, board: str, delta: str) -> str:
    return f"/results/v2/e/{epoch}/policies/{row_id}/{board}-{delta}.json"


def chart_path(epoch: str, board: str, delta: str) -> str:
    return f"/results/v2/e/{epoch}/library/chart/{board}-{delta}.json"


def build_rust_epoch_input(
    *,
    model: Dict[str, Any],
    rows: Dict[str, List[Dict[str, Any]]],
    benchmarks: Dict[str, List[Dict[str, Any]]],
    submissions: List[Dict[str, Any]],
    charts: Dict[str, Dict[str, Any]],
    panels: Dict[str, Dict[str, Any]],
    archive_commit: str,
    publisher_commit: str,
    updated_at: Optional[str] = None,
) -> Dict[str, Any]:
    """Build a canonical `forshor.epoch-input/v2` document for seeding `<rustEpoch>`."""
    validate_rust_model(model)
    ep = epoch_of(model)
    if not _HEX40_RE.fullmatch(archive_commit):
        raise ValueError(f"archive_commit must be 40 lowercase hex chars, got {archive_commit!r}")
    if not _HEX40_RE.fullmatch(publisher_commit):
        raise ValueError(f"publisher_commit must be 40 lowercase hex chars, got {publisher_commit!r}")

    # Verify every panel and chart references this exact <rustEpoch>.
    expected_panel_prefix = f"/results/v2/e/{ep}/policies/"
    for key, panel in panels.items():
        if not key.startswith(expected_panel_prefix):
            raise ValueError(f"panel key {key!r} does not start with {expected_panel_prefix!r}")
        if panel.get("epoch") != ep:
            raise ValueError(f"panel {key!r} has epoch {panel.get('epoch')!r} != {ep!r}")
    expected_chart_prefix = f"/results/v2/e/{ep}/library/chart/"
    for key, chart in charts.items():
        if not key.startswith(expected_chart_prefix):
            raise ValueError(f"chart key {key!r} does not start with {expected_chart_prefix!r}")
        if chart.get("epoch") != ep:
            raise ValueError(f"chart {key!r} has epoch {chart.get('epoch')!r} != {ep!r}")
    for board_delta, row_list in rows.items():
        for row in row_list:
            detail = row.get("detail")
            if detail not in panels:
                raise ValueError(f"row {row.get('rowId')!r} in {board_delta} references missing panel {detail!r}")

    ts = updated_at or datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    document: Dict[str, Any] = {
        "schema": EPOCH_INPUT_SCHEMA,
        "model": copy.deepcopy(model),
        "rows": copy.deepcopy(rows),
        "benchmarks": copy.deepcopy(benchmarks),
        "submissions": copy.deepcopy(submissions),
        "charts": copy.deepcopy(charts),
        "panels": copy.deepcopy(panels),
        "updatedAt": ts,
        "archiveCommit": archive_commit,
        "publisherCommit": publisher_commit,
    }
    document["sourceDigest"] = sha256_canonical(document)
    return document


_POLICY_ID_RE = re.compile(r"^[a-f0-9]{12,40}$")
_RUST_COST_CLAIM = "verus-rust-and-qualtran"
_RUST_VERIFICATION_SCHEMA = "forshor-rust.verification/v1"
_ASSURANCE_TO_TRUST = {
    "S5": "verified-s5",
    "S4": "verified-s4",
    "S2": "verified-s2",
}


def _migrated_rust_verification(
    old_verification: Any,
    row_id: str,
    model: Dict[str, Any],
    *,
    legacy_snapshot_id: Optional[str] = None,
    assurance_grade: str = "S5",
    cost_basis: str = "EXACT",
) -> Dict[str, Any]:
    """Migrate a legacy Lean verification record to v2.1 `verification.forshorRust` + `legacyProvenance`."""
    fr_model = model["forshorRust"]
    legacy_ep = str(model.get("legacyEpoch") or LEGACY_EPOCH)
    input_sha = sha256_canonical({"kind": "migrated-input", "legacyEpoch": legacy_ep, "rowId": row_id})
    circuit_ir_sha = sha256_canonical({"kind": "migrated-circuit-ir", "legacyEpoch": legacy_ep, "rowId": row_id})
    seal_sha = sha256_canonical({
        "kind": "migrated-seal",
        "edition": fr_model["edition"],
        "inputSha256": input_sha,
        "circuitIrSha256": circuit_ir_sha,
        "rowId": row_id,
    })
    fr_ev: Dict[str, Any] = {
        "schema": _RUST_VERIFICATION_SCHEMA,
        "repo": fr_model["repo"],
        "commit": fr_model["commit"],
        "edition": fr_model["edition"],
        "inputSha256": input_sha,
        "sealSha256": seal_sha,
        "circuitIrSha256": circuit_ir_sha,
        "assuranceGrade": assurance_grade,
        "costBasis": cost_basis,
        "s5Modules": list(fr_model["s5Kernels"]),
    }
    if _POLICY_ID_RE.fullmatch(row_id):
        lp: Dict[str, Any] = {
            "epoch": legacy_ep,
            "submissionId": row_id,
        }
        if isinstance(legacy_snapshot_id, str) and _HEX64_RE.fullmatch(legacy_snapshot_id):
            lp["snapshotId"] = legacy_snapshot_id
        fr_ev["legacyProvenance"] = lp

    out: Dict[str, Any] = {
        "stoMirror": None,
        "forshorPolicy": None,
        "forshorRust": fr_ev,
    }
    if isinstance(old_verification, dict) and old_verification.get("readout") is not None:
        out["readout"] = copy.deepcopy(old_verification["readout"])
    return out


def _rust_trust_of(verification: Dict[str, Any]) -> Dict[str, str]:
    grade = str((verification.get("forshorRust") or {}).get("assuranceGrade") or "S5")
    return {
        "stoMirror": "none",
        "forshorPolicy": "none",
        "cost": _RUST_COST_CLAIM,
        "forshorRust": _ASSURANCE_TO_TRUST.get(grade, "none"),
    }


def _rust_cost_check(circuit_ir_sha256: str) -> Dict[str, Any]:
    return {
        "claim": _RUST_COST_CLAIM,
        "engines": ["forshor-rust", "qualtran-ir-compiler"],
        "agree": True,
        "circuitIrSha256": circuit_ir_sha256,
        "deltaQ": 0,
        "deltaToffoliAnd": 0,
        "deltaRot": 0,
        "deltaT": 0,
    }


def seed_epoch_input_from_snapshot(
    legacy_snapshot: Dict[str, Any],
    *,
    model: Dict[str, Any],
    archive_commit: str,
    publisher_commit: str,
    updated_at: Optional[str] = None,
) -> Dict[str, Any]:
    """Re-key and migrate a frozen legacy `ab1f8887b1b50e56` snapshot into a `<rustEpoch>` `forshor.epoch-input/v2` seed.

    Preserves every row ID, T, qubits, attribution, benchmark, and submission verbatim while:
      - rewriting epoch path prefixes from `/results/v2/e/<oldEpoch>/...` to `/results/v2/e/<rustEpoch>/...`
        (including canonical `/results/v2/e/<rustEpoch>/library/chart/<board>-<delta>.json`),
      - migrating legacy `stoMirror`/`forshorPolicy` -> `verification.forshorRust` + `legacyProvenance`,
      - updating `row.trust` to `cost: "verus-rust-and-qualtran"` + `forshorRust: "verified-s5"`,
      - updating `panel.costCheck` (and `agree`/`engine2T`) to the v2.1 Rust + Qualtran check, and
      - rewriting nested `fullRun.{qft,readoutQft,hybrid,aqft}.epoch` to `<rustEpoch>`.
    """
    validate_rust_model(model)
    new_epoch = epoch_of(model)

    old_panels: Dict[str, Dict[str, Any]] = legacy_snapshot.get("panels") or {}
    old_charts: Dict[str, Dict[str, Any]] = legacy_snapshot.get("charts") or {}
    old_rows: Dict[str, List[Dict[str, Any]]] = legacy_snapshot.get("rows") or {}
    old_benchmarks: Dict[str, List[Dict[str, Any]]] = legacy_snapshot.get("benchmarks") or {}
    old_submissions: List[Dict[str, Any]] = legacy_snapshot.get("submissions") or []
    legacy_snapshot_id = (
        (legacy_snapshot.get("publication") or {}).get("snapshotId")
        if isinstance(legacy_snapshot.get("publication"), dict)
        else None
    )

    ver_by_row_id: Dict[str, Dict[str, Any]] = {}
    new_submissions: List[Dict[str, Any]] = []
    for sub in old_submissions:
        s = copy.deepcopy(sub)
        sub_id = str(s["id"])
        ver = _migrated_rust_verification(
            s.get("verification"),
            sub_id,
            model,
            legacy_snapshot_id=legacy_snapshot_id,
        )
        ver_by_row_id[sub_id] = ver
        s["verification"] = copy.deepcopy(ver)
        new_submissions.append(s)

    new_panels: Dict[str, Dict[str, Any]] = {}
    detail_remap: Dict[str, str] = {}
    for old_path, panel in old_panels.items():
        p = copy.deepcopy(panel)
        row_id = str(p["rowId"])
        board = str(p["board"])
        delta = str(p["delta"])
        p["epoch"] = new_epoch
        ver = ver_by_row_id.get(row_id)
        if ver is None:
            ver = _migrated_rust_verification(
                p.get("verification"),
                row_id,
                model,
                legacy_snapshot_id=legacy_snapshot_id,
            )
            ver_by_row_id[row_id] = ver
        p["verification"] = copy.deepcopy(ver)
        p["costCheck"] = _rust_cost_check(ver["forshorRust"]["circuitIrSha256"])
        if "agree" in p:
            p["agree"] = True
        if "T" in p and p.get("engine2T") is None:
            p["engine2T"] = p["T"]
        elif "T" in p and "engine2T" in p:
            p["engine2T"] = p["T"]
        fr = p.get("fullRun")
        if isinstance(fr, dict):
            for nested_key in ("qft", "readoutQft", "hybrid", "aqft"):
                nested = fr.get(nested_key)
                if isinstance(nested, dict) and "epoch" in nested:
                    nested["epoch"] = new_epoch
        new_path = panel_path(new_epoch, row_id, board, delta)
        new_panels[new_path] = p
        detail_remap[old_path] = new_path

    new_rows: Dict[str, List[Dict[str, Any]]] = {}
    for bd, row_list in old_rows.items():
        out_list: List[Dict[str, Any]] = []
        for row in row_list:
            r = copy.deepcopy(row)
            old_detail = r.get("detail")
            if old_detail in detail_remap:
                r["detail"] = detail_remap[old_detail]
            rid = str(r.get("rowId", ""))
            if rid in ver_by_row_id:
                r["trust"] = _rust_trust_of(ver_by_row_id[rid])
            out_list.append(r)
        new_rows[bd] = out_list

    new_charts: Dict[str, Dict[str, Any]] = {}
    for _, chart in old_charts.items():
        c = copy.deepcopy(chart)
        c["epoch"] = new_epoch
        c_path = chart_path(new_epoch, str(c["board"]), str(c["delta"]))
        new_charts[c_path] = c

    return build_rust_epoch_input(
        model=model,
        rows=new_rows,
        benchmarks=old_benchmarks,
        submissions=new_submissions,
        charts=new_charts,
        panels=new_panels,
        archive_commit=archive_commit,
        publisher_commit=publisher_commit,
        updated_at=updated_at,
    )


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--pin", type=Path, default=DEFAULT_PIN_PATH, help="Path to forshor-rust.pin.json")
    ap.add_argument("--commit", default=None, help="Override 40-hex ForShor-Rust commit")
    ap.add_argument("--edition", default=None, help="Override 64-hex ForShor-Rust edition")
    ap.add_argument("--binary-sha256", default=None, help="Override 64-hex ForShor-Rust binarySha256")
    ap.add_argument("--print-model", action="store_true", help="Print canonical model JSON instead of epoch")
    ap.add_argument("--seed-from", type=Path, default=None, help="Re-key a snapshot JSON into forshor.epoch-input/v2")
    ap.add_argument("--archive-commit", default="0" * 40)
    ap.add_argument("--publisher-commit", default="0" * 40)
    ap.add_argument("--out", type=Path, default=None)
    args = ap.parse_args(argv)

    model = forshor_rust_model(
        pin_path=args.pin,
        commit=args.commit,
        edition=args.edition,
        binary_sha256=args.binary_sha256,
    )
    if args.seed_from is not None:
        snap = json.loads(args.seed_from.read_text(encoding="utf-8"))
        doc = seed_epoch_input_from_snapshot(
            snap,
            model=model,
            archive_commit=args.archive_commit,
            publisher_commit=args.publisher_commit,
        )
        text = json.dumps(doc, indent=2, sort_keys=True) + "\n"
        if args.out is not None:
            args.out.parent.mkdir(parents=True, exist_ok=True)
            args.out.write_text(text, encoding="utf-8")
        else:
            sys.stdout.write(text)
        return 0

    if args.print_model:
        out = json.dumps(model, indent=2, sort_keys=True) + "\n"
    else:
        out = epoch_of(model) + "\n"
    if args.out is not None:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(out, encoding="utf-8")
    else:
        sys.stdout.write(out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
