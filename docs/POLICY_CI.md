# Policy submission CI

The verification and trusted publication jobs serve both submission formats. `PolicySubmission` and `PTPPolicySubmission` select the complete-policy route; `TreePolicySubmission` selects the tree route; any other file takes the table-generator route (kept as a record, not part of the challenge).

Verification uses trusted base-branch code and full Git history. It builds the public ForShor pin and the in-repository STO targets in `evaluation/policy-trees.json`, then calls the verifier with `FORSHOR_TREE`, `STO_TREE`, `ENGINE_PYTHON`, and the GitHub PR author's login. Only the submitted Lean file reaches ForShor's disposable verification tree. No Google publication identity is available in this job.

## Environments and limits

A policy may contain at most **256 bands**, the limit the publisher and the frontend share; `MAX_POLICY_BANDS` in `evaluation/intake_v2.py` is the copy this repository enforces. Local `./forshor check` and hosted verification reject larger policies before the mirror runs (for Lean input, after ForShor extracts the policy). Trusted publication enforces the same limit before resource estimation. The submitted Lean file remains limited to 1,000,000 bytes and to 32 attribute openers (`@[` or `attribute [`; the shipped policies use none, and ForShor's lexical gate rescans the file from every one of them); memory, runtime and publication payload limits still apply independently.

`Warm policy verification environments` builds on trusted `main`, then saves separate ForShor, STO, and Python caches. PR jobs restore only; they never save these caches. The v2 Python environment is separate from the legacy estimator, and uses `evaluation/engine/requirements.txt` with vendored Qualtran. The publisher checkout must include full history so `engineRevision` is the actual last engine change, rather than the shallow checkout's tip.

`POLICY_RUNNER` may name a provisioned Linux runner label. The default is the existing `ubuntu-24.04` private runner. This has 8 GB physical RAM; on disposable GitHub-hosted Linux machines the job reclaims unused SDK space (only when less than 40 GiB is free), adds 8 GiB swap, and uses `LEAN_NUM_THREADS=1`. **This does not satisfy a 16 GB physical RAM guarantee.** Hosted measurements must determine whether it is sufficient for the tested policies; larger policies may need a larger runner. Never perform that machine cleanup on a custom runner.

Bootstrap explicitly fetches the compiled `Mathlib` root. The cache tool does not traverse downstream ForShor/STO roots; requesting those roots silently omits the Mathlib artifacts and causes a source build. It suppresses the automatic whole-library fetch during Lake dependency updates. The two trusted trees share dependency directories only when their manifests pin the same Git source and revision. Relative links preserve this layout in the separate caches. On Linux, disposable verification trees copy project sources and their own build outputs while sharing the trusted job's dependency directory; they do not copy Mathlib again. Those trees and PR jobs never save dependency caches. Bootstrap stops its own build process if free disk falls below 3 GiB, retaining stage timings and available disk space before the runner's log writer fails.

### The job deadline

The verification job is bounded to **90 minutes** (`timeout-minutes`), and that limit starts with the job's first step, not when Lean starts. One deadline governs all Lean and lake work:
the first step ("Record the job start") writes two variables to the job environment.

| Variable | Meaning |
|---|---|
| `JOB_STARTED_AT` | seconds since the epoch when the job's first step ran |
| `JOB_DEADLINE_EPOCH` | `JOB_STARTED_AT` + 5400 s (the job limit) - 420 s (the reporting reserve): the time by which every Lean and lake process has stopped |
| `POLICY_STAGE_TIMEOUT` | seconds: `min(2400, JOB_DEADLINE_EPOCH - now)`, computed by "Compute the Lean budget" |
| `POLICY_MIRROR_TIMEOUT` | seconds: `min(600, POLICY_STAGE_TIMEOUT)` |

The reserve covers the steps after Lean: the result, the diagnostics, the artifact upload and the run summary. No stage is given a cap that lets it outlive the deadline, so the job always reaches its
reporting steps before the platform cancels it. With less than 120 s left when the budget is computed, Lean is not started: the run ends as a time-limit stop (check `timeout`, "Stopped: time limit reached. This is not a verdict on your policy.").
The "Run verifier" step also runs the verifier under `timeout --kill-after=20`, with the time left until the deadline plus a 180 s grace, and writes the same time-limit result if it has to kill it; without a `timeout` binary (a self-hosted runner) the verifier runs without that backstop.
Every other long step has its own limit below the job limit (admission wait 30 min, Install Lean 15, engine restore 20, Lean checkers 75, cold parser build 30, syntax gate 10). A step that stalls ends as a failed step with no result, and the run summary says
"Verification could not complete (not a verdict on your policy): the run ended without a result the checker can read."

The Python code takes the same deadline from the environment. `scripts/memcap.py` (`Deadline.from_env`) reads `POLICY_JOB_DEADLINE` (epoch seconds) if set, otherwise `JOB_STARTED_AT` plus `POLICY_JOB_LIMIT_S` (default 5400) minus
`POLICY_REPORT_RESERVE_S` (default 420), and with neither it uses the stage timeout from now (a local run has none). The two band checkers, the policy intake and the mirror cut every Lean cap from it: each `lake build`, `lake exe`, retry, slot wait and stage
gets `min(its own limit, time left)`, and a stage that would start with less than 60 s left stops as a time limit (check `timeout`) and names the stage. `POLICY_STAGE_TIMEOUT` is passed to the tree-route verifier as `--timeout`: the total Lean budget of the
whole tree route (kernel, document, audit, widths, qubit proofs) as one budget, and each band-route stage's own limit; it is not a separate ForShor deadline. The full-board qubit proof alone took 753 s of an 849 s passing tree route (a k = 6 root over k = 5 children), so the budget leaves room for larger ones. A re-run reuses the original run's workflow file and so keeps the values it had. The outer job limit covers the ForShor harness as well.

The trusted Qualtran/archive/publication job has a **40-minute** job limit under the same rule: its first step records `JOB_DEADLINE_EPOCH` (job start + 2400 s - 300 s) and the two slow publishing steps run under `timeout --kill-after=20` for what is left, besides their own 30-minute limit.
`scripts/ci/test_job_budget.py` runs the shipped steps and fails when a step limit exceeds the job limit less the reserve, when a workflow runs the verifier or the publisher without recording a deadline, or when the budget step holds a literal job limit.

### Memory, processes and the guard

A resource timeout or exhausted memory is a limit, not a mathematical verdict. Timings are retained in the `policy-bootstrap` artifact. The large disposable Lean tree is excluded from result artifacts; `verification.json`, identity, outcomes, and logs are retained.

The shared policy intake gives each mirror replay stage a 12 GiB process-tree memory cap (`scripts/memcap.py`), including checks run locally and any replay during publication. The hosted public-repository Linux runner has 16 GB RAM; the cap leaves headroom for the rest of the job. Replay diagnostics include peak usage, platform, architecture, accounting method and process count at the peak. Linux sums resident and swapped memory; macOS uses `top`'s resident-plus-compressed measure, so cross-platform peaks are not directly equivalent. A policy stopped at the cap has not received a mathematical rejection.

**No Lean or lake process outlives the process that started it.** The tree route (`evaluation/tree_route/guard.py`) and the band route (`scripts/memcap.py`: `run_group`, and the checkers' own `lake` commands; the intake runs ForShor's commands through the tree route's guard) run every Lean command as the leader of its own session. On every way out (the command ending, a timeout, the memory cap, an exception, SIGINT, SIGTERM or SIGHUP of the supervisor) the whole session is killed, together with every descendant that left the group; a process is identified by its pid and start time, so a reused pid is never signalled. On the band route a small watchdog holds a pipe to its supervisor, so even when the supervisor is killed with SIGKILL the pipe closes and the watchdog kills the session; the tree route's guard cannot survive a SIGKILL of the verifier itself. If the process table cannot be sampled the command is killed rather than left uncapped (`memcap.py` exits 125 and its record says `failed: ...`; the tree route's guard kills the group and records `cleanup: group-only`). A command that the system's out-of-memory killer ended (exit status 137 or -9) is reported as a memory limit, never as a refusal of the policy.

The guard adds **no memory cap by default** (Lean's own `-M` stays 16384) and the hosted workflows do not set one. `POLICY_GUARD_CAP_MB` is an optional switch for an operator who has measured the peaks: set, it caps the group's resident plus swapped memory in MiB (a positive integer; anything else is an error), and it must never exceed the runner's RAM. It is unset on hosted runs, so a memory stop there comes from the system's out-of-memory killer or from Lean's own limit, not from the guard. The tree route's verification record carries `telemetry`: per Lean stage the peak resident, swapped and total MiB and the process count the guard saw (sampled every 0.5 s, so a short spike can be missed; macOS has no swap figure), Lean's `-M` and the guard cap (`capMiB`, null while no cap is set). It is data for choosing runner and cap sizes, in no digest and no verdict.

**Waiting for a Lean slot.** The band checkers do not start Lean while two or more `lean` processes already run on the machine. `FORSHOR_LEAN_SLOT_WAIT` is the total seconds one checker run may wait for a slot: unset or empty gives 300; `0` or a negative number turns the wait off; a value above 3600 is 3600; a value that is not a plain number (non-ASCII text, `nan`, `inf`, `-inf`, garbage) is not a setting and gives 300, so no value makes a run wait without bound. The wait is also cut to the stage's limit and to the time left until the job deadline. On a GitHub-hosted runner (`RUNNER_ENVIRONMENT=github-hosted`) there is no wait, because a fresh VM runs nothing else.

### How a stop is classified

Guard stops carry an explicit `memory` or `timeout` check name through the mirror and verifier result, including PhaseTripleProduct compilation stops whose compiler output may be truncated. The PR comment and CLI distinguish them from rejections. The classes and their wording are in [CLI.md](CLI.md) ("What you see when verification does not pass"); how they are produced:

* The verifier writes its own sentence at the very start of a check's detail (`NOT_A_VERDICT`, `TOOL_FAILED` and the `[deterministic: ...]` note in `scripts/policy_verifier.py`, `FAULT_SENTENCES`), and a rejection starts with `Rejected: `. Text that comes from the submission (a Lean message, file contents) can only follow it. The notifier, the CLI and the run summary recognise a stop only from the sentence at the start of the detail or from the check's own name (`memory`, `timeout`); nothing found elsewhere in a detail makes a stop.
* A limit is decided from the process outcome the verifier observed: the exit status of its own child, or the guard's record. Lean's own limit messages (recursion depth, heartbeats, memory) are read only from the first line of a positioned error line of a source file (`error: X.lean:L:C: ...` or `X.lean:L:C: error: ...`), anchored at the start of the message. An error line that does not match, a failure with no positioned error, or an unrecognised wording is a tool stop (it could not be classified), never a rejection.
* A rejection needs a positioned Lean error in the submitted file (or in a check built on it), or a rule the verifier owns failing on the submission's own content. A Python exception in the verifier, a pin mismatch or operator drift, a missing audit, a checker that disagrees with Lean, and a lost runner are stops.
* A stop that running the same submission again cannot change carries the deterministic note straight after the sentence and reads as **Verification stopped (deterministic)**.

The verifier clears earlier intake results and accepts success only when this run exits successfully and writes a new verification receipt. On an invalid policy, `./forshor check` shows the failed check and its reason; the GitHub run summary and PR comment use the same verifier result. If intake could not run or wrote no usable result, that is an incomplete verification, not a failed proof. The run summary shows a limit as **Stopped: memory limit reached.** or **Stopped: time limit reached.** with "This is not a verdict on your policy.", and lists every check with the verifier's own detail, so a tool or deterministic stop shows the sentence that names it.

## Source restrictions before compilation

The trusted `scripts/ci/policy_source.py` filter runs before dependency setup or
verification reuse. Hosted jobs fetch a separate, sparse `controls` checkout
from upstream main because a pull request keeps the base commit it was opened at, whose
verifier may not contain this filter. Local `./forshor check` runs it from the fetched upstream
checker. It applies the existing site-harness restrictions missing from the
upstream shell gate: no build-time commands, effects, metaprogramming, unproved
axioms, native proof shortcuts, compiler overrides, or extra imports. It uses
the existing hardened comment lexer. The shipped starter Lean templates pass the filter.

The filter also knows the comparator framework (`import ForShor.ShorVerification.Framework.ComparatorChoice`), which
ForShor declares and hosted intake binds, prices through `export_v2.comparator_overlay` and publishes on the
full board. On the PhaseProduct board its three explicit defaults are identical to omission, and they and the
HRS-PP-hybrid's shipped forms are the only reason the file may add that import: `def submittedComparator : Shor.ComparatorChoice :=
.scratch`, `def submittedHybridApproxCT : Shor.HybridApproxCT := {}` and `def submittedScaledCatalyticRoute :
Shor.ScaledCatalyticRoute := .inPlaceMultiply`, each in the same exact shape as the other defaults (one public `def` at
column 0 directly in `namespace PolicySubmission`, once). The hybrid is accepted as `def submittedComparator :
Shor.ComparatorChoice := .hrsPPHybrid` in that shape, and beside it a cutting approximate CT (one literal of cutoff
slots), a route `.leafY`/`.extendedHalf`/`.partialProductKicks` and a `comparator` family in the design. Every other
mention is refused before compilation with a message starting `submittedComparator is not accepted as written: line N`,
naming the cause: a form off the shipped ones (or a cutoff or route without the hybrid); a mis-shaped default (rewrite
it); or a bare mention (delete it). The hybrid takes the readout route's build (`--qualify-readout`,
`--balanced --readout submitted`). Hosted intake repeats the gate (`comparator_declared`), requires the compiled
selection to be the one the file declares (`check_comparator_binding`), binds it through the overlay
(`bind_comparator`, receipt key `localComparatorQualification`). The publisher re-binds it, requires the receipt's
evidence to be the re-derived one, and publishes it on the full board at delta 1e-2 only (`fullRun.hybrid`), ranked on
its own T and qubits, with the selection as the request's `archive.comparator` and the archive entry's `comparator` axis;
its PhaseProduct rows are published at all four deltas. A hybrid has no full-board row at 3e-4, 1e-4 or 1e-6, and its
allowances (cuts, comparator term, design families) must fit the 1e-2 rotation pool: the verifier refuses one that does
not (`check_hybrid_pool`). Lean decides the combinations at build time (`Shor.OptIn` in ForShor's
`Submission/PolicyCheck.lean`). The gate's behaviour on sources that use none of these selectors is pinned by
`scripts/ci/source_gate_surface.py` (the `PRE_*` digest constants), so adding a selector cannot change what the gate does to a file without it.

The filter knows the PhaseProduct leaf (`def submittedPhaseLeaf : Shor.PhaseLeaf := ...`, its framework
`import ForShor.ShorVerification.Framework.PhaseLeaf`, admitted with the full-run framework beside a leaf declaration
only), in the same exact shape as the other selectors: one public `def` at column 0 directly in `namespace
PolicySubmission` (or a tree's `TreePolicySubmission`), the value on the line, once, nothing continuing it. Its shipped
values are `.rotations .m` (`.rossSelinger`, the default and identical to omission, `.fallback`, `.mixedFallback`,
`.direct`), `.uniform`, and `.cma ⟨u, s, by decide, by decide, by decide⟩` optionally followed by `(some k)` and a method
(`policy_source.check_leaf_selector`). Every other mention is refused with a message starting `submittedPhaseLeaf is not
accepted as written: line N`, naming the cause: a leaf on PhaseTripleProduct, a method without
`(some k)`, a leaf beside `submittedPrimitive := .catalyticB2`, and a uniform or cma leaf
beside an approximate-QFT driver, or any leaf beside a driver on the reference multiplication. A declared
leaf (any form but the default) takes the readout route's build (`--qualify-readout`). `.uniform` prints catalyticB2's
selector and is bound, priced and published exactly as `submittedPrimitive := .catalyticB2`. A `.rotations` or `.cma`
leaf prints `submitted_phase_leaf`: hosted intake requires it to be the one the file declares (`check_leaf_binding`),
records it as `localPhaseLeafQualification`, and every other binding rules on the export without it. The publisher
re-derives the record, prices the leaf on every PhaseProduct panel at all four deltas (`panel.leaf`,
`export_v2/pp_leaf_overlay.py`) and every full-run panel (`fullRun.leaf`), and archives it on the entry's `leaf` axis; a
leaf version of tables already published by the same participant is a variant on both boards.

Measured readout evidence carries the verifier pin and the readout rule's sha256. Evidence archived under a previous pin stays valid as stored evidence only, from a
closed list read from `submission-results` (`export_v2/readout_pins.py`, `recorded-readout-evidence-v1`); a receipt archived under a previous pin after that
list was recorded is refused until it is appended. Every new verification names the current pin.

A source refusal updates the trusted preflight result, so the PR receives a
rejection with its reason and no Lean compilation or Google publication occurs.
The optional summary remains text and is not passed to this filter.

The trusted publisher applies the same filter to the exact file read from
GitHub, including archived/reused verification. This operational guard is
always applied around the mathematical proof cache; it does not change the
Lean theorems, estimator/model pins, epoch, or the archived proof identity.

## Windowed order-finding submissions

Windowed order-finding submissions (`WindowedSubmission`) are gated by `windowingIntake` in
`scripts/ci/intake-state.json` (initially `closed` while caches warm). Windowed order-finding
submissions compete in the same unified order-finding leaderboard and same plots as standard
ForShor order-finding submissions (never a separate board).

When `windowingIntake` is `closed`, both verifier phases stop before setup, compilation or pricing. The trusted
base checks the changed paths and optional summary, then screens the exact policy bytes with
`participant_preflight`. An eligible proposal stops deterministically (exit 2, `status: failure`,
`policy` and `verification` null). The PR job therefore stops at preflight:
no acknowledgment, green check, verified recovery, verification receipt, ranking or publication.

When `windowingIntake` is `open`, the verifier builds `WindowedPolicySubmission` and
`forshor_windowed_policy_submission` against the pinned ForShor checkout, cross-checks the
compiled Lean document against preflight and composable design selectors, runs independent Qualtran
replay and HMAC attestation, and emits `artifacts/windowed-submission-result.json` (`kind: windowed`).
The publisher validates the verified artifact and posts the verified PR check and comment without
writing to GCS until the follow-up PR enables GCS publication into the unified order-finding leaderboard.

`table-generation-submission-result.json` keeps the diagnostic screen in `windowed`. Only a disposable
local CLI snapshot can also produce `windowed-intake.json` for local replay. It is canonical UTF-8
JSON plus LF: `schema: forshor.windowed-intake/v1`, `headSha`, `baseSha`, `verifierFingerprint`
(the base's verification input fingerprint), `summarySha256` (null if absent) and `windowed`.
The two SHAs must match the actual checkouts, the diff must include the policy, and the checked
files must match the submitted Git blobs. `windowed.sourceSha256` hashes the original bytes,
including line endings; `windowed.scheduleDigest` identifies the ordered expanded schedule.
Run and attempt are in the result's `metadata`, outside the reproducible acknowledgment.

Malformed or ineligible proposals are rejected. Git or binding failures are tool stops. Neither
produces an acknowledgment. A local check without a base diff can report `windowed` alone.
Treat all PR artifacts as untrusted diagnostics. An offline snapshot never authorizes a hosted action.

## Order-finding submissions and their PhaseProduct entry

A new order-finding submission (a file with an order-finding design: the semiclassical readout, the HRS-PP-hybrid
comparator, a full-run design, an approximate-QFT driver or a synthesis method) takes an entry that is already on the
PhaseProduct board as its input, and names it: `def phaseProductEntry : String := "<40-hex submission id>"`
(`policy_source.check_pp_entry_selector`: one form, once, in the board namespace). It is checked at four places:

1. **Source gate** (`scripts/ci/policy_source.py`): the declaration's form (`R:pp-input-form`, `-twice`, `-ptp`).
2. **Verifier, before Lean** (`scripts/policy_verifier.py`, check `pp-input`): the source is read lexically
   (`declared_order_finding_design`: the semiclassical readout, the HRS-PP-hybrid comparator, a full-run design, which
   carries any synthesis method, or an approximate-QFT driver other than the all-exact one). A design without the entry is
   refused at once (`R:pp-input-missing`), and so is the entry without a design (`R:pp-input-unused`). A design beside the
   full-board primitive (catalyticB2, or the uniform leaf) is read like any design: it names an entry that carries the same
   primitive, compared at the next two places.
3. **Verify job** (step "Fetch the named PhaseProduct entry", `scripts/ci/pp_entry.py fetch`, from `controls`): the
   entry's archived `entry.json`, `verification.json` and `policy.json` are copied from `submission-results` into
   `$RUNNER_TEMP/pp-entry`, all read at the archive commit read first, and the verifier passes `--pp-entry` to the intake
   or the tree route (`evaluation/export_v2/pp_input.py`). The entry must be on the PhaseProduct board and hold this
   policy (same digest, mode and route; `R:pp-input-unknown`, `-board`, `-policy`), priced alike on the PhaseProduct row
   (`R:pp-input-kind`). Its mirror evidence is then used instead of running the mirror
   (it is bound to the policy's digest and JSON, never to the Lean file, and is re-checked against this run's model); a tree
   also reuses the `qubits`, `widths` and `full-qubits` proofs and the palette evidence when the module texts and the ForShor
   commit are the same. The receipt records `ppEntry: {"id", "reused"}`. The step never fails the job: without the bundle
   the checks run as they always did. ForShor's build of the submitted file, the design's binding and evaluation, and the
   axiom audit always run.
4. **Publish job** (`evaluation/archive_policy.py`, authoritative): the result's order-finding axes are read from the
   compiled document (`order_finding_axes`). A design needs an unretired, published PhaseProduct entry of the same policy,
   priced alike on the PhaseProduct row (the adder, the leaf, the full-board and the standalone primitive,
   `R:pp-input-kind`): a design beside catalyticB2 (or the uniform leaf) names an entry that carries catalyticB2, and a design
   without it an entry that carries none. What the receipt says it reused must equal the entry's archived evidence, including the
   axiom reports copied for reused tree proofs and the ForShor commit they were checked at. The design is archived with
   `phaseProductEntry` and published on the full board only (`primitiveFrom` = the entry). Any participant's entry may be
   named, the submitter's own included: with an entry named, only the submitter's design rows of the policy count toward
   their one design per readout, so the owner of an entry keeps its plain row and may add one coherent and one measured
   design on it; a second copy of the same design is refused. A re-run of a publication already archived under the rule
   checks the entry again. The results publisher on the challenge site refuses a design on `{pp, full}` for new publish requests
   only and checks the entry again, including its primitive; rows already published are unaffected.

A file with no order-finding design is a PhaseProduct submission and publishes `{pp, full}` exactly as before.

## Workflow hardening

Every third-party action in `.github/workflows/` and `.github/actions/` is pinned by full commit SHA; `scripts/ci/test_workflow_pins.py` fails on any other `uses:` (local `./` actions excepted) and lists the few tags still awaiting a resolved SHA. `scripts/ci/test_workflow_security.py` holds the boundaries above in place: no `pull_request_target`, no credentials or write scope in a workflow a pull request starts, the verifier checked out at the base commit, every checkout without a persisted token, and the publisher and notifier running `main` code with the downloaded artifact as data.

There is deliberately no separate changed-files allowlist step in the verify workflow. The path filter only decides what triggers a run; the admitted paths are enforced by the verifier (`scripts/policy_verifier.py`) and again by the trusted publisher against GitHub's own file list (`scripts/ci/table_generation_report.js`), so a pull request that edits a workflow or anything else beside the submission surface is refused before anything is published.

## Restarting a failed or cancelled verification

**Restart submission** (`.github/workflows/restart-submission.yml`) is a manual `workflow_dispatch` workflow restricted to `refs/heads/main` with minimal permissions (`contents: read`, `actions: write`, `pull-requests: read`) and per-run concurrency (`restart-submission-<run_id>`, `cancel-in-progress: false`). It re-runs one completed `failure`, `cancelled`, or `timed_out` **Policy submission** verification using the repository token, so no personal maintainer account becomes the triggering actor on a participant's run; the original actor and PR author stay unchanged. It never reopens a pull request, never pushes, and covers verification only.

* **Inputs:** `run_id` (the numeric workflow run ID), `dry_run` (default `true`: runs every check and prints the report without re-running), and `allow_stale_base` (default `false`: explicit maintainer override).
* **Checks (`scripts/ci/restart_submission.js`):** confirms the run belongs to `zapatacomputing/forshor-submissions` and `table-generation-submission.yml`, matches exactly one still-open pull request against `main` at the same head SHA, branch, and head repository, and is the latest verification run for that head.
* **Stale-base refusal:** compares the pull request's base commit (`pr.base.sha`) against `main` over the exact verification input list (`python3 scripts/ci/verification_identity.py --inputs`) plus frozen workflow files (`.github/workflows/table-generation-submission.yml` and `.github/actions`). If only workflow files moved, the verification identity is unchanged: the workflow warns that the re-run keeps the old limits and proceeds. If any verification input moved and `allow_stale_base` is `false`, it refuses before using a verification slot and instructs the author to open a new submission pull request from the current `main` (both a re-run and a new commit on the old pull request keep its original base and would fail publication as stale).
* **Publication recovery is separate:** when Lean passed and publication stopped, recover through **Publish Verified Results** (`.github/workflows/publish-results.yml`, `workflow_dispatch` with `source_run_id` and `source_run_attempt`, or re-running its failed job); never restart **Policy submission** to recover publication.

## Trusted publication

After GitHub confirms the exact source run and PR files, the publisher checks the artifact's source/run metadata and compares the verification's Lean bytes and author with GitHub. For a policy it calls `intake_v2.py --publish-from` using the isolated v2 engine and short-lived Google identity. That call revalidates evidence, archives the policy on `submission-results`, calculates resource values, and publishes into the existing v2 epoch.

The archive carries a trusted verification receipt. Publisher retries may recover evidence from it if the original Actions artifact has expired; a measured (semiclassical) receipt is the exception, because its trusted origin is re-fetched from that artifact, so after the artifact expires an archived measured submission that was never published stops with a publisher limit instead of completing. Evaluation identity stays bound to the original accepted verification run. Completed evaluations skip the engine and archive steps. Both PR checks remain attached to the source head, and successful publication closes the PR without merging it. Policy comments link to the v2 immutable snapshot and `results/policy-submissions/<head>` archive.

The policy archive is separate from the table-generation index `leaderboard/results.json`. Model changes or any engine change require the epoch migration procedure; ordinary CI wiring must not alter scientific sources or the active model.

## The optional summary (`TableGeneration/Submission/summary.tex`)

A policy submission may carry a LaTeX summary of what the participant did, in one extra file: `TableGeneration/Submission/summary.tex`. It is text for people to read.

* **Admitted paths.** A pull request may change `Policy.lean` and, optionally, exactly `summary.tex`. A pull request that changes only `summary.tex` is refused ("a submission needs a policy"). Every other extra path stays refused: `notes.tex`, anything under `Policy/` other than `.lean` helpers (which a policy submission does not take either), `README`, workflows. The same rule runs in the verify job (`scripts/policy_verifier.py`), in the trusted publish job (`scripts/ci/table_generation_report.js`, `scripts/ci/policy_publication.js`) and in `./forshor` (`forshor`), and the notifier words it in plain language.
* **File rules** (one definition, `evaluation/summary_tex.py`; a violation is a rejection of the file with a message naming the rule, not a verdict on the policy): a regular file (no symlink, no directory); not empty; at most 100 KiB (102,400 bytes: about twenty-five dense pages, ten times anything worth reading, a tenth of the policy file's own limit); valid UTF-8; no control characters except tab, line feed and carriage return (so no NUL).
* **Never executed.** **No workflow or script compiles, renders, includes or runs the LaTeX.** TeX can run shell commands (`\write18`) and read files (`\input{/etc/passwd}`), so the file is only ever read as bytes, stored verbatim and shown as text. It cannot change verification: the policy's digest is computed from the policy alone, and the summary is carried beside it.
* **Flow.** The verify job reads the file from the submission checkout and records `summarySource`, `summarySha256` and `summaryBytes` in `verification.json`. The trusted publish job takes the identity (pull request, head commit, author) from the GitHub API, fetches `summary.tex` at the head commit through the contents API exactly as it does `Policy.lean`, and refuses unless the verification carries the same text, in both directions (a summary on one side only is refused). `evaluation/archive_policy.py` then writes it verbatim to `results/policy-submissions/<head>/summary.tex` on `submission-results`, records `summarySha256` in the index entry, and a re-run is a no-op. The v2 publisher contract and the site are unchanged; a link from the policy dialog to the archived summary is a follow-up.
