# Windowed order-finding: proposed challenge

The [reference point](windowed-reference.json) is a single order-finding run, not a post-processing probability or an accepted submission. It uses the original source-model pricing and its own error bound. Its position on the full-run plot is for comparison only. The display tolerance selects the chart, not a new pricing calculation. The reference includes 6,237 retained wires, 27 exponent wires, 522,240 lookup wires and 358,579 additional arithmetic wires at the peak.

## What the fixed proof covers

The [ForShor reference](https://github.com/VerifiedQC/ForShor/tree/6230a6a4981a3395f9d195edd571e5e3b91863c9/ForShor/Extensions/VE2) checks the chronological measurement record, its normalization, the decoder and the charges for the same run. In `V9Physical.lean`, `selected31_physical_order_recovery` assumes `Words.WordAccuracy`: each synthesized rotation word meets its stated operator-norm error, including spectator wires. Under that assumption the total variation distance is at most 0.0046373 and complete continued-fraction search recovers the exact order with probability at least 0.0086 per shot. The 0.9927 lower bound in `V9PhysicalEkera.lean` additionally requires `EkeraThm3` for the chosen postprocessor. These are conditional model results, not measurements on a device.

The first harness case will be maintainer-run and unranked. It must select this construction explicitly, reproduce the resource counts independently, and reject a mismatched schedule, decoder, proof, or charge. Once hosted publication is enabled, verified windowed order-finding submissions compete in the same unified order-finding leaderboard and same plots as standard ForShor order-finding submissions (never a separate board). The participant route below describes the schedule format.

## Preview a schedule locally

Run `./forshor windowed-check docs/references/windowed.Policy.lean` with Python 3.12 or newer. This reads a single bounded declaration as data. It needs neither a GitHub login nor a compiled circuit. For a different proposal, copy the example, edit `submittedWindows`, and pass that path to `windowed-check`.

Each pair is `(repetitions, width in bits)` in execution order. For instance, `[(14, 27), (143, 26)]` covers 4,096 exponent bits in 157 windows. Grouping equivalent runs differently preserves the schedule identity. Reordering windows changes it. The version fixes the base, modulus, arithmetic, lookup, precision, feedback and decoder. No tables, gate traces, prices, executable declarations or proof claims belong in this file.

`reference-match` means the schedule matches the only reviewed case. `new-schedule-needs-proof` means the file is well-formed but has no matching proof or score. Neither status is admission. The normal verifier rejects these proposals while participant support is pending. Do not send a preview through `./forshor submit`.

### Compare an alternate schedule

Use `./forshor windowed-check MyWindows.lean --forshor PATH` with a local ForShor checkout at the reference commit above. The estimator reads the pinned Git objects. The current hardware model needs each width to be **9 through 27**: seven low lookup bits, at least two high bits so the swap network has a helper, and a fixed 27-wire pool. For example, `[(256, 16)]` uses 256 windows. `plan.sourceModel` reports the T count and estimated peak, including the full pool even on shorter addresses. `plan.rows` gives the chronological feedback offset, exponent offset, digest of the ordered modular multipliers and body cost of each window. The implementation never enumerates all lookup addresses.

`--lean-witness` emits a separate Lean file for the private `ParticipantRun` module. It uses only validated numbers, not executable text from the proposal. Generating the file is not a proof check. The target binds the schedule, joint coefficient table, native measurement slots, T and allocation summary to the same lowered run with the fixed hardware. It does not certify physical input preparation, error or order-recovery probability. Reordering the same widths preserves total T but changes the provider plan.

The separate maintainer command `python3 evaluation/harness/windowed_verify.py docs/references/windowed.Policy.lean --forshor PATH --proofs PATH` replays recorded evidence for the pinned reference. The trusted operator supplies the ForShor checkout and six original Lean transcripts (`erase`, `mass`, `logical`, `tape`, `charges`, `order`, each with a `.log` suffix). The checker reads Git objects at the pinned revision, binds the transcript hashes, verifies provider offsets and checks the recorded decoder, assumptions and exact-order event. It recomputes the phase allocation and T-count tables, signed comparator, lookup, Fourier, preparation, inverse preparation and readout charges. No transcript, price or proof is supplied by a participant.

The command never registers or publishes a result. Exit 0 means a matching reference replay, 1 a refused proposal, 2 an incomplete check. A new construction requires a fresh proof build, reviewed evidence and corresponding charge model.

## First participant task

Choose the most-significant-first window schedule and the two- and three-input multiplication policies for the fixed 2,048-bit modulus, base 51 and 4,096 exponent bits. Begin with the reference schedule: fourteen 27-bit windows then 143 26-bit windows. Hold the coefficient convention, shared lookup, guard, readout cutoff, rotation accuracy and recovery procedure fixed until each alternative has its own accounting and proof. Recompute coefficients when changing widths. Do not substitute another leaf cost into the reference.

## Admission before ranking

1. ForShor checks the ordered schedule, lookup addresses, low-first cleanup, restored workspace and oldest-first feed-forward. Verify normalization and the exact-order event on the physical record. An order multiple is insufficient. Keep synthesis accuracy explicit and a stronger conditional recovery theorem separate.
2. The verifier binds a participant's policy, actual emitted program, classical decoder, theorem hypotheses, error ledger and resource record to one immutable revision. Require the original total variation ceiling of 1/200 per shot. Sum synthesis and preparation errors once. Reject missing guards, reversed feedback, incorrect register order, a changed base or a mismatched circuit even when totals coincide.
3. Independently reproduce worst-case T gates and peak simultaneously live logical qubits, including preparation and inverse preparation, lookup storage, temporary products, measurements and retained outputs. Replay the reference and reject a missing workspace or omitted gate. Check small instances independently before counting at full width.
4. Proposed score: peak logical qubits times worst-case T gates per execution, with a separate ranking until success conditions and costing match the full-run board. Show both axes, the error guarantee and assumptions. The reference never changes the leader, prize, ranking history or frontier. Publish only after independent reproduction, matched positive and negative tests and an approved scoring contract.
