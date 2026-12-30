# Live translation entry lifetimes

`tools/jit_lifecycle.py` is an optional external diagnostic, separate from the APK.
It observes the pinned x86_64 Houdini cache's entry publications, removals, record
rewrites and block releases across compiler and guest execution threads. It needs
an independently installed, matching Frida client/server and a rooted ADB target.
It never invokes ARM64 functions through a host `NativeFunction`.

The profile requires Houdini build ID
`9534e5d5bc1633fd1d9ebfcb40d3a1acec53a177` and libtcb
`577b00d0c922cf9287934dc6a346ae4001dd922e`. Both loaded ELF notes and all four
native callback prologues are checked before installing any observer hook.
The selected guest ELF header/build note must also match the live image.
Other translator builds need their own reviewed profile and live acceptance.

```sh
python tools/jit_lifecycle.py --device DEVICE --pid PID \
  --guest-base 0xLOAD_BIAS --guest-elf /path/matching-arm64.so \
  --seconds 30 --scan-seconds 60 --max-entries 65536 --output /new/observation
```

Use repeated `--range RVA:LENGTH` arguments to restrict observation to executable
intervals. Without them, the tool selects the guest image's executable segments.
An optional `--capture /path/capture.json` supplies independently qualified warm
seeds from `live_jit.py`; capture PID, boot and process-start identity must match.
Initial scanning has a separate deadline from the requested observation interval.

The tool writes `events.jsonl`, a bounded current sample in `active.json`, and a
final `result.json` with source/input identities and cleanup. `active.json` is
updated at most four times per second and explicitly invalidated on close. Event
recording remains independent of that display cadence. A snapshot samples at most 256 entries within
a 25 ms work budget and reports its total/truncation; it is not a full map dump.
Initial map traversal uses separate bounded batches. The event budget is 100,000,
active capacity is configurable up to 131,072, and retired history is limited to
4,096 tokens. Hitting a coverage/resource bound invalidates the observer; narrow
the selected ranges and start a fresh session.

Byte formatting uses a fixed lookup table, and retired-token history uses a ring
instead of shifting an array on every eviction. Three alternating baseline/new
pairs in one Hello Neighbor process observed a 29.4% lower median initial-scan
time per 1,000 entries (about 45,000 entries per session). All six sessions checked
the same pinned image identities and completed cleanup. This is an external
diagnostic startup measurement, not a game-frame-rate or general hardware claim.

## Meaning of a token

A token identifies an exact **guest entry → host entry** observation, not every
instruction in the translated block. Each observer has a random identity and a
monotonically increasing token number. Retired tokens never become valid again,
even when a record address is reused. Process exit, transport loss, event gaps,
observer error and observer stop invalidate its token namespace.

The native record is 24 bytes: eight bytes of mutable bookkeeping followed by
guest and host entry pointers. Membership in the current native cache map and
the reciprocal host entry marker are rechecked. Bookkeeping changes alone do
not manufacture a new translation identity. Historical schema-2 watchpoint
captures retain their original 32-byte evidence extent; that extra adjacent word
is not treated as part of a lifecycle record here.

Events distinguish `publication-callback`, initial `scan`, optional `seed` and
`lookup-revalidation` provenance. An on-demand lookup may discover a currently
valid entry without reviving any old token. It does not fabricate a publication
event with an earlier timestamp. Block-release notifications identify selected
tokens that were active when the observed release began. This is not a complete
inventory of every allocator operation in the process.

`LiveRegistry.lookup(guest_pc, map_kind)` and `token(token_id)` return explicit
invalid states for missing entries, changed identity, in-flight mutation or a
dead observer. The native cache's two map kinds are exposed as opaque 0/1 values.
`scan()` bootstraps already-existing entries; `close()` removes only this agent's
listeners and ADB forwarding. Always close the registry in `finally`.

## Interpreter transitions and limits

Absence from the JIT cache does **not** prove that guest code stopped executing.
After repeated code changes, the owned fixture continued to compute correctly
while its former JIT entry remained absent. A separate hardware-watchpoint trace
verified twelve interpreter accesses, six at each named ARM64 load/store site.
The observer correctly kept the old JIT tokens invalid. Do not turn a shared
interpreter helper address into a permanent guest-PC mapping.

The existing `live_jit.py` supplies qualified instruction-access observations;
this registry supplies entry lifetime observations. Neither grants an executable
address lease. The process can change immediately after a query. For a coherent
byte comparison use the separate stopped-process checkpoint, and use an explicit
owner protocol before changing or executing code. Arbitrary optimized interior
instruction attribution, generic execution breakpoints, pressure-induced eviction
coverage and every private cache mutation path remain unverified.

## Reproduction

```sh
python tests/device/check_jit_lifecycle.py --device DEVICE \
  --tracer /path/validated-htrace --cycles 15 --output /new/lifetime-test
python tests/device/check_jit_app_lifetime.py --device DEVICE \
  --package com.example.authorized --guest-library libengine.so \
  --guest-elf /path/matching-libengine.so --restart-target --output /new/app-test
```

The first test installs a disposable owned ARM64 app, warms the function, checks
neutral/hooked/restored computation, observes retirement/block release, rejects
old tokens and independently traces interpreter execution if JIT entries vanish.
It also rejects wrong translator identity, wrong hook bytes and wrong guest ELF.
The second explicitly restarts an installed app, tests wrong-image rejection,
live scanning, process exit, a new observer/process lifetime and the CLI, then
stops that app. It neither changes gameplay nor supplies engine object bindings.

Separate real-app acceptance covers Unreal (Hello Neighbor), IL2CPP (Archero) and
custom native (Another Eden). See [the matrix](COMPATIBILITY.md) for exact scope.
