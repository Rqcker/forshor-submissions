# forshor-submissions

This repository checks, prices, and publishes submissions for the ForShor quantum circuit optimization challenge. A participant submits a complete **policy**: tables, width thresholds, and optional circuit-design overlays that split large multiplications recursively. Native submissions use strict JSON in **`Submission/policy.json`**, and **`https://github.com/zapatacomputing/ForShor-Rust`** evaluates and prices them in milliseconds. The harness also keeps `--legacy-compat` transition support for `TableGeneration/Submission/Policy.lean`. Challenge page and leaderboards: **https://forshor.ai**.

There are two product families across three boards: **PhaseProduct** (scored on one 2,048-bit phase product, or on full order finding in $(\mathbb{Z}/N\mathbb{Z})^\times$) and **PhaseTripleProduct**. Each board minimizes **Q × T** at $n = 2048$ and $\delta = 0.01$.

**`ForShor-Rust` verification boundary.** Verus proves `16` Layer-1 crates (`634` checks, `147/147` mutants) with `--no-cheating`. Charon and Aeneas extract `6` Layer-1 crates to Lean 4 (`v4.36.0`, `0` `sorry`, standard axioms only). Charon and Aeneas do not extract Layer-2 or Layer-3 lowering and pricing to Lean 4. Qualtran `CompiledCircuitIrBloq` checks runtime summary `CircuitIr` records at `Δ = 0`. Archive replay matches `207/207` archived legacy submissions across `935/935` 4-$\delta$ panels with `0` rank swaps. Planned follow-up work adds fine-grained subroutine and gate-level `CircuitIr` decomposition in Qualtran without trusting bill counters. Full details: [VERIFICATION.md](evaluation/starter/pack/harness/VERIFICATION.md).

## Submit with the CLI

With [GitHub CLI](https://cli.github.com/), Git, and Python 3.12 or newer installed:

```sh
git clone https://github.com/zapatacomputing/forshor-submissions.git
cd forshor-submissions

# Your primary submission is one strict JSON file (Submission/policy.json),
# validated and priced locally by the starter pack + zapatacomputing/ForShor-Rust.
# For --legacy-compat Lean replay (TableGeneration/Submission/Policy.lean), run:
# ./forshor setup
./forshor check
./forshor submit
```

Native `Submission/policy.json` submissions require zero Lean installation and check in milliseconds through the SHA-256-pinned `ForShor-Rust` binary (`evaluation/rust_v2/forshor-rust.pin.json`). `./forshor setup` is only needed when replaying legacy Lean builds locally (`--legacy-compat`, which can take from a few minutes to more than an hour on a cold first `check`). `check` runs local verification over your current edits. `submit` checks freshness, creates or updates a PR, and follows that exact submission through hosted verification, resource estimation, and publication. Refresh the website after publication; acceptance does not guarantee a new winner.

No website account or API key is needed to submit. `submit` creates or reuses your GitHub fork and opens a PR from there; you do not need Write access to this repository. The CLI handles GitHub sign-in when needed. See [CLI behavior and recovery](docs/CLI.md) or `./forshor --help`.

## What you submit

On the **primary native path**, a pull request to **main** changes only **`Submission/policy.json`** and, optionally, a plain LaTeX summary in **`Submission/summary.tex`** (a summary alone is not a submission, and the file is never compiled). The [starter pack](evaluation/starter/pack/README.md) validates, canonicalizes, prices, and cold-verifies `Submission/policy.json` against `zapatacomputing/ForShor-Rust`.

During the **`--legacy-compat` transition window**, a pull request may alternatively change only `TableGeneration/Submission/Policy.lean` and optional `TableGeneration/Submission/summary.tex`, declaring `namespace PolicySubmission` for PhaseProduct or `namespace PTPPolicySubmission` for PhaseTripleProduct (never mix both formats in one PR). Source is filtered before compilation or lexical translation: no build-time commands, metaprogramming, new axioms, native proof shortcuts, compiler overrides or extra imports. The full rules are in [docs/POLICY_CI.md](docs/POLICY_CI.md).

## How a submission is checked and published

1. **Policy submission** runs the trusted base verifier (`scripts/rust_verifier.py` / `evaluation/rust_v2/` for `Submission/policy.json` and `--legacy-compat` lexical translation via the SHA-256-pinned `zapatacomputing/ForShor-Rust` binary, or the pinned Lean verifier on historical replay). It checks exact widths, seals an `FS5` receipt, and saves `verification.json`. It has no publication credentials.
2. **Publish Verified Results** runs trusted main code after verification. It resolves the PR and files through GitHub, binds evidence to the exact source and author, then calls the policy intake's publish-from-verification path.
3. The intake revalidates the evidence and archives the policy under `submission-results/results/policy-submissions/<head>`. It checks resource parity via Qualtran `CompiledCircuitIrBloq` summary `CircuitIr` checks. Historical Epoch `ab1f8887b1b50e56` replays use frozen Qualtran **0.8.0.dev0** in `evaluation/engine/`.
4. The v2 publisher writes immutable result snapshots and a ledger, then atomically advances the dashboard pointer.
5. The website reads those shared JSON results; publishing data does not redeploy it. The same PR receives **Estimate resources with Qualtran and publish results** and closes without merging only after successful publication.

A check that does not pass is a rejection (change the policy), a limit (memory or time), a tool stop or a deterministic stop; the last three are not a verdict on your policy, and the PR comment and the CLI say what to do for each (see [docs/CLI.md](docs/CLI.md)).

Trusted main warms separate Lean and Python caches; PR jobs only restore them. Policies are checked against the active model, the **epoch**: a change under `evaluation/engine/` starts a
new epoch, which is a planned migration, not a routine edit (see [AGENTS.md](AGENTS.md)).

## Reference

**Ancilla-free challenge candidates:** [PhaseProduct](docs/references/ancilla-free-phase-product.lean) and [PhaseTripleProduct](docs/references/ancilla-free-phase-triple-product.lean). Each is a complete candidate `Policy.lean` with the overflow mode selected. Omission keeps the original lowering. Admission stays tied to the deployed verifier revision; a pending response is not a score.

**Ancilla-free PhaseProduct with semiclassical readout:** in the [starter pack](evaluation/starter/pack/README.md), run `python starter.py price templates/pp_policy.json --ancilla-free --semiclassical`. For order finding, use the *same* policy as the matching published ancilla-free PhaseProduct row and pass its full ID to `template` with `--phase-product-entry`. If there is no matching row, first generate the PhaseProduct parent with `--ancilla-free` alone. This uses the standard measured order-finding route. Window schedules remain [offline only](docs/CLI.md#windowed-order-finding-proposals).

**Windowed order-finding:** [fixed reference data](docs/references/windowed-reference.json) and [challenge specification](docs/references/windowed-challenge.md). Windowed order-finding submissions compete in the same unified order-finding leaderboard and same plots as standard order-finding submissions (never a separate board); hosted intake is governed by `scripts/ci/intake-state.json` (`windowingIntake`).

| | |
| --- | --- |
| [docs/CLI.md](docs/CLI.md) | the contributor CLI: commands, local checking, forks, publication and recovery, what each failed check means, state |
| [docs/POLICY_CI.md](docs/POLICY_CI.md) | the policy route's CI: environments and limits, source restrictions, trusted publication, the optional summary |
| [docs/OPERATIONS.md](docs/OPERATIONS.md) | queues, the job deadline, stops and re-runs, receipts and how to recover a failed publication |
| [docs/CHECKER.md](docs/CHECKER.md) | how the policy check works and how to run it by hand |
| [docs/TREE_SUBMISSIONS.md](docs/TREE_SUBMISSIONS.md) | tree submissions (a band chosen per call): the checks, the price, and how they are published and ranked |
| [PROVENANCE.md](PROVENANCE.md) | the base this repository started from and where the pins that decide a result live |
| [BENCHMARK.md](BENCHMARK.md), `leaderboard/` | the scoring configuration read by the pricing engine |
| [evaluation/INTAKE_FOR_CI.md](evaluation/INTAKE_FOR_CI.md) | the intake and publish commands |

## Layout

```
forshor                  the contributor CLI (Python 3.12, no dependencies)
Submission/              primary native submission path: Submission/policy.json and optional Submission/summary.tex
TableGeneration/         frozen Epoch ab1f8887b1b50e56 Lean tree; Submission/Policy.lean is the --legacy-compat transition path
scripts/                 the verifiers (`rust_verifier.py`, `policy_verifier.py`), checkers and harness; ci/ holds trusted CI tools
evaluation/              rust_v2/ (ForShor-Rust intake, parity, Qualtran cross-check & export), intake_v2.py and publish_v2.py,
                         export_v2/ (evidence and frozen epoch), engine/ (frozen pricing engine), starter/ (participant starter pack),
                         harness/, policy-trees.json, tree_route/ (tree submissions)
leaderboard/, policies/  the scoring configuration, and policy fixtures (negative controls included)
docs/                    the documents above
.github/workflows/       the hosted verification, publication and cache jobs
```

The table-generator format is not part of the challenge. Its code, accepted catalog and archive are still here as records. License: Apache 2.0 (see `LICENSE`).
