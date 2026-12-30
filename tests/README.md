# Regression and device checks

Tests, doubles, QA libraries and captures are outside the Android source sets. Nothing in this
directory is linked into the release module. Real-application adapters remain explicitly optional
under `examples/`; the per-engine generic diagnostics invoke framework checks or owned functions.

[Documentation map](../docs/README.md) · [Signing](../SIGNING.md) · [Troubleshooting](../docs/VALIDATION.md#troubleshooting)

## Host contracts

Run `python3 -m unittest discover -s tests -v` from the repository root with Python 3.11+,
JDK 21, Node.js and Clang++ with AddressSanitizer/UndefinedBehaviorSanitizer. No emulator or Frida
server is needed. Run discovery inside a configured copy to exercise its renamed sources.
You can also set `TEMPLATE_TEST_ROOT` to the absolute path of that copy when running this checkout's tests.

The tests compile production Java implementations against small framework doubles and the actual
C++ IL2CPP core against an opaque synthetic runtime. Scanner function bodies are extracted
verbatim for portable sanitizer checks. Other checks exercise public configure/ELF/packaging
commands, preset values, settings contention, mixed engine evidence, deferred cleanup, documentation examples and links.
Verify device compatibility separately on Android.

The following commands build the default ARM64 guest variant, run lint and verify both APKs.

```sh
./gradlew :app:assembleDebug :app:assembleRelease :app:lintDebug :app:lintRelease
python3 tests/device/check_module_apks.py --java-only false
```

Builds use the shared identity in [SIGNING.md](../SIGNING.md).

## ARM64 guest

For retained Unity engine epochs, build a disposable module with an explicit QA identity and run
the actual unload/resume driver. It stops feature/managed work before requesting unload, then
waits for new readiness and tests expired bindings. The target must support this lifecycle.

```sh
python tests/device/build_guest_lifecycle_fixture.py --package com.example.authorized \
  --qa-signing /path/to/qa-signing.json --output /new/lifecycle-fixture
python tests/device/check_guest_lifecycle.py --device DEVICE_SERIAL \
  --fixture /new/lifecycle-fixture/fixture.json --output artifacts/lifecycle.json --restart-target
```

Only the generated copy's signing pin is changed. The driver cleans its module and uniquely
named files. An app process restart is a failed in-process lifecycle test, not a successful rebind.
The driver handles uniquely named foreground requests by bringing the same Activity task forward;
the fixture does not race that handoff with a manual resume. It observes the original PID/start
identity for another 30 seconds after the native result (`--observe-seconds`), so a delayed exit
cannot masquerade as success. Same-named forked helper processes do not count as a restart.
Add `--observer-failure` to the builder for a separate fault-injection module: its ready callback
holds a real managed scope/root and throws. It verifies that exception cleanup retains the shutdown
guard, blocks premature restart, drains on retry and can arm a new binding. The same device driver
runs it and performs the post-result stability observation.

The RELRO pointer-hook fixture verifies imported-symbol lookup, warmed pointer dispatch,
call-original, duplicate-owner rejection and restoration:

```sh
python tests/device/run_guest_probe.py --device DEVICE_SERIAL \
  --source tests/device/guest_pointer_probe.cpp --extra-source app/src/main/cpp/native_utils.cpp \
  --extra-source app/src/main/cpp/guest_hook.cpp --output artifacts/pointer-hooks.json
```

After [building the external provider](../docs/ADVANCED_GUEST.md#build-and-reproduce), use
`tests/device/check_guest_trace.py --mode warm` or `--mode cold` with `--device`, `--tracer` and a
new `--output` directory. It requires every independently named instruction, validates cleanup,
and removes the owned app. Cold mode gates the first call until attachment and requires all four
expected events plus the counter result; a missed access cannot pass using a later unrelated read.
`--mode cold-integer` requires all 16 events at eight named integer load/store locations and final
counter 15. It exercises 8/16/32/64-bit base-plus-zero addressing on the pinned interpreter.
`--mode cold-integer-offset` places that region four bytes into an aligned hardware window,
including an unaligned 64-bit operand spanning two slots. Both modes require each named instruction
exactly twice, with no lost or duplicated observations.

For the separate quiescent checker, build its ordinary and test-only watchdog variants, then run
the owned fixture. The fault-injection binary intentionally waits past the watchdog deadline;
keep it separate from the ordinary helper.

```sh
python tools/build_snapshot.py --ndk /path/to/ndk --output /new/checkpoint
python tools/build_snapshot.py --ndk /path/to/ndk --test-hold-ms 2500 --output /new/watchdog-test
python tests/device/check_snapshot.py --device DEVICE --tracer /path/htrace \
  --helper /new/checkpoint/verify_snapshot --watchdog-helper /new/watchdog-test/verify_snapshot \
  --output /new/checkpoint-test
```

It tests byte mismatches, malformed input, preserving an existing stop, watchdog expiry, verifier
death, resumed counter progress and stale process identity. The helper accepts Android application
UIDs only and needs kernel pidfd support. It never writes target memory or ships in the APK.

Stress watchpoint cleanup separately with `tests/device/check_trace_cleanup.py --device DEVICE
--tracer /path/htrace --output /new/cleanup-test`. It exercises eight hit limits, four deadlines
and four cancellations on one continuously executing guest, requiring the intended termination
path, waited stop, restored registers, empty pending hardware-signal queue, unchanged thread
identity and continued counter progress. The wrapper refuses providers lacking cleanup protocol 2.

The [advanced capability guide](../docs/ADVANCED_GUEST.md) defines separate Unreal, owned-reload
and JIT acceptance scopes. Reproduce the reload test with a disposable ARM64 host:

```sh
python tests/device/run_guest_probe.py --device DEVICE_SERIAL \
  --source tests/device/guest_reload_probe.cpp --extra-source app/src/main/cpp/native_utils.cpp \
  --extra-source app/src/main/cpp/guest_hook.cpp --plugin-source tests/device/reload_target.cpp \
  --output artifacts/reload.json
```

For live JIT collection, retain the owned fixture while collecting and uninstall its recorded
unique package afterward. Use the **fresh** PID, worker TID, counter and guest base from its result:

```sh
python tests/device/run_guest_probe.py --device DEVICE_SERIAL \
  --source tests/device/guest_trace_probe.cpp --keep-installed --extract-libraries \
  --output artifacts/trace.json
```

The warm worker runs for 180 seconds. The fixture provides named load/store instructions, including
an adjacent pair now covered by PC-marker evidence. Capturing an access still does not guarantee
guest attribution. The wrapper's negative
checks cover changed instruction bytes, wrong trap PCs, unresolved provider results and missing
process identities. A historical record is not valid for a later process or cache lifetime.

For actual Unreal reflection use the [optional acceptance adapter](../examples/hello_neighbor/README.md).
Generic `--family unreal` probes only establish guest-container/owned-hook behavior; their result
explicitly says `engineObjectAccessTested: false`.

With the SDK, NDK, JDK and [signing profile](../SIGNING.md) configured, select the device explicitly.
The test builds a renamed module in a temporary directory, assembles a disposable host with the
actual DEX and native payload, verifies signing, then installs and removes only its own host.

```sh
python3 tests/device/check_guest.py --device DEVICE_SERIAL --runs 5 --output artifacts/guest.json
```

It checks debug and minified release, Java-only builds, a missing library, a library loaded
after startup, an enabled observer waiting for an absent engine, concurrent startup and an offline debug symbol match. The late-load case also checks real guest export lookup, reads, data writes/restoration, rejection of code writes, pattern scans and compiler-relaxed string references. Results include
per-process installation time, Android launch time and proportional set size. For API 102 loader
coverage use the [embedded test](#embedded-apk-integration).

On Windows run with UTF-8 enabled (`$env:PYTHONUTF8 = "1"`). Add the matching Clang ASan runtime
DLL directory to PATH for host tests. Put Git Bash on PATH for embedded builds. Quote dotted
Gradle properties when using PowerShell. Use the SDK platform-tools directory first for ADB.

## Isolated menu input

Use a dedicated Android device or emulator with API 29 or later and enough landscape space for the panel. The test builds a unique standalone host with the shared signer and the real menu classes. It enables isolated windows only in its temporary copy, installs the host, checks input and removes the host afterward. It does not need a separate app APK or a module loader.

```sh
python3 tests/device/check_overlay_input.py --device DEVICE_SERIAL
```

The host counts touch events before child dispatch. Menu interactions must leave that count at zero, and an outside tap must raise it to one. Checks include numeric presets, drag, hide and reopen, Activity replacement and window cleanup. The test uses the platform window inspector. The module itself still targets Android 9 and later.

## Owned native fixtures

These probes exercise the upstream direct ARM backend. Build with `-Ptemplate.houdini=false`
and pass `--direct-arm` to the native APK verifier.

With an explicitly selected device and the repository's NDK/ShadowHook dependencies installed:

```sh
python3 tests/device/audit_native.py --device DEVICE_SERIAL --delay 210 \
  --output artifacts/native-delay.json
python3 tests/device/audit_native.py --device DEVICE_SERIAL --il2cpp-observer \
  --output artifacts/observer.json
```

The first executable loads an owned library, resolves exports, performs 100 shared proxy calls,
unhooks and verifies restoration/retirement. The second exports an opaque synthetic IL2CPP API
and tests the production observer's readiness gate and two shutdown/restart lifetimes. Both use
unique device directories and remove them afterward. `--abi armeabi-v7a` requires a device that
can execute 32-bit ARM binaries; an ARM64-only emulator cannot establish that coverage.

## Live IL2CPP compatibility

Start an owned/authorized test application with a matching Frida server, then run:

```sh
python3 tests/device/audit_il2cpp.py --device DEVICE_SERIAL --package com.example.target \
  --bridge /absolute/path/frida-il2cpp-bridge/dist/index.js \
  --output artifacts/il2cpp-runtime.json
```

The external C++ library compiles the production core unchanged. It tests framework-only primitive
and reference invocations, exact Int64 handling, caught managed exceptions, readonly preservation
and delegate-based address calibration. It installs no gameplay hooks and launches/stops no app.
`--bind-only` checks exported API binding. The runner needs root to stage/remove its uniquely named
library in the target's code cache. It unloads the QA library before detaching. Keep the target's
lifetime stable during instrumentation; a debugger is not a crash isolation boundary.

## Embedded APK integration

This optional sample is a small Android app for exercising the default decor menu. It signs the sample and module with the shared identity and needs a new output directory per run. The builder creates artifacts only. Installing and running the checker are separate steps. Use ordinary Python with assertions enabled.

```sh
python3 tests/device/build_embedded_fixture.py --output artifacts/owned-qa
# Install every APK inside artifacts/owned-qa/fixture.apks together with SAI, or extract and use adb install-multiple.
python3 tests/device/check_embedded_fixture.py --device DEVICE_SERIAL \
  --fixture artifacts/owned-qa/fixture.json
```

The builder creates a random package identity, an owned ARM64 native/Java host plus a configuration
split, and an isolated configured module copy. By default, the guest adapter hooks the owned host function; settings change its actual result
and prerequisite removal restores the original. Add `--java-only` for Java or
`--direct-arm` for the original direct ARM fixture. Run the same checker on any fixture.
On MuMu 15 pass `--ui32` to the checker if the system UI Automator process crashes at shutdown.
This changes the UI test client only. The guest app remains ARM64.
The fixture uses the delivery packager and checks its final embedded bytes. The UI checker reads
the visible settings after a cold restart using ordinary ADB. It also verifies live native settings,
dependency gating, the host computation, exact entry,
late registration, host removal of the bubble, activity recreation, rotation and resume.

## Guest hook and engine acceptance

The standalone probe builds a uniquely named ARM64 app with a temporary QA signer and removes
only that app. It retains the tested APK, unstripped library and JSON next to `--output`.
It does not change the module's signing profile or production certificate pin.

```sh
python3 tests/device/run_guest_probe.py --device DEVICE_SERIAL \
  --source tests/device/guest_hook_probe.cpp \
  --extra-source app/src/main/cpp/native_utils.cpp \
  --extra-source app/src/main/cpp/guest_hook.cpp --output artifacts/guest-hooks.json
```

The 22 checks cover warmed entries, short adjacent functions, ADR/ADRP, branches, integer
literal loads, scratch-register preservation, call-original, rejected encodings, duplicate
ownership, 40,000 concurrent proxy calls and 100 restore/reinstall cycles. Timing is a single
100,000-call sample of an instrumented proxy, not a game-performance comparison.

For a separate authorized engine app, the builder uses the configured signing profile and
produces a disposable module. The checker requires rooted Vector with its CLI, restarts the
selected target, collects the native result, disables/uninstalls the diagnostic module and
stops the target. It leaves the target installed. It does not enroll any other package.

```sh
python3 tests/device/build_guest_engine_fixture.py --package com.example.unrealapp \
  --family unreal --engine-library libUE4.so --output artifacts/unreal-probe
python3 tests/device/check_guest_engine.py --device DEVICE_SERIAL \
  --fixture artifacts/unreal-probe/fixture.json --output artifacts/unreal-result.json --restart-target
```

This verifies the real guest engine image plus hooks on our own functions within its process;
it does not exercise Unreal object access or gameplay. For real IL2CPP framework calls, build
with `--family il2cpp --managed --engine-library libil2cpp.so`. That path waits for observed
managed readiness, then checks primitive/string/Int64 invocation, exception handling and
method-pointer calibration. Neither maintained route needs Frida.

Keep engine-family results separate in the [matrix](../docs/COMPATIBILITY.md). The optional
[application example](../examples/README.md) is an additional gameplay acceptance case, not
part of the shipped module or a substitute for the generic native/Unreal checks.

For real engine shutdown, build a unique QA module with
`build_guest_lifecycle_fixture.py --package PACKAGE --qa-signing /path/qa.json
--shutdown --output /new/fixture`, then run `check_guest_shutdown.py --device DEVICE
--fixture /new/fixture/fixture.json --restart-target --cycles 3 --output /new/result.json`.
The generic fixture requests the Unity-owning Activity's normal teardown. It never
directly calls `il2cpp_shutdown`. A managed call/root stays active for 120 ms after
the real retirement callback; the production barrier must wait, reject late
admission and drain roots. Each cycle must exit and the next must initialize in
a new process. This is separate from retained-VM scene unload/resume and from
arbitrary in-process engine binary replacement.

External JIT entry lifetime and real-app restart tests are documented in
[JIT_LIFETIME.md](../docs/JIT_LIFETIME.md). They do not add Frida to any shipped APK.

The native feature suite covers failed installation/removal, dependency resource retention,
retirement, rapid coalesced updates and graphs spanning several atomic gate words.
The IL2CPP fixture also checks that metadata failure removes the temporary invocation probe
and that readiness/retirement callbacks fire for the expected lifetimes.

To check a long menu, register enough features to fill several screens. Scroll midway down
the list and resize the window until the column count changes. The first visible feature
should stay in the first row. Increase the system text size, then hide and reopen the menu
and check that the same controls and values are visible.

Uninstall the generated host when finished and remove its ignored build directory. Never install
an unconfigured template over an unrelated module that happens to use the same package name.
See [verification procedures](../docs/VALIDATION.md) for coverage and limitations.
