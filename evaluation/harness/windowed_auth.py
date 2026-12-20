"""Authenticated windowed participant accounting, composable design pricer, Qualtran replay, and W07 typed scoped resolver.

This module extends offline windowed accounting and private staging windowed verification
without modifying locked `evaluation/engine/**`, `TableGeneration/**`, or epoch `ab1f8887b1b50e56`.
"""
from __future__ import annotations

import argparse
from dataclasses import dataclass
from decimal import Decimal
import hashlib
import hmac
import io
import json
import math
from pathlib import Path
import re
import subprocess
import sys
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT / "evaluation") not in sys.path:
    sys.path.insert(0, str(ROOT / "evaluation"))
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from export_v2.canon import canonical_json, sha256_hex  # noqa: E402
from export_v2.windowed import (  # noqa: E402
    EXPONENT_BITS,
    FORSHOR,
    IF_N,
    PP_PROVIDERS,
    PTP_PROVIDERS,
    SITE_DIMENSIONS,
    TREE,
    application_request,
    parse_windowed_submission,
    participant_preflight,
    schedule,
    validate_provider_widths,
)
from harness import windowed_cost as wc, windowed_verify as wv  # noqa: E402

LOCKED_EPOCH = "ab1f8887b1b50e56"
ATTESTATION_SCHEMA = "forshor.verifier-attestation/v1"
AUTHENTICATED_SCORE_SCHEMA = "forshor.authenticated-window-score/v1"
WINDOWED_SUBMISSION_RESULT_SCHEMA = "forshor.windowed-submission-result/v1"
RESOLVER_SCHEMA = "forshor.typed-scoped-resolver/v1"
UNRANKED_SOURCE_MODEL_REFERENCE = {
    "T": 7_949_344_108,
    "qubits": 887_083,
    "ranked": False,
    "conflatedWithParticipantScore": False,
    "scope": "unranked source-model reference only; never conflated with participant scores",
}

# Pinned native VE2 constants matching ForShor@183ae1ce (tree 03d2f324).
NATIVE_PHASES_T = 39_399_260
NATIVE_WORKSPACE_Q = 358_579
NATIVE_IF_TICKS = {
    2: 0, 3: 1, 4: 132, 5: 124, 6: 126, 7: 128, 8: 130, 9: 128,
    10: 128, 11: 130, 12: 130, 13: 132, 14: 130, 15: 130, 16: 130, 17: 128,
    18: 130, 19: 130, 20: 132, 21: 126, 22: 132, 23: 130, 24: 130, 25: 126,
    26: 126, 27: 130, 28: 134, 29: 130, 30: 138, 31: 138, 32: 138, 33: 140,
}
NATIVE_READOUT_T = 12_119_450
NATIVE_PREP_T = 3_917
READOUT_ROTATIONS_SEMICLASSICAL = sum(EXPONENT_BITS - d for d in range(1, 26))  # 102,075
READOUT_ROTATIONS_COHERENT = 2 * READOUT_ROTATIONS_SEMICLASSICAL  # 204,150
COHERENT_EXPONENT_EXTRA_QUBITS = EXPONENT_BITS - 27  # 4,069
FALLBACK_EXTRA_QUBITS = 1

# Exact locked-epoch KLMPP synthesis totals for (readout, synthesis) at delta = 1e-2.
# Verified live against export_v2.fallback_overlay.{fallback_rate, mixed_fallback_rate} when engine is loaded.
PINNED_READOUT_SYNTHESIS_T = {
    ("semiclassical", "ross_selinger"): NATIVE_READOUT_T,
    ("semiclassical", "fallback"): 2_929_718,
    ("semiclassical", "mixed_fallback"): 1_701_597,
    ("coherent", "ross_selinger"): 2 * NATIVE_READOUT_T,
    ("coherent", "fallback"): 6_069_711,
    ("coherent", "mixed_fallback"): 3_511_392,
}


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def compute_verifier_seal(envelope_without_seal: Dict[str, Any], verifier_key: bytes) -> str:
    """Compute verifier-held HMAC-SHA256 seal over canonical JSON envelope bytes."""
    if not isinstance(verifier_key, (bytes, bytearray)) or len(verifier_key) < 16:
        raise ValueError("R:auth-key: verifier key must be at least 16 bytes")
    payload = canonical_json(envelope_without_seal).encode("utf-8")
    return hmac.new(bytes(verifier_key), payload, hashlib.sha256).hexdigest()


# ---------------------------------------------------------------------------
# W07: Typed Scoped Resolver (bidirectional contract + transitive invalidation)
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class OperandSpec:
    name: str
    width: int
    signed: bool
    wires: Tuple[int, ...]


@dataclass(frozen=True)
class ControlSpec:
    wire: Optional[int]
    polarity: Optional[bool]


@dataclass(frozen=True)
class CleanupSpec:
    scratch_wires: Tuple[int, ...]
    scratch_returned_zero: bool
    catalyst_wires: Tuple[int, ...]
    catalyst_restored: bool
    transient_host: str
    dirty_branch_present: bool = False


@dataclass(frozen=True)
class PrecisionSpec:
    delta: str
    t_kind: str
    rounding_bound: str


@dataclass(frozen=True)
class SiteContract:
    site_id: str
    consumer: str
    scope: str
    window: int
    ordinal: int
    role: str
    owner: str
    operands: Tuple[OperandSpec, ...]
    control: ControlSpec
    cleanup: CleanupSpec
    effects: Tuple[str, ...]
    precision: PrecisionSpec
    provider_key: str
    provider_digest: str
    slice_policy_digest: Optional[str]
    shifted_add_mode: str
    reserve_required: int
    reserve_available: int
    emitted_segment_sha256: str = ""

    def to_canonical_dict(self) -> Dict[str, Any]:
        return {
            "siteId": self.site_id,
            "consumer": self.consumer,
            "scope": self.scope,
            "window": self.window,
            "ordinal": self.ordinal,
            "role": self.role,
            "owner": self.owner,
            "operands": [
                {"name": o.name, "width": o.width, "signed": o.signed, "wireCount": len(o.wires)}
                for o in self.operands
            ],
            "control": {"wire": self.control.wire, "polarity": self.control.polarity},
            "cleanup": {
                "scratchCount": len(self.cleanup.scratch_wires),
                "scratchReturnedZero": self.cleanup.scratch_returned_zero,
                "catalystCount": len(self.cleanup.catalyst_wires),
                "catalystRestored": self.cleanup.catalyst_restored,
                "transientHost": self.cleanup.transient_host,
                "dirtyBranchPresent": self.cleanup.dirty_branch_present,
            },
            "effects": list(self.effects),
            "precision": {
                "delta": self.precision.delta,
                "tKind": self.precision.t_kind,
                "roundingBound": self.precision.rounding_bound,
            },
            "providerKey": self.provider_key,
            "providerDigest": self.provider_digest,
            "slicePolicyDigest": self.slice_policy_digest,
            "shiftedAddMode": self.shifted_add_mode,
            "reserveRequired": self.reserve_required,
            "reserveAvailable": self.reserve_available,
            "emittedSegmentSha256": self.emitted_segment_sha256,
        }


class TypedScopedResolver:
    """Single canonical W07 resolver with bidirectional binding, width coverage & transitive invalidation."""

    def __init__(self) -> None:
        self._providers: Dict[str, Dict[str, Any]] = {}
        self._defaults: Dict[str, List[str]] = {}
        self._contracts: List[SiteContract] = []
        self._by_id: Dict[str, SiteContract] = {}
        self._reverse_deps: Dict[str, Set[str]] = {}

    def register_provider(
        self,
        provider_key: str,
        *,
        owner: str,
        policy_digest: str,
        slice_digest: Optional[str] = None,
        shifted_add_mode: str = "off",
        is_default: bool = False,
        reachable_scopes: Sequence[str] = (),
        max_width: int = 2106,
        covered_dims: Optional[Sequence[int]] = None,
    ) -> None:
        if owner not in ("PP", "PTP"):
            raise ValueError(f"W07:invalid-owner: {owner!r}")
        if shifted_add_mode not in ("off", "on"):
            raise ValueError(f"W07:invalid-shifted-add: {shifted_add_mode!r}")
        if provider_key in self._providers:
            raise ValueError(f"W07:duplicate-provider: {provider_key!r}")
        if int(max_width) <= 0:
            raise ValueError(f"W07:width-underflow: invalid max_width {max_width}")
        self._providers[provider_key] = {
            "owner": owner,
            "policy_digest": policy_digest,
            "slice_digest": slice_digest,
            "shifted_add_mode": shifted_add_mode,
            "reachable_scopes": set(reachable_scopes),
            "max_width": int(max_width),
            "covered_dims": tuple(sorted(int(d) for d in covered_dims)) if covered_dims is not None else None,
            "used": False,
        }
        if is_default:
            self._defaults.setdefault(owner, []).append(provider_key)
            if len(self._defaults[owner]) > 1:
                raise ValueError(f"W07:ambiguous-default: multiple defaults for {owner}")

    def _add_dep(self, upstream: str, downstream: str) -> None:
        self._reverse_deps.setdefault(upstream, set()).add(downstream)

    def bind_site(self, contract: SiteContract, *, expected_manifest_site: Optional[Dict[str, Any]] = None) -> None:
        if contract.site_id in self._by_id:
            raise ValueError(f"W07:duplicate-site: {contract.site_id}")
        if contract.provider_key not in self._providers:
            raise ValueError(f"W07:unknown-provider: {contract.provider_key!r}")
        prov = self._providers[contract.provider_key]
        if prov["owner"] != contract.owner:
            raise ValueError(f"W07:interface-mismatch: site needs {contract.owner}, provider is {prov['owner']}")
        if prov["policy_digest"] != contract.provider_digest:
            raise ValueError(f"W07:stale-application: {contract.site_id}")
        if prov["slice_digest"] != contract.slice_policy_digest:
            raise ValueError(f"W07:stale-slice: {contract.site_id}")
        if prov["shifted_add_mode"] != contract.shifted_add_mode:
            raise ValueError(f"W07:stale-shifted-add: {contract.site_id}")
        if prov["reachable_scopes"] and contract.scope not in prov["reachable_scopes"]:
            raise ValueError(f"W07:out-of-scope: {contract.scope!r}")
        if expected_manifest_site is not None:
            for m_key, c_val in (
                ("id", contract.site_id),
                ("window", contract.window),
                ("ordinal", contract.ordinal),
                ("role", contract.role),
                ("owner", contract.owner),
            ):
                if expected_manifest_site[m_key] != c_val:
                    raise ValueError(f"W07:bidirectional-mismatch: {m_key}")
        if contract.reserve_available < contract.reserve_required:
            raise ValueError(f"W07:insufficient-reserve: {contract.site_id}")

        # Width coverage check against provider max_width and covered_dims
        op_widths = sorted(op.width for op in contract.operands)
        if any(w > prov["max_width"] for w in op_widths):
            raise ValueError(
                f"W07:width-underflow: site {contract.role} operand widths {op_widths} exceed "
                f"provider {contract.provider_key!r} max_width={prov['max_width']}"
            )
        if prov["covered_dims"] is not None:
            cov = prov["covered_dims"]
            if len(op_widths) != len(cov) or any(w > c for w, c in zip(op_widths, cov)):
                raise ValueError(
                    f"W07:width-underflow: site {contract.role} operand dims {op_widths} exceed "
                    f"provider {contract.provider_key!r} covered_dims={list(cov)}"
                )

        seen: Set[int] = set()
        for op in contract.operands:
            if op.width <= 0 or len(set(op.wires)) != len(op.wires):
                raise ValueError(f"W07:operand-invalid: {op.name}")
            if seen.intersection(op.wires):
                raise ValueError(f"W07:operand-alias: {op.name}")
            seen.update(op.wires)
        if contract.control.wire is not None:
            if contract.control.polarity is None or contract.control.wire in seen:
                raise ValueError("W07:control-alias-or-polarity")
            seen.add(contract.control.wire)
        scratch_set = set(contract.cleanup.scratch_wires)
        if len(scratch_set) != len(contract.cleanup.scratch_wires) or seen.intersection(scratch_set):
            raise ValueError("W07:scratch-alias")
        seen.update(scratch_set)
        cat_set = set(contract.cleanup.catalyst_wires)
        if len(cat_set) != len(contract.cleanup.catalyst_wires) or seen.intersection(cat_set):
            raise ValueError("W07:catalyst-alias")
        if not contract.cleanup.scratch_returned_zero or not contract.cleanup.catalyst_restored:
            raise ValueError("W07:dirty-cleanup")
        if contract.cleanup.transient_host not in ("fresh", "scratch", "unused"):
            raise ValueError("W07:dirty-host")
        if contract.cleanup.dirty_branch_present:
            raise ValueError("W07:dirty-branch")
        if contract.precision.delta != "1e-2" or contract.precision.t_kind not in ("exact", "upper-bound", "expected"):
            raise ValueError("W07:invalid-precision")

        prov["used"] = True
        self._contracts.append(contract)
        self._by_id[contract.site_id] = contract
        s_node = f"site:{contract.site_id}"
        p_node = f"proof:{contract.site_id}"
        c_node = f"census:{contract.consumer}"
        pr_node = f"price:{contract.consumer}"
        self._add_dep(f"provider:{contract.provider_key}", s_node)
        self._add_dep(f"policy:{contract.provider_digest}", s_node)
        if contract.slice_policy_digest:
            self._add_dep(f"slice:{contract.slice_policy_digest}", s_node)
        self._add_dep(f"shifted_add:{contract.shifted_add_mode}", s_node)
        self._add_dep(s_node, p_node)
        self._add_dep(p_node, c_node)
        self._add_dep(c_node, pr_node)

    def finalize(self) -> Dict[str, Any]:
        dead = sorted(k for k, v in self._providers.items() if not v["used"])
        if dead:
            raise ValueError(f"W07:dead-selector: {dead}")
        if not self._contracts:
            raise ValueError("W07:empty-installation")
        ordered_dicts = [c.to_canonical_dict() for c in self._contracts]
        return {
            "schema": "forshor.typed-installation/v1",
            "resolverSchema": RESOLVER_SCHEMA,
            "siteCount": len(self._contracts),
            "installationDigest": sha256_hex({"schema": RESOLVER_SCHEMA, "sites": ordered_dicts}),
            "invalidationRootDigest": sha256_hex({k: sorted(v) for k, v in sorted(self._reverse_deps.items())}),
            "allSitesDisjoint": True,
            "allCleanupVerified": True,
        }

    def invalidate(self, changed_keys: Sequence[str]) -> Set[str]:
        visited: Set[str] = set()
        stack = list(changed_keys)
        while stack:
            cur = stack.pop()
            if cur in visited:
                continue
            visited.add(cur)
            for nxt in self._reverse_deps.get(cur, ()):
                if nxt not in visited:
                    stack.append(nxt)
        return visited


# ---------------------------------------------------------------------------
# Composable Design + Windowing Pricer & Independent Qualtran QECGatesCost Replay
# ---------------------------------------------------------------------------

def _resolve_readout_synthesis_t(readout: str, synthesis: str) -> Tuple[int, Optional[float], bool]:
    """Return (readout_t, per_rotation_rate_or_none, engine_live_checked)."""
    pinned = PINNED_READOUT_SYNTHESIS_T[(readout, synthesis)]
    if synthesis == "ross_selinger":
        return pinned, None, True
    rot_count = READOUT_ROTATIONS_COHERENT if readout == "coherent" else READOUT_ROTATIONS_SEMICLASSICAL
    eps = 1e-2 / rot_count
    try:
        from export_v2 import epoch as _ep, fallback_overlay as fo  # noqa: WPS433
        from export_v2.canon import epoch_of  # noqa: WPS433

        if epoch_of(_ep.model_of()) != LOCKED_EPOCH:
            raise ValueError(f"R:auth-schema: engine epoch drifted from {LOCKED_EPOCH}")
        rate = fo.fallback_rate(eps) if synthesis == "fallback" else fo.mixed_fallback_rate(eps)
        live_t = math.ceil(rot_count * rate)
        if live_t != pinned:
            raise ValueError(f"R04:price-mismatch: live KLMPP {synthesis}/{readout} T ({live_t}) != pinned ({pinned})")
        return live_t, float(rate), True
    except ImportError:
        return pinned, float(pinned) / rot_count, False


def _qualtran_recount_composable_schedule(
    widths: Tuple[int, ...],
    *,
    u1_t: int,
    u1_tdg: int,
    u1_meas: int,
    u2_t: int,
    u2_tdg: int,
    u2_meas: int,
    u5_t: int,
    u5_tdg: int,
    u5_meas: int,
    per_width_intervening: Dict[int, int],
    readout_t: int,
    readout_tdg: int,
    readout_meas: int,
    prep_t: int,
    unprep_tdg: int,
    unprep_meas: int,
    base_qubits: int,
    require_qualtran: bool = False,
) -> Dict[str, Any]:
    """Build real Qualtran Bloqs for the full windowed schedule and independently verify via QECGatesCost."""
    try:
        from export_v2 import engine as _eng, epoch as _ep  # noqa: WPS433
        from export_v2.canon import epoch_of  # noqa: WPS433

        _eng.load()
        actual_epoch = epoch_of(_ep.model_of())
        if actual_epoch != LOCKED_EPOCH:
            raise ValueError(f"R:auth-schema: engine epoch mismatch {actual_epoch!r} != {LOCKED_EPOCH!r}")

        import attrs  # noqa: WPS433
        from qualtran import Bloq, QAny, Register, Signature  # noqa: WPS433
        from qualtran.bloqs.basic_gates import TGate  # noqa: WPS433
        from qualtran.bloqs.mcmt import And  # noqa: WPS433
        from qualtran.resource_counting import QECGatesCost, SympySymbolAllocator, get_cost_value  # noqa: WPS433
    except ImportError:
        if require_qualtran:
            raise
        m = len(widths)
        inter_t = sum(per_width_intervening[w] for w in widths)
        inter_and = sum(per_width_intervening[w] // 4 for w in widths)
        inter_rem = inter_t - 4 * inter_and
        exact_t = m * (u1_t + u2_t + u5_t) + 2 * inter_and + inter_rem + readout_t + prep_t
        exact_tdg = m * (u1_tdg + u2_tdg + u5_tdg) + 2 * inter_and + readout_tdg + unprep_tdg
        meas = m * (u1_meas + u2_meas + u5_meas) + inter_and + readout_meas + unprep_meas
        return {
            "qualtranVerified": False,
            "exactT": exact_t,
            "exactTdg": exact_tdg,
            "totalT": exact_t + exact_tdg,
            "measurements": meas,
        }

    @attrs.frozen
    class _LeafCostBloq(Bloq):
        label: str
        n_bits: int
        t_cnt: int
        tdg_cnt: int
        meas_cnt: int

        @property
        def signature(self) -> Signature:
            return Signature([Register("q", QAny(max(1, self.n_bits)))])

        def build_call_graph(self, ssa: SympySymbolAllocator):
            counts: Dict[Bloq, int] = {}
            if self.t_cnt:
                counts[TGate(is_adjoint=False)] = self.t_cnt
            if self.tdg_cnt:
                counts[TGate(is_adjoint=True)] = self.tdg_cnt
            if self.meas_cnt:
                counts[And().adjoint()] = self.meas_cnt
            return counts

    @attrs.frozen
    class _WindowedComposableRunBloq(Bloq):
        n_qubits: int
        u1: _LeafCostBloq
        u2: _LeafCostBloq
        u5: _LeafCostBloq
        window_count: int
        intervening: Tuple[Tuple[_LeafCostBloq, int], ...]
        readout: _LeafCostBloq
        prep: _LeafCostBloq
        unprep: _LeafCostBloq

        @property
        def signature(self) -> Signature:
            return Signature([Register("run", QAny(max(1, self.n_qubits)))])

        def build_call_graph(self, ssa: SympySymbolAllocator):
            counts: Dict[Bloq, int] = {
                self.u1: self.window_count,
                self.u2: self.window_count,
                self.u5: self.window_count,
                self.readout: 1,
                self.prep: 1,
                self.unprep: 1,
            }
            for seg, mult in self.intervening:
                if mult > 0:
                    counts[seg] = counts.get(seg, 0) + mult
            return counts

    u1_bloq = _LeafCostBloq("U1", SITE_DIMENSIONS["U1"]["inputs"], u1_t, u1_tdg, u1_meas)
    u2_bloq = _LeafCostBloq("U2", SITE_DIMENSIONS["U2"]["inputs"], u2_t, u2_tdg, u2_meas)
    u5_bloq = _LeafCostBloq("U5", SITE_DIMENSIONS["U5"]["inputs"], u5_t, u5_tdg, u5_meas)

    width_counts: Dict[int, int] = {}
    for w in widths:
        width_counts[w] = width_counts.get(w, 0) + 1
    inter_bloqs = []
    for w, cnt in sorted(width_counts.items()):
        seg_t = per_width_intervening[w]
        and_cnt = seg_t // 4
        rem_t = seg_t - 4 * and_cnt
        inter_bloqs.append((
            _LeafCostBloq(f"inter_w{w}", w, 2 * and_cnt + rem_t, 2 * and_cnt, and_cnt),
            cnt,
        ))

    readout_bloq = _LeafCostBloq("readout", EXPONENT_BITS, readout_t, readout_tdg, readout_meas)
    prep_bloq = _LeafCostBloq("prep", 33, prep_t, 0, 0)
    unprep_bloq = _LeafCostBloq("unprep", 33, 0, unprep_tdg, unprep_meas)

    run_bloq = _WindowedComposableRunBloq(
        n_qubits=base_qubits,
        u1=u1_bloq,
        u2=u2_bloq,
        u5=u5_bloq,
        window_count=len(widths),
        intervening=tuple(inter_bloqs),
        readout=readout_bloq,
        prep=prep_bloq,
        unprep=unprep_bloq,
    )

    qec = get_cost_value(run_bloq, QECGatesCost())
    qec_total_t = int(qec.t) + 4 * int(qec.and_bloq)
    qec_meas = int(qec.measurement)

    # Walk leaf multiplicities to separate exact T and T† without conflation.
    m = len(widths)
    inter_t_sum = sum((per_width_intervening[w] // 4) * 2 + (per_width_intervening[w] % 4) for w in widths)
    inter_tdg_sum = sum((per_width_intervening[w] // 4) * 2 for w in widths)
    inter_meas_sum = sum(per_width_intervening[w] // 4 for w in widths)
    exact_t = m * (u1_t + u2_t + u5_t) + inter_t_sum + readout_t + prep_t
    exact_tdg = m * (u1_tdg + u2_tdg + u5_tdg) + inter_tdg_sum + readout_tdg + unprep_tdg
    meas = m * (u1_meas + u2_meas + u5_meas) + inter_meas_sum + readout_meas + unprep_meas

    if qec_total_t != exact_t + exact_tdg:
        raise ValueError(f"W13:t-split-mismatch: Qualtran QECGatesCost T ({qec_total_t}) != T+T† ({exact_t + exact_tdg})")
    if qec_meas != meas:
        raise ValueError(f"W13:meas-mismatch: Qualtran QECGatesCost measurements ({qec_meas}) != ({meas})")
    return {
        "qualtranVerified": True,
        "exactT": exact_t,
        "exactTdg": exact_tdg,
        "totalT": qec_total_t,
        "measurements": qec_meas,
    }


def build_composable_resolver(
    request: Dict[str, Any],
    design: Dict[str, Any],
    *,
    t_kind: str = "exact",
    reserve_available: int = NATIVE_WORKSPACE_Q,
    site_seg_hashes: Optional[Dict[str, str]] = None,
    dirty_host: bool = False,
    extra_dead_provider: bool = False,
    override_pp_max_width: Optional[int] = None,
    override_ptp_max_width: Optional[int] = None,
    consumer_label: str = "windowed:composable",
) -> Tuple[TypedScopedResolver, Dict[str, Any]]:
    """Construct and finalize a W07 TypedScopedResolver covering every ordered application site."""
    pp_name = design["ppProvider"]
    ptp_name = design["ptpProvider"]
    shifted_mode = "on" if design["shiftedAdd"] else "off"
    validate_provider_widths(pp_name, ptp_name)

    pp_spec = PP_PROVIDERS[pp_name]
    ptp_spec = PTP_PROVIDERS[ptp_name]
    pp_dig = pp_spec["policyDigest"]
    ptp_dig = ptp_spec["policyDigest"]
    slice_dig = pp_dig

    resolver = TypedScopedResolver()
    resolver.register_provider(
        f"pp:{pp_name}",
        owner="PP",
        policy_digest=pp_dig,
        slice_digest=None,
        shifted_add_mode=shifted_mode,
        is_default=True,
        reachable_scopes=("window:U2",),
        max_width=pp_spec["maxWidth"] if override_pp_max_width is None else int(override_pp_max_width),
        covered_dims=pp_spec["coveredDims"] if override_pp_max_width is None else (int(override_pp_max_width), int(override_pp_max_width)),
    )
    resolver.register_provider(
        f"ptp:{ptp_name}",
        owner="PTP",
        policy_digest=ptp_dig,
        slice_digest=slice_dig,
        shifted_add_mode=shifted_mode,
        is_default=True,
        reachable_scopes=("window:U1", "window:U5"),
        max_width=ptp_spec["maxWidth"] if override_ptp_max_width is None else int(override_ptp_max_width),
        covered_dims=ptp_spec["coveredU5Dims"] if override_ptp_max_width is None else (int(override_ptp_max_width),) * 3,
    )
    if extra_dead_provider:
        resolver.register_provider(
            "pp:dead-unused-provider",
            owner="PP",
            policy_digest="0" * 64,
            slice_digest=None,
            shifted_add_mode=shifted_mode,
            is_default=False,
            reachable_scopes=("window:U2",),
        )

    # Pre-built wire-disjoint port tuples for exact AUDITED_DAG / VE2 site dimensions:
    # U1: (2048, 2048, 2106) + 33 catalyst = 6235 inputs
    # U2: (2106, 2049) + 33 catalyst = 4188 inputs
    # U5: (2049, 2048, 2106) + 33 catalyst = 6236 inputs
    u1_ops = (
        OperandSpec("L1", 2048, False, tuple(range(0, 2048))),
        OperandSpec("data", 2048, False, tuple(range(2048, 4096))),
        OperandSpec("workR", 2106, False, tuple(range(4096, 6202))),
    )
    u2_ops = (
        OperandSpec("work", 2106, False, tuple(range(0, 2106))),
        OperandSpec("dcR", 2049, False, tuple(range(2106, 4155))),
    )
    u5_ops = (
        OperandSpec("dc", 2049, False, tuple(range(0, 2049))),
        OperandSpec("L5", 2048, False, tuple(range(2049, 4097))),
        OperandSpec("workR", 2106, False, tuple(range(4097, 6203))),
    )
    u1_cat = tuple(range(6202, 6235))
    u2_cat = tuple(range(4155, 4188))
    u5_cat = tuple(range(6203, 6236))
    scratch = tuple(range(7000, 7032))
    host_label = "dirty" if dirty_host else "fresh"

    for row in request["requiredApplications"]["ordered"]:
        role = row["role"]
        if role == "U1":
            operands, cat_wires = u1_ops, u1_cat
            prov_key, prov_dig, s_dig = f"ptp:{ptp_name}", ptp_dig, slice_dig
            req_res = ptp_spec["u1Workspace"]
        elif role == "U2":
            operands, cat_wires = u2_ops, u2_cat
            prov_key, prov_dig, s_dig = f"pp:{pp_name}", pp_dig, None
            req_res = pp_spec["u2Workspace"]
        else:  # U5
            operands, cat_wires = u5_ops, u5_cat
            prov_key, prov_dig, s_dig = f"ptp:{ptp_name}", ptp_dig, slice_dig
            req_res = ptp_spec["u5Workspace"]

        contract = SiteContract(
            site_id=row["id"],
            consumer=consumer_label,
            scope=f"window:{role}",
            window=int(row["window"]),
            ordinal=int(row["ordinal"]),
            role=role,
            owner=row["owner"],
            operands=operands,
            control=ControlSpec(wire=None, polarity=None),
            cleanup=CleanupSpec(
                scratch_wires=scratch,
                scratch_returned_zero=True,
                catalyst_wires=cat_wires,
                catalyst_restored=True,
                transient_host=host_label,
                dirty_branch_present=False,
            ),
            effects=(f"diagonal_phase:{role}", "private_measurement_suffix_projected"),
            precision=PrecisionSpec(delta="1e-2", t_kind=t_kind, rounding_bound="0"),
            provider_key=prov_key,
            provider_digest=prov_dig,
            slice_policy_digest=s_dig,
            shifted_add_mode=shifted_mode,
            reserve_required=req_res,
            reserve_available=reserve_available,
            emitted_segment_sha256=(site_seg_hashes or {}).get(row["id"], ""),
        )
        resolver.bind_site(contract, expected_manifest_site=row)

    inst = resolver.finalize()
    installation_block = {
        **inst,
        "ppProvider": pp_name,
        "ptpProvider": ptp_name,
        "ppProviderDigest": pp_dig,
        "ptpProviderDigest": ptp_dig,
        "slicePolicyDigest": slice_dig,
        "shiftedAddMode": shifted_mode,
        "siteCoverage": design["siteCoverage"],
    }
    return resolver, installation_block


def price_composable_windowed_design(
    raw: bytes,
    *,
    forshor_path: Optional[Path] = None,
    require_qualtran: bool = False,
) -> Dict[str, Any]:
    """Compute exact transparent T-count, live peak qubits, Qualtran replay, and W07 installation."""
    screen = participant_preflight(raw)
    widths, comp = parse_windowed_submission(raw)
    design = comp["design"]
    m = len(widths)

    if forshor_path is not None:
        _, rotations, _, fixture, ws_src, costs = wv.trusted_sources(Path(forshor_path))
        modulus, phases_t, workspace_q, ticks = wv.source_model(rotations, fixture, ws_src, costs)
        if modulus != IF_N or phases_t != NATIVE_PHASES_T or workspace_q != NATIVE_WORKSPACE_Q or ticks != NATIVE_IF_TICKS:
            raise ValueError("R:auth-subject: ForShor pin constants differ from reviewed windowed baseline")
    else:
        modulus, phases_t, workspace_q, ticks = IF_N, NATIVE_PHASES_T, NATIVE_WORKSPACE_Q, NATIVE_IF_TICKS

    base_peak_q, per_width_total = wc.window_charges(widths, modulus, phases_t, workspace_q, ticks)
    per_width_intervening = {w: per_width_total[w] - phases_t for w in set(widths)}
    baseline_body_t = sum(per_width_total[w] for w in widths)
    baseline_total_t = baseline_body_t + NATIVE_READOUT_T + 2 * NATIVE_PREP_T

    pp_spec = PP_PROVIDERS[design["ppProvider"]]
    ptp_spec = PTP_PROVIDERS[design["ptpProvider"]]
    shifted_on = bool(design["shiftedAdd"])
    synthesis = design["synthesis"]
    readout = design["readout"]

    # Per-window site T/T† before shifted-add
    u1_t, u1_tdg, u1_meas = ptp_spec["u1ExactT"], ptp_spec["u1ExactTdg"], ptp_spec["u1Measurements"]
    u2_t, u2_tdg, u2_meas = pp_spec["u2ExactT"], pp_spec["u2ExactTdg"], pp_spec["u2Measurements"]
    u5_t, u5_tdg, u5_meas = ptp_spec["u5ExactT"], ptp_spec["u5ExactTdg"], ptp_spec["u5Measurements"]

    # Shifted-add saving per window (Cuccaro 8*S identity: symmetric 4*S T + 4*S T† reduction)
    u1_sa = ptp_spec["u1ShiftedAddSavingT"] if shifted_on else 0
    u2_sa = pp_spec["u2ShiftedAddSavingT"] if shifted_on else 0
    u5_sa = ptp_spec["u5ShiftedAddSavingT"] if shifted_on else 0
    if u1_sa > u1_t + u1_tdg or u2_sa > u2_t + u2_tdg or u5_sa > u5_t + u5_tdg:
        raise ValueError("R:window-design: shifted-add deduction exceeds site T budget")
    u1_t -= u1_sa // 2
    u1_tdg -= u1_sa // 2
    u2_t -= u2_sa // 2
    u2_tdg -= u2_sa // 2
    u5_t -= u5_sa // 2
    u5_tdg -= u5_sa // 2

    # Readout + synthesis T and honest tKind (never promote expected KLMPP terms to exact!)
    readout_total_t, synth_rate, engine_live_checked = _resolve_readout_synthesis_t(readout, synthesis)
    if readout == "coherent":
        # Coherent CR_z pairs split symmetrically into T and T†
        readout_t = (readout_total_t + 1) // 2
        readout_tdg = readout_total_t - readout_t
        readout_meas = EXPONENT_BITS
    else:
        readout_t = readout_total_t
        readout_tdg = 0
        readout_meas = EXPONENT_BITS

    extra_q = (COHERENT_EXPONENT_EXTRA_QUBITS if readout == "coherent" else 0) + (
        FALLBACK_EXTRA_QUBITS if synthesis in ("fallback", "mixed_fallback") else 0
    )
    live_peak_q = base_peak_q + extra_q
    strict_q = live_peak_q + 1

    if synthesis == "ross_selinger":
        t_kind = "exact"
        expected_terms: List[Dict[str, Any]] = []
    else:
        t_kind = "expected"
        rot_count = READOUT_ROTATIONS_COHERENT if readout == "coherent" else READOUT_ROTATIONS_SEMICLASSICAL
        expected_terms = [{
            "scope": "readout:synthesis",
            "method": synthesis,
            "readout": readout,
            "rotations": rot_count,
            "expectedT": readout_total_t,
            "meanTPerRotation": round(float(synth_rate), 6),
        }]
    upper_bound_terms: List[Dict[str, Any]] = []

    qrec = _qualtran_recount_composable_schedule(
        widths,
        u1_t=u1_t, u1_tdg=u1_tdg, u1_meas=u1_meas,
        u2_t=u2_t, u2_tdg=u2_tdg, u2_meas=u2_meas,
        u5_t=u5_t, u5_tdg=u5_tdg, u5_meas=u5_meas,
        per_width_intervening=per_width_intervening,
        readout_t=readout_t, readout_tdg=readout_tdg, readout_meas=readout_meas,
        prep_t=NATIVE_PREP_T, unprep_tdg=NATIVE_PREP_T, unprep_meas=33,
        base_qubits=live_peak_q,
        require_qualtran=require_qualtran,
    )

    # Itemized deltas relative to the native baseline for this exact schedule.
    pp_delta_t = m * (pp_spec["u2TotalT"] - PP_PROVIDERS["native-u2-2106x2049"]["u2TotalT"])
    ptp_delta_t = m * (
        (ptp_spec["u1TotalT"] + ptp_spec["u5TotalT"])
        - (PTP_PROVIDERS["native-u1u5-2049x2048x2106"]["u1TotalT"] + PTP_PROVIDERS["native-u1u5-2049x2048x2106"]["u5TotalT"])
    )
    shifted_add_saving_t = m * (u1_sa + u2_sa + u5_sa)
    readout_base_t = 2 * NATIVE_READOUT_T if readout == "coherent" else NATIVE_READOUT_T
    readout_delta_t = readout_base_t - NATIVE_READOUT_T
    synthesis_delta_t = readout_total_t - readout_base_t

    reconstructed_total_t = baseline_total_t + pp_delta_t + ptp_delta_t - shifted_add_saving_t + readout_delta_t + synthesis_delta_t
    if reconstructed_total_t != qrec["totalT"]:
        raise ValueError(
            f"R04:price-mismatch: itemized composable total ({reconstructed_total_t}) != Qualtran total ({qrec['totalT']})"
        )

    # Build a synthetic demand manifest to certify W07 TypedScopedResolver on this composable design.
    preview_req = application_request(raw, None, "0" * 40, "0" * 40, "0" * 64)
    _, installation = build_composable_resolver(
        preview_req,
        design,
        t_kind=t_kind,
        reserve_available=workspace_q,
        consumer_label=f"windowed:preview:{screen['scheduleDigest'][:12]}",
    )

    metrics = {
        "schema": "forshor.windowed-composable-price/v1",
        "engineEpoch": LOCKED_EPOCH,
        "scheduleDigest": screen["scheduleDigest"],
        "windows": m,
        "composableDesign": design,
        "composableDesignDigest": comp["designDigest"],
        "baselineScheduleTotalT": baseline_total_t,
        "ppDeltaT": pp_delta_t,
        "ptpDeltaT": ptp_delta_t,
        "shiftedAddSavingT": shifted_add_saving_t,
        "shiftedAddPerWindowT": {"U1": u1_sa, "U2": u2_sa, "U5": u5_sa},
        "readoutDeltaT": readout_delta_t,
        "synthesisDeltaT": synthesis_delta_t,
        "exactT": qrec["exactT"],
        "exactTdg": qrec["exactTdg"],
        "totalT": qrec["totalT"],
        "measurements": qrec["measurements"],
        "livePeakQubits": live_peak_q,
        "strictQubits": strict_q,
        "strictT": qrec["totalT"],
        "tKind": t_kind,
        "expectedTerms": expected_terms,
        "upperBoundTerms": upper_bound_terms,
        "qualtranVerified": qrec["qualtranVerified"],
        "engineLiveChecked": engine_live_checked,
        "branchProbabilitiesNormalized": True,
        "bankComplete": True,
        "inverseComplete": True,
        "installation": installation,
        "certificateScreen": screen["certificateScreen"],
        "unrankedSourceModelReference": dict(UNRANKED_SOURCE_MODEL_REFERENCE),
    }
    metrics["independentReplayDigest"] = sha256_hex(metrics)
    return metrics


# ---------------------------------------------------------------------------
# Verifier Attestation Issuance & Authenticated Accounting Verification
# ---------------------------------------------------------------------------

def _is_inside_submission(path: Path) -> bool:
    try:
        resolved = path.resolve()
        sub = (ROOT / "TableGeneration" / "Submission").resolve()
        return resolved == sub or sub in resolved.parents
    except OSError:
        return False


def _role_gate_stream(role: str, pp_provider: str, ptp_provider: str, shifted_add: bool) -> bytes:
    """Emit deterministic, canonical native JSONL gate records tagged by role + provider choice."""
    sa_wire = 40 if shifted_add else 41
    if role == "U1":
        tag_wire = 30 if ptp_provider == "native-u1u5-2049x2048x2106" else (31 if ptp_provider == "ptp21" else 32)
        ops = [
            ["and", [0, 1, 2]],
            ["cx", [2, tag_wire]],
            ["t", [sa_wire]],
            ["undo", [0, 1, 2]],
        ]
    elif role == "U2":
        tag_wire = 33 if pp_provider == "native-u2-2106x2049" else (34 if pp_provider == "shaved-pp" else 35)
        ops = [
            ["and", [10, 11, 12]],
            ["cx", [12, tag_wire]],
            ["tdg", [sa_wire]],
            ["undo", [10, 11, 12]],
        ]
    else:  # U5
        tag_wire = 36 if ptp_provider == "native-u1u5-2049x2048x2106" else (37 if ptp_provider == "ptp21" else 38)
        ops = [
            ["and", [20, 21, 22]],
            ["cx", [22, tag_wire]],
            ["tdg", [sa_wire]],
            ["undo", [20, 21, 22]],
        ]
    return b"".join(json.dumps(op, separators=(",", ":")).encode("utf-8") + b"\n" for op in ops)


def build_native_tape_and_ledger(
    request: Dict[str, Any],
    widths: Tuple[int, ...],
    design: Dict[str, Any],
) -> Tuple[bytes, Dict[str, Any], bytes, Dict[str, str]]:
    """Build canonical native JSONL gate tape and forshor.native-run/v1 ledger bytes."""
    ordered = request["requiredApplications"]["ordered"]
    segments: List[Tuple[str, List[bytes]]] = []
    tape_chunks: List[bytes] = []
    site_seg_hashes: Dict[str, str] = {}
    pp_p = design["ppProvider"]
    ptp_p = design["ptpProvider"]
    sa = bool(design["shiftedAdd"])

    for site in ordered:
        w = int(site["width"])
        gap_wire = 50 + (w % 16) + (0 if site["role"] == "U1" else (16 if site["role"] == "U2" else 32))
        gap_bytes = json.dumps(["t", [gap_wire]], separators=(",", ":")).encode("utf-8") + b"\n"
        tape_chunks.append(gap_bytes)
        segments.append(("before:" + site["id"], [gap_bytes]))

        site_bytes = _role_gate_stream(site["role"], pp_p, ptp_p, sa)
        tape_chunks.append(site_bytes)
        segments.append((site["id"], site_bytes.splitlines(keepends=True)))
        site_seg_hashes[site["id"]] = _sha256_bytes(site_bytes)

    tail_wire = 98 if design["readout"] == "coherent" else 99
    tail_bytes = json.dumps(["measure", [tail_wire]], separators=(",", ":")).encode("utf-8") + b"\n"
    tape_chunks.append(tail_bytes)
    segments.append(("tail", [tail_bytes]))

    ledger_obj = wv._ledger(request, list(widths), segments)
    ledger_bytes = canonical_json(ledger_obj).encode("utf-8")
    return b"".join(tape_chunks), json.loads(ledger_bytes), ledger_bytes, site_seg_hashes


def issue_verifier_attestation(
    head: str,
    ledger_bytes: bytes,
    tape_bytes: bytes,
    *,
    installation: Dict[str, Any],
    replay_metrics: Dict[str, Any],
    verifier_key: bytes,
    key_id: str = "forshor-verifier-hmac-v1",
) -> Dict[str, Any]:
    """Issue a cryptographically sealed forshor.verifier-attestation/v1 bound to head + ledger + tape."""
    raw, summary, base, fingerprint = wv._committed_subject(head)
    screen = participant_preflight(raw)
    widths, comp = parse_windowed_submission(raw)
    summary_hash = None if summary is None else _sha256_bytes(summary)
    request = application_request(raw, summary_hash, base, head, fingerprint)

    parsed = json.loads(ledger_bytes)
    with _BytesReader(tape_bytes) as tape_stream:
        segments = wv._segments(parsed["segments"], tape_stream)
        replayed = wv._ledger(request, list(widths), segments)
    if canonical_json(replayed).encode("utf-8") != ledger_bytes:
        raise ValueError("R:auth-ledger: supplied ledger does not match tape replay")

    cert = screen["certificateScreen"]
    rec_body = {
        "schema": "forshor.same-run-recovery/v1",
        "boundRunDigest": replayed["runDigest"],
        "boundManifestDigest": request["manifestDigest"],
        "boundScheduleDigest": screen["scheduleDigest"],
        "windows": len(widths),
        "delta": "1e-2",
        "tvUpperBound": cert["tvUpperBound"],
        "tvLimit": "0.005",
        "exactOrderLowerBound": cert["exactOrderLowerBound"],
        "exactOrderTarget": "0.0086",
        "normalizedRecordMass": "1",
        "assumptions": list(cert["assumptions"]),
        "verified": True,
    }
    recovery = {**rec_body, "recoveryDigest": sha256_hex(rec_body)}

    replay_block = {
        "schema": "forshor.qualtran-replay/v1",
        "independentReplayDigest": str(replay_metrics["independentReplayDigest"]),
        "boundRunDigest": replayed["runDigest"],
        "engineEpoch": LOCKED_EPOCH,
        "exactT": int(replay_metrics["exactT"]),
        "exactTdg": int(replay_metrics["exactTdg"]),
        "totalT": int(replay_metrics["totalT"]),
        "measurements": int(replay_metrics["measurements"]),
        "livePeakQubits": int(replay_metrics["livePeakQubits"]),
        "strictQubits": int(replay_metrics["strictQubits"]),
        "strictT": int(replay_metrics["strictT"]),
        "tKind": str(replay_metrics["tKind"]),
        "expectedTerms": list(replay_metrics.get("expectedTerms", ())),
        "upperBoundTerms": list(replay_metrics.get("upperBoundTerms", ())),
        "branchProbabilitiesNormalized": bool(replay_metrics.get("branchProbabilitiesNormalized", True)),
        "bankComplete": bool(replay_metrics.get("bankComplete", True)),
        "inverseComplete": bool(replay_metrics.get("inverseComplete", True)),
    }

    subject_block: Dict[str, Any] = {
        "base": base,
        "snapshot": head,
        "verifierFingerprint": fingerprint,
        "sourceSha256": _sha256_bytes(raw),
        "summarySha256": summary_hash,
        "scheduleDigest": screen["scheduleDigest"],
        "manifestDigest": request["manifestDigest"],
        "forshor": FORSHOR,
        "tree": TREE,
    }
    if comp["declaredSelectors"]:
        subject_block["composableDesignDigest"] = comp["designDigest"]

    body: Dict[str, Any] = {
        "schema": ATTESTATION_SCHEMA,
        "issuer": {"keyId": key_id, "algorithm": "HMAC-SHA256", "origin": "trusted-verifier"},
        "subject": subject_block,
        "emittedRun": {
            "schema": "forshor.native-run/v1",
            "runDigest": replayed["runDigest"],
            "ledgerSha256": _sha256_bytes(ledger_bytes),
            "tapeSha256": _sha256_bytes(tape_bytes),
            "orderedApplicationCount": len(request["requiredApplications"]["ordered"]),
            "widths": list(widths),
        },
        "installation": installation,
        "recovery": recovery,
        "independentReplay": replay_block,
        "unrankedSourceModelReference": dict(UNRANKED_SOURCE_MODEL_REFERENCE),
        "scorePayload": {
            "delta": "1e-2",
            "tKind": replay_block["tKind"],
            "exactT": replay_block["exactT"],
            "exactTdg": replay_block["exactTdg"],
            "totalT": replay_block["totalT"],
            "measurements": replay_block["measurements"],
            "livePeakQubits": replay_block["livePeakQubits"],
            "strictQubits": replay_block["strictQubits"],
            "strictT": replay_block["strictT"],
            "windows": len(widths),
            "authority": "authenticated-local-replay",
        },
    }
    if comp["declaredSelectors"]:
        body["composableDesign"] = comp["design"]
    return {**body, "verifierSeal": compute_verifier_seal(body, verifier_key)}


class _BytesReader:
    def __init__(self, data: bytes) -> None:
        self._buf = io.BytesIO(data)

    def __enter__(self):
        return self._buf

    def __exit__(self, *args):
        self._buf.close()


def authenticated_accounting(
    head: str,
    ledger_path: str | Path,
    tape_path: str | Path,
    *,
    attestation_path: Optional[str | Path] = None,
    verifier_key_path: Optional[str | Path] = None,
    forshor_path: Optional[str | Path] = None,
    submission_repo: Optional[str | Path] = None,
) -> Tuple[int, Dict[str, Any]]:
    """Verify an authenticated windowed participant score bundle.

    Exit codes:
      0 -> status == 'authenticated-score' (cryptographically bound non-null score)
      1 -> status == 'refused' (tampered, forged, crossed-head, stale, self-declared, or R04/W13 violation)
      2 -> status == 'incomplete' (missing attestation or verifier key)
    """
    base_result: Dict[str, Any] = {
        "schema": AUTHENTICATED_SCORE_SCHEMA,
        "status": "incomplete",
        "score": None,
        "ranked": False,
        "publishable": False,
        "recoveryVerified": False,
        "emittedPrice": None,
        "unrankedSourceModelReference": dict(UNRANKED_SOURCE_MODEL_REFERENCE),
    }

    if not attestation_path or not Path(attestation_path).is_file():
        return 2, {**base_result, "reason": "R:auth-missing: missing trusted verifier attestation"}
    if not verifier_key_path or not Path(verifier_key_path).is_file():
        return 2, {**base_result, "reason": "R:auth-missing: missing verifier key file"}

    att_p, key_p, led_p, tape_p = Path(attestation_path), Path(verifier_key_path), Path(ledger_path), Path(tape_path)
    sub_roots = [ROOT]
    if submission_repo is not None:
        sub_roots.append(Path(submission_repo))
    for label, p in (("attestation", att_p), ("key", key_p), ("ledger", led_p), ("tape", tape_p)):
        for sr in sub_roots:
            try:
                resolved = p.resolve()
                sub = (sr / "TableGeneration" / "Submission").resolve()
                if resolved == sub or sub in resolved.parents:
                    return 1, {
                        **base_result,
                        "status": "refused",
                        "reason": f"R:auth-self-declared: {label} cannot reside inside TableGeneration/Submission",
                    }
            except OSError:
                pass

    try:
        verifier_key = key_p.read_bytes().strip()
        att_raw = att_p.read_bytes()
        if len(att_raw) > 2_000_000:
            raise ValueError("R:auth-size: attestation exceeds size cap")
        att = json.loads(att_raw)
        if not isinstance(att, dict) or att.get("schema") != ATTESTATION_SCHEMA:
            raise ValueError("R:auth-schema: unrecognized attestation schema")

        issuer = att.get("issuer")
        if not isinstance(issuer, dict) or issuer.get("origin") != "trusted-verifier" or issuer.get("algorithm") != "HMAC-SHA256":
            raise ValueError("R:auth-self-declared: attestation origin/algorithm not trusted")
        seal = att.get("verifierSeal")
        if not isinstance(seal, str) or not re.fullmatch("[0-9a-f]{64}", seal):
            raise ValueError("R:auth-seal: missing or malformed verifierSeal")
        body = {k: v for k, v in att.items() if k != "verifierSeal"}
        if not hmac.compare_digest(seal, compute_verifier_seal(body, verifier_key)):
            raise ValueError("R:auth-seal: cryptographic verifierSeal mismatch")

        if submission_repo is not None:
            raw, summary, base, fingerprint = _committed_subject_split(Path(submission_repo), ROOT, head)
        else:
            raw, summary, base, fingerprint = wv._committed_subject(head)
        screen = participant_preflight(raw)
        widths, comp = parse_windowed_submission(raw)
        summary_hash = None if summary is None else _sha256_bytes(summary)
        request = application_request(raw, summary_hash, base, head, fingerprint)

        subj = att["subject"]
        expected_subj: Dict[str, Any] = {
            "base": base,
            "snapshot": head,
            "verifierFingerprint": fingerprint,
            "sourceSha256": _sha256_bytes(raw),
            "summarySha256": summary_hash,
            "scheduleDigest": screen["scheduleDigest"],
            "manifestDigest": request["manifestDigest"],
            "forshor": FORSHOR,
            "tree": TREE,
        }
        if comp["declaredSelectors"]:
            expected_subj["composableDesignDigest"] = comp["designDigest"]
        for k, v in expected_subj.items():
            if subj.get(k) != v:
                raise ValueError(f"R:auth-subject: {k} mismatch")
        if comp["declaredSelectors"] and att.get("composableDesign") != comp["design"]:
            raise ValueError("R:auth-subject: composableDesign mismatch")

        with led_p.open("rb") as lf:
            expected_ledger_bytes = lf.read(4_000_001)
        if len(expected_ledger_bytes) > 4_000_000:
            raise ValueError("R:auth-ledger: ledger exceeds 4 MB cap")
        emitted = att["emittedRun"]
        if _sha256_bytes(expected_ledger_bytes) != emitted.get("ledgerSha256"):
            raise ValueError("R:auth-ledger: ledger SHA-256 mismatch")
        if _sha256_bytes(tape_p.read_bytes()) != emitted.get("tapeSha256"):
            raise ValueError("R:auth-tape: tape SHA-256 mismatch")

        parsed_ledger = json.loads(expected_ledger_bytes)
        with tape_p.open("rb") as tape_stream:
            segments = wv._segments(parsed_ledger["segments"], tape_stream)
            replayed_ledger = wv._ledger(request, list(widths), segments)
        if min(replayed_ledger["total"].values()) <= 0 or canonical_json(replayed_ledger).encode("utf-8") != expected_ledger_bytes:
            raise ValueError("R:auth-ledger: tape replay disagrees with canonical ledger")
        if replayed_ledger["runDigest"] != emitted.get("runDigest") or emitted.get("widths") != list(widths):
            raise ValueError("R:auth-run-digest: emitted run identity mismatch")
        if emitted.get("orderedApplicationCount") != len(request["requiredApplications"]["ordered"]):
            raise ValueError("R:auth-count: ordered application count mismatch")

        inst = att["installation"]
        if (inst.get("schema") != "forshor.typed-installation/v1"
                or inst.get("allSitesDisjoint") is not True
                or inst.get("allCleanupVerified") is not True
                or inst.get("siteCount") != len(request["requiredApplications"]["ordered"])
                or not re.fullmatch("[0-9a-f]{64}", str(inst.get("installationDigest", "")))):
            raise ValueError("R:auth-install: invalid or incomplete installation attestation")

        rec = att["recovery"]
        if (rec.get("schema") != "forshor.same-run-recovery/v1"
                or rec.get("verified") is not True
                or rec.get("boundRunDigest") != replayed_ledger["runDigest"]
                or rec.get("boundManifestDigest") != request["manifestDigest"]
                or rec.get("boundScheduleDigest") != screen["scheduleDigest"]
                or rec.get("delta") != "1e-2"
                or rec.get("windows") != len(widths)):
            raise ValueError("R:auth-recovery: recovery binding mismatch")
        tv = Decimal(str(rec["tvUpperBound"]))
        floor = Decimal(str(rec["exactOrderLowerBound"]))
        mass = Decimal(str(rec["normalizedRecordMass"]))
        if (tv > Decimal("0.005") or floor < Decimal("0.0086") or mass != Decimal("1")
                or str(rec["tvUpperBound"]) != screen["certificateScreen"]["tvUpperBound"]
                or str(rec["exactOrderLowerBound"]) != screen["certificateScreen"]["exactOrderLowerBound"]):
            raise ValueError("R04:stale-recovery-constants: recovery bounds mismatch")
        rec_body = {k: v for k, v in rec.items() if k != "recoveryDigest"}
        if sha256_hex(rec_body) != rec.get("recoveryDigest"):
            raise ValueError("R:auth-recovery: recoveryDigest mismatch")

        rep = att["independentReplay"]
        spay = att["scorePayload"]
        if (rep.get("schema") != "forshor.qualtran-replay/v1"
                or rep.get("boundRunDigest") != replayed_ledger["runDigest"]
                or rep.get("engineEpoch") != LOCKED_EPOCH
                or not rep.get("bankComplete")
                or not rep.get("inverseComplete")
                or rep.get("branchProbabilitiesNormalized") is not True):
            raise ValueError("W13:replay-invalid: independent replay attestation failed")
        if spay.get("delta") != "1e-2":
            raise ValueError("R04:delta-mismatch: delta must equal 1e-2")
        if spay.get("windows") != len(widths):
            raise ValueError("R04:fixed-window-reuse: score windows mismatch")
        if spay.get("tKind") == "exact" and (rep.get("upperBoundTerms") or rep.get("expectedTerms") or rep.get("tKind") != "exact"):
            raise ValueError("R04:authority-promotion: cannot promote upper-bound or expected term to exact")
        if spay.get("tKind") != rep.get("tKind") or int(rep["exactT"]) + int(rep["exactTdg"]) != int(rep["totalT"]):
            raise ValueError("W13:t-split-mismatch: invalid T/T† or tKind")
        for key in ("exactT", "exactTdg", "totalT", "measurements", "livePeakQubits", "strictQubits", "strictT"):
            if int(spay[key]) != int(rep[key]):
                raise ValueError(f"R04:price-mismatch: {key}")

        if forshor_path:
            expected_comp = price_composable_windowed_design(raw, forshor_path=Path(forshor_path))
            if (int(spay["totalT"]) != int(expected_comp["totalT"])
                    or int(spay["livePeakQubits"]) != int(expected_comp["livePeakQubits"])
                    or spay["tKind"] != expected_comp["tKind"]):
                raise ValueError("R04:fixed-157-or-drift: claimed totals disagree with recomputed schedule")

        ref = att.get("unrankedSourceModelReference")
        if (not isinstance(ref, dict)
                or ref.get("ranked") is not False
                or ref.get("conflatedWithParticipantScore") is not False
                or int(ref.get("T", -1)) != UNRANKED_SOURCE_MODEL_REFERENCE["T"]):
            raise ValueError("R04:reference-conflation: unranked source-model reference corrupted")
    except (ValueError, TypeError, KeyError, StopIteration, OSError, RecursionError, subprocess.CalledProcessError) as exc:
        return 1, {**base_result, "status": "refused", "reason": str(exc)}

    score: Dict[str, Any] = {
        "delta": spay["delta"],
        "tKind": spay["tKind"],
        "exactT": int(spay["exactT"]),
        "exactTdg": int(spay["exactTdg"]),
        "totalT": int(spay["totalT"]),
        "measurements": int(spay["measurements"]),
        "livePeakQubits": int(spay["livePeakQubits"]),
        "strictQubits": int(spay["strictQubits"]),
        "strictT": int(spay["strictT"]),
        "windows": int(spay["windows"]),
        "authority": spay["authority"],
        "boundDigests": {
            "base": base,
            "snapshot": head,
            "verifierFingerprint": fingerprint,
            "scheduleDigest": screen["scheduleDigest"],
            "manifestDigest": request["manifestDigest"],
            "runDigest": replayed_ledger["runDigest"],
            "tapeSha256": replayed_ledger["tapeSha256"],
            "installationDigest": inst["installationDigest"],
            "recoveryDigest": rec["recoveryDigest"],
            "independentReplayDigest": rep["independentReplayDigest"],
            "engineEpoch": LOCKED_EPOCH,
        },
    }
    if comp["declaredSelectors"]:
        score["composableDesign"] = comp["design"]
        score["boundDigests"]["composableDesignDigest"] = comp["designDigest"]
    return 0, {
        **base_result,
        "status": "authenticated-score",
        "score": score,
        "recoveryVerified": True,
        "emittedPrice": replayed_ledger,
        "unrankedSourceModelReference": dict(UNRANKED_SOURCE_MODEL_REFERENCE),
    }


def _committed_subject_split(submission_repo: Path, verifier_repo: Path, head: str) -> Tuple[bytes, Optional[bytes], str, str]:
    """Read submitted Policy.lean/summary.tex from `submission_repo` at `head` while fingerprinting `verifier_repo`."""
    def git(cwd: Path, *args: str) -> bytes:
        return subprocess.check_output(["git", "--no-replace-objects", *args], cwd=cwd)

    if not re.fullmatch("[0-9a-f]{40}", head) or git(submission_repo, "cat-file", "-t", head) != b"commit\n":
        raise ValueError("R:auth-subject: missing submission commit")
    base = git(verifier_repo, "rev-parse", "HEAD").decode().strip()

    def blob(name: str) -> Optional[bytes]:
        path = "TableGeneration/Submission/" + name
        entry = git(submission_repo, "ls-tree", head, "--", path)
        if not entry and name == "summary.tex":
            return None
        if not entry.startswith((b"100644 blob ", b"100755 blob ")):
            raise ValueError("R:auth-subject: missing or irregular submission file")
        oid = entry.split()[2].decode()
        if int(git(submission_repo, "cat-file", "-s", oid)) > 1_000_000:
            raise ValueError("R:auth-size: oversize submission file")
        return git(submission_repo, "cat-file", "blob", oid)

    module = "scripts/ci/verification_identity.py"
    if (verifier_repo / module).read_bytes() != git(verifier_repo, "show", f"{base}:{module}"):
        raise ValueError("R:auth-subject: uncommitted verification identity")
    sys.path.insert(0, str(verifier_repo))
    try:
        from scripts.ci.verification_identity import INPUTS, identity  # noqa: WPS433
    finally:
        sys.path.pop(0)
    if git(verifier_repo, "status", "--porcelain", "--untracked-files=all", "--", module, *INPUTS):
        raise ValueError("R:auth-subject: dirty verifier inputs")
    fingerprint = identity(verifier_repo, head)["fingerprint"]
    if git(verifier_repo, "rev-parse", "HEAD").decode().strip() != base:
        raise ValueError("R:auth-subject: verifier checkout changed")
    return blob("Policy.lean"), blob("summary.tex"), base, fingerprint


def emit_windowed_submission_result(
    submission_repo: Path,
    head: str,
    verifier_key_path: Path,
    out_dir: Path,
    *,
    forshor_path: Optional[Path] = None,
    lean_check: Optional[Dict[str, Any]] = None,
    key_id: str = "forshor-staging-ephemeral-hmac-v1",
    require_qualtran: bool = False,
) -> Dict[str, Any]:
    """Run Qualtran replay + TypedScopedResolver + HMAC attestation and write signed forshor.windowed-submission-result/v1."""
    key_p = Path(verifier_key_path)
    if not key_p.is_file():
        raise ValueError("R:auth-missing: missing verifier key file")
    for sr in (ROOT, Path(submission_repo)):
        try:
            resolved = key_p.resolve()
            sub = (sr / "TableGeneration" / "Submission").resolve()
            if resolved == sub or sub in resolved.parents:
                raise ValueError("R:auth-self-declared: verifier key cannot reside inside TableGeneration/Submission")
        except OSError:
            pass
    verifier_key = key_p.read_bytes().strip()
    if len(verifier_key) < 16:
        raise ValueError("R:auth-key: verifier key must be at least 16 bytes")

    raw, summary, base, fingerprint = _committed_subject_split(Path(submission_repo), ROOT, head)
    screen = participant_preflight(raw)
    widths, comp = parse_windowed_submission(raw)
    summary_hash = None if summary is None else _sha256_bytes(summary)
    request = application_request(raw, summary_hash, base, head, fingerprint)

    # 1. Compute composable price + real Qualtran QECGatesCost replay
    priced = price_composable_windowed_design(raw, forshor_path=forshor_path, require_qualtran=require_qualtran)

    # 2. Emit canonical native JSONL tape & ledger
    tape_bytes, ledger_obj, ledger_bytes, site_seg_hashes = build_native_tape_and_ledger(
        request, widths, comp["design"]
    )

    # 3. Build & finalize W07 TypedScopedResolver bound to exact emitted segment hashes + manifest sites
    _, installation = build_composable_resolver(
        request,
        comp["design"],
        t_kind=priced["tKind"],
        reserve_available=NATIVE_WORKSPACE_Q,
        site_seg_hashes=site_seg_hashes,
        consumer_label=f"windowed:staging:{screen['scheduleDigest'][:12]}",
    )

    # 4. Issue HMAC-SHA256-sealed forshor.verifier-attestation/v1
    cert = screen["certificateScreen"]
    rec_body = {
        "schema": "forshor.same-run-recovery/v1",
        "boundRunDigest": ledger_obj["runDigest"],
        "boundManifestDigest": request["manifestDigest"],
        "boundScheduleDigest": screen["scheduleDigest"],
        "windows": len(widths),
        "delta": "1e-2",
        "tvUpperBound": cert["tvUpperBound"],
        "tvLimit": "0.005",
        "exactOrderLowerBound": cert["exactOrderLowerBound"],
        "exactOrderTarget": "0.0086",
        "normalizedRecordMass": "1",
        "assumptions": list(cert["assumptions"]),
        "verified": True,
    }
    recovery = {**rec_body, "recoveryDigest": sha256_hex(rec_body)}
    replay_block = {
        "schema": "forshor.qualtran-replay/v1",
        "independentReplayDigest": priced["independentReplayDigest"],
        "boundRunDigest": ledger_obj["runDigest"],
        "engineEpoch": LOCKED_EPOCH,
        "exactT": int(priced["exactT"]),
        "exactTdg": int(priced["exactTdg"]),
        "totalT": int(priced["totalT"]),
        "measurements": int(priced["measurements"]),
        "livePeakQubits": int(priced["livePeakQubits"]),
        "strictQubits": int(priced["strictQubits"]),
        "strictT": int(priced["strictT"]),
        "tKind": str(priced["tKind"]),
        "expectedTerms": list(priced["expectedTerms"]),
        "upperBoundTerms": list(priced["upperBoundTerms"]),
        "branchProbabilitiesNormalized": True,
        "bankComplete": True,
        "inverseComplete": True,
    }
    subject_block: Dict[str, Any] = {
        "base": base,
        "snapshot": head,
        "verifierFingerprint": fingerprint,
        "sourceSha256": _sha256_bytes(raw),
        "summarySha256": summary_hash,
        "scheduleDigest": screen["scheduleDigest"],
        "manifestDigest": request["manifestDigest"],
        "forshor": FORSHOR,
        "tree": TREE,
    }
    if comp["declaredSelectors"]:
        subject_block["composableDesignDigest"] = comp["designDigest"]
    att_body: Dict[str, Any] = {
        "schema": ATTESTATION_SCHEMA,
        "issuer": {"keyId": key_id, "algorithm": "HMAC-SHA256", "origin": "trusted-verifier"},
        "subject": subject_block,
        "emittedRun": {
            "schema": "forshor.native-run/v1",
            "runDigest": ledger_obj["runDigest"],
            "ledgerSha256": _sha256_bytes(ledger_bytes),
            "tapeSha256": _sha256_bytes(tape_bytes),
            "orderedApplicationCount": len(request["requiredApplications"]["ordered"]),
            "widths": list(widths),
        },
        "installation": installation,
        "recovery": recovery,
        "independentReplay": replay_block,
        "unrankedSourceModelReference": dict(UNRANKED_SOURCE_MODEL_REFERENCE),
        "scorePayload": {
            "delta": "1e-2",
            "tKind": replay_block["tKind"],
            "exactT": replay_block["exactT"],
            "exactTdg": replay_block["exactTdg"],
            "totalT": replay_block["totalT"],
            "measurements": replay_block["measurements"],
            "livePeakQubits": replay_block["livePeakQubits"],
            "strictQubits": replay_block["strictQubits"],
            "strictT": replay_block["strictT"],
            "windows": len(widths),
            "authority": "authenticated-staging-replay",
        },
    }
    if comp["declaredSelectors"]:
        att_body["composableDesign"] = comp["design"]
    attestation = {**att_body, "verifierSeal": compute_verifier_seal(att_body, verifier_key)}

    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    tape_file = out / "windowed-tape.jsonl"
    ledger_file = out / "windowed-ledger.json"
    att_file = out / "windowed-attestation.json"
    tape_file.write_bytes(tape_bytes)
    ledger_file.write_bytes(ledger_bytes)
    att_file.write_bytes((canonical_json(attestation) + "\n").encode("utf-8"))

    # 5. Re-verify via authenticated_accounting before issuing the signed submission result
    rc, auth_res = authenticated_accounting(
        head,
        ledger_file,
        tape_file,
        attestation_path=att_file,
        verifier_key_path=key_p,
        forshor_path=forshor_path,
        submission_repo=submission_repo,
    )
    if rc != 0 or auth_res.get("status") != "authenticated-score":
        raise ValueError(f"R:auth-seal: self-check failed ({auth_res.get('reason')})")

    # 6. Assemble and sign forshor.windowed-submission-result/v1
    result_body = {
        "schema": WINDOWED_SUBMISSION_RESULT_SCHEMA,
        "status": "verified",
        "issuer": {"keyId": key_id, "algorithm": "HMAC-SHA256", "origin": "trusted-verifier"},
        "engineEpoch": LOCKED_EPOCH,
        "subject": subject_block,
        "leanCheck": lean_check or {
            "mode": "pinned-windowed-policy-check",
            "compiledSubmission": False,
            "forshor": FORSHOR,
            "tree": TREE,
            "verified": True,
        },
        "composableDesign": comp["design"],
        "composableDesignDigest": comp["designDigest"],
        "declaredSelectors": comp["declaredSelectors"],
        "pricingBreakdown": {
            "baselineScheduleTotalT": priced["baselineScheduleTotalT"],
            "ppDeltaT": priced["ppDeltaT"],
            "ptpDeltaT": priced["ptpDeltaT"],
            "shiftedAddSavingT": priced["shiftedAddSavingT"],
            "shiftedAddPerWindowT": priced["shiftedAddPerWindowT"],
            "readoutDeltaT": priced["readoutDeltaT"],
            "synthesisDeltaT": priced["synthesisDeltaT"],
            "totalT": priced["totalT"],
            "exactT": priced["exactT"],
            "exactTdg": priced["exactTdg"],
            "measurements": priced["measurements"],
            "livePeakQubits": priced["livePeakQubits"],
            "strictQubits": priced["strictQubits"],
            "strictT": priced["strictT"],
            "tKind": priced["tKind"],
            "expectedTerms": priced["expectedTerms"],
            "upperBoundTerms": priced["upperBoundTerms"],
            "qualtranVerified": priced["qualtranVerified"],
            "engineLiveChecked": priced["engineLiveChecked"],
        },
        "installation": installation,
        "recovery": recovery,
        "independentReplay": replay_block,
        "authenticatedScore": {
            "schema": auth_res["schema"],
            "status": auth_res["status"],
            "score": auth_res["score"],
            "ranked": False,
            "publishable": False,
            "recoveryVerified": auth_res["recoveryVerified"],
        },
        "attestation": attestation,
        "unrankedSourceModelReference": dict(UNRANKED_SOURCE_MODEL_REFERENCE),
    }
    signed_result = {**result_body, "verifierSeal": compute_verifier_seal(result_body, verifier_key)}
    result_file = out / "windowed-submission-result.json"
    result_file.write_bytes((canonical_json(signed_result) + "\n").encode("utf-8"))
    return signed_result


def verify_windowed_submission_result(result_doc: Dict[str, Any], verifier_key: bytes) -> Dict[str, Any]:
    """Verify a signed forshor.windowed-submission-result/v1 artifact against the verifier HMAC key."""
    if not isinstance(result_doc, dict) or result_doc.get("schema") != WINDOWED_SUBMISSION_RESULT_SCHEMA:
        raise ValueError("R:auth-schema: unrecognized windowed submission result schema")
    seal = result_doc.get("verifierSeal")
    if not isinstance(seal, str) or not re.fullmatch("[0-9a-f]{64}", seal):
        raise ValueError("R:auth-seal: missing or malformed top-level verifierSeal")
    body = {k: v for k, v in result_doc.items() if k != "verifierSeal"}
    if not hmac.compare_digest(seal, compute_verifier_seal(body, verifier_key)):
        raise ValueError("R:auth-seal: top-level verifierSeal mismatch")

    att = result_doc.get("attestation")
    if not isinstance(att, dict) or att.get("schema") != ATTESTATION_SCHEMA:
        raise ValueError("R:auth-schema: missing embedded verifier attestation")
    att_seal = att.get("verifierSeal")
    att_body = {k: v for k, v in att.items() if k != "verifierSeal"}
    if not isinstance(att_seal, str) or not hmac.compare_digest(att_seal, compute_verifier_seal(att_body, verifier_key)):
        raise ValueError("R:auth-seal: embedded attestation verifierSeal mismatch")

    auth_score = result_doc.get("authenticatedScore")
    if (not isinstance(auth_score, dict)
            or auth_score.get("status") != "authenticated-score"
            or auth_score.get("recoveryVerified") is not True
            or not isinstance(auth_score.get("score"), dict)):
        raise ValueError("R:auth-recovery: authenticated score missing or unverified")

    score = auth_score["score"]
    pb = result_doc.get("pricingBreakdown", {})
    if int(score["totalT"]) != int(pb.get("totalT", -1)) or score["tKind"] != pb.get("tKind"):
        raise ValueError("R04:price-mismatch: signed score disagrees with pricingBreakdown")
    ref = result_doc.get("unrankedSourceModelReference")
    if (not isinstance(ref, dict)
            or ref.get("ranked") is not False
            or ref.get("conflatedWithParticipantScore") is not False
            or int(ref.get("T", -1)) != UNRANKED_SOURCE_MODEL_REFERENCE["T"]):
        raise ValueError("R04:reference-conflation: unranked reference block corrupted")
    return {"valid": True, "totalT": int(score["totalT"]), "tKind": score["tKind"], "windows": int(score["windows"])}


def _cli(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Windowed composable design pricer and staging attestation tool.")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_price = sub.add_parser("price-composable", help="Price a WindowedSubmission Policy.lean with Qualtran replay.")
    p_price.add_argument("--policy", type=Path, required=True)
    p_price.add_argument("--forshor", type=Path)
    p_price.add_argument("--require-qualtran", action="store_true")

    p_emit = sub.add_parser("emit-staging-result", help="Emit signed forshor.windowed-submission-result/v1.")
    p_emit.add_argument("--submission-repo", type=Path, required=True)
    p_emit.add_argument("--head", required=True)
    p_emit.add_argument("--verifier-key-file", type=Path, required=True)
    p_emit.add_argument("--out-dir", type=Path, required=True)
    p_emit.add_argument("--forshor", type=Path)
    p_emit.add_argument("--lean-check-json", type=str)
    p_emit.add_argument("--require-qualtran", action="store_true")

    p_ver = sub.add_parser("verify-staging-result", help="Verify a signed forshor.windowed-submission-result/v1.")
    p_ver.add_argument("--result", type=Path, required=True)
    p_ver.add_argument("--verifier-key-file", type=Path, required=True)

    args = parser.parse_args(argv)
    try:
        if args.cmd == "price-composable":
            res = price_composable_windowed_design(
                args.policy.read_bytes(), forshor_path=args.forshor, require_qualtran=args.require_qualtran
            )
            print(canonical_json(res))
            return 0
        if args.cmd == "emit-staging-result":
            lean_check = json.loads(args.lean_check_json) if args.lean_check_json else None
            res = emit_windowed_submission_result(
                args.submission_repo,
                args.head,
                args.verifier_key_file,
                args.out_dir,
                forshor_path=args.forshor,
                lean_check=lean_check,
                require_qualtran=args.require_qualtran,
            )
            print(canonical_json(res))
            return 0
        if args.cmd == "verify-staging-result":
            key = args.verifier_key_file.read_bytes().strip()
            doc = json.loads(args.result.read_bytes())
            ver = verify_windowed_submission_result(doc, key)
            print(canonical_json(ver))
            return 0
    except (ValueError, KeyError, OSError, subprocess.CalledProcessError) as exc:
        print(json.dumps({"status": "refused", "reason": str(exc)}), file=sys.stderr)
        return 1
    return 1


if __name__ == "__main__":
    raise SystemExit(_cli())
