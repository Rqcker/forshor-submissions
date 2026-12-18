"""The approximate-QFT driver beside J5 under `.shave` (COMPAT #18; lane B, Lean build 16, `ShaveJ5AqftDoc.lean`).

THE CIRCUIT. Lean prints J5's `.shave` document with `shave_ir` = `AFSym.Driver.driverFullDoc P a`: each `shave_qft_ext`
call of an approximated role's family (work -> `work`, dataCarry -> `data`, scratch -> `scratch`) becomes the choice's
`.grow` template on the same register, `classic m` -> `classic_qft [w, m]`, `directCT t` -> `leading_qft [w, t]`, and when
the scratch role is not exact `zeroDealloc scratch 1` precedes the first Step-4 site. That is the repaired core
`Hybrid.J5Aqft.j5AqftCoreR` (P-AF21; peak P-AF21p `j5AqftR_peak`). `arithmeticCT t` (forshor_aqft's `tableCT` through
`ofPolicyShaved`) is printed as `shave_qft_band_ext [w, t]`, the banded AF QFT of COMPAT A4 (`Hybrid.QftBand.bandedQFT`,
`shave_qft_band.census(..., t, "j5")`), bound `ctBound(w, t)`. Every role choice is accepted (`ShaveRule.shaveAqftJ5`, lane
B's revision); the exponent family stays exact.

COST. Per call, the exact family is J5's AF twiddles (`shave_qft_band.census(..., "j5")`, held to the run's part) and the
template is the hybrid's own count of the same template (`shave_provider.hybrid_row_census`: direct CPhase gates, the count
`shave_ir` holds the printed `leading_qft` / `classic_qft` to), or for `arithmeticCT` the truncated AF twiddles at cut t
(the same AF product form, on the register's two pools). The census patch is (template - exact) x calls on the ranked
block (the measured readout, or the coherent run), and the pool is divided once with the driver's allowance carved:
rest = 1/200 - sum_roles calls x FourierChoice.bound(w), eps = rest / R', T = TBase' + R' rate(eps). The ledger is
`aqft_overlay`'s (`trunc_bound` / `ct_bound`), refused as Lean refuses it (`BUDGET_REFUSAL`) unless it is below the pool.

QUBITS: J5's (12,893 / 8,799). Lean proves the core peaks no higher than J5's core (`j5AqftR_peak`), and Step 3, which sets
J5's figure, is unchanged. With `arithmeticCT` on the scratch the peak is P-AF21q (`J5AqftPeakRAStmt`, pending): the figure
is J5's and its status "derived", as the printed label says. The check `.grow` keeps (`aqft_overlay`: a direct-phase site holds one And temporary) is kept
here as an assertion on the run's windows: a driver site's extra, even with that temporary, is below the peak window's.
"""
from __future__ import annotations

import math
from fractions import Fraction
from typing import Any, Dict, List, Optional, Tuple

from . import shave_law

RULE = "shave-aqft-driver/v1"
RECORD_SCHEMA = "forshor.shave-aqft-driver/v1"
ROLE_FAMILY = {"work": "work", "dataCarry": "data", "scratch": "scratch"}
WINDOW = {"work": "qftWork", "dataCarry": "qftData", "scratch": "qftScratch"}
TEMPLATE = {"classic": "classic_qft", "directCT": "leading_qft", "arithmeticCT": "shave_qft_band_ext"}
CERTIFICATE = {"semiclassical": "Hybrid.J5Aqft.j5AqftR_measured", "coherent": "Hybrid.J5Aqft.j5AqftR_coherent"}
PEAK_THEOREM = "Hybrid.J5Aqft.j5AqftR_peak"
#: the label's theorem with arithmeticCT on the scratch (P-AF21q pending), as build 16 printed it
PEAK_STATEMENT_A = "Hybrid.J5Aqft.J5AqftPeakRAStmt (pending, P-AF21q)"
#: DL18 (8af0e74e6): every role choice's peak, arithmeticCT on the scratch by hand (`j5AqftR_peakA : J5AqftPeakRAStmt P`,
#: Lean-certified); the label every DL18 driver document names
PEAK_THEOREM_A = "Hybrid.J5Aqft.j5AqftR_peakA"
#: the label theorems a printed driver document may name for this driver, and the status each states
#: B20 (lane B, HANDOVER_B20 §1): the named run bound, the plain policy run's label (semiclassical <= 8796 + step3Peak,
#: coherent <= xW + 8795 + step3Peak at n = 2048: 8,799 / 12,893)
PEAK_THEOREM_RUN = "Hybrid.J5Aqft.j5AqftR_runPeak2048"
#: B20fit / DL21 (`Proofs/ShaveJ5AqftRun.lean`): the same bound with every premise discharged at the board's contexts, at the
#: ONE-QUBIT negation; its coherent half only when the exponent register is 4,095 wide (`referenceXWidth inst = 4095`).
#: DL21's and G20b's printers name it. Not an alias of the core-only `j5AqftR_peakA` or the premise-carrying `_menu`.
PEAK_THEOREM_RUN_ONE_QUBIT = "Hybrid.J5Aqft.j5AqftR_runPeak2048_oneQubit"
PRINTED_PEAKS = {PEAK_THEOREM_A: "lean", PEAK_THEOREM: "lean", PEAK_STATEMENT_A: "derived", PEAK_THEOREM_RUN: "lean",
                 PEAK_THEOREM_RUN_ONE_QUBIT: "lean"}
#: Owner ruling 2026-12-13 (PREAUDIT m1): `j5AqftR_peakA` bounds the driver core's peak by J5's core's only; the run's Q is
#: "Lean-certified upper bound: Q <= X" once a named theorem composes it with J5's peak theorem (label theorem -> that name).
#: B20 names it (`j5AqftR_runPeak2048`); an older print's `j5AqftR_peakA` is not a run bound (derived). The bound is granted
#: only on its exact coverage (`bound_covers`).
BOUND_THEOREMS = {PEAK_THEOREM_RUN: PEAK_THEOREM_RUN, PEAK_THEOREM_RUN_ONE_QUBIT: PEAK_THEOREM_RUN_ONE_QUBIT}
#: the bound's value per readout (8,796 + step3Peak at the one-qubit negation; coherent xW + 8,795 + step3Peak at xW 4,095)
RUN_BOUND_Q = {"semiclassical": 8799, "coherent": 12893}
BOUND_LABEL_PREFIX = "Lean-certified upper bound"


def bound_covers(label, q: int, *, tree: bool, kick: bool, band: bool, hybrid: bool, channel: bool,
                 readout: Optional[str] = None, one_qubit: Optional[bool] = None,
                 exponent_register: Optional[int] = None) -> bool:
    """Whether the printed run bound covers this priced row exactly: the policy board's J5 (scratch comparator) with the
    driver, no kick form, no banded family, no hybrid, no measured synthesis ancilla, and the printed label naming the
    bound at this Q (`lean_qubits` = Q, `lean_qubits_status` the upper-bound reading). For `j5AqftR_runPeak2048_oneQubit`
    also: the one-qubit negation (`one_qubit`: the resolved policy, no scratch negation), the readout's bound value, and on
    the coherent readout a 4,095-qubit exponent register (`exponent_register`); a missing fact is not coverage."""
    if (tree or kick or band or hybrid or channel) or not isinstance(label, dict) or label.get("lean_qubits") != q \
            or not str(label.get("lean_qubits_status", "")).startswith(BOUND_LABEL_PREFIX):
        return False
    thm = label.get("theorem")
    if thm == PEAK_THEOREM_RUN:
        return True
    if thm == PEAK_THEOREM_RUN_ONE_QUBIT:
        return (one_qubit is True and readout in RUN_BOUND_Q and q == RUN_BOUND_Q[readout]
                and (readout != "coherent" or exponent_register == 4095))
    return False
BOUND_PENDING = ("derived (not Lean-certified): Hybrid.J5Aqft.j5AqftR_peakA bounds the driver core's peak by J5's core's; "
                 "no named theorem composes it with J5's peak theorem yet (owner ruling 2026-12-13, PREAUDIT m1)")
DERIVED_STATUS = ("derived (not Lean-certified): arithmeticCT on the scratch is P-AF21q (Hybrid.J5Aqft.J5AqftPeakRAStmt, "
                  "pending); the figure is J5's")
#: `.grow`'s charge for a direct-phase site (`aqft_overlay`: one And temporary), kept as a check
AND_TEMPORARY = 1

#: Lean's printer refusals, word for word: beside another declaration (`PolicyMainHybrid.shaveDriverDoc`, rc 3) and the
#: ledger (`AFSym.Driver.recordJson`, rc 3).
BESIDE_REFUSAL = ("submittedOverflow := .shave with submittedAqftDriver beside the scratch comparator is printed with the "
                  "reference full run, the Ross-Selinger primitive and a rotations leaf in this version (R:shave-aqft, "
                  "Shor.AFSym.Driver): the certified core is J5's with the driver's transforms. Remove the other declaration.")
BUDGET_REFUSAL = ("submittedOverflow := .shave with submittedAqftDriver: the driver's allowance {floor}+ (sum of calls x "
                  "FourierChoice.bound over the approximated roles) leaves no synthesis budget out of the pool 1/200 at delta "
                  "1e-2 (R:aqft-budget, Shor.AFSym.Driver.recordJson). Use larger cutoffs or retentions.")
#: The stderr ids of the printer's rc-3 refusals (`intake_v2` reports such a line as the refusal itself).
PRINTER_IDS = ("(R:aqft-budget, ", "(R:shave-aqft, ")


def driver_of(body: Any) -> Dict[str, Tuple[str, int]]:
    """`{role: (choice, parameter)}` of a compiled driver (`aqft_overlay.parse_driver`): every role choice."""
    from . import aqft_overlay
    return aqft_overlay.parse_driver(body)


def scratch_banded(body: Any) -> bool:
    """Whether the scratch role is `arithmeticCT` (the peak is P-AF21q, pending: Q derived)."""
    return driver_of(body).get("scratch", ("exact", 0))[0] == "arithmeticCT"


def synthesis_detail(pp, full, drv, rotations, *, qubits: int):
    """(base, `fallback_overlay.project` detail) of a synthesis-only design on the driver's priced block (B20, M1 group 3;
    the .grow composition `aqft_expected.priced_of`): the base is the driver block (its T, rotations, rate, eps and budget,
    Q J5's); the sites are read off the driver-patched census; an explicit Ross-Selinger on a driver-built family shields
    that family's (driver) rotations from the global method."""
    from . import fallback_overlay as fo
    built = sorted({r["family"] for r in drv["roles"]})
    taken = sorted(f for f in built if rotations.get(f, fo.DEFAULT) != fo.DEFAULT)
    if taken:
        raise ValueError(f"R:aqft-synthesis: an approximate-QFT driver beside a synthesis method on {taken}: the driver "
                         "replaces those families' transforms, so their rotation field names rotations the run no longer "
                         "has; a global method, a step method or a method on a family the driver does not build is priced")
    base = {"T": drv["T"], "rotations": drv["rotations"], "tPerRotation": drv["tPerRotation"], "eps": drv["eps"],
            "qubits": int(qubits), "mode": drv["mode"], "budget": drv["budget"]}
    named = {k: v for k, v in rotations.items() if k not in built}
    sites = fo.sites_of(full, base, named, route="reference-measured")
    for family in built:
        if family in rotations:
            n = sum(int(r["rotations"]) * int(r["calls"]) for r in drv["roles"] if r["family"] == family)
            sites[family] = {"rotations": n, "method": fo.DEFAULT, "construction": "driver"}
            if fo.REST in sites:
                sites[fo.REST]["rotations"] -= n
    return base, fo.project(base, sites, route="reference-measured")


def refuse_beside() -> None:
    raise ValueError(BESIDE_REFUSAL)


def check_kick_beside(body: Any, af_kick: Dict[str, Any]) -> None:
    """M1 #18: a kick form beside J5's driver (the mixed run, Lean DL19 `shaveDriverDoc` in kick form). As Lean's rules: a
    catalytic QFT family on a family a driver role builds is Lean's `OptIn.aqftNotStacked` (the same transforms
    twice) and adaptiveB3 beside an approximating driver is refused by Lean's `OptIn.aqftExclusive`. Raises ValueError."""
    driver = driver_of(body)
    design = af_kick.get("design") or {}
    stacked = [r for r in driver if isinstance(design.get(ROLE_FAMILY[r]), dict)
               and design[ROLE_FAMILY[r]].get("backend") == "catalytic"]
    if stacked:
        raise ValueError(f"R:shave-aqft: a catalytic QFT family on the family the driver's {stacked[0]} role builds would "
                         f"build the same transforms twice (Lean's OptIn.aqftNotStacked)")
    if af_kick.get("primitive") == "adaptive-b3":
        raise ValueError("R:shave-aqft: adaptiveB3 beside an approximating driver is refused by Lean's OptIn.aqftExclusive "
                         "(an expected-count T): its T is an expected count")


def bound(choice: str, w: int, p: int) -> Fraction:
    """`FourierChoice.bound w` (`truncBound` / `ctBound`, as `aqft_overlay.role_bound`)."""
    from . import aqft_overlay
    return aqft_overlay.role_bound(choice, int(w), int(p))


def dec_up(q: Fraction, k: int = 9) -> str:
    """`AFSym.Driver.decUp`: the upper decimal of a rational, k digits."""
    return f"{math.ceil(q * 10 ** k)}e-{k}"


def rows(full: Dict[str, Any], driver: Dict[str, Tuple[str, int]]) -> List[Dict[str, Any]]:
    """`driverRows`: per approximated role (Lean's role order), its family's transform in the J5 run: width and calls."""
    widths = full["widths"]
    width_of = {"data": int(widths["yW"]) + 1, "work": int(widths["workW"]), "scratch": int(widths["scratchW"])}
    out = []
    for role in ("work", "dataCarry", "scratch"):
        if role not in driver:
            continue
        choice, p = driver[role]
        w = width_of[ROLE_FAMILY[role]]
        parts = [x for x in full["parts"] if x["site"] == "qft" and int(x["xw"]) == w and int(x["zw"]) == 0]
        if len(parts) != 1:
            raise ValueError(f"R:shave-aqft: the J5 run has no single {role} transform at width {w}")
        out.append({"role": role, "family": ROLE_FAMILY[role], "choice": choice, "parameter": int(p), "width": w,
                    "calls": int(parts[0]["count"]), "part": parts[0]})
    return out


def ledger(rs: List[Dict[str, Any]]) -> Fraction:
    return sum((r["calls"] * bound(r["choice"], r["width"], r["parameter"]) for r in rs), Fraction(0))


def pool_exact(pp, delta_key: str = "1e-2") -> Fraction:
    """The rotation pool 1/2 delta (1/200 at delta 1e-2, the only delta an AF row is priced at)."""
    return Fraction(pp.f.sc.ROTATION_FRACTION) * Fraction(delta_key)


def check_ledger(pp, total: Fraction) -> None:
    if not total < pool_exact(pp):
        raise ValueError(BUDGET_REFUSAL.format(floor=math.floor(total)))


def role_site_cost(pp, r: Dict[str, Any]) -> Dict[str, Any]:
    """One approximated role's call: the exact family's AF twiddles it replaces (`exact`, its Lean-literal base,
    rotations, Toffolis) and the driver's circuit in its place (`site`: `leading_qft` / `classic_qft`, the hybrid's count of
    the template, or the banded AF QFT at cut t for `arithmeticCT`). Per call; the caller multiplies by `r["calls"]`."""
    from .shave_provider import hybrid_row_census
    from .shave_qft_band import census as j5_census
    w = r["width"]
    exact = j5_census(pp, w, None, "j5")
    tmpl = TEMPLATE[r["choice"]]
    if r["choice"] == "arithmeticCT":
        site = j5_census(pp, w, r["parameter"], "j5")          # the banded AF QFT (`shave_qft_band_ext`)
    else:
        site = hybrid_row_census(pp, {"template": tmpl, "xw": w, "zw": 0, "t": r["parameter"]})
    return {"exact": exact, "site": site, "template": tmpl,
            "exactCost": shave_law.base_and_rotations(exact, pp.currency),
            "siteCost": shave_law.base_and_rotations(site, pp.currency)}


#: The window a driver site holds while it runs (Q): a direct-phase template's one And temporary (`.grow`'s
#: `aqft_overlay` charge, kept), the banded AF QFT's two extension bits (an unkicked AF twiddle, as the plain QFT window)
SITE_WINDOW = {"classic": AND_TEMPORARY, "directCT": AND_TEMPORARY, "arithmeticCT": 2}


def price(pp, view_full: Dict[str, Any], full: Dict[str, Any], body: Any, *, readout: str, delta_key: str,
          windows: Optional[list] = None, band: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """The driver's census patch on the ranked block (`readout` beside the measured readout, the coherent run otherwise) and
    the one division of the pool. Raises ValueError with Lean's text (the ledger) or `R:shave-aqft`."""
    from .qft_overlay import _lower_float, _upper_float
    driver = driver_of(body)
    rs = rows(full, driver)
    total = ledger(rs)
    check_ledger(pp, total)
    # M1 #18: approximate Ross-Selinger families beside the driver (Lean `driverBandDoc`, PP-19b): each band on a family the
    # driver leaves exact (`OptIn.aqftNotStacked`), its banded transform in place of the exact one, its allowance claimed
    # once with the driver's (`shave_qft_band.bands_of`, the band's own computation)
    band = band or {}
    stacked = [r["role"] for r in rs if r["family"] in band]
    if stacked:
        raise ValueError(f"R:shave-aqft: a banded family on the family the driver's {stacked[0]} role builds would build the "
                         f"same transforms twice (Lean's OptIn.aqftNotStacked)")
    band_claimed = sum((b["allowance"] for b in band.values()), Fraction(0))
    sc = pp.f.sc
    if readout == "semiclassical":
        start = view_full["readout"]
        base, rot = int(start["TBase"]), int(start["rotations"])
    else:
        start = full
        base, rot = int(full["T_base"]), int(full["rotations"])
    tof = int(full["inPlaceToffoli"])
    other = shave_law_other(pp)
    d_other = [0, 0]
    roles = []
    for r in rs:
        w, k = r["width"], r["calls"]
        cost = role_site_cost(pp, r)
        exact, site, tmpl = cost["exact"], cost["site"], cost["template"]
        e_base, e_rot, e_tof = cost["exactCost"]
        if int(r["part"]["rotations"]) != e_rot * k:
            raise AssertionError(f"{r['role']}: the run's transform at width {w} is not the AF law's exact twiddles")
        s_base, s_rot, s_tof = cost["siteCost"]
        base += k * (s_base - e_base)
        rot += k * (s_rot - e_rot)
        tof += k * (s_tof - e_tof)
        o_e, o_s = (shave_law.base_and_rotations(x, other) for x in (exact, site))
        d_other[0] += k * (o_s[0] - o_e[0])
        d_other[1] += k * (o_s[1] - o_e[1])
        b = bound(r["choice"], w, r["parameter"])
        roles.append({"role": r["role"], "family": r["family"], "choice": r["choice"],
                      ("m" if r["choice"] == "classic" else "t"): r["parameter"], "width": w, "calls": k,
                      "template": tmpl, "boundPerCallUpper": dec_up(b),
                      "boundRule": "truncBound" if r["choice"] == "classic" else "ctBound",
                      "exactTBase": int(e_base), "exactRotations": int(e_rot), "TBase": int(s_base), "rotations": int(s_rot),
                      **({"CP": int(site.get("CP", 0))} if r["choice"] != "arithmeticCT" else {})})
    bands = []
    for fam, b in sorted(band.items()):
        transforms = []
        for x in b["entries"]:
            k = x["calls"]
            (e_base, e_rot, e_tof), (t_base, t_rot, t_tof) = x["exactCost"], x["truncCost"]
            transforms.append({"width": x["width"], "calls": k, "exactTBase": e_base, "exactRotations": e_rot,
                               "bandedTBase": t_base, "bandedRotations": t_rot})
            base += k * (t_base - e_base)
            rot += k * (t_rot - e_rot)
            tof += k * (t_tof - e_tof)
            o_e, o_t = (shave_law.base_and_rotations(y, other) for y in (x["exact"], x["trunc"]))
            d_other[0] += k * (o_t[0] - o_e[0])
            d_other[1] += k * (o_t[1] - o_e[1])
        bands.append({"family": fam, "maxError": b["maxError"], "cut": b["cut"], "allowance": str(b["allowance"]),
                      "calls": b["calls"], "transforms": transforms})
    if base < 0 or rot < 1:
        raise AssertionError("the driver's census is not a run")
    pool = pool_exact(pp, delta_key)
    if not total + band_claimed < pool:
        raise ValueError(BUDGET_REFUSAL.format(floor=math.floor(total + band_claimed)))
    drv_total, total = total, total + band_claimed
    rest = pool - total
    eps = _lower_float(rest / rot)
    rate = sc.ts_per_rotation_eps(eps)
    if not total + rot * Fraction(eps) <= pool:
        raise AssertionError("the driver's ledger does not close in the pool")
    peak = None
    if windows is not None:
        peak = max(int(x[1]) for x in windows)
        for r in rs:
            win = next((x for x in windows if x[0] == WINDOW[r["role"]]), None)
            if win is None or AND_TEMPORARY > peak:
                raise AssertionError(f"{r['role']}: a driver site would set the run's peak; its Q is not J5's")
    scratch = "scratch" in driver
    return {"mode": "shave-aqft-driver", "pricingRule": RULE, "T": base + rot * rate, "TBase": int(base),
            "rotations": int(rot), "tPerRotation": rate, "eps": eps, "inPlaceToffoli": int(tof),
            "otherCurrencyDelta": {"TBase": int(d_other[0]), "rotations": int(d_other[1])},
            "readoutTBase": int(start["TBase"] if readout == "semiclassical" else full["T_base"]),
            "readoutRotations": int(start["rotations"]), "roles": roles, **({"bands": bands} if bands else {}),
            "release": ("zeroDealloc scratch 1 in front of the first Step-4 site (Hybrid.J5Aqft.scratchRelease)" if scratch
                        else "none (exact scratch: the exact QFT releases the Step-3 unit)"),
            "budget": {"delta": delta_key, "pool": str(pool), "allowance": str(drv_total), "allowanceUpper": dec_up(drv_total),
                       **({"bandAllowances": str(band_claimed), "claimed": str(total)} if bands else {}),
                       "synthesisBudget": str(rest),
                       "ledger": {"qftApproximation": _upper_float(total), "synthesis": float(rest)}},
            "certificate": CERTIFICATE[readout],
            "peakTheorem": PEAK_THEOREM_A, "qubitsStatus": "lean",           # DL18: P-AF21p + B16b, every role
            "qubitsCheck": {"peakWindowExtra": peak, "driverSiteExtra": AND_TEMPORARY,
                            "rule": "a driver site's extra, with .grow's And temporary, stays below the peak window's "
                                    "(Step 3): Q is J5's (Hybrid.J5Aqft.j5AqftR_peak)"},
            "tNote": "T = TBase + rotations x tPerRotation: the ranked J5 census with each approximated role's AF twiddles "
                     "replaced by its template's direct CPhase gates at all its calls; tPerRotation divides the pool less the "
                     "driver's allowance over the rotations"}


#: audit/entry20 #4: a tree's J5 driver record names the tree's own construction (`Hybrid.J5Aqft.j5AqftTreeCoreR`,
#: `…RB` with banded families, `…RK` in kick form, `…RKB` both), keyed (banded, kicked). A record naming the policy core
#: (`j5AqftCoreR…`), its certificates (`j5AqftR_measured` / `_coherent`) or its peak theorems projects another circuit.
TREE_CIRCUITS = {(False, False): "Hybrid.J5Aqft.j5AqftTreeCoreR", (True, False): "Hybrid.J5Aqft.j5AqftTreeCoreRB",
                 (False, True): "Hybrid.J5Aqft.j5AqftTreeCoreRK", (True, True): "Hybrid.J5Aqft.j5AqftTreeCoreRKB"}
#: the policy board's names a tree record must not state as its own (circuit, certificate or peak certificate)
POLICY_DRIVER_PREFIXES = ("Hybrid.J5Aqft.j5AqftCoreR", "Hybrid.J5Aqft.j5AqftR_", "Hybrid.J5Aqft.J5AqftPeakRAStmt",
                          "Hybrid.J5Aqft.j5AqftK_")


def check_record(printed: Optional[Dict[str, Any]], priced: Dict[str, Any], readout: str, *,
                 board_certificate: Optional[str] = None, required: bool = False,
                 tree: Optional[Dict[str, Any]] = None) -> Optional[str]:
    """`tree` (a tree's J5 driver run): {"banded", "kicked", "certificates"}, the record held to the tree's construction and
    to `board_certificate` (`full_board.certificate`), one of `certificates`. `required`: a printed document carries the
    record (audit/entry20 #4: its absence is a refusal, on both boards; the hybrid's driver-merged cuts never reach here)."""
    """The printed `aqft_driver` record against the price: the roles (role, family, choice, width, calls, template), the
    allowance's upper decimal and the pool. None when they agree (or nothing is printed); the refusal otherwise."""
    if printed is None:
        return ("R:shave-aqft: the document prints no aqft_driver record beside its submitted driver, so its ledger is not "
                "bound") if required else None
    if not isinstance(printed, dict) or printed.get("schema") != RECORD_SCHEMA:
        return f"R:shave-aqft: the document's aqft_driver is not a {RECORD_SCHEMA} record"
    keys = ("role", "family", "width", "calls", "template")
    want = [{k: r[k] for k in keys} for r in priced["roles"]]
    got = [{k: x.get(k) for k in keys} for x in printed.get("roles") or []]
    for x, r in zip(printed.get("roles") or [], priced["roles"]):
        c = x.get("choice")
        p = "m" if r["choice"] == "classic" else "t"
        if not isinstance(c, dict) or c.get("choice") != r["choice"] or type(c.get(p)) is not int or c[p] != r[p]:
            return f"R:shave-aqft: the document's {r['role']} choice {c!r} is not the declared {r['choice']} {r[p]}"
    if got != want:
        return f"R:shave-aqft: the document's aqft_driver roles {got} are not the priced driver's {want}"
    if printed.get("allowance_upper") != priced["budget"]["allowanceUpper"] or printed.get("pool") != "1/200":
        return (f"R:shave-aqft: the document's allowance {printed.get('allowance_upper')!r} / pool {printed.get('pool')!r} "
                f"is not the priced ledger's {priced['budget']['allowanceUpper']!r} / '1/200'")
    # audit/entry20 #4: the exact ledger, role by role (`FourierChoice.bound` at its width, its upper decimal and rule)
    for x, r in zip(printed.get("roles") or [], priced["roles"]):
        got = (x.get("bound_per_call_upper"), x.get("bound_rule"))
        if got != (r["boundPerCallUpper"], r["boundRule"]):
            return (f"R:shave-aqft: the document's {r['role']} bound per call {got!r} is not the priced ledger's "
                    f"{(r['boundPerCallUpper'], r['boundRule'])!r}")
    if tree is not None:
        want = TREE_CIRCUITS[(bool(tree.get("banded")), bool(tree.get("kicked")))]
        circuit = str(printed.get("circuit", ""))
        if circuit.split(" ", 1)[0] != want:
            return (f"R:shave-aqft: the tree's driver record names the circuit {circuit[:60]!r}, and this tree run is "
                    f"{want!r} (a policy core's name projects another circuit)")
        cert = printed.get("certificate")
        if cert != board_certificate or cert not in tree.get("certificates", ()) or \
                str(cert).startswith(POLICY_DRIVER_PREFIXES):
            return (f"R:shave-aqft: the tree's driver record names the certificate {cert!r}, and this tree run's is "
                    f"{board_certificate!r} (full_board.certificate), one of {sorted(tree.get('certificates', ()))}")
        peak = str(printed.get("peak_certificate", ""))
        if peak.startswith(POLICY_DRIVER_PREFIXES):
            return (f"R:shave-aqft: the tree's driver record states the peak certificate {peak[:60]!r}, a policy board's "
                    "theorem (it does not cover the tree lowerer)")
        return None
    if board_certificate is not None:
        # T-20jk (B20fit): the tree's J5 + driver kick record names the tree board's certificate (`full_board.certificate`),
        # not the policy core's
        if printed.get("certificate") != board_certificate:
            return (f"R:shave-aqft: the document's driver certificate {printed.get('certificate')!r} is not the tree board's "
                    f"{board_certificate!r} (full_board.certificate)")
        return None
    if printed.get("certificate") not in (None, CERTIFICATE[readout]):
        return f"R:shave-aqft: the document's driver certificate {printed.get('certificate')!r} is not {CERTIFICATE[readout]!r}"
    return None


def shave_law_other(pp) -> str:
    from .shave_provider import OTHER_CURRENCY
    return OTHER_CURRENCY[pp.currency]
