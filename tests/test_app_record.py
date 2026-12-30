"""File identity checks for a local app record, independent of Android tooling."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(os.environ.get("TEMPLATE_TEST_ROOT", Path(__file__).resolve().parents[1])).resolve()


class AppRecordTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.folder = Path(directory.name)
        for name in ("private.apk", "a.apk", "b.apk", "snapshot.zip"):
            (self.folder / name).write_text(name)

    def invoke(self, *flags):
        return subprocess.run([sys.executable, ROOT / "tools/app-record.py", "--apk", "private.apk", *flags],
                              cwd=self.folder, capture_output=True, text=True, timeout=10)

    def test_apk_alone_and_output_protection(self):
        result = self.invoke()
        self.assertEqual(result.returncode, 0, result.stderr)
        record = json.loads(result.stdout)
        self.assertEqual(record["apk_sha256"], hashlib.sha256(b"private.apk").hexdigest())
        self.assertNotIn("private.apk", result.stdout)
        self.assertEqual(record["dumps_sha256"], [])
        self.assertNotEqual(self.invoke("--output", "private.apk").returncode, 0)
        self.assertEqual((self.folder / "private.apk").read_text(), "private.apk")
        self.assertNotEqual(self.invoke("--split", "./private.apk").returncode, 0)

    def test_split_order_and_dump_changes(self):
        flags = ["--split", "a.apk", "--split", "b.apk", "--dump", "snapshot.zip"]
        self.assertEqual(self.invoke(*flags, "--output", "saved.json").returncode, 0)
        check = ["--check", "saved.json"]
        self.assertEqual(self.invoke(*flags[2:], *flags[:2], *check).returncode, 0)
        self.assertIn("splits_sha256", self.invoke(*flags[2:], *check).stderr)
        (self.folder / "snapshot.zip").write_bytes(b"changed")
        result = self.invoke(*flags, *check)
        self.assertEqual(result.returncode, 1)
        self.assertIn("dumps_sha256", result.stderr)
