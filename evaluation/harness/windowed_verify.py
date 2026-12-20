"""Replay the reviewed, unranked order-finding case from a trusted checkout.

The runner supplies the source repository and previously checked Lean transcripts.
Only the small schedule is participant data. No Lean code is executed by this replay.
"""
from __future__ import annotations

import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'evaluation'))
from export_v2.canon import canonical_json, sha256_hex
from export_v2.windowed import application_request, participant_preflight
from export_v2.windowed import FORSHOR, TREE, lookup_rows, EXPONENT_BITS, REFERENCE, preflight, read_source, schedule
from harness.windowed_cost import phase_t, phase_workspace, window_charges


THEOREMS = {
    'erase': 'M1.eraseLaw_via_split', 'mass': 'M1.physical_law', 'logical': 'M1.physical_logical',
    'tape': 'M1.tape_consumer', 'charges': 'M1.roots', 'order': 'LayoutNV.selected31_physical_order_recovery',
}
PROOFS = {
    'erase': 'b5cdda0d86ae096fbb04ef1a1635a45d67fc7b24f2c0de65c2e29fe29607f8f4',
    'mass': '4ad6b321eb32b502f96f5846e8d5e5e9be2af7762234b35888b11f2d26e10581',
    'logical': '90419b1a5a55827f827a1dc0a8dca1c7c2d173d61b50acebe17e806353d098f0',
    'tape': '2e82b30b98dabfca6f87236aa76c44dd995f305bc55fb8147abaaff6172f609e',
    'charges': 'cfb409f604ef19960cde9d8d5eeb9c82d6295807bc126321e4a1d8c02ec42ceb',
    'order': '2ff0afa7dfe40c7861abd430a66dcde5e5192fb29e5a0b848dcadda80bc807e2',
}


def census(lines, whole):
    """Canonical native JSONL, including wire order and final newlines."""
    arity = {'and': 3, 'undo': 3, 'cx': 2, 'x': 1, 'z': 1, 's': 1,
             't': 1, 'tdg': 1, 'h': 1, 'measure': 1}
    digest = hashlib.sha256()
    counts = Counter()
    for line in lines:
        if type(line) is not bytes or len(line) > 256:
            raise ValueError('invalid native record')
        gate = json.loads(line)
        if type(gate) is not list or len(gate) != 2:
            raise ValueError('invalid native operation')
        op, wires = gate
        if (type(op) is not str or type(wires) is not list or len(wires) != arity.get(op)
                or any(type(q) is not int or q < 0 for q in wires)
                or len(set(wires)) != len(wires)
                or line != json.dumps(gate, separators=(',', ':')).encode() + b'\n'):
            raise ValueError('invalid native operation or encoding')
        counts[op] += 1
        digest.update(line)
        whole.update(line)
    return {'sha256': digest.hexdigest(), 'counts': dict(counts), 'ops': sum(counts.values()),
            'T': 4 * counts['and'] + counts['t'] + counts['tdg'],
            'measurements': counts['undo'] + counts['measure']}


def _ledger(request, widths, segments):
    # All intervening gates are paid once, including initialization and
    # readout. Empty gaps are explicit. Never add source-model phase costs.
    stream = iter(segments)
    whole = hashlib.sha256()
    rows = []
    totals = {'PP': Counter(), 'PTP': Counter(), 'other': Counter()}

    def consume(key, owner):
        actual, lines = next(stream)
        if actual != key:
            raise ValueError('wrong application or gap')
        row = census(lines, whole)
        if owner != 'other' and not row['ops']:
            raise ValueError('empty application')
        rows.append({'id': key, 'owner': owner, **row})
        totals[owner].update({k: row[k] for k in ('ops', 'T', 'measurements')})

    for site in request['requiredApplications']['ordered']:
        consume('before:' + site['id'], 'other')
        consume(site['id'], site['owner'])
    consume('tail', 'other')
    end = object()
    if next(stream, end) is not end:
        raise ValueError('extra segment')
    total = Counter()
    for subtotal in totals.values():
        total.update(subtotal)
    identity = {'schema': 'forshor.native-run/v1', 'manifestDigest': request['manifestDigest'],
                'widths': widths, 'segments': rows, 'tapeSha256': whole.hexdigest()}
    return {**identity, 'runDigest': sha256_hex(identity), 'byOwner': totals, 'total': total}


def _committed_subject(head):
    def git(*args):
        return subprocess.check_output(['git', '--no-replace-objects', *args], cwd=ROOT)

    if not re.fullmatch('[0-9a-f]{40}', head) or git('cat-file', '-t', head) != b'commit\n':
        raise ValueError('missing submission commit')
    base = git('rev-parse', 'HEAD').decode().strip()

    def blob(name):
        path = 'TableGeneration/Submission/' + name
        entry = git('ls-tree', head, '--', path)
        if not entry and name == 'summary.tex':
            return None
        if not entry.startswith((b'100644 blob ', b'100755 blob ')):
            raise ValueError('missing or irregular submission file')
        oid = entry.split()[2].decode()
        if int(git('cat-file', '-s', oid)) > 1000000:
            raise ValueError('oversize submission file')
        return git('cat-file', 'blob', oid)

    # Only submission blobs come from head. Require the operator's trusted
    # checkout to match its committed verifier before binding the manifest.
    module = 'scripts/ci/verification_identity.py'
    if (ROOT / module).read_bytes() != git('show', f'{base}:{module}'):
        raise ValueError('uncommitted verification identity')
    sys.path.insert(0, str(ROOT))
    try:
        from scripts.ci.verification_identity import INPUTS, identity
    finally:
        sys.path.pop(0)
    if git('status', '--porcelain', '--untracked-files=all', '--', module, *INPUTS):
        raise ValueError('dirty verifier inputs')
    fingerprint = identity(ROOT, head)['fingerprint']
    if git('rev-parse', 'HEAD').decode().strip() != base:
        raise ValueError('verifier checkout changed')
    return blob('Policy.lean'), blob('summary.tex'), base, fingerprint


def _segments(rows, tape):
    def records(count):
        for _ in range(count):
            yield tape.readline(257)

    for row in rows:
        count = row['ops']
        if type(count) is not int or count < 0:
            raise ValueError('invalid segment length')
        yield row['id'], records(count)
    if tape.read(1):
        raise ValueError('extra tape data')


def trusted_accounting(head, ledger_path, tape_path, *, trusted_sha256=None):
    """Offline comparison only. Operator supplies an independently retained SHA256
    of canonical full ledger bytes. No provider, lease or recovery attestation.
    """
    result = {'score': None, 'ranked': False, 'publishable': False, 'recoveryVerified': False,
              'emittedPrice': None, 'status': 'incomplete'}
    try:
        if type(trusted_sha256) is not str or not re.fullmatch('[0-9a-f]{64}', trusted_sha256):
            return result
        with Path(ledger_path).open('rb') as source:
            expected = source.read(4_000_001)
        if len(expected) > 4_000_000 or hashlib.sha256(expected).hexdigest() != trusted_sha256:
            return result
        raw, summary, base, fingerprint = _committed_subject(head)
        participant_preflight(raw)
        summary_hash = None if summary is None else hashlib.sha256(summary).hexdigest()
        request = application_request(raw, summary_hash, base, head, fingerprint)
        with Path(tape_path).open('rb') as tape:
            segments = _segments(json.loads(expected)['segments'], tape)
            ledger = _ledger(request, schedule(raw), segments)
        if min(ledger['total'].values()) <= 0 or canonical_json(ledger).encode() != expected:
            return result
    except (ValueError, TypeError, KeyError, StopIteration, OSError, RecursionError, subprocess.CalledProcessError):
        return result
    return {**result, 'emittedPrice': ledger, 'status': 'accounted-only'}


class ProposalRefused(ValueError):
    """Only an input-format or schedule mismatch is a verdict on a proposal."""


def trusted_sources(forshor: Path):
    def git(*args):
        return subprocess.check_output(['git', '--no-replace-objects', '-C', forshor, *args], timeout=30, encoding='utf-8')

    if git('rev-parse', 'HEAD').strip() != FORSHOR or git('rev-parse', 'HEAD^{tree}').strip() != TREE:
        raise ValueError('trusted ForShor checkout is not at the reviewed pin')
    return [git('show', f'{FORSHOR}:ForShor/Extensions/VE2/{module}.lean')
            for module in ('LayoutProviderData', 'IFWordData', 'LoweredRunT', 'LoweredFixture', 'TreePeakData', 'TCountData')]


def source_model(rotations: str, fixture: str, workspace: str, costs: str):
    words = re.findall(r'⟨"([a-z]+)",', rotations)
    modulus = re.search(r'def ifN : ℕ :=\s+(0x[0-9a-f]+)', fixture)
    if not modulus or len(words) != 32 or any(set(w) - set('hxstz') for w in words):
        raise ValueError('unrecognized synthesis pool or modulus')
    ticks = {k: word.count('t') for k, word in enumerate(words, 2)}
    return int(modulus[1], 16), phase_t(costs), phase_workspace(workspace), ticks


def charges_for(widths, model):
    modulus, phases, workspace, ticks = model
    peak, per_width = window_charges(widths, modulus, phases, workspace, ticks)
    readout = sum((EXPONENT_BITS - distance) * ticks[distance + 1] for distance in range(1, 26))
    body = sum(per_width[w] for w in widths)
    prep = sum(ticks.values())
    return {'qubits': peak, 'T': body + readout + 2 * prep, 'bodyT': body,
            'readoutT': readout, 'preparationTEach': prep}, per_width


def schedule_plan(widths, model):
    """Compact input to the joint lookup. Do not build a 2**width table or reuse reference IDs."""
    if sum(widths) != EXPONENT_BITS:
        raise ProposalRefused('R:window-total: expected exactly 4096 bits')
    charges, per_width = charges_for(widths, model)
    rows = lookup_rows(widths, model[0])
    for row in rows:
        row['bodyT'] = per_width[row['width']]
    return {'schema': 'forshor.windowed-plan/v1', 'forshor': FORSHOR, 'tree': TREE, 'base': 51,
            'addressPool': 27, 'lookupLowBits': 7, 'feedbackCutoff': 26, 'rows': rows,
            'scheduleDigest': preflight(widths)['scheduleDigest'], 'sourceModel': charges}


def preview(raw: bytes, forshor: Path) -> dict:
    widths = schedule(raw)
    if any(not 9 <= w <= 27 for w in widths):
        raise ProposalRefused('R:window-hardware: fixed lookup and address pool require widths 9 through 27')
    providers, rotations, body, fixture, workspace, costs = trusted_sources(forshor)
    model = source_model(rotations, fixture, workspace, costs)
    plan = schedule_plan(widths, model)
    if widths == REFERENCE:
        fixed = recount(widths, providers, rotations, body, fixture, workspace, costs)
        if any(fixed[k] != v for k, v in plan['sourceModel'].items()):
            raise ValueError('reference and schedule accounting disagree')
    return {**preflight(widths), 'plan': plan, 'planDigest': sha256_hex(plan),
            'sourceSha256': hashlib.sha256(raw).hexdigest(), 'recoveryVerified': False,
            'scope': 'unranked source-model estimate; no physical proof or recovery claim'}


def lean_witness(raw: bytes, forshor: Path) -> str:
    """Emit trusted proof text from bounded numbers, never splice in the user's declaration."""
    result = preview(raw, forshor)
    widths = ', '.join(str(row['width']) for row in result['plan']['rows'])
    total = result['plan']['sourceModel']['T']
    peak = result['plan']['sourceModel']['qubits']
    namespace = 'WindowCost_' + result['scheduleDigest']
    return f'''import ForShor.Extensions.VE2.ParticipantRun

open Shor.VE2.Native
namespace {namespace}

def widths : List ℕ := [{widths}]

set_option maxRecDepth 100000 in
theorem fits : FitsWindows widths := by
  unfold FitsWindows
  decide +kernel

set_option maxRecDepth 100000 in
theorem charge : scheduleT widths = {total} := by decide +kernel

theorem lowered (R : RunLayout) (hw : R.FixedHardware) :
    let selected := Participant.select R widths
    selected.sched = widths ∧ selected.T = Participant.table widths ∧ selected.Slots ∧
      selected.run.tcount = {total} ∧ selected.run.summary = some ⟨6237, 6237, {peak}⟩ := by
  rw [← charge]
  exact Participant.resources R hw widths fits

#print axioms fits
#print axioms charge
#print axioms lowered

end {namespace}
'''


def recount(widths: tuple[int, ...], providers: str, rotations: str, body: str,
            fixture: str, workspace: str, costs: str) -> dict:
    if widths != REFERENCE:
        raise ValueError('unsupported resource schedule')
    rows = [tuple(map(int, row)) for row in re.findall(r'\((\d+), (\d+), (\d+)\)', providers)]
    if len(rows) != len(widths) or len({row[0] for row in rows}) != len(rows):
        raise ValueError('expected one distinct provider per window')
    offset = EXPONENT_BITS
    for width, (_, address_width, exponent_offset) in zip(widths, rows):
        offset -= width
        if (width, offset) != (address_width, exponent_offset):
            raise ValueError('provider order or exponent offset differs from the schedule')
    if offset or rows[-1] != (7337, 26, 0):
        raise ValueError('incomplete provider schedule')
    # WordSynthesis.entry indexes ifWords at k - 2. At cutoff 26 the last
    # 25 outcomes matter and distance 1 uses word 2, the first pool entry.
    parts = re.findall(r'^\s*\(\(List.range 157\).map fun i => winTF \(sched31.getD i 0\)\)\.sum = '
                       r'14 \* (\d+) \+ 143 \* (\d+) := by$', body, re.M)
    charges, per_width = charges_for(widths, source_model(rotations, fixture, workspace, costs))
    if len(parts) != 1 or per_width != dict(zip((27, 26), map(int, parts[0]))):
        raise ValueError('recount differs from the declared window subtotals')
    if (charges['qubits'], charges['T']) != (887083, 7949344108):
        raise ValueError('source charges differ from the reviewed physical witness')
    return {'providersSha256': sha256_hex(rows), **charges}


def check_theorem(key: str, statement: str) -> None:
    name = 'Shor.VE2.Native.' + THEOREMS[key]
    report = ' '.join(statement.split())
    if not report.removeprefix('@').startswith(name + ' : ') or report.count('depends on axioms:') != 1:
        raise ValueError('wrong or ambiguous theorem: ' + key)
    if not report.endswith(f"'{name}' depends on axioms: [propext, Classical.choice, Quot.sound]"):
        raise ValueError('unexpected axiom report: ' + key)


def check_recovery(statement: str, charges: dict) -> None:
    text = ' '.join(statement.split())
    required = [
        'selected31_physical_order_recovery : Shor.VE2.Native.Words.WordAccuracy Shor.Model.qs →',
        'fixture.a = 51 ∧', 'R.sched.length = 157 ∧',
        '(Shor.VE2.Native.M1.lowRun R).summary = some { nin := 6237, nout := 6237, peak := %d }' % charges['qubits'],
        'R.dataX.tcost + (Shor.VE2.Native.M1.lowRun R).tcount = %d ∧' % charges['T'],
        'HasSum (Shor.recordProb (Shor.VE2.Native.M1.physicalRun R Shor.Model.qs)) 1 ∧',
        '/ 2 ≤ 46373e-7 ∧ (∃ T, Shor.ContinuedFractionSearchComplete T)',
        'Shor.ContinuedFractionSearchComplete T → 86e-4 ≤ Shor.W1.F0.weightedSuccess (2 ^ 4096) (Shor.VE2.Native.RunLayout.cfWeight '
        'Shor.VE2.Native.LayoutNV.fixture T) (Shor.VE2.lawSel (Shor.VE2.Run.logicalOutcome S 157 ∘ '
        'Shor.VE2.Native.M1.shortDecoder R) (Shor.VE2.Native.M1.physicalRun R Shor.Model.qs))',
    ]
    if 'EkeraThm3' in text or any(fragment not in text for fragment in required):
        raise ValueError('incorrect decoder, recovery assumptions or source charges')


def replay(raw: bytes, forshor: Path, proofs: Path) -> dict:
    try:
        widths = schedule(raw)
    except ValueError as error:
        raise ProposalRefused(str(error)) from error
    if widths != REFERENCE:
        raise ProposalRefused('R:window-proof: a different ordered schedule requires its own proof and resource record')

    sources = trusted_sources(forshor)
    reports = {}
    for name, expected in PROOFS.items():
        data = read_source(proofs / (name + '.log'))
        if hashlib.sha256(data).hexdigest() != expected:
            raise ValueError(f'changed Lean transcript: {name}')
        reports[name] = data.decode('utf-8')
        check_theorem(name, reports[name])
    charges = recount(widths, *sources)
    check_recovery(reports['order'], charges)
    return {'schema': 'forshor.windowed-reference-replay/v1', 'status': 'verified-reference-replay',
            'ranked': False, 'publishable': False, 'sourceSha256': hashlib.sha256(raw).hexdigest(),
            'scheduleDigest': preflight(widths)['scheduleDigest'], 'forshor': FORSHOR, 'tree': TREE,
            'proofs': PROOFS, 'windows': len(widths), 'base': 51, 'exponentBits': EXPONENT_BITS,
            'scope': 'fixed source-model charges per execution; recorded Lean evidence',
            'recovery': {'event': 'exact order', 'method': 'complete continued fractions',
                         'assumption': 'Words.WordAccuracy', 'totalVariationAtMost': '0.0046373',
                         'probabilityAtLeast': '0.0086'}, **charges}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('policy', type=Path)
    parser.add_argument('--forshor', type=Path, required=True)
    parser.add_argument('--proofs', type=Path, required=True)
    args = parser.parse_args()
    try:
        try:
            raw = read_source(args.policy)
        except ValueError as error:
            raise ProposalRefused(str(error)) from error
        result = replay(raw, args.forshor, args.proofs)
    except ProposalRefused as error:
        print(json.dumps({'status': 'refused', 'reason': str(error)}))
        return 1
    except (ValueError, OSError, subprocess.SubprocessError) as error:
        print(json.dumps({'status': 'incomplete', 'reason': str(error)}))
        return 2
    print(json.dumps(result, sort_keys=True))
    return 0


if __name__ == '__main__':
    sys.exit(main())
