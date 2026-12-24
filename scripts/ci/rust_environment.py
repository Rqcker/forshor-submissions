#!/usr/bin/env python3
"""Download, verify, and cache the pinned `zapatacomputing/ForShor-Rust` release binary.

Security invariants (fail-closed):
  - Release URLs MUST begin with `https://github.com/zapatacomputing/ForShor-Rust/releases/download/`.
  - Placeholder SHA-256 entries in `forshor-rust.pin.json` are strictly refused on remote download.
  - Both tarball SHA-256 AND extracted binary SHA-256 are verified before execution.
  - Tarball extraction refuses absolute paths, `..` traversal, symlinks, hardlinks, and device files.
  - `forshor --provenance` JSON (`{repo, version, edition, verus_crates, s5_kernels, boards}` and
    optional `git_commit`) is validated against the trusted pin before the binary is marked ready.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import shutil
import stat
import subprocess
import sys
import tarfile
import tempfile
from typing import Any, Callable, Dict, Optional
import urllib.request

sys.dont_write_bytecode = True

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_PIN = REPO_ROOT / "evaluation" / "rust_v2" / "forshor-rust.pin.json"
ALLOWED_URL_PREFIX = "https://github.com/zapatacomputing/ForShor-Rust/releases/download/"
_HEX64_RE = re.compile(r"^[0-9a-f]{64}$")


class RustEnvironmentError(RuntimeError):
    """Fail-closed error installing or validating the pinned ForShor-Rust binary."""


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def detect_target_triple(system: Optional[str] = None, machine: Optional[str] = None) -> str:
    sys_name = (system or platform.system()).lower()
    mach = (machine or platform.machine()).lower()
    arch_map = {
        "x86_64": "x86_64",
        "amd64": "x86_64",
        "aarch64": "aarch64",
        "arm64": "aarch64",
    }
    arch = arch_map.get(mach)
    if arch is None:
        raise RustEnvironmentError(f"unsupported CPU architecture: {mach!r}")
    if sys_name == "linux":
        return f"{arch}-unknown-linux-gnu"
    if sys_name == "darwin":
        return f"{arch}-apple-darwin"
    raise RustEnvironmentError(f"unsupported OS platform: {sys_name!r}")


def load_pin(pin_path: Path = DEFAULT_PIN) -> Dict[str, Any]:
    """The pin as the installer reads it: the release CI runs (`verifier` when the pin lists a compatible release)."""
    raw = json.loads(Path(pin_path).read_text(encoding="utf-8"))
    if not isinstance(raw, dict) or raw.get("schema") != "forshor-rust.pin/v1":
        raise RustEnvironmentError(f"{pin_path}: invalid or unsupported pin schema")
    if "verifier" not in raw:
        return raw
    sys.path.insert(0, str(REPO_ROOT / "evaluation" / "rust_v2"))
    import epoch_rust  # noqa: E402

    try:
        return epoch_rust.verifier_view(raw)
    except ValueError as err:
        raise RustEnvironmentError(f"{pin_path}: {err}") from err


def _require_real_sha256(val: Any, label: str) -> str:
    if not isinstance(val, str) or not _HEX64_RE.fullmatch(val):
        raise RustEnvironmentError(
            f"pin {label} is not a valid 64-hex SHA-256 (got {val!r}); populate release checksums before downloading"
        )
    return val


def verify_provenance(
    binary: Path,
    pin: Dict[str, Any],
    *,
    timeout: int = 30,
    allow_placeholder_commit: bool = False,
    allow_placeholder_edition: Optional[bool] = None,
) -> Dict[str, Any]:
    """Run `forshor --provenance` and assert it matches the trusted pin."""
    if not binary.is_file():
        raise RustEnvironmentError(f"binary not found: {binary}")
    try:
        proc = subprocess.run(
            [str(binary), "--provenance"],
            capture_output=True,
            text=True,
            timeout=timeout,
        )
    except (OSError, subprocess.SubprocessError) as err:
        raise RustEnvironmentError(f"failed executing {binary} --provenance: {err}") from err
    if proc.returncode != 0:
        raise RustEnvironmentError(
            f"{binary} --provenance exited {proc.returncode}: {(proc.stderr or proc.stdout).strip()[:400]}"
        )
    try:
        prov = json.loads(proc.stdout)
    except ValueError as err:
        raise RustEnvironmentError(f"invalid JSON from --provenance: {err}") from err
    if not isinstance(prov, dict):
        raise RustEnvironmentError("--provenance did not return a JSON object")

    check = pin.get("provenanceCheck") or {}
    expected_repo = check.get("expectedRepo", pin.get("repo"))
    expected_ver = check.get("expectedVersion", pin.get("version"))
    expected_verus = int(check.get("expectedVerusCrates", pin.get("verusCrates", 16)))
    expected_s5 = int(check.get("expectedS5Kernels", len(pin.get("s5Kernels") or [])))

    if prov.get("repo") != expected_repo:
        raise RustEnvironmentError(f"provenance repo mismatch: {prov.get('repo')!r} != {expected_repo!r}")
    if prov.get("version") != expected_ver:
        raise RustEnvironmentError(f"provenance version mismatch: {prov.get('version')!r} != {expected_ver!r}")
    if int(prov.get("verus_crates", -1)) != expected_verus:
        raise RustEnvironmentError(f"provenance verus_crates mismatch: {prov.get('verus_crates')!r} != {expected_verus}")
    if int(prov.get("s5_kernels", -1)) != expected_s5:
        raise RustEnvironmentError(f"provenance s5_kernels mismatch: {prov.get('s5_kernels')!r} != {expected_s5}")

    allow_ed = allow_placeholder_commit if allow_placeholder_edition is None else allow_placeholder_edition
    if not allow_ed and not pin.get("editionPlaceholder"):
        if prov.get("edition") != pin.get("edition"):
            raise RustEnvironmentError(
                f"provenance edition mismatch: {prov.get('edition')!r} != {pin.get('edition')!r}"
            )
    if "git_commit" in prov and not allow_placeholder_commit and not pin.get("commitPlaceholder"):
        if prov["git_commit"] != pin.get("commit"):
            raise RustEnvironmentError(
                f"provenance git_commit mismatch: {prov.get('git_commit')!r} != {pin.get('commit')!r}"
            )
    return prov


def _safe_extract_binary(tarball: Path, member_name: str, dest_binary: Path) -> None:
    """Extract only the single regular binary file from `tarball`, rejecting traversal/links."""
    dest_binary.parent.mkdir(parents=True, exist_ok=True)
    with tarfile.open(tarball, "r:gz") as tf:
        chosen = None
        for member in tf.getmembers():
            norm = member.name.lstrip("./")
            if member.name.startswith("/") or ".." in Path(member.name).parts:
                raise RustEnvironmentError(f"unsafe tarball member path: {member.name!r}")
            if member.issym() or member.islnk() or member.isdev() or member.isfifo():
                raise RustEnvironmentError(f"unsafe non-regular tarball member: {member.name!r}")
            if norm == member_name or Path(norm).name == member_name:
                if not member.isreg():
                    raise RustEnvironmentError(f"binary member {member.name!r} is not a regular file")
                chosen = member
                break
        if chosen is None:
            raise RustEnvironmentError(f"tarball does not contain expected binary {member_name!r}")
        src = tf.extractfile(chosen)
        if src is None:
            raise RustEnvironmentError(f"could not read tarball member {chosen.name!r}")
        tmp_path = dest_binary.with_suffix(".tmp")
        with src, tmp_path.open("wb") as out:
            shutil.copyfileobj(src, out)
        tmp_path.chmod(stat.S_IRUSR | stat.S_IWUSR | stat.S_IXUSR | stat.S_IRGRP | stat.S_IXGRP | stat.S_IROTH | stat.S_IXOTH)
        tmp_path.replace(dest_binary)


def _default_download(url: str, dest: Path) -> None:
    if not url.startswith(ALLOWED_URL_PREFIX):
        raise RustEnvironmentError(f"refusing untrusted release URL {url!r} (must start with {ALLOWED_URL_PREFIX!r})")
    req = urllib.request.Request(url, headers={"User-Agent": "forshor-submissions-ci"})
    with urllib.request.urlopen(req, timeout=120) as resp, dest.open("wb") as out:
        shutil.copyfileobj(resp, out)


def install_pinned_binary(
    *,
    pin_path: Path = DEFAULT_PIN,
    dest_dir: Path,
    target: Optional[str] = None,
    downloader: Optional[Callable[[str, Path], None]] = None,
    local_binary: Optional[Path] = None,
    expected_binary_sha256: Optional[str] = None,
) -> Dict[str, Any]:
    """Ensure the pinned ForShor-Rust binary is installed in `dest_dir/forshor` and verified."""
    pin = load_pin(pin_path)
    triple = target or detect_target_triple()
    targets = pin.get("targets") or {}
    if triple not in targets:
        raise RustEnvironmentError(f"target triple {triple!r} not in pin targets ({sorted(targets)})")
    spec = targets[triple]

    dest_dir.mkdir(parents=True, exist_ok=True)
    bin_name = str(spec.get("binaryPath") or "forshor")
    dest_binary = dest_dir / Path(bin_name).name

    if local_binary is not None:
        if not local_binary.is_file():
            raise RustEnvironmentError(f"local binary does not exist: {local_binary}")
        actual_sha = sha256_file(local_binary)
        want_sha = expected_binary_sha256
        if want_sha is None and not spec.get("sha256Placeholder"):
            want_sha = _require_real_sha256(spec.get("binarySha256"), f"targets.{triple}.binarySha256")
        if want_sha is not None and actual_sha != want_sha:
            raise RustEnvironmentError(f"local binary SHA-256 mismatch: {actual_sha} != {want_sha}")
        if local_binary.resolve() != dest_binary.resolve():
            shutil.copy2(local_binary, dest_binary)
        prov = verify_provenance(dest_binary, pin, allow_placeholder_commit=bool(pin.get("commitPlaceholder")))
        return {
            "target": triple,
            "binary": str(dest_binary),
            "binarySha256": actual_sha,
            "provenance": prov,
            "source": "local",
        }

    # Remote / cached path: fail closed on unpinned target checksums!
    if spec.get("sha256Placeholder"):
        raise RustEnvironmentError(
            f"pin target {triple!r} has an unpinned target checksum; "
            "populate release checksums or supply --local-binary"
        )
    expected_tar_sha = _require_real_sha256(spec.get("tarballSha256"), f"targets.{triple}.tarballSha256")
    expected_bin_sha = _require_real_sha256(spec.get("binarySha256"), f"targets.{triple}.binarySha256")
    url = str(spec.get("url") or "")
    if not url.startswith(ALLOWED_URL_PREFIX):
        raise RustEnvironmentError(f"untrusted release URL for {triple!r}: {url!r}")

    # Fast cache hit if already present with exact binary SHA-256 and provenance.
    if dest_binary.is_file() and sha256_file(dest_binary) == expected_bin_sha:
        prov = verify_provenance(dest_binary, pin)
        return {
            "target": triple,
            "binary": str(dest_binary),
            "binarySha256": expected_bin_sha,
            "provenance": prov,
            "source": "cache",
        }

    dl = downloader or _default_download
    with tempfile.TemporaryDirectory(prefix="forshor-rust-dl-") as td:
        tarball = Path(td) / f"forshor-rust-{triple}.tar.gz"
        dl(url, tarball)
        got_tar_sha = sha256_file(tarball)
        if got_tar_sha != expected_tar_sha:
            raise RustEnvironmentError(
                f"tarball SHA-256 mismatch for {triple}: got {got_tar_sha}, expected {expected_tar_sha}"
            )
        _safe_extract_binary(tarball, bin_name, dest_binary)

    got_bin_sha = sha256_file(dest_binary)
    if got_bin_sha != expected_bin_sha:
        dest_binary.unlink(missing_ok=True)
        raise RustEnvironmentError(
            f"extracted binary SHA-256 mismatch for {triple}: got {got_bin_sha}, expected {expected_bin_sha}"
        )

    prov = verify_provenance(dest_binary, pin)
    return {
        "target": triple,
        "binary": str(dest_binary),
        "tarballSha256": expected_tar_sha,
        "binarySha256": got_bin_sha,
        "provenance": prov,
        "source": "release",
    }


def main(argv: Optional[list[str]] = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    sub = ap.add_subparsers(dest="command", required=True)

    p_inst = sub.add_parser("install", help="Install and verify the pinned ForShor-Rust binary")
    p_inst.add_argument("--pin", type=Path, default=DEFAULT_PIN)
    p_inst.add_argument("--dest", type=Path, required=True)
    p_inst.add_argument("--target", default=None)
    p_inst.add_argument("--local-binary", type=Path, default=None)
    p_inst.add_argument("--expected-binary-sha256", default=None)

    p_ver = sub.add_parser("verify-binary", help="Verify an existing binary's SHA-256 and --provenance")
    p_ver.add_argument("--pin", type=Path, default=DEFAULT_PIN)
    p_ver.add_argument("--binary", type=Path, required=True)
    p_ver.add_argument("--target", default=None)
    p_ver.add_argument(
        "--allow-placeholder",
        action="store_true",
        help="Explicitly allow an unpinned target checksum in a custom pin file",
    )

    sub.add_parser("target", help="Print detected host Rust target triple")

    p_info = sub.add_parser("pin-info", help="Print validated pin metadata")
    p_info.add_argument("--pin", type=Path, default=DEFAULT_PIN)

    args = ap.parse_args(argv)
    try:
        if args.command == "target":
            print(detect_target_triple())
            return 0
        if args.command == "pin-info":
            print(json.dumps(load_pin(args.pin), indent=2, sort_keys=True))
            return 0
        if args.command == "verify-binary":
            pin = load_pin(args.pin)
            triple = args.target or detect_target_triple()
            targets = pin.get("targets") or {}
            if triple not in targets:
                raise RustEnvironmentError(f"target triple {triple!r} not in pin targets ({sorted(targets)})")
            spec = targets[triple]
            actual_sha = sha256_file(args.binary)
            if spec.get("sha256Placeholder"):
                if not args.allow_placeholder:
                    raise RustEnvironmentError(
                        f"pin target {triple!r} has an unpinned target checksum; "
                        "populate release checksums or pass --allow-placeholder explicitly"
                    )
            else:
                want_sha = _require_real_sha256(spec.get("binarySha256"), f"targets.{triple}.binarySha256")
                if actual_sha != want_sha:
                    raise RustEnvironmentError(f"binary SHA-256 mismatch: {actual_sha} != {want_sha}")
            prov = verify_provenance(
                args.binary,
                pin,
                allow_placeholder_commit=bool(args.allow_placeholder and pin.get("commitPlaceholder")),
                allow_placeholder_edition=bool(args.allow_placeholder and pin.get("editionPlaceholder")),
            )
            print(json.dumps({"binary": str(args.binary), "binarySha256": actual_sha, "provenance": prov}, indent=2))
            return 0
        res = install_pinned_binary(
            pin_path=args.pin,
            dest_dir=args.dest,
            target=args.target,
            local_binary=args.local_binary,
            expected_binary_sha256=args.expected_binary_sha256,
        )
        print(json.dumps(res, indent=2, sort_keys=True))
        return 0
    except RustEnvironmentError as err:
        print(f"rust_environment: {err}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
