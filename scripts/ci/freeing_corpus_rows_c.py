"""Freed-shape corpus, row group C: D1 D2 D3 D4 D5 (the bit-sliced adder beside the hybrid, the driver, on the tree board, on PTP and
beside `.catalyticB2`), F2 (a PTP leaf), F3 (PTP `.catalyticB2`), F4 (PTP general points), I6 (PTP archive analogue) and the keep
controls K-SLICED (the sliced options that stay refused) (WS-V S2a).

`TEXT_SHAPES` are Lean bodies crossed with boards x headers; `CALL_SHAPES` are calls into pure-Python layers below the gate. See
`freeing_corpus.py` for the contract. Every shape was run at the base commit 3fb02c0 (`freeing_corpus.py show <id>`).

HOW THE SLICED TWINS ARE BUILT. The shipped declaration is `def slicedAdd : Bool := true` (`policy_source.SHIPPED_SLICED_FORM`; the brief's
`submittedSlicedAdd` is not a name in this tree). `validate` and `validate_qfr` are the only gate entry points that read it, and they read it
BEFORE the import header, so a sliced refusal shows under every header. The twin of a free shape is the SAME body with the declaration line
replaced by one comment line (`-- slicedAdd off`): same line layout, everything beside the declaration unchanged, so the twin's verdict is what the
gate says about the rest of the file once the declaration composes with it (accepted, or the header's own refusal for the pairs a header blocks).
Bodies that would still meet a second sliced refusal after the row is freed (a catalytic phase-product step or a synthesis method beside the hybrid)
are not free shapes; they are kept controls whose message moves from the freed id to the one that stays.
"""
import tempfile
from pathlib import Path
from types import SimpleNamespace

from freeing_corpus import CallShape, TextShape                      # noqa: F401
from source_gate_surface import _DESIGN, _MEASURED                    # the main corpus' own templates
import policy_source as ps

HYBRID = 'def submittedComparator : Shor.ComparatorChoice := .hrsPPHybrid\n'
CUTS = 'def submittedHybridApproxCT : Shor.HybridApproxCT := { wide := some 85 }\n'
ROUTE = 'def submittedScaledCatalyticRoute : Shor.ScaledCatalyticRoute := .extendedHalf\n'
CAT = '(.catalytic ⟨1, 3, by decide, by decide, by decide⟩)'
CAT_FAMILY = '⟨.catalytic, .approximate ⟨25, 5, by decide, by decide, by decide⟩⟩'
B2 = 'def submittedPrimitive : Shor.PrimitiveSynthesis := .catalyticB2\n'
SLICED = 'def slicedAdd : Bool := true\n'
OFF = '-- slicedAdd off\n'                    # the twin's one line in place of the declaration


def aqft(fields):
    return f'def submittedAqftDriver : Shor.AqftDriver := {{ {fields} }}\n'


def design(fields):
    """A full-run design on its own lines, closed by a newline so the next command starts a line (`_DESIGN` itself does not)."""
    return _DESIGN.format(fields) + '\n'


def leaf(value):
    return f'def submittedPhaseLeaf : Shor.PhaseLeaf := {value}\n'


def free(shape_id, row, body, freed, *, primary, boards=("PolicySubmission",), after, blind, note=""):
    """A free text shape whose body ends with the sliced declaration; its twin has the comment line instead."""
    assert body.endswith(SLICED)
    return TextShape(id=shape_id, row=row, role="free", body=body, twin=body[:-len(SLICED)] + OFF, freed=freed, boards=boards,
                     primary=primary, after=after, blind_layers=blind, note=note)


def keep(shape_id, row, body, freed, *, primary=("PolicySubmission", "policy"), boards=("PolicySubmission",), note=""):
    return TextShape(id=shape_id, row=row, role="keep", body=body, freed=freed, boards=boards, primary=primary, note=note)


_PRICE_BLIND = {"pricing": 'priced after this layer; not evaluated here',
                "site": 'decided by the site after this layer; not evaluated here'}

# ---------------------------------------------------------------------------------------------------------- D1 sliced + hybrid
_D1 = r"R:sliced-hybrid"
_D1_PRIMARY = ("PolicySubmission", "policy+comparator")
_D1_AFTER = "gate accepts the sliced declaration beside the HRS-PP-hybrid; the rest of the file is judged as without it"
_D1_BLIND = {"lean:PolicyCheck": "decided by ForShor's Lean check after this layer; not evaluated here", **_PRICE_BLIND}

TEXT_SHAPES = [
    free("D1/hybrid-sliced", "D1", HYBRID + SLICED, _D1, primary=_D1_PRIMARY, after=_D1_AFTER, blind=_D1_BLIND),
    free("D1/hybrid-measured-sliced", "D1", _MEASURED + HYBRID + SLICED, _D1, primary=_D1_PRIMARY,
         after=_D1_AFTER + " and the semiclassical readout", blind=_D1_BLIND),
    free("D1/hybrid-cuts-sliced", "D1", _MEASURED + HYBRID + CUTS + SLICED, _D1, primary=_D1_PRIMARY,
         after=_D1_AFTER + " with its approximate-CT cuts", blind=_D1_BLIND),
    free("D1/hybrid-route-design-sliced", "D1",
         _MEASURED + HYBRID + ROUTE + design(f'comparator := some {CAT_FAMILY}') + SLICED, _D1,
         primary=("PolicySubmission", "policy+fullrun"), after=_D1_AFTER + " with a comparator family and the catalytic route",
         blind=_D1_BLIND),
    # neighbours: the same two options without their partner (admitted today and after)
    TextShape(id="D1/hybrid-alone", row="D1", role="neighbour", body=_MEASURED + HYBRID + OFF, primary=_D1_PRIMARY,
              note="the twin of the free D1 shapes: the hybrid with no sliced declaration"),
    TextShape(id="D1/sliced-measured-alone", row="D1", role="neighbour", body=_MEASURED + SLICED, primary=("PolicySubmission", "policy"),
              note="the sliced adder beside the semiclassical readout, admitted today (what D1 extends)"),
    # control: the hybrid's refusal is freed, a synthesis method beside it keeps its own sliced id
    keep("D1/hybrid-step-method-sliced", "D1", _MEASURED + HYBRID + design('step2 := some .fallback') + SLICED,
         r"R:sliced-(?:hybrid|synthesis)", primary=_D1_PRIMARY,
         note="refused today by R:sliced-hybrid (it is checked first); after D1 it meets R:sliced-synthesis (a step's method), which stays"),

    # ------------------------------------------------------------------------------------------------ D2 sliced + aqft driver
    free("D2/aqft-sliced", "D2", aqft('work := .directCT 85') + SLICED, r"R:sliced-aqft", primary=("PolicySubmission", "policy"),
         after="gate accepts the sliced declaration beside an approximate-QFT driver", blind={
             "lean:PolicyCheck": "decided by ForShor's Lean check after this layer; not evaluated here", **_PRICE_BLIND}),
    free("D2/aqft-measured-sliced", "D2", _MEASURED + aqft('work := .directCT 85') + SLICED, r"R:sliced-aqft",
         primary=("PolicySubmission", "policy"), after="gate accepts it beside the driver and the semiclassical readout", blind={
             "lean:PolicyCheck": "decided by ForShor's Lean check after this layer; not evaluated here", **_PRICE_BLIND}),
    free("D2/aqft-classic-sliced", "D2", aqft('work := .classic 60') + SLICED, r"R:sliced-aqft", primary=("PolicySubmission", "policy"),
         after="gate accepts it beside a classic-cut driver", blind={
             "lean:PolicyCheck": "decided by ForShor's Lean check after this layer; not evaluated here", **_PRICE_BLIND}),
    free("D2/aqft-arithmetic-slots-sliced", "D2", _MEASURED + aqft('dataCarry := .arithmeticCT 85, scratch := .exact') + SLICED,
         r"R:sliced-aqft", primary=("PolicySubmission", "policy"), after="gate accepts it beside an arithmeticCT driver on two roles",
         blind={"lean:PolicyCheck": "decided by ForShor's Lean check after this layer; not evaluated here", **_PRICE_BLIND}),
    free("D2/aqft-design-sliced", "D2",
         _MEASURED + aqft('work := .directCT 85') + design(f'data := some {CAT_FAMILY}') + SLICED, r"R:sliced-aqft",
         primary=("PolicySubmission", "policy+fullrun"), after="gate accepts it beside a driver and a QFT design",
         blind={"lean:PolicyCheck": "decided by ForShor's Lean check after this layer; not evaluated here", **_PRICE_BLIND}),
    TextShape(id="D2/aqft-alone", row="D2", role="neighbour", body=aqft('work := .directCT 85') + OFF, primary=("PolicySubmission", "policy"),
              note="the twin of the free D2 shapes: the driver with no sliced declaration"),
    keep("D2/aqft-step-sliced", "D2", _MEASURED + aqft('work := .directCT 85') + design(f'step2 := some {CAT}') + SLICED,
         r"R:sliced-(?:aqft|phase-step)", primary=("PolicySubmission", "policy+fullrun"),
         note="a catalytic step beside a driver is refused by RULE-112 already (not the sliced id); the sliced declaration keeps R:sliced-phase-step after D2"),

    # ------------------------------------------------------------------------------------------------ D5 sliced + .catalyticB2
    free("D5/b2-sliced", "D5", B2 + SLICED, r"R:sliced-full-primitive", primary=("PolicySubmission", "policy"),
         after="gate accepts the sliced declaration beside the full-board primitive .catalyticB2", blind={
             "lean:PolicyCheck": "decided by ForShor's Lean check after this layer; not evaluated here", **_PRICE_BLIND}),
    free("D5/b2-measured-sliced", "D5", _MEASURED + B2 + SLICED, r"R:sliced-full-primitive", primary=("PolicySubmission", "policy"),
         after="gate accepts it beside .catalyticB2 and the semiclassical readout (the readout route the primitive prices on)", blind={
             "lean:PolicyCheck": "decided by ForShor's Lean check after this layer; not evaluated here", **_PRICE_BLIND}),
    free("D5/b2-design-sliced", "D5", _MEASURED + B2 + design('data := some ⟨.rossSelinger, .exact⟩') + SLICED,
         r"R:sliced-full-primitive", primary=("PolicySubmission", "policy+fullrun"),
         after="gate accepts it beside .catalyticB2 and a full-run design", blind={
             "lean:PolicyCheck": "decided by ForShor's Lean check after this layer; not evaluated here", **_PRICE_BLIND}),
    free("D5/b2-exponent-sliced", "D5", B2 + design(f'exponent := some {CAT_FAMILY}') + SLICED, r"R:sliced-full-primitive",
         primary=("PolicySubmission", "policy+fullrun"), after="gate accepts it beside .catalyticB2 and the coherent exponent QFT family",
         blind={"lean:PolicyCheck": "decided by ForShor's Lean check after this layer; not evaluated here", **_PRICE_BLIND}),
    TextShape(id="D5/b2-alone", row="D5", role="neighbour", body=_MEASURED + B2 + OFF, primary=("PolicySubmission", "policy"),
              note="the twin of the free D5 shapes: .catalyticB2 with no sliced declaration"),
    keep("D5/b2-step-sliced", "D5", _MEASURED + B2 + design(f'step2 := some {CAT}') + SLICED,
         r"R:sliced-(?:full-primitive|phase-step)", primary=("PolicySubmission", "policy+fullrun"),
         note="RULE-113 (a catalytic step beside .catalyticB2) is the C3 row; the sliced declaration keeps R:sliced-phase-step after D5"),
]


# ---------------------------------------------------------------------------------------------------------- D3 sliced on a tree
TREE_BASE = ''.join(f'import {m}\n' for m in ps.TREE_IMPORTS)
TREE_FULL = TREE_BASE + f'import {ps.FULL_RUN_IMPORT}\n'
TREE_BAD = TREE_BASE + 'import ForShor.OtherModule\n'


def tree_source(body, imports=TREE_BASE):
    """A tree submission in the shipped shape (`validate_tree`): one namespace, `def policy : ShorTreeSubmission` last."""
    return (f'{imports}namespace TreePolicySubmission\n\nopen Shor Operations\n\n{body}\n'
            'def policy : ShorTreeSubmission := Shor.ShorTreeSubmission.leaf\nend TreePolicySubmission\n')


def tree_free(shape_id, body, header_imports, *, after):
    """A free tree shape: `header_imports` = {header_key: imports text}; twin = the tree with the comment line instead."""
    assert body.endswith(SLICED)
    twin = body[:-len(SLICED)] + OFF
    sources = {("TreePolicySubmission", k): tree_source(body, v) for k, v in header_imports.items()}
    twins = {("TreePolicySubmission", k): tree_source(twin, v) for k, v in header_imports.items()}
    first = next(iter(header_imports))
    return TextShape(id=shape_id, row="D3", role="free", body=body, twin=twin, sources=sources, twin_sources=twins,
                     freed=r"R:sliced-tree", primary=("TreePolicySubmission", first), after=after,
                     blind_layers={"lean:PolicyCheck": "decided by ForShor's Lean check after this layer; not evaluated here",
                                   "pricing": 'priced after this layer; not evaluated here',
                                   "site": 'decided by the site after this layer; not evaluated here'})


TEXT_SHAPES += [
    tree_free("D3/tree-sliced", SLICED, {"tree": TREE_BASE, "tree-bad-import": TREE_BAD},
              after="gate accepts the sliced declaration inside namespace TreePolicySubmission (RULE-088 tree half)"),
    tree_free("D3/tree-measured-sliced", _MEASURED + SLICED, {"tree": TREE_BASE},
              after="gate accepts it on a tree that declares the semiclassical readout"),
    tree_free("D3/tree-design-sliced", _MEASURED + design(f'data := some {CAT_FAMILY}') + SLICED, {"tree+fullrun": TREE_FULL},
              after="gate accepts it on a tree beside a full-run QFT design"),
    TextShape(id="D3/tree-alone", row="D3", role="neighbour", body=OFF, primary=("TreePolicySubmission", "tree"),
              sources={("TreePolicySubmission", "tree"): tree_source(OFF)},
              note="the twin of the free D3 shapes: the shipped tree with no sliced declaration (admitted today)"),
    TextShape(id="D3/tree-hybrid-sliced", row="D3", role="keep", body=HYBRID + SLICED, primary=("TreePolicySubmission", "tree"),
              sources={("TreePolicySubmission", "tree"): tree_source(HYBRID + SLICED),
                       ("TreePolicySubmission", "tree+comparator"): tree_source(HYBRID + SLICED, TREE_BASE + f'import {ps.COMPARATOR_IMPORT}\n')},
              freed=r"R:sliced-(?:tree|hybrid)",
              note="a tree beside the hybrid: refused by R:sliced-tree today; once D3 alone is freed it meets R:sliced-hybrid, which only D1 frees"),
    TextShape(id="D3/tree-sliced-wrong-form", row="D3", role="keep", body='def slicedAdd : Bool := false\n',
              sources={("TreePolicySubmission", "tree"): tree_source('def slicedAdd : Bool := false\n')},
              primary=("TreePolicySubmission", "tree"), freed=r"R:sliced-(?:tree|form)",
              note="a non-shipped value on a tree: refused by R:sliced-tree today and by R:sliced-form once the tree half is freed (RULE-087/089 stay)"),
    TextShape(id="D3/tree-sliced-twice", row="D3", role="keep", body=SLICED + SLICED,
              sources={("TreePolicySubmission", "tree"): tree_source(SLICED + SLICED)},
              primary=("TreePolicySubmission", "tree"), freed=r"R:sliced-(?:tree|twice)",
              note="declared twice on a tree: R:sliced-tree today, R:sliced-twice once the tree half is freed"),
]

# ---------------------------------------------------------------------------------------------------------- D4 sliced on PTP
_PTP = ("PTPPolicySubmission",)
_D4_BLIND = {"lean:PolicyCheck": "decided by ForShor's Lean check after this layer; not evaluated here",
             "pricing": 'priced after this layer; not evaluated here',
             "site": 'decided by the site after this layer; not evaluated here'}


def d4(shape_id, body, after, primary=("PTPPolicySubmission", "policy")):
    return free(shape_id, "D4", body, r"R:sliced-ptp", primary=primary, boards=_PTP, after=after, blind=_D4_BLIND)


TEXT_SHAPES += [
    d4("D4/ptp-sliced", 'def x := 1\n' + SLICED, "gate accepts the sliced declaration inside namespace PTPPolicySubmission (RULE-088 ptp half)"),
    d4("D4/ptp-sliced-first", SLICED, "gate accepts it as the only command of a PTP policy namespace"),
    d4("D4/ptp-points-sliced", 'def points := #[1, 2, 3]\n' + SLICED, "gate accepts it beside a data command"),
    d4("D4/ptp-measured-sliced", _MEASURED + SLICED, "gate accepts it beside the semiclassical readout declaration on a PTP policy"),
    TextShape(id="D4/ptp-alone", row="D4", role="neighbour", body='def x := 1\n' + OFF, boards=_PTP, primary=("PTPPolicySubmission", "policy"),
              note="the twin of the free D4 shapes: a PTP policy with no sliced declaration (admitted today)"),
    TextShape(id="D4/ptp-sliced-wrong-form", row="D4", role="keep", body='def slicedAdd : Bool := false\n', boards=_PTP,
              primary=("PTPPolicySubmission", "policy"), freed=r"R:sliced-(?:ptp|form)",
              note="a non-shipped value on PTP: R:sliced-ptp today, R:sliced-form once the PTP half is freed"),
    TextShape(id="D4/ptp-sliced-twice", row="D4", role="keep", body=SLICED + SLICED, boards=_PTP, primary=("PTPPolicySubmission", "policy"),
              freed=r"R:sliced-(?:ptp|twice)", note="declared twice on PTP: R:sliced-ptp today, R:sliced-twice once the PTP half is freed"),
]

# ---------------------------------------------------------------------------------------------------------- K-SLICED (stay refused)
_K = "K-SLICED"
_LEAF_FREED = r"R:sliced-leaf"
TEXT_SHAPES += [
    keep(f"{_K}/leaf-rotations", _K, _MEASURED + leaf('.rotations .fallback') + SLICED, _LEAF_FREED,
         note="a PhaseProduct leaf beside the sliced adder (refused at the base; priced since, the flip list declares it)"),
    keep(f"{_K}/leaf-uniform", _K, _MEASURED + leaf('.uniform') + SLICED, _LEAF_FREED, note="the uniform leaf is catalyticB2 priced by the leaf"),
    keep(f"{_K}/leaf-cma", _K,
         _MEASURED + leaf('.cma ⟨25, 5, by decide, by decide, by decide⟩ (some 24) .mixedFallback') + SLICED, _LEAF_FREED,
         note="a cma leaf beside the sliced adder"),
    keep(f"{_K}/primitive-adaptive-b3", _K, 'def submittedPrimitive : Shor.PrimitiveSynthesis := .adaptiveB3\n' + SLICED, r"R:sliced-primitive",
         note="the standalone primitive route is local only; .adaptiveB3 is refused by RULE-129 as well"),
    keep(f"{_K}/synthesis-family", _K, _MEASURED + design('dataRotations := some .fallback') + SLICED, r"R:sliced-synthesis",
         primary=("PolicySubmission", "policy+fullrun"), note="a synthesis method on a QFT family beside the sliced adder"),
    keep(f"{_K}/synthesis-global", _K, _MEASURED + design('synthesis := some .direct') + SLICED, r"R:sliced-synthesis",
         primary=("PolicySubmission", "policy+fullrun"), note="the global synthesis method beside the sliced adder"),
    keep(f"{_K}/phase-step", _K, _MEASURED + design(f'step2 := some {CAT}') + SLICED, r"R:sliced-phase-step",
         primary=("PolicySubmission", "policy+fullrun"), note="a catalytic phase-product step beside the sliced adder"),
    keep(f"{_K}/twice", _K, SLICED + SLICED, r"R:sliced-twice", note="RULE-087: declared exactly once"),
    keep(f"{_K}/form-false", _K, 'def slicedAdd : Bool := false\n', r"R:sliced-form", note="RULE-089: only the shipped form"),
    keep(f"{_K}/form-private", _K, 'private def slicedAdd : Bool := true\n', r"R:sliced-form", note="RULE-089: no modifier before the declaration"),
    keep(f"{_K}/form-untyped", _K, 'def slicedAdd := true\n', r"R:sliced-form", note="RULE-089: typed Bool"),
    keep(f"{_K}/form-mention", _K, SLICED + 'def y : Bool := slicedAdd\n', r"R:sliced-form", note="RULE-089: mentioned nowhere else"),
]
# the last control needs its own namespace, so it carries explicit sources instead of the board crossing
TEXT_SHAPES.append(TextShape(
    id=f"{_K}/other-namespace", row=_K, role="keep", body=SLICED, primary=("Elsewhere", "policy"), freed=r"R:sliced-form",
    sources={("Elsewhere", "policy"): f"import {ps.TREE_IMPORTS[1]}\nnamespace Elsewhere\n{SLICED}\nend Elsewhere\n"},
    note="declared outside a policy board (namespace Elsewhere): not a recognised declaration, refused by the form rule"))


# ---------------------------------------------------------------------------------------------------------- F2 PTP leaf (text)
_F2 = r"R:leaf-ptp"
_F2_BLIND = {"lean:print": 'uses a document that Lean did not print for this shape; not evaluated here',
             "lean:PolicyCheck": "decided by ForShor's Lean check after this layer; not evaluated here",
             "pricing": 'priced after this layer; not evaluated here',
             "site": 'decided by the site after this layer; not evaluated here'}
_F2_PRIMARY = ("PTPPolicySubmission", "policy")


def f2_free(shape_id, body, after):
    """The twin is the same body with the leaf line replaced by one comment line (`-- leaf off`)."""
    lines = body.split("\n")
    assert any(ln.startswith("def submittedPhaseLeaf") for ln in lines)
    twin = "\n".join("-- leaf off" if ln.startswith("def submittedPhaseLeaf") else ln for ln in lines)
    return TextShape(id=shape_id, row="F2", role="free", body=body, twin=twin, freed=_F2, boards=_PTP, primary=_F2_PRIMARY,
                     after=after, blind_layers=_F2_BLIND)


TEXT_SHAPES += [
    f2_free("F2/ptp-leaf-fallback", leaf('.rotations .fallback'), "gate accepts a rotations leaf with the fallback method inside namespace PTPPolicySubmission"),
    f2_free("F2/ptp-leaf-mixed-fallback", leaf('.rotations .mixedFallback'), "gate accepts a rotations leaf with the mixed-fallback method on PTP"),
    f2_free("F2/ptp-leaf-direct", leaf('.rotations .direct'), "gate accepts a rotations leaf with the direct method on PTP"),
    f2_free("F2/ptp-leaf-measured", _MEASURED + leaf('.rotations .fallback'), "gate accepts a rotations leaf on PTP beside the semiclassical readout declaration"),
    f2_free("F2/ptp-leaf-explicit-default", leaf('.rotations .rossSelinger'),
            "the explicit default leaf is omission on PhaseProduct; on PTP it is refused by R:leaf-ptp today (consumed in the PTP namespace). Whether F2 admits it is an owner call"),
    TextShape(id="F2/ptp-leaf-uniform", row="F2", role="keep", body=leaf('.uniform'), freed=_F2, boards=_PTP, primary=_F2_PRIMARY,
              note="the uniform leaf stays refused on PTP (probe_F2: the rotations forms only)"),
    TextShape(id="F2/ptp-leaf-cma", row="F2", role="keep", freed=_F2, boards=_PTP, primary=_F2_PRIMARY,
              body=leaf('.cma ⟨25, 5, by decide, by decide, by decide⟩ (some 24) .mixedFallback'),
              note="a cma leaf stays refused on PTP (probe_F2: the rotations forms only)"),
    TextShape(id="F2/ptp-alone", row="F2", role="neighbour", body='-- leaf off\n', boards=_PTP, primary=_F2_PRIMARY,
              note="the twin of the free F2 shapes: a PTP policy with no leaf (admitted today)"),
    TextShape(id="F2/pp-leaf-fallback", row="F2", role="neighbour", body=leaf('.rotations .fallback'), primary=("PolicySubmission", "policy"),
              boards=("PolicySubmission",), note="the same leaf on the PhaseProduct board, admitted today"),
    # F3 has no gate refusal: validate admits `.catalyticB2` on PTP; the only gate-surface refusal, refuse_unqualified_primitive, is board-blind.
    TextShape(id="F3/ptp-b2-gate-accepts", row="F3", role="neighbour", body=B2, boards=_PTP, primary=_F2_PRIMARY,
              note="validate admits submittedPrimitive := .catalyticB2 on PTP today; refuse_unqualified_primitive (a gate entry point) refuses it on PTP and "
                   "PP alike (the readout route skips that call), so it carries no flip for F3: the F3 refusals are the intake call shapes"),
]


# ---------------------------------------------------------------------------------------------------------- call shapes
DECL = {"declaration": "slicedAdd", "sourceSha256": "ab" * 32}
LEAF_FALLBACK = {"schema": "forshor.phase-leaf/v1", "form": "rotations", "method": "fallback"}
LEAF_MIXED = {"schema": "forshor.phase-leaf/v1", "form": "rotations", "method": "mixed_fallback"}
HYBRID_SELECTION = {"comparator": "HRS-PP-hybrid", "readout": "semiclassical", "approx_ct": None, "scaled_route": "A", "design": None}
AQFT_DRIVER = {"schema": "forshor.aqft-driver/v1", "work": {"choice": "directCT", "t": 85}}
SYNTHESIS_SITES = {s: "fallback" for s in ("data", "work", "scratch", "step1", "step2", "step4", "step5", "rest")}
SHA = "a" * 40


def _src(body, board="PolicySubmission", header="policy"):
    from source_gate_surface import HEADERS
    return f"{HEADERS[header]}namespace {board}\n{body}\nend {board}\n"


def _tree_src(body):
    return tree_source(body)


def _request(**over):
    """`request.check_sliced_request` with nothing beside the declaration, unless `over` says otherwise (the real argument names)."""
    def run():
        from export_v2 import request
        args = dict(policy=SimpleNamespace(mode="pair"), pair="pair", hybrid=None, primitive=None, full_primitive=None, aqft=None,
                    aqft_hybrid=None, fallback=None, provider=None)
        args.update(over)
        return request.check_sliced_request(DECL, **args)
    return run


def _overlay(**over):
    def run():
        from export_v2 import sliced_add_overlay
        return sliced_add_overlay.check_request(DECL, **over)
    return run


def _beside(printed_of):
    def run():
        import intake_v2
        return intake_v2.check_sliced_beside(printed_of(intake_v2))
    return run


def _archive_index(*entries):
    return {"schema": "forshor.policy-archive/v1", "policies": list(entries)}


def _entry(policy_id=SHA, *, board="pp", mode="PhaseProduct", login="alice", **kind):
    return {"policy_id": policy_id, "digest": "d1", "mode": mode, "board": board, "sha256": "x", "path": f"p/{policy_id}",
            "source": {"github_login": login, "pr_number": 1, "created_at": "2026-01-01T00:00:00Z"}, **kind}


def _plan(index=None, **over):
    """`archive_policy.plan_readout_variant` on a synthetic index (no files, no network, no git)."""
    def run():
        import archive_policy
        args = dict(digest="d1", login="alice", head_sha="b" * 40, readout="coherent", mode="PhaseProduct", board="pp")
        args.update(over)
        return archive_policy.plan_readout_variant(index if index is not None else _archive_index(), **args)
    return run


def _from_lean(source, **kw):
    def run():
        import intake_v2
        return intake_v2.policy_from_lean(None, source, None, Path("/nonexistent"), **kw)
    return run


_ADDER_ARCHIVE = r"sliced-adder result is a PhaseProduct entry"


def _call(shape_id, row, role, run, subject, layer, freed=None, *, after="", blind=None, note="", engine=True):
    return CallShape(id=shape_id, row=row, role=role, run=run, subject=subject, layer=layer, freed=freed, after=after,
                     blind_layers=blind or {}, note=note, needs_engine=engine)


_CHECK_REQ = "export_v2.request.check_sliced_request"
_CHECK_OV = "export_v2.sliced_add_overlay.check_request"
_BESIDE = "intake_v2.check_sliced_beside"
_PLAN = "archive_policy.plan_readout_variant"
_PFL = "intake_v2.policy_from_lean"
_BELOW = {"pricing": 'priced after this layer; not evaluated here'}

CALL_SHAPES = []
add = CALL_SHAPES.append


def _row_calls(row, key, what, request_arg, overlay_arg, printed, archive_over, source=None):
    """The below-gate refusals of one sliced-beside row: the request guard, the overlay guard, the compiled-export guard, the archive axis and
    (when `source` is given) the intake's read of the source."""
    after = f"accepted: a sliced adder beside {what}"
    add(_call(f"{row}/request-{key}", row, "free", _request(**request_arg), _CHECK_REQ, "request", rf"R:sliced-{key}", after=after, blind=_BELOW))
    add(_call(f"{row}/overlay-{key}", row, "free", _overlay(**overlay_arg), _CHECK_OV, "overlay", rf"R:sliced-{key}", after=after, blind=_BELOW))
    add(_call(f"{row}/export-{key}", row, "free", _beside(printed), _BESIDE, "intake", rf"R:sliced-{key}", after=after, blind=_BELOW,
              engine=False))
    add(_call(f"{row}/archive-{key}", row, "free", _plan(adder="sliced", readout="semiclassical", **archive_over), _PLAN, "archive", _ADDER_ARCHIVE,
              after=after, blind={"site": 'decided by the site after this layer; not evaluated here'},
              engine=False))
    if source is not None:
        add(_call(f"{row}/intake-{key}", row, "free", _from_lean(source, qualify_readout=True), _PFL, "intake", rf"R:sliced-{key}", after=after,
                  blind={**_BELOW, "lean:print": 'uses a document that Lean did not print for this shape; not evaluated here'},
                  engine=False))


_RO = _MEASURED
_row_calls("D1", "hybrid", "the HRS-PP-hybrid comparator", {"hybrid": {}}, {"hybrid": {}},
           lambda m: {m.COMPARATOR_KEY: {}}, {"comparator": HYBRID_SELECTION}, _src(_RO + HYBRID + SLICED))
_row_calls("D2", "aqft", "an approximate-QFT driver", {"aqft": {}}, {"aqft": {}},
           lambda m: {m.AQFT_KEY: {}}, {"aqft": AQFT_DRIVER}, _src(_RO + aqft('work := .directCT 85') + SLICED))
_row_calls("D5", "full-primitive", "the full-board primitive .catalyticB2", {"full_primitive": {}}, {"full_primitive": {}},
           lambda m: {m.PRIMITIVE_KEY: {"scope": "pp"}}, {"full_primitive": "catalyticB2"}, _src(_RO + B2 + SLICED))

# D3: a tree (no archive axis refusal exists for it; the tree route has no readout route)
add(_call("D3/request-tree", "D3", "free", _request(provider=object()), _CHECK_REQ, "request", r"R:sliced-tree",
          after="accepted: a sliced adder on a tree's own census", blind=_BELOW))
add(_call("D3/overlay-tree", "D3", "free", _overlay(tree=True), _CHECK_OV, "overlay", r"R:sliced-tree",
          after="accepted: a sliced adder on a tree's own census", blind=_BELOW))
add(_call("D3/intake-source-tree", "D3", "free", lambda: __import__("intake_v2").sliced_declared(_tree_src(SLICED)), "intake_v2.sliced_declared",
          "intake", r"bit-sliced adder is a PhaseProduct band-policy option", after="accepted: the sliced declaration read from a tree source", blind=_BELOW, engine=False))

# D4: PTP
_ptp_after = "accepted: a sliced adder on a PhaseTripleProduct policy"
add(_call("D4/request-ptp", "D4", "free", _request(policy=SimpleNamespace(mode="ptp")), _CHECK_REQ, "request", r"R:sliced-ptp",
          after=_ptp_after, blind=_BELOW))
add(_call("D4/overlay-ptp", "D4", "free", _overlay(boards=["ptp"]), _CHECK_OV, "overlay", r"R:sliced-ptp", after=_ptp_after, blind=_BELOW))
add(_call("D4/archive-ptp", "D4", "free", _plan(adder="sliced", board="ptp", mode="PhaseTripleProduct"), _PLAN, "archive", _ADDER_ARCHIVE,
          after=_ptp_after, blind={"site": 'decided by the site after this layer; not evaluated here'}, engine=False))
add(_call("D4/intake-source-ptp", "D4", "free", _from_lean(_src(SLICED, "PTPPolicySubmission")), _PFL, "intake",
          r"bit-sliced adder is a PhaseProduct option: it is declared",
          after=_ptp_after, blind=_BELOW, engine=False))
# neighbours: the sliced adder beside nothing, accepted today at every layer
add(_call("D1/request-sliced-alone", "D1", "neighbour", _request(), _CHECK_REQ, "request", note="the sliced adder beside nothing (accepted today)"))
add(_call("D1/overlay-sliced-alone", "D1", "neighbour", _overlay(), _CHECK_OV, "overlay", note="accepted today"))
add(_call("D1/archive-sliced-readout", "D1", "neighbour", _plan(adder="sliced", readout="semiclassical"), _PLAN, "archive",
          note="a sliced result beside the semiclassical readout archives today", engine=False))
add(_call("D2/export-sliced-alone", "D2", "neighbour", _beside(lambda m: {}), _BESIDE, "intake", note="a compiled export with none of the refused keys",
          engine=False))
add(_call("D3/intake-source-pp", "D3", "neighbour", lambda: __import__("intake_v2").sliced_declared(_src(_RO + SLICED)), "intake_v2.sliced_declared",
          "intake", note="the same declaration on a PhaseProduct policy is read as sliced today", engine=False))
add(_call("D4/archive-pp-adder", "D4", "neighbour", _plan(adder="sliced"), _PLAN, "archive", note="the adder axis on board pp, accepted today",
          engine=False))
add(_call("D5/export-sliced-alone", "D5", "neighbour", _beside(lambda m: {m.PRIMITIVE_KEY: {"scope": "pp"}} and {}), _BESIDE, "intake",
          note="a compiled export with none of the refused keys", engine=False))

# K-SLICED below the gate: what stays refused at each layer
_K_AFTER = "stays refused"
for key, arg in (("leaf", {"leaf": {}}), ("primitive", {"primitive": {"x": 1}}), ("synthesis", {"fallback": {"x": 1}})):
    add(_call(f"K-SLICED/request-{key}", _K, "keep", _request(**({"fallback": {"x": 1}} if key == "synthesis" else arg)), _CHECK_REQ, "request",
              rf"R:sliced-{key}", note=f"the request guard keeps refusing a sliced adder beside {key}"))
add(_call("K-SLICED/overlay-leaf", _K, "keep", _overlay(leaf={}), _CHECK_OV, "overlay", r"R:sliced-leaf", note="the overlay guard, leaf"))
add(_call("K-SLICED/overlay-primitive", _K, "keep", _overlay(primitive={"x": 1}), _CHECK_OV, "overlay", r"R:sliced-primitive",
          note="the overlay guard, standalone primitive"))
add(_call("K-SLICED/overlay-synthesis", _K, "keep", _overlay(fallback={"x": 1}), _CHECK_OV, "overlay", r"R:sliced-synthesis",
          note="the overlay guard, synthesis method"))
add(_call("K-SLICED/export-leaf", _K, "keep", _beside(lambda m: {m.LEAF_KEY: {}}), _BESIDE, "intake", r"R:sliced-leaf",
          note="the compiled-export guard, leaf", engine=False))
add(_call("K-SLICED/export-primitive", _K, "keep", _beside(lambda m: {m.PRIMITIVE_KEY: {"scope": "standalone"}}), _BESIDE, "intake",
          r"R:sliced-primitive", note="the compiled-export guard, standalone primitive", engine=False))
add(_call("K-SLICED/archive-primitive", _K, "keep", _plan(adder="sliced", primitive="catalyticB2"), _PLAN, "archive", _ADDER_ARCHIVE,
          note="the archive keeps refusing a sliced result beside a standalone primitive", engine=False))
add(_call("K-SLICED/archive-synthesis", _K, "keep", _plan(adder="sliced", synthesis=SYNTHESIS_SITES), _PLAN, "archive", _ADDER_ARCHIVE,
          note="the archive keeps refusing a sliced result beside a synthesis method", engine=False))
add(_call("K-SLICED/request-form", _K, "keep", lambda: __import__("export_v2.request", fromlist=["x"]).check_sliced_request(
    {"declaration": "slicedAdd"}, policy=SimpleNamespace(mode="pair"), pair="pair", hybrid=None, primitive=None, full_primitive=None, aqft=None,
    aqft_hybrid=None, fallback=None, provider=None), _CHECK_REQ, "request", r"R:sliced-form", note="the declaration's own form, RULE-089"))

# ---------------------------------------------------------------------------------------------------------- F2 / F3 below the gate
_PTP_LEAF_AFTER = "accepted: a PhaseProduct-style rotations leaf on a PhaseTripleProduct policy"
_PTP_LEAF_BLIND = {"lean:print": 'uses a document that Lean did not print for this shape; not evaluated here',
                   "pricing": 'priced after this layer; not evaluated here'}
_PTP_DOC = {"schema": "forshor.ptp-policy-submission/v1", "submitted_phase_leaf": LEAF_FALLBACK}


def _parse_leaf(document):
    def run():
        from export_v2 import phase_leaf
        return phase_leaf.parse_leaf(document)
    return run


def _leaf_label(board, block, declared):
    def run():
        from export_v2 import request
        label = request.leaf_label_of([{"board": board, "panel": {"leaf": block}}])
        if label != declared:                    # request.py:732, copied: the build raises exactly this when the labels differ
            raise ValueError("the PhaseProduct leaf was not priced on every panel")
        return label
    return run


add(_call("F2/archive-ptp-leaf-fallback", "F2", "free",
          _plan(board="ptp", mode="PhaseTripleProduct", leaf=LEAF_FALLBACK), _PLAN, "archive", r"R:leaf-ptp", after=_PTP_LEAF_AFTER,
          blind={"site": 'decided by the site after this layer; not evaluated here'}, engine=False,
          note="archive_policy.py:459"))
add(_call("F2/archive-ptp-leaf-mixed", "F2", "free",
          _plan(board="ptp", mode="PhaseTripleProduct", leaf=LEAF_MIXED), _PLAN, "archive", r"R:leaf-ptp", after=_PTP_LEAF_AFTER,
          blind={"site": 'decided by the site after this layer; not evaluated here'}, engine=False, note="archive_policy.py:459, another method"))
add(_call("F2/parse-leaf-ptp-document", "F2", "free", _parse_leaf(_PTP_DOC), "export_v2.phase_leaf.parse_leaf", "overlay", r"R:leaf-ptp",
          after=_PTP_LEAF_AFTER, blind=_PTP_LEAF_BLIND, note="phase_leaf.py:222 on a forshor.ptp-* document"))
add(_call("F2/intake-ptp-leaf-source", "F2", "free", _from_lean(_src(leaf('.rotations .fallback'), "PTPPolicySubmission"), qualify_readout=True), _PFL,
          "intake", r"R:leaf-ptp", after=_PTP_LEAF_AFTER, blind=_PTP_LEAF_BLIND, engine=False,
          note="intake_v2.policy_from_lean reads the leaf with the gate's recogniser first; the :1675/:1682 refusals behind it are reachable only after the gate is freed"))
add(_call("F2/forshor-build-ptp-readout", "F2", "free", lambda: __import__("intake_v2")._forshor_build(
    None, "x", None, 1, "ptp", True, False, None, None), "intake_v2._forshor_build", "intake", r"readout qualification only supports PhaseProduct",
    after="accepted: the ForShor build asks for a PTP leaf print on the readout route", blind=_PTP_LEAF_BLIND,
    note="intake_v2.py:1498, reached before any checkout is read", engine=False))
add(_call("F2/request-leaf-label-ptp-panel", "F2", "free", _leaf_label("ptp", {"form": "rotations", "method": "fallback", "tKind": "expected"},
                                                                        {"form": "rotations", "method": "fallback"}),
          "export_v2.request.leaf_label_of", "request", r"was not priced on every panel", after="accepted: the ptp panel's leaf block is read",
          blind={"pricing": 'priced after this layer; not evaluated here'},
          note="request.py:303 filters ptp panels out of the label (no raise there); the build's comparison at :732 is applied inline"))
add(_call("F2/parse-leaf-ptp-cma", "F2", "keep",
          _parse_leaf({"schema": "forshor.ptp-policy-submission/v1", "submitted_phase_leaf": {
              "schema": "forshor.phase-leaf/v1", "form": "cma", "max_error": "25e-5", "max_leaf_bits": 24, "rest": "mixed_fallback"}}),
          "export_v2.phase_leaf.parse_leaf", "overlay", r"R:leaf-ptp", note="a cma leaf document on PTP stays refused (rotations forms only)"))
add(_call("F2/archive-synthesis-ptp", "F2", "keep",
          _plan(board="ptp", mode="PhaseTripleProduct", synthesis=SYNTHESIS_SITES), _PLAN, "archive", r"re-prices no board of a 'ptp' policy",
          note="the expected T must travel as a leaf: a synthesis axis on PTP stays refused (archive_policy.py:485)", engine=False))
add(_call("F2/parse-leaf-pp-document", "F2", "neighbour", _parse_leaf({**_PTP_DOC, "schema": "forshor.policy-submission/v1"}),
          "export_v2.phase_leaf.parse_leaf", "overlay", note="the same leaf on a PhaseProduct document parses today"))
add(_call("F2/archive-pp-leaf", "F2", "neighbour", _plan(leaf=LEAF_FALLBACK), _PLAN, "archive", note="a leaf on board pp archives today", engine=False))
add(_call("F2/request-leaf-label-pp-panel", "F2", "neighbour",
          _leaf_label("pp", {"form": "rotations", "method": "fallback", "tKind": "expected"}, {"form": "rotations", "method": "fallback"}),
          "export_v2.request.leaf_label_of", "request", note="a pp panel's leaf block is read today"))

_B2_PTP = _src(B2, "PTPPolicySubmission")
_F3_FREED = r"submittedPrimitive is not accepted for a scored submission"
_F3_BLIND = {"lean:print": 'uses a document that Lean did not print for this shape; not evaluated here',
             "pricing": 'priced after this layer; not evaluated here'}
add(_call("F3/intake-ptp-b2-readout-route", "F3", "free", _from_lean(_B2_PTP, qualify_readout=True), _PFL, "intake", _F3_FREED,
          after="accepted: .catalyticB2 priced on a PTP policy", blind=_F3_BLIND, engine=False,
          note="refuse_unqualified_primitive (intake_v2.py:347) is reached because full_board_primitive_declared reads only PolicySubmission"))
add(_call("F3/intake-ptp-b2-measured-readout", "F3", "free",
          _from_lean(_src(_MEASURED + B2, "PTPPolicySubmission"), qualify_readout=True), _PFL, "intake", _F3_FREED,
          after="accepted: .catalyticB2 beside the semiclassical readout on PTP", blind=_F3_BLIND, engine=False))
add(_call("F3/intake-ptp-b2-ordinary-route", "F3", "keep", _from_lean(_B2_PTP), _PFL, "intake", _F3_FREED, engine=False,
          note="without the readout route the standing refusal stays (it is the same text, the route decides)"))
add(_call("F3/recogniser-pp-b2", "F3", "neighbour", lambda: __import__("intake_v2").full_board_primitive_declared(_src(B2)),
          "intake_v2.full_board_primitive_declared", "intake", note="on PhaseProduct the recogniser names the primitive today", engine=False))

# ---------------------------------------------------------------------------------------------------------- F4 PTP general points
def _ptp_policy(replace):
    """`policies/ref_ptp_2048.json` with the first band's point(s) replaced (`{old: new}`): the PTP tables otherwise untouched."""
    import json as _json
    from freeing_corpus import ROOT
    doc = _json.loads((ROOT / "policies" / "ref_ptp_2048.json").read_text())
    band = doc["bands"][0]
    band["point_order"] = [replace.get(p, p) for p in band["point_order"]]
    return doc


def _admit(doc, mode):
    def run():
        from export_v2 import point_rule
        result = point_rule.admit_tables(doc["bands"], mode)
        problems = [p for b in result["bands"] for p in b["problems"] if "validPoint" in p]
        if not result["admissible"] and problems:
            raise ValueError(problems[0])
        return result["pointRule"]
    return run


def _check_policy(doc):
    def run():
        from export_v2 import point_rule
        record = point_rule.check_policy(doc, 2048)
        if record["verdict"] != "accepted":
            raise ValueError(f"{record['rejection']['stage']}: {record['rejection']['reason']}")
        return record["verdict"]
    return run


def _general_evidence(doc, board):
    def run():
        import json as _json
        from export_v2 import evidence
        from freeing_corpus import ROOT
        model = _json.loads((ROOT / "evaluation" / "export_v2" / "pytests" / "data" / "golden.json").read_text())["model"]
        got, why = evidence._general_from_envelope({}, doc, model, board)
        if got is None:
            raise ValueError(why)
        return got
    return run


_F4_BLIND = {"lean:PolicyCheck": "decided by ForShor's Lean check after this layer; not evaluated here",
             "lean:print": 'uses a document that Lean did not print for this shape; not evaluated here', "site": 'decided by the site after this layer; not evaluated here'}
_F4_PTP = _ptp_policy


def _scaled_add_pp():
    import json as _json
    from freeing_corpus import ROOT
    return _json.loads((ROOT / "evaluation" / "export_v2" / "pytests" / "data" / "nondyadic_tables.json").read_text())["scaledAdd"]["policy"]


def _lazy(f):
    def run():
        return f()()
    return run


_ADM = r"non-dyadic points: ForShor's PhaseTripleProduct contract keeps validPoint"
add(_call("F4/ptp-admit-tables-point-3", "F4", "free", _lazy(lambda: _admit(_ptp_policy({"-64": "3"}), "PhaseTripleProduct")),
          "export_v2.point_rule.admit_tables", "intake", _ADM, after="accepted on the general-kernel path: a PTP table with a point of 3", blind=_F4_BLIND,
          note="point_rule.py:364"))
add(_call("F4/ptp-admit-tables-point-third", "F4", "free", _lazy(lambda: _admit(_ptp_policy({"64": "1/3"}), "PhaseTripleProduct")),
          "export_v2.point_rule.admit_tables", "intake", _ADM, after="accepted on the general-kernel path: a PTP table with a reciprocal 1/3", blind=_F4_BLIND))
add(_call("F4/ptp-check-policy-point-3", "F4", "free", _lazy(lambda: _check_policy(_ptp_policy({"-64": "3"}))),
          "export_v2.point_rule.check_policy", "intake", r"points: a PhaseTripleProduct table on non-dyadic points has no general path",
          after="the cross-check agrees with the PTP kernel record", blind=_F4_BLIND, note="point_rule.py:461"))
add(_call("F4/ptp-evidence-general-board", "F4", "free", _lazy(lambda: _general_evidence(_ptp_policy({"-64": "3"}), "ptp")),
          "export_v2.evidence._general_from_envelope", "intake", r"general point rule admits PhaseProduct policies only",
          after="evidence of the general path is read for the ptp board", blind=_F4_BLIND, note="evidence.py:109"))
add(_call("F4/ptp-dyadic-check-policy", "F4", "keep", _lazy(lambda: _check_policy(_ptp_policy({}))), "export_v2.point_rule.check_policy", "intake",
          r"points: a PhaseTripleProduct table on non-dyadic points has no general path",
          note="a dyadic PTP policy never takes the general path; today the PTP refusal text is returned first, after F4 the dyadic refusal text, and it stays on the STO mirror"))
add(_call("F4/ptp-admit-tables-too-few-points", "F4", "keep", _lazy(lambda: _admit_few()), "export_v2.point_rule.admit_tables", "intake",
          r"point count",
          note="the table contract's other conjuncts stay: a PTP table with too few points is refused whatever its points are"))
add(_call("F4/pp-admit-tables-point-3", "F4", "neighbour", _lazy(lambda: _admit(_pp_general(), "PhaseProduct")), "export_v2.point_rule.admit_tables",
          "intake", note="the PhaseProduct general-kernel path admits non-dyadic points today"))
add(_call("F4/pp-check-policy-general", "F4", "neighbour", _lazy(lambda: _check_policy(_pp_general())), "export_v2.point_rule.check_policy", "intake",
          note="the PhaseProduct cross-check accepts a non-dyadic policy today"))


def _pp_general():
    return _scaled_add_pp()


def _admit_few():
    doc = _ptp_policy({})
    band = doc["bands"][0]
    band["point_order"] = band["point_order"][:-2]

    def run():
        from export_v2 import point_rule
        result = point_rule.admit_tables(doc["bands"], "PhaseTripleProduct")
        problems = [p for b in result["bands"] for p in b["problems"] if p.startswith("point count")]
        if problems:
            raise ValueError(problems[0])
        return result["pointRule"]
    return run


# ---------------------------------------------------------------------------------------------------------- I6 PTP archive analogue
_PTP_KW = dict(board="ptp", mode="PhaseTripleProduct")
_PTP_PLAIN = _entry(board="ptp", mode="PhaseTripleProduct")
_PTP_LEAFED = _entry("c" * 40, board="ptp", mode="PhaseTripleProduct", readout="coherent", boards=["ptp"], leaf=LEAF_FALLBACK)
_I6_AFTER = "archived: a PTP row keyed by its leaf beside the participant's plain PTP row"
_I6_BLIND = {"site": 'decided by the site after this layer; not evaluated here',
             "pricing": 'priced after this layer; not evaluated here'}


def _write_ptp_leaf():
    import archive_policy
    source = "-- policy\n"
    verification = {"leanSha256": archive_policy.sha256(source), "leanSource": source, "digest": "d1", "mode": "PhaseTripleProduct", "board": "ptp",
                    "createdAt": "2026-01-01T00:00:00Z", "policy": {}}
    with tempfile.TemporaryDirectory() as tmp:
        return archive_policy.write_policy(Path(tmp), verification, login="alice", pull=7, head_sha="b" * 40, run_id="1", source=source,
                                           leaf=LEAF_FALLBACK)


add(_call("I6/plan-ptp-leaf-first-entry", "I6", "free", _plan(**_PTP_KW, leaf=LEAF_FALLBACK), _PLAN, "archive", r"R:leaf-ptp", after=_I6_AFTER,
          blind=_I6_BLIND, engine=False, note="archive_policy.py:459; an empty index"))
add(_call("I6/plan-ptp-leaf-beside-plain-row", "I6", "free", _plan(_archive_index(_PTP_PLAIN), **_PTP_KW, leaf=LEAF_FALLBACK), _PLAN, "archive",
          r"R:leaf-ptp", after=_I6_AFTER, blind=_I6_BLIND, engine=False, note="archive_policy.py:459, :517; a plain PTP row of the same participant exists"))
add(_call("I6/plan-ptp-leaf-mixed-beside-leaf-row", "I6", "free",
          _plan(_archive_index(_PTP_LEAFED), **_PTP_KW, leaf=LEAF_MIXED), _PLAN, "archive", r"R:leaf-ptp",
          after="archived: a second leaf class of the same policy is its own row", blind=_I6_BLIND, engine=False,
          note="the earlier row is itself leaf-keyed (a synthetic entry; today no such row can be written)"))
add(_call("I6/write-ptp-leaf", "I6", "free", _write_ptp_leaf, "archive_policy.write_policy", "archive", r"R:leaf-ptp",
          after="written: a leaf-keyed PTP entry with boards [ptp] (a scratch checkout, no git)", blind=_I6_BLIND, engine=False,
          note="archive_policy.py:652-662 via write_policy into a temporary directory"))
add(_call("I6/plan-ptp-leaf-identical-repeat", "I6", "keep",
          _plan(_archive_index(_PTP_LEAFED), **_PTP_KW, leaf=LEAF_FALLBACK), _PLAN, "archive", r"R:leaf-ptp",
          note="the SAME leaf class beside an existing leaf row must stay a repeat: today R:leaf-ptp is returned first, after I6 the duplicate refusal", engine=False))
add(_call("I6/plan-ptp-readout", "I6", "keep", _plan(**_PTP_KW, readout="semiclassical"), _PLAN, "archive", r"re-prices no board of a 'ptp' policy",
          note="readout, design, comparator, synthesis and aqft axes stay refused on PTP (archive_policy.py:485)", engine=False))
add(_call("I6/plan-ptp-synthesis", "I6", "keep", _plan(**_PTP_KW, synthesis=SYNTHESIS_SITES), _PLAN, "archive", r"re-prices no board of a 'ptp' policy",
          note="a synthesis axis on PTP stays refused", engine=False))
add(_call("I6/plan-ptp-plain-first-entry", "I6", "neighbour", _plan(**_PTP_KW), _PLAN, "archive",
          note="the plain PTP row archives today", engine=False))
add(_call("I6/plan-ptp-plain-beside-leaf-row", "I6", "neighbour", _plan(_archive_index(_PTP_LEAFED), **_PTP_KW), _PLAN, "archive",
          note="a plain row beside a leaf-keyed row of the same policy is its own row (the leaf class differs)", engine=False))
