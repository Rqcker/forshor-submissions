'use strict';

// Trusted-main code only. No uploaded artifact chooses a PR, commit, or check.
const fs = require('node:fs');
const notify = require('./notify_submitters.js');
const { retrying, withRetry } = require('./github_retry.js');
const { citation } = require('./submission_citation.js');
const NAME = 'Estimate resources with Qualtran and publish results';
const CHECK_NAMES = new Set([NAME, 'Qualtran estimation and publication']);
const STATE = 'publication-check.json';
const REPOSITORY = 'zapatacomputing/forshor-submissions';
const DASHBOARD = 'https://forshor.ai';
const digest = value => typeof value === 'string' && /^[a-f0-9]{64}$/.test(value);
const WINDOWED_SUMMARY_FILE = 'windowed-publication-summary.json';
const WINDOWED_SUMMARY_SCHEMA = 'forshor.windowed-publication-summary/v1';
const SAFE_TOKEN = /^[A-Za-z0-9._-]+$/;
const ARTIFACT_NAME = /^table-generation-submission-[1-9][0-9]*-[1-9][0-9]*$/;

function workflowUrl(context) {
  const attempt = Number(process.env.GITHUB_RUN_ATTEMPT || 1);
  if (!Number.isSafeInteger(context.runId) || !Number.isSafeInteger(attempt) || attempt < 1)
    throw new Error('Missing trusted publisher run identity');
  return `https://github.com/${REPOSITORY}/actions/runs/${context.runId}/attempts/${attempt}`;
}

async function begin({ github: client, context, run, pr }) {
  const github = retrying(client);
  const sourceId = `forshor-publication:${run.id}:${run.run_attempt}`;
  const detailsUrl = workflowUrl(context);
  const externalId = `${sourceId}:${context.runId}:${Number(process.env.GITHUB_RUN_ATTEMPT || 1)}`;
  const checks = await github.paginate(github.rest.checks.listForRef, {
    ...context.repo, ref: pr.headSha, filter: 'all', per_page: 100,
  });
  // Reuse the same source-attempt check on publisher retries. Only the Actions
  // app's checks qualify; a contributor cannot nominate another check ID.
  const existing = checks.filter(c => CHECK_NAMES.has(c.name)
    && (c.external_id === sourceId || c.external_id?.startsWith(`${sourceId}:`))
    && c.head_sha === pr.headSha && c.app?.slug === 'github-actions').sort((a, b) => b.id - a.id)[0];
  const body = { ...context.repo, name: NAME, details_url: detailsUrl, external_id: externalId,
    status: 'in_progress', started_at: new Date().toISOString(),
    output: { title: 'Waiting for resource estimation and publication',
      summary: `[Publisher workflow](${detailsUrl}). The verification is being inspected. This check succeeds only after results are published.` } };
  const { data: check } = existing
    ? await github.rest.checks.update({ ...body, check_run_id: existing.id })
    : await github.rest.checks.create({ ...body, head_sha: pr.headSha });
  const state = { checkId: check.id, externalId, detailsUrl, pr, run: { id: run.id, attempt: run.run_attempt } };
  fs.writeFileSync(STATE, JSON.stringify(state));
  return state;
}

async function finishCheck(github, context, state, conclusion, title, summary) {
  await github.rest.checks.update({ ...context.repo, check_run_id: state.checkId,
    status: 'completed', conclusion, completed_at: new Date().toISOString(),
    output: { title, summary: `${summary}\n\n[Publisher workflow](${state.detailsUrl})` } });
}

function receipt(source, metadata, result) {
  const expectedPr = `https://github.com/${REPOSITORY}/pull/${source.pr.number}`;
  if (metadata.repository !== REPOSITORY || metadata.headSha !== source.pr.headSha
      || metadata.pullRequestUrl !== expectedPr || !/^[1-9][0-9]*$/.test(metadata.runId)
      || !digest(metadata.evaluationKey)) throw new Error('Publication metadata does not match the verified PR');
  if (metadata.kind === 'policy' || metadata.kind === 'rust-policy') {
    if (result.schema !== 'forshor.publication/v2' || result.kind !== metadata.kind
        || result.policy?.headSha !== metadata.headSha || result.policy?.login !== metadata.githubLogin
        || result.policy?.pull !== source.pr.number || result.policy?.digest !== metadata.policyDigest
        || !digest(metadata.policyDigest) || !/^[a-f0-9]{16}$/.test(metadata.epoch))
      throw new Error('Policy publication receipt does not match the verified policy');
  }
  // Reused evaluations refer to the original trusted verifier run. The archive,
  // not a submitted receipt, supplies that identity (publication.archive).
  if (result.alreadyPublished === true && result.evaluationKey !== undefined) {
    if (result.evaluationKey !== metadata.evaluationKey) throw new Error('Published evaluation identity does not match');
  } else if (!digest(result.snapshotId) || !Number.isFinite(Date.parse(result.updatedAt))) {
    throw new Error('Missing a complete successful publication receipt');
  }
  return result;
}

async function currentPullRequest(github, context, state) {
  const { data: pr } = await github.rest.pulls.get({ ...context.repo, pull_number: state.pr.number });
  return pr;
}

function sameHead(pr, state) {
  return pr.head?.sha === state.pr.headSha && pr.base?.ref === 'main'
    && pr.base?.repo?.full_name === REPOSITORY && !pr.merged;
}

/** The comment for an accepted and published submission. `author` is the pull request's author from the API; it is mentioned only if it is a plain login. */
function acceptedBody(state, result, metadata, author) {
  const marker = `<!-- forshor-publication:${state.pr.headSha} -->`;
  const verification = `https://github.com/${REPOSITORY}/actions/runs/${state.run.id}/attempts/${state.run.attempt}`;
  const rust = metadata.kind === 'rust-policy';
  const isPolicy = metadata.kind === 'policy' || rust;   // both are archived under policy-submissions and published to the v2 boards
  const archive = `https://github.com/${REPOSITORY}/tree/submission-results/results/${isPolicy ? 'policy-submissions' : 'policies'}/${state.pr.headSha}`;
  const snapshotPath = isPolicy ? `/results/v2/e/${metadata.epoch}/s/${result.snapshotId}/dashboard.json` : `/results/snapshots/${result.snapshotId}/dashboard.json`;
  const snapshot = result.snapshotId ? `\nSnapshot: [\`${result.snapshotId.slice(0, 12)}\`](${DASHBOARD}${snapshotPath}).` : '';
  const who = notify.mention(author);
  return `${marker}\n### Submission accepted and published\n\n`
    + `${who ? `${who}, ` : ''}${notify.PASSED[rust ? 'rust' : 'lean']} and Google confirmed publication for commit \`${state.pr.headSha}\`.\n\n`
    + `[${rust ? 'ForShor-Rust verification' : 'Lean verification'}](${verification}) · [Qualtran and publication](${state.detailsUrl}) · [Archived ${isPolicy ? 'policy' : 'table'}](${archive}) · [Published dashboard](${DASHBOARD})${snapshot}\n\n`
    + (isPolicy ? `Refresh the dashboard to see ${result.name ? `\`${result.name}\`` : 'your policy'}. A valid policy need not take first place. ` : 'Refresh the dashboard to see the latest results. A valid table need not change the winning plan. ')
    + 'Accepted submission PRs are closed without merging; their results and source remain in the archive. '
    + `Use a new submission PR for your next ${isPolicy ? 'policy' : 'table'}.`
    + (isPolicy && citation({ state, result, metadata }) ? `\n\n${citation({ state, result, metadata })}` : '');
}

function windowedSummary(source, doc) {
  if (!doc || typeof doc !== 'object' || Array.isArray(doc)
      || doc.schema !== WINDOWED_SUMMARY_SCHEMA || doc.kind !== 'windowed'
      || doc.repository !== REPOSITORY || doc.headSha !== source.pr.headSha
      || doc.pullRequest !== source.pr.number
      || String(doc.runId) !== String(source.run.id)
      || Number(doc.runAttempt) !== Number(source.run.run_attempt)
      || doc.recoveryVerified !== true
      || !Number.isSafeInteger(doc.totalT) || doc.totalT <= 0
      || !Number.isSafeInteger(doc.livePeakQubits) || doc.livePeakQubits <= 0
      || !Number.isSafeInteger(doc.windows) || doc.windows <= 0
      || !['exact', 'expected'].includes(doc.tKind)
      || !digest(doc.scheduleDigest) || !digest(doc.sourceSha256)
      || !ARTIFACT_NAME.test(doc.artifactName || '')
      || !doc.composableDesign || typeof doc.composableDesign !== 'object'
      || !SAFE_TOKEN.test(doc.composableDesign.ppProvider || '')
      || !SAFE_TOKEN.test(doc.composableDesign.ptpProvider || '')
      || typeof doc.composableDesign.shiftedAdd !== 'boolean'
      || !SAFE_TOKEN.test(doc.composableDesign.synthesis || '')
      || !SAFE_TOKEN.test(doc.composableDesign.readout || '')
      || !doc.leanCheck || typeof doc.leanCheck !== 'object'
      || doc.leanCheck.verified !== true
      || typeof doc.leanCheck.compiledSubmission !== 'boolean'
      || !SAFE_TOKEN.test(doc.leanCheck.mode || ''))
    throw new Error('Windowed publication summary does not match the verified PR');
  return doc;
}

/** The comment for a verified windowed order-finding submission (Wave 2: zero GCS writes yet; unified order-finding leaderboard follow-up). */
function windowedVerifiedBody(state, summary, author) {
  const marker = `<!-- forshor-publication:${state.pr.headSha} -->`;
  const verification = `https://github.com/${REPOSITORY}/actions/runs/${state.run.id}/attempts/${state.run.attempt}`;
  const who = notify.mention(author);
  const ds = summary.composableDesign;
  const lc = summary.leanCheck;
  return `${marker}\n### Windowed order-finding submission verified\n\n`
    + `${who ? `${who}, ` : ''}verification passed for windowed order-finding commit \`${state.pr.headSha}\`.\n\n`
    + `- **totalT:** \`${summary.totalT.toLocaleString('en-US')}\` (\`${summary.totalT}\`, \`tKind = ${summary.tKind}\`)\n`
    + `- **livePeakQubits:** \`${summary.livePeakQubits.toLocaleString('en-US')}\` (\`${summary.livePeakQubits}\`)\n`
    + `- **Windows:** \`${summary.windows}\` (\`scheduleDigest = ${summary.scheduleDigest.slice(0, 12)}\`)\n`
    + `- **Composable design:** \`ppProvider = ${ds.ppProvider}\`, \`ptpProvider = ${ds.ptpProvider}\`, `
    + `\`shiftedAdd = ${ds.shiftedAdd}\`, \`synthesis = ${ds.synthesis}\`, \`readout = ${ds.readout}\`\n`
    + `- **Lean check:** \`compiledSubmission = ${lc.compiledSubmission}\` (\`mode = ${lc.mode}\`)\n`
    + `- **Signed artifact:** [\`${summary.artifactName}\`](${verification}) (\`windowed-submission-result.json\`) · [Publisher workflow](${state.detailsUrl})\n\n`
    + 'No GCS write occurred in this run. GCS publication into the **unified order-finding leaderboard** '
    + '(windowed order-finding submissions compete in the same unified order-finding leaderboard and same plots as '
    + 'standard ForShor order-finding submissions — never a separate board) is enabled in the follow-up PR. '
    + 'This pull request remains open and is not closed automatically.\n';
}

async function commentWindowedOnce(github, context, state, summary, author) {
  const body = windowedVerifiedBody(state, summary, author);
  const marker = `<!-- forshor-publication:${state.pr.headSha} -->`;
  const comments = await github.paginate(github.rest.issues.listComments, {
    ...context.repo, issue_number: state.pr.number, per_page: 100,
  });
  const existing = comments.find(c => c.user?.login === 'github-actions[bot]' && c.body?.startsWith(marker));
  if (existing) await github.rest.issues.updateComment({ ...context.repo, comment_id: existing.id, body });
  else await github.rest.issues.createComment({ ...context.repo, issue_number: state.pr.number, body });
}

function commentWindowed(github, context, state, summary, author) {
  return withRetry(() => commentWindowedOnce(github, context, state, summary, author), { label: 'windowed verified comment' });
}

function comment(github, context, state, result, metadata, author) {
  // List, then update or create by marker: safe to repeat as a whole after an unknown outcome.
  return withRetry(() => commentOnce(github, context, state, result, metadata, author), { label: 'accepted comment' });
}

async function commentOnce(github, context, state, result, metadata, author) {
  const body = acceptedBody(state, result, metadata, author);
  const marker = `<!-- forshor-publication:${state.pr.headSha} -->`;
  const comments = await github.paginate(github.rest.issues.listComments, {
    ...context.repo, issue_number: state.pr.number, per_page: 100,
  });
  const existing = comments.find(c => c.user?.login === 'github-actions[bot]' && c.body?.startsWith(marker));
  if (existing) await github.rest.issues.updateComment({ ...context.repo, comment_id: existing.id, body });
  else await github.rest.issues.createComment({ ...context.repo, issue_number: state.pr.number, body });
}

/**
 * Lean passed but publication did not finish: tell the author it is not their policy's fault. Best effort: a failure to post must never
 * change the check or hide the original failure, and it never claims acceptance.
 */
async function tellPublicationIncomplete({ github, context, core, state, author, cause = 'publication', stage, reason }) {
  try {
    const route = publicationRoute();
    await notify.upsert({ github, context, prNumber: state.pr.number, marker: notify.markerOf(state.pr.headSha, 'incomplete'),
      body: notify.buildComment({ outcome: 'incomplete', cause, stage, reason, login: author, headSha: state.pr.headSha, runUrl: state.detailsUrl, route }) });
  } catch (error) {
    core.warning?.(`Could not post the notification: ${error.message}`);
  }
}

/** 'rust' when this publication's trusted metadata (publication.js / policy_publication.js) names a ForShor-Rust policy, else 'lean'. */
function publicationRoute() {
  try { return JSON.parse(fs.readFileSync('evaluation-metadata.json', 'utf8')).kind === 'rust-policy' ? 'rust' : 'lean'; } catch { return 'lean'; }
}

/** The earlier submission a refused duplicate repeats, from the trusted publisher's result; null unless every field is plain (a 40-hex commit, a small positive pull number, a date). */
function duplicateOf(result) {
  const d = result?.refused === true && result.stage === 'duplicate' ? result.duplicateOf : null;
  if (!d || typeof d !== 'object' || !/^[a-f0-9]{40}$/.test(d.policyId) || !Number.isSafeInteger(d.pull) || d.pull < 1
      || typeof d.createdAt !== 'string' || !/^\d{4}-\d{2}-\d{2}/.test(d.createdAt)) return null;
  return { policyId: d.policyId, pull: d.pull, date: d.createdAt.slice(0, 10), sameParticipant: d.sameParticipant === true };
}

function readDuplicate() {
  try { return duplicateOf(JSON.parse(fs.readFileSync('publication-result.json', 'utf8'))); } catch { return null; }
}

/**
 * A refusal other than a duplicate, from the trusted publisher's result: its stage label and its reason, both reduced to plain text by the
 * notifier when the comment is built. Null unless the result is a refusal with a non-empty string reason. (A duplicate has its own notice.)
 */
function refusalOf(result) {
  if (result?.refused !== true || result.stage === 'duplicate' || typeof result.reason !== 'string' || !result.reason.trim()) return null;
  return { stage: result.stage, reason: result.reason };
}

function readRefusal() {
  try { return refusalOf(JSON.parse(fs.readFileSync('publication-result.json', 'utf8'))); } catch { return null; }
}

/** The trusted archive step leaves this file when the verification was made under rules that have since changed on main (publication.js). */
function readStale() {
  try { return JSON.parse(fs.readFileSync('publication-stale.json', 'utf8')).schema === 'forshor.publication-stale/v1'; } catch { return false; }
}

const DUPLICATE_TITLE = { true: 'Not published: you already submitted this policy', false: 'Not published: this policy is already published' };

/** The comment for a policy that repeats an earlier published one. Built only from the validated fields of `duplicateOf`. */
function duplicateBody(headSha, found, author) {
  const who = notify.mention(author);
  const earlier = `pull request #${found.pull} (commit \`${found.policyId.slice(0, 7)}\`, ${found.date})`;
  return `${notify.markerOf(headSha, 'duplicate')}\n### ${DUPLICATE_TITLE[found.sameParticipant]}\n\n`
    + (found.sameParticipant
      ? `${who ? `${who}, ` : ''}this exact policy was already published for you as ${earlier}, so it does not get a second row. Each policy can be published once per participant.\n\n`
      : `${who ? `${who}, ` : ''}this exact policy was already published as ${earlier}, so it does not get a second row.\n\n`)
    + 'Nothing is wrong with the policy itself. To publish a different policy, push a changed `Policy.lean` to this pull request or open a new submission pull request. Published results are unchanged.\n';
}

async function readCheck(github, params, waitForRetry) {
  for (let attempt = 0; ; attempt++) {
    try {
      return await github.rest.checks.get(params);
    } catch (error) {
      // A check created by this job can briefly return 404 on readback. Retry
      // the same ID; never create a replacement or bypass the ownership guard.
      if (error.status !== 404 || attempt >= 3) throw error;
      await waitForRetry(1000 * 2 ** attempt);
    }
  }
}

async function finalize({ github: client, context, core, outcome,
  waitForRetry = milliseconds => new Promise(resolve => setTimeout(resolve, milliseconds)) }) {
  const github = retrying(client, core);
  if (!fs.existsSync(STATE)) return; // Source did not pass trusted PR resolution.
  const state = JSON.parse(fs.readFileSync(STATE, 'utf8'));
  // An older finally/retry cannot overwrite the check now owned by a newer run.
  const { data: check } = await readCheck(github, { ...context.repo, check_run_id: state.checkId }, waitForRetry);
  // GitHub rewrites details_url for checks created by the Actions app. Bind the
  // owner through external_id, which GitHub preserves, not that display URL.
  if (state.detailsUrl !== workflowUrl(context)
      || check.external_id !== state.externalId || check.head_sha !== state.pr.headSha) return;
  let closedHere = false;
  try {
    const source = JSON.parse(fs.readFileSync('publication-source.json', 'utf8'));
    if (source.pr.number !== state.pr.number || source.pr.headSha !== state.pr.headSha
        || source.run.id !== state.run.id || source.run.run_attempt !== state.run.attempt)
      throw new Error('Trusted source identity changed');
    const current = await currentPullRequest(github, context, state);
    if (!sameHead(current, state)) {
      await finishCheck(github, context, state, 'cancelled', 'Superseded submission',
        'The PR has moved or was merged. This old result will not close the current PR.');
      return;
    }
    if (source.run.conclusion !== 'success') {
      await finishCheck(github, context, state, 'skipped', 'Not run: verification did not pass',
        `Verification concluded **${source.run.conclusion}**, so there is nothing to estimate or publish. The verification comment on this PR says why. Published results are unchanged.`);
      return;
    }
    if (outcome === 'failure' && readDuplicate()) {
      const found = readDuplicate();
      await finishCheck(github, context, state, 'failure', DUPLICATE_TITLE[found.sameParticipant],
        `This policy repeats pull request #${found.pull}, so it is not published again. The PR remains open.`);
      try {
        await notify.upsert({ github, context, prNumber: state.pr.number, marker: notify.markerOf(state.pr.headSha, 'duplicate'),
          body: duplicateBody(state.pr.headSha, found, current.user?.login) });
      } catch (error) {
        core.warning?.(`Could not post the notification: ${error.message}`);
      }
      return;
    }
    if (outcome === 'failure' && readStale()) {
      await finishCheck(github, context, state, 'failure', 'Verification out of date',
        'The verification rules changed on main while this submission was verified (not a verdict on your policy). A re-run of this verification reuses the old starting point and cannot clear it; open a new submission pull request from the current main (a new commit on this PR is checked with the rules of the main it was opened from, so it would be out of date again).');
      await tellPublicationIncomplete({ github, context, core, state, author: current.user?.login, cause: 'stale' });
      return;
    }
    const refused = outcome === 'failure' ? readRefusal() : null;
    if (refused) {
      await finishCheck(github, context, state, 'failure', 'Publication refused',
        `The publisher refused this submission; the reason is in the PR comment. [Inspect the run](${state.detailsUrl}). Published results are unchanged.`);
      await tellPublicationIncomplete({ github, context, core, state, author: current.user?.login, cause: 'refused', ...refused });
      return;
    }
    if (outcome !== 'success') {
      await finishCheck(github, context, state, outcome === 'cancelled' ? 'cancelled' : 'failure',
        'Resource estimation or publication did not finish',
        `Publication could not complete (not a verdict on your policy). The PR remains open and published results are unchanged. A maintainer can [inspect and re-run the publisher](${state.detailsUrl}); the accepted verification is reused, so ${publicationRoute() === 'rust' ? 'the ForShor-Rust verification' : 'Lean'} does not run again.`);
      // A cancelled job (the 40-minute job limit, a lost runner, a maintainer's cancel) is told to the author as well: the verification comment sent them here.
      await tellPublicationIncomplete({ github, context, core, state, author: current.user?.login, reason: outcome === 'cancelled' ? incompleteReason(outcome) : undefined });
      return;
    }
    if (fs.existsSync(WINDOWED_SUMMARY_FILE)) {
      const summary = windowedSummary(source, JSON.parse(fs.readFileSync(WINDOWED_SUMMARY_FILE, 'utf8')));
      await commentWindowed(github, context, state, summary, current.user?.login);
      const pr = await currentPullRequest(github, context, state);
      if (!sameHead(pr, state)) {
        await finishCheck(github, context, state, 'cancelled', 'Superseded submission', 'A newer commit needs its own checks. The PR remains open.');
        return;
      }
      await finishCheck(github, context, state, 'success', 'Windowed order-finding submission verified',
        `Verified **${summary.windows}** windows: \`totalT = ${summary.totalT.toLocaleString('en-US')}\` (\`${summary.tKind}\`), `
        + `\`livePeakQubits = ${summary.livePeakQubits.toLocaleString('en-US')}\`, `
        + `\`compiledSubmission = ${summary.leanCheck.compiledSubmission}\`. `
        + 'GCS publication into the unified order-finding leaderboard (same unified order-finding leaderboard and same plots as standard ForShor order-finding submissions — no separate board) is enabled in the follow-up PR. '
        + 'The PR remains open.');
      return;
    }
    const metadata = JSON.parse(fs.readFileSync('evaluation-metadata.json', 'utf8'));
    const result = receipt(source, metadata, JSON.parse(fs.readFileSync('publication-result.json', 'utf8')));
    await comment(github, context, state, result, metadata, current.user?.login);
    // Recheck after network operations. GitHub's close endpoint has no expected
    // SHA guard, so inspect its response too and restore open if a push raced it.
    const pr = await currentPullRequest(github, context, state);
    if (!sameHead(pr, state)) {
      await finishCheck(github, context, state, 'cancelled', 'Superseded submission', 'A newer commit needs its own checks. The PR remains open.');
      return;
    }
    if (pr.state === 'open') {
      const { data: closed } = await github.rest.pulls.update({ ...context.repo, pull_number: state.pr.number, state: 'closed' });
      closedHere = true;
      if (!sameHead(closed, state)) {
        await github.rest.pulls.update({ ...context.repo, pull_number: state.pr.number, state: 'open' });
        closedHere = false;
        await finishCheck(github, context, state, 'cancelled', 'Superseded submission', 'A push raced PR closure. The PR was reopened for the new commit.');
        return;
      }
    }
    await finishCheck(github, context, state, 'success', 'Accepted and published',
      `[View published results](${DASHBOARD}). The submission is archived and the PR is closed without merging.\n\n[Publisher details](${state.detailsUrl})`);
  } catch (error) {
    // If final success reporting failed after our close, restore a recoverable
    // open PR. Do not reopen a PR that was already closed before this attempt.
    // Each recovery step is guarded: a second API error here must still reach `setFailed` (and the next step), not leave the check in_progress behind an uncaught throw.
    try {
      if (closedHere) await github.rest.pulls.update({ ...context.repo, pull_number: state.pr.number, state: 'open' });
    } catch (reopen) {
      core.warning?.(`Could not reopen the pull request: ${reopen.message}`);
    }
    try {
      await finishCheck(github, context, state, 'failure', 'Publication reporting needs recovery',
        `Publication could not complete (not a verdict on your policy): the result could not be confirmed and PR reporting did not finish. A maintainer can [inspect and re-run the publisher](${state.detailsUrl}); the accepted verification is reused.`);
    } catch (finish) {
      core.warning?.(`Could not finish the check: ${finish.message}`);
    }
    core.setFailed(error.message);
  }
}

/** The plain sentence shown to the author when publication stopped without a more specific reason. Fixed text: nothing from a log or an artifact. */
function incompleteReason(outcome, stage) {
  const where = { tests: "the publisher's own tests", inspect: 'inspecting the verified run', archive: 'preparing the verified publication' }[stage];
  return `${outcome === 'cancelled' ? 'The publication run was cancelled or reached its time limit' : 'The publication run failed'}`
    + `${where ? ` while ${where}` : ''}, before it finished.`;
}

const firstStopped = stages => ['tests', 'inspect', 'archive'].find(name => ['failure', 'cancelled'].includes(stages?.[name]));

/**
 * The publisher job stopped before `begin` made its check, so there is no state file and `finalize` has nothing to update: the trust tests failed, the
 * source inspection threw (an API error, a changed identity) or the job was cancelled early. The verification comment has already told the author to follow a
 * publication check that now never appears. Say so, from the workflow_run event and the API only (never an artifact).
 * Only for an automatic run whose verification passed: a failed or cancelled verification is the notifier's to report, a manual recovery has a maintainer
 * watching it, and a successful job with no state means the pull request moved on (nothing to tell).
 * Best effort: it never throws, and it never touches a check.
 */
async function reportBeforeBegin({ github: client, context, core, outcome, stages }) {
  const github = retrying(client, core);   // one 5xx must not leave the author with no notice
  const event = context.payload?.workflow_run;
  if (!['failure', 'cancelled'].includes(outcome) || context.eventName !== 'workflow_run' || !event
      || event.conclusion !== 'success' || event.event !== 'pull_request') return false;
  try {
    const reporting = require('./table_generation_report.js'); // here, not at the top: only the rare last-resort path needs it
    const pr = await reporting.resolveTrustedPullRequest(github, context, event);
    const { data: pull } = await github.rest.pulls.get({ ...context.repo, pull_number: pr.number });
    if (pull.state !== 'open' || pull.merged || pull.head?.sha !== pr.headSha || pull.base?.ref !== 'main' || pull.base?.repo?.full_name !== REPOSITORY) {
      core.notice?.('The pull request moved on or was closed; no notification.');
      return false;
    }
    const state = { pr: { number: pr.number, headSha: pr.headSha }, detailsUrl: workflowUrl(context) };
    await notify.upsert({ github, context, prNumber: pr.number, marker: notify.markerOf(pr.headSha, 'incomplete'),
      body: notify.buildComment({ outcome: 'incomplete', cause: 'publication', reason: `${incompleteReason(outcome, firstStopped(stages))} Publication had not started, so nothing was published.`,
        login: pull.user?.login, headSha: pr.headSha, runUrl: state.detailsUrl }) });
    return true;
  } catch (error) {
    // No single current pull request (superseded, closed, deleted head), a refusal verdict on the PR, or an API failure: the job's own failure stays the record.
    core.warning?.(`Could not tell the author that publication did not start: ${error.message}`);
    return false;
  }
}

/** The publisher's final step: `finalize` once `begin` has run, otherwise the last-resort notice above. */
async function report(args) {
  if (fs.existsSync(STATE)) return finalize(args);
  return reportBeforeBegin(args);
}

module.exports = { NAME, begin, finalize, report, reportBeforeBegin, incompleteReason, receipt, acceptedBody, windowedSummary, windowedVerifiedBody, duplicateOf, duplicateBody };
