# ForShor submission rules for AI agents

**Purpose**

- ForShor is a quantum circuit optimization challenge. The main task is to minimize Q × T for one run of the order-finding circuit in the multiplicative group of integers modulo N. Keep the circuit correct at the specified error budget.
- Compare peak live logical qubits (Q), T-gate count (T) and Q × T on the chosen board. The PhaseProduct and PhaseTripleProduct boards each score one standalone circuit, not the full run.
- This document lists the rules of the `forshor-submissions` harness: the native `Submission/policy.json` path powered by `zapatacomputing/ForShor-Rust` (Section M, RULE-257 to RULE-285, zero Lean heartbeats or tactics on the primary path) and the `--legacy-compat` `Policy.lean` rules for Epoch `ab1f8887b1b50e56` transition compatibility (Sections A to L, RULE-001 to RULE-256).
- Use it when you prepare a ForShor challenge submission for a human.
- Each rule has a stable id, `RULE-nnn`.
- Each section groups rules of one kind.
- If a document of the `forshor-submissions` repository differs from this document, tell the human. Follow the message of `./forshor check` (RULE-243).
- Tell the human the actual result of each check.

## Warnings

WARNING: Do not run code from a pull request of another account with credentials in the environment (RULE-208).

WARNING: Do not edit any file under `evaluation/engine/` or any frozen Epoch `ab1f8887b1b50e56` file (`TableGeneration/`, `lakefile.lean`, `lake-manifest.json`, `lean-toolchain`, `PROVENANCE.md`) on a native `Submission/policy.json` pull request (RULE-211, RULE-259).

WARNING: Run `./forshor submit` only when the human asks you to submit (RULE-206).

CAUTION: A hosted check that fails uses quota (RULE-197).

CAUTION: A stop is not a refusal, and a stop is not a pass (RULE-182).

CAUTION: A local price can be different from the board price (RULE-163).

CAUTION: The `slicedAdd` line changes the price (RULE-083).

## Glossary

**Table 1. Glossary**

| Term | Meaning in this document |
|---|---|
| human | The person who gave you the task. |
| checkout | Your clone of `zapatacomputing/forshor-submissions`. |
| submission | One pull request that adds `Submission/policy.json` and, if wanted, `Submission/summary.tex` (or `Policy.lean` and `summary.tex` under `--legacy-compat`). |
| policy | The circuit specification in `Submission/policy.json` (or `def policy` in `Policy.lean` under `--legacy-compat`). It lists the bands, the thresholds, and the tables. |
| tables file | A legacy JSON file with the tables of a band policy (`starter.py --legacy-compat` or `starter.py emit --from-table`). Native submissions use `templates/pp_submission.json`, `templates/ptp_submission.json`, `templates/full_design_submission.json`, `templates/tree_submission.json`, `templates/ancilla_free_submission.json`, `templates/compose_extended_submission.json`, and `templates/compose_on_entry_submission.json`. |
| band | One table and the threshold from which it applies. |
| threshold | The width from which a band applies. |
| `k` | The arity of a band table. It is a whole number from 2 to 8. |
| multiplier topology | A part of a full-run design whose text has `multiplier`, `quotientStream`, or `splitCompare`. The harness does not price it. |
| profile | A name used as the value of `submittedFullRunDesign` in place of a structure literal. |
| `selectiveKick` | A step backend on `step2` or `step4`. At each product leaf of that step, it replaces a rotation whose angle is within its allowance of a short dyadic angle by one add into a shared phase gradient, and it keeps every other rotation. It is priced beside the semiclassical readout only (RULE-250 to RULE-256). |
| table | A program that multiplies at one width. A band has one table. |
| tree node | A node of a tree. Write a band node as `.node b m ![c0, ...]`. |
| report stage | The stage of a PhaseProduct policy check that runs `lean --run` on the exact ladder. It is the slow stage. |
| mirror replay | A stage of the hosted check that prices the policy again, in Python, from the printed policy. |
| tree | A policy that chooses a band for each call of the recursion. |
| board | A ranked list with its own score, `Q times T`. The boards are `pp`, `ptp`, and `full`. |
| local check | `./forshor check`. It runs on your machine. It does not use quota. |
| hosted check | The check that runs on GitHub after the pull request exists. The harness calls it verification. It uses quota. |
| proof check | The Lean stage of a check. A failure gives `Rejected: proof check failed`. |
| source gate | The text check of `Policy.lean` before Lean builds the file. |
| refusal | A message that says the submission is not valid. It starts with `Rejected:`. A local refusal by the gate starts with `ForShor: <python> <path>/policy_source.py failed.` |
| stop | An end of a check that is not a verdict. A stop is a limit stop, a tool stop, or a deterministic stop. |
| limit stop | A stop that follows a time limit or a memory limit. |
| quota | The number of hosted checks that the harness allows for one GitHub account. |
| selector | A `def` that selects a design option. Table 6 lists the names. |
| design option | A choice that changes the circuit that the harness prices. |
| readout | How the run reads the exponent. The default is `.coherent`. The option is `.semiclassical`. |
| QFT family | A group of QFT transforms of the run. The families are `data`, `work`, `scratch`, `exponent`, and `comparator`. |
| full-run design | The record `submittedFullRunDesign`. It sets QFT families, steps, and synthesis methods. |
| catalytic step | A step of a full-run design in the form `stepN := some (.catalytic ⟨...⟩)`. |
| synthesis method | A rule that prices a rotation. Table 7 lists the methods. |
| HRS comparator | The streamed comparator that `submittedComparator := .hrsPPHybrid` selects. |
| driver | The record `submittedAqftDriver`. It sets approximate QFT roles. |
| leaf | The record `submittedPhaseLeaf`. It selects how the harness prices a leaf rotation. |

## Setup

Do these steps in order before the first check.

1. Install Python 3.11 or newer (primary `ForShor-Rust` starter pack uses Python standard library only; `./forshor` needs Python 3.12 or newer), Git, and GitHub CLI (`gh`). Do not run `pip install qualtran`.
2. Verify the starter pack and pinned `zapatacomputing/ForShor-Rust` binary (`forshor-rust.pin.json`) in milliseconds with `python starter.py examples --check`. Make sure that every example prints `MATCHES`. If an example prints `DIFFERS FROM`, stop. Tell the human. Do not price a policy.
3. Ask the human to sign in to GitHub: `gh auth login --hostname github.com`. `./forshor` stops with a message when you did not sign in to GitHub.
4. Clone the checkout: `gh repo clone zapatacomputing/forshor-submissions`. Work inside the clone.
5. For native `Submission/policy.json` submissions, zero Lean installation is needed. For `--legacy-compat` Lean replay, ask the human before you run `./forshor setup` in the checkout for the first time. Then run it.
6. `./forshor submit` creates a fork on the GitHub account of the human, if the account has none. It pushes a branch of the name `submission/...` to the fork.
7. `./forshor submit` opens a public pull request. The pull request starts a hosted check, and the check uses quota.

## How to use the rules

1. Read the warnings.
2. Read the sections in order.
3. Use the tables when a rule names a table.
4. Use the checklist at the end before you submit.

Each rule names one action or one fact. A rule that names an `R:` id gives the id that the harness prints. Copy the text of a refusal without changes.

## A. The submission and its files

A submission is one pull request. The harness reads two files from it. A rule that starts with Advice is guidance. The harness does not enforce it.

- **RULE-001** Submit one Lean file: `TableGeneration/Submission/Policy.lean`.
- **RULE-002** Add `TableGeneration/Submission/summary.tex` only if the human wants a summary.
- **RULE-003** Send `summary.tex` only with `Policy.lean`. The harness refuses a summary alone.
- **RULE-004** Change only `Policy.lean` and `summary.tex` in the pull request. If the human asks for another file, tell the human that the harness refuses the pull request.
- **RULE-005** Do not add a helper file under `TableGeneration/Submission/Policy/`. A helper file is a changed file, and the harness refuses it.
- **RULE-006** Do not delete or rename `summary.tex`. A submission can add the file or edit it.
- **RULE-007** Make both files regular files. Do not use a symbolic link.
- **RULE-008** Keep `Policy.lean` at 1,000,000 bytes or less. The source gate refuses a larger file.
- **RULE-009** Write `Policy.lean` in UTF-8. A file in another encoding gives a refusal with the Python text, for example `'utf-8' codec can't decode byte`. The hosted message starts with `Rejected:`. The local message of `./forshor check` starts with `ForShor: <python> <path>/policy_source.py failed.`
- **RULE-010** Keep `summary.tex` at 102,400 bytes or less.
- **RULE-011** Do not leave `summary.tex` empty. Do not leave it with white space only.
- **RULE-012** Write `summary.tex` in valid UTF-8.
- **RULE-013** Use no control character in `summary.tex`, except tab, line feed, and carriage return.
- **RULE-014** Advice: write LaTeX in `summary.tex` only. Do not put LaTeX in `Policy.lean`.
- **RULE-015** Advice: do not use `\input` or `\include` in `summary.tex`. No tool compiles the file, so an `\input` finds no file.
- **RULE-016** Advice: do not put private reasoning or secrets in `summary.tex`.
- **RULE-017** Do not write a table-generator file. That format is not part of the challenge.
- **RULE-018** Do not submit a policy that the human account submitted before. A repeat has the same tables, bands, readout, design options, leaf, and adder style.
- **RULE-019** The publisher refuses a row that repeats one of your own published rows on the same board in every condition: the tables, the readout, the PhaseProduct entry it builds on, the design, the leaf, the adder style, the negation and the primitive. Rows of one set of tables that differ in any of these, the same readout included, are all published.
- **RULE-020** `./forshor check` does not test the repeat rules. The publisher tests them after the hosted check passes.
- **RULE-021** Do not submit from a GitHub account with the handle `forshor`. The harness reserves the handle.
- **RULE-022** Send the pull request from the fork of the human with `./forshor submit`. Do not push to the upstream `main`.
- **RULE-023** Keep one open pull request for one commit. The publisher stops when two pull requests have the same head commit.
- **RULE-024** Do not merge the pull request. The publisher closes it and does not merge it.

## B. Boards and file types

The harness ranks each board by the score `Q times T`. Lower is better. Q is the live-qubit peak. T is the T count. Use size n = 2048 and failure budget δ = 0.01.

- **RULE-025** Put a PhaseProduct policy in `namespace PolicySubmission`. The harness prices it on the `pp` board.
- **RULE-026** Put a PhaseTripleProduct policy in `namespace PTPPolicySubmission`. The harness prices it on the `ptp` board.
- **RULE-027** An order-finding submission (full board) must take policies that already exist on the PhaseProduct leaderboard. To add a new policy, submit it to the PhaseProduct challenge first. An order-finding submission is a PhaseProduct file or a tree with an order-finding design: the semiclassical readout, the HRS comparator, a full-run design, an approximate-QFT driver, or a synthesis method. Name its input in the file as `def phaseProductEntry : String := "<id>"`, once, at column 0 in the board namespace, where `<id>` is the 40-hex submission id (the pull request head commit) of an entry on the PhaseProduct board. Keep that entry's bands, tables, tree, `slicedAdd` line, leaf and primitive exactly, and add only the design. A design with `.catalyticB2` (or the `.uniform` leaf, which is `.catalyticB2`) names an entry that carries `.catalyticB2` too, and a design without it an entry that carries none (`R:pp-input-kind`). Any participant's entry may be named, your own included. With an entry named, the entry is one of the design's conditions: the same design on two entries of the policy is two rows, and the owner of an entry keeps its plain row beside their designs on it. A second copy of the same design on the same entry is refused (RULE-019). The verifier then reuses the entry's mirror evidence (and, for a tree, its qubit, width and full-qubit proofs), and the design is published on the full board only. A file without an order-finding design gets no `phaseProductEntry` line: it is a PhaseProduct submission and enters the PhaseProduct board with its plain order-finding row. The ids are `R:pp-input-missing`, `R:pp-input-unused`, `R:pp-input-form`, `R:pp-input-twice`, `R:pp-input-ptp`, `R:pp-input-unknown`, `R:pp-input-retired`, `R:pp-input-board`, `R:pp-input-policy`, `R:pp-input-kind` and `R:pp-input-repeat`.
- **RULE-028** Put a tree in `namespace TreePolicySubmission`. A tree uses the PhaseProduct board rules.
- **RULE-029** Do not write a width ladder. The board derives the exact widths and ignores a declared ladder.
- **RULE-030** In a band policy, do not write `widthRule := .scan`. The check prints the policy with exact widths.
- **RULE-031** In a tree, keep the line `widthRule := .exact` in `def bands`, as the template has it. The default is `.scan`, and the board refuses `.scan`.
- **RULE-032** Use the one-qubit negation unless the human asks for the scratch negation. The harness prices `negation := .scratch` on the PhaseProduct board, the PhaseTripleProduct board, and the PhaseProduct board of a tree, in a file with no other option. The scratch negation lowers T and raises Q. A file that names it enters one board, not the full order-finding board. `starter.py` prices the one-qubit negation only, and it refuses a tables file that names `scratch`. A refusal has an id of Table 15.
- **RULE-033** Use from 1 to 256 bands. The harness tests this limit after it builds the file.
- **RULE-034** Give each band a `k` from 2 to 8. The harness tests this limit after it builds the file.
- **RULE-035** In a tree, write each band node as `.node b m ![c0, ...]`. Use `m` equal to `2*k - 1` for band `b`, and give `m` children.
- **RULE-036** In a tree, `.bands` gives a call to the thresholds, and `.leaf` ends the recursion with the schoolbook grid.
- **RULE-037** In a band policy, list the bands widest first. Make the thresholds strictly decrease.
- **RULE-038** Set each threshold so that the band shrinks the width where it applies. Keep `k` at most that width. Stage `threshold` refuses a band that breaks this rule.
- **RULE-039** Read the exact ladder that `starter.py price` prints. Make sure that every arrow leads to a smaller width and that no `k` is above its width.
- **RULE-040** Prove the conditions C1 to C4 for each band with `decide +kernel`. Do not use `decide +native`.
- **RULE-041** Use only the axioms `propext`, `Classical.choice`, and `Quot.sound`. The audit stage refuses a proof that uses another axiom.
- **RULE-042** Write each table so that its program consumes the points in order and restores the registers.
- **RULE-043** In a PhaseTripleProduct table, use any 3k-2 distinct points, such as 3 or 1/3, as well as 0, infinity, the signed powers of two, and their reciprocals. A policy whose points are all of the dyadic form takes the boards' standard path. Any other is admitted by ForShor's kernel check of the table contract in the submission's own build.
- **RULE-044** Use distinct points in a table.
- **RULE-045** In a tree, the Lean stages share one time budget of 2400 seconds. The harness gives no forecast of the time that a tree needs.
- **RULE-046** A tree check runs the stages of Table 3 in order. The first failure ends the run. Read the stage name in the message.
- **RULE-047** The `full-qubits` stage is the slow stage of a tree. A tree of 17 nodes needed 753 seconds in this stage on the hosted runner.

**Table 2. Namespaces, entry points, and boards**

| Namespace | Entry point | Boards |
|---|---|---|
| `PolicySubmission` | `def policy : ShorPolicySubmission` | `pp` |
| `PTPPolicySubmission` | `def policy : PTP.PTPPolicy` | `ptp` |
| `TreePolicySubmission` | `def policy : ShorTreeSubmission` | `pp` |

**Table 3. Stages of a tree check**

| Stage | What it does | The failure is |
|---|---|---|
| `source` | The source gate, then the tree shape. | A refusal. |
| `kernel` | Lean builds the file and checks C1 to C4 per band, the thresholds, `wellFormed`, and the axioms. | A refusal for a Lean error in your file. A stop for another cause. |
| `document` | ForShor prints the tree as data, with its node count and depth. | A deterministic stop. |
| `audit` | Lean proves that the printed data is the submitted tree. | A deterministic stop. |
| `mirror` | Python checks C1 to C4 again from the print. Its result is the same as the result of Lean. | A deterministic stop. |
| `board` | The board rules: exact widths, one-qubit negation, at most 256 bands, and the point rule. | A refusal. |
| `widths` | Lean proves the width of every call of the tree. | A refusal when the Lean proof fails. A stop for another cause. |
| `mirror` (bands) | The policy check runs on the bands. | A refusal when the check refuses the bands. A stop for another cause. |
| `price` | The harness prices the tree. | A deterministic stop. |
| `qubits` | Lean proves the priced Q for the PhaseProduct board. | A refusal when the Lean proof fails. A stop for another cause. |
| `full-qubits` | Lean proves the live peak of the plain order-finding circuit through the tree. It is the slow stage. | A refusal when the Lean proof fails. A stop for another cause. |
| `axioms` | Every audited declaration uses only the three allowed axioms. | A refusal. |

## C. Namespaces, entry points, and the file header

The namespace tells the harness which board the file is for. The entry point is the `def policy`.

- **RULE-048** Declare exactly one of the three namespaces of Table 2. Do not declare two of them.
- **RULE-049** A comment never changes the board of a file. The harness reads the namespace lines from the text with the comments removed.
- **RULE-050** Do not write a line that starts with `namespace PolicySubmission` or `namespace PTPPolicySubmission` inside a string literal. The harness reads strings as code, so it counts the line as a declaration. The harness refuses a file with both lines. The text says `this file declares both`.
- **RULE-051** Name the entry point of a PhaseProduct policy `def policy : ShorPolicySubmission`.
- **RULE-052** Name the entry point of a PhaseTripleProduct policy `def policy : PTP.PTPPolicy`.
- **RULE-053** Name the entry point of a tree `def policy : ShorTreeSubmission`. Write it once, at column 0.
- **RULE-054** Put every `import` in the header, before the first command.
- **RULE-055** Give each `import` a module name.
- **RULE-056** Copy the imports of the shipped template for your file type. Add an import of Table 4 only when its condition is true.
- **RULE-057** Start the first command after the imports with `namespace`, `open`, `section`, `end`, `def`, `abbrev`, `theorem`, `lemma`, `example`, `variable`, or `universe`.
- **RULE-058** Open the tree namespace directly after the imports. Open no other namespace in a tree file.
- **RULE-059** End a tree file with one `end TreePolicySubmission`. Write nothing after it.
- **RULE-060** Import `ForShor.ShorVerification.Framework.Policy` in a tree file. Import each module once.
- **RULE-061** Do not use `_root_`, `private`, `mutual`, `include`, `local`, or `scoped` in a tree file.
- **RULE-062** Do not use `@[` in a tree file.
- **RULE-063** Do not declare a name that starts with `policy.` in a tree file.

**Table 4. Imports**

| Module | The gate accepts it in | Add it when |
|---|---|---|
| `ForShor.ShorVerification.Framework.Policy` | Every file type | The template of your file type has it. A tree needs it. |
| `ForShor.ShorVerification.Framework.ToomCookTable` | Every file type | The template of your file type has it. |
| `ForShor.ShorVerification.Submission.Decide` | Every file type | The template of your file type has it. |
| `ForShor.ShorVerification.Framework.PrimitiveSynthesis` | Band policy files. A tree only with `submittedPrimitive`. | You declare `submittedPrimitive`. |
| `ForShor.ShorVerification.Implementation.PhaseTripleProduct.Statement` | Band policy files. Not a tree. | The PhaseTripleProduct template has it. |
| `ForShor.ShorVerification.Framework.FullRunDesign` | PhaseProduct files and trees, with `submittedFullRunDesign` or `submittedPhaseLeaf` | You declare `submittedFullRunDesign`. |
| `ForShor.ShorVerification.Framework.ComparatorChoice` | PhaseProduct files and trees, with a comparator selector | You declare a comparator selector. |
| `ForShor.ShorVerification.Framework.AqftDriver` | PhaseProduct files and trees, with `submittedAqftDriver` | You declare `submittedAqftDriver`. |
| `ForShor.ShorVerification.Framework.PhaseLeaf` | PhaseProduct files and trees, with `submittedPhaseLeaf` | You declare `submittedPhaseLeaf`. |
| `ForShor.ShorVerification.Framework.OverflowMode` | Every file type | You declare `submittedOverflow`. |

## D. The source gate

The source gate reads the file before Lean builds it. The refusal text starts with `Policy.lean line N:` or with a selector name. The gate reads the file as text. It does not run it.

- **RULE-064** Do not write a word of Table 5 in code. The refusal text is `Policy.lean line N: WORD is outside the policy source rules`.
- **RULE-065** The gate matches a word of Table 5 as a whole word. It matches the word in code, in a string, and after a dot.
- **RULE-066** The gate removes comments before it tests a word, a `#`, a guillemet, or an interpolated string. A word of Table 5 in a comment passes this gate.
- **RULE-067** The ForShor build has a second gate. Its message starts with `ForShor's lexical gate refused the file:`. It blanks comments. It scans strings as code.
- **RULE-068** The second gate refuses `unsafe`, `run_cmd`, `initialize`, `elab`, `macro`, `syntax`, `notation`, `import Lean`, and `set_option debug`, in code and in strings.
- **RULE-069** Do not use `#`, except in the array literal `#[...]`. The refusal text says that the file contains build-time commands.
- **RULE-070** Do not use the escaped identifier marks « and ».
- **RULE-071** Do not use an interpolated string such as `s!"..."`.
- **RULE-072** Use at most 32 `@[` openers in the whole file. This count reads the raw text, so it counts `@[` and `attribute [` in comments and strings too. The word test of RULE-066 does not read comments.
- **RULE-073** The word `attribute` is in Table 5. The gate refuses it as a word. With more than 32 openers, the gate refuses the count first.
- **RULE-074** Write each selector as one `def` at column 0, in the board namespace. Use the type that Table 6 names. Write the value on the same line.
- **RULE-075** Write the value of a `where` form of `submittedDesign` on the next line.
- **RULE-076** Put no modifier line and no attribute line directly before a selector.
- **RULE-077** Declare each selector once. A second declaration gives a refusal. The text can contain `is declared twice` or `not in the shipped form`.
- **RULE-078** Do not write the name of a selector outside its declaration. The refusal for most selectors contains `the name is used here but does not declare a selector`.
- **RULE-079** Do not use `abbrev` or an indented `def` for a selector.

**Table 5. Forbidden words**

| Group | Words |
|---|---|
| Run commands | `run_cmd`, `run_meta`, `run_elab`, `run_tac`, `runCmd`, `runTac` |
| Trust escapes | `native_decide`, `ofReduceBool`, `trustCompiler`, `sorry`, `sorryAx`, `admit`, `axiom`, `constant`, `opaque` |
| Unsafe code | `partial`, `unsafe`, `implemented_by`, `extern`, `csimp`, `unsafeBaseIO`, `dbgTrace`, `panic` |
| Initializers and macros | `builtin_initialize`, `initialize`, `macro_rules`, `macro`, `elab_rules`, `elab`, `syntax`, `notation`, `declare_syntax_cat` |
| Declarations | `attribute`, `instance`, `class`, `export`, `deriving`, `command_elab`, `term_elab`, `tactic_elab` |
| Operators | `infixl`, `infixr`, `infix`, `prefix`, `postfix` |
| Options and system | `set_option`, `Lean`, `IO`, `System`, `prelude` |

## E. Design options

A design option changes the circuit that the harness prices. Declare an option in `Policy.lean` only. The default design needs no declaration. Write `.m` as one method name of Table 7.

- **RULE-080** Do not declare a selector for the default design. Leaving it out has the same effect.
- **RULE-081** Do not put a design key in a tables file. The refusal text is `table policy JSON cannot select circuit design options`.
- **RULE-082** Write an explicit default selector only in the exact form of Table 6. The gate then treats it as if the file had no declaration.
- **RULE-083** `starter.py template` writes `def slicedAdd : Bool := true` at the end of every PhaseProduct file. This line is the default of the template. The template writes no line in a PhaseTripleProduct file or a tree file.
- **RULE-084** With the `slicedAdd` line, the board prices each shifted add as one adder of width `w2 - sh`. Without the line, the board prices the adder at the child width. The line does not change the circuit, the printed document, or a proof. The board prices the line beside the coherent run, the semiclassical readout, a QFT design, the HRS comparator, `submittedAqftDriver`, and `.catalyticB2`. A PhaseTripleProduct file takes the line with no design option. A tree takes the line with the readout or a QFT design.
- **RULE-085** `starter.py price` prints the price without the `slicedAdd` line. For a file with the line, the board T is lower than the printed T by 0.005 to 0.243 percent. Q is the same. Measured on the benchmark policies: a PhaseProduct band policy 0.016 to 0.064 percent, a PhaseTripleProduct policy 0.005 percent, a tree 0.053 to 0.243 percent on the PhaseProduct board. Tell the human.
- **RULE-086** When the file declares one of the options of Table 11, delete the `def slicedAdd` line or delete the option. The gate refuses each pair with the id in the table. The options of RULE-084 are priced with the line.
- **RULE-087** Declare `slicedAdd` only as `def slicedAdd : Bool := true`, once, in `namespace PolicySubmission`. Another form gives `R:sliced-form`.
- **RULE-088** You can declare `slicedAdd` in `namespace PTPPolicySubmission` and in `namespace TreePolicySubmission`, in the form of RULE-087. A PhaseTripleProduct file takes no other option with it: not `.catalyticB2` (`R:sliced-ptp`) and not a leaf (`R:sliced-leaf`). A tree takes only the readout or a QFT design with it. The ids are `R:sliced-ptp`, `R:sliced-tree`, and the ids of Table 11.
- **RULE-089** Do not declare `slicedAdd` twice. The id is `R:sliced-twice`.
- **RULE-090** Declare the semiclassical readout only as `def submittedDesign : Shor.SubmissionDesign := { readout := .semiclassical }`, or in its `where` form.
- **RULE-091** Do not declare the semiclassical readout in a PhaseTripleProduct file. The refusal text is `readout qualification only supports PhaseProduct`.
- **RULE-092** Do not declare `submittedFullRunDesign` in a PhaseTripleProduct file. This includes the default `.reference`.
- **RULE-093** Do not declare `submittedComparator` in a PhaseTripleProduct file. This includes the default `.scratch`.
- **RULE-094** Do not declare `submittedAqftDriver`, `submittedHybridApproxCT`, `submittedScaledCatalyticRoute`, or `submittedHybridStep3` in a PhaseTripleProduct file. This includes their defaults. A PhaseTripleProduct file can declare `submittedPhaseLeaf := .rotations .m`, with `.m` a method of Table 7. A `.uniform` or `.cma` leaf there gives `R:leaf-ptp`. The explicit default `.rotations .rossSelinger` is the same as no declaration.
- **RULE-095** A PhaseTripleProduct file can declare `submittedPrimitive := .catalyticB2`, and no other primitive. The full-board primitive is also for a PhaseProduct file or a tree.
- **RULE-096** A `submittedFullRunDesign` is priced beside the semiclassical readout (declare it in the same file) and beside the coherent readout (omit `submittedDesign`, or declare `readout := .coherent`). RULE-097 and RULE-098 give the forms of the coherent readout.
- **RULE-097** Beside the coherent readout, a design sets the `exponent` family, or sets a synthesis method (RULE-098). With the `exponent` family you can also set the `data`, `work` and `scratch` families (not `scratch` with the HRS comparator), and the `comparator` family with the HRS comparator. Beside the HRS comparator the `data`, `work` and `comparator` families need the `exponent` family in the same design. A design of QFT families alone, with no `exponent` family and no method, is refused.
- **RULE-098** Beside the coherent readout, set a synthesis method with `synthesis`, `dataRotations`, `workRotations`, `exponentRotations`, `step1`, `step2`, `step4`, and `step5`, and with the HRS comparator also `comparatorRotations`. Beside the coherent readout and the HRS comparator, do not set the `scratch` family, `scratchRotations`, or a catalytic step.
- **RULE-099** Set in `submittedFullRunDesign` only the fields of Table 8. Any other field gives a refusal.
- **RULE-100** Write `submittedFullRunDesign` as one structure literal. Do not copy another record with `with`.
- **RULE-101** Do not name the `exponent` family in the same file as the semiclassical readout.
- **RULE-102** Do not set `exponentRotations` beside the semiclassical readout. Beside the coherent readout it is a site of a synthesis method (RULE-098).
- **RULE-103** Write a synthesis method as `<family>Rotations := some .m` for `data`, `work`, and `scratch`. Write `synthesis := some .m` for all sites. Write `stepN := some .m` for a step.
- **RULE-104** With the HRS comparator, `comparator` is a family for `comparatorRotations`. Do not set `scratchRotations` there.
- **RULE-105** A step takes `some (.catalytic ⟨...⟩)`, `some .m`, or `some .rossSelinger`. `step2` and `step4` also take `some .selectiveKick` (RULE-250). The gate refuses `selectiveKick` on `step1` and `step5` by name.
- **RULE-106** Add `import ForShor.ShorVerification.Framework.FullRunDesign` when you declare `submittedFullRunDesign`. The gate accepts this import when the file declares `submittedFullRunDesign` or `submittedPhaseLeaf`.
- **RULE-107** Add the allowances of the QFT families and of the catalytic steps. Keep the sum below 5e-3. At δ = 0.01 the synthesis pool is half of δ.
- **RULE-108** Set the allowance of a catalytic step. The pricer selects the register width `W` from 32 to 64 qubits. It refuses an allowance with no width, or with the cheapest width at 32 or 64.
- **RULE-109** Advice: run `suggest_phase_allowance.py` to find allowances for catalytic steps and approximate QFT families.
- **RULE-110** Do not set a catalytic `step4` in the same file as the HRS comparator. The refusal text contains `sets a catalytic phase-product step`. A catalytic `step1`, `step2`, or `step5` is priced beside the HRS comparator and the semiclassical readout.
- **RULE-111** Do not set a catalytic step and a synthesis method in one design beside the coherent readout, or beside a rotations leaf or a `.cma` leaf. Beside the semiclassical readout the two are priced together.
- **RULE-112** Do not set a catalytic step in the same file as `submittedAqftDriver`. The id is `R:aqft-catalytic-step`.
- **RULE-113** A catalytic step in the same file as `submittedPrimitive := .catalyticB2` or the `.uniform` leaf is a full-run design: beside `.catalyticB2` it names an entry that carries `.catalyticB2` too (RULE-027, `R:pp-input-kind`). `.adaptiveB3` beside a catalytic step is refused at the verifier's ForShor pin (`R:catalytic-step-primitive`, Lean's `Shor.OptIn.catalyticStepPrimitive`). A primitive beside a catalytic step and the HRS comparator is refused by name (`R:cmp-catalytic-step`), and beside a catalytic step and an approximating `submittedAqftDriver` too (`R:aqft-catalytic-step`).
- **RULE-114** A synthesis method on `step4` in a file with the HRS comparator names the hybrid's own Step 4 products. A catalytic `step4` there is refused (RULE-110).
- **RULE-115** Do not set a synthesis method in the same file as `submittedAqftDriver`. If the file declares the HRS comparator, this rule does not apply. The id is `R:aqft-synthesis`.
- **RULE-116** Do not set an approximate QFT choice on a family that the HRS comparator cuts with `submittedHybridApproxCT`. The id is `R:cmp-approx-stacked`. An exact catalytic choice on such a family is priced: the cut governs the members that it cuts, and the choice governs the others.
- **RULE-117** An approximate QFT choice on the `comparator` family is priced with the catalytic backend beside the route `.inPlaceMultiply`, the default. It is refused beside another route, and with another backend. The id is `R:cmp-approx-inside`.
- **RULE-118** Do not set the `scratch` role of `submittedAqftDriver` in the same file as the HRS comparator. The id is `R:aqft-hybrid-scratch`.
- **RULE-119** Do not set a driver role and a design family on the same transform. Do not set a driver role and a hybrid cut on the same slot. The id is `R:aqft-stacked`.
- **RULE-120** Do not set the `scratch` QFT family in the same file as the HRS comparator. The id is `R:cmp-scratch-family`.
- **RULE-121** Declare the HRS comparator only as `def submittedComparator : Shor.ComparatorChoice := .hrsPPHybrid`. The refusal text starts with `submittedComparator is not accepted as written`.
- **RULE-122** Add `import ForShor.ShorVerification.Framework.ComparatorChoice` when you declare a comparator selector. Do not add it in another file.
- **RULE-123** Use three selector forms only in the same file as the HRS comparator. They are: `submittedHybridApproxCT` with a cut, `submittedScaledCatalyticRoute` with a route other than `.inPlaceMultiply`, and `submittedHybridStep3 := .flagCarry`.
- **RULE-124** Write the cut literal of `submittedHybridApproxCT` with the slots of Table 9.
- **RULE-125** A route `.leafY`, `.extendedHalf`, or `.partialProductKicks` is priced with a catalytic `comparator` family in `submittedFullRunDesign`, and with no `comparator` family. With no family, or with the exact Ross-Selinger choice, the route builds the `a = -M` member alone and the other four members stay as they are. A synthesis method on that `comparator` family is refused.
- **RULE-126** Declare `submittedAqftDriver` only as one literal that sets `work`, `dataCarry`, or `scratch` to `.exact`, `.classic m`, `.directCT t`, or `.arithmeticCT t`. Here `m` and `t` are whole numbers.
- **RULE-127** Add `import ForShor.ShorVerification.Framework.AqftDriver` when you declare `submittedAqftDriver`. Do not add it in another file.
- **RULE-128** Declare `submittedPrimitive` only as `.rossSelinger` (the default), `.catalyticB2` or `.adaptiveB3`, in the form `def submittedPrimitive : Shor.PrimitiveSynthesis := .catalyticB2`.
- **RULE-129** `.adaptiveB3` ranks on the PhaseProduct and PhaseTripleProduct boards and on the full order-finding board: on the reference run it probes every phase-product-leaf rotation that `.catalyticB2` would kick, and with `def submittedOverflow : Shor.OverflowMode := .shave` it is the AF-B3 kick form. Its T is an expected count and the result says so. The atlas certifies each probe site to 1/225000000000, and the run's sites must fit in what the rotation pool (δ/2) leaves after the other claims. A run with more sites than that prints `R:kick-b3-atlas` with the site count and the most the atlas certifies. At the verifier's ForShor pin a `Policy.lean` file may not set `.adaptiveB3` beside a full-run design (`R:exclusive`), the HRS comparator (`R:comparator-exclusive`), a catalytic step (`R:catalytic-step-primitive`), a global synthesis method (`R:primitive-global-synthesis`) or an approximating `submittedAqftDriver` (`R:aqft-exclusive`), nor beside `.shave` on the PhaseTripleProduct board (`R:shave-primitive`). Each refusal prints the pinned ForShor's own message.
- **RULE-130** `submittedPrimitive := .catalyticB2` beside `submittedAqftDriver` is priced on the semiclassical reference run (`.adaptiveB3` beside an approximating driver is refused at the verifier's ForShor pin, `R:aqft-exclusive`): the driver rebuilds its families' transforms and the primitive takes every other phase site. The driver is a design beside the primitive: the file names an entry that carries the same primitive (RULE-027, `R:pp-input-kind`). On the coherent run, beside a full-run QFT design or beside a synthesis method the pair is refused by name (`R:exclusive`, `R:aqft-synthesis`).
- **RULE-131** Declare `submittedPhaseLeaf` only in a form of Table 10. The refusal text starts with `submittedPhaseLeaf is not accepted as written`.
- **RULE-132** Add `import ForShor.ShorVerification.Framework.PhaseLeaf` when you declare `submittedPhaseLeaf`.
- **RULE-133** Name a method for the wide leaves of `.cma` only with `(some k)`. The id is `R:leaf-rest`.
- **RULE-134** Do not write `(some 0)` in a `.cma` leaf. The id is `R:leaf-max-leaf-bits`.
- **RULE-135** Declare no leaf other than the default in the same file as `submittedPrimitive := .catalyticB2`. The id is `R:leaf-twice`.
- **RULE-136** Do not use a multiplier topology, a profile, or a `selectiveKick` step in `submittedFullRunDesign`. This applies when the file declares a rotations leaf, a `.cma` leaf or the `.signedProduct` leaf. The id is `R:leaf-design`.
- **RULE-137** Beside the HRS comparator and a rotations leaf or a `.cma` leaf, set `step4` only to a synthesis method. It names the Step 4 products of the hybrid. A catalytic `step4` is refused (RULE-110).
- **RULE-138** Do not declare a `.uniform` leaf or a `.cma` leaf in the same file as an approximating `submittedAqftDriver`. The id is `R:leaf-aqft`.
- **RULE-139** Do not declare a rotations leaf other than the default in the same file as an approximating `submittedAqftDriver`. If the file declares the HRS comparator, this rule does not apply. The id is `R:leaf-aqft`.
- **RULE-140** Do not set an explicit `stepN := some .rossSelinger` in the same file as `.catalyticB2` or the `.uniform` leaf. The id is `R:primitive-default-step`. A synthesis method (`synthesis`, a family's rotations, or a step's method) is a design, and a design beside `.catalyticB2` or the `.uniform` leaf names an entry that carries `.catalyticB2` too (RULE-027, `R:pp-input-kind`).
- **RULE-141** A full-run design and a leaf are priced together on the coherent readout and on the semiclassical readout, in the forms that the readout offers. On the coherent readout these are the forms of RULE-097 and RULE-098. The id `R:semiclassical` is for a readout that the check does not read. Omit `submittedDesign` for the coherent readout, or declare `readout := .semiclassical` as the template does.
- **RULE-142** Keep the ceiling of a `.cma` leaf below 5e-3. The id is `R:cma-budget`.
- **RULE-143** The pricer selects the register width `W` of a `.cma` leaf from 4 to 64. It refuses a cheapest width at the upper end of the range with `R:cma-grid-edge`. Change the ceiling.
- **RULE-144** The harness can refuse a leaf for other reasons. Look up the id in Table 15.
- **RULE-145** Price a design option at δ = 0.01 only. The harness does this for a design, the HRS comparator, a rotations leaf, and a `.cma` leaf.
- **RULE-146** Keep every allowance of the HRS comparator inside the rotation pool of δ = 0.01. The id is `R:budget`.
- **RULE-147** Build and check the file that you submit. Make sure that the compiled design is the same as the declared design.
- **RULE-148** Do not offer a local-only option as a way to score. A standalone primitive runs locally and does not publish.

**Table 6. Selectors, types, and shipped forms**

| Selector | Type | Default form | Other accepted forms | Default form accepted in | Other forms accepted in |
|---|---|---|---|---|---|
| `submittedDesign` | `Shor.SubmissionDesign` | `{ readout := .coherent }` | `{ readout := .semiclassical }`. Each of these forms has a `where` form that the gate accepts. | All three namespaces | `PolicySubmission`, `TreePolicySubmission` |
| `submittedPrimitive` | `Shor.PrimitiveSynthesis` | `.rossSelinger` | `.catalyticB2` | All three namespaces | `PolicySubmission`, `TreePolicySubmission` |
| `submittedFullRunDesign` | `Shor.FullRunDesign` | `.reference` | One structure literal (Table 8) | `PolicySubmission`, `TreePolicySubmission` | `PolicySubmission`, `TreePolicySubmission` |
| `submittedComparator` | `Shor.ComparatorChoice` | `.scratch` | `.hrsPPHybrid` | `PolicySubmission`, `TreePolicySubmission` | `PolicySubmission`, `TreePolicySubmission` |
| `submittedHybridApproxCT` | `Shor.HybridApproxCT` | `{}` | A cut literal of Table 9, with the HRS comparator | `PolicySubmission`, `TreePolicySubmission` | `PolicySubmission`, `TreePolicySubmission` |
| `submittedScaledCatalyticRoute` | `Shor.ScaledCatalyticRoute` | `.inPlaceMultiply` | `.leafY`, `.extendedHalf`, or `.partialProductKicks`. Needs the HRS comparator. RULE-125 says what the route builds with and without a catalytic `comparator` family. | `PolicySubmission`, `TreePolicySubmission` | `PolicySubmission`, `TreePolicySubmission` |
| `submittedHybridStep3` | `Shor.HybridStep3` | `.borrowedHelper` | `.flagCarry`, with the HRS comparator | `PolicySubmission`, `TreePolicySubmission` | `PolicySubmission`, `TreePolicySubmission` |
| `submittedAqftDriver` | `Shor.AqftDriver` | `{ }` | One literal of the roles `work`, `dataCarry`, `scratch` | `PolicySubmission`, `TreePolicySubmission` | `PolicySubmission`, `TreePolicySubmission` |
| `submittedPhaseLeaf` | `Shor.PhaseLeaf` | `.rotations .rossSelinger` | A form of Table 10 | `PolicySubmission`, `TreePolicySubmission` | `PolicySubmission`, `TreePolicySubmission` |
| `slicedAdd` | `Bool` | None in the gate. `starter.py template` writes the line in a PhaseProduct file. | `def slicedAdd : Bool := true`. Only that form. | Not applicable | `PolicySubmission`, `PTPPolicySubmission`, `TreePolicySubmission` |
| `submittedOverflow` | `Shor.OverflowMode` | `.grow` | `.shave` (ancilla-free lowering; Table 15 `R:shave-*`) | All three namespaces | All three namespaces |
| `phaseProductEntry` | `String` | None (omit for a PhaseProduct submission) | `"<40-hex submission id>"` (required for an order-finding design, RULE-027; Table 15 `R:pp-input-*`) | Not applicable | `PolicySubmission`, `TreePolicySubmission` |

**Table 7. Synthesis methods**

| Method name | How the harness prices a rotation |
|---|---|
| `.rossSelinger` | The mean of the Ross-Selinger method: `3.075*log2(1/ε) + 0.86` T. This is the default. |
| `.fallback` | The mean T of a controlled fallback word, at the tolerance of the run. |
| `.mixedFallback` | The mean T of the KLMPP 2023 mixture. The run draws the mixture again at every site on every shot. |
| `.direct` | The measured mean T per angle from the pinned table, at the upper 95 percent. |

**Table 8. Fields of `submittedFullRunDesign`**

| Field | Value | Condition |
|---|---|---|
| `data`, `work`, `scratch` | A QFT family choice, as in `SUBMISSION_FORMAT.md` | The semiclassical readout. Not `scratch` with the HRS comparator. |
| `exponent` | A QFT family choice | The coherent readout only (RULE-097). |
| `comparator` | An exact catalytic choice for a QFT family | The HRS comparator only. |
| `dataRotations`, `workRotations`, `scratchRotations` | `some .m` | The semiclassical readout, or the coherent readout (RULE-098). Not `scratchRotations` with the HRS comparator. |
| `exponentRotations` | `some .m` | The coherent readout only (RULE-098). |
| `comparatorRotations` | `some .m` | The HRS comparator only. |
| `synthesis` | `some .m`, for all sites | The semiclassical readout, or the coherent readout. |
| `step1`, `step2`, `step4`, `step5` | `some (.catalytic ⟨...⟩)`, `some .m`, or `some .rossSelinger`; on `step2` and `step4` also `some .selectiveKick` (RULE-250) | No catalytic step with the HRS comparator. No `step4` method with the HRS comparator. No `selectiveKick` with the HRS comparator or a QFT family. |

**Table 9. Cut slots of `submittedHybridApproxCT`**

| Slots | Values |
|---|---|
| `t1`, `t2`, `t5` | `none`, `some (.truncated t)`, `some (.leadingBit t)`, or `some (.classic m)` |
| `wide`, `carry`, `accum`, `low` | `none` or `some t` |

**Table 10. Forms of `submittedPhaseLeaf`**

| Value after `def submittedPhaseLeaf : Shor.PhaseLeaf :=` | Meaning |
|---|---|
| `.rotations .m` | A rotations leaf with the method `.m` of Table 7. `.rossSelinger` is the default. |
| `.uniform` | The uniform leaf. It is the same leaf as `.catalyticB2`. |
| `.cma ⟨u, s, by decide, by decide, by decide⟩` | A `.cma` leaf with the ceiling `u` times 10 to the power of minus `s`. Here `u` and `s` are whole numbers. |
| `.cma ⟨...⟩ (some k)` or `.cma ⟨...⟩ none`, with an optional method after it | `k` is `maxLeafBits`. The optional method is the rest method for the leaves wider than `k`. It needs `(some k)`. |
| `.signedProduct` | The signed-product leaf. The leaf products of the run use signed-product arithmetic. It takes no argument. |

**Table 11. Options that the gate refuses with the `slicedAdd` line**

| Option in the same file | Id |
|---|---|
| The HRS comparator, in a tree | `R:sliced-hybrid` |
| `submittedAqftDriver`, in a tree | `R:sliced-aqft` |
| `submittedPrimitive` other than `.catalyticB2` or `.adaptiveB3` | `R:sliced-primitive` |
| `.catalyticB2`, in a tree | `R:sliced-full-primitive` |
| A synthesis method | `R:sliced-synthesis` |
| A catalytic step | `R:sliced-phase-step` |
| A leaf other than the default | `R:sliced-leaf` |
| A `selectiveKick` step | `R:sliced-kick` |

## F. Time, memory, and size limits

Table 12 lists each limit. The rules in this section tell you what to do about the limits that you control.

- **RULE-149** Keep the file size and the number of `@[` openers inside the limits of Table 12. The source gate refuses the file before Lean builds it.
- **RULE-150** Keep the band count and `k` inside the limits of Table 12. The harness tests them after Lean builds the file, so check them first.
- **RULE-151** Run at most two Lean processes at the same time on your machine. On your machine, a band checker waits up to 300 seconds for a free slot. Then it stops with a time limit stop.
- **RULE-152** Give a long local run a stage limit and a memory cap. Set `TMPDIR` to a directory that you control.
- **RULE-153** Advice: start with a policy of `k` up to 6 and a few bands.
- **RULE-154** A first band of `k` = 8 needs 2.4 hours in the report stage of a PhaseProduct policy check. In a PhaseTripleProduct policy check, the report stage does not finish in 12 hours at that `k`. `--fast` skips the report stage in both checkers. The kernel certificate that follows needs 10 to 25 seconds. The hosted check and `./forshor check` skip the report stage.
- **RULE-155** Keep a tables file at 2,000,000 bytes or less. These limits apply to local pricing only.
- **RULE-156** Put at most 8 policies in a tables file.
- **RULE-157** Use a policy name of at most 200 characters.

**Table 12. Limits**

| Limit | Value |
|---|---|
| `Policy.lean` size | 1,000,000 bytes |
| `summary.tex` size | 102,400 bytes |
| Bands in one policy, tested after the build | 1 to 256 |
| `k` of one band, tested after the build | 2 to 8 |
| `@[` openers in one file, counted on the raw text | At most 32 |
| Hosted checks active for one account | 1 |
| Hosted checks in a rolling hour | 6 |
| Hosted checks in a rolling day | 20 |
| Hosted check job, all stages together | 90 minutes |
| Lean time of a band policy, for each stage | 2400 seconds. It is less when the job deadline is closer. |
| Lean time of a tree, for all Lean stages together | 2400 seconds |
| Mirror replay, all stages together | 600 seconds |
| Memory of one mirror replay stage | 12 GiB |
| Wait for a free Lean slot | 300 seconds by default |
| Publication job | 40 minutes |
| Tables file, local pricing | 2,000,000 bytes, 8 policies, 200 characters in a name |

## G. Pricing conventions

The boards price at fixed conventions. Do not state a number that contradicts them.

- **RULE-158** Use the failure budget δ = 0.01 only. Do not select another δ for a number that you report.
- **RULE-159** Price a rotation at `3.075*log2(1/ε) + 0.86` T. This is the mean of the Ross-Selinger method. Use ε = 0.5 δ / R for R rotations.
- **RULE-160** A synthesis method prices a rotation with its own rule. Table 7 lists the methods.
- **RULE-161** Never price a rotation at a flat 11 T.
- **RULE-162** Do not replace the engine or Qualtran in the starter pack. Do not run `pip install qualtran`.
- **RULE-163** A local price can be different from the board price. The board price is the price that counts.
- **RULE-164** Say the trust words of Table 13 exactly. Do not make them stronger.
- **RULE-165** A leaf can change the qubit count. Say that Lean proves the peak of the PhaseProduct board only if the leaf keeps the qubit count. If you do not know, use the words of the row Any Q.

**Table 13. Trust words**

| Case | What you say. Words in code marks are exact. |
|---|---|
| Any T count | `T counted in Python (Qualtran), not proved in Lean.` |
| Any Q | `Q is the live-qubit peak, a formula over the policy's widths, not proved in Lean for this policy.` |
| Any Q, with fallback or mixed fallback | Do not count the measured ancilla of the method in a Q that you call proved. |
| A PhaseProduct policy that passed the policy check | `Policy Lean-verified at exact widths` |
| A PhaseTripleProduct policy that passed the harness | `Policy Lean-verified at exact widths (PhaseTripleProduct harness, ForShor's Shor.PTP)` |
| A PhaseTripleProduct policy that passed the harness and has a leaf, `.catalyticB2`, or a sliced adder | `Policy Lean-verified at exact widths (PhaseTripleProduct harness, ForShor's Shor.PTP)` Then say that the row's Q is the PhaseTripleProduct board's Q plus any extra qubits the option adds (none for the sliced adder), a priced count, and that the option's T is counted in Python (Qualtran), not proved in Lean. |
| A full run that passed the ForShor check | `ForShor policy-verified` |
| A QFT design | `ForShor attests the declared design; its approximate or catalysed QFTs are priced, not proved in Lean.` |
| A catalytic step | `ForShor attests the declared design; the catalytic steps' T, widths and error bounds are priced, not proved in Lean.` |
| A synthesis method | `An expected T, priced, not proved in Lean.` |
| Mixed fallback, in addition | `It assumes a fresh, independent random draw at every rotation on every shot.` |
| A tree that passed `./forshor check`, has no sliced adder, and has none of the parts of the next two rows | `Tree Lean-verified: the lowered circuit is the signed phase product at every width. Its PhaseProduct-board live-qubit peak at n = 2048 is proved, and so is the live-qubit peak of the plain balanced order-finding circuit through the tree.` |
| A tree that passed `./forshor check`, has no sliced adder, and has a readout, a QFT design, catalytic steps, the HRS comparator, `submittedAqftDriver`, or a synthesis method | `Tree Lean-verified: the lowered circuit is the signed phase product at every width. Its PhaseProduct-board live-qubit peak at n = 2048 is proved.` Then say that the harness evaluates the full-board Q and does not prove it. |
| A tree that passed `./forshor check` and has a leaf other than the default of Table 10 | Say that the harness evaluates the full-board Q and does not prove it. For the PhaseProduct-board peak, follow RULE-165. |
| A tree with `.catalyticB2` or a `.uniform` leaf | Do not say that Lean proves any Q of the tree. Use the words of the row Any Q. |
| A tree policy with a sliced adder | Say that the tree's Q is a priced count (the PhaseProduct board's priced Q), not proved in Lean, and not a kernel-checked number; the tree's T is counted in Python (Qualtran). |

## H. Messages and what to do

Table 14 lists the messages of the harness. A local message comes from `./forshor check`. A hosted message comes from the pull request comment or from `./forshor status`.

- **RULE-166** Find the class of a message from its first words. A local error message of `./forshor` has `ForShor: ` before them. Do not use the detail text. Find the words in Table 14.
- **RULE-167** In a hosted check, a refusal by the source gate shows after `Rejected: submission not accepted (policy-source):`. In `./forshor check`, it shows after `ForShor: <python> <path>/policy_source.py failed.` Both start with `Policy.lean line N:` or with a selector name.
- **RULE-168** A message can contain an `R:` id. Find the id in Table 15. The table gives the meaning and the fix.
- **RULE-169** Copy the message of the harness without changes. Name the class of the message.
- **RULE-170** After a refusal, change the policy or the file. Run `./forshor check` again.
- **RULE-171** Do not run a refused file again before you change it. The result is the same.
- **RULE-172** To start another hosted check after a change, run `./forshor submit`. It pushes a commit to the same pull request.
- **RULE-173** To start another hosted check on the same open pull request with no change to the file, run `git commit --allow-empty -m "Run the check again"`. Then run `./forshor submit`. This works only when `Policy.lean` has a change from `main`. The check uses quota.
- **RULE-174** `./forshor submit` stops with `No changes to submit. Edit Policy.lean first.` when the checkout has no change from `main` and `./forshor` has no record of a submission. If it has a record, it watches that submission.
- **RULE-175** After a local limit stop, run `./forshor check` again without `--hosted-limits`.
- **RULE-176** After a hosted limit stop, do not change the policy because of the message. Ask a maintainer to run the check again, or start another check.
- **RULE-177** After a second limit stop with the same message, tell the human. Give the message.
- **RULE-178** After a tool stop, change nothing in the policy. Start another check, or ask a maintainer to run the check again.
- **RULE-179** After a second tool stop with the same message, tell the human to open an issue in `zapatacomputing/forshor-submissions`. Give the message.
- **RULE-180** After a deterministic stop, do not run the same submission again. Another run changes nothing and uses quota.
- **RULE-181** After a deterministic stop, change the policy only when the detail says what to change. If it does not, tell the human to report the stop in an issue.
- **RULE-182** A stop is not a refusal. A stop is not a pass.
- **RULE-183** After `Waiting for a maintainer to approve the run`, change nothing. The CLI prints `Waiting for a maintainer to approve the GitHub Actions run.` A maintainer approves the run. After one day, tell the human to open an issue.
- **RULE-184** After `Verification out of date`, open a new submission pull request from the current `main`. Neither a re-run nor a new commit on the old pull request clears a stale base, because both keep its original base.
- **RULE-185** After `Publication refused`, read the reason. If it names the policy, such as its error budget or format, change the policy and push another commit (or open a new submission pull request from the current `main` if the base moved). If it names the platform, change nothing.
- **RULE-186** After `Publication could not complete`, change nothing and do not run Lean again. A maintainer runs the publisher again.
- **RULE-187** After `Not published: you already submitted this policy`, do not submit the same policy again. The CLI prints `Not published: you already submitted this exact policy`.
- **RULE-188** After `Not published: this policy is already published`, do not submit the same policy again.
- **RULE-189** After `Verification passed`, follow the check `Estimate resources with Qualtran and publish results`. A pass of the proof check is not a publication.
- **RULE-190** After `Submission accepted and published`, tell the human. The pull request is closed without merging. Use another pull request for the next policy.
- **RULE-191** After `Superseded submission`, wait for the checks of the newest commit. Do not act on the old result.
- **RULE-192** After `Publication reporting needs recovery`, change nothing and do not run Lean again. A maintainer runs the publisher again.
- **RULE-193** After `Not run: verification did not pass`, read the verification comment of the pull request. Follow that message.
- **RULE-194** After `Local verification passed.`, tell the human. A local pass does not use quota, does not publish, and does not give a rank.

**Table 14. Messages**

| The message starts with | Where | Class | What you do |
|---|---|---|---|
| `Local verification passed.` | Local | Pass of the local check | Tell the human. Do not submit until the human asks. |
| `Queued` | Hosted | Waiting | Wait. |
| `Verifying` | Hosted | Waiting | Wait. |
| `Verification passed` | Hosted | Pass of the proof check | Watch the publication check. It can fail. |
| `Waiting for a maintainer to approve the run` | Hosted. The CLI prints `Waiting for a maintainer to approve the GitHub Actions run.` | Waiting. It is not a verdict. | Change nothing. After one day, tell the human to open an issue. |
| `Rejected: proof check failed` | Local and hosted | Refusal | Read the failed stage. Change the policy. Run `./forshor check`. |
| `Rejected: submission not accepted` | Local and hosted | Refusal. This includes a refusal by the source gate in a hosted check. | Read the detail. Change the file. Run `./forshor check`. |
| `ForShor: <python> <path>/policy_source.py failed.` and then the text of the gate | Local | Refusal. The source gate did not accept the file. This is the local form of the hosted gate and encoding refusals. | Read the text. Change the file. Run `./forshor check`. |
| `Rejected:` and then the text of a Python error, for example `'utf-8' codec can't decode byte` | Hosted | Refusal. The verifier did not accept a part of the file. | Read the text. Change the file. Run `./forshor check`. |
| `Stopped: memory limit reached.` | Local and hosted | Limit stop | Do not rewrite the policy. See the rules of section H. |
| `Stopped: time limit reached.` | Local and hosted | Limit stop | Do not rewrite the policy. See the rules of section H. |
| `Verification could not complete (not a verdict on your policy)` | Local and hosted | Tool stop | Change nothing. Start another check. After a second stop, tell the human to open an issue. |
| `Verification could not complete (not a verdict on your policy): a time or resource limit was reached` | Local and hosted | Limit stop | Do not rewrite the policy. See the rules of section H. |
| `Verification stopped (deterministic)` | Local and hosted | Deterministic stop | Do not run it again unchanged. Change the policy only if the detail says so. |
| `Not started: submission limit reached` | Hosted | Quota. It is not a verdict. | Wait. Do not open another account. |
| `Not started: the admission check did not finish` | Hosted | Platform fault. It is not a verdict. | Change nothing. Start another check. |
| `Publication refused` | Hosted | Publisher refusal. It is not a verdict on the proofs. | Read the reason. Change the policy if the reason names it. |
| `Publication could not complete` | Hosted | Publication stop. It is not a verdict. | Change nothing. A maintainer runs the publisher again. |
| `Verification out of date` | Hosted | Stale base. It is not a verdict. | Open a new submission pull request from the current `main`. |
| `Not published: you already submitted this policy` | Hosted. The CLI prints `Not published: you already submitted this exact policy`. | Repeat of the same account | Do not submit the same policy again. |
| `Not published: this policy is already published` | Hosted. The CLI prints `Not published: this exact policy is already published`. | Repeat of another account | Do not submit the same policy again. |
| `Submission accepted and published` | Hosted | Pass of the publication | Tell the human. The pull request is closed without merging. Use another pull request for the next policy. |
| `Superseded submission` | Hosted | Stale result. It is not a verdict. | Wait for the checks of the newest commit. Do not act on the old result. |
| `Publication reporting needs recovery` | Hosted | Publication stop. It is not a verdict. | Change nothing and do not run Lean again. A maintainer runs the publisher again. |
| `Not run: verification did not pass` | Hosted | Skipped check. It is not a verdict. | Read the verification comment of the pull request. Follow that message. |

**Table 15. Refusal ids**

| Id | Meaning | Fix |
|---|---|---|
| `R:aqft-budget` | The driver allowance and the design allowances leave no synthesis budget in the pool. | Lower the allowances. |
| `R:aqft-catalytic-step` | A catalytic step and `submittedAqftDriver` are in one file. | Remove the step or the driver. |
| `R:aqft-census` | The harness cross-check of its own record failed. The rotation count of the driver does not match the engine. | Change nothing. Report the message to the maintainers. |
| `R:aqft-design` | The harness does not price the QFT design in a file with a driver. | Read the detail. Change the design or remove the driver. |
| `R:aqft-epoch` | The driver rule is for another engine model. | Change nothing. Report the message to the maintainers. |
| `R:aqft-format` | The driver record has a wrong format. | Change nothing. Report the message to the maintainers. |
| `R:aqft-hybrid-scratch` | A file sets the `scratch` role of the driver and declares the HRS comparator. | Remove the `scratch` role. |
| `R:aqft-parameter` | A driver parameter is not a whole number of 1 or more. | Use a whole number of 1 or more. |
| `R:aqft-qubits` | The harness cross-check of its own record failed. The qubit count of the driver does not close. | Change nothing. Report the message to the maintainers. |
| `R:aqft-reference` | The driver rule needs the current exact reference price. | Change nothing. Report the message to the maintainers. |
| `R:aqft-stacked` | A driver role and a design family, or a driver role and a hybrid cut, are on one transform. | Use one of them for each transform. |
| `R:aqft-exclusive` | `.adaptiveB3` and an approximating `submittedAqftDriver` are in one file (RULE-130). The verifier's ForShor pin refuses the pair. | Use `.catalyticB2`, or remove one of them. |
| `R:aqft-synthesis` | A synthesis method and `submittedAqftDriver` are in one file without the HRS comparator. | Remove one of them, or declare the HRS comparator. |
| `R:b2-preparation` | The tool that prepares the catalyst of `.catalyticB2` failed. | Change nothing. Report the message to the maintainers. |
| `R:b2-preparation-unpriced` | The tool that prepares the catalyst of `.catalyticB2` is not on the checker. | Change nothing. Report the message to the maintainers. |
| `R:budget` | An allowance is outside the rotation pool of δ = 0.01. | Lower the allowances. Keep their sum below 5e-3. |
| `R:catalyst` | The catalyst register of a catalytic family has a size that the pricer does not accept. | Change the allowance of that family. |
| `R:catalytic-step-primitive` | A catalytic step and a `submittedPrimitive` the steps composition does not price are in one file, or a catalytic step and `.adaptiveB3`, which the verifier's ForShor pin refuses (RULE-113). | Remove one of them. |
| `R:cma-allowance` | The ceiling of a `.cma` leaf admits no register width. | Change the ceiling. |
| `R:cma-budget` | The ceiling of a `.cma` leaf is outside the range from 0 to the pool. | Use a ceiling below 5e-3. |
| `R:cma-catalyst` | The catalyst of the chosen width of a `.cma` leaf is not valid. | Change the ceiling. |
| `R:cma-ceiling` | The ceiling of a `.cma` leaf has no form `<units>e-<scale>`, or it is outside the range from 0 to 1. | Write the ceiling as `<units>e-<scale>`. |
| `R:cma-cutoff` | `maxLeafBits` of a `.cma` leaf is not a whole number of 1 or more. | Write `(some k)` with `k` of 1 or more. |
| `R:cma-grid-edge` | The cheapest width or guard of a `.cma` leaf is at an end of the grid. | Change the ceiling. |
| `R:cma-inputs` | The `.cma` pricer got an input that is not valid. | Change nothing. Report the message to the maintainers. |
| `R:cma-ledger` | The error ledger of a `.cma` leaf does not close. | Change the ceiling. If the message comes again, report it to the maintainers. |
| `R:cma-no-catalytic-shape` | `maxLeafBits` leaves no catalytic leaf shape. | Use a larger `maxLeafBits`. |
| `R:cma-rest` | The method for the wide leaves is not a method of Table 7, or it has no `maxLeafBits`. | Use a method of Table 7 with `(some k)`. |
| `R:cmp-approx-inside` | An approximate QFT choice is on the `comparator` family, beside a route other than `.inPlaceMultiply` or with a backend other than catalytic. | Use an exact catalytic choice, or an approximate catalytic choice beside `.inPlaceMultiply`. |
| `R:cmp-approx-stacked` | A QFT choice and a hybrid cut are on the same family. | Remove the QFT choice or the cut. |
| `R:cmp-catalytic-step` | A catalytic step is in a file with the HRS comparator. | Remove the step. |
| `R:cmp-multiplier` | The HRS comparator is in a file with a multiplier profile. | Remove the profile. |
| `R:cmp-route-without-catalytic` | A route other than `.inPlaceMultiply` is declared with a `comparator` design that the harness cannot price beside it. | Set an exact catalytic `comparator` family or no `comparator` family, or use `.inPlaceMultiply`. |
| `R:cmp-scaled-route` | The harness does not accept the route of the `a = -M` member. | Use `.inPlaceMultiply`, `.leafY`, `.extendedHalf`, or `.partialProductKicks`. |
| `R:cmp-scratch-family` | The `scratch` QFT family is in a file with the HRS comparator. | Remove the `scratch` family. |
| `R:cmp-selective-kick` | A `selectiveKick` step is in a file with the HRS comparator. | Remove `selectiveKick`, or remove the HRS comparator. |
| `R:cmp-step4-method` | A catalytic step is on `step4` in a file with the HRS comparator. | Remove the step. Use a method on `step4`, or a step on `step1`, `step2`, or `step5`. |
| `R:comparator-catalytic-step` | A catalytic `step4` is in a file with the HRS comparator. The verifier's ForShor pin refuses the pair. | Remove the catalytic `step4`, or keep the scratch comparator. |
| `R:comparator-exclusive` | `.adaptiveB3` is in a file with the HRS comparator (RULE-129). The verifier's ForShor pin refuses the pair. | Use `.catalyticB2`, or remove one of them. |
| `R:delta` | The δ of the request is not a δ of the boards. | A file cannot set δ. Report the message to the maintainers. |
| `R:design-delta` | The harness prices a design at δ = 0.01 only. | A file cannot set δ. Report the message to the maintainers. |
| `R:epoch` | The comparator rule is for another engine model. | Change nothing. Report the message to the maintainers. |
| `R:exclusive` | A driver with a `submittedPrimitive` on a route that does not price the pair: the coherent run, a full-run QFT design beside both, or a primitive other than `.catalyticB2` and `.adaptiveB3` (RULE-130). Or `.adaptiveB3` beside a full-run design, which the verifier's ForShor pin refuses (RULE-129). | Remove one option, or declare the semiclassical readout. Beside a full-run design, use `.catalyticB2`. |
| `R:kick-b3-atlas` | `.adaptiveB3` on a full order-finding run with more probe sites than the atlas certifies within δ/2 (1/225000000000 per site, after the other claims). | Use `.catalyticB2`, or a policy with fewer phase-product-leaf rotations. |
| `R:exponent-measured` | A design names an `exponent` choice that the semiclassical readout does not accept. | Remove the `exponent` family. |
| `R:fallback-catalytic` | A synthesis method is on a catalytic family. | Remove the method from that family. |
| `R:fallback-catalytic-step` | A synthesis method and a catalytic step are in one design. | Remove one of them. |
| `R:fallback-census` | A family has no rotation for a method, or the rotation count does not match the engine. | If the detail names a family with no rotation, remove its method. If it does not, report it. |
| `R:fallback-exponent` | A synthesis method is on the `exponent` family. | Remove the method. |
| `R:fallback-family` | A synthesis method names a family with no rotation on this route, or no site has a method. | Name a family of the list in the detail. |
| `R:fallback-route` | The synthesis rule needs the current engine model or the measured run. | Change nothing. Report the message to the maintainers. |
| `R:fallback-value` | A name is not a synthesis method. | Use a method of Table 7. |
| `R:hybrid-approx-ct` | The harness does not allow a cut of `submittedHybridApproxCT`, or the block differs from the document. | Use the slots and values of Table 9. If the message comes again, report it. |
| `R:hybrid-balanced` | The harness cross-check of its own record failed. | Change nothing. Report the message to the maintainers. |
| `R:hybrid-census` | The harness cross-check of its own record failed. | Change nothing. Report the message to the maintainers. |
| `R:hybrid-comparator` | The harness cross-check of its own record failed. | Change nothing. Report the message to the maintainers. |
| `R:hybrid-convention` | The harness cross-check of its own record failed. | Change nothing. Report the message to the maintainers. |
| `R:hybrid-even-convention` | The harness cross-check of its own record failed. | Change nothing. Report the message to the maintainers. |
| `R:hybrid-ir` | The harness cross-check of its own record failed. | Change nothing. Report the message to the maintainers. |
| `R:hybrid-lowerer` | A hybrid block of a band policy has no lowerer record. | Change nothing. Report the message to the maintainers. |
| `R:hybrid-malformed` | The hybrid block has a wrong format. | Change nothing. Report the message to the maintainers. |
| `R:hybrid-policy` | The harness cross-check of its own record failed. | Change nothing. Report the message to the maintainers. |
| `R:hybrid-pools` | The harness cross-check of its own record failed. | Change nothing. Report the message to the maintainers. |
| `R:hybrid-provider` | The harness cross-check of its own record failed. | Change nothing. Report the message to the maintainers. |
| `R:hybrid-readout` | The harness cross-check of its own record failed. | Change nothing. Report the message to the maintainers. |
| `R:hybrid-retained` | The harness cross-check of its own record failed. | Change nothing. Report the message to the maintainers. |
| `R:hybrid-schema` | The harness cross-check of its own record failed. | Change nothing. Report the message to the maintainers. |
| `R:hybrid-selection` | The harness cross-check of its own record failed. | Change nothing. Report the message to the maintainers. |
| `R:hybrid-static` | The harness cross-check of its own record failed. | Change nothing. Report the message to the maintainers. |
| `R:hybrid-step3` | The harness does not know the Step 3 form of the hybrid. | Use `.borrowedHelper` or `.flagCarry`. |
| `R:hybrid-timeline` | The harness cross-check of its own record failed. | Change nothing. Report the message to the maintainers. |
| `R:kick-bits` | `maxGradientBits` of a `selectiveKick` is not a whole number from 4 to 32. | Write `maxGradientBits := b` with `b` from 4 to 32, or leave the record out (32). |
| `R:kick-census` | The harness cross-check of its own record failed. The census of the kicked leaves does not match the engine. | Change nothing. Report the message to the maintainers. |
| `R:kick-design` | A `selectiveKick` is in a file with the HRS comparator, a full-board primitive, a leaf, an approximating `submittedAqftDriver`, a QFT family, a catalytic step, or a multiplier topology. See RULE-254. | Remove the option, or remove the kick. |
| `R:kick-ledger` | The error ledger of a kick leaves no budget for the phase gradient. | Lower `maxGradientBits`, or remove the kick. |
| `R:kick-malformed` | The record of a `selectiveKick` has a wrong format. | Write `.selectiveKick` or `(.selectiveKick { maxGradientBits := b })`. |
| `R:kick-method` | A `selectiveKick` is in a file with a synthesis method on any site. | Remove the method, or remove the kick. |
| `R:kick-ptp` | A compiled PhaseTripleProduct document names a `selectiveKick`. | Remove the kick. |
| `R:kick-qubits` | The harness cross-check of its own record failed. The qubit charge does not match the live-qubit timeline. | Change nothing. Report the message to the maintainers. |
| `R:kick-route` | A `selectiveKick` is in a file that does not declare the semiclassical readout. | Declare the semiclassical readout (RULE-096), or remove the kick. |
| `R:kick-step` | A `selectiveKick` is on `step1` or `step5`. | Put it on `step2` or `step4`, or remove it. |
| `R:leaf-allowance` | The harness cross-check of its own record failed. The catalytic groups of a leaf have no positive count. | Change nothing. Report the message to the maintainers. |
| `R:leaf-aqft` | A leaf and an approximating `submittedAqftDriver` are in one file. | Remove the leaf or the driver. You can use a rotations leaf in a file with the HRS comparator. |
| `R:leaf-census` | The harness cross-check of its own record failed. The census of a leaf does not match the engine. | Change nothing. Report the message to the maintainers. |
| `R:leaf-cma` | The harness cross-check of its own record failed. A `.cma` census check failed. | Change nothing. Report the message to the maintainers. |
| `R:leaf-cma-census` | The harness cross-check of its own record failed. The twiddle walk of a `.cma` leaf is not the engine walk. | Change nothing. Report the message to the maintainers. |
| `R:leaf-cma-none` | `maxLeafBits` leaves no catalytic leaf in the run. | Declare the rest method as a rotations leaf, or use a larger `maxLeafBits`. |
| `R:leaf-default` | A Ross-Selinger rotations leaf is the default. The harness does not price it as a leaf. | Leave out the declaration. |
| `R:leaf-delta` | The harness prices a leaf at δ = 0.01 only. | A file cannot set δ. Report the message to the maintainers. |
| `R:leaf-design` | A rotations leaf, a `.cma` leaf or the `.signedProduct` leaf is in a file with a design part that the leaf refuses. See RULE-136 and RULE-137. | Remove that part of the design. |
| `R:leaf-exponent-method` | A leaf and a synthesis method on the `exponent` family are in one file. | Remove the method from `exponent`, or remove the leaf. |
| `R:leaf-full-pending` | The full board prices no leaf of this form. | Remove the leaf. |
| `R:leaf-malformed` | A leaf record has a wrong format. | Change nothing. Report the message to the maintainers. |
| `R:leaf-max-leaf-bits` | `maxLeafBits` of a `.cma` leaf is 0. | Write `(some k)` with `k` of 1 or more. |
| `R:leaf-no-site` | Other options set every site that the leaf prices. | Remove an option that sets those sites, or remove the leaf. |
| `R:leaf-ptp` | A `.uniform` or `.cma` leaf is in a PhaseTripleProduct file. Only a `rotations` leaf is offered there. | Declare a rotations leaf, or remove the leaf. |
| `R:leaf-rest` | A file sets a method for the wide leaves and has no `(some k)`. | Write `(some k)` before the method. |
| `R:leaf-route` | The harness cross-check of its own record failed. The leaf price has no measured run to start from. | Change nothing. Report the message to the maintainers. |
| `R:leaf-scope` | The harness cross-check of its own record failed. The harness does not know a synthesis scope. | Change nothing. Report the message to the maintainers. |
| `R:leaf-twice` | `.catalyticB2` and another leaf are in one file. `.catalyticB2` is the uniform leaf. | Declare one of them. |
| `R:leaf-uniform` | The leaf pricer got a `.uniform` leaf. The primitive pricer prices that leaf. | Change nothing. Report the message to the maintainers. |
| `R:ledger` | The error ledger of a design is above the pool. | Lower the allowances. If the detail says S1, report it. |
| `R:negation-aqft` | `negation := .scratch` and `submittedAqftDriver` are in one file. | Write `negation := .oneQubit`, or delete the driver. |
| `R:negation-design` | `negation := .scratch` and a QFT design are in one file. | Write `negation := .oneQubit`, or delete the design. |
| `R:negation-epoch` | The scratch negation is not priced by this engine model. | Change nothing. Report the message to the maintainers. |
| `R:negation-form` | The scratch negation declaration is not in the form the harness prices. | Change nothing. Report the message to the maintainers. |
| `R:negation-full` | `negation := .scratch` is priced on the PhaseProduct and PhaseTripleProduct boards. The full order-finding board is not priced under it. | Write `negation := .oneQubit`. |
| `R:negation-full-primitive` | `negation := .scratch` and `.catalyticB2` are in one file. | Write `negation := .oneQubit`, or delete `.catalyticB2`. |
| `R:negation-hybrid` | `negation := .scratch` and the HRS comparator are in one file. | Write `negation := .oneQubit`. |
| `R:negation-leaf` | `negation := .scratch` and a leaf other than the default are in one file. | Write `negation := .oneQubit`, or remove the leaf. |
| `R:negation-lean-peak` | The harness cross-check of its own record failed. | Change nothing. Report the message to the maintainers. |
| `R:negation-panels` | The harness cross-check of its own record failed. | Change nothing. Report the message to the maintainers. |
| `R:negation-primitive` | `negation := .scratch` and a `submittedPrimitive` declaration are in one file. | Write `negation := .oneQubit`, or delete the declaration. |
| `R:negation-readout` | `negation := .scratch` and the semiclassical readout are in one file. | Write `negation := .oneQubit`, or use the coherent readout. |
| `R:negation-sliced` | `negation := .scratch` and `slicedAdd` are in one file. | Write `negation := .oneQubit`, or delete the `slicedAdd` line. |
| `R:negation-source` | The harness cross-check of its own record failed. | Change nothing. Report the message to the maintainers. |
| `R:negation-synthesis` | `negation := .scratch` and a synthesis method are in one file. | Write `negation := .oneQubit`, or remove the synthesis method. |
| `R:negation-unpriced` | The harness cross-check of its own record failed. | Change nothing. Report the message to the maintainers. |
| `R:pp-input-board` | `phaseProductEntry` names an entry with no PhaseProduct row: a PhaseTripleProduct entry, or an order-finding entry. | Name the PhaseProduct entry itself. |
| `R:pp-input-form` | `phaseProductEntry` is not in the form `def phaseProductEntry : String := "<id>"` with a 40-hex lower-case id. | Write that form. |
| `R:pp-input-kind` | The named entry has another `slicedAdd` line, leaf, full-board primitive or primitive (`.catalyticB2` or the `.uniform` leaf in one file and not in the other). | Copy the entry's file exactly and add only the design. |
| `R:pp-input-missing` | A file declares an order-finding design and no `phaseProductEntry`. | Submit the PhaseProduct policy first. Then name its id in `phaseProductEntry`. |
| `R:pp-input-policy` | The named entry holds another policy (bands, tables or tree), or another route. | Copy the entry's file exactly and add only the design. |
| `R:pp-input-ptp` | `phaseProductEntry` is in a PhaseTripleProduct file. | Delete the line. |
| `R:pp-input-repeat` | The named entry already holds this order-finding design. | Change the design, or submit nothing. |
| `R:pp-input-retired` | An operator retired the named entry. | Name another entry on the PhaseProduct board. |
| `R:pp-input-twice` | A file declares `phaseProductEntry` twice. | Declare it once. |
| `R:pp-input-unknown` | No published submission has the named id. | Submit the PhaseProduct policy first, or correct the id. |
| `R:pp-input-unused` | A file declares `phaseProductEntry` and no order-finding design. | Delete the line, or add the design. |
| `R:primitive-default-step` | An explicit `stepN := some .rossSelinger` is in a file with `.catalyticB2` or the `.uniform` leaf. | Remove the line. |
| `R:primitive-expected` | Beside `.catalyticB2` or the `.uniform` leaf on the HRS comparator, a synthesis method is on a scope the comparator's price does not take (`exponentRotations`), or the harness cross-check of its own record failed. | Remove `.catalyticB2` or the `.uniform` leaf. If the file has neither, change nothing and report the message to the maintainers. |
| `R:primitive-global-synthesis` | `synthesis := some .m` and `.adaptiveB3` are in one file, which the verifier's ForShor pin refuses (RULE-129). Or the harness cross-check of `synthesis := some .m` beside `.catalyticB2` failed. | Use `.catalyticB2`. If the file already uses `.catalyticB2`, change nothing and report the message to the maintainers. |
| `R:primitive-selector` | The harness cross-check of its own record failed. | Change nothing. Report the message to the maintainers. |
| `R:primitive-sites` | `.catalyticB2` is on a run with no phase-product site. | Change nothing. Report the message to the maintainers. |
| `R:primitive-synthesis` | A synthesis method is in a file with `.catalyticB2` or the `.uniform` leaf (RULE-140). | Remove the synthesis method, or remove `.catalyticB2`. |
| `R:ptp-primitive-route` | The harness cross-check of its own record failed. A PhaseTripleProduct `.catalyticB2` record is not the one the pricer takes. | Change nothing. Report the message to the maintainers. |
| `R:ptp-q-convention` | The harness cross-check of its own record failed. The extra qubits of a PhaseTripleProduct `.catalyticB2` are not the resident slots. | Change nothing. Report the message to the maintainers. |
| `R:qft-design` | A QFT design is not valid. | Read the detail. Write each family as in `SUBMISSION_FORMAT.md`. |
| `R:qubits` | The harness cross-check of its own record failed. The qubit count of a design does not close. | Change nothing. Report the message to the maintainers. |
| `R:reference` | The harness cross-check of its own record failed. The coherent parts are not the parts of the reference run. | Change nothing. Report the message to the maintainers. |
| `R:semiclassical` | A full-run design is in a file with a readout that the check does not read, or with a design that this readout does not accept. | Declare the readout as the template does, or remove the design. |
| `R:shave-aqft` | `submittedOverflow := .shave` and an approximating `submittedAqftDriver` beside J5 (policy or tree) with a kick form (a catalytic primitive, a `uniform` or `cma` leaf, a catalytic family or step), an approximate Ross–Selinger family, a quotient-stream profile or the signed-product leaf: not priced beside the driver yet. A synthesis-only design and a `rotations` leaf are priced beside it. | Delete one of them. |
| `R:shave-binding` | The harness cross-check of its own record failed. The compiled overflow record is not the one the file declares. | Change nothing. Report the message to the maintainers. |
| `R:shave-delta` | The harness cross-check of its own record failed. An ancilla-free row was priced at a delta other than 1e-2 (the only tolerance; such rows are never published). | Change nothing. Report the message to the maintainers. |
| `R:shave-design` | `submittedOverflow := .shave` and a `submittedFullRunDesign` that is not synthesis methods and Ross–Selinger families alone (a profile, a quotient or split multiplier, a catalytic family), or an approximate Ross–Selinger family the route does not price (`exponent` beside the semiclassical readout, `scratch` beside the hybrid, `comparator` without it, or one beside synthesis methods, or beside a `rotations` leaf on the hybrid; beside a `rotations` leaf on J5 it is priced). | Read the detail; keep Ross–Selinger families on the transforms the circuit has, or delete one of them. |
| `R:shave-form` | `submittedOverflow` is not in the form `def submittedOverflow : Shor.OverflowMode := .shave` (or `.grow`). | Write that form, or delete the line. |
| `R:shave-full-circuit` | The full board of a `.shave` file: the printed document's qubit label (exponent_bits 4,095; board convention: J5 12,893 coherent / 8,799 semiclassical, the AF hybrid 4,399 measured / 8,495 coherent under Ross–Selinger; under mixed fallback 12,893 / 8,799 / 4,400 / 8,496, derived), or its certificate, is not the circuit, Q and certificate this route prices for the file's comparator and readout; a label with no peak is not priced. | Rebuild the document from this file; the label and the price must name the same circuit. |
| `R:shave-hybrid` | `submittedOverflow := .shave` with the HRS comparator and a catalytic a = −M route (`submittedScaledCatalyticRoute`) without a catalytic `comparator` QFT family, approximate-CT cuts whose ledger does not fit the pool at δ = 1e-2, or a hybrid option on a row without the hybrid. | Remove the route or declare a catalytic `comparator` family, raise the cutoffs, or declare the hybrid. |
| `R:shave-ir` | The harness cross-check of its own record failed. | Change nothing. Report the message to the maintainers. |
| `R:shave-leaf` | The requested leaf form or its gradient layout is unavailable for this configuration. | Check the board, threshold and error allowance. An eligible PhaseProduct policy or tree can use `.uniform` or `.cma`. |
| `R:shave-leaf-rotations` | `submittedOverflow := .shave` and a `rotations` leaf whose method the route does not price are in one file (`.fallback`, `.mixedFallback` and `.direct` are priced). | Use one of those methods or the default. |
| `R:shave-lean-peak` | The harness cross-check of its own record failed. | Change nothing. Report the message to the maintainers. |
| `R:shave-panels` | The harness cross-check of its own record failed. | Change nothing. Report the message to the maintainers. |
| `R:shave-pending` | A file declares `submittedOverflow` on a board where this verifier pin does not offer it yet. | Delete the `submittedOverflow` line and its import. |
| `R:shave-phase-step` | A step requests a phase backend that its selected circuit cannot use. | Check which multiplication steps remain in this design and avoid selecting two implementations for one site. |
| `R:shave-primitive` | The selected primitive is unavailable on this board or conflicts with a leaf. The PhaseTripleProduct board takes `.catalyticB2` but refuses `.adaptiveB3`, whose T is an expected count. | Select one applicable primitive or leaf. |
| `R:shave-ptp` | The harness cross-check of its own record failed. A PhaseTripleProduct row was priced with a PhaseProduct provider. | Change nothing. Report the message to the maintainers. |
| `R:shave-quotient-kick` | The quotient profile needs a compatible kick declaration and a gradient width that fits its allowance. | Check the measured readout, leaf and error budget. The fallback Step 2 stays outside the kick census. |
| `R:shave-quotient-pending` | The verifier cannot price the named quotient profile. | Use a supported named `FullRunDesign` profile with semiclassical readout. |
| `R:shave-selective-kick` | `submittedOverflow := .shave` and a `selectiveKick` step are in one file. | Delete one of them. |
| `R:shave-synthesis` | `submittedOverflow := .shave` with a synthesis-only design the route does not price: `scratch` beside the HRS-PP-hybrid, `comparator` without it, an unknown scope or method, or a design method together with a `rotations` leaf. | Read the detail; keep one method per rotation, beside the semiclassical readout or the hybrid. |
| `R:shave-table` | A table of the policy is not one the ancilla-free lowering takes. | Change the table, or delete the `submittedOverflow` line. |
| `R:shave-tree` | A tree file with `submittedOverflow := .shave` whose document prints its full board refused (the reason follows the id). | Submit the tree to the PhaseProduct board, or rebuild with a verifier that prints that full board. |
| `R:shave-tree-hybrid-kick` | Retired at ForShor build 19: a kick form on a tree beside `submittedComparator := .hrsPPHybrid` is priced (its correctness certificate is lane K2's tree theorem on the plain core, derived with flag-carry, cuts or the driver; its peak is derived). Earlier verifiers refused it. | Nothing to change; rebuild with the pinned verifier. |
| `R:shave-tree-record` | A tree's ancilla-free document does not carry the tree record (`raw`) the tree route binds (verifiers before DL10). | Nothing to change in the file; rebuild with the pinned verifier. |
| `R:shave-twice` | A file declares `submittedOverflow` twice. | Declare it once. |
| `R:signed-product-aqft` | `.signedProduct` and an approximating `submittedAqftDriver` are in one file. | Remove one of them. |
| `R:signed-product-census` | The harness cross-check of its own record failed. The leaf census does not match the engine. | Change nothing. Report the message to the maintainers. |
| `R:signed-product-design` | `.signedProduct` is in a file with a catalytic phase-product step, a multiplier topology, a `selectiveKick` step, or `slicedAdd`. | Remove the option, or remove the leaf. |
| `R:signed-product-malformed` | The signed-product leaf has an argument, or its record has a wrong format. | Write `.signedProduct` alone. |
| `R:signed-product-ptp` | `.signedProduct` is in a PhaseTripleProduct file. | Declare a rotations leaf, or remove the leaf. |
| `R:signed-product-qubits` | The harness cross-check of its own record failed. The qubit charge does not match the live-qubit timeline. | Change nothing. Report the message to the maintainers. |
| `R:signed-product-route` | The harness cross-check of its own record failed. The leaf price has no run to start from. | Change nothing. Report the message to the maintainers. |
| `R:signed-product-twice` | `.signedProduct` and another leaf or a primitive reach the pricer together. | Declare one of them. |
| `R:sliced-aqft` | `slicedAdd` and `submittedAqftDriver` are in one tree file. | Delete the `slicedAdd` line, or the driver. |
| `R:sliced-form` | `slicedAdd` is not in the form `def slicedAdd : Bool := true`. | Write that form. |
| `R:sliced-full-primitive` | `slicedAdd` and `.catalyticB2` are in one tree file, or `slicedAdd` and a full-board primitive other than `.catalyticB2` or `.adaptiveB3` are in one file. | Delete the `slicedAdd` line. |
| `R:sliced-hybrid` | `slicedAdd` and the HRS comparator are in one tree file. | Delete the `slicedAdd` line, or the comparator. |
| `R:sliced-kick` | `slicedAdd` and a `selectiveKick` step are in one file. | Delete the `slicedAdd` line, or remove the kick. |
| `R:sliced-leaf` | `slicedAdd` and a leaf other than the default are in one file. | Delete the `slicedAdd` line. |
| `R:sliced-lean-peak` | The harness cross-check of its own record failed. | Change nothing. Report the message to the maintainers. |
| `R:sliced-panels` | The harness cross-check of its own record failed. | Change nothing. Report the message to the maintainers. |
| `R:sliced-phase-step` | `slicedAdd` and a catalytic step are in one file. | Delete the `slicedAdd` line. |
| `R:sliced-primitive` | `slicedAdd` and a `submittedPrimitive` declaration other than `.catalyticB2` or `.adaptiveB3` are in one file. | Delete the `slicedAdd` line, or use `.catalyticB2` or `.adaptiveB3`. |
| `R:sliced-ptp` | `slicedAdd` and `.catalyticB2` are in one PhaseTripleProduct file. | Delete the `slicedAdd` line, or delete `.catalyticB2`. |
| `R:sliced-reference` | The harness cross-check of its own record failed. | Change nothing. Report the message to the maintainers. |
| `R:sliced-source` | The harness cross-check of its own record failed. | Change nothing. Report the message to the maintainers. |
| `R:sliced-synthesis` | `slicedAdd` and a synthesis method are in one file. | Delete the `slicedAdd` line. |
| `R:sliced-tree` | `slicedAdd` is in a tree file in a form that the harness does not price. | Delete the `slicedAdd` line. |
| `R:sliced-twice` | A file declares `slicedAdd` twice. | Declare it once. |
| `R:sliced-unpriced` | The harness cross-check of its own record failed. | Change nothing. Report the message to the maintainers. |
| `R:synthesis-malformed` | `synthesis` or a step backend is not in an accepted form. | Write `synthesis := some .m`, or a step as in Table 8. |
| `R:synthesis-table` | The pinned table of a synthesis method has no entry for the precision. | Use another method. Or report the message to the maintainers. |
| `R:tree-lowerer-proofs` | A tree does not take this selector. | Remove that selector from the tree. |
| `R:window-budget` | The schedule misses the current conditional recovery or variation bound. | Use fewer windows while preserving 4096 bits. |
| `R:window-design` | A composable selector in WindowedSubmission is unknown, duplicated, or malformed. | Declare only supported WindowedSubmission composable selectors with valid values. |
| `R:window-file` | The proposal is not a regular file. | Use a regular Policy.lean file without symlinks. |
| `R:window-form` | The window proposal has the wrong form. | Use the WindowedSubmission template with submittedWindows and supported composable selectors. |
| `R:window-hardware` | A window width is outside the supported range. | Use widths 9 through 27. |
| `R:window-pending` | The proposal lacks a same-run recovery proof and price. | Save a local intake record; this is not a verification verdict. |
| `R:window-run` | A repetition or width is invalid. | Use positive decimal integer pairs. |
| `R:window-size` | The proposal exceeds 65,536 bytes. | Shorten the run list or whitespace. |
| `R:window-total` | The expanded widths do not sum to 4096. | Correct the repetition counts and widths. |
| `R:window-width` | A PP or PTP provider does not cover the required site operand widths. | Select a PP provider covering 2106 by 2049 and a PTP provider covering 2049 by 2048 by 2106. |

## I. Quota and base freshness

The harness counts hosted checks for each GitHub account. It does not count local checks.

- **RULE-195** Keep at most one hosted check active for the account.
- **RULE-196** Start at most 6 hosted checks in one rolling hour. Start at most 20 in one rolling day.
- **RULE-197** Count every pushed commit and every re-run as one hosted check. A hosted check that fails uses quota.
- **RULE-198** Advice: count the commits that you pushed in the last hour and in the last day before you push again.
- **RULE-199** Another commit on a pull request cancels the check of the commit before it. The cancelled check uses quota.
- **RULE-200** Run `./forshor check` after each change. The harness does not count local checks.
- **RULE-201** After `Not started: submission limit reached`, read the error message of the run. For an hourly or daily limit, wait for the time in the message. Do not open another account.
- **RULE-202** After `Not started: submission limit reached` for the one-at-a-time limit, wait for the hosted check that runs to end.
- **RULE-203** After `Not started: the admission check did not finish`, do not change the policy. Start another check, or ask a maintainer to run it again.
- **RULE-204** Run `./forshor check` again when the upstream `main` changes. `./forshor submit` checks again when the base or the files change.
- **RULE-205** Open a new submission pull request from the current `main` when the verification rules on `main` change. Both a re-run and a new commit on the old pull request keep its original base and cannot clear a stale base.
- **RULE-206** Run `./forshor submit` only when the human asks you to submit. A submission is public. It uses quota of the human account.
- **RULE-207** Do not edit a workflow file, a script, or any file outside the two submission files in the pull request.

## J. Actions that you must never do

These rules protect the live challenge and the human. Each rule applies for the whole task.

- **RULE-208** Do not run code from a pull request of another account with credentials in the environment. Do not run an artifact of a pull request job with credentials in the environment.
- **RULE-209** You can run `./forshor check` on the file of the human. Run a policy that you did not write only in a disposable VM or container.
- **RULE-210** Do not add `pull_request_target` or a step that runs pull request code with credentials.
- **RULE-211** Do not edit any file under `evaluation/engine/`. A change there changes the model identifier, and the publisher refuses the change.
- **RULE-212** Do not edit `evaluation/export_v2/evidence-archive/`, `TableGeneration/Policies/Accepted`, `TableGeneration/BestKnown.lean`, `leaderboard/`, or `BENCHMARK.md`. Do not edit the `submission-results` branch.
- **RULE-213** Do not edit the verifier, the source gate, or any file that the verification identity lists. The harness uses its own trusted copy.
- **RULE-214** Do not edit a ForShor file other than the template that you submit.
- **RULE-215** Do not submit bare tables. A submission is a full policy with thresholds.
- **RULE-216** Say that Lean proves a result only after a Lean check of that exact file passes.
- **RULE-217** Do not present the local number of a local-only option as a board number.
- **RULE-218** Do not report the T of a synthesis method as a worst case. It is an expected T. The T of `.catalyticB2` or of the `.uniform` leaf is a fixed worst-case T.
- **RULE-219** Do not claim a rank. The boards give the rank after publication.

## K. Local commands

Table 16 lists the local commands. It gives the input of each command, what it proves, and what it does not prove.

- **RULE-220** Ask the human before the first `./forshor setup`. It builds the pinned Lean and the checker, and it needs much time.
- **RULE-221** To write a tree file from plain data, run `python harness/tree_to_template.py raw.json > Policy.lean` in the pack. The template is `templates/tree.Policy.lean`.
- **RULE-222** Run `./forshor setup` to prepare in advance. `./forshor check` prepares by itself, and it prepares again when the upstream `main` changes.
- **RULE-223** Run `./forshor check` before `./forshor submit`. Pricing and template generation are not proof checks.
- **RULE-224** To stop at the time budgets of the hosted check, run `./forshor check --hosted-limits`. The default local check has no time limit.
- **RULE-225** When a check fails, read the failed stage and the reason. Then read `artifacts/forshor/verification/table-generation-summary.md`.
- **RULE-226** To follow the hosted check of the last submission, run `./forshor status --watch`. `./forshor status` prints one snapshot.
- **RULE-227** If you do not want to wait for the hosted check, run `./forshor submit --no-wait`.
- **RULE-228** To price a band policy, run `starter.py price`. It does not price a tree.
- **RULE-229** `starter.py price` prices the tables under the default design only. It does not price a design option.
- **RULE-230** To price the document that ForShor prints for a design, run `starter.py forshor-doc`. The pack does not price the streamed comparator.

**Table 16. Local commands**

| Command | Input | What it proves | What it does not prove |
|---|---|---|---|
| `python starter.py examples --check` | None | The pack installs and verifies every shipped example (`ForShor-Rust` cold replay, or legacy engine with `--legacy-compat`). | Nothing about your policy. |
| `python starter.py emit` | A `Submission/policy.json` draft (or table JSON with `--from-table`) | Fail-closed Layer-0 schema check and canonical JSON output (`<= 2 MiB`, zero unknown keys, zero duplicates, zero floats). | Does not run arithmetic evaluation or publish. |
| `python starter.py price` | A `Submission/policy.json` or tables file | Exact-width `ForShor-Rust` evaluation and price: T, Q, Q times T (or legacy Python price with `--legacy-compat`). | Local estimate only; does not publish or give a board rank. |
| `python starter.py verify` | A `Submission/policy.json` file | SHA-256 binary check, Verus/S5 `ForShor-Rust` evaluation, `FS5` sealing, and cold-replay match. | Does not use quota, does not publish, does not test repeat rules. |
| `python starter.py template` | A tables file | Legacy transition helper (`--legacy-lean`): writes a `Policy.lean`. | Not a proof check; legacy `--legacy-compat` path only. |
| `python starter.py forshor-doc` | A legacy Lean printed document | Legacy Epoch `ab1f8887b1b50e56` Python price of that document. | Not a proof check; legacy replay only. |
| `./forshor setup` | None | The pinned Lean and the trusted checker build. | Nothing about your policy. |
| `./forshor check` | `Submission/policy.json` (or `Policy.lean` under `--legacy-compat`) | The source gate, the verifier check, and the summary rules pass on your machine. | It does not use quota. It does not publish. It gives no rank. It does not test the repeat rules. |
| `./forshor check --hosted-limits` | `Submission/policy.json` (or `Policy.lean` under `--legacy-compat`) | The same checks, stopped at the hosted time budgets. | It does not use quota. It does not publish. |
| `./forshor submit` | `Submission/policy.json` (or `Policy.lean` under `--legacy-compat`) | It opens the public pull request for the hosted check. The check uses quota. | A pass of the hosted check is not a publication. |
| `./forshor status --watch` | None | The state of the last submission, until it ends. | It does not change the submission. |

## L. What you tell the human

Report the actual result of each check. Do not report a result as better than it is.

- **RULE-231** Give the human the policy file, the exact commands that you ran, and the exact output of each command.
- **RULE-232** Give the build date of the starter pack. It is the key `built` in `MANIFEST.json`.
- **RULE-233** Tell the human which checks you ran. Tell the human which checks you did not run.
- **RULE-234** Say that `starter.py price` runs Python only and does not check the policy in Lean.
- **RULE-235** Say that `./forshor check` runs the checks that the hosted check runs.
- **RULE-236** Say that a pass of the hosted check is not yet a publication. Watch the publication check until it ends.
- **RULE-237** Give the failure message in the exact words of the harness. Name the class: refusal, limit stop, tool stop, or deterministic stop.
- **RULE-238** Use the trust words of Table 13 exactly.
- **RULE-239** Tell the human if a number is an expected T. Tell the human if Lean does not prove a result.
- **RULE-240** Tell the human which policy, table, or leaderboard entry you copied.
- **RULE-241** Tell the human that the board price can be different from the local price. An example is a file with the `slicedAdd` line.
- **RULE-242** Ask the human to check the challenge dates on the challenge page before you submit.
- **RULE-243** If a document of the `forshor-submissions` repository differs from this document, tell the human. Follow the message of `./forshor check`. If there is no message, follow the document of the repository. If two documents of the repository differ from each other, ask the human.
- **RULE-244** Write `.signedProduct` with no argument. A method, a ceiling or any other text after it is refused. The id is `R:signed-product-malformed`.
- **RULE-245** Do not declare `.signedProduct` in a PhaseTripleProduct file. Only the default leaf and a rotations leaf are offered there. The id is `R:signed-product-ptp`.
- **RULE-246** Declare no other leaf and no `submittedPrimitive` in the same file as `.signedProduct`. The id is `R:leaf-twice`, and `R:signed-product-twice` if the harness meets the pair after the source gate.
- **RULE-247** Do not declare `.signedProduct` in the same file as an approximating `submittedAqftDriver`. The id is `R:signed-product-aqft`.
- **RULE-248** Delete the `def slicedAdd` line before you declare `.signedProduct`. Do not set a catalytic phase-product step, a multiplier topology, or a `selectiveKick` step in `submittedFullRunDesign` beside it. The id is `R:signed-product-design`, or `R:leaf-design` where RULE-136 applies.
- **RULE-249** Price `.signedProduct` at δ = 0.01 only. The row shows two numbers that differ from the plain row of the same policy: T is lower, and Q is higher only if a phase with a charged leaf is the peak. Read the score Q × T, not T alone.
- **RULE-250** Write a kick as `step2 := some .selectiveKick` or `step4 := some .selectiveKick`, or with a record: `some (.selectiveKick { maxGradientBits := b })`. `b` is a whole number from 4 to 32, and `.selectiveKick` alone is 32. The record may also set `shell := .signedProduct`, the only shell. A kick on `step1` or `step5` gives `R:kick-step`. A `b` outside 4 to 32 gives `R:kick-bits`.
- **RULE-251** Declare the semiclassical readout (RULE-096) in the file of a kick. A kick beside the coherent readout gives `R:kick-route`. Do not declare a kick in a PhaseTripleProduct file: the gate refuses a full-run design there, and a compiled PhaseTripleProduct document that names a kick gives `R:kick-ptp`.
- **RULE-252** The kick replaces a rotation only where the rotation of a product leaf has an angle within its allowance of a dyadic angle of at most `b` bits. Each such rotation becomes one add into a shared phase gradient of `b` bits. Every other rotation is kept. The gradient is prepared from the allowance that the replaced rotations give up. A kick that replaces no rotation changes neither T nor Q.
- **RULE-253** Read the price of a kick as it is. The pinned instance has very few angles that are that close to a short dyadic angle, so a kick changes T by a very small share, and only where an angle is that close. The published row names the number of kicks, the T change, and the extra qubits of the gradient. Read the score Q × T, not T alone.
- **RULE-254** Declare nothing in the file of a kick beyond what a kick is priced beside (RULE-250 to RULE-256): not the HRS comparator, not `submittedPrimitive := .catalyticB2`, not a leaf, not an approximating `submittedAqftDriver`, not a QFT family (`data`, `work`, `scratch`), not a catalytic step, not a multiplier topology, and not `slicedAdd` (`R:sliced-kick`). The id is `R:kick-design`, or `R:leaf-design` where the leaf refuses it.
- **RULE-255** Set no synthesis method in the file of a kick, not with `synthesis`, a family's `Rotations` field, or a step. The id is `R:kick-method`.
- **RULE-256** A kick is priced at δ = 0.01 only, on the full board, as a variant of the same policy. The plain row of the policy is unchanged and the two coexist.

## M. Native `Submission/policy.json` and `ForShor-Rust` rules (primary path)

The primary submission path uses native strict JSON at `Submission/policy.json` (plus optional `Submission/summary.tex`) evaluated by the SHA-256-verified binary from `zapatacomputing/ForShor-Rust` (`forshor-rust.pin.json`). Zero Lean build, zero Lean heartbeats, and zero Lean tactics run on this path (`harness/VERIFICATION.md`).

- **RULE-257** Submit one canonical JSON file at `Submission/policy.json` as a regular UTF-8 file of at most 2,097,152 bytes (2 MiB). Enforce zero unknown keys, zero duplicate object keys at any depth, zero JSON floating-point literals in admissibility fields, and zero reserved `$serde_json::private::` keys.
- **RULE-258** Add `Submission/summary.tex` only if the human wants a summary. Keep `Submission/summary.tex` a regular UTF-8 file, non-empty, at most 102,400 bytes, with no control characters except tab, line feed, and carriage return. Never submit `Submission/summary.tex` alone.
- **RULE-259** On a native `Submission/policy.json` pull request, change only `Submission/policy.json` and optional `Submission/summary.tex`. Never edit any frozen Epoch `ab1f8887b1b50e56` path: `evaluation/engine/`, `TableGeneration/`, `lakefile.lean`, `lake-manifest.json`, `lean-toolchain`, `PROVENANCE.md`, `leaderboard/`, or `BENCHMARK.md` (extends RULE-211 and RULE-212).
- **RULE-260** Validate and canonicalize `Submission/policy.json` with `python starter.py emit` before pricing or verifying. Encode every error budget, allowance, and `delta` as a canonical decimal string (such as `"1e-2"` or `"25e-5"`), never as a JSON float.
- **RULE-261** Price and verify natively with `python starter.py price` and `python starter.py verify` using a SHA-256-verified `forshor` binary from `zapatacomputing/ForShor-Rust` pinned in `forshor-rust.pin.json`. Pass `--hosted` to `python starter.py emit` and `python starter.py verify` before opening a pull request.
- **RULE-262** Never keep `"experiment": true` in a hosted `Submission/policy.json`. Every hosted full-board design submission must set `"phaseProductEntry"` to the 40-lowercase-hex submission ID of a published PhaseProduct entry and omit `"experiment"`.
- **RULE-263** Verify the `forshor` binary SHA-256 fail-closed before execution; never bypass a checksum mismatch, symlink refusal, or `E:receipt-mismatch` cold-replay failure.
- **RULE-264** Respect mechanical `S0` to `S5` assurance ceilings: `MODEL` and `EMPIRICAL` estimates cap at `S2`. Never claim a higher assurance grade than the verifier supports (`E:assurance-promotion`).
- **RULE-265** State the `ForShor-Rust` four-tier verification boundary accurately (`harness/VERIFICATION.md`). Verus proves 16 Layer-1 crates (634 checks, 147 of 147 mutants). Charon and Aeneas extract 6 Layer-1 crates to Lean 4 (`v4.36.0`, 0 `sorry`, standard axioms only). Charon and Aeneas do not extract Layer-2 or Layer-3 lowering and pricing to Lean 4. Qualtran `CompiledCircuitIrBloq` checks runtime summary `CircuitIr` records at `delta = 0`. State the exact cost basis (`EXACT`, `BOUND`, `FIT`, or expected `MODEL`).
- **RULE-266** Use `python starter.py template --legacy-lean` only when preparing a `--legacy-compat` transition file at `TableGeneration/Submission/Policy.lean`. Never modify both `Submission/policy.json` and `TableGeneration/Submission/Policy.lean` in the same pull request.
- **RULE-267** Look up any `ForShor-Rust` refusal code (`E:parse-unknown-field`, `E:parse-duplicate-key`, `E:parse-oversized`, `E:parse-private-token`, `E:assurance-promotion`, `E:receipt-mismatch`) in Table 17, fix the submission, and re-verify locally before retrying.
- **RULE-268** Native `Submission/policy.json` supports `1` to `4,096` bands and native Toom-Cook arity `2 <= k <= 64` across both `bands` and `tree`, with or without `inv_cert`. Optional `inv_cert` (`{inv_t_flat, scale_d}` with non-zero `scale_d` and `D*D` i128 entries) enables fast S5 C2 certification in `forshor-kernel-toomcook-fast`. Keep `k <= 64` and at most `4,096` bands; larger values are refused fail-closed.
- **RULE-269** Native `Submission/policy.json` supports three boards: `pp`, `ptp`, and `full`; `board: "compose"` is the composable wire format for an order-finding design and is scored and published on the Order Finding (`full`) board (`contract_version: 1`, `modules`, `use`). Together they cover `1.669T+` circuit-design combinations and full 4-delta (`1e-2`, `3e-4`, `1e-4`, `1e-6`) evaluation whenever fixed `max_error` reservations fit strictly inside `delta / 2`. Extended `board: "full"` designs using `scratch_negation`, `step1`/`step5` controlled kicks, `shave` paired with catalytic steps/kicks/leaves, catalytic `step4` with `HRS-PP-hybrid`, full 7-slot HRS cuts, `multiplier`, `hwp`/`load_free_leaf_p` leaves, `mlowgate`, or `parity_iqft` auto-route cleanly to `ForShor-Rust` `board: "compose"` and are scored on the Order Finding (`full`) board.
- **RULE-270** Native product requests accept `pp_modmul_score` on `pp`, `exact_widths: false` (scanned widths on standalone grow `pp`/`ptp`), and `uniform` leaves on `ptp`. Never combine `pp_modmul_score` with `PhaseTripleProduct` or `exact_widths: false` with `shave`. `ptp_squarer_a2z: true` is refused on every board as `ptp_squarer_a2z_refused` (an $A^2 Z$ squarer is not the board's circuit). Never declare `adaptive_b3` as a leaf (`submitted_phase_leaf` or a `compose` `leaf`): ForShor-Rust offers adaptive-b3 only as a primitive selector, and the leaf is refused on every board as `adaptive_b3_not_a_leaf`.
- **RULE-271** Respect every fail-closed `ForShor-Rust` conflict refusal: never combine `sliced_add` with `scratch_negation` (`sliced_options`), `shave` with `sliced_add`, `scratch_negation` or `adder: "gidney"` (`shave_options`), HRS comparator with `quotient_stream` (`comparator_multiplier_conflict`), `quotient_stream` with a `scratch` QFT or driver (`quotient_has_no_scratch`), `hwp(measured_uncompute: true)` on controlled steps (`measure_under_control`), or `load_free_leaf_p(mixed_rounding: true)` with `fresh_rng: false` (`seed_not_fresh`).
- **RULE-272** Enforce causal readout rules on `full` and `compose`: semiclassical readout requires `power_order: "descending"` (refuses `"ascending"` as `noncausal_feedback_order`) and forbids `parity_iqft` and `iqft` (`measured_has_no_iqft`). Every `mlowgate` ("forshor.mlowgate/v1") `ffPhase` node must reference only prior `measureReset` slots (`mlowgate_noncausal_ffphase`).
- **RULE-273** Price an order-finding design at the board's one instance. Omit `sizes`, or set it to exactly `[{"n": 2048, "work": 2347, "rounds": 4095}]`; any other value is refused as `sizes_not_board`.
- **RULE-274** Keep an order-finding design's error ledger strictly below $\delta / 2$: `pool_ppb` plus every fixed reservation (Fourier, catalytic and leaf `max_error`, and ForShor-Rust's charges for driver cuts, preparations and an IQFT) is strictly below `5000000` ppb at $\delta = 0.01$. Omit `pool_ppb` to get $\delta / 2$ less the reservations less 1 ppb. A design over the budget is refused as `error_budget_exceeded`.
- **RULE-275** Put a recursion `tree`, `forest` or `trees` on PhaseProduct policies only. A PhaseTripleProduct policy is priced from its bands; a tree on it is refused as `ptp_tree_refused`.
- **RULE-276** Price the `quotient_stream` multiplier (`"quotient_stream"`, `"quotientStream"`, `{"topology": "quotient_stream"}` and every `quotient-*` profile) only with ForShor-Rust v1.0.2 or later: from v1.0.2 its Steps 3 and 4 are priced by the verified scratch-free lowering (`Shor.AF.Quotient`: `step3UB(n+1) + step4UB(n+1, w)` Toffoli per round at 4 T each, clean peak `2 + indexWidth(w)` qubits, no Step-4 product pair; 3,347,675,716 T per round at n = 2048, w = 2347). Under a release that does not price it this way it is refused as `quotient_stream_unavailable`.
- **RULE-277** The `adaptive-b3` primitive ranks on every board whose circuit ForShor-Rust builds: `pp`, `ptp`, and an order-finding design (`board: "full"` or `compose`). Its T is the pinned atlas's expected count over the design's probe sites, rounded up once over the whole census, and the result states that the count is an expectation (`T_kind: "expected"`), which is how it ranks. A design whose probe sites exceed what the pinned atlas certifies at the run's `delta` is refused as `kick_b3_atlas`: lower the site count or loosen `delta`.
- **RULE-278** A catalytic step's `max_leaf_bits` keeps only the PhaseProduct leaves whose bit width $l_x + l_z$ is at most the cutoff. In an order-finding design priced through `compose`, at least one catalytic step must keep a leaf at the board's sizes: a design whose every catalytic step has a `max_leaf_bits` below the width $l_x + l_z$ of its narrowest leaf is refused as `catalytic_cutoff_keeps_no_leaf`. Raise `max_leaf_bits` on a step or omit it.
- **RULE-279** Give every module of a `compose` design the default module's PhaseProduct program, which is the PhaseProduct-board entry the design names (`phaseProductEntry`): the same `mode`, `bands`, `overflow`, `exact_widths` and other product options. A module may differ only in its per-step recursion `tree`, its kernel (`sliced_add`, `scratch_negation`, `adder`) and its leaf options (`leaf_method`, `max_error`, `max_leaf_bits`, `rest`); a module with another program (another table, a `"leaf"` or terminal module beside a table, a `table_from` module) is refused as `compose_module_program_differs`.
- **RULE-280** Score the product boards at their operands: `widths` / `operand_widths` is either omitted or exactly the board's `[2048, 2048]` (PhaseProduct) or `[2048, 2048, 2048]` (PhaseTripleProduct), in a request and in every `compose` module. Any other value is refused as `widths_not_board`.
- **RULE-281** Never merge controlled taps: `tap_merge: true` and `u4_merge: true` are not offered on any board (the published ancilla-free construction has one controlled tap per site) and are refused as `tap_merge_not_offered`. Omit them or set them to `false`.
- **RULE-282** Publish an ancilla-free order-finding design through the composed wire format (`compose`, or a board `"full"` design with compose-only options) only with the options whose ancilla-free census ForShor-Rust prices: every module at `overflow: "shave"` (the default module's program, RULE-279), the reference multiplier or the `quotient_stream` multiplier named by its topology alone (`"quotient_stream"`, `"quotientStream"` or `{"topology": "quotient_stream"}`, no profile), no leaf or a rotation-method leaf (`"form": "rotations"`), catalytic Fourier drivers (`fourier`), and catalysis or selective kicks on the uncontrolled steps `step2` and `step4` only. Readout, `power_order`, `synthesis`, `pool_ppb`, `shares_ppb`, `limit_ppb` and the board `sizes` are free. A per-node overflow list, any other leaf or module leaf options (`leaf_method`, `max_error`, `max_leaf_bits`, `rest`), a `primitive`, a per-step `tree` or other module product options, any other multiplier or a `quotient-*` multiplier profile, kicks or catalysis on `step1` / `step5`, the HRS comparator, `mlowgate`, `iqft` / `parity_iqft`, `provider`, `disabled_providers` and `preparations` stay refused beside `overflow: "shave"` as `compose_ancilla_free_not_offered`. Such a design is ranked on the Order Finding board by its composed price (`composeSpec.price`: Q is the live peak, T the run's T) and prints its ancilla-free census in `composeSpec.ancillaFree` (RULE-284). Its `phaseProductEntry` is an ancilla-free PhaseProduct-board entry of the same points.
- **RULE-283** Never select the `split_step_compare` multiplier on `full` or `compose`: `"split_step_compare"`, `"splitCompare"`, `{"topology": "split_step_compare"}` and its profiles `"split-step4-kicks"` and `"split-step2-fallback-step4-kicks"` (camelCase forms included) are not offered on any board until ForShor-Rust prices them through its refinement check, and are refused as `split_step_compare_not_offered` before any pricing. Omit `multiplier` or set it to `"reference"`.
- **RULE-284** An ancilla-free composed design is verified and published only when its ForShor-Rust result is an ancilla-free circuit: every product site of the run's ledger is priced by the ancilla-free kernel (`internal_borrow`) with a borrowed strip and a positive Toffoli-class cost, each site is its count times its per-call cost, and the sites add up to the run's base T and rotations. With the `quotient_stream` multiplier, its Steps 3/4 (role `own`, kernel `quotient_stream_w1`) and the eliminated scratch register (`quotient_stream_eliminated`) are census sites but not product sites. The same census is printed as `composeSpec.ancillaFree` (one site per ledger part) and checked again by the publisher. Otherwise the design is refused as `ancilla_free_census_mismatch`.
- **RULE-285** Choose each addition's circuit with `request.adder` (or a `compose` module's `adder`): `"cuccaro"` (the default; $2e - 3$ Toffoli, $1$ clean ancilla) or `"gidney"` ($e - 1$ ANDs, $e - 1$ clean ancillas during the addition). Both price Q and T from the same circuit, so compare the two by `Q × T`, never by T alone. Any other value is refused (`adder_not_offered`), and `"gidney"` is refused beside `overflow: "shave"` (`shave_options`).

**Table 17. ForShor-Rust native limits and refusal codes**

| Item or refusal code | Rule or meaning | Fix |
|---|---|---|
| `Submission/policy.json` size | At most 2,097,152 bytes (2 MiB), regular UTF-8 file | Reduce bands or formatting; never use a symlink |
| `Submission/summary.tex` size | At most 102,400 bytes (100 KiB), regular UTF-8 file, non-empty | Shorten summary; omit if unwanted |
| Native `bands` count | `1` to `4,096` bands (strictly decreasing thresholds) | Keep between 1 and 4,096 bands |
| Native `k` arity | `2` to `64` across both `bands` and `tree` (optional `inv_cert`) | Keep `2 <= k <= 64`; check `inv_cert` dimensions and non-zero `scale_d` |
| `E:parse-unknown-field` | An object contains a key outside the strict schema allowlist | Remove the unknown key; check `SUBMISSION_FORMAT.md` |
| `E:parse-duplicate-key` | Duplicate key at any JSON object depth | Keep each key once per object |
| `E:parse-oversized` | Payload exceeds the byte cap or nesting limit | Keep `Submission/policy.json` within 2 MiB and depth 64 |
| `E:parse-private-token` | Reserved `$serde_json::private::` parser key | Remove reserved keys |
| `E:assurance-promotion` | Claimed assurance grade exceeds mechanical evidence ceiling (`MODEL`/`EMPIRICAL` cap at `S2`) | Lower claimed grade or use a higher-assurance construction |
| `E:receipt-mismatch` | Cold replay disagrees with a sealed `FS5` receipt | Re-seal with the pinned binary; report if deterministic |
| `sliced_options` / `shave_options` | Incompatible `sliced_add` + `scratch_negation`, or `shave` + `sliced_add`/`scratch_negation`/`exact_widths: false`/`adder: "gidney"` | Remove one conflicting product option |
| `adder_not_offered` | `adder` other than `"cuccaro"` or `"gidney"` (RULE-285) | Omit it, or choose `"cuccaro"` or `"gidney"` |
| `measure_under_control` | `hwp(measured_uncompute: true)` selected on controlled steps | Set `measured_uncompute: false` |
| `seed_not_fresh` | `load_free_leaf_p(mixed_rounding: true, fresh_rng: false)` | Set `fresh_rng: true` or `mixed_rounding: false` |
| `comparator_multiplier_conflict` | HRS comparator paired with `quotient_stream` | Use one comparator or multiplier topology |
| `quotient_has_no_scratch` | `scratch` QFT or driver selected under `quotient_stream` | Remove the `scratch` Fourier selector |
| `ptp_squarer_a2z_refused` | `ptp_squarer_a2z: true` on any board or module (an $A^2 Z$ squarer, not the board's circuit) | Remove `ptp_squarer_a2z` |
| `adaptive_b3_not_a_leaf` | `{"form": "adaptive_b3"}` as `submitted_phase_leaf` or a `compose` `leaf` (adaptive-b3 is a primitive selector, not a leaf) | Remove the leaf; choose `rotations`, `uniform`, `signed_product`, `cma`, `hwp` or `load_free_leaf_p` where the board offers it |
| `sizes_not_board` | `sizes` other than the board's `[{"n": 2048, "work": 2347, "rounds": 4095}]` | Remove `sizes` |
| `error_budget_exceeded` | `pool_ppb` plus the fixed error reservations is not strictly below $\delta / 2$ (`5000000` ppb at $\delta = 0.01$) | Lower the `max_error` values or `pool_ppb`, or omit `pool_ppb` |
| `ptp_tree_refused` | A `tree`, `forest` or `trees` on a PhaseTripleProduct policy | Remove the tree; give the bands |
| `catalytic_cutoff_keeps_no_leaf` | Every catalytic step's `max_leaf_bits` is below the width $l_x + l_z$ of its narrowest PhaseProduct leaf at the board's sizes | Raise `max_leaf_bits` on a step, or omit it |
| `compose_module_program_differs` | A `compose` module's PhaseProduct program differs from the default module's (other than `sliced_add`, `scratch_negation`, `adder` and leaf options) | Give every module the default module's program |
| `widths_not_board` | `widths` / `operand_widths` other than the board's `[2048, 2048]` (PP) or `[2048, 2048, 2048]` (PTP) | Omit them or set them to the board's value |
| `tap_merge_not_offered` | `tap_merge: true` or `u4_merge: true` | Omit them or set them to `false` |
| `compose_ancilla_free_not_offered` | `overflow: "shave"` in a composed design beside an option not offered with it (RULE-282: per-node lists, other leaves and module leaf options, primitives, trees, multipliers other than reference or quotient_stream, quotient-* profiles, kicks or catalysis on step1/step5, the HRS comparator, mlowgate, iqft, provider, preparations) | Drop the option, or set `overflow` to `"grow"` |
| `split_step_compare_not_offered` | `multiplier` names `split_step_compare` (`splitCompare`, the `split_step_compare` topology, or a `split-*` profile) | Omit `multiplier` or set it to `"reference"` |
| `ancilla_free_census_mismatch` | The ForShor-Rust result of an ancilla-free composed design prices a product site off the ancilla-free kernel or with no Toffoli-class cost, or its sites do not add up to its price (RULE-284) | Choose the options RULE-282 offers; keep overflow `"grow"` for the others |
| `not_priced` | The verifier's result for a board and $\delta$ has no complete bill (`Q`, `T` and the Qualtran cross-check) | Choose options that `starter.py price` prices on every board the submission reaches |

## Before you submit

Do the steps in order (native `Submission/policy.json` primary path; use the `--legacy-compat` steps only if submitting a legacy `Policy.lean`).

1. Finish the setup of the section Setup (`python starter.py examples --check`).
2. Ask the human to check the challenge dates on the challenge page (RULE-242).
3. Canonicalize your native submission with `python starter.py emit` and `--hosted` (RULE-257, RULE-260). Confirm zero unknown keys, zero duplicate keys, zero floats, and size within 2 MiB.
4. Price and cold-verify locally with `python starter.py price` and `python starter.py verify` using `--hosted` (RULE-261, RULE-262, RULE-263). Confirm every band shrinks at exact widths and every price uses δ = 0.01 with no flat 11 T per rotation (RULE-161).
5. Place the file at `Submission/policy.json` in the checkout (and optional `Submission/summary.tex` if the human wants it, RULE-258). Confirm that the working tree changes only those regular files and touches zero frozen Epoch `ab1f8887b1b50e56` paths (`evaluation/engine/`, `TableGeneration/`, RULE-211, RULE-259).
6. For a full order-finding design, confirm `"phaseProductEntry"` names a published 40-lowercase-hex PhaseProduct entry and `"experiment"` is absent (RULE-027, RULE-262). Confirm the policy is not a repeat (RULE-018).
7. Run `./forshor check` in the checkout and read the full output (RULE-223).
8. Count the hosted checks of the account in the last hour and in the last day. Make sure that one more is inside Table 12 (RULE-196).
9. Ask the human if you can submit. Tell the human the effects of `./forshor submit` (RULE-206).
10. Run `./forshor submit` only after the human asks (RULE-206).
11. Check that the pull request changes only the allowed submission files (RULE-004, RULE-259).
12. Run `./forshor status --watch` until the check ends (RULE-226).
13. Tell the human the outcome, the exact message, the `ForShor-Rust` provenance and cost basis, and the checks that you did not run (RULE-233, RULE-265).
