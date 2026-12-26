"""Cheap, non-executing source restrictions for complete PP/PTP policies.

Apply before compilation/reuse and again to GitHub's exact source before
publication. Lean and the pinned estimator still decide mathematical validity.
The lexer is the existing hardened verifier lexer; no submitted code is run.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import re
import sys

sys.path.append(str(Path(__file__).resolve().parents[2]))
from scripts.verifier import strip_lean_comments

MAX_BYTES = 1_000_000
#: The most attribute openers (`@[`, `attribute [`) a policy file may contain. The shipped policies, templates and
#: examples carry none, and tree policies may not use attributes at all. The bound exists because ForShor's lexical shell
#: gate (`scripts/check_template_lexical.sh`, run on this same file by `intake_v2._forshor_build` with no time limit) rescans
#: from every opener to its closing bracket, so its time is (openers) x (file size): about 55 s for 20,000 unclosed `@[`
#: and about an hour at 330 KB. Counted on the raw source (comments and strings included), so that no disagreement
#: between this lexer and that gate's can hide an opener. With 32 openers the gate needs seconds at the 1 MB size limit.
MAX_ATTRIBUTE_OPENERS = 32
_ATTRIBUTE_OPENER = re.compile(r'@\[|attribute\s*\[')
FULL_RUN_IMPORT = 'ForShor.ShorVerification.Framework.FullRunDesign'
#: The comparator framework (`Shor.ComparatorChoice`, `Shor.HybridApproxCT`, `Shor.ScaledCatalyticRoute`). Imported only
#: beside one of its declarations in a recognised form: an explicit default (`.scratch`, an approximate CT that cuts
#: nothing `{}`, route A `.inPlaceMultiply`) or the HRS-PP-hybrid's own shipped forms (`_HYBRID_FORMS`).
COMPARATOR_IMPORT = 'ForShor.ShorVerification.Framework.ComparatorChoice'
#: The approximate-QFT driver framework (`Shor.AqftDriver`). Imported only beside a `submittedAqftDriver` declaration
#: in its recognised form (`_AQFT_FORMS`).
AQFT_IMPORT = 'ForShor.ShorVerification.Framework.AqftDriver'
ALLOWED_IMPORTS = {
    'ForShor.ShorVerification.Framework.Policy',
    'ForShor.ShorVerification.Framework.PrimitiveSynthesis',
    'ForShor.ShorVerification.Framework.ToomCookTable',
    'ForShor.ShorVerification.Implementation.PhaseTripleProduct.Statement',
    'ForShor.ShorVerification.Submission.Decide',
}
# Same additional restrictions as the existing site harness, including paths
# that the upstream lexical shell gate does not reject (notably #eval).
BANNED = re.compile(
    r"(?<![A-Za-z0-9_'])"
    r"(?:run_cmd|run_meta|run_elab|run_tac|runCmd|runTac|native_decide|ofReduceBool|trustCompiler|"
    r"sorry|sorryAx|admit|axiom|constant|opaque|partial|unsafe|implemented_by|extern|csimp|"
    r"builtin_initialize|initialize|macro_rules|macro|elab_rules|elab|syntax|notation|"
    r"attribute|instance|class|export|deriving|command_elab|term_elab|tactic_elab|"
    r"infixl|infixr|infix|prefix|postfix|declare_syntax_cat|set_option|Lean|IO|System|"
    r"unsafeBaseIO|dbgTrace|panic|prelude)"
    r"(?![A-Za-z0-9_'])"
)
HEADER_END = re.compile(r'^(?:namespace|open|section|end|def|abbrev|theorem|lemma|example|variable|universe)\b')
FULL_RUN_SELECTOR = re.compile(r"(?<![\w'])submittedFullRunDesign(?![\w'])")
COMPARATOR_SELECTOR = re.compile(r"(?<![\w'])submittedComparator(?![\w'])")
APPROX_CT_SELECTOR = re.compile(r"(?<![\w'])submittedHybridApproxCT(?![\w'])")
SCALED_ROUTE_SELECTOR = re.compile(r"(?<![\w'])submittedScaledCatalyticRoute(?![\w'])")
STEP3_SELECTOR = re.compile(r"(?<![\w'])submittedHybridStep3(?![\w'])")
#: The comparator framework's selectors, each with an explicit default form on the PhaseProduct board.
COMPARATOR_SELECTORS = ('submittedComparator', 'submittedHybridApproxCT', 'submittedScaledCatalyticRoute',
                        'submittedHybridStep3')


# Explicit default selections. Ross-Selinger, the reference full run and coherent readout are
# the defaults, and an explicit default token is identical to omission (Lean's resolvers return the default when the
# declaration is absent, and attest the document unchanged when it is the default). Only these exact declarations are
# recognised: one `def` at column 0 directly inside the board's namespace, annotated with the repo's type, with the
# default value and nothing else on the statement. Recognition is lexical only (nothing is run) and Lean still
# decides validity; anything else that mentions a selector name is refused exactly as before.
_SHOR = r'(?:_root_\.)?Shor\.'
#: The namespaces Lean reads a selector in: a policy's and a tree's are the PhaseProduct board's (a tree takes every
#: selector a policy does; ForShor `TreePolicyCheck.lean` resolves and decides them by the same rules).
_PP_BOARDS = ('PolicySubmission', 'TreePolicySubmission')
_BOARDS = ('PolicySubmission', 'PTPPolicySubmission', 'TreePolicySubmission')
_DEFAULT_FORMS = {   # name: (declaration after the name, boards where Lean reads it)
    'submittedPrimitive': (rf':[ \t]*{_SHOR}PrimitiveSynthesis[ \t]*:=[ \t]*(?:\.|{_SHOR}PrimitiveSynthesis\.)rossSelinger',
                           _BOARDS),
    # PTPPolicyCheck refuses any submittedFullRunDesign, `.reference` included, so only the PhaseProduct board has the default.
    'submittedFullRunDesign': (rf':[ \t]*{_SHOR}FullRunDesign[ \t]*:=[ \t]*(?:\.|{_SHOR}FullRunDesign\.)reference',
                               _PP_BOARDS),
    'submittedDesign': (rf':[ \t]*{_SHOR}SubmissionDesign[ \t]*(?::=[ \t]*\{{[ \t]*readout[ \t]*:=[ \t]*\.coherent[ \t]*\}}'
                        rf'|where[ \t]*\n[ \t]+readout[ \t]*:=[ \t]*\.coherent)', _BOARDS),
    # PTPPolicyCheck refuses any submittedComparator, `.scratch` included, so only the PhaseProduct board has the default.
    'submittedComparator': (rf':[ \t]*{_SHOR}ComparatorChoice[ \t]*:=[ \t]*(?:\.|{_SHOR}ComparatorChoice\.)scratch',
                            _PP_BOARDS),
    # The comparator framework's other two defaults: an approximate CT that cuts nothing (Lean's
    # `HybridApproxCT.canon` reads it as exact CT) and route A of the a = -M transform. PhaseProduct board only, as above.
    'submittedHybridApproxCT': (rf':[ \t]*{_SHOR}HybridApproxCT[ \t]*:=[ \t]*\{{[ \t]*\}}', _PP_BOARDS),
    'submittedScaledCatalyticRoute': (rf':[ \t]*{_SHOR}ScaledCatalyticRoute[ \t]*:=[ \t]*'
                                      rf'(?:\.|{_SHOR}ScaledCatalyticRoute\.)inPlaceMultiply', _PP_BOARDS),
    # The hybrid's Step 3 as built, `.borrowedHelper`, identical to omission.
    'submittedHybridStep3': (rf':[ \t]*{_SHOR}HybridStep3[ \t]*:=[ \t]*(?:\.|{_SHOR}HybridStep3\.)borrowedHelper',
                             _PP_BOARDS),
    # The PhaseProduct leaf's default, rotations by Ross-Selinger, which prints nothing. PhaseProduct board only (a
    # PhaseTripleProduct file takes a `rotations` leaf only, and other forms are `R:leaf-ptp`).
    'submittedPhaseLeaf': (rf':[ \t]*{_SHOR}PhaseLeaf[ \t]*:=[ \t]*(?:\.|{_SHOR}PhaseLeaf\.)rotations[ \t]+'
                           rf'(?:\.|{_SHOR}RotationBackend\.)rossSelinger', _PP_BOARDS),
}
_DEFAULT_DECL = {name: re.compile(rf'def[ \t]+{name}[ \t]*{form}[ \t]*(?:\n|\Z)') for name, (form, _) in _DEFAULT_FORMS.items()}
# The MEASURED readout declaration, in the very same shipped form as the explicit default above and recognised by the
# very same walker: one `def` at column 0 directly inside the board's namespace, the repo's type, the value on the
# statement and nothing continuing it. This is the only non-default selection anything here recognises, because it is
# the only one with a route that publishes (`--qualify-readout`); every other selection stays refused exactly as it is.
_MEASURED_FORMS = {
    'submittedDesign': (rf':[ \t]*{_SHOR}SubmissionDesign[ \t]*(?::=[ \t]*\{{[ \t]*readout[ \t]*:=[ \t]*\.semiclassical[ \t]*\}}'
                        rf'|where[ \t]*\n[ \t]+readout[ \t]*:=[ \t]*\.semiclassical)', _BOARDS),
}
_MEASURED_DECL = {name: re.compile(rf'def[ \t]+{name}[ \t]*{form}[ \t]*(?:\n|\Z)') for name, (form, _) in _MEASURED_FORMS.items()}
# The HRS-PP-hybrid comparator's declarations (priced by `evaluation/export_v2/comparator_overlay.py` from the
# `hybrid` block the verifier prints), recognised in their shipped forms by the same walker under the same discipline as
# the explicit defaults: one public `def` at column 0 directly inside `namespace PolicySubmission`, the repo's type,
# the value on the statement's own line and nothing continuing it. The approximate CT is one structure literal that
# names only cutoff slots, each `none` or a literal cutoff: `t1`/`t2`/`t5` take `some (.truncated t)`,
# `some (.leadingBit t)` or `some (.classic m)` (ApproxQFT's order-truncated plan, the cut the approximate-QFT driver's
# `classic m` folds into), the comparator's a = 1 members `wide`/`carry`/`accum`/`low` take `some t`. Lean decides
# validity (`PolicyCheck`'s `Shor.OptIn` rules); recognition here is lexical only.
_CUT = rf'some[ \t]*\([ \t]*(?:\.|{_SHOR}HybridCut\.)(?:truncated|leadingBit|classic)[ \t]+\d+[ \t]*\)'
_CT_SLOT = rf'(?:(?:t1|t2|t5)[ \t]*:=[ \t]*(?:none|{_CUT})|(?:wide|carry|accum|low)[ \t]*:=[ \t]*(?:none|some[ \t]+\d+))'
_HYBRID_FORMS = {
    'submittedComparator': (rf':[ \t]*{_SHOR}ComparatorChoice[ \t]*:=[ \t]*(?:\.|{_SHOR}ComparatorChoice\.)hrsPPHybrid',
                            _PP_BOARDS),
    'submittedHybridApproxCT': (rf':[ \t]*{_SHOR}HybridApproxCT[ \t]*:=[ \t]*\{{[ \t]*{_CT_SLOT}(?:[ \t]*,[ \t]*{_CT_SLOT})*[ \t]*\}}',
                                _PP_BOARDS),
    'submittedScaledCatalyticRoute': (rf':[ \t]*{_SHOR}ScaledCatalyticRoute[ \t]*:=[ \t]*'
                                      rf'(?:\.|{_SHOR}ScaledCatalyticRoute\.)(?:leafY|extendedHalf|partialProductKicks)',
                                      _PP_BOARDS),
    # The flag-carry Step 3, opt-in, only beside the hybrid.
    'submittedHybridStep3': (rf':[ \t]*{_SHOR}HybridStep3[ \t]*:=[ \t]*(?:\.|{_SHOR}HybridStep3\.)flagCarry',
                             _PP_BOARDS),
}
_HYBRID_DECL = {name: re.compile(rf'def[ \t]+{name}[ \t]*{form}[ \t]*(?:\n|\Z)') for name, (form, _) in _HYBRID_FORMS.items()}
# The approximate-QFT driver's declaration, under the same discipline: one public `def` at column 0 directly inside
# `namespace PolicySubmission` (or a tree's `namespace TreePolicySubmission`), the repo's type, one structure literal on
# the declaration's own line that sets only roles (`work`, `dataCarry`, `scratch`), each to `.exact` or a constructor
# with a numeral (`.classic m`, `.directCT t`, `.arithmeticCT t`). `{ }` is the all-exact driver, identical to omission. Lean decides validity (`R:aqft-*`).
AQFT_SELECTOR = re.compile(r"(?<![\w'])submittedAqftDriver(?![\w'])")
_AQFT_CHOICE = rf'(?:\.|{_SHOR}AqftChoice\.)(?:exact|(?:classic|directCT|arithmeticCT)[ \t]+\d+)'
_AQFT_ROLE = rf'(?:work|dataCarry|scratch)[ \t]*:=[ \t]*{_AQFT_CHOICE}'
_AQFT_FORMS = {
    'submittedAqftDriver': (rf':[ \t]*{_SHOR}AqftDriver[ \t]*:=[ \t]*\{{[ \t]*(?:{_AQFT_ROLE}(?:[ \t]*,[ \t]*{_AQFT_ROLE})*)?[ \t]*\}}',
                            _PP_BOARDS),
}
_AQFT_DECL = {name: re.compile(rf'def[ \t]+{name}[ \t]*{form}[ \t]*(?:\n|\Z)') for name, (form, _) in _AQFT_FORMS.items()}
_AQFT_EXACT = re.compile(rf'def[ \t]+submittedAqftDriver[ \t]*:[ \t]*{_SHOR}AqftDriver[ \t]*:=[ \t]*\{{[ \t]*'
                         rf'(?:(?:work|dataCarry|scratch)[ \t]*:=[ \t]*(?:\.|{_SHOR}AqftChoice\.)exact[ \t]*,?[ \t]*)*\}}')
#: The leading sentence of every driver source refusal; the cause follows it after a colon.
AQFT_REFUSAL = 'submittedAqftDriver is not accepted as written'
AQFT_SHIPPED_ONLY = ('the approximate-QFT driver is accepted only as one public `def submittedAqftDriver : Shor.AqftDriver := '
                     '{ ... }` at column 0 directly inside `namespace PolicySubmission`, the structure literal on the line '
                     'of its declaration setting only `work`, `dataCarry`, `scratch` to `.exact`, `.classic m`, '
                     '`.directCT t` or `.arithmeticCT t` with a numeral, nothing continuing it, no attribute or modifier '
                     'line before it, declared exactly once')
# The bit-sliced adder declaration, under the same discipline as the explicit defaults and the driver: one public `def`
# at column 0 directly inside `namespace PolicySubmission` (a PhaseProduct policy only; a PhaseTripleProduct policy and a
# tree are refused by name), typed `Bool`, valued `true`, on its own line, nothing continuing it, no attribute or modifier
# line before it, declared exactly once. It is INERT: Lean elaborates it and ForShor reads no declaration of that name, so
# it changes no circuit, no printed document and no proof; only this gate and the hosted intake (`intake_v2.sliced_binding`)
# read it, from the verified source, and the evidence binds the source's sha256. It is not in `_DEFAULT_FORMS` because it
# is not a default: omission is the legacy price and this declaration selects the other.
SLICED_ADD_NAME = 'slicedAdd'
SLICED_SELECTOR = re.compile(r"(?<![\w'])slicedAdd(?![\w'])")
_SLICED_FORMS = {SLICED_ADD_NAME: (r':[ \t]*Bool[ \t]*:=[ \t]*true', ('PolicySubmission',))}
# freeing:D4 begin
_SLICED_FORMS = {SLICED_ADD_NAME: (_SLICED_FORMS[SLICED_ADD_NAME][0], ('PolicySubmission', 'PTPPolicySubmission'))}
# freeing:D4 end
# freeing:D3 begin
_SLICED_FORMS = {SLICED_ADD_NAME: (_SLICED_FORMS[SLICED_ADD_NAME][0], _SLICED_FORMS[SLICED_ADD_NAME][1] + ('TreePolicySubmission',))}
# freeing:D3 end
_SLICED_DECL = {name: re.compile(rf'def[ \t]+{name}[ \t]*{form}[ \t]*(?:\n|\Z)') for name, (form, _) in _SLICED_FORMS.items()}
#: The leading sentence of every sliced-adder source refusal; the cause follows it after a colon.
SLICED_REFUSAL = 'slicedAdd is not accepted as written'
SHIPPED_SLICED_FORM = 'def slicedAdd : Bool := true'
SLICED_SHIPPED_ONLY = (f'the bit-sliced adder is declared only as `{SHIPPED_SLICED_FORM}`, one public `def` at column 0 directly '
                       'inside `namespace PolicySubmission`, the value on the line of its declaration, nothing continuing it, '
                       'no attribute or modifier line before it, declared exactly once and mentioned nowhere else '
                       '(R:sliced-form)')
SLICED_BOARD_ONLY = {
    'ptp': ('the bit-sliced adder is a PhaseProduct option: it is declared inside `namespace PolicySubmission`, and a '
            'PhaseTripleProduct policy (`namespace PTPPolicySubmission`) does not take it (R:sliced-ptp)'),
    'tree': ('the bit-sliced adder is a PhaseProduct band-policy option: it is declared inside `namespace PolicySubmission`, and a '
             'tree (`namespace TreePolicySubmission`) does not take it (R:sliced-tree)'),
}
# freeing:D4 begin
del SLICED_BOARD_ONLY['ptp']                  # a PhaseTripleProduct policy takes the option (declared inside its own namespace)
# freeing:D4 end
# freeing:D3 begin
del SLICED_BOARD_ONLY['tree']                 # a tree takes the option (declared inside its own namespace)
# freeing:D3 end
#: What a sliced adder is not priced beside, by name (the `R:` id is the stable part, as `R:aqft-*` is).
SLICED_BESIDE = {
    'hybrid': 'the HRS-PP-hybrid comparator (`submittedComparator := .hrsPPHybrid`)',
    'aqft': 'an approximate-QFT driver (`submittedAqftDriver`)',
    'primitive': 'a standalone synthesis primitive (`submittedPrimitive`)',
    'full-primitive': 'the full-board primitive (`submittedPrimitive := .catalyticB2`)',
    'synthesis': 'a synthesis method (`fallback`, `mixedFallback`, `direct`) on a QFT family, a site or a phase-product step',
    'phase-step': 'a catalytic phase-product step (`stepN := some (.catalytic ..)`)',
    'leaf': ('a PhaseProduct leaf of a form the option does not price (`submittedPhaseLeaf` in a form other than '
             '`.rotations`, `.uniform` or `.cma`)'),
    'kick': 'a selective kick (`stepN := some .selectiveKick`)',      # freeing:int (H3 x sliced add: one named refusal at the gate)
}
# The PhaseProduct-board entry an order-finding submission takes as its input: one public `def` at column 0 directly
# inside `namespace PolicySubmission` or `namespace TreePolicySubmission`, typed `String`, valued the 40-hex id of an
# entry already on the PhaseProduct board (its pull request's head commit, lower case), on its own line, nothing
# continuing it, no attribute or modifier line before it, declared exactly once and mentioned nowhere else. It is INERT
# as `slicedAdd` is: Lean elaborates it and ForShor reads no declaration of that name. Only this gate, the verifier
# (`scripts/policy_verifier.py`, which reuses the entry's verification) and the publish job (`evaluation/archive_policy.py`,
# which refuses an order-finding design without it, R:pp-input-*) read it.
PP_ENTRY_NAME = 'phaseProductEntry'
PP_ENTRY_SELECTOR = re.compile(r"(?<![\w'])phaseProductEntry(?![\w'])")
_PP_ENTRY_FORMS = {PP_ENTRY_NAME: (r':[ \t]*String[ \t]*:=[ \t]*"[0-9a-f]{40}"', _PP_BOARDS)}
_PP_ENTRY_DECL = {name: re.compile(rf'def[ \t]+{name}[ \t]*{form}[ \t]*(?:\n|\Z)') for name, (form, _) in _PP_ENTRY_FORMS.items()}
_PP_ENTRY_VALUE = re.compile(r'def[ \t]+phaseProductEntry[ \t]*:[ \t]*String[ \t]*:=[ \t]*"([0-9a-f]{40})"')
#: The leading sentence of every refusal of the declaration; the cause follows it after a colon.
PP_ENTRY_REFUSAL = 'phaseProductEntry is not accepted as written'
SHIPPED_PP_ENTRY_FORM = 'def phaseProductEntry : String := "<the 40-hex id of a PhaseProduct-board entry>"'
PP_ENTRY_SHIPPED_ONLY = (f'the PhaseProduct entry an order-finding submission takes is declared only as `{SHIPPED_PP_ENTRY_FORM}`, '
                         'the id in lower case, one public `def` at column 0 directly inside `namespace PolicySubmission` or '
                         '`namespace TreePolicySubmission`, the value on the line of its declaration, nothing continuing it, no '
                         'attribute or modifier line before it, declared exactly once and mentioned nowhere else (R:pp-input-form)')
# The overflow selector (`def submittedOverflow : Shor.OverflowMode := .shave`, ForShor `Framework/OverflowMode.lean`): a band
# policy lowered ancilla-free (`PhaseProductLowerer.ofPolicyShaved`, priced by `evaluation/export_v2/shave_provider.py`). Unlike
# `slicedAdd` it is SEMANTIC: Lean lowers the circuit differently. Recognised under the same discipline as every selector: one
# public `def` at column 0 directly inside `namespace PolicySubmission`, the repo's type, the value on its own line, nothing
# continuing it, no attribute or modifier line before it, declared exactly once and mentioned nowhere else. `.grow` is the explicit
# default and identical to omission. ADMISSION IS DECIDED BY THE VERIFIER PIN: the ForShor commit `evaluation/policy-trees.json`
# pins is looked up in `SHAVE_PINS`, which says on which boards that commit ships the AF lowerer and prints `shave_ir`
# (`shave_boards`). A board the pin does not offer is refused by name (`R:shave-pending`), because Lean would have no
# `Shor.OverflowMode` (or no AF document) to elaborate the file against.
OVERFLOW_NAME = 'submittedOverflow'
OVERFLOW_IMPORT = 'ForShor.ShorVerification.Framework.OverflowMode'
OVERFLOW_SELECTOR = re.compile(r"(?<![\w'])submittedOverflow(?![\w'])")
#: ForShor commit -> what it ships for `.shave`: the boards whose AF lowering it certifies AND prints a `forshor.shave/v1`
#: document for (`pp`: the PhaseProduct board; `full`: its order-finding run; `ptp`: the PhaseTripleProduct board), and the
#: theorems that label an AF row's Q (`evaluation/export_v2/shave_provider.PROOF_LABELS` names which). An entry is added in the
#: pin move that ships them. Design compatibility is checked by the selector rules below, including `_shave_beside`.
SHAVE_PINS = {
    "6230a6a4981a3395f9d195edd571e5e3b91863c9": {   # ForShor 6230a6a (windowed order-finding release, on #102): AF lowerer and shave_ir on all three boards; every theorem below is declared at this commit
        "boards": ["pp", "full", "ptp"],
        "theorems": [
            "Shor.PhaseProductLowerer.ofPolicyShaved_signedPhaseProductQubits",
            "Shor.PhaseProductLowerer.ofTreeShaved_signedPhaseProductQubits",
            "Shor.PTP.AF.shaved_qubits",
            "Shor.PhaseProductLowerer.ReferenceAF.j5CoherentPeak2048",
            "Shor.PhaseProductLowerer.ReferenceAF.j5SemiclassicalPeak2048",
            "Shor.IR.HRSHybrid.ShaveCert.afHybrid_coherent_peak2048",
            "Shor.PhaseProductLowerer.ReferenceAF.j5TreeCoherentPeak2048",
            "Shor.IR.HRSHybrid.ShaveCert.afTreeHybrid_coherent_peak2048",
            "Shor.IR.HRSHybrid.ShaveCert.afTreePeak2048",
            "Shor.PhaseProductLowerer.ReferenceAF.j5TreeSemiclassicalPeak2048",
            "Shor.AF.Quotient.quotientPeak2048",
            "Shor.AF.Quotient.quotientTreePeak2048",
            "Hybrid.AFProvider.afPeak2048_shaved",
            "Shor.IR.HRSHybrid.ShaveCert.afFlagPeak2048_shaved",
            "Shor.IR.HRSHybrid.ShaveCert.afFlagHybrid_coherent_peak2048",
            "Shor.IR.HRSHybrid.ShaveCert.afTreeFlagPeak2048",
            "Shor.IR.HRSHybrid.ShaveCert.afTreeFlagHybrid_coherent_peak2048",
            "Shor.IR.HRSHybrid.ShaveCert.afCutPeak2048_shaved",
            "Shor.IR.HRSHybrid.ShaveCert.afCutHybrid_coherent_peak2048",
            "Shor.IR.HRSHybrid.ShaveCert.afTreeCutPeak2048",
            "Shor.IR.HRSHybrid.ShaveCert.afTreeCutHybrid_coherent_peak2048",
            "Shor.AF.j5_coherent_kick",
            "Shor.AF.j5_semiclassical_kick",
            "Shor.AF.hybrid_coherent_kick",
            "Shor.AF.hybrid_measured_kick",
            "Shor.AF.j5_tree_coherent_kick",
            "Shor.AF.j5_tree_semiclassical_kick",
            "Shor.AF.tree_hybrid_coherent_kick",
            "Shor.AF.j5_semiclassical_kick_peak",
            "Shor.AF.j5_coherent_kick_peak",
            "Shor.AF.j5_tree_semiclassical_kick_peak",
            "Shor.AF.j5_tree_coherent_kick_peak",
            "Shor.AF.tree_hybrid_measured_kick_peak",
            "Shor.AF.tree_hybrid_coherent_kick_peak",
            "Shor.AF.KickBoardQ.j5Semi_printed",
            "Shor.AF.KickBoardQ.j5Coh_printed",
            "Shor.AF.KickBoardQ.j5TreeSemi_printed",
            "Shor.AF.KickBoardQ.j5TreeCoh_printed",
            "Shor.AF.KickBoardQ.treeHybMeas_printed",
            "Shor.AF.KickBoardQ.treeHybCoh_printed",
            "Shor.AF.hybrid_measured_kick_peak",
            "Shor.AF.hybrid_coherent_kick_peak",
            "Shor.AF.KickBoardQ.hybMeas_printed",
            "Shor.AF.KickBoardQ.hybCoh_printed",
            "Shor.AF.SF17p.j5_semiclassical_partial",
            "Shor.AF.SF17p.j5_F8_peak",
            "Shor.AF.SF17p.hyb_T17s_peak",
            "Shor.AF.SF17p.hyb_T17f_peak",
            "Shor.AF.KickBoardQ.cutCmp_printed",
            "Shor.AF.KickBoardQ.treeCutCmp_printed",
            "Shor.AF.SF17h.cut_comparator_peak_le",
            "Shor.AF.SF17h.tree_cut_comparator_peak_le",
            "Shor.AF.SF17h.work_merge",
            "Shor.AF.SF17h.work_printed_eq",
            "Shor.AF.SF17h.work_provider_eq",
            "Shor.AF.SF17h.work_charge",
            "Shor.AF.SF17h.work_ledger",
            "Shor.IR.HRSHybrid.ShaveCert.afCutHybrid_measured_peak2048",
            "Shor.IR.HRSHybrid.ShaveCert.afTreeCutHybrid_measured_peak2048",
            "Shor.AF.pp_kick_peak2048",
            "Shor.AF.flag_measured_kick",
            "Shor.AF.flag_measured_kick_peak",
            "Shor.AF.flag_coherent_kick",
            "Shor.AF.flag_coherent_kick_peak",
            "Shor.AF.cut_measured_kick",
            "Shor.AF.cut_measured_kick_peak",
            "Shor.AF.cut_coherent_kick",
            "Shor.AF.cut_coherent_kick_peak",
            "Shor.AF.tree_flag_measured_kick",
            "Shor.AF.tree_flag_measured_kick_peak",
            "Shor.AF.tree_flag_coherent_kick",
            "Shor.AF.tree_flag_coherent_kick_peak",
            "Shor.AF.tree_cut_measured_kick",
            "Shor.AF.tree_cut_measured_kick_peak",
            "Shor.AF.tree_cut_coherent_kick",
            "Shor.AF.tree_cut_coherent_kick_peak",
            "Shor.AF.KickBoardQ.flagMeas_printed",
            "Shor.AF.KickBoardQ.flagCoh_printed",
            "Shor.AF.KickBoardQ.cutMeas_printed",
            "Shor.AF.KickBoardQ.cutCoh_printed",
            "Shor.AF.KickBoardQ.treeFlagMeas_printed",
            "Shor.AF.KickBoardQ.treeFlagCoh_printed",
            "Shor.AF.KickBoardQ.treeCutMeas_printed",
            "Shor.AF.KickBoardQ.treeCutCoh_printed",
            "Shor.AF.tree_hybrid_measured_kick",
            "Shor.IR.HRSHybrid.ShaveCert.afFlagHybrid_measured_correct",
            "Shor.IR.HRSHybrid.ShaveCert.afFlagHybrid_coherent_correct",
            "Shor.IR.HRSHybrid.ShaveCert.afCutHybrid_measured",
            "Shor.IR.HRSHybrid.ShaveCert.afCutHybrid_coherent",
            "Shor.IR.HRSHybrid.ShaveCert.afTreeFlagHybrid_measured_correct",
            "Shor.IR.HRSHybrid.ShaveCert.afTreeFlagHybrid_coherent_correct",
            "Shor.IR.HRSHybrid.ShaveCert.afTreeCutHybrid_measured",
            "Shor.IR.HRSHybrid.ShaveCert.afTreeCutHybrid_coherent",
            "Shor.PhaseProductLowerer.ReferenceAF.j5_coherent_correct",
            "Shor.PhaseProductLowerer.ReferenceAF.j5_semiclassical_correct",
            "Shor.IR.HRSHybrid.ShaveCert.afHybrid_measured_correct",
            "Shor.IR.HRSHybrid.ShaveCert.afHybrid_coherent_correct",
            "Shor.AF.Quotient.quotientSemiclassicalCorrect",
            "Shor.IR.HRSHybrid.ShaveCert.afHybrid_coherent_correct_printed",
            "Shor.IR.HRSHybrid.ShaveCert.afTreeHybrid_coherent_correct",
            "Shor.IR.HRSHybrid.ShaveCert.afTreeHybrid_coherent_correct_printed",
            "Shor.IR.HRSHybrid.ShaveCert.afFlagHybrid_coherent_correct_printed",
            "Shor.IR.HRSHybrid.ShaveCert.afTreeFlagHybrid_coherent_correct_printed",
            "Shor.IR.HRSHybrid.ShaveCert.afCutHybrid_coherent_printed",
            "Shor.IR.HRSHybrid.ShaveCert.afTreeCutHybrid_coherent_printed",
            "Shor.AF.Quotient.quotientTreeSemiclassicalCorrect",
            "Shor.PhaseProductLowerer.ReferenceAF.j5Tree_coherent_correct",
            "Shor.PhaseProductLowerer.ReferenceAF.j5Tree_semiclassical_correct",
            "Shor.IR.HRSHybrid.ShaveCert.afTreeHybrid_measured_correct",
            "Shor.PTP.AF.shaved_card",
            "PTPPolicySubmission.check",
            "PTPPolicySubmission.chain_exact",
            "PTPPolicySubmission.board_ladder",
            "PTPPolicySubmission.correct_shave",
            "PTPPolicySubmission.correct_kick",
            "PTPPolicySubmission.shave_qubits",
            "Shor.PTP.AF.PTPKick.board_diag",
            "Shor.PTP.AF.PTPKick.board_peak",
            "Shor.PTP.AF.PTPKick.ptpKick_peak",
            "Shor.PTP.AF.PTPKick.ptpKick_run",
            "Shor.PTP.AF.PTPKick.ptpKick_ket",
            "Shor.PTP.AF.PTPKick.ptpKick_diag",
            "Hybrid.J5Aqft.j5AqftR_measured",
            "Hybrid.J5Aqft.j5AqftR_coherent",
            "Hybrid.J5Aqft.j5AqftR_runPeak2048",
            "Hybrid.J5Aqft.j5AqftR_runPeak2048_oneQubit",
            "Hybrid.J5Aqft.KickCert.j5AqftTreeK_measured",
            "Hybrid.J5Aqft.KickCert.TreeMenu.measured",
            "Hybrid.J5Aqft.KickCert.TreeMenu.t20jk_covered_peak",
            "Hybrid.J5Aqft.KickCert.TreeMenu.t20jk_printed_peak",
            "Shor.AF.Quotient.quotientSemiclassicalKickCorrect",
            "Shor.AF.Quotient.quotientTreeSemiclassicalKickCorrect",
            "Shor.AF.Quotient.quotientSemiclassicalKickPeak2048",
            "Shor.AF.Quotient.quotientTreeSemiclassicalKickPeak2048",
            "Shor.AF.Quotient.quotientSemiclassicalKickCorrectAny",
            "Shor.AF.Quotient.quotientTreeSemiclassicalKickCorrectAny",
            "Shor.AF.Quotient.quotientSemiclassicalKickStepsPeak2048",
            "Shor.AF.Quotient.quotientTreeSemiclassicalKickStepsPeak2048",
            "Shor.PhaseProductLowerer.ReferenceAF.j5Semiclassical_peak2048",
            "Shor.IR.HRSHybrid.ShaveCert.afHybrid_measured_peak2048",
            "Shor.IR.HRSHybrid.ShaveCert.afHybrid_coherent_peak2048_printed",
            "Shor.PhaseProductLowerer.ReferenceAF.j5TreeSemiclassical_peak2048",
            "Shor.IR.HRSHybrid.ShaveCert.afTreeHybrid_measured_peak2048",
            "Shor.IR.HRSHybrid.ShaveCert.afTreeHybrid_coherent_peak2048_printed",
        ],
    },
}
PTP_NAMESPACE = 'PTPPolicySubmission'
_OVERFLOW_TYPE = rf':[ \t]*{_SHOR}OverflowMode[ \t]*:=[ \t]*(?:\.|{_SHOR}OverflowMode\.)'
# A tree declares it in `namespace TreePolicySubmission` (ForShor `TreePolicyMainShared`: `ofTreeShaved`, the
# `forshor.shave-tree/v1` document, PhaseProduct board only).
_SHAVE_FORMS = {OVERFLOW_NAME: (_OVERFLOW_TYPE + "shave(?![\\w'])", ('PolicySubmission', PTP_NAMESPACE, 'TreePolicySubmission'))}
_SHAVE_DECL = {name: re.compile(rf'def[ \t]+{name}[ \t]*{form}[ \t]*(?:\n|\Z)') for name, (form, _) in _SHAVE_FORMS.items()}
_GROW_FORMS = {OVERFLOW_NAME: (_OVERFLOW_TYPE + "grow(?![\\w'])", ('PolicySubmission', PTP_NAMESPACE, 'TreePolicySubmission'))}
_GROW_DECL = {name: re.compile(rf'def[ \t]+{name}[ \t]*{form}[ \t]*(?:\n|\Z)') for name, (form, _) in _GROW_FORMS.items()}
#: The leading sentence of every overflow source refusal; the cause follows it after a colon.
SHAVE_REFUSAL = 'submittedOverflow is not accepted as written'
SHIPPED_SHAVE_FORM = 'def submittedOverflow : Shor.OverflowMode := .shave'
SHAVE_SHIPPED_ONLY = (f'the ancilla-free PhaseProduct is declared only as `{SHIPPED_SHAVE_FORM}` (or the explicit default `.grow`), '
                      'one public `def` at column 0 directly inside `namespace PolicySubmission`, `namespace PTPPolicySubmission` or '
                      '`namespace TreePolicySubmission`, '
                      'the value on the line of its '
                      'declaration, nothing continuing it, no attribute or modifier line before it, declared exactly once and '
                      'mentioned nowhere else (R:shave-form)')
SHAVE_PENDING = ('the ancilla-free lowering (`submittedOverflow`) is not offered {where} at this verifier pin yet; remove the '
                 'declaration and its import (R:shave-pending)')
SHAVE_BOARD_ONLY = {
    'tree': ("a tree's ancilla-free document prints the PhaseProduct board's product only; its full order-finding board is not "
             'offered (R:shave-tree)'),
}
#: A board's name in the pending message.
SHAVE_WHERE = {'pp': 'on the PhaseProduct board', 'full': "on the PhaseProduct board's order-finding run",
               'ptp': 'on the PhaseTripleProduct board'}
_POLICY_TREES = Path(__file__).resolve().parents[2] / 'evaluation' / 'policy-trees.json'


def pinned_forshor_ref():
    """The ForShor commit the verifier compiles a submission in (`evaluation/policy-trees.json`, `forshor.ref`), or None."""
    try:
        return json.loads(_POLICY_TREES.read_text(encoding='utf-8'))['forshor']['ref']
    except (OSError, ValueError, KeyError, TypeError):
        return None


def shave_boards():
    """The boards on which the pinned ForShor offers `.shave` (`SHAVE_PINS`): an empty set until the pin ships the lowerer."""
    entry = SHAVE_PINS.get(pinned_forshor_ref())
    return frozenset(entry.get('boards', ())) if isinstance(entry, dict) else frozenset()


# ---------------------------------------------------------------------------------------------------------------------
# The Lean-pin opt-in gate. The verifier compiles a submission in the ForShor commit `pinned_forshor_ref()` names, and
# every pair that commit's `Shor.OptIn` (and `Shor.ShaveRule.shavePrimitivePTP`) refuses is refused here, before any
# build, with the message that commit's check prints, word for word (`MenuRules.lean`, `policyRules` / `treeRules` /
# `ptpRules`). The pricing code beside these pairs stays in the tree; it is reached only once the pin lifts the rule.
#
# `OPTIN_LIFTED_AT_PIN` is the one switch: ForShor commit -> the rules that commit no longer refuses. A commit it does not
# list lifts nothing (fail closed), so moving `evaluation/policy-trees.json` to a commit that is not listed keeps every
# pair refused. Add an entry only for a commit whose `Shor.OptIn` has been read and found to return `true` for the rule.
# ---------------------------------------------------------------------------------------------------------------------

#: rule -> (the pinned Lean definition, its `MenuRules` check name, the intake's refusal id, the pinned Lean message).
OPTIN_PINNED_RULES = {
    'exclusive': (
        'Shor.OptIn.exclusive', 'fullRun_primitive_exclusive', 'R:exclusive',
        'submittedFullRunDesign and submittedPrimitive := .adaptiveB3 are both set, and that pair is not '
        'qualified (Shor.OptIn.exclusive): adaptiveB3 is a standalone-board primitive, priced on the '
        'standalone PhaseProduct board, and the full order-finding board does not take it. Use .catalyticB2 '
        '(deterministic worst case), or remove one of them.'),
    'comparatorExclusive': (
        'Shor.OptIn.comparatorExclusive', 'comparator_primitive_exclusive', 'R:comparator-exclusive',
        'submittedComparator := .hrsPPHybrid and submittedPrimitive := .adaptiveB3 are both set, and that '
        'pair is not qualified (Shor.OptIn.comparatorExclusive): adaptiveB3 is a standalone-board primitive, '
        'and the hybrid is priced on the full order-finding board, which does not take it. Use .catalyticB2 '
        '(deterministic worst case), or remove one of them.'),
    'comparatorCatalyticStep': (
        'Shor.OptIn.comparatorCatalyticStep', 'comparator_catalytic_step', 'R:comparator-catalytic-step',
        'submittedComparator := .hrsPPHybrid is refused together with a catalytic `step4` '
        '(Shor.OptIn.comparatorCatalyticStep): beside the hybrid a catalytic phase-product step names its '
        "Step 1, 2 or 5 product, and Step 4 is the streamed comparator's own product, which a catalytic step "
        'does not name. Remove the catalytic `step4` from submittedFullRunDesign, or keep the scratch '
        'comparator.'),
    'catalyticStepPrimitive': (
        'Shor.OptIn.catalyticStepPrimitive', 'catalytic_step_primitive', 'R:catalytic-step-primitive',
        'submittedPrimitive := .adaptiveB3 is refused together with a catalytic phase-product step '
        '(Shor.OptIn.catalyticStepPrimitive): adaptiveB3 is a standalone-board primitive, and the full '
        'order-finding board does not take it. Use .catalyticB2, which is priced beside a catalytic step, or '
        'remove one of them.'),
    'primitiveGlobalSynthesis': (
        'Shor.OptIn.primitiveGlobalSynthesis', 'primitive_global_synthesis', 'R:primitive-global-synthesis',
        'submittedPrimitive := .adaptiveB3 is refused together with a global synthesis method '
        '(Shor.OptIn.primitiveGlobalSynthesis): adaptiveB3 is a standalone-board primitive, and the full '
        'order-finding board does not take it. Use .catalyticB2, which the global method is priced beside (it '
        'then names the rotations outside the phase-product leaves), or remove one of them.'),
    'aqftExclusive': (
        'Shor.OptIn.aqftExclusive', 'aqft_primitive_exclusive', 'R:aqft-exclusive',
        'submittedAqftDriver and submittedPrimitive := .adaptiveB3 are both set, and that pair is not '
        'qualified (Shor.OptIn.aqftExclusive): adaptiveB3 is a standalone-board primitive, and the full '
        'order-finding board does not take it. Use .catalyticB2 (deterministic worst case), or remove one of '
        'them.'),
    'aqftSynthesis': (
        'Shor.OptIn.aqftSynthesis', 'aqft_synthesis', 'R:aqft-synthesis',
        'submittedAqftDriver is refused together with a synthesis method on a family it approximates '
        '(Shor.OptIn.aqftSynthesis): a method on the `workRotations`, `dataRotations` or `scratchRotations` '
        'field of a role the driver approximates (work, dataCarry, scratch) would synthesise the transforms '
        'the driver rebuilds a second time. Remove that rotation method, or the driver, or select '
        'submittedComparator := .hrsPPHybrid, which takes the driver beside methods. The global `synthesis` '
        "field, the steps' methods and the other families' rotation fields are accepted beside the driver."),
    'shavePrimitivePTP': (
        'Shor.ShaveRule.shavePrimitivePTP', 'shave_primitive', 'R:shave-primitive',
        'submittedOverflow := .shave together with submittedPrimitive := .adaptiveB3 is not accepted on the '
        'PhaseTripleProduct board (R:shave-primitive, Shor.ShaveRule.shavePrimitivePTP): its T is an expected '
        'count (a repeat-until-success atlas), which the board does not score, as at .grow. Use .catalyticB2 '
        '(the kick-form PTP, deterministic T), or remove one of the two declarations.'),
}

#: ForShor commit -> the `OPTIN_PINNED_RULES` that commit no longer refuses. The verifier's pin (6230a6a) lifts none.
OPTIN_LIFTED_AT_PIN = {
    "6230a6a4981a3395f9d195edd571e5e3b91863c9": frozenset(),
}

#: The rules a pin move to a ForShor commit carrying the B3-rankable opt-in lift would free (each returns `true` there);
#: `shavePrimitivePTP` is not among them. An entry of `OPTIN_LIFTED_AT_PIN` names these once such a commit is pinned.
OPTIN_B3_RANKABLE_LIFT = frozenset({'exclusive', 'comparatorExclusive', 'comparatorCatalyticStep', 'catalyticStepPrimitive',
                                    'primitiveGlobalSynthesis', 'aqftExclusive', 'aqftSynthesis'})
_OPTIN_B3 = re.compile(r"(?<![\w'])submittedPrimitive[ \t]*(?::[ \t]*(?:Shor\.)?PrimitiveSynthesis[ \t]*)?:=[ \t]*"
                       r"(?:\.|(?:Shor\.)?PrimitiveSynthesis\.)adaptiveB3(?![\w'])")
_OPTIN_GLOBAL_METHOD = re.compile(r"(?<![\w'.])synthesis[ \t]*:=[ \t]*some[ \t]*\(?[ \t]*(?:\.|(?:Shor\.)?RotationBackend\.)"
                                  r"(?:fallback|mixedFallback|direct)(?![\w'])")


def optin_lifted(ref=None):
    """The `OPTIN_PINNED_RULES` the ForShor commit `ref` (default: the verifier's pin) no longer refuses; none for a commit
    `OPTIN_LIFTED_AT_PIN` does not list."""
    return OPTIN_LIFTED_AT_PIN.get(pinned_forshor_ref() if ref is None else ref, frozenset())


def optin_refused(text):
    """The `OPTIN_PINNED_RULES` comment-stripped `text` breaks, in the order the pinned check reports them (lifted or not).
    Read lexically, as Lean reads the resolved values: `adaptiveB3` declared as the primitive, a non-default full-run
    design, the HRS-PP-hybrid, a catalytic phase-product step, a global synthesis method, an approximate-QFT driver role
    and the synthesis method on that role's family, and `.shave`."""
    residual = without_default_selectors(text)
    boards = _BOARD_NAMESPACE.findall(text)
    b3 = _OPTIN_B3.search(residual) is not None
    if boards == ['PTPPolicySubmission']:
        return ['shavePrimitivePTP'] if b3 and _declares_shave(text) else []
    if not boards or boards[0] not in ('PolicySubmission', TREE_NAMESPACE):
        return []
    try:
        hybrid = hybrid_declared(text)
    except ValueError:
        hybrid = False
    design = FULL_RUN_SELECTOR.search(residual) is not None
    steps = [m[0] for m in _CATALYTIC_STEP.finditer(residual)] if design else []
    roles = _driver_roles(text)
    method_on_role = any(re.search(rf"(?<![\w'.]){_ROLE_FAMILY[role]}Rotations[ \t]*:=[ \t]*\(?[ \t]*{_METHOD_VALUE.pattern}",
                                   residual) for role in roles)
    broken = {
        'exclusive': b3 and design,
        'comparatorExclusive': b3 and hybrid,
        'comparatorCatalyticStep': hybrid and 'step4' in steps,
        'catalyticStepPrimitive': b3 and bool(steps),
        'primitiveGlobalSynthesis': b3 and design and _OPTIN_GLOBAL_METHOD.search(residual) is not None,
        'aqftExclusive': b3 and bool(roles),
        'aqftSynthesis': not hybrid and method_on_role,
    }
    return [rule for rule in OPTIN_PINNED_RULES if broken.get(rule)]


def check_optin_pinned(text, ref=None):
    """Refuse comment-stripped `text` when it declares a pair the pinned ForShor refuses and the pin has not lifted
    (`optin_lifted`), with that commit's own message for each rule it breaks. Raises `ValueError`."""
    lifted = optin_lifted(ref)
    refused = [rule for rule in optin_refused(text) if rule not in lifted]
    if refused:
        raise ValueError(' '.join(f'{OPTIN_PINNED_RULES[r][2]}: {OPTIN_PINNED_RULES[r][3]}' for r in refused))


#: What an ancilla-free PhaseProduct is not priced beside, by name (`R:shave-<key>`). `selectiveKick` is refused for good (its
#: shell re-implements the arithmetic the shaved lowering rewrites); the others are not offered yet.
SHAVE_BESIDE = {
    'selective-kick': 'a `selectiveKick` phase-product step',
    'primitive': 'a catalytic primitive (`submittedPrimitive := .catalyticB2` or `.adaptiveB3`)',
    'leaf': 'a `uniform` or `cma` PhaseProduct leaf (`submittedPhaseLeaf`)',
    'leaf-rotations': 'a `rotations` PhaseProduct leaf the document does not attest',
    'hybrid': 'the HRS-PP-hybrid with a catalytic a = -M route (`submittedScaledCatalyticRoute`)',
    'aqft': 'an approximate-QFT driver (`submittedAqftDriver`)',
    'design': 'a full-run design other than synthesis methods alone (QFT families, profiles; `submittedFullRunDesign`)',
    'synthesis': 'a synthesis-only design together with a rotations leaf (one method per rotation)',
    'phase-step': 'a catalytic phase-product step (`stepN := some (.catalytic ..)`)',
}
#: Why `.shave` beside the hybrid and a non-default a = -M route is refused without a catalytic `comparator` family. Lean's
#: source rules name the route there (`Shor.OptIn.scaledRouteOn`, `Shor.ShaveRule.shaveHybridOption_shave`); the
#: route's member is built, and priced, only under a catalytic `comparator` family (ForShor@183ae1ce
#: Extensions/HRSHybrid/AFKickRouteDoc.lean `attest`), so the source is refused before pricing.
SHAVE_ROUTE_WITHOUT_CATALYTIC = ('the ancilla-free lowering prices a non-default a = -M route (`submittedScaledCatalyticRoute`) '
                                 'beside the HRS-PP-hybrid only with a catalytic `comparator` QFT family: the route builds '
                                 'the a = -M member under that family, and without one there is no route to price '
                                 '(R:shave-hybrid); add `comparator := some ⟨.catalytic, .exact⟩` to '
                                 '`submittedFullRunDesign`, or remove submittedScaledCatalyticRoute')
_COMMAND_START = re.compile(r'(?:end|def|abbrev|theorem|lemma|example|namespace|open|section|variable|universe|structure|inductive)\b')
_MODIFIER_LINE = re.compile(r'(?:@\[|private\b|protected\b|noncomputable\b|unsafe\b|partial\b|nonrec\b|scoped\b|local\b)')
_NAMESPACE = re.compile(r'namespace[ \t]+([A-Za-z_][\w.]*)[ \t]*$')
_SECTION = re.compile(r'section\b')
_END = re.compile(r'end\b')


def default_selectors(text, *, forms=_DEFAULT_FORMS, declarations=_DEFAULT_DECL):
    """(`text` with each explicit default declaration blanked, {selector: board namespace}) for comment-stripped source.

    Line count is preserved. A declaration is consumed only once per selector, only at column 0 directly inside the
    board's namespace, and only when the next non-blank line starts a new command at column 0 (so no continuation
    line can change the value) and the previous one is not a modifier or attribute line. The rest of the file,
    including any second declaration or any other mention of the selector, is left for the refusal checks.

    `forms`/`declarations` select WHICH declarations are consumed, and default to the explicit defaults, so every
    existing caller is unchanged. `declared_readout` passes `_MEASURED_FORMS` to recognise the measured readout under
    exactly this discipline rather than a second, looser one."""
    lines = text.split('\n')
    consumed = {}
    scopes = []
    prefixes = ['']                                          # prefixes[-1] is the joined namespace; O(1) per line
    for i, line in enumerate(lines):
        stripped = line.strip()
        if (m := _NAMESPACE.fullmatch(stripped)):
            scopes.append(m[1])
            prefixes.append(f'{prefixes[-1]}.{m[1]}' if prefixes[-1] else m[1])
        elif _SECTION.match(stripped):
            scopes.append('')
            prefixes.append(prefixes[-1])
        elif _END.match(stripped) and scopes:
            scopes.pop()
            prefixes.pop()
        namespace = prefixes[-1]
        found = re.match(r"def[ \t]+(submitted\w+|slicedAdd(?![\w'])|phaseProductEntry(?![\w']))", line)       # column 0 only
        if not found or found[1] not in declarations or found[1] in consumed or namespace not in forms[found[1]][1]:
            continue
        rest = '\n'.join(lines[i:i + 2]) + '\n'
        match = declarations[found[1]].match(rest)
        if not match:
            continue
        span = match.group(0).count('\n')                      # lines the declaration occupies
        end = i + (span if span else 1)
        following = next((l for l in lines[end:] if l.strip()), None)
        previous = next((l.strip() for l in reversed(lines[:i]) if l.strip()), '')
        if (following is not None and not _COMMAND_START.match(following)) or _MODIFIER_LINE.match(previous):
            continue
        consumed[found[1]] = namespace
        for j in range(i, end):
            lines[j] = ''
    return '\n'.join(lines), consumed


def without_default_selectors(text):
    """Comment-stripped source with the explicit default selector declarations removed (see `default_selectors`)."""
    return default_selectors(text)[0]


# A refusal has to name WHICH cause refused, because the causes need different participant actions: a
# non-default profile is a valid request this route does not accept, a
# mis-written default only has to be rewritten, and a bare mention has to be deleted. The leading
# sentence of each message is the anchor the rest of the repository matches on and never changes; the
# cause follows it after a colon. Classification happens only AFTER the refusal is decided, so nothing
# here changes which sources are accepted or refused.
SHIPPED_FULL_RUN_FORM = 'def submittedFullRunDesign : Shor.FullRunDesign := .reference'
#: The leading sentence of every full-run source refusal. The cause follows it after a colon and states the rule
#: that failed, so the participant knows what to change.
FULL_RUN_REFUSAL = 'submittedFullRunDesign is not accepted as written'
#: The one readout declaration a full-run design is accepted beside, as a participant writes it.
MEASURED_READOUT_FORM = 'def submittedDesign : Shor.SubmissionDesign := { readout := .semiclassical }'
#: The message says what the gate checks -- `import A B` with both modules approved is accepted, because `validate`
#: only tests membership and never `len(modules)`: every module named on an `import` line, however many
#: there are, must be an approved template module, and every `import` must be in the header. The leading clause
#: ("imports must be the approved template modules") is the anchor other code matches on and is unchanged.
IMPORT_REFUSAL = 'Policy.lean imports must be the approved template modules, in the file\'s header'
SHIPPED_COMPARATOR_FORM = 'def submittedComparator : Shor.ComparatorChoice := .scratch'
#: The leading sentence of every comparator source refusal; the cause follows it after a colon.
COMPARATOR_REFUSAL = 'submittedComparator is not accepted as written'
#: The HRS-PP-hybrid comparator's one shipped declaration (accepted, and priced by the comparator overlay).
SHIPPED_HYBRID_FORM = 'def submittedComparator : Shor.ComparatorChoice := .hrsPPHybrid'
_HYBRID_FORM_RULE = ('one public `def` at column 0 directly inside `namespace PolicySubmission`, with the repo type, the '
                     'value on the same line, nothing continuing it on the next line, no attribute or modifier line '
                     'before it, and declared exactly once')
#: Why a non-default comparator value is refused: the hybrid is accepted in its shipped form only, on the PhaseProduct
#: board (PhaseTripleProduct has no comparator option).
COMPARATOR_SHIPPED_ONLY = (f'the HRS-PP-hybrid comparator is accepted only in its shipped form `{SHIPPED_HYBRID_FORM}` '
                           f'({_HYBRID_FORM_RULE}), on the PhaseProduct board')
SHIPPED_ROUTE_FORM = 'def submittedScaledCatalyticRoute : Shor.ScaledCatalyticRoute := .inPlaceMultiply'
#: Why a non-default catalytic a = -M route is refused: it is offered only with the hybrid, in its shipped form. Lean's
#: source rule `Shor.OptIn.scaledRouteOn` names every route beside the hybrid with or without a catalytic `comparator`
#: family; beside the scratch comparator a non-default route names nothing (ForShor@183ae1ce OptIn.lean:308-316).
ROUTE_SHIPPED_ONLY = ('a non-default route (`.leafY`, `.extendedHalf`, `.partialProductKicks`) is accepted only beside '
                      f'`{SHIPPED_HYBRID_FORM}` (Lean\'s `Shor.OptIn.scaledRouteOn`: beside the scratch comparator the '
                      'a = -M transform is the `scratch` family\'s, so the route names nothing), as '
                      f'{_HYBRID_FORM_RULE}')
SHIPPED_STEP3_FORM = 'def submittedHybridStep3 : Shor.HybridStep3 := .borrowedHelper'
#: Why the flag-carry Step 3 is refused when it is not in its shipped form, or not beside the hybrid.
STEP3_SHIPPED_ONLY = ('the flag-carry Step 3 (`.flagCarry`) is accepted only beside '
                      f'`{SHIPPED_HYBRID_FORM}`, as `def submittedHybridStep3 : Shor.HybridStep3 := .flagCarry`, '
                      f'{_HYBRID_FORM_RULE}')
#: Why a cutting approximate CT is refused when it is not the recognised literal, or not beside the hybrid.
APPROX_CT_SHIPPED_ONLY = ('`submittedHybridApproxCT` is accepted only beside '
                          f'`{SHIPPED_HYBRID_FORM}`, as one structure literal on the line of its declaration that sets '
                          'only cutoff slots -- `t1`, `t2`, `t5` to `some (.truncated t)`, `some (.leadingBit t)` or '
                          '`some (.classic m)`, '
                          '`wide`, `carry`, `accum`, `low` to `some t` (each may be `none`) -- with t and m numerals, as '
                          f'{_HYBRID_FORM_RULE}')

#: The PhaseProduct leaf (`def submittedPhaseLeaf : Shor.PhaseLeaf := ...`). The name and its framework module are held
#: here, once, so a rename is mechanical. The leaf's own module is an assumption of this gate until the verifier ships it;
#: the full-run framework (`Shor.RotationBackend`, `Shor.ErrorCeiling`) is admitted beside a leaf as well.
LEAF_SELECTOR_NAME = 'submittedPhaseLeaf'
LEAF_IMPORT = 'ForShor.ShorVerification.Framework.PhaseLeaf'
SHIPPED_LEAF_DEFAULT_FORM = 'def submittedPhaseLeaf : Shor.PhaseLeaf := .rotations .rossSelinger'
#: The signed-product leaf (`submittedPhaseLeaf := .signedProduct`), a working name held here once for this layer (the other
#: layers hold their own: `export_v2/signed_product_leaf.py`, the Lean constructor, the site's leaf schemas).
SHELL_LEAF_CTOR = 'signedProduct'
SHELL_LEAF_FORM = 'signed_product'
SHELL_LEAF_CLASS = 'R:' + 'signed-product'      # the stem of the refusal ids of this leaf
#: The leading sentence of every leaf source refusal; the cause follows it after a colon.
LEAF_REFUSAL = 'submittedPhaseLeaf is not accepted as written'
LEAF_SHIPPED_ONLY = ('a PhaseProduct leaf is accepted only as one public `def submittedPhaseLeaf : Shor.PhaseLeaf := ...` '
                     'at column 0 directly inside `namespace PolicySubmission`, the value on the line of its declaration '
                     'and one of `.rotations .m` (m one of `.rossSelinger`, `.fallback`, `.mixedFallback`, `.direct`), '
                     f'`.uniform`, `.{SHELL_LEAF_CTOR}`, `.cma ⟨u, s, by decide, by decide, by decide⟩`, `.cma ⟨..⟩ (some k)` or '
                     '`.cma ⟨..⟩ (some k) .m` with numerals, nothing continuing it, no attribute or modifier line before '
                     'it, declared exactly once and mentioned nowhere else')

#: Why a comparator selector declared both as its explicit default and in a non-default shipped form is refused.
SELECTOR_TWICE = ('`{selector}` is declared twice, at lines {first} and {second} (its explicit default and a non-default '
                  'value); a selector is declared exactly once, so keep the one you mean and delete the other')

#: Per selector: the shipped declaration, the noun for a non-default value, the noun for the default, the route that
#: does qualify it, and the pattern that recognises the default VALUE. `evaluation/intake_v2.py` classifies
#: `submittedDesign` and `submittedPrimitive` through `selector_cause` below, so these three rows are the one place
#: the source gate, the hosted intake and the publisher re-check agree about what each selector means.
_SELECTOR_CAUSES = {
    'submittedFullRunDesign': (SHIPPED_FULL_RUN_FORM, 'full-run design', 'full run',
                               'a full-run design is accepted only beside the semiclassical readout declaration '
                               f'`{MEASURED_READOUT_FORM}`, and this file does not declare it',
                               re.compile(rf"(?:\.|{_SHOR}FullRunDesign\.)reference(?![\w'])")),
    'submittedPrimitive': ('def submittedPrimitive : Shor.PrimitiveSynthesis := .rossSelinger', 'primitive synthesis',
                           'Ross-Selinger primitive synthesis',
                           'the standalone primitive qualification runs locally and does not publish, so a scored submission does not declare it',
                           re.compile(rf"(?:\.|{_SHOR}PrimitiveSynthesis\.)rossSelinger(?![\w'])")),
    'submittedDesign': ('def submittedDesign : Shor.SubmissionDesign := { readout := .coherent }', 'submission design',
                        'coherent readout design',
                        'a submission design is accepted only as the coherent default '
                        '`def submittedDesign : Shor.SubmissionDesign := { readout := .coherent }` or the semiclassical '
                        f'readout `{MEASURED_READOUT_FORM}` (or the `where` form of either), as one public `def` at '
                        'column 0 directly inside the board\'s namespace, declared once',
                        re.compile(r"(?:\.|(?:Shor\.)?Readout\.)coherent(?![\w'])")),
    'submittedComparator': (SHIPPED_COMPARATOR_FORM, 'comparator', 'scratch comparator', COMPARATOR_SHIPPED_ONLY,
                            re.compile(rf"(?:\.|{_SHOR}ComparatorChoice\.)scratch(?![\w'])")),
    'submittedScaledCatalyticRoute': (SHIPPED_ROUTE_FORM, 'catalytic a = -M route', 'route A', ROUTE_SHIPPED_ONLY,
                                      re.compile(rf"(?:\.|{_SHOR}ScaledCatalyticRoute\.)inPlaceMultiply(?![\w'])")),
    'submittedHybridStep3': (SHIPPED_STEP3_FORM, 'hybrid Step 3', 'borrowed-helper Step 3', STEP3_SHIPPED_ONLY,
                             re.compile(rf"(?:\.|{_SHOR}HybridStep3\.)borrowedHelper(?![\w'])")),
    'submittedPhaseLeaf': (SHIPPED_LEAF_DEFAULT_FORM, 'PhaseProduct leaf', 'Ross-Selinger rotations leaf', LEAF_SHIPPED_ONLY,
                           re.compile(rf"(?:\.|{_SHOR}PhaseLeaf\.)rotations[ \t]+(?:\.|{_SHOR}RotationBackend\.)"
                                      rf"rossSelinger(?![\w'])")),
}
_SELECTOR_TOKEN = {name: re.compile(rf"(?<![\w']){name}(?![\w'])") for name in _SELECTOR_CAUSES}
_SELECTOR_DECLARATION = {name: re.compile(
    r"^[ \t]*(?:@\[[^\]]*\][ \t]*|(?:private|protected|noncomputable|unsafe|partial|nonrec|scoped|local)[ \t]+)*"
    rf"(?:def|abbrev|instance|structure|inductive)[ \t]+{name}(?![\w'])(?P<rest>.*)$") for name in _SELECTOR_CAUSES}


def _shipped_form_rule(selector):
    """The clause that says what the shipped form is, naming the board namespace(s) Lean reads the selector in."""
    # A tree file has its own namespace rule (`validate_tree`), so the clause names the policy boards only.
    boards = tuple(b for b in _DEFAULT_FORMS[selector][1] if b != 'TreePolicySubmission')
    where = (f'`namespace {boards[0]}`' if len(boards) == 1
             else ' or '.join(f'`namespace {board}`' for board in boards))
    return (f'one public `def` at column 0 directly inside {where}, with the repo type, the value on the same line, '
            'nothing continuing it on the next line, no attribute or modifier line before it, and declared exactly once')


def _declaration_span(lines, index):
    """`(first, end)` line indices of the declaration starting at `lines[index]`: it runs until the next non-blank
    line that starts a command at column 0 (or the end of the text)."""
    end = index + 1
    while end < len(lines) and not (lines[end].strip() and not lines[end][0].isspace()):
        end += 1
    return index, end


def _declared_value(lines, index):
    """The value of the declaration at `lines[index]`, continuation lines included: everything after its first `:=`
    (or `where`), whitespace-collapsed. Empty when the declaration states no value."""
    first, end = _declaration_span(lines, index)
    text = '\n'.join(lines[first:end])
    split = re.search(r":=|(?<![\w'])where(?![\w'])", text)
    return ' '.join(text[split.end():].split()) if split else ''


def selector_cause(residual, selector='submittedFullRunDesign'):
    """(line number, cause) for the first `selector` left after its explicit default declaration is consumed.

    Part of the intake contract: `evaluation/intake_v2.py` imports this to classify `submittedDesign` and
    `submittedPrimitive` with the same three classes this gate uses for `submittedFullRunDesign`, so the two cannot
    disagree about which cause refused. `residual` is comment-stripped, default-stripped source; both transformations
    preserve the line count, so the number is the participant's own line. Three classes, three participant actions:
    qualify elsewhere, rewrite, or delete. Nothing here decides whether a source is refused -- only why."""
    shipped, value_noun, default_noun, route, default_value = _SELECTOR_CAUSES[selector]
    found = _SELECTOR_TOKEN[selector].search(residual)
    number = residual.count('\n', 0, found.start()) + 1
    declaration = _SELECTOR_DECLARATION[selector].match(residual.split('\n')[number - 1])
    if declaration is None:
        return number, ('the name is used here but does not declare a selector, and an ordinary submission may not '
                        'mention it at all; remove the mention')
    # The value is the WHOLE declaration, not only its first line: a structure literal written on the lines after
    # `:=` (the natural way to write a design) was otherwise read as an empty value and told it "selects the default".
    value = _declared_value(residual.split('\n'), number - 1)
    if value and not default_value.search(value):
        return number, (f'this declaration selects the non-default {value_noun} `{value}`, and {route}')
    return number, (f'this declaration selects the default {default_noun}, but not in the shipped form '
                    f'`{shipped}` ({_shipped_form_rule(selector)}); rewrite it, or omit it, and the '
                    'ordinary route accepts the policy')


#: The two readout designs. `coherent` is the default and the only one an ordinary submission may declare;
#: `semiclassical` is the measured design that `evaluation/export_v2/readout_overlay.py` prices and that the intake
#: compiles only under `--qualify-readout`.
READOUTS = ('coherent', 'semiclassical')

#: The leading sentence of the refusal for an unrecognised `submittedDesign`. It is `evaluation/intake_v2.py`'s own
#: `refuse_unqualified_design` anchor: the verifier job decides the readout BEFORE the build and the intake decides it
#: again DURING the build, and the two must not tell a participant two different things about the same line.
READOUT_REFUSAL = 'submittedDesign is not accepted as written'
#: The cause for the semiclassical readout, declared correctly, on a check that does not price the readout.
READOUT_UNPRICED_CAUSE = 'this declaration selects the semiclassical readout, and this check was run without the readout'


def declared_readout(source):
    """Which readout design `source` declares: one of `READOUTS`. Raises `ValueError` for anything else.

    `scripts/policy_verifier.py` needs this answer BEFORE it builds, because the measured design is the one whose
    build takes `--qualify-readout` and an ordinary submission must take the build it takes today, unchanged. So the
    answer has to come from the source and nothing else; recognition is lexical only (nothing is run) and Lean still
    decides validity.

    Three answers, no fourth:

      * `coherent` -- the declaration is omitted, OR it is the explicit default `{ readout := .coherent }`, which
        is identical to omission. Both leave no `submittedDesign` in the residual.
      * `semiclassical` -- the measured declaration, in the one shipped form, consumed by the same walker under the
        same discipline (`default_selectors`).
      * `ValueError` -- anything else: another value, a mis-written default, a bare mention, a second declaration.
        The path is REFUSED rather than guessed, and the cause is `selector_cause`'s, so the pre-build refusal names
        the same line and the same participant action the intake's own refusal would have named.
    """
    text = strip_lean_comments(source)
    residual = without_default_selectors(text)
    if not _SELECTOR_TOKEN['submittedDesign'].search(residual):
        return 'coherent'                             # omitted, or the explicit default: the same build either way
    measured, consumed = default_selectors(text, forms=_MEASURED_FORMS, declarations=_MEASURED_DECL)
    if 'submittedDesign' in consumed and not _SELECTOR_TOKEN['submittedDesign'].search(measured):
        return 'semiclassical'
    number, cause = selector_cause(residual, 'submittedDesign')
    raise ValueError(f'{READOUT_REFUSAL}: line {number}, {cause}')


#: The one non-default full-run declaration this gate admits: a public `def` at column 0 directly inside
#: `namespace PolicySubmission`, typed with the repo's type, whose value (which may continue on the following
#: indented lines) Lean then type-checks and serializes. Any declaration the pinned
#: verifier will serialize is admitted, bound to the source, and ONLY beside the semiclassical readout declaration -- the
#: verifier itself emits a design only on the measured route (`--readout submitted`).
_DESIGN_DECL = re.compile(rf"def[ \t]+submittedFullRunDesign[ \t]*:[ \t]*{_SHOR}FullRunDesign[ \t]*(?::=|where)(?![\w'])")
#: Field and constructor names of the full-run record OUTSIDE what the verifier serializes, and the qualified profiles,
#: each of which selects a multiplier topology, a rotation backend or a phase-product step route other than catalytic.
#: A source naming one is refused BY NAME here, before anything is built. A phase-product step is admitted only as
#: `stepN := some (.catalytic ⟨..⟩)` (or the explicit default `some .rossSelinger`); Lean then type-checks it and
#: serializes it under `phase_product`. `exponent` is refused too: under the semiclassical readout the exponent QFT is
#: replaced by measured feed-forward phases, so there is no exponent QFT to choose
#: (`evaluation/export_v2/readout_qft_overlay.py`).
_STEP_ADMITTED = r"some[ \t]*(?:\([ \t]*(?:(?:Shor\.)?PhaseBackend)?\.catalytic(?![\w'])|(?:(?:Shor\.)?PhaseBackend)?\.rossSelinger(?![\w']))"
_REFUSED_AXES = (
    ('multiplier|quotientStream|splitCompare', 'a multiplier topology'),
    ('quotient\\w*|split\\w*', 'a profile'),
    ('dataRotations|workRotations|scratchRotations|exponentRotations', 'a per-family rotation backend'),
    (rf"(?:step1|step2|step4|step5)(?![ \t]*:=[ \t]*{_STEP_ADMITTED})", 'a phase-product step backend'),
    ('synthesis', 'a synthesis method other than fallback, mixedFallback, direct or rossSelinger'),
    ('fallback|mixedFallback|direct|selectiveKick', 'a rotation or phase-step backend'),
    ('exponent', 'the `exponent` QFT family (the semiclassical readout replaces that QFT by measured phases)'),
)
#: The `comparator` QFT family names the HRS-PP-hybrid's comparator transforms, so it is refused BY NAME unless the
#: hybrid is declared in its shipped form (Lean then decides the family's value, `Shor.OptIn`). Its rotation backend
#: (`comparatorRotations`) likewise.
_COMPARATOR_AXIS = ('comparator|comparatorRotations', 'the `comparator` QFT family (it names the HRS-PP-hybrid '
                                                      f'comparator transforms, and is accepted only beside `{SHIPPED_HYBRID_FORM}`)')
#: Synthesis methods: a QFT family's rotations may take a method, written `<family>Rotations := some .<method>` inside
#: the design literal (`data`, `work`, `scratch`; also `comparator` beside the hybrid, where Lean refuses `scratch` by
#: name); so may every site, `synthesis := some .<method>`, and a phase-product step, `stepN := some .<method>` (beside
#: the hybrid it names the hybrid's own step products). The methods are `fallback`, `mixedFallback`, `direct` and the
#: explicit default `rossSelinger`. Only these exact field assignments are blanked before the axes are read, so the same names anywhere
#: else (and `exponentRotations`) stay refused by `_REFUSED_AXES`. Lean decides the rest (`Shor.OptIn.fallbackNotCatalytic`,
#: `comparatorScratchFamily`, `comparatorFamilyNeedsHybrid`), and the consumer prices it
#: (`fallback_overlay`).
_FALLBACK_FAMILIES = ('data', 'work', 'scratch')
_HYBRID_FALLBACK_FAMILIES = ('data', 'work', 'scratch', 'comparator')   # scratch: Lean refuses it by name
_SYNTHESIS_METHODS = r"(?:fallback|mixedFallback|direct|rossSelinger)"


def _fallback_rotation(families):
    return re.compile(rf"(?<![\w'.])(?:{'|'.join(families)})Rotations[ \t]*:=[ \t]*some[ \t]*"
                      rf"(?:\.|{_SHOR}RotationBackend\.){_SYNTHESIS_METHODS}(?![\w'])")


#: The global method and a step's method, blanked like a family's.
_GLOBAL_SYNTHESIS = re.compile(rf"(?<![\w'.])synthesis[ \t]*:=[ \t]*some[ \t]*(?:\.|{_SHOR}RotationBackend\.)"
                               rf"{_SYNTHESIS_METHODS}(?![\w'])")
_STEP_SYNTHESIS = re.compile(rf"(?<![\w'.])(?:step1|step2|step4|step5)[ \t]*:=[ \t]*some[ \t]*"
                             rf"(?:\.|{_SHOR}PhaseBackend\.)(?:fallback|mixedFallback|direct)(?![\w'])")


def _synthesis_assignment(families, hybrid):
    """The synthesis-method field assignments the gate admits, as one pattern."""
    parts = [_fallback_rotation(families).pattern, _GLOBAL_SYNTHESIS.pattern, _STEP_SYNTHESIS.pattern]
    return re.compile("|".join(f"(?:{p})" for p in parts))


def _synthesis_method(families, value):
    """The first assignment in `value` that names a synthesis method (the explicit Ross-Selinger default is not one), or
    None."""
    return next((m for m in _synthesis_assignment(families, False).finditer(value)
                 if not m[0].rstrip().endswith('rossSelinger')), None)


#: The full-board primitive's one published form (`intake_v2.FULL_BOARD_PRIMITIVE_FORM`): catalyticB2, beside which an
#: approximate-QFT driver (Lean's `Shor.OptIn.aqftExclusive`) is refused by name. A global synthesis method beside it is
#: priced on the rotations it does not kick (Lean's `primitiveGlobalSynthesis`, lifted).
_FULL_BOARD_B2 = re.compile(rf"^def[ \t]+submittedPrimitive[ \t]*:[ \t]*{_SHOR}PrimitiveSynthesis[ \t]*:=[ \t]*"
                            rf"(?:\.|{_SHOR}PrimitiveSynthesis\.)catalyticB2[ \t]*$", re.M)


def full_board_b2_declared(text):
    """Whether comment-stripped `text` declares `submittedPrimitive := .catalyticB2` in its one published form."""
    return _FULL_BOARD_B2.search(text) is not None


#: The full-board primitives' shipped declaration lines (`intake_v2.FULL_BOARD_PRIMITIVE_FORMS`): catalyticB2, priced by
#: `export_v2.full_board_primitive`, and adaptiveB3, priced by `export_v2.full_board_b3`.
FULL_BOARD_PRIMITIVE_LINES = {
    'catalyticB2': 'def submittedPrimitive : Shor.PrimitiveSynthesis := .catalyticB2',
    'adaptiveB3': 'def submittedPrimitive : Shor.PrimitiveSynthesis := .adaptiveB3',
}


def declared_full_board_primitive(source):
    """The primitive (`'catalyticB2'` or `'adaptiveB3'`) that `source` declares in the shipped form
    (`FULL_BOARD_PRIMITIVE_LINES`) as its only mention of `submittedPrimitive`, directly inside
    `namespace PolicySubmission` (a tree's `TreePolicySubmission`, or `PTPPolicySubmission`), with nothing continuing it; None for omission, the
    explicit default and any other mention (left to the intake's standing primitive refusal).

    The one recogniser of the form: `evaluation/intake_v2.py` (`full_board_primitive_declared`) reads the source with it,
    and `scripts/policy_verifier.py` asks for the readout route's build exactly when it answers, so the verifier job and
    the intake cannot disagree about which build a line asks for. Lexical only; Lean decides validity."""
    residual = without_default_selectors(strip_lean_comments(source))
    token = re.compile(r"(?<![\w'])submittedPrimitive(?![\w'])")
    lines = residual.split('\n')
    found = [i for i, line in enumerate(lines) if token.search(line)]
    if len(found) != 1:
        return None
    namespace = []
    for earlier in lines[:found[0]]:
        if (m := re.fullmatch(r'namespace[ \t]+(\S+)[ \t]*', earlier)):
            namespace.append(m.group(1))
        elif re.fullmatch(r'section(?:[ \t]+\S+)?[ \t]*', earlier):
            namespace.append('')                       # `end` closes the innermost scope, a section included
        elif re.fullmatch(r'end(?:[ \t]+\S+)?[ \t]*', earlier) and namespace:
            namespace.pop()
    namespace = [name for name in namespace if name]   # a section does not change the namespace
    continued = found[0] + 1 < len(lines) and lines[found[0] + 1][:1].isspace() and lines[found[0] + 1].strip()
    # freeing:F3 begin
    if namespace == ['PTPPolicySubmission'] and not continued:
        # A PhaseTripleProduct policy's `.catalyticB2` (priced as the triple board's own option, `ptp_primitive_overlay`)
        # and its `.adaptiveB3` (the AF-B3 kick form, `shave_kick.price_ptp`): both rank on the triple board.
        line = lines[found[0]].rstrip()
        return next((name for name, form in FULL_BOARD_PRIMITIVE_LINES.items() if line == form), None)
    # freeing:F3 end
    if namespace not in (['PolicySubmission'], ['TreePolicySubmission']) or continued:
        return None
    line = lines[found[0]].rstrip()
    return next((name for name, form in FULL_BOARD_PRIMITIVE_LINES.items() if line == form), None)


# The PhaseProduct leaf's shipped forms, recognised by the same walker under the same discipline as the other selectors.
# The method labels are the full-run design's (`Shor.RotationBackend.label`).
LEAF_METHOD_LABELS = {'rossSelinger': 'ross_selinger', 'fallback': 'fallback', 'mixedFallback': 'mixed_fallback',
                      'direct': 'direct'}
_LEAF_CTOR = rf'(?:\.|{_SHOR}PhaseLeaf\.)'
_LEAF_METHOD = rf"(?:\.|{_SHOR}RotationBackend\.)(?:rossSelinger|fallback|mixedFallback|direct)(?![\w'])"
_LEAF_CEILING = (r'⟨[ \t]*\d+[ \t]*,[ \t]*\d+[ \t]*,[ \t]*by[ \t]+decide[ \t]*,[ \t]*by[ \t]+decide[ \t]*,[ \t]*by[ \t]+decide'
                 r'[ \t]*⟩')
_LEAF_BITS = r'(?:\([ \t]*some[ \t]+\d+[ \t]*\)|none)'
_LEAF_VALUE = (rf"(?:{_LEAF_CTOR}rotations[ \t]+{_LEAF_METHOD}|{_LEAF_CTOR}uniform(?![\w'])|{_LEAF_CTOR}{SHELL_LEAF_CTOR}(?![\w'])"
               rf"|{_LEAF_CTOR}cma[ \t]+{_LEAF_CEILING}(?:[ \t]+{_LEAF_BITS}(?:[ \t]+{_LEAF_METHOD})?)?)")
_LEAF_FORMS = {'submittedPhaseLeaf': (rf':[ \t]*{_SHOR}PhaseLeaf[ \t]*:=[ \t]*{_LEAF_VALUE}', _BOARDS)}
_LEAF_DECL = {name: re.compile(rf'def[ \t]+{name}[ \t]*{form}[ \t]*(?:\n|\Z)') for name, (form, _) in _LEAF_FORMS.items()}
LEAF_SELECTOR = re.compile(rf"(?<![\w']){LEAF_SELECTOR_NAME}(?![\w'])")
_LEAF_PARSE = re.compile(
    rf"def[ \t]+{LEAF_SELECTOR_NAME}[ \t]*:[ \t]*{_SHOR}PhaseLeaf[ \t]*:=[ \t]*{_LEAF_CTOR}(?P<form>rotations|uniform|cma|{SHELL_LEAF_CTOR})"
    rf"(?:[ \t]+(?:\.|{_SHOR}RotationBackend\.)(?P<method>\w+))?"
    r"(?:[ \t]+⟨[ \t]*(?P<units>\d+)[ \t]*,[ \t]*(?P<scale>\d+)[^⟩]*⟩)?"
    r"(?:[ \t]+(?:\([ \t]*some[ \t]+(?P<bits>\d+)[ \t]*\)|(?P<none>none)))?"
    rf"(?:[ \t]+(?:\.|{_SHOR}RotationBackend\.)(?P<rest>\w+))?[ \t]*$")


#: A cma leaf that names `rest` without `maxLeafBits` (`.cma ⟨..⟩ .m`), refused by its own name (Lean's `leafRest`).
_LEAF_REST_ALONE = re.compile(rf"def[ \t]+{LEAF_SELECTOR_NAME}[ \t]*:[ \t]*{_SHOR}PhaseLeaf[ \t]*:=[ \t]*{_LEAF_CTOR}cma[ \t]+"
                              rf"{_LEAF_CEILING}[ \t]+{_LEAF_METHOD}[ \t]*$")


def _leaf_line(text):
    """The (1-based number, line) of the column-0 leaf declaration in `text`."""
    return next((n, line) for n, line in enumerate(text.split('\n'), 1) if re.match(rf'def[ \t]+{LEAF_SELECTOR_NAME}\b', line))


#: What a rotations or cma leaf is not priced beside (Lean's `leafAttestable`, `R:leaf-design`): a multiplier topology
#: and a `selectiveKick` step.
_LEAF_DESIGN_TOKENS = re.compile(r"(?<![\w'])(multiplier|quotientStream|splitCompare|selectiveKick)(?![\w'])")


#: Every field of Lean's `Shor.FullRunDesign` record; a `where` design beside a leaf may name only these.
_FULL_RUN_RECORD_FIELDS = (
    'multiplier', 'data', 'work', 'scratch', 'exponent', 'dataRotations', 'workRotations', 'scratchRotations',
    'exponentRotations', 'step1', 'step2', 'step4', 'step5', 'comparator', 'comparatorRotations', 'synthesis')


def _leaf_design_problem(text):
    """Why the declared full-run design is not one a rotations or cma leaf is priced beside, or None: it names a
    multiplier topology or a `selectiveKick` step, or it is not a structure literal (a qualified profile or a name, which
    may set a topology this gate cannot read)."""
    residual = without_default_selectors(text)
    if not FULL_RUN_SELECTOR.search(residual):
        return None
    number, _cause = selector_cause(residual, 'submittedFullRunDesign')
    value = _declared_value(residual.split('\n'), number - 1) or ''
    # Shor.ShaveRule.leafAttestableOn recognizes CMA on these five profiles.
    # Keep the independent checks for zero thresholds, rest, readout and step overrides.
    if _shave_quotient_profile(text, value) in _QUOTIENT_PRICED:
        _, line = _leaf_line(text)
        leaf = _LEAF_PARSE.fullmatch(line.rstrip())
        if leaf and leaf['form'] == 'cma':
            return None
    if (hit := _LEAF_DESIGN_TOKENS.search(value)):
        return f'the full-run design names `{hit[0]}`'
    # `_declared_value` drops the `where` keyword, so the form is read off the declaration itself. A `where` design is the
    # same record as the brace literal (Lean elaborates both to a `FullRunDesign`), so it is held to the same reading:
    # plain `field := value` lines of the record, nothing copied or spread.
    first, end = _declaration_span(residual.split('\n'), number - 1)
    where = re.search(r":=|(?<![\w'])where(?![\w'])", '\n'.join(residual.split('\n')[first:end]))
    if where and where[0] == 'where':
        if value.strip() and (problem := _design_literal_problem(value, True, _FULL_RUN_RECORD_FIELDS)) is not None:
            return f'the full-run design `{value.strip()}` is not a structure literal ({problem})'
        return None
    if value.strip() and not value.strip().startswith('{'):
        return f'the full-run design `{value.strip()}` is not a structure literal (a profile may set a multiplier topology)'
    return None


def _printing_leaf_declared(text):
    """Whether `text` declares a rotations (non-default) or cma leaf in a shipped form (lexical; refusals are
    `check_leaf_selector`'s)."""
    line = next((ln for ln in text.split('\n') if re.match(rf'def[ \t]+{LEAF_SELECTOR_NAME}\b', ln)), None)
    m = _LEAF_PARSE.match(line.rstrip()) if line is not None else None
    return m is not None and (m['form'] in ('cma', SHELL_LEAF_CTOR) or (m['form'] == 'rotations' and m['method'] != 'rossSelinger'))


#: Fields of the full-run design that build a QFT family or a catalytic step of their own (the signed-product leaf is not priced
#: beside them: those constructions carry their own leaves). A synthesis method on a step or a family's rotations is allowed.
_SHELL_STEP_CATALYTIC = re.compile(r"(?<![\w'.])step[1245][ \t]*:=[ \t]*some[ \t]*\(?[ \t]*(?:\.|" + _SHOR + r"PhaseBackend\.)catalytic")


def _shell_design_problem(text):
    """Why the declared full-run design is not one the signed-product leaf is priced beside, or None: the design problems
    of every leaf (`_leaf_design_problem`) or a catalytic phase-product step (a designed QFT family has no leaf product, so
    the families' own designs stay admitted beside the leaf)."""
    if (why := _leaf_design_problem(text)):
        return why
    residual = without_default_selectors(text)
    if not FULL_RUN_SELECTOR.search(residual):
        return None
    number, _cause = selector_cause(residual, 'submittedFullRunDesign')
    value = _declared_value(residual.split('\n'), number - 1) or ''
    if _SHELL_STEP_CATALYTIC.search(value):
        return 'the full-run design names a catalytic phase-product step'
    return None


def _leaf_design_guard(text):
    """Lean's `leafAttestable` before the full-run gate's own axis rule, so the refusal carries the leaf's class."""
    if _printing_leaf_declared(text) and (why := _leaf_design_problem(text)):
        raise ValueError(f'{LEAF_REFUSAL}: line {_leaf_line(text)[0]}, R:leaf-design: {why} (Lean\'s leafAttestable); every '
                         'other step backend and every QFT family\'s rotation backend overrides the leaf on its own sites')


def check_leaf_selector(text):
    """The PhaseProduct leaf's selector gate, for comment-stripped source. Returns None when the source declares no leaf
    (omitted, or the explicit default `.rotations .rossSelinger`, which prints nothing), else the declaration:
    `{"form": "rotations", "method": <label>}`, `{"form": "uniform"}` or `{"form": "cma", "units", "scale",
    "maxLeafBits", "rest"}`. Raises `ValueError` with `LEAF_REFUSAL` and the cause otherwise: any other spelling or
    mention (`selector_cause`'s three classes), a second declaration, a `uniform` or `cma` leaf on the PhaseTripleProduct board
    (`R:leaf-ptp`), `rest` without `maxLeafBits` (`R:leaf-rest`), a leaf beside `submittedPrimitive := .catalyticB2`
    (`R:leaf-twice`), and a uniform or cma leaf beside an approximating driver, or any leaf beside a driver on the
    reference multiplication (`R:leaf-aqft`). Recognition is lexical; Lean decides validity."""
    defaults = default_selectors(text)[1]
    rest, consumed = default_selectors(without_default_selectors(text), forms=_LEAF_FORMS, declarations=_LEAF_DECL)
    if LEAF_SELECTOR_NAME in consumed and LEAF_SELECTOR_NAME in defaults:
        raise ValueError(f'{LEAF_REFUSAL}: {_twice(text, LEAF_SELECTOR_NAME)}')
    if LEAF_SELECTOR.search(rest):
        number, cause = selector_cause(rest, LEAF_SELECTOR_NAME)
        if _LEAF_REST_ALONE.match(rest.split('\n')[number - 1].rstrip()):
            cause = 'R:leaf-rest: `rest` is the method of the leaves wider than `maxLeafBits`, so it needs `(some k)`'
        raise ValueError(f'{LEAF_REFUSAL}: line {number}, {cause}')
    if LEAF_SELECTOR_NAME not in consumed and LEAF_SELECTOR_NAME not in defaults:
        return None
    number, line = _leaf_line(text)
    # freeing:F2 begin
    if consumed.get(LEAF_SELECTOR_NAME) == 'PTPPolicySubmission' and (m_ptp := _LEAF_PARSE.match(line.rstrip())) is not None \
            and m_ptp['form'] == 'rotations':
        # A PhaseTripleProduct policy takes a `rotations` leaf only (Lean's `Shor.OptIn.ptpLeafForm`); the explicit default
        # `.rotations .rossSelinger` is omission. A declared primitive beside a printing leaf is `R:leaf-twice`
        # (`Shor.OptIn.ptpLeafTwice`).
        if m_ptp['method'] == 'rossSelinger':
            return None
        if _SELECTOR_TOKEN['submittedPrimitive'].search(without_default_selectors(text)):
            raise ValueError(f'{LEAF_REFUSAL}: line {number}, R:leaf-twice: `submittedPrimitive` and `submittedPhaseLeaf` '
                             'both choose the leaf of a PhaseTripleProduct run; declare one of them')
        return {'form': 'rotations', 'method': LEAF_METHOD_LABELS[m_ptp['method']]}
    # freeing:F2 end
    if consumed.get(LEAF_SELECTOR_NAME) == 'PTPPolicySubmission':
        if (m_shell := _LEAF_PARSE.match(line.rstrip())) is not None and m_shell['form'] == SHELL_LEAF_CTOR:
            if _declares_shave(text):
                raise ValueError(SHAVE_PTP_LEAF_REFUSAL)     # Lean af/build15 `leaf_ptp`, word for word, beside `.shave`
            raise ValueError(f'{LEAF_REFUSAL}: line {number}, {SHELL_LEAF_CLASS}-ptp: the signed-product leaf is a PhaseProduct '
                             'construction, priced on the PhaseProduct and full order-finding boards; a PhaseTripleProduct policy '
                             'takes a `rotations` leaf only')
        # freeing:F2 begin
        raise ValueError(f'{LEAF_REFUSAL}: line {number}, R:leaf-ptp: a PhaseTripleProduct policy takes a `rotations` leaf only '
                         '(`.rotations .fallback`, `.rotations .mixedFallback` or `.rotations .direct`); a `uniform` or `cma` leaf is '
                         'a PhaseProduct construction, priced on the PhaseProduct and full order-finding boards. Declare a rotations '
                         'leaf, or remove it')
        # freeing:F2 end
    if LEAF_SELECTOR_NAME in defaults:      # Lean's `leafTwice p l = (p == .rossSelinger || l.isDefault)`: the explicit default
        return None                         # leaf is omission, so it passes beside B2 as it does beside anything
    if full_board_b2_declared(text):
        raise ValueError(f'{LEAF_REFUSAL}: line {number}, R:leaf-twice: `submittedPrimitive := .catalyticB2` is the '
                         'uniform leaf (`submittedPhaseLeaf := .uniform`), and a run has one leaf; declare one of them')
    m = _LEAF_PARSE.match(line.rstrip())
    form = m['form']
    if form == 'rotations':
        method = LEAF_METHOD_LABELS[m['method']]
        declared = None if method == 'ross_selinger' else {'form': 'rotations', 'method': method}
    elif form == 'uniform':
        declared = {'form': 'uniform'}
    elif form == SHELL_LEAF_CTOR:
        declared = {'form': SHELL_LEAF_FORM}
    else:
        if m['none'] and m['rest'] and m['rest'] != 'rossSelinger':  # Lean's `leafRest`: `.cma _ none r => r == .rossSelinger`
            raise ValueError(f'{LEAF_REFUSAL}: line {number}, R:leaf-rest: `rest` is the method of the leaves wider than '
                             '`maxLeafBits`, so it needs `(some k)`')
        if m['bits'] is not None and int(m['bits']) == 0:
            raise ValueError(f'{LEAF_REFUSAL}: line {number}, R:leaf-max-leaf-bits: a cma leaf\'s `maxLeafBits` must be '
                             'at least 1 (Lean\'s leafMaxLeafBits)')
        declared = {'form': 'cma', 'units': int(m['units']), 'scale': int(m['scale']),
                    'maxLeafBits': int(m['bits']) if m['bits'] else None,
                    'rest': LEAF_METHOD_LABELS[m['rest']] if m['rest'] else 'ross_selinger'}
    if declared is not None and declared['form'] == SHELL_LEAF_FORM and (why := _shell_design_problem(text)):
        raise ValueError(f'{LEAF_REFUSAL}: line {number}, {SHELL_LEAF_CLASS}-design: {why}; the signed-product leaf is priced on '
                         'the reference multiplication and the HRS-PP-hybrid with the board\'s own QFT and step constructions')
    if declared is not None and declared['form'] in ('rotations', 'cma') and (why := _leaf_design_problem(text)):
        raise ValueError(f'{LEAF_REFUSAL}: line {number}, R:leaf-design: {why} (Lean\'s leafAttestable); every other '
                         'step backend and every QFT family\'s rotation backend overrides the leaf on its own sites')
    if declared is not None and check_aqft_selector(text):
        # freeing:C1 begin -- beside the hybrid the driver is its cuts: every leaf form is priced there
        # freeing:C4 begin -- on the reference multiplication a rotations leaf and the uniform form are priced (`export_v2.aqft_leaf`);
        # the cma form is not built there (`export_v2.aqft_primitive` / C5: no driver-patched cma reference)
        if declared['form'] == SHELL_LEAF_FORM:
            raise ValueError(f'{LEAF_REFUSAL}: line {number}, {SHELL_LEAF_CLASS}-aqft: a signed-product leaf is declared beside an '
                             'approximate-QFT driver (`submittedAqftDriver`), and that pair is not priced together; '
                             'remove one of them')
        if not hybrid_declared(text) and declared['form'] == 'cma':
        # freeing:C4 end
        # freeing:C1 end
            if _declares_shave(text):
                return declared       # M1 #18: beside `.shave` the cma leaf is a kick form of the mixed run (`_shave_beside`)
            raise ValueError(f'{LEAF_REFUSAL}: line {number}, R:leaf-aqft: a {declared["form"]} leaf is declared beside an '
                             'approximate-QFT driver (`submittedAqftDriver`), and that pair is not priced together; '
                             'remove one of them')
        # freeing:C5 end
        # freeing:C4 end
    return declared


def uniform_leaf_declared(text):
    """Whether comment-stripped `text` declares `submittedPhaseLeaf := .uniform` (the catalyticB2 leaf) in its shipped
    form. Recognition only; refusals are `check_leaf_selector`'s."""
    rest, consumed = default_selectors(without_default_selectors(text), forms=_LEAF_FORMS, declarations=_LEAF_DECL)
    if LEAF_SELECTOR_NAME not in consumed or LEAF_SELECTOR.search(rest):
        return False
    m = _LEAF_PARSE.match(_leaf_line(text)[1].rstrip())
    return m is not None and m['form'] == 'uniform'


def leaf_mentioned(text):
    """Whether comment-stripped `text` declares the leaf in a recognised form (the explicit default included)."""
    return (LEAF_SELECTOR_NAME in default_selectors(text)[1]
            or LEAF_SELECTOR_NAME in default_selectors(without_default_selectors(text), forms=_LEAF_FORMS,
                                                       declarations=_LEAF_DECL)[1])


def declared_leaf(source):
    """The PhaseProduct leaf `source` declares (`check_leaf_selector`'s answer), or ValueError."""
    return check_leaf_selector(strip_lean_comments(source))


#: A Step 4 synthesis method, which beside the HRS-PP-hybrid names a product the hybrid removes (Lean's
#: `Shor.OptIn.comparatorStep4Method`).
_STEP4_METHOD = re.compile(rf"(?<![\w'.])step4[ \t]*:=[ \t]*some[ \t]*(?:\.|{_SHOR}PhaseBackend\.)(?:fallback|mixedFallback|direct)(?![\w'])")


#: An explicit Ross-Selinger phase-product step (`stepN := some .rossSelinger`), and any `step4` field.
_RS_STEP = re.compile(rf"(?<![\w'.])step[1245][ \t]*:=[ \t]*some[ \t]*(?:\.|{_SHOR}PhaseBackend\.)rossSelinger(?![\w'])")
_STEP4_FIELD = re.compile(r"(?<![\w'.])step4[ \t]*:=")
#: Lean's `Shor.OptIn.primitiveDefaultStep`: the uniform leaf's document must stay the legacy catalyticB2 one.
PRIMITIVE_DEFAULT_STEP = ('submittedPrimitive := .catalyticB2 (or submittedPhaseLeaf := .uniform) is refused together '
                          'with an explicit `stepN := some .rossSelinger` (Shor.OptIn.primitiveDefaultStep, '
                          'R:primitive-default-step): the document must stay the legacy catalyticB2 one, which drops that '
                          'line, so it cannot override the primitive on that step. Remove the line; a synthesis-method '
                          'step override (fallback, mixedFallback, direct) is accepted beside the primitive.')
#: Lean's `Shor.OptIn.leafHybridStep4Field`.
LEAF_HYBRID_STEP4 = ('submittedComparator := .hrsPPHybrid is refused together with a `step4` field beside a rotations or '
                     'cma submittedPhaseLeaf (Shor.OptIn.leafHybridStep4Field, R:leaf-design): the leaf covers the '
                     "hybrid's own Step 4 products, and the `step4` field names the scratch comparator's work x scratch "
                     'product, which the hybrid removes, so it is not an override of the hybrid\'s Step 4. Remove `step4` '
                     'from submittedFullRunDesign.')
#: Lean's `Shor.OptIn.leafDeclaredSemiclassical`.
LEAF_DECLARED_SEMICLASSICAL = (
    # freeing:G3 begin
    'submittedFullRunDesign is refused beside submittedPhaseLeaf on this readout (Shor.OptIn.leafDeclaredSemiclassical, '
    'R:semiclassical): the readout is not declared in a form this check reads, so the design is not priced beside the '
    'leaf. Omit submittedDesign for the coherent readout, or declare `readout := .semiclassical` exactly as the '
    'template does; the leaf and the design are offered beside either.')
    # freeing:G3 end


def _design_beside_leaf_guard(text, number, value):
    """Lean's `primitiveDefaultStep` and `leafHybridStep4Field` on a declared full-run design's value: an explicit
    Ross-Selinger step beside catalyticB2 (either spelling), and any `step4` field beside the hybrid with a rotations or
    cma leaf. Each is refused by Lean's class."""
    # freeing:H6 begin
    # An explicit Ross-Selinger step beside catalyticB2 (or the uniform leaf) keeps its rotations as rotations: priced by
    # `export_v2.steps_compose` / the primitive's `keep_rs`, no longer refused beside the semiclassical readout (Lean's
    # `bodyBesideLeaf?` keeps the line). The coherent reference run keeps the refusal.
    if (full_board_b2_declared(text) or uniform_leaf_declared(text)) and (step := _RS_STEP.search(value)) \
            and (not _measured_readout_declared(text)
                 or (hybrid_declared(text) and any(m[0].startswith('step4') for m in _RS_STEP.finditer(value)))):
        raise ValueError(f'{FULL_RUN_REFUSAL}: line {number}, `{step[0]}`: {PRIMITIVE_DEFAULT_STEP}')
    # freeing:H6 end
    # freeing:H5 begin -- a `step4` field beside the hybrid and a printing leaf names the hybrid's own Step 4 products when it is a
    # synthesis method (Ross-Selinger included); a catalytic or kick step4 is refused beside the hybrid by the catalytic-step rule
    # of `check_full_run_selector`, so the guard that stood here is lifted
    # freeing:H5 end


#: The fields of `Shor.FullRunDesign` a full-run design may set: the three QFT families the reference topology has, the
#: four phase-product steps (each admitted above only as catalytic, a synthesis method or the explicit default) and the
#: global `synthesis` method. Every other field (`multiplier`, `exponent`) is outside what the verifier serializes; the
#: `*Rotations` are admitted only as the synthesis assignments above.
_DESIGN_FIELDS = ('data', 'work', 'scratch', 'step1', 'step2', 'step4', 'step5', 'synthesis')
#: Beside the HRS-PP-hybrid, a design may also set the `comparator` family. A catalytic phase-product step is refused
#: beside the hybrid by name in `check_full_run_selector` (`_CATALYTIC_STEP`), so only the explicit default step remains.
_HYBRID_DESIGN_FIELDS = _DESIGN_FIELDS + ('comparator',)
#: Beside the COHERENT readout (no `submittedDesign`, or its explicit default) the one design offered is the
#: `exponent` QFT family alone -- the coherent run keeps its exponent IQFT -- for the reference multiplier and the hybrid
#: alike (Lean's `Shor.OptIn.attestableOn`; `FullRunDesign.coherentBody?`).
_COHERENT_DESIGN_FIELDS = ('exponent',)
#: Beside the coherent readout AND the HRS-PP-hybrid a design may instead hold synthesis methods alone (Lean's
#: `FullRunDesign.methodsOnly`): the global method, the data, work and comparator families' rotations, and the hybrid's
#: Step 1, 2 and 5 products. No QFT choice, catalytic step, Step 4 method or exponent family; the coherent run's exponent
#: IQFT is reached by the global method.
_COHERENT_METHOD_FIELDS = ('synthesis', 'step1', 'step2', 'step5', 'dataRotations', 'workRotations', 'comparatorRotations')
# freeing:G1 begin
#: A `scratch` field of a design (the family or its rotation backend). The HRS-PP-hybrid has no scratch register, so beside it
#: the coherent readout does not take one (the old rule's refusal stands).
_COMPARATOR_NAMED = re.compile(r"(?<![\w'.])submittedComparator(?![\w'])")
_HYBRID_NO_SCRATCH = re.compile(r"(?<![\w'.])scratch(?:Rotations)?(?![\w'])")


#: Lean's `coherentOffered` (`FullRunDesign.coherentSynthesisOnly || coherentWideOnly`), read off the literal: the exponent family or
#: its rotation backend is set, or some synthesis field is set and no phase-product step is catalytic. A design that sets QFT
#: families (or catalytic steps) alone beside the coherent readout has no Lean form, so the gate keeps the old refusal for it.
_COHERENT_EXPONENT_SET = re.compile(r"(?<![\w'.])(?:exponent|exponentRotations)(?![\w'])")
_COHERENT_SYNTHESIS_SET = re.compile(
    r"(?<![\w'.])(?:synthesis|(?:data|work|scratch|comparator)Rotations|step[1245])[ \t]*:=[ \t]*some")


def _coherent_offered(value):
    if _COHERENT_EXPONENT_SET.search(value):
        return True
    return bool(_COHERENT_SYNTHESIS_SET.search(value)) and not _CATALYTIC_STEP.search(value)


def _freed_coherent_fields(hybrid, rotation_families):
    """The fields a design may set beside the coherent readout: the fields the semiclassical readout offers (with the
    hybrid's `comparator` family and the rotation backends of `rotation_families`), and the exponent family with its
    rotation backend."""
    return (_HYBRID_DESIGN_FIELDS if hybrid else _DESIGN_FIELDS) + tuple(f'{f}Rotations' for f in rotation_families) \
        + ('exponent', 'exponentRotations')
# freeing:G1 end
#: The `exponent` axis of `_REFUSED_AXES`, which the coherent readout lifts.
_EXPONENT_AXIS = _REFUSED_AXES[-1]
#: A phase-product step set to the catalytic route. It is priced on the reference multiplier's Step 1/2/4/5 products, so
#: it is refused by name beside the HRS-PP-hybrid (Lean's `Shor.OptIn.comparatorCatalyticStep`) and beside a
#: rotation-fallback backend (Lean's `FullRunDesign.body?` has no body for the two together).
_CATALYTIC_STEP = re.compile(rf"(?<![\w'])(?:step1|step2|step4|step5)(?=[ \t]*:=[ \t]*some[ \t]*\([ \t]*"
                             rf"(?:(?:Shor\.)?PhaseBackend)?\.catalytic(?![\w']))")
_OPEN = {'(': ')', '[': ']', '{': '}', '⟨': '⟩'}
_CLOSE = frozenset(_OPEN.values())


def _design_literal_problem(value, where, fields=_DESIGN_FIELDS):
    """Why `value` (a design declaration's value, whitespace-collapsed) is not a plain structure literal that sets only the QFT
    families -- `{ data := .., work := .., scratch := .. }`, or `where` and the same fields -- or None when it is one.

    Reading the fields off the text is only sound when the text IS the literal: a name (`def d := { multiplier := .. }` and then
    `submittedFullRunDesign := d`), a call, or a `{ base with .. }` copy can carry fields this gate cannot see. A family's own
    value cannot (the three are typed `Option QftChoice`), so bracketed text is skipped and only the field names at the
    literal's own level are read. This refuses what the gate cannot read; Lean still decides validity."""
    text = value.strip()
    braced = text.startswith('{')
    if braced == where:
        return 'it is not a structure literal `{ data := .., work := .., scratch := .. }`' if not where else \
            'it is written with `where` but starts a brace literal'
    level, stack, own = (1 if braced else 0), [], []
    for index, char in enumerate(text):
        if char in _OPEN:
            if len(stack) == level:
                own.append(' ')                                # a nested group stands in for one token
            stack.append(_OPEN[char])
        elif char in _CLOSE:
            if not stack or stack.pop() != char:
                return 'its brackets do not match'
            if braced and not stack and index != len(text) - 1:
                return 'it continues after the closing brace of the literal'
        elif len(stack) == level:
            own.append(char)
    if stack:
        return 'its brackets do not match'
    flat = ''.join(own)
    if re.search(r"(?<![\w'.])with(?![\w'.])", flat):
        return 'it copies another record with `with`, whose fields this gate cannot read'
    names = re.findall(r"(?<![\w'.])([A-Za-z_][\w'.]*)[ \t]*:=", flat)
    if (unknown := next((n for n in names if n not in fields), None)) is not None:
        return (f'it sets the field `{unknown}`, which is not one of the QFT families '
                + ', '.join(f'`{f}`' for f in fields))
    if not names:
        return 'it sets no field'
    return None


def _measured_readout_declared(text):
    """True when `text` (comment-stripped) declares the semiclassical readout in its one shipped form."""
    measured, consumed = default_selectors(text, forms=_MEASURED_FORMS, declarations=_MEASURED_DECL)
    return 'submittedDesign' in consumed and not _SELECTOR_TOKEN['submittedDesign'].search(measured)


def _coherent_readout_declared(text):
    """True when `text` (comment-stripped) declares the coherent readout: no `submittedDesign`, or its explicit default
    (the same reading as `declared_readout`'s first answer)."""
    return not _SELECTOR_TOKEN['submittedDesign'].search(without_default_selectors(text))


# freeing:audit-fix F-6 begin -- Lean's `Shor.OptIn.fallbackNotCatalytic` and `Shor.OptIn.aqftNotStacked`, read off the design literal
_FIELD_START = re.compile(r"(?<![\w'.])([A-Za-z_][\w'.]*)[ \t]*:=")
_CATALYTIC_CHOICE = re.compile(r"(?<![\w'])\.catalytic(?![\w'])|(?<![\w'])QftBackend\.catalytic(?![\w'])")
_NON_EXACT_CHOICE = re.compile(r"(?<![\w'])(?:\.|QftTarget\.)approximate(?![\w'])|(?<![\w'])(?:\.|QftBackend\.)catalytic(?![\w'])")
_METHOD_VALUE = re.compile(r"some[ \t]*(?:\.|(?:Shor\.)?RotationBackend\.)(fallback|mixedFallback|direct)(?![\w'])")
_ROLE_FAMILY = {'work': 'work', 'dataCarry': 'data', 'scratch': 'scratch'}


def _design_fields(value):
    """`{field: value text}` of a design literal's own level (`value` is the declaration's value, whitespace-collapsed, and a
    literal `_design_literal_problem` has already accepted): a brace literal, or the fields after `where`."""
    text = value.strip()
    if text.startswith('{'):
        text = text[1:text.rfind('}')]
    depth, level = 0, []
    for char in text:
        level.append(depth)
        depth += 1 if char in _OPEN else -1 if char in _CLOSE else 0
    marks = [m for m in _FIELD_START.finditer(text) if level[m.start()] == 0]
    return {m[1]: text[m.end():(marks[i + 1].start() if i + 1 < len(marks) else len(text))].strip().rstrip(',').strip()
            for i, m in enumerate(marks)}


def _driver_roles(text):
    """The roles the declared approximate-QFT driver approximates (a role set to anything but `.exact`), `[]` for none."""
    line = next((l for l in text.split('\n') if re.match(r'def[ \t]+submittedAqftDriver\b', l)), None)
    if line is None:
        return []
    return [m[1] for m in re.finditer(r"(work|dataCarry|scratch)[ \t]*:=[ \t]*([^\s,}]+)", line)
            if not (m[2] == '.exact' or m[2].endswith('AqftChoice.exact'))]


def check_design_pairs(text, value, number):
    """Two refusals Lean makes by name that the gate left to the build: a catalytic QFT choice on a family whose own rotation
    backend names a synthesis method (`R:fallback-catalytic`), and a driver role beside the family it builds with a
    non-default choice (`R:aqft-stacked`). Read off a design literal the gate has accepted; a value it cannot classify is
    left to Lean. Raises `ValueError`."""
    fields = _design_fields(value)
    for family in ('exponent', 'data', 'work', 'scratch', 'comparator'):
        method = _METHOD_VALUE.search(fields.get(f'{family}Rotations', ''))
        if method and _CATALYTIC_CHOICE.search(fields.get(family, '')):
            raise ValueError(f'{FULL_RUN_REFUSAL}: line {number}, R:fallback-catalytic: the `{family}` QFT family is catalytic and its '
                             f'rotation backend names the method `{method[1]}`; a catalytic family applies its kept phases as exact '
                             'additions into the shared phase gradient, so it has no synthesised rotation for a method to synthesise. '
                             "Drop that family's rotation backend, or use the Ross-Selinger backend for the family")
    for role in _driver_roles(text):
        family = _ROLE_FAMILY[role]
        if _NON_EXACT_CHOICE.search(fields.get(family, '')):
            raise ValueError(f'{FULL_RUN_REFUSAL}: line {number}, R:aqft-stacked: the approximate-QFT driver approximates its `{role}` role, '
                             f'which builds the same transforms as the `{family}` QFT family, and this declaration also sets that family to a '
                             "catalytic or approximate choice. Remove the family's choice or the driver's role")
# freeing:audit-fix F-6 end


#: The five named profiles of `Shor.ShaveRule.shaveQuotient`, on the semiclassical readout only.
_QUOTIENT_PROFILE = re.compile(r"(?:(?:Shor\.)?FullRunDesign)?\.(quotientExact|quotientCatalytic|quotientBandedDataCatalyticWork|"
                               r"quotientFallbackDataCatalyticWork|quotientStep2Fallback)")
_QUOTIENT_PRICED = ("quotientExact", "quotientCatalytic", "quotientBandedDataCatalyticWork",      # lane Q hand-off:
                   "quotientFallbackDataCatalyticWork", "quotientStep2Fallback")                # the four kick labels


def _shave_quotient_profile(text, value):
    """The quotient-stream profile `value` names beside the shipped `.shave` declaration, or None."""
    if not _declares_shave(text):
        return None
    m = _QUOTIENT_PROFILE.fullmatch(value.strip())
    return m[1] if m else None


# freeing:H3 begin -- the selective kick on Step 2 or Step 4 (`export_v2/kick_overlay.py`; Lean `PhaseBackend.selectiveKick`)
#: THE NAME, held once for this layer (the other layers hold their own: the pricer's `kick_overlay.BACKEND`, the archive's
#: `KICK_BACKEND`, the Lean constructor `selectiveKick`).
KICK_CTOR = 'selectiveKick'
KICK_CLASS = 'R:' + 'kick'      # the stem of the refusal ids of this option
KICK_MIN_BITS, KICK_MAX_BITS, KICK_DEFAULT_BITS = 4, 32, 32
_KICK_SHELL = r"shell[ \t]*:=[ \t]*(?:\.|" + _SHOR + r"KickShell\.)signedProduct[ \t]*"
_KICK_RECORD = (r"\{[ \t]*(?:maxGradientBits[ \t]*:=[ \t]*(?P<bits>\d+)[ \t]*(?:,[ \t]*" + _KICK_SHELL + r")?|" + _KICK_SHELL + r")?\}")
#: `step4 := some .selectiveKick`, `step4 := some (.selectiveKick)`, `step4 := some (.selectiveKick {})` and
#: `step4 := some (.selectiveKick { maxGradientBits := 8 })` (the record may also name the one shell, `shell := .signedProduct`).
_KICK_ASSIGN = re.compile(
    r"(?<![\w'.])(?P<step>step[1245])[ \t]*:=[ \t]*some[ \t]*(?:"
    r"\([ \t]*(?:\.|" + _SHOR + r"PhaseBackend\.)" + KICK_CTOR + r"(?![\w'])(?:[ \t]*" + _KICK_RECORD + r")?[ \t]*\)"
    r"|(?:\.|" + _SHOR + r"PhaseBackend\.)" + KICK_CTOR + r"(?![\w']))")


#: A QFT family field of the design (a rotation backend `<family>Rotations` is a synthesis method, refused by `-method`).
_KICK_QFT_FAMILY = re.compile(r"(?<![\w'])(?:data|work|scratch|exponent|comparator)[ \t]*:=")


def declared_kicks(value):
    """`{step: maxGradientBits}` of the selective kicks a design literal `value` assigns (`{}` for none), each in one of the forms of
    `_KICK_ASSIGN`; a step other than Step 2 or Step 4 (`-step`) and a bit count outside 4 to 32 (`-bits`) are refused by name."""
    out = {}
    for m in _KICK_ASSIGN.finditer(value):
        step = m['step']
        if step not in ('step2', 'step4'):
            raise ValueError(f'{KICK_CLASS}-step: `{m[0]}` names a selective kick on {step}; a selective kick is offered on Step 2 '
                             'and Step 4 (the uncontrolled, fixed-coefficient products)')
        bits = int(m['bits']) if m['bits'] else KICK_DEFAULT_BITS
        if not KICK_MIN_BITS <= bits <= KICK_MAX_BITS:
            raise ValueError(f'{KICK_CLASS}-bits: `{m[0]}` sets maxGradientBits to {bits}; a selective kick is offered with '
                             f'{KICK_MIN_BITS} to {KICK_MAX_BITS} gradient bits')
        out[step] = bits
    return out


def _strip_kicks(text, value):
    """`(value with each kick assignment replaced by the explicit default `stepN := some .rossSelinger`, {step: bits})`, after the
    pairs a kick is not priced with are refused by name: it needs the semiclassical readout and the reference topology, and is not
    priced beside the HRS-PP-hybrid, an approximate-QFT driver, a full-board primitive, a PhaseProduct leaf or the sliced adder.
    A value with no kick is returned unchanged."""
    kicks = declared_kicks(value)
    if not kicks:
        return value, kicks
    named = ', '.join(sorted(kicks))
    if not _measured_readout_declared(text):
        raise ValueError(f'{KICK_CLASS}-route: a selective kick on {named} is priced beside the semiclassical readout (the measured run) '
                         'only; declare it, or remove the kick')
    if (hybrid_declared(text) or full_board_b2_declared(text) or uniform_leaf_declared(text) or _printing_leaf_declared(text)
            or check_aqft_selector(text)):
        raise ValueError(f'{KICK_CLASS}-design: a selective kick on {named} is not priced beside the HRS-PP-hybrid, a full-board '
                         'primitive, an approximate-QFT driver or a PhaseProduct leaf; remove one of them')
    stripped = _KICK_ASSIGN.sub(lambda m: f"{m['step']} := some .rossSelinger", value)
    if _CATALYTIC_STEP.search(stripped):
        raise ValueError(f'{KICK_CLASS}-design: a selective kick on {named} is not priced beside a catalytic phase-product step')
    if _KICK_QFT_FAMILY.search(stripped):
        raise ValueError(f'{KICK_CLASS}-design: a selective kick on {named} is priced beside no QFT family choice and no multiplier '
                         'topology; remove the family')
    if _synthesis_method(_HYBRID_FALLBACK_FAMILIES, stripped):
        raise ValueError(f'{KICK_CLASS}-method: a selective kick on {named} is not priced beside a synthesis method (the global one, a '
                         "family's or a step's); remove the method")
    return stripped, kicks
# freeing:H3 end


def check_full_run_selector(text):
    """The full-run selector gate, for comment-stripped source. Returns True when the source declares a full-run
    design that is accepted, False when it declares none (omitted, or the explicit default `.reference`).

    A design is accepted only when ALL hold, and is otherwise refused with `FULL_RUN_REFUSAL` and the rule that failed:
      * its value names only the per-family QFT choice on the reference topology (`_REFUSED_AXES` names the rest);
      * the semiclassical readout is declared in its shipped form (the verifier emits a design on no other build),
        or the coherent readout is declared (omitted, or its explicit default) and the literal sets the `exponent`
        family and nothing else (`_COHERENT_DESIGN_FIELDS`; the verifier prints it with `--readout submitted`);
      * exactly one `def submittedFullRunDesign : Shor.FullRunDesign := ...` at column 0 directly inside
        `namespace PolicySubmission`, with no attribute or modifier line before it, and the name mentioned nowhere
        else (so the declaration Lean serializes is the one this gate read).
    Lean still decides validity (`FullRunDesign.qftOnly`) and the compiled body is converted fail-closed
    (`evaluation/export_v2/full_run_design.py`)."""
    residual = without_default_selectors(text)
    found = FULL_RUN_SELECTOR.search(residual)
    if not found:
        return False
    _leaf_design_guard(text)
    number, cause = selector_cause(residual, 'submittedFullRunDesign')
    lines = residual.split('\n')
    index = number - 1
    value = _declared_value(lines, index)
    if _SELECTOR_DECLARATION['submittedFullRunDesign'].match(lines[index]) is None or not value \
            or _SELECTOR_CAUSES['submittedFullRunDesign'][4].search(value):
        # A bare mention (remove it) or the default written another way (rewrite it): the cause already says which.
        raise ValueError(f'{FULL_RUN_REFUSAL}: line {number}, {cause}')
    try:      # freeing:H3 (a kick is read here, then the literal is ruled on without it)
        value, _kicks = _strip_kicks(text, value)
    except ValueError as error:
        raise ValueError(f'{FULL_RUN_REFUSAL}: line {number}, {error}') from None
    _design_beside_leaf_guard(text, number, value)
    if (quotient := _shave_quotient_profile(text, value)) is not None:
        # every priced profile on a policy and on a tree (lane Q Q15: Lean prints the tree's kick labels, `TreeCell.attestKick`)
        if quotient not in _QUOTIENT_PRICED:
            raise ValueError(f'{FULL_RUN_REFUSAL}: line {number}, the quotient-stream profile `{quotient}` names a catalytic or '
                             'banded QFT family, which is not priced beside the ancilla-free PhaseProduct yet '
                             '(R:shave-quotient-pending); `quotientExact` is')
        if not _measured_readout_declared(text):
            raise ValueError(f'{FULL_RUN_REFUSAL}: line {number}, {cause}')
        return _full_run_declaration_form(text, residual, lines, index, number)
    hybrid = hybrid_declared(text)
    # A design naming the exponent family beside the coherent readout takes the coherent rule below; every other
    # design is ruled on exactly as before.
    coherent = _coherent_readout_declared(text) and bool(re.search(rf"(?<![\w'])(?:{_EXPONENT_AXIS[0]})(?![\w'])", value))
    refused = tuple(a for a in _REFUSED_AXES if not (coherent and a is _EXPONENT_AXIS))
    # The synthesis-method assignments the gate admits are set aside before the axis rule.
    rotation_families = _HYBRID_FALLBACK_FAMILIES if hybrid else _FALLBACK_FAMILIES
    axes = _synthesis_assignment(rotation_families, hybrid).sub(' ', value)
    # freeing:G2 begin
    if _coherent_readout_declared(text):
        axes = _synthesis_assignment(('exponent',), hybrid).sub(' ', axes)    # `exponentRotations := some <method>` names a site there
    # freeing:G2 end
    # `comparatorRotations` is named before the rotation-value rule so that, without the hybrid, it is refused as the
    # comparator family it is, not as an anonymous `fallback`.
    for pattern, what in (() if hybrid else (('comparatorRotations', _COMPARATOR_AXIS[1]),)) + refused + \
            (() if hybrid else (_COMPARATOR_AXIS,)):
        if (hit := re.search(rf"(?<![\w'])(?:{pattern})(?![\w'])", axes)):
            raise ValueError(f'{FULL_RUN_REFUSAL}: line {number}, this declaration selects the non-default full-run '
                             f'design `{value}`, which names {what} (`{hit[0]}`); a full-run design chooses only the '
                             'data, work and scratch QFT families (Ross-Selinger or catalytic, exact or approximate), '
                             'catalytic phase-product steps and synthesis methods (fallback, mixedFallback, direct) on the '
                             'reference topology')
    if (step := _CATALYTIC_STEP.search(value)):
        # freeing:A1 begin
        # Beside the hybrid a catalytic Step 1, 2 or 5 is the reference macro (`export_v2.steps_compose.project_hybrid`); a
        # catalytic Step 4 names the scratch comparator's product, which the hybrid removes, and stays refused.
        if hybrid and (not _measured_readout_declared(text) or full_board_b2_declared(text) or uniform_leaf_declared(text)
                       or _printing_leaf_declared(text) or any(m[0] == 'step4' for m in _CATALYTIC_STEP.finditer(value))):
            raise ValueError(f'{FULL_RUN_REFUSAL}: line {number}, this declaration sets a catalytic phase-product step '
                             f'(`{step[0]}`) beside `{SHIPPED_HYBRID_FORM}`; a catalytic step is priced on the reference '
                             "multiplier's Step 1, 2, 4 and 5 products, and the HRS streamed comparator builds its own, so "
                             'remove the step or keep the scratch comparator')
        # freeing:A1 end
        # freeing:E1 begin
        # A catalytic step beside a synthesis method is priced as one expected price on the step's deterministic base
        # (`fallback_overlay.priced_of` over the composed block); the refusal of the pair is lifted beside the measured
        # readout, where the composed price is built (the coherent reference run keeps its refusal text).
        # freeing:G2 begin -- on the coherent readout the exponent's rotation backend is a method site too
        if (not _measured_readout_declared(text) or _printing_leaf_declared(text)) \
                and (rotation := _synthesis_assignment(
                    rotation_families + (('exponent',) if _coherent_readout_declared(text) else ()), hybrid).search(value)):
        # freeing:G2 end
            raise ValueError(f'{FULL_RUN_REFUSAL}: line {number}, this declaration sets a catalytic phase-product step '
                             f'(`{step[0]}`) together with a synthesis method (`{rotation[0]}`), and the two are '
                             'not priced together; remove one of them')
        # freeing:E1 end
    # freeing:A2 begin -- a method on step4 beside the hybrid names the hybrid's own P4 sites (`export_v2/hybrid_compose.py`
    # split_rotations); the refusal that stood here (`_STEP4_METHOD` beside `hybrid`) is lifted, a catalytic step4 stays
    # refused by the catalytic-step rule above
    # freeing:A2 end
    if check_aqft_selector(text):
        # freeing:C2 begin
        # A catalytic step beside the driver is priced in ONE division of the pool (`export_v2.steps_compose.project_driver`:
        # the driver's allowance, the families' and the steps' carved together, the gradient prepared once); on the hybrid the
        # driver is its cuts, carved once, and the steps beside them are `project_hybrid`'s: no longer refused.
        # freeing:C2 end
        # freeing:C4 begin
        # A synthesis method beside the reference driver is priced on the driver-patched census; a method on a family a
        # driver role builds is refused by Lean (`Shor.OptIn.aqftSynthesis`) and by the intake (`R:aqft-synthesis`).
        # freeing:C4 end
        pass
    first, end = _declaration_span(lines, index)
    where = re.search(r":=|(?<![\w'])where(?![\w'])", '\n'.join(lines[first:end]))[0] == 'where'
    # freeing:G1 begin
    freed_coherent = _coherent_readout_declared(text) and not (
        (hybrid or _COMPARATOR_NAMED.search(text)) and _HYBRID_NO_SCRATCH.search(value)) and (
        where or value.lstrip().startswith('{'))                # a value that is no structure literal keeps the old refusal
    # freeing:integration begin -- beside the coherent readout (the reference run as the HRS-PP-hybrid) a design the Lean superset does
    # not offer (`coherentOffered`: QFT families or catalytic steps alone, no exponent family and no method) keeps the old refusal
    if freed_coherent and not _coherent_offered(value):
        freed_coherent = False
    # freeing:integration end
    # freeing:G1 end
    coherent_methods = False
    if hybrid and not coherent and not freed_coherent and _coherent_readout_declared(text) and _synthesis_method(rotation_families, value):
        if (problem := _design_literal_problem(value, where, _COHERENT_METHOD_FIELDS)) is not None:
            raise ValueError(f'{FULL_RUN_REFUSAL}: line {number}, beside the coherent readout and `{SHIPPED_HYBRID_FORM}` a '
                             f'full-run design holds synthesis methods alone (`synthesis`, `dataRotations`, `workRotations`, '
                             f'`comparatorRotations`, and `step1`, `step2`, `step5`), and this declaration does not: {problem}')
        coherent_methods = True
    # freeing:G1 begin
    if freed_coherent:
        # Beside the coherent readout a design is ruled on as beside the semiclassical one (`fields` below), with the
        # `exponent` family and its rotation backend added: the exponent register's inverse QFT is a site of that run.
        # The one exception stays refused above by the old rule: `scratch` beside the hybrid, which has no scratch register.
        if (problem := _design_literal_problem(value, where, _freed_coherent_fields(hybrid, rotation_families))) is not None:
            raise ValueError(f'{FULL_RUN_REFUSAL}: line {number}, this declaration cannot be read as a design: {problem}; a '
                             'full-run design is written as one structure literal that sets only the QFT families, '
                             '`{ data := some ⟨..⟩, work := some ⟨..⟩, scratch := some ⟨..⟩ }` (or the same fields after `where`)')
        coherent, coherent_methods = False, True
    # freeing:G1 end
    if not _measured_readout_declared(text) and not coherent and not coherent_methods:
        if _printing_leaf_declared(text):
            raise ValueError(f'{FULL_RUN_REFUSAL}: line {number}, {LEAF_DECLARED_SEMICLASSICAL}')
        raise ValueError(f'{FULL_RUN_REFUSAL}: line {number}, {cause}')
    fields = (_HYBRID_DESIGN_FIELDS if hybrid else _DESIGN_FIELDS) + tuple(f'{f}Rotations' for f in rotation_families)
    if coherent:
        # Beside the coherent readout the literal sets the exponent family and nothing else.
        if (problem := _design_literal_problem(value, where, _COHERENT_DESIGN_FIELDS)) is not None:
            raise ValueError(f'{FULL_RUN_REFUSAL}: line {number}, beside the coherent readout a full-run design chooses '
                             f'only the `exponent` QFT family, and this declaration cannot be read as one: {problem}; '
                             'write `{ exponent := some ⟨..⟩ }`, or declare the semiclassical readout for a design on '
                             'the data, work and scratch families')
    elif not coherent_methods and (problem := _design_literal_problem(value, where, fields)) is not None:
        raise ValueError(f'{FULL_RUN_REFUSAL}: line {number}, this declaration cannot be read as a design: {problem}; a full-run '
                         'design is written as one structure literal that sets only the QFT families, '
                         '`{ data := some ⟨..⟩, work := some ⟨..⟩, scratch := some ⟨..⟩ }` (or the same fields after `where`)')
    check_design_pairs(text, value, number)      # freeing:audit-fix F-6
    return _full_run_declaration_form(text, residual, lines, index, number)


def _full_run_declaration_form(text, residual, lines, index, number):
    """The declaration-form rule every accepted full-run design meets (one public def at column 0 inside
    `namespace PolicySubmission`, no modifier, declared once, mentioned nowhere else). Returns True or raises."""
    namespace = []
    for line in lines[:index]:
        stripped = line.strip()
        if (m := _NAMESPACE.fullmatch(stripped)):
            namespace.append(m[1])
        elif _SECTION.match(stripped):
            namespace.append('')
        elif _END.match(stripped) and namespace:
            namespace.pop()
    previous = next((l.strip() for l in reversed(lines[:index]) if l.strip()), '')
    first, end = _declaration_span(lines, index)
    rest = residual[:sum(len(l) + 1 for l in lines[:first])] + '\n'.join(lines[end:])
    if (not _DESIGN_DECL.match(lines[index]) or '.'.join(p for p in namespace if p) not in _PP_BOARDS
            or _MODIFIER_LINE.match(previous) or FULL_RUN_SELECTOR.search(rest)):
        raise ValueError(f'{FULL_RUN_REFUSAL}: line {number}, a full-run design is accepted only as one public '
                         '`def submittedFullRunDesign : Shor.FullRunDesign := ...` at column 0 directly inside '
                         '`namespace PolicySubmission`, with no attribute or modifier line before it, declared exactly '
                         'once and mentioned nowhere else, and this declaration is not that form')
    # The explicit default `.reference` is blanked before this design is read, so without this check a file declaring both
    # would pass (as for the comparator selectors); it is refused by name.
    if 'submittedFullRunDesign' in default_selectors(text)[1]:
        raise ValueError(f'{FULL_RUN_REFUSAL}: {_twice(text, "submittedFullRunDesign")}')
    return True


#: A field of a full-run design literal set to a value the plan treats as omission (Ross-Selinger, exact, or `none`).
_EXPLICIT_DEFAULT_FIELD = re.compile(
    r"(?<![\w'.])[A-Za-z_][\w'.]*[ \t]*:=[ \t]*(?:none|some[ \t]*(?:\.rossSelinger|⟨[ \t]*\.rossSelinger[ \t]*,[ \t]*\.exact[ \t]*⟩))(?![\w'])")


def declared_coherent_design(source):
    """Whether `source` declares a full-run design beside the coherent readout (True: the exponent family alone, or
    synthesis methods alone beside the HRS-PP-hybrid), or not (False). `ValueError` when the full-run declaration is
    refused."""
    text = strip_lean_comments(source)
    return check_full_run_selector(text) and _coherent_readout_declared(text)


def declared_full_run(source):
    """Whether `source` declares a full-run design (True), declares none (False), or is refused (ValueError).
    The binding check compares this with the compiled export's `submitted_full_run` key."""
    return check_full_run_selector(strip_lean_comments(source))


def declared_shave_quotient(source):
    """Return the exact wire profile, not just the presence of a full-run declaration."""
    text = strip_lean_comments(source)
    found = FULL_RUN_SELECTOR.search(text)
    if not found or not check_full_run_selector(text):
        return None
    value = _declared_value(text.split('\n'), text.count('\n', 0, found.start()))
    profile = _shave_quotient_profile(text, value)
    return re.sub(r'([A-Z])', r'-\1', profile).lower() if profile else None


def hybrid_selectors(text):
    """(`text` with the explicit defaults AND the hybrid's shipped declarations blanked, {selector: namespace} of the
    hybrid's shipped declarations consumed) for comment-stripped source. Recognition only; refusals are
    `check_comparator_selector`'s."""
    return default_selectors(without_default_selectors(text), forms=_HYBRID_FORMS, declarations=_HYBRID_DECL)


def hybrid_declared(text):
    """True when comment-stripped `text` declares `.hrsPPHybrid` in its shipped form (whatever else it holds)."""
    return 'submittedComparator' in hybrid_selectors(text)[1]


def _twice(text, selector):
    """`line N, ` + `SELECTOR_TWICE` for `selector`, naming its first two column-0 declarations in comment-stripped
    `text` (N is the second)."""
    first, second = [n for n, line in enumerate(text.split('\n'), 1) if re.match(rf"def[ \t]+{selector}(?![\w'])", line)][:2]
    return f'line {second}, ' + SELECTOR_TWICE.format(selector=selector, first=first, second=second)


def check_comparator_selector(text):
    """The comparator selector gate, for comment-stripped source. Returns True when the source selects the
    HRS-PP-hybrid comparator in its shipped form (the hosted intake binds and prices it through
    `evaluation/export_v2/comparator_overlay.py`), False when it selects none (omitted, or the explicit default
    `.scratch`, which is identical to omission). Raises `ValueError` with `COMPARATOR_REFUSAL` and the cause otherwise.

    Every comparator declaration is consumed only in a recognised form (`default_selectors`, with `_DEFAULT_FORMS` or
    `_HYBRID_FORMS`): one public `def` at column 0 directly inside `namespace PolicySubmission`, declared once, nothing
    continuing it and no attribute or modifier line before it. Anything else that names `submittedComparator` is refused
    by `selector_cause`'s three classes: a non-default value not in the shipped form (or on the PhaseTripleProduct
    board), the default written another way (rewrite it), and a bare mention (delete it). A cutting
    `submittedHybridApproxCT` and a non-default `submittedScaledCatalyticRoute` are accepted only in their shipped forms
    and only beside the hybrid. The three are checked in that order and the first cause found is reported. Lean still
    decides validity (`PolicyCheck`'s `Shor.OptIn` rules)."""
    residual = without_default_selectors(text)
    rest, consumed = hybrid_selectors(text)
    hybrid = 'submittedComparator' in consumed
    # Each pass consumes a selector once, but the explicit default and the hybrid's shipped form are recognised by two
    # passes, so a default and a non-default declaration of the same selector would both be consumed and the file would
    # pass (only Lean's duplicate-declaration error would stop it). It is refused here, by name, before anything else.
    if (twice := next((s for s in COMPARATOR_SELECTORS if s in consumed and s in default_selectors(text)[1]), None)):
        raise ValueError(f'{COMPARATOR_REFUSAL}: {_twice(text, twice)}')
    if COMPARATOR_SELECTOR.search(rest):
        number, cause = selector_cause(rest, 'submittedComparator')
        raise ValueError(f'{COMPARATOR_REFUSAL}: line {number}, {cause}')
    if (found := APPROX_CT_SELECTOR.search(rest)) or ('submittedHybridApproxCT' in consumed and not hybrid):
        where = rest if found else residual
        found = found or APPROX_CT_SELECTOR.search(residual)
        number = where.count('\n', 0, found.start()) + 1
        raise ValueError(f'{COMPARATOR_REFUSAL}: line {number}, {APPROX_CT_SHIPPED_ONLY}')
    if SCALED_ROUTE_SELECTOR.search(rest):
        number, cause = selector_cause(rest, 'submittedScaledCatalyticRoute')
        raise ValueError(f'{COMPARATOR_REFUSAL}: line {number}, {cause}')
    if 'submittedScaledCatalyticRoute' in consumed and not hybrid:
        found = SCALED_ROUTE_SELECTOR.search(residual)
        number = residual.count('\n', 0, found.start()) + 1
        raise ValueError(f'{COMPARATOR_REFUSAL}: line {number}, this declaration selects a non-default catalytic a = -M '
                         f'route, and {ROUTE_SHIPPED_ONLY}')
    if STEP3_SELECTOR.search(rest):
        number, cause = selector_cause(rest, 'submittedHybridStep3')
        raise ValueError(f'{COMPARATOR_REFUSAL}: line {number}, {cause}')
    if 'submittedHybridStep3' in consumed and not hybrid:
        found = STEP3_SELECTOR.search(residual)
        number = residual.count('\n', 0, found.start()) + 1
        raise ValueError(f'{COMPARATOR_REFUSAL}: line {number}, this declaration selects the flag-carry Step 3, and '
                         f'{STEP3_SHIPPED_ONLY}')
    return hybrid


def check_aqft_selector(text):
    """The driver's selector gate, for comment-stripped source. Returns True when the source declares a driver that
    approximates some role, False when it declares none or the all-exact driver (identical to omission). Raises
    `ValueError` with `AQFT_REFUSAL` and the line otherwise. Recognition is lexical; Lean decides validity."""
    rest, consumed = default_selectors(text, forms=_AQFT_FORMS, declarations=_AQFT_DECL)
    if (found := AQFT_SELECTOR.search(rest)):
        number = rest.count('\n', 0, found.start()) + 1
        raise ValueError(f'{AQFT_REFUSAL}: line {number}, {AQFT_SHIPPED_ONLY}')
    if 'submittedAqftDriver' not in consumed:
        return False
    line = next(l for l in text.split('\n') if re.match(r'def[ \t]+submittedAqftDriver\b', l))
    return _AQFT_EXACT.match(line) is None


def aqft_mentioned(text):
    """Whether comment-stripped `text` declares the driver in its recognised form (all-exact included)."""
    return 'submittedAqftDriver' in default_selectors(text, forms=_AQFT_FORMS, declarations=_AQFT_DECL)[1]


def declared_aqft(source):
    """Whether `source` declares an approximating driver (True), none or the all-exact one (False), or is refused."""
    return check_aqft_selector(strip_lean_comments(source))


def _sliced_beside(text, number):
    """Raise the named refusal for the first option a sliced adder is not priced beside, in comment-stripped `text`
    that declares it in its shipped form. The sliced saving enters below every overlay and only the coherent run, the
    semiclassical readout, the QFT design and the composed design re-derive from it; the rest are refused rather than
    priced as something they are not."""
    def refuse(key):
        raise ValueError(f'{SLICED_REFUSAL}: line {number}, a sliced adder is not priced beside {SLICED_BESIDE[key]} '
                         f'(R:sliced-{key}); remove one of them')
    leaf = check_leaf_selector(text)
    # A rotations or cma leaf (and the uniform leaf, which is catalyticB2) is priced under the option; any other form is not.
    if leaf is not None and leaf.get('form') not in ('rotations', 'uniform', 'cma'):
        refuse('leaf')
    # freeing:D3 begin
    if _TREE_NAMESPACE_LINE.search(text):      # a tree is priced beside the coherent run, the readout and the QFT design only
        for declared_here, key in ((hybrid_declared(text), 'hybrid'), (check_aqft_selector(text), 'aqft'),
                                   (full_board_b2_declared(text), 'full-primitive')):
            if declared_here:
                refuse(key)
    # freeing:D3 end
    # freeing:D1 begin
    hybrid_declared(text)              # the comparator is priced under the option; a malformed form keeps its own refusal
    # freeing:D1 end
    # freeing:D2 begin
    check_aqft_selector(text)          # an aqft driver is priced under the option; a malformed form keeps its own refusal
    # freeing:D2 end
    residual = without_default_selectors(text)
    # freeing:D5 begin
    # `catalyticB2` or `adaptiveB3` in its one published form is priced under the option (its PhaseProduct board and the full
    # board: both schedule the table adders through the same call graph); any other mention of the primitive selector is the
    # standalone primitive's and is refused as before.
    b2 = declared_full_board_primitive(text) in ('catalyticB2', 'adaptiveB3')
    if full_board_b2_declared(text) and not b2:
        refuse('full-primitive')
    # freeing:D5 end
    if _SELECTOR_TOKEN['submittedPrimitive'].search(residual) and not b2:      # freeing:D5
        refuse('primitive')
    if check_full_run_selector(text):
        value = _declared_value(residual.split('\n'), residual.count('\n', 0, FULL_RUN_SELECTOR.search(residual).start()))
        if declared_kicks(value):      # freeing:int
            refuse('kick')
        if _synthesis_method(_HYBRID_FALLBACK_FAMILIES, value):
            refuse('synthesis')
        if _CATALYTIC_STEP.search(value):
            refuse('phase-step')


def check_sliced_selector(text):
    """The bit-sliced adder gate, for comment-stripped source. True when the source declares it in its one shipped form
    (`SHIPPED_SLICED_FORM`) and no refused option beside it; False when it does not mention the name at all. Raises
    `ValueError` with `SLICED_REFUSAL`, the line and an `R:sliced-*` id otherwise: any other mention of the name (a second
    declaration, another value or type, a modifier, a use in a term) is refused exactly as `selector_cause` refuses the
    others, a declaration on a PhaseTripleProduct or tree board by `R:sliced-ptp` or `R:sliced-tree`, and a combination with an option the
    sliced price does not compose with by that option's id (`SLICED_BESIDE`). Recognition is lexical only; Lean elaborates
    the declaration and ignores it."""
    if not SLICED_SELECTOR.search(text):
        return False
    rest, consumed = default_selectors(text, forms=_SLICED_FORMS, declarations=_SLICED_DECL)
    if (found := SLICED_SELECTOR.search(rest)):
        number = rest.count('\n', 0, found.start()) + 1
        declared = [n for n, line in enumerate(text.split('\n'), 1) if re.match(rf"def[ \t]+{SLICED_ADD_NAME}(?![\w'])", line)]
        if SLICED_ADD_NAME in consumed and len(declared) > 1:
            raise ValueError(f'{SLICED_REFUSAL}: line {declared[1]}, `{SLICED_ADD_NAME}` is declared twice, at lines {declared[0]} '
                             f'and {declared[1]}; declare it exactly once (R:sliced-twice)')
        for board, namespace in (('tree', 'TreePolicySubmission'), ('ptp', 'PTPPolicySubmission')):
            if board in SLICED_BOARD_ONLY and re.search(rf'^[ \t]*namespace[ \t]+{namespace}[ \t]*$', text, re.M):      # freeing:D4
                raise ValueError(f'{SLICED_REFUSAL}: line {number}, {SLICED_BOARD_ONLY[board]}')
        raise ValueError(f'{SLICED_REFUSAL}: line {number}, {SLICED_SHIPPED_ONLY}')
    number = next(n for n, line in enumerate(text.split('\n'), 1) if re.match(rf"def[ \t]+{SLICED_ADD_NAME}(?![\w'])", line))
    _sliced_beside(text, number)
    return True


def declared_sliced_add(source):
    """Whether `source` declares the bit-sliced adder (True), does not mention it (False), or is refused (ValueError)."""
    return check_sliced_selector(strip_lean_comments(source))


def check_pp_entry_selector(text):
    """The PhaseProduct-entry gate, for comment-stripped source: the declared 40-hex id, or None when the source does not
    mention the name at all. Raises `ValueError` with `PP_ENTRY_REFUSAL`, the line and an `R:pp-input-*` id for any other
    mention: a second declaration, another type or value, a modifier, a use in a term, or a declaration on the
    PhaseTripleProduct board, which has no order-finding run (R:pp-input-ptp). Recognition is lexical only."""
    if not PP_ENTRY_SELECTOR.search(text):
        return None
    rest, consumed = default_selectors(text, forms=_PP_ENTRY_FORMS, declarations=_PP_ENTRY_DECL)
    declared = [n for n, line in enumerate(text.split('\n'), 1) if re.match(rf"def[ \t]+{PP_ENTRY_NAME}(?![\w'])", line)]
    if (found := PP_ENTRY_SELECTOR.search(rest)):
        number = rest.count('\n', 0, found.start()) + 1
        if PP_ENTRY_NAME in consumed and len(declared) > 1:
            raise ValueError(f'{PP_ENTRY_REFUSAL}: line {declared[1]}, `{PP_ENTRY_NAME}` is declared twice, at lines {declared[0]} '
                             f'and {declared[1]}; declare it exactly once (R:pp-input-twice)')
        if re.search(r'^[ \t]*namespace[ \t]+PTPPolicySubmission[ \t]*$', text, re.M):
            raise ValueError(f'{PP_ENTRY_REFUSAL}: line {number}, a PhaseTripleProduct policy has no order-finding run, so it '
                             'takes no PhaseProduct entry (R:pp-input-ptp)')
        raise ValueError(f'{PP_ENTRY_REFUSAL}: line {number}, {PP_ENTRY_SHIPPED_ONLY}')
    lines = text.split('\n')
    return _PP_ENTRY_VALUE.match(lines[declared[0] - 1])[1]


def declared_pp_entry(source):
    """The PhaseProduct-board entry `source` names as its input (40 hex), None when it names none, or `ValueError`."""
    return check_pp_entry_selector(strip_lean_comments(source))


def _overflow_line(text):
    return next(n for n, line in enumerate(text.split('\n'), 1) if re.match(rf"def[ \t]+{OVERFLOW_NAME}(?![\w'])", line))


#: K4: a catalytic QFT family (`<family> := some ⟨.catalytic, .exact | .approximate ⟨u, s, …⟩⟩`) and a catalytic phase step
#: (`stepN := some (.catalytic ⟨u, s, …⟩ [(some k) | none])`), the fields a kick-form design sets.
_KICK_FAMILY = re.compile(r"(?<![\w'])(?:data|work|scratch|exponent|comparator)\s*:=\s*some\s*⟨\s*\.catalytic\s*,"
                          r"\s*(?:\.exact|\.approximate\s*⟨\s*\d+\s*,\s*\d+\s*(?:,\s*by\s+decide\s*){3}⟩)\s*⟩")
_KICK_STEP = re.compile(r"(?<![\w'])(?:step1|step2|step4|step5)\s*:=\s*some\s*\(\s*(?:(?:Shor\.)?PhaseBackend)?\.catalytic\s*"
                        r"⟨\s*\d+\s*,\s*\d+\s*(?:,\s*by\s+decide\s*){3}⟩\s*(?:\(\s*some\s+\d+\s*\)|none)?\s*\)")


def _without_kick_fields(value):
    """(`value` with its catalytic families and steps blanked, how many there were)."""
    value, a = _KICK_FAMILY.subn('', value)
    value, b = _KICK_STEP.subn('', value)
    return value, a + b


def _synthesis_only(value):
    """Whether a `submittedFullRunDesign` literal names synthesis methods and nothing else: every field a family's
    `*Rotations`, the global `synthesis` or a step's method (`_synthesis_assignment`), and at least one of them."""
    body = value.strip()
    if not (body.startswith('{') and body.endswith('}')):
        return False
    inner = body[1:-1]
    # an exact Ross-Selinger QFT family is the reference circuit (COMPAT A4): a field with no other effect
    inner, families = _RS_EXACT_FAMILY.subn('', inner)
    found = _synthesis_assignment(_HYBRID_FALLBACK_FAMILIES, True).search(inner)
    if not (found or families):
        return False
    rest = _synthesis_assignment(_HYBRID_FALLBACK_FAMILIES, True).sub('', inner)
    return not rest.replace(',', '').strip()


#: `<family> := some ⟨.rossSelinger, .exact⟩` (data, work, scratch, exponent, comparator): the reference twiddles; or
#: `⟨.rossSelinger, .approximate ⟨u, s, by decide, by decide, by decide⟩⟩`, the truncated AF twiddles (COMPAT A4).
_RS_EXACT_FAMILY = re.compile(r"(?<![\w'])(?:data|work|scratch|exponent|comparator)\s*:=\s*some\s*⟨\s*\.rossSelinger\s*,"
                              r"\s*(?:\.exact|\.approximate\s*⟨\s*\d+\s*,\s*\d+\s*(?:,\s*by\s+decide\s*){3}⟩)\s*⟩")


#: The PhaseTripleProduct board ranks `submittedOverflow := .shave` with `submittedPrimitive := .adaptiveB3` (the AF-B3
#: kick form; `shave_provider`'s note). An expected T is ranked as an expected T, stated by `rankedTKind`.


#: Lean's `leaf_ptp` refusal of the signed-product leaf on a PhaseTripleProduct policy, word for word (af/build15; the
#: `.shave` route's copy, `export_v2.shave_signed_product.PTP_REFUSAL`). `.grow` keeps upstream's `R:signed-product-ptp`.
SHAVE_PTP_LEAF_REFUSAL = ("submittedPhaseLeaf is refused on a PhaseTripleProduct policy (Shor.OptIn.ptpLeafForm, R:leaf-ptp): only a "
                          "rotations leaf is a PhaseTripleProduct option, because it names the rotation method of the leaf phases "
                          "(rossSelinger, direct, fallback or mixedFallback). A uniform, cma or signedProduct leaf is a PhaseProduct "
                          "construction, priced on the PhaseProduct and full order-finding boards. Declare `.rotations <method>`, or "
                          "remove submittedPhaseLeaf.")


#: Lean's printer refusal (rc 3, `PolicyMainHybrid.shaveDriverDoc`, build 16) of J5's approximate-QFT driver beside anything
#: but the reference full run, the Ross-Selinger primitive and a rotations leaf, word for word
#: (`export_v2.shave_aqft_driver.BESIDE_REFUSAL`). Lean's rules admit a kick form beside the driver and stop at print; the
#: gate refuses the kick forms here, before a build (lane B is deciding whether to print them).
SHAVE_AQFT_BESIDE_REFUSAL = ("submittedOverflow := .shave with submittedAqftDriver beside the scratch comparator is printed with the "
                             "reference full run, the Ross-Selinger primitive and a rotations leaf in this version (R:shave-aqft, "
                             "Shor.AFSym.Driver): the certified core is J5's with the driver's transforms. Remove the other "
                             "declaration.")


#: COMPLETION_STATUS #27k: a kick form on the tree's HRS-PP-hybrid is refused by name until lane K's tree-hybrid kick
#: statement exists (Lean adds the same rule, `ShaveRule.shaveTreeHybridKick`; `export_v2.shave_kick_scoped.TREE_HYBRID_KICK_REFUSAL`)
#: The switch that lifts it, set at DL19 (7b07dd5fb, frozen and uploaded: lane K2's statements, Lean retires
#: `shaveTreeHybridKick`); the price carries the document's own certificate (`shave_ir.full_circuit_check`). Text kept as record.
SHAVE_TREE_HYBRID_KICK_OPEN = True
SHAVE_TREE_HYBRID_KICK_REFUSAL = ("submittedOverflow := .shave together with submittedComparator := .hrsPPHybrid and a kick form "
                                  "(submittedPrimitive := .catalyticB2, a uniform or cma submittedPhaseLeaf, or a catalytic QFT family "
                                  "or phase-product step) is not available on a tree in this version (R:shave-tree-hybrid-kick, "
                                  "Shor.ShaveRule.shaveTreeHybridKick): no tree-hybrid kick circuit is certified yet. Remove the kick "
                                  "form, or remove submittedComparator.")


def _declares_shave(text):
    """Whether comment-stripped `text` declares `.shave` in its shipped form (lexically; the overflow gate rules on it)."""
    return any(d.search(text) for d in _SHAVE_DECL.values())


def _catalytic_comparator_declared(text, residual):
    """Whether comment-stripped `text` declares a full-run design with a catalytic `comparator` QFT family (required for
    .shave a = -M routes B-Y / B-ext / B-pp per ForShor@183ae1ce:ForShor/Extensions/HRSHybrid/AFKickRouteDoc.lean:91)."""
    if not FULL_RUN_SELECTOR.search(residual):
        return False
    value = _declared_value(residual.split('\n'), residual.count('\n', 0, FULL_RUN_SELECTOR.search(residual).start()))
    return any(m.group(0).lstrip().startswith('comparator') for m in _KICK_FAMILY.finditer(value))


def _shave_beside(text, number):
    """Raise the named refusal for the first option an ancilla-free PhaseProduct is not priced beside, in comment-stripped
    `text` that declares `.shave` in its shipped form. The semiclassical readout, the bit-sliced adder and the scratch negation
    (both canonicalised to the default: the AF circuit has neither gate) and `phaseProductEntry` are priced beside it."""
    def refuse(key):
        raise ValueError(f'{SHAVE_REFUSAL}: line {number}, the ancilla-free lowering is not priced beside {SHAVE_BESIDE[key]} '
                         f'(R:shave-{key}); remove one of them')
    if re.search(r"(?<![\w'])selectiveKick(?![\w'])", text):
        refuse('selective-kick')
    residual = without_default_selectors(text)
    # the PhaseTripleProduct's kick-form primitives (lane B, Lean `shavePrimitivePTP`) are priced beside it; elsewhere a
    # primitive waits for lane K (K1-K3)
    ptp = re.search(rf'^[ \t]*namespace[ \t]+{PTP_NAMESPACE}[ \t]*$', text, re.M) is not None
    # K4: on a policy's and a tree's PhaseProduct and full boards the kick forms Lean admits (lane K's K2 rules, DL14; the
    # tree's blocks `TreeCell.attestKick`, af/build15) are priced beside it (`shave_kick_scoped`)
    tree = re.search(rf'^[ \t]*namespace[ \t]+{TREE_NAMESPACE}[ \t]*$', text, re.M) is not None
    leaf = check_leaf_selector(text)
    # every rotations leaf (fallback, mixed fallback, direct) is priced beside it (Lean's `shaveLeaf`: rotations forms only)
    # upstream #101's signed-product leaf is priced beside it too (Lean af/build15: `shaveLeaf` admits it; its clean qubits on
    # the label)
    if leaf is not None and leaf['form'] not in ('rotations', SHELL_LEAF_FORM, 'uniform', 'cma'):
        refuse('leaf')
    if hybrid_declared(text) or check_comparator_selector(text):
        # the ancilla-free HRS-PP-hybrid is priced on either readout (measured: P-AF9; coherent: P-AF14), with the flag-carry
        # Step 3 and the approximate-CT cuts (lane B1 / B2, proved by hand), and a catalytic a = -M route beside a catalytic
        # `comparator` family (COMPAT #24, `.grow`'s bar: Lean `shaveHybridOption`, lanes/lean/Bpy16_routes.patch;
        # `shave_route`), as `.grow` prices one
        rest = set(hybrid_selectors(text)[1]) - {'submittedComparator', 'submittedHybridStep3', 'submittedHybridApproxCT'}
        if rest - {'submittedScaledCatalyticRoute'}:
            refuse('hybrid')
        if rest and not _catalytic_comparator_declared(text, residual):
            # Lean's source rules admit the route here (`OptIn.scaledRouteOn`, `ShaveRule.shaveHybridOption_shave`); the
            # refusal is the price's: the route's a = -M member is built only under a catalytic `comparator` family
            # (`AFKickRouteDoc.attest`), so without one there is no route to price, and the source is refused up front
            raise ValueError(f'{SHAVE_REFUSAL}: line {number}, {SHAVE_ROUTE_WITHOUT_CATALYTIC}')
    # the approximate-QFT driver beside the AF hybrid is the hybrid's cuts (lane B3, Lean `shaveAqft`); beside J5 every role
    # choice is the repaired core (COMPAT #18, Lean build 16 `shaveAqftJ5`, P-AF21 / P-AF21p; arithmeticCT on the scratch
    # P-AF21q), priced by `export_v2.shave_aqft_driver`; B20 (M1 group 2): the tree's J5 takes it too (Lean's tree rules use
    # `shaveAqftJ5`; `treeShaveDriverDoc`, derived)
    if tree and hybrid_declared(text) and not SHAVE_TREE_HYBRID_KICK_OPEN and (
            full_board_b2_declared(text) or (leaf is not None and leaf['form'] in ('uniform', 'cma'))
            or (check_full_run_selector(text) and _without_kick_fields(_declared_value(
                residual.split('\n'), residual.count('\n', 0, FULL_RUN_SELECTOR.search(residual).start())))[1])):
        raise ValueError(SHAVE_TREE_HYBRID_KICK_REFUSAL)     # #27k: no tree-hybrid kick statement (lane K)
    # M1 #18 (Lean DL19 `shaveDriverDoc` prints the kick forms beside J5's driver: the mixed run, `j5AqftCoreRK`): catalyticB2,
    # a uniform / cma leaf and catalytic families / steps are priced beside it (`shave_kick_scoped`, `driver=`; a catalytic
    # family on a family the driver builds is refused by Lean's aqftNotStacked); either primitive beside it (Lean's
    # `aqftExclusive` is discharged for every pair)
    if check_full_run_selector(text):
        value = _declared_value(residual.split('\n'), residual.count('\n', 0, FULL_RUN_SELECTOR.search(residual).start()))
        # a design that differs from the reference only by synthesis methods is priced beside it (COMPAT A3), and so are
        # catalytic QFT families and catalytic phase steps (K4, a policy's boards); the rest is not
        kick_free, kicks = _without_kick_fields(value)
        # Only a plain policy's single RS step is an omission alias. In a mix
        # (including a leaf or primitive) RS can override the inherited method.
        # Beside `.hrsPPHybrid`, a synthesis method on `step4` names the hybrid's
        # own P4 sites (OptIn.comparatorStep4Method / HYBRID_STEP_SLOTS["step4"]);
        # catalytic and selectiveKick `step4` remain refused by check_design_pairs / L1857.
        is_hybrid = hybrid_declared(text)
        if not (tree or ptp or leaf or re.search(
                r'\bsubmitted(?:PhaseLeaf|Primitive|AqftDriver|HybridStep3|HybridApproxCT|ScaledCatalyticRoute)\b', text)):
            body = value.strip()
            if body.startswith('{') and body.endswith('}') and _coherent_readout_declared(text):
                fields = [part.strip() for part in body[1:-1].split(',')]
                if len(fields) == 1 and _fallback_rotation(('exponent',)).fullmatch(fields[0]):
                    return
                # J5 and HRS-PP-hybrid: a step may restore RS under a non-default global method.
                rot_families = ('data', 'work', 'comparator', 'exponent') if is_hybrid else _FALLBACK_FAMILIES
                methods = _synthesis_assignment(rot_families, False)
                if (_RS_STEP.search(body)
                        and (glob := _GLOBAL_SYNTHESIS.search(body)) and not glob[0].endswith('rossSelinger')
                        and all(_RS_STEP.fullmatch(f) or (methods.fullmatch(f) and not f.endswith('rossSelinger'))
                                for f in fields)
                        and len({f.partition(':=')[0].strip() for f in fields}) == len(fields)):
                    return
            if body.startswith('{') and body.endswith('}') and _RS_STEP.fullmatch(body[1:-1].strip()):
                return
            # Plain measured J5 or HRS-PP-hybrid: preserve explicit step overrides of a global method.
            bad_rot = 'scratchRotations' if is_hybrid else 'comparatorRotations'
            if (_measured_readout_declared(text)
                    and (glob := _GLOBAL_SYNTHESIS.search(body)) and not glob[0].endswith('rossSelinger')
                    and _RS_STEP.search(body)
                    and not _RS_EXACT_FAMILY.search(body) and bad_rot not in body
                    and _synthesis_only(_RS_STEP.sub('', body))):
                fields = re.findall(r'(\w+)\s*:=', body)
                if len(fields) != len(set(fields)) or re.search(r'Rotations\s*:=\s*some\s*[.\w]*rossSelinger', body):
                    refuse('design')
                return
        if not (kicks and (not kick_free.strip('{} \n\t,') or _synthesis_only(kick_free))) \
                and not _synthesis_only(value) and _shave_quotient_profile(text, value) is None:
            refuse('design')
        if leaf is not None and leaf['form'] == 'rotations' and _synthesis_assignment(_HYBRID_FALLBACK_FAMILIES, True).search(value):
            refuse('synthesis')


def check_overflow_selector(text):
    """The overflow selector's gate, for comment-stripped source: `'shave'` when the source declares the ancilla-free
    PhaseProduct in its shipped form (`SHIPPED_SHAVE_FORM`) with nothing refused beside it, None when it does not mention the
    name or declares the explicit default `.grow`. Raises `ValueError` with `SHAVE_REFUSAL`, the line and an `R:shave-*` id
    otherwise: any other mention (`R:shave-form`, `R:shave-twice`), a declaration in a tree (`R:shave-tree`), an option it is
    not priced beside (`SHAVE_BESIDE`), and any declaration on a board the pinned verifier does not offer it on
    (`R:shave-pending`, `shave_boards`). A PhaseTripleProduct file declares it in `namespace PTPPolicySubmission` and takes
    it on its own board (with the sliced adder, canonicalised). Recognition is lexical only; Lean decides validity."""
    if not OVERFLOW_SELECTOR.search(text):
        return None
    shaved, consumed = default_selectors(text, forms=_SHAVE_FORMS, declarations=_SHAVE_DECL)
    grown, consumed_grow = default_selectors(text, forms=_GROW_FORMS, declarations=_GROW_DECL)
    declared = [n for n, line in enumerate(text.split('\n'), 1) if re.match(rf"def[ \t]+{OVERFLOW_NAME}(?![\w'])", line)]
    rest = shaved if OVERFLOW_NAME in consumed else grown
    if (found := OVERFLOW_SELECTOR.search(rest)):
        number = rest.count('\n', 0, found.start()) + 1
        if (OVERFLOW_NAME in consumed or OVERFLOW_NAME in consumed_grow) and len(declared) > 1:
            raise ValueError(f'{SHAVE_REFUSAL}: line {declared[1]}, `{OVERFLOW_NAME}` is declared twice, at lines {declared[0]} '
                             f'and {declared[1]}; declare it exactly once (R:shave-twice)')
        if re.search(rf'^[ \t]*namespace[ \t]+{TREE_NAMESPACE}[ \t]*$', text, re.M):
            raise ValueError(f'{SHAVE_REFUSAL}: line {number}, {SHAVE_BOARD_ONLY["tree"]}')
        raise ValueError(f'{SHAVE_REFUSAL}: line {number}, {SHAVE_SHIPPED_ONLY}')
    number = _overflow_line(text)
    namespace = consumed.get(OVERFLOW_NAME) or consumed_grow.get(OVERFLOW_NAME)
    wanted = ('ptp',) if namespace == PTP_NAMESPACE else ('pp',) if namespace == TREE_NAMESPACE else ('pp', 'full')
    missing = [b for b in wanted if b not in shave_boards()]
    if missing:
        raise ValueError(f'{SHAVE_REFUSAL}: line {number}, '
                         f'{SHAVE_PENDING.format(where=" or ".join(SHAVE_WHERE[b] for b in missing))}')
    if OVERFLOW_NAME in consumed_grow:
        return None
    _shave_beside(text, number)
    return 'shave'


def overflow_mentioned(text):
    """Whether comment-stripped `text` declares the overflow selector in a recognised form (`.shave` or the default `.grow`)."""
    return (OVERFLOW_NAME in default_selectors(text, forms=_SHAVE_FORMS, declarations=_SHAVE_DECL)[1]
            or OVERFLOW_NAME in default_selectors(text, forms=_GROW_FORMS, declarations=_GROW_DECL)[1])


def declared_overflow(source):
    """`'shave'` when `source` selects the ancilla-free PhaseProduct, None for omission or `.grow`, `ValueError` otherwise."""
    return check_overflow_selector(strip_lean_comments(source))


# freeing:pp-parity begin -- the archive counts a design only when it changes a price: a literal whose every field is the explicit
# default (`some .rossSelinger`, `some ⟨.rossSelinger, .exact⟩`, `none`) is the plain row, so it names no entry. Routing (which build the
# verifier runs) still reads `declared_coherent_design`; only the entry rule reads this.
def _coherent_design_changes_a_price(source):
    text = strip_lean_comments(source)
    if not declared_coherent_design(source):
        return False
    residual = without_default_selectors(text)
    number, _ = selector_cause(residual, 'submittedFullRunDesign')
    value = _declared_value(residual.split('\n'), number - 1)
    return _EXPLICIT_DEFAULT_FIELD.sub(' ', value).count(':=') > 0
# freeing:pp-parity end


def declared_order_finding_design(source):
    """Whether `source` declares a design that re-prices the full order-finding board only, read lexically before any
    build: the semiclassical readout, the HRS-PP-hybrid comparator, a full-run design beside the coherent readout (which
    carries any synthesis method) or an approximate-QFT driver other than the all-exact one. Such a submission takes a
    PhaseProduct-board entry as its input (`phaseProductEntry`). The publish job decides the same question again from the
    compiled document (`archive_policy.order_finding_axes`); this is the early refusal. `ValueError` for a declaration one
    of the recognisers refuses."""
    return (declared_readout(source) == 'semiclassical' or declared_comparator(source) or _coherent_design_changes_a_price(source)
            or declared_aqft(source))


def declared_comparator(source):
    """Whether `source` selects the HRS-PP-hybrid comparator (True), none (False), or is refused (ValueError)."""
    return check_comparator_selector(strip_lean_comments(source))


#: A tree submission (`TreePolicySubmission.policy : ShorTreeSubmission`, ForShor `Framework/Policy.lean`): a policy's
#: bands plus a tree that chooses a band per call. Its file is held to the rules above and to a stricter shape, so that
#: the repo-owned check and the modules a check generates (`evaluation/tree_route/lean_modules.py`) can rely on every
#: name the submission declares being `TreePolicySubmission.<name>`: exactly one namespace, opened right after the
#: imports and closed at the end of the file, one `def policy : ShorTreeSubmission`, no declaration that could stand in
#: for a field of `policy` under dot notation, and none of the tokens that reach outside the namespace or the section.
#: A tree declares its design selectors as a policy does, in `namespace TreePolicySubmission`, held to the same rules.
TREE_NAMESPACE = 'TreePolicySubmission'
TREE_IMPORTS = ('ForShor.ShorVerification.Framework.ToomCookTable',
                'ForShor.ShorVerification.Framework.Policy',
                'ForShor.ShorVerification.Submission.Decide')
#: The primitive framework a tree imports beside its full-board `submittedPrimitive` (a policy's header always may).
PRIMITIVE_IMPORT = 'ForShor.ShorVerification.Framework.PrimitiveSynthesis'
TREE_REQUIRED_IMPORT = 'ForShor.ShorVerification.Framework.Policy'
TREE_REFUSAL = 'Policy.lean is not a tree submission in the shipped form'
_TREE_BANNED = re.compile(r"(?<![A-Za-z0-9_'])(_root_|private|mutual|include|local|scoped)(?![A-Za-z0-9_'])")
_TREE_NAMESPACE_LINE = re.compile(rf'^[ \t]*namespace[ \t]+{TREE_NAMESPACE}[ \t]*$', re.M)
_ANY_NAMESPACE = re.compile(r'^[ \t]*namespace[ \t]+(\S+)[ \t]*$', re.M)
_TREE_END = re.compile(rf'^[ \t]*end[ \t]+{TREE_NAMESPACE}[ \t]*$', re.M)
_TREE_POLICY = re.compile(r'^def[ \t]+policy[ \t]*:[ \t]*(?:Shor\.)?ShorTreeSubmission(?![\w\'])', re.M)
_TREE_SHADOW = re.compile(r"(?<![A-Za-z0-9_'.])(?:def|theorem|lemma|abbrev|structure|inductive|example)\s+policy\.", re.M)


def is_tree_source(source):
    """Whether `source` claims the tree route: it opens `namespace TreePolicySubmission` (comments ignored). Dispatch is on
    the namespace, as for the two policy boards."""
    return _TREE_NAMESPACE_LINE.search(strip_lean_comments(source)) is not None


#: A line that opens one of the three ForShor policy namespaces. The one pattern every router uses (the verifier's policy/tree
#: dispatch, the intake's PhaseProduct/PhaseTripleProduct choice, the contributor CLI), applied to comment-stripped text only.
_BOARD_NAMESPACE = re.compile(r'^[^\S\n]*namespace\s+(PTPPolicySubmission|PolicySubmission|TreePolicySubmission)\b', re.M)
_WINDOW_NAMESPACE = re.compile(r'^[^\S\n]*namespace\s+WindowedSubmission\b', re.M)


def is_windowed_source(source):
    """Dispatch only; windowed order-finding submissions compete in the unified order-finding leaderboard (never a separate board)."""
    return 'WindowedSubmission' in source and _WINDOW_NAMESPACE.search(strip_lean_comments(source)) is not None


class WindowedIncomplete(ValueError):
    """Keep validate() closed to ordinary intake, but distinguish a local stop."""


INTAKE_STATE_PATH = Path(__file__).resolve().parent / 'intake-state.json'
_WINDOW_COMPOSABLE_TOKENS = re.compile(
    r'\b(?:submittedPPProvider|submittedPTPProvider|submittedShiftedAdd|'
    r'submittedSynthesis|submittedReadout|submittedPPMaxWidth|submittedPTPMaxWidth)\b'
)


def read_windowing_intake(path=None):
    """Read the auditable `windowingIntake` gate from intake-state.json; fail closed to 'closed'."""
    target = Path(path) if path is not None else INTAKE_STATE_PATH
    try:
        data = json.loads(target.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return 'closed'
    if isinstance(data, dict) and data.get('windowingIntake') == 'open':
        return 'open'
    return 'closed'


def declared_boards(source):
    """The set of policy namespaces (`PolicySubmission`, `PTPPolicySubmission`, `TreePolicySubmission`) that `source` opens,
    read from the comment-stripped text, which is what Lean compiles and what `validate` checks. Routing on the raw text
    instead lets a block-comment line that begins `namespace ...` (Lean ignores it) send a clean file down another
    route, or make it declare two boards, and be refused for it."""
    return set(_BOARD_NAMESPACE.findall(strip_lean_comments(source)))


def _tree_line(text, offset):
    return text.count('\n', 0, offset) + 1


def validate_tree(text):
    """The tree route's shape rules, for comment-stripped source that has passed the token rules `validate` applies to
    every file. Raises ValueError with `TREE_REFUSAL` and the rule that failed."""
    if (found := _TREE_BANNED.search(text)):
        raise ValueError(f'{TREE_REFUSAL}: line {_tree_line(text, found.start())}: {found[0]} is outside the tree source '
                         'rules (a tree submission declares names only inside `namespace TreePolicySubmission`)')
    if (found := re.search(r'@\[', text)):
        raise ValueError(f'{TREE_REFUSAL}: line {_tree_line(text, found.start())}: attributes are outside the tree source rules')
    lines = text.split('\n')
    index, imports = 0, []
    while index < len(lines) and (not lines[index].strip() or re.match(r'import\b', lines[index].strip())):
        if lines[index].strip():
            modules = lines[index].split()[1:]
            if not modules:
                raise ValueError(f'{IMPORT_REFUSAL}: line {index + 1} is an `import` with no module name')
            imports.extend(modules)
        index += 1
    if (late := next((n for n, line in enumerate(lines[index:], index + 1) if re.match(r'\s*import\b', line)), None)):
        raise ValueError(f'{IMPORT_REFUSAL}: line {late} is an `import` after the header; every import belongs in the '
                         "file's header, before the first command")
    design = check_full_run_selector(text) or 'submittedFullRunDesign' in default_selectors(text)[1]
    comparator = check_comparator_selector(text) or any(n in default_selectors(text)[1] for n in COMPARATOR_SELECTORS)
    check_aqft_selector(text)
    aqft = aqft_mentioned(text)
    primitive = full_board_b2_declared(text) or 'submittedPrimitive' in default_selectors(text)[1]
    check_leaf_selector(text)
    leaf = leaf_mentioned(text)
    overflow = check_overflow_selector(text) is not None or OVERFLOW_NAME in default_selectors(text, forms=_GROW_FORMS,
                                                                                                declarations=_GROW_DECL)[1]
    allowed = (set(TREE_IMPORTS) | ({FULL_RUN_IMPORT} if design else set()) | ({COMPARATOR_IMPORT} if comparator else set())
               | ({AQFT_IMPORT} if aqft else set()) | ({PRIMITIVE_IMPORT} if primitive else set())
               | ({LEAF_IMPORT, FULL_RUN_IMPORT} if leaf else set())
               | ({OVERFLOW_IMPORT} if overflow else set()))                  # shave: a tree's `.shave` (PhaseProduct board)
    if (unapproved := [m for m in imports if m not in allowed]):
        raise ValueError(f'{IMPORT_REFUSAL}: a tree submission imports only {", ".join(TREE_IMPORTS)} (and the full-run, '
                         f'comparator, primitive or approximate-QFT driver framework beside the selector that needs it); this file '
                         f'imports {", ".join(unapproved)}')
    if len(set(imports)) != len(imports) or TREE_REQUIRED_IMPORT not in imports:
        raise ValueError(f'{IMPORT_REFUSAL}: a tree submission imports {TREE_REQUIRED_IMPORT}, and each module once')
    rest = '\n'.join(lines[index:])
    namespaces = _ANY_NAMESPACE.findall(rest)
    if namespaces != [TREE_NAMESPACE]:
        raise ValueError(f'{TREE_REFUSAL}: exactly one `namespace {TREE_NAMESPACE}` and no other namespace is allowed; '
                         f'this file opens {namespaces}')
    if not rest.lstrip().startswith(f'namespace {TREE_NAMESPACE}'):
        raise ValueError(f'{TREE_REFUSAL}: `namespace {TREE_NAMESPACE}` must open directly after the imports')
    ends = list(_TREE_END.finditer(rest))
    if len(ends) != 1 or rest[ends[0].end():].strip():
        raise ValueError(f'{TREE_REFUSAL}: the file must finish with one `end {TREE_NAMESPACE}` and nothing after it')
    if len(_TREE_POLICY.findall(rest)) != 1:
        raise ValueError(f'{TREE_REFUSAL}: exactly one `def policy : ShorTreeSubmission` at column 0 is required')
    if (shadow := _TREE_SHADOW.search(rest)):
        raise ValueError(f'{TREE_REFUSAL}: line {index + _tree_line(rest, shadow.start())}: a declaration named '
                         '`policy.…` would stand in for a field of `policy`')


def validate(source, *, qualify_full_run=False, windowing_intake=None):
    if len(source.encode('utf-8')) > MAX_BYTES:
        raise ValueError(f'Policy.lean exceeds {MAX_BYTES} bytes')
    if (openers := len(_ATTRIBUTE_OPENER.findall(source))) > MAX_ATTRIBUTE_OPENERS:
        raise ValueError(f'Policy.lean has {openers} attribute openers (`@[` or `attribute [`), more than the limit of '
                         f'{MAX_ATTRIBUTE_OPENERS}; the shipped policies use none. Remove the attributes: '
                         "ForShor's lexical gate rescans the file from every one, so a file with this many is refused "
                         'before it is checked, not left to run for hours')
    text = strip_lean_comments(source)
    if _WINDOW_NAMESPACE.search(text):
        # Sparse CI controls need not carry the proposal parser. Never admit a
        # proposal there, and never parse comment-stripped text as the schedule.
        if not (Path(__file__).resolve().parents[2] / 'evaluation/export_v2/windowed.py').is_file():
            raise ValueError('R:window-pending: windowed schedules are local proposals only')
        from evaluation.export_v2.windowed import participant_preflight
        result = participant_preflight(source.encode('utf-8'))
        mode = read_windowing_intake() if windowing_intake is None else windowing_intake
        if mode != 'open':
            raise WindowedIncomplete(result['reason'])
        return
    if re.search(r'\b(?:WindowedSubmission|submittedWindows|submittedWindowing)\b', text):
        raise ValueError('R:window-pending: windowed schedules are local proposals only; use ./forshor windowed-check')
    if (comp_hit := _WINDOW_COMPOSABLE_TOKENS.search(text)):
        raise ValueError(
            f'R:window-design: {comp_hit[0]} is accepted only inside namespace WindowedSubmission'
        )
    # #[] array literals are data; every other hash command is outside the
    # policy surface. Escaped names must not hide namespace/command tokens.
    # The two are different edits, so they are reported as different causes.
    if (hashed := re.search(r'#(?!\[)', text)):
        raise ValueError(f'Policy.lean line {text.count(chr(10), 0, hashed.start()) + 1}: Policy.lean may not contain '
                         'build-time commands; only `#[...]` array literals may use `#`')
    if (escaped := re.search('[«»]', text)):
        raise ValueError(f'Policy.lean line {text.count(chr(10), 0, escaped.start()) + 1}: the escaped identifier '
                         f'delimiter {escaped[0]} is outside the policy source rules, because an escaped name can '
                         'hide a namespace or command token; use a plain identifier')
    if (interp := re.search(r'[A-Za-z_]!\s*"', text)):
        raise ValueError(f'Policy.lean line {text.count(chr(10), 0, interp.start()) + 1}: interpolated strings '
                         '(`s!"..."`, `f!"..."`, `m!"..."`) are outside the policy source rules, because code inside '
                         'the braces can hide what follows from the source gate')
    found = BANNED.search(text)
    if found:
        line = text.count('\n', 0, found.start()) + 1
        raise ValueError(f'Policy.lean line {line}: {found[0]} is outside the policy source rules')
    check_sliced_selector(text)            # a tree and a PhaseTripleProduct policy mention the name only to be refused by it
    check_pp_entry_selector(text)          # a PhaseTripleProduct policy mentions it only to be refused by it
    check_overflow_selector(text)          # shave: a tree takes it (PhaseProduct board); its forms and options are checked
    overflow = overflow_mentioned(text)    # shave
    if _TREE_NAMESPACE_LINE.search(text):
        if qualify_full_run:
            raise ValueError(f'{TREE_REFUSAL}: a tree submission has no full-run qualification')
        validate_tree(text)
        if ('submittedDesign' in default_selectors(text)[1]
                and 'submittedDesign' in default_selectors(text, forms=_MEASURED_FORMS, declarations=_MEASURED_DECL)[1]):
            raise ValueError(f'{READOUT_REFUSAL}: {_twice(text, "submittedDesign")}')
        check_optin_pinned(text)       # last: a pair the pinned ForShor refuses, in its words (`OPTIN_LIFTED_AT_PIN`)
        return
    design_full_run = False if qualify_full_run else check_full_run_selector(text)
    default_full_run = design_full_run or 'submittedFullRunDesign' in default_selectors(text)[1]
    hybrid = check_comparator_selector(text)
    default_comparator = hybrid or any(name in default_selectors(text)[1] for name in COMPARATOR_SELECTORS)
    # freeing:C1 begin -- beside the hybrid the driver is its cuts, and catalyticB2 is priced on them
    # freeing:C5 begin -- and on the reference multiplication catalyticB2 is priced on the driver-patched census
    # (`export_v2.aqft_primitive`): the pair `.catalyticB2` + `submittedAqftDriver` is refused on neither topology; the call stays,
    # it is the gate's check of the driver's own form
    check_aqft_selector(text)
    # freeing:C1 end
    # freeing:C5 end
    aqft = aqft_mentioned(text)
    check_leaf_selector(text)
    leaf = leaf_mentioned(text)
    # freeing:F2 begin
    # A PhaseTripleProduct leaf is a `rotations` method and has no use for the full-run framework (which a PhaseProduct leaf
    # may import for its steps): beside it that import stays the one an ordinary submission may not make.
    leaf_imports = {LEAF_IMPORT} if _BOARD_NAMESPACE.findall(text) == ['PTPPolicySubmission'] else {LEAF_IMPORT, FULL_RUN_IMPORT}
    # freeing:F2 end
    header = True
    for number, line in enumerate(text.splitlines(), 1):
        line = line.strip()
        if not line:
            continue
        if re.match(r'import\b', line):
            # Same four refusal conditions as before, in the same order, each now naming its own cause: an
            # unapproved module and a misplaced or empty import are participant errors, while the full-run
            # framework is a valid import only beside the design it is needed for.
            modules = line.split()[1:]
            if not header:
                raise ValueError(f'{IMPORT_REFUSAL}: line {number} is an `import` after the header; every import '
                                 "belongs in the file's header, before the first command")
            if not modules:
                raise ValueError(f'{IMPORT_REFUSAL}: line {number} is an `import` with no module name')
            allowed = (ALLOWED_IMPORTS | ({FULL_RUN_IMPORT} if qualify_full_run or default_full_run else set())
                       | ({COMPARATOR_IMPORT} if default_comparator else set())
                       | ({AQFT_IMPORT} if aqft else set())
                       | (leaf_imports if leaf else set())    # freeing:F2
                       | ({OVERFLOW_IMPORT} if overflow else set()))   # shave
            if (unapproved := [m for m in modules if m not in allowed]):
                if COMPARATOR_IMPORT in unapproved:
                    raise ValueError(f'{IMPORT_REFUSAL}: line {number} imports {COMPARATOR_IMPORT}, which an ordinary '
                                     f'submission may import only together with the explicit default '
                                     f'`{SHIPPED_COMPARATOR_FORM}`')
                if OVERFLOW_IMPORT in unapproved:      # shave
                    raise ValueError(f'{IMPORT_REFUSAL}: line {number} imports {OVERFLOW_IMPORT}, which a submission may '
                                     f'import only together with a `{OVERFLOW_NAME}` declaration')
                if AQFT_IMPORT in unapproved:
                    raise ValueError(f'{IMPORT_REFUSAL}: line {number} imports {AQFT_IMPORT}, which a submission may '
                                     'import only together with a `submittedAqftDriver` declaration')
                if FULL_RUN_IMPORT in unapproved:
                    raise ValueError(f'{IMPORT_REFUSAL}: line {number} imports {FULL_RUN_IMPORT}, which an ordinary '
                                     f'submission may import only together with the explicit default '
                                     f'`{SHIPPED_FULL_RUN_FORM}`, or together with a reference-topology QFT design '
                                     'declared beside the semiclassical readout')
                raise ValueError(f'{IMPORT_REFUSAL}: line {number} imports {", ".join(unapproved)}, which '
                                 f'{"is" if len(unapproved) == 1 else "are"} not an approved template module')
        elif header:
            if not HEADER_END.match(line):
                raise ValueError(f'Policy.lean has an unsupported import/header; use the shipped template: line '
                                 f'{number} begins with {line.split()[0]!r}, which is not one of the template\'s '
                                 'header commands')
            header = False
    # The coherent default and the semiclassical readout are recognised by two passes, so a file declaring both passed
    # here (`declared_readout` refuses it before any build); refused by name, last, so no other refusal moves.
    if ('submittedDesign' in default_selectors(text)[1]
            and 'submittedDesign' in default_selectors(text, forms=_MEASURED_FORMS, declarations=_MEASURED_DECL)[1]):
        raise ValueError(f'{READOUT_REFUSAL}: {_twice(text, "submittedDesign")}')
    # Last, so every refusal above keeps its text: a pair the pinned ForShor refuses that nothing above refused is refused in
    # that commit's words (`OPTIN_LIFTED_AT_PIN`). The full-run qualification route builds the design in Lean itself.
    if not qualify_full_run:
        check_optin_pinned(text)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source', nargs='?', type=Path)
    parser.add_argument('--stdin', action='store_true')
    parser.add_argument('--qualify-full-run', action='store_true', help='Use only in the local full-run qualification harness, which does not publish')
    parser.add_argument('--artifacts', type=Path, help='Update the trusted preflight report on a source-rule refusal')
    parser.add_argument('--intake-state', type=Path, help='Path to trusted intake-state.json governing windowingIntake')
    args = parser.parse_args()
    if args.stdin == (args.source is not None):
        parser.error('Provide one policy file or --stdin')
    if args.qualify_full_run and args.artifacts is not None:
        parser.error('--qualify-full-run cannot be used for ordinary preflight artifacts')
    try:
        # Keep original proposal bytes and normalize legacy policies identically
        # for both transports. Even all-CRLF input can shrink by at most half.
        limit = 2 * (MAX_BYTES + 1)
        if args.stdin:
            raw = sys.stdin.buffer.read(limit)
        else:
            with args.source.open('rb') as stream:
                raw = stream.read(limit)
        source = raw.decode('utf-8')
        if is_windowed_source(source):
            if not args.stdin and args.source.is_symlink():
                raise ValueError('R:window-file: links are not allowed')
        else:
            source = source.replace('\r\n', '\n').replace('\r', '\n')
        validate(source, qualify_full_run=args.qualify_full_run, windowing_intake=read_windowing_intake(args.intake_state))
    except ValueError as error:
        incomplete = isinstance(error, WindowedIncomplete)
        if args.artifacts:
            report = args.artifacts / 'table-generation-submission-result.json'
            result = json.loads(report.read_text())
            if result.get('kind') not in ('policy', 'windowed') or result.get('phase') != 'preflight':
                raise RuntimeError('Expected a trusted policy preflight result')
            result['status'] = 'failure'
            name, details = 'policy-source', str(error)
            if incomplete:
                from scripts.policy_verifier import stop_detail
                name, details = 'verification', stop_detail('deterministic', details)
            result.setdefault('checks', []).append({'name': name, 'status': 'failure', 'details': details})
            report.write_text(json.dumps(result, indent=2) + '\n')
            summary = args.artifacts / 'table-generation-summary.md'
            with summary.open('a') as output:
                title = 'Verification stopped' if incomplete else 'Policy source refused'
                output.write(f'\n## {title}\n\n{details}\n')
        parser.exit(2 if incomplete else 1, f'{error}\n')
    except OSError as error:
        parser.exit(1, f'{error}\n')


if __name__ == '__main__':
    main()
