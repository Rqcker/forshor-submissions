"""Exercise the built starter's offline band-policy commands with the pack's Python."""
import argparse
import json
from pathlib import Path
import subprocess
import sys
import tempfile


def check_measured(pack, starter, temp):
    # Import the trusted checkout here. The CLI subprocess sees only the built pack.
    repo = Path(__file__).resolve().parents[2]
    sys.path[:0] = [str(repo / 'evaluation'), str(repo)]
    from export_v2 import engine, pricing, shave_provider
    from scripts.ci import policy_source

    source = 'templates/pp_policy.json'
    ptp = 'templates/ptp_policy.json'
    flags = ('--ancilla-free', '--semiclassical')
    entry = 'ab01' * 10
    entry_args = ('--phase-product-entry', entry)
    text = starter('template', source, *flags, *entry_args)
    policy_source.validate(text)
    assert policy_source.declared_overflow(text) == 'shave'
    assert policy_source.declared_readout(text) == 'semiclassical'
    assert policy_source.declared_pp_entry(text) == entry
    assert policy_source.declared_order_finding_design(text) and 'def slicedAdd' not in text
    assert text.rstrip().endswith('end PolicySubmission')

    output = temp / 'measured.json'
    assert 'semiclassical readout' in starter('price', source, *flags, '--json', output)
    result = json.loads(output.read_bytes())
    assert result['readout'] == 'semiclassical' and result['overflow'] == 'shave'
    pp, full = result['rows']
    plain_pp, coherent = json.loads((temp / 'pp.json').read_bytes())['rows']
    assert pp == plain_pp and full['board'] == 'full' and not full['upperBound']
    assert full['qubits'] == 8799 < coherent['qubits'] and full['T'] != coherent['T']
    assert full['score'] == full['T'] * full['qubits']

    tables = engine.load().tables
    policy, = tables.policy_docs(json.loads((pack / source).read_bytes()))
    provider = shave_provider.ShavedProvider(tables.Policy.from_json(policy))
    views = pricing.price_views(provider, 'Submission', '1e-2', ['pp', 'full'], measured=True)
    assert result['canonicalDigest'] == provider.canonical_digest
    for board, row in [('pp', pp), ('full', full)]:
        view = views[board]
        priced = view['full']['readout'] if board == 'full' else view
        assert row['T'] == priced['T'] and row['qubits'] == priced['qubits']
        assert row['tStrict'] == view['shave']['tStrict']
        assert row['qubitsStrict'] == view['shave']['qubitsStrict']

    for command, extra in [('price', ()), ('template', entry_args)]:
        assert 'requires --ancilla-free' in starter(command, source, '--semiclassical', *extra, success=False)
        assert 'PhaseProduct policy' in starter(command, ptp, *flags, *extra, success=False)
    assert '--no-full' in starter('price', source, *flags, '--no-full', success=False)
    for option in [('--delta', '0.001'), ('--n', '1024')]:
        assert 'requires n = 2048' in starter('price', source, *flags, *option, success=False)
    for options in [(), ('--ancilla-free',)]:
        assert 'requires --semiclassical' in starter('template', source, *options, *entry_args, success=False)
    for bad in [(), ('--phase-product-entry', 'A' * 40), ('--phase-product-entry', entry[:-1]),
                ('--phase-product-entry', entry + '\n')]:
        assert '40 lowercase hex' in starter('template', source, *flags, *bad, success=False)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('pack', type=Path)
    parser.add_argument('--python', default=sys.executable)
    args = parser.parse_args()
    if args.python != sys.executable:
        # The reference pricer needs the same Python dependencies as the pack.
        subprocess.run([args.python, '-I', '-B', __file__, args.pack], check=True)
        return

    def starter(*command, success=True):
        result = subprocess.run([args.python, '-I', '-B', 'starter.py', *command], cwd=args.pack,
                                text=True, capture_output=True, timeout=180)
        if success != (result.returncode == 0) or 'Traceback' in result.stderr or (not success and result.stdout):
            raise RuntimeError(f'{command}: {result.stderr}')
        return result.stdout if success else result.stderr

    with tempfile.TemporaryDirectory() as temp:
        for mode, namespace, widths in [('pp', 'PolicySubmission', [4096, 12893]),
                                         ('ptp', 'PTPPolicySubmission', [6144])]:
            source = f'templates/{mode}_policy.json'
            lean = starter('template', source, '--ancilla-free')
            assert lean.count('import ForShor.ShorVerification.Framework.OverflowMode') == 1
            assert lean.count('def submittedOverflow : Shor.OverflowMode := .shave') == 1
            assert lean.rstrip().endswith('end ' + namespace) and 'def slicedAdd' not in lean
            assert 'submittedOverflow' not in starter('template', source)
            output = Path(temp) / (mode + '.json')
            starter('price', source, '--ancilla-free', '--json', output)
            rows = json.loads(output.read_bytes())['rows']
            assert [r['qubits'] for r in rows] == widths
            assert all(r['qubitsStrict'] == r['qubits'] + 1 and r['upperBound'] == (mode == 'ptp') for r in rows)
            assert all(r['score'] == r['qubits'] * r['T'] > 0 and r['tStrict'] >= r['T'] for r in rows)
        for option in [('--delta', '0.001'), ('--n', '1024')]:
            assert 'requires n = 2048' in starter('price', source, '--ancilla-free', *option, success=False)
        check_measured(args.pack, starter, Path(temp))
    print('Ancilla-free price, template, default and refusal checks passed.')


if __name__ == '__main__':
    main()
