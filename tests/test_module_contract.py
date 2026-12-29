"""The descriptor and linked ZIP layout have independent failure modes."""
import hashlib
import io
import json
from pathlib import Path
import runpy
import struct
import sys
import tempfile
import unittest
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import module_contract as contract

packager = runpy.run_path(str(ROOT / "tools/package-lspatch.py"))


class ContractTests(unittest.TestCase):
    def test_reject_untrusted_instructions_and_ambiguous_values(self):
        raw = (ROOT / "app/src/native/assets/packaging.json").read_bytes()
        doc = contract.parse(raw)
        for changes in ({"schema": True}, {"requires": ["unknown"]}, {"requires": list(contract.PROFILES)},
                        {"script": "build.sh"}, {"native": {"module": "../module.so", "host": None}},
                        {"target": ["com.example.one"] * 2}, {"architecture": "x86"}):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                contract.parse(json.dumps({**doc, **changes}).encode())
        for bad in (b'{"schema":1,' + raw[1:], raw + b" " * 16384):
            with self.assertRaises(ValueError):
                contract.parse(bad)

    def test_nested_link_does_not_disable_validation(self):
        # Model the same local header referenced by the inner and outer directories.
        memory = io.BytesIO()
        with zipfile.ZipFile(memory, "w") as nested:
            nested.writestr("shared", b"file")
        original = memory.getvalue()
        name = "assets/lspatch/origin.apk"
        config = {"useManager": False, "debuggable": False, "sigBypassLevel": 2,
                  "lspConfig": {"VERSION_CODE": 487, "API_CODE": 102}}
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "base.apk"
            with zipfile.ZipFile(path, "w") as outer:
                outer.writestr(name, original)
                outer.writestr("shared", b"file")
                outer.writestr("assets/lspatch/config.json", json.dumps(config))
                outer.writestr("assets/lspatch/modules/com.test.apk", b"module")
            data = bytearray(path.read_bytes())
            link = data.rindex(b"shared") - 46
            self.assertEqual(data[link:link+4], b"PK\x01\x02")
            struct.pack_into("<I", data, link + 42, 30 + len(name))
            path.write_bytes(data)
            with zipfile.ZipFile(path) as z:
                self.assertEqual(z.read("shared"), b"file")
                with self.assertRaises(zipfile.BadZipFile):
                    z.read(name)
            check = packager["verify_embedded"]
            module = hashlib.sha256(b"module").hexdigest()
            expected = hashlib.sha256(original).hexdigest()
            check(path, module, expected)
            with self.assertRaises(ValueError):
                check(path, module, "0" * 64)
            for position in (0, 14, 30, data.index(b"file")):
                damaged = data.copy()
                damaged[position] ^= 1
                path.write_bytes(damaged)
                with self.assertRaises(ValueError):
                    check(path, module, expected)


class ProjectContracts(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.meta = self.root / "app/src/main/resources/META-INF/xposed"
        self.meta.mkdir(parents=True)
        self.package = "com.example.module"
        self.policy = dict(profile="microg-legacy-v1", host="libgame.so", library="libmodule.so")
        for filename, content in {
            "java_init.list": self.package + ".Entry",
            "module.prop": "id=" + self.package + "\nminApiVersion=102\ntargetApiVersion=102",
            "scope.list": "com.example.game"
        }.items():
            (self.meta / filename).write_text(content)

    def module(self, java=False, *, native=None, profile=None):
        doc = dict(schema=1, module=self.package, target="com.example.game",
                   runtime=contract.RUNTIME, architecture="arm64-v8a",
                   requires=[profile or self.policy["profile"]],
                   native=dict(host=self.policy["host"], module=None if java else self.policy["library"]))
        path = self.root / "app/src" / ("javaOnly" if java else "main") / "assets/packaging.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(doc))
        apk = self.root / ("java.apk" if java else "native.apk")
        with zipfile.ZipFile(apk, "w") as archive:
            archive.write(path, contract.ENTRY)
            for f in self.meta.iterdir():
                archive.write(f, "META-INF/xposed/" + f.name)
            include_library = native if native is not None else not java
            if include_library:
                archive.writestr("lib/arm64-v8a/libmodule.so", b"fixture")
        return apk

    def test_auto_detection_is_only_for_explicitly_supported_local_modes(self):
        regular, java = self.module(), self.module(True)
        for apk, mode in [(regular, False), (java, True)]:
            checksum = contract.verify_project(apk, self.root, java_only=mode, **self.policy)
            self.assertEqual(checksum, contract.verify_project(apk, self.root, java_only=None, **self.policy))
            with self.assertRaises(ValueError):
                contract.verify_project(apk, self.root, java_only=not mode, **self.policy)
        with self.assertRaises(ValueError):
            contract.verify_project(java, self.root, **self.policy)

    def test_invalid_native_payload_and_source_mismatch(self):
        for java in (True, False):
            with self.assertRaises(ValueError):
                contract.verify_project(self.module(java, native=java), self.root, java_only=java, **self.policy)
        apk = self.module()
        (self.meta / "scope.list").write_text("com.other.target")
        with self.assertRaisesRegex(ValueError, "differs from checkout"):
            contract.verify_project(apk, self.root, **self.policy)

    def test_private_profile_cannot_enable_public_producer(self):
        private = dict(self.policy, profile="private-fixture-v1")
        apk = self.module(profile=private["profile"])
        self.assertEqual(len(contract.verify_project(apk, self.root, **private)), 64)
        with self.assertRaisesRegex(ValueError, "Unsupported host integration"):
            contract.read_module(apk, self.package)
