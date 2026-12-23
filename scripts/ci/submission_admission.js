'use strict';

// All records come from this repository's main-only admission workflow. No
// participant code, artifact, commit timestamp or PR title is quota authority.
// The verify workflow's `wait` step loads this file from main but its own workflow file (and sparse-checkout list) stays frozen at the PR's base, so a pull request
// whose workflow predates github_retry.js has only this file on disk. Without the helper the calls simply are not retried, as before; the module must still load.
const fs = require('node:fs');
let retrying = client => client;
try { ({ retrying } = require('./github_retry.js')); } catch (error) { if (error.code !== 'MODULE_NOT_FOUND') throw error; }
const REPOSITORY = 'zapatacomputing/forshor-submissions';
const REPOSITORY_ID = 1432460134;
const VERIFY = '.github/workflows/table-generation-submission.yml';
const ADMISSION = '.github/workflows/submission-admission.yml';
const HOUR = 60 * 60 * 1000;
// Verification is capped at 90 minutes (timeout-minutes in table-generation-submission.yml); twice that covers every attempt still running.
const ACTIVE_WINDOW = 3 * HOUR;
const DAY = 24 * HOUR;
// The verification job and its quota step (.github/workflows/table-generation-submission.yml). scripts/ci/notify_submitters.js reads the same names.
const VERIFY_JOB = 'Verify submission with Lean';
const GATE_STEP = 'Check submission quota before setup';
// The verification job waits for the admission decision because GitHub starts the admission workflow from a separate, sometimes very late, event
// (up to 11 minutes late). 24 polls 5 s apart, then 15 s apart: about 25 minutes, 116 requests.
const WAIT_POLLS = 116;
const pollDelay = (i) => (i < 24 ? 5000 : 15000);
// Every way the admission step can stop a run has one of these codes, written as "[admission:<code>]" at the start of the failure message so a reader
// (scripts/ci/notify_submitters.js) can tell a real limit (quota_*) or paused/closed intake (intake_*) from a platform fault without parsing prose.
const CODES = ['quota_hour', 'quota_day', 'quota_active', 'intake_paused', 'intake_closed', 'unavailable', 'cancelled', 'busy', 'stale', 'api_error', 'refused'];
const INTAKE_STATES = new Set(['open', 'paused', 'closed']);
const WINDOWING_INTAKE_STATES = new Set(['open', 'closed']);
const RUST_INTAKE_STATES = new Set(['staged', 'open', 'closed']);
const LEGACY_COMPAT_STATES = new Set(['open', 'deprecated', 'closed']);
const INTAKE_KEYS = new Set(['state', 'reason', 'updatedAt', 'windowingIntake', 'rustIntake', 'legacyLeanCompat']);
const coded = (code, message) => Object.assign(new Error(`[admission:${code}] ${message}`), { code });
const keyOf = (id, attempt) => `${id}:${attempt}`;
const positive = (n) => Number.isSafeInteger(n) && n > 0;
const time = (s) => { const n = Date.parse(s); if (!Number.isFinite(n)) throw new Error('Missing GitHub server timestamp'); return n; };

function intakeStateOf(value) {
  if (!value || typeof value !== 'object' || Array.isArray(value)) {
    throw new Error('Invalid submission intake state; refusing expensive work');
  }
  const keys = Object.keys(value);
  if (!keys.includes('state') || !keys.includes('reason')
      || keys.some((k) => !INTAKE_KEYS.has(k))
      || !INTAKE_STATES.has(value.state)
      || typeof value.reason !== 'string' || value.reason.length > 500
      || (value.state !== 'open' && !value.reason.trim())
      || (value.updatedAt !== undefined && value.updatedAt !== null
          && (typeof value.updatedAt !== 'string' || !Number.isFinite(Date.parse(value.updatedAt))))
      || (value.windowingIntake !== undefined && !WINDOWING_INTAKE_STATES.has(value.windowingIntake))
      || (value.rustIntake !== undefined && !RUST_INTAKE_STATES.has(value.rustIntake))
      || (value.legacyLeanCompat !== undefined && !LEGACY_COMPAT_STATES.has(value.legacyLeanCompat))) {
    throw new Error('Invalid submission intake state; refusing expensive work');
  }
  const result = { state: value.state, reason: value.reason.trim(), updatedAt: value.updatedAt ?? null };
  if (value.windowingIntake !== undefined) result.windowingIntake = value.windowingIntake;
  if (value.rustIntake !== undefined) result.rustIntake = value.rustIntake;
  if (value.legacyLeanCompat !== undefined) result.legacyLeanCompat = value.legacyLeanCompat;
  return result;
}

function readIntakeState(filePath) {
  try {
    return intakeStateOf(JSON.parse(fs.readFileSync(filePath, 'utf8')));
  } catch (error) {
    throw coded('refused', `Invalid or missing submission intake state (${filePath}): ${error.message}`);
  }
}

function intakeStopReason(intake) {
  const label = intake.state === 'paused' ? 'paused' : 'closed';
  return `Hosted submission intake is ${label}: ${intake.reason} This is not a verdict on your policy and does not consume submission quota. Local checks remain unrestricted.`;
}

function limitsOf(value) {
  if (!value || Object.keys(value).sort().join(',') !== 'active,perDay,perHour'
      || ![value.active, value.perHour, value.perDay].every(positive)
      || value.active > 4 || value.perDay < value.perHour || value.perDay > 100) {
    throw new Error('Invalid submission admission limits; refusing expensive work');
  }
  return value;
}

function recordOf(run, workflowId, accountId) {
  const match = /^admission:([1-9][0-9]*):([1-9][0-9]*)$/.exec(run.display_title || '');
  if (!match || run.workflow_id !== workflowId || run.path !== ADMISSION || run.event !== 'workflow_run'
      || run.head_branch !== 'main' || run.actor?.id !== accountId || run.repository?.id !== REPOSITORY_ID) return null;
  const sourceId = Number(match[1]), attempt = Number(match[2]);
  if (!positive(sourceId) || !positive(attempt)) return null;
  return { key: keyOf(sourceId, attempt), sourceId, attempt, at: time(run.created_at), admissionId: run.id };
}

function decision(records, active, limits, now) {
  const unique = new Map();
  for (const r of records) {
    if (r.at > now + 60_000) throw new Error('Admission record has a future timestamp');
    if (!unique.has(r.key) || unique.get(r.key).at > r.at) unique.set(r.key, r);
  }
  const recent = [...unique.values()].filter((r) => r.at > now - DAY);
  for (const [window, count, cap] of [
    ['hour', recent.filter((r) => r.at > now - HOUR).length, limits.perHour],
    ['day', recent.length, limits.perDay],
  ]) {
    if (count >= cap) {
      const relevant = recent.filter((r) => window === 'day' || r.at > now - HOUR).sort((a, b) => a.at - b.at);
      const retryAt = new Date(relevant[count - cap].at + (window === 'day' ? DAY : HOUR)).toISOString();
      return { allowed: false, code: `quota_${window}`, reason: `This GitHub account has reached ${cap} admitted verification attempts per rolling ${window}. Retry after ${retryAt}. Local checks remain unrestricted.`, retryAt };
    }
  }
  if (active.length >= limits.active) {
    return { allowed: false, code: 'quota_active', reason: `This GitHub account already has ${active.length} active verification(s); the limit is ${limits.active}. Wait for it to finish or cancel the older run, then retry.`, active };
  }
  return { allowed: true, reason: 'Submission admitted before dependency setup and Lean compilation.' };
}

// The paths whose contents decide a verdict: scripts/ci/verification_identity.py INPUTS, transcribed (scripts/test_submission_admission.js checks
// the two lists are equal). A pull request is verified by the verifier of its BASE commit, so a base whose inputs differ from main's would
// be checked under rules main no longer uses: it is refused before any work starts, and the participant updates the branch to main.
const VERIFICATION_INPUTS = ['TableGeneration', 'TableGeneration.lean', 'scripts/verifier.py', 'scripts/leaderboard.py',
  'scripts/ci/export_benchmark_config.py', 'leaderboard/config.json', 'lakefile.lean', 'lake-manifest.json', 'lean-toolchain',
  'scripts/policy_verifier.py', 'scripts/rust_verifier.py', 'scripts/trusted', 'scripts/check_banded_policy.py', 'scripts/check_ptp_policy.py', 'scripts/exact_width.py',
  'scripts/ptp_exact_width.py', 'scripts/memcap.py', 'scripts/tree_copy.py', 'scripts/PTPPolicyReport.lean', 'scripts/BandedPolicyReport.lean',
  'scripts/policy_json_to_lean.py', 'scripts/ptp_policy_json_to_lean.py', 'scripts/ci/policy_source.py', 'evaluation/policy-trees.json',
  'evaluation/intake_v2.py', 'evaluation/starter/pack/harness/policy_options.py', 'evaluation/harness', 'evaluation/export_v2',
  'evaluation/export_v2/data/synthesis', 'evaluation/engine', 'evaluation/tree_route', 'evaluation/rust_v2'];
const STALE_BASE = 'This pull request is based on an earlier main whose verification rules have since changed. Update your branch to the '
  + 'current main (merge or rebase onto it) and push again, or open a new submission pull request from the current main.';

/** The git object id of every verification input at `sha` (null when absent): equal ids mean equal `git ls-tree -r` entries. */
async function inputsAt(github, repo, sha) {
  const listings = new Map();
  const list = async (treeSha) => {
    if (!listings.has(treeSha)) listings.set(treeSha, (await github.rest.git.getTree({ ...repo, tree_sha: treeSha })).data.tree);
    return listings.get(treeSha);
  };
  const { data: commit } = await github.rest.git.getCommit({ ...repo, commit_sha: sha });
  const out = {};
  for (const path of VERIFICATION_INPUTS) {
    let node = { type: 'tree', sha: commit.tree.sha, mode: '040000' };
    for (const part of path.split('/')) {
      node = node && node.type === 'tree' ? (await list(node.sha)).find((e) => e.path === part) || null : null;
    }
    out[path] = node ? `${node.mode} ${node.sha}` : null;
  }
  return out;
}

/** Refuse (code `stale`) a pull request whose base differs from main in any verification input. */
async function requireCurrentBase(github, repo, base) {
  let changed;
  try {
    const main = (await github.rest.repos.getBranch({ ...repo, branch: 'main' })).data.commit.sha;
    if (main === base) return;
    const [before, after] = [await inputsAt(github, repo, base), await inputsAt(github, repo, main)];
    changed = VERIFICATION_INPUTS.filter((p) => before[p] !== after[p]);
  } catch (error) {
    throw coded('api_error', `GitHub's API failed while comparing this pull request's base with main: ${error.message}`);
  }
  if (changed.length) throw coded('stale', STALE_BASE);
}

function repositoryOf(context) {
  if (`${context.repo.owner}/${context.repo.repo}` !== REPOSITORY || context.payload.repository?.id !== REPOSITORY_ID) {
    throw new Error('Admission is only valid in the company submission repository');
  }
  return context.repo;
}

async function history(github, repo, workflowId, account, now) {
  const runs = [];
  for (let page = 1; page <= 10; page++) {
    const response = await github.rest.actions.listWorkflowRuns({ ...repo, workflow_id: workflowId,
      actor: account.login, event: 'workflow_run', created: `>=${new Date(now - DAY).toISOString()}`, per_page: 100, page });
    if (response.data.total_count >= 1000) throw coded('busy', 'Admission history is too busy to verify safely; retry later');
    runs.push(...response.data.workflow_runs);
    if (response.data.workflow_runs.length < 100) return runs;
  }
  throw coded('busy', 'Admission history pagination limit reached; refusing expensive work');
}

async function approvedRecords(github, repo, runs, workflowId, accountId, currentId) {
  const records = [];
  for (const run of runs) {
    if (run.id === currentId) continue;
    const record = recordOf(run, workflowId, accountId);
    if (!record) continue;
    // A workflow rerun must not erase an earlier successful admission. Only
    // maintainers can rerun this main-only workflow, but preserve its evidence.
    if (run.status === 'completed' && run.conclusion === 'success') records.push(record);
    else if ((run.run_attempt || 1) === 1 && run.status === 'in_progress') {
      // The global workflow lock has passed to us, so this is an older API
      // view. A fresh read resolves it; uncertain state is refused.
      const fresh = (await github.rest.actions.getWorkflowRun({ ...repo, run_id: run.id })).data;
      if (fresh.status !== 'completed') throw coded('busy', 'An earlier admission is not settled; retry later');
      if (fresh.conclusion === 'success') records.push(record);
    }
    if ((run.run_attempt || 1) > 1) {
      if (run.run_attempt > 20) throw new Error('Admission audit requires operator review after repeated metadata retries');
      for (let attempt = 1; attempt <= run.run_attempt; attempt++) {
        const prior = (await github.rest.actions.getWorkflowRunAttempt({ ...repo, run_id: run.id, attempt_number: attempt })).data;
        if (prior.status === 'completed' && prior.conclusion === 'success') records.push(record);
      }
    }
  }
  return records;
}

/** A stop that is not already coded (an identity mismatch, a GitHub API error, invalid limits) still carries a code, so a reader never has to guess. */
async function admit(args) {
  try {
    return await decide(args);
  } catch (error) {
    if (!/^\[admission:/.test(String(error?.message))) {
      const code = Number.isInteger(error?.status) ? 'api_error' : 'refused';
      error.message = `[admission:${code}] ${error?.message}`;
    }
    throw error;
  }
}

/**
 * Did an earlier attempt's verification job end without getting past the quota step? Such an attempt never started Lean, so it produced no
 * verification. False (so the attempt stays counted) when the jobs are unreadable or not settled, or when the workflow has no quota step to judge by.
 */
async function neverVerified(github, repo, runId, attempt) {
  const jobs = (await github.rest.actions.listJobsForWorkflowRunAttempt({ ...repo, run_id: runId, attempt_number: attempt, per_page: 100 })).data.jobs;
  const job = jobs.find((j) => j.name === VERIFY_JOB);
  if (!job || job.status !== 'completed' || !Array.isArray(job.steps)) return false;
  const gate = job.steps.find((s) => s.name === GATE_STEP);
  return Boolean(gate && gate.status === 'completed' && gate.conclusion && gate.conclusion !== 'success');
}

/**
 * Called only when the account would be refused: the keys of admitted attempts that never passed the quota step (a late admission that arrived after
 * the verification gave up, a cancelled or failed gate). They are given back. Anything unreadable stays charged, so a refund rests on evidence and a
 * missing answer can only keep a limit, never lift one.
 */
async function refund(github, repo, records, now) {
  const refunded = new Set();
  for (const r of new Map(records.filter((r) => r.at > now - DAY).map((r) => [r.key, r])).values()) {
    try {
      if (await neverVerified(github, repo, r.sourceId, r.attempt)) refunded.add(r.key);
    } catch { /* unreadable: the attempt stays charged */ }
  }
  return refunded;
}

async function decide({ github: client, context, core, limits, intake, now = Date.now() }) {
  const github = retrying(client, core);
  const repo = repositoryOf(context);
  if (context.eventName !== 'workflow_run' || context.ref !== 'refs/heads/main') throw new Error('Admission must run trusted main code');
  limits = limitsOf(limits);
  intake = intakeStateOf(intake);
  if (intake.state !== 'open') {
    const code = `intake_${intake.state}`;
    const reason = intakeStopReason(intake);
    await core.summary.addHeading('Submission admission').addRaw(`${reason}\n`).write();
    core.setFailed(`[admission:${code}] ${reason}`);
    return { allowed: false, code, reason, state: intake.state };
  }
  const event = context.payload.workflow_run;
  if (!positive(event?.id) || !positive(event?.run_attempt)) throw new Error('Missing source attempt');
  const source = (await github.rest.actions.getWorkflowRun({ ...repo, run_id: event.id })).data;
  const verifyId = (await github.rest.actions.getWorkflow({ ...repo, workflow_id: 'table-generation-submission.yml' })).data.id;
  const gateId = (await github.rest.actions.getWorkflow({ ...repo, workflow_id: 'submission-admission.yml' })).data.id;
  const current = (await github.rest.actions.getWorkflowRun({ ...repo, run_id: context.runId })).data;
  if (source.repository?.id !== REPOSITORY_ID || source.workflow_id !== verifyId || source.path !== VERIFY
      || source.event !== 'pull_request' || source.run_attempt !== event.run_attempt || source.head_sha !== event.head_sha
      || source.status !== 'in_progress') throw coded('stale', 'Source verification is stale, inactive or not the expected PR workflow');
  const account = current.actor;
  if (!positive(account?.id) || ![source.actor?.id, source.triggering_actor?.id].includes(account.id)
      || !recordOf(current, gateId, account.id)) throw new Error('GitHub account or admission workflow identity does not match');
  const runs = await history(github, repo, gateId, account, now);
  const records = await approvedRecords(github, repo, runs, gateId, account.id, current.id);
  const key = keyOf(source.id, source.run_attempt);
  if (records.some((r) => r.key === key)) {
    core.notice('This exact verification attempt was already admitted; duplicate event does not consume quota.');
    return { allowed: true, duplicate: true };
  }
  const active = [];
  // Verification is capped at 90 minutes and admission starts only after its
  // runner starts. Three hours conservatively cover every active attempt,
  // without spending API calls on a day's completed mathematical checks.
  for (const r of new Map(records.filter((r) => r.at > now - ACTIVE_WINDOW).map((r) => [r.key, r])).values()) {
    if (r.sourceId === source.id) continue;
    const other = (await github.rest.actions.getWorkflowRun({ ...repo, run_id: r.sourceId })).data;
    if (other.status === 'in_progress' && other.run_attempt === r.attempt) active.push({ url: other.html_url, key: r.key });
  }
  let result = decision(records, active.map((a) => a.url), limits, now);
  let refunds = 0;
  if (!result.allowed) {
    const refunded = await refund(github, repo, records, now);
    if (refunded.size) {
      const second = decision(records.filter((r) => !refunded.has(r.key)), active.filter((a) => !refunded.has(a.key)).map((a) => a.url), limits, now);
      if (second.allowed) { result = second; refunds = refunded.size; }
    }
  }
  const refundNote = refunds ? `\n\n${refunds} earlier admitted attempt(s) of this account ended before verification started (they never passed the quota step) and were not counted.` : '';
  await core.summary.addHeading('Submission admission').addRaw(`${result.reason}${refundNote}\n\nAccount: ${account.login} (${account.id}). Limits: ${limits.active} active, ${limits.perHour}/hour, ${limits.perDay}/day.\n`).write();
  if (!result.allowed) core.setFailed(`[admission:${result.code}] ${result.reason}`);
  else core.notice(result.reason);
  return result;
}

async function refusal(github, repo, run) {
  // Read only GitHub-owned annotations belonging to the verified main workflow.
  const jobs = (await github.rest.actions.listJobsForWorkflowRun({ ...repo, run_id: run.id, per_page: 20 })).data.jobs;
  for (const job of jobs.filter((j) => j.conclusion === 'failure')) {
    if (!job.check_run_url?.startsWith(`https://api.github.com/repos/${REPOSITORY}/check-runs/`)) continue;
    const id = Number(job.check_run_url.split('/').at(-1));
    if (!positive(id)) continue;
    const annotations = (await github.rest.checks.listAnnotations({ ...repo, check_run_id: id, per_page: 10 })).data;
    const error = annotations.find((a) => a.annotation_level === 'failure');
    if (error) return error.message.slice(0, 1500);
  }
  return '[admission:refused] The trusted admission check did not approve this attempt.';
}

/** Three tries for a read the step cannot proceed without; the polling loop below is its own retry. */
async function retried(call, sleep, tries = 3) {
  for (let i = 1; ; i++) {
    try { return await call(); } catch (error) { if (i >= tries) throw error; await sleep(1000 * 2 ** (i - 1)); }
  }
}

async function wait(args) {
  const { github: client, context, core, attempt, sleep = (ms) => new Promise((r) => setTimeout(r, ms)), tries = WAIT_POLLS } = args;
  const github = retrying(client, core);
  const repo = repositoryOf(context);
  if (context.eventName !== 'pull_request' || !positive(context.runId) || !positive(attempt)) throw new Error('Expected the original PR verification attempt');
  if (Object.prototype.hasOwnProperty.call(args, 'intake')) {
    let state;
    try { state = intakeStateOf(args.intake); } catch (error) { throw coded('refused', error.message); }
    if (state.state !== 'open') {
      const code = `intake_${state.state}`;
      const reason = intakeStopReason(state);
      await core.summary.addHeading('Submission intake').addRaw(`${reason}\n`).write();
      throw coded(code, reason);
    }
  }
  const base = context.payload?.pull_request?.base?.sha;
  if (base !== undefined) {
    if (!/^[a-f0-9]{40}$/.test(base)) throw coded('refused', 'Invalid pull request base commit');
    await requireCurrentBase(github, repo, base);
  }
  let workflowId, source;
  try {
    workflowId = (await retried(() => github.rest.actions.getWorkflow({ ...repo, workflow_id: 'submission-admission.yml' }), sleep)).data.id;
    source = (await retried(() => github.rest.actions.getWorkflowRun({ ...repo, run_id: context.runId }), sleep)).data;
  } catch (error) {
    throw coded('api_error', `GitHub's API failed before the admission decision could be read: ${error.message}`);
  }
  const key = keyOf(context.runId, attempt);
  const since = new Date(time(source.run_started_at) - 60_000).toISOString();
  let seen = null, waited = 0, failures = 0;
  for (let i = 0; i < tries; i++) {
    let response = null;
    try {
      response = await github.rest.actions.listWorkflowRuns({ ...repo, workflow_id: workflowId, event: 'workflow_run',
        created: `>=${since}`, per_page: 100 });
      failures = 0;
    } catch (error) {
      // A transient API error is one lost poll, not a lost verification; a run of them is an API outage.
      if (++failures >= 6) throw coded('api_error', `GitHub's API kept failing while waiting for the admission decision: ${error.message}`);
    }
    if (response) {
      if (response.data.total_count > 100) throw coded('busy', 'Admission queue is too busy to verify safely; retry later');
      const matches = response.data.workflow_runs.filter((run) => {
        const record = recordOf(run, workflowId, run.actor?.id);
        return record?.key === key && [source.actor?.id, source.triggering_actor?.id].includes(run.actor?.id);
      });
      const success = matches.find((r) => r.status === 'completed' && r.conclusion === 'success');
      if (success) {
        core.notice(`Submission quota approved: ${success.html_url}`);
        await core.summary.addHeading('Submission quota').addRaw(`Approved before Lean setup after ${waited / 1000} s. [Admission decision](${success.html_url}).\n`).write();
        return;
      }
      const failed = matches.find((r) => r.status === 'completed' && r.conclusion === 'failure');
      if (failed) {
        const text = await refusal(github, repo, failed).catch(() => '[admission:refused] The admission check refused this attempt; its reason could not be read.');
        throw new Error(`${/^\[admission:/.test(text) ? '' : '[admission:refused] '}${text} Admission details: ${failed.html_url}`);
      }
      // Cancelled, timed out or skipped: no decision will ever come from that run, and nothing re-runs it. Waiting on is pointless.
      const ended = matches.find((r) => r.status === 'completed');
      if (ended) throw coded('cancelled', `The admission run ended ${ended.conclusion} without a decision. Admission details: ${ended.html_url}`);
      seen = matches[0] || seen;
    }
    if (i + 1 < tries) { const ms = pollDelay(i); await sleep(ms); waited += ms; }
  }
  throw coded('unavailable', `Admission decision is unavailable after ${Math.round(waited / 1000)} s; stopped before Lean setup. ${seen
    ? `The admission run was seen but had not finished (${seen.status}): ${seen.html_url}.`
    : 'No admission run was created for this attempt (GitHub delivers the event that starts it late or not at all in some incidents).'} Retry the verification later.`);
}

module.exports = { admit, wait, requireCurrentBase, VERIFICATION_INPUTS, STALE_BASE, decision, limitsOf, intakeStateOf, readIntakeState, recordOf, REPOSITORY_ID, VERIFY, ADMISSION, CODES, INTAKE_STATES, GATE_STEP, VERIFY_JOB, WAIT_POLLS };
