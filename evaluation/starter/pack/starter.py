#!/usr/bin/env python3
"""ForShor quantum circuit optimization: minimize Q x T for one order-finding run in the multiplicative group of integers modulo N, or for a standalone PhaseProduct or PhaseTripleProduct.

Primary path (native `Submission/policy.json` + https://github.com/zapatacomputing/ForShor-Rust):

    python starter.py emit INPUT.json [--out Submission/policy.json] [--from-table] [--board pp|ptp|full]
        Validate and canonicalize a native `Submission/policy.json` fail-closed (UTF-8, <= 2 MiB, zero unknown keys,
        zero duplicate keys at any depth, zero floating-point literals, zero reserved serde private tokens). With
        `--from-table`, convert a legacy table policy JSON into canonical `Submission/policy.json`.

    python starter.py price SUBMISSION.json [--binary PATH] [--delta 1e-2] [--no-full] [--json OUT.json]
        Evaluate and price a native `Submission/policy.json` (or legacy table policy JSON) using a SHA-256-verified
        `forshor` binary from https://github.com/zapatacomputing/ForShor-Rust (via `--binary`, `FORSHOR_RUST_BIN`,
        or auto-fetched from `forshor-rust.pin.json`). Pass `--legacy-compat` to run the vendored Epoch
        `ab1f8887b1b50e56` Python/Qualtran engine when present.

    python starter.py verify SUBMISSION.json [--binary PATH] [--seal OUT.fs5 | --receipt IN.fs5] [--json OUT.json]
        Validate `Submission/policy.json`, verify the `forshor` binary SHA-256, run the Verus/S5 Rust verifier,
        and prove deterministic cold replay via `forshor --seal` and `forshor --verify`.

    python starter.py examples [--check] [--binary PATH] [--legacy-compat]
        Run every shipped example; `--check` compares against pinned outputs.

Legacy transition compatibility (Epoch `ab1f8887b1b50e56` / `--legacy-compat` only):

    python starter.py template POLICY.json [--legacy-lean] [--out Policy.lean] [--forshor FORSHOR_DIR | --lib ForShor]
        Write a legacy `TableGeneration/Submission/Policy.lean` file from a table policy JSON.
    python starter.py forshor-doc policy.json [--delta 0.01] [--source Policy.lean] [--json OUT.json]
        Price a legacy Lean ForShor printed policy document using the vendored Epoch `ab1f8887b1b50e56` rules.
    python starter.py lean-input POLICY.json [--out policy.lean-input.json]
        Write the legacy Lean policy-check input JSON (widths dropped).
"""
from __future__ import annotations

import argparse
from fractions import Fraction
import hashlib
import json
import math
import os
import platform
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

HERE = Path(__file__).resolve().parent
ENGINE = Path(os.environ.get("FORSHOR_STARTER_ENGINE", HERE / "engine")).resolve()
PIN_FILE = HERE / "forshor-rust.pin.json"
EXAMPLES = HERE / "examples"

N = 2048
DEFAULT_DELTA = 0.01
DEFAULT_DELTA_STR = "1e-2"
MAX_SUBMISSION_BYTES = 2 * 1024 * 1024  # 2 MiB
MAX_POLICY_BANDS = 4096  # Native ForShor-Rust band cap (1..4096)
MIN_ARITY = 2
MAX_ARITY = 64  # Native ForShor-Rust Toom-Cook arity cap across both bands and trees (2..64)
MAX_COMBINED_BAND_OPS = 262_144
MAX_SHIFT = 4096
MAX_POINT_CHARS = 310
MAX_POINT_BITS = 1024
_I128_MIN = -(1 << 127)
_I128_MAX = (1 << 127) - 1
_BILLION = 1_000_000_000
_PINNED_MODULUS_2048_DEC = str(int(
    "9d07bee21f9556cc2f65685c896c833c653dd8ac68daaab5853b54bf62e92cfb"
    "22f65a2a989b5427d7af795a40cba79e4539567cc010e3505e0b0c8ebbc967ea"
    "e5e507739c1b22467f8525138aa97cd11273714b1bcd311a4df3c63d6eb0e5f7"
    "f775d2541d70f52c55beda6d11057c8d75116b5ad29503b9270e159039430dff"
    "546cf9f6fa33e4698b4b7ef9313cdfec29caae7a8d165eb03bdda329ea985a9c"
    "47ca4b8eb03e7b7c3d68799ec6f98f7651f8d501c9327208e95229cd0863604a"
    "4ce866c4d447fb9b5f3beb5bea23c781e37b48c27b2db088106d178b65c5be69"
    "ead57085a37e0d4c6dc89279211de5b98ee2c9eee8a09a82c74e6093c9a2f51b", 16
))
_PINNED_BASE_2048_DEC = str(int(
    "448cafb4216627dd0f8d0faefa43d318a85e1a2fd5cde418b2052b0e0f640387"
    "0ca485430b71dfdf6d661b2c1e4ae7ae1c22139122ef21610462725b06858fe0"
    "3450b6b7a8f84bb7a635a281be99bc18ce175155466575453d546bb4b854a038"
    "a082e11930103f444de39aa635af8fb82eed13834c291a64502e603c6ad64ac9"
    "6f35e7f2ef8cc738bcba4e131b17ccaa083de33288625bb3e08b21476dea2002"
    "6dcdda79134194545a522203d4b13ee097c8d50f95af5769ac3067d8fecb8b43"
    "04860ffbc8984fd34eb15893f2b187ce7a7e245b574a0d010e36128421f12d80"
    "2b63f5f10144ac9506b13f3ae520bbcf4b2b564137a2636079ba188077494d7c", 16
))
SCHEMA = "forshor-starter.price/1"
RUST_PRICE_SCHEMA = "forshor-starter.rust-price/1"
RUST_VERIFY_SCHEMA = "forshor-starter.rust-verify/1"
SUBMISSION_SCHEMA = "forshor-rust.submission/v1"
STARTER_PIN_SCHEMA = "forshor-rust.starter-pin/v1"
FORSHOR_RUST_REPO = "https://github.com/zapatacomputing/ForShor-Rust"

HEX64_RE = re.compile(r"^[0-9a-f]{64}$")
HEX40_RE = re.compile(r"^[0-9a-f]{40}$")
PP_ENTRY_MISSING_REFUSAL = (
    'phase_product_entry_missing: a board "compose" submission is an order-finding design and must name the PhaseProduct board entry it builds on; add "phaseProductEntry": "<40 lowercase hex>", the submission id (pull request head commit) of an entry published on the PhaseProduct (pp) board, any participant\'s entry, your own included'
)
MAX_ERROR_RE = re.compile(r"^([1-9][0-9]*)e-([1-9][0-9]*)$")
RATIONAL_RE = re.compile(r"^([1-9][0-9]*)/([1-9][0-9]*)$")
MODULE_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,48}$")
POS_DEC_RE = re.compile(r"^[1-9][0-9]{0,1233}$")
DELTA_PRESETS = ("1e-2", "3e-4", "1e-4", "1e-6")

#: The site's intake (`site_engine/intake.py`): keys a submitter might use to declare widths. The
#: PP and PTP boards derive exact widths themselves and ignore these; never a rejection. Kept identical (tested).
WIDTH_KEYS = ("declared_ladder", "ladder", "width_ladder", "widths", "child_width", "child_widths", "exact_ladder",
              "scan_ladder", "ladder_2048", "width_rule")
IGNORED_WIDTHS_NOTICE = ("This policy declares a width ladder or widths ({keys}). The board ignores them: it derives the "
                         "exact widths itself (the least width at which every reachable register value and child operand "
                         "fits, floor limbs) and prices at those.")
QUBITS_LABEL = "live-qubit peak (exact widths)"
BOARD_SNAPSHOT = EXAMPLES / "board_snapshot.json"

TRUST = ("T counted in Python (Qualtran), not proved in Lean; Q is the live-qubit peak, a formula over the policy's widths, not a Lean-proved "
         "count for your own policy. Lean certifies a policy's tables, thresholds and widths: through the policy check for PhaseProduct, "
         "and through ForShor's PhaseTripleProduct checks for PhaseTripleProduct; for the full run through ForShor's own check. "
         "The full-run census comes from ForShor's IR, matched to the compiled circuit at sampled widths, not proved at n = 2048.")

RUST_TRUST = ("Checked by the SHA-256-verified ForShor-Rust binary (https://github.com/zapatacomputing/ForShor-Rust): "
              "Verus proves 16 Layer-1 crates (634 checks, 147/147 mutants). "
              "Charon and Aeneas extract 6 Layer-1 crates to Lean 4 (standard axioms only, 0 sorry). "
              "Charon and Aeneas do not extract Layer-2 or Layer-3 lowering and pricing to Lean 4. "
              "Qualtran CompiledCircuitIrBloq checks summary CircuitIr records at delta = 0. "
              "Cost basis follows T_kind / cost_basis (EXACT, BOUND, FIT, or MODEL/expected). "
              "Local estimates are not hosted board verdicts or ranks.")

# Strict fail-closed allowlists matching ForShor-Rust crates/forshor-cli/src/{main,methods,compose/*}.rs
# and crates/product/forshor_product/src/wire.rs, plus wrapper metadata stripped before invoking `forshor --clean`.
ALLOWED_BOARDS = frozenset({"pp", "ptp", "full", "compose"})
WRAPPER_ONLY_KEYS = frozenset({"schema", "title", "legacyCompat"})
ALLOWED_LEGACY_COMPAT_KEYS = frozenset({"sourceFormat", "leanSha256", "namespace"})
TOP_KEYS_PRODUCT = frozenset({"schema", "title", "legacyCompat", "board", "request", "submitted", "delta"})
TOP_KEYS_FULL = TOP_KEYS_PRODUCT | frozenset({
    "phaseProductEntry", "experiment", "power_order",
    "multiplier", "mlowgate", "parity_iqft", "iqft", "transforms",
    "sizes", "provider", "disabled_providers", "preparations",
    "pool_ppb", "shares_ppb", "limit_ppb",
})
TOP_KEYS_COMPOSE = frozenset({
    "schema", "title", "legacyCompat", "delta", "phaseProductEntry", "experiment",
    "board", "contract_version", "modules", "use", "readout", "power_order",
    "iqft", "parity_iqft", "synthesis", "pool_ppb", "shares_ppb", "limit_ppb",
    "sizes", "plan_sha256", "comparator", "multiplier", "mlowgate",
    "transforms", "fourier", "preparations", "primitive", "leaf",
    "provider", "disabled_providers",
})
COMPOSE_CONTRACT_REQUIRED_KEYS = frozenset({
    "comparator", "multiplier", "mlowgate", "preparations", "transforms",
    "fourier", "primitive", "leaf", "provider", "disabled_providers",
})
REQUEST_KEYS = frozenset({
    "mode", "bands", "tree", "forest", "trees",
    "exact_widths", "scratch_negation", "sliced_add", "adder", "overflow",
    "slice_policy", "phase_product", "child",
    "controlled", "control", "masked", "widths", "operand_widths",
    "tap_merge", "u4_merge", "cnot_taps", "cnot_mode", "external_borrow", "kick_form",
    "pp_modmul_score", "ptp_squarer_a2z",
})
MODULE_OVERLAY_KEYS = frozenset({"leaf_method", "max_error", "max_leaf_bits", "rest"})
BAND_KEYS = frozenset({"threshold", "k", "points", "ops", "inv_cert"})
INV_CERT_KEYS = frozenset({"inv_t_flat", "scale_d"})
SLICE_POLICY_KEYS = frozenset({
    "name", "mode", "bands", "tree", "exact_widths", "scratch_negation", "sliced_add", "overflow",
})
OP_ARITY = {0: 3, 1: 3, 2: 2, 3: 5, 4: 2}
SUBMITTED_KEYS_PRODUCT = frozenset({"submitted_readout", "submitted_primitive", "submitted_phase_leaf"})
SUBMITTED_KEYS_FULL = frozenset({
    "submitted_readout",
    "submitted_primitive",
    "submitted_phase_leaf",
    "submitted_full_run",
    "submitted_comparator",
    "submitted_hybrid_step3",
    "submitted_hybrid_approx_ct",
    "submitted_scaled_catalytic_route",
    "submitted_aqft_driver",
})
SYNTHESIS_METHODS = frozenset({"ross_selinger", "fallback", "mixed_fallback", "direct"})
QFT_FAMILIES = frozenset({"data", "work", "scratch", "comparator", "exponent"})
PHASE_STEPS = frozenset({"step1", "step2", "step4", "step5"})
HYBRID_CUT_SLOTS = frozenset({"t1", "t2", "t5", "wide", "carry", "accum", "low"})
HYBRID_COMPARATOR_SLOTS = frozenset({"wide", "carry", "accum", "low"})
AQFT_ROLES = frozenset({"work", "dataCarry", "scratch"})
COMPOSE_BODY_SITES = ("step1", "step5", "step2", "step4", "data", "work", "scratch")
KNOWN_PROVIDERS = frozenset({"baseline_phase_arith", "ext_phase_arith"})
MULTIPLIER_TAG_TO_TOPO: Dict[str, str] = {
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
HRS_SCALED_ROUTES = frozenset({
    "A", "inPlaceMultiply", "B-Y", "leafY", "B-ext", "extendedHalf", "B-pp", "partialProductKicks",
})
MLOWGATE_SCHEMA = "forshor.mlowgate/v1"
MLOWGATE_RECORD_TEXT = (
    "rec[i] = outcome (0 or 1) of the i-th measureReset node executed (absolute slot, "
    "oldest first, 0-based); each measureReset appends one slot"
)
MLOWGATE_FF_RULE_TEXT = (
    "ffPhase(q, j) applies Phase(q, theta) with theta = -(sum_{i=0}^{j-1} rec[i] / 2^(j-i)) "
    "in units of pi (a dyadic rational; a missing slot counts as 0)"
)
_MLOWGATE_ENVELOPE_KEYS = frozenset({
    "schema", "bit_order", "angle_unit", "record", "ff_angle_rule", "num_measurements", "circuit", "meta",
})
_MLOWGATE_MAX_SAFE_INT = (1 << 63) - 1
_MLOWGATE_MAX_DEPTH = 256


class StarterError(ValueError):
    pass


# adaptive_b3 is a ForShor-Rust primitive selector, never a leaf: the binary's leaf menus refuse it on every board, and
# neither product board prices the primitive. The intake (`intake_rust.ADAPTIVE_B3_LEAF_REFUSAL`) refuses it with this sentence.
ADAPTIVE_B3_LEAF_REFUSAL = (
    'adaptive_b3_not_a_leaf: adaptive_b3 is not a leaf; ForShor-Rust offers adaptive-b3 only as a primitive selector (backend "adaptive-b3"), '
    "and the PhaseProduct and PhaseTripleProduct boards do not price it; remove the adaptive_b3 leaf and choose a leaf the board offers: "
    "rotations, uniform, hwp or load_free_leaf_p on any board, signed_product or cma off the PhaseTripleProduct board"
)

# The quotient_stream multiplier topology and its quotient-* profiles are offered only with a ForShor-Rust release that
# prices them by the verified lowering (`epoch_rust.QUOTIENT_STREAM_PRICED_EDITIONS`, v1.0.2 on); with the pack's pin
# naming any other release they are refused with the intake's sentence (`intake_rust.QUOTIENT_STREAM_REFUSAL`).
QUOTIENT_STREAM_PRICED_EDITIONS = frozenset({
    "38cd635fed632ee2b06bbac18c4614a8ef08c1d5afa417dfa8ad37f0fe4badb6",  # v1.0.2
    "ae9352af4a3f44fdaa09196c050ee58f6959900b7811289ccc439b5bfdeb8b47",  # v1.0.3
    "c9ee8884b7d2015154e1a3326a8228b1ecd14d3bc4ea603b4e95fbe41263a282",  # v1.1.0 (8cefe57; descends from v1.0.3 9ea23dc)
})


def _quotient_stream_priced() -> bool:
    try:
        return _load_pin().get("edition") in QUOTIENT_STREAM_PRICED_EDITIONS
    except StarterError:
        return False


QUOTIENT_STREAM_REFUSAL = (
    'quotient_stream_unavailable: the quotient_stream multiplier topology and its quotient-* profiles are not offered by the ForShor-Rust '
    'release this check runs, which does not price them by their verified lowering (v1.0.2 and later do); '
    'use the reference multiplier (omit "multiplier" or set it to "reference")'
)

# The split_step_compare multiplier topology and its split-* profiles are priced outside ForShor-Rust's refinement check,
# so they are not offered on any board (RULE-283). The intake (`intake_rust.SPLIT_STEP_COMPARE_REFUSAL`) refuses them
# with this sentence.
SPLIT_STEP_COMPARE_REFUSAL = (
    "split_step_compare_not_offered: the split_step_compare multiplier topology and its split-* profiles are not offered on any board "
    "until ForShor-Rust prices them through its refinement check; "
    'use the reference multiplier (omit "multiplier" or set it to "reference")'
)

# The adaptive-b3 primitive is priced only inside an order-finding design; the product boards refuse it
# (`intake_rust.ADAPTIVE_B3_PRIMITIVE_REFUSAL`).
ADAPTIVE_B3_PRIMITIVE_REFUSAL = (
    'adaptive_b3_order_finding_only: the adaptive-b3 primitive is priced only inside an order-finding design (board "full" '
    'or "compose"), and the PhaseProduct and PhaseTripleProduct boards do not price it; on board "pp" or "ptp" remove '
    'submitted_primitive or choose backend "catalytic-b2"'
)

# A design whose every catalytic step's max_leaf_bits keeps no PhaseProduct leaf (`intake_rust.CATALYTIC_CUTOFF_REFUSAL`).
CATALYTIC_CUTOFF_REFUSAL = (
    'catalytic_cutoff_keeps_no_leaf: a catalytic step keeps only the PhaseProduct leaves whose bit width lx + lz is at '
    "most its max_leaf_bits, and at the board's sizes no catalytic step of this design keeps a leaf; raise max_leaf_bits "
    'on a step to at least the bit width lx + lz of its narrowest leaf, or omit max_leaf_bits'
)

# Every module of a compose design runs its default module's PhaseProduct program (`intake_rust.COMPOSE_MODULE_PROGRAM_REFUSAL`).
COMPOSE_MODULE_PROGRAM_REFUSAL = (
    'compose_module_program_differs: every module of a compose design runs the PhaseProduct program of its default '
    'module, the PhaseProduct-board entry it names (the same mode, bands, overflow, exact_widths and other product '
    'options); a module may differ only in its tree, sliced_add, scratch_negation, adder and its leaf options '
    "(leaf_method, max_error, max_leaf_bits, rest); give every module the default module's program"
)
COMPOSE_KERNEL_KEYS = frozenset({"tree", "sliced_add", "scratch_negation", "adder", "leaf_method", "max_error", "max_leaf_bits",
                                 "rest"})
# The adder circuit of every Toom addition (`export_site_v2.ADDER_CHOICES`): "cuccaro" (the default) or "gidney".
ADDER_CHOICES = ("cuccaro", "gidney")
DEFAULT_ADDER = "cuccaro"
ADDER_REFUSAL_CODE = "adder_not_offered"


def adder_refusal(value: Any, where: str = "request.adder") -> str:
    """`export_site_v2.adder_refusal`, word for word."""
    return (f"{ADDER_REFUSAL_CODE}: {where} must be \"cuccaro\" (the default: Cuccaro et al. 2004, 2e-3 Toffoli and 1 "
            f"clean ancilla per e-bit addition) or \"gidney\" (Gidney 2018, e-1 ANDs and e-1 clean ancillas held during the "
            f"addition); got {value!r}")


# `intake_rust.SHAVE_ADDER_REFUSAL`, word for word.
SHAVE_ADDER_REFUSAL = (
    "shave_options: cannot combine shave and adder \"gidney\": the ancilla-free product (overflow \"shave\") adds with its own "
    "Toffoli-level Cuccaro halves and a borrowed carry, and Gidney's adder holds e-1 clean ancillas that an ancilla-free "
    "construction does not have; remove adder or set it to \"cuccaro\", or set overflow to \"grow\""
)
# Merged controlled taps are not offered (`intake_rust.TAP_MERGE_REFUSAL`).
# An ancilla-free design priced through the composed wire format publishes the ancilla-free census ForShor-Rust prices it
# by (`composeSpec.ancillaFree`, one site per ledger part), for the options measured to price every product site by the
# ancilla-free kernel (RULE-282); every other option beside overflow "shave" there is refused with this sentence.
COMPOSE_ANCILLA_FREE_REFUSAL = (
    "compose_ancilla_free_not_offered: an ancilla-free design (overflow \"shave\") priced through the composed wire format "
    "(board \"compose\", or a board \"full\" design with compose-only options) runs every module at overflow \"shave\" with the "
    "reference or quotient_stream multiplier, no leaf or a rotation-method leaf, and catalysis or selective kicks only on the "
    "Fourier drivers and the uncontrolled steps step2 and step4; it may not use a per-node overflow list, another leaf or module "
    "leaf options (leaf_method, max_error, max_leaf_bits, rest), a primitive, a per-step tree or other module product options, "
    "another multiplier or a quotient-* multiplier profile, kicks or catalysis on step1 or step5, the HRS comparator, mlowgate, "
    "iqft, provider, disabled_providers or preparations; drop the option, or set overflow to \"grow\""
)
# The composed wire keys an ancilla-free design may carry (`compose_ancilla_free_refused`); its module keys and transforms.
_AF_COMPOSE_KEYS = frozenset({
    "schema", "title", "legacyCompat", "delta", "phaseProductEntry", "experiment", "board", "contract_version", "modules",
    "use", "readout", "power_order", "synthesis", "pool_ppb", "shares_ppb", "limit_ppb", "sizes", "plan_sha256", "fourier",
    "transforms", "leaf", "multiplier",
})
_AF_MODULE_KEYS = frozenset({"mode", "bands", "exact_widths", "overflow", "scratch_negation", "sliced_add"})
_AF_TRANSFORM_KEYS = frozenset({"modulus", "selective_kick", "catalytic"})
_AF_UNCONTROLLED_STEPS = frozenset({"step2", "step4"})
# The multipliers an ancilla-free composed design may name, by topology alone (no profile): the reference multiplier and
# quotient_stream, whose Steps 3/4 the W1 census prices on the same ancilla-free product sites (RULE-282).
_AF_MULTIPLIERS = frozenset({"reference", "quotient_stream", "quotientStream"})
TAP_MERGE_REFUSAL = (
    'tap_merge_not_offered: merged controlled taps (tap_merge or u4_merge set to true) are not offered on any board; the '
    'published ancilla-free construction has one controlled tap per site (tapMerging false); remove tap_merge and u4_merge '
    'or set them to false'
)


def widths_refusal(where: str, widths: List[int], mode: str) -> str:
    """`widths_not_board` (`intake_rust.widths_refusal`): the product boards score n = 2048-bit operands."""
    board = [2048] * (3 if mode == "PhaseTripleProduct" else 2)
    return ("widths_not_board: the PhaseProduct and PhaseTripleProduct boards score operands of n = 2048 bits each "
            "([2048, 2048] for PhaseProduct, [2048, 2048, 2048] for PhaseTripleProduct); this design sets " + where + " to "
            + json.dumps(widths, separators=(", ", ": ")) + ": remove it or set it to exactly " + json.dumps(board, separators=(", ", ": ")))


# -------------------------------------------------------------------------------------- lazy legacy engine
_LEGACY_LOADED = False
_LEGACY: Dict[str, Any] = {}


def _ensure_legacy_engine() -> Dict[str, Any]:
    global _LEGACY_LOADED, QUBITS_LABEL
    if _LEGACY_LOADED:
        return _LEGACY
    if not ENGINE.is_dir():
        raise StarterError(
            "the legacy Python/Qualtran engine is not bundled in this ForShor-Rust starter pack; "
            "run without --legacy-compat using a ForShor-Rust binary (--binary / FORSHOR_RUST_BIN), "
            "or rebuild with `build_starter_pack.py --legacy-engine` for historical Epoch ab1f8887b1b50e56 replay"
        )
    if str(ENGINE) not in sys.path:
        sys.path.insert(0, str(ENGINE))
    harness_dir = str(HERE / "harness")
    if harness_dir not in sys.path:
        sys.path.insert(0, harness_dir)
    if str(HERE) not in sys.path:
        sys.path.append(str(HERE))
    try:
        import site_engine  # noqa: F401
        from site_engine import SITE_MODEL_VERSION
        from site_engine import crosscheck as xc
        from site_engine import frontier as fr
        from site_engine import library as lib
        from tcost import score as ts
        from tcost import tables as tt
        from policy_options import check_coherent_export, check_table_options
    except Exception as e:  # noqa: BLE001
        raise StarterError(f"cannot load legacy Python engine from {ENGINE}: {e}") from None
    QUBITS_LABEL = fr.QUBITS_LABEL_PEAK
    _LEGACY.update(
        site_engine=site_engine,
        SITE_MODEL_VERSION=SITE_MODEL_VERSION,
        xc=xc,
        fr=fr,
        lib=lib,
        ts=ts,
        tt=tt,
        check_coherent_export=check_coherent_export,
        check_table_options=check_table_options,
    )
    _LEGACY_LOADED = True
    return _LEGACY


def _check_table_options_standalone(document: Any) -> None:
    """Use pack/harness/policy_options.py directly (zero legacy engine dependency)."""
    harness_dir = str(HERE / "harness")
    if harness_dir not in sys.path:
        sys.path.insert(0, harness_dir)
    from policy_options import check_table_options
    check_table_options(document)


# ---------------------------------------------------------------------------- ForShor-Rust strict JSON I/O
def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _strict_pairs_hook(pairs: List[Tuple[str, Any]]) -> Dict[str, Any]:
    out: Dict[str, Any] = {}
    for k, v in pairs:
        if k == "$serde_json::private::Number" or k.startswith("$serde_json::private::"):
            raise StarterError(f"E:parse-private-token: reserved serde private token key rejected: {k!r}")
        if k in out:
            raise StarterError(f"E:parse-duplicate-key: duplicate JSON object key rejected: {k!r}")
        out[k] = v
    return out


def _reject_float(token: str) -> Any:
    raise StarterError(
        f"E:parse-float: floating-point literal {token!r} is forbidden in Submission/policy.json; "
        'encode error budgets and tolerances as canonical decimal strings (e.g. "1e-2", "25e-5")'
    )


def _reject_constant(token: str) -> Any:
    raise StarterError(f"E:parse-constant: non-standard JSON literal {token!r} is forbidden")


def parse_strict_submission_bytes(raw: bytes, label: str = "input") -> Any:
    """Fail-closed Layer-0 parser mirroring ForShor-Rust `forshor-schema::ingress`:
    <= 2 MiB, strict UTF-8, zero duplicate keys at any depth, zero floats, zero reserved serde internal tokens."""
    if len(raw) > MAX_SUBMISSION_BYTES:
        raise StarterError(
            f"E:parse-oversized: {label} is {len(raw):,} bytes, exceeding the {MAX_SUBMISSION_BYTES:,}-byte (2 MiB) limit"
        )
    if not raw.strip():
        raise StarterError(f"E:parse-empty: {label} is empty")
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        raise StarterError(f"{label}: file must be UTF-8") from None
    try:
        return json.loads(
            text,
            object_pairs_hook=_strict_pairs_hook,
            parse_float=_reject_float,
            parse_constant=_reject_constant,
        )
    except StarterError:
        raise
    except json.JSONDecodeError as e:
        raise StarterError(f"{label}: not valid JSON: {e.msg} (line {e.lineno})") from None


def read_strict_submission_file(path: Path) -> Tuple[bytes, Any]:
    p = Path(path)
    if p.is_symlink():
        raise StarterError(f"{p}: submission file must be a regular file, not a symbolic link")
    if not p.is_file():
        raise StarterError(f"cannot read {p}: not a regular file")
    try:
        raw = p.read_bytes()
    except OSError as e:
        raise StarterError(f"cannot read {p}: {e.strerror}") from None
    return raw, parse_strict_submission_bytes(raw, str(p))


def _is_strict_int(v: Any) -> bool:
    return type(v) is int


def _check_keys(obj: Any, allowed: frozenset, where: str) -> Dict[str, Any]:
    if not isinstance(obj, dict):
        raise StarterError(f"{where}: expected a JSON object")
    unknown = sorted(k for k in obj if k not in allowed)
    if unknown:
        raise StarterError(
            f"E:parse-unknown-field: {where} has unknown field(s) {', '.join(repr(k) for k in unknown)}; "
            f"accepted: [{', '.join(sorted(allowed))}]"
        )
    return obj


def _check_canonical_max_error(value: Any, where: str) -> str:
    if not isinstance(value, str):
        raise StarterError(f"{where}: max_error must be a canonical decimal string (e.g. \"25e-5\"), never a float")
    if len(value) > 80:
        raise StarterError(f"{where}: max_error {value!r} exceeds 80-character limit")
    m = MAX_ERROR_RE.fullmatch(value)
    if not m:
        raise StarterError(f"{where}: max_error {value!r} must match <units>e-<scale> with positive integers")
    coeff, scale_s = m.group(1), m.group(2)
    if len(coeff) > 128 or len(scale_s) > 128:
        raise StarterError(f"{where}: max_error {value!r} exceeds 128-digit limit")
    scale = int(scale_s)
    if not (1 <= scale <= 60):
        raise StarterError(
            f"{where}: noncanonical or out-of-range max_error {value!r} "
            "(no trailing zeros on mantissa, 0 < units < 10^scale, scale <= 60)"
        )
    units = int(coeff)
    if coeff.endswith("0") or units >= 10 ** scale:
        raise StarterError(
            f"{where}: noncanonical or out-of-range max_error {value!r} "
            "(no trailing zeros on mantissa, 0 < units < 10^scale, scale <= 60)"
        )
    return value


def _check_delta_str(value: Any, where: str) -> str:
    if not isinstance(value, str):
        raise StarterError(f"{where}: delta must be a string (e.g. \"1e-2\"), never a float")
    if not value or len(value) > 80 or any(ch.isspace() for ch in value):
        raise StarterError(
            f"{where}: invalid delta {value!r} (expected non-empty string with len <= 80 and no whitespace)"
        )
    if value in DELTA_PRESETS:
        return value
    m = RATIONAL_RE.fullmatch(value)
    if m:
        num_s, den_s = m.group(1), m.group(2)
        if len(num_s) <= 128 and len(den_s) <= 128 and int(num_s) < int(den_s):
            return value
    m2 = MAX_ERROR_RE.fullmatch(value)
    if m2:
        coeff, scale_s = m2.group(1), m2.group(2)
        if len(coeff) <= 128 and len(scale_s) <= 128:
            scale = int(scale_s)
            if 1 <= scale <= 60 and int(coeff) < 10 ** scale:
                return value
    raise StarterError(
        f"{where}: unsupported delta {value!r}; use one of {', '.join(DELTA_PRESETS)}, '<units>e-<scale>' (scale <= 60), or a rational \"p/q\" (len <= 80)"
    )


def _delta_to_fraction(val: str) -> Fraction:
    m = RATIONAL_RE.fullmatch(val)
    if m:
        return Fraction(int(m.group(1)), int(m.group(2)))
    m2 = MAX_ERROR_RE.fullmatch(val)
    if m2:
        return Fraction(int(m2.group(1)), 10 ** int(m2.group(2)))
    raise StarterError(f"unsupported delta {val!r}")


def _check_declared_delta(value: Any, where: str) -> str:
    """A submission's declared `delta`: one of the boards' presets (the hosted intake's rule: the boards show exactly these). An
    exact spelling of a preset's value is that preset; any other value is refused (`--delta` still prices any value locally)."""
    value = _check_delta_str(value, where)
    if value in DELTA_PRESETS:
        return value
    exact = _delta_to_fraction(value)
    for preset in DELTA_PRESETS:
        if _delta_to_fraction(preset) == exact:
            return preset
    raise StarterError(
        f"delta_not_preset: {where} {value!r} is not one of the boards' error budgets; declare one of "
        f"{', '.join(DELTA_PRESETS)} (or omit it for 1e-2). Every design is priced and published at those presets only"
    )


def _delta_to_pool_ppb(delta: str) -> int:
    ppb = int(_delta_to_fraction(delta) * Fraction(_BILLION, 2))
    if not (1 <= ppb < _BILLION):
        raise StarterError(f"delta {delta!r} maps to out-of-range pool_ppb {ppb}")
    return ppb


def _parse_positive_int_like(val: Any, where: str) -> int:
    if _is_strict_int(val):
        if val <= 0 or len(str(val)) > 1234:
            raise StarterError(f"{where}: expected positive integer")
        return val
    if isinstance(val, str) and POS_DEC_RE.fullmatch(val):
        return int(val)
    raise StarterError(f"{where}: expected positive integer or canonical decimal string")


def _validate_tree(tree: Any, bands: List[Dict[str, Any]], mode: str, where: str) -> List[int]:
    if not isinstance(tree, list) or not tree:
        raise StarterError(f"{where}: tree must be a non-empty preorder integer list")
    if len(tree) > 1_000_000:
        raise StarterError(f"{where}: tree exceeds 1,000,000 tokens")
    for idx, x in enumerate(tree):
        if not _is_strict_int(x) or x < 0:
            raise StarterError(f"{where}[{idx}]: expected a non-negative integer")

    pos = 0
    pending = 1
    n = len(tree)
    while pos < n and pending > 0:
        tag = tree[pos]
        if tag in (0, 1):
            pos += 1
            pending -= 1
        elif tag == 2:
            if pos + 2 >= n:
                raise StarterError(f"{where}: malformed tree node at offset {pos}")
            band_idx, arity = tree[pos + 1], tree[pos + 2]
            if band_idx >= len(bands):
                raise StarterError(f"{where}: node references band {band_idx}, but only {len(bands)} band(s) exist")
            k = bands[band_idx]["k"]
            want_arity = (2 * k - 1) if mode == "PhaseProduct" else (3 * k - 2)
            if arity != want_arity:
                raise StarterError(f"{where}: node for band {band_idx} (k={k}) has arity {arity}, expected {want_arity}")
            pos += 3
            pending = pending - 1 + arity
        else:
            raise StarterError(f"{where}: malformed tree node at offset {pos}")

    if pending > 0:
        raise StarterError(f"{where}: truncated preorder tree")
    if pos != n:
        raise StarterError(f"{where}: trailing elements after root tree at offset {pos}")
    return list(tree)


def _validate_tree_collection(val: Any, bands: List[Dict[str, Any]], mode: str, where: str) -> Any:
    if isinstance(val, list):
        if not (1 <= len(val) <= 64):
            raise StarterError(f"{where}: expected 1 to 64 trees")
        return [_validate_tree(item, bands, mode, f"{where}[{i}]") for i, item in enumerate(val)]
    if isinstance(val, dict):
        if not (1 <= len(val) <= 64):
            raise StarterError(f"{where}: expected 1 to 64 named trees")
        out: Dict[str, Any] = {}
        for k, item in val.items():
            if not isinstance(k, str) or not k.strip():
                raise StarterError(f"{where}: tree keys must be non-empty strings")
            out[k] = _validate_tree(item, bands, mode, f"{where}.{k}")
        return out
    raise StarterError(f"{where}: expected list or object of trees")


def _validate_inv_cert(cert: Any, dim: int, where: str) -> Dict[str, Any]:
    obj = _check_keys(cert, INV_CERT_KEYS, where)
    missing = sorted(INV_CERT_KEYS - set(obj.keys()))
    if missing:
        raise StarterError(f"{where}: inv_cert missing required key(s): {missing}")
    scale_d = obj["scale_d"]
    if not _is_strict_int(scale_d) or scale_d == 0 or not (_I128_MIN <= scale_d <= _I128_MAX):
        raise StarterError(f"{where}.scale_d: inv_cert requires non-zero i128 integer scale_d")
    flat = obj["inv_t_flat"]
    expected_len = dim * dim
    if not isinstance(flat, list) or len(flat) != expected_len:
        raise StarterError(f"{where}.inv_t_flat: inv_cert expects {expected_len} entries ({dim}x{dim})")
    for i, entry in enumerate(flat):
        if not _is_strict_int(entry) or not (_I128_MIN <= entry <= _I128_MAX):
            raise StarterError(f"{where}.inv_t_flat[{i}]: inv_cert entry must be an i128 integer")
    return {"inv_t_flat": list(flat), "scale_d": scale_d}


def _validate_band(band: Any, mode: str, prev_threshold: Optional[int], idx: int, *, where_prefix: str = "request.bands", allow_high_k: bool = True) -> int:
    _ = allow_high_k  # Native ForShor-Rust supports 2 <= k <= 64 across both bands and trees.
    where = f"{where_prefix}[{idx}]"
    b = _check_keys(band, BAND_KEYS, where)
    for req in ("threshold", "k", "points", "ops"):
        if req not in b:
            raise StarterError(f"{where}: missing required key {req!r}")
    thr, k = b["threshold"], b["k"]
    if not _is_strict_int(thr) or thr < 0:
        raise StarterError(f"{where}.threshold: expected a non-negative integer")
    if prev_threshold is not None and not (thr < prev_threshold):
        raise StarterError(f"{where}.threshold: thresholds must strictly decrease ({thr} is not < {prev_threshold})")
    if not _is_strict_int(k) or not (MIN_ARITY <= k <= MAX_ARITY):
        raise StarterError(f"{where}.k: expected integer k in [{MIN_ARITY}, {MAX_ARITY}], got {k!r}")
    pts = b["points"]
    want_pts = (2 * k - 1) if mode == "PhaseProduct" else (3 * k - 2)
    if not isinstance(pts, list) or len(pts) != want_pts:
        raise StarterError(f"{where}.points: expected list of {want_pts} points for {mode} k={k}")
    seen_pts = set()
    for p_idx, p in enumerate(pts):
        if not isinstance(p, list) or len(p) != 2 or type(p[0]) is not bool or not _is_strict_int(p[1]):
            raise StarterError(f"{where}.points[{p_idx}]: expected [is_reciprocal: bool, value: int]")
        if p[1].bit_length() > MAX_POINT_BITS or len(str(p[1])) > MAX_POINT_CHARS:
            raise StarterError(
                f"{where}.points[{p_idx}]: evaluation point exceeds {MAX_POINT_BITS}-bit / {MAX_POINT_CHARS}-char limit"
            )
        key = (p[0] and abs(p[1]) != 1, p[1])
        if key in seen_pts:
            raise StarterError(f"{where}.points[{p_idx}]: duplicate evaluation point {p!r}")
        seen_pts.add(key)
    ops = b["ops"]
    if not isinstance(ops, list) or not (1 <= len(ops) <= 65536):
        raise StarterError(f"{where}.ops: expected 1 to 65536 operations")
    pp_count = 0
    for o_idx, op in enumerate(ops):
        if not isinstance(op, list) or not op:
            raise StarterError(f"{where}.ops[{o_idx}]: malformed operation {op!r}")
        for x in op:
            if not _is_strict_int(x) or x < 0:
                raise StarterError(f"{where}.ops[{o_idx}]: operation entries must be non-negative integers")
        code = op[0]
        if code not in OP_ARITY or len(op) != OP_ARITY[code]:
            raise StarterError(f"{where}.ops[{o_idx}]: unknown opcode or wrong arity in {op!r}")
        if code in (0, 1, 2, 4):
            if op[1] >= k:
                raise StarterError(f"{where}.ops[{o_idx}]: register {op[1]} out of range 0..{k - 1}")
            if code in (0, 1) and not (0 <= op[2] <= MAX_SHIFT):
                raise StarterError(f"{where}.ops[{o_idx}]: shift {op[2]} out of range 0..{MAX_SHIFT}")
            if code == 4:
                pp_count += 1
        elif code == 3:
            dst, src, neg, shift = op[1], op[2], op[3], op[4]
            if dst >= k or src >= k or dst == src:
                raise StarterError(f"{where}.ops[{o_idx}]: invalid addScaled registers dst={dst}, src={src} for k={k}")
            if neg not in (0, 1):
                raise StarterError(f"{where}.ops[{o_idx}]: addScaled neg flag must be 0 or 1")
            if not (0 <= shift <= MAX_SHIFT):
                raise StarterError(f"{where}.ops[{o_idx}]: addScaled shift {shift} out of range 0..{MAX_SHIFT}")
    if pp_count != want_pts:
        raise StarterError(f"{where}.ops: expected {want_pts} phaseProduct checkpoints, found {pp_count}")
    if "inv_cert" in b:
        _validate_inv_cert(b["inv_cert"], want_pts, f"{where}.inv_cert")
    return thr


def _validate_kick_form(val: Any, where: str) -> bool:
    """Validate `request.kick_form`; returns True iff kick_form is active."""
    if type(val) is bool:
        return val
    if isinstance(val, str):
        if val in ("none", "off"):
            return False
        if val in ("b2u", "cnot_kick", "uniform", "b2r", "b3"):
            return True
        raise StarterError(f"{where}: invalid_kick_form {val!r}")
    if isinstance(val, dict):
        obj = _check_keys(val, frozenset({"form", "mstar"}), where)
        form = obj.get("form")
        if form not in ("none", "b2u", "b2r", "b3"):
            raise StarterError(f"{where}.form: invalid_kick_form {form!r}")
        if "mstar" in obj:
            if form != "b2r":
                raise StarterError(f"{where}: invalid_kick_form (mstar only allowed for form 'b2r')")
            if not _is_strict_int(obj["mstar"]) or obj["mstar"] < 0:
                raise StarterError(f"{where}.mstar: expected integer >= 0")
            return True
        return form != "none"
    raise StarterError(f"{where}: invalid_kick_form {val!r}")


def _validate_slice_policy(sp: Any, where: str) -> None:
    if isinstance(sp, str):
        if not sp.strip():
            raise StarterError(f"{where}: expected non-empty string or SlicePolicy object")
        return
    obj = _check_keys(sp, SLICE_POLICY_KEYS, where)
    if "name" in obj and (not isinstance(obj["name"], str) or not obj["name"].strip()):
        raise StarterError(f"{where}.name: expected non-empty string")
    if "mode" in obj and obj["mode"] != "PhaseProduct":
        raise StarterError(f"{where}.mode: slice_policy_mode requires 'PhaseProduct'")
    for bk in ("exact_widths", "scratch_negation", "sliced_add"):
        if bk in obj and type(obj[bk]) is not bool:
            raise StarterError(f"{where}.{bk}: expected boolean")
    if obj.get("exact_widths") is False or obj.get("scratch_negation") is True or obj.get("sliced_add") is True:
        raise StarterError(f"{where}: slice_policy_options forbids exact_widths=false, scratch_negation=true, or sliced_add=true")
    if "overflow" in obj and obj["overflow"] not in ("grow", "shave"):
        raise StarterError(f"{where}.overflow: expected 'grow' or 'shave'")
    bands = obj.get("bands")
    if not isinstance(bands, list) or not (1 <= len(bands) <= MAX_POLICY_BANDS):
        raise StarterError(f"{where}.bands: expected 1 to {MAX_POLICY_BANDS} bands")
    prev: Optional[int] = None
    total_ops = 0
    for idx, band in enumerate(bands):
        prev = _validate_band(band, "PhaseProduct", prev, idx, where_prefix=f"{where}.bands")
        total_ops += len(band["ops"])
        if total_ops > MAX_COMBINED_BAND_OPS:
            raise StarterError(
                f"{where}.bands: combined ops count {total_ops} exceeds limit {MAX_COMBINED_BAND_OPS}"
            )
    if "tree" in obj:
        _validate_tree(obj["tree"], bands, "PhaseProduct", f"{where}.tree")


def _validate_request(req: Any, board: Optional[str], *, allow_high_k: bool = True, allow_module_overlays: bool = False, where: str = "request") -> Dict[str, Any]:
    allowed_keys = REQUEST_KEYS | (MODULE_OVERLAY_KEYS if allow_module_overlays else frozenset())
    r = _check_keys(req, allowed_keys, where)
    mode = r.get("mode")
    if mode not in ("PhaseProduct", "PhaseTripleProduct"):
        raise StarterError(f"{where}.mode: expected 'PhaseProduct' or 'PhaseTripleProduct', got {mode!r}")
    if board in ("pp", "full") and mode != "PhaseProduct":
        raise StarterError(f"{where}.mode: board {board!r} requires mode 'PhaseProduct', got {mode!r}")
    if board == "ptp" and mode != "PhaseTripleProduct":
        raise StarterError(f"{where}.mode: board 'ptp' requires mode 'PhaseTripleProduct', got {mode!r}")
    triple = mode == "PhaseTripleProduct"

    for bkey in ("exact_widths", "scratch_negation", "sliced_add", "controlled", "masked", "pp_modmul_score", "ptp_squarer_a2z"):
        if bkey in r and type(r[bkey]) is not bool:
            raise StarterError(f"{where}.{bkey}: expected boolean")
    exact_widths = r.get("exact_widths", True)
    scratch_neg = r.get("scratch_negation", False)
    sliced_add = r.get("sliced_add", False)
    adder = r.get("adder", DEFAULT_ADDER)
    if not isinstance(adder, str) or adder not in ADDER_CHOICES:
        raise StarterError(adder_refusal(adder, f"{where}.adder"))
    pp_modmul = r.get("pp_modmul_score", False)
    ptp_squarer = r.get("ptp_squarer_a2z", False)

    ov = r.get("overflow", "grow")
    if isinstance(ov, str):
        if ov not in ("grow", "shave"):
            raise StarterError(f"{where}.overflow: expected 'grow' or 'shave', got {ov!r}")
        any_shave = ov == "shave"
        all_grow = ov == "grow"
        mixed_ov = False
    elif isinstance(ov, list) and 1 <= len(ov) <= 65536 and all(isinstance(x, str) and x in ("grow", "shave") for x in ov):
        any_shave = "shave" in ov
        all_grow = all(x == "grow" for x in ov)
        mixed_ov = True
    else:
        raise StarterError(f"{where}.overflow: expected 'grow', 'shave', or non-empty list of them")

    # Principled product-stage refusals (fail-closed parity with ForShor-Rust).
    if scratch_neg and sliced_add:
        raise StarterError("sliced_options: cannot combine sliced_add and scratch_negation")
    if any_shave and sliced_add:
        raise StarterError("shave_options: cannot combine shave and sliced_add")
    if any_shave and scratch_neg:
        raise StarterError("shave_options: cannot combine shave and scratch_negation")
    if any_shave and not exact_widths:
        raise StarterError("shave_options: shave requires exact_widths = true")
    if any_shave and adder != DEFAULT_ADDER:
        raise StarterError(SHAVE_ADDER_REFUSAL)
    if pp_modmul and triple:
        raise StarterError("pp_modmul_requires_pp: pp_modmul_score is only allowed on PhaseProduct")
    if ptp_squarer:
        raise StarterError(
            "ptp_squarer_a2z_refused: ptp_squarer_a2z builds an A^2 Z squarer circuit, which is not the circuit any board scores "
            "(PhaseTripleProduct multiplies three registers A, B and Z); remove ptp_squarer_a2z"
        )

    bands = r.get("bands")
    if not isinstance(bands, list) or not (1 <= len(bands) <= MAX_POLICY_BANDS):
        raise StarterError(f"{where}.bands: expected 1 to {MAX_POLICY_BANDS} bands")
    prev: Optional[int] = None
    total_ops = 0
    for idx, band in enumerate(bands):
        prev = _validate_band(band, mode, prev, idx, where_prefix=f"{where}.bands", allow_high_k=allow_high_k)
        total_ops += len(band["ops"])
        if total_ops > MAX_COMBINED_BAND_OPS:
            raise StarterError(
                f"{where}.bands: combined ops count {total_ops} exceeds limit {MAX_COMBINED_BAND_OPS}"
            )
    if "tree" in r:
        t_val = r["tree"]
        if isinstance(t_val, list) and t_val and isinstance(t_val[0], list):
            _validate_tree_collection(t_val, bands, mode, f"{where}.tree")
        else:
            _validate_tree(t_val, bands, mode, f"{where}.tree")
    if "forest" in r:
        _validate_tree_collection(r["forest"], bands, mode, f"{where}.forest")
    if "trees" in r:
        _validate_tree_collection(r["trees"], bands, mode, f"{where}.trees")
    for sp_k in ("slice_policy", "phase_product", "child"):
        if sp_k in r:
            _validate_slice_policy(r[sp_k], f"{where}.{sp_k}")

    if "control" in r:
        ctrl = r["control"]
        if not _is_strict_int(ctrl) or not (0 <= ctrl <= 64) or ((r.get("controlled") or r.get("masked")) and ctrl == 0):
            raise StarterError(f"{where}.control: invalid control wire count {ctrl!r}")

    if "widths" in r and "operand_widths" in r:
        raise StarterError(f"{where}: cannot specify both 'widths' and 'operand_widths'")
    for w_key in ("widths", "operand_widths"):
        if w_key in r:
            ws = r[w_key]
            want_len = 3 if triple else 2
            if not isinstance(ws, list) or len(ws) != want_len:
                raise StarterError(f"{where}.{w_key}: expected {want_len} operand widths for {mode}")
            for j, wv in enumerate(ws):
                if not _is_strict_int(wv) or not (1 <= wv <= 65536):
                    raise StarterError(f"{where}.{w_key}[{j}]: expected integer width in 1..65536")
            if ws != [2048] * want_len:
                raise StarterError(widths_refusal(f"{where}.{w_key}", list(ws), mode))

    tap_m = r.get("tap_merge")
    u4_m = r.get("u4_merge")
    for k_b in ("tap_merge", "u4_merge", "cnot_taps"):
        if k_b in r and type(r[k_b]) is not bool:
            raise StarterError(f"{where}.{k_b}: expected boolean")
    if tap_m is not None and u4_m is not None and tap_m != u4_m:
        raise StarterError(f"{where}: conflicting_tap_merge between tap_merge and u4_merge")
    if tap_m or u4_m:
        raise StarterError(TAP_MERGE_REFUSAL)
    cnot_m_bool: Optional[bool] = None
    if "cnot_mode" in r:
        cm = r["cnot_mode"]
        if type(cm) is bool:
            cnot_m_bool = cm
        elif cm in ("ccp", "cnot"):
            cnot_m_bool = cm == "cnot"
        else:
            raise StarterError(f"{where}.cnot_mode: expected bool, 'ccp', or 'cnot'")
    if "cnot_taps" in r and cnot_m_bool is not None and r["cnot_taps"] != cnot_m_bool:
        raise StarterError(f"{where}: conflicting_cnot_taps between cnot_taps and cnot_mode")
    ext_b = False
    if "external_borrow" in r:
        eb = r["external_borrow"]
        if type(eb) is bool:
            ext_b = eb
        elif eb in ("internal", "external"):
            ext_b = eb == "external"
        else:
            raise StarterError(f"{where}.external_borrow: expected bool, 'internal', or 'external'")
    kick_active = _validate_kick_form(r["kick_form"], f"{where}.kick_form") if "kick_form" in r else False
    af_active = bool(tap_m or u4_m or r.get("cnot_taps") or cnot_m_bool or ext_b or kick_active)
    if all_grow and af_active:
        raise StarterError(f"{where}: shave_node_options cannot be enabled on grow-only overflow")
    if mixed_ov and kick_active:
        raise StarterError(f"{where}: mixed_overflow_kick_form cannot combine per-node overflow list with kick_form")

    if allow_module_overlays and any(k in r for k in MODULE_OVERLAY_KEYS):
        lm = r.get("leaf_method")
        if lm not in ("signed", "uniform", "catalytic-b2", "catalyticB2", "cma"):
            raise StarterError(f"{where}.leaf_method: unsupported {lm!r}")
        if lm == "cma":
            _check_canonical_max_error(r.get("max_error"), f"{where}.max_error")
            has_cut = "max_leaf_bits" in r
            if has_cut and (not _is_strict_int(r["max_leaf_bits"]) or r["max_leaf_bits"] < 1):
                raise StarterError(f"{where}.max_leaf_bits: expected integer >= 1")
            if "rest" in r:
                if r["rest"] not in SYNTHESIS_METHODS:
                    raise StarterError(f"{where}.rest: unknown method {r['rest']!r}")
                if not has_cut and r["rest"] != "ross_selinger":
                    raise StarterError(f"{where}.rest: cma_rest_without_cutoff requires max_leaf_bits")
        elif any(k in r for k in ("max_error", "max_leaf_bits", "rest")):
            raise StarterError(f"{where}: max_error/max_leaf_bits/rest require leaf_method='cma'")
    return r


def _validate_multiplier(val: Any, where: str) -> str:
    if isinstance(val, str):
        if val not in MULTIPLIER_TAG_TO_TOPO:
            raise StarterError(f"{where}: unsupported multiplier_selector {val!r}")
        if MULTIPLIER_TAG_TO_TOPO[val] == "split_step_compare":
            raise StarterError(SPLIT_STEP_COMPARE_REFUSAL)
        if MULTIPLIER_TAG_TO_TOPO[val] == "quotient_stream" and not _quotient_stream_priced():
            raise StarterError(QUOTIENT_STREAM_REFUSAL)
        return MULTIPLIER_TAG_TO_TOPO[val]
    obj = _check_keys(val, frozenset({"topology", "profile"}), where)
    if not obj:
        raise StarterError(f"{where}: multiplier object cannot be empty")
    topo_opt: Optional[str] = None
    prof_topo: Optional[str] = None
    if "topology" in obj:
        tv = obj["topology"]
        if tv == "reference":
            topo_opt = "reference"
        elif tv in ("quotient_stream", "quotientStream"):
            topo_opt = "quotient_stream"
        elif tv in ("split_step_compare", "splitCompare"):
            topo_opt = "split_step_compare"
        else:
            raise StarterError(f"{where}.topology: unsupported multiplier_selector {tv!r}")
    if "profile" in obj:
        pv = obj["profile"]
        if not isinstance(pv, str) or pv not in MULTIPLIER_TAG_TO_TOPO:
            raise StarterError(f"{where}.profile: unsupported multiplier_selector {pv!r}")
        prof_topo = MULTIPLIER_TAG_TO_TOPO[pv]
    if "split_step_compare" in (topo_opt, prof_topo):
        raise StarterError(SPLIT_STEP_COMPARE_REFUSAL)
    if topo_opt is not None and prof_topo is not None and topo_opt != prof_topo:
        raise StarterError(f"{where}: topology {topo_opt!r} disagrees with profile topology {prof_topo!r}")
    topo = topo_opt or prof_topo or "reference"
    if topo == "quotient_stream" and not _quotient_stream_priced():
        raise StarterError(QUOTIENT_STREAM_REFUSAL)
    return topo


def _validate_parity_iqft(spec: Any, where: str) -> Dict[str, Any]:
    obj = _check_keys(spec, frozenset({"cutoff", "words"}), where)
    if "cutoff" not in obj or "words" not in obj:
        raise StarterError(f"{where}: requires 'cutoff' and 'words'")
    cutoff = obj["cutoff"]
    if not _is_strict_int(cutoff) or not (1 <= cutoff <= 255):
        raise StarterError(f"{where}.cutoff: expected integer in 1..255")
    words = obj["words"]
    if not isinstance(words, list) or len(words) != cutoff - 1:
        raise StarterError(f"{where}.words: expected {cutoff - 1} layer word(s)")
    total_len = 0
    for i, item in enumerate(words):
        w = _check_keys(item, frozenset({"d", "negative", "positive"}), f"{where}.words[{i}]")
        if not _is_strict_int(w.get("d")) or w["d"] != i + 2:
            raise StarterError(f"{where}.words[{i}].d: iqft_word_order expected {i + 2}")
        neg = w.get("negative")
        if not isinstance(neg, str) or not neg:
            raise StarterError(f"{where}.words[{i}].negative: expected non-empty word string")
        total_len += len(neg)
        if "positive" in w:
            pos = w["positive"]
            if not isinstance(pos, str) or not pos:
                raise StarterError(f"{where}.words[{i}].positive: expected non-empty word string")
            total_len += len(pos)
        else:
            total_len += len(neg)
        if total_len > 2 * 65536:
            raise StarterError(f"{where}: iqft_word_volume exceeded")
    return dict(obj)


def _validate_mlowgate_doc(doc: Any, where: str) -> None:
    obj = _check_keys(doc, _MLOWGATE_ENVELOPE_KEYS, where)
    if set(obj.keys()) != _MLOWGATE_ENVELOPE_KEYS:
        raise StarterError(f"{where}: mlowgate_fields missing required key(s)")
    if obj["schema"] != MLOWGATE_SCHEMA or obj["bit_order"] != "lsb_first" or obj["angle_unit"] != "pi":
        raise StarterError(f"{where}: invalid mlowgate header fields")
    if obj["record"] != MLOWGATE_RECORD_TEXT or obj["ff_angle_rule"] != MLOWGATE_FF_RULE_TEXT:
        raise StarterError(f"{where}: invalid mlowgate record or ff_angle_rule text")

    def _bnat(v: Any, f: str) -> int:
        if not _is_strict_int(v) or not (0 <= v <= _MLOWGATE_MAX_SAFE_INT):
            raise StarterError(f"{f}: mlowgate_nat out of range")
        return v

    def _unitary(node: Any, depth: int, f: str) -> None:
        if depth > _MLOWGATE_MAX_DEPTH:
            raise StarterError(f"{f}: mlowgate_nesting_depth")
        if not isinstance(node, dict) or not isinstance(node.get("op"), str):
            raise StarterError(f"{f}: mlowgate_op required")
        op = node["op"]
        if op == "seq":
            if set(node.keys()) != {"op", "body"} or not isinstance(node["body"], list):
                raise StarterError(f"{f}: mlowgate_seq invalid")
            for idx, ch in enumerate(node["body"]):
                _unitary(ch, depth + 1, f"{f}.body[{idx}]")
        elif op == "adj":
            if set(node.keys()) != {"op", "body"}:
                raise StarterError(f"{f}: mlowgate_fields")
            _unitary(node["body"], depth + 1, f"{f}.body")
        elif op in ("measureReset", "ffPhase"):
            raise StarterError(f"{f}: mlowgate_nested_measurement forbidden inside unitary block")
        elif op == "CNOT":
            if set(node.keys()) != {"op", "ctrl", "target"}:
                raise StarterError(f"{f}: mlowgate_fields")
            if _bnat(node["ctrl"], f"{f}.ctrl") == _bnat(node["target"], f"{f}.target"):
                raise StarterError(f"{f}: mlowgate_duplicate_qubit")
        elif op == "Toffoli":
            if set(node.keys()) != {"op", "c1", "c2", "target"}:
                raise StarterError(f"{f}: mlowgate_fields")
            if len({_bnat(node["c1"], f"{f}.c1"), _bnat(node["c2"], f"{f}.c2"), _bnat(node["target"], f"{f}.target")}) != 3:
                raise StarterError(f"{f}: mlowgate_duplicate_qubit")
        elif op == "Phase":
            if set(node.keys()) != {"op", "q", "angle"}:
                raise StarterError(f"{f}: mlowgate_fields")
            _bnat(node["q"], f"{f}.q")
            ang = _check_keys(node["angle"], frozenset({"num", "den", "unit"}), f"{f}.angle")
            if set(ang.keys()) != {"num", "den", "unit"} or ang["unit"] != "pi" or not _is_strict_int(ang["num"]) or not _is_strict_int(ang["den"]) or ang["den"] <= 0:
                raise StarterError(f"{f}.angle: mlowgate_angle invalid")
        elif op in ("id", "H", "X", "ShiftL", "ShiftR", "zeroExtend", "signExtend", "zeroDealloc", "signDealloc", "Negate", "AddScaled", "RadixReverse"):
            pass
        else:
            raise StarterError(f"{f}: mlowgate_unknown_op {op!r}")

    num_meas = _bnat(obj["num_measurements"], f"{where}.num_measurements")
    meta = obj["meta"]
    if not isinstance(meta, dict) or "control" not in meta:
        raise StarterError(f"{where}.meta: mlowgate_control required")
    control = _bnat(meta["control"], f"{where}.meta.control")
    if "rounds" in meta and _bnat(meta["rounds"], f"{where}.meta.rounds") != num_meas:
        raise StarterError(f"{where}.meta.rounds: mlowgate_rounds_mismatch")
    circuit = obj["circuit"]
    if not isinstance(circuit, dict) or set(circuit.keys()) != {"op", "body"} or circuit["op"] != "seq" or not isinstance(circuit["body"], list):
        raise StarterError(f"{where}.circuit: mlowgate_circuit invalid")
    meas = 0
    for idx, node in enumerate(circuit["body"]):
        nf = f"{where}.circuit.body[{idx}]"
        if not isinstance(node, dict) or not isinstance(node.get("op"), str):
            raise StarterError(f"{nf}: mlowgate_node invalid")
        op = node["op"]
        if op == "measureReset":
            if set(node.keys()) != {"op", "q"} or _bnat(node["q"], f"{nf}.q") != control:
                raise StarterError(f"{nf}: mlowgate_control_mismatch")
            meas += 1
        elif op == "ffPhase":
            if set(node.keys()) != {"op", "q", "j"} or _bnat(node["q"], f"{nf}.q") != control:
                raise StarterError(f"{nf}: mlowgate_control_mismatch")
            j_val = _bnat(node["j"], f"{nf}.j")
            if j_val > meas:
                raise StarterError(f"{nf}: mlowgate_noncausal_ffphase")
            if j_val > 16384:
                raise StarterError(f"{nf}: mlowgate_ff_j_limit exceeded")
        else:
            _unitary(node, 1, nf)
    if meas != num_meas:
        raise StarterError(f"{where}: mlowgate_measurement_count_mismatch")


def _validate_mlowgate_overlay(spec: Any, where: str) -> Dict[str, Any]:
    if not isinstance(spec, dict):
        raise StarterError(f"{where}: mlowgate_object must be an object")
    if "document" in spec:
        obj = _check_keys(spec, frozenset({"document", "negation", "sliced_add"}), where)
        if "negation" in obj and obj["negation"] not in ("oneQubit", "scratch"):
            raise StarterError(f"{where}.negation: mlowgate_negation")
        if "sliced_add" in obj and type(obj["sliced_add"]) is not bool:
            raise StarterError(f"{where}.sliced_add: expected boolean")
        _validate_mlowgate_doc(obj["document"], f"{where}.document")
        return dict(obj)
    _validate_mlowgate_doc(spec, where)
    return dict(spec)


def _validate_leaf_spec(lf: Any, *, where: str, require_schema: bool, board: str, has_controlled_steps: bool) -> Dict[str, Any]:
    if not isinstance(lf, dict):
        raise StarterError(f"{where}: expected a JSON object")
    if require_schema:
        if lf.get("schema") != "forshor.phase-leaf/v1":
            raise StarterError(f"{where}.schema must be 'forshor.phase-leaf/v1'")
    elif "schema" in lf and lf["schema"] != "forshor.phase-leaf/v1":
        raise StarterError(f"{where}.schema must be 'forshor.phase-leaf/v1'")
    form = lf.get("form")
    if form == "rotations":
        _check_keys(lf, frozenset({"schema", "form", "method"}), where)
        allowed_m = SYNTHESIS_METHODS if not require_schema else (SYNTHESIS_METHODS - {"ross_selinger"})
        if lf.get("method") not in allowed_m:
            raise StarterError(f"{where}.method: expected one of {sorted(allowed_m)}")
    elif form == "uniform":
        _check_keys(lf, frozenset({"schema", "form"}), where)
    elif form == "adaptive_b3":
        raise StarterError(ADAPTIVE_B3_LEAF_REFUSAL)
    elif form == "signed_product":
        if board == "ptp":
            raise StarterError(f"{where}: signed_product is not supported on board 'ptp'")
        _check_keys(lf, frozenset({"schema", "form"}), where)
    elif form == "cma":
        if board == "ptp":
            raise StarterError(f"{where}: cma is not supported on board 'ptp'")
        _check_keys(lf, frozenset({"schema", "form", "max_error", "max_leaf_bits", "rest"}), where)
        _check_canonical_max_error(lf.get("max_error"), where)
        if "max_leaf_bits" in lf and (not _is_strict_int(lf["max_leaf_bits"]) or lf["max_leaf_bits"] < 1):
            raise StarterError(f"{where}.max_leaf_bits: expected integer >= 1")
        if "rest" in lf:
            if lf["rest"] not in SYNTHESIS_METHODS:
                raise StarterError(f"{where}.rest: unknown method {lf['rest']!r}")
            if "max_leaf_bits" not in lf and lf["rest"] != "ross_selinger":
                raise StarterError(f"{where}.rest: cma_rest_without_cutoff requires max_leaf_bits")
    elif form == "hwp":
        # PhaseProduct / PhaseTripleProduct: priced on the standalone (uncontrolled) product, measured_uncompute allowed.
        _check_keys(lf, frozenset({"schema", "form", "r_cap", "measured_uncompute"}), where)
        if "r_cap" in lf and (not _is_strict_int(lf["r_cap"]) or not (1 <= lf["r_cap"] <= 4096)):
            raise StarterError(f"{where}.r_cap: expected integer in [1, 4096]")
        meas = lf.get("measured_uncompute", False)
        if type(meas) is not bool:
            raise StarterError(f"{where}.measured_uncompute: expected boolean")
        if meas and has_controlled_steps:
            raise StarterError(f"{where}: measure_under_control: hwp(measured_uncompute=true) forbidden on controlled steps")
    elif form == "load_free_leaf_p":
        _check_keys(lf, frozenset({"schema", "form", "catalyst_bits", "mixed_rounding", "fresh_rng"}), where)
        cb = lf.get("catalyst_bits")
        if not _is_strict_int(cb) or not (4 <= cb <= 64):
            raise StarterError(f"{where}.catalyst_bits: expected integer in [4, 64]")
        mixed = lf.get("mixed_rounding", False)
        if type(mixed) is not bool:
            raise StarterError(f"{where}.mixed_rounding: expected boolean")
        fresh = lf.get("fresh_rng", not mixed)
        if type(fresh) is not bool:
            raise StarterError(f"{where}.fresh_rng: expected boolean")
        if mixed and not fresh:
            raise StarterError(f"{where}: seed_not_fresh: load_free_leaf_p(mixed_rounding=true) requires fresh_rng=true")
    else:
        raise StarterError(f"{where}.form: unsupported {form!r}")
    return dict(lf)


def _validate_fourier_choice(choice: Any, where: str) -> Dict[str, Any]:
    if not isinstance(choice, dict) or not choice:
        raise StarterError(f"{where}: expected non-empty object")
    if "choice" in choice:
        c = _check_keys(choice, frozenset({"choice", "m", "t"}), where)
        ch = c["choice"]
        if ch == "exact":
            if len(c) != 1:
                raise StarterError(f"{where}: exact choice takes no parameters")
        elif ch in ("classic", "arithmeticCT", "directCT"):
            pk = "m" if ch == "classic" else "t"
            if set(c.keys()) != {"choice", pk} or not _is_strict_int(c[pk]) or c[pk] < 1:
                raise StarterError(f"{where}: invalid Fourier choice {c!r}")
        else:
            raise StarterError(f"{where}.choice: unsupported {ch!r}")
        return dict(c)
    qobj = _check_keys(choice, frozenset({"backend", "target", "max_error", "rotation_backend"}), where)
    if ("backend" in qobj) != ("target" in qobj):
        raise StarterError(f"{where}: must specify backend+target together or rotation_backend")
    if "backend" in qobj and qobj["backend"] not in ("ross_selinger", "catalytic"):
        raise StarterError(f"{where}.backend: unsupported {qobj['backend']!r}")
    if "target" in qobj and qobj["target"] not in ("exact", "approximate"):
        raise StarterError(f"{where}.target: unsupported {qobj['target']!r}")
    if qobj.get("target") == "approximate":
        _check_canonical_max_error(qobj.get("max_error"), where)
    elif "max_error" in qobj:
        raise StarterError(f"{where}: exact target cannot carry max_error")
    if "rotation_backend" in qobj and qobj["rotation_backend"] not in SYNTHESIS_METHODS:
        raise StarterError(f"{where}.rotation_backend: unknown method {qobj['rotation_backend']!r}")
    return dict(qobj)


def _validate_transforms(tr: Any, where: str, *, provider_active: bool) -> Dict[str, Any]:
    obj = _check_keys(tr, frozenset({"modulus", "base", "bases", "selective_kick", "catalytic"}), where)
    if "base" in obj and "bases" in obj:
        raise StarterError(f"{where}: conflicting_bases")
    mod_n = _parse_positive_int_like(obj.get("modulus"), f"{where}.modulus")
    max_bits = 2048 if "selective_kick" in obj else 4096
    if (mod_n & 1) == 0 or mod_n.bit_length() < 2 or mod_n.bit_length() > max_bits:
        raise StarterError(f"{where}.modulus: transform_modulus must be odd with 2..{max_bits} bits")
    seen: set = set()
    controlled = False
    for method in ("selective_kick", "catalytic"):
        if method not in obj:
            continue
        m_obj = obj[method]
        if not isinstance(m_obj, dict) or not m_obj:
            raise StarterError(f"{where}.{method}: empty_transform")
        for site, ch in m_obj.items():
            if site not in PHASE_STEPS:
                raise StarterError(f"{where}.{method}.{site}: invalid transform_site")
            if site in seen or (site in ("step1", "step5") and provider_active):
                raise StarterError(f"{where}: duplicate_transform_owner on {site!r}")
            seen.add(site)
            controlled = controlled or (site in ("step1", "step5"))
            if method == "selective_kick":
                sk = _check_keys(ch, frozenset({"max_gradient_bits"}), f"{where}.selective_kick.{site}")
                if not _is_strict_int(sk.get("max_gradient_bits")) or not (4 <= sk["max_gradient_bits"] <= 32):
                    raise StarterError(f"{where}.selective_kick.{site}: kick_width must be in [4, 32]")
            else:
                ct = _check_keys(ch, frozenset({"max_error", "max_leaf_bits"}), f"{where}.catalytic.{site}")
                _check_canonical_max_error(ct.get("max_error"), f"{where}.catalytic.{site}")
                if "max_leaf_bits" in ct and (not _is_strict_int(ct["max_leaf_bits"]) or ct["max_leaf_bits"] < 1):
                    raise StarterError(f"{where}.catalytic.{site}.max_leaf_bits: expected integer >= 1")
    if not seen:
        raise StarterError(f"{where}: empty_transform")
    has_base = ("base" in obj) or ("bases" in obj)
    if controlled != has_base:
        raise StarterError(f"{where}: transform_base_scope")
    if "base" in obj:
        a = _parse_positive_int_like(obj["base"], f"{where}.base")
        if a <= 1 or a >= mod_n or math.gcd(a, mod_n) != 1:
            raise StarterError(f"{where}.base: transform_base must be coprime unit in (1, modulus)")
    return dict(obj)


def _validate_submitted(
    sub: Any,
    board: str,
    *,
    power_order: Optional[str] = None,
    multiplier_topo: Optional[str] = None,
    has_parity_iqft: bool = False,
) -> Dict[str, Any]:
    allowed = SUBMITTED_KEYS_FULL if board == "full" else SUBMITTED_KEYS_PRODUCT
    s = _check_keys(sub, allowed, "submitted")
    ro = s.get("submitted_readout", "coherent")
    if "submitted_readout" in s:
        if ro not in ("coherent", "semiclassical"):
            raise StarterError(f"submitted.submitted_readout: expected 'coherent' or 'semiclassical', got {ro!r}")
        if board != "full" and ro != "coherent":
            raise StarterError("submitted.submitted_readout: 'semiclassical' is only accepted on board 'full'")
    if ro == "semiclassical":
        if power_order == "ascending":
            raise StarterError("noncausal_feedback_order: semiclassical readout requires power_order='descending'")
        if has_parity_iqft:
            raise StarterError("measured_has_no_iqft: semiclassical readout cannot carry parity_iqft/iqft")
    if "submitted_primitive" in s and "submitted_phase_leaf" in s:
        raise StarterError("exclusive_primitive_leaf: cannot set both submitted_primitive and submitted_phase_leaf")
    if "submitted_primitive" in s:
        p = _check_keys(s["submitted_primitive"], frozenset({"schema", "backend", "scope"}), "submitted.submitted_primitive")
        if p.get("schema") != "forshor.primitive-selection/v1":
            raise StarterError("submitted.submitted_primitive.schema must be 'forshor.primitive-selection/v1'")
        if p.get("backend") not in ("catalytic-b2", "adaptive-b3"):
            raise StarterError(f"submitted.submitted_primitive.backend: unsupported {p.get('backend')!r}")
        if board in ("pp", "ptp") and p.get("backend") == "adaptive-b3":
            raise StarterError(ADAPTIVE_B3_PRIMITIVE_REFUSAL)
        want_scope = "ptp" if board == "ptp" else "pp"
        if p.get("scope") != want_scope:
            raise StarterError(f"submitted.submitted_primitive.scope: expected {want_scope!r}")
    if "submitted_phase_leaf" in s:
        _validate_leaf_spec(
            s["submitted_phase_leaf"],
            where="submitted.submitted_phase_leaf",
            require_schema=True,
            board=board,
            has_controlled_steps=(board == "full"),
        )
    is_hrs = False
    if "submitted_comparator" in s:
        if s["submitted_comparator"] not in ("scratch", "HRS-PP-hybrid"):
            raise StarterError(f"submitted.submitted_comparator: unsupported {s['submitted_comparator']!r}")
        is_hrs = s["submitted_comparator"] == "HRS-PP-hybrid"
    if is_hrs and multiplier_topo == "quotient_stream":
        raise StarterError("comparator_multiplier_conflict: HRS-PP-hybrid cannot combine with quotient_stream")
    if "submitted_hybrid_step3" in s:
        if s["submitted_hybrid_step3"] != "flag_carry":
            raise StarterError("submitted.submitted_hybrid_step3: only 'flag_carry' may be explicitly set (omit default)")
        if not is_hrs:
            raise StarterError("submitted.submitted_hybrid_step3 requires HRS-PP-hybrid")
    if "submitted_scaled_catalytic_route" in s:
        if s["submitted_scaled_catalytic_route"] not in ("B-Y", "B-ext", "B-pp"):
            raise StarterError("submitted.submitted_scaled_catalytic_route: expected 'B-Y', 'B-ext', or 'B-pp' (omit default 'A')")
        if not is_hrs:
            raise StarterError("submitted.submitted_scaled_catalytic_route requires HRS-PP-hybrid")
    if "submitted_hybrid_approx_ct" in s:
        if not is_hrs:
            raise StarterError("submitted.submitted_hybrid_approx_ct requires HRS-PP-hybrid")
        ct = _check_keys(s["submitted_hybrid_approx_ct"], HYBRID_CUT_SLOTS | {"schema"}, "submitted.submitted_hybrid_approx_ct")
        if ct.get("schema") != "forshor.hybrid-approx-ct/v2":
            raise StarterError("submitted.submitted_hybrid_approx_ct.schema must be 'forshor.hybrid-approx-ct/v2'")
        slots_present = {k: v for k, v in ct.items() if k != "schema"}
        if not slots_present:
            raise StarterError("submitted.submitted_hybrid_approx_ct: must specify at least one cut slot")
        for slot, entry in slots_present.items():
            e = _check_keys(entry, frozenset({"cut", "t", "m"}), f"submitted.submitted_hybrid_approx_ct.{slot}")
            kind = e.get("cut")
            if kind not in ("truncated", "leading_bit", "classic") or len(e) != 2:
                raise StarterError(f"submitted.submitted_hybrid_approx_ct.{slot}: invalid cut entry {e!r}")
            param_key = "m" if (kind == "classic" and "m" in e) else "t"
            if param_key not in e or not _is_strict_int(e[param_key]) or e[param_key] < 0:
                raise StarterError(f"submitted.submitted_hybrid_approx_ct.{slot}.{param_key}: expected integer >= 0")
    if "submitted_aqft_driver" in s:
        drv = _check_keys(s["submitted_aqft_driver"], AQFT_ROLES | {"schema"}, "submitted.submitted_aqft_driver")
        if drv.get("schema") != "forshor.aqft-driver/v1":
            raise StarterError("submitted.submitted_aqft_driver.schema must be 'forshor.aqft-driver/v1'")
        roles = {k: v for k, v in drv.items() if k != "schema"}
        if not roles:
            raise StarterError("submitted.submitted_aqft_driver: must specify at least one role")
        if "scratch" in roles and is_hrs:
            raise StarterError("submitted.submitted_aqft_driver.scratch is inactive under HRS-PP-hybrid")
        if "scratch" in roles and multiplier_topo == "quotient_stream":
            raise StarterError("quotient_has_no_scratch: quotient_stream eliminates the scratch register")
        for role, cfg in roles.items():
            c = _check_keys(cfg, frozenset({"choice", "m", "t"}), f"submitted.submitted_aqft_driver.{role}")
            ch = c.get("choice")
            if ch not in ("classic", "arithmeticCT", "directCT") or len(c) != 2:
                raise StarterError(f"submitted.submitted_aqft_driver.{role}: invalid driver choice {c!r}")
            pk = "m" if ch == "classic" else "t"
            if pk not in c or not _is_strict_int(c[pk]) or c[pk] < 1:
                raise StarterError(f"submitted.submitted_aqft_driver.{role}.{pk}: expected integer >= 1")
    if "submitted_full_run" in s:
        fr = s["submitted_full_run"]
        if not isinstance(fr, dict) or fr.get("schema") != "forshor.full-run-selection/v1":
            raise StarterError("submitted.submitted_full_run: expected object with schema 'forshor.full-run-selection/v1'")
        if ("profile" in fr) == ("design" in fr):
            raise StarterError("submitted.submitted_full_run: must specify exactly one of 'profile' or 'design'")
        if "profile" in fr:
            _check_keys(fr, frozenset({"schema", "profile"}), "submitted.submitted_full_run")
            if fr["profile"] != "reference":
                raise StarterError(f"submitted.submitted_full_run.profile: unsupported profile {fr['profile']!r}")
        else:
            _check_keys(fr, frozenset({"schema", "design"}), "submitted.submitted_full_run")
            d = _check_keys(fr["design"], frozenset({"schema", "qft", "synthesis", "phase_product"}), "submitted.submitted_full_run.design")
            if d.get("schema") != "forshor.design-local/v1":
                raise StarterError("submitted.submitted_full_run.design.schema must be 'forshor.design-local/v1'")
            if "qft" in d:
                qft = _check_keys(d["qft"], QFT_FAMILIES, "submitted.submitted_full_run.design.qft")
                if "scratch" in qft and is_hrs:
                    raise StarterError("design.qft.scratch is inactive under HRS-PP-hybrid")
                if "scratch" in qft and multiplier_topo == "quotient_stream":
                    raise StarterError("quotient_has_no_scratch: quotient_stream eliminates the scratch register")
                if "exponent" in qft and ro == "semiclassical":
                    raise StarterError("design.qft.exponent is inactive under semiclassical readout")
                for fam, q in qft.items():
                    _validate_fourier_choice(q, f"design.qft.{fam}")
            if "synthesis" in d:
                syn = _check_keys(d["synthesis"], frozenset({"global"}), "submitted.submitted_full_run.design.synthesis")
                if syn.get("global") not in SYNTHESIS_METHODS:
                    raise StarterError(f"design.synthesis.global: unknown method {syn.get('global')!r}")
            if "phase_product" in d:
                pp_steps = _check_keys(d["phase_product"], PHASE_STEPS, "submitted.submitted_full_run.design.phase_product")
                for step_name, st in pp_steps.items():
                    if not isinstance(st, dict):
                        raise StarterError(f"design.phase_product.{step_name}: expected object")
                    bk = st.get("backend")
                    rb = st.get("rotation_backend")
                    if bk is None and rb is not None:
                        _check_keys(st, frozenset({"rotation_backend"}), f"design.phase_product.{step_name}")
                        if rb not in SYNTHESIS_METHODS:
                            raise StarterError(f"design.phase_product.{step_name}.rotation_backend: unsupported {rb!r}")
                    elif bk == "catalytic":
                        _check_keys(st, frozenset({"backend", "max_error", "max_leaf_bits"}), f"design.phase_product.{step_name}")
                        _check_canonical_max_error(st.get("max_error"), f"design.phase_product.{step_name}")
                        if "max_leaf_bits" in st and (not _is_strict_int(st["max_leaf_bits"]) or st["max_leaf_bits"] < 1):
                            raise StarterError(f"design.phase_product.{step_name}.max_leaf_bits: expected integer >= 1")
                    elif bk == "selective_kick":
                        _check_keys(st, frozenset({"backend", "max_gradient_bits"}), f"design.phase_product.{step_name}")
                        bits = st.get("max_gradient_bits")
                        if not _is_strict_int(bits) or not (4 <= bits <= 32):
                            raise StarterError(f"design.phase_product.{step_name}.max_gradient_bits: expected integer in [4, 32]")
                    elif bk in SYNTHESIS_METHODS:
                        _check_keys(st, frozenset({"backend"}), f"design.phase_product.{step_name}")
                    else:
                        raise StarterError(f"design.phase_product.{step_name}.backend: unsupported {bk!r}")
    return s


def _module_shaves(module: Any) -> bool:
    """A compose module whose product runs ancilla-free on any node (overflow "shave", or a per-node list naming it)."""
    ov = module.get("overflow") if isinstance(module, dict) else None
    return ov == "shave" or (isinstance(ov, list) and "shave" in ov)


def compose_ancilla_free_refused(cli: Dict[str, Any]) -> bool:
    """True when a composed wire request (a direct `compose` design, or a board "full" design routed there) runs an
    ancilla-free product beside an option not offered with it (`COMPOSE_ANCILLA_FREE_REFUSAL`). A design whose modules all
    grow is never refused here."""
    modules = cli.get("modules")
    if not isinstance(modules, dict) or not any(_module_shaves(m) for m in modules.values()):
        return False
    for m in modules.values():
        if not isinstance(m, dict) or isinstance(m.get("overflow"), list) or set(m) - _AF_MODULE_KEYS:
            return True
        if m.get("scratch_negation") is True or m.get("sliced_add") is True:
            return True
    if set(cli) - _AF_COMPOSE_KEYS:
        return True
    mult = cli.get("multiplier")
    if mult is not None and not (isinstance(mult, str) and mult in _AF_MULTIPLIERS) and not (
            isinstance(mult, dict) and set(mult) == {"topology"} and mult.get("topology") in _AF_MULTIPLIERS):
        return True
    leaf = cli.get("leaf")
    if leaf is not None and not (isinstance(leaf, dict) and leaf.get("form") == "rotations"):
        return True
    transforms = cli.get("transforms")
    if transforms is not None:
        if not isinstance(transforms, dict) or set(transforms) - _AF_TRANSFORM_KEYS:
            return True
        for key in ("selective_kick", "catalytic"):
            steps = transforms.get(key)
            if steps is not None and (not isinstance(steps, dict) or set(steps) - _AF_UNCONTROLLED_STEPS):
                return True
    return False


def _compose_module_program(module: Any) -> Any:
    """A compose module's PhaseProduct program: the module less its per-step kernel and leaf options
    (`COMPOSE_KERNEL_KEYS`), less options at their defaults, with each band's `inv_cert` certificate left out (a terminal,
    `leaf` or `table_from` module is its own program). The intake's `compose_module_program`."""
    if not isinstance(module, dict) or "bands" not in module:
        return module
    defaults = {"exact_widths": True, "overflow": "grow"}
    out = {k: v for k, v in module.items()
           if k not in COMPOSE_KERNEL_KEYS and not (v == defaults[k] if k in defaults else v is False)}
    out["bands"] = [{k: v for k, v in b.items() if k != "inv_cert"} if isinstance(b, dict) else b for b in module["bands"]]
    return out


def _all_catalytic_steps_cut(cli_payload: Dict[str, Any]) -> bool:
    """Whether a compose request's every catalytic step declares max_leaf_bits."""
    cat = (cli_payload.get("transforms") or {}).get("catalytic") if isinstance(cli_payload.get("transforms"), dict) else None
    return isinstance(cat, dict) and bool(cat) and all(isinstance(c, dict) and "max_leaf_bits" in c for c in cat.values())


def _validate_compose_submission(doc: Dict[str, Any], *, allow_experiment: bool) -> Dict[str, Any]:
    _check_keys(doc, TOP_KEYS_COMPOSE, "submission")
    out: Dict[str, Any] = {}
    if "schema" in doc:
        if doc["schema"] != SUBMISSION_SCHEMA:
            raise StarterError(f"schema: unsupported {doc['schema']!r}; expected {SUBMISSION_SCHEMA!r}")
        out["schema"] = SUBMISSION_SCHEMA
    out["board"] = "compose"
    if "title" in doc:
        if not isinstance(doc["title"], str) or not doc["title"].strip() or len(doc["title"]) > 120:
            raise StarterError("title: must be a non-empty string of at most 120 characters")
        out["title"] = doc["title"]
    if "legacyCompat" in doc:
        out["legacyCompat"] = dict(_check_keys(doc["legacyCompat"], ALLOWED_LEGACY_COMPAT_KEYS, "legacyCompat"))
    if "delta" in doc:
        out["delta"] = _check_declared_delta(doc["delta"], "delta")
    if "experiment" in doc:
        if type(doc["experiment"]) is not bool or not doc["experiment"]:
            raise StarterError("experiment: may only be set to true")
        if not allow_experiment:
            raise StarterError("experiment: true is local-only and cannot be used in a hosted Submission/policy.json")
        if "phaseProductEntry" in doc:
            raise StarterError("experiment: cannot combine 'experiment': true with 'phaseProductEntry'")
        out["experiment"] = True
    if "phaseProductEntry" in doc:
        pe = doc["phaseProductEntry"]
        if not isinstance(pe, str) or not HEX40_RE.fullmatch(pe):
            raise StarterError("phaseProductEntry: must be 40 lowercase hex digits")
        out["phaseProductEntry"] = pe

    if "contract_version" in doc:
        if not _is_strict_int(doc["contract_version"]) or doc["contract_version"] != 1:
            raise StarterError("unsupported_contract_version: expected 1")
        out["contract_version"] = 1
    elif any(k in doc for k in COMPOSE_CONTRACT_REQUIRED_KEYS):
        raise StarterError("contract_version_required: board 'compose' requires contract_version = 1 with extended selectors")

    readout = doc.get("readout", "coherent")
    if readout not in ("coherent", "semiclassical"):
        raise StarterError(f"readout: expected 'coherent' or 'semiclassical', got {readout!r}")
    if "readout" in doc:
        out["readout"] = readout
    if "power_order" in doc:
        po = doc["power_order"]
        if po not in ("ascending", "descending"):
            raise StarterError(f"power_order: expected 'ascending' or 'descending', got {po!r}")
        if readout == "semiclassical" and po != "descending":
            raise StarterError("noncausal_feedback_order: semiclassical readout requires power_order='descending'")
        out["power_order"] = po
    if "iqft" in doc and "parity_iqft" in doc:
        raise StarterError("cannot specify both 'iqft' and 'parity_iqft'")
    iqft_key = "iqft" if "iqft" in doc else ("parity_iqft" if "parity_iqft" in doc else None)
    if iqft_key is not None:
        if readout == "semiclassical":
            raise StarterError("measured_has_no_iqft: semiclassical readout cannot carry iqft/parity_iqft")
        out["iqft"] = _validate_parity_iqft(doc[iqft_key], iqft_key)

    active_sites = list(COMPOSE_BODY_SITES)
    if readout == "coherent" and iqft_key is None:
        active_sites.append("exponent")
    active_set = frozenset(active_sites)

    modules = doc.get("modules")
    if not isinstance(modules, dict) or not (1 <= len(modules) <= len(active_sites)):
        raise StarterError(f"modules: expected 1 to {len(active_sites)} module entries")
    norm_mods: Dict[str, Any] = {}
    for mid, mval in modules.items():
        if not isinstance(mid, str) or not MODULE_ID_RE.fullmatch(mid):
            raise StarterError(f"modules.{mid!r}: invalid module_id")
        if mval == "leaf":
            norm_mods[mid] = "leaf"
        elif isinstance(mval, dict) and mval.get("terminal") is True:
            _check_keys(mval, frozenset({"terminal", "leaf_method"}), f"modules.{mid}")
            if mval.get("leaf_method") != "signed":
                raise StarterError(f"modules.{mid}: terminal module only supports leaf_method='signed'")
            norm_mods[mid] = {"terminal": True, "leaf_method": "signed"}
        elif isinstance(mval, dict) and "table_from" in mval:
            tf = _check_keys(mval, frozenset({"table_from", "request_sha256"}), f"modules.{mid}")
            if not isinstance(tf.get("table_from"), str) or not HEX40_RE.fullmatch(tf["table_from"]):
                raise StarterError(f"modules.{mid}.table_from: expected 40 lowercase hex chars")
            if not isinstance(tf.get("request_sha256"), str) or not HEX64_RE.fullmatch(tf["request_sha256"]):
                raise StarterError(f"modules.{mid}.request_sha256: expected 64 lowercase hex chars")
            norm_mods[mid] = dict(tf)
        else:
            nr = dict(_validate_request(mval, None, allow_module_overlays=True, where=f"modules.{mid}"))
            nr.setdefault("exact_widths", True)
            nr.setdefault("scratch_negation", False)
            nr.setdefault("overflow", "grow")
            if nr.get("sliced_add") is False:
                nr.pop("sliced_add")
            if nr.get("adder") == DEFAULT_ADDER:
                nr.pop("adder")  # the intake's canonical form: an explicit default is the omitted field
            norm_mods[mid] = nr
    out["modules"] = norm_mods

    use_map = doc.get("use")
    if not isinstance(use_map, dict) or not use_map:
        raise StarterError("use: expected non-empty site selector object")
    for k in use_map:
        if k != "default" and k not in active_set:
            raise StarterError(f"use.{k}: inactive_role")
    used_mods = set()
    defaults = 0
    for s in active_sites:
        if s in use_map:
            owner = use_map[s]
        elif "default" in use_map:
            owner = use_map["default"]
            defaults += 1
        else:
            raise StarterError(f"use: unbound_role {s!r}")
        if not isinstance(owner, str) or owner not in norm_mods:
            raise StarterError(f"use.{s}: unknown_module {owner!r}")
        used_mods.add(owner)
    if len(used_mods) != len(norm_mods) or (defaults == 0 and "default" in use_map):
        raise StarterError("use: unused_module_or_default")
    out["use"] = dict(use_map)
    programs = [_compose_module_program(m) for m in norm_mods.values()]
    if any(p != programs[0] for p in programs[1:]):
        raise StarterError(COMPOSE_MODULE_PROGRAM_REFUSAL)

    is_hrs = False
    if "comparator" in doc:
        cmp_obj = _check_keys(doc["comparator"], frozenset({"kind", "step3", "cuts", "scaled", "route"}), "comparator")
        if cmp_obj.get("kind") != "hrs":
            raise StarterError("comparator.kind must be 'hrs'")
        if "step3" in cmp_obj and cmp_obj["step3"] not in ("borrowed_helper", "flag_carry"):
            raise StarterError("comparator.step3 must be 'borrowed_helper' or 'flag_carry'")
        for rk in ("scaled", "route"):
            if rk in cmp_obj and cmp_obj[rk] not in HRS_SCALED_ROUTES:
                raise StarterError(f"comparator.{rk}: unsupported route {cmp_obj[rk]!r}")
        if "cuts" in cmp_obj:
            cuts_o = _check_keys(cmp_obj["cuts"], HYBRID_CUT_SLOTS, "comparator.cuts")
            if not cuts_o:
                raise StarterError("comparator.cuts: cannot be empty")
            for sl, en in cuts_o.items():
                e = _check_keys(en, frozenset({"cut", "t", "m"}), f"comparator.cuts.{sl}")
                kd = e.get("cut")
                pk = "m" if (kd == "classic" and "m" in e) else "t"
                if kd not in ("truncated", "leading_bit", "classic") or len(e) != 2 or not _is_strict_int(e.get(pk)) or e[pk] < 1:
                    raise StarterError(f"comparator.cuts.{sl}: invalid cut entry {e!r}")
        out["comparator"] = dict(cmp_obj)
        is_hrs = True

    mult_topo: Optional[str] = None
    if "multiplier" in doc:
        mult_topo = _validate_multiplier(doc["multiplier"], "multiplier")
        out["multiplier"] = doc["multiplier"]
    if is_hrs and mult_topo == "quotient_stream":
        raise StarterError("comparator_multiplier_conflict: HRS comparator cannot combine with quotient_stream")

    if "mlowgate" in doc:
        out["mlowgate"] = _validate_mlowgate_overlay(doc["mlowgate"], "mlowgate")

    provider_active = False
    disabled_list: List[str] = []
    if "disabled_providers" in doc:
        dp = doc["disabled_providers"]
        if not isinstance(dp, list) or not all(isinstance(x, str) for x in dp):
            raise StarterError("disabled_providers: expected list of strings")
        if "provider" not in doc and dp:
            raise StarterError("disabled_providers requires 'provider'")
        disabled_list = list(dp)
        out["disabled_providers"] = disabled_list
    if "provider" in doc:
        pv = doc["provider"]
        if pv not in KNOWN_PROVIDERS:
            raise StarterError(f"provider: unknown_provider {pv!r}")
        if pv in disabled_list:
            raise StarterError(f"provider: provider_disabled ({pv!r})")
        provider_active = True
        out["provider"] = pv

    if "primitive" in doc and "leaf" in doc:
        raise StarterError("exclusive_primitive_leaf: cannot set both 'primitive' and 'leaf'")
    if provider_active and ("primitive" in doc or "leaf" in doc):
        raise StarterError("duplicate_transform_owner: cannot combine 'provider' with 'primitive' or 'leaf'")
    if "primitive" in doc:
        p = _check_keys(doc["primitive"], frozenset({"schema", "backend", "scope"}), "primitive")
        if "schema" in p and p["schema"] != "forshor.primitive-selection/v1":
            raise StarterError("primitive.schema must be 'forshor.primitive-selection/v1'")
        if p.get("backend") not in ("catalytic-b2", "catalyticB2", "adaptive-b3", "adaptiveB3"):
            raise StarterError(f"primitive.backend: unsupported {p.get('backend')!r}")
        if "scope" in p and p["scope"] not in ("pp", "ptp", "full"):
            raise StarterError(f"primitive.scope: unsupported {p['scope']!r}")
        out["primitive"] = dict(p)
    if "leaf" in doc:
        out["leaf"] = _validate_leaf_spec(doc["leaf"], where="leaf", require_schema=False, board="compose", has_controlled_steps=True)

    if "fourier" in doc:
        f_obj = doc["fourier"]
        if not isinstance(f_obj, dict) or not f_obj:
            raise StarterError("fourier: expected non-empty object")
        if mult_topo == "quotient_stream" and "scratch" in f_obj:
            raise StarterError("quotient_has_no_scratch: quotient_stream eliminates the scratch register")
        if is_hrs and "comparator" in f_obj and "scratch" in f_obj:
            raise StarterError("duplicate_transform_owner: cannot set both fourier.comparator and fourier.scratch")
        norm_f: Dict[str, Any] = {}
        for role, ch in f_obj.items():
            is_exp_sub = isinstance(role, str) and role.startswith("exponent_") and role[len("exponent_"):].isdigit()
            if role not in ("data", "work", "scratch", "comparator", "exponent") and not is_exp_sub:
                raise StarterError(f"fourier.{role}: invalid fourier role")
            if role == "comparator" and not is_hrs:
                raise StarterError("fourier.comparator requires HRS comparator")
            if (role == "exponent" or is_exp_sub) and "exponent" not in active_set:
                raise StarterError(f"fourier.{role}: inactive_role")
            norm_f[role] = _validate_fourier_choice(ch, f"fourier.{role}")
        out["fourier"] = norm_f

    if "transforms" in doc:
        out["transforms"] = _validate_transforms(doc["transforms"], "transforms", provider_active=provider_active)
    if "preparations" in doc:
        if not isinstance(doc["preparations"], dict):
            raise StarterError("preparations: expected object")
        out["preparations"] = dict(doc["preparations"])
    if "pool_ppb" in doc:
        if not _is_strict_int(doc["pool_ppb"]) or not (1 <= doc["pool_ppb"] < _BILLION):
            raise StarterError("pool_ppb: expected integer in [1, 999999999]")
        out["pool_ppb"] = doc["pool_ppb"]
    if "limit_ppb" in doc:
        if not _is_strict_int(doc["limit_ppb"]) or not (0 <= doc["limit_ppb"] <= _BILLION):
            raise StarterError("limit_ppb: expected integer in [0, 1000000000]")
        out["limit_ppb"] = doc["limit_ppb"]
    if "shares_ppb" in doc:
        if not isinstance(doc["shares_ppb"], dict):
            raise StarterError("shares_ppb: expected object")
        pool_v = out.get("pool_ppb", 5_000_000)
        tot = 0
        for sk, sv in doc["shares_ppb"].items():
            if not _is_strict_int(sv) or sv <= 0 or sv > pool_v:
                raise StarterError(f"shares_ppb.{sk}: invalid share {sv!r}")
            tot += sv
        if tot > pool_v:
            raise StarterError("oversubscribed_pool: shares_ppb exceeds pool_ppb")
        out["shares_ppb"] = dict(doc["shares_ppb"])
    if "synthesis" in doc:
        if not isinstance(doc["synthesis"], dict):
            raise StarterError("synthesis: expected object")
        for sk, sv in doc["synthesis"].items():
            if sv not in SYNTHESIS_METHODS:
                raise StarterError(f"synthesis.{sk}: unknown method {sv!r}")
        out["synthesis"] = dict(doc["synthesis"])
    if "sizes" in doc:
        szs = doc["sizes"]
        if not isinstance(szs, list) or not (1 <= len(szs) <= 16):
            raise StarterError("sizes: expected 1 to 16 size entries")
        out["sizes"] = list(szs)
    if "plan_sha256" in doc:
        if not isinstance(doc["plan_sha256"], str) or not HEX64_RE.fullmatch(doc["plan_sha256"]):
            raise StarterError("plan_sha256: expected 64 lowercase hex digits")
        out["plan_sha256"] = doc["plan_sha256"]
    if "phaseProductEntry" not in out and "experiment" not in out:
        raise StarterError(PP_ENTRY_MISSING_REFUSAL)
    if compose_ancilla_free_refused(out):
        raise StarterError(COMPOSE_ANCILLA_FREE_REFUSAL)
    return out


def validate_native_submission(doc: Any, *, allow_high_k: bool = True, allow_experiment: bool = True) -> Dict[str, Any]:
    """Validate and canonicalize a native ForShor-Rust `Submission/policy.json` object."""
    if not isinstance(doc, dict):
        raise StarterError("Submission/policy.json must be a JSON object")
    board = doc.get("board")
    if board not in ALLOWED_BOARDS:
        raise StarterError(f"board: expected 'pp', 'ptp', 'full', or 'compose', got {board!r}")
    if board == "compose":
        return _validate_compose_submission(doc, allow_experiment=allow_experiment)

    allowed_top = TOP_KEYS_FULL if board == "full" else TOP_KEYS_PRODUCT
    _check_keys(doc, allowed_top, "submission")
    out: Dict[str, Any] = {}

    if "schema" in doc:
        if doc["schema"] != SUBMISSION_SCHEMA:
            raise StarterError(f"schema: unsupported {doc['schema']!r}; expected {SUBMISSION_SCHEMA!r}")
        out["schema"] = SUBMISSION_SCHEMA

    out["board"] = board

    if "title" in doc:
        title = doc["title"]
        if not isinstance(title, str) or not title.strip() or len(title) > 120:
            raise StarterError("title: must be a non-empty string of at most 120 characters")
        out["title"] = title

    if "legacyCompat" in doc:
        lc = _check_keys(doc["legacyCompat"], ALLOWED_LEGACY_COMPAT_KEYS, "legacyCompat")
        out["legacyCompat"] = dict(lc)

    if "delta" in doc:
        out["delta"] = _check_declared_delta(doc["delta"], "delta")

    if "experiment" in doc:
        if type(doc["experiment"]) is not bool or not doc["experiment"]:
            raise StarterError("experiment: may only be set to true (omit for non-experiment submissions)")
        if not allow_experiment:
            raise StarterError("experiment: true is local-only and cannot be used in a hosted Submission/policy.json")
        if "phaseProductEntry" in doc:
            raise StarterError("experiment: cannot combine 'experiment': true with 'phaseProductEntry'")
        out["experiment"] = True

    if "phaseProductEntry" in doc:
        entry = doc["phaseProductEntry"]
        if not isinstance(entry, str) or not HEX40_RE.fullmatch(entry):
            raise StarterError("phaseProductEntry: must be 40 lowercase hex digits (the published PP submission ID)")
        out["phaseProductEntry"] = entry

    power_order: Optional[str] = None
    if "power_order" in doc:
        po = doc["power_order"]
        if po not in ("ascending", "descending"):
            raise StarterError(f"power_order: expected 'ascending' or 'descending', got {po!r}")
        out["power_order"] = po
        power_order = po

    if "request" not in doc:
        if not (board == "full" and "phaseProductEntry" in out):
            raise StarterError("request: required unless inheriting a published phaseProductEntry on board 'full'")
    else:
        req = _validate_request(doc["request"], board, allow_high_k=allow_high_k)
        norm_req = dict(req)
        norm_req.setdefault("exact_widths", True)
        norm_req.setdefault("scratch_negation", False)
        norm_req.setdefault("overflow", "grow")
        for bkey in ("sliced_add", "pp_modmul_score", "ptp_squarer_a2z", "controlled", "masked"):
            if norm_req.get(bkey) is False:
                norm_req.pop(bkey)
        if norm_req.get("adder") == DEFAULT_ADDER:
            norm_req.pop("adder")  # the intake's canonical form: an explicit default is the omitted field
        out["request"] = norm_req

    mult_topo: Optional[str] = None
    if "multiplier" in doc:
        mult_topo = _validate_multiplier(doc["multiplier"], "multiplier")
        out["multiplier"] = doc["multiplier"]

    if "iqft" in doc and "parity_iqft" in doc:
        raise StarterError("cannot specify both 'iqft' and 'parity_iqft'")
    iqft_key = "parity_iqft" if "parity_iqft" in doc else ("iqft" if "iqft" in doc else None)
    if iqft_key is not None:
        out[iqft_key] = _validate_parity_iqft(doc[iqft_key], iqft_key)
    if "mlowgate" in doc:
        out["mlowgate"] = _validate_mlowgate_overlay(doc["mlowgate"], "mlowgate")

    sub = _validate_submitted(
        doc.get("submitted", {}),
        board,
        power_order=power_order,
        multiplier_topo=mult_topo,
        has_parity_iqft=(iqft_key is not None),
    )

    provider_active = False
    disabled_list: List[str] = []
    if "disabled_providers" in doc:
        dp = doc["disabled_providers"]
        if not isinstance(dp, list) or not all(isinstance(x, str) for x in dp):
            raise StarterError("disabled_providers: expected list of strings")
        if "provider" not in doc and dp:
            raise StarterError("disabled_providers requires 'provider'")
        disabled_list = list(dp)
        out["disabled_providers"] = disabled_list
    if "provider" in doc:
        pv = doc["provider"]
        if pv not in KNOWN_PROVIDERS:
            raise StarterError(f"provider: unknown_provider {pv!r}")
        if pv in disabled_list:
            raise StarterError(f"provider: provider_disabled ({pv!r})")
        if "submitted_primitive" in sub or "submitted_phase_leaf" in sub:
            raise StarterError("duplicate_transform_owner: cannot combine 'provider' with primitive or leaf")
        provider_active = True
        out["provider"] = pv
    if "transforms" in doc:
        out["transforms"] = _validate_transforms(doc["transforms"], "transforms", provider_active=provider_active)
    if "sizes" in doc:
        if not isinstance(doc["sizes"], list) or not (1 <= len(doc["sizes"]) <= 16):
            raise StarterError("sizes: expected 1 to 16 size entries")
        out["sizes"] = list(doc["sizes"])
    if "preparations" in doc:
        if not isinstance(doc["preparations"], dict):
            raise StarterError("preparations: expected object")
        out["preparations"] = dict(doc["preparations"])
    for k_ppb in ("pool_ppb", "limit_ppb"):
        if k_ppb in doc:
            if not _is_strict_int(doc[k_ppb]) or doc[k_ppb] < 0 or doc[k_ppb] > _BILLION:
                raise StarterError(f"{k_ppb}: out of range")
            out[k_ppb] = doc[k_ppb]
    if "shares_ppb" in doc:
        if not isinstance(doc["shares_ppb"], dict):
            raise StarterError("shares_ppb: expected object")
        out["shares_ppb"] = dict(doc["shares_ppb"])

    if board == "full":
        full_selected = (
            sub.get("submitted_readout") == "semiclassical"
            or out.get("power_order") == "descending"
            or sub.get("submitted_comparator") == "HRS-PP-hybrid"
            or "submitted_full_run" in sub
            or "submitted_aqft_driver" in sub
            or mult_topo in ("quotient_stream", "split_step_compare")
            or iqft_key is not None
            or "mlowgate" in out
            or "transforms" in out
            or "provider" in out
        )
        if full_selected and "phaseProductEntry" not in out and not out.get("experiment"):
            raise StarterError(
                "missing_phase_product_entry: a full order-finding design requires 'phaseProductEntry' "
                "(40 lowercase hex digits of a published PhaseProduct entry), or 'experiment': true for local testing"
            )
    out["submitted"] = sub
    if out.get("request") is not None and _module_shaves(out["request"]) and needs_compose_route(out):
        # Gated on the composed wire request the design is priced by, the same as a direct compose design.
        if isinstance(out["request"].get("overflow"), list) or compose_ancilla_free_refused(build_cli_payload(out)):
            raise StarterError(COMPOSE_ANCILLA_FREE_REFUSAL)
    return out


def canonical_submission_text(doc: Dict[str, Any], *, compact: bool = False) -> str:
    if compact:
        text = json.dumps(doc, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False) + "\n"
    else:
        text = json.dumps(doc, sort_keys=True, indent=2, ensure_ascii=False, allow_nan=False) + "\n"
    encoded = text.encode("utf-8")
    if len(encoded) > MAX_SUBMISSION_BYTES:
        raise StarterError(f"E:parse-oversized: canonical output is {len(encoded):,} bytes (> 2 MiB)")
    return text


def _encode_point_str(s: Any) -> List[Any]:
    if not isinstance(s, str):
        raise StarterError(f"point must be a string, got {s!r}")
    if s == "inf":
        return [True, 0]
    if "/" in s:
        parts = s.split("/")
        if len(parts) != 2 or parts[0] not in ("1", "-1"):
            raise StarterError(f"unsupported rational point {s!r}; expected '1/m' or '-1/m'")
        den = int(parts[1])
        if den <= 0:
            raise StarterError(f"invalid rational point denominator in {s!r}")
        return [True, den if parts[0] == "1" else -den]
    return [False, int(s)]


def _encode_table_op(o: Any) -> List[int]:
    if not isinstance(o, list) or not o or not isinstance(o[0], str):
        raise StarterError(f"malformed table operation {o!r}")
    kind = o[0]
    if kind == "shiftL" and len(o) == 3:
        return [0, int(o[1]), int(o[2])]
    if kind == "shiftR" and len(o) == 3:
        return [1, int(o[1]), int(o[2])]
    if kind == "negate" and len(o) == 2:
        return [2, int(o[1])]
    if kind == "addScaled" and len(o) == 5:
        neg = 1 if (o[3] is True or o[3] == -1) else 0
        return [3, int(o[1]), int(o[2]), neg, int(o[4])]
    if kind == "phaseProduct" and len(o) == 2:
        return [4, int(o[1])]
    raise StarterError(f"unknown or malformed operation {o!r}")


def table_json_to_native_submission(
    doc: Any,
    *,
    board: Optional[str] = None,
    ancilla_free: bool = False,
    sliced_add: bool = False,
    semiclassical: bool = False,
    phase_product_entry: Optional[str] = None,
    experiment: bool = False,
    delta: Optional[str] = None,
    adder: Optional[str] = None,
) -> Dict[str, Any]:
    """Convert a legacy site table policy JSON into a strict native `Submission/policy.json`."""
    norm = accept_point_order_alias(doc, "table policy")
    check_negation(norm)
    try:
        _check_table_options_standalone(norm)
    except ValueError as e:
        raise StarterError(str(e)) from None
    if isinstance(norm, dict) and "policy" in norm and isinstance(norm["policy"], dict):
        pol = norm["policy"]
    elif isinstance(norm, dict) and "policies" in norm and isinstance(norm["policies"], list):
        if len(norm["policies"]) != 1:
            raise StarterError(f"expected one policy to emit, found {len(norm['policies'])}")
        pol = norm["policies"][0]
    elif isinstance(norm, dict) and "bands" in norm:
        pol = norm
    else:
        raise StarterError("expected a table policy JSON object with 'mode' and 'bands'")
    mode = pol.get("mode")
    if mode not in ("PhaseProduct", "PhaseTripleProduct"):
        raise StarterError(f"unsupported policy mode {mode!r}")
    target_board = board or ("pp" if mode == "PhaseProduct" else "ptp")
    bands = []
    for b in pol.get("bands") or []:
        pts_raw = b.get("point_order")
        if pts_raw is None:
            raise StarterError("band missing 'point_order' / 'pointOrder'")
        bands.append({
            "threshold": int(b["threshold"]),
            "k": int(b["k"]),
            "points": [_encode_point_str(p) for p in pts_raw],
            "ops": [_encode_table_op(o) for o in b["operations"]],
        })
    req: Dict[str, Any] = {
        "mode": mode,
        "bands": bands,
        "exact_widths": True,
        "scratch_negation": False,
        "overflow": "shave" if ancilla_free else "grow",
    }
    if sliced_add:
        req["sliced_add"] = True
    if adder is not None:
        req["adder"] = adder  # validated (and canonicalized) by validate_native_submission below
    submitted: Dict[str, Any] = {}
    if semiclassical:
        if target_board != "full":
            raise StarterError("--semiclassical requires board 'full'")
        submitted["submitted_readout"] = "semiclassical"
    payload: Dict[str, Any] = {"board": target_board, "request": req, "submitted": submitted}
    if phase_product_entry is not None:
        payload["phaseProductEntry"] = phase_product_entry
    elif experiment and target_board == "full":
        payload["experiment"] = True
    if delta is not None:
        payload["delta"] = delta
    return validate_native_submission(payload, allow_experiment=True)


def is_native_submission_doc(doc: Any) -> bool:
    return isinstance(doc, dict) and "board" in doc and (
        "request" in doc or "phaseProductEntry" in doc or (doc.get("board") == "compose" and "modules" in doc)
    )


# ------------------------------------------------------------------ ForShor-Rust binary pin & execution
def _detect_target_triple() -> str:
    sysname = platform.system().lower()
    arch = platform.machine().lower()
    if sysname == "darwin":
        if arch in ("arm64", "aarch64"):
            return "aarch64-apple-darwin"
        if arch in ("x86_64", "amd64"):
            return "x86_64-apple-darwin"
    elif sysname == "linux":
        if arch in ("x86_64", "amd64"):
            return "x86_64-unknown-linux-gnu"
        if arch in ("aarch64", "arm64"):
            return "aarch64-unknown-linux-gnu"
    raise StarterError(f"unsupported platform ({sysname}/{arch}); pass --binary / FORSHOR_RUST_BIN explicitly")


def _load_pin(pin_path: Optional[Path] = None) -> Dict[str, Any]:
    path = Path(pin_path or os.environ.get("FORSHOR_RUST_PIN") or PIN_FILE)
    if not path.is_file():
        raise StarterError(f"ForShor-Rust pin file not found at {path}")
    try:
        pin = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as e:
        raise StarterError(f"cannot read ForShor-Rust pin {path}: {e}") from None
    if pin.get("schema") != STARTER_PIN_SCHEMA:
        raise StarterError(f"{path}: unexpected pin schema {pin.get('schema')!r} (expected {STARTER_PIN_SCHEMA!r})")
    return pin


def _verify_binary_sha256(binary: Path, expected_sha256: Optional[str], *, context: str) -> str:
    if not binary.is_file() or binary.is_symlink():
        raise StarterError(f"ForShor-Rust binary {binary} must be a regular executable file (not a symlink)")
    if not os.access(binary, os.X_OK):
        raise StarterError(f"ForShor-Rust binary {binary} is not executable")
    actual = _sha256_file(binary)
    if expected_sha256 is not None:
        if not HEX64_RE.fullmatch(expected_sha256):
            raise StarterError(f"{context}: expected SHA-256 must be 64 lowercase hex characters, got {expected_sha256!r}")
        if actual != expected_sha256:
            raise StarterError(
                f"SHA-256 mismatch for ForShor-Rust binary {binary} ({context}): "
                f"got {actual}, expected {expected_sha256}"
            )
    return actual


def _fetch_pinned_binary(pin: Dict[str, Any], triple: str) -> Tuple[Path, str]:
    target = (pin.get("targets") or {}).get(triple)
    if not isinstance(target, dict):
        raise StarterError(f"forshor-rust.pin.json has no release asset for target {triple!r}")
    tar_sha = target.get("tarball_sha256", "")
    bin_sha = target.get("binary_sha256", "")
    if not (HEX64_RE.fullmatch(str(tar_sha)) and HEX64_RE.fullmatch(str(bin_sha))):
        raise StarterError(
            f"auto-fetch refused fail-closed: forshor-rust.pin.json target {triple!r} does not have pinned "
            f"64-hex SHA-256 checksums yet (release {pin.get('release')!r}). "
            f"Pass --binary PATH or set FORSHOR_RUST_BIN, or use --legacy-compat with a legacy pack."
        )
    release = str(pin["release"])
    bin_name = str(target.get("binary", "forshor"))
    cache_dir = HERE / ".cache" / "forshor-rust" / release / triple
    cached_bin = cache_dir / bin_name
    if cached_bin.is_file() and not cached_bin.is_symlink():
        return cached_bin, _verify_binary_sha256(cached_bin, bin_sha, context=f"cached {release}/{triple}")
    url = f"{str(pin['release_base_url']).rstrip('/')}/{target['asset']}"
    cache_dir.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=cache_dir) as tmpdir:
        tmp = Path(tmpdir)
        archive = tmp / target["asset"]
        try:
            with urllib.request.urlopen(url, timeout=60) as resp:
                archive.write_bytes(resp.read())
        except (urllib.error.URLError, OSError) as e:
            raise StarterError(f"failed to download {url}: {e}") from None
        got_tar_sha = _sha256_file(archive)
        if got_tar_sha != tar_sha:
            raise StarterError(f"SHA-256 mismatch for downloaded tarball {url}: got {got_tar_sha}, expected {tar_sha}")
        extracted = tmp / bin_name
        with tarfile.open(archive, "r:gz") as tf:
            member = next(
                (m for m in tf.getmembers() if m.isfile() and Path(m.name).name == bin_name),
                None,
            )
            if member is None:
                raise StarterError(f"downloaded archive {url} does not contain regular binary {bin_name!r}")
            src = tf.extractfile(member)
            if src is None:
                raise StarterError(f"could not extract {bin_name!r} from {url}")
            extracted.write_bytes(src.read())
        os.chmod(extracted, 0o755)
        got_bin_sha = _verify_binary_sha256(extracted, bin_sha, context=f"downloaded {release}/{triple}")
        os.replace(extracted, cached_bin)
        return cached_bin, got_bin_sha


def resolve_forshor_binary(
    binary: Optional[Path] = None,
    *,
    expected_sha256: Optional[str] = None,
    pin_path: Optional[Path] = None,
) -> Tuple[Path, str, Dict[str, Any]]:
    pin = _load_pin(pin_path)
    explicit_sha = expected_sha256 or os.environ.get("FORSHOR_RUST_SHA256")
    raw_bin = binary or (Path(os.environ["FORSHOR_RUST_BIN"]) if os.environ.get("FORSHOR_RUST_BIN") else None)
    if raw_bin is not None:
        raw_path = Path(raw_bin)
        if raw_path.is_symlink():
            raise StarterError(f"ForShor-Rust binary {raw_path} must be a regular executable file (not a symlink)")
        bin_path = raw_path.resolve()
        pin_sha: Optional[str] = None
        if explicit_sha is None:
            try:
                triple = _detect_target_triple()
                cand = ((pin.get("targets") or {}).get(triple) or {}).get("binary_sha256")
                if isinstance(cand, str) and HEX64_RE.fullmatch(cand):
                    pin_sha = cand
            except StarterError:
                pin_sha = None
        actual_sha = _verify_binary_sha256(
            bin_path,
            explicit_sha if explicit_sha is not None else pin_sha,
            context="explicit --binary-sha256" if explicit_sha is not None else "forshor-rust.pin.json",
        )
        return bin_path, actual_sha, pin
    triple = _detect_target_triple()
    fetched, actual_sha = _fetch_pinned_binary(pin, triple)
    if explicit_sha is not None:
        _verify_binary_sha256(fetched, explicit_sha, context="explicit --binary-sha256")
    return fetched, actual_sha, pin


def _strip_wrapper_keys(payload: Dict[str, Any]) -> Dict[str, Any]:
    """Strip submission-wrapper-only keys (`schema`, `title`, `legacyCompat`) before passing JSON to `forshor`."""
    return {k: v for k, v in payload.items() if k not in WRAPPER_ONLY_KEYS}


def _normalize_submitted_for_cli(submitted: Dict[str, Any], mode: str) -> Dict[str, Any]:
    if not submitted:
        return {}
    leaf = submitted.get("submitted_phase_leaf")
    if isinstance(leaf, dict) and leaf.get("form") == "uniform":
        out = {k: v for k, v in submitted.items() if k != "submitted_phase_leaf"}
        out["submitted_primitive"] = {
            "schema": "forshor.primitive-selection/v1",
            "scope": "ptp" if mode == "PhaseTripleProduct" else "pp",
            "backend": "catalytic-b2",
        }
        return out
    return dict(submitted)


def needs_compose_route(payload: Dict[str, Any]) -> bool:
    """True when `payload` routes through `ForShor-Rust`'s `board: "compose"` CLI wire format."""
    board = payload.get("board")
    if board == "compose":
        return True
    if board != "full":
        return False
    req = payload.get("request") or {}
    sub = payload.get("submitted") or {}
    if "multiplier" in payload and _validate_multiplier(payload["multiplier"], "multiplier") != "reference":
        return True
    if any(k in payload for k in (
        "mlowgate", "parity_iqft", "iqft", "transforms", "sizes",
        "provider", "disabled_providers", "preparations", "pool_ppb", "shares_ppb", "limit_ppb",
    )):
        return True
    if req.get("scratch_negation") is True:
        return True
    leaf = sub.get("submitted_phase_leaf")
    if isinstance(leaf, dict) and leaf.get("form") in ("hwp", "load_free_leaf_p"):
        return True
    prim = sub.get("submitted_primitive")
    if isinstance(prim, dict) and prim.get("backend") in ("adaptive-b3", "adaptiveB3"):
        return True
    cuts = sub.get("submitted_hybrid_approx_ct")
    if isinstance(cuts, dict):
        for slot in HYBRID_COMPARATOR_SLOTS:
            en = cuts.get(slot)
            if isinstance(en, dict) and en.get("cut") in ("leading_bit", "classic"):
                return True
    design = (sub.get("submitted_full_run") or {}).get("design") or {}
    pp_steps = design.get("phase_product") or {}
    qft_map = design.get("qft") or {}
    is_hrs = sub.get("submitted_comparator") == "HRS-PP-hybrid"
    is_shave = req.get("overflow") == "shave" or (isinstance(req.get("overflow"), list) and "shave" in req["overflow"])
    for cs in ("step1", "step5"):
        if isinstance(pp_steps.get(cs), dict) and pp_steps[cs].get("backend") == "selective_kick":
            return True
    if is_hrs and isinstance(pp_steps.get("step4"), dict) and pp_steps["step4"].get("backend") == "catalytic":
        return True
    if is_shave:
        if (
            any(isinstance(v, dict) and v.get("backend") in ("catalytic", "selective_kick") for v in pp_steps.values())
            or any(isinstance(v, dict) and v.get("backend") == "catalytic" for v in qft_map.values())
            or (isinstance(leaf, dict) and leaf.get("form") != "rotations")
            or isinstance(prim, dict)
        ):
            return True
    return False


#: The Order Finding board's one instance (n = 2048, 2,347-qubit work register, 4,095 rounds): the only accepted `sizes`.
BOARD_SIZES = [{"n": 2048, "work": 2347, "rounds": 4095}]


def _compose_reserved_exact(payload: Dict[str, Any]) -> Fraction:
    """The design's fixed error reservations (every `max_error` it declares), exactly, as a fraction of 1."""
    total = Fraction(0)

    def add(entry: Any) -> None:
        nonlocal total
        if isinstance(entry, dict) and isinstance(entry.get("max_error"), str) and MAX_ERROR_RE.fullmatch(entry["max_error"]):
            total += _delta_to_fraction(entry["max_error"])

    for c in ((payload.get("transforms") or {}).get("catalytic") or {}).values():
        add(c)
    if payload["board"] == "compose":
        for group in ("modules", "fourier"):
            for entry in (payload.get(group) or {}).values():
                add(entry)
        add(payload.get("leaf"))
    else:
        sub = payload.get("submitted") or {}
        add(sub.get("submitted_phase_leaf"))
        design = (sub.get("submitted_full_run") or {}).get("design") or {}
        for group in ("qft", "phase_product"):
            for entry in (design.get(group) or {}).values():
                add(entry)
    return total


def _compose_pool_ppb(payload: Dict[str, Any], delta_s: str) -> int:
    """The board's sizes and error budget (the hosted intake's rules): `sizes` is the board's or omitted, and the rotation
    pool plus every fixed reservation is strictly below delta / 2; an omitted `pool_ppb` is delta / 2 less the
    reservations less 1 ppb."""
    if "sizes" in payload and payload["sizes"] != BOARD_SIZES:
        raise StarterError(f"sizes_not_board: the Order Finding board scores one instance, {json.dumps(BOARD_SIZES)}; "
                           "remove sizes or set it to exactly that value")
    cap = _delta_to_pool_ppb(delta_s)
    reserved_exact = _compose_reserved_exact(payload)
    reserved = math.ceil(reserved_exact * _BILLION)
    pool = payload["pool_ppb"] if "pool_ppb" in payload else cap - reserved - 1
    # Exact (owner ruling 2026-12-26): the pool plus the reservations, as rationals, strictly below delta / 2.
    if pool < 1 or Fraction(pool, _BILLION) + reserved_exact >= Fraction(cap, _BILLION):
        raise StarterError(f"error_budget_exceeded: rotation pool {max(pool, 0)} ppb + fixed reservations {reserved} ppb is not "
                           f"strictly below the budget delta / 2 = {cap} ppb at delta = {delta_s}; lower the max_error values or pool_ppb")
    return pool


def build_cli_payload(payload: Dict[str, Any]) -> Dict[str, Any]:
    """Translate a validated native `Submission/policy.json` into the exact `forshor` CLI wire JSON."""
    board = payload["board"]
    delta_s = payload.get("delta", DEFAULT_DELTA_STR)
    if board == "compose" or (board == "full" and needs_compose_route(payload)):
        pool_ppb = _compose_pool_ppb(payload, delta_s)
    if board == "compose":
        cli = {
            k: v for k, v in payload.items()
            if k not in WRAPPER_ONLY_KEYS and k not in ("delta", "phaseProductEntry", "experiment", "parity_iqft")
        }
        if "parity_iqft" in payload and "iqft" not in cli:
            cli["iqft"] = payload["parity_iqft"]
        cli["pool_ppb"] = pool_ppb
        if "sizes" not in cli:
            cli["sizes"] = [dict(x) for x in BOARD_SIZES]
        return cli

    if board == "full" and needs_compose_route(payload):
        req = payload["request"]
        sub = _normalize_submitted_for_cli(payload.get("submitted") or {}, req["mode"])
        ro = sub.get("submitted_readout", "coherent")
        po = payload.get("power_order") or ("descending" if ro == "semiclassical" else "ascending")
        sizes = list(payload.get("sizes") or [dict(x) for x in BOARD_SIZES])
        prim_n = int(sizes[0].get("n", 2048)) if sizes and isinstance(sizes[0], dict) and "n" in sizes[0] else 2048
        mod_req: Dict[str, Any] = {
            "mode": req["mode"],
            "bands": req["bands"],
            "exact_widths": req.get("exact_widths", True),
            "scratch_negation": bool(req.get("scratch_negation", False)),
            "overflow": req.get("overflow", "grow"),
        }
        if req.get("sliced_add"):
            mod_req["sliced_add"] = True
        if req.get("adder", DEFAULT_ADDER) != DEFAULT_ADDER:
            mod_req["adder"] = req["adder"]
        if "tree" in req:
            mod_req["tree"] = req["tree"]
        cli = {
            "board": "compose",
            "contract_version": 1,
            "modules": {"m": mod_req},
            "use": {"default": "m"},
            "readout": ro,
            "power_order": po,
            "pool_ppb": pool_ppb,
            "sizes": sizes,
        }
        for fk in ("shares_ppb", "limit_ppb", "mlowgate", "provider", "disabled_providers", "preparations"):
            if fk in payload:
                cli[fk] = payload[fk]
        if "parity_iqft" in payload:
            cli["iqft"] = payload["parity_iqft"]
        elif "iqft" in payload:
            cli["iqft"] = payload["iqft"]
        if "multiplier" in payload and _validate_multiplier(payload["multiplier"], "multiplier") != "reference":
            cli["multiplier"] = payload["multiplier"]
        is_hrs = sub.get("submitted_comparator") == "HRS-PP-hybrid"
        if is_hrs:
            comp: Dict[str, Any] = {"kind": "hrs", "step3": sub.get("submitted_hybrid_step3", "borrowed_helper")}
            if "submitted_scaled_catalytic_route" in sub:
                comp["scaled"] = sub["submitted_scaled_catalytic_route"]
            if "submitted_hybrid_approx_ct" in sub:
                comp["cuts"] = {k: v for k, v in sub["submitted_hybrid_approx_ct"].items() if k != "schema"}
            cli["comparator"] = comp
        fourier: Dict[str, Any] = {}
        synthesis: Dict[str, Any] = {}
        kicks: Dict[str, Any] = {}
        cats: Dict[str, Any] = {}
        if "submitted_aqft_driver" in sub:
            for rk, fk in (("work", "work"), ("dataCarry", "data"), ("scratch", "scratch")):
                if rk in sub["submitted_aqft_driver"]:
                    fourier[fk] = dict(sub["submitted_aqft_driver"][rk])
        design = (sub.get("submitted_full_run") or {}).get("design") or {}
        if isinstance(design.get("synthesis"), dict) and design["synthesis"].get("global"):
            synthesis["default"] = design["synthesis"]["global"]
        for fam, qs in (design.get("qft") or {}).items():
            if isinstance(qs, dict):
                if "backend" in qs and "target" in qs:
                    fe = {"backend": qs["backend"], "target": qs["target"]}
                    if "max_error" in qs:
                        fe["max_error"] = qs["max_error"]
                    fourier[fam] = fe
                if "rotation_backend" in qs:
                    synthesis["scratch" if (fam == "comparator" and is_hrs) else fam] = qs["rotation_backend"]
        for sname, ss in (design.get("phase_product") or {}).items():
            if not isinstance(ss, dict):
                continue
            bk = ss.get("backend") or ss.get("rotation_backend")
            if bk == "selective_kick":
                kicks[sname] = {"max_gradient_bits": ss["max_gradient_bits"]}
            elif bk == "catalytic":
                ce = {"max_error": ss["max_error"]}
                if "max_leaf_bits" in ss:
                    ce["max_leaf_bits"] = ss["max_leaf_bits"]
                cats[sname] = ce
            elif bk in SYNTHESIS_METHODS:
                synthesis[sname] = bk
        if fourier:
            cli["fourier"] = fourier
        if synthesis:
            cli["synthesis"] = synthesis
        explicit_tr = payload.get("transforms")
        if explicit_tr or kicks or cats:
            tr: Dict[str, Any] = dict(explicit_tr) if isinstance(explicit_tr, dict) else {}
            if kicks:
                tr["selective_kick"] = {**(tr.get("selective_kick") or {}), **kicks}
            if cats:
                tr["catalytic"] = {**(tr.get("catalytic") or {}), **cats}
            if "modulus" not in tr:
                tr["modulus"] = _PINNED_MODULUS_2048_DEC if prim_n == 2048 else str((1 << prim_n) - 1)
            has_ctrl = any(st in (tr.get("selective_kick") or {}) or st in (tr.get("catalytic") or {}) for st in ("step1", "step5"))
            if has_ctrl and "base" not in tr and "bases" not in tr:
                tr["base"] = _PINNED_BASE_2048_DEC if prim_n == 2048 else "2"
            cli["transforms"] = tr
        if "submitted_primitive" in sub:
            cli["primitive"] = dict(sub["submitted_primitive"])
        elif "submitted_phase_leaf" in sub:
            cli["leaf"] = dict(sub["submitted_phase_leaf"])
        return cli

    cli = _strip_wrapper_keys(payload)
    if "request" in cli and isinstance(cli.get("submitted"), dict):
        cli["submitted"] = _normalize_submitted_for_cli(cli["submitted"], cli["request"]["mode"])
    return cli


# ---------------------------------------------------------------- the PhaseProduct entry a design names
#: The pinned binary knows the PhaseProduct entries it was built with. A design naming an entry published later is given that
#: entry's row as a `--catalog` overlay, exactly as the hosted check does (`scripts/ci/pp_entry.py` in the submissions
#: repository; `catalog_row` there is the rule this copy follows). `--catalog PATH` or FORSHOR_RUST_CATALOG supplies one;
#: otherwise the row is read from the public submission archive the first time the binary answers `unknown_head`.
ARCHIVE_API = "https://api.github.com/repos/zapatacomputing/forshor-submissions/contents"
ARCHIVE_REF = "submission-results"
CATALOG_QUALIFICATION = "submission-results archive (pp_entry catalog)"
_HEX40 = re.compile(r"^[0-9a-f]{40}$")
_CATALOG: Optional[Path] = None


def set_catalog(path: Optional[Path]) -> None:
    global _CATALOG
    _CATALOG = Path(path) if path else (Path(os.environ["FORSHOR_RUST_CATALOG"]) if os.environ.get("FORSHOR_RUST_CATALOG") else None)


def entry_catalog_row(policy_id: str, verification: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """The overlay row for a PhaseProduct-board entry verified by ForShor-Rust (same rule as the hosted check), or None."""
    if not (_HEX40.match(policy_id) and isinstance(verification, dict) and verification.get("route") == "rust_v2"):
        return None
    sub = verification.get("canonicalSubmission")
    bill = (verification.get("bills") or {}).get("pp/1e-2")
    if not (isinstance(sub, dict) and sub.get("board") in ("pp", "full") and isinstance(sub.get("request"), dict)
            and sub["request"].get("mode") == "PhaseProduct" and isinstance(bill, dict) and "pp" in (verification.get("boards") or [])):
        return None
    request = sub["request"]
    submitted = {k: v for k, v in (sub.get("submitted") or {}).items() if k in ("submitted_phase_leaf", "submitted_primitive")}
    return {"id": policy_id, "route": "tree" if "tree" in request else "band", "digest": str(verification.get("digest", "")),
            "methods": {"adder": "sliced" if request.get("sliced_add") is True else "plain"}, "qualification": CATALOG_QUALIFICATION,
            "request": request, "submitted": submitted, "prices": {"pp": {"Q": bill.get("Q"), "T": bill.get("T")}}}


def fetch_entry_catalog(policy_id: str, fetch=None) -> Optional[Path]:
    """Write the overlay for `policy_id` from the public archive into the pack's cache; None when it cannot be built."""
    if not _HEX40.match(policy_id or ""):
        return None
    out = HERE / ".cache" / "pp-entry" / f"{policy_id}.json"
    if out.is_file():
        return out
    def _default(url: str) -> bytes:
        headers = {"Accept": "application/vnd.github.raw+json", "X-GitHub-Api-Version": "2022-11-28"}
        if os.environ.get("GH_TOKEN"):
            headers["Authorization"] = f"Bearer {os.environ['GH_TOKEN']}"
        with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=30) as resp:
            return resp.read()
    try:
        record = json.loads((fetch or _default)(f"{ARCHIVE_API}/results/policy-submissions/{policy_id}/verification.json?ref={ARCHIVE_REF}"))
    except (urllib.error.URLError, OSError, ValueError):
        return None
    row = entry_catalog_row(policy_id, record)
    if row is None:
        return None
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps([row], sort_keys=True) + "\n", encoding="utf-8")
    return out


def _run_forshor(binary: Path, raw: bytes, catalog: Optional[Path]):
    extra = ["--catalog", str(catalog)] if catalog is not None else []
    proc = subprocess.run([str(binary), "--clean", *extra], input=raw, capture_output=True, timeout=120)
    if proc.returncode != 0 and b"InvalidInput" in proc.stderr and catalog is None:
        # Fallback for binaries that do not accept `--clean`
        proc = subprocess.run([str(binary)], input=raw, capture_output=True, timeout=120)
    return proc


def _answers_unknown_head(proc) -> bool:
    try:
        lines = [ln for ln in proc.stdout.decode("utf-8", errors="replace").splitlines() if ln.strip()]
        reply = json.loads(lines[-1]) if lines else {}
    except ValueError:
        return False
    return isinstance(reply, dict) and (reply.get("reason") == "unknown_head" or (reply.get("refusal") or {}).get("reason") == "unknown_head")


def _forshor_reply(binary: Path, cli_payload: Dict[str, Any]) -> Dict[str, Any]:
    raw = (json.dumps(cli_payload, sort_keys=True, separators=(",", ":"), allow_nan=False) + "\n").encode("utf-8")
    proc = _run_forshor(binary, raw, _CATALOG)
    entry = cli_payload.get("phaseProductEntry") if isinstance(cli_payload, dict) else None
    if _CATALOG is None and isinstance(entry, str) and _answers_unknown_head(proc):
        # A design naming an entry published after this binary was built: give it the entry's row and ask again.
        overlay = fetch_entry_catalog(entry)
        if overlay is not None:
            proc = _run_forshor(binary, raw, overlay)
    if proc.returncode == 101 and _all_catalytic_steps_cut(cli_payload):
        # No catalytic step keeps a leaf under its max_leaf_bits (the hosted intake checks the leaf widths first).
        raise StarterError(CATALYTIC_CUTOFF_REFUSAL)
    if proc.returncode != 0:
        detail = proc.stderr.decode("utf-8", errors="replace").strip() or proc.stdout.decode("utf-8", errors="replace").strip()
        raise StarterError(f"ForShor-Rust exited {proc.returncode}: {detail}")
    lines = [ln for ln in proc.stdout.decode("utf-8", errors="replace").splitlines() if ln.strip()]
    if not lines:
        raise StarterError("ForShor-Rust produced no output")
    try:
        return json.loads(lines[-1])
    except json.JSONDecodeError as e:
        raise StarterError(f"ForShor-Rust returned invalid JSON: {e}") from None


_REQUIRED_PPB_RE = re.compile(r"required_ppb=(\d+)")


def _ledger_need_ppb(reply: Any) -> Optional[int]:
    """What a compose reply says the error ledger totals: an `error_limit` refusal's `required_ppb` (ForShor-Rust >=
    v1.1.0; the field, else the `required_ppb=<n>` in its sentence), or a priced reply's combined ceiling."""
    if not isinstance(reply, dict):
        return None
    ref = reply.get("refusal") if isinstance(reply.get("refusal"), dict) else {}
    if (reply.get("reason") or ref.get("reason")) == "error_limit":
        field = reply.get("required_ppb", ref.get("required_ppb"))
        if type(field) is int and field >= 0:
            return field
        found = _REQUIRED_PPB_RE.findall(str(reply.get("detail") or ref.get("detail") or ""))
        return int(found[0]) if len(set(found)) == 1 else None
    try:
        ceiling = reply["evaluations"][0]["instances"][0]["error"]["combined_ceiling_ppb"]
    except (KeyError, IndexError, TypeError):
        return None
    return ceiling if type(ceiling) is int else None


def invoke_forshor_eval(binary: Path, payload: Dict[str, Any]) -> Dict[str, Any]:
    cli_payload = build_cli_payload(payload)
    reply = _forshor_reply(binary, cli_payload)
    # The hosted intake's pool rule (`export_site_v2.price_compose_fitting_pool`): a pool the design did not declare is
    # re-fitted ONCE from what ForShor-Rust says the ledger needs, so this check prices what the board would publish.
    need = _ledger_need_ppb(reply) if isinstance(cli_payload, dict) and cli_payload.get("board") == "compose" else None
    if need is not None and "pool_ppb" not in payload and type(cli_payload.get("pool_ppb")) is int:
        target = _delta_to_pool_ppb(payload.get("delta", DEFAULT_DELTA_STR)) - 1
        if type(cli_payload.get("limit_ppb")) is int and cli_payload["limit_ppb"] >= 0:
            target = min(target, cli_payload["limit_ppb"])
        refitted = cli_payload["pool_ppb"] - (need - target)
        if need > target and refitted >= 1:
            print(f"note: ForShor-Rust says the error ledger needs {need} ppb ({need - target} ppb beyond the budget); hosted "
                  f"intake re-fits this design's derived pool_ppb from {cli_payload['pool_ppb']} to {refitted}, and so does "
                  "this check", file=sys.stderr)
            cli_payload = dict(cli_payload, pool_ppb=refitted)
            reply = _forshor_reply(binary, cli_payload)
    _check_error_ceiling(payload, cli_payload, reply)
    return reply


def _check_error_ceiling(payload: Dict[str, Any], cli_payload: Dict[str, Any], reply: Any) -> None:
    """ForShor-Rust's error ledger of a compose run must total strictly below delta / 2 (the hosted intake's exact rule)."""
    try:
        ceiling = reply["evaluations"][0]["instances"][0]["error"]["combined_ceiling_ppb"]
    except (KeyError, IndexError, TypeError):
        return
    cap = _delta_to_pool_ppb(payload.get("delta", DEFAULT_DELTA_STR))
    if type(ceiling) is not int:
        return
    # Exact (owner ruling 2026-12-26): the ledger's exact total (units of 10^-60, the triangle inequality over its items) is
    # strictly below delta / 2 (and within a declared limit_ppb), never above the whole-ppb ceiling it refines; a release
    # without an exact ledger is held to its whole-ppb ceiling. A derived pool was already re-fitted once (above).
    lim = cli_payload.get("limit_ppb") if isinstance(cli_payload, dict) else None
    lim = lim if type(lim) is int and lim >= 0 else None
    exact = reply["evaluations"][0]["instances"][0]["error"].get("exact")
    units = exact.get("total_units") if isinstance(exact, dict) else None
    if isinstance(units, str) and units.isdigit():
        if int(units) < cap * 10 ** 51 and int(units) <= ceiling * 10 ** 51 and (lim is None or int(units) <= lim * 10 ** 51):
            return
        shown = f"{int(units) / 10 ** 51:.6f}"
    elif ceiling < cap and (lim is None or ceiling <= lim):
        return
    else:
        shown = str(ceiling)
    raise StarterError(f"error_budget_exceeded: ForShor-Rust's error ledger totals {shown} ppb, not strictly below delta / 2 = "
                       f"{cap} ppb; lower the max_error values, the driver cuts or pool_ppb")


def invoke_forshor_seal(binary: Path, payload_bytes: bytes) -> bytes:
    proc = subprocess.run([str(binary), "--seal"], input=payload_bytes, capture_output=True, timeout=120)
    if proc.returncode != 0:
        detail = proc.stderr.decode("utf-8", errors="replace").strip() or proc.stdout.decode("utf-8", errors="replace").strip()
        raise StarterError(f"ForShor-Rust --seal failed (rc {proc.returncode}): {detail}")
    if not proc.stdout:
        raise StarterError("ForShor-Rust --seal produced an empty receipt")
    return proc.stdout


def invoke_forshor_verify(binary: Path, payload_bytes: bytes, receipt_path: Path) -> Dict[str, Any]:
    proc = subprocess.run([str(binary), "--verify", str(receipt_path)], input=payload_bytes, capture_output=True, timeout=120)
    out_txt = proc.stdout.decode("utf-8", errors="replace").strip()
    err_txt = proc.stderr.decode("utf-8", errors="replace").strip()
    if proc.returncode != 0:
        raise StarterError(f"ForShor-Rust --verify failed (rc {proc.returncode}): {out_txt or err_txt}")
    if out_txt == "MATCH":
        return {"verified": True, "format": "FS5", "output": "MATCH"}
    try:
        parsed = json.loads(out_txt)
        if isinstance(parsed, dict) and parsed.get("verified") is True:
            return parsed
    except json.JSONDecodeError:
        pass
    raise StarterError(f"ForShor-Rust --verify returned unexpected output: {out_txt!r}")


def _extract_rust_bill(reply: Dict[str, Any], label: str) -> Dict[str, Any]:
    if reply.get("ok") is not True:
        reason = reply.get("reason") or (reply.get("refusal") or {}).get("reason") or "refused"
        stage = reply.get("stage") or (reply.get("refusal") or {}).get("code") or "refused"
        detail = reply.get("detail") or (reply.get("refusal") or {}).get("detail")
        suffix = f" ({detail})" if detail else ""
        raise StarterError(f"{label}: ForShor-Rust refused at {stage}: {reason}{suffix}")
    bill = reply.get("bill")
    if isinstance(bill, dict) and "Q" in bill:
        raw_t = bill.get("T")
        if raw_t is None and bill.get("T_num") is not None and bill.get("T_den") is not None:
            raw_t = int(bill["T_num"]) / int(bill["T_den"])
        elif raw_t is None and bill.get("T_ceil") is not None:
            raw_t = float(bill["T_ceil"])
        if raw_t is None:
            raise StarterError(f"{label}: ForShor-Rust accepted ({reply.get('state')}) but bill has no T/T_num/T_ceil")
        q = int(bill["Q"])
        t = float(raw_t)
        return {
            "board": reply.get("board"),
            "state": reply.get("state"),
            "Q": q,
            "qubits": q,
            "T": t,
            "score": q * t,
            "T_kind": bill.get("T_kind") or bill.get("T_label") or "FIT",
            "rotations": bill.get("rotations"),
            "base_T": bill.get("base_T"),
            "delta": bill.get("delta", DEFAULT_DELTA_STR),
            "edition": reply.get("edition"),
            "profile": reply.get("profile"),
            "input_sha256": reply.get("input_sha256"),
            "binding_sha256": reply.get("binding_sha256"),
            "product": reply.get("product"),
            "resolved": reply.get("resolved"),
        }
    evals = reply.get("evaluations")
    if isinstance(evals, list) and evals and isinstance(evals[0], dict):
        insts = evals[0].get("instances")
        if isinstance(insts, list) and insts and isinstance(insts[0], dict):
            inst = insts[0]
            price = inst.get("price") or {}
            charges = inst.get("charges") or {}
            raw_t = price.get("T_model")
            if raw_t is None and charges.get("base_T") is not None:
                raw_t = float(int(charges["base_T"]))
            q = int(inst.get("Q_live", inst.get("Q", 0)))
            if q > 0 and raw_t is not None:
                t = float(raw_t)
                return {
                    "board": reply.get("board", "compose"),
                    "state": reply.get("state"),
                    "Q": q,
                    "Q_disjoint": int(inst.get("Q", q)),
                    "qubits": q,
                    "T": t,
                    "score": q * t,
                    "T_kind": price.get("aggregation") or price.get("kind") or "FIT",
                    "rotations": charges.get("rotations"),
                    "base_T": charges.get("base_T"),
                    "delta": DEFAULT_DELTA_STR,
                    "edition": reply.get("edition"),
                    "profile": reply.get("profile"),
                    "input_sha256": reply.get("input_sha256"),
                    "binding_sha256": reply.get("binding_sha256"),
                    "plan_sha256": reply.get("plan_sha256"),
                    "product": None,
                    "resolved": reply.get("plan"),
                }
    raise StarterError(
        f"{label}: ForShor-Rust accepted ({reply.get('state')}) but returned no bill (native_limit={reply.get('native_limit')!r})"
    )


def rust_price(
    path: Path,
    *,
    binary: Optional[Path] = None,
    binary_sha256: Optional[str] = None,
    pin_path: Optional[Path] = None,
    delta_str: Optional[str] = None,
    full: bool = True,
    ancilla_free: bool = False,
    semiclassical: bool = False,
) -> Dict[str, Any]:
    raw_bytes = Path(path).read_bytes()
    if len(raw_bytes) > MAX_SUBMISSION_BYTES:
        raise StarterError(f"E:parse-oversized: {path} exceeds 2 MiB ({len(raw_bytes):,} bytes)")
    # Peek first to see whether this is a native Submission/policy.json or a legacy table policy JSON
    try:
        peek = json.loads(raw_bytes.decode("utf-8"))
    except UnicodeDecodeError:
        raise StarterError(f"{path}: file must be UTF-8") from None
    except json.JSONDecodeError as e:
        raise StarterError(f"{path}: not valid JSON: {e.msg} (line {e.lineno})") from None

    bin_path, actual_bin_sha, pin = resolve_forshor_binary(binary, expected_sha256=binary_sha256, pin_path=pin_path)

    if is_native_submission_doc(peek):
        _, strict_doc = read_strict_submission_file(path)
        payload = validate_native_submission(strict_doc, allow_high_k=True, allow_experiment=True)
        if delta_str is not None and delta_str != DEFAULT_DELTA_STR:
            payload = {**payload, "delta": _check_delta_str(delta_str, "--delta")}
        primary_reply = invoke_forshor_eval(bin_path, payload)
        primary_bill = _extract_rust_bill(primary_reply, str(path))
        result: Dict[str, Any] = {
            "schema": RUST_PRICE_SCHEMA,
            "engine": FORSHOR_RUST_REPO,
            "epoch": pin.get("epoch", "forshor-rust-v1"),
            "binary_sha256": actual_bin_sha,
            "input": Path(path).name,
            "board": payload["board"],
            "n": N,
            "delta": payload.get("delta", DEFAULT_DELTA_STR),
            "result": primary_bill,
            "trust": RUST_TRUST,
        }
        req_p = payload.get("request") or {}
        standalone_only_pp = (
            req_p.get("scratch_negation") is True
            or req_p.get("exact_widths") is False
            or req_p.get("pp_modmul_score") is True
            or isinstance(req_p.get("overflow"), list)
            or any(k in req_p for k in ("forest", "trees", "widths", "operand_widths", "controlled", "control", "masked"))
            or any(k in req_p for k in ("tap_merge", "u4_merge", "cnot_taps", "cnot_mode", "external_borrow", "kick_form"))
        )
        if payload["board"] == "pp" and full and req_p.get("mode") == "PhaseProduct" and not standalone_only_pp:
            full_payload = {
                "board": "full",
                "experiment": True,
                "request": payload["request"],
                "submitted": payload.get("submitted", {}),
            }
            if "delta" in payload:
                full_payload["delta"] = payload["delta"]
            full_reply = invoke_forshor_eval(bin_path, full_payload)
            if full_reply.get("ok") is True and isinstance(full_reply.get("bill"), dict) and "Q" in full_reply["bill"]:
                result["full_run"] = _extract_rust_bill(full_reply, f"{path} (full)")
        return result

    # Legacy table policy JSON priced natively via ForShor-Rust
    keys = declared_width_keys(peek)
    native_board = "full" if semiclassical else None
    payload = table_json_to_native_submission(
        peek,
        board=native_board,
        ancilla_free=ancilla_free,
        semiclassical=semiclassical,
        experiment=semiclassical,
        delta=delta_str if (delta_str and delta_str != DEFAULT_DELTA_STR) else None,
    )
    primary_reply = invoke_forshor_eval(bin_path, payload)
    primary_bill = _extract_rust_bill(primary_reply, str(path))
    result = {
        "schema": RUST_PRICE_SCHEMA,
        "engine": FORSHOR_RUST_REPO,
        "epoch": pin.get("epoch", "forshor-rust-v1"),
        "binary_sha256": actual_bin_sha,
        "input": Path(path).name,
        "board": payload["board"],
        "n": N,
        "delta": payload.get("delta", DEFAULT_DELTA_STR),
        "declared_widths_ignored": keys,
        "widths_notice": IGNORED_WIDTHS_NOTICE.format(keys=", ".join(keys)) if keys else None,
        "result": primary_bill,
        "trust": RUST_TRUST,
    }
    if payload["board"] == "pp" and full:
        full_payload = {
            "board": "full",
            "experiment": True,
            "request": payload["request"],
            "submitted": payload.get("submitted", {}),
        }
        if "delta" in payload:
            full_payload["delta"] = payload["delta"]
        full_reply = invoke_forshor_eval(bin_path, full_payload)
        if full_reply.get("ok") is True and isinstance(full_reply.get("bill"), dict) and "Q" in full_reply["bill"]:
            result["full_run"] = _extract_rust_bill(full_reply, f"{path} (full)")
    return result


def rust_verify(
    path: Path,
    *,
    binary: Optional[Path] = None,
    binary_sha256: Optional[str] = None,
    pin_path: Optional[Path] = None,
    seal_out: Optional[Path] = None,
    receipt_in: Optional[Path] = None,
    hosted_strict: bool = False,
) -> Dict[str, Any]:
    if seal_out is not None and receipt_in is not None:
        raise StarterError("cannot pass both --seal and --receipt to verify")
    _, strict_doc = read_strict_submission_file(path)
    payload = validate_native_submission(strict_doc, allow_high_k=True, allow_experiment=not hosted_strict)
    cli_payload = build_cli_payload(payload)
    canon_bytes = canonical_submission_text(cli_payload, compact=True).encode("utf-8")
    bin_path, actual_bin_sha, pin = resolve_forshor_binary(binary, expected_sha256=binary_sha256, pin_path=pin_path)

    eval_reply = invoke_forshor_eval(bin_path, payload)
    bill = _extract_rust_bill(eval_reply, str(path))

    if receipt_in is not None:
        verify_info = invoke_forshor_verify(bin_path, canon_bytes, Path(receipt_in))
        receipt_sha = _sha256_file(Path(receipt_in))
        receipt_path_str = str(receipt_in)
    elif seal_out is not None:
        sealed = invoke_forshor_seal(bin_path, canon_bytes)
        out_p = Path(seal_out)
        out_p.write_bytes(sealed)
        verify_info = invoke_forshor_verify(bin_path, canon_bytes, out_p)
        receipt_sha = _sha256_bytes(sealed)
        receipt_path_str = str(out_p)
    else:
        with tempfile.TemporaryDirectory() as tmpdir:
            ephemeral = Path(tmpdir) / "ephemeral.fs5"
            sealed = invoke_forshor_seal(bin_path, canon_bytes)
            ephemeral.write_bytes(sealed)
            verify_info = invoke_forshor_verify(bin_path, canon_bytes, ephemeral)
            receipt_sha = _sha256_bytes(sealed)
            receipt_path_str = None

    return {
        "schema": RUST_VERIFY_SCHEMA,
        "engine": FORSHOR_RUST_REPO,
        "epoch": pin.get("epoch", "forshor-rust-v1"),
        "binary_sha256": actual_bin_sha,
        "input": Path(path).name,
        "input_sha256": _sha256_bytes(canon_bytes),
        "board": payload["board"],
        "verified": True,
        "cold_replay": verify_info,
        "receipt_sha256": receipt_sha,
        "receipt_path": receipt_path_str,
        "result": bill,
        "trust": RUST_TRUST,
    }


def show_rust_price(r: Dict[str, Any]) -> None:
    res = r["result"]
    print(f"{r['input']} (ForShor-Rust · board {r['board']} · n = {r['n']}, delta = {r['delta']})")
    print(f"  binary sha256  {r['binary_sha256'][:16]}...  edition {(res.get('edition') or '-')[:16]}...")
    if r.get("widths_notice"):
        print("  NOTICE  " + r["widths_notice"])
    print(f"  {r['board']:<18} T = {_t(res['T'])} ({res['T_kind']}), Q = {_f(res['Q'])} qubits, score Q x T = {res['score']:.6e}")
    if res.get("rotations") is not None:
        print(f"                     rotations {res['rotations']}, base_T {res.get('base_T')}")
    if "full_run" in r:
        fr = r["full_run"]
        print(f"  {'full order finding':<18} T = {_t(fr['T'])} ({fr['T_kind']}), Q = {_f(fr['Q'])} qubits, score Q x T = {fr['score']:.6e}")
    print("\n" + r["trust"])


def show_rust_verify(r: Dict[str, Any]) -> None:
    res = r["result"]
    print(f"VERIFIED {r['input']} (ForShor-Rust · board {r['board']})")
    print(f"  binary sha256   {r['binary_sha256']}")
    print(f"  input sha256    {r['input_sha256']}")
    print(f"  receipt sha256  {r['receipt_sha256']}" + (f" ({r['receipt_path']})" if r.get("receipt_path") else " (ephemeral cold replay)"))
    print(f"  cold replay     {r['cold_replay']}")
    print(f"  price           T = {_t(res['T'])} ({res['T_kind']}), Q = {_f(res['Q'])} qubits, score Q x T = {res['score']:.6e}")
    print("\n" + r["trust"])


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
    tt = _ensure_legacy_engine()["tt"]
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
    leg = _ensure_legacy_engine()
    tt = leg["tt"]
    check_table_options = leg["check_table_options"]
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


def ladder(P, n: int) -> List[Dict[str, Any]]:
    """Level by level: width, k, table id (archive id, DP id, KMY id, or "pasted"). As the site's frontier."""
    leg = _ensure_legacy_engine()
    lib, tt = leg["lib"], leg["tt"]
    origin = lib.table_origin()
    rows, w = [], n
    for T in tt.chain_for(P, n):
        rows.append({"width": w, "k": T.k, "table": origin.get(T.digest, "pasted"), "digest": T.digest[:12]})
        w = T.child_width(w, P.widths)
    rows.append({"width": w, "k": None, "table": "leaf", "digest": None})
    return rows


def ladder_str(rows) -> str:
    return " -> ".join(f"{r['width']}:{r['k'] if r['k'] else 'leaf'}" for r in rows)


def board_price(P, n: int, delta: float) -> Dict[str, Any]:
    leg = _ensure_legacy_engine()
    ts, xc, fr, tt = leg["ts"], leg["xc"], leg["fr"], leg["tt"]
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
        out["qubits_static_layout"] = 2 * int(n) + rx + rz
    return out


def full_price(P, n: int, delta: float, rule: Optional[str] = None) -> Dict[str, Any]:
    """The site's one full-run pricer (`site_engine.fullalg.price_full`)."""
    _ensure_legacy_engine()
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
    """Where `score` (Q x T) would stand among the pack's starting policies (`examples/board_snapshot.json`, delta = 0.01, n = 2048 only)."""
    if n != N or delta != DEFAULT_DELTA or not BOARD_SNAPSHOT.is_file():
        return None
    snap = json.loads(BOARD_SNAPSHOT.read_text())
    rows = snap["boards"].get(board) or []
    if not rows:
        return None
    ahead = sum(1 for r in rows if r["score"] <= score)
    return {"rank": ahead + 1, "of": len(rows) + 1, "best_score": min(r["score"] for r in rows), "snapshot": snap["built"],
            "note": "against the pack's starting policies only (examples/board_snapshot.json), not the live board; the page shows the live board"}


def price_policy(P, n: int, delta: float, full: bool) -> Dict[str, Any]:
    leg = _ensure_legacy_engine()
    xc, tt = leg["xc"], leg["tt"]
    try:
        xc.to_l2q(P)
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
    site_model = _ensure_legacy_engine()["SITE_MODEL_VERSION"] if ENGINE.is_dir() else "forshor-rust-v1"
    return {"site_model": site_model,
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


def policy_from_doc(doc: Dict[str, Any], name: str = "forshor-policy"):
    tt = _ensure_legacy_engine()["tt"]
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
    if source is None:
        return
    _ensure_legacy_engine()
    from scripts.ci.policy_source import declared_leaf
    try:
        leaf = declared_leaf(source)
    except ValueError as error:
        raise StarterError(f"{path}: {error}") from None
    if leaf is not None:
        raise StarterError(f"{path}: submittedPhaseLeaf is declared, and this pack's local pricing does not price a "
                           "PhaseProduct leaf (it would price the file without it). Check the file with `./forshor check` "
                           "and read its price on the boards")
    import intake_v2
    try:
        intake_v2.check_full_run_binding(source, doc)
    except intake_v2.Refused as error:
        raise StarterError(f"{path}: {error.reason}") from None


def forshor_doc(path: Path, delta: Optional[float] = None, source_path: Optional[Path] = None) -> Dict[str, Any]:
    leg = _ensure_legacy_engine()
    xc, check_coherent_export = leg["xc"], leg["check_coherent_export"]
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
    rule = fa.doc_width_rule(doc)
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
    _ensure_legacy_engine()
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
    _ensure_legacy_engine()
    import intake_v2
    from policy_options import check_measured_full_run_export
    from export_v2 import epoch, full_run_design, mapping, pricing, readout_overlay, readout_qft_overlay
    from export_v2 import engine as rules_engine
    from export_v2.canon import epoch_of

    deltas = _measured_deltas(delta)
    try:
        if intake_v2.PRIMITIVE_KEY in doc:
            raise ValueError(intake_v2.PRIMITIVE_EXPORT_REFUSAL)
        if "submitted_phase_leaf" in doc:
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
def submission_policy(path: Path):
    _, pols = load(path)
    if len(pols) != 1:
        raise StarterError(f"{path}: expected one policy, found {len(pols)}")
    policy = pols[0]
    if len(policy.bands) > 256:
        raise StarterError(f"{path}: a submission may contain at most 256 bands; found {len(policy.bands)}")
    for band in policy.bands:
        if not 2 <= band.table.k <= 8:
            raise StarterError(f"{path}: band at threshold {band.threshold} has k = {band.table.k}; submissions take 2 <= k <= 8")
    return policy


def lean_input(path: Path) -> Dict[str, Any]:
    P = submission_policy(path)
    return {"name": str(P.name)[:200], "mode": P.mode,
            "bands": [{"threshold": b["threshold"], "k": b["k"], "point_order": b["point_order"], "operations": b["operations"]}
                      for b in P.to_json()["bands"]]}


def ancilla_free_provider(policy):
    leg = _ensure_legacy_engine()
    xc, tt = leg["xc"], leg["tt"]
    from export_v2.shave_provider import ShavedProvider, ShavedPTPProvider
    try:
        xc.to_l2q(policy)
        return ShavedProvider(policy) if policy.mode == tt.PAIR else ShavedPTPProvider(policy)
    except (TypeError, ValueError) as error:
        raise StarterError(f"cannot lower this policy without overflow wires: {error}") from error


def ancilla_free_price(path: Path, n: int, delta: float, full: bool, *, semiclassical: bool = False) -> dict:
    leg = _ensure_legacy_engine()
    tt = leg["tt"]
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
    """Legacy transition helper: emit `TableGeneration/Submission/Policy.lean` from a table policy JSON."""
    leg = _ensure_legacy_engine()
    tt = leg["tt"]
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
        ancilla_free_provider(policy)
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
    if r.get("schema") == RUST_PRICE_SCHEMA:
        show_rust_price(r)
        return
    if r.get("schema") == RUST_VERIFY_SCHEMA:
        show_rust_verify(r)
        return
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


def rust_example_list() -> List[Dict[str, Any]]:
    return json.loads((EXAMPLES / "examples_rust.json").read_text())["examples"]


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
RUST_IGNORED_IN_CHECK = ("trust", "binary_sha256", "edition", "profile", "receipt_sha256", "receipt_path")


def rust_examples(
    check: bool,
    write: bool = False,
    *,
    binary: Optional[Path] = None,
    binary_sha256: Optional[str] = None,
    pin_path: Optional[Path] = None,
) -> int:
    bad = 0
    for e in rust_example_list():
        p = (EXAMPLES / e["file"]).resolve()
        r = rust_verify(p, binary=binary, binary_sha256=binary_sha256, pin_path=pin_path)
        exp_dir = EXAMPLES / "expected_rust"
        exp_path = exp_dir / e["expected"]
        if write:
            exp_dir.mkdir(exist_ok=True)
            exp_path.write_text(json.dumps(r, indent=1, sort_keys=True) + "\n", encoding="utf-8")
        show_rust_verify(r)
        if check:
            if exp_path.is_file():
                want = json.loads(exp_path.read_text(encoding="utf-8"))
                clean = lambda d: {
                    k: ({rk: rv for rk, rv in v.items() if rk not in ("edition", "profile")} if k == "result" and isinstance(v, dict) else v)
                    for k, v in d.items()
                    if k not in RUST_IGNORED_IN_CHECK
                }
                diff = _close(clean(r), clean(want))
                print(f"  => {'MATCHES' if not diff else 'DIFFERS FROM'} examples/expected_rust/{e['expected']}")
                for d in diff[:20]:
                    print("     " + d)
                bad += bool(diff)
            else:
                ok = r.get("verified") is True and r["result"]["Q"] > 0 and r["result"]["T"] > 0
                print(f"  => {'MATCHES' if ok else 'DIFFERS FROM'} live ForShor-Rust cold-replay check")
                bad += not ok
        print("-" * 100)
    if check:
        print("every example matches its pinned output" if not bad else f"{bad} example(s) differ")
    return 1 if bad else 0


def examples(
    check: bool,
    write: bool = False,
    *,
    use_rust: bool = False,
    binary: Optional[Path] = None,
    binary_sha256: Optional[str] = None,
    pin_path: Optional[Path] = None,
) -> int:
    if use_rust:
        return rust_examples(check, write, binary=binary, binary_sha256=binary_sha256, pin_path=pin_path)
    bad = 0
    for e in example_list():
        r = run_example(e)
        if write:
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
        Path(out).write_text(text, encoding="utf-8")
        print(f"wrote {out}", file=sys.stderr)
    else:
        sys.stdout.write(text)


def _add_rust_binary_args(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--binary", type=Path, help="path to a local ForShor-Rust `forshor` binary (overrides FORSHOR_RUST_BIN / pin auto-fetch)")
    parser.add_argument("--binary-sha256", help="expected 64-hex SHA-256 of the ForShor-Rust binary (fail-closed)")
    parser.add_argument("--pin", type=Path, help="path to forshor-rust.pin.json (default: pack's forshor-rust.pin.json)")
    parser.add_argument("--catalog", type=Path, help="ForShor-Rust --catalog overlay for the PhaseProduct entry a design names "
                        "(default: FORSHOR_RUST_CATALOG, else read from the public archive when the binary does not know the entry)")


def _parse_delta_arg(raw: Optional[str]) -> Tuple[Optional[float], Optional[str]]:
    if raw is None:
        return None, None
    if len(raw) > 80 or any(ch.isspace() for ch in raw):
        raise StarterError(f"delta must be in [1e-60, 1) with len <= 80; got {raw!r}")
    if raw in DELTA_PRESETS or RATIONAL_RE.fullmatch(raw):
        try:
            if "/" not in raw:
                fval = float(raw)
            else:
                num_s, den_s = raw.split("/", 1)
                if len(num_s) > 128 or len(den_s) > 128:
                    raise StarterError(f"delta must be in [1e-60, 1); got {raw!r}")
                fval = int(num_s) / int(den_s)
        except (ValueError, ZeroDivisionError, OverflowError):
            raise StarterError(f"delta must be in [1e-60, 1); got {raw!r}") from None
        if not (math.isfinite(fval) and 1e-60 <= fval < 1):
            raise StarterError("delta must be in [1e-60, 1)")
        return fval, raw
    try:
        fval = float(raw)
    except ValueError:
        raise StarterError(f"delta must be in [1e-60, 1); got {raw!r}") from None
    if not (math.isfinite(fval) and 1e-60 <= fval < 1):
        raise StarterError("delta must be in [1e-60, 1)")
    return fval, raw


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)

    a0 = sub.add_parser("emit", help="validate and canonicalize a native Submission/policy.json (fail-closed)")
    a0.add_argument("input", type=Path, help="input Submission/policy.json (or table JSON with --from-table)")
    a0.add_argument("--out", help="write canonical Submission/policy.json here (default: stdout)")
    a0.add_argument("--compact", action="store_true", help="emit compact single-line canonical JSON")
    a0.add_argument("--hosted", action="store_true", help="refuse local-only `'experiment': true`")
    a0.add_argument("--allow-high-k", action="store_true", help="deprecated no-op (native ForShor-Rust supports 2 <= k <= 64 by default)")
    a0.add_argument("--from-table", action="store_true", help="convert a legacy table policy JSON into native Submission/policy.json")
    a0.add_argument("--board", choices=("pp", "ptp", "full", "compose"), help="target board when using --from-table")
    a0.add_argument("--ancilla-free", action="store_true", help="set overflow='shave' when using --from-table")
    a0.add_argument("--sliced-add", action="store_true", help="set sliced_add=true when using --from-table")
    a0.add_argument("--adder", choices=ADDER_CHOICES, default=None,
                    help="adder circuit of every addition when using --from-table (cuccaro, the default, or gidney)")
    a0.add_argument("--semiclassical", action="store_true", help="set submitted_readout='semiclassical' when using --from-table --board full")
    a0.add_argument("--phase-product-entry", help="40 lowercase hex PP submission ID when using --from-table --board full")
    a0.add_argument("--experiment", action="store_true", help="set experiment=true when using --from-table --board full")
    a0.add_argument("--delta", type=str, default=None, help="optional error budget string (e.g. '1e-2', '3e-4', '1/100')")

    a1 = sub.add_parser("price", help="price a native Submission/policy.json or table policy via ForShor-Rust (or --legacy-compat)")
    a1.add_argument("policy", type=Path)
    a1.add_argument("--n", type=int, default=N)
    a1.add_argument("--delta", type=str, default=None)
    a1.add_argument("--no-full", action="store_true", help="skip the full order-finding run (PP)")
    a1.add_argument("--json", help="also write the result as JSON here")
    a1.add_argument("--legacy-compat", action="store_true", help="use the vendored Epoch ab1f8887b1b50e56 Python/Qualtran engine")
    _add_rust_binary_args(a1)

    av = sub.add_parser("verify", help="validate, evaluate, seal, and cold-verify Submission/policy.json via ForShor-Rust")
    av.add_argument("submission", type=Path, help="native Submission/policy.json to verify")
    av.add_argument("--seal", type=Path, help="write sealed FS5 receipt here and immediately cold-verify it")
    av.add_argument("--receipt", type=Path, help="cold-verify against an existing FS5 receipt file")
    av.add_argument("--hosted", action="store_true", help="refuse local-only `'experiment': true`")
    av.add_argument("--json", help="also write the verification receipt JSON here")
    _add_rust_binary_args(av)

    a2 = sub.add_parser("forshor-doc", help="[LEGACY COMPAT] price a Lean ForShor printed policy.json")
    a2.add_argument("doc", type=Path)
    a2.add_argument("--delta", type=float, default=None,
                    help="default 0.01; a semiclassical readout prices all four of the boards' deltas unless one is given")
    a2.add_argument("--source", type=Path, help="your Policy.lean: check that the export's full-run design is the one the file declares")
    a2.add_argument("--json")

    a3 = sub.add_parser("template", help="[LEGACY COMPAT] write legacy Policy.lean from table policy JSON (use `emit` for native Submission/policy.json)")
    a3.add_argument("policy", type=Path)
    a3.add_argument("--out")
    a3.add_argument("--legacy-lean", action="store_true", help="explicitly select legacy Policy.lean transition output")
    for command in (a1, a3):
        command.add_argument("--ancilla-free", action="store_true",
                             help="use plain internal borrowing (.shave) for one banded PP or PTP policy")
        command.add_argument("--semiclassical", action="store_true",
                             help="select measured full order finding for --ancilla-free PhaseProduct")
    a3.add_argument("--phase-product-entry", help="matching PhaseProduct board entry, required for --semiclassical")
    g3 = a3.add_mutually_exclusive_group()
    g3.add_argument("--lib", choices=("ForShor",), help="ForShor's Lean library name (ForShor; the only one at the pinned commit)")
    g3.add_argument("--forshor", type=Path, help="your ForShor checkout; the library name is read off it")

    a4 = sub.add_parser("lean-input", help="[LEGACY COMPAT] write legacy Lean policy-check input JSON")
    a4.add_argument("policy", type=Path)
    a4.add_argument("--out")

    a5 = sub.add_parser("examples", help="run shipped examples (--check: compare with pinned outputs)")
    a5.add_argument("--check", action="store_true")
    a5.add_argument("--write-expected", action="store_true", help=argparse.SUPPRESS)
    a5.add_argument("--legacy-compat", action="store_true", help="run the legacy Epoch ab1f8887b1b50e56 Python/Qualtran examples")
    _add_rust_binary_args(a5)

    a = ap.parse_args(argv)
    set_catalog(getattr(a, "catalog", None))
    try:
        if a.cmd == "emit":
            if a.from_table:
                doc = read_json(a.input)
                canon = table_json_to_native_submission(
                    doc,
                    board=a.board,
                    ancilla_free=a.ancilla_free,
                    sliced_add=a.sliced_add,
                    adder=a.adder,
                    semiclassical=a.semiclassical,
                    phase_product_entry=a.phase_product_entry,
                    experiment=a.experiment,
                    delta=a.delta,
                )
            else:
                _, parsed = read_strict_submission_file(a.input)
                if a.delta is not None:
                    if not isinstance(parsed, dict):
                        raise StarterError("Submission/policy.json must be a JSON object")
                    parsed = {**parsed, "delta": a.delta}
                canon = validate_native_submission(parsed, allow_high_k=a.allow_high_k, allow_experiment=not a.hosted)
            text = canonical_submission_text(canon, compact=a.compact)
            _emit(text, a.out)
            if a.out:
                digest = _sha256_bytes(canonical_submission_text(canon, compact=True).encode("utf-8"))
                print(f"input_sha256: {digest}", file=sys.stderr)
            return 0

        if a.cmd == "verify":
            r = rust_verify(
                a.submission,
                binary=a.binary,
                binary_sha256=a.binary_sha256,
                pin_path=a.pin,
                seal_out=a.seal,
                receipt_in=a.receipt,
                hosted_strict=a.hosted,
            )
            show(r)
            if a.json:
                _emit(r, a.json)
            return 0

        if a.cmd == "forshor-doc":
            if a.delta is not None and not (math.isfinite(a.delta) and 1e-60 <= a.delta < 1):
                raise StarterError("delta must be in [1e-60, 1)")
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

        if a.cmd == "price":
            delta_float, delta_str = _parse_delta_arg(a.delta)
            if delta_float is None:
                delta_float = DEFAULT_DELTA
            if not (math.isfinite(delta_float) and 1e-60 <= delta_float < 1):
                raise StarterError("delta must be in [1e-60, 1)")
            if not 16 <= a.n <= 1 << 15:
                raise StarterError("n must be in [16, 32768]")
            if a.semiclassical and not a.ancilla_free:
                raise StarterError("--semiclassical requires --ancilla-free")

            # Dispatch: explicit --legacy-compat -> legacy; explicit binary or native JSON or absent engine/ -> ForShor-Rust
            explicit_rust = (a.binary is not None) or bool(os.environ.get("FORSHOR_RUST_BIN"))
            if a.legacy_compat and explicit_rust:
                raise StarterError("cannot combine --legacy-compat with --binary / FORSHOR_RUST_BIN")
            peek_native = False
            if not a.legacy_compat and a.policy.is_file():
                try:
                    peek_native = is_native_submission_doc(json.loads(a.policy.read_text(encoding="utf-8")))
                except Exception:  # noqa: BLE001
                    peek_native = False
            use_rust = (not a.legacy_compat) and (explicit_rust or peek_native or not ENGINE.is_dir())

            if use_rust:
                r = rust_price(
                    a.policy,
                    binary=a.binary,
                    binary_sha256=a.binary_sha256,
                    pin_path=a.pin,
                    delta_str=delta_str,
                    full=not a.no_full,
                    ancilla_free=a.ancilla_free,
                    semiclassical=a.semiclassical,
                )
            elif a.ancilla_free:
                r = ancilla_free_price(a.policy, a.n, delta_float, full=not a.no_full, semiclassical=a.semiclassical)
            else:
                r = price(a.policy, a.n, delta_float, full=not a.no_full)
            show(r)
            if a.json:
                _emit(r, a.json)
        elif a.cmd == "template":
            _emit(template(a.policy, a.lib, a.forshor, sliced_add=True, ancilla_free=a.ancilla_free,
                           semiclassical=a.semiclassical, phase_product_entry=a.phase_product_entry), a.out)
        elif a.cmd == "lean-input":
            _emit(lean_input(a.policy), a.out)
        elif a.cmd == "examples":
            explicit_rust = (a.binary is not None) or bool(os.environ.get("FORSHOR_RUST_BIN"))
            if a.legacy_compat and explicit_rust:
                raise StarterError("cannot combine --legacy-compat with --binary / FORSHOR_RUST_BIN")
            use_rust = (not a.legacy_compat) and (explicit_rust or not ENGINE.is_dir())
            return examples(
                a.check,
                a.write_expected,
                use_rust=use_rust,
                binary=a.binary,
                binary_sha256=a.binary_sha256,
                pin_path=a.pin,
            )
    except StarterError as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
