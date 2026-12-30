"""Failure and concurrency contracts for the actual engine-independent feature runtime."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(os.environ.get("TEMPLATE_TEST_ROOT", Path(__file__).resolve().parents[1]))


class FeatureRuntimeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.temp.cleanup)
        cls.binary = Path(cls.temp.name) / "features"
        native = ROOT / "app/src/main/cpp"
        subprocess.run(["clang++", "-std=c++20", "-pthread", "-Wall", "-Wextra", "-Werror",
                        "-fsanitize=address,undefined", "-I", native,
                        ROOT / "tests/cpp/feature_runtime_checks.cpp", native / "feature_runtime.cpp",
                        "-o", cls.binary], check=True, capture_output=True)

    def run_case(self, case):
        result = subprocess.run([self.binary, case], capture_output=True, text=True, timeout=15)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)


for case in ("graph", "many_groups", "dependencies", "partial_failure", "cleanup_retry", "retain_prerequisite", "shared_prerequisite", "retirement",
             "exceptions", "coalescing", "startup", "late_readiness"):
    setattr(FeatureRuntimeTests, "test_" + case, lambda self, case=case: self.run_case(case))
