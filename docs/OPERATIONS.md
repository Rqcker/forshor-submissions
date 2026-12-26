# Operations: queues, limits and recovery

How submissions are queued and limited, and how a slow, rejected or failed publication is handled. For the policy route's CI see [POLICY_CI.md](POLICY_CI.md).

## Queues and recovery

The receipt and catalog paths below describe the table-generator route. Policy evidence is archived separately with its trusted `ciVerification` receipt; [POLICY_CI.md](POLICY_CI.md) describes the v2 route.

Allow **up to four active verification jobs and one active publication job**.
The CLI assigns new submission branches across four fixed verification queues;
each allows one active job and up to 100 waiting jobs. Manual branch names
use the first queue. A busy queue can wait while another is idle: these are four
independent queues, not a scheduler that moves work between them. Publication
uses a separate single queue with up to 100 waiting jobs. Waiting does not hold
a runner. All jobs still share the organization's overall Actions concurrency.

The trusted *Notify Submitters* workflow updates a verification status comment on the PR
when the source workflow is requested, starts, and completes. It reads the verification
job's status to distinguish queued work from active preparation/checking. The CLI also
reads the job status on each poll. GitHub does not send the `requested` workflow event
for reruns; while a rerun waits, use `./forshor status --watch` or its Actions page.
These views report the state, not a queue position or ETA. Delayed notifications recheck
the current PR head, run and attempt before updating the comment.

A verification that does not pass is one of four classes, worded the same on every route, in the PR comment, the CLI and the run summary (see [CLI.md](CLI.md)):
a **rejection** (the submission is shown invalid), a **limit** (**Stopped: memory limit reached.** or **Stopped: time limit reached.**, "This is not a verdict on your policy"),
a **tool stop** (**Verification could not complete**: the toolchain, a Lean process or the runner failed) and a **deterministic stop** (**Verification stopped (deterministic)**: running the same
submission again gives the same stop). A memory stop adds **We're working towards supporting submissions that need more memory.** Both policy checkers preserve the guard's memory/timeout
reason before compiler diagnostics are truncated. A runner death without a readable result is a tool stop. Publication success and failure keep their separate publisher comment.

What to do for each: a rejection needs a change to the policy (the author pushes a new commit, or opens a new submission pull request from the current `main` if the base moved). A limit or a tool stop needs no change; while the pull request's base is still the tip of `main`, a maintainer restarts the verification via **Restart submission** (`.github/workflows/restart-submission.yml`, which runs under the repository token) or the author pushes a new commit. **A re-run is only for a pull request whose base is still the tip of `main`:** a re-run keeps the workflow file and verifier checkout the run
started with, and the restart tool refuses a verification re-run once a verification input (a file of the verification identity, see AGENTS.md) changed on `main` since the base: it instructs the author to open a new submission pull request from the current `main` (a new commit on the old pull request keeps its original base and would fail publication as stale), and a maintainer can override the check
with `allow_stale_base`. The PR comment offers the re-run only while the base is the tip of `main`. A deterministic stop is not re-run unchanged. A **publication** stop never re-runs verification: an authorized maintainer
recovers the **Publish Verified Results** run, which reuses the accepted verification (see below).

Verification has a **90-minute job timeout** under one deadline: `JOB_DEADLINE_EPOCH` = job start + 5400 s - a 420 s reserve for reporting, so that setup, ForShor and the STO mirror together can never keep the job from
writing its result. Every Lean and lake cap is taken from what is left until that deadline; `POLICY_STAGE_TIMEOUT` is `min(2400 s, time left)` and `POLICY_MIRROR_TIMEOUT` is `min(600 s, stage)`. A stage that would start
with less than its minimum left (60 s on the band route) stops as a time limit and names itself; under 120 s left at the budget step, Lean is not started. The verifier is also killed 180 s after the deadline if it has not stopped
itself, and the same time-limit result is written. Details and the other step limits are in [POLICY_CI.md](POLICY_CI.md) ("The job deadline"). The trusted Qualtran/archive/publication job has a **40-minute job timeout** under the
same rule (a 300 s reserve). Timeouts report a limit, not a mathematical rejection. Trusted cache warming is separate and may take longer on a cold build. An updated PR cancels only its older verification run. It never cancels
another PR or an active publication.

No Lean or lake process outlives its supervisor: the commands run in their own session, and any exit of the supervisor (timeout, signal, exception, SIGKILL on the band route) kills the session and its descendants. If a
runner or a local machine is found with stray `lean` processes of a finished run, the supervisor did not finish: report it. On a machine that is not a hosted runner the band checkers wait for a free Lean slot (fewer than two
`lean` processes running): `FORSHOR_LEAN_SLOT_WAIT` seconds in total (default 300, at most 3600, `0` switches the wait off; a non-numeric, `nan` or `inf` value is the default). A hosted runner does not wait.

The memory cap `POLICY_GUARD_CAP_MB` is optional and unset on hosted runs; it is not what protects a run. See [POLICY_CI.md](POLICY_CI.md).

An accepted verification gets a trusted receipt on `submission-results` at
`results/evaluations/<key>.json`. The key includes the submitted commit and
the trusted verifier/Lean contract, dependency and scoring inputs. An identical
submission checks this receipt before installing Lean or compiling. It reuses
the accepted verification without trusting an artifact-selected identity.
Scientific configuration changes invalidate reuse; infrastructure-only changes
do not. Receipt/source identities are cross-checked against the accepted index.

Publication has its own key, which also includes the estimator program and
dependency lock. The publisher records completed keys **in the same
atomic pointer update as the results**. A duplicate or a retry after a lost
acknowledgement is a no-op, without resource estimation, history changes or
another website write. Failed/rejected submissions leave the last complete
snapshot visible. GitHub job summaries distinguish rejection, supersession,
verification reuse, successful publication and an already-published result.

**Repeated policies.** A policy is identified by its digest (mode and bands; comments, formatting and `summary.tex` do not change it). When the archive
already holds that digest, `evaluation/archive_policy.py` applies `DUPLICATE_RULES`. PhaseTripleProduct also has a board-specific check before the archive write: across all participants, the same priced program is refused, including reordered commuting scaled additions with the same exact width ladder. A checkpoint, shift, negation or register dependency preserves order. A different synthesis or arithmetic choice is not a duplicate solely because it shares a table; a score tie alone is never enough. For the general rule, by default the **same participant** (same GitHub login, case-insensitive)
is refused with stage `duplicate`, no row, and a pull-request comment naming the first submission, while **another participant** is published normally and the
repeat is only identified (the `duplicates` of the archive result in `publication-result.json`, and a `duplicate-policy:` line in the publish log). To refuse
other participants as well, set `DUPLICATE_RULES["other_participant"] = "refuse"`. Your own copies first go through `plan_readout_variant`: the same
readout design is the repeat just described, while the **other** readout design is a variant of that submission, archived with `readout` and `boards: ["full"]`
and keeping the first entry's primitive result (an entry without the `readout` and `boards` keys means coherent readout). Only policies the publisher has actually published count (the archive is written first, so an archived head whose publication failed does not block a retry); a rerun of the same head commit is never a repeat. To list repeats already
published, group `leaderboard/policy-submissions.json` on the `submission-results` branch by `digest`; rows published before this rule stay.

Archive writes rebuild the index from the exact current parent on every
non-fast-forward retry. Publication conflicts refresh both the published state and
the accepted archive, then recalculate one consistent snapshot. Transient
transport/storage failures retry up to four times with bounded backoff. The
planner/Qualtran equations and the website are unchanged.

### Recover a failed publication

Run **Publish Verified Results** (`.github/workflows/publish-results.yml`) from `main` via **Actions → Publish Verified Results → Run workflow** (`workflow_dispatch`, supplying the exact `source_run_id` and `source_run_attempt` of the completed verification run), or open the failed **Publish Verified Results** run and choose **Re-run failed
jobs** (or `gh run rerun PUBLISH_RUN_ID --repo zapatacomputing/forshor-submissions --failed`).
Run publication recovery only under an authorized maintainer account (never reuse a participant or personal test account on the submission path, and use **Restart submission** rather than a personal rerun when restarting verification).
This reruns only trusted publication; do not rerun **Policy submission**.
The source run and original attempt are fixed, and artifacts are named by both.
Once verification is archived, recovery reads the trusted receipt and accepted
files directly; it does not require the original run artifact. This matters
because rerunning a GitHub workflow can remove the artifacts of an earlier attempt.
The trusted archive is the sole source of accepted verification; a surviving artifact is never used in its place.
Recovery also works after the submission PR closes, provided its head is still
the verified commit and the branch still identifies the PR. A PR that has moved
to a newer head is superseded and skipped. GitHub API outages/rate limits fail
visibly rather than being mistaken for missing cache entries.

Verifier artifacts are retained for 90 days; publication diagnostics for 14.
Before verification is archived, its source artifact must still exist. After
archival, modern recovery does not depend on artifact retention. If a queue's 100-job waiting
limit is reached, GitHub cancels additional arrivals visibly: rerun those runs after
capacity is available. This is a bounded queue, not an unlimited intake
service. Retry exhaustion is a failed job with recovery instructions, never a
successful workflow that silently lost a result.

Local checks:

```sh
node scripts/test_report_trust.js
node --test scripts/test_publication.js scripts/test_pr_publication.js
python3 -m unittest discover -s scripts/ci -p 'test_*.py'
python -m unittest discover -s evaluation -p 'test_*.py' # pinned Qualtran environment
```

See [public participation and repository protections](PUBLIC_PARTICIPATION.md)
for fork behavior, limits, and repository protections.

### Migrate the live epoch to the pinned ForShor-Rust release

Run **Publish Verified Results** from `main` with **migrate_epoch** checked (leave `source_run_id` empty). The publisher re-keys
the board that is live at that moment to the model of `evaluation/rust_v2/forshor-rust.pin.json` on `main`, and checks every
submission, row, qubit count, T count, rank and attribution against it before writing anything. With **dry_run** checked (the
default) nothing is written and the job summary shows the parity report; uncheck it for the real migration, which moves the
pointer once. A second real run is refused because the live epoch has changed. The run queues with publications, so it never
overlaps one; the report is also kept as the `epoch-migration-*` artifact.

Before the run, the pin must name a published release: replace every field listed in the pin's `ownerPlaceholders` (the
release status and each target's `tarballSha256` and `binarySha256`) with the values of the published release, check
`edition` and `d1SourcesSha256` against the release's `PROVENANCE.json`, drop each target's `sha256Placeholder` flag and the
`ownerPlaceholders` list, and regenerate the starter pack's pin (`build_starter_pack.project_starter_pin`). The script
refuses to send while any placeholder is left, and names the epoch it moves from (`EXPECTED_LIVE_EPOCH`, the epoch of the
previous pin) and the epoch the pinned model hashes to.

```
gh workflow run publish-results.yml --repo zapatacomputing/forshor-submissions --ref main -f migrate_epoch=true -f dry_run=true
gh workflow run publish-results.yml --repo zapatacomputing/forshor-submissions --ref main -f migrate_epoch=true -f dry_run=false
```

A release that changes prices moves the board by a **re-pricing migration** instead. Its input
(`forshor.reprice-epoch-input/v2`: every live row at the pinned release's price, its panel and its submission's new record,
built from the live snapshot) is staged in the publisher first, in gzip parts (`POST /v2/migrate-epoch/stage`, operator
identity). Then run the same workflow with the input's sha256 and the live snapshot it was built from; the publisher checks
every row, submission and attribution against that snapshot before writing anything, and a dry run writes nothing:

```
gh workflow run publish-results.yml --repo zapatacomputing/forshor-submissions --ref main -f migrate_epoch=true \
  -f migrate_input_sha256=<sha256> -f migrate_legacy_snapshot=<snapshot id> -f dry_run=true
```
