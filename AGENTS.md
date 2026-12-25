# Agent guidelines

This repository checks, prices and publishes submissions to the ForShor challenge. On the primary native path, a submission is one strict JSON circuit specification in **`Submission/policy.json`** verified and priced in milliseconds by **`zapatacomputing/ForShor-Rust`** (`evaluation/rust_v2/`, `scripts/rust_verifier.py`), with `--legacy-compat` transition support for `TableGeneration/Submission/Policy.lean`. This file is for agents (and people) changing the repository or preparing a submission. `README.md` is the overview.

## A submission

- **Primary native path (`zapatacomputing/ForShor-Rust`):** Only `Submission/policy.json` and the optional `Submission/summary.tex` (a plain LaTeX summary for people to read, never compiled) may change in a native submission PR. Do not modify any frozen Epoch `ab1f8887b1b50e56` file (`evaluation/engine/`, `TableGeneration/`, `leaderboard/`, `BENCHMARK.md`). The starter pack (`evaluation/starter/pack/starter.py`) validates, canonicalizes, prices, and cold-verifies `Submission/policy.json`; `./forshor check` verifies locally and `./forshor submit` opens the PR.
- **`--legacy-compat` transition path (`Policy.lean`):** During the transition window, a PR may alternatively change only `TableGeneration/Submission/Policy.lean` and the optional `TableGeneration/Submission/summary.tex` (never mix native `Submission/policy.json` and `Policy.lean` in the same PR). The Lean file declares `namespace PolicySubmission` (PhaseProduct, which enters the PhaseProduct board with its plain order-finding row; an order-finding submission declaring a design names a published PhaseProduct entry via `def phaseProductEntry : String := "<id>"`, R:pp-input-*) or `namespace PTPPolicySubmission` (PhaseTripleProduct), translated lexically to `ForShor-Rust` JSON with zero Lean invocation on PR runners.
- Validity is the bar: the contract checks and verification must pass. A policy does not have to beat anything to be accepted; the leaderboard ranks what is accepted.
- The table-generator format (`GeneratorPolicy`) is not part of the challenge. Its code, catalog and archive remain as records; do not extend them.

## What must never be executed or trusted

- Submitted code and every artifact a PR job produces are untrusted. The trusted verifier is the base branch's, never the PR's; source is filtered by `scripts/ci/policy_source.py`
  before any dependency setup or compilation (the rules are in `docs/POLICY_CI.md`).
- Publication runs trusted `main` code after verification, with the Google credentials. It resolves the PR and files through GitHub and binds evidence to the exact source and author.
  PR jobs restore caches; only trusted `main` writes them. Do not add `pull_request_target` or a step that runs PR code with credentials.

## Rules that keep the live challenge intact

These are properties of how results are identified. Break one and the next submission fails to publish, or builds cold.

1. **The epoch.** A model's id is `sha256(model)[:16]`, and the model contains `engineRevision`, the last commit that changed `evaluation/engine/`, and a fingerprint of the engine's data and
   pricing code. **Any commit that changes any file under `evaluation/engine/`, however small, starts a new epoch**, and the publisher refuses an epoch change. Do not edit that folder in
   a cleanup or a drive-by fix. Check before pushing, from `evaluation/` in the pinned engine environment:
   `python -c 'from export_v2 import epoch, canon; print(canon.epoch_of(epoch.model_of()))'`. While the current epoch is live this must print the same id as before your change.
   A deliberate epoch change is a planned migration with a pause on submissions, not a PR.
   The ForShor-Rust epoch is the same rule for `evaluation/rust_v2/forshor-rust.pin.json`: its model (`epoch_rust.forshor_rust_model`: release version, commit, edition,
   pinned binary, toolchains, S5 kernels) is the epoch, so a pin move to a release that prices any row differently is an epoch migration ([docs/OPERATIONS.md](docs/OPERATIONS.md)), and a
   release that re-prices every row identically goes under the pin's `verifier` with its parity report instead. Values only a published release can supply stay listed in the pin's
   `ownerPlaceholders` until it exists, and `scripts/ci/migrate_epoch.py` refuses to send a model while any is left.
2. **The Lean caches.** The Lean build-cache keys hash `TableGeneration/`, `lakefile.lean`, `lake-manifest.json`, `lean-toolchain` and `evaluation/policy-trees.json` (see
   `scripts/ci/policy_environment.py`). A change to any of them, even a comment, empties the cache and a cold build can take hours; run the cache-warming workflow and wait for it
   before accepting submissions. PR jobs (never the warm job) fall back to the newest older generation when their exact key is missing, discarding it if a dependency is at another revision; do not change the cache `path:` values (they are part of the cache version and a change empties both caches). A PR that touches `TableGeneration/Submission/**` also runs the submission verifier on that PR.
3. **The frozen records.** Do not edit `evaluation/export_v2/evidence-archive/` (its envelopes are hash-chained and carried by the live epoch's published data), the
   `submission-results` branch, `TableGeneration/Policies/Accepted`, `TableGeneration/BestKnown.lean`, or `leaderboard/` and `BENCHMARK.md` (apart from clarifying notes).
4. **What the evidence reads.** `PROVENANCE.md` must keep the line ``upstream `main` at `<commit>` ``: the evidence for every submission records that base commit and refuses a tree whose
   base is not the model's (`evaluation/export_v2/evidence.py`, guarded by `evaluation/export_v2/pytests/test_evidence.py`).
5. **The verification identity** (`scripts/ci/verification_identity.py`, `INPUTS`) fingerprints, as the git tree entries of these paths, everything that decides a verification: `TableGeneration/`, `TableGeneration.lean`, `lakefile.lean`,
   `lake-manifest.json`, `lean-toolchain`; the verifier and its checkers `scripts/verifier.py`, `scripts/policy_verifier.py`, `scripts/rust_verifier.py`, `scripts/trusted/`, `scripts/check_banded_policy.py`, `scripts/check_ptp_policy.py`, `scripts/exact_width.py`,
   `scripts/ptp_exact_width.py`, `scripts/memcap.py`, `scripts/tree_copy.py`, `scripts/PTPPolicyReport.lean`, `scripts/BandedPolicyReport.lean`, `scripts/policy_json_to_lean.py`, `scripts/ptp_policy_json_to_lean.py`;
   the scoring configuration `scripts/leaderboard.py`, `scripts/ci/export_benchmark_config.py`, `leaderboard/config.json`; the source gate `scripts/ci/policy_source.py`; and `evaluation/policy-trees.json`, `evaluation/intake_v2.py`,
   `evaluation/starter/pack/harness/policy_options.py`, `evaluation/harness/`, `evaluation/export_v2/` (every file in it, this folder's README and tests included), `evaluation/export_v2/data/synthesis`, `evaluation/engine/`, `evaluation/tree_route/` and `evaluation/rust_v2/`.
   Changing any of them is allowed but means an already verified head is re-verified instead of reusing its receipt, and a pull request opened before the change cannot have its verification re-run (a verification re-run is refused once an input changed on `main`
   since the pull request's base; the author opens a new submission pull request from the current `main`, because a new commit on the old pull request keeps its original base). A change shown not to alter any verdict the earlier inputs gave may carry the previous fingerprint
   (`CARRIED` in that file), so already verified heads keep their verification until the next change to an input. Workflows, the other `scripts/ci/` tools, the notifier, `forshor`, and the docs outside `evaluation/export_v2/` are not inputs. Say in the PR when it changes the identity.
   The identity changes whenever a tree gains a file in these paths, so keep this list and `INPUTS` equal: `scripts/ci/test_docs.py` reads both.

## Failed checks have four classes

A check that does not pass is a **rejection** (the submission is positively shown invalid), a **limit** (memory or time), a **tool stop** (a tool or the runner failed) or a **deterministic stop** (running it again gives the same stop). The participant sees
the same words for the same class on every route, in the PR comment, in `./forshor check` and in the run summary: **Rejected: proof check failed** or **Rejected: submission not accepted**; **Stopped: memory limit reached.** or **Stopped: time limit reached.**
with "This is not a verdict on your policy."; **Verification could not complete (not a verdict on your policy)**; **Verification stopped (deterministic)**. [docs/CLI.md](docs/CLI.md) says what to do for each. When you change a check:

- Only a positioned Lean error in the submitted file, or a rule the verifier owns failing on the submission's own content, is a rejection. An exception in this repository's code, a pin mismatch, an unrecognised Lean wording or a lost process is a stop, never a rejection.
- The verifier writes its own sentence at the start of a check's detail (`scripts/policy_verifier.py`: `FAULT_SENTENCES`) and a rejection starts with `Rejected: `. Text from the submission follows it and never decides a class. Consumers (`scripts/ci/notify_submitters.js`, `forshor`,
  `scripts/ci/table_generation_report.js`) read only that sentence at the start of the detail and the check's name; nothing searched elsewhere in a detail may make a stop.
- A limit is decided from the exit status of the command you ran or the guard's record, not from its output. Every wall-clock cap on Lean work comes from the one job deadline (`scripts/memcap.py` `Deadline`; the workflow variables are in [docs/POLICY_CI.md](docs/POLICY_CI.md)).
- No Lean or lake process may outlive its supervisor: run commands through `scripts/memcap.py` (`run_group`) or `evaluation/tree_route/guard.py`, never a bare `subprocess.run` with a timeout.
- `POLICY_GUARD_CAP_MB` (a memory cap for the tree route) is optional and unset on hosted runs; do not rely on it.

## Checks

Use Python 3.12 with `evaluation/engine/requirements.txt` plus pytest. Run what your change touches. The hosted **Maintenance checks** job (`.github/workflows/contributor-cli.yml`, Python 3.12 with `pytest` only: no engine, no Lean) runs these:

```sh
python3 -m pytest scripts/test_check_banded_policy_fast.py -q
python3 -m pytest evaluation/test_archive_policy.py -q
python3 -m pytest evaluation/test_tree_sto_tree_reads.py -q
python3 -m pytest evaluation/tree_route/tests -q                # tree submissions; the tests marked `engine` skip without the engine
python3 -m unittest evaluation/test_summary_tex.py
python3 scripts/test_contributor_cli.py                         # the CLI and the shared wording of every stop
python3 -m py_compile forshor
node scripts/test_report_trust.js
node --test scripts/test_submission_admission.js scripts/test_restart_submission.js scripts/test_github_retry.js
node --test scripts/test_publication.js scripts/test_pr_publication.js scripts/test_policy_publication.js scripts/test_notify_submitters.js scripts/test_submission_citation.js
python3 -m unittest discover -s scripts/ci -p 'test_*.py'       # the trusted CI tools, the job budget and these docs
python3 -m unittest discover -s scripts/backups -p 'test_*.py'
python3 scripts/test_policy_verifier.py
```

These run only on your machine; the hosted job does not run them, so run the ones your change touches before opening the pull request:

```sh
python3 -m pytest scripts/test_checker_stops.py scripts/test_memcap_processes.py scripts/test_lean_slot_wait.py scripts/test_verifier_hardening.py scripts/test_verifier_deadline.py -q   # Lean stops, process supervision, the slot wait (pytest only)
cd evaluation && python -m pytest export_v2/pytests -q            # intake, export and evidence; the pinned engine environment; add --runslow for the tests that price with the engine (over ten minutes)
python -m pytest evaluation/test_intake_*.py evaluation/test_publication_recovery.py -q   # the intake routes, in the pinned engine environment
python3 -m pytest evaluation/tree_route/tests -q                # with the engine installed this also runs the `engine`-marked tree tests
python3 evaluation/starter/test_pack_docs.py PACK_DIR            # after rebuilding the starter pack (evaluation/starter/README.md)
```

Lean needs `lake exe cache get` once on a fresh checkout (Mathlib built from source takes hours); how to build and run the checker by hand is in `docs/CHECKER.md`.
Keep pull requests small, one concern each, and open them as drafts.
