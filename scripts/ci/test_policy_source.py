import unittest
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import shutil

from policy_source import FULL_RUN_IMPORT, validate


SAFE = '''import ForShor.ShorVerification.Framework.Policy
namespace PolicySubmission
def points := #[1, 2, 3]
end PolicySubmission
'''
FULL_RUN = SAFE.replace('def points', 'def submittedFullRunDesign : Nat := 0\ndef points')


class PolicySource(unittest.TestCase):
    def test_normal_policy_and_nested_documentation_are_data(self):
        validate(SAFE)
        validate('/- #eval IO.println "not code" /- axiom -/ -/\n' + SAFE)
        validate(SAFE.replace('PolicySubmission', 'PTPPolicySubmission'))
        validate('/- submittedFullRunDesign /- nested -/ -/\n-- submittedFullRunDesign\n' + SAFE)
        validate(SAFE.replace('points', 'submittedFullRunDesignExample'))

    def test_full_run_declaration_and_import_are_dedicated_only(self):
        with self.assertRaisesRegex(ValueError, 'submittedFullRunDesign'):
            validate(FULL_RUN)
        with self.assertRaisesRegex(ValueError, 'approved template modules'):
            validate(f'import {FULL_RUN_IMPORT}\n' + SAFE)
        validate(f'import {FULL_RUN_IMPORT}\n' + FULL_RUN, qualify_full_run=True)
        for source in (f'import {FULL_RUN_IMPORT}.Other\n' + FULL_RUN,
                       f'import {FULL_RUN_IMPORT}\n' + FULL_RUN + '#eval 1\n'):
            with self.assertRaises(ValueError):
                validate(source, qualify_full_run=True)

    def test_full_run_cli_flag_cannot_mark_ordinary_preflight_artifacts(self):
        command = [sys.executable, str(Path(__file__).with_name('policy_source.py')), '--stdin', '--qualify-full-run']
        source = f'import {FULL_RUN_IMPORT}\n' + FULL_RUN
        self.assertEqual(subprocess.run(command, input=source, text=True, capture_output=True).returncode, 0)
        result = subprocess.run([*command, '--artifacts', '.'], input=source, text=True, capture_output=True)
        self.assertEqual(result.returncode, 2)
        self.assertIn('cannot be used for ordinary preflight artifacts', result.stderr)

    def test_build_time_execution_and_trust_overrides_are_refused(self):
        payloads = ['#eval IO.println "canary"', 'run_cmd pure ()',
                    'axiom unproved : False', 'unsafe def f := 1',
                    'def p := by native_decide', '@[implemented_by other] def p := 1',
                    'attribute [csimp] something', 'macro "x" : command => pure default',
                    'def p := by run_tac pure ()', 'set_option debug.skipKernelTC true',
                    'attribute [command_elab x] f', 'initialize x := pure ()']
        for payload in payloads:
            with self.subTest(payload=payload), self.assertRaises(ValueError):
                validate(SAFE + payload + '\n')

    def test_comments_strings_and_escaped_names_cannot_hide_executable_tokens(self):
        for camouflage in ['def a := "/-"\n#eval IO.println "canary"\ndef b := "-/"',
                           'def a := \'"\'\n#eval IO.println "canary"',
                           'def a := r#"/-"#\n#eval IO.println "canary"',
                           'def «x/-» := 1\n#eval IO.println "canary"',
                           '@[\nextern "canary"\n] def x := 1']:
            with self.subTest(camouflage=camouflage), self.assertRaises(ValueError):
                validate(SAFE + camouflage)

    def test_extra_imports_and_continuation_lines_are_refused(self):
        for prefix in ['import Lean\n',
                       'import ForShor.OtherModule\n',
                       'import ForShor.ShorVerification.Framework.Policy ForShor.OtherModule\n',
                       'import ForShor.ShorVerification.Framework.Policy\nForShor.OtherModule\n',
                       'import\nForShor.ShorVerification.Framework.Policy\n']:
            with self.subTest(prefix=prefix), self.assertRaises(ValueError):
                validate(prefix + SAFE)

    def test_ci_refusal_retains_identity_and_reports_a_rejection_without_running_source(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / 'Policy.lean'
            canary = root / 'must-not-exist'
            source.write_text(SAFE + f'\n#eval IO.FS.writeFile "{canary}" "executed"\n')
            report = root / 'table-generation-submission-result.json'
            report.write_text(json.dumps({'kind': 'policy', 'phase': 'preflight', 'status': 'success',
                                          'metadata': {'head_sha': 'a' * 40}, 'checks': []}))
            result = subprocess.run([sys.executable, str(Path(__file__).with_name('policy_source.py')), str(source),
                                     '--artifacts', str(root)], capture_output=True, text=True)
            self.assertNotEqual(result.returncode, 0)
            self.assertFalse(canary.exists())
            data = json.loads(report.read_text())
            self.assertEqual(data['metadata']['head_sha'], 'a' * 40)
            self.assertEqual(data['status'], 'failure')
            self.assertEqual(data['checks'][0]['name'], 'policy-source')

    def test_current_sparse_controls_work_with_an_older_scientific_verifier(self):
        repository = Path(__file__).resolve().parents[2]
        with tempfile.TemporaryDirectory() as directory:
            workspace = Path(directory)
            controls = workspace / 'controls'
            for relative in ['scripts/ci/policy_source.py', 'scripts/verifier.py', 'scripts/leaderboard.py', 'leaderboard/config.json']:
                target = controls / relative
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(repository / relative, target)
            old_verifier = workspace / 'verifier'
            old_verifier.mkdir()
            (old_verifier / 'old-scientific-input').write_text('pinned and unchanged')
            submission = workspace / 'submission'
            submission.mkdir()
            source = submission / 'Policy.lean'
            source.write_text(SAFE + '\n#eval IO.println "canary"\n')
            artifacts = submission / 'artifacts'
            artifacts.mkdir()
            report = artifacts / 'table-generation-submission-result.json'
            report.write_text(json.dumps({'kind': 'policy', 'phase': 'preflight', 'status': 'success', 'checks': []}))
            result = subprocess.run([sys.executable, 'scripts/ci/policy_source.py', '../submission/Policy.lean',
                                     '--artifacts', '../submission/artifacts'], cwd=controls, capture_output=True, text=True)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn('build-time commands', result.stderr)
            self.assertEqual(json.loads(report.read_text())['checks'][0]['name'], 'policy-source')
            self.assertEqual((old_verifier / 'old-scientific-input').read_text(), 'pinned and unchanged')


PRIM = 'def submittedPrimitive : Shor.PrimitiveSynthesis := .rossSelinger'
FULL = 'def submittedFullRunDesign : Shor.FullRunDesign := .reference'
DESIGN = 'def submittedDesign : Shor.SubmissionDesign := { readout := .coherent }'
FULL_IMPORT = f'import {FULL_RUN_IMPORT}\n'
POLICY_IMPORT = 'import ForShor.ShorVerification.Framework.Policy\n'


def source(*declarations, namespace='PolicySubmission', imports=''):
    """A header, the named namespace, the declarations at column 0, then a normal definition (a new command)."""
    body = ''.join(d + '\n' for d in declarations)
    return f'{POLICY_IMPORT}{imports}namespace {namespace}\n{body}def points := #[1, 2, 3]\nend {namespace}\n'


class ExplicitDefaults(unittest.TestCase):
    """Ross-Selinger, the reference full run and coherent readout are the defaults, and an
    explicit default token is identical to omission. Only those tokens: the grammar is not widened."""

    #: The anchor states the rule in a participant's terms; it must not say a full run needs a separate qualification route, which is false for an accepted
    #: design. Production change that would fail this: changing the anchor, or dropping the cause after it.
    FULL_REFUSAL = 'submittedFullRunDesign is not accepted as written'
    IMPORT_REFUSAL = 'imports must be the approved template modules'

    def test_explicit_reference_full_run_is_accepted_like_omission(self):
        # Fails if check_no_full_run_selector / the FULL_RUN_IMPORT allowance in validate refuse the default again.
        validate(source(FULL, imports=FULL_IMPORT))
        validate(source(FULL.replace('Shor.FullRunDesign', '_root_.Shor.FullRunDesign')
                        .replace(':= .reference', ':= Shor.FullRunDesign.reference'), imports=FULL_IMPORT))
        validate(source(FULL, DESIGN, PRIM, imports=FULL_IMPORT))

    def test_the_full_run_import_is_allowed_only_with_the_explicit_default(self):
        # Fails if the import is allowed unconditionally (an import with no declaration stays refused, as before).
        with self.assertRaisesRegex(ValueError, self.IMPORT_REFUSAL):
            validate(source(imports=FULL_IMPORT))
        with self.assertRaisesRegex(ValueError, self.FULL_REFUSAL):   # a non-default declaration is refused first, by the full-run message
            validate(source(FULL.replace('.reference', '.quotientExact'), imports=FULL_IMPORT))

    def test_non_default_and_unknown_full_run_tokens_are_refused_with_the_same_message(self):
        # Fails if the default recogniser accepts a token that is not exactly `.reference`.
        for value in ('.quotientExact', '.quotientCatalytic', '.splitStep4Kicks', '.Reference', '.referenceX', '.reference_',
                      '.referenc', 'Shor.FullRunDesign.quotientExact', '.reference |> id', 'default', '0'):
            with self.subTest(value=value), self.assertRaisesRegex(ValueError, self.FULL_REFUSAL):
                validate(source(f'def submittedFullRunDesign : Shor.FullRunDesign := {value}', imports=FULL_IMPORT))

    def test_the_explicit_full_run_default_is_exactly_one_canonical_declaration(self):
        for label, text in {
                'wrong type': source(FULL.replace('Shor.FullRunDesign', 'Nat'), imports=FULL_IMPORT),
                'no type': source('def submittedFullRunDesign := Shor.FullRunDesign.reference', imports=FULL_IMPORT),
                'declared twice': source(FULL, FULL, imports=FULL_IMPORT),
                'decoy namespace': source(FULL, namespace='Decoy', imports=FULL_IMPORT),
                'nested namespace': source(FULL, namespace='PolicySubmission.Inner', imports=FULL_IMPORT),
                'ptp board': source(FULL, namespace='PTPPolicySubmission', imports=FULL_IMPORT),
                'private': source('private ' + FULL, imports=FULL_IMPORT),
                'protected': source('protected ' + FULL, imports=FULL_IMPORT),
                'abbrev': source(FULL.replace('def ', 'abbrev '), imports=FULL_IMPORT),
                'indented': source('  ' + FULL, imports=FULL_IMPORT),
                'attribute line before': source('@[reducible]', FULL, imports=FULL_IMPORT),
                'modifier line before': source('private', FULL, imports=FULL_IMPORT),
                'continued on the next line': source(FULL, '  |> fun _ => Shor.FullRunDesign.quotientExact', imports=FULL_IMPORT),
                'value on the next line': source(FULL.replace(':= .reference', ':=\n  .reference'), imports=FULL_IMPORT),
                'used elsewhere': source(FULL, 'def alias := submittedFullRunDesign', imports=FULL_IMPORT),
                'second use inside the policy': source(FULL, 'theorem t : submittedFullRunDesign = .reference := rfl', imports=FULL_IMPORT),
        }.items():
            with self.subTest(label), self.assertRaisesRegex(ValueError, self.FULL_REFUSAL):
                validate(text)

    def test_the_ci_preflight_command_passes_the_explicit_default_and_refuses_the_rest(self):
        # The workflow runs `policy_source.py <file> --artifacts ...` without --qualify-full-run.
        command = [sys.executable, str(Path(__file__).with_name('policy_source.py')), '--stdin']
        good = subprocess.run(command, input=source(FULL, imports=FULL_IMPORT), text=True, capture_output=True)
        self.assertEqual((good.returncode, good.stderr), (0, ''))
        bad = subprocess.run(command, input=source(FULL.replace('.reference', '.quotientExact'), imports=FULL_IMPORT),
                             text=True, capture_output=True)
        self.assertEqual(bad.returncode, 1)
        self.assertIn(self.FULL_REFUSAL, bad.stderr)

    def test_comments_do_not_make_a_declaration_or_hide_a_second_one(self):
        validate(source(FULL, '-- ' + FULL, '/- ' + FULL + ' -/', imports=FULL_IMPORT))
        with self.assertRaisesRegex(ValueError, self.FULL_REFUSAL):
            validate(source(FULL, '/- note -/ ' + FULL, imports=FULL_IMPORT))

    def test_the_dedicated_qualification_mode_is_unchanged(self):
        validate(source(FULL.replace('.reference', '.quotientExact'), imports=FULL_IMPORT), qualify_full_run=True)
        validate(source(FULL, imports=FULL_IMPORT), qualify_full_run=True)

    def test_default_declarations_are_consumed_only_in_the_right_namespace_and_board(self):
        import policy_source
        for text, tokens in ((source(PRIM, DESIGN, FULL, imports=FULL_IMPORT), {'submittedPrimitive', 'submittedDesign', 'submittedFullRunDesign'}),
                             (source(PRIM, namespace='PTPPolicySubmission'), {'submittedPrimitive'}),
                             (source(DESIGN, namespace='PTPPolicySubmission'), {'submittedDesign'}),
                             (source(FULL, namespace='PTPPolicySubmission', imports=FULL_IMPORT), set()),
                             (source(PRIM, namespace='Decoy'), set())):
            with self.subTest(tokens=tokens):
                remaining, consumed = policy_source.default_selectors(text)
                self.assertEqual(set(consumed), tokens)
                # a consumed declaration disappears; the rest of the file (and its line numbering) does not move
                self.assertEqual(remaining.count('\n'), text.count('\n'))
                for token in consumed:
                    self.assertNotIn(token, remaining)
                self.assertIn('def points', remaining)
        where = source('def submittedDesign : Shor.SubmissionDesign where\n  readout := .coherent')
        self.assertEqual(set(policy_source.default_selectors(where)[1]), {'submittedDesign'})
        semi = source('def submittedDesign : Shor.SubmissionDesign where\n  readout := .semiclassical')
        self.assertEqual(policy_source.default_selectors(semi)[1], {})
        self.assertIn('submittedDesign', policy_source.default_selectors(semi)[0])


class RefusalDifferentiation(unittest.TestCase):
    """A source refusal must name WHICH cause refused it.

    One message over several causes cannot tell a PARTICIPANT ERROR (rewrite the file)
    from an UNSUPPORTED-BUT-VALID request (use the dedicated local-only route), and those need
    different participant actions. Four causes must stay distinct: the full-run cause classes,
    the import causes, hash commands and escaped identifiers, and the header. They are the
    class-level patterns below, one per cause, and each test drives the one it names.

    Matching is on anchored, class-level patterns naming the CAUSE, never on incidental wording.
    Nothing here changes what is accepted or refused: every source below was refused before too.
    """

    #: The anchors the rest of the repository matches on; a rewording must keep them intact.
    #: Consumers match them as PREFIXES -- test_source_gate_surface.py, and
    #: test_the_import_message_does_not_promise_a_rule_that_is_not_checked below for the second --
    #: so a rewording keeps every consumer working only if the leading sentence survives.
    FULL_REFUSAL = ExplicitDefaults.FULL_REFUSAL
    IMPORT_REFUSAL = ExplicitDefaults.IMPORT_REFUSAL

    #: Cause classes for the full-run selector (policy_source.py:check_no_full_run_selector).
    UNSUPPORTED = re.compile(r'selects the non-default full-run design')
    WRONG_FORM = re.compile(r'not in the shipped form')
    MENTION = re.compile(r'does not declare a selector')
    #: Cause classes for the import rule (policy_source.py:validate).
    IMPORT_AFTER_HEADER = re.compile(r'an `import` after the header')
    IMPORT_NO_MODULE = re.compile(r'an `import` with no module name')
    IMPORT_FULL_RUN = re.compile(r'only together with the explicit default')
    IMPORT_UNKNOWN = re.compile(r'is not an approved template module')
    #: Always present once a cause is named, so triage can go straight to the line.
    AT_LINE = re.compile(r'\bline (\d+)\b')

    def reason(self, text, **kwargs):
        with self.assertRaises(ValueError) as refused:
            validate(text, **kwargs)
        return str(refused.exception)

    def classes(self, reason):
        return {name for name in ('UNSUPPORTED', 'WRONG_FORM', 'MENTION') if getattr(self, name).search(reason)}

    # --- full run: three cause classes and 20+ forms, one message each ---------------------------

    def test_a_non_default_profile_is_sent_to_the_dedicated_harness_and_names_the_value(self):
        # Production change that would fail this: collapsing check_no_full_run_selector's cause
        # classification back into the single old message. A named profile is a VALID request on
        # the wrong route, so the participant must be sent to the dedicated local-only harness
        # rather than told to rewrite a declaration that is already well formed.
        for value in ('.quotientExact', '.quotientCatalytic', '.splitStep4Kicks',
                      'Shor.FullRunDesign.quotientExact', '.referenceX', 'default', '0'):
            with self.subTest(value=value):
                reason = self.reason(source(f'def submittedFullRunDesign : Shor.FullRunDesign := {value}',
                                            imports=FULL_IMPORT))
                self.assertIn(self.FULL_REFUSAL, reason)
                self.assertEqual(self.classes(reason), {'UNSUPPORTED'}, reason)
                self.assertIn(value, reason)
                self.assertRegex(reason, self.AT_LINE)

    def test_the_default_written_the_wrong_way_is_told_to_rewrite_it_not_to_qualify_it(self):
        # Production change that would fail this: reporting the mis-written default as a non-default
        # selection (or as a bare mention). The value IS the default here, so the participant must
        # rewrite the declaration in the shipped form; sending them to the qualification harness
        # would waste a local-only run on a policy the ordinary route already accepts.
        for label, text in {
            'private': source('private ' + FULL, imports=FULL_IMPORT),
            'protected': source('protected ' + FULL, imports=FULL_IMPORT),
            'abbrev': source(FULL.replace('def ', 'abbrev '), imports=FULL_IMPORT),
            'indented': source('  ' + FULL, imports=FULL_IMPORT),
            'declared twice': source(FULL, FULL, imports=FULL_IMPORT),
            'decoy namespace': source(FULL, namespace='Decoy', imports=FULL_IMPORT),
            'nested namespace': source(FULL, namespace='PolicySubmission.Inner', imports=FULL_IMPORT),
            'ptp board': source(FULL, namespace='PTPPolicySubmission', imports=FULL_IMPORT),
            'attribute line before': source('@[reducible]', FULL, imports=FULL_IMPORT),
            'modifier line before': source('private', FULL, imports=FULL_IMPORT),
            'wrong type': source(FULL.replace('Shor.FullRunDesign', 'Nat'), imports=FULL_IMPORT),
            'no type': source('def submittedFullRunDesign := Shor.FullRunDesign.reference', imports=FULL_IMPORT),
            'continued on the next line': source(FULL, '  |> fun _ => Shor.FullRunDesign.quotientExact',
                                                 imports=FULL_IMPORT),
            'value on the next line': source(FULL.replace(':= .reference', ':=\n  .reference'), imports=FULL_IMPORT),
        }.items():
            with self.subTest(label):
                reason = self.reason(text)
                self.assertIn(self.FULL_REFUSAL, reason)
                self.assertEqual(self.classes(reason), {'WRONG_FORM'}, reason)
                self.assertIn('def submittedFullRunDesign : Shor.FullRunDesign := .reference', reason)
                self.assertRegex(reason, self.AT_LINE)

    def test_a_bare_mention_is_told_to_delete_it(self):
        # Production change that would fail this: classifying a use of the name as a declaration.
        # Neither rewriting a declaration nor qualifying a full run is the right action here: the
        # participant has to remove the mention.
        for label, text in {
            'used elsewhere': source(FULL, 'def alias := submittedFullRunDesign', imports=FULL_IMPORT),
            'in a theorem statement': source(FULL, 'theorem t : submittedFullRunDesign = .reference := rfl',
                                             imports=FULL_IMPORT),
            'no declaration at all': source('def alias := submittedFullRunDesign'),
        }.items():
            with self.subTest(label):
                reason = self.reason(text)
                self.assertIn(self.FULL_REFUSAL, reason)
                self.assertEqual(self.classes(reason), {'MENTION'}, reason)
                self.assertRegex(reason, self.AT_LINE)

    def test_the_reported_line_is_the_line_the_participant_has_to_edit(self):
        # Production change that would fail this: dropping the line number, or computing it on the
        # raw source instead of the comment-stripped, default-stripped text (comments and a consumed
        # explicit default must not shift it). Line 1 is the Policy import, 2 the FullRunDesign
        # import, 3 the namespace, 4 the comment, 5 the offending declaration.
        text = ('import ForShor.ShorVerification.Framework.Policy\n' + FULL_IMPORT
                + 'namespace PolicySubmission\n'
                + '/- a comment\n   spanning lines -/\n'
                + 'def submittedFullRunDesign : Shor.FullRunDesign := .quotientExact\n'
                + 'def points := #[1, 2, 3]\nend PolicySubmission\n')
        self.assertEqual(self.AT_LINE.search(self.reason(text))[1], '6')

    def test_the_three_full_run_cause_classes_never_share_a_message(self):
        # Production change that would fail this: any rewording that makes two classes produce the
        # same string again. This asserts the absence of the collision itself.
        reasons = [self.reason(text) for text in (
            source(FULL.replace('.reference', '.quotientExact'), imports=FULL_IMPORT),
            source('private ' + FULL, imports=FULL_IMPORT),
            source('def alias := submittedFullRunDesign'))]
        self.assertEqual(len(set(reasons)), 3, reasons)

    # --- imports: four causes, one message each --------------------------------------------------

    def test_each_import_cause_is_named_separately(self):
        # Production change that would fail this: collapsing validate's import branch back into one
        # message. The FullRunDesign import is an unsupported-but-valid request (it is accepted with
        # the explicit default, and by the dedicated harness); an unknown module, a missing module
        # name and a misplaced import are three different participant errors.
        for label, text, expected in (
            ('full-run module', source(imports=FULL_IMPORT), 'IMPORT_FULL_RUN'),
            ('unknown module', source(imports='import ForShor.OtherModule\n'), 'IMPORT_UNKNOWN'),
            ('two modules, one unknown',
             source(imports='import ForShor.ShorVerification.Framework.Policy ForShor.OtherModule\n'),
             'IMPORT_UNKNOWN'),
            ('no module name', 'import\n' + SAFE, 'IMPORT_NO_MODULE'),
            ('after the header', SAFE + 'import ForShor.ShorVerification.Framework.Policy\n', 'IMPORT_AFTER_HEADER'),
        ):
            with self.subTest(label):
                reason = self.reason(text)
                self.assertIn(self.IMPORT_REFUSAL, reason)
                self.assertRegex(reason, self.AT_LINE)
                named = {name for name in ('IMPORT_AFTER_HEADER', 'IMPORT_NO_MODULE', 'IMPORT_FULL_RUN',
                                           'IMPORT_UNKNOWN') if getattr(self, name).search(reason)}
                self.assertEqual(named, {expected}, reason)

    def test_the_unknown_module_is_named_in_the_refusal(self):
        # Production change that would fail this: dropping the module name from the import message.
        # Without it a participant with several imports cannot tell which one is unapproved.
        self.assertIn('ForShor.OtherModule', self.reason(source(imports='import ForShor.OtherModule\n')))

    # --- hash commands, escaped identifiers, header -----------------------------------------------

    def test_hash_commands_and_escaped_identifiers_are_told_apart(self):
        # Production change that would fail this: putting the `#` check and the guillemet check back
        # under one message. They are different edits, and the hash branch must keep the
        # "build-time commands" wording that test_contributor_cli.py and the CI test assert.
        hashed = self.reason(SAFE + '#eval 1\n')
        escaped = self.reason(SAFE + 'def \u00abx\u00bb := 1\n')
        self.assertIn('build-time commands', hashed)
        self.assertNotIn('build-time commands', escaped)
        self.assertRegex(escaped, r'escaped identifier')
        self.assertNotEqual(hashed, escaped)
        for reason in (hashed, escaped):
            self.assertRegex(reason, self.AT_LINE)

    def test_the_header_refusal_names_the_line_it_refused(self):
        # Production change that would fail this: dropping the line number from the header message.
        # "unsupported import/header" alone does not say which line is not a header command.
        reason = self.reason('import ForShor.ShorVerification.Framework.Policy\nnot_a_header_command\n')
        self.assertIn('unsupported import/header', reason)
        self.assertEqual(self.AT_LINE.search(reason)[1], '2')

    # --- the message must not promise a rule the gate does not enforce -------------------------

    def test_several_approved_modules_on_one_import_line_are_still_accepted(self):
        # Production change that would fail this: ENFORCING "one import command per line" by adding a
        # len(modules) test to validate. The gate only tests membership, so this source is accepted,
        # and refusing it would change the ACCEPTED SET. The message states what is checked; this
        # test keeps the two in agreement.
        validate('import ForShor.ShorVerification.Framework.Policy '
                 'ForShor.ShorVerification.Submission.Decide\n'
                 'namespace PolicySubmission\ndef points := #[1, 2, 3]\nend PolicySubmission\n')

    def test_the_import_message_does_not_promise_a_rule_that_is_not_checked(self):
        # Production change that would fail this: restoring "one import command per line" to
        # IMPORT_REFUSAL without also enforcing it. A participant reading that clause would rewrite a
        # file that was never refused for that reason, and would not learn which module was wrong.
        from policy_source import IMPORT_REFUSAL
        self.assertNotIn('one import command per line', IMPORT_REFUSAL)
        self.assertTrue(IMPORT_REFUSAL.startswith('Policy.lean imports must be the approved template modules'))

    def test_an_unapproved_module_beside_an_approved_one_still_names_the_unapproved_one(self):
        # Production change that would fail this: dropping the per-module report when several modules
        # share a line. This is the case the gate DOES check, and the one the corrected message
        # describes.
        reason = self.reason(source(imports='import ForShor.ShorVerification.Framework.Policy '
                                            'ForShor.OtherModule\n'))
        self.assertIn('ForShor.OtherModule', reason)
        self.assertNotIn('ForShor.ShorVerification.Framework.Policy,', reason)


MEASURED = 'def submittedDesign : Shor.SubmissionDesign := { readout := .semiclassical }'


class DeclaredReadout(unittest.TestCase):
    """`declared_readout` is how the verifier job knows, BEFORE it builds, whether this submission needs
    `--qualify-readout`. Three answers and no fourth: coherent, semiclassical, or a refusal."""

    def readout(self, text):
        from policy_source import declared_readout
        return declared_readout(text)

    def refusal(self, text):
        from policy_source import declared_readout
        with self.assertRaises(ValueError) as caught:
            declared_readout(text)
        return str(caught.exception)

    def test_the_coherent_default_beside_the_semiclassical_readout_is_refused_by_validate(self):
        # Fails if `validate` admits the coherent
        # default and the semiclassical readout declared together, in either order. `declared_readout` (which the
        # verifier calls before it builds) refused this already, and its message is unchanged.
        for decls, second in (((DESIGN, MEASURED), 4), ((MEASURED, DESIGN), 4)):
            with self.subTest(order=decls[0][-20:]):
                with self.assertRaises(ValueError) as caught:
                    validate(source(*decls))
                self.assertEqual(str(caught.exception),
                                 f'submittedDesign is not accepted as written: line {second}, `submittedDesign` is '
                                 'declared twice, at lines 3 and 4 (its explicit default and a non-default value); a '
                                 'selector is declared exactly once, so keep the one you mean and delete the other')
                self.assertNotIn('declared twice', self.refusal(source(*decls)))

    def test_one_readout_declaration_of_either_value_is_unchanged_in_validate(self):
        # The other direction: either declaration alone passes `validate` and `declared_readout` answers as before.
        for decl, answer in ((DESIGN, 'coherent'), (MEASURED, 'semiclassical')):
            with self.subTest(answer=answer):
                validate(source(decl))
                self.assertEqual(self.readout(source(decl)), answer)

    def test_omission_and_the_explicit_default_are_the_same_answer(self):
        # Production change that would fail this: recognising the
        # declaration by its token instead of by `default_selectors`, which would send `{ readout := .coherent }`
        # down the measured build and change the ForShor build for a submission that asked for the default.
        self.assertEqual(self.readout(source()), 'coherent')
        self.assertEqual(self.readout(source(DESIGN)), 'coherent')
        self.assertEqual(self.readout(source(DESIGN, namespace='PTPPolicySubmission')), 'coherent')
        self.assertEqual(self.readout(source(DESIGN.replace(':= { readout := .coherent }', 'where\n  readout := .coherent'))),
                         'coherent')
        self.assertEqual(self.readout(source(DESIGN, PRIM)), 'coherent')

    def test_the_shipped_measured_declaration_is_the_measured_answer(self):
        # Production change that would fail this: dropping `_MEASURED_FORMS`, so the verifier never passes
        # `--qualify-readout` and the two-job flow can still not carry a measured result.
        self.assertEqual(self.readout(source(MEASURED)), 'semiclassical')
        self.assertEqual(self.readout(source(MEASURED.replace('Shor.SubmissionDesign', '_root_.Shor.SubmissionDesign'))),
                         'semiclassical')
        self.assertEqual(self.readout(source(MEASURED.replace(':= { readout := .semiclassical }', 'where\n  readout := .semiclassical'))),
                         'semiclassical')
        # PhaseTripleProduct is recognised here and refused by `intake_v2.policy_from_lean` with its own named
        # reason; this module does not invent a second spelling of that rule.
        self.assertEqual(self.readout(source(MEASURED, namespace='PTPPolicySubmission')), 'semiclassical')

    def test_the_measured_declaration_obeys_the_same_shipped_form_as_the_default(self):
        # Production change that would fail this: recognising the measured value with a loose regex instead of
        # `default_selectors`' walker. Each of these would then choose the measured build from a declaration Lean
        # does not read, or reads differently.
        for label, text in {
                'wrong type': source(MEASURED.replace('Shor.SubmissionDesign', 'Nat')),
                'no type': source('def submittedDesign := { readout := .semiclassical }'),
                'declared twice': source(MEASURED, MEASURED),
                'measured and default together': source(MEASURED, DESIGN),
                'decoy namespace': source(MEASURED, namespace='Decoy'),
                'nested namespace': source(MEASURED, namespace='PolicySubmission.Inner'),
                'private': source('private ' + MEASURED),
                'abbrev': source(MEASURED.replace('def ', 'abbrev ')),
                'indented': source('  ' + MEASURED),
                'attribute line before': source('@[reducible]', MEASURED),
                'continued on the next line': source(MEASURED, '  |> id'),
                'value on the next line': source(MEASURED.replace(':= { readout', ':=\n  { readout')),
                'used elsewhere': source(MEASURED, 'def alias := submittedDesign'),
        }.items():
            with self.subTest(label):
                self.assertIn('line', self.refusal(text))

    def test_an_unrecognised_readout_refuses_and_never_guesses_a_path(self):
        # Production change that would fail this: falling back to `coherent` for anything the recogniser does not
        # know. A build would then silently ignore a readout the participant wrote.
        for label, text in {'another value': source(MEASURED.replace('.semiclassical', '.teleported')),
                            'bare mention': source('def alias := submittedDesign'),
                            'a theorem about it': source(DESIGN, 'theorem t : submittedDesign = default := rfl')}.items():
            with self.subTest(label):
                self.assertIn('submittedDesign', self.refusal(text))

    def test_comments_neither_declare_a_readout_nor_hide_one(self):
        self.assertEqual(self.readout(source('-- ' + MEASURED, '/- ' + MEASURED + ' -/')), 'coherent')
        self.assertEqual(self.readout(source(MEASURED, '-- ' + DESIGN)), 'semiclassical')

    def test_reading_the_readout_does_not_decide_whether_the_source_is_accepted(self):
        # `validate` is the gate; `declared_readout` only routes. Production change that would fail this: putting a
        # readout rule inside `validate`, which would change the accepted set for every submission.
        validate(source(MEASURED))
        validate(source(MEASURED.replace('.semiclassical', '.teleported')))

    def test_the_pre_build_refusal_is_the_intakes_own_refusal_word_for_word(self):
        # The verifier job refuses an unrecognised design before the build and `intake_v2.refuse_unqualified_design`
        # refuses it during the build. Production change that would fail this: letting either message drift, so a
        # participant is told two different things about the same line depending on which half ran first.
        sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'evaluation'))
        import intake_v2
        from policy_source import READOUT_REFUSAL
        text = source(MEASURED.replace('.semiclassical', '.teleported'))
        with self.assertRaises(intake_v2.Refused) as intake:
            intake_v2.refuse_unqualified_design(text)
        self.assertEqual(self.refusal(text), intake.exception.reason)
        self.assertTrue(intake.exception.reason.startswith(READOUT_REFUSAL))



DESIGN_BODY = 'def submittedFullRunDesign : Shor.FullRunDesign :=\n  { data := some ⟨.rossSelinger, .approximate ⟨25, 5, by decide, by decide, by decide⟩⟩ }'


class AdmittedDesign(unittest.TestCase):
    """the gate admits ONE non-default full-run form -- a reference-topology QFT
    design, `def submittedFullRunDesign : Shor.FullRunDesign := ...` (its value may continue on indented lines), at
    column 0 directly inside `namespace PolicySubmission`, declared once, mentioned nowhere else -- and only beside the
    semiclassical readout declaration. Everything else stays refused by name."""

    FULL_REFUSAL = ExplicitDefaults.FULL_REFUSAL

    def reason(self, text):
        with self.assertRaises(ValueError) as refused:
            validate(text)
        return str(refused.exception)

    def test_the_design_is_admitted_beside_the_semiclassical_readout(self):
        # Production change that would fail this: keeping the gate closed to the one form the verifier serializes.
        import policy_source
        for text in (source(MEASURED, DESIGN_BODY, imports=FULL_IMPORT),
                     source(MEASURED, DESIGN_BODY.replace(':=\n  ', ':= '), imports=FULL_IMPORT),
                     source(MEASURED, 'def submittedFullRunDesign : Shor.FullRunDesign :=\n  { work := some ⟨.catalytic, .exact⟩ }',
                            imports=FULL_IMPORT)):
            with self.subTest(text=text[-80:]):
                validate(text)
                self.assertIs(policy_source.declared_full_run(text), True)
        self.assertIs(policy_source.declared_full_run(source(MEASURED, FULL, imports=FULL_IMPORT)), False)
        self.assertIs(policy_source.declared_full_run(source(MEASURED)), False)

    def test_the_reference_default_beside_a_design_is_refused_by_name(self):
        # Fails if `check_full_run_selector` admits
        # `.reference` and a design declared together (the default pass blanks one before the other is read). Both
        # orders; the gate's own entry points and the intake's delegation all refuse.
        import policy_source
        sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'evaluation'))
        import intake_v2
        for decls, first, second in (((MEASURED, FULL, DESIGN_BODY), 5, 6), ((MEASURED, DESIGN_BODY, FULL), 5, 7)):
            text = source(*decls, imports=FULL_IMPORT)
            with self.subTest(order=decls[1][:40]):
                want = (f'{self.FULL_REFUSAL}: line {second}, `submittedFullRunDesign` is declared twice, at lines {first} '
                        f'and {second} (its explicit default and a non-default value); a selector is declared exactly '
                        'once, so keep the one you mean and delete the other')
                self.assertEqual(self.reason(text), want)
                for check in (policy_source.declared_full_run, intake_v2.check_legacy_full_run_source):
                    with self.assertRaises(ValueError) as caught:
                        check(text)
                    self.assertEqual(str(caught.exception), want)

    def test_one_full_run_declaration_of_either_value_is_unchanged(self):
        # The other direction: `.reference` alone, a design alone (beside the readout), and two `.reference`s (refused as
        # before, with the mis-shaped-default message) keep their outcomes.
        import policy_source
        validate(source(MEASURED, FULL, imports=FULL_IMPORT))
        self.assertIs(policy_source.declared_full_run(source(MEASURED, FULL, imports=FULL_IMPORT)), False)
        validate(source(MEASURED, DESIGN_BODY, imports=FULL_IMPORT))
        self.assertIs(policy_source.declared_full_run(source(MEASURED, DESIGN_BODY, imports=FULL_IMPORT)), True)
        self.assertNotIn('declared twice', self.reason(source(MEASURED, FULL, FULL, imports=FULL_IMPORT)))

    def test_a_fallback_rotation_backend_is_admitted_beside_the_semiclassical_readout(self):
        # the rotation fallback. Fails if the gate keeps refusing `<family>Rotations := some .fallback` on data/work/scratch, or admits it
        # without the readout declaration.
        import policy_source
        for value in ('{ scratchRotations := some .fallback }',
                      '{ data := some ⟨.rossSelinger, .exact⟩, dataRotations := some .fallback }',
                      '{ work := some ⟨.rossSelinger, .approximate ⟨25, 5, by decide, by decide, by decide⟩⟩,\n'
                      '    workRotations := some Shor.RotationBackend.fallback, dataRotations := some .fallback }',
                      '{ step2 := some .fallback }', '{ scratchRotations := some .fallback, step2 := some Shor.PhaseBackend.fallback }',
                      '{ step1 := some .fallback, step2 := some .fallback, step4 := some .fallback, step5 := some .fallback }',
                      '{ dataRotations := some .mixedFallback, step2 := some .mixedFallback, step4 := some Shor.PhaseBackend.mixedFallback }'):
            with self.subTest(value=value):
                text = source(MEASURED, f'def submittedFullRunDesign : Shor.FullRunDesign :=\n  {value}', imports=FULL_IMPORT)
                validate(text)
                self.assertIs(policy_source.declared_full_run(text), True)
                # freeing G1/G2: without the readout declaration the same design is the coherent run's own, admitted
                alone = source(f'def submittedFullRunDesign : Shor.FullRunDesign :=\n  {value}', imports=FULL_IMPORT)
                validate(alone)
                self.assertIs(policy_source.declared_coherent_design(alone), True)

    def test_a_catalytic_phase_product_step_is_admitted_and_every_other_step_route_refused(self):
        # Production change that would fail this: keeping the gate closed to the catalytic step the verifier serializes,
        # or admitting a step by its field name whatever route it selects.
        import policy_source
        ceiling = '⟨1, 3, by decide, by decide, by decide⟩'
        for value in (f'{{ step2 := some (.catalytic {ceiling}) }}',
                      f'{{ data := some ⟨.catalytic, .exact⟩, step4 := some (Shor.PhaseBackend.catalytic {ceiling}) }}',
                      f'{{ step1 := some (.catalytic {ceiling}), step5 := some .rossSelinger }}',
                      '{ step4 := some .selectiveKick }'):      # freeing H3: a priced step backend, beside the semiclassical readout
            with self.subTest(value=value):
                text = source(MEASURED, f'def submittedFullRunDesign : Shor.FullRunDesign :=\n  {value}', imports=FULL_IMPORT)
                validate(text)
                self.assertIs(policy_source.declared_full_run(text), True)
        for value in ('{ step2 := some .adaptiveB3 }', '{ step2 := s }',
                      f'{{ step2 := (some (.catalytic {ceiling})) }}', '{ step5 := none }'):
            with self.subTest(value=value):
                reason = self.reason(source(MEASURED, f'def submittedFullRunDesign : Shor.FullRunDesign :=\n  {value}',
                                            imports=FULL_IMPORT))
                self.assertIn(self.FULL_REFUSAL, reason)
                self.assertIn('names a phase-product step backend', reason)

    def test_without_the_readout_declaration_it_is_the_coherent_runs_design(self):
        # Freeing G1: a design without a semiclassical readout declaration (nothing, an explicit design, or the coherent readout)
        # is the coherent run's design on the PhaseProduct board. Production change that would fail this: refusing it again, or
        # admitting it on the PhaseTripleProduct board, which has no full order-finding run.
        import policy_source
        # freeing:integration -- the designs Lean offers beside the coherent readout (`coherentOffered`) name the exponent family (or a
        # synthesis method); QFT families alone (`DESIGN_BODY`) are not offered on the reference run either, and keep the old refusal.
        offered = ('def submittedFullRunDesign : Shor.FullRunDesign :=\n  { data := some ⟨.rossSelinger, .approximate ⟨25, 5, by decide, '
                   'by decide, by decide⟩⟩, exponent := some ⟨.rossSelinger, .approximate ⟨25, 5, by decide, by decide, by decide⟩⟩ }')
        for readout in ('', DESIGN, MEASURED.replace('.semiclassical', '.coherent ')):
            with self.subTest(readout=readout):
                text = source(*([readout] if readout else []), offered, imports=FULL_IMPORT)
                validate(text)
                self.assertIs(policy_source.declared_coherent_design(text), True)
                self.assertIn(self.FULL_REFUSAL, self.reason(source(*([readout] if readout else []), DESIGN_BODY, imports=FULL_IMPORT)))
        reason = self.reason(source(offered, namespace='PTPPolicySubmission', imports=FULL_IMPORT))
        self.assertIn(self.FULL_REFUSAL, reason)

    def test_a_value_outside_the_reference_qft_axis_is_refused_by_name(self):
        # Production change that would fail this: admitting a topology, a profile, a rotation or phase-step backend,
        # or the exponent family to the build.
        for value, named in (('{ multiplier := .splitCompare }', 'multiplier topology'),
                             ('.splitStep4Kicks', 'names a profile'),
                             ('Shor.FullRunDesign.quotientCatalytic', 'names a profile'),
                             ('{ data := some ⟨.rossSelinger, .exact⟩, workRotations := some .adaptiveB3 }', 'per-family rotation backend'),
                             ('{ exponentRotations := some .fallback }', 'per-family rotation backend'),
                             ('{ exponentRotations := some .direct }', 'per-family rotation backend'),
                             ('{ dataRotations := some .fallback, step2 := some .selectiveKick }', 'R:kick-method'),    # freeing H3
                             ('{ synthesis := some .adaptiveB3 }', 'synthesis'),
                             ('{ dataRotations := some .fallback, multiplier := .quotientStream }', 'multiplier topology'),
                             ('{ exponent := some ⟨.rossSelinger, .exact⟩ }', '`exponent` QFT family')):
            with self.subTest(value=value):
                reason = self.reason(source(MEASURED, f'def submittedFullRunDesign : Shor.FullRunDesign :=\n  {value}',
                                            imports=FULL_IMPORT))
                self.assertIn(self.FULL_REFUSAL, reason)
                self.assertIn(named, reason)
                for word in ('not yet', 'deferred', 'coming', 'qualification', 'release'):
                    self.assertNotIn(word, reason.split(': ', 1)[1], 'a refusal names what was asked, nothing more')

    def test_anything_but_the_one_form_is_refused_even_beside_the_readout(self):
        # Production change that would fail this: widening the admitted form, so the declaration Lean serializes might
        # not be the one the gate read.
        for label, text in {
                'mentioned elsewhere': source(MEASURED, DESIGN_BODY, 'def alias := submittedFullRunDesign', imports=FULL_IMPORT),
                'declared twice': source(MEASURED, DESIGN_BODY, DESIGN_BODY, imports=FULL_IMPORT),
                'wrong type': source(MEASURED, DESIGN_BODY.replace('Shor.FullRunDesign', 'Nat'), imports=FULL_IMPORT),
                'private': source(MEASURED, 'private ' + DESIGN_BODY, imports=FULL_IMPORT),
                'attribute line before': source(MEASURED, '@[reducible]', DESIGN_BODY, imports=FULL_IMPORT),
                'nested namespace': source(MEASURED, DESIGN_BODY, namespace='PolicySubmission.Inner', imports=FULL_IMPORT),
                'ptp board': source(MEASURED, DESIGN_BODY, namespace='PTPPolicySubmission', imports=FULL_IMPORT),
                'default value written across lines': source(MEASURED, 'def submittedFullRunDesign : Shor.FullRunDesign :=\n  .reference',
                                                             imports=FULL_IMPORT),
        }.items():
            with self.subTest(label):
                self.assertIn(self.FULL_REFUSAL, self.reason(text))

class GateEvasions(unittest.TestCase):
    """Lean runs what the hand lexer hides: interpolated strings and primed identifiers desynchronise the two views."""

    def refused(self, text):
        with self.assertRaises(ValueError):
            validate(text)

    def test_interpolated_string_cannot_hide_a_command(self):
        # Production change that would fail this: dropping the `s!"` refusal. `lean` prints 2 for the first line.
        for body in ('def a := s!"{ "--" }" #eval 1 + 1',
                     'def a := s!"{ "/-" }"\n#eval 3',
                     'def a := m!"{ "--" }" #eval 1'):
            with self.subTest(body=body):
                self.refused(SAFE.replace('def points', body + '\ndef points'))

    def test_primed_identifier_is_not_a_character_literal(self):
        # `f'` is one identifier; reading `'"'` as a char literal hid `#eval 7`. `lean` prints 7 for this line.
        self.refused(SAFE.replace('def points', "f'\"'\" \"/- \" #eval 7 -- -/\ndef points"))

    def test_a_second_declaration_or_mention_behind_a_modifier_is_refused(self):
        for extra in ('private def submittedFullRunDesign : Shor.FullRunDesign := { data := none }',
                      '@[simp] def submittedFullRunDesign : Shor.FullRunDesign := { data := none }',
                      'private def foo := submittedFullRunDesign'):
            with self.subTest(extra=extra):
                self.refused(source(MEASURED, DESIGN_BODY + '\n' + extra, imports=FULL_IMPORT))

    def test_a_helper_after_the_design_is_not_read_as_part_of_it(self):
        validate(source(MEASURED, DESIGN_BODY + '\nprivate def splitHelper := 1', imports=FULL_IMPORT))

    def test_namespace_walk_finishes_quickly_on_a_long_file(self):
        import policy_source, time
        start = time.time()
        policy_source.default_selectors('namespace a\n' * 40000)
        self.assertLess(time.time() - start, 3)


class DesignFields(unittest.TestCase):
    """The gate reads the design's own fields: a field that is not a QFT family and a declaration that is not one literal are
    refused before anything is built, and every design the docs show is still accepted."""

    FULL_REFUSAL = ExplicitDefaults.FULL_REFUSAL

    def reason(self, text):
        with self.assertRaises(ValueError) as refused:
            validate(text)
        return str(refused.exception)

    CHOICE = 'some ⟨.rossSelinger, .approximate ⟨25, 5, by decide, by decide, by decide⟩⟩'
    EXACT = 'some ⟨.catalytic, .exact⟩'

    def declaration(self, value, form=':='):
        return f'def submittedFullRunDesign : Shor.FullRunDesign {form}\n  {value}'

    def test_a_design_that_sets_only_the_qft_families_is_accepted_in_every_way_it_can_be_written(self):
        # Production change that would fail this: a literal check that refuses a valid design (a false positive).
        import policy_source
        c, e = self.CHOICE, self.EXACT
        for label, text in {
                'one family': self.declaration(f'{{ data := {c} }}'),
                'three families, commas': self.declaration(f'{{ data := {c}, work := {e}, scratch := {e} }}'),
                'any order': self.declaration(f'{{ scratch := {e}, data := {c} }}'),
                'fields on their own lines, no commas': self.declaration(f'{{ data := {c}\n    work := {e} }}'),
                'a comment between fields': self.declaration(f'{{ data := {c}, -- the big one\n    work := {e} }}'),
                'where form': self.declaration(f'data := {c}\n  work := {e}', form='where'),
                'extra spaces': self.declaration(f'{{   data   :=   {c}  }}'),
                'a looser ceiling (1e-3)': self.declaration('{ data := some ⟨.rossSelinger, .approximate ⟨1, 3, by decide, by decide, by decide⟩⟩ }'),
        }.items():
            with self.subTest(label):
                validate(source(MEASURED, text, imports=FULL_IMPORT))
                self.assertIs(policy_source.declared_full_run(source(MEASURED, text, imports=FULL_IMPORT)), True)

    def test_a_field_that_is_not_a_qft_family_is_refused_by_name(self):
        # Production change that would fail this: reading only the first value for the axes the refusal list names, so
        # `{ foo := .. }` or a field the list does not know went to Lean unremarked (the hosted docs said it is refused naming it).
        for field in ('foo', 'bar', 'data.x', 'Data', 'datas'):
            for text in (self.declaration(f'{{ data := {self.CHOICE}, {field} := 3 }}'), self.declaration(f'{{ {field} := 3 }}'),
                         self.declaration(f'data := {self.CHOICE}\n  {field} := 3', form='where')):
                with self.subTest(field=field, text=text[-40:]):
                    reason = self.reason(source(MEASURED, text, imports=FULL_IMPORT))
                    self.assertIn(self.FULL_REFUSAL, reason)
                    self.assertIn(f'sets the field `{field}`', reason)

    def test_a_design_that_is_not_one_literal_is_refused_because_its_fields_cannot_be_read(self):
        # Production change that would fail this: `def d := { multiplier := .. }` then `submittedFullRunDesign := d` passed the
        # axis scan, because the scan read only the selector's own text; the verifier build refused it much later.
        indirect = ('def hidden : Shor.FullRunDesign := { multiplier := .quotientStream, data := ' + self.EXACT + ' }')
        for label, text in {
                'a name': source(MEASURED, indirect, self.declaration('hidden'), imports=FULL_IMPORT),
                'a name in a with-copy': source(MEASURED, indirect, self.declaration(f'{{ hidden with data := {self.CHOICE} }}'), imports=FULL_IMPORT),
                'a call': source(MEASURED, indirect, self.declaration('id hidden'), imports=FULL_IMPORT),
                'a parenthesised literal': source(MEASURED, self.declaration(f'({{ data := {self.CHOICE} }} : Shor.FullRunDesign)'), imports=FULL_IMPORT),
                'a literal and then more': source(MEASURED, self.declaration(f'{{ data := {self.CHOICE} }} |> id'), imports=FULL_IMPORT),
                'an empty literal': source(MEASURED, self.declaration('{ }'), imports=FULL_IMPORT),
                'an unbalanced literal': source(MEASURED, self.declaration(f'{{ data := {self.CHOICE}'), imports=FULL_IMPORT),
        }.items():
            with self.subTest(label):
                reason = self.reason(text)
                self.assertIn(self.FULL_REFUSAL, reason)
                self.assertIn('cannot be read as a design', reason)

    def test_the_named_axis_refusals_keep_their_wording_and_come_first(self):
        # A named axis is still refused as the axis it is, not as an unreadable declaration.
        reason = self.reason(source(MEASURED, self.declaration(f'{{ multiplier := .splitCompare, data := {self.CHOICE} }}'), imports=FULL_IMPORT))
        self.assertIn('multiplier topology', reason)
        self.assertNotIn('cannot be read', reason)


if __name__ == '__main__':
    unittest.main()


class ComparatorSelector(unittest.TestCase):
    """`submittedComparator` / `submittedHybridApproxCT`: the explicit default is identical to omission, the HRS-PP-hybrid
    is accepted in its shipped form, and every other form is refused by name, at least two examples per cause class
    with the exact message. Each test names the production change that would fail it."""

    import policy_source as ps
    HEAD = f'import ForShor.ShorVerification.Framework.Policy\nimport {ps.COMPARATOR_IMPORT}\n'
    DEFAULT = 'def submittedComparator : Shor.ComparatorChoice := .scratch'
    PREFIX = 'submittedComparator is not accepted as written: line '
    SHAPE = ('one public `def` at column 0 directly inside `namespace PolicySubmission`, with the repo type, the value on '
             'the same line, nothing continuing it on the next line, no attribute or modifier line before it, and '
             'declared exactly once')
    HYBRID = 'def submittedComparator : Shor.ComparatorChoice := .hrsPPHybrid'
    SHIPPED_ONLY = (f'the HRS-PP-hybrid comparator is accepted only in its shipped form `{HYBRID}` ({SHAPE}), on the '
                    'PhaseProduct board')
    APPROX_ONLY = (f'`submittedHybridApproxCT` is accepted only beside `{HYBRID}`, as one structure literal on the line of '
                   'its declaration that sets only cutoff slots -- `t1`, `t2`, `t5` to `some (.truncated t)`, '
                   '`some (.leadingBit t)` or `some (.classic m)`, `wide`, `carry`, `accum`, `low` to `some t` (each may '
                   f'be `none`) -- with t and m numerals, as {SHAPE}')

    def src(self, body, head=None, board='PolicySubmission'):
        return f'{self.HEAD if head is None else head}namespace {board}\n{body}\ndef points := #[1, 2, 3]\nend {board}\n'

    def refusal(self, source):
        with self.assertRaises(ValueError) as caught:
            validate(source)
        return str(caught.exception)

    def wrong_shape(self, line):
        return (f'{self.PREFIX}{line}, this declaration selects the default scratch comparator, but not in the shipped form '
                f'`{self.DEFAULT}` ({self.SHAPE}); rewrite it, or omit it, and the ordinary route accepts the policy')

    def test_the_explicit_default_is_identical_to_omission(self):
        # Fails if `_DEFAULT_FORMS` loses the comparator form: the explicit default would then be refused.
        import policy_source as ps
        omitted = ps.strip_lean_comments(self.src('', head='import ForShor.ShorVerification.Framework.Policy\n'))
        for body in (self.DEFAULT, 'def submittedComparator : _root_.Shor.ComparatorChoice := .scratch',
                     'def submittedComparator : Shor.ComparatorChoice := Shor.ComparatorChoice.scratch'):
            with self.subTest(body=body):
                text = ps.strip_lean_comments(self.src(body))
                validate(self.src(body))
                self.assertFalse(ps.check_comparator_selector(text))
                self.assertEqual(ps.default_selectors(text)[1], {'submittedComparator': 'PolicySubmission'})
                # the residual is the omitting file's residual, line for line, apart from the import line
                self.assertEqual(ps.without_default_selectors(text).split('\n')[2:], omitted.split('\n')[1:])
        self.assertFalse(ps.check_comparator_selector(omitted))

    def test_the_hybrid_is_accepted_in_its_shipped_form(self):
        # Fails if `_HYBRID_FORMS` loses the hybrid (it would be refused again) or the gate stops reporting it.
        import policy_source as ps
        for body in (self.HYBRID, 'def submittedComparator : Shor.ComparatorChoice := Shor.ComparatorChoice.hrsPPHybrid',
                     'def submittedComparator : _root_.Shor.ComparatorChoice := .hrsPPHybrid'):
            with self.subTest(body=body):
                validate(self.src(body))
                self.assertTrue(ps.check_comparator_selector(ps.strip_lean_comments(self.src(body))))
                self.assertTrue(ps.declared_comparator(self.src(body)))

    def test_the_hybrid_off_its_shipped_form_is_refused_by_name(self):
        # Fails if a continued, attributed, repeated or PhaseTripleProduct hybrid declaration is consumed as the shipped form.
        for body, line, board in ((self.HYBRID + '\n  |> id', 4, 'PolicySubmission'),
                                  ('@[simp]\n' + self.HYBRID, 5, 'PolicySubmission'),
                                  (self.HYBRID + '\n' + self.HYBRID, 5, 'PolicySubmission'),
                                  (self.HYBRID, 4, 'PTPPolicySubmission')):
            with self.subTest(body=body, board=board):
                self.assertEqual(self.refusal(self.src(body, board=board)),
                                 f'{self.PREFIX}{line}, this declaration selects the non-default comparator `.hrsPPHybrid'
                                 + (' |> id' if '|> id' in body else '') + f'`, and {self.SHIPPED_ONLY}')

    def test_a_selector_declared_as_its_default_and_a_non_default_value_is_refused_by_name(self):
        # Fails if `check_comparator_selector` stops refusing a selector that both the explicit-default pass
        # and the hybrid's shipped-form pass consume -- the comparator, the approximate CT and the route, either order.
        CT_DEFAULT = 'def submittedHybridApproxCT : Shor.HybridApproxCT := {}'
        CT = 'def submittedHybridApproxCT : Shor.HybridApproxCT := { wide := some 85 }'
        ROUTE_A = 'def submittedScaledCatalyticRoute : Shor.ScaledCatalyticRoute := .inPlaceMultiply'
        ROUTE = 'def submittedScaledCatalyticRoute : Shor.ScaledCatalyticRoute := .extendedHalf'
        DESIGN = ('def submittedDesign : Shor.SubmissionDesign := { readout := .semiclassical }\n'
                  'def submittedFullRunDesign : Shor.FullRunDesign := { comparator := some ⟨.catalytic, .exact⟩ }')
        head = self.HEAD + 'import ForShor.ShorVerification.Framework.FullRunDesign\n'
        cases = [(self.DEFAULT + '\n' + self.HYBRID, 'submittedComparator', 4, 5, None),
                 (self.HYBRID + '\n' + self.DEFAULT, 'submittedComparator', 4, 5, None),
                 (self.HYBRID + '\n' + CT_DEFAULT + '\n' + CT, 'submittedHybridApproxCT', 5, 6, None),
                 (self.HYBRID + '\n' + CT + '\n' + CT_DEFAULT, 'submittedHybridApproxCT', 5, 6, None),
                 (self.HYBRID + '\n' + ROUTE_A + '\n' + ROUTE + '\n' + DESIGN, 'submittedScaledCatalyticRoute', 6, 7, head),
                 (self.HYBRID + '\n' + ROUTE + '\n' + ROUTE_A + '\n' + DESIGN, 'submittedScaledCatalyticRoute', 6, 7, head)]
        for body, selector, first, second, header in cases:
            with self.subTest(body=body):
                for qualify in (False, True):
                    with self.assertRaises(ValueError) as caught:
                        validate(self.src(body, head=header), qualify_full_run=qualify)
                    self.assertEqual(str(caught.exception),
                                     f'{self.PREFIX}{second}, `{selector}` is declared twice, at lines {first} and {second} '
                                     '(its explicit default and a non-default value); a selector is declared exactly once, '
                                     'so keep the one you mean and delete the other')

    def test_one_declaration_of_either_value_is_unchanged(self):
        # The other direction: one declaration, default or non-default, is read exactly as before (and the defaults of
        # different selectors side by side, or the default comparator beside a refused cut, keep their own outcomes).
        import policy_source as ps
        for body, hybrid in ((self.DEFAULT, False), (self.HYBRID, True),
                             (self.HYBRID + '\ndef submittedHybridApproxCT : Shor.HybridApproxCT := { wide := some 85 }', True),
                             (self.DEFAULT + '\ndef submittedHybridApproxCT : Shor.HybridApproxCT := {}\n'
                              'def submittedScaledCatalyticRoute : Shor.ScaledCatalyticRoute := .inPlaceMultiply', False)):
            with self.subTest(body=body):
                validate(self.src(body))
                self.assertIs(ps.check_comparator_selector(ps.strip_lean_comments(self.src(body))), hybrid)
        self.assertEqual(self.refusal(self.src(self.DEFAULT + '\ndef submittedHybridApproxCT : Shor.HybridApproxCT := '
                                                              '{ wide := some 85 }')),
                         f'{self.PREFIX}5, {self.APPROX_ONLY}')

    def test_the_default_written_the_wrong_way_is_told_to_rewrite_it(self):
        # Fails if a mis-shaped default is consumed as the default (twice, private, attribute, indented, untyped).
        cases = [(self.DEFAULT + '\n' + self.DEFAULT, 5), ('private ' + self.DEFAULT, 4), ('@[simp]\n' + self.DEFAULT, 5),
                 ('  ' + self.DEFAULT, 4), ('def submittedComparator := .scratch', 4)]
        for body, line in cases:
            with self.subTest(body=body):
                self.assertEqual(self.refusal(self.src(body)), self.wrong_shape(line))

    def test_a_bare_mention_is_told_to_delete_it(self):
        for body, line in (('def other := submittedComparator', 4), (self.DEFAULT + '\ndef other := submittedComparator', 5)):
            with self.subTest(body=body):
                self.assertEqual(self.refusal(self.src(body)),
                                 f'{self.PREFIX}{line}, the name is used here but does not declare a selector, and an '
                                 'ordinary submission may not mention it at all; remove the mention')

    def test_the_approximate_ct_is_refused_by_name(self):
        # Fails if a cutoff declaration is accepted without the hybrid, or one that is not the literal is accepted beside it.
        expected = f'{self.PREFIX}4, {self.APPROX_ONLY}'
        for body in ('def submittedHybridApproxCT : Shor.HybridApproxCT := { t1 := some (.truncated 85) }',
                     'def submittedHybridApproxCT : Shor.HybridApproxCT := ⟨1, 2, 3⟩',
                     self.DEFAULT + '\ndef submittedHybridApproxCT : Shor.HybridApproxCT := { wide := some 85 }',
                     self.HYBRID + '\ndef submittedHybridApproxCT : Shor.HybridApproxCT := { t1 := 85, t2 := 85, t5 := 85 }',
                     self.HYBRID + '\ndef submittedHybridApproxCT : Shor.HybridApproxCT := ⟨1, 2, 3⟩'):
            with self.subTest(body=body):
                line = 5 if body.startswith((self.DEFAULT, self.HYBRID)) else 4
                self.assertEqual(self.refusal(self.src(body)), expected.replace('line 4', f'line {line}'))

    def test_the_hybrid_approximate_ct_literal_is_accepted_beside_the_hybrid(self):
        # Fails if the cutoff literal's recogniser drops a slot or a cut label.
        for ct in ('{ t1 := some (.truncated 85), t2 := some (.truncated 85), t5 := some (.truncated 85) }',
                   '{ wide := some 85, carry := some 85, accum := some 85, low := some 85 }',
                   '{ t1 := some (.truncated 85), t2 := some (.leadingBit 85), low := none }',
                   '{ t2 := some (Shor.HybridCut.leadingBit 12) }'):
            with self.subTest(ct=ct):
                validate(self.src(self.HYBRID + f'\ndef submittedHybridApproxCT : Shor.HybridApproxCT := {ct}'))

    def test_the_classic_cut_is_accepted_on_the_work_and_data_slots_only(self):
        # ApproxQFT's order-truncated plan is a `HybridCut` Lean accepts in t1/t2/t5, the cut the driver's `classic m`
        # folds into. Fails if the direct form stays refused, or if the classic cut is admitted where Lean has no such
        # constructor (the comparator's members are numerals) or in a malformed spelling.
        for ct in ('{ t1 := some (.classic 60), t5 := some (.classic 60) }',
                   '{ t1 := some (.classic 60), t2 := some (.classic 60), t5 := some (.classic 60) }',
                   '{ t2 := some (Shor.HybridCut.classic 7), wide := some 85 }',
                   '{ t1 := some (.classic 60), t2 := some (.leadingBit 85), t5 := some (.truncated 85) }'):
            with self.subTest(ct=ct):
                validate(self.src(self.HYBRID + f'\ndef submittedHybridApproxCT : Shor.HybridApproxCT := {ct}'))
        expected = f'{self.PREFIX}5, {self.APPROX_ONLY}'
        for ct in ('{ wide := some (.classic 60) }', '{ t1 := some (.classic) }', '{ t1 := some (.classic m) }',
                   '{ t1 := some (.classical 60) }', '{ t1 := .classic 60 }', '{ t1 := some (.classic 60 7) }',
                   '{ t1 := some (.classic -1) }'):
            with self.subTest(ct=ct):
                self.assertEqual(self.refusal(self.src(
                    self.HYBRID + f'\ndef submittedHybridApproxCT : Shor.HybridApproxCT := {ct}')), expected)
        self.assertEqual(self.refusal(self.src(
            'def submittedHybridApproxCT : Shor.HybridApproxCT := { t1 := some (.classic 60) }')),
            expected.replace('line 5', 'line 4'))

    def test_the_comparator_qft_family_is_accepted_beside_the_hybrid(self):
        # Fails if the `comparator` family stays refused by name beside the shipped hybrid.
        measured = 'def submittedDesign : Shor.SubmissionDesign := { readout := .semiclassical }\n'
        head = (f'import ForShor.ShorVerification.Framework.Policy\nimport {self.ps.COMPARATOR_IMPORT}\n'
                'import ForShor.ShorVerification.Framework.FullRunDesign\n')
        for value in ('{ comparator := some ⟨.catalytic, .exact⟩ }', '{ data := some ⟨.catalytic, .exact⟩, comparator := some ⟨.rossSelinger, .exact⟩ }'):
            with self.subTest(value=value):
                self.assertTrue(self.ps.declared_full_run(self.src(
                    measured + self.HYBRID + f'\ndef submittedFullRunDesign : Shor.FullRunDesign :=\n  {value}', head=head)))

    def test_comparator_rotations_fallback_is_accepted_beside_the_hybrid_only(self):
        # the rotation fallback. Fails if `comparatorRotations := some .fallback` is refused beside the shipped hybrid, or admitted without it.
        measured = 'def submittedDesign : Shor.SubmissionDesign := { readout := .semiclassical }\n'
        head = (f'import ForShor.ShorVerification.Framework.Policy\nimport {self.ps.COMPARATOR_IMPORT}\n'
                'import ForShor.ShorVerification.Framework.FullRunDesign\n')
        value = '{ comparator := some ⟨.rossSelinger, .exact⟩, comparatorRotations := some .fallback }'
        self.assertTrue(self.ps.declared_full_run(self.src(
            measured + self.HYBRID + f'\ndef submittedFullRunDesign : Shor.FullRunDesign :=\n  {value}', head=head)))
        alone = '{ comparatorRotations := some .fallback }'
        plain = 'import ForShor.ShorVerification.Framework.Policy\nimport ForShor.ShorVerification.Framework.FullRunDesign\n'
        self.assertIn('the `comparator` QFT family', self.refusal(
            self.src(measured + f'def submittedFullRunDesign : Shor.FullRunDesign :=\n  {alone}', head=plain)))

    def test_a_catalytic_phase_product_step_is_refused_beside_the_hybrid_and_beside_a_rotation_fallback(self):
        # Fails if the gate admits a catalytic step beside the shipped hybrid (Lean's `comparatorCatalyticStep`) or beside
        # a rotation-fallback backend (Lean's `body?` has none), or refuses the explicit default step beside the hybrid.
        measured = 'def submittedDesign : Shor.SubmissionDesign := { readout := .semiclassical }\n'
        head = (f'import ForShor.ShorVerification.Framework.Policy\nimport {self.ps.COMPARATOR_IMPORT}\n'
                'import ForShor.ShorVerification.Framework.FullRunDesign\n')
        plain = 'import ForShor.ShorVerification.Framework.Policy\nimport ForShor.ShorVerification.Framework.FullRunDesign\n'
        step = 'step2 := some (.catalytic ⟨1, 3, by decide, by decide, by decide⟩)'
        design = 'def submittedFullRunDesign : Shor.FullRunDesign :=\n  {{ {} }}'
        # freeing:A1 begin
        # A catalytic Step 1, 2 or 5 beside the shipped hybrid is admitted beside the measured readout (the reference macro,
        # `export_v2.steps_compose.project_hybrid`); a Step 4 names the scratch comparator's product and stays refused, and so
        # does any step beside the hybrid on the coherent reference run.
        self.ps.validate(self.src(measured + self.HYBRID + '\n' + design.format(step), head=head))
        reason = self.refusal(self.src(measured + self.HYBRID + '\n' + design.format(step.replace('step2', 'step4')), head=head))
        self.assertIn('sets a catalytic phase-product step (`step4`) beside `' + self.HYBRID + '`', reason)
        reason = self.refusal(self.src(self.HYBRID + '\n' + design.format(step), head=head))
        self.assertIn('sets a catalytic phase-product step (`step2`) beside `' + self.HYBRID + '`', reason)
        # freeing:A1 end
        # freeing:E1 begin
        # beside a rotation-fallback backend the step is one expected price on the step's deterministic base (measured
        # readout); the coherent reference run keeps the refusal of the pair.
        for rotation in ('dataRotations := some .fallback', 'scratchRotations := some Shor.RotationBackend.fallback'):
            with self.subTest(rotation=rotation):
                self.ps.validate(self.src(measured + design.format(f'{step}, {rotation}'), head=plain))
                reason = self.refusal(self.src(design.format(f'{step}, {rotation}'), head=plain))
                self.assertIn('together with a synthesis method', reason)
        # freeing:E1 end
        self.assertTrue(self.ps.declared_full_run(self.src(
            measured + design.format(step), head=plain)))
        self.assertTrue(self.ps.declared_full_run(self.src(
            measured + self.HYBRID + '\n' + design.format('comparator := some ⟨.catalytic, .exact⟩, step2 := some .rossSelinger'),
            head=head)))

    def test_the_comparator_qft_family_is_refused_by_name_in_a_design(self):
        # Fails if a design naming the `comparator` family WITHOUT the hybrid reaches the design-literal check (and is
        # told the field is unknown) instead of being refused by name.
        measured = 'def submittedDesign : Shor.SubmissionDesign := { readout := .semiclassical }\n'
        head = 'import ForShor.ShorVerification.Framework.Policy\nimport ForShor.ShorVerification.Framework.FullRunDesign\n'
        for family in ('some ⟨.rossSelinger, .exact⟩', 'some ⟨.catalytic, .exact⟩'):
            with self.subTest(family=family):
                value = f'{{ comparator := {family} }}'
                self.assertEqual(self.refusal(self.src(measured + f'def submittedFullRunDesign : Shor.FullRunDesign :=\n  {value}', head=head)),
                                 f'submittedFullRunDesign is not accepted as written: line 5, this declaration selects the '
                                 f'non-default full-run design `{value}`, which names the `comparator` QFT family (it names '
                                 f'the HRS-PP-hybrid comparator transforms, and is accepted only beside `{self.HYBRID}`) '
                                 '(`comparator`); a full-run '
                                 'design chooses only the data, work and scratch QFT families (Ross-Selinger or catalytic, '
                                 'exact or approximate), catalytic phase-product steps and synthesis methods (fallback, '
                                 'mixedFallback, direct) on the reference topology')

    def test_the_import_is_allowed_only_beside_the_explicit_default(self):
        import policy_source as ps
        expected = (f'{ps.IMPORT_REFUSAL}: line 2 imports {ps.COMPARATOR_IMPORT}, which an ordinary submission may import '
                    f'only together with the explicit default `{self.DEFAULT}`')
        for body in ('', 'def other := 1'):
            with self.subTest(body=body):
                self.assertEqual(self.refusal(self.src(body)), expected)

    def test_the_default_is_recognised_on_the_phaseproduct_board_only(self):
        # PTPPolicyCheck refuses any submittedComparator, `.scratch` included.
        message = self.refusal(self.src(self.DEFAULT, board='PTPPolicySubmission'))
        self.assertTrue(message.startswith(f'{self.PREFIX}4, this declaration selects the default scratch comparator, but not in the shipped form'), message)
        self.assertIn('inside `namespace PolicySubmission`', message)

    def test_the_qualification_mode_does_not_relax_the_comparator(self):
        # `qualify_full_run` qualifies a full run, not a comparator: fails if the flag skips this gate.
        with self.assertRaisesRegex(ValueError, '^submittedComparator is not accepted as written'):
            validate(self.src(self.HYBRID + '\n  |> id'), qualify_full_run=True)

    def test_the_three_comparator_cause_classes_never_share_a_message(self):
        causes = {self.refusal(self.src(b)).split(', ', 1)[1].split(' (')[0] for b in
                  (self.HYBRID + '\n  |> id', 'private ' + self.DEFAULT,
                   'def other := submittedComparator')}
        self.assertEqual(len(causes), 3)


class ComparatorRulingsD21ToD36(unittest.TestCase):
    """The comparator framework after the comparator framework's cut and route rules: the catalytic a = -M route selector (route A its default),
    the approximate CT's per-slot cutoffs and its one default `{}`, and selective-kick parameters in a design. Now a
    non-default route or cutoff is accepted beside the shipped hybrid only, and refused by name everywhere else; each
    explicit default is identical to omission. At least two examples per class, exact messages; each test names the production change that
    would fail it."""

    import policy_source as ps
    HEAD = f'import ForShor.ShorVerification.Framework.Policy\nimport {ps.COMPARATOR_IMPORT}\n'
    ROUTE_A = 'def submittedScaledCatalyticRoute : Shor.ScaledCatalyticRoute := .inPlaceMultiply'
    EMPTY_CT = 'def submittedHybridApproxCT : Shor.HybridApproxCT := {}'
    SCRATCH = 'def submittedComparator : Shor.ComparatorChoice := .scratch'
    PREFIX = 'submittedComparator is not accepted as written: line '
    SHAPE = ('one public `def` at column 0 directly inside `namespace PolicySubmission`, with the repo type, the value on '
             'the same line, nothing continuing it on the next line, no attribute or modifier line before it, and '
             'declared exactly once')
    HYBRID = 'def submittedComparator : Shor.ComparatorChoice := .hrsPPHybrid'
    ROUTE_ONLY = ('a non-default route (`.leafY`, `.extendedHalf`, `.partialProductKicks`) is accepted only beside '
                  f'`{HYBRID}` (Lean\'s `Shor.OptIn.scaledRouteOn`: beside the scratch comparator the a = -M transform is the '
                  f'`scratch` family\'s, so the route names nothing), as {SHAPE}')
    APPROX_ONLY = ComparatorSelector.APPROX_ONLY

    def src(self, body, head=None, board='PolicySubmission'):
        return f'{self.HEAD if head is None else head}namespace {board}\n{body}\ndef points := #[1, 2, 3]\nend {board}\n'

    def refusal(self, source):
        with self.assertRaises(ValueError) as caught:
            validate(source)
        return str(caught.exception)

    def approx_ct(self, line):
        return f'{self.PREFIX}{line}, {self.APPROX_ONLY}'

    def test_each_explicit_default_is_identical_to_omission_and_admits_the_import(self):
        # Fails if `_DEFAULT_FORMS` loses the `{}` or route A form, or the import rule still names `.scratch` alone.
        import policy_source as ps
        omitted = ps.strip_lean_comments(self.src('', head='import ForShor.ShorVerification.Framework.Policy\n'))
        for body, consumed in (
                (self.ROUTE_A, {'submittedScaledCatalyticRoute'}),
                ('def submittedScaledCatalyticRoute : _root_.Shor.ScaledCatalyticRoute := Shor.ScaledCatalyticRoute.inPlaceMultiply',
                 {'submittedScaledCatalyticRoute'}),
                (self.EMPTY_CT, {'submittedHybridApproxCT'}),
                ('def submittedHybridApproxCT : Shor.HybridApproxCT := { }', {'submittedHybridApproxCT'}),
                (f'{self.SCRATCH}\n{self.EMPTY_CT}\n{self.ROUTE_A}',
                 {'submittedComparator', 'submittedHybridApproxCT', 'submittedScaledCatalyticRoute'})):
            with self.subTest(body=body):
                text = ps.strip_lean_comments(self.src(body))
                validate(self.src(body))
                self.assertFalse(ps.check_comparator_selector(text))
                self.assertEqual(set(ps.default_selectors(text)[1]), consumed)
                residual = ps.without_default_selectors(text).split('\n')
                self.assertEqual([l for l in residual[2:] if l], [l for l in omitted.split('\n')[1:] if l])

    def test_a_non_default_route_is_refused_without_the_hybrid(self):
        # Fails if a B route is admitted without the shipped hybrid.
        for value in ('.leafY', '.partialProductKicks', 'Shor.ScaledCatalyticRoute.extendedHalf'):
            with self.subTest(value=value):
                self.assertEqual(
                    self.refusal(self.src(f'def submittedScaledCatalyticRoute : Shor.ScaledCatalyticRoute := {value}')),
                    f'{self.PREFIX}4, this declaration selects a non-default catalytic a = -M route, and {self.ROUTE_ONLY}')

    def test_a_non_default_route_is_accepted_beside_the_hybrid(self):
        # Fails if `_HYBRID_FORMS` loses a route; Lean decides the catalytic-family rule.
        for value in ('.leafY', '.extendedHalf', 'Shor.ScaledCatalyticRoute.partialProductKicks'):
            with self.subTest(value=value):
                validate(self.src(f'{self.HYBRID}\ndef submittedScaledCatalyticRoute : Shor.ScaledCatalyticRoute := {value}'))

    def test_a_route_off_its_shipped_form_is_refused_beside_the_hybrid(self):
        # A continued route is not consumed; a `private` line after the hybrid stops the walker consuming the hybrid
        # itself (the next line must start a command at column 0, as for every recognised declaration).
        for body, line, what in (
                (f'{self.HYBRID}\ndef submittedScaledCatalyticRoute : Shor.ScaledCatalyticRoute := .leafY\n  |> id', 5,
                 'the non-default catalytic a = -M route'),
                (f'{self.HYBRID}\nprivate def submittedScaledCatalyticRoute : Shor.ScaledCatalyticRoute := .leafY', 4,
                 'the non-default comparator')):
            with self.subTest(body=body):
                self.assertTrue(self.refusal(self.src(body)).startswith(
                    f'{self.PREFIX}{line}, this declaration selects {what}'))

    def test_route_a_written_the_wrong_way_is_told_to_rewrite_it(self):
        # Fails if a mis-shaped route A is consumed as the default.
        for body, line in (('private ' + self.ROUTE_A, 4), (self.ROUTE_A + '\n' + self.ROUTE_A, 5),
                           ('@[simp]\n' + self.ROUTE_A, 5)):
            with self.subTest(body=body):
                self.assertEqual(self.refusal(self.src(body)),
                                 f'{self.PREFIX}{line}, this declaration selects the default route A, but not in the '
                                 f'shipped form `{self.ROUTE_A}` ({self.SHAPE}); rewrite it, or omit it, and the ordinary '
                                 'route accepts the policy')

    def test_a_bare_route_mention_is_told_to_delete_it(self):
        for body, line in (('def other := submittedScaledCatalyticRoute', 4),
                           (self.ROUTE_A + '\ndef other := submittedScaledCatalyticRoute', 5)):
            with self.subTest(body=body):
                self.assertEqual(self.refusal(self.src(body)),
                                 f'{self.PREFIX}{line}, the name is used here but does not declare a selector, and an '
                                 'ordinary submission may not mention it at all; remove the mention')

    def test_the_per_slot_approximate_ct_is_refused_by_name(self):
        # Fails if the `{}` recogniser consumes a declaration that cuts something, or a mis-shaped `{}`.
        for body, line in (('def submittedHybridApproxCT : Shor.HybridApproxCT := { t1 := some (.truncated 85) }', 4),
                           ('def submittedHybridApproxCT : Shor.HybridApproxCT := { wide := some 40, low := some 40 }', 4),
                           ('def submittedHybridApproxCT : Shor.HybridApproxCT := { t2 := some (.leadingBit 12) }', 4),
                           ('private ' + self.EMPTY_CT, 4), (self.EMPTY_CT + '\n' + self.EMPTY_CT, 5)):
            with self.subTest(body=body):
                self.assertEqual(self.refusal(self.src(body)), self.approx_ct(line))

    def test_the_new_defaults_are_recognised_on_the_phaseproduct_board_only(self):
        # PTPPolicyCheck refuses all three declarations.
        self.assertEqual(self.refusal(self.src(self.EMPTY_CT, board='PTPPolicySubmission')), self.approx_ct(4))
        message = self.refusal(self.src(self.ROUTE_A, board='PTPPolicySubmission'))
        self.assertTrue(message.startswith(f'{self.PREFIX}4, this declaration selects the default route A, but not in the shipped form'), message)

    def test_the_first_cause_in_comparator_route_order_is_reported(self):
        # The comparator is checked first, then the approximate CT, then the route.
        self.assertTrue(self.refusal(self.src(
            'def submittedScaledCatalyticRoute : Shor.ScaledCatalyticRoute := .leafY\n'
            'def submittedComparator : Shor.ComparatorChoice := .hrsPPHybrid', board='PTPPolicySubmission')).startswith(
            f'{self.PREFIX}5, this declaration selects the non-default comparator'))
        self.assertEqual(self.refusal(self.src(
            'def submittedScaledCatalyticRoute : Shor.ScaledCatalyticRoute := .leafY\n'
            'def submittedHybridApproxCT : Shor.HybridApproxCT := { t1 := some (.truncated 85) }')), self.approx_ct(5))

    def test_kick_parameters_in_a_design_are_priced_on_step2_and_step4_only(self):
        # Freeing H3: the typed `selectiveKick { .. }` parameters are admitted on Step 2 and Step 4 beside the semiclassical readout
        # (`kick_overlay.py` prices them), and refused by name on every other step. Fails if a kick on Step 1 gets past the gate.
        import policy_source
        head = 'import ForShor.ShorVerification.Framework.Policy\nimport ForShor.ShorVerification.Framework.FullRunDesign\n'
        measured = 'def submittedDesign : Shor.SubmissionDesign := { readout := .semiclassical }\n'
        design = '{ step4 := some (.selectiveKick { maxGradientBits := 8 }) }'
        text = self.src(measured + f'def submittedFullRunDesign : Shor.FullRunDesign :=\n  {design}', head=head)
        validate(text)
        self.assertIs(policy_source.declared_full_run(text), True)
        design = '{ step1 := some .selectiveKick }'
        reason = self.refusal(self.src(measured + f'def submittedFullRunDesign : Shor.FullRunDesign :=\n  {design}', head=head))
        self.assertTrue(reason.startswith('submittedFullRunDesign is not accepted as written: line 5, R:kick-step: '), reason)
        self.assertIn('`step1 := some .selectiveKick`', reason)

    def test_the_route_cause_classes_never_share_a_message(self):
        causes = {self.refusal(self.src(b)).split(', ', 1)[1].split(' (')[0] for b in
                  ('def submittedScaledCatalyticRoute : Shor.ScaledCatalyticRoute := .leafY', 'private ' + self.ROUTE_A,
                   'def other := submittedScaledCatalyticRoute')}
        self.assertEqual(len(causes), 3)


class HybridStep3(unittest.TestCase):
    """`submittedHybridStep3` -- `.borrowedHelper` is the default (identical to omission), `.flagCarry`
    is accepted only beside the hybrid's shipped form, every other form is refused by `selector_cause`'s classes."""
    import policy_source as ps
    HEAD = f'import ForShor.ShorVerification.Framework.Policy\nimport {ps.COMPARATOR_IMPORT}\n'
    HYBRID = 'def submittedComparator : Shor.ComparatorChoice := .hrsPPHybrid'
    FLAG = 'def submittedHybridStep3 : Shor.HybridStep3 := .flagCarry'
    BORROWED = 'def submittedHybridStep3 : Shor.HybridStep3 := .borrowedHelper'

    def src(self, *decls, namespace='PolicySubmission'):
        body = ''.join(d + '\n' for d in decls)
        return f'{self.HEAD}namespace {namespace}\n{body}def points := #[1, 2, 3]\nend {namespace}\n'

    def test_accepted(self):
        # Fails if the shipped flag form beside the hybrid, or the explicit default, is refused.
        for decls, hybrid in [((self.HYBRID, self.FLAG), True), ((self.HYBRID, self.BORROWED), True),
                              ((self.BORROWED,), False),
                              ((self.HYBRID, 'def submittedHybridStep3 : Shor.HybridStep3 := Shor.HybridStep3.flagCarry'), True)]:
            self.ps.validate(self.src(*decls))
            self.assertEqual(self.ps.declared_comparator(self.src(*decls)), hybrid)

    def test_refused(self):
        # Fails if the flag Step 3 is accepted without the hybrid, privately, with another value, or as a bare mention.
        for decls, cause in [
                ((self.FLAG,), 'this declaration selects the flag-carry Step 3, and the flag-carry Step 3'),
                # a modifier line after the hybrid's declaration un-recognises both (the gate's existing discipline)
                ((self.HYBRID, 'private ' + self.FLAG), 'is accepted only'),
                (('private ' + self.FLAG, self.HYBRID), 'is accepted only'),
                ((self.HYBRID, 'def submittedHybridStep3 : Shor.HybridStep3 := .other'),
                 'this declaration selects the non-default hybrid Step 3 `.other`'),
                ((self.HYBRID, self.FLAG, self.FLAG), 'this declaration selects the non-default hybrid Step 3'),
                ((self.HYBRID, 'def x := submittedHybridStep3'), 'the name is used here but does not declare a selector')]:
            with self.assertRaises(ValueError) as caught:
                self.ps.validate(self.src(*decls))
            self.assertTrue(str(caught.exception).startswith(self.ps.COMPARATOR_REFUSAL), str(caught.exception))
            self.assertIn(cause, str(caught.exception))

    def test_not_on_the_ptp_board(self):
        # Fails if the PhaseTripleProduct board accepts the hybrid's Step 3 (it has no comparator option).
        with self.assertRaises(ValueError):
            self.ps.check_comparator_selector(self.src(self.BORROWED, namespace='PTPPolicySubmission'))
