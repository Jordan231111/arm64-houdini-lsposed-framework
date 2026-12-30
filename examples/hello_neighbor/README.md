# Optional Unreal acceptance adapter

This example targets the reviewed ARM64 Hello Neighbor **2.3.55 (648)** image only. Its GNU build
ID is checked before installing the callback. Package scope, SDK layout and test behavior stay
here; none are defaults in the shipped module.

In a separate copy configured with a distinct module ID:

```sh
python tools/configure-template.py --package com.example.unreal.acceptance \
  --name "Unreal Acceptance" --target com.tinybuildgames.helloneighbor --native-lib unreal_acceptance
python examples/hello_neighbor/apply.py
./gradlew :app:assembleRelease
```

Use the normal signing setup, then deliver through Vector for the reviewed target. Open the
existing menu and enable **Validate Unreal runtime**. The adapter queues a game-thread test,
validates reflected signatures, changes time dilation to 0.5 and 2, independently reads those
values, and restores the baseline before returning. Status shows the JSON result. Turn it off
to cancel a pending request; a running synchronous test completes restoration in that callback.
The checked clock-import pointer hook is restricted to the reviewed Tick caller extent, game
thread and GC state. It preserves the clock result/errno and restores the slot when disabled,
without requiring a nearby inline trampoline.

The pending request returns an active resource state to the shared feature runtime: returning
`waiting` would invoke cleanup and cancel it. Readiness before acquiring resources still uses
`waiting`. This preserves the universal template's apply/remove semantics.

The initial inline-callback acceptance covered the startup world and Act 1. The current import
callback passed through the actual menu in the startup world and again after a cold process
restart with its setting preserved, then returned to OFF.
The test also rejects a wrong parameter contract, a valid UObject of the wrong required class,
non-game-thread access, a changed object serial
and stale epoch handles. Retirement/reconstruction also rejects cross-adapter handles during
a numeric-epoch collision. No purchase or paid-content access is part of this example.
For another application, supply its own reviewed identity, layout, thread callback and ABI.
See [shared Unreal capabilities and limits](../../docs/ADVANCED_GUEST.md#unreal-reflection).

The external JIT acceptance for this same reviewed image mapped the frame-counter load at
ARM64 RVA `0x79f050c`, store at `0x79f0514` and another read at `0x79eec34`. These are observed
locations, not reusable offsets for another build. Each capture requires the matching ELF,
fresh process/thread identities and live translation-record checks. Other events remained
unresolved and were excluded. No tracing dependency is added to this adapter or the default APK.

A later capture of exported `GFrameNumber` (RVA `0xdbb88e4`, 32 bits) accepted 12 events at guest
RVAs `0xac68188`, `0xac68190` and `0xbe47f74`. The external checkpoint stopped 123 threads,
compared 11 byte identities in 18.5 ms and resumed successfully. A subsequent `GFrameCounter`
capture rejected all 16 events under that live translation layout. Keep both outcomes; neither
the older nor newer capture establishes universal mappings for another execution.
