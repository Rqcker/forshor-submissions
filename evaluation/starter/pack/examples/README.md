# Examples

For the order-finding challenge, compare **Q × T for one complete quantum circuit run** in the multiplicative group of integers modulo N. Standalone PhaseProduct and PhaseTripleProduct rows measure individual product circuits instead.

`python3 starter.py examples --check [--binary /path/to/forshor]` runs every native `ForShor-Rust` example listed in `examples_rust.json`, executing fail-closed validation, `ForShor-Rust` pricing, and `forshor --seal` / `forshor --verify` cold replay.

The challenge starts from the three explicit tables of Kahanamoku-Meyer and Yao (2024), arXiv:2403.18006v4, Appendix "Parallel sequences" (PhaseProduct `k = 3`; PhaseTripleProduct `k = 3` and `k = 4`), together with ForShor's shipped Toom-3 and Karatsuba reference tables for the mixed tree template. No archive or DP-library table is included in the pack.

## Native `ForShor-Rust` Examples (`examples_rust.json`)

| File | What it is |
|---|---|
| `../templates/pp_submission.json` | PhaseProduct starting submission (`board: "pp"`, KMY `k = 3`, threshold `81`, exact widths). |
| `../templates/ptp_submission.json` | PhaseTripleProduct starting submission (`board: "ptp"`, KMY `k = 4`, threshold `520`, exact widths). |
| `../templates/full_design_submission.json` | Full order-finding design submission (`board: "full"`, `experiment: true` for local testing, semiclassical readout + approximate `data` QFT `"25e-5"`). |
| `../templates/tree_submission.json` | PhaseProduct recursion-tree submission (`board: "pp"`, shipped mixed Toom-3 / Karatsuba preorder tree). |
| `../templates/ancilla_free_submission.json` | Ancilla-free PhaseProduct submission (`board: "pp"`, KMY `k = 3`, `overflow: "shave"`, $Q = 4{,}096$). |
| `summary.tex` | Self-contained template for the optional LaTeX summary (`Submission/summary.tex`, or `TableGeneration/Submission/summary.tex` under `--legacy-compat`). Never compiled or executed. |

## Legacy Epoch `ab1f8887b1b50e56` Fixtures (`examples.json`, `--legacy-compat`)

When the pack is built with `build_starter_pack.py --legacy-engine`, `python3 starter.py examples --check --legacy-compat` reproduces the historical Epoch `ab1f8887b1b50e56` Python/Qualtran outputs in `expected/*.json` for:

- `starting_pp.policy.json`, `starting_ptp.policy.json`, `declared_ladder_ignored.policy.json`
- `forshor_dropin.policy.json`, `forshor_upstream_scan.policy.json`
- `forshor_readout_design.policy.json` and `forshor_readout_design.Policy.lean`
- `board_snapshot.json` (the starting rows at $\delta = 0.01$ when built; live rankings are on ForShor.ai).
