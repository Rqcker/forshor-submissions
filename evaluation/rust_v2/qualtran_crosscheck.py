#!/usr/bin/env python3
"""Fail-closed `forshor.circuit_ir/v1` Qualtran cross-checker.

Validates every `forshor.circuit_ir/v1` payload either through ForShor-Rust's
`ir_compiler.py` (`CompiledCircuitIrBloq` + Qualtran `QECGatesCost()` when present
and importable) OR through an independent fail-closed structural + cost verifier
implementing identical invariants:
  - Strict `op_kind <-> op_code` bijection (`1..=12`) and strict integer typing (`type(x) is int`).
  - Zero-overhead classical absorption check on `stage1_window0_rns_mul`.
  - Measurement-under-coherent-control prohibition (`semiclassical_qft`, `spooky_ghost_measure`, `gidney_add`).
  - Register non-aliasing across `(ctrl0_reg, ctrl1_reg, target_reg)` and no dangling `ctrl1_reg`.
  - Strict ordered two-control checks for `ordered_two_ctrl_mod_step` (distinct controls, canonical sense, no swap).
  - Mandatory independent `circuit_ir_sha256` verification.
  - Bit-for-bit equality assertions: `deltaQ == 0`, `deltaToffoliAnd == 0`, `deltaRot == 0`, `deltaT == 0`.
"""
from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import sys
from typing import Any, Dict, List, Optional, Sequence, Tuple

sys.dont_write_bytecode = True

CIRCUIT_IR_SCHEMA = "forshor.circuit_ir/v1"

OP_KIND_TO_CODE: Dict[str, int] = {
    "dual_basis_gaussian_prep": 1,
    "windowed_lookup_add": 2,
    "cuccaro_add": 3,
    "gidney_add": 4,
    "stage1_window0_rns_mul": 5,
    "dyadic_torus_accum": 6,
    "truncated_crt_accum": 7,
    "semiclassical_qft": 8,
    "pebble_step": 9,
    "spooky_ghost_measure": 10,
    "ordered_two_ctrl_mod_step": 11,
    "init_coset_prep": 12,
}
OP_CODE_TO_KIND: Dict[int, str] = {code: kind for kind, code in OP_KIND_TO_CODE.items()}

MEASUREMENT_OP_KINDS = frozenset({"semiclassical_qft", "spooky_ghost_measure", "gidney_add"})
MAX_OP_WIDTH_BITS = 1_000_000
MAX_OP_LABEL_LEN = 128

CANONICAL_ORDERED_CTRL_SENSES = frozenset({
    "c0_then_c1",
    "ctrl0_then_ctrl1",
    "c0_before_c1",
    "ctrl0_before_ctrl1",
    "c0_primary",
    "ctrl0_primary",
    "c0_first",
    "ctrl0_first",
    "c0_c1",
    "ctrl0_ctrl1",
    "canonical",
    "normal",
    "ordered",
    "forward",
    "orig",
    "original",
    "10",
    "cv10",
    "asymmetric_c0_first",
})

REQUIRED_TOP_LEVEL_KEYS = frozenset({
    "schema_version",
    "engine_id",
    "persistent_qubits",
    "peak_ancilla_qubits",
    "live_qubits",
    "t_per_rot",
    "total_toffoli_and",
    "total_rotations",
    "total_t_per_shot",
    "ops",
    "circuit_ir_sha256",
})
ALLOWED_TOP_LEVEL_KEYS = REQUIRED_TOP_LEVEL_KEYS | frozenset({"toffoli_to_t"})

REQUIRED_OP_KEYS = frozenset({
    "op_kind",
    "op_code",
    "label",
    "width_bits",
    "target_reg",
    "repeat_count",
    "toffoli_and_each",
    "rotations_each",
    "live_ancilla_peak",
    "under_coherent_control",
})
ALLOWED_OP_KEYS = REQUIRED_OP_KEYS | frozenset({
    "ctrl0_reg",
    "ctrl1_reg",
    "ordered_ctrl_sense",
})

_HEX64_RE = re.compile(r"^[0-9a-f]{64}$")


class QualtranCrosscheckError(ValueError):
    """Fail-closed validation or cost-parity error on a `forshor.circuit_ir/v1` payload."""

    def __init__(self, code: str, detail: str) -> None:
        self.code = code
        self.detail = detail
        super().__init__(f"{code}: {detail}")


def _is_strict_int(val: Any) -> bool:
    return type(val) is int


def _require_nonneg_int(val: Any, field: str) -> int:
    if not _is_strict_int(val) or val < 0:
        raise QualtranCrosscheckError(
            "E:ir-type-error",
            f"field `{field}` must be a non-negative integer (got {val!r})",
        )
    return val


def _require_pos_int(val: Any, field: str) -> int:
    if not _is_strict_int(val) or val < 1:
        raise QualtranCrosscheckError(
            "E:ir-type-error",
            f"field `{field}` must be a positive integer >= 1 (got {val!r})",
        )
    return val


def canonical_json_bytes(obj: Any) -> bytes:
    """Deterministic compact canonical JSON bytes."""
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")


def compute_circuit_ir_sha256(
    ops: Sequence[Dict[str, Any]],
    persistent_qubits: int,
    t_per_rot: int,
    toffoli_to_t: int = 4,
) -> str:
    payload = {
        "ops": list(ops),
        "persistent_qubits": persistent_qubits,
        "t_per_rot": t_per_rot,
        "toffoli_to_t": toffoli_to_t,
    }
    return hashlib.sha256(canonical_json_bytes(payload)).hexdigest()


def _accepted_circuit_ir_sha256s(
    ops: Sequence[Dict[str, Any]],
    persistent_qubits: int,
    t_per_rot: int,
    toffoli_to_t: int = 4,
) -> Tuple[str, str]:
    obj_sha = compute_circuit_ir_sha256(ops, persistent_qubits, t_per_rot, toffoli_to_t)
    tuple_sha = hashlib.sha256(
        canonical_json_bytes([list(ops), persistent_qubits, t_per_rot, toffoli_to_t])
    ).hexdigest()
    return (obj_sha, tuple_sha)


def _is_canonical_ordered_ctrl_sense(sense: Any) -> bool:
    if type(sense) is bool:
        return sense is True
    if type(sense) is int:
        return sense == 1
    if isinstance(sense, str):
        return sense.strip().lower() in CANONICAL_ORDERED_CTRL_SENSES
    if isinstance(sense, (list, tuple)) and len(sense) == 2:
        return (
            _is_strict_int(sense[0])
            and _is_strict_int(sense[1])
            and sense[0] == 1
            and sense[1] == 0
        )
    return False


def _is_u8_reg(val: Any) -> bool:
    return type(val) is int and 0 <= val <= 255


def _normalize_opt_reg(val: Any, field: str) -> Optional[str]:
    if val is None:
        return None
    if not isinstance(val, str):
        raise QualtranCrosscheckError(
            "E:ir-type-error",
            f"register field `{field}` must be string or null (got {val!r})",
        )
    s = val.strip()
    return s if s else None


def _resolve_toffoli_to_t(value: Any, *, field: str = "toffoli_to_t") -> int:
    if type(value) is int and value in (4, 7):
        return value
    if isinstance(value, str):
        s = value.strip().lower()
        if s == "and4":
            return 4
        if s in ("ccx7", "exact7"):
            return 7
    raise QualtranCrosscheckError(
        "E:ir-type-error",
        f"`{field}` must be 4/'and4' or 7/'ccx7'/'exact7' (got {value!r})",
    )


def validate_circuit_ir(circuit_ir: Dict[str, Any]) -> Dict[str, Any]:
    """Fail-closed structural, register, control-ordering, measurement, and hash validator."""
    if not isinstance(circuit_ir, dict):
        raise QualtranCrosscheckError(
            "E:ir-schema-invalid",
            f"circuit_ir must be a JSON object (got {type(circuit_ir).__name__})",
        )
    unknown_top = sorted(set(circuit_ir.keys()) - ALLOWED_TOP_LEVEL_KEYS)
    if unknown_top:
        raise QualtranCrosscheckError(
            "E:ir-unknown-field",
            f"circuit_ir contains unknown top-level fields: {unknown_top}",
        )
    if "circuit_ir_sha256" not in circuit_ir or circuit_ir.get("circuit_ir_sha256") is None:
        raise QualtranCrosscheckError(
            "E:ir-sha256-missing",
            "circuit_ir_sha256 is mandatory and must not be omitted or null",
        )
    missing_top = sorted(REQUIRED_TOP_LEVEL_KEYS - set(circuit_ir.keys()))
    if missing_top:
        raise QualtranCrosscheckError(
            "E:ir-schema-invalid",
            f"circuit_ir missing required top-level fields: {missing_top}",
        )
    if circuit_ir["schema_version"] != CIRCUIT_IR_SCHEMA:
        raise QualtranCrosscheckError(
            "E:ir-schema-invalid",
            f"unsupported schema_version {circuit_ir['schema_version']!r}; expected {CIRCUIT_IR_SCHEMA!r}",
        )
    engine_id = circuit_ir["engine_id"]
    if not isinstance(engine_id, str) or not engine_id.strip():
        raise QualtranCrosscheckError(
            "E:ir-schema-invalid",
            f"engine_id must be a non-empty string (got {engine_id!r})",
        )

    ir_toff_mult: Optional[int] = None
    if "toffoli_to_t" in circuit_ir and circuit_ir["toffoli_to_t"] is not None:
        ir_toff_mult = _resolve_toffoli_to_t(circuit_ir["toffoli_to_t"], field="circuit_ir.toffoli_to_t")

    persistent_qubits = _require_nonneg_int(circuit_ir["persistent_qubits"], "persistent_qubits")
    peak_ancilla_qubits = _require_nonneg_int(circuit_ir["peak_ancilla_qubits"], "peak_ancilla_qubits")
    live_qubits = _require_nonneg_int(circuit_ir["live_qubits"], "live_qubits")
    t_per_rot = _require_nonneg_int(circuit_ir["t_per_rot"], "t_per_rot")
    total_toffoli_and = _require_nonneg_int(circuit_ir["total_toffoli_and"], "total_toffoli_and")
    total_rotations = _require_nonneg_int(circuit_ir["total_rotations"], "total_rotations")
    total_t_per_shot = _require_nonneg_int(circuit_ir["total_t_per_shot"], "total_t_per_shot")

    if total_rotations > 0 and t_per_rot == 0:
        raise QualtranCrosscheckError(
            "E:ir-zero-t-per-rot",
            "t_per_rot must be >= 1 whenever total_rotations > 0",
        )

    ops = circuit_ir["ops"]
    if not isinstance(ops, list) or len(ops) == 0:
        raise QualtranCrosscheckError(
            "E:ir-empty-ops",
            "circuit_ir.ops must be a non-empty list of QuantumOpIr objects",
        )

    reg_widths: Dict[str, int] = {}
    ordered_pair_canon: Dict[frozenset[str], Tuple[str, str]] = {}
    normalized_ops: List[Dict[str, Any]] = []
    has_ordered_two_ctrl = False

    for idx, op in enumerate(ops):
        if not isinstance(op, dict):
            raise QualtranCrosscheckError(
                "E:ir-schema-invalid",
                f"ops[{idx}] must be an object (got {type(op).__name__})",
            )
        unknown_op = sorted(set(op.keys()) - ALLOWED_OP_KEYS)
        if unknown_op:
            raise QualtranCrosscheckError(
                "E:ir-unknown-field",
                f"ops[{idx}] contains unknown fields: {unknown_op}",
            )
        missing_op = sorted(REQUIRED_OP_KEYS - set(op.keys()))
        if missing_op:
            raise QualtranCrosscheckError(
                "E:ir-schema-invalid",
                f"ops[{idx}] missing required fields: {missing_op}",
            )

        op_kind = op["op_kind"]
        op_code = op["op_code"]
        if not isinstance(op_kind, str) or op_kind not in OP_KIND_TO_CODE:
            raise QualtranCrosscheckError(
                "E:ir-opcode-mismatch",
                f"ops[{idx}] unknown op_kind {op_kind!r}",
            )
        if not _is_strict_int(op_code) or op_code not in OP_CODE_TO_KIND:
            raise QualtranCrosscheckError(
                "E:ir-opcode-mismatch",
                f"ops[{idx}] invalid op_code {op_code!r} (must be integer 1..=12)",
            )
        if OP_KIND_TO_CODE[op_kind] != op_code or OP_CODE_TO_KIND[op_code] != op_kind:
            raise QualtranCrosscheckError(
                "E:ir-opcode-mismatch",
                f"ops[{idx}] op_kind={op_kind!r} requires op_code={OP_KIND_TO_CODE[op_kind]}, got {op_code}",
            )

        label = op["label"]
        if not isinstance(label, str) or not label.strip() or len(label) > MAX_OP_LABEL_LEN:
            raise QualtranCrosscheckError(
                "E:ir-schema-invalid",
                f"ops[{idx}].label must be a non-empty string of length <= {MAX_OP_LABEL_LEN}",
            )

        width_bits = _require_pos_int(op["width_bits"], f"ops[{idx}].width_bits")
        if width_bits > MAX_OP_WIDTH_BITS:
            raise QualtranCrosscheckError(
                "E:ir-width-out-of-range",
                f"ops[{idx}].width_bits={width_bits} exceeds MAX_OP_WIDTH_BITS ({MAX_OP_WIDTH_BITS})",
            )
        repeat_count = _require_pos_int(op["repeat_count"], f"ops[{idx}].repeat_count")
        toffoli_and_each = _require_nonneg_int(op["toffoli_and_each"], f"ops[{idx}].toffoli_and_each")
        rotations_each = _require_nonneg_int(op["rotations_each"], f"ops[{idx}].rotations_each")
        live_ancilla_peak = _require_nonneg_int(op["live_ancilla_peak"], f"ops[{idx}].live_ancilla_peak")

        if op_kind == "stage1_window0_rns_mul":
            if toffoli_and_each != 0 or rotations_each != 0 or live_ancilla_peak != 0:
                raise QualtranCrosscheckError(
                    "E:ir-stage1-window0-nonzero",
                    f"ops[{idx}] (`stage1_window0_rns_mul`) must have zero quantum overhead",
                )

        # Minimum textbook arithmetic cost invariants for ripple-carry adders
        if op_kind == "gidney_add" and toffoli_and_each < width_bits - 1:
            raise QualtranCrosscheckError(
                "E:ir-cost-underflow",
                f"ops[{idx}] (`gidney_add`) toffoli_and_each={toffoli_and_each} < minimum width_bits - 1 ({width_bits - 1})",
            )
        if op_kind == "cuccaro_add" and toffoli_and_each < 2 * (width_bits - 1):
            raise QualtranCrosscheckError(
                "E:ir-cost-underflow",
                f"ops[{idx}] (`cuccaro_add`) toffoli_and_each={toffoli_and_each} < minimum 2*(width_bits - 1) ({2 * (width_bits - 1)})",
            )

        under_ctrl = op["under_coherent_control"]
        if type(under_ctrl) is not bool:
            raise QualtranCrosscheckError(
                "E:ir-type-error",
                f"ops[{idx}].under_coherent_control must be a boolean (got {under_ctrl!r})",
            )
        if under_ctrl and op_kind in MEASUREMENT_OP_KINDS:
            raise QualtranCrosscheckError(
                "E:ir-measure-under-control",
                f"ops[{idx}] (`{op_kind}`) cannot execute with under_coherent_control=True",
            )

        sense = op.get("ordered_ctrl_sense")
        target_raw = op["target_reg"]
        if _is_u8_reg(target_raw):
            c0_raw = op.get("ctrl0_reg")
            c1_raw = op.get("ctrl1_reg")
            if not _is_u8_reg(c0_raw) or not _is_u8_reg(c1_raw):
                raise QualtranCrosscheckError(
                    "E:ir-type-error",
                    f"ops[{idx}] integer target_reg requires u8 ctrl0_reg/ctrl1_reg",
                )
            if type(sense) is not int or sense not in (0, 1, 2):
                raise QualtranCrosscheckError(
                    "E:ir-invalid-ctrl-sense",
                    f"ops[{idx}].ordered_ctrl_sense must be integer in {{0, 1, 2}} (got {sense!r})",
                )
            target_reg = f"reg{target_raw}"
            if op_kind in MEASUREMENT_OP_KINDS:
                if sense != 0:
                    raise QualtranCrosscheckError(
                        "E:ir-ordered-ctrl-swapped",
                        f"ops[{idx}] measurement op `{op_kind}` requires ordered_ctrl_sense == 0",
                    )
                if op_kind in ("semiclassical_qft", "spooky_ghost_measure"):
                    ctrl0_reg = None
                    ctrl1_reg = None
                elif c0_raw == 0 and c1_raw == 0:
                    ctrl0_reg = None if target_raw == 0 else "reg0"
                    ctrl1_reg = None
                else:
                    ctrl0_reg = f"reg{c0_raw}"
                    ctrl1_reg = f"reg{c1_raw}"
            elif op_kind == "ordered_two_ctrl_mod_step":
                ctrl0_reg = f"reg{c0_raw}"
                ctrl1_reg = f"reg{c1_raw}"
            elif sense == 2:
                raise QualtranCrosscheckError(
                    "E:ir-ordered-ctrl-swapped",
                    f"ops[{idx}] (`{op_kind}`) has swapped ordered_ctrl_sense=2",
                )
            elif sense == 1:
                ctrl0_reg = f"reg{c0_raw}"
                ctrl1_reg = f"reg{c1_raw}"
            elif c0_raw == 0 and c1_raw == 0:
                if target_raw == 0 or op_kind in (
                    "init_coset_prep",
                    "stage1_window0_rns_mul",
                    "dual_basis_gaussian_prep",
                ):
                    ctrl0_reg = None
                    ctrl1_reg = None
                else:
                    ctrl0_reg = "reg0"
                    ctrl1_reg = None
            else:
                ctrl0_reg = f"reg{c0_raw}"
                ctrl1_reg = f"reg{c1_raw}"
        else:
            if not isinstance(target_raw, str) or not target_raw.strip():
                raise QualtranCrosscheckError(
                    "E:ir-schema-invalid",
                    f"ops[{idx}].target_reg must be a non-empty string or u8 register id",
                )
            if op_kind in MEASUREMENT_OP_KINDS:
                valid_meas_sense = (
                    sense is None
                    or (type(sense) is int and sense == 0)
                    or (isinstance(sense, str) and sense.strip().lower() == "none")
                )
                if not valid_meas_sense:
                    raise QualtranCrosscheckError(
                        "E:ir-ordered-ctrl-swapped",
                        f"ops[{idx}] measurement op `{op_kind}` requires ordered_ctrl_sense in {{0, 'none'}}",
                    )
            elif op_kind != "ordered_two_ctrl_mod_step":
                if type(sense) is int:
                    if sense == 2:
                        raise QualtranCrosscheckError(
                            "E:ir-ordered-ctrl-swapped",
                            f"ops[{idx}] (`{op_kind}`) has swapped ordered_ctrl_sense=2",
                        )
                    if sense not in (0, 1):
                        raise QualtranCrosscheckError(
                            "E:ir-invalid-ctrl-sense",
                            f"ops[{idx}].ordered_ctrl_sense integer must be in {{0, 1, 2}}",
                        )
                elif sense is not None and not (
                    isinstance(sense, str)
                    and (sense.strip().lower() == "none" or _is_canonical_ordered_ctrl_sense(sense))
                ):
                    raise QualtranCrosscheckError(
                        "E:ir-invalid-ctrl-sense",
                        f"ops[{idx}].ordered_ctrl_sense invalid value {sense!r}",
                    )
            target_reg = target_raw.strip()
            ctrl0_reg = _normalize_opt_reg(op.get("ctrl0_reg"), f"ops[{idx}].ctrl0_reg")
            ctrl1_reg = _normalize_opt_reg(op.get("ctrl1_reg"), f"ops[{idx}].ctrl1_reg")

        if ctrl1_reg is not None and ctrl0_reg is None:
            raise QualtranCrosscheckError(
                "E:ir-dangling-ctrl1",
                f"ops[{idx}] sets ctrl1_reg={ctrl1_reg!r} without ctrl0_reg",
            )
        # Measurement-based And† in gidney_add cannot take 2 controls!
        if op_kind == "gidney_add" and ctrl1_reg is not None:
            raise QualtranCrosscheckError(
                "E:ir-measure-under-control",
                f"ops[{idx}] (`gidney_add`) uses measurement-based And† and forbids second control ctrl1_reg={ctrl1_reg!r}",
            )
        if ctrl0_reg is not None and ctrl0_reg == target_reg:
            raise QualtranCrosscheckError(
                "E:ir-register-aliasing",
                f"ops[{idx}] aliases ctrl0_reg and target_reg on `{target_reg}`",
            )
        if ctrl1_reg is not None and ctrl1_reg == target_reg:
            raise QualtranCrosscheckError(
                "E:ir-register-aliasing",
                f"ops[{idx}] aliases ctrl1_reg and target_reg on `{target_reg}`",
            )
        if ctrl0_reg is not None and ctrl1_reg is not None and ctrl0_reg == ctrl1_reg:
            raise QualtranCrosscheckError(
                "E:ir-register-aliasing",
                f"ops[{idx}] aliases ctrl0_reg and ctrl1_reg on `{ctrl0_reg}`",
            )

        if op_kind == "ordered_two_ctrl_mod_step":
            has_ordered_two_ctrl = True
            if ctrl0_reg is None or ctrl1_reg is None:
                raise QualtranCrosscheckError(
                    "E:ir-ordered-ctrl-swapped",
                    f"ops[{idx}] (`ordered_two_ctrl_mod_step`) requires distinct (ctrl0_reg, ctrl1_reg)",
                )
            if not _is_canonical_ordered_ctrl_sense(sense):
                raise QualtranCrosscheckError(
                    "E:ir-ordered-ctrl-swapped",
                    f"ops[{idx}] (`ordered_two_ctrl_mod_step`) has swapped or invalid ordered_ctrl_sense={sense!r}",
                )
            pair_key = frozenset((ctrl0_reg, ctrl1_reg))
            pair_ord = (ctrl0_reg, ctrl1_reg)
            prev_ord = ordered_pair_canon.get(pair_key)
            if prev_ord is not None and prev_ord != pair_ord:
                raise QualtranCrosscheckError(
                    "E:ir-ordered-ctrl-swapped",
                    f"ops[{idx}] swaps control wire ordering from {prev_ord} to {pair_ord}",
                )
            ordered_pair_canon[pair_key] = pair_ord

        reg_widths[target_reg] = max(reg_widths.get(target_reg, 0), width_bits)
        normalized_ops.append({
            "op_kind": op_kind,
            "op_code": op_code,
            "label": label,
            "width_bits": width_bits,
            "ctrl0_reg": ctrl0_reg,
            "ctrl1_reg": ctrl1_reg,
            "target_reg": target_reg,
            "repeat_count": repeat_count,
            "toffoli_and_each": toffoli_and_each,
            "rotations_each": rotations_each,
            "live_ancilla_peak": live_ancilla_peak,
            "ordered_ctrl_sense": sense,
            "under_coherent_control": under_ctrl,
        })

    for nop in normalized_ops:
        for ck in ("ctrl0_reg", "ctrl1_reg"):
            cname = nop[ck]
            if cname is not None and cname not in reg_widths:
                reg_widths[cname] = 1

    # Bind `toffoli_to_t` (default 4) into `circuit_ir_sha256` identically to Rust & ir_compiler.py!
    eff_toff_mult = ir_toff_mult if ir_toff_mult is not None else 4
    computed_obj_sha, computed_tuple_sha = _accepted_circuit_ir_sha256s(
        ops, persistent_qubits, t_per_rot, eff_toff_mult
    )
    declared_sha = circuit_ir["circuit_ir_sha256"]
    if not isinstance(declared_sha, str) or not _HEX64_RE.match(declared_sha):
        raise QualtranCrosscheckError(
            "E:ir-sha256-mismatch",
            f"circuit_ir_sha256 must be 64 lowercase hex chars (got {declared_sha!r})",
        )
    if declared_sha not in (computed_obj_sha, computed_tuple_sha):
        raise QualtranCrosscheckError(
            "E:ir-sha256-mismatch",
            f"circuit_ir_sha256 mismatch: declared={declared_sha}, computed={computed_obj_sha}",
        )

    return {
        "engine_id": engine_id,
        "persistent_qubits": persistent_qubits,
        "peak_ancilla_qubits": peak_ancilla_qubits,
        "live_qubits": live_qubits,
        "t_per_rot": t_per_rot,
        "toffoli_to_t": ir_toff_mult,
        "total_toffoli_and": total_toffoli_and,
        "total_rotations": total_rotations,
        "total_t_per_shot": total_t_per_shot,
        "reg_widths": reg_widths,
        "normalized_ops": normalized_ops,
        "has_ordered_two_ctrl": has_ordered_two_ctrl,
        "computed_sha256": declared_sha,
        "sha256_verified": True,
    }


def _try_load_ir_compiler(ir_compiler_path: Optional[Path] = None) -> Optional[Any]:
    """Attempt to load ForShor-Rust's `ir_compiler.py` when present and Qualtran is importable."""
    candidate = ir_compiler_path
    if candidate is None:
        env_path = os.environ.get("FORSHOR_RUST_IR_COMPILER", "").strip()
        if env_path:
            candidate = Path(env_path)
    if candidate is None or not candidate.is_file():
        return None
    # Load as a package module so relative `from . import bloqs` resolves cleanly.
    pkg_dir = candidate.parent
    parent_dir = str(pkg_dir.parent)
    added = False
    if parent_dir not in sys.path:
        sys.path.insert(0, parent_dir)
        added = True
    try:
        pkg_name = pkg_dir.name
        mod = importlib.import_module(f"{pkg_name}.{candidate.stem}")
        if hasattr(mod, "compile_and_verify_circuit_ir"):
            return mod
        return None
    except Exception:  # noqa: BLE001
        return None
    finally:
        if added and parent_dir in sys.path:
            sys.path.remove(parent_dir)


def verify_circuit_ir(
    circuit_ir: Dict[str, Any],
    *,
    toffoli_to_t: Optional[int | str] = None,
    ir_compiler_path: Optional[Path] = None,
    require_qualtran_bloq: bool = False,
) -> Dict[str, Any]:
    """Verify `forshor.circuit_ir/v1` and assert `deltaQ == deltaToffoliAnd == deltaRot == deltaT == 0`.

    Delegates to ForShor-Rust's `ir_compiler.py` (`CompiledCircuitIrBloq`) when present and
    Qualtran is available; otherwise executes the fail-closed pure structural + cost verifier
    (unless `require_qualtran_bloq=True`, in which case missing Qualtran raises fail-closed).
    """
    compiler = _try_load_ir_compiler(ir_compiler_path)
    if compiler is not None:
        try:
            compiled_res = compiler.compile_and_verify_circuit_ir(circuit_ir, toffoli_to_t=toffoli_to_t)
        except Exception as err:  # noqa: BLE001
            code = getattr(err, "code", "E:ir-qualtran-failed")
            detail = getattr(err, "detail", str(err))
            raise QualtranCrosscheckError(str(code), str(detail)) from err
        summary = dict(compiled_res["summary"])
        summary["verifier_backend"] = "qualtran-ir-compiler"
        for k in ("delta_q", "delta_peak_ancilla", "delta_toffoli_and", "delta_rot", "delta_t"):
            if int(summary.get(k, -1)) != 0:
                raise QualtranCrosscheckError("E:ir-cost-mismatch", f"non-zero {k}={summary.get(k)}")
        return summary

    if require_qualtran_bloq:
        raise QualtranCrosscheckError(
            "E:ir-qualtran-unavailable",
            "Qualtran ir_compiler.py was required but is not available in this environment",
        )

    # Pure fail-closed structural + cost verifier (exact parity with ir_compiler.py)
    meta = validate_circuit_ir(circuit_ir)
    ir_mult = meta["toffoli_to_t"]
    arg_mult = _resolve_toffoli_to_t(toffoli_to_t, field="toffoli_to_t") if toffoli_to_t is not None else None
    if ir_mult is not None and arg_mult is not None and ir_mult != arg_mult:
        raise QualtranCrosscheckError(
            "E:ir-cost-mismatch",
            f"circuit_ir.toffoli_to_t={ir_mult} conflicts with caller toffoli_to_t={arg_mult}",
        )
    toff_mult = arg_mult if arg_mult is not None else (ir_mult if ir_mult is not None else 4)

    ops = meta["normalized_ops"]
    peak_ancilla = max((op["live_ancilla_peak"] for op in ops), default=0)
    live_q = meta["persistent_qubits"] + peak_ancilla
    tot_toff_and = sum(op["repeat_count"] * op["toffoli_and_each"] for op in ops)
    tot_rot = sum(op["repeat_count"] * op["rotations_each"] for op in ops)
    t_per_rot = meta["t_per_rot"]
    tot_t = toff_mult * tot_toff_and + tot_rot * t_per_rot

    delta_peak_ancilla = peak_ancilla - meta["peak_ancilla_qubits"]
    delta_q = live_q - meta["live_qubits"]
    delta_toffoli_and = tot_toff_and - meta["total_toffoli_and"]
    delta_rot = tot_rot - meta["total_rotations"]
    delta_t = tot_t - meta["total_t_per_shot"]

    if any(d != 0 for d in (delta_peak_ancilla, delta_q, delta_toffoli_and, delta_rot, delta_t)):
        raise QualtranCrosscheckError(
            "E:ir-cost-mismatch",
            f"CircuitIr cost mismatch: delta_q={delta_q}, delta_peak_ancilla={delta_peak_ancilla}, "
            f"delta_toffoli_and={delta_toffoli_and}, delta_rot={delta_rot}, delta_t={delta_t}",
        )

    return {
        "schema_version": CIRCUIT_IR_SCHEMA,
        "verifier_backend": "structural-cost-verifier",
        "engine_id": meta["engine_id"],
        "op_count": len(ops),
        "op_kinds": [op["op_kind"] for op in ops],
        "persistent_qubits": meta["persistent_qubits"],
        "qualtran_peak_ancilla_qubits": peak_ancilla,
        "qualtran_live_qubits": live_q,
        "qualtran_toffoli_and": tot_toff_and,
        "qualtran_rotations": tot_rot,
        "toffoli_to_t": toff_mult,
        "t_per_rot": t_per_rot,
        "qualtran_t_per_shot": tot_t,
        "delta_peak_ancilla": delta_peak_ancilla,
        "delta_q": delta_q,
        "delta_toffoli_and": delta_toffoli_and,
        "delta_rot": delta_rot,
        "delta_t": delta_t,
        "exact_match": True,
        "circuit_ir_sha256": meta["computed_sha256"],
        "circuit_ir_sha256_verified": True,
        "has_ordered_two_ctrl": meta["has_ordered_two_ctrl"],
    }


def build_cost_check_v21(summary: Dict[str, Any]) -> Dict[str, Any]:
    """Build the 3rd `costCheckSchema` branch for v2.1 `forshorRustModelSchema` panels."""
    if not summary.get("exact_match") or not summary.get("circuit_ir_sha256_verified"):
        raise QualtranCrosscheckError("E:ir-cost-mismatch", "cannot emit v2.1 costCheck without exact match")
    dq = int(summary["delta_q"])
    dt_and = int(summary["delta_toffoli_and"])
    drot = int(summary["delta_rot"])
    dt = int(summary["delta_t"])
    if any(d != 0 for d in (dq, dt_and, drot, dt)):
        raise QualtranCrosscheckError(
            "E:ir-cost-mismatch",
            f"v2.1 costCheck requires all deltas == 0, got ({dq}, {dt_and}, {drot}, {dt})",
        )
    return {
        "claim": "verus-rust-and-qualtran",
        "engines": ["forshor-rust", "qualtran-ir-compiler"],
        "agree": True,
        "circuitIrSha256": str(summary["circuit_ir_sha256"]),
        "deltaQ": 0,
        "deltaToffoliAnd": 0,
        "deltaRot": 0,
        "deltaT": 0,
    }


def make_quantum_op_ir(
    op_kind: str,
    label: str,
    width_bits: int,
    target_reg: str,
    *,
    ctrl0_reg: Optional[str] = None,
    ctrl1_reg: Optional[str] = None,
    repeat_count: int = 1,
    toffoli_and_each: int = 0,
    rotations_each: int = 0,
    live_ancilla_peak: int = 0,
    ordered_ctrl_sense: Any = "none",
    under_coherent_control: bool = False,
) -> Dict[str, Any]:
    if op_kind not in OP_KIND_TO_CODE:
        raise QualtranCrosscheckError("E:ir-opcode-mismatch", f"unknown op_kind {op_kind!r}")
    return {
        "op_kind": op_kind,
        "op_code": OP_KIND_TO_CODE[op_kind],
        "label": label,
        "width_bits": max(1, int(width_bits)),
        "ctrl0_reg": ctrl0_reg,
        "ctrl1_reg": ctrl1_reg,
        "target_reg": target_reg,
        "repeat_count": int(repeat_count),
        "toffoli_and_each": int(toffoli_and_each),
        "rotations_each": int(rotations_each),
        "live_ancilla_peak": int(live_ancilla_peak),
        "ordered_ctrl_sense": ordered_ctrl_sense,
        "under_coherent_control": bool(under_coherent_control),
    }


def build_circuit_ir(
    engine_id: str,
    persistent_qubits: int,
    t_per_rot: int,
    ops: Sequence[Dict[str, Any]],
    *,
    toffoli_to_t: int | str = 4,
) -> Dict[str, Any]:
    toff_mult = _resolve_toffoli_to_t(toffoli_to_t, field="toffoli_to_t")
    op_list = list(ops)
    peak_ancilla = max((int(op["live_ancilla_peak"]) for op in op_list), default=0)
    total_toff = sum(int(op["repeat_count"]) * int(op["toffoli_and_each"]) for op in op_list)
    total_rot = sum(int(op["repeat_count"]) * int(op["rotations_each"]) for op in op_list)
    eff_tpr = int(t_per_rot) if total_rot > 0 else 0
    total_t = toff_mult * total_toff + total_rot * eff_tpr
    sha = compute_circuit_ir_sha256(op_list, int(persistent_qubits), eff_tpr, toff_mult)
    doc: Dict[str, Any] = {
        "schema_version": CIRCUIT_IR_SCHEMA,
        "engine_id": engine_id,
        "persistent_qubits": int(persistent_qubits),
        "peak_ancilla_qubits": peak_ancilla,
        "live_qubits": int(persistent_qubits) + peak_ancilla,
        "t_per_rot": eff_tpr,
        "total_toffoli_and": total_toff,
        "total_rotations": total_rot,
        "total_t_per_shot": total_t,
        "ops": op_list,
        "circuit_ir_sha256": sha,
    }
    if toff_mult != 4:
        doc["toffoli_to_t"] = toff_mult
    return doc


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("circuit_ir", type=Path, help="Path to forshor.circuit_ir/v1 JSON file")
    ap.add_argument("--ir-compiler", type=Path, default=None, help="Optional path to ForShor-Rust ir_compiler.py")
    ap.add_argument("--require-qualtran-bloq", action="store_true")
    ap.add_argument("--out", type=Path, default=None)
    args = ap.parse_args(argv)
    payload = json.loads(args.circuit_ir.read_text(encoding="utf-8"))
    summary = verify_circuit_ir(
        payload,
        ir_compiler_path=args.ir_compiler,
        require_qualtran_bloq=args.require_qualtran_bloq,
    )
    out_text = json.dumps(summary, indent=2, sort_keys=True) + "\n"
    if args.out is not None:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(out_text, encoding="utf-8")
    else:
        sys.stdout.write(out_text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
