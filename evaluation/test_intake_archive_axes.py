"""The archive axes `negation` and `steps` reach the archive write (`intake_v2.publish_verification` -> `archive_write`).

A scratch-negation policy and a catalytic-steps policy are results of their own: the archive must record WHICH result was published, so
`publish_verification` derives the two axes from the priced request (`archive_policy.axes_of_request`) and passes them on, beside the axes it
binds itself. These tests drive the REAL producer flow (`policy_source.validate`, `intake_v2.verify_submission`, `intake_v2.publish_verification`
with ForShor's build and the STO mirror stood in for, as the price-level matrix does) up to the archive call and record what it receives.

  * `TestFlowReachesArchive` (runs in every tree): a recording `archive_write` stub receives `negation="scratch"` for the scratch policy, a
    `steps` dict for the catalytic-steps policy (a hybrid with a catalytic step 1), and neither for the plain twin. The request-derived axes come
    from `archive_policy.axes_of_request`; where this tree's archive module has none (the verification INPUTS exclude it: the final tree takes the
    site clone's file) the test installs a minimal stand-in so that the wiring is what is tested. With the helper removed nothing extra is passed.
  * `ArchiveKeysDiffer` (skipped unless the REAL `archive_policy.axes_of_request` exists): the three requests are written through `write_policy`
    with the request-derived axes into a temporary git checkout, and their archive kinds (`entry_kind`) are pairwise distinct.

    python -m pytest evaluation/test_intake_archive_axes.py -q -p no:cacheprovider      (from the repository root)
"""
from __future__ import annotations

import copy
import gzip
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import pytest

EVAL = Path(__file__).resolve().parent
ROOT = EVAL.parent
DATA = EVAL / "export_v2" / "pytests" / "data"
for p in (EVAL, ROOT, EVAL / "export_v2" / "pytests", ROOT / "scripts" / "ci", EVAL / "starter" / "pack" / "harness"):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))
import archive_policy  # noqa: E402
import intake_v2  # noqa: E402
import policy_source as ps  # noqa: E402
from export_v2 import canon, epoch, evidence  # noqa: E402

HAS_AXES = hasattr(archive_policy, "axes_of_request")
HEAD, LOGIN, AT = "c" * 40, "axes", "2026-12-08T12:00:00Z"


def _gz(name):
    d = json.loads(gzip.decompress((DATA / (name + ".json.gz")).read_bytes()))
    return d["document"] if isinstance(d, dict) and "document" in d and "bands" not in d else d


# ---- the policy: the checked-in coherent reference print and the Lean text that prints it (the matrix's `render_text`, one body)
_BODY_SRC = gzip.decompress((DATA / "leaf_prints/policy/S-X-none.Template.lean.gz").read_bytes()).decode()
_BODY = _BODY_SRC[_BODY_SRC.index("/-!"):_BODY_SRC.index("negation := .oneQubit") + len("negation := .oneQubit")]
_PFX = ("import ForShor.ShorVerification.Framework.ToomCookTable\nimport ForShor.ShorVerification.Framework.Policy\n"
        "import ForShor.ShorVerification.Submission.Decide\n")
_CAT = "(.catalytic ⟨1, 3, by decide, by decide, by decide⟩)"


def lean_text(*, scratch=False, step1_catalytic=False):
    """Plain / scratch: the coherent reference body. step1_catalytic: the measured hybrid with a catalytic step 1 (the A1 shape, matrix cell H03)."""
    body = _BODY.replace("negation := .oneQubit", "negation := .scratch") if scratch else _BODY
    extra, imports = "", _PFX
    if step1_catalytic:
        imports += ("import ForShor.ShorVerification.Framework.ComparatorChoice\nimport ForShor.ShorVerification.Framework.FullRunDesign\n")
        extra = ("def submittedDesign : Shor.SubmissionDesign := { readout := .semiclassical }\n"
                 "def submittedComparator : Shor.ComparatorChoice := .hrsPPHybrid\n"
                 f"def submittedFullRunDesign : Shor.FullRunDesign :=\n  {{ step1 := some {_CAT} }}\n")
    return f"{imports}\n{body}\n\n{extra}\nend PolicySubmission\n"


def printed_document(*, scratch=False, step1_catalytic=False):
    doc = copy.deepcopy(_gz("hybrid_e2e_B_measured" if step1_catalytic else "leaf_prints/policy/C-X-none"))
    if scratch:
        doc["negation"] = "scratch"
    if step1_catalytic:
        doc["submitted_full_run"] = {"schema": "forshor.full-run-selection/v1", "design": {
            "schema": "forshor.design-local/v1", "qft": {},
            "phase_product": {"step1": {"backend": "catalytic", "max_error": "1e-3"}}}}
    return doc


SPECS = {"plain": {}, "negation": {"scratch": True}, "steps": {"step1_catalytic": True}}


def _axes_stand_in(request):
    """What `archive_policy.axes_of_request` returns for `negation` and `steps` (the only keys the intake reads), for a tree whose archive module has none."""
    out = {}
    if (request.get("archive") or {}).get("negation") is not None:
        out["negation"] = request["archive"]["negation"]
    for p in request.get("priced", []):
        if p.get("board") == "full" and p.get("delta") == "1e-2":
            run = (p.get("panel") or {}).get("fullRun") or {}
            block = (run.get("hybrid") or {}).get("phaseSteps") or ((run.get("aqft") or {}).get("design") or {}).get("phaseSteps")
            steps = {n: {"backend": x["backend"], "max_error": x["maxError"]} for n, x in ((block or {}).get("steps") or {}).items()
                     if x.get("backend") == "catalytic" and x.get("maxError")}
            if steps:
                out["steps"] = dict(sorted(steps.items()))
    return out


@pytest.fixture
def flow(monkeypatch):
    """`flow(name)` -> (what the archive write received, the publish request sent). ForShor's build and the STO mirror are stood in for."""
    model = epoch.model_of()
    mirror = {"harness": "check_banded_policy", "widths": "exact", "verdict": "accepted", "recordSha256": "b" * 64,
              "claim": "policy-algebra-and-exact-widths",
              "ran": {"lean": model["lean"], "stoCommit": model["sto"]["commit"], "forshorPin": model["forshor"]["pin"]}}
    state = {"epoch": canon.epoch_of(model), "model": model, "baseGeneration": "1", "nextNumbers": {LOGIN: 1}, "completedEvaluations": {},
             "submissionIds": [], "publication": {"updatedAt": AT, "snapshotId": "s" * 64}}
    sent = []

    def request_json(url, token, payload=None):
        if url.endswith("/v2/state"):
            return state
        sent.append(payload)
        return {"snapshotId": "n" * 64, "published": True}

    if not HAS_AXES:
        monkeypatch.setattr(archive_policy, "axes_of_request", _axes_stand_in, raising=False)
    monkeypatch.setattr(intake_v2, "request_json", request_json)
    monkeypatch.setattr(intake_v2, "_now", lambda: AT)
    monkeypatch.setattr(evidence, "stomirror_from_envelope", lambda *a, **k: (mirror, None))
    monkeypatch.setattr(evidence.EvidenceStore, "stomirror", lambda self, *a, **k: (mirror, None))
    monkeypatch.setattr(evidence, "run_mirror", lambda *a, **k: {"record": {"verdict": "accepted"}})
    # RN00: a scratch policy is refused by `forshor_record` until its IR price is checked with the negation; this test is about the archive call
    monkeypatch.setattr(intake_v2, "forshor_record", lambda eng, P, doc, pin: {
        "verified": True, "bandsAgree": True, "irPriceAgrees": True, "claim": evidence.FORSHOR_CLAIM, "forshorCommit": pin})

    def run(name, real_archive=False):
        spec = SPECS[name]
        doc = printed_document(**spec)
        monkeypatch.setattr(intake_v2, "forshor_build", lambda *a, **k: copy.deepcopy(doc))
        text = lean_text(**spec)
        ps.validate(text)
        qualify = bool(spec.get("step1_catalytic") or ps.declared_coherent_design(text))
        tmp = Path(tempfile.mkdtemp())
        v = intake_v2.verify_submission(None, lean_policy=text, login=LOGIN, tree=tmp, workdir=tmp / "w", forshor_tree=tmp,
                                        qualify_readout=qualify, log=lambda s: None)
        received = []

        def archive_write(v_, check=None, **kind):
            received.append(kind)
            if real_archive:
                # freeing:audit-fix B2 -- the real archive writer, with the intake's own `check` callback: what it records is what the intake compares
                checkout = Path(tempfile.mkdtemp())
                (checkout / archive_policy.INDEX_PATH).parent.mkdir(parents=True, exist_ok=True)
                variant = {}
                archive_policy.write_policy(checkout, v_, login=LOGIN, pull=43, head_sha=HEAD, run_id="7", source=v_["leanSource"], summary=None,
                                            variant=variant, check=check, **kind)
                return {"path": "p", "commit": "e" * 40, "added": True, "duplicates": [], "primitiveFrom": variant.get("primitiveFrom"),
                        "boards": variant.get("boards")}
            return {"path": "p", "commit": "e" * 40, "added": True, "duplicates": [], "primitiveFrom": None, "boards": None}

        del sent[:]
        intake_v2.publish_verification(v, login=LOGIN, pull=43, url="http://p", token="t", workdir=tmp / "pub", head_sha=HEAD, run_id="7",
                                       archive_commit="e" * 40, archive_write=archive_write, qualified_in_run=True, log=lambda s: None)
        assert len(received) == 1, "one archive write per publication"
        return received[0], copy.deepcopy(sent[-1])

    return run


class TestFlowReachesArchive:
    def test_scratch_negation_reaches_the_archive_write(self, flow):
        kind, request = flow("negation")
        assert kind.get("negation") == "scratch"
        assert request["archive"]["negation"] == "scratch"
        assert "steps" not in kind

    def test_catalytic_steps_reach_the_archive_write(self, flow):
        kind, _ = flow("steps")
        assert isinstance(kind.get("steps"), dict) and "step1" in kind["steps"]
        assert kind["steps"]["step1"]["backend"] == "catalytic"
        assert "negation" not in kind

    def test_the_plain_twin_passes_neither_axis(self, flow):
        kind, _ = flow("plain")
        assert "negation" not in kind and "steps" not in kind
        assert kind["readout"] == "coherent"


class TestScratchBoardsAgreeWithThePricedRequest:
    """B2 (audit-fix): the real archive writer records the boards a scratch-negation request prices (the standalone board alone), so the
    intake's own comparison of the archived boards with the request's passes; the plain twin keeps both boards."""

    @pytest.mark.skipif(not HAS_AXES, reason="archive_policy has no axes_of_request")
    def test_a_scratch_negation_policy_is_archived_on_the_board_it_prices(self, flow):
        kind, request = flow("negation", real_archive=True)          # raises Incomplete if the archive and the request disagree
        assert kind.get("negation") == "scratch"
        assert request["submission"]["boards"] == ["pp"]
        assert sorted({p["board"] for p in request["priced"]}) == ["pp"]
        assert request["archive"]["negation"] == "scratch"

    def test_the_plain_twin_is_archived_on_both_boards(self, flow):
        _, request = flow("plain", real_archive=True)
        assert sorted(request["submission"]["boards"]) == ["full", "pp"]


def test_without_axes_of_request_nothing_extra_is_passed(flow, monkeypatch):
    monkeypatch.delattr(archive_policy, "axes_of_request")
    for name in SPECS:
        kind, _ = flow(name)
        assert "negation" not in kind and "steps" not in kind


@unittest.skipUnless(HAS_AXES, "archive_policy has no axes_of_request (the site clone's archive module is not in this tree)")
class ArchiveKeysDiffer(unittest.TestCase):
    SOURCE = "namespace PolicySubmission\n-- the file\n"

    @staticmethod
    def checkout():
        tmp = tempfile.TemporaryDirectory()
        path = Path(tmp.name)
        subprocess.run(["git", "init", "-q", str(path)], check=True)
        (path / archive_policy.INDEX_PATH).parent.mkdir(parents=True)
        return tmp, path

    @pytest.fixture(autouse=True)
    def _flow(self, flow):
        self._run = flow

    def entry_kind_of(self, name):
        _, request = self._run(name)
        axes = archive_policy.axes_of_request(request)
        v = {"digest": request["submission"]["policyDigest"], "mode": request["priced"][0]["panel"]["policyJson"]["mode"], "board": "pp",
             "policy": {"bands": []}, "createdAt": "2026-12-01T10:00:00Z", "envelope": {"record": {"verdict": "accepted"}},
             "leanSource": self.SOURCE, "leanSha256": archive_policy.sha256(self.SOURCE)}
        tmp, path = self.checkout()
        self.addCleanup(tmp.cleanup)
        pp_entry = None
        if hasattr(archive_policy, "order_finding_axes") and archive_policy.order_finding_axes(axes):
            pp_entry = "a0" * 20
            self.assertTrue(archive_policy.write_policy(path, v, login="participant", pull=1, head_sha=pp_entry, run_id="8", source=self.SOURCE))
        self.assertTrue(archive_policy.write_policy(path, v, login="participant", pull=2 if pp_entry else 1, head_sha="a1" * 20, run_id="9",
                                                    source=self.SOURCE, pp_entry=pp_entry, **axes))
        entry = next(p for p in archive_policy.read_index(path)["policies"] if p["policy_id"] == "a1" * 20)
        archive_policy.check_entry(entry)
        return axes, entry, archive_policy.entry_kind(entry)

    def test_the_three_archive_kinds_are_pairwise_distinct(self):
        got = {name: self.entry_kind_of(name) for name in SPECS}
        self.assertNotIn("negation", got["plain"][0]); self.assertNotIn("steps", got["plain"][0])
        self.assertEqual(got["negation"][2]["negation"], "scratch")
        self.assertIn("step1", got["steps"][2]["steps"])
        texts = {name: json.dumps(kind, sort_keys=True) for name, (_, _, kind) in got.items()}
        self.assertEqual(len(set(texts.values())), len(texts), texts)
