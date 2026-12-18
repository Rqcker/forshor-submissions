# Hosted verification limits

The hosted check admits one active verification per GitHub account, up to six
admitted attempts in a rolling hour and twenty in a rolling day. The trusted
configuration is `scripts/ci/submission-limits.json`. Local experiments and
`./forshor check` are unrestricted. The account is the numeric GitHub identity
attributed to the verification request, not a name supplied in the policy.

The quota step appears inside the existing **Verify submission with Lean** job,
before submission checkout, dependencies or Lean setup. Over-limit attempts fail
with the limit and an expiry time, or a request to finish/cancel an active run.
Open the linked admission decision for details, then retry the verification.
An admitted attempt consumes quota even if its later mathematical check fails or
it is cancelled, with one exception: an attempt whose verification job ended
without passing the quota step (the admission arrived after the job gave up, or
the step failed or was cancelled) never started Lean and is not counted (see
"Admission failures"). A quota refusal does not consume another admission. Updating a
PR starts a new attempt; rerunning verification is also a new attempt, so a deterministic stop is not re-run unchanged. Duplicate
notifications for the same run/attempt reuse their decision.

Maintainer-only manual dispatch of the verifier remains an explicit operational
recovery path. It is recorded by GitHub and is not available to public read-only
participants. Retrying the separate publication workflow does not run Lean or
consume a new verification admission.

## Trust and concurrency

GitHub's `workflow_run: in_progress` event starts **Submission admission** from
upstream main when the verification job gets a runner. This event also occurs on
reruns. Admission jobs are serialized without cancelling earlier decisions.
They inspect only GitHub API metadata, never the PR checkout or artifacts.

Successful main-only admission workflow records are the quota ledger. GitHub's
numeric actor IDs, server timestamps, workflow ID/path, repository ID, event and
main branch bind each record. The original verification run and attempt are
rechecked. The existing PR workflow waits for that exact trusted decision; a
fork cannot replace it with a similarly named job or artifact. It reads the
trusted main control, not a copy of the control from the submission branch.

The global admission lock makes each decision see the preceding reservation.
The next decision checks whether previously admitted verifications are still
active. The four global queues, the 90-minute verification job limit,
cancellation of superseded PR commits, and separate trusted publication remain.
There are no added Google credentials, databases, mutable quota branches, keys,
or write tokens in either the verification or admission job.

GitHub outages, incomplete/overloaded API history, invalid configuration or an
unavailable decision stop work before expensive setup. History over 1,000
admission records per account/day is refused for operator review. A single
verification waits up to about 25 minutes for admission (polling every 5 s for two
minutes, then every 15 s). The admission run is started by a separate GitHub event
that can be delivered minutes late (several runs were 3 to 11 minutes late); the wait must outlast that tail. The wait
counts against the 90-minute job limit, and the Lean budget step subtracts it: the Lean stages stop at the job
deadline (see [POLICY_CI.md](POLICY_CI.md), "The job deadline"), so a long admission wait shortens the Lean budget and
never lets the job overrun. Rerunning the metadata
workflow cannot erase an earlier approval.

## Admission failures

The quota step's failure message starts with a code, `[admission:<code>]`, and
the notifier reads only that code from the step's failure annotation (the
notifier workflow has `checks: read` for this). Only `quota_hour`, `quota_day`
and `quota_active` mean the account is at a limit; they get the "submission limit
reached" comment. Every other code is the admission check failing and gets
"Not started: the admission check did not finish", which does not mention a limit:

| Code | Cause |
|---|---|
| `quota_hour`, `quota_day`, `quota_active` | the decision refused the account |
| `intake_paused`, `intake_closed` | hosted submission intake is paused or closed in `scripts/ci/intake-state.json` (not a verdict; does not consume quota) |
| `unavailable` | no decision within the wait (late or missing event; the message says whether an admission run was seen) |
| `cancelled` | the admission run ended cancelled, timed out or skipped, so no decision will come (fails at once) |
| `busy` | admission history or queue too large to check safely, or an earlier admission not settled |
| `stale` | the admission ran after the source verification had ended |
| `api_error` | GitHub's API failed (six polls in a row, or the first reads) |
| `refused` | any other stop of the admission run |

If the code cannot be read the comment says the stop is either an account limit or
a platform fault. A finished run whose job is not yet settled is read again for up
to a minute before the notifier decides.

When an account would be refused, the admission run looks up each admitted attempt
of the last day: one whose verification job ended with the quota step failed,
cancelled or skipped is given back (not counted, and not "active"). It reads only
job metadata; an attempt whose jobs cannot be read, or whose job is unfinished or
has no quota step, stays counted. Refunds are computed at the next refusal, so no
extra request is made on the normal path.

These limits bound expensive work per account. They do not stop someone from
opening PRs, creating multiple accounts, or consuming all GitHub request capacity.
Public fork approval settings and repository branch rules are separate controls.

## Operations

Change only `scripts/ci/submission-limits.json` on main to tune the three limits.
To pause, open, or close hosted submission intake (for release readback, an
incident, or challenge close) without touching quota caps, edit
`scripts/ci/intake-state.json` on `main` (`"state": "open" | "paused" | "closed"`,
with a non-empty `"reason"` when paused or closed). Do not zero
`submission-limits.json` to pause intake: non-positive limits fail closed as an
invalid configuration. A missing or malformed `intake-state.json` likewise fails
closed before checkout or Lean setup. Neither file changes
`verification_identity.py` (`INPUTS`), Lean cache keys, or the model epoch. A limit
or intake-state change affects new admissions; it never removes or reprices accepted
submissions.

Review the **Submission admission** Actions runs for decisions. The original
PR's Lean check links the exact decision and includes its refusal message.
For an incident, check source run/attempt, numeric actor and the active run links.
Do not delete admission runs during their rolling day: they are the quota ledger.
Normal workflow history retention must remain at least 24 hours.

Test with `node --test scripts/test_submission_admission.js`. Maintainer release
checks should show a fresh intentionally invalid policy being admitted, then
refused by the existing source filter before Lean setup, and a simultaneous
same-account request refused by admission. Neither request should archive or
publish a result. Always close these test PRs without merging them.
