# Verification and troubleshooting

[Documentation map](README.md) · [Signing](../SIGNING.md) · [Device tests](../tests/README.md)

## Run from the repository root

The host suite needs Python 3.11+, JDK 21, Node.js and Clang++ with ASan and UBSan. No device or shared signing key is required for that suite.

```sh
python3 -m unittest discover -s tests -v
```

Run the Android checks with the shared signing profile configured. Each mode uses the same output filenames, so check the APKs before building the next mode.

```sh
set -e
for java_only in true false; do
  ./gradlew "-Ptemplate.javaOnly=$java_only" \
    :app:assembleDebug :app:assembleRelease :app:lintDebug :app:lintRelease
  python3 tests/device/check_module_apks.py --java-only "$java_only"
done
```

The [APK verifier](../tests/device/check_module_apks.py) checks both signers against the repository pin and compares packaged metadata with the source. Java-only APKs must contain no native libraries. The default guest APK carries one ARM64 library. For the direct ARM variant add `-Ptemplate.houdini=false` to the native build and `--direct-arm` to its check. That variant carries both ARM ABIs.

CI validates pull requests and ordinary main pushes in a copied workspace using a
temporary QA identity, preserving the checkout's production certificate pin.
Set `PUBLISH_MODULE=true` and configure the documented production signing secrets
only when signed APK publication is intended. That path still requires all signer,
source-revision and metadata checks; QA APKs never enter the publication job.

For native bridge checks, run the [owned guest tests](../tests/README.md#arm64-guest). See the [compatibility matrix](COMPATIBILITY.md) for scope and untested environments.

[JIT lifetime checks](JIT_LIFETIME.md) separately exercise cache entry retirement,
record reuse, interpreter transitions and observer/process exit. Engine tests
distinguish retained-VM scene unload, real shutdown/fresh-process initialization,
and owned plugin binary reload; one result cannot establish all three.

## Test a feature

| Step | Evidence to keep |
| --- | --- |
| Start with the feature off | Baseline screen, initial preference and expected app behavior |
| Enable it | Requested value, active status and the visible result |
| Repeat, change scenes and resume | No duplicate action or callback to a retired screen |
| Disable it | Original behavior returns and pending cleanup completes |
| Restart the process | Last successfully saved settings return |
| Simulate missing data or a failed save | Existing data stays intact and recovery can be retried |

Run host tests in the renamed copy as well. For shared settings include two processes writing different keys. Test rotation, text scaling, accessibility and input over an active app control. The [sample app](../tests/README.md#embedded-apk-integration) covers integration with the default menu. The separate [input test](../tests/README.md#isolated-menu-input) covers isolated windows.

For an embedded bundle, verify the module digest, split set, signer and receipt. ZIP alignment and ELF segment alignment are separate properties. Confirm 16 KiB page behavior on an appropriate device and execute ARM32 code on an ARM32-capable device before claiming coverage.

## Troubleshooting

| Symptom | First check |
| --- | --- |
| Gradle reports missing or mismatched credentials | Check the [shared profile](../SIGNING.md) and remove any partial signing environment. |
| No bubble in the app | Verify package, scope and process. Open the app after a cold restart. If hidden, tap the bubble's last position. |
| A menu tap also reaches the app | Try [isolated input](MOD_MENU_STYLE.md#input-routing) and repeat with the same control underneath. |
| A change disappears after restart | Check **Status** and `FeatureRegistry.hasSaveFailure()`. Preserve the existing settings file before repairing invalid JSON or reducing it below 64 KiB. Retry the save. |
| Several engine names appear | Compare ABI and evidence origin in the [app record](APP_RECORD.md). |
| Status says waiting or no adapters | Check the [group definitions and readiness events](FEATURE_ADAPTERS.md#readiness-and-ownership). The template starts with no app-specific groups. |
| An embedded app still runs an older module | Confirm its bundle receipt. Replacing the standalone module does not update an embedded copy. |
| A target exits before or after module startup | Compare an ordinary launch with a minimal scoped module, and inventory other automatic instrumentation targeting that process. Keep these results separate from native feature checks. Package hiding does not establish runtime-hook compatibility. |

## Measure performance

Use the same APK, device, loader, power conditions and repeated workload. Separate idle, screen transitions, steady interaction and settings changes. Compare disabled, enabled and restored behavior. Include a run without the module if available. Report sample duration, counts and frame or interaction latency distributions alongside CPU, allocations and disk activity. A host microbenchmark describes the isolated operation only.
