# Unreal Engine on Android

[Documentation map](README.md) · [App inputs](APP_RECORD.md) · [Feature lifecycle](FEATURE_ADAPTERS.md)

**UE4** means Unreal Engine 4. **UE5** means Unreal Engine 5. An Android app can contain both Android views and a game rendered by Unreal. The template's floating menu lives on the Android side. An individual app supplies the connection between a setting and its behavior.

For the guest backend, use the [native starter](../examples/unreal/module_features.cpp) or
[checked reflection starter](../examples/unreal/reflection.cpp) with reviewed bindings. The
[shared Unreal helper](ADVANCED_GUEST.md#unreal-reflection) now has real object/name traversal,
game-thread invocation and world-transition acceptance on one pinned UE4 application. The
[matrix](COMPATIBILITY.md#acceptance-by-engine-family) records the tested profile and remaining gaps.

## Start with the APK

1. Record the app version, the base and available splits in an [app record](APP_RECORD.md). Leave unknowns explicit.
2. Read the engine label in **Status**. The [detector](../app/src/main/java/com/template/lsposed/engine/EngineDetector.java) recognizes `libUE4.so` and `libUnreal.so`. Either contributes Unreal evidence. Neither establishes a minor version, a particular layout or a ready world.
3. If more than one engine family appears, check which evidence belongs to the current ABI and session. A secondary library may come from another component. Preserve the competing evidence until it is resolved.
4. Describe one observable outcome. For text scaling, distinguish the menu label, text inside the app, and the value that survives a restart.

The detector runs inside the app. `Detection.packagedByAbi` groups recognized archive names by ABI, `mapped` records observed mapped markers and `archivesComplete` reports whether the known archive paths were readable. A library in the app's extracted native directory can also contribute to `evidence`. The legacy `engine` field returns the first match. Use `candidates` and `label()` when a single answer could mislead.

## If you also have a dump

Record the format and its relationship to the APK. A list of declarations can help you name concepts. It cannot prove which screen owns a value, whether an object still exists, or what happens when a setting changes. Keep unverified matches separate when the app version or ABI changes. The APK-only path remains valid without a dump.

## Three lifetimes to keep separate

| Lifetime | Example transition | What needs checking |
| --- | --- | --- |
| Android Activity | Rotation, pause or resume | The overlay attaches once, detaches on pause and restores its position. |
| Native library | Delayed startup or retirement | The appropriate feature stays waiting until its dependencies are ready. Stop using retired resources. |
| Unreal world and objects | Map travel, streaming or screen replacement | Old requests cannot update the next screen. Reacquire the current owner and reapply the latest preference. |

An **Actor** is an object that can be placed or spawned in a level. A **UObject** is the base of Unreal's reflected object system. A **world** provides the context in which Actors live. The same Activity can remain on screen while the world changes.

In UE4.27, Actor `EndPlay` can happen on level changes and streaming unloads, before garbage collection. An untracked raw pointer does not keep a UObject alive. A weak reference may expire. For engine-side code, use the conventions for the exact engine version and check validity at the point of use. See [UE4.27 Actor lifecycle](https://dev.epicgames.com/documentation/unreal-engine/actor-lifecycle?application_version=4.27) and [UE4.27 object handling](https://dev.epicgames.com/documentation/unreal-engine/unreal-object-handling?application_version=4.27). UE5 has separate [object pointer guidance](https://dev.epicgames.com/documentation/en-us/unreal-engine/object-pointers-in-unreal-engine).

## Work through a screen change

Suppose the app offers a supported text-scale control. The user chooses **1.25x** while the dialogue screen is closing.

- Store the requested value separately from the last value the app confirmed.
- Give the screen a session identifier. Discard a completion meant for the previous screen.
- Apply the latest request once the new owner is ready. If several requests arrived, use the newest value.
- Restore the previous app setting when disabled. If restoration is pending, report it until completion.

Android's UI thread, the template's native worker and Unreal's game thread have separate responsibilities. Use the app's supported game-thread interface for game-owned state. Keep rendering work independent of mutable gameplay objects. See [UE4.27 threaded rendering](https://dev.epicgames.com/documentation/unreal-engine/threaded-rendering?application_version=4.27) and the [Android Activity lifecycle](https://developer.android.com/guide/components/activities/activity-lifecycle).

## Test the result

| Scenario | Expected observation |
| --- | --- |
| Open the menu over an interactive app control | One menu action, zero actions underneath. If necessary try [isolated input](MOD_MENU_STYLE.md#input-routing). |
| Toggle before the screen exists | The request remains pending until a valid owner is available. |
| Change scenes while a request is pending | No stale callback affects the new scene. |
| Disable and re-enable | Restoration completes before replacement work begins. |
| Change the APK or splits | Record a fresh input set and repeat the checks. |

The template provides an integration helper; it does not bundle Epic's engine or a universal
SDK layout. The Unity IL2CPP option is independent of Unreal detection.
