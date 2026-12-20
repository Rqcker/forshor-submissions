"""Local schedule preflight and composable windowed design parser."""
from __future__ import annotations

import errno
import hashlib
from decimal import Decimal, localcontext
import os
from pathlib import Path
import re
import stat

from .canon import sha256_hex


EXPONENT_BITS = 4096
MAX_BYTES = 65536
REFERENCE = (27,) * 14 + (26,) * 143
# Exact decimal constants of ParticipantBudget.comparisonCap and M1Recovery.CertifiedCount.
PER_WINDOW = Decimal('0.000027104')
FIXED_ERROR = Decimal('0.00038108265863')
IDEAL_FLOOR = Decimal('0.01328')
TARGET_FLOOR = Decimal('0.0086')
TV_LIMIT = Decimal('0.005')
FORM = re.compile(
    r'\s*namespace\s+WindowedSubmission\s+def\s+submittedWindows\s*:\s*List\s*'
    r'\(\s*Nat\s*×\s*Nat\s*\)\s*:=\s*\[([^\]]*)\]\s*end\s+WindowedSubmission\s*', re.ASCII)
RUN = re.compile(r'\(\s*([1-9][0-9]{0,3})\s*,\s*([1-9][0-9]{0,3})\s*\)', re.ASCII)

# Exact operand widths for the three phase sites in the 2048-bit windowed circuit.
SITE_DIMENSIONS = {
    'U1': {'owner': 'PTP', 'operands': (2048, 2048, 2106), 'maxWidth': 2106, 'catalyst': 33, 'inputs': 6235},
    'U2': {'owner': 'PP', 'operands': (2106, 2049), 'maxWidth': 2106, 'catalyst': 33, 'inputs': 4188},
    'U5': {'owner': 'PTP', 'operands': (2049, 2048, 2106), 'maxWidth': 2106, 'catalyst': 33, 'inputs': 6236},
}

DEFAULT_PP_PROVIDER = 'native-u2-2106x2049'
DEFAULT_PTP_PROVIDER = 'native-u1u5-2049x2048x2106'
DEFAULT_SHIFTED_ADD = False
DEFAULT_SYNTHESIS = 'ross_selinger'
DEFAULT_READOUT = 'semiclassical'

SYNTHESIS_METHODS = ('ross_selinger', 'fallback', 'mixed_fallback')
READOUT_MODES = ('semiclassical', 'coherent')

# Pinned per-site provider catalogs sized explicitly to U2 (2106x2049) and U1/U5 (2048x2048x2106, 2049x2048x2106).
# Shifted-add per-window savings are computed at width 2106 via ShiftsFit board_levels.
PP_PROVIDERS = {
    'native-u2-2106x2049': {
        'owner': 'PP',
        'coveredDims': (2106, 2049),
        'maxWidth': 2106,
        'u2ExactT': 1_323_298,
        'u2ExactTdg': 1_312_078,
        'u2TotalT': 2_635_376,
        'u2Measurements': 656_039,
        'u2Workspace': 96_886,
        'u2ShiftedAddSavingT': 6_192,
        'policyDigest': 'f547d1b4fae776b8114b92aca1c1e32d3c51d266f4a661d16df8fbfa5e2904a2',
    },
    'shaved-pp': {
        'owner': 'PP',
        'coveredDims': (2106, 2049),
        'maxWidth': 2106,
        'tof': 506_088,
        'sites': 2_098_012,
        'u2ExactT': 127_941_902,
        'u2ExactTdg': 127_941_902,
        'u2TotalT': 255_883_804,
        'u2Measurements': 506_088,
        'u2Workspace': 96_886,
        'u2ShiftedAddSavingT': 14_976,
        'policyDigest': sha256_hex(['forshor.pp-provider/v1', 'shaved-pp', 2106, 2049, 506_088, 2_098_012, 14_976]),
    },
    'shaved-tree-pp': {
        'owner': 'PP',
        'coveredDims': (2106, 2049),
        'maxWidth': 2106,
        'tof': 392_528,
        'sites': 2_296_506,
        'u2ExactT': 139_723_669,
        'u2ExactTdg': 139_723_669,
        'u2TotalT': 279_447_338,
        'u2Measurements': 392_528,
        'u2Workspace': 96_886,
        'u2ShiftedAddSavingT': 2_304,
        'policyDigest': sha256_hex(['forshor.pp-provider/v1', 'shaved-tree-pp', 2106, 2049, 392_528, 2_296_506, 2_304]),
    },
}

PTP_PROVIDERS = {
    'native-u1u5-2049x2048x2106': {
        'owner': 'PTP',
        'coveredU1Dims': (2048, 2048, 2106),
        'coveredU5Dims': (2049, 2048, 2106),
        'maxWidth': 2106,
        'u1ExactT': 9_199_332,
        'u1ExactTdg': 9_182_292,
        'u1TotalT': 18_381_624,
        'u1Measurements': 4_591_146,
        'u1Workspace': 358_579,
        'u5ExactT': 9_199_650,
        'u5ExactTdg': 9_182_610,
        'u5TotalT': 18_382_260,
        'u5Measurements': 4_591_305,
        'u5Workspace': 358_228,
        'u1ShiftedAddSavingT': 6_192,
        'u5ShiftedAddSavingT': 6_192,
        'policyDigest': sha256_hex([
            'e813758d627afa8bea86ffa59573e769bf22ca38a61403fcdf35b94507d48e18',
            '4aa794b5816780b2490c86433f1bcad2670cbc5265f8a5f7a25b99854004c8d4',
        ]),
    },
    'ptp21': {
        'owner': 'PTP',
        'coveredU1Dims': (2048, 2048, 2106),
        'coveredU5Dims': (2049, 2048, 2106),
        'maxWidth': 2106,
        'u1ExactT': 42_534_503_829,
        'u1ExactTdg': 41_838_548_772,
        'u1TotalT': 84_373_052_601,
        'u1Measurements': 40_622_676,
        'u1Workspace': 358_579,
        'u5ExactT': 42_622_050_663,
        'u5ExactTdg': 41_924_670_860,
        'u5TotalT': 84_546_721_523,
        'u5Measurements': 40_941_340,
        'u5Workspace': 358_228,
        'u1ShiftedAddSavingT': 8_184,
        'u5ShiftedAddSavingT': 8_184,
        'policyDigest': sha256_hex([
            'forshor.ptp-provider/v1', 'ptp21', 2049, 2048, 2106, 84_373_052_601, 84_546_721_523, 8_184,
        ]),
    },
    'p01-roster': {
        'owner': 'PTP',
        'coveredU1Dims': (2048, 2048, 2106),
        'coveredU5Dims': (2049, 2048, 2106),
        'maxWidth': 2106,
        'u1ExactT': 68_840_467_493,
        'u1ExactTdg': 67_717_095_516,
        'u1TotalT': 136_557_563_009,
        'u1Measurements': 157_388_448,
        'u1Workspace': 358_579,
        'u5ExactT': 67_918_812_606,
        'u5ExactTdg': 66_810_453_084,
        'u5TotalT': 134_729_265_690,
        'u5Measurements': 154_440_882,
        'u5Workspace': 358_228,
        'u1ShiftedAddSavingT': 34_428,
        'u5ShiftedAddSavingT': 34_428,
        'policyDigest': sha256_hex([
            'forshor.ptp-provider/v1', 'p01-roster', 2049, 2048, 2106, 136_557_563_009, 134_729_265_690, 34_428,
        ]),
    },
}

COMPOSABLE_SELECTORS = (
    'submittedPPProvider',
    'submittedPTPProvider',
    'submittedShiftedAdd',
    'submittedSynthesis',
    'submittedReadout',
)

_ENVELOPE = re.compile(
    r'^[ \t\r\n]*namespace[ \t]+WindowedSubmission[ \t]*\r?\n(.*?)\r?\n[ \t]*end[ \t]+WindowedSubmission[ \t\r\n]*$',
    re.ASCII | re.DOTALL,
)
_WINDOWS_DECL = re.compile(
    r'^def[ \t]+submittedWindows[ \t]*:[ \t]*List[ \t]*\([ \t]*Nat[ \t]*×[ \t]*Nat[ \t]*\)[ \t]*:=[ \t]*\[([^\]]*)\]$',
    re.ASCII | re.DOTALL,
)
_STRING_DECL = re.compile(
    r'^def[ \t]+(submitted[A-Za-z0-9_]+)[ \t]*:[ \t]*(?:String[ \t]*:=[ \t]*"([A-Za-z0-9_.-]+)"'
    r'|Option[ \t]+String[ \t]*:=[ \t]*(?:(none)|some[ \t]+"([A-Za-z0-9_.-]+)"))$',
    re.ASCII,
)
_BOOL_DECL = re.compile(
    r'^def[ \t]+(submitted[A-Za-z0-9_]+)[ \t]*:[ \t]*(?:Bool[ \t]*:=[ \t]*(true|false)'
    r'|Option[ \t]+Bool[ \t]*:=[ \t]*(?:(none)|some[ \t]+(true|false)))$',
    re.ASCII,
)
_NAT_DECL = re.compile(
    r'^def[ \t]+(submitted[A-Za-z0-9_]+)[ \t]*:[ \t]*Nat[ \t]*:=[ \t]*([0-9]{1,6})$',
    re.ASCII,
)
_ANY_SUBMITTED_DEF = re.compile(r'^def[ \t]+(submitted[A-Za-z0-9_]+)\b', re.ASCII)
_NUMBER_TOKENS = re.compile(r'[0-9]+', re.ASCII)


def _looks_undersized_width_tag(provider_name: str) -> bool:
    nums = [int(tok) for tok in _NUMBER_TOKENS.findall(provider_name)]
    return bool(nums) and any(256 <= n < 2106 for n in nums) and max(nums) < 2106


def validate_provider_widths(
    pp_provider: str,
    ptp_provider: str,
    *,
    pp_max_width: int | None = None,
    ptp_max_width: int | None = None,
) -> dict:
    """Validate that chosen PP/PTP providers cover U2 (2106x2049) and U1/U5 (2049x2048x2106)."""
    if pp_provider not in PP_PROVIDERS:
        if pp_provider in PTP_PROVIDERS:
            raise ValueError(
                f'R:window-design: interface mismatch: PTP provider {pp_provider!r} cannot be used for submittedPPProvider'
            )
        if _looks_undersized_width_tag(pp_provider):
            raise ValueError(
                f'R:window-width: submittedPPProvider {pp_provider!r} does not cover U2 site dimensions '
                '2106x2049 (requires maxWidth >= 2106 and secondaryWidth >= 2049)'
            )
        raise ValueError(
            f'R:window-design: unknown submittedPPProvider {pp_provider!r}; '
            f'expected one of {", ".join(sorted(PP_PROVIDERS))}'
        )
    if ptp_provider not in PTP_PROVIDERS:
        if ptp_provider in PP_PROVIDERS:
            raise ValueError(
                f'R:window-design: interface mismatch: PP provider {ptp_provider!r} cannot be used for submittedPTPProvider'
            )
        if _looks_undersized_width_tag(ptp_provider):
            raise ValueError(
                f'R:window-width: submittedPTPProvider {ptp_provider!r} does not cover U1 (2048x2048x2106) '
                'and U5 (2049x2048x2106) site dimensions (requires maxWidth >= 2106)'
            )
        raise ValueError(
            f'R:window-design: unknown submittedPTPProvider {ptp_provider!r}; '
            f'expected one of {", ".join(sorted(PTP_PROVIDERS))}'
        )
    pp_spec = PP_PROVIDERS[pp_provider]
    ptp_spec = PTP_PROVIDERS[ptp_provider]
    eff_pp_max = pp_spec['maxWidth'] if pp_max_width is None else int(pp_max_width)
    eff_ptp_max = ptp_spec['maxWidth'] if ptp_max_width is None else int(ptp_max_width)
    u2_req = SITE_DIMENSIONS['U2']['operands']
    u1_req = SITE_DIMENSIONS['U1']['operands']
    u5_req = SITE_DIMENSIONS['U5']['operands']
    if eff_pp_max < max(u2_req) or sorted(pp_spec['coveredDims']) < sorted(u2_req):
        raise ValueError(
            f'R:window-width: PP provider {pp_provider!r} maxWidth={eff_pp_max} underflows U2 2106x2049 site width'
        )
    if (eff_ptp_max < max(u5_req)
            or sorted(ptp_spec['coveredU1Dims']) < sorted(u1_req)
            or sorted(ptp_spec['coveredU5Dims']) < sorted(u5_req)):
        raise ValueError(
            f'R:window-width: PTP provider {ptp_provider!r} maxWidth={eff_ptp_max} underflows '
            'U1 (2048x2048x2106) / U5 (2049x2048x2106) site width'
        )
    return {
        'U1': {'provider': ptp_provider, 'dims': list(u1_req), 'maxWidth': eff_ptp_max, 'verified': True},
        'U2': {'provider': pp_provider, 'dims': list(u2_req), 'maxWidth': eff_pp_max, 'verified': True},
        'U5': {'provider': ptp_provider, 'dims': list(u5_req), 'maxWidth': eff_ptp_max, 'verified': True},
    }


def read_source(path: Path) -> bytes:
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except OSError as error:
        if error.errno == errno.ELOOP:
            raise ValueError('R:window-file: links are not allowed') from error
        raise
    with os.fdopen(fd, 'rb') as source:
        if not stat.S_ISREG(os.fstat(source.fileno()).st_mode):
            raise ValueError('R:window-file: expected a regular file')
        raw = source.read(MAX_BYTES + 1)
    if len(raw) > MAX_BYTES:
        raise ValueError('R:window-size: input exceeds 64 KiB')
    return raw


def _parse_runs(run_body: str) -> tuple[int, ...]:
    # Bound each run before expanding it. Even a one-bit schedule fits in 4096 entries.
    widths = []
    remaining = EXPONENT_BITS
    for item in re.split(r'(?<=\))\s*,\s*(?=\()', run_body.strip(' \t\r\n'), flags=re.ASCII):
        pair = RUN.fullmatch(item)
        if not pair:
            raise ValueError('R:window-run: expected positive (repetitions, width) pairs')
        count, width = map(int, pair.groups())
        remaining -= count * width
        if remaining < 0:
            raise ValueError('R:window-total: schedule exceeds 4096 exponent bits')
        widths.extend([width] * count)
    if remaining:
        raise ValueError('R:window-total: schedule must cover all 4096 exponent bits')
    return tuple(widths)


def _split_declarations(body: str) -> list[str]:
    """Split a WindowedSubmission namespace body into top-level `def` statements."""
    statements: list[str] = []
    current: list[str] = []
    for raw_line in body.splitlines():
        if not raw_line.strip(' \t\r'):
            if current:
                statements.append('\n'.join(current).strip(' \t\r\n'))
                current = []
            continue
        # Reject non-ASCII whitespace (such as NBSP) on declaration boundaries.
        if raw_line.strip() != raw_line.strip(' \t\r'):
            raise ValueError('R:window-form: unexpected non-ASCII whitespace in WindowedSubmission')
        if raw_line.startswith('def ') or raw_line.startswith('def\t'):
            if current:
                statements.append('\n'.join(current).strip(' \t\r\n'))
            current = [raw_line]
        elif current:
            current.append(raw_line)
        else:
            raise ValueError('R:window-form: use only WindowedSubmission schedule and composable design declarations')
    if current:
        statements.append('\n'.join(current).strip(' \t\r\n'))
    return statements


def parse_windowed_submission(raw: bytes) -> tuple[tuple[int, ...], dict]:
    """Parse `submittedWindows` and optional composable design selectors from raw Policy.lean bytes."""
    if len(raw) > MAX_BYTES:
        raise ValueError('R:window-size: the schedule exceeds 64 KiB')
    try:
        text = raw.decode('utf-8')
    except UnicodeDecodeError as error:
        raise ValueError('R:window-form: expected UTF-8') from error

    # Fast exact check for single-declaration pure schedules (preserves strict legacy handling).
    pure_match = FORM.fullmatch(text)
    if pure_match:
        widths = _parse_runs(pure_match[1])
        coverage = validate_provider_widths(DEFAULT_PP_PROVIDER, DEFAULT_PTP_PROVIDER)
        design = {
            'schema': 'forshor.windowed-composable-design/v1',
            'ppProvider': DEFAULT_PP_PROVIDER,
            'ptpProvider': DEFAULT_PTP_PROVIDER,
            'shiftedAdd': DEFAULT_SHIFTED_ADD,
            'synthesis': DEFAULT_SYNTHESIS,
            'readout': DEFAULT_READOUT,
            'siteCoverage': coverage,
        }
        return widths, {
            'declaredSelectors': [],
            'design': design,
            'designDigest': sha256_hex(design),
        }

    env_match = _ENVELOPE.fullmatch(text)
    if not env_match:
        raise ValueError('R:window-form: use only the WindowedSubmission schedule declaration')

    statements = _split_declarations(env_match[1])
    if not statements:
        raise ValueError('R:window-form: empty WindowedSubmission namespace')

    seen: set[str] = set()
    declared_selectors: list[str] = []
    widths: tuple[int, ...] | None = None
    pp_provider = DEFAULT_PP_PROVIDER
    ptp_provider = DEFAULT_PTP_PROVIDER
    shifted_add = DEFAULT_SHIFTED_ADD
    synthesis = DEFAULT_SYNTHESIS
    readout = DEFAULT_READOUT
    pp_max_width: int | None = None
    ptp_max_width: int | None = None

    for stmt in statements:
        win_m = _WINDOWS_DECL.fullmatch(stmt)
        if win_m:
            if 'submittedWindows' in seen:
                raise ValueError('R:window-design: duplicate declaration of submittedWindows')
            seen.add('submittedWindows')
            widths = _parse_runs(win_m[1])
            continue

        str_m = _STRING_DECL.fullmatch(stmt)
        if str_m:
            name, plain_val, none_val, opt_val = str_m.groups()
            value = plain_val if plain_val is not None else opt_val
            if name in seen:
                raise ValueError(f'R:window-design: duplicate declaration of {name}')
            if name == 'submittedPPProvider':
                if none_val is None:
                    pp_provider = value
            elif name == 'submittedPTPProvider':
                if none_val is None:
                    ptp_provider = value
            elif name == 'submittedSynthesis':
                if none_val is None:
                    if value not in SYNTHESIS_METHODS:
                        raise ValueError(
                            f'R:window-design: invalid submittedSynthesis {value!r}; '
                            f'expected one of {", ".join(SYNTHESIS_METHODS)}'
                        )
                    synthesis = value
            elif name == 'submittedReadout':
                if none_val is None:
                    if value not in READOUT_MODES:
                        raise ValueError(
                            f'R:window-design: invalid submittedReadout {value!r}; '
                            f'expected one of {", ".join(READOUT_MODES)}'
                        )
                    readout = value
            else:
                raise ValueError(f'R:window-design: unknown composable selector {name!r} in WindowedSubmission')
            seen.add(name)
            declared_selectors.append(name)
            continue

        bool_m = _BOOL_DECL.fullmatch(stmt)
        if bool_m:
            name, plain_bool, none_bool, opt_bool = bool_m.groups()
            raw_bool = plain_bool if plain_bool is not None else opt_bool
            if name in seen:
                raise ValueError(f'R:window-design: duplicate declaration of {name}')
            if name != 'submittedShiftedAdd':
                raise ValueError(f'R:window-design: unknown boolean selector {name!r} in WindowedSubmission')
            if none_bool is None:
                shifted_add = (raw_bool == 'true')
            seen.add(name)
            declared_selectors.append(name)
            continue

        nat_m = _NAT_DECL.fullmatch(stmt)
        if nat_m:
            name, raw_nat = nat_m.groups()
            if name in seen:
                raise ValueError(f'R:window-design: duplicate declaration of {name}')
            if name == 'submittedPPMaxWidth':
                pp_max_width = int(raw_nat)
            elif name == 'submittedPTPMaxWidth':
                ptp_max_width = int(raw_nat)
            else:
                raise ValueError(f'R:window-design: unknown Nat selector {name!r} in WindowedSubmission')
            seen.add(name)
            declared_selectors.append(name)
            continue

        sub_m = _ANY_SUBMITTED_DEF.match(stmt)
        if sub_m:
            raise ValueError(
                f'R:window-design: malformed or unsupported selector declaration for {sub_m[1]!r} in WindowedSubmission'
            )
        raise ValueError('R:window-form: use only WindowedSubmission schedule and approved composable design declarations')

    if widths is None:
        raise ValueError('R:window-form: WindowedSubmission must declare submittedWindows')

    coverage = validate_provider_widths(
        pp_provider, ptp_provider, pp_max_width=pp_max_width, ptp_max_width=ptp_max_width
    )
    design = {
        'schema': 'forshor.windowed-composable-design/v1',
        'ppProvider': pp_provider,
        'ptpProvider': ptp_provider,
        'shiftedAdd': shifted_add,
        'synthesis': synthesis,
        'readout': readout,
        'siteCoverage': coverage,
    }
    return widths, {
        'declaredSelectors': sorted(declared_selectors),
        'design': design,
        'designDigest': sha256_hex(design),
    }


def composable_design(raw: bytes) -> dict:
    """Return the validated canonical composable design metadata for a WindowedSubmission file."""
    return parse_windowed_submission(raw)[1]


def schedule(raw: bytes) -> tuple[int, ...]:
    return parse_windowed_submission(raw)[0]


def preflight(widths: tuple[int, ...]) -> dict:
    # The version fixes the instance, order, arithmetic, precision and decoder. A
    # different order has a different identity even when its width histogram agrees.
    design = {'schema': 'forshor.windowed-schedule/v1', 'instance': 'if2048-base51', 'widths': widths}
    return {'schema': 'forshor.windowed-preflight/v1', 'scheduleDigest': sha256_hex(design),
            'windows': len(widths), 'exponentBits': sum(widths), 'ranked': False, 'publishable': False,
            'status': 'reference-match' if widths == REFERENCE else 'new-schedule-needs-proof'}


def participant_preflight(raw: bytes) -> dict:
    """Check FitsWindows, CertifiedCount, and composable design/width coverage. A fit never supplies evidence."""
    widths, comp = parse_windowed_submission(raw)
    if any(not 9 <= width <= 27 for width in widths):
        raise ValueError('R:window-hardware: expected widths from 9 to 27 for the fixed lookup and pool')

    with localcontext(prec=28):
        cap = len(widths) * PER_WINDOW + FIXED_ERROR
        floor = IDEAL_FLOOR - cap
    if floor < TARGET_FLOOR or cap > TV_LIMIT:
        missed = 'recovery and TV bounds' if cap > TV_LIMIT else 'recovery bound'
        raise ValueError(f'R:window-budget: {len(widths)} windows miss the {missed} under the current '
                         'conditional certificate; this does not establish physical failure')

    result = preflight(widths)
    result['proposalStatus'] = result['status']
    result['certificateScreen'] = {
        'status': 'conditional-only',
        'assumptions': ['Words.WordAccuracy', 'ContinuedFractionSearchComplete'],
        'tvUpperBound': str(cap), 'exactOrderLowerBound': str(floor),
    }
    result['recoveryVerified'] = False
    result.update(status='incomplete', sourceSha256=hashlib.sha256(raw).hexdigest(),
                  reason='R:window-pending: incomplete evidence: missing same-run physical recovery proof '
                         'and emitted price for this ordered schedule; not a verdict on the policy')
    if comp['declaredSelectors']:
        result['composableDesign'] = comp['design']
        result['composableDesignDigest'] = comp['designDigest']
        result['declaredSelectors'] = comp['declaredSelectors']
    return result


FORSHOR = '6230a6a4981a3395f9d195edd571e5e3b91863c9'
# One reviewed source tree and one certified output set. A new revision needs a
# new proof run and comparison; no proof names or prices come from the policy.
TREE = '6423ec7f8d5e9a6e44d8efd062570cf31f6175e9'
# LoweredFixture.ifN at this pin; offline preflight has no ForShor checkout.
IF_N = int(
    'a92417dd1c4d5205d10c822c4d9eab0b08cff80bf64a8c26d8c3f212ec0d0fa917e15a96295470a570c08e36e7fd2bab'
    'c79b3ce80fb9d24171b729a604f202a9cf1f17824114caa4f05dfc1e4c69abd5a55be97aab019dd964124972b597d954'
    'b9f597fd57be57b9520f6cdbb8604675710096dea11886911314cc8f71c394dab678167342545da1f6d3ceba80f3962b'
    '5fd28d7e3a6b6c2b1d433d3a645f9309a34dd12c4d1d0ec4257eda39b577c035b627d9304b8160acb1158b54ab61721a'
    '44e041e156751894f00af2f8fe2c24a1c5193dc9799238b430eb3448f6abffcc8509c92a4cf8e3fac140d4011bbc70dd'
    '2fc5331394e367cbf7d75acd78d923d9', 16)


def lookup_rows(widths, modulus):
    powers = [51]
    for _ in range(1, EXPONENT_BITS):
        powers.append(pow(powers[-1], 2, modulus))
    rows = []
    prefix = 0
    for width in widths:
        offset = EXPONENT_BITS - prefix - width
        # Within each address, bit zero is the least significant bit of its exponent slice.
        rows.append({'width': width, 'exponentOffset': offset, 'feedbackOffset': prefix,
                     'multipliersSha256': sha256_hex(powers[offset:offset + width])})
        prefix += width
    return rows


def required_applications(binding: dict, rows: list[dict]) -> dict:
    """Commit to demand only. No provider or physical lease has been established."""
    roles = {'U1': 'PTP', 'U2': 'PP', 'U5': 'PTP'}
    context = sha256_hex(binding)
    ordered = []
    for window, row in enumerate(rows):
        for role, owner in roles.items():
            site = {'window': window, 'ordinal': len(ordered), 'role': role, 'owner': owner,
                    'width': row['width'], 'exponentOffset': row['exponentOffset'],
                    'feedbackOffset': row['feedbackOffset'], 'multipliersSha256': row['multipliersSha256']}
            ordered.append({**site, 'id': sha256_hex(['forshor.required-application/v1', context, site])})
    return {'counts': {role: len(rows) for role in roles}, 'ordered': ordered}


def application_request(raw, summary_hash, base, head, fingerprint, *, plan=None):
    """Demand only. Neither the receipt ID nor the estimate enters the manifest."""
    widths, comp = parse_windowed_submission(raw)
    policy = {'schema': 'forshor.submitted-window-policy/v1', 'sourceSha256': hashlib.sha256(raw).hexdigest(),
              'summarySha256': summary_hash, 'scheduleDigest': preflight(widths)['scheduleDigest'],
              'base': base, 'snapshot': head, 'verifierFingerprint': fingerprint,
              'forshor': FORSHOR, 'tree': TREE}
    if comp['declaredSelectors']:
        policy['composableDesign'] = comp['design']
        policy['composableDesignDigest'] = comp['designDigest']
    if plan is None:
        rows = lookup_rows(widths, IF_N)
    else:
        if (plan['forshor'], plan['tree']) != (FORSHOR, TREE):
            raise ValueError('Unreviewed application plan pin.')
        rows = plan['rows']
    manifest = {'submittedPolicy': policy, 'requiredApplications': required_applications(policy, rows)}
    return {**manifest, 'manifestDigest': sha256_hex(manifest)}
