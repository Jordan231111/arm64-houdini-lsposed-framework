"""Reject signed-release metadata drift independent of the signing backend."""
import io
import json
from pathlib import Path
import runpy
import tempfile
import unittest
import zipfile

ROOT = Path(__file__).resolve().parents[1]
verify = runpy.run_path(str(ROOT / ".github/actions/verify-release/verify_release.py"))["verify_metadata"]


class ReleaseIdentityTests(unittest.TestCase):
    def check(self, *, revision="a" * 40, code=7, version="1.1", dirty=False, extra=""):
        with tempfile.TemporaryDirectory() as directory:
            meta = Path(directory)
            contents = {
                "module.prop": f"id=com.example.tools\nversion=v{version}\nversionCode={code}\nminApiVersion=102\ntargetApiVersion=102\n" + extra,
                "scope.list": "com.example.host", "java_init.list": "com.example.tools.ModuleEntry"}
            with zipfile.ZipFile(io.BytesIO(), "w") as apk:
                for name, text in contents.items():
                    (meta / name).write_bytes(text.encode())
                    apk.writestr("META-INF/xposed/" + name, text)
                apk.writestr("META-INF/version-control-info.textproto", f'  revision: "{revision}"\n')
                apk.writestr("assets/module-build.json", json.dumps(
                    dict(moduleCommit="a" * 40, versionName="1.1", worktreeDirty=dirty)))
                verify(apk, meta, dict(name="com.example.tools", versionCode="7", versionName="1.1"), "a" * 40)

    def test_matching_release(self):
        self.check()

    def test_stale_or_ambiguous_release(self):
        for option in (dict(revision="b" * 40), dict(code=6), dict(version="1.0"),
                       dict(dirty=True), dict(extra="versionCode=7\n")):
            with self.subTest(option=option), self.assertRaises(ValueError):
                self.check(**option)
