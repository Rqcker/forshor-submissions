"""Exercise the built starter's offline band-policy commands with the pack's Python."""
import argparse
import json
from pathlib import Path
import subprocess
import sys
import tempfile


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('pack', type=Path)
    parser.add_argument('--python', default=sys.executable)
    args = parser.parse_args()

    def starter(*command, success=True):
        result = subprocess.run([args.python, '-I', '-B', 'starter.py', *command], cwd=args.pack,
                                text=True, capture_output=True, timeout=180)
        if success != (result.returncode == 0) or 'Traceback' in result.stderr:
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
    print('Ancilla-free price, template, default and refusal checks passed.')


if __name__ == '__main__':
    main()
