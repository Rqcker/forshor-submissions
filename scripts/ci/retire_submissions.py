#!/usr/bin/env python3
"""Operator retirement: ask the publisher to remove named published submissions from the live board.

The publisher removes every row those submissions own, on every board and delta, rebuilds ranks and headlines, and records the
ids as retired, so the same commits can never be published again. The model, the epoch and the record of finished evaluations
do not change. A remaining entry that names a retired submission as its input is refused and listed, unless it is retired in
the same call. A dry run (the default) writes nothing and returns what would be removed. Run from `publish-results.yml`
(workflow_dispatch on main).

  RETIRE_SUBMISSIONS=<id,id,...> RETIRE_REASON='<one line>' python3 -I scripts/ci/retire_submissions.py [--real]
  # PUBLISHER_URL, PUBLISHER_TOKEN; summary to GITHUB_STEP_SUMMARY, result to retirement-result.json
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import re
import urllib.error
import urllib.request

HEX40 = re.compile(r"^[0-9a-f]{40}$")
REASON = re.compile(r"^[\x20-\x7e]{1,300}$")
MAX_IDS = 100


def parse_ids(text: str) -> list[str]:
    """Comma-separated full 40-hex submission ids (the PR head commits), each once."""
    ids = [part.strip() for part in (text or "").split(",") if part.strip()]
    if not ids:
        raise ValueError("retire_submissions lists no submission id")
    if len(ids) > MAX_IDS:
        raise ValueError(f"retire_submissions lists more than {MAX_IDS} ids")
    bad = [i for i in ids if not HEX40.match(i)]
    if bad:
        raise ValueError(f"not a full 40-hex submission id: {', '.join(bad[:5])}")
    if len(set(ids)) != len(ids):
        raise ValueError("retire_submissions lists an id twice")
    return ids


def parse_reason(text: str) -> str:
    reason = (text or "").strip()
    if not REASON.match(reason):
        raise ValueError("retire_reason must be one line of 1 to 300 printable ASCII characters")
    return reason


def call(url: str, token: str, method: str, path: str, body: dict | None = None, timeout: float = 330) -> tuple[int, dict]:
    data = None if body is None else json.dumps(body).encode()
    headers = {"Authorization": f"Bearer {token}"}
    if body is not None:
        headers["Content-Type"] = "application/json"
    request = urllib.request.Request(url.rstrip("/") + path, data=data, method=method, headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return response.status, json.load(response)
    except urllib.error.HTTPError as error:
        try:
            return error.code, json.load(error)
        except ValueError:
            return error.code, {"error": f"HTTP {error.code}"}


def build_request(ids: list[str], reason: str, release: dict, state: dict, dry_run: bool) -> dict:
    """The request body, checked against the live state first: every id must be a currently published submission."""
    published = set(state.get("submissionIds", []))
    missing = [i for i in ids if i not in published]
    if missing:
        raise ValueError(f"not a currently published submission: {', '.join(missing)}")
    return {"schema": "forshor.retire/v2", "publisherCommit": release["publisherCommit"], "baseGeneration": str(state["baseGeneration"]),
            "submissionIds": ids, "reason": reason, "dryRun": bool(dry_run)}


def _fmt(score) -> str:
    return f"{score:.6e}" if isinstance(score, (int, float)) else "?"


def summary(status: int, request: dict | None, result: dict, dry_run: bool) -> str:
    mode = "Dry run" if dry_run else "Real run"
    ids = request["submissionIds"] if request else []
    lines = [f"## Operator retirement ({mode}): {len(ids)} submission(s)", ""]
    if request:
        lines += [f"Reason: {request['reason']}", "", f"Publisher `{request['publisherCommit'][:12]}`, generation {request['baseGeneration']}, HTTP {status}", ""]
    if status != 200:
        lines += ["**Refused; nothing was changed by this call.**", "", f"Reason: `{result.get('reason', result.get('error', '?'))}`"]
        for d in result.get("dependents", []):
            lines.append(f"- dependent `{d['submissionId']}` ({d.get('pullRequestUrl') or 'no PR'}) names `{d['dependsOn']}` via {d['via']}")
        return "\n".join(lines) + "\n"
    lines += [f"- retired: **{result['retired']}**; snapshot `{result['previousSnapshot']}` -> `{result['snapshotId']}`",
              f"- submissions: {result['submissions']['before']} -> {result['submissions']['after']}; "
              f"retired ids on record: {result['retiredSubmissionIds']}; finished evaluations kept: {result['completedEvaluations']}", "",
              "| board/delta | rows removed |", "| --- | ---: |"]
    for key, count in result["removedByBoard"].items():
        lines.append(f"| {key} | {count} |")
    lines += ["", "| removed row | board/delta | rank | Q | T |", "| --- | --- | ---: | ---: | ---: |"]
    for r in result["removedRows"]:
        lines.append(f"| {r['name']} (`{r['rowId'][:12]}`) | {r['board']}/{r['delta']} | {r['rank']} | {r['qubits']} | {_fmt(r['T'])} |")
    lines += ["", "| board | headline before | headline after |", "| --- | --- | --- |"]
    for h in result["headlines"]:
        cell = lambda x: f"{x['name']} (`{x['rowId'][:12]}`, Q x T {_fmt(x['score'])})" if x else "none"  # noqa: E731
        lines.append(f"| {h['board']} | {cell(h['before'])} | {cell(h['after'])} |")
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--real", action="store_true", help="Write and move the pointer (default: dry run)")
    args = parser.parse_args(argv)
    dry_run = not args.real
    ids = parse_ids(os.environ.get("RETIRE_SUBMISSIONS", ""))
    reason = parse_reason(os.environ.get("RETIRE_REASON", ""))
    url, token = os.environ["PUBLISHER_URL"], os.environ["PUBLISHER_TOKEN"]
    request, (status, result) = None, (0, {})
    status, release = call(url, token, "GET", "/v2/release")
    if status == 200:
        status, state = call(url, token, "GET", "/v2/state")
        if status == 200:
            try:
                request = build_request(ids, reason, release, state, dry_run)
            except ValueError as error:
                status, result = 400, {"reason": str(error)}
            else:
                status, result = call(url, token, "POST", "/v2/retire", request)
        else:
            result = state
    else:
        result = release
    print(json.dumps({"dryRun": dry_run, "submissionIds": ids, "status": status}))
    text = summary(status, request, result, dry_run)
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as out:
            out.write(text)
    print(text)
    Path("retirement-result.json").write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    return 0 if status == 200 else 1


if __name__ == "__main__":
    raise SystemExit(main())
