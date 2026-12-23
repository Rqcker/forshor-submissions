"""Trust wording of Table 13 as data, and the checks that keep it exact (rule-freeing workstream WS-V, stage S0).
Standard library only.

Table 13 of `evaluation/starter/pack/AGENT_RULES.md` ("Trust words", RULE-164/165) fixes, per option class, the words an agent
may say about a priced result. This module freezes the exact strings of that table at the base commit
(`freeing_data/trust_table13.json`, written by `record`) and checks four things against them:

  1. the table in the document IS the frozen data (a changed word fails until the change is deliberate);
  2. every class of option that exists today has its rows, and the strings the pack restates in `SKILL.md` are the exact ones
     (the pack is what an agent reads and repeats);
  3. `unsupported_claims`: no text says "proved in Lean" of anything but the exact strings (priced is not proved);
  4. the structured trust that every priced row carries (`mapping.trust_of`) can only say what Table 13 allows.

`mutants()` yields negative controls (e.g. "priced" turned into "proved"); each one must make its check fail.
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
DATA = HERE / "freeing_data" / "trust_table13.json"
RULES = ROOT / "evaluation" / "starter" / "pack" / "AGENT_RULES.md"
SKILL = ROOT / "evaluation" / "starter" / "pack" / "SKILL.md"
LEGACY_TRUST = ROOT / "evaluation" / "starter" / "pack" / "harness" / "LEAN_CHECKS.md"
TITLE = "Trust words"
#: Table order. The count is asserted, so a row added to or dropped from the document cannot pass unnoticed.
ROW_KEYS = ("any_t", "any_q", "any_q_fallback", "pp_checked", "ptp_checked", "ptp_option_q", "full_run", "qft_design", "catalytic_step",
            "synthesis", "mixed_fallback", "tree_plain", "tree_parts", "tree_leaf", "tree_b2", "tree_sliced_q")
#: The option classes that exist today and the rows that apply to each (RULE-164, SKILL.md "Trust Wording": every row that applies).
CLASSES = {
    "pp_policy": ("any_t", "any_q", "pp_checked"),
    "ptp_policy": ("any_t", "any_q", "ptp_checked"),
    "ptp_option": ("any_t", "any_q", "ptp_checked", "ptp_option_q"),
    "full_run": ("any_t", "any_q", "full_run"),
    "qft_design": ("any_t", "any_q", "full_run", "qft_design"),
    "catalytic_step": ("any_t", "any_q", "full_run", "catalytic_step"),
    "synthesis_fallback": ("any_t", "any_q", "any_q_fallback", "full_run", "synthesis"),
    "synthesis_mixed": ("any_t", "any_q", "any_q_fallback", "full_run", "synthesis", "mixed_fallback"),
    "synthesis_direct": ("any_t", "any_q", "full_run", "synthesis"),
    "tree_plain": ("any_t", "any_q", "tree_plain"),
    "tree_with_parts": ("any_t", "any_q", "tree_parts"),
    "tree_other_leaf": ("any_t", "any_q", "tree_leaf"),
    "tree_b2_or_uniform": ("any_t", "any_q", "tree_b2"),
    "tree_sliced": ("any_t", "any_q", "tree_sliced_q"),
}
#: Rows whose cell is prose with no code-marked string, and that the pack restates word for word in `SKILL.md`: row key -> the words
#: (the cell without its leading "Say that " and its final stop).
SKILL_PROSE = {"tree_sliced_q": "the tree's Q is a priced count (the PhaseProduct board's priced Q), "
                                "not proved in Lean, and not a kernel-checked number; the tree's T is counted in Python (Qualtran)"}
#: Where SKILL.md restates a row's exact string: row key -> (bold label that opens its paragraph, index of the quoted string).
SKILL_RESTATES = {"any_t": ("Any T count", 0), "any_q": ("Any Q", 0), "pp_checked": ("PP or PTP that passed the policy check or the PhaseTripleProduct harness", 0),
                  "ptp_checked": ("PP or PTP that passed the policy check or the PhaseTripleProduct harness", 1),
                  "ptp_option_q": ("A PhaseTripleProduct policy with a leaf", 0),
                  "full_run": ("Full run that passed ForShor's check", 0), "qft_design": ("A QFT design", 0),
                  "catalytic_step": ("Catalytic phase-product steps", 0), "synthesis": ("A synthesis method", 0),
                  "mixed_fallback": ("A synthesis method", 1), "tree_plain": ("A tree that passed `./forshor check`", 0)}


def parse_table(text: str) -> list:
    """The rows of Table 13 in `AGENT_RULES.md` text: `[{key, case, say, exact}]`, `exact` the code-marked strings of the cell."""
    sys.path.insert(0, str(ROOT / "evaluation" / "starter"))
    import agent_rules_check
    rows = agent_rules_check.table_cells(text, TITLE)
    if len(rows) != len(ROW_KEYS):
        raise ValueError(f"Table 13 has {len(rows)} rows, this module knows {len(ROW_KEYS)}: add the row to ROW_KEYS and CLASSES deliberately")
    return [{"key": key, "case": case, "say": say, "exact": re.findall(r"`([^`]+)`", say) if say.startswith("`") or "`" in say else []}
            for key, (case, say) in zip(ROW_KEYS, rows)]


def frozen() -> dict:
    return json.loads(DATA.read_text())


def exact_strings(table: dict | None = None) -> dict:
    """`{row key: the exact string}` for the rows whose cell is one code-marked string (the others carry prose rules)."""
    table = table or frozen()
    return {r["key"]: r["exact"][0] for r in table["rows"] if len(r["exact"]) == 1 and r["say"].strip("`") == r["exact"][0]}


def all_exact(table: dict | None = None) -> dict:
    """`{row key: [every code-marked string of the row]}` (prose rows keep the strings they carry)."""
    table = table or frozen()
    return {r["key"]: list(r["exact"]) for r in table["rows"]}


def required(option_class: str, table: dict | None = None) -> list:
    """Every code-marked string of the rows that apply to the class."""
    strings = all_exact(table)
    return [x for k in CLASSES[option_class] for x in strings[k]]


def pack_gaps(skill_text: str, table: dict | None = None) -> set:
    """Row keys with a code-marked string that `SKILL.md` does not carry verbatim (the pack words them differently or not at all)."""
    return {k for k, v in all_exact(table).items() if any(x not in skill_text for x in v)}


def forbidden(option_class: str, table: dict | None = None) -> list:
    """The strings that belong only to rows that do NOT apply to the class: wording for one class must not carry another's."""
    strings = all_exact(table)
    own = required(option_class, table)
    others = {x for k, v in strings.items() if k not in CLASSES[option_class] for x in v}
    return sorted(x for x in others if x not in own and not any(x in o for o in own))   # not a substring of its own wording


def skill_restatements(skill_text: str) -> dict:
    """`{row key: quoted string}` as `SKILL.md` words it, read from the paragraph that opens with the row's bold label."""
    out = {}
    for key, (label, index) in SKILL_RESTATES.items():
        para = re.search(r"^\*\*" + re.escape(label) + r"[^*]*\*\*(.*?)(?=^\*\*|^## |\Z)", skill_text, re.S | re.M)
        if para is None:
            out[key] = None
            continue
        quotes = re.findall(r'"([^"]+)"', para.group(1))
        out[key] = quotes[index] if len(quotes) > index else None
    return out


def check_document(rules_text: str, table: dict | None = None) -> list:
    """Problems of `AGENT_RULES.md` text against the frozen table (empty = exact)."""
    table = table or frozen()
    try:
        now = parse_table(rules_text)
    except (ValueError, StopIteration) as e:
        return [f"Table 13 cannot be read: {e}"]
    return [f"row {a['key']} differs from the frozen wording: {a['say']!r} (frozen: {b['say']!r})" for a, b in zip(now, table["rows"])
            if (a["say"], a["case"]) != (b["say"], b["case"])]


def check_pack_restatements(skill_text: str, table: dict | None = None) -> list:
    exact = exact_strings(table)
    # a row whose cell is the string and then a sentence of prose still has one exact string, and the pack restates it
    exact.update({r["key"]: r["exact"][0] for r in (table or frozen())["rows"] if len(r["exact"]) == 1 and r["key"] in SKILL_RESTATES})
    problems = []
    for key, quoted in skill_restatements(skill_text).items():
        want = exact.get(key)
        if want is None:
            continue                    # the row is prose; no exact string to restate
        if quoted is None:
            problems.append(f"SKILL.md no longer restates {key}")
        elif quoted != want:
            problems.append(f"SKILL.md words {key} as {quoted!r}, Table 13 says {want!r}")
    table = table or frozen()
    for row in table["rows"]:
        words = SKILL_PROSE.get(row["key"])
        if words is not None and (words not in row["say"] or words not in " ".join(skill_text.split())):
            problems.append(f"SKILL.md does not carry the words of the {row['key']} row, or the row does not")
    return problems


def check_class_wording(option_class: str, text: str, table: dict | None = None) -> list:
    """`text` is the wording offered for a result of `option_class`: it must carry every exact string of the rows that apply."""
    return ([f"{option_class}: missing the exact words {w!r}" for w in required(option_class, table) if w not in text]
            + [f"{option_class}: carries the words of another class {w!r}" for w in forbidden(option_class, table) if w in text])


PROOF_WORDS = re.compile(r"\b(prov(?:e|es|ed|en|ing|ably)|proofs?|theorems?|formally verified|machine-checked|kernel-checked|kernel checked|"
                         r"kernel-proved|verified (?:in|by) Lean|certified(?: in Lean| by Lean)?|established in Lean|Lean-(?:verified|proved|checked)|"
                         r"checked by (?:Lean|the kernel)|guaranteed by (?:Lean|the kernel))\b", re.I)
PRICE_WORDS = re.compile(r"\b(T|Q)\b|qubits?|price[ds]?|pricing|cost|counts?|rotations?|Toffoli|gates?|widths?|peaks?|ancillas?", re.I)
#: In prose that describes what Lean does prove (the pack), only a price said to be proved "in Lean" is flagged.
PROSE_PROOF = re.compile(r"\b(?:prov(?:ed|en)|verified|certified|established) in Lean\b|\bLean-(?:verified|proved)\b", re.I)
NEGATION = re.compile(r"\b(not|never|no|nothing|none|neither|without|isn't|cannot|can't|doesn't|do not|does not)\b", re.I)
NEGATION_WINDOW = 8     # words before the proof word in which a negation must stand ("not proved", "not merely proved")


def _proof_words_negated(sentence: str, pattern=PROOF_WORDS) -> bool:
    """True when every proof word of the sentence has a negation word in the NEGATION_WINDOW words before it."""
    for m in pattern.finditer(sentence):
        before = sentence[:m.start()].split()[-NEGATION_WINDOW:]
        if not NEGATION.search(" ".join(before)):
            return False
    return True


def unsupported_claims(text: str, table: dict | None = None, *, strict: bool = False) -> list:
    """Sentences that say a price is proved, or proof-checked in Lean, in words that are not Table 13's. Priced is not proved:
    after the exact strings (which may say "is proved" of what Lean does prove) are removed, a sentence that is about a price
    (T, Q, qubits, cost, count, rotation, gate, width, peak) and uses a proof word must negate it, with the negation BEFORE the
    proof word (a "not merely priced" after "proved in Lean" does not rescue it). Line breaks inside a paragraph are joined.
    In prose that describes the Lean statements themselves (the pack), a sentence is only flagged when it ties the proof
    word to Lean; `strict=True` (for the wording produced for a result) flags every un-negated proof word beside a price word."""
    table = table or frozen()
    for row in table["rows"]:
        for s in row["exact"]:
            text = text.replace(s, " ")
    sentences = [re.sub(r"\s+", " ", x) for para in re.split(r"\n\s*\n", text) for x in re.split(r"(?<=[.;])\s+", para)]
    pattern = PROOF_WORDS if strict else PROSE_PROOF
    return [s.strip() for s in sentences if pattern.search(s) and PRICE_WORDS.search(s) and not _proof_words_negated(s, pattern)]


ALLOWED_TRUST = {"stoMirror": {"accepted", "none"}, "forshorPolicy": {"none", "verified", "not-verified"},
                 "cost": {"python-not-proved-in-lean"}}


def check_trust_object(trust: dict) -> list:
    """The structured `trust` of a priced row (`mapping.trust_of`): only the three keys, only the allowed values."""
    problems = []
    if set(trust) != set(ALLOWED_TRUST):
        problems.append(f"trust keys {sorted(trust)}")
    for key, allowed in ALLOWED_TRUST.items():
        if trust.get(key) not in allowed:
            problems.append(f"trust.{key} = {trust.get(key)!r} is not one of {sorted(allowed)}")
    return problems


def mutants(table: dict | None = None):
    """Negative controls: `(name, check, args)` where `check(*args)` must return problems. Each mutates ONE word."""
    table = table or frozen()
    rules, skill = RULES.read_text(), LEGACY_TRUST.read_text()
    weak = "priced, not proved in Lean"
    strong = "priced, proved in Lean"
    assert weak in rules and weak in skill
    yield "document: 'priced, not proved' -> 'priced, proved'", check_document, (rules.replace(weak, strong, 1), table)
    yield "document: PTP option row 'a priced count' -> 'a proved count'", check_document, (rules.replace("(none for the sliced adder), a priced count", "(none for the sliced adder), a proved count", 1), table)
    yield "document: PTP option row loses its 'not proved in Lean'", check_document, (rules.replace("(Qualtran), not proved in Lean. |\n| A full run", "(Qualtran). |\n| A full run", 1), table)
    yield "document: 'Any Q' loses its 'not'", check_document, (rules.replace("widths, not proved in Lean for this policy", "widths, proved in Lean for this policy", 1), table)
    yield "pack: SKILL.md catalytic row 'priced, not proved' -> 'priced, proved'", check_pack_restatements, (skill.replace(weak, strong, 1), table)
    ptp_para = "for the policy. Then say that the row's Q is the PhaseTripleProduct board's Q plus any extra qubits the option adds (none for the sliced adder), a priced count"
    assert ptp_para in skill
    yield "pack: SKILL.md PTP option row 'Policy Lean-verified' -> 'Policy Lean-proved'", check_pack_restatements, (skill.replace('**A PhaseTripleProduct policy with a leaf, `.catalyticB2`, or a sliced adder:** "Policy Lean-verified', '**A PhaseTripleProduct policy with a leaf, `.catalyticB2`, or a sliced adder:** "Policy Lean-proved', 1), table)
    tree_words = SKILL_PROSE["tree_sliced_q"]
    yield "document: sliced-tree row 'a priced count' -> 'a proved count'", check_document, (rules.replace("Q is a priced count (the PhaseProduct", "Q is a proved count (the PhaseProduct", 1), table)
    yield "document: sliced-tree row loses 'not a kernel-checked number'", check_document, (rules.replace(", and not a kernel-checked number;", ";", 1), table)
    yield "document: plain-tree row loses 'has no sliced adder'", check_document, (rules.replace("passed `./forshor check`, has no sliced adder, and has none of the parts", "passed `./forshor check` and has none of the parts", 1), table)
    yield "pack: SKILL.md sliced-tree row 'not proved in Lean' -> 'proved in Lean'", check_pack_restatements, (skill.replace(tree_words, tree_words.replace("not proved in Lean", "proved in Lean"), 1), table)
    restated = "**Full run that passed ForShor's check:** \"ForShor policy-verified\""
    assert restated in skill
    yield "pack: SKILL.md full-run row 'policy-verified' -> 'policy-proved'", check_pack_restatements, (skill.replace(restated, restated.replace("verified", "proved"), 1), table)
    yield "class wording: qft_design text with 'proved'", check_class_wording, ("qft_design", " ".join(required("qft_design", table)).replace("not proved", "proved"), table)
    yield "claim: 'T is proved in Lean'", unsupported_claims, ("T is proved in Lean for this policy.", table)
    yield "trust object: cost 'proved-in-lean'", check_trust_object, ({"stoMirror": "accepted", "forshorPolicy": "verified", "cost": "proved-in-lean"},)


def main(argv=None) -> int:
    args = argv if argv is not None else sys.argv[1:]
    if (args or ["check"])[0] == "record":
        if "--allow-change" not in args:     # only after an owner ruling that Table 13 changes (the wording is a decision)
            import freeing_freeze
            freeing_freeze.require_base(["evaluation/starter/pack"])
        rows = parse_table(RULES.read_text())
        DATA.parent.mkdir(exist_ok=True)
        DATA.write_text(json.dumps({"schema": "freeing.trust-table13/v1", "source": "evaluation/starter/pack/AGENT_RULES.md",
                                    "baseCommit": "3fb02c0d255366a9273272b5ef5e7778fa993aad", "rows": rows}, indent=1, ensure_ascii=False) + "\n")
        print(f"recorded {len(rows)} rows to {DATA}")
        return 0
    problems = check_document(RULES.read_text()) + check_pack_restatements(LEGACY_TRUST.read_text())
    print("\n".join(problems) or "Table 13 wording: exact")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
