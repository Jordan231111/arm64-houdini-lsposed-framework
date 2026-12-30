"""Exercise fixture tool selection against a project with its own SDK and cache pins."""
import os
import importlib.util
from pathlib import Path
import platform
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

ROOT = Path(os.environ.get("TEMPLATE_TEST_ROOT", Path(__file__).resolve().parents[1])).resolve()
sys.path.insert(0, str(ROOT / "tests/device"))
from android_toolchain import Toolchain


class DeviceToolchainTests(unittest.TestCase):
    def test_failed_process_description_releases_the_session(self):
        path = ROOT / "tests/device/audit_il2cpp.py"
        spec = importlib.util.spec_from_file_location("fixture_probe", path)
        probe = importlib.util.module_from_spec(spec)
        frida = Mock()
        with patch.dict(sys.modules, {"frida": frida}):
            spec.loader.exec_module(probe)
        session = frida.get_device.return_value.attach.return_value
        script = session.create_script.return_value
        script.exports_sync.describe.side_effect = RuntimeError("description failed")
        args = [str(path), "--device", "fixture", "--package", "org.example.fixture",
                "--bridge", str(path), "--output", "unused"]
        with patch.object(sys, "argv", args), patch.object(probe, "Toolchain"), \
                patch.object(probe.subprocess, "run", return_value=Mock(stdout=b"123\n")) as adb:
            with self.assertRaisesRegex(RuntimeError, "description failed"):
                probe.main()
        script.unload.assert_called_once()
        session.detach.assert_called_once()
        self.assertEqual(adb.call_count, 1)

    def test_project_pins_and_nondefault_cache(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            sdk, cache = root / "sdk", root / "gradle-cache"
            (root / "app").mkdir()
            (root / "app/build.gradle.kts").write_text('compileSdk = 35\nminSdk = 29\nndkVersion = "example"\n')
            (root / "gradle").mkdir()
            (root / "gradle/libs.versions.toml").write_text(
                '[versions]\nprobe = "4.5.6"\n[libraries]\nshadowhook = {group="sample", name="helpers", version.ref="probe"}\n')
            jar = sdk / "platforms/android-35.0/android.jar"
            host = platform.system().lower() + "-x86_64"
            name = "aarch64-linux-android29-clang++" + (".cmd" if platform.system() == "Windows" else "")
            compiler = sdk / "ndk/example/toolchains/llvm/prebuilt" / host / "bin" / name
            aar = cache / "caches/modules-2/files-2.1/sample/helpers/4.5.6/fixture/helpers-4.5.6.aar"
            for file in (jar, compiler, aar):
                file.parent.mkdir(parents=True)
                file.touch()
            for release in ("9.0.0", "36.1.0", "37.0.0-rc1"):
                (sdk / "build-tools" / release).mkdir(parents=True)
            (root / "local.properties").write_text("sdk.dir=" + sdk.as_posix() + "\n")
            with patch.dict(os.environ, {"GRADLE_USER_HOME": str(cache)}, clear=True):
                toolchain = Toolchain(root)
                self.assertEqual(toolchain.platform_jar(), jar)
                self.assertEqual(toolchain.compiler("arm64-v8a"), compiler)
                self.assertEqual(toolchain.build_tools().name, "36.1.0")
                self.assertEqual(toolchain.shadowhook_aar(), aar)
