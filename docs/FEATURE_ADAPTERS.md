# Implementing target adapters

[Documentation map](README.md) · [Verification](VALIDATION.md)

The settings, lifecycle and feature groups apply to both native builds. ShadowHook, LibraryObserver, NativeUtils and the IL2CPP observer require the direct ARM build (`-Ptemplate.houdini=false`). See the [guest runtime](ARM64_HOUDINI_FRAMEWORK.md) for ARM64 bridge support.

The template supplies process scope, early Java integration, settings, library observation,
IL2CPP metadata, feature dependencies and installation lifecycle. Target adapters supply the
verified semantics, calling convention, readiness evidence and ownership rules for their host.

## Integration points

| Task | File |
| --- | --- |
| Register settings and handle package or app events | [ModuleFeatures.java](../app/src/main/java/com/template/lsposed/ModuleFeatures.java) |
| Choose stable setting keys, types and presets | [Menu controls](MOD_MENU_STYLE.md#register-controls) |
| Declare native groups and startup work | [module_features.cpp](../app/src/main/cpp/module_features.cpp) |
| Check gate, cleanup and retirement semantics | [feature_runtime.h](../app/src/main/cpp/feature_runtime.h) |

Register controls in `ModuleFeatures.register()`. Saved values load after registration.
`onPackageLoaded(module, param)` receives the target classloader before Application attachment
and content-provider initialization. Package callbacks can repeat, so retain successful hook
handles and make installation idempotent. `onApplicationReady(app)` receives the application
context and loaded settings.

Define native groups in `module_features.cpp`. Start library observers in
`module_features::start(package, data_dir)`. Bootstrap sends saved settings before starting
the feature runtime. Later registry changes deliver coherent JNI snapshots. One native worker
coalesces changes and invokes adapters serially. The empty template starts no feature worker.

A group declares its ID, optional toggle key, dependencies, master policy and apply/remove
callbacks. Callbacks return ready, waiting with a reason, or failed with a reason.
Group count is dynamic. Missing dependencies, duplicate IDs and cycles fail before callbacks run.
Independent groups can remain usable when another group is unsupported.

An apply callback validates its complete binding set before installation, retains each installed
handle immediately and updates existing installations idempotently. Removal runs after partial
installation failure and in reverse dependency order. Failed removal retains the group and its
prerequisite resources for a later retry. Its gate stays closed. Adapters retain failed unhook
handles and propagate write/protection-restoration errors.

Resolve `runtime().gate("group_id")` once and retain the gate in the proxy. Check `gate.active()`
before applying effects. Reads use precomputed dependency masks and atomics, with no allocation,
lock, JNI, string lookup or scan. Publish numeric settings through adapter-owned atomics or
immutable snapshots. In-flight callbacks also need safe access to the data they already acquired.

An update invalidates the previous settings publication immediately. A superseded worker batch
cannot reactivate it. Gates open after the complete current batch finishes. Status reports each
group's requested state, result and detail.

The native startup switch controls loading independently of the master switch.
Switching it off does not unload an already started runtime. A group with
`follows_master=false` follows its own toggle independently of the master, for example a
diagnostics panel. Declare the group's dependencies explicitly.

## Readiness and ownership

Call `runtime().refresh()` after validated library, assembly or owner-thread readiness events.
Waiting groups retry on these events and settings changes. The feature worker has no polling
timer or fixed startup deadline. The optional IL2CPP observer forwards readiness and retirement
to the default runtime.

IL2CPP readiness callbacks run on its observer worker. Retirement callbacks can execute under
the loader lock and must only invalidate or signal. `retire()` closes gates, prevents future
adapter calls and requires a fresh runtime for another lifetime. Independent engines can own
separate `features::Runtime` instances.

Unity scene APIs, Cocos nodes, Lua stacks and UI callbacks require their validated owner thread.
An adapter can post setup there, return waiting and signal refresh when setup completes.
Avoid waiting synchronously for the feature worker from an engine callback.

Before image unload, quiesce in-flight callbacks, finish or cancel owned work and remove hooks
while their runtime is alive. A directly owned `features::Plan` exposes serialized `stop()`.
Retirement provides invalidation when teardown is no longer safe. Runtime destruction invalidates
and joins its worker. An adapter blocked indefinitely inside an engine call still needs cancellation.

## Executable example

The [guest fixture](../tests/device/guest_adapter.cpp) resolves an owned native export, installs
a `guest::Hook`, and changes the host's actual calculation using settings and a dependency gate.
Disabling the prerequisite restores the original. The [late-load fixture](../tests/device/guest_late.cpp)
demonstrates an explicit readiness event and exact guest library names. Optional
[engine starters](../examples/README.md) remain outside the shipped source set.

In direct ARM mode the [owned native fixture](../tests/device/feature_adapter.cpp) observes a host library, resolves
its exported C function, installs a ShadowHook shared proxy, consumes the multiplier setting and
uses a dependency gate. Disabling the prerequisite restores the original function. The builder
inserts this adapter into a freshly configured module and tests release JNI and embedded LSPatch.
Replace the owned fixture contract with a validated target resolver and proxy prototype.
[Build and run the fixture](../tests/README.md)

## Choosing an adapter

| Host contract | What the adapter owns |
| --- | --- |
| Java or Kotlin | The package classloader, overload signature, lifecycle callback and its thread |
| Native C or C++ | The image lifetime, calling convention, cancellation and any resources acquired during partial setup |
| IL2CPP | Assembly, class, exact signature and dispatch. Optional enum access also requires the enum metadata exports |
| Unreal | Game-thread ownership, current world and object lifetime. See [Unreal Engine](ENGINE_UNREAL.md). |
| Mono | The managed domain, thread attachment, GC roots and invalidation on reload |
| Lua or LuaJIT | The matching runtime ABI, stack balance, protected calls and reference lifetime |
| Scene engine or hot-update interpreter | The owning thread, scene or interpreter generation and callback ABI |

Use separate groups for independent capabilities. Declare a dependency when one group's
correctness depends on another group's active resources. A failed cleanup keeps the relevant
gates closed and preserves prerequisites until the next update can retry. Check the reported
status and exercise the host-visible outcome for each configuration.

A gate controls cooperating callbacks. Direct changes to native code also require ownership,
coordination with executing threads, overlap checks, permission restoration and rollback.
An address, a loaded library or a successful installation alone cannot establish ABI compatibility.

Groups receive repeatable settings snapshots. One-shot actions require separate request identities,
bounded work, owner-thread dispatch and completion handling. After a timeout, reconcile the actual
host state before retrying a mutation. Tie asynchronous results to the account, scene or runtime
that issued them. Preserve the host's authentication, save and callback contracts.

Choose controls that preserve the value's type and precision. Persistent booleans, bounded floats,
whole-number steps and numeric presets are available directly. Exact 64-bit quantities, collections and commands
need an appropriate typed interface in the consuming app. Backend-enforced behavior requires the
corresponding service-side integration.
