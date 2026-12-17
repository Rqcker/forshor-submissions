# Submission format (strict)

ForShor is a **quantum circuit optimization** challenge. The main board scores one run of a circuit for order finding in the multiplicative group of integers modulo N. For a coprime residue a, its order is the smallest positive r such that aʳ ≡ 1 (mod N). Submit the circuit specification in `Policy.lean`.

Minimize **Q × T** at n = 2048 and δ = 0.01, where Q is peak live logical qubits and T is the single-run T-gate count. The standalone PhaseProduct and PhaseTripleProduct boards score one product circuit each. Section 3 describes the resource model.

## Ancilla-free products

Use `--ancilla-free` with `starter.py price` and `starter.py template` for one banded PhaseProduct or PhaseTripleProduct policy at 2,048 bits and δ = 0.01. This is a Lean choice, not a key in the table JSON. The template imports `ForShor.ShorVerification.Framework.OverflowMode` and includes the following declaration before the namespace closes:

```lean
def submittedOverflow : Shor.OverflowMode := .shave
```

The product borrows bits inside its input registers and restores them. The plain two-register product uses 4,096 logical qubits; the three-register product uses at most 6,144. These are board figures. A stricter Toffoli convention charges one additional qubit, or three additional T gates per in-place Toffoli at the original width. The full order-finding estimate includes workspace outside the product.

Start from `templates/ancilla-free-phase-product.Policy.lean` or `templates/ancilla-free-phase-triple-product.Policy.lean`. Omit `submittedOverflow` for the default. A downloaded table alone does not preserve this choice. The new option does not add `slicedAdd`. Use `./forshor check` in the submission repository for the trusted verifier. `R:shave-pending` means its current revision does not offer the choice. A local estimate is not a verified entry. The fixed windowed comparison has no ranked submission format.

## General format

A submission to the ForShor Challenge is a **full policy**: Toom-Cook tables together with the width thresholds that
choose among them. A bare table, or a set of tables without thresholds, is not a submission. A policy that breaks a
rule below is refused before it is priced. `python starter.py price` applies the site's intake rules (1 to 3). The
Lean checks (4) are described below; the pack does not run Lean, and section 6 says what the pack does not do.

## 1. PP and PTP policies (site policy JSON)

One JSON object (UTF-8, at most 2,000,000 bytes):

```json
{"name": "my policy", "mode": "PhaseProduct",
 "bands": [{"threshold": 300, "k": 3, "point_order": ["0", "1", "inf", "-1", "-2"], "operations": [...]},
           {"threshold": 40,  "k": 2, "point_order": [...], "operations": [...]}]}
```

| Field | Rule |
|---|---|
| `mode` | `PhaseProduct` (PP board) or `PhaseTripleProduct` (PTP board). |
| `bands` | A submission takes 1 to 256 bands, widest first. Thresholds are non-negative integers and strictly decrease. A band serves every width w ≥ its threshold that is below the previous band's threshold. Below the last threshold, the leaf is used. |
| tables per k | Several bands may carry **different tables of the same k**, selected per width band. There is no separate limit: only the 256 bands. Each band carries its own table and is checked on its own, so nothing about the policy's shape has to change for this — C1 to C4 are proved per table and per band, and `sorted` constrains the thresholds only. For example, a policy may use 11 tables over 22 bands, with two different tables at each of k = 3, 5, 7 and 8. |
| `k` | 2 ≤ k ≤ 8 for a submission. A PP table evaluates at 2k − 1 points, a PTP table at 3k − 2. The boards price a policy of any k, but a submission takes 2 ≤ k ≤ 8 for both PP and PTP (section 2). |
| `point_order` | The order in which the program consumes the points: `"z"` (an integer), `"1/m"` or `"-1/m"`, `"inf"`. Distinct and unisolvent. The site's panel files (`policyJson`) spell this key `pointOrder`; `starter.py` accepts either spelling (a band that carries both with different values is refused). |
| `operations` | `["addScaled", dst, src, sign, shift]` (sign +1 or −1, dst ≠ src), `["negate", i]`, `["shiftL", i, n]`, `["shiftR", i, n]` (exact division only), `["phaseProduct", i]`, on registers 0 to k − 1. The program consumes the points in order, restores the registers, and satisfies the exact Toom-Cook identity. |
| widths | **Do not declare widths.** The board derives the exact widths and prices at them. Any `declared_ladder`, `ladder`, `widths`, `child_width` (and similar) is ignored, with a notice. It is never passed to Lean (`starter.py lean-input` drops it). The derived width of a table is the least width at which every value the program ever holds fits, **intermediate values included**, so a `shiftL` / `shiftR` pair that makes a register briefly larger raises it (see "Widths and shift pairs" below). |
| `negation` | Optional: `"oneQubit"` (ForShor's default, `Shor.NegationMethod`) or `"scratch"`. A tables file takes `oneQubit` only: a file that asks for `scratch` is **refused by `starter.py` and by the hosted check**. Ask for the scratch negation with `negation := .scratch` in `Policy.lean`; its meaning is in section 3. |
| `name` | Optional, at most 200 characters. Table JSON is not a circuit-design selection format: a policy or band field requesting readout, QFT, multiplier, primitive-synthesis or full-run-design options is refused whatever its value. The Lean file declares the design (section 2). |

The site also reads `{"policy": {...}}` and `{"policies": [...]}` (at most 8 policies per file).

### Widths and shift pairs

Widths are derived, never declared: a table's child width at a given operand width is the least width at which every register value the table's program ever holds fits. Both exact-width rules count every
state the program visits, not only its final one: the policy check's `tightWidth` (over every reachable row) and ForShor's `exactSignedWidthOfWidths`. Two consequences follow, and both are intended.

* **A shift pair can raise a width.** A `shiftL` followed by the matching `shiftR` leaves the register unchanged, but between the two the register holds a larger value, and the rule counts it. For example, a
  `["shiftL", 2, 3]` and `["shiftR", 2, 3]` inserted into a table can make its child width at one size 480 where it was 479. The program's points, result and T count are unchanged. The shift gates themselves cost no T gates
  and no qubits (the full-run pricing charges them nothing; the PP and PTP board engine charges `n` CNOTs, which are Clifford). The register is allocated at the derived width, so a wider derived width is priced as a
  wider register. This is how a policy can choose a width above the minimum its points allow, for instance to make the next level divide evenly.
* **Widths follow the table, not the band.** The derived width depends only on the table and the operand width, so the same pair can change the child width at every size that table serves (some of them may not move), not only at one band's threshold.
  Read the ladder that `starter.py price` prints for every width the policy uses.

Declaring widths directly (for instance, any width at or above the exact one) is not supported: a declared ladder is ignored with a notice.

## 2. The submission file `Policy.lean` (and the full order-finding board)

A submission is this one Lean file, `Policy.lean`, holding the policy: for PhaseProduct a ForShor `ShorPolicySubmission` (bands with 2 ≤ k ≤ 8), for PhaseTripleProduct a ForShor `PTPPolicy` in `namespace PTPPolicySubmission` (bands with 2 ≤ k ≤ 8; the format is `templates/ptp.Policy.lean`, ForShor's `PTPPolicyTemplate.lean`, and `starter.py template` writes it from a PTP site policy). Either kind may have at most 256 bands. The namespace the file declares says which board it is for. Both are built by ForShor (`lake build PolicySubmission forshor_policy_submission`, or `lake build PTPPolicySubmission forshor_ptp_policy_submission`) after ForShor's lexical gate; the PhaseTripleProduct files are in ForShor `main` from `349849e` (PR #83), not in the pinned `21e129a`, which is otherwise unchanged by them.
The full order-finding board prices the PP policies that are already on the PhaseProduct board (section 1).

**An order-finding submission takes a PhaseProduct-board entry as its input.** A file that declares an order-finding design
(the semiclassical readout, the HRS-PP-hybrid comparator, a full-run design, an approximate-QFT driver or a synthesis
method) is an order-finding submission. It keeps the policy (bands, tables or tree, the `slicedAdd` line and the leaf) of an
entry that is already on the PhaseProduct board, any participant's, and names that entry with one line in the board namespace:

    def phaseProductEntry : String := "<the entry's 40-hex submission id, its pull request's head commit>"

The line is inert: Lean elaborates it and ForShor reads no declaration of that name. The verifier then uses the entry's
mirror evidence for the policy instead of running the mirror again (for a tree, also its qubit, width and full-qubit
proofs, when the module texts and the ForShor commit are the same), and the design is published on the full board only
(`primitiveFrom`: the entry). A design without the line is refused (`R:pp-input-missing`), as is the line without a design
(`R:pp-input-unused`), and an entry that is not on the PhaseProduct board or not this policy (`AGENT_RULES.md`, RULE-027).
A design with catalyticB2 (`.catalyticB2`, or the `.uniform` leaf) names an entry that carries catalyticB2 too, and a design
without it an entry that carries none (`R:pp-input-kind`). Your own entry may be named too: with an entry named, only your design rows of the policy
count toward your one design per readout, so the entry's plain row does not hold your coherent slot. A file with no
order-finding design is a PhaseProduct submission: it enters the PhaseProduct board with its plain order-finding row, as
before.

ForShor's Lean library is `ForShor`. For a manual verifier build, use the submissions repository's operational pin in `evaluation/policy-trees.json`; `./forshor check` selects it automatically. The pack's model pin `21e129aeefc0fd1bbb8fa63402f5799af2490788` identifies the pricing baseline, not the verifier checkout. If you write the file by hand, these rules apply:

* **One file: `TableGeneration/Submission/Policy.lean`, the only file a pull request must change** (the optional `TableGeneration/Submission/summary.tex`, section 6, is the only other file it may carry), at most 1,000,000 bytes. For ForShor's build it is
  copied to `ForShor/ShorVerification/Submission/PolicyTemplate.lean` (ForShor's name for the file); nothing else in the ForShor tree changes.
* Imports: only the three modules the shipped template imports (`ForShor.ShorVerification.Framework.ToomCookTable`,
  `ForShor.ShorVerification.Framework.Policy`, `ForShor.ShorVerification.Submission.Decide`), plus
  `ForShor.ShorVerification.Framework.FullRunDesign` in a file that declares `submittedFullRunDesign`.
* Per band, as in `templates/Policy.lean`: `k` (1 < k ≤ 8), the points in consumption order, the program, and
  the `ShorLoweringSetup` record with C1 to C4 proved (`decide +kernel`). Then
  `def policy : ShorPolicySubmission where bands := [(threshold, setup), ...]`, widest first, with
  `sorted := by decide`. PhaseProduct only.
* Banned in code and in strings (the gate blanks comments before it reads this list; the count of `@[` openers reads comments too): `#eval` and the other `#` commands, `run_cmd`/`run_meta`/`run_elab`,
  `native_decide`, `decide +native`, `sorry`, `admit`, `axiom`, `constant`, `opaque`, `unsafe`, `implemented_by`,
  `extern`, `csimp`, `initialize`, macros, `syntax` and `notation`, `set_option`, `import Lean` and `import Mathlib`,
  and `IO.`/`System.`. On top of this, ForShor's lexical gate (`scripts/check_template_lexical.sh`) applies.
* ForShor's check proves C1 to C4 by `decide +kernel` and extracts the IR at run time in the compiled exe, so k = 5
  to 8 tables and three or more bands pass.
* **The design selectors.** The default design is coherent readout, the exact logical QFT, Ross–Selinger synthesis of every
  rotation and `oneQubit` negation. Leaving the selectors out of the file gives exactly that, and writing a default out in full
  is accepted too. On the PhaseProduct board a submission may instead declare the **semiclassical readout** and, beside it, a
  **per-family QFT design** for the full order-finding run; both are submitted for a score. Every option is listed, with its
  status, under "The design options, and which of them can be submitted" below. Read an option's status before you write a
  selector.
* The document is printed by `lake exe forshor_policy_submission --balanced`: exact register widths
  (`ir.width_rule`) and the balanced IR templates. At the pinned commit the document also prints the policy's `negation` and the per-method
  `negate_charge`. A per-submission rebuild touches only ForShor's `PolicyTemplate` module,
  `PolicyCheck` and `PolicyMain`.
* The printed `policy.json` must carry the organisers' fixed values: `benchmark.bits` 2048, `benchmark.trial_count`
  386, `precision.eta` 2^-150, `precision.m` = 2^150 − 3. `starter.py forshor-doc` says whether it does.

### The design options, and which of them can be submitted

Anything that chooses a **circuit design** — the readout, the QFT, the rotation-synthesis backend, the modular multiplier,
the per-step phase backends — is declared in the Lean source, **never** in the table policy JSON (see "Where an option is
declared", below). Every option the surface has is listed here with its status. **The status is the first thing to read about
an option**, because the three are not degrees of the same thing:

| Status | What it means | Hosted intake | Score |
|---|---|---|---|
| **Submittable** | a design a submission for a score uses | accepts, verifies, publishes | yes, it ranks on the boards |
| **Local only; does not publish** | the verifier attests the choice on your own machine; there is no hosted publication route | refuses, naming the selector | **no score** |
| **Anything else** | no typed selector exists, or the value is not one this section lists | refuses, naming what it found | no score |

#### Submittable for a score

1. **The default design.** Coherent readout, the **exact logical QFT**, **Ross–Selinger** synthesis of every rotation, and
   `oneQubit` negation. Leaving all three selectors out of `Policy.lean` gives exactly this, and it is what every pinned
   example in this pack is priced under.
2. **An explicit default declaration, which is identical to omission.** Hosted intake resolves an explicit default
   declaration exactly as it resolves omission.
   The explicit file and the omitting file build the same document, price the same, get the same policy digest and count as
   the **same submission in either arrival order**. The three declarations are, verbatim:

   ```lean
   def submittedPrimitive : Shor.PrimitiveSynthesis := .rossSelinger
   def submittedDesign : Shor.SubmissionDesign := { readout := .coherent }
   def submittedFullRunDesign : Shor.FullRunDesign := .reference
   ```

   `submittedDesign` may equivalently use the two-line `where` form, with `readout := .coherent` indented on the next line.
   Each `def` starts at column 0 in `Policy.lean`: copy it without the indentation this list gives it here.
   `submittedFullRunDesign` is recognised **on the PhaseProduct board only** (`namespace PolicySubmission`); ForShor's
   `PTPPolicyCheck` refuses it on the PhaseTripleProduct board even at `.reference`. The other two are recognised on both
   boards. Declaring `submittedFullRunDesign` is also the only reason the file may add the import
   `ForShor.ShorVerification.Framework.FullRunDesign`.

   The comparator framework has three more explicit defaults, on the PhaseProduct board only, with its own import
   `ForShor.ShorVerification.Framework.ComparatorChoice` (allowed only beside one of them):

   ```lean
   def submittedComparator : Shor.ComparatorChoice := .scratch
   def submittedHybridApproxCT : Shor.HybridApproxCT := {}
   def submittedScaledCatalyticRoute : Shor.ScaledCatalyticRoute := .inPlaceMultiply
   ```

   The first is the existing scratch comparator of Steps 3 and 4; the second cuts nothing (exact CT); the third is
   route A. Each is identical to omission. The other comparator, `.hrsPPHybrid` ("HRS-PP-hybrid", the streamed
   PhaseProduct/CT comparator without a scratch register), an approximate CT that cuts something (one optional cutoff
   per transform: `t1`, `t5` on `work`, `t2` on `data`, each `.truncated t`, ApproxQFT's `.leadingBit t` or its
   order-truncated `.classic m` (the cut the approximate-QFT driver's `classic m` role builds), and `wide`,
   `carry`, `accum`, `low` on the comparator's a = 1 members), a catalytic a = −M route other than A (`.leafY`,
   `.extendedHalf`, `.partialProductKicks`) and a `comparator` family in `submittedFullRunDesign` are **verified and
   priced by hosted intake** and published on the full board at `1e-2` only (a hybrid has no full-board row at the other
   three deltas, and its allowances must fit the `1e-2` pool); its PhaseProduct rows are published at all four. The
   source gate accepts them only in their shipped
   forms beside `def submittedComparator : Shor.ComparatorChoice := .hrsPPHybrid` (each one public `def` at column 0
   directly in `namespace PolicySubmission`, the value on its line; the cutoffs as one literal, e.g.
   `{ wide := some 85, carry := some 85, accum := some 85, low := some 85 }`), and refuses every other form by name
   (`submittedComparator is not accepted as written: …`). This starter pack's local pricing does not price the hybrid:
   its export gates refuse a compiled `submitted_comparator`, `submitted_hybrid_approx_ct` or
   `submitted_scaled_catalytic_route` key.

   **The recogniser's shape is exact.** A declaration is read as the default only when all of this holds, and it is a lexical
   check — nothing is run:
   * one `def`, starting at **column 0**;
   * **directly** inside the board's namespace (not nested in a further namespace or section, not in another namespace);
   * annotated with ForShor's own type (`Shor.PrimitiveSynthesis`, `Shor.SubmissionDesign`, `Shor.FullRunDesign`; the
     `_root_.Shor.` prefix and the fully qualified value, e.g. `Shor.PrimitiveSynthesis.rossSelinger`, are accepted);
   * the **default value**, and **nothing else on the statement** — no continuation line, no value on the next line;
   * **exactly once** per selector;
   * with no modifier or attribute line immediately before it (`private`, `protected`, `noncomputable`, `@[…]`);
   * written as `def`. An `abbrev`, an indented `def`, or a `def` with no type annotation is not the default declaration.

   Anything outside that shape — any other value, a second copy, a decoy namespace, a bare mention of the name anywhere
   else in the file — is refused with the hosted refusal for that selector. A refusal of a *mis-shaped default* says the
   same thing as a refusal of a *real opt-in*: if you meant the default, delete the declaration or rewrite it exactly as
   above; the value was already the default and you lose nothing.
3. **Several tables of the same arity `k` in one policy — the relaxed PhaseProduct** (section 1, the `tables per k` row).
   Tables of the same `k` may be selected **per width band**, and the only limit is the 256 bands a submission may have.
   **No verifier change is needed**: C1 to C4 are proved per table and per band, and `sorted` constrains the thresholds
   only. For example, a policy may use **11 tables over 22 bands, with two different tables at each of k = 3, 5, 7 and
   8**.
4. **The semiclassical (measured) readout, on the PhaseProduct board.** Declared, verbatim, as

   ```lean
   def submittedDesign : Shor.SubmissionDesign := { readout := .semiclassical }
   ```

   or in the two-line `where` form with `readout := .semiclassical` indented on the next line, in exactly the recogniser's
   shape above (column 0, so without this list's indentation; directly in `namespace PolicySubmission`; once). It
   replaces the inverse QFT on the order-finding run's exponent register by measured phases: one qubit is measured and reused each round, and each round applies one
   classically controlled phase. **What it changes:** the full order-finding rows are priced on the measured circuit, at every
   precision. Its live-qubit peak is about 4,094 qubits lower, because the 4,095-qubit exponent register is not held, and its T
   changes very little. The PhaseProduct board row does not change. The PhaseTripleProduct board does not take the readout:
   hosted intake refuses it there.
5. **A per-family QFT design, beside the semiclassical readout.** See "Choose a QFT design" below.

#### Choose a QFT design

On the PhaseProduct board, a policy that declares the semiclassical readout (item 4) may also declare **one** QFT design for
the full order-finding run, on the reference multiplier:

* **Where.** In `Policy.lean`, as one `def submittedFullRunDesign : Shor.FullRunDesign := …` at **column 0**, directly inside
  `namespace PolicySubmission`, with no attribute or modifier line before it, declared **once** and with the name mentioned
  nowhere else in the file. The value may continue on the following indented lines. Add
  `import ForShor.ShorVerification.Framework.FullRunDesign` to the file's header.
* **The semiclassical readout declaration is required.** A design without
  `def submittedDesign : Shor.SubmissionDesign := { readout := .semiclassical }` is refused.
* **The families.** A design sets any of three QFT families: `data`, `work` and `scratch`, the QFTs the reference multiplier
  applies to its data, work and scratch registers (2,049, 2,347 and 4,398 qubits wide at n = 2048). A family you leave out
  stays exact, with Ross–Selinger synthesis.
* **Each family** is `some ⟨backend, target⟩`, a `Shor.QftChoice`. The target is `.exact`, or
  `.approximate ⟨units, scale, by decide, by decide, by decide⟩` with the error allowance `units × 10^-scale`, which the
  verifier writes as `<units>e-<scale>`. For example `⟨25, 5, …⟩` is `25e-5` (2.5 × 10^-4) and `⟨1, 3, …⟩` is `1e-3`. The
  three `by decide` prove `0 < units`, `units < 10^scale` and `scale ≤ 60`.
  * **The allowance is the family's total** over every call in the run, in operator norm: the data and work QFTs run 8,190
    times each and the scratch QFT 16,380 times, and their errors add up. It is taken out of the run's synthesis budget
    (half of δ) before the rest is shared over the rotations, so the allowances of all families together must leave some
    budget: at δ = 1e-2 they must sum to less than `5e-3`, or the design is refused.
  * **The allowance is charged in full** against the run's error budget, whatever error the family's QFT actually reaches,
    so a looser allowance is not always cheaper: loosening it can raise T. On the template's own policy, loosening `data`
    from `25e-5` to `1e-3` raises T by about 5.2 × 10^9. Compare choices with `starter.py forshor-doc` (see "Price it
    locally").
  * **`.approximate` bands the QFT**, whatever the backend: it drops the controlled rotations below its band, keeping those up
    to distance `k`, with `k` the smallest band whose dropped angles, summed over every call, fit the allowance. A looser
    allowance drops more rotations, but takes more of the budget from every other rotation (see above). `.exact` keeps
    every rotation.
  * backend `.rossSelinger`: the kept rotations are synthesised with Ross–Selinger, as by default. `.exact` leaves the family
    as it is.
  * backend `.catalytic`: each target qubit's kept phases are applied as one controlled addition into a shared catalyst
    register (a phase-gradient register), with no synthesised rotation. On a register of `k + 1` qubits these additions are
    exact, so the whole allowance goes to the band. The register is shared by every catalytic family, and its width `b` is
    the largest `k + 1` among them (37 to 49 qubits for allowances from `1e-3` to `1e-6`). `.exact` keeps every phase, so
    `b` is the family's own width: 2,049, 2,347 or 4,398 qubits.
* **Not the `exponent` family.** The semiclassical readout replaces that QFT by measured phases, so a design that names
  `exponent` is refused, `exact` included.
* **Nothing else.** A design may set only the QFT families above and the catalytic phase-product steps below; any other
  field is refused, and the refusal names it.

**Three examples.** Each is a complete block for the end of `namespace PolicySubmission`, before `end PolicySubmission`, in a
file whose header carries the import above. All three were built with the verifier and checked as written.

The minimal design: `data` approximate at `25e-5`, synthesised as usual.

```lean
def submittedDesign : Shor.SubmissionDesign := { readout := .semiclassical }

def submittedFullRunDesign : Shor.FullRunDesign :=
  { data := some ⟨.rossSelinger, .approximate ⟨25, 5, by decide, by decide, by decide⟩⟩ }
```

The data QFTs lose their smallest rotations, so the run has fewer rotations to synthesise and its **T falls**. **The qubits do
not change**: the row keeps the measured readout's live-qubit peak.

A catalytic design: `data` and `work` approximate at `25e-5`, both applied from the catalyst register.

```lean
def submittedDesign : Shor.SubmissionDesign := { readout := .semiclassical }

def submittedFullRunDesign : Shor.FullRunDesign :=
  { data := some ⟨.catalytic, .approximate ⟨25, 5, by decide, by decide, by decide⟩⟩,
    work := some ⟨.catalytic, .approximate ⟨25, 5, by decide, by decide, by decide⟩⟩ }
```

Both families are banded as in the first example, and each target's kept phases become one addition into the catalyst
register, so these QFTs synthesise no rotation at all. On the template's own policy **T falls further** than with the first
example. **The qubits rise by the catalyst register's width** `b` (39 here: the band, 38, plus one).

A mixed design: `data` approximate at `25e-5` and synthesised, `work` approximate at `1e-3` from the catalyst, `scratch` exact
from the catalyst.

```lean
def submittedDesign : Shor.SubmissionDesign := { readout := .semiclassical }

def submittedFullRunDesign : Shor.FullRunDesign :=
  { data := some ⟨.rossSelinger, .approximate ⟨25, 5, by decide, by decide, by decide⟩⟩,
    work := some ⟨.catalytic, .approximate ⟨1, 3, by decide, by decide, by decide⟩⟩,
    scratch := some ⟨.catalytic, .exact⟩ }
```

`data` is banded and synthesised as in the first example, `work` is banded with a looser allowance and catalysed, and
`scratch` is catalysed with no band. There is still **one** catalyst register, shared by `work` and `scratch`, so the qubits
rise by its width `b` once, but an exact family sets `b` to its own width: here 4,398 qubits, plus the workspace its widest
additions need beyond the run's peak (two temporary qubits for each phase an addition carries, so about twice the QFT's
width). On the template's own policy **T falls the most** of the three examples, but **Q more than doubles**, so the score
Q × T is worse than with the readout alone.

Not every choice lowers the score. A catalytic `.exact` family lowers T but adds a register as wide as the QFT, and
workspace for its widest additions; a looser allowance takes more of the synthesis budget from every other rotation, so past
some point it costs more T, not less; and a very small allowance on `.rossSelinger` can cost more than `.exact`, because the
approximate QFT is a different construction. These are directions; `starter.py forshor-doc` prints the numbers for your own policy (see "Price it
locally").

**How a design is priced.**

* On the **full order-finding board at δ = 1e-2 only**. The other precisions of the full board are priced with the
  semiclassical readout alone, and the PhaseProduct board does not change.
* **One error budget.** The readout and the design change the same run, so the run's rotations are counted once, with the
  readout's measured phases and the design's families together. The synthesis budget (half of δ) first pays the families'
  allowances and, when a family is catalytic, the preparation of the catalyst register (a tenth of the budget, or half of
  what the allowances leave if that is less); the rest is shared over that one rotation total. The panel lists each part.
* **The catalyst.** Any catalytic family adds **one shared catalyst register of `b` qubits**, live for the whole run and
  counted in Q; `b` is the largest band plus one among the catalytic families (the family's width for `.exact`). A
  catalytic family's T is the T of its additions: each target's addition costs two ANDs per kept phase (one to bring the
  phase's control into the addition, one in the adder), 4 T per AND. The register's preparation is charged once.
* **The row** ranks on the design's T and its live-qubit peak: the measured readout's peak, plus `b` when a family is
  catalytic, plus any workspace the widest additions need beyond the readout's peak.
* **The published panel** shows the design beside the readout-only price: each family's backend and target (with its
  allowance), its band `k` (and, for a catalytic family, the width `k + 1` it needs) and its error bound, the budget split,
  and, when a family is catalytic, the catalyst register's width and its preparation T.

**Synthesis methods (fallback, mixed fallback, direct).** Every synthesised rotation of the run has a method. The default
is the boards' Ross–Selinger formula, 3.075·log2(1/ε) + 0.86 T per rotation. A design may choose, beside the QFT families:

```lean
def submittedFullRunDesign : Shor.FullRunDesign :=
  { synthesis := some .mixedFallback, step2 := some .direct }
```

* the methods: `.fallback` (KLMPP fallback synthesis: a projective-rotation word, one measured ancilla and a classically
  controlled fallback word), `.mixedFallback` (KLMPP mixed fallback: a random mixture of fallback protocols), `.direct`
  (a certified Ross–Selinger word per angle) and the explicit default `.rossSelinger`;
* where: `synthesis` sets every rotation of the run (the QFT families, the four phase-product steps, the readout's
  measured phases and a catalyst's preparation); `dataRotations`, `workRotations`, `scratchRotations` (and
  `comparatorRotations` beside the HRS streamed comparator) set one family's rotations; `step1`, `step2`, `step4`, `step5`
  set one step's rotations. A per-site field overrides `synthesis`. A catalytic family synthesises no rotation, so it takes
  no method of its own; `synthesis` then prices the catalyst's preparation.
* **the price** is an expected T: fallback and mixed fallback by the KLMPP mean-T laws the boards' engine carries,
  1.03·log2(1/ε⋄) + 5.75 and 0.53·log2(1/ε⋄) + 4.86 per rotation at ε⋄ = 2ε (ε the run's per-rotation tolerance);
  direct by the measured mean T of certified words at ε⋄, upper 95%, from a pinned table. The row is ranked by that
  expected T and labelled as one; the panel lists each site's method and each method's law or table statistics.
* **the error budget is unchanged**: each rotation is synthesised at diamond distance at most 2ε, the same share of the
  failure budget a Ross–Selinger rotation takes. ε is the pool δ/2 divided over R, the count of every rotation the run
  executes (adjoints and repeats included). The synthesised run's channel is then within the sum of the per-rotation
  distances of the exact run's, so the readout's success probability falls by at most δ/2. The argument uses only that
  each synthesised rotation is a channel on its own wires, so it covers the HRS streamed comparator's core exactly as
  the reference multiplier's: a dirty helper, its flags and any entanglement with them are covered, and no exact helper
  return is assumed.
* **qubits**: fallback and mixed fallback hold one measured ancilla while a rotation is in flight, so Q grows by one. That
  qubit is included in the ranked Q and is not part of the count Lean proves.
* **execution assumptions**: mixed fallback draws its mixture component afresh at every site on every shot, independently
  across sites (a classical random source); each protocol's measurements are used only by its own feed-forward; every
  executed angle is synthesised with a certificate at or below its target.
* beside the HRS streamed comparator every method is offered at the comparator run's own sites: through `synthesis`,
  the families' fields (`dataRotations`, `workRotations` and `comparatorRotations`; the comparator has no scratch family)
  and the steps' fields `step1`, `step2` and `step5`, which there name the comparator's own Step 1 (load), Step 2
  (subtract) and Step 5 (unload) phase products. A method on `step4` names the streamed comparator's own Step 4
  products there. Their rotations are read
  off the comparator's census, priced at that run's own ε by the same laws and table, and its rotation total R counts
  every rotation of the comparator run.
* refused: `exponentRotations` (the semiclassical run has no exponent QFT), a method on a catalytic family, a selective
  kick or a catalytic step beside a method, and any multiplier topology but the reference one.

**Synthesis methods beside the HRS streamed comparator: two more combinations.** Beside `.hrsPPHybrid`, methods are also
accepted in these two forms. Both are priced, published and ranked on the full board at `1e-2` only, on an expected T
(the labels above apply), and the hybrid's allowances (cutoffs, the comparator term, the driver's cuts) must fit that
row's pool.

* *On the coherent readout.* The file leaves `submittedDesign` out, or writes `{ readout := .coherent }`, declares
  `submittedComparator := .hrsPPHybrid` and a `submittedFullRunDesign` that carries synthesis methods:
  `synthesis`, `dataRotations`, `workRotations`, `comparatorRotations`, `exponentRotations`, `step1`, `step2`, `step4`,
  `step5`, each `.fallback`, `.mixedFallback`, `.direct` or `.rossSelinger`; with the `exponent` family set it can also hold
  the `data`, `work` and `comparator` families. A global `synthesis` also sets the comparator's Step 3 and Step 4
  products, its phase-gradient rotations and the exponent register's inverse QFT, which the coherent run keeps. A design of
  QFT families alone with no `exponent` family, a catalytic step or kick, and the `scratch` family and `scratchRotations`
  are refused by name. The measured
  ancilla of fallback and mixed fallback is counted in the ranked Q, not in a proved count. The rotation count R of the
  pool division is the coherent run's (it includes the exponent QFT's rotations), where on the semiclassical readout it is the
  run's feed-forward phases.
* *Beside the approximate-QFT driver.* `def submittedAqftDriver : Shor.AqftDriver := { work := .directCT 85, dataCarry := .classic 60 }`
  (with `import ForShor.ShorVerification.Framework.AqftDriver`; one public `def` at column 0 directly in
  `namespace PolicySubmission`, one literal on its own line setting only `work`, `dataCarry`, `scratch`, each `.exact`,
  `.classic m`, `.directCT t` or `.arithmeticCT t`). Beside the hybrid the driver is the hybrid's own cuts: `work` is
  `t1` and `t5`, `dataCarry` is `t2`, `.directCT t` the leading-bit cut, `.arithmeticCT t` the truncated cut and
  `.classic m` the classic cut. A `scratch` role (`R:aqft-hybrid-scratch`) and a role on a transform the file already
  cuts (`R:aqft-stacked`) are refused. The pool division is one: the cuts' allowance is carved first, then the families,
  the comparator term and the catalyst preparation, and the rest is divided over the run's rotations; each site's
  method is priced at that ε. A catalytic step beside the driver is refused (`R:aqft-catalytic-step`). A method beside
  the driver **without** the hybrid (on the reference multiplier) is refused (`R:aqft-synthesis`).

**What hosted intake refuses.** Each of these is refused by name, with the line and the cause, before anything is priced. A
refused submission is not published and nothing is written to the archive.

* a QFT design in a file that does not declare the semiclassical readout (the methods-only design of the first combination above is the one design the coherent readout takes);
* a design on the PhaseTripleProduct board;
* the `exponent` family;
* any field other than `data`, `work`, `scratch`, the catalytic steps of the next section and the synthesis methods below;
  the refusal names the field;
* a declaration that is not the one form above: a second copy, a nested or other namespace, an attribute or modifier
  line, the name mentioned anywhere else;
* a design together with `.adaptiveB3` (ForShor's build refuses the pair: `submittedFullRunDesign and submittedPrimitive := .adaptiveB3
  are both set, and that pair is not qualified`).

The source refusals start with `submittedFullRunDesign is not accepted as written:`, then the line and the rule that failed.

**Check it locally.** In your `forshor-submissions` checkout, run `./forshor setup` once, put the file at
`TableGeneration/Submission/Policy.lean`, and run `./forshor check`. It runs what hosted verification runs, on your machine:

1. the trusted base's source check on the file, which refuses any of the cases above in seconds, before anything is built;
2. ForShor's build at the operational pin, with the readout (`--balanced --readout submitted`, chosen because the file
   declares the semiclassical readout);
3. a check that the design the build attests is the one your file declares, and that it is a design the pricing takes;
4. the policy check.

`Local verification passed.` means the hosted verification of the same file will pass. Then `./forshor submit`. Neither command
prints a price; `starter.py forshor-doc` does.

**Price it locally.** Build the file by hand in a ForShor checkout `$F` at the operational pin (`harness/LEAN_CHECKS.md`,
section 3) and print the measured document there: `lake exe forshor_policy_submission --balanced --readout submitted >
policy.json`. Then, in the pack, with the `Policy.lean` you built:

```sh
python starter.py forshor-doc $F/policy.json --source Policy.lean [--json price.json]
```

It prices the document with the boards' own rules, so it prints the numbers the published rows and panel will carry:

* **each board's row T and Q at the four deltas** (or at `--delta`, one of 0.01, 3e-4, 1e-4, 1e-6), with the score Q × T and,
  at δ = 0.01, where it would rank among the pack's starting policies (not the live board);
* on the full order-finding board, the **coherent run** (for comparison), the **semiclassical readout alone**, and, at
  δ = 0.01 when the file declares a design, the **readout with the design**, which is the row; each family's width, backend,
  target, and its band `k` (and catalyst width for a catalytic family);
* the **catalyst register** (`b`, its preparation T and any added workspace) when a family is catalytic;
* the **rule fingerprints**: the sha256 of the readout rule, of the readout-with-design rule and of the QFT design rule, as
  the published panel carries them.

The rules are copied into the pack's `export_v2/` byte for byte, and the pack refuses to price under any other engine model.
`--source` checks that the document's design is the one your file declares; without it the document is priced as it stands.
Whatever hosted intake refuses in the document or the file (the `exponent` family, a multiplier topology, a profile, a rotation
backend, a phase-product step route other than catalytic or a selective kick, a design without the readout, a design the file does not declare) is refused by name with the
same message, and nothing is priced. A design with catalytic phase-product steps is priced the same way (next section). `examples/forshor_readout_design.policy.json` is the first example above, printed for the
template, with its `Policy.lean` beside it. `starter.py price` prices a policy's tables under the default design only.

#### Choose a phase-product step design

The same `submittedFullRunDesign` may also make any of the reference multiplier's four **phase-product steps** catalytic:
`step1` and `step5` (controlled by the round's exponent bit, one call per round), `step2`, and `step4` (inside the
comparison, twice per modular multiplication). The readout declaration and every rule of the QFT design above still apply,
and a step may be set with or without any QFT family.

* **What changes.** A step keeps its Toom–Cook recursion. At every product leaf, instead of synthesising the leaf's
  rotations, the leaf computes its signed product once and adds a few shifted copies of it into the shared catalyst
  register, one addition for each nonzero digit of the leaf's angle written to `W + G` bits, then uncomputes the product.
  Steps 1 and 5 first form the product controlled by the round's bit, reusing the ANDs the step already pays for. The
  step's rotations disappear from the run; its additions cost 4 T per AND.
* **The declaration.** `step2 := some (.catalytic ⟨units, scale, by decide, by decide, by decide⟩)`, the error allowance
  written as for a QFT family. `some .rossSelinger` is the default route and means the same as leaving the step out.
* **The allowance is the step's total** over every call of the step in the run, in operator norm, every leaf counted with
  no cancellation. It is taken out of the same synthesis budget as the QFT families' allowances, so all of them together must
  sum to less than `5e-3` at δ = 1e-2, or the design is refused, naming both kinds of allowance.
* **The pricer chooses the precision.** For each step it takes the cheapest register width `W` (32 to 64 qubits) and guard
  `G` whose error bound, over every leaf, fits the allowance. A step whose allowance admits no width, or whose cheapest width
  lies on the edge of that range, is refused by name: loosen or tighten the allowance.
* **Per-shape guards (optional).** `step2 := some (.catalytic ⟨…⟩ (some 24))` declares a leaf-width cutoff
  `max_leaf_bits`. The step is then priced by the per-shape rule: its leaves are grouped by shape (`lx` × `lz` bits), every
  shape of at most `max_leaf_bits` bits is catalytic with its own guard `G_s` (searched in `[max(0, n_s − 2 − W), n_s]`),
  one `W` is shared, and the wider shapes keep their rotations at the step's own site. This suits a tree whose leaves have
  very different widths, where one guard for every leaf would be priced at the widest. Without a cutoff the single-shape
  rule above applies unchanged. A cutoff below every leaf shape, or a `W` or a `G_s` on its range's edge, is refused by name.
* **One register.** Every catalytic QFT family and every catalytic step adds into the same catalyst register, so it is as
  wide as the widest of them (a step of width `W` uses the register's top `W` qubits). A step alone creates the register.
* **Qubits.** While a leaf adds, it holds its product, and on Steps 1 and 5 the controlled copy, beside one addition's
  carries. On the template's own policy that raises the run's live-qubit peak by about 60 to 90 qubits, plus the register.

**An example.** Beside the three QFT families catalytic at `25e-5`, Steps 2 and 4 catalytic:

```lean
def submittedDesign : Shor.SubmissionDesign := { readout := .semiclassical }

def submittedFullRunDesign : Shor.FullRunDesign :=
  { data := some ⟨.catalytic, .approximate ⟨25, 5, by decide, by decide, by decide⟩⟩,
    work := some ⟨.catalytic, .approximate ⟨25, 5, by decide, by decide, by decide⟩⟩,
    scratch := some ⟨.catalytic, .approximate ⟨25, 5, by decide, by decide, by decide⟩⟩,
    step2 := some (.catalytic ⟨75, 5, by decide, by decide, by decide⟩),
    step4 := some (.catalytic ⟨245, 5, by decide, by decide, by decide⟩) }
```

On the template's own policy the three QFT families alone give 1,020,219,052,649 T at 9,249 qubits; adding Steps 2 and 4
as above gives 911,356,757,400 T at 9,312 qubits; all four steps at `1e-3` each give 871,127,669,212 T at 9,334 qubits.
`python suggest_phase_allowance.py policy.json [--steps step2 step4] [--keep-qft]` searches a grid of allowances for your own
document, the steps' and the approximate QFT families' together (they share one budget), and prints the T-minimal lines; it
prices with the same rule, but the price is the one `starter.py forshor-doc` prints for the document you build. Steps 1 and 5 are enumerated round by round, which takes a few minutes on a laptop.

**The published panel** shows, for each catalytic step, its allowance, its `W` and `G`, its ANDs, the rotations it removes,
the T of the signed product against the board's leaf, its error bound and its live qubits, with what a reader needs to
re-derive them: the step's recursion as one exact Toom coefficient list per level (so any leaf's angle follows from your
policy and the board instance), a Merkle root over the leaves' angles (for Steps 1 and 5, one per round, with each round's
totals), and leaves drawn from those roots, opened. The publisher re-derives every leaf of Steps 2 and 4 and of eight drawn
rounds of Steps 1 and 5; the browser checks the openings.

**What hosted intake refuses** beyond the QFT design's list: any step route other than `.catalytic` (or the default); a step
in a file whose multiplier is not the reference one; a step without the semiclassical readout; a catalytic `step4` beside
`.hrsPPHybrid` (the HRS streamed comparator builds its own Step 4 products; `step1`, `step2` and `step5` are priced there), a step beside a rotation-fallback backend, or beside a
`submittedPrimitive`; an allowance too small for any width, or whose cheapest width is on the edge of the range.

#### Choose a selective kick

The same `submittedFullRunDesign` may set a **selective kick** on `step2` or `step4` (the uncontrolled products with a fixed coefficient), beside the
semiclassical readout:

```lean
def submittedDesign : Shor.SubmissionDesign := { readout := .semiclassical }

def submittedFullRunDesign : Shor.FullRunDesign :=
  { step4 := some (.selectiveKick { maxGradientBits := 32 }) }
```

`some .selectiveKick` alone is the same with 32 bits. `maxGradientBits` is a whole number from 4 to 32 (`R:kick-bits`); a kick on `step1` or `step5` is refused
(`R:kick-step`).

* **What changes.** At every product leaf of the step, the harness takes the exact turn of each product bit. If a turn lies within the allowance of that site
  (the error that the board's rotation law gives it) of a dyadic angle with at most `maxGradientBits` bits, the rotation is replaced by one constant add into a shared
  phase gradient of `maxGradientBits` bits, and its deviation is charged to the error ledger. Every other rotation keeps its synthesis. The gradient is prepared from
  the allowance that the replaced rotations give up, so no error is added beyond the pool (`R:kick-ledger` if no budget is left).
* **What it costs.** Each add costs 4 T for each AND of the constant add, and the gradient costs its preparation once. The saving is the T of the replaced rotations at the
  board's rotation law, at δ = 0.01. The gradient register stays for the whole run and the kicking leaf holds the carries of its adds, so Q rises only where a kicking
  phase becomes the live-qubit peak. The published row names the number of kicks, the saving, the preparation, and the extra qubits, per step.
* **Read the number as it is.** The pinned instance has very few turns that are that close to a short dyadic angle: a kick changes T by a very small share, and where
  no turn is that close it changes nothing. Read the score Q × T, not T alone.
* **Priced beside:** the semiclassical readout and the reference multiplier, with no QFT family set, no catalytic step and no synthesis method. It is
  priced at δ = 0.01 only, on the full board, as a variant of the same policy; the plain row of the policy is unchanged and the two coexist.
* **Refused by name:** a kick beside the coherent readout (`R:kick-route`); in a PhaseTripleProduct file (a full-run design is refused there; `R:kick-ptp` for a compiled PhaseTripleProduct document); beside the HRS-PP-hybrid, a full-board primitive,
  a PhaseProduct leaf, an approximate-QFT driver, a QFT family, a catalytic step or a multiplier topology (`R:kick-design`, or `R:leaf-design` where the leaf refuses it); beside a
  synthesis method on any site (`R:kick-method`); beside `slicedAdd` (`R:sliced-kick`); and a record of another format (`R:kick-malformed`).

#### Choose a PhaseProduct leaf

One optional declaration says how **every** PhaseProduct leaf phase of the submission is realised: the leaves of the
PhaseProduct board's product and, on the full order-finding board, every phase-product leaf site of the run (Steps 1, 2, 4
and 5, the native QFT twiddle products, and the HRS streamed comparator's product rows). It is declared once, at the top of
the namespace, like the other selectors, and needs the readout route's build (`--balanced --readout submitted`); the
hosted verifier chooses that build for you when the file declares a leaf.

```lean
import ForShor.ShorVerification.Framework.PhaseLeaf

def submittedPhaseLeaf : Shor.PhaseLeaf := .rotations .fallback
```

| Form | Declaration | What it is |
|---|---|---|
| rotations | `.rotations .fallback`, `.rotations .mixedFallback`, `.rotations .direct` | every leaf rotation synthesised by that method (`.rotations .rossSelinger` is the default and means the same as leaving the declaration out) |
| uniform | `.uniform` | catalyticB2's rule: one prepared phase-gradient catalyst, every site charged the worst-case carry; the same submission as `def submittedPrimitive : Shor.PrimitiveSynthesis := .catalyticB2`, and published the same way |
| cma | `.cma ⟨units, scale, by decide, by decide, by decide⟩`, optionally `(some k)` and then a method | the leaf's phases added into a phase-gradient register (the catalytic step's construction above), with the error ceiling `units·10^-scale`; with `(some k)`, leaves wider than `k` bits keep rotations, by the method that follows (Ross-Selinger when none is named) |
| signed product | `.signedProduct` | the leaf products are built by signed-product arithmetic instead of the board's digital product: the same unitary, the same rotations and error budget; it takes no method and no ceiling |

* **Steps and families override.** A phase-product step set in `submittedFullRunDesign` (a method, a catalytic step, or an
  explicit `.rossSelinger`) keeps its meaning and overrides the leaf on that step; a QFT family's rotation backend
  overrides it on that family's twiddle products. Beside a leaf, the global `synthesis` method covers only the rotations
  that are not leaf phases.
* **How each board prices it.** The PhaseProduct board prices its one product at its own share of the pool,
  `ROTATION_FRACTION·δ`: a rotations leaf at the engine's per-rotation tolerance by the method's law (the engine's KLMPP
  laws for the two fallback methods, the pinned table's upper-95% mean for `direct`); a cma leaf by the worst-case-angle
  rule (the board has no exact angle, so `W` and every shape's `G` are chosen for the worst angle, with `W` in 4 to 64);
  the uniform leaf as catalyticB2. The full board prices the same declaration at its own sites and its own share of the run's
  pool, so the two boards' parameters differ and each panel states its own; a cma leaf's ceiling there is one claim for
  all of its sites together. The cma form prices the HRS-PP-hybrid's rows, whose exact angles are not derived, and the
  PhaseProduct board with a worst-case-angle bound, and `(some k)` restricts catalysis to the leaves of at most `k` bits.
* **The kind of T.** A rotations leaf's T is an expected count on both boards (for `direct`, a measured mean per angle). A
  cma leaf's T is an expected count exactly when it declares `(some k)` and a method for the wider leaves, and fixed
  otherwise; on the full board it is also an expected count when the run prices a synthesis method beside the leaf. The
  uniform leaf's T is fixed. A row priced with an expected T is labelled as one.
* **One precision.** A rotations or cma leaf is priced and published at δ = 1e-2 only, on both boards; its rows are absent
  at the other precisions. A cma ceiling must be smaller than that pool (half of δ: `5e-3`), or the submission is refused
  by name (`R:cma-budget`). The verifier prices the leaf on both boards before it accepts the submission, so a leaf
  either board cannot price is refused there, by the same name, and never at publication.
* **The published panel** carries a `leaf` block on every PhaseProduct panel and every full-run panel: the declaration,
  the realised parameters (the tolerance for rotations; `W` and, per leaf shape, `G` and the row count for cma), the error
  ledger in exact fractions and the ranked T. A leaf version of tables you have already published is a separate row beside
  the plain one.

**The signed-product leaf.** `submittedPhaseLeaf := .signedProduct` builds every leaf product of the run (Steps 1, 2, 4 and 5, the native QFT twiddle products, and the
streamed comparator's product rows) with signed-product arithmetic. It adds no rotation and no phase-gradient register, so the rotations, their tolerance, the error pool
and every synthesis method are the run's own. It is priced at δ = 1e-2 only, on both boards, as a variant of the same policy: the plain row of the policy is unchanged and the two
coexist. On the PhaseProduct board T drops by `24 w - 16` for each `w × w` leaf call, and on the full board by the sum of that over every leaf site. Its leaves hold more qubits than the
board's digital leaf (`2 (lx + lz) + 2 lz + 1` against `4 max(lx, lz)`: `2 w + 1` more on a `w × w` leaf, none where the board's leaf holds more). Q is raised by that charge only where a
phase with a charged leaf becomes the run's peak, so read the score (Q × T) and not T alone. Each published leaf block names the T saving and the extra qubits and splits both by site.
Delete the `slicedAdd` line before declaring it (`R:sliced-leaf`). It is refused in a PhaseTripleProduct file (`R:signed-product-ptp`), beside another leaf or `submittedPrimitive := .catalyticB2`
(`R:leaf-twice`), beside an approximating `submittedAqftDriver` (`R:signed-product-aqft`), with an argument (`R:signed-product-malformed`), and beside a catalytic phase-product step, a
multiplier topology or a `selectiveKick` step in the full-run design (`R:signed-product-design`, or `R:leaf-design` where the design is read first).

**What is refused, by name:** a leaf other than the default together with `submittedPrimitive := .catalyticB2` (`R:leaf-twice`; `.uniform` is that
primitive; the explicit default `.rotations .rossSelinger` is omission and is accepted beside it); a `.uniform` or `.cma` leaf in a PhaseTripleProduct file (`R:leaf-ptp`; that board takes `.rotations m`, and the explicit default `.rotations .rossSelinger` is omission); a method other than Ross-Selinger for the wider leaves without `(some k)`
(`R:leaf-rest`); `(some 0)` (`R:leaf-max-leaf-bits`); a rotations or cma leaf beside a multiplier topology, a qualified
profile or a `selectiveKick` step, or beside the HRS-PP-hybrid with a `step4` field that is not a synthesis method (`R:leaf-design`); a rotations or
cma leaf on the coherent readout beside a full-run design other than the ones offered there (`R:semiclassical`); the
uniform leaf, or `submittedPrimitive := .catalyticB2`, beside an explicit `stepN := some .rossSelinger`
(`R:primitive-default-step`: a method step override is accepted beside it); a uniform or cma leaf beside an approximate-QFT driver, or any leaf
beside a driver on the reference multiplication (`R:leaf-aqft`); any other spelling of the declaration, a second
declaration, or the leaf named anywhere else.

This pack's local pricing does not price a leaf: `starter.py forshor-doc --source` refuses a Policy.lean that declares one,
by name, rather than print the price of the file without it. Check the file with `./forshor check` and read its price on the
boards.

#### The bit-sliced adder

A policy may declare, as the last declaration of its namespace (`namespace PolicySubmission`, `namespace PTPPolicySubmission` or `namespace TreePolicySubmission`), one line:

```lean
def slicedAdd : Bool := true
```

It asks for every shifted add of every table (`addScaled dst src neg sh`) to be priced as one adder of width `w2 - sh`
instead of the unsliced price (the adder at the child width, with the shift as a separate CNOT charge on the single-product boards). It is
**inert** to Lean and to ForShor: Lean elaborates the declaration and ForShor reads no declaration of that name, so it changes no
circuit, no printed document and no proof, and `lake exe forshor_policy_submission` prints no key for it. The submission checks
and hosted intake read it from your `Policy.lean`, in this one form, and bind the file's sha256 to the price; the published panels
say so, and the archive records the adder style as its own axis. **`starter.py template` writes this line into a new PhaseProduct file;
delete it to price shifted adds the unsliced way.** The template writes no line in a PhaseTripleProduct file or a tree file; both take the same line when you add it. A file without the line is priced with the shifted adds at the child width.

The form is exact: one public `def` at column 0 directly inside the namespace of the file, typed `Bool`, valued `true`, on its own
line, nothing continuing it, no attribute or modifier line before it, declared once and mentioned nowhere else. Any other mention of
the name (another value or type, a second declaration, a use in a term, `private`) is refused with `slicedAdd is not accepted as
written` and the line. It composes with the coherent run, the semiclassical readout, a QFT design, the composed readout-and-design
price, the HRS-PP-hybrid comparator, an approximate-QFT driver and `submittedPrimitive := .catalyticB2`. A PhaseTripleProduct policy takes it
with no design option, and a tree takes it with the readout or a QFT design. It is refused by name beside every option it is not priced with:

| Declared with | Refused as |
|---|---|
| the HRS-PP-hybrid comparator, in a tree | `R:sliced-hybrid` |
| an approximate-QFT driver (`submittedAqftDriver`), in a tree | `R:sliced-aqft` |
| a `submittedPrimitive` other than `.catalyticB2` | `R:sliced-primitive` |
| the full-board primitive (`submittedPrimitive := .catalyticB2`), in a tree | `R:sliced-full-primitive` |
| a synthesis method (`fallback`, `mixedFallback`, `direct`) anywhere | `R:sliced-synthesis` |
| a catalytic phase-product step | `R:sliced-phase-step` |
| a `selectiveKick` step | `R:sliced-kick` |
| a PhaseProduct leaf (`submittedPhaseLeaf`) in any form but the explicit default | `R:sliced-leaf` |
| the line twice | `R:sliced-twice` |
| any form other than the one above | `R:sliced-form` |

You may hold both an unsliced row and a sliced row of one policy and readout: the second price is not a repeat of the first. A table policy
JSON cannot carry the option (`slicedAdd` and `sliced_add` are refused as design keys, like every other).
This pack's `starter.py price` prices the unsliced adders; the sliced price is the one hosted intake publishes. Measured on the benchmark
policies, the line lowers T by 0.005 to 0.243 percent of the unsliced T and leaves Q as it was (`AGENT_RULES.md`, RULE-085).

#### Local only; does not publish

Each of these is a **real, typed choice that the verifier attests** when you run it yourself. None of them has a hosted
publication route: **attested and priced locally; not accepted by hosted intake; no score.** Do not submit one, and do not
treat its local number as a board number.

| Option | Declaration | Hosted refusal |
|---|---|---|
| Standalone primitive, catalytic B2 | `def submittedPrimitive : Shor.PrimitiveSynthesis := .catalyticB2` (PP and PTP) | refused by name: the message starts with `submittedPrimitive` and names the line and the cause |
| Standalone primitive, adaptive B3 | `def submittedPrimitive : Shor.PrimitiveSynthesis := .adaptiveB3` (PP and PTP) | the same |

The one exception is `.catalyticB2` on the readout route (built with `--balanced --readout submitted`): in that exact
form it is verified and priced by hosted intake on the full order-finding board, alone, with a fixed worst-case T, and its
PhaseProduct row is repriced with it. The hosted verifier builds a PhaseProduct file that declares it in that form on the
readout route whatever its readout, as it does for a tree. A design beside it (the semiclassical readout, the streamed comparator, a full-run design with a synthesis method or a catalytic phase-product step, an approximate-QFT driver) names a PhaseProduct entry that carries catalyticB2 too (`R:pp-input-kind`). `.adaptiveB3` on that route is refused by name (`R:exclusive`). This pack's local pricing does not price it.

#### Anything else (so you do not waste a submission)

Nothing outside the two lists above can be selected, locally or otherwise.

* **Any other full-run design field.** A design may set only the `data`, `work` and `scratch` QFT families and catalytic
  phase-product steps, as above; any
  other field is refused, and the refusal names it.
* **A precision.** There is no precision to select. The boards rank at δ = 0.01; each published policy also carries panels at
  3e-4, 1e-4 and 1e-6. A QFT design is priced at δ = 0.01 only, and the panels at the other three precisions carry the
  readout alone. `starter.py`'s `--delta` is for looking at those panels, not a choice that is submitted.

### Where an option is declared: Lean source, never table JSON

This is the mistake most likely to stop a run, so it is worth stating twice. **Design options live in `Policy.lean`.**
The table policy JSON of section 1 is not a design-selection format, and the pack's own harness refuses one that tries:
a policy or band object carrying any of

`readout`, `submittedDesign`, `submitted_design`, `submitted_readout`, `qft`, `modmul`, `submittedPrimitive`,
`submitted_primitive`, `submittedFullRunDesign`, `submitted_full_run`, `submittedPhaseLeaf`, `submitted_phase_leaf`,
`slicedAdd`, `sliced_add`, `phase_product`, `synthesis`, `synthesis_backend`

is refused **whatever its value**, with the keys it found named:

```
table policy JSON cannot select circuit design options (<the keys>); use the supported Lean policy interface
```

The same check runs in `starter.py` and at hosted intake, so a JSON design key fails identically in both. Putting
`"readout": "coherent"` in the JSON does **not** express the default — the default is what you get by writing nothing.

### A rejection, a stop and a pass are different outcomes

A rejection and a stop look similar in a log and mean opposite things:

| Outcome | What it is | What you see | What to do |
|---|---|---|---|
| **Rejected** | the submission was examined and does not qualify: Lean reports an error in your file, or a rule that checks your own content fails; the record carries `refused`, a `stage` and a `reason` | **Rejected: proof check failed** or **Rejected: submission not accepted**, with the reason | fix the named rule |
| **Limit** | a memory or time limit was reached; the check never finished | **Stopped: memory limit reached.** or **Stopped: time limit reached.**, "This is not a verdict on your policy." | **retry** (on the pull request a maintainer re-runs it, or you push a new commit). It is never a rejection and never a pass |
| **Tool stop** | a tool or the runner failed (a toolchain or setup fault, a Lean process that died, an internal error) | **Verification could not complete (not a verdict on your policy)** | **retry**; if it repeats, report it |
| **Deterministic stop** | the verifier cannot finish on this submission and running it again gives the same stop (for example Lean reaches its recursion or heartbeat limit) | **Verification stopped (deterministic)** | do **not** retry it unchanged: change the policy if the detail says what, otherwise report it |
| **Pass** | the checks completed and the policy qualifies | | nothing |

A stop says nothing at all about your policy's correctness: do not report one as either a rejection or an acceptance. The words are the same on the pull request, in `./forshor check` and in the run summary.
Text your policy makes Lean print cannot turn a rejection into a stop or a stop into a rejection: a stop is recognised only from the verifier's own first sentence and the check's name.

**A note on the exact wording.** The refusal messages quoted in this section are the ones this pack was built against.
Each says what was refused and why; a refusal of the Lean source also names the line.

## 3. How a submission is priced

**The score is Q × T** (qubits times T count, lower is better), on each board separately, at n = 2048, δ = 0.01. **Q is the live-qubit peak**: the most qubits that
exist at any one moment of the circuit. Each recursive level activates the qubits that grow its chunks to the next width, then holds the larger of one child's peak and
its arithmetic's scratch (1 qubit for an addition or for a negation by the one-ancilla increment), the children sharing one pool. A PhaseProduct adds its two operand
registers, a PhaseTripleProduct its three (and two ancillas for its leaf, as ForShor states them), and the full run its base registers (12,890 at n = 2048). It is a formula
over the policy's widths, not a Lean-proved count for your own policy (ForShor has checked it for the board's own policies; the page says which). `starter.py price` prints Q,
the score, the policy's static-layout Q as a cross-check, and where the score would rank among the pack's starting policies (not the live board, which the page shows).

**Negation.** A table that negates a register builds it as the complement plus Gidney's one-ancilla increment (ForShor's `oneQubit`), with ForShor's explicit gate counts:
Toffoli `12w - 28` (w even) or `10w - 18` (w odd), CNOT `17w - 22` or `17w - 5`, X `5w - 3` or `5w + 1`, one clean qubit. ForShor also has `scratch` (a clean w-register of ones and
a Cuccaro adder, `w + 1` clean qubits, `2w - 3` Toffolis): fewer T and more live qubits (about 4,400 more on the full run). The harness prices
`negation := .scratch` on the PhaseProduct board, the PhaseTripleProduct board and the PhaseProduct board of a tree, in a file with no other option, and a file
that names it enters that board alone. The full run is priced under `oneQubit`.

* **PP and PTP boards:** Q and T of one phase product (or triple product) at n = 2048, δ = 0.01, at the exact widths. The
  policy is priced as written: its thresholds are never re-planned. Two engines count it (tcost and
  forshor_qualtran), and both must agree. ForShor's scanned widths are shown as a cross-check, not as the score.
* **Full order finding:** Q and the single-run T of the whole order-finding circuit at n = 2048, on the IR the ForShor
  prints under `--balanced` (Lean builds the order-finding circuit, then IR, then the dictionary, then Qualtran bloqs), priced exactly: exact
  register widths (ForShor's `exactSignedWidthOfWidths`), the balanced split for unequal operands (Steps 1, 2 and 5
  padded to 2348 × 2348, Step 4's 2348 × 4399 product as two 2348 × 2348 products), m2048, Step 4 `cmpLtNW`, 4095
  modular multiplications, the Qualtran digital-product leaf, Gidney adders, ForShor's negation counts above and Ross–Selinger rotations. The
  trial count in the exported document is a consistency check, not a multiplier in the score. Upstream ForShor's own IR (scanned widths, no split)
  is shown as a labelled cross-check (`forshor_scan_ir`), not as the score. A policy that declares the semiclassical
  readout, and a QFT design beside it, is priced on the measured circuit as section 2 describes; `starter.py forshor-doc`
  prices it from the measured document ("Price it locally"), and `starter.py price` prices the default design only.
* **PTP leaf:** the digital triple product (x·y·z computed exactly with two Qualtran products and sign folds, one
  rotation per bit of the product). The schoolbook grid leaf is a labelled cross-check.
* T counts are Qualtran's. Lean's gate census (Cuccaro adders, grid leaf) is a labelled cross-check. A rotation is
  never priced at 11 T.

## 4. What Lean certifies (and what it does not)

| Board | Checker | When it passes, the site shows | What is proved |
|---|---|---|---|
| PP | policy check, `check_banded_policy.py --widths exact` (in the `forshor-submissions` repository, `main`) | the policy is listed as checked in Lean at exact widths | Every band's table satisfies the table contract; the thresholds decrease; the evaluation equals φ·a·b; the register semantics is correct at the exact widths (`correct_tight`); the exact widths are the least overflow-free widths (`exact_ladder` at 2048); the threshold rule holds on the recursion from 2048 (`chain_contracts_tight`, `thresholds_at_target`), and the policy is correct concretely at n = 2048 (`correct_at_target`, `exact_ladder_at_target`). A policy whose thresholds are set too low is rejected at stage `threshold`. |
| PTP | `check_ptp_policy.py --widths exact` of the same repository, against ForShor's `Shor.PTP` | the same tag | The same, for φ·a·b·c (`correct_exact`). The register model is by analogy with PP. In addition (O2, cert `gate_recursion`): for every checked policy and width, a gate-level recursion following the policy exists and is correct through every depth (`PolicyImpl.specOn`), with its census equal to the policy formulas, using the suite's Toffoli+Rz+Toffoli sandwich leaf; since O5 the same gate-level result holds at the exact widths (`gate_recursion_exact`, `gate_recursion_exact_at_target`). The same threshold rule and at-target certificates as PP. Equal-width operands only. |
| Full run | ForShor at the operational pin in `evaluation/policy-trees.json`, `ShorPolicySubmission` | ForShor policy-verified | C1 to C4 for each band (`decide +kernel`), the sorted thresholds, the exact register widths, and `policy_submission_correct` (circuit-level). |

The PP policy-check level is **not circuit-level**: it proves nothing about the gates of the priced Qualtran circuit or of
ForShor's lowering, and it is weaker than "ForShor policy-verified". ForShor's PhaseTripleProduct gate-level result is about
its own sandwich leaf, not the digital leaf the board prices. No level proves the T
count. The full run's census is ForShor's IR, matched to the compiled circuit at sampled widths, not proved at
n = 2048. For a QFT design, ForShor attests which design the file declares; the approximate or catalysed QFTs are priced,
not proved in Lean.

## 5. Resources

The Lean checks are heavy and the pack contains none of the Lean build trees. Most policies pass
the policy check in seconds to a few minutes. The policy check's interpreted report stage is the slow part (a PhaseProduct policy whose first band has k = 8 takes about 2.4 hours in it, and a PhaseTripleProduct one with a k = 8 first band does not finish it in 12 hours); the hosted check skips that stage (`--fast`, see `harness/LEAN_CHECKS.md`), and the kernel certificate then proves the ladder: such a policy takes about two minutes in the policy check. Keep a first attempt small (k up to 6, few bands). The organisers' own limits for a submission
are in the repository's instructions, not here.

## 6. Sending it

Once installed, the pack prices and prepares policies offline without sign-in; **it does not submit anything**. Run `./forshor check` in the submissions checkout to sign in, fetch the trusted base, and verify locally without opening a pull request. **What you submit is one Lean file, `TableGeneration/Submission/Policy.lean`, holding your policy** (section 2). `starter.py template` writes it for both PhaseProduct (`templates/Policy.lean`) and PhaseTripleProduct (`templates/ptp.Policy.lean`). A pull request may change that file and one optional second file, `TableGeneration/Submission/summary.tex`, and nothing else. The optional summary is LaTeX written for people to read, in its own file (not inside `Policy.lean`): a regular UTF-8 file of at most 100 KiB (102,400 bytes), not empty, with no control characters except tab and line breaks; it cannot be submitted without a policy; the harness never compiles or runs it, and it never affects scoring (template: `examples/summary.tex`; details: `SKILL.md`, "Optional LaTeX Summary"). The submission repository is
`zapatacomputing/forshor-submissions` (public; the challenge page's **Participate** dialog has the commands), and its own instructions win over this file. The boards check the Lean file in Lean and price the policy it
contains with the same engine as `starter.py price`.

**How a submission goes in.** Clone the repository (`gh repo clone zapatacomputing/forshor-submissions`) and work inside the
clone. Its contributor CLI, `./forshor`, needs Python 3.12 or newer, Git and GitHub CLI, and every command signs in with
GitHub (`gh auth login`) first:

1. `./forshor setup`, once: fetches the trusted `main`, installs its pinned Lean, and builds the trusted checker, ForShor at
   the operational pin, the policy-check tree and the engine's Python environment under `.git/forshor` (the first time takes
   a while).
2. Put your file at `TableGeneration/Submission/Policy.lean` (and, optionally, `summary.tex` beside it), then
   `./forshor check`: the checks of the hosted verification, run on your machine with the fetched `main`'s code (section 2,
   "Check it locally"). It ends with `Local verification passed.` and prints no price.
3. `./forshor submit`: checks again if the file changed since the last pass, commits the file (from `main`, on a new
   `submission/…` branch), pushes it to your fork of the repository (creating the fork if you have none), opens a pull request against
   `main` titled "Submit a ForShor policy", and follows it (`./forshor status --watch` does the same later; `--no-wait`
   returns at once).
4. On the pull request, GitHub Actions runs **Policy submission**, job **Verify submission with Lean**: the same checks as
   `./forshor check`, with `main`'s code. A status comment on the pull request follows it, and a refused file is reported
   there with the check that failed; nothing is published. Verification is admitted one at a time per participant, within
   hourly and daily limits.
5. When it passes, **Publish Verified Results** prices the policy (section 3; for the semiclassical readout and a QFT design,
   the measured circuit, with the design on the full order-finding board at δ = 0.01), publishes its rows and panels to the
   board of its challenge, archives the policy, comments on the pull request and closes it without merging. `./forshor submit` then prints
   the row's name and boards. Whatever you send, quote the `starter.py price` output you got for the same policy as JSON (and, for a full-run policy, the `forshor-doc` output), and name the pack's build date
(`MANIFEST.json`). The boards' numbers are the ones that count.

A policy that is accepted appears on the boards under your GitHub handle as `<handle>_sub<N>`, N counting your own submissions from 1; the handle `forshor` is reserved. The boards start with the starting policies, built from the tables in the “Parallel sequences” appendix of Kahanamoku-Meyer and Yao (2024) (named `forshor_sub<N>`), ranked with yours by Q × T, and mark each row "policy check" if the policy has been checked in Lean.

## 7. Tree submissions

A **tree** submission keeps a policy's bands, each with its own table and proofs, and adds a tree that chooses a band
**per call** of the recursion rather than per width. It is one `Policy.lean` that declares
`namespace TreePolicySubmission` and `def policy : ShorTreeSubmission` (ForShor `Framework/Policy.lean`); the template is
`templates/tree.Policy.lean`, and `python harness/tree_to_template.py raw.json` writes one from plain data.

```lean
def tree : ShorLoweringTree :=
  .node 0 5 ![.bands, .node 1 3 ![.bands, .leaf, .bands], .bands, .leaf,
              .node 0 5 ![.bands, .bands, .bands, .bands, .bands]]
```

- `.node b m ![c₀, …]` uses band `b`'s table at this call, whatever the width; `m` is that table's number of checkpoints,
  `2k − 1`, and `cₗ` is the tree for the call at checkpoint `l`. `.bands` hands the call to the thresholds, as a policy
  would; `.leaf` stops with the schoolbook grid. A policy is the tree `.bands`.
- **Siblings are independent.** Each child is a tree of its own: two children of one node may name bands of different
  arity, stop, or defer to the thresholds. In the template above the Toom-3 root (band 0, `k = 3`) has a Karatsuba child
  (band 1, `k = 2`, three children) and a Toom-3 child (five children). Each node is checked only against its own band's
  `2k − 1` (`wellFormed`, closed by `decide +kernel`).
- An explicit node calls each child on the bits its checkpoint actually holds, so siblings are priced at different widths.
- The source rules are those of section 2 plus a stricter shape: the imports are at most `Framework.ToomCookTable`,
  `Framework.Policy` (required) and `Submission.Decide`; one `namespace TreePolicySubmission`, opened right after the
  imports and closed at the end of the file; one `def policy : ShorTreeSubmission`; no `_root_`, `private`, `local`,
  `scoped`, `mutual` or attributes.
- A tree takes every design selector a policy takes (`submittedDesign`, `submittedFullRunDesign`, `submittedPrimitive`,
  `submittedComparator`, `submittedHybridApproxCT`, `submittedScaledCatalyticRoute`, `submittedHybridStep3`,
  `submittedAqftDriver`, `submittedPhaseLeaf`, with synthesis methods through `submittedFullRunDesign` and a catalytic step's optional
  `max_leaf_bits`), declared inside `namespace TreePolicySubmission` in the same forms as section 2 and held to the same
  rules, including the two combinations of the HRS streamed comparator with synthesis methods.
- The boards' rules apply as to a policy: `widthRule := .exact`, the one-qubit negation, at most 256 bands, and every
  table through the boards' point gate. Every table of a tree, on dyadic points or on others such as 3 or 1/3, is
  admitted by ForShor's kernel check of the per-table contract; a tree's palette is never held to the band ladder's
  threshold rule, which has no role for a tree.

What is proved for every tree (ForShor): the lowered circuit is the signed phase product for every width
(`Shor.Tree.lowerSignedPhaseProduct_correct`), the reference order-finding program lowered through the tree meets the
same success bound as a policy's (`Shor.tree_submission_correct`), the lowered products name only their operands' qubits
and their controlled forms peak as the uncontrolled ones (`Shor.PhaseProductLowerer.treeObligations`), and, at the board
width, the live-peak qubit count of the phase product (`TreePolicyQubits.qubits`, generated per submission from
`Shor.Tree.signedPhaseProductQubitsF`). Per submission the check also generates `TreePolicyWidths.lean`, whose
`TreePolicyWidths.widths` proves by `decide +kernel` the widths every call of the tree is handed (the published panel
carries its sha256 as `tree.widthsProof`), `TreePolicyFullQubits.lean`, whose `TreePolicyFullQubits.fullQubits` proves the
full board's Q (the live peak of the balanced order-finding circuit through the tree, the circuit
`TreePolicySubmission.orderFinding_correct_balanced` certifies; `tree.fullQubitsProof`; the panel names that proof, and
labels the full board's Q kernel-checked, only when it prices that plain circuit; with a design option the Q is evaluated
and no proof is named), and
`TreePolicySubmission.board_tables` proves the board's per-table contract on every band (`Shor.Board.tableObligation`),
dyadic or not. The T count is
priced, not proved, on the same engine primitives as a policy's; the full-board panel carries the run's gate counts and
cross-checks as a policy's does. The HRS streamed comparator's and the approximate-QFT driver's theorems (census, error
and peak) are stated over any phase-product lowerer, a tree's as a policy's; for a tree the panel cites them from the
printed document's `lowerer` record. A driver on a tree without the comparator carries no theorem record, as on a policy.

`./forshor check` runs the tree route's checks on such a file (source, kernel, the printed document and its kernel
binding, an independent Python check, the board rules, the policy check of the bands, the price and the qubit proof).
An accepted tree is published and ranked like a policy, on the PhaseProduct board, by Q × T. An order-finding submission takes a tree that is already on that board (`def phaseProductEntry`, section 2), and the verifier then reuses that tree's qubit, width and full-qubit proofs. On the PhaseProduct board its Q is the
kernel-checked live peak (unless the tree declares `.catalyticB2`, whose row ranks the primitive's own Q); on the full
board its Q is kernel-checked only when the tree declares no circuit-design option, and is evaluated otherwise.
