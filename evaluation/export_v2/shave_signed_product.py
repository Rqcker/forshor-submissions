"""Upstream #101's signed-product leaf beside `.shave` (Lean af/build15 `fa7b8257e`, `Emit/Reflect/AFLeafCharge.lean`;
`build_scope/build15/SIGNED_PRODUCT_FIGURES.md`).

`PhaseLeaf.signedProduct` builds every leaf product by the signed-product arithmetic, which holds
`PhaseLeaf.shellQubitCharge lx lz = 2 (lx + lz) + 2 lz + 1 - 4 max(lx, lz)` more clean qubits than the board's leaf on an
`lx x lz` leaf (2w + 1 on w x w). Upstream prices the form as a label with no lowered circuit (`.grow`), and `.shave` does the
same: the printed `shave_ir` stays the board's circuit (so T is the printed circuit's), and the label adds what the leaves'
clean qubits raise the peak by (owner ruling: counted in Q), derived.

THE RULE (`LeafCharge.liveCharge`): Q gains max(0, max over the run's leaves l of (off(l) + charge(l)) - K). A leaf inside a
J5 QFT twiddle product runs at +2 (`shave_qft` grows both halves by one); a leaf in any other phase product (an AF site,
the hybrid's products and transforms, a standalone product) at +0. K is the board's peak window over the same base: J5's
Step 3 (3), the hybrid's coherent run 2, its measured core 0, a standalone product 0. The leaves are the AF lowering's
`naive_leaf` / `naive_cleaf` calls (`shave_law`'s recursion: `node_plan`, `children`, `call_child`'s bound rule, a tree's
child contexts), memoised; the first leaf with the largest offset + charge in the run's order is the one the chip names
(`LeafCharge.topMax`).
"""
from __future__ import annotations

from collections import Counter
from functools import lru_cache
from typing import Dict, Optional, Tuple

from . import shave_law

STATUS = ("derived (not Lean-certified): the board figure plus what the signed-product leaf's clean qubits add over its peak "
          "(upstream #101; no lowered circuit, as at .grow)")
#: Lean's refusal of the signed-product leaf on a PhaseTripleProduct policy (`MenuRules.leaf_ptp`, `Shor.OptIn.ptpLeafForm`;
#: `.grow` and `.shave` alike, af/build15), word for word.
PTP_REFUSAL = ("submittedPhaseLeaf is refused on a PhaseTripleProduct policy (Shor.OptIn.ptpLeafForm, R:leaf-ptp): only a rotations "
               "leaf is a PhaseTripleProduct option, because it names the rotation method of the leaf phases (rossSelinger, direct, "
               "fallback or mixedFallback). A uniform, cma or signedProduct leaf is a PhaseProduct construction, priced on the "
               "PhaseProduct and full order-finding boards. Declare `.rotations <method>`, or remove submittedPhaseLeaf.")
RULE = "shave-signed-product/v2"
CHARGE_RULE = ("Q gains max(0, max over the run's leaves of (live offset + shellQubitCharge lx lz) - peak window). "
               "shellQubitCharge = 2w + 1 on a w x w leaf; a leaf's live offset is what is grown around it (a QFT twiddle "
               "product +2, an AF site +0); the peak window is the board's own (J5: Step 3's comparator, step3Peak = 3; "
               "hybrid coherent: the exponent QFT, 2; hybrid measured core and a standalone product: 0)")
Best = Tuple[int, int, int]


def shell_qubit_charge(lx: int, lz: int) -> int:
    """`PhaseLeaf.shellQubitCharge lx lz` (upstream `Framework/PhaseLeafQubits.lean`; `signed_product_leaf.shell_qubit_charge`)."""
    from . import signed_product_leaf
    return signed_product_leaf.shell_qubit_charge(lx, lz) if lx and lz else 0


def _better(a: Best, b: Best) -> Best:
    return b if b[0] > a[0] else a


@lru_cache(maxsize=1 << 16)
def _pp(wx, wz, sx, sz, bands, cfg) -> Best:
    if wx == 0 or wz == 0:
        return (0, 0, 0)
    plan_ = shave_law.node_plan(bands, wx, wz)
    if plan_ is None:
        return (shell_qubit_charge(wx, wz), wx, wz)
    _k, _pts, kids = plan_
    best: Best = (0, 0, 0)
    for (cx, cz, csx, csz), kid in zip(shave_law.children(wx, wz, sx, sz, bands, cfg)[2], kids):
        best = _better(best, _call(cx, cz, csx, csz, kid, cfg, max(wx, wz)))
    return best


@lru_cache(maxsize=1 << 16)
def _call(wx, wz, sx, sz, bands, cfg, bound) -> Best:
    """One `call_child`: its compensation taps hold no leaf; the leaf itself when the child is not narrower than its node."""
    if wx == 0 or wz == 0:
        return (0, 0, 0)
    if cfg.child == "U":
        return _pp(wx, wz, sx, sz, bands, cfg)
    if bound is not None and max(wx, wz) >= bound:
        return (shell_qubit_charge(wx, wz), wx, wz)
    return _pp(wx, wz, True, True, bands, cfg)


def call_charge(wx, wz, sx, sz, bands, cfg) -> Best:
    return _call(int(wx), int(wz), bool(sx), bool(sz), bands, cfg, None)


def product_charge(pp, n: int) -> Best:
    """The PhaseProduct board's product (`shave_product` / `shave_tree` at n x n)."""
    return call_charge(n, n, True, True, pp.bands, pp.cfg)


#: a leaf's live offset by where it runs (Lean `LeafCharge.lwalk`: a QFT's twiddle product runs on its two halves grown by
#: one; an AF site, the hybrid's transforms and a standalone product run at their registers)
QFT_OFFSET, SITE_OFFSET = 2, 0
#: The board's peak window over its base (`LeafCharge.peakWindow`): the hybrid's coherent run peaks in the exponent QFT's
#: twiddle window, its measured core and a standalone product at the base; J5's is Step 3's comparator (`step3Peak`, read
#: off the run's own windows).
HYBRID_WINDOW = {"coherent": 2, "semiclassical": 0}
Top = Tuple[int, int, int, int]                 # (live offset + charge, live offset, lx, lz)


def _top(a: Optional[Top], best: Best, off: int) -> Optional[Top]:
    """`LeafCharge.topMax`: the first leaf with the largest offset + charge, in the document's order."""
    if not best[0]:
        return a
    b = (best[0] + off, off, best[1], best[2])
    return b if a is None or b[0] > a[0] else a


def peak_window(pp, readout: str, hybrid: bool) -> int:
    if hybrid:
        return HYBRID_WINDOW[readout]
    step3 = [int(w[1]) for w in pp.peak_windows(readout, 0.01) if w[0] == "step3"]
    if len(step3) != 1:
        raise ValueError("R:shave-leaf: the J5 run has no single Step-3 window to read its peak from")
    return step3[0]


def charge(top: Optional[Top], K: int) -> Dict[str, int]:
    """`LeafCharge.Charge`: what Q gains, k = max 0 (live + c - K), the top leaf's charge c, its leaf and offset, and K."""
    if top is None:
        return {"k": 0, "c": 0, "lx": 0, "lz": 0, "live": 0, "K": int(K)}
    v, off, lx, lz = top
    return {"k": max(0, v - int(K)), "c": v - off, "lx": lx, "lz": lz, "live": off, "K": int(K)}


def product_top(pp, n: int) -> Dict[str, int]:
    """`LeafCharge.productCharge`: the PhaseProduct board's product (`shave_product` / `shave_tree` at n x n), K = 0."""
    return charge(_top(None, product_charge(pp, n), SITE_OFFSET), 0)


def run_top(pp, readout: str, hybrid: bool) -> Dict[str, int]:
    """`LeafCharge.boardCharge`: the full board's run (the semiclassical readout runs one round: no exponent transform),
    every product site at +0 and every J5 QFT twiddle at +2, against the board's peak window."""
    top: Optional[Top] = None
    fa = pp.fa
    w = dict(fa.core(fa.HERO_N).widths)
    if hybrid:
        for r in pp.hybrid(0.01, readout)["census"]:
            a, b = int(r["xw"]), int(r["zw"])
            if r["template"] in ("phase_product", "cphase_product"):
                top = _top(top, call_charge(a - 1, b - 1, False, False, pp.bands, pp.cfg), SITE_OFFSET)
            elif r["template"] in ("leading_qft", "classic_qft"):
                continue                               # direct CPhase plans: no leaf product
            else:
                t = r.get("t") if r["template"] == "approx_qft" else None
                for (lo, hi), _m in shave_law.ct_twiddles(a).items():
                    x, z = (lo, hi) if t is None else (min(lo, int(t)), min(hi, int(t)))
                    top = _top(top, call_charge(x, z, False, False, pp.bands, pp.cfg), SITE_OFFSET)   # `shave_ct`: no growth
        if readout == "coherent":
            top = _top(top, _twiddles_charge(pp, int(w["xW"])), QFT_OFFSET)
        return charge(top, peak_window(pp, readout, hybrid))
    core = fa.core(fa.HERO_N)
    for site, _k in core.raw_sites:
        for sub, _m in pp.expand_sites(((site, 1),), core.balanced_doc, core.widths):
            if sub[0] == "qft":
                if readout == "semiclassical" and int(sub[1]) == int(w["xW"]):
                    continue                           # the measured readout has no exponent transform
                top = _top(top, _twiddles_charge(pp, int(sub[1])), QFT_OFFSET)
            else:
                top = _top(top, call_charge(int(sub[1]), int(sub[2]), False, False, pp.bands, pp.cfg), SITE_OFFSET)
    return charge(top, peak_window(pp, readout, hybrid))


def run_charge(pp, readout: str, hybrid: bool) -> Best:
    """The run's widest leaf (charge, lx, lz), whatever its offset (a reference figure; Q takes `run_top`)."""
    t = run_top(pp, readout, hybrid)
    return (t["c"], t["lx"], t["lz"])


def chip(ch: Dict[str, int]) -> str:
    """`LeafCharge.chargeText`, word for word."""
    leaf = f"w = {ch['lx']}" if ch["lx"] == ch["lz"] else f"{ch['lx']} x {ch['lz']}"
    if ch["k"] == ch["c"]:
        return (f"plus 2w + 1 = {ch['k']} clean qubits (signedProduct leaf, {leaf})" if ch["lx"] == ch["lz"]
                else f"plus {ch['k']} clean qubits (signedProduct leaf, {leaf})")
    return (f"plus {ch['k']} clean qubits (signedProduct leaf, {leaf}: 2w + 1 = {ch['c']}, run {ch['K'] - ch['live']} below "
            "the board's peak)")


def _twiddles_charge(pp, w: int) -> Best:
    tw = Counter()
    pp.fa._qft_twiddles(w, 1, tw)
    best: Best = (0, 0, 0)
    for (_n, x, z), _m in tw.items():
        best = _better(best, call_charge(int(x), int(z), True, True, pp.bands, pp.cfg))
    return best


def check_printed(printed, ch: Optional[Dict[str, int]], where: str) -> Optional[str]:
    """A printed label's `signed_product_leaf` (`LeafCharge.withCharge`) against the charge priced here: what Q gains, the
    top leaf's charge and shape, its live offset and the peak window. None when they agree (or neither has one)."""
    if printed is None and ch is None:
        return None
    if not isinstance(printed, dict) or ch is None:
        return (f"R:shave-full-circuit: the {where}'s signed-product leaf block is {printed!r}, and this route prices "
                f"{'no signed-product leaf' if ch is None else ch}")
    want = {"qubits": ch["k"], "charge": ch["c"], "leaf": {"lx": ch["lx"], "lz": ch["lz"]}, "live_offset": ch["live"],
            "peak_window": ch["K"]}
    got = {k: printed.get(k) for k in want}
    if got != want:
        return f"R:shave-full-circuit: the {where}'s signed-product leaf is {got}, and this route prices {want}"
    return None


def apply(view, ch: Dict[str, int], *, board: str) -> None:
    """The charge on a priced view (`LeafCharge.withCharge`): the ranked Q and the strict Q add k (owner ruling: counted in
    Q), the chip names it (`chip`), the status is derived; T is the printed circuit's (unchanged). `board`: `pp` (the
    product) or `full` (the run)."""
    k = int(ch["k"])
    block = {"qubits": k, "charge": int(ch["c"]), "leaf": {"lx": int(ch["lx"]), "lz": int(ch["lz"])},
             "liveOffset": int(ch["live"]), "peakWindow": int(ch["K"]), "rule": RULE, "chargeRule": CHARGE_RULE,
             "status": STATUS}
    sh = view["shave"]
    if board == "pp":
        view["qubits"] = int(view["qubits"]) + k
    else:
        full = view["full"]
        if "quotient" in full or "readoutQft" in full or "qft" in full or "afAqft" in full:
            raise ValueError("R:shave-leaf: the signed-product leaf is not priced beside a quotient-stream profile, a QFT "
                             "design or the approximate-QFT driver")
        if "expected" in full:
            full["expected"] = dict(full["expected"], qubits=int(full["expected"]["qubits"]) + k)
        if "hybrid" in full:
            full["hybrid"] = dict(full["hybrid"], qubits=int(full["hybrid"]["qubits"]) + k)
        elif "readout" in full:
            full["readout"] = dict(full["readout"], qubits=int(full["readout"]["qubits"]) + k)
        else:                                  # the coherent J5 run: the panel's `qubits` is the run's peak
            full["qubits_peak"] = int(full["qubits_peak"]) + k
    sh.update(qubits=int(sh["qubits"]) + k, qubitsStrict=int(sh["qubitsStrict"]) + k, label=sh["label"] + ", " + chip(ch),
              qubitsStatus="derived", signedProductLeaf=block)


def clear() -> None:
    _pp.cache_clear()
    _call.cache_clear()
