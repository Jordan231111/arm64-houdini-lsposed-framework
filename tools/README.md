# Template tools

Host configuration, download and analysis tools for authorized Android testing.
Device fixtures and the read-only Frida agent stay separate from release source sets.

For the default guest backend, use the maintained [Vector/LSPatch and standalone checks](../tests/README.md#guest-hook-and-engine-acceptance).
The guest runtime itself does not need Frida. Engine-specific starters and their installation
instructions are [optional examples](../examples/README.md), outside the shipped Android sources.

[Documentation map](../docs/README.md) · [Build verification](../docs/VALIDATION.md)

## ARM64 debug locations

[Guest PC diagnostics](../docs/ARM64_HOUDINI_FRAMEWORK.md#debug-a-startup-location) explains
how to use [guest_pc.py](guest_pc.py) with a built module and its matching symbols.
The tool runs offline and requires explicit evidence for host PCs.

## Start with the app APK

`python3 tools/app-record.py --apk artifacts/input/app.apk` prints a JSON record with SHA-256 hashes.
Add any splits or optional dumps, then use `--output` to save the record and `--check` on a later run.
[Examples and field meanings](../docs/APP_RECORD.md)

## LSPatch download (host)

From the repository root:

```sh
LSPATCH_JAR="$(./tools/download-lspatch.sh)"
java -jar "$LSPATCH_JAR" --help
```

The downloader pins LSPatch **v1.2 build 487**, verifies SHA-256 before publishing the download,
and re-verifies cached JARs. It prints only the absolute JAR path to stdout; diagnostics go to
stderr. Downloads use `artifacts/lspatch/` or the shared directory selected by `LSPATCH_CACHE_DIR`.
Use `--debug` for the matching debug JAR,
or pass an output directory after the optional flag. A checksum mismatch stops with an error;
remove the corrupt cached file explicitly before retrying.

For an upgrade, review the official stable release, update the asset pins and hashes in
`download-lspatch.sh` together with `docs/LSPATCH_NONROOT.md`, and run the guide against an owned
test APK. The complete embedded-module, signing and SAI workflow is in
[`docs/LSPATCH_NONROOT.md`](../docs/LSPATCH_NONROOT.md).

## Configure a module

Run `python3 tools/configure-template.py --help` from the repository root. The script edits module
sources, metadata and package references in documentation; it does not rewrite itself, other tools,
tests or generated artifacts. Invalid options and conflicting source destinations are rejected
before any writes. An I/O failure during the write phase can still require restoring your checkout.

Use a distinct package ID for the module. A target equal to that ID is rejected before rewriting files.
`--name` and `--author` must be nonempty single-line text. Names are escaped separately for Java,
Android XML and module metadata; Gradle's internal project name uses the Java package, so display
punctuation does not make an invalid build identifier. On subsequent runs, the current namespace
and native library name are detected from the source. `--old-package` explicitly checks the expected namespace;
`--native-lib` renames the CMake target and Java library constant together. Keep the implementation
file named `template_native.cpp`.

## Static analysis (host)

Requires Python 3.10+. **Only disassembly requires Capstone**:

```sh
python3 -m pip install capstone
export RE_SO="/path/to/lib/arm64-v8a/libtarget.so"
```

All commands below are run as `python3 tools/<script> ...`. Supported inputs are little-endian
ELF64 AArch64 executables/shared libraries. Addresses are **ELF virtual addresses**, before load
bias; `strings -t x` reports file offsets and must be converted with `deep.py va` first.

| Command | Result |
|---|---|
| `deep.py dis 0x<va> [count]` | Bounded ARM64 disassembly with ADRP/address annotations |
| `deep.py vtbl 0x<va> [count]` / `vtbl.py 0x<va> [count]` | Vtable slots from ordinary `.rela.dyn` RELATIVE addends |
| `deep.py u64 0x<va>` | Raw 8-byte file-backed value; does not apply relocations |
| `deep.py off 0x<va>` / `deep.py va 0x<offset>` | VA → file offset / file offset → VA |
| `find_str_xref.py 0x<string-va>` | ADRP+ADD/LDR candidates in executable LOAD segments |
| `fstart.py 0x<instruction-va>` | Prologue candidate within the executable segment and a 4 KiB backward bound |
| `rela.py xref 0x<function-va>` | RELATIVE relocation slots whose addend matches the address |
| `rela.py slot 0x<slot-va> [count]` / `rela.py read 0x<slot-va>` | Multiple/single RELATIVE relocation entries |

The tools share `elf_utils.py`; file-backed bounds are checked for the entire read. Relocation
layout validation is eager. Its index is built only when a command uses it. Counts must
be 1–4096. Relocation commands do not decode RELR, Android packed or symbol-based relocations.
An absent RELATIVE entry is reported explicitly and does not prove that the runtime pointer is zero.
Xrefs/prologues are heuristics: verify candidates against disassembly and the target ABI.

## Dynamic inspection

The optional [entry lifetime registry](../docs/JIT_LIFETIME.md) adds pinned native
cache publication/removal/block-release observations, non-reusable lifetime
tokens, initial scanning and process-exit invalidation. `jit_lifecycle.py --help`
describes range selection and bounded sessions. Frida remains an external tool
dependency. Entry tokens do not identify every instruction or lease executable code.

The optional [live JIT collector](../docs/ADVANCED_GUEST.md#bounded-live-jit-observation) uses
`build_htrace.py` and `live_jit.py` with an external pinned provider. It records bounded observed
memory-access pairs, rejected candidates, exact input identities and detach/restoration evidence.
It is not included in the APK and does not promise a universal translator map. Keep the matching
`capture.json` beside `pairs.json`; saved host addresses have no live lifetime guarantee.

Schema-2 captures include reciprocal translation records and qualified interpreter observations.
`check_jit_capture.py --device DEVICE --capture /path/capture.json --tracer /path/htrace --output
/new/check.json` rechecks identity without attaching. It does not lease a cache entry or establish
that an old address is executing. Interpreter helper addresses remain contextual events and are
not exported as static host-PC mappings.

For coherent stopped-process comparisons, build the separate helper with `build_snapshot.py` and
pass `--snapshot-helper /path/verify_snapshot` instead of `--tracer` to the checker. It refuses an
existing stop/debugger, bounds the pause, and uses an independent resume watchdog. The target is
running again when the command returns; this does not grant a continuing mapping lease.
See [checkpoint contracts and live evidence](../docs/ADVANCED_GUEST.md#quiescent-mapping-checkpoints).

Use the matching Frida client/server/bridge workflow in
[FRIDA_EMULATOR_QUICKSTART.md](../docs/FRIDA_EMULATOR_QUICKSTART.md). IDA/Hex-Rays is the
primary native-analysis workflow; JEB Pro is preferred for heavily obfuscated DEX, with JADX
for a clean first pass. For IL2CPP, use il2cpp-dumper-rs first, InspectorRedux for a cross-check,
and ILSpy on generated DummyDll assemblies. Runtime analysis complements these tools when
metadata is only available after initialization.

## Verified non-root bundles

On Windows, the packager uses Bash from `PATH` or discovers Git Bash beside the
installed Git executable or in the standard Git for Windows installation. If none
is available, it reports the missing dependency before launching the downloader.
Android build/signing tools are resolved separately.

`python3 tools/package-lspatch.py --help` describes the maintained packaging command. It accepts
one module plus original base/splits, checks scope and identity, verifies the embedded module,
alignment and signer, and atomically publishes a SAI-compatible archive. Signing passwords stay
in environment variables. Builds load the shared certificate profile described in
[SIGNING.md](../SIGNING.md). See [LSPATCH_NONROOT.md](../docs/LSPATCH_NONROOT.md).

## Check upstream alignment

Use a local universal-template clone and an exact commit ID:

```sh
python tools/audit_upstream.py --reference /path/lsposed-universal-template \
  --revision 1a399bf53733754780f18f9d5e9eb8baad8bbe61 --output artifacts/alignment.json
```

The read-only audit batches Git object reads, reports identical/adapted/missing
files and records their hashes. Only UTF-8 text line endings are normalized;
binary files are compared exactly. It does not check out the reference or claim
ABI/behavioral equivalence. Submodules and references above its documented bounds
are rejected explicitly. Use the [operation matrix](../docs/COMPATIBILITY.md) for
functional parity and the [alignment guide](../docs/UNIVERSAL_ALIGNMENT.md) for intent.
