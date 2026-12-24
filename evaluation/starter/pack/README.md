# ForShor Challenge starter pack

ForShor is a **quantum circuit optimization** challenge. Optimize the circuit for order finding in the multiplicative group of integers modulo N, $(\mathbb{Z}/N\mathbb{Z})^\times$. Its elements are the residues coprime to N. The order of an element a is the smallest positive r for which $a^r \equiv 1 \pmod N$.

Your deliverable is a strict JSON circuit specification in **`Submission/policy.json`** (plus an optional human-readable LaTeX summary in `Submission/summary.tex`). For the main leaderboard, minimize **Q × T for one order-finding run** at a 2,048-bit modulus and $\delta = 0.01$. Q is peak live logical qubits; T is the single-run T-gate count (expected T for methods priced in expectation). Keep the circuit correct and stay within the error budget.

Verification, receipt sealing, and pricing run natively in milliseconds through the SHA-256-verified **`https://github.com/zapatacomputing/ForShor-Rust`** binary pinned in `forshor-rust.pin.json` — **zero Lean installation and zero third-party Python packages are required on the primary path**.

**First experiment:** Canonicalize and price `templates/pp_submission.json`, change one width threshold in a copy, and re-run `starter.py price` and `starter.py verify`. Compare both the **PhaseProduct** and **full order finding** rows. A smaller T count can cost more qubits, and a cheaper standalone PhaseProduct may not make the full circuit cheaper.

## Suggested First Prompt

Copy the prompt for your target board into your coding agent inside this starter-pack folder (point it to `SKILL.md` if the skill is not yet installed):

**Order Finding (`full`):**
```text
Use the ForShor skill (SKILL.md) for quantum circuit optimization. At n = 2048 and δ = 0.01, minimize Q × T for one full run of the order-finding circuit in the multiplicative group of integers modulo N (use the full order-finding row, not the standalone PhaseProduct row).
Start by pricing a baseline from templates/pp_submission.json or templates/full_design_submission.json with starter.py emit and starter.py price. Iterate on tables, width thresholds, or circuit-design options in Submission/policy.json, re-pricing and running starter.py verify after each change.
Keep the circuit correct within the error budget. Compare peak logical qubits (Q), T-gates (T), and Q × T against the baseline, show me the best specification and tradeoff, and do not submit yet.
```

**PhaseProduct (`pp`):**
```text
Use the ForShor skill (SKILL.md) for quantum circuit optimization. At n = 2048 and δ = 0.01, minimize Q × T for one standalone PhaseProduct circuit on two registers.
Start by pricing templates/pp_submission.json with starter.py emit and starter.py price --no-full. Try alternative tables, width thresholds, or recursion trees in Submission/policy.json, re-pricing and running starter.py verify after each change.
Keep the circuit correct. Compare peak logical qubits (Q), T-gates (T), and Q × T against the baseline, show me the best specification and tradeoff, and do not submit yet.
```

**PhaseTripleProduct (`ptp`):**
```text
Use the ForShor skill (SKILL.md) for quantum circuit optimization. At n = 2048 and δ = 0.01, minimize Q × T for one standalone PhaseTripleProduct circuit on three registers.
Start by pricing templates/ptp_submission.json with starter.py emit and starter.py price --no-full. Try alternative tables and width thresholds in Submission/policy.json, re-pricing and running starter.py verify after each change.
Keep the circuit correct. Compare peak logical qubits (Q), T-gates (T), and Q × T against the baseline, show me the best specification and tradeoff, and do not submit yet.
```

The challenge runs from November 17 to 11:59 PM Eastern on December 31, 2026 (the challenge page has the live dates). `AGENT_RULES.md` lists every rule and limit of the submission harness for an AI agent preparing a submission.

A policy specifies the product circuit using Toom-Cook tables, width thresholds, and optionally a recursion tree. A bare table is not a submission. The two standalone boards score individual product circuits (`PhaseProduct` and `PhaseTripleProduct`). Each board ranks by **Q × T**, lower is better (`SUBMISSION_FORMAT.md` section 3).

| Board | What you submit (`Submission/policy.json`) | How it is priced | What `ForShor-Rust` checks |
|---|---|---|---|
| PhaseProduct (PP), Q × T of one phase product at $n = 2048$ | `board: "pp"`, `mode: "PhaseProduct"`, `1..4,096` bands (`2 <= k <= 64`, optional `inv_cert`), optional `tree`/`forest`, `exact_widths` (`true` or `false`), optional `pp_modmul_score`, `submitted` | Exact or scanned ledger in `ForShor-Rust` across 4 $\delta$ presets; Qualtran `CompiledCircuitIrBloq` checks summary `CircuitIr` ($\Delta = 0$) | Table C1–C4 identities, optional S5 `inv_cert`, derived widths, strict threshold descent, and Layer-1 Verus/Aeneas invariants |
| PhaseTripleProduct (PTP), Q × T of one triple product at $n = 2048$ | `board: "ptp"`, `mode: "PhaseTripleProduct"`, `1..4,096` bands (`2 <= k <= 64`, `3k - 2` points, optional `inv_cert`), `exact_widths` (`true` or `false`), `submitted` (`uniform`, `rotations`) | Exact or scanned ledger with digital triple-product leaf across 4 $\delta$ presets; Qualtran checks summary `CircuitIr` ($\Delta = 0$) | Table contract, optional S5 `inv_cert`, derived widths, threshold rule, and Layer-1 Verus/Aeneas invariants |
| Full order finding (`full`; `board: "compose"` designs are scored here), Q × T of one quantum circuit run at $n = 2048$ | `board: "full"` (naming a published `phaseProductEntry` + `submitted` overlays) or `board: "compose"` (`contract_version: 1`, `modules`, `use`, `multiplier`, `comparator`, `fourier`, `transforms`, `leaf`, `mlowgate`, `iqft`) | Complete 4,095-round circuit across `1.669T+` combinations (`scratch_negation`, `step1`/`2`/`4`/`5` kicks, $4^7$ HRS cuts, `quotient_stream`/`split_step_compare`, `hwp`/`load_free_leaf_p`/`adaptive_b3`) and 4 $\delta$ presets | Full-run schedule, causal readout, error-budget conservation ($\le \delta/2$), live-qubit peak, and Layer-1 Verus/Aeneas invariants |

**Verification & costing.** Verus proves `16` Layer-1 crates (`634` checks, `147/147` mutants). Charon and Aeneas extract `6` Layer-1 crates to Lean 4 (`v4.36.0`, `0` `sorry`, standard axioms only). Charon and Aeneas do not extract Layer-2 or Layer-3 lowering and pricing to Lean 4. Qualtran `CompiledCircuitIrBloq` checks runtime summary `CircuitIr` records at $\Delta = 0$. Planned follow-up work adds gate-level decomposition in Qualtran (`harness/VERIFICATION.md`). Rotations use Ross–Selinger $3.075 \log_2(1/\varepsilon) + 0.86$ T at $\varepsilon = 0.5\delta / R$, never a flat `11` T. Expected-T `MODEL` methods (`fallback`, `mixed_fallback`) cap at `S2`.

## Contents

| Path | What it is |
|---|---|
| `SUBMISSION_FORMAT.md` | Strict native `Submission/policy.json` schema for PP, PTP, Full, Tree, and Ancilla-Free submissions, plus the `--legacy-compat` Appendix. Read this first. |
| `SKILL.md` | The same workflow, written for AI agents (`forshor-challenge-submission`). |
| `AGENT_RULES.md` | Complete rulebook, limits, refusal codes, and pre-submission checklist for AI agents. |
| `starter.py` | `emit`, `price`, `verify`, `examples` (plus `--legacy-compat` helpers `template --legacy-lean`, `forshor-doc`, `lean-input`). |
| `forshor-rust.pin.json` | Pinned release URL and target SHA-256 checksums for `https://github.com/zapatacomputing/ForShor-Rust`. |
| `templates/` | Canonical native JSON templates (`pp_submission.json`, `ptp_submission.json`, `full_design_submission.json`, `tree_submission.json`, `ancilla_free_submission.json`, `compose_extended_submission.json`, `compose_on_entry_submission.json`) built from the Kahanamoku-Meyer and Yao (2024) tables and ForShor's reference tables, plus legacy `Policy.lean` and `tree.Policy.lean` templates for `--legacy-compat`. |
| `harness/VERIFICATION.md` | Four-tier `ForShor-Rust` verification boundary: `16` Verus crates, `6` Lean 4 kernels, non-extracted Layer-2/3 pricing with Qualtran summary `CircuitIr` checks ($\Delta = 0$), and planned gate-level decomposition. |
| `harness/LEAN_CHECKS.md` | `[LEGACY EPOCH ab1f8887b1b50e56 ARCHIVE]` guide for historical Lean 4 checks. |
| `examples/` | Native `examples_rust.json`, `summary.tex` template for optional `Submission/summary.tex`, and legacy reference fixtures. |
| `MANIFEST.json` | Every file in the built pack with its SHA-256 digest and build provenance. |

## 1. Quick Start (< 5 seconds)

The challenge page is a browser application whose live leaderboard data is public JSON (`/results/v2/dashboard.json`).

Requirements on the primary `ForShor-Rust` path: **Python 3.11 or newer** (standard library only — zero `pip install` packages required) and the SHA-256-verified `forshor` binary from `https://github.com/zapatacomputing/ForShor-Rust` (resolved from `forshor-rust.pin.json`, `--binary /path/to/forshor`, or `FORSHOR_RUST_BIN`).

```bash
# Check every shipped native example through the SHA-256-verified ForShor-Rust binary
python3 starter.py examples --check [--binary /path/to/forshor]
```

Every example prints `MATCHES` after running evaluation plus `forshor --seal` / `forshor --verify` cold replay.

## 2. Write and Canonicalize `Submission/policy.json`

Start from one of the six canonical templates under `templates/`:

- **PhaseProduct (`pp`):** `templates/pp_submission.json` (KMY 2024 `k = 3`, exact widths)
- **PhaseTripleProduct (`ptp`):** `templates/ptp_submission.json` (KMY 2024 `k = 4`, exact widths)
- **Full Order Finding with Design Overlays (`full`):** `templates/full_design_submission.json` (semiclassical readout + approximate data QFT `"25e-5"`, using `"experiment": true` locally; replace `"experiment": true` with `"phaseProductEntry": "<40-lowercase-hex-id>"` before submitting)
- **PhaseProduct Recursion Tree (`pp`):** `templates/tree_submission.json` (mixed Toom-3 / Karatsuba preorder tree)
- **Ancilla-Free PhaseProduct (`pp`):** `templates/ancilla_free_submission.json` (`"overflow": "shave"`, $Q = 4{,}096$)
- **Composable Extended Order Finding (`board: "compose"`, scored and published on the Order Finding `full` board):** `templates/compose_extended_submission.json` (`board: "compose"`, `scratch_negation: true`, `multiplier: "quotient_stream"`, semiclassical readout, `hwp` leaf, approximate `data` + catalytic `work` QFTs fitting all 4 $\delta$ presets)

Validate and canonicalize fail-closed (enforcing UTF-8, $\le 2\text{ MiB}$, zero unknown keys, zero duplicate keys at any depth, zero JSON floats, zero `$serde_json::private::` keys):

```bash
cp templates/pp_submission.json my_submission.json
# edit thresholds, tables, tree, or submitted design overlays
python3 starter.py emit my_submission.json --out Submission/policy.json
```

To convert a legacy site table JSON to native `Submission/policy.json` (matching `templates/pp_submission.json` or `templates/ptp_submission.json`):

```bash
python3 starter.py emit my_table_policy.json --from-table --board pp --out Submission/policy.json
```

Do not declare widths: the boards derive exact widths automatically. Error allowances and tolerances (`max_error`, `delta`) must always be canonical decimal strings (`"25e-5"`, `"1e-2"`), never JSON floats.

## 3. Price and Verify Locally (Milliseconds)

Once you have the `forshor` binary, pricing and cold-replay verification run completely offline in milliseconds:

```bash
# Price a PhaseProduct submission (prints PP row + full order-finding comparison)
python3 starter.py price Submission/policy.json [--binary /path/to/forshor] [--json price.json]

# Price a standalone board only (skip full-run comparison)
python3 starter.py price Submission/policy.json --no-full [--binary /path/to/forshor]

# Full verification + sealed FS5 receipt + cold replay check
python3 starter.py verify Submission/policy.json --seal receipt.fs5 [--binary /path/to/forshor]

# Strict hosted-readiness check (refuses local-only `"experiment": true`)
python3 starter.py verify Submission/policy.json --hosted [--binary /path/to/forshor]
```

For full order-finding submissions with design overlays (semiclassical readout, approximate or catalytic QFT families, catalytic phase-product steps, HRS streamed comparator, approximate-QFT driver, synthesis methods, or phase leaves), first publish the underlying PhaseProduct policy on the PP board, then set `"phaseProductEntry"` in `Submission/policy.json` to that entry's 40-lowercase-hex commit ID and omit `"experiment"`.

## 4. Submit

This starter pack validates, prices, and locally verifies submissions; **it does not submit pull requests**.

In a clone of `zapatacomputing/forshor-submissions`:

1. Place your canonical file at `Submission/policy.json` (and optionally a plain LaTeX note at `Submission/summary.tex`, $\le 100\text{ KiB}$, never compiled or executed). Change no other file; never edit frozen Epoch `ab1f8887b1b50e56` trees (`evaluation/engine/**`, `TableGeneration/**`, `leaderboard/**`).
2. Run `./forshor check` to run the trusted repository gate and `ForShor-Rust` verifier locally without using quota.
3. Ask for explicit human approval before running `./forshor submit`. That command pushes a branch to your fork and opens a public pull request against `zapatacomputing/forshor-submissions/main`. CI verifies with the SHA-256-pinned `ForShor-Rust` binary (< 5 s bootstrap, zero Lean). CI cross-checks summary `CircuitIr` via Qualtran `CompiledCircuitIrBloq` ($\Delta = 0$). It publishes to ForShor.ai and closes the PR without merging.

## Legacy Epoch `ab1f8887b1b50e56` Compatibility (`--legacy-compat`)

During the transition deprecation window, existing `TableGeneration/Submission/Policy.lean` files remain supported via `--legacy-compat` (pure-Python lexical translation to `ForShor-Rust` JSON with zero Lean invocation on PR runners) and `python3 starter.py template my_policy.json --legacy-lean --out Policy.lean`. If you rebuild the starter pack with `--legacy-engine`, `starter.py price --legacy-compat`, `starter.py forshor-doc`, and `starter.py examples --check --legacy-compat` reproduce historical Epoch `ab1f8887b1b50e56` Python/Qualtran pricing bit-for-bit. See `SUBMISSION_FORMAT.md` Appendix A and `harness/LEAN_CHECKS.md`.

## Licences

`ForShor-Rust` (`https://github.com/zapatacomputing/ForShor-Rust`), ForShor templates (`templates/LICENSE.forshor`), and the starter pack (`starter.py`, schemas, templates, and documentation) are provided under the Apache-2.0 licence.
