"""Resolve a recorded ARM64 guest PC against the exact module APK and its debug symbols."""
import argparse
import json
from pathlib import Path
import re
import subprocess
import zipfile

from elf_utils import ElfError, ElfImage, cli
from module_contract import descriptor, unique


def build_id(image):
    note = image.sections.get(".note.gnu.build-id")
    if not note or note[1] != 7 or note[5] < 16:
        raise ElfError("Missing GNU build ID note")
    offset, size = note[4:6]
    namesz, descsz, kind = image.unpack("<III", offset)
    if ((namesz, kind) != (4, 3) or not 1 <= descsz <= 64 or size != 16 + ((descsz + 3) & ~3)
            or image.span(offset + 12, 4) != b"GNU\0"):
        raise ElfError("Invalid GNU build ID note")
    return image.span(offset + 16, descsz).hex()


def guest_image(apk):
    with zipfile.ZipFile(apk) as archive:
        metadata, _ = descriptor(archive)
        name = metadata["native"]["module"]
        if not name:
            raise ValueError("Java-only module has no guest code")
        entry = "lib/arm64-v8a/" + name
        if entry not in archive.namelist() or archive.getinfo(entry).file_size > 128 * 1024 * 1024:
            raise ValueError("Expected a bounded ARM64 module library")
        image = ElfImage(archive.read(entry))
        if image.segments[0].va != 0:
            raise ElfError("Guest PC markers require a zero-based module ELF")
        return image


def address(value):
    if not isinstance(value, str) or not re.fullmatch(r"0x[0-9a-fA-F]{1,16}", value):
        raise ValueError("Expected a 64-bit hexadecimal PC starting with 0x")
    return int(value, 16)


def recorded_pc(path, expected_id, host_pc):
    """One saved process and translation lifetime per file. Never interpolate adjacent PCs."""
    if path.stat().st_size > 8 * 1024 * 1024:
        raise ValueError("Recorded map exceeds 8 MiB")
    doc = json.loads(path.read_bytes(), object_pairs_hook=unique)
    if (not isinstance(doc, dict) or set(doc) != {"buildId", "pairs"}
            or doc["buildId"] != expected_id or not isinstance(doc["pairs"], list)):
        raise ValueError("Missing or mismatched recorded map identity")
    candidates = set()
    for pair in doc["pairs"]:
        if not isinstance(pair, list) or len(pair) != 2:
            raise ValueError("Expected [host PC, guest ELF PC] pairs")
        host, guest = map(address, pair)
        if host == host_pc:
            candidates.add(guest)
    if len(candidates) != 1:
        raise ValueError("No unique recorded guest PC for this host PC")
    return candidates.pop()


def verify_instruction(apk_image, symbols, pc):
    if build_id(apk_image) != build_id(symbols):
        raise ElfError("Symbols and APK have different build IDs")

    def instruction(image):
        matches = [s for s in image.segments if s.va < pc + 4 and pc < s.va + s.memsz]
        if pc % 4 or len(matches) != 1 or not matches[0].contains(pc, 4) or not matches[0].flags & 1:
            raise ElfError("Expected one aligned file-backed ARM64 instruction in executable code")
        return image.read_int(pc, 4)

    code = instruction(apk_image)
    if code != instruction(symbols):
        raise ElfError("Instruction bytes differ between APK and symbols")
    return code


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apk", type=Path, required=True)
    parser.add_argument("--symbols", type=Path, required=True, help="Matching unstripped module .so")
    parser.add_argument("--addr2line", default="llvm-addr2line", help="Path to the NDK llvm-addr2line")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--guest-pc", type=address, help="ELF virtual address, as shown in debug Status")
    group.add_argument("--host-pc", type=address, help="Exact host PC from the same recorded map")
    parser.add_argument("--map", type=Path, help="Previously recorded host and guest pairs for one lifetime")
    args = parser.parse_args()
    if (args.host_pc is None) != (args.map is None):
        parser.error("--host-pc and --map must be used together")
    try:
        image = guest_image(args.apk)
    except zipfile.BadZipFile as error:
        raise ValueError("Invalid APK") from error
    identity = build_id(image)
    pc = recorded_pc(args.map, identity, args.host_pc) if args.map else args.guest_pc
    instruction = verify_instruction(image, ElfImage(args.symbols), pc)
    try:
        result = subprocess.run([args.addr2line, "-C", "-i", "-f", "-e", args.symbols, hex(pc)],
                                text=True, capture_output=True, check=True, timeout=15)
    except subprocess.SubprocessError as error:
        raise ValueError("Could not symbolize the guest PC") from error
    lines = result.stdout.splitlines()
    if len(lines) < 2 or not any(re.search(r":[1-9]\d*(?:\s|$)", line) for line in lines[1::2]):
        raise ValueError("No source line for this PC. Check the unstripped symbols")
    print(json.dumps({"buildId": identity, "guestPc": hex(pc), "instruction": f"0x{instruction:08x}",
                      "origin": "recorded pair" if args.map else "guest PC", "frames": lines}, indent=2))


if __name__ == "__main__":
    cli(main)
