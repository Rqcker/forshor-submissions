"""Which ForShor executable the PhaseProduct build runs: `forshor_policy_submission_core` (no HRS hybrid in its import closure) for a
source that cannot select the hybrid comparator, `forshor_policy_submission` for every other source and for every checkout that does not
declare the twin. Lean is stubbed: the tests record the `lake build` / `lake exe` command lines `_forshor_build` issues.

Each test names the production change that would fail it."""
import json
import subprocess
import sys
from pathlib import Path

import pytest

EVAL = Path(__file__).resolve().parents[2]
REPO = EVAL.parent
sys.path.insert(0, str(EVAL))
sys.path.insert(0, str(REPO / "scripts"))
import intake_v2  # noqa: E402
import tree_copy  # noqa: E402

TWIN_LAKEFILE = (
    "lean_exe forshor_policy_submission where\n  root := `A\n  supportInterpreter := true\n\n"
    "lean_exe forshor_policy_submission_core where\n  root := `B\n  supportInterpreter := true\n\n"
    "lean_exe forshor_ptp_policy_submission where\n  root := `C\n"
)
OLD_LAKEFILE = "lean_exe forshor_policy_submission where\n  root := `A\n  supportInterpreter := true\n"
PLAIN = "namespace PolicySubmission\ndef policy := 1\nend PolicySubmission\n"
HYBRID = "namespace PolicySubmission\ndef submittedComparator : Shor.ComparatorChoice := .hrsPPHybrid\nend PolicySubmission\n"


def as_guard(fn):
    """ForShor's `lake` commands run under `tree_route.guard.run` and `_guarded_lake` reads its record; this stands a
    `subprocess.run`-style stub in for it (stdout goes to `stdout_path` when the caller asks for a log, as the guard does)."""
    def run(args, *, stdout_path=None, merge_stderr=False, **kw):
        done = fn(args, **kw)
        out = done.stdout if isinstance(done.stdout, str) else ""
        if stdout_path is not None:
            Path(stdout_path).write_text(out)
            out = ""
        return {"returncode": done.returncode, "outcome": None, "reason": None, "signal": None, "stdout": out, "stderr": done.stderr or ""}
    return run


def checkout(tmp_path, lakefile, kind="pp"):
    tree = tmp_path / "forshor"
    sub = tree / "ForShor" / "ShorVerification" / "Submission"
    sub.mkdir(parents=True)
    (sub / ("PolicyTemplate.lean" if kind == "pp" else "PTPPolicyTemplate.lean")).write_text("-- shipped\n")
    (sub / "PTPPolicyCheck.lean").write_text("-- check\n")
    (tree / "scripts").mkdir()
    if lakefile is not None:
        (tree / "lakefile.lean").write_text(lakefile)
    return tree


def run_build(monkeypatch, tmp_path, lakefile, source, kind="pp"):
    """The `lake` command lines `forshor_build` ran, with Lean stubbed."""
    tree = checkout(tmp_path, lakefile, kind)
    seen = []
    real_run = subprocess.run

    def process(args, **kwargs):
        if args[0] == "lake":
            seen.append(list(args))
            return subprocess.CompletedProcess(args, 0, stdout=json.dumps({"bands": []}), stderr="")
        if args[0] == "bash":
            return subprocess.CompletedProcess(args, 0, stdout="", stderr="")
        return real_run(args, **kwargs)

    monkeypatch.setattr(subprocess, "run", process)
    monkeypatch.setattr(intake_v2.guard, "run", as_guard(process))
    doc = intake_v2.forshor_build(tree, source, tmp_path / "work", kind=kind)
    assert doc == {"bands": []}
    return seen


def test_a_plain_source_runs_the_core_executable(monkeypatch, tmp_path):
    # fails if `_forshor_build` stops asking `core_exe_for` (every build would name the original executable)
    seen = run_build(monkeypatch, tmp_path, TWIN_LAKEFILE, PLAIN)
    assert seen == [["lake", "build", "PolicySubmission", "forshor_policy_submission_core"],
                    ["lake", "exe", "forshor_policy_submission_core", "--balanced"]]


STRING = 'namespace PolicySubmission\ndef note : String := "hrsPPHybrid"\nend PolicySubmission\n'
GUILLEMET = "namespace PolicySubmission\ndef \u00abhrsPPHybrid\u00bb := 1\nend PolicySubmission\n"


@pytest.mark.parametrize("source", [HYBRID, STRING, GUILLEMET, HYBRID + "-- and a comment\n"],
                         ids=["declared", "in-a-string", "guillemet-name", "declared-and-commented"])
def test_a_source_that_names_the_hybrid_in_code_runs_the_original_executable(monkeypatch, tmp_path, source):
    # fails if the test is narrowed to a recogniser of the shipped form: a form it misses would reach the core executable.
    # The test is "the source gate's comment-stripped text contains hrsPPHybrid", which keeps strings and guillemet names as code.
    seen = run_build(monkeypatch, tmp_path, TWIN_LAKEFILE, source)
    assert seen == [["lake", "build", "PolicySubmission", "forshor_policy_submission"],
                    ["lake", "exe", "forshor_policy_submission", "--balanced"]]


@pytest.mark.parametrize("source", [PLAIN + "-- .hrsPPHybrid is not selected here\n", "namespace PolicySubmission\n/- hrsPPHybrid -/\nend PolicySubmission\n"],
                         ids=["line-comment", "block-comment"])
def test_a_comment_that_names_the_hybrid_does_not_route_away_from_the_core_executable(monkeypatch, tmp_path, source):
    # fails if the raw text is searched: ForShor's own template carries `.hrsPPHybrid` in a comment, so every file derived from it
    # would then run the original and the twin would never be used
    seen = run_build(monkeypatch, tmp_path, TWIN_LAKEFILE, source)
    assert seen[0] == ["lake", "build", "PolicySubmission", "forshor_policy_submission_core"]


def test_a_misrouted_hybrid_source_is_rebuilt_and_run_with_the_original(monkeypatch, tmp_path):
    # SAFETY NET: if the routing misreads a hybrid source, the core executable refuses it (exit 2, CORE_REFUSAL) and the original is built and
    # run. Fails if the refusal is passed on as a verdict (a valid hybrid submission would be refused for a reason the author cannot fix).
    tree = checkout(tmp_path, TWIN_LAKEFILE)
    seen = []
    real_run = subprocess.run

    def process(args, **kwargs):
        if args[0] == "lake":
            seen.append(list(args))
            if args[:3] == ["lake", "exe", "forshor_policy_submission_core"]:
                return subprocess.CompletedProcess(args, 2, stdout="", stderr="forshor_policy_submission_core: this submission declares "
                                                   "submittedComparator := .hrsPPHybrid, which needs the HRS hybrid; use forshor_policy_submission\n")
            return subprocess.CompletedProcess(args, 0, stdout=json.dumps({"bands": [], "hybrid": True}), stderr="")
        if args[0] == "bash":
            return subprocess.CompletedProcess(args, 0, stdout="", stderr="")
        return real_run(args, **kwargs)

    monkeypatch.setattr(subprocess, "run", process)
    monkeypatch.setattr(intake_v2.guard, "run", as_guard(process))
    doc = intake_v2.forshor_build(tree, PLAIN, tmp_path / "work", kind="pp")
    assert doc == {"bands": [], "hybrid": True}
    assert seen == [["lake", "build", "PolicySubmission", "forshor_policy_submission_core"],
                    ["lake", "exe", "forshor_policy_submission_core", "--balanced"],
                    ["lake", "build", "PolicySubmission", "forshor_policy_submission"],
                    ["lake", "exe", "forshor_policy_submission", "--balanced"]]


def test_any_other_failure_of_the_core_executable_is_a_refusal_as_before(monkeypatch, tmp_path):
    # CONTROL: exit 2 WITHOUT the marker (the opt-in flag refusals) and exit 1 (a failed check) are the submission's verdict, not a reason to retry.
    real_run = subprocess.run
    for code, err in ((2, "full-run synthesis requires saved semiclassical readout"), (1, "evaluation tier FAILED")):
        tree = checkout(tmp_path / f"t{code}", TWIN_LAKEFILE)
        seen = []

        def process(args, _code=code, _err=err, **kwargs):
            if args[0] == "lake":
                seen.append(list(args))
                if args[1] == "exe":
                    return subprocess.CompletedProcess(args, _code, stdout="", stderr=_err)
                return subprocess.CompletedProcess(args, 0, stdout="", stderr="")
            if args[0] == "bash":
                return subprocess.CompletedProcess(args, 0, stdout="", stderr="")
            return real_run(args, **kwargs)

        monkeypatch.setattr(subprocess, "run", process)
        monkeypatch.setattr(intake_v2.guard, "run", as_guard(process))
        with pytest.raises(intake_v2.Refused, match=err):
            intake_v2.forshor_build(tree, PLAIN, tmp_path / f"w{code}", kind="pp")
        assert [a[1] for a in seen] == ["build", "exe"], seen


def test_a_checkout_without_the_twin_runs_the_original_executable(monkeypatch, tmp_path):
    # CONTROL for version skew: a verifier ahead of its ForShor pin must keep building what the pin has. Fails if the twin is assumed.
    seen = run_build(monkeypatch, tmp_path, OLD_LAKEFILE, PLAIN)
    assert seen == [["lake", "build", "PolicySubmission", "forshor_policy_submission"],
                    ["lake", "exe", "forshor_policy_submission", "--balanced"]]


def test_a_checkout_without_a_lakefile_runs_the_original_executable(monkeypatch, tmp_path):
    # CONTROL: the stubbed trees of the other intake tests have no lakefile and must see the command lines they always saw.
    seen = run_build(monkeypatch, tmp_path, None, PLAIN)
    assert seen[0] == ["lake", "build", "PolicySubmission", "forshor_policy_submission"]


def test_the_phase_triple_product_build_is_unchanged(monkeypatch, tmp_path):
    # CONTROL: PTP has no hybrid and no twin; fails if the routing is applied to every kind.
    seen = run_build(monkeypatch, tmp_path, TWIN_LAKEFILE, "namespace PTPPolicySubmission\nend PTPPolicySubmission\n", kind="ptp")
    assert seen == [["lake", "build", "PTPPolicySubmission", "forshor_ptp_policy_submission"],
                    ["lake", "exe", "forshor_ptp_policy_submission"]]


@pytest.mark.parametrize("lakefile,expected", [
    ("-- lean_exe forshor_policy_submission_core where\n", "forshor_policy_submission"),
    ("  lean_exe forshor_policy_submission_core where\n", "forshor_policy_submission"),
    ("lean_exe forshor_policy_submission_corex where\n", "forshor_policy_submission"),
    ("lean_exe forshor_policy_submission_core where\n", "forshor_policy_submission_core"),
    ("lean_exe  forshor_policy_submission_core\n", "forshor_policy_submission_core"),
])
def test_only_a_declared_twin_counts(tmp_path, lakefile, expected):
    # fails if the lakefile test becomes a substring search (a comment, an indented line or a longer name would then count as the twin)
    (tmp_path / "lakefile.lean").write_text(lakefile)
    assert tree_copy.core_exe_for(tmp_path, PLAIN, "forshor_policy_submission") == expected


def test_an_unreadable_checkout_falls_back(tmp_path):
    assert tree_copy.core_exe_for(tmp_path / "missing", PLAIN, "forshor_policy_submission") == "forshor_policy_submission"
    assert tree_copy.core_exe_for(None, PLAIN, "forshor_policy_submission") == "forshor_policy_submission"


SHAVE_ONLY = (
    "namespace PolicySubmission\n"
    "def submittedOverflow : Shor.OverflowMode := .shave\n"
    "end PolicySubmission\n"
)
SHAVE_DRIVER = (
    "namespace PolicySubmission\n"
    "def submittedOverflow : Shor.OverflowMode := .shave\n"
    "def submittedAqftDriver : Shor.AqftDriver := { scratch := .directCT 40 }\n"
    "end PolicySubmission\n"
)
SHAVE_BANDED = (
    "namespace PolicySubmission\n"
    "def submittedOverflow : Shor.OverflowMode := .shave\n"
    "def submittedFullRunDesign : Shor.FullRunDesign :=\n"
    "  { data := some \u27e8.rossSelinger, .approximate \u27e81, 4, by decide, by decide, by decide\u27e9\u27e9 }\n"
    "end PolicySubmission\n"
)
SHAVE_BANDED_QUALIFIED = (
    "namespace PolicySubmission\n"
    "def submittedOverflow : Shor.OverflowMode := Shor.OverflowMode.shave\n"
    "def submittedFullRunDesign : Shor.FullRunDesign :=\n"
    "  { data := some \u27e8.rossSelinger, Shor.QftTarget.approximate \u27e81, 4, by decide, by decide, by decide\u27e9\u27e9 }\n"
    "end PolicySubmission\n"
)
SHAVE_BANDED_QUOTIENT = (
    "namespace PolicySubmission\n"
    "def submittedOverflow : Shor.OverflowMode := .shave\n"
    "def submittedFullRunDesign : Shor.FullRunDesign := .quotientBandedDataCatalyticWork\n"
    "end PolicySubmission\n"
)
SHAVE_FALLBACK_BANDED_QUOTIENT = (
    "namespace PolicySubmission\n"
    "def submittedOverflow : Shor.OverflowMode := .shave\n"
    "def submittedFullRunDesign : Shor.FullRunDesign := Shor.FullRunDesign.quotientFallbackDataCatalyticWork\n"
    "end PolicySubmission\n"
)
SHAVE_QUOTIENT_CATALYTIC = (
    "namespace PolicySubmission\n"
    "def submittedOverflow : Shor.OverflowMode := .shave\n"
    "def submittedFullRunDesign : Shor.FullRunDesign := .quotientCatalytic\n"
    "end PolicySubmission\n"
)
GROW_DRIVER = (
    "namespace PolicySubmission\n"
    "def submittedOverflow : Shor.OverflowMode := .grow\n"
    "def submittedAqftDriver : Shor.AqftDriver := { scratch := .directCT 40 }\n"
    "end PolicySubmission\n"
)
GROW_BANDED = (
    "namespace PolicySubmission\n"
    "def submittedFullRunDesign : Shor.FullRunDesign :=\n"
    "  { data := some \u27e8.rossSelinger, .approximate \u27e81, 4, by decide, by decide, by decide\u27e9\u27e9 }\n"
    "end PolicySubmission\n"
)


@pytest.mark.parametrize("source", [SHAVE_DRIVER, SHAVE_BANDED, SHAVE_BANDED_QUALIFIED,
                                    SHAVE_BANDED_QUOTIENT, SHAVE_FALLBACK_BANDED_QUOTIENT],
                         ids=["shave-driver", "shave-banded", "shave-banded-qualified",
                              "shave-quotient-banded", "shave-quotient-fallback-banded"])
def test_shave_driver_and_banded_qft_pre_route_directly_to_original_executable(monkeypatch, tmp_path, source):
    # Pre-routing avoids building `_core` only to hit exit-2 CORE_SHAVE_ROUTING retries on hosted runners.
    seen = run_build(monkeypatch, tmp_path, TWIN_LAKEFILE, source)
    assert seen == [["lake", "build", "PolicySubmission", "forshor_policy_submission"],
                    ["lake", "exe", "forshor_policy_submission", "--balanced"]]


@pytest.mark.parametrize("source", [
    SHAVE_ONLY,
    SHAVE_QUOTIENT_CATALYTIC,
    GROW_DRIVER,
    GROW_BANDED,
    SHAVE_ONLY + "-- submittedAqftDriver and .approximate only in a comment\n",
    GROW_DRIVER + "/- .shave only in a block comment -/\n",
], ids=["shave-plain", "shave-quotient-catalytic", "grow-driver", "grow-banded",
        "shave-comment-only", "grow-driver-shave-comment"])
def test_plain_shave_and_grow_driver_or_banded_stay_on_core_executable(monkeypatch, tmp_path, source):
    seen = run_build(monkeypatch, tmp_path, TWIN_LAKEFILE, source)
    assert seen == [["lake", "build", "PolicySubmission", "forshor_policy_submission_core"],
                    ["lake", "exe", "forshor_policy_submission_core", "--balanced"]]
