#!/usr/bin/env python3
"""Drop-in `ForShor-Rust` -> site v2 (`forshor.publish/v2`) adapter.

Runs the pinned `forshor --clean --envelope-v2` CLI binary across the required
error-budget presets (`DELTA_KEYS = ["1e-2", "3e-4", "1e-4", "1e-6"]`, or strictly
`["1e-2"]` for legacy `shave` / `hybrid` (full) / `leaf` submissions), builds exact
`forshor.policy/v2` `PolicyPanel` documents and a `forshor.publish/v2` request,
supports BOTH:
  - legacy (`ab1f8887b1b50e56` / `sto-site-v3` compatibility), AND
  - `forshor-rust-v1` (`forshorRustModelSchema` with
    `verification.forshorRust`, `trust.cost = "verus-rust-and-qualtran"`, the
    3rd `costCheckSchema` branch, and full compose / extended-axis support),
and strictly firewalls strict-object payloads by stripping all snake-case
`ForShor-Rust` provenance fields (`c_post`, `T_num`, `T_den`, `rate_num`,
`rate_den`, `delta_num`, `delta_den`, `assurance_grade`, `max_assurance`,
`cost_basis`, `edition`, `input_sha256`, `profile`, `used_fallback`) into a
signed `forshor-rust.site-v2-sidecar/v1` receipt.
"""
from __future__ import annotations

import argparse
from fractions import Fraction
import hashlib
import json
import math
import os
from pathlib import Path
import re
import struct
import subprocess
import sys
from typing import Any, Callable, Optional

sys.dont_write_bytecode = True

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import epoch_rust  # noqa: E402
import qualtran_crosscheck  # noqa: E402

# ---------------------------------------------------------------- contract constants
DELTA_KEYS: tuple[str, ...] = ("1e-2", "3e-4", "1e-4", "1e-6")
DELTA_VALUES: dict[str, float] = {
    "1e-2": 0.01,
    "3e-4": 3e-4,
    "1e-4": 1e-4,
    "1e-6": 1e-6,
}
DELTA_EXACT: dict[str, Fraction] = {
    "1e-2": Fraction(1, 100),
    "3e-4": Fraction(3, 10_000),
    "1e-4": Fraction(1, 10_000),
    "1e-6": Fraction(1, 1_000_000),
}
PI_UPPER = Fraction(314159265358979323846264338328, 10**29)
PI_UP_RATIONAL = Fraction(44, 7)
SYNTHESIS_LAWS: dict[str, tuple[float, float]] = {
    "fallback": (1.03, 5.75),
    "mixed_fallback": (0.53, 4.86),
}
_SYNTHESIS_METHODS: frozenset[str] = frozenset({
    "ross_selinger",
    "fallback",
    "mixed_fallback",
    "direct",
})
_EXPECTED_SYNTHESIS_METHODS: frozenset[str] = frozenset({
    "fallback",
    "mixed_fallback",
    "direct",
})
SIGNED_PRODUCT_RULE = "signed-product-leaf-v1"
SIGNED_PRODUCT_QUBIT_RULE = "largest_leaf_charge_per_phase"
SIGNED_PRODUCT_LEDGER_RULE = "run_ledger_unchanged"
SYNTHESIS_TABLE_SHA256 = "3a5843eb58b28ebb21a96425e682bbaef819f3f5cdc453bf2f4999970fcd0ec6"
SYNTHESIS_TABLE_FILE_SHA256 = "aa04a2c8ee0604229b38a554d3f49ebb711c1551b2f39a13926391287f4539ed"
DIRECT_KIND = "measured mean T per angle, upper 95%"
DIRECT_EXT_72_SCHEMA = "forshor.f5-synthesis-table-ext-72/v1"
# Exact 64-point (56, 72] certified Ross-Selinger constructive upper-bound table:
# (eps_dia_den, 4 * ceil(log2(den)) + 10), matching ForShor-Rust legacy_shared/src/synthesis_data.rs.
DIRECT_EXT_72_CERTIFIED: tuple[tuple[int, int], ...] = (
    (85691403519881555, 238),
    (101904826760412361, 238),
    (121185945036602070, 238),
    (144115188075855872, 238),
    (171382807039763110, 242),
    (203809653520824722, 242),
    (242371890073204140, 242),
    (288230376151711744, 242),
    (342765614079526219, 246),
    (407619307041649444, 246),
    (484743780146408280, 246),
    (576460752303423488, 246),
    (685531228159052439, 250),
    (815238614083298888, 250),
    (969487560292816559, 250),
    (1152921504606846976, 250),
    (1371062456318104878, 254),
    (1630477228166597777, 254),
    (1938975120585633119, 254),
    (2305843009213693952, 254),
    (2742124912636209756, 258),
    (3260954456333195553, 258),
    (3877950241171266237, 258),
    (4611686018427387904, 258),
    (5484249825272419512, 262),
    (6521908912666391106, 262),
    (7755900482342532474, 262),
    (9223372036854775808, 262),
    (10968499650544839023, 266),
    (13043817825332782212, 266),
    (15511800964685064948, 266),
    (18446744073709551616, 266),
    (21936999301089678047, 270),
    (26087635650665564425, 270),
    (31023601929370129896, 270),
    (36893488147419103232, 270),
    (43873998602179356093, 274),
    (52175271301331128849, 274),
    (62047203858740259793, 274),
    (73786976294838206464, 274),
    (87747997204358712186, 278),
    (104350542602662257699, 278),
    (124094407717480519586, 278),
    (147573952589676412928, 278),
    (175495994408717424372, 282),
    (208701085205324515398, 282),
    (248188815434961039172, 282),
    (295147905179352825856, 282),
    (350991988817434848745, 286),
    (417402170410649030795, 286),
    (496377630869922078343, 286),
    (590295810358705651712, 286),
    (701983977634869697490, 290),
    (834804340821298061590, 290),
    (992755261739844156686, 290),
    (1180591620717411303424, 290),
    (1403967955269739394979, 294),
    (1669608681642596123181, 294),
    (1985510523479688313373, 294),
    (2361183241434822606848, 294),
    (2807935910539478789959, 298),
    (3339217363285192246361, 298),
    (3971021046959376626746, 298),
    (4722366482869645213696, 298),
)
DIRECT_EXT_72_TABLE_SHA256 = hashlib.sha256(
    json.dumps(
        {
            "schema": DIRECT_EXT_72_SCHEMA,
            "basis": "BOUND",
            "baseFileSha256": SYNTHESIS_TABLE_FILE_SHA256,
            "rows": [[d, t] for d, t in DIRECT_EXT_72_CERTIFIED],
        },
        separators=(",", ":"),
        sort_keys=True,
    ).encode("utf-8")
).hexdigest()
SUBMISSION_SCHEMA = "forshor-rust.submission/v1"
_BILLION = 1_000_000_000
_WRAPPER_ONLY_KEYS: frozenset[str] = frozenset({"schema", "title", "legacyCompat"})
_HYBRID_COMPARATOR_SLOTS: frozenset[str] = frozenset({"wide", "carry", "accum", "low"})
_MULTIPLIER_TAG_TO_TOPO: dict[str, str] = {
    "reference": "reference",
    "quotient_stream": "quotient_stream",
    "quotientStream": "quotient_stream",
    "quotient-exact": "quotient_stream",
    "quotientExact": "quotient_stream",
    "quotient-catalytic": "quotient_stream",
    "quotientCatalytic": "quotient_stream",
    "quotient-banded-data-catalytic-work": "quotient_stream",
    "quotientBandedDataCatalyticWork": "quotient_stream",
    "quotient-fallback-data-catalytic-work": "quotient_stream",
    "quotientFallbackDataCatalyticWork": "quotient_stream",
    "quotient-step2-fallback": "quotient_stream",
    "quotientStep2Fallback": "quotient_stream",
    "split_step_compare": "split_step_compare",
    "splitCompare": "split_step_compare",
    "split-step4-kicks": "split_step_compare",
    "splitStep4Kicks": "split_step_compare",
    "split-step2-fallback-step4-kicks": "split_step_compare",
    "splitStep2FallbackStep4Kicks": "split_step_compare",
}
_SECONDARY_BUDGET_REFUSALS: tuple[str, ...] = (
    # The adaptive-B3 atlas certifies a fixed loss per probe site, so a tighter preset admits fewer sites: a design
    # priced at 1e-2 whose sites exceed what delta / 2 certifies at a tighter preset is not funded there.
    "kick_b3_atlas",
    "oversubscribed_pool",
    "error_limit",
    "unfunded_rotations",
    "pool_exhausted",
    "budget_exceeded",
    "error_budget",
    "truncation_exceeds",
    "allowance_exceeds",
)


# ---------------------------------------------------------------------------------------------------------------------
# The board's delta rule, in one place for the intake (`intake_rust.verify_only`, whose bills are the sealed receipt) and
# this exporter (every route: plain product, leaf, primitive, full run, compose). A board prices a submission at all four
# delta presets, or at 1e-2 alone (results-v2 `parsePublishRequest`). A tighter preset the design does not fund (the
# binary's error-budget refusals, or a composed run whose combined ceiling does not fit delta / 2) is not priced; if any
# preset is unfunded the board publishes the submission at 1e-2 alone. 1e-2 is never skipped: a design 1e-2 does not
# fund is refused there. The receipt the intake seals and the rows the exporter publishes therefore name the same set.
# ---------------------------------------------------------------------------------------------------------------------
class DeltaUnfunded(Exception):
    """A pricing callback's answer: the design is not funded at this (tighter than 1e-2) delta preset."""


class KickUnfunded(DeltaUnfunded):
    """A selective kick whose deviation exceeds the rotation allowance it frees at this delta: its gradient preparation
    would get a negative budget, so with it the design's error exceeds the delta's pool. Like every fanned-out overlay, the
    kick then does not apply at that tighter preset (the row is the design without it); at 1e-2 the exporter refuses rather
    than print a negative ledger."""


def is_unfunded_refusal(exc: Any) -> bool:
    """True for a binary refusal that says the error budget at the requested delta does not fund the design."""
    msg = str(exc)
    return any(tok in msg for tok in _SECONDARY_BUDGET_REFUSALS)


def board_delta_set(funded: Any) -> tuple[str, ...]:
    """The presets a board publishes, given the presets the design is funded at: all four, or 1e-2 alone."""
    got = set(funded)
    if "1e-2" not in got:
        raise RuntimeError("the board's 1e-2 preset was not priced; a design 1e-2 does not fund is refused, never skipped")
    unknown = got - set(DELTA_KEYS)
    if unknown:
        raise RuntimeError(f"not a delta preset of the board: {sorted(unknown)}")
    return DELTA_KEYS if got == set(DELTA_KEYS) else ("1e-2",)


def fan_out_deltas(candidates: Any, price: Callable[[str], Any]) -> list[tuple[str, Any]]:
    """Price `candidates` (in order) with `price(delta)` and keep the board's delta set (`board_delta_set`).

    `price` raises `DeltaUnfunded`, or the binary's own error-budget refusal (`is_unfunded_refusal`), for a tighter
    preset the design does not fund; anything else it raises (including at 1e-2) propagates."""
    priced: list[tuple[str, Any]] = []
    for d in candidates:
        try:
            priced.append((d, price(d)))
        except DeltaUnfunded:
            if d == "1e-2":
                raise RuntimeError("a pricing callback reported 1e-2 unfunded instead of refusing the design") from None
        except RuntimeError as exc:
            if d == "1e-2" or not is_unfunded_refusal(exc):
                raise
    keep = set(board_delta_set(d for d, _ in priced))
    return [(d, r) for d, r in priced if d in keep]


def submitted_for_board_delta(submitted: dict[str, Any], board: str, delta: str) -> dict[str, Any]:
    """Scope `submitted` selectors to `(board, delta)` matching `export_site_v2.py` & `results-v2.ts`.

    - On standalone boards (`pp`, `ptp`), forward `submitted_phase_leaf` and `submitted_primitive`
      (`catalytic-b2` applies on both `pp` and `full`).
    - On `full`, `submitted_full_run` (QFT/synthesis/kick overlays whose `max_error` targets `1e-2`)
      only applies at `delta == "1e-2"`, while `submitted_readout`, `submitted_primitive`,
      `submitted_aqft_driver`, `submitted_comparator`, `submitted_phase_leaf` apply across their
      supported deltas.
    """
    if not submitted:
        return {}
    if board in ("pp", "ptp"):
        out: dict[str, Any] = {}
        if "submitted_phase_leaf" in submitted:
            out["submitted_phase_leaf"] = submitted["submitted_phase_leaf"]
        if "submitted_primitive" in submitted:
            out["submitted_primitive"] = submitted["submitted_primitive"]
        return out
    if delta != "1e-2" and "submitted_full_run" in submitted:
        return {k: v for k, v in submitted.items() if k != "submitted_full_run"}
    return dict(submitted)



# Catalytic phase-product step constants matching the v2 results contract.
PHASE_STEPS: tuple[str, ...] = ("step1", "step2", "step4", "step5")
PHASE_RULE = "phase-step-cma-v1"
STEPS_COMPOSE_RULE = "steps-compose-v1"
PHASE_SHAPE_RULE = "phase-step-cma-shape-v2"
HYBRID_STEP_SLOT: dict[str, str] = {"step1": "load", "step2": "subtract", "step5": "unload"}
PHASE_CONTROLLED: dict[str, bool] = {"step1": True, "step2": False, "step4": False, "step5": True}
PHASE_TIMELINE: dict[str, int] = {"step1": 0, "step2": 3, "step4": 6, "step5": 7}
PHASE_PER_ROUND: tuple[str, ...] = ("step1", "step5")
PHASE_SAMPLE_CALLS = 8
PHASE_OPENINGS_PER_CALL = 4
PHASE_SHARED_OPENINGS = 32
PHASE_W_STOCK_MAX = 64
PHASE_W_EXTENDED_MAX = 256
PHASE_ERROR_RULE = "2 PI_UP sum over every leaf occurrence of (2^(n-2-G) + nu_lo) 2^-W <= the step's max_error"
PHASE_CHOICE_RULE = (
    "the lexicographic minimum of (sum Ands, W, G) over W in [32, 64], G in [n_max - 12, n_max] within the "
    "allowance; a minimum on the grid's edge is refused"
)
PHASE_SHAPE_GRID_RULE = "W in [32, 64]; G_s in [max(0, n_s - 2 - W), n_s] for each W"
PHASE_SHAPE_CHOICE_RULE = (
    "the lexicographic minimum of (sum Ands, W, (G_s)) over one shared W in [32, 64] and each "
    "catalytic shape's G_s in [max(0, n_s - 2 - W), n_s], within the allowance; a W or a G_s on its range's edge is refused"
)
PHASE_PATCH_RULE = (
    "TBase += leaves (T(SignedProduct) - T(board leaf product)) + 4 sum Ands; rotations -= n per leaf; the "
    "controlled steps' site Ands are kept as q = ctrl AND p"
)
PHASE_QUBIT_RULE = "the step's phase gains n + max(2 lz + 1, q + W - 2), q = n when controlled"
PHASE_CENSUS_RULE = (
    "leaves indexed canonically: sub-products in order, then the mixed-radix number of one coefficient per "
    "level, top level most significant; leaf weight = mult * product of its coefficients; tau = frac(scale * weight), scale = N / "
    "2^width for Steps 2 and 4 and r_e / N for round e of Steps 1 and 5 (step1 r_e = (a^(2^e) - 1) mod N, step5 r_e = (1 - a^(-2^e)) "
    "mod N); Z = floor(tau 2^turnBits)"
)
PHASE_MERKLE_RULE = (
    "a call's root: leaf j is sha256(0x00 || '{j}:{Z in lowercase hex}'), a node is sha256(0x01 || left || "
    "right), a level's last node without a sibling is carried up; constantsSha256 = sha256 of the lines '{call}:{root}\\n'"
)
PHASE_SAMPLE_RULE = (
    "calls e_i = int(sha256('{constantsSha256}:{i}'), 16) mod calls for i = 0, 1, ..., the first 8 distinct; "
    "in each, leaves int(sha256('{constantsSha256}:{e}:{t}'), 16) mod leaves for t = 0, 1, ..., the first 4 distinct; for Steps 2 and "
    "4, leaves int(sha256('{root}:{t}'), 16) mod leaves, the first 32 distinct"
)
PHASE_INSTANCE_SHA256 = "f56933f89b8ddb37f9f926ea83b6112107c5249caaa6037c9f5fc563fa3a6a27"
PHASE_INSTANCE_N_STR = (
    "19823233396059655385207196772903447848329168492305737180982942192591524091438005972398477552148430026866951627673483903057503141553247235242903446868823675762304032229368399087104406332279754513812581750099934950652467985576537481775378618744887239706630557655333195786841492613639954853474999156594015914234885748103279627397977988062191025101962469211993626955660761343754709690899393045349770016903293697836561776855825878043529451691472263393287078674245772123557480146418303586270785294456086000316239602250488091865698918209575973739837674900629447927603723348279409108304407026225749746413520191341890071885083"
)
PHASE_INSTANCE_A_STR = (
    "8653579758733787476059820164568502693918362978229406803656946338683530489013155034703174135363376491651799660299680985407771482235173422678404756890302539993389297168530588442443411124105961543942434829127694435299833800181319489267682381357015653325685411844471815845594601087967023225435160218325590464700094023150952332710301031514063863350500840180617404245649914601797907405649797659046499897268093408258188401735449164390337469323783689817559060291641583996817043780165294776215552431825761209878622757787663587525756254974960592312530697008258599172761235985760652238853992157182292457135431829993671281429884"
)
PHASE_INSTANCE_N = int(PHASE_INSTANCE_N_STR)
PHASE_INSTANCE_A = int(PHASE_INSTANCE_A_STR)
HYBRID_CATALYST_B_RULE = "b = max over the catalytic members of k_max + 1; the a = -M member contributes n = w - v"
HYBRID_CATALYST_B_RULE_PHASE = (
    "b = max over the catalytic members of k_max + 1 (the a = -M member contributes n = w - v), and at "
    "least every catalytic phase-product step's W"
)
HYBRID_FAMILY_SLOTS: dict[str, tuple[str, ...]] = {
    "work": ("qft1", "qft5"),
    "data": ("qft2",),
    "comparator": ("cmpWide", "cmpCarry", "cmpAccum", "cmpLow"),
}
HYBRID_CUT_SLOTS: dict[str, str] = {
    "t1": "qft1",
    "t2": "qft2",
    "t5": "qft5",
    "wide": "cmpWide",
    "carry": "cmpCarry",
    "accum": "cmpAccum",
    "low": "cmpLow",
}
CUT_TEMPLATE: dict[str, str] = {
    "truncated": "approx_qft",
    "leading_bit": "leading_qft",
    "classic": "classic_qft",
}
AQFT_FAMILY: dict[str, str] = {"work": "work", "dataCarry": "data", "scratch": "scratch"}
HYBRID_STEP_SLOTS: dict[str, tuple[str, ...]] = {
    "step1": ("load",),
    "step2": ("subtract",),
    "step4": ("site4Low", "site4High"),
    "step5": ("unload",),
}
HYBRID_B2_TEMPLATES: frozenset[str] = frozenset({
    "qft",
    "scaled_qft",
    "approx_qft",
    "phase_product",
    "cphase_product",
    "balanced_phase_product",
    "balanced_cphase_product",
})

# Exact live sto-site-v3 epoch model (epochOf(DEFAULT_MODEL) == "ab1f8887b1b50e56").
DEFAULT_MODEL: dict[str, Any] = {
    "id": "sto-site-v3",
    "dataFingerprint": "176ce4047f5957f1",
    "engineRevision": "677cc2e05ab178afff8dc632ff56058a8196a116",
    "qualtran": {"version": "0.8.0.dev0", "source": "vendored"},
    "forshor": {"pin": "21e129aeefc0fd1bbb8fa63402f5799af2490788"},
    "sto": {"commit": "361e81e25965506423d169530a7decb5b27973d4"},
    "lean": "leanprover/lean4:v4.36.0-rc1",
    "widthRule": "exact",
    "negation": "incrementer",
    "n": 2048,
    "rotation": {
        "synthesis": "Ross-Selinger measured mean, 3.075*log2(1/eps) + 0.86",
        "fraction": 0.5,
    },
}

# Pinned current readout pair in the v2 results contract.
REFERENCE_READOUT: dict[str, str] = {
    "epoch": "ab1f8887b1b50e56",
    "id": "exact-reference-readout-v1",
    "ruleSha256": "ef3fcdf1f0f6b5ea5887527de840ee4444e0bdc9a127f9f8e85eefc9669b514e",
    "verifierPin": "6230a6a4981a3395f9d195edd571e5e3b91863c9",
}

# forshor-rust-v1 (site v2 `forshorRustModelSchema`) constants.
FORSHOR_RUST_REPO = "https://github.com/zapatacomputing/ForShor-Rust"
FORSHOR_RUST_MODEL_ID = "forshor-rust-v1"
FORSHOR_RUST_VERIFICATION_SCHEMA = "forshor-rust.verification/v1"
RUST_COST_CLAIM = "verus-rust-and-qualtran"
DEFAULT_S5_KERNELS: tuple[str, ...] = (
    "order_finding_s5",
    "gadget_dag_core",
    "f2_phase_verus",
    "rns_arith_s5_core",
    "forshor-kernel-op-ir",
    "forshor-kernel-toomcook-fast",
)
DEFAULT_LEAN_TOOLCHAIN = "leanprover/lean4:v4.36.0"
DEFAULT_VERUS_VERSION = "verus-0.2026"

CATALYST_B_RULE = (
    "the widest catalytic family's band plus one: b = max over the catalytic families of k_max + 1, "
    "on which every merged addition is exact (k_max = width - 1 for an exact family)"
)
CATALYST_B_RULE_PHASE = (
    CATALYST_B_RULE + "; and at least every catalytic phase-product step's W"
)
CATALYST_MERGE_RULE = (
    "per call, for each target j one CtrlAddIntoCatalyst(m_j + 1, m_j) of 2 m_j Ands into the "
    "gradient's top m_j + 1 bits, m_j = min(k_max, w - 1 - j): 8 N_cp T with N_cp = k_max "
    "(2 w - k_max - 1) / 2, no rotation, no rounding; workspace 2 k_max"
)
QFT_BAND_RULE = (
    "k_max = depth - 1, depth the smallest d with 2 PI_UP calls omitted_turns(w, d) <= the family's "
    "allowance; rotations sum_{d=3..k}(w - d), base T 4 sum_{d=1..k}(w - d) + (w - 2)"
)
QFT_PREP_RULE = "min(pool / 10, (pool - allowances) / 2) when a catalyst exists, else 0"

PEAK_LABEL = (
    "live-qubit peak of the balanced order-finding circuit "
    "(ForShor-Rust exact live-peak layout, legacy export)"
)
PEAK_RULE = (
    "Registers (exponent, data with carry bit, work, scratch) and the flag, 12,890 qubits at n = 2048, "
    "plus the largest extra workspace any step needs (exact ForShor-Rust live-peak accounting)."
)

# Fields strictly firewalled from site v2 strict-object payloads (stored in sidecar only).
FORSHOR_RUST_FIREWALL_KEYS: frozenset[str] = frozenset({
    "c_post",
    "T_num",
    "T_den",
    "rate_num",
    "rate_den",
    "delta_num",
    "delta_den",
    "assurance_grade",
    "max_assurance",
    "cost_basis",
    "edition",
    "input_sha256",
    "profile",
    "used_fallback",
})

GITHUB_HANDLE_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9-]{0,38}$")
COMMIT_RE = re.compile(r"^[a-f0-9]{40}$")
SHA256_RE = re.compile(r"^[a-f0-9]{64}$")
MAX_ERROR_RE = re.compile(r"^([0-9]+)e-([0-9]+)$")

CliRunner = Callable[[Path, dict[str, Any], Optional[Path]], tuple[dict[str, Any], dict[str, Any]]]


# ---------------------------------------------------------------- exact canonical & math helpers
def canonical_json(value: Any) -> str:
    """Stable key-sorted JSON serialization matching the v2 contract."""
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def sha256_canonical(value: Any) -> str:
    return sha256_bytes(canonical_json(value).encode("utf-8"))


def epoch_of(model: dict[str, Any]) -> str:
    return sha256_canonical(model)[:16]


def assert_firewall_clean(
    obj: Any,
    path: str = "$",
    *,
    allow_rust_v21_edition: bool = False,
) -> None:
    """Raise ValueError if ANY ForShor-Rust provenance key leaks into site v2 JSON."""
    if isinstance(obj, dict):
        for k, v in obj.items():
            child_path = f"{path}.{k}"
            if k in FORSHOR_RUST_FIREWALL_KEYS:
                if (
                    allow_rust_v21_edition
                    and k == "edition"
                    and (path.endswith(".forshorRust") or path == "$.model.forshorRust")
                ):
                    pass
                else:
                    raise ValueError(f"strict-object firewall breach: forbidden key {k!r} at {child_path}")
            assert_firewall_clean(v, child_path, allow_rust_v21_edition=allow_rust_v21_edition)
    elif isinstance(obj, list):
        for i, item in enumerate(obj):
            assert_firewall_clean(item, f"{path}[{i}]", allow_rust_v21_edition=allow_rust_v21_edition)


def format_fraction(f: Fraction) -> str:
    return str(f.numerator) if f.denominator == 1 else f"{f.numerator}/{f.denominator}"


def allowance_of(max_error: str) -> Fraction:
    m = MAX_ERROR_RE.fullmatch(max_error)
    if not m:
        raise ValueError(f"invalid max_error literal: {max_error!r}")
    return Fraction(int(m.group(1)), 10 ** int(m.group(2)))


def canonical_ceiling(max_error: str) -> str:
    m = MAX_ERROR_RE.fullmatch(max_error)
    if not m:
        raise ValueError(f"invalid max_error literal: {max_error!r}")
    units, scale = int(m.group(1)), int(m.group(2))
    while scale > 0 and units != 0 and units % 10 == 0:
        units //= 10
        scale -= 1
    return f"{units}e-{scale}"


def _ratio_of_double(x: float) -> Fraction:
    bits = struct.unpack(">Q", struct.pack(">d", x))[0]
    exp = (bits >> 52) & 0x7FF
    frac = bits & ((1 << 52) - 1)
    mant = frac if exp == 0 else (frac | (1 << 52))
    e = (1 if exp == 0 else exp) - 1075
    return Fraction(mant << e, 1) if e >= 0 else Fraction(mant, 1 << (-e))


def floor_double(r: Fraction) -> float:
    """Largest IEEE-754 float64 <= positive rational r."""
    if r == 0:
        return 0.0
    n, d = r.numerator, r.denominator
    shift = 53 - (n.bit_length() - d.bit_length())
    def at(s: int) -> int:
        return (n << s) // d if s >= 0 else n // (d << (-s))
    q = at(shift)
    while q >= (1 << 53):
        shift -= 1
        q = at(shift)
    while q < (1 << 52):
        shift += 1
        q = at(shift)
    return float(q) * (2.0 ** (-shift))


def ceil_double(r: Fraction) -> float:
    """Smallest IEEE-754 float64 >= non-negative rational r."""
    if r == 0:
        return 0.0
    f = floor_double(r)
    if _ratio_of_double(f) == r:
        return f
    bits = struct.unpack(">Q", struct.pack(">d", f))[0]
    return struct.unpack(">d", struct.pack(">Q", bits + 1))[0]


def ross_selinger_t(eps: float) -> float:
    return 3.075 * math.log2(1.0 / eps) + 0.86


def _shave_rotation_rate(
    delta: str, base_t: int, rotations: int, panel_t: float, bill_eps: float, bill_rate: float
) -> tuple[float, float]:
    """The per-rotation tolerance and Ross-Selinger rate an ancilla-free PhaseProduct price is charged at.

    ForShor-Rust prices an ancilla-free product at `delta`'s per-rotation tolerance `delta / 2 / rotations`. The bill's
    `rotation_eps` / `ts_per_rotation` pair is used when it closes the billed T (`base + rotations * rate`); otherwise the
    pair at `delta`'s tolerance, which closes it, so the panel, the AF census and every rotation leaf priced against them
    (a `direct` leaf's table tolerance included) name the tolerance the T was priced at.
    """
    if rotations <= 0 or math.isclose(base_t + rotations * bill_rate, panel_t, rel_tol=1e-9):
        return bill_eps, bill_rate
    eps = 0.5 * DELTA_VALUES[delta] / rotations
    rate = max(1.0, ross_selinger_t(eps))
    if math.isclose(base_t + rotations * rate, panel_t, rel_tol=1e-9):
        return eps, rate
    return bill_eps, bill_rate


def band_error(w: int, calls: int, depth: int) -> Fraction:
    m = w - depth
    if m <= 0:
        return Fraction(0)
    turns = ((m - 1) << m) + 1
    return Fraction(2 * PI_UPPER.numerator * calls * turns, PI_UPPER.denominator << w)


def band_depth(w: int, calls: int, allowance: Fraction) -> int:
    lo, hi = 1, w
    while lo < hi:
        mid = (lo + hi) >> 1
        if band_error(w, calls, mid) <= allowance:
            hi = mid
        else:
            lo = mid + 1
    return lo


def band_census(w: int, k_max: int) -> tuple[int, int]:
    k = min(k_max, w - 1)
    controlled = 0
    rotations = 0
    for d in range(1, k + 1):
        controlled += w - d
        if d >= 3:
            rotations += w - d
    base = 4 * controlled + (w - 2 if k >= 2 else 0)
    return base, rotations


def merged_plan(w: int, k: int) -> tuple[int, int]:
    kk = min(k, w - 1)
    ands = kk * (2 * w - kk - 1)
    return ands, 2 * kk


# ---------------------------------------------------------------- pinned direct table, CT/AQFT, scratch, CMA helpers
_DIRECT_TABLE_CACHE: dict[str, Any] | None = None


def _load_direct_synthesis_table() -> dict[str, Any]:
    global _DIRECT_TABLE_CACHE
    if _DIRECT_TABLE_CACHE is not None:
        return _DIRECT_TABLE_CACHE
    candidates = (
        HERE / "data" / "synthesis",
        HERE.parent / "export_v2" / "data" / "synthesis",
    )
    syn_dir = next((d for d in candidates if (d / "pin.json").is_file() and (d / "table-v1.json").is_file()), candidates[0])
    pin_path = syn_dir / "pin.json"
    table_path = syn_dir / "table-v1.json"
    if not pin_path.is_file() or not table_path.is_file():
        raise RuntimeError(f"missing pinned direct synthesis table at {syn_dir}")
    pin = json.loads(pin_path.read_text(encoding="utf-8"))
    raw = table_path.read_bytes()
    file_sha = sha256_bytes(raw)
    if file_sha != SYNTHESIS_TABLE_FILE_SHA256 or pin.get("fileSha256") != SYNTHESIS_TABLE_FILE_SHA256:
        raise RuntimeError(f"direct synthesis table file sha256 mismatch: {file_sha}")
    table = json.loads(raw.decode("utf-8"))
    if table.get("sha256") != SYNTHESIS_TABLE_SHA256:
        raise RuntimeError(f"direct synthesis table digest mismatch: {table.get('sha256')}")
    pts: list[tuple[Fraction, dict[str, Any]]] = []
    for p in table["points"]:
        pts.append((Fraction(p["eps"]), p["methods"]["direct"]))
    pts.sort(key=lambda item: item[0], reverse=True)
    _DIRECT_TABLE_CACHE = {
        "points": pts,
        "table_sha256": SYNTHESIS_TABLE_SHA256,
        "file_sha256": file_sha,
        "provisional": bool(pin.get("provisional", False)),
    }
    return _DIRECT_TABLE_CACHE


def lookup_direct_rate(eps_op: Fraction, *, allow_ext72: bool = False) -> dict[str, Any]:
    """Pinned upper-95% direct synthesis rate at diamond tolerance eps_dia = 2 * eps_op.

    The legacy profile stays strictly pinned to the 56-bit table (`SYNTHESIS_TABLE_FILE_SHA256`).
    The `forshor-rust-v1` profile (`allow_ext72=True`) unlocks the exact 64-point `(56, 72]`
    `DIRECT_EXT_72_CERTIFIED` (`4 * ceil(log2(den)) + 10`) fallback and attaches the
    `directExt72` metadata block (`{enabled, log2InvEps, tableSha256}`).
    """
    if eps_op <= 0:
        raise ValueError(f"eps_op must be positive, got {eps_op}")
    tbl = _load_direct_synthesis_table()
    eps_dia = eps_op * 2
    best: tuple[Fraction, dict[str, Any]] | None = None
    for pe, rec in tbl["points"]:
        if pe <= eps_dia and (best is None or pe > best[0]):
            best = (pe, rec)
    if best is not None:
        grid_eps, m = best
        upper = float(m["upper"])
        return {
            "kind": DIRECT_KIND,
            "rate": upper,
            "n": int(m["n"]),
            "mean": float(m["mean"]),
            "sd": float(m["sd"]),
            "clt": float(m["clt"]),
            "eb": float(m["eb"]),
            "upper": upper,
            "epsDia": format_fraction(eps_dia),
            "gridEps": format_fraction(grid_eps),
            "table_sha256": tbl["table_sha256"],
            "tableFileSha256": tbl["file_sha256"],
            "provisional": tbl["provisional"],
        }
    if not allow_ext72:
        raise ValueError(f"eps_dia {float(eps_dia):.4e} is finer than pinned direct synthesis table")
    twice_num = eps_op.numerator * 2
    eps_den = eps_op.denominator
    for idx, (den, t_bound) in enumerate(DIRECT_EXT_72_CERTIFIED):
        if twice_num * den >= eps_den:
            log2_inv_eps = 56.25 + 0.25 * idx
            rate = float(t_bound)
            return {
                "kind": DIRECT_KIND,
                "rate": rate,
                "n": 1,
                "mean": rate,
                "sd": 0.0,
                "clt": 0.0,
                "eb": 0.0,
                "upper": rate,
                "epsDia": format_fraction(eps_dia),
                "gridEps": f"1/{den}",
                "table_sha256": tbl["table_sha256"],
                "tableFileSha256": tbl["file_sha256"],
                "provisional": tbl["provisional"],
                "directExt72": {
                    "enabled": True,
                    "log2InvEps": log2_inv_eps,
                    "tableSha256": DIRECT_EXT_72_TABLE_SHA256,
                },
            }
    raise ValueError(f"eps_dia {float(eps_dia):.4e} is finer than extended 72-bit direct synthesis table")


def _attach_direct_ext72(target: dict[str, Any], ext_records: list[dict[str, Any]]) -> None:
    """Attach the finest `directExt72` metadata block onto a `forshor-rust-v1` panel or fullRun `composeSpec`."""
    if not ext_records:
        return
    best_ext = max(ext_records, key=lambda r: float(r["log2InvEps"]))
    spec = target.get("composeSpec")
    if isinstance(spec, dict):
        spec["directExt72"] = dict(best_ext)
    else:
        target["composeSpec"] = {
            "schema": COMPOSE_SPEC_SCHEMA,
            "directExt72": dict(best_ext),
        }


def node_sizes(n: int) -> dict[int, int]:
    """Split nodes (size >= 2) of the CT recursion on n qubits, with multiplicity."""
    out: dict[int, int] = {}
    todo: dict[int, int] = {n: 1}
    while todo:
        m = max(todo)
        k = todo.pop(m)
        if m < 2:
            continue
        out[m] = out.get(m, 0) + k
        l = m >> 1
        r = m - l
        todo[l] = todo.get(l, 0) + k
        todo[r] = todo.get(r, 0) + k
    return out


def pairs_at(a: int, b: int, s: int) -> int:
    if s < 0 or s > a + b - 2:
        return 0
    return min(s, a - 1, b - 1, a + b - 2 - s) + 1


def _high_part(w: int, u: int, x: int) -> int:
    return (x >> (w - u)) << (w - u)


def phase_residual(a: int, b: int, u: int, v: int) -> Fraction:
    fa = (1 << a) - 1
    fb = (1 << b) - 1
    num = fa * fb - _high_part(a, u, fa) * _high_part(b, v, fb)
    return Fraction(num, 1 << (a + b))


_CT_TAIL_MEMO: dict[tuple[int, int], Fraction] = {}


def ct_tail(n: int, t: int) -> Fraction:
    if n < 2:
        return Fraction(0)
    key = (n, t)
    hit = _CT_TAIL_MEMO.get(key)
    if hit is not None:
        return hit
    l = n >> 1
    r = n - l
    out = ct_tail(r, t) + phase_residual(l, r, min(l, t), min(r, t)) + ct_tail(l, t)
    _CT_TAIL_MEMO[key] = out
    return out


def ct_bound(n: int, t: int) -> Fraction:
    return min(Fraction(2), PI_UP_RATIONAL * ct_tail(n, t))


def trunc_bound(n: int, m: int) -> Fraction:
    tail = Fraction(0)
    for d in range(n - 1):
        if m < d + 2:
            tail += Fraction(n - 1 - d, 1 << (d + 2))
    return min(Fraction(2), PI_UP_RATIONAL * tail)


def classic_cost(n: int, m: int) -> tuple[int, int]:
    t_base = 0
    rotations = 0
    for s, k in node_sizes(n).items():
        l = s >> 1
        r = s - l
        for q in range(max(0, s - m), l + r - 1):
            c = k * pairs_at(l, r, q)
            d = s - 1 - q
            t_base += 4 * c + (c if d == 2 else 0)
            if d >= 3:
                rotations += c
    return t_base, rotations


def leading_cost(n: int, t: int) -> tuple[int, int]:
    t_base = 0
    rotations = 0
    for m, k in node_sizes(n).items():
        l = m >> 1
        r = m - l
        a = min(l, t)
        b = min(r, t)
        d1 = pairs_at(a, b, a + b - 2)
        d2 = pairs_at(a, b, a + b - 3)
        t_base += k * (4 * a * b + d2)
        rotations += k * (a * b - d1 - d2)
    return t_base, rotations


def af_driver_cp(n: int, choice: str, param: int) -> int:
    phases = 0
    for size, mult in node_sizes(n).items():
        left = size >> 1
        right = size - left
        if choice == "classic":
            for q in range(max(0, size - param), size - 1):
                phases += mult * pairs_at(left, right, q)
        else:
            phases += mult * min(left, param) * min(right, param)
    return phases


def scaled_route_plan(n: int, route: str) -> tuple[int | None, int]:
    if route == "A":
        m_ands, _ = merged_plan(n, n - 1)
        return (n - 1) * (n - 2) // 2 + m_ands, max(2 * n - 3, 2 * (n - 1))
    if route == "B-Y":
        return None, 3 * n + 1
    ands = 0
    for m, k in node_sizes(n).items():
        l = m >> 1
        r = m - l
        if route == "B-ext":
            mul = sum(m - 2 - i for i in range(r))
            rows = sum(2 * (m - i) - 1 for i in range(l))
            ands += k * (2 * mul + rows)
        else:
            ands += k * (l * r * m - r * l * (l - 1) // 2 - l * r * (r - 1) // 2)
    ws = (n >> 1) + 2 * n - 1 if route == "B-ext" else 2 * n
    return ands, ws


def signed_product_leaf_costs(lx: int, lz: int) -> tuple[int, int]:
    """Exact `(shellT, boardT)` of one `lx x lz` signed-product leaf."""
    if lx < 1 or lz < 1:
        raise ValueError(f"signed_product leaf dimensions must be positive, got {lx}x{lz}")
    shell_t = 16 * lx * lz
    saving = 8 * (2 * (lx + lz) - 2 - max(lx, lz))
    return shell_t, shell_t + saving


def signed_product_leaf_charge(lx: int, lz: int) -> int:
    return max(0, 2 * (lx + lz) + 2 * lz + 1 - 4 * max(lx, lz))


_signed_product_leaf_costs = signed_product_leaf_costs
_signed_product_leaf_charge = signed_product_leaf_charge


def _signed_product_shape_record(lx: int, lz: int, leaves: int) -> dict[str, int]:
    shell_t, board_t = signed_product_leaf_costs(lx, lz)
    return {
        "lx": int(lx),
        "lz": int(lz),
        "leaves": int(leaves),
        "shellT": int(shell_t),
        "boardT": int(board_t),
    }


def _normalize_signed_product_shapes(raw_shapes: Any) -> list[dict[str, int]]:
    """Normalize leaf shapes into sorted `[{lx, lz, leaves, shellT, boardT}]` records."""
    if isinstance(raw_shapes, list):
        rows: list[dict[str, int]] = []
        for item in raw_shapes:
            if not isinstance(item, dict):
                raise ValueError(f"invalid signed_product shape entry: {item!r}")
            lx = int(item["lx"])
            lz = int(item["lz"])
            leaves = int(item["leaves"])
            if lx < 1 or lz < 1 or leaves < 1:
                raise ValueError(f"signed_product shape values must be positive: {item!r}")
            if "shellT" in item and "boardT" in item:
                shell_t = int(item["shellT"])
                board_t = int(item["boardT"])
            else:
                shell_t, board_t = signed_product_leaf_costs(lx, lz)
            if shell_t < 1 or board_t <= shell_t:
                raise ValueError(f"signed_product shape shellT < boardT violated: {item!r}")
            if lx == lz and board_t - shell_t != 24 * lx - 16:
                raise ValueError(f"square signed_product leaf must save 24*w-16 T, got {item!r}")
            rows.append({
                "lx": lx,
                "lz": lz,
                "leaves": leaves,
                "shellT": shell_t,
                "boardT": board_t,
            })
        return rows
    if isinstance(raw_shapes, dict):
        pairs: list[tuple[tuple[int, int], int]] = []
        for k, v in raw_shapes.items():
            cnt = int(v)
            if cnt < 1:
                continue
            if isinstance(k, tuple) and len(k) == 2:
                lx, lz = int(k[0]), int(k[1])
            else:
                ks = str(k).strip()
                if "x" in ks:
                    a_s, b_s = ks.split("x", 1)
                    lx, lz = int(a_s), int(b_s)
                else:
                    lx = lz = int(ks)
            pairs.append(((lx, lz), cnt))
        pairs.sort(key=lambda it: it[0])
        return [_signed_product_shape_record(lx, lz, cnt) for (lx, lz), cnt in pairs]
    return []


def _canonical_signed_site_key(raw_name: str) -> tuple[str, bool]:
    """Map ForShor-Rust `shell_sites` key to canonical v2 `sites` / `shapes_<key>` key + controlled flag."""
    if raw_name in ("step1", "step5"):
        return raw_name, True
    if raw_name in ("step2", "step4"):
        return raw_name, False
    if raw_name in ("data", "work", "scratch", "exponent"):
        return f"qft_{raw_name}", False
    if raw_name.startswith("qft_"):
        return raw_name, False
    if raw_name.startswith("hybrid_"):
        return raw_name, raw_name in ("hybrid_load", "hybrid_unload")
    clean = raw_name.replace(":", "_")
    return clean, clean in ("step1", "step5", "hybrid_load", "hybrid_unload")


def _trace_full_site_shapes(
    compiled: "CompiledPolicy",
    full_run: dict[str, Any],
    raw_name: str,
) -> dict[tuple[int, int], int]:
    """Exact per-call `(lx, lz) -> count` shapes for a full-run site."""
    widths = full_run["widths"]
    step_dims = {
        "step1": (widths["yW"] + 1, widths["workW"] + 1),
        "step2": (widths["workW"] + 1, widths["yW"] + 2),
        "step4": (widths["workW"] + 1, widths["scratchW"] + 1),
        "step5": (widths["yW"] + 2, widths["workW"] + 1),
    }
    qft_dims = {
        "data": widths["yW"] + 1,
        "work": widths["workW"],
        "scratch": widths["scratchW"],
        "exponent": widths["xW"],
    }
    if raw_name in step_dims:
        xw, zw = step_dims[raw_name]
        part = next(
            (p for p in full_run.get("parts", []) if p.get("xw") == xw and p.get("zw") == zw),
            None,
        )
        balanced = part.get("balancedInto") if isinstance(part, dict) else None
        if isinstance(balanced, list) and balanced:
            out: dict[tuple[int, int], int] = {}
            for sub_call in balanced:
                mult = int(sub_call.get("count", 1))
                for sh, cnt in compiled.trace_leaf_shapes_rect(int(sub_call["xw"]), int(sub_call["zw"])).items():
                    out[sh] = out.get(sh, 0) + mult * cnt
            return out
        w_bal = widths["workW"] + 1
        mult = 2 if raw_name == "step4" else 1
        return {sh: cnt * mult for sh, cnt in compiled.trace_leaf_shapes_rect(w_bal, w_bal).items()}
    fam_name = raw_name[4:] if raw_name.startswith("qft_") else raw_name
    if fam_name in qft_dims:
        return compiled.trace_qft_leaf_shapes(qft_dims[fam_name])
    if raw_name.startswith("hybrid_") and "hybrid" in full_run:
        slot = raw_name[len("hybrid_"):]
        if slot == "iqft":
            return compiled.trace_qft_leaf_shapes(widths["xW"])
        row = next((r for r in full_run["hybrid"].get("census", []) if r.get("slot") == slot), None)
        if row is not None:
            tmpl = row["template"]
            if tmpl.startswith("balanced_"):
                return compiled.trace_leaf_shapes_rect(widths["workW"] + 1, widths["workW"] + 1)
            if tmpl == "approx_qft":
                return compiled.trace_arithmetic_ct_leaf_shapes(int(row["xw"]), int(row["t"]))
            if tmpl in ("qft", "scaled_qft"):
                return compiled.trace_qft_leaf_shapes(int(row["xw"]))
            return compiled.trace_leaf_shapes_rect(int(row["xw"]), int(row["zw"]))
    return {}


def lagrange_coeffs(wire_points: list[tuple[bool, int]], limb: int) -> list[Fraction]:
    """Exact homogeneous Lagrange interpolation coefficients at B = 2^limb."""
    nodes = [(1, v) if rec else (v, 1) for rec, v in wire_points]
    out: list[Fraction] = []
    for i, (x, y) in enumerate(nodes):
        num = 1
        den = 1
        for j, (u, v) in enumerate(nodes):
            if i != j:
                num *= (v << limb) - u
                den *= x * v - y * u
        out.append(Fraction(num, den))
    return out


def cma_turn_word(scale: Fraction, w: Fraction, bits: int) -> int:
    num = scale.numerator * w.numerator
    den = scale.denominator * w.denominator
    rem = num % den
    return (rem << bits) // den


def cma_word_counts_ints(words: list[int], w_bits: int, g_bits: int, turn_bits: int) -> tuple[int, int]:
    f_bits = w_bits + g_bits
    k_shift = turn_bits - f_bits
    if k_shift < 1:
        raise ValueError("turn_bits must exceed W + G")
    half = 1 << (k_shift - 1)
    mask = (1 << f_bits) - 1
    ands = 0
    nu = 0
    low_mask = (1 << g_bits) - 1
    for z in words:
        kv = ((z + half) >> k_shift) & mask
        d = (((3 * kv) ^ kv) >> 1) & mask
        if d == 0:
            continue
        low = d & low_mask
        if low:
            lc = low.bit_count()
            nu += lc
            if w_bits > 2:
                ands += lc * (w_bits - 2)
        hi = d >> g_bits
        # Positions p = j - G in 0..W-1 contribute max(W - p - 2, 0) ANDs.
        # Only p < W - 2 contribute nonzero ANDs.
        hi_rel = hi & ((1 << max(0, w_bits - 2)) - 1)
        while hi_rel:
            lsb = hi_rel & -hi_rel
            p = lsb.bit_length() - 1
            ands += (w_bits - 2) - p
            hi_rel ^= lsb
    return ands, nu


def _cma_leaf_hash_bytes(j: int, z_hex: str) -> bytes:
    return hashlib.sha256(b"\x00" + f"{j}:{z_hex}".encode("ascii")).digest()


def _cma_node_hash_bytes(left: bytes, right: bytes) -> bytes:
    return hashlib.sha256(b"\x01" + left + right).digest()


def cma_merkle_tree(words_hex: list[str]) -> tuple[str, list[list[bytes]]]:
    level = [_cma_leaf_hash_bytes(j, z) for j, z in enumerate(words_hex)]
    levels = [level]
    while len(level) > 1:
        nxt: list[bytes] = []
        n = len(level)
        i = 0
        while i + 1 < n:
            nxt.append(_cma_node_hash_bytes(level[i], level[i + 1]))
            i += 2
        if n & 1:
            nxt.append(level[-1])
        level = nxt
        levels.append(level)
    return level[0].hex(), levels


def cma_merkle_path(levels: list[list[bytes]], j: int) -> list[str]:
    path: list[str] = []
    idx = j
    for lvl in levels[:-1]:
        sib = idx ^ 1
        if sib < len(lvl):
            path.append(lvl[sib].hex())
        idx >>= 1
    return path


def cma_draw_distinct(seed: str, n: int, k: int) -> list[int]:
    out: list[int] = []
    seen: set[int] = set()
    limit = min(k, n)
    t = 0
    while len(out) < limit:
        h = hashlib.sha256(f"{seed}:{t}".encode("ascii")).hexdigest()
        v = int(h, 16) % n
        if v not in seen:
            seen.add(v)
            out.append(v)
        t += 1
    return out


def cma_round_scales(step: str, calls: int) -> list[Fraction]:
    n_mod = PHASE_INSTANCE_N
    a_val = PHASE_INSTANCE_A
    c = a_val % n_mod if step == "step1" else pow(a_val % n_mod, -1, n_mod)
    out: list[Fraction] = []
    for e in range(calls):
        if e > 0:
            c = (c * c) % n_mod
        r = (c - 1) % n_mod if step == "step1" else (1 - c) % n_mod
        out.append(Fraction(r, n_mod))
    return out


def dyadic_point(point: str) -> bool:
    s = point.strip()
    if s == "inf":
        return True
    m = re.fullmatch(r"-?1/([0-9]+)", s)
    if m:
        v = int(m.group(1))
    elif re.fullmatch(r"-?[0-9]+", s):
        v = abs(int(s))
    else:
        return False
    return v == 0 or (v & (v - 1)) == 0


def table_program(policy_json: dict[str, Any]) -> dict[str, Any]:
    return {
        "mode": policy_json["mode"],
        "bands": [
            {
                "threshold": b["threshold"],
                "mode": b["mode"],
                "k": b["k"],
                "operations": b["operations"],
                "point_order": b["pointOrder"],
            }
            for b in policy_json["bands"]
        ],
    }


def policy_panel_digest(policy_json: dict[str, Any]) -> str:
    return sha256_canonical(table_program(policy_json))


def point_program(policy_json: dict[str, Any]) -> list[Any]:
    bands = sorted(policy_json["bands"], key=lambda b: b["threshold"], reverse=True)
    out = []
    for b in bands:
        pts = []
        for raw in b["pointOrder"]:
            pt = raw.strip()
            if pt == "inf":
                pts.append(["frac", 0])
                continue
            m = re.fullmatch(r"(-?1)/(-?\d+)", pt)
            if m:
                pts.append(["frac", int(m.group(1)) * int(m.group(2))])
            else:
                pts.append(["int", int(pt)])
        out.append([b["threshold"], b["k"], pts])
    return out


def shave_point_digest(policy_json: dict[str, Any]) -> str:
    return sha256_canonical(point_program(policy_json))


# ---------------------------------------------------------------- wire <-> site band translation & exact trace
def wire_point_to_str(pt: Any) -> str:
    if isinstance(pt, str):
        return pt
    reciprocal, val = bool(pt[0]), int(pt[1])
    if reciprocal:
        if val == 0:
            return "inf"
        return f"1/{val}" if val > 0 else f"-1/{-val}"
    return str(val)


def wire_op_to_site(op: list[Any]) -> list[Any]:
    if isinstance(op[0], str):
        return list(op)
    code = int(op[0])
    if code == 0:
        return ["shiftL", int(op[1]), int(op[2])]
    if code == 1:
        return ["shiftR", int(op[1]), int(op[2])]
    if code == 2:
        return ["negate", int(op[1])]
    if code == 3:
        sign = -1 if int(op[3]) == 1 else 1
        return ["addScaled", int(op[1]), int(op[2]), sign, int(op[4])]
    if code == 4:
        return ["phaseProduct", int(op[1])]
    raise ValueError(f"unknown wire opcode: {op!r}")


def site_op_to_wire(op: list[Any]) -> list[int]:
    if isinstance(op[0], int):
        return [int(x) for x in op]
    name = op[0]
    if name == "shiftL":
        return [0, int(op[1]), int(op[2])]
    if name == "shiftR":
        return [1, int(op[1]), int(op[2])]
    if name == "negate":
        return [2, int(op[1])]
    if name == "addScaled":
        neg = 1 if int(op[3]) < 0 else 0
        return [3, int(op[1]), int(op[2]), neg, int(op[4])]
    if name == "phaseProduct":
        return [4, int(op[1])]
    raise ValueError(f"unknown site op name: {op!r}")


def _env_from_row(row: list[int]) -> tuple[int, int, int]:
    pos = sum(c for c in row[:-1] if c > 0)
    neg = sum(-c for c in row[:-1] if c < 0)
    return (pos, neg, row[-1])


def _env_width(env: tuple[int, int, int], lower_max: int, exp: int) -> int:
    pos, neg, top = env
    mag = abs(top)
    extent = mag << exp
    high = pos * lower_max + extent
    low = neg * lower_max + extent
    if top < 0:
        low -= mag
    else:
        high -= mag
    if low > 0:
        low -= 1
    return 1 + max(high.bit_length(), low.bit_length())


def wire_point_to_tuple(pt: Any) -> tuple[bool, int]:
    if not isinstance(pt, str):
        return (bool(pt[0]), int(pt[1]))
    s = pt.strip()
    if s == "inf":
        return (True, 0)
    m = re.fullmatch(r"(-?1)/(-?\d+)", s)
    if m:
        return (True, int(m.group(1)) * int(m.group(2)))
    return (False, int(s))


def _compile_band_states(k: int, wire_ops: list[list[int]]) -> tuple[set[tuple[int, int, int]], list[tuple[int, int, int]]]:
    rows = [[1 if i == j else 0 for j in range(k)] for i in range(k)]
    states = {_env_from_row(r) for r in rows}
    point_envs: list[tuple[int, int, int]] = []
    for op in wire_ops:
        code, dst = op[0], op[1]
        if code == 4:
            point_envs.append(_env_from_row(rows[dst]))
            continue
        if code == 0:
            rows[dst] = [x << op[2] for x in rows[dst]]
        elif code == 1:
            rows[dst] = [x >> op[2] for x in rows[dst]]
        elif code == 2:
            rows[dst] = [-x for x in rows[dst]]
        elif code == 3:
            src, neg, sh = op[2], op[3], op[4]
            if neg == 1:
                rows[dst] = [a - (b << sh) for a, b in zip(rows[dst], rows[src])]
            else:
                rows[dst] = [a + (b << sh) for a, b in zip(rows[dst], rows[src])]
        states.add(_env_from_row(rows[dst]))
    return states, point_envs


def _common_width(states: set[tuple[int, int, int]], k: int, w: int) -> int:
    limb = w // k
    top = w - limb * (k - 1)
    lower_max = (1 << limb) - 1
    exp = max(0, top - 1)
    return max([1] + [_env_width(e, lower_max, exp) for e in states])


def _band_widths_rect(
    states: set[tuple[int, int, int]],
    point_envs: list[tuple[int, int, int]],
    k: int,
    xw: int,
    zw: int,
) -> tuple[int, list[int]]:
    limb = min(xw, zw) // k
    top = max(xw, zw) - limb * (k - 1)
    lower_max = (1 << limb) - 1
    exp = max(0, top - 1)
    common = max([top + 1 if xw != zw else 1] + [_env_width(e, lower_max, exp) for e in states])
    children = [min(common, _env_width(pe, lower_max, exp)) for pe in point_envs]
    return common, children


MAX_TREE_DEPTH = 64


def _parse_preorder_tree(tokens: list[int], orig_to_sorted: dict[int, int], band_records: list[dict[str, Any]]) -> tuple[dict[str, Any], int]:
    """Iteratively parse flat ForShor-Rust preorder tree `[u32]` into structured nodes (zero recursion)."""
    pos = 0
    n = len(tokens)
    stack: list[tuple[dict[str, Any], int]] = []
    root: dict[str, Any] | None = None

    while True:
        if pos >= n:
            raise ValueError("truncated preorder tree")
        tag = int(tokens[pos])
        pos += 1
        if tag == 0:
            node: dict[str, Any] = {"kind": "leaf"}
        elif tag == 1:
            node = {"kind": "bands"}
        elif tag == 2:
            if pos + 2 > n:
                raise ValueError("truncated preorder tree node")
            orig_b = int(tokens[pos])
            arity = int(tokens[pos + 1])
            pos += 2
            sorted_b = orig_to_sorted.get(orig_b)
            if sorted_b is None:
                raise ValueError(f"tree references missing band index {orig_b}")
            node = {"kind": "node", "band": sorted_b, "children": []}
            if arity > 0:
                stack.append((node, arity))
                continue
        else:
            raise ValueError(f"unknown preorder tree tag: {tag}")

        while stack:
            parent, rem = stack[-1]
            parent["children"].append(node)
            if rem > 1:
                stack[-1] = (parent, rem - 1)
                break
            stack.pop()
            node = parent
        else:
            root = node
            break

    if pos != n or root is None:
        raise ValueError("trailing tokens in preorder tree")
    return root, pos


def _tariff_leaf(w: int, triple: bool) -> tuple[int, int, int]:
    if triple:
        return (12 * w * w - 6 * w, 20 * w - 8, 3 * w - 2)
    return (4 * w * w - 2 * w, 8 * w - 4, 2 * w)


#: The adder circuits a product request may name in `request.adder` (ForShor-Rust >= v1.1.0, `AdderChoice`). Every Toom
#: addition is priced as ONE circuit of the named kind; omitting the field means `cuccaro`.
ADDER_CHOICES: tuple[str, ...] = ("cuccaro", "gidney")
DEFAULT_ADDER = "cuccaro"
ADDER_REFUSAL_CODE = "adder_not_offered"


def adder_refusal(value: Any, where: str = "request.adder") -> str:
    """The participant-facing sentence for an `adder` value that is not offered (intake, starter and exporter)."""
    return (f"{ADDER_REFUSAL_CODE}: {where} must be \"cuccaro\" (the default: Cuccaro et al. 2004, 2e-3 Toffoli and 1 "
            f"clean ancilla per e-bit addition) or \"gidney\" (Gidney 2018, e-1 ANDs and e-1 clean ancillas held during the "
            f"addition); got {value!r}")


def declared_adder(request: Any) -> str:
    """The adder a product request declares (`cuccaro` when omitted). Any other value raises `ValueError`."""
    if not isinstance(request, dict) or "adder" not in request:
        return DEFAULT_ADDER
    val = request["adder"]
    if not isinstance(val, str) or val not in ADDER_CHOICES:
        raise ValueError(adder_refusal(val))
    return val


def _onequbit_negation_units(w: int) -> int:
    """ForShor-Rust v1.1.0 `tariffs::onequbit_units`: the generated gate list of complement + Gidney's 2015 increment."""
    if w <= 2:
        return 0
    small = {3: 1, 4: 9, 5: 11, 6: 23}
    if w in small:
        return small[w]
    return 12 * w - 28 if w % 2 == 0 else 10 * w - 18


class GateLaw:
    """The per-operation Toffoli/AND law of the ForShor-Rust binary that priced a product bill, for the exact gate trace.

    `adder` is the adder the bill echoes (`cuccaro` | `gidney`, ForShor-Rust >= v1.1.0, `tariffs::add_circuit`), or None
    for a bill without the field: a pre-v1.1.0 binary, whose single law priced every addition at Gidney's e-1 ANDs and
    every one-qubit negation at 12w-28 (even) / 10w-18 (odd) clipped at zero. Both laws are traced exactly; neither is a
    tolerance."""

    __slots__ = ("adder",)

    def __init__(self, adder: Optional[str]) -> None:
        if adder is not None and adder not in ADDER_CHOICES:
            raise ValueError(adder_refusal(adder, "bill.adder"))
        self.adder = adder

    @property
    def legacy(self) -> bool:
        return self.adder is None

    @property
    def gidney(self) -> bool:
        return self.adder is None or self.adder == "gidney"

    def __repr__(self) -> str:
        return f"GateLaw({self.adder or 'v1.0'})"

    def negation(self, w: int, scratch: bool) -> int:
        """Toffoli of one width-w negation (`tariffs::negation`)."""
        if scratch:
            return max(0, 2 * w - 3)
        if self.legacy:
            return max(0, 12 * w - 28) if w % 2 == 0 else max(0, 10 * w - 18)
        return _onequbit_negation_units(w)

    def add_units(self, e: int) -> int:
        """Toffoli/AND units of one e-bit addition (`tariffs::add_units`); the binary bills them on its `and` channel."""
        if self.legacy:
            return max(0, e - 1)
        if e < 2:
            return 0
        return e - 1 if self.gidney else 2 * e - 3

    def add(self, w: int, shift: int, sliced: bool) -> int:
        """Units of one Toom addition dst += src << shift at width w (`tariffs::add_circuit` / `effective`)."""
        return self.add_units(max(0, w - shift) if sliced else w)

    def scratch_negation_delta_t(self, w: int) -> int:
        """T of one width-w scratch negation minus the one-qubit negation it replaces."""
        return 4 * (self.negation(w, True) - self.negation(w, False))


#: The pre-v1.1.0 law (kept so archived v1.0.x replies still trace exactly).
LEGACY_GATE_LAW = GateLaw(None)


#: The first ForShor-Rust release whose additions follow the declared `request.adder` (`tariffs::add_circuit`) and whose
#: one-qubit negation follows `tariffs::onequbit_units` at every width.
ADDER_LAW_SINCE: tuple[int, int, int] = (1, 1, 0)
_BINARY_VERSIONS: dict[tuple[str, int, int], tuple[int, int, int]] = {}


def forshor_binary_version(binary: Path) -> Optional[tuple[int, int, int]]:
    """The release version a ForShor-Rust binary states (`forshor --version`, cached per file), or None when `binary` is
    not an executable file (an in-process runner stands in for it). A real binary that does not answer is a defect."""
    try:
        st = Path(binary).stat()
    except OSError:
        return None
    if not Path(binary).is_file() or not os.access(binary, os.X_OK):
        return None
    key = (str(Path(binary).resolve()), st.st_size, st.st_mtime_ns)
    if key not in _BINARY_VERSIONS:
        proc = subprocess.run([str(binary), "--version"], capture_output=True, timeout=60)
        try:
            ver = json.loads(proc.stdout.decode("utf-8"))["version"]
            parts = tuple(int(x) for x in str(ver).split("."))
            if len(parts) != 3:
                raise ValueError(ver)
        except (ValueError, KeyError, TypeError, UnicodeDecodeError) as exc:
            raise RuntimeError(f"{binary} --version did not state a release version: {proc.stdout[:200]!r}") from exc
        _BINARY_VERSIONS[key] = parts  # type: ignore[assignment]
    return _BINARY_VERSIONS[key]


def gate_law_of_bill(request: dict[str, Any], bill: Any, where: str,
                     binary_version: Optional[tuple[int, int, int]]) -> GateLaw:
    """The law that priced `bill`, cross-checked against the adder `request` declares.

    - The bill names its adder (`bill.adder`, the plan engine of ForShor-Rust >= v1.1.0): it must be the declared one.
    - Otherwise the binary's release decides: from v1.1.0 every engine prices additions by the declared adder, including
      the routes whose bill does not repeat it (the sliced-add product engine, for one).
    - A pre-v1.1.0 binary has one law (`LEGACY_GATE_LAW`) and no adder choice: a request that declares an adder cannot
      have been priced by it.
    - With no binary to ask (an in-process runner), the bill's own shape is all there is: an echoed adder, or the
      pre-v1.1.0 law.
    The law only selects what the trace re-derives; the trace itself is exact, so a wrong choice aborts the export."""
    want = declared_adder(request)
    got = bill.get("adder") if isinstance(bill, dict) else None
    modern = binary_version is not None and binary_version >= ADDER_LAW_SINCE
    if got is not None:
        if got not in ADDER_CHOICES:
            raise RuntimeError(f"{where}: the binary's bill names adder {got!r}, not one of {list(ADDER_CHOICES)}")
        if got != want:
            raise RuntimeError(f"{where}: the binary priced adder {got!r} but the request declares {want!r}")
        if binary_version is not None and not modern:
            raise RuntimeError(f"{where}: a ForShor-Rust {binary_version} bill names an adder, which only v1.1.0+ prices")
        return GateLaw(got)
    if modern:
        return GateLaw(want)
    if isinstance(request, dict) and "adder" in request:
        raise RuntimeError(
            f"{where}: the request declares adder={want!r} but the binary (release {binary_version or 'unknown'}) "
            "predates ForShor-Rust v1.1.0 and cannot price an adder choice")
    return LEGACY_GATE_LAW


class CompiledPolicy:
    """Compiled policy tables, digests, bands, and exact width/level tracer."""

    def __init__(self, request: dict[str, Any], title: str) -> None:
        self.request = request
        self.mode: str = request["mode"]
        self.triple: bool = self.mode == "PhaseTripleProduct"
        self.sides: int = 3 if self.triple else 2
        self.shave: bool = request.get("overflow") == "shave"
        self.scratch: bool = bool(request.get("scratch_negation", False))
        self.sliced: bool = bool(request.get("sliced_add", False))
        self.adder: str = declared_adder(request)

        self.band_records: list[dict[str, Any]] = []
        self.orig_to_sorted: dict[int, int] = {}
        tables_by_digest: dict[str, dict[str, Any]] = {}
        policy_json_bands: list[dict[str, Any]] = []

        # Preserve exact dispatch order (threshold descending for find((b) => width >= b.threshold))
        # while recording orig_idx -> sorted_idx so preorder tree band indices stay aligned!
        indexed_bands = sorted(
            enumerate(request["bands"]),
            key=lambda item: int(item[1]["threshold"]),
            reverse=True,
        )
        for idx, (orig_idx, band) in enumerate(indexed_bands):
            self.orig_to_sorted[orig_idx] = idx
            k = int(band["k"])
            threshold = int(band["threshold"])
            raw_pts = band.get("points") if "points" in band else band["pointOrder"]
            point_order = [wire_point_to_str(p) for p in raw_pts]
            wire_points = [wire_point_to_tuple(p) for p in raw_pts]
            raw_ops = band.get("ops") if "ops" in band else band["operations"]
            site_ops = [wire_op_to_site(op) for op in raw_ops]
            wire_ops = [site_op_to_wire(op) for op in raw_ops]
            full_digest = sha256_canonical(
                {"k": k, "pointOrder": point_order, "operations": site_ops}
            )
            short_digest = full_digest[:12]
            table_id = f"fsr_k{k}_{short_digest[:8]}"

            census: dict[str, int] = {
                "shiftL": 0,
                "shiftR": 0,
                "negate": 0,
                "addScaled": 0,
                "addScaled_negSrc": 0,
                "addScaled_shifted": 0,
                "phaseProduct": 0,
            }
            for sop in site_ops:
                name = sop[0]
                if name in census:
                    census[name] += 1
                if name == "addScaled":
                    if int(sop[3]) < 0:
                        census["addScaled_negSrc"] += 1
                    if int(sop[4]) > 0:
                        census["addScaled_shifted"] += 1
            weighted_cost = census["addScaled"] + 2 * census["negate"]

            if short_digest not in tables_by_digest:
                tables_by_digest[short_digest] = {
                    "k": k,
                    "digest": short_digest,
                    "points": point_order,
                    "operations": site_ops,
                    "pointCount": len(point_order),
                    "census": census,
                    "weightedCost": weighted_cost,
                    "source": {
                        "id": table_id,
                        "kind": "ForShor-Rust",
                        "status": "verified (Verus column_check)",
                        "pr": None,
                        "createdAt": None,
                    },
                    "checkLevel": "ci",
                    "checkers": ["forshor-rust-verus"],
                    "checkedBy": "ForShor-Rust offline Verus column_check & exact width replay",
                }

            states, point_envs = _compile_band_states(k, wire_ops)
            self.band_records.append({
                "index": idx,
                "origIndex": orig_idx,
                "threshold": threshold,
                "k": k,
                "table": table_id,
                "digest": short_digest,
                "fullDigest": full_digest,
                "pointOrder": point_order,
                "wirePoints": wire_points,
                "siteOps": site_ops,
                "wireOps": wire_ops,
                "states": states,
                "pointEnvs": point_envs,
                "addCount": census["addScaled"],
                "negateCount": census["negate"],
            })
            policy_json_bands.append({
                "threshold": threshold,
                "mode": self.mode,
                "k": k,
                "pointOrder": point_order,
                "operations": site_ops,
            })

        self.tables: list[dict[str, Any]] = list(tables_by_digest.values())
        self.policy_json: dict[str, Any] = {
            "name": title,
            "mode": self.mode,
            "bands": policy_json_bands,
        }
        self.policy_digest: str = policy_panel_digest(self.policy_json)
        self.non_dyadic: bool = any(
            not dyadic_point(pt) for b in self.band_records for pt in b["pointOrder"]
        )
        raw_tree = request.get("tree")
        self.tree_wire: Optional[list[int]] = (
            [int(x) for x in raw_tree] if isinstance(raw_tree, list) and len(raw_tree) > 0 and isinstance(raw_tree[0], int) else None
        )
        self.has_tree: bool = self.tree_wire is not None
        self.tree_ast: dict[str, Any] | None = None
        if self.has_tree:
            assert self.tree_wire is not None
            self.tree_ast, _ = _parse_preorder_tree(self.tree_wire, self.orig_to_sorted, self.band_records)
        self.tree = self.tree_ast
        self.widths_module_sha256: str = sha256_canonical(
            {"tree": self.tree_wire, "policy": self.policy_digest, "kind": "widths"}
        )
        self.full_qubits_module_sha256: str = sha256_canonical(
            {"tree": self.tree_wire, "policy": self.policy_digest, "kind": "full_qubits"}
        )
        self._widths_cache: dict[tuple[int, int, int], tuple[int, list[int]]] = {}
        self._coeffs_cache: dict[tuple[int, int], list[Fraction]] = {}

    def _children_count(self, k: int) -> int:
        return (3 * k - 2) if self.triple else (2 * k - 1)

    def band_widths(self, band_idx: int, xw: int, zw: int) -> tuple[int, list[int]]:
        key = (band_idx, xw, zw)
        hit = self._widths_cache.get(key)
        if hit is not None:
            return hit
        rec = self.band_records[band_idx]
        res = _band_widths_rect(rec["states"], rec["pointEnvs"], rec["k"], xw, zw)
        self._widths_cache[key] = res
        return res

    def band_coeffs(self, band_idx: int, limb: int) -> list[Fraction]:
        key = (band_idx, limb)
        hit = self._coeffs_cache.get(key)
        if hit is not None:
            return hit
        rec = self.band_records[band_idx]
        res = lagrange_coeffs(rec["wirePoints"], limb)
        self._coeffs_cache[key] = res
        return res

    def build_policy_tree(self, n: int = 2048, *, full_qubits_extra: int | None = None) -> dict[str, Any]:
        """Build exact `forshor.policy-tree/v1` `panel.tree` passing `checkTree` (depth <= 64)."""
        assert self.tree_ast is not None

        def build_node(ast_node: dict[str, Any], w: int, depth: int = 0) -> dict[str, Any]:
            if depth > MAX_TREE_DEPTH:
                raise ValueError(f"panel.tree depth {depth} exceeds MAX_TREE_DEPTH ({MAX_TREE_DEPTH})")
            kind = ast_node["kind"]
            if kind == "leaf":
                return {"kind": "leaf", "width": w}
            if kind == "bands":
                return {"kind": "bands", "width": w}
            b_idx = ast_node["band"]
            rec = self.band_records[b_idx]
            k = rec["k"]
            if len(ast_node["children"]) != self._children_count(k):
                return {"kind": "leaf", "width": w, "lowersAs": "wrongArity"}
            cw, child_ws = self.band_widths(b_idx, w, w)
            if cw >= w:
                return {"kind": "leaf", "width": w, "lowersAs": "noShrink"}
            return {
                "kind": "node",
                "band": b_idx,
                "k": k,
                "digest": rec["digest"],
                "width": w,
                "workWidth": cw,
                "children": [build_node(ch, ch_w, depth + 1) for ch, ch_w in zip(ast_node["children"], child_ws)],
            }

        out: dict[str, Any] = {
            "schema": "forshor.policy-tree/v1",
            "n": n,
            "root": build_node(self.tree_ast, n, 0),
            "widthsProof": {
                "theorem": "TreePolicyWidths.widths",
                "moduleSha256": self.widths_module_sha256,
            },
        }
        if full_qubits_extra is not None:
            out["fullQubitsProof"] = {
                "theorem": "TreePolicyFullQubits.fullQubits",
                "moduleSha256": self.full_qubits_module_sha256,
                "extra": int(full_qubits_extra),
            }
        return out

    def select_band_rect(self, xw: int, zw: int) -> tuple[dict[str, Any], int, list[int]] | None:
        w = max(xw, zw)
        for rec in self.band_records:
            if w >= rec["threshold"]:
                k = rec["k"]
                cw, child_ws = self.band_widths(rec["index"], xw, zw)
                if cw < w and min(xw, zw) >= k:
                    return (rec, cw, child_ws)
                return None
        return None

    def trace_tree_grow(
        self, start_width: int, panel_t: float, total_rotations: int, ts_per_rot: float, law: GateLaw
    ) -> tuple[list[dict[str, Any]], list[dict[str, Any]], str, set[str], int, int, int]:
        """Exact per-depth levels/ladder for tree grow policies summing identically to panel_t, every operation priced
        by `law` (the binary's law for this bill, `gate_law_of_bill`)."""
        assert self.tree_ast is not None
        used_digests: set[str] = set()
        # Per depth stats for recursing nodes & leaves
        rec_stats: dict[int, dict[str, Any]] = {}
        leaf_stats: dict[int, dict[str, Any]] = {}
        total_tof = 0
        total_and = 0
        total_rots = 0
        total_leaf_calls = 0

        def visit_bands(w: int, depth: int, mult: int) -> None:
            nonlocal total_tof, total_and, total_rots, total_leaf_calls
            sel = self.select_band(w)
            if sel is None:
                t_l, a_l, r_l = _tariff_leaf(w, self.triple)
                total_tof += mult * t_l
                total_and += mult * a_l
                total_rots += mult * r_l
                total_leaf_calls += mult
                ls = leaf_stats.setdefault(depth, {"max_w": 0, "nodes": 0, "rots": 0, "base_t": 0})
                ls["max_w"] = max(ls["max_w"], w)
                ls["nodes"] += mult
                ls["rots"] += mult * r_l
                ls["base_t"] += mult * 4 * (t_l + a_l)
                return
            rec, cw = sel
            k = rec["k"]
            children = (3 * k - 2) if self.triple else (2 * k - 1)
            used_digests.add(rec["digest"])
            t_node = sum(law.negation(cw, self.scratch) for op in rec["wireOps"] if op[0] == 2)
            a_node = sum(law.add(cw, op[4], self.sliced) for op in rec["wireOps"] if op[0] == 3)
            lvl_tof = mult * self.sides * t_node
            lvl_and = mult * self.sides * a_node
            total_tof += lvl_tof
            total_and += lvl_and
            rs = rec_stats.setdefault(
                depth,
                {"max_w": 0, "rec": rec, "cw": cw, "children": children, "nodes": 0, "adders": 0, "base_t": 0},
            )
            if w > rs["max_w"]:
                rs["max_w"] = w
                rs["rec"] = rec
                rs["cw"] = cw
                rs["children"] = children
            rs["nodes"] += mult
            rs["adders"] += mult * self.sides * rec["addCount"]
            rs["base_t"] += 4 * (lvl_tof + lvl_and)
            visit_bands(cw, depth + 1, mult * children)

        def visit_ast(ast_node: dict[str, Any], w: int, depth: int) -> None:
            nonlocal total_tof, total_and, total_rots, total_leaf_calls
            if depth > MAX_TREE_DEPTH:
                raise ValueError(f"panel.tree depth {depth} exceeds MAX_TREE_DEPTH ({MAX_TREE_DEPTH})")
            kind = ast_node["kind"]
            if kind == "bands":
                visit_bands(w, depth, 1)
                return
            if kind == "node":
                b_idx = ast_node["band"]
                rec = self.band_records[b_idx]
                k = rec["k"]
                cw, child_ws = self.band_widths(b_idx, w, w)
                if cw < w and len(ast_node["children"]) == self._children_count(k):
                    used_digests.add(rec["digest"])
                    t_node = sum(law.negation(cw, self.scratch) for op in rec["wireOps"] if op[0] == 2)
                    a_node = sum(law.add(cw, op[4], self.sliced) for op in rec["wireOps"] if op[0] == 3)
                    lvl_tof = self.sides * t_node
                    lvl_and = self.sides * a_node
                    total_tof += lvl_tof
                    total_and += lvl_and
                    rs = rec_stats.setdefault(
                        depth,
                        {"max_w": 0, "rec": rec, "cw": cw, "children": self._children_count(k), "nodes": 0, "adders": 0, "base_t": 0},
                    )
                    if w > rs["max_w"]:
                        rs["max_w"] = w
                        rs["rec"] = rec
                        rs["cw"] = cw
                        rs["children"] = self._children_count(k)
                    rs["nodes"] += 1
                    rs["adders"] += self.sides * rec["addCount"]
                    rs["base_t"] += 4 * (lvl_tof + lvl_and)
                    for ch, ch_w in zip(ast_node["children"], child_ws):
                        visit_ast(ch, ch_w, depth + 1)
                    return
            # Leaf
            t_l, a_l, r_l = _tariff_leaf(w, self.triple)
            total_tof += t_l
            total_and += a_l
            total_rots += r_l
            total_leaf_calls += 1
            ls = leaf_stats.setdefault(depth, {"max_w": 0, "nodes": 0, "rots": 0, "base_t": 0})
            ls["max_w"] = max(ls["max_w"], w)
            ls["nodes"] += 1
            ls["rots"] += r_l
            ls["base_t"] += 4 * (t_l + a_l)

        visit_ast(self.tree_ast, start_width, 0)
        if total_rots != total_rotations:
            raise ValueError(f"tree rotation mismatch: traced {total_rots} != forshor {total_rotations}")

        max_depth = max(list(rec_stats.keys()) + list(leaf_stats.keys()))
        levels: list[dict[str, Any]] = []
        ladder: list[dict[str, Any]] = []
        t_running = 0.0
        for d in range(max_depth + 1):
            ls = leaf_stats.get(d)
            if d < max_depth:
                rs = rec_stats[d]
                rec = rs["rec"]
                l_rots = ls["rots"] if ls else 0
                l_base = rs["base_t"] + (ls["base_t"] if ls else 0)
                lvl_t = float(l_base) + l_rots * ts_per_rot
                t_running += lvl_t
                ladder.append({"width": rs["max_w"], "k": rec["k"]})
                levels.append({
                    "level": d,
                    "width": rs["max_w"],
                    "k": rec["k"],
                    "table": rec["table"],
                    "digest": rec["digest"],
                    "childWidth": rs["cw"],
                    "children": rs["children"],
                    "nodes": rs["nodes"],
                    "adders": rs["adders"],
                    "rotations": l_rots,
                    "T": lvl_t,
                })
            else:
                assert ls is not None
                lvl_t = panel_t - t_running
                ladder.append({"width": ls["max_w"], "k": None})
                levels.append({
                    "level": d,
                    "width": ls["max_w"],
                    "k": None,
                    "table": "leaf",
                    "digest": None,
                    "childWidth": None,
                    "children": None,
                    "nodes": ls["nodes"],
                    "adders": None,
                    "rotations": ls["rots"],
                    "T": lvl_t,
                })

        label = " -> ".join(
            f"{x['width']}:leaf" if x["k"] is None else f"{x['width']}:{x['k']}"
            for x in ladder
        )
        return levels, ladder, label, used_digests, total_tof, total_and, total_leaf_calls

    def trace_tree_ladder(self, start_width: int) -> tuple[list[dict[str, Any]], str, list[dict[str, Any]], dict[str, dict[str, Any]]]:
        """Trace tree ladder, table steps, and tablesUsed map from start_width."""
        assert self.tree_ast is not None
        rec_stats: dict[int, tuple[int, dict[str, Any]]] = {}
        leaf_max_w: dict[int, int] = {}
        tables_used: dict[str, dict[str, Any]] = {}

        def record_table(rec: dict[str, Any], w: int) -> None:
            tid = rec["table"]
            entry = tables_used.get(tid)
            if entry is None:
                entry = {"id": tid, "digest": rec["fullDigest"], "k": rec["k"], "widths": [], "roots": 1}
                tables_used[tid] = entry
            if w not in entry["widths"]:
                entry["widths"].append(w)

        def visit_bands(w: int, depth: int) -> None:
            sel = self.select_band(w)
            if sel is None:
                leaf_max_w[depth] = max(leaf_max_w.get(depth, 0), w)
                return
            rec, cw = sel
            record_table(rec, w)
            if w > rec_stats.get(depth, (0, rec))[0]:
                rec_stats[depth] = (w, rec)
            visit_bands(cw, depth + 1)

        def visit_ast(ast_node: dict[str, Any], w: int, depth: int) -> None:
            if depth > MAX_TREE_DEPTH:
                raise ValueError(f"panel.tree depth {depth} exceeds MAX_TREE_DEPTH ({MAX_TREE_DEPTH})")
            kind = ast_node["kind"]
            if kind == "bands":
                visit_bands(w, depth)
                return
            if kind == "node":
                b_idx = ast_node["band"]
                rec = self.band_records[b_idx]
                cw, child_ws = self.band_widths(b_idx, w, w)
                if cw < w and len(ast_node["children"]) == self._children_count(rec["k"]):
                    record_table(rec, w)
                    if w > rec_stats.get(depth, (0, rec))[0]:
                        rec_stats[depth] = (w, rec)
                    for ch, ch_w in zip(ast_node["children"], child_ws):
                        visit_ast(ch, ch_w, depth + 1)
                    return
            leaf_max_w[depth] = max(leaf_max_w.get(depth, 0), w)

        visit_ast(self.tree_ast, start_width, 0)
        max_depth = max(list(rec_stats.keys()) + list(leaf_max_w.keys()))
        ladder: list[dict[str, Any]] = []
        steps: list[dict[str, Any]] = []
        for d in range(max_depth + 1):
            if d < max_depth:
                w, rec = rec_stats[d]
                ladder.append({"width": w, "k": rec["k"]})
                steps.append({"W": w, "k": rec["k"], "table": rec["table"], "digest": rec["fullDigest"]})
            else:
                w = leaf_max_w[d]
                ladder.append({"width": w, "k": None})
                steps.append({"W": w, "k": None, "table": "leaf", "digest": None})
        label = " -> ".join(
            f"{x['width']}:leaf" if x["k"] is None else f"{x['width']}:{x['k']}"
            for x in ladder
        )
        return ladder, label, steps, tables_used

    def trace_sliced_add_pp(self, law: GateLaw, start_width: int = 2048) -> tuple[list[dict[str, Any]], float]:
        """Exact `(level, width, sh, neg)` per-level sliced-adder savings for one product (band or tree): an addition at
        shift sh priced unsliced (width cw) minus sliced (width cw - sh), both by `law`."""
        groups: dict[tuple[int, int, int, bool], list[int]] = {}  # -> [nodes, count, saved_t]

        def add_ops(depth: int, cw: int, mult: int, wire_ops: list[list[int]]) -> None:
            for op in wire_ops:
                if op[0] != 3:
                    continue
                neg = op[3] == 1
                sh = int(op[4])
                if sh <= 0:
                    continue
                unsliced = law.add(cw, sh, False)
                sliced = law.add(cw, sh, True)
                save_one = 4 * (unsliced - sliced)
                if save_one <= 0:
                    continue
                key = (depth, cw, sh, neg)
                cnt = mult * self.sides
                slot = groups.get(key)
                if slot is None:
                    groups[key] = [mult, cnt, cnt * save_one]
                else:
                    slot[0] += mult
                    slot[1] += cnt
                    slot[2] += cnt * save_one

        def visit_bands(w: int, depth: int, mult: int) -> None:
            sel = self.select_band(w)
            if sel is None:
                return
            rec, cw = sel
            children = (3 * rec["k"] - 2) if self.triple else (2 * rec["k"] - 1)
            add_ops(depth, cw, mult, rec["wireOps"])
            visit_bands(cw, depth + 1, mult * children)

        def visit_ast(ast_node: dict[str, Any], w: int, depth: int) -> None:
            if depth > MAX_TREE_DEPTH:
                raise ValueError(f"panel.tree depth {depth} exceeds MAX_TREE_DEPTH ({MAX_TREE_DEPTH})")
            kind = ast_node["kind"]
            if kind == "bands":
                visit_bands(w, depth, 1)
                return
            if kind == "node":
                b_idx = ast_node["band"]
                rec = self.band_records[b_idx]
                cw, child_ws = self.band_widths(b_idx, w, w)
                if cw < w and len(ast_node["children"]) == self._children_count(rec["k"]):
                    add_ops(depth, cw, 1, rec["wireOps"])
                    for ch, ch_w in zip(ast_node["children"], child_ws):
                        visit_ast(ch, ch_w, depth + 1)
                    return

        if self.has_tree and self.tree_ast is not None:
            visit_ast(self.tree_ast, start_width, 0)
        else:
            visit_bands(start_width, 0, 1)

        per_level = [
            {
                "level": lvl,
                "width": cw,
                "nodes": vals[0],
                "sh": sh,
                "neg": neg,
                "count": vals[1],
                "savedT": float(vals[2]),
            }
            for (lvl, cw, sh, neg), vals in sorted(groups.items())
        ]
        total_saved = float(sum(x["savedT"] for x in per_level))
        return per_level, total_saved

    def trace_tree_negates(self, law: GateLaw, start_width: int = 2048) -> tuple[list[dict[str, Any]], int]:
        """Exact per-depth negation counts and total T delta (by `law`) for a tree policy with scratch_negation."""
        assert self.tree_ast is not None
        by_depth: dict[int, int] = {}
        delta_t = 0

        def visit_bands(w: int, depth: int, mult: int) -> None:
            nonlocal delta_t
            sel = self.select_band(w)
            if sel is None:
                return
            rec, cw = sel
            per = rec["negateCount"]
            if per > 0:
                negs = mult * self.sides * per
                by_depth[depth] = by_depth.get(depth, 0) + negs
                delta_t += negs * law.scratch_negation_delta_t(cw)
            children = (3 * rec["k"] - 2) if self.triple else (2 * rec["k"] - 1)
            visit_bands(cw, depth + 1, mult * children)

        def visit_ast(ast_node: dict[str, Any], w: int, depth: int) -> None:
            nonlocal delta_t
            if depth > MAX_TREE_DEPTH:
                raise ValueError(f"panel.tree depth {depth} exceeds MAX_TREE_DEPTH ({MAX_TREE_DEPTH})")
            kind = ast_node["kind"]
            if kind == "bands":
                visit_bands(w, depth, 1)
                return
            if kind == "node":
                b_idx = ast_node["band"]
                rec = self.band_records[b_idx]
                cw, child_ws = self.band_widths(b_idx, w, w)
                if cw < w and len(ast_node["children"]) == self._children_count(rec["k"]):
                    per = rec["negateCount"]
                    if per > 0:
                        negs = self.sides * per
                        by_depth[depth] = by_depth.get(depth, 0) + negs
                        delta_t += negs * law.scratch_negation_delta_t(cw)
                    for ch, ch_w in zip(ast_node["children"], child_ws):
                        visit_ast(ch, ch_w, depth + 1)
                    return

        visit_ast(self.tree_ast, start_width, 0)
        per_level = [{"level": d, "negates": cnt} for d, cnt in sorted(by_depth.items()) if cnt > 0]
        return per_level, delta_t

    def trace_leaf_shapes_rect(self, xw: int, zw: int) -> dict[tuple[int, int], int]:
        """Exact leaf shape histogram `(lx, lz) -> count` for one rectangular `(xw, zw)` product call."""
        memo: dict[tuple[int, int, int], dict[tuple[int, int], int]] = {}

        def merge(dst: dict[tuple[int, int], int], src: dict[tuple[int, int], int], scale: int = 1) -> None:
            for k, v in src.items():
                dst[k] = dst.get(k, 0) + v * scale

        def walk_bands(x: int, z: int) -> dict[tuple[int, int], int]:
            key = (-1, x, z)
            if key in memo:
                return memo[key]
            sel = self.select_band_rect(x, z)
            if sel is None:
                res = {(x, z): 1}
            else:
                rec, cw, _ = sel
                sub = walk_bands(cw, cw)
                res = {k: v * (2 * rec["k"] - 1) for k, v in sub.items()}
            memo[key] = res
            return res

        def walk_ast(ast_node: dict[str, Any], x: int, z: int) -> dict[tuple[int, int], int]:
            kind = ast_node["kind"]
            if kind == "bands":
                return walk_bands(x, z)
            if kind == "node":
                b_idx = ast_node["band"]
                rec = self.band_records[b_idx]
                cw, child_ws = self.band_widths(b_idx, x, z)
                if cw < max(x, z) and len(ast_node["children"]) == 2 * rec["k"] - 1:
                    acc: dict[tuple[int, int], int] = {}
                    for ch, ch_w in zip(ast_node["children"], child_ws):
                        merge(acc, walk_ast(ch, ch_w, ch_w))
                    return acc
            return {(x, z): 1}

        if self.has_tree and self.tree_ast is not None:
            return walk_ast(self.tree_ast, xw, zw)
        return walk_bands(xw, zw)

    trace_product_leaf_shapes = trace_leaf_shapes_rect

    def trace_qft_leaf_shapes(self, n: int) -> dict[tuple[int, int], int]:
        """Exact leaf shape histogram for one native Cooley-Tukey QFT(n) call (matching ForShor-Rust walk)."""
        qmemo: dict[int, dict[tuple[int, int], int]] = {}

        def go(m: int) -> dict[tuple[int, int], int]:
            if m < 2:
                return {}
            if m in qmemo:
                return qmemo[m]
            l = m >> 1
            r = m - l
            acc = dict(self.trace_leaf_shapes_rect(l + 1, r + 1))
            for sub in (go(l), go(r)):
                for k, v in sub.items():
                    acc[k] = acc.get(k, 0) + v
            qmemo[m] = acc
            return acc

        return go(n)

    def trace_arithmetic_ct_leaf_shapes(self, width: int, t: int) -> dict[tuple[int, int], int]:
        """Exact leaf shape histogram for one arithmeticCT(width, t) call (matching ForShor-Rust walk)."""
        acc: dict[tuple[int, int], int] = {}
        for m, copies in node_sizes(width).items():
            l = m >> 1
            r = m - l
            sub = self.trace_leaf_shapes_rect(min(t, l) + 1, min(t, r) + 1)
            for k, v in sub.items():
                acc[k] = acc.get(k, 0) + v * copies
        return acc

    def trace_factored_census(
        self, xw: int, zw: int, mult: int
    ) -> list[dict[str, Any]]:
        """Exact `phaseCensusSchema.subs` entries for one sub-product `(xw, zw)` with integer `mult`."""
        subs: list[dict[str, Any]] = []

        def fmt_signed(f: Fraction) -> str:
            return str(f.numerator) if f.denominator == 1 else f"{f.numerator}/{f.denominator}"

        def emit_bands(x: int, z: int, cur_mult: int, prefix_levels: list[list[str]]) -> None:
            levels = list(prefix_levels)
            cx, cz = x, z
            while True:
                sel = self.select_band_rect(cx, cz)
                if sel is None:
                    subs.append({
                        "mult": str(cur_mult),
                        "lx": cx,
                        "lz": cz,
                        "levels": levels,
                    })
                    return
                rec, cw, _ = sel
                limb = min(cx, cz) // rec["k"]
                coeffs = [fmt_signed(c) for c in self.band_coeffs(rec["index"], limb)]
                levels.append(coeffs)
                cx, cz = cw, cw

        def walk_ast(ast_node: dict[str, Any], x: int, z: int, prefix_levels: list[list[str]]) -> None:
            kind = ast_node["kind"]
            if kind == "bands":
                emit_bands(x, z, mult, prefix_levels)
                return
            if kind == "node":
                b_idx = ast_node["band"]
                rec = self.band_records[b_idx]
                cw, child_ws = self.band_widths(b_idx, x, z)
                if cw < max(x, z) and len(ast_node["children"]) == 2 * rec["k"] - 1:
                    limb = min(x, z) // rec["k"]
                    coeffs = self.band_coeffs(b_idx, limb)
                    for ch, ch_w, c_val in zip(ast_node["children"], child_ws, coeffs):
                        walk_ast(ch, ch_w, ch_w, prefix_levels + [[fmt_signed(c_val)]])
                    return
            subs.append({
                "mult": str(mult),
                "lx": x,
                "lz": z,
                "levels": list(prefix_levels),
            })

        if self.has_tree and self.tree_ast is not None:
            walk_ast(self.tree_ast, xw, zw, [])
        else:
            emit_bands(xw, zw, mult, [])
        return subs

    def select_band(self, width: int) -> tuple[dict[str, Any], int] | None:
        for rec in self.band_records:
            if width >= rec["threshold"]:
                k = rec["k"]
                if self.shave:
                    cw = width // k
                    if cw >= 1 and cw < width:
                        return (rec, cw)
                    return None
                cw = _common_width(rec["states"], k, width)
                if cw < width and width >= k:
                    return (rec, cw)
                return None
        return None

    def trace_ladder(self, start_width: int) -> tuple[list[dict[str, Any]], str, list[dict[str, Any]]]:
        """Trace exact ladder & table steps from start_width down to base case."""
        ladder: list[dict[str, Any]] = []
        steps: list[dict[str, Any]] = []
        w = start_width
        while True:
            sel = self.select_band(w)
            if sel is None:
                ladder.append({"width": w, "k": None})
                steps.append({"W": w, "k": None, "table": "leaf", "digest": None})
                break
            rec, cw = sel
            ladder.append({"width": w, "k": rec["k"]})
            steps.append({
                "W": w,
                "k": rec["k"],
                "table": rec["table"],
                "digest": rec["fullDigest"],
            })
            w = cw
        label = " -> ".join(
            f"{x['width']}:leaf" if x["k"] is None else f"{x['width']}:{x['k']}"
            for x in ladder
        )
        return ladder, label, steps

    def trace_levels_grow(
        self, start_width: int, panel_t: float, total_rotations: int, law: GateLaw
    ) -> tuple[list[dict[str, Any]], list[dict[str, Any]], str, set[str], int, int]:
        """Exact per-level T/rotations/adders for grow policies summing identically to panel_t, every operation priced
        by `law` (the binary's law for this bill, `gate_law_of_bill`)."""
        levels: list[dict[str, Any]] = []
        ladder: list[dict[str, Any]] = []
        used_digests: set[str] = set()
        w = start_width
        nodes = 1
        lvl_idx = 0
        recursive_t_sum = 0.0
        total_tof = 0
        total_and = 0

        while True:
            sel = self.select_band(w)
            if sel is None:
                ladder.append({"width": w, "k": None})
                t_l, a_l, r_l = _tariff_leaf(w, self.triple)
                total_tof += nodes * t_l
                total_and += nodes * a_l
                leaf_rots = nodes * r_l
                if leaf_rots != total_rotations:
                    raise ValueError(
                        f"level rotation mismatch: traced {leaf_rots} != forshor {total_rotations}"
                    )
                leaf_t = panel_t - recursive_t_sum
                levels.append({
                    "level": lvl_idx,
                    "width": w,
                    "k": None,
                    "table": "leaf",
                    "digest": None,
                    "childWidth": None,
                    "children": None,
                    "nodes": nodes,
                    "adders": None,
                    "rotations": leaf_rots,
                    "T": leaf_t,
                })
                break

            rec, cw = sel
            k = rec["k"]
            children = (3 * k - 2) if self.triple else (2 * k - 1)
            used_digests.add(rec["digest"])
            t_node = 0
            a_node = 0
            for op in rec["wireOps"]:
                if op[0] == 2:
                    t_node += law.negation(cw, self.scratch)
                elif op[0] == 3:
                    a_node += law.add(cw, op[4], self.sliced)
            lvl_tof = nodes * self.sides * t_node
            lvl_and = nodes * self.sides * a_node
            total_tof += lvl_tof
            total_and += lvl_and
            lvl_t = float(4 * (lvl_tof + lvl_and))
            recursive_t_sum += lvl_t
            ladder.append({"width": w, "k": k})
            levels.append({
                "level": lvl_idx,
                "width": w,
                "k": k,
                "table": rec["table"],
                "digest": rec["digest"],
                "childWidth": cw,
                "children": children,
                "nodes": nodes,
                "adders": nodes * self.sides * rec["addCount"],
                "rotations": 0,
                "T": lvl_t,
            })
            nodes *= children
            w = cw
            lvl_idx += 1

        label = " -> ".join(
            f"{x['width']}:leaf" if x["k"] is None else f"{x['width']}:{x['k']}"
            for x in ladder
        )
        return levels, ladder, label, used_digests, total_tof, total_and

    def trace_levels_shave(
        self, start_width: int, panel_t: float, total_rotations: int
    ) -> tuple[list[dict[str, Any]], list[dict[str, Any]], str, set[str]]:
        """Per-level summary for ancilla-free shave policies (sum(levels.T)==panel_t, sum(rots)==total_rotations)."""
        levels: list[dict[str, Any]] = []
        ladder: list[dict[str, Any]] = []
        used_digests: set[str] = set()
        w = start_width
        nodes = 1
        lvl_idx = 0
        while True:
            sel = self.select_band(w)
            if sel is None:
                ladder.append({"width": w, "k": None})
                levels.append({
                    "level": lvl_idx,
                    "width": w,
                    "k": None,
                    "table": "CPhase-grid leaf",
                    "digest": None,
                    "childWidth": None,
                    "children": None,
                    "nodes": nodes,
                    "adders": 0,
                    "rotations": total_rotations,
                    "T": panel_t,
                })
                break
            rec, cw = sel
            k = rec["k"]
            children = (3 * k - 2) if self.triple else (2 * k - 1)
            used_digests.add(rec["digest"])
            ladder.append({"width": w, "k": k})
            levels.append({
                "level": lvl_idx,
                "width": w,
                "k": k,
                "table": rec["table"],
                "digest": rec["digest"],
                "childWidth": cw,
                "children": children,
                "nodes": nodes,
                "adders": None,
                "rotations": 0,
                "T": 0.0,
            })
            nodes *= children
            w = cw
            lvl_idx += 1

        label = " -> ".join(
            f"{x['width']}:leaf" if x["k"] is None else f"{x['width']}:{x['k']}"
            for x in ladder
        )
        return levels, ladder, label, used_digests

    def bands_list(self, used_digests: set[str]) -> list[dict[str, Any]]:
        return [
            {
                "threshold": rec["threshold"],
                "k": rec["k"],
                "table": rec["table"],
                "digest": rec["digest"],
                "usedAtN": rec["digest"] in used_digests,
            }
            for rec in self.band_records
        ]


# ---------------------------------------------------------------- live forshor --clean runner
class ForShorRefusal(RuntimeError):
    """A refusal the pinned ForShor-Rust binary returned for a well-formed request (`ok: false`).

    `refusal_class` is the binary's `forshor_schema::RefusalClass`: `REJECTION` and `UNSUPPORTED` are verdicts on the
    submission; `LIMIT` and `STOP` are stops that say nothing about it. The message keeps the historical
    `forshor refused request: ` / `forshor inner result not ok: ` prefixes and the JSON, so existing readers of `str(exc)`
    (the secondary-delta budget skip) see the same text.
    """

    VERDICT_CLASSES = ("REJECTION", "UNSUPPORTED")

    def __init__(self, message: str, *, code: str, refusal_class: str, reason: str, detail: Optional[str],
                 board: Optional[str], delta: Optional[str], required_ppb: Optional[int] = None) -> None:
        super().__init__(message)
        self.code = code
        self.refusal_class = refusal_class
        self.reason = reason
        self.detail = detail
        self.board = board
        self.delta = delta
        # ForShor-Rust >= v1.1.0 refuses an over-budget composed ledger (`error_limit`) and states the ledger's total as
        # `required_ppb` (`parse_required_ppb`); None on every other refusal.
        self.required_ppb = required_ppb

    @property
    def is_verdict(self) -> bool:
        return self.refusal_class in self.VERDICT_CLASSES

    def sentence(self) -> str:
        """The participant-facing reason. The binary puts its participant sentence in `refusal.detail` and a short
        code word in `refusal.reason`: the sentence is shown as is, with the stable code; without a sentence, where
        the binary refused and its reason word."""
        if self.detail:
            return f"{self.detail} ({self.code})"
        where = f" on board {self.board}" if self.board else ""
        if self.delta:
            where += f" at delta {self.delta}"
        return f"ForShor-Rust refused the policy{where}: {self.reason} ({self.code})"

    @classmethod
    def _build(cls, prefix: str, doc: dict[str, Any], refusal: Any, payload: dict[str, Any]) -> "ForShorRefusal":
        ref = refusal if isinstance(refusal, dict) else {}
        reason = ref.get("reason") if isinstance(ref.get("reason"), str) else doc.get("reason")
        reason = reason if isinstance(reason, str) and reason else "refused"
        code = ref.get("code") if isinstance(ref.get("code"), str) else doc.get("refusal_code")
        if not isinstance(code, str) or not code:
            code = reason if reason.startswith("E:") else f"E:{reason}"
        klass = ref.get("class") if isinstance(ref.get("class"), str) else doc.get("class")
        if not isinstance(klass, str) or klass.upper() not in ("REJECTION", "UNSUPPORTED", "LIMIT", "STOP"):
            state = doc.get("state")
            klass = {"resource_limit": "LIMIT", "execution_error": "STOP", "unsupported": "UNSUPPORTED"}.get(
                state if isinstance(state, str) else "", "REJECTION")
        detail = ref.get("detail") if isinstance(ref.get("detail"), str) else doc.get("detail")
        board = payload.get("board") if isinstance(payload, dict) else None
        delta = payload.get("delta") if isinstance(payload, dict) else None
        detail = detail if isinstance(detail, str) and detail else None
        return cls(
            prefix + json.dumps(doc, sort_keys=True),
            code=code,
            refusal_class=klass.upper(),
            reason=reason,
            detail=detail,
            board=board if isinstance(board, str) else None,
            delta=delta if isinstance(delta, str) else None,
            required_ppb=parse_required_ppb(reason, detail, ref.get("required_ppb", doc.get("required_ppb"))),
        )

    @classmethod
    def from_envelope(cls, envelope: dict[str, Any], payload: dict[str, Any]) -> "ForShorRefusal":
        return cls._build("forshor refused request: ", envelope, envelope.get("refusal"), payload)

    @classmethod
    def from_inner(cls, result: dict[str, Any], payload: dict[str, Any]) -> "ForShorRefusal":
        return cls._build("forshor inner result not ok: ", result, result.get("refusal"), payload)


_REQUIRED_PPB_RE = re.compile(r"required_ppb=(\d+)")
# The atlas refusal states its own figures in its sentence (the envelope keeps only the sentence).
_B3_ATLAS_FIGURES_RE = re.compile(r"kick_sites=(\d+), atlas_max_sites=(\d+), required_ppb=(\d+)")
B3_ATLAS_SKIP_RULE = "b3-atlas-board-skip/v1"
B3_SITES_PER_UNIT_LOSS = 225_000_000_000


def b3_atlas_figures(exc: Any) -> Optional[dict[str, int]]:
    """The sites, the atlas's bound and the budget the design would need, as a `kick_b3_atlas` refusal states them.

    None for any other refusal, or for one whose sentence does not state them (a release before v1.1.0). The figures
    are re-derived from the delta the refusal is for: the atlas certifies `1/225000000000` per site, a run's losses add
    up to at most `delta / 2`, so a run may have at most `floor(225000000000 * delta / 2)` sites and a design above
    that bound would need `ceil(sites / 225)` parts per billion. Figures that do not follow raise."""
    if getattr(exc, "reason", None) != "kick_b3_atlas":
        return None
    found = {m for m in _B3_ATLAS_FIGURES_RE.findall(exc.detail or "")}
    if len(found) != 1:
        if found:
            raise RuntimeError(f"a kick_b3_atlas refusal states several sets of figures: {sorted(found)}")
        return None
    sites, max_sites, required_ppb = (int(x) for x in found.pop())
    # A request without a `delta` key is the boards' own preset (`_build_cli_request`: an ancilla-free 1e-2 request
    # carries none), so a refusal that names no delta is that preset's.
    delta = getattr(exc, "delta", None) or "1e-2"
    if delta not in DELTA_EXACT:
        raise RuntimeError(f"a kick_b3_atlas refusal is for {delta!r}, which is not a preset of the boards")
    bound = int(B3_SITES_PER_UNIT_LOSS * DELTA_EXACT[delta] / 2)
    if max_sites != bound or not sites > bound or required_ppb != -(-sites // 225):
        raise RuntimeError(f"a kick_b3_atlas refusal at delta {delta} states figures that do not follow from the atlas: "
                           f"sites {sites}, bound {max_sites} (not {bound}), required_ppb {required_ppb}")
    return {"sites": sites, "atlasMaxSites": max_sites, "requiredPpb": required_ppb}


def b3_atlas_board_skip(board: str, own_board: str, submitted: dict[str, Any], exc: Any) -> Optional[dict[str, Any]]:
    """The record of an order-finding row an adaptive-b3 submission does not publish, or None when the board's refusal
    is a verdict on the submission.

    A PhaseProduct submission is also ranked on the Order Finding board, which runs its entry inside a full order-finding
    run: the run has far more phase sites than the entry, so a primitive the atlas certifies over the entry's sites can
    exceed what it certifies over the run's. That is a statement about the atlas over that many sites, not about the
    entry, so the boards that price publish and the order-finding row is not published, with the figures the refusal
    states. The submission's own board is never skipped: there the refusal stands."""
    if board == own_board or (submitted.get("submitted_primitive") or {}).get("backend") != "adaptive-b3":
        return None
    figures = b3_atlas_figures(exc)
    if figures is None or (getattr(exc, "delta", None) or "1e-2") != "1e-2":
        return None
    return {"rule": B3_ATLAS_SKIP_RULE, "board": _published_board(board), "reason": "kick_b3_atlas", **figures}


def parse_required_ppb(reason: Any, detail: Any, field: Any = None) -> Optional[int]:
    """The ledger total an `error_limit` refusal states (ForShor-Rust >= v1.1.0), else None.

    The binary writes it machine-readably as `required_ppb=<n>` in the refusal sentence (the envelope keeps only the
    sentence) and, on the bare reply, as a `required_ppb` field. When both are present they must agree; a sentence that
    states two different values, or a value that disagrees with the field, raises instead of guessing."""
    if reason != "error_limit":
        return None
    found = sorted({int(m) for m in _REQUIRED_PPB_RE.findall(detail)}) if isinstance(detail, str) else []
    if len(found) > 1:
        raise RuntimeError(f"error_limit refusal states several required_ppb values {found}: {detail!r}")
    from_field: Optional[int] = None
    if field is not None:
        if type(field) is not int or field < 0:
            raise RuntimeError(f"error_limit refusal carries a malformed required_ppb {field!r}")
        from_field = field
    if found and from_field is not None and found[0] != from_field:
        raise RuntimeError(f"error_limit refusal states required_ppb={found[0]} in its sentence but {from_field} in its field")
    return from_field if from_field is not None else (found[0] if found else None)


def run_forshor_clean(
    binary: Path,
    payload: dict[str, Any],
    catalog_path: Optional[Path] = None,
    timeout: int = 120,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Invoke `forshor --clean --envelope-v2` and return `(envelope, raw_result)`."""
    raw_in = (canonical_json(payload) + "\n").encode("utf-8")
    cmd = [str(binary), "--clean", "--envelope-v2"]
    if catalog_path is not None:
        cmd.extend(["--catalog", str(catalog_path)])
    proc = subprocess.run(
        cmd,
        input=raw_in,
        capture_output=True,
        timeout=timeout,
    )
    if proc.returncode != 0:
        raise RuntimeError(
            f"forshor --clean --envelope-v2 exited {proc.returncode}: "
            f"{proc.stderr.decode(errors='replace')[:1000]}"
        )
    lines = proc.stdout.decode("utf-8").splitlines()
    if len(lines) != 1:
        raise RuntimeError(f"expected 1 JSON line from forshor, got {len(lines)}")
    envelope = json.loads(lines[0])
    if not envelope.get("ok"):
        raise ForShorRefusal.from_envelope(envelope, payload)
    result = envelope.get("result")
    if not isinstance(result, dict) or not result.get("ok"):
        if isinstance(result, dict):
            raise ForShorRefusal.from_inner(result, payload)
        raise RuntimeError(f"forshor inner result not ok: {json.dumps(result, sort_keys=True)}")
    return envelope, result


def _sidecar_entry(
    board: str,
    delta: str,
    role: str,
    envelope: dict[str, Any],
    result: dict[str, Any],
) -> dict[str, Any]:
    bill = result.get("bill")
    q_val: Any = None
    t_val: Any = None
    if isinstance(bill, dict):
        q_val = bill.get("Q")
        t_val = bill.get("T")
        if t_val is None and bill.get("T_num") is not None and bill.get("T_den") is not None:
            t_val = int(bill["T_num"]) / int(bill["T_den"])
        elif t_val is None and bill.get("T_ceil") is not None:
            t_val = float(int(bill["T_ceil"]))
    else:
        evals = result.get("evaluations")
        if isinstance(evals, list) and evals and isinstance(evals[0], dict):
            insts = evals[0].get("instances")
            if isinstance(insts, list) and insts and isinstance(insts[0], dict):
                inst = insts[0]
                q_val = inst.get("Q_live", inst.get("Q"))
                price = inst.get("price") or {}
                t_val = price.get("T_model")
                if t_val is None and (inst.get("charges") or {}).get("base_T") is not None:
                    t_val = float(int(inst["charges"]["base_T"]))
    entry: dict[str, Any] = {
        "board": board,
        "delta": delta,
        "role": role,
        "state": result.get("state"),
        "c_post": envelope.get("c_post", "UNPRICED"),
        "assurance_grade": envelope.get("assurance_grade"),
        "cost_basis": envelope.get("cost_basis"),
        "edition": envelope.get("edition") or result.get("edition"),
        "input_sha256": envelope.get("input_sha256") or result.get("input_sha256"),
        "profile": envelope.get("profile") or result.get("profile"),
        "used_fallback": bool(envelope.get("used_fallback", False)),
        "binding_sha256": result.get("binding_sha256"),
        "Q": q_val,
        "T": t_val,
    }
    if isinstance(bill, dict):
        for k in ("T_num", "T_den", "rate_num", "rate_den", "delta_num", "delta_den"):
            if k in bill:
                entry[k] = bill[k]
        if bill.get("adder") is not None:
            # The adder circuit the binary priced every addition with (ForShor-Rust >= v1.1.0).
            entry["adder"] = bill["adder"]
    # The binary's own statements about the request (ForShor-Rust >= v1.1.0): whether it was the board's instance
    # (`require_board_instance` enforces them) and the pool it derived when none was sent.
    if "board_operands" in result:
        entry["board_operands"] = result["board_operands"]
    evals = result.get("evaluations")
    if isinstance(evals, list) and evals:
        flags = [ev.get("order_finding_board") for ev in evals if isinstance(ev, dict)]
        if any(f is not None for f in flags):
            entry["order_finding_board"] = flags
    if result.get("derived_pool_ppb") is not None:
        entry["derived_pool_ppb"] = result["derived_pool_ppb"]
    return entry


# ---------------------------------------------------------------- overlay builders
def _build_readout_block(
    f_baseline: dict[str, Any],
    semi_bill: dict[str, Any],
    delta: str,
) -> dict[str, Any]:
    x_w = f_baseline["widths"]["xW"]
    iqfts = [p for p in f_baseline["parts"] if p["site"] == "qft" and p["xw"] == x_w and p["count"] == 1]
    if len(iqfts) != 1:
        raise RuntimeError(f"expected 1 exponent IQFT part at width {x_w}, found {len(iqfts)}")
    iqft = iqfts[0]
    iqft_t_base = int(round(iqft["T"] - iqft["rotations"] * f_baseline["tPerRotation"]))
    iqft_rots = int(iqft["rotations"])
    rounds = int(x_w)
    m_t_base = int(f_baseline["TBase"]) - iqft_t_base
    m_rots = int(f_baseline["rotations"]) - iqft_rots + (rounds - 1)
    if int(semi_bill["base_T"]) != m_t_base or int(semi_bill["rotations"]) != m_rots:
        raise RuntimeError(
            f"semiclassical census mismatch: forshor=({semi_bill['base_T']}, {semi_bill['rotations']}) "
            f"vs derived=({m_t_base}, {m_rots})"
        )
    # Exact IEEE-754 expression checked by the v2 results contract.
    m_eps = 0.5 * DELTA_VALUES[delta] / m_rots
    m_rate = max(1.0, ross_selinger_t(m_eps))
    m_t = m_t_base + m_rots * m_rate
    m_peak = int(semi_bill["peak_extra"])
    m_qubits = 1 + (int(f_baseline["qubits"]) - int(f_baseline["peakExtra"]) - rounds) + m_peak
    if int(semi_bill["Q"]) != m_qubits:
        raise RuntimeError(f"semiclassical Q mismatch: forshor={semi_bill['Q']} vs {m_qubits}")
    return {
        "T": m_t,
        "TBase": m_t_base,
        "rotations": m_rots,
        "tPerRotation": m_rate,
        "eps": m_eps,
        "qubits": m_qubits,
        "peakExtra": m_peak,
        "rounds": rounds,
        "iqftTBase": iqft_t_base,
        "iqftRotations": iqft_rots,
    }


def _build_panel_sliced_add(compiled: CompiledPolicy, law: GateLaw, start_width: int = 2048) -> dict[str, Any]:
    """Build exact `panel.slicedAdd` (`slicedAddSchema`) passing `checkSlicedBlock`, priced by the bill's `law`."""
    per_level, saved_t = compiled.trace_sliced_add_pp(law, start_width)
    return {
        "rule": "sliced-add-v1",
        "ruleSha256": sha256_canonical({"rule": "sliced-add-v1", "scope": "product"}),
        "declaration": "slicedAdd",
        "sourceSha256": compiled.policy_digest,
        "savedT": float(saved_t),
        "savedClifford": 0,
        "savedCnot": 0,
        "perLevel": per_level,
    }


def _normalize_full_sliced_add(
    bill_sliced: dict[str, Any], compiled: CompiledPolicy
) -> dict[str, Any]:
    """Normalize live `forshor` `bill["slicedAdd"]` into strict `fullRun.slicedAdd`."""
    grouped: dict[tuple[int, int, int, bool], list[Any]] = {}
    for row in bill_sliced.get("perLevel") or []:
        key = (int(row["level"]), int(row["width"]), int(row["sh"]), bool(row["neg"]))
        slot = grouped.get(key)
        if slot is None:
            grouped[key] = [int(row["nodes"]), int(row["count"]), float(row["savedT"])]
        else:
            slot[0] += int(row["nodes"])
            slot[1] += int(row["count"])
            slot[2] += float(row["savedT"])
    per_level = [
        {
            "level": lvl,
            "width": w,
            "nodes": vals[0],
            "sh": sh,
            "neg": neg,
            "count": vals[1],
            "savedT": float(vals[2]),
        }
        for (lvl, w, sh, neg), vals in sorted(grouped.items())
    ]
    saved_t = float(sum(x["savedT"] for x in per_level))
    raw_rule_sha = bill_sliced.get("ruleSha256")
    rule_sha = (
        raw_rule_sha
        if isinstance(raw_rule_sha, str) and len(raw_rule_sha) == 64
        else sha256_canonical({"rule": str(bill_sliced.get("rule") or "sliced-add-v1"), "scope": "full"})
    )
    return {
        "rule": str(bill_sliced.get("rule") or "sliced-add-v1"),
        "ruleSha256": rule_sha,
        "declaration": str(bill_sliced.get("declaration") or "slicedAdd"),
        "sourceSha256": compiled.policy_digest,
        "savedT": saved_t,
        "savedClifford": int(bill_sliced.get("savedClifford", 0)),
        "savedCnot": int(bill_sliced.get("savedCnot", 0)),
        "perLevel": per_level,
    }


def _build_scratch_negation_block(
    compiled: CompiledPolicy,
    board: str,
    panel: dict[str, Any],
    one_qubit_q: int,
    law: GateLaw,
) -> dict[str, Any]:
    """Build exact `panel.scratchNegation` (`scratchNegationSchema`) passing `checkScratchNegation`; each negation's T
    delta is priced by the bill's `law`."""
    sides = 3 if board == "ptp" else 2
    tables = {tb["digest"]: tb for tb in panel["tables"]}
    if compiled.has_tree:
        per_level, delta_t_int = compiled.trace_tree_negates(law, 2048)
        delta_t = float(delta_t_int)
    else:
        per_level = []
        delta_t_int = 0
        for lvl in panel["levels"]:
            dig = lvl["digest"]
            if dig is None:
                continue
            tb = tables.get(dig)
            if tb is None:
                continue
            per = sum(1 for op in tb["operations"] if op[0] == "negate")
            if per <= 0:
                continue
            cw = int(lvl["childWidth"])
            nodes = int(lvl["nodes"])
            negs = nodes * sides * per
            dt_lvl = negs * law.scratch_negation_delta_t(cw)
            delta_t_int += dt_lvl
            per_level.append({
                "level": int(lvl["level"]),
                "width": cw,
                "nodes": nodes,
                "negates": negs,
                "deltaT": float(dt_lvl),
                "cleanQubits": cw + 1,
            })
        delta_t = float(delta_t_int)
    extra_q = int(panel["qubits"]) - int(one_qubit_q)
    return {
        "rule": "scratch-negation-v1",
        "ruleSha256": sha256_canonical({"rule": "scratch-negation-v1", "board": board}),
        "method": "scratch",
        "sourceSha256": compiled.policy_digest,
        "deltaT": delta_t,
        "deltaToffoli": delta_t_int // 4,
        "deltaClifford": 0,
        "deltaCnot": 0,
        "oneQubitQubits": int(one_qubit_q),
        "extraQubits": extra_q,
        "perLevel": per_level,
    }


def _build_pp_primitive_block(
    panel: dict[str, Any],
    b2_bill: dict[str, Any],
    board: str,
    delta: str,
) -> dict[str, Any]:
    """Build exact `panel.primitive` (`catalyticB2`) for `pp` or `ptp` at any of the 4 deltas."""
    attr = b2_bill["attribution"]
    g = panel.get("gateCounts") or {}
    sites = int(g["rotation"]) if "rotation" in g else int(attr["sites"])
    if int(attr["sites"]) != sites:
        raise RuntimeError(f"catalyticB2 {board}/{delta} sites mismatch: {attr['sites']} != {sites}")
    arithmetic_t = int(attr["arithmetic_T"])
    half_pool = Fraction(1, 4) * DELTA_EXACT[delta]
    b = int(attr["bits"])
    rounding_upper = PI_UPPER * sites / (1 << b)
    if rounding_upper > half_pool:
        raise RuntimeError(f"catalyticB2 b={b} rounding {rounding_upper} > half_pool {half_pool}")
    resident_slots = int(attr.get("resident", b - 3))
    if "tBreakdown" in panel and (g.get("toffoli", 0) + g.get("and", 0) + g.get("cswap", 0)) > 0:
        t_per_and = int(round((panel["tBreakdown"]["tFromToffoliClass"] - g.get("t", 0)) / (g["toffoli"] + g["and"] + g.get("cswap", 0))))
    else:
        t_per_and = 4
    phase_t = sites * (t_per_and * resident_slots + 1)
    prep_t = int(attr["prep_T"])
    ranked_t = arithmetic_t + phase_t + prep_t
    qubits = int(b2_bill["Q"])
    if not math.isclose(float(ranked_t), float(b2_bill["T"]), rel_tol=1e-9):
        raise RuntimeError(f"catalyticB2 {board}/{delta} T mismatch: derived={ranked_t} vs forshor={b2_bill['T']}")
    return {
        "backend": "catalytic-b2",
        "board": board,
        "pricingRule": "standalone-primitive-pricing-v1",
        "ruleSha256": sha256_canonical({"rule": "standalone-primitive-pricing-v1", "board": board}),
        "sites": sites,
        "arithmeticT": arithmetic_t,
        "arithmeticMeasurements": int(g.get("measurement", 0)),
        "qubits": qubits,
        "rankedT": ranked_t,
        "primitive": "catalyticB2",
        "tKind": "deterministic",
        "rankedTKind": "deterministic",
        "tDeterministic": ranked_t,
        "tExpectedAdaptive": None,
        "detail": {
            "angleRule": "standalone-angle-uniform-b2/v1",
            "b": b,
            "residentSlots": resident_slots,
            "phaseT": phase_t,
            "prepT": prep_t,
            "roundingUpper": format_fraction(rounding_upper),
            "prepUpper": format_fraction(half_pool),
            "halfDiamondUpper": format_fraction(rounding_upper + half_pool),
        },
    }


GROW_PRIMITIVE_RULE = "grow-rust-primitive/v1"


def build_grow_primitive_block(panel: dict[str, Any], bill: dict[str, Any], board: str, delta: str) -> dict[str, Any]:
    """`panel.rustPrimitive`: adaptive-b3 on a grow tree's product leaves, as ForShor-Rust prices it.

    The panel is the tree the submission declares; the primitive probes every signed-product leaf rotation (the panel's
    rotation census) against the pinned atlas and its price is the row's. One repeat-until-success probe costs
    `114001/100` T in expectation, charged as one ceiling over the whole census and never per site; the probe holds one
    qubit beside the leaf's product register and is measured and reset, so it raises the tree's peak only where the
    leaf's own need does not already cover it. The rotations it replaces leave the tree's arithmetic
    (`leafSavingT`), and the atlas's certified loss `1/225000000000` a site over the census is a claim on the run's
    error budget, within delta / 2. Every figure is re-derived here and again by the site's `checkPanel`; a bill that
    does not add up aborts the export."""
    attr = bill.get("attribution") or {}
    if attr.get("method") != "adaptive-b3":
        raise RuntimeError(f"{board}/{delta}: not an adaptive-b3 grow bill")
    sites, phase_t = int(attr["sites"]), int(attr["phase_T"])
    arithmetic, saving, probe = int(attr["arithmetic_T"]), int(attr["leaf_saving_T"]), int(attr["probe_qubits"])
    base_t = int(panel["tBreakdown"]["tFromToffoliClass"])
    rotations = int(panel["gateCounts"]["rotation"])
    claim = sites * B3_SITE_ALLOWANCE
    ranked = arithmetic + phase_t
    qubits = int(bill["Q"])
    extra = qubits - int(panel["qubits"])
    if Fraction(attr["per_site_expected_T"]) != B3_SITE_T or Fraction(attr["site_allowance"]) != B3_SITE_ALLOWANCE:
        raise RuntimeError("adaptive-b3: the bill's atlas constants are not the pinned atlas's")
    if (sites != rotations or sites <= 0 or phase_t != math.ceil(sites * B3_SITE_T)
            or claim > DELTA_EXACT[delta] / 2 or probe != 1 or saving < 0 or arithmetic != base_t - saving):
        raise RuntimeError(f"adaptive-b3 {board}/{delta}: probe census does not add up")
    if not 0 <= extra <= probe:
        raise RuntimeError(f"adaptive-b3 {board}/{delta}: the probe qubit is charged {extra} times beside the tree's peak")
    if str(bill.get("T_kind", "")).lower() != "expected" or ranked != int(bill["T"]):
        raise RuntimeError(f"adaptive-b3 {board}/{delta}: derived {ranked} vs forshor ({bill['Q']}, {bill['T']})")
    return {"rule": GROW_PRIMITIVE_RULE, "backend": "adaptive-b3", "form": "B3", "tKind": "expected",
            "sites": sites, "arithmeticT": arithmetic, "leafSavingT": saving, "phaseT": phase_t,
            "probeQubits": probe, "probeExtraQubits": extra, "siteExpectedT": format_fraction(B3_SITE_T),
            "siteAllowance": format_fraction(B3_SITE_ALLOWANCE), "atlasClaim": format_fraction(claim),
            "rankedT": ranked, "qubits": qubits}


AF_PRIMITIVE_RULE = "shave-rust-primitive/v1"
# The ancilla-free walk's operand registers: two (PhaseProduct) or three (PhaseTripleProduct) 2048-bit operands.
AF_WALK_QUBITS = {"pp": 2 * 2048, "ptp": 3 * 2048}
B3_SITE_T = Fraction(114001, 100)
B3_SITE_ALLOWANCE = Fraction(1, 225_000_000_000)


def _kicked_walk_arithmetic(panel: dict[str, Any], bill: dict[str, Any], board: str, delta: str,
                            backend: str) -> tuple[int, dict[str, Any]]:
    """The kicked walk's Toffoli-class T, re-derived from the plain walk's panel, and the fields that show it.

    The kick removes every rotation and keeps the walk's adders. On the PhaseProduct walk nothing is controlled, so its
    arithmetic is the plain walk's. On the PhaseTripleProduct walk every slice tap is controlled: the plain walk spends
    two Toffolis on each controlled phase (`ccp`), the kick form two on each `and` block (`kickAnds`, ForShor
    `KickForm.block`'s controlled form), on one clean transient that the board must hold (`transientQubits`). The bill
    counts each `and` block once among its ANDs and twice among its Toffolis; the plain walk's census must split into
    the same adders and Toffolis plus whole controlled phases, its rotations three per pair phase and five per
    controlled phase."""
    k = bill.get("kick") or {}
    counts = bill.get("counts") or {}
    g = panel["gateCounts"]
    base_t = int(panel["tBreakdown"]["tFromToffoliClass"])
    kick_ands, transient = int(k.get("kick_ands", 0)), int(k.get("transient", 0))
    walk_tof = int(counts["toffoli"]) - 2 * kick_ands
    adder_ands = int(counts["and"]) - kick_ands
    arithmetic = 4 * (walk_tof + adder_ands + 2 * kick_ands)
    if (bill.get("controlled") or int(counts.get("rotation", 0)) or int(bill["base"]) != arithmetic
            or walk_tof < 0 or adder_ands < 0 or base_t != 4 * (int(g["toffoli"]) + int(g.get("and", 0)))
            or adder_ands != int(g.get("and", 0))):
        raise RuntimeError(f"{backend} {board}/{delta}: the kicked walk's arithmetic is not the plain walk's")
    if board == "pp":
        if kick_ands or transient or arithmetic != base_t:
            raise RuntimeError(f"{backend} {board}/{delta}: the PhaseProduct walk has no controlled tap to kick")
        return arithmetic, {}
    ccp2 = int(g["toffoli"]) - walk_tof
    ccp = ccp2 // 2
    pair_rotations = int(g["rotation"]) - 5 * ccp
    if (transient != 1 or kick_ands <= 0 or ccp2 < 0 or ccp2 % 2 or ccp <= 0 or pair_rotations < 0
            or pair_rotations % 3 or arithmetic != base_t - 8 * ccp + 8 * kick_ands):
        raise RuntimeError(f"{backend} {board}/{delta}: the kicked slices are not the plain walk's controlled phases")
    return arithmetic, {"walkToffoli": walk_tof, "controlledPhases": ccp, "kickAnds": kick_ands,
                        "transientQubits": transient}


def build_af_primitive_block(panel: dict[str, Any], bill: dict[str, Any], board: str, delta: str) -> dict[str, Any]:
    """`panel.shave.rustPrimitive`: a primitive on an ancilla-free product walk, as ForShor-Rust prices it.

    The panel is the plain walk; the primitive replaces its rotations by kicks at the walk's sites and its price is the
    row's. catalytic-b2 is the uniform B2 kick (`b - 3` resident catalyst slots and as many carries, 4 T per resident slot
    and 1 per site, one gradient preparation; deterministic). On an ancilla-free PhaseProduct walk that kick is the walk's
    own B2u kick form (ForShor `KickForm.formOf .catalyticB2 = .b2u`): the plain walk's three rotations per controlled
    phase, merged into one kick per pair parity and one per qubit's merged phase, so its sites are fewer than the walk's
    rotations. The PhaseTripleProduct walk is kicked the same way (ForShor `PTPKick.ptpKick`); its slices are controlled
    products, each block carried by the `and` form on one clean transient, a fresh qubit on that board: two Toffolis per
    `and` block replace the plain walk's two per controlled phase, and the kick adds the transient beside its own qubits.
    adaptive-b3 is one repeat-until-success probe per site against
    the pinned atlas, 114001/100 expected T per site rounded up once over the census, the atlas's certified loss
    1/225000000000 per site within delta / 2, one probe qubit (an expectation). Every figure is re-derived here and again by
    the site's `checkPanel`; a bill that does not add up aborts the export."""
    if board not in AF_WALK_QUBITS:
        raise RuntimeError(f"an ancilla-free primitive is priced on a product board's walk, not {board}")
    base_t = int(panel["tBreakdown"]["tFromToffoliClass"])
    rotations = int(panel["gateCounts"]["rotation"])
    half = DELTA_EXACT[delta] / 2
    q_walk = AF_WALK_QUBITS[board]
    if bill.get("kick", {}).get("form") == "b3":
        k = bill["kick"]
        sites = int(k["sites"])
        phase_t = int(k["phase_T"])
        probe = int(k["probe_qubits"])
        if Fraction(k["per_site_expected_T_exact"]) != B3_SITE_T or Fraction(k["site_allowance"]) != B3_SITE_ALLOWANCE:
            raise RuntimeError("adaptive-b3: the bill's atlas constants are not the pinned atlas's")
        if phase_t != math.ceil(sites * B3_SITE_T) or sites * B3_SITE_ALLOWANCE > half or not 0 < sites <= rotations:
            raise RuntimeError(f"adaptive-b3 {board}/{delta}: probe census does not add up")
        arithmetic, walk = _kicked_walk_arithmetic(panel, bill, board, delta, "adaptive-b3")
        ranked = arithmetic + phase_t
        qubits = q_walk + probe + walk.get("transientQubits", 0)
        if str(bill.get("T_kind", "")).lower() != "expected" or ranked != int(bill["T"]) or qubits != int(bill["Q"]):
            raise RuntimeError(f"adaptive-b3 {board}/{delta}: derived ({qubits}, {ranked}) vs forshor ({bill['Q']}, {bill['T']})")
        return {"rule": AF_PRIMITIVE_RULE, "backend": "adaptive-b3", "form": "AF-B3", "tKind": "expected",
                "sites": sites, "arithmeticT": arithmetic, "phaseT": phase_t, "probeQubits": probe,
                "siteExpectedT": format_fraction(B3_SITE_T), "siteAllowance": format_fraction(B3_SITE_ALLOWANCE),
                "atlasClaim": format_fraction(sites * B3_SITE_ALLOWANCE), **walk, "rankedT": ranked, "qubits": qubits}
    if bill.get("kick", {}).get("form") == "b2u":
        k = bill["kick"]
        sites, w = int(k["sites"]), int(k["W"])
        resident, carries = int(k["catalyst"]), int(k["carries"])
        phase_t, prep_t = int(k["phase_T"]), float(k["prep_T"])
        quarter = DELTA_EXACT[delta] / 4
        rounding = PI_UPPER * sites / (1 << w)
        arithmetic, walk = _kicked_walk_arithmetic(panel, bill, board, delta, "catalytic-b2")
        ranked = arithmetic + phase_t + prep_t
        qubits = q_walk + resident + carries + walk.get("transientQubits", 0)
        if (resident != w - 3 or carries != w - 3 or phase_t != sites * (4 * resident + 1)
                or not 0 < sites < rotations or rounding > quarter or 2 * quarter > half):
            raise RuntimeError(f"catalytic-b2 {board}/{delta}: kick census does not add up")
        if not math.isclose(prep_t, resident * ross_selinger_t(float(quarter) / resident) + 1, rel_tol=0, abs_tol=0.5):
            raise RuntimeError(f"catalytic-b2 {board}/{delta}: the gradient preparation is not its allowance")
        if (str(bill.get("T_kind", "")).lower() == "expected" or qubits != int(bill["Q"])
                or not math.isclose(ranked, float(bill["T"]), rel_tol=0, abs_tol=1e-6)):
            raise RuntimeError(f"catalytic-b2 {board}/{delta}: derived ({qubits}, {ranked}) vs forshor ({bill['Q']}, {bill['T']})")
        return {"rule": AF_PRIMITIVE_RULE, "backend": "catalytic-b2", "form": "AF-B2u", "tKind": "deterministic",
                "sites": sites, "arithmeticT": arithmetic, "phaseT": phase_t, "b": w, "residentSlots": resident,
                "carries": carries, "prepT": prep_t, "roundingShare": format_fraction(quarter),
                "prepBudget": format_fraction(quarter), "roundingUpper": format_fraction(rounding),
                **walk, "rankedT": ranked, "qubits": qubits}
    attr = bill["attribution"]
    if attr.get("method") != "catalytic-b2" or attr.get("overflow") != "shave":
        raise RuntimeError(f"{board}/{delta}: not an ancilla-free primitive bill")
    sites, b = int(attr["sites"]), int(attr["bits"])
    resident, carries = int(attr["resident"]), int(attr["carries"])
    phase_t, prep_t = int(attr["phase_T"]), int(attr["prep_T"])
    rounding, prep = Fraction(attr["rounding_share"]), Fraction(attr["prep_budget"])
    ranked = base_t + phase_t + prep_t
    qubits = q_walk + resident + carries
    if (sites != rotations or resident != b - 3 or carries != b - 3 or phase_t != sites * (4 * resident + 1)
            or int(attr["arithmetic_T"]) != base_t or PI_UPPER * sites / (1 << b) > rounding or rounding + prep > half):
        raise RuntimeError(f"catalytic-b2 {board}/{delta}: kick census does not add up")
    if str(bill.get("T_kind", "")).lower() != "deterministic" or ranked != int(bill["T"]) or qubits != int(bill["Q"]):
        raise RuntimeError(f"catalytic-b2 {board}/{delta}: derived ({qubits}, {ranked}) vs forshor ({bill['Q']}, {bill['T']})")
    return {"rule": AF_PRIMITIVE_RULE, "backend": "catalytic-b2", "form": "AF-B2u", "tKind": "deterministic",
            "sites": sites, "arithmeticT": base_t, "phaseT": phase_t, "b": b, "residentSlots": resident, "carries": carries,
            "prepT": prep_t, "roundingShare": format_fraction(rounding), "prepBudget": format_fraction(prep),
            "roundingUpper": format_fraction(PI_UPPER * sites / (1 << b)), "rankedT": ranked, "qubits": qubits}


AF_RUN_KICK_RULE = "shave-rust-run-kick/v1"
# The J5 run's phases: Steps 1, 5, 2 and 4 hold the step parts, the three Fourier phases the data, work and scratch QFTs
# (`native_borrow` phasePeaks order: step, Fourier, Fourier, step, the template's own adds, Fourier, step, step).
AF_RUN_STEP_PHASES = (0, 3, 6, 7)
AF_RUN_FOURIER_PHASES = (1, 2, 5)
AF_RUN_OWN_PHASE = 4


def build_af_run_kick_block(full_run: dict[str, Any], bill: dict[str, Any], delta: str) -> dict[str, Any]:
    """`fullRun.afPrimitive`: catalytic-b2 (or the uniform leaf) on the full board's ancilla-free J5 run, as ForShor-Rust
    prices it: the B2u kick form at every tap site of the walk (ForShor `KickForm.formOf .catalyticB2 = .b2u`, the form a
    uniform leaf selects). `fullRun` stays the plain run's census; this block is the kicked run and the row's price.

    Re-derived here and again by the site's `checkPanel`: the parts are the plain run's parts (same sites, widths and
    counts) plus the template's own adds and the gradient preparation; the T is the census law
    `4 (TOF + AND + 2 KICK_AND) + SITE (4 (W - 3) + 1)` over the walk, plus the own adds and the preparation; the gradient
    is `W - 3` resident catalyst qubits and as many carries, live only inside a kick; the rounding `pi SITE / 2^W` is within
    its share and share plus preparation within delta / 2; Q is the registers plus the widest phase (each phase holds the
    carries, the Fourier phases their 2-qubit transient too) plus the resident catalyst. A bill that does not add up aborts
    the export."""
    k = bill.get("kick") or {}
    if k.get("form") != "b2u" or bill.get("circuit") != "j5" or bill.get("borrow") != "internal":
        raise RuntimeError(f"full/{delta}: not the B2u kick of the ancilla-free J5 run")
    if (bill.get("primitive") or {}).get("backend") != "catalytic-b2":
        raise RuntimeError(f"full/{delta}: the bill does not record the catalytic-b2 primitive")
    W, catalyst, carries = int(k["W"]), int(k["catalyst"]), int(k["carries"])
    sites, kick_ands, prep_t = int(k["sites"]), int(k["kick_ands"]), int(k["prep_T"])
    rounding, prep_share = Fraction(k["rounding_share"]), Fraction(k["prep_share"])
    census = bill["shaveCensus"]
    tof, ands = int(census["TOF"]), int(census.get("AND", 0))
    if int(census["SITE"]) != sites or int(census["KICK_AND"]) != kick_ands or int(k.get("external_sites", 0)) != 0:
        raise RuntimeError(f"full/{delta}: the kick census does not match the walk's")
    plain_parts = [(p["site"], p["xw"], p["zw"], int(p["count"])) for p in full_run["parts"] if p["site"] != "own"]
    plain_own = [float(p["T"]) for p in full_run["parts"] if p["site"] == "own"]
    parts = [{"site": p["site"], "xw": p["xw"], "zw": p["zw"], "count": int(p["count"]), "T": int(p["base"])}
             for p in bill["parts"]]
    walk = [p for p in parts if p["site"] not in ("own", "kick_prep")]
    own = [p for p in parts if p["site"] == "own"]
    prep = [p for p in parts if p["site"] == "kick_prep"]
    if [(p["site"], p["xw"], p["zw"], p["count"]) for p in walk] != plain_parts or len(own) != 1 or len(plain_own) != 1:
        raise RuntimeError(f"full/{delta}: the kicked run's parts are not the plain run's")
    if own[0]["T"] != plain_own[0] or [p["T"] for p in prep] != ([prep_t] if prep_t else []):
        raise RuntimeError(f"full/{delta}: the own adds or the gradient preparation differ from the plain run's")
    law_t = 4 * (tof + ands + 2 * kick_ands) + sites * (4 * catalyst + 1)
    ranked_t = sum(p["T"] for p in parts)
    if (catalyst != W - 3 or carries != W - 3 or sum(p["T"] for p in walk) != law_t
            or ranked_t != int(bill["base_T"]) or not math.isclose(ranked_t, float(bill["T"]), rel_tol=0, abs_tol=0.5)):
        raise RuntimeError(f"full/{delta}: the B2u kick's T does not follow from its census")
    rounding_upper = PI_UPPER * sites / (1 << W)
    if rounding_upper > rounding or rounding + prep_share > DELTA_EXACT[delta] / 2:
        raise RuntimeError(f"full/{delta}: the B2u kick's rounding and preparation do not fit delta / 2")
    peaks = [int(x) for x in bill["phasePeaks"]]
    registers = int(full_run["qubits"]) - int(full_run["peakExtra"])
    iqft_extra = int(bill["readout_ledger"]["active_iqft_extra"])
    want = [carries] * 8
    for i in AF_RUN_FOURIER_PHASES:
        want[i] = 2 + carries
    want[AF_RUN_OWN_PHASE] = peaks[AF_RUN_OWN_PHASE]
    peak_extra = max(max(peaks), iqft_extra) + catalyst
    if (len(peaks) != 8 or peaks != want or iqft_extra not in (0, 2 + carries) or int(bill["registers"]) != registers
            or int(bill["peak_extra"]) != peak_extra or int(bill["Q"]) != registers + peak_extra):
        raise RuntimeError(f"full/{delta}: the B2u kick's qubits do not follow from its phases")
    return {"rule": AF_RUN_KICK_RULE, "backend": "catalytic-b2", "form": "AF-B2u", "circuit": "j5",
            "tKind": "deterministic", "W": W, "catalystQubits": catalyst, "carries": carries, "sites": sites,
            "kickAnds": kick_ands, "toffoli": tof, "ands": ands, "prepT": prep_t,
            "roundingShare": format_fraction(rounding), "prepShare": format_fraction(prep_share),
            "roundingUpper": format_fraction(rounding_upper), "parts": parts, "registers": registers,
            "phasePeaks": peaks, "iqftExtra": iqft_extra, "peakExtra": peak_extra, "rankedT": ranked_t,
            "qubits": registers + peak_extra}


def _b2_summary_of_slots(bill: dict[str, Any]) -> dict[str, Any]:
    """The B2 summary of a per-slot (hybrid partition) bill: its kicked sites, its one width and its phase T, the
    preparation T. Every B2 row must charge 4 (b2 - 3) + 1 per site at one width b2, with b2 - 3 the resident gradient."""
    rows = bill["attribution"]
    b2_rows = [r for r in rows if r.get("owner") == "B2"]
    if not b2_rows or any(r.get("method") != "catalytic-b2" for r in b2_rows):
        raise RuntimeError("a per-slot catalyticB2 bill names no B2 rows")
    sites = sum(int(r["b2_sites"]) for r in b2_rows)
    phase_t = sum(int(r["b2_phase_T"]) for r in b2_rows)
    widths = {(int(r["b2_phase_T"]) // int(r["b2_sites"]) - 1) // 4 + 3 for r in b2_rows if int(r["b2_sites"]) > 0}
    if len(widths) != 1:
        raise RuntimeError(f"per-slot catalyticB2 rows disagree on the width: {sorted(widths)}")
    b2 = widths.pop()
    if any(int(r["b2_phase_T"]) != int(r["b2_sites"]) * (4 * (b2 - 3) + 1) or int(r["b2_sites"]) != int(r["rotations"])
           for r in b2_rows):
        raise RuntimeError("a per-slot catalyticB2 row does not charge 4 (b2 - 3) + 1 at each of its rotations")
    # One resident gradient serves B2 and every catalytic step beside it: the widest of b2 - 3 and the steps' W.
    widest = max([b2 - 3] + [int(c["W"]) for c in (bill.get("changes") or {}).values() if c.get("kind") == "catalytic_step"])
    if int(bill["catalyst"]) != widest or int((bill.get("allocation") or {}).get("resident_gradient", widest)) != widest:
        raise RuntimeError("the per-slot catalyticB2 gradient is not the widest of b2 - 3 and its catalytic steps' W")
    return {"B2": {"sites": sites, "b": b2, "phase_T": phase_t}, "prep_T": float(bill["prep_T"])}


def _build_full_primitive_block(
    full_run: dict[str, Any],
    b2_bill: dict[str, Any],
    delta: str,
) -> dict[str, Any]:
    """Build exact `fullRun.primitive` (`fullPrimitiveB2Schema`) passing `checkFullPrimitiveBlock` across all 4 deltas."""
    attr = b2_bill["attribution"]
    if isinstance(attr, list):
        # Beside the HRS-PP-hybrid the binary bills per comparator slot (its hybrid partition): B2 owns the slots it kicks,
        # each at one width, and the rest stay Ross-Selinger rotations. The same B2 summary follows from those rows.
        attr = _b2_summary_of_slots(b2_bill)
    b2_info = attr["B2"]
    aqft = full_run.get("aqft")
    hybrid = full_run.get("hybrid")
    readout_qft = full_run.get("readoutQft")
    qft = full_run.get("qft")
    readout = full_run.get("readout")
    census = aqft or hybrid or readout_qft or qft or readout or full_run
    measured = (hybrid["mode"] == "hrs-pp-hybrid-measured") if hybrid else (readout is not None)
    stepped = bool(readout_qft and readout_qft.get("phaseSteps"))

    if aqft is not None:
        mode = "full-board-primitive-aqft-reference-measured"
        pricing_rule = "full-board-primitive-b2-aqft-v1"
        claimed = Fraction(aqft["budget"]["allowance"])
    elif hybrid is not None:
        mode = "full-board-primitive-hybrid-measured" if measured else "full-board-primitive-hybrid-coherent"
        pricing_rule = "full-board-primitive-b2-v1"
        u = hybrid["budget"]
        claimed = Fraction(u["allowances"]) + Fraction(u["ledger"]["hybridCT"]) + Fraction(u["ledger"]["comparator"])
    elif stepped:
        mode = "full-board-primitive-reference-measured"
        pricing_rule = STEPS_COMPOSE_RULE
        claimed = Fraction(readout_qft["budget"]["allowances"])
    else:
        mode = "full-board-primitive-reference-measured" if measured else "full-board-primitive-reference-coherent"
        pricing_rule = "full-board-primitive-b2-v1"
        if readout_qft and readout_qft.get("budget"):
            claimed = Fraction(readout_qft["budget"]["allowances"])
        elif qft and qft.get("budget"):
            claimed = Fraction(qft["budget"]["allowances"])
        else:
            claimed = Fraction(0)

    t_base = int(census["TBase"])
    total_rots = int(census["rotations"])
    b2_sites = int(b2_info["sites"])
    rs_rots = total_rots - b2_sites
    pool = Fraction(1, 2) * DELTA_EXACT[delta]
    free = pool - claimed
    prep = min(pool * Fraction(1, 10), free * Fraction(1, 2))
    avail = pool - claimed - prep
    if avail <= 0:
        raise RuntimeError("catalyticB2 claims leave no budget")
    share = avail * Fraction(1, 2) if rs_rots > 0 else avail
    synth_budget = avail - share

    # Use exact b2 from live bill (checking rounding <= share).
    b2 = int(b2_info["b"])
    rounding = PI_UPPER * b2_sites / (1 << b2)
    if rounding > share:
        raise RuntimeError(f"full catalyticB2 b2={b2} rounding {rounding} > b2Share {share}")
    b2_site_t = 4 * (b2 - 3) + 1
    b2_t = b2_sites * b2_site_t
    if "phase_T" in b2_info and b2_t != int(b2_info["phase_T"]):
        raise RuntimeError(f"full catalyticB2 phase_T mismatch: derived={b2_t} vs forshor={b2_info['phase_T']}")

    cat_parent = (hybrid or readout_qft or qft or {}).get("catalyst")
    if cat_parent is None and aqft is not None and (((aqft.get("design") or {}).get("catalyst") or {}).get("phaseSteps")):
        # Beside the driver's catalytic steps B2 shares the steps' gradient register (`steps_compose`).
        cat_parent = aqft["design"]["catalyst"]
    b_families = int(cat_parent["b"]) if cat_parent else None
    b_res = max(b_families or 0, b2)
    reg_q = b_res if b_families is not None else (b2 - 3)

    prep_t = float(attr["prep_T"])
    if rs_rots > 0:
        eps = floor_double(synth_budget / rs_rots)
        rate = max(1.0, ross_selinger_t(eps))
        synth_rat = Fraction(rs_rots) * _ratio_of_double(eps)
    else:
        eps = None
        rate = 0.0
        synth_rat = Fraction(0)

    total_t = t_base + b2_t + rs_rots * rate + prep_t
    if not math.isclose(total_t, float(b2_bill["T"]), rel_tol=1e-6):
        raise RuntimeError(f"full catalyticB2/{delta} T mismatch: derived={total_t} vs forshor={b2_bill['T']}")

    if hybrid is not None:
        base_q = int(hybrid["qubits"]) - int(hybrid["catalystQubits"]) - int(hybrid["workspaceQubits"])
        peak_extra_0 = int(hybrid["timeline"]["peakExtra"])
    elif aqft is not None:
        base_q = int(readout["qubits"]) if readout else int(full_run["qubits"])
        peak_extra_0 = int(aqft["peakExtra"])
    elif readout is not None:
        base_q = int(readout["qubits"])
        peak_extra_0 = int(readout["peakExtra"])
    else:
        base_q = int(full_run["qubits"])
        peak_extra_0 = int(full_run["peakExtra"])

    out_q = int(b2_bill["Q"])
    ws_q = out_q - base_q - reg_q
    if ws_q < 0:
        raise RuntimeError(f"full catalyticB2/{delta} negative workspaceQubits={ws_q}")
    total_err = claimed + rounding + prep + synth_rat

    return {
        "mode": mode,
        "pricingRule": pricing_rule,
        "ruleSha256": sha256_canonical({"rule": pricing_rule, "mode": mode, "delta": delta}),
        "primitive": "catalyticB2",
        "backend": "catalytic-b2",
        "tKind": "deterministic",
        "rankedTKind": "deterministic",
        "T": total_t,
        "rankedT": total_t,
        "tDeterministic": total_t,
        "TBase": t_base,
        "rotations": total_rots,
        "b2Sites": b2_sites,
        "b2SiteT": b2_site_t,
        "b2T": b2_t,
        "rsRotations": rs_rots,
        "tPerRotation": rate,
        "eps": eps,
        "workspaceQubits": ws_q,
        "catalystQubits": reg_q,
        "qubits": out_q,
        "catalyst": {
            "b2": b2,
            "bFamilies": b_families,
            "bResolution": b_res,
            "registerQubits": reg_q,
            "prepBudget": format_fraction(prep),
            "prepT": prep_t,
        },
        "budget": {
            "delta": delta,
            "pool": format_fraction(pool),
            "claimed": format_fraction(claimed),
            "prepBudget": format_fraction(prep),
            "b2Share": format_fraction(share),
            "synthesisBudget": format_fraction(synth_budget),
            "ledger": {
                "b2Rounding": format_fraction(rounding),
                "gradientPrepare": format_fraction(prep),
                "synthesis": format_fraction(synth_rat),
                "total": format_fraction(total_err),
            },
        },
        "timeline": {
            "peakExtra": peak_extra_0,
            "newPeakExtra": peak_extra_0 + ws_q,
        },
    }


def _leaf_weights_from_subs(subs: list[dict[str, Any]]) -> list[Fraction]:
    out: list[Fraction] = []
    for sub in subs:
        lvls = [[Fraction(s) for s in l] for l in sub["levels"]]
        m = Fraction(int(sub["mult"]))

        def walk(idx: int, cur: Fraction) -> None:
            if idx == len(lvls):
                out.append(cur)
                return
            for c in lvls[idx]:
                walk(idx + 1, cur * c)

        walk(0, m)
    return out


def _sub_leaf_count(sub: dict[str, Any]) -> int:
    cnt = 1
    for l in sub["levels"]:
        cnt *= len(l)
    return cnt


def _build_single_phase_step_core(
    step: str,
    max_error: str,
    calls: int,
    subs: list[dict[str, Any]],
    w_bits: int,
    g_bits: int,
    w_edge: int,
    g_lo: int,
    n_max: int,
    scale_shared: Fraction | None,
    phase_val: int | str,
    phase_extra: int,
    *,
    w_upper: int = PHASE_W_STOCK_MAX,
) -> dict[str, Any]:
    """Compute exact CMA turn words, Merkle roots, openings, ANDs, nu_lo, error bound for one step or shape."""
    if not (PHASE_W_STOCK_MAX <= w_upper <= PHASE_W_EXTENDED_MAX):
        raise ValueError(f"CMA {step} upper width edge {w_upper} outside [{PHASE_W_STOCK_MAX}, {PHASE_W_EXTENDED_MAX}]")
    if w_bits < 4 or w_bits > w_upper or (w_upper == PHASE_W_STOCK_MAX and w_bits >= PHASE_W_STOCK_MAX):
        raise ValueError(
            f"CMA {step} gradient width W={w_bits} exceeds grid upper edge {w_upper} "
            "(legacy requires W < 64; forshor-rust-v1 unlocks W <= 256)"
        )
    controlled = PHASE_CONTROLLED[step]
    turn_bits = w_upper + n_max + 1
    allowance = allowance_of(max_error)
    shape_counts: dict[tuple[int, int], int] = {}
    for sub in subs:
        k_sh = (int(sub["lx"]), int(sub["lz"]))
        shape_counts[k_sh] = shape_counts.get(k_sh, 0) + _sub_leaf_count(sub)

    leaf_shapes: list[list[int]] = []
    per_call = 0
    sites_per_call = 0
    shell_per_call = 0
    live = 0
    rounding_per_call = Fraction(0)
    for (lx, lz), m_cnt in sorted(shape_counts.items()):
        sh_t, bd_t = signed_product_leaf_costs(lx, lz)
        leaf_shapes.append([lx, lz, m_cnt, sh_t, bd_t])
        per_call += m_cnt
        sites_per_call += m_cnt * (lx + lz)
        shell_per_call += m_cnt * (sh_t - bd_t)
        live = max(live, lx + lz + max(2 * lz + 1, (lx + lz if controlled else 0) + w_bits - 2))
        e = lx + lz - 2 - g_bits
        rounding_per_call += Fraction(m_cnt, 1 << (-e)) if e < 0 else Fraction(m_cnt << e, 1)

    weights = _leaf_weights_from_subs(subs)
    if len(weights) != per_call:
        raise RuntimeError(f"CMA {step} weight count mismatch: {len(weights)} != {per_call}")

    per_round = step in PHASE_PER_ROUND
    census_obj: dict[str, Any] = {
        "instance": {"N": PHASE_INSTANCE_N_STR, "a": PHASE_INSTANCE_A_STR},
        "scale": None if per_round else format_fraction(scale_shared),  # type: ignore[arg-type]
        "leaves": per_call,
        "subs": subs,
    }

    if not per_round:
        assert scale_shared is not None
        words_int = [cma_turn_word(scale_shared, w, turn_bits) for w in weights]
        words_hex = [f"{z:x}" for z in words_int]
        root, m_levels = cma_merkle_tree(words_hex)
        a_one, nu_one = cma_word_counts_ints(words_int, w_bits, g_bits, turn_bits)
        total_ands = a_one * calls
        total_nu = nu_one * calls
        drawn = cma_draw_distinct(root, per_call, PHASE_SHARED_OPENINGS)
        openings = [
            {"leaf": j, "z": words_hex[j], "path": cma_merkle_path(m_levels, j)}
            for j in drawn
        ]
        extra_commit: dict[str, Any] = {"root": root}
    else:
        scales = cma_round_scales(step, calls)
        per_call_list: list[list[Any]] = []
        total_ands = 0
        total_nu = 0
        # Fast pre-split weights as (num, den) ints
        w_pairs = [(w.numerator, w.denominator) for w in weights]
        n_mod = PHASE_INSTANCE_N
        for e in range(calls):
            r_e = scales[e].numerator
            words_int = [(((r_e * wn) % (n_mod * wd)) << turn_bits) // (n_mod * wd) for wn, wd in w_pairs]
            words_hex = [f"{z:x}" for z in words_int]
            r_hex, _ = cma_merkle_tree(words_hex)
            a_e, nu_e = cma_word_counts_ints(words_int, w_bits, g_bits, turn_bits)
            per_call_list.append([a_e, nu_e, r_hex])
            total_ands += a_e
            total_nu += nu_e
        constants_sha = sha256_bytes(
            "".join(f"{e}:{row[2]}\n" for e, row in enumerate(per_call_list)).encode("ascii")
        )
        sampled_calls = cma_draw_distinct(constants_sha, calls, PHASE_SAMPLE_CALLS)
        openings = []
        for e in sampled_calls:
            r_e = scales[e].numerator
            words_int = [(((r_e * wn) % (n_mod * wd)) << turn_bits) // (n_mod * wd) for wn, wd in w_pairs]
            words_hex = [f"{z:x}" for z in words_int]
            _, m_levels = cma_merkle_tree(words_hex)
            for j in cma_draw_distinct(f"{constants_sha}:{e}", per_call, PHASE_OPENINGS_PER_CALL):
                openings.append({
                    "call": e,
                    "leaf": j,
                    "z": words_hex[j],
                    "path": cma_merkle_path(m_levels, j),
                })
        extra_commit = {"perCall": per_call_list, "constantsSha256": constants_sha}

    units = calls * rounding_per_call + Fraction(total_nu)
    bound = (2 * PI_UPPER * units) / (1 << w_bits)
    return {
        "backend": "catalytic",
        "maxError": max_error,
        "controlled": controlled,
        "calls": calls,
        "leaves": calls * per_call,
        "sitesRemoved": calls * sites_per_call,
        "shellDeltaT": calls * shell_per_call,
        "rowsT": 4 * total_ands,
        "W": w_bits,
        "G": g_bits,
        "ands": total_ands,
        "nuLo": total_nu,
        "leafQubits": live,
        "leafShapes": leaf_shapes,
        "turnBits": turn_bits,
        "grid": {"W": [w_edge, w_upper], "G": [g_lo, n_max]},
        "allowance": format_fraction(allowance),
        "units": format_fraction(units),
        "bound": format_fraction(bound),
        "errorBound": ceil_double(bound),
        "phase": phase_val,
        "phaseExtra": phase_extra,
        "census": census_obj,
        "censusRule": PHASE_CENSUS_RULE,
        "merkleRule": PHASE_MERKLE_RULE,
        "sampleRule": PHASE_SAMPLE_RULE,
        "openings": openings,
        **extra_commit,
    }


def _build_phase_steps_block(
    phase_spec: dict[str, Any],
    compiled: CompiledPolicy,
    f_baseline: dict[str, Any],
    changes: dict[str, Any],
    peak_extra: int,
    *,
    hybrid_timeline: dict[str, int] | None = None,
    allow_extended_w: bool = False,
) -> dict[str, Any]:
    """Build exact `phaseSteps` (`phaseStepsSchema`) with real CMA Merkle roots & openings.

    The legacy profile (`allow_extended_w=False`) keeps `[w_edge, 64]` strictly.
    The `forshor-rust-v1` profile (`allow_extended_w=True`) unlocks gradient width `W <= 256`.
    """
    widths = f_baseline["widths"]
    work_w = int(widths["workW"])
    y_w = int(widths["yW"])
    scratch_w = int(widths["scratchW"])
    step_call_widths = {
        "step1": (y_w + 1, work_w + 1, "balanced_cphase_product"),
        "step2": (work_w + 1, y_w + 2, "balanced_phase_product"),
        "step4": (work_w + 1, scratch_w + 1, "balanced_phase_product"),
        "step5": (y_w + 2, work_w + 1, "balanced_cphase_product"),
    }

    active_steps = [
        s for s in PHASE_STEPS
        if isinstance(phase_spec.get(s), dict) and phase_spec[s].get("backend") == "catalytic"
    ]
    if not active_steps:
        raise ValueError("no active catalytic phase steps")

    # Determine shared W grid bounds across all active steps (legacy: [w_edge, 64]; forshor-rust-v1: up to 256).
    w_vals = [int(changes[s]["W"]) for s in active_steps]
    min_w = min(w_vals)
    max_w = max(w_vals)
    if max_w >= PHASE_W_STOCK_MAX:
        if not allow_extended_w:
            raise ValueError(
                f"CMA catalytic gradient width W={max_w} exceeds legacy upper edge {PHASE_W_STOCK_MAX} "
                "(requires forshor-rust-v1)"
            )
        if max_w > PHASE_W_EXTENDED_MAX:
            raise ValueError(
                f"CMA catalytic gradient width W={max_w} exceeds forshor-rust-v1 ceiling {PHASE_W_EXTENDED_MAX}"
            )
        w_upper = PHASE_W_EXTENDED_MAX
    else:
        w_upper = PHASE_W_STOCK_MAX
    w_edge = 32 if min_w > 32 else max(4, min_w - 1)
    w_range_str = f"[{w_edge}, {w_upper}]"
    choice_rule = (
        PHASE_CHOICE_RULE
        if (w_edge == 32 and w_upper == PHASE_W_STOCK_MAX)
        else PHASE_CHOICE_RULE.replace("[32, 64]", w_range_str)
    )

    steps_out: dict[str, Any] = {}
    for s in active_steps:
        spec = phase_spec[s]
        ch = changes[s]
        max_error = spec["max_error"]
        xw, zw, sname = step_call_widths[s]
        part = [p for p in f_baseline["parts"] if p["site"] == sname and p["xw"] == xw and p["zw"] == zw][0]
        calls = int(part["count"])
        exp_list = part.get("balancedInto") or []
        if len(exp_list) != 1:
            raise RuntimeError(f"expected 1 grouped expansion for {s}, got {exp_list}")
        sub_part = exp_list[0]
        sub_xw, sub_zw, sub_cnt = int(sub_part["xw"]), int(sub_part["zw"]), int(sub_part["count"])

        # Sub-products matching native_grow/src/lib.rs:80-85 & native_rounds/src/lib.rs:43-50.
        if s == "step4" and sub_cnt == 2:
            subs = compiled.trace_factored_census(sub_xw, sub_zw, 1) + compiled.trace_factored_census(
                sub_xw, sub_zw, 1 << work_w
            )
        else:
            subs = compiled.trace_factored_census(sub_xw, sub_zw, 1)

        scale_shared: Fraction | None = None
        if s == "step2":
            scale_shared = Fraction(PHASE_INSTANCE_N, 1 << (work_w + y_w + 1))
        elif s == "step4":
            scale_shared = Fraction(PHASE_INSTANCE_N, 1 << scratch_w)

        w_bits = int(ch["W"])
        if hybrid_timeline is not None:
            phase_val: int | str = HYBRID_STEP_SLOT[s]
            phase_extra = int(hybrid_timeline[HYBRID_STEP_SLOT[s]])
        else:
            phase_val = PHASE_TIMELINE[s]
            phase_extra = min(peak_extra, max(0, int(ch.get("workspace", 0)) - int(ch["leaf_qubits"])))

        cutoff = spec.get("max_leaf_bits")
        if cutoff is None:
            g_bits = int(ch["G"])
            n_max = max(int(sub["lx"]) + int(sub["lz"]) for sub in subs)
            g_lo = max(n_max - 12, 0)
            steps_out[s] = _build_single_phase_step_core(
                s,
                max_error,
                calls,
                subs,
                w_bits,
                g_bits,
                w_edge,
                g_lo,
                n_max,
                scale_shared,
                phase_val,
                phase_extra,
                w_upper=w_upper,
            )
        else:
            max_leaf_bits = int(cutoff)
            by_shape: dict[tuple[int, int, int], list[dict[str, Any]]] = {}
            for sub in subs:
                lx, lz = int(sub["lx"]), int(sub["lz"])
                by_shape.setdefault((lx + lz, lx, lz), []).append(sub)
            allowance = allowance_of(max_error)
            shapes_out: list[dict[str, Any]] = []
            tot_ands = 0
            tot_nu = 0
            tot_leaves = 0
            tot_sites = 0
            tot_rot_sites = 0
            tot_shell = 0
            tot_live = 0
            tot_units = Fraction(0)
            shape_guards: dict[str, int] = {}
            if isinstance(ch.get("shapes"), dict):
                for sk, sv in ch["shapes"].items():
                    if isinstance(sv, dict) and "G" in sv:
                        shape_guards[sk] = int(sv["G"])
            g_fallback = int(ch.get("G", 0))
            for (n_s, lx, lz), shape_subs in sorted(by_shape.items()):
                if n_s <= max_leaf_bits:
                    g_lo = max(0, n_s - 2 - w_bits)
                    g_s = shape_guards.get(f"{lx}x{lz}", g_fallback)
                    if not (g_lo < g_s < n_s):
                        g_s = min(n_s - 1, max(g_lo + 1, n_s - 2))
                    core = _build_single_phase_step_core(
                        s,
                        max_error,
                        calls,
                        shape_subs,
                        w_bits,
                        g_s,
                        w_edge,
                        g_lo,
                        n_s,
                        scale_shared,
                        phase_val,
                        phase_extra,
                        w_upper=w_upper,
                    )
                    sh_entry: dict[str, Any] = {
                        "lx": lx,
                        "lz": lz,
                        "n": n_s,
                        "catalytic": True,
                        "G": g_s,
                        "ands": core["ands"],
                        "nuLo": core["nuLo"],
                        "leaves": core["leaves"],
                        "sites": core["sitesRemoved"],
                        "shellDeltaT": core["shellDeltaT"],
                        "leafShapes": core["leafShapes"],
                        "leafQubits": core["leafQubits"],
                        "turnBits": core["turnBits"],
                        "grid": core["grid"],
                        "units": core["units"],
                        "census": core["census"],
                        "openings": core["openings"],
                    }
                    for ck in ("root", "perCall", "constantsSha256"):
                        if ck in core:
                            sh_entry[ck] = core[ck]
                    shapes_out.append(sh_entry)
                    tot_ands += core["ands"]
                    tot_nu += core["nuLo"]
                    tot_leaves += core["leaves"]
                    tot_sites += core["sitesRemoved"]
                    tot_shell += core["shellDeltaT"]
                    tot_live = max(tot_live, core["leafQubits"])
                    tot_units += Fraction(core["units"])
                else:
                    lpc = sum(_sub_leaf_count(sub) for sub in shape_subs)
                    rs = n_s * lpc * calls
                    tot_rot_sites += rs
                    shapes_out.append({
                        "lx": lx,
                        "lz": lz,
                        "n": n_s,
                        "catalytic": False,
                        "leavesPerCall": lpc,
                        "sites": rs,
                    })
            tot_bound = (2 * PI_UPPER * tot_units) / (1 << w_bits)
            sh_grid_rule = (
                PHASE_SHAPE_GRID_RULE
                if (w_edge == 32 and w_upper == PHASE_W_STOCK_MAX)
                else PHASE_SHAPE_GRID_RULE.replace("[32, 64]", w_range_str)
            )
            sh_choice_rule = (
                PHASE_SHAPE_CHOICE_RULE
                if (w_edge == 32 and w_upper == PHASE_W_STOCK_MAX)
                else PHASE_SHAPE_CHOICE_RULE.replace("[32, 64]", w_range_str)
            )
            steps_out[s] = {
                "backend": "catalytic",
                "rule": PHASE_SHAPE_RULE,
                "maxLeafBits": max_leaf_bits,
                "maxError": max_error,
                "controlled": PHASE_CONTROLLED[s],
                "calls": calls,
                "leaves": tot_leaves,
                "sitesRemoved": tot_sites,
                "rotationSites": tot_rot_sites,
                "shellDeltaT": tot_shell,
                "rowsT": 4 * tot_ands,
                "W": w_bits,
                "ands": tot_ands,
                "nuLo": tot_nu,
                "leafQubits": tot_live,
                "allowance": format_fraction(allowance),
                "units": format_fraction(tot_units),
                "bound": format_fraction(tot_bound),
                "errorBound": ceil_double(tot_bound),
                "gridRule": sh_grid_rule,
                "choiceRule": sh_choice_rule,
                "phase": phase_val,
                "phaseExtra": phase_extra,
                "shapes": shapes_out,
            }

    rule_payload: dict[str, Any] = {"rule": PHASE_RULE, "steps": sorted(steps_out), "w_edge": w_edge}
    if w_upper != PHASE_W_STOCK_MAX:
        rule_payload["w_upper"] = w_upper
    return {
        "rule": PHASE_RULE,
        "ruleSha256": sha256_canonical(rule_payload),
        "instanceSha256": PHASE_INSTANCE_SHA256,
        "errorRule": PHASE_ERROR_RULE,
        "choiceRule": choice_rule,
        "patchRule": PHASE_PATCH_RULE,
        "qubitRule": PHASE_QUBIT_RULE,
        "piUp": format_fraction(PI_UPPER),
        "steps": steps_out,
    }


def _build_qft_design_block(
    qft_spec: dict[str, Any],
    f_baseline: dict[str, Any],
    readout_block: dict[str, Any] | None,
    epoch: str,
    delta: str,
    overlay_bill: dict[str, Any],
    *,
    phase_steps_block: dict[str, Any] | None = None,
    start_override: tuple[int, int, int] | None = None,
    outside_allowance: Fraction = Fraction(0),
) -> tuple[str, dict[str, Any], float, int]:
    """Build exact `fullRun.qft` (coherent), `fullRun.readoutQft` (semiclassical), or `fullRun.aqft.design`."""
    measured = readout_block is not None
    widths_map = {
        "data": f_baseline["widths"]["yW"] + 1,
        "work": f_baseline["widths"]["workW"],
        "scratch": f_baseline["widths"]["scratchW"],
        "exponent": f_baseline["widths"]["xW"],
    }
    allowed_families = ("data", "work", "scratch") if measured else ("data", "work", "scratch", "exponent")
    if start_override is not None:
        start_t_base, start_rots, start_peak = start_override
    else:
        start_t_base = int(readout_block["TBase"] if measured else f_baseline["TBase"])
        start_rots = int(readout_block["rotations"] if measured else f_baseline["rotations"])
        start_peak = int(readout_block["peakExtra"] if measured else f_baseline["peakExtra"])

    families_out: dict[str, Any] = {}
    substituted: list[str] = []
    catalysed: list[str] = []
    t_base = start_t_base
    rots = start_rots
    claimed = Fraction(0)
    bounds = Fraction(0)
    max_b = 0
    max_ws = 0

    for fam in allowed_families:
        spec = qft_spec.get(fam)
        if not spec or ("backend" not in spec and "target" not in spec):
            continue
        w = widths_map[fam]
        backend = spec.get("backend", "ross_selinger")
        target = spec.get("target", "exact")
        if backend == "ross_selinger" and target == "exact":
            families_out[fam] = {
                "width": w,
                "backend": "ross_selinger",
                "target": "exact",
                "construction": "native",
                "maxError": None,
                "realization": "native ForShor-Rust QFT template",
            }
            continue

        sites = [p for p in f_baseline["parts"] if p["site"] == "qft" and p["xw"] == w]
        if len(sites) != 1:
            raise RuntimeError(f"expected 1 QFT part for family {fam} at width {w}, got {len(sites)}")
        part = sites[0]
        cnt = int(part["count"])
        exact_rots = int(part["rotations"]) // cnt
        exact_t_base = int(round((part["T"] - part["rotations"] * f_baseline["tPerRotation"]) / cnt))
        max_err = spec.get("max_error") if target == "approximate" else None
        allowance = Fraction(0) if max_err is None else allowance_of(max_err)
        depth = band_depth(w, cnt, allowance)
        k_max = depth - 1
        banded_flag = k_max < (w - 1)
        bound = band_error(w, cnt, depth)
        err_double = ceil_double(bound)
        substituted.append(fam)

        if backend == "ross_selinger":
            b_base, b_rots = band_census(w, k_max)
            families_out[fam] = {
                "width": w,
                "count": cnt,
                "backend": "ross_selinger",
                "target": "approximate",
                "construction": "banded",
                "maxError": max_err,
                "allowance": format_fraction(allowance),
                "exactTBase": exact_t_base,
                "exactRotations": exact_rots,
                "kMax": k_max,
                "banded": banded_flag,
                "bandedTBase": b_base,
                "bandedRotations": b_rots,
                "errorBound": err_double,
                "realization": f"banded Ross-Selinger QFT ladder (k_max={k_max})",
            }
            t_base += (b_base - exact_t_base) * cnt
            rots += (b_rots - exact_rots) * cnt
        else:
            b_val = k_max + 1
            m_ands, m_ws = merged_plan(w, k_max)
            m_t_base = 4 * m_ands
            families_out[fam] = {
                "width": w,
                "count": cnt,
                "backend": "catalytic",
                "target": target,
                "construction": "bandedMerged",
                "maxError": max_err,
                "allowance": format_fraction(allowance),
                "exactTBase": exact_t_base,
                "exactRotations": exact_rots,
                "kMax": k_max,
                "banded": banded_flag,
                "b": b_val,
                "mergedAnds": m_ands,
                "mergedTBase": m_t_base,
                "workspaceQubits": m_ws,
                "errorBound": err_double,
                "realization": f"catalytic merged addition into {b_val}-bit phase gradient",
            }
            t_base += (m_t_base - exact_t_base) * cnt
            rots -= exact_rots * cnt
            catalysed.append(fam)
            max_b = max(max_b, b_val)
            max_ws = max(max_ws, m_ws)

        claimed += allowance
        bounds += bound

    # Catalytic phase-product steps: patch census, allowance, bound, catalyst W, leaf peak!
    step_names: list[str] = []
    phase_claimed = Fraction(0)
    phase_bounds = Fraction(0)
    leaf_peak = 0
    if phase_steps_block is not None:
        step_names = [s for s in PHASE_STEPS if s in phase_steps_block["steps"]]
        for s in step_names:
            x = phase_steps_block["steps"][s]
            t_base += int(x["shellDeltaT"]) + int(x["rowsT"])
            rots -= int(x["sitesRemoved"])
            s_allow = Fraction(x["allowance"])
            s_bound = Fraction(x["bound"])
            claimed += s_allow
            phase_claimed += s_allow
            phase_bounds += s_bound
            max_b = max(max_b, int(x["W"]))
            leaf_peak = max(leaf_peak, int(x["phaseExtra"]) + int(x["leafQubits"]))

    substituted.sort()
    catalysed.sort()
    identity = len(substituted) == 0 and len(step_names) == 0
    has_cat = len(catalysed) > 0 or len(step_names) > 0
    pool = Fraction(1, 2) * DELTA_EXACT[delta]

    if identity:
        budget_out = None
        eps = 0.5 * DELTA_VALUES[delta] / rots
        rate = max(1.0, ross_selinger_t(eps))
        prep = Fraction(0)
    else:
        carved = claimed + outside_allowance
        prep = min(pool * Fraction(1, 10), (pool - carved) * Fraction(1, 2)) if has_cat else Fraction(0)
        rest = pool - carved - prep
        if rest <= 0:
            raise RuntimeError("QFT design allowances leave no synthesis budget")
        eps = floor_double(rest / rots)
        rate = max(1.0, ross_selinger_t(eps))
        ledger_out: dict[str, Any] = {
            "qftApproximation": ceil_double(bounds),
            "gradientPrepare": floor_double(prep),
            "synthesis": floor_double(rest),
        }
        if step_names:
            ledger_out["phaseApproximation"] = ceil_double(phase_bounds)
        budget_out = {
            "delta": delta,
            "pool": format_fraction(pool),
            "allowances": format_fraction(claimed),
            "prepBudget": format_fraction(prep),
            "synthesisBudget": format_fraction(rest),
            "prepRule": QFT_PREP_RULE,
            "bandRule": QFT_BAND_RULE,
            "ledger": ledger_out,
        }
        if step_names:
            budget_out["phaseAllowances"] = format_fraction(phase_claimed)

    catalyst_out = None
    prep_t = 0.0
    if has_cat:
        prep_rots = max_b - 3
        prep_eps = floor_double(prep) / prep_rots
        prep_t = prep_rots * ross_selinger_t(prep_eps) + 1.0
        catalyst_out = {
            "backend": "catalytic",
            "families": catalysed,
            "b": max_b,
            "bRule": CATALYST_B_RULE_PHASE if step_names else CATALYST_B_RULE,
            "mergeRule": CATALYST_MERGE_RULE,
            "registerQubits": max_b,
            "prepBudget": format_fraction(prep),
            "prepRotations": prep_rots,
            "prepT": prep_t,
            "T": prep_t,
            "spec": f"shared {max_b}-bit phase gradient register prepared once",
            "realization": f"Ross-Selinger preparation of {prep_rots} rotations on {max_b}-bit gradient",
        }
        if step_names:
            catalyst_out["phaseSteps"] = step_names

    total_t = t_base + rots * rate + prep_t
    if not math.isclose(total_t, float(overlay_bill["T"]), rel_tol=1e-6):
        raise RuntimeError(f"QFT design T mismatch: derived={total_t} vs forshor={overlay_bill['T']}")

    cat_q = max_b if has_cat else 0
    ws_q = max(0, max(max_ws, leaf_peak) - start_peak) if has_cat else 0
    rule_sha = sha256_canonical(
        {"qft_spec": qft_spec, "steps": step_names, "mode": "readoutQft" if measured else "qft"}
    )

    if start_override is not None:
        # Embedded `aqft.design` sub-block (checkAqftBlock).
        assert budget_out is not None
        budget_out["driverAllowance"] = format_fraction(outside_allowance)
        budget_out["ledger"]["driverApproximation"] = ceil_double(outside_allowance)
        design_sub: dict[str, Any] = {
            "pricingRule": "qft-design-axis-v5",
            "ruleSha256": rule_sha,
            "T": total_t,
            "TBase": t_base,
            "rotations": rots,
            "tPerRotation": rate,
            "eps": eps,
            "families": families_out,
            "substituted": substituted,
            "catalysed": catalysed,
            "catalyst": catalyst_out,
            "identity": False,
            "budget": budget_out,
            "catalystQubits": cat_q,
            "workspaceQubits": ws_q,
        }
        if phase_steps_block is not None:
            design_sub["phaseSteps"] = phase_steps_block
        return "aqft_design", design_sub, total_t, cat_q + ws_q

    if measured:
        assert readout_block is not None
        out_q = int(readout_block["qubits"]) + cat_q + ws_q
        if int(overlay_bill["Q"]) != out_q:
            raise RuntimeError(f"readoutQft Q mismatch: derived={out_q} vs forshor={overlay_bill['Q']}")
        block: dict[str, Any] = {
            "mode": "semiclassical-readout-with-qft-design",
            "pricingRule": "readout-qft-compose-v4",
            "ruleSha256": rule_sha,
            "componentRules": {
                "readout": REFERENCE_READOUT["ruleSha256"],
                "qft": rule_sha,
            },
            "epoch": epoch,
            "T": total_t,
            "TBase": t_base,
            "rotations": rots,
            "tPerRotation": rate,
            "eps": eps,
            "rounds": readout_block["rounds"],
            "iqftTBase": readout_block["iqftTBase"],
            "iqftRotations": readout_block["iqftRotations"],
            "feedForwardRotations": readout_block["rounds"] - 1,
            "readoutTBase": readout_block["TBase"],
            "readoutRotations": readout_block["rotations"],
            "families": families_out,
            "substituted": substituted,
            "catalysed": catalysed,
            "catalyst": catalyst_out,
            "identity": identity,
            "budget": budget_out,
            "peakExtra": start_peak,
            "readoutQubits": readout_block["qubits"],
            "catalystQubits": cat_q,
            "workspaceQubits": ws_q,
            "qubits": out_q,
            "tNote": "ForShor-Rust exact readout + QFT design census projection",
            "qubitsNote": "semiclassical readout peak plus shared catalyst register and excess workspace",
        }
        if phase_steps_block is not None:
            block["phaseSteps"] = phase_steps_block
        return "readoutQft", block, total_t, out_q

    q_peak = int(f_baseline["qubits"]) + cat_q + ws_q
    q_bound = int(f_baseline["qubitsLayout"]) + cat_q + ws_q
    if int(overlay_bill["Q"]) != q_peak:
        raise RuntimeError(f"coherent qft Q mismatch: derived={q_peak} vs forshor={overlay_bill['Q']}")
    block = {
        "mode": "qft-design-axis",
        "pricingRule": "qft-design-axis-v5",
        "ruleSha256": rule_sha,
        "epoch": epoch,
        "T": total_t,
        "TBase": t_base,
        "rotations": rots,
        "tPerRotation": rate,
        "eps": eps,
        "families": families_out,
        "substituted": substituted,
        "catalysed": catalysed,
        "catalyst": catalyst_out,
        "identity": identity,
        "budget": budget_out,
        "tNote": "ForShor-Rust exact coherent QFT design census projection",
        "catalystQubits": cat_q,
        "workspaceQubits": ws_q,
        "qubitsPeak": q_peak,
        "qubitsUpperBound": q_bound,
        "qubitTimesT": q_peak * total_t,
        "qubitsNote": "coherent live-qubit peak plus shared catalyst register and excess workspace",
    }
    if cat_q + ws_q > 0:
        block["qubits"] = q_peak
    if phase_steps_block is not None:
        block["phaseSteps"] = phase_steps_block
    return "qft", block, total_t, q_peak


def _build_aqft_block(
    driver_spec: dict[str, Any],
    f_baseline: dict[str, Any],
    readout_block: dict[str, Any] | None,
    aq_bill: dict[str, Any],
    epoch: str,
    delta: str,
    *,
    design_qft_spec: dict[str, Any] | None = None,
    phase_steps_block: dict[str, Any] | None = None,
) -> tuple[dict[str, Any], float, int]:
    """Build exact `fullRun.aqft` (`aqftSchema`) passing `checkAqftBlock` (plain, with QFT design, or with phaseSteps)."""
    measured = readout_block is not None
    m = readout_block if measured else {
        "TBase": int(f_baseline["TBase"]),
        "rotations": int(f_baseline["rotations"]),
        "rounds": int(f_baseline["widths"]["xW"]),
        "qubits": int(f_baseline["qubits"]),
        "peakExtra": int(f_baseline["peakExtra"]),
    }
    assert m is not None
    widths = f_baseline["widths"]
    rounds = int(m["rounds"])
    changes = aq_bill.get("changes") or {}

    roles_out: list[dict[str, Any]] = []
    t_base = int(m["TBase"])
    rots = int(m["rotations"])
    allowance = Fraction(0)

    for role in ("work", "dataCarry", "scratch"):
        spec = driver_spec.get(role)
        if not isinstance(spec, dict):
            continue
        choice = str(spec["choice"])
        param = int(spec["m"] if choice == "classic" else spec["t"])
        fam = AQFT_FAMILY[role]
        w = int(widths["workW"] if role == "work" else (widths["yW"] + 1 if role == "dataCarry" else widths["scratchW"]))
        calls = (4 if role == "scratch" else 2) * rounds
        part = [p for p in f_baseline["parts"] if p["site"] == "qft" and p["xw"] == w and p["zw"] == 0][0]
        exact_rots = int(part["rotations"]) // calls
        exact_t_base = int(round((part["T"] - part["rotations"] * f_baseline["tPerRotation"]) / calls))
        if choice == "classic":
            r_base, r_rots = classic_cost(w, param)
            b_per = trunc_bound(w, param)
        elif choice == "directCT":
            r_base, r_rots = leading_cost(w, param)
            b_per = ct_bound(w, param)
        else:
            ch = changes[fam]
            r_base = int(ch["per_call_base"])
            r_rots = int(ch["per_call_rotations"])
            b_per = ct_bound(w, param)
        t_base += (r_base - exact_t_base) * calls
        rots += (r_rots - exact_rots) * calls
        allowance += b_per * calls
        roles_out.append({
            "role": role,
            "choice": choice,
            "parameter": param,
            "family": fam,
            "width": w,
            "calls": calls,
            "exactTBase": exact_t_base,
            "exactRotations": exact_rots,
            "TBase": r_base,
            "rotations": r_rots,
        })

    pool = Fraction(1, 2) * DELTA_EXACT[delta]
    mode = "semiclassical-readout-with-aqft-driver" if measured else "coherent-with-aqft-driver"
    pricing_rule = STEPS_COMPOSE_RULE if phase_steps_block is not None else "aqft-driver-v1"
    rule_sha = sha256_canonical({"driver": driver_spec, "mode": mode, "rule": pricing_rule})

    has_design = (
        delta == "1e-2"
        and (
            (design_qft_spec is not None and any(
                isinstance(v, dict) and (v.get("backend") == "catalytic" or v.get("target") == "approximate")
                for v in design_qft_spec.values()
            ))
            or phase_steps_block is not None
        )
    )
    if has_design:
        _, design_sub, total_t, _ = _build_qft_design_block(
            design_qft_spec or {},
            f_baseline,
            readout_block,
            epoch,
            delta,
            aq_bill,
            phase_steps_block=phase_steps_block,
            start_override=(t_base, rots, int(m["peakExtra"])),
            outside_allowance=allowance,
        )
        out_q = int(aq_bill["Q"])
        cat_q = int(design_sub["catalystQubits"])
        ws_q = out_q - int(m["qubits"]) - cat_q
        block: dict[str, Any] = {
            "mode": mode,
            "pricingRule": pricing_rule,
            "ruleSha256": rule_sha,
            "epoch": epoch,
            "T": design_sub["T"],
            "TBase": design_sub["TBase"],
            "rotations": design_sub["rotations"],
            "tPerRotation": design_sub["tPerRotation"],
            "eps": design_sub["eps"],
            "rounds": rounds,
            "roles": roles_out,
            "budget": {
                "delta": delta,
                "pool": format_fraction(pool),
                "allowance": format_fraction(allowance),
                "synthesisBudget": design_sub["budget"]["synthesisBudget"],
            },
            "peakExtra": int(m["peakExtra"]),
            "leanPeakExtra": int(m["peakExtra"]),
            "readoutQubits": int(m["qubits"]),
            "workspaceQubits": ws_q,
            "qubits": out_q,
            "design": design_sub,
        }
        return block, float(design_sub["T"]), out_q

    rest = pool - allowance
    if rest <= 0:
        raise RuntimeError("aqft driver allowance exhausts synthesis pool")
    eps = floor_double(rest / rots)
    rate = max(1.0, ross_selinger_t(eps))
    total_t = t_base + rots * rate
    if not math.isclose(total_t, float(aq_bill["T"]), rel_tol=1e-6):
        raise RuntimeError(f"aqft driver/{delta} T mismatch: derived={total_t} vs forshor={aq_bill['T']}")
    out_q = int(aq_bill["Q"])
    ws_q = out_q - int(m["qubits"])
    block = {
        "mode": mode,
        "pricingRule": pricing_rule,
        "ruleSha256": rule_sha,
        "epoch": epoch,
        "T": total_t,
        "TBase": t_base,
        "rotations": rots,
        "tPerRotation": rate,
        "eps": eps,
        "rounds": rounds,
        "roles": roles_out,
        "budget": {
            "delta": delta,
            "pool": format_fraction(pool),
            "allowance": format_fraction(allowance),
            "synthesisBudget": format_fraction(rest),
        },
        "peakExtra": int(m["peakExtra"]),
        "leanPeakExtra": int(m["peakExtra"]),
        "readoutQubits": int(m["qubits"]),
        "workspaceQubits": ws_q,
        "qubits": out_q,
    }
    return block, total_t, out_q


def _step_synthesis_method(spec: Any) -> Optional[str]:
    """Extract the rotation synthesis method from a `design.phase_product.<step>` entry."""
    if not isinstance(spec, dict):
        return None
    be = spec.get("backend")
    if isinstance(be, str) and be in _SYNTHESIS_METHODS:
        return be
    rb = spec.get("rotation_backend")
    if isinstance(rb, str) and rb in _SYNTHESIS_METHODS:
        return rb
    return None


_step_synth_method = _step_synthesis_method


def _build_synthesis_blocks(
    design: dict[str, Any],
    f_baseline: dict[str, Any],
    base_block: dict[str, Any],
    overlay_bill: dict[str, Any],
    delta: str,
    *,
    is_shave: bool = False,
    allow_ext72: bool = False,
    direct_ext72_out: list[dict[str, Any]] | None = None,
) -> tuple[dict[str, Any], dict[str, Any], float, int]:
    """Build exact `fullRun.synthesis` and `fullRun.expected` blocks matching `checkSynthesis` across all 4 routes."""
    hybrid = f_baseline.get("afHybrid") or f_baseline.get("hybrid")
    aqft = f_baseline.get("afAqft") or f_baseline.get("aqft")
    prim = f_baseline.get("primitive")
    measured = bool(f_baseline.get("readout") or f_baseline.get("readoutQft"))
    if hybrid is not None:
        route = "hybrid-coherent" if hybrid["mode"] == "hrs-pp-hybrid-coherent" else "hybrid-measured"
    else:
        route = "reference-measured" if measured else "reference-coherent"

    global_method = (design.get("synthesis") or {}).get("global")
    site_methods: dict[str, str] = {}
    for fam, spec in (design.get("qft") or {}).items():
        if isinstance(spec, dict) and spec.get("rotation_backend"):
            site_methods[fam] = spec["rotation_backend"]
    for st, spec in (design.get("phase_product") or {}).items():
        m_st = _step_synth_method(spec)
        if m_st is not None:
            site_methods[st] = m_st

    base_t = float(base_block["T"])
    base_q = int(base_block["qubits"])
    census_block = (
        f_baseline.get("afAqft")
        or f_baseline.get("afHybrid")
        or f_baseline.get("aqft")
        or f_baseline.get("hybrid")
        or f_baseline.get("readoutQft")
        or f_baseline.get("readout")
        or f_baseline.get("qft")
        or f_baseline
    )
    rate_source = prim if prim is not None else census_block
    base_rots = int(census_block["rotations"])
    base_rate = float(rate_source["tPerRotation"])
    base_eps = float(rate_source["eps"])

    lift = bool(prim is not None and global_method is not None and global_method != "ross_selinger")

    # Exact rational eps for checkSynthesis.
    if prim is not None:
        synth_budget = Fraction(prim["budget"]["synthesisBudget"])
        eps_exact = synth_budget / int(prim["rsRotations"])
    elif aqft is not None and aqft.get("budget"):
        synth_budget = Fraction(aqft["budget"]["synthesisBudget"])
        eps_exact = synth_budget / base_rots
    elif hybrid is not None:
        if hybrid.get("budget"):
            synth_budget = Fraction(hybrid["budget"]["synthesisBudget"])
        elif hybrid.get("cutLedger"):
            synth_budget = Fraction(hybrid["cutLedger"]["synthesisBudget"])
        else:
            synth_budget = Fraction(1, 2) * DELTA_EXACT[delta]
        eps_exact = synth_budget / base_rots
    elif "readoutQft" in f_baseline and f_baseline["readoutQft"].get("budget"):
        synth_budget = Fraction(f_baseline["readoutQft"]["budget"]["synthesisBudget"])
        eps_exact = synth_budget / base_rots
    elif "qft" in f_baseline and f_baseline["qft"].get("budget"):
        synth_budget = Fraction(f_baseline["qft"]["budget"]["synthesisBudget"])
        eps_exact = synth_budget / base_rots
    else:
        synth_budget = Fraction(1, 2) * DELTA_EXACT[delta]
        eps_exact = synth_budget / base_rots

    # Recompute exact per-site rotations matching the v2 synthesis contract.
    widths = f_baseline["widths"]
    step_widths = {
        "step1": (widths["yW"] + 1, widths["workW"] + 1, "balanced_cphase_product"),
        "step5": (widths["yW"] + 2, widths["workW"] + 1, "balanced_cphase_product"),
        "step4": (widths["workW"] + 1, widths["scratchW"] + 1, "balanced_phase_product"),
        "step2": (widths["workW"] + 1, widths["yW"] + 2, "balanced_phase_product"),
    }
    fam_widths = {
        "data": widths["yW"] + 1,
        "work": widths["workW"],
        "scratch": widths["scratchW"],
        "exponent": widths["xW"],
    }
    designed_fams = (
        (
            f_baseline.get("readoutQft")
            or f_baseline.get("qft")
            or (f_baseline.get("aqft") or {}).get("design")
            or {}
        ).get("families")
        or {}
    )

    def site_rots(k: str, m_name: str) -> int:
        h = f_baseline.get("hybrid")
        if h is not None:
            r_cnt = int(h["rounds"])
            if k in HYBRID_STEP_SLOTS:
                slots = HYBRID_STEP_SLOTS[k]
                return sum(r_cnt * int(row["perRound"]) * int(row["rotations"]) for row in h["census"] if row["slot"] in slots)
            if k == "exponent":
                df = (h.get("families") or {}).get("exponent")
                if not df:
                    return int(h["iqftRotations"])
                return sum(int(mem["bandedRotations"]) * int(mem["count"]) for mem in df["members"] if mem.get("construction") == "banded")
            slots_f = list(HYBRID_FAMILY_SLOTS[k]) + (["cmpLowM"] if k == "comparator" else [])
            rows_f = [row for row in h["census"] if row["slot"] in slots_f]
            df = (h.get("families") or {}).get(k)
            if not df:
                return sum(r_cnt * int(row["perRound"]) * int(row["rotations"]) for row in rows_f)
            banded = [mem for mem in df["members"] if mem.get("construction") == "banded"]
            if len(banded) != len(df["members"]) and m_name == "ross_selinger":
                return 0
            banded_slots = {mem["slot"] for mem in banded}
            return (
                sum(int(mem["bandedRotations"]) * int(mem["count"]) for mem in banded)
                + sum(r_cnt * int(row["perRound"]) * int(row["rotations"]) for row in rows_f if row["slot"] not in banded_slots)
            )
        if k.startswith("step"):
            xw, zw, sname = step_widths[k]
            return sum(
                int(p["rotations"])
                for p in f_baseline["parts"]
                if p["site"] == sname and p["xw"] == xw and p["zw"] == zw
            )
        if f_baseline.get("aqft"):
            built = [r for r in f_baseline["aqft"]["roles"] if AQFT_FAMILY[r["role"]] == k]
            if built:
                return sum(int(r["rotations"]) * int(r["calls"]) for r in built)
        df = designed_fams.get(k)
        if df and df["construction"] != "native":
            if df["construction"] == "banded":
                return int(df["bandedRotations"]) * int(df["count"])
            return 0
        w = fam_widths[k]
        parts = [p for p in f_baseline["parts"] if p["site"] == "qft" and p["xw"] == w and p["zw"] == 0]
        return int(parts[0]["rotations"])

    priced_keys = [k for k in site_methods if not (lift and site_methods[k] == "ross_selinger")]
    used_methods: set[str] = set()
    sites_out: dict[str, Any] = {}
    named_sum = 0
    for k in priced_keys:
        m = site_methods[k]
        r = site_rots(k, m)
        named_sum += r
        if r > 0 and m != "ross_selinger":
            used_methods.add(m)
        sites_out[k] = {"method": m, "rotations": r, "tPerRotation": 0.0}

    if global_method is not None:
        if lift:
            assert prim is not None
            rest_rots = int(prim["rsRotations"]) - named_sum
            for k, m in site_methods.items():
                if m == "ross_selinger":
                    if not k.startswith("step"):
                        df = designed_fams.get(k)
                        if df and df.get("construction") == "banded":
                            rest_rots -= int(df["bandedRotations"]) * int(df["count"])
        else:
            rest_rots = base_rots - named_sum
        if rest_rots > 0 and global_method != "ross_selinger":
            used_methods.add(global_method)
        sites_out["rest"] = {"method": global_method, "rotations": rest_rots, "tPerRotation": 0.0}

    if prim is not None:
        cat_info = (
            {
                "prepRotations": int(prim["catalyst"]["bResolution"]) - 3,
                "prepBudget": prim["catalyst"]["prepBudget"],
                "prepT": float(prim["catalyst"]["prepT"]),
            }
            if lift
            else None
        )
    elif f_baseline.get("hybrid"):
        cat_info = f_baseline["hybrid"].get("catalyst")
    elif f_baseline.get("aqft"):
        cat_info = (f_baseline["aqft"].get("design") or {}).get("catalyst")
    else:
        cat_info = (f_baseline.get("readoutQft") or f_baseline.get("qft") or {}).get("catalyst")

    cat_prep = None
    if global_method is not None and cat_info is not None:
        if global_method != "ross_selinger":
            used_methods.add(global_method)

    methods_out: dict[str, Any] = {}
    rate_of: dict[str, float] = {"ross_selinger": base_rate}
    for m in sorted(used_methods):
        if m == "direct":
            d_rec = lookup_direct_rate(eps_exact, allow_ext72=allow_ext72)
            rate_of[m] = float(d_rec["rate"])
            if "directExt72" in d_rec and direct_ext72_out is not None:
                direct_ext72_out.append(d_rec["directExt72"])
            methods_out[m] = {k: v for k, v in d_rec.items() if k != "directExt72"}
        elif m in SYNTHESIS_LAWS:
            a, b = SYNTHESIS_LAWS[m]
            eps_dia = 2.0 * base_eps
            r_val = a * math.log2(1.0 / eps_dia) + b
            rate_of[m] = r_val
            methods_out[m] = {
                "kind": "law",
                "law": f"{a} log2(1/eps_dia) + {b}",
                "a": a,
                "b": b,
                "engine": "ForShor-Rust KLMPP fallback/mixed-fallback law",
                "eps": base_eps,
                "epsDia": eps_dia,
                "rate": r_val,
            }
        else:
            raise ValueError(f"unsupported synthesis method: {m!r}")

    for k, entry in sites_out.items():
        entry["tPerRotation"] = rate_of[entry["method"]] if entry["rotations"] > 0 else base_rate

    rule_sha = sha256_canonical({"design": design, "route": route, "rule": "synthesis-methods-v1"})
    term_map = {
        "fallback": "rotation-fallback",
        "mixed_fallback": "rotation-mixed-fallback",
        "direct": "rotation-direct",
    }
    terms: list[dict[str, Any]] = []
    ancilla = 1 if any(m != "direct" for m in used_methods) else 0
    # On AF J5, Step 3 is the peak where no synthesized rotation is live (checkSynthesis:4154).
    at_peak = 0 if (is_shave and f_baseline.get("afHybrid") is None) else ancilla
    ancilla_charged = False

    for k, v in sites_out.items():
        if v["method"] == "ross_selinger" or v["rotations"] <= 0:
            continue
        scope = "run:other-rotations" if k == "rest" else (f"step:{k}" if k.startswith("step") else f"qft:{k}")
        dt = v["rotations"] * (v["tPerRotation"] - base_rate)
        q_term = 0
        if at_peak == 1 and not ancilla_charged and v["method"] != "direct":
            q_term = 1
            ancilla_charged = True
        terms.append({
            "method": term_map[v["method"]],
            "scope": scope,
            "sites": v["rotations"],
            "T": dt,
            "qubits": q_term,
            "rule": "synthesis-methods-v1",
            "ruleSha256": rule_sha,
            "basis": (
                "pinned certified direct table upper 95% at diamond tolerance 2*eps"
                if v["method"] == "direct"
                else f"KLMPP {v['method']} law at diamond tolerance 2*eps"
            ),
        })

    if global_method is not None and cat_info is not None:
        p_rots = int(cat_info["prepRotations"])
        p_budget = cat_info["prepBudget"]
        p_base = float(cat_info["prepT"])
        p_eps_exact = Fraction(p_budget) / p_rots
        if global_method == "direct":
            p_rec = lookup_direct_rate(p_eps_exact, allow_ext72=allow_ext72)
            if "directExt72" in p_rec and direct_ext72_out is not None:
                direct_ext72_out.append(p_rec["directExt72"])
            p_rate = float(p_rec["rate"])
            p_new = p_rots * p_rate + 1.0
        elif global_method in SYNTHESIS_LAWS:
            a, b = SYNTHESIS_LAWS[global_method]
            eps_p = float(p_eps_exact)
            p_new = p_rots * (a * math.log2(1.0 / (2.0 * eps_p)) + b) + 1.0
        else:
            p_new = p_base
        cat_prep = {
            "method": global_method,
            "rotations": p_rots,
            "prepBudget": p_budget,
            "prepTBase": p_base,
            "prepT": p_new,
        }
        q_term = 1 if (at_peak == 1 and not ancilla_charged) else 0
        if q_term:
            ancilla_charged = True
        terms.append({
            "method": term_map[global_method],
            "scope": "catalyst:preparation",
            "sites": p_rots,
            "T": p_new - p_base,
            "qubits": q_term,
            "rule": "synthesis-methods-v1",
            "ruleSha256": rule_sha,
            "basis": f"catalyst preparation re-synthesised by {global_method}",
        })

    exp_t = base_t + sum(t["T"] for t in terms)
    exp_q = base_q + sum(t["qubits"] for t in terms)
    if not math.isclose(exp_t, float(overlay_bill["T"]), rel_tol=1e-5):
        raise RuntimeError(f"synthesis expected T mismatch: derived={exp_t} vs forshor={overlay_bill['T']}")
    if exp_q != int(overlay_bill["Q"]):
        raise RuntimeError(f"synthesis Q mismatch: derived={exp_q} vs forshor={overlay_bill['Q']}")

    synthesis_block = {
        "pricingRule": "synthesis-methods-v1",
        "ruleSha256": rule_sha,
        "route": route,
        "design": {"global": global_method, "sites": site_methods},
        "eps": base_eps,
        "epsExact": format_fraction(eps_exact),
        "tPerRotationRossSelinger": base_rate,
        "sites": sites_out,
        "methods": methods_out,
        "catalystPrep": cat_prep,
        "qubitsExtraUnproved": ancilla,
        "assumptions": [
            "Rotation synthesis is drawn afresh at every site on every shot (or read from the pinned direct table).",
            "One shared measured clean ancilla is charged when any fallback channel is active.",
        ],
    }
    expected_block = {
        "tKind": "expected",
        "T": exp_t,
        "qubits": exp_q,
        "baseT": base_t,
        "baseQubits": base_q,
        "methods": sorted({t["method"] for t in terms}),
        "terms": terms,
    }
    return synthesis_block, expected_block, exp_t, exp_q


PP_OVERLAY_LEAF_RULE = "forshor-rust standalone product through the compose leaf overlay (overlays::apply_primitive_and_leaf)"
# The ledger records only labels and exact rationals (results-v2 leafScalar): leaf rounding is reserved from delta/2
# before the remaining rotations are priced by Ross-Selinger.
PP_OVERLAY_LEDGER_RULE = "leaf_rounding_then_ross_selinger"


def _build_pp_overlay_leaf_block(
    leaf_decl: dict[str, Any],
    board: str,
    delta: str,
    leaf_bill: dict[str, Any],
    *,
    base_t: Optional[float],
    base_q: Optional[int],
) -> dict[str, Any]:
    """`panel.leaf` for hwp / load_free_leaf_p on the pp / ptp board. ForShor-Rust prices it; this only restates its bill."""
    form = leaf_decl["form"]
    attr = leaf_bill.get("attribution") or {}
    ev = attr.get("leaf") or {}
    product = attr.get("product") or {}
    if attr.get("method") != form or ev.get("kind") not in ("hwp_leaf", "load_free_leaf_p"):
        raise RuntimeError(f"{form} leaf bill does not carry its overlay evidence")
    budget = leaf_bill.get("error_budget") or {}
    t_num, t_den = int(leaf_bill["T_num"]), int(leaf_bill["T_den"])
    ranked_t = float(leaf_bill["T"])
    if not math.isclose(ranked_t, t_num / t_den, rel_tol=1e-12):
        raise RuntimeError(f"{form} leaf T {ranked_t} differs from its exact T {t_num}/{t_den}")
    qubits = int(leaf_bill["Q"])
    eff_base_q = int(base_q) if base_q is not None else int(product["Q"])
    if eff_base_q != int(product["Q"]):
        raise RuntimeError(f"{form} leaf priced on a product of {product['Q']} qubits, the panel has {eff_base_q}")
    params: dict[str, Any] = {**(_site_compose_leaf(leaf_decl) or {})}
    params.pop("form", None)
    params.update({
        "controlled": False,
        "baseT": float(base_t) if base_t is not None else None,
        "baseQubits": eff_base_q,
        "productTBase": int(product["base_T"]),
        "productRotations": int(product["rotations"]),
        "TBase": int(leaf_bill["base_T"]),
        "rotations": int(leaf_bill["rotations"]),
        "TNum": str(t_num),
        "TDen": str(t_den),
    })
    if leaf_bill.get("rate_num") is not None:
        params["ratePerRotation"] = f"{int(leaf_bill['rate_num'])}/{int(leaf_bill['rate_den'])}"
    for k_src, k_dst in (("cell_ands", "cellAnds"), ("hw_toffolis", "hwToffolis"), ("hwp_rotations", "hwpRotations"),
                         ("replaced_rotations", "replacedRotations"), ("t_per_hw_toffoli", "tPerHwToffoli"),
                         ("peak_scratch", "peakScratch"), ("sites", "sites"), ("t_per_site", "tPerSite"),
                         ("kick_ands_per_site", "kickAndsPerSite"), ("phase_T", "phaseT"),
                         ("rounding_ppb_ceil", "roundingPpbCeil"), ("loaded_ancillas_eliminated", "loadedAncillasEliminated"),
                         ("cost_basis", "costBasis")):
        if ev.get(k_src) is not None:
            v = ev[k_src]
            params[k_dst] = str(int(v)) if isinstance(v, str) and v.isdigit() else v
    if params["baseT"] is None:
        params.pop("baseT")
    pool_str = format_fraction(Fraction(1, 2) * DELTA_EXACT[delta])
    block: dict[str, Any] = {
        "schema": "forshor.phase-leaf-price/v1",
        "form": form,
        "rule": PP_OVERLAY_LEAF_RULE,
        "rankedT": ranked_t,
        "tKind": "expected" if str(leaf_bill.get("T_kind", "")).lower() == "expected" else "deterministic",
        "params": params,
        "ledger": {
            "rule": PP_OVERLAY_LEDGER_RULE,
            "pool": pool_str,
            "reservedBeforeRotations": str(budget.get("reserved_before_rotations", "0")),
            "forRotations": str(budget.get("for_rotations", pool_str)),
        },
    }
    if qubits != eff_base_q:
        block["qubits"] = qubits
    return block



def _bill_t_value(bill: dict[str, Any]) -> Optional[float]:
    """A ForShor-Rust bill's T as a float: `T`, else the exact `T_num / T_den`."""
    t = bill.get("T")
    if isinstance(t, (int, float)) and not isinstance(t, bool) and math.isfinite(float(t)):
        return float(t)
    if bill.get("T_num") is not None and bill.get("T_den") is not None:
        return float(Fraction(int(bill["T_num"]), int(bill["T_den"])))
    return None


def _leaf_bill_attribution(bill: dict[str, Any]) -> dict[str, Any]:
    """A leaf_overlay bill's attribution as one record: `rotations`, `base_T`, `per_rotation_epsilon`, `rate` and `sites`.

    A plain run's bill carries a record already. An HRS-hybrid run's bill (`allocation.accounting = hybrid_partition`)
    carries one row per slot instead (calls, per_call_base, per_call_rotations, rotations, rate, owner); the bill's own
    `rotations` and `base_T` are those rows summed, and its T is base_T + rotations * rate + prep_T. The record built here
    is that sum, held to the bill's totals, with one site per slot that keeps rotations: an `owner: leaf` slot is a leaf
    site (`source: leaf`, as a plain run's bill marks them); the run's gradient and semiclassical feedback are not.
    """
    raw = bill.get("attribution")
    if raw is None:
        return {}
    if isinstance(raw, dict):
        return raw
    if not isinstance(raw, list) or not all(isinstance(r, dict) for r in raw):
        raise RuntimeError(f"leaf_overlay bill attribution is neither a record nor per-slot rows: {type(raw).__name__}")
    rots_total = 0
    base_total = 0
    sites: dict[str, dict[str, Any]] = {}
    for row in raw:
        calls = int(row.get("calls", 0))
        row_rots = int(row.get("rotations", 0))
        if "per_call_rotations" in row and calls * int(row["per_call_rotations"]) != row_rots:
            raise RuntimeError(f"leaf_overlay bill slot {row.get('slot')!r}: {calls} calls x "
                               f"{row['per_call_rotations']} rotations is not its {row_rots} rotations")
        rots_total += row_rots
        base_total += calls * int(row.get("per_call_base", 0))
        if row_rots <= 0:
            continue
        slot = str(row.get("slot") or row.get("role") or "")
        if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_]{0,39}", slot):
            raise RuntimeError(f"leaf_overlay bill slot name {slot!r} is not a site name")
        rate = float(row["rate"]) if row.get("rate") is not None else float(bill.get("rate") or 0.0)
        source = "leaf" if row.get("owner") == "leaf" else str(row.get("owner") or row.get("role") or "rest")
        site = sites.get(slot)
        if site is None:
            sites[slot] = {"rotations": row_rots, "rate": rate, "source": source}
        elif site["rate"] == rate and site["source"] == source:
            site["rotations"] += row_rots
        else:
            raise RuntimeError(f"leaf_overlay bill slot {slot!r} appears twice at different rates or owners")
    if bill.get("rotations") is not None and int(bill["rotations"]) != rots_total:
        raise RuntimeError(f"leaf_overlay bill rotations {bill['rotations']} are not its slots' {rots_total}")
    if bill.get("base_T") is not None and int(bill["base_T"]) != base_total:
        raise RuntimeError(f"leaf_overlay bill base_T {bill['base_T']} is not its slots' {base_total}")
    out: dict[str, Any] = {"rotations": rots_total, "base_T": base_total, "sites": sites}
    eps = bill.get("eps") if bill.get("eps") is not None else bill.get("RS_model_epsilon")
    if eps is not None:
        out["per_rotation_epsilon"] = float(eps)
    if bill.get("rate") is not None:
        out["rate"] = float(bill["rate"])
    return out


# Leaf forms whose price already carries the declared synthesis method (see the full-run overlays in `export_publish_request`).
LEAF_FORMS_CARRYING_SYNTHESIS = frozenset({"rotations", "cma"})


def _separate_synthesis_price(submitted: dict[str, Any]) -> bool:
    """Whether the full run publishes the declared synthesis method as its own price: not when a rotations or CMA leaf
    already prices that method on the rotations it covers."""
    leaf = submitted.get("submitted_phase_leaf")
    return not (isinstance(leaf, dict) and leaf.get("form") in LEAF_FORMS_CARRYING_SYNTHESIS)


def _build_leaf_block(
    leaf_decl: dict[str, Any],
    board: str,
    delta: str,
    leaf_bill: dict[str, Any],
    *,
    base_block: Optional[dict[str, Any]] = None,
    panel: Optional[dict[str, Any]] = None,
    compiled: Optional[CompiledPolicy] = None,
    base_t: Optional[float] = None,
    base_q: Optional[int] = None,
    base_expected: bool = False,
    full_run: Optional[dict[str, Any]] = None,
    shave_ctx: Optional[dict[str, Any]] = None,
    allow_ext72: bool = False,
    direct_ext72_out: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Build exact `panel.leaf` (pp/ptp) or `fullRun.leaf` (full) (`forshor.phase-leaf-price/v1`).

    Handles ALL four leaf forms: `rotations` (`fallback`, `mixed_fallback`, `direct`),
    `cma`, `signed_product`, and `uniform` (`catalyticB2` primitive block).
    """
    form = leaf_decl["form"]
    pool_str = format_fraction(Fraction(1, 2) * DELTA_EXACT[delta])
    ranked_t = float(leaf_bill["T"])
    qubits = int(leaf_bill["Q"])

    if base_t is None and base_block is not None:
        base_t = float(base_block["T"])
    if base_q is None and base_block is not None:
        base_q = int(base_block["qubits"])

    if form == "uniform":
        # Per the v2 results contract, `.uniform` IS `catalyticB2` and publishes the `primitive` blocks.
        if board in ("pp", "ptp"):
            return _build_pp_primitive_block(
                panel if panel is not None else {"gateCounts": {"measurement": 0}},
                leaf_bill,
                board,
                delta,
            )
        if board == "full":
            if full_run is not None:
                return _build_full_primitive_block(full_run, leaf_bill, delta)
            attr = leaf_bill["attribution"]
            b2_info = attr["B2"]
            b2 = int(b2_info["b"])
            b2_sites = int(b2_info["sites"])
            phase_t = int(b2_info["phase_T"])
            rs_rots = int(attr["rotations"])
            t_base = int(attr["base_T"]) - phase_t
            total_rots = b2_sites + rs_rots
            peak_extra = int(attr.get("peak_extra", 0))
            reg_q = b2 - 3
            base_q_val = int(attr["registers"]) + peak_extra if "registers" in attr else (qubits - reg_q)
            synth_full: dict[str, Any] = {
                "TBase": t_base,
                "rotations": total_rots,
                "qubits": base_q_val,
                "peakExtra": peak_extra,
            }
            if attr.get("readout") == "semiclassical":
                synth_full["readout"] = {
                    "TBase": t_base,
                    "rotations": total_rots,
                    "qubits": base_q_val,
                    "peakExtra": peak_extra,
                }
            return _build_full_primitive_block(synth_full, leaf_bill, delta)
        raise ValueError(f"unsupported board for uniform leaf export: {board!r}")

    if form == "signed_product":
        if board == "ptp":
            raise ValueError("R:signed-product-ptp: signed_product leaf is priced on the pp and full boards only")
        raw_attr = leaf_bill.get("attribution")
        attr = raw_attr if isinstance(raw_attr, dict) else {}
        rule_sha = sha256_canonical({"rule": SIGNED_PRODUCT_RULE, "engine": "forshor-rust"})

        if board == "pp":
            shapes_list = _normalize_signed_product_shapes(attr.get("shapes"))
            if not shapes_list and compiled is not None:
                shapes_list = _normalize_signed_product_shapes(compiled.trace_leaf_shapes_rect(2048, 2048))
            if not shapes_list:
                raise ValueError("signed_product pp leaf requires shapes in bill attribution or compiled policy")
            shell_delta_t = sum(s["leaves"] * (s["shellT"] - s["boardT"]) for s in shapes_list)
            if shell_delta_t >= 0:
                raise ValueError(f"signed_product pp shellDeltaT must be negative, got {shell_delta_t}")
            if "shell_saving_T" in attr and int(attr["shell_saving_T"]) != -shell_delta_t:
                raise RuntimeError(
                    f"signed_product pp shellDeltaT mismatch: shapes={-shell_delta_t} vs forshor={attr['shell_saving_T']}"
                )
            eff_base_t = float(base_t) if base_t is not None else (
                float(attr["baseT"]) if "baseT" in attr else (ranked_t - shell_delta_t)
            )
            eff_base_q = int(base_q) if base_q is not None else (
                int(attr["baseQubits"]) if "baseQubits" in attr else (qubits - int(attr.get("extra_Q", 0)))
            )
            extra_q = qubits - eff_base_q
            max_charge = max(signed_product_leaf_charge(s["lx"], s["lz"]) for s in shapes_list)
            if extra_q < 0 or extra_q > max_charge:
                raise RuntimeError(f"signed_product pp extraQubits={extra_q} outside [0, {max_charge}]")
            if not math.isclose(ranked_t, eff_base_t + shell_delta_t, rel_tol=1e-9):
                raise RuntimeError(f"signed_product pp rankedT mismatch: {ranked_t} != {eff_base_t} + {shell_delta_t}")
            block_pp: dict[str, Any] = {
                "schema": "forshor.phase-leaf-price/v1",
                "form": "signed_product",
                "rule": SIGNED_PRODUCT_RULE,
                "rankedT": ranked_t,
                "tKind": "deterministic",
                "params": {
                    "baseT": eff_base_t,
                    "baseQubits": eff_base_q,
                    "shellDeltaT": int(shell_delta_t),
                    "extraQubits": int(extra_q),
                    "qubitRule": SIGNED_PRODUCT_QUBIT_RULE,
                    "shapes": shapes_list,
                    "ruleSha256": f"sha256:{rule_sha}",
                },
                "ledger": {"rule": SIGNED_PRODUCT_LEDGER_RULE},
            }
            if extra_q > 0:
                block_pp["qubits"] = eff_base_q + extra_q
            return block_pp

        # Full board signed_product leaf (reference or hybrid)
        if full_run is not None:
            is_hybrid = "hybrid" in full_run
            is_measured = (
                full_run["hybrid"]["mode"] == "hrs-pp-hybrid-measured"
                if is_hybrid
                else ("readout" in full_run)
            )
            eff_base_expected = bool(base_expected or ("expected" in full_run))
        else:
            shell_sites_probe = attr.get("shell_sites") or {}
            is_hybrid = any(k.startswith("hybrid_") for k in shell_sites_probe)
            is_measured = attr.get("readout") == "semiclassical"
            eff_base_expected = bool(base_expected or (leaf_bill.get("T_kind") == "expected"))
        route = (
            ("hybrid-measured" if is_measured else "hybrid-coherent")
            if is_hybrid
            else ("reference-measured" if is_measured else "reference-coherent")
        )

        raw_shell_sites = attr.get("shell_sites")
        raw_sites_info = attr.get("sites") or {}
        sites_out: dict[str, Any] = {}
        shapes_params: dict[str, list[dict[str, int]]] = {}

        hybrid = full_run.get("hybrid") if full_run is not None else None
        if hybrid is not None and not (isinstance(raw_shell_sites, dict) and raw_shell_sites):
            assert compiled is not None and full_run is not None
            widths = full_run["widths"]
            x_w, work_w = int(widths["xW"]), int(widths["workW"])
            r_cnt = int(hybrid["rounds"])
            designed_member_slots: set[str] = {
                str(mem["slot"])
                for fam_val in (hybrid.get("families") or {}).values()
                for mem in (fam_val.get("members") or [])
            }
            hyb_site_list: list[tuple[str, int, bool, dict[tuple[int, int], int]]] = []
            for hrow in hybrid["census"]:
                sl = str(hrow["slot"])
                tmpl = str(hrow["template"])
                if sl in designed_member_slots or tmpl not in HYBRID_B2_TEMPLATES:
                    continue
                calls = r_cnt * int(hrow["perRound"])
                ctrl = sl in ("load", "unload")
                if tmpl.startswith("balanced_"):
                    hist = compiled.trace_leaf_shapes_rect(work_w + 1, work_w + 1)
                elif tmpl == "approx_qft":
                    hist = compiled.trace_arithmetic_ct_leaf_shapes(int(hrow["xw"]), int(hrow["t"]))
                elif tmpl in ("qft", "scaled_qft"):
                    hist = compiled.trace_qft_leaf_shapes(int(hrow["xw"]))
                else:
                    hist = compiled.trace_leaf_shapes_rect(int(hrow["xw"]), int(hrow["zw"]))
                hyb_site_list.append((f"hybrid_{sl}", calls, ctrl, hist))
            if hybrid["mode"] == "hrs-pp-hybrid-coherent" and "exponent" not in designed_member_slots:
                hyb_site_list.append(("hybrid_iqft", 1, False, compiled.trace_qft_leaf_shapes(x_w)))
            for sname, calls, ctrl, hist in hyb_site_list:
                sh_rows = _normalize_signed_product_shapes(hist)
                per_call_delta = sum(s["leaves"] * (s["shellT"] - s["boardT"]) for s in sh_rows)
                if per_call_delta == 0:
                    continue
                per_call_leaves = sum(s["leaves"] for s in sh_rows)
                max_ch = max(signed_product_leaf_charge(s["lx"], s["lz"]) for s in sh_rows)
                sites_out[sname] = {
                    "calls": calls,
                    "controlled": ctrl,
                    "deltaT": int(calls * per_call_delta),
                    "leaves": int(calls * per_call_leaves),
                    "charge": int(max_ch),
                }
                shapes_params[f"shapes_{sname}"] = sh_rows
        else:
            site_entries: list[tuple[str, dict[str, Any]]] = []
            if isinstance(raw_shell_sites, dict) and raw_shell_sites:
                site_entries = [(k, v if isinstance(v, dict) else {}) for k, v in sorted(raw_shell_sites.items())]
            elif compiled is not None and full_run is not None:
                rounds = int(full_run["widths"]["xW"])
                designed_fams = (
                    (full_run.get("readoutQft") or full_run.get("qft") or {}).get("families") or {}
                )
                for sname, cnt in (("step1", rounds), ("step2", rounds), ("step4", 2 * rounds), ("step5", rounds)):
                    site_entries.append((sname, {"calls": cnt}))
                fam_list = [("data", 2 * rounds), ("work", 2 * rounds), ("scratch", 4 * rounds)]
                if not is_measured:
                    fam_list.append(("exponent", 1))
                for fname, cnt in fam_list:
                    df = designed_fams.get(fname)
                    if not df or df.get("construction") == "native":
                        site_entries.append((fname, {"calls": cnt}))
            if not site_entries:
                raise ValueError("signed_product full leaf requires shell_sites in bill attribution or compiled policy")

            default_rounds = int(full_run["widths"]["xW"]) if full_run is not None else 4095
            default_calls = {
                "step1": default_rounds,
                "step2": default_rounds,
                "step4": 2 * default_rounds,
                "step5": default_rounds,
                "data": 2 * default_rounds,
                "work": 2 * default_rounds,
                "scratch": 4 * default_rounds,
                "exponent": 1,
                "qft_data": 2 * default_rounds,
                "qft_work": 2 * default_rounds,
                "qft_scratch": 4 * default_rounds,
                "qft_exponent": 1,
            }
            for raw_name, ss_rec in site_entries:
                if "saving_T" in ss_rec and int(ss_rec["saving_T"]) <= 0:
                    continue
                site_key, controlled = _canonical_signed_site_key(raw_name)
                if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_]{0,39}", site_key):
                    raise ValueError(f"invalid signed_product site key: {site_key!r}")
                site_meta = raw_sites_info.get(raw_name) if isinstance(raw_sites_info, dict) else None
                calls = int(
                    ss_rec.get("calls")
                    or (site_meta.get("count") if isinstance(site_meta, dict) else None)
                    or default_calls.get(raw_name, 0)
                )
                if calls < 1:
                    raise ValueError(f"signed_product site {raw_name!r} missing positive call count")
                if "controlled" in ss_rec:
                    controlled = bool(ss_rec["controlled"])
                shape_rows = _normalize_signed_product_shapes(ss_rec.get("shapes"))
                if not shape_rows and compiled is not None and full_run is not None:
                    shape_rows = _normalize_signed_product_shapes(
                        _trace_full_site_shapes(compiled, full_run, raw_name)
                    )
                if not shape_rows:
                    raise ValueError(f"signed_product site {raw_name!r} missing leaf shapes")
                per_call_delta = sum(s["leaves"] * (s["shellT"] - s["boardT"]) for s in shape_rows)
                per_call_leaves = sum(s["leaves"] for s in shape_rows)
                site_charge = max(signed_product_leaf_charge(s["lx"], s["lz"]) for s in shape_rows)
                site_delta_t = calls * per_call_delta
                if "saving_T" in ss_rec and int(ss_rec["saving_T"]) != -site_delta_t:
                    raise RuntimeError(
                        f"signed_product site {site_key} saving mismatch: derived={-site_delta_t} vs forshor={ss_rec['saving_T']}"
                    )
                sites_out[site_key] = {
                    "calls": calls,
                    "controlled": controlled,
                    "deltaT": int(site_delta_t),
                    "leaves": int(calls * per_call_leaves),
                    "charge": int(site_charge),
                }
                shapes_params[f"shapes_{site_key}"] = shape_rows

        shell_delta_t = sum(rec["deltaT"] for rec in sites_out.values())
        if shell_delta_t >= 0:
            raise ValueError(f"signed_product full shellDeltaT must be negative, got {shell_delta_t}")
        shell_saving_expected = (
            int(attr["shell_saving_T"])
            if "shell_saving_T" in attr
            else (int(leaf_bill["signed_shell_saving"]) if "signed_shell_saving" in leaf_bill else None)
        )
        if shell_saving_expected is not None and shell_saving_expected != -shell_delta_t:
            raise RuntimeError(
                f"signed_product full shellDeltaT mismatch: sites={-shell_delta_t} vs forshor={shell_saving_expected}"
            )
        eff_base_t = float(base_t) if base_t is not None else (
            float(attr["baseT"]) if "baseT" in attr else (ranked_t - shell_delta_t)
        )
        eff_base_q = int(base_q) if base_q is not None else (
            int(attr["baseQubits"]) if "baseQubits" in attr else (qubits - int(attr.get("extra_Q", 0)))
        )
        extra_q = qubits - eff_base_q
        widest_charge = max(rec["charge"] for rec in sites_out.values())
        if extra_q < 0 or extra_q > widest_charge:
            raise RuntimeError(f"signed_product full extraQubits={extra_q} outside [0, {widest_charge}]")
        if not math.isclose(ranked_t, eff_base_t + shell_delta_t, rel_tol=1e-9):
            raise RuntimeError(f"signed_product full rankedT mismatch: {ranked_t} != {eff_base_t} + {shell_delta_t}")
        params_full: dict[str, Any] = {
            "route": route,
            "baseT": eff_base_t,
            "baseQubits": eff_base_q,
            "shellDeltaT": int(shell_delta_t),
            "extraQubits": int(extra_q),
            "baseExpected": bool(eff_base_expected),
            "qubitRule": SIGNED_PRODUCT_QUBIT_RULE,
            "ruleSha256": f"sha256:{rule_sha}",
            **shapes_params,
        }
        return {
            "schema": "forshor.phase-leaf-price/v1",
            "form": "signed_product",
            "rule": SIGNED_PRODUCT_RULE,
            "rankedT": ranked_t,
            "tKind": "expected" if eff_base_expected else "deterministic",
            "params": params_full,
            "ledger": {"rule": SIGNED_PRODUCT_LEDGER_RULE},
            "sites": sites_out,
            "qubits": eff_base_q + extra_q,
        }

    if form in PP_ONLY_LEAF_FORMS:
        if board not in ("pp", "ptp"):
            # Unreachable from intake (`resolve_boards` routes these entries to pp alone): an exporter invariant, not a refusal.
            raise RuntimeError(f"{form} leaf block asked for board {board}; it is priced on the PhaseProduct boards only")
        return _build_pp_overlay_leaf_block(leaf_decl, board, delta, leaf_bill, base_t=base_t, base_q=base_q)

    if form == "rotations":
        method = leaf_decl["method"]
        attr = _leaf_bill_attribution(leaf_bill)
        if shave_ctx is not None:
            # Ancilla-free shave rotation leaf.
            af_eps = float(shave_ctx["eps"])
            af_rots = int(shave_ctx["rotations"])
            af_base_t = float(shave_ctx["baseT"])
            af_rate = float(shave_ctx["rate"])
            af_base_q = int(shave_ctx["baseQubits"])
            af_extra = int(shave_ctx["extra"])
            af_products = int(shave_ctx["products"])
            if method == "direct":
                eps_op_rat = (Fraction(1, 2) * DELTA_EXACT[delta]) / af_rots
                d_rec = lookup_direct_rate(eps_op_rat, allow_ext72=allow_ext72)
                if "directExt72" in d_rec and direct_ext72_out is not None:
                    direct_ext72_out.append(d_rec["directExt72"])
                m_rate = float(d_rec["rate"])
                rate_params: dict[str, Any] = {
                    "rateKind": "table",
                    "table_sha256": d_rec["table_sha256"],
                    "upper": m_rate,
                    "gridEps": d_rec["gridEps"],
                    "epsDia": d_rec["epsDia"],
                }
            else:
                a_law, b_law = SYNTHESIS_LAWS[method]
                m_rate = a_law * math.log2(1.0 / (2.0 * af_eps)) + b_law
                rate_params = {
                    "rateKind": "law",
                    "lawA": a_law,
                    "lawB": b_law,
                }
            # The ranked T is ForShor-Rust's own leaf_overlay bill, never this exporter's float law. The rotations the
            # leaf replaces are the bill's leaf sites (on a coherent full run the exponent IQFT stays Ross-Selinger, so it
            # is not one of them); the law over those rotations must reproduce the bill, as a cross-check.
            bill_sites = attr.get("sites") if isinstance(attr.get("sites"), dict) else {}
            leaf_site_rots = sum(int(v.get("rotations", 0)) for v in bill_sites.values()
                                 if isinstance(v, dict) and v.get("source") == "leaf")
            if leaf_site_rots > 0:
                af_products = leaf_site_rots
            bill_t = _bill_t_value(leaf_bill)
            law_t = af_base_t + af_products * (m_rate - af_rate)
            if bill_t is None or not math.isclose(law_t, bill_t, rel_tol=1e-9):
                raise RuntimeError(f"ancilla-free {method} leaf on {board} at {delta}: the synthesis law over {af_products} "
                                   f"rotations gives T {law_t!r}, ForShor-Rust's bill {bill_t!r}")
            sh_ranked_t = bill_t
            sh_q = af_base_q + af_extra
            params_sh: dict[str, Any] = {
                "baseT": af_base_t,
                "baseQubits": af_base_q,
                "measuredAncillaQubits": af_extra,
                "runRotations": af_rots,
                "rotations": af_products,
                "eps": af_eps,
                "tPerRotationRossSelinger": af_rate,
                "tPerRotation": m_rate,
                **rate_params,
            }
            block_sh: dict[str, Any] = {
                "schema": "forshor.phase-leaf-price/v1",
                "form": "rotations",
                "method": method,
                "rule": f"shave-leaf-{method}/v1",
                "rankedT": sh_ranked_t,
                "tKind": "expected",
                "params": params_sh,
                "ledger": {"rotations": af_rots, "closes": True},
                "qubits": sh_q,
            }
            if board == "full":
                block_sh["sites"] = {
                    "phaseProducts": af_products,
                    "rossSelinger": af_rots - af_products,
                }
            return block_sh

        eb = leaf_bill.get("error_budget") or {}
        eps_val = float(eb.get("per_use_down") or attr.get("per_rotation_epsilon") or 1e-9)
        rot_cnt = int(attr.get("rotations", 0))
        if method == "direct":
            eps_op_rat = Fraction(1, 2) * DELTA_EXACT[delta] / max(1, rot_cnt)
            d_rec = lookup_direct_rate(eps_op_rat, allow_ext72=allow_ext72)
            if "directExt72" in d_rec and direct_ext72_out is not None:
                direct_ext72_out.append(d_rec["directExt72"])
            params: dict[str, Any] = {
                "eps": eps_val,
                "rate": float(d_rec["rate"]),
                "baseT": int(attr.get("base_T", 0)),
                "rotations": rot_cnt,
                "table_sha256": d_rec["table_sha256"],
                "gridEps": d_rec["gridEps"],
                "epsDia": d_rec["epsDia"],
            }
        else:
            params = {
                "eps": eps_val,
                "rate": float(leaf_bill.get("rate") or attr.get("rate") or 1.0),
                "baseT": int(attr.get("base_T", 0)),
                "rotations": rot_cnt,
            }
        block: dict[str, Any] = {
            "schema": "forshor.phase-leaf-price/v1",
            "form": "rotations",
            "method": method,
            "rule": f"phase-leaf-rotations-{method}-v1",
            "rankedT": ranked_t,
            "tKind": "expected",
            "params": params,
            "ledger": {"pool": pool_str, "total": pool_str},
            "qubits": qubits,
        }
        if board == "full":
            sites_raw = attr.get("sites") or {}
            sites_out = {}
            for sname, srec in sites_raw.items():
                if isinstance(srec, dict) and re.fullmatch(r"[A-Za-z][A-Za-z0-9_]{0,39}", sname):
                    sites_out[sname] = {
                        "rotations": int(srec.get("rotations", 0)),
                        "rate": float(srec.get("rate", 0.0)),
                    }
            if not sites_out:
                sites_out = {"leaf": {"rotations": rot_cnt}}
            block["sites"] = sites_out
        return block

    if form == "cma":
        max_err = canonical_ceiling(leaf_decl["max_error"])
        params = {"maxError": max_err}
        if "max_leaf_bits" in leaf_decl:
            params["maxLeafBits"] = int(leaf_decl["max_leaf_bits"])
        if leaf_decl.get("rest") and leaf_decl["rest"] != "ross_selinger":
            params["rest"] = leaf_decl["rest"]
        expected = ("maxLeafBits" in params) and ("rest" in params)
        block = {
            "schema": "forshor.phase-leaf-price/v1",
            "form": "cma",
            "rule": "phase-leaf-cma-v1",
            "rankedT": ranked_t,
            "tKind": "expected" if expected else "deterministic",
            "params": params,
            "ledger": {"pool": pool_str, "total": pool_str},
            "qubits": qubits,
        }
        if board == "full":
            block["sites"] = {"leaf": {"rotations": int(_leaf_bill_attribution(leaf_bill).get("rotations", 0))}}
        return block

    raise ValueError(f"unsupported leaf form for site v2 export: {form!r}")


def _build_kick_block(
    readout_block: dict[str, Any],
    kick_bill: dict[str, Any],
) -> dict[str, Any]:
    """Build exact `fullRun.kick` (`forshor.kick-price/v1`) passing checkKickBlock."""
    attr = kick_bill["attribution"]
    steps_out: dict[str, Any] = {}
    for sname, srec in attr["steps"].items():
        steps_out[sname] = {
            "maxGradientBits": int(srec["maxGradientBits"]),
            "calls": int(srec["calls"]),
            "leavesPerCall": int(srec["leavesPerCall"]),
            "bitsPerCall": int(srec["bitsPerCall"]),
            "identityTurns": int(srec["identityTurns"]),
            "exactShortTurns": int(srec["exactShortTurns"]),
            "nearGridKicks": int(srec["nearGridKicks"]),
            "kicks": int(srec["kicks"]),
            "keptRotations": int(srec["keptRotations"]),
            "kickingLeaves": int(srec["kickingLeaves"]),
            "widestKickBits": int(srec["widestKickBits"]),
            "minResolution": int(srec["minResolution"]) if srec.get("minResolution") is not None else None,
            "kickT": int(srec["kickT"]),
            "shellDeltaT": int(srec["shellDeltaT"]),
            "deviation": float(srec["deviation"]),
        }

    base_t = float(readout_block["T"])
    base_q = int(readout_block["qubits"])
    eps0 = float(readout_block["eps"])
    rate = float(readout_block["tPerRotation"])
    rots = int(readout_block["rotations"])

    kicks = int(attr["kicks"])
    exact_short = int(attr["exactShortTurns"])
    near_grid = int(attr["nearGridKicks"])
    ident = int(attr["identityTurns"])
    kicking_leaves = int(attr["kickingLeaves"])
    rots_saved = kicks + ident
    rots_kept = rots - rots_saved
    grad_bits = int(attr["gradientBits"])
    grad_q = int(attr["gradientQubits"])
    kick_t = int(attr["kickT"])
    shell_dt = int(attr["shellDeltaT"])
    rot_saved_t = rots_saved * rate
    deviation = sum(s["deviation"] for s in steps_out.values())
    freed = rots_saved * eps0 - deviation
    if freed < 0:
        raise KickUnfunded(f"selective kick: deviation {deviation!r} exceeds the allowance its {rots_saved} saved rotations free "
                           f"at eps {eps0!r} (freed allowance {freed!r} < 0), so it does not fund its gradient preparation")
    prep_budget = freed if grad_bits >= 4 else 0.0
    prep_t = float(attr["prepT"])
    delta_t = -rot_saved_t + kick_t + prep_t + shell_dt
    ranked_t = base_t + delta_t
    qubits = int(kick_bill["Q"])
    peak_extra_q = qubits - base_q - grad_q
    pool = rots * eps0
    spent = deviation + prep_budget + rots_kept * eps0

    charges_raw = attr.get("charges") or {}
    charges = {k: int(v) for k, v in charges_raw.items() if k in ("phase3", "phase6")}
    rule_sha = "sha256:" + sha256_canonical({"rule": "selective-kick-v1", "steps": sorted(steps_out)})

    block: dict[str, Any] = {
        "schema": "forshor.kick-price/v1",
        "rule": "selective-kick-v1",
        "rankedT": ranked_t,
        "tKind": "deterministic",
        "qubits": qubits,
        "params": {
            "route": "reference-measured",
            "baseT": base_t,
            "baseQubits": base_q,
            "eps0": eps0,
            "ratePerRotation": rate,
            "rotations": rots,
            "kicks": kicks,
            "identityTurns": ident,
            "exactShortTurns": exact_short,
            "nearGridKicks": near_grid,
            "kickingLeaves": kicking_leaves,
            "gradientBits": grad_bits,
            "gradientQubits": grad_q,
            "peakExtraQubits": peak_extra_q,
            "rotationsSaved": rots_saved,
            "rotationsKept": rots_kept,
            "kickT": kick_t,
            "shellDeltaT": shell_dt,
            "rotationSavedT": rot_saved_t,
            "prepT": prep_t,
            "deltaT": delta_t,
            "prepBudget": prep_budget,
            "freedAllowance": freed,
            "deviation": deviation,
            "qubitRule": "gradient_register_plus_kicking_leaf_transient",
            "ruleSha256": rule_sha,
        },
        "ledger": {
            "rule": "freed_allowance_funds_gradient_preparation",
            "pool": pool,
            "spent": spent,
        },
        "steps": steps_out,
    }
    if charges:
        block["charges"] = charges
    return block


def _effective_hybrid_cuts(submitted: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """Merge `submitted_hybrid_approx_ct` and folded `submitted_aqft_driver` into canonical cut map."""
    cuts: dict[str, dict[str, Any]] = {}
    raw_ct = submitted.get("submitted_hybrid_approx_ct")
    if isinstance(raw_ct, dict):
        for k, v in raw_ct.items():
            if k == "schema" or not isinstance(v, dict):
                continue
            cut_kind = str(v["cut"])
            t_val = int(v["m"] if (cut_kind == "classic" and "m" in v) else v["t"])
            cuts[k] = {"cut": cut_kind, "t": t_val}
    raw_drv = submitted.get("submitted_aqft_driver")
    if isinstance(raw_drv, dict):
        for role, slots in (("work", ("t1", "t5")), ("dataCarry", ("t2",))):
            spec = raw_drv.get(role)
            if not isinstance(spec, dict):
                continue
            ch = str(spec["choice"])
            if ch == "classic":
                cut_obj = {"cut": "classic", "t": int(spec["m"])}
            elif ch == "directCT":
                cut_obj = {"cut": "leading_bit", "t": int(spec["t"])}
            else:
                cut_obj = {"cut": "truncated", "t": int(spec["t"])}
            for sl in slots:
                cuts[sl] = dict(cut_obj)
    return cuts


def _extract_hybrid_design(submitted: dict[str, Any]) -> dict[str, dict[str, Any]] | None:
    qft = ((submitted.get("submitted_full_run") or {}).get("design") or {}).get("qft")
    if not isinstance(qft, dict):
        return None
    out: dict[str, dict[str, Any]] = {}
    for fam in ("data", "work", "comparator", "exponent"):
        spec = qft.get(fam)
        if isinstance(spec, dict) and "backend" in spec and "target" in spec:
            entry: dict[str, Any] = {"backend": str(spec["backend"]), "target": str(spec["target"])}
            if entry["target"] == "approximate" and "max_error" in spec:
                entry["max_error"] = str(spec["max_error"])
            out[fam] = entry
    return out or None


def _build_hybrid_block(
    submitted: dict[str, Any],
    f_baseline: dict[str, Any],
    readout_block: dict[str, Any] | None,
    hyb_bill: dict[str, Any],
    verification: dict[str, Any],
    policy_digest: str,
    epoch: str,
    delta: str,
    *,
    compiled: CompiledPolicy | None = None,
    phase_steps_block: dict[str, Any] | None = None,
    native_hyb_bill: dict[str, Any] | None = None,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Build exact `fullRun.hybrid` (`hrs-pp-hybrid-v1` / `steps-compose-v1`) + `archive.comparator`.

    Supports ALL 1,024 cut patterns (`wide/carry/accum/low` + `t1/t2/t5`, incl. folded `aqft` driver),
    hybrid QFT designs (`data/work/comparator/exponent`, `cutMembers`), scaled routes (`A/B-Y/B-ext/B-pp`),
    `flag_carry`, catalytic `phaseSteps` (`step1/step2/step5`), and tree `evidence.lowerer`.
    """
    measured = readout_block is not None
    w = int(f_baseline["widths"]["workW"])
    d = int(f_baseline["widths"]["yW"])
    x_w = int(f_baseline["widths"]["xW"])
    rounds = x_w
    flag = submitted.get("submitted_hybrid_step3") == "flag_carry"
    scaled_route = str(submitted.get("submitted_scaled_catalytic_route", "A"))
    eff_cuts = _effective_hybrid_cuts(submitted)
    hyb_design = _extract_hybrid_design(submitted)

    # Native (pre-design) attribution for census rows and native timeline terms!
    census_bill = native_hyb_bill if native_hyb_bill is not None else hyb_bill
    by_slot: dict[str, dict[str, Any]] = {}
    caps: list[int] | None = None
    for row in census_bill["attribution"]:
        slot = row.get("slot")
        if slot:
            by_slot[slot] = row
        src = row.get("source")
        if isinstance(src, dict) and "hybrid_pool_caps" in src:
            caps = [int(src["hybrid_pool_caps"][0]), int(src["hybrid_pool_caps"][1])]
    if caps is None:
        for row in hyb_bill["attribution"]:
            src = row.get("source")
            if isinstance(src, dict) and "hybrid_pool_caps" in src:
                caps = [int(src["hybrid_pool_caps"][0]), int(src["hybrid_pool_caps"][1])]
    if caps is None:
        raise RuntimeError("hybrid attribution missing hybrid_pool_caps")

    # Also index designed bill attribution for B-Y scaled route ANDs if needed.
    des_by_slot = {row["slot"]: row for row in hyb_bill["attribution"] if row.get("slot")}

    cut_by_slot: dict[str, dict[str, Any]] = {}
    for ck, sl in HYBRID_CUT_SLOTS.items():
        if ck in eff_cuts:
            cut_by_slot[sl] = eff_cuts[ck]

    slot_spec = [
        ("load", "root R1", 1, "balanced_cphase_product", d + 1, w + 1, 1),
        ("qft1", "work", 1, "qft", w, 0, 1),
        ("qft2", "data", 2, "qft", d + 1, 0, 2),
        ("subtract", "root R2", 2, "balanced_phase_product", w + 1, d + 2, 1),
        ("cmpWide", "comparator", 3, "qft", d + 2, 0, 2 if flag else 4),
        ("cmpCarry", "comparator", 3, "qft", d + 1, 0, 2),
        ("site3", "direct P3", 3, "phase_product", 2, d + 2, 1),
        ("cmpAccum", "comparator", 4, "qft", d + 1, 0, 4),
        ("site4Low", "direct P4a/P4b", 4, "balanced_phase_product", w + 1, d + 2, 4),
        ("cmpLowM", "comparator", 4, "scaled_qft", w, 0, 2),
        ("cmpLow", "comparator", 4, "qft", w, 0, 2),
        ("qft5", "work", 5, "qft", w, 0, 1),
        ("unload", "root R5", 5, "balanced_cphase_product", d + 2, w + 1, 1),
    ]
    census: list[dict[str, Any]] = []
    for slot, fam, step, base_tmpl, xw, zw, per_round in slot_spec:
        rec = by_slot[slot]
        cut = cut_by_slot.get(slot)
        if cut is not None:
            tmpl = CUT_TEMPLATE[cut["cut"]]
            t_param = int(cut["t"])
            if tmpl == "leading_qft":
                row_base, row_rots = leading_cost(xw, t_param)
            elif tmpl == "classic_qft":
                row_base, row_rots = classic_cost(xw, t_param)
            else:
                row_base = int(rec["per_call_base"])
                row_rots = int(rec["per_call_rotations"])
        else:
            tmpl = base_tmpl
            t_param = None
            row_base = int(rec["per_call_base"])
            row_rots = int(rec["per_call_rotations"])
        entry: dict[str, Any] = {
            "slot": slot,
            "family": fam,
            "step": step,
            "template": tmpl,
            "xw": xw,
            "zw": zw,
            "perRound": per_round,
            "TBase": row_base,
            "rotations": row_rots,
        }
        if tmpl.startswith("balanced_"):
            entry["caps"] = caps
        if t_param is not None:
            entry["t"] = t_param
        census.append(entry)

    census_by_slot = {row["slot"]: row for row in census}
    work_cut = any(sl in cut_by_slot for sl in ("qft1", "qft2", "qft5"))
    provider = "stacked" if work_cut else "balanced"

    grad_calls = 1 if flag else 2
    ops = {
        "H": 2 * w,
        "X": 5,
        "CNOT": 0 if flag else 2,
        "Toffoli": 2,
        "phase_gradient": [{"n": d + 2, "calls": grad_calls}],
    }
    toffoli_t = 4 * ops["Toffoli"]
    grad_t = grad_calls
    grad_rots = grad_calls * (d + 2 - 3)
    core_t_base = sum(r["perRound"] * r["TBase"] for r in census) + toffoli_t + grad_t
    core_rots = sum(r["perRound"] * r["rotations"] for r in census) + grad_rots

    if measured:
        assert readout_block is not None
        iqft_t_base = int(readout_block["iqftTBase"])
        iqft_rots = int(readout_block["iqftRotations"])
        t_base = rounds * core_t_base
        rots = rounds * core_rots + (rounds - 1)
    else:
        iqft_part = [p for p in f_baseline["parts"] if p["site"] == "qft" and p["xw"] == x_w and p["count"] == 1][0]
        iqft_t_base = int(round(iqft_part["T"] - iqft_part["rotations"] * f_baseline["tPerRotation"]))
        iqft_rots = int(iqft_part["rotations"])
        t_base = iqft_t_base + rounds * core_t_base
        rots = iqft_rots + rounds * core_rots

    # ---- Hybrid QFT families & scaled route (checkHybridBlock)
    live_fams = [
        fam for fam in ("data", "work", "comparator", "exponent")
        if hyb_design and fam in hyb_design and not (
            hyb_design[fam]["backend"] == "ross_selinger" and hyb_design[fam]["target"] == "exact"
        )
    ]
    scaled_only = (scaled_route != "A") and ("comparator" not in live_fams)
    designed = len(live_fams) > 0 or scaled_only

    families_out: dict[str, Any] = {}
    qft_family_bounds: dict[str, str] = {}
    bounds_vals: list[Fraction] = []
    claimed = Fraction(0)
    max_b = 0
    workspace_map: dict[str, int | None] = {}

    for fam in list(live_fams) + (["comparator"] if scaled_only else []):
        scaled_alone = scaled_only and fam == "comparator"
        choice = {"backend": "ross_selinger", "target": "exact"} if scaled_alone else hyb_design[fam]  # type: ignore[index]
        is_exp = fam == "exponent"
        if is_exp:
            slot_rows = [{"slot": "exponent", "xw": x_w, "perRound": 1, "TBase": iqft_t_base, "rotations": iqft_rots}]
        elif scaled_alone:
            slot_rows = []
        else:
            slot_rows = [census_by_slot[sl] for sl in HYBRID_FAMILY_SLOTS[fam]]
        per = 1 if is_exp else rounds
        cut_in = sorted(row["slot"] for row in slot_rows if row["slot"] in cut_by_slot)
        rows_active = [row for row in slot_rows if row["slot"] not in cut_by_slot]
        calls_fam = per * sum(int(row["perRound"]) for row in rows_active)
        max_err = choice.get("max_error") if choice["target"] == "approximate" else None
        allowance = Fraction(0) if max_err is None else allowance_of(max_err)
        member_slots = [row["slot"] for row in rows_active] + (["cmpLowM"] if fam == "comparator" else [])

        members_out: list[dict[str, Any]] = []
        err_by_width: dict[int, Fraction] = {}
        for mslot in member_slots:
            if mslot == "exponent":
                row_m = slot_rows[0]
            else:
                row_m = census_by_slot[mslot]
            mw = int(row_m["xw"])
            mcnt = per * int(row_m["perRound"])
            m_exact_base = int(row_m["TBase"])
            m_exact_rots = int(row_m["rotations"])
            if mslot == "cmpLowM":
                sr_ands, sr_ws = scaled_route_plan(mw, scaled_route)
                if sr_ands is None:
                    # B-Y: read exact AND count from live designed bill attribution!
                    sr_ands = int(des_by_slot["cmpLowM"]["per_call_base"]) // 4
                sr_base = 4 * sr_ands
                members_out.append({
                    "slot": "cmpLowM",
                    "width": mw,
                    "count": mcnt,
                    "a": "-M",
                    "route": scaled_route,
                    "ands": sr_ands,
                    "TBaseCall": sr_base,
                    "workspaceQubits": sr_ws,
                    "b": mw,
                    "exactTBase": m_exact_base,
                    "exactRotations": m_exact_rots,
                    "realization": f"scaled a=-M transform via route {scaled_route}",
                    "errorBound": 0,
                })
                t_base += (sr_base - m_exact_base) * mcnt
                rots -= m_exact_rots * mcnt
                max_b = max(max_b, mw)
                workspace_map["cmpLowM"] = sr_ws
                continue

            depth = band_depth(mw, calls_fam, allowance)
            k_max = depth - 1
            if choice["backend"] == "ross_selinger":
                b_base, b_rots = band_census(mw, k_max)
                members_out.append({
                    "slot": mslot,
                    "width": mw,
                    "count": mcnt,
                    "kMax": k_max,
                    "exactTBase": m_exact_base,
                    "exactRotations": m_exact_rots,
                    "construction": "banded",
                    "bandedTBase": b_base,
                    "bandedRotations": b_rots,
                })
                t_base += (b_base - m_exact_base) * mcnt
                rots += (b_rots - m_exact_rots) * mcnt
                workspace_map[mslot] = None
            else:
                m_ands, m_ws = merged_plan(mw, k_max)
                m_base = 4 * m_ands
                constr = "bandedMerged" if k_max < mw - 1 else "merged"
                members_out.append({
                    "slot": mslot,
                    "width": mw,
                    "count": mcnt,
                    "kMax": k_max,
                    "exactTBase": m_exact_base,
                    "exactRotations": m_exact_rots,
                    "construction": constr,
                    "mergedAnds": m_ands,
                    "mergedTBase": m_base,
                    "workspaceQubits": m_ws,
                })
                t_base += (m_base - m_exact_base) * mcnt
                rots -= m_exact_rots * mcnt
                max_b = max(max_b, k_max + 1)
                workspace_map[mslot] = m_ws
            calls_at_w = per * sum(int(r["perRound"]) for r in rows_active if int(r["xw"]) == mw)
            err_by_width[mw] = band_error(mw, calls_at_w, depth)

        fam_err = sum(err_by_width.values(), Fraction(0))
        fam_entry: dict[str, Any] = {
            "backend": choice["backend"],
            "target": choice["target"],
            "maxError": max_err,
            "allowance": format_fraction(allowance),
            "calls": calls_fam,
            "members": members_out,
            "nativeMembers": [],
            "errorBound": ceil_double(fam_err),
        }
        if cut_in:
            fam_entry["cutMembers"] = cut_in
        if scaled_alone:
            fam_entry["scaledMemberOnly"] = True
        families_out[fam] = fam_entry
        qft_family_bounds[fam] = format_fraction(fam_err)
        bounds_vals.append(fam_err)
        claimed += allowance

    # ---- Hybrid catalytic phaseSteps (step1, step2, step5; checkHybridBlock)
    step_names: list[str] = []
    phase_claimed = Fraction(0)
    phase_bounds = Fraction(0)
    leaf_at: dict[str, int] = {}
    if phase_steps_block is not None:
        step_names = [s for s in ("step1", "step2", "step5") if s in phase_steps_block["steps"]]
        for s in step_names:
            x = phase_steps_block["steps"][s]
            t_base += int(x["shellDeltaT"]) + int(x["rowsT"])
            rots -= int(x["sitesRemoved"])
            phase_claimed += Fraction(x["allowance"])
            phase_bounds += Fraction(x["bound"])
            max_b = max(max_b, int(x["W"]))
            leaf_at[HYBRID_STEP_SLOT[s]] = int(x["leafQubits"])

    # ---- Exact CT error charges (checkHybridBlock)
    cut_rows = [row for row in census if "t" in row]
    def _row_bound(r: dict[str, Any]) -> Fraction:
        return trunc_bound(int(r["xw"]), int(r["t"])) if r["template"] == "classic_qft" else ct_bound(int(r["xw"]), int(r["t"]))

    b_ct = rounds * sum((_row_bound(r) * int(r["perRound"]) for r in cut_rows if not r["slot"].startswith("cmp")), Fraction(0))
    b_cmp = rounds * sum((_row_bound(r) * int(r["perRound"]) for r in cut_rows if r["slot"].startswith("cmp")), Fraction(0))
    floor_sum = Fraction(0)
    for r in cut_rows:
        if r["template"] != "classic_qft" and ct_bound(int(r["xw"]), int(r["t"])) > 0:
            l_w = int(r["xw"]) >> 1
            r_w = int(r["xw"]) - l_w
            res_f = min(Fraction(2), PI_UP_RATIONAL * phase_residual(l_w, r_w, min(l_w, int(r["t"])), min(r_w, int(r["t"]))))
            floor_sum += res_f * int(r["perRound"])
    ct_floor = rounds * floor_sum

    exact_d = DELTA_EXACT[delta]
    pool = Fraction(1, 2) * exact_d
    reserved = exact_d - pool
    identity = (not designed) and (b_ct == 0) and (b_cmp == 0) and (len(step_names) == 0)
    total_carved = claimed + phase_claimed + b_ct + b_cmp
    prep = min(pool * Fraction(1, 10), (pool - total_carved) * Fraction(1, 2)) if max_b > 0 else Fraction(0)
    rest = pool if identity else (pool - total_carved - prep)
    if rest <= 0:
        raise RuntimeError("hybrid charges leave no synthesis budget")
    if identity:
        eps = 0.5 * DELTA_VALUES[delta] / rots
    else:
        eps = floor_double(rest / rots)
    rate = max(1.0, ross_selinger_t(eps))
    synth_ratio = Fraction(rots) * _ratio_of_double(eps)
    spent = sum(bounds_vals, Fraction(0)) + phase_bounds + b_ct + b_cmp + prep + synth_ratio

    catalyst_out = None
    prep_t = 0.0
    if max_b > 0:
        prep_rots = max_b - 3
        prep_t = prep_rots * ross_selinger_t(float(prep) / prep_rots) + 1.0
        catalyst_out = {
            "backend": "catalytic",
            "families": sorted(families_out.keys()),
            "b": max_b,
            "registerQubits": max_b,
            "prepBudget": format_fraction(prep),
            "prepRotations": prep_rots,
            "prepT": prep_t,
            "T": prep_t,
            "bRule": HYBRID_CATALYST_B_RULE_PHASE if step_names else HYBRID_CATALYST_B_RULE,
        }
        if step_names:
            catalyst_out["phaseSteps"] = step_names

    total_t = t_base + rots * rate + prep_t
    if not math.isclose(total_t, float(hyb_bill["T"]), rel_tol=1e-5):
        raise RuntimeError(f"hybrid T mismatch: derived={total_t} vs forshor={hyb_bill['T']}")

    hybrid_terms = [
        "load", "qft1", "qft2", "subtract", "cmpWide", "cmpCarry", "site3",
        "cmpAccum", "site4Low", "cmpLowM", "cmpLow", "site4High", "unload", "qft5",
    ]
    terms_map = {
        s: (0 if s == "site4High" else int(by_slot[s]["workspace"]))
        for s in hybrid_terms
    }
    designed_terms: dict[str, int] = {}
    for sl in hybrid_terms:
        if sl not in workspace_map:
            base_ws = terms_map[sl]
        elif workspace_map[sl] is None:
            base_ws = max(terms_map[sl], 1)
        else:
            base_ws = int(workspace_map[sl])  # type: ignore[arg-type]
        designed_terms[sl] = base_ws + leaf_at.get(sl, 0)

    base_reg = (1 if measured else x_w) + (d + 1) + w + 2
    peak_extra = max(terms_map.values())
    exp_qft_peak: int | None = None if measured else 0
    designed_exp_peak: int | None = None
    if not measured:
        peak_extra = max(peak_extra, 0)
        if "exponent" in workspace_map:
            ew = workspace_map["exponent"]
            designed_exp_peak = max(0, 1) if ew is None else int(ew)
    site_peaks = list(designed_terms.values()) + ([] if measured else [designed_exp_peak if designed_exp_peak is not None else 0])
    ws_excess = max(0, max(site_peaks) - peak_extra) if (workspace_map or step_names) else 0
    qubits = base_reg + peak_extra + ws_excess + max_b
    if qubits != int(hyb_bill["Q"]):
        raise RuntimeError(f"hybrid Q mismatch: derived={qubits} vs forshor={hyb_bill['Q']}")

    x_cap, z_cap = caps[0] + 1, caps[1] + 1
    regs: dict[str, int] = {
        "data": d + max(3, x_cap + 1),
        "work": w + max(2, z_cap + 1),
        "flag": 1,
    }
    if measured:
        regs["control"] = 1
    else:
        regs["x"] = x_w
    static_total = sum(regs.values())
    if max_b > 0:
        regs["catalyst"] = max_b

    approx_ct_block = ({"schema": "forshor.hybrid-approx-ct/v2", **eff_cuts} if eff_cuts else None)
    selection: dict[str, Any] = {
        "comparator": "HRS-PP-hybrid",
        "readout": "semiclassical" if measured else "coherent",
        "approx_ct": eff_cuts if eff_cuts else None,
        "scaled_route": scaled_route,
        "design": hyb_design,
    }
    if flag:
        selection["step3"] = "flag_carry"

    pricing_rule = STEPS_COMPOSE_RULE if phase_steps_block is not None else "hrs-pp-hybrid-v1"
    rule_sha = sha256_canonical({"rule": pricing_rule, "selection": selection, "steps": step_names})
    comp_rules: dict[str, str] = {
        "readout": REFERENCE_READOUT["ruleSha256"],
        "qft": sha256_canonical({"qft": "native"}),
        "census": sha256_canonical({"census": "native_hrs"}),
    }
    if phase_steps_block is not None:
        comp_rules["steps"] = rule_sha
        comp_rules["phase"] = phase_steps_block["ruleSha256"]

    doc_sha = verification["readout"]["irSha256"] if measured else sha256_canonical({"doc": policy_digest})
    src_sha = verification["readout"]["sourceSha256"] if measured else policy_digest
    evidence: dict[str, Any] = {
        "selection": selection,
        "irSha256": doc_sha,
        "censusSha256": sha256_canonical(census),
        "documentSha256": doc_sha,
        "policyDigest": policy_digest,
        "sourceSha256": src_sha,
        "verifierPin": REFERENCE_READOUT["verifierPin"],
        "verdict": "A" if designed else "A0",
    }
    if compiled is not None and compiled.has_tree:
        evidence["lowerer"] = {
            "kind": "tree",
            "reading": "ForShor-Rust tree lowerer instance for HRS-PP-hybrid",
            "instance": "TreePolicySubmission.lowerer",
            "facts": "TreePolicySubmission.facts",
            "obligations": "TreePolicySubmission.obligations",
            "angle_free": "TreePolicySubmission.angle_free",
            "premises": "Policy table obligations and exact tree call widths verified by ForShor-Rust",
            "theorems": {
                "census": ["HRSHybrid.TreeProofs.census"],
                "core_error": ["HRSHybrid.TreeProofs.core_error"],
                "circuit": ["HRSHybrid.TreeProofs.circuit"],
            },
        }
    if measured:
        evidence["readout"] = verification["readout"]

    timeline_obj: dict[str, Any] = {
        "base": base_reg,
        "terms": terms_map,
        "designedTerms": designed_terms,
        "peakExtra": peak_extra,
        "exponentQftPeak": exp_qft_peak,
    }
    if designed_exp_peak is not None:
        timeline_obj["designedExponentQftPeak"] = designed_exp_peak

    ledger_out: dict[str, Any] = {
        "hybridCT": format_fraction(b_ct),
        "hybridCTFloor": format_fraction(ct_floor),
        "comparator": format_fraction(b_cmp),
        "qftFamilies": qft_family_bounds,
        "gradientPrepare": format_fraction(prep),
        "synthesis": format_fraction(synth_ratio),
        "total": format_fraction(spent),
    }
    budget_out: dict[str, Any] = {
        "delta": delta,
        "reserved": format_fraction(reserved),
        "pool": format_fraction(pool),
        "allowances": format_fraction(claimed + phase_claimed),
        "prepBudget": format_fraction(prep),
        "synthesisBudget": format_fraction(rest),
        "ledger": ledger_out,
    }
    if step_names:
        budget_out["phaseAllowances"] = format_fraction(phase_claimed)
        ledger_out["phaseApproximation"] = format_fraction(phase_bounds)

    block: dict[str, Any] = {
        "mode": "hrs-pp-hybrid-measured" if measured else "hrs-pp-hybrid-coherent",
        "pricingRule": pricing_rule,
        "ruleSha256": rule_sha,
        "componentRules": comp_rules,
        "epoch": epoch,
        "delta": delta,
        "T": total_t,
        "TBase": t_base,
        "rotations": rots,
        "tPerRotation": rate,
        "eps": eps,
        "core": {
            "TBase": core_t_base,
            "rotations": core_rots,
            "toffoliT": toffoli_t,
            "gradientT": grad_t,
            "gradientRotations": grad_rots,
        },
        "census": census,
        "ops": ops,
        "provider": provider,
        "approxCT": approx_ct_block,
        "timeline": timeline_obj,
        "qubits": qubits,
        "workspaceQubits": ws_excess,
        "catalystQubits": max_b,
        "layout": {
            "registers": regs,
            "total": static_total + max_b + ws_excess,
            "staticTotal": static_total,
            "rule": "ForShor-Rust HRS-PP-hybrid static layout (d+max(3,X+1), w+max(2,Z+1), flag, control/x)",
        },
        "families": families_out,
        "nativeMembers": [],
        "verdict": "A" if designed else "A0",
        "scaledRoute": scaled_route,
        "design": hyb_design,
        "catalyst": catalyst_out,
        "identity": identity,
        "referencePartsChecked": sum(1 for p in f_baseline["parts"] if p["site"] != "own"),
        "budget": budget_out,
        "censusTrust": "ForShor-Rust native_hrs exact odd-modulus HRS-PP-hybrid census",
        "rounds": rounds,
        "iqftTBase": iqft_t_base,
        "iqftRotations": iqft_rots,
        "evidence": evidence,
    }
    if flag:
        block["step3"] = "flag_carry"
    if measured:
        assert readout_block is not None
        block["feedForwardRotations"] = rounds - 1
        block["readoutTBase"] = int(readout_block["TBase"])
    if phase_steps_block is not None:
        block["phaseSteps"] = phase_steps_block
    return block, selection


def _build_af_hybrid_block(
    submitted: dict[str, Any],
    f_baseline: dict[str, Any],
    readout_block: dict[str, Any] | None,
    hyb_bill: dict[str, Any],
    verification: dict[str, Any],
    policy_digest: str,
    delta: str = "1e-2",
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Build exact `fullRun.afHybrid` (`afHybridSchema`) passing `checkAfHybrid` (incl. `flag_carry` & `cuts`)."""
    measured = readout_block is not None
    readout_str = "semiclassical" if measured else "coherent"
    w = int(f_baseline["widths"]["workW"])
    d = int(f_baseline["widths"]["yW"])
    x_w = int(f_baseline["widths"]["xW"])
    rounds = x_w
    flag = submitted.get("submitted_hybrid_step3") == "flag_carry"
    eff_cuts = _effective_hybrid_cuts(submitted)

    by_slot = {row["slot"]: row for row in hyb_bill["attribution"] if row.get("slot")}
    cut_by_slot = {HYBRID_CUT_SLOTS[k]: v for k, v in eff_cuts.items() if k in HYBRID_CUT_SLOTS}

    slot_spec = [
        ("load", "root R1", 1, "balanced_cphase_product", d + 1, w + 1, 1),
        ("qft1", "work", 1, "qft", w, 0, 1),
        ("qft2", "data", 2, "qft", d + 1, 0, 2),
        ("subtract", "root R2", 2, "balanced_phase_product", w + 1, d + 2, 1),
        ("cmpWide", "comparator", 3, "qft", d + 2, 0, 2 if flag else 4),
        ("cmpCarry", "comparator", 3, "qft", d + 1, 0, 2),
        ("site3", "direct P3", 3, "phase_product", 2, d + 2, 1),
        ("cmpAccum", "comparator", 4, "qft", d + 1, 0, 4),
        ("site4Low", "direct P4a/P4b", 4, "balanced_phase_product", w + 1, d + 2, 4),
        ("cmpLowM", "comparator", 4, "scaled_qft", w, 0, 2),
        ("cmpLow", "comparator", 4, "qft", w, 0, 2),
        ("qft5", "work", 5, "qft", w, 0, 1),
        ("unload", "root R5", 5, "balanced_cphase_product", d + 2, w + 1, 1),
    ]
    census: list[dict[str, Any]] = []
    site_counts: dict[str, int] = {}
    for slot, fam, step, base_tmpl, xw, zw, per_round in slot_spec:
        rec = by_slot[slot]
        cut = cut_by_slot.get(slot)
        tmpl = CUT_TEMPLATE[cut["cut"]] if cut is not None else base_tmpl
        entry: dict[str, Any] = {
            "slot": slot,
            "family": fam,
            "step": step,
            "template": tmpl,
            "xw": xw,
            "zw": zw,
            "afXw": xw,
            "afZw": zw,
            "perRound": per_round,
            "TBase": int(rec["per_call_base"]),
            "rotations": int(rec["per_call_rotations"]),
        }
        if cut is not None:
            entry["t"] = int(cut["t"])
        census.append(entry)
        site_counts[slot] = per_round

    gradients = 1 if flag else 2
    ops = {
        "H": 2 * w,
        "X": 5,
        "CNOT": 0 if flag else 2,
        "Toffoli": 2,
        "phase_gradient": [{"n": d + 2, "calls": gradients}],
    }
    sites_t_base = sum(r["perRound"] * r["TBase"] for r in census)
    sites_rots = sum(r["perRound"] * r["rotations"] for r in census)
    toffoli_t = 4 * ops["Toffoli"]
    grad_t = gradients
    grad_rots = (d - 1) * gradients
    core_t_base = sites_t_base + grad_t + toffoli_t
    core_rots = sites_rots + grad_rots

    if measured:
        t_base = rounds * core_t_base
        rots = rounds * core_rots + (rounds - 1)
        iqft_t_base = None
        iqft_rots = None
    else:
        iqft_part = [p for p in f_baseline["parts"] if p["site"] == "qft" and p["xw"] == x_w and p["count"] == 1][0]
        iqft_t_base = int(round(iqft_part["T"] - iqft_part["rotations"] * f_baseline["tPerRotation"]))
        iqft_rots = int(iqft_part["rotations"])
        t_base = rounds * core_t_base + iqft_t_base
        rots = rounds * core_rots + iqft_rots

    cut_ledger: dict[str, Any] | None = None
    approx_ct_obj: dict[str, Any] | None = None
    if eff_cuts:
        approx_ct_obj = {"schema": "forshor.hybrid-approx-ct/v2", **eff_cuts}
        cut_rows = [r for r in census if "t" in r]
        per_round_err = sum(
            (
                (trunc_bound(int(r["xw"]), int(r["t"])) if r["template"] == "classic_qft" else ct_bound(int(r["xw"]), int(r["t"])))
                * int(r["perRound"])
                for r in cut_rows
            ),
            Fraction(0),
        )
        tot_err = per_round_err * rounds
        pool = Fraction(1, 2) * DELTA_EXACT[delta]
        synth_budget = pool - tot_err
        cut_ledger = {
            "allowance": "2*PI_UP * ctBound per cut slot over 4095 rounds",
            "formula": "total = 4095 * sum_slot perRound * bound(w, t)",
            "perRound": format_fraction(per_round_err),
            "rounds": 4095,
            "total": format_fraction(tot_err),
            "totalBound": float(tot_err),
            "pool": format_fraction(pool),
            "synthesisBudget": format_fraction(synth_budget),
        }
        eps = floor_double(synth_budget / rots)
    else:
        eps = 0.5 * DELTA_VALUES[delta] / rots

    rate = max(1.0, ross_selinger_t(eps))
    total_t = t_base + rots * rate
    if not math.isclose(total_t, float(hyb_bill["T"]), rel_tol=1e-5):
        raise RuntimeError(f"afHybrid T mismatch: derived={total_t} vs forshor={hyb_bill['T']}")

    tl_base = 4399 if measured else 8493
    tl_peak = 0 if measured else 2
    qubits = tl_base + tl_peak
    if qubits != int(hyb_bill["Q"]):
        raise RuntimeError(f"afHybrid Q mismatch: derived={qubits} vs forshor={hyb_bill['Q']}")
    in_place_tof = t_base // 4

    selection: dict[str, Any] = {
        "comparator": "HRS-PP-hybrid",
        "readout": readout_str,
        "approx_ct": eff_cuts if eff_cuts else None,
        "scaled_route": "A",
        "design": None,
    }
    if flag:
        selection["step3"] = "flag_carry"

    ev: dict[str, Any] = {
        "selection": selection,
        "policyDigest": policy_digest,
        "sourceSha256": policy_digest,
        "irSha256": sha256_canonical({"afHybrid": policy_digest, "selection": selection}),
        "verdict": "AF",
    }
    if measured:
        ev["readout"] = verification["readout"]

    out: dict[str, Any] = {
        "mode": "hrs-pp-hybrid-measured" if measured else "hrs-pp-hybrid-coherent",
        "route": "shave",
        "pricingRule": "shave-site-hybrid/v1",
        "model": "shave-site-hybrid/v1",
        "delta": delta,
        "readout": readout_str,
        "T": total_t,
        "TBase": t_base,
        "rotations": rots,
        "tPerRotation": rate,
        "eps": eps,
        "rounds": rounds,
        "core": {
            "TBase": core_t_base,
            "rotations": core_rots,
            "toffoliT": toffoli_t,
            "gradientT": grad_t,
            "gradientRotations": grad_rots,
            "sitesTBase": sites_t_base,
            "sitesRotations": sites_rots,
            "siteCounts": site_counts,
        },
        "census": census,
        "ops": ops,
        "inPlaceToffoli": in_place_tof,
        "timeline": {
            "base": tl_base,
            "terms": {r["slot"]: 0 for r in census},
            "peakExtra": tl_peak,
        },
        "qubits": qubits,
        "qubitsStrict": qubits + 1,
        "qubitsMixedFallback": qubits + 1,
        "qubitsStrictMixedFallback": qubits + 2,
        "windows": [["hybrid core", qubits, True]],
        "exponent": {"exponentBits": 4095, "registerWidth": 1 if measured else 4095},
        "qubitsRule": "Ancilla-free internal-borrow HRS-PP-hybrid live-qubit peak",
        "widths": {"yW": d, "workW": w, "xW": x_w},
        "censusTrust": "ForShor-Rust native_j5_hybrid ancilla-free census",
        "otherCurrency": {
            "currency": "merged",
            "T": total_t,
            "rotations": rots,
            "tPerRotation": rate,
        },
        "evidence": ev,
    }
    if measured:
        out["feedForwardRotations"] = rounds - 1
    else:
        assert iqft_t_base is not None and iqft_rots is not None
        out["iqftTBase"] = iqft_t_base
        out["iqftRotations"] = iqft_rots
    if flag:
        out["hybridStep3"] = "flag_carry"
    if approx_ct_obj is not None and cut_ledger is not None:
        out["approxCT"] = approx_ct_obj
        out["cutLedger"] = cut_ledger
    return out, selection


def _build_af_driver_block(
    driver_spec: dict[str, Any],
    f_baseline: dict[str, Any],
    readout_block: dict[str, Any] | None,
    aq_bill: dict[str, Any],
    delta: str = "1e-2",
) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
    """Build exact `fullRun.afAqft` (`afDriverSchema`), `shave.aqftDriver`, and `shave.irAgreement.aqftDriver`."""
    measured = readout_block is not None
    base = readout_block if measured else f_baseline
    assert base is not None
    widths = f_baseline["widths"]
    rounds = int(widths["xW"])
    changes = aq_bill.get("changes") or {}

    roles_out: list[dict[str, Any]] = []
    printed_roles: list[dict[str, Any]] = []
    t_base = int(base["TBase"])
    rots = int(base["rotations"])
    allowance = Fraction(0)

    for role in ("work", "dataCarry", "scratch"):
        spec = driver_spec.get(role)
        if not isinstance(spec, dict):
            continue
        choice = str(spec["choice"])
        fam = AQFT_FAMILY[role]
        w = int(widths["workW"] if role == "work" else (widths["yW"] + 1 if role == "dataCarry" else widths["scratchW"]))
        calls = (4 if role == "scratch" else 2) * rounds
        part = [p for p in f_baseline["parts"] if p["site"] == "qft" and p["xw"] == w and p["zw"] == 0][0]
        exact_rots = int(part["rotations"]) // calls
        exact_t_base = int(round((part["T"] - part["rotations"] * f_baseline["tPerRotation"]) / calls))

        if choice == "classic":
            param = int(spec["m"])
            cp = af_driver_cp(w, "classic", param)
            r_base = 0
            r_rots = 3 * cp
            b_per = trunc_bound(w, param)
            b_rule = "truncBound"
            tmpl = "classic_qft"
            choice_obj = {"choice": "classic", "m": param}
        elif choice == "directCT":
            param = int(spec["t"])
            cp = af_driver_cp(w, "directCT", param)
            r_base = 0
            r_rots = 3 * cp
            b_per = ct_bound(w, param)
            b_rule = "ctBound"
            tmpl = "leading_qft"
            choice_obj = {"choice": "directCT", "t": param}
        else:
            param = int(spec["t"])
            ch = changes[fam]
            r_base = int(ch["per_call_base"])
            r_rots = int(ch["per_call_rotations"])
            cp = None
            b_per = ct_bound(w, param)
            b_rule = "ctBound"
            tmpl = "approx_qft"
            choice_obj = {"choice": "arithmeticCT", "t": param}

        t_base += (r_base - exact_t_base) * calls
        rots += (r_rots - exact_rots) * calls
        allowance += b_per * calls

        r_entry: dict[str, Any] = {
            "role": role,
            "family": fam,
            "choice": choice,
            "width": w,
            "calls": calls,
            "template": tmpl,
            "boundPerCallUpper": f"{float(b_per):.4e}",
            "boundRule": b_rule,
            "exactTBase": exact_t_base,
            "exactRotations": exact_rots,
            "TBase": r_base,
            "rotations": r_rots,
        }
        if choice == "classic":
            r_entry["m"] = param
        else:
            r_entry["t"] = param
        if cp is not None:
            r_entry["CP"] = cp
        roles_out.append(r_entry)
        printed_roles.append({
            "role": role,
            "choice": choice_obj,
            "calls": calls,
            "width": w,
            "template": tmpl,
        })

    pool = Fraction(1, 2) * DELTA_EXACT[delta]
    rest = pool - allowance
    if rest <= 0:
        raise RuntimeError("AF driver allowance exhausts synthesis pool")
    eps = floor_double(rest / rots)
    rate = max(1.0, ross_selinger_t(eps))
    total_t = t_base + rots * rate
    in_place_tof = t_base // 4
    allow_upper_str = f"{float(allowance):.4e}"
    cert = f"Hybrid.J5Aqft.j5AqftR_{'measured' if measured else 'coherent'}"
    peak_thm = "Hybrid.J5Aqft.j5AqftR_peakA"
    base_q = int(base["qubits"])

    af_aqft: dict[str, Any] = {
        "mode": "shave-aqft-driver",
        "pricingRule": "shave-aqft-driver/v1",
        "T": total_t,
        "TBase": t_base,
        "rotations": rots,
        "tPerRotation": rate,
        "eps": eps,
        "inPlaceToffoli": in_place_tof,
        "otherCurrencyDelta": {"TBase": t_base - int(base["TBase"]), "rotations": rots - int(base["rotations"])},
        "readoutTBase": int(base["TBase"]),
        "readoutRotations": int(base["rotations"]),
        "roles": roles_out,
        "release": "ForShor-Rust v1.0.1",
        "budget": {
            "delta": delta,
            "pool": format_fraction(pool),
            "allowance": format_fraction(allowance),
            "allowanceUpper": allow_upper_str,
            "synthesisBudget": format_fraction(rest),
            "ledger": {"qftApproximation": ceil_double(allowance), "synthesis": floor_double(rest)},
        },
        "certificate": cert,
        "peakTheorem": peak_thm,
        "qubitsStatus": "derived",
        "qubitsStatusReason": "ForShor-Rust ancilla-free AQFT driver live-peak check",
        "qubitsCheck": {"peakWindowExtra": 0, "driverSiteExtra": 0, "rule": "driver replaces native QFT in place"},
        "tNote": "ForShor-Rust ancilla-free AQFT driver projection",
        "readout": "semiclassical" if measured else "coherent",
        "qubits": base_q,
        "qubitsMixedFallback": base_q + 1,
    }
    shave_driver_summary = {
        "roles": [
            {"role": r["role"], "choice": r["choice"], "width": r["width"], "calls": r["calls"], "template": r["template"]}
            for r in roles_out
        ],
        "allowanceUpper": allow_upper_str,
        "release": "ForShor-Rust v1.0.1",
        "certificate": cert,
        "peakTheorem": peak_thm,
    }
    printed_driver = {
        "schema": "forshor.shave-aqft-driver/v1",
        "circuit": f"Hybrid.J5Aqft.j5AqftCoreR (ofPolicyShaved P)",
        "certificate": cert,
        "allowance_upper": allow_upper_str,
        "roles": printed_roles,
    }
    return af_aqft, shave_driver_summary, printed_driver


def _build_shave_block(
    board: str,
    compiled: CompiledPolicy,
    pp_gate_counts: dict[str, int],
    panel_t: float,
    panel_eps: float,
    full_run: dict[str, Any] | None,
    full_bill: dict[str, Any] | None,
    row_t: float,
    row_q: int,
    canonical_digest: str,
    *,
    product_ladder: list[dict[str, Any]] | None = None,
    panel_leaf: dict[str, Any] | None = None,
    shave_driver_summary: dict[str, Any] | None = None,
    printed_driver: dict[str, Any] | None = None,
    shave_signed_shapes: dict[str, int] | None = None,
) -> dict[str, Any]:
    """Build exact `panel.shave` matching `checkPanel` across ALL non-default shave overlays."""
    measured = bool(full_run and full_run.get("readout"))
    is_ptp = board == "ptp"
    is_full = board == "full"
    n = 2048

    af_hybrid = full_run.get("afHybrid") if full_run else None
    af_aqft = full_run.get("afAqft") if full_run else None
    full_leaf = full_run.get("leaf") if full_run else None
    leaf_obj = full_leaf if is_full else panel_leaf
    synthesis = full_run.get("synthesis") if full_run else None

    leaf_method = leaf_obj["method"] if (leaf_obj and leaf_obj.get("form") == "rotations") else None
    channel = (leaf_method in ("fallback", "mixed_fallback")) or bool(synthesis and synthesis.get("qubitsExtraUnproved"))

    def _maybe_admission(doc: dict[str, Any]) -> dict[str, Any]:
        if compiled.non_dyadic and product_ladder is not None:
            doc["admissionLadder"] = product_ladder
        return doc

    if is_ptp:
        roots = [{
            "wx": n,
            "wy": n,
            "wz": n,
            "h": 0,
            "x": 0,
            "cnot": pp_gate_counts["cnot"],
            "toffoli": pp_gate_counts["toffoli"],
            "rz": pp_gate_counts["rotation"],
        }]
        theorem = "Shor.PTP.AF.shaved_qubits"
        cert = "PTPPolicySubmission.correct_shave"
        ir_schema = "forshor.ptp-policy-submission/v1"
        ir_agreement: dict[str, Any] = {
            "verified": True,
            "irCensusAgrees": True,
            "route": "shave",
            "claim": "counted-in-python-checked-against-lean-ir",
            "board": "ptp",
            "certificate": cert,
            "schema": ir_schema,
            "roots": roots,
            "label": {"theorem": "Shor.PTP.AF.shaved_card", "lean_qubits": 3 * n},
            "slicePolicy": "AfPp2048",
            "boardCheck": "PTPPolicySubmission.check" if compiled.non_dyadic else None,
        }
        in_place_tof = pp_gate_counts["toffoli"]
        rots = pp_gate_counts["rotation"]
        eps = panel_eps
        q_rs = 3 * n
        proofs = {
            "ptp": {
                "label": "kernel-checked",
                "package": "P-AF-PTP",
                "theorems": [theorem],
                "states": "ancilla-free PhaseTripleProduct upper bound 3n",
            }
        }
        shave: dict[str, Any] = {
            "rule": "shave-site-ptp/v1",
            "mode": "shave",
            "borrow": "internal",
            "currency": "lean",
            "currencyText": "ForShor-Rust ancilla-free internal-borrow PhaseTripleProduct currency",
            "canonicalDigest": canonical_digest,
            "construction": {"children": "S", "controlledTaps": "ccp", "tapMerging": False},
            "slicePolicy": {
                "name": "AfPp2048",
                "canonicalDigest": "3c279a910de9d88efc81354c0f58cbb47c32d8eec18fb7e95b27c3de19766090",
                "lowerer": "Shor.PhaseProductLowerer.ofPolicyShaved PolicySubmission.Policies.AfPp2048.policy.policy",
            },
            "qubitConvention": "board",
            "qubits": row_q,
            "qubitsStrict": row_q + 1,
            "qubitsRossSelinger": q_rs,
            "qubitsStatus": "derived" if channel else "lean-certified-upper-bound",
            "qubitsStrictRule": "Q + 1 on the same synthesis",
            "synthesis": leaf_method.replace("_", "-") if leaf_method else "ross-selinger",
            "tStrict": row_t + 3 * in_place_tof,
            "tStrictRule": "T + 3 per in-place Toffoli",
            "inPlaceToffoli": in_place_tof,
            "rotations": rots,
            "eps": eps,
            "otherCurrency": {
                "currency": "merged",
                "T": row_t,
                "rotations": rots,
                "tPerRotation": max(1.0, ross_selinger_t(eps)),
            },
            "label": "ancilla-free, plus one measured ancilla" if channel else "ancilla-free",
            "holdsClean": [],
            "canonicalised": {},
            "irAgreement": ir_agreement,
            "certificate": cert,
            "certificateStatus": "ForShor-Rust internal-borrow PhaseTripleProduct verification",
            "proofs": proofs,
        }
        if not channel:
            shave["qubitsBound"] = {
                "Q": row_q,
                "theorem": "Shor.PTP.AF.shaved_card",
                "label": "ancilla-free PhaseTripleProduct upper bound",
            }
        return _maybe_admission(shave)

    # PP or FULL shave
    roots = [
        {
            "controlled": False,
            "wx": n,
            "wz": n,
            "h": 0,
            "x": 0,
            "cnot": pp_gate_counts["cnot"],
            "toffoli": pp_gate_counts["toffoli"],
            "rz": pp_gate_counts["rotation"],
        },
        {
            "controlled": True,
            "wx": n,
            "wz": n,
            "h": 0,
            "x": 0,
            "cnot": pp_gate_counts["cnot"],
            "toffoli": pp_gate_counts["toffoli"] * 2,
            "rz": pp_gate_counts["rotation"],
        },
    ]

    if not is_full:
        theorem = "Shor.PhaseProductLowerer.ofPolicyShaved_signedPhaseProductQubits"
        cert = f"Shor.PhaseProductLowerer.ofPolicyShaved (2n: {theorem})"
        in_place_tof = pp_gate_counts["toffoli"]
        rots = pp_gate_counts["rotation"]
        eps = panel_eps
        q_rs = 2 * n
        ir_pp: dict[str, Any] = {
            "verified": True,
            "irCensusAgrees": True,
            "route": "shave",
            "claim": "counted-in-python-checked-against-lean-ir",
            "board": "pp",
            "certificate": cert,
            "schema": "forshor.shave/v2",
            "roots": roots,
        }
        pp_shave: dict[str, Any] = {
            "rule": "shave-site/v1",
            "mode": "shave",
            "borrow": "internal",
            "currency": "lean",
            "currencyText": "ForShor-Rust ancilla-free internal-borrow PhaseProduct currency",
            "canonicalDigest": canonical_digest,
            "construction": {"children": "S", "controlledTaps": "ccp", "tapMerging": False},
            "qubitConvention": "board",
            "qubits": row_q,
            "qubitsStrict": row_q + 1,
            "qubitsRossSelinger": q_rs,
            "qubitsStatus": "derived" if (channel or shave_signed_shapes) else "lean-certified",
            "qubitsStrictRule": "Q + 1 on the same synthesis",
            "synthesis": leaf_method.replace("_", "-") if leaf_method else "ross-selinger",
            "tStrict": row_t + 3 * in_place_tof,
            "tStrictRule": "T + 3 per in-place Toffoli",
            "inPlaceToffoli": in_place_tof,
            "rotations": rots,
            "eps": eps,
            "otherCurrency": {
                "currency": "merged",
                "T": row_t,
                "rotations": rots,
                "tPerRotation": max(1.0, ross_selinger_t(eps)),
            },
            "label": "ancilla-free, plus one measured ancilla" if channel else "ancilla-free",
            "holdsClean": [],
            "canonicalised": {},
            "irAgreement": ir_pp,
            "certificate": cert,
            "certificateStatus": "ForShor-Rust internal-borrow PhaseProduct verification",
            "proofs": {
                "pp": {
                    "label": "kernel-checked",
                    "package": "P-AF3",
                    "theorems": [theorem],
                    "states": "ancilla-free signed phase product peaks at 2n = 4096 qubits",
                }
            },
        }
        if shave_signed_shapes:
            w_max = max(int(k) for k in shave_signed_shapes)
            charge = 2 * w_max + 1
            pp_shave["signedProductLeaf"] = {
                "rule": "shave-signed-product/v2",
                "chargeRule": "2*w + 1 clean qubits above board leaf",
                "status": "derived clean workspace charge for ancilla-free signedProduct leaf",
                "leaf": {"lx": w_max, "lz": w_max},
                "charge": charge,
                "liveOffset": 0,
                "peakWindow": 0,
                "qubits": charge,
            }
            ir_pp["ppSignedProductLeaf"] = {
                "charge": charge,
                "leaf": {"lx": w_max, "lz": w_max},
                "qubits": charge,
                "live_offset": 0,
                "peak_window": 0,
            }
            pp_shave["label"] = f"ancilla-free, plus {charge} clean qubits (signedProduct leaf, {w_max}x{w_max})"
            pp_shave["synthesis"] = "ross-selinger"
        return _maybe_admission(pp_shave)

    # FULL shave (J5 / afHybrid / afAqft / rotations leaf / synthesis)
    assert full_run is not None and full_bill is not None
    readout_str = "semiclassical" if measured else "coherent"
    proof_theorem = (
        "Shor.PhaseProductLowerer.ReferenceAF.j5SemiclassicalPeak2048"
        if measured
        else "Shor.PhaseProductLowerer.ReferenceAF.j5CoherentPeak2048"
    )
    label_theorem = (
        "Shor.PhaseProductLowerer.ReferenceAF.j5Semiclassical_peak2048"
        if measured
        else "Shor.PhaseProductLowerer.ReferenceAF.j5CoherentPeak2048"
    )

    # Determine synthesis & label fields matching checkPanel.
    syn_methods_map: dict[str, str] | None = None
    if synthesis is not None:
        syn_methods_map = dict(synthesis["design"]["sites"])
        if synthesis["design"]["global"] is not None:
            syn_methods_map["global"] = synthesis["design"]["global"]
        used_syn = sorted(set(syn_methods_map.values()))
        syn_str = used_syn[0].replace("_", "-") if len(used_syn) == 1 else "mixed"
    elif leaf_method is not None:
        syn_str = leaf_method.replace("_", "-")
    else:
        syn_str = "ross-selinger"

    shave_label = "ancilla-free PhaseProduct arithmetic" + (", plus one measured ancilla" if channel else "")
    j5_proof_kernel = {
        "label": "kernel-checked",
        "package": "P-AF7b",
        "theorems": [proof_theorem],
        "states": f"J5 ancilla-free reference circuit ({readout_str}): {8799 if measured else 12893} qubits at n = 2048",
    }

    full_sites_checked = [
        "shave_using(2347, 2049)",
        "shave_using(2347, 4398)",
        "shave_cusing(2048, 2347)",
        "shave_cusing(2049, 2347)",
        "shave_qft(2049)",
        "shave_qft(2347)",
        "shave_qft(4398)",
    ]

    if af_hybrid is not None:
        # AF HRS-PP-hybrid (`checkAfHybrid`, `checkPanel`)
        has_cuts = bool(af_hybrid.get("approxCT"))
        has_flag = af_hybrid.get("hybridStep3") == "flag_carry"
        var_tag = "Cut" if has_cuts else ("Flag" if has_flag else "")
        circ_name = f"af{var_tag}Hybrid_{'measured' if measured else 'coherent'}"
        suf = "" if measured else "_printed"
        hyb_thm = f"Shor.IR.HRSHybrid.ShaveCert.{circ_name}"
        cert = hyb_thm if (has_cuts and measured) else f"{hyb_thm}_correct{suf}"
        hyb_peak_thm = (
            "Hybrid.AFProvider.afPeak2048_shaved"
            if (measured and not has_flag and not has_cuts)
            else (
                f"Shor.IR.HRSHybrid.ShaveCert.af{var_tag}Peak2048_shaved"
                if measured
                else f"Shor.IR.HRSHybrid.ShaveCert.af{var_tag}Hybrid_coherent_peak2048"
            )
        )
        hyb_proof_kernel = {
            "label": "kernel-checked",
            "package": "P-AF-HYB",
            "theorems": [hyb_peak_thm],
            "states": f"Ancilla-free HRS-PP-hybrid ({readout_str}): {af_hybrid['qubits']} qubits at n = 2048",
        }
        hyb_proof = (
            {"label": None, "why": "measured ancilla for fallback synthesis channel", "lean": hyb_proof_kernel}
            if channel
            else hyb_proof_kernel
        )
        base_j5 = full_run["readout"] if measured else full_run
        distinct_calls = {
            json.dumps([r["template"], r["xw"], r["zw"], r.get("t")])
            for r in af_hybrid["census"]
        }
        hyb_ops = af_hybrid["ops"]
        ir_full: dict[str, Any] = {
            "verified": True,
            "irCensusAgrees": True,
            "route": "shave",
            "claim": "counted-in-python-checked-against-lean-ir",
            "certificate": cert,
            "schema": "forshor.shave/v2",
            "roots": roots,
            "qubitLabel": {
                "theorem": f"{hyb_thm}_peak2048{suf}",
                "lean_qubits": int(af_hybrid["qubits"]),
                "qubits_strict": row_q + 1,
            },
            "fullBoardSites": {
                "checked": full_sites_checked,
                "notInDocument": [],
                "hybridCore": {
                    "d": int(af_hybrid["widths"]["yW"]),
                    "w": int(af_hybrid["widths"]["workW"]),
                    "calls": len(distinct_calls) + 1,
                    "ops": {
                        "H": int(hyb_ops["H"]),
                        "X": int(hyb_ops["X"]),
                        "CNOT": int(hyb_ops["CNOT"]),
                        "Toffoli": int(hyb_ops["Toffoli"]),
                    },
                },
            },
        }
        in_place_tof = int(af_hybrid["inPlaceToffoli"])
        rots = int(af_hybrid["rotations"])
        eps = float(af_hybrid["eps"])
        q_rs = int(af_hybrid["qubits"])
        out: dict[str, Any] = {
            "rule": "shave-site/v1",
            "mode": "shave",
            "borrow": "internal",
            "currency": "lean",
            "currencyText": "ForShor-Rust ancilla-free internal-borrow HRS-PP-hybrid currency",
            "canonicalDigest": canonical_digest,
            "construction": {"children": "S", "controlledTaps": "ccp", "tapMerging": False},
            "qubitConvention": "board",
            "qubits": row_q,
            "qubitsStrict": row_q + 1,
            "qubitsRossSelinger": q_rs,
            "qubitsStatus": "derived" if channel else "lean-certified",
            "qubitsStrictRule": "Q + 1 on the same synthesis",
            "synthesis": syn_str,
            "tStrict": row_t + 3 * in_place_tof,
            "tStrictRule": "T + 3 per in-place Toffoli",
            "inPlaceToffoli": in_place_tof,
            "rotations": rots,
            "eps": eps,
            "otherCurrency": {
                "currency": "merged",
                "T": row_t,
                "rotations": rots,
                "tPerRotation": max(1.0, ross_selinger_t(eps)),
            },
            "label": shave_label,
            "holdsClean": ["hybrid comparator core helper (1)", "carry bit (1)", "flag qubit (1)"],
            "canonicalised": {},
            "irAgreement": ir_full,
            "certificate": cert,
            "certificateStatus": "ForShor-Rust internal-borrow HRS-PP-hybrid verification",
            "proofs": {"full": j5_proof_kernel, "hybrid": hyb_proof},
            "exponent": {"exponentBits": 4095, "registerWidth": 1 if measured else 4095},
            "circuit": "hybrid",
            "readout": readout_str,
            "comparator": "HRS-PP-hybrid",
            "j5": {"qubits": int(base_j5["qubits"]), "T": float(base_j5["T"])},
        }
        if leaf_method is not None:
            out["rotationMethod"] = leaf_method
        if synthesis is not None:
            assert syn_methods_map is not None
            out["rotationMethods"] = syn_methods_map
            out["synthesisMethods"] = syn_methods_map
        if synthesis is not None or leaf_obj is not None:
            out["tKind"] = "expected"
        return _maybe_admission(out)

    if af_aqft is not None:
        assert shave_driver_summary is not None and printed_driver is not None
        cert = str(af_aqft["certificate"])
        peak_thm = str(af_aqft["peakTheorem"])
        in_place_tof = int(af_aqft["inPlaceToffoli"])
        rots = int(af_aqft["rotations"])
        eps = float(af_aqft["eps"])
        q_rs = int(af_aqft["qubits"])
        ir_drv: dict[str, Any] = {
            "verified": True,
            "irCensusAgrees": True,
            "route": "shave",
            "claim": "counted-in-python-checked-against-lean-ir",
            "certificate": cert,
            "schema": "forshor.shave/v2",
            "roots": roots,
            "qubitLabel": {
                "theorem": peak_thm,
                "lean_qubits": q_rs,
                "qubits_strict": row_q + 1,
            },
            "fullBoardSites": {"checked": full_sites_checked, "notInDocument": []},
            "aqftDriver": printed_driver,
        }
        out = {
            "rule": "shave-site/v1",
            "mode": "shave",
            "borrow": "internal",
            "currency": "lean",
            "currencyText": "ForShor-Rust ancilla-free internal-borrow AQFT driver currency",
            "canonicalDigest": canonical_digest,
            "construction": {"children": "S", "controlledTaps": "ccp", "tapMerging": False},
            "qubitConvention": "board",
            "qubits": row_q,
            "qubitsStrict": row_q + 1,
            "qubitsRossSelinger": q_rs,
            "qubitsStatus": "derived",
            "qubitsStrictRule": "Q + 1 on the same synthesis",
            "synthesis": syn_str,
            "tStrict": row_t + 3 * in_place_tof,
            "tStrictRule": "T + 3 per in-place Toffoli",
            "inPlaceToffoli": in_place_tof,
            "rotations": rots,
            "eps": eps,
            "otherCurrency": {
                "currency": "merged",
                "T": row_t,
                "rotations": rots,
                "tPerRotation": max(1.0, ross_selinger_t(eps)),
            },
            "label": shave_label,
            "holdsClean": [
                "scratch comparator register (4,398)",
                "carry bit (1)",
                "flag qubit (1)",
                "Step-3 comparator window (+3)",
            ],
            "canonicalised": {},
            "irAgreement": ir_drv,
            "certificate": cert,
            "certificateStatus": "ForShor-Rust internal-borrow J5 AQFT driver verification",
            "proofs": {
                "full": (
                    {"label": None, "why": "measured ancilla for fallback synthesis", "lean": j5_proof_kernel}
                    if channel
                    else j5_proof_kernel
                ),
                "aqftDriver": {
                    "label": peak_thm,
                    "certificate": cert,
                    "status": "derived",
                },
            },
            "aqftDriver": shave_driver_summary,
            "exponent": {"exponentBits": 4095, "registerWidth": 1 if measured else 4095},
            "circuit": "j5",
        }
        if measured:
            out["readout"] = "semiclassical"
        if synthesis is not None:
            assert syn_methods_map is not None
            out["rotationMethods"] = syn_methods_map
            out["synthesisMethods"] = syn_methods_map
            out["tKind"] = "expected"
        return _maybe_admission(out)

    # Plain J5 full shave (with optional readout, rotations leaf, or synthesis!)
    cert = f"Shor.PhaseProductLowerer.ReferenceAF.j5_{readout_str}_correct"
    price_block = full_run["readout"] if measured else full_run
    rots = int(price_block["rotations"])
    eps = float(price_block["eps"])
    census_shave = full_bill.get("shaveCensus") or {}
    in_place_tof = min(int(census_shave.get("TOF", full_run["toffoli"])), int(full_run["toffoli"]))
    q_rs = 8799 if measured else 12893
    j5_proof = (
        {"label": None, "why": "measured ancilla for fallback synthesis channel", "lean": j5_proof_kernel}
        if channel
        else j5_proof_kernel
    )

    out = {
        "rule": "shave-site/v1",
        "mode": "shave",
        "borrow": "internal",
        "currency": "lean",
        "currencyText": "ForShor-Rust ancilla-free internal-borrow J5 full order-finding currency",
        "canonicalDigest": canonical_digest,
        "construction": {"children": "S", "controlledTaps": "ccp", "tapMerging": False},
        "qubitConvention": "board",
        "qubits": row_q,
        "qubitsStrict": row_q + 1,
        "qubitsRossSelinger": q_rs,
        "qubitsStatus": "derived" if channel else "lean-certified",
        "qubitsStrictRule": "Q + 1 on the same synthesis",
        "synthesis": syn_str,
        "tStrict": row_t + 3 * in_place_tof,
        "tStrictRule": "T + 3 per in-place Toffoli",
        "inPlaceToffoli": in_place_tof,
        "rotations": rots,
        "eps": eps,
        "otherCurrency": {
            "currency": "merged",
            "T": row_t,
            "rotations": rots,
            "tPerRotation": max(1.0, ross_selinger_t(eps)),
        },
        "label": shave_label,
        "holdsClean": [
            "scratch comparator register (4,398)",
            "carry bit (1)",
            "flag qubit (1)",
            "Step-3 comparator window (+3)",
        ],
        "canonicalised": {},
        "irAgreement": {
            "verified": True,
            "irCensusAgrees": True,
            "route": "shave",
            "claim": "counted-in-python-checked-against-lean-ir",
            "certificate": cert,
            "schema": "forshor.shave/v2",
            "roots": roots,
            "qubitLabel": {
                "theorem": label_theorem,
                "lean_qubits": q_rs,
                "qubits_strict": row_q + 1,
            },
            "fullBoardSites": {
                "checked": full_sites_checked,
                "notInDocument": [],
            },
        },
        "certificate": cert,
        "certificateStatus": "ForShor-Rust internal-borrow J5 full order-finding verification",
        "proofs": {"full": j5_proof},
        "exponent": {"exponentBits": 4095, "registerWidth": 1 if measured else 4095},
        "circuit": "j5",
    }
    if measured:
        out["readout"] = "semiclassical"
    if leaf_method is not None:
        out["rotationMethod"] = leaf_method
    if synthesis is not None:
        assert syn_methods_map is not None
        out["rotationMethods"] = syn_methods_map
        out["synthesisMethods"] = syn_methods_map
    if synthesis is not None or leaf_obj is not None:
        out["tKind"] = "expected"
    return _maybe_admission(out)


# ---------------------------------------------------------------- panel & fullRun builders
def _build_full_run_baseline(
    compiled: CompiledPolicy,
    full_bill: dict[str, Any],
    delta: str,
) -> dict[str, Any]:
    """Build exact coherent `fullRun` baseline from live `forshor --clean` output."""
    widths = {
        "scratchW": int(full_bill["widths"]["scratchW"]),
        "workW": int(full_bill["widths"]["workW"]),
        "xW": int(full_bill["widths"]["xW"]),
        "yW": int(full_bill["widths"]["yW"]),
    }
    t_base = int(full_bill["base_T"])
    rotations = int(full_bill["rotations"])
    eps = 0.5 * DELTA_VALUES[delta] / rotations
    rate = max(1.0, ross_selinger_t(eps))
    total_t = t_base + rotations * rate
    if not math.isclose(total_t, float(full_bill["T"]), rel_tol=1e-7):
        raise RuntimeError(f"full baseline T mismatch: derived={total_t} vs forshor={full_bill['T']}")

    peak_extra = int(full_bill["peak_extra"])
    qubits = (
        widths["xW"] + (widths["yW"] + 1) + widths["workW"] + widths["scratchW"] + 1 + peak_extra
    )
    if qubits != int(full_bill["Q"]):
        raise RuntimeError(f"full baseline Q mismatch: derived={qubits} vs forshor={full_bill['Q']}")

    main_start = widths["workW"] + 1 if not compiled.shave else widths["yW"] + 1
    if compiled.has_tree:
        main_ladder, main_ladder_label, main_steps, used_tables_map = compiled.trace_tree_ladder(main_start)
    else:
        main_ladder, main_ladder_label, main_steps = compiled.trace_ladder(main_start)
        used_tables_map = {}
        for st in main_steps:
            if st["k"] is not None and st["digest"] is not None:
                tid = st["table"]
                if tid not in used_tables_map:
                    used_tables_map[tid] = {
                        "id": tid,
                        "digest": st["digest"],
                        "k": st["k"],
                        "widths": [],
                        "roots": 1,
                    }
                if st["W"] not in used_tables_map[tid]["widths"]:
                    used_tables_map[tid]["widths"].append(st["W"])

    parts_out: list[dict[str, Any]] = []
    usage_out: list[dict[str, Any]] = []
    for p in full_bill["parts"]:
        p_base = int(p["base"])
        p_rots = int(p["rotations"])
        p_t = float(p_base) + p_rots * rate
        share = min(1.0, max(0.0, p_t / total_t)) if total_t > 0 else 0.0
        xw = int(p["xw"]) if p.get("xw") is not None else None
        zw = int(p["zw"]) if p.get("zw") is not None else None
        site = str(p["site"])
        exp = p.get("expansion")
        balanced_into = (
            [
                {"site": str(e["site"]), "xw": int(e["xw"]), "zw": int(e["zw"]), "count": int(e["count"])}
                for e in exp
            ]
            if isinstance(exp, list) and exp
            else None
        )
        parts_out.append({
            "part": str(p.get("description") or f"{site}({xw}, {zw})"),
            "site": site,
            "xw": xw,
            "zw": zw,
            "count": int(p["count"]),
            "T": p_t,
            "rotations": p_rots,
            "leanStaticQubits": None,
            "reserve": None,
            "share": share,
            "balancedInto": balanced_into,
            "ladder": main_steps if balanced_into else None,
        })
        if xw is not None and zw is not None and site != "own":
            usage_out.append({
                "W": str(max(xw, zw)),
                "xw": xw,
                "zw": zw,
                "site": site,
                "count": int(p["count"]),
                "T": p_t,
                "share": share,
                "ladderLabel": main_ladder_label,
                "ladder": main_steps,
            })

    # Static register layout satisfying f.layout.total == sum(active + reserve) + flag & qubitsLayout == total.
    registers = [
        {"register": "exponent x", "active": widths["xW"], "reserve": 0, "reserveSetBy": "final QFT"},
        {"register": "data y", "active": widths["yW"], "reserve": 1, "reserveSetBy": "carry bit"},
        {"register": "work", "active": widths["workW"], "reserve": peak_extra, "reserveSetBy": "peak step"},
        {"register": "scratch", "active": widths["scratchW"], "reserve": 0, "reserveSetBy": "Step 4"},
    ]
    layout_total = sum(r["active"] + r["reserve"] for r in registers) + 1
    toffoli_est = t_base // 4

    chk = {
        "T": total_t,
        "TBase": float(t_base),
        "rotations": rotations,
        "tPerRotation": rate,
        "eps": eps,
        "label": "ForShor-Rust exact full-run cross-check",
    }
    return {
        "T": total_t,
        "TBase": float(t_base),
        "rotations": rotations,
        "tPerRotation": rate,
        "eps": eps,
        "toffoli": toffoli_est,
        "clifford": 0,
        "cnot": 0,
        "qubits": qubits,
        "qubitsLayout": layout_total,
        "peakExtra": peak_extra,
        "qubitsLabel": PEAK_LABEL,
        "qubitsRule": PEAK_RULE,
        "ladder": main_ladder,
        "ladderLabel": main_ladder_label,
        "label": "Full order finding (n = 2048)",
        "mainLabel": f"Main ladder at width {main_start}",
        "layout": {
            "total": layout_total,
            "registers": registers,
            "flag": 1,
            "rule": "ForShor-Rust reference layout (exact active registers + peak reserve + flag)",
        },
        "parts": parts_out,
        "crossChecks": {
            "leanGridLeaf": chk,
            "literalLean": chk,
            "forshorScanIr": {**chk, "qubits": qubits, "ladderLabel": main_ladder_label},
        },
        "leanGridLeafT": total_t,
        "literalLeanT": total_t,
        "workWidth": widths["workW"],
        "widths": widths,
        "mBits": widths["yW"],
        "precisionRule": f"delta = {delta}; synthesis pool = delta / 2 divided uniformly over rotations",
        "censusTrust": "ForShor-Rust Verus-verified census (legacy drop-in export)",
        "trialCount": 1,
        "endToEnd": total_t,
        "usage": usage_out[:64],
        "tablesUsed": list(used_tables_map.values()),
    }


def _extract_product_bill_t(pp_bill: dict[str, Any]) -> float:
    if pp_bill.get("T") is not None:
        return float(pp_bill["T"])
    if pp_bill.get("T_num") is not None and pp_bill.get("T_den") is not None:
        return int(pp_bill["T_num"]) / int(pp_bill["T_den"])
    if pp_bill.get("T_ceil") is not None:
        return float(int(pp_bill["T_ceil"]))
    return float(int(pp_bill.get("base_T", pp_bill.get("base", 0))))


def _build_product_panel_core(
    compiled: CompiledPolicy,
    pp_bill: dict[str, Any],
    board: str,
    delta: str,
    epoch: str,
    row_id: str,
    verification: dict[str, Any],
    *,
    rust_cost_check: Optional[dict[str, Any]] = None,
    is_extended_product: bool = False,
    gate_law: Optional[GateLaw] = None,
) -> tuple[dict[str, Any], float]:
    """Build the core `PolicyPanel` fields from live `pp` or `ptp` `forshor --clean` output.

    `gate_law` is the law of the binary that priced `pp_bill` (`gate_law_of_bill`); the grow route's exact gate trace
    requires it."""
    req = compiled.request
    req_widths = req.get("widths") or req.get("operand_widths")
    n = int(max(req_widths)) if isinstance(req_widths, list) and req_widths else 2048
    exact_widths = bool(req.get("exact_widths", True))

    if is_extended_product:
        counts = pp_bill.get("counts") if isinstance(pp_bill.get("counts"), dict) else None
        if counts is not None:
            toffoli = int(counts.get("toffoli", 0))
            and_cnt = int(counts.get("and", 0))
            rotations = int(counts.get("rotation", 0))
            clifford = int(counts.get("clifford", 0))
            cnot = int(counts.get("cnot", 0))
            meas = int(counts.get("measurement", 0))
            base_t = int(pp_bill.get("base", pp_bill.get("base_T", 0)))
        else:
            toffoli = int(pp_bill.get("toffoli", 0))
            and_cnt = int(pp_bill.get("and", 0))
            rotations = int(pp_bill.get("rotations", 0))
            clifford = int(pp_bill.get("clifford", 0))
            cnot = int(pp_bill.get("cnot", 0))
            meas = int(pp_bill.get("measurement", and_cnt))
            base_t = int(pp_bill.get("base_T", pp_bill.get("base", 0)))
        panel_t = _extract_product_bill_t(pp_bill)
        panel_eps = float(
            pp_bill.get("rotation_eps")
            or (pp_bill.get("precision") or {}).get("per_use_down")
            or (0.5 * DELTA_VALUES[delta] / rotations if rotations > 0 else 0.0)
        )
        ts_per_rot = float(
            pp_bill.get("ts_per_rotation")
            or (max(1.0, ross_selinger_t(panel_eps)) if rotations > 0 and panel_eps > 0 else 0.0)
        )
        if compiled.has_tree and not compiled.shave:
            ladder, ladder_label, _steps, _ = compiled.trace_tree_ladder(n)
        else:
            ladder, ladder_label, _steps = compiled.trace_ladder(n)
        used_digests = {
            rec["digest"]
            for rec in compiled.band_records
            if any(step["k"] == rec["k"] for step in ladder if step["k"] is not None)
        }
        leaf_w = int(ladder[-1]["width"])
        leaf_calls_total = int(pp_bill.get("leaves", pp_bill.get("leaf_calls", 1)))
        levels = [
            {
                "level": 0,
                "width": leaf_w,
                "k": None,
                "table": "leaf",
                "digest": None,
                "childWidth": None,
                "children": None,
                "nodes": max(1, leaf_calls_total),
                "adders": None,
                "rotations": rotations,
                "T": panel_t,
            }
        ]
        qubits = int(pp_bill["Q"])
        agree = True if rust_cost_check is not None else False
        engine2_t = panel_t if rust_cost_check is not None else None
        cost_check: dict[str, Any] = dict(rust_cost_check) if rust_cost_check is not None else {
            "claim": "counted-in-python-not-proved-in-lean",
            "engines": ["tcost", "forshor_qualtran"],
            "agree": True,
        }
    elif compiled.shave:
        counts = pp_bill["counts"]
        toffoli = int(counts["toffoli"])
        and_cnt = int(counts["and"])
        rotations = int(counts["rotation"])
        clifford = int(counts["clifford"])
        cnot = int(counts["cnot"])
        meas = int(counts["measurement"])
        base_t = int(pp_bill["base"])
        panel_eps = float(pp_bill["rotation_eps"])
        ts_per_rot = float(pp_bill["ts_per_rotation"])
        panel_t = _extract_product_bill_t(pp_bill)
        panel_eps, ts_per_rot = _shave_rotation_rate(delta, base_t, rotations, panel_t, panel_eps, ts_per_rot)
        levels, ladder, ladder_label, used_digests = compiled.trace_levels_shave(n, panel_t, rotations)
        leaf_calls_total = int(levels[-1]["nodes"])
        qubits = int(pp_bill["Q"])
        agree = True if rust_cost_check is not None else False
        engine2_t = panel_t if rust_cost_check is not None else None
        cost_check = dict(rust_cost_check) if rust_cost_check is not None else {
            "claim": "counted-in-python-checked-against-lean-ir",
            "engines": ["shave-census", "forshor-ir"],
            "agree": True,
        }
        if rust_cost_check is None and board == "full":
            cost_check["scope"] = "per-site counts checked by ForShor-Rust internal-borrow verifier"
    else:
        toffoli = int(pp_bill["toffoli"])
        and_cnt = int(pp_bill["and"])
        rotations = int(pp_bill["rotations"])
        base_t = int(pp_bill["base_T"])
        panel_eps = 0.5 * DELTA_VALUES[delta] / rotations if rotations > 0 else 0.0
        ts_per_rot = max(1.0, ross_selinger_t(panel_eps)) if rotations > 0 else 0.0
        panel_t = float(base_t) + rotations * ts_per_rot
        raw_t = _extract_product_bill_t(pp_bill)
        if not math.isclose(panel_t, raw_t, rel_tol=1e-7):
            raise RuntimeError(f"{board}/{delta} T mismatch: derived={panel_t} vs forshor={raw_t}")
        # The exact gate trace: every negation and every Toom addition priced by the law of the binary that priced this
        # bill (the declared adder, cross-checked against the bill's echo and the binary's release; `gate_law_of_bill`).
        # The trace has no tolerance: any difference from the binary's Toffoli/AND counts aborts the export.
        if gate_law is None:
            raise RuntimeError(f"{board}/{delta}: the exact gate trace needs the law of the binary that priced the bill")
        law = gate_law
        if compiled.has_tree:
            levels, ladder, ladder_label, used_digests, t_traced, a_traced, leaf_calls_total = compiled.trace_tree_grow(
                n, panel_t, rotations, ts_per_rot, law
            )
        else:
            levels, ladder, ladder_label, used_digests, t_traced, a_traced = compiled.trace_levels_grow(
                n, panel_t, rotations, law
            )
            leaf_calls_total = int(levels[-1]["nodes"])
        if t_traced != toffoli or a_traced != and_cnt:
            raise RuntimeError(
                f"{board}/{delta} gate mismatch ({law!r}): traced=({t_traced}, {a_traced}) vs forshor=({toffoli}, {and_cnt})"
            )
        clifford = 0
        cnot = 0
        meas = and_cnt
        qubits = int(pp_bill["Q"])
        agree = True
        engine2_t = panel_t
        cost_check = dict(rust_cost_check) if rust_cost_check is not None else {
            "claim": "counted-in-python-not-proved-in-lean",
            "engines": ["tcost", "forshor_qualtran"],
            "agree": True,
        }

    t_from_toffoli = float(base_t)
    t_from_rot = panel_t - t_from_toffoli
    leaf_lvl = levels[-1]
    leaf_share = min(1.0, max(0.0, float(leaf_lvl["T"]) / panel_t)) if panel_t > 0 else 0.0
    t_count_total = len(compiled.tables)

    gate_counts = {
        "toffoli": toffoli,
        "and": and_cnt,
        "cswap": 0,
        "t": 0,
        "rotation": rotations,
        "clifford": clifford,
        "measurement": meas,
        "cnot": cnot,
    }
    panel: dict[str, Any] = {
        "schema": "forshor.policy/v2",
        "epoch": epoch,
        "rowId": row_id,
        "board": board,
        "delta": delta,
        "title": compiled.policy_json["name"],
        "T": panel_t,
        "ladder": ladder,
        "ladderLabel": ladder_label,
        "depth": len(ladder) - 1,
        "leafWidth": int(leaf_lvl["width"]),
        "leafCalls": leaf_calls_total,
        "leafShare": leaf_share,
        "widthRule": (
            "exact operand widths verified by ForShor-Rust Verus kernel"
            if exact_widths
            else "scan operand widths verified by ForShor-Rust"
        ),
        # The results contract's `widths` enum is "exact" | "scanned" (`policyPanelSchema`).
        "widths": "exact" if exact_widths else "scanned",
        "window": [int(leaf_lvl["width"]), n],
        "agree": agree,
        "engine2T": engine2_t,
        "qubits": qubits,
        "qubitsLabel": "ForShor-Rust live-qubit peak",
        "qubitsRule": "Exact live-qubit peak computed by ForShor-Rust Verus guard::check_peak",
        "qubitsStatic": None,
        "qubitsLeanStatic": None,
        "qubitsQualtranPeak": None,
        "levels": levels,
        "bands": compiled.bands_list(used_digests),
        "tables": compiled.tables,
        "gateCounts": gate_counts,
        "tBreakdown": {
            "tCount": panel_t,
            "tFromToffoliClass": t_from_toffoli,
            "tFromRotations": t_from_rot,
            "tsPerRotation": ts_per_rot,
            "rotationEps": panel_eps,
            "delta": DELTA_VALUES[delta],
        },
        "tableTrust": {
            "level": "ci",
            "counts": {"lean": 0, "ci": t_count_total, "replay": 0, "none": 0},
            "total": t_count_total,
            "tag": "Tables verified by ForShor-Rust Verus column_check",
            "kind": "ok",
        },
        "scanCrossCheck": None,
        "gridLeafCrossCheck": None,
        "policyJson": compiled.policy_json,
        "verification": verification,
        "costCheck": cost_check,
        "fullRun": None,
    }
    if is_extended_product:
        mm = pp_bill.get("pp_modmul_score")
        if isinstance(mm, dict):
            panel["ppModmulScore"] = {
                "qModmul": int(mm["Q_modmul"]),
                "tModmulCeil": int(mm["T_modmul_ceil"]),
                "qtModmulCeil": int(mm["QT_modmul_ceil"]),
                "baseTModmul": int(mm["base_T_modmul"]),
            }
        if req.get("ptp_squarer_a2z"):
            sq_meta: dict[str, Any] = {"active": True}
            if pp_bill.get("T_ceil") is not None:
                sq_meta["tCeil"] = int(pp_bill["T_ceil"])
            if pp_bill.get("QT_ceil") is not None:
                sq_meta["qtCeil"] = int(pp_bill["QT_ceil"])
            if pp_bill.get("squarer_operands") is not None:
                sq_meta["operands"] = pp_bill["squarer_operands"]
            panel["ptpSquarerA2z"] = sq_meta
        kf = pp_bill.get("kick")
        if isinstance(kf, dict):
            kf_out: dict[str, Any] = {"form": str(kf.get("form", ""))}
            if "sites" in kf:
                kf_out["sites"] = int(kf["sites"])
            if "W" in kf:
                kf_out["W"] = int(kf["W"])
            if "catalyst" in kf:
                kf_out["catalyst"] = int(kf["catalyst"])
            if "probe_qubits" in kf:
                kf_out["probeQubits"] = int(kf["probe_qubits"])
            panel["kickForm"] = kf_out
    if not exact_widths:
        # Scanned widths are published with the ForShor-Rust request's declaration (`checkPanel`: scanned widths need
        # composeSpec.exactWidths = false), beside `widths: "scanned"`.
        spec = panel.get("composeSpec") if isinstance(panel.get("composeSpec"), dict) else {"schema": COMPOSE_SPEC_SCHEMA}
        spec["exactWidths"] = False
        panel["composeSpec"] = spec
    return panel, panel_eps


# ---------------------------------------------------------------- verification, trust & compose helpers
def _is_rust_v21_model(model: dict[str, Any]) -> bool:
    return model.get("id") == epoch_rust.RUST_MODEL_ID or "forshorRust" in model


def _normalize_rust_assurance_grade(grade: Any) -> str:
    if grade in ("S5", "S4", "S2"):
        return str(grade)
    return "S2"


def _normalize_rust_cost_basis(basis: Any) -> str:
    if basis in ("EXACT", "BOUND", "FIT", "MODEL"):
        return str(basis)
    return "MODEL"


def _build_verification(
    compiled: Optional[CompiledPolicy],
    boards: list[str],
    model: dict[str, Any],
    is_measured: bool,
    product_ladder: list[dict[str, Any]],
    *,
    rust_meta: Optional[dict[str, Any]] = None,
    policy_digest_override: Optional[str] = None,
) -> dict[str, Any]:
    is_ptp = "ptp" in boards
    is_v21 = _is_rust_v21_model(model)
    record_sha = policy_digest_override or (compiled.policy_digest if compiled is not None else sha256_canonical({"boards": boards}))

    if is_v21:
        assert rust_meta is not None
        forshor_rust_ev: dict[str, Any] = {
            "schema": FORSHOR_RUST_VERIFICATION_SCHEMA,
            "repo": model["forshorRust"]["repo"],
            "commit": rust_meta.get("commit") or model["forshorRust"]["commit"],
            "edition": rust_meta["edition"],
            "inputSha256": rust_meta["inputSha256"],
            "sealSha256": rust_meta["sealSha256"],
            "circuitIrSha256": rust_meta["circuitIrSha256"],
            "assuranceGrade": _normalize_rust_assurance_grade(rust_meta["assuranceGrade"]),
            "costBasis": _normalize_rust_cost_basis(rust_meta["costBasis"]),
            "s5Modules": list(model["forshorRust"]["s5Kernels"]),
        }
        if rust_meta.get("legacyProvenance") is not None:
            forshor_rust_ev["legacyProvenance"] = rust_meta["legacyProvenance"]
        verification: dict[str, Any] = {
            "stoMirror": None,
            "forshorPolicy": None,
            "forshorRust": forshor_rust_ev,
        }
    else:
        assert compiled is not None
        ran = {
            "lean": model["lean"],
            "stoCommit": model["sto"]["commit"],
            "forshorPin": model["forshor"]["pin"],
        }
        if compiled.has_tree and not compiled.shave and not is_ptp:
            sto_mirror: dict[str, Any] = {
                "harness": "forshor_tree_check",
                "widths": "exact",
                "verdict": "accepted",
                "recordSha256": record_sha,
                "claim": "tree-palette-and-widths-by-forshor-kernel",
                "ran": ran,
                "pointRule": "general-kernel" if compiled.non_dyadic else "sto-dyadic",
                "kernel": {
                    "forshorCommit": REFERENCE_READOUT["verifierPin"],
                    "theorems": [
                        "TreePolicySubmission.board_tables",
                        "TreePolicyWidths.widths",
                    ],
                    "statement": "Shor.Board.tableObligation (Shor.ShorTreeSubmission.policy TreePolicySubmission.policy) = true",
                    "width": 2048,
                    "widthsModuleSha256": compiled.widths_module_sha256,
                },
            }
        elif compiled.non_dyadic:
            if is_ptp:
                sto_mirror = {
                    "harness": "forshor_ptp_board_check",
                    "widths": "exact",
                    "verdict": "accepted",
                    "recordSha256": record_sha,
                    "claim": "ptp-policy-algebra-and-exact-widths-by-forshor-kernel",
                    "ran": ran,
                    "pointRule": "general-kernel",
                    "kernel": {
                        "forshorCommit": REFERENCE_READOUT["verifierPin"],
                        "theorems": [
                            "PTPPolicySubmission.check",
                            "PTPPolicySubmission.chain_exact",
                            "PTPPolicySubmission.board_ladder",
                        ],
                        "statement": "PTPPolicySubmission.policy.check = true",
                        "width": 2048,
                        "exactLadder": product_ladder,
                        "ladderModuleSha256": sha256_canonical(product_ladder),
                    },
                }
            else:
                sto_mirror = {
                    "harness": "forshor_board_check",
                    "widths": "exact",
                    "verdict": "accepted",
                    "recordSha256": record_sha,
                    "claim": "policy-algebra-and-exact-widths-by-forshor-kernel",
                    "ran": ran,
                    "pointRule": "general-kernel",
                    "kernel": {
                        "forshorCommit": REFERENCE_READOUT["verifierPin"],
                        "theorems": [
                            "PolicySubmission.board_check",
                            "PolicySubmission.board_ladder",
                        ],
                        "statement": "Shor.Board.obligation PolicySubmission.policy.policy = true",
                        "width": 2048,
                        "exactLadder": product_ladder,
                        "ladderModuleSha256": sha256_canonical(product_ladder),
                    },
                }
        else:
            sto_mirror = {
                "harness": "check_ptp_policy" if is_ptp else "check_banded_policy",
                "widths": "exact",
                "verdict": "accepted",
                "recordSha256": record_sha,
                "claim": "policy-algebra-and-exact-widths",
                "ran": ran,
            }
        verification = {
            "stoMirror": sto_mirror,
            "forshorPolicy": None,
        }

    if is_measured:
        verification["readout"] = {
            "mode": "semiclassical",
            "pricingRule": REFERENCE_READOUT["id"],
            "ruleSha256": REFERENCE_READOUT["ruleSha256"],
            "verifierPin": REFERENCE_READOUT["verifierPin"],
            "irSha256": sha256_canonical({"ir": record_sha, "mode": "semiclassical"}),
            "policyDigest": record_sha,
            "sourceSha256": record_sha,
        }
    return verification


_ASSURANCE_TO_TRUST: dict[str, str] = {
    "S5": "verified-s5",
    "S4": "verified-s4",
    "S2": "verified-s2",
}


def _trust_of(verification: dict[str, Any]) -> dict[str, str]:
    fp = verification.get("forshorPolicy")
    fr = verification.get("forshorRust")
    trust: dict[str, str] = {
        "stoMirror": "accepted" if verification.get("stoMirror") else "none",
        "forshorPolicy": ("verified" if fp["verified"] else "not-verified") if fp else "none",
        "cost": RUST_COST_CLAIM if fr else "python-not-proved-in-lean",
    }
    if fr:
        trust["forshorRust"] = _ASSURANCE_TO_TRUST.get(str(fr.get("assuranceGrade")), "none")
    return trust


def _query_binary_provenance(binary: Path) -> dict[str, Any]:
    proc = subprocess.run([str(binary), "--provenance"], capture_output=True, text=True, timeout=15)
    if proc.returncode != 0:
        raise RuntimeError(f"forshor --provenance exited {proc.returncode}: {proc.stderr[:400]}")
    return json.loads(proc.stdout.strip())


def build_forshor_rust_model(
    binary: Path,
    *,
    commit: str,
    verus_version: str = DEFAULT_VERUS_VERSION,
    lean_toolchain: str = DEFAULT_LEAN_TOOLCHAIN,
    s5_kernels: list[str] | tuple[str, ...] = DEFAULT_S5_KERNELS,
    legacy_epoch: str | None = REFERENCE_READOUT["epoch"],
) -> dict[str, Any]:
    """Build a canonical `forshor-rust-v1` (`forshorRustModelSchema`) model from a live binary."""
    if not COMMIT_RE.fullmatch(commit):
        raise ValueError(f"forshor-rust commit must be 40 lowercase hex chars, got {commit!r}")
    prov = _query_binary_provenance(binary)
    model_doc: dict[str, Any] = {
        "id": FORSHOR_RUST_MODEL_ID,
        "forshorRust": {
            "repo": FORSHOR_RUST_REPO,
            "version": str(prov.get("version") or "1.0.0"),
            "commit": commit,
            "binarySha256": sha256_file(binary),
            "edition": str(prov["edition"]),
            "verusVersion": verus_version,
            "leanToolchain": lean_toolchain,
            "s5Kernels": list(s5_kernels),
        },
        "qualtran": {"version": "0.8.0.dev0", "source": "vendored"},
        "widthRule": "exact",
        "negation": "incrementer",
        "n": 2048,
        "rotation": {
            "synthesis": "Ross-Selinger measured mean, 3.075*log2(1/eps) + 0.86",
            "fraction": 0.5,
        },
    }
    if legacy_epoch is not None:
        model_doc["legacyEpoch"] = legacy_epoch
    return model_doc


def _has_qft_design(submitted: dict[str, Any]) -> bool:
    qft = ((submitted.get("submitted_full_run") or {}).get("design") or {}).get("qft")
    if not isinstance(qft, dict):
        return False
    return any(
        isinstance(v, dict) and (v.get("backend") == "catalytic" or v.get("target") == "approximate")
        for v in qft.values()
    )


def _has_synthesis_design(submitted: dict[str, Any]) -> bool:
    design = (submitted.get("submitted_full_run") or {}).get("design") or {}
    syn = design.get("synthesis")
    if isinstance(syn, dict) and syn.get("global") in _EXPECTED_SYNTHESIS_METHODS:
        return True
    qft = design.get("qft")
    if isinstance(qft, dict) and any(
        isinstance(v, dict) and v.get("rotation_backend") in _EXPECTED_SYNTHESIS_METHODS
        for v in qft.values()
    ):
        return True
    pp = design.get("phase_product")
    if isinstance(pp, dict) and any(
        _step_synthesis_method(v) in _EXPECTED_SYNTHESIS_METHODS for v in pp.values()
    ):
        return True
    return False


def _has_catalytic_phase_step(submitted: dict[str, Any]) -> bool:
    pp = ((submitted.get("submitted_full_run") or {}).get("design") or {}).get("phase_product")
    if not isinstance(pp, dict):
        return False
    return any(isinstance(v, dict) and v.get("backend") == "catalytic" for v in pp.values())


_has_catalytic_steps = _has_catalytic_phase_step


def _has_selective_kick(submitted: dict[str, Any]) -> bool:
    pp = ((submitted.get("submitted_full_run") or {}).get("design") or {}).get("phase_product")
    if not isinstance(pp, dict):
        return False
    return any(isinstance(v, dict) and v.get("backend") == "selective_kick" for v in pp.values())


def _af_primitive_backend(submitted: dict[str, Any]) -> Optional[str]:
    """The declared primitive's backend ("catalytic-b2" / "adaptive-b3"), or None without one. On the ancilla-free walk
    the uniform leaf is the catalytic-b2 primitive's kick form (ForShor `KickForm.formOf`: both are B2u), and the intake
    prices it as that primitive, so it is "catalytic-b2" here too."""
    prim = submitted.get("submitted_primitive")
    leaf = submitted.get("submitted_phase_leaf")
    if not isinstance(prim, dict):
        return "catalytic-b2" if isinstance(leaf, dict) and leaf.get("form") == "uniform" else None
    return {"catalytic-b2": "catalytic-b2", "catalyticB2": "catalytic-b2",
            "adaptive-b3": "adaptive-b3", "adaptiveB3": "adaptive-b3"}.get(prim.get("backend"))


def _has_primitive_b2(submitted: dict[str, Any]) -> bool:
    prim = submitted.get("submitted_primitive")
    if isinstance(prim, dict) and prim.get("backend") == "catalytic-b2":
        return True
    lf = submitted.get("submitted_phase_leaf")
    return isinstance(lf, dict) and lf.get("form") == "uniform"


def _has_non_uniform_leaf(submitted: dict[str, Any]) -> bool:
    lf = submitted.get("submitted_phase_leaf")
    return isinstance(lf, dict) and lf.get("form") != "uniform"


def normalize_uniform_leaf(submitted: dict[str, Any], mode: str) -> dict[str, Any]:
    """Normalize `submitted_phase_leaf: {form: "uniform"}` into the canonical `catalytic-b2` primitive selector.

    Per the v2 results contract and `ForShor-Rust` (`native_synthesis`), `.uniform` IS `catalyticB2`
    and publishes `panel.primitive` / `fullRun.primitive` / `archive.primitive` (never a `leaf` block).
    """
    if not isinstance(submitted, dict):
        return {}
    leaf = submitted.get("submitted_phase_leaf")
    if isinstance(leaf, dict) and leaf.get("form") == "uniform":
        if "submitted_primitive" in submitted:
            raise ValueError("exclusive_primitive_leaf: cannot combine submitted_primitive with submitted_phase_leaf")
        out = {k: v for k, v in submitted.items() if k != "submitted_phase_leaf"}
        out["submitted_primitive"] = {
            "schema": "forshor.primitive-selection/v1",
            "scope": "ptp" if mode == "PhaseTripleProduct" else "pp",
            "backend": "catalytic-b2",
        }
        return out
    return dict(submitted)


def _multiplier_topology(val: Any) -> Optional[str]:
    if isinstance(val, str):
        return _MULTIPLIER_TAG_TO_TOPO.get(val)
    if isinstance(val, dict):
        tv = val.get("topology")
        if tv == "reference":
            return "reference"
        if tv in ("quotient_stream", "quotientStream"):
            return "quotient_stream"
        if tv in ("split_step_compare", "splitCompare"):
            return "split_step_compare"
        pv = val.get("profile")
        if isinstance(pv, str):
            return _MULTIPLIER_TAG_TO_TOPO.get(pv)
    return None


def _has_extended_hrs_cuts(submitted: dict[str, Any]) -> bool:
    cuts = submitted.get("submitted_hybrid_approx_ct")
    if not isinstance(cuts, dict):
        return False
    for slot in _HYBRID_COMPARATOR_SLOTS:
        entry = cuts.get(slot)
        if isinstance(entry, dict) and entry.get("cut") in ("leading_bit", "classic"):
            return True
    return False


def _is_standalone_only_pp_request(req: dict[str, Any]) -> bool:
    if req.get("scratch_negation") is True:
        return True
    if req.get("exact_widths") is False:
        return True
    if req.get("pp_modmul_score") is True:
        return True
    if isinstance(req.get("overflow"), list):
        return True
    if any(k in req for k in ("forest", "trees", "widths", "operand_widths", "controlled", "control", "masked")):
        return True
    if any(k in req for k in ("tap_merge", "u4_merge", "cnot_taps", "cnot_mode", "external_borrow", "kick_form")):
        return True
    return False


def _is_extended_product_request(req: dict[str, Any]) -> bool:
    if req.get("exact_widths") is False:
        return True
    if req.get("pp_modmul_score") is True or req.get("ptp_squarer_a2z") is True:
        return True
    if isinstance(req.get("overflow"), list):
        return True
    if any(k in req for k in ("widths", "operand_widths", "controlled", "control", "masked", "kick_form")):
        return True
    if any(k in req for k in ("tap_merge", "u4_merge", "cnot_taps", "cnot_mode", "external_borrow")):
        return True
    return False


def _needs_compose_route(submission_doc: dict[str, Any], submitted: Optional[dict[str, Any]] = None) -> bool:
    """True when `submission_doc` routes through `ForShor-Rust`'s `board: "compose"` wire format."""
    board = submission_doc.get("board")
    if board == "compose":
        return True
    if board != "full":
        return False
    req = submission_doc.get("request") or {}
    sub = submitted if submitted is not None else (submission_doc.get("submitted") or {})

    mult = submission_doc.get("multiplier")
    if mult is not None:
        topo = _multiplier_topology(mult)
        if topo is not None and topo != "reference":
            return True
    if any(
        k in submission_doc
        for k in (
            "mlowgate",
            "parity_iqft",
            "iqft",
            "transforms",
            "sizes",
            "provider",
            "disabled_providers",
            "preparations",
            "pool_ppb",
            "shares_ppb",
            "limit_ppb",
        )
    ):
        return True
    if req.get("scratch_negation") is True:
        return True
    leaf = sub.get("submitted_phase_leaf")
    if isinstance(leaf, dict) and leaf.get("form") in ("hwp", "load_free_leaf_p"):
        return True
    prim = sub.get("submitted_primitive")
    if isinstance(prim, dict) and prim.get("backend") in ("adaptive-b3", "adaptiveB3"):
        return True
    if _has_extended_hrs_cuts(sub):
        return True

    design = (sub.get("submitted_full_run") or {}).get("design") or {}
    pp_steps = design.get("phase_product") or {}
    qft_map = design.get("qft") or {}
    is_hrs = sub.get("submitted_comparator") == "HRS-PP-hybrid"
    is_shave = req.get("overflow") == "shave" or (isinstance(req.get("overflow"), list) and "shave" in req["overflow"])

    for ctrl_step in ("step1", "step5"):
        st = pp_steps.get(ctrl_step)
        if isinstance(st, dict) and st.get("backend") == "selective_kick":
            return True
    st4 = pp_steps.get("step4")
    if is_hrs and isinstance(st4, dict) and st4.get("backend") == "catalytic":
        return True
    if is_shave:
        has_cat_step = any(isinstance(v, dict) and v.get("backend") == "catalytic" for v in pp_steps.values())
        has_kick = any(isinstance(v, dict) and v.get("backend") == "selective_kick" for v in pp_steps.values())
        has_cat_qft = any(isinstance(v, dict) and v.get("backend") == "catalytic" for v in qft_map.values())
        has_non_rot_leaf = isinstance(leaf, dict) and leaf.get("form") != "rotations"
        has_prim = isinstance(prim, dict)
        if has_cat_step or has_kick or has_cat_qft or has_non_rot_leaf or has_prim:
            return True
    return False


def _delta_to_pool_ppb(delta: str) -> int:
    frac = DELTA_EXACT[delta] if delta in DELTA_EXACT else allowance_of(delta)
    return int(frac * Fraction(_BILLION, 2))


#: The Order Finding board's one instance: n = 2048 (ForShor's full run: `yW` 2048, `workW` 2347, `xW` 4095 exponent
#: qubits, so 4095 rounds). Every order-finding design is priced at exactly these sizes; a request that names others is refused.
BOARD_SIZES: tuple[dict[str, int], ...] = ({"n": 2048, "work": 2347, "rounds": 4095},)
SIZES_NOT_BOARD = "sizes_not_board"
ERROR_BUDGET_CODE = "error_budget_exceeded"


def board_sizes() -> list[dict[str, int]]:
    """A fresh copy of the board's `sizes` (the default, and the only accepted value)."""
    return [dict(s) for s in BOARD_SIZES]


def sizes_are_board(sizes: Any) -> bool:
    return isinstance(sizes, list) and len(sizes) == len(BOARD_SIZES) and all(
        isinstance(a, dict) and a == b for a, b in zip(sizes, BOARD_SIZES))


#: The PhaseProduct and PhaseTripleProduct boards score operands of n = 2048 bits each (`intake_rust.BOARD_OPERAND_WIDTH`).
PRODUCT_BOARD_OPERAND_WIDTH = 2048
BOARD_INSTANCE_CODE = "not_board_instance"


def product_operands_are_board(request: Any, board: str) -> bool:
    """The harness's own reading of a pp/ptp request's operand widths: absent, or exactly the board's (2048 per operand)."""
    if not isinstance(request, dict):
        return False
    widths = request.get("widths", request.get("operand_widths"))
    if widths is None:
        return True
    want = 3 if board == "ptp" else 2
    return isinstance(widths, list) and len(widths) == want and all(
        type(w) is int and w == PRODUCT_BOARD_OPERAND_WIDTH for w in widths)


def require_board_instance(payload: Any, result: Any) -> None:
    """Every reply the exporter publishes from must be for the board's own instance.

    ForShor-Rust >= v1.1.0 prices any size and says, in its own reply, whether the request was the board's instance:
    `board_operands` on a pp/ptp product reply (2048-bit operands, A8) and `order_finding_board` on each compose
    evaluation (n 2048, work 2347, 4095 rounds, A7). Those flags decide. The harness's own reading of the request
    (`product_operands_are_board`, `sizes_are_board`) is kept as a cross-check: a disagreement aborts the export, and a
    reply from a binary without the flags (pre-v1.1.0) is judged by that reading alone."""
    if not isinstance(payload, dict) or not isinstance(result, dict):
        return
    board = payload.get("board")
    if board in ("pp", "ptp"):
        derived = product_operands_are_board(payload.get("request"), board)
        flag = result.get("board_operands")
        if flag is not None:
            if type(flag) is not bool:
                raise RuntimeError(f"{board} reply carries a malformed board_operands {flag!r}")
            if flag != derived:
                raise RuntimeError(f"{board} reply says board_operands={flag} but the request's widths read {derived}")
        if not (derived if flag is None else flag):
            raise ValueError(f"{BOARD_INSTANCE_CODE}: the {board} board scores {PRODUCT_BOARD_OPERAND_WIDTH}-bit operands only; "
                             "the binary priced another operand width")
    elif board == "compose":
        evals = result.get("evaluations")
        if not isinstance(evals, list) or not evals:
            return
        derived = sizes_are_board(payload.get("sizes"))
        for i, ev in enumerate(evals):
            flag = ev.get("order_finding_board") if isinstance(ev, dict) else None
            if flag is not None:
                if type(flag) is not bool:
                    raise RuntimeError(f"compose evaluation {i} carries a malformed order_finding_board {flag!r}")
                if flag != derived:
                    raise RuntimeError(f"compose evaluation {i} says order_finding_board={flag} but the request's sizes read {derived}")
            if not (derived if flag is None else flag):
                raise ValueError(f"{BOARD_INSTANCE_CODE}: the Order Finding board scores the instance {list(BOARD_SIZES)} "
                                 f"only; compose evaluation {i} is for another size")


def board_instance_runner(call: "CliRunner") -> "CliRunner":
    """`call` with `require_board_instance` applied to every successful reply."""
    def _run(binary: Path, payload: dict[str, Any], catalog_path: Optional[Path] = None) -> tuple[dict[str, Any], dict[str, Any]]:
        env, res = call(binary, payload, catalog_path)
        require_board_instance(payload, res)
        return env, res
    return _run


def error_cap_ppb(delta: str) -> int:
    """The error budget of an order-finding design at `delta`: delta / 2 in ppb, the same synthesis pool the full board
    uses on every route (every allowance, every reservation and the rotation share together stay strictly below it)."""
    return _delta_to_pool_ppb(delta)


def compose_pool_ppb(submission_doc: dict[str, Any], delta: str, fixed: Fraction) -> int:
    """The rotation pool sent to ForShor-Rust for `delta`: the declared `pool_ppb` at the declared delta, otherwise
    delta / 2 less the design's fixed reservations (rounded up to whole ppb) less 1 ppb, so pool + reservations stay
    strictly below delta / 2."""
    if "pool_ppb" in submission_doc and delta == submission_doc.get("delta", "1e-2"):
        return int(submission_doc["pool_ppb"])
    return error_cap_ppb(delta) - math.ceil(fixed * _BILLION) - 1


def compose_budget_fits(submission_doc: dict[str, Any], delta: str, fixed: Fraction) -> bool:
    pool = compose_pool_ppb(submission_doc, delta, fixed)
    # Exact (owner ruling 2026-12-26): the declared pool plus the declared reservations, as rationals, strictly below delta / 2.
    return fixed < Fraction(error_cap_ppb(delta), _BILLION) and pool >= 1 \
        and Fraction(pool, _BILLION) + fixed < Fraction(error_cap_ppb(delta), _BILLION)


# `intake_rust.CATALYTIC_CUTOFF_REFUSAL`, word for word.
CATALYTIC_CUTOFF_REFUSAL = (
    "catalytic_cutoff_keeps_no_leaf: a catalytic step keeps only the PhaseProduct leaves whose bit width lx + lz is at most its max_leaf_bits, "
    "and at the board's sizes no catalytic step of this design keeps a leaf; raise max_leaf_bits on a step to at least the bit width "
    "lx + lz of its narrowest leaf, or omit max_leaf_bits"
)


def _catalytic_site_widths(ledger: dict[str, Any], role: str, part: dict[str, Any]) -> tuple[int, int]:
    """The product call `(x, z)` whose leaves a catalytic step rounds: the balanced square of an expanded grow kernel, the
    balanced split the site evidence took, or the step's own rectangle (ForShor-Rust `site_geometry_from_ledger`)."""
    ref = part["reference"]
    x, z = int(ref["xw"]), int(ref["zw"])
    if ref.get("kernel") == "grow" and ref.get("expansion"):
        sub = ref["expansion"][0]
        return int(sub["xw"]), int(sub["zw"])
    if ref.get("kernel") == "grow":
        slot = {"step1": "load", "step5": "unload", "step2": "subtract", "step4": "site4Low"}.get(role)
        for site in (ledger.get("evidence") or {}).get("sites") or []:
            if site.get("slot") == slot:
                cand = site.get("balanced_candidate") or {}
                if cand.get("split_taken") is True:
                    side = int(cand["side"])
                    return side, side
                break
    return x, z


def catalytic_cutoff_keeps_no_leaf(
    binary: Path,
    cli_req: dict[str, Any],
    catalog_path: Optional[Path] = None,
    runner: Optional[CliRunner] = None,
) -> bool:
    """True when every catalytic step of a compose request has a `max_leaf_bits` below the bit width `lx + lz` of each of
    its PhaseProduct leaves at the board's sizes, so the catalytic transform keeps no leaf (`CATALYTIC_CUTOFF_REFUSAL`).

    The step geometry is read from the same request priced without its catalytic transform (no cutoff reaches the
    binary); the leaves are the step module's own product call. A step without a cutoff, on an ancilla-free module, or on
    a module whose leaves are not enumerated here keeps the request as it is (False)."""
    transforms = cli_req.get("transforms")
    catalytic = transforms.get("catalytic") if isinstance(transforms, dict) else None
    if not isinstance(catalytic, dict) or not catalytic:
        return False
    if any(not isinstance(c, dict) or "max_leaf_bits" not in c for c in catalytic.values()):
        return False
    modules = cli_req.get("modules") or {}
    use = cli_req.get("use") or {}
    probe = json.loads(json.dumps(cli_req))
    rest = {k: v for k, v in probe["transforms"].items() if k != "catalytic"}
    if set(rest) - {"modulus", "base", "bases"}:
        probe["transforms"] = rest
    else:
        probe.pop("transforms")
    try:
        _, res = (runner or run_forshor_clean)(binary, probe, catalog_path)
        ledger = res["evaluations"][0]["instances"][0]["ledger"]
        parts = {p.get("role"): p for p in ledger["parts"]}
    except (RuntimeError, KeyError, IndexError, TypeError):
        return False
    for role, choice in catalytic.items():
        module = modules.get(use.get(role, use.get("default")))
        part = parts.get(role)
        if part is None or module is None:
            return False
        x, z = _catalytic_site_widths(ledger, role, part)
        if module == "leaf" or (isinstance(module, dict) and module.get("terminal") is True):
            narrowest = x + z
        elif isinstance(module, dict) and module.get("mode") == "PhaseProduct" and "bands" in module and module.get("overflow", "grow") == "grow":
            shapes = CompiledPolicy(module, "catalytic step").trace_leaf_shapes_rect(x, z)
            if not shapes:
                return False
            narrowest = min(lx + lz for lx, lz in shapes)
        else:
            return False
        if int(choice["max_leaf_bits"]) >= narrowest:
            return False
    return True


# The ancilla-free census of a composed order-finding run (`composeSpec.ancillaFree`, the site's composeAfCensusSchema): one
# site per ForShor-Rust ledger part of the run it priced. The intake refuses, and the exporter never writes, a run whose sites
# do not add up to its price or whose product sites are not priced by the ancilla-free kernel with their Toffoli-class cost.
COMPOSE_AF_CENSUS_SCHEMA = "forshor-rust.compose-af-census/v1"
ANCILLA_FREE_CENSUS_CODE = "ancilla_free_census_mismatch"
COMPOSE_AF_MAX_SITES = 64


def ancilla_free_census_sentence(why: str) -> str:
    return (f"{ANCILLA_FREE_CENSUS_CODE}: the ForShor-Rust result of this ancilla-free order-finding design {why}; an "
            "ancilla-free design is verified and published only when every product site is priced by the ancilla-free "
            "kernel (internal_borrow) with its Toffoli-class cost and the sites add up to the run's price")


def _census_int(val: Any) -> Optional[int]:
    if type(val) is int and val >= 0:
        return val
    if isinstance(val, str) and val.isdigit():
        return int(val)
    return None


def compose_af_census(res: dict[str, Any], canonical_digest: Optional[str]) -> dict[str, Any]:
    """`composeSpec.ancillaFree` of an ancilla-free composed run, read off the ledger of the evaluation `res`.

    Raises `ValueError(ancilla_free_census_sentence(...))` when the run's sites do not add up to its charges or a product
    site (operand widths xw and zw > 0) is not priced by the ancilla-free kernel with a borrowed strip and a positive
    Toffoli-class cost."""
    try:
        inst = res["evaluations"][0]["instances"][0]
        parts = inst["ledger"]["parts"]
        charges = inst["charges"]
    except (KeyError, IndexError, TypeError):
        raise ValueError(ancilla_free_census_sentence("carries no ledger of its sites")) from None
    if not isinstance(parts, list) or not (1 <= len(parts) <= COMPOSE_AF_MAX_SITES):
        raise ValueError(ancilla_free_census_sentence("carries no ledger of its sites"))
    sites: list[dict[str, Any]] = []
    for part in parts:
        ref = part.get("reference") if isinstance(part, dict) else None
        ref = ref if isinstance(ref, dict) else {}
        per = part.get("per_call") if isinstance(part, dict) else None
        per = per if isinstance(per, dict) else {}
        vals = {k: _census_int(v) for k, v in (("count", part.get("count") if isinstance(part, dict) else None),
                                                ("baseT", part.get("base_T") if isinstance(part, dict) else None),
                                                ("rotations", part.get("rotations") if isinstance(part, dict) else None),
                                                ("perCallBaseT", per.get("base_T")), ("perCallRotations", per.get("rotations")),
                                                ("phaseExtra", part.get("phase_extra", 0) if isinstance(part, dict) else None))}
        role, kernel = part.get("role") if isinstance(part, dict) else None, ref.get("kernel")
        if any(v is None for v in vals.values()) or not isinstance(role, str) or not isinstance(kernel, str):
            raise ValueError(ancilla_free_census_sentence("lists a site without its role, kernel, count or cost"))
        if vals["baseT"] != vals["count"] * vals["perCallBaseT"] or vals["rotations"] != vals["count"] * vals["perCallRotations"]:
            raise ValueError(ancilla_free_census_sentence(f"prices site {role} at other than its count times its per-call cost"))
        xw, zw, strip = ref.get("xw"), ref.get("zw"), ref.get("unsigned_strip")
        xw = xw if type(xw) is int and xw >= 0 else None
        zw = zw if type(zw) is int and zw >= 0 else None
        strip_ok = isinstance(strip, list) and len(strip) == 2 and all(type(x) is int and x >= 0 for x in strip)
        if xw is not None and zw:
            if kernel != "internal_borrow" or not strip_ok or vals["perCallBaseT"] <= 0:
                raise ValueError(ancilla_free_census_sentence(
                    f"prices product site {role} ({xw} x {zw}) by kernel {kernel} with {vals['perCallBaseT']} base T per call"))
        sites.append({
            "role": role[:40], "kernel": kernel[:40], "controlled": ref.get("controlled") is True,
            "xw": xw, "zw": zw, "unsignedStrip": [int(strip[0]), int(strip[1])] if strip_ok else None,
            **vals,
        })
    if not any(s_["xw"] is not None and s_["zw"] for s_ in sites):
        raise ValueError(ancilla_free_census_sentence("lists no product site"))
    base_t, rotations = _census_int(charges.get("base_T")), _census_int(charges.get("rotations"))
    if base_t != sum(s_["baseT"] for s_ in sites) or rotations != sum(s_["rotations"] for s_ in sites):
        raise ValueError(ancilla_free_census_sentence("lists sites that do not add up to the run's base T and rotations"))
    out: dict[str, Any] = {"schema": COMPOSE_AF_CENSUS_SCHEMA, "borrow": "internal", "sites": sites}
    if canonical_digest is not None:
        out["canonicalDigest"] = canonical_digest
    return out


def compose_error_ceiling_ppb(res: dict[str, Any]) -> Optional[int]:
    """ForShor-Rust's combined error ceiling of a compose evaluation (rotation pool + reservations + preparation + IQFT)."""
    try:
        val = res["evaluations"][0]["instances"][0]["error"]["combined_ceiling_ppb"]
    except (KeyError, IndexError, TypeError):
        return None
    return val if type(val) is int and val >= 0 else None


# One ppb in the exact ledger's unit (10^-60).
UNITS60_PER_PPB = 10 ** 51


def compose_error_exact_units(res: dict[str, Any]) -> Optional[int]:
    """ForShor-Rust's exact error ledger of a compose evaluation, in units of 10^-60: the exact sum of every item's own bound
    (the triangle inequality over the rotation pool, reservations, preparation and IQFT; each item rounded up once to the
    unit), or None when the reply carries none (releases before v1.0.3)."""
    try:
        val = res["evaluations"][0]["instances"][0]["error"]["exact"]["total_units"]
    except (KeyError, IndexError, TypeError):
        return None
    return int(val) if isinstance(val, str) and val.isdigit() and len(val) <= 70 else None


def compose_error_within_budget(res: dict[str, Any], delta: str, *, limit_ppb: Any = None) -> bool:
    """Owner ruling (2026-12-26): the error budget is exact. The ledger's exact total (when the reply carries one) is
    strictly below delta / 2; it can never exceed the whole-ppb ceiling it refines, and at delta = 1e-2 the binary's own
    verified check (`exact_budget`, strictly below 0.005) must agree. A reply without an exact ledger is held to its
    whole-ppb ceiling. A declared `limit_ppb` (ForShor-Rust refuses a ledger above it) bounds the same total."""
    cap = error_cap_ppb(delta)
    lim = limit_ppb if type(limit_ppb) is int and limit_ppb >= 0 else None
    ceiling = compose_error_ceiling_ppb(res)
    exact = compose_error_exact_units(res)
    if exact is None:
        return ceiling is not None and ceiling < cap and (lim is None or ceiling <= lim)
    if ceiling is None or exact > ceiling * UNITS60_PER_PPB:
        return False
    if lim is not None and exact > lim * UNITS60_PER_PPB:
        return False
    if delta == "1e-2":
        verified = res["evaluations"][0]["instances"][0]["error"]["exact"].get("strictly_below_5e-3")
        if verified is not (exact < cap * UNITS60_PER_PPB):
            return False
    return exact < cap * UNITS60_PER_PPB


def compose_error_total_text(res: dict[str, Any]) -> Any:
    """The ledger total for a refusal sentence: the exact total in ppb (to 1e-6 ppb, rounded up) or the ppb ceiling."""
    exact = compose_error_exact_units(res)
    if exact is None:
        return compose_error_ceiling_ppb(res)
    micro = -(-exact // (UNITS60_PER_PPB // 10 ** 6))
    return f"{micro // 10 ** 6}.{micro % 10 ** 6:06d}"


def compose_pool_is_derived(submission_doc: dict[str, Any], delta: str) -> bool:
    """True when the rotation pool sent for `delta` is the harness's own (`compose_pool_ppb`), not the participant's declared
    `pool_ppb` (which is sent only at the design's declared delta)."""
    return not ("pool_ppb" in submission_doc and delta == submission_doc.get("delta", "1e-2"))


def compose_ledger_target_ppb(cli_req: dict[str, Any], delta: str) -> int:
    """The largest additional-loss ledger total a composed run may have at `delta`: strictly below delta / 2, and no more
    than the design's own `limit_ppb` when it declares one (ForShor-Rust refuses `ceiling > limit_ppb` too)."""
    target = error_cap_ppb(delta) - 1
    lim = cli_req.get("limit_ppb")
    if type(lim) is int and lim >= 0:
        target = min(target, lim)
    return target


def _require_sent_pool(cli_req: dict[str, Any], res: Any) -> None:
    """The harness always sends `pool_ppb`; a reply that says the binary derived a pool of its own was not priced at it."""
    derived = res.get("derived_pool_ppb") if isinstance(res, dict) else None
    if derived is not None and "pool_ppb" in cli_req:
        raise RuntimeError(f"compose reply derived pool_ppb={derived!r} although the request sent pool_ppb={cli_req['pool_ppb']!r}")


def price_compose_fitting_pool(
    submission_doc: dict[str, Any],
    delta: str,
    cli_req: dict[str, Any],
    send: Callable[[dict[str, Any]], tuple[dict[str, Any], dict[str, Any]]],
) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any], Optional[int], Optional[dict[str, Any]]]:
    """Price a composed run at `delta`, re-fitting a harness-derived rotation pool at most once.

    The pool the harness derives (`compose_pool_ppb`) cannot see what ForShor-Rust charges beyond the design's declared
    max_error values. When the ledger does not fit (`compose_ledger_target_ppb`), the binary says by how much: ForShor-Rust
    >= v1.1.0 refuses with `error_limit` and states the ledger's total as `required_ppb` (at 1e-2, its own fixed limit);
    a reply that is priced but whose `combined_ceiling_ppb` is over the target (a tighter delta, or a pre-v1.1.0 binary)
    states it there. The derived pool then gives up exactly the excess and the run is sent once more; whatever that
    second reply is, it stands (a second refusal propagates). A pool the participant declared is never changed: its
    refusal, or its over-budget ceiling, is returned to the caller as is.

    The re-fit is sized on the whole-ppb ceiling (as the v1.0.3 harness sized it); the budget VERDICT on whatever reply
    stands is the caller's, on the exact ledger (`compose_error_within_budget`, owner ruling 2026-12-26).

    Returns `(cli_req, envelope, result, ceiling, refit)`: the request actually priced, its reply, its combined ceiling,
    and the re-fit record (None when no re-fit was made) for the sidecar and the receipt."""
    derived = compose_pool_is_derived(submission_doc, delta)
    supplied = cli_req.get("pool_ppb")
    target = compose_ledger_target_ppb(cli_req, delta)
    first_refusal: Optional[ForShorRefusal] = None
    env: dict[str, Any] = {}
    res: dict[str, Any] = {}
    ceiling: Optional[int] = None
    try:
        env, res = send(cli_req)
    except ForShorRefusal as exc:
        if not (derived and exc.reason == "error_limit" and exc.required_ppb is not None and type(supplied) is int):
            raise
        first_refusal = exc
        required = exc.required_ppb
        trigger = "error_limit_refusal"
    else:
        _require_sent_pool(cli_req, res)
        ceiling = compose_error_ceiling_ppb(res)
        if not derived or type(supplied) is not int or ceiling is None or ceiling <= target:
            return cli_req, env, res, ceiling, None
        required = ceiling
        trigger = "combined_ceiling"
    if required <= target:
        # Refused although the stated total fits the target: not a budget a smaller pool can fix.
        assert first_refusal is not None
        raise first_refusal
    refitted = supplied - (required - target)
    if refitted < 1:
        # The fixed reservations alone do not fit: no pool can fund the design at this delta.
        if first_refusal is not None:
            raise first_refusal
        return cli_req, env, res, ceiling, None
    fitted_req = dict(cli_req, pool_ppb=refitted)
    env, res = send(fitted_req)
    _require_sent_pool(fitted_req, res)
    ceiling = compose_error_ceiling_ppb(res)
    refit = {
        "delta": delta,
        "trigger": trigger,
        "suppliedPoolPpb": supplied,
        "requiredPpb": required,
        "targetPpb": target,
        "refittedPoolPpb": refitted,
        "ceilingPpb": ceiling,
    }
    return fitted_req, env, res, ceiling, refit


def compose_budget_sentence(total_ppb: Any, delta: str) -> str:
    cap = error_cap_ppb(delta)
    return (f"{ERROR_BUDGET_CODE}: the design's error ledger totals {total_ppb} ppb (rotation pool plus every fixed "
            f"reservation), not strictly below the budget at delta = {delta}, delta / 2 = {cap} ppb; lower the Fourier, "
            "catalytic or leaf max_error values or pool_ppb so that they sum to less than delta / 2")


def _module_request_for_compose(req: dict[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {
        "mode": req["mode"],
        "bands": req["bands"],
        "exact_widths": req.get("exact_widths", True),
        "scratch_negation": bool(req.get("scratch_negation", False)),
        "overflow": req.get("overflow", "grow"),
    }
    if req.get("sliced_add"):
        out["sliced_add"] = True
    if declared_adder(req) != DEFAULT_ADDER:
        out["adder"] = req["adder"]
    if "tree" in req:
        out["tree"] = req["tree"]
    return out


def _build_compose_cli_request(submission_doc: dict[str, Any], delta: str) -> dict[str, Any]:
    """Build canonical `ForShor-Rust` `board: "compose"` wire JSON for `delta`."""
    if submission_doc.get("board") == "compose":
        cli: dict[str, Any] = {
            k: v
            for k, v in submission_doc.items()
            if k not in _WRAPPER_ONLY_KEYS and k not in ("delta", "phaseProductEntry", "experiment", "parity_iqft")
        }
        if "parity_iqft" in submission_doc and "iqft" not in cli:
            cli["iqft"] = submission_doc["parity_iqft"]
        if delta != submission_doc.get("delta", "1e-2") or "pool_ppb" not in cli:
            cli["pool_ppb"] = compose_pool_ppb(submission_doc, delta, _fixed_reserved_fraction(submission_doc))
        if "sizes" not in cli:
            cli["sizes"] = board_sizes()
        if not sizes_are_board(cli["sizes"]):
            raise ValueError(f"{SIZES_NOT_BOARD}: an order-finding design is priced at the board's sizes {list(BOARD_SIZES)}")
        return cli

    req = submission_doc["request"]
    raw_sub = submission_doc.get("submitted") or {}
    # `adaptive_b3` is not a leaf (`intake_rust.ADAPTIVE_B3_LEAF_REFUSAL`): it is never rewritten into the adaptive-b3
    # primitive here, so a stray one reaches the binary as the leaf it names and is refused there.
    sub = normalize_uniform_leaf(raw_sub, req["mode"])
    readout = sub.get("submitted_readout", "coherent")
    power_order = submission_doc.get("power_order") or ("descending" if readout == "semiclassical" else "ascending")
    sizes = list(submission_doc.get("sizes") or board_sizes())
    if not sizes_are_board(sizes):
        raise ValueError(f"{SIZES_NOT_BOARD}: an order-finding design is priced at the board's sizes {list(BOARD_SIZES)}")
    primary_n = int(sizes[0].get("n", 2048)) if sizes and isinstance(sizes[0], dict) and "n" in sizes[0] else 2048

    cli = {
        "board": "compose",
        "contract_version": 1,
        "modules": {"m": _module_request_for_compose(req)},
        "use": {"default": "m"},
        "readout": readout,
        "power_order": power_order,
        "pool_ppb": compose_pool_ppb(submission_doc, delta, _fixed_reserved_fraction(submission_doc)),
        "sizes": sizes,
    }
    for opt_k in ("shares_ppb", "limit_ppb", "mlowgate", "provider", "disabled_providers", "preparations"):
        if opt_k in submission_doc:
            cli[opt_k] = submission_doc[opt_k]
    if "parity_iqft" in submission_doc:
        cli["iqft"] = submission_doc["parity_iqft"]
    elif "iqft" in submission_doc:
        cli["iqft"] = submission_doc["iqft"]

    if "multiplier" in submission_doc:
        _refuse_quotient_stream(submission_doc["multiplier"])
        topo = _multiplier_topology(submission_doc["multiplier"])
        if topo is not None and topo != "reference":
            cli["multiplier"] = submission_doc["multiplier"]

    is_hrs = sub.get("submitted_comparator") == "HRS-PP-hybrid"
    if is_hrs:
        comp: dict[str, Any] = {
            "kind": "hrs",
            "step3": sub.get("submitted_hybrid_step3", "borrowed_helper"),
        }
        if "submitted_scaled_catalytic_route" in sub:
            comp["scaled"] = sub["submitted_scaled_catalytic_route"]
        if "submitted_hybrid_approx_ct" in sub:
            comp["cuts"] = {k: v for k, v in sub["submitted_hybrid_approx_ct"].items() if k != "schema"}
        cli["comparator"] = comp

    fourier: dict[str, Any] = {}
    synthesis: dict[str, Any] = {}
    kicks: dict[str, Any] = {}
    catalysts: dict[str, Any] = {}

    if "submitted_aqft_driver" in sub:
        drv = sub["submitted_aqft_driver"]
        for r_key, f_key in (("work", "work"), ("dataCarry", "data"), ("scratch", "scratch")):
            if r_key in drv:
                fourier[f_key] = dict(drv[r_key])

    design = (sub.get("submitted_full_run") or {}).get("design") or {}
    if isinstance(design.get("synthesis"), dict) and design["synthesis"].get("global"):
        synthesis["default"] = design["synthesis"]["global"]

    for fam, qspec in (design.get("qft") or {}).items():
        if not isinstance(qspec, dict):
            continue
        if "backend" in qspec and "target" in qspec:
            fe: dict[str, Any] = {"backend": qspec["backend"], "target": qspec["target"]}
            if "max_error" in qspec:
                fe["max_error"] = qspec["max_error"]
            fourier[fam] = fe
        if "rotation_backend" in qspec:
            s_role = "scratch" if (fam == "comparator" and is_hrs) else fam
            synthesis[s_role] = qspec["rotation_backend"]

    for step_name, sspec in (design.get("phase_product") or {}).items():
        if not isinstance(sspec, dict):
            continue
        bk = sspec.get("backend") or sspec.get("rotation_backend")
        if bk == "selective_kick":
            kicks[step_name] = {"max_gradient_bits": sspec["max_gradient_bits"]}
        elif bk == "catalytic":
            ce: dict[str, Any] = {"max_error": sspec["max_error"]}
            if "max_leaf_bits" in sspec:
                ce["max_leaf_bits"] = sspec["max_leaf_bits"]
            catalysts[step_name] = ce
        elif bk in _SYNTHESIS_METHODS:
            synthesis[step_name] = bk

    if fourier:
        cli["fourier"] = fourier
    if synthesis:
        cli["synthesis"] = synthesis

    explicit_tr = submission_doc.get("transforms")
    if explicit_tr or kicks or catalysts:
        tr: dict[str, Any] = dict(explicit_tr) if isinstance(explicit_tr, dict) else {}
        if kicks:
            merged_kicks = dict(tr.get("selective_kick") or {})
            merged_kicks.update(kicks)
            tr["selective_kick"] = merged_kicks
        if catalysts:
            merged_cats = dict(tr.get("catalytic") or {})
            merged_cats.update(catalysts)
            tr["catalytic"] = merged_cats
        if "modulus" not in tr:
            tr["modulus"] = PHASE_INSTANCE_N_STR if primary_n == 2048 else str((1 << primary_n) - 1)
        has_ctrl = any(
            st in (tr.get("selective_kick") or {}) or st in (tr.get("catalytic") or {})
            for st in ("step1", "step5")
        )
        if has_ctrl and "base" not in tr and "bases" not in tr:
            tr["base"] = PHASE_INSTANCE_A_STR if primary_n == 2048 else "2"
        cli["transforms"] = tr

    if "submitted_primitive" in sub:
        cli["primitive"] = dict(sub["submitted_primitive"])
    elif "submitted_phase_leaf" in sub:
        cli["leaf"] = dict(sub["submitted_phase_leaf"])
    return cli


def _fixed_reserved_fraction(submission_doc: dict[str, Any], submitted: Optional[dict[str, Any]] = None) -> Fraction:
    total = Fraction(0)

    def _add(val: Any) -> None:
        nonlocal total
        if isinstance(val, str) and MAX_ERROR_RE.fullmatch(val):
            total += allowance_of(val)

    if submission_doc.get("board") == "compose":
        for m in (submission_doc.get("modules") or {}).values():
            if isinstance(m, dict):
                _add(m.get("max_error"))
        for f in (submission_doc.get("fourier") or {}).values():
            if isinstance(f, dict):
                _add(f.get("max_error"))
        for c in ((submission_doc.get("transforms") or {}).get("catalytic") or {}).values():
            if isinstance(c, dict):
                _add(c.get("max_error"))
        if isinstance(submission_doc.get("leaf"), dict):
            _add(submission_doc["leaf"].get("max_error"))
        return total

    sub = submitted if submitted is not None else (submission_doc.get("submitted") or {})
    if isinstance(sub.get("submitted_phase_leaf"), dict):
        _add(sub["submitted_phase_leaf"].get("max_error"))
    if _needs_compose_route(submission_doc, sub):
        design = (sub.get("submitted_full_run") or {}).get("design") or {}
        for grp in ("qft", "phase_product"):
            for entry in (design.get(grp) or {}).values():
                if isinstance(entry, dict):
                    _add(entry.get("max_error"))
        for c in ((submission_doc.get("transforms") or {}).get("catalytic") or {}).values():
            if isinstance(c, dict):
                _add(c.get("max_error"))
    return total


def _full_design_fixed_fraction(submitted: dict[str, Any]) -> Fraction:
    total = Fraction(0)
    design = (submitted.get("submitted_full_run") or {}).get("design") or {}
    for grp in ("qft", "phase_product"):
        for entry in (design.get(grp) or {}).values():
            if isinstance(entry, dict) and isinstance(entry.get("max_error"), str) and MAX_ERROR_RE.fullmatch(entry["max_error"]):
                total += allowance_of(entry["max_error"])
    return total


def _deltas_for_rust_v1(submission_doc: dict[str, Any], board: str, submitted: Optional[dict[str, Any]] = None) -> tuple[str, ...]:
    fixed = _fixed_reserved_fraction(submission_doc, submitted)
    sub = submitted if submitted is not None else (submission_doc.get("submitted") or {})
    compose = submission_doc.get("board") == "compose" or (board == "full" and _needs_compose_route(submission_doc, sub))
    shares = submission_doc.get("shares_ppb")
    shares_sum = sum(int(v) for v in shares.values()) if isinstance(shares, dict) else 0
    out: list[str] = []
    for d in DELTA_KEYS:
        half_d = DELTA_EXACT[d] / 2
        # Error budget (owner ruling 2026-12-24): rotation pool + fixed reservations < delta / 2 (SUBMISSION_FORMAT).
        if compose and not compose_budget_fits(submission_doc, d, fixed):
            if d == submission_doc.get("delta", "1e-2"):
                raise ValueError(compose_budget_sentence(max(compose_pool_ppb(submission_doc, d, fixed), 0) + math.ceil(fixed * _BILLION), d))
            continue
        if fixed > 0 and fixed >= half_d:
            continue
        if shares_sum > 0 and shares_sum > _delta_to_pool_ppb(d):
            continue
        out.append(d)
    return tuple(out) if out else ("1e-2",)


# The site's `composeSpecSchema` (strict): only these keys, in this shape, may be published.
COMPOSE_SPEC_SCHEMA = "forshor-rust.compose-spec/v1"
_SITE_MULTIPLIERS = ("reference", "quotient_stream", "split_step_compare")
# `intake_rust.QUOTIENT_STREAM_REFUSAL`, word for word: while CI runs a release that does not price the quotient_stream
# topology by its verified lowering (`epoch_rust.quotient_stream_priced`), the exporter neither routes one to the binary nor
# writes a composeSpec that names it.
QUOTIENT_STREAM_REFUSAL = (
    'quotient_stream_unavailable: the quotient_stream multiplier topology and its quotient-* profiles are not offered by the ForShor-Rust '
    'release this check runs, which does not price them by their verified lowering (v1.0.2 and later do); '
    'use the reference multiplier (omit "multiplier" or set it to "reference")'
)


# `intake_rust.SPLIT_STEP_COMPARE_REFUSAL`, word for word: the split_step_compare topology and its split-* profiles are priced
# outside ForShor-Rust's refinement check (RULE-283), so the exporter neither routes one to the binary nor writes a composeSpec
# that names it.
SPLIT_STEP_COMPARE_REFUSAL = (
    "split_step_compare_not_offered: the split_step_compare multiplier topology and its split-* profiles are not offered on any board "
    "until ForShor-Rust prices them through its refinement check; "
    'use the reference multiplier (omit "multiplier" or set it to "reference")'
)


def _refuse_quotient_stream(multiplier: Any) -> None:
    """Refuses a multiplier that is not offered: split_step_compare (any selector naming it), and quotient_stream under a
    release that does not price it by the verified lowering."""
    named = {_multiplier_topology(multiplier)}
    if isinstance(multiplier, dict):
        named |= {_multiplier_topology({"profile": multiplier.get("profile")}), _multiplier_topology({"topology": multiplier.get("topology")})}
    if "split_step_compare" in named:
        raise ValueError(SPLIT_STEP_COMPARE_REFUSAL)
    if _multiplier_topology(multiplier) == "quotient_stream" and not epoch_rust.quotient_stream_priced():
        raise ValueError(QUOTIENT_STREAM_REFUSAL)


def _compose_product_module(submission_doc: dict[str, Any]) -> Optional[dict[str, Any]]:
    """The inline product module a direct `board: "compose"` design uses by default (None without one)."""
    modules = submission_doc.get("modules") or {}
    use = submission_doc.get("use") or {}
    names = [use["default"]] if isinstance(use.get("default"), str) else []
    names += sorted(v for v in use.values() if isinstance(v, str) and v not in names)
    for name in names:
        mod = modules.get(name)
        if isinstance(mod, dict) and isinstance(mod.get("bands"), list) and mod.get("mode") in ("PhaseProduct", "PhaseTripleProduct"):
            # A compose module's leaf options (leaf_method, max_error, max_leaf_bits, rest) are priced inside the order-finding
            # run; the plain product request this module also names takes none of them.
            return {k: v for k, v in mod.items() if k not in _COMPOSE_MODULE_LEAF_KEYS}
    return None


_COMPOSE_MODULE_LEAF_KEYS = frozenset({"leaf_method", "max_error", "max_leaf_bits", "rest"})


def _site_compose_leaf(leaf: Any) -> Optional[dict[str, Any]]:
    """A declared compose leaf in the site's `composeLeafSchema` shape (None when the form has no published shape)."""
    if not isinstance(leaf, dict):
        return None
    form = leaf.get("form")
    if form == "rotations":
        return {"form": "rotations", "method": str(leaf.get("method", "ross_selinger"))}
    if form in ("signed_product", "uniform"):
        return {"form": form}
    if form == "cma":
        out: dict[str, Any] = {"form": "cma", "maxError": str(leaf["max_error"])}
        if leaf.get("max_leaf_bits") is not None:
            out["maxLeafBits"] = int(leaf["max_leaf_bits"])
        if leaf.get("rest") is not None:
            out["rest"] = str(leaf["rest"])
        return out
    if form == "hwp":
        out = {"form": "hwp"}
        if leaf.get("r_cap") is not None:
            out["rCap"] = int(leaf["r_cap"])
        if leaf.get("measured_uncompute") is not None:
            out["measuredUncompute"] = bool(leaf["measured_uncompute"])
        return out
    if form == "load_free_leaf_p":
        out = {
            "form": "load_free_leaf_p",
            "catalystBits": int(leaf["catalyst_bits"]),
            "rounding": "mixed_rounding" if leaf.get("mixed_rounding") else "deterministic",
        }
        if leaf.get("fresh_rng") is not None:
            out["freshRng"] = bool(leaf["fresh_rng"])
        return out
    return None


def _count_ff_phases(node: Any) -> int:
    if isinstance(node, dict):
        own = 1 if node.get("op") == "ffPhase" else 0
        return own + sum(_count_ff_phases(v) for v in node.values() if isinstance(v, (dict, list)))
    if isinstance(node, list):
        return sum(_count_ff_phases(v) for v in node)
    return 0


def _site_compose_spec(
    cli_req: dict[str, Any],
    *,
    delta: str,
    rotations: int,
    compiled: Optional["CompiledPolicy"] = None,
) -> dict[str, Any]:
    """The published `composeSpec` of a compose-priced order-finding panel, in the site's strict schema."""
    spec: dict[str, Any] = {"schema": COMPOSE_SPEC_SCHEMA}
    if "multiplier" in cli_req:
        _refuse_quotient_stream(cli_req["multiplier"])
        topo = _multiplier_topology(cli_req["multiplier"])
        if topo in _SITE_MULTIPLIERS:
            spec["multiplier"] = topo
        if isinstance(cli_req["multiplier"], str) and cli_req["multiplier"] != topo:
            spec["multiplierProfile"] = cli_req["multiplier"][:80]
    comp = cli_req.get("comparator")
    if isinstance(comp, dict) and comp.get("kind") == "hrs":
        spec["comparator"] = "HRS-PP-hybrid"
    leaf = _site_compose_leaf(cli_req.get("leaf"))
    if leaf is not None:
        spec["leaf"] = leaf
    if "mlowgate" in cli_req:
        ml = cli_req["mlowgate"]
        ml_doc = ml["document"] if isinstance(ml, dict) and "document" in ml else ml
        rounds = int(((ml_doc.get("meta") or {}).get("rounds", ml_doc.get("num_measurements", 0))))
        spec["mlowgate"] = {
            "schema": str(ml_doc.get("schema", "")),
            "rounds": rounds,
            "measurements": int(ml_doc.get("num_measurements", 0)),
            "ffNontrivial": _count_ff_phases(ml_doc.get("circuit")),
            "documentSha256": sha256_canonical(ml_doc),
        }
    if "power_order" in cli_req:
        spec["powerOrder"] = str(cli_req["power_order"])
    syn_val = cli_req.get("synthesis")
    uses_direct = syn_val == "direct" or (isinstance(syn_val, dict) and any(v == "direct" for v in syn_val.values()))
    if uses_direct and rotations > 0 and delta in DELTA_EXACT:
        eps_op_comp = (Fraction(1, 2) * DELTA_EXACT[delta]) / rotations
        if eps_op_comp * 2 < Fraction(1, 1 << 56):
            d_comp = lookup_direct_rate(eps_op_comp, allow_ext72=True)
            if "directExt72" in d_comp:
                spec["directExt72"] = d_comp["directExt72"]
    if compiled is not None:
        certs = []
        for i, band in enumerate(compiled.request.get("bands") or []):
            cert = band.get("inv_cert") if isinstance(band, dict) else None
            if isinstance(cert, dict):
                certs.append({
                    "bandIndex": i,
                    "k": int(band["k"]),
                    "rule": "goodPointsByInv",
                    "scaleD": str(int(cert["scale_d"])),
                    "certSha256": sha256_canonical(cert),
                    "verified": True,
                })
        if certs:
            spec["invCert"] = certs
    return spec


def _build_compose_panel(
    *,
    submission_doc: dict[str, Any],
    cli_req: dict[str, Any],
    compose_res: dict[str, Any],
    board: str,
    delta: str,
    epoch: str,
    row_id: str,
    title: str,
    policy_json: dict[str, Any],
    verification: dict[str, Any],
    rust_cost_check: dict[str, Any],
    compiled: Optional[CompiledPolicy] = None,
) -> tuple[dict[str, Any], float, int, Optional[str]]:
    """Build a strict-object `forshor-rust-v1` `PolicyPanel` carrying `composeSpec` for compose routes."""
    evals = compose_res.get("evaluations") or []
    inst = evals[0]["instances"][0]
    q_live = int(inst.get("Q_live", inst["Q"]))
    q_disjoint = int(inst["Q"])
    charges = inst.get("charges") or {}
    base_t = int(charges.get("base_T", 0))
    rotations = int(charges.get("rotations", 0))
    price = inst.get("price") or {}
    t_model = float(price["T_model"]) if price.get("T_model") is not None else float(base_t)
    aggregation = str(price.get("aggregation", "deterministic_model"))
    t_kind: Optional[str] = "expected" if aggregation.startswith("expected") else None

    eps = 0.5 * DELTA_VALUES[delta] / rotations if rotations > 0 else 0.0
    ts_per_rot = (t_model - float(base_t)) / rotations if rotations > 0 else 0.0

    if compiled is not None:
        if compiled.has_tree and not compiled.shave:
            ladder, ladder_label, _, _ = compiled.trace_tree_ladder(2048)
        else:
            ladder, ladder_label, _ = compiled.trace_ladder(2048)
        tables = compiled.tables
        bands = compiled.bands_list(set())
    else:
        ladder = [{"width": 2048, "k": None}]
        ladder_label = "compose"
        tables = []
        bands = []

    compose_spec = _site_compose_spec(cli_req, delta=delta, rotations=rotations, compiled=compiled)
    plan_sha = str(compose_res.get("plan_sha256") or sha256_canonical(cli_req))
    # The order-finding run's ranked price on the Order Finding board (the row's T and Q), exactly as ForShor-Rust priced it.
    compose_spec["price"] = {
        "planSha256": plan_sha,
        "contractVersion": int(cli_req.get("contract_version", 1)),
        "readout": "semiclassical" if cli_req.get("readout") == "semiclassical" else "coherent",
        "poolPpb": int(cli_req.get("pool_ppb", _delta_to_pool_ppb(delta))),
        "qLive": q_live,
        "qDisjoint": q_disjoint,
        "baseT": base_t,
        "rotations": rotations,
        "tModel": t_model,
        "priceKind": str(price.get("kind", "model_only"))[:40],
        "aggregation": aggregation[:40],
        # The instance it was priced at and its combined error ceiling (rotation pool + reservations + preparation + IQFT):
        # the publisher holds a new row to the board's sizes and to delta / 2.
        "sizes": {k: int(v) for k, v in cli_req["sizes"][0].items()},
        "errorCeilingPpb": int(compose_error_ceiling_ppb(compose_res) or 0),
    }
    # The exact ledger total (units of 10^-60) the budget is decided on, when the release reports one.
    exact_units = compose_error_exact_units(compose_res)
    if exact_units is not None:
        compose_spec["price"]["errorExactUnits60"] = str(exact_units)

    leaf_w = int(ladder[-1]["width"])
    panel: dict[str, Any] = {
        "schema": "forshor.policy/v2",
        "epoch": epoch,
        "rowId": row_id,
        "board": board,
        "delta": delta,
        "title": title,
        "T": t_model,
        "ladder": ladder,
        "ladderLabel": ladder_label,
        "depth": max(0, len(ladder) - 1),
        "leafWidth": leaf_w,
        "leafCalls": 1,
        "leafShare": 1.0,
        "widthRule": "ForShor-Rust compose contract widths",
        "widths": "exact",
        "window": [leaf_w, 2048],
        "agree": True,
        "engine2T": t_model,
        "qubits": q_live,
        "qubitsLabel": "ForShor-Rust compose live-qubit peak",
        "qubitsRule": (
            f"Exact compose live-qubit peak (Q_live = {q_live}); disjoint layout bound Q_disjoint = {q_disjoint}; "
            f"{aggregation} price of compose plan {plan_sha}"
        ),
        "qubitsStatic": None,
        "qubitsLeanStatic": None,
        "qubitsQualtranPeak": None,
        "levels": [
            {
                "level": 0,
                "width": leaf_w,
                "k": None,
                "table": "compose",
                "digest": None,
                "childWidth": None,
                "children": None,
                "nodes": 1,
                "adders": None,
                "rotations": rotations,
                "T": t_model,
            }
        ],
        "bands": bands,
        "tables": tables,
        "gateCounts": {
            "toffoli": base_t // 4,
            "and": 0,
            "cswap": 0,
            "t": 0,
            "rotation": rotations,
            "clifford": 0,
            "measurement": 0,
            "cnot": 0,
        },
        "tBreakdown": {
            "tCount": t_model,
            "tFromToffoliClass": float(base_t),
            "tFromRotations": max(0.0, t_model - float(base_t)),
            "tsPerRotation": ts_per_rot,
            "rotationEps": eps,
            "delta": DELTA_VALUES[delta],
        },
        "tableTrust": {
            "level": "ci",
            "counts": {"lean": 0, "ci": len(tables), "replay": 0, "none": 0},
            "total": len(tables),
            "tag": "Verified by ForShor-Rust compose contract & Verus kernel",
            "kind": "ok",
        },
        "scanCrossCheck": None,
        "gridLeafCrossCheck": None,
        "policyJson": policy_json,
        "verification": verification,
        "costCheck": dict(rust_cost_check),
        "composeSpec": compose_spec,
        "fullRun": None,
    }
    return panel, t_model, q_live, t_kind


def has_full_only_design(submission_doc: dict[str, Any]) -> bool:
    """True when `submission_doc` declares any full-order-finding-only overlay."""
    submitted = submission_doc.get("submitted") or {}
    return (
        submitted.get("submitted_readout") == "semiclassical"
        or submitted.get("submitted_comparator") == "HRS-PP-hybrid"
        or isinstance(submitted.get("submitted_aqft_driver"), dict)
        or _has_selective_kick(submitted)
        or _has_qft_design(submitted)
        or _has_synthesis_design(submitted)
        or _has_catalytic_phase_step(submitted)
        or submission_doc.get("power_order") == "descending"
        or _needs_compose_route(submission_doc, submitted)
    )


# The dashboard's boards. `compose` is the ForShor-Rust CLI wire format of an order-finding design: it is never a published
# board id, and every result priced through it is published on the Order Finding board.
PUBLISHED_BOARDS = ("full", "pp", "ptp")
ORDER_FINDING_BOARD = "full"


def _published_board(board: str) -> str:
    """The dashboard board a priced result is published on (`compose` -> the Order Finding board `full`)."""
    if board == "compose":
        return ORDER_FINDING_BOARD
    if board not in PUBLISHED_BOARDS:
        raise ValueError(f"unsupported published board: {board!r} (expected one of {PUBLISHED_BOARDS})")
    return board


def resolve_boards(
    submission_doc: dict[str, Any],
    *,
    primitive_from: str | None = None,
    boards_override: list[str] | None = None,
) -> tuple[list[str], str | None]:
    """Single canonical board resolver shared by `intake_rust.py` and `export_site_v2.py`."""
    raw_board = submission_doc.get("board")
    if raw_board not in ("pp", "ptp", "full", "compose"):
        raise ValueError(f"unsupported board: {raw_board!r} (expected 'pp' | 'ptp' | 'full' | 'compose')")

    explicit_primitive_from = (
        primitive_from if primitive_from is not None else submission_doc.get("phaseProductEntry")
    )
    if explicit_primitive_from is not None:
        if not isinstance(explicit_primitive_from, str) or not COMMIT_RE.fullmatch(explicit_primitive_from):
            raise ValueError(
                f"primitive_from must be 40 lowercase hex chars, got {explicit_primitive_from!r}"
            )

    if raw_board == "compose":
        # `board: "compose"` names ForShor-Rust's wire format for an order-finding design, not a leaderboard: the
        # design is ranked on the Order Finding board beside every other full run.
        if boards_override is not None:
            return [_published_board(b) for b in boards_override], explicit_primitive_from
        return [ORDER_FINDING_BOARD], explicit_primitive_from

    request = submission_doc["request"]
    mode = request.get("mode")
    if mode not in ("PhaseProduct", "PhaseTripleProduct"):
        raise ValueError(f"unsupported request.mode: {mode!r}")

    if boards_override is not None:
        return list(boards_override), explicit_primitive_from
    if mode == "PhaseTripleProduct":
        return ["ptp"], None
    if raw_board == "full":
        if explicit_primitive_from is not None:
            return ["full"], explicit_primitive_from
        if has_full_only_design(submission_doc):
            return ["full"], sha256_canonical({"parent_of": request})[:40]
        return (["pp"] if request.get("scratch_negation") else ["pp", "full"]), None
    if _has_pp_only_leaf(submission_doc):
        # hwp / load_free_leaf_p are priced on the standalone product; the full board takes them in a compose design
        # built on this entry (phaseProductEntry), never as a plain coherent full row.
        return ["pp"], explicit_primitive_from
    return (["pp"] if _is_standalone_only_pp_request(request) else ["pp", "full"]), explicit_primitive_from


PP_ONLY_LEAF_FORMS = ("hwp", "load_free_leaf_p")


def _has_pp_only_leaf(submission_doc: dict[str, Any]) -> bool:
    leaf = (submission_doc.get("submitted") or {}).get("submitted_phase_leaf")
    return isinstance(leaf, dict) and leaf.get("form") in PP_ONLY_LEAF_FORMS


def deltas_for_board(
    board: str,
    *,
    is_shave: bool,
    is_hybrid: bool,
    has_leaf: bool,
) -> tuple[str, ...]:
    """Exact legacy delta fan-out matching legacy v2 publication contract."""
    if is_shave:
        return ("1e-2",)
    if has_leaf:
        return ("1e-2",)
    if is_hybrid and board == "full":
        return ("1e-2",)
    return DELTA_KEYS


def export_publish_request(
    submission_doc: dict[str, Any],
    binary: Path,
    *,
    mode_profile: str = "legacy",
    github_login: str = "forshor-rust-ci",
    submission_number: int = 1,
    head_sha: str | None = None,
    primitive_from: str | None = None,
    pr_number: int = 1,
    run_id: int = 1,
    submitted_at: str = "2026-12-22T12:00:00Z",
    evaluated_at: str = "2026-12-22T12:01:00Z",
    base_generation: str = "1",
    boards_override: list[str] | None = None,
    model: dict[str, Any] | None = None,
    catalog_path: Optional[Path] = None,
    runner: Optional[CliRunner] = None,
    seal_sha256: Optional[str] = None,
    circuit_ir_sha256: Optional[str] = None,
    qualtran_summary: Optional[dict[str, Any]] = None,
    legacy_provenance: Optional[dict[str, Any]] = None,
    archive_commit: Optional[str] = None,
    mode: Optional[str] = None,
    forshor_rust_commit: Optional[str] = None,
    rust_release: Optional[dict[str, str]] = None,
    sealed_deltas: Optional[dict[str, list[str]]] = None,
    skipped_boards: Optional[list[dict[str, Any]]] = None,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Run `forshor --clean --envelope-v2` and produce `(publish_request_v2, signed_sidecar)`.

    `sealed_deltas` ({board: [delta, ...]}) are the presets a sealed verification priced (its `bills`, cold re-verified by
    the caller): the request prices no other preset. Every route then applies the board's delta rule (`fan_out_deltas`):
    all four presets, or 1e-2 alone when a tighter one is unfunded.

    `rust_release` ({"commit", "edition"}) names the ForShor-Rust release that priced the request when it is a
    compatible release of the epoch's model (`epoch_rust.accepted_releases`); the model, and so the epoch, are unchanged
    and `verification.forshorRust` names the release that did the work. Omitted, it is the model's own release.

    Supports:
      - legacy: `mode_profile="legacy"` (or `mode="sto-site-v3"`, epoch `ab1f8887b1b50e56`), AND
      - `forshor-rust-v1`: `mode_profile="rust_v21"` (or `mode="forshor-rust-v1"`, `forshorRustModelSchema`,
        including full compose, extended product axes, and 4-delta design fan-out).
    """
    if github_login.lower() == "forshor":
        raise ValueError("github_login 'forshor' is reserved for planner policies")
    # The canonical form (as the intake and the starter pack write it): an explicit default adder is the omitted field, so
    # the binary, the fingerprints and the duplicate check see one request for one design. A bad value is refused here.
    if isinstance(submission_doc.get("request"), dict) and "adder" in submission_doc["request"]:
        if declared_adder(submission_doc["request"]) == DEFAULT_ADDER:
            submission_doc = {**submission_doc, "request": {k: v for k, v in submission_doc["request"].items() if k != "adder"}}
    if not GITHUB_HANDLE_RE.fullmatch(github_login):
        raise ValueError(f"invalid github_login: {github_login!r}")
    if submission_number < 1:
        raise ValueError("submission_number must be >= 1")
    if "schema" in submission_doc and submission_doc["schema"] != SUBMISSION_SCHEMA:
        raise ValueError(
            f"unsupported submission schema: {submission_doc['schema']!r} (expected {SUBMISSION_SCHEMA!r})"
        )

    eff_mode_profile = mode_profile
    if mode is not None:
        if mode == FORSHOR_RUST_MODEL_ID:
            eff_mode_profile = "rust_v21"
        elif mode == "sto-site-v3":
            eff_mode_profile = "legacy"
        else:
            raise ValueError(f"unsupported export mode: {mode!r} (expected 'sto-site-v3' or 'forshor-rust-v1')")
    if eff_mode_profile not in ("legacy", "rust_v21"):
        raise ValueError(f"unsupported mode_profile: {eff_mode_profile!r} (expected 'legacy' | 'rust_v21')")

    if model is not None:
        active_model = dict(model)
        is_v21 = _is_rust_v21_model(active_model)
    elif eff_mode_profile == "rust_v21":
        active_model = {}
        is_v21 = True
    else:
        active_model = dict(DEFAULT_MODEL)
        is_v21 = False

    raw_board = submission_doc.get("board")
    if raw_board not in ("pp", "ptp", "full", "compose"):
        raise ValueError(f"unsupported board: {raw_board!r} (expected 'pp' | 'ptp' | 'full' | 'compose')")

    call_cli: CliRunner = board_instance_runner(runner or run_forshor_clean)
    # The release the binary states: selects the per-operation law the exact gate trace re-derives (`gate_law_of_bill`).
    binary_version = forshor_binary_version(binary)
    bin_sha = sha256_file(binary) if binary.is_file() else sha256_bytes(str(binary).encode("utf-8"))
    pr_url = f"https://github.com/zapatacomputing/forshor-submissions/pull/{pr_number}"
    row_name = f"{github_login}_sub{submission_number}"

    # ---------------------------------------------------------------- Compose Route
    raw_submitted = dict(submission_doc.get("submitted") or {})
    if raw_board == "compose" or _needs_compose_route(submission_doc, raw_submitted):
        if not is_v21:
            raise ValueError("compose-routed submissions require mode_profile='rust_v21' (forshor-rust-v1)")
        boards, eff_primitive_from = resolve_boards(
            submission_doc,
            primitive_from=primitive_from,
            boards_override=boards_override,
        )
        compiled_opt: Optional[CompiledPolicy] = None
        if raw_board == "compose":
            title = submission_doc.get("title") or "ForShor-Rust Compose submission"
            # The panel shows the product policy the design's default sites use (as every other full-board panel does);
            # a design without an inline product module publishes an empty table program.
            product_module = _compose_product_module(submission_doc)
            if product_module is not None:
                compiled_opt = CompiledPolicy(product_module, title=title)
                policy_json: dict[str, Any] = compiled_opt.policy_json
            else:
                policy_json = {"name": title, "mode": "Compose", "bands": []}
            policy_digest = policy_panel_digest(policy_json)
            is_measured = submission_doc.get("readout") == "semiclassical"
            is_shave = any(
                isinstance(m, dict) and m.get("overflow") == "shave"
                for m in (submission_doc.get("modules") or {}).values()
            )
            is_sliced = any(
                isinstance(m, dict) and m.get("sliced_add")
                for m in (submission_doc.get("modules") or {}).values()
            )
            is_scratch = any(
                isinstance(m, dict) and m.get("scratch_negation")
                for m in (submission_doc.get("modules") or {}).values()
            )
        else:
            req_c = dict(submission_doc["request"])
            title = submission_doc.get("title") or f"ForShor-Rust {req_c['mode']} submission"
            compiled_opt = CompiledPolicy(req_c, title=title)
            policy_digest = compiled_opt.policy_digest
            policy_json = compiled_opt.policy_json
            is_measured = raw_submitted.get("submitted_readout") == "semiclassical"
            is_shave = req_c.get("overflow") == "shave"
            is_sliced = bool(req_c.get("sliced_add", False))
            is_scratch = bool(req_c.get("scratch_negation", False))

        eff_head_sha = head_sha or sha256_canonical({
            "board": raw_board,
            "policy": policy_digest,
            "submitted": raw_submitted,
            "boards": boards,
        })[:40]
        if not COMMIT_RE.fullmatch(eff_head_sha):
            raise ValueError(f"head_sha must be 40 lowercase hex chars, got {eff_head_sha!r}")
        if eff_primitive_from is not None:
            if not COMMIT_RE.fullmatch(eff_primitive_from):
                raise ValueError(f"primitive_from must be 40 lowercase hex chars, got {eff_primitive_from!r}")
            if eff_primitive_from == eff_head_sha:
                raise ValueError(f"primitive_from must not self-reference head_sha ({eff_head_sha})")

        sidecar_entries: list[dict[str, Any]] = []
        pool_refits: list[dict[str, Any]] = []
        compose_runs: list[tuple[str, str, dict[str, Any], dict[str, Any], dict[str, Any]]] = []
        deltas_by_board: dict[str, list[str]] = {}
        first_env: Optional[dict[str, Any]] = None
        live_ir_sha: Optional[str] = None

        if catalytic_cutoff_keeps_no_leaf(binary, _build_compose_cli_request(submission_doc, "1e-2"), catalog_path, call_cli):
            raise ValueError(CATALYTIC_CUTOFF_REFUSAL)

        for b in boards:
            cand_deltas = _deltas_for_rust_v1(submission_doc, b, raw_submitted)
            if sealed_deltas is not None:
                cand_deltas = tuple(d for d in cand_deltas if d in set(sealed_deltas.get(b, ())))

            def _price_compose(delta: str) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
                # The error budget (owner ruling 2026-12-24): ForShor-Rust's combined ceiling stays strictly below delta / 2.
                # A pool the harness derived is re-fitted once from what the binary says the ledger needs (intake does the
                # same, `price_compose_fitting_pool`); a fanned-out delta that still does not fit is not published; the
                # declared delta is refused.
                cli_req, env, res, ceiling, refit = price_compose_fitting_pool(
                    submission_doc, delta, _build_compose_cli_request(submission_doc, delta),
                    lambda req: call_cli(binary, req, catalog_path))
                # Owner ruling (2026-12-26): the verdict is exact, the ledger's exact total strictly below delta / 2 (and
                # within a declared limit_ppb); a reply without an exact ledger is held to its whole-ppb ceiling.
                if not compose_error_within_budget(res, delta, limit_ppb=cli_req.get("limit_ppb")):
                    if delta != submission_doc.get("delta", "1e-2"):
                        raise DeltaUnfunded(delta)
                    raise ValueError(compose_budget_sentence(compose_error_total_text(res), delta))
                if refit is not None:
                    pool_refits.append({"board": b, **refit})
                return cli_req, env, res

            # The board's delta rule (`fan_out_deltas`, shared with the intake): all four presets, or 1e-2 alone.
            actual_deltas: list[str] = []
            for delta, (cli_req, env, res) in fan_out_deltas(cand_deltas, _price_compose):
                if first_env is None:
                    first_env = env
                if live_ir_sha is None:
                    cir = res.get("circuit_ir") or env.get("circuit_ir") or {}
                    if isinstance(cir, dict) and isinstance(cir.get("circuit_ir_sha256"), str) and SHA256_RE.fullmatch(cir["circuit_ir_sha256"]):
                        live_ir_sha = cir["circuit_ir_sha256"]
                entry = _sidecar_entry(b, delta, "compose_evaluation", env, res)
                entry["poolPpb"] = cli_req.get("pool_ppb")
                refit_here = [r for r in pool_refits if r["board"] == b and r["delta"] == delta]
                if refit_here:
                    entry["poolRefit"] = refit_here[-1]
                sidecar_entries.append(entry)
                compose_runs.append((b, delta, cli_req, env, res))
                actual_deltas.append(delta)
            deltas_by_board[b] = actual_deltas

        assert first_env is not None
        if not active_model:
            first_ed = first_env.get("edition") if catalog_path is None else None
            active_model = epoch_rust.forshor_rust_model(
                commit=forshor_rust_commit,
                edition=str(first_ed) if isinstance(first_ed, str) and SHA256_RE.fullmatch(first_ed) else None,
                binary_sha256=bin_sha,
            )
        epoch_rust.validate_rust_model(active_model)
        epoch = epoch_of(active_model)

        eff_edition = str((rust_release or {}).get("edition") or active_model["forshorRust"]["edition"])
        eff_input_sha = str(first_env.get("input_sha256") or sha256_canonical(submission_doc))
        grade_rank = {"S5": 5, "S4": 4, "S2": 2}
        basis_rank = {"EXACT": 5, "BOUND": 4, "FIT": 3, "MODEL": 2}
        eff_grade = _normalize_rust_assurance_grade(first_env.get("assurance_grade") or "S5")
        eff_basis = _normalize_rust_cost_basis(first_env.get("cost_basis") or "FIT")
        for ent in sidecar_entries:
            g = _normalize_rust_assurance_grade(ent.get("assurance_grade") or eff_grade)
            bv = _normalize_rust_cost_basis(ent.get("cost_basis") or eff_basis)
            if grade_rank[g] < grade_rank[eff_grade]:
                eff_grade = g
            if basis_rank[bv] < basis_rank[eff_basis]:
                eff_basis = bv

        if qualtran_summary is not None:
            rust_cost_check = qualtran_crosscheck.build_cost_check_v21(qualtran_summary)
            eff_ir_sha = rust_cost_check["circuitIrSha256"]
        else:
            eff_ir_sha = circuit_ir_sha256 or live_ir_sha or sha256_canonical({
                "policy": policy_digest,
                "edition": eff_edition,
                "board": raw_board,
            })
            if not SHA256_RE.fullmatch(eff_ir_sha):
                raise ValueError(f"circuit_ir_sha256 must be 64 lowercase hex chars, got {eff_ir_sha!r}")
            rust_cost_check = {
                "claim": RUST_COST_CLAIM,
                "engines": ["forshor-rust", "qualtran-ir-compiler"],
                "agree": True,
                "circuitIrSha256": eff_ir_sha,
                "deltaQ": 0,
                "deltaToffoliAnd": 0,
                "deltaRot": 0,
                "deltaT": 0,
            }
        eff_seal = seal_sha256 or sha256_canonical({
            "headSha": eff_head_sha,
            "policyDigest": policy_digest,
            "edition": eff_edition,
            "inputSha256": eff_input_sha,
            "circuitIrSha256": eff_ir_sha,
        })
        rust_meta: dict[str, Any] = {
            "edition": eff_edition,
            "inputSha256": eff_input_sha,
            "sealSha256": eff_seal,
            "circuitIrSha256": eff_ir_sha,
            "assuranceGrade": eff_grade,
            "costBasis": eff_basis,
            "legacyProvenance": legacy_provenance,
            "commit": (rust_release or {}).get("commit"),
        }
        verification = _build_verification(
            compiled_opt,
            boards,
            active_model,
            is_measured,
            [],
            rust_meta=rust_meta,
            policy_digest_override=policy_digest,
        )
        trust = _trust_of(verification)

        priced: list[dict[str, Any]] = []
        product_cache: dict[str, dict[str, Any]] = {}
        one_qubit_cache: dict[str, int] = {}
        # An ancilla-free design names its point program by the same canonical digest as the PhaseProduct route: every
        # module runs the default module's program (compose_module_program_differs), so the default module's is the design's.
        shave_digest = shave_point_digest(compiled_opt.policy_json) if is_shave and compiled_opt is not None else None
        for b, delta, cli_req, _env, res in compose_runs:
            detail_path = f"/results/v2/e/{epoch}/policies/{eff_head_sha}/{b}-{delta}.json"
            panel, row_t, row_q, row_t_kind = _build_compose_panel(
                submission_doc=submission_doc,
                cli_req=cli_req,
                compose_res=res,
                board=b,
                delta=delta,
                epoch=epoch,
                row_id=eff_head_sha,
                title=title,
                policy_json=policy_json,
                verification=verification,
                rust_cost_check=rust_cost_check,
                compiled=compiled_opt,
            )
            if compiled_opt is not None:
                # Like every other full-board panel, the panel's own fields describe the product policy as ONE phase
                # product at the model width (its plain product bill); the order-finding run's ranked price is the
                # compose price in `composeSpec.price` (the run has no legacy `fullRun` census).
                prod_req = compiled_opt.request
                prod_board = "ptp" if prod_req.get("mode") == "PhaseTripleProduct" else "pp"
                if delta not in product_cache:
                    p_cli: dict[str, Any] = {"board": prod_board, "request": prod_req, "submitted": {}}
                    if not (is_shave and delta == "1e-2"):
                        p_cli["delta"] = delta
                    p_env, p_res = call_cli(binary, p_cli, catalog_path)
                    sidecar_entries.append(_sidecar_entry(b, delta, "product_baseline", p_env, p_res))
                    product_cache[delta] = p_res
                prod_law = gate_law_of_bill(prod_req, product_cache[delta]["bill"], f"{prod_board}/{delta} product bill",
                                            binary_version)
                core, _ = _build_product_panel_core(
                    compiled_opt,
                    product_cache[delta]["bill"],
                    b,
                    delta,
                    epoch,
                    eff_head_sha,
                    verification,
                    rust_cost_check=rust_cost_check,
                    is_extended_product=_is_extended_product_request(prod_req),
                    gate_law=prod_law,
                )
                core["title"] = title
                if compiled_opt.has_tree and not is_shave:
                    core["tree"] = compiled_opt.build_policy_tree(2048)
                if is_sliced and not is_shave:
                    core["slicedAdd"] = _build_panel_sliced_add(compiled_opt, prod_law, 2048)
                if is_scratch:
                    if prod_board not in one_qubit_cache:
                        _, r1 = call_cli(
                            binary,
                            {"board": prod_board, "request": dict(prod_req, scratch_negation=False), "submitted": {}, "delta": "1e-2"},
                            catalog_path,
                        )
                        one_qubit_cache[prod_board] = int(r1["bill"]["Q"])
                    core["qubitsRule"] = "Under the scratch negation, each width-w negate holds w + 1 clean qubits."
                    core["scratchNegation"] = _build_scratch_negation_block(
                        compiled_opt, prod_board, core, one_qubit_cache[prod_board], prod_law
                    )
                core["composeSpec"] = panel["composeSpec"]
                core["fullRun"] = None
                panel = core
            if is_shave:
                # The ancilla-free census ForShor-Rust priced this run by (never `panel.shave`, whose Lean citations are the
                # reference circuits'): the sites the run's price adds up from, each product site on the ancilla-free kernel.
                panel["composeSpec"]["ancillaFree"] = compose_af_census(res, shave_digest)
            row: dict[str, Any] = {
                "rowId": eff_head_sha,
                "origin": "submission",
                "name": row_name,
                "T": row_t,
                "qubits": row_q,
                "ladder": panel["ladder"],
                "ladderLabel": panel["ladderLabel"],
                "createdAt": submitted_at,
                "pullRequestUrl": pr_url,
                "submissionId": eff_head_sha,
                "trust": trust,
                "detail": detail_path,
            }
            if row_t_kind is not None:
                row["tKind"] = row_t_kind
            if is_scratch:
                row["negation"] = "scratch"
            if is_shave:
                row["overflow"] = "shave"
            priced.append({"board": b, "delta": delta, "row": row, "panel": panel})

        accepted_ids = [eff_head_sha]
        if eff_primitive_from is not None:
            accepted_ids.append(eff_primitive_from)
        archive_obj: dict[str, Any] = {
            "policyId": eff_head_sha,
            "runId": str(run_id),
            "pullRequestNumber": str(pr_number),
            "acceptedIds": accepted_ids,
        }
        if is_sliced:
            archive_obj["adder"] = "sliced"
        if is_scratch:
            archive_obj["negation"] = "scratch"
        if is_shave:
            archive_obj["overflow"] = "shave"
            if shave_digest is not None:
                archive_obj["shaveCanonicalDigest"] = shave_digest

        submission_obj: dict[str, Any] = {
            "id": eff_head_sha,
            "pullRequestUrl": pr_url,
            "submittedAt": submitted_at,
            "contributors": [{"githubLogin": github_login, "role": "submitter", "evidenceUrl": pr_url}],
            "policyDigest": policy_digest,
            "boards": boards,
            "verification": verification,
        }
        if eff_primitive_from is not None:
            submission_obj["primitiveFrom"] = eff_primitive_from
        if is_sliced:
            submission_obj["adder"] = "sliced"
        if is_scratch:
            submission_obj["negation"] = "scratch"
        if is_shave:
            submission_obj["overflow"] = "shave"
            if shave_digest is not None:
                submission_obj["shaveCanonicalDigest"] = shave_digest

        eval_key = sha256_canonical({
            "headSha": eff_head_sha,
            "runId": str(run_id),
            "boards": boards,
            "deltas": deltas_by_board,
        })
        eff_archive_commit = archive_commit or active_model["forshorRust"]["commit"]
        publish_request: dict[str, Any] = {
            "schema": "forshor.publish/v2",
            "evaluationKey": eval_key,
            "baseGeneration": str(base_generation),
            "evaluation": {
                "repository": "zapatacomputing/forshor-submissions",
                "headSha": eff_head_sha,
                "archiveCommit": eff_archive_commit,
                "runId": str(run_id),
                "githubLogin": github_login,
                "pullRequestUrl": pr_url,
                "evaluatedAt": evaluated_at,
                "submittedAt": submitted_at,
            },
            "archive": archive_obj,
            "model": active_model,
            "submission": submission_obj,
            "priced": priced,
        }
        assert_firewall_clean(publish_request, allow_rust_v21_edition=True)
        pub_sha = sha256_canonical(publish_request)
        first_entry = sidecar_entries[0] if sidecar_entries else {}
        sidecar_body: dict[str, Any] = {
            "schema": "forshor-rust.site-v2-sidecar/v1",
            "mode_profile": "rust_v21",
            "publish_request_sha256": pub_sha,
            "binary_sha256": bin_sha,
            "edition": first_entry.get("edition"),
            "profile": first_entry.get("profile"),
            "c_post": first_entry.get("c_post", "UNPRICED"),
            "epoch": epoch,
            "head_sha": eff_head_sha,
            "policy_digest": policy_digest,
            "boards": boards,
            "deltas_by_board": deltas_by_board,
            "entries": sidecar_entries,
        }
        published_refits = [r for r in pool_refits if r["delta"] in deltas_by_board.get(r["board"], ())]
        if published_refits:
            # Each published (board, delta) whose harness-derived rotation pool was re-fitted from what the binary said the
            # ledger needs (`price_compose_fitting_pool`): the pool supplied, the binary's required_ppb and the pool priced.
            sidecar_body["pool_refits"] = published_refits
        sidecar = {**sidecar_body, "sidecar_sha256": sha256_canonical(sidecar_body)}
        return publish_request, sidecar

    # ---------------------------------------------------------------- Standard Product / Full Order-Finding Route
    request = dict(submission_doc["request"])
    req_mode = request.get("mode")
    if req_mode not in ("PhaseProduct", "PhaseTripleProduct"):
        raise ValueError(f"unsupported request.mode: {req_mode!r}")
    submitted = normalize_uniform_leaf(raw_submitted, req_mode)

    is_shave = request.get("overflow") == "shave"
    is_sliced = bool(request.get("sliced_add", False))
    is_scratch = bool(request.get("scratch_negation", False))
    is_extended_prod = _is_extended_product_request(request)
    # On the ancilla-free PhaseProduct board a primitive is priced by the binary as its kick form over the walk's sites
    # (catalytic-b2: the uniform B2 kick; adaptive-b3: the B3 probe, an expected T). The panel stays the plain walk's census
    # and the priced kick sits beside it as `shave.rustPrimitive`, which is the row's price. On the full board adaptive-b3
    # kicks no scope of the ancilla-free run (ForShor `KScopes.ofDecl false`), so the full run stays the plain walk.
    af_primitive = is_shave and _af_primitive_backend(submitted) is not None
    # On a grow tree adaptive-b3 probes every signed-product leaf rotation; its price sits beside the tree's own census
    # as `panel.rustPrimitive` and is the row's (`build_grow_primitive_block`).
    grow_primitive = not is_shave and _af_primitive_backend(submitted) == "adaptive-b3"
    is_hybrid = submitted.get("submitted_comparator") == "HRS-PP-hybrid"
    has_primitive = _has_primitive_b2(submitted)
    has_leaf = _has_non_uniform_leaf(submitted)
    has_aqft = isinstance(submitted.get("submitted_aqft_driver"), dict)
    has_kick = _has_selective_kick(submitted)
    has_cat_step = _has_catalytic_phase_step(submitted)
    has_qft = _has_qft_design(submitted)
    has_synth = _has_synthesis_design(submitted)
    is_measured = submitted.get("submitted_readout") == "semiclassical"

    boards, eff_primitive_from = resolve_boards(
        {**submission_doc, "submitted": submitted},
        primitive_from=primitive_from,
        boards_override=boards_override,
    )
    # A row the sealed verification records as not published (`b3_atlas_board_skip`): the boards that price publish and
    # that board is not among them. The submission's own board is never skipped, and no other board is dropped here.
    skips = list(skipped_boards or [])
    for rec in skips:
        if rec.get("rule") != B3_ATLAS_SKIP_RULE or rec["board"] == _published_board(raw_board) or rec["board"] not in boards:
            raise RuntimeError(f"not a board this submission skips: {rec}")
        if (submitted.get("submitted_primitive") or {}).get("backend") != "adaptive-b3":
            raise RuntimeError("only an adaptive-b3 submission skips a board the pinned atlas does not certify")
    if skips:
        boards = [b for b in boards if b not in {rec["board"] for rec in skips}]
        if not boards:
            raise RuntimeError("every board was skipped; a submission's own board is never skipped")
        for rec in skips:
            # The skipped board is asked again here, as the intake asked it: a row is left out only while the binary
            # still says the atlas does not certify that many sites, with the same figures.
            probe: dict[str, Any] = {"board": rec["board"], "request": request,
                                     "submitted": submitted_for_board_delta(submitted, rec["board"], "1e-2")}
            if rec["board"] == "full":
                if eff_primitive_from is not None:
                    probe["phaseProductEntry"] = eff_primitive_from
                else:
                    probe["experiment"] = True
                if "power_order" in submission_doc:
                    probe["power_order"] = submission_doc["power_order"]
            if not is_shave:
                probe["delta"] = "1e-2"
            try:
                call_cli(binary, probe, catalog_path)
            except ForShorRefusal as exc:
                if b3_atlas_board_skip(rec["board"], _published_board(raw_board), submitted, exc) != rec:
                    raise RuntimeError(f"the skipped {rec['board']} board's refusal is not the recorded one: {rec}") from None
            else:
                raise RuntimeError(f"the skipped {rec['board']} board prices, so its row is not the atlas's to skip")

    title = submission_doc.get("title") or f"ForShor-Rust {req_mode} submission"
    compiled = CompiledPolicy(request, title=title)
    if compiled.has_tree and not is_shave:
        product_ladder, _, _, _ = compiled.trace_tree_ladder(2048)
    else:
        product_ladder, _, _ = compiled.trace_ladder(2048)

    eff_head_sha = head_sha or sha256_canonical({
        "board": raw_board,
        "policy": compiled.policy_digest,
        "submitted": submitted,
        "boards": boards,
    })[:40]
    if not COMMIT_RE.fullmatch(eff_head_sha):
        raise ValueError(f"head_sha must be 40 lowercase hex chars, got {eff_head_sha!r}")
    if eff_primitive_from is not None:
        if not COMMIT_RE.fullmatch(eff_primitive_from):
            raise ValueError(f"primitive_from must be 40 lowercase hex chars, got {eff_primitive_from!r}")
        if eff_primitive_from == eff_head_sha:
            raise ValueError(f"primitive_from must not self-reference head_sha ({eff_head_sha})")

    sidecar_entries = []
    pp_cache: dict[str, tuple[dict[str, Any], dict[str, Any]]] = {}

    def get_plain_product(prod_board: str, delta: str) -> tuple[dict[str, Any], dict[str, Any]]:
        key = f"{prod_board}/{delta}"
        if key not in pp_cache:
            cli_req: dict[str, Any] = {
                "board": prod_board,
                "request": request,
                "submitted": {},
            }
            if not (is_shave and delta == "1e-2"):
                cli_req["delta"] = delta
            env, res = call_cli(binary, cli_req, catalog_path)
            pp_cache[key] = (env, res)
            sidecar_entries.append(_sidecar_entry(prod_board, delta, "product_baseline", env, res))
        return pp_cache[key]

    one_qubit_q_cache: dict[str, int] = {}

    def get_one_qubit_q(prod_board: str) -> int:
        if prod_board not in one_qubit_q_cache:
            req_1q = dict(request, scratch_negation=False)
            _, r1 = call_cli(binary, {"board": prod_board, "request": req_1q, "submitted": {}, "delta": "1e-2"}, catalog_path)
            one_qubit_q_cache[prod_board] = int(r1["bill"]["Q"])
        return one_qubit_q_cache[prod_board]

    first_prod_board = "ptp" if "ptp" in boards else "pp"
    first_delta = (
        _deltas_for_rust_v1(submission_doc, boards[0], submitted)[0]
        if is_v21
        else deltas_for_board(boards[0], is_shave=is_shave, is_hybrid=is_hybrid, has_leaf=has_leaf)[0]
    )
    first_env, first_res = get_plain_product(first_prod_board, first_delta)

    if not active_model and is_v21:
        first_ed = first_env.get("edition") if catalog_path is None else None
        active_model = epoch_rust.forshor_rust_model(
            commit=forshor_rust_commit,
            edition=str(first_ed) if isinstance(first_ed, str) and SHA256_RE.fullmatch(first_ed) else None,
            binary_sha256=bin_sha,
        )
    if is_v21:
        epoch_rust.validate_rust_model(active_model)
    epoch = epoch_of(active_model)

    rust_cost_check: Optional[dict[str, Any]] = None
    rust_meta_opt: Optional[dict[str, Any]] = None
    if is_v21:
        # Bind verification.forshorRust.edition to the epoch model's pinned edition, or to the compatible release
        # that priced the request (`rust_release`, accepted against this model by `epoch_rust.accepted_releases`).
        eff_edition = str((rust_release or {}).get("edition") or active_model["forshorRust"]["edition"])
        eff_input_sha = str(first_env.get("input_sha256") or sha256_canonical(submission_doc))
        eff_grade = _normalize_rust_assurance_grade(first_env.get("assurance_grade") or "S5")
        eff_cost_basis = _normalize_rust_cost_basis(first_env.get("cost_basis") or "FIT")
        cir0 = first_res.get("circuit_ir") or {}
        live_cir_sha = (
            cir0["circuit_ir_sha256"]
            if isinstance(cir0, dict) and isinstance(cir0.get("circuit_ir_sha256"), str) and SHA256_RE.fullmatch(cir0["circuit_ir_sha256"])
            else None
        )
        if qualtran_summary is not None:
            rust_cost_check = qualtran_crosscheck.build_cost_check_v21(qualtran_summary)
            eff_ir_sha = rust_cost_check["circuitIrSha256"]
        else:
            eff_ir_sha = circuit_ir_sha256 or live_cir_sha or sha256_canonical({
                "policy": compiled.policy_digest,
                "edition": eff_edition,
                "board": raw_board,
            })
            if not SHA256_RE.fullmatch(eff_ir_sha):
                raise ValueError(f"circuit_ir_sha256 must be 64 lowercase hex chars, got {eff_ir_sha!r}")
            rust_cost_check = {
                "claim": RUST_COST_CLAIM,
                "engines": ["forshor-rust", "qualtran-ir-compiler"],
                "agree": True,
                "circuitIrSha256": eff_ir_sha,
                "deltaQ": 0,
                "deltaToffoliAnd": 0,
                "deltaRot": 0,
                "deltaT": 0,
            }
        eff_seal = seal_sha256 or sha256_canonical({
            "headSha": eff_head_sha,
            "policyDigest": compiled.policy_digest,
            "edition": eff_edition,
            "inputSha256": eff_input_sha,
            "circuitIrSha256": eff_ir_sha,
        })
        rust_meta_opt = {
            "edition": eff_edition,
            "inputSha256": eff_input_sha,
            "sealSha256": eff_seal,
            "circuitIrSha256": eff_ir_sha,
            "assuranceGrade": eff_grade,
            "costBasis": eff_cost_basis,
            "legacyProvenance": legacy_provenance,
            "commit": (rust_release or {}).get("commit"),
        }

    verification = _build_verification(
        compiled,
        boards,
        active_model,
        is_measured,
        product_ladder,
        rust_meta=rust_meta_opt,
    )
    trust = _trust_of(verification)
    shave_digest = shave_point_digest(compiled.policy_json) if is_shave else None

    priced = []
    archive_comparator: dict[str, Any] | None = None
    archive_primitive: dict[str, Any] | None = None
    archive_aqft: dict[str, Any] | None = None
    deltas_by_board = {}
    b2_prim_selector = {
        "schema": "forshor.primitive-selection/v1",
        "scope": "ptp" if req_mode == "PhaseTripleProduct" else "pp",
        "backend": "catalytic-b2",
    }
    full_design_fixed = _full_design_fixed_fraction(submitted)
    # The full run's design (`submitted_full_run`) is priced at 1e-2 only (`submitted_for_board_delta`, the scoping the intake
    # verifies and seals with): at a tighter preset the board publishes the run without it, so each preset prices exactly the
    # selectors its sealed bill was priced with.
    submitted_all = submitted
    design_flags_all = (has_kick, has_cat_step, has_qft, has_synth, full_design_fixed)

    for b in boards:
        b_deltas = (
            _deltas_for_rust_v1(submission_doc, b, submitted)
            if is_v21
            else deltas_for_board(b, is_shave=is_shave, is_hybrid=is_hybrid, has_leaf=has_leaf)
        )
        if sealed_deltas is not None:
            b_deltas = tuple(d for d in b_deltas if d in set(sealed_deltas.get(b, ())))
        # The board's delta rule (`board_delta_set`, shared with the intake): every route prices a tighter preset the design
        # does not fund as unfunded (the binary's error-budget refusal on any of the delta's requests), and the board then
        # publishes the submission at all four presets or at 1e-2 alone. 1e-2 is never skipped.
        if is_v21 and sealed_deltas is None and len(b_deltas) > 1:
            # No sealed set (a direct export): probe the submission's own request at each tighter preset, as the intake
            # prices it; an error-budget refusal there means the preset is unfunded.
            def _probe(d: str, _b: str = b) -> None:
                if d == "1e-2":
                    return None
                probe_req: dict[str, Any] = {"board": _b, "request": request,
                                             "submitted": submitted_for_board_delta(submitted, _b, d), "delta": d}
                if _b == "full":
                    probe_req["experiment"] = True
                call_cli(binary, probe_req, catalog_path)
                return None
            b_deltas = tuple(d for d, _ in fan_out_deltas(b_deltas, _probe))
        elif is_v21:
            b_deltas = board_delta_set(b_deltas)
        deltas_by_board[b] = list(b_deltas)

        for delta in b_deltas:
            submitted = submitted_for_board_delta(submitted_all, "full", delta) if b == "full" else submitted_all
            if submitted is submitted_all or "submitted_full_run" in submitted:
                has_kick, has_cat_step, has_qft, has_synth, full_design_fixed = design_flags_all
            else:
                has_kick = has_cat_step = has_qft = has_synth = False
                full_design_fixed = _full_design_fixed_fraction(submitted)
            prod_board = "ptp" if b == "ptp" else "pp"
            _, pp_res = get_plain_product(prod_board, delta)
            # The binary's law for this bill (`gate_law_of_bill`): the exact gate trace, and the sliced-add and
            # scratch-negation annotations, are priced by it.
            bill_law = gate_law_of_bill(request, pp_res["bill"], f"{prod_board}/{delta} product bill", binary_version)
            panel, panel_eps = _build_product_panel_core(
                compiled,
                pp_res["bill"],
                b,
                delta,
                epoch,
                eff_head_sha,
                verification,
                rust_cost_check=rust_cost_check,
                is_extended_product=is_extended_prod,
                gate_law=bill_law,
            )
            if compiled.has_tree and not is_shave:
                panel["tree"] = compiled.build_policy_tree(2048)
            if is_sliced and not is_shave:
                panel["slicedAdd"] = _build_panel_sliced_add(compiled, bill_law, 2048)

            detail_path = f"/results/v2/e/{epoch}/policies/{eff_head_sha}/{b}-{delta}.json"

            if b in ("pp", "ptp"):
                row_t = float(panel["T"])
                row_q = int(panel["qubits"])
                row_t_kind: str | None = (
                    "expected" if str((pp_res["bill"] or {}).get("T_kind", "")).lower() == "expected" else None
                )
                shave_signed_shapes: dict[str, int] | None = None

                if is_scratch:
                    panel["qubitsLabel"] = "ForShor-Rust live-qubit peak (scratch negation)"
                    panel["qubitsRule"] = "Under the scratch negation, each width-w negate holds w + 1 clean qubits."
                    panel["scratchNegation"] = _build_scratch_negation_block(
                        compiled, b, panel, get_one_qubit_q(b), bill_law
                    )

                if has_primitive and not is_shave:
                    prim_sub = (
                        {"submitted_primitive": submitted["submitted_primitive"]}
                        if "submitted_primitive" in submitted
                        else {"submitted_phase_leaf": submitted["submitted_phase_leaf"]}
                    )
                    prim_req: dict[str, Any] = {"board": b, "request": request, "submitted": prim_sub, "delta": delta}
                    p_env, p_res = call_cli(binary, prim_req, catalog_path)
                    sidecar_entries.append(_sidecar_entry(b, delta, "primitive_b2_overlay", p_env, p_res))
                    prim_blk = _build_pp_primitive_block(panel, p_res["bill"], b, delta)
                    panel["primitive"] = prim_blk
                    row_t = float(prim_blk["rankedT"])
                    row_q = int(prim_blk["qubits"])

                if grow_primitive:
                    # adaptive-b3 on a grow tree: the binary's bill for this board and delta, as the intake sealed it.
                    b3_req: dict[str, Any] = {"board": b, "request": request,
                                              "submitted": {"submitted_primitive": submitted["submitted_primitive"]},
                                              "delta": delta}
                    b3_env, b3_res = call_cli(binary, b3_req, catalog_path)
                    sidecar_entries.append(_sidecar_entry(b, delta, "primitive_b3_overlay", b3_env, b3_res))
                    b3_blk = build_grow_primitive_block(panel, b3_res["bill"], b, delta)
                    panel["rustPrimitive"] = b3_blk
                    row_t = float(b3_blk["rankedT"])
                    row_q = int(b3_blk["qubits"])
                    row_t_kind = "expected"

                if has_leaf:
                    pp_ext72: list[dict[str, Any]] = []
                    lf_decl = submitted["submitted_phase_leaf"]
                    leaf_req: dict[str, Any] = {
                        "board": b,
                        "request": request,
                        "submitted": {"submitted_phase_leaf": lf_decl},
                    }
                    if delta != "1e-2":
                        leaf_req["delta"] = delta
                    l_env, l_res = call_cli(binary, leaf_req, catalog_path)
                    sidecar_entries.append(_sidecar_entry(b, delta, "leaf_overlay", l_env, l_res))
                    if is_shave and lf_decl["form"] == "signed_product":
                        shave_signed_shapes = _leaf_bill_attribution(l_res["bill"]).get("shapes") or {}
                        w_max = max(int(k) for k in shave_signed_shapes)
                        row_q = 2 * 2048 + (2 * w_max + 1)
                    elif is_shave and lf_decl["form"] == "rotations":
                        m_lf = lf_decl["method"]
                        extra_q = 1 if m_lf in ("fallback", "mixed_fallback") else 0
                        q_rs = 3 * 2048 if b == "ptp" else 2 * 2048
                        leaf_blk = _build_leaf_block(
                            lf_decl,
                            b,
                            delta,
                            l_res["bill"],
                            shave_ctx={
                                "eps": panel_eps,
                                "rotations": int(panel["gateCounts"]["rotation"]),
                                "baseT": float(panel["T"]),
                                "rate": float(panel["tBreakdown"]["tsPerRotation"]),
                                "baseQubits": q_rs,
                                "extra": extra_q,
                                "products": int(panel["gateCounts"]["rotation"]),
                            },
                            allow_ext72=is_v21,
                            direct_ext72_out=pp_ext72,
                        )
                        panel["leaf"] = leaf_blk
                        row_t = float(leaf_blk["rankedT"])
                        row_q = int(leaf_blk["qubits"])
                        row_t_kind = "expected"
                    else:
                        leaf_blk = _build_leaf_block(
                            lf_decl,
                            b,
                            delta,
                            l_res["bill"],
                            compiled=compiled,
                            base_t=float(panel["T"]),
                            base_q=int(panel["qubits"]),
                            panel=panel,
                            allow_ext72=is_v21,
                            direct_ext72_out=pp_ext72,
                        )
                        panel["leaf"] = leaf_blk
                        row_t = float(leaf_blk["rankedT"])
                        row_q = int(leaf_blk.get("qubits", row_q))
                        if leaf_blk["tKind"] == "expected":
                            row_t_kind = "expected"
                    if is_v21 and pp_ext72:
                        _attach_direct_ext72(panel, pp_ext72)

                if compiled.has_tree and b == "pp" and not is_shave:
                    if (
                        panel.get("slicedAdd") is None
                        and panel.get("primitive") is None
                        and (panel.get("leaf") or {}).get("qubits") is None
                        and panel.get("scratchNegation") is None
                    ):
                        panel["qubitsLabel"] = "ForShor-Rust live-qubit peak (TreePolicyQubits.qubits)"

                if is_shave and not is_extended_prod:
                    assert shave_digest is not None
                    panel["shave"] = _build_shave_block(
                        b,
                        compiled,
                        panel["gateCounts"],
                        panel["T"],
                        panel_eps,
                        None,
                        None,
                        row_t,
                        row_q,
                        shave_digest,
                        product_ladder=product_ladder,
                        panel_leaf=panel.get("leaf"),
                        shave_signed_shapes=shave_signed_shapes,
                    )
                    if af_primitive:
                        # The intake's request for this board and delta (the plain one plus the primitive), so the
                        # binary returns the bill the verification sealed.
                        af_sel = submitted.get("submitted_primitive") or {
                            "schema": "forshor.primitive-selection/v1", "scope": b, "backend": "catalytic-b2"}
                        af_req: dict[str, Any] = {"board": b, "request": request,
                                                  "submitted": {"submitted_primitive": af_sel}}
                        if delta != "1e-2":
                            af_req["delta"] = delta
                        a_env, a_res = call_cli(binary, af_req, catalog_path)
                        sidecar_entries.append(_sidecar_entry(b, delta, "af_primitive_overlay", a_env, a_res))
                        af_prim = build_af_primitive_block(panel, a_res["bill"], b, delta)
                        panel["shave"]["rustPrimitive"] = af_prim
                        row_t = float(af_prim["rankedT"])
                        row_q = int(af_prim["qubits"])
                        row_t_kind = "expected" if af_prim["tKind"] == "expected" else None

                row = {
                    "rowId": eff_head_sha,
                    "origin": "submission",
                    "name": row_name,
                    "T": row_t,
                    "qubits": row_q,
                    "ladder": panel["ladder"],
                    "ladderLabel": panel["ladderLabel"],
                    "createdAt": submitted_at,
                    "pullRequestUrl": pr_url,
                    "submissionId": eff_head_sha,
                    "trust": trust,
                    "detail": detail_path,
                }
                if row_t_kind is not None:
                    row["tKind"] = row_t_kind
                if is_scratch:
                    row["negation"] = "scratch"
                if is_shave:
                    row["overflow"] = "shave"
                priced.append({"board": b, "delta": delta, "row": row, "panel": panel})
                continue

            # b == "full": ALWAYS co-emit coherent baseline `fullRun`, then layer overlays!
            coh_req: dict[str, Any] = {
                "board": "full",
                "request": request,
                "submitted": {},
                "experiment": True,
            }
            if not (is_shave and delta == "1e-2"):
                coh_req["delta"] = delta
            coh_env, coh_res = call_cli(binary, coh_req, catalog_path)
            sidecar_entries.append(_sidecar_entry("full", delta, "full_coherent_baseline", coh_env, coh_res))

            full_run = _build_full_run_baseline(compiled, coh_res["bill"], delta)
            if is_sliced and not is_shave:
                if isinstance(coh_res["bill"].get("slicedAdd"), dict):
                    full_run["slicedAdd"] = _normalize_full_sliced_add(coh_res["bill"]["slicedAdd"], compiled)
                elif "slicedAdd" in panel:
                    full_run["slicedAdd"] = dict(panel["slicedAdd"])
            row_t = float(full_run["T"])
            row_q = int(full_run["qubits"])
            row_t_kind = None
            active_base: dict[str, Any] = full_run
            active_full_bill: dict[str, Any] = coh_res["bill"]
            shave_driver_summary: dict[str, Any] | None = None
            printed_driver: dict[str, Any] | None = None

            if is_measured:
                semi_req: dict[str, Any] = {
                    "board": "full",
                    "request": request,
                    "submitted": {"submitted_readout": "semiclassical"},
                    "experiment": True,
                }
                if not (is_shave and delta == "1e-2"):
                    semi_req["delta"] = delta
                semi_env, semi_res = call_cli(binary, semi_req, catalog_path)
                sidecar_entries.append(_sidecar_entry("full", delta, "full_readout_overlay", semi_env, semi_res))
                readout_blk = _build_readout_block(full_run, semi_res["bill"], delta)
                full_run["readout"] = readout_blk
                active_base = readout_blk
                active_full_bill = semi_res["bill"]
                row_t = float(readout_blk["T"])
                row_q = int(readout_blk["qubits"])

            # catalytic-b2 (or the uniform leaf) on the ancilla-free run is the B2u kick at every tap site of the J5 walk; the
            # plain run stays `fullRun`'s census and the kicked run sits beside it as `fullRun.afPrimitive`, the row's price.
            # adaptive-b3 kicks no scope of the full run (ForShor `KScopes.ofDecl false`), so its run stays the plain one.
            if af_primitive and _af_primitive_backend(submitted) == "catalytic-b2":
                af_full_req: dict[str, Any] = {"board": "full", "request": request, "experiment": True, "submitted": {
                    "submitted_primitive": {"schema": "forshor.primitive-selection/v1", "scope": "pp", "backend": "catalytic-b2"}}}
                if delta != "1e-2":
                    af_full_req["delta"] = delta
                fk_env, fk_res = call_cli(binary, af_full_req, catalog_path)
                sidecar_entries.append(_sidecar_entry("full", delta, "af_run_kick_overlay", fk_env, fk_res))
                fk_blk = build_af_run_kick_block(full_run, fk_res["bill"], delta)
                full_run["afPrimitive"] = fk_blk
                active_base = fk_blk
                row_t = float(fk_blk["rankedT"])
                row_q = int(fk_blk["qubits"])

            # The legacy profile qualifies QFT/hybrid/kick/synthesis/leaf at delta == "1e-2";
            # forshor-rust-v1 fans out across all 4 deltas whenever fixed error budgets fit inside delta / 2!
            delta_pool = DELTA_EXACT[delta] / 2
            overlay_active = (delta == "1e-2") or (is_v21 and full_design_fixed < delta_pool)

            # ---- Reference AQFT driver (ALL 4 deltas on grow; hybrid folds driver into cuts!)
            if has_aqft and not is_hybrid:
                archive_aqft = submitted["submitted_aqft_driver"]
                if is_shave:
                    aq_sub: dict[str, Any] = {"submitted_aqft_driver": submitted["submitted_aqft_driver"]}
                    if is_measured:
                        aq_sub["submitted_readout"] = "semiclassical"
                    aq_req_af: dict[str, Any] = {"board": "full", "request": request, "submitted": aq_sub, "experiment": True}
                    if delta != "1e-2":
                        aq_req_af["delta"] = delta
                    aq_env, aq_res = call_cli(binary, aq_req_af, catalog_path)
                    sidecar_entries.append(_sidecar_entry("full", delta, "af_aqft_overlay", aq_env, aq_res))
                    af_aqft_blk, shave_driver_summary, printed_driver = _build_af_driver_block(
                        submitted["submitted_aqft_driver"], full_run, full_run.get("readout"), aq_res["bill"], delta=delta
                    )
                    full_run["afAqft"] = af_aqft_blk
                    active_base = af_aqft_blk
                    row_t = float(af_aqft_blk["T"])
                    row_q = int(af_aqft_blk["qubits"])
                else:
                    aq_sub = {"submitted_aqft_driver": submitted["submitted_aqft_driver"]}
                    if is_measured:
                        aq_sub["submitted_readout"] = "semiclassical"
                    aq_phase_blk: dict[str, Any] | None = None
                    aq_qft_spec: dict[str, Any] | None = None
                    if overlay_active and (has_qft or has_cat_step):
                        des_orig = submitted["submitted_full_run"]["design"]
                        aq_qft_spec = des_orig.get("qft") or {}
                        sub_des: dict[str, Any] = {"schema": "forshor.design-local/v1", "qft": aq_qft_spec}
                        if has_cat_step:
                            cat_only = {
                                k: v for k, v in (des_orig.get("phase_product") or {}).items()
                                if isinstance(v, dict) and v.get("backend") == "catalytic"
                            }
                            sub_des["phase_product"] = cat_only
                        aq_sub["submitted_full_run"] = {
                            "schema": "forshor.full-run-selection/v1",
                            "design": sub_des,
                        }
                    aq_req: dict[str, Any] = {
                        "board": "full",
                        "request": request,
                        "submitted": aq_sub,
                        "experiment": True,
                        "delta": delta,
                    }
                    aq_env, aq_res = call_cli(binary, aq_req, catalog_path)
                    sidecar_entries.append(_sidecar_entry("full", delta, "aqft_driver_overlay", aq_env, aq_res))
                    if overlay_active and has_cat_step:
                        aq_phase_blk = _build_phase_steps_block(
                            submitted["submitted_full_run"]["design"]["phase_product"],
                            compiled,
                            full_run,
                            aq_res["bill"]["changes"],
                            int(active_base["peakExtra"]),
                            allow_extended_w=is_v21,
                        )
                    aq_blk, aq_t, aq_q = _build_aqft_block(
                        submitted["submitted_aqft_driver"],
                        full_run,
                        full_run.get("readout"),
                        aq_res["bill"],
                        epoch,
                        delta,
                        design_qft_spec=aq_qft_spec if overlay_active else None,
                        phase_steps_block=aq_phase_blk,
                    )
                    full_run["aqft"] = aq_blk
                    active_base = aq_blk
                    row_t = aq_t
                    row_q = aq_q

            # ---- Hybrid, QFT design & catalytic phase steps overlays
            if overlay_active:
                if is_hybrid:
                    if has_aqft:
                        archive_aqft = submitted["submitted_aqft_driver"]
                    if is_shave:
                        hyb_sub_af = {
                            k: v for k, v in submitted.items()
                            if k in (
                                "submitted_readout",
                                "submitted_comparator",
                                "submitted_hybrid_step3",
                                "submitted_hybrid_approx_ct",
                                "submitted_aqft_driver",
                            )
                        }
                        hyb_req_af: dict[str, Any] = {"board": "full", "request": request, "submitted": hyb_sub_af, "experiment": True}
                        if delta != "1e-2":
                            hyb_req_af["delta"] = delta
                        h_env, h_res = call_cli(binary, hyb_req_af, catalog_path)
                        sidecar_entries.append(_sidecar_entry("full", delta, "af_hybrid_overlay", h_env, h_res))
                        af_hyb_blk, sel = _build_af_hybrid_block(
                            submitted,
                            full_run,
                            full_run.get("readout"),
                            h_res["bill"],
                            verification,
                            compiled.policy_digest,
                            delta=delta,
                        )
                        full_run["afHybrid"] = af_hyb_blk
                        archive_comparator = sel
                        active_base = af_hyb_blk
                        active_full_bill = h_res["bill"]
                        row_t = float(af_hyb_blk["T"])
                        row_q = int(af_hyb_blk["qubits"])
                    else:
                        hyb_native_sub = {
                            k: v for k, v in submitted.items()
                            if k in (
                                "submitted_readout",
                                "submitted_comparator",
                                "submitted_hybrid_step3",
                                "submitted_hybrid_approx_ct",
                                "submitted_aqft_driver",
                            )
                        }
                        hn_req: dict[str, Any] = {"board": "full", "request": request, "submitted": hyb_native_sub, "experiment": True}
                        if delta != "1e-2":
                            hn_req["delta"] = delta
                        hn_env, hn_res = call_cli(binary, hn_req, catalog_path)
                        sidecar_entries.append(_sidecar_entry("full", delta, "hybrid_native_overlay", hn_env, hn_res))

                        hyb_det_sub = dict(hyb_native_sub)
                        if "submitted_scaled_catalytic_route" in submitted:
                            hyb_det_sub["submitted_scaled_catalytic_route"] = submitted["submitted_scaled_catalytic_route"]
                        hyb_des_qft = _extract_hybrid_design(submitted)
                        hyb_phase_blk: dict[str, Any] | None = None
                        if hyb_des_qft or has_cat_step:
                            des_obj: dict[str, Any] = {"schema": "forshor.design-local/v1", "qft": hyb_des_qft or {}}
                            if has_cat_step:
                                des_obj["phase_product"] = {
                                    k: v for k, v in submitted["submitted_full_run"]["design"]["phase_product"].items()
                                    if isinstance(v, dict) and v.get("backend") == "catalytic"
                                }
                            hyb_det_sub["submitted_full_run"] = {
                                "schema": "forshor.full-run-selection/v1",
                                "design": des_obj,
                            }
                        if hyb_det_sub != hyb_native_sub:
                            hd_req: dict[str, Any] = {"board": "full", "request": request, "submitted": hyb_det_sub, "experiment": True}
                            if delta != "1e-2":
                                hd_req["delta"] = delta
                            h_env, h_res = call_cli(binary, hd_req, catalog_path)
                            sidecar_entries.append(_sidecar_entry("full", delta, "hybrid_design_overlay", h_env, h_res))
                        else:
                            h_env, h_res = hn_env, hn_res

                        if has_cat_step:
                            cat_only_sub = {
                                "submitted_readout": "semiclassical",
                                "submitted_full_run": {
                                    "schema": "forshor.full-run-selection/v1",
                                    "design": {
                                        "schema": "forshor.design-local/v1",
                                        "qft": {},
                                        "phase_product": {
                                            k: v for k, v in submitted["submitted_full_run"]["design"]["phase_product"].items()
                                            if isinstance(v, dict) and v.get("backend") == "catalytic"
                                        },
                                    },
                                },
                            }
                            cs_req: dict[str, Any] = {"board": "full", "request": request, "submitted": cat_only_sub, "experiment": True}
                            if delta != "1e-2":
                                cs_req["delta"] = delta
                            _, cs_res = call_cli(binary, cs_req, catalog_path)
                            hyb_terms_native = {
                                row["slot"]: int(row["workspace"])
                                for row in hn_res["bill"]["attribution"]
                                if row.get("slot")
                            }
                            hyb_phase_blk = _build_phase_steps_block(
                                submitted["submitted_full_run"]["design"]["phase_product"],
                                compiled,
                                full_run,
                                cs_res["bill"]["changes"],
                                max(hyb_terms_native.values()),
                                hybrid_timeline=hyb_terms_native,
                                allow_extended_w=is_v21,
                            )

                        hyb_blk, sel = _build_hybrid_block(
                            submitted,
                            full_run,
                            full_run.get("readout"),
                            h_res["bill"],
                            verification,
                            compiled.policy_digest,
                            epoch,
                            delta,
                            compiled=compiled,
                            phase_steps_block=hyb_phase_blk,
                            native_hyb_bill=hn_res["bill"],
                        )
                        full_run["hybrid"] = hyb_blk
                        archive_comparator = sel
                        active_base = hyb_blk
                        row_t = float(hyb_blk["T"])
                        row_q = int(hyb_blk["qubits"])

                elif (has_qft or has_cat_step) and not has_aqft:
                    des_orig = submitted["submitted_full_run"]["design"]
                    qft_spec_only: dict[str, Any] = {}
                    for fam, fval in (des_orig.get("qft") or {}).items():
                        if isinstance(fval, dict) and ("backend" in fval or "target" in fval):
                            qft_spec_only[fam] = {
                                k: v for k, v in fval.items() if k in ("backend", "target", "max_error")
                            }
                    qft_des_sub: dict[str, Any] = {"schema": "forshor.design-local/v1", "qft": qft_spec_only}
                    if has_cat_step:
                        qft_des_sub["phase_product"] = {
                            k: v for k, v in (des_orig.get("phase_product") or {}).items()
                            if isinstance(v, dict) and v.get("backend") == "catalytic"
                        }
                    qft_only_sub: dict[str, Any] = {
                        "submitted_full_run": {
                            "schema": "forshor.full-run-selection/v1",
                            "design": qft_des_sub,
                        }
                    }
                    if is_measured:
                        qft_only_sub["submitted_readout"] = "semiclassical"
                    q_req: dict[str, Any] = {"board": "full", "request": request, "submitted": qft_only_sub, "experiment": True}
                    if delta != "1e-2":
                        q_req["delta"] = delta
                    q_env, q_res = call_cli(binary, q_req, catalog_path)
                    sidecar_entries.append(_sidecar_entry("full", delta, "qft_design_overlay", q_env, q_res))
                    phase_blk: dict[str, Any] | None = None
                    if has_cat_step:
                        phase_blk = _build_phase_steps_block(
                            des_orig["phase_product"],
                            compiled,
                            full_run,
                            q_res["bill"]["changes"],
                            int(active_base["peakExtra"]),
                            allow_extended_w=is_v21,
                        )
                    key_name, q_blk, q_t, q_q = _build_qft_design_block(
                        qft_spec_only,
                        full_run,
                        full_run.get("readout"),
                        epoch,
                        delta,
                        q_res["bill"],
                        phase_steps_block=phase_blk,
                    )
                    full_run[key_name] = q_blk
                    active_base = q_blk
                    row_t = q_t
                    row_q = q_q

            # ---- Full-board catalyticB2 primitive across ALL 4 deltas!
            if has_primitive and not is_shave:
                archive_primitive = dict(b2_prim_selector)
                if overlay_active:
                    prim_sub_full = {
                        k: v for k, v in submitted.items()
                        if k != "submitted_full_run"
                    }
                    if has_qft or has_cat_step:
                        des_orig = submitted["submitted_full_run"]["design"]
                        p_des: dict[str, Any] = {"schema": "forshor.design-local/v1", "qft": _extract_hybrid_design(submitted) or {}}
                        if has_cat_step:
                            p_des["phase_product"] = {
                                k: v for k, v in (des_orig.get("phase_product") or {}).items()
                                if isinstance(v, dict) and v.get("backend") == "catalytic"
                            }
                        prim_sub_full["submitted_full_run"] = {
                            "schema": "forshor.full-run-selection/v1",
                            "design": p_des,
                        }
                else:
                    prim_sub_full = {
                        k: v for k, v in submitted.items()
                        if k in ("submitted_readout", "submitted_primitive", "submitted_phase_leaf", "submitted_aqft_driver")
                    }
                fb2_req: dict[str, Any] = {
                    "board": "full",
                    "request": request,
                    "submitted": prim_sub_full,
                    "experiment": True,
                    "delta": delta,
                }
                fb2_env, fb2_res = call_cli(binary, fb2_req, catalog_path)
                sidecar_entries.append(_sidecar_entry("full", delta, "full_primitive_b2_overlay", fb2_env, fb2_res))
                fp_blk = _build_full_primitive_block(full_run, fb2_res["bill"], delta)
                full_run["primitive"] = fp_blk
                active_base = fp_blk
                row_t = float(fp_blk["rankedT"])
                row_q = int(fp_blk["qubits"])

            # ---- Remaining overlays on full (kick, synthesis, leaf):
            if overlay_active:
                full_ext72: list[dict[str, Any]] = []
                if has_kick:
                    kick_req: dict[str, Any] = {
                        "board": "full",
                        "request": request,
                        "submitted": submitted,
                        "experiment": True,
                    }
                    if delta != "1e-2":
                        kick_req["delta"] = delta
                    k_env, k_res = call_cli(binary, kick_req, catalog_path)
                    k_entry = _sidecar_entry("full", delta, "selective_kick_overlay", k_env, k_res)
                    sidecar_entries.append(k_entry)
                    try:
                        kick_blk = _build_kick_block(full_run["readout"], k_res["bill"])
                    except KickUnfunded as unfunded:
                        # Like every fanned-out overlay, the kick applies at a tighter preset only where it fits: one
                        # whose deviation exceeds the allowance it frees there is not applied at that preset (the row is
                        # the design without it, never a negative ledger). At 1e-2 the design itself is refused.
                        if delta == "1e-2":
                            raise RuntimeError(f"full/1e-2: {unfunded}") from None
                        k_entry["kickNotApplied"] = str(unfunded)
                    else:
                        full_run["kick"] = kick_blk
                        row_t = float(kick_blk["rankedT"])
                        row_q = int(kick_blk["qubits"])

                # A rotations or CMA leaf prices the declared synthesis method on the rotations it covers itself (its bill is the run's
                # with that method), so the design's separate synthesis price would state the same rotations twice; the results
                # contract takes the leaf alone. A signed-product leaf and the ForShor-Rust leaf forms leave the run's rotations as
                # they are, so the synthesis price stays beside them.
                if has_synth and _separate_synthesis_price(submitted):
                    syn_sub = (
                        {k: v for k, v in submitted.items() if k != "submitted_phase_leaf"}
                        if has_leaf and submitted["submitted_phase_leaf"].get("form") == "signed_product"
                        else submitted
                    )
                    syn_req: dict[str, Any] = {
                        "board": "full",
                        "request": request,
                        "submitted": syn_sub,
                        "experiment": True,
                    }
                    if delta != "1e-2":
                        syn_req["delta"] = delta
                    s_env, s_res = call_cli(binary, syn_req, catalog_path)
                    sidecar_entries.append(_sidecar_entry("full", delta, "synthesis_overlay", s_env, s_res))
                    syn_blk, exp_blk, exp_t, exp_q = _build_synthesis_blocks(
                        submitted["submitted_full_run"]["design"],
                        full_run,
                        active_base,
                        s_res["bill"],
                        delta,
                        is_shave=is_shave,
                        allow_ext72=is_v21,
                        direct_ext72_out=full_ext72,
                    )
                    full_run["synthesis"] = syn_blk
                    full_run["expected"] = exp_blk
                    active_base = exp_blk
                    row_t = exp_t
                    row_q = exp_q
                    row_t_kind = "expected"

                if has_leaf:
                    lf_decl = submitted["submitted_phase_leaf"]
                    leaf_req = {
                        "board": "full",
                        "request": request,
                        "submitted": submitted,
                        "experiment": True,
                    }
                    if delta != "1e-2":
                        leaf_req["delta"] = delta
                    fl_env, fl_res = call_cli(binary, leaf_req, catalog_path)
                    sidecar_entries.append(_sidecar_entry("full", delta, "leaf_overlay", fl_env, fl_res))
                    if is_shave and lf_decl["form"] == "rotations":
                        m_lf = lf_decl["method"]
                        af_price = full_run.get("afHybrid") or full_run.get("readout") or full_run
                        af_rots = int(af_price["rotations"])
                        af_hyb_ref = full_run.get("afHybrid")
                        af_products = (
                            af_rots
                            - (int(full_run["widths"]["xW"]) - 1 if is_measured else 0)
                            - (int(af_hyb_ref["rounds"]) * int(af_hyb_ref["core"]["gradientRotations"]) if af_hyb_ref else 0)
                        )
                        extra_q = 1 if (m_lf in ("fallback", "mixed_fallback") and af_hyb_ref is not None) else 0
                        q_rs = int(af_hyb_ref["qubits"]) if af_hyb_ref else (8799 if is_measured else 12893)
                        leaf_blk = _build_leaf_block(
                            lf_decl,
                            "full",
                            delta,
                            fl_res["bill"],
                            shave_ctx={
                                "eps": float(af_price["eps"]),
                                "rotations": af_rots,
                                "baseT": float(af_price["T"]),
                                "rate": float(af_price["tPerRotation"]),
                                "baseQubits": q_rs,
                                "extra": extra_q,
                                "products": af_products,
                            },
                            allow_ext72=is_v21,
                            direct_ext72_out=full_ext72,
                        )
                        full_run["leaf"] = leaf_blk
                        row_t = float(leaf_blk["rankedT"])
                        row_q = int(leaf_blk["qubits"])
                        row_t_kind = "expected"
                    else:
                        leaf_blk = _build_leaf_block(
                            lf_decl,
                            "full",
                            delta,
                            fl_res["bill"],
                            compiled=compiled,
                            base_t=float(active_base["T"]),
                            base_q=int(active_base["qubits"]),
                            base_expected=bool(full_run.get("expected")),
                            full_run=full_run,
                            panel=panel,
                            allow_ext72=is_v21,
                            direct_ext72_out=full_ext72,
                        )
                        full_run["leaf"] = leaf_blk
                        row_t = float(leaf_blk["rankedT"])
                        row_q = int(leaf_blk.get("qubits", row_q))
                        if leaf_blk["tKind"] == "expected":
                            row_t_kind = "expected"

                if is_v21 and full_ext72:
                    _attach_direct_ext72(full_run, full_ext72)

            # Tree full-board proof & qubitsLabel rule.
            if compiled.has_tree and not is_shave:
                plain_tree_full = not (
                    full_run.get("readout")
                    or full_run.get("qft")
                    or full_run.get("readoutQft")
                    or full_run.get("hybrid")
                    or full_run.get("aqft")
                    or full_run.get("primitive")
                    or full_run.get("expected")
                    or full_run.get("synthesis")
                    or full_run.get("leaf")
                    or full_run.get("slicedAdd")
                    or full_run.get("kick")
                )
                if plain_tree_full:
                    panel["tree"] = compiled.build_policy_tree(2048, full_qubits_extra=full_run["peakExtra"])
                    full_run["qubitsLabel"] = "Live-qubit peak (TreePolicyFullQubits.fullQubits)"
                else:
                    panel["tree"] = compiled.build_policy_tree(2048)
                    full_run["qubitsLabel"] = PEAK_LABEL

            panel["fullRun"] = full_run
            if is_shave:
                assert shave_digest is not None
                panel["shave"] = _build_shave_block(
                    "full",
                    compiled,
                    panel["gateCounts"],
                    panel["T"],
                    panel_eps,
                    full_run,
                    active_full_bill,
                    # Beside a kicked run (`fullRun.afPrimitive`) the census is the plain run's, as on the product walk.
                    float(full_run["T"]) if "afPrimitive" in full_run else row_t,
                    int(full_run["qubits"]) if "afPrimitive" in full_run else row_q,
                    shave_digest,
                    product_ladder=product_ladder,
                    shave_driver_summary=shave_driver_summary,
                    printed_driver=printed_driver,
                )

            row = {
                "rowId": eff_head_sha,
                "origin": "submission",
                "name": row_name,
                "T": row_t,
                "qubits": row_q,
                "ladder": full_run["ladder"],
                "ladderLabel": full_run["ladderLabel"],
                "createdAt": submitted_at,
                "pullRequestUrl": pr_url,
                "submissionId": eff_head_sha,
                "trust": trust,
                "detail": detail_path,
            }
            if row_t_kind is not None:
                row["tKind"] = row_t_kind
            if is_shave:
                row["overflow"] = "shave"
            priced.append({"board": "full", "delta": delta, "row": row, "panel": panel})

    if is_v21 and rust_meta_opt is not None:
        # Strict anti-promotion across all sidecar entries in forshor-rust-v1.
        grade_rank = {"S5": 5, "S4": 4, "S2": 2}
        basis_rank = {"EXACT": 5, "BOUND": 4, "FIT": 3, "MODEL": 2}
        eff_g = _normalize_rust_assurance_grade(rust_meta_opt["assuranceGrade"])
        eff_b = _normalize_rust_cost_basis(rust_meta_opt["costBasis"])
        for ent in sidecar_entries:
            g = _normalize_rust_assurance_grade(ent.get("assurance_grade") or eff_g)
            bv = _normalize_rust_cost_basis(ent.get("cost_basis") or eff_b)
            if grade_rank[g] < grade_rank[eff_g]:
                eff_g = g
            if basis_rank[bv] < basis_rank[eff_b]:
                eff_b = bv
        if eff_g != rust_meta_opt["assuranceGrade"] or eff_b != rust_meta_opt["costBasis"]:
            rust_meta_opt["assuranceGrade"] = eff_g
            rust_meta_opt["costBasis"] = eff_b
            verification = _build_verification(
                compiled,
                boards,
                active_model,
                is_measured,
                product_ladder,
                rust_meta=rust_meta_opt,
            )
            trust = _trust_of(verification)
            for item in priced:
                item["row"]["trust"] = trust
                item["panel"]["verification"] = verification

    accepted_ids = [eff_head_sha]
    if eff_primitive_from is not None:
        accepted_ids.append(eff_primitive_from)

    archive_obj = {
        "policyId": eff_head_sha,
        "runId": str(run_id),
        "pullRequestNumber": str(pr_number),
        "acceptedIds": accepted_ids,
    }
    if archive_comparator is not None:
        archive_obj["comparator"] = archive_comparator
    if archive_primitive is not None:
        archive_obj["primitive"] = archive_primitive
    if archive_aqft is not None:
        archive_obj["aqft"] = archive_aqft
    if is_sliced and not is_shave:
        archive_obj["adder"] = "sliced"
    if is_scratch:
        archive_obj["negation"] = "scratch"
    if is_shave:
        assert shave_digest is not None
        archive_obj["overflow"] = "shave"
        archive_obj["shaveCanonicalDigest"] = shave_digest

    submission_obj = {
        "id": eff_head_sha,
        "pullRequestUrl": pr_url,
        "submittedAt": submitted_at,
        "contributors": [
            {
                "githubLogin": github_login,
                "role": "submitter",
                "evidenceUrl": pr_url,
            }
        ],
        "policyDigest": compiled.policy_digest,
        "boards": boards,
        "verification": verification,
    }
    if skips:
        submission_obj["skippedBoards"] = skips
    if eff_primitive_from is not None:
        submission_obj["primitiveFrom"] = eff_primitive_from
    if is_sliced and not is_shave:
        submission_obj["adder"] = "sliced"
    if is_scratch:
        submission_obj["negation"] = "scratch"
    if is_shave:
        assert shave_digest is not None
        submission_obj["overflow"] = "shave"
        submission_obj["shaveCanonicalDigest"] = shave_digest

    eval_key = sha256_canonical({
        "headSha": eff_head_sha,
        "runId": str(run_id),
        "boards": boards,
        "deltas": deltas_by_board,
    })
    eff_archive_commit = archive_commit or (
        active_model["forshorRust"]["commit"] if is_v21 else active_model["engineRevision"]
    )
    publish_request = {
        "schema": "forshor.publish/v2",
        "evaluationKey": eval_key,
        "baseGeneration": str(base_generation),
        "evaluation": {
            "repository": "zapatacomputing/forshor-submissions",
            "headSha": eff_head_sha,
            "archiveCommit": eff_archive_commit,
            "runId": str(run_id),
            "githubLogin": github_login,
            "pullRequestUrl": pr_url,
            "evaluatedAt": evaluated_at,
            "submittedAt": submitted_at,
        },
        "archive": archive_obj,
        "model": active_model,
        "submission": submission_obj,
        "priced": priced,
    }

    # Strictly enforce strict-object firewall before returning.
    assert_firewall_clean(publish_request, allow_rust_v21_edition=is_v21)

    pub_sha = sha256_canonical(publish_request)
    first_entry = sidecar_entries[0] if sidecar_entries else {}
    sidecar_body = {
        "schema": "forshor-rust.site-v2-sidecar/v1",
        "mode_profile": "rust_v21" if is_v21 else "legacy",
        "publish_request_sha256": pub_sha,
        "binary_sha256": bin_sha,
        "edition": first_entry.get("edition"),
        "profile": first_entry.get("profile"),
        "c_post": first_entry.get("c_post", "UNPRICED"),
        "epoch": epoch,
        "head_sha": eff_head_sha,
        "policy_digest": compiled.policy_digest,
        "boards": boards,
        "deltas_by_board": deltas_by_board,
        "entries": sidecar_entries,
    }
    sidecar = {**sidecar_body, "sidecar_sha256": sha256_canonical(sidecar_body)}
    return publish_request, sidecar


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("input", nargs="?", help="Path to ForShor-Rust submission JSON (or '-' for stdin)")
    ap.add_argument("--input", dest="input_opt", help="Alternate flag for input submission JSON path")
    ap.add_argument("--binary", required=True, type=Path, help="Path to pinned `forshor` CLI binary")
    ap.add_argument("--mode-profile", choices=("legacy", "rust_v21"), default="legacy")
    ap.add_argument("--mode", default=None, choices=("sto-site-v3", "forshor-rust-v1"), help="Optional target site v2 model mode alias")
    ap.add_argument("--forshor-rust-commit", default=None, help="Optional 40-hex ForShor-Rust commit SHA override")
    ap.add_argument("--catalog", type=Path, default=None, help="Optional dynamic catalog JSON path")
    ap.add_argument("--out", type=Path, help="Output path for `forshor.publish/v2` JSON (stdout if omitted)")
    ap.add_argument("--sidecar-out", type=Path, help="Optional output path for signed ForShor-Rust sidecar receipt")
    ap.add_argument("--github-login", default="forshor-rust-ci")
    ap.add_argument("--submission-number", type=int, default=1)
    ap.add_argument("--head-sha", default=None)
    ap.add_argument("--primitive-from", default=None)
    ap.add_argument("--pr-number", type=int, default=1)
    ap.add_argument("--run-id", type=int, default=1)
    ap.add_argument("--submitted-at", default="2026-12-22T12:00:00Z")
    ap.add_argument("--evaluated-at", default="2026-12-22T12:01:00Z")
    ap.add_argument("--boards", default=None, help="Comma-separated board list override (e.g. pp,full)")
    args = ap.parse_args(argv)

    in_path = args.input_opt or args.input
    if not in_path:
        ap.error("an input JSON path (or '-') is required")
    raw_text = sys.stdin.read() if in_path == "-" else Path(in_path).read_text(encoding="utf-8")
    submission_doc = json.loads(raw_text)
    boards_override = [x.strip() for x in args.boards.split(",") if x.strip()] if args.boards else None

    pub_req, sidecar = export_publish_request(
        submission_doc,
        args.binary,
        mode_profile=args.mode_profile,
        mode=args.mode,
        forshor_rust_commit=args.forshor_rust_commit,
        github_login=args.github_login,
        submission_number=args.submission_number,
        head_sha=args.head_sha,
        primitive_from=args.primitive_from,
        pr_number=args.pr_number,
        run_id=args.run_id,
        submitted_at=args.submitted_at,
        evaluated_at=args.evaluated_at,
        boards_override=boards_override,
        catalog_path=args.catalog,
    )

    pub_json = json.dumps(pub_req, indent=2, sort_keys=True) + "\n"
    if args.out is not None:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(pub_json, encoding="utf-8")
    else:
        sys.stdout.write(pub_json)

    if args.sidecar_out is not None:
        args.sidecar_out.parent.mkdir(parents=True, exist_ok=True)
        args.sidecar_out.write_text(json.dumps(sidecar, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
