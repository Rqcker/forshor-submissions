"""PRE_FREE_DIGEST skeleton (rule-freeing workstream WS-V, stage S0). Standard library, plus the repository's own modules.

A freed rule is a REFUSAL THAT BECOMES AN ACCEPTANCE, and nothing else may move. This module freezes what the gate, the
intake and the overlays refuse today and turns every later change into a named, declared flip:

  1. GATE SURFACE. `source_gate_surface` runs 12 entry points over a fixed corpus of sources. The baseline
     (`freeing_data/pre_free_surface.json`) keeps, per source and entry point, whether it was accepted and a hash of
     the exact text; `SURFACE_DIGEST` itself is kept too (`PRE_FREE_DIGEST`, the digest of the corpus at the base commit).
  2. REFUSAL IDS. Every `R:<id>` the gate (`policy_source.py`), the intake (`intake_v2.py`) and any module of
     `export_v2/` can emit (`agent_rules_check.emitted_ids`), frozen as a list.
  3. THE FLIP LIST. `freeing_data/pre_free_flips.json` (EMPTY at the base) declares, per rule row (A1, B1, ...), the flips that
     row may make. `diff()` compares the current surface with the baseline and returns the undeclared flips, the declared
     ones that did not happen, every accept-to-refuse (never allowed), every text change nobody declared, new and removed ids
     nobody declared. A row may only flip refusals on its own list; an unready row is dropped by deleting its list entry.
  4. ENTRY KIND. `archive_policy.entry_kind` (and `entry_boards`, `entry_route`) of every archived index entry (104 at the
     snapshot), frozen as hashes by policy id, plus the axis defaults.
  5. READOUT LEDGER PROBE. The four recorded readout pairs, the current pair (pin 6230a6a, `ruleSha256` ef3fcdf1...), the
     ledger snapshot and the size of the evidence ledger, and, over a `submission-results` snapshot, that every measured
     evidence object is in the ledger or names the current pair.

  6. FREED-SHAPE CORPUS. `check` also covers the `extra|<ROW>/<case>|<Board>|<header>` sources of `freeing_corpus.py` (stage S2a): their
     baseline is `freed_corpus_surface.json.gz`, the same format, so a row declares its flips on them in the same flip list
     (`freed_flip_plan.json` holds the planned entries).

    python scripts/ci/freeing_pre_free.py record [--corpus DIR]    # (re)write the baselines (base commit only)
    python scripts/ci/freeing_pre_free.py check  [--corpus DIR]
"""
from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
DATA = HERE / "freeing_data"
SURFACE = DATA / "pre_free_surface.json.gz"
FLIPS = DATA / "pre_free_flips.json"
ENTRY_KINDS = DATA / "entry_kind_baseline.json"
LEDGER = DATA / "readout_ledger_baseline.json"
BASE_COMMIT = "3fb02c0d255366a9273272b5ef5e7778fa993aad"
sys.path[:0] = [str(ROOT), str(HERE), str(ROOT / "evaluation"), str(ROOT / "scripts"), str(ROOT / "evaluation" / "starter")]

import source_gate_surface as sgs  # noqa: E402

#: The two readout facts the task pins: four recorded pairs, and the current pair.
CURRENT_PIN = "6230a6a4981a3395f9d195edd571e5e3b91863c9"
CURRENT_RULE_PREFIX = "ef3fcdf1"
RECORDED_PAIR_PINS = ("3a2b878c7e6194e182e10ad9bc06dec90e027a06", "ca934108f733b51cd5c5098cb131074c346cf6ca",
                      "3ed5646037137fe27be2c25c07d350c784424fb1", "99f671f8f1d08b25c78e2b51b736c3524e3f9998", "624ea86ce73cf508fa0906be05190beb9d5f8570", "b5f9485a850a89c046c5c73a21929c4d4a000a2b", "ef6ae76d97062a3e91202e2aa4d1173ac68892d0", "183ae1cec4b2fc27a1a115dcbf8b2b74638e8cc2")


def h(text) -> str:
    return hashlib.sha256(str(text).encode("utf-8")).hexdigest()


# ---------------------------------------------------------------------------------------------------- 1. gate surface
def surface(observed=None) -> dict:
    """`{source name: {entry point: [accepted, sha256-prefix of the exact text]}}` for the current gate, over the corpus."""
    observed = sgs.observations() if observed is None else observed
    return {name: {ep: [row[0] == "ok", h(row[1])[:12]] for ep, row in rows.items()} for name, rows in sorted(observed.items())}


def snapshot() -> dict:
    s = surface()
    return {"schema": "freeing.pre-free-surface/v1", "baseCommit": BASE_COMMIT, "preFreeDigest": sgs.SURFACE_DIGEST,
            "entryPoints": list(sgs.ENTRY_POINTS), "sources": len(s), "surface": s}


SCAN_DIRS = ("evaluation", "scripts")
#: A re-record is refused unless these are byte-identical to the base commit (and carry no untracked file).
RECORD_GUARD = ("scripts/ci/policy_source.py", "evaluation/intake_v2.py", "evaluation/export_v2", "evaluation/archive_policy.py",
                "evaluation/starter")


def scan_files(root: Path = ROOT) -> list:
    """Every non-test Python file that could emit a refusal id: the gate's own list (`agent_rules_check.code_paths`, git
    tracked) PLUS everything on disk under `evaluation/` and `scripts/` (so an untracked file, or one outside the gate's
    list, cannot emit an id unseen). Left out: tests (`test_*`, `pytests/`: they assert ids, they do not emit them) and this tooling's own
    `scripts/ci/freeing_*` files; a `freeing_*` module anywhere else is scanned."""
    import agent_rules_check as arc
    try:
        files = set(arc.code_paths(root))
    except (OSError, subprocess.CalledProcessError):        # not a git checkout: the disk scan below covers it
        files = set()
    for top in SCAN_DIRS:
        for path in (root / top).rglob("*.py"):
            rel = path.relative_to(root).as_posix()
            name = path.name
            if "__pycache__" in path.parts or "/pytests/" in "/" + rel or name.startswith("test_"):
                continue
            if rel.startswith("scripts/ci/") and name.startswith("freeing_"):       # this tooling's own files only
                continue
            files.add(rel)
    return sorted(files)


def refusal_sites(root: Path = ROOT) -> dict:
    """`{id: {file: occurrences}}` over `scan_files`: where every `R:<id>` is spelled, and how often."""
    import agent_rules_check as arc
    sites: dict = {}
    for rel in scan_files(root):
        for i in arc.ID.findall((root / rel).read_text(encoding="utf-8", errors="replace")):
            sites.setdefault(i, {}).setdefault(rel, 0)
            sites[i][rel] += 1
    return {i: dict(sorted(files.items())) for i, files in sorted(sites.items())}


def refusal_ids() -> dict:
    """`{id: [files]}` (the sites without the counts)."""
    return {i: sorted(files) for i, files in refusal_sites().items()}


def _matches(pattern: str, name: str) -> bool:
    return name == pattern or (pattern.endswith("*") and pattern != "*" and name.startswith(pattern[:-1]))


def _is_pattern(decl: dict) -> bool:
    return decl["source"].endswith("*") or decl.get("entry", "*") == "*" or str(decl.get("entry", "")).endswith("*")


def _entry_matches(pattern: str, ep: str) -> bool:
    return pattern == "*" or _matches(pattern, ep)


def validate_flips(flips: dict) -> list:
    """Shape problems of the flip list. A declaration names a source (exact, or a prefix ending in `*`; a bare `*` is not a
    source) and an entry point (exact or `*`); one that is a pattern MUST say `expect`, the exact number of (source, entry)
    pairs it flips, so a wildcard cannot free more than its row meant to."""
    problems = []
    for r in flips.get("rows", []):
        if not r.get("row"):
            problems.append("a row without a name")
        for kind in ("flips", "textChanges"):
            for d in r.get(kind, []):
                where = f"{r.get('row')}: {kind} {d}"
                if not isinstance(d.get("source"), str) or d["source"] in ("", "*"):
                    problems.append(f"{where}: a source must be named (a bare `*` frees the whole gate)")
                    continue
                if _is_pattern(d) and not (type(d.get("expect")) is int and d["expect"] > 0):
                    problems.append(f"{where}: a pattern needs a positive integer `expect` (how many pairs it flips)")
                if not _is_pattern(d) and "expect" in d and d["expect"] != 1:
                    problems.append(f"{where}: an exact declaration flips exactly one pair")
        for d in r.get("siteChanges", []):
            if not (isinstance(d, dict) and isinstance(d.get("id"), str) and isinstance(d.get("sites"), dict) and d["sites"]
                    and all(isinstance(f, str) and type(n) is int and n > 0 for f, n in d["sites"].items())):
                problems.append(f"{r.get('row')}: siteChanges {d}: name the id and the exact resulting sites {{file: count}}")
    return problems


def write_surface(snap: dict) -> None:
    SURFACE.write_bytes(gzip.compress(json.dumps(snap, sort_keys=True, separators=(",", ":")).encode(), mtime=0))


def load_surface() -> dict:
    return json.loads(gzip.decompress(SURFACE.read_bytes()))


def load_flips(path: Path = FLIPS) -> dict:
    return json.loads(path.read_text())


def _sites(ids) -> dict:
    """Accept `{id: {file: n}}` (counts) or `{id: [files]}` (sites without counts, read as count 1 each)."""
    return {i: (dict(v) if isinstance(v, dict) else {f: 1 for f in v}) for i, v in ids.items()}


def diff(baseline: dict, now: dict, flips: dict, ids_before: dict, ids_now: dict) -> dict:
    """Compare the current gate surface and refusal ids with the baseline under the declared flip list.

    Returns a dict of problem lists (all empty = clean):
      malformedFlipList    the flip list breaks `validate_flips` (bare `*`, a pattern without `expect`)
      undeclaredFlips      refuse -> accept that no row declares
      declaredNotHappened  a declared flip (or new source / id) that did not occur: the list must be exact
      wrongCount           a pattern declaration that flipped a different number of pairs than its `expect`
      acceptToRefuse       accept -> refuse, never allowed
      undeclaredTextChange a refusal's text changed and no row declares it (accepted rows' text is the repr of the result)
      newSources           a source with no baseline row that no row declares (corpus growth is declared too)
      removedSources       a baseline source that vanished
      removedEntryPoints   an entry point missing from (or new in) a source's row: the gate surface itself changed shape
      newIds / removedIds  an `R:` id appeared or disappeared undeclared
      siteChanges          an existing id is spelled in a different set of files or a different number of times
                           (a branch that emits an old id is a new refusal site) unless a row declares the exact resulting sites of that id in `siteChanges` ({id, sites: {file: count}})
    """
    rows = flips.get("rows", [])
    flip_decl = [(r["row"], f) for r in rows for f in r.get("flips", [])]
    text_decl = [(r["row"], f) for r in rows for f in r.get("textChanges", [])]
    new_decl = [(r["row"], p) for r in rows for p in r.get("newSources", [])]
    new_ids = {i for r in rows for i in r.get("newIds", [])}
    gone_ids = {i for r in rows for i in r.get("removedIds", [])}
    site_decl = {d["id"]: d["sites"] for r in rows for d in r.get("siteChanges", []) if isinstance(d, dict) and "id" in d and "sites" in d}
    out = {k: [] for k in ("malformedFlipList", "undeclaredFlips", "declaredNotHappened", "wrongCount", "acceptToRefuse",
                           "undeclaredTextChange", "newSources", "removedSources", "removedEntryPoints", "newIds", "removedIds",
                           "siteChanges")}
    out["malformedFlipList"] = validate_flips(flips)
    flip_hits = [0] * len(flip_decl)
    text_hits = [0] * len(text_decl)
    used_new = set()

    def hits(decls, name, ep):
        return [i for i, (_, f) in enumerate(decls) if _matches(f["source"], name) and _entry_matches(f.get("entry", "*"), ep)]

    for name, rows_now in now.items():
        if name not in baseline:
            hit = [i for i, (_, p) in enumerate(new_decl) if _matches(p, name)]
            used_new.update(hit)
            if not hit:
                out["newSources"].append(name)
            continue
        for ep in sorted(set(baseline[name]) - set(rows_now)):
            out["removedEntryPoints"].append(f"{name} :: {ep}")
        for ep, (ok_now, text_now) in rows_now.items():
            if ep not in baseline[name]:
                out["removedEntryPoints"].append(f"{name} :: {ep} (new entry point)")
                continue
            ok_then, text_then = baseline[name][ep]
            if ok_then == ok_now and text_then == text_now:
                continue
            if ok_then and not ok_now:
                out["acceptToRefuse"].append(f"{name} :: {ep}")
            elif not ok_then and ok_now:
                hit = hits(flip_decl, name, ep)
                for i in hit:
                    flip_hits[i] += 1
                if not hit:
                    out["undeclaredFlips"].append(f"{name} :: {ep}")
            else:                                         # same verdict, different text (or accepted result)
                hit = hits(text_decl, name, ep)
                for i in hit:
                    text_hits[i] += 1
                if not hit:
                    out["undeclaredTextChange"].append(f"{name} :: {ep}")
    out["removedSources"] = sorted(set(baseline) - set(now))
    for label, decl, counts in (("flip", flip_decl, flip_hits), ("textChange", text_decl, text_hits)):
        for (row, f), n in zip(decl, counts):
            if n == 0:
                out["declaredNotHappened"].append(f"{row}: {label} {f}")
            elif n != (f.get("expect", 1) if _is_pattern(f) else 1):
                out["wrongCount"].append(f"{row}: {label} {f} flipped {n} pair(s), expected {f.get('expect', 1)}")
    for i, (row, p) in enumerate(new_decl):
        if i not in used_new:
            out["declaredNotHappened"].append(f"{row}: newSources {p}")
    before, after = _sites(ids_before), _sites(ids_now)
    out["newIds"] = sorted(set(after) - set(before) - new_ids)
    out["removedIds"] = sorted(set(before) - set(after) - gone_ids)
    for i in sorted(set(before) & set(after)):
        if before[i] != after[i] and site_decl.get(i) != after[i]:
            moved = sorted(f for f in set(before[i]) | set(after[i]) if before[i].get(f) != after[i].get(f))
            out["siteChanges"].append(f"{i}: {moved}" + (" (differs from the declared sites)" if i in site_decl else ""))
    # an id one row introduced and a later row retired (`removedIds`) is declared gone, not missing
    out["declaredNotHappened"] += [f"newId {i} declared but not emitted" for i in sorted(new_ids - set(after) - gone_ids)]
    out["declaredNotHappened"] += [f"removedId {i} declared but still emitted" for i in sorted(gone_ids & set(after))]
    out["declaredNotHappened"] += [f"siteChange {i} declared but its sites did not change" for i in sorted(site_decl)
                                   if i in before and i in after and before[i] == after[i]]
    out["declaredNotHappened"] += [f"siteChange {i} declared for an id that is not emitted before and after (use newIds/removedIds)"
                                   for i in sorted(site_decl) if i not in before or i not in after]
    return out


def clean(report: dict) -> bool:
    return not any(report.values())


def extra_surfaces() -> tuple:
    """(baseline, current) gate surface of the FREED-SHAPE corpus (`freeing_corpus.py`, stage S2a: `extra|<ROW>/<case>|<Board>|<header>`
    sources), or ({}, {}) when that corpus has not been recorded. Same format as `surface()`, so a row's flips on those
    sources are declared in the same flip list."""
    import freeing_corpus as fc
    if not fc.SURFACE.exists():
        return {}, {}
    texts, _calls = fc.load_registry()
    return fc.load_surface()["surface"], surface({n: sgs.observe(src) for s in texts for n, src in fc.text_sources(s).items()})


# ---------------------------------------------------------------------------------------------------- 4. entry kind
def entry_kinds(corpus: Path | None = None) -> dict:
    import archive_policy as ap
    out = {"kindDefault": ap.KIND_DEFAULT, "axisBoard": ap.AXIS_BOARD, "axisBoards": ap.AXIS_BOARDS}
    # a legacy entry (no axis keys) and an empty one
    out["legacy"] = {"kind": ap.entry_kind({}), "boards": ap.entry_boards({"board": "pp"}), "route": ap.entry_route({})}
    if corpus is not None:
        index = json.loads((corpus / "leaderboard" / "policy-submissions.json").read_text())["policies"]
        out["entries"] = {e["policy_id"]: h(json.dumps([ap.entry_kind(e), ap.entry_boards(e), ap.entry_route(e)], sort_keys=True))
                          for e in index}
    return json.loads(json.dumps(out, default=list))


def compare_entry_kinds(base: dict, now: dict) -> list:
    """Problems when `entry_kind` and its axis tables are not what the baseline froze (empty = stable)."""
    problems = [f"{k} moved" for k in ("kindDefault", "axisBoard", "axisBoards", "legacy") if base.get(k) != now.get(k)]
    if "entries" in base and "entries" in now:
        problems += [f"entry {pid[:12]} reads differently" for pid in base["entries"] if base["entries"][pid] != now["entries"].get(pid)]
        problems += [f"entry {pid[:12]} is not in the index" for pid in base["entries"] if pid not in now["entries"]]
    return problems


# ---------------------------------------------------------------------------------------------------- 5. ledger probe
def compare_ledger(base: dict, now: dict) -> list:
    """Problems when the ledger facts or the probe differ from the baseline (empty = unchanged)."""
    problems = [f"{k}: {base['facts'][k]!r} -> {now['facts'][k]!r}" for k in base["facts"] if base["facts"][k] != now["facts"].get(k)]
    if "probe" in base and "probe" in now:
        problems += [f"probe {k}: {base['probe'][k]!r} -> {now['probe'][k]!r}" for k in base["probe"] if base["probe"][k] != now["probe"].get(k)]
    return problems



def ledger_facts() -> dict:
    from export_v2 import readout_overlay, readout_pins
    return {"currentPin": readout_overlay.VERIFIER_PIN, "currentRule": readout_overlay.rule_fingerprint(),
            "recordedPairs": sorted([pin, rule] for pin, rule in readout_pins.RECORDED_READOUT_PAIRS),
            "recordedSnapshot": readout_pins.RECORDED_SNAPSHOT, "ledgerSize": len(readout_pins.RECORDED_READOUT_EVIDENCE),
            "ledgerSha256": h("\n".join(sorted(readout_pins.RECORDED_READOUT_EVIDENCE)))}


def ledger_probe(corpus: Path) -> dict:
    """Over a snapshot of `submission-results`: every measured readout evidence object is either in the ledger or names the
    current pair (the `ledger_probe_all` question, as data)."""
    from export_v2 import readout_overlay, readout_pins
    from export_v2.canon import canonical_json
    rows, missing = [], []
    for v in sorted((corpus / "results" / "policy-submissions").glob("*/verification.json")):
        doc = json.loads(v.read_text())
        q = doc.get("localReadoutQualification")
        ev = q.get("evidence") if isinstance(q, dict) else None
        if not ev:
            continue
        digest = hashlib.sha256(canonical_json(ev).encode()).hexdigest()
        pair = (ev.get("verifierPin", ""), ev.get("ruleSha256", ""))
        rows.append((v.parent.name, pair, digest in readout_pins.RECORDED_READOUT_EVIDENCE))
        if digest not in readout_pins.RECORDED_READOUT_EVIDENCE and pair != (readout_overlay.VERIFIER_PIN, readout_overlay.rule_fingerprint()):
            missing.append(v.parent.name)
    pairs = {}
    for _, pair, ok in rows:
        pairs.setdefault(f"{pair[0][:7]}/{pair[1][:8]}", [0, 0])[0 if ok else 1] += 1
    return {"measuredEvidenceObjects": len(rows), "inLedger": sum(r[2] for r in rows), "pairs": pairs, "missing": sorted(missing)}


# ---------------------------------------------------------------------------------------------------- command line
def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("mode", choices=["record", "check"])
    ap.add_argument("--corpus", type=Path)
    a = ap.parse_args(argv)
    if a.mode == "record":
        import freeing_freeze
        freeing_freeze.require_base(RECORD_GUARD)
        DATA.mkdir(exist_ok=True)
        s = snapshot()
        sites = s["refusalSites"] = refusal_sites()
        write_surface(s)
        if not FLIPS.exists():
            FLIPS.write_text(json.dumps({"schema": "freeing.pre-free-flips/v1", "rows": []}, indent=1) + "\n")
        LEDGER.write_text(json.dumps({"facts": ledger_facts(), **({"probe": ledger_probe(a.corpus)} if a.corpus else {})}, indent=1, sort_keys=True) + "\n")
        ENTRY_KINDS.write_text(json.dumps(entry_kinds(a.corpus), indent=1, sort_keys=True) + "\n")
        print(f"recorded {s['sources']} sources, {len(sites)} refusal ids in {len({f for v in sites.values() for f in v})} files")
        return 0
    base = load_surface()
    base_rows, now_rows = dict(base["surface"]), surface()
    extra_base, extra_now = extra_surfaces()
    base_rows.update(extra_base)
    now_rows.update(extra_now)
    report = diff(base_rows, now_rows, load_flips(), base["refusalSites"], refusal_sites())
    problems = []
    for k, v in report.items():
        for item in v:
            print(k, item)
    kinds = json.loads(ENTRY_KINDS.read_text())
    problems += [f"entryKind: {p}" for p in compare_entry_kinds(kinds, entry_kinds(a.corpus if a.corpus and "entries" in kinds else None))]
    ledger = json.loads(LEDGER.read_text())
    now_ledger = {"facts": ledger_facts()}
    if a.corpus and "probe" in ledger:
        now_ledger["probe"] = ledger_probe(a.corpus)
    problems += [f"readoutLedger: {p}" for p in compare_ledger(ledger, now_ledger)]
    for item in problems:
        print(item)
    ok = clean(report) and not problems
    print("PRE_FREE:", "clean" if ok else "FLIPS NOT ON THE LIST OR A FROZEN FACT MOVED",
          "(entry kinds and the ledger probe over a corpus need --corpus)" if not a.corpus else "")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
