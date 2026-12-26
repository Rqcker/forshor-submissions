# Submission format (strict)

ForShor is a **quantum circuit optimization** challenge. The main board scores one run of a circuit for order finding in the multiplicative group of integers modulo N, $(\mathbb{Z}/N\mathbb{Z})^\times$. For a coprime residue $a$, its order is the smallest positive $r$ such that $a^r \equiv 1 \pmod N$.

Minimize **Q × T** at $n = 2048$ and $\delta = 0.01$, where Q is peak live logical qubits and T is the single-run T-gate count (expected T for methods priced in expectation). The standalone PhaseProduct and PhaseTripleProduct boards score one product circuit each.

The primary submission file is a strict JSON specification at **`Submission/policy.json`** (plus an optional human-readable LaTeX note at **`Submission/summary.tex`**), verified and priced natively by **`https://github.com/zapatacomputing/ForShor-Rust`** (`forshor-rust.pin.json`). Zero edits to frozen `TableGeneration/**` or `evaluation/engine/**` paths are permitted on the native path. Legacy `TableGeneration/Submission/Policy.lean` transition compatibility (`--legacy-compat`) is documented in Appendix A.

---

## 1. Native `Submission/policy.json` Schema (Primary Format)

A native submission is **one strict RFC-8259 UTF-8 JSON object** of at most **2,097,152 bytes (2 MiB)**, stored as a regular file at `Submission/policy.json`.

### Layer-0 Fail-Closed Ingress Rules

Both `python3 starter.py emit` and `ForShor-Rust` enforce these rules before any table or cost check runs:

1. **Regular file, valid UTF-8, non-empty, $\le 2\text{ MiB}$ (`2,097,152` bytes)** (`E:parse-oversized`).
2. **Zero unknown fields** at any object depth (`E:parse-unknown-field`).
3. **Zero duplicate object keys** at any nesting depth (`E:parse-duplicate-key`).
4. **Zero JSON floating-point literals** anywhere in admissibility or submission fields (`E:parse-float`). Write every error allowance and tolerance as a canonical decimal string (e.g. `"1e-2"`, `"25e-5"`), never as `0.01` or `2.5e-4`.
5. **Zero reserved parser keys** (`$serde_json::private::Number` or any `$serde_json::private::*` prefix, `E:parse-private-token`).
6. **Zero non-standard JSON literals** (`NaN`, `Infinity`, `-Infinity`).

### Top-Level Fields

`ForShor-Rust` accepts `1,669,476,977,280+` (`1.669T+`) circuit-design combinations across three boards (`"pp"`, `"ptp"`, `"full"`); `board: "compose"` is the composable wire format for an order-finding design and is scored and published on the Order Finding (`full`) board.

| Field | Boards | Rule |
|---|---|---|
| `schema` | all | Optional string: `"forshor-rust.submission/v1"`. Emitted by the browser builder and accepted by `starter.py` and hosted intake (any other value is refused). |
| `board` | all | Required: `"pp"` (PhaseProduct), `"ptp"` (PhaseTripleProduct), `"full"` (full order finding), or `"compose"` (the composable wire format for an order-finding design, scored and published on the Order Finding `full` board). |
| `request` | `pp`, `ptp`, `full` | Required (except on `board: "full"` when inheriting an unchanged `phaseProductEntry` policy): the product policy object (`mode`, `bands`, optional `tree`, `forest`, `trees`, `exact_widths`, `scratch_negation`, `sliced_add`, `adder`, `overflow`, `slice_policy`, `widths`, `pp_modmul_score`, and ancilla-free node options). |
| `submitted` | `pp`, `ptp`, `full` | Object of typed circuit-design overlays (`{}` for plain/default design). |
| `phaseProductEntry` | `full`, `compose` | 40 lowercase hex digits naming a published PhaseProduct board submission ID. Required for hosted `board: "full"` design submissions and for every hosted `board: "compose"` submission (section 2). |
| `experiment` | `full`, `compose` | Optional boolean `true` for **local exploration only** (cannot be combined with `phaseProductEntry`, refused by hosted intake and `starter.py verify --hosted`). |
| `power_order` | `full`, `compose` | Optional: `"ascending"` (default for coherent) or `"descending"` (required for semiclassical; `"ascending"` with semiclassical refuses as `noncausal_feedback_order`). |
| `delta` | all | Optional string, one of the boards' presets: `"1e-2"` (ranked board default), `"3e-4"`, `"1e-4"`, `"1e-6"`. An exact spelling of a preset's value (`"1/100"`) is that preset; any other value is refused as `delta_not_preset`. Never a JSON float. |
| `multiplier` | `full`, `compose` | Optional multiplier topology string or `{"topology", "profile"}`: `"reference"`, `"quotient_stream"` (and profiles `"quotient-exact"`, `"quotient-catalytic"`, `"quotient-banded-data-catalytic-work"`, `"quotient-fallback-data-catalytic-work"`, `"quotient-step2-fallback"`). Refuses `quotient_stream` with HRS comparator (`comparator_multiplier_conflict`) and refuses `scratch` QFT under `quotient_stream` (`quotient_has_no_scratch`). `quotient_stream` is priced by its verified scratch-free lowering (ForShor-Rust v1.0.2 and later, so v1.1.0; RULE-276). Beside `overflow: "shave"` (an ancilla-free design), `quotient_stream` is taken by its topology alone, without a profile (RULE-282). `"split_step_compare"`, `"splitCompare"` and its profiles `"split-step4-kicks"` and `"split-step2-fallback-step4-kicks"` (and their camelCase forms) are not offered until ForShor-Rust prices them through its refinement check, and are refused as `split_step_compare_not_offered` (RULE-283). |
| `parity_iqft` / `iqft` | `full`, `compose` | Optional direct parity inverse QFT word program `{"cutoff": 1..255, "words": [{"d": 2..cutoff, "negative": "<word>", "positive"?: "<word>"}]}` (coherent readout only; refuses under semiclassical as `measured_has_no_iqft`). |
| `mlowgate` | `full`, `compose` | Optional `forshor.mlowgate/v1` causal circuit overlay (raw document or `{"document", "negation"?: "oneQubit" \| "scratch", "sliced_add"?: bool}`). |
| `transforms` | `full`, `compose` | Optional instance-bound step transforms `{"modulus": "<odd-int>", "base"?: "<unit>", "bases"?: ..., "selective_kick"?: {...}, "catalytic"?: {...}}` over `step1`, `step2`, `step4`, `step5`. A catalytic step's `max_leaf_bits` keeps the PhaseProduct leaves with $l_x + l_z \le$ `max_leaf_bits`; a design whose every catalytic step keeps no leaf at the board's sizes is refused as `catalytic_cutoff_keeps_no_leaf`. |
| `sizes`, `provider`, `preparations`, `pool_ppb`, `shares_ppb`, `limit_ppb` | `full`, `compose` | `sizes`: omit it, or set it to exactly the board's instance `[{"n": 2048, "work": 2347, "rounds": 4095}]` (any other value is refused as `sizes_not_board`), subroutine provider (`"baseline_phase_arith"` \| `"ext_phase_arith"`), verified gradient preparations, and exact ppb pool allocations. |

**Automatic `compose` routing for `board: "full"`:** Any `board: "full"` submission declaring composable axes (`scratch_negation: true`, `step1`/`step5` controlled kicks, `shave` paired with catalytic steps/kicks/leaves, `catalytic` `step4` with `HRS-PP-hybrid`, `leading_bit`/`classic` cuts on `wide`/`carry`/`accum`/`low`, `multiplier`, `hwp`/`load_free_leaf_p` leaves, `mlowgate`, or `parity_iqft`) routes cleanly to `ForShor-Rust`'s `board: "compose"` wire format and is scored and published on the Order Finding (`full`) board. An ancilla-free design (`overflow: "shave"`) on this route takes the reference multiplier or the `quotient_stream` multiplier (by its topology, no profile), no leaf or a rotation-method leaf, catalytic Fourier drivers, and catalysis or selective kicks on `step2` / `step4` only (RULE-282); its panel prints the ancilla-free census ForShor-Rust priced it by in `composeSpec.ancillaFree`, one site per ledger part, each product site on the `internal_borrow` kernel (RULE-284).

**Direct `board: "compose"` schema:** A direct `board: "compose"` submission (scored and published on the Order Finding `full` board) sets `"contract_version": 1`, `"modules"` (`1..8` named product requests, `"leaf"`, signed terminal, or `{"table_from", "request_sha256"}`), `"use"` (mapping active sites `step1`, `step5`, `step2`, `step4`, `data`, `work`, `scratch`, optional `exponent`, and/or `"default"` to module IDs), `"phaseProductEntry"` (the 40-lowercase-hex submission ID of the published PhaseProduct entry the design builds on; a hosted `compose` submission without it is rejected, `phase_product_entry_missing`), optional `"readout"`, `"power_order"`, `"iqft"`, `"comparator"` (`{"kind": "hrs", "step3"?, "scaled"?, "cuts"?}`), `"multiplier"`, `"fourier"`, `"synthesis"`, `"transforms"`, `"primitive"`, `"leaf"`, `"mlowgate"`, `"provider"`, `"preparations"`, `"pool_ppb"`, `"shares_ppb"`, `"limit_ppb"`, and `"sizes"`. Every module runs the default module's PhaseProduct program, the entry `phaseProductEntry` names (same `mode`, `bands`, `overflow`, `exact_widths` and other product options); modules may differ only in their recursion `tree`, `sliced_add`, `scratch_negation`, `adder` and leaf options (`leaf_method`, `max_error`, `max_leaf_bits`, `rest`), otherwise the design is refused as `compose_module_program_differs`. A design whose modules set `overflow: "shave"` is an ancilla-free design: every module shaves, with the reference or `quotient_stream` multiplier (by its topology, no profile), no leaf or a rotation-method leaf, catalytic Fourier drivers, and catalysis or selective kicks on `step2` / `step4` only (RULE-282); its `phaseProductEntry` is an ancilla-free PhaseProduct-board entry of the same points, and its panel prints its ancilla-free census (RULE-284). Any other option beside `overflow: "shave"` is refused as `compose_ancilla_free_not_offered`.

### The `request` Object (Bands, Tables, Trees, Overflow, Adders)

| Field | Rule |
|---|---|
| `mode` | `"PhaseProduct"` (for `board: "pp"` or `"full"`) or `"PhaseTripleProduct"` (for `board: "ptp"`). |
| `bands` | `1` to `4,096` bands, widest first, with non-negative integer `threshold` values strictly decreasing. Different bands may carry different tables of the same `k`. Below the last threshold, the leaf is used. |
| `bands[i].k` | Native integer `2 <= k <= 64` across both `bands` and `tree`, with or without `inv_cert` (`k < 2` or `k > 64` is refused). |
| `bands[i].inv_cert` | Optional (also in the bands of a `compose` module) witnessed integer matrix-inverse C2 certificate `{"inv_t_flat": [<D*D ints>], "scale_d": <non-zero int>}` verified in microseconds by the S5 kernel `forshor-kernel-toomcook-fast` (`goodPointsByInv`). |
| `bands[i].points` | List of `[is_reciprocal: bool, value: int]` pairs in checkpoint consumption order: `[false, z]` denotes integer $z$, `[true, 0]` denotes $\infty$, `[true, m]` denotes $1/m$ ($m \ne 0$). Exact count: `2k - 1` for PP, `3k - 2` for PTP. Distinct and unisolvent. |
| `bands[i].ops` | Non-empty list (`1..65,536`) of integer-encoded reversible operations over registers `0 .. k - 1`: `[0, i, n]` (`shiftL`), `[1, i, n]` (`shiftR`, exact division only), `[2, i]` (`negate`), `[3, dst, src, neg_flag, shift]` (`addScaled` with `dst != src`, `neg_flag` in `{0, 1}`), `[4, i]` (`phaseProduct`). Consumes all points in order and restores all registers. |
| `tree` / `forest` / `trees` | Optional preorder integer array encoding a recursion tree (`0` = leaf, `1` = delegate to `bands`, `2, band_idx, arity, child_0, ...`, with `2k - 1` children), or a forest of `1..64` trees. PhaseProduct only: a PhaseTripleProduct policy is priced from its `bands`, and a `tree`, `forest` or `trees` on it is refused as `ptp_tree_refused`. Siblings are independent and may have different arity `k`. |
| `exact_widths` | Boolean `true` (default, derived exact widths) or `false` (scanned widths on standalone `pp`/`ptp`; refused with `shave`). Declared width ladders are refused as unknown fields. |
| `scratch_negation` | Boolean `false` (default, `oneQubit` negation) or `true` (`scratch` negation, accepted on `pp`, `ptp`, `full` via `compose`, and `compose`; refused with `sliced_add` or `shave`). |
| `sliced_add` | Optional boolean `true` to price each shifted `addScaled` as a bit-sliced adder of width `w2 - sh` (omit when `false`; refused with `scratch_negation` or `shave`). |
| `adder` | Optional `"cuccaro"` (default) or `"gidney"`: the circuit every Toom addition is priced as, one circuit per addition of effective width $e$ ($e = w2 - sh$ under `sliced_add`, else $w2$). `"cuccaro"` (Cuccaro et al. 2004, mod $2^e$): $2e - 3$ Toffoli and $1$ clean ancilla. `"gidney"` (Gidney 2018): $e - 1$ temporary ANDs and $e - 1$ clean ancillas held during the addition. An explicit `"cuccaro"` is the omitted field. Accepted on `pp`, `ptp`, `full` and in each `compose` module (a module may differ from the entry it names in its `adder`). Any other value is refused as `adder_not_offered`; `"gidney"` beside `overflow: "shave"` is refused as `shave_options` (the ancilla-free product adds with its own Cuccaro halves and a borrowed carry). |
| `overflow` | `"grow"` (default), `"shave"` (ancilla-free internal borrowing: `4,096` live qubits for plain 2,048-bit PP, $\le 6{,}144$ for PTP), or a per-node list of `"grow"`/`"shave"` for mixed trees. |
| `pp_modmul_score` | Optional boolean `true` on `PhaseProduct` to emit the additive single-product modular-multiplication score $T_{\mathrm{pp}} = T_1 + T_2 + 2T_4 + T_5$ alongside standalone PP metrics (refused on PTP as `pp_modmul_requires_pp`). |
| `widths` / `operand_widths`, `controlled`, `control`, `masked`, `slice_policy`, `tap_merge`, `cnot_taps`, `external_borrow`, `kick_form` | Optional extended product options: explicit operand widths (`2` for PP, `3` for PTP, each exactly the board's `2048`: `[2048, 2048]` / `[2048, 2048, 2048]`; any other value is refused as `widths_not_board`), control wires (`0..64`), custom PTP `shave` slice policy, and ancilla-free node controls (AF node options refuse on grow-only overflow as `shave_node_options`; merged controlled taps, `tap_merge` or `u4_merge` set to `true`, are not offered and are refused as `tap_merge_not_offered`). |

### Canonical Native Examples

All seven canonical starter templates ship under `templates/` and pass `starter.py emit`, `starter.py price`, and `starter.py verify`:

1. **PhaseProduct (`templates/pp_submission.json`):** `board: "pp"`, KMY (2024) `k = 3` table at threshold `81`, `exact_widths: true`, `overflow: "grow"`, `submitted: {}`.
2. **PhaseTripleProduct (`templates/ptp_submission.json`):** `board: "ptp"`, KMY (2024) `k = 4` table at threshold `520`, `exact_widths: true`, `overflow: "grow"`, `submitted: {}`.
3. **Full Order-Finding Design (`templates/full_design_submission.json`):** `board: "full"`, `submitted_readout: "semiclassical"`, approximate `data` QFT at `max_error: "25e-5"` (uses `"experiment": true` locally; replace with `"phaseProductEntry"` before submitting).
4. **Recursion Tree (`templates/tree_submission.json`):** `board: "pp"`, shipped Toom-3 + Karatsuba bands with preorder `tree: [2, 0, 5, 1, 2, 1, 3, 1, 0, 1, 1, 0, 2, 0, 5, 1, 1, 1, 1, 1]`.
5. **Ancilla-Free PhaseProduct (`templates/ancilla_free_submission.json`):** `board: "pp"`, KMY (2024) `k = 3`, `overflow: "shave"`, exact live peak $Q = 4{,}096$.
6. **Composable Extended Order Finding (`templates/compose_extended_submission.json`):** `board: "compose"`, `contract_version: 1`, the two KMY bands of the published PhaseProduct entry it names (`"phaseProductEntry": "902ecd43ff76a15b03a91e4221bdb7dc244c3f08"`: `k = 3` at threshold `40` and `k = 2` at threshold `18`) with `scratch_negation: true`, `multiplier: "reference"`, semiclassical readout (`power_order: "descending"`), approximate `data` + catalytic `work` QFTs (`max_error: "2e-7"`, fitting all 4 $\delta$ presets), and coherent `hwp` leaf (`r_cap: 8`, `measured_uncompute: false`). The `hwp` leaf is priced only in the order-finding run, so it is part of the design and the entry it names has no leaf (see below). Publishable as it is, once per participant; scored and published on the Order Finding (`full`) board.
7. **Order-Finding Design on a Published Entry (`templates/compose_on_entry_submission.json`):** `board: "compose"`, the same semiclassical reference-multiplier design and QFTs as template 6 without its `hwp` leaf and scratch negation, on the policy of the same published PhaseProduct entry (`"phaseProductEntry": "902ecd43ff76a15b03a91e4221bdb7dc244c3f08"`: its two KMY bands, `k = 3` at threshold `40` and `k = 2` at threshold `18`). Publishable as it is, once per participant; scored and published on the Order Finding (`full`) board.

#### What `phaseProductEntry` must name

A `compose` design takes a published PhaseProduct-board entry as its input and adds an order-finding design to it, so the publisher checks the entry against the design before anything is archived, and refuses with the code in brackets:

- the entry is published (`R:pp-input-unknown`), not retired (`R:pp-input-retired`), on the PhaseProduct board (`R:pp-input-board`);
- its policy is the design's module policy: the same bands, points and operations (`R:pp-input-policy`);
- the entry certifies the design's PhaseProduct program, not the kind of each module. Every module runs the entry's program (RULE-279), and each module may still choose its own kind for the step it serves: its kernel (`sliced_add`, `scratch_negation`), its leaf options (`leaf_method`, `max_error`, `max_leaf_bits`, `rest`) and its `tree`. The design's own `leaf` and `primitive` are the design's too. These choices may differ from the entry's adder, leaf and primitive and from each other's. For example, a design with `sliced_add` and signed leaves on some modules may name an entry priced without the sliced adder or without a leaf. The publisher records these choices as part of the design;
- the design is new for that entry (`R:pp-input-repeat`), and it does not repeat one of your own published rows in every condition. Two of your rows of one policy, the same readout included, are both published when they differ in any condition: the entry they build on, the design (each module's kind included), the leaf, the adder, the negation or the primitive.

Copy the entry's bands from its published panel (`policyJson`) or its archived `Submission/policy.json` into the design's module.

### The `submitted` Design Overlay Object

Leaving `"submitted": {}` gives the default design: coherent readout, exact logical QFT, Ross–Selinger synthesis, and `oneQubit` negation. All circuit-design choices live inside `"submitted"` (or directly on `board: "compose"`, the order-finding wire format scored on the `full` board) with strict typed schemas:

| Key in `submitted` | Boards | Accepted schema / values |
|---|---|---|
| `submitted_readout` | `full` | `"coherent"` (default) or `"semiclassical"` (measures & reuses one exponent qubit across 4,095 rounds, saving ~4,094 live qubits). |
| `submitted_full_run` | `full` | `{"schema": "forshor.full-run-selection/v1", "design": {"schema": "forshor.design-local/v1", "qft": {...}, "synthesis": {...}, "phase_product": {...}}}` (or `{"schema": "forshor.full-run-selection/v1", "profile": "reference"}`). |
| `...design.qft.<family>` | `full` | Families: `data`, `work`, `scratch` (not with HRS comparator or `quotient_stream`), `comparator` (with HRS comparator), `exponent` (coherent only). Each sets `backend` (`"ross_selinger"` \| `"catalytic"`), `target` (`"exact"` \| `"approximate"` with canonical `max_error: "<units>e-<scale>"`), and/or `rotation_backend` (`"ross_selinger"` \| `"fallback"` \| `"mixed_fallback"` \| `"direct"`). |
| `...design.synthesis` | `full` | `{"global": "<method>"}` where `<method>` is `"ross_selinger"`, `"fallback"`, `"mixed_fallback"`, or `"direct"`. |
| `...design.phase_product.<step>` | `full` | Steps `step1`, `step2`, `step4`, `step5`: `{"backend": "catalytic", "max_error": "<units>e-<scale>", "max_leaf_bits"?: k}` (including `step4` with HRS comparator via `compose`; a step keeps only the leaves with $l_x + l_z \le k$, and a `compose`-priced design whose every catalytic step keeps none is refused as `catalytic_cutoff_keeps_no_leaf`), `{"backend": "selective_kick", "max_gradient_bits": b}` ($4 \le b \le 32$, all 4 steps including controlled `step1`/`step5`), or `{"backend": "<method>"}`. |
| `submitted_comparator` | `full` | `"scratch"` (default) or `"HRS-PP-hybrid"` (streamed comparator eliminating the 4,398-qubit scratch register; refuses with non-reference `multiplier` as `comparator_multiplier_conflict`). |
| `submitted_hybrid_step3` | `full` | `"flag_carry"` (with HRS comparator; omit default `"borrowed_helper"`). |
| `submitted_hybrid_approx_ct` | `full` | `{"schema": "forshor.hybrid-approx-ct/v2", "<slot>": {"cut": "truncated" \| "leading_bit" \| "classic", "t" \| "m": N}}` across all 7 slots `t1`, `t2`, `t5`, `wide`, `carry`, `accum`, `low` ($4^7$ full cut space with HRS comparator). |
| `submitted_scaled_catalytic_route` | `full` | `"B-Y"`, `"B-ext"`, or `"B-pp"` (with HRS comparator; omit default `"A"`). |
| `submitted_aqft_driver` | `full` | `{"schema": "forshor.aqft-driver/v1", "<role>": {"choice": "classic" \| "arithmeticCT" \| "directCT", "m" \| "t": N}}` over roles `work`, `dataCarry`, `scratch`. |
| `submitted_phase_leaf` | `pp`, `ptp`, `full` | `{"schema": "forshor.phase-leaf/v1", "form": "rotations", "method": "fallback" \| "mixed_fallback" \| "direct"}`, `{"form": "uniform"}` (PP, PTP, full), `{"form": "signed_product"}` (PP, full), `{"form": "cma", "max_error": "<units>e-<scale>", "max_leaf_bits"?: k, "rest"?: "<method>"}` (PP, full), `{"form": "hwp", "r_cap"?: 1..4096, "measured_uncompute"?: bool}` (PP, PTP, full/compose; on PP and PTP it is priced on the uncontrolled product, where `measured_uncompute: true` is allowed at 4 T per HW Toffoli; refused on controlled steps as `measure_under_control`), or `{"form": "load_free_leaf_p", "catalyst_bits": 4..64, "mixed_rounding"?: bool, "fresh_rng"?: bool}` (PP, PTP, full/compose; `mixed_rounding: true` prices an expected T with `cost_basis: "MODEL"`, and with `fresh_rng: false` is refused as `seed_not_fresh`). On PP and PTP these two leaves are priced by ForShor-Rust v1.1.0, the release of the current epoch. `adaptive_b3` is not a leaf on any board or in `compose`: ForShor-Rust offers adaptive-b3 only as a primitive selector (backend `"adaptive-b3"`), and a leaf `{"form": "adaptive_b3"}` is refused as `adaptive_b3_not_a_leaf`. |
| `submitted_primitive` | `pp`, `ptp`, `full` | `{"schema": "forshor.primitive-selection/v1", "backend": "catalytic-b2" \| "adaptive-b3", "scope": "pp" \| "ptp"}` (cannot coexist with `submitted_phase_leaf`: `exclusive_primitive_leaf`). Backend `"catalytic-b2"` is the uniform B2 kick at the walk's sites; on an ancilla-free (`overflow: "shave"`) PhaseProduct or PhaseTripleProduct walk it is that walk's own B2u kick form (ForShor `KickForm.formOf`), which spends one kick on each pair parity and one on each qubit's merged phase where the plain walk spends three rotations on each controlled phase, and `{"form": "uniform"}` selects the same circuit there. On the PhaseTripleProduct walk every kick form also holds one clean transient qubit for the slices' controlled blocks: Q is the three operands, that qubit, and the catalyst with its carries. Backend `"adaptive-b3"` ranks on `pp`, `ptp` and in an order-finding design (`full`, `compose`) wherever ForShor-Rust builds its circuit: its T is the pinned atlas's expected count over the probe sites, rounded up once, and the result says so (`T_kind: "expected"`). Where a design's probe sites exceed what the pinned atlas certifies at the run's `delta`, it is refused as `kick_b3_atlas`: that is a statement about the atlas, not about ranking, and the refusal states the design's sites, the atlas's bound and the budget the design would need. A PhaseProduct submission is also ranked on the Order Finding board, which runs the entry inside a full order-finding run: where that run's sites exceed the bound although the entry's do not, the boards that price publish and the order-finding row is not published, with those figures shown beside the result. |

All error allowances (`qft` approximate families, catalytic `phase_product` steps, `cma` leaf ceiling, hybrid cuts, and driver cuts) draw from the single exact synthesis pool $\delta / 2$ (`5e-3` at $\delta = 0.01$) and must sum strictly below $\delta / 2$. On an order-finding design (`board: "compose"`, or a `full` design that routes to it) the rotation pool is part of that ledger: `pool_ppb` plus every fixed reservation (`fourier` / `qft` `max_error`, catalytic `max_error`, leaf `max_error`, and whatever ForShor-Rust charges for driver cuts, comparator cuts, leaves, preparations and an IQFT) is strictly below $\delta / 2$ (`5000000` ppb at $\delta = 0.01$). The budget is exact: the ledger is the sum of every item's own error bound (the triangle inequality over the items, as rationals; ForShor-Rust reports it as `error.exact.total_units`, in units of $10^{-60}$), compared strictly with $\delta / 2$. It is not a sum of per-item whole-ppb ceilings, so a design whose items sum to just under $\delta / 2$ fits even when its rounded-up ceilings (`combined_ceiling_ppb`) reach it. An omitted `pool_ppb` is $\delta / 2$ less those reservations less 1 ppb; a declared `pool_ppb` that does not fit, or reservations that alone reach $\delta / 2$, are refused as `error_budget_exceeded`. A $\delta$ preset whose budget the reservations do not fit is not evaluated.

---

## 2. Order-Finding `phaseProductEntry` Rule and Optional `Submission/summary.tex`

**An order-finding submission takes a PhaseProduct-board entry as its input.** Any `board: "full"` submission declaring an order-finding design (`submitted_readout: "semiclassical"`, `submitted_comparator: "HRS-PP-hybrid"`, `submitted_full_run`, `submitted_aqft_driver`, or `power_order: "descending"`) keeps the exact bands/tree/product options of an entry already published on the PhaseProduct board (any participant's, your own included) and names it via:

```json
"phaseProductEntry": "<40-lowercase-hex-submission-id>"
```

- Local experimentation without a published parent uses `"experiment": true` (never both `experiment` and `phaseProductEntry`). Hosted intake refuses `"experiment": true`.
- A `board: "compose"` submission is always an order-finding design: it names its PhaseProduct entry the same way, and a hosted `compose` submission without `phaseProductEntry` is rejected before anything is recorded.
- A plain `board: "pp"` submission without order-finding design overlays omits `phaseProductEntry` and enters both the PhaseProduct board and its plain order-finding row.

**Optional LaTeX summary (`Submission/summary.tex`).** A pull request may change `Submission/policy.json` and optionally `Submission/summary.tex`, and nothing else:

- Regular file (not a symlink or directory), valid UTF-8, non-empty, at most **100 KiB (`102,400` bytes)**, with no control characters except tab, LF, and CR.
- Never compiled, rendered, or executed by any harness or CI job (`\write18`, `\input` of local files are ignored/unused); never affects verification, pricing, or rank.
- Cannot be submitted without `Submission/policy.json` ("a submission needs a policy"). Template: `examples/summary.tex`.

---

## 3. Resource Model and Pricing (`Q × T` at $n = 2048$, $\delta = 0.01$)

Every board ranks by **Q × T** (lower is better) at $n = 2048$, $\delta = 0.01$:

- **Q (peak live logical qubits):** exact live-qubit peak across the recursion and order-finding schedule (base registers plus active workspace, plus catalyst register width $b$ when catalytic, plus 1 shared measured ancilla when `fallback` or `mixed_fallback` is active).
- **T (single-run T-gate count):** logical gate ledger with Gidney adders ($4(w - 1)$ T), And/Toffoli/CSwap ($4$ T), `oneQubit` negation (complement + Gidney one-ancilla increment: $12w - 28$ Toffolis for even $w$, $10w - 18$ for odd), Qualtran digital-product leaf (PP) and digital triple-product leaf (PTP).
- **Rotation synthesis:**
  - Default **Ross–Selinger** (`FIT`): $3.075 \log_2(1/\varepsilon) + 0.86$ T per rotation at $\varepsilon = 0.5\delta / R$ (never a flat `11` T).
  - **KLMPP `fallback` / `mixed_fallback`** (`MODEL` / expected T, capped at `S2`): $1.03 \log_2(1/\varepsilon_\diamond) + 5.75$ and $0.53 \log_2(1/\varepsilon_\diamond) + 4.86$ at $\varepsilon_\diamond = 2\varepsilon$, with `+1` measured ancilla. Mixed fallback assumes a fresh, independent random draw at every rotation on every shot.
  - **`direct`** (`BOUND` / expected T): measured upper-95% mean T over certified Clifford+T words from the pinned table.
- **4-$\delta$ fan-out:** `ForShor-Rust` evaluates every design across all four error-budget presets (`1e-2`, `3e-4`, `1e-4`, `1e-6`). A board shows a submission at all four presets, or at `1e-2` alone: when any tighter preset's budget does not fund the design (fixed `max_error` reservations, a leaf's or primitive's own rounding error, or a composed run's combined ceiling not strictly inside $\delta / 2$), the verification and the published rows are `1e-2` alone, on every route.
- **Qualtran cross-check:** `forshor-cost::circuit_ir` emits summary `forshor.circuit_ir/v1` records. Qualtran `CompiledCircuitIrBloq` checks each summary record at $\Delta Q = \Delta\text{Toffoli+And} = \Delta\text{Rot} = \Delta T = 0$.

---

## 4. Verification, Assurance, and Check Outcomes

See `harness/VERIFICATION.md` for the four-tier verification boundary of `zapatacomputing/ForShor-Rust`:
- Verus proves `16` Layer-1 crates (`634` checks, `147/147` mutants).
- Charon and Aeneas extract `6` Layer-1 crates to Lean 4 (`v4.36.0`, `0` `sorry`, standard axioms only).
- Charon and Aeneas do not extract Layer-2 or Layer-3 lowering and pricing to Lean 4.
- `forshor --seal` and `forshor --verify` enforce SHA-256-sealed `FS5` cold replay.
- `ForShor-Rust` enforces mechanical `S0`–`S5` assurance ceilings and refuses promotion with `E:assurance-promotion`.

### Outcome Classes (Rejection vs. Stop vs. Pass)

| Outcome | What it means | Recognizable wording | What to do |
|---|---|---|---|
| **Rejected** | Submission examined and does not qualify (schema, table identity, threshold, budget, or contract failure) | **Rejected: proof check failed** or **Rejected: submission not accepted**, or `ForShor-Rust` `E:*` refusal | Fix the named rule and re-verify before resubmitting |
| **Limit** | Runner memory or time cap reached before completion | **Stopped: memory limit reached.** or **Stopped: time limit reached.** ("This is not a verdict on your policy.") | Retry; never report as refusal or pass |
| **Tool stop** | Toolchain, download, or runner fault | **Verification could not complete (not a verdict on your policy)** | Retry; report if repeated |
| **Deterministic stop** | Verifier hits a repeatable internal stop on this input | **Verification stopped (deterministic)** | Do not retry unchanged; change per detail or report |
| **Pass** | Verification and cold replay succeeded | `Local verification passed.` / `Verification passed` | Proceed to publication check (`Submission accepted and published`) |

---

## 5. Submitting

1. Validate and canonicalize: `python3 starter.py emit my_submission.json --hosted --out Submission/policy.json`.
2. Price and cold-verify: `python3 starter.py price Submission/policy.json` and `python3 starter.py verify Submission/policy.json --hosted --seal receipt.fs5`.
3. In a clone of `zapatacomputing/forshor-submissions`, place `Submission/policy.json` (and optional `Submission/summary.tex`). Never modify frozen Epoch `ab1f8887b1b50e56` paths (`evaluation/engine/**`, `TableGeneration/**`, `lakefile.lean`, `lake-manifest.json`, `lean-toolchain`, `PROVENANCE.md`, `leaderboard/**`).
4. Run `./forshor check` locally (zero quota).
5. Only after explicit human approval, run `./forshor submit` to push a branch to your fork and open the PR against `zapatacomputing/forshor-submissions/main`. CI downloads the SHA-256-pinned `ForShor-Rust` release tarball (< 5 s), verifies, cross-checks Qualtran ($\Delta = 0$), publishes as `<handle>_sub<N>` (Apache-2.0; `forshor` handle reserved), and closes the PR without merging.

---

## Appendix A. Legacy Transition Compatibility (`--legacy-compat`, `Policy.lean`, and Table Policy JSON)

During the transition deprecation window, existing `TableGeneration/Submission/Policy.lean` submissions remain accepted through `--legacy-compat`, which lexically translates canonical `Policy.lean` declarations into `ForShor-Rust` JSON in pure Python with zero Lean invocation on PR runners.

- **Legacy site table policy JSON** (consumed by `starter.py price --legacy-compat`, `starter.py template --legacy-lean`, and `starter.py emit --from-table`):
  - One JSON object (UTF-8, at most 2,000,000 bytes), or `{"policy": {...}}` / `{"policies": [...]}` (at most 8 policies per file), with `name` (Optional, at most 200 characters), `mode`, and `bands` (`threshold`, `k`, `point_order` or `pointOrder`, `operations`).
  - Legacy table JSON cannot carry circuit-design keys (`readout`, `submittedDesign`, `qft`, `modmul`, `synthesis`, `slicedAdd`, `submittedOverflow`, etc.); any such key is refused with `table policy JSON cannot select circuit design options (<keys>); use the supported Lean policy interface`.
  - Use `python3 starter.py emit my_table_policy.json --from-table --board pp --out Submission/policy.json` to migrate any legacy table JSON directly to native `Submission/policy.json`.
- **Legacy `Policy.lean` generation (`--legacy-lean`):**
  - `python3 starter.py template my_policy.json --legacy-lean --out Policy.lean` emits `TableGeneration/Submission/Policy.lean` (`templates/Policy.lean`, `templates/tree.Policy.lean`) for `--legacy-compat` transition workflows only.
  - Historical Epoch `ab1f8887b1b50e56` Lean checks are archived in `harness/LEAN_CHECKS.md`.
