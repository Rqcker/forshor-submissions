"""Staging a re-pricing input from a release asset: the digest gate, the URL gate and the part protocol, against a fake publisher."""
import base64
import gzip
import hashlib
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import stage_reprice_input as s  # noqa: E402

URL = s.ALLOWED_PREFIX + "v1.1.0/reprice-input.json.gz"


def asset(doc=None, size=0):
    doc = doc if doc is not None else {"schema": "forshor.reprice-epoch-input/v2", "rows": ["x" * size]}
    gz = gzip.compress(json.dumps(doc).encode(), mtime=0)
    return gz, hashlib.sha256(gz).hexdigest()


class Gates(unittest.TestCase):
    def test_url_must_be_a_forshor_rust_release_asset(self):
        for bad in ("https://example.com/x.gz", "http://github.com/zapatacomputing/ForShor-Rust/releases/download/a",
                    "https://github.com/zapatacomputing/ForShor-Rust-evil/releases/download/a",
                    s.ALLOWED_PREFIX + "a b"):
            with self.assertRaises(s.Refused):
                s.check_inputs(bad, "a" * 64, "b" * 64)
        s.check_inputs(URL, "a" * 64, "b" * 64)

    def test_digests_must_be_hex64(self):
        for g, i in (("A" * 64, "b" * 64), ("a" * 63, "b" * 64), ("a" * 64, ""), ("", "b" * 64)):
            with self.assertRaises(s.Refused):
                s.check_inputs(URL, g, i)

    def test_digest_mismatch_is_refused(self):
        gz, sha = asset()
        with self.assertRaises(s.Refused):
            s.verify(gz, "0" * 64)
        self.assertGreater(s.verify(gz, sha), 0)

    def test_not_gzip_or_wrong_schema_is_refused(self):
        raw = b"not gzip"
        with self.assertRaises(s.Refused):
            s.verify(raw, hashlib.sha256(raw).hexdigest())
        gz, sha = asset({"schema": "something-else"})
        with self.assertRaises(s.Refused):
            s.verify(gz, sha)
        gz, sha = asset([1, 2])
        with self.assertRaises(s.Refused):
            s.verify(gz, sha)


class Staging(unittest.TestCase):
    def test_parts_reassemble_and_last_reports_staged(self):
        gz, sha = asset(size=9_000_000)   # compresses small; force several parts by shrinking PART
        seen = []

        def fake_post(url, token, body, timeout=600):
            self.assertTrue(url.endswith("/v2/migrate-epoch/stage"))
            self.assertEqual(body["schema"], s.STAGE_SCHEMA)
            seen.append(body)
            done = len(seen) == body["parts"]
            return 200, {"staged": done, "path": "private-staging/v2/reprice-epoch/x.json" if done else None}

        with patch.object(s, "PART", 1000), patch.object(s, "post", fake_post):
            out = s.stage("http://pub/", "local", gz, sha, "b" * 64)
        self.assertTrue(out["staged"])
        self.assertGreater(len(seen), 1)
        self.assertEqual([b["part"] for b in seen], list(range(len(seen))))
        self.assertEqual(base64.b64decode("".join(b["data"] for b in seen)), gz)
        self.assertTrue(all(b["gzipSha256"] == sha and b["inputSha256"] == "b" * 64 for b in seen))

    def test_a_refused_part_stops(self):
        gz, sha = asset()
        with patch.object(s, "post", lambda *a, **k: (400, {"error": "no"})):
            with self.assertRaises(RuntimeError):
                s.stage("http://pub", "local", gz, sha, "b" * 64)

    def test_main_refuses_before_calling_the_publisher(self):
        gz, sha = asset()
        env = {"REPRICE_INPUT_URL": URL, "REPRICE_INPUT_GZIP_SHA256": "0" * 64, "REPRICE_INPUT_SHA256": "b" * 64,
               "PUBLISHER_URL": "http://pub", "PUBLISHER_TOKEN": "local"}
        called = []
        with patch.dict("os.environ", env, clear=False), patch.object(s, "download", lambda url: gz), \
                patch.object(s, "post", lambda *a, **k: called.append(1) or (200, {})):
            self.assertEqual(s.main(), 1)
        self.assertEqual(called, [])


if __name__ == "__main__":
    unittest.main()
