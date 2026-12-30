# Universal-template alignment and release scope

This repository follows [lsposed-universal-template at 1a399bf](https://github.com/Jordan231111/lsposed-universal-template/tree/1a399bf53733754780f18f9d5e9eb8baad8bbe61).
The rewrite originally imported `e3a6ac5`; the four subsequent upstream commits
were reviewed and their shared toolchain/companion changes integrated. The ARM64
guest backend remains the default, with the original direct ARM mode selectable.

## Shared workflow and interfaces

The source audit found all 148 upstream files present. Of those, 98 match after
line-ending normalization. Differences include this project's documentation,
guest backend, extra validation and explicitly retained fixes; a file-count match
alone is not the acceptance criterion.

| Interface or workflow | Alignment |
| --- | --- |
| Module entry, process scope and feature registration | `ModuleEntry`, `ModuleFeatures` and `FeatureState` match upstream. App-specific scope is supplied by the same configuration tool. |
| Menu and Activity UI | The main overlay controller, dragging, window ownership and launcher match upstream. Controls retain the same registry API. The native availability row uses the selected backend's flag. |
| Settings | Same controls, keys, listener API, native snapshot and persistence workflow. The guest fork retains atomic settings replacement across supported hosts. |
| Native startup | Same public `NativeBridge` entry points. Guest mode loads one ARM64 JNI library through Android's loader; direct ARM mode retains ShadowHook initialization. Status queries do not implicitly initialize the backend. |
| Configuration names | `ENABLE_NATIVE_SHADOWHOOK` remains available to ported adapters and supplies the default of `ENABLE_NATIVE_RUNTIME`. Its name does not imply that ShadowHook runs inside guest mode. |
| Native helpers | Same public Java find-module, resolve-symbol, read/write, pattern-scan and string-reference methods. Guest executable writes require the checked C++ hook API, and guest exports use the validated guest ELF. |
| Feature/engine adapters | Same feature graph, settings handoff and IL2CPP API core, extended with lifetime draining. App-neutral native/IL2CPP/Unreal starters are under `examples/`. |
| Build and packaging | CMake 4.4.5, the complete Build Tools 37.0.0 CI package pin, and upstream MicroG v2 host profiles are aligned. The companion is MicroG RE 8.0.5, package `app.morphe.android.gms`; its expected hash and signing checks remain enforced. |

The newer companion migration changes declared protocol identities; it does not
claim live account sign-in or game-service compatibility for every app. The existing
package/certificate checks remain in place. Local QA builds use a separate signer
in a copied workspace; the production certificate pin is unchanged.

## Acceptance kept separate by engine family

| Family | Evidence supporting reusable infrastructure |
| --- | --- |
| Custom native | Owned hook, call-original, short-entry and concurrency checks; 50 owned plugin reloads; actual menu/settings/native computation through LSPatch; independent Another Eden native inspection and JIT lifetime/restart tests. |
| Unreal | Hello Neighbor's reviewed UE4 profile: menu-driven reflected invocation with restoration, world epochs and stale-handle rejection; separate live JIT entry/restart/CLI checks. |
| IL2CPP | Archero managed bindings and optional scalar adapter; independent AllRelic and Epic Conquest 2 retained-VM unload/resume plus real shutdown barriers and fresh-process readiness. Archero also supplies a separate JIT lifetime session. |

Slayer is excluded from release acceptance at the user's request. Its historical
failure is preserved in the matrix, and no LIAPP compatibility is claimed. The
other applications already provide independent evidence for all three requested
engine families; no replacement application is needed to close this release scope.

The pinned JIT observer passed 15 owned patch/restore cycles, including real block
releases, record reuse and independently observed interpreter fallback. Each Unity
shutdown app passed three real shutdowns with held managed ownership. Host tests,
guest debug/release builds, lint, APK checks and the direct ARM build are recorded
in the local engineering evidence. The final toolchain update is also checked with
a rebuilt owned menu-to-native fixture: all ten LSPatch checks passed, including
neutral/enabled/restored native output, restart persistence and Activity recreation.
The final host suite passed 158 tests. Guest debug/release builds and lint, direct
ARM debug, and Java-only debug/release/lint/empty-native-payload checks passed.

## Deliberate boundaries

This is a faithful template workflow with an explicit translated-ARM64 backend,
not a claim that all engines, ABIs or private translator operations are interchangeable.
Inline-hook relocation is bounded, Unreal requires a reviewed profile and owner
thread, and borrowed engines require explicit lifetime coordination. JIT tokens
identify observed entries, not arbitrary optimized instructions or executable
address leases. Foreign in-process engine replacement, pressure-induced cache
eviction coverage, UE5/other layouts and untested devices remain documented limits.

See the detailed [compatibility matrix](COMPATIBILITY.md),
[guest architecture](ARM64_HOUDINI_FRAMEWORK.md), [starter adapters](../examples/README.md)
and [reproduction procedures](../tests/README.md).
