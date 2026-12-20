"""Prepare the trusted policy checkers; never read or execute submitted source."""
from __future__ import annotations

import argparse
from contextlib import suppress
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import signal
import subprocess
import time

def run_with_disk_budget(command, path, environment):
    process = subprocess.Popen(command, cwd=path, env=environment, start_new_session=True)
    while process.poll() is None:
        if shutil.disk_usage(path).free < 3 * (1 << 30):
            with suppress(ProcessLookupError):
                os.killpg(process.pid, signal.SIGTERM)
            try:
                process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                with suppress(ProcessLookupError):
                    os.killpg(process.pid, signal.SIGKILL)
                process.wait()
            raise RuntimeError("Less than 3 GiB disk space remains; stopped before the runner loses its logs")
        time.sleep(2)
    if process.returncode:
        raise subprocess.CalledProcessError(process.returncode, command)


def run_with_retry(command, path, environment, tries=3, delays=(5, 20)):
    """`run_with_disk_budget`, retried when the command itself fails (a dropped connection while fetching). The disk-budget stop is
    not a transient failure and is never retried."""
    for attempt in range(tries):
        try:
            return run_with_disk_budget(command, path, environment)
        except subprocess.CalledProcessError:
            if attempt == tries - 1:
                raise
            delay = delays[min(attempt, len(delays) - 1)]
            print(f"{' '.join(command)} failed (attempt {attempt + 1} of {tries}); retrying in {delay} s", flush=True)
            time.sleep(delay)


def await_toolchain(trees, directory=None, wait=None):
    """Return once the toolchains are installed, before any `lake` call. `prefetch_toolchain.sh` is started in the background by the
    action (marker directory POLICY_TOOLCHAIN_DIR). Without that directory, or without its `pid` file, nothing was started and this
    does nothing: `lake` then installs the toolchain on first use, as it always did. If the background run failed, vanished or is too
    slow, the same script is run here in the foreground (it retries). Returns which of these happened."""
    directory = directory or os.environ.get("POLICY_TOOLCHAIN_DIR")
    if not directory:
        return "off"
    directory = Path(directory)
    pid_file = directory / "pid"
    if not pid_file.is_file():
        return "off"
    wait = float(os.environ.get("POLICY_TOOLCHAIN_WAIT_SECONDS", 600)) if wait is None else wait
    try:
        pid = int(pid_file.read_text().strip())
    except ValueError:
        pid = None
    deadline = time.monotonic() + wait
    while True:
        if (directory / "done").exists():
            return "done"
        if (directory / "failed").exists():
            break
        alive = pid is not None
        if alive:
            try:
                os.kill(pid, 0)
            except ProcessLookupError:
                alive = False
            except PermissionError:
                pass
        if not alive:
            if (directory / "done").exists():
                return "done"
            break
        if time.monotonic() >= deadline:
            with suppress(ProcessLookupError, PermissionError):
                os.killpg(pid, signal.SIGTERM)
            break
        time.sleep(1)
    print("Background toolchain install did not finish; installing in the foreground", flush=True)
    script = Path(__file__).with_name("prefetch_toolchain.sh")
    subprocess.run(["bash", str(script), *map(str, trees)], env={**os.environ, "POLICY_TOOLCHAIN_DIR": str(directory)}, check=False)
    return "foreground"


def drop_incompatible_restore(root, exact_hit):
    """A cache restored through a `restore-keys` prefix (not the exact key) may come from another dependency set. If any Git
    package it holds is not at the revision this tree's manifest pins, or a package link dangles, discard the whole `.lake` (a cold
    build, as before the fallback existed). An exact hit needs no check: the key already covers the manifest."""
    lake = root / ".lake"
    manifest = root / "lake-manifest.json"
    if exact_hit or not lake.is_dir() or not manifest.is_file():
        return False
    reason = None
    for package in json.loads(manifest.read_text()).get("packages", []):
        name = package.get("name", "")
        if package.get("type") != "git" or not package.get("rev") or not re.fullmatch(r"[A-Za-z0-9_-]+", name):
            continue
        directory = lake / "packages" / name
        if directory.is_symlink() and not directory.exists():
            reason = f"{name} is a dangling link"
        elif directory.is_dir():
            try:
                head = subprocess.check_output(["git", "-C", str(directory), "rev-parse", "HEAD"], text=True, stderr=subprocess.DEVNULL).strip()
            except (subprocess.CalledProcessError, OSError):
                head = None
            if head != package["rev"]:
                reason = f"{name} is at {str(head)[:12]}, the manifest pins {package['rev'][:12]}"
        if reason:
            break
    if reason is None:
        return False
    print(f"Discarding the restored {root.name}/.lake: {reason}", flush=True)
    shutil.rmtree(lake)
    return True


def configuration(root):
    config = json.loads((root / "evaluation/policy-trees.json").read_text())
    if config["forshor"]["repo"] != "https://github.com/VerifiedQC/ForShor" or not re.fullmatch(r"[a-f0-9]{40}", config["forshor"]["ref"]):
        raise ValueError("Expected the pinned public ForShor checkout")
    if config["sto"].get("repo") != "self":
        raise ValueError("STO must be the trusted verifier checkout")
    for key in ("sto_build", "forshor_build"):
        if not config[key] or any(not re.fullmatch(r"[A-Za-z0-9_.]+", x) for x in config[key]):
            raise ValueError("Invalid Lean build targets")
    return config


def cache_keys(root):
    config = configuration(root)
    tree = subprocess.check_output(["git", "ls-tree", "-r", "HEAD", "--", "TableGeneration", "TableGeneration.lean",
                                    "lean-toolchain", "lakefile.lean", "lake-manifest.json", "evaluation/policy-trees.json"], cwd=root)
    return {"forshor_ref": config["forshor"]["ref"], "sto_hash": hashlib.sha256(tree).hexdigest(),
            "forshor_hash": hashlib.sha256(json.dumps([config["forshor"], config["forshor_build"]], sort_keys=True).encode()).hexdigest()}


def share_matching_dependencies(root, forshor):
    """Reuse only dependencies whose trusted manifests pin identical sources."""
    source_manifest = json.loads((forshor / "lake-manifest.json").read_text())
    destination_manifest = json.loads((root / "lake-manifest.json").read_text())
    source_packages = {p["name"]: p for p in source_manifest["packages"]}
    identity = ("type", "url", "rev", "subDir", "configFile", "manifestFile")
    for package in destination_manifest["packages"]:
        name = package["name"]
        other = source_packages.get(name)
        if not re.fullmatch(r"[A-Za-z0-9_-]+", name) or package.get("type") != "git" or not other:
            continue
        if not package.get("rev") or any(package.get(k) != other.get(k) for k in identity):
            continue
        source = forshor / ".lake/packages" / name
        destination = root / ".lake/packages" / name
        if not source.is_dir():
            continue
        destination.parent.mkdir(parents=True, exist_ok=True)
        if destination.is_symlink():
            destination.unlink()
        elif destination.exists():
            shutil.rmtree(destination)
        destination.symlink_to(os.path.relpath(source, destination.parent), target_is_directory=True)
        print(f"Sharing identically pinned dependency: {name}", flush=True)


def verify_mathlib_cache(root):
    artifact = root / ".lake/packages/mathlib/.lake/build/lib/lean/Mathlib/Tactic.olean"
    if not artifact.is_file():
        raise RuntimeError("Compiled Mathlib cache is missing; refusing to rebuild Mathlib from source")


def _cache_state(tree):
    """What the action's restore step says about this tree: (exact hit, matched key). Unset means unknown, treated as no exact hit."""
    return os.environ.get(f"POLICY_{tree.upper()}_CACHE_HIT") == "true", os.environ.get(f"POLICY_{tree.upper()}_MATCHED_KEY") or None


def _mathlib_cache_present(path):
    try:
        verify_mathlib_cache(path)
    except RuntimeError:
        return False
    return True


def _drop_page_cache(path):
    """Advise the OS to release clean file cache before high-memory single-threaded Lean builds."""
    fadvise = getattr(os, "posix_fadvise", None)
    dontneed = getattr(os, "POSIX_FADV_DONTNEED", None)
    if fadvise is None or dontneed is None:
        return
    for sub in (path / ".lake/packages", path / ".lake/build"):
        if not sub.exists():
            continue
        for item in sub.rglob("*"):
            if item.is_symlink() or not item.is_file():
                continue
            try:
                if item.stat().st_size >= 65536:
                    with item.open("rb") as stream:
                        fadvise(stream.fileno(), 0, 0, dontneed)
            except OSError:
                pass


WINDOWED_HEAVY_PREREQS = (
    "ForShor.Extensions.VE2.LoweredU4",
    "ForShor.Extensions.VE2.WordLift",
    "ForShor.Extensions.VE2.U4Circuit",
)
WINDOWED_HEAVY_SERIAL = (
    "ForShor.Extensions.VE2.LoweredFixture",
    "ForShor.Extensions.VE2.Windowed.WordAccuracyCert",
    "ForShor.Extensions.VE2.Proofs.U4Circuit",
)


def build(root, forshor, log, build_sto=True):
    config = configuration(root)
    actual = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=forshor, text=True).strip()
    if actual != config["forshor"]["ref"]:
        raise ValueError("ForShor checkout does not match the trusted pin")
    threads = int(os.environ.get("POLICY_BOOTSTRAP_THREADS", "1"))
    if not 1 <= threads <= 8:
        raise ValueError("Policy bootstrap threads must be between 1 and 8")
    environment = {**os.environ, "LEAN_NUM_THREADS": str(threads), "MATHLIB_NO_CACHE_ON_UPDATE": "1"}
    environment.pop("ELAN_TOOLCHAIN", None)
    timings = []
    trees = (("ForShor", forshor, config["forshor_build"]), ("STO", root, config["sto_build"]))
    if not build_sto:
        trees = trees[:1]
    try:
        await_toolchain([root, forshor])
        for name, path, targets in trees:
            exact, matched = _cache_state(name)
            drop_incompatible_restore(path, exact)
            if name == "STO":
                share_matching_dependencies(root, forshor)
            # The Mathlib cache tool does not traverse a downstream project's
            # roots. Request Mathlib itself; both trees share this one download.
            stages = [("dependencies", ["lake", "exe", "cache", "get", "Mathlib"], environment, False)]
            if (name == "ForShor" and "WindowedPolicySubmission" in targets
                    and not exact and os.environ.get("POLICY_SERIALIZE_HEAVY") == "1"):
                # Avoid 16 GiB swap thrashing on cold cache builds: build lightweight VE2 prereqs in parallel,
                # serialize the 3 high-memory VE2/Windowed kernel proofs at 1 thread each, then build
                # WindowedPolicySubmission at <=2 threads before building the full target list.
                env_1 = {**environment, "LEAN_NUM_THREADS": "1"}
                env_2 = {**environment, "LEAN_NUM_THREADS": str(min(threads, 2))}
                stages.append(("windowed-prereqs", ["lake", "build", *WINDOWED_HEAVY_PREREQS], environment, False))
                for heavy in WINDOWED_HEAVY_SERIAL:
                    stages.append((f"heavy:{heavy.rsplit('.', 1)[-1]}", ["lake", "build", heavy], env_1, True))
                stages.append(("windowed-lib", ["lake", "build", "WindowedPolicySubmission"], env_2, True))
            stages.append(("build", ["lake", "build", *targets], environment, False))
            for stage, cmd, stage_env, drop_cache in stages:
                start = time.monotonic()
                print(f"::group::{name} {stage}", flush=True)
                passed = False
                skipped = None
                try:
                    if stage == "dependencies" and exact and _mathlib_cache_present(path):
                        # The saved tree was produced by `cache get` plus a full build under this very key.
                        skipped = "exact cache hit"
                        print("Exact cache hit with the compiled Mathlib present: not fetching it again", flush=True)
                    else:
                        if drop_cache:
                            _drop_page_cache(path)
                        (run_with_retry if stage == "dependencies" else run_with_disk_budget)(cmd, path, stage_env)
                    if stage == "dependencies":
                        verify_mathlib_cache(path)
                    passed = True
                finally:
                    print("::endgroup::", flush=True)
                    record = {"tree": name, "stage": stage, "seconds": round(time.monotonic() - start, 2), "success": passed,
                              "diskFreeGiB": round(shutil.disk_usage(path).free / (1 << 30), 2), "cacheHit": exact, "matchedKey": matched}
                    if skipped:
                        record["skipped"] = skipped
                    timings.append(record)
    finally:
        log.parent.mkdir(parents=True, exist_ok=True)
        log.write_text(json.dumps(timings, indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=("config", "build"))
    parser.add_argument("--root", type=Path, default=Path("verifier"))
    parser.add_argument("--forshor", type=Path, default=Path("policy-forshor"))
    parser.add_argument("--log", type=Path, default=Path("policy-bootstrap.json"))
    parser.add_argument("--skip-sto", action="store_true", help="build only ForShor (the tree route reads three files of the STO checkout, not its build)")
    args = parser.parse_args()
    if args.action == "config":
        for key, value in cache_keys(args.root.resolve()).items():
            print(f"{key}={value}")
    else:
        build(args.root.resolve(), args.forshor.resolve(), args.log, build_sto=not args.skip_sto)
