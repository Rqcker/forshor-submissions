---
name: forshor-challenge-submission
description: "Use for ForShor quantum circuit optimization: minimize Q × T for one order-finding run in the multiplicative group of integers modulo N, or for a standalone PhaseProduct or PhaseTripleProduct. Run the starter pack with zapatacomputing/ForShor-Rust to emit, price, verify, and submit Submission/policy.json."
---

# ForShor Challenge: Quantum Circuit Optimization

## 1. The Mathematics & Target

ForShor is a **quantum circuit optimization** challenge for order finding in the **multiplicative group of integers modulo N**, $(\mathbb{Z}/N\mathbb{Z})^\times$. Given a modulus $N$ of bit length $n = 2048$ and a residue $a$ coprime to $N$, order finding computes the smallest positive integer $r$ such that $a^r \equiv 1 \pmod N$. Modular multiplication inside the circuit decomposes recursively via Toom–Cook `PhaseProduct` (two-register) and `PhaseTripleProduct` (three-register) subroutines.

**Target:** At **$n = 2048$** and error budget **$\delta = 0.01$**, minimize **Q × T** (lower is better), where **Q** is peak live logical qubits and **T** is the single-run T-gate count (expected T for methods priced in expectation). Preserve arithmetic correctness and keep total approximation error within the $\delta / 2 = 5 \times 10^{-3}$ synthesis pool.

| Board | Objective (`n = 2048`, `δ = 0.01`) | What you submit (`Submission/policy.json`) |
|---|---|---|
| Full order finding (`full`; `board: "compose"` designs are scored here) | Single-run **Q × T** of the 4,095-round order-finding circuit | `board: "full"` (published `phaseProductEntry` + `submitted` overlays) or `board: "compose"` (`contract_version: 1`, `modules`, `use`, extended selectors) |
| PhaseProduct (`pp`) | **Q × T** of one 2,048-bit two-register phase product | `board: "pp"`, `mode: "PhaseProduct"`, `1..4,096` decreasing-threshold `bands` (`2 <= k <= 64`, optional `inv_cert`), optional `tree`, `exact_widths`, optional `pp_modmul_score` |
| PhaseTripleProduct (`ptp`) | **Q × T** of one 2,048-bit three-register triple product | `board: "ptp"`, `mode: "PhaseTripleProduct"`, `1..4,096` decreasing-threshold `bands` (`2 <= k <= 64`, `3k - 2` points, optional `inv_cert`), `exact_widths` |

**`phaseProductEntry` rule:** A PhaseProduct policy enters the `pp` board first (which also publishes its plain order-finding row). Every hosted `full` submission declaring an order-finding design (`submitted_readout: "semiclassical"`, `submitted_comparator: "HRS-PP-hybrid"`, `submitted_full_run`, `submitted_aqft_driver`, `multiplier`, `mlowgate`, `parity_iqft`, or `power_order: "descending"`) keeps a published `pp` entry's exact product specification and names it in `"phaseProductEntry": "<40-lowercase-hex-id>"` (any participant's entry, your own included). Use `"experiment": true` only for local exploration; remove it and set `"phaseProductEntry"` before submitting. A direct `board: "compose"` submission carries its own `modules` and `use` map without `"experiment": true`. Every module of a `compose` design runs the named entry's program (RULE-279). Each module may differ from the entry and from the other modules in its kernel (`sliced_add`, `scratch_negation`), its leaf options and its `tree`, and the design may declare its own `leaf`. The entry certifies the program, and these choices are part of the design.

## 2. Workflow: Baseline → Iterate → Verify → Submit

The SHA-256-pinned **`https://github.com/zapatacomputing/ForShor-Rust`** binary (`forshor-rust.pin.json`) verifies, seals, and prices submissions locally in milliseconds across `1.669T+` circuit combinations and all 4 $\delta$ presets (`1e-2`, `3e-4`, `1e-4`, `1e-6`). It needs Python 3.11+ standard library only, zero Lean installation, and zero `pip install` packages (never `pip install qualtran`).

1. **Check the pack and price a baseline:**

   ```bash
   python3 starter.py examples --check [--binary /path/to/forshor]
   cp templates/pp_submission.json my_submission.json
   # Other starting templates:
   #   templates/ptp_submission.json              (PhaseTripleProduct, KMY k=4)
   #   templates/full_design_submission.json      (Full design: semiclassical + approx data QFT)
   #   templates/tree_submission.json             (Mixed Toom-3 / Karatsuba recursion tree)
   #   templates/ancilla_free_submission.json     (Ancilla-free PP, overflow: "shave", Q=4,096)
   #   templates/compose_extended_submission.json (Composable extended: reference multiplier + scratch_negation + HWP)
   python3 starter.py emit my_submission.json --out Submission/policy.json
   python3 starter.py price Submission/policy.json [--binary /path/to/forshor]
   ```

   Every shipped example must print `MATCHES`; stop and report any `DIFFERS FROM` or SHA-256 mismatch.

2. **Iterate one circuit choice at a time:**
   Explore Toom–Cook tables (`1..4,096` bands, native `2 <= k <= 64` across `bands` and `tree`, optional `inv_cert`), recursion trees (`request.tree` / `forest`), ancilla-free borrowing (`request.overflow: "shave"`), `scratch_negation` (including on `full`/`compose`), `sliced_add`, the adder circuit (`adder`: `"cuccaro"` default or `"gidney"`), `exact_widths: false` (standalone `pp`/`ptp`), `pp_modmul_score` (`pp`), or composable order-finding designs: semiclassical readout + `power_order`, direct `parity_iqft` / `iqft`, `multiplier` (`reference`, or `quotient_stream` priced by ForShor-Rust v1.0.2 and later), `HRS-PP-hybrid` with full $4^7$ 7-slot cuts and catalytic `step4`, `step1`/`2`/`4`/`5` `selective_kick` and `catalytic` steps, leaves (`uniform` on `pp`/`ptp`/`full`, `hwp` with coherent uncompute, `load_free_leaf_p` with `fresh_rng: true`, `cma`, `signed_product`, `rotations`), and `mlowgate` (`forshor.mlowgate/v1`). See `SUBMISSION_FORMAT.md` and `AGENT_RULES.md` for schemas, limits, and fail-closed conflict rules. Re-run `starter.py emit` and `starter.py price` (`--no-full` for standalone `pp`/`ptp`) after each edit and compare `Q`, `T`, and `Q × T` against the baseline. Write every error allowance and `delta` as a canonical decimal string (`"25e-5"`, `"1e-2"`), never a JSON float.

   To convert a legacy table JSON to native `Submission/policy.json` (matching `templates/pp_submission.json` or `templates/ptp_submission.json`):

   ```bash
   python3 starter.py emit my_table_policy.json --from-table --board pp --out Submission/policy.json
   ```

3. **Verify locally with SHA-256-sealed cold replay:**

   ```bash
   python3 starter.py verify Submission/policy.json --seal receipt.fs5 [--binary /path/to/forshor]
   python3 starter.py verify Submission/policy.json --hosted [--binary /path/to/forshor]
   ```

4. **Submit (explicit human approval required):**
   This pack validates, prices, and verifies locally; **it does not open pull requests**. In a clone of `zapatacomputing/forshor-submissions`:
   - Place your canonical file at `Submission/policy.json` (and optionally `Submission/summary.tex`). Touch no frozen paths (`evaluation/engine/**`, `TableGeneration/**`, `leaderboard/**`).
   - Run `./forshor check` locally (zero quota) and confirm `Local verification passed.`.
   - **Ask the participant for explicit approval before running `./forshor submit`**, which pushes a branch to their fork and opens a public pull request against `zapatacomputing/forshor-submissions/main`.
   - Report the four outcome classes accurately:
     - **Refusal** (**Rejected: proof check failed**, **Rejected: submission not accepted**, or `ForShor-Rust` `E:*` refusal): fix the named rule and re-verify before resubmitting.
     - **Limit stop** (**Stopped: memory limit reached.** or **Stopped: time limit reached.**): not a verdict on the policy; retry without rewriting.
     - **Tool stop** (**Verification could not complete (not a verdict on your policy)**): not a verdict; retry or report.
     - **Deterministic stop** (**Verification stopped (deterministic)**): do not retry unchanged; adjust per detail or report.
   - Wait for `Submission accepted and published` after `Verification passed`; the PR closes without merging. For `--legacy-compat` transition files (`TableGeneration/Submission/Policy.lean`), `python3 starter.py template my_policy.json --legacy-lean --out Policy.lean` generates the legacy Lean file.

### Windowed Order Finding and Composable Design

A windowed order-finding submission is declared in `TableGeneration/Submission/Policy.lean` inside `namespace WindowedSubmission ... end WindowedSubmission`:

- `def submittedWindows : List (Nat × Nat) := [...]` lists ordered `(repetitions, width)` runs covering all `4096` exponent bits with `9 ≤ width ≤ 27` and `152..158` total windows (`TV ≤ 0.005` and exact-order recovery lower bound `≥ 0.0086`, e.g. `25-first 157`: `[(1, 25), (15, 27), (141, 26)]`). Changing run order changes the schedule digest.
- Optional composable design selectors (omit any selector at its default so pure `submittedWindows`-only files stay minimal):
  - `def submittedPPProvider : String := "..."` — `"native-u2-2106x2049"` *(default)*, `"shaved-pp"`, or `"shaved-tree-pp"`. Must cover `U2: 2106 × 2049`; `2048`-only providers are rejected with `R:window-width`.
  - `def submittedPTPProvider : String := "..."` — `"native-u1u5-2049x2048x2106"` *(default)*, `"ptp21"`, or `"p01-roster"`. Must cover `U1: 2048 × 2048 × 2106` and `U5: 2049 × 2048 × 2106` (`+33` catalyst qubits).
  - `def submittedShiftedAdd : Bool := true` — optional shifted-add optimization at width `2106` *(default `false`)*.
  - `def submittedSynthesis : String := "..."` — `"ross_selinger"` *(default, `tKind: exact`)*, `"fallback"` *(`tKind: expected`, `+1` measured ancilla)*, or `"mixed_fallback"` *(`tKind: expected`, `+1` measured ancilla; assumes a fresh independent random draw per rotation)*.
  - `def submittedReadout : String := "..."` — `"semiclassical"` *(default)* or `"coherent"` *(`+4,069` logical qubits)*.
- Verified windowed order-finding submissions share the **same Order Finding leaderboard and Frontier plots** as standard ForShor order-finding runs (never a separate board). Never conflate the unranked `7,949,344,108` T-gate source-model reference (`references/windowed-reference.json`) with a participant Qualtran or `ForShor-Rust` score.
- In a `forshor-submissions` checkout with window support, inspect locally with `./forshor windowed-check --composable-price`, `./forshor check`, `./forshor submit --local`, `./forshor report --local --forshor PATH`, or open the JSON in the site's window schedule builder (`/#window-schedule`).

## Optional LaTeX Summary

Participants may add an optional human-readable note at `Submission/summary.tex` (or `TableGeneration/Submission/summary.tex` under `--legacy-compat`) explaining their construction, tradeoffs, and credits. Offer it to the participant; do not write one unless asked, and never put private reasoning or secrets in it.

- **Never executed:** **Nothing compiles, renders or runs it** — not `starter.py`, not the local checker, not CI, and not the archive. Start from `examples/summary.tex` (self-contained LaTeX, no `\input` or `\include`).
- **Rules:** regular file (no symlink), valid **UTF-8**, non-empty, at most **100 KiB (`102,400` bytes)**, no control characters except tab, LF, and CR. Submitting `summary.tex` without a policy is refused ("a submission needs a policy").

## Reporting & Trust

Report these facts clearly after each run:

- **Design & score:** Report `input_sha256`, board `Q`, `T`, `Q × T`, `T_kind`, `cost_basis`, and baseline delta. Label `cost_basis` as `EXACT`, `BOUND`, `FIT`, or expected `MODEL`. Note the fresh-draw assumption whenever `mixed_fallback` is active.
- **Local run scope:** Report the `ForShor-Rust` binary SHA-256, edition, and `FS5` cold-replay verdict (`MATCH` / `verified: true`). List checks that ran locally (`starter.py emit`, `price`, `verify`, `./forshor check`) and skipped checks (`./forshor submit`, hosted publication).
- **Four-tier boundary:** State the exact `ForShor-Rust` verification boundary (`harness/VERIFICATION.md`). Verus proves `16` Layer-1 crates (`634` checks, `147/147` mutants). Charon and Aeneas extract `6` Layer-1 crates to Lean 4 (`v4.36.0`, `0` `sorry`, standard axioms only). Charon and Aeneas do not extract Layer-2 or Layer-3 lowering and pricing to Lean 4. Qualtran `CompiledCircuitIrBloq` checks runtime summary `CircuitIr` records at `Δ = 0`. Archive replay matches `207/207` legacy submissions across `935/935` 4-$\delta$ panels with `0` rank swaps. Follow-up work plans gate-level Qualtran decomposition without trusting bill counters.
- **Ceilings & legacy wording:** Never price rotations at a flat `11` T. Never report a local score as a hosted rank. Never promote a score above its `S0`–`S5` ceiling (`MODEL` and `EMPIRICAL` cap at `S2`). Quote historical Epoch `ab1f8887b1b50e56` or `--legacy-compat` outputs verbatim from `harness/LEAN_CHECKS.md` (`AGENT_RULES.md` Table 13).

## Agent Skill Install & Provenance

```bash
mkdir -p ~/.claude/skills/forshor-challenge-submission
cp SKILL.md ~/.claude/skills/forshor-challenge-submission/SKILL.md
```

Credit every starting policy, leaderboard entry, or published table you reuse (such as the Kahanamoku-Meyer and Yao 2024 tables). Accepted submissions inherit the repository's Apache-2.0 licence.
