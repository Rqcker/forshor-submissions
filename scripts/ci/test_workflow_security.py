"""The trust boundaries AGENTS.md states, checked on the workflow files themselves: PR code never meets credentials, the verifier is the base commit's,
and consumers of a PR job's artifact treat it as data. Text-level checks (no YAML dependency); they fail when a workflow edit weakens a boundary."""
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
WORKFLOWS = {p.name: p.read_text(encoding="utf-8") for p in sorted((ROOT / ".github" / "workflows").glob("*.yml"))}
ACTIONS = {p.parent.name: p.read_text(encoding="utf-8") for p in sorted((ROOT / ".github" / "actions").glob("*/action.yml"))}
CREDENTIALS = re.compile(r"id-token:\s*write|google-github-actions/|\$\{\{\s*secrets\.")
PR_TRIGGER = re.compile(r"^  pull_request(?:_target)?:", re.M)


def code(text):
    return re.sub(r"(?m)#.*$", "", text)


def steps(text):
    parts = re.split(r"(?m)^(?=\s*- (?:name|uses|id|run|if):)", text)
    return [p for p in parts[1:]]


class PublishLane(unittest.TestCase):
    def test_the_publish_battery_and_phase_plan_skip_an_unsuccessful_verification(self):
        # A failed or cancelled verification ends in `inspect` with process=false; it needs neither the 55-71 s test battery nor a planner runner.
        text = code(WORKFLOWS["publish-results.yml"])
        battery = [s for s in steps(text) if "Test archive and recovery trust boundaries" in s]
        self.assertEqual(len(battery), 1)
        self.assertIn("if: github.event_name == 'workflow_dispatch' || github.event.workflow_run.conclusion == 'success'", battery[0])
        for command in ("node scripts/test_report_trust.js", "node --test scripts/test_notify_submitters.js", "unittest discover -s scripts/ci"):
            self.assertIn(command, battery[0])
        plan = text.split("phase-plan:\n", 1)[1].split("\n    runs-on", 1)[0]
        self.assertIn("if: (github.event_name == 'workflow_dispatch' && github.ref == 'refs/heads/main' && !inputs.migrate_epoch && inputs.retire_submissions == '' && inputs.reprice_submission == '') || (github.event.workflow_run.event == 'pull_request' && github.event.workflow_run.conclusion == 'success')", plan)

    def test_manual_recovery_is_main_only_validates_before_planning_and_accepts_only_run_and_attempt(self):
        text = code(WORKFLOWS["publish-results.yml"])
        dispatch = text.split("workflow_dispatch:\n", 1)[1].split("\n  workflow_run:\n", 1)[0]
        inputs = re.findall(r"(?m)^      ([a-z0-9_]+):\s*$", dispatch)
        self.assertEqual(inputs, ["source_run_id", "source_run_attempt", "migrate_epoch", "dry_run", "migrate_input_sha256", "migrate_legacy_snapshot", "migrate_input_url", "migrate_input_gzip_sha256", "retire_submissions", "retire_reason", "reprice_submission", "reprice_reason"])
        block = {name: re.search(rf"(?m)^      {name}:\n((?:        .*\n)+)", dispatch + "\n").group(1) for name in inputs}
        self.assertIn("type: boolean", block["migrate_epoch"])
        self.assertIn("default: false", block["migrate_epoch"])
        self.assertIn("type: boolean", block["dry_run"])
        self.assertIn("default: true", block["dry_run"])
        plan = text.split("phase-plan:\n", 1)[1].split("\n  phase-shard:\n", 1)[0]
        self.assertIn("github.event_name == 'workflow_dispatch' && github.ref == 'refs/heads/main' && !inputs.migrate_epoch && inputs.retire_submissions == '' && inputs.reprice_submission == ''", plan)
        self.assertIn("validateRecoverySource", plan)
        self.assertLess(plan.index("actions/checkout@"), plan.index("validateRecoverySource"))
        self.assertLess(plan.index("validateRecoverySource"), plan.index("actions/download-artifact@"))
        publish = text.split("\n  publish:\n", 1)[1].split("\n  migrate-epoch:\n", 1)[0]
        self.assertIn("(github.event_name == 'workflow_dispatch' && github.ref == 'refs/heads/main' && !inputs.migrate_epoch && inputs.retire_submissions == '' && inputs.reprice_submission == '')", publish)
        self.assertNotRegex(text, r"policy-lean-environment|\blake\b|\belan\b")

    def test_the_epoch_migration_is_manual_main_only_queued_with_publications_and_dry_by_default(self):
        text = code(WORKFLOWS["publish-results.yml"])
        job = text.split("\n  migrate-epoch:\n", 1)[1].split("\n  retire-submissions:\n", 1)[0]
        self.assertIn("if: github.event_name == 'workflow_dispatch' && github.ref == 'refs/heads/main' && inputs.migrate_epoch && inputs.retire_submissions == '' && inputs.reprice_submission == ''\n", job)
        self.assertIn("group: forshor-publication", job)
        self.assertEqual(re.findall(r"(\w[\w-]*):\s*write", job), ["id-token"])
        first = steps(job)[0]
        self.assertIn("actions/checkout@", first)
        self.assertRegex(first, r"ref:\s*main\b")
        self.assertNotIn("download-artifact@", job)
        self.assertLess(job.index("test_migrate_epoch.py"), job.index("google-github-actions/auth@"))
        # Only an explicit `false` makes it real; anything else is a dry run.
        self.assertIn('if [ "$DRY_RUN" = false ]; then python3 -I scripts/ci/migrate_epoch.py --real; else python3 -I scripts/ci/migrate_epoch.py; fi', job)
        # A re-pricing migration names its staged input and snapshot; both reach the script as environment values only.
        self.assertIn("REPRICE_INPUT_SHA256: ${{ inputs.migrate_input_sha256 }}", job)
        self.assertIn("REPRICE_LEGACY_SNAPSHOT: ${{ inputs.migrate_legacy_snapshot }}", job)
        self.assertNotIn("inputs.migrate_input_sha256", text.replace("REPRICE_INPUT_SHA256: ${{ inputs.migrate_input_sha256 }}", ""))
        self.assertNotIn("inputs.migrate_legacy_snapshot", text.replace("REPRICE_LEGACY_SNAPSHOT: ${{ inputs.migrate_legacy_snapshot }}", ""))
        # Staging from a release asset: also environment values only, in a step that runs only when a URL is named, before the
        # migration request and after the identity is obtained; the staging script is unit-tested before any identity.
        self.assertIn("REPRICE_INPUT_URL: ${{ inputs.migrate_input_url }}", job)
        self.assertIn("REPRICE_INPUT_GZIP_SHA256: ${{ inputs.migrate_input_gzip_sha256 }}", job)
        self.assertNotIn("inputs.migrate_input_url", text.replace("REPRICE_INPUT_URL: ${{ inputs.migrate_input_url }}", "").replace("if: inputs.migrate_input_url != ''", ""))
        self.assertNotIn("inputs.migrate_input_gzip_sha256", text.replace("REPRICE_INPUT_GZIP_SHA256: ${{ inputs.migrate_input_gzip_sha256 }}", ""))
        self.assertIn("run: python3 -I scripts/ci/stage_reprice_input.py", job)
        self.assertLess(job.index("test_stage_reprice_input.py"), job.index("google-github-actions/auth@"))
        self.assertLess(job.index("google-github-actions/auth@"), job.index("stage_reprice_input.py\n"))
        self.assertLess(job.index("stage_reprice_input.py\n"), job.index("scripts/ci/migrate_epoch.py --real"))

    def test_the_retirement_is_manual_main_only_queued_with_publications_dry_by_default_and_takes_its_inputs_as_data(self):
        text = code(WORKFLOWS["publish-results.yml"])
        dispatch = text.split("workflow_dispatch:\n", 1)[1].split("\n  workflow_run:\n", 1)[0]
        block = {name: re.search(rf"(?m)^      {name}:\n((?:        .*\n)+)", dispatch + "\n").group(1) for name in ("retire_submissions", "retire_reason")}
        for name in block:
            self.assertIn("type: string", block[name])
            self.assertIn("default: ''", block[name])
        job = text.split("\n  retire-submissions:\n", 1)[1].split("\n  reprice-submission:\n", 1)[0]
        self.assertIn("if: github.event_name == 'workflow_dispatch' && github.ref == 'refs/heads/main' && inputs.retire_submissions != '' && !inputs.migrate_epoch && inputs.reprice_submission == ''\n", job)
        self.assertIn("group: forshor-publication", job)
        self.assertEqual(re.findall(r"(\w[\w-]*):\s*write", job), ["id-token"])
        first = steps(job)[0]
        self.assertIn("actions/checkout@", first)
        self.assertRegex(first, r"ref:\s*main\b")
        self.assertNotIn("download-artifact@", job)
        self.assertLess(job.index("test_retire_submissions.py"), job.index("google-github-actions/auth@"))
        self.assertIn('if [ "$DRY_RUN" = false ]; then python3 -I scripts/ci/retire_submissions.py --real; else python3 -I scripts/ci/retire_submissions.py; fi', job)
        # The free-text inputs reach the script through the environment, never through the shell script text.
        run = [s for s in steps(job) if "retire_submissions.py --real" in s][0]
        script = run.split("run: |", 1)[1]
        self.assertNotIn("${{", script)
        self.assertIn("RETIRE_SUBMISSIONS: ${{ inputs.retire_submissions }}", run)
        self.assertIn("RETIRE_REASON: ${{ inputs.retire_reason }}", run)
        self.assertNotIn("inputs.retire", text.split("\n  retire-submissions:\n", 1)[0].replace("inputs.retire_submissions == ''", ""))

    def test_the_reprice_is_manual_main_only_queued_with_publications_dry_by_default_and_takes_its_inputs_as_data(self):
        text = code(WORKFLOWS["publish-results.yml"])
        dispatch = text.split("workflow_dispatch:\n", 1)[1].split("\n  workflow_run:\n", 1)[0]
        block = {name: re.search(rf"(?m)^      {name}:\n((?:        .*\n)+)", dispatch + "\n").group(1) for name in ("reprice_submission", "reprice_reason")}
        for name in block:
            self.assertIn("type: string", block[name])
            self.assertIn("default: ''", block[name])
        job = text.split("\n  reprice-submission:\n", 1)[1]
        self.assertIn("if: github.event_name == 'workflow_dispatch' && github.ref == 'refs/heads/main' && inputs.reprice_submission != '' && !inputs.migrate_epoch && inputs.retire_submissions == ''\n", job)
        self.assertIn("group: forshor-publication", job)
        self.assertEqual(re.findall(r"(\w[\w-]*):\s*write", job), ["id-token"])
        first = steps(job)[0]
        self.assertIn("actions/checkout@", first)
        self.assertRegex(first, r"ref:\s*main\b")
        self.assertNotIn("download-artifact@", job)
        self.assertNotRegex(job, r"contents:\s*write|GH_TOKEN|github\.token")   # nothing is archived or pushed
        archive = [s for s in steps(job) if "path: archive" in s][0]
        self.assertRegex(archive, r"ref:\s*submission-results\b")
        self.assertIn("persist-credentials: false", archive)
        self.assertLess(job.index("test_reprice_submission.py"), job.index("google-github-actions/auth@"))
        self.assertIn('if [ "$DRY_RUN" = false ]; then python3 -I scripts/ci/reprice_submission.py --real; else python3 -I scripts/ci/reprice_submission.py; fi', job)
        run = [s for s in steps(job) if "reprice_submission.py --real" in s][0]
        self.assertNotIn("${{", run.split("run: |", 1)[1])
        self.assertIn("REPRICE_SUBMISSION: ${{ inputs.reprice_submission }}", run)
        self.assertIn("REPRICE_REASON: ${{ inputs.reprice_reason }}", run)
        # Every other job is skipped when a re-price is asked for.
        before = text.split("\n  reprice-submission:\n", 1)[0]
        self.assertEqual(before.count("inputs.reprice_submission == ''"), 4)
        self.assertNotIn("inputs.reprice", before.replace("inputs.reprice_submission == ''", ""))

    def test_the_publisher_still_checks_out_full_history_and_keeps_the_tests_before_any_credentialed_step(self):
        text = code(WORKFLOWS["publish-results.yml"])
        publish = text.split("\n  publish:\n", 1)[1].split("\n  migrate-epoch:\n", 1)[0]
        first = [s for s in steps(publish) if "actions/checkout@" in s][0]
        self.assertRegex(first, r"fetch-depth:\s*0")       # export_v2/epoch.py runs `git log -1 -- evaluation/engine` at publication
        self.assertLess(publish.index("Test archive and recovery trust boundaries"), publish.index("Obtain short-lived publisher identity"))
        self.assertLess(publish.index("Test archive and recovery trust boundaries"), publish.index("Inspect the exact source attempt"))
        self.assertRegex(publish, r"(?m)^    if: \$\{\{ !cancelled\(\) && ")     # a skipped planner must not skip the publish job

    def test_windowed_runs_skip_oidc_and_all_gcs_publishers(self):
        publish = code(WORKFLOWS["publish-results.yml"]).split("\n  publish:\n", 1)[1].split("\n  migrate-epoch:\n", 1)[0]
        for step_name in (
            "Obtain short-lived publisher identity",
            "Check whether this evaluation is already published",
            "Checkout accepted archive only",
            "Estimate and publish with conflict and transport recovery",
        ):
            matched = [s for s in steps(publish) if f"name: {step_name}" in s]
            self.assertEqual(len(matched), 1, step_name)
            self.assertIn("steps.publication.outputs.kind != 'windowed'", matched[0], step_name)
        policy_pub = [s for s in steps(publish) if "name: Revalidate, archive and publish the verified policy" in s]
        self.assertEqual(len(policy_pub), 1)
        self.assertIn("steps.publication.outputs.kind == 'policy'", policy_pub[0])


class PublishSilence(unittest.TestCase):
    """A publisher run that fails, is cancelled or times out must leave the author a reason (pr_publication.js `report`)."""

    def publish_job(self):
        return code(WORKFLOWS["publish-results.yml"]).split("\n  publish:\n", 1)[1].split("\n  migrate-epoch:\n", 1)[0]

    def test_the_last_step_runs_always_and_calls_report_with_the_outcome_of_the_early_steps(self):
        publish = self.publish_job()
        report = [s for s in steps(publish) if "require('./scripts/ci/pr_publication.js')" in s]
        self.assertEqual(len(report), 1)
        self.assertIn("if: always()", report[0])
        self.assertRegex(report[0], r"\.report\(")
        for name in ("PUBLICATION_OUTCOME: ${{ job.status }}", "TESTS_OUTCOME: ${{ steps.tests.outcome }}",
                     "INSPECT_OUTCOME: ${{ steps.source.outcome }}", "ARCHIVE_OUTCOME: ${{ steps.publication.outcome }}"):
            self.assertIn(name, report[0])
        for step_id in ("tests", "source", "publication"):
            self.assertRegex(publish, rf"(?m)^\s+id: {step_id}$")
        # Nothing after the reporting step may be needed to report (the recovery text and diagnostics upload do not post).
        self.assertNotIn("require('./scripts/ci/pr_publication.js')", publish.split(report[0], 1)[1])

    def test_the_slow_publishing_steps_have_a_step_limit_inside_the_job_limit(self):
        publish = self.publish_job()
        job_limit = int(re.search(r"timeout-minutes:\s*(\d+)", publish).group(1))
        slow = [s for s in steps(publish) if "python evaluation/publish.py\n" in s or "python3 scripts/ci/publish_policy.py\n" in s and "--check" not in s]
        self.assertEqual(len(slow), 2)
        for step in slow:
            limit = int(re.search(r"timeout-minutes:\s*(\d+)", step).group(1))
            self.assertLessEqual(limit, job_limit - 5, "leave the reporting step room before the platform cancels the job")


class PullRequestCode(unittest.TestCase):
    def test_there_is_no_pull_request_target(self):
        for name, text in {**WORKFLOWS, **ACTIONS}.items():
            self.assertNotIn("pull_request_target", code(text), name)

    def test_workflows_run_by_pull_requests_hold_no_credentials_or_write_scopes(self):
        triggered = [n for n, t in WORKFLOWS.items() if PR_TRIGGER.search(t)]
        self.assertIn("table-generation-submission.yml", triggered)
        self.assertIn("contributor-cli.yml", triggered)
        for name in triggered:
            text = code(WORKFLOWS[name])
            self.assertIsNone(CREDENTIALS.search(text), f"{name} runs on pull_request and must not reach credentials")
            self.assertIsNone(re.search(r":\s*write\b", text), f"{name} runs on pull_request and must not request write permissions")

    def test_credential_bearing_workflows_are_never_started_by_a_pull_request(self):
        holders = [n for n, t in WORKFLOWS.items() if CREDENTIALS.search(code(t))]
        self.assertEqual(sorted(holders), ["daily-backup.yml", "publish-results.yml"])
        for name in holders:
            self.assertIsNone(PR_TRIGGER.search(WORKFLOWS[name]), name)
            self.assertNotRegex(code(WORKFLOWS[name]), r"github\.(head_ref|event\.pull_request)", f"{name} must not read pull-request-controlled values")

    def test_every_checkout_drops_the_token(self):
        for name, text in {**WORKFLOWS, **ACTIONS}.items():
            for step in steps(code(text)):
                if "actions/checkout@" in step:
                    self.assertRegex(step, r"persist-credentials:\s*false", f"{name}: a checkout keeps the token on disk:\n{step}")

    def test_the_restart_workflow_refuses_a_stale_base_from_main_s_own_input_list(self):
        # The refusal compares the run's base with main on the publisher's own list of verification inputs, and has an explicit override.
        text = code(WORKFLOWS["restart-submission.yml"])
        self.assertIn("scripts/ci/verification_identity.py", text.split("sparse-checkout:")[1].split("- name:")[0])
        self.assertRegex(text, r"(?m)^      allow_stale_base:\n(?:        .*\n)*?        default: false\n        type: boolean")
        self.assertIn("'--inputs'", text)
        self.assertIn("allowStale: process.env.ALLOW_STALE_BASE === 'true'", text)

    def test_the_verifier_is_the_base_commit_and_pr_code_is_only_compiled_by_it(self):
        text = code(WORKFLOWS["table-generation-submission.yml"])
        verifier = [s for s in steps(text) if "path: verifier" in s]
        self.assertEqual(len(verifier), 1)
        self.assertIn("github.event.pull_request.base.sha", verifier[0])
        self.assertNotIn("head", verifier[0])
        controls = [s for s in steps(text) if "path: controls" in s or "path: admission-controls" in s]
        self.assertEqual(len(controls), 2)
        for step in controls:
            self.assertRegex(step, r"ref:\s*main\b")
        for step in steps(text):
            if re.search(r"working-directory:\s*submission\b", step) and "run:" in step:
                for script in re.findall(r"(?:python3?|node|bash|sh)\s+(\S+)", step):
                    if "/" in script and not script.startswith("-"):
                        self.assertTrue(script.startswith(("../verifier/", "../controls/")), f"the submission tree must not supply the code it is checked with: {script}")
                self.assertNotRegex(step, r"(?m)^\s*(?:\./|python3? scripts/)", step)

    def test_policy_source_has_its_imports_and_shave_pin_in_trusted_controls(self):
        workflow = steps(code(WORKFLOWS["table-generation-submission.yml"]))
        checkout, = [s for s in workflow if "path: controls" in s]
        self.assertIn("repository: zapatacomputing/forshor-submissions", checkout)
        self.assertIn("ref: main", checkout)
        sparse = checkout.split("sparse-checkout: |")[1].split()
        for path in ("scripts/ci/policy_source.py", "scripts/verifier.py", "scripts/leaderboard.py",
                     "leaderboard/config.json", "evaluation/policy-trees.json"):
            self.assertIn(path, sparse)
        gate, = [s for s in workflow if "run: python3 scripts/ci/policy_source.py" in s]
        self.assertIn("working-directory: controls", gate)

    def test_trusted_consumers_run_main_code_and_treat_the_artifact_as_data(self):
        for name in ("publish-results.yml", "notify-submitters.yml"):
            text = code(WORKFLOWS[name])
            self.assertIn("workflow_run:", text)
            first = steps(text)[0]
            self.assertIn("actions/checkout@", first)
            self.assertRegex(first, r"ref:\s*main\b")
            self.assertNotRegex(text, r"(?:require\(|node |python3? |source |bash |sh )['\"]?\.?/?artifacts/", f"{name} must not execute downloaded artifacts")
            self.assertIn("path: artifacts", text)
            for step in steps(text):
                if "download-artifact@" in step:
                    self.assertIn("run-id:", step)
                    self.assertIn("repository: ${{ github.repository }}", step)

    def test_the_verifier_job_requests_no_write_scope_and_publishing_alone_may_write(self):
        text = code(WORKFLOWS["table-generation-submission.yml"])
        self.assertRegex(text, r"(?m)^permissions:\n  contents: read\n")
        for name, workflow in WORKFLOWS.items():
            if name not in ("publish-results.yml", "notify-submitters.yml", "restart-submission.yml"):
                self.assertIsNone(re.search(r"(?:contents|checks|pull-requests|actions):\s*write", code(workflow)), name)

    def test_the_restart_workflow_is_manual_main_only_and_may_write_only_actions(self):
        text = code(WORKFLOWS["restart-submission.yml"])
        self.assertRegex(text, r"(?m)^on:\n  workflow_dispatch:\n")
        self.assertNotRegex(text, r"(?m)^  (?:pull_request|pull_request_target|workflow_run|push|issue_comment)\b")
        self.assertIn("if: github.ref == 'refs/heads/main'", text)
        self.assertEqual(re.findall(r"(\w[\w-]*):\s*write", text), ["actions"])
        first = steps(text)[0]
        self.assertIn("actions/checkout@", first)
        self.assertRegex(first, r"ref:\s*main\b")
        self.assertNotRegex(text, r"github\.event\.pull_request|head_ref|\./(?:submission|artifacts)/")


class IdentityMarker(unittest.TestCase):
    def test_verify_job_still_writes_the_identity_marker_the_publisher_compares(self):
        # There is no receipt lookup; the marker is what the publisher needs: publication.js `archive` reads artifacts/verification-identity.json.
        text = code(WORKFLOWS["table-generation-submission.yml"])
        self.assertNotIn("steps.reuse", text)
        marker = [s for s in steps(text) if "Record the verification identity" in s]
        self.assertEqual(len(marker), 1)
        self.assertIn("working-directory: verifier", marker[0])
        self.assertRegex(marker[0], r"--write-identity \.\./submission/artifacts")
        # A pull request keeps the base it was opened at and `verifier` is that base: an old base has no --write-identity, so --reuse stays the fallback.
        self.assertRegex(marker[0], r"\|\| python3 scripts/ci/verification_identity\.py --head \"\$SUBMISSION_HEAD\" --reuse \.\./submission/artifacts")
        # It runs before any Lean step, and the publisher still reads the file.
        self.assertLess(text.index("Record the verification identity"), text.index("Install Lean"))
        self.assertIn("artifacts/verification-identity.json", (ROOT / "scripts/ci/publication.js").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
