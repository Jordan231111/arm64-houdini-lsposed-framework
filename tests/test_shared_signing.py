"""The selected profile is atomic, and partial environment input cannot change identities."""
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(os.environ.get("TEMPLATE_TEST_ROOT", Path(__file__).resolve().parents[1])).resolve()
SPEC = importlib.util.spec_from_file_location("shared_identity", ROOT / "tools/shared_signing.py")
SIGNING = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(SIGNING)


class SharedSigningTests(unittest.TestCase):
    def setUp(self):
        self.pin = SIGNING.PIN_FILE.read_text().strip()

    def test_default_profile_and_explicit_selection(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(Path, "home", return_value=Path(folder)):
            directory = Path(folder) / ".android/signing"
            directory.mkdir(parents=True)
            key, password = directory / "fixture.p12", directory / "password"
            key.touch()
            password.write_text("example\n")
            record = {"schema": 1, "storeType": "PKCS12", "keystore": str(key),
                      "passwordFile": str(password), "certificateSha256": self.pin}
            other = directory / "jordan-modules.json"
            other.write_text(json.dumps({**record, "alias": "other"}))
            self.assertEqual(SIGNING.signing_environment({})["TEMPLATE_KEY_ALIAS"], "other")
            alternate = directory / "module.json"
            alternate.write_text(json.dumps({**record, "alias": "alternate", "certificateSha256": "0" * 64}))
            self.assertEqual(SIGNING.signing_environment({})["TEMPLATE_KEY_ALIAS"], "other")
            with self.assertRaisesRegex(ValueError, "signing-certificate"):
                SIGNING.signing_environment({"ANDROID_SIGNING_PROFILE": str(alternate)})
            self.assertEqual(SIGNING.signing_environment({"ANDROID_SIGNING_PROFILE": str(other)})["TEMPLATE_KEY_ALIAS"], "other")

    def test_ci_rejects_missing_and_partial_signing_inputs(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            env = {k: v for k, v in os.environ.items() if not k.startswith("TEMPLATE_")}
            env.update(GITHUB_ENV=str(root / "environment"), RUNNER_TEMP=str(root))
            command = [sys.executable, str(ROOT / "tools/setup_shared_signing.py")]
            for overrides in ({}, {"TEMPLATE_KEY_ALIAS": "incomplete"}):
                result = subprocess.run(command, env={**env, **overrides}, capture_output=True, text=True)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("are required", result.stderr)
                self.assertFalse(any(root.iterdir()))

    def test_profile_and_partial_environment(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            key, password, profile = [root / name for name in ("identity.p12", "password", "profile.json")]
            key.write_bytes(b"key-material-is-validated-by-the-signing-tools")
            password.write_text(" fixture-value \n")
            profile.write_text(json.dumps({"schema": 1, "storeType": "PKCS12", "keystore": str(key),
                "passwordFile": str(password), "alias": "selected", "certificateSha256": self.pin}))
            environment = {"ANDROID_SIGNING_PROFILE": str(profile)}
            loaded = SIGNING.signing_environment(environment)
            self.assertEqual(loaded["TEMPLATE_KS_PATH"], str(key))
            self.assertEqual(loaded["TEMPLATE_KS_PASS"], " fixture-value ")
            self.assertEqual(loaded["TEMPLATE_KEY_ALIAS"], "selected")
            self.assertNotIn("TEMPLATE_KS_PASS", environment)
            for name in SIGNING.NAMES:
                with self.subTest(name=name), self.assertRaises(ValueError):
                    SIGNING.signing_environment({**environment, name: "partial"})
            profile.write_text(json.dumps({"schema": 2, "storeType": "PKCS12"}))
            with self.assertRaisesRegex(ValueError, "Unsupported"):
                SIGNING.signing_environment(environment)

    def test_absent_profile_and_invalid_pin_fail(self):
        with self.assertRaises(ValueError):
            SIGNING.signing_environment({"ANDROID_SIGNING_PROFILE": "/absent/shared-signing.json"})
        with tempfile.TemporaryDirectory() as directory:
            key = Path(directory) / "key.p12"
            key.touch()
            environment = dict(zip(SIGNING.NAMES, (str(key), "p", "alias", "p", "invalid")))
            with self.assertRaisesRegex(ValueError, "digest"):
                SIGNING.signing_environment(environment)
