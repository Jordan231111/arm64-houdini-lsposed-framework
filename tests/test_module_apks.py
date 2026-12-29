"""CI must detect missing module libraries even when other native code is present."""
import os
from pathlib import Path
import sys
import unittest

ROOT = Path(os.environ.get("TEMPLATE_TEST_ROOT", Path(__file__).resolve().parents[1])).resolve()
sys.path.insert(0, str(ROOT / "tests/device"))
from check_module_apks import check_payload


class ModuleApkTests(unittest.TestCase):
    def test_java_only(self):
        check_payload(["classes.dex"], set(), "sample")
        with self.assertRaises(ValueError):
            check_payload(["lib/arm64-v8a/libsample.so"], set(), "sample")

    def test_both_abi_and_module_are_required(self):
        abis = {"arm64-v8a", "armeabi-v7a"}
        libs = [f"lib/{abi}/libsample.so" for abi in abis]
        check_payload(libs, abis, "sample")
        for entries in (libs[:1], [libs[0], libs[1].replace("sample", "other")],
                        libs + ["lib/x86/libsample.so"]):
            with self.assertRaises(ValueError):
                check_payload(entries, abis, "sample")
