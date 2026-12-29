"""Guest PC correlation uses explicit evidence and rejects ambiguous or stale input."""
import json
import os
from pathlib import Path
import struct
import sys
import tempfile
import unittest
import zipfile

ROOT = Path(os.environ.get("TEMPLATE_TEST_ROOT", Path(__file__).resolve().parents[1])).resolve()
sys.path.insert(0, str(ROOT / "tools"))
from elf_utils import ElfError, ElfImage
from guest_pc import address, build_id, guest_image, recorded_pc, verify_instruction


def image(identity=b"test", instruction=0xD503201F):
    data = bytearray(512)
    data[:7] = b"\x7fELF\x02\x01\x01"
    struct.pack_into("<HHIQQQIHHHHHH", data, 16, 3, 183, 1, 0, 64, 320, 0, 64, 56, 1, 64, 3, 1)
    struct.pack_into("<IIQQQQQQ", data, 64, 1, 5, 0, 0, 0, 132, 136, 0x1000)
    struct.pack_into("<I", data, 128, instruction)
    struct.pack_into("<III4s4s", data, 160, 4, 4, 3, b"GNU\0", identity)
    names = b"\0.shstrtab\0.note.gnu.build-id\0"
    data[192:192 + len(names)] = names
    struct.pack_into("<IIQQQQIIQQ", data, 384, 1, 3, 0, 0, 192, len(names), 0, 0, 1, 0)
    struct.pack_into("<IIQQQQIIQQ", data, 448, 11, 7, 0, 0, 160, 20, 0, 0, 4, 0)
    return bytes(data)


class GuestPcTests(unittest.TestCase):
    def test_build_and_instruction_must_match(self):
        original = ElfImage(image())
        self.assertEqual(build_id(original), b"test".hex())
        self.assertEqual(verify_instruction(original, original, 0x80), 0xD503201F)
        for copy in (image(b"next"), image(instruction=0)):
            with self.assertRaises(ElfError):
                verify_instruction(original, ElfImage(copy), 0x80)
        for pc in (-4, 0x81, 0x84, 0x1080):
            with self.assertRaises(ElfError):
                verify_instruction(original, original, pc)
        ambiguous = ElfImage(image())
        ambiguous.segments.append(ambiguous.segments[0])
        with self.assertRaises(ElfError):
            verify_instruction(original, ambiguous, 0x80)
        for offset in (160, 164, 168, 172):
            invalid = bytearray(image())
            invalid[offset] = 99
            with self.assertRaises(ElfError):
                build_id(ElfImage(bytes(invalid)))

    def test_module_descriptor_selects_the_image(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "test.apk"
            for mode in ("native", "javaOnly"):
                raw = (ROOT / f"app/src/{mode}/assets/packaging.json").read_bytes()
                name = json.loads(raw)["native"]["module"]
                with zipfile.ZipFile(path, "w") as archive:
                    archive.writestr("assets/packaging.json", raw)
                    archive.writestr("lib/arm64-v8a/" + str(name), image())
                if name:
                    self.assertEqual(build_id(guest_image(path)), b"test".hex())
                else:
                    with self.assertRaises(ValueError):
                        guest_image(path)

    def test_pairs_are_exact_and_build_scoped(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "pairs.json"
            doc = {"buildId": "abcd", "pairs": [["0x101", "0x80"], ["0x102", "0x80"]]}
            path.write_text(json.dumps(doc))
            self.assertEqual(recorded_pc(path, "abcd", 257), 0x80)
            with self.assertRaises(ValueError):
                recorded_pc(path, "ffff", 257)
            with self.assertRaises(ValueError):
                recorded_pc(path, "abcd", 259)
            for invalid in ([["0x101", "0x84"]], [["0x101", 8]], [[]], [None]):
                path.write_text(json.dumps(dict(doc, pairs=doc["pairs"] + invalid)))
                with self.assertRaises(ValueError):
                    recorded_pc(path, "abcd", 257)
            path.write_text('{"buildId":"abcd","buildId":"abcd","pairs":[["0x101","0x80"]]}')
            with self.assertRaises(ValueError):
                recorded_pc(path, "abcd", 257)

    def test_hex_address(self):
        self.assertEqual(address("0xFF"), 255)
        for invalid in ("-1", "1", "0x", "0x10000000000000000", True, None):
            with self.assertRaises(ValueError):
                address(invalid)
