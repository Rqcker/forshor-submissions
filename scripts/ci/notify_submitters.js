'use strict';

// Trusted-main code only. Tells a submission's author where verification stands.
//
// Accepted submissions are reported by pr_publication.js after publication. This module updates a separate verification
// status comment: queued, verifying, verified, a rejected policy, or a run that could not complete. Limits and runner
// failures are not mathematical verdicts; passing verification alone does not claim publication.
//
// Trust: the pull request, its head commit and its author come from the GitHub API and the workflow_run event, never from
// the uploaded artifact. The artifact is DATA: it is parsed as JSON, only `status`, `kind` and the `checks` names and
// details are read, and every piece of its text that reaches a comment is neutralised (no mention, no cross-reference, no
// link, no HTML, no markdown) and shown in a fenced block. Only the author's login, validated against GitHub's login
// syntax, is ever mentioned.

const fs = require('node:fs');
const reporting = require('./table_generation_report.js');
const { retrying, withRetry } = require('./github_retry.js');

const REPOSITORY = 'zapatacomputing/forshor-submissions';
const SOURCE_WORKFLOW = '.github/workflows/table-generation-submission.yml';
const BOT = 'github-actions[bot]';
const SOURCE_FILE = 'notify-source.json';
const RESULT_FILE = 'artifacts/table-generation-submission-result.json';
const MAX_RESULT_BYTES = 1000000;
const MAX_REASON_CHARS = 1500;
const MAX_REASON_LINES = 25;
// `success` means verification passed, not that publication succeeded. `action_required` is a first-time fork pull request waiting for a maintainer to approve the run:
// the author is told so, not left looking at nothing. `skipped`, `neutral` and `stale` are not outcomes of a submission check.
const REPORTED = new Set(['success', 'failure', 'timed_out', 'cancelled', 'startup_failure', 'action_required']);
const LOGIN = /^[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})$/;
const SHA = /^[a-f0-9]{40}$/;
// How the verifier words a changed-files rule it enforced (a verdict on the pull request). Any other failure of that check is a tool failure.
const CHANGED_FILES_VERDICTS = ['only TableGeneration/Submission/Policy.lean', 'only Submission/policy.json', 'a submission needs a policy'];

// The verification step that applies the per-account admission limits (.github/workflows/table-generation-submission.yml).
const QUOTA_STEP = 'Check submission quota before setup';

// Checks whose failure says nothing about the policy: the environment or a tool failed.
const NOT_A_VERDICT = new Set(['trees', 'verification', 'verifier exception']);
// Mirror/intake stages that are a limit or an infrastructure fault, not a mathematical rejection.
const LIMIT_STAGES = new Set(['timeout', 'harness', 'killed', 'epoch', 'publisher']);
// How scripts/policy_verifier.py words each fault (FAULT_SENTENCES). The verifier puts its sentence at the start of a check's detail, and participant-controlled
// text (Lean output, file contents) only ever follows it, so a stop is recognised ONLY from the sentence at index 0 of the detail or from the check's own name
// (`memory`, `timeout`); nothing anywhere else in the detail can make a stop or a limit. A stop that repeating the same submission cannot change (including a
// Lean recursion, heartbeat or stack limit) has `[deterministic: ...]` straight after the sentence. A verdict detail starts with VERDICT_PREFIX. The check
// results carry no status or fault field, only the name and the detail, so those are all a consumer reads.
const NOT_A_VERDICT_TEXT = /^the verification could not complete \((?:a tool failed, )?not a verdict on the policy\):\s*/;
const DETERMINISTIC_MARK = /^\[deterministic: /;
const VERDICT_PREFIX = 'Rejected: ';
// A guard kill reported under another stage name by a verifier that did not name the stage `memory`/`timeout`: matched only at the very start of the detail.
const GUARD_KILL = { memory: /^killed: memory [\d.]+ [KMG]i?B > cap [\d.]+ [KMG]i?B/, timeout: /^killed: timeout [\d.]+ s/ };
const PROOF_STAGES = new Set(['forshor', 'check', 'threshold', 'widths', 'qubits', 'full-qubits', 'cert', 'replay', 'audit', 'mirror', 'axiom dependencies', 'kernel', 'axioms']);

// What each check or stage means, in plain words. Anything not listed is shown by its own (sanitised) name.
const STAGES = {
  'changed files': 'The pull request changes files other than the submission. A submission may change only TableGeneration/Submission/Policy.lean and, optionally, TableGeneration/Submission/summary.tex (a summary alone is not a submission).',
  summary: 'The optional summary file TableGeneration/Submission/summary.tex broke one of its rules (a regular UTF-8 text file of at most 100 KiB, with no control characters other than tab and line breaks). This is about the file, not a verdict on your policy; the summary is never compiled or run.',
  'changed files are allowed': 'The pull request changes files other than the submission file (a summary.tex alone, without a policy, is also refused here).',
  format: 'The file is not a valid ForShor policy submission (its format, size, widths or arity).',
  lexical: "The file was refused by ForShor's lexical gate.",
  forshor: "ForShor's Lean build or policy check did not pass.",
  kernel: 'Lean reported an error in the submitted policy (a type or proof error).',
  axioms: 'The submission depends on an axiom that is not allowed.',
  'policy-source': 'The source check (policy-source) rejected the submission before compilation.',
  source: 'The file is not a valid tree policy submission (its namespace or encoding).',
  points: "A tree's points or palette are outside what the board allows.",
  board: "The policy does not fit the board's rules.",
  parse: "The policy could not be read by the STO mirror.",
  data: "The STO mirror could not build the policy's data.",
  check: "A band does not meet STO's table contract.",
  threshold: 'A threshold is too low: a band must shrink the width wherever it is used.',
  widths: 'A declared width is below the exact width.',
  qubits: "The Lean kernel did not confirm the qubit count the price states.",
  'full-qubits': "The Lean kernel did not confirm the full board's qubit count.",
  cert: "The Lean kernel certificate could not be built.",
  replay: "The trusted kernel replay did not accept the certificate.",
  audit: 'The axiom or statement audit did not pass.',
  mirror: "The STO mirror's evidence does not hold for this policy.",
  'submission syntax gate': 'The file was refused by the submission syntax gate.',
  'axiom dependencies': 'The submission depends on an axiom that is not allowed.',
  'target metrics': 'The submission did not meet the metrics check.',
  'rust-policy': 'The pinned ForShor-Rust verifier refused the policy (the reason and its code are below).',
  'rust-intake': 'The ForShor-Rust intake refused the submission before or after pricing (the reason and its code are below).',
};

const sha7 = value => String(value).slice(0, 7);

/** The author's login as a mention, or null when it is not a plain GitHub user login (a bot, an empty or odd value). */
function mention(login) {
  return typeof login === 'string' && LOGIN.test(login) ? `@${login}` : null;
}

/** Untrusted text made safe to show inside a fenced block: no backticks to break the fence, no mention, no control or bidi characters, bounded. */
function neutralize(text, { chars = MAX_REASON_CHARS, lines = MAX_REASON_LINES } = {}) {
  let value = String(text ?? '')
    .replace(/\r\n?/g, '\n')
    .replace(/\u001b\[[0-9;?]*[ -\/]*[@-~]/g, '')
    .replace(/[\u0000-\u0008\u000b\u000c\u000e-\u001f\u007f\u2028\u2029\u202a-\u202e\u2066-\u2069]/g, '')
    .replace(/`/g, "'")
    .replace(/@/g, '@\u200b');
  let cut = false;
  const rows = value.split('\n');
  if (rows.length > lines) { value = rows.slice(0, lines).join('\n'); cut = true; }
  if (value.length > chars) { value = value.slice(0, chars); cut = true; }
  value = value.trim();
  return cut ? `${value}\n[shortened]` : value;
}

/** The reason as shown to the author: the verifier's own prefix and note are ours, not part of what failed. */
const withoutVerdictPrefix = text => (text.startsWith(VERDICT_PREFIX) ? text.slice(VERDICT_PREFIX.length) : text);
const withoutNote = text => { const end = DETERMINISTIC_MARK.test(text) ? text.indexOf('] ') : -1; return end < 0 ? text : text.slice(end + 2); };

/** A check or stage name from the artifact, reduced to a short plain label (anything else becomes "unknown"). */
function cleanName(name) {
  return typeof name === 'string' && /^[A-Za-z0-9][A-Za-z0-9 _.:-]{0,40}$/.test(name) ? name : 'unknown';
}

/**
 * How a verification that did not succeed ended. `conclusion` comes from the workflow_run event; `result` is the parsed artifact (or null).
 * A verdict (`rejected`) needs the run to have failed AND the verifier's own result to say which check failed; everything else is `incomplete`.
 */
function classify({ conclusion, result }) {
  if (conclusion === 'cancelled') return { outcome: 'incomplete', cause: 'cancelled' };
  if (conclusion === 'timed_out') return { outcome: 'incomplete', cause: 'timed_out' };
  if (conclusion === 'startup_failure') return { outcome: 'incomplete', cause: 'startup' };
  if (conclusion === 'action_required') return { outcome: 'incomplete', cause: 'approval' };
  if (!result || typeof result !== 'object' || result.status !== 'failure' || !Array.isArray(result.checks)) {
    return { outcome: 'incomplete', cause: 'no_result' };
  }
  const failed = result.checks.filter(c => c && typeof c === 'object' && c.status !== 'success');
  if (!failed.length) return { outcome: 'incomplete', cause: 'no_result' };
  const stage = cleanName(failed[0].name);
  const details = String(failed[0].details ?? '');
  const sentence = NOT_A_VERDICT_TEXT.exec(details);
  const rest = sentence ? details.slice(sentence[0].length) : '';
  const incomplete = cause => ({ outcome: 'incomplete', cause, stage, reason: details });
  // One fault table (the same words in the CLI): limits first, from the check's name or from the verifier's sentence; then tool stops; then deterministic stops;
  // everything else is a verdict.
  if (stage === 'memory' || GUARD_KILL.memory.test(details) || /^memory limit \(/.test(rest)) return incomplete('memory');
  if (stage === 'timeout' || GUARD_KILL.timeout.test(details) || /^time limit reached/.test(rest)) return incomplete('timed_out');
  const deterministic = DETERMINISTIC_MARK.test(rest);
  if (NOT_A_VERDICT.has(stage)) return incomplete(deterministic ? 'deterministic' : 'tool');
  if (stage === 'changed files' && !CHANGED_FILES_VERDICTS.some(prefix => details.startsWith(prefix))) return incomplete('tool');
  if (LIMIT_STAGES.has(stage)) return incomplete('limits');
  // The sentence with the note is a deterministic stop (running it again gives the same stop); the sentence without it is a tool or platform failure.
  if (sentence) return incomplete(deterministic ? 'deterministic' : 'tool');
  return { outcome: 'rejected', stage, reason: details };
}

const CAUSES = {
  cancelled: 'The run was cancelled before it finished.',
  timed_out: 'The run ran out of time before it finished.',
  startup: 'The run could not start on the runner.',
  no_result: 'The run ended without a result the checker can read.',
  tool: 'A tool or the runner failed while checking your policy.',
  limits: 'A time or resource limit was reached while checking your policy.',
};

// A re-run keeps the platform rules the run started with (its workflow file and verifier checkout), and a maintainer's re-run is refused once `main`'s verification
// rules have changed since the pull request's base. So a re-run is offered only when the pull request's base is still `main`'s tip (`staleBase === false`); otherwise
// the author is told to open a new submission pull request from the current `main`. A push to an existing pull request keeps the base commit the pull request
// recorded when it was opened, and the verifier is checked out at that base, so a push is checked with the rules of the `main` it was opened from. An unknown
// base counts as stale.
const PUSH = 'push a new commit to this pull request';
const NEW_PR = 'open a new submission pull request from the current `main` (a new commit on this pull request is checked with the rules of the `main` it was opened from, which may be older)';
const again = (staleBase, runUrl) => (staleBase === false
  ? `ask a maintainer to re-run [this run](${runUrl}), or ${PUSH}`
  : NEW_PR);
const markerOf = (headSha, outcome) => `<!-- forshor-notify:${headSha}:${outcome} -->`;
const statusMarkerOf = headSha => `<!-- forshor-status:${headSha} -->`;

// Which verifier a run used, from the trusted run's own job steps (never the artifact): the ForShor-Rust route has a
// successful "Prepare ForShor-Rust binary" step and skips Lean. Unknown (no steps, an API failure) reads as the Lean route.
const RUST_STEP = 'Prepare ForShor-Rust binary';
async function routeOf(github, context, run) {
  try {
    const { data } = await github.rest.actions.listJobsForWorkflowRunAttempt({
      ...context.repo, run_id: run.id, attempt_number: run.run_attempt, per_page: 100,
    });
    const rust = (data?.jobs || []).some(j => j?.name === 'Verify submission with Lean' && Array.isArray(j.steps)
      && j.steps.some(st => st?.name === RUST_STEP && st.conclusion === 'success'));
    return rust ? 'rust' : 'lean';
  } catch {
    return 'lean';
  }
}

async function progressOf(github, context, run) {
  if (run.status === 'completed') return run.conclusion === 'success' ? 'verified' : null;
  const { data } = await github.rest.actions.listJobsForWorkflowRunAttempt({
    ...context.repo, run_id: run.id, attempt_number: run.run_attempt, per_page: 100,
  });
  return data.jobs.some(j => j.name === 'Verify submission with Lean' && j.status === 'in_progress')
    ? 'verifying' : 'queued';
}

// scripts/ci/submission_admission.js writes "[admission:<code>]" at the start of the quota step's failure message. Only quota_* is a limit on the account;
// intake_* means hosted submission intake is paused or closed; every other code is the admission check failing, and says nothing about the account.
// The message texts of runs that carry no code are matched too.
const ADMISSION_CODES = new Set(['quota_hour', 'quota_day', 'quota_active', 'intake_paused', 'intake_closed', 'unavailable', 'cancelled', 'busy', 'stale', 'api_error', 'refused']);
const LEGACY_ADMISSION_TEXT = [
  [/Admission decision is unavailable/, 'unavailable'], [/already has \d+ active verification/, 'quota_active'],
  [/reached \d+ admitted verification attempts per rolling hour/, 'quota_hour'], [/reached \d+ admitted verification attempts per rolling day/, 'quota_day'],
  [/Admission (?:queue|history) is too busy|pagination limit/, 'busy'], [/Source verification is stale/, 'stale'],
];
const ADMISSION_WAIT_MS = [0, 10000, 20000, 30000];

function admissionCodeOf(message) {
  const coded = /\[admission:([a-z_]+)\]/.exec(message);
  if (coded) return ADMISSION_CODES.has(coded[1]) ? coded[1] : 'unknown';
  return (LEGACY_ADMISSION_TEXT.find(([re]) => re.test(message)) || [null, 'unknown'])[1];
}

/**
 * Null unless the run failed because the admission step (submission_admission.js `wait`) stopped it before any setup; then why: one of the admission codes
 * or `unknown` (the step failed and its message could not be read). Such a run uploads no result, so without this it reads as "ended without a result".
 * Decided from this attempt's job steps and the quota step's own failure annotation (API data); only the code is taken from the text, never the text.
 * GitHub can report a finished run before its job's steps are final (the job then reads back as an ordinary failure), so an
 * unsettled job is read again a few times, and what was seen is logged when a failed run turns out not to be an admission stop.
 */
async function admissionStop(github, context, core, run, sleep) {
  if (run.status !== 'completed' || run.conclusion !== 'failure') return null;
  let job = null, gate = null;
  for (const delay of ADMISSION_WAIT_MS) {
    if (delay) await sleep(delay);
    const { data } = await github.rest.actions.listJobsForWorkflowRunAttempt({
      ...context.repo, run_id: run.id, attempt_number: run.run_attempt, per_page: 100,
    });
    job = data.jobs.find(j => j.name === 'Verify submission with Lean') || null;
    gate = job && Array.isArray(job.steps) ? job.steps.find(s => s.name === QUOTA_STEP) || null : null;
    if (!job || (job.status === 'completed' && Array.isArray(job.steps) && !(gate && !gate.conclusion))) break;
  }
  if (!gate || gate.conclusion !== 'failure') {
    // Step names come from the run's own workflow file: shown as plain text only.
    const plain = text => String(text).replace(/[^A-Za-z0-9 _.\/-]/g, '?').slice(0, 60);
    core.info?.(`Failed run ${run.id}: not an admission stop. Verify job ${job ? `${plain(job.status)}/${plain(job.conclusion)}` : 'not listed'}; steps not successful: `
      + `${(job?.steps || []).filter(s => s.conclusion !== 'success' && s.conclusion !== 'skipped').map(s => `${plain(s.name)}=${plain(s.status)}/${plain(s.conclusion)}`).join(', ') || 'none'}.`);
    return null;
  }
  try {
    const id = Number(String(job.check_run_url || '').split('/').at(-1));
    if (String(job.check_run_url || '').startsWith(`https://api.github.com/repos/${REPOSITORY}/check-runs/`) && Number.isSafeInteger(id) && id > 0) {
      const { data } = await github.rest.checks.listAnnotations({ ...context.repo, check_run_id: id, per_page: 20 });
      for (const a of data) {
        const code = a.annotation_level === 'failure' ? admissionCodeOf(String(a.message ?? '')) : 'unknown';
        if (code !== 'unknown') return code;
      }
    }
  } catch (error) {
    core.info?.(`Could not read the quota step's annotation: ${error.message}`);
  }
  return 'unknown';
}

const ADMISSION_WHY = {
  unavailable: "GitHub did not deliver the admission decision in time (the event that starts the check arrived very late, or not at all).",
  cancelled: 'the admission run was cancelled before it decided.',
  busy: 'the admission queue or history was too busy to check safely.',
  stale: 'the admission check ran after the verification had already moved on.',
  api_error: "GitHub's API failed while the admission decision was being read.",
  refused: 'the admission check stopped without a decision.',
  unknown: 'the admission check stopped the run before any work, and the reason could not be read.',
};

/**
 * The comment for a rejected submission or a run that could not complete. Nothing here is taken from the artifact except the
 * sanitised stage label and reason (see neutralize); the run link is built from trusted identifiers.
 */
// What ran. The ForShor-Rust route (Submission/policy.json) runs no Lean, so its notices never say Lean did; the Lean
// wording is kept for the Policy.lean route only.
const PASSED = { lean: 'Lean verification passed', rust: 'Verification passed (ForShor-Rust)' };
const PASSED_LOWER = { lean: 'passed Lean verification', rust: 'passed verification (ForShor-Rust)' };
const NOT_AGAIN = { lean: 'Lean does not run again', rust: 'the ForShor-Rust verification does not run again' };
const routeName = route => (route === 'rust' ? 'rust' : 'lean');

function buildComment({ outcome, login, headSha, runUrl, stage, reason, cause, staleBase, route }) {
  const how = routeName(route);
  const who = mention(login);
  const hello = who ? `${who}, ` : '';
  const marker = markerOf(headSha, outcome);
  const text = reason ? neutralize(outcome === 'rejected' ? withoutVerdictPrefix(String(reason)) : reason) : '';
  const fenced = text ? `\n\`\`\`text\n${text}\n\`\`\`\n` : '';
  const issue = `open an [issue](https://github.com/${REPOSITORY}/issues)`;
  if (['queued', 'verifying', 'verified'].includes(outcome)) {
    const titles = { queued: 'Queued — waiting for verification', verifying: 'Verifying', verified: 'Verification passed' };
    const messages = {
      queued: 'your submission is waiting for an available verification slot. No action is needed.',
      verifying: 'your submission is being prepared and checked.',
      verified: `${PASSED[how]}. Follow the **Estimate resources with Qualtran and publish results** check on this PR for publication status.`,
    };
    return `${marker}\n### ${titles[outcome]}\n\n${hello}${messages[outcome]}\n\nCommit: \`${sha7(headSha)}\`. `
      + `Follow progress here or with \`./forshor status --watch\`.\n\n[Verification run](${runUrl})\n`;
  }
  if (cause === 'memory' || cause === 'timed_out') {
    const [title, what] = cause === 'memory' ? ['memory limit reached', 'the memory limit'] : ['time limit reached', 'the time limit'];
    return `${marker}\n### Stopped: ${title}\n\n`
      + `${hello}verification for commit \`${sha7(headSha)}\` reached ${what}. **This is not a verdict on your policy.**\n\n`
      + (cause === 'memory' ? "We're working towards supporting submissions that need more memory.\n" : '')
      + `${fenced}\nYou do not need to rewrite your policy solely because of this message. `
      + (staleBase === false ? `A maintainer can retry verification when more capacity is available. To verify again now, ${PUSH}.` : `To verify again, ${NEW_PR}.`)
      + `\n\n[Verification run](${runUrl})\n`;
  }
  if (cause === 'approval') {
    return `${marker}\n### Waiting for a maintainer to approve the run\n\n`
      + `${hello}the automated check for commit \`${sha7(headSha)}\` has not started: GitHub holds the first run of a pull request from a fork until a maintainer approves it. `
      + 'Nothing was compiled, and **this is not a verdict on your policy.**\n\n'
      + `Nothing needs to change on your side. A maintainer approves [the run](${runUrl}) and verification starts by itself; this comment then updates. `
      + `If you hear nothing within a day, ${issue}.\n`;
  }
  if (cause === 'quota') {
    return `${marker}\n### Not started: submission limit reached\n\n`
      + `${hello}commit \`${sha7(headSha)}\` was not checked: this GitHub account is at a submission limit (verifications running at once, or admitted attempts per hour or day). `
      + 'Nothing was compiled, and **this is not a verdict on your policy.**\n\n'
      + `The run's error message names the limit and, for an hourly or daily cap, when to retry. If it is the one-at-a-time limit, wait for your earlier verification to finish. `
      + `Then ${again(staleBase, runUrl)}.\n\n[Verification run](${runUrl})\n`;
  }
  if (cause === 'intake_paused') {
    return `${marker}\n### Not started: submissions are paused\n\n`
      + `${hello}commit \`${sha7(headSha)}\` was not checked: hosted submission intake is paused for maintenance or release checks. `
      + 'Nothing was compiled, **this is not a verdict on your policy**, and this attempt does not count against your submission limits.\n\n'
      + `Nothing in your policy needs to change. Local checks (\`./forshor check\`) remain available. Once intake reopens, ${again(staleBase, runUrl)}.\n\n[Verification run](${runUrl})\n`;
  }
  if (cause === 'intake_closed') {
    return `${marker}\n### Not started: submissions are closed\n\n`
      + `${hello}commit \`${sha7(headSha)}\` was not checked: hosted submission intake is closed. `
      + 'Nothing was compiled, **this is not a verdict on your policy**, and this attempt does not count against your submission limits.\n\n'
      + `Local checks (\`./forshor check\`) remain available. Check the repository or ${issue} for status updates.\n\n[Verification run](${runUrl})\n`;
  }
  if (cause === 'admission') {
    return `${marker}\n### Not started: the admission check did not finish\n\n`
      + `${hello}commit \`${sha7(headSha)}\` was not checked: ${ADMISSION_WHY[stage] || ADMISSION_WHY.unknown} `
      + 'Nothing was compiled, and **this is not a verdict on your policy**. '
      + (stage === 'unknown'
        ? "Either this account is at a submission limit (the run's error message says so) or the platform's admission check failed.\n\n"
        : 'This is a fault in the platform\'s admission check, not a sign that your account is at a submission limit, and it should not count against your submission limits.\n\n')
      + `You do not need to change anything: ${again(staleBase, runUrl)}.\n\n[Verification run](${runUrl})\n`;
  }
  if (cause === 'refused') {
    const label = cleanName(stage);
    return `${marker}\n### Publication refused\n\n`
      + `${hello}${PASSED[how]} for commit \`${sha7(headSha)}\`, but the publisher refused to publish it${label === 'unknown' ? '' : ` (stage: ${label})`}. `
      + '**This is not a verdict on your proofs.**\n'
      + `${fenced}\nIf the reason names something in your policy, such as its error budget or format, fix it and ${staleBase === false ? PUSH : NEW_PR}. `
      + 'If it names the platform (a pin, evidence or the publisher), there is nothing for you to change; '
      + (staleBase === false ? `a maintainer can re-run [the run](${runUrl}) once that is fixed. ` : 'once that is fixed, open a new submission pull request from the current `main` to publish again. ')
      + `Published results are unchanged.\n\n[Verification run](${runUrl})\n`;
  }
  if (cause === 'publication') {
    return `${marker}\n### Publication could not complete\n\n`
      + `${hello}commit \`${sha7(headSha)}\` ${PASSED_LOWER[how]}, but publishing the result did not finish. **This is not a verdict on your policy.**\n`
      + `${fenced}\nThe accepted verification is reused: a maintainer re-runs the Publish Verified Results run; ${NOT_AGAIN[how]}. `
      + `There is nothing for you to change. Published results are unchanged.\n\n[Publication run](${runUrl})\n`;
  }
  if (cause === 'stale') {
    return `${marker}\n### Verification out of date\n\n`
      + `${hello}commit \`${sha7(headSha)}\` ${PASSED_LOWER[how]}, but the platform's verification rules changed on \`main\` while it was being checked, `
      + 'so the result cannot be published as it stands. **This is not a verdict on your policy.**\n\n'
      + 'To verify against the current `main`, open a new submission pull request (a new commit on this pull request keeps the base it was opened from, so it would be out of date again). '
      + `Nothing in your policy needs to change. Published results are unchanged.\n\n[Publication run](${runUrl})\n`;
  }
  if (cause === 'deterministic') {
    // The verifier's generic "not a verdict" lead-in is dropped: for these stops it may be the author's own problem (a kernel that did not confirm).
    const stop = neutralize(withoutNote(String(reason || '').replace(NOT_A_VERDICT_TEXT, '')));
    return `${marker}\n### Verification stopped (deterministic)\n\n`
      + `${hello}the automated check for commit \`${sha7(headSha)}\` stopped and cannot finish on this submission as it stands.\n${stop ? `\n\`\`\`text\n${stop}\n\`\`\`\n` : ''}\n`
      + 'Running the same policy again gives the same stop, so do not retry unchanged: a re-run changes nothing and uses one of your admission slots. '
      + 'Whether your policy needs a change depends on the detail above (it may); if the detail does not say what to change, report it to the maintainers rather than retrying. '
      + `Push a new commit only after you changed something, or ${issue}. Published results are unchanged.\n\n[Verification run](${runUrl})\n`;
  }
  if (outcome === 'rejected') {
    const label = cleanName(stage);
    const what = STAGES[label] || `The check named "${neutralize(label, { chars: 60, lines: 1 })}" did not pass.`;
    return `${marker}\n### Rejected: ${PROOF_STAGES.has(label) ? 'proof check failed' : 'submission not accepted'}\n\n`
      + (label === 'summary'
        ? `${hello}commit \`${sha7(headSha)}\` was not accepted because its optional summary file breaks a rule. Your policy itself was not judged.\n\n`
        : `${hello}your policy did not pass verification for commit \`${sha7(headSha)}\`.\n\n`)
      + `**What failed:** ${what}\n${fenced}\n`
      + 'Fix the problem and push a new commit to this pull request (a new commit starts a new check), or open a new submission pull request. '
      + '`./forshor check` runs the same checks on your machine, and `./forshor status` follows a hosted run. Published results are unchanged.\n\n'
      + `[Verification run](${runUrl})\n`;
  }
  // A tool, the runner or the platform failed (tool, cancelled, startup, no result, an unnamed limit): never a verdict on the policy.
  return `${marker}\n### Verification could not complete (not a verdict on your policy)\n\n`
    + `${hello}the automated check for commit \`${sha7(headSha)}\` did not finish. ${CAUSES[cause] || CAUSES.no_result}\n${fenced}\n`
    + `Nothing in your policy needs to change because of this message. To verify again, ${again(staleBase, runUrl)}. `
    + `If it stops the same way again, ${issue}. Published results are unchanged.\n\n[Verification run](${runUrl})\n`;
}

/** One comment per head commit and outcome: found by its marker and updated in place, never duplicated; an identical body is left alone. */
function upsert(args) {
  // List, then update or create by marker: repeating the whole operation after an unknown outcome (a 5xx on the create) finds the comment it made and updates it.
  return withRetry(() => upsertOnce(args), { label: 'status comment' });
}

async function upsertOnce({ github, context, prNumber, marker, body, existingOnly = false }) {
  const comments = await github.paginate(github.rest.issues.listComments, {
    ...context.repo, issue_number: prNumber, per_page: 100,
  });
  const existing = comments.find(c => c.user?.login === BOT && typeof c.body === 'string' && c.body.startsWith(marker));
  if (existing) {
    if (existing.body !== body) await github.rest.issues.updateComment({ ...context.repo, comment_id: existing.id, body });
    return 'updated';
  }
  if (existingOnly) return 'skipped';
  await github.rest.issues.createComment({ ...context.repo, issue_number: prNumber, body });
  return 'created';
}

/** True unless the pull request's base is still the tip of `main` (so a maintainer's re-run reuses the current rules). Anything that cannot be read counts as moved. */
async function baseMoved(github, context, pull) {
  try {
    const { data } = await github.rest.repos.getBranch({ ...context.repo, branch: 'main' });
    const tip = data?.commit?.sha, base = pull.base?.sha;
    return !(SHA.test(tip || '') && SHA.test(base || '') && tip === base);
  } catch {
    return true;
  }
}

const attemptUrl = run => `https://github.com/${REPOSITORY}/actions/runs/${run.id}/attempts/${run.run_attempt}`;

/**
 * Binds this notification to one verification attempt and one pull request, from the API only. Outputs: `process` (anything to say),
 * `download` (the verifier's result artifact is worth fetching) and `artifact` (its name). Writes notify-source.json for `post`.
 */
async function inspect({ github: client, context, core, sleep = ms => new Promise(r => setTimeout(r, ms)) }) {
  const github = retrying(client, core);
  const event = context.payload.workflow_run;
  if (!event || event.event !== 'pull_request' || event.path !== SOURCE_WORKFLOW
      || !Number.isSafeInteger(event.id) || !Number.isSafeInteger(event.run_attempt) || !SHA.test(event.head_sha || ''))
    throw new Error('Unexpected source verification workflow');
  core.setOutput('process', 'false');
  core.setOutput('download', 'false');
  const { data: run } = await github.rest.actions.getWorkflowRunAttempt({
    ...context.repo, run_id: event.id, attempt_number: event.run_attempt,
  });
  if (run.id !== event.id || run.run_attempt !== event.run_attempt || run.event !== event.event
      || run.path !== event.path || run.head_sha !== event.head_sha
      || (context.payload.action === 'completed' && run.conclusion !== event.conclusion))
    throw new Error('Source workflow identity changed');
  if (run.status === 'completed' && !REPORTED.has(run.conclusion)) {
    core.notice(`Conclusion ${run.conclusion}: nothing for this workflow to report.`);
    return;
  }
  let pr = null;
  let refusal = null;
  try {
    pr = await reporting.resolveTrustedPullRequest(github, context, run);
  } catch (error) {
    // No single current pull request for this commit (closed, merged, superseded by a push): nobody to tell.
    if (error.code === 'SUPERSEDED' || /^Expected exactly one /.test(error.message)) {
      core.notice(`No current submission pull request for this run: ${error.message}`);
      return;
    }
    // Anything else that is not a refusal of this pull request (an API failure, a malformed run) fails the job visibly: silence would hide it.
    if (!Number.isSafeInteger(error.pullNumber)) throw error;
    // The pull request changes files outside the submission surface (or nothing, or too much): a verdict computed here from the API.
    pr = { number: error.pullNumber, headSha: run.head_sha };
    refusal = error.message;
  }
  const { data: pull } = await github.rest.pulls.get({ ...context.repo, pull_number: pr.number });
  if ((pull.state !== 'open' && run.conclusion !== 'success') || pull.merged || pull.head?.sha !== pr.headSha
      || pull.base?.ref !== 'main' || pull.base?.repo?.full_name !== REPOSITORY) {
    core.notice('The pull request moved on or was closed; no notification.');
    return;
  }
  const staleBase = await baseMoved(github, context, pull);
  const progress = refusal ? null : await progressOf(github, context, run);
  // Only a passed run needs the route here (its notice is built without the artifact); a stop or verdict reads it from the artifact's `kind`.
  const route = progress === 'verified' ? await routeOf(github, context, run) : 'lean';
  const admission = refusal || progress ? null : await admissionStop(github, context, core, run, sleep);
  fs.writeFileSync(SOURCE_FILE, JSON.stringify({
    run: { id: run.id, run_attempt: run.run_attempt, conclusion: run.conclusion }, pr, author: pull.user?.login ?? null, refusal, staleBase, ...(route === 'rust' ? { route } : {}),
    ...(progress ? { progress } : {}),
    ...(admission ? { admission } : {}),
  }));
  core.setOutput('process', 'true');
  core.setOutput('download', refusal || progress || admission ? 'false' : 'true');
  core.setOutput('artifact', `table-generation-submission-${run.id}-${run.run_attempt}`);
}

function readResult(core) {
  try {
    if (!fs.existsSync(RESULT_FILE) || fs.statSync(RESULT_FILE).size > MAX_RESULT_BYTES) return null;
    return JSON.parse(fs.readFileSync(RESULT_FILE, 'utf8'));
  } catch (error) {
    core.warning?.(`Could not read the verifier result: ${error.message}`);
    return null;
  }
}

/** The comment for what `inspect` bound, built from trusted identifiers and the verifier's result as data. */
function compose({ source, result }) {
  const route = source.route === 'rust' || result?.kind === 'rust-policy' ? 'rust' : 'lean';
  const base = { login: source.author, headSha: source.pr.headSha, runUrl: attemptUrl(source.run), staleBase: source.staleBase !== false, route };
  if (source.refusal) return buildComment({ ...base, outcome: 'rejected', stage: 'changed files', reason: source.refusal });
  if (source.progress) return buildComment({ ...base, outcome: source.progress });
  if (source.admission) {
    const cause = source.admission.startsWith('quota_') ? 'quota'
      : source.admission.startsWith('intake_') ? source.admission
      : 'admission';
    return buildComment({ ...base, outcome: 'incomplete', cause, stage: source.admission });
  }
  const verdict = classify({ conclusion: source.run.conclusion, result });
  return buildComment({ ...base, ...verdict });
}

async function post({ github: client, context, core }) {
  const github = retrying(client, core);
  const source = JSON.parse(fs.readFileSync(SOURCE_FILE, 'utf8'));
  if (!Number.isSafeInteger(source.pr?.number) || !SHA.test(source.pr?.headSha || '')) throw new Error('Invalid notification source');
  // Downloading an artifact can take time. Never report a superseded attempt,
  // a moved PR head, or stale queued/running state after verification finishes.
  const { data: current } = await github.rest.actions.getWorkflowRun({ ...context.repo, run_id: source.run.id });
  const { data: pull } = await github.rest.pulls.get({ ...context.repo, pull_number: source.pr.number });
  if (current.id !== source.run.id || current.path !== SOURCE_WORKFLOW || current.event !== 'pull_request'
      || current.run_attempt !== source.run.run_attempt || current.head_sha !== source.pr.headSha
      || pull.head?.sha !== source.pr.headSha || pull.merged
      || pull.base?.ref !== 'main' || pull.base?.repo?.full_name !== REPOSITORY
      || (pull.state !== 'open' && source.progress !== 'verified')) {
    core.notice('Submission moved on; no stale notification.');
    return;
  }
  const { data: runs } = await github.rest.actions.listWorkflowRuns({
    ...context.repo, workflow_id: 'table-generation-submission.yml', head_sha: source.pr.headSha,
    event: 'pull_request', per_page: 100,
  });
  if (runs.workflow_runs.some(r => r.id > current.id && r.head_sha === source.pr.headSha)) {
    core.notice('A newer verification run owns this commit; no stale notification.');
    return;
  }
  if (source.progress && source.progress !== 'verified') {
    if (current.status === 'completed') return;
    source.progress = await progressOf(github, context, current);
  } else if (current.status !== 'completed' || current.conclusion !== source.run.conclusion) {
    return;
  }
  const marker = statusMarkerOf(source.pr.headSha);
  const body = `${marker}\n${compose({ source, result: source.refusal || source.progress || source.admission ? null : readResult(core) })}`;
  const action = await upsert({ github, context, prNumber: source.pr.number, marker, body, existingOnly: pull.state !== 'open' });
  core.info(`Notification ${action} on pull request #${source.pr.number}.`);
}

/** `node scripts/ci/notify_submitters.js --dry-run --dir DIR --conclusion failure --login NAME --sha SHA --run-id ID [--attempt N]`: print the comment, post nothing. */
function main(argv) {
  const args = Object.fromEntries(argv.filter(a => a.startsWith('--')).map(a => { const [k, ...v] = a.slice(2).split('='); return [k, v.join('=') || true]; }));
  if (!args['dry-run']) throw new Error('This command only previews: pass --dry-run');
  const dir = args.dir || '.';
  const file = `${dir}/table-generation-submission-result.json`;
  let result = null;
  try { result = JSON.parse(fs.readFileSync(file, 'utf8')); } catch { /* a missing or unreadable result is a case the comment handles */ }
  const source = {
    run: { id: Number(args['run-id'] || 1), run_attempt: Number(args.attempt || 1), conclusion: args.conclusion || 'failure' },
    pr: { number: 1, headSha: args.sha || 'a'.repeat(40) }, author: args.login || null, refusal: null,
  };
  process.stdout.write(`${compose({ source, result })}\n`);
}

if (require.main === module) main(process.argv.slice(2));

module.exports = { routeOf, PASSED, mention, neutralize, cleanName, classify, NOT_A_VERDICT_TEXT, buildComment, markerOf, statusMarkerOf, progressOf, upsert, inspect, post, compose, attemptUrl, REPORTED };
