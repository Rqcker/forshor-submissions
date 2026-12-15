# Windowed order-finding: proposed challenge

The [reference point](windowed-reference.json) is a single order-finding run, not a factorization probability or an accepted submission. It uses the original source-model pricing and its own error bound. Its position on the full-run plot is for comparison only. The display tolerance selects the chart, not a new pricing calculation. The reference includes 6,237 retained wires, 27 exponent wires, 522,240 lookup wires and 358,579 additional arithmetic wires at the peak.

## What the fixed proof covers

The [ForShor reference](https://github.com/VerifiedQC/ForShor/tree/88cc46df083d52d55a1b5496d3f219e172d6b7cc/ForShor/Extensions/VE2) checks the chronological measurement record, its normalization, the decoder and the charges for the same run. In `V9Physical.lean`, `selected31_physical_order_recovery` assumes `Words.WordAccuracy`: each synthesized rotation word meets its stated operator-norm error, including spectator wires. Under that assumption the total variation distance is at most 0.0046373 and complete continued-fraction search recovers the exact order with probability at least 0.0086 per shot. The 0.9927 lower bound in `V9PhysicalEkera.lean` additionally requires `EkeraThm3` for the chosen postprocessor. These are conditional model results, not measurements on a device.

The first harness case will be maintainer-run and unranked. It must select this construction explicitly, reproduce the resource counts independently, and reject a mismatched schedule, decoder, proof, or charge. The participant route below is a proposal.

## First participant task

Choose the most-significant-first window schedule and the two- and three-input multiplication policies for the fixed 2,048-bit modulus, base 51 and 4,096 exponent bits. Begin with the reference schedule: fourteen 27-bit windows then 143 26-bit windows. Hold the coefficient convention, shared lookup, guard, readout cutoff, rotation accuracy and recovery procedure fixed until each alternative has its own accounting and proof. Recompute coefficients when changing widths. Do not substitute another leaf cost into the reference.

## Admission before ranking

1. ForShor checks the ordered schedule, lookup addresses, low-first cleanup, restored workspace and oldest-first feed-forward. Verify normalization and the exact-order event on the physical record. An order multiple is insufficient. Keep synthesis accuracy explicit and a stronger conditional recovery theorem separate.
2. The verifier binds a participant's policy, actual emitted program, classical decoder, theorem hypotheses, error ledger and resource record to one immutable revision. Require the original total variation ceiling of 1/200 per shot. Sum synthesis and preparation errors once. Reject missing guards, reversed feedback, incorrect register order, a changed base or a mismatched circuit even when totals coincide.
3. Independently reproduce worst-case T gates and peak simultaneously live logical qubits, including preparation and inverse preparation, lookup storage, temporary products, measurements and retained outputs. Replay the reference and reject a missing workspace or omitted gate. Check small instances independently before counting at full width.
4. Proposed score: peak logical qubits times worst-case T gates per execution, with a separate ranking until success conditions and costing match the full-run board. Show both axes, the error guarantee and assumptions. The reference never changes the leader, prize, ranking history or frontier. Publish only after independent reproduction, matched positive and negative tests and an approved scoring contract.
