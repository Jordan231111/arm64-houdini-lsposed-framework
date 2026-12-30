# Optional instrumentation on a test device

[Documentation map](README.md) · [Verification](VALIDATION.md)

This guide is for a separate diagnostic session on an authorized app. Ordinary module builds,
the menu and the local [app record](APP_RECORD.md) work without a running instrumentation service.

Use compatible Frida host, device runtime and Java bridge versions for the test process. The agent uses the Frida 17 module-instance API.

Discover the device instead of retaining a previous emulator port:

```sh
adb devices -l
frida --version
# Select that device explicitly for all following commands.
frida-ps -D DEVICE_SERIAL -a
```

On macOS, `"/Applications/MuMuPlayer Pro.app/Contents/MacOS/mumutool" info 0` also reports the
current ADB port of MuMu instance 0.

Match the server's architecture to the actual process/device. Native template helpers support
ARM/ARM64. Root/writable-system remounts are not required simply to read metadata through an
already configured test server. Do not change root-manager or SELinux settings as a routine step.

## One maintained agent

```sh
frida -D DEVICE_SERIAL -N com.example.target -l scripts/frida/android_recon.js
# Or attach by a confirmed PID:
frida -D DEVICE_SERIAL -p PID -l scripts/frida/android_recon.js
```

`-N` selects an application identifier; `-n` selects a process name and may not equal the package.
The agent is read-only by default and installs no Activity or Runtime.loadLibrary hooks.
In the Frida REPL:

```javascript
recon.modules()
recon.exports('libtarget.so')
recon.classes('YourNamespace|YourClass', 100)
recon.watchLoads()             // optional loader observation
recon.stopWatchingLoads()
```

RPC equivalents are `modules`, `exports`, `classes`, `watchloads`, `stopwatchingloads`.
A custom Python/Gadget agent must bundle `frida-java-bridge` for Java queries; the Frida CLI
supplies it. Native reconnaissance remains usable without Java. Class query output is bounded.

Export queries use module instances. [Frida JavaScript API](https://frida.re/docs/javascript-api/)

## Keep observations separate from release behavior

Record process/ABI, library identity, actual call signature, readiness and lifetime before making
an implementation. Use metadata and bounded native analysis together. A successful attachment,
non-null function pointer or completed network callback does not establish feature correctness.

External C++ helper validation lives under `tests/device/`, never in the APK. It runs framework-only
operations and preserves target settings. Its QA library uses the platform loader/export lookup;
record instrumentation failures separately from production-helper results. See
[validation](VALIDATION.md). No game purchases, reward grants or gameplay methods are part of the
runtime compatibility probe.
