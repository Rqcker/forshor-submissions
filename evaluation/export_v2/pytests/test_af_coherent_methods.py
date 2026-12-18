import json
from pathlib import Path

import pytest

from export_v2 import coherent_synthesis, engine, mapping, pp_provider, pricing


@pytest.fixture(scope='module')
def pp():
    path = Path(__file__).parent / 'data/shave/af_pp_2048.policy.json'
    return pp_provider.of(engine.load().tables.Policy.from_json(json.loads(path.read_text())), 'shave')


methods = ['direct', 'fallback', 'mixed_fallback']


@pytest.mark.parametrize('hybrid,selection', [
    (h, m) for h in (None, True) for m in methods + ['ross_selinger']
] + [(None, {'global': m}) for m in methods] + [
    (None, dict(step2='fallback', step4='direct', work='mixed_fallback')),
    (None, {'global': 'mixed_fallback', 'work': 'direct', 'step2': 'fallback', 'step4': 'ross_selinger'}),
    (True, {'global': 'fallback', 'exponent': 'direct'}),
    (True, {'work': 'fallback'}),
])
def test_coherent(pp, hybrid, selection):
    rotations = selection
    if isinstance(selection, str):
        design = {'qft': {'exponent': {'rotation_backend': selection}}}
        _, rotations = coherent_synthesis.split_rotations({'design': design}, hybrid=bool(hybrid))
    view = pricing.price_views(pp, 'AF', '1e-2', ['full'], hybrid=hybrid, fallback=rotations)['full']
    panel = pp.panel(view, board='full', epoch='e', row_id='r'*40, delta='1e-2', verification={})
    row = mapping.row_of(panel, origin='local', name='AF', created_at='', pull_request_url=None,
                         submission_id=None, detail='')
    run = panel['fullRun']
    q = 8495 + int(selection in methods[1:]) if hybrid else 12893
    assert row['qubits'] == view['shave']['qubits'] == q
    if selection == 'ross_selinger':
        assert 'expected' not in run
        return
    block = run['expected']
    raw = mapping.ranked_price_of(view['full'])
    assert (raw['T'], raw['qubits']) == (block['T'], q)
    assert view['full']['qubits_layout'] == pp.coherent(.01)['qubits_layout']
    assert row['T'] == block['T'] and row['tKind'] == 'expected'
    assert view['shave']['synthesisMethods'] == rotations
    assert run['synthesis']['qubitsExtraUnproved'] == q - block['baseQubits']
    if 'exponent' in rotations:
        native = next(p for p in pp.coherent(.01)['parts'] if p['site'] == 'qft' and p['xw'] == 4095)
        assert run['synthesis']['sites']['exponent']['rotations'] == native['rotations'] > 0
    if 'global' in rotations:
        assert sum(v['rotations'] for v in run['synthesis']['sites'].values()) == view['shave']['rotations']


@pytest.mark.parametrize('rotations,peak', [
    ({'work': 'fallback'}, 8495),
    ({'step2': 'mixed_fallback'}, 8495),
    ({'global': 'fallback', 'exponent': 'direct'}, 8495),
    ({'global': 'fallback'}, 8496),
    ({'work': 'fallback', 'exponent': 'mixed_fallback'}, 8496),
])
def test_hrs_scoped_peak(pp, rotations, peak):
    hybrid = pp.hybrid(.01, 'coherent')
    assert [name for name, width, rotating in hybrid['windows']
            if rotating and hybrid['timeline']['base'] + width == 8495] == ['exponentQft']
    expected, synthesis = coherent_synthesis.priced_of(pp, pp.coherent(.01), {'hybrid': hybrid}, rotations)
    assert expected['qubits'] == peak
    assert synthesis['qubitsExtraUnproved'] == peak - 8495
    if rotations.get('exponent') == 'mixed_fallback':
        assert [term['scope'] for term in expected['terms'] if term['qubits']] == ['qft:exponent']
    view = pricing.price_views(pp, 'AF', '1e-2', ['full'], hybrid=True, fallback=rotations)['full']
    panel = pp.panel(view, board='full', epoch='e', row_id='r' * 40, delta='1e-2', verification={})
    run = panel['fullRun']
    assert run['expected'] == expected and run['synthesis'] == synthesis
    assert mapping.ranked_price_of(run)['qubits'] == view['shave']['qubits'] == peak
    assert view['shave']['qubitsStrict'] == peak + 1
    assert view['shave']['qubitsStatus'] == 'derived'


def test_scoped_channel_label_and_live_peak_are_checked_separately(pp, monkeypatch):
    # Model the existing AFRecords.labelJson format, which reports one
    # channel ancilla on the hybrid even for a work-only override.
    label = {
        'theorem': 'Shor.IR.HRSHybrid.ShaveCert.afHybrid_coherent_peak2048',
        'lean_qubits': 8495, 'qubits': 8496, 'synthesis': 'ross-selinger',
        'synthesis_scoped': True, 'synthesis_ancilla': {'measured': True, 'qubits': 1},
    }
    monkeypatch.setattr(pp, 'ir_agreement', {'qubitLabel': label})

    def price():
        return pricing.price_views(pp, 'AF', '1e-2', ['full'], hybrid=True, fallback={'work': 'fallback'})['full']

    assert price()['shave']['qubits'] == 8495
    # Internally consistent but incorrect allowance must still be refused.
    label.update(qubits=8495, synthesis_ancilla={'measured': True, 'qubits': 0})
    with pytest.raises(ValueError, match='R:shave-full-circuit'):
        price()
