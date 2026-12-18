"""The digest harness must cover what it claims, and `qualify_full_run=True` must only ever relax the gate.

The defect these tests exist to prevent: a row built as `verdict(call, *args)` fed a keyword argument through a
trailing comma, which silently becomes a duplicate of the row above it and reports coverage that does not exist.
"""
import inspect
import re
import unittest

import policy_source as ps
import source_gate_surface as sgs

# freeing:integration begin -- once rows have landed the gate's verdicts moved on purpose (the declared flips of `freeing_pre_free`):
# the base commit's digests are kept as the FROZEN baselines (`sgs.SURFACE_DIGEST` is the pre-free digest the flip guard compares),
# and these are the integrated tree's, each the digest the CURRENT gate computes over the same sources. They are re-pinned once,
# when every gate row has landed; a later gate edit moves them and names itself in the flip list.
# Re-pinned for row OR1 (owner rulings D1/D4, 2026-12-18): the route refusal's wording moved, no verdict did.
import freeing_pre_free as _fpf
LANDED = bool(_fpf.load_flips()["rows"])
INTEGRATED_DIGESTS = {
    'SURFACE_DIGEST': '6e3a7eab37b1f4b736dd703340c97a57fa454b36225b779f4a2a93780067398e',
    'PRE_COMPARATOR_DIGEST': 'b8864af1d583cd5c6427eee8eab8ef1add4dec15940727fccd326beeee63b430',
    'PRE_HYBRID_LIFT_DIGEST': 'b93591d8e44c1ad7c058649f747ab72e22ffd2c848a576998146cd3f8ad6a09b',
    'PRE_EXPONENT_DIGEST': '67f2c6d0b6e3a9d60b4160c880d94b21d153ce89ddbdefa620bb926ba5ace041',
    'PRE_CMA_DIGEST': 'cbb67c8769922fa36d5fc2ac628b823673635062336c98d22eca845d0028c0e4',
    'PRE_SYNTHESIS_DIGEST': '2cda2384c4b46e4a9a65fc2addddec9b9d51f75dd7babe131e29c70e043c9a44',
    'PRE_CLASSIC_DIGEST': 'cfe7b5dfb2754122132dfd1f228561b8ca263334fd8698fe37dec2a3fd41e9c2',
}


def pinned(name):
    return INTEGRATED_DIGESTS[name] if LANDED else getattr(sgs, name)
# freeing:integration end


CORPUS_SIZE = 1941     # 2 boards x 10 headers x 97 bodies, + 1 edge source. Read off the axes, not chosen.
PRE_CLASSIC_SIZE = 1901            # the corpus before the classic cut was admitted directly: 2 x 10 x 95 + 1
PRE_SYNTHESIS_SIZE = 1781          # the corpus before the synthesis methods: 2 x 10 x 89 + 1
PRE_CMA_SIZE = 1701         # the corpus before the catalytic phase-product step: 2 x 10 x 85 + 1
PRE_EXPONENT_SIZE = 1621         # the corpus before the exponent family beside the coherent readout: 2 x 10 x 81 + 1
PRE_COMPARATOR_SIZE = 793   # the corpus before the comparator selector: 2 x 9 x 44 + 1
PRE_P2_SIZE = 1181          # the corpus of the first comparator draft: 2 x 10 x 59 + 1
PRE_HYBRID_LIFT_SIZE = 1361         # the 1541 earlier sources, minus the 180 with a body the comparator change moves (2 x 10 x 9)


class Corpus(unittest.TestCase):
    def test_the_corpus_sources_are_all_distinct(self):
        names = [name for name, _ in sgs.sources()]
        texts = [text for _, text in sgs.sources()]
        self.assertEqual(len(names), CORPUS_SIZE)
        self.assertEqual(len(set(names)), CORPUS_SIZE, 'source names must be unique or the digest silently drops rows')
        self.assertEqual(len(set(texts)), CORPUS_SIZE, 'duplicate sources inflate the claimed corpus size')

    def test_every_refusal_branch_of_validate_is_reached_by_some_source(self):
        # The guard against sizing the corpus to a target again: each branch is named by a probe, and the corpus
        # must independently produce the same refusal. Fails if an axis is trimmed to make a count come out.
        probes = {
            'byte ceiling': 'import ' + sgs.POLICY_IMPORT + '\n-- ' + 'x' * (ps.MAX_BYTES + 1) + '\n',
            'build-time command': 'namespace PolicySubmission\n#eval 1\nend PolicySubmission\n',
            'escaped identifier': 'namespace PolicySubmission\ndef \u00abx\u00bb := 1\nend PolicySubmission\n',
            'banned token': 'namespace PolicySubmission\ndef p := by native_decide\nend PolicySubmission\n',
            # `structure`, not `def`: `def` is itself a template header command and is accepted.
            'unsupported header': 'structure Foo where\n  x : Nat\n',
            'empty import': 'import \nnamespace PolicySubmission\nend PolicySubmission\n',
            'unapproved module': 'import ForShor.OtherModule\nnamespace PolicySubmission\nend PolicySubmission\n',
            'full-run selector': 'namespace PolicySubmission\ndef other := submittedFullRunDesign\nend PolicySubmission\n',
        }
        anonymise = lambda message: re.sub(r'line \d+', 'line N', message)
        reached = {anonymise(sgs.verdict(ps.validate, text)[1]) for _, text in sgs.sources()}
        for label, probe in probes.items():
            with self.subTest(branch=label):
                expected = sgs.verdict(ps.validate, probe)
                self.assertEqual(expected[0], 'ValueError', f'{label} probe must refuse')
                self.assertIn(anonymise(expected[1]), reached, f'no corpus source reaches the {label} branch')

    def test_the_corpus_is_stable_across_calls(self):
        self.assertEqual(list(sgs.sources()), list(sgs.sources()))


class Coverage(unittest.TestCase):
    """The claims in the module docstring, each as an executable check."""

    def test_qualify_full_run_is_keyword_only_so_a_positional_helper_cannot_reach_it(self):
        # This is WHY the scratch row was dead: no trailing comma could ever have passed it.
        kind = inspect.signature(ps.validate).parameters['qualify_full_run'].kind
        self.assertIs(kind, inspect.Parameter.KEYWORD_ONLY)
        with self.assertRaises(TypeError):
            ps.validate('', True)

    def test_verdict_forwards_keyword_arguments(self):
        # Fails if `verdict` is narrowed back to `(call, *args)`.
        self.assertIn('kwargs', inspect.signature(sgs.verdict).parameters)
        source = f'import {ps.FULL_RUN_IMPORT}\nnamespace PolicySubmission\ndef submittedFullRunDesign : Shor.FullRunDesign := .quotientExact\nend PolicySubmission\n'
        self.assertEqual(sgs.verdict(ps.validate, source)[0], 'ValueError')
        self.assertEqual(sgs.verdict(ps.validate, source, qualify_full_run=True)[0], 'ok')

    def test_the_two_validate_rows_are_not_byte_copies(self):
        # The exact defect. Fails if `validate_qfr` stops passing the keyword.
        observed = sgs.observations()
        differing = [n for n, r in observed.items() if r['validate'] != r['validate_qfr']]
        self.assertTrue(differing, 'validate_qfr must observe a branch the plain row does not')
        # 345 of 739 before the three admitted-design bodies were added; 390 of 793 with them; 445 of 1181 with the
        # comparator header and bodies (the new sources that differ are the full-run ones the new header multiplies);
        # 480 of 1541 with the cut-and-route bodies (the 35 new ones are the kick-parameter design body's); 496 of 1621 with the
        # the comparator change bodies (the hybrid's design body is a full-run body, and the accepted hybrid forms take the full-run import
        # under qualification like every other accepted body).
        # the exponent family beside the coherent readout adds 60 of its 80: the exponent design bodies are full-run bodies, decided alike on both paths only where
        # the plain path already accepts (beside the coherent readout) or both refuse with the same cause.
        # The four catalytic phase-product step bodies add 70 of their 80, as full-run bodies do.
        # The six synthesis-method bodies add 90 of their 120, as full-run bodies do; 80 once a step's method beside the
        # hybrid is admitted (that body is then decided on both paths alike where the hybrid is accepted).
        # The two classic-cut bodies add 3 of their 40, exactly as the hybrid's shipped cut body does (the admitted cut
        # takes the full-run import under qualification like every other accepted body).
        # Freeing G1/G2 (the coherent run's designs and methods): 20 of the full-run bodies are now decided alike on both paths
        # (the plain path accepts them where it refused), so 689 of 1941.
        self.assertEqual(len(differing), 669 if LANDED else 689, 'the two rows differ on a known 689 of 1941 sources (669 with every freed row landed)')      # freeing:integration

    def test_selector_cause_is_actually_called_for_every_selector(self):
        # The second half of the defect: a documented row that was never invoked.
        causes = sgs._selector_causes(ps.strip_lean_comments(
            'namespace PolicySubmission\ndef other := submittedFullRunDesign\nend PolicySubmission\n'))
        self.assertEqual(causes['submittedFullRunDesign'][0], 'ok')
        self.assertIn('remove the mention', causes['submittedFullRunDesign'][1])
        self.assertEqual(causes['submittedPrimitive'], ('absent', ''))
        reached = {s for _, text in sgs.sources()
                   for s, v in sgs._selector_causes(ps.strip_lean_comments(text)).items() if v[0] == 'ok'}
        self.assertEqual(reached, {'submittedFullRunDesign', 'submittedPrimitive', 'submittedDesign', 'submittedComparator',
                                   'submittedScaledCatalyticRoute'})

    def test_every_declared_entry_point_has_a_row(self):
        rows = sgs.observe('namespace PolicySubmission\nend PolicySubmission\n')
        self.assertEqual(tuple(rows), sgs.ENTRY_POINTS)
        self.assertEqual(len(sgs.ENTRY_POINTS), 12)
        self.assertEqual(len(set(sgs.ENTRY_POINTS)), 12)


class Digest(unittest.TestCase):
    def test_the_admitted_design_is_admitted_only_beside_the_readout_on_the_phaseproduct_board(self):
        # Production change that would fail this: admitting the design without the
        # readout declaration, on the PhaseTripleProduct board, or with a topology.
        observed = sgs.observations()
        for name, rows in observed.items():
            board, header, body = name.split('|') if name.count('|') == 2 else (None, None, None)
            if body == 'fullrun/design-beside-readout' and board == 'PolicySubmission' and header in ('policy', 'policy+fullrun', 'fullrun-only', 'two-on-a-line', 'no-import'):
                self.assertEqual(rows['validate'], ('ok', 'None'), name)
                self.assertEqual(rows['check_full_run_selector'], ('ok', 'True'), name)
            elif body == 'fullrun/design-alone' and board == 'PolicySubmission' and header in ('policy', 'policy+fullrun', 'fullrun-only', 'two-on-a-line', 'no-import'):
                # freeing G1 (S3-fix, `coherentOffered` on every topology): a QFT family alone without a readout declaration is not a design
                # Lean offers beside the coherent readout, so the refusal of the base stands for this body
                self.assertEqual(rows['validate'][0], 'ValueError', name)
            elif body in ('fullrun/design-beside-readout', 'fullrun/design-alone', 'fullrun/design-topology'):
                self.assertEqual(rows['validate'][0], 'ValueError', name)

    def test_the_pinned_digest_holds(self):
        self.assertEqual(sgs.digest(sgs.ENTRY_POINTS), pinned('SURFACE_DIGEST'))

    def test_the_comparator_selector_moved_nothing_on_the_earlier_corpus(self):
        # Default preservation on the gate: the nine earlier rows, recomputed by the CURRENT gate over exactly the 793
        # earlier sources, reproduce the earlier pinned baseline byte for byte. Fails if the comparator gate, its import
        # rule, its `_REFUSED_AXES` entry or its intake refusal changes any verdict or message on a source that does not
        # mention the comparator.
        digest, count = sgs.pre_comparator_digest()
        self.assertEqual(count, PRE_COMPARATOR_SIZE)
        self.assertEqual(digest, pinned('PRE_COMPARATOR_DIGEST'))

    def test_the_pre_comparator_check_can_fail(self):
        # The check above is not vacuous: perturbing one earlier source's verdict moves the digest.
        observed = {n: sgs.observe(t) for n, t in sgs.sources() if sgs._pre_comparator_source(n)}
        name = next(iter(observed))
        observed[name]['validate'] = ('ValueError', 'injected')
        self.assertNotEqual(sgs.digest(sgs.PRE_COMPARATOR_ENTRY_POINTS, observed), sgs.PRE_COMPARATOR_DIGEST)

    def test_the_first_comparator_draft_moved_only_where_the_lift_moves(self):
        # `PRE_ROUTE_DIGEST` (the comparator framework's cut and route rules moved nothing on the first draft's 1181 sources) held until the comparator change, which moves
        # the hybrid's own forms on purpose; it is superseded by `PRE_HYBRID_LIFT_DIGEST` below, computed by the earlier gate.
        # What remains checkable: the first draft's sources are exactly those PRE_HYBRID_LIFT_DIGEST covers plus the moved ones.
        digest, count = sgs.pre_route_digest()
        self.assertEqual(count, PRE_P2_SIZE)
        self.assertNotEqual(digest, sgs.PRE_ROUTE_DIGEST)
        p2 = {n for n, _ in sgs.sources() if sgs._pre_route_source(n)}
        self.assertEqual(len([n for n in p2 if sgs._pre_hybrid_lift_source(n)]), PRE_P2_SIZE - 2 * 10 * 4)

    def test_the_lift_moved_nothing_outside_the_hybrid_forms(self):
        # Default preservation for the comparator change (R:cmp-unpriced lifted): all 11 rows of the gate as it was before the comparator change, recomputed
        # by the CURRENT gate over the 1361 earlier sources that carry no `_HYBRID_LIFT_MOVED_BODIES` body, reproduce the digest
        # the earlier gate (1e629e7) computed over them byte for byte. Fails if the hybrid's shipped forms, the
        # `comparator` design family beside it, or the intake's `comparator_declared` move any verdict or message on a
        # source that does not select the hybrid, a cutting approximate CT, a non-default route or the comparator family.
        digest, count = sgs.pre_hybrid_lift_digest()
        self.assertEqual(count, PRE_HYBRID_LIFT_SIZE)
        self.assertEqual(digest, pinned('PRE_HYBRID_LIFT_DIGEST'))

    def test_the_exponent_family_moved_nothing_on_the_earlier_corpus(self):
        # Default preservation for the exponent family beside the coherent readout: the 11 earlier rows, recomputed by the CURRENT gate over exactly the 1621 sources
        # the corpus had before the exponent family beside the coherent readout, reproduce that corpus's pinned digest byte for byte. Fails if lifting the exponent
        # axis beside the coherent readout moves any verdict or message on a source that does not name the exponent
        # family (the coherent data design, the measured designs, every default and refusal included).
        digest, count = sgs.pre_exponent_digest()
        self.assertEqual(count, PRE_EXPONENT_SIZE)
        self.assertEqual(digest, pinned('PRE_EXPONENT_DIGEST'))

    def test_the_catalytic_step_moved_only_the_full_run_closing_sentence_on_the_earlier_corpus(self):
        # Default preservation for the catalytic phase-product step: the 12 earlier rows, recomputed by the CURRENT gate
        # over exactly the 1701 sources the corpus had before it, reproduce that corpus's pinned digest byte for byte once
        # the full-run refusal's closing sentence is mapped back. Fails if admitting the step (or refusing it beside the
        # hybrid or a rotation backend) moves any verdict, or any message other than that sentence, on an earlier source.
        digest, count = sgs.pre_cma_digest()
        self.assertEqual(count, PRE_CMA_SIZE)
        self.assertEqual(digest, pinned('PRE_CMA_DIGEST'))
        # The map is not vacuous: without it the earlier digest does not hold.
        observed = {n: sgs.observe(t) for n, t in sgs.sources() if sgs._pre_cma_source(n)}
        self.assertNotEqual(sgs.digest(sgs.PRE_CMA_ENTRY_POINTS, observed), sgs.PRE_CMA_DIGEST)

    def test_the_synthesis_methods_moved_only_two_messages_on_the_earlier_corpus(self):
        # Default preservation for the synthesis methods: all 13 rows, recomputed by the CURRENT gate over exactly the
        # 1781 sources the corpus had before them, reproduce that corpus's pinned digest once the two moved messages are
        # mapped back. Fails if admitting the methods moves any verdict, or any other message, on an earlier source.
        digest, count = sgs.pre_synthesis_digest()
        self.assertEqual(count, PRE_SYNTHESIS_SIZE)
        self.assertEqual(digest, pinned('PRE_SYNTHESIS_DIGEST'))
        observed = {n: sgs.observe(t) for n, t in sgs.sources() if sgs._pre_synthesis_source(n)}
        self.assertNotEqual(sgs.digest(sgs.ENTRY_POINTS, observed), sgs.PRE_SYNTHESIS_DIGEST)

    def test_the_classic_cut_moved_only_the_approximate_ct_message_on_the_earlier_corpus(self):
        # Default preservation for the classic cut written directly: every row, recomputed by the CURRENT gate over the
        # 1901 sources the corpus had before it, reproduces that corpus's pinned digest once the approximate CT's refusal
        # is mapped back. Fails if admitting `.classic m` moves any verdict, or any other message, on an earlier source.
        digest, count = sgs.pre_classic_digest()
        self.assertEqual(count, PRE_CLASSIC_SIZE)
        self.assertEqual(digest, pinned('PRE_CLASSIC_DIGEST'))
        observed = {n: sgs.observe(t) for n, t in sgs.sources() if sgs._pre_classic_source(n)}
        self.assertNotEqual(sgs.digest(sgs.ENTRY_POINTS, observed), sgs.PRE_CLASSIC_DIGEST)

    def test_the_classic_cut_bodies_are_decided_as_the_hybrids_other_cuts(self):
        # The classic cut in the work and data slots is decided exactly as the shipped truncated and leading-bit cuts
        # (`comparator/lifted-hybrid-ct`); on a comparator member it is refused wherever the hybrid is admitted.
        observed = sgs.observations()
        seen = 0
        for name, rows in observed.items():
            parts = name.split('|')
            if len(parts) != 3 or not parts[2].startswith(sgs._CLASSIC_BODIES):
                continue
            board, header, body = parts
            oracle = observed[f'{board}|{header}|comparator/lifted-hybrid-ct']
            with self.subTest(source=name):
                if body == 'comparator/classic-cut':
                    self.assertEqual(rows['validate'], oracle['validate'])
                    self.assertEqual(rows['check_comparator_selector'], oracle['check_comparator_selector'])
                    seen += oracle['validate'][0] == 'ok'
                elif oracle['validate'][0] == 'ok':
                    self.assertEqual(rows['validate'][0], 'ValueError')
                    self.assertIn('`submittedHybridApproxCT` is accepted only beside', rows['validate'][1])
        self.assertGreater(seen, 0)

    def test_the_synthesis_method_bodies_are_decided_by_name(self):
        # Fails if a synthesis assignment is refused where the plain design is admitted, or if a value that is not a
        # method or the exponent family's rotations gets past the gate. A step's method beside the hybrid is admitted.
        observed = sgs.observations()
        seen = set()
        for name, rows in observed.items():
            parts = name.split('|')
            if len(parts) != 3 or not parts[2].startswith(sgs._SYNTHESIS_BODIES):
                continue
            board, header, body = parts
            oracle_body = ('comparator/lifted-hybrid-route-design' if body.startswith('fullrun/synthesis-hybrid-')
                           else 'fullrun/design-beside-readout')
            if observed[f'{board}|{header}|{oracle_body}']['validate'][0] != 'ok':
                continue
            seen.add(body)
            want = {'fullrun/synthesis-not-a-method': 'a synthesis method other than', 'fullrun/synthesis-exponent-rotations':
                    'a per-family rotation backend'}.get(body)
            if want is None:
                self.assertEqual(rows['validate'][0], 'ok', name)
            else:
                self.assertEqual(rows['validate'][0], 'ValueError', name)
                self.assertIn(want, rows['validate'][1], name)
        self.assertEqual(len(seen), 6)

    def test_the_catalytic_step_bodies_are_decided_by_name(self):
        observed = sgs.observations()
        for name, rows in observed.items():
            parts = name.split('|')
            if len(parts) != 3 or not parts[2].startswith(sgs._CMA_BODIES):
                continue
            board, header, body = parts
            oracle = observed[f'{board}|{header}|fullrun/design-beside-readout']['validate'][0] == 'ok'
            if body == 'fullrun/design-catalytic-step':
                self.assertEqual(rows['validate'][0], 'ok' if oracle else 'ValueError', name)
            elif LANDED and body == 'fullrun/design-step-route':
                # freeing H3 (`kick_overlay.py`): `step4 := some .selectiveKick` is a phase-product step backend that is priced, beside
                # the semiclassical readout; the design is admitted wherever the plain design beside the readout is
                self.assertEqual(rows['validate'][0], 'ok' if oracle else 'ValueError', name)
            elif LANDED and body in ('fullrun/cma-hybrid-catalytic-step', 'fullrun/cma-catalytic-step-and-rotation'):
                # freeing A1 (a catalytic step beside the hybrid) and E1 (a step beside a synthesis method): both bodies are admitted
                # where the header allows; the comparator header carries its own hybrid line, so the first is admitted there too
                admitted = oracle or (body == 'fullrun/cma-hybrid-catalytic-step' and header == 'policy+comparator' and board == 'PolicySubmission')
                self.assertEqual(rows['validate'][0], 'ok' if admitted else 'ValueError', name)
            elif oracle:
                self.assertEqual(rows['validate'][0], 'ValueError', name)
                want = {'fullrun/design-step-route': 'names a phase-product step backend',
                        'fullrun/cma-hybrid-catalytic-step': 'beside `def submittedComparator',
                        'fullrun/cma-catalytic-step-and-rotation': 'together with a synthesis method'}[body]
                self.assertIn(want, rows['validate'][1], name)

    def test_the_pre_exponent_check_can_fail(self):
        observed = {n: sgs.observe(t) for n, t in sgs.sources() if sgs._pre_exponent_source(n)}
        next(iter(observed.values()))['check_full_run_selector'] = ('ok', 'perturbed')
        self.assertNotEqual(sgs.digest(sgs.PRE_EXPONENT_ENTRY_POINTS, observed), sgs.PRE_EXPONENT_DIGEST)

    def test_the_exponent_family_admits_the_exponent_family_alone_beside_the_coherent_readout(self):
        # The gate change itself: the exponent-only design without a readout declaration (the coherent readout) passes on
        # PolicySubmission under exactly the headers that admit a design beside the readout, for the reference and the
        # hybrid, and the intake's recogniser says True; beside the semiclassical readout, with another family, and on
        # PhaseTripleProduct it is refused by name, and the recogniser refuses with the gate's message.
        observed = sgs.observations()
        for name, rows in observed.items():
            parts = name.split('|')
            if len(parts) != 3 or not parts[2].startswith(sgs._EXPONENT_BODIES):
                continue
            board, header, body = parts
            oracle = observed[f'{board}|{header}|fullrun/design-beside-readout']['validate'][0] == 'ok'
            if body == 'comparator/hybrid-exponent-coherent':
                oracle = oracle or observed[f'{board}|{header}|comparator/all-defaults']['validate'][0] == 'ok'
            admitted = board == 'PolicySubmission' and oracle and body in (
                'fullrun/exponent-exponent-coherent', 'comparator/hybrid-exponent-coherent',
                'fullrun/exponent-exponent-and-data')                  # freeing G1: another family beside the exponent family
            with self.subTest(source=name):
                if admitted:
                    self.assertEqual(rows['validate'], ('ok', 'None'))
                    self.assertEqual(rows['check_full_run_selector'], ('ok', 'True'))
                    self.assertEqual(rows['coherent_design_declared'], ('ok', 'True'))
                elif body == 'fullrun/exponent-exponent-beside-readout':
                    self.assertEqual(rows['validate'][0], 'ValueError')
                    self.assertEqual(rows['coherent_design_declared'][0], 'Refused')
                else:
                    self.assertEqual(rows['validate'][0], 'ValueError')

    def test_the_pre_lift_check_can_fail(self):
        observed = {n: sgs._as_pre_hybrid_lift(sgs.observe(t)) for n, t in sgs.sources() if sgs._pre_hybrid_lift_source(n)}
        for rows in observed.values():
            rows['refuse_unpriced_comparator'] = ('ok', 'perturbed')
            break
        self.assertNotEqual(sgs.digest(sgs.PRE_HYBRID_LIFT_ENTRY_POINTS, observed), sgs.PRE_HYBRID_LIFT_DIGEST)

    def test_the_lift_accepts_the_hybrid_only_in_its_shipped_forms_on_the_phaseproduct_board(self):
        # The lift itself: the shipped hybrid forms pass the gate (and the intake reports True) on PhaseProduct under the
        # headers that admit them; on PhaseTripleProduct, and for the near-misses, they stay refused by name.
        for name, rows in sgs.observations().items():
            parts = name.split('|')
            if len(parts) != 3 or not parts[2].startswith(('comparator/lifted-', 'comparator/non-default')):
                continue
            board, header, body = parts
            # The header oracle is the corpus itself: the hybrid forms are admitted under exactly the headers that admit
            # the three comparator defaults (`comparator/all-defaults`), or, for the design body, a design beside the
            # readout (`fullrun/design-beside-readout`).
            # (the union of the two for the design body: it carries both the comparator import's and the design's reason).
            oracles = (('comparator/all-defaults', 'fullrun/design-beside-readout')
                       if body == 'comparator/lifted-hybrid-route-design' else ('comparator/all-defaults',))
            admitted = (board == 'PolicySubmission' and body not in ('comparator/lifted-hybrid-ct-multiline',
                                                                     'comparator/lifted-hybrid-ct-name')
                        and any(sgs.observe(next(t for n, t in sgs.sources() if n == f'{board}|{header}|{o}'))['validate'][0]
                                == 'ok' for o in oracles))
            with self.subTest(source=name):
                if admitted:
                    self.assertEqual(rows['validate'], ('ok', 'None'))
                    self.assertEqual(rows['check_comparator_selector'], ('ok', 'True'))
                    self.assertEqual(rows['comparator_declared'], ('ok', 'True'))
                else:
                    self.assertEqual(rows['validate'][0], 'ValueError')

    def test_the_comparator_gate_and_its_intake_refusal_agree(self):
        # Same sources refused by `check_comparator_selector` and by `comparator_declared`, same message text, same answer.
        for name, rows in sgs.observations().items():
            gate, intake = rows['check_comparator_selector'], rows['comparator_declared']
            with self.subTest(source=name):
                if gate[0] == 'ok':
                    self.assertEqual(intake, gate)
                else:
                    self.assertEqual(intake, ('Refused', f'format: {gate[1]}'))

    def test_no_row_is_a_byte_copy_of_another_beyond_the_known_delegation(self):
        # The harness's self-check, and the whole point of the harness: a row wired up wrongly becomes a duplicate of
        # its neighbour and inflates the claimed coverage silently. Fails the moment a NEW duplicate appears.
        self.assertEqual(sgs.duplicate_columns(), sgs.KNOWN_DUPLICATE_COLUMNS)

    def test_the_duplicate_check_would_catch_an_injected_copy(self):
        # Proves the check above can fire at all, rather than passing because the comparison is degenerate.
        observed = sgs.observations()
        for rows in observed.values():
            rows['validate_qfr'] = rows['validate']            # re-create the described defect exactly
        self.assertIn(('validate', 'validate_qfr'), sgs.duplicate_columns(observed))

    def test_the_claimed_behaviour_count_matches_the_rows_minus_the_duplicates(self):
        # The honest coverage number, asserted rather than asserted-about in prose.
        self.assertEqual(len(sgs.ENTRY_POINTS) - len(sgs.duplicate_columns()), 11)


class QualifyFullRun(unittest.TestCase):
    """What the `qualify_full_run` branch decides over the whole corpus."""

    @classmethod
    def setUpClass(cls):
        cls.report = sgs.audit_qualify_full_run()

    def test_qualification_never_refuses_what_the_ordinary_path_accepts(self):
        # The non-negotiable: widening observation must not add a refusal. `validate` only relaxes on this flag.
        self.assertEqual(self.report['refuses_more'], [],
                         'qualify_full_run=True must be monotone: it may accept more, never refuse more')

    def test_the_monotonicity_check_would_catch_a_non_monotone_branch(self):
        # `refuses_more == []` is satisfied by an empty list, so prove the audit can populate it at all.
        # Without this, the assertion above cannot distinguish a sound branch from a blind one.
        injected = {'synthetic': {'validate': ('ok', 'None'), 'validate_qfr': ('ValueError', 'refused')}}
        report = sgs.audit_qualify_full_run(injected)
        self.assertEqual(len(report['refuses_more']), 1)
        self.assertEqual(report['refuses_more'][0]['source'], 'synthetic')
        self.assertEqual(report['accepts_more'], [])

    def test_qualification_accepts_only_full_run_selectors_and_the_full_run_import(self):
        # Every relaxation must be one of the gate's two documented ones, not an accident.
        for case in self.report['accepts_more']:
            self.assertRegex(case['plain_refusal'],
                             f"submittedFullRunDesign is not accepted|imports {ps.FULL_RUN_IMPORT}|"
                             f"line 1 imports {ps.FULL_RUN_IMPORT}",
                             f"{case['source']} is accepted under qualification for an unrelated reason")

    def test_a_banned_token_is_refused_on_both_paths(self):
        # Qualification relaxes the full-run rules and nothing else.
        banned = [n for n, _ in sgs.sources() if n.endswith('plain/banned')]
        observed = sgs.observations()
        self.assertEqual(len(banned), 20)
        for name in banned:
            self.assertEqual(observed[name]['validate'][0], 'ValueError')
            self.assertEqual(observed[name]['validate_qfr'][0], 'ValueError')

    def test_the_audit_partitions_the_whole_corpus(self):
        self.assertEqual(sum(len(v) for v in self.report.values()), CORPUS_SIZE)
        # Three full-run bodies were added (an admitted design beside the readout, the same design alone, and a
        # topology beside the readout): 261/84/394 over 739 sources became 286/104/403 over 793. The comparator
        # header and bodies made it 305/140/736 over 1181: the new header is a header fault for every non-comparator
        # body (its import needs the comparator default), so it pre-empts the full-run cause like `unapproved` does.
        # The the cut and route rules bodies made it 330/150/1061 over 1541: the kick-parameter design body is a full-run body like the
        # others (accepted under qualification where the header allows it), and the route forms are refused or accepted
        # alike on both paths.
        # the comparator change made it 336/160/1125 over 1621: the accepted hybrid forms join `accepts_more` under the full-run import
        # like the other accepted bodies (+6), and the hybrid's design body on PhaseTripleProduct is refused on both
        # paths with the cause pre-empted the other way round (+10, see the next test).
        # the exponent family beside the coherent readout made it 361/195/1145 over 1701: its refused design bodies are accepted under qualification where the header
        # allows (+25), its hybrid body on PhaseTripleProduct is pre-empted the other way round as the comparator change's is (+10), and
        # the rest of its refusals change cause under the malformed headers like every full-run body (+25).
        # The four catalytic phase-product step bodies made it 392/234/1155 over 1781: like the other full-run bodies,
        # accepted under qualification where the header allows (+31) or refused with the cause changed under the
        # malformed headers (+39), and alike on both paths elsewhere (+10).
        # The six synthesis-method bodies made it 428/288/1185 over 1901: accepted under qualification where the header
        # allows (+36), refused with the cause changed under the malformed headers or, for the two hybrid bodies on
        # PhaseTripleProduct, pre-empted the other way round as the hybrid's design body is (+54), and alike on both paths elsewhere (+30).
        # Admitting a step's method beside the hybrid made it 422/284/1195: that body is now accepted on both paths where
        # the hybrid is (-6 accepts_more, -4 cause_changed, +10 identical).
        # The two classic-cut bodies made it 425/284/1232 over 1941: the admitted cut is decided as the hybrid's shipped
        # cut body is (+3 accepts_more, +17 identical), the refused member cut alike on both paths (+20 identical).
        # Freeing G1/G2: the coherent run's design bodies are accepted on both paths where the header allows (-10 accepts_more,
        # -10 cause_changed, +20 identical).
        # freeing:integration -- with every freed row landed: 404/265/1272 (the freed bodies are accepted on both paths where the header allows;
        # H3, the selective kick, moves the step-route design body there: -5 accepts_more, -5 cause_changed, +10 identical)
        self.assertEqual(len(self.report['accepts_more']), 404 if LANDED else 415)
        self.assertEqual(len(self.report['cause_changed']), 265 if LANDED else 274)
        self.assertEqual(len(self.report['identical']), 1272 if LANDED else 1252)

    def test_the_cause_differs_only_where_a_header_refusal_pre_empts_the_selector_refusal(self):
        # Both paths REFUSE; only the stated cause differs. It is participant-facing text, so it is pinned rather
        # than left to drift. The mechanism is ordering: the plain path runs `check_full_run_selector` BEFORE
        # the header/import loop, so it blames the selector; under qualification that check is skipped and the
        # same source is blamed on the structural problem it also has. Every such source is refused either way.
        # the comparator change adds one more mechanism, also ordering: the hybrid's design body on the PhaseTripleProduct board, where the
        # plain path blames the `comparator` family (full-run gate first) and qualification blames the comparator itself.
        # The hybrid's catalytic-step body (refused by name beside the hybrid) is pre-empted the same way, and so are the
        # two synthesis-method bodies beside the hybrid.
        lifted = [c for c in self.report['cause_changed'] if c['source'].endswith(('|comparator/lifted-hybrid-route-design',
                                                                                 '|comparator/hybrid-exponent-coherent'))
               or c['source'].startswith('PTPPolicySubmission|')
               and c['source'].endswith(('|fullrun/cma-hybrid-catalytic-step', '|fullrun/synthesis-hybrid-global',
                                         '|fullrun/synthesis-hybrid-step'))]
        self.assertEqual(len(lifted), 50)
        for case in lifted:
            self.assertTrue(case['source'].startswith('PTPPolicySubmission|'), case['source'])
            self.assertIn(ps.FULL_RUN_REFUSAL, case['plain'])
            self.assertTrue(case['qualified'].startswith(ps.COMPARATOR_REFUSAL), case['qualified'])
        rest = [c for c in self.report['cause_changed'] if c not in lifted]
        headers = {case['source'].split('|')[1] for case in rest}
        self.assertEqual(headers, {'misplaced', 'unapproved', 'empty-import', 'no-header', 'policy+comparator'},
                         'only headers that are independently malformed may change the cause')
        for case in rest:
            self.assertIn(ps.FULL_RUN_REFUSAL, case['plain'])
            self.assertTrue(
                case['qualified'].startswith(ps.IMPORT_REFUSAL)
                or case['qualified'].startswith('Policy.lean has an unsupported import/header'),
                f"{case['source']} changed cause for something other than a header/import fault: {case['qualified']}")
            self.assertIn('fullrun/', case['source'], 'only full-run bodies can have their cause pre-empted')


if __name__ == '__main__':
    unittest.main()
