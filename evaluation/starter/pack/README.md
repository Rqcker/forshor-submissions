# ForShor Challenge starter pack

ForShor is a **quantum circuit optimization** challenge. Optimize the circuit for order finding in the multiplicative group of integers modulo N, $(\mathbb{Z}/N\mathbb{Z})^\times$. Its elements are the residues coprime to N. The order of an element a is the smallest positive r for which aʳ ≡ 1 (mod N).

Your deliverable is a circuit specification. For the main leaderboard, minimize **Q × T for one order-finding run** at a 2,048-bit modulus and δ = 0.01. Q is peak live logical qubits; T is the T-gate count (expected T for methods priced in expectation). Keep the circuit correct and stay within the error budget.

**First experiment:** Price `templates/pp_policy.json`, change one width threshold in a copy, and price it again. Compare the **full order finding** rows. A smaller T count can cost more qubits, and a cheaper standalone PhaseProduct may not make the whole circuit cheaper.

For **semiclassical readout** on one ancilla-free PhaseProduct policy (n = 2,048, δ = 0.01), use:

```sh
python starter.py price my_policy.json --ancilla-free --semiclassical
python starter.py template my_policy.json --ancilla-free --semiclassical --phase-product-entry "$ENTRY" --out Policy.lean
```

Only the full order-finding row changes; omit `--semiclassical` for coherent readout. Set `ENTRY` to the matching PhaseProduct board entry's 40 lowercase hex digits. The template checks the ID's format; the verifier checks membership and policy agreement. These are CLI choices, not table JSON fields.

Use this pack to write a policy, price it locally with the challenge site's own engine, and get it ready for the Lean
checks before you submit. The challenge runs from November 17 to 11:59 PM Eastern on December 31, 2026 (the challenge page has the current dates).

`AGENT_RULES.md` lists every rule and limit of the submission harness, for an AI agent that prepares a submission.

A policy specifies the product circuit using Toom-Cook tables, width thresholds and optionally a recursion tree. A bare table is not a submission. The two standalone boards score individual product circuits. PhaseProduct is used in order finding; PhaseTripleProduct is a separate three-register challenge. Each board ranks by **Q × T**, lower is better (`SUBMISSION_FORMAT.md` section 3).

| Board | What you submit | How it is priced | What Lean certifies |
|---|---|---|---|
| PhaseProduct (PP), Q × T of one phase product at n = 2048 | a banded PP policy in `Policy.lean` | Python (Qualtran costing) at the **exact** widths, which the board derives | the policy's tables and thresholds, through the policy check |
| PhaseTripleProduct (PTP), the same for a triple product | a banded PTP policy in `Policy.lean` | Python (Qualtran costing) at exact widths, digital triple-product leaf | the policy's tables and thresholds at exact widths, through the PhaseTripleProduct harness (ForShor's `Shor.PTP`); ForShor also proves a gate-level recursion following the policy correct, at the scan and at the exact widths (O2, O5; with the suite's own Toffoli+Rz+Toffoli sandwich leaf, not the board's digital leaf) |
| Full order finding, Q × T of one quantum circuit run | a plain PP submission for the default run, or a run design in `Policy.lean` that names a published PP entry | the full circuit, including all 4,095 controlled modular multiplications and the chosen readout | ForShor's operational verifier checks the circuit specification |

**Ancilla-free products:** use `python starter.py price my_policy.json --ancilla-free` for a local estimate, then `python starter.py template my_policy.json --ancilla-free --out Policy.lean` for the matching declaration. See [the format guide](SUBMISSION_FORMAT.md#ancilla-free-products). Check availability with the current verifier before submitting. The windowed order-finding comparison is unranked.

**Trust, in one line.** The T counts are Qualtran's, counted in Python, and *not proved in Lean*; Q is a formula over the policy's widths (ForShor has
checked it in Lean for the boards' own policies, not for yours). Lean proves the structure: the tables, the thresholds and the widths (and, for the full run, ForShor's
circuit-level correctness). It does not certify the price. The full run's gate census comes from ForShor's IR, matched to the compiled circuit at sampled widths, not proved at n = 2048.
Rotations are priced with Ross–Selinger, 3.075 log2(1/ε) + 0.86 T at ε = 0.5 δ / R, never at a flat 11 T.

## Contents

| Path | What it is |
|---|---|
| `SUBMISSION_FORMAT.md` | The rules a submission must meet. Read this first. |
| `SKILL.md` | The same workflow, written for AI agents (Claude and others). |
| `starter.py` | `price`, `forshor-doc`, `template`, `lean-input`, `examples` (see below). |
| `templates/` | `pp_policy.json` and `ptp_policy.json` (site policy JSON; both price as they stand), their Lean-checker inputs `*.lean-input.json`, `ptp.Policy.lean` (the PhaseTripleProduct submission file, from ForShor's `PTPPolicyTemplate.lean`) and `Policy.lean` (the PhaseProduct submission file: ForShor's shipped template, with the submission limits this challenge applies — `2 ≤ k ≤ 8`, the `--balanced` document the board prices, and a pointer to the design options). |
| `examples/` | The starting policies (built from the tables in the “Parallel sequences” appendix of Kahanamoku-Meyer and Yao (2024)), as site policy JSON and as submission files (`starting_pp`, `starting_ptp`), ForShor `21e129a`'s printed documents for its own shipped template (a format example, and the cross-check at scanned widths), ForShor `3a2b878`'s measured document for the same template with the semiclassical readout and a banded data QFT (`forshor_readout_design`, with its `Policy.lean`), a policy with a declared ladder (ignored, with a notice), `board_snapshot.json` (the starting rows of the boards) and `expected/*.json` (the pinned outputs `python starter.py examples --check` compares with). |
| `harness/LEAN_CHECKS.md` | How to run the Lean checks. The build trees are not in the pack; the file says where they come from. |
| `export_v2/`, `harness/intake_v2.py`, `scripts/` | The boards' readout and QFT design rules and the checks hosted intake applies to a measured document, copied from the submissions repository unchanged (`MANIFEST.json` names each source); `starter.py forshor-doc` uses them. |
| `harness/policy_to_template.py` | The site's converter from a PP policy to a ForShor template (used by `starter.py template`). |
| `engine/` | The site's pricing engine, vendored: `tcost` (engine 1), `forshor_qualtran` (engine 2), the full-run pricer `site_engine/fullalg.py` with Lean-To-Qualtran's `PolicyShorCore`, the exact-width functions (`tcost/exact`, and ForShor's rule `fullalg/forshor_exact_width.py`), the two ForShor policy documents (`fullalg/data`: the exact-width one, which is the board's IR, and the default-scan one, the cross-check), Qualtran 0.8.0.dev0, and the table library (used only to name tables). |
| `MANIFEST.json` | Every file, with its sha256 and the source it was copied from. |

## 1. Install

The challenge page is a browser application: its text is not readable with `curl`. Its data is public JSON (`/results/v2/dashboard.json`), and the commands for taking part are in `SUBMISSION_FORMAT.md` section 6 and the page's Participate dialog.


You need Python 3.11 or 3.12 (the default `python3` is often newer: find one with `python3.12 --version`, `pyenv versions` or `uv python install 3.12`).

```bash
python3 -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt        # do not pip install qualtran: it is vendored in engine/vendor
python starter.py examples --check     # prices every example and compares with examples/expected/ (under a minute)
```

## 2. Write a policy

* **PP or PTP:** copy `templates/pp_policy.json` or `templates/ptp_policy.json` and replace the tables and thresholds
  with your own. Different bands may carry different tables of the same k, selected per width band. Do not declare widths.
  If you declare a width ladder, the board ignores it and shows a notice (see
  `examples/declared_ladder_ignored.policy.json`).
* **Full order finding:** a PP policy that is already on the PhaseProduct board. To add a new policy, submit it to the PhaseProduct challenge first. **What you submit is one Lean file, `TableGeneration/Submission/Policy.lean`**
  (a pull request may change that file and, optionally, a LaTeX summary of your policy in `TableGeneration/Submission/summary.tex`, and nothing else; see `SKILL.md`, "Optional LaTeX Summary", and the template `examples/summary.tex`). Write it by hand from `templates/Policy.lean` (ForShor's shipped template, from
   `21e129a`, with this challenge's submission limits), or generate it with `python starter.py template my_pp_policy.json --out Policy.lean`.
   A PhaseProduct file written by `starter.py template` ends with `def slicedAdd : Bool := true`, the bit-sliced adder (every shifted add is priced
   as one adder of width `w2 - sh`; an inert line Lean and ForShor ignore; delete it for the unsliced price; `SUBMISSION_FORMAT.md` section 2).
   A PhaseTripleProduct policy is submitted the same way; `python starter.py template my_ptp_policy.json --out Policy.lean`
   writes a `PTPPolicy` (`templates/ptp.Policy.lean`; the namespace says which board). Either kind takes up to 256 bands with `2 ≤ k ≤ 8`.
   ForShor's policies also carry an optional `negation` (`oneQubit` or `scratch`); the boards price
   `oneQubit` for order finding. For standalone scratch negation, see `SUBMISSION_FORMAT.md` section 3. The table JSON takes `oneQubit` only.
* **Circuit-design options** (readout, QFT, rotation-synthesis backend, modular multiplier, the per-step phase backends)
  are declared in the Lean file, **never in the table policy JSON** — a JSON design key is refused whatever its value. They
  are listed in full in `SUBMISSION_FORMAT.md` section 2, "The design options, and which of them can be submitted".
   To optimize a run around an existing product, keep its tables, tree and product settings. Set `phaseProductEntry` to its published submission ID. Compare supported choices such as semiclassical readout, QFT error allowances, comparator design and rotation synthesis. Check the format guide for the combinations the harness accepts.

## 3. Price it

Once the pack and its Python dependencies are installed, local pricing and template generation work offline without a GitHub login. They do not run Lean or verify a policy.

```bash
python starter.py price my_pp_policy.json            # PP board at exact widths + the full order-finding run
python starter.py price my_ptp_policy.json           # PTP board at exact widths
python starter.py price my_pp_policy.json --no-full --json out.json   # PP board only, machine-readable
python starter.py forshor-doc /path/to/policy.json  # a ForShor build's printed document (full run)
python starter.py forshor-doc /path/to/policy.json --source Policy.lean   # the semiclassical readout, with or without a QFT design
```

`price` reports:

* the board's T at the exact widths, with the **exact ladder** (for example `2048:6 -> 364:2 -> 184:2 -> 94:2 -> 49:2 -> 26:leaf`);
* engine 2's T and whether the two engines agree;
* Q, the live-qubit peak (a formula over your policy's widths, not Lean-proved for your policy), the score Q × T, the static-layout Q as
  a cross-check, and where the score would rank among the pack's starting policies (`examples/board_snapshot.json`; not the live board, which the page shows);
* the ForShor scanned-width price, as a labelled cross-check;
* for PP, the full order-finding single-run T on ForShor's exact-width IR (exact register widths, balanced split),
  its Q (the live-qubit peak, with the static layout as a cross-check) and the score Q × T, the main ladder (the one the balanced Step 2 descends, for example
  `2348:6 -> 414:3 -> 141:2 -> 72:2 -> 38:leaf`), with the grid-leaf and
  literal-Lean cross-checks and upstream ForShor's scanned-width IR as a labelled cross-check (`forshor_scan_ir`).

The pack uses the site's full-run pricer (`engine/site_engine/fullalg.py`). `starter.py price` estimates the default run from the tables. It does not read additional design choices from `Policy.lean`. Use the published row for the official score.

`forshor-doc` on a measured document (the semiclassical readout, `--balanced --readout submitted`, with or without a
per-family QFT design) prints what the published rows and panel will carry: each board's row T and Q at the four deltas,
the coherent run, the readout alone and the readout with the design (the full-board row at δ = 0.01), each family's band (and catalyst width),
the catalyst register when a family is catalytic, and the rule fingerprints (sha256). The readout and QFT design rules are
the boards' own, copied into `export_v2/` byte for byte. `--source` checks the document against your `Policy.lean`; whatever
hosted intake refuses is refused by name and nothing is priced. `SUBMISSION_FORMAT.md` section 2, "Price it locally", has the details.

## 4. Check it in Lean, then submit

Run `./forshor check` in the submissions checkout, not the unpacked pack. The command uses GitHub sign-in (`gh auth login`) and fetches the trusted base, then runs the Lean checks locally. It does not submit anything. `./forshor submit` opens the submission PR after checking; on the PR, GitHub Actions verifies the file again and then publishes the result (`SUBMISSION_FORMAT.md` section 6, "How a submission goes in"). See `harness/LEAN_CHECKS.md` for manual builds; the Lean trees are not in the pack.

* PP: `python starter.py lean-input my_pp_policy.json`, then the policy check (`check_banded_policy.py --widths exact`), which is in the `forshor-submissions` repository
  (github.com/zapatacomputing/forshor-submissions, `main`): its `TableGeneration/` and `scripts/` are the policy check's tree. `./forshor check` in a clone of it builds the trees and runs the whole check for you.
* PTP: the same input, then `check_ptp_policy.py --widths exact` of the same repository (against ForShor's `Shor.PTP`).
* Manual ForShor build: use `forshor.ref` in the trusted submissions base's `evaluation/policy-trees.json`. The pack's frozen model pin `21e129a` identifies the pricing baseline, not the verifier checkout. After `lake exe cache get`, use the targets for your policy:
  - **PP:** `lake build PolicySubmission forshor_policy_submission`, then `lake exe forshor_policy_submission --balanced > policy.json`. `starter.py forshor-doc` prices this PP document.
  - **PP with the semiclassical readout or a QFT design:** the same build, then `lake exe forshor_policy_submission --balanced --readout submitted > policy.json`. `python starter.py forshor-doc $F/policy.json --source Policy.lean` (with `$F` the ForShor checkout and `Policy.lean` the file you built) prices this measured document; `./forshor check` checks the design.
  - **PTP:** `lake build PTPPolicySubmission forshor_ptp_policy_submission`, then `lake exe forshor_ptp_policy_submission > policy.json`. This prints PTP tables, not a full-run document for `forshor-doc`.

The PP policy check and the PhaseTripleProduct harness reject a policy whose thresholds are set too low (stage `threshold`): on the
recursion the policy takes from n = 2048 at exact widths, every band applied at width w must have k ≤ w and must
shrink the width. `price` prints the exact ladder, so you can see this before submitting.

These checks are heavy: a PhaseProduct policy with a k = 8 first band took about 2.4 hours in the policy check's report stage. Start small.
How to send a policy is in `SUBMISSION_FORMAT.md`, section 6: the pack prices and prepares it, it does not submit it.

## What the numbers assume

* Logical counts only.
* Ross–Selinger synthesis of each rotation, at its mean cost. The error budget is δ = 0.01, half of it to synthesis,
  split evenly over the rotations.
* PP leaf: the Qualtran digital product. PTP leaf: the digital triple product (x·y·z computed exactly with two Qualtran products, one rotation per bit); the schoolbook grid is a labelled cross-check.
* Adders: Qualtran/Gidney, 4(w − 1) T. A negated source costs one `Subtract`. And, Toffoli or CSwap: 4 T each.
* Q is the live-qubit peak (`SUBMISSION_FORMAT.md` section 3), the score is Q × T. A negation is priced with ForShor's explicit counts (the complement plus a
  one-ancilla increment: Toffoli `12w - 28` for even `w`, `10w - 18` for odd, with its CNOTs and X gates), under ForShor's default method `oneQubit`.
* PP and PTP boards: every child at the exact width, meaning the least width at which every reachable register value
  and child operand fits (floor limbs). the `exact_width` function (Lean Tight.lean) and the PhaseTripleProduct exact-width function (ForShor's `Shor.PTP`, mirrored in `forshor-submissions`) are vendored verbatim. Python matching Lean is cross-checked, not proved.
* Full run: ForShor's native structure (ForShor `21e129a`), with Step 4 `cmpLtNW` and Lean's work width (2347 bits at n = 2048, m = 2^150 − 3).
  Exact register widths: each table's child width is ForShor's `exactSignedWidthOfWidths`, max(tight, 1 + the widest
  initial chunk). The balanced split: Steps 1, 2 and 5 are padded to 2348 × 2348, and Step 4's 2348 × 4399 product
  becomes two 2348 × 2348 products. The census comes from ForShor's IR, matched to the compiled circuit at sampled
  widths only: at n = 2048 it is not proved. Upstream ForShor's own IR (scanned widths, no split) is the labelled
  cross-check (`forshor_scan_ir`); `examples/expected/` pins what each example prices to.
* `engine/data` holds KMY's three tables and nothing else (`engine/data/README.md`), so the ladders name only those (`KMY-PP3`, `KMY-PTP3`, `KMY-PTP4`); a table of your own shows as `pasted`. It only names tables.
* The ranking line in `price` compares with `examples/board_snapshot.json`, the board's rows when the pack was built; the page shows the live board.

## Licences

`engine/vendor/Qualtran-main` is Qualtran (Apache-2.0, see its `LICENSE`). `engine/fullalg/l2q_full` is from
Lean-To-Qualtran (Apache-2.0, `engine/fullalg/LICENSE.l2q`). `templates/Policy.lean` and
`examples/forshor_dropin.policy.json` / `examples/forshor_upstream_scan.policy.json` (also in `engine/fullalg/data`) are from ForShor (Apache-2.0, `templates/LICENSE.forshor`). The rest of the pack
(`starter.py`, the site engine and the documentation) is provided by Zapata Quantum and the University of Maryland
for the challenge, under the licence of the repository that publishes it.
