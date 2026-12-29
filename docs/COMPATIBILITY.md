# Compatibility and migration

[Guest design](ARM64_HOUDINI_FRAMEWORK.md) · [Reproduce the checks](../tests/README.md) · [Upstream integration](FEATURE_ADAPTERS.md)

This matrix covers the local rewrite of [3acf3b3](https://github.com/Jordan231111/arm64-houdini-lsposed-framework/tree/3acf3b39283193ca94fa0186534703475d0f6aa4)
based on [e3a6ac5](https://github.com/Jordan231111/lsposed-universal-template/tree/e3a6ac59c291d6ac150e31f05a92cda78cd79928).
The test environment was MuMu Android 15, API 35, with an x86_64 primary ABI, advertised ARM64
support, a 4 KiB page size and `libnb.so` as the configured native bridge. The ARM64 test process
reported `aarch64` to Java. These observations establish translation compatibility on this image.
They do not establish the vendor, version, execution tier or cache layout of the translator.

**Verified** means a test exercised the described result. **Implemented** means a path is
present with limited evidence. **Untested** marks an environment or integration still requiring
evidence. **Unsupported** marks a technical or design boundary. **Policy-restricted** marks an
excluded capability in this rewrite. These labels apply to individual operations.

## What ran

| Capability | Status | Scope and evidence |
| --- | --- | --- |
| ARM64 guest load | Verified | The owned fixture loaded the sole ARM64 module library, called registered JNI methods and read status in debug and minified release. |
| Java-only startup | Verified | Debug and release contained zero native libraries. The standalone test returned Java-only status with code `-10`. |
| Missing module library | Verified | The test omitted the payload. Startup returned `-12`, status identified the linkage failure, and subsequent calls remained safe. |
| Direct-only observer selected in a guest build | Verified | A release build explicitly requested the IL2CPP observer. The guest entry returned `-20` before loading native code. |
| Scope mismatch | Verified | A missing context or inconsistent package returns `-14` before native loading in a native build. Host tests cover process scope and repeated package callbacks. |
| Simultaneous startup | Verified | Eight concurrent callers each made 25 install and status requests. Host tests also recreate and retire native runtimes, exercise gates and force cleanup failures. |
| Feature settings and storage | Verified | Synthetic host tests cover invalid files, concurrent saves, late controls, generation ordering and retention of dependencies. Device tests cover settings after cold restart. |
| Late guest library | Verified | The test saw an initial waiting state and later observed an explicitly loaded second ARM64 library after a refresh. A partial basename did not match. |
| Duplicate guest library names | Implemented | More than one exact match reports ambiguous. A real process with two same-name images was not available for validation. |
| API 102 embedded delivery | Verified | LSPatch 1.2 build 487 loaded a renamed release module in an owned split APK. Ten UI and lifecycle checks passed, including JNI settings and Activity replacement. |
| Isolated window input | Verified | Separate instrumentation verified input routing, presets, dragging, hiding and replacement of the Activity. |
| Named and installed apps | Verified for launch and packaged ABI only | The modules were tested in owned hosts. Five unmodified apps reached resumed Activities. The engine detector read ARM64 Unity and IL2CPP markers from each package. No gameplay, account flow or module integration in those apps was tested. |
| Direct ARM backend | Verified for builds only | The retained universal backend builds ARM32 and ARM64. In the unmodified reference, ShadowHook reported error 12 during linker initialization on this MuMu image. Use the guest build here. |
| Guest status and source marker | Verified | The debug ARM64 PC resolved to the startup marker in the matching unstripped module. No PC was reported in release. |
| Android trace event | Verified | An app-scoped Android trace recorded matching start and end events on the same thread around the debug startup callback. |
| Existing host to guest evidence | Verified on synthetic records | The offline tool accepts unique pairs with the matching build ID and rejects conflicts, missing addresses and stale builds. It cannot validate who produced the map or infer the translation lifetime. |
| Rooted Vector, physical ARM and other Android versions | Untested | The device checks used the embedded API 102 loader and standalone fixtures on API 35. ARM32 execution, other bridges, physical devices, Android 9 and actual 16 KiB kernels still need coverage. |
| Signing and release | Verified with an isolated QA identity | Clean builds used a disposable profile in a separate source tree. The configured shared signing identity, live CI and publication were not exercised. |

## Migration from the old framework

| Historical capability or request | Status in the guest build | Reason or replacement |
| --- | --- | --- |
| Scope and lifecycle | Verified | Keep the package and process allowlists, API 102 attach handoff, application bootstrap, feature registry and overlay callbacks. The old Activity smoke counter and legacy manifest markers are removed. |
| Package and saved preferences | Changed | Configure a unique package before installation. The example ID `com.template.lsposed` is shared with the template. The old `.rt_state` is left untouched. The registry starts with defaults when `.<applicationId>.settings.json` is absent. There is no automatic conversion of previous settings. |
| Long blocking waits for a list of names | Replaced | Use a waiting feature group, a guest linker snapshot and an explicit owner readiness event. The old timeout and global target library array are removed. |
| Global installer result and patch records | Replaced | Status reports the native loader, ABI, feature states and failures. Opening it before startup has no load side effect. There is no guest patch ledger. |
| Automatic discovery of arbitrary delayed loads and unloads | Unsupported | The guest build registers no private translator or loader callbacks. The owning adapter must signal readiness and retire before teardown. |
| Direct ARM NativeUtils and IL2CPP observer | Unsupported in guest mode | These remain in the direct ARM variant. The guest Java facade returns documented fallbacks. Selecting the direct-only observer in guest mode fails explicitly. |
| Remote or arbitrary live memory operations | Policy-restricted | No new mechanism for scanning, reading or writing another app’s live memory, changing page protections or resolving private symbols was implemented. Offline inspection is limited to provided files. |
| Alias-aware code writes and branch replacement | Policy-restricted | No copying patches between guest aliases, writing instructions into live code, redirecting execution or modifying a translated cache. An identical file offset alone does not prove execution identity. |
| General-purpose guest interception | Policy-restricted | The old inline engine, instruction relocation, executable veneers and call-original trampolines were not ported. The template’s separate direct ARM components remain available in their original configuration. |
| Live JIT mapping and breakpoints in [issue 1](https://github.com/Jordan231111/arm64-houdini-lsposed-framework/issues/1) | Policy-restricted | No live translator cache discovery, trap insertion, guest or host breakpoint management, watchpoints, arbitrary instruction tracing, or attribution of live data accesses. This leaves the live part of the issue open. |
| Deriving a guest instruction from a host PC alone | Technically unsupported | The public bridge loading contract provides no portable instruction correspondence. A trace timestamp or guest file offset cannot supply the missing relation. The offline tool requires explicit pairs. |
| API 101, Android 8 and hot reload | Unsupported | This branch follows the template’s API 102 and API 28 minimums and process-lifetime ownership. Reloading active callbacks and native workers in place is disabled. |

## How to interpret success

A successful launch measures first display. Native status requires a successful registered call.
An active feature requires its own validated readiness evidence. The embedded test checks the
module’s computed setting independently of the unchanged host function. A result at any one
of these levels does not prove the others.

The [guest guide](ARM64_HOUDINI_FRAMEWORK.md) records behavior, limitations and provenance.
The [license](../LICENSE) and any separately granted rights need review before public distribution.
