# Running ARM64 JNI under Android Native Bridge

[Documentation map](README.md) · [Compatibility matrix](COMPATIBILITY.md) · [Device checks](../tests/README.md#arm64-guest)

The guest variant lets Android load the module’s ARM64 shared library in the app’s class loader.
The same APK can run on a compatible ARM64 device. A successful JNI call establishes the ABI of
the code that ran. Identifying the translation engine requires separate evidence.

## Choose a build

| Build | Gradle property | Native payload and startup |
| --- | --- | --- |
| ARM64 guest | Default or `-Ptemplate.houdini=true` | One `arm64-v8a` library. Settings, feature groups, readiness and diagnostics. No ShadowHook runtime dependency. |
| Direct ARM | `-Ptemplate.houdini=false` | Upstream ARM32 and ARM64 backend with ShadowHook, NativeUtils, library observer and optional IL2CPP observer. |
| Java only | `-Ptemplate.javaOnly=true` | No packaged native libraries. This switch takes precedence. |

Use the [configuration tool](../tools/README.md#configure-a-module) before building. It updates
the package, JNI class name, scope and library name together. All builds use the template’s
[signing profile](../SIGNING.md), API 102 entry and process filters.

The startup setting is `TemplateConfig.ENABLE_NATIVE_RUNTIME` in both native builds. It replaces
the old ARM64 flag and the template’s backend-specific `ENABLE_NATIVE_SHADOWHOOK` constant.
The direct backend keeps its own debug and recording flags. Java-only and guest builds use
ShadowHook only on the Java compile classpath so all modes can share the bridge source.
The module uses Java and C++. Gradle disables built-in Kotlin to exclude its unused standard
library from embedded APKs. Remove `enableKotlin = false` if you add Kotlin source files.

## Why the selection is explicit

[Android’s native loader](https://android.googlesource.com/platform/art/+/refs/tags/android-15.0.0_r7/libnativeloader/)
selects the namespace associated with the calling class loader. The [native bridge](https://android.googlesource.com/platform/art/+/refs/heads/main/libnativebridge/README.md)
can use a separate guest linker. An emulator may advertise several ABIs and report `aarch64` to
an app. In a controlled MuMu 15 comparison this happened while the direct backend failed with
error 12 during linker initialization. Retrying it on the basis of the VM architecture would
repeat an unsupported operation.

The guest build omits the dependency at link and package time. It leaves the original direct
backend available for compatible devices. No translator binaries, private system interfaces,
runtime downloads or alternative search paths are needed.

## Startup and ownership

1. [ModuleEntry](../app/src/main/java/com/template/lsposed/ModuleEntry.java) checks the process and
   package before the application handoff. [Bootstrap](../app/src/main/java/com/template/lsposed/Bootstrap.java)
   initializes persisted settings and schedules native startup independently of the Activity.
2. [NativeBridge](../app/src/main/java/com/template/lsposed/NativeBridge.java) checks the package
   against the context. One synchronized load attempt uses `System.loadLibrary`. After failure,
   status remains available and the module can continue in Java. Correct the deployment and
   restart the process to retry. Reading status never loads a library.
3. [JNI registration](../app/src/main/cpp/template_native.cpp) binds the configured class using
   `JNI_OnLoad`. The guest build requires AArch64 and 64-bit pointers. The first settings snapshot
   precedes feature startup. Repeated installs skip unchanged revisions. A forced refresh remains
   available for explicit readiness events.
4. [The feature runtime](../app/src/main/cpp/feature_runtime.cpp) starts a worker only for a
   nonempty feature plan. It serializes callbacks and publishes settings by generation. A retired
   runtime rejects restart. Keep process-scoped libraries resident. Activity replacement only
   changes UI ownership. Hot reload stays disabled.

**Status** distinguishes an unavailable library from a started runtime with no adapters.
`-10` means native startup is disabled, `-12` indicates a load failure, `-13` reports a Java or JNI
exception during installation and `-14` rejects mismatched scope. Guest startup rejects an enabled
direct-only IL2CPP observer with `-20`. A native exception during startup returns `-21` and
rejected settings return `-22`. A zero result accepts startup.
Each group reports its own readiness.

## Libraries that arrive later

The old global library list, poll loop and 45-second deadline are gone. Register each independent
capability in [module_features.cpp](../app/src/main/cpp/module_features.cpp). A group can return
`features::Result::wait` and remain inactive until the owning component reports readiness.

[guest::library_presence](../app/src/main/cpp/arm64_guest.h) queries loaded guest images through
[Bionic’s public program header iterator](https://android.googlesource.com/platform/bionic/+/refs/heads/main/libc/include/link.h).
It compares a complete basename or path and distinguishes absent, present and ambiguous. It never
loads an image, retains pointers or searches host mappings. A snapshot cannot establish lifetime,
object readiness or a safe calling convention.

After a successful load in code you own, use `module_features::runtime().refresh()` in C++ or
`NativeBridge.updateSettings()` in Java. Use the latter off the UI thread. The
[late-load test](../tests/device/guest_late.cpp) checks the initial waiting state, then the
[test host](../tests/device/GuestChecks.java) loads its second library and requests a fresh evaluation.
An independently loaded library needs an explicit owner event or another settings change.
There is no automatic guest notification for arbitrary loads or unloads.

## Debug a startup location

The debug variant records a single guest PC at a source-controlled ARM64 instruction and brackets
the module startup callback with an [Android trace section](https://developer.android.com/ndk/reference/group/tracing)
named `ARM64 module startup`. The location is relative to the module image base. The artifact
checker requires a zero-based first load segment. Release builds omit both diagnostics.

1. In the debug module open **Status** and record **Startup guest PC**. Retain the exact installed
   module APK and unstripped library for this build. Android documents the
   [unstripped library directories](https://developer.android.com/ndk/guides/ndk-stack).
2. Set `PC` to that hex value, `SYMBOLS` to the matching unstripped library, and `LLVM_BIN` to the
   NDK toolchain binary directory. Run from the repository root.

```sh
python3 tools/guest_pc.py --apk app/build/outputs/apk/debug/app-debug.apk \
  --symbols "$SYMBOLS" --guest-pc "$PC" --addr2line "$LLVM_BIN/llvm-addr2line"
```

The [resolver](../tools/guest_pc.py) selects the configured library from the APK descriptor. It
compares GNU build IDs and instruction bytes, requires a word-aligned location fully inside one
executable file-backed segment, then asks LLVM for source frames. Missing symbols, stale images,
ambiguous segments and invalid PCs fail. Build identity links the supplied files. It is the
operator’s responsibility to tie the recorded PC to the correct installed build.

### Existing host and guest pairs

For [issue 1](https://github.com/Jordan231111/arm64-houdini-lsposed-framework/issues/1), a host PC
can only be looked up when an independent recording already relates that exact host instruction
to a guest instruction. Use `--host-pc "$HOST_PC" --map "$MAP"` in place of `--guest-pc "$PC"`.
Each input file represents one process and translation lifetime for one module. The JSON below
is synthetic and illustrates the field types.

```json
{
  "buildId": "00112233445566778899aabbccddeeff00112233",
  "pairs": [["0x1001", "0x2080"], ["0x1005", "0x2080"]]
}
```

The first value is the recorded host PC and the second is the guest ELF virtual address.
There is no interpolation. Conflicting results for one host PC are rejected. A reused address
from another lifetime of the same build cannot be distinguished automatically. Never combine
captures. The marker and trace section provide source and timing evidence only. They cannot
locate a JIT cache, generate these pairs, set breakpoints, or attribute a memory access.

## Provenance

This adaptation starts at [the universal template](https://github.com/Jordan231111/lsposed-universal-template/tree/e3a6ac59c291d6ac150e31f05a92cda78cd79928)
with Nyxane’s [license](../LICENSE). The [original project](https://github.com/Jordan231111/arm64-houdini-lsposed-framework/tree/3acf3b39283193ca94fa0186534703475d0f6aa4)
provided the ARM64 requirement and baseline. The guest integration and diagnostics are new.
No code from the tracing project linked in issue 1 was imported. Both upstream repositories carry
CC BY-NC-ND 4.0 notices. Confirm redistribution rights before publishing a modified build.
