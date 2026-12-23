# Verification Boundary in `ForShor-Rust`

ForShor optimizes quantum circuits for order finding in $(\mathbb{Z}/N\mathbb{Z})^\times$, the multiplicative group of integers modulo N. Each board minimizes **Q × T** at $n = 2048$ and $\delta = 0.01$ for order finding, `PhaseProduct`, or `PhaseTripleProduct`.

The primary verifier and pricer is **`https://github.com/zapatacomputing/ForShor-Rust`**. `forshor-rust.pin.json` pins its release binary by SHA-256. The binary evaluates, seals, and cold-verifies `Submission/policy.json` in milliseconds with zero local Lean installation.

> For historical Epoch `ab1f8887b1b50e56` (`TableGeneration/Submission/Policy.lean`), read `[LEGACY EPOCH ab1f8887b1b50e56 ARCHIVE]` in `harness/LEAN_CHECKS.md`.

## 1. Four-Tier Verification Boundary

`ForShor-Rust` separates formal proofs from runtime pricing across four explicit tiers. The workspace contains **65 crates** (`55` product, kernel, and legacy-compat crates plus `10` S0 governance fixtures). The crate graph has `175` internal edges, `0` cycles, and `0` sibling-provider edges. Every crate enforces `#![forbid(unsafe_code)]`.

### Tier 1 — Verus Layer-1 Kernels (`16` Crates)

- Verus proves `16` Layer-1 Rust kernel crates with `--no-cheating`.
- The Verus suite passes `634` verification checks with `0` errors.
- The proof-mutation suite kills `147/147` injected mutants (`100.0%`).
- Layer-1 kernels cover dispatch, Toom-Cook checks, tariffs, borrow rules, method rules, and exact error-budget allocation.
- They also cover native guards, order finding, gadget DAGs, $\mathbb{F}_2$ traces, `CircuitIr` ops, and witnessed fast Toom-Cook C2.
- Layer-0 ingress (`forshor-schema`) and admissibility paths use integer and rational arithmetic only.

### Tier 2 — Charon and Aeneas Lean 4 Extraction (`6` Kernels)

- Charon and Aeneas extract `6` of the `16` Layer-1 crates into Lean 4 (`v4.36.0`).
- Lean 4 checks those `6` extracted modules with `0` `sorry` placeholders.
- Every Lean 4 proof uses standard axioms only (`propext`, `Classical.choice`, `Quot.sound`).
- Extracted kernels: `order_finding_s5` (`49` theorems), `gadget_dag_core`, `f2_phase_verus`, `rns_arith_s5_core`, `forshor-kernel-op-ir` (`40/40`), and `forshor-kernel-toomcook-fast` (`29/29`).
- `PROVENANCE.json` pins the SHA-256 digest of all `6` extracted kernel source files.

### Tier 3 — Non-Extracted Layer-2 and Layer-3 Lowering and Pricing

- Charon and Aeneas do not extract Layer-2 or Layer-3 lowering and pricing code to Lean 4.
- Non-extracted crates include `forshor_product` (beyond `fast_check.rs`), `native_synthesis`, `accounting.rs`, and `compose`.
- At runtime, `forshor-cost::circuit_ir` emits summary `CircuitIr` records (`forshor.circuit_ir/v1`) using all `11/11` `forshor-kernel-op-ir` functions.
- Qualtran `CompiledCircuitIrBloq` compiles each summary `CircuitIr` record and checks it against `QECGatesCost()`.
- Every cross-check agrees with `ΔQ = 0`, `ΔToffoli+And = 0`, `ΔRot = 0`, and `ΔT = 0` (`costCheck.claim = "verus-rust-and-qualtran"`).
- Archive replay matches `207/207` archived legacy submissions across `935/935` 4-$\delta$ panels with `0` rank swaps. Parity checks satisfy `ΔQ = 0` and `|ΔT|/T <= 3.57e-16`.

### Tier 4 — Planned Gate-Level Qualtran Decomposition

- Runtime Qualtran cross-checks verify summary `CircuitIr` records against emitted bill totals.
- Planned follow-up work adds fine-grained subroutine and gate-level `CircuitIr` decomposition in Qualtran.
- That decomposition checks gate counts directly without trusting Layer-2 or Layer-3 bill counters.

### Ingress and Receipt Guards

- **Layer-0 ingress (`forshor-schema`):** The parser rejects non-UTF-8 files, inputs over `2 MiB`, unknown keys, and duplicate keys. It also rejects admissibility floats and `$serde_json::private::` tokens (`E:parse-unknown-field`, `E:parse-duplicate-key`, `E:parse-oversized`, `E:parse-private-token`).
- **Hash-sealed receipts:** `forshor --seal` binds canonical input, edition digest, and cold output into an `FS5` receipt. `forshor --verify` disables cache, rejects symlinks, and fails closed on mismatch (`E:receipt-mismatch`).

## 2. Binary Integrity (`forshor-rust.pin.json`)

`starter.py` resolves the `forshor` binary in this order:

1. `--binary PATH` or environment variable `FORSHOR_RUST_BIN`.
2. Cached release binary under `.cache/forshor-rust/<release>/<target>/forshor`.
3. Auto-download from `release_base_url` in `forshor-rust.pin.json`.

Before running a binary, `starter.py` checks its SHA-256 against `--binary-sha256`, `FORSHOR_RUST_SHA256`, or `forshor-rust.pin.json`. Auto-download fails closed unless `tarball_sha256` and `binary_sha256` are 64-character lowercase hex digests that match the files.

## 3. Running Local Verification and Cold Replay

```bash
# 1. Validate and canonicalize Submission/policy.json fail-closed (Python stdlib only)
python starter.py emit templates/pp_submission.json --out Submission/policy.json

# 2. Evaluate and price with the SHA-256-verified ForShor-Rust binary
python starter.py price Submission/policy.json --binary /path/to/forshor

# 3. Verify, seal an FS5 receipt, and cold-verify it
python starter.py verify Submission/policy.json --binary /path/to/forshor --seal receipt.fs5

# 4. Re-verify a saved receipt offline
python starter.py verify Submission/policy.json --binary /path/to/forshor --receipt receipt.fs5
```

Direct binary commands match what `starter.py verify` runs:

```bash
forshor --clean < Submission/policy.json
forshor --seal < Submission/policy.json > receipt.fs5
forshor --verify receipt.fs5 < Submission/policy.json   # prints MATCH or {"verified":true,...}
```

For hosted `full` submissions, replace `"experiment": true` with `"phaseProductEntry": "<40-lowercase-hex-id>"`. Pass `--hosted` to `starter.py emit` and `starter.py verify` to reject any remaining `"experiment": true` key.

## 4. Honest `S0`–`S5` Assurance Ladder and Cost Basis

`ForShor-Rust` separates structural proofs from rotation-synthesis cost models. It refuses cross-scope assurance promotion with `E:assurance-promotion`.

- **`EXACT` / `CONVENTION`:** Exact integer gate counts and live-qubit scheduling. Gidney adders cost `4(w - 1)` T; Toffoli, And, and CSwap cost `4` T.
- **`BOUND`:** Certified upper-95% direct Clifford+T word counts from pinned tables.
- **`FIT`:** Ross–Selinger mean law `3.075 * log2(1/ε) + 0.86` T at `ε = 0.5 δ / R`. Never use a flat `11` T placeholder.
- **`MODEL` / `EMPIRICAL`:** KLMPP expected-T synthesis channels (`fallback`, `mixed_fallback`), capped at assurance grade `S2`.
- **Zero-Lean Sandbox:** `ForShor-Rust` runs with zero Lean binaries, zero shell calls, and zero network access across all supported boards.
