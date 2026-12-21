'use strict';
const assert = require('node:assert/strict');
const { test } = require('node:test');
const { readFileSync, mkdtempSync, writeFileSync, rmSync } = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const { execFileSync } = require('node:child_process');
const { admit, wait, decision, limitsOf, intakeStateOf, readIntakeState, recordOf, REPOSITORY_ID, VERIFY, ADMISSION } = require('./ci/submission_admission.js');
const NOW = Date.parse('2026-11-15T18:00:00Z');
const HOUR = 3600_000, DAY = HOUR * 24;
const LIMITS = { active: 1, perHour: 6, perDay: 20 };
const OPEN = { state: 'open', reason: '', updatedAt: null };
const PAUSED = { state: 'paused', reason: 'Hosted intake is paused for release readback.', updatedAt: '2026-12-18T12:00:00Z' };
const CLOSED = { state: 'closed', reason: 'Challenge intake window has closed.', updatedAt: '2027-01-01T04:59:00Z' };
const account = { id: 111, login: 'participant' };
const stamp = (n) => new Date(n).toISOString();

function record(sourceId, at = NOW - 1000, overrides = {}) {
  return { id: 900 + sourceId, workflow_id: 200, path: ADMISSION, event: 'workflow_run', head_branch: 'main',
    actor: account, repository: { id: REPOSITORY_ID }, display_title: `admission:${sourceId}:1`,
    created_at: stamp(at), run_attempt: 1, status: 'completed', conclusion: 'success',
    html_url: `https://github.com/zapatacomputing/forshor-submissions/actions/runs/${900 + sourceId}`, ...overrides };
}

function rig() {
  const source = { id: 10, workflow_id: 100, path: VERIFY, event: 'pull_request', head_sha: 'a'.repeat(40),
    actor: account, triggering_actor: account, repository: { id: REPOSITORY_ID }, run_attempt: 1,
    status: 'in_progress', run_started_at: stamp(NOW - 5000), html_url: 'https://github.com/source/10' };
  const current = record(10, NOW, { id: 1000, status: 'in_progress', conclusion: null });
  const runs = [current];
  const byId = new Map([[10, source], [1000, current]]);
  const failed = [], messages = [];
  const summary = { addHeading() { return this; }, addRaw() { return this; }, async write() {} };
  const core = { summary, notice: (message) => messages.push(message), setFailed: (message) => failed.push(message) };
  const context = { repo: { owner: 'zapatacomputing', repo: 'forshor-submissions' },
    payload: { repository: { id: REPOSITORY_ID }, workflow_run: { id: 10, run_attempt: 1, head_sha: source.head_sha } },
    eventName: 'workflow_run', ref: 'refs/heads/main', runId: 1000 };
  const github = { rest: { actions: {
    getWorkflow: async ({ workflow_id }) => ({ data: { id: workflow_id === 'submission-admission.yml' ? 200 : 100 } }),
    getWorkflowRun: async ({ run_id }) => { assert.ok(byId.has(run_id), `Unexpected run ${run_id}`); return { data: byId.get(run_id) }; },
    listWorkflowRuns: async () => ({ data: { total_count: runs.length, workflow_runs: runs } }),
    listJobsForWorkflowRun: async () => ({ data: { jobs: [{ conclusion: 'failure', check_run_url: 'https://api.github.com/repos/zapatacomputing/forshor-submissions/check-runs/123' }] } }),
  }, checks: { listAnnotations: async () => ({ data: [{ annotation_level: 'failure', message: 'Six attempts/hour: retry after 19:00 UTC.' }] }) } } };
  const call = (limits = LIMITS, intake = OPEN) => admit({ github, context, core, limits, intake, now: NOW });
  return { source, current, runs, byId, core, context, github, failed, messages, call };
}

test('hour/day windows use GitHub timestamps, deduplicate events, and say when to retry', () => {
  const recent = Array.from({ length: 6 }, (_, i) => ({ key: String(i), at: NOW - (i + 1) * 1000 }));
  assert.equal(decision(recent.slice(0, 5), [], LIMITS, NOW).allowed, true);
  assert.equal(decision([...recent, recent[0]], [], LIMITS, NOW).retryAt, stamp(NOW + HOUR - 6000));
  assert.equal(decision([{ key: 'boundary', at: NOW - HOUR }], [], { ...LIMITS, perHour: 1 }, NOW).allowed, true);
  const daily = Array.from({ length: 20 }, (_, i) => ({ key: String(i), at: NOW - HOUR * 2 - i * 1000 }));
  assert.match(decision(daily, [], LIMITS, NOW).reason, /20.*rolling day/);
  assert.equal(decision([{ key: 'old', at: NOW - DAY }], [], LIMITS, NOW).allowed, true);
});

test('one active account is refused while other configured limits remain adjustable', () => {
  assert.equal(decision([], ['https://github.com/active'], LIMITS, NOW).allowed, false);
  assert.equal(decision([], ['https://github.com/active'], { ...LIMITS, active: 2 }, NOW).allowed, true);
  for (const bad of [{ active: 0, perHour: 6, perDay: 20 }, { ...LIMITS, extra: true }, { ...LIMITS, perDay: 2 }]) assert.throws(() => limitsOf(bad));
  assert.throws(() => decision([{ key: 'future', at: NOW + HOUR }], [], LIMITS, NOW));
});

test('participant/fork workflows and fabricated names are never accepted as quota records', () => {
  const good = record(1);
  assert.equal(recordOf(good, 200, 111).key, '1:1');
  for (const change of [{ event: 'pull_request' }, { head_branch: 'participant-branch' }, { workflow_id: 999 },
    { repository: { id: 42 } }, { actor: { id: 222 } }, { display_title: 'any participant PR title' }]) {
    assert.equal(recordOf({ ...good, ...change }, 200, 111), null);
  }
});

test('only trusted main and the exact current source attempt can admit work', async () => {
  const r = rig();
  assert.equal((await r.call()).allowed, true);
  assert.equal(r.failed.length, 0);
  for (const change of [{ eventName: 'pull_request' }, { ref: 'refs/pull/1/merge' }]) {
    await assert.rejects(admit({ github: r.github, core: r.core, context: { ...r.context, ...change }, limits: LIMITS, intake: OPEN, now: NOW }), /trusted main/);
  }
  for (const change of [{ run_attempt: 2 }, { status: 'completed' }, { head_sha: 'b'.repeat(40) }, { workflow_id: 999 }]) {
    const x = rig(); Object.assign(x.source, change);
    await assert.rejects(x.call(), /stale, inactive|expected PR/);
  }
});

test('serial admission reserves one account; completion releases it and denied requests do not count', async () => {
  const r = rig();
  r.runs.push(record(11));
  r.byId.set(11, { status: 'in_progress', run_attempt: 1, html_url: 'https://github.com/active/11' });
  assert.equal((await r.call()).allowed, false);
  assert.match(r.failed[0], /already has 1 active/);
  r.byId.get(11).status = 'completed';
  r.runs.push(record(12, NOW - 500, { conclusion: 'failure' }));
  assert.equal((await r.call()).allowed, true);
});

test('duplicate callbacks reuse the same admission; root reruns are separate attempts', async () => {
  const r = rig(); r.runs.push(record(10));
  assert.equal((await r.call()).duplicate, true);
  r.source.run_attempt = 2;
  r.context.payload.workflow_run.run_attempt = 2;
  r.current.display_title = 'admission:10:2';
  const result = await r.call({ active: 1, perHour: 1, perDay: 20 });
  assert.equal(result.allowed, false);
  assert.match(result.reason, /rolling hour/);
});

test('rerunning a failed metadata workflow cannot erase an earlier approved decision', async () => {
  const r = rig();
  r.runs.push(record(11, NOW - 1000, { run_attempt: 2, conclusion: 'failure' }));
  r.byId.set(11, { status: 'completed', run_attempt: 1 });
  r.github.rest.actions.getWorkflowRunAttempt = async ({ attempt_number }) => ({ data: { status: 'completed', conclusion: attempt_number === 1 ? 'success' : 'failure' } });
  assert.equal((await r.call({ active: 1, perHour: 1, perDay: 20 })).allowed, false);
});

test('completed older admissions still count for the day without requiring source lookups for active work', async () => {
  const r = rig();
  r.runs.push(record(999, NOW - HOUR * 4));
  // No source lookup exists for 999. It cannot still be active after the
  // verifier's 90-minute deadline (the active window is twice that), but its admitted attempt remains charged.
  assert.equal((await r.call()).allowed, true);
});

test('unavailable/incomplete history fails closed rather than silently becoming an empty counter', async () => {
  const r = rig();
  r.github.rest.actions.listWorkflowRuns = async () => { throw new Error('GitHub unavailable'); };
  await assert.rejects(r.call(), /unavailable/);
  r.github.rest.actions.listWorkflowRuns = async () => ({ data: { total_count: 1000, workflow_runs: [] } });
  await assert.rejects(r.call(), /too busy/);
});

test('the PR step waits for a trusted completed approval and copies a clear refusal reason', async () => {
  const r = rig();
  const ctx = { ...r.context, eventName: 'pull_request', runId: 10 };
  r.current.status = 'completed'; r.current.conclusion = 'success';
  await wait({ github: r.github, context: ctx, core: r.core, attempt: 1, tries: 1, sleep: async () => {} });
  r.current.conclusion = 'failure';
  await assert.rejects(wait({ github: r.github, context: ctx, core: r.core, attempt: 1, tries: 1, sleep: async () => {} }), /Six attempts\/hour.*Admission details/);
  r.current.event = 'pull_request';
  await assert.rejects(wait({ github: r.github, context: ctx, core: r.core, attempt: 1, tries: 1, sleep: async () => {} }), /unavailable/);
});

test('the integration preserves read-only verification, global slots and PR cancellation before dependency setup', () => {
  const workflow = readFileSync('.github/workflows/table-generation-submission.yml', 'utf8');
  const gate = readFileSync('.github/workflows/submission-admission.yml', 'utf8');
  assert.ok(workflow.indexOf('Check submission quota before setup') < workflow.indexOf('Install Lean'));
  assert.ok(workflow.includes('forshor-verification-') && workflow.includes('timeout-minutes: 90'));
  assert.ok(workflow.includes('cancel-in-progress: true'));
  assert.equal(/(?:contents|actions|checks|id-token): write/.test(workflow + gate), false);
  assert.equal((workflow + gate).includes('pull_request_target'), false);
  assert.ok(gate.includes('ref: main') && gate.includes('group: forshor-submission-admission') && gate.includes('cancel-in-progress: false'));
});

// ---- Admission failures (docs/SUBMISSION_LIMITS.md): the handshake race, typed stops, refunds
// assert.rejects(promise, /^.../) would test "Error: <message>"; the message itself is what a reader sees.
const rejectsWith = (promise, pattern) => assert.rejects(promise, (error) => { assert.match(error.message, pattern); return true; });
const prWait = (r, options = {}) => wait({ github: r.github, core: r.core, context: { ...r.context, eventName: 'pull_request', runId: 10 }, attempt: 1, ...options });
// A fake clock: the admission run appears in the listing only after `appearsAfterMs` of waiting.
function lagging(r, appearsAfterMs, finish = {}) {
  let clock = 0, polls = 0;
  const admission = { ...record(10, NOW, { id: 1000, status: 'completed', conclusion: 'success' }), ...finish };
  r.runs.length = 0;
  r.github.rest.actions.listWorkflowRuns = async () => { polls++; return { data: { total_count: 1, workflow_runs: clock >= appearsAfterMs ? [admission] : [] } }; };
  return { sleep: async (ms) => { clock += ms; }, clockMs: () => clock, polls: () => polls };
}

test('an admission event delivered 656 s late (and 11 minutes late) is still approved', async () => {
  for (const lateMs of [170_000, 215_000, 656_000, 11 * 60_000]) {
    const r = rig(), t = lagging(r, lateMs);
    await prWait(r, { sleep: t.sleep });
    assert.ok(t.clockMs() >= lateMs && t.clockMs() < lateMs + 15_000, `approved soon after the event: ${t.clockMs()}`);
  }
});

test('with no admission at all the step stops with the unavailable code after about 25 minutes and no more than 120 requests', async () => {
  const r = rig(), t = lagging(r, Infinity);
  await assert.rejects(prWait(r, { sleep: t.sleep }), (error) => {
    assert.match(error.message, /^\[admission:unavailable\] Admission decision is unavailable after \d+ s/);
    assert.match(error.message, /No admission run was created for this attempt/);
    assert.equal(error.code, 'unavailable');
    return true;
  });
  assert.ok(t.clockMs() >= 1_400_000 && t.clockMs() <= 1_600_000, `waited ${t.clockMs()} ms`);
  assert.ok(t.polls() <= 120, `${t.polls()} polls`);
});

test('an admission run seen but never finished is named in the unavailable message', async () => {
  const r = rig(), t = lagging(r, 0, { status: 'in_progress', conclusion: null });
  await assert.rejects(prWait(r, { sleep: t.sleep, tries: 3 }), /\[admission:unavailable\].*seen but had not finished \(in_progress\): https:\/\/github\.com\//);
});

test('an admission run that ended cancelled (steps passed or not) fails at once with the cancelled code instead of polling to the deadline', async () => {
  for (const conclusion of ['cancelled', 'timed_out', 'skipped']) {
    const r = rig(), t = lagging(r, 0, { conclusion });
    await rejectsWith(prWait(r, { sleep: t.sleep }), /^\[admission:cancelled\] The admission run ended .* without a decision/);
    assert.equal(t.polls(), 1, conclusion);
  }
});

test('transient API errors while polling cost one poll each; a long run of them is the api_error code', async () => {
  const r = rig(), t = lagging(r, 0);
  const real = r.github.rest.actions.listWorkflowRuns;
  let failures = 3;
  r.github.rest.actions.listWorkflowRuns = async (args) => { if (failures-- > 0) throw new Error('502 Bad Gateway'); return real(args); };
  await prWait(r, { sleep: t.sleep });
  r.github.rest.actions.listWorkflowRuns = async () => { throw new Error('502 Bad Gateway'); };
  await rejectsWith(prWait(r, { sleep: t.sleep }), /^\[admission:api_error\] .*kept failing.*502 Bad Gateway/);
  r.github.rest.actions.getWorkflowRun = async () => { throw new Error('ECONNRESET'); };
  await rejectsWith(prWait(r, { sleep: t.sleep }), /^\[admission:api_error\] .*before the admission decision could be read.*ECONNRESET/);
});

test('every admission stop carries a code: refusals, busy history, stale source, API errors and anything else', async () => {
  const quota = rig();
  quota.runs.push(...Array.from({ length: 6 }, (_, i) => record(20 + i, NOW - 1000 * (i + 1))));
  for (let i = 0; i < 6; i++) quota.byId.set(20 + i, { status: 'completed', run_attempt: 1, html_url: 'https://github.com/s' });
  quota.github.rest.actions.getWorkflowRunAttempt = async () => ({ data: { status: 'completed', conclusion: 'success' } });
  assert.equal((await quota.call()).code, 'quota_hour');
  assert.match(quota.failed[0], /^\[admission:quota_hour\] This GitHub account has reached 6 admitted/);
  const active = rig(); active.runs.push(record(11)); active.byId.set(11, { status: 'in_progress', run_attempt: 1, html_url: 'https://github.com/active/11' });
  assert.equal((await active.call()).code, 'quota_active');
  assert.match(active.failed[0], /^\[admission:quota_active\]/);
  assert.equal(decision(Array.from({ length: 20 }, (_, i) => ({ key: String(i), at: NOW - 2 * HOUR - i * 1000 })), [], LIMITS, NOW).code, 'quota_day');

  const stale = rig(); stale.source.status = 'completed';
  await rejectsWith(stale.call(), /^\[admission:stale\]/);
  const busy = rig(); busy.github.rest.actions.listWorkflowRuns = async () => ({ data: { total_count: 1000, workflow_runs: [] } });
  await rejectsWith(busy.call(), /^\[admission:busy\]/);
  const api = rig(); api.github.rest.actions.listWorkflowRuns = async () => { throw Object.assign(new Error('Server Error'), { status: 502 }); };
  await rejectsWith(api.call(), /^\[admission:api_error\] Server Error/);
  const identity = rig(); identity.source.actor = { id: 222 }; identity.source.triggering_actor = { id: 222 };
  await rejectsWith(identity.call(), /^\[admission:refused\] GitHub account or admission workflow identity/);
});

test('the PR step passes a refusal code through, and an uncoded refusal text is coded as refused', async () => {
  const r = rig(), t = lagging(r, 0, { conclusion: 'failure' });
  const coded = '[admission:quota_hour] Six attempts/hour: retry after 19:00 UTC.';
  r.github.rest.checks.listAnnotations = async () => ({ data: [{ annotation_level: 'failure', message: coded }] });
  await assert.rejects(prWait(r, { sleep: t.sleep }), (error) => error.message.startsWith(`${coded} Admission details`));
  r.github.rest.checks.listAnnotations = async () => ({ data: [{ annotation_level: 'failure', message: 'Six attempts/hour.' }] });
  await rejectsWith(prWait(r, { sleep: t.sleep }), /^\[admission:refused\] Six attempts\/hour\. Admission details/);
  r.github.rest.actions.listJobsForWorkflowRun = async () => { throw new Error('403'); };
  await rejectsWith(prWait(r, { sleep: t.sleep }), /^\[admission:refused\] .*reason could not be read.* Admission details/);
});

// The jobs of an earlier attempt's verification run, as listJobsForWorkflowRunAttempt shows them.
const jobsOf = (gate, jobStatus = 'completed') => ({ data: { jobs: [{ name: 'Verify submission with Lean', status: jobStatus,
  steps: gate === undefined ? [] : [{ name: 'Check submission quota before setup', status: gate ? 'completed' : 'in_progress', conclusion: gate }] }] } });
function ledger(outcomes, extra = {}) {
  const r = rig(); const gates = new Map();
  outcomes.forEach((gate, i) => { const id = 30 + i; r.runs.push(record(id, NOW - 1000 * (i + 1))); r.byId.set(id, { status: 'completed', run_attempt: 1, html_url: `https://github.com/s/${id}` }); gates.set(id, gate); });
  r.github.rest.actions.listJobsForWorkflowRunAttempt = async ({ run_id }) => { const g = gates.get(run_id); if (g instanceof Error) throw g; return jobsOf(g, extra.jobStatus); };
  return r;
}

test('admitted attempts that never passed the quota step are given back, so infrastructure faults do not burn the hourly limit', async () => {
  const r = ledger(['failure', 'failure', 'cancelled', 'skipped', 'success', 'success']);   // six records in the hour; four never got past the gate
  const result = await r.call();
  assert.equal(result.allowed, true, JSON.stringify(result));
  assert.equal(r.failed.length, 0);
});

test('a refund rests on evidence: passed gates, unreadable jobs, unfinished jobs and a missing quota step all stay charged', async () => {
  for (const [name, outcomes, extra] of [
    ['all passed the gate', ['success', 'success', 'success', 'success', 'success', 'success'], {}],
    ['jobs unreadable', [new Error('502'), new Error('502'), new Error('502'), new Error('502'), new Error('502'), new Error('502')], {}],
    ['jobs still running', ['failure', 'failure', 'failure', 'failure', 'failure', 'failure'], { jobStatus: 'in_progress' }],
    ['no quota step in that workflow file', [undefined, undefined, undefined, undefined, undefined, undefined], {}],
    ['quota step unfinished', [null, null, null, null, null, null], {}],
  ]) {
    const r = ledger(outcomes, extra);
    const result = await r.call();
    assert.equal(result.allowed, false, name);
    assert.equal(result.code, 'quota_hour', name);
  }
});

test('refunds are looked up only when the account would be refused (no extra requests on the normal path)', async () => {
  const r = ledger(['success', 'success']);
  let lookups = 0; const real = r.github.rest.actions.listJobsForWorkflowRunAttempt;
  r.github.rest.actions.listJobsForWorkflowRunAttempt = async (a) => { lookups++; return real(a); };
  assert.equal((await r.call()).allowed, true);
  assert.equal(lookups, 0);
});

test('a refunded attempt is not an "active" verification either', async () => {
  const r = rig(); r.runs.push(record(11)); r.byId.set(11, { status: 'in_progress', run_attempt: 1, html_url: 'https://github.com/active/11' });
  r.github.rest.actions.listJobsForWorkflowRunAttempt = async () => jobsOf('failure');
  assert.equal((await r.call()).allowed, true);
  r.failed.length = 0;
  r.github.rest.actions.listJobsForWorkflowRunAttempt = async () => jobsOf('success');   // it did start verifying: still active
  assert.equal((await r.call()).allowed, false);
  assert.match(r.failed[0], /^\[admission:quota_active\]/);
});

test('the step and job names the notifier and the refund read are the names in the workflow file; the notifier knows every code', () => {
  const workflow = readFileSync('.github/workflows/table-generation-submission.yml', 'utf8');
  const notify = readFileSync('scripts/ci/notify_submitters.js', 'utf8');
  const { GATE_STEP, VERIFY_JOB, CODES } = require('./ci/submission_admission.js');
  assert.ok(workflow.includes(`      - name: ${GATE_STEP}\n`)); assert.ok(workflow.includes(`    name: ${VERIFY_JOB}\n`));
  assert.ok(notify.includes(`const QUOTA_STEP = '${GATE_STEP}';`));
  assert.ok(notify.includes(`'${VERIFY_JOB}'`));
  for (const code of CODES) assert.ok(notify.includes(`'${code}'`), `the notifier knows ${code}`);
});

// ---- Trusted-main intake-state switch (scripts/ci/intake-state.json)
test('intakeStateOf accepts open/paused/closed and fails closed on missing, unknown or malformed states', () => {
  assert.deepEqual(intakeStateOf(OPEN), { state: 'open', reason: '', updatedAt: null });
  assert.deepEqual(intakeStateOf({ state: 'open', reason: '  normal  ' }), { state: 'open', reason: 'normal', updatedAt: null });
  assert.deepEqual(intakeStateOf(PAUSED), PAUSED);
  assert.deepEqual(intakeStateOf(CLOSED), CLOSED);
  for (const bad of [
    undefined, null, 'open', [], {}, { state: 'open' }, { reason: '' },
    { state: 'OPEN', reason: '' }, { state: 'hold', reason: 'x' },
    { state: 'paused', reason: '' }, { state: 'paused', reason: '   ' }, { state: 'closed', reason: '' },
    { state: 'paused', reason: 'x'.repeat(501) }, { state: 'paused', reason: 123 },
    { state: 'open', reason: '', extra: true }, { state: 'open', reason: '', updatedAt: 'not-a-date' },
    { state: 'open', reason: '', updatedAt: 12345 },
  ]) {
    assert.throws(() => intakeStateOf(bad), /Invalid submission intake state/, JSON.stringify(bad));
  }
});

test('readIntakeState accepts the shipped intake-state.json and fails closed on missing, corrupt or invalid files', () => {
  const shipped = readIntakeState('scripts/ci/intake-state.json');
  assert.ok(['open', 'paused', 'closed'].includes(shipped.state));
  const dir = mkdtempSync(path.join(os.tmpdir(), 'forshor-intake-'));
  try {
    assert.throws(() => readIntakeState(path.join(dir, 'missing.json')), (error) => {
      assert.match(error.message, /^\[admission:refused\]/);
      assert.equal(error.code, 'refused');
      return true;
    });
    const corrupt = path.join(dir, 'corrupt.json');
    writeFileSync(corrupt, '{not json');
    assert.throws(() => readIntakeState(corrupt), /^Error: \[admission:refused\]|\[admission:refused\]/);
    const invalid = path.join(dir, 'invalid.json');
    writeFileSync(invalid, JSON.stringify({ state: 'paused', reason: '' }));
    assert.throws(() => readIntakeState(invalid), (error) => {
      assert.match(error.message, /^\[admission:refused\]/);
      assert.equal(error.code, 'refused');
      return true;
    });
  } finally {
    rmSync(dir, { recursive: true, force: true });
  }
});

test('a paused Track 1 intake with windowing closed is valid, and admit refuses it as intake_paused', async () => {
  const pausedClosed = { state: 'paused', reason: 'Scheduled maintenance.', updatedAt: null, windowingIntake: 'closed' };
  assert.deepEqual(intakeStateOf(pausedClosed), pausedClosed);
  assert.deepEqual(intakeStateOf({ ...pausedClosed, windowingIntake: 'open' }), { ...pausedClosed, windowingIntake: 'open' });
  assert.throws(() => intakeStateOf({ ...pausedClosed, windowingIntake: 'paused' }), /Invalid submission intake state/);
  const shipped = readIntakeState('scripts/ci/intake-state.json');
  assert.ok(['open', 'paused'].includes(shipped.state));
  assert.ok(['open', 'closed'].includes(shipped.windowingIntake));
  const r = rig();
  let historyCalls = 0;
  r.github.rest.actions.listWorkflowRuns = async () => { historyCalls++; return { data: { total_count: 0, workflow_runs: [] } }; };
  const result = await r.call(LIMITS, pausedClosed);
  assert.equal(result.allowed, false);
  assert.equal(result.code, 'intake_paused');
  assert.equal(historyCalls, 0);
  assert.match(r.failed[0], /^\[admission:intake_paused\] Hosted submission intake is paused: Scheduled maintenance\./);
});

test('admit refuses paused or closed intake with its own code, consumes zero quota and fails closed when intake is omitted', async () => {
  for (const [intake, expectedCode] of [[PAUSED, 'intake_paused'], [CLOSED, 'intake_closed']]) {
    const r = rig();
    let historyCalls = 0;
    r.github.rest.actions.listWorkflowRuns = async () => { historyCalls++; return { data: { total_count: 0, workflow_runs: [] } }; };
    const result = await r.call(LIMITS, intake);
    assert.equal(result.allowed, false, expectedCode);
    assert.equal(result.code, expectedCode);
    assert.equal(historyCalls, 0, 'paused/closed intake never queries quota history');
    assert.equal(r.failed.length, 1);
    assert.match(r.failed[0], new RegExp(`^\\[admission:${expectedCode}\\] Hosted submission intake is ${intake.state}:`));
    assert.match(r.failed[0], /not a verdict on your policy/);
    assert.match(r.failed[0], /does not consume submission quota/);
  }
  const omitted = rig();
  await rejectsWith(admit({ github: omitted.github, context: omitted.context, core: omitted.core, limits: LIMITS, now: NOW }), /^\[admission:refused\] Invalid submission intake state/);
});

test('wait stops immediately on paused/closed or invalid intake without polling, and passes through paused annotations from main', async () => {
  for (const [intake, expectedCode] of [[PAUSED, 'intake_paused'], [CLOSED, 'intake_closed']]) {
    const r = rig();
    let apiCalls = 0;
    r.github.rest.actions.getWorkflow = async () => { apiCalls++; return { data: { id: 200 } }; };
    r.github.rest.actions.listWorkflowRuns = async () => { apiCalls++; return { data: { total_count: 0, workflow_runs: [] } }; };
    await assert.rejects(prWait(r, { intake, sleep: async () => {} }), (error) => {
      assert.match(error.message, new RegExp(`^\\[admission:${expectedCode}\\]`));
      assert.equal(error.code, expectedCode);
      return true;
    });
    assert.equal(apiCalls, 0, 'fast-fail paused/closed intake makes zero polling requests');
  }
  for (const bad of [undefined, null, { state: 'unknown', reason: 'x' }, { state: 'paused', reason: '' }]) {
    const r = rig();
    await rejectsWith(prWait(r, { intake: bad, sleep: async () => {} }), /^\[admission:refused\] Invalid submission intake state/);
  }
  // Open intake proceeds normally through admission approval.
  const openRig = rig(), openLag = lagging(openRig, 0);
  await prWait(openRig, { intake: OPEN, sleep: openLag.sleep });
  // Frozen pre-patch workflow (no `intake` key passed to wait) still receives main's paused/closed refusal annotation.
  const frozen = rig(), frozenLag = lagging(frozen, 0, { conclusion: 'failure' });
  frozen.github.rest.checks.listAnnotations = async () => ({
    data: [{ annotation_level: 'failure', message: '[admission:intake_paused] Hosted submission intake is paused: maintenance.' }],
  });
  await rejectsWith(prWait(frozen, { sleep: frozenLag.sleep }), /^\[admission:intake_paused\] .* Admission details/);
});

test('both trusted workflows sparse-checkout intake-state.json from main, and intake-state.json is outside verification_identity INPUTS', () => {
  const verify = readFileSync('.github/workflows/table-generation-submission.yml', 'utf8');
  const gate = readFileSync('.github/workflows/submission-admission.yml', 'utf8');
  for (const [name, text] of [['table-generation-submission.yml', verify], ['submission-admission.yml', gate]]) {
    assert.ok(text.includes('scripts/ci/intake-state.json'), `${name} sparse-checkouts intake-state.json`);
    assert.ok(text.includes('readIntakeState('), `${name} reads intake-state.json fail-closed`);
  }
  const inputs = JSON.parse(execFileSync('python3', ['scripts/ci/verification_identity.py', '--inputs'], { encoding: 'utf8' }));
  assert.ok(!inputs.some((i) => 'scripts/ci/intake-state.json' === i || 'scripts/ci/intake-state.json'.startsWith(`${i}/`)));
});

// ---- a pull request is verified by its base's verifier: a base whose verification inputs differ from main's is refused before any work
const admission = require('./ci/submission_admission.js');
const MAIN = 'b'.repeat(40), OLD_BASE = 'c'.repeat(40);
/** A fake git object store: commits -> {path: blob sha} (directories are derived), served through the trees API. */
function treeStore(commits) {
  const trees = new Map(), roots = {};
  const dirOf = (files, prefix) => {
    const children = new Map();
    for (const [p, blob] of Object.entries(files)) {
      if (!p.startsWith(prefix)) continue;
      const [head, ...rest] = p.slice(prefix.length).split('/');
      if (rest.length) children.set(head, { type: 'tree' }); else children.set(head, { type: 'blob', mode: '100644', sha: blob });
    }
    const entries = [...children].map(([name, e]) => e.type === 'tree'
      ? { path: name, type: 'tree', mode: '040000', sha: dirOf(files, `${prefix}${name}/`) } : { path: name, ...e });
    const sha = createHash('sha1').update(JSON.stringify(entries)).digest('hex');
    trees.set(sha, entries);
    return sha;
  };
  for (const [commit, files] of Object.entries(commits)) roots[commit] = dirOf(files, '');
  const calls = [];
  const github = { rest: {
    repos: { getBranch: async () => ({ data: { commit: { sha: MAIN } } }) },
    git: {
      getCommit: async ({ commit_sha }) => { calls.push(commit_sha); return { data: { tree: { sha: roots[commit_sha] } } }; },
      getTree: async ({ tree_sha }) => ({ data: { tree: trees.get(tree_sha) } }),
    },
  } };
  return { github, calls };
}
const { createHash } = require('node:crypto');
const REPO = { owner: 'zapatacomputing', repo: 'forshor-submissions' };
const files = (over = {}) => ({ 'README.md': 'r1', 'scripts/ci/policy_source.py': 'p1', 'evaluation/export_v2/readout_overlay.py': 'o1',
  'evaluation/policy-trees.json': 't1', 'TableGeneration/Submission/Policy.lean': 'l1', ...over });

test('the admission copy of the verification inputs is exactly verification_identity.py INPUTS', () => {
  const inputs = JSON.parse(execFileSync('python3', ['scripts/ci/verification_identity.py', '--inputs'], { encoding: 'utf8' }));
  assert.deepEqual(admission.VERIFICATION_INPUTS, inputs);
});

test('a base whose verification inputs differ from main is refused with the update-your-branch message; equal inputs pass', async () => {
  const stale = treeStore({ [MAIN]: files({ 'evaluation/policy-trees.json': 't2' }), [OLD_BASE]: files() });
  await rejectsWith(admission.requireCurrentBase(stale.github, REPO, OLD_BASE),
    /^\[admission:stale\] This pull request is based on an earlier main whose verification rules have since changed\. Update your branch to the current main/);
  const docsOnly = treeStore({ [MAIN]: files({ 'README.md': 'r2' }), [OLD_BASE]: files() });
  await admission.requireCurrentBase(docsOnly.github, REPO, OLD_BASE);
  const current = treeStore({ [MAIN]: files() });
  await admission.requireCurrentBase(current.github, REPO, MAIN);
  assert.deepEqual(current.calls, [], 'a pull request on the current main costs one call');
  const lean = treeStore({ [MAIN]: files({ 'TableGeneration/Submission/Policy.lean': 'l2' }), [OLD_BASE]: files() });
  await rejectsWith(admission.requireCurrentBase(lean.github, REPO, OLD_BASE), /\[admission:stale\]/);
});

test('wait refuses a stale base before any admission polling, and an API failure there is an api_error, not a verdict', async () => {
  const stale = treeStore({ [MAIN]: files({ 'scripts/ci/policy_source.py': 'p2' }), [OLD_BASE]: files() });
  let polled = false;
  stale.github.rest.actions = { getWorkflow: async () => { polled = true; throw new Error('must not poll'); } };
  const context = { repo: REPO, payload: { repository: { id: REPOSITORY_ID }, pull_request: { base: { sha: OLD_BASE } } }, eventName: 'pull_request', runId: 10 };
  const core = { summary: { addHeading() { return this; }, addRaw() { return this; }, async write() {} }, notice() {} };
  await rejectsWith(wait({ github: stale.github, context, core, attempt: 1, intake: OPEN, tries: 1, sleep: async () => {} }), /^\[admission:stale\]/);
  assert.equal(polled, false);
  const broken = treeStore({ [MAIN]: files() });
  broken.github.rest.repos.getBranch = async () => { throw new Error('boom'); };
  await rejectsWith(wait({ github: broken.github, context, core, attempt: 1, intake: OPEN, tries: 1, sleep: async () => {} }), /^\[admission:api_error\]/);
});
