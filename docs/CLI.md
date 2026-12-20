# Contributor CLI

## Windowed order-finding proposals

Use the complete submissions checkout with Python 3.12+ and Git. Start with the schedule editor's download or `docs/references/windowed.Policy.lean`. Back up your policy and replace `TableGeneration/Submission/Policy.lean` with the proposal. Only that file and optional `TableGeneration/Submission/summary.tex` may differ. Leave the edit uncommitted for local intake.

```sh
./forshor check
./forshor submit --local --json
./forshor status --local --json
./forshor receipt --local --replay
```

Run these separately. `check` returns 2 with `R:window-pending` if the conditional budget fits; that is the expected prerequisite for saving a proposal. A refusal returns 1. `submit --local` makes a disposable Git snapshot, runs the standard verifier preflight, and saves the exact source, summary, schedule digest, base, snapshot and verifier fingerprint in the checkout’s private Git directory. A successful **save** exits 0. It does not push, open a PR, or change the working files, index or current branch. Repeating the same submission returns the same ID. `status --local` reports whether the saved files still match. `receipt --local` prints the record as JSON including your source. Add `--id ID` to either command to select an earlier submission. `--replay` requires the original base and compares the regenerated record. Do not save output in the checkout before submitting again.

To estimate a saved proposal offline, point `--forshor` at a local ForShor checkout at `6230a6a4981a3395f9d195edd571e5e3b91863c9`:

```sh
./forshor report --local --forshor PATH [--id ID]
```

Omit `--id ID` for the latest save. The command replays that record, then reads the pinned Git objects at `PATH` and estimates the saved source even if your working files have changed. A missing or mismatched input stops the command without printing a report. Success prints deterministic `forshor.local-window-report/v1` JSON to stdout only: `receipt` is the complete local record (including source and summary), `preview` contains the ordered `plan.rows` and `plan.sourceModel` estimates, and `ranked` and `publishable` are both false. This is not a score or a proof of recovery.

For a private score-readiness handoff using the same checkout and saved ID:

```sh
./forshor score --local --forshor PATH [--id ID] --json
```

An intact replay **exits 2** with `forshor.local-window-score/v1` JSON: `status: incomplete`, `score: null`, `ranked: false`, `publishable: false`. `bindingDigest` hashes the canonical JSON `binding` (receipt ID, submission base and snapshot, verifier and file hashes, ordered widths and schedule digest, pinned revision and tree, plan digest, source-model estimate and conditional recovery screen). Even the reference schedule lacks an executed physical recovery proof and emitted price from the same run here. The digest is for comparison, not authentication. No external score, proof or price files are accepted.

The same `bindingDigest` covers `binding.requiredApplications`: counts by role and an `ordered` list of U1 (PTP), U2 (PP), U5 (PTP) for each window. Each ID hashes canonical JSON `["forshor.required-application/v1", context, site]`, where `context` hashes the binding without `requiredApplications` and `site` is the list entry without `id`. Window and ordinal are zero-based. The multiplier digest covers the plan slice starting at `exponentOffset` for `width` powers. These are requirements; `missing` includes provider installation, physical leases and rate proof.

`--id` requires 64 lowercase hexadecimal characters. A malformed ID is a usage error (exit 2). A missing latest ID, unavailable record, or tool or pin failure stops scoring (exit 2). A corrupt or inconsistent receipt exits 1. All these errors leave stdout empty; check stderr. Only exit 2 **with handoff JSON** means incomplete. None is a policy verdict.

`status --local --json` reports `current: true` only when the base, files, reconstructed snapshot, verifier fingerprint and regenerated ordered application manifest match. Legacy records without a manifest remain readable but never current. Submit again locally to create a new record. Status does not rerun verifier preflight; use `receipt --local --replay` for that.

**Hosted window proposal intake is controlled by `windowingIntake` in `scripts/ci/intake-state.json` (initially `closed`).** When opened, verified windowed order-finding submissions compete in the same unified order-finding leaderboard and same plots as standard ForShor order-finding submissions (never a separate board). While `windowingIntake` is `closed`, plain `submit` on this proposal type screens only and exits 2 for an eligible schedule. No PR is opened. The local record is a reproducibility aid, not a queue position or a verification receipt. Ordinary policy submission is unchanged.

`forshor` is a standalone Python 3.12+ executable in this repository. It has no
third-party Python dependencies. Run it as `./forshor` in the checkout, or copy
the executable into a directory already on your PATH and use `forshor`.
macOS, Linux, and Windows through WSL are supported; hosted evaluation runs on Ubuntu. Git and GitHub CLI are prerequisites.

## Commands

| Command | Behavior |
| --- | --- |
| `./forshor setup` | Authenticate if needed, fetch trusted main, prepare the pinned Lean toolchain, fetch dependency binaries, and build the trusted verifier closure |
| `./forshor setup DIRECTORY` | First clone a fresh checkout into a new directory, then prepare it; run later commands inside that directory |
| `./forshor check` | Verify the current policy file, including uncommitted edits; write local reports under `artifacts/forshor/` |
| `./forshor submit` | Recheck when needed; commit allowed edits, prepare your fork for public submissions, push, create/reuse the PR, and follow its publication |
| `./forshor submit --no-wait` | Submit and print initial status without staying attached |
| `./forshor status` | Inspect the last submission from this checkout |
| `./forshor status --watch` | Resume following queued verification or publication |

`submit --title TEXT` customizes the commit/PR title. `submit` and `status`
accept `--timeout SECONDS` (default one hour) and `--json` (also print the final
machine-readable status record). Interrupting the local watcher does not cancel
hosted jobs. The first setup can be slow; later checks retain compiled dependencies.

## What local checking means

The CLI fetches main from the fixed upstream submission repository, checks all
committed and working changes, then prepares a generated checker checkout inside
the checkout's Git metadata. The verifier, scoring configuration, adapters, and
scientific model come from the fetched main commit. Only the editable submission
file is copied into that checker, with its Lean helpers when the submission is not a policy file.
A policy file may change only `Policy.lean` and `summary.tex`. Symlinks and changes
outside the submission boundary are rejected.

A policy submission may also carry an optional LaTeX summary,
`TableGeneration/Submission/summary.tex`. `check` validates it with the same rules
as the hosted check before anything is built (a regular file, UTF-8, at most
100 KiB, no control characters except tab and line breaks; it cannot be
submitted without a policy, and nothing else may accompany the pair), and
`submit` commits it with the policy when it exists. The CLI never compiles or
renders it. `status` is unchanged.

## Circuit-design options

`check` applies the same design-option rules as the hosted check, so a selector
that will be refused on submission is refused locally first. The options are
declared in the submission's Lean source only: a design key in the table policy
JSON (`readout`, `qft`, `modmul`, `synthesis`, `phase_product`, or a
`submitted*` name) is refused whatever its value, with *table policy JSON cannot
select circuit design options (…); use the supported Lean policy interface*.

The default design is coherent readout, the exact logical QFT, Ross-Selinger
synthesis, growing overflow arithmetic (`.grow`), and one-qubit negation. Leaving
design selectors out of the file gives that default, and an explicit default
declaration is identical to omission. Submissions use one of three namespaces:
`PolicySubmission` (PhaseProduct band policy), `TreePolicySubmission` (recursion
tree policy, checked under PhaseProduct rules; see
[TREE_SUBMISSIONS.md](TREE_SUBMISSIONS.md)), or `PTPPolicySubmission`
(PhaseTripleProduct).

On `PolicySubmission` and `TreePolicySubmission` a submission may declare an
order-finding design: the semiclassical readout
(`def submittedDesign : Shor.SubmissionDesign := { readout := .semiclassical }`),
a per-family full-run design (`def submittedFullRunDesign : Shor.FullRunDesign := …`
setting QFT families, catalytic phase-product steps, or synthesis methods `.fallback`,
`.mixedFallback`, `.direct`, `.rossSelinger`), the HRS-PP-hybrid comparator
(`def submittedComparator : Shor.ComparatorChoice := .hrsPPHybrid`, with optional
`submittedHybridStep3`, `submittedHybridApproxCT`, and `submittedScaledCatalyticRoute`),
or an approximate-QFT driver (`def submittedAqftDriver : Shor.AqftDriver := …`).
Any file that declares an order-finding design must take an existing published
PhaseProduct-board entry as its input and name it with
`def phaseProductEntry : String := "<40-hex submission id>"` (same policy, leaf,
`slicedAdd`, and primitive); it publishes on the full order-finding board only,
and missing, unused, malformed, or mismatched declarations are refused with
`R:pp-input-*` (`R:pp-input-missing`, `R:pp-input-unused`, `R:pp-input-form`,
`R:pp-input-kind`, and related IDs). A PhaseProduct or tree file without an
order-finding design omits `phaseProductEntry` and publishes on `pp` with its
plain `full` row.

All three namespaces also accept ancilla-free PhaseProduct lowering,
`def submittedOverflow : Shor.OverflowMode := .shave` (with
`import ForShor.ShorVerification.Framework.OverflowMode`; explicit default `.grow`),
as well as `def slicedAdd : Bool := true` where supported. Malformed `.shave`
declarations or unsupported pairings are refused before compilation with
`R:shave-*` (for example `R:shave-form`, `R:shave-design`, `R:shave-hybrid`,
`R:shave-selective-kick`). PhaseProduct and tree files also accept
`def submittedPhaseLeaf : Shor.PhaseLeaf := …` (`.rotations .m`, `.uniform`,
`.cma …`, or `.signedProduct`), while `PTPPolicySubmission` accepts `.rotations .m`
and `.catalyticB2`. For files declaring readout, comparator, leaf, driver, or
primitive selectors, `check` builds ForShor with `--balanced --readout submitted`
and verifies that the compiled design matches the declared selectors; it does not
print a price. The starter pack's `starter.py forshor-doc` prices the measured
document ForShor prints for the file, with the boards' own rules. A synthesis
design is published and ranked as an expected T (fallback and mixed fallback by
the KLMPP mean-T laws, direct by its measured mean, upper 95%). Any unsupported
field or selector form is refused before anything is built, naming the selector,
line, and cause. Standalone synthesis primitives such as `.adaptiveB3` are
attested and priced locally only: hosted intake refuses them, naming the selector,
and they get no score. The full-board primitive
`def submittedPrimitive : Shor.PrimitiveSynthesis := .catalyticB2` is accepted in
that exact shape and priced on the full order-finding board and its standalone
board. The full option matrix, selector rules, and refusal IDs are in the
participant starter pack: `evaluation/starter/pack/SUBMISSION_FORMAT.md` (section 2)
and `evaluation/starter/pack/AGENT_RULES.md`.

A local snapshot commit is made only inside the generated checker so the trusted
changed-file check has concrete base/head identities. `check` leaves your original
branch, index and source commits alone. A successful receipt includes the fetched
main SHA and digest of all current source files; edited sources or changed main
invalidate that receipt. Preflight-only success is never recorded as full success.
The CLI neither changes protected model files nor substitutes local quantum cost
estimates for hosted Qualtran evaluation.

`submit` commits your allowed working edits. If you are on main or detached HEAD,
it first creates a submission branch. It never force-pushes, merges a PR, or adds
unrelated files. Existing open PRs on the branch are reused. Source changes while
verification/commit is running cause an error before publication is claimed.
After an accepted PR closes, editing the policy and running `submit` creates a
fresh submission branch and PR. Running it again without edits follows the
existing accepted submission instead.

## Forks and source identity

`submit` creates or
reuses your own GitHub fork and pushes there, even when you are a
maintainer. It does not request upstream Write access, rename your remotes, or
change global Git configuration. A checkout cloned from the upstream repository
or from a verified fork is supported. In either case the verifier is fetched
directly from the upstream `main`, never the fork's `main`.

Your fork must belong to the authenticated GitHub account and be linked to this
repository. An unrelated repository with the same name is refused. GitHub API
denials and outages stop the command; they are not treated as a missing fork.
PR discovery includes the fork owner, and status binds the PR to the recorded
fork and exact commit. Identically named branches in other forks cannot be reused.

A read-only user is never silently given Write access or pushed upstream; the
CLI does not change repository visibility.

New branch names select one of four fixed verification queues. Manual
branch names use the first queue. This controls scheduling only; every policy
still goes through the same verification and publication checks.

## Publication and recovery

There are two hosted workflows: Policy submission, then Publish Verified
Results. The publisher's Git head points to main, not the submitted commit.
Both report checks on your PR under **Policy submission**: **Verify submission with
Lean**, then **Estimate resources with Qualtran and publish results**.
If Lean fails, the second check is skipped and the PR stays open.
A failed first check does not always mean your policy is wrong: its run summary names the check that failed. `trees` ("FORSHOR_TREE must name a
built ForShor checkout") means the hosted runner has no prepared Lean trees, which is the hosted setup. `./forshor check` verifies the same file
locally.
When Google confirms publication, the publisher posts links to the accepted
policy and public dashboard, then closes the PR without merging it. A failed
estimation, publication, or final reporting step keeps the second check red;
a maintainer reruns the publisher to recover. A newer commit cannot be closed by an old result.
The CLI therefore matches trusted publication diagnostics against the exact
verifier run ID, attempt, PR number, and submitted SHA. An unrelated success or
a successful job without a publication receipt is never reported as your result.

The PR has one verification status comment per commit, updated in place by *Notify Submitters*:
**Queued — waiting for verification**, **Verifying**, then **Verification passed**, **Rejected: proof check failed**, **Rejected: submission not accepted**,
or the reason verification stopped (below). A rejection of the proof says **Rejected: proof check failed**; a file or format rule failure says **Rejected: submission not accepted**.
Passing verification does not mean publication succeeded: follow the publication check for that next step.
`./forshor status --watch` also distinguishes a waiting verification job from one that has started.
Neither view estimates a queue position or waiting time. Comments follow GitHub's workflow events;
GitHub does not emit `requested` for reruns, so use the CLI or the run page while a rerun is queued.
Its comment updates again when the rerun starts or finishes. New comments mention the author;
GitHub notification delivery depends on their settings, and comment edits should not be relied on for a new notification.

### What you see when verification does not pass

Every failed check falls into one of four classes. The PR comment, `./forshor check`, `./forshor status` and the run summary use the same words for the same class, whichever route
checked the file (tree, band or PhaseTripleProduct policy). Only the class decides what to do.

| Class | What it means | What you see | What to do |
| --- | --- | --- | --- |
| Rejection | The check shows the submission invalid: Lean reports an error in your file, or a check on your own content fails (a rule on the source, the widths, the board, the axioms, the summary file). | **Rejected: proof check failed** or **Rejected: submission not accepted**, with the reason. | Change the policy (or the file) and push a new commit, or run `./forshor submit` again. `./forshor check` runs the same checks locally. |
| Limit | A memory or time limit was reached, or the job ran out of time. | **Stopped: memory limit reached.** or **Stopped: time limit reached.** and **This is not a verdict on your policy.** | You do not need to rewrite the policy because of this message. A maintainer can re-run the verification when more capacity is available; to verify again yourself, push a new commit if your pull request's base is still the tip of `main`, and otherwise open a new submission pull request from the current `main`. |
| Tool stop | A tool or the runner failed: the toolchain or setup, a Lean or lake process that died, an internal error of the verifier, a lost runner. | **Verification could not complete (not a verdict on your policy)** and what happened. | Nothing in the policy needs to change. A re-run may help: ask a maintainer to re-run the run (or push a new commit while your pull request's base is still the tip of `main`), or open a new submission pull request from the current `main`. If it stops the same way again, open an issue. |
| Deterministic stop | The verifier cannot finish on this submission and running it again gives the same stop (for example Lean reaches its recursion or heartbeat limit on a stage of the tree route). | **Verification stopped (deterministic)** and what stopped. | Do not re-run it unchanged: a re-run changes nothing and uses one of your admission slots. Change the policy if the detail says what to change; otherwise report it to the maintainers. |

A memory stop also says **We're working towards supporting submissions that need more memory.** The detail never replaces the class: only the check's own name or the verifier's first sentence makes a
stop, so text that your policy makes Lean print cannot turn a rejection into a stop or a stop into a rejection. A run that ended without a readable result (the runner died, the job was cancelled or could not
start) reads as **Verification could not complete**; an absent result is not enough to diagnose memory exhaustion.

A re-run of a verification keeps the workflow file and the verifier checkout the run started with, and a maintainer's re-run is refused once the verification rules on `main` have changed since your pull request's base.
The comment therefore offers a maintainer's re-run only while the pull request's base is still the tip of `main`; otherwise it tells you to open a new submission pull request from the current `main`. A new commit on an existing pull request keeps the base the pull request was opened from, so it is checked with the verification rules of that `main`, which may be older.
A re-run of **publication** is different: it reuses the accepted verification, so Lean does not run again (see below).

The publisher posts its own **accepted and published** comment with the row name and a "Cite this submission" section:
the policy digest, submission commit, snapshot, ready citation and BibTeX entry. A DOI is assigned when accepted submissions
are deposited after the challenge closes. Publication failures after Lean passes are reported separately.

If Lean rejects a submission, open the printed verification URL, fix the source,
and run `./forshor submit` again. When Lean passes and the matching publisher run
does not succeed, both the PR comment and `./forshor status` inspect the
publication receipts (`publication-result.json` and `publication-stale.json`) and
distinguish four outcomes (published results remain unchanged in all four):

* **Repeated policy** (`publication-result.json` with `refused: true`, `stage: "duplicate"`): reports **Not published: you already submitted this exact policy** (or **Not published: this exact policy is already published**), naming the earlier PR. Nothing is wrong with the policy itself; submit a different policy.
* **Stale verification** (`publication-stale.json`, schema `forshor.publication-stale/v1`): reports **Verification out of date** (**This is not a verdict on your policy.**) when verification rules on `main` changed while the submission was being verified. Open a new submission pull request from the current `main` (neither a re-run nor a new commit on the old pull request clears it, because both keep its original base).
* **Publication refused** (`publication-result.json` with `refused: true`, non-duplicate `stage`): reports **Publication refused** with the stage and reason (**This is not a verdict on your proofs.**). If the reason names something in your policy (such as its error budget or format), fix it and push a new commit (or open a new submission pull request from the current `main` if the base moved); if it names the platform, nothing in your policy needs to change.
* **Publication could not complete** (no refusal or stale receipt): reports **Publication could not complete** and **This is not a verdict on your policy.** Open the matching publisher URL; a maintainer recovers **Publish Verified Results** (the accepted verification is reused, so Lean does not run again, and you have nothing to change). Participants do not need or receive upstream Write access. Follow recovery with `./forshor status --watch`. Do not repeat Lean just to retry publication.

Already published replay receipts are treated as success without inventing a new snapshot.

If a queue is slow or the watcher times out, jobs continue. Resume with `status
--watch`. GitHub API/authentication failures return an error, not an empty success.
If an operation is interrupted after PR creation, re-running `submit` discovers
the matching PR rather than creating a duplicate. Closing a PR does not remove
accepted output from the archive.

Acceptance produces an archived table and recalculated plans. Eligibility depends
on the planner's depth bound; champion replacement and new winning metrics are
separate outcomes. The CLI prints the accepted archive and public dashboard URL.
It does not collect passwords, bypass website authentication, or deploy
frontend code. Contributors refresh the website after publication.

## State and credentials

The CLI stores source digests, PR identity, and publication receipt under the
checkout's Git metadata (`forshor/state.json`). Compiled checker files are stored
there too. Reports and setup/build logs live under ignored `artifacts/forshor/`.
GitHub CLI manages authentication. The CLI does not request or persist raw tokens,
change global Git credential helpers, or create Google service-account keys.
The pinned elan installer runs with `--no-modify-path`; its bin directory is added
only to the tool subprocess environment. Existing toolchain defaults are preserved.
