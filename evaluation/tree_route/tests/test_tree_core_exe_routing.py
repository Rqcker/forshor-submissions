"""Which ForShor executable the tree route builds and runs: `forshor_tree_policy_submission_core` (no HRS hybrid in its import closure) or the
original. `scripts/tree_copy.py:core_exe_for` decides; `verify.Lake` carries the answer. Lean is stubbed.

Each test names the production change that would fail it."""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

EVALUATION = Path(__file__).resolve().parents[2]
REPO = EVALUATION.parent
for path in (EVALUATION, REPO):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))

from tree_route import starter, verify  # noqa: E402

TWIN = "lean_exe forshor_tree_policy_submission where\n  root := `A\n\nlean_exe forshor_tree_policy_submission_core where\n  root := `B\n"
OLD = "lean_exe forshor_tree_policy_submission where\n  root := `A\n"


def as_guard(fn):
    """`Lake._run` runs its command under `tree_route.guard.run` and reads its record; this stands a `subprocess.run`-style stub in for it."""
    def run(args, **kw):
        done = fn(args, **kw)
        return {"returncode": done.returncode, "outcome": None, "reason": None, "signal": None, "stdout": done.stdout,
                "stderr": done.stderr, "seconds": 0.0}
    return run


def test_the_lake_wrapper_builds_and_runs_what_it_was_told(monkeypatch, tmp_path):
    # fails if `Lake.build`/`Lake.exe` go back to the module constants
    seen = []
    monkeypatch.setattr(verify.guard, "run", as_guard(lambda args, **kw: seen.append(list(args)) or subprocess.CompletedProcess(args, 0, "", "")))
    for core, build, exe in ((False, ["TreePolicySubmission", "forshor_tree_policy_submission"], "forshor_tree_policy_submission"),
                             (True, ["TreePolicySubmission", "forshor_tree_policy_submission_core"], "forshor_tree_policy_submission_core")):
        seen.clear()
        lake = verify.Lake(tmp_path, 60.0, core=core)
        lake.build(tmp_path / "k.json")
        lake.exe(["2048"], tmp_path / "d.json")
        assert seen == [["lake", "build", *build], ["lake", "exe", exe, "2048"]]


def test_the_default_lake_is_the_original(tmp_path):
    # CONTROL: `Lake(tree, timeout)` as every existing caller writes it
    lake = verify.Lake(tmp_path, 60.0)
    assert (lake.targets, lake.exe_name) == (verify.TARGETS, verify.EXE)


def verified_with(monkeypatch, tmp_path, lakefile, source_suffix=""):
    """Run `verify` with a stubbed `Lake` that stops at the kernel stage; return the `core` flag it was constructed with."""
    forshor = tmp_path / "forshor"
    forshor.mkdir()
    if lakefile is not None:
        (forshor / "lakefile.lean").write_text(lakefile)
    got = {}

    class Recorder:
        def __init__(self, tree, timeout, core=False):
            got["core"] = core
            self.tree = tree

        def build(self, log):
            return {"returncode": 1, "stdout": "", "stderr": "error: stop here", "seconds": 0.1}

    monkeypatch.setattr(verify, "Lake", Recorder)
    monkeypatch.setattr(verify, "_prepare", lambda forshor_tree, workdir, source: tmp_path / "prepared")
    source = (starter.template(starter.EXAMPLES["mixed"]()) + source_suffix).encode("utf-8")
    record = verify.verify(source, forshor_tree=forshor, workdir=tmp_path / "work")
    assert record["phase"] in {"kernel", "axioms"}, record
    return got["core"]


def test_a_tree_without_the_hybrid_takes_the_twin_when_the_checkout_has_it(monkeypatch, tmp_path):
    # fails if `verify` stops passing `core=` (the twin would never run)
    assert verified_with(monkeypatch, tmp_path, TWIN) is True


def test_a_tree_that_only_comments_on_the_hybrid_takes_the_twin(monkeypatch, tmp_path):
    # fails if the raw text is searched instead of the comment-stripped code
    assert verified_with(monkeypatch, tmp_path, TWIN, "\n-- .hrsPPHybrid is not selected here\n") is True


def test_a_tree_that_declares_the_hybrid_takes_the_original(tmp_path):
    # fails if the hybrid test is removed from the routing (a hybrid tree would be refused by the twin)
    sys.path.insert(0, str(REPO / "scripts"))
    import tree_copy
    (tmp_path / "lakefile.lean").write_text(TWIN)
    source = starter.template(starter.EXAMPLES["mixed"]()).replace(
        "end TreePolicySubmission", "def submittedComparator : Shor.ComparatorChoice := .hrsPPHybrid\nend TreePolicySubmission")
    assert ".hrsPPHybrid" in source
    assert tree_copy.core_exe_for(tmp_path, source, "forshor_tree_policy_submission") == "forshor_tree_policy_submission"


DRIVER_ROUTE = ("forshor_tree_policy_submission_core: the ancilla-free J5 tree document with the approximate-QFT driver "
                "is printed by forshor_tree_policy_submission (it needs ApproxQFT's bound)")
BAND_ROUTE = ("forshor_tree_policy_submission_core: the ancilla-free tree document with approximate Ross-Selinger QFT "
              "families (the banded AF QFT) is printed by forshor_tree_policy_submission (it needs ApproxQFT's bound)")
HYBRID_ROUTE = ("forshor_tree_policy_submission_core: the ancilla-free HRS-PP-hybrid tree document is printed by "
                "forshor_tree_policy_submission (it needs the hybrid's templates)")


@pytest.mark.parametrize("message", ["x: this tree declares submittedComparator := .hrsPPHybrid, which needs the HRS hybrid; use y",
                                     DRIVER_ROUTE, BAND_ROUTE, HYBRID_ROUTE])
def test_a_misrouted_tree_is_rebuilt_and_run_with_the_original(monkeypatch, tmp_path, message):
    # The core executable's routing diagnostic leads to the original, not to a verdict.
    seen = []

    def run(args, **kw):
        seen.append(list(args))
        if args[:3] == ["lake", "exe", "forshor_tree_policy_submission_core"]:
            return subprocess.CompletedProcess(args, 2, "", message + "\n")
        return subprocess.CompletedProcess(args, 0, "{}", "")

    monkeypatch.setattr(verify.guard, "run", as_guard(run))
    lake = verify.Lake(tmp_path, 60.0, core=True)
    record = lake.exe(["2048"], tmp_path / "d.json")
    assert record["returncode"] == 0 and record["stdout"] == "{}"
    assert seen == [["lake", "exe", "forshor_tree_policy_submission_core", "2048"], ["lake", "build", "forshor_tree_policy_submission"],
                    ["lake", "exe", "forshor_tree_policy_submission", "2048"]]


@pytest.mark.parametrize("rc,message", [(2, "not a width: x"), (3, DRIVER_ROUTE), (2, "R:shave-quotient-kick"),
                                        (2, DRIVER_ROUTE + " failed"), (2, DRIVER_ROUTE.replace("submission (", "submission_core ("))])
def test_other_core_failures_pass_through(monkeypatch, tmp_path, rc, message):
    # CONTROL: no marker, no retry
    seen = []
    monkeypatch.setattr(verify.guard, "run", as_guard(lambda args, **kw: seen.append(list(args)) or subprocess.CompletedProcess(args, rc, "", message)))
    record = verify.Lake(tmp_path, 60.0, core=True).exe(["x"], tmp_path / "d.json")
    assert record["returncode"] == rc and record["stderr"] == message and len(seen) == 1


DRIVER_BUDGET = ("submittedOverflow := .shave with submittedAqftDriver: the driver's allowance 16380+ (sum of calls x "
                 "FourierChoice.bound over the approximated roles) leaves no synthesis budget out of the pool 1/200 at delta "
                 "1e-2 (R:aqft-budget, Shor.AFSym.Driver.recordJson). Use larger cutoffs or retentions.")
CUT_BUDGET = ("submittedOverflow := .shave: the approximate-CT cut ledger 16380+ (= 4095 rounds x cutAllowanceW 4/1) "
              "does not fit the pool 1/200 at delta 1e-2 (R:shave-hybrid, Shor.IR.HRSHybrid.Shave.cutLedgerFits): "
              "no synthesis budget is left. Use larger cutoffs, or remove the cuts.")


def document_stop(**overrides):
    record = {"args": ["lake", "exe", verify.EXE, "2048"], "returncode": 3, "stderr": DRIVER_BUDGET, "stdout": "", **overrides}
    with pytest.raises(verify.Stop) as caught:
        verify._judged(record, "document", "while printing the submission", source="exe", files=(), failure=verify.classify.DETERMINISTIC)
    return caught.value


@pytest.mark.parametrize("message", [DRIVER_BUDGET, CUT_BUDGET, CUT_BUDGET.replace("4/1", "17/23")])
def test_only_the_known_full_tree_ledgers_are_verdicts(message):
    stop = document_stop(stderr=message + "\n")
    assert (stop.status, stop.stage, stop.detail) == ("refused", "document", message)


@pytest.mark.parametrize("overrides", [
    {"stderr": "unknown printer failure"}, {"stderr": "R:shave-aqft: no approximated role"},
    {"stderr": "error: " + DRIVER_BUDGET}, {"stderr": CUT_BUDGET + " extra"},
    {"stderr": DRIVER_BUDGET.replace("recordJson", "other")}, {"stderr": CUT_BUDGET.replace("4/1", "bad")},
    {"stdout": DRIVER_BUDGET, "stderr": ""}, {"returncode": 2},
    {"args": ["lake", "build", verify.EXE]}, {"args": ["lake", "exe", verify.CORE_EXE, "2048"]},
])
def test_unknown_failures_stay_deterministic_stops(overrides):
    stop = document_stop(**overrides)
    assert (stop.status, stop.stage, stop.fault) == ("tool-failure", "document", verify.classify.DETERMINISTIC)


@pytest.mark.parametrize("limit", ["memory", "timeout"])
def test_printer_text_does_not_override_a_limit(limit):
    stop = document_stop(outcome=limit)
    assert (stop.status, stop.check) == ("unverified", limit)


@pytest.mark.parametrize("lakefile", [OLD, None], ids=["pin-without-twin", "no-lakefile"])
def test_a_checkout_without_the_twin_takes_the_original(monkeypatch, tmp_path, lakefile):
    # CONTROL for version skew
    assert verified_with(monkeypatch, tmp_path, lakefile) is False


@pytest.mark.parametrize("decls", [
    "def submittedOverflow : Shor.OverflowMode := .shave\ndef submittedAqftDriver : Shor.AqftDriver := { scratch := .directCT 40 }",
    "def submittedOverflow : Shor.OverflowMode := .shave\ndef submittedFullRunDesign : Shor.FullRunDesign := { data := some \u27e8.rossSelinger, .approximate \u27e81, 4, by decide, by decide, by decide\u27e9\u27e9 }",
    "def submittedOverflow : Shor.OverflowMode := .shave\ndef submittedFullRunDesign : Shor.FullRunDesign := .quotientBandedDataCatalyticWork",
], ids=["shave-driver", "shave-banded", "shave-quotient-banded"])
def test_shave_driver_and_banded_tree_pre_route_directly_to_original(tmp_path, decls):
    sys.path.insert(0, str(REPO / "scripts"))
    import tree_copy
    (tmp_path / "lakefile.lean").write_text(TWIN)
    source = starter.template(starter.EXAMPLES["mixed"]()).replace(
        "end TreePolicySubmission", f"{decls}\nend TreePolicySubmission")
    assert tree_copy.core_exe_for(tmp_path, source, "forshor_tree_policy_submission") == "forshor_tree_policy_submission"


@pytest.mark.parametrize("decls", [
    "def submittedOverflow : Shor.OverflowMode := .shave",
    "def submittedAqftDriver : Shor.AqftDriver := { scratch := .directCT 40 }",
    "def submittedOverflow : Shor.OverflowMode := .shave\n-- submittedAqftDriver and .approximate in comment",
], ids=["shave-plain", "grow-driver", "shave-comment-only"])
def test_plain_shave_and_grow_driver_tree_stay_on_core(tmp_path, decls):
    sys.path.insert(0, str(REPO / "scripts"))
    import tree_copy
    (tmp_path / "lakefile.lean").write_text(TWIN)
    source = starter.template(starter.EXAMPLES["mixed"]()).replace(
        "end TreePolicySubmission", f"{decls}\nend TreePolicySubmission")
    assert tree_copy.core_exe_for(tmp_path, source, "forshor_tree_policy_submission") == "forshor_tree_policy_submission_core"
