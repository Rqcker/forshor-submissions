'use strict';
// Tests for the submitter notifications (scripts/ci/notify_submitters.js, .github/workflows/notify-submitters.yml).
// Run: node --test scripts/test_notify_submitters.js
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const notify = require('./ci/notify_submitters.js');

const HEAD = 'a'.repeat(40), OTHER = 'b'.repeat(40);
const REPO = 'zapatacomputing/forshor-submissions';
const SOURCE = '.github/workflows/table-generation-submission.yml';
const RUN_URL = `https://github.com/${REPO}/actions/runs/123/attempts/1`;
const ZWSP = '\u200b';

const result = (checks, extra = {}) => ({ schema_version: 1, kind: 'policy', phase: 'full', status: 'failure', checks, ...extra });
const failed = (name, details) => [{ name: 'changed files', status: 'success', details: 'ok' }, { name, status: 'failure', details }];

// ---- the mention
test('only a plain GitHub login is ever mentioned', () => {
  assert.equal(notify.mention('octocat'), '@octocat');
  assert.equal(notify.mention('a-b-c'), '@a-b-c');
  for (const bad of ['', null, undefined, 42, 'dependabot[bot]', 'a b', 'x\n@y', '@octocat', '-lead', 'a'.repeat(40), 'org/team', 'ok<script>', 'a..b'])
    assert.equal(notify.mention(bad), null, JSON.stringify(bad));
});

// ---- neutralising the verifier's text
test('text from the artifact is bounded, plain and cannot mention, break the fence or hide characters', () => {
  const hostile = '@everyone @org/team and @octocat\n```\n### fake heading\n```\n#123 <img src=x onerror=alert(1)> [click](http://evil.example)\u202e\u2066 \u001b[31mred\u0000';
  const safe = notify.neutralize(hostile);
  assert.ok(!safe.includes('`'), 'no backtick can close the fence');
  assert.ok(!/@(?!\u200b)/.test(safe), 'every @ is followed by a zero-width space');
  assert.ok(!/[\u202a-\u202e\u2066-\u2069\u0000\u001b]/.test(safe), 'no bidi or control characters');
  assert.ok(safe.includes('#123') && safe.includes('<img'), 'the text is kept (it is shown in a code block), only made inert');
  const long = notify.neutralize('x'.repeat(5000));
  assert.ok(long.length < 1600 && long.endsWith('[shortened]'));
  const many = notify.neutralize(Array.from({ length: 100 }, (_, i) => `line ${i}`).join('\n'));
  assert.equal(many.split('\n').length, 26);
  assert.equal(notify.neutralize(null), '');
});

test('a check name from the artifact is a short plain label or "unknown"', () => {
  assert.equal(notify.cleanName('forshor'), 'forshor');
  assert.equal(notify.cleanName('changed files'), 'changed files');
  for (const bad of ['@everyone', '`x`', '<b>', 'x'.repeat(80), '', null, 7, 'a\nb']) assert.equal(notify.cleanName(bad), 'unknown', String(bad));
});

// ---- rejected, or could not complete
const VERDICT_STAGES = ['forshor', 'lexical', 'format', 'parse', 'data', 'check', 'threshold', 'widths', 'cert', 'replay', 'audit', 'mirror'];
for (const stage of VERDICT_STAGES) test(`a failed ${stage} check is a verdict on the policy`, () => {
  const c = notify.classify({ conclusion: 'failure', result: result(failed(stage, 'detail text')) });
  assert.deepEqual(c, { outcome: 'rejected', stage, reason: 'detail text' });
});

test('a ForShor-Rust binary rejection is a verdict named after its check, with its reason and code; its deterministic stop is not', () => {
  const detail = 'Rejected: ForShor-Rust refused the policy on board pp at delta 1e-2: inv_cert (E:inv_cert)';
  const c = notify.classify({ conclusion: 'failure', result: result(failed('rust-policy', detail)) });
  assert.deepEqual(c, { outcome: 'rejected', stage: 'rust-policy', reason: detail });
  const b = notify.buildComment({ outcome: 'rejected', login: 'contributor', headSha: HEAD, runUrl: RUN_URL, stage: 'rust-policy', reason: detail });
  assert.match(b, /### Rejected: submission not accepted/);
  assert.match(b, /pinned ForShor-Rust verifier refused the policy/);
  assert.match(b, /E:inv_cert/);
  assert.doesNotMatch(b, /a tool failed|could not complete/);
  const unpriced = notify.classify({ conclusion: 'failure', result: result(failed('rust-intake', 'Rejected: not_priced: the ForShor-Rust result for board ptp at delta 1e-2 is not priced (state needs_derivation)')) });
  assert.equal(unpriced.outcome, 'rejected');
  const stop = notify.classify({ conclusion: 'failure', result: result(failed('verification', 'the verification could not complete (not a verdict on the policy): [deterministic: running the same submission again gives the same result; it is not a verdict on the policy, report it to the maintainers] ForShor-Rust refused the policy on board pp at delta 1e-2: sym_expr_overflow (E:sym-expr-overflow)')) });
  assert.deepEqual([stop.outcome, stop.cause], ['incomplete', 'deterministic']);
});

test('changed files: a forbidden extra file is a verdict, an unavailable comparison is not', () => {
  const verdict = 'only TableGeneration/Submission/Policy.lean may change; also changed: TableGeneration/Submission/Policy/X.lean';
  assert.equal(notify.classify({ conclusion: 'failure', result: result([{ name: 'changed files', status: 'failure', details: verdict }]) }).outcome, 'rejected');
  const tool = notify.classify({ conclusion: 'failure', result: result([{ name: 'changed files', status: 'failure', details: 'could not compare with the base commit' }]) });
  assert.equal(tool.outcome, 'incomplete'); assert.equal(tool.cause, 'tool');
});

for (const name of ['trees', 'verification', 'verifier exception']) test(`a failed "${name}" check is a tool or environment failure, not a verdict`, () => {
  const c = notify.classify({ conclusion: 'failure', result: result(failed(name, 'x')) });
  assert.equal(c.outcome, 'incomplete'); assert.equal(c.cause, 'tool');
});

for (const stage of ['harness', 'killed', 'epoch']) test(`a ${stage} stage is a limit or infrastructure fault, not a rejection`, () => {
  const c = notify.classify({ conclusion: 'failure', result: result(failed(stage, 'x')) });
  assert.equal(c.outcome, 'incomplete'); assert.equal(c.cause, 'limits');
});

for (const [conclusion, cause] of [['cancelled', 'cancelled'], ['timed_out', 'timed_out'], ['startup_failure', 'startup']]) test(`a ${conclusion} run could not complete`, () => {
  assert.deepEqual(notify.classify({ conclusion, result: result(failed('forshor', 'x')) }), { outcome: 'incomplete', cause });
});

test('no readable result, or a result that contradicts the failed run, is never a verdict', () => {
  for (const r of [null, undefined, 'text', {}, { status: 'success', checks: [] }, { status: 'failure', checks: 'x' }, { status: 'failure', checks: [] },
    { status: 'failure', checks: [{ name: 'a', status: 'success' }] }, { status: 'success', checks: [{ name: 'forshor', status: 'failure' }] }])
    assert.deepEqual(notify.classify({ conclusion: 'failure', result: r }), { outcome: 'incomplete', cause: 'no_result' }, JSON.stringify(r));
});

test('an unknown or hostile stage name is shown as "unknown", and a rejection is still a rejection', () => {
  const c = notify.classify({ conclusion: 'failure', result: result(failed('@everyone', 'x')) });
  assert.equal(c.outcome, 'rejected'); assert.equal(c.stage, 'unknown');
});

// ---- the comments
const body = (over = {}) => notify.buildComment({ outcome: 'rejected', login: 'contributor', headSha: HEAD, runUrl: RUN_URL, stage: 'forshor', reason: 'error: type mismatch', ...over });

test('rejected: mentions the author, names the stage, shows the reason in one fence, says what to do and links the run', () => {
  const b = body();
  assert.ok(b.startsWith(`<!-- forshor-notify:${HEAD}:rejected -->\n### Rejected: proof check failed`));
  assert.match(b, /@contributor, your policy did not pass verification for commit `aaaaaaa`/);
  assert.match(b, /\*\*What failed:\*\* ForShor's Lean build or policy check did not pass\./);
  assert.match(b, /```text\nerror: type mismatch\n```/);
  assert.match(b, /push a new commit/); assert.match(b, /`\.\/forshor check`/); assert.match(b, /`\.\/forshor status`/);
  assert.ok(b.includes(`[Verification run](${RUN_URL})`));
  assert.equal(b.split('```').length - 1, 2, 'exactly one fence');
});

test('rejected: every plain-language stage description is present', () => {
  for (const stage of VERDICT_STAGES) assert.doesNotMatch(body({ stage }), /The check named "/, `${stage} has a plain-language description`);
  assert.match(body({ stage: 'something-new' }), /The check named "something-new" did not pass\./, 'an unlisted but plain stage is shown by name');
});

test('could not complete: says it is not a verdict, blames nothing, shows tool detail when there is some, and links the run', () => {
  const b = notify.buildComment({ outcome: 'incomplete', login: 'contributor', headSha: HEAD, runUrl: RUN_URL, cause: 'tool', reason: 'the verification could not complete (a tool failed)' });
  assert.ok(b.startsWith(`<!-- forshor-notify:${HEAD}:incomplete -->\n### Verification could not complete`));
  assert.match(b, /^### Verification could not complete \(not a verdict on your policy\)$/m);
  assert.match(b, /@contributor, the automated check for commit `aaaaaaa` did not finish\./);
  assert.match(b, /```text\nthe verification could not complete/);
  assert.match(b, /Nothing in your policy needs to change/); assert.ok(b.includes(`(${RUN_URL})`));
  const plain = notify.buildComment({ outcome: 'incomplete', login: 'contributor', headSha: HEAD, runUrl: RUN_URL, cause: 'cancelled' });
  assert.doesNotMatch(plain, /```/); assert.match(plain, /cancelled/);
});

// ---- a re-run is offered only while the pull request's base is still the tip of `main`; otherwise the author is told to push an update
const STOPS = ['timed_out', 'tool', 'limits', 'memory', 'quota', 'admission', 'cancelled', 'startup', 'no_result'];
const stop = (cause, over = {}) => notify.buildComment({ outcome: 'incomplete', cause, login: 'contributor', headSha: HEAD, runUrl: RUN_URL, reason: 'x', stage: 'unavailable', ...over });
test('a stopped run whose base moved, or is unknown, says nothing about a maintainer re-running it and tells the author to open a new submission from the current main', () => {
  for (const staleBase of [true, undefined]) for (const cause of STOPS) {
    const b = stop(cause, { staleBase });
    assert.doesNotMatch(b, /re-run|retry verification|maintainer can/i, `${cause} ${staleBase}`);
    assert.match(b, /open a new submission pull request from the current `main` \(a new commit on this pull request is checked with the rules of the `main` it was opened from, which may be older\)/, `${cause} ${staleBase}`);
    assert.doesNotMatch(b, /starts a new check against the current/, `${cause} ${staleBase}`);
    assert.ok(b.includes(`(${RUN_URL})`) || cause === 'admission' || cause === 'cancelled' || cause === 'startup' || cause === 'no_result' || cause === 'quota', `${cause} links the run`);
  }
  const refused = stop('refused', { staleBase: true });
  assert.doesNotMatch(refused, /re-run/i); assert.match(refused, /open a new submission pull request from the current `main` to publish again/); assert.doesNotMatch(refused, /push a new commit/);
});
test('a stopped run whose base is still main may be re-run by a maintainer, and the push is offered too', () => {
  for (const cause of ['tool', 'cancelled', 'startup', 'no_result', 'quota', 'admission', 'refused']) {
    const b = stop(cause, { staleBase: false });
    assert.match(b, /maintainer can re-run \[the run\]|re-run \[this run\]\(/, cause);
  }
  for (const cause of ['memory', 'timed_out']) assert.match(stop(cause, { staleBase: false }), /A maintainer can retry verification when more capacity is available/, cause);
});
test('publication that did not finish has its own heading, is not a verdict, reuses the accepted verification and asks nothing of the author', () => {
  const body = notify.buildComment({ outcome: 'incomplete', cause: 'publication', login: 'contributor', headSha: HEAD, runUrl: RUN_URL, reason: 'the publisher stopped' });
  assert.match(body, /^<!-- forshor-notify:a{40}:incomplete -->\n### Publication could not complete\n/);
  assert.match(body, /This is not a verdict on your policy\./);
  assert.match(body, /The accepted verification is reused: a maintainer re-runs the Publish Verified Results run; Lean does not run again\./);
  assert.match(body, /nothing for you to change/);
  assert.doesNotMatch(body, /Verification could not complete|close and reopen|push a new commit|new verification/i);
});

test('limit stops and tool stops use the fault-table words', () => {
  const memory = stop('memory'), time = stop('timed_out'), tool = stop('tool');
  assert.match(memory, /^<!-- [^>]*-->\n### Stopped: memory limit reached\n/); assert.match(time, /### Stopped: time limit reached\n/);
  for (const b of [memory, time]) { assert.match(b, /\*\*This is not a verdict on your policy\.\*\*/); assert.doesNotMatch(b, /nothing to change/i); }
  assert.match(memory, /working towards supporting submissions that need more memory/);
  assert.match(tool, /### Verification could not complete \(not a verdict on your policy\)\n/);
  assert.doesNotMatch(tool, /Rejected|did not pass verification/);
});

test('hostile reason text and hostile login cannot ping anyone else or inject markdown', () => {
  const hostile = '@everyone @org/team #123 <script>x</script> ```\n### injected\n[a](http://evil.example)\n' + 'y'.repeat(4000);
  for (const outcome of ['rejected', 'incomplete']) {
    const b = notify.buildComment({ outcome, login: 'contributor', headSha: HEAD, runUrl: RUN_URL, stage: 'forshor', reason: hostile, cause: 'tool' });
    assert.equal((b.match(/@(?!\u200b)/g) ?? []).length, 1, `${outcome}: the only live @ is the author's`);
    assert.equal(b.split('```').length - 1, 2, `${outcome}: the fence cannot be closed early`);
    assert.ok(b.length < 3500, `${outcome}: bounded`);
  }
  for (const login of ['x\n@victim', 'a b', '@victim', null]) {
    const b = notify.buildComment({ outcome: 'rejected', login, headSha: HEAD, runUrl: RUN_URL, stage: 'forshor', reason: 'x' });
    assert.equal((b.match(/@(?!\u200b)/g) ?? []).length, 0, `no mention for ${JSON.stringify(login)}`);
  }
  const named = notify.buildComment({ outcome: 'rejected', login: 'c', headSha: HEAD, runUrl: RUN_URL, stage: '@everyone', reason: 'x' });
  assert.ok(!/@everyone/.test(named));
});

// ---- idempotence
function fakeComments(initial = []) {
  const comments = [...initial]; const calls = [];
  return { comments, calls, github: {
    paginate: async (method, params) => method(params),
    rest: { issues: {
      listComments: async () => comments,
      createComment: async args => { calls.push('create'); comments.push({ id: comments.length + 1, body: args.body, user: { login: 'github-actions[bot]' } }); },
      updateComment: async args => { calls.push('update'); comments.find(c => c.id === args.comment_id).body = args.body; },
    } } } };
}
const ctx = { repo: { owner: 'zapatacomputing', repo: 'forshor-submissions' } };

test('one comment per head commit and outcome: created once, updated in place, an identical body is left alone', async () => {
  const f = fakeComments();
  const marker = notify.markerOf(HEAD, 'rejected');
  assert.equal(await notify.upsert({ github: f.github, context: ctx, prNumber: 5, marker, body: `${marker}\none` }), 'created');
  assert.equal(await notify.upsert({ github: f.github, context: ctx, prNumber: 5, marker, body: `${marker}\ntwo` }), 'updated');
  assert.equal(await notify.upsert({ github: f.github, context: ctx, prNumber: 5, marker, body: `${marker}\ntwo` }), 'updated');
  assert.deepEqual(f.calls, ['create', 'update']);
  assert.equal(f.comments.length, 1);
  const other = notify.markerOf(HEAD, 'incomplete');
  await notify.upsert({ github: f.github, context: ctx, prNumber: 5, marker: other, body: `${other}\nx` });
  assert.equal(f.comments.length, 2, 'another outcome for the same commit is its own comment (a new ping)');
});

test('a comment that only imitates the marker, from another user, is not reused', async () => {
  const marker = notify.markerOf(HEAD, 'rejected');
  const f = fakeComments([{ id: 1, body: `${marker}\nspoof`, user: { login: 'attacker' } }]);
  assert.equal(await notify.upsert({ github: f.github, context: ctx, prNumber: 5, marker, body: `${marker}\nreal` }), 'created');
  assert.equal(f.comments[0].body, `${marker}\nspoof`);
});

// ---- inspect and post, with a fake GitHub
async function inTemp(fn) {
  const root = process.cwd(), dir = fs.mkdtempSync(path.join(os.tmpdir(), 'forshor-notify-'));
  process.chdir(dir);
  try { await fn(dir); } finally { process.chdir(root); fs.rmSync(dir, { recursive: true, force: true }); }
}

function world({ conclusion = 'failure', files = ['TableGeneration/Submission/Policy.lean'], associated = true, pull = {}, runOverride = {}, action = 'completed', jobs = [], annotations = null, mainTip = OTHER } = {}) {
  const outputs = {}, notices = [], warnings = [], infos = [];
  const run = { id: 123, run_attempt: 1, event: 'pull_request', path: SOURCE, head_sha: HEAD, status: 'completed', conclusion, ...runOverride };
  const comments = fakeComments();
  const pr = { number: 7, state: 'open', merged: false, user: { login: 'contributor' }, head: { sha: HEAD }, base: { ref: 'main', sha: HEAD, repo: { full_name: REPO } }, ...pull };
  const github = {
    paginate: async (method, params) => method(params),
    rest: {
      actions: { getWorkflowRunAttempt: async () => ({ data: run }), getWorkflowRun: async () => ({ data: run }),
        listWorkflowRuns: async () => ({ data: { workflow_runs: [run] } }),
        listJobsForWorkflowRunAttempt: async args => {
          assert.equal(args.run_id, run.id); assert.equal(args.attempt_number, run.run_attempt);
          return { data: { jobs } };
        } },
      checks: { listAnnotations: async () => { if (annotations instanceof Error) throw annotations; return { data: annotations || [] }; } },
      repos: { getBranch: async () => { if (mainTip instanceof Error) throw mainTip; return { data: { commit: { sha: mainTip } } }; },
        listPullRequestsAssociatedWithCommit: async () => (associated ? [{ number: 7, base: { ref: 'main' }, head: { sha: HEAD } }] : []) },
      pulls: { listFiles: async () => files.map(filename => ({ filename })), get: async () => ({ data: pr }) },
      issues: comments.github.rest.issues,
    },
  };
  const core = { setOutput: (k, v) => { outputs[k] = v; }, notice: m => notices.push(m), warning: m => warnings.push(m), info: m => infos.push(m) };
  const context = { ...ctx, payload: { action, workflow_run: { id: 123, run_attempt: 1, event: 'pull_request', path: SOURCE, head_sha: HEAD, conclusion } } };
  return { github, core, context, outputs, notices, warnings, infos, comments, run, pr, jobs };
}

test('inspect: a failed run on a current pull request is bound to the API, and the artifact is worth fetching', () => inTemp(async () => {
  const w = world();
  await notify.inspect(w);
  assert.equal(w.outputs.process, 'true'); assert.equal(w.outputs.download, 'true');
  assert.equal(w.outputs.artifact, 'table-generation-submission-123-1');
  assert.deepEqual(JSON.parse(fs.readFileSync('notify-source.json', 'utf8')),
    { run: { id: 123, run_attempt: 1, conclusion: 'failure' }, pr: { number: 7, headSha: HEAD }, author: 'contributor', refusal: null, staleBase: true });
}));

test('inspect: the base counts as current only when it is the tip of main; an unreadable branch counts as moved', () => inTemp(async () => {
  for (const [options, expected] of [[{ mainTip: HEAD }, false], [{ mainTip: OTHER }, true], [{ mainTip: new Error('API down') }, true], [{ mainTip: 'not a sha' }, true]]) {
    const w = world(options); await notify.inspect(w);
    assert.equal(JSON.parse(fs.readFileSync('notify-source.json', 'utf8')).staleBase, expected, String(options.mainTip));
  }
}));

test('post: the comment follows the recorded base, and a moved base never promises a maintainer re-run', () => inTemp(async () => {
  for (const [mainTip, rerun] of [[HEAD, true], [OTHER, false]]) {
    const w = world({ mainTip });
    await notify.inspect(w);
    await notify.post(w);                                  // no artifact: the run ended without a result
    const b = w.comments.comments[0].body;
    assert.match(b, /### Verification could not complete \(not a verdict on your policy\)/);
    assert.equal(/re-run/.test(b), rerun, `mainTip ${mainTip === HEAD ? 'equals' : 'differs from'} the base`);
  }
}));

test('inspect: skipped, neutral and stale are not an outcome', () => inTemp(async () => {
  for (const conclusion of ['skipped', 'neutral', 'stale']) {
    const w = world({ conclusion }); await notify.inspect(w);
    assert.equal(w.outputs.process, 'false', conclusion); assert.ok(!fs.existsSync('notify-source.json'));
  }
}));

// action_required (a fork PR waiting for a maintainer to approve the run) is told to the author, so nobody is left looking at nothing.
test('inspect: action_required is told to the author as waiting for approval, not as a failure', () => inTemp(async () => {
  const w = world({ conclusion: 'action_required' }); await notify.inspect(w);
  assert.equal(w.outputs.process, 'true'); assert.equal(w.outputs.download, 'true');
  assert.deepEqual(notify.classify({ conclusion: 'action_required', result: null }), { outcome: 'incomplete', cause: 'approval' });
  const body = notify.compose({ source: JSON.parse(fs.readFileSync('notify-source.json', 'utf8')), result: null });
  assert.match(body, /### Waiting for a maintainer to approve the run/); assert.match(body, /@contributor, /);
  assert.match(body, /not a verdict on your policy/); assert.doesNotMatch(body, /Verification could not complete|rejected|did not pass/i);
}));

test('inspect: another workflow, another event or a changed run identity is refused', () => inTemp(async () => {
  for (const patch of [{ path: '.github/workflows/other.yml' }, { event: 'push' }, { head_sha: 'nope' }, { id: 1.5 }]) {
    const w = world(); Object.assign(w.context.payload.workflow_run, patch);
    await assert.rejects(notify.inspect(w), /Unexpected source verification workflow/);
  }
  const w = world({ runOverride: { head_sha: OTHER } });
  await assert.rejects(notify.inspect(w), /Source workflow identity changed/);
}));

test('inspect: no current pull request, a closed one or a moved head means nobody is told', () => inTemp(async () => {
  for (const options of [{ associated: false }, { pull: { state: 'closed' } }, { pull: { merged: true } }, { pull: { head: { sha: OTHER } } },
    { pull: { base: { ref: 'main', repo: { full_name: 'someone/fork' } } } }]) {
    const w = world(options); await notify.inspect(w);
    assert.equal(w.outputs.process, 'false', JSON.stringify(options)); assert.ok(!fs.existsSync('notify-source.json'));
  }
}));

test('inspect: an API failure while resolving the pull request fails the job instead of staying silent', () => inTemp(async () => {
  const w = world();
  w.github.rest.pulls.listFiles = async () => { throw new Error('GitHub API unavailable'); };
  await assert.rejects(notify.inspect(w), /GitHub API unavailable/);
  assert.ok(!fs.existsSync('notify-source.json'));
}));

test('inspect: a pull request that changes files outside the submission surface is rejected from the API alone, without the artifact', () => inTemp(async () => {
  const w = world({ files: ['TableGeneration/Submission/Policy.lean', '.github/workflows/table-generation-submission.yml'] });
  await notify.inspect(w);
  assert.equal(w.outputs.process, 'true'); assert.equal(w.outputs.download, 'false');
  const source = JSON.parse(fs.readFileSync('notify-source.json', 'utf8'));
  assert.match(source.refusal, /outside the submission surface/); assert.equal(source.pr.number, 7);
  await notify.post(w);
  assert.equal(w.comments.comments.length, 1);
  assert.match(w.comments.comments[0].body, /### Rejected: submission not accepted/); assert.match(w.comments.comments[0].body, /@contributor, your policy/);
}));

test('post: a rejected policy is reported once, in place on a re-run, from the artifact as data', () => inTemp(async () => {
  const w = world();
  await notify.inspect(w);
  fs.mkdirSync('artifacts');
  fs.writeFileSync('artifacts/table-generation-submission-result.json', JSON.stringify(result(failed('forshor', "ForShor's build of the policy template failed: error: x"))));
  await notify.post(w); await notify.post(w);
  assert.deepEqual(w.comments.calls, ['create']);
  const b = w.comments.comments[0].body;
  assert.match(b, /### Rejected: proof check failed/); assert.match(b, /@contributor, your policy did not pass/); assert.match(b, /ForShor's build of the policy template failed/);
  assert.ok(b.includes(RUN_URL));
}));

test('post: a missing, unreadable, oversized or contradictory result is "could not complete", never a verdict', () => inTemp(async () => {
  for (const write of [() => {}, () => fs.writeFileSync('artifacts/table-generation-submission-result.json', '{not json'),
    () => fs.writeFileSync('artifacts/table-generation-submission-result.json', ' '.repeat(1100000)),
    () => fs.writeFileSync('artifacts/table-generation-submission-result.json', JSON.stringify({ status: 'success', checks: [] }))]) {
    fs.rmSync('artifacts', { recursive: true, force: true }); fs.mkdirSync('artifacts'); write();
    const w = world(); await notify.inspect(w); await notify.post(w);
    assert.match(w.comments.comments[0].body, /### Verification could not complete/);
    assert.match(w.comments.comments[0].body, /not a verdict on your policy/);
  }
}));

test('post: a cancelled or timed-out run says so, and never blames the policy', () => inTemp(async () => {
  for (const [conclusion, text] of [['cancelled', /cancelled/], ['timed_out', /time limit/]]) {
    const w = world({ conclusion }); await notify.inspect(w); await notify.post(w);
    assert.match(w.comments.comments[0].body, text); assert.doesNotMatch(w.comments.comments[0].body, /did not pass verification/);
  }
}));

test('post: no author (a deleted account) still posts, without a mention', () => inTemp(async () => {
  const w = world({ pull: { user: null } }); await notify.inspect(w);
  fs.mkdirSync('artifacts');
  fs.writeFileSync('artifacts/table-generation-submission-result.json', JSON.stringify(result(failed('cert', 'x'))));
  await notify.post(w);
  assert.ok(!/@(?!\u200b)/.test(w.comments.comments[0].body));
}));

test('the dry-run command prints the comment and posts nothing', () => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'forshor-notify-dry-'));
  fs.writeFileSync(path.join(dir, 'table-generation-submission-result.json'), JSON.stringify(result(failed('cert', 'the kernel said no'))));
  const out = require('node:child_process').execFileSync('node', [path.join(__dirname, 'ci/notify_submitters.js'), '--dry-run', `--dir=${dir}`, '--login=contributor', `--sha=${HEAD}`, '--run-id=123'], { encoding: 'utf8' });
  assert.match(out, /### Rejected: proof check failed/); assert.match(out, /the kernel said no/);
  assert.throws(() => require('node:child_process').execFileSync('node', [path.join(__dirname, 'ci/notify_submitters.js')], { stdio: 'pipe' }));
  fs.rmSync(dir, { recursive: true, force: true });
});

// ---- the workflow's trust boundary
const workflow = fs.readFileSync(path.join(__dirname, '..', '.github/workflows/notify-submitters.yml'), 'utf8');
const stripComments = text => text.split('\n').filter(l => !l.trim().startsWith('#')).join('\n');
const code = stripComments(workflow);

test('the workflow can only comment: no secret, no identity token, no write to contents or checks, read-only elsewhere', () => {
  assert.match(code, /^permissions: \{\}$/m, 'nothing by default');
  const job = code.slice(code.indexOf('    permissions:\n'), code.indexOf('    steps:'));
  const granted = [...job.matchAll(/^      ([a-z-]+): (read|write)$/gm)].map(m => `${m[1]}:${m[2]}`).sort();
  assert.deepEqual(granted, ['actions:read', 'checks:read', 'contents:read', 'pull-requests:write']); // checks:read only reads the quota step's failure annotation
  assert.doesNotMatch(code, /secrets\./); assert.doesNotMatch(code, /id-token/); assert.doesNotMatch(code, /contents: write|checks: write|issues: write/);
  assert.doesNotMatch(code, /google-github-actions|PUBLISHER_/);
});

test('the workflow runs trusted main, never the submission, and treats the artifact as data', () => {
  const checkouts = [...code.matchAll(/uses: actions\/checkout@[0-9a-f]{40}\n        with:\n([\s\S]*?)(?=\n      - name:|\n$)/g)];
  assert.equal(checkouts.length, 1, 'one checkout');
  assert.match(checkouts[0][1], /ref: main/); assert.match(checkouts[0][1], /persist-credentials: false/);
  assert.doesNotMatch(checkouts[0][1], /workflow_run\.head_(sha|branch|repository)|pull_request\.head|github\.head_ref|refs\/pull/);
  assert.match(code, /name: \$\{\{ steps\.source\.outputs\.artifact \}\}/); assert.match(code, /run-id: \$\{\{ github\.event\.workflow_run\.id \}\}/);
  for (const step of code.split('\n      - name: ').slice(1)) {
    if (/^\s*run:/m.test(step) || /\n        run:/.test(step)) assert.doesNotMatch(step, /\$\{\{\s*github\.event\./, 'no event field is interpolated into a shell command');
  }
  assert.ok(code.indexOf('scripts/test_notify_submitters.js') < code.indexOf('.inspect('), 'the tests run before anything is posted');
  assert.doesNotMatch(code, /(?:python3?|node|sh|bash) +artifacts\//, 'nothing from the artifact is executed');
});

test('the workflow reports progress and completed pull-request verifications of the policy submission workflow', () => {
  assert.match(code, /workflows: \[Policy submission\]/); assert.match(code, /types: \[requested, in_progress, completed\]/);
  assert.match(code, /workflow_run\.event == 'pull_request'/);
  assert.match(code, /github\.event\.action != 'completed'/);
  // action_required is a reported conclusion (the workflow filter and REPORTED must agree).
  assert.match(code, /\["success","failure","timed_out","cancelled","startup_failure","action_required"\]/);
  assert.match(code, /group: forshor-notify-\$\{\{ github\.event\.workflow_run\.head_sha \}\}/);
  assert.match(code, /cancel-in-progress: false/);
});

test('the publisher still runs this module\'s tests and keeps its own boundaries', () => {
  const publish = fs.readFileSync(path.join(__dirname, '..', '.github/workflows/publish-results.yml'), 'utf8');
  assert.match(publish, /node --test scripts\/test_notify_submitters\.js/);
  assert.doesNotMatch(publish, /pull_request_target/);
});

// ---- the optional summary.tex: its rules are named in plain words, and a summary-only pull request is told why
test('classify: a broken summary rule is a rejection of the file, named "summary"; a changed-files verdict about the pair is a verdict', () => {
  const rule = 'summary.tex is 120,000 bytes; the limit is 102,400 bytes (100 KiB).';
  assert.deepEqual(notify.classify({ conclusion: 'failure', result: result(failed('summary', rule)) }), { outcome: 'rejected', stage: 'summary', reason: rule });
  for (const details of ['only TableGeneration/Submission/Policy.lean (and the optional TableGeneration/Submission/summary.tex) may change; also changed: README.md',
                         'a submission needs a policy: TableGeneration/Submission/summary.tex changed but TableGeneration/Submission/Policy.lean did not.']) {
    assert.equal(notify.classify({ conclusion: 'failure', result: result([{ name: 'changed files', status: 'failure', details }]) }).outcome, 'rejected', details);
  }
});

test('buildComment: a summary-rule rejection says it is about the file, not the policy, and shows the rule', () => {
  const body = notify.buildComment({ outcome: 'rejected', login: 'contributor', headSha: HEAD, runUrl: RUN_URL, stage: 'summary',
    reason: 'summary.tex contains the control character U+0000 (character 5); only tab, line feed and carriage return are allowed.' });
  assert.match(body, /### Rejected: submission not accepted/);
  assert.match(body, /@contributor, commit `a{7}` was not accepted because its optional summary file breaks a rule\. Your policy itself was not judged/);
  assert.match(body, /summary\.tex contains the control character U\+0000/);
  assert.match(body, /never compiled or run/);
  assert.doesNotMatch(body, /your policy did not pass verification/);
});

test('buildComment: hostile summary text in a rule message cannot mention, break the fence or inject', () => {
  const body = notify.buildComment({ outcome: 'rejected', login: 'contributor', headSha: HEAD, runUrl: RUN_URL, stage: 'summary',
    reason: '```\n@everyone <script>alert(1)</script> \\write18{rm -rf /}\n```' });
  assert.ok(!body.includes('@everyone'), 'mentions are neutralised');
  assert.equal(body.split('```').length - 1, 2, 'the fence the comment opens is the only fence');
});

test('inspect: a summary-only pull request is refused from the API alone, in plain words', () => inTemp(async () => {
  const w = world({ files: ['TableGeneration/Submission/summary.tex'] });
  await notify.inspect(w);
  assert.equal(w.outputs.process, 'true'); assert.equal(w.outputs.download, 'false');
  const source = JSON.parse(fs.readFileSync('notify-source.json', 'utf8'));
  assert.match(source.refusal, /summary\.tex alone is not a submission/);
  await notify.post(w);
  assert.match(w.comments.comments[0].body, /### Rejected: submission not accepted/);
}));

test('inspect: a policy with a notes.tex beside it is refused, naming the allowed pair', () => inTemp(async () => {
  const w = world({ files: ['TableGeneration/Submission/Policy.lean', 'TableGeneration/Submission/summary.tex', 'TableGeneration/Submission/notes.tex'] });
  await notify.inspect(w);
  const source = JSON.parse(fs.readFileSync('notify-source.json', 'utf8'));
  assert.match(source.refusal, /notes\.tex/); assert.match(source.refusal, /Policy\.lean and the optional .*summary\.tex/);
}));

test('inspect: a policy with its summary.tex is an ordinary submission pull request', () => inTemp(async () => {
  const w = world({ files: ['TableGeneration/Submission/Policy.lean', 'TableGeneration/Submission/summary.tex'] });
  await notify.inspect(w);
  assert.equal(w.outputs.process, 'true'); assert.equal(w.outputs.download, 'true');
  assert.equal(JSON.parse(fs.readFileSync('notify-source.json', 'utf8')).refusal, null);
}));

test('memory and time guard stops never say to fix a proof', () => {
  for (const [stage, details, cause] of [
    ['memory', 'killed: memory 12.04 GB > cap 12.0 GB', 'memory'],
    ['replay', 'killed: memory 10.14 GB > cap 10.0 GB', 'memory'],
    ['cert', 'killed: memory 12.04 GiB > cap 12.0 GiB', 'memory'],
    ['timeout', 'the stage exceeded its deadline', 'timed_out'],
    ['replay', 'killed: timeout 900 s', 'timed_out'],
  ]) {
    const verdict = notify.classify({ conclusion: 'failure', result: result(failed(stage, details)) });
    assert.equal(verdict.outcome, 'incomplete'); assert.equal(verdict.cause, cause);
    const b = body(verdict);
    assert.match(b, /not a verdict on your policy/);
    assert.doesNotMatch(b, /Rejected|Fix the problem/);
    if (cause === 'memory') {
      assert.match(b, /### Stopped: memory limit reached/);
      assert.match(b, /We're working towards supporting submissions that need more memory/);
      assert.match(body({ ...verdict, staleBase: false }), /maintainer can retry/);
      assert.doesNotMatch(b, /maintainer can retry/, 'a base that may have moved is not promised a re-run');
    } else assert.match(b, /### Stopped: time limit reached/);
  }
});

test('queued, verifying and verified update one comment; progress uses job status, never an artifact', () => inTemp(async () => {
  const w = world({ conclusion: null, action: 'requested', runOverride: { status: 'queued' } });
  fs.mkdirSync('artifacts');
  fs.writeFileSync('artifacts/table-generation-submission-result.json', JSON.stringify(result(failed('forshor', 'unrelated proof failure'))));
  await notify.inspect(w); await notify.post(w);
  assert.equal(w.outputs.download, 'false');
  assert.match(w.comments.comments[0].body, /### Queued — waiting for verification/);
  // A workflow marked in_progress can still have its verification job queued.
  w.context.payload.action = 'in_progress'; w.run.status = 'in_progress';
  w.jobs.push({ name: 'Verify submission with Lean', status: 'queued' });
  await notify.inspect(w); await notify.post(w);
  assert.match(w.comments.comments[0].body, /### Queued/);
  w.jobs[0].status = 'in_progress';
  await notify.inspect(w); await notify.post(w);
  assert.match(w.comments.comments[0].body, /### Verifying/);
  w.run.status = 'completed'; w.run.conclusion = 'success';
  w.context.payload.action = 'completed'; w.context.payload.workflow_run.conclusion = 'success';
  await notify.inspect(w); await notify.post(w);
  assert.equal(w.outputs.download, 'false');
  assert.equal(w.comments.comments.length, 1);
  const b = w.comments.comments[0].body;
  assert.match(b, /### Verification passed/);
  assert.match(b, /check on this PR for publication status/);
  assert.doesNotMatch(b, /unrelated proof failure|### Submission accepted/);
  assert.ok(b.startsWith(notify.statusMarkerOf(HEAD)));
}));

test('a queued comment becomes a memory stop in the same comment', () => inTemp(async () => {
  const w = world({ conclusion: null, action: 'requested', runOverride: { status: 'queued' } });
  await notify.inspect(w); await notify.post(w);
  w.run.status = 'completed'; w.run.conclusion = 'failure';
  w.context.payload.action = 'completed'; w.context.payload.workflow_run.conclusion = 'failure';
  fs.mkdirSync('artifacts');
  fs.writeFileSync('artifacts/table-generation-submission-result.json', JSON.stringify(result(failed('memory', 'killed: memory 12.04 GB > cap 12.0 GB'))));
  await notify.inspect(w); await notify.post(w);
  assert.equal(w.comments.comments.length, 1);
  assert.match(w.comments.comments[0].body, /### Stopped: memory limit reached/);
  assert.match(w.comments.comments[0].body, /12.04 GB/);
}));

test('delayed events use current progress and never overwrite a completed status with queued', () => inTemp(async () => {
  const w = world({ conclusion: null, action: 'requested', runOverride: { status: 'queued' } });
  await notify.inspect(w);
  w.run.status = 'in_progress'; w.jobs.push({ name: 'Verify submission with Lean', status: 'in_progress' });
  await notify.post(w);
  assert.match(w.comments.comments[0].body, /### Verifying/);
  w.run.status = 'completed'; w.run.conclusion = 'success';
  await notify.post(w);
  assert.equal(w.comments.calls.length, 1, 'an already inspected progress event cannot overwrite a terminal result');
  await notify.inspect(w); await notify.post(w);
  assert.match(w.comments.comments[0].body, /### Verification passed/, 'an old event inspected late reads current state');
}));

test('post rechecks attempt, PR head and workflow identity after inspection', () => inTemp(async () => {
  for (const alter of [w => w.run.run_attempt++, w => { w.pr.head.sha = OTHER; }, w => { w.pr.state = 'closed'; },
    w => { w.run.path = '.github/workflows/other.yml'; }, w => { w.run.event = 'push'; }]) {
    const w = world(); await notify.inspect(w); alter(w); await notify.post(w);
    assert.equal(w.comments.calls.length, 0);
  }
}));

test('an older run for the same commit cannot overwrite the newer run status', () => inTemp(async () => {
  const w = world(); await notify.inspect(w);
  w.github.rest.actions.listWorkflowRuns = async () => ({ data: { workflow_runs: [{ ...w.run, id: 124 }] } });
  await notify.post(w);
  assert.equal(w.comments.calls.length, 0);
}));

test('verified status can finish an existing comment after publication closes the PR, but never creates one on a closed PR', () => inTemp(async () => {
  const w = world({ conclusion: 'success' });
  await notify.inspect(w); await notify.post(w);
  const publication = { id: 99, body: `<!-- forshor-publication:${HEAD} -->\nPublished`, user: { login: 'github-actions[bot]' } };
  w.comments.comments.push(publication);
  w.comments.comments[0].body = `${notify.statusMarkerOf(HEAD)}\nQueued`;
  w.pr.state = 'closed';
  await notify.inspect(w); await notify.post(w);
  assert.match(w.comments.comments[0].body, /### Verification passed/);
  assert.equal(w.comments.comments[1], publication, 'publisher comment is independent');
  const closed = world({ conclusion: 'success', pull: { state: 'closed' } });
  await notify.inspect(closed); await notify.post(closed);
  assert.equal(closed.comments.calls.length, 0);
}));

// ---- a run stopped by the per-account submission limit (admission) is not a run that "ended without a result"
const QUOTA_STEP = 'Check submission quota before setup';
const verifyJob = (steps) => [{ name: 'Verify submission with Lean', status: 'completed', conclusion: 'failure', steps }];

test('quota: the comment says nothing was checked, it is not a verdict, and what to do (wait, then push or re-run), not "nothing to change"', () => {
  const b = notify.buildComment({ outcome: 'incomplete', login: 'contributor', headSha: HEAD, runUrl: RUN_URL, cause: 'quota' });
  assert.ok(b.startsWith(`<!-- forshor-notify:${HEAD}:incomplete -->\n### Not started: submission limit reached`));
  assert.match(b, /@contributor, commit `aaaaaaa` was not checked/); assert.match(b, /not a verdict on your policy/);
  assert.match(b, /wait for .*earlier verification/i); assert.match(b, /open a new submission pull request from the current `main`/);
  assert.doesNotMatch(b, /You do not need to change anything|ended without a result|by a maintainer/);
  assert.ok(b.includes(`(${RUN_URL})`));
});

const CHECK_RUN = `https://api.github.com/repos/${REPO}/check-runs/777`;
const gateJob = (steps, extra = {}) => [{ name: 'Verify submission with Lean', status: 'completed', conclusion: 'failure', check_run_url: CHECK_RUN, steps, ...extra }];
const GATE_FAILED = [{ name: QUOTA_STEP, status: 'completed', conclusion: 'failure' }, { name: 'Checkout submission', status: 'completed', conclusion: 'skipped' }];
// GitHub wraps a thrown message: "Unhandled error: Error: <message>".
const wrapped = message => [{ annotation_level: 'failure', message: `Unhandled error: Error: ${message}` }];
const instant = async () => {};

test('inspect/post: a run stopped by a real limit (quota_* code) is reported as the submission limit, with no artifact fetched', () => inTemp(async () => {
  for (const code of ['quota_active', 'quota_hour', 'quota_day']) {
    const w = world({ jobs: gateJob(GATE_FAILED), annotations: wrapped(`[admission:${code}] This GitHub account has reached 6 admitted verification attempts. Admission details: https://example.test`) });
    await notify.inspect({ ...w, sleep: instant });
    assert.equal(w.outputs.process, 'true'); assert.equal(w.outputs.download, 'false');
    await notify.post(w);
    assert.match(w.comments.comments[0].body, /### Not started: submission limit reached/, code);
    assert.doesNotMatch(w.comments.comments[0].body, /ended without a result/);
  }
}));

test('an admission failure that is not a limit is never reported as a submission limit (an uncoded text, and every code)', () => inTemp(async () => {
  const observed = 'Admission decision is unavailable; stopped before Lean setup. Retry the verification later.';
  const cases = [['legacy text', observed, /GitHub did not deliver the admission decision in time/]];
  for (const [code, why] of [['unavailable', /did not deliver/], ['cancelled', /cancelled/], ['busy', /too busy/], ['stale', /already moved on/], ['api_error', /API failed/], ['refused', /without a decision/]])
    cases.push([code, `[admission:${code}] anything`, why]);
  for (const [name, message, why] of cases) {
    const w = world({ jobs: gateJob(GATE_FAILED), annotations: wrapped(message) });
    await notify.inspect({ ...w, sleep: instant }); await notify.post(w);
    const body = w.comments.comments[0].body;
    assert.match(body, /### Not started: the admission check did not finish/, name); assert.match(body, why, name);
    assert.doesNotMatch(body, /submission limit reached|is at a submission limit \(/, name);
    assert.match(body, /not a verdict on your policy/); assert.doesNotMatch(body, /ended without a result/);
    assert.equal(w.outputs.download, 'false', name);
  }
}));

test('when the quota step failed but its message cannot be read, the comment names both possibilities instead of claiming a limit', () => inTemp(async () => {
  for (const annotations of [null, new Error('Resource not accessible by integration'), wrapped('something unrelated'), wrapped('[admission:invented] x')]) {
    const w = world({ jobs: gateJob(GATE_FAILED), annotations });
    await notify.inspect({ ...w, sleep: instant }); await notify.post(w);
    const body = w.comments.comments[0].body;
    assert.match(body, /### Not started: the admission check did not finish/);
    assert.match(body, /reason could not be read/); assert.match(body, /Either this account is at a submission limit .* or the platform's admission check failed/);
    assert.doesNotMatch(body, /### Not started: submission limit reached/);
  }
}));

test('a finished run whose job is not yet settled is read again, and the admission stop is then found', () => inTemp(async () => {
  const w = world({ jobs: [], annotations: wrapped('[admission:unavailable] x') });
  const reads = [
    gateJob([{ name: QUOTA_STEP, status: 'in_progress', conclusion: null }], { status: 'in_progress', conclusion: null }),
    gateJob([{ name: QUOTA_STEP, status: 'completed', conclusion: null }]),
    gateJob(GATE_FAILED),
  ];
  const slept = [];
  w.github.rest.actions.listJobsForWorkflowRunAttempt = async () => ({ data: { jobs: reads.length > 1 ? reads.shift() : reads[0] } });
  await notify.inspect({ ...w, sleep: async ms => { slept.push(ms); } });
  assert.deepEqual(slept, [10000, 20000]);
  assert.equal(w.outputs.download, 'false');
  await notify.post(w);
  assert.match(w.comments.comments[0].body, /did not deliver the admission decision/);
}));

test('a failed run whose job never settles, or is not an admission stop, logs what was seen and is reported as before', () => inTemp(async () => {
  const w = world({ jobs: gateJob([{ name: QUOTA_STEP, status: 'in_progress', conclusion: null }], { status: 'in_progress', conclusion: null }) });
  const slept = [];
  await notify.inspect({ ...w, sleep: async ms => { slept.push(ms); } });
  assert.deepEqual(slept, [10000, 20000, 30000]); assert.equal(w.outputs.download, 'true');
  assert.ok(w.infos.some(line => /not an admission stop.*Check submission quota before setup=in_progress\/null/.test(line)), JSON.stringify(w.infos));
  const hostile = world({ jobs: gateJob([{ name: 'x\n::error::injected', status: 'completed', conclusion: 'failure' }]) });
  await notify.inspect({ ...hostile, sleep: instant });
  assert.ok(hostile.infos.every(line => !/\n/.test(line)) && hostile.infos.every(line => !line.includes('::error::')));
}));

test('inspect/post: a failure after the quota step passed is unchanged (artifact fetched, generic wording)', () => inTemp(async () => {
  const w = world({ jobs: verifyJob([{ name: QUOTA_STEP, status: 'completed', conclusion: 'success' }, { name: 'Run verifier', status: 'completed', conclusion: 'failure' }]) });
  await notify.inspect(w);
  assert.equal(w.outputs.download, 'true');
  await notify.post(w);
  assert.match(w.comments.comments[0].body, /### Verification could not complete/);
}));

// ---- the verifier's own "could not complete" sentence marks an incomplete verification, whatever stage names the check.
// Strings are the tree route's check details; the memory text is its limit wording.
const NOT_A_VERDICT = 'the verification could not complete (not a verdict on the policy): ';
const unfinished = (stage, rest) => ({ conclusion: 'failure', result: result(failed(stage, NOT_A_VERDICT + rest)) });
const TIME_LIMIT = "time limit reached while proving the full board's qubit count";
const TIME_LIMIT_STAGES = `${TIME_LIMIT} (Lean seconds by stage: kernel 44, document 6, audit 2.8, qubits 10.5, widths 7; 2400 s elapsed of the 2400 s budget)`;
const MAX_REC_DEPTH = 'the kernel did not confirm the widths the price uses: line 22: maximum recursion depth has been reached\nuse `set_option maxRecDepth <num>` to increase limit';

test('a tree-route limit stop is incomplete with its cause, whatever the stage is called', () => {
  for (const stage of ['full-qubits', 'widths', 'kernel', 'document', 'audit', 'qubits']) {
    for (const rest of [TIME_LIMIT, TIME_LIMIT_STAGES])
      assert.deepEqual(notify.classify(unfinished(stage, rest)), { outcome: 'incomplete', cause: 'timed_out', stage, reason: NOT_A_VERDICT + rest });
    assert.equal(notify.classify(unfinished(stage, 'memory limit (16384 MB) reached while checking the submission')).cause, 'memory');
  }
});

// ---- The stop table: stop -> check name -> notifier class. Each row is asserted here and in scripts/test_contributor_cli.py (the CLI wording).
// A stop that repeating the same submission cannot change (a Lean recursion, heartbeat or stack limit included) carries its note straight after the verifier's sentence.
const DET = '[deterministic: running the same submission again gives the same result; it is not a verdict on the policy, report it to the maintainers] ';
const STOP_TABLE = [
  // [stop, check name, rest of the details, outcome, cause]
  ['time limit', 'full-qubits', TIME_LIMIT, 'incomplete', 'timed_out'],
  ['time limit (stage seconds)', 'kernel', TIME_LIMIT_STAGES, 'incomplete', 'timed_out'],
  ['memory limit', 'kernel', 'memory limit (16384 MB) reached while checking the submission', 'incomplete', 'memory'],
  ['recursion depth', 'verification', DET + 'stage widths: ' + MAX_REC_DEPTH, 'incomplete', 'deterministic'],
  ['toolchain', 'verification', 'stage toolchain: OSError: No space left on device', 'incomplete', 'tool'],
  ['setup', 'verification', 'stage setup: --forshor-tree must name a built ForShor checkout with the tree route', 'incomplete', 'tool'],
  ['the sentence without the note, any check name', 'widths', MAX_REC_DEPTH, 'incomplete', 'tool'],
  ['transient exception', 'verification', 'OSError: disk full', 'incomplete', 'tool'],
  ['mirror disagrees', 'verification', DET + 'the Python mirror disagrees with the kernel-checked submission', 'incomplete', 'deterministic'],
  ['no price at the board width', 'verification', DET + 'ForShor printed no Lean-model price at the board width 2048', 'incomplete', 'deterministic'],
  ['negative extra qubits', 'verification', DET + 'the price claims fewer qubits than the two operands', 'incomplete', 'deterministic'],
  ['peak extras differ', 'verification', DET + "the full board's peak extra differs between the exponent widths ({4095: 416, 4096: 417}); ForShor's claim states one number for both", 'incomplete', 'deterministic'],
  ['RecursionError', 'verification', DET + 'RecursionError: maximum recursion depth exceeded', 'incomplete', 'deterministic'],
  ['audit binding', 'verification', DET + 'stage audit: the kernel did not bind the printed document to the submission', 'incomplete', 'deterministic'],
  ['axiom obligation missing', 'verification', DET + 'stage axioms: an obligation is missing from the axiom report', 'incomplete', 'deterministic'],
  ['mirror disagrees (sentence only)', 'mirror', 'the Python mirror disagrees with the kernel-checked submission', 'incomplete', 'tool'],
];

test('every row of the stop table is classified as the table says', () => {
  for (const [stop, stage, rest, outcome, cause] of STOP_TABLE)
    assert.deepEqual(notify.classify(unfinished(stage, rest)), { outcome, cause, stage, reason: NOT_A_VERDICT + rest }, stop);
  const bandText = 'the verification could not complete (a tool failed, not a verdict on the policy): x';
  for (const stage of ['verification', 'forshor'])
    assert.equal(notify.classify({ conclusion: 'failure', result: result(failed(stage, bandText)) }).cause, 'tool', stage);
});

test('a deterministic stop never says "nothing to change"; limits and tool stops say it is not a verdict on the policy', () => {
  for (const [stop, stage, rest, , cause] of STOP_TABLE) {
    const b = body(notify.classify(unfinished(stage, rest)));
    if (cause === 'deterministic') {
      assert.match(b, /### Verification stopped \(deterministic\)/, stop);
      assert.match(b, /Running the same policy again gives the same stop, so do not retry unchanged/, stop);
      assert.match(b, /report it to the maintainers/, stop);
      assert.match(b, /admission slot/, stop);
      assert.doesNotMatch(b.replace(/```text[\s\S]*?```/, ''), /nothing to change|do not need to change|not a verdict|Fix the problem|Rejected/i, stop);
      assert.ok(!/^the verification could not complete/m.test(b), stop);                   // the generic lead-in is not shown for these stops
    } else {
      assert.match(b, /not a verdict on your policy/, stop);
      assert.doesNotMatch(b, /Fix the problem|Rejected/, stop);
    }
  }
});

test('verdicts carry the verifier prefix, which the comment does not repeat', () => {
  const kernel = 'Rejected: ' + 'x.lean:3:1: error: type mismatch';
  const c = notify.classify({ conclusion: 'failure', result: result(failed('kernel', kernel)) });
  assert.deepEqual([c.outcome, c.stage, c.reason], ['rejected', 'kernel', kernel]);
  const b = body(c);
  assert.match(b, /```text\nx\.lean:3:1: error: type mismatch\n```/); assert.doesNotMatch(b, /```text\nRejected: /);
  assert.doesNotMatch(body({ outcome: 'rejected', stage: 'forshor', reason: 'Rejected: Rejected: x' }), /```text\nRejected: Rejected/, 'only the verifier\'s own prefix is dropped, once');
});

test('the deterministic note is not repeated in the comment, and the stop says not to retry unchanged', () => {
  const c = notify.classify(unfinished('verification', DET + 'stage kernel: deterministic timeout'));
  assert.equal(c.cause, 'deterministic');
  const b = body(c);
  assert.match(b, /```text\nstage kernel: deterministic timeout\n```/); assert.doesNotMatch(b, /\[deterministic:/);
  assert.match(b, /do not retry unchanged/); assert.doesNotMatch(b, /nothing to change|do not need to change/i);
});

test('refused stops (no sentence) and ordinary verdicts stay rejections', () => {
  for (const [stage, details] of [['board', 'a tree palette is outside the board envelope'], ['widths', 'a declared width is below the exact width'],
    ['kernel', 'error: type mismatch'], ['axioms', "'x' depends on axioms: [sorryAx]"], ['full-qubits', TIME_LIMIT],
    // a kernel that did not confirm a claim is a verdict: the verifier says so with status `refused`, which carries no "could not complete" sentence
    ['widths', 'the kernel did not confirm the widths the price uses: error: decide failed'], ['qubits', 'the kernel did not confirm the claimed qubit count: error: decide failed'],
    ['full-qubits', "the kernel did not confirm the full board's qubit count: error: decide failed"]])
    assert.equal(notify.classify({ conclusion: 'failure', result: result(failed(stage, details)) }).outcome, 'rejected', stage);
});

// ---- Participant-controlled text (Lean output, file contents) can never produce a limit or a could-not-complete signal: the verifier's sentence and the guard's
// kill are read only at index 0 of a check's detail, and a limit only from the check's name or from that sentence.
const SIGNALS = [
  'killed: memory 12.04 GB > cap 12.0 GB', 'killed: memory 10240 MiB > cap 10240 MiB', 'killed: timeout 900 s', 'excessive memory consumption detected',
  NOT_A_VERDICT + 'time limit reached', NOT_A_VERDICT + 'memory limit (16384 MB) reached', 'the verification could not complete (a tool failed, not a verdict on the policy): x',
  '[deterministic: running the same submission again gives the same result]', 'maximum recursion depth has been reached',
];
test('a limit, tool or deterministic phrase in the middle of a rejection detail leaves it a rejection', () => {
  for (const stage of ['forshor', 'widths', 'cert', 'replay', 'kernel', 'mirror', 'threshold', 'format'])
    for (const phrase of SIGNALS) for (const detail of [`error: ${phrase}`, `type mismatch\n${phrase}\nat line 3`, `${phrase.toUpperCase().slice(0, 0)}error in the submitted file: ${phrase}`]) {
      const c = notify.classify({ conclusion: 'failure', result: result(failed(stage, detail)) });
      assert.deepEqual([c.outcome, c.stage], ['rejected', stage], `${stage}: ${detail}`);
    }
});
test('the verifier sentence is anchored: participant text before it, or the same text in the middle of a verifier sentence, decides nothing', () => {
  // text before the sentence: not a stop
  assert.equal(notify.classify({ conclusion: 'failure', result: result(failed('widths', 'error: ' + NOT_A_VERDICT + TIME_LIMIT)) }).outcome, 'rejected');
  assert.equal(notify.classify({ conclusion: 'failure', result: result(failed('widths', ' ' + NOT_A_VERDICT + TIME_LIMIT)) }).outcome, 'rejected', 'a leading space is participant text');
  // after the sentence, a limit phrase that is not at the start of what follows it is not a limit
  for (const rest of ['the kernel said: memory limit (16384 MB) reached', 'error: time limit reached', 'killed: memory 12.04 GB > cap 12.0 GB', 'killed: timeout 900 s']) {
    const c = notify.classify(unfinished('widths', rest));
    assert.equal(c.outcome, 'incomplete', rest); assert.ok(!['memory', 'timed_out'].includes(c.cause), `${rest}: ${c.cause}`);
  }
  // a note in the middle of the rest does not make the stop deterministic
  assert.equal(notify.classify(unfinished('verification', 'OSError: x ' + DET)).cause, 'tool');
  assert.equal(notify.classify(unfinished('verification', DET + 'x')).cause, 'deterministic');
  assert.equal(notify.classify({ conclusion: 'failure', result: result(failed('verification', DET + 'x')) }).cause, 'tool', 'a note without the verifier sentence before it');
  assert.equal(notify.classify({ conclusion: 'failure', result: result(failed('verification', 'x ' + DET)) }).cause, 'tool', 'a note not at the start');
});
test('the real signals still classify', () => {
  const c = (stage, details) => notify.classify({ conclusion: 'failure', result: result(failed(stage, details)) });
  assert.equal(c('memory', 'anything').cause, 'memory'); assert.equal(c('timeout', 'anything').cause, 'timed_out');
  assert.equal(c('replay', 'killed: memory 12.04 GiB > cap 12.0 GiB').cause, 'memory'); assert.equal(c('cert', 'killed: timeout 900 s (more text)').cause, 'timed_out');
  assert.equal(c('widths', NOT_A_VERDICT + 'memory limit (16384 MB) reached').cause, 'memory'); assert.equal(c('widths', NOT_A_VERDICT + 'time limit reached').cause, 'timed_out');
  assert.equal(c('verification', 'x').cause, 'tool'); assert.equal(c('trees', 'x').cause, 'tool'); assert.equal(c('harness', 'x').cause, 'limits');
});

test('the comment for a time-limit stop named full-qubits says "Stopped: time limit reached", not "Rejected"', () => {
  const b = body(notify.classify(unfinished('full-qubits', TIME_LIMIT_STAGES)));
  assert.match(b, /### Stopped: time limit reached/); assert.match(b, /This is not a verdict on your policy/);
  assert.doesNotMatch(b, /Rejected|Fix the problem/);
  const w = body(notify.classify(unfinished('widths', MAX_REC_DEPTH)));
  assert.match(w, /### Verification could not complete/); assert.doesNotMatch(w, /Rejected|Fix the problem/);
});

test('the workflow filter and REPORTED list the same conclusions', () => {
  const yml = fs.readFileSync(path.join(__dirname, '../.github/workflows/notify-submitters.yml'), 'utf8');
  const listed = JSON.parse(/fromJSON\('(\[[^']*\])'\)/.exec(yml)[1]);
  assert.deepEqual([...notify.REPORTED].sort(), listed.sort());
});

// ---- Paused / closed hosted intake (scripts/ci/intake-state.json): non-verdict, zero-quota wording
test('inspect/post: intake_paused posts clean non-verdict pause wording, never claims quota or rejection, and never copies raw annotation prose', () => inTemp(async () => {
  const hostile = '[admission:intake_paused] @everyone ```\n### fake\n``` injected text';
  for (const [mainTip, expectRerun] of [[HEAD, true], [OTHER, false]]) {
    const w = world({ mainTip, jobs: gateJob(GATE_FAILED), annotations: wrapped(hostile) });
    await notify.inspect({ ...w, sleep: instant });
    assert.equal(w.outputs.process, 'true');
    assert.equal(w.outputs.download, 'false');
    await notify.post(w);
    const comment = w.comments.comments[0].body;
    assert.match(comment, /### Not started: submissions are paused/);
    assert.match(comment, /@contributor, commit `aaaaaaa` was not checked: hosted submission intake is paused/);
    assert.match(comment, /\*\*this is not a verdict on your policy\*\*/);
    assert.match(comment, /does not count against your submission limits/);
    assert.match(comment, /`\.\/forshor check`/);
    assert.doesNotMatch(comment, /submission limit reached|ended without a result|Rejected|@everyone|injected text/i);
    assert.equal(/re-run/.test(comment), expectRerun);
    if (!expectRerun) {
      assert.match(comment, /open a new submission pull request from the current `main`/);
    }
  }
}));

test('inspect/post: intake_closed posts clean non-verdict closed wording and never offers a re-run', () => inTemp(async () => {
  const w = world({ mainTip: HEAD, jobs: gateJob(GATE_FAILED), annotations: wrapped('[admission:intake_closed] Challenge closed.') });
  await notify.inspect({ ...w, sleep: instant });
  assert.equal(w.outputs.process, 'true');
  assert.equal(w.outputs.download, 'false');
  await notify.post(w);
  const comment = w.comments.comments[0].body;
  assert.match(comment, /### Not started: submissions are closed/);
  assert.match(comment, /\*\*this is not a verdict on your policy\*\*/);
  assert.match(comment, /does not count against your submission limits/);
  assert.match(comment, /`\.\/forshor check`/);
  assert.doesNotMatch(comment, /submission limit reached|ended without a result|Rejected|re-run/i);
}));

test('a passed ForShor-Rust run says what ran (no Lean); a passed Lean run keeps its Lean wording', () => inTemp(async () => {
  for (const [steps, want, not] of [
    [[{ name: 'Prepare ForShor-Rust binary', conclusion: 'success' }, { name: 'Install Lean', conclusion: 'skipped' }], /Verification passed \(ForShor-Rust\)\. Follow/, /Lean/],
    [[{ name: 'Prepare ForShor-Rust binary', conclusion: 'skipped' }, { name: 'Install Lean', conclusion: 'success' }], /Lean verification passed\. Follow/, /ForShor-Rust/],
  ]) {
    const w = world({ conclusion: 'success', action: 'completed', runOverride: { status: 'completed' } });
    w.jobs.push({ name: 'Verify submission with Lean', status: 'completed', steps });
    await notify.inspect(w); await notify.post(w);
    assert.equal(w.outputs.download, 'false');
    const b = w.comments.comments[0].body;
    assert.match(b, /### Verification passed/); assert.match(b, want); assert.doesNotMatch(b, not);
  }
  for (const cause of ['publication', 'stale', 'refused']) {
    const b = notify.buildComment({ outcome: 'incomplete', cause, stage: 'publisher', reason: 'x', login: 'contributor', headSha: HEAD, runUrl: RUN_URL, route: 'rust' });
    assert.doesNotMatch(b, /Lean/, cause);
    assert.match(b, /\(ForShor-Rust\)/, cause);
  }
}));
