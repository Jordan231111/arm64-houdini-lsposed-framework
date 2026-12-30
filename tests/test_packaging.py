"""Reject invalid split sets and ambiguous signing configuration before producing artifacts."""
import importlib.util
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
import zipfile
from unittest.mock import patch

ROOT = Path(os.environ.get("TEMPLATE_TEST_ROOT", Path(__file__).resolve().parents[1]))
SPEC = importlib.util.spec_from_file_location("packaging_tool", ROOT / "tools/package-lspatch.py")
PACKAGING = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(PACKAGING)


class PackagingTests(unittest.TestCase):
    def test_bash_explicit_path_takes_priority(self):
        with patch.object(PACKAGING.shutil, "which", return_value="configured-bash") as which:
            self.assertEqual(PACKAGING.windows_bash({"PATH":"explicit"}), "configured-bash")
            which.assert_called_once_with("bash", path="explicit")

    def test_bash_is_discovered_beside_git(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder);binary=root/'bin/bash.exe';binary.parent.mkdir();binary.write_bytes(b'fixture')
            def which(name,**_):return str(root/'cmd/git.exe') if name=='git' else None
            with patch.object(PACKAGING.shutil,"which",side_effect=which):
                self.assertEqual(Path(PACKAGING.windows_bash({"PATH":"git-only"})),binary)

    def test_missing_bash_has_an_actionable_error(self):
        with patch.object(PACKAGING.shutil,"which",return_value=None):
            with self.assertRaisesRegex(RuntimeError,"Git Bash is unavailable"):
                PACKAGING.windows_bash({})

    def test_service_process_requires_explicit_build_and_private_process(self):
        base = ("org.example.game", "100", "")
        arm = (*base[:2], "config.arm64_v8a")
        option = [*base[:2], "org.example.Helper", ":helper"]
        self.assertIsNone(PACKAGING.service_policy(None, [base]))
        self.assertEqual(PACKAGING.service_policy(option, [arm, base]), {
            "package": base[0], "versionCode": "100", "service": option[2],
            "process": ":helper", "isolatedProcess": False, "exported": False})
        for identities in ([base], [base, arm, (*base[:2], "config.x86")]):
            with self.subTest(identities=identities), self.assertRaises(ValueError):
                PACKAGING.service_policy(option, identities)
        for index, value in ((0, "org.other.game"), (1, "101"), (2, ".*"), (3, "shared"), (3, ":")):
            changed = option.copy()
            changed[index] = value
            with self.subTest(changed=changed), self.assertRaises(ValueError):
                PACKAGING.service_policy(changed, [base, arm])

    def test_service_process_and_companion_are_mutually_exclusive(self):
        result = subprocess.run([sys.executable, ROOT / "tools/package-lspatch.py", "--module", "app.apk",
            "--output", "out.apks", "--google-companion", "companion.apk", "--service-process-compat",
            "org.example.game", "100", "org.example.Helper", ":helper", "base.apk"],
            text=True, capture_output=True)
        self.assertEqual(result.returncode, 2)
        self.assertIn("not allowed with argument", result.stderr)

    def test_output_paths_must_name_distinct_files(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            original = root / "original.apk"
            original.write_bytes(b"fixture")
            alias = root / "another-name"
            alias.hardlink_to(original)
            output = root / "result.apks"
            for path in (root, original, alias, output, output / "receipt"):
                with self.subTest(path=path), self.assertRaises(ValueError):
                    PACKAGING.check_destination(path, (original, output))
            PACKAGING.check_destination(root / "receipt.json", (original, output))

    def test_receipt_staging_preserves_previous_output_on_error(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            bundle, output, receipt = [root / name for name in ("candidate", "output", "receipt")]
            bundle.write_bytes(b"new")
            output.write_bytes(b"old")
            receipt.write_text("old receipt")
            with self.assertRaises(OSError):
                PACKAGING.publish_bundle(bundle, output, receipt / "child", {})
            self.assertEqual(output.read_bytes(), b"old")
            previous = root / "previous"
            previous.hardlink_to(receipt)
            PACKAGING.publish_bundle(bundle, output, receipt, {"run": 2})
            self.assertEqual(output.read_bytes(), b"new")
            self.assertEqual(json.loads(receipt.read_text()), {"run": 2})
            self.assertEqual(previous.read_text(), "old receipt")

    def test_mixed_or_duplicate_split_sets(self):
        base = ("com.example.target", "1", "")
        for invalid in ([], [base, base], [("com.example.target", "1", "config.a")],
                        [base, ("com.other.target", "1", "config.a")],
                        [base, ("com.example.target", "2", "config.a")],
                        [base, ("com.example.target", "1", "../escape")]):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                PACKAGING.validate_identities(invalid)
        PACKAGING.validate_identities([base, ("com.example.target", "1", "config.arm64_v8a")])

    def test_source_stamp_is_not_an_apk_signer(self):
        from unittest.mock import patch
        expected = "a" * 64
        with patch.object(PACKAGING, "run", return_value=(
                "Number of signers: 1\nV2 Signer: certificate SHA-256 digest: " + expected + "\n"
                "Source Stamp Signer certificate SHA-256 digest: " + "b" * 64 + "\n")):
            self.assertEqual(PACKAGING.signer("source.apk"), expected)
        with patch.object(PACKAGING, "run", return_value=(
                "Number of signers: 2\nSigner #1 certificate SHA-256 digest: " + expected + "\n")):
            with self.assertRaises(ValueError):
                PACKAGING.signer("source.apk")

    def test_embedded_original_module_and_loader_must_match(self):
        config = {"useManager": False, "debuggable": False, "sigBypassLevel": 2,
                  "lspConfig": {"VERSION_CODE": 487, "API_CODE": 102}}
        module_hash = hashlib.sha256(b"module").hexdigest()
        original_hash = hashlib.sha256(b"publisher").hexdigest()
        with tempfile.TemporaryDirectory() as folder:
            base = Path(folder) / "base.apk"
            for original, module, settings, valid in [
                    (b"publisher", b"module", config, True), (b"changed", b"module", config, False),
                    (b"publisher", b"changed", config, False),
                    (b"publisher", b"module", {**config, "useManager": True}, False),
                    (b"publisher", b"module", {**config, "debuggable": True}, False),
                    (b"publisher", b"module", {**config, "lspConfig": {"VERSION_CODE": 487, "API_CODE": 101}}, False),
                    (b"publisher", b"module", {**config, "lspConfig": None}, False)]:
                with zipfile.ZipFile(base, "w") as archive:
                    archive.writestr("assets/lspatch/config.json", json.dumps(settings))
                    archive.writestr("assets/lspatch/origin.apk", original)
                    archive.writestr("assets/lspatch/modules/example.apk", module)
                with self.subTest(original=original, module=module, config=settings):
                    if valid:
                        PACKAGING.verify_embedded(base, module_hash, original_hash)
                    else:
                        with self.assertRaises(ValueError):
                            PACKAGING.verify_embedded(base, module_hash, original_hash)

    def test_signing_errors_preserve_existing_output(self):
        env = {key: value for key, value in os.environ.items() if not key.startswith("TEMPLATE_")}
        env["ANDROID_SIGNING_PROFILE"] = "/nonexistent-signing-test-profile.json"
        with tempfile.TemporaryDirectory() as folder:
            output = Path(folder) / "existing.apks"
            output.write_bytes(b"previous verified bundle")
            for variables, flags, expected in (
                    ({}, [], "requires all five"),
                    ({"TEMPLATE_KS_PATH": "/missing"}, [], "requires all five"),
                    ({"TEMPLATE_KEY_ALIAS": "alias"}, [], "requires all five")):
                with self.subTest(variables=variables):
                    result = subprocess.run([sys.executable, str(ROOT / "tools/package-lspatch.py"),
                        "--module", "/missing-module.apk", "--output", str(output), *flags, "/missing-base.apk"],
                        env={**env, **variables}, capture_output=True, text=True)
                    self.assertNotEqual(result.returncode, 0)
                    self.assertIn(expected, result.stderr)
                    self.assertEqual(output.read_bytes(), b"previous verified bundle")
