# Unreal, engine epochs and translated-code observations

These capabilities have separate acceptance boundaries. The module stays app-neutral; application
layouts, packages and gameplay bindings belong in optional adapters. See [compatibility](COMPATIBILITY.md).

## Unreal reflection

[unreal_runtime.h](../app/src/main/cpp/unreal_runtime.h) provides bounded object-array/FName inspection,
weak identities, world epochs and checked local ProcessEvent dispatch. Supply a reviewed Layout,
exports and exact guest ModuleInfo. `guest::image_build_id` checks the loaded image identity.

Call `begin_frame()` on the established game thread. The adapter captures its owner TID and rejects
other threads before reading engine memory, then checks the engine ID/GC flag. Handles include
address, index, serial, epoch and a retained adapter-identity token. World changes advance the epoch;
`reset()` invalidates old handles. `retire()` permanently closes an adapter before controlled
owner-thread teardown. A new reviewed Runtime can rebind; old tokens cannot cross into it even if
addresses, serials and numeric epochs match. Tokens neither own engine objects nor pin the image.

Invocation checks receiver ancestry, UFunction identity, non-RPC flags, frame count/extent and each
property's name, type, offset, width, dimension and return flag. Object arguments must be live and
inherit their reflected property class. Float, Double, Int, Int64 and Object scalar frames are
implemented. Containers, strings, delegates, structs and bitfield booleans need owning ABI adapters.
The reviewed virtual ProcessEvent entry must be guest code. Keep the engine resident and quiesce
work before teardown; pointer results do not acquire ownership.

The [generic starter](../examples/unreal/reflection.cpp) is read-only. The
[optional Hello Neighbor adapter](../examples/hello_neighbor/README.md) passed actual Vector/menu
invocation **1 → 0.5 → 2 → 1**, native-getter agreement, startup/Act 1 worlds, restart persistence,
bad schemas/classes/threads/serials/epochs, and retirement/reconstruction during an epoch collision.
It uses the reviewed clock import only for callers in FEngineLoop::Tick on the game thread outside
GC. The current import callback also passed menu activation, cold restart with setting persistence
and OFF restoration; the earlier inline callback supplied the Act 1 transition evidence.
Clock results/errno are preserved. This avoids a near-trampoline requirement that failed under
a different live load order. UE5, alternate layouts, actual GC-race stress, render-thread work and
arbitrary engine-image replacement remain untested.

## Pointer-slot hooks

`guest::PointerHook` supports reviewed pointer-sized **data** slots and exact native ABIs.
`install_pointer` checks image ownership/permissions, atomically replaces the expected pointer and
restores page permissions. `remove_pointer` restores the slot. Release saved ownership only after
external quiescence; keep the slot image and both functions resident for live calls.
[guest_imports.h](../app/src/main/cpp/guest_imports.h) resolves ordinary AArch64 PLT RELA/JUMP_SLOT
entries by exact name. Packed/authenticated relocations and unknown representations are unsupported.

The owned RELRO fixture passed **20,000 warm calls and 50 restore cycles**, call-original and
permission restoration. The real Unreal adapter uses the same implementation. This is an additional
dispatch path, not an expanded inline patch or a forced mapping replacement.

## Owner-controlled native reload

[guest_lifetime.h](../app/src/main/cpp/guest_lifetime.h) provides ReloadableLibrary and typed
BoundFunction wrappers. Calls acquire generation leases. Close stops admission, drains calls,
restores hooks, releases quiescent trampolines and closes the loader reference. Timeout retains
the image. Reentrant close and stale wrappers are rejected, including after address reuse.

Every external call must use a wrapper; the owner stops plugin background work before close.
Foreign dlclose, raw pointers and returned-object ownership are outside this contract. The
[starter](../examples/custom_native/reloadable.cpp) and [probe](../tests/device/guest_reload_probe.cpp)
completed **50 reloads/observed unloads** and **1,275 stale-call rejections**. Engine epochs use the
separate API below.

## Retained engine epochs

IL2CPP `Runtime::retire_and_drain` closes admission, waits for attached scopes, detaches owned
threads while the VM is alive and releases retained/deferred GC roots. Failure keeps rebinding
blocked: retain the VM and retry. Reentrant draining is rejected. `lifetime_status()` reports
admission, draining, active calls, owned roots and completed quiescence. `rebind_retained()` checks
the current generation's drain evidence under the admission lock; `guest::Session` uses it.
Raw `api()` calls require an attached scope.
`invalidate()` remains nonblocking; it does not clean live roots or establish quiescence.

The guest observer can stop/drain and start a new epoch against the same retained image, rearm
readiness and reject old metadata/root generations. Original trampolines remain resident. Start/stop
from callbacks is rejected; use a controller thread. Its shutdown hook defers the original if
retirement cannot drain. A failed stop leaves this guard installed until a retry drains successfully.
The same rule applies when a readiness callback throws: the error path cannot discard an active
scope's shutdown guard. A real-app injected callback failure passed guard retention, premature
restart rejection, release/drain, original-entry restoration and rebind arming.
Coordinate teardown and inspect failures before destroying the VM.

Real Activity teardown also passed in AllRelic and Epic Conquest 2: three full
shutdown/fresh-process cycles each, with an active managed call and two roots.
The production shutdown barrier waited through a 120 ms held scope, rejected late
admission, drained roots and rejected stale metadata before process exit. The
fixture never invoked engine shutdown directly. This establishes those actual
shutdown paths; it does not establish an arbitrary foreign image replacement.

AllRelic and Epic Conquest 2 each passed **five epochs and two real Unity unload/resume callbacks
in one process**, including a held-scope stop timeout, retained shutdown guard, rejected premature
restart, cleanup and another 30 seconds alive. The fixture now uses an external foreground handoff;
it avoids duplicate background requests and Android's blocked background launches. Slayer's same
lifecycle checks now complete, but its later runtime-hook-detection exit still fails the extended
observation. HMA package hiding did not resolve that independent blocker.
Unity unload retains the engine while removing scenes; Android Unity quit ends the
process. [Unity documents these distinct lifetimes](https://docs.unity.com/en-us/engine/6000.6/manual/platform-specific/android/developing/unityasa-library).

Use the [starter](../examples/il2cpp/retained_lifecycle.cpp), rebuild bindings every epoch and create
fresh feature ownership after a feature graph retires. Arbitrary physical engine replacement,
foreign dlclose and unknown teardown protocols require an explicit owner integration. A library
poll is not a teardown barrier.

## Bounded live JIT observation

[live_jit.py](../tools/live_jit.py) uses an external patched
[libhoudinitrace](https://github.com/pinwhell/libhoudinitrace) provider; nothing is linked into the APK.
The profile requires Houdini `9534e5d5bc1633fd1d9ebfcb40d3a1acec53a177` and libtcb
`577b00d0c922cf9287934dc6a346ae4001dd922e`.

Schema-2 captures check process/thread starts, guest ELF/note, maps, instruction bytes and reciprocal
translation records. A host entry marker points to a record containing guest/host entries, and the
host entry points back. Records identify translations, not a complete instruction source map.

Forward instruction boundaries preserve REX prefixes and reject conflicting decodings. PC markers
separate validated inline leaf accesses; read-only PC-relative/GOT sources are checked before/after
capture. This mapped real engine frame-counter loads and stores; build-specific locations belong
to the [optional acceptance adapter](../examples/hello_neighbor/README.md). Uncertain candidates
remain excluded from verified pairs.

The cold path validates pinned unsigned 8/16/32/64-bit integer helpers through native bytes,
context identity, predecessor PC, address/size/direction and transferred value. Context registers
differ between helper sites; a guessed context or backward x86 instruction boundary is insufficient.
The live fixture exercises base-plus-zero addressing. Signed loads, pair/SIMD/atomic/authenticated
operations and other untested interpreter paths remain outside the claimed coverage.
Interpreter observations stay contextual: a shared
helper serves many guest PCs, so they are not exported as a static host-PC table. Ambiguous JIT PCs
are also excluded from pairs.json.

The integer fixture also passes with its eight-byte watched region offset by four bytes, crossing
two hardware slots. Exact helper evidence is evaluated before rejecting an oversized watchpoint
window. Identical qualified observations from one kernel stop are emitted once; later executions
and conflicting candidates remain distinct. Both aligned and offset cases require each named
instruction exactly twice, preventing duplicate slot hits from hiding a missing observation.

Hardware watchpoints cover one explicit TID. Existing debug slots are refused, collection is bounded,
and stopped-register restoration/detach is verified. Data traps acknowledge DR6 without stepping
over an unobserved adjacent access. The wrapper confirms a live untraced target thread. Do not
forcibly kill an attached tracer.

The wrapper requires cleanup protocol 2 from `--integration-info` before attaching. Hit-limit
termination leaves the already-reported stop in place; cleanup does not infer a consumed stop from
GETREGS succeeding. Debug registers are restored while stopped and the pending hardware-signal
queue is checked before detach. Sixteen live limit/deadline/cancellation cases retained target
identity and forward progress. Historical builds without this protocol are rejected.

Captures retain raw logs, accepted/rejected events, maps, hashes and cleanup evidence. The rebuilt
provider passed **16/16 warm events at four named instructions**, **16/16 cold events at eight
named instructions spanning all four integer widths**
and **198 decoder/negative tests**. [check_jit_capture.py](../tools/check_jit_capture.py) rechecks
identities without attachment: a real Unreal capture passed, then failed after process exit.
This is a point-in-time check, not a residency lease, execution guarantee or continuous eviction
stream. Universal instruction attribution, all bridges and generic execution breakpoints are not
established. Issue #1's universal-debugger interpretation remains broader than this tested API.

## Quiescent mapping checkpoints

The separate [live entry lifetime registry](JIT_LIFETIME.md) now observes pinned
native publication/removal/block-release callbacks and rejects retired tokens.
It bootstraps existing entries and explicitly handles observer/process lifetimes.
It complements the following point-in-time checkpoint; neither is an execution lease.

`check_jit_capture.py --snapshot-helper` compares captured byte identities and permissions while
every target thread is stopped. The separate [helper](../tools/native/verify_snapshot.cpp) uses a
pidfd for process identity/signals, an already-open read-only memory descriptor, exact thread-start
witnesses, and bounded comparison requests. It refuses existing stops/debuggers and non-application
UIDs. A separate process resumes the target on verifier death, pipe closure or its two-second
watchdog deadline. Ordinary comparison has a 500 ms budget. The target is resumed before return.

This closes the running-target comparison window for the checked identities. It is not a continuing
code-cache lease or an eviction feed; external controllers/shared-memory writers remain outside
the ownership contract. The profile still must establish an instruction mapping before revalidation.
Kernel pidfd support is required; the tested host is x86_64 Android on Linux 6.1.90. The helper is
never linked into the module. Physical ARM execution of this diagnostic remains untested.

Owned live checks cover repeated snapshots, mismatched bytes, invalid input, preserving an existing
stop, watchdog expiry, killing the verifier, resumed counter progress and rejection after process
exit. A real Unreal frame-counter capture passed with **123 threads, 11 comparisons and an
18.5 ms checkpoint**. Twelve 32-bit JIT events at three guest locations were accepted in that run;
a subsequent 64-bit capture rejected all 16 events. Complete optimized-code coverage is unclaimed.

```sh
python tools/build_snapshot.py --ndk /path/to/android-ndk --output /new/checkpoint
python tools/check_jit_capture.py --device DEVICE --capture /path/capture.json \
  --snapshot-helper /new/checkpoint/verify_snapshot --output /new/check.json
```

### Build and reproduce

Supply libhoudinitrace `2ef2a73f862fc76d18dd27e16ed4a615aa904003` and Capstone
`b2bf6327b5c7dc43829130b7ccdb02ef9a65a990` (6.0.0-Alpha11) as local checkouts.
[build_htrace.py](../tools/build_htrace.py) archives their committed source into a new directory,
applies the integration patch and records input/binary hashes. Input checkouts remain unchanged.
No full external source/binary is vendored; libhoudinitrace had no license file at the pin.

```sh
python tools/build_htrace.py --source /path/to/libhoudinitrace --capstone /path/to/capstone \
  --ndk /path/to/android-ndk --cmake /path/to/cmake --ninja /path/to/ninja --output /new/provider
python tests/device/check_guest_trace.py --device DEVICE --tracer /new/provider/build/htrace \
  --mode warm --output /new/warm-test
python tests/device/check_guest_trace.py --device DEVICE --tracer /new/provider/build/htrace \
  --mode cold --output /new/cold-test
python tests/device/check_guest_trace.py --device DEVICE --tracer /new/provider/build/htrace \
  --mode cold-integer --output /new/integer-width-test
python tests/device/check_guest_trace.py --device DEVICE --tracer /new/provider/build/htrace \
  --mode cold-integer-offset --output /new/integer-offset-test
```

Only scoped wtrace, read-only dump, self-tests and integration metadata are exposed by the provider build. Unvalidated
upstream interpreter/JIT-gate patch commands remain unavailable. For real apps use a current PID/TID,
watched address, guest base and matching ELF with `tools/live_jit.py --help`. A nonzero result means
no observation met its checks; review rejection reasons rather than promoting uncertain candidates.
