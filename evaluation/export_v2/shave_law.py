"""The ancilla-free (bit-shaved) PhaseProduct's exact gate law: primitive counts from widths, rows and modes alone.

Standard library only (no engine import), so the source gate, the archive and the hosted maintenance job may import it.

WHAT IT COUNTS. One signed (or unsigned) phase product exp(i a val(x) val(z)) on operand registers only, lowered per point
from a band policy's points (never from its `ops`), with:

  * internal borrowed carry: every in-place add borrows the top bit of its own destination limb (need 0);
  * signed children (`SignedPhaseProd` plus compensation taps, the "S" convention), so `Gate` is unchanged;
  * controlled taps as `CCPhase` (`cmode = "ccp"`), or the CNOT reduction (`cmode = "cnot"`);
  * U-4 tap merging (`merge`, OFF in ForShor's lowering and so in `SHIPPED`): x-side static taps merged per static bit at
    node level, one control flush per node;
  * a CPhase-grid leaf; a child that is not narrower than its node is the leaf (`AF.opPlan`'s fallback).

The PhaseTripleProduct (`ptp`, A §9.1-9.2, `PTP.AF.lower`): per point the x, y and z departures, each overflow bit carrying a
controlled AF phase product of the other two operands (the slices), then the child on the three residues; the leaf is the
Toffoli-free CNOT-conjugated grid (A §2.1).

Per point with row r and destination d (an entry with |r_d| = 1, the row normalised to r_d = +1 by classical sign tracking),
every other entry is written in NAF and each term is one in-place Cuccaro add of a_t bits, departure 2a Toffoli + 4a CNOT and
return 2(a-1) Toffoli + 4(a-1)+2 CNOT, so TOF 4a-2 and CNOT 8a-2 per term; the overflow bits each carry one tap block against
the partner side.

The counts are TOF, CNOT, CP (two-qubit phase), CCP (controlled two-qubit phase), LIN (the linear phase terms a
phase-polynomial (merged) leaf and tap block carry: per tap block 1 + its partner count, per controlled leaf 1) and NL (leaf
calls). This module is a line-for-line port of the campaign's oracle law (`build_scope/oracle/costlaw.py`, lane A, which equals
the emitted gates on every oracle case) with the merged currency's LIN rule of `build_scope/tables/afcost.py` (U-4 on: one
group per node). The cross-check `build_scope/m6/law_crosscheck.py` holds the two equal on a grid of policies and shapes.

The law is a formula evaluated in Python. It is not proved in Lean; the IR agreement against the AF lowering ForShor prints
(`shave_ir`, when the Lean lowerer lands) is the second engine.
"""
from __future__ import annotations

from collections import Counter
from functools import lru_cache
from hashlib import sha256
import json
from typing import Iterable, List, Optional, Sequence, Tuple

KEYS = ("TOF", "CNOT", "CP", "CCP", "LIN", "NL")
INT, FRAC = "int", "frac"

#: A point: ("int", z) or ("frac", m) (frac 0 is the point at infinity, frac m is 1/m).
Point = Tuple[str, int]
#: A band: (threshold, k, points).
Band = Tuple[int, int, Tuple[Point, ...]]


class Cfg(tuple):
    """The lowering's options: child convention, controlled-tap mode, borrow, U-4 merging. Hashable."""

    def __new__(cls, child: str = "S", cmode: str = "ccp", borrow: str = "internal", merge: bool = False):
        if child not in ("U", "S") or cmode not in ("ccp", "cnot") or borrow not in ("internal", "external"):
            raise ValueError(f"unknown AF configuration {(child, cmode, borrow, merge)!r}")
        return super().__new__(cls, (child, cmode, borrow, bool(merge)))

    child = property(lambda self: self[0])
    cmode = property(lambda self: self[1])
    borrow = property(lambda self: self[2])
    merge = property(lambda self: self[3])


#: The construction ForShor lowers (`PhaseProductLowerer.ofPolicyShaved`, `AF.nodeOps` = `AF.NodeCfg` default): S children,
#: CCPhase controlled taps, internal borrow, U-4 OFF. Its census is `AF.Rec.census` / `cCensus` (`AF/Census.lean`), which the
#: printed `shave_ir` is checked against (`shave_ir.py`); a row is priced on exactly this circuit.
SHIPPED = Cfg("S", "ccp", "internal", False)
#: The U-4 merged construction (A §9.4; `AF.nodeOpsWith {merge := true}`): priced only on request, never by a submission row
#: until ForShor lowers it (`AF.nodeOpsMerged` and its equivalence proof).
U4 = Cfg("S", "ccp", "internal", True)


def _c0() -> Counter:
    return Counter({k: 0 for k in KEYS})


# ---------------------------------------------------------------------------------------------- points and rows

def parse_point(text: str) -> Point:
    """A point as the policy JSON spells it (`"0"`, `"-2"`, `"inf"`, `"1/2"`, `"-1/4"`)."""
    s = str(text).strip()
    if s == "inf":
        return (FRAC, 0)
    if "/" in s:
        num, den = s.split("/")
        num, den = int(num), int(den)
        if abs(num) != 1 or den == 0:
            raise ValueError(f"a fractional point is 1/m or -1/m, not {text!r}")
        return (FRAC, num * den)
    return (INT, int(s))


def row(pt: Point, k: int) -> Tuple[int, ...]:
    """ForShor `expectedRow`: int z -> [z^j]_j ; frac m -> [m^(k-1-j)]_j (frac 0 = infinity)."""
    kind, v = pt
    if kind == INT:
        return tuple(v ** j for j in range(k))
    return tuple(v ** (k - 1 - j) for j in range(k))


def naf(v: int) -> List[Tuple[int, int]]:
    """Non-adjacent form: v = sum s 2^h, s in {+1, -1}; [(h, s)] ascending."""
    out, h = [], 0
    if v == 0:
        raise ValueError("naf(0)")
    while v:
        if v & 1:
            s = 2 - (v % 4)
            out.append((h, s))
            v -= s
        v >>= 1
        h += 1
    return out


def canonical_program(k: int, pts: Sequence[Point]) -> List[list]:
    """A C3/C4-valid program for a point list, in the policy JSON's spelling (lane A's `tables/admissible.canonical_ops`):
    per point, its row computed into the +-1 destination register (int z -> register 0, frac m -> register k-1) by one
    addScaled per NAF term of every other entry, the phase product, then the adds undone in reverse. The AF circuit is a
    function of the points alone and never reads a program: this one only gives the engine's table type its `operations`
    when a `.shave` document prints the bands' points (`bands: [{threshold, k, point_order}]`) and no program."""
    ops: List[list] = []
    for pt in pts:
        r = row(pt, k)
        d = 0 if pt[0] == INT else k - 1
        if r[d] != 1:
            raise ValueError(f"point {pt!r} has no +1 destination entry")
        terms = []
        for j in range(k):
            if j == d or r[j] == 0:
                continue
            sg = 1 if r[j] > 0 else -1
            for h, sv in naf(abs(r[j])):
                terms.append([d, j, sg * sv, h])
        ops += [["addScaled", d, j, sgn, h] for d, j, sgn, h in terms] + [["phaseProduct", d]]
        ops += [["addScaled", d, j, -sgn, h] for d, j, sgn, h in reversed(terms)]
    return ops


def shaveable_table(k: int, pts: Sequence[Point]) -> Optional[str]:
    """Why a table is not lowered shaved by this law, or None. Every row needs a +-1 entry (the destination of its
    per-point program); ForShor's `int | frac` points always have one (BUILD_SCOPE §3.6, A3), so this refuses only a
    malformed table. The kernel's `AF.Shaveable` (M3) is the deciding check once it ships."""
    if not 2 <= k or len(pts) != 2 * k - 1:
        return f"a PhaseProduct table of arity {k} has {2 * k - 1} points, not {len(pts)}"
    for pt in pts:
        r = row(pt, k)
        if not any(abs(v) == 1 for v in r if v):
            return f"point {pt!r} has no +-1 row entry to lower into"
    return None


# ---------------------------------------------------------------------------------------------- the policy

def bands_of(policy_json: dict) -> Tuple[Band, ...]:
    """The bands of a PhaseProduct policy JSON (`Policy.to_json()`: `bands[].threshold`, `k`, `point_order`), widest first."""
    if policy_json.get("mode") != "PhaseProduct":
        raise ValueError("the ancilla-free lowering is a PhaseProduct lowering")
    out = []
    for b in policy_json["bands"]:
        pts = tuple(parse_point(p) for p in (b.get("point_order") or b.get("pointOrder")))
        out.append((int(b["threshold"]), int(b["k"]), pts))
    return tuple(sorted(out, key=lambda b: -b[0]))


def canonical_digest(bands: Iterable[Band]) -> str:
    """sha256 of the canonical point program [(threshold, k, points)...] widest first (C §4.1): the AF circuit is a
    function of these alone, so two policies whose `ops` differ but whose points agree share it."""
    rows = [[int(th), int(k), [[kind, int(v)] for kind, v in pts]] for th, k, pts in sorted(bands, key=lambda b: -b[0])]
    return sha256(json.dumps(rows, separators=(",", ":"), sort_keys=True).encode()).hexdigest()


def choose(bands: Tuple[Band, ...], wx: int, wz: int):
    """ForShor `choose`: the first band (widest first) whose threshold is <= max(wx, wz); None below every band."""
    n = max(wx, wz)
    for th, k, pts in bands:
        if th <= n:
            return k, pts
    return None


# ---------------------------------------------------------------------------------------------- the law

def taps(nblocks: int, P: int, ctrl: bool, cmode: str) -> Counter:
    """`nblocks` tap blocks against the same `P` partner wires, then one flush."""
    c = _c0()
    if nblocks == 0 or P == 0:
        return c
    if not ctrl:
        c["CP"] += nblocks * P
    elif cmode == "ccp":
        c["CCP"] += nblocks * P
    else:
        c["CP"] += 2 * nblocks * P + P
        c["CNOT"] += 2 * nblocks
    c["LIN"] += nblocks + P
    return c


def plan(r, flags):
    supp = [j for j, v in enumerate(r) if v]
    cand = [j for j in supp if abs(r[j]) == 1]
    uns = [j for j in cand if not flags[j]]
    d = min(uns) if uns else min(cand)
    rn = [r[d] * v for v in r]
    terms = sorted((j, h, s if rn[j] > 0 else -s) for j in supp if j != d for h, s in naf(abs(rn[j])))
    return d, terms


def side(wl, fl, d, terms, borrow, want_static=False):
    """(md, overflow bits, adder cost[, static bit identities, adders])."""
    wd = wl[d]
    md = wd - 1 if borrow == "internal" else wd
    stat = {(d, wd - 1) if borrow == "internal" else ("g",)}
    if borrow == "external" and fl[d]:
        stat.add((d, wd - 1))
    nadd, cost = 0, _c0()
    for (j, h, s) in terms:
        a = max(0, min(md - h, wl[j]))
        stat |= {(j, i) for i in range(a, wl[j])}
        if a >= 1:
            if fl[j] and a == wl[j]:
                stat.add((j, wl[j] - 1))
            nadd += 1
            cost["TOF"] += 4 * a - 2
            cost["CNOT"] += 8 * a - 2
    if want_static:
        return md, len(stat) + nadd, cost, stat, nadd
    return md, len(stat) + nadd, cost


def split(w, s, k, W):
    return [W] * (k - 1) + [w - (k - 1) * W], [False] * (k - 1) + [s]


def leaf(wx, wz, ctrl, cmode) -> Counter:
    c = taps(wx, wz, ctrl, cmode) if wx and wz else _c0()
    if wx and wz:
        if ctrl:
            c["LIN"] += 1
        c["NL"] += 1
    return c


def width_of(spec):
    return spec[1] if spec[0] == "reg" else sum(spec[2][j] for j, v in enumerate(spec[1]) if v)


def norm(spec):
    if spec[0] == "row":
        _, r, wl, fl = spec
        supp = [j for j, v in enumerate(r) if v]
        if len(supp) == 1:
            return ("reg", wl[supp[0]], fl[supp[0]])
    return spec


def _lin(nblocks, P):
    return nblocks + P if (nblocks and P) else 0


@lru_cache(maxsize=1 << 16)
def _pp(wx, wz, sx, sz, bands, cfg, ctrl) -> Tuple[Tuple[str, int], ...]:
    return tuple(sorted(_pp_raw(wx, wz, sx, sz, bands, cfg, ctrl).items()))


@lru_cache(maxsize=1 << 16)
def _call_child(wx, wz, sx, sz, bands, cfg, ctrl, bound) -> Tuple[Tuple[str, int], ...]:
    return tuple(sorted(_call_child_raw(wx, wz, sx, sz, bands, cfg, ctrl, bound).items()))


def pp(wx, wz, sx, sz, bands, cfg, ctrl) -> Counter:
    """One phase product node (or leaf) on (wx, wz) with operand signedness (sx, sz)."""
    return Counter(dict(_pp(int(wx), int(wz), bool(sx), bool(sz), bands, cfg, bool(ctrl))))


def call_child(wx, wz, sx, sz, bands, cfg, ctrl, bound=None) -> Counter:
    """A child call: in the S convention, its compensation taps (unsigned operands) and the signed product. `bound` is the
    calling node's width (`AF.Rec.callChildCost`, `AF.opPlan`'s fallback): a child that is not narrower than it is the leaf.
    None (a root call, a PTP slice's child) never falls back."""
    return Counter(dict(_call_child(int(wx), int(wz), bool(sx), bool(sz), bands, cfg, bool(ctrl),
                                    None if bound is None else int(bound))))


def _call_child_raw(wx, wz, sx, sz, bands, cfg, ctrl, bound=None):
    if wx == 0 or wz == 0:
        return _c0()
    if cfg.child == "U":
        return pp(wx, wz, sx, sz, bands, cfg, ctrl)
    c = _c0()
    if not sx and not sz:   # two blocks in one Taps instance, one flush over distinct partners
        if not ctrl or cfg.cmode == "ccp":
            c += taps(1, wz - 1, ctrl, cfg.cmode) + taps(1, wx - 1, ctrl, cfg.cmode)
        else:
            nb = (wz - 1 > 0) + (wx - 1 > 0)
            c["CP"] += 2 * (wz - 1) + 2 * (wx - 1) + (wz - 1) + (wx - 1)
            c["CNOT"] += 2 * nb
    elif not sx:
        c += taps(1, wz, ctrl, cfg.cmode)
    elif not sz:
        c += taps(1, wx, ctrl, cfg.cmode)
    if bound is not None and max(wx, wz) >= bound:
        return c + leaf(wx, wz, ctrl, cfg.cmode)
    return c + pp(wx, wz, True, True, bands, cfg, ctrl)


# ---------------------------------------------------------------------------------------------- trees (`AF.treeSignedPlanOf`)
#
# A tree submission's AF lowering (`PhaseProductLowerer.ofTreeShaved P t`, ForShor `AF/Tree.lean`; the printed
# `forshor.shave-tree/v1` document's `shave_tree_<path>` templates): a `node band arity children` whose band's table fits
# (`arity = 2k - 1`, `1 <= min(wx / k, wz / k)`) runs its band's AF body with the child of point l lowered by subtree l; a
# `bands` subtree is the policy's own dispatcher; a `leaf`, or a node that does not fit, is the naive leaf. The law takes a
# TREE CONTEXT in place of the bands: `("tree", bands, node)`, hashable, with `bands` in the policy's order (widest first).

TREE = "tree"


def freeze_tree(node):
    """A parsed tree (`tree_route.mirror.parse_tree`: "leaf" | "bands" | ("node", band, [children])) as nested tuples."""
    if node in ("leaf", "bands"):
        return node
    _tag, band, kids = node
    return ("node", int(band), tuple(freeze_tree(k) for k in kids))


def tree_context(bands: Tuple[Band, ...], node) -> tuple:
    return (TREE, tuple(bands), freeze_tree(node))


def node_plan(bands, wx: int, wz: int):
    """(k, points, the child context of each point) of the node a call on (wx, wz) runs, or None at a leaf: by width for a
    band policy (`choose`), by the tree for a tree context."""
    if bands and bands[0] == TREE:
        _t, pb, node = bands
        if node == "bands":
            return node_plan(pb, wx, wz)
        if node == "leaf" or not 0 <= node[1] < len(pb):
            return None
        _th, k, pts = pb[node[1]]
        if len(node[2]) != 2 * k - 1 or min(wx // k, wz // k) < 1:
            return None
        return k, pts, tuple((TREE, pb, kid) for kid in node[2])
    T = choose(bands, wx, wz)
    if not T or min(wx // T[0], wz // T[0]) < 1:
        return None
    return T[0], T[1], (bands,) * len(T[1])


def _pp_raw(wx, wz, sx, sz, bands, cfg, ctrl):
    if wx == 0 or wz == 0:
        return _c0()
    plan_ = node_plan(bands, wx, wz)
    if plan_ is None:
        return leaf(wx, wz, ctrl, cfg.cmode)
    k, pts, kids = plan_
    W = min(wx // k, wz // k)
    xl, fx = split(wx, sx, k, W)
    zl, fz = split(wz, sz, k, W)
    c = _c0()
    merge = cfg.merge
    if merge:   # U-4a: one block per distinct static x bit, partners = union of the z bits of the points using it
        blocks, zall = {}, set()
        for pt in pts:
            r = row(pt, k)
            supp = [j for j, v in enumerate(r) if v]
            if len(supp) < 2:
                continue
            d, terms = plan(r, fx)
            st = side(xl, fx, d, terms, cfg.borrow, True)[3]
            P = {(j, q) for j in supp for q in range(zl[j])}
            zall |= P
            for b in st:
                blocks.setdefault(b, set()).update(P)
        ntaps = sum(len(v) for v in blocks.values())
        if not ctrl:
            c["CP"] += ntaps
        elif cfg.cmode == "ccp":
            c["CCP"] += ntaps
        else:   # U-4b: a single control flush over every original z bit touched at this node
            c["CP"] += 2 * ntaps + len(zall)
            c["CNOT"] += 2 * len(blocks)
        c["LIN"] += _lin(len(blocks), len(zall))
    for pt, kid in zip(pts, kids):
        r = row(pt, k)
        c += eval_pp(("row", r, xl, fx), ("row", r, zl, fz), kid, cfg, ctrl, merge, bound=max(wx, wz))
    return c


def eval_pp(xs, zs, bands, cfg, ctrl, ctx=False, bound=None) -> Counter:
    xs, zs = norm(xs), norm(zs)
    c = _c0()
    if xs[0] == "row":
        _, r, wl, fl = xs
        d, terms = plan(r, fl)
        md, nb, ac, st, nadd = side(wl, fl, d, terms, cfg.borrow, True)
        if not ctx:
            c += ac + taps(nb, width_of(zs), ctrl, cfg.cmode)
        else:   # U-4: static x taps emitted at node level; carry blocks only, control flush at node level
            c += ac
            P = width_of(zs)
            if not ctrl:
                c["CP"] += nadd * P
            elif cfg.cmode == "ccp":
                c["CCP"] += nadd * P
            else:
                c["CP"] += 2 * nadd * P
                c["CNOT"] += 2 * nadd if P else 0
            c["LIN"] += nadd if (nadd and P) else 0
        xs = ("reg", md, False)
    if zs[0] == "row":
        _, r, wl, fl = zs
        d, terms = plan(r, fl)
        md, nb, ac = side(wl, fl, d, terms, cfg.borrow)
        c += ac + taps(nb, xs[1], ctrl, cfg.cmode)
        zs = ("reg", md, False)
    return c + call_child(xs[1], zs[1], xs[2], zs[2], bands, cfg, ctrl, bound)


def children(wx, wz, sx, sz, bands, cfg) -> Optional[Tuple[int, Tuple, List[Tuple[int, int, bool, bool]]]]:
    """(k, points, the child calls (wx', wz', sx', sz') one per point) of the node on (wx, wz), or None at a leaf. The widths
    follow `eval_pp` exactly: a single-entry row is the limb pair itself; any other row's residues lose the borrowed bit."""
    if wx == 0 or wz == 0:
        return None
    plan_ = node_plan(bands, wx, wz)
    if plan_ is None:
        return None
    k, pts, _kids = plan_
    W = min(wx // k, wz // k)
    xl, fx = split(wx, sx, k, W)
    zl, fz = split(wz, sz, k, W)
    out = []
    for pt in pts:
        r = row(pt, k)
        sides = []
        for wl, fl in ((xl, fx), (zl, fz)):
            spec = norm(("row", r, wl, fl))
            if spec[0] == "row":
                d, terms = plan(r, fl)
                sides.append((side(wl, fl, d, terms, cfg.borrow)[0], False))
            else:
                sides.append((spec[1], spec[2]))
        out.append((sides[0][0], sides[1][0], sides[0][1], sides[1][1]))
    return k, pts, out


# ---------------------------------------------------------------------------------------------- the PhaseTripleProduct


def ptp_leaf(wx, wy, wz) -> Counter:
    """`PTP.AF.leaf` (A §2.1): Toffoli-free, ancilla-free; `wx wy wz + wx wz + wy wz` CPhase and `2 wx wy` CNOT."""
    c = _c0()
    c["CP"] += wx * wy * wz + wx * wz + wy * wz
    c["CNOT"] += 2 * wx * wy
    c["NL"] += 1
    return c


@lru_cache(maxsize=1 << 16)
def _ptp(wx, wy, wz, fx, fy, fz, tbands, pbands, cfg) -> Tuple[Tuple[str, int], ...]:
    return tuple(sorted(_ptp_raw(wx, wy, wz, fx, fy, fz, tbands, pbands, cfg).items()))


def ptp(wx, wy, wz, fx, fy, fz, tbands, pbands, cfg) -> Counter:
    """One ancilla-free PhaseTripleProduct node (`PTP.AF.lowerFuel`, A §9.1-9.2): the PTP ladder `tbands` chooses at the widest
    operand, the slices are controlled AF phase products lowered by the PhaseProduct policy `pbands` (`opLow L`), PTP children
    carry sign flags (the U convention)."""
    return Counter(dict(_ptp(int(wx), int(wy), int(wz), bool(fx), bool(fy), bool(fz), tbands, pbands, cfg)))


def _choose3(tbands, n):
    for th, k, pts in tbands:
        if th <= n:
            return k, pts
    return None


def _ptp_raw(wx, wy, wz, fx, fy, fz, tbands, pbands, cfg):
    if 0 in (wx, wy, wz):
        return _c0()
    T = _choose3(tbands, max(wx, wy, wz))
    W = min(wx // T[0], wy // T[0], wz // T[0]) if T else 0
    if not T or W < 1:
        return ptp_leaf(wx, wy, wz)
    k, pts = T
    xl, gx = split(wx, fx, k, W)
    yl, gy = split(wy, fy, k, W)
    zl, gz = split(wz, fz, k, W)
    c = _c0()
    for pt in pts:
        r = row(pt, k)
        supp = [j for j, v in enumerate(r) if v]
        if len(supp) == 1:
            j = supp[0]
            c += ptp(xl[j], yl[j], zl[j], gx[j], gy[j], gz[j], tbands, pbands, cfg)
            continue
        dx, tx = plan(r, gx)
        mdx, nbx, acx = side(xl, gx, dx, tx, cfg.borrow)
        dy, ty = plan(r, gy)
        mdy, nby, acy = side(yl, gy, dy, ty, cfg.borrow)
        dz, tz = plan(r, gz)
        mdz, nbz, acz = side(zl, gz, dz, tz, cfg.borrow)
        c += acx + acy + acz
        for n, part in ((nbx, eval_pp(("row", r, yl, gy), ("row", r, zl, gz), pbands, cfg, True)),
                        (nby, eval_pp(("reg", mdx, False), ("row", r, zl, gz), pbands, cfg, True)),
                        (nbz, call_child(mdx, mdy, False, False, pbands, cfg, True))):
            for key, v in part.items():
                c[key] += n * v
        c += ptp(mdx, mdy, mdz, False, False, False, tbands, pbands, cfg)
    return c


def ptp_children(wx, wy, wz, fx, fy, fz, tbands, cfg=SHIPPED):
    """(k, the child triple products (wx', wy', wz', fx', fy', fz') one per point) of the PTP node on (wx, wy, wz), or None at a
    leaf: a single-entry row is the limb triple itself, any other row's residues lose the borrowed bit (`_ptp_raw`)."""
    if 0 in (wx, wy, wz):
        return None
    T = _choose3(tbands, max(wx, wy, wz))
    W = min(wx // T[0], wy // T[0], wz // T[0]) if T else 0
    if not T or W < 1:
        return None
    k, pts = T
    xl, gx = split(wx, fx, k, W)
    yl, gy = split(wy, fy, k, W)
    zl, gz = split(wz, fz, k, W)
    out = []
    for pt in pts:
        r = row(pt, k)
        supp = [j for j, v in enumerate(r) if v]
        if len(supp) == 1:
            j = supp[0]
            out.append((xl[j], yl[j], zl[j], gx[j], gy[j], gz[j]))
            continue
        mds = [side(wl, fl, *plan(r, fl), cfg.borrow)[0] for wl, fl in ((xl, gx), (yl, gy), (zl, gz))]
        out.append((*mds, False, False, False))
    return k, pts, out


def ptp_bands_of(policy_json: dict) -> Tuple[Band, ...]:
    """The bands of a PhaseTripleProduct policy JSON, widest first (3k - 2 points per table)."""
    if policy_json.get("mode") != "PhaseTripleProduct":
        raise ValueError("not a PhaseTripleProduct policy")
    out = []
    for b in policy_json["bands"]:
        pts = tuple(parse_point(p) for p in (b.get("point_order") or b.get("pointOrder")))
        out.append((int(b["threshold"]), int(b["k"]), pts))
    return tuple(sorted(out, key=lambda b: -b[0]))


def ptp_shaveable_table(k: int, pts: Sequence[Point]) -> Optional[str]:
    if not 2 <= k or len(pts) != 3 * k - 2:
        return f"a PhaseTripleProduct table of arity {k} has {3 * k - 2} points, not {len(pts)}"
    for pt in pts:
        if not any(abs(v) == 1 for v in row(pt, k) if v):
            return f"point {pt!r} has no +-1 row entry to lower into"
    return None


# ---------------------------------------------------------------------------------------------- Lean's resources

def resources(c) -> dict:
    """`GateResources` (`h, x, cnot, toffoli, rz`) of primitive counts, as ForShor counts its LowGates (`AF.Rec.tapCost`: a
    CPhase is 2 CNOT + 3 rz, a CCPhase 2 CNOT + 2 Toffoli + 5 rz; `ir_v1` expands both the same way). This is what the
    printed `shave_census` and an instantiated `shave_ir` report."""
    return {"h": 0, "x": 0, "cnot": c.get("CNOT", 0) + 2 * c.get("CP", 0) + 2 * c.get("CCP", 0),
            "toffoli": c.get("TOF", 0) + 2 * c.get("CCP", 0), "rz": 3 * c.get("CP", 0) + 5 * c.get("CCP", 0)}


# ---------------------------------------------------------------------------------------------- currencies

CURRENCIES = ("lean", "merged")


def base_and_rotations(c, currency: str) -> Tuple[int, int, int]:
    """(rotation-free T, rotations, in-place Toffolis) of primitive counts `c` in a currency (D §7):

      lean   : ForShor's literal LowGate -- CPhase = 3 Phase + 2 CNOT, CCPhase = 2 Toffoli + 5 Phase (`ir_v1`'s expansion);
      merged : the phase polynomial -- one rotation per CP and per CCP, plus the mergeable linear terms (LIN).

    Both: Toffoli = 4 T (the board convention), CCPhase's 2 Toffolis counted as in-place Toffolis."""
    tof = c.get("TOF", 0) + 2 * c.get("CCP", 0)
    if currency == "lean":
        return 4 * tof, 3 * c.get("CP", 0) + 5 * c.get("CCP", 0), tof
    if currency == "merged":
        return 4 * tof, c.get("CP", 0) + c.get("CCP", 0) + c.get("LIN", 0), tof
    raise ValueError(f"unknown currency {currency!r}; expected one of {CURRENCIES}")


# ---------------------------------------------------------------------------------------------- square+strip (J5)

#: The strip ratio of ForShor's full board (`AF.fullBoardAF 1`, `usingTemplate 1 1`): a product is one AF child call only when
#: its two widths are equal.
STRIP_RHO = (1, 1)


@lru_cache(maxsize=1 << 14)
def strip_shape(wx: int, wz: int, sx: bool = False, sz: bool = False, rho: Tuple[int, int] = STRIP_RHO
                ) -> Tuple[Tuple[int, int, bool, bool], ...]:
    """`AF.stripShape rho wx wz sx sz`: the leaf products `(wx, wz, sx, sz)` of the square+strip program, in order, the longer
    operand first. Equal-enough widths (`wx <= rho * wz`) are one AF child call; otherwise `B = ceil(wx / wz)` blocks of `wz`
    bits (the last the rest) against `wz`, the top block keeping the sign flag."""
    num, den = rho
    if wx < wz:
        wx, wz, sx, sz = wz, wx, sz, sx
    if wz == 0:
        return ()
    if wx * den <= num * wz:
        return ((wx, wz, sx, sz),)
    B = (wx + wz - 1) // wz
    out: List[Tuple[int, int, bool, bool]] = []
    for b in range(B):
        w = wz if b + 1 < B else wx - (B - 1) * wz
        out.extend(strip_shape(w, wz, sx and b + 1 == B, sz, rho))
    return tuple(out)


def strip_using(wx, wz, bands, cfg, ctrl, rho: Tuple[int, int] = STRIP_RHO) -> Counter:
    """`AF.stripUsingGate rho` (`shave_using` / `shave_cusing`): the unsigned square+strip site that replaces a
    `PhaseProdUsing` macro site on the full board, on the UNEXTENDED registers: every leaf an unsigned AF child call (its
    compensation taps and the signed product)."""
    c = _c0()
    for a, b, sa, sb in strip_shape(int(wx), int(wz), False, False, rho):
        c += call_child(a, b, sa, sb, bands, cfg, ctrl)
    return c


def ct_twiddles(n: int) -> Counter:
    """The twiddles of the ancilla-free Cooley-Tukey transform `Hybrid.scaledCT (afMiddle L) a` (`shave_ct`) on n qubits:
    one unsigned AF product `(floor(m/2), m - floor(m/2))` on the unextended halves per split node of size m >= 2."""
    out, todo = Counter(), Counter({int(n): 1})
    while todo:
        m = max(todo)
        k = todo.pop(m)
        if m < 2:
            continue
        lo, hi = m // 2, m - m // 2
        out[(lo, hi)] += k
        todo[lo] += k
        todo[hi] += k
    return out


def clear() -> None:
    _pp.cache_clear()
    _call_child.cache_clear()
    _ptp.cache_clear()
    strip_shape.cache_clear()
