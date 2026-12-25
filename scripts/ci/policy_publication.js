'use strict';
// Trusted main only: choose attribution from GitHub and bind evidence to the exact Lean file.
const fs = require('node:fs');
const { createHash } = require('node:crypto');
const { execFileSync } = require('node:child_process');
const path = require('node:path');
const { parseExact, stringifyExact } = require('./exact_json.js');
const REPOSITORY = 'zapatacomputing/forshor-submissions';
const SOURCE = 'TableGeneration/Submission/Policy.lean';
// The optional LaTeX summary: text for people, never compiled or run. It is bound to the exact file at the head commit exactly as the policy is.
const SUMMARY = 'TableGeneration/Submission/summary.tex';
const RUST_SOURCE = 'Submission/policy.json';
const RUST_SUMMARY = 'Submission/summary.tex';
const INDEX = 'leaderboard/policy-submissions.json';
const digest = text => createHash('sha256').update(text).digest('hex');

const strictUtf8 = new TextDecoder('utf-8', { fatal: true });

const MEASURED_SCHEMA = 'forshor.policy-submission-semiclassical/v1';

const POLICY_SCHEMA = 'forshor.policy-verification/v1';
const RUST_POLICY_SCHEMA = 'forshor.rust-policy-verification/v1';
// A tree submission's record (evaluation/tree_route/verify.py, run by scripts/policy_verifier.py) has its own schema and is made for the
// repository, not for a handle, so it carries no `login`; a band policy's record is made with `--login` and does.
const TREE_SCHEMA = 'forshor.tree-policy-verification/v1';
const isTreeRecord = verification => verification.schema === TREE_SCHEMA && verification.route === 'tree';
const isRustRecord = verification => verification && verification.schema === RUST_POLICY_SCHEMA;

const COHERENT_SCHEMA = 'forshor.policy-submission/v1';
const TREE_DOCUMENT_SCHEMA = 'forshor.tree-policy-submission/v1';

// A compiled full-run selection (a QFT design, with its comparator and synthesis choices) rides on one of two documents: the
// semiclassical (measured) one, which names `submitted_readout: "semiclassical"`, and the coherent one (schema
// `forshor.policy-submission/v1`), which names `submitted_readout: "coherent"`. Each schema is paired with its own readout marker,
// and the selection itself must be an object. Intake's check_full_run_binding is the gate for what the selection may contain.
// A tree record (`isTreeRecord`) prints its own document (schema `forshor.tree-policy-submission/v1`), which carries the selection beside either readout.
// Any other document that carries the key is refused.
const isPlainObject = value => value !== null && typeof value === 'object' && !Array.isArray(value);
function requireOrdinaryExport(verification) {
  const printed = verification.printed ?? {};
  if (!Object.hasOwn(printed, 'submitted_full_run')) return;
  const measured = printed.schema === MEASURED_SCHEMA && printed.submitted_readout === 'semiclassical';
  const coherent = printed.schema === COHERENT_SCHEMA && printed.submitted_readout === 'coherent' && isPlainObject(printed.submitted_full_run);
  const tree = isTreeRecord(verification) && printed.schema === TREE_DOCUMENT_SCHEMA
    && (printed.submitted_readout === 'semiclassical' || printed.submitted_readout === 'coherent') && isPlainObject(printed.submitted_full_run);
  if (!measured && !coherent && !tree)
    throw new Error('Compiled submitted_full_run is accepted only on the semiclassical readout document or the coherent readout document');
}

async function content(github, context, path, ref, { strict = false } = {}) {
  const { data } = await github.rest.repos.getContent({ ...context.repo, path, ref });
  if (Array.isArray(data) || (data.type && data.type !== 'file')) throw new Error('Expected a versioned source file');
  let bytes;
  if (data.encoding === 'none') {
    // GitHub omits Contents API payloads above 1 MB. Read the exact blob it identified at this ref.
    if (typeof data.sha !== 'string' || !/^[0-9a-f]{40}$/.test(data.sha) || !Number.isSafeInteger(data.size) || data.size < 0 || data.size > 100_000_000)
      throw new Error('Expected a versioned source file');
    const { data: blob } = await github.rest.git.getBlob({ ...context.repo, file_sha: data.sha });
    if (blob.encoding !== 'base64' || typeof blob.content !== 'string') throw new Error('Expected a versioned source file');
    bytes = Buffer.from(blob.content, 'base64');
    const hash = createHash('sha1').update(`blob ${bytes.length}\0`).update(bytes).digest('hex');
    if (bytes.length !== data.size || hash !== data.sha) throw new Error('Source blob identity mismatch');
  } else {
    if (data.encoding !== 'base64' || typeof data.content !== 'string') throw new Error('Expected a versioned source file');
    bytes = Buffer.from(data.content, 'base64');
  }
  return strict ? strictUtf8.decode(bytes) : bytes.toString('utf8');
}

/** The summary at a ref, or null when the ref has none (HTTP 404, the only answer that means "no summary": any other failure propagates). */
async function summaryAt(github, context, path, ref) {
  try {
    return await content(github, context, path, ref, { strict: true });
  } catch (error) {
    if (error?.status === 404) return null;
    throw error;
  }
}

async function accepted({ github, context, identity, readJson }) {
  const index = await readJson(github, context, INDEX);
  if (!index) return null;
  if (index.schema !== 'forshor.policy-archive/v1' || !Array.isArray(index.policies)) throw new Error('Invalid policy archive');
  const entry = index.policies.find(p => p.policy_id === identity.headSha);
  if (!entry) return null;
  const base = `results/policy-submissions/${identity.headSha}`;
  const verification = await readJson(github, context, `${base}/verification.json`);
  const receipt = verification?.ciVerification;
  if (!receipt || Object.entries(identity).some(([key, value]) => receipt[key] !== value)) return null;
  if (entry.path !== base || entry.source?.repository !== REPOSITORY
      || String(entry.source.run_id) !== receipt.runId || Number(entry.source.pr_number) !== receipt.pullRequest
      || !/^[1-9][0-9]*$/.test(receipt.runId) || !Number.isSafeInteger(receipt.runAttempt) || receipt.runAttempt < 1)
    throw new Error('Invalid archived policy verification identity');
  requireOrdinaryExport(verification);
  return { receipt, verification, base };
}

async function prepareRust({ github, context, core, run, pr, identity, result, recovered, details, files }) {
  const login = details.user.login;
  const names = files.map(f => f.filename);
  const legacyCompat = names.includes(SOURCE);
  const expectedSource = legacyCompat ? SOURCE : RUST_SOURCE;
  const expectedSummary = legacyCompat ? SUMMARY : RUST_SUMMARY;
  if (files.length < 1 || files.length > 2 || new Set(names).size !== files.length || !names.includes(expectedSource)
      || names.some(name => name !== expectedSource && name !== expectedSummary) || files.some(f => f.previous_filename))
    throw new Error(`A ForShor-Rust policy submission may change only ${expectedSource} and the optional ${expectedSummary}`);
  if (files.some(f => f.filename === expectedSummary && f.status === 'removed'))
    throw new Error('summary.tex may be added or edited, not deleted');

  let verification;
  if (recovered) {
    const archivedSourceName = recovered.verification.sourceFormat === 'Policy.lean' ? 'Policy.lean' : 'Submission.policy.json';
    verification = {
      ...recovered.verification,
      sourceText: await content(github, context, `${recovered.base}/${archivedSourceName}`, 'submission-results', { strict: true }),
    };
    if (recovered.verification.summarySha256 !== undefined)
      verification.summarySource = await content(github, context, `${recovered.base}/summary.tex`, 'submission-results', { strict: true });
  } else {
    if (result.kind !== 'rust-policy' || result.challenge !== 'forshor-rust-policy')
      throw new Error('Not a ForShor-Rust policy verification result');
    verification = parseExact(fs.readFileSync('artifacts/verification.json', 'utf8'));
    if (result.policy?.digest !== verification.digest) throw new Error('Policy verification digest changed');
  }

  const source = await content(github, context, expectedSource, pr.headSha, { strict: true });
  if (!isRustRecord(verification) || verification.login !== login
      || verification.sourceText !== source || verification.sourceSha256 !== digest(source))
    throw new Error('ForShor-Rust policy evidence does not match the GitHub author and exact submitted source');

  const summaryHead = await summaryAt(github, context, expectedSummary, pr.headSha);
  const carriesSummary = ['summarySource', 'summarySha256', 'summaryBytes'].filter(key => verification[key] !== undefined);
  if (summaryHead === null ? carriesSummary.length !== 0
      : carriesSummary.length !== 3 || verification.summarySource !== summaryHead || verification.summarySha256 !== digest(summaryHead)
        || verification.summaryBytes !== Buffer.byteLength(summaryHead, 'utf8'))
    throw new Error('Summary evidence does not match the exact summary.tex submitted at the head commit');

  const receipt = recovered?.receipt ?? { ...identity, runId: String(run.id), runAttempt: run.run_attempt, pullRequest: pr.number };
  if (receipt.pullRequest !== pr.number) throw new Error('Archived verification belongs to another PR');
  verification.ciVerification = receipt;
  fs.mkdirSync('artifacts', { recursive: true });
  fs.writeFileSync('artifacts/verification.json', stringifyExact(verification));
  const evaluationKey = digest(`${pr.headSha}:${receipt.runId}:${pr.number}`);
  fs.writeFileSync('evaluation-metadata.json', JSON.stringify({
    kind: 'rust-policy', repository: REPOSITORY, headSha: pr.headSha, runId: receipt.runId,
    githubLogin: login, pullRequestUrl: `https://github.com/${REPOSITORY}/pull/${pr.number}`,
    pullRequest: pr.number, submittedAt: details.created_at, evaluationKey, policyDigest: verification.digest,
  }));
  core.setOutput('kind', 'rust-policy');
  await core.summary.addHeading(recovered ? 'Reusing archived ForShor-Rust policy verification' : 'ForShor-Rust policy verified; ready to publish')
    .addRaw('The trusted publishing step cold re-verifies this submission with the pinned ForShor-Rust binary, appends to the archive, and updates the v2 boards.\n').write();
}

async function prepare({ github, context, core, run, pr, identity, result, recovered }) {
  const { data: details } = await github.rest.pulls.get({ ...context.repo, pull_number: pr.number });
  const login = details.user.login;
  const files = await github.paginate(github.rest.pulls.listFiles, { ...context.repo, pull_number: pr.number });
  if ((recovered && isRustRecord(recovered.verification)) || (!recovered && result?.kind === 'rust-policy')) {
    return prepareRust({ github, context, core, run, pr, identity, result, recovered, details, files });
  }
  // Exactly the policy, or the policy and its optional summary.tex: nothing else, no rename, no copy, and a summary alone is not a submission.
  const names = files.map(f => f.filename);
  if (files.length < 1 || files.length > 2 || new Set(names).size !== files.length || !names.includes(SOURCE)
      || names.some(name => name !== SOURCE && name !== SUMMARY) || files.some(f => f.previous_filename))
    throw new Error('A policy submission may change only Policy.lean and the optional summary.tex');
  if (files.some(f => f.filename === SUMMARY && f.status === 'removed'))
    throw new Error('summary.tex may be added or edited, not deleted');
  let verification;
  if (recovered) {
    verification = { ...recovered.verification,
      leanSource: await content(github, context, `${recovered.base}/Policy.lean`, 'submission-results') };
    if (recovered.verification.summarySha256 !== undefined)      // archived without its text (the text is stored once, as summary.tex)
      verification.summarySource = await content(github, context, `${recovered.base}/summary.tex`, 'submission-results', { strict: true });
  } else {
    if (result.kind !== 'policy' || result.challenge !== 'forshor-policy') throw new Error('Not a policy verification result');
    verification = parseExact(fs.readFileSync('artifacts/verification.json', 'utf8'));
    if (result.policy?.digest !== verification.digest) throw new Error('Policy verification digest changed');
  }
  const source = await content(github, context, SOURCE, pr.headSha);
  // A tree's record gets the handle here, from GitHub's author of this PR (never from the artifact): the same binding a band policy's carries,
  // and intake re-checks it against --login. A record that names any other handle is still refused below.
  if (isTreeRecord(verification) && verification.login === undefined) verification.login = login;
  if ((verification.schema !== POLICY_SCHEMA && !isTreeRecord(verification)) || verification.login !== login
      || verification.leanSource !== source || verification.leanSha256 !== digest(source))
    throw new Error('Policy evidence does not match the GitHub author and exact submitted source');
  // Apply even to archived/reused evidence. Read GitHub's exact source as data;
  // never run the policy or let an artifact select the checker executable.
  execFileSync('python3', [path.join(__dirname, 'policy_source.py'), '--stdin'], {
    input: source, encoding: 'utf8', stdio: ['pipe', 'pipe', 'pipe'],
  });
  requireOrdinaryExport(verification);
  // The summary is data: it must be the very file at the head commit, in both directions (none on either side means none on both), and it never changes the policy.
  const summaryHead = await summaryAt(github, context, SUMMARY, pr.headSha);
  const carriesSummary = ['summarySource', 'summarySha256', 'summaryBytes'].filter(key => verification[key] !== undefined);
  if (summaryHead === null ? carriesSummary.length !== 0
      : carriesSummary.length !== 3 || verification.summarySource !== summaryHead || verification.summarySha256 !== digest(summaryHead)
        || verification.summaryBytes !== Buffer.byteLength(summaryHead, 'utf8'))
    throw new Error('Summary evidence does not match the exact summary.tex submitted at the head commit');
  const receipt = recovered?.receipt ?? { ...identity, runId: String(run.id), runAttempt: run.run_attempt, pullRequest: pr.number };
  if (receipt.pullRequest !== pr.number) throw new Error('Archived verification belongs to another PR');
  verification.ciVerification = receipt;
  fs.mkdirSync('artifacts', { recursive: true });
  fs.writeFileSync('artifacts/verification.json', stringifyExact(verification));
  const evaluationKey = digest(`${pr.headSha}:${receipt.runId}:${pr.number}`);
  fs.writeFileSync('evaluation-metadata.json', JSON.stringify({
    ...(details.user.id === 358585423 && ['baseline-gpt', 'baseline-claude', 'baseline-gpt-6.2-sol', 'baseline-claude-opus-5-5', 'baseline-gpt-6.2-sol-medium', 'baseline-claude-opus-5-5-medium'].includes(details.title)
      && summaryHead === `Organizer baseline: ${details.title}\n`
      ? { organizerBaseline: details.title } : {}),
    kind: 'policy', repository: REPOSITORY, headSha: pr.headSha, runId: receipt.runId,
    githubLogin: login, pullRequestUrl: `https://github.com/${REPOSITORY}/pull/${pr.number}`,
    pullRequest: pr.number, submittedAt: details.created_at, evaluationKey, policyDigest: verification.digest,
  }));
  core.setOutput('kind', 'policy');
  await core.summary.addHeading(recovered ? 'Reusing archived policy verification' : 'Policy verified; ready to publish')
    .addRaw('The trusted publishing step revalidates this evidence, archives the exact Lean file, and updates the v2 boards.\n').write();
}

module.exports = { accepted, prepare };
