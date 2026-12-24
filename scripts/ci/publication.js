'use strict';

// Runs only from trusted main. Submitted Lean/source archives are never executed.
const fs = require('node:fs');
const { execFileSync } = require('node:child_process');
const { createHash } = require('node:crypto');
const reporting = require('./table_generation_report.js');
const { parseExact } = require('./exact_json.js');
const prPublication = require('./pr_publication.js');
const { retrying } = require('./github_retry.js');
const policyPublication = require('./policy_publication.js');
const REPOSITORY = 'zapatacomputing/forshor-submissions';
const sha = value => /^[a-f0-9]{40}$/.test(value);
const WINDOWED_RESULT_SCHEMA = 'forshor.windowed-submission-result/v1';
const WINDOWED_SUMMARY_SCHEMA = 'forshor.windowed-publication-summary/v1';
const SHA256 = /^[a-f0-9]{64}$/;
const EPOCH16 = /^[a-f0-9]{16}$/;
const SAFE_TOKEN = /^[A-Za-z0-9._-]+$/;

function verificationIdentity(head) {
  return JSON.parse(execFileSync('python3', ['scripts/ci/verification_identity.py', '--head', head], { encoding: 'utf8' }));
}

// The identities under which a result of `head` may already be PUBLISHED: main's own first, then `head` under each
// fingerprint main carries over (verification_identity.py CARRIED). Only a published receipt or archive record is looked up
// under a carried identity; a new verification's marker must be main's own identity (`archive`).
function acceptedIdentities(head) {
  return JSON.parse(execFileSync('python3', ['scripts/ci/verification_identity.py', '--head', head, '--accepted'], { encoding: 'utf8' }));
}

function evaluationKey(identity) {
  const hash = createHash('sha256').update(`forshor-evaluation/v1\n${identity.key}\n`);
  for (const path of ['evaluation/estimate.py', 'evaluation/requirements.lock']) hash.update(fs.readFileSync(path));
  return hash.digest('hex');
}

async function readJson(github, context, path) {
  let data;
  try {
    ({ data } = await github.rest.repos.getContent({ ...context.repo, path, ref: 'submission-results' }));
  } catch (error) {
    if (error.status === 404) return null;
    throw error;
  }
  if (Array.isArray(data) || (data.type && data.type !== 'file')) throw new Error('Expected a versioned archive file');
  // GitHub omits Contents API payloads above 1 MB. Read the exact blob it identified,
  // rather than following a download URL or re-reading a branch that may have moved.
  if (data.encoding === 'none') {
    if (!sha(data.sha) || !Number.isSafeInteger(data.size) || data.size < 0 || data.size > 100_000_000)
      throw new Error('Invalid or oversized archive blob');
    const { data: blob } = await github.rest.git.getBlob({ ...context.repo, file_sha: data.sha });
    if (blob.encoding !== 'base64' || typeof blob.content !== 'string') throw new Error('Expected a base64 archive blob');
    const bytes = Buffer.from(blob.content, 'base64');
    const hash = createHash('sha1').update(`blob ${bytes.length}\0`).update(bytes).digest('hex');
    if (bytes.length !== data.size || hash !== data.sha) throw new Error('Archive blob identity mismatch');
    return parseExact(bytes.toString('utf8'));
  }
  if (data.encoding !== 'base64' || typeof data.content !== 'string') throw new Error('Expected a versioned archive file');
  return parseExact(Buffer.from(data.content, 'base64').toString('utf8'));
}

async function acceptedReceipt(github, context, identity) {
  const receipt = await readJson(github, context, `results/evaluations/${identity.key}.json`);
  if (!receipt) return null;
  assertReceipt(receipt, identity);
  const index = await readJson(github, context, 'leaderboard/results.json');
  const policy = index?.policies.find(p => p.policy_id === identity.headSha);
  return policy?.source.repository === REPOSITORY && policy.source.run_id === receipt.runId
    && Number(policy.source.pr_number) === receipt.pullRequest ? receipt : null;
}

// The first trusted verification archived under an accepted identity, in order, with the identity it was found under.
async function trustedVerification(github, context, identities) {
  for (const identity of identities) {
    const receipt = await acceptedReceipt(github, context, identity);
    if (receipt) return { identity, receipt };
    const recovered = await policyPublication.accepted({ github, context, identity, readJson });
    if (recovered) return { identity, recovered };
  }
  return {};
}

// Maintenance recovery selects only a run/attempt. GitHub supplies all acceptance data; callers cannot provide a head, PR, or result.
async function sourceEvent({ github, context }) {
  if (context.eventName !== 'workflow_dispatch') return context.payload.workflow_run;
  const inputs = context.payload.inputs || {};
  const valid = value => typeof value === 'string' && /^[1-9][0-9]*$/.test(value) && Number.isSafeInteger(Number(value));
  if (context.ref !== 'refs/heads/main' || `${context.repo.owner}/${context.repo.repo}` !== REPOSITORY
      || !valid(inputs.source_run_id) || !valid(inputs.source_run_attempt))
    throw new Error('Maintenance recovery requires main and an exact positive run/attempt');
  const { data: run } = await github.rest.actions.getWorkflowRunAttempt({
    ...context.repo, run_id: Number(inputs.source_run_id), attempt_number: Number(inputs.source_run_attempt),
  });
  if (run.id !== Number(inputs.source_run_id) || run.run_attempt !== Number(inputs.source_run_attempt)
      || run.status !== 'completed' || run.conclusion !== 'success'
      || (run.repository?.full_name && run.repository.full_name !== REPOSITORY))
    throw new Error('Recovery must use the exact completed successful verification attempt');
  return run;
}

async function validateRecoverySource({ github: client, context, core }) {
  const github = retrying(client, core);
  const event = await sourceEvent({ github, context });
  if (!event || event.event !== 'pull_request' || event.path !== '.github/workflows/table-generation-submission.yml'
      || !Number.isSafeInteger(event.id) || !Number.isSafeInteger(event.run_attempt) || !sha(event.head_sha))
    throw new Error('Unexpected source verification workflow');
  return event;
}

async function inspect({ github: client, context, core, identitiesOf = acceptedIdentities }) {
  const github = retrying(client, core);
  const event = await validateRecoverySource({ github, context, core });
  // Bind recovery to the original attempt, even after the source is rerun.
  const { data: run } = await github.rest.actions.getWorkflowRunAttempt({
    ...context.repo, run_id: event.id, attempt_number: event.run_attempt,
  });
  if (run.id !== event.id || run.run_attempt !== event.run_attempt || run.event !== event.event
      || run.path !== event.path || run.head_sha !== event.head_sha || run.conclusion !== event.conclusion)
    throw new Error('Source workflow identity changed');
  let pr;
  try {
    pr = await reporting.resolveTrustedPullRequest(github, context, run);
  } catch (error) {
    if (error.code !== 'SUPERSEDED') throw error;
    await core.summary.addHeading('Superseded submission').addRaw('The PR now has a newer commit. This old result will not be archived or published.').write();
    core.setOutput('process', 'false');
    return;
  }
  fs.writeFileSync('publication-source.json', JSON.stringify({ run, pr }));
  core.setOutput('report', 'true');
  await prPublication.begin({ github, context, run, pr });
  if (run.conclusion !== 'success') {
    await core.summary.addHeading('Submission not accepted').addRaw(
      `Verification concluded **${run.conclusion}**. Published results are unchanged.\n\n`
    ).addLink('Verification details', run.html_url).write();
    core.setOutput('process', 'false');
    return;
  }
  const found = await trustedVerification(github, context, identitiesOf(pr.headSha));
  const receipt = found.receipt || found.recovered?.receipt;
  let artifact = `table-generation-submission-${run.id}-${event.run_attempt}`;
  if (receipt) {
    // Modern workflows skip download entirely once the trusted archive owns
    // verification. For an older, frozen workflow YAML that still downloads,
    // choose a surviving artifact only as unused data. Its contents cannot
    // grant reuse or replace the trusted archived result.
    const { data } = await github.rest.actions.listWorkflowRunArtifacts({ ...context.repo, run_id: run.id, per_page: 100 });
    const available = data.artifacts.filter(a => !a.expired && a.name.startsWith(`table-generation-submission-${run.id}-`));
    artifact = available.find(a => a.name === artifact)?.name || available[0]?.name || artifact;
  }
  core.setOutput('process', 'true');
  core.setOutput('download', receipt ? 'false' : 'true');
  core.setOutput('artifact', artifact);
}

function assertReceipt(receipt, identity) {
  if (!receipt || Object.entries(identity).some(([key, value]) => receipt[key] !== value)
      || !/^[1-9][0-9]*$/.test(receipt.runId) || !Number.isSafeInteger(receipt.runAttempt)
      || receipt.runAttempt < 1 || !Number.isSafeInteger(receipt.pullRequest) || receipt.pullRequest < 1)
    throw new Error('Invalid trusted verification receipt');
}

function validateWindowedResult(doc, pr) {
  if (!doc || typeof doc !== 'object' || Array.isArray(doc))
    throw new Error('Invalid windowed submission result artifact');
  if (doc.schema !== WINDOWED_RESULT_SCHEMA)
    throw new Error('Unexpected windowed submission result schema');
  if (doc.status !== 'verified')
    throw new Error('Windowed submission result is not verified');
  const auth = doc.authenticatedScore;
  if (!auth || typeof auth !== 'object' || auth.status !== 'authenticated-score'
      || auth.recoveryVerified !== true || !auth.score || typeof auth.score !== 'object')
    throw new Error('Windowed submission result lacks verified recovery score');
  const subject = doc.subject;
  if (!subject || typeof subject !== 'object' || subject.snapshot !== pr.headSha
      || !SHA256.test(subject.scheduleDigest || '') || !SHA256.test(subject.sourceSha256 || ''))
    throw new Error('Windowed submission result subject does not match verified PR head');
  const score = auth.score;
  const totalT = score.totalT, livePeakQubits = score.livePeakQubits, windows = score.windows, tKind = score.tKind;
  if (!Number.isSafeInteger(totalT) || totalT <= 0
      || !Number.isSafeInteger(livePeakQubits) || livePeakQubits <= 0
      || !Number.isSafeInteger(windows) || windows <= 0
      || !['exact', 'expected'].includes(tKind))
    throw new Error('Windowed submission result has invalid score fields');
  const pb = doc.pricingBreakdown;
  if (!pb || typeof pb !== 'object' || pb.totalT !== totalT
      || pb.livePeakQubits !== livePeakQubits || pb.tKind !== tKind)
    throw new Error('Windowed submission pricingBreakdown disagrees with authenticatedScore');
  const design = doc.composableDesign;
  if (!design || typeof design !== 'object'
      || !SAFE_TOKEN.test(design.ppProvider || '') || !SAFE_TOKEN.test(design.ptpProvider || '')
      || typeof design.shiftedAdd !== 'boolean'
      || !SAFE_TOKEN.test(design.synthesis || '') || !SAFE_TOKEN.test(design.readout || ''))
    throw new Error('Windowed submission result has invalid composableDesign selectors');
  const lean = doc.leanCheck;
  if (!lean || typeof lean !== 'object' || lean.verified !== true
      || !SAFE_TOKEN.test(lean.mode || ''))
    throw new Error('Windowed submission result lacks verified leanCheck');
  const ref = doc.unrankedSourceModelReference;
  if (!ref || typeof ref !== 'object' || ref.ranked !== false || ref.conflatedWithParticipantScore !== false)
    throw new Error('Windowed submission unranked source-model reference is corrupted');
  if (!EPOCH16.test(doc.engineEpoch || '') || !SHA256.test(doc.verifierSeal || ''))
    throw new Error('Windowed submission result is missing epoch or verifierSeal');
  return {
    totalT,
    livePeakQubits,
    windows,
    tKind,
    engineEpoch: doc.engineEpoch,
    scheduleDigest: subject.scheduleDigest,
    sourceSha256: subject.sourceSha256,
    composableDesign: {
      ppProvider: design.ppProvider,
      ptpProvider: design.ptpProvider,
      shiftedAdd: design.shiftedAdd,
      synthesis: design.synthesis,
      readout: design.readout,
    },
    leanCheck: {
      mode: lean.mode,
      compiledSubmission: lean.compiledSubmission === true,
      verified: true,
      forshor: sha(lean.forshor || '') ? lean.forshor : null,
    },
  };
}

async function archive({ github: client, context, core, identitiesOf = acceptedIdentities }) {
  const github = retrying(client, core);
  const { run, pr } = JSON.parse(fs.readFileSync('publication-source.json', 'utf8'));
  const identities = identitiesOf(pr.headSha);
  let { identity, receipt, recovered } = await trustedVerification(github, context, identities);
  if (recovered) {
    await policyPublication.prepare({ github, context, core, run, pr, identity, recovered });
    return;
  }
  const reused = Boolean(receipt);
  if (!receipt) {
    if (fs.existsSync('artifacts/reused-verification.json')) throw new Error('No trusted verification to reuse');
    const marker = JSON.parse(fs.readFileSync('artifacts/verification-identity.json', 'utf8'));
    // A new verification must have run under main's own identity (the first accepted identity). The carried identities
    // (verification_identity.py CARRIED) are read only above, to find a result that was already published: a verification
    // that ran on an earlier base is not published, and the participant re-submits from the current main.
    const own = identities[0];
    const matches = candidate => Object.entries(candidate).every(([key, value]) => marker[key] === value);
    identity = matches(own) ? own : undefined;
    // A maintainer's recovery on main (workflow_dispatch, `sourceEvent`) may archive a verification that ran under a
    // fingerprint main carries: one the publisher preflight refused before archiving, so there is no receipt to find.
    // Carried fingerprints differ from main's only by stricter refusals, and the publish step re-verifies the policy
    // cold under main's own rules, so a policy main now refuses is still refused there.
    if (!identity && context.eventName === 'workflow_dispatch' && context.ref === 'refs/heads/main')
      identity = identities.slice(1).find(matches);
    if (!identity) {
      // The PR notice (pr_publication.js) reads this to say that a re-run of the verification reuses the old base and cannot clear it.
      fs.writeFileSync('publication-stale.json', JSON.stringify({ schema: 'forshor.publication-stale/v1' }));
      throw new Error('Verification configuration changed on main since this verification started; open a new submission pull request from the current main (a new commit on the old pull request keeps its original base)');
    }
    const result = JSON.parse(fs.readFileSync('artifacts/table-generation-submission-result.json', 'utf8'));
    if (result.phase !== 'full' || result.status !== 'success'
        || result.metadata?.head_sha !== pr.headSha || String(result.metadata?.run_id) !== String(run.id)
        || result.metadata?.repository !== REPOSITORY || String(result.metadata?.pr_number) !== String(pr.number)
        || Number(result.metadata?.run_attempt) !== Number(process.env.SOURCE_RUN_ATTEMPT))
      throw new Error('Artifact is not a complete successful verification of this source attempt');
    if (result.kind === 'policy' || result.kind === 'rust-policy') {
      await policyPublication.prepare({ github, context, core, run, pr, identity, result });
      return;
    }
    if (result.kind === 'windowed') {
      const windowedResult = JSON.parse(fs.readFileSync('artifacts/windowed-submission-result.json', 'utf8'));
      const verified = validateWindowedResult(windowedResult, pr);
      const runAttempt = Number(process.env.SOURCE_RUN_ATTEMPT);
      const summaryDoc = {
        schema: WINDOWED_SUMMARY_SCHEMA,
        kind: 'windowed',
        repository: REPOSITORY,
        headSha: pr.headSha,
        pullRequest: pr.number,
        runId: String(run.id),
        runAttempt,
        artifactName: `table-generation-submission-${run.id}-${runAttempt}`,
        engineEpoch: verified.engineEpoch,
        scheduleDigest: verified.scheduleDigest,
        sourceSha256: verified.sourceSha256,
        windows: verified.windows,
        totalT: verified.totalT,
        livePeakQubits: verified.livePeakQubits,
        tKind: verified.tKind,
        composableDesign: verified.composableDesign,
        leanCheck: verified.leanCheck,
        recoveryVerified: true,
        gcsPublished: false,
        leaderboardPolicy: 'unified-order-finding',
      };
      fs.writeFileSync('windowed-publication-summary.json', JSON.stringify(summaryDoc, null, 2) + '\n');
      core.setOutput('kind', 'windowed');
      await core.summary.addHeading('Windowed order-finding submission verified')
        .addLink('Verified source run', `https://github.com/${REPOSITORY}/actions/runs/${run.id}/attempts/${runAttempt}`)
        .addRaw(`\n\nVerified **${verified.windows}** windows: \`totalT = ${verified.totalT.toLocaleString('en-US')}\` (\`${verified.tKind}\`), `
          + `\`livePeakQubits = ${verified.livePeakQubits.toLocaleString('en-US')}\`, `
          + `\`compiledSubmission = ${verified.leanCheck.compiledSubmission}\`.\n\n`
          + 'No GCS write occurred in this Wave 2 run; GCS publication into the **unified order-finding leaderboard** '
          + '(same unified order-finding leaderboard and same plots as standard ForShor order-finding submissions — no separate board) '
          + 'is enabled in the follow-up PR.\n').write();
      return;
    }
    receipt = { ...identity, runId: String(run.id), runAttempt: Number(process.env.SOURCE_RUN_ATTEMPT), pullRequest: pr.number };
    fs.writeFileSync('artifacts/verification-receipt.json', JSON.stringify(receipt));
    await reporting.persistBenchmarkResults({ github, context, core });
  }
  const { data: details } = await github.rest.pulls.get({ ...context.repo, pull_number: receipt.pullRequest });
  fs.writeFileSync('evaluation-metadata.json', JSON.stringify({
    repository: REPOSITORY, headSha: identity.headSha, runId: receipt.runId,
    githubLogin: details.user.login, pullRequestUrl: details.html_url,
    submittedAt: details.created_at, evaluationKey: evaluationKey(identity),
  }));
  core.setOutput('kind', 'table');
  await core.summary.addHeading(reused ? 'Reusing accepted verification' : 'Verified submission archived')
    .addLink('Verified source run', `https://github.com/${REPOSITORY}/actions/runs/${receipt.runId}/attempts/${receipt.runAttempt}`)
    .addRaw('\n\nThe publication step can be retried independently of Lean verification.\n').write();
}

module.exports = { inspect, archive, validateWindowedResult, verificationIdentity, acceptedIdentities, evaluationKey, assertReceipt, sourceEvent, validateRecoverySource, readJson };
