"""Use a disposable consumer checkout, without network or user cache access."""
import hashlib
import io
import json
import os
from pathlib import Path
import runpy
import shutil
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import patch
from urllib.error import HTTPError


class ClientTests(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.root = Path(work.name)
        self.name = "module_contract.py"
        self.content = b"ANSWER = 7"
        self.sha = "a" * 40
        pin = {"commit": self.sha, "files": {self.name: hashlib.sha256(self.content).hexdigest()}}
        (self.root / "workshop.lock.json").write_text(json.dumps(pin))
        src = Path(__file__).resolve().parents[1] / "tools/workshop_client.py"
        self.client = SimpleNamespace(**runpy.run_path(shutil.copyfile(src, self.root / src.name)))
        for context in (patch.object(Path, "home", return_value=self.root),
                        patch.dict(os.environ, WORKSHOP_TOOLS_DIR=""), patch("time.sleep")):
            context.start()
            self.addCleanup(context.stop)

    def test_transient_failure_uses_same_commit_and_verifies_cache(self):
        with patch("urllib.request.urlopen", side_effect=[
            HTTPError("raw", 503, "temporarily unavailable", {}, None), io.BytesIO(self.content)
        ]) as request:
            self.assertEqual(self.client.load("module_contract").ANSWER, 7)
            self.assertEqual(self.client.checked_bytes(self.name), self.content)
            self.assertEqual(request.call_count, 2)
            urls = [call.args[0].full_url for call in request.call_args_list]
            self.assertIn("raw.githubusercontent.com", urls[0])
            self.assertIn("api.github.com", urls[1])
            self.assertTrue(all(self.sha in url for url in urls))
            cached = next((self.root / ".cache").rglob(self.name))
            cached.write_bytes(b"changed")
            with self.assertRaisesRegex(ValueError, "checksum"):
                self.client.checked_bytes(self.name)
            self.assertEqual(request.call_count, 2)

    def test_alternate_source_cannot_override_the_pin(self):
        with patch("urllib.request.urlopen", side_effect=[OSError("offline"), io.BytesIO(b"wrong")]):
            with self.assertRaisesRegex(ValueError, "checksum"):
                self.client.load("module_contract")
        self.assertFalse((self.root / ".cache").exists())

    def test_permanent_outage_is_bounded(self):
        with patch("urllib.request.urlopen", side_effect=OSError("offline")) as request:
            with self.assertRaisesRegex(RuntimeError, "Unable to retrieve"):
                self.client.checked_bytes(self.name)
            self.assertEqual(request.call_count, 4)
