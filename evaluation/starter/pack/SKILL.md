---
name: forshor-challenge-submission
description: "Use for ForShor quantum circuit optimization: minimize Q × T for one order-finding run in the multiplicative group of integers modulo N, or for a standalone PhaseProduct or PhaseTripleProduct. Use the starter pack to compare circuit designs, edit tables and recursion trees, tune QFT allowances, readout and synthesis, check Policy.lean and prepare a submission."
---

# ForShor Challenge: Quantum Circuit Optimization

Optimize the quantum circuit for order finding in the multiplicative group of integers modulo N, $(\mathbb{Z}/N\mathbb{Z})^\times$. For a residue a coprime to N, its order is the least positive r with aʳ ≡ 1 (mod N). The participant supplies a circuit specification, and the harness evaluates its correctness and resource cost.

## Start with the scoring target

1. Use the board the participant selected. For the main challenge, minimize **Q × T for one full order-finding run** at n = 2048 and δ = 0.01. Q is peak live logical qubits and T is the single-run T-gate count. Label expected T where appropriate.
2. Price a baseline. Vary one circuit choice at a time and compare Q, T and Q × T under the same assumptions. Preserve correctness and the error budget. Report the best supported design and the tradeoff, even if no candidate beats the baseline.
3. PhaseProduct is used at many widths in the full circuit. Its standalone score is for one 2,048-bit product. PhaseTripleProduct is a separate three-register circuit. Optimize those standalone scores only when the participant selects the corresponding board.
4. Keep local estimates separate from Lean checks and published scores. Submit only when the participant explicitly asks.

With the site's local installer, work in `~/forshor`. Run `forshor policy order-finding` for the default full circuit, `forshor policy pp` for a single PhaseProduct, or `forshor policy ptp` for a single PhaseTripleProduct. Edit `my_policy.json` and rerun the same command to compare candidates. These commands generate `Policy.lean` from tables. If the participant has already customized the Lean design, preserve it and follow **Design Options** below instead of regenerating it.

### Ancilla-free PhaseProduct and PhaseTripleProduct

For a plain band policy, pass `--ancilla-free` to **both** commands. A table JSON download does not select overflow handling. Omitting the flag keeps the standard behavior described below.

```sh
python starter.py price my_policy.json --ancilla-free
python starter.py template my_policy.json --ancilla-free --out Policy.lean
```

Check that `Policy.lean` imports `ForShor.ShorVerification.Framework.OverflowMode` and declares `def submittedOverflow : Shor.OverflowMode := .shave` inside the correct namespace, without a separate `slicedAdd` declaration. The included `templates/ancilla-free-phase-product.Policy.lean` and `templates/ancilla-free-phase-triple-product.Policy.lean` show the two forms. At 2,048 bits and δ = 0.01, distinguish the plain two-register count of 4,096 from the three-register upper bound of 6,144. The strict convention adds one qubit. The full run still needs other registers.

Report the local price as an estimate. Check current availability before submitting. If the verifier reports `R:shave-pending`, do not present it as accepted or silently change the construction. The diamond in the full-run chart is the fixed, unranked windowed reference (`references/windowed-reference.json`), never conflated with participant Qualtran scores.

### Windowed Order Finding and Composable Design

A windowed order-finding submission is declared in `TableGeneration/Submission/Policy.lean` inside `namespace WindowedSubmission ... end WindowedSubmission`:

- `def submittedWindows : List (Nat × Nat) := [...]` lists ordered `(repetitions, width)` runs covering all `4096` exponent bits with `9 ≤ width ≤ 27` and `152..158` total windows (`TV ≤ 0.005` and exact-order recovery lower bound `≥ 0.0086`, e.g. `25-first 157`: `[(1, 25), (15, 27), (141, 26)]`). Changing run order changes the schedule digest.
- Optional composable design selectors (omit any selector at its default so pure `submittedWindows`-only files stay minimal):
  - `def submittedPPProvider : String := "..."` — `"native-u2-2106x2049"` *(default)*, `"shaved-pp"`, or `"shaved-tree-pp"`. Must cover `U2: 2106 × 2049`; `2048`-only providers are rejected with `R:window-width`.
  - `def submittedPTPProvider : String := "..."` — `"native-u1u5-2049x2048x2106"` *(default)*, `"ptp21"`, or `"p01-roster"`. Must cover `U1: 2048 × 2048 × 2106` and `U5: 2049 × 2048 × 2106` (`+33` catalyst qubits).
  - `def submittedShiftedAdd : Bool := true` — optional shifted-add optimization at width `2106` *(default `false`)*.
  - `def submittedSynthesis : String := "..."` — `"ross_selinger"` *(default, `tKind: exact`)*, `"fallback"` *(`tKind: expected`, `+1` measured ancilla)*, or `"mixed_fallback"` *(`tKind: expected`, `+1` measured ancilla; assumes a fresh independent random draw per rotation)*.
  - `def submittedReadout : String := "..."` — `"semiclassical"` *(default)* or `"coherent"` *(`+4,069` logical qubits)*.
- Verified windowed order-finding submissions share the **same Order Finding leaderboard and Frontier plots** as standard ForShor order-finding runs (never a separate board); live leaderboard publication turns on in the follow-up release. Never conflate the unranked `7,949,344,108` T-gate source-model reference with a participant Qualtran score.
- In a complete `forshor-submissions` checkout with window support, inspect locally with `./forshor windowed-check --composable-price`, `./forshor check`, `./forshor submit --local`, `./forshor report --local --forshor PATH`, or open the JSON (including signed CI `windowed-submission-result.json` artifacts) in the site's window schedule builder (`/#window-schedule`).

Once installed, run `starter.py` commands offline without a login from the unpacked pack
(`starter.py`, `engine/`, `templates/`, `examples/`, `harness/`, `SUBMISSION_FORMAT.md`). In contrast, `./forshor check` and
`./forshor submit` run from the submissions checkout and use GitHub sign-in. `check` fetches the trusted base and checks locally; it does not submit anything.

`AGENT_RULES.md` lists every rule and limit of the harness, with a checklist to run before you submit.

A submission is a **full policy**: Toom-Cook tables plus the width thresholds that choose among them. A bare table,
or tables without thresholds, is not a submission. Read `SUBMISSION_FORMAT.md` before writing anything. Its rules are
strict, and a single violation is a rejection.

## Setup

Create a Python 3.11 or 3.12 virtual environment and install the pack's requirements. The default `python3` on a machine is often newer: find a 3.12 or 3.11 interpreter first (`python3.12 --version`, `ls /opt/homebrew/bin/python3*`, `pyenv versions`, or `uv python install 3.12`) and use it for the venv:

```bash
python3 -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt
```

Never `pip install qualtran`. It is vendored in `engine/vendor`, and the pack's numbers depend on that exact copy.

Check that the engine is the site's engine:

```bash
python starter.py examples --check
```

Every example must print `MATCHES`. If one prints `DIFFERS FROM`, the local engine does not reproduce the site's
numbers: stop and report it rather than pricing anything.

## The Challenge

Every board is ranked by the score **Q × T** (qubits times T count, lower is better) at n = 2048, δ = 0.01. **Q is the live-qubit peak**: the most qubits that exist at any one moment (a formula over the policy's widths).

| Board | You submit | T and Q |
|---|---|---|
| PhaseProduct (PP) | a banded PP policy in `Policy.lean` | T of one phase product at the exact widths the board derives; Q the peak of one product |
| PhaseTripleProduct (PTP) | a banded PTP policy in `Policy.lean` | T of one triple product at exact widths (digital triple-product leaf); Q the peak of one triple product |
| Full order finding | a plain PP submission for the default run, or `Policy.lean` with run settings and a published PP entry ID | single-run T and peak logical qubits for the complete order-finding circuit, including the selected readout |

A policy first enters the PP board (with its plain order-finding row). An order-finding submission takes a policy that is already on that board: a file with an order-finding design (the semiclassical readout, the HRS comparator, a full-run design, an approximate-QFT driver or a synthesis method) keeps that entry's policy exactly, names it as `def phaseProductEntry : String := "<id>"` (the entry's 40-hex submission id, any participant's, your own included), and is published on the full board only. A design with `.catalyticB2` (or the `.uniform` leaf) names an entry that carries `.catalyticB2` too (`R:pp-input-kind`). Without the line the design is refused (`R:pp-input-missing`); the verifier reuses the entry's mirror evidence, so the check is shorter. The two boards often prefer different policies: price both.

For the default full circuit, the pricer uses ForShor's IR:
- exact register widths;
- the balanced split for unequal operands: Steps 1, 2 and 5 are padded to 2348 × 2348, and Step 4's 2348 × 4399 product
  becomes two 2348 × 2348 products;
- m2048, Step 4 `cmpLtNW`, 4095 modular multiplications;
- the Qualtran digital-product leaf, Gidney adders, ForShor's negation counts (the complement plus a one-ancilla increment: Toffoli `12w - 28` for even `w`, `10w - 18` for odd) and Ross–Selinger rotations.

ForShor policies also carry an optional `negation` (`oneQubit`, the default, or `scratch`). This pack prices `oneQubit` only, and `starter.py` refuses a policy that asks for `scratch`. The boards price `negation := .scratch` from a `Policy.lean` on the PhaseProduct board, the PhaseTripleProduct board and a tree's PhaseProduct board, in a file with no other option; the row is on that board alone. Upstream ForShor's own IR (scanned widths, no split) is
shown as a labelled cross-check (`forshor_scan_ir`), never the score.

## Local Loop

Start from a template:

```bash
cp templates/pp_policy.json my_policy.json      # or templates/ptp_policy.json
```

Each band has `threshold`, `k`, `point_order` and `operations` (the site's panel files spell the second key `pointOrder`; `starter.py` accepts either):
- bands are listed widest first, with thresholds strictly decreasing;
- different bands may carry different tables of the same k, selected per width band, with no limit beyond the 256 bands a submission may have;
- below the last threshold the leaf is used.

Do not declare widths. The board derives the exact widths, and ignores any declared ladder with a notice. The derived width counts every value the table's program holds, intermediate ones included, so a `shiftL` / `shiftR` pair that makes a register briefly larger raises it, at every size that table serves; the shifts themselves cost no T gates and no qubits, but the wider register is priced. Read the ladder `starter.py price` prints, and see "Widths and shift pairs" in `SUBMISSION_FORMAT.md`.

Price it (a few seconds for PP/PTP, longer with the full run):

```bash
python starter.py price my_policy.json                         # board T, Q and Q x T + exact ladder; PP also prices the full run
python starter.py price my_policy.json --no-full --json out.json
```

For order finding, start with the **full order finding** row. For a standalone challenge, start with that product's row. Compare the following:
1. the board T at **exact** widths and the exact ladder (for example `2048:6 -> 364:2 -> ... -> 26:leaf`);
2. whether the two engines agree;
3. Q (the live-qubit peak), the score Q × T, and where the score would rank among the pack's starting policies (not the live board; the page shows that);
4. for PP, the full-run single-run T, Q and score Q × T, its main ladder (for example `2348:6 -> 414:3 -> 141:2 -> 72:2 -> 38:leaf`) and where it would rank among the starting policies on the full board;
5. the scanned-width cross-check and the static-layout Q (cross-checks, not the score);
6. any widths notice.

Iterate here: other tables, other thresholds, a different k at each level.

**What makes a policy score better** (a lower Q × T):
- Q is the peak of one recursion path, so a wide first level that grows its operands a lot raises Q; compare Q and T together, not T alone.
- T at n = 2048 is driven by how narrow the children are and by the rotation count, not by the operation count.
  Compare exact ladders. Evaluation points that need fewer guard bits give narrower children at every level below.
- Thresholds matter as much as tables. A wide top table (k = 5 or 6) can pay off at 2048.
- The PP leaf is the digital product, so stopping the recursion earlier trades rotations for Toffolis.

## Searching Many Policies

`starter.py price` prices one file at a time (a file may hold up to 8 policies). This faster loop scores **one standalone product**. For order finding, compare the full-circuit estimates before choosing a candidate. From the pack's root, with its venv:

```python
import sys; sys.path.insert(0, "engine")
import site_engine
from site_engine import frontier as fr
from tcost import score as ts, tables as tt
P = tt.Policy.from_json(policy_dict).with_widths("exact")
T = ts.score_policy(P, 2048, 0.01)["t_count"]        # the board's T
Q = fr.live_peak_qubits(P, 2048)                       # the board's Q
score = Q * T
```

This is exactly what `starter.py price` calls for the board numbers (about 0.01 s a policy), so the two agree. The full-run price is slower (`site_engine.fullalg.price_full`). Tables to start from are in `engine/data` and in the policies of the boards (the page's data, `/results/v2/dashboard.json`, names each row's panel file, whose `policyJson` has the bands, with `pointOrder` for `point_order`; `starter.py` accepts both spellings). Re-price the final policy with `starter.py price` before you report it.

## Thresholds Must Be Safe

The PP policy check and the PhaseTripleProduct harness apply a **threshold rule**, proved in Lean. On the recursion that the policy actually
takes from n = 2048, at exact widths, every band applied at width w must have k ≤ w and must make the width strictly
smaller. A policy whose thresholds are set too low is **rejected at stage `threshold`**. The reason names the band, its
threshold and k, the width and the exact child width.

`price` shows the exact ladder, so you can check this yourself: every arrow must go to a smaller width, and no
`k:` may exceed the width it is applied at.

## Preparing For Lean

The Lean checkers' input for PP or PTP (widths are dropped):

```bash
python starter.py lean-input my_policy.json --out my_policy.lean-input.json
```

The submission file, `TableGeneration/Submission/Policy.lean` (PP; bands take 1 < k ≤ 8; a pull request may change this file and the optional `summary.tex`, nothing else; a PhaseTripleProduct policy is submitted in the same file as a `PTPPolicy` in `namespace PTPPolicySubmission`, format `templates/ptp.Policy.lean`, written by the same command):

```bash
python starter.py template my_pp_policy.json --out Policy.lean --forshor /path/to/ForShor
```

A PhaseProduct file written by `starter.py template` ends with the bit-sliced adder declaration `def slicedAdd : Bool := true` (a new submission's default: every shifted add is priced as one adder of width `w2 - sh`; the line is inert to Lean and ForShor and is read by the submission checks and hosted intake). Delete the line to price shifted adds the unsliced way. It is priced beside the coherent run, the readout, a QFT design, the HRS-PP-hybrid comparator, an approximate-QFT driver and `.catalyticB2`; a PhaseTripleProduct file takes it with no design option and a tree with the readout or a QFT design (the template writes it in a PhaseProduct file only). It is refused by name (`R:sliced-*`) beside a synthesis primitive other than `.catalyticB2`, a synthesis method, a catalytic phase-product step or a PhaseProduct leaf (`R:sliced-leaf`: delete the `slicedAdd` line to declare a leaf); `SUBMISSION_FORMAT.md` section 2, "The bit-sliced adder".

ForShor's Lean library is `ForShor`; `--forshor` checks the library name in your checkout. For a manual verifier build, use the operational pin in the submissions repository's `evaluation/policy-trees.json`; `./forshor check` selects it automatically. The pack's model pin `21e129aeefc0fd1bbb8fa63402f5799af2490788` identifies the pricing baseline, not the verifier checkout.

A ForShor build's printed document, priced on the board's IR. It must say `agrees`:

```bash
python starter.py forshor-doc /path/to/ForShor/policy.json
```

A measured document (the semiclassical readout, with or without a QFT design) is priced the same way, with the file it was
built from; see "Checking a design" below:

```bash
python starter.py forshor-doc /path/to/ForShor/policy.json --source Policy.lean
```

## Lean Checks (Optional)

The build trees are not in the pack; `harness/LEAN_CHECKS.md` says where they come from and gives the exact commands. In short:

- **PP:** the policy check, `check_banded_policy.py --widths exact --target-width 2048` (in the `forshor-submissions` repository, `main`: github.com/zapatacomputing/forshor-submissions; `./forshor check` in a clone of it runs the whole check).
- **PTP:** `check_ptp_policy.py --widths exact --target-width 2048` of the same repository, against ForShor's `Shor.PTP`. Build the PhaseTripleProduct modules by name first.
- **Full run:** VerifiedQC/ForShor at the operational verifier pin. Put your `Policy.lean` at `ForShor/ShorVerification/Submission/PolicyTemplate.lean` (ForShor's name for the file). Then:

  ```bash
  lake exe cache get
  lake build PolicySubmission forshor_policy_submission
  lake exe forshor_policy_submission --balanced > policy.json
  ```

  `--balanced` implies exact widths. Extracting the IR takes 2 to 3 minutes for a k = 5 or 6 policy. A file that declares
  the semiclassical readout (with or without a QFT design) is exported with
  `lake exe forshor_policy_submission --balanced --readout submitted > policy.json`; `starter.py forshor-doc policy.json
  --source Policy.lean` prices that measured document.

Resource rules:
- Run one or two Lean processes at a time, under a memory cap (each tree's `scripts/memcap.py`). The checkers wait for a free slot while two `lean` processes run, for at most `FORSHOR_LEAN_SLOT_WAIT` seconds in total (default 300, at most 3600, `0` turns the wait off, a value that is not a number is 300). No `lean` or `lake` process outlives the checker that started it.
- Some checks are long: a PP policy with a k = 8 first band takes about 2.4 hours in the policy check's report stage. Start small (k up to 6, few bands), give a long run a stage limit, and set `TMPDIR` to a directory you control.
- A record that is `incomplete`, or `rejected` at the stage `memory` or `timeout`, is not a verdict: a missing object file, a process that died or a missing file in a temporary directory is a tool failure. Fix the setup and run again.
- Running a check executes Lean on your machine. For a policy you did not write, use a disposable VM or container.

## Submitting

Read `SUBMISSION_FORMAT.md` section 6 first. **This pack prices a policy and prepares it; it does not submit it.** The submission repository is
`zapatacomputing/forshor-submissions` (public; the challenge page's **Participate** dialog has the commands), and its instructions win over this file.
In a clone of it, `./forshor setup` (once) prepares the pinned Lean and the trusted trees, `./forshor check` runs the hosted checks locally, and `./forshor submit` commits the file on a new branch, pushes it to the participant's GitHub fork (creating it if needed) and opens the PR against `zapatacomputing/forshor-submissions/main`; participants do not need upstream Write access. On the PR, **Verify submission with Lean** repeats the checks; when it passes, **Publish Verified Results** prices and publishes the policy, archives it, and closes the PR without merging. `SUBMISSION_FORMAT.md` section 6, "How a submission goes in", has the steps.

Copy the generated Lean policy to `TableGeneration/Submission/Policy.lean` in the submission checkout. The CLI accepts a
`ShorPolicySubmission` (PhaseProduct) or `PTPPolicy` (PhaseTripleProduct), not the pricing JSON. The design options are
covered in full below, in "Design Options"; the exact declarations, the recogniser's shape and the verbatim refusals are in
`SUBMISSION_FORMAT.md` section 2.

Run `./forshor check` before `./forshor submit`. Pricing and template generation are not proof checks. When checking fails, read the
failed stage and reason, then `artifacts/forshor/verification/table-generation-summary.md` for details. On GitHub, open the
**Verify submission with Lean** check and its run summary or PR comment; `./forshor status` also follows the hosted check.
If a policy or file rule failed (**Rejected: proof check failed** or **Rejected: submission not accepted**), fix that rule and rerun the check. **Stopped: memory limit reached.**, **Stopped: time limit reached.** and
**Verification could not complete (not a verdict on your policy)** are not verdicts: do not change the policy because of one, and run the check again (on the pull request, push a new commit, or a maintainer re-runs it). **Verification stopped (deterministic)** means
running the same policy again gives the same stop: do not retry it unchanged; change the policy if the detail says what to change, otherwise report it. A publication failure after a green verification is a separate issue.

What you can always give the user: the policy file, the `starter.py price` output (and, for a full-run policy, the `forshor-doc` output), the pack's build date (`MANIFEST.json`) and a
short public Markdown note: the objective, the starting point (a starting policy, a leaderboard policy or a template), what you changed, the exact commands, the prices with exact ladders (including
attempts that did not help), limitations, and the model or harness you used. Leave out private reasoning and secrets.

An accepted policy appears on the boards under the submitter's GitHub handle as `<handle>_sub<N>`, N counting their own submissions from 1 (the handle `forshor` is reserved), ranked by Q × T
with the starting rows, the starting policies, built from the tables in the “Parallel sequences” appendix of Kahanamoku-Meyer and Yao (2024) (named `forshor_sub<N>`), and is listed as checked in Lean if it has been. It inherits the repository's
Apache 2.0 licence. **The boards' numbers are the ones that count:** the site prices the policy again with the same engine.

## Design Options

Every circuit-design option is declared in the **Lean source** (`Policy.lean`), never in the table policy JSON.
**Whether an option can be submitted for a score is the most important thing about it.** `SUBMISSION_FORMAT.md` section 2,
"The design options, and which of them can be submitted", is the full matrix: the exact declarations, the recogniser's shape,
the design rules and the refusals. The short form:

| Options | Status |
|---|---|
| the default design (coherent readout, exact logical QFT, Ross–Selinger synthesis, `oneQubit` negation), whether left out or written out in full; several tables of the same `k` selected per width band | **submittable for a score**: hosted intake accepts, publishes and ranks it |
| on the order-finding board: the semiclassical (measured) readout and an optional per-family QFT design, applied to a published PhaseProduct entry | **submittable for a score** |
| beside the readout: catalytic phase-product steps (`step1`, `step2`, `step4`, `step5 := some (.catalytic ⟨…⟩)`) | **submittable for a score**: priced at δ = 1e-2 on the full order-finding board |
| beside the readout: synthesis methods (`synthesis`, `dataRotations`, `workRotations`, `scratchRotations`, and a step's own field, `:= some .fallback`, `.mixedFallback`, `.direct` or `.rossSelinger`; beside the streamed comparator, `comparatorRotations` in place of `scratchRotations` and Steps 1, 2 and 5 only) | **submittable for a score**: ranked on an **expected** T, at δ = 1e-2 |
| the streamed comparator with synthesis methods on the **coherent** readout, or beside the **approximate-QFT driver** (the two combinations under "Synthesis methods beside the streamed comparator") | **submittable for a score**: ranked on an **expected** T, at δ = 1e-2 |
| the HRS streamed comparator (`def submittedComparator : Shor.ComparatorChoice := .hrsPPHybrid`), with its optional cutoffs (`submittedHybridApproxCT`), its scaled-QFT route (`submittedScaledCatalyticRoute`) and the `comparator` QFT family | **submittable for a score** in the shipped forms only: verified and priced by hosted intake; its full order-finding row is published and ranked at δ = 1e-2 only (its PhaseProduct rows at all four deltas) |
| `def submittedPrimitive : Shor.PrimitiveSynthesis := .catalyticB2` built on the readout route (`--balanced --readout submitted`), alone | **submittable for a score** on the full order-finding board, in that one shipped form: verified and priced by hosted intake; its T is a fixed worst case, not an expectation; a design beside it (the semiclassical readout, the streamed comparator, a full-run design with a synthesis method or a catalytic phase-product step, an approximate-QFT driver) names a PhaseProduct entry that carries `.catalyticB2` too (`R:pp-input-kind`) |
| a **tree submission** (`namespace TreePolicySubmission`, `def policy : ShorTreeSubmission`): a table chosen per call of the recursion rather than per width | **submittable for a score** on the PhaseProduct board (an order-finding submission takes a tree that is already on that board); it takes every design option above, exactly as a policy does (the list is under "Tree submissions") |
| the standalone synthesis primitive `.adaptiveB3`, and `.catalyticB2` off the readout route (the PhaseProduct and PhaseTripleProduct boards) | **local only; does not publish**: attested and priced locally; not accepted by hosted intake; no score |
| anything else, including any precision other than δ = 1e-2 | refused, naming what it found |

Each option has a tutorial on the challenge page (`/tutorials`), written for a participant: the semiclassical readout
(`/tutorials/semiclassical-readout.html`), QFT designs (`qft.html`, `catalytic-synthesis.html`), catalytic phase-product
steps (`catalytic-phase-products.html`), synthesis methods (`synthesis-methods.html`), the streamed comparator
(`streamed-comparator.html`) and tree submissions (`tree-policies.html`). Point the user at them when they ask what an
option does; quote numbers only from `starter.py` or the boards.

**The default design in full.** Leaving the selectors out gives the default path: coherent readout, exact QFT, and Ross–Selinger synthesis, with `oneQubit` negation.
Writing a default out in full changes nothing:
hosted intake treats an explicit default declaration as **identical to omission**, so
`def submittedPrimitive : Shor.PrimitiveSynthesis := .rossSelinger`,
`def submittedDesign : Shor.SubmissionDesign := { readout := .coherent }` and, on the PhaseProduct board only,
`def submittedFullRunDesign : Shor.FullRunDesign := .reference` (and, beside
`import ForShor.ShorVerification.Framework.ComparatorChoice`, `def submittedComparator : Shor.ComparatorChoice := .scratch`,
`def submittedHybridApproxCT : Shor.HybridApproxCT := {}` and
`def submittedScaledCatalyticRoute : Shor.ScaledCatalyticRoute := .inPlaceMultiply`)
are accepted, build the same document, price the same and
count as the same submission in either arrival order. The recogniser is exact: one `def` at column 0, directly in the
board's namespace, ForShor's own type, the default value, nothing else on the statement, once. Prefer **omitting** the
selectors — it is shorter and cannot be mis-shaped.

**The semiclassical readout** (PhaseProduct board): `def submittedDesign : Shor.SubmissionDesign := { readout := .semiclassical }`,
in the same exact shape. It replaces the exponent register's inverse QFT by measured phases. The full order-finding rows are
priced on the measured circuit (about 4,094 fewer live qubits, T nearly unchanged); the PhaseProduct row does not change.
Every full-run QFT design below needs it; the streamed comparator's synthesis methods also run on the coherent readout (below).

**The full-run design.** One `def submittedFullRunDesign : Shor.FullRunDesign := { … }` at column 0 directly in
`namespace PolicySubmission`, declared once and mentioned nowhere else, with
`import ForShor.ShorVerification.Framework.FullRunDesign` in the header. It carries three kinds of field, which may be
combined within the limits below. Its error allowances (QFT families and catalytic steps) all come out of one synthesis
budget and must sum to less than half of δ, `5e-3`; an allowance is the site's total over every call in the run, charged
in full, so loosening it can raise T. Compare choices with `starter.py forshor-doc`. A design is priced on the full
order-finding board at δ = 1e-2 only; the row ranks on the design's T and live-qubit peak.

1. **QFT families** `data`, `work`, `scratch`: each `some ⟨backend, target⟩`, backend `.rossSelinger` or `.catalytic`,
   target `.exact` or `.approximate ⟨units, scale, by decide, by decide, by decide⟩` (the allowance `<units>e-<scale>`).
   An approximate family drops the rotations below its band; a `.rossSelinger` family synthesises the kept rotations, and
   a `.catalytic` family applies each target's kept phases as one controlled addition into a shared catalyst register of
   `b` qubits, with no synthesised rotation, which adds `b` to Q (`b` = the largest band plus one; the family's width for
   `.exact`). The `exponent` family is refused under the readout, which replaces that QFT by measured phases.
2. **Catalytic phase-product steps** `step1`, `step2`, `step4`, `step5`: `some (.catalytic ⟨units, scale, by decide, by decide, by decide⟩)`.
   Each product leaf of the step computes its signed product once and adds a few shifted copies of it into the same
   catalyst register, one per nonzero signed digit of the leaf's angle; the step's rotations disappear and its additions
   cost 4 T per AND. The pricer picks the register width `W` (32 to 64) and guard bits for each step from its allowance;
   an allowance that admits no width, or only one on the edge of the range, is refused by name. A leaf holds its product
   while it adds, so Q grows (about 60 to 90 qubits on the template policy, plus the register).
   `python suggest_phase_allowance.py policy.json [--steps step2 step4] [--keep-qft]` searches allowances for a printed
   document. `some .rossSelinger` is the step's default and means the same as leaving it out.
3. **Synthesis methods**: `synthesis := some <method>` sets every rotation of the run (the QFT families, the four steps,
   the readout's measured phases and a catalyst's preparation); `dataRotations`, `workRotations`, `scratchRotations` set
   one family's rotations and `step1`, `step2`, `step4`, `step5` one step's. A per-site field overrides `synthesis`. The
   methods: `.direct` (a certified Ross–Selinger word per angle, priced by the measured mean T at the run's precision,
   upper 95%), `.fallback` (KLMPP fallback: a short projective-rotation word, one measured ancilla, and a classically
   controlled fallback word; mean T 1.03·log2(1/ε⋄) + 5.75 per rotation), `.mixedFallback` (a random mixture of fallback
   protocols; 0.53·log2(1/ε⋄) + 4.86), and the explicit default `.rossSelinger` (3.075·log2(1/ε) + 0.86), with ε⋄ = 2ε.
   The error budget is unchanged. Fallback and mixed fallback hold one measured ancilla, so Q grows by one, and that qubit
   is not part of the count Lean proves. Mixed fallback assumes a fresh, independent random draw at every site on every
   shot; say so whenever you quote it.

Limits: a catalytic family takes no method of its own (`synthesis` then prices the catalyst's preparation); a catalytic
step is priced beside a synthesis method on the semiclassical readout only (not beside a rotations or `.cma` leaf), and beside the streamed comparator on `step1`, `step2` and `step5` only; a step beside `submittedPrimitive := .catalyticB2` names an entry that carries `.catalyticB2` too (`R:pp-input-kind`); any other field
is refused, and the refusal names it.

```lean
def submittedDesign : Shor.SubmissionDesign := { readout := .semiclassical }

def submittedFullRunDesign : Shor.FullRunDesign :=
  { data := some ⟨.catalytic, .approximate ⟨25, 5, by decide, by decide, by decide⟩⟩,
    work := some ⟨.catalytic, .approximate ⟨25, 5, by decide, by decide, by decide⟩⟩,
    scratch := some ⟨.catalytic, .approximate ⟨25, 5, by decide, by decide, by decide⟩⟩,
    step2 := some (.catalytic ⟨75, 5, by decide, by decide, by decide⟩),
    step4 := some (.catalytic ⟨245, 5, by decide, by decide, by decide⟩) }
```

and, as a second design (not in the same file), every rotation by mixed fallback with Step 2 by direct words:

```lean
def submittedFullRunDesign : Shor.FullRunDesign :=
  { synthesis := some .mixedFallback, step2 := some .direct }
```

`SUBMISSION_FORMAT.md` section 2 ("Choose a QFT design", "Choose a phase-product step design" and "Synthesis methods") has
more examples and the template policy's prices for them. A refusal is raised before anything is priced, names the line and
the cause, and nothing is published or archived. The published panel shows each family's backend and band, each catalytic
step's `W`, guard and error bound (with the openings a reader needs to re-derive its leaves), each site's synthesis method
with its law or table statistics, the budget split, and the catalyst register's width and preparation T.

**The HRS streamed comparator** (PhaseProduct board): `def submittedComparator : Shor.ComparatorChoice := .hrsPPHybrid`,
with `import ForShor.ShorVerification.Framework.ComparatorChoice`. It decides Steps 3 and 4's comparisons through one
borrowed qubit instead of a 4,398-qubit scratch register. Optional,
in their shipped forms only: `submittedHybridApproxCT` (one cutoff per transform, as one literal such as
`{ wide := some 85, carry := some 85, accum := some 85, low := some 85 }`), `submittedScaledCatalyticRoute` (`.leafY`,
`.extendedHalf` or `.partialProductKicks` beside `.inPlaceMultiply`, the default) and a `comparator` family in
`submittedFullRunDesign`. Synthesis methods beside it are described in the next paragraph. Its full order-finding row is
priced, published and ranked at δ = 1e-2 only, and all its allowances (cutoffs, the comparator term, design families)
must fit that row's synthesis budget; its PhaseProduct rows are priced at all four deltas. This pack's local
pricing does not price the comparator (its export gates refuse the compiled comparator keys): check it with
`./forshor check`, and read its price on the boards.

**Checking a design.** `./forshor setup` once, then `./forshor check`: it runs the hosted source check, ForShor's build with
the readout, the check that the compiled design is the one the file declares, and the policy check. It prints no price.

**Pricing a design.** Build the file by hand in a ForShor checkout `$F` (`harness/LEAN_CHECKS.md`), print the measured
document there with `--balanced --readout submitted > policy.json`, and run
`python starter.py forshor-doc $F/policy.json --source Policy.lean`. It prices the
document with the boards' own readout, QFT design, phase-product step and synthesis rules, copied into the pack's
`export_v2/` byte for byte, and prints each board's row T and Q at the four deltas, the coherent run, the readout alone and
the readout with the design (the row at δ = 1e-2), each family's band (and catalyst width), each catalytic step's width and
bound, a synthesis design's expected T, the catalyst register when there is one, and the rule fingerprints (sha256) the
published panel carries. Whatever hosted intake refuses is refused by name, with the same message, and nothing is priced.
`starter.py price` prices the tables under the default design only.

**The full-board primitive.** `def submittedPrimitive : Shor.PrimitiveSynthesis := .catalyticB2`, in that exact shape, on a
file built on the readout route, replaces each rotation of a PhaseProduct leaf with a kick into the run's one phase-gradient
register, at a fixed worst-case T, and is priced on the full order-finding board, alone (at
δ = 1e-2 only). The hosted verifier builds a file that declares it on the readout route whatever its readout. A design beside it (the semiclassical readout, the streamed comparator, a full-run design with a synthesis method or a catalytic phase-product step, an approximate-QFT driver) names a PhaseProduct entry that carries `.catalyticB2` too (`R:pp-input-kind`).
This pack's local pricing does not price it: check it with `./forshor check`, and read its price on the boards.

**Synthesis methods beside the streamed comparator.** Two combinations are shipped (`SUBMISSION_FORMAT.md` section 2,
"Synthesis methods", has the full rules). Both rank on an **expected** T, at δ = 1e-2 only, under the
trust wording for a synthesis method below; fallback and mixed fallback add their measured ancilla to the ranked Q.

* *On the coherent readout.* Declare `.hrsPPHybrid` and leave `submittedDesign` out (or write `{ readout := .coherent }`).
  `submittedFullRunDesign` then carries synthesis methods: `synthesis`, `dataRotations`, `workRotations`,
  `comparatorRotations`, `exponentRotations`, and `step1`, `step2`, `step4`, `step5`, each `.fallback`, `.mixedFallback`,
  `.direct` or `.rossSelinger`; with the `exponent` family set it can also hold the `data`, `work` and `comparator`
  families. A global `synthesis` also reaches the comparator's other rotations, including the exponent register's inverse
  QFT that the coherent run keeps. Refused by name: a design of QFT families alone with no `exponent` family, a catalytic
  step, the `scratch` family and `scratchRotations`.
* *Beside the approximate-QFT driver.* `def submittedAqftDriver : Shor.AqftDriver := { work := .directCT 85, dataCarry := .classic 60 }`,
  with `import ForShor.ShorVerification.Framework.AqftDriver`, one literal setting only `work` and `dataCarry` (each
  `.exact`, `.classic m`, `.directCT t` or `.arithmeticCT t`), beside `.hrsPPHybrid`. On the hybrid the driver's roles are
  the hybrid's own cuts (`work` on `t1` and `t5`, `dataCarry` on `t2`), so a driver role on a transform the file already
  cuts through `submittedHybridApproxCT`, and a `scratch` role, are refused. The cuts' allowance comes out of the 1e-2
  pool first and the methods share the rest, as for a hand-written cut. A catalytic step beside the driver is refused as
  before, and so is a method beside the driver **without** the streamed comparator (on the reference multiplier).

**Local only is not a way to score.** `.adaptiveB3`, and `.catalyticB2` off the readout route, are real typed choices the
verifier attests when you run them yourself, and they have no hosted publication route. Never offer one to a user as a
submission, and never present its local number as a board number.

**Tree submissions.** A tree keeps a policy's bands, each with its own table and C1–C4 proofs, and adds a tree that
names a band at each call: `.node b (2k − 1) ![child₀, …]` runs band `b`'s table at this call whatever its width, with
one child per checkpoint (each `phaseProduct` operation of the table); `.bands` hands the call to the thresholds; `.leaf`
stops with the schoolbook grid. A policy is the tree `.bands`. **Siblings are independent**: two children of one node may
name bands of different arity, and each node is checked only against its own band's `2k − 1`. Start from `templates/tree.Policy.lean` (its tree: a Toom-3 root whose five
calls go to the thresholds, a Karatsuba node, the thresholds, the schoolbook grid and a second Toom-3 node), or write
one from plain data with `python harness/tree_to_template.py raw.json > Policy.lean` (`--example mixed` prints that
template's tree). The file declares `namespace TreePolicySubmission` and `def policy : ShorTreeSubmission`
(`wellFormed := by decide +kernel`), imports at most `Framework.ToomCookTable`, `Framework.Policy` and `Submission.Decide`
(plus the framework module of a design option it declares), and follows the boards' rules: exact widths, the one-qubit
negation, at most 256 bands. **Points**: a table of either board may use any distinct rational points, 3 or 1/3 for example,
not only 0, ∞ and ± powers of two and their reciprocals. A policy whose points are all of that dyadic form takes the boards'
standard path; any other is admitted by ForShor's kernel check of the table contract (C1–C4 at exact widths, with no
clause on what a point is) in the submission's own build, and its record says which rule admitted it (`pointRule`).

A tree is one implementation of the PhaseProduct interface, so **it takes every design option a policy takes, exactly as
a policy does**: the options are declared in the tree file as in a policy file, hold to the same rules, and price the
same way. The options a tree takes:

* the readout (`submittedDesign`, semiclassical or coherent) and the per-family QFT design (`submittedFullRunDesign`);
* the HRS streamed comparator (`submittedComparator`) with its cutoffs, its scaled-QFT route and the `comparator` family,
  and the approximate-QFT driver (`submittedAqftDriver`);
* catalytic phase-product steps (`step1`, `step2`, `step4`, `step5`), each with the optional per-shape cutoff
  `max_leaf_bits` (`SUBMISSION_FORMAT.md`, "Per-shape guards"), which suits a tree whose leaves have very different widths;
* synthesis methods (`.fallback`, `.mixedFallback`, `.direct`, `.rossSelinger`), including the two combinations with
  the streamed comparator above;
* the full-board primitive `submittedPrimitive := .catalyticB2`.

`./forshor check` runs the tree's checks (source, kernel, the printed document and its kernel binding, an independent
Python check, the board rules, the price and the qubit proofs). `starter.py price` prices band policies only; the tree's
price is the one `./forshor check` and the boards print.

**Design options are never JSON.** A policy or band object carrying `readout`, `submittedDesign`, `submittedPrimitive`,
`submittedFullRunDesign`, `qft`, `modmul`, `phase_product`, `synthesis` or `synthesis_backend` (or their snake_case forms)
is refused whatever its value, by `starter.py` and by hosted intake alike:
`table policy JSON cannot select circuit design options (<keys>); use the supported Lean policy interface`.
Putting `"readout": "coherent"` in the JSON does not express the default — the default is what you get by writing nothing.

**A stop is not a verdict.** A timeout, a memory stop or a tool failure is *incomplete*, never a refusal and never a pass: its text says
"This is not a verdict on your policy." Retry it; do not change the policy because of one, and do not report it as a
rejection or an acceptance. A **deterministic** stop (**Verification stopped (deterministic)**) is also not a verdict, but running the same policy again gives
the same stop, so do not retry it unchanged. A rejection starts with **Rejected:** and carries the reason.

The refusal messages quoted here and in `SUBMISSION_FORMAT.md` are the ones this pack was built against. Each says
what was refused and why; a refusal of the Lean source also names the line.

## Optional LaTeX Summary

Participants may add a summary that explains their policy: the idea, why it is cheap, the derivation, what they tried and what did not work. **The summary is optional.** It never affects
verification, pricing or rank, and a policy without it is complete. Offer it to the user; do not write one unless the user wants it, and never put private reasoning or secrets in it.

**Where it goes.** In its own file, next to the policy: `TableGeneration/Submission/summary.tex` (exactly that path, lower case). It is **not** a comment inside `Policy.lean`: do not put LaTeX in the Lean file.
A pull request may change `Policy.lean` and this one file, and nothing else: a pull request that adds any other file (a `notes.tex`, a `README`, a figure, a `.bib`) is refused, and a pull request that changes
only `summary.tex` is refused too ("a submission needs a policy"). `./forshor check` validates the summary with the same rules as the hosted check, and `./forshor submit` includes it in the pull request when the file exists.
The hosted pipeline archives it unchanged beside the accepted policy; the challenge page does not render it.

**What it is.** Text for people to read, written in LaTeX. **Nothing compiles, renders or runs it**: not the harness, not the hosted check, not the archive. TeX can run shell commands and read files
(`\write18`, `\input{/etc/passwd}`), so the file is only ever stored and shown as text. Write it so a reader can follow it as plain text, and so it compiles on the reader's own machine if they choose to.
Either form is fine: a plain LaTeX body (sections, formulas, lists), or a small self-contained document (`\documentclass` … `\end{document}`) that needs no other file. Nothing else is in the pull request, so
`\input`, `\include`, `\includegraphics` and `\bibliography` of your own files will not find anything: put figures in words or tables, and type the references in the text.

**Rules, checked by the verifier** (not by compiling it; a file that breaks one is rejected with a message naming the rule, which is about the file, not a verdict on your policy):

1. a regular file: not a symbolic link, not a directory;
2. not empty;
3. at most 100 KiB (102,400 bytes), which is about twenty-five dense pages;
4. valid UTF-8 (save the file as UTF-8; accents and symbols such as `é` or `∑` are fine);
5. no control characters except tab, line feed and carriage return (so no NUL byte and no escape sequences).

Backslashes, `$`, `%`, braces, `\begin{align}` and Unicode are fine. The Lean checks never read the file, so none of the Lean comment limits applies to it.

A short example (`examples/summary.tex` is a template to start from):

```latex
\section*{Idea}
We split the $n$-bit operand into $k=3$ limbs and evaluate the product polynomial at $0, 1, -1, -2, \infty$.
\begin{align}
  c(t) &= a(t)\,b(t) = \sum_{i=0}^{4} c_i t^i, \\
  T(n) &\le 5\,T(\lceil n/3 \rceil) + O(n).
\end{align}
\emph{Why it is cheap:} the two bands reuse one addition chain.
The starting point is the planner's optimum over the tables in the Parallel sequences appendix of Kahanamoku-Meyer and Yao (2024); the prices below are the `starter.py price` output.
```

What to write: the objective, the construction, why it should be cheap (reasoning, not a proof unless you have one), the prices you got from `starter.py price` (copy the numbers, with the exact ladder), what is not proved, and credit for
anything you reused (see Reuse And Provenance). Do not claim a number the pack did not print.

## Staying Current

The challenge page's **Leaderboard** section lists the current best policy on each board; its data is public JSON (`/results/v2/dashboard.json` on the site, where each
board names its rows file). Check it before you start and periodically while you work, so you do not improve from a stale baseline. `examples/board_snapshot.json` is the boards as they were when
the pack was built. The pack's
`examples/` hold the starting policies (PhaseProduct and PhaseTripleProduct) and their expected prices. They are
starting points, not the frontier.

If a better policy has been accepted, start from it: re-price it with `starter.py price`, then iterate from there.

## Reporting To The User

Give the user:
- the policy file;
- the board T, Q and score Q × T, and the exact ladder;
- the engine agreement;
- for order finding, the single-run T, peak Q, Q × T and main ladder, compared with the baseline;
- the scanned-width cross-check;
- any widths notice;
- for a policy with the semiclassical readout or a full-run design, the design as declared and the `forshor-doc` output for its
  measured document (row T and Q per board and delta, the readout-only and readout-with-design prices, the catalyst
  register, each catalytic step's width and bound, the rule fingerprints); for synthesis methods, say that the T is an
  expected T, and for mixed fallback state its fresh-draw assumption;
- for a tree, the tree as declared (its shape: nodes, and `k` by depth) and the `./forshor check` price and qubit proofs;
- for the streamed comparator, the shipped forms declared and the `./forshor check` result (the pack does not price it).

Use the trust wording below exactly.

## Trust Wording (Use Exactly These Words)

**Any T count:** "T counted in Python (Qualtran), not proved in Lean."

**Any Q:** "Q is the live-qubit peak, a formula over the policy's widths, not proved in Lean for this policy." (ForShor has checked it in Lean for the boards' own policies; never say that of yours.) The exceptions are a tree's PhaseProduct-board Q when the tree declares neither catalyticB2 nor the `.uniform` leaf (the same primitive), and its full-board Q when the tree has no circuit-design option and no PhaseProduct leaf other than the default (below); `./forshor check` proves those for that tree. The extra ancilla of fallback or mixed fallback is never part of a proved count.

**PP or PTP that passed the policy check or the PhaseTripleProduct harness:** "Policy Lean-verified at exact widths" for PP, and "Policy Lean-verified at exact widths (PhaseTripleProduct harness, ForShor's Shor.PTP)" for PTP.
At exact widths, Lean's kernel proved:
- the register semantics is correct;
- the exact widths are the least overflow-free widths, and the policy's exact ladder at 2048 is proved;
- every table satisfies the table contract;
- the thresholds decrease, and they pass the threshold rule;
- the policy is correct concretely at n = 2048 (`correct_at_target`, `exact_ladder_at_target`).

For PP this is not circuit-level, and it is weaker than "ForShor policy-verified". ForShor's PhaseTripleProduct statements also give a
gate-level circuit following the policy, correct through the whole recursion at the scan and **exact** widths. That circuit uses ForShor's Toffoli + Rz + Toffoli sandwich
leaf, not the digital leaf the board prices. PTP covers equal-width operands only.

**A PhaseTripleProduct policy with a leaf, `.catalyticB2`, or a sliced adder:** "Policy Lean-verified at exact widths (PhaseTripleProduct harness, ForShor's Shor.PTP)" for the policy. Then say that the row's Q is the PhaseTripleProduct board's Q plus any extra qubits the option adds (none for the sliced adder), a priced count, and that the option's T is counted in Python (Qualtran), not proved in Lean.

**Full run that passed ForShor's check:** "ForShor policy-verified". This is circuit-level `policy_submission_correct`.
The census, taken from ForShor's IR, is matched to the compiled circuit at sampled widths, not proved at n = 2048.

**A QFT design:** "ForShor attests the declared design; its approximate or catalysed QFTs are priced, not proved in Lean."

**Catalytic phase-product steps:** "ForShor attests the declared design; the catalytic steps' T, widths and error bounds are priced, not proved in Lean."

**A synthesis method:** "An expected T, priced, not proved in Lean." For mixed fallback add: "It assumes a fresh, independent random draw at every rotation on every shot."

**A tree that passed `./forshor check`:** "Tree Lean-verified: the lowered circuit is the signed phase product at every width. Its PhaseProduct-board live-qubit peak at n = 2048 is proved, and so is the live-qubit peak of the plain balanced order-finding circuit through the tree." The first is the PhaseProduct board's `TreePolicyQubits` (it is the ranked Q, and labelled proved, unless the tree declares catalyticB2 or the `.uniform` leaf, or a leaf that changes the qubit count, whose row ranks the leaf's or primitive's own Q); the second is the kernel-proved `TreeReferenceBalancedPeakIs` statement, checked by the `TreePolicyFullQubits` module generated for your submission. The full board's Q is labelled proved only when the tree prices that plain circuit: a tree that also declares a readout, a QFT design, catalytic steps, the streamed comparator, the approximate-QFT driver, catalyticB2, a PhaseProduct leaf other than the default or a synthesis method prices another circuit, and its full-board Q is published as evaluated, never as proved. Say so for such a tree. For a tree with the streamed comparator or the driver beside it, the census, error and peak theorems are stated over the tree's own lowerer and the published panel names them; a driver on a tree without the streamed comparator carries no theorem record, as on a policy. The T count is priced, not proved, and the measured ancilla of fallback or mixed fallback is never part of a proved count. A tree with a sliced adder takes the next paragraph in place of these words.

**A tree policy with a sliced adder:** say that the tree's Q is a priced count (the PhaseProduct board's priced Q), not proved in Lean, and not a kernel-checked number; the tree's T is counted in Python (Qualtran).

**No level proves the T count.**

## Updating The Pack

The pack is versioned by its build date (`README.md`) and `MANIFEST.json`, which lists every file with its sha256
and source. To update, download the current pack from the challenge's GitHub repository, unpack it over a fresh
directory (not over edited files), recreate the virtual environment, and run `python starter.py examples --check`
again. Re-price your working policies afterwards: a new pack can change the engine, and old local numbers then no
longer match the site.

## Agent Skill Install

This file is the skill. Install it by copying it into your agent's skills directory under its own folder. For
example, for Claude Code:

```bash
mkdir -p ~/.claude/skills/forshor-challenge-submission
cp SKILL.md ~/.claude/skills/forshor-challenge-submission/SKILL.md
```

If your agent runs in a sandbox that cannot write to `~/.claude/skills`, put the folder wherever your agent loads skills from. Restart the agent after installing or updating the skill. Updating the pack does not update an installed copy: copy
it again.

## Uninstall

Delete the unpacked pack directory, its `.venv`, and the installed skill folder (for example
`~/.claude/skills/forshor-challenge-submission`). The pack writes nothing outside its own directory, except files
you name with `--out` or `--json`.

## Common Errors

| Message or symptom | Cause | Fix |
|---|---|---|
| `DIFFERS FROM examples/expected/...` | the engine is not the site's: a reinstalled or upgraded Qualtran, a modified `engine/`, the wrong Python | fresh pack, fresh venv, `pip install -r requirements.txt` only |
| `Not valid JSON` / `Malformed policy` / `Not an accepted policy` | the file is not the site's policy JSON | compare with `templates/*.json` and `SUBMISSION_FORMAT.md` §1 |
| `a table fails the Toom-Cook check` | the program does not consume its points in order, does not restore the registers, or breaks the exact identity | fix the table, not the threshold |
| widths notice | the file declares a ladder or widths | remove them: the board derives exact widths and ignores declared ones |
| rejected at stage `threshold` | a band is applied where it does not shrink the width, or at a width below k | raise that band's threshold (the reason names it), and re-check the exact ladder |
| `starter.py template` refuses | a format limit or unsupported option | the template tool writes PP and PTP policies with 1 < k ≤ 8; read the named refusal rather than changing a valid PTP policy to PP |
| `forshor-doc` prints `DIFFERS` | the printed document does not match the converted policy, or is a scan document | rebuild with `--balanced`. A document without `width_rule` is priced on the upstream cross-check, not the board's IR. |
| `error: the policy asks for negation 'scratch'` | this pack prices `oneQubit` only | remove the `negation` key (or set `"oneQubit"`) to price the policy here; the hosted check prices `negation := .scratch` from a `Policy.lean` |
| `submittedDesign is not accepted as written` | the file declares `submittedDesign` with a value other than `.coherent` or `.semiclassical`, writes either in a shape the recogniser does not take, or mentions the name elsewhere | write exactly `def submittedDesign : Shor.SubmissionDesign := { readout := .semiclassical }` (or the `.coherent` default, or leave it out), once, at column 0 directly in `namespace PolicySubmission` (`SUBMISSION_FORMAT.md` section 2) |
| `readout qualification only supports PhaseProduct` | the semiclassical readout declared on the PhaseTripleProduct board | the readout is for the PhaseProduct board only; remove the declaration from a PhaseTripleProduct file |
| a refusal that starts with `submittedPrimitive` | the file asks for `.adaptiveB3`, or for `.catalyticB2` off the readout route (local only), or mis-shapes the `.rossSelinger` default, or mentions the name elsewhere | leave the selector out, or write exactly the default declaration. The standalone primitives have no hosted publication route |
| `submittedFullRunDesign is not accepted as written: line N, …` | the QFT design breaks a rule, and the rest of the message names it: the file does not declare the semiclassical readout; the design names the `exponent` family or a field other than `data`, `work` and `scratch`; the declaration is not the one admitted form (column 0 directly in `namespace PolicySubmission`, no attribute or modifier line, once, the name mentioned nowhere else); or it is on the PhaseTripleProduct board; or `.reference` is mis-shaped | fix what the message names (`SUBMISSION_FORMAT.md` section 2, "Choose a QFT design"). If you meant the default, delete the declaration |
| `submittedComparator is not accepted as written: line N, …` | the file writes `.hrsPPHybrid`, a cutting `submittedHybridApproxCT` or a route other than `.inPlaceMultiply` off its shipped form (or without the hybrid, or on PhaseTripleProduct), mis-shapes one of the three defaults, or mentions a name elsewhere | write the shipped form the message names, once, at column 0 directly in `namespace PolicySubmission`, or leave them out |
| a refusal that names a phase-product step (`step1`, `step2`, `step4`, `step5`) | the step's allowance admits no register width, or its cheapest width is on the edge of the 32–64 range; or a catalytic `step4` sits beside the streamed comparator; or the step sits beside a synthesis method on the coherent readout or beside a rotations or `.cma` leaf; or the step sits beside `submittedPrimitive`; or its route is not `.catalytic` | loosen or tighten the allowance (`suggest_phase_allowance.py` searches them), or remove the conflicting option; the allowances of the steps and the QFT families together must stay below `5e-3` |
| a refusal that names a synthesis method or `exponentRotations` | a method on a catalytic QFT family, `exponentRotations` (the semiclassical run has no exponent QFT), a method beside a catalytic step, a method beside the approximate-QFT driver without the streamed comparator, or, beside the streamed comparator, a method on the `scratch` family, or on the coherent readout a QFT family design with no `exponent` family | put the method on `synthesis` or a family that synthesises rotations; a catalytic family's preparation follows `synthesis`; beside the streamed comparator, use Steps 1, 2, 4 and 5 and `comparatorRotations` |
| a tree refused at the kernel stage on `wellFormed` | a node names a band that does not exist, or gives it a number of children other than that band's `2k − 1` | give each node exactly its own band's `2k − 1` children (siblings may differ in `k`) |
| `the compiled full-run design does not match the submitted Lean file: …` | the document the build printed names a different design from the one the file declares (for example, a document from another file) | build and check the file you submit, with `./forshor check` |
| `Policy.lean imports must be the approved template modules, in the file's header: …` | an import outside the template's three, or `ForShor.ShorVerification.Framework.FullRunDesign` in a file that declares no design (or only the `.reference` default) | keep the template's imports; add the `FullRunDesign` import only with a `submittedFullRunDesign` declaration |
| `full-run synthesis requires saved semiclassical readout and --balanced --readout submitted` | a manual ForShor build of a file with a QFT design, exported without the readout, or a file that declares the design without the semiclassical readout | declare the readout, and export with `lake exe forshor_policy_submission --balanced --readout submitted` (`./forshor check` does this for you) |
| `submittedFullRunDesign and submittedPrimitive := .adaptiveB3 are both set` | a full-run design together with `.adaptiveB3` | remove `submittedPrimitive`, or use `.catalyticB2` |
| a Lean run is killed for memory or time (`memory` or `timeout` stage, or Lean's recursion, memory or heartbeat message) | over the memory cap, or the stage limit you set | run one or two checks at a time; some are hours long (see Lean Checks). If it persists, report the policy and the record rather than raising the cap. |
| `incomplete`: a missing object file, or a missing file under a temporary directory | a tool failure (an unbuilt PhaseTripleProduct module, a cleaned temporary directory) | fix the setup and run again; it is not a verdict on the policy |

## Never

- Never submit bare tables, and never declare widths.
- Never price a rotation at 11 T. Never replace the pack's engine or its Qualtran.
- Never say a policy is "verified" because `price` ran. `price` runs Python only. Lean decides correctness, and no
  level proves the T count.
- Never use `sorry`, `admit`, `axiom`, `native_decide`, `#eval`, `set_option`, macros, `unsafe`, `extern`, `csimp` or
  `implemented_by` in a `Policy.lean`. Never edit any other ForShor file.
- Never present a local number for a policy that asks for `negation: scratch`: this pack prices `oneQubit` only. Never say Q is Lean-proved for a policy of yours
  (a tree's PhaseProduct-board Q when it does not declare catalyticB2, and its full-board Q when it declares no circuit-design option, proved by `./forshor check` for that tree, are the exception).
- Never restrict, search or describe a tree as if siblings shared an arity.
- Never set a selector to a value `SUBMISSION_FORMAT.md` section 2 does not list as submittable, and never offer `.adaptiveB3`,
  or `.catalyticB2` off the readout route, as a way to score: it is local only, attested and priced locally, not accepted by
  hosted intake, no score. Say that plainly rather than hedging.
- Never put a design key in the table policy JSON. Design options are declared in `Policy.lean` only.
- Never quote a synthesis method's T as a worst case or as a deterministic count: it is an expected T. Never drop mixed
  fallback's fresh-draw assumption when you quote it.
- Never promise a full-run design field other than the `data`, `work` and `scratch` QFT families (and `comparator` in place of `scratch`
  beside the streamed comparator), the catalytic steps `step1`, `step2`, `step4`, `step5` and the synthesis-method fields; a design
  without the semiclassical readout (the forms of RULE-097 and RULE-098 are the ones that also run on the coherent readout); or any precision other than δ = 1e-2. Quote a design's price only from
  `starter.py forshor-doc` on the measured document ForShor printed for that file (or, for the streamed comparator and
  trees, from `./forshor check` and the boards), never from the table JSON.
- Never report a timeout, a memory stop or a tool failure as a refusal or as a pass. It is incomplete, it is not a verdict, and it may be retried; a deterministic stop is not retried unchanged.
- Never present a local number as final. The site prices the policy again, and its numbers count.

## Reuse And Provenance

Say precisely what you used: a starting or leaderboard policy, another solver's table, or a published construction (for
example the points of the Kahanamoku-Meyer and Yao tables). Naming prior work as a baseline you compared against does not claim your policy derives from
it; say which it is. If you are unsure of a table's origin, say that rather than guessing. Accepted policies are
Apache 2.0, so reuse is allowed, but it must be credited in the submission.
