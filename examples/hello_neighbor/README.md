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
The Tick trampoline remains resident for the process lifetime.

The pending request returns an active resource state to the shared feature runtime: returning
`waiting` would invoke cleanup and cancel it. Readiness before acquiring resources still uses
`waiting`. This preserves the universal template's apply/remove semantics.

Tested through the actual menu in the startup world and Act 1, then after a cold process restart.
The test also rejects a wrong parameter contract, a valid UObject of the wrong required class,
non-game-thread access, a changed object serial
and stale epoch handles. No purchase or paid-content access is part of this example.
For another application, supply its own reviewed identity, layout, thread callback and ABI.
See [shared Unreal capabilities and limits](../../docs/ADVANCED_GUEST.md#unreal-reflection).
