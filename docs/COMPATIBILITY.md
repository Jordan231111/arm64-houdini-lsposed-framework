# Compatibility, parity and acceptance

[Guest architecture](ARM64_HOUDINI_FRAMEWORK.md) · [Advanced capabilities](ADVANCED_GUEST.md) · [Optional starters](../examples/README.md) · [Reproduction](../tests/README.md)

The template remains app-neutral. `app/src/main` contains no application-specific bindings,
package allowlists beyond the configurable example scope, gameplay functions or address tables.
Optional adapters live under `examples/`; acceptance implementations live under `tests/device/`.

The universal-template baseline is [e3a6ac5](https://github.com/Jordan231111/lsposed-universal-template/tree/e3a6ac59c291d6ac150e31f05a92cda78cd79928),
also the upstream HEAD checked during this continuation. The earlier rewrite ended at `bd42aab`.
All continuation work is local. **Verified** means the specified operation ran; **Implemented**
means code exists without complete runtime coverage; **Unsupported** is an explicit boundary;
**Untested** means no claim is made for that integration or environment.

## Operation-by-operation parity

| Universal-template operation | Guest status | Implementation and difference |
| --- | --- | --- |
| Configure package, scope, JNI name and library together | Verified | Existing configuration tool and metadata contract retained. Configure a unique module ID before installation. |
| Package/process filters, Application handoff, Activity replacement | Verified | Existing Java entry and bootstrap retained. LSPatch and rooted Vector delivery exercised. |
| Menu, BOOL/FLOAT/integer/choice controls, persistence and revision ordering | Verified | Existing registry/UI APIs retained. Ten embedded UI/lifecycle checks passed with a real modified native function. |
| `NativeBridge` load/install/status/settings | Verified | One guest JNI library, synchronized initialization and settings publication. Status does not load code. |
| Native-disabled / missing-library paths | Verified | Java-only and linkage-failure fallbacks retained; no direct-backend fallback is silently attempted. |
| `NativeUtils.findModule` | Verified | Guest program headers provide load bias and segment bounds. Exact path/basename matching rejects ambiguity. |
| `NativeUtils.resolveSymbol` / C++ `resolve_export` | Verified | Bounded GNU/SysV dynamic-table lookup in the exact guest ELF. This crosses class-loader namespace visibility without private linker structures or loading another image. No dependency export, TLS, IFUNC or symbol-version resolver is promised. |
| `NativeUtils.readMemory`, `patternScan` and C++ bounded scans | Verified | Same facade and limits; reads operate within live readable mappings in this process. A snapshot is not a lifetime lock. No remote-process API is added. |
| `NativeUtils.writeMemory` | Verified for data and code-write rejection | Guest data writes restore permissions. Guest ELF code and host executable mappings are rejected before copying. Raw writes are not a translation-cache patch API. |
| `NativeUtils.findStringXRefs` | Verified on compiler-relaxed guest references and host fixtures | Recognizes ADR and ADRP+ADD/LDR. Candidates remain heuristics, not proof of a function boundary. C++ method name is retained for compatibility. |
| Native feature graph, gates, apply/remove and settings coalescing | Verified | Same `features::Runtime` and dependency model. A retired runtime does not restart. |
| Inline hook and call-original | Verified for the exercised AAPCS64 entries | New `guest::Hook`; one four-byte branch, expected-live-word check and retained original trampoline. Not a ShadowHook SHARED-chain emulation. Existing ShadowHook adapters need an explicit hook-site port. |
| Short neighboring functions | Verified | Eight-byte neighbors and four-byte branch/return entries were exercised. There is no automatic 16-byte fallback. |
| Relocation | Verified for ordinary copied instructions, ADR, ADRP, B, CBZ/TBZ, integer literal loads and RET | B.cond relocation exists but incoming condition flags are not part of the ordinary C function-call contract. Callers must establish the entry ABI. BL/BLR, BTI/PAC/authenticated entries, SIMD/prefetch literal entries and unknown system forms are rejected. This is not a complete ARM64 instruction instrumentation engine. |
| Hot translated code, removal and original restoration | Verified on the measured bridge | Each function was warmed with 20,000 calls; 100 remove/reinstall cycles passed. No blind copying between file-offset aliases and no translator-cache writes. |
| Concurrent callbacks | Verified for stable installation | Four threads made 40,000 proxy calls while an atomic setting changed. Arbitrary installation/removal during racing third-party patchers and code unload is not established. |
| Trampoline allocation | Verified with module-owned islands and earlier memfd probes | 512 128-byte slots in this module's ELF, then non-destructive nearby allocation attempts. Both target and resume branches must fit. No `MAP_FIXED` overwrite of someone else's mapping. Exhaustion/out-of-range fails explicitly. |
| Delayed library discovery | Verified in the owned embedded host | `guest::LibraryWatch` polls guest program headers at 200 ms until a match. It is one-shot discovery, not engine readiness or an unload observer. Explicit owner refresh remains supported. |
| Shared IL2CPP `Runtime` API | Verified on two real apps plus host contracts | Same class/method/field/type/invocation/root/generation core; guest environment distinguishes guest `PF_X` from host NX mappings. |
| IL2CPP readiness observer | Verified | Observes a completed `il2cpp_runtime_invoke`, attaches a guest worker, verifies core metadata, then removes the readiness hook. No metadata readiness is inferred from a mapped library alone. |
| IL2CPP shutdown/retirement | Implemented, limited live coverage | Shutdown hook installed; host retirement tests retained. Arbitrary `dlclose`, engine unload/reload, and a real shutdown racing all callbacks remain untested. Guest observer is process-scoped. |
| Library pinning | Conditional | `RTLD_NOLOAD` pin where namespace visibility permits it; otherwise checked borrowed guest-image access. The adapter must keep the engine resident and retire before teardown. |
| Owner-controlled native reload | Verified within its ownership contract | `ReloadableLibrary` takes a loader reference; typed calls acquire generation leases. Close rejects new calls, drains, restores owned hooks and releases the image. Fifty live reload/unload cycles and 1,275 stale-call rejections passed. Timeout keeps the image pinned. All calls/background work must follow the owner contract; arbitrary foreign `dlclose` and engine reload are not covered. |
| Unreal object/name/world inspection | Verified on one reviewed UE4 profile | Shared `unreal::Runtime`; bounded FName/object-array reads, slot/index/serial validation and world epochs. Profile offsets remain consumer supplied. Real `Start` → `Act1_Main` transition and explicit epoch retirement were exercised. UE5 and actual GC-race stress remain untested. |
| Unreal reflected local invocation | Verified for ObjectProperty/FloatProperty frames on the reviewed build | Checks game thread/GC indicator, receiver ancestry, UFunction, full property contracts, object-argument class ancestry, native scalar widths and virtual ProcessEvent entry. Rejects RPC and nontrivial parameter types. Wrong thread, wrong schema, wrong UObject class, wrong serial and stale handles were live rejected. Other implemented scalar widths need real-engine coverage. |
| Direct ARM backend | Build coverage retained | ShadowHook, the direct loader observer and ARM32/ARM64 remain selectable with `-Ptemplate.houdini=false`. Earlier MuMu initialization returned ShadowHook error 12. This pass does not claim direct-backend runtime success on this translator. |
| Configuration, APK checks, signing, LSPatch packaging, offline ELF tools | Retained | QA builds use an isolated certificate and source copy. The repository's production certificate pin is unchanged. |
| Debug startup PC, symbolization and Android trace marker | Retained and device exercised | Source marker is an owned guest location; matching APK/unstripped ELF and build identity are required. |
| Live host-JIT-PC to guest-PC observations | Partial, live verified on owned instructions | Optional external diagnostic provider and `live_jit.py` capture hardware-watchpoint events from one TID, accept anchored 1:1 memory-access pairs, verify ELF/instruction/process identity and record cleanup. Repeated/cold-process captures passed. Adjacent-access and real Unreal candidates that lacked sufficient evidence were rejected. No global translation map, cache-eviction tracking, interpreter coverage or universal guest breakpoint support; issue #1 remains incomplete. |

## Acceptance by engine family

These are distinct claims, not interchangeable evidence.

| Family/application | Verified result | Missing or untested |
| --- | --- | --- |
| Custom native: disposable ARM64 app | 22 native hook checks, short functions, call-original, scalar/pointer relocation, fail-closed cases, concurrency and restoration. | Other calling conventions, arbitrary mid-block interception, floating aggregate ABIs and code-unload races. |
| Custom native: owned split APK through LSPatch 1.2 build 487 | Ten checks: actual function output follows menu settings; prerequisite removal restores the original; cold restart, Activity replacement, rotation, input and persistence pass. | Other embedded loaders and operating systems. |
| Custom native: owner-loaded ARM64 plugin | Fifty reload/unload cycles, owned hook/call-original, deterministic active-call timeout, reentrant-close rejection and 1,275 stale-call rejections. | Foreign/raw callers, plugin background threads without owner shutdown and arbitrary engine unloads. |
| Custom native: Another Eden 3.18.11 (722) | Installed from Google Play; Vector-delivered diagnostic found actual ARM64 `libapp.so` and JNI export, then passed 22 owned-hook checks, 40,000 concurrent proxy calls and 100 restore cycles inside the app. | No game-object model, app-specific gameplay bindings or Another Eden feature parity is claimed. The owned functions are explicitly distinct from game code. |
| IL2CPP: Archero 8.5.1 (14891), rooted Vector | Optional example binds through metadata, installs guest hooks, changes visual scale 1→2→1 from the menu and restores 2 after a cold restart. Observed outgoing −150→−300 at 2× damage and hero −100→0 with Godmode. | Complete reference feature parity, other chapters/modes, prolonged play, every weapon/target, and a physical ARM device. Defense 2× was enabled and a 50-HP loss observed, but the short periodic sample did not retain that exact incoming-call pair. |
| IL2CPP: Epic Conquest 2 3.2.3 | Vector-delivered release diagnostic binds real exports, invokes Int32 and string methods, preserves exact Int64, captures a managed exception and calibrates two method-pointer slots. | Game-specific feature behavior is not claimed. |
| IL2CPP: Neural Cloud 2.0.4 | Same independent managed checks; calibration found four slots. | Game-specific feature behavior is not claimed. |
| IL2CPP: Slayer Legend 700.1.1 (711) | Vector-delivered diagnostic passed real export binding, Int32/string/Int64 calls, managed exception capture and two-slot calibration. Exact inputs are in the external acceptance identity record. | Game-specific behavior is not claimed. |
| IL2CPP: AllRelic 1.3.3 (165) | Installed from Google Play. The same managed checks passed independently, with two-slot calibration. | Game-specific behavior is not claimed. |
| Unreal: Hello Neighbor 2.3.55 (648) | Optional build-pinned adapter delivered through Vector. Actual menu → settings → game-thread job → reflected ProcessEvent changed time dilation 1→0.5→2→1, independently checked through the native getter. Passed in startup and Act 1 worlds, with OFF/ON and cold-restart persistence. Weak-serial, stale-epoch, wrong-thread and wrong-contract rejection passed. | UE5, alternate layouts, owning containers/complex frames, RPC, render-thread work, actual GC/engine-unload races and broad game-feature parity. A real JIT frame-counter capture yielded uncertain candidates, which were excluded from verified pairs. |
| Mono, Flutter, Godot and other engines | No engine-specific acceptance in this pass. | Generic native primitives do not establish those engines' object models or feature compatibility. |

The current rooted instance reported Vector **2.0 / 3046**; module logging reported framework API
**101** while the API-102-built module loaded. The separate LSPatch test exercises the API 102
embedded route. Do not rewrite these observations as a live Vector 2.2 verification.

## Archero reference feature mapping

Reference source: [e34f972](https://github.com/Jordan231111/Archero/tree/e34f972635d0a94340328efcc7907419074ede43).
Its documented prior gameplay testing used 8.5.0; this pass installed 8.5.1 from Google Play.
The optional example is intentionally smaller and does not add game logic to the shipped module.

| Reference feature group | Optional example | Reusable infrastructure / remaining work |
| --- | --- | --- |
| Godmode, damage | Implemented and live exercised | Metadata binding, typed scalar proxy, call-original, settings and local solo-mode checks. Damage range in this example is 1–10×; Max is not implemented. |
| Defense | Implemented; limited live evidence | 1–10× division; isolated paired-hit coverage remains desirable. |
| Player size | Implemented and live exercised | Float argument hook and a verified owner-thread update; 1–3× in this example. |
| Attack while moving / attack rate | Not ported | Needs the corresponding animation/controller bindings and feature-specific tests. |
| Player/enemy movement, attachment | Not ported | Needs validated Vector3 ABI, collision/room rules and object ownership. |
| Flight, shooting through walls | Not ported | Requires target counters/layers and reversible gameplay rules, beyond the generic hook primitive. |
| Enemy death, healing, death scale | Not ported | Requires target lifecycle and damage semantics. |
| Shield, XP, level cap and skill actions | Not ported | The reference's command queue/action controls extend the universal template; requests, expiry, owner-thread execution and target rules need an optional adapter. |
| Rewarded-ad and detection-suppression integrations | Not ported | Not part of this app-neutral infrastructure acceptance. |

## Environment and remaining boundaries

Measured on MuMu Android 15/API 35, x86_64 primary ABI, ARM64 guest libraries and a 4 KiB kernel.
The process loaded `/system/lib64/libnb.so` and `/system/lib64/libhoudini.so`; the latter exposed
Native Bridge interface 7. A captured Houdini build ID was
`9534e5d5bc1633fd1d9ebfcb40d3a1acec53a177`. This identifies the observed image, not every Houdini release.

Physical ARM, other Android releases/bridges, actual 16 KiB execution, ARM32 execution and
arbitrary engine hot reload remain untested or unsupported as described above. Owner-controlled
plugin reload is separately validated. A direct Frida-host-to-guest
diagnostic transport crashed in real and disposable apps; it is retained only in the external
engineering review's experimental files. It is not the supported runtime or acceptance route.

No complete equivalence to the reference game module or universal translator coverage is claimed.
The engineering report and raw receipts are in the separate local `houdini-review` directory.
