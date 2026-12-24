'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const reporting = require('./ci/table_generation_report.js');
const publication = require('./ci/publication.js');
const lifecycle = require('./ci/pr_publication.js');
const HEAD = 'a'.repeat(40);
const context = { repo: { owner: 'zapatacomputing', repo: 'forshor-submissions' } };

test('large archived verification is read by immutable blob id and checked before use', async () => {
  const { createHash } = require('node:crypto');
  const value = { proof: 'x'.repeat(1_100_000) };
  const bytes = Buffer.from(JSON.stringify(value));
  const sha = createHash('sha1').update(`blob ${bytes.length}\0`).update(bytes).digest('hex');
  const metadata = { type: 'file', encoding: 'none', sha, size: bytes.length };
  let blob = { encoding: 'base64', content: bytes.toString('base64') };
  const github = { rest: {
    repos: { getContent: async params => {
      assert.equal(params.ref, 'submission-results');
      return { data: metadata };
    } },
    git: { getBlob: async params => {
      assert.deepEqual(params, { ...context.repo, file_sha: sha });
      return { data: blob };
    } },
  } };
  assert.deepEqual(await publication.readJson(github, context, 'verification.json'), value);
  blob = { encoding: 'base64', content: Buffer.from('changed').toString('base64') };
  await assert.rejects(publication.readJson(github, context, 'verification.json'), /identity mismatch/);
  metadata.size = 100_000_001;
  await assert.rejects(publication.readJson(github, context, 'verification.json'), /oversized/);
});

test('only a missing archive path is a cache miss; a missing identified blob is an error', async () => {
  const missing = () => { throw Object.assign(new Error('missing'), { status: 404 }); };
  const github = { rest: { repos: { getContent: missing }, git: { getBlob: missing } } };
  assert.equal(await publication.readJson(github, context, 'missing.json'), null);
  github.rest.repos.getContent = async () => ({ data: { type: 'file', encoding: 'none', sha: HEAD, size: 2 } });
  await assert.rejects(publication.readJson(github, context, 'verification.json'), /missing/);
});

test('the real archiver generates operations first and merges both policies after a conflict', async () => {
  const root = process.cwd(), directory = fs.mkdtempSync(path.join(os.tmpdir(), 'forshor-full-archive-'));
  const oldRun = process.env.SOURCE_RUN_ID, oldAttempt = process.env.SOURCE_RUN_ATTEMPT;
  const baseline = JSON.parse(fs.readFileSync('evaluation/fixtures/baseline-state.json')).archive;
  const competing = structuredClone(baseline);
  competing.policies.push({ ...structuredClone(baseline.policies[0]), policy_id: 'b'.repeat(40) });
  for (const dir of ['scripts', 'leaderboard', 'artifacts']) fs.mkdirSync(path.join(directory, dir));
  fs.copyFileSync('scripts/leaderboard.py', path.join(directory, 'scripts/leaderboard.py'));
  fs.copyFileSync('leaderboard/config.json', path.join(directory, 'leaderboard/config.json'));
  const targets = [];
  const config = JSON.parse(fs.readFileSync('leaderboard/config.json'));
  for (let k = config.target_matrix.k_min; k <= config.target_matrix.k_max; k++)
    for (const mode of config.target_matrix.modes) targets.push({ mode, k });
  const result = { schema_version: 1, challenge: 'table-generation', status: 'success',
    metadata: { head_sha: HEAD, repository: 'zapatacomputing/forshor-submissions', pr_number: '1', run_id: '123' },
    target: { configured: true, targets }, metrics: { targets: [{ mode: 'PhaseProduct', k: 2,
      arithmetic_operation_count: 0, parallel_phase_product_layer_count: 0, phase_product_count: 0,
      total_operation_count: 0, point_count: 0, program: '[]', points: '[]', point_order: '[]' }] } };
  fs.writeFileSync(path.join(directory, 'artifacts/table-generation-submission-result.json'), JSON.stringify(result));
  fs.writeFileSync(path.join(directory, 'artifacts/table-generation-results.json'), '{}');
  fs.writeFileSync(path.join(directory, 'artifacts/table-generation-results.md'), 'verified');
  fs.writeFileSync(path.join(directory, 'artifacts/table-generation-submission-source.zip'), 'source bytes');
  let head = 'first', next = 0, conflicts = 0;
  const blobs = new Map(), trees = new Map();
  const github = { paginate: async (method, params) => method(params), rest: {
    actions: { getWorkflowRunAttempt: async () => ({ data: { conclusion: 'success', head_sha: HEAD } }) },
    repos: {
      listPullRequestsAssociatedWithCommit: async () => [{ number: 1, base: { ref: 'main' }, head: { sha: HEAD } }],
      getContent: async ({ ref }) => ({ data: { encoding: 'base64', content: Buffer.from(JSON.stringify(ref === 'first' ? baseline : competing)).toString('base64') } }),
    },
    pulls: { listFiles: async () => [{ filename: 'TableGeneration/Submission/Policy.lean' }] },
    git: {
      getRef: async () => ({ data: { object: { sha: head } } }),
      getCommit: async ({ commit_sha }) => ({ data: { tree: { sha: commit_sha } } }),
      createBlob: async ({ content }) => { const sha = `blob-${++next}`; blobs.set(sha, Buffer.from(content, 'base64').toString()); return { data: { sha } }; },
      createTree: async ({ base_tree, tree }) => { const sha = `tree-${++next}`; trees.set(sha, { parent: base_tree, tree }); return { data: { sha } }; },
      createCommit: async ({ tree }) => ({ data: { sha: tree } }),
      updateRef: async ({ sha }) => { if (!conflicts++) { head = 'competing'; throw Object.assign(new Error('Conflict'), { status: 422 }); } head = sha; },
    },
  } };
  try {
    process.chdir(directory); process.env.SOURCE_RUN_ID = '123'; process.env.SOURCE_RUN_ATTEMPT = '1';
    await reporting.persistBenchmarkResults({ github, context, core: { setOutput() {} } });
    const tree = trees.get(head).tree;
    const stored = name => JSON.parse(blobs.get(tree.find(entry => entry.path === name).sha));
    const index = stored('leaderboard/results.json');
    assert.equal(index.policies.length, baseline.policies.length + 2);
    assert.ok(index.policies.some(p => p.policy_id === HEAD));
    assert.ok(index.policies.some(p => p.policy_id === 'b'.repeat(40)));
    assert.equal(stored(`results/policies/${HEAD}/operations.json`).policy_id, HEAD);
  } finally {
    process.chdir(root); fs.rmSync(directory, { recursive: true, force: true });
    if (oldRun === undefined) delete process.env.SOURCE_RUN_ID; else process.env.SOURCE_RUN_ID = oldRun;
    if (oldAttempt === undefined) delete process.env.SOURCE_RUN_ATTEMPT; else process.env.SOURCE_RUN_ATTEMPT = oldAttempt;
  }
});

test('a competing archive update rebuilds the index against the winning parent', async () => {
  const directory = fs.mkdtempSync(path.join(os.tmpdir(), 'forshor-archive-'));
  const index = path.join(directory, 'index.json');
  const parents = [], blobs = new Map(), trees = new Map();
  let head = 'first', next = 0, conflicts = 0;
  const github = { rest: { git: {
    getRef: async () => ({ data: { object: { sha: head } } }),
    getCommit: async ({ commit_sha }) => ({ data: { tree: { sha: commit_sha } } }),
    createBlob: async ({ content }) => {
      const sha = `blob-${++next}`; blobs.set(sha, JSON.parse(Buffer.from(content, 'base64'))); return { data: { sha } };
    },
    createTree: async ({ base_tree, tree }) => {
      const sha = `tree-${++next}`; trees.set(sha, { parent: base_tree, tree }); return { data: { sha } };
    },
    createCommit: async ({ tree }) => ({ data: { sha: tree } }),
    updateRef: async ({ sha }) => {
      if (!conflicts++) { head = 'competing-policy'; throw Object.assign(new Error('Not fast-forward'), { status: 422 }); }
      head = sha;
    },
  } } };
  try {
    await reporting.persistFiles(github, context, [], 'persist this policy', async parent => {
      parents.push(parent);
      fs.writeFileSync(index, JSON.stringify(parent === 'first' ? ['this-policy'] : ['other-policy', 'this-policy']));
      return [['leaderboard/results.json', index]];
    });
    assert.deepEqual(parents, ['first', 'competing-policy']);
    assert.equal(trees.get(head).parent, 'competing-policy');
    assert.deepEqual(blobs.get(trees.get(head).tree[0].sha), ['other-policy', 'this-policy']);
  } finally { fs.rmSync(directory, { recursive: true, force: true }); }
});

test('recovery resolves a closed PR through GitHub and still checks admitted files', async () => {
  const github = { paginate: async (method, params) => method(params), rest: {
    repos: { listPullRequestsAssociatedWithCommit: async () => [] },
    pulls: {
      list: async params => {
        assert.equal(params.state, 'all'); assert.equal(params.head, 'contributor:submission');
        return [{ number: 1, base: { ref: 'main' }, head: { sha: HEAD } }];
      },
      listFiles: async () => [{ filename: 'TableGeneration/Submission/Policy.lean' }],
    },
  } };
  const run = { head_sha: HEAD, head_branch: 'submission', head_repository: { owner: { login: 'contributor' } } };
  assert.deepEqual(await reporting.resolveTrustedPullRequest(github, context, run), { number: 1, headSha: HEAD });
  github.rest.pulls.listFiles = async () => [{ filename: '.github/workflows/table-generation-submission.yml' }];
  await assert.rejects(reporting.resolveTrustedPullRequest(github, context, run), /outside the submission surface/);
});

test('an old run for a PR that has moved is explicitly superseded', async () => {
  const github = { paginate: async (method, params) => method(params), rest: {
    repos: { listPullRequestsAssociatedWithCommit: async () => [{ number: 1, base: { ref: 'main' }, head: { sha: 'b'.repeat(40) } }] },
  } };
  await assert.rejects(reporting.resolveTrustedPullRequest(github, context, { head_sha: HEAD }),
    error => error.code === 'SUPERSEDED');
});

test('maintenance recovery fetches the exact completed run from GitHub and refuses untrusted selection', async () => {
  const run = { id: 123, run_attempt: 2, status: 'completed', event: 'pull_request',
    path: '.github/workflows/table-generation-submission.yml', head_sha: HEAD, conclusion: 'success' };
  const selected = { ...context, eventName: 'workflow_dispatch', ref: 'refs/heads/main', payload: { inputs: {
    source_run_id: '123', source_run_attempt: '2', head_sha: 'b'.repeat(40), conclusion: 'success',
  } } };
  const calls = [];
  const github = { rest: { actions: { getWorkflowRunAttempt: async params => { calls.push(params); return { data: run }; } } } };
  assert.equal(await publication.sourceEvent({ github, context: selected }), run);
  assert.deepEqual(calls, [{ ...context.repo, run_id: 123, attempt_number: 2 }]);
  for (const inputs of [{ source_run_id: '../other', source_run_attempt: '2' }, { source_run_id: '9007199254740993', source_run_attempt: '2' },
    { source_run_id: '123', source_run_attempt: '0' }]) {
    await assert.rejects(publication.sourceEvent({ github, context: { ...selected, payload: { inputs } } }), /exact positive/);
  }
  await assert.rejects(publication.sourceEvent({ github, context: { ...selected, ref: 'refs/heads/feature' } }), /requires main/);
  await assert.rejects(publication.sourceEvent({ github, context: { ...selected, repo: { owner: 'other', repo: 'fork' } } }), /requires main/);
  const mismatch = { rest: { actions: { getWorkflowRunAttempt: async () => ({ data: { ...run, run_attempt: 3 } }) } } };
  await assert.rejects(publication.sourceEvent({ github: mismatch, context: selected }), /exact completed/);
  mismatch.rest.actions.getWorkflowRunAttempt = async () => ({ data: { ...run, status: 'in_progress' } });
  await assert.rejects(publication.sourceEvent({ github: mismatch, context: selected }), /exact completed/);
  for (const change of [{ event: 'push' }, { path: '.github/workflows/contributor-cli.yml' }]) {
    mismatch.rest.actions.getWorkflowRunAttempt = async () => ({ data: { ...run, ...change } });
    await assert.rejects(publication.inspect({ github: mismatch, context: selected, core: {} }), /Unexpected source verification/);
  }
});

test('maintenance recovery rejects failed, cancelled, or foreign-repo attempts before planning or touching a PR', async () => {
  const run = { id: 123, run_attempt: 2, status: 'completed', event: 'pull_request',
    path: '.github/workflows/table-generation-submission.yml', head_sha: HEAD, conclusion: 'success',
    repository: { full_name: 'zapatacomputing/forshor-submissions' } };
  const selected = { ...context, eventName: 'workflow_dispatch', ref: 'refs/heads/main', actor: 'maintainer-b',
    payload: { inputs: { source_run_id: '123', source_run_attempt: '2' } } };
  const github = { rest: { actions: { getWorkflowRunAttempt: async () => ({ data: run }) } } };
  assert.equal(await publication.validateRecoverySource({ github, context: selected, core: {} }), run);
  for (const bad of [{ conclusion: 'failure' }, { conclusion: 'cancelled' }, { conclusion: 'timed_out' },
    { repository: { full_name: 'other/forshor-submissions' } }]) {
    github.rest.actions.getWorkflowRunAttempt = async () => ({ data: { ...run, ...bad } });
    await assert.rejects(publication.sourceEvent({ github, context: selected }), /exact completed successful/);
    await assert.rejects(publication.validateRecoverySource({ github, context: selected, core: {} }), /exact completed successful/);
  }
  for (const bad of [{ event: 'push' }, { path: '.github/workflows/contributor-cli.yml' }, { head_sha: 'not-a-sha' }]) {
    github.rest.actions.getWorkflowRunAttempt = async () => ({ data: { ...run, ...bad } });
    await assert.rejects(publication.validateRecoverySource({ github, context: selected, core: {} }), /Unexpected source verification/);
  }
});

test('workflow_dispatch recovery prepares a closed policy PR for a non-author maintainer and preserves exact large integers', async t => {
  const { createHash } = require('node:crypto');
  const { parseExact, stringifyExact } = require('./ci/exact_json.js');
  const root = process.cwd(), directory = fs.mkdtempSync(path.join(os.tmpdir(), 'forshor-dispatch-recovery-'));
  const oldAttempt = process.env.SOURCE_RUN_ATTEMPT;
  const identity = publication.verificationIdentity(HEAD);
  const exactFixture = parseExact(fs.readFileSync(path.join(root, 'scripts/tests/large_integer_tree_verification.json'), 'utf8'));
  const rawText = stringifyExact(exactFixture.printed.raw);
  const BIG = '1725436586697640946858688965569256363112777243042596638790631055949824';
  assert.ok(rawText.includes(BIG));
  const leanText = 'namespace PolicySubmission\nend PolicySubmission\n';
  const leanSha256 = createHash('sha256').update(leanText).digest('hex');
  const run = { id: 47276340083, run_attempt: 1, status: 'completed', event: 'pull_request',
    path: '.github/workflows/table-generation-submission.yml', head_sha: HEAD, conclusion: 'success',
    head_branch: 'submission/q0/tree-243', head_repository: { owner: { login: 'ssenge' } },
    repository: { full_name: 'zapatacomputing/forshor-submissions' } };
  const selected = { ...context, eventName: 'workflow_dispatch', ref: 'refs/heads/main', actor: 'maintainer-b',
    payload: { inputs: { source_run_id: '47276340083', source_run_attempt: '1' } } };
  const outputs = {}, beginCalls = [];
  const summary = { addHeading() { return this; }, addLink() { return this; }, addRaw() { return this; }, async write() {} };
  const core = { setOutput(k, v) { outputs[k] = v; }, summary };
  t.mock.method(lifecycle, 'begin', async args => { beginCalls.push(args); });
  const github = { paginate: async (method, params) => method(params), rest: {
    actions: { getWorkflowRunAttempt: async () => ({ data: run }) },
    repos: {
      listPullRequestsAssociatedWithCommit: async () => [],
      getContent: async ({ path: name, ref }) => {
        if (ref === 'submission-results') throw Object.assign(new Error('Not Found'), { status: 404 });
        if (name === 'TableGeneration/Submission/Policy.lean')
          return { data: { type: 'file', encoding: 'base64', content: Buffer.from(leanText).toString('base64') } };
        throw Object.assign(new Error('Not Found'), { status: 404 });
      },
    },
    pulls: {
      list: async params => {
        assert.equal(params.state, 'all');
        assert.equal(params.head, 'ssenge:submission/q0/tree-243');
        return [{ number: 243, state: 'closed', merged: false, base: { ref: 'main' }, head: { sha: HEAD } }];
      },
      get: async () => ({ data: { number: 243, user: { login: 'ssenge', id: 999 }, title: 'Tree submission',
        html_url: 'https://github.com/zapatacomputing/forshor-submissions/pull/243', created_at: '2026-12-04T00:00:00Z' } }),
      listFiles: async () => [{ filename: 'TableGeneration/Submission/Policy.lean' }],
    },
  } };
  try {
    process.chdir(directory);
    await publication.inspect({ github, context: selected, core, identitiesOf: () => [identity] });
    assert.equal(outputs.process, 'true');
    assert.equal(outputs.download, 'true');
    assert.equal(outputs.report, 'true');
    assert.equal(outputs.artifact, 'table-generation-submission-47276340083-1');
    assert.equal(beginCalls.length, 1);
    assert.deepEqual(beginCalls[0].pr, { number: 243, headSha: HEAD });
    fs.mkdirSync('artifacts', { recursive: true });
    fs.writeFileSync('artifacts/verification-identity.json', JSON.stringify(identity));
    fs.writeFileSync('artifacts/table-generation-submission-result.json', JSON.stringify({
      phase: 'full', status: 'success', kind: 'policy', challenge: 'forshor-policy',
      policy: { digest: 'd'.repeat(64) },
      metadata: { head_sha: HEAD, run_id: '47276340083', run_attempt: '1',
        repository: 'zapatacomputing/forshor-submissions', pr_number: '243' },
    }));
    const verification = { schema: 'forshor.tree-policy-verification/v1', route: 'tree', board: 'pp', publishable: true,
      digest: 'd'.repeat(64), leanSource: leanText, leanSha256, printed: { raw: '__RAW243__' }, envelope: {} };
    fs.writeFileSync('artifacts/verification.json', JSON.stringify(verification).replace('"__RAW243__"', rawText));
    process.env.SOURCE_RUN_ATTEMPT = '1';
    await publication.archive({ github, context: selected, core, identitiesOf: () => [identity] });
    const metadata = JSON.parse(fs.readFileSync('evaluation-metadata.json', 'utf8'));
    assert.equal(metadata.kind, 'policy');
    assert.equal(metadata.githubLogin, 'ssenge', 'attribution stays with the PR author, not the dispatching maintainer');
    assert.equal(metadata.runId, '47276340083');
    assert.equal(metadata.pullRequest, 243);
    assert.equal(outputs.kind, 'policy');
    const written = fs.readFileSync('artifacts/verification.json', 'utf8');
    assert.ok(written.includes(BIG), '70-digit integer survives manual recovery verbatim');
    assert.ok(!/e\+\d/.test(written), 'no large integer rewritten in exponent form');
    const parsed = parseExact(written);
    assert.equal(parsed.login, 'ssenge');
    assert.equal(parsed.ciVerification.runId, '47276340083');
    assert.equal(parsed.ciVerification.runAttempt, 1);
    assert.equal(parsed.ciVerification.pullRequest, 243);
  } finally {
    process.chdir(root);
    fs.rmSync(directory, { recursive: true, force: true });
    if (oldAttempt === undefined) delete process.env.SOURCE_RUN_ATTEMPT; else process.env.SOURCE_RUN_ATTEMPT = oldAttempt;
  }
});

test('verification failure produces a visible outcome without archiving or publishing', async t => {
  const output = {}, messages = [];
  const summary = { addHeading(x) { messages.push(x); return this; }, addRaw(x) { messages.push(x); return this; },
    addLink() { return this; }, async write() {} };
  const event = { event: 'pull_request', path: '.github/workflows/table-generation-submission.yml',
    id: 123, run_attempt: 1, head_sha: HEAD, conclusion: 'failure', html_url: 'https://github.com/run' };
  t.mock.method(fs, 'writeFileSync', () => {});
  const begin = t.mock.method(lifecycle, 'begin', async () => {});
  const github = { paginate: async (method, params) => method(params), rest: {
    actions: { getWorkflowRunAttempt: async () => ({ data: event }) },
    repos: { listPullRequestsAssociatedWithCommit: async () => [{ number: 1, base: { ref: 'main' }, head: { sha: HEAD } }] },
    pulls: { listFiles: async () => [{ filename: 'TableGeneration/Submission/Policy.lean' }] },
  } };
  await publication.inspect({ github, core: { summary, setOutput(k, v) { output[k] = v; } },
    context: { ...context, payload: { workflow_run: event } } });
  assert.equal(begin.mock.callCount(), 1, 'failed verification still attaches a trusted PR check');
  assert.equal(output.process, 'false');
  assert.match(messages.join(' '), /Published results are unchanged/);
});

test('artifact-selected PR identities and forged receipts are rejected', async () => {
  await assert.rejects(publication.inspect({ github: {}, core: {}, context: {
    ...context, payload: { workflow_run: { event: 'workflow_dispatch' } },
  } }), /Unexpected source/);
  const identity = publication.verificationIdentity(HEAD);
  const receipt = { ...identity, runId: '123', runAttempt: 1, pullRequest: 1 };
  assert.doesNotThrow(() => publication.assertReceipt(receipt, identity));
  assert.throws(() => publication.assertReceipt({ ...receipt, key: 'forged' }, identity), /Invalid trusted/);
});

test('accepted verification recovers after the original run artifact disappears', async t => {
  const identity = publication.verificationIdentity(HEAD);
  const receipt = { ...identity, runId: '123', runAttempt: 1, pullRequest: 1 };
  const index = { policies: [{ policy_id: HEAD, source: {
    repository: 'zapatacomputing/forshor-submissions', run_id: '123', pr_number: '1',
  } }] };
  const event = { id: 123, run_attempt: 1, event: 'pull_request', conclusion: 'success',
    path: '.github/workflows/table-generation-submission.yml', head_sha: HEAD };
  const output = {};
  t.mock.method(fs, 'writeFileSync', () => {});
  t.mock.method(lifecycle, 'begin', async () => {});
  const github = { paginate: async (method, params) => method(params), rest: {
    actions: {
      getWorkflowRunAttempt: async () => ({ data: event }),
      listWorkflowRunArtifacts: async () => ({ data: { artifacts: [
        { name: 'table-generation-submission-123-2', expired: false },
      ] } }),
    },
    repos: {
      listPullRequestsAssociatedWithCommit: async () => [{ number: 1, base: { ref: 'main' }, head: { sha: HEAD } }],
      getContent: async ({ path: name }) => ({ data: { encoding: 'base64', content: Buffer.from(JSON.stringify(
        name.startsWith('results/evaluations/') ? receipt : index)).toString('base64') } }),
    },
    pulls: { listFiles: async () => [{ filename: 'TableGeneration/Submission/Policy.lean' }] },
  } };
  await publication.inspect({ github, context: { ...context, payload: { workflow_run: event } },
    core: { setOutput(k, v) { output[k] = v; } } });
  assert.equal(output.process, 'true');
  assert.equal(output.download, 'false');
  assert.equal(output.artifact, 'table-generation-submission-123-2');
  github.rest.actions.listWorkflowRunArtifacts = async () => ({ data: { artifacts: [] } });
  await publication.inspect({ github, context: { ...context, payload: { workflow_run: event } },
    core: { setOutput(k, v) { output[k] = v; } } });
  assert.equal(output.download, 'false', 'modern recovery needs no surviving run artifact');
});

test('recovery derives publication only from the trusted archive and never reads replacement artifacts', async t => {
  const identity = publication.verificationIdentity(HEAD);
  const receipt = { ...identity, runId: '123', runAttempt: 1, pullRequest: 1 };
  const index = { policies: [{ policy_id: HEAD, source: {
    repository: 'zapatacomputing/forshor-submissions', run_id: '123', pr_number: '1',
  } }] };
  const originalRead = fs.readFileSync;
  const writes = new Map();
  t.mock.method(fs, 'readFileSync', (name, ...args) => {
    if (name === 'publication-source.json') return JSON.stringify({ run: { id: 123 }, pr: { headSha: HEAD, number: 1 } });
    assert.ok(!String(name).startsWith('artifacts/'), 'replacement artifacts must not be used as verification');
    return originalRead(name, ...args);
  });
  t.mock.method(fs, 'writeFileSync', (name, content) => writes.set(name, content));
  const github = { rest: {
    repos: { getContent: async ({ path: name }) => ({ data: { encoding: 'base64', content: Buffer.from(JSON.stringify(
      name.startsWith('results/evaluations/') ? receipt : index)).toString('base64') } }) },
    pulls: { get: async () => ({ data: { user: { login: 'contributor' }, html_url: 'https://github.com/zapatacomputing/forshor-submissions/pull/1', created_at: '2026-01-01T00:00:00Z' } }) },
  } };
  const summary = { addHeading() { return this; }, addLink() { return this; }, addRaw() { return this; }, async write() {} };
  await publication.archive({ github, context, core: { summary, setOutput() {} } });
  const metadata = JSON.parse(writes.get('evaluation-metadata.json'));
  assert.equal(metadata.runId, '123');
  assert.equal(metadata.headSha, HEAD);
  assert.equal(metadata.evaluationKey, publication.evaluationKey(identity));
});

test('a verification made under older rules is refused, and a trusted marker records why for the pull request notice', async t => {
  const written = new Map(), original = fs.readFileSync;
  t.mock.method(fs, 'readFileSync', (name, ...args) => {
    if (name === 'publication-source.json') return JSON.stringify({ run: { id: 123 }, pr: { headSha: HEAD, number: 1 } });
    if (name === 'artifacts/verification-identity.json') return JSON.stringify({ ...publication.verificationIdentity(HEAD), fingerprint: 'f'.repeat(64) });
    return original(name, ...args);
  });
  t.mock.method(fs, 'writeFileSync', (name, content) => written.set(name, content));
  const github = { rest: { repos: { getContent: async () => { throw Object.assign(new Error('Not Found'), { status: 404 }); } } } };
  await assert.rejects(publication.archive({ github, context, core: {} }), /Verification configuration changed/);
  assert.deepEqual(JSON.parse(written.get('publication-stale.json')), { schema: 'forshor.publication-stale/v1' });
});

// ---- a fingerprint main carries over (verification_identity.py CARRIED): a result already PUBLISHED under it (receipt, archive record) stays\n// published; a new verification under it is refused as stale
const { createHash } = require('node:crypto');
const underFingerprint = fingerprint => ({ schema: 'forshor-verification/v1', headSha: HEAD, fingerprint,
  key: createHash('sha256').update(`forshor-verification/v1\n${HEAD}\n${fingerprint}`).digest('hex') });
const CARRIED = underFingerprint('c'.repeat(64));
const carrying = () => [publication.verificationIdentity(HEAD), CARRIED];
const notCarrying = () => [publication.verificationIdentity(HEAD)];

test('the accepted identities start with main\'s own', () => {
  assert.deepEqual(publication.acceptedIdentities(HEAD)[0], publication.verificationIdentity(HEAD));
  assert.ok(publication.acceptedIdentities(HEAD).slice(1).every(i => i.headSha === HEAD && i.fingerprint !== publication.verificationIdentity(HEAD).fingerprint));
});

function freshArchive(t, marker, { kind = 'table' } = {}) {
  const writes = new Map(), original = fs.readFileSync;
  t.mock.method(fs, 'existsSync', () => false);
  t.mock.method(fs, 'readFileSync', (name, ...args) => {
    if (name === 'publication-source.json') return JSON.stringify({ run: { id: 123 }, pr: { headSha: HEAD, number: 1 } });
    if (name === 'artifacts/verification-identity.json') return JSON.stringify(marker);
    if (name === 'artifacts/table-generation-submission-result.json') return JSON.stringify({ phase: 'full', status: 'success', kind,
      metadata: { head_sha: HEAD, run_id: 123, repository: 'zapatacomputing/forshor-submissions', pr_number: 1, run_attempt: 1 } });
    return original(name, ...args);
  });
  t.mock.method(fs, 'writeFileSync', (name, content) => writes.set(name, content));
  t.mock.method(reporting, 'persistBenchmarkResults', async () => {});
  process.env.SOURCE_RUN_ATTEMPT = '1';
  t.after(() => { delete process.env.SOURCE_RUN_ATTEMPT; });
  const github = { rest: {
    repos: { getContent: async () => { throw Object.assign(new Error('Not Found'), { status: 404 }); } },
    pulls: { get: async () => ({ data: { user: { login: 'contributor' }, html_url: 'https://github.com/zapatacomputing/forshor-submissions/pull/1', created_at: '2026-01-01T00:00:00Z' } }) },
  } };
  const summary = { addHeading() { return this; }, addLink() { return this; }, addRaw() { return this; }, async write() {} };
  return { writes, github, core: { summary, setOutput() {} } };
}

test('a new verification whose marker is under a carried fingerprint is not published: it ran on an earlier base', async t => {
  for (const kind of ['table', 'policy']) {
    const f = freshArchive(t, CARRIED, { kind });
    const policyPublication = require('./ci/policy_publication.js');
    const prepare = t.mock.method(policyPublication, 'prepare', async () => {});
    await assert.rejects(publication.archive({ github: f.github, context, core: f.core, identitiesOf: carrying }),
      /Verification configuration changed on main since this verification started; open a new submission pull request from the current main/);
    assert.deepEqual(JSON.parse(f.writes.get('publication-stale.json')), { schema: 'forshor.publication-stale/v1' });
    assert.equal(prepare.mock.callCount(), 0, `${kind}: nothing is prepared for publication`);
    assert.ok(!f.writes.has('artifacts/verification-receipt.json'));
    t.mock.restoreAll();
  }
});

test('a maintainer recovery on main archives a verification under a carried fingerprint (a preflight refusal left no receipt)', async t => {
  const f = freshArchive(t, CARRIED);
  const recovery = { ...context, eventName: 'workflow_dispatch', ref: 'refs/heads/main' };
  await publication.archive({ github: f.github, context: recovery, core: f.core, identitiesOf: carrying });
  const receipt = JSON.parse(f.writes.get('artifacts/verification-receipt.json'));
  assert.equal(receipt.fingerprint, CARRIED.fingerprint);
  assert.ok(!f.writes.has('publication-stale.json'));
});

test('a carried-fingerprint verification is still refused as stale outside a maintainer recovery on main', async t => {
  for (const ctx of [{ ...context, eventName: 'workflow_run' }, { ...context, eventName: 'workflow_dispatch', ref: 'refs/heads/other' }]) {
    const f = freshArchive(t, CARRIED);
    await assert.rejects(publication.archive({ github: f.github, context: ctx, core: f.core, identitiesOf: carrying }), /Verification configuration changed/);
    t.mock.restoreAll();
  }
  for (const marker of [underFingerprint('e'.repeat(64)), { ...CARRIED, key: publication.verificationIdentity(HEAD).key }]) {
    const f = freshArchive(t, marker);
    const recovery = { ...context, eventName: 'workflow_dispatch', ref: 'refs/heads/main' };
    await assert.rejects(publication.archive({ github: f.github, context: recovery, core: f.core, identitiesOf: carrying }), /Verification configuration changed/);
    t.mock.restoreAll();
  }
});

test('a new verification under main\'s own identity is published while main carries an earlier fingerprint', async t => {
  const f = freshArchive(t, publication.verificationIdentity(HEAD));
  await publication.archive({ github: f.github, context, core: f.core, identitiesOf: carrying });
  const receipt = JSON.parse(f.writes.get('artifacts/verification-receipt.json'));
  assert.equal(receipt.fingerprint, publication.verificationIdentity(HEAD).fingerprint);
  assert.ok(!f.writes.has('publication-stale.json'));
});

test('a marker under any other fingerprint, or a carried one when main carries nothing, is still refused as stale', async t => {
  for (const [marker, identitiesOf] of [[underFingerprint('e'.repeat(64)), carrying], [{ ...CARRIED, key: publication.verificationIdentity(HEAD).key }, carrying],
    [CARRIED, notCarrying]]) {
    const f = freshArchive(t, marker);
    await assert.rejects(publication.archive({ github: f.github, context, core: f.core, identitiesOf }), /Verification configuration changed/);
    assert.deepEqual(JSON.parse(f.writes.get('publication-stale.json')), { schema: 'forshor.publication-stale/v1' });
    t.mock.restoreAll();
  }
});

test('a receipt archived under a carried fingerprint is reused, keyed as it was published', async t => {
  const receipt = { ...CARRIED, runId: '123', runAttempt: 1, pullRequest: 1 };
  const index = { policies: [{ policy_id: HEAD, source: { repository: 'zapatacomputing/forshor-submissions', run_id: '123', pr_number: '1' } }] };
  const asked = [];
  const github = { rest: {
    repos: { getContent: async ({ path: name }) => {
      asked.push(name);
      if (name === `results/evaluations/${CARRIED.key}.json`) return { data: { encoding: 'base64', content: Buffer.from(JSON.stringify(receipt)).toString('base64') } };
      if (name === 'leaderboard/results.json') return { data: { encoding: 'base64', content: Buffer.from(JSON.stringify(index)).toString('base64') } };
      throw Object.assign(new Error('Not Found'), { status: 404 });
    } },
    pulls: { get: async () => ({ data: { user: { login: 'contributor' }, html_url: 'https://github.com/zapatacomputing/forshor-submissions/pull/1', created_at: '2026-01-01T00:00:00Z' } }) },
  } };
  const original = fs.readFileSync, writes = new Map();
  t.mock.method(fs, 'readFileSync', (name, ...args) => {
    if (name === 'publication-source.json') return JSON.stringify({ run: { id: 123 }, pr: { headSha: HEAD, number: 1 } });
    assert.ok(!String(name).startsWith('artifacts/'), 'a reused verification reads no artifact');
    return original(name, ...args);
  });
  t.mock.method(fs, 'writeFileSync', (name, content) => writes.set(name, content));
  const summary = { addHeading() { return this; }, addLink() { return this; }, addRaw() { return this; }, async write() {} };
  await publication.archive({ github, context, core: { summary, setOutput() {} }, identitiesOf: carrying });
  assert.equal(JSON.parse(writes.get('evaluation-metadata.json')).evaluationKey, publication.evaluationKey(CARRIED));
  assert.equal(asked[0], `results/evaluations/${publication.verificationIdentity(HEAD).key}.json`, 'main\'s own identity is asked for first');
});

for (const mode of ['PhaseProduct', 'PhaseTripleProduct']) test(`an archived ${mode} verification stamped under a carried fingerprint is found by inspect and recovered by archive, without verifying again`, async t => {
  const policyPublication = require('./ci/policy_publication.js');
  const receipt = { ...CARRIED, runId: '123', runAttempt: 1, pullRequest: 1 };
  const base = `results/policy-submissions/${HEAD}`;
  const files = { 'leaderboard/policy-submissions.json': { schema: 'forshor.policy-archive/v1', policies: [{ policy_id: HEAD, path: base,
    source: { repository: 'zapatacomputing/forshor-submissions', run_id: '123', pr_number: 1 } }] },
    [`${base}/verification.json`]: { schema: 'forshor.policy-verification/v1', mode, board: mode === 'PhaseProduct' ? 'pp' : 'ptp', ciVerification: receipt } };
  const event = { id: 123, run_attempt: 1, event: 'pull_request', conclusion: 'success',
    path: '.github/workflows/table-generation-submission.yml', head_sha: HEAD };
  const github = { paginate: async (method, params) => method(params), rest: {
    actions: { getWorkflowRunAttempt: async () => ({ data: event }), listWorkflowRunArtifacts: async () => ({ data: { artifacts: [] } }) },
    repos: {
      listPullRequestsAssociatedWithCommit: async () => [{ number: 1, base: { ref: 'main' }, head: { sha: HEAD } }],
      getContent: async ({ path: name }) => {
        if (!files[name]) throw Object.assign(new Error('Not Found'), { status: 404 });
        return { data: { encoding: 'base64', content: Buffer.from(JSON.stringify(files[name])).toString('base64') } };
      },
    },
    pulls: { listFiles: async () => [{ filename: 'TableGeneration/Submission/Policy.lean' }] },
  } };
  const output = {}, original = fs.readFileSync;
  t.mock.method(fs, 'writeFileSync', () => {});
  t.mock.method(lifecycle, 'begin', async () => {});
  t.mock.method(fs, 'readFileSync', (name, ...args) => name === 'publication-source.json'
    ? JSON.stringify({ run: { id: 123 }, pr: { headSha: HEAD, number: 1 } }) : original(name, ...args));
  const prepare = t.mock.method(policyPublication, 'prepare', async () => {});
  const core = { setOutput(k, v) { output[k] = v; } };
  await publication.inspect({ github, context: { ...context, payload: { workflow_run: event } }, core, identitiesOf: carrying });
  assert.equal(output.download, 'false');
  await publication.inspect({ github, context: { ...context, payload: { workflow_run: event } }, core, identitiesOf: notCarrying });
  assert.equal(output.download, 'true', 'with nothing carried the stamp does not match main');
  await publication.archive({ github, context, core, identitiesOf: carrying });
  const { identity, recovered } = prepare.mock.calls[0].arguments[0];
  assert.deepEqual(identity, CARRIED);
  assert.deepEqual(recovered.receipt, receipt);
});

// ---- Windowed order-finding submissions (Wave 2: verified PRs + artifacts, zero GCS writes yet) ----
function validWindowedResult(overrides = {}) {
  return {
    schema: 'forshor.windowed-submission-result/v1',
    status: 'verified',
    engineEpoch: 'ab1f8887b1b50e56',
    subject: {
      snapshot: HEAD,
      scheduleDigest: '1'.repeat(64),
      sourceSha256: '2'.repeat(64),
    },
    composableDesign: {
      ppProvider: 'shaved-pp',
      ptpProvider: 'ptp21',
      shiftedAdd: true,
      synthesis: 'mixed_fallback',
      readout: 'semiclassical',
    },
    leanCheck: {
      mode: 'forshor_windowed_policy_submission',
      compiledSubmission: true,
      verified: true,
      forshor: '6230a6a4981a3395f9d195edd571e5e3b91863c9',
    },
    pricingBreakdown: {
      totalT: 7945488060,
      livePeakQubits: 887083,
      tKind: 'expected',
    },
    authenticatedScore: {
      schema: 'forshor.authenticated-window-score/v1',
      status: 'authenticated-score',
      recoveryVerified: true,
      score: {
        totalT: 7945488060,
        livePeakQubits: 887083,
        tKind: 'expected',
        windows: 157,
      },
    },
    unrankedSourceModelReference: {
      T: 7949344108,
      ranked: false,
      conflatedWithParticipantScore: false,
    },
    verifierSeal: '3'.repeat(64),
    ...overrides,
  };
}

test('kind === windowed validates windowed-submission-result.json, sets kind=windowed, writes summary, and never falls through to table', async t => {
  const identity = publication.verificationIdentity(HEAD);
  const writes = new Map(), outputs = {}, original = fs.readFileSync;
  const windowedDoc = validWindowedResult();
  t.mock.method(fs, 'existsSync', () => false);
  t.mock.method(fs, 'readFileSync', (name, ...args) => {
    if (name === 'publication-source.json') return JSON.stringify({ run: { id: 123 }, pr: { headSha: HEAD, number: 1 } });
    if (name === 'artifacts/verification-identity.json') return JSON.stringify(identity);
    if (name === 'artifacts/table-generation-submission-result.json') return JSON.stringify({
      phase: 'full', status: 'success', kind: 'windowed',
      metadata: { head_sha: HEAD, run_id: '123', repository: 'zapatacomputing/forshor-submissions', pr_number: '1', run_attempt: '2' },
    });
    if (name === 'artifacts/windowed-submission-result.json') return JSON.stringify(windowedDoc);
    return original(name, ...args);
  });
  t.mock.method(fs, 'writeFileSync', (name, content) => writes.set(name, content));
  const persist = t.mock.method(reporting, 'persistBenchmarkResults', async () => { throw new Error('must not persist table results'); });
  process.env.SOURCE_RUN_ATTEMPT = '2';
  t.after(() => { delete process.env.SOURCE_RUN_ATTEMPT; });
  const github = { rest: { repos: { getContent: async () => { throw Object.assign(new Error('Not Found'), { status: 404 }); } } } };
  const summary = { addHeading() { return this; }, addLink() { return this; }, addRaw() { return this; }, async write() {} };
  await publication.archive({ github, context, core: { summary, setOutput(k, v) { outputs[k] = v; } }, identitiesOf: () => [identity] });
  assert.equal(outputs.kind, 'windowed');
  assert.equal(persist.mock.callCount(), 0);
  assert.ok(!writes.has('evaluation-metadata.json'), 'windowed must not write table evaluation-metadata.json');
  assert.ok(!writes.has('artifacts/verification-receipt.json'), 'windowed must not write table receipt');
  const sum = JSON.parse(writes.get('windowed-publication-summary.json'));
  assert.equal(sum.schema, 'forshor.windowed-publication-summary/v1');
  assert.equal(sum.kind, 'windowed');
  assert.equal(sum.headSha, HEAD);
  assert.equal(sum.pullRequest, 1);
  assert.equal(sum.runId, '123');
  assert.equal(sum.runAttempt, 2);
  assert.equal(sum.totalT, 7945488060);
  assert.equal(sum.livePeakQubits, 887083);
  assert.equal(sum.tKind, 'expected');
  assert.equal(sum.leanCheck.compiledSubmission, true);
  assert.equal(sum.recoveryVerified, true);
  assert.equal(sum.gcsPublished, false);
  assert.equal(sum.leaderboardPolicy, 'unified-order-finding');
});

for (const [label, mutator, pattern] of [
  ['wrong schema', d => ({ ...d, schema: 'other/v1' }), /schema/],
  ['unverified status', d => ({ ...d, status: 'pending' }), /not verified/],
  ['unverified recovery', d => ({ ...d, authenticatedScore: { ...d.authenticatedScore, recoveryVerified: false } }), /recovery/],
  ['snapshot mismatch', d => ({ ...d, subject: { ...d.subject, snapshot: 'b'.repeat(40) } }), /subject does not match/],
  ['price mismatch', d => ({ ...d, pricingBreakdown: { ...d.pricingBreakdown, totalT: 1 } }), /disagrees/],
  ['conflated reference', d => ({ ...d, unrankedSourceModelReference: { ...d.unrankedSourceModelReference, ranked: true } }), /reference/],
  ['hostile selector', d => ({ ...d, composableDesign: { ...d.composableDesign, ppProvider: '@victim' } }), /composableDesign/],
]) {
  test(`kind === windowed rejects forged or incomplete artifact: ${label}`, async t => {
    const identity = publication.verificationIdentity(HEAD);
    const writes = new Map(), outputs = {}, original = fs.readFileSync;
    const badDoc = mutator(validWindowedResult());
    t.mock.method(fs, 'existsSync', () => false);
    t.mock.method(fs, 'readFileSync', (name, ...args) => {
      if (name === 'publication-source.json') return JSON.stringify({ run: { id: 123 }, pr: { headSha: HEAD, number: 1 } });
      if (name === 'artifacts/verification-identity.json') return JSON.stringify(identity);
      if (name === 'artifacts/table-generation-submission-result.json') return JSON.stringify({
        phase: 'full', status: 'success', kind: 'windowed',
        metadata: { head_sha: HEAD, run_id: '123', repository: 'zapatacomputing/forshor-submissions', pr_number: '1', run_attempt: '1' },
      });
      if (name === 'artifacts/windowed-submission-result.json') return JSON.stringify(badDoc);
      return original(name, ...args);
    });
    t.mock.method(fs, 'writeFileSync', (name, content) => writes.set(name, content));
    process.env.SOURCE_RUN_ATTEMPT = '1';
    t.after(() => { delete process.env.SOURCE_RUN_ATTEMPT; });
    const github = { rest: { repos: { getContent: async () => { throw Object.assign(new Error('Not Found'), { status: 404 }); } } } };
    const summary = { addHeading() { return this; }, addLink() { return this; }, addRaw() { return this; }, async write() {} };
    await assert.rejects(
      publication.archive({ github, context, core: { summary, setOutput(k, v) { outputs[k] = v; } }, identitiesOf: () => [identity] }),
      pattern,
    );
    assert.equal(outputs.kind, undefined);
    assert.ok(!writes.has('windowed-publication-summary.json'));
    assert.ok(!writes.has('evaluation-metadata.json'));
  });
}
