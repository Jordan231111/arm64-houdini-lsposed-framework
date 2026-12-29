# Regression and device checks

Tests, doubles, QA libraries and captures are outside the Android source sets. Nothing in this
directory is linked into the release module. No real game features are installed by these tests.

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

With the SDK, NDK, JDK and [signing profile](../SIGNING.md) configured, select the device explicitly.
The test builds a renamed module in a temporary directory, assembles a disposable host with the
actual DEX and native payload, verifies signing, then installs and removes only its own host.

```sh
python3 tests/device/check_guest.py --device DEVICE_SERIAL --runs 5 --output artifacts/guest.json
```

It checks debug and minified release, Java-only builds, a missing library, a library loaded
after startup, a direct-only observer request, concurrent startup and an offline debug symbol match. Results include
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
split, and an isolated configured module copy. By default, the guest adapter reports each
settings change and the host computation stays unchanged. Add `--java-only` for Java or
`--direct-arm` for the original direct ARM fixture. Run the same checker on any fixture.
On MuMu 15 pass `--ui32` to the checker if the system UI Automator process crashes at shutdown.
This changes the UI test client only. The guest app remains ARM64.
The fixture uses the delivery packager and checks its final embedded bytes. The UI checker reads
the visible settings after a cold restart using ordinary ADB. It also verifies live native settings,
dependency gating, the host computation, exact entry,
late registration, host removal of the bubble, activity recreation, rotation and resume.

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
