"""Private window proposal inbox. An intake record is never a verification receipt."""
from __future__ import annotations

from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile

from evaluation import summary_tex
from evaluation.export_v2 import windowed
from evaluation.export_v2.canon import canonical_json, sha256_hex

POLICY = 'TableGeneration/Submission/Policy.lean'
SUMMARY = 'TableGeneration/Submission/summary.tex'
SCHEMA = 'forshor.local-window-intake/v1'


class InvalidReceipt(ValueError):
    """The saved input is invalid; this is not a policy verdict."""


def proposal(root: Path) -> dict:
    raw = windowed.read_source(root / POLICY)
    screen = windowed.participant_preflight(raw)
    summary, problem = summary_tex.inspect_file(root / SUMMARY)
    if problem:
        raise ValueError(problem)
    return {'source': raw.decode('utf-8'),
            'summary': None if summary is None else summary.decode('utf-8'),
            'screen': screen}


@contextmanager
def _snapshot(root: Path, base: str, data: dict):
    """Reconstruct the exact private commit without touching the participant's index."""
    with tempfile.TemporaryDirectory(prefix='forshor-intake-') as directory:
        repo = Path(directory) / 'proposal'
        env = {k: v for k, v in os.environ.items() if not k.startswith(('GIT_', 'GITHUB_', 'TABLE_GEN_'))}
        env.update(GIT_AUTHOR_NAME='Local proposal', GIT_AUTHOR_EMAIL='proposal@forshor.invalid',
                   GIT_COMMITTER_NAME='Local proposal', GIT_COMMITTER_EMAIL='proposal@forshor.invalid',
                   GIT_AUTHOR_DATE='2000-01-01T00:00:00Z', GIT_COMMITTER_DATE='2000-01-01T00:00:00Z',
                   GIT_ALLOW_PROTOCOL='file', GIT_CONFIG_NOSYSTEM='1', GIT_CONFIG_GLOBAL=os.devnull)

        def git(*args):
            result = subprocess.run(['git', '-c', 'core.hooksPath=' + os.devnull, *args],
                                    cwd=directory, env=env, capture_output=True, text=True, timeout=60)
            if result.returncode:
                raise OSError('Could not prepare a local submission snapshot: ' + result.stderr[-500:])
            return result.stdout.strip()

        git('clone', '--local', '--shared', '--no-checkout', '--', str(root), str(repo))
        git('-C', str(repo), 'read-tree', base)
        (repo / POLICY).parent.mkdir(parents=True)
        for name, key in ((POLICY, 'source'), (SUMMARY, 'summary')):
            if data[key] is None:
                continue
            (repo / name).write_bytes(data[key].encode('utf-8'))
            blob = git('-C', str(repo), 'hash-object', '-w', '--no-filters', name)
            git('-C', str(repo), 'update-index', '--add', '--cacheinfo', '100644', blob, name)
        tree = git('-C', str(repo), 'write-tree')
        head = git('-C', str(repo), 'commit-tree', tree, '-p', base, '-m', 'Local window proposal')
        git('-C', str(repo), 'update-ref', 'HEAD', head)
        yield repo, head, env


def matches_checkout(root: Path, entry: dict) -> bool:
    """For a loaded record on the same base, independently check the manifest inputs."""
    from scripts.ci.verification_identity import identity

    # load reproduces the full ordered request when present; legacy reads skip that check.
    if 'applicationRequest' not in entry:
        return False
    data = proposal(root)
    if data != {k: entry[k] for k in data}:
        return False
    with _snapshot(root, entry['base'], data) as (_, head, _env):
        return (head == entry['snapshot'] and
                identity(Path(__file__).resolve().parents[1], head)['fingerprint'] == entry.get('verifierFingerprint'))


def verify_snapshot(root: Path, base: str, data: dict, *, verifier: Path) -> dict:
    with _snapshot(root, base, data) as (repo, head, env):
        out = repo.parent / 'result'
        env.update(TABLE_GEN_BASE_SHA=base, TABLE_GEN_HEAD_SHA=head, GITHUB_EVENT_NAME='local-window-snapshot')
        result = subprocess.run([sys.executable, '-B', verifier / 'scripts/verifier.py', '--preflight-only',
                                 '--repo', repo, '--out-dir', out], cwd=repo, env=env,
                                capture_output=True, text=True, timeout=90)
        path = out / 'table-generation-submission-result.json'
        if not path.is_file():
            raise OSError('Local verifier stopped before reporting: ' + result.stderr[-500:])
        report = json.loads(path.read_bytes())
        metadata = report.get('metadata', {})
        if (result.returncode != 2 or report.get('windowed') != data['screen'] or
                report.get('windowedIntake') != 'windowed-intake.json' or report.get('status') != 'failure' or
                metadata.get('base_sha') != base or metadata.get('head_sha') != head or
                (out / 'verification.json').exists()):
            raise OSError('Local verifier did not confirm this exact proposal. Check the submission diff and base.')
        bound = json.loads((out / 'windowed-intake.json').read_bytes())
        summary = data['summary']
        expected_hash = hashlib.sha256(summary.encode()).hexdigest() if summary is not None else None
        if (bound.get('schema') != 'forshor.windowed-intake/v1' or bound.get('windowed') != data['screen']
                or bound.get('baseSha') != base or bound.get('headSha') != head
                or bound.get('summarySha256') != expected_hash
                or not re.fullmatch('[a-f0-9]{64}', bound.get('verifierFingerprint', ''))):
            raise OSError('Verifier intake record does not match the submitted files.')
        return bound


def record(binding: dict, data: dict) -> dict:
    payload = {'schema': SCHEMA, 'base': binding['baseSha'], 'snapshot': binding['headSha'],
               'verifierFingerprint': binding['verifierFingerprint'], 'summarySha256': binding['summarySha256'],
               'applicationRequest': binding['applicationRequest'], **data}
    return {'id': sha256_hex(payload), **payload}


def encode(entry: dict) -> bytes:
    return (canonical_json(entry) + '\n').encode('utf-8')


def save(inbox: Path, entry: dict) -> None:
    inbox.mkdir(mode=0o700, exist_ok=True)
    path = inbox / (entry['id'] + '.json')
    raw = encode(entry)
    if path.exists():
        if path.read_bytes() != raw:
            raise ValueError('Existing proposal record is damaged. Refusing to overwrite it.')
        return
    with tempfile.NamedTemporaryFile(dir=inbox, delete=False) as f:
        temp = Path(f.name)
        try:
            f.write(raw)
            f.flush()
            os.fsync(f.fileno())
            os.link(temp, path)
        finally:
            temp.unlink(missing_ok=True)


def load(inbox: Path, key: str) -> dict:
    if not isinstance(key, str) or not re.fullmatch('[0-9a-f]{64}', key):
        raise ValueError('Supply a local proposal ID, or run ./forshor submit --local first.')
    path = inbox / (key + '.json')
    if not path.is_file() or path.is_symlink():
        raise ValueError('Local proposal record unavailable: ' + key)
    if path.stat().st_size > 1_100_000:
        raise InvalidReceipt('Local proposal record exceeds the size limit.')
    raw = path.read_bytes()
    try:
        return _decode_record(raw, key)
    except (ValueError, RecursionError) as error:
        raise InvalidReceipt(str(error)) from error


def _decode_record(raw: bytes, key: str) -> dict:
    entry = json.loads(raw)
    if not isinstance(entry, dict) or entry.get('schema') != SCHEMA or entry.get('id') != key:
        raise ValueError('Invalid local proposal record.')
    payload = {k: v for k, v in entry.items() if k != 'id'}
    if sha256_hex(payload) != key or encode(entry) != raw:
        raise ValueError('Local proposal integrity check failed.')
    # The local ID is reproducible, not a signature. Status and receipt can be
    # read without replay, so never trust stored ranking or recovery claims.
    source = entry.get('source')
    if not isinstance(source, str):
        raise ValueError('Invalid local proposal source.')
    expected = windowed.participant_preflight(source.encode('utf-8'))
    if canonical_json(entry.get('screen')) != canonical_json(expected):
        raise ValueError('Local proposal screen does not match the saved source.')
    if 'summary' not in entry or 'summarySha256' not in entry:
        raise ValueError('Missing local proposal summary fields.')
    summary = entry['summary']
    if summary is not None and not isinstance(summary, str):
        raise ValueError('Invalid local proposal summary.')
    summary_bytes = None if summary is None else summary.encode('utf-8')
    if summary_bytes is not None and summary_tex.problem(summary_bytes):
        raise ValueError('Invalid local proposal summary.')
    expected_hash = None if summary_bytes is None else summary_tex.sha256(summary_bytes)
    if entry['summarySha256'] != expected_hash:
        raise ValueError('Local proposal summary does not match its digest.')
    allowed = {'schema', 'id', 'base', 'snapshot', 'verifierFingerprint', 'summarySha256',
               'source', 'summary', 'screen', 'applicationRequest'}
    if entry.keys() - allowed:
        raise ValueError('Unexpected local proposal declarations.')
    if 'applicationRequest' in entry:
        request = windowed.application_request(source.encode(), expected_hash, entry.get('base'),
                                               entry.get('snapshot'), entry.get('verifierFingerprint'))
        if canonical_json(entry['applicationRequest']) != canonical_json(request):
            raise ValueError('Application manifest no longer reproduces the submitted policy.')
    return entry


def replay(root: Path, entry: dict) -> None:
    with tempfile.TemporaryDirectory(prefix='forshor-replay-') as directory:
        temp = Path(directory)
        (temp / POLICY).parent.mkdir(parents=True)
        (temp / POLICY).write_bytes(entry['source'].encode('utf-8'))
        if entry['summary'] is not None:
            (temp / SUMMARY).write_bytes(entry['summary'].encode('utf-8'))
        data = proposal(temp)
    base = entry['base']
    if not isinstance(base, str) or not re.fullmatch('[0-9a-f]{40}', base):
        raise InvalidReceipt('Invalid local base revision.')
    bound = verify_snapshot(root, base, data, verifier=Path(__file__).resolve().parents[1])
    if encode(record(bound, data)) != encode(entry):
        raise InvalidReceipt('The current verifier no longer reproduces this intake record.')


def report(root: Path, entry: dict, forshor: Path) -> dict:
    replay(root, entry)
    try:
        from evaluation.harness.windowed_verify import preview
        estimate = preview(entry['source'].encode('utf-8'), forshor)
    except (ImportError, ValueError, subprocess.CalledProcessError) as error:
        raise OSError(f'Local source-model preview unavailable: {error}') from error
    return {'schema': 'forshor.local-window-report/v1', 'receipt': entry, 'preview': estimate,
            'ranked': False, 'publishable': False}


def score_readiness(root: Path, inbox: Path, key: str, forshor: Path) -> dict:
    """Only a replayed inbox entry and recomputed local estimate enter the handoff."""
    entry = load(inbox, key)
    if 'base' not in entry:
        raise InvalidReceipt('Missing local base revision.')
    estimate = report(root, entry, forshor)['preview']
    plan = estimate['plan']
    screen = entry['screen']
    widths = [row['width'] for row in plan['rows']]
    if (estimate['sourceSha256'] != screen['sourceSha256'] or
            not screen['scheduleDigest'] == estimate['scheduleDigest'] == plan['scheduleDigest'] or
            tuple(widths) != windowed.schedule(entry['source'].encode()) or
            sha256_hex(plan) != estimate['planDigest']):
        raise OSError('Local plan does not match the replayed proposal.')
    binding = {'receiptId': entry['id'], 'base': entry['base'], 'snapshot': entry['snapshot'],
               'verifierFingerprint': entry['verifierFingerprint'], 'sourceSha256': screen['sourceSha256'],
               'summarySha256': entry['summarySha256'], 'scheduleDigest': screen['scheduleDigest'],
               'widths': widths, 'forshor': plan['forshor'], 'tree': plan['tree'],
               'planDigest': estimate['planDigest'], 'sourceModel': plan['sourceModel'],
               'certificateScreen': screen['certificateScreen']}
    request = windowed.application_request(entry['source'].encode(), entry['summarySha256'], entry['base'],
                                           entry['snapshot'], entry['verifierFingerprint'], plan=plan)
    if canonical_json(request) != canonical_json(entry['applicationRequest']):
        raise OSError('Ordered application manifest differs from verifier preflight.')
    binding.update(request)
    return {'schema': 'forshor.local-window-score/v1', 'local': True, 'status': 'incomplete',
            'score': None, 'ranked': False, 'publishable': False, 'recoveryVerified': False,
            'reason': screen['reason'],
            'missing': ['participant provider install and slice proof', 'physical wire lease and cleanup proof',
                        'same-run rate proof', 'same-run physical recovery proof', 'same-run emitted price'],
            'binding': binding, 'bindingDigest': sha256_hex(binding)}
