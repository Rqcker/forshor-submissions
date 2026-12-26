#!/usr/bin/env python3
"""ForShor-Rust intake: `--verify-only` and `--publish-from` with strict JSON validation,
signed seals, Qualtran IR cross-check, optional `summary.tex` binding, append-only archiving,
and recoverable v2/v2.1 publication.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
from fractions import Fraction
import hashlib
import hmac
import json
import math
import os
from pathlib import Path
import re
import subprocess
import sys
from typing import Any, Callable, Dict, List, Optional, Tuple

sys.dont_write_bytecode = True

HERE = Path(__file__).resolve().parent
EVAL_DIR = HERE.parent
REPO_ROOT = EVAL_DIR.parent
for _p in (str(HERE), str(EVAL_DIR), str(REPO_ROOT / "scripts" / "ci")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import archive_policy  # noqa: E402
import epoch_rust  # noqa: E402
import export_site_v2  # noqa: E402
import legacy_lean_bridge  # noqa: E402
import publish_v2  # noqa: E402
import qualtran_crosscheck  # noqa: E402
import summary_tex  # noqa: E402

VERIFICATION_SCHEMA = "forshor.rust-policy-verification/v1"
SUBMISSION_SCHEMA = "forshor-rust.submission/v1"
MAX_SUBMISSION_BYTES = 2 * 1024 * 1024  # 2 MiB strict cap
MAX_POLICY_BANDS = 4096  # Native ForShor-Rust band cap (legacy Policy.lean stays 256 in evaluation/intake_v2.py)
MIN_ARITY = 2
MAX_ARITY = 64  # Native ForShor-Rust Toom-Cook arity cap across both bands and trees
MAX_COMBINED_BAND_OPS = 262_144
MAX_SHIFT = 4096
MAX_POINT_CHARS = 310
MAX_POINT_BITS = 1024
_I128_MIN = -(1 << 127)
_I128_MAX = (1 << 127) - 1
_BILLION = 1_000_000_000

# Pinned 2048-bit challenge reference instance (matches ForShor-Rust native_kicks/src/internal_ctrl.rs).
_PINNED_MODULUS_2048_HEX = (
    "9d07bee21f9556cc2f65685c896c833c653dd8ac68daaab5853b54bf62e92cfb"
    "22f65a2a989b5427d7af795a40cba79e4539567cc010e3505e0b0c8ebbc967ea"
    "e5e507739c1b22467f8525138aa97cd11273714b1bcd311a4df3c63d6eb0e5f7"
    "f775d2541d70f52c55beda6d11057c8d75116b5ad29503b9270e159039430dff"
    "546cf9f6fa33e4698b4b7ef9313cdfec29caae7a8d165eb03bdda329ea985a9c"
    "47ca4b8eb03e7b7c3d68799ec6f98f7651f8d501c9327208e95229cd0863604a"
    "4ce866c4d447fb9b5f3beb5bea23c781e37b48c27b2db088106d178b65c5be69"
    "ead57085a37e0d4c6dc89279211de5b98ee2c9eee8a09a82c74e6093c9a2f51b"
)
_PINNED_BASE_2048_HEX = (
    "448cafb4216627dd0f8d0faefa43d318a85e1a2fd5cde418b2052b0e0f640387"
    "0ca485430b71dfdf6d661b2c1e4ae7ae1c22139122ef21610462725b06858fe0"
    "3450b6b7a8f84bb7a635a281be99bc18ce175155466575453d546bb4b854a038"
    "a082e11930103f444de39aa635af8fb82eed13834c291a64502e603c6ad64ac9"
    "6f35e7f2ef8cc738bcba4e131b17ccaa083de33288625bb3e08b21476dea2002"
    "6dcdda79134194545a522203d4b13ee097c8d50f95af5769ac3067d8fecb8b43"
    "04860ffbc8984fd34eb15893f2b187ce7a7e245b574a0d010e36128421f12d80"
    "2b63f5f10144ac9506b13f3ae520bbcf4b2b564137a2636079ba188077494d7c"
)
PINNED_MODULUS_2048_DEC = str(int(_PINNED_MODULUS_2048_HEX, 16))
PINNED_BASE_2048_DEC = str(int(_PINNED_BASE_2048_HEX, 16))

_HEX40_RE = re.compile(r"^[0-9a-f]{40}$")
_HEX64_RE = re.compile(r"^[0-9a-f]{64}$")
_MAX_ERROR_RE = re.compile(r"^([1-9][0-9]*)e-([1-9][0-9]*)$")
_RATIONAL_RE = re.compile(r"^([1-9][0-9]*)/([1-9][0-9]*)$")
_MODULE_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,48}$")
_POS_DEC_RE = re.compile(r"^[1-9][0-9]{0,1233}$")
DELTA_PRESETS = ("1e-2", "3e-4", "1e-4", "1e-6")

# Participant-facing refusal sentences (stable codes first). A refusal is reported as `Rejected: <sentence>`.
PP_ENTRY_MISSING_REFUSAL = (
    'phase_product_entry_missing: a board "compose" submission is an order-finding design and must name the PhaseProduct board entry it builds on; add "phaseProductEntry": "<40 lowercase hex>", the submission id (pull request head commit) of an entry published on the PhaseProduct (pp) board, any participant\'s entry, your own included'
)

A2Z_REFUSAL = (
    "ptp_squarer_a2z_refused: ptp_squarer_a2z builds an A^2 Z squarer circuit, which is not the circuit any board scores "
    "(PhaseTripleProduct multiplies three registers A, B and Z); remove ptp_squarer_a2z"
)
# adaptive_b3 is a ForShor-Rust primitive selector, never a leaf: the pinned binary's leaf menus refuse it on every board
# (`leaf_not_offered`; `leaf_selector` in board "compose") and neither product board prices the primitive. Refused by name
# wherever a leaf is declared; the site contract and builder check (`ADAPTIVE_B3_LEAF_REFUSAL`) print the same sentence.
ADAPTIVE_B3_LEAF_REFUSAL = (
    'adaptive_b3_not_a_leaf: adaptive_b3 is not a leaf; ForShor-Rust offers adaptive-b3 only as a primitive selector (backend "adaptive-b3"), '
    "which every board prices as a primitive; remove the adaptive_b3 leaf and choose a leaf the board offers: "
    "rotations, uniform, hwp or load_free_leaf_p on any board, signed_product or cma off the PhaseTripleProduct board"
)
# The quotient_stream multiplier topology (`"quotient_stream"`, `"quotientStream"`, a `{"topology": "quotient_stream"}` object
# and every `quotient-*` profile, which all route to ForShor-Rust's quotient-stream assembly) is offered only while CI runs
# a release that prices it by the verified lowering (`epoch_rust.quotient_stream_priced`, ForShor-Rust v1.0.2 on); under any
# other release it is refused by name before any work, with this sentence (the site contract prints the same one).
QUOTIENT_STREAM_REFUSAL = (
    'quotient_stream_unavailable: the quotient_stream multiplier topology and its quotient-* profiles are not offered by the ForShor-Rust '
    'release this check runs, which does not price them by their verified lowering (v1.0.2 and later do); '
    'use the reference multiplier (omit "multiplier" or set it to "reference")'
)
# The split_step_compare multiplier topology (`"split_step_compare"`, `"splitCompare"`, a `{"topology": "split_step_compare"}`
# object and its `split-*` profiles, camelCase forms included) is priced outside ForShor-Rust's `refinement::check`, so the
# six refinement checks never cover its price: refused by name before any work until it is routed through that check
# (RULE-283). The starter pack, the exporter, the site contract and the builder check print the same sentence.
SPLIT_STEP_COMPARE_REFUSAL = (
    "split_step_compare_not_offered: the split_step_compare multiplier topology and its split-* profiles are not offered on any board "
    "until ForShor-Rust prices them through its refinement check; "
    'use the reference multiplier (omit "multiplier" or set it to "reference")'
)
# The adaptive-b3 primitive RANKS on every board whose circuit ForShor-Rust builds: the PhaseProduct and
# PhaseTripleProduct boards price it at the pinned atlas's expected T over the leaf's probe sites (rounded up once),
# and so does an order-finding design. The row states that the count is an expectation (`T_kind: "expected"`), so a
# reader of the ranked T knows which kind of number it got; it is not held off the board for being one.
# A catalytic step's `max_leaf_bits` keeps the PhaseProduct leaves with lx + lz <= max_leaf_bits. A design whose every
# catalytic step keeps no leaf at the board's sizes selects no catalytic leaf at all: refused before it is priced
# (`export_site_v2.catalytic_cutoff_keeps_no_leaf`). The starter pack prints the same sentence.
CATALYTIC_CUTOFF_REFUSAL = (
    "catalytic_cutoff_keeps_no_leaf: a catalytic step keeps only the PhaseProduct leaves whose bit width lx + lz is at most its max_leaf_bits, "
    "and at the board's sizes no catalytic step of this design keeps a leaf; raise max_leaf_bits on a step to at least the bit width "
    "lx + lz of its narrowest leaf, or omit max_leaf_bits"
)
# A compose design names one PhaseProduct-board entry, and the publisher checks its default module against that entry.
# Every module it uses therefore runs the default module's PhaseProduct tables; a module may differ only in its per-step
# recursion tree, kernel and leaf options (tree, sliced_add, scratch_negation, adder, leaf_method, max_error, max_leaf_bits,
# rest), which are part of the design. The starter pack prints the same sentence.
COMPOSE_MODULE_PROGRAM_REFUSAL = (
    "compose_module_program_differs: every module of a compose design runs the PhaseProduct program of its default module, "
    "the PhaseProduct-board entry it names (the same mode, bands, overflow, exact_widths and other product options); a module "
    "may differ only in its tree, sliced_add, scratch_negation, adder and its leaf options (leaf_method, max_error, max_leaf_bits, "
    "rest); "
    "give every module the default module's program"
)
# The keys of a compose module that are its per-step kernel and leaf options; every other key is its PhaseProduct program.
# `adder` is a pricing choice of the evaluation (ForShor-Rust binds a module to its PhaseProduct entry without it).
COMPOSE_KERNEL_KEYS = frozenset({"tree", "sliced_add", "scratch_negation", "adder", "leaf_method", "max_error", "max_leaf_bits",
                                 "rest"})
# Every Toom addition is ONE adder circuit, named per request: "cuccaro" (the default) or "gidney"
# (`export_site_v2.ADDER_CHOICES`, ForShor-Rust >= v1.1.0). The ancilla-free kernel (overflow "shave") adds with its own
# Toffoli-level Cuccaro halves and a borrowed carry: Gidney's adder holds e-1 clean ancillas, which that construction does
# not have, so it is refused there instead of being silently priced as Cuccaro. The starter pack prints the same sentence.
SHAVE_ADDER_REFUSAL = (
    "shave_options: cannot combine shave and adder \"gidney\": the ancilla-free product (overflow \"shave\") adds with its own "
    "Toffoli-level Cuccaro halves and a borrowed carry, and Gidney's adder holds e-1 clean ancillas that an ancilla-free "
    "construction does not have; remove adder or set it to \"cuccaro\", or set overflow to \"grow\""
)
# The PhaseProduct and PhaseTripleProduct boards score operands of n = 2048 bits each: `widths` / `operand_widths` are
# accepted only at exactly the board's value (`widths_refusal`). The starter pack and the site contract print the same sentence.
BOARD_OPERAND_WIDTH = 2048
WIDTHS_NOT_BOARD = "widths_not_board"
# Merged controlled taps are not offered: the published ancilla-free construction has one controlled tap per site
# (`tapMerging: false`). The starter pack and the builder check print the same sentence.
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
    "tap_merge_not_offered: merged controlled taps (tap_merge or u4_merge set to true) are not offered on any board; the published "
    "ancilla-free construction has one controlled tap per site (tapMerging false); remove tap_merge and u4_merge or set them to false"
)
NOT_PRICED_CODE = "not_priced"
# Result states that carry no complete price: never verified, archived or published.
UNPRICED_STATES = frozenset({"needs_derivation", "archived_reference"})

ALLOWED_BOARDS = frozenset({"pp", "ptp", "full", "compose"})
WRAPPER_ONLY_KEYS = frozenset({"schema", "title", "legacyCompat"})
ALLOWED_TOP_KEYS_PRODUCT = frozenset({
    "schema",
    "board",
    "request",
    "submitted",
    "title",
    "legacyCompat",
    "delta",
})
ALLOWED_TOP_KEYS_FULL = ALLOWED_TOP_KEYS_PRODUCT | frozenset({
    "phaseProductEntry",
    "experiment",
    "power_order",
    "multiplier",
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
})
ALLOWED_TOP_KEYS_COMPOSE = frozenset({
    "schema",
    "title",
    "legacyCompat",
    "delta",
    "phaseProductEntry",
    "experiment",
    "board",
    "contract_version",
    "modules",
    "use",
    "readout",
    "power_order",
    "iqft",
    "parity_iqft",
    "synthesis",
    "pool_ppb",
    "shares_ppb",
    "limit_ppb",
    "sizes",
    "plan_sha256",
    "comparator",
    "multiplier",
    "mlowgate",
    "transforms",
    "fourier",
    "preparations",
    "primitive",
    "leaf",
    "provider",
    "disabled_providers",
})
ALLOWED_TOP_KEYS = ALLOWED_TOP_KEYS_FULL | ALLOWED_TOP_KEYS_COMPOSE
COMPOSE_CONTRACT_REQUIRED_KEYS = frozenset({
    "comparator",
    "multiplier",
    "mlowgate",
    "preparations",
    "transforms",
    "fourier",
    "primitive",
    "leaf",
    "provider",
    "disabled_providers",
})
ALLOWED_REQUEST_KEYS = frozenset({
    "mode",
    "bands",
    "tree",
    "forest",
    "trees",
    "exact_widths",
    "scratch_negation",
    "sliced_add",
    "adder",
    "overflow",
    "slice_policy",
    "phase_product",
    "child",
    "controlled",
    "control",
    "masked",
    "widths",
    "operand_widths",
    "tap_merge",
    "u4_merge",
    "cnot_taps",
    "cnot_mode",
    "external_borrow",
    "kick_form",
    "pp_modmul_score",
    "ptp_squarer_a2z",
})
ALLOWED_MODULE_OVERLAY_KEYS = frozenset({"leaf_method", "max_error", "max_leaf_bits", "rest"})
ALLOWED_BAND_KEYS = frozenset({"threshold", "k", "points", "ops", "inv_cert"})
REQUIRED_BAND_KEYS = frozenset({"threshold", "k", "points", "ops"})
ALLOWED_INV_CERT_KEYS = frozenset({"inv_t_flat", "scale_d"})
ALLOWED_SLICE_POLICY_KEYS = frozenset({
    "name",
    "mode",
    "bands",
    "tree",
    "exact_widths",
    "scratch_negation",
    "sliced_add",
    "overflow",
})
ALLOWED_SUBMITTED_KEYS = frozenset({
    "submitted_readout",
    "submitted_comparator",
    "submitted_hybrid_step3",
    "submitted_scaled_catalytic_route",
    "submitted_hybrid_approx_ct",
    "submitted_full_run",
    "submitted_phase_leaf",
    "submitted_primitive",
    "submitted_aqft_driver",
})
ALLOWED_SUBMITTED_KEYS_PRODUCT = frozenset({
    "submitted_readout",
    "submitted_phase_leaf",
    "submitted_primitive",
})
ALLOWED_LEGACY_COMPAT_KEYS = frozenset({"sourceFormat", "leanSha256", "namespace"})

SYNTHESIS_METHODS = frozenset({"ross_selinger", "fallback", "mixed_fallback", "direct"})
QFT_FAMILIES = frozenset({"data", "work", "scratch", "comparator", "exponent"})
PHASE_STEPS = frozenset({"step1", "step2", "step4", "step5"})
HYBRID_CUT_SLOTS = frozenset({"t1", "t2", "t5", "wide", "carry", "accum", "low"})
HYBRID_COMPARATOR_SLOTS = frozenset({"wide", "carry", "accum", "low"})
AQFT_ROLES = frozenset({"work", "dataCarry", "scratch"})
COMPOSE_BODY_SITES = ("step1", "step5", "step2", "step4", "data", "work", "scratch")
KNOWN_PROVIDERS = frozenset({"baseline_phase_arith", "ext_phase_arith"})

MULTIPLIER_TAG_TO_TOPO: Dict[str, Tuple[str, str]] = {
    "reference": ("reference", "reference"),
    "quotient_stream": ("quotient_stream", "quotient_stream"),
    "quotientStream": ("quotient_stream", "quotient_stream"),
    "quotient-exact": ("quotient_stream", "quotient-exact"),
    "quotientExact": ("quotient_stream", "quotient-exact"),
    "quotient-catalytic": ("quotient_stream", "quotient-catalytic"),
    "quotientCatalytic": ("quotient_stream", "quotient-catalytic"),
    "quotient-banded-data-catalytic-work": ("quotient_stream", "quotient-banded-data-catalytic-work"),
    "quotientBandedDataCatalyticWork": ("quotient_stream", "quotient-banded-data-catalytic-work"),
    "quotient-fallback-data-catalytic-work": ("quotient_stream", "quotient-fallback-data-catalytic-work"),
    "quotientFallbackDataCatalyticWork": ("quotient_stream", "quotient-fallback-data-catalytic-work"),
    "quotient-step2-fallback": ("quotient_stream", "quotient-step2-fallback"),
    "quotientStep2Fallback": ("quotient_stream", "quotient-step2-fallback"),
    "split_step_compare": ("split_step_compare", "split_step_compare"),
    "splitCompare": ("split_step_compare", "split_step_compare"),
    "split-step4-kicks": ("split_step_compare", "split-step4-kicks"),
    "splitStep4Kicks": ("split_step_compare", "split-step4-kicks"),
    "split-step2-fallback-step4-kicks": ("split_step_compare", "split-step2-fallback-step4-kicks"),
    "splitStep2FallbackStep4Kicks": ("split_step_compare", "split-step2-fallback-step4-kicks"),
}
HRS_SCALED_ROUTES = frozenset({
    "A", "inPlaceMultiply",
    "B-Y", "leafY",
    "B-ext", "extendedHalf",
    "B-pp", "partialProductKicks",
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


class Superseded(RuntimeError):
    """The pull request moved on to a newer commit while this result was being published: not published, and not a verdict."""


class StrictSubmissionError(ValueError):
    """Fail-closed error on malformed, non-strict, or oversized submission JSON."""


def _no_floats(token: str) -> Any:
    raise StrictSubmissionError(f"floating-point JSON numbers are forbidden (got {token!r}); use exact integers or rational strings")


def _no_constants(token: str) -> Any:
    raise StrictSubmissionError(f"non-finite JSON constant {token!r} is forbidden")


def _no_duplicate_keys(pairs: List[Tuple[str, Any]]) -> Dict[str, Any]:
    out: Dict[str, Any] = {}
    for k, v in pairs:
        if k == "$serde_json::private::Number" or k.startswith("$serde_json::private::"):
            raise StrictSubmissionError(f"reserved serde private token key {k!r} is forbidden")
        if k in out:
            raise StrictSubmissionError(f"duplicate JSON object key {k!r} is forbidden")
        out[k] = v
    return out


def _check_delta_str(val: Any, field: str) -> str:
    if not isinstance(val, str):
        raise StrictSubmissionError(f"{field} must be a string (e.g. '1e-2'), never a float")
    if not val or len(val) > 80 or any(ch.isspace() for ch in val):
        raise StrictSubmissionError(
            f"{field}: invalid delta {val!r} (expected non-empty string with len <= 80 and no whitespace)"
        )
    if val in DELTA_PRESETS:
        return val
    m_rat = _RATIONAL_RE.fullmatch(val)
    if m_rat:
        num_s, den_s = m_rat.group(1), m_rat.group(2)
        if len(num_s) <= 128 and len(den_s) <= 128 and int(num_s) < int(den_s):
            return val
    m_dec = _MAX_ERROR_RE.fullmatch(val)
    if m_dec:
        coeff, scale_s = m_dec.group(1), m_dec.group(2)
        if len(coeff) <= 128 and len(scale_s) <= 128:
            scale = int(scale_s)
            if 1 <= scale <= 60 and int(coeff) < 10 ** scale:
                return val
    raise StrictSubmissionError(
        f"{field}: unsupported delta {val!r}; use one of {', '.join(DELTA_PRESETS)}, '<units>e-<scale>' (scale <= 60), or a rational 'p/q' (len <= 80)"
    )


DELTA_NOT_PRESET_CODE = "delta_not_preset"


def _check_declared_delta(val: Any, field: str) -> str:
    """A submission's declared `delta`: one of the boards' presets (the boards show exactly these). An exact spelling of a
    preset's value ("1/100", "10e-3") is that preset; any other value is refused, never accepted and silently ignored."""
    val = _check_delta_str(val, field)
    if val in DELTA_PRESETS:
        return val
    exact = _delta_to_fraction(val)
    for preset in DELTA_PRESETS:
        if _delta_to_fraction(preset) == exact:
            return preset
    raise StrictSubmissionError(
        f"{DELTA_NOT_PRESET_CODE}: {field} {val!r} is not one of the boards' error budgets; declare one of "
        f"{', '.join(DELTA_PRESETS)} (or omit it for 1e-2). Every design is priced and published at those presets only"
    )


def _require_strict_int(val: Any, field: str) -> int:
    if type(val) is not int:
        raise StrictSubmissionError(f"{field} must be an integer (got {type(val).__name__}: {val!r})")
    return val


def _require_strict_bool(val: Any, field: str) -> bool:
    if type(val) is not bool:
        raise StrictSubmissionError(f"{field} must be a boolean (got {type(val).__name__}: {val!r})")
    return val


def _delta_to_fraction(val: str) -> Fraction:
    m_rat = _RATIONAL_RE.fullmatch(val)
    if m_rat:
        return Fraction(int(m_rat.group(1)), int(m_rat.group(2)))
    m_dec = _MAX_ERROR_RE.fullmatch(val)
    if m_dec:
        return Fraction(int(m_dec.group(1)), 10 ** int(m_dec.group(2)))
    raise StrictSubmissionError(f"unsupported delta {val!r}")


def _delta_to_pool_ppb(delta: str) -> int:
    frac = _delta_to_fraction(delta)
    pool = frac * Fraction(_BILLION, 2)
    ppb = int(pool)
    if ppb <= 0 or ppb >= _BILLION:
        raise StrictSubmissionError(f"delta {delta!r} maps to out-of-range pool_ppb {ppb}")
    return ppb


def _check_canonical_max_error(val: Any, field: str) -> str:
    if not isinstance(val, str):
        raise StrictSubmissionError(f"{field}: max_error must be a canonical decimal string (e.g. '25e-5'), never a float")
    if len(val) > 80:
        raise StrictSubmissionError(f"{field}: max_error {val!r} exceeds 80-character limit")
    m = _MAX_ERROR_RE.fullmatch(val)
    if not m:
        raise StrictSubmissionError(f"{field}: max_error {val!r} must match <units>e-<scale>")
    coeff, scale_s = m.group(1), m.group(2)
    if len(coeff) > 128 or len(scale_s) > 128:
        raise StrictSubmissionError(f"{field}: max_error {val!r} exceeds 128-digit limit")
    scale = int(scale_s)
    if not (1 <= scale <= 60):
        raise StrictSubmissionError(
            f"{field}: noncanonical or out-of-range max_error {val!r} "
            "(no trailing zeros on mantissa, 0 < units < 10^scale, scale <= 60)"
        )
    units = int(coeff)
    if coeff.endswith("0") or units >= 10 ** scale:
        raise StrictSubmissionError(
            f"{field}: noncanonical or out-of-range max_error {val!r} "
            "(no trailing zeros on mantissa, 0 < units < 10^scale, scale <= 60)"
        )
    return val


def _check_keys(obj: Any, allowed: frozenset, where: str) -> Dict[str, Any]:
    if not isinstance(obj, dict):
        raise StrictSubmissionError(f"{where} must be an object")
    unknown = sorted(set(obj.keys()) - allowed)
    if unknown:
        raise StrictSubmissionError(f"{where} contains unknown key(s): {unknown}")
    return obj


def _parse_positive_int_like(val: Any, field: str) -> int:
    if type(val) is int:
        if val <= 0 or len(str(val)) > 1234:
            raise StrictSubmissionError(f"{field} must be a positive integer")
        return val
    if isinstance(val, str) and _POS_DEC_RE.fullmatch(val):
        return int(val)
    raise StrictSubmissionError(f"{field} must be a positive integer or canonical decimal string")


def _validate_tree_wire(tree: Any, bands: List[Dict[str, Any]], *, mode: str = "PhaseProduct", where: str = "request.tree") -> List[int]:
    if not isinstance(tree, list) or not tree:
        raise StrictSubmissionError(f"{where} must be a non-empty integer array")
    if len(tree) > 1_000_000:
        raise StrictSubmissionError(f"{where} exceeds 1,000,000 tokens")
    for idx, x in enumerate(tree):
        v = _require_strict_int(x, f"{where}[{idx}]")
        if v < 0:
            raise StrictSubmissionError(f"{where}[{idx}] must be >= 0")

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
                raise StrictSubmissionError(f"{where} node header is truncated")
            b_idx, m_cnt = tree[pos + 1], tree[pos + 2]
            if b_idx < 0 or b_idx >= len(bands):
                raise StrictSubmissionError(f"{where} node band index {b_idx} out of range 0..{len(bands) - 1}")
            k = bands[b_idx]["k"]
            expected = (3 * k - 2) if mode == "PhaseTripleProduct" else (2 * k - 1)
            if m_cnt != expected:
                raise StrictSubmissionError(f"{where} node child count {m_cnt} != {expected} for {mode} k={k}")
            pos += 3
            pending = pending - 1 + m_cnt
        else:
            raise StrictSubmissionError(f"{where} invalid tag {tag} at index {pos}")

    if pending > 0:
        raise StrictSubmissionError(f"{where} is truncated")
    if pos != n:
        raise StrictSubmissionError(f"{where} has trailing tokens starting at index {pos}")
    return list(tree)


def _validate_point(pt: Any, where: str) -> List[Any]:
    if not isinstance(pt, list) or len(pt) != 2:
        raise StrictSubmissionError(f"{where} must be a 2-element [reciprocal_bool, int] pair")
    rec = _require_strict_bool(pt[0], f"{where}[0]")
    val = _require_strict_int(pt[1], f"{where}[1]")
    if val.bit_length() > MAX_POINT_BITS or len(str(val)) > MAX_POINT_CHARS:
        raise StrictSubmissionError(
            f"{where}[1]: evaluation point exceeds {MAX_POINT_BITS}-bit / {MAX_POINT_CHARS}-char limit"
        )
    return [rec, val]


def _validate_op(op: Any, k: int, where: str) -> List[int]:
    if not isinstance(op, list) or len(op) < 2:
        raise StrictSubmissionError(f"{where} must be a non-empty integer opcode array")
    ints = [_require_strict_int(x, f"{where}[{i}]") for i, x in enumerate(op)]
    code = ints[0]
    if code in (0, 1):  # shiftL, shiftR: [code, dst, shift]
        if len(ints) != 3 or not (0 <= ints[1] < k) or not (0 <= ints[2] <= MAX_SHIFT):
            raise StrictSubmissionError(f"{where} invalid shift op {ints!r} (shift must be in 0..{MAX_SHIFT})")
    elif code == 2:  # negate: [2, dst]
        if len(ints) != 2 or not (0 <= ints[1] < k):
            raise StrictSubmissionError(f"{where} invalid negate op {ints!r}")
    elif code == 3:  # addScaled: [3, dst, src, neg(0|1), shift]
        if (
            len(ints) != 5
            or not (0 <= ints[1] < k)
            or not (0 <= ints[2] < k)
            or ints[1] == ints[2]
            or ints[3] not in (0, 1)
            or not (0 <= ints[4] <= MAX_SHIFT)
        ):
            raise StrictSubmissionError(f"{where} invalid addScaled op {ints!r} (shift must be in 0..{MAX_SHIFT})")
    elif code == 4:  # phaseProduct: [4, reg]
        if len(ints) != 2 or not (0 <= ints[1] < k):
            raise StrictSubmissionError(f"{where} invalid phaseProduct op {ints!r}")
    else:
        raise StrictSubmissionError(f"{where} unknown opcode {code}")
    return ints


def _validate_inv_cert(cert: Any, dim: int, where: str) -> Dict[str, Any]:
    obj = _check_keys(cert, ALLOWED_INV_CERT_KEYS, where)
    missing = sorted(ALLOWED_INV_CERT_KEYS - set(obj.keys()))
    if missing:
        raise StrictSubmissionError(f"{where}: inv_cert missing required key(s): {missing}")
    scale_d = _require_strict_int(obj["scale_d"], f"{where}.scale_d")
    if scale_d == 0 or not (_I128_MIN <= scale_d <= _I128_MAX):
        raise StrictSubmissionError(f"{where}.scale_d: inv_cert requires non-zero i128 integer scale_d")
    flat = obj["inv_t_flat"]
    expected_len = dim * dim
    if not isinstance(flat, list) or len(flat) != expected_len:
        raise StrictSubmissionError(
            f"{where}.inv_t_flat: inv_cert expects {expected_len} entries ({dim}x{dim}), got {len(flat) if isinstance(flat, list) else type(flat).__name__}"
        )
    norm_flat: List[int] = []
    for i, entry in enumerate(flat):
        v = _require_strict_int(entry, f"{where}.inv_t_flat[{i}]")
        if not (_I128_MIN <= v <= _I128_MAX):
            raise StrictSubmissionError(f"{where}.inv_t_flat[{i}]: inv_cert entry out of i128 range")
        norm_flat.append(v)
    return {"inv_t_flat": norm_flat, "scale_d": scale_d}


def parse_strict_submission_json(raw: bytes, *, allow_experiment: bool = True) -> Dict[str, Any]:
    """Parse and strictly validate raw UTF-8 `Submission/policy.json` bytes.

    Rejects:
      - payloads > 2 MiB (`MAX_SUBMISSION_BYTES`) or empty payloads
      - invalid UTF-8
      - floating-point literals, `NaN`, `Infinity`
      - duplicate object keys at any nesting depth
      - unknown keys at any object depth
      - malformed bands, non-descending thresholds, out-of-range `k`, invalid points/ops/trees/inv_cert
      - all principled conflict refusals (`sliced_options`, `shave_options`, `measure_under_control`,
        `seed_not_fresh`, `comparator_multiplier_conflict`, `quotient_has_no_scratch`,
        `ptp_squarer_unequal_ab`, `noncausal_feedback_order`, `measured_has_no_iqft`, etc.)
    """
    if not isinstance(raw, (bytes, bytearray)):
        raise StrictSubmissionError("raw submission input must be bytes")
    if len(raw) > MAX_SUBMISSION_BYTES:
        raise StrictSubmissionError(
            f"submission JSON is {len(raw):,} bytes; limit is {MAX_SUBMISSION_BYTES:,} bytes (2 MiB)"
        )
    if len(raw) == 0 or not raw.strip():
        raise StrictSubmissionError("submission JSON is empty")
    try:
        text = bytes(raw).decode("utf-8")
    except UnicodeDecodeError as err:
        raise StrictSubmissionError(f"submission JSON is not valid UTF-8 (offset {err.start})") from err

    try:
        doc = json.loads(
            text,
            parse_float=_no_floats,
            parse_constant=_no_constants,
            object_pairs_hook=_no_duplicate_keys,
        )
    except StrictSubmissionError:
        raise
    except ValueError as err:
        raise StrictSubmissionError(f"invalid JSON syntax: {err}") from err

    return validate_submission_doc(doc, allow_experiment=allow_experiment)


def _validate_tree_collection(val: Any, bands: List[Dict[str, Any]], field: str, *, mode: str = "PhaseProduct") -> Any:
    if isinstance(val, list):
        if not (1 <= len(val) <= 64):
            raise StrictSubmissionError(f"{field} must contain 1 to 64 trees")
        return [_validate_tree_wire(item, bands, mode=mode, where=f"{field}[{i}]") for i, item in enumerate(val)]
    if isinstance(val, dict):
        if not (1 <= len(val) <= 64):
            raise StrictSubmissionError(f"{field} must contain 1 to 64 named trees")
        out: Dict[str, Any] = {}
        for k, item in val.items():
            if not isinstance(k, str) or not k.strip():
                raise StrictSubmissionError(f"{field} keys must be non-empty strings")
            out[k] = _validate_tree_wire(item, bands, mode=mode, where=f"{field}.{k}")
        return out
    raise StrictSubmissionError(f"{field} must be a list or object of trees")


def _validate_kick_form(val: Any, where: str) -> Tuple[Any, bool]:
    """Validate `request.kick_form`; returns `(normalized_value, is_active)`."""
    if type(val) is bool:
        return val, val
    if isinstance(val, str):
        if val in ("none", "off"):
            return val, False
        if val in ("b2u", "cnot_kick", "uniform", "b2r", "b3"):
            return val, True
        raise StrictSubmissionError(f"{where}: invalid_kick_form {val!r}")
    if isinstance(val, dict):
        obj = _check_keys(val, frozenset({"form", "mstar"}), where)
        form = obj.get("form")
        if form not in ("none", "b2u", "b2r", "b3"):
            raise StrictSubmissionError(f"{where}.form: invalid_kick_form {form!r}")
        if "mstar" in obj:
            if form != "b2r":
                raise StrictSubmissionError(f"{where}: invalid_kick_form (mstar only allowed for form 'b2r')")
            ms = _require_strict_int(obj["mstar"], f"{where}.mstar")
            if ms < 0:
                raise StrictSubmissionError(f"{where}.mstar must be >= 0")
            return {"form": "b2r", "mstar": ms}, True
        return {"form": form}, (form != "none")
    raise StrictSubmissionError(f"{where}: invalid_kick_form {val!r}")


def _validate_slice_policy_obj(sp: Any, where: str) -> Any:
    if isinstance(sp, str):
        if not sp.strip():
            raise StrictSubmissionError(f"{where} must be a non-empty string or SlicePolicy object")
        return sp
    obj = _check_keys(sp, ALLOWED_SLICE_POLICY_KEYS, where)
    if "name" in obj and (not isinstance(obj["name"], str) or not obj["name"].strip()):
        raise StrictSubmissionError(f"{where}.name must be a non-empty string")
    if "mode" in obj and obj["mode"] != "PhaseProduct":
        raise StrictSubmissionError(f"{where}.mode: slice_policy_mode requires 'PhaseProduct'")
    if obj.get("exact_widths") is False or obj.get("scratch_negation") is True or obj.get("sliced_add") is True:
        raise StrictSubmissionError(f"{where}: slice_policy_options forbids exact_widths=false, scratch_negation=true, or sliced_add=true")
    for bk in ("exact_widths", "scratch_negation", "sliced_add"):
        if bk in obj:
            _require_strict_bool(obj[bk], f"{where}.{bk}")
    if "overflow" in obj and obj["overflow"] not in ("grow", "shave"):
        raise StrictSubmissionError(f"{where}.overflow must be 'grow' or 'shave'")
    raw_bands = obj.get("bands")
    if not isinstance(raw_bands, list) or not (1 <= len(raw_bands) <= MAX_POLICY_BANDS):
        raise StrictSubmissionError(f"{where}.bands must contain 1 to {MAX_POLICY_BANDS} bands")
    norm_bands = _validate_bands(raw_bands, "PhaseProduct", f"{where}.bands")
    out = dict(obj)
    out["bands"] = norm_bands
    if "tree" in obj:
        out["tree"] = _validate_tree_wire(obj["tree"], norm_bands, mode="PhaseProduct", where=f"{where}.tree")
    return out


def _validate_bands(raw_bands: List[Any], mode: str, where: str) -> List[Dict[str, Any]]:
    norm_bands: List[Dict[str, Any]] = []
    prev_t: Optional[int] = None
    total_ops = 0
    for idx, b in enumerate(raw_bands):
        b_where = f"{where}[{idx}]"
        if not isinstance(b, dict):
            raise StrictSubmissionError(f"{b_where} must be an object")
        unknown_b = sorted(set(b.keys()) - ALLOWED_BAND_KEYS)
        if unknown_b:
            raise StrictSubmissionError(f"{b_where} contains unknown key(s): {unknown_b}")
        missing_b = sorted(REQUIRED_BAND_KEYS - set(b.keys()))
        if missing_b:
            raise StrictSubmissionError(f"{b_where} missing required key(s): {missing_b}")
        threshold = _require_strict_int(b["threshold"], f"{b_where}.threshold")
        if threshold < 0:
            raise StrictSubmissionError(f"{b_where}.threshold must be >= 0")
        if prev_t is not None and threshold >= prev_t:
            raise StrictSubmissionError(
                f"{where} thresholds must strictly decrease ({threshold} after {prev_t})"
            )
        prev_t = threshold
        k = _require_strict_int(b["k"], f"{b_where}.k")
        if not (MIN_ARITY <= k <= MAX_ARITY):
            raise StrictSubmissionError(f"{b_where}.k={k} out of range {MIN_ARITY}..{MAX_ARITY}")
        pts = b["points"]
        if not isinstance(pts, list) or not pts:
            raise StrictSubmissionError(f"{b_where}.points must be a non-empty list")
        expected_pts = (3 * k - 2) if mode == "PhaseTripleProduct" else (2 * k - 1)
        if len(pts) != expected_pts:
            raise StrictSubmissionError(
                f"{b_where}.points length {len(pts)} != expected {expected_pts} for {mode} k={k}"
            )
        norm_pts: List[List[Any]] = []
        seen_pts = set()
        for j, p in enumerate(pts):
            np = _validate_point(p, f"{b_where}.points[{j}]")
            norm_key = (np[0] and abs(np[1]) != 1, np[1])
            if norm_key in seen_pts:
                raise StrictSubmissionError(f"{b_where}.points[{j}]: duplicate evaluation point {np!r}")
            seen_pts.add(norm_key)
            norm_pts.append(np)
        ops = b["ops"]
        if not isinstance(ops, list) or not (1 <= len(ops) <= 65536):
            raise StrictSubmissionError(f"{b_where}.ops must contain 1 to 65536 operations")
        total_ops += len(ops)
        if total_ops > MAX_COMBINED_BAND_OPS:
            raise StrictSubmissionError(
                f"{where}: combined ops count {total_ops} exceeds limit {MAX_COMBINED_BAND_OPS}"
            )
        norm_ops = [_validate_op(op, k, f"{b_where}.ops[{j}]") for j, op in enumerate(ops)]
        pp_cnt = sum(1 for op in norm_ops if op[0] == 4)
        if pp_cnt != expected_pts:
            raise StrictSubmissionError(
                f"{b_where}.ops has {pp_cnt} phaseProduct checkpoint(s), expected {expected_pts}"
            )
        band_out: Dict[str, Any] = {"threshold": threshold, "k": k, "points": norm_pts, "ops": norm_ops}
        if "inv_cert" in b:
            band_out["inv_cert"] = _validate_inv_cert(b["inv_cert"], expected_pts, f"{b_where}.inv_cert")
        norm_bands.append(band_out)
    return norm_bands


def _validate_request_object(
    req: Any,
    *,
    expected_mode: Optional[str] = None,
    allow_module_overlays: bool = False,
    where: str = "request",
) -> Dict[str, Any]:
    if not isinstance(req, dict):
        raise StrictSubmissionError(f"{where} must be an object")
    allowed = ALLOWED_REQUEST_KEYS | (ALLOWED_MODULE_OVERLAY_KEYS if allow_module_overlays else frozenset())
    unknown_req = sorted(set(req.keys()) - allowed)
    if unknown_req:
        raise StrictSubmissionError(f"{where} contains unknown key(s): {unknown_req}")

    mode = req.get("mode")
    if mode not in ("PhaseProduct", "PhaseTripleProduct"):
        raise StrictSubmissionError(f"{where}.mode must be 'PhaseProduct' or 'PhaseTripleProduct' (got {mode!r})")
    if expected_mode is not None and mode != expected_mode:
        raise StrictSubmissionError(f"board disagrees with {where}.mode {mode!r} (expected {expected_mode!r})")
    triple = mode == "PhaseTripleProduct"

    raw_bands = req.get("bands")
    if not isinstance(raw_bands, list) or not (1 <= len(raw_bands) <= MAX_POLICY_BANDS):
        raise StrictSubmissionError(f"{where}.bands must contain 1 to {MAX_POLICY_BANDS} bands")
    norm_bands = _validate_bands(raw_bands, mode, f"{where}.bands")

    exact_widths = _require_strict_bool(req.get("exact_widths", True), f"{where}.exact_widths")
    scratch_negation = _require_strict_bool(req.get("scratch_negation", False), f"{where}.scratch_negation")
    sliced_add = _require_strict_bool(req.get("sliced_add", False), f"{where}.sliced_add")
    adder = req.get("adder", export_site_v2.DEFAULT_ADDER)
    if not isinstance(adder, str) or adder not in export_site_v2.ADDER_CHOICES:
        raise StrictSubmissionError(export_site_v2.adder_refusal(adder, f"{where}.adder"))
    overflow = req.get("overflow", "grow")
    if isinstance(overflow, str):
        if overflow not in ("grow", "shave"):
            raise StrictSubmissionError(f"{where}.overflow must be 'grow' or 'shave' (got {overflow!r})")
        any_shave = overflow == "shave"
        all_grow = overflow == "grow"
        mixed_overflow = False
    elif isinstance(overflow, list) and 1 <= len(overflow) <= 65536 and all(isinstance(x, str) and x in ("grow", "shave") for x in overflow):
        overflow = list(overflow)
        any_shave = "shave" in overflow
        all_grow = all(x == "grow" for x in overflow)
        mixed_overflow = True
    else:
        raise StrictSubmissionError(f"{where}.overflow must be 'grow', 'shave', or non-empty list of them (got {overflow!r})")

    # Principled product-stage refusals (100% parity with forshor_product/src/extended.rs).
    if scratch_negation and sliced_add:
        raise StrictSubmissionError("sliced_options: cannot combine sliced_add and scratch_negation")
    if any_shave and sliced_add:
        raise StrictSubmissionError("shave_options: cannot combine shave and sliced_add")
    if any_shave and scratch_negation:
        raise StrictSubmissionError("shave_options: cannot combine shave and scratch_negation")
    if any_shave and not exact_widths:
        raise StrictSubmissionError("shave_options: shave requires exact_widths = true")
    if any_shave and adder != export_site_v2.DEFAULT_ADDER:
        raise StrictSubmissionError(SHAVE_ADDER_REFUSAL)

    pp_modmul_score = _require_strict_bool(req.get("pp_modmul_score", False), f"{where}.pp_modmul_score")
    if pp_modmul_score and triple:
        raise StrictSubmissionError("pp_modmul_requires_pp: pp_modmul_score is only allowed on PhaseProduct")

    # An A^2 Z squarer is a different circuit from every board's circuit: refused on every board and in every module.
    if _require_strict_bool(req.get("ptp_squarer_a2z", False), f"{where}.ptp_squarer_a2z"):
        raise StrictSubmissionError(A2Z_REFUSAL)

    norm_req: Dict[str, Any] = {
        "mode": mode,
        "bands": norm_bands,
        "exact_widths": exact_widths,
        "scratch_negation": scratch_negation,
        "overflow": overflow,
    }
    if sliced_add:
        norm_req["sliced_add"] = True
    if adder != export_site_v2.DEFAULT_ADDER:
        # Like every option at its default, an explicit "cuccaro" is the omitted field: one design, one canonical form.
        norm_req["adder"] = adder
    if pp_modmul_score:
        norm_req["pp_modmul_score"] = True

    if mode == "PhaseTripleProduct" and any(k in req for k in ("tree", "forest", "trees")):
        raise StrictSubmissionError(
            f"ptp_tree_refused: {where}: a PhaseTripleProduct policy is priced from its bands; ForShor-Rust takes a recursion "
            "tree (tree, forest or trees) on PhaseProduct policies only; remove the tree and give the bands"
        )
    if "tree" in req:
        t_val = req["tree"]
        if isinstance(t_val, list) and t_val and isinstance(t_val[0], list):
            norm_req["tree"] = _validate_tree_collection(t_val, norm_bands, f"{where}.tree", mode=mode)
        else:
            norm_req["tree"] = _validate_tree_wire(t_val, norm_bands, mode=mode, where=f"{where}.tree")
    if "forest" in req:
        norm_req["forest"] = _validate_tree_collection(req["forest"], norm_bands, f"{where}.forest", mode=mode)
    if "trees" in req:
        norm_req["trees"] = _validate_tree_collection(req["trees"], norm_bands, f"{where}.trees", mode=mode)

    for sp_key in ("slice_policy", "phase_product", "child"):
        if sp_key in req:
            norm_req[sp_key] = _validate_slice_policy_obj(req[sp_key], f"{where}.{sp_key}")

    controlled = _require_strict_bool(req.get("controlled", False), f"{where}.controlled")
    masked = _require_strict_bool(req.get("masked", False), f"{where}.masked")
    if controlled:
        norm_req["controlled"] = True
    if masked:
        norm_req["masked"] = True
    if "control" in req:
        ctrl = _require_strict_int(req["control"], f"{where}.control")
        if ctrl < 0 or ctrl > 64 or ((controlled or masked) and ctrl == 0):
            raise StrictSubmissionError(f"{where}.control: invalid control wire count {ctrl}")
        norm_req["control"] = ctrl

    if "widths" in req and "operand_widths" in req:
        raise StrictSubmissionError(f"{where}: cannot specify both 'widths' and 'operand_widths'")
    for w_key in ("widths", "operand_widths"):
        if w_key in req:
            ws = req[w_key]
            want_len = 3 if triple else 2
            if not isinstance(ws, list) or len(ws) != want_len:
                raise StrictSubmissionError(f"{where}.{w_key}: expected {want_len} operand widths for {mode}")
            norm_ws = []
            for j, wv in enumerate(ws):
                wi = _require_strict_int(wv, f"{where}.{w_key}[{j}]")
                if not (1 <= wi <= 65536):
                    raise StrictSubmissionError(f"{where}.{w_key}[{j}]: width {wi} out of range 1..65536")
                norm_ws.append(wi)
            if norm_ws != [BOARD_OPERAND_WIDTH] * want_len:
                raise StrictSubmissionError(widths_refusal(f"{where}.{w_key}", norm_ws, mode))
            norm_req[w_key] = norm_ws

    # Ancilla-free node options.
    tap_m = _require_strict_bool(req["tap_merge"], f"{where}.tap_merge") if "tap_merge" in req else None
    u4_m = _require_strict_bool(req["u4_merge"], f"{where}.u4_merge") if "u4_merge" in req else None
    if tap_m is not None and u4_m is not None and tap_m != u4_m:
        raise StrictSubmissionError(f"{where}: conflicting_tap_merge between tap_merge and u4_merge")
    if tap_m or u4_m:
        raise StrictSubmissionError(TAP_MERGE_REFUSAL)
    if tap_m is not None:
        norm_req["tap_merge"] = tap_m
    if u4_m is not None:
        norm_req["u4_merge"] = u4_m

    cnot_t = _require_strict_bool(req["cnot_taps"], f"{where}.cnot_taps") if "cnot_taps" in req else None
    cnot_m_bool: Optional[bool] = None
    if "cnot_mode" in req:
        cm = req["cnot_mode"]
        if type(cm) is bool:
            cnot_m_bool = cm
        elif cm in ("ccp", "cnot"):
            cnot_m_bool = cm == "cnot"
        else:
            raise StrictSubmissionError(f"{where}.cnot_mode: expected bool, 'ccp', or 'cnot'")
        norm_req["cnot_mode"] = cm
    if cnot_t is not None and cnot_m_bool is not None and cnot_t != cnot_m_bool:
        raise StrictSubmissionError(f"{where}: conflicting_cnot_taps between cnot_taps and cnot_mode")
    if cnot_t is not None:
        norm_req["cnot_taps"] = cnot_t

    ext_borrow_active = False
    if "external_borrow" in req:
        eb = req["external_borrow"]
        if type(eb) is bool:
            ext_borrow_active = eb
        elif eb in ("internal", "external"):
            ext_borrow_active = eb == "external"
        else:
            raise StrictSubmissionError(f"{where}.external_borrow: expected bool, 'internal', or 'external'")
        norm_req["external_borrow"] = eb

    kick_active = False
    if "kick_form" in req:
        norm_kf, kick_active = _validate_kick_form(req["kick_form"], f"{where}.kick_form")
        norm_req["kick_form"] = norm_kf

    af_active = bool(tap_m or u4_m or cnot_t or cnot_m_bool or ext_borrow_active or kick_active)
    if all_grow and af_active:
        raise StrictSubmissionError(f"{where}: shave_node_options cannot be enabled on grow-only overflow")
    if mixed_overflow and kick_active:
        raise StrictSubmissionError(f"{where}: mixed_overflow_kick_form cannot combine per-node overflow list with kick_form")

    # Module-level leaf overlay fields (allowed inside compose.modules[*]).
    if allow_module_overlays and any(k in req for k in ALLOWED_MODULE_OVERLAY_KEYS):
        lm = req.get("leaf_method")
        if lm not in ("signed", "uniform", "catalytic-b2", "catalyticB2", "cma"):
            raise StrictSubmissionError(f"{where}.leaf_method: unsupported module leaf_method {lm!r}")
        norm_req["leaf_method"] = lm
        if lm == "cma":
            norm_req["max_error"] = _check_canonical_max_error(req.get("max_error"), f"{where}.max_error")
            has_cut = False
            if "max_leaf_bits" in req:
                mlb = _require_strict_int(req["max_leaf_bits"], f"{where}.max_leaf_bits")
                if mlb < 1:
                    raise StrictSubmissionError(f"{where}.max_leaf_bits must be >= 1")
                norm_req["max_leaf_bits"] = mlb
                has_cut = True
            if "rest" in req:
                if req["rest"] not in SYNTHESIS_METHODS:
                    raise StrictSubmissionError(f"{where}.rest: unknown synthesis method {req['rest']!r}")
                if not has_cut and req["rest"] != "ross_selinger":
                    raise StrictSubmissionError(f"{where}.rest: cma_rest_without_cutoff requires max_leaf_bits")
                norm_req["rest"] = req["rest"]
        elif any(k in req for k in ("max_error", "max_leaf_bits", "rest")):
            raise StrictSubmissionError(f"{where}: max_error/max_leaf_bits/rest are only allowed with leaf_method='cma'")

    return norm_req


def _validate_multiplier(val: Any, where: str) -> Tuple[Any, str]:
    """Validate `multiplier` matching `MultiplierSpec::parse` verbatim; returns `(normalized, topology)`."""
    if isinstance(val, str):
        if val not in MULTIPLIER_TAG_TO_TOPO:
            raise StrictSubmissionError(f"{where}: unsupported multiplier_selector {val!r}")
        topo, _ = MULTIPLIER_TAG_TO_TOPO[val]
        if topo == "split_step_compare":
            raise StrictSubmissionError(SPLIT_STEP_COMPARE_REFUSAL)
        if topo == "quotient_stream" and not epoch_rust.quotient_stream_priced():
            raise StrictSubmissionError(QUOTIENT_STREAM_REFUSAL)
        return val, topo
    obj = _check_keys(val, frozenset({"topology", "profile"}), where)
    if not obj:
        raise StrictSubmissionError(f"{where}: multiplier object cannot be empty")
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
            raise StrictSubmissionError(f"{where}.topology: unsupported multiplier_selector {tv!r}")
    if "profile" in obj:
        pv = obj["profile"]
        if not isinstance(pv, str) or pv not in MULTIPLIER_TAG_TO_TOPO:
            raise StrictSubmissionError(f"{where}.profile: unsupported multiplier_selector {pv!r}")
        prof_topo, _ = MULTIPLIER_TAG_TO_TOPO[pv]
    if "split_step_compare" in (topo_opt, prof_topo):
        raise StrictSubmissionError(SPLIT_STEP_COMPARE_REFUSAL)
    if topo_opt is not None and prof_topo is not None and topo_opt != prof_topo:
        raise StrictSubmissionError(f"{where}: multiplier topology {topo_opt!r} disagrees with profile topology {prof_topo!r}")
    eff_topo = topo_opt or prof_topo
    assert eff_topo is not None
    if eff_topo == "quotient_stream" and not epoch_rust.quotient_stream_priced():
        raise StrictSubmissionError(QUOTIENT_STREAM_REFUSAL)
    return dict(obj), eff_topo


def _validate_parity_iqft(spec: Any, where: str) -> Dict[str, Any]:
    obj = _check_keys(spec, frozenset({"cutoff", "words"}), where)
    if "cutoff" not in obj or "words" not in obj:
        raise StrictSubmissionError(f"{where}: requires 'cutoff' and 'words'")
    cutoff = _require_strict_int(obj["cutoff"], f"{where}.cutoff")
    if not (1 <= cutoff <= 255):
        raise StrictSubmissionError(f"{where}.cutoff: expected integer in 1..255")
    words = obj["words"]
    if not isinstance(words, list) or len(words) != cutoff - 1:
        raise StrictSubmissionError(f"{where}.words: expected {cutoff - 1} layer word(s) for cutoff={cutoff}")
    norm_words: List[Dict[str, Any]] = []
    total_len = 0
    for i, item in enumerate(words):
        w_obj = _check_keys(item, frozenset({"d", "negative", "positive"}), f"{where}.words[{i}]")
        d = _require_strict_int(w_obj.get("d"), f"{where}.words[{i}].d")
        if d != i + 2:
            raise StrictSubmissionError(f"{where}.words[{i}].d: iqft_word_order expected {i + 2}, got {d}")
        neg = w_obj.get("negative")
        if not isinstance(neg, str) or not neg:
            raise StrictSubmissionError(f"{where}.words[{i}].negative: expected non-empty word string")
        entry: Dict[str, Any] = {"d": d, "negative": neg}
        total_len += len(neg)
        if "positive" in w_obj:
            pos = w_obj["positive"]
            if not isinstance(pos, str) or not pos:
                raise StrictSubmissionError(f"{where}.words[{i}].positive: expected non-empty word string")
            entry["positive"] = pos
            total_len += len(pos)
        else:
            total_len += len(neg)
        if total_len > 2 * 65536:
            raise StrictSubmissionError(f"{where}: iqft_word_volume exceeded")
        norm_words.append(entry)
    return {"cutoff": cutoff, "words": norm_words}


def _validate_mlowgate_doc(doc: Any, where: str) -> Dict[str, Any]:
    """Strict structural & causal check mirroring `crates/forshor-cli/src/compose/mlowgate.rs`."""
    obj = _check_keys(doc, _MLOWGATE_ENVELOPE_KEYS, where)
    if set(obj.keys()) != _MLOWGATE_ENVELOPE_KEYS:
        raise StrictSubmissionError(f"{where}: mlowgate_fields missing required envelope key(s)")
    if obj["schema"] != MLOWGATE_SCHEMA:
        raise StrictSubmissionError(f"{where}.schema: mlowgate_schema must be {MLOWGATE_SCHEMA!r}")
    if obj["bit_order"] != "lsb_first":
        raise StrictSubmissionError(f"{where}.bit_order: mlowgate_bit_order must be 'lsb_first'")
    if obj["angle_unit"] != "pi":
        raise StrictSubmissionError(f"{where}.angle_unit: mlowgate_angle_unit must be 'pi'")
    if obj["record"] != MLOWGATE_RECORD_TEXT:
        raise StrictSubmissionError(f"{where}.record: mlowgate_record_text mismatch")
    if obj["ff_angle_rule"] != MLOWGATE_FF_RULE_TEXT:
        raise StrictSubmissionError(f"{where}.ff_angle_rule: mlowgate_ff_rule_text mismatch")

    def _bnat(v: Any, f: str) -> int:
        n = _require_strict_int(v, f)
        if not (0 <= n <= _MLOWGATE_MAX_SAFE_INT):
            raise StrictSubmissionError(f"{f}: mlowgate_nat out of range")
        return n

    def _reg(v: Any, f: str) -> None:
        if not isinstance(v, list):
            raise StrictSubmissionError(f"{f}: mlowgate_reg must be list")
        for idx, q in enumerate(v):
            _bnat(q, f"{f}[{idx}]")

    def _ext_reg(v: Any, f: str) -> None:
        er = _check_keys(v, frozenset({"active", "reserve"}), f)
        if set(er.keys()) != {"active", "reserve"}:
            raise StrictSubmissionError(f"{f}: mlowgate_ext_reg requires active and reserve")
        _reg(er["active"], f"{f}.active")
        _reg(er["reserve"], f"{f}.reserve")

    def _unitary(node: Any, depth: int, f: str) -> None:
        if depth > _MLOWGATE_MAX_DEPTH:
            raise StrictSubmissionError(f"{f}: mlowgate_nesting_depth exceeded")
        if not isinstance(node, dict) or not isinstance(node.get("op"), str):
            raise StrictSubmissionError(f"{f}: mlowgate_op required")
        op = node["op"]
        if op == "seq":
            if set(node.keys()) != {"op", "body"} or not isinstance(node["body"], list):
                raise StrictSubmissionError(f"{f}: mlowgate_seq invalid")
            for idx, ch in enumerate(node["body"]):
                _unitary(ch, depth + 1, f"{f}.body[{idx}]")
        elif op == "adj":
            if set(node.keys()) != {"op", "body"}:
                raise StrictSubmissionError(f"{f}: mlowgate_fields invalid adj")
            _unitary(node["body"], depth + 1, f"{f}.body")
        elif op in ("measureReset", "ffPhase"):
            raise StrictSubmissionError(f"{f}: mlowgate_nested_measurement forbidden inside unitary block")
        elif op == "id":
            if set(node.keys()) != {"op"}:
                raise StrictSubmissionError(f"{f}: mlowgate_fields")
        elif op in ("H", "X"):
            if set(node.keys()) != {"op", "q"}:
                raise StrictSubmissionError(f"{f}: mlowgate_fields")
            _bnat(node["q"], f"{f}.q")
        elif op == "Phase":
            if set(node.keys()) != {"op", "q", "angle"}:
                raise StrictSubmissionError(f"{f}: mlowgate_fields")
            _bnat(node["q"], f"{f}.q")
            ang = _check_keys(node["angle"], frozenset({"num", "den", "unit"}), f"{f}.angle")
            if set(ang.keys()) != {"num", "den", "unit"} or ang["unit"] != "pi":
                raise StrictSubmissionError(f"{f}.angle: mlowgate_angle invalid")
            _require_strict_int(ang["num"], f"{f}.angle.num")
            den = _require_strict_int(ang["den"], f"{f}.angle.den")
            if den <= 0:
                raise StrictSubmissionError(f"{f}.angle.den: mlowgate_angle denominator must be > 0")
        elif op == "CNOT":
            if set(node.keys()) != {"op", "ctrl", "target"}:
                raise StrictSubmissionError(f"{f}: mlowgate_fields")
            c, t = _bnat(node["ctrl"], f"{f}.ctrl"), _bnat(node["target"], f"{f}.target")
            if c == t:
                raise StrictSubmissionError(f"{f}: mlowgate_duplicate_qubit")
        elif op == "Toffoli":
            if set(node.keys()) != {"op", "c1", "c2", "target"}:
                raise StrictSubmissionError(f"{f}: mlowgate_fields")
            c1, c2, t = _bnat(node["c1"], f"{f}.c1"), _bnat(node["c2"], f"{f}.c2"), _bnat(node["target"], f"{f}.target")
            if len({c1, c2, t}) != 3:
                raise StrictSubmissionError(f"{f}: mlowgate_duplicate_qubit")
        elif op in ("ShiftL", "ShiftR", "zeroExtend", "signExtend", "zeroDealloc", "signDealloc"):
            if set(node.keys()) != {"op", "r", "n"}:
                raise StrictSubmissionError(f"{f}: mlowgate_fields")
            _ext_reg(node["r"], f"{f}.r")
            _bnat(node["n"], f"{f}.n")
        elif op == "Negate":
            if set(node.keys()) != {"op", "r"}:
                raise StrictSubmissionError(f"{f}: mlowgate_fields")
            _ext_reg(node["r"], f"{f}.r")
        elif op == "AddScaled":
            if set(node.keys()) != {"op", "dst", "src", "negSrc", "shift"}:
                raise StrictSubmissionError(f"{f}: mlowgate_fields")
            _ext_reg(node["dst"], f"{f}.dst")
            _ext_reg(node["src"], f"{f}.src")
            _require_strict_bool(node["negSrc"], f"{f}.negSrc")
            _bnat(node["shift"], f"{f}.shift")
        elif op == "RadixReverse":
            if set(node.keys()) != {"op", "r", "m"}:
                raise StrictSubmissionError(f"{f}: mlowgate_fields")
            _reg(node["r"], f"{f}.r")
            _bnat(node["m"], f"{f}.m")
        else:
            raise StrictSubmissionError(f"{f}: mlowgate_unknown_op {op!r}")

    num_meas = _bnat(obj["num_measurements"], f"{where}.num_measurements")
    meta = obj["meta"]
    if not isinstance(meta, dict) or "control" not in meta:
        raise StrictSubmissionError(f"{where}.meta: mlowgate_control required")
    control = _bnat(meta["control"], f"{where}.meta.control")
    if "rounds" in meta and _bnat(meta["rounds"], f"{where}.meta.rounds") != num_meas:
        raise StrictSubmissionError(f"{where}.meta.rounds: mlowgate_rounds_mismatch")
    if "full_rounds" in meta:
        _bnat(meta["full_rounds"], f"{where}.meta.full_rounds")
    if "layout" in meta:
        lay = meta["layout"]
        if not isinstance(lay, dict):
            raise StrictSubmissionError(f"{where}.meta.layout: mlowgate_layout must be object")
        for rname in ("x", "data", "work", "scratch"):
            if rname in lay:
                _ext_reg(lay[rname], f"{where}.meta.layout.{rname}")
        if "flag" in lay:
            _bnat(lay["flag"], f"{where}.meta.layout.flag")

    circuit = obj["circuit"]
    if not isinstance(circuit, dict) or set(circuit.keys()) != {"op", "body"} or circuit["op"] != "seq" or not isinstance(circuit["body"], list):
        raise StrictSubmissionError(f"{where}.circuit: mlowgate_circuit must be top-level seq")
    measured_count = 0
    for idx, node in enumerate(circuit["body"]):
        nf = f"{where}.circuit.body[{idx}]"
        if not isinstance(node, dict) or not isinstance(node.get("op"), str):
            raise StrictSubmissionError(f"{nf}: mlowgate_node invalid")
        op = node["op"]
        if op == "measureReset":
            if set(node.keys()) != {"op", "q"}:
                raise StrictSubmissionError(f"{nf}: mlowgate_fields")
            if _bnat(node["q"], f"{nf}.q") != control:
                raise StrictSubmissionError(f"{nf}: mlowgate_control_mismatch")
            measured_count += 1
        elif op == "ffPhase":
            if set(node.keys()) != {"op", "q", "j"}:
                raise StrictSubmissionError(f"{nf}: mlowgate_fields")
            if _bnat(node["q"], f"{nf}.q") != control:
                raise StrictSubmissionError(f"{nf}: mlowgate_control_mismatch")
            j_val = _bnat(node["j"], f"{nf}.j")
            if j_val > measured_count:
                raise StrictSubmissionError(f"{nf}: mlowgate_noncausal_ffphase (j={j_val} > measured={measured_count})")
            if j_val > 16384:
                raise StrictSubmissionError(f"{nf}: mlowgate_ff_j_limit exceeded")
        else:
            _unitary(node, 1, nf)
    if measured_count != num_meas:
        raise StrictSubmissionError(f"{where}: mlowgate_measurement_count_mismatch ({measured_count} != {num_meas})")
    return dict(obj)


def _validate_mlowgate_overlay(spec: Any, where: str) -> Dict[str, Any]:
    if not isinstance(spec, dict):
        raise StrictSubmissionError(f"{where}: mlowgate_object must be an object")
    if "document" in spec:
        obj = _check_keys(spec, frozenset({"document", "negation", "sliced_add"}), where)
        if "negation" in obj and obj["negation"] not in ("oneQubit", "scratch"):
            raise StrictSubmissionError(f"{where}.negation: mlowgate_negation must be 'oneQubit' or 'scratch'")
        if "sliced_add" in obj:
            _require_strict_bool(obj["sliced_add"], f"{where}.sliced_add")
        _validate_mlowgate_doc(obj["document"], f"{where}.document")
        return dict(obj)
    return _validate_mlowgate_doc(spec, where)


def _validate_leaf_spec(
    lf: Any,
    *,
    where: str,
    require_schema: bool,
    allow_extended: bool,
    board: str,
    has_controlled_steps: bool,
) -> Dict[str, Any]:
    if not isinstance(lf, dict):
        raise StrictSubmissionError(f"{where} must be an object")
    if require_schema:
        if lf.get("schema") != "forshor.phase-leaf/v1":
            raise StrictSubmissionError(f"{where}.schema must be 'forshor.phase-leaf/v1'")
    elif "schema" in lf and lf["schema"] != "forshor.phase-leaf/v1":
        raise StrictSubmissionError(f"{where}.schema must be 'forshor.phase-leaf/v1'")

    form = lf.get("form")
    if form == "rotations":
        _check_keys(lf, frozenset({"schema", "form", "method"}), where)
        allowed_m = SYNTHESIS_METHODS if not require_schema else (SYNTHESIS_METHODS - {"ross_selinger"})
        if lf.get("method") not in allowed_m:
            raise StrictSubmissionError(f"{where}.method: unsupported synthesis method {lf.get('method')!r}")
    elif form == "uniform":
        _check_keys(lf, frozenset({"schema", "form"}), where)
    elif form == "adaptive_b3":
        raise StrictSubmissionError(ADAPTIVE_B3_LEAF_REFUSAL)
    elif form == "signed_product":
        if board == "ptp":
            raise StrictSubmissionError(f"{where}: signed_product is not supported on board 'ptp'")
        _check_keys(lf, frozenset({"schema", "form"}), where)
    elif form == "cma":
        if board == "ptp":
            raise StrictSubmissionError(f"{where}: cma is not supported on board 'ptp'")
        _check_keys(lf, frozenset({"schema", "form", "max_error", "max_leaf_bits", "rest"}), where)
        _check_canonical_max_error(lf.get("max_error"), f"{where}.max_error")
        if "max_leaf_bits" in lf:
            mlb = _require_strict_int(lf["max_leaf_bits"], f"{where}.max_leaf_bits")
            if mlb < 1:
                raise StrictSubmissionError(f"{where}.max_leaf_bits must be >= 1")
        if "rest" in lf:
            if lf["rest"] not in SYNTHESIS_METHODS:
                raise StrictSubmissionError(f"{where}.rest: unknown synthesis method {lf['rest']!r}")
            if "max_leaf_bits" not in lf and lf["rest"] != "ross_selinger":
                raise StrictSubmissionError(f"{where}.rest: cma_rest_without_cutoff requires max_leaf_bits")
    elif form == "hwp" and allow_extended:
        # On the PhaseProduct and PhaseTripleProduct boards ForShor-Rust prices hwp on the standalone (uncontrolled)
        # product; there measured_uncompute is allowed, as on any uncontrolled product call of a compose design.
        _check_keys(lf, frozenset({"schema", "form", "r_cap", "measured_uncompute"}), where)
        if "r_cap" in lf:
            rc = _require_strict_int(lf["r_cap"], f"{where}.r_cap")
            if not (1 <= rc <= 4096):
                raise StrictSubmissionError(f"{where}.r_cap must be in 1..4096")
        meas_uncomp = _require_strict_bool(lf.get("measured_uncompute", False), f"{where}.measured_uncompute")
        if meas_uncomp and has_controlled_steps:
            raise StrictSubmissionError(
                f"{where}: measure_under_control: hwp(measured_uncompute=true) is forbidden on controlled steps"
            )
    elif form == "load_free_leaf_p" and allow_extended:
        _check_keys(lf, frozenset({"schema", "form", "catalyst_bits", "mixed_rounding", "fresh_rng"}), where)
        cb = _require_strict_int(lf.get("catalyst_bits"), f"{where}.catalyst_bits")
        if not (4 <= cb <= 64):
            raise StrictSubmissionError(f"{where}.catalyst_bits must be in 4..64")
        mixed = _require_strict_bool(lf.get("mixed_rounding", False), f"{where}.mixed_rounding")
        fresh = _require_strict_bool(lf.get("fresh_rng", not mixed), f"{where}.fresh_rng")
        if mixed and not fresh:
            raise StrictSubmissionError(
                f"{where}: seed_not_fresh: load_free_leaf_p(mixed_rounding=true) requires fresh_rng=true"
            )
    else:
        raise StrictSubmissionError(f"{where}.form: unsupported leaf form {form!r}")
    return dict(lf)


def widths_refusal(where: str, widths: List[int], mode: str) -> str:
    """`widths_not_board`: the product boards score n = 2048-bit operands, so declared operand widths are the board's."""
    board = [BOARD_OPERAND_WIDTH] * (3 if mode == "PhaseTripleProduct" else 2)
    return (f"{WIDTHS_NOT_BOARD}: the PhaseProduct and PhaseTripleProduct boards score operands of n = 2048 bits each "
            f"([2048, 2048] for PhaseProduct, [2048, 2048, 2048] for PhaseTripleProduct); this design sets {where} to "
            f"{json.dumps(widths, separators=(', ', ': '))}: remove it or set it to exactly {json.dumps(board, separators=(', ', ': '))}")


def compose_module_program(module: Any) -> Any:
    """A compose module's PhaseProduct program: the module less its per-step kernel and leaf options
    (`COMPOSE_KERNEL_KEYS`), less options at their defaults, with each band's `inv_cert` certificate left out (a terminal,
    `leaf` or `table_from` module is its own program)."""
    if not isinstance(module, dict) or "bands" not in module:
        return module
    defaults = {"exact_widths": True, "overflow": "grow"}
    out = {k: v for k, v in module.items()
           if k not in COMPOSE_KERNEL_KEYS and not (v == defaults[k] if k in defaults else v is False)}
    out["bands"] = [{k: v for k, v in b.items() if k != "inv_cert"} if isinstance(b, dict) else b for b in module["bands"]]
    return out


def _module_shaves(module: Any) -> bool:
    """A compose module whose product runs ancilla-free on any node (overflow "shave", or a per-node list naming it)."""
    ov = module.get("overflow") if isinstance(module, dict) else None
    return ov == "shave" or (isinstance(ov, list) and "shave" in ov)


def _require_one_compose_program(modules: Dict[str, Any]) -> None:
    """Every module of a compose design runs one PhaseProduct program (`COMPOSE_MODULE_PROGRAM_REFUSAL`)."""
    programs = [compose_module_program(m) for m in modules.values()]
    if any(p != programs[0] for p in programs[1:]):
        raise StrictSubmissionError(COMPOSE_MODULE_PROGRAM_REFUSAL)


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


def _validate_primitive_spec(p: Any, *, where: str, require_schema: bool, board: str) -> Dict[str, Any]:
    obj = _check_keys(p, frozenset({"schema", "backend", "scope"}), where)
    if require_schema:
        if obj.get("schema") != "forshor.primitive-selection/v1":
            raise StrictSubmissionError(f"{where}.schema must be 'forshor.primitive-selection/v1'")
    elif "schema" in obj and obj["schema"] != "forshor.primitive-selection/v1":
        raise StrictSubmissionError(f"{where}.schema must be 'forshor.primitive-selection/v1'")
    bk = obj.get("backend")
    allowed_bk = ("catalytic-b2", "adaptive-b3") if require_schema else ("catalytic-b2", "catalyticB2", "adaptive-b3", "adaptiveB3")
    if bk not in allowed_bk:
        raise StrictSubmissionError(f"{where}.backend: unsupported primitive backend {bk!r}")
    if board == "compose":
        if "scope" in obj and obj["scope"] not in ("pp", "ptp", "full"):
            raise StrictSubmissionError(f"{where}.scope: expected 'pp', 'ptp', or 'full'")
    else:
        want_scope = "ptp" if board == "ptp" else "pp"
        if obj.get("scope") != want_scope:
            raise StrictSubmissionError(f"{where}.scope: expected {want_scope!r}")
    return dict(obj)


def _validate_hrs_cuts(cuts: Any, where: str, *, require_schema: bool, min_param: int = 0) -> Dict[str, Any]:
    allowed = HYBRID_CUT_SLOTS | ({"schema"} if require_schema else frozenset())
    obj = _check_keys(cuts, allowed, where)
    if require_schema and obj.get("schema") != "forshor.hybrid-approx-ct/v2":
        raise StrictSubmissionError(f"{where}.schema must be 'forshor.hybrid-approx-ct/v2'")
    slots = {k: v for k, v in obj.items() if k != "schema"}
    if not slots:
        raise StrictSubmissionError(f"{where}: must specify at least one cut slot")
    for slot, entry in slots.items():
        e = _check_keys(entry, frozenset({"cut", "t", "m"}), f"{where}.{slot}")
        kind = e.get("cut")
        if kind not in ("truncated", "leading_bit", "classic") or len(e) != 2:
            raise StrictSubmissionError(f"{where}.{slot}: invalid cut entry {e!r}")
        pk = "m" if (kind == "classic" and "m" in e) else "t"
        pv = _require_strict_int(e.get(pk), f"{where}.{slot}.{pk}")
        if pv < min_param:
            raise StrictSubmissionError(f"{where}.{slot}.{pk} must be >= {min_param}")
    return dict(obj)


def _validate_fourier_choice(choice: Any, where: str) -> Dict[str, Any]:
    if not isinstance(choice, dict) or not choice:
        raise StrictSubmissionError(f"{where} must be a non-empty object")
    if "choice" in choice:
        c = _check_keys(choice, frozenset({"choice", "m", "t"}), where)
        ch = c["choice"]
        if ch == "exact":
            if len(c) != 1:
                raise StrictSubmissionError(f"{where}: choice 'exact' takes no parameters")
        elif ch in ("classic", "arithmeticCT", "directCT"):
            pk = "m" if ch == "classic" else "t"
            if set(c.keys()) != {"choice", pk}:
                raise StrictSubmissionError(f"{where}: choice {ch!r} requires exact parameter {pk!r}")
            pv = _require_strict_int(c[pk], f"{where}.{pk}")
            if pv < 1:
                raise StrictSubmissionError(f"{where}.{pk} must be >= 1")
        else:
            raise StrictSubmissionError(f"{where}.choice: unsupported Fourier choice {ch!r}")
        return dict(c)
    q = _check_keys(choice, frozenset({"backend", "target", "max_error", "rotation_backend"}), where)
    if ("backend" in q) != ("target" in q):
        raise StrictSubmissionError(f"{where}: must specify backend and target together")
    if "backend" in q and q["backend"] not in ("ross_selinger", "catalytic"):
        raise StrictSubmissionError(f"{where}.backend: unsupported {q['backend']!r}")
    if "target" in q and q["target"] not in ("exact", "approximate"):
        raise StrictSubmissionError(f"{where}.target: unsupported {q['target']!r}")
    if q.get("target") == "approximate":
        _check_canonical_max_error(q.get("max_error"), f"{where}.max_error")
    elif "max_error" in q:
        raise StrictSubmissionError(f"{where}: exact target cannot carry max_error")
    if "rotation_backend" in q and q["rotation_backend"] not in SYNTHESIS_METHODS:
        raise StrictSubmissionError(f"{where}.rotation_backend: unknown synthesis method {q['rotation_backend']!r}")
    return dict(q)


def _validate_transforms(tr: Any, where: str, *, provider_active: bool) -> Dict[str, Any]:
    obj = _check_keys(tr, frozenset({"modulus", "base", "bases", "selective_kick", "catalytic"}), where)
    if "base" in obj and "bases" in obj:
        raise StrictSubmissionError(f"{where}: conflicting_bases (cannot set both 'base' and 'bases')")
    mod_n = _parse_positive_int_like(obj.get("modulus"), f"{where}.modulus")
    has_kick = "selective_kick" in obj
    max_bits = 2048 if has_kick else 4096
    if (mod_n & 1) == 0 or mod_n.bit_length() < 2 or mod_n.bit_length() > max_bits:
        raise StrictSubmissionError(f"{where}.modulus: transform_modulus must be odd integer with 2..{max_bits} bits")

    selected_sites: set = set()
    controlled = False
    for method in ("selective_kick", "catalytic"):
        if method not in obj:
            continue
        m_obj = obj[method]
        if not isinstance(m_obj, dict) or not m_obj:
            raise StrictSubmissionError(f"{where}.{method}: empty_transform")
        for site, choice in m_obj.items():
            if site not in PHASE_STEPS:
                raise StrictSubmissionError(f"{where}.{method}.{site}: invalid transform_site")
            if site in selected_sites:
                raise StrictSubmissionError(f"{where}: duplicate_transform_owner on {site!r}")
            selected_sites.add(site)
            is_ctrl = site in ("step1", "step5")
            if is_ctrl and provider_active:
                raise StrictSubmissionError(f"{where}: duplicate_transform_owner (provider owns controlled {site!r})")
            controlled = controlled or is_ctrl
            if method == "selective_kick":
                sk = _check_keys(choice, frozenset({"max_gradient_bits"}), f"{where}.selective_kick.{site}")
                bits = _require_strict_int(sk.get("max_gradient_bits"), f"{where}.selective_kick.{site}.max_gradient_bits")
                if not (4 <= bits <= 32):
                    raise StrictSubmissionError(f"{where}.selective_kick.{site}: kick_width must be in 4..32")
            else:
                ct = _check_keys(choice, frozenset({"max_error", "max_leaf_bits"}), f"{where}.catalytic.{site}")
                _check_canonical_max_error(ct.get("max_error"), f"{where}.catalytic.{site}.max_error")
                if "max_leaf_bits" in ct:
                    mlb = _require_strict_int(ct["max_leaf_bits"], f"{where}.catalytic.{site}.max_leaf_bits")
                    if mlb < 1:
                        raise StrictSubmissionError(f"{where}.catalytic.{site}.max_leaf_bits: catalytic_cutoff must be >= 1")
    if not selected_sites:
        raise StrictSubmissionError(f"{where}: empty_transform")
    has_base = ("base" in obj) or ("bases" in obj)
    if controlled != has_base:
        raise StrictSubmissionError(
            f"{where}: transform_base_scope (controlled step1/step5 requires base/bases; uncontrolled steps forbid base/bases)"
        )
    if "base" in obj:
        a = _parse_positive_int_like(obj["base"], f"{where}.base")
        if a <= 1 or a >= mod_n or math.gcd(a, mod_n) != 1:
            raise StrictSubmissionError(f"{where}.base: transform_base must satisfy 1 < base < modulus and gcd(base, modulus) == 1")
    return dict(obj)


def _validate_sizes(sizes: Any, where: str) -> List[Dict[str, Any]]:
    if not isinstance(sizes, list) or not (1 <= len(sizes) <= 16):
        raise StrictSubmissionError(f"{where}: composition_batch requires 1 to 16 size entries")
    out: List[Dict[str, Any]] = []
    allowed_sz = frozenset({
        "n", "work", "rounds", "exponents", "readout_mode", "control_wires", "round_order",
        "bits", "modulus", "h",
    })
    for idx, entry in enumerate(sizes):
        s_obj = _check_keys(entry, allowed_sz, f"{where}[{idx}]")
        if "bits" in s_obj or "modulus" in s_obj:
            _check_keys(s_obj, frozenset({"bits", "modulus", "h"}), f"{where}[{idx}]")
        else:
            n = _require_strict_int(s_obj.get("n"), f"{where}[{idx}].n")
            w = _require_strict_int(s_obj.get("work"), f"{where}[{idx}].work")
            if n < 2 or w <= n or n + w + 4 > (1 << 20):
                raise StrictSubmissionError(f"{where}[{idx}]: geometry requires 2 <= n < work and n+work+4 <= 2^20")
            if "rounds" in s_obj:
                r = _require_strict_int(s_obj["rounds"], f"{where}[{idx}].rounds")
                if not (1 <= r <= (1 << 20)):
                    raise StrictSubmissionError(f"{where}[{idx}].rounds out of range 1..2^20")
        out.append(dict(s_obj))
    # The board is one instance (owner ruling 2026-12-24): a design is priced at exactly the board's sizes.
    if not export_site_v2.sizes_are_board(out):
        raise StrictSubmissionError(
            f"{export_site_v2.SIZES_NOT_BOARD}: the Order Finding board scores one instance, "
            f"{json.dumps(list(export_site_v2.BOARD_SIZES), separators=(', ', ': '))} (n = 2048, a 2,347-qubit work "
            f"register, 4,095 rounds); this design sets {where} to {json.dumps(out, separators=(', ', ': '))}: "
            f"remove {where} or set it to exactly the board's value"
        )
    return out


def _validate_submitted_object(
    submitted: Any,
    board: str,
    *,
    power_order: Optional[str] = None,
    multiplier_topo: Optional[str] = None,
    has_parity_iqft: bool = False,
) -> Dict[str, Any]:
    if not isinstance(submitted, dict):
        raise StrictSubmissionError("submitted must be an object")
    allowed = ALLOWED_SUBMITTED_KEYS if board == "full" else ALLOWED_SUBMITTED_KEYS_PRODUCT
    unknown_sub = sorted(set(submitted.keys()) - allowed)
    if unknown_sub:
        raise StrictSubmissionError(f"submitted contains unknown key(s): {unknown_sub}")

    readout = submitted.get("submitted_readout", "coherent")
    if "submitted_readout" in submitted:
        if readout not in ("coherent", "semiclassical"):
            raise StrictSubmissionError(f"submitted.submitted_readout must be 'coherent' or 'semiclassical' (got {readout!r})")
        if board != "full" and readout != "coherent":
            raise StrictSubmissionError("submitted.submitted_readout 'semiclassical' is only allowed on board 'full'")
    if readout == "semiclassical":
        if power_order == "ascending":
            raise StrictSubmissionError("noncausal_feedback_order: semiclassical readout requires power_order='descending'")
        if has_parity_iqft:
            raise StrictSubmissionError("measured_has_no_iqft: semiclassical readout cannot carry parity_iqft/iqft")

    if "submitted_primitive" in submitted and "submitted_phase_leaf" in submitted:
        raise StrictSubmissionError("exclusive_primitive_leaf: cannot set both submitted_primitive and submitted_phase_leaf")
    if "submitted_primitive" in submitted:
        _validate_primitive_spec(
            submitted["submitted_primitive"],
            where="submitted.submitted_primitive",
            require_schema=True,
            board=board,
        )
    if "submitted_phase_leaf" in submitted:
        _validate_leaf_spec(
            submitted["submitted_phase_leaf"],
            where="submitted.submitted_phase_leaf",
            require_schema=True,
            allow_extended=True,
            board=board,
            has_controlled_steps=(board == "full"),
        )

    is_hrs = False
    if "submitted_comparator" in submitted:
        if submitted["submitted_comparator"] not in ("scratch", "HRS-PP-hybrid"):
            raise StrictSubmissionError(f"submitted.submitted_comparator: unsupported {submitted['submitted_comparator']!r}")
        is_hrs = submitted["submitted_comparator"] == "HRS-PP-hybrid"

    if is_hrs and multiplier_topo == "quotient_stream":
        raise StrictSubmissionError(
            "comparator_multiplier_conflict: HRS-PP-hybrid comparator cannot be combined with quotient_stream"
        )

    if "submitted_hybrid_step3" in submitted:
        if submitted["submitted_hybrid_step3"] != "flag_carry":
            raise StrictSubmissionError("submitted.submitted_hybrid_step3: only 'flag_carry' may be explicitly set")
        if not is_hrs:
            raise StrictSubmissionError("submitted.submitted_hybrid_step3 requires submitted_comparator='HRS-PP-hybrid'")

    if "submitted_scaled_catalytic_route" in submitted:
        if submitted["submitted_scaled_catalytic_route"] not in ("B-Y", "B-ext", "B-pp"):
            raise StrictSubmissionError("submitted.submitted_scaled_catalytic_route: expected 'B-Y', 'B-ext', or 'B-pp'")
        if not is_hrs:
            raise StrictSubmissionError("submitted.submitted_scaled_catalytic_route requires submitted_comparator='HRS-PP-hybrid'")

    if "submitted_hybrid_approx_ct" in submitted:
        if not is_hrs:
            raise StrictSubmissionError("submitted.submitted_hybrid_approx_ct requires submitted_comparator='HRS-PP-hybrid'")
        _validate_hrs_cuts(
            submitted["submitted_hybrid_approx_ct"],
            "submitted.submitted_hybrid_approx_ct",
            require_schema=True,
            min_param=0,
        )

    if "submitted_aqft_driver" in submitted:
        drv = _check_keys(submitted["submitted_aqft_driver"], AQFT_ROLES | {"schema"}, "submitted.submitted_aqft_driver")
        if drv.get("schema") != "forshor.aqft-driver/v1":
            raise StrictSubmissionError("submitted.submitted_aqft_driver.schema must be 'forshor.aqft-driver/v1'")
        roles = {k: v for k, v in drv.items() if k != "schema"}
        if not roles:
            raise StrictSubmissionError("submitted.submitted_aqft_driver must specify at least one role")
        if "scratch" in roles and is_hrs:
            raise StrictSubmissionError("submitted.submitted_aqft_driver: scratch role is inactive under HRS-PP-hybrid")
        if "scratch" in roles and multiplier_topo == "quotient_stream":
            raise StrictSubmissionError("quotient_has_no_scratch: quotient_stream eliminates the scratch register")
        for role, cfg in roles.items():
            c = _check_keys(cfg, frozenset({"choice", "m", "t"}), f"submitted.submitted_aqft_driver.{role}")
            ch = c.get("choice")
            if ch not in ("classic", "arithmeticCT", "directCT") or len(c) != 2:
                raise StrictSubmissionError(f"submitted.submitted_aqft_driver.{role}: invalid driver choice {c!r}")
            pk = "m" if ch == "classic" else "t"
            pv = _require_strict_int(c.get(pk), f"submitted.submitted_aqft_driver.{role}.{pk}")
            if pv < 1:
                raise StrictSubmissionError(f"submitted.submitted_aqft_driver.{role}.{pk} must be >= 1")

    if "submitted_full_run" in submitted:
        fr = submitted["submitted_full_run"]
        if not isinstance(fr, dict) or fr.get("schema") != "forshor.full-run-selection/v1":
            raise StrictSubmissionError("submitted.submitted_full_run requires schema 'forshor.full-run-selection/v1'")
        if ("profile" in fr) == ("design" in fr):
            raise StrictSubmissionError("submitted.submitted_full_run must specify exactly one of 'profile' or 'design'")
        if "profile" in fr:
            _check_keys(fr, frozenset({"schema", "profile"}), "submitted.submitted_full_run")
            if fr["profile"] != "reference":
                raise StrictSubmissionError(f"submitted.submitted_full_run.profile: unsupported profile {fr['profile']!r}")
        else:
            _check_keys(fr, frozenset({"schema", "design"}), "submitted.submitted_full_run")
            d = _check_keys(
                fr["design"],
                frozenset({"schema", "qft", "synthesis", "phase_product"}),
                "submitted.submitted_full_run.design",
            )
            if d.get("schema") != "forshor.design-local/v1":
                raise StrictSubmissionError("submitted.submitted_full_run.design.schema must be 'forshor.design-local/v1'")
            if "qft" in d:
                qft = _check_keys(d["qft"], QFT_FAMILIES, "submitted.submitted_full_run.design.qft")
                if "scratch" in qft and is_hrs:
                    raise StrictSubmissionError("submitted.submitted_full_run.design.qft.scratch is inactive under HRS-PP-hybrid")
                if "scratch" in qft and multiplier_topo == "quotient_stream":
                    raise StrictSubmissionError("quotient_has_no_scratch: quotient_stream eliminates the scratch register")
                if "exponent" in qft and readout == "semiclassical":
                    raise StrictSubmissionError("submitted.submitted_full_run.design.qft.exponent is inactive under semiclassical readout")
                for fam, q in qft.items():
                    _validate_fourier_choice(q, f"submitted.submitted_full_run.design.qft.{fam}")
            if "synthesis" in d:
                syn = _check_keys(d["synthesis"], frozenset({"global"}), "submitted.submitted_full_run.design.synthesis")
                if syn.get("global") not in SYNTHESIS_METHODS:
                    raise StrictSubmissionError(f"submitted.submitted_full_run.design.synthesis.global: unknown method {syn.get('global')!r}")
            if "phase_product" in d:
                pp_steps = _check_keys(d["phase_product"], PHASE_STEPS, "submitted.submitted_full_run.design.phase_product")
                for step_name, st in pp_steps.items():
                    if not isinstance(st, dict):
                        raise StrictSubmissionError(f"design.phase_product.{step_name} must be an object")
                    bk = st.get("backend")
                    rb = st.get("rotation_backend")
                    if bk is None and rb is not None:
                        _check_keys(st, frozenset({"rotation_backend"}), f"design.phase_product.{step_name}")
                        if rb not in SYNTHESIS_METHODS:
                            raise StrictSubmissionError(f"design.phase_product.{step_name}.rotation_backend: unsupported {rb!r}")
                    elif bk == "catalytic":
                        _check_keys(st, frozenset({"backend", "max_error", "max_leaf_bits"}), f"design.phase_product.{step_name}")
                        _check_canonical_max_error(st.get("max_error"), f"design.phase_product.{step_name}.max_error")
                        if "max_leaf_bits" in st:
                            mlb = _require_strict_int(st["max_leaf_bits"], f"design.phase_product.{step_name}.max_leaf_bits")
                            if mlb < 1:
                                raise StrictSubmissionError(f"design.phase_product.{step_name}.max_leaf_bits must be >= 1")
                    elif bk == "selective_kick":
                        _check_keys(st, frozenset({"backend", "max_gradient_bits"}), f"design.phase_product.{step_name}")
                        bits = _require_strict_int(st.get("max_gradient_bits"), f"design.phase_product.{step_name}.max_gradient_bits")
                        if not (4 <= bits <= 32):
                            raise StrictSubmissionError(f"design.phase_product.{step_name}.max_gradient_bits must be in 4..32")
                    elif bk in SYNTHESIS_METHODS:
                        _check_keys(st, frozenset({"backend"}), f"design.phase_product.{step_name}")
                    else:
                        raise StrictSubmissionError(f"design.phase_product.{step_name}.backend: unsupported {bk!r}")

    return dict(submitted)


def _validate_compose_submission(doc: Dict[str, Any], *, allow_experiment: bool) -> Dict[str, Any]:
    """Validate a direct `board: "compose"` submission matching `crates/forshor-cli/src/compose/mod.rs`."""
    unknown_top = sorted(set(doc.keys()) - ALLOWED_TOP_KEYS_COMPOSE)
    if unknown_top:
        raise StrictSubmissionError(f"unknown top-level key(s) for board 'compose': {unknown_top}")

    out: Dict[str, Any] = {"schema": SUBMISSION_SCHEMA, "board": "compose"}
    if "title" in doc:
        if not isinstance(doc["title"], str) or not doc["title"].strip() or len(doc["title"]) > 120:
            raise StrictSubmissionError("title must be a non-empty string of at most 120 characters")
        out["title"] = doc["title"]
    if "delta" in doc:
        out["delta"] = _check_declared_delta(doc["delta"], "delta")
    if "legacyCompat" in doc:
        lc = doc["legacyCompat"]
        if not isinstance(lc, dict) or set(lc.keys()) - ALLOWED_LEGACY_COMPAT_KEYS:
            raise StrictSubmissionError("legacyCompat contains unknown keys or is not an object")
        out["legacyCompat"] = dict(lc)
    if "phaseProductEntry" in doc:
        pe = doc["phaseProductEntry"]
        if not isinstance(pe, str) or not _HEX40_RE.fullmatch(pe):
            raise StrictSubmissionError(f"phaseProductEntry must be 40 lowercase hex chars (got {pe!r})")
        out["phaseProductEntry"] = pe
    if "experiment" in doc:
        if _require_strict_bool(doc["experiment"], "experiment") is not True:
            raise StrictSubmissionError("experiment may only be set to true (omit for non-experiment submissions)")
        if not allow_experiment:
            raise StrictSubmissionError("experiment: true is local-only and cannot be used in a hosted Submission/policy.json")
        if "phaseProductEntry" in doc:
            raise StrictSubmissionError("cannot combine 'experiment': true with 'phaseProductEntry'")
        out["experiment"] = True

    has_contract_keys = any(k in doc for k in COMPOSE_CONTRACT_REQUIRED_KEYS)
    if "contract_version" in doc:
        cv = _require_strict_int(doc["contract_version"], "contract_version")
        if cv != 1:
            raise StrictSubmissionError(f"unsupported_contract_version: expected 1, got {cv}")
        out["contract_version"] = 1
    elif has_contract_keys:
        raise StrictSubmissionError("contract_version_required: board 'compose' requires contract_version=1 with extended selectors")

    readout = doc.get("readout", "coherent")
    if readout not in ("coherent", "semiclassical"):
        raise StrictSubmissionError(f"readout must be 'coherent' or 'semiclassical' (got {readout!r})")
    if "readout" in doc:
        out["readout"] = readout

    if "power_order" in doc:
        po = doc["power_order"]
        if po not in ("ascending", "descending"):
            raise StrictSubmissionError(f"power_order must be 'ascending' or 'descending' (got {po!r})")
        if readout == "semiclassical" and po != "descending":
            raise StrictSubmissionError("noncausal_feedback_order: semiclassical readout requires power_order='descending'")
        out["power_order"] = po

    if "iqft" in doc and "parity_iqft" in doc:
        raise StrictSubmissionError("cannot specify both 'iqft' and 'parity_iqft'")
    iqft_key = "iqft" if "iqft" in doc else ("parity_iqft" if "parity_iqft" in doc else None)
    if iqft_key is not None:
        if readout == "semiclassical":
            raise StrictSubmissionError("measured_has_no_iqft: semiclassical readout cannot carry iqft/parity_iqft")
        out["iqft"] = _validate_parity_iqft(doc[iqft_key], iqft_key)

    active_sites = list(COMPOSE_BODY_SITES)
    if readout == "coherent" and iqft_key is None:
        active_sites.append("exponent")
    active_site_set = frozenset(active_sites)

    modules = doc.get("modules")
    if not isinstance(modules, dict) or not (1 <= len(modules) <= len(active_sites)):
        raise StrictSubmissionError(f"modules must be a non-empty object with 1 to {len(active_sites)} entries")
    norm_modules: Dict[str, Any] = {}
    for mod_id, mod_val in modules.items():
        if not isinstance(mod_id, str) or not _MODULE_ID_RE.fullmatch(mod_id):
            raise StrictSubmissionError(f"modules.{mod_id!r}: invalid module_id")
        if mod_val == "leaf":
            norm_modules[mod_id] = "leaf"
        elif isinstance(mod_val, dict) and mod_val.get("terminal") is True:
            _check_keys(mod_val, frozenset({"terminal", "leaf_method"}), f"modules.{mod_id}")
            if mod_val.get("leaf_method") != "signed":
                raise StrictSubmissionError(f"modules.{mod_id}: terminal module only supports leaf_method='signed'")
            norm_modules[mod_id] = {"terminal": True, "leaf_method": "signed"}
        elif isinstance(mod_val, dict) and "table_from" in mod_val:
            tf = _check_keys(mod_val, frozenset({"table_from", "request_sha256"}), f"modules.{mod_id}")
            if not isinstance(tf.get("table_from"), str) or not _HEX40_RE.fullmatch(tf["table_from"]):
                raise StrictSubmissionError(f"modules.{mod_id}.table_from must be 40 lowercase hex chars")
            if not isinstance(tf.get("request_sha256"), str) or not _HEX64_RE.fullmatch(tf["request_sha256"]):
                raise StrictSubmissionError(f"modules.{mod_id}.request_sha256 must be 64 lowercase hex chars")
            norm_modules[mod_id] = dict(tf)
        else:
            norm_modules[mod_id] = _validate_request_object(
                mod_val,
                expected_mode=None,
                allow_module_overlays=True,
                where=f"modules.{mod_id}",
            )
    out["modules"] = norm_modules

    use_map = doc.get("use")
    if not isinstance(use_map, dict) or not use_map:
        raise StrictSubmissionError("use must be a non-empty object mapping sites to module IDs")
    for k in use_map:
        if k != "default" and k not in active_site_set:
            raise StrictSubmissionError(f"use.{k}: inactive_role for current readout/iqft")
    used_mods = set()
    defaults_used = 0
    for s in active_sites:
        if s in use_map:
            owner = use_map[s]
        elif "default" in use_map:
            owner = use_map["default"]
            defaults_used += 1
        else:
            raise StrictSubmissionError(f"use: unbound_role {s!r}")
        if not isinstance(owner, str) or owner not in norm_modules:
            raise StrictSubmissionError(f"use.{s}: unknown_module {owner!r}")
        used_mods.add(owner)
    if len(used_mods) != len(norm_modules) or (defaults_used == 0 and "default" in use_map):
        raise StrictSubmissionError("use: unused_module_or_default")
    out["use"] = dict(use_map)
    _require_one_compose_program(norm_modules)

    is_hrs = False
    if "comparator" in doc:
        cmp_obj = _check_keys(doc["comparator"], frozenset({"kind", "step3", "cuts", "scaled", "route"}), "comparator")
        if cmp_obj.get("kind") != "hrs":
            raise StrictSubmissionError("comparator.kind must be 'hrs'")
        if "step3" in cmp_obj and cmp_obj["step3"] not in ("borrowed_helper", "flag_carry"):
            raise StrictSubmissionError("comparator.step3 must be 'borrowed_helper' or 'flag_carry'")
        if "scaled" in cmp_obj and cmp_obj["scaled"] not in HRS_SCALED_ROUTES:
            raise StrictSubmissionError(f"comparator.scaled: unsupported route {cmp_obj['scaled']!r}")
        if "route" in cmp_obj and cmp_obj["route"] not in HRS_SCALED_ROUTES:
            raise StrictSubmissionError(f"comparator.route: unsupported route {cmp_obj['route']!r}")
        if "cuts" in cmp_obj:
            _validate_hrs_cuts(cmp_obj["cuts"], "comparator.cuts", require_schema=False, min_param=1)
        out["comparator"] = dict(cmp_obj)
        is_hrs = True

    mult_topo: Optional[str] = None
    if "multiplier" in doc:
        norm_mult, mult_topo = _validate_multiplier(doc["multiplier"], "multiplier")
        out["multiplier"] = norm_mult

    if is_hrs and mult_topo == "quotient_stream":
        raise StrictSubmissionError(
            "comparator_multiplier_conflict: HRS comparator cannot be combined with quotient_stream"
        )

    if "mlowgate" in doc:
        out["mlowgate"] = _validate_mlowgate_overlay(doc["mlowgate"], "mlowgate")

    provider_active = False
    disabled_list: List[str] = []
    if "disabled_providers" in doc:
        dp = doc["disabled_providers"]
        if not isinstance(dp, list) or not all(isinstance(x, str) for x in dp):
            raise StrictSubmissionError("disabled_providers must be a list of strings")
        if "provider" not in doc and dp:
            raise StrictSubmissionError("disabled_providers requires 'provider'")
        disabled_list = list(dp)
        out["disabled_providers"] = disabled_list
    if "provider" in doc:
        pv = doc["provider"]
        if not isinstance(pv, str) or pv not in KNOWN_PROVIDERS:
            raise StrictSubmissionError(f"provider: unknown_provider {pv!r}")
        if pv in disabled_list:
            raise StrictSubmissionError(f"provider: provider_disabled ({pv!r})")
        provider_active = True
        out["provider"] = pv

    if "primitive" in doc and "leaf" in doc:
        raise StrictSubmissionError("exclusive_primitive_leaf: cannot set both 'primitive' and 'leaf'")
    if provider_active and ("primitive" in doc or "leaf" in doc):
        raise StrictSubmissionError("duplicate_transform_owner: cannot combine 'provider' with 'primitive' or 'leaf'")
    if "primitive" in doc:
        out["primitive"] = _validate_primitive_spec(doc["primitive"], where="primitive", require_schema=False, board="compose")
    if "leaf" in doc:
        out["leaf"] = _validate_leaf_spec(
            doc["leaf"],
            where="leaf",
            require_schema=False,
            allow_extended=True,
            board="compose",
            has_controlled_steps=True,
        )

    if "fourier" in doc:
        f_obj = doc["fourier"]
        if not isinstance(f_obj, dict) or not f_obj:
            raise StrictSubmissionError("fourier must be a non-empty object")
        if mult_topo == "quotient_stream" and "scratch" in f_obj:
            raise StrictSubmissionError("quotient_has_no_scratch: quotient_stream eliminates the scratch register")
        if is_hrs and "comparator" in f_obj and "scratch" in f_obj:
            raise StrictSubmissionError("duplicate_transform_owner: cannot set both fourier.comparator and fourier.scratch")
        norm_f: Dict[str, Any] = {}
        for role, ch in f_obj.items():
            is_exp_sub = isinstance(role, str) and role.startswith("exponent_") and role[len("exponent_"):].isdigit()
            if role not in ("data", "work", "scratch", "comparator", "exponent") and not is_exp_sub:
                raise StrictSubmissionError(f"fourier.{role}: invalid fourier role")
            if role == "comparator" and not is_hrs:
                raise StrictSubmissionError("fourier.comparator requires HRS comparator")
            if (role == "exponent" or is_exp_sub) and "exponent" not in active_site_set:
                raise StrictSubmissionError(f"fourier.{role}: inactive_role")
            norm_f[role] = _validate_fourier_choice(ch, f"fourier.{role}")
        out["fourier"] = norm_f

    if "transforms" in doc:
        out["transforms"] = _validate_transforms(doc["transforms"], "transforms", provider_active=provider_active)

    if "preparations" in doc:
        if not isinstance(doc["preparations"], dict):
            raise StrictSubmissionError("preparations must be an object")
        out["preparations"] = dict(doc["preparations"])

    pool_ppb = 5_000_000
    if "pool_ppb" in doc:
        pool_ppb = _require_strict_int(doc["pool_ppb"], "pool_ppb")
        if not (1 <= pool_ppb < _BILLION):
            raise StrictSubmissionError(f"pool_ppb must be in 1..{_BILLION - 1}")
        out["pool_ppb"] = pool_ppb
    if "limit_ppb" in doc:
        lim = _require_strict_int(doc["limit_ppb"], "limit_ppb")
        if not (0 <= lim <= _BILLION):
            raise StrictSubmissionError(f"limit_ppb must be in 0..{_BILLION}")
        out["limit_ppb"] = lim
    if "shares_ppb" in doc:
        sh = doc["shares_ppb"]
        if not isinstance(sh, dict):
            raise StrictSubmissionError("shares_ppb must be an object")
        total_sh = 0
        for sk, sv in sh.items():
            amt = _require_strict_int(sv, f"shares_ppb.{sk}")
            if amt <= 0 or amt > pool_ppb:
                raise StrictSubmissionError(f"shares_ppb.{sk}: invalid share {amt}")
            total_sh += amt
        if total_sh > pool_ppb:
            raise StrictSubmissionError("oversubscribed_pool: shares_ppb sum exceeds pool_ppb")
        out["shares_ppb"] = dict(sh)

    if "synthesis" in doc:
        syn = doc["synthesis"]
        if not isinstance(syn, dict):
            raise StrictSubmissionError("synthesis must be an object")
        for sk, sv in syn.items():
            if sv not in SYNTHESIS_METHODS:
                raise StrictSubmissionError(f"synthesis.{sk}: unknown synthesis method {sv!r}")
        out["synthesis"] = dict(syn)

    if "sizes" in doc:
        out["sizes"] = _validate_sizes(doc["sizes"], "sizes")

    if "plan_sha256" in doc:
        ps = doc["plan_sha256"]
        if not isinstance(ps, str) or not _HEX64_RE.fullmatch(ps):
            raise StrictSubmissionError("plan_sha256 must be 64 lowercase hex chars")
        out["plan_sha256"] = ps

    if "phaseProductEntry" not in out and "experiment" not in out:
        raise StrictSubmissionError(PP_ENTRY_MISSING_REFUSAL)
    if compose_ancilla_free_refused(out):
        raise StrictSubmissionError(COMPOSE_ANCILLA_FREE_REFUSAL)
    return out


def validate_submission_doc(doc: Any, *, allow_experiment: bool = True) -> Dict[str, Any]:
    """Structurally validate an already-parsed submission dict across all supported boards."""
    if not isinstance(doc, dict):
        raise StrictSubmissionError("submission JSON root must be an object")
    if "schema" in doc and doc["schema"] != SUBMISSION_SCHEMA:
        raise StrictSubmissionError(f"unsupported schema {doc['schema']!r}; expected {SUBMISSION_SCHEMA!r}")

    board = doc.get("board")
    if board not in ALLOWED_BOARDS:
        raise StrictSubmissionError(f"board must be 'pp', 'ptp', 'full', or 'compose' (got {board!r})")

    if board == "compose":
        return _validate_compose_submission(doc, allow_experiment=allow_experiment)

    allowed_top = ALLOWED_TOP_KEYS_FULL if board == "full" else ALLOWED_TOP_KEYS_PRODUCT
    unknown_top = sorted(set(doc.keys()) - allowed_top)
    if unknown_top:
        raise StrictSubmissionError(f"unknown top-level key(s): {unknown_top}")

    if "title" in doc:
        if not isinstance(doc["title"], str) or not doc["title"].strip() or len(doc["title"]) > 120:
            raise StrictSubmissionError("title must be a non-empty string of at most 120 characters")

    if "delta" in doc:
        norm_delta: Optional[str] = _check_declared_delta(doc["delta"], "delta")
    else:
        norm_delta = None

    if "phaseProductEntry" in doc:
        pe = doc["phaseProductEntry"]
        if not isinstance(pe, str) or not _HEX40_RE.fullmatch(pe):
            raise StrictSubmissionError(f"phaseProductEntry must be 40 lowercase hex chars (got {pe!r})")

    if "experiment" in doc:
        if _require_strict_bool(doc["experiment"], "experiment") is not True:
            raise StrictSubmissionError("experiment may only be set to true (omit for non-experiment submissions)")
        if not allow_experiment:
            raise StrictSubmissionError("experiment: true is local-only and cannot be used in a hosted Submission/policy.json")
        if "phaseProductEntry" in doc:
            raise StrictSubmissionError("cannot combine 'experiment': true with 'phaseProductEntry'")

    power_order: Optional[str] = None
    if "power_order" in doc:
        if doc["power_order"] not in ("ascending", "descending"):
            raise StrictSubmissionError(
                f"power_order must be 'ascending' or 'descending' (got {doc['power_order']!r})"
            )
        power_order = doc["power_order"]

    if "legacyCompat" in doc:
        lc = doc["legacyCompat"]
        if not isinstance(lc, dict) or set(lc.keys()) - ALLOWED_LEGACY_COMPAT_KEYS:
            raise StrictSubmissionError("legacyCompat contains unknown keys or is not an object")

    expected_mode = "PhaseTripleProduct" if board == "ptp" else "PhaseProduct"
    norm_req = _validate_request_object(doc.get("request"), expected_mode=expected_mode, where="request")

    mult_topo: Optional[str] = None
    norm_mult: Any = None
    if "multiplier" in doc:
        norm_mult, mult_topo = _validate_multiplier(doc["multiplier"], "multiplier")

    if "iqft" in doc and "parity_iqft" in doc:
        raise StrictSubmissionError("cannot specify both 'iqft' and 'parity_iqft'")
    iqft_key = "parity_iqft" if "parity_iqft" in doc else ("iqft" if "iqft" in doc else None)
    norm_iqft = _validate_parity_iqft(doc[iqft_key], iqft_key) if iqft_key is not None else None

    submitted = _validate_submitted_object(
        doc.get("submitted", {}),
        board,
        power_order=power_order,
        multiplier_topo=mult_topo,
        has_parity_iqft=(norm_iqft is not None),
    )

    out: Dict[str, Any] = {
        "schema": SUBMISSION_SCHEMA,
        "board": board,
        "request": norm_req,
        "submitted": submitted,
    }
    if "title" in doc:
        out["title"] = doc["title"]
    if norm_delta is not None:
        out["delta"] = norm_delta
    if "phaseProductEntry" in doc:
        out["phaseProductEntry"] = doc["phaseProductEntry"]
    if "experiment" in doc:
        out["experiment"] = True
    if power_order is not None:
        out["power_order"] = power_order
    if "legacyCompat" in doc:
        out["legacyCompat"] = doc["legacyCompat"]
    if norm_mult is not None:
        out["multiplier"] = norm_mult
    if norm_iqft is not None:
        out["parity_iqft" if iqft_key == "parity_iqft" else "iqft"] = norm_iqft
    if "mlowgate" in doc:
        out["mlowgate"] = _validate_mlowgate_overlay(doc["mlowgate"], "mlowgate")

    provider_active = False
    disabled_list: List[str] = []
    if "disabled_providers" in doc:
        dp = doc["disabled_providers"]
        if not isinstance(dp, list) or not all(isinstance(x, str) for x in dp):
            raise StrictSubmissionError("disabled_providers must be a list of strings")
        if "provider" not in doc and dp:
            raise StrictSubmissionError("disabled_providers requires 'provider'")
        disabled_list = list(dp)
        out["disabled_providers"] = disabled_list
    if "provider" in doc:
        pv = doc["provider"]
        if not isinstance(pv, str) or pv not in KNOWN_PROVIDERS:
            raise StrictSubmissionError(f"provider: unknown_provider {pv!r}")
        if pv in disabled_list:
            raise StrictSubmissionError(f"provider: provider_disabled ({pv!r})")
        provider_active = True
        if "submitted_primitive" in submitted or "submitted_phase_leaf" in submitted:
            raise StrictSubmissionError("duplicate_transform_owner: cannot combine 'provider' with primitive or leaf")
        out["provider"] = pv

    if "transforms" in doc:
        out["transforms"] = _validate_transforms(doc["transforms"], "transforms", provider_active=provider_active)
    if "sizes" in doc:
        out["sizes"] = _validate_sizes(doc["sizes"], "sizes")
    if "preparations" in doc:
        if not isinstance(doc["preparations"], dict):
            raise StrictSubmissionError("preparations must be an object")
        out["preparations"] = dict(doc["preparations"])
    if "pool_ppb" in doc:
        pp = _require_strict_int(doc["pool_ppb"], "pool_ppb")
        if not (1 <= pp < _BILLION):
            raise StrictSubmissionError(f"pool_ppb must be in 1..{_BILLION - 1}")
        out["pool_ppb"] = pp
    if "limit_ppb" in doc:
        lp = _require_strict_int(doc["limit_ppb"], "limit_ppb")
        if not (0 <= lp <= _BILLION):
            raise StrictSubmissionError(f"limit_ppb must be in 0..{_BILLION}")
        out["limit_ppb"] = lp
    if "shares_ppb" in doc:
        if not isinstance(doc["shares_ppb"], dict):
            raise StrictSubmissionError("shares_ppb must be an object")
        out["shares_ppb"] = {k: _require_strict_int(v, f"shares_ppb.{k}") for k, v in doc["shares_ppb"].items()}

    if out.get("request") is not None and _module_shaves(out["request"]) and needs_compose_route(out):
        # Gated on the composed wire request the design is priced by, the same as a direct compose design.
        if isinstance(out["request"].get("overflow"), list) or compose_ancilla_free_refused(
                build_compose_cli_request(out, out.get("delta", "1e-2"))):
            raise StrictSubmissionError(COMPOSE_ANCILLA_FREE_REFUSAL)
    return out


# ---------------------------------------------------------------- seal helpers
def _seal_subject(record: Dict[str, Any]) -> Dict[str, Any]:
    """Deterministic subset of `forshor.rust-policy-verification/v1` covered by the seal."""
    keys = (
        "schema",
        "login",
        "board",
        "mode",
        "digest",
        "sourceFormat",
        "sourcePath",
        "sourceSha256",
        "canonicalSubmissionSha256",
        "forshorRust",
        "qualtranCheck",
        "bills",
        "summarySha256",
        "summaryBytes",
    )
    return {k: record[k] for k in keys if k in record}


def compute_seal(record: Dict[str, Any], *, key_bytes: Optional[bytes] = None) -> Dict[str, str]:
    payload_bytes = epoch_rust.canonical_json(_seal_subject(record)).encode("utf-8")
    payload_sha = hashlib.sha256(payload_bytes).hexdigest()
    if key_bytes:
        sig = hmac.new(key_bytes, payload_bytes, hashlib.sha256).hexdigest()
        return {"method": "hmac-sha256", "sha256": sig, "payloadSha256": payload_sha}
    return {"method": "sha256-content", "sha256": payload_sha, "payloadSha256": payload_sha}


def verify_seal(record: Dict[str, Any], *, key_bytes: Optional[bytes] = None) -> None:
    seal = record.get("seal")
    if not isinstance(seal, dict):
        raise ValueError("verification record missing seal object")
    method = seal.get("method")
    if method == "hmac-sha256":
        if not key_bytes:
            raise ValueError("verification seal uses hmac-sha256 but no seal key was supplied")
        expected = compute_seal(record, key_bytes=key_bytes)
    elif method == "sha256-content":
        if key_bytes is not None:
            raise ValueError("seal key configured; refusing unsigned sha256-content seal")
        expected = compute_seal(record, key_bytes=None)
    else:
        raise ValueError(f"unsupported seal method {method!r}")
    if not hmac.compare_digest(str(seal.get("sha256", "")), expected["sha256"]) or not hmac.compare_digest(
        str(seal.get("payloadSha256", "")), expected["payloadSha256"]
    ):
        raise ValueError("verification seal digest mismatch (tampered or corrupted record)")


def _read_seal_key(key_file: Optional[Path]) -> Optional[bytes]:
    path = key_file
    if path is None:
        env_p = os.environ.get("FORSHOR_RUST_SEAL_KEY_FILE", "").strip()
        if env_p:
            path = Path(env_p)
    if path is None:
        return None
    data = path.read_bytes().strip()
    if not data:
        raise ValueError(f"seal key file {path} is empty")
    return data


def _normalize_submitted_selectors(submitted: Dict[str, Any], mode: str) -> Dict[str, Any]:
    """Normalize the `uniform` leaf to the `catalytic-b2` primitive selector (`adaptive_b3` is no leaf: refused at validation)."""
    if not submitted:
        return {}
    return export_site_v2.normalize_uniform_leaf(submitted, mode)


def _submitted_for_board_delta(submitted: Dict[str, Any], board: str, delta: str) -> Dict[str, Any]:
    """`export_site_v2.submitted_for_board_delta`: one scoping of `submitted` to `(board, delta)` for the intake and the exporter."""
    return export_site_v2.submitted_for_board_delta(submitted, board, delta)

def _has_extended_hrs_cuts(submitted: Dict[str, Any]) -> bool:
    cuts = submitted.get("submitted_hybrid_approx_ct")
    if not isinstance(cuts, dict):
        return False
    for slot in HYBRID_COMPARATOR_SLOTS:
        entry = cuts.get(slot)
        if isinstance(entry, dict) and entry.get("cut") in ("leading_bit", "classic"):
            return True
    return False


def needs_compose_route(canonical_sub: Dict[str, Any], submitted: Optional[Dict[str, Any]] = None) -> bool:
    """True when a submission must route to `ForShor-Rust`'s `board: "compose"` CLI wire format.

    Covers:
      - Direct `board: "compose"` submissions
      - `board: "full"` submissions using compose-unlocked axes:
        * `scratch_negation: true` on `full`
        * `step1` / `step5` controlled `selective_kick`
        * `shave` + catalytic steps, kicks with companion overlays, catalytic QFT, or non-rotations leaves/primitives
        * `catalytic` `step4` + `HRS-PP-hybrid`
        * `4^7` 7-slot HRS cuts (`leading_bit`/`classic` on `wide`/`carry`/`accum`/`low`)
        * `multiplier` (`quotient_stream`; `split_step_compare` is refused up front)
        * extended leaves (`hwp`, `load_free_leaf_p`) or `adaptive-b3` primitive
        * `mlowgate`, `parity_iqft`/`iqft`, explicit `transforms`, `provider`, `preparations`, `sizes`,
          `pool_ppb`, `shares_ppb`, `limit_ppb`, or `power_order` with compose-only selectors
    """
    board = canonical_sub.get("board")
    if board == "compose":
        return True
    if board != "full":
        return False
    req = canonical_sub.get("request") or {}
    sub = submitted if submitted is not None else (canonical_sub.get("submitted") or {})

    # Top-level compose-unlocked axes on board: "full"
    mult = canonical_sub.get("multiplier")
    if mult is not None:
        _, topo = _validate_multiplier(mult, "multiplier")
        if topo != "reference":
            return True
    if any(
        k in canonical_sub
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

    # scratch_negation on board: "full"
    if req.get("scratch_negation") is True:
        return True

    # Extended leaves & adaptive-b3 primitive on board: "full"
    leaf = sub.get("submitted_phase_leaf")
    if isinstance(leaf, dict) and leaf.get("form") in ("hwp", "load_free_leaf_p"):
        return True
    prim = sub.get("submitted_primitive")
    if isinstance(prim, dict) and prim.get("backend") in ("adaptive-b3", "adaptiveB3"):
        return True

    # Extended 7-slot HRS cuts (leading_bit / classic on wide/carry/accum/low)
    if _has_extended_hrs_cuts(sub):
        return True

    design = (sub.get("submitted_full_run") or {}).get("design") or {}
    pp_steps = design.get("phase_product") or {}
    qft_map = design.get("qft") or {}
    is_hrs = sub.get("submitted_comparator") == "HRS-PP-hybrid"
    is_shave = req.get("overflow") == "shave" or (isinstance(req.get("overflow"), list) and "shave" in req["overflow"])

    # step1 / step5 controlled kicks
    for ctrl_step in ("step1", "step5"):
        st = pp_steps.get(ctrl_step)
        if isinstance(st, dict) and st.get("backend") == "selective_kick":
            return True

    # catalytic step4 + HRS-PP-hybrid
    st4 = pp_steps.get("step4")
    if is_hrs and isinstance(st4, dict) and st4.get("backend") == "catalytic":
        return True

    # shave combined with catalytic steps, kicks, catalytic QFT, or non-rotations leaves/primitives
    if is_shave:
        has_cat_step = any(isinstance(v, dict) and v.get("backend") == "catalytic" for v in pp_steps.values())
        has_kick = any(isinstance(v, dict) and v.get("backend") == "selective_kick" for v in pp_steps.values())
        has_cat_qft = any(isinstance(v, dict) and v.get("backend") == "catalytic" for v in qft_map.values())
        has_non_rot_leaf = isinstance(leaf, dict) and leaf.get("form") != "rotations"
        has_prim = isinstance(prim, dict)
        if has_cat_step or has_kick or has_cat_qft or has_non_rot_leaf or has_prim:
            return True

    return False


def _module_request_for_compose(req: Dict[str, Any]) -> Dict[str, Any]:
    """Project a validated product `request` cleanly into a `compose` inline module."""
    out: Dict[str, Any] = {
        "mode": req["mode"],
        "bands": req["bands"],
        "exact_widths": req.get("exact_widths", True),
        "scratch_negation": bool(req.get("scratch_negation", False)),
        "overflow": req.get("overflow", "grow"),
    }
    if req.get("sliced_add"):
        out["sliced_add"] = True
    if req.get("adder", export_site_v2.DEFAULT_ADDER) != export_site_v2.DEFAULT_ADDER:
        out["adder"] = req["adder"]
    if "tree" in req:
        out["tree"] = req["tree"]
    return out


def build_compose_cli_request(canonical_sub: Dict[str, Any], delta: str) -> Dict[str, Any]:
    """Build a canonical `ForShor-Rust` `board: "compose"` wire request for `delta`.

    Accepts either a direct `board: "compose"` submission or an extended `board: "full"`
    submission using compose-unlocked axes.
    """

    if canonical_sub["board"] == "compose":
        cli: Dict[str, Any] = {
            k: v
            for k, v in canonical_sub.items()
            if k not in WRAPPER_ONLY_KEYS and k not in ("delta", "phaseProductEntry", "experiment", "parity_iqft")
        }
        if "parity_iqft" in canonical_sub and "iqft" not in cli:
            cli["iqft"] = canonical_sub["parity_iqft"]
        if delta != canonical_sub.get("delta", "1e-2") or "pool_ppb" not in cli:
            cli["pool_ppb"] = _compose_pool_ppb(canonical_sub, delta)
        if "sizes" not in cli:
            cli["sizes"] = export_site_v2.board_sizes()
        return cli

    # Auto-route board: "full" -> board: "compose"
    req = canonical_sub["request"]
    raw_sub = canonical_sub.get("submitted") or {}
    sub = _normalize_submitted_selectors(raw_sub, req["mode"])
    readout = sub.get("submitted_readout", "coherent")
    power_order = canonical_sub.get("power_order") or ("descending" if readout == "semiclassical" else "ascending")
    sizes = list(canonical_sub.get("sizes") or export_site_v2.board_sizes())
    primary_n = int(sizes[0].get("n", 2048)) if sizes and isinstance(sizes[0], dict) and "n" in sizes[0] else 2048

    cli = {
        "board": "compose",
        "contract_version": 1,
        "modules": {"m": _module_request_for_compose(req)},
        "use": {"default": "m"},
        "readout": readout,
        "power_order": power_order,
        "pool_ppb": _compose_pool_ppb(canonical_sub, delta),
        "sizes": sizes,
    }
    if "shares_ppb" in canonical_sub:
        cli["shares_ppb"] = canonical_sub["shares_ppb"]
    if "limit_ppb" in canonical_sub:
        cli["limit_ppb"] = canonical_sub["limit_ppb"]
    if "parity_iqft" in canonical_sub:
        cli["iqft"] = canonical_sub["parity_iqft"]
    elif "iqft" in canonical_sub:
        cli["iqft"] = canonical_sub["iqft"]
    if "mlowgate" in canonical_sub:
        cli["mlowgate"] = canonical_sub["mlowgate"]
    if "provider" in canonical_sub:
        cli["provider"] = canonical_sub["provider"]
    if "disabled_providers" in canonical_sub:
        cli["disabled_providers"] = canonical_sub["disabled_providers"]
    if "preparations" in canonical_sub:
        cli["preparations"] = canonical_sub["preparations"]

    if "multiplier" in canonical_sub:
        _, topo = _validate_multiplier(canonical_sub["multiplier"], "multiplier")
        if topo != "reference":
            cli["multiplier"] = canonical_sub["multiplier"]

    is_hrs = sub.get("submitted_comparator") == "HRS-PP-hybrid"
    if is_hrs:
        comp: Dict[str, Any] = {
            "kind": "hrs",
            "step3": sub.get("submitted_hybrid_step3", "borrowed_helper"),
        }
        if "submitted_scaled_catalytic_route" in sub:
            comp["scaled"] = sub["submitted_scaled_catalytic_route"]
        if "submitted_hybrid_approx_ct" in sub:
            comp["cuts"] = {
                k: v for k, v in sub["submitted_hybrid_approx_ct"].items() if k != "schema"
            }
        cli["comparator"] = comp

    fourier: Dict[str, Any] = {}
    synthesis: Dict[str, Any] = {}
    kicks: Dict[str, Any] = {}
    catalysts: Dict[str, Any] = {}

    if "submitted_aqft_driver" in sub:
        drv = sub["submitted_aqft_driver"]
        role_map = {"work": "work", "dataCarry": "data", "scratch": "scratch"}
        for r_key, f_key in role_map.items():
            if r_key in drv:
                fourier[f_key] = dict(drv[r_key])

    design = (sub.get("submitted_full_run") or {}).get("design") or {}
    if isinstance(design.get("synthesis"), dict) and design["synthesis"].get("global"):
        synthesis["default"] = design["synthesis"]["global"]

    for fam, qspec in (design.get("qft") or {}).items():
        if not isinstance(qspec, dict):
            continue
        if "backend" in qspec and "target" in qspec:
            fe: Dict[str, Any] = {"backend": qspec["backend"], "target": qspec["target"]}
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
            ce: Dict[str, Any] = {"max_error": sspec["max_error"]}
            if "max_leaf_bits" in sspec:
                ce["max_leaf_bits"] = sspec["max_leaf_bits"]
            catalysts[step_name] = ce
        elif bk in SYNTHESIS_METHODS:
            synthesis[step_name] = bk

    if fourier:
        cli["fourier"] = fourier
    if synthesis:
        cli["synthesis"] = synthesis

    # Merge explicit transforms with design.phase_product kicks/catalysts.
    explicit_tr = canonical_sub.get("transforms")
    if explicit_tr or kicks or catalysts:
        tr: Dict[str, Any] = dict(explicit_tr) if isinstance(explicit_tr, dict) else {}
        if kicks:
            merged_kicks = dict(tr.get("selective_kick") or {})
            merged_kicks.update(kicks)
            tr["selective_kick"] = merged_kicks
        if catalysts:
            merged_cats = dict(tr.get("catalytic") or {})
            merged_cats.update(catalysts)
            tr["catalytic"] = merged_cats
        if "modulus" not in tr:
            tr["modulus"] = PINNED_MODULUS_2048_DEC if primary_n == 2048 else str((1 << primary_n) - 1)
        has_ctrl = any(
            st in (tr.get("selective_kick") or {}) or st in (tr.get("catalytic") or {})
            for st in ("step1", "step5")
        )
        if has_ctrl and "base" not in tr and "bases" not in tr:
            tr["base"] = PINNED_BASE_2048_DEC if primary_n == 2048 else "2"
        cli["transforms"] = tr

    if "submitted_primitive" in sub:
        cli["primitive"] = dict(sub["submitted_primitive"])
    elif "submitted_phase_leaf" in sub:
        cli["leaf"] = dict(sub["submitted_phase_leaf"])

    return cli


def _fixed_reserved_fraction(canonical_sub: Dict[str, Any]) -> Fraction:
    """Exact rational sum of fixed `max_error` reservations on non-strippable overlays."""
    total = Fraction(0)

    def _add(val: Any) -> None:
        nonlocal total
        if isinstance(val, str) and _MAX_ERROR_RE.fullmatch(val):
            total += _delta_to_fraction(val)

    if canonical_sub["board"] == "compose":
        for m in (canonical_sub.get("modules") or {}).values():
            if isinstance(m, dict):
                _add(m.get("max_error"))
        for f in (canonical_sub.get("fourier") or {}).values():
            if isinstance(f, dict):
                _add(f.get("max_error"))
        for c in ((canonical_sub.get("transforms") or {}).get("catalytic") or {}).values():
            if isinstance(c, dict):
                _add(c.get("max_error"))
        if isinstance(canonical_sub.get("leaf"), dict):
            _add(canonical_sub["leaf"].get("max_error"))
        return total

    sub = canonical_sub.get("submitted") or {}
    if isinstance(sub.get("submitted_phase_leaf"), dict):
        _add(sub["submitted_phase_leaf"].get("max_error"))
    if needs_compose_route(canonical_sub, sub):
        design = (sub.get("submitted_full_run") or {}).get("design") or {}
        for grp in ("qft", "phase_product"):
            for entry in (design.get(grp) or {}).values():
                if isinstance(entry, dict):
                    _add(entry.get("max_error"))
        for c in ((canonical_sub.get("transforms") or {}).get("catalytic") or {}).values():
            if isinstance(c, dict):
                _add(c.get("max_error"))
    return total


def _is_compose_route(canonical_sub: Dict[str, Any], board: str) -> bool:
    return canonical_sub["board"] == "compose" or (board == "full" and needs_compose_route(canonical_sub))


def _compose_pool_ppb(canonical_sub: Dict[str, Any], delta: str) -> int:
    """The rotation pool at `delta`: the declared `pool_ppb` at the declared delta, otherwise delta / 2 less the fixed
    reservations rounded up to whole ppb, less 1 ppb (every allowance draws from the one synthesis pool delta / 2, and the
    whole ledger stays strictly below it)."""
    if "pool_ppb" in canonical_sub and delta == canonical_sub.get("delta", "1e-2"):
        return int(canonical_sub["pool_ppb"])
    return _delta_to_pool_ppb(delta) - math.ceil(_fixed_reserved_fraction(canonical_sub) * _BILLION) - 1


def _compose_budget_refusal(delta: str, *, pool_ppb: Optional[int] = None, reserved_ppb: Optional[int] = None,
                            ceiling_ppb: Any = None) -> StrictSubmissionError:
    cap = _delta_to_pool_ppb(delta)
    if ceiling_ppb is not None or reserved_ppb is None:
        ledger = f"ForShor-Rust's error ledger for this design totals {ceiling_ppb} ppb"
    elif pool_ppb is None or pool_ppb < 1:
        ledger = f"this design's fixed error reservations alone total {reserved_ppb} ppb, leaving no rotation pool"
    else:
        ledger = (f"this design's error ledger totals {pool_ppb + reserved_ppb} ppb (rotation pool_ppb {pool_ppb} + fixed "
                  f"reservations {reserved_ppb})")
    return StrictSubmissionError(
        f"{export_site_v2.ERROR_BUDGET_CODE}: {ledger}; the rotation pool and every reservation (Fourier, catalytic and "
        f"leaf max_error, preparation and IQFT ceilings) must sum strictly below the budget at delta = {delta}, delta / 2 = "
        f"{cap} ppb; lower those max_error values or pool_ppb (an omitted pool_ppb is delta / 2 less the reservations "
        "less 1 ppb)"
    )


def _is_standalone_only_pp_request(req: Dict[str, Any]) -> bool:
    """True when a `board: "pp"` request uses standalone-only product options unavailable on `full`."""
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


def _resolve_intake_boards(
    canonical_sub: Dict[str, Any],
    submitted: Dict[str, Any],
) -> Tuple[List[str], Optional[str]]:
    board = canonical_sub["board"]
    if board == "compose":
        # `compose` is a wire format, not a board: an order-finding design is ranked on the Order Finding board.
        return [export_site_v2.ORDER_FINDING_BOARD], canonical_sub.get("phaseProductEntry")
    req = canonical_sub["request"]
    if board == "ptp":
        return ["ptp"], None
    if board == "full" and needs_compose_route(canonical_sub, submitted):
        return ["full"], canonical_sub.get("phaseProductEntry")
    if board == "pp" and _is_standalone_only_pp_request(req):
        return ["pp"], canonical_sub.get("phaseProductEntry")
    return export_site_v2.resolve_boards({**canonical_sub, "submitted": submitted})


def _deltas_for_intake_board(canonical_sub: Dict[str, Any], board: str) -> Tuple[str, ...]:
    """Full 4-delta (`1e-2`, `3e-4`, `1e-4`, `1e-6`) fan-out across all ForShor-Rust designs.

    Filters out tighter presets only when fixed non-strippable `max_error` reservations
    or explicit `shares_ppb` sums exceed `delta / 2`.
    """
    fixed = _fixed_reserved_fraction(canonical_sub)
    fixed_ppb = math.ceil(fixed * _BILLION)
    compose = _is_compose_route(canonical_sub, board)
    declared = canonical_sub.get("delta", "1e-2")
    shares = canonical_sub.get("shares_ppb")
    shares_sum = sum(shares.values()) if isinstance(shares, dict) else 0
    out: List[str] = []
    for d in DELTA_PRESETS:
        half_d = _delta_to_fraction(d) / 2
        if compose:
            # Error budget (owner ruling 2026-12-24): rotation pool + fixed reservations < delta / 2 (SUBMISSION_FORMAT).
            pool = _compose_pool_ppb(canonical_sub, d)
            # Exact (owner ruling 2026-12-26): the declared pool plus the declared reservations, as rationals.
            if fixed >= half_d or pool < 1 or Fraction(pool, _BILLION) + fixed >= half_d:
                if d == declared:
                    raise _compose_budget_refusal(d, pool_ppb=pool if "pool_ppb" in canonical_sub else None,
                                                  reserved_ppb=fixed_ppb)
                continue
        if fixed > 0 and fixed >= half_d:
            continue
        if shares_sum > 0 and shares_sum > _delta_to_pool_ppb(d):
            continue
        out.append(d)
    if not out:
        return ("1e-2",)
    return tuple(out)


def _extract_bill_metrics(res: Dict[str, Any]) -> Dict[str, Any]:
    """Extract normalized `(Q, Q_disjoint, T, T_num, T_den)` from either standard `bill` or `compose` `evaluations`."""
    if isinstance(res.get("bill"), dict):
        bill = res["bill"]
        t_val = bill.get("T")
        if t_val is None and bill.get("T_num") is not None and bill.get("T_den") is not None:
            t_val = int(bill["T_num"]) / int(bill["T_den"])
        elif t_val is None and bill.get("T_ceil") is not None:
            t_val = float(bill["T_ceil"])
        return {
            "Q": bill.get("Q"),
            "Q_disjoint": bill.get("Q_disjoint"),
            "T": t_val,
            "T_num": bill.get("T_num"),
            "T_den": bill.get("T_den"),
        }
    evals = res.get("evaluations")
    if isinstance(evals, list) and evals and isinstance(evals[0], dict):
        insts = evals[0].get("instances")
        if isinstance(insts, list) and insts and isinstance(insts[0], dict):
            inst = insts[0]
            price = inst.get("price") or {}
            t_val = price.get("T_model")
            if t_val is None:
                base_s = (inst.get("charges") or {}).get("base_T")
                t_val = float(int(base_s)) if base_s is not None else None
            return {
                "Q": inst.get("Q_live", inst.get("Q")),
                "Q_disjoint": inst.get("Q"),
                "T": t_val,
                "T_num": None,
                "T_den": None,
            }
    return {"Q": None, "Q_disjoint": None, "T": None, "T_num": None, "T_den": None}


def _build_cli_request(
    canonical_sub: Dict[str, Any],
    board: str,
    delta: str,
    *,
    is_shave: bool,
) -> Dict[str, Any]:
    """Build a canonical `forshor --clean --envelope-v2` request for `(board, delta)`."""
    if board == "compose" or (board == "full" and needs_compose_route(canonical_sub)):
        return build_compose_cli_request(canonical_sub, delta)
    req = canonical_sub["request"]
    submitted = _normalize_submitted_selectors(
        canonical_sub.get("submitted") or {},
        req["mode"],
    )
    cli_req: Dict[str, Any] = {
        "board": board,
        "request": req,
        "submitted": _submitted_for_board_delta(submitted, board, delta),
    }
    if board == "full":
        ppe = canonical_sub.get("phaseProductEntry")
        if ppe is not None:
            cli_req["phaseProductEntry"] = ppe
        else:
            cli_req["experiment"] = True
        if "power_order" in canonical_sub:
            cli_req["power_order"] = canonical_sub["power_order"]
    if not (is_shave and delta == "1e-2"):
        cli_req["delta"] = delta
    return cli_req


def _price_compose_fitting_pool(canonical_sub: Dict[str, Any], delta: str, cli_req: Dict[str, Any], binary: Path,
                                catalog_path: Optional[Path], call_cli: Any):
    """Price a composed run at `delta`. A pool the participant did not declare is re-fitted once from what ForShor-Rust
    says the ledger needs (its `error_limit` refusal's `required_ppb`, or the priced reply's combined ceiling): the
    exporter's own rule, `export_site_v2.price_compose_fitting_pool`. A declared pool is never changed. The verification
    and its cold re-verify both price through here, so they send the binary the same pool.

    Returns `(cli_req, envelope, result, ceiling, refit)`; `refit` is the re-fit record or None."""
    def _send(req: Dict[str, Any]):
        env, res = call_cli(binary, req, catalog_path)
        _refuse_a2z_result(res)
        return env, res
    return export_site_v2.price_compose_fitting_pool(canonical_sub, delta, cli_req, _send)


def _not_priced(where: str, why: str) -> StrictSubmissionError:
    return StrictSubmissionError(
        f"{NOT_PRICED_CODE}: the ForShor-Rust result {where} is not priced ({why}); "
        "only a result with a complete bill (Q, T and the Qualtran cross-check) is verified or published"
    )


def _is_positive_int(val: Any) -> bool:
    return isinstance(val, int) and not isinstance(val, bool) and val > 0


def _is_positive_number(val: Any) -> bool:
    if isinstance(val, bool) or not isinstance(val, (int, float)):
        return False
    return math.isfinite(float(val)) and val > 0


def _require_priced_bill(bill: Dict[str, Any], where: str) -> None:
    """Refuse a bill that claims acceptance without a price: Q and T present and positive, and a priced state."""
    state = bill.get("state")
    if isinstance(state, str) and state in UNPRICED_STATES:
        raise _not_priced(where, f"state {state}")
    missing = [k for k, ok in (("Q", _is_positive_int(bill.get("Q"))), ("T", _is_positive_number(bill.get("T")))) if not ok]
    if missing:
        raise _not_priced(where, "no " + " and no ".join(missing))


def _find_a2z_marker(node: Any, depth: int = 0) -> bool:
    """True when a CLI result's binding/product/composition says it built an A^2 Z squarer circuit."""
    if depth > 12:
        return False
    if isinstance(node, dict):
        for key, val in node.items():
            if key == "ptp_squarer_a2z" and val is True:
                return True
            if key in ("route_scope", "basis") and isinstance(val, str) and "squarer_a2z" in val:
                return True
            if key == "squarer_a2z" and val:
                return True
            if isinstance(val, (dict, list)) and _find_a2z_marker(val, depth + 1):
                return True
    elif isinstance(node, list):
        return any(_find_a2z_marker(v, depth + 1) for v in node[:4096])
    return False


def _refuse_a2z_result(res: Dict[str, Any]) -> None:
    if any(_find_a2z_marker(res.get(k)) for k in ("binding", "product", "composition", "bill")):
        raise StrictSubmissionError(A2Z_REFUSAL)


def require_publishable_record(v: Dict[str, Any]) -> None:
    """Defense in depth before archiving: every recorded bill priced and the Qualtran cross-check present and agreeing."""
    bills = v.get("bills")
    if not isinstance(bills, dict) or not bills:
        raise _not_priced("in this verification", "no bill")
    for key, bill in bills.items():
        if not isinstance(bill, dict):
            raise _not_priced(f"for {key}", "no bill")
        _require_priced_bill(bill, f"for {key}")
    qt = v.get("qualtranCheck")
    if not isinstance(qt, dict) or qt.get("checked") is not True or qt.get("agree") is not True:
        raise _not_priced("in this verification", "no Qualtran cross-check")
    canonical = v.get("canonicalSubmission")
    if _find_a2z_marker(canonical):
        raise StrictSubmissionError(A2Z_REFUSAL)


def require_request_matches_bills(pub_req: Dict[str, Any], bills: Dict[str, Any]) -> None:
    """The published request is the sealed verification, row for row (RuntimeError, a pipeline fault, otherwise).

    The rows are exactly the board's delta set of the sealed bills (`export_site_v2.board_delta_set`: all four presets or 1e-2
    alone), and every row's Q and T are its bill's (T to 1e-9 relative): no route publishes a price the cold re-verified
    binary bill does not carry."""
    by_board: Dict[str, List[str]] = {}
    for key in bills:
        b, d = key.split("/", 1)
        by_board.setdefault(b, []).append(d)
    want = {f"{b}/{d}" for b, ds in by_board.items() for d in export_site_v2.board_delta_set(ds)}
    priced = pub_req.get("priced") or []
    got = {f"{p['board']}/{p['delta']}" for p in priced}
    if got != want or len(got) != len(priced):
        raise RuntimeError(f"the publish request prices {sorted(got)}, the sealed verification's board delta set is {sorted(want)}")
    for p in priced:
        key = f"{p['board']}/{p['delta']}"
        bill, row = bills[key], p["row"]
        if row.get("qubits") != bill.get("Q"):
            raise RuntimeError(f"the published {key} row has Q {row.get('qubits')}, its sealed bill {bill.get('Q')}")
        if not (_is_positive_number(row.get("T")) and _is_positive_number(bill.get("T"))
                and math.isclose(float(row["T"]), float(bill["T"]), rel_tol=1e-9)):
            raise RuntimeError(f"the published {key} row has T {row.get('T')}, its sealed bill {bill.get('T')}")


# ---------------------------------------------------------------- verify-only
def verify_only(
    *,
    source_path: Path,
    binary: Path,
    login: str,
    verification_out: Path,
    result_out: Path,
    legacy_compat: bool = False,
    summary_path: Optional[Path] = None,
    catalog_path: Optional[Path] = None,
    pin_path: Optional[Path] = None,
    seal_key_file: Optional[Path] = None,
    ir_compiler_path: Optional[Path] = None,
    require_circuit_ir: bool = False,
    runner: Optional[export_site_v2.CliRunner] = None,
    created_at: Optional[str] = None,
) -> Dict[str, Any]:
    """Run zero-Lean ForShor-Rust verification and emit `forshor.rust-policy-verification/v1`."""
    source_path = Path(source_path)
    if source_path.is_symlink():
        raise StrictSubmissionError(f"{source_path} must be a regular file, not a symbolic link")
    if not source_path.is_file():
        raise StrictSubmissionError(f"{source_path} is not a regular file")
    size_bytes = source_path.stat().st_size
    size_limit = legacy_lean_bridge.policy_source.MAX_BYTES if legacy_compat else MAX_SUBMISSION_BYTES
    if size_bytes > size_limit:
        raise StrictSubmissionError(
            f"submission file is {size_bytes:,} bytes; limit is {size_limit:,} bytes"
        )
    raw_bytes = source_path.read_bytes()
    source_sha = hashlib.sha256(raw_bytes).hexdigest()

    if legacy_compat:
        source_text = raw_bytes.decode("utf-8")
        canonical_sub = legacy_lean_bridge.translate_lean_source(source_text)
        canonical_sub = validate_submission_doc(canonical_sub)
        source_format = "Policy.lean"
        rel_source_path = "TableGeneration/Submission/Policy.lean"
    else:
        canonical_sub = parse_strict_submission_json(raw_bytes)
        source_text = raw_bytes.decode("utf-8")
        source_format = "policy.json"
        rel_source_path = "Submission/policy.json"

    summary_text: Optional[str] = None
    summary_sha: Optional[str] = None
    summary_bytes_len: Optional[int] = None
    if summary_path is not None and (summary_path.exists() or summary_path.is_symlink()):
        s_data, s_why = summary_tex.inspect_file(summary_path)
        if s_why:
            raise StrictSubmissionError(s_why)
        if s_data is not None:
            summary_text = s_data.decode("utf-8")
            summary_sha = summary_tex.sha256(s_data)
            summary_bytes_len = len(s_data)

    board = canonical_sub["board"]
    if board == "compose":
        title = canonical_sub.get("title") or "ForShor-Rust Compose submission"
        policy_digest = epoch_rust.sha256_canonical(
            {k: v for k, v in canonical_sub.items() if k not in WRAPPER_ONLY_KEYS}
        )
        policy_json: Dict[str, Any] = {
            "name": title,
            "mode": "Compose",
            "modules": canonical_sub["modules"],
            "use": canonical_sub["use"],
        }
        mode_name = "Compose"
        band_count = sum(
            len(m["bands"])
            for m in canonical_sub["modules"].values()
            if isinstance(m, dict) and isinstance(m.get("bands"), list)
        )
        has_tree = any(isinstance(m, dict) and "tree" in m for m in canonical_sub["modules"].values())
        submitted: Dict[str, Any] = {}
        is_shave = any(
            isinstance(m, dict) and m.get("overflow") == "shave"
            for m in canonical_sub["modules"].values()
        )
    else:
        req = canonical_sub["request"]
        compiled = export_site_v2.CompiledPolicy(
            req,
            title=canonical_sub.get("title") or f"ForShor-Rust {req['mode']} submission",
        )
        policy_digest = compiled.policy_digest
        policy_json = compiled.policy_json
        mode_name = req["mode"]
        band_count = len(req["bands"])
        has_tree = "tree" in req
        submitted = _normalize_submitted_selectors(
            canonical_sub.get("submitted") or {},
            req["mode"],
        )
        is_shave = req.get("overflow") == "shave"

    pin = epoch_rust.load_pin(pin_path)
    rel = epoch_rust.verifier_release(pin)
    # Every reply must be for the board's instance: the binary's own flags decide, the harness's reading cross-checks.
    call_cli = export_site_v2.board_instance_runner(runner or export_site_v2.run_forshor_clean)
    boards, _ = _resolve_intake_boards(canonical_sub, submitted)

    bills: Dict[str, Any] = {}
    skipped_boards: List[Dict[str, Any]] = []
    first_env: Optional[Dict[str, Any]] = None
    circuit_ir_doc: Optional[Dict[str, Any]] = None

    for b in boards:
        if _is_compose_route(canonical_sub, b):
            # A catalytic cutoff that keeps no leaf on any step is refused before the design is priced.
            probe_req = _build_cli_request(canonical_sub, b, canonical_sub.get("delta", "1e-2"), is_shave=is_shave)
            if export_site_v2.catalytic_cutoff_keeps_no_leaf(binary, probe_req, catalog_path, call_cli):
                raise StrictSubmissionError(CATALYTIC_CUTOFF_REFUSAL)
            break
    for b in boards:
        def _price(delta: str, b: str = b) -> Tuple[Dict[str, Any], Dict[str, Any], Dict[str, Any], Dict[str, Any]]:
            cli_req = _build_cli_request(canonical_sub, b, delta, is_shave=is_shave)
            refit: Optional[Dict[str, Any]] = None
            if _is_compose_route(canonical_sub, b):
                # ForShor-Rust's combined ceiling (pool + reservations + driver omission + preparation + IQFT) must stay
                # strictly below delta / 2 (and within a declared limit_ppb). A pool the participant did not declare is
                # re-fitted once from what the binary says the ledger needs; a fanned-out delta that still does not fit is
                # not priced, the declared delta is refused.
                cli_req, env, res, ceiling, refit = _price_compose_fitting_pool(
                    canonical_sub, delta, cli_req, binary, catalog_path, call_cli)
                # Owner ruling (2026-12-26): the verdict is exact, the ledger's exact total strictly below delta / 2.
                if not export_site_v2.compose_error_within_budget(res, delta, limit_ppb=cli_req.get("limit_ppb")):
                    if delta != canonical_sub.get("delta", "1e-2"):
                        raise export_site_v2.DeltaUnfunded(delta)
                    raise _compose_budget_refusal(delta, ceiling_ppb=export_site_v2.compose_error_total_text(res))
                if is_shave:
                    # The ancilla-free census the publisher prints (`composeSpec.ancillaFree`): every product site on the
                    # ancilla-free kernel with its Toffoli-class cost, the sites adding up to the price (RULE-284).
                    try:
                        export_site_v2.compose_af_census(res, None)
                    except ValueError as exc:
                        raise StrictSubmissionError(str(exc)) from None
            else:
                env, res = call_cli(binary, cli_req, catalog_path)
                _refuse_a2z_result(res)
            metrics = _extract_bill_metrics(res)
            bill_rec: Dict[str, Any] = {
                "Q": metrics["Q"],
                "T": metrics["T"],
                "T_num": metrics["T_num"],
                "T_den": metrics["T_den"],
                "state": res.get("state"),
                "cli_board": cli_req["board"],
                "c_post": env.get("c_post", "UNPRICED"),
                "assurance_grade": env.get("assurance_grade", "S5"),
                "cost_basis": env.get("cost_basis", "FIT"),
            }
            if metrics["Q_disjoint"] is not None:
                bill_rec["Q_disjoint"] = metrics["Q_disjoint"]
            if refit is not None:
                # The sealed receipt shows that the harness-derived pool was re-fitted, from what to what, and why.
                bill_rec["pool_refit"] = refit
            _require_priced_bill(bill_rec, f"for board {cli_req['board']} at delta {delta}")
            return cli_req, env, res, bill_rec

        # The board's delta rule (`export_site_v2.fan_out_deltas`, shared with the exporter): all four presets, or 1e-2
        # alone when a tighter one is unfunded, so the sealed bills are exactly the rows the exporter publishes.
        try:
            board_priced = export_site_v2.fan_out_deltas(_deltas_for_intake_board(canonical_sub, b), _price)
        except export_site_v2.ForShorRefusal as exc:
            # An adaptive-b3 primitive whose sites the pinned atlas certifies on the submission's own board but not over
            # a whole order-finding run: the boards that price publish and that row does not (`b3_atlas_board_skip`).
            skip = export_site_v2.b3_atlas_board_skip(b, board, submitted, exc)
            if skip is None:
                raise
            skipped_boards.append(skip)
            continue
        for delta, (_cli, env, res, bill_rec) in board_priced:
            if first_env is None:
                first_env = env
            if circuit_ir_doc is None and isinstance(res.get("circuit_ir"), dict):
                circuit_ir_doc = res["circuit_ir"]
            elif circuit_ir_doc is None and isinstance(env.get("circuit_ir"), dict):
                circuit_ir_doc = env["circuit_ir"]
            bills[f"{b}/{delta}"] = bill_rec

    if skipped_boards:
        boards = [b for b in boards if b not in {rec["board"] for rec in skipped_boards}]
        if not boards:
            raise RuntimeError("every board was skipped; a submission's own board is never skipped")
    assert first_env is not None

    qualtran_check: Dict[str, Any]
    if circuit_ir_doc is not None:
        qt_sum = qualtran_crosscheck.verify_circuit_ir(
            circuit_ir_doc,
            ir_compiler_path=ir_compiler_path,
        )
        qualtran_check = {
            "checked": True,
            "agree": True,
            "verifierBackend": qt_sum["verifier_backend"],
            "circuitIrSha256": qt_sum["circuit_ir_sha256"],
            "deltaQ": qt_sum["delta_q"],
            "deltaToffoliAnd": qt_sum["delta_toffoli_and"],
            "deltaRot": qt_sum["delta_rot"],
            "deltaT": qt_sum["delta_t"],
            "circuitIr": circuit_ir_doc,
        }
    else:
        # `require_circuit_ir` is kept for callers; the cross-check is now always required (an unchecked bill is unpriced).
        raise _not_priced("for this policy", "no circuit IR, so no Qualtran cross-check")

    bin_sha = export_site_v2.sha256_file(binary) if binary.is_file() else hashlib.sha256(str(binary).encode()).hexdigest()
    canonical_sub_sha = epoch_rust.sha256_canonical(canonical_sub)
    ts = created_at or datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    verification: Dict[str, Any] = {
        "schema": VERIFICATION_SCHEMA,
        "route": "rust_v2",
        "login": login,
        "board": board,
        "boards": boards,
        "mode": mode_name,
        "digest": policy_digest,
        "policy": policy_json,
        "sourceFormat": source_format,
        "sourcePath": rel_source_path,
        "sourceText": source_text,
        "sourceSha256": source_sha,
        "canonicalSubmission": canonical_sub,
        "canonicalSubmissionSha256": canonical_sub_sha,
        "forshorRust": {
            "repo": rel["repo"],
            "version": rel["version"],
            "commit": rel["commit"],
            "edition": str(rel["edition"] if catalog_path is not None else (first_env.get("edition") or rel["edition"])),
            "inputSha256": str(first_env.get("input_sha256") or canonical_sub_sha),
            "assuranceGrade": str(first_env.get("assurance_grade") or "S5"),
            "costBasis": str(first_env.get("cost_basis") or "FIT"),
            "c_post": str(first_env.get("c_post", "UNPRICED")),
            "s5Modules": [k["sfCheckModule"] for k in pin["s5Kernels"]],
            "binarySha256": bin_sha,
        },
        "qualtranCheck": qualtran_check,
        "bills": bills,
        "createdAt": ts,
    }
    if summary_text is not None:
        verification["summarySource"] = summary_text
        verification["summarySha256"] = summary_sha
        verification["summaryBytes"] = summary_bytes_len

    if skipped_boards:
        # The rows this submission does not publish, and why: the exporter drops the same boards and the publish request
        # carries the record, so the receipt and the published rows name the same set.
        verification["skippedBoards"] = skipped_boards
    key_bytes = _read_seal_key(seal_key_file)
    verification["seal"] = compute_seal(verification, key_bytes=key_bytes)

    verification_out.parent.mkdir(parents=True, exist_ok=True)
    verification_out.write_text(json.dumps(verification, indent=2, sort_keys=True) + "\n", encoding="utf-8")

    result_doc: Dict[str, Any] = {
        "verified": True,
        "schema": VERIFICATION_SCHEMA,
        "policy": {
            "digest": policy_digest,
            "mode": mode_name,
            "board": board,
            "boards": boards,
            "bands": band_count,
            "tree": has_tree,
            "sourceFormat": source_format,
            "assuranceGrade": verification["forshorRust"]["assuranceGrade"],
            "qualtranChecked": bool(qualtran_check["checked"]),
            "qualtranAgree": qualtran_check["agree"],
            "sealSha256": verification["seal"]["sha256"],
        },
        "summarySha256": summary_sha,
    }
    if skipped_boards:
        result_doc["policy"]["skippedBoards"] = skipped_boards
    result_out.parent.mkdir(parents=True, exist_ok=True)
    result_out.write_text(json.dumps(result_doc, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return result_doc


# ---------------------------------------------------------------- publish-from
def reverify_record(v: Dict[str, Any], *, binary: Path, login: str, catalog_path: Optional[Path] = None,
                    pin_path: Optional[Path] = None, seal_key_file: Optional[Path] = None,
                    ir_compiler_path: Optional[Path] = None, runner: Optional[export_site_v2.CliRunner] = None) -> Dict[str, Any]:
    """Verify the exact source a record carries again, with `verify_only` under this checkout's rules and `binary`, and
    return that new verification (its `ciVerification` and `createdAt` carried over from `v`). `v` needs only the source:
    `sourceFormat`, `sourceText` (bound by `sourceSha256`) and, if the submission has one, `summarySource`. A refusal
    under this checkout's rules is raised as `verify_only` raises it: a verdict."""
    import tempfile

    source = v.get("sourceText")
    if not isinstance(source, str) or hashlib.sha256(source.encode("utf-8")).hexdigest() != v.get("sourceSha256"):
        raise ValueError("cannot verify again: the record does not carry its exact source")
    legacy = v.get("sourceFormat") == "Policy.lean"
    if not legacy and v.get("sourceFormat") != "policy.json":
        raise ValueError(f"unsupported sourceFormat {v.get('sourceFormat')!r}")
    with tempfile.TemporaryDirectory(prefix="rust-reverify-") as tmp:
        work = Path(tmp)
        src = work / ("Policy.lean" if legacy else "policy.json")
        src.write_bytes(source.encode("utf-8"))
        summary_path = None
        if isinstance(v.get("summarySource"), str):
            summary_path = work / "summary.tex"
            summary_path.write_bytes(v["summarySource"].encode("utf-8"))
        verify_only(source_path=src, binary=binary, login=login, verification_out=work / "verification.json",
                    result_out=work / "result.json", legacy_compat=legacy, summary_path=summary_path, catalog_path=catalog_path,
                    pin_path=pin_path, seal_key_file=seal_key_file, ir_compiler_path=ir_compiler_path, runner=runner,
                    created_at=v.get("createdAt") if isinstance(v.get("createdAt"), str) else None)
        fresh = json.loads((work / "verification.json").read_text(encoding="utf-8"))
    if fresh.get("sourceSha256") != v.get("sourceSha256"):
        raise ValueError("verifying again changed the source digest")
    if "ciVerification" in v:
        fresh["ciVerification"] = v["ciVerification"]
    return fresh


def cold_reprice_mismatch(sub: Dict[str, Any], bills: Dict[str, Any], *, binary: Path, catalog_path: Optional[Path],
                          call_cli: Any) -> Optional[str]:
    """Re-price every recorded `board/delta` bill of `sub` with `binary`: None when each comes back identical (Q, T and the
    exact rational T and disjoint Q where recorded), else the first difference."""
    if sub["board"] == "compose":
        is_shave = any(isinstance(m, dict) and m.get("overflow") == "shave" for m in (sub.get("modules") or {}).values())
    else:
        is_shave = sub["request"].get("overflow") == "shave"
    for bd_key, recorded_bill in bills.items():
        b_name, delta = bd_key.split("/", 1)
        cli_req = _build_cli_request(sub, b_name, delta, is_shave=is_shave)
        if _is_compose_route(sub, b_name):
            _, _, cold_res, _, _ = _price_compose_fitting_pool(sub, delta, cli_req, binary, catalog_path, call_cli)
        else:
            _, cold_res = call_cli(binary, cli_req, catalog_path)
        cold_bill = _extract_bill_metrics(cold_res)
        for k in ("Q", "T"):
            if cold_bill.get(k) != recorded_bill.get(k):
                return f"cold re-verify {k} mismatch on {bd_key}: cold={cold_bill.get(k)} != recorded={recorded_bill.get(k)}"
        for rat_k in ("T_num", "T_den", "Q_disjoint"):
            if recorded_bill.get(rat_k) is not None and cold_bill.get(rat_k) != recorded_bill.get(rat_k):
                return f"cold re-verify {rat_k} mismatch on {bd_key}"
    return None


def archived_bills_reprice(archive: Path, row_id: str, *, binary: Path, catalog_path: Optional[Path], call_cli: Any) -> bool:
    """Parity witness for one published row (`epoch_rust.require_parity_covers`): True when the row's archived ForShor-Rust
    verification re-prices identically, bill for bill, with `binary`. False when it does not, or when the archive holds no
    native ForShor-Rust record for it (nothing to compare)."""
    if not _HEX40_RE.fullmatch(str(row_id)):
        return False
    base = Path(archive) / archive_policy.DIR / row_id
    try:
        rec = json.loads((base / "verification.json").read_text(encoding="utf-8"))
        if not isinstance(rec, dict) or rec.get("schema") != VERIFICATION_SCHEMA or not rec.get("bills"):
            return False
        legacy = rec.get("sourceFormat") == "Policy.lean"
        source = (base / ("Policy.lean" if legacy else "Submission.policy.json")).read_text(encoding="utf-8")
        if hashlib.sha256(source.encode("utf-8")).hexdigest() != rec.get("sourceSha256"):
            return False
        sub = (validate_submission_doc(legacy_lean_bridge.translate_lean_source(source)) if legacy
               else parse_strict_submission_json(source.encode("utf-8")))
        if epoch_rust.sha256_canonical(sub) != rec.get("canonicalSubmissionSha256"):
            return False
        return cold_reprice_mismatch(sub, rec["bills"], binary=binary, catalog_path=catalog_path, call_cli=call_cli) is None
    except Exception:  # noqa: BLE001 -- any failure means "not shown identical", which the gate treats as uncovered
        return False


def publish_from(
    *,
    verification_path: Path,
    binary: Path,
    login: str,
    pull: int,
    head_sha: str,
    run_id: str,
    archive_checkout: Path,
    out_path: Path,
    mode_profile: str = "rust_v21",
    publisher_url: Optional[str] = None,
    publisher_token: Optional[str] = None,
    sidecar_out: Optional[Path] = None,
    catalog_path: Optional[Path] = None,
    pin_path: Optional[Path] = None,
    seal_key_file: Optional[Path] = None,
    ir_compiler_path: Optional[Path] = None,
    runner: Optional[export_site_v2.CliRunner] = None,
    fetch_state: Optional[Callable[[], Dict[str, Any]]] = None,
    send_request: Optional[Callable[[Dict[str, Any]], Dict[str, Any]]] = None,
    refresh_archive_fn: Optional[Callable[[], Tuple[List[str], str]]] = None,
    local_archive_only: bool = False,
    archive_token: Optional[str] = None,
    submitted_at: Optional[str] = None,
    reverify: bool = False,
    parity_archive: Optional[Path] = None,
    head_current: Optional[Callable[[], bool]] = None,
    reprice: bool = False,
) -> Dict[str, Any]:
    """Cold re-verify `forshor.rust-policy-verification/v1`, archive append-only, and publish via `publish_v2_with_recovery`.

    `reverify` (the trusted workflow sets it when the verification did not run under main's own verification identity,
    publication.js `archive`): the record's exact source is verified again here, by `verify_only` under this checkout's
    rules and binary, and that verification is the one archived and published. The record then only has to carry the
    exact source (bound to the pull request's head by the workflow). The same happens, without the flag, when a record
    from another release does not re-price identically under this binary (an epoch change that moves a price).

    The published rows name the release of THIS binary (`epoch_rust.release_of_binary`): the one that re-priced every
    recorded bill identically and priced the publish request, whatever release the record itself names.

    `reprice` (the operator re-price, `scripts/ci/reprice_submission.py`): the request is built for `POST /v2/reprice`.
    While rows whose price the compatible verifier changes still carry their earlier price, only a re-price may publish
    under it (`epoch_rust.require_parity_covers`), and a re-price of such a row must land on the price its parity report
    gives (`epoch_rust.require_reprice_matches_report`)."""
    if not _HEX40_RE.fullmatch(head_sha):
        raise ValueError(f"head_sha must be 40 lowercase hex chars, got {head_sha!r}")

    v = json.loads(verification_path.read_text(encoding="utf-8"))
    if not isinstance(v, dict) or v.get("schema") != VERIFICATION_SCHEMA:
        raise ValueError(f"expected verification schema {VERIFICATION_SCHEMA!r}")
    if v.get("login") != login:
        raise ValueError(f"verification login {v.get('login')!r} != trusted PR author {login!r}")

    source_text = v.get("sourceText")
    if not isinstance(source_text, str) or not source_text.strip():
        raise ValueError("verification missing sourceText")
    if hashlib.sha256(source_text.encode("utf-8")).hexdigest() != v.get("sourceSha256"):
        raise ValueError("verification sourceSha256 does not match sourceText")

    # Verify optional summary.tex
    summary_text = v.get("summarySource")
    if summary_text is not None or "summarySha256" in v:
        if not isinstance(summary_text, str):
            raise ValueError("verification summarySha256 present without summarySource")
        s_bytes = summary_text.encode("utf-8")
        s_why = summary_tex.problem(s_bytes)
        if s_why:
            raise ValueError(f"invalid summary.tex in verification: {s_why}")
        if summary_tex.sha256(s_bytes) != v.get("summarySha256") or len(s_bytes) != v.get("summaryBytes"):
            raise ValueError("verification summarySha256/summaryBytes mismatch")

    key_bytes = _read_seal_key(seal_key_file)
    call_cli = runner or export_site_v2.run_forshor_clean
    reverify_kw = dict(binary=binary, login=login, catalog_path=catalog_path, pin_path=pin_path, seal_key_file=seal_key_file,
                       ir_compiler_path=ir_compiler_path, runner=call_cli)
    reverified = False
    if reverify:
        v = reverify_record(v, **reverify_kw)
        reverified = True
    verify_seal(v, key_bytes=key_bytes)

    # Cold re-parse submission from exact sourceText!
    if v.get("sourceFormat") == "Policy.lean":
        re_sub = validate_submission_doc(legacy_lean_bridge.translate_lean_source(source_text))
    elif v.get("sourceFormat") == "policy.json":
        re_sub = parse_strict_submission_json(source_text.encode("utf-8"))
    else:
        raise ValueError(f"unsupported sourceFormat {v.get('sourceFormat')!r}")

    if epoch_rust.sha256_canonical(re_sub) != v.get("canonicalSubmissionSha256"):
        raise ValueError("cold re-parse of sourceText disagrees with canonicalSubmissionSha256")

    # Cold re-verify Qualtran IR if carried.
    qt_record = v.get("qualtranCheck") or {}
    qt_summary: Optional[Dict[str, Any]] = None
    if qt_record.get("checked") and isinstance(qt_record.get("circuitIr"), dict):
        qt_summary = qualtran_crosscheck.verify_circuit_ir(
            qt_record["circuitIr"],
            ir_compiler_path=ir_compiler_path,
        )
        if qt_summary["circuit_ir_sha256"] != qt_record.get("circuitIrSha256"):
            raise ValueError("cold Qualtran circuit_ir_sha256 mismatch")

    # Cold re-run CLI across every bill in verification record and assert exact parity (a record just verified here
    # was priced by this binary in this process: nothing to compare).
    pin = epoch_rust.load_pin(pin_path)
    cold_sha = export_site_v2.sha256_file(binary) if Path(binary).is_file() else None
    cold_rel = epoch_rust.release_of_binary(pin, cold_sha)
    if not reverified:
        mismatch = cold_reprice_mismatch(re_sub, v.get("bills") or {}, binary=binary, catalog_path=catalog_path, call_cli=call_cli)
        if mismatch is not None:
            fr = v.get("forshorRust") or {}
            if cold_rel is not None and (fr.get("commit"), fr.get("edition")) != (cold_rel["commit"], cold_rel["edition"]):
                # A record of another release whose price this release moves (an epoch change): verify the exact source
                # again under this checkout's rules and publish that verification, priced by this binary.
                v = reverify_record(v, **reverify_kw)
                reverified = True
                verify_seal(v, key_bytes=key_bytes)
                re_sub = v["canonicalSubmission"]
            else:
                raise ValueError(mismatch)
    qt_record = v.get("qualtranCheck") or {}
    if reverified and not reverify:   # re-verified by the fallback above: its own Qualtran IR
        qt_summary = None
        if qt_record.get("checked") and isinstance(qt_record.get("circuitIr"), dict):
            qt_summary = qualtran_crosscheck.verify_circuit_ir(qt_record["circuitIr"], ir_compiler_path=ir_compiler_path)

    # Defense in depth: an unpriced or unchecked record is never archived or published.
    require_publishable_record(v)
    sealed_deltas: Dict[str, List[str]] = {}
    for bd_key in (v.get("bills") or {}):
        b_name, delta = bd_key.split("/", 1)
        sealed_deltas.setdefault(b_name, []).append(delta)

    rust_release: Optional[Dict[str, str]] = None
    if mode_profile == "rust_v21":
        fr_rec = v.get("forshorRust") or {}
        rec_bin_sha = fr_rec.get("binarySha256")
        if cold_rel is not None:
            # This binary is an accepted release of the pin's epoch and re-priced every recorded bill identically (or
            # verified the source itself): the row belongs to the pin's epoch (its model) and names the release that
            # priced it. The record's own release does not matter any more, so a record archived under an older
            # release (one whose publication was refused before an epoch migration) publishes once it re-prices
            # identically, at this epoch and at any later one.
            model = epoch_rust.forshor_rust_model(pin)
            if not cold_rel["own"]:
                rust_release = {"commit": cold_rel["commit"], "edition": cold_rel["edition"]}
        elif cold_sha is None or cold_sha == rec_bin_sha:
            # A binary the pin does not name that is the record's own (a local or test binary): the record keeps the
            # model of its own release, which the publisher refuses unless that is the live model.
            model = epoch_rust.forshor_rust_model(
                pin,
                commit=str(fr_rec.get("commit") or pin["commit"]),
                edition=str(fr_rec.get("edition") or pin["edition"]),
                binary_sha256=str(rec_bin_sha) if isinstance(rec_bin_sha, str) and _HEX64_RE.fullmatch(rec_bin_sha) else None,
            )
            compat = epoch_rust.accepted_releases(pin)[1:]
            if any(fr_rec.get("commit") == r["commit"] and fr_rec.get("edition") == r["edition"] and rec_bin_sha in r["binaries"]
                   for r in compat):
                model = epoch_rust.forshor_rust_model(pin)
                rust_release = {"commit": str(fr_rec["commit"]), "edition": str(fr_rec["edition"])}
        else:
            raise RuntimeError(f"the publishing binary (sha256 {cold_sha}) is not a ForShor-Rust release the pinned epoch "
                               "accepts, so it cannot price a published row")
    else:
        model = dict(export_site_v2.DEFAULT_MODEL)

    eval_key = hashlib.sha256(f"{head_sha}:{run_id}:{pull}".encode("utf-8")).hexdigest()
    eff_submitted_at = submitted_at or str(v.get("createdAt") or datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"))
    metadata: Dict[str, Any] = {
        "kind": "rust-policy",
        "headSha": head_sha,
        "runId": str(run_id),
        "githubLogin": login,
        "pullRequest": pull,
        "evaluationKey": eval_key,
        "policyDigest": v["digest"],
    }

    sidecar_holder: Dict[str, Any] = {}
    archive_holder: Dict[str, Any] = {}

    def _price_once() -> Dict[str, Any]:
        legacy_prov = (
            {"epoch": epoch_rust.LEGACY_EPOCH, "submissionId": head_sha}
            if v.get("sourceFormat") == "Policy.lean"
            else None
        )
        pub_req, sidecar = export_site_v2.export_publish_request(
            re_sub,
            binary,
            mode_profile=mode_profile,
            github_login=login,
            submission_number=1,
            head_sha=head_sha,
            primitive_from=re_sub.get("phaseProductEntry"),
            pr_number=pull,
            run_id=int(run_id) if str(run_id).isdigit() else 1,
            submitted_at=eff_submitted_at,
            evaluated_at=eff_submitted_at,
            model=model,
            catalog_path=catalog_path,
            runner=call_cli,
            seal_sha256=v["seal"]["sha256"],
            circuit_ir_sha256=qt_record.get("circuitIrSha256"),
            qualtran_summary=qt_summary,
            legacy_provenance=legacy_prov,
            archive_commit=archive_holder.get("commit"),
            rust_release=rust_release,
            sealed_deltas=sealed_deltas if mode_profile == "rust_v21" else None,
            skipped_boards=v.get("skippedBoards") or None,
        )
        if mode_profile == "rust_v21":
            require_request_matches_bills(pub_req, v.get("bills") or {})
        sidecar_holder["sidecar"] = sidecar
        return pub_req

    if fetch_state is None:
        if not publisher_url:
            raise ValueError("publisher_url is required unless fetch_state is supplied")
        token = publisher_token or os.environ["PUBLISHER_TOKEN"]
        base_url = publisher_url.rstrip("/")
        from publish import request_json  # noqa: E402

        fetch_state = lambda: request_json(base_url + "/v2/state", token)
        send_request = send_request or (lambda payload: request_json(base_url + "/v2/publish", token, payload))
    assert send_request is not None

    # Publishability preflight BEFORE the append-only archive write: a retired submission, the reserved handle, or a
    # live epoch built for another model is refused with nothing archived (an archived-but-unpublished entry would
    # otherwise count as a prior submission when the same policy is submitted again). The request is priced here too,
    # so an export refusal also leaves nothing archived; the recovery loop re-reads the state and refreshes the
    # archive view and `archiveCommit` on every send.
    pre_state = fetch_state()
    already = publish_v2.already_published(pre_state, metadata)
    template: Optional[Dict[str, Any]] = None
    if not already:
        publish_v2.policy_name(pre_state, metadata["githubLogin"])
        publish_v2.check_model(pre_state, model)
        if rust_release is not None:
            # Decision 4 (2026-12-24): a row the compatible release priced enters the epoch only while the compatible
            # release is shown to price every row the epoch's own release priced identically: the pinned parity report,
            # or for a row it predates, a re-price of that row's archived bills by this binary. Checked before anything
            # is archived; a gap is the pipeline's (`epoch_rust.ParityNotCovered`, "could not complete"), not a verdict.
            witness_root = Path(parity_archive) if parity_archive is not None else Path(archive_checkout)
            epoch_rust.require_parity_covers(pin, pre_state, pin_path=pin_path, repricing=reprice,
                                             witness=lambda row: archived_bills_reprice(
                witness_root, row, binary=binary, catalog_path=catalog_path, call_cli=call_cli))
        template = _price_once()
        if rust_release is not None and reprice:
            epoch_rust.require_reprice_matches_report(pin, head_sha, {
                f"{p.get('board')}/{p.get('delta')}": {"Q": (p.get("row") or {}).get("qubits"), "T": (p.get("row") or {}).get("T")}
                for p in template.get("priced") or []}, pin_path=pin_path)

    def _require_current_head() -> None:
        # A push to the pull request after the workflow inspected it supersedes this result: checked right before the archive write and
        # before every send, so a mid-publish push cannot publish the old head beside the new one.
        if head_current is not None and not head_current():
            raise Superseded("the pull request has a newer commit; this older result is not archived or published")

    _require_current_head()
    # Append-only archive write (preserves all 207 historical entries untouched!). It comes after the publisher's
    # state was read and the request was priced, so a request the live epoch cannot take is never archived. It is
    # idempotent for the same head commit and policy, so an already-published evaluation re-runs it harmlessly.
    if local_archive_only:
        archive_policy.write_rust_policy(
            archive_checkout,
            v,
            login=login,
            pull=pull,
            head_sha=head_sha,
            run_id=str(run_id),
            source=source_text,
            summary=summary_text,
        )
        archive_commit = "0" * 40
    else:
        arch_res = archive_policy.archive_rust_policy(
            archive_checkout,
            v,
            login=login,
            pull=pull,
            head_sha=head_sha,
            run_id=str(run_id),
            source=source_text,
            summary=summary_text,
            token=archive_token or os.environ.get("GH_TOKEN"),
        )
        archive_commit = arch_res["commit"]
    archive_holder["commit"] = archive_commit

    if refresh_archive_fn is None:
        if local_archive_only:
            refresh_archive_fn = lambda: (sorted(set(archive_policy.policy_ids(archive_checkout))), archive_commit)
        else:
            refresh_archive_fn = lambda: publish_v2._archive_view(archive_checkout)

    def _priced_template() -> Dict[str, Any]:
        return template if template is not None else _price_once()

    def _send(payload: Dict[str, Any]) -> Dict[str, Any]:
        _require_current_head()
        return send_request(payload)

    pub_result = publish_v2.publish_v2_with_recovery(
        metadata,
        model,
        fetch_state,
        _priced_template,
        refresh_archive_fn,
        _send,
    )

    if sidecar_out is not None and "sidecar" in sidecar_holder:
        sidecar_out.parent.mkdir(parents=True, exist_ok=True)
        sidecar_out.write_text(json.dumps(sidecar_holder["sidecar"], indent=2, sort_keys=True) + "\n", encoding="utf-8")

    receipt = {
        "schema": "forshor.publication/v2",
        "kind": "rust-policy",
        "evaluationKey": eval_key,
        "boards": v.get("boards") or [v["board"]],
        "policy": {
            "headSha": head_sha,
            "login": login,
            "pull": pull,
            "digest": v["digest"],
        },
        "sidecarSha256": sidecar_holder.get("sidecar", {}).get("sidecar_sha256"),
        "reverified": reverified,
        **pub_result,
    }
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(receipt, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return receipt


def _head_check(pull: int, head_sha: str) -> Callable[[], bool]:
    """`publish_from`'s `head_current` for the trusted workflow: the pull request's head on GitHub is still `head_sha` (unreadable counts
    as current; the workflow checked it just before)."""
    sys.path.insert(0, str(REPO_ROOT / "scripts" / "ci"))
    import publish_policy
    return lambda: publish_policy.head_is_current({"pullRequest": pull, "headSha": head_sha})


_REASON_CODE_RE = re.compile(r"^([a-z][a-z0-9_]{2,63}|E:[A-Za-z0-9_.:-]{1,80}): ")


def _reason_code(reason: str) -> Optional[str]:
    """The stable code a refusal sentence leads with (`not_priced: ...`, `E:ir-missing: ...`), if any."""
    m = _REASON_CODE_RE.match(reason)
    return m.group(1) if m else None


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    mode_grp = ap.add_mutually_exclusive_group(required=True)
    mode_grp.add_argument("--verify-only", action="store_true", help="Verify submission and emit signed receipt")
    mode_grp.add_argument("--publish-from", type=Path, help="Cold re-verify, archive append-only, and publish")

    ap.add_argument("--policy", type=Path, help="Path to Submission/policy.json (or Policy.lean with --legacy-compat)")
    ap.add_argument("--legacy-compat", action="store_true", help="Translate TableGeneration/Submission/Policy.lean lexically (zero Lean)")
    ap.add_argument("--summary", type=Path, default=None, help="Optional summary.tex path")
    ap.add_argument("--binary", type=Path, default=None, help="Path to pinned forshor binary (defaults to $FORSHOR_RUST_BIN)")
    ap.add_argument("--catalog", type=Path, default=None, help="Optional dynamic catalog JSON path")
    ap.add_argument("--pin", type=Path, default=None, help="Path to forshor-rust.pin.json")
    ap.add_argument("--seal-key-file", type=Path, default=None)
    ap.add_argument("--ir-compiler", type=Path, default=None)
    ap.add_argument("--require-circuit-ir", action="store_true")
    ap.add_argument("--login", required=True)
    ap.add_argument("--verification-out", type=Path, default=None)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--sidecar-out", type=Path, default=None)
    ap.add_argument("--pull", type=int, default=1)
    ap.add_argument("--head-sha", default=None)
    ap.add_argument("--run-id", default="1")
    ap.add_argument("--archive", type=Path, default=Path("archive"))
    ap.add_argument("--publisher-url", default=None)
    ap.add_argument("--mode-profile", choices=("legacy", "rust_v21"), default="rust_v21")
    ap.add_argument("--workdir", type=Path, default=None)
    ap.add_argument("--reverify", action="store_true",
                    help="with --publish-from: verify the record's exact source again under this checkout's rules and publish that")
    ap.add_argument("--head-check-pull", type=int, default=None,
                    help="with --publish-from: re-read this pull request's head (GH_TOKEN) before archiving and before each send")
    args = ap.parse_args(argv)

    bin_path = args.binary or (Path(os.environ["FORSHOR_RUST_BIN"]) if os.environ.get("FORSHOR_RUST_BIN") else None)
    if bin_path is None:
        ap.error("--binary or FORSHOR_RUST_BIN is required")

    try:
        if args.verify_only:
            if not args.policy or not args.verification_out:
                ap.error("--verify-only requires --policy and --verification-out")
            verify_only(
                source_path=args.policy,
                binary=bin_path,
                login=args.login,
                verification_out=args.verification_out,
                result_out=args.out,
                legacy_compat=args.legacy_compat,
                summary_path=args.summary,
                catalog_path=args.catalog,
                pin_path=args.pin,
                seal_key_file=args.seal_key_file,
                ir_compiler_path=args.ir_compiler,
                require_circuit_ir=args.require_circuit_ir,
            )
            return 0

        if not args.head_sha:
            ap.error("--publish-from requires --head-sha")
        publish_from(
            verification_path=args.publish_from,
            binary=bin_path,
            login=args.login,
            pull=args.pull,
            head_sha=args.head_sha,
            run_id=str(args.run_id),
            archive_checkout=args.archive,
            out_path=args.out,
            mode_profile=args.mode_profile,
            publisher_url=args.publisher_url,
            sidecar_out=args.sidecar_out,
            catalog_path=args.catalog,
            pin_path=args.pin,
            seal_key_file=args.seal_key_file,
            ir_compiler_path=args.ir_compiler,
            reverify=args.reverify,
            head_current=_head_check(args.head_check_pull, args.head_sha) if args.head_check_pull else None,
        )
        return 0
    except Superseded as err:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps({"failed": True, "superseded": True, "stage": "superseded", "error": str(err)}, indent=2) + "\n",
                            encoding="utf-8")
        print(str(err), file=sys.stderr)
        return 1
    except (StrictSubmissionError, legacy_lean_bridge.LegacyBridgeRejected, qualtran_crosscheck.QualtranCrosscheckError) as err:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        doc = {"refused": True, "fault": "verdict", "stage": "rust-intake", "reason": str(err)}
        code = getattr(err, "code", None) or _reason_code(str(err))
        if code:
            doc["code"] = code
        args.out.write_text(json.dumps(doc, indent=2) + "\n", encoding="utf-8")
        print(str(err), file=sys.stderr)
        return 1
    except export_site_v2.ForShorRefusal as err:
        # The pinned binary answered: a REJECTION/UNSUPPORTED is a verdict on the policy (`Rejected: <reason>`); a
        # LIMIT/STOP is a deterministic stop of the same binary on the same input, never a verdict.
        args.out.parent.mkdir(parents=True, exist_ok=True)
        if err.is_verdict:
            doc = {"refused": True, "fault": "verdict", "stage": "rust-policy", "reason": err.sentence(), "code": err.code}
            ret = 1
        else:
            doc = {"failed": True, "fault": "deterministic", "deterministic": True, "stage": "rust-policy",
                   "error": err.sentence(), "code": err.code}
            ret = 2
        args.out.write_text(json.dumps(doc, indent=2) + "\n", encoding="utf-8")
        print(str(err), file=sys.stderr)
        return ret
    except subprocess.TimeoutExpired as err:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps({"failed": True, "fault": "limit", "stage": "timeout",
                                        "error": f"time limit reached: forshor did not answer within {err.timeout} s"}, indent=2) + "\n", encoding="utf-8")
        print(f"timeout: {err}", file=sys.stderr)
        return 2
    except Exception as err:  # noqa: BLE001
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps({"failed": True, "stage": "rust-intake", "error": f"{type(err).__name__}: {err}"}, indent=2) + "\n", encoding="utf-8")
        print(f"{type(err).__name__}: {err}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
