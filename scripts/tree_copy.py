"""Isolate writable Lean sources/build outputs without duplicating immutable dependencies."""
from pathlib import Path
import re
import shutil
import subprocess
import sys


def copy_lean_tree(source, destination):
    source, destination = Path(source).resolve(), Path(destination).resolve()
    if destination.is_relative_to(source):
        raise ValueError("The disposable tree must be outside its source")
    if sys.platform == "darwin":
        subprocess.run(["cp", "-cR", str(source), str(destination)], check=True)
        return
    # Ordinary Linux filesystems may not support reflinks. Copy writable project
    # files/build outputs, but reference the trusted dependency cache in this job.
    shutil.copytree(source, destination, symlinks=True,
                    ignore=lambda path, names: [".lake"] if Path(path) == source else [])
    lake = source / ".lake"
    if lake.is_dir():
        shutil.copytree(lake, destination / ".lake", symlinks=True,
                        ignore=lambda path, names: ["packages"] if Path(path) == lake else [])
        packages = lake / "packages"
        if packages.exists():
            (destination / ".lake/packages").symlink_to(packages.resolve(), target_is_directory=True)


#: The policy and tree `_core` twins defer the hybrid and, under `.shave`, J5 drivers and banded QFTs
#: to the original executable (exit 2 and a routing diagnostic; see `misrouted`).
CORE_SUFFIX = "_core"
CORE_REFUSAL = "which needs the HRS hybrid"
#: The constructor of `Shor.ComparatorChoice` the hybrid comparator is selected by. A submission that selects it names it in code.
HYBRID_COMPARATOR = "hrsPPHybrid"
#: Under `.shave`, `_core` also defers `submittedAqftDriver` and banded Ross-Selinger QFT families (including the two
#: banded quotient-stream profiles) to the original executable (`PolicyMainShared.lean` / `TreePolicyMainShared.lean`).
_SHAVE_OVERFLOW = re.compile(r"(?<![\w'])(?:\.|OverflowMode\.)shave(?![\w'])")
_SHAVE_FULL_ONLY = re.compile(
    r"(?<![\w'])(?:submittedAqftDriver|(?:\.|QftTarget\.)approximate|"
    r"quotientBandedDataCatalyticWork|quotientFallbackDataCatalyticWork)(?![\w'])"
)


def _needs_original_exe(source):
    """Whether `source` needs the original executable outside comments: any mention of `hrsPPHybrid`, or `.shave`
    together with `submittedAqftDriver` or a banded/approximate QFT family (`PolicyMainShared` / `TreePolicyMainShared`
    exit 2 on `_core` for those). The comment stripper is the source gate's own (`scripts.verifier.strip_lean_comments`,
    which keeps string literals and guillemet names as code). Any failure to read it counts as needing the original:
    over-routing to the original executable is always safe."""
    try:
        sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
        from scripts.ci.policy_source import strip_lean_comments
        code = strip_lean_comments(source)
    except Exception:  # noqa: BLE001 -- over-routing to the original executable is always safe
        return True
    if HYBRID_COMPARATOR in code:
        return True
    return bool(_SHAVE_OVERFLOW.search(code) and _SHAVE_FULL_ONLY.search(code))


def core_exe_for(forshor_tree, source, exe):
    """The executable to build and run for `source` in the ForShor checkout `forshor_tree`: `exe + "_core"`, or `exe` itself.

    `exe` whenever the source names the hybrid comparator in code (anything the source gate reads as code, string literals included)
    or pairs `.shave` with `submittedAqftDriver` or a banded/approximate QFT family, which is what every submission was run with
    before the twin existed; and whenever the checkout does not declare the twin (`lean_exe <exe>_core` in its lakefile), so a
    verifier that runs ahead of, or behind, its ForShor pin keeps building what the pin has. Only a checkout that has the twin
    and a source that `_core` can print directly take the twin. A source this reads wrongly is still safe: the twin refuses it
    (exit 2, `CORE_REFUSAL` / `CORE_SHAVE_ROUTING` / `TREE_SHAVE_ROUTING`) and `misrouted` tells the caller to run the original."""
    if _needs_original_exe(source):
        return exe
    try:
        lakefile = (Path(forshor_tree) / "lakefile.lean").read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError, TypeError):
        return exe
    twin = exe + CORE_SUFFIX
    return twin if re.search(rf"^lean_exe\s+{re.escape(twin)}(?![\w'])", lakefile, re.M) else exe


#: `.shave` routing diagnostics from `PolicyMainShared` and `TreePolicyMainShared`.
CORE_SHAVE_ROUTING = "is printed by forshor_policy_submission"
TREE_SHAVE_ROUTING = (
    "is printed by forshor_tree_policy_submission (it needs ApproxQFT's bound)",
    "is printed by forshor_tree_policy_submission (it needs the hybrid's templates)",
)


def misrouted(returncode, stderr):
    """Whether a `_core` executable's run was the twin refusing a submission it should not have been given (the hybrid, or a
    `.shave` document that needs the original's closure)."""
    if returncode != 2 or not stderr:
        return False
    return CORE_REFUSAL in stderr or CORE_SHAVE_ROUTING in stderr or any(
        line.startswith("forshor_tree_policy_submission_core: ") and line.endswith(TREE_SHAVE_ROUTING)
        for line in stderr.splitlines())
