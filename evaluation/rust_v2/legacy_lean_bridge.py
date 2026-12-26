#!/usr/bin/env python3
"""Pure-Python lexical translator: `TableGeneration/Submission/Policy.lean` -> canonical `ForShor-Rust` JSON.

Zero Lean or `lake` invocation. Strips nested Lean block comments (`/-! ... -/`,
`/-- ... -/`, `/- ... -/`, depth-counted) and trailing `--` line comments before
scanning any declarations or selectors, and reuses `scripts/ci/policy_source.py`
recognizers across all canonical ForShor policy forms:
  - PhaseProduct (`PolicySubmission`), PhaseTripleProduct (`PTPPolicySubmission`),
    and Tree (`TreePolicySubmission`) policies
  - Band tables (`k`, `pts`, `ops`, `threshold`, `negation`, `PTP.PTPTable := ⟨...⟩`)
  - Trees (`ShorLoweringTree` `.leaf`, `.bands`, named sub-tree defs, `.node b m` with
    `![...]` vector literals, `(fun _ => ...)`, `(fun i => match i.1 with ...)`
    including nested `match` inside `match`, and `(fun i => if i.val = k then A else B)`)
  - Readout (`submittedDesign`), QFT design + 28-digit `ErrorCeiling` tuples + synthesis +
    catalytic/selectiveKick steps (`submittedFullRunDesign`), comparator
    (`submittedComparator`, `submittedHybridStep3`, `submittedScaledCatalyticRoute`,
    `submittedHybridApproxCT`), PhaseProduct/PTP leaves (`submittedPhaseLeaf`),
    full-board primitive (`submittedPrimitive`), approximate-QFT driver
    (`submittedAqftDriver`), overflow (`submittedOverflow := .shave`), bit-sliced
    adder (`slicedAdd`), and `phaseProductEntry`.

Refuses non-canonical Lean helper tactics, metaprogramming, dynamic list builders, or
unsupported forms fail-closed with a `Rejected: ` migration message pointing to
`Submission/policy.json`.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import re
import sys
from typing import Any, Dict, List, Optional, Set, Tuple

sys.dont_write_bytecode = True

REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPTS_CI = REPO_ROOT / "scripts" / "ci"
for _p in (str(REPO_ROOT), str(SCRIPTS_CI)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import policy_source  # noqa: E402

SUBMISSION_SCHEMA = "forshor-rust.submission/v1"
MIGRATION_HINT = (
    "Submit canonical strict JSON in Submission/policy.json directly for the ForShor-Rust pipeline."
)

# Non-canonical Lean helper tactics, metaprogramming, or dynamic program builders refused globally.
_FORBIDDEN_CONSTRUCTS: Tuple[Tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"\b(?:sorry|sorryAx|admit)\b"), "sorry/admit"),
    (re.compile(r"\b(?:axiom|constant|unsafe)\b"), "axiom/constant/unsafe"),
    (re.compile(r"(?:^|\s)#(?:eval|check|print|reduce)\b"), "compile-time command (#eval/#check/#print/#reduce)"),
    (re.compile(r"\b(?:native_decide|decide\s*\+\s*native)\b"), "native_decide"),
    (re.compile(r"\b(?:macro|macro_rules|elab|elab_rules|syntax|notation|initialize|run_cmd|run_meta|run_elab|extern|implemented_by|csimp)\b"), "metaprogramming/elaborator hook"),
    (re.compile(r"\b(?:List\.(?:map|range|flatMap|foldl|foldr|replicate|append|join|zip|reverse|filter)|Array\.|Vector\.)\b"), "dynamic list/array helper"),
    (re.compile(r"\b(?:for|do|let|mutual|partial|induction|cases|omega|simp|ring|linarith|tauto|aesop)\b"), "non-canonical Lean helper tactic or control-flow expression"),
    (re.compile(r"\+\+"), "list concatenation (++)"),
)

# Control-flow keywords permitted ONLY inside canonical `ShorLoweringTree` child functors
# and strictly refused everywhere else.
_TREE_ONLY_CONTROL_RE = re.compile(r"\b(?:fun|match|if|else|then)\b")

_SYNTH_METHOD_MAP = {
    "rossSelinger": "ross_selinger",
    "fallback": "fallback",
    "mixedFallback": "mixed_fallback",
    "direct": "direct",
}

_SCALED_ROUTE_MAP = {
    "inPlaceMultiply": None,  # default Route A (omitted in canonical JSON)
    "A": None,
    "leafY": "B-Y",
    "B_Y": "B-Y",
    "bY": "B-Y",
    "extendedHalf": "B-ext",
    "B_ext": "B-ext",
    "bExt": "B-ext",
    "partialProductKicks": "B-pp",
    "B_pp": "B-pp",
    "bPp": "B-pp",
}

_PAIRS = {"(": ")", "[": "]", "{": "}", "⟨": "⟩"}
_CLOSES = frozenset(_PAIRS.values())


class LegacyBridgeRejected(ValueError):
    """Refusal raised when `Policy.lean` cannot be lexically translated without Lean."""

    def __init__(self, reason: str) -> None:
        msg = reason if reason.startswith("Rejected: ") else f"Rejected: {reason}"
        if MIGRATION_HINT not in msg:
            msg = f"{msg} {MIGRATION_HINT}"
        super().__init__(msg)


def _reject(reason: str) -> None:
    raise LegacyBridgeRejected(reason)


# ---------------------------------------------------------------- comment stripper (depth-counted nesting)
def _scan_raw_string(text: str, i: int) -> Optional[int]:
    n = len(text)
    if text[i] != "r":
        return None
    if i > 0 and (text[i - 1].isalnum() or text[i - 1] in "_'"):
        return None
    j = i + 1
    hashes = 0
    while j < n and text[j] == "#":
        hashes += 1
        j += 1
    if j >= n or text[j] != '"':
        return None
    j += 1
    closer = '"' + "#" * hashes
    close = text.find(closer, j)
    return n if close == -1 else close + len(closer)


def _scan_char_literal(text: str, i: int) -> Optional[int]:
    n = len(text)
    if i + 2 >= n or text[i] != "'":
        return None
    if text[i + 1] == "\\":
        j = i + 2
        if j >= n:
            return None
        if text[j] in "xXuU":
            j += 1
            while j < n and text[j] in "0123456789abcdefABCDEF":
                j += 1
        else:
            j += 1
        if j < n and text[j] == "'":
            return j + 1
        return None
    if text[i + 1] not in ("'", "\n") and text[i + 2] == "'":
        return i + 3
    return None


_COMMENT_OUTSIDE_RE = re.compile(r"/-|--|\"|'|«|(?<![A-Za-z0-9_'])r#*\"")
_COMMENT_INSIDE_RE = re.compile(r"/-|-/")


def strip_lean_comments(text: str) -> str:
    """Strip nested Lean block comments (`/-! ... -/`, `/-- ... -/`, `/- ... -/`) and `--` line comments.

    Uses depth-counted nesting so nested `/- ... /- ... -/ ... -/` blocks are stripped cleanly,
    respects string/raw-string/char literals and guillemet identifiers at depth 0, preserves
    line count (`\\n`), and refuses unclosed block comments fail-closed.
    """
    out: List[str] = []
    pos = 0
    depth = 0
    n = len(text)
    while pos < n:
        if depth == 0:
            m = _COMMENT_OUTSIDE_RE.search(text, pos)
            if m is None:
                out.append(text[pos:])
                break
            start = m.start()
            if start > pos:
                out.append(text[pos:start])
            tok = m.group(0)
            if tok == "/-":
                depth = 1
                pos = m.end()
            elif tok == "--":
                nl = text.find("\n", m.end())
                if nl == -1:
                    pos = n
                else:
                    out.append("\n")
                    pos = nl + 1
            elif tok == "«":
                close = text.find("»", m.end())
                end = n if close == -1 else close + 1
                out.append(text[start:end])
                pos = end
            elif tok == '"':
                i = m.end()
                while i < n:
                    c = text[i]
                    if c == "\\" and i + 1 < n:
                        i += 2
                        continue
                    i += 1
                    if c == '"':
                        break
                out.append(text[start:i])
                pos = i
            elif tok == "'":
                if start > 0 and (text[start - 1].isalnum() or text[start - 1] in "_'!?"):
                    out.append("'")
                    pos = m.end()
                else:
                    char_end = _scan_char_literal(text, start)
                    if char_end is not None:
                        out.append(text[start:char_end])
                        pos = char_end
                    else:
                        out.append("'")
                        pos = m.end()
            else:
                # Raw string `r"..."` / `r#"..."#`
                raw_end = _scan_raw_string(text, start)
                if raw_end is not None:
                    out.append(text[start:raw_end])
                    pos = raw_end
                else:
                    out.append(tok)
                    pos = m.end()
        else:
            m = _COMMENT_INSIDE_RE.search(text, pos)
            if m is None:
                _reject("unclosed Lean block comment `/-` in Policy.lean.")
            assert m is not None
            nl_count = text.count("\n", pos, m.start())
            if nl_count:
                out.append("\n" * nl_count)
            if m.group(0) == "/-":
                depth += 1
            else:
                depth -= 1
            pos = m.end()
    if depth != 0:
        _reject("unclosed Lean block comment `/-` in Policy.lean.")
    return "".join(out)


# ---------------------------------------------------------------- bracket & delimiter utilities
def _find_matching(text: str, start: int, open_ch: str, close_ch: str) -> int:
    depth = 0
    for i in range(start, len(text)):
        ch = text[i]
        if ch == open_ch:
            depth += 1
        elif ch == close_ch:
            depth -= 1
            if depth == 0:
                return i
    _reject(f"unbalanced delimiter {open_ch!r}...{close_ch!r} in Policy.lean.")
    raise AssertionError("unreachable")


def _unwrap_parens(s: str) -> str:
    s = s.strip()
    while s.startswith("(") and s.endswith(")") and _find_matching(s, 0, "(", ")") == len(s) - 1:
        s = s[1:-1].strip()
    return s


def _split_top_level(text: str, sep: str = ",") -> List[str]:
    """Split `text` by single-char `sep` at bracket depth 0 across (), [], {}, ⟨⟩."""
    stack: List[str] = []
    parts: List[str] = []
    buf: List[str] = []
    for ch in text:
        if ch in _PAIRS:
            stack.append(_PAIRS[ch])
            buf.append(ch)
        elif ch in _CLOSES:
            if not stack or stack[-1] != ch:
                _reject(f"mismatched delimiter {ch!r} in Policy.lean.")
            stack.pop()
            buf.append(ch)
        elif ch == sep and not stack:
            item = "".join(buf).strip()
            if item:
                parts.append(item)
            buf = []
        else:
            buf.append(ch)
    if stack:
        _reject("unclosed delimiter in Policy.lean.")
    tail = "".join(buf).strip()
    if tail:
        parts.append(tail)
    return parts


def _find_top_level_token(text: str, token: str, start: int = 0) -> int:
    """Find first occurrence of `token` in `text[start:]` at bracket depth 0."""
    stack: List[str] = []
    tlen = len(token)
    i = start
    n = len(text)
    while i < n:
        ch = text[i]
        if not stack and text.startswith(token, i):
            return i
        if ch in _PAIRS:
            stack.append(_PAIRS[ch])
        elif ch in _CLOSES:
            if not stack or stack[-1] != ch:
                _reject(f"mismatched delimiter {ch!r} in Policy.lean.")
            stack.pop()
        i += 1
    if stack:
        _reject("unclosed delimiter in Policy.lean.")
    return -1


# ---------------------------------------------------------------- atomic literal parsers
def _parse_int_atom(expr: str) -> int:
    s = _unwrap_parens(expr)
    if not re.fullmatch(r"-?[0-9]+", s):
        _reject(f"expected integer literal, got {expr!r} (helper computations are unsupported in --legacy-compat).")
    return int(s)


def _parse_point_literal(item: str) -> List[Any]:
    """Parse `Point.int z` / `Point.frac d` / `Point.inf` into `[reciprocal_bool, int_val]`."""
    s = _unwrap_parens(item)
    if s in ("Point.inf", ".inf", "Shor.Point.inf"):
        return [True, 0]
    m_int = re.fullmatch(r"(?:(?:Shor\.)?Point)?\.int\s+(.+)", s)
    if m_int:
        return [False, _parse_int_atom(m_int.group(1))]
    m_frac = re.fullmatch(r"(?:(?:Shor\.)?Point)?\.frac\s+(.+)", s)
    if m_frac:
        return [True, _parse_int_atom(m_frac.group(1))]
    _reject(f"unrecognised Point literal {item!r}.")
    raise AssertionError("unreachable")


def _parse_op_literal(item: str) -> List[int]:
    """Parse `valid_ops.<op>` into canonical ForShor-Rust wire opcode list."""
    s = _unwrap_parens(item)
    m_pp = re.fullmatch(r"(?:(?:Shor\.Operations\.|Operations\.)?valid_ops)?\.phaseProduct\s+([0-9]+)", s)
    if m_pp:
        return [4, int(m_pp.group(1))]
    m_neg = re.fullmatch(r"(?:(?:Shor\.Operations\.|Operations\.)?valid_ops)?\.negate\s+([0-9]+)", s)
    if m_neg:
        return [2, int(m_neg.group(1))]
    m_shl = re.fullmatch(r"(?:(?:Shor\.Operations\.|Operations\.)?valid_ops)?\.shiftL\s+([0-9]+)\s+([0-9]+)", s)
    if m_shl:
        return [0, int(m_shl.group(1)), int(m_shl.group(2))]
    m_shr = re.fullmatch(r"(?:(?:Shor\.Operations\.|Operations\.)?valid_ops)?\.shiftR\s+([0-9]+)\s+([0-9]+)", s)
    if m_shr:
        return [1, int(m_shr.group(1)), int(m_shr.group(2))]
    m_add = re.fullmatch(
        r"(?:(?:Shor\.Operations\.|Operations\.)?valid_ops)?\.addScaled\s+([0-9]+)\s+([0-9]+)\s+(true|false)\s+([0-9]+)",
        s,
    )
    if m_add:
        return [3, int(m_add.group(1)), int(m_add.group(2)), 1 if m_add.group(3) == "true" else 0, int(m_add.group(4))]
    _reject(f"unrecognised operation literal {item!r}.")
    raise AssertionError("unreachable")


# ---------------------------------------------------------------- declarations & records
_COL0_COMMAND_RE = re.compile(
    r"^(?:@\[[^\]]+\]\s+)*(abbrev|def|theorem|lemma|open|section|end|variable|universe|namespace|example|"
    r"set_option|structure|inductive|private|protected|noncomputable)\b"
)
_IGNORED_COL0_COMMANDS = frozenset({"open", "section", "end", "variable", "universe"})
_REJECTED_COL0_COMMANDS = frozenset({
    "example",
    "set_option",
    "structure",
    "inductive",
    "private",
    "protected",
    "noncomputable",
    "namespace",
})


def _extract_declarations(ns_body: str) -> List[Tuple[str, str, str, str]]:
    """Split namespace body into top-level `(kind, name, type_sig, rhs)` declarations.

    Treats all column-0 Lean command starters (including `open`) as block boundaries so
    trailing `open Shor Operations` lines never leak into a preceding declaration's RHS.
    """
    lines = ns_body.splitlines()
    cmd_starts: List[Tuple[int, str]] = []
    for idx, line in enumerate(lines):
        m = _COL0_COMMAND_RE.match(line)
        if m:
            cmd_starts.append((idx, m.group(1)))

    out: List[Tuple[str, str, str, str]] = []
    for pos, (start, cmd) in enumerate(cmd_starts):
        end = cmd_starts[pos + 1][0] if pos + 1 < len(cmd_starts) else len(lines)
        if cmd in _IGNORED_COL0_COMMANDS:
            continue
        if cmd in _REJECTED_COL0_COMMANDS:
            _reject(f"non-canonical command `{cmd}` inside policy namespace is not supported in --legacy-compat.")
        block = "\n".join(lines[start:end]).strip()
        m = re.match(r"^(?:@\[[^\]]+\]\s+)*(abbrev|def|theorem|lemma)\s+([A-Za-z_][A-Za-z0-9_']*)\s*(.*)$", block, re.S)
        if not m:
            _reject(f"malformed declaration starting with `{lines[start][:60]}`.")
            raise AssertionError("unreachable")
        kind, name, rest = m.group(1), m.group(2), m.group(3)
        if kind in ("def", "abbrev"):
            m_where = re.search(r"(?::\s*([^:=\n]+?))?\s+where\b([\s\S]*)$", rest)
            m_assign = re.search(r"(?::\s*([^:=\n]+?))?\s*:=\s*([\s\S]*)$", rest)
            chosen = None
            if m_where and (not m_assign or m_where.start() < m_assign.start()):
                chosen = ("where", m_where)
            elif m_assign:
                chosen = (":=", m_assign)
            else:
                _reject(f"declaration `{name}` has unsupported Lean form.")
            assert chosen is not None
            prefix = rest[: chosen[1].start()].strip()
            if prefix:
                _reject(
                    f"declaration `{name}` takes parameters ({prefix!r}); non-canonical helper definitions "
                    "cannot be translated lexically."
                )
            type_sig = (chosen[1].group(1) or "").strip()
            rhs = ("where\n" + chosen[1].group(2).strip()) if chosen[0] == "where" else chosen[1].group(2).strip()
            out.append((kind, name, type_sig, rhs))
        else:
            out.append((kind, name, "", rest))
    return out


_FIELD_ASSIGN_RE = re.compile(r"(?<![A-Za-z0-9_'.])([A-Za-z_][A-Za-z0-9_']*)[ \t]*:=")


def _parse_record_fields_depth0(inner: str) -> Dict[str, str]:
    """Parse `field := expr` entries at bracket depth 0 (works for `{ ... }` and `where ...`)."""
    text = inner.strip()
    if not text:
        return {}
    stack: List[str] = []
    levels: List[int] = []
    for ch in text:
        levels.append(len(stack))
        if ch in _PAIRS:
            stack.append(_PAIRS[ch])
        elif ch in _CLOSES:
            if not stack or stack[-1] != ch:
                _reject(f"mismatched delimiter {ch!r} in record literal.")
            stack.pop()
    if stack:
        _reject("unclosed delimiter in record literal.")

    marks = [m for m in _FIELD_ASSIGN_RE.finditer(text) if levels[m.start()] == 0]
    if not marks:
        _reject(f"unexpected content inside record literal: {text[:80]!r}.")
    if text[: marks[0].start()].strip():
        _reject(f"unexpected leading tokens inside record literal: {text[:80]!r}.")

    fields: Dict[str, str] = {}
    for idx, m in enumerate(marks):
        key = m.group(1)
        if key in fields:
            _reject(f"duplicate field `{key}` in record literal.")
        val_end = marks[idx + 1].start() if idx + 1 < len(marks) else len(text)
        raw_val = text[m.end():val_end].strip()
        if raw_val.endswith(","):
            raw_val = raw_val[:-1].strip()
        if not raw_val:
            _reject(f"empty value for field `{key}` in record literal.")
        fields[key] = raw_val
    return fields


def _parse_where_fields(rhs: str) -> Dict[str, str]:
    """Parse `where\\n  field := expr` or `{ field := expr, ... }` into `{field: expr}`."""
    body = rhs[len("where"):].strip() if re.match(r"^where\b", rhs) else rhs.strip()
    if body.startswith("{"):
        end_idx = _find_matching(body, 0, "{", "}")
        if end_idx != len(body) - 1:
            _reject(f"unexpected trailing tokens after record literal: {body[end_idx + 1:][:80]!r}.")
        return _parse_record_fields_depth0(body[1:end_idx])
    return _parse_record_fields_depth0(body)


def _parse_list_literal(expr: str) -> List[str]:
    s = expr.strip()
    if not s.startswith("[") or not s.endswith("]"):
        _reject(f"expected bracketed list literal `[...]`, got {expr[:80]!r}.")
    if _find_matching(s, 0, "[", "]") != len(s) - 1:
        _reject(f"unexpected trailing tokens after list literal: {expr[:80]!r}.")
    inner = s[1:-1].strip()
    if not inner:
        return []
    return _split_top_level(inner, ",")


# ---------------------------------------------------------------- ShorLoweringTree parser
def _split_match_arms(body: str) -> List[str]:
    """Split match arms by `|` at bracket depth 0 (preserving nested `(fun i => match ...)` intact)."""
    stack: List[str] = []
    arms: List[str] = []
    buf: List[str] = []
    for ch in body:
        if ch in _PAIRS:
            stack.append(_PAIRS[ch])
            buf.append(ch)
        elif ch in _CLOSES:
            if not stack or stack[-1] != ch:
                _reject(f"mismatched delimiter {ch!r} in ShorLoweringTree match expression.")
            stack.pop()
            buf.append(ch)
        elif ch == "|" and not stack:
            item = "".join(buf).strip()
            if item:
                arms.append(item)
            buf = []
        else:
            buf.append(ch)
    if stack:
        _reject("unclosed delimiter in ShorLoweringTree match expression.")
    tail = "".join(buf).strip()
    if tail:
        arms.append(tail)
    return arms


def _split_if_then_else(expr: str) -> Tuple[str, str, str]:
    """Split `if <cond> then <then_expr> else <else_expr>` respecting brackets and nested `if/then/else`."""
    s = expr.strip()
    m_if = re.match(r"^if\b", s)
    if not m_if:
        _reject(f"expected `if ... then ... else ...` in ShorLoweringTree, got {s[:80]!r}.")
    assert m_if is not None

    stack: List[str] = []
    if_depth = 0
    then_pos: Optional[int] = None
    else_pos: Optional[int] = None
    i = m_if.end()
    n = len(s)
    while i < n:
        ch = s[i]
        if ch in _PAIRS:
            stack.append(_PAIRS[ch])
            i += 1
            continue
        if ch in _CLOSES:
            if not stack or stack[-1] != ch:
                _reject(f"mismatched delimiter {ch!r} in ShorLoweringTree if-expression.")
            stack.pop()
            i += 1
            continue
        if not stack and (ch.isalpha() or ch == "_"):
            j = i
            while j < n and (s[j].isalnum() or s[j] in "_'"):
                j += 1
            word = s[i:j]
            if word == "if":
                if_depth += 1
            elif word == "then":
                if if_depth == 0 and then_pos is None:
                    then_pos = i
            elif word == "else":
                if if_depth == 0:
                    if then_pos is None:
                        _reject(f"`else` before `then` in ShorLoweringTree: {s[:80]!r}.")
                    else_pos = i
                    break
                else:
                    if_depth -= 1
            i = j
            continue
        i += 1
    if stack or then_pos is None or else_pos is None:
        _reject(f"malformed `if ... then ... else ...` in ShorLoweringTree: {s[:80]!r}.")
    assert then_pos is not None and else_pos is not None
    cond = s[m_if.end():then_pos].strip()
    then_expr = s[then_pos + len("then"):else_pos].strip()
    else_expr = s[else_pos + len("else"):].strip()
    if not cond or not then_expr or not else_expr:
        _reject(f"incomplete `if ... then ... else ...` in ShorLoweringTree: {s[:80]!r}.")
    return cond, then_expr, else_expr


def _eval_index_cond(cond: str, var_name: str, idx: int) -> bool:
    """Evaluate canonical `Fin m` index guard on `idx`, e.g. `i.val = 1`, `i.1 = 2`, etc."""
    c = _unwrap_parens(cond)
    # Support simple disjunction `A || B` or `A ∨ B`
    for sep in ("||", "∨"):
        pos = _find_top_level_token(c, sep)
        if pos != -1:
            return _eval_index_cond(c[:pos], var_name, idx) or _eval_index_cond(c[pos + len(sep):], var_name, idx)
    for sep in ("&&", "∧"):
        pos = _find_top_level_token(c, sep)
        if pos != -1:
            return _eval_index_cond(c[:pos], var_name, idx) and _eval_index_cond(c[pos + len(sep):], var_name, idx)

    var_pat = rf"{re.escape(var_name)}\.(?:val|1)"
    op_pat = r"(==|=|!=|≠|<=|≤|>=|≥|<|>)"
    m_lr = re.fullmatch(rf"{var_pat}\s*{op_pat}\s*([0-9]+)", c)
    m_rl = re.fullmatch(rf"([0-9]+)\s*{op_pat}\s*{var_pat}", c)
    if m_lr:
        lhs, op, rhs = idx, m_lr.group(1), int(m_lr.group(2))
    elif m_rl:
        lhs, op, rhs = int(m_rl.group(1)), m_rl.group(2), idx
    else:
        _reject(f"unsupported ShorLoweringTree `if` condition {cond!r}.")
        raise AssertionError("unreachable")

    if op in ("=", "=="):
        return lhs == rhs
    if op in ("!=", "≠"):
        return lhs != rhs
    if op == "<":
        return lhs < rhs
    if op in ("<=", "≤"):
        return lhs <= rhs
    if op == ">":
        return lhs > rhs
    if op in (">=", "≥"):
        return lhs >= rhs
    _reject(f"unsupported operator {op!r} in ShorLoweringTree condition.")
    raise AssertionError("unreachable")


def _eval_tree_lambda_body(body: str, var_name: str, m_cnt: int) -> List[str]:
    """Evaluate a canonical child-functor body `body` over `idx in 0..m_cnt-1` -> list of child exprs."""
    b = _unwrap_parens(body)

    # Case 1: `match <var>.1 with ...` or `match <var>.val with ...`
    m_match = re.match(rf"^match\s+{re.escape(var_name)}\.(?:1|val)\s+with\b([\s\S]*)$", b)
    if m_match:
        arms_raw = _split_match_arms(m_match.group(1))
        if not arms_raw:
            _reject(f"empty `match` in ShorLoweringTree: {b[:80]!r}.")
        arms: List[Tuple[Optional[int], str]] = []
        for arm in arms_raw:
            arrow = _find_top_level_token(arm, "=>")
            if arrow == -1:
                _reject(f"malformed `match` arm {arm[:60]!r} (missing `=>`).")
            pat = arm[:arrow].strip()
            rhs = arm[arrow + 2:].strip()
            if not rhs:
                _reject(f"empty RHS in `match` arm {arm[:60]!r}.")
            if pat == "_":
                arms.append((None, rhs))
            elif re.fullmatch(r"[0-9]+", pat):
                arms.append((int(pat), rhs))
            else:
                _reject(f"unsupported `match` pattern {pat!r} in ShorLoweringTree.")
        resolved: List[str] = []
        for idx in range(m_cnt):
            chosen: Optional[str] = None
            for pat_val, rhs in arms:
                if pat_val is None or pat_val == idx:
                    chosen = rhs
                    break
            if chosen is None:
                _reject(f"non-exhaustive `match` in ShorLoweringTree: index {idx} of {m_cnt} unmatched.")
            assert chosen is not None
            resolved.append(chosen)
        return resolved

    # Case 2: `if <cond> then <then_expr> else <else_expr>` (supports chained `else if`)
    if re.match(r"^if\b", b):
        def eval_if_for(expr_s: str, idx: int) -> str:
            e = _unwrap_parens(expr_s)
            if re.match(r"^if\b", e):
                cond, then_e, else_e = _split_if_then_else(e)
                return eval_if_for(then_e if _eval_index_cond(cond, var_name, idx) else else_e, idx)
            return e

        return [eval_if_for(b, idx) for idx in range(m_cnt)]

    # Case 3: constant lambda (e.g. `fun _ => .leaf` or `fun i => sub0`)
    if var_name == "_" or not re.search(rf"(?<![A-Za-z0-9_']){re.escape(var_name)}(?![A-Za-z0-9_'])", b):
        return [b] * m_cnt

    _reject(f"unsupported ShorLoweringTree lambda body: {b[:80]!r}.")
    raise AssertionError("unreachable")


def _parse_tree_expr(
    expr: str,
    num_bands: int,
    band_ks: List[int],
    tree_defs: Optional[Dict[str, str]] = None,
    _visiting: Optional[Set[str]] = None,
    _memo: Optional[Dict[str, List[int]]] = None,
) -> List[int]:
    """Parse canonical `ShorLoweringTree` literal/functor into flat integer wire list."""
    defs = tree_defs or {}
    visiting = _visiting if _visiting is not None else set()
    memo = _memo if _memo is not None else {}

    s = _unwrap_parens(expr)
    if s in (".leaf", "ShorLoweringTree.leaf", "Shor.ShorLoweringTree.leaf"):
        return [0]
    if s in (".bands", "ShorLoweringTree.bands", "Shor.ShorLoweringTree.bands"):
        return [1]
    if re.fullmatch(r"[A-Za-z_][A-Za-z0-9_']*", s):
        if s in memo:
            return list(memo[s])
        if s not in defs:
            _reject(f"unknown ShorLoweringTree reference {s!r}.")
        if s in visiting:
            _reject(f"cyclic ShorLoweringTree definition `{s}`.")
        visiting.add(s)
        try:
            res = _parse_tree_expr(defs[s], num_bands, band_ks, defs, visiting, memo)
        finally:
            visiting.remove(s)
        memo[s] = res
        return list(res)

    m_node = re.match(r"^(?:(?:Shor\.)?ShorLoweringTree)?\.node\s+([0-9]+)\s+([0-9]+)\s+([\s\S]+)$", s)
    if not m_node:
        _reject(f"unrecognised ShorLoweringTree expression: {s[:80]!r}.")
    assert m_node is not None
    b_idx = int(m_node.group(1))
    m_cnt = int(m_node.group(2))
    children_arg = _unwrap_parens(m_node.group(3))

    if b_idx < 0 or b_idx >= num_bands:
        _reject(f"tree node references band {b_idx}, out of range 0..{num_bands - 1}.")
    expected_children = 2 * band_ks[b_idx] - 1
    if m_cnt != expected_children:
        _reject(f"tree node for band {b_idx} (k={band_ks[b_idx]}) declares {m_cnt} children, expected {expected_children}.")

    children_exprs: List[str]
    if children_arg.startswith("!["):
        end_idx = _find_matching(children_arg, 1, "[", "]")
        if end_idx != len(children_arg) - 1:
            _reject(f"unexpected trailing tokens after `![...]` vector literal: {children_arg[end_idx + 1:][:60]!r}.")
        children_exprs = _split_top_level(children_arg[2:end_idx], ",")
        if len(children_exprs) != m_cnt:
            _reject(f"tree node declares {m_cnt} children but provides {len(children_exprs)}.")
    else:
        m_fun = re.match(r"^fun\s+([A-Za-z_][A-Za-z0-9_']*)\s*(?::[^=>]+?)?=>\s*([\s\S]+)$", children_arg)
        if not m_fun:
            _reject(f"unrecognised ShorLoweringTree children expression: {children_arg[:80]!r}.")
        assert m_fun is not None
        var_name = m_fun.group(1)
        fun_body = m_fun.group(2).strip()
        children_exprs = _eval_tree_lambda_body(fun_body, var_name, m_cnt)

    out = [2, b_idx, m_cnt]
    # Cache identical child expression strings within the same node (common in `fun _ => ...` and `match`)
    local_cache: Dict[str, List[int]] = {}
    for child in children_exprs:
        encoded = local_cache.get(child)
        if encoded is None:
            encoded = _parse_tree_expr(child, num_bands, band_ks, defs, visiting, memo)
            local_cache[child] = encoded
        out.extend(encoded)
    return out


# ---------------------------------------------------------------- selector parsers
def _canonical_ceiling(units: int, scale: int) -> str:
    while scale > 0 and units != 0 and units % 10 == 0:
        units //= 10
        scale -= 1
    return f"{units}e-{scale}"


def _parse_error_ceiling(expr: str) -> str:
    """Parse `⟨units, scale, ...⟩` (arbitrary precision, including 28+ digit numerators) into `<u_canon>e-<s_canon>`."""
    m = re.search(r"⟨\s*([0-9]+)\s*,\s*([0-9]+)\b", expr)
    if not m:
        _reject(f"cannot parse ErrorCeiling literal {expr!r}.")
    assert m is not None
    return _canonical_ceiling(int(m.group(1)), int(m.group(2)))


def _parse_qft_choice(expr: str) -> Optional[Dict[str, Any]]:
    s = expr.strip()
    if s == "none":
        return None
    m_some = re.match(r"^some\s+([\s\S]+)$", s)
    if not m_some:
        _reject(f"unrecognised QFT family option {expr!r}.")
    assert m_some is not None
    inner = _unwrap_parens(m_some.group(1))
    if not (inner.startswith("⟨") and inner.endswith("⟩")):
        _reject(f"expected `⟨backend, target⟩` in QFT choice, got {expr!r}.")
    parts = _split_top_level(inner[1:-1], ",")
    if len(parts) != 2:
        _reject(f"expected 2 fields in QFT choice, got {expr!r}.")
    backend_raw = parts[0].strip()
    target_raw = parts[1].strip()
    if backend_raw.endswith(".rossSelinger"):
        backend = "ross_selinger"
    elif backend_raw.endswith(".catalytic"):
        backend = "catalytic"
    else:
        _reject(f"unsupported QFT backend {backend_raw!r}.")
        raise AssertionError("unreachable")
    if target_raw.endswith(".exact"):
        return {"backend": backend, "target": "exact"}
    if ".approximate" in target_raw:
        return {"backend": backend, "target": "approximate", "max_error": _parse_error_ceiling(target_raw)}
    _reject(f"unsupported QFT target {target_raw!r}.")
    raise AssertionError("unreachable")


def _parse_rotation_backend(expr: str) -> Optional[str]:
    s = expr.strip()
    if s == "none":
        return None
    m = re.fullmatch(r"some\s+(?:(?:Shor\.)?RotationBackend)?\.([A-Za-z0-9_]+)", s)
    if not m or m.group(1) not in _SYNTH_METHOD_MAP:
        _reject(f"unsupported rotation backend {expr!r}.")
    assert m is not None
    return _SYNTH_METHOD_MAP[m.group(1)]


def _parse_step_choice(expr: str) -> Optional[Dict[str, Any]]:
    s = expr.strip()
    if s == "none":
        return None
    m_some = re.match(r"^some\s+([\s\S]+)$", s)
    if not m_some:
        _reject(f"unsupported phase-product step choice {expr!r}.")
    assert m_some is not None
    inner = _unwrap_parens(m_some.group(1))

    m_meth = re.fullmatch(r"(?:(?:Shor\.)?PhaseBackend)?\.([A-Za-z0-9_]+)", inner)
    if m_meth and m_meth.group(1) in _SYNTH_METHOD_MAP:
        method = _SYNTH_METHOD_MAP[m_meth.group(1)]
        return None if method == "ross_selinger" else {"backend": method}

    if re.match(r"^(?:(?:Shor\.)?PhaseBackend)?\.catalytic\b", inner):
        out: Dict[str, Any] = {"backend": "catalytic", "max_error": _parse_error_ceiling(inner)}
        m_bits = re.search(r"⟩\s*\(\s*some\s+([0-9]+)\s*\)", inner)
        if m_bits:
            out["max_leaf_bits"] = int(m_bits.group(1))
        return out

    m_kick = re.match(r"^(?:(?:Shor\.)?PhaseBackend)?\.selectiveKick\b([\s\S]*)$", inner)
    if m_kick:
        rest = m_kick.group(1).strip()
        bits = 32  # policy_source.KICK_DEFAULT_BITS
        if not rest:
            pass
        elif re.fullmatch(r"[0-9]+", rest):
            bits = int(rest)
        elif rest.startswith("{"):
            kfields = _parse_where_fields(rest)
            for kname, kval in kfields.items():
                if kname == "maxGradientBits":
                    bits = _parse_int_atom(kval)
                elif kname == "shell":
                    if not re.fullmatch(r"(?:(?:Shor\.)?KickShell)?\.signedProduct", kval.strip()):
                        _reject(f"unsupported selectiveKick shell {kval!r}.")
                else:
                    _reject(f"unsupported selectiveKick field {kname!r}.")
        else:
            _reject(f"unsupported selectiveKick argument {rest!r}.")
        if not (4 <= bits <= 32):
            _reject(f"selectiveKick maxGradientBits={bits} out of range 4..32.")
        return {"backend": "selective_kick", "max_gradient_bits": bits}

    _reject(f"unsupported phase-product step backend {expr!r}.")
    raise AssertionError("unreachable")


def _parse_full_run_design(rhs: str) -> Dict[str, Any]:
    fields = _parse_where_fields(rhs)
    qft: Dict[str, Any] = {}
    phase_product: Dict[str, Any] = {}
    synthesis: Dict[str, Any] = {}

    for key, val in fields.items():
        if key in ("data", "work", "scratch", "exponent", "comparator"):
            choice = _parse_qft_choice(val)
            if choice is not None:
                qft.setdefault(key, {}).update(choice)
        elif key.endswith("Rotations") and key[:-len("Rotations")] in ("data", "work", "scratch", "exponent", "comparator"):
            fam = key[:-len("Rotations")]
            meth = _parse_rotation_backend(val)
            if meth is not None and meth != "ross_selinger":
                qft.setdefault(fam, {})["rotation_backend"] = meth
        elif key == "synthesis":
            meth = _parse_rotation_backend(val)
            if meth is not None and meth != "ross_selinger":
                synthesis["global"] = meth
        elif key in ("step1", "step2", "step4", "step5"):
            st = _parse_step_choice(val)
            if st is not None:
                phase_product[key] = st
        else:
            _reject(f"unsupported submittedFullRunDesign field {key!r}.")

    design: Dict[str, Any] = {"schema": "forshor.design-local/v1", "qft": qft}
    if phase_product:
        design["phase_product"] = phase_product
    if synthesis:
        design["synthesis"] = synthesis
    return {"schema": "forshor.full-run-selection/v1", "design": design}


def _parse_hybrid_approx_ct(rhs: str) -> Optional[Dict[str, Any]]:
    fields = _parse_where_fields(rhs)
    out: Dict[str, Any] = {"schema": "forshor.hybrid-approx-ct/v2"}
    for slot, val in fields.items():
        s = val.strip()
        if s == "none":
            continue
        if slot in ("wide", "carry", "accum", "low"):
            m = re.fullmatch(r"some\s+([0-9]+)", s)
            if not m:
                _reject(f"unsupported submittedHybridApproxCT value {val!r} for slot {slot!r}.")
            assert m is not None
            out[slot] = {"cut": "truncated", "t": int(m.group(1))}
        elif slot in ("t1", "t2", "t5"):
            m_some = re.match(r"^some\s+([\s\S]+)$", s)
            if not m_some:
                _reject(f"unsupported submittedHybridApproxCT value {val!r} for slot {slot!r}.")
            inner = _unwrap_parens(m_some.group(1))
            m_cut = re.fullmatch(r"(?:(?:_root_\.)?(?:Shor\.)?HybridCut)?\.(truncated|leadingBit|classic)\s+([0-9]+)", inner)
            if not m_cut:
                _reject(f"unsupported submittedHybridApproxCT cut {val!r} for slot {slot!r}.")
            assert m_cut is not None
            kind, param = m_cut.group(1), int(m_cut.group(2))
            if kind == "truncated":
                out[slot] = {"cut": "truncated", "t": param}
            elif kind == "leadingBit":
                out[slot] = {"cut": "leading_bit", "t": param}
            else:
                out[slot] = {"cut": "classic", "m": param}
        else:
            _reject(f"unsupported submittedHybridApproxCT slot {slot!r}.")
    return out if len(out) > 1 else None


def _parse_aqft_driver(rhs: str) -> Optional[Dict[str, Any]]:
    fields = _parse_where_fields(rhs)
    out: Dict[str, Any] = {"schema": "forshor.aqft-driver/v1"}
    for role, val in fields.items():
        if role not in ("work", "dataCarry", "scratch"):
            _reject(f"unsupported submittedAqftDriver role {role!r}.")
        s = val.strip()
        if s.endswith(".exact"):
            continue
        m_cl = re.search(r"\.classic\s+([0-9]+)", s)
        if m_cl:
            out[role] = {"choice": "classic", "m": int(m_cl.group(1))}
            continue
        m_ct = re.search(r"\.(directCT|arithmeticCT)\s+([0-9]+)", s)
        if m_ct:
            out[role] = {"choice": m_ct.group(1), "t": int(m_ct.group(2))}
            continue
        _reject(f"unsupported submittedAqftDriver choice {val!r} for role {role!r}.")
    return out if len(out) > 1 else None


def _encode_leaf_info(leaf_info: Any) -> Dict[str, Any]:
    """Convert `policy_source.declared_leaf(...)` dict into canonical `forshor.phase-leaf/v1` JSON."""
    if not isinstance(leaf_info, dict) or "form" not in leaf_info:
        _reject(f"unsupported submittedPhaseLeaf descriptor {leaf_info!r}.")
    form = leaf_info["form"]
    if form == "signed_product":
        return {"schema": "forshor.phase-leaf/v1", "form": "signed_product"}
    if form == "uniform":
        return {"schema": "forshor.phase-leaf/v1", "form": "uniform"}
    if form == "rotations":
        method = leaf_info.get("method")
        if method not in ("fallback", "mixed_fallback", "direct"):
            _reject(f"unsupported submittedPhaseLeaf rotations method {method!r}.")
        return {
            "schema": "forshor.phase-leaf/v1",
            "form": "rotations",
            "method": method,
        }
    if form == "cma":
        out: Dict[str, Any] = {
            "schema": "forshor.phase-leaf/v1",
            "form": "cma",
            "max_error": _canonical_ceiling(int(leaf_info["units"]), int(leaf_info["scale"])),
        }
        if leaf_info.get("maxLeafBits") is not None:
            out["max_leaf_bits"] = int(leaf_info["maxLeafBits"])
        rest = leaf_info.get("rest")
        if rest and rest != "ross_selinger":
            out["rest"] = rest
        return out
    _reject(f"unsupported submittedPhaseLeaf form {form!r}.")
    raise AssertionError("unreachable")


_OUTSIDE_NS_ALLOWED_RE = re.compile(
    r"^(?:import[ \t]+[A-Za-z0-9_.]+|open[ \t]+(?:scoped[ \t]+)?[A-Za-z0-9_. \t]+)$"
)
_OUTSIDE_FORBIDDEN_KW_RE = re.compile(
    r"\b(?:def|abbrev|theorem|lemma|structure|inductive|class|instance|namespace|end|where|variable|section|set_option)\b"
)

_CANONICAL_POLICY_AND_SELECTOR_TYPES = frozenset({
    "ShorPolicySubmission",
    "Shor.ShorPolicySubmission",
    "ShorTreeSubmission",
    "Shor.ShorTreeSubmission",
    "PTP.PTPPolicy",
    "Shor.PTP.PTPPolicy",
    "PTPPolicy",
    "Shor.SubmissionDesign",
    "SubmissionDesign",
    "Shor.FullRunDesign",
    "FullRunDesign",
    "Shor.ComparatorChoice",
    "ComparatorChoice",
    "Shor.HybridStep3",
    "HybridStep3",
    "Shor.HybridApproxCT",
    "HybridApproxCT",
    "Shor.ScaledCatalyticRoute",
    "ScaledCatalyticRoute",
    "Shor.PhaseLeaf",
    "PhaseLeaf",
    "Shor.PrimitiveSynthesis",
    "PrimitiveSynthesis",
    "Shor.AqftDriver",
    "AqftDriver",
    "Shor.OverflowMode",
    "OverflowMode",
})


def _extract_namespace_body(stripped: str, ns_name: str) -> str:
    m_start = re.search(rf"^[^\S\n]*namespace[ \t]+{re.escape(ns_name)}[ \t]*$", stripped, re.M)
    if not m_start:
        _reject(f"missing `namespace {ns_name}` declaration.")
    assert m_start is not None
    before = stripped[: m_start.start()]
    after = stripped[m_start.end():]
    m_end = re.search(rf"^[^\S\n]*end[ \t]+{re.escape(ns_name)}[ \t]*$", after, re.M)
    if not m_end:
        _reject(f"missing closing `end {ns_name}` declaration.")
    assert m_end is not None
    body = after[: m_end.start()]
    tail = after[m_end.end():]
    for region_label, region in (("before namespace", before), ("after end", tail)):
        for raw_line in region.splitlines():
            s = raw_line.strip()
            if not s:
                continue
            if not _OUTSIDE_NS_ALLOWED_RE.fullmatch(s) or _OUTSIDE_FORBIDDEN_KW_RE.search(s):
                _reject(
                    f"unexpected top-level Lean construct {region_label} `{ns_name}`: `{s[:80]}`; "
                    "only `import`, `open`, comments, and whitespace are permitted outside the policy namespace."
                )
    return body


# ---------------------------------------------------------------- top-level translator
def translate_lean_source(source: str) -> Dict[str, Any]:
    """Lexically translate a canonical `Policy.lean` source into `ForShor-Rust` JSON without invoking Lean."""
    if not isinstance(source, str) or not source.strip():
        _reject("empty Policy.lean file.")
    raw_bytes = source.encode("utf-8")
    if len(raw_bytes) > policy_source.MAX_BYTES:
        _reject(f"Policy.lean is {len(raw_bytes):,} bytes; limit is {policy_source.MAX_BYTES:,} bytes.")

    # Normalize CRLF/CR and strip nested Lean block comments & trailing `--` comments BEFORE any scanning.
    normalized = source.replace("\r\n", "\n").replace("\r", "\n")
    stripped = strip_lean_comments(normalized)

    # Refuse windowed submissions on the legacy Policy.lean bridge (distinct track).
    if "WindowedSubmission" in stripped and policy_source._WINDOW_NAMESPACE.search(stripped) is not None:
        _reject("WindowedSubmission files are not translated by the legacy Policy.lean bridge.")

    # Refuse globally forbidden Lean helper tactics / metaprogramming BEFORE parsing.
    for pat, label in _FORBIDDEN_CONSTRUCTS:
        m = pat.search(stripped)
        if m:
            line_no = stripped.count("\n", 0, m.start()) + 1
            _reject(
                f"line {line_no}: non-canonical Lean construct `{m.group(0).strip()}` ({label}) "
                "is not supported by the zero-Lean --legacy-compat bridge."
            )

    boards = set(policy_source._BOARD_NAMESPACE.findall(stripped))
    if len(boards) != 1:
        _reject(
            f"expected exactly one policy namespace (PolicySubmission, PTPPolicySubmission, or TreePolicySubmission), "
            f"found {sorted(boards) if boards else 'none'}."
        )
    ns_name = next(iter(boards))
    is_ptp = ns_name == "PTPPolicySubmission"
    is_tree = ns_name == "TreePolicySubmission"

    # Reuse `scripts/ci/policy_source.py` recognizers across ALL selectors (strictly on comment-stripped text!).
    try:
        readout = policy_source.declared_readout(stripped) if "submittedDesign" in stripped else "coherent"
        comparator = policy_source.check_comparator_selector(stripped)
        leaf_info = policy_source.check_leaf_selector(stripped)
        has_full_run = policy_source.check_full_run_selector(stripped)
        full_prim = policy_source.declared_full_board_primitive(stripped) if "submittedPrimitive" in stripped else None
        has_aqft = policy_source.check_aqft_selector(stripped)
        sliced = policy_source.check_sliced_selector(stripped)
        overflow = policy_source.check_overflow_selector(stripped)
        pp_entry = policy_source.check_pp_entry_selector(stripped)
        policy_source.check_optin_pinned(stripped)   # the pinned ForShor's refusals, in its words (`OPTIN_LIFTED_AT_PIN`)
    except ValueError as err:
        _reject(str(err))
        raise AssertionError("unreachable")

    ns_body = _extract_namespace_body(stripped, ns_name)
    decls = _extract_declarations(ns_body)

    ints: Dict[str, int] = {}
    pts_map: Dict[str, List[List[Any]]] = {}
    ops_map: Dict[str, List[List[int]]] = {}
    setups: Dict[str, Dict[str, Any]] = {}
    tree_defs: Dict[str, str] = {}
    decls_by_name: Dict[str, Tuple[str, str, str]] = {}
    seen_def_names: Set[str] = set()

    for kind, name, type_sig, rhs in decls:
        if kind in ("def", "abbrev"):
            if name in seen_def_names:
                _reject(f"duplicate declaration `{name}` in namespace `{ns_name}`.")
            seen_def_names.add(name)
        decls_by_name[name] = (kind, type_sig, rhs)
        norm_type = type_sig.removeprefix("_root_.")
        is_tree_def = is_tree and kind in ("def", "abbrev") and norm_type in ("ShorLoweringTree", "Shor.ShorLoweringTree")

        # Control-flow keywords (`fun`, `match`, `if`, `else`, `then`) are forbidden everywhere
        # EXCEPT inside canonical `ShorLoweringTree` declarations (where `_parse_tree_expr` validates them).
        if not is_tree_def:
            m_ctl = _TREE_ONLY_CONTROL_RE.search(rhs)
            if m_ctl:
                _reject(
                    f"declaration `{name}` contains non-canonical control-flow construct `{m_ctl.group(0)}`; "
                    "only canonical ShorLoweringTree child functors are supported in --legacy-compat."
                )

        if kind in ("theorem", "lemma"):
            proof_norm = " ".join(rhs.split())
            if not re.search(r"(?::=\s*rfl|by\s+decide(?:\s*\+\s*kernel)?)$", proof_norm):
                _reject(
                    f"theorem `{name}` uses non-canonical Lean proof tactic `{proof_norm[:80]}`; "
                    "only `rfl`, `by decide`, and `by decide +kernel` are accepted in --legacy-compat."
                )
            continue

        if is_tree_def:
            tree_defs[name] = rhs
        elif re.fullmatch(r"(?:ℕ|Nat)", norm_type):
            ints[name] = _parse_int_atom(rhs)
        elif norm_type in ("List Point", "List Shor.Point"):
            pts_map[name] = [_parse_point_literal(item) for item in _parse_list_literal(rhs)]
        elif re.match(r"^(?:Shor\.Operations\.|Operations\.)?Prog\b", norm_type):
            ops_map[name] = [_parse_op_literal(item) for item in _parse_list_literal(rhs)]
        elif norm_type in ("ShorLoweringSetup", "Shor.ShorLoweringSetup"):
            fields = _parse_where_fields(rhs)
            setups[name] = {"kind": "pp", "fields": fields}
        elif norm_type in ("PTP.PTPTable", "Shor.PTP.PTPTable", "PTPTable"):
            s = rhs.strip()
            if s.startswith("⟨") and s.endswith("⟩"):
                tup = _split_top_level(s[1:-1], ",")
                if len(tup) != 3:
                    _reject(f"PTPTable `{name}` tuple must have 3 elements ⟨k, pts, ops⟩.")
                setups[name] = {"kind": "ptp", "fields": {"k": tup[0], "pts": tup[1], "ops": tup[2]}}
            else:
                setups[name] = {"kind": "ptp", "fields": _parse_where_fields(rhs)}
        elif norm_type in _CANONICAL_POLICY_AND_SELECTOR_TYPES:
            pass
        elif norm_type == "Bool" and name == "slicedAdd":
            pass
        elif norm_type == "String" and name == "phaseProductEntry":
            pass
        else:
            _reject(
                f"unrecognized declaration `{name} : {type_sig}` in namespace `{ns_name}`; "
                "only canonical policy table, tree, and selector declarations are supported in --legacy-compat."
            )

    def resolve_k(expr: str) -> int:
        s = expr.strip()
        if s in ints:
            return ints[s]
        return _parse_int_atom(s)

    def resolve_pts(expr: str) -> List[List[Any]]:
        s = expr.strip()
        if s in pts_map:
            return pts_map[s]
        return [_parse_point_literal(item) for item in _parse_list_literal(s)]

    def resolve_ops(expr: str) -> List[List[int]]:
        s = expr.strip()
        if s in ops_map:
            return ops_map[s]
        return [_parse_op_literal(item) for item in _parse_list_literal(s)]

    # Locate policy / bands record.
    if is_tree:
        if "policy" not in decls_by_name:
            _reject("TreePolicySubmission missing `def policy : ShorTreeSubmission`.")
        policy_fields = _parse_where_fields(decls_by_name["policy"][2])
        bands_ref = policy_fields.get("bands", "").strip()
        tree_ref = policy_fields.get("tree", "").strip()
        if not bands_ref or not tree_ref:
            _reject("ShorTreeSubmission `policy` must specify both `bands` and `tree`.")
        if bands_ref in decls_by_name:
            bands_record = _parse_where_fields(decls_by_name[bands_ref][2])
        else:
            bands_record = _parse_where_fields(bands_ref)
    else:
        if "policy" not in decls_by_name:
            _reject(f"{ns_name} missing `def policy`.")
        bands_record = _parse_where_fields(decls_by_name["policy"][2])
        tree_ref = ""

    raw_band_pairs = _parse_list_literal(bands_record.get("bands", ""))
    if not raw_band_pairs:
        _reject("`policy.bands` must be a non-empty list.")

    compiled_bands: List[Dict[str, Any]] = []
    prev_threshold: Optional[int] = None
    for pair_str in raw_band_pairs:
        s = pair_str.strip()
        if (s.startswith("(") and s.endswith(")")) or (s.startswith("⟨") and s.endswith("⟩")):
            inner = s[1:-1].strip()
        else:
            _reject(f"expected `(threshold, band)` or `⟨threshold, tbl⟩` pair, got {pair_str!r}.")
            raise AssertionError("unreachable")
        pair_items = _split_top_level(inner, ",")
        if len(pair_items) != 2:
            _reject(f"band pair must have 2 elements, got {pair_str!r}.")
        threshold = resolve_k(pair_items[0])
        if prev_threshold is not None and threshold >= prev_threshold:
            _reject(f"band thresholds must strictly decrease ({threshold} after {prev_threshold}).")
        prev_threshold = threshold
        setup_name = pair_items[1].strip()
        if setup_name not in setups:
            _reject(f"band reference `{setup_name}` is not a canonical ShorLoweringSetup / PTPTable definition.")
        fdict = setups[setup_name]["fields"]
        k_val = resolve_k(fdict["k"])
        if k_val < 2 or k_val > 8:
            _reject(f"band arity k={k_val} out of supported range 2..8.")
        pts_val = resolve_pts(fdict["pts"])
        ops_val = resolve_ops(fdict["ops"])
        compiled_bands.append({
            "threshold": threshold,
            "k": k_val,
            "points": pts_val,
            "ops": ops_val,
        })

    negation_raw = bands_record.get("negation", ".oneQubit").strip()
    if negation_raw in (".oneQubit", "NegationMethod.oneQubit", "Shor.NegationMethod.oneQubit"):
        scratch_negation = False
    elif negation_raw in (".scratch", "NegationMethod.scratch", "Shor.NegationMethod.scratch"):
        scratch_negation = True
    else:
        _reject(f"unsupported negation mode {negation_raw!r}.")
        raise AssertionError("unreachable")

    request: Dict[str, Any] = {
        "mode": "PhaseTripleProduct" if is_ptp else "PhaseProduct",
        "bands": compiled_bands,
        "exact_widths": True,
        "scratch_negation": scratch_negation,
        "overflow": overflow if overflow == "shave" else "grow",
    }
    if sliced:
        request["sliced_add"] = True

    if is_tree:
        tree_expr = tree_defs[tree_ref] if tree_ref in tree_defs else (
            decls_by_name[tree_ref][2] if tree_ref in decls_by_name else tree_ref
        )
        request["tree"] = _parse_tree_expr(
            tree_expr,
            len(compiled_bands),
            [b["k"] for b in compiled_bands],
            tree_defs=tree_defs,
        )

    submitted: Dict[str, Any] = {}
    if readout == "semiclassical":
        submitted["submitted_readout"] = "semiclassical"
    if comparator:
        submitted["submitted_comparator"] = "HRS-PP-hybrid"
        if "submittedHybridStep3" in decls_by_name:
            step3_rhs = decls_by_name["submittedHybridStep3"][2].strip()
            if re.search(r"(?:(?:_root_\.)?(?:Shor\.)?HybridStep3)?\.flagCarry\b", step3_rhs):
                submitted["submitted_hybrid_step3"] = "flag_carry"
            elif not re.search(r"(?:(?:_root_\.)?(?:Shor\.)?HybridStep3)?\.borrowedHelper\b", step3_rhs):
                _reject(f"unsupported submittedHybridStep3 value {step3_rhs!r}.")
        if "submittedHybridApproxCT" in decls_by_name:
            ct_obj = _parse_hybrid_approx_ct(decls_by_name["submittedHybridApproxCT"][2])
            if ct_obj is not None:
                submitted["submitted_hybrid_approx_ct"] = ct_obj
        if "submittedScaledCatalyticRoute" in decls_by_name:
            rt_rhs = decls_by_name["submittedScaledCatalyticRoute"][2].strip()
            m_rt = re.search(r"\.([A-Za-z0-9_]+)\b", rt_rhs)
            if not m_rt or m_rt.group(1) not in _SCALED_ROUTE_MAP:
                _reject(f"unsupported submittedScaledCatalyticRoute value {rt_rhs!r}.")
            assert m_rt is not None
            mapped_rt = _SCALED_ROUTE_MAP[m_rt.group(1)]
            if mapped_rt is not None:
                submitted["submitted_scaled_catalytic_route"] = mapped_rt

    if has_full_run and "submittedFullRunDesign" in decls_by_name:
        submitted["submitted_full_run"] = _parse_full_run_design(decls_by_name["submittedFullRunDesign"][2])

    if leaf_info is not None:
        submitted["submitted_phase_leaf"] = _encode_leaf_info(leaf_info)

    if full_prim is not None:
        if full_prim == "catalyticB2":
            submitted["submitted_primitive"] = {
                "schema": "forshor.primitive-selection/v1",
                "backend": "catalytic-b2",
                "scope": "ptp" if is_ptp else "pp",
            }
        elif full_prim == "adaptiveB3":
            # adaptive-b3 ranks wherever ForShor-Rust builds a circuit for it: its T is the pinned atlas's expected
            # count, rounded up once, and the row says so (`T_kind: "expected"`).
            submitted["submitted_primitive"] = {
                "schema": "forshor.primitive-selection/v1",
                "backend": "adaptive-b3",
                "scope": "ptp" if is_ptp else "pp",
            }

    if has_aqft and "submittedAqftDriver" in decls_by_name:
        aqft_obj = _parse_aqft_driver(decls_by_name["submittedAqftDriver"][2])
        if aqft_obj is not None:
            submitted["submitted_aqft_driver"] = aqft_obj

    has_order_finding_design = (
        readout == "semiclassical"
        or comparator
        or has_full_run
        or has_aqft
        or (pp_entry is not None)
    )
    if is_ptp:
        board = "ptp"
    elif has_order_finding_design:
        board = "full"
    else:
        board = "pp"

    out: Dict[str, Any] = {
        "schema": SUBMISSION_SCHEMA,
        "board": board,
        "request": request,
        "submitted": submitted,
        "legacyCompat": {
            "sourceFormat": "Policy.lean",
            "leanSha256": hashlib.sha256(raw_bytes).hexdigest(),
            "namespace": ns_name,
        },
    }
    if pp_entry is not None:
        out["phaseProductEntry"] = pp_entry
    return out


def translate_lean_file(path: Path) -> Dict[str, Any]:
    raw = Path(path).read_bytes()
    if len(raw) > policy_source.MAX_BYTES:
        _reject(f"{path.name} is {len(raw):,} bytes; limit is {policy_source.MAX_BYTES:,} bytes.")
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as err:
        _reject(f"{path.name} is not valid UTF-8 (offset {err.start}).")
        raise AssertionError("unreachable")
    return translate_lean_source(text)


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("policy_lean", type=Path, help="Path to TableGeneration/Submission/Policy.lean")
    ap.add_argument("--out", type=Path, default=None, help="Output JSON path (stdout if omitted)")
    args = ap.parse_args(argv)
    try:
        doc = translate_lean_file(args.policy_lean)
    except LegacyBridgeRejected as err:
        print(str(err), file=sys.stderr)
        return 1
    rendered = json.dumps(doc, indent=2, sort_keys=True) + "\n"
    if args.out is not None:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(rendered, encoding="utf-8")
    else:
        sys.stdout.write(rendered)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
