# Unreal, owned reloads and observed JIT pairs

These are separate capabilities with separate acceptance boundaries. The Android module stays
app-neutral. Engine layouts and gameplay bindings belong in consumer adapters or optional examples.
See the [operation matrix](COMPATIBILITY.md) for the baseline APIs and remaining limitations.

## Unreal reflection

[unreal_runtime.h](../app/src/main/cpp/unreal_runtime.h) provides bounded object-array and FName
inspection, weak object identities, world epochs and checked local `ProcessEvent` dispatch.
The consumer supplies a reviewed `Layout`, engine exports and the exact guest `ModuleInfo`.
There are no guessed application offsets in this header. `guest::image_build_id` supports
checking a consumer profile against its loaded ELF before using it.

Call `begin_frame()` from an independently established game-thread callback. Access checks the
engine's game-thread ID and GC indicator. Object handles carry address, slot index, serial and
epoch. Changing `GWorld` advances the epoch; `reset()` explicitly retires previous handles.
This is borrowed engine access: the consumer must keep the image resident and stop calls before
engine teardown. It is not a GC root, an arbitrary-thread reflection interface or a loader pin.

`invoke()` checks the receiver's class ancestry, UFunction identity, non-RPC flags, parameter
count/frame extent and the reflected name, type, offset, width, array dimension and return flag
of every parameter. Supported scalar frames contain Float, Double, Int, Int64 and Object
properties. Nontrivial strings, arrays, delegates, structs and bitfield booleans require additional
owning ABI adapters. Object arguments must be live members of the object array and inherit the
class required by their reflected ObjectProperty. Return pointers
do not acquire ownership. Dispatch follows the reviewed virtual `ProcessEvent` slot and verifies
that the destination is guest executable code.

- [Generic read-only reflection starter](../examples/unreal/reflection.cpp): checked world-time query.
- [Native scalar starter](../examples/unreal/module_features.cpp): existing feature/settings workflow,
  with explicit unavailable defaults until a consumer supplies its bindings.
- [Runnable optional Hello Neighbor adapter](../examples/hello_neighbor/README.md): build-pinned
  acceptance of the reusable reflection API and menu-to-native scheduling.

Live acceptance on Hello Neighbor 2.3.55 ARM64 used Vector delivery. It traversed the real name
pool/object array, found GameplayStatics and its UFunctions, and invoked time dilation
**1 → 0.5 → 2 → 1**. An independent native getter confirmed both changed values. The adapter
restores the baseline within the same game-thread callback. Incorrect parameter contracts,
wrong-thread access, wrong serials and retired epochs were rejected. The check passed in both
`Start` and `Act1_Main`, and again in a new process with the menu setting persisted. A final
live check also rejected a valid UWorld supplied to an Actor parameter before dispatch.

The reviewed profile was derived from a live MobileDumper-7 SDK dump and exported engine code.
Its FName block index width is 16; the initial diagnostic auto-detection of 14 was incorrect.
The profile and that tool adaptation stay outside the shared runtime. UE5, alternate name/object
layouts, actual GC races, editor/hot-reload, custom ProcessEvent ABIs and engine-library unloading
remain untested. One Unreal application does not establish universal Unreal compatibility.

## Owner-controlled native reload

[guest_lifetime.h](../app/src/main/cpp/guest_lifetime.h) adds `ReloadableLibrary` and typed
`BoundFunction<R(Args...)>` wrappers. `open_owned()` takes a loader reference, `bind()` resolves a
function from that image, and each admitted call holds a lease on its generation.
`install_owned_hook()` accepts a fresh shared hook and records its ownership before exposing it.

`close()` stops admission, waits for calls to drain, restores owned hooks, releases quiescent
trampolines and closes the loader reference. A timeout leaves the image pinned and rejects new
calls. A close attempted from inside an admitted call returns `busy`. Older bound functions stay
retired even when a later load reuses the same address. Incomplete destruction intentionally retains
the loader reference rather than unloading active code.

The owner must route **every external call** through a bound wrapper and stop plugin-created
background activity before closing. Foreign `dlclose`, raw cached pointers, returned object
lifetimes, arbitrary module replacement and IL2CPP/Unreal engine reloads are outside this contract.
The process-scoped IL2CPP observer has not become a reloadable engine observer.

[Starter](../examples/custom_native/reloadable.cpp) and [device probe](../tests/device/guest_reload_probe.cpp)
show the contract. Live ARM64-under-Houdini acceptance completed **50 reloads and 50 observed
unloads**, rejected **1,275 stale calls**, preserved 50 hooked call-original results, rejected
duplicate hook ownership/reentrant close, and retained the image across a deterministic blocked-call
timeout. This validates owner-controlled plugin reload, not arbitrary application teardown races.

## Bounded live JIT observation

[live_jit.py](../tools/live_jit.py) collects observed memory-access pairs from an external,
patched [libhoudinitrace](https://github.com/pinwhell/libhoudinitrace) provider. It is a host
diagnostic, not a dependency of the shipped module. Its current bridge profile is restricted to
Houdini GNU build ID `9534e5d5bc1633fd1d9ebfcb40d3a1acec53a177`.

The wrapper checks the bridge identity, supplied guest ELF/build ID, live header/note, PID/TID
start identities, and readable/executable mappings. It accepts only anchored, ordered 1:1 JIT
memory-access pairs and verifies host and guest instruction bytes after capture. A candidate
from a nearby guest-code scan is not promoted to a verified pair. A direct-call adaptation
requires a real BL, matching saved LR and bounded MOV argument setup from saved registers.

The provider saves hardware debug registers, refuses occupied slots, scopes attachment to one
explicit TID, imposes a time/hit bound, restores registers while stopped, and detaches. The wrapper
requires restoration/detach confirmation plus a live untraced, non-stopped target thread.
For data watchpoints it acknowledges DR6 and resumes at the post-access PC; it does not single-step
with disabled slots and thereby miss an adjacent access. Do not forcibly kill an attached tracer.

Each output directory contains raw observations, accepted/rejected events, before/after maps,
process identity, hashes, cleanup evidence and an optional `pairs.json` for offline symbolization.
**These are historical observations, not live code-cache pointers.** There is no interpolation,
cache-reuse guarantee, translator eviction notification or safe cross-process reuse. The host
instruction PC and post-instruction trap PC are recorded separately.

Live evidence includes warmed owned load/store functions, repeated captures and a cold process
restart. A second fixture captures adjacent loads/stores even when its lazy saved LR prevents
guest attribution. A real Hello Neighbor frame-counter trace also produced ambiguous/unresolved
candidates. Those observations are retained and excluded from verified pairs. Full translator/JIT
mapping, every emitted instruction, interpreter coverage, guest execution breakpoints and broad
game-code attribution remain missing. Issue #1 is not fully resolved by these bounded results.

### Build the external provider

Use local checkouts of these pinned sources:

- libhoudinitrace `2ef2a73f862fc76d18dd27e16ed4a615aa904003`.
- Capstone `b2bf6327b5c7dc43829130b7ccdb02ef9a65a990` (6.0.0-Alpha11).

[build_htrace.py](../tools/build_htrace.py) archives the committed source into a **new** output
directory, applies the local integration patch and builds an Android x86_64 diagnostic. It leaves
the original checkouts unchanged and records input/output identities. Local dirty source changes
are deliberately not included; the repository's integration patch supplies the reviewed changes.
No full external source or binary is vendored in the template. Upstream libhoudinitrace had no
license file at the pinned revision; its source remains an explicitly supplied external dependency.

```sh
python tools/build_htrace.py --source /path/to/libhoudinitrace --capstone /path/to/capstone \
  --ndk /path/to/android-ndk --cmake /path/to/cmake --ninja /path/to/ninja --output /new/build/directory
```

Only scoped `wtrace`, read-only `dump` and `--selftest` are exposed by this integration build.
Upstream interpreter/JIT-gate offsets do not match this bridge and their commands are unavailable.
The rebuilt provider's decoder self-test has 190 passing cases; that is not proof of general live
attribution. Run the [owned trace fixture](../tests/device/guest_trace_probe.cpp) first and retain
its current PID, worker TID, counter, guest base and matching `.so`.

```sh
python tools/live_jit.py --device DEVICE_SERIAL --pid PID --tid WORKER_TID \
  --address 0xWATCHED --guest-base 0xGUEST_BASE --guest-elf /path/to/matching.so \
  --tracer /path/to/build/htrace --hits 16 --seconds 10 --output /new/capture/directory
```

The CLI returns nonzero if no pair meets the acceptance checks. Inspect `capture.json` and
`trace.log`; an unresolved event is useful diagnostic evidence, not a successful mapping.
