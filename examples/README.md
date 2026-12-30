# Optional guest adapters

These files are outside Android source sets. The shipped module remains empty and app-neutral.
Configure a separate module with `tools/configure-template.py` before copying an adapter to
`app/src/main/cpp/module_features.cpp`. Keep the default ARM64 guest build. The existing
`multiplier` control drives the generic examples; register additional controls through
`ModuleFeatures.java` as in the universal template.

| Starter | Required target knowledge | Readiness and limits |
| --- | --- | --- |
| [Custom native](custom_native/module_features.cpp) | Exact library/export and `int(int)` ABI | `guest::LibraryWatch` discovers a loaded image. It does not establish application object readiness or detect teardown. The owner keeps the library resident. |
| [IL2CPP](il2cpp/module_features.cpp) | Exact assembly, namespace, class and static `float()` signature | Enable `ENABLE_IL2CPP_RUNTIME`. The guest observer waits for a completed managed invocation. Metadata resolution and calibrated method pointers remain the universal core's API. |
| [Unreal](unreal/module_features.cpp) | Matching reviewed SDK, native ABI, object-lifetime and thread rules | Copy [bindings.h](unreal/bindings.h) too. Its defaults deliberately remain unavailable. A `libUE4.so`/`libUnreal.so` match cannot justify guessed `GWorld`, names, object-array or `ProcessEvent` offsets. Signal `runtime().refresh()` only after the owning integration establishes readiness. |
| [Archero scalar acceptance example](archero_solo/module_features.cpp) | Specifically validated managed bindings for that app | Optional application-specific test of Godmode, damage, defense and visual scale. It is not a universal gameplay adapter or the complete Archero feature set. |
| [Unreal reflection](unreal/reflection.cpp) | Reviewed layout, exports and game-thread callback | Uses the shared `unreal::Runtime` to validate and invoke a public engine query. No game-specific addresses or classes are supplied. |
| [Owned native reload](custom_native/reloadable.cpp) | Owner-controlled plugin, exact exported ABI and background-work shutdown | Guarded calls, generation retirement, drained hooks and loader references. Does not manage foreign engine reloads. |
| [Retained IL2CPP lifecycle](il2cpp/retained_lifecycle.cpp) | Engine-owner notifications before unload and after resume | Controller-thread stop/drain/restart, new bindings per epoch and fresh feature ownership after retirement. |
| [Hello Neighbor acceptance](hello_neighbor/README.md) | Pinned ARM64 2.3.55 build only | Optional runnable menu-to-game-thread reflection roundtrip, restoration, world rebinding and restart-persistence test. |

For the optional Archero example, configure a distinct module ID targeting `com.habby.archero`,
then run `python examples/archero_solo/apply.py` in that configured copy. This enables the IL2CPP
observer and copies its Java menu catalog and native adapter. Default values are neutral. It
excludes PvP/cooperative modes, account operations, ad rewards and security-suppression code.

The guest hook engine has one owner per target, a four-byte branch and explicit rejection of
unsupported entry instructions. It preserves a call-original trampoline. Its own ELF contains
512 small trampoline slots; if none is reachable it attempts non-destructive nearby allocations.
A target outside every available branch range remains unsupported. It never overwrites
another mapping or silently expands a patch over a neighboring function.

Keep original pointers and both images alive. Removal restores the entry, while trampoline
storage remains until `guest::release_quiescent` is called after the owner has ensured that no
proxy/original can execute. Engine reload and arbitrary `dlclose` require a separate lifetime
integration. Owner-controlled native plugins can use `guest::ReloadableLibrary` instead of raw
cached function pointers. See [advanced capabilities](../docs/ADVANCED_GUEST.md) and
[compatibility](../docs/COMPATIBILITY.md) for actual evidence by engine family.
