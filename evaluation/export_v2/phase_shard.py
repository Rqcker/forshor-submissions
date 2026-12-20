"""Shard the per-round enumeration of the catalytic Steps 1 and 5 across runners, and merge it exactly.

A per-round step costs calls x leaves leaf-rounds (4,095 rounds; the template's policy has 5,625 leaves per call). The
rounds are independent: a shard computes an index range with exactly the code pricing uses, and the shards' counts and
Merkle roots concatenate into the step's cache entry (`phase_cache`), which pricing then reads instead of enumerating. The
price and the published bytes are the same however many shards there are.

    python -m export_v2.phase_shard plan DOCUMENT.json                     # the matrix: [{"step", "index", "count"}]
    python -m export_v2.phase_shard compute DOCUMENT.json --step S --index I --count C --out SHARD.npz
    python -m export_v2.phase_shard merge DOCUMENT.json --step S SHARD.npz ...   # writes the cache entry

DOCUMENT.json is the compiled measured export (`--balanced --readout submitted`), or a verification receipt carrying it
as `printed`; a tree's printed document is read through its PhaseProduct provider (a step that declares `max_leaf_bits`
is planned on the whole step's census, and its per-shape census is enumerated in the pricing job). A document whose design catalyses neither Step 1 nor Step 5 plans no shard, and so does one that cannot
be read: `plan` never fails, because sharding only accelerates pricing (publication validates and refuses on its own, and
enumerates in-job whatever the shards do not supply). Run from `evaluation/` in the engine's environment; the cache
directory is `$FORSHOR_PHASE_CACHE`.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import engine, leaf_census, phase_cache, phase_overlay, pp_provider

#: Leaf-rounds one shard is sized for: measured ~10-13 microseconds per leaf-round on a 2-vCPU hosted runner, so 4e7
#: keeps a shard near 4 minutes on production's 4 vCPU (6e7 would take about 4.7-6.3 minutes there). The first,
#: local estimate was about 2 microseconds per leaf-round on 4 cores (the template's 23 million leaf-rounds in 47 s).
SHARD_LEAF_ROUNDS = 40_000_000
#: The largest matrix a step may ask for (24 shards of 4e7: 9.6e8 leaf-rounds per step); a step beyond it is refused by
#: name (`plan`). Only Steps 1 and 5 are sharded, so a run asks for at most 48 shard jobs.
MAX_SHARDS = 24


class ShardError(ValueError):
    """A shard plan, computation or merge that cannot be done as asked; it is reported, never priced around."""


def _need(condition, message):
    if not condition:
        raise ShardError(message)


def _policy_and_steps(document):
    from intake_v2 import COMPARATOR_KEY, fallback_rotations, policy_from_document, without_primitive
    from . import full_run_design, readout_qft_overlay

    eng = engine.load()
    if isinstance(document, dict) and document.get("schema") == "forshor.tree-policy-submission/v1":
        policy = pp_provider.TreeProvider(document["raw"])      # a tree's print: its calls, read through the provider
    else:
        policy = policy_from_document(eng, document).with_widths("exact")
    # The design publication prices: the full-board selector set aside and the rotation methods split off first.
    bare = without_primitive(document)
    bare = fallback_rotations(bare, hybrid=isinstance(bare, dict) and COMPARATOR_KEY in bare)[0]
    design = readout_qft_overlay.design_of_measured(full_run_design.selection_of(bare)) or {}
    steps = [s for s in leaf_census.PER_ROUND if s in phase_overlay.parse_phase(design)]
    return eng, policy, steps


def _coherent(eng, policy):
    if isinstance(policy, pp_provider.PhaseProduct):
        return policy.coherent(1e-2)
    return eng.fullalg.price_full(policy, 2048, 1e-2, detail=True)


def shard_count(calls, leaves):
    """How many shards a step of `calls` rounds and `leaves` leaves per call is split into."""
    n = -(-calls * leaves // SHARD_LEAF_ROUNDS)
    _need(n <= MAX_SHARDS, f"exact enumeration exceeds the intake envelope: calls x leaves = {calls} x {leaves} = "
                           f"{calls * leaves} leaf-rounds, beyond {MAX_SHARDS} shards of {SHARD_LEAF_ROUNDS}")
    return max(1, n)


def shard_range(calls, index, count):
    """The rounds [lo, hi) of shard `index` of `count`: contiguous, as equal as possible, covering [0, calls)."""
    _need(0 <= index < count, f"shard {index} of {count}")
    return index * calls // count, (index + 1) * calls // count


def plan(document):
    """The shard matrix of a document: one entry per shard of each catalysed per-round step."""
    eng, policy, steps = _policy_and_steps(document)
    if not steps:
        return []
    coherent = _coherent(eng, policy)
    out = []
    for step in steps:
        c = leaf_census.leaf_census(policy, coherent, step)
        n = shard_count(c.calls, c.leaves_per_call)
        out += [{"step": step, "index": i, "count": n} for i in range(n)]
    return out


def _step(document, step):
    eng, policy, steps = _policy_and_steps(document)
    _need(step in steps, f"the document does not catalyse {step!r}")
    coherent = _coherent(eng, policy)
    c = leaf_census.leaf_census(policy, coherent, step)
    grid = phase_overlay.step_grid(c)
    from .canon import policy_digest

    k = phase_cache.key(policy_digest(policy.to_json()), step, grid, c.calls, c.leaves_per_call)
    return policy, c, grid, k


def compute(document, step, index, count, n_workers=None):
    """Shard `index` of `count` of `step`: an entry holding its rounds' counts and roots, starting at round `lo`."""
    policy, c, grid, k = _step(document, step)
    lo, hi = shard_range(c.calls, index, count)
    counts, roots = phase_overlay.enumerate_step(policy, c, step, grid, n_workers, rounds=(lo, hi))
    return phase_cache.encode(k, counts, roots, lo=lo)


def merge(document, step, shards):
    """Concatenate shards into the step's cache entry, after checking each was computed for this document, this step,
    this code and grid (its key), and that together they cover every round exactly once."""
    _policy, c, grid, k = _step(document, step)
    parts = sorted((phase_cache.decode(raw) for raw in shards), key=lambda e: e["lo"])
    _need(parts, f"{step}: no shards to merge")
    at, counts, roots = 0, [], []
    for e in parts:
        _need(e["key"] == k, f"{step}: a shard was computed for another document, step, grid or code")
        _need(e["lo"] == at, f"{step}: the shards do not cover the rounds contiguously (gap or overlap at round {at})")
        _need(e["counts"].shape[1:] == (len(grid), 2) and len(e["roots"]) == e["counts"].shape[0],
              f"{step}: a shard has the wrong shape")
        counts += [[(int(a), int(nu)) for a, nu in row] for row in e["counts"]]
        roots += e["roots"]
        at += len(e["roots"])
    _need(at == c.calls, f"{step}: the shards cover {at} of {c.calls} rounds")
    path = phase_cache.store(k, counts, roots)
    _need(path is not None, "the phase cache is disabled (FORSHOR_PHASE_CACHE=off): nowhere to merge into")
    return path


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="export_v2.phase_shard")
    sub = ap.add_subparsers(dest="command", required=True)
    p = sub.add_parser("plan")
    p.add_argument("document", type=Path)
    c = sub.add_parser("compute")
    c.add_argument("document", type=Path)
    c.add_argument("--step", required=True, choices=leaf_census.PER_ROUND)
    c.add_argument("--index", type=int, required=True)
    c.add_argument("--count", type=int, required=True)
    c.add_argument("--out", type=Path, required=True)
    m = sub.add_parser("merge")
    m.add_argument("document", type=Path)
    m.add_argument("--step", required=True, choices=leaf_census.PER_ROUND)
    m.add_argument("shards", type=Path, nargs="+")
    a = ap.parse_args(argv)
    if a.command == "plan" and not a.document.is_file():
        print(f"phase_shard: no shards: {a.document} not present (non-policy or windowed run)", file=sys.stderr)
        print("[]")
        return 0
    try:
        raw = json.loads(a.document.read_text())
        document = raw["printed"] if isinstance(raw, dict) and isinstance(raw.get("printed"), dict) else raw
    except (OSError, ValueError) as error:
        if a.command == "plan":
            print(f"phase_shard: no shards: {error}", file=sys.stderr)
            print("[]")
            return 0
        print(f"phase_shard: {error}", file=sys.stderr)
        return 2
    if a.command == "plan":
        try:
            print(json.dumps(plan(document)))
        except Exception as error:   # noqa: BLE001 - planning is an optimisation; publication decides
            print(f"phase_shard: no shards: {type(error).__name__}: {error}", file=sys.stderr)
            print("[]")
        return 0
    try:
        if a.command == "compute":
            a.out.write_bytes(compute(document, a.step, a.index, a.count))
        else:
            print(merge(document, a.step, [f.read_bytes() for f in a.shards]))
    except (ShardError, ValueError) as error:
        print(f"phase_shard: {error}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
