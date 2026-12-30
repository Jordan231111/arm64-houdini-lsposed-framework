# ARM64 guest runtime and hooks

[Compatibility](COMPATIBILITY.md) · [Optional adapters](../examples/README.md) · [Device checks](../tests/README.md)

Android loads one ARM64 JNI library in the app's class loader. The default library now includes
native inspection helpers, the shared feature runtime, a guest inline-hook backend and an
optional IL2CPP readiness observer. Application bindings remain outside the shipped source set.

## Build selection

| Mode | Property | Payload |
| --- | --- | --- |
| ARM64 guest | Default / `-Ptemplate.houdini=true` | One ARM64 library, no runtime ShadowHook dependency. |
| Direct ARM | `-Ptemplate.houdini=false` | Original ShadowHook backend, ARM32 and ARM64. |
| Java-only | `-Ptemplate.javaOnly=true` | No native payload; takes precedence. |

The existing configuration, signing, scope, menu and settings workflow is retained. Guest and
Java-only builds keep ShadowHook on the Java compile classpath only. Kotlin remains disabled
because the project is Java/C++; re-enable it if introducing Kotlin source.

## Startup and settings

`ModuleEntry` and `Bootstrap` retain the universal-template handoff. `NativeBridge` makes one
synchronized `System.loadLibrary` attempt, registers JNI methods, publishes settings by revision
and starts the feature runtime. Reading status does not load native code. Correct a failed load
and restart the process before retrying. A successful installation code does not mean a feature
is ready; inspect its individual status.

`-10` is disabled/Java-only, `-12` is library-load failure, `-13` is Java/JNI installation failure,
`-14` is scope rejection, `-20` is observer startup failure, `-21` is a native startup exception,
and `-22` is rejected settings. An enabled guest IL2CPP observer is now supported rather than
unconditionally rejected. An absent engine leaves its observer waiting asynchronously.

## Guest image and memory helpers

The existing `NativeUtils` Java facade and C++ `native_utils` interface work in guest builds.
Program headers describe guest executable segments even when host `/proc/self/maps` describes
them as NX. Actual reads still require readable live mappings. Keep the owning image/objects
alive; neither API provides crash isolation from a racing unmap.

The guest export resolver reads bounded ELF dynamic tables under the guest linker's program
header iterator. It matches the requested image and defined dynamic export without following
dependencies, forcing a library load or relying on private linker data. This matters because a
module's class-loader namespace can see an image in the iterator while `dlopen(..., RTLD_NOLOAD)`
cannot open it. `guest::Session` pins where possible and otherwise requires an explicit borrowed
engine lifetime. It adapts the existing IL2CPP core without introducing hardcoded layouts.

Read, scan and data-write limits remain bounded. `writeMemory` rejects guest ELF code and host
executable mappings. Raw data writes are not an atomic patching operation; a protection-restore
failure can occur after copying. The string-reference scanner recognizes both ADRP+ADD/LDR and
the linker's relaxed ADR form. A scan hit is evidence for investigation, not an automatic hook target.

## Hooks and ownership

Use [guest_hook.h](../app/src/main/cpp/guest_hook.h) for a verified AAPCS64 function entry. The
caller supplies the expected live first instruction and a replacement with the exact ABI.
The engine checks guest code mappings, owns one target at a time and publishes an original
trampoline before replacing the entry with one aligned four-byte branch.

The module owns 512 file-backed 128-byte code islands. If an island is reachable, only that
unused slot is populated and its page permissions restored. This avoids treating Houdini's
host-side PROT_NONE reservations as free space. Otherwise, non-destructive memfd allocation
attempts use `MAP_FIXED_NOREPLACE` or ordinary hints; returned addresses are checked. There is
no `MAP_FIXED` overwrite or blind alias patching. Unreachable/exhausted space fails explicitly.

The relocator handles the documented entry forms and uses a direct branch back, preserving
registers that an absolute scratch-register jump would corrupt. Unsupported forms fail before
the target is modified. It never widens a patch to 16 bytes to make a short-function hook fit.
This is function interception, not arbitrary basic-block instrumentation or shared proxy chaining.

`remove` compares the installed branch and restores the original word. It leaves trampoline
storage intact for existing calls. Invoke `release_quiescent` only after the owner has proved
that no proxy or saved original can execute. Keep both images resident. Do not hot-unload a
module containing active callbacks. If a result reports failure, inspect its `active` field:
permission restoration can fail after the instruction was changed.

Code updates temporarily add write permission while preserving the original execute bit.
On a mapping already marked executable this permits a brief W+X interval; clang's analyzer
reports it. The operation requires a platform that permits this change and restores the old
permissions afterward. A hardened platform can reject it. This backend does not disable those
platform controls or claim a universally W^X-only patch mechanism.

Ordinary option changes should use feature gates and atomic settings rather than reinstalling
hooks. The optional examples show both physical restoration and process-lifetime gated proxies.

## Library and engine readiness

`guest::LibraryWatch` is one-shot discovery with a 200 ms wait interval. It does not intercept
private loader callbacks, pin every namespace or detect arbitrary unloads. The owner validates
the library and execution context, then signals `runtime().refresh()`. The original explicit
`guest::library_presence` snapshot/refresh path remains available.

Enable `TemplateConfig.ENABLE_IL2CPP_RUNTIME` for the optional guest IL2CPP observer. It resolves
public exports, hooks a completed managed invocation as readiness evidence, verifies core
metadata on a guest-created worker and retires the runtime before the shutdown original is
called after managed calls/roots drain. The readiness hook is removed after success. Controller
stop/drain/start supports fresh epochs while the engine retains its image. Actual Unity unload/
resume cycles, an active-call timeout, and real full shutdown with held calls/roots were exercised
in two Unity apps. Fresh-process initialization passed between shutdown cycles. Arbitrary foreign
physical replacement remains outside that evidence. See [engine epochs](ADVANCED_GUEST.md#retained-engine-epochs).

Managed work must use an attached guest worker or the engine's validated owning thread.
Direct host Frida-thread calls were not a reliable substitute on this image. The production
module and the Vector/LSPatch acceptance fixtures do not depend on Frida.

Unreal uses a reviewed consumer layout with the shared `unreal::Runtime`: bounded UObject/FName
inspection, serial/epoch handles, game-thread/GC checks and reflected local ProcessEvent frames.
The [generic starter](../examples/unreal/reflection.cpp) and optional Hello Neighbor adapter are
described in [advanced guest capabilities](ADVANCED_GUEST.md). A library match alone is not readiness.

`guest::ReloadableLibrary` provides generation leases and drain-before-close for owner-controlled
plugins. This does not replace the retained-image IL2CPP lifecycle or establish arbitrary engine
unload safety. Its exact ownership contract and 50-cycle live test are also documented there.

## Debug a startup location

The debug build records one owned guest PC and brackets startup with an Android trace section
named `ARM64 module startup`. Release omits these diagnostics. Retain the exact APK and its
unstripped library. With `PC`, `SYMBOLS` and `LLVM_BIN` set to those matching inputs, run:

```sh
python3 tools/guest_pc.py --apk app/build/outputs/apk/debug/app-debug.apk \
  --symbols "$SYMBOLS" --guest-pc "$PC" --addr2line "$LLVM_BIN/llvm-addr2line"
```

The offline resolver checks GNU build identity, executable file-backed bounds, alignment and
instruction bytes before symbolization. A recorded host PC requires independently supplied,
exact host/guest pairs for one translation lifetime:

```json
{"buildId":"00112233445566778899aabbccddeeff00112233","pairs":[["0x1001","0x2080"]]}
```

Use `--host-pc "$HOST_PC" --map "$MAP"` instead of `--guest-pc`. There is no interpolation.
The optional [live collector](ADVANCED_GUEST.md#bounded-live-jit-observation) can now supply
verified observed memory-access pairs on one pinned bridge. It retains unresolved events and
checks process, ELF and instruction identity. It is not a universal translator map or cache-lifetime
tracker. A startup marker, trace timestamp or shared file offset cannot supply correspondence.

## Provenance

The integration preserves the [universal-template baseline](https://github.com/Jordan231111/lsposed-universal-template/tree/e3a6ac59c291d6ac150e31f05a92cda78cd79928),
its attribution and [license](../LICENSE). The original ARM64 project's hook engine was tested
as a separate baseline; the shipped backend has explicit one-word relocation, ownership and
removal rules. No external tracing engine is bundled. The public Android
[native loader](https://android.googlesource.com/platform/art/+/refs/tags/android-15.0.0_r7/libnativeloader/),
[JNI guidance](https://developer.android.com/ndk/guides/jni-tips),
[ABI guide](https://developer.android.com/ndk/guides/abis) and
[dynamic loader reference](https://developer.android.com/ndk/reference/group/libdl) inform the boundaries.
