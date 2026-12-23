# Starter pack: source and build

`pack/` holds the hand-written files of the participant starter pack (`README.md`, `SUBMISSION_FORMAT.md`, `SKILL.md`, `AGENT_RULES.md`, `requirements.txt`, `forshor-rust.pin.json`, `starter.py`, `harness/VERIFICATION.md`, `harness/LEAN_CHECKS.md`, canonical native JSON templates `templates/*_submission.json`, legacy templates `templates/{Policy.lean,tree.Policy.lean,LICENSE.forshor}`, and examples).

`build_starter_pack.py` supports two build modes:

1. **Default — Lightweight `ForShor-Rust` pack (`vendor/vendor_rust.json`):**
   Assembles the native `Submission/policy.json` starter pack targeting **`https://github.com/zapatacomputing/ForShor-Rust`** (`forshor-rust.pin.json`). Zero vendored Python/Qualtran engine, zero Lean trees, zero third-party pip packages (Python 3.11+ standard library only). When `--binary PATH` (or `FORSHOR_RUST_BIN`) is passed, it pins `examples/expected_rust/*.json` and runs `starter.py examples --check`.
2. **Legacy Epoch `ab1f8887b1b50e56` replay (`--legacy-engine`, `vendor/vendor.json` + `vendor/epoch.py` + `engine_wording.json`):**
   Reproduces the historical Python/Qualtran starter pack from `evaluation/engine` (Kahanamoku-Meyer and Yao 2024 tables only — no archive tables, DP library, seeded policies, or `BestKnown`), copies the frozen Epoch `ab1f8887b1b50e56` readout/QFT rules byte for byte per `vendor/vendor.json`, and pins `examples/expected/*.json`.

**The pack starts from the Kahanamoku-Meyer and Yao (2024) tables (plus ForShor's shipped Toom-3/Karatsuba tree template) and nothing else.** Nothing under `evaluation/engine/` is touched by the pack build.

```sh
# 1. Build the default lightweight ForShor-Rust starter pack
python evaluation/starter/build_starter_pack.py --out <dir> [--binary /path/to/forshor]

# 2. Build the legacy Epoch ab1f8887b1b50e56 replay pack
python evaluation/starter/build_starter_pack.py --legacy-engine [--seed <epoch-input.json>] --out <dir> --python <python with requirements-legacy.txt>

# 3. Run the starter-pack test suite (pytest or standalone scripts)
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=evaluation:scripts/ci python -B -m pytest -p no:cacheprovider evaluation/starter/
python evaluation/starter/test_pack_docs.py <dir>/forshor-challenge-starter
python evaluation/starter/test_pack_kmy_only.py <dir>/forshor-challenge-starter.zip --python <python>
python evaluation/starter/test_pack_point_order_alias.py <dir>/forshor-challenge-starter --python <python>
python evaluation/starter/test_pack_ancilla_free.py <dir>/forshor-challenge-starter --python <python>
python evaluation/starter/test_pack_validation.py <dir>/forshor-challenge-starter --python <python>
python evaluation/starter/test_pack_multi_table_same_k.py <dir>/forshor-challenge-starter --python <python>
python evaluation/starter/test_pack_matches_seed.py <dir>/forshor-challenge-starter.zip <epoch-input.json> --python <python>
python evaluation/starter/test_pack_local_pricing.py <dir>/forshor-challenge-starter.zip --python <python>
```

Keep `vendor/vendor.json`, `vendor/epoch.py`, and `engine_wording.json` untouched so historical Epoch `ab1f8887b1b50e56` replay remains bit-identical.
