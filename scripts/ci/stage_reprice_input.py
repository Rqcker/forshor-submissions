#!/usr/bin/env python3
"""Stage a re-pricing migration input in the publisher from CI (publish-results.yml, migrate-epoch job).

The input (`forshor.reprice-epoch-input/v2`, tens of MB) is built off-site from the live snapshot and the pinned release, then
published gzipped as an asset of a ForShor-Rust GitHub release. This script downloads that asset, refuses it unless its sha256
equals the digest the operator named in the dispatch, and sends it to `POST /v2/migrate-epoch/stage` in base64 parts. The
publisher reassembles the parts, checks the gzip digest and the input digest again, and only then writes the private staging
object. Staging changes nothing on the live board; the migration that follows names the same input digest.

  REPRICE_INPUT_URL=<release asset URL> REPRICE_INPUT_GZIP_SHA256=<64 hex> REPRICE_INPUT_SHA256=<64 hex> \
    PUBLISHER_URL=... PUBLISHER_TOKEN=... python3 -I scripts/ci/stage_reprice_input.py
"""
from __future__ import annotations

import base64
import gzip
import hashlib
import json
import os
import re
import sys
import urllib.error
import urllib.request

sys.dont_write_bytecode = True

# Only release assets of the verifier repository are fetched. The digest check below is what makes the bytes trustworthy;
# the prefix keeps the job from fetching arbitrary hosts.
ALLOWED_PREFIX = "https://github.com/zapatacomputing/ForShor-Rust/releases/download/"
HEX64 = re.compile(r"[0-9a-f]{64}")
MAX_GZIP_BYTES = 64 * 1024 * 1024        # the asset as downloaded
MAX_INPUT_BYTES = 512 * 1024 * 1024      # the input once decompressed
PART = 6_000_000                         # base64 characters per stage request (the publisher reads at most 8 MB a request)
STAGE_SCHEMA = "forshor.reprice-epoch-stage/v1"


class Refused(ValueError):
    """The asset or the inputs were not acceptable; nothing was sent to the publisher."""


def check_inputs(url: str, gzip_sha: str, input_sha: str) -> None:
    if not url.startswith(ALLOWED_PREFIX) or any(c.isspace() for c in url):
        raise Refused(f"REPRICE_INPUT_URL must be a release asset under {ALLOWED_PREFIX}")
    if not HEX64.fullmatch(gzip_sha):
        raise Refused("REPRICE_INPUT_GZIP_SHA256 must be 64 lowercase hex characters")
    if not HEX64.fullmatch(input_sha):
        raise Refused("REPRICE_INPUT_SHA256 must be 64 lowercase hex characters")


def download(url: str, limit: int = MAX_GZIP_BYTES) -> bytes:
    req = urllib.request.Request(url, headers={"Accept": "application/octet-stream", "User-Agent": "forshor-submissions-ci"})
    with urllib.request.urlopen(req, timeout=300) as response:
        data = response.read(limit + 1)
    if len(data) > limit:
        raise Refused(f"the asset is larger than {limit} bytes")
    return data


def verify(gz: bytes, gzip_sha: str) -> int:
    """Check the asset against the named digest and that it is a gzip of a JSON object of bounded size; return its size."""
    got = hashlib.sha256(gz).hexdigest()
    if got != gzip_sha:
        raise Refused(f"the asset's sha256 is {got}, not the named {gzip_sha}")
    try:
        with gzip.GzipFile(fileobj=__import__("io").BytesIO(gz)) as stream:
            raw = stream.read(MAX_INPUT_BYTES + 1)
    except (OSError, EOFError) as error:
        raise Refused(f"the asset is not a gzip stream: {error}") from None
    if len(raw) > MAX_INPUT_BYTES:
        raise Refused(f"the input is larger than {MAX_INPUT_BYTES} bytes")
    try:
        doc = json.loads(raw)
    except ValueError:
        raise Refused("the input is not JSON") from None
    if not isinstance(doc, dict) or doc.get("schema") != "forshor.reprice-epoch-input/v2":
        raise Refused("the input is not a forshor.reprice-epoch-input/v2 document")
    return len(raw)


def parts_of(gz: bytes) -> list[str]:
    b64 = base64.b64encode(gz).decode()
    return [b64[i:i + PART] for i in range(0, len(b64), PART)]


def post(url: str, token: str, body: dict, timeout: int = 600) -> tuple[int, dict]:
    data = gzip.compress(json.dumps(body).encode(), mtime=0)
    req = urllib.request.Request(url, data=data, method="POST",
                                 headers={"Content-Type": "application/json", "Content-Encoding": "gzip"})
    if token != "local":   # local rehearsal publisher: no identity
        req.add_header("Authorization", f"Bearer {token}")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as response:
            status, text = response.status, response.read().decode()
    except urllib.error.HTTPError as error:
        status, text = error.code, error.read().decode()
    try:
        return status, json.loads(text)
    except ValueError:
        return status, {"error": text[:2000]}


def stage(publisher: str, token: str, gz: bytes, gzip_sha: str, input_sha: str) -> dict:
    parts = parts_of(gz)
    last: dict = {}
    for i, part in enumerate(parts):
        status, last = post(publisher.rstrip("/") + "/v2/migrate-epoch/stage", token,
                            {"schema": STAGE_SCHEMA, "inputSha256": input_sha, "gzipSha256": gzip_sha,
                             "part": i, "parts": len(parts), "data": part})
        print(json.dumps({"part": i, "parts": len(parts), "status": status} | {k: last.get(k) for k in ("staged", "path", "error", "reason")}))
        sys.stdout.flush()
        if status != 200:
            raise RuntimeError(f"the publisher refused part {i} of {len(parts)} (HTTP {status}): {last}")
    if not last.get("staged"):
        raise RuntimeError(f"the publisher did not report the input staged: {last}")
    return last


def main() -> int:
    url = os.environ.get("REPRICE_INPUT_URL", "").strip()
    gzip_sha = os.environ.get("REPRICE_INPUT_GZIP_SHA256", "").strip()
    input_sha = os.environ.get("REPRICE_INPUT_SHA256", "").strip()
    try:
        check_inputs(url, gzip_sha, input_sha)
        gz = download(url)
        size = verify(gz, gzip_sha)
    except Refused as error:
        text = f"## Re-pricing input not staged\n\n**Refused before calling the publisher; nothing was changed.**\n\nReason: `{error}`\n"
        print(text)
        if os.environ.get("GITHUB_STEP_SUMMARY"):
            with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as out:
                out.write(text)
        return 1
    print(json.dumps({"inputSha256": input_sha, "gzipSha256": gzip_sha, "gzipBytes": len(gz), "inputBytes": size,
                      "parts": len(parts_of(gz))}))
    result = stage(os.environ["PUBLISHER_URL"], os.environ["PUBLISHER_TOKEN"], gz, gzip_sha, input_sha)
    text = (f"## Re-pricing input staged\n\n- input `{input_sha}` ({size} bytes; gzip `{gzip_sha}`, {len(gz)} bytes)\n"
            f"- staged at `{result.get('path')}`\n")
    print(text)
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as out:
            out.write(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
