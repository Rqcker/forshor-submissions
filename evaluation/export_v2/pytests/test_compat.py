import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'evaluation'))
from scripts.ci import policy_source
from export_v2 import coherent_synthesis as cs, engine, pp_provider, pricing, shave_provider

RS = 'ross_selinger'
MIX = dict(step4=RS, step2='fallback', work='direct', **{'global': 'mixed_fallback'})
SOURCE = '''namespace PolicySubmission
def submittedOverflow : Shor.OverflowMode := .shave
def submittedDesign : Shor.SubmissionDesign := { readout := .semiclassical }
def submittedFullRunDesign : Shor.FullRunDesign := { synthesis := some .mixedFallback, workRotations := some .direct, step2 := some .fallback, step4 := some .rossSelinger }
end PolicySubmission
'''


class Compatibility(unittest.TestCase):
    def test_source(self):
        policy_source.validate(SOURCE)
        policy_source.validate(SOURCE.replace('semiclassical', 'coherent'))
        for old, new in [('step4', 'step2'), ('step4', 'step3'),
                         ('step4', 'dataRotations := some .rossSelinger, step4'), ('step4', 'step4 := some .rossSelinger, step4'),
                         ('step4', 'synthesis := some .direct, step4')]:
            with self.subTest(new=new), self.assertRaises(ValueError):
                policy_source.validate(SOURCE.replace(old, new))

    def test_scopes(self):
        for key in ('step1', 'step2', 'step4', 'step5'):
            shave_provider.check_request(measured=True, fallback=dict(MIX, **{key: RS}))
            shave_provider.check_request(measured=True, hybrid=True, fallback=dict(MIX, **{key: RS}))
        shave_provider.check_request(measured=False, fallback=MIX)
        shave_provider.check_request(measured=False, hybrid=True, fallback=MIX)
        for opts in [dict(hybrid=True, fallback=dict(MIX, scratch='fallback')),
                     dict(fallback={'step4': RS}),
                     dict(fallback=dict(MIX, data=RS)), dict(fallback=dict(MIX, step3=RS))]:
            with self.assertRaisesRegex(ValueError, 'R:shave-synthesis'):
                shave_provider.check_request(**dict(dict(measured=True, fallback=MIX), **opts))

    def test_price(self):
        path = ROOT / Path('evaluation/export_v2/pytests/data/shave/af_pp_2048.policy.json')
        pp = pp_provider.of(engine.load().tables.Policy.from_json(json.loads(path.read_bytes())), 'shave')
        for methods in [MIX, {k:v for k,v in MIX.items() if k != 'step4'}]:
            view = pricing.price_views(pp, 'Submission shave', '1e-2', ['full'], measured=True, fallback=methods)['full']
            sites = view['full']['synthesis']['sites']
            self.assertEqual('step4' in sites, 'step4' in methods)
            if 'step4' in methods:
                self.assertEqual(sites['step4']['method'], RS)
                self.assertGreater(sites['step4']['rotations'], 0)
        # Hybrid Step 4 synthesis methods price the hybrid's own P4 sites (site4Low/site4High).
        for measured in (False, True):
            hview = pricing.price_views(pp, 'Submission shave hybrid', '1e-2', ['full'],
                                        hybrid=True, measured=measured,
                                        fallback={'step2': 'fallback', 'step4': 'direct', 'work': 'mixed_fallback'})['full']
            hsites = hview['full']['synthesis']['sites']
            self.assertEqual(hsites['step4']['method'], 'direct')
            self.assertGreater(hsites['step4']['rotations'], 0)


def test_af_coherent_peak_follows_rotating_windows():
    windows = [('step3', 12, False), ('qftWork', 11, True)]
    assert cs._af_channel_extra(windows, {'global': 'fallback'}) == 0
    windows.append(('exponentQft', 12, True))
    assert cs._af_channel_extra(windows, {'exponent': 'mixed_fallback'}) == 1
    assert cs._af_channel_extra(windows, {'global': 'fallback', 'exponent': 'direct'}) == 0


def test_af_coherent_j5_peak_matches_native_windows():
    path = Path(__file__).parent / 'data/shave/af_pp_2048.policy.json'
    pp = pp_provider.of(engine.load().tables.Policy.from_json(json.loads(path.read_bytes())), 'shave')
    coherent = pp.coherent(0.01)
    view = pricing.price_views(pp, 'Submission shave', '1e-2', ['full'], measured=False)['full']['full']
    assert pp.mf_qubits('coherent') == coherent['qubits_peak'] == 12893
    for methods in ({'global': 'direct'}, {'global': 'fallback'}, {'global': 'mixed_fallback'}, MIX):
        block, detail = cs.priced_of(pp, coherent, view, methods)
        assert block['qubits'] == 12893
        assert detail['qubitsExtraUnproved'] == 0
        assert sum(term['qubits'] for term in block['terms']) == 0
