"""Recount the fixed source DAGs without materializing a measurement tape or gate trace.

Inputs are generated declarations from a pinned ForShor tree, never a user's Lean file.
The grammar is intentionally specific to that tree. Changes require a new checked pin.
"""
from __future__ import annotations

from ast import literal_eval
import re


def _peak_body(inputs, outputs, children, fragments):
    live = peak = inputs
    for fragment in fragments:
        for count, operations in fragment:
            for _ in range(count):
                for operation in operations:
                    kind, *numbers = operation.split()
                    if kind == 'c':
                        index, frame = map(int, numbers)
                        child_in, child_out, child_peak = children[index]
                        if not max(child_in, child_out) <= frame <= live:
                            raise ValueError('invalid workspace call frame')
                        peak = max(peak, live - frame + child_peak)
                        live += child_out - frame
                    elif kind in ('a', 'r') and len(numbers) == 1:
                        live += int(numbers[0]) * (1 if kind == 'a' else -1)
                    else:
                        raise ValueError('unknown allocation event')
                    if live < 0:
                        raise ValueError('workspace released twice')
                    peak = max(peak, live)
    if live != outputs:
        raise ValueError('workspace output mismatch')
    return inputs, outputs, peak


def phase_workspace(source):
    parts = {}
    rows = []
    for line in source.splitlines():
        if not re.match(r'def u[125]_\d', line):
            continue
        decl, value = line.split(' := ')
        name = decl.split()[1]
        if decl.endswith('List It'):
            blocks = re.findall(r'o \(([^)]+)\)|p (\d+) \[([^\]]+)\]', value)
            encoded = ', '.join(f'o ({op})' if op else f'p {rep} [{block}]' for op, rep, block in blocks)
            if value != '[' + encoded + ']':
                raise ValueError('unknown allocation fragment')
            parts[name] = [(int(rep or 1), (op or block).split(', ')) for op, rep, block in blocks]
        elif value.startswith('.leaf '):
            ni, no, peak = map(int, value.split()[1:])
            if peak < max(ni, no):
                raise ValueError('impossible leaf peak')
            rows.append((ni, no, peak))
        else:
            match = re.fullmatch(r'\.body (\d+) (\d+) (\[.*?\]) \((.*)\)', value)
            if not match:
                raise ValueError('unknown workspace node')
            ni, no, children, names = match.groups()
            rows.append(_peak_body(int(ni), int(no), [rows[i] for i in literal_eval(children)],
                                   [parts[n] for n in names.split(' ++ ')]))
    if len(rows) != 764:
        raise ValueError('incomplete phase workspace DAG')
    return max(rows[i][2] - rows[i][0] for i in (260, 503, 763))


def phase_t(source):
    costs = []
    for kind, own, calls in re.findall(r'^def tu[125]_\d+ : TNode := \.(leaf|body) (\d+)(.*)$', source, re.M):
        value = int(own)
        if kind == 'body':
            value += sum(costs[i] * times for i, times in literal_eval(calls.strip()))
        costs.append(value)
    if len(costs) != 581:
        raise ValueError('incomplete phase T DAG')
    return sum(costs[i] for i in (203, 380, 580))


def window_charges(widths, modulus, phases, workspace, words):
    # Signed nonadjacent digits of N, from the binary expansions of 3N and N.
    n, m, guard, precision, lookup = 2048, 2106, 14, 31, 7
    if modulus.bit_length() != n:
        raise ValueError('wrong instance width')
    # The swap network uses helper 0 of the width - lookup - 1 unary helpers.
    if not widths or any(type(w) is not int or not lookup + 2 <= w <= 27 for w in widths):
        raise ValueError('R:window-hardware: expected widths from 9 to 27 for the fixed lookup and pool')
    lo = hi = adders = 0
    for i in range(n + 1):
        digit = ((3 * modulus >> (i + 1)) & 1) - ((modulus >> (i + 1)) & 1)
        if digit:
            bound = ((2**m - 1) << (i + guard)) >> m
            hi += max(digit, 0) * bound
            lo += min(digit, 0) * bound
            adders += 2 * max(hi, -lo - 1).bit_length()
    compare = max(1 + max(hi, -lo - 1).bit_length(), n + guard + 2)
    adders += 2 * (compare - 1) + 1 + 2 * n + 1

    def qft(width):
        lengths = [precision, precision] + [min(precision, rest + 2) for rest in range(1, width)]
        return sum(length - 2 for length in lengths if length >= 4)

    qfts = 2 * (qft(n + 1) + qft(m))
    # RunLayout.winLive holds the entire 27-wire pool even on a shorter address.
    base = n + 1 + m + 1 + n + 33 + 27 + 2 * n * 2**lookup - n
    helpers = [workspace, precision - 2, 2 * n + 1, 5 * compare - n - 2]
    swaps = 2 * n * (2**lookup - 1)
    body = {}
    for width in set(widths):
        unary = 2**(width - lookup) - 2
        erase = 2**(width // 2) + 2**(width - width // 2) - 4
        helpers.extend([width - lookup - 1, 2**(width // 2 + 1) - 2 + width - width // 2 - 1])
        body[width] = phases + 4 * (unary + swaps + erase + adders + qfts) + 4 * words[3]
    return base + max(helpers), body
