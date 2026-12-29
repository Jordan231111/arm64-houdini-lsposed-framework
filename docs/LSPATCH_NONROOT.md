# Non-root app bundles

[Documentation map](README.md) · [Verification](VALIDATION.md)

Use the same modern API-102 module for Vector 2.2 and JingMatrix LSPatch 1.2 build 487. The patcher
is pinned by SHA-256 in `tools/download-lspatch.sh`. Embedded mode needs no module manager or root
after installation. Android 9/API 28 is the minimum; target-app requirements still apply.

## Signing

For a menu-only test, see the [owned sample app](../tests/README.md#embedded-apk-integration).
For the app APK you're modding, collect the [input set](APP_RECORD.md) and put the SDK Build Tools
directory containing `aapt2`, `apksigner` and `zipalign` on your PATH.

Distributable bundles use the shared `jordan-modules` signing identity. [Signing configuration](../SIGNING.md)
The standalone module, embedded module and every patched split use that identity.

```sh
./gradlew :app:assembleRelease
python3 tools/package-lspatch.py \
  --module app/build/outputs/apk/release/app-release.apk \
  --output target-lspatched.apks --receipt artifacts/package-receipt.json \
  /absolute/original/base.apk /absolute/original/split_config.arm64_v8a.apk
```

Missing or partial signing configuration fails before an output is replaced.

### Service process compatibility

For an embedded ARM64 build, a trusted caller can supply
`--service-process-compat PACKAGE CODE SERVICE PROCESS` with the exact package, version
code, fully qualified service class and a private process name such as `:helper`.
This option requires one enabled, exported, isolated service with no existing process,
children or additional attributes. The helper runs separately with the app UID and
its permissions. The producer sets `exported=false` to restrict calls to the same UID.
It verifies the signed outer manifest and records its digest and service settings in
`service_process`. The embedded original stays byte-identical. Omit the option to keep
the default handling. Companion profiles cannot select this option.

## Input and output contracts

Use original unpatched base/splits from one package, versionCode and required device configuration.
The module's scope must include that target, and original base/splits must share one verified signer.
The tool rejects already-patched inputs, duplicate
splits, mixed versions/packages, signing mismatches and output paths that would overwrite inputs.
It normalizes filenames from manifest split identities and orders the base first.

The tool then:

1. Verifies modern metadata, the module's signer, and the configured keystore certificate.
2. Uses the integrity-pinned patcher, embedded module mode and the checked profile signature mode.
3. Checks that the exact package/version/split composition is preserved.
4. Aligns uncompressed native ZIP entries for 16 KiB pages when needed, re-signs with alignment
   preserved, and verifies every final signer and alignment.
5. Verifies the loader configuration and compares the embedded original and module against their
   input SHA-256 digests in the final base.
6. Checks the archive CRC and atomically replaces the requested bundle only after validation.

Passwords are passed through the environment to a short-lived Java launcher/signing tools, not
placed in the patcher's command line or generated source. Temporary staging inputs are deleted.
The optional receipt records original-base, module and bundle hashes, identities, signer, patcher and alignment.
It is staged before bundle publication and replaced atomically as a separate file. Consumers can
compare its bundle digest with the selected archive.

The `.apks` is an SAI ZIP bundle containing only the patched target base/splits. It is **not** a
bundletool APK set. Do not add the standalone module APK at archive top level; it is embedded
inside the target base. Install all required splits together using SAI, with SAI re-signing off.
No separate module installation is needed for embedded mode.

## Runtime verification

Package verification does not establish application compatibility. Verify the actual candidate:
cold startup, scoped Java/native loading, overlay controls, persisted values, background/resume,
rotation, runtime retirement and relevant feature behavior. Keep separate Vector injection out of
the same target during an embedded-module test.

ZIP alignment does not repair ELF segment alignment inside an old target library. Validate the
actual native libraries and intended Android page size as well. Updating the manager or standalone
module cannot replace an already embedded runtime; repatch from originals after changes.

Signature handling cannot satisfy arbitrary server-side attestation. This workflow provides a
reproducible, verified artifact, not a universal compatibility guarantee. See
[verification procedures](VALIDATION.md) and [upstream LSPatch](https://github.com/JingMatrix/LSPatch/releases/tag/v1.2).

## Declaring what the host needs

A menu, local preferences and native module code usually need no changes to the host manifest.
Package visibility, provider permissions and companion certificate metadata belong to the outer
APK. A correctly signed module alone cannot establish that those settings reached the host.

The configure tool updates the module ID, ordered target scope and both
[Java-only](../app/src/javaOnly/assets/packaging.json) and
[native](../app/src/native/assets/packaging.json) descriptors. Gradle selects exactly one as
`assets/packaging.json`. The ARM64 field describes the Workshop edition. Only direct ARM builds
additionally carry ARM32 libraries. A null library means that the corresponding library is optional.
Use a single target string or an ordered list matching the scope file.

```sh
python3 tools/configure-template.py --package org.example.module --name Example \
  --target org.example.host --native-lib example --host-library libexamplehost.so \
  --microg microg-sign-in-v1
```

Omit the two host options to preserve the current settings during a rename. Pass `none` explicitly
to clear either. The default is an empty requirements list. Choose a profile only when the
module already implements the corresponding runtime integration.

| Requirement | Checked host configuration |
| --- | --- |
| `microg-sign-in-v1` | Module-scoped provider and certificate |
| `microg-legacy-v1` | Companion-scoped package and certificate |
| `microg-credentials-v1` | Legacy fields and credential provider permission with normal platform signatures |
| `microg-play-games-v1` | Module-scoped Games and Identity flags, certificate and provider permission |

For a declared integration, add `--google-companion /absolute/companion.apk` to the packaging
command. The tool checks the companion package, signing pin and service declarations. It also
checks publisher identity, package visibility, profile fields and the exact final manifest bytes.
Install the verified companion separately. Run the relevant sign-in, cancel and retry flows on a
device. A CI packaging pass covers the owned host fixture and cannot prove a real account login.

## Publishing and caching

The Android workflow exercises an owned application and split on pushes and pull requests.
Push builds check both build modes and a pinned MicroG fixture. Pull requests use a disposable
identity in an isolated copy. The template itself has publishing disabled by default. In a
configured project set the repository variable `PUBLISH_MODULE=true` to publish the verified
native `app-release.apk` under `module-<full commit SHA>` on successful main pushes.
The release title uses the Android version. Existing releases are immutable.

Keep `WORKSHOP_VARIANTS` empty for private distribution. For a public edition, register its
package, release assets, publisher identity and supported profile in the
[Workshop catalog](https://github.com/Jordan231111/ae-patch-verifier/blob/main/docs/packaging.md)
before setting that variable to space-separated variant IDs. The publication job notifies
Workshop directly. Workshop checks the release and requirements independently. Unknown features
fail closed and the previous verified download stays available.

A new game, changed module bytes (including the descriptor), runtime, host adapter, signing
identity or companion compatibility revision invalidates the bundle. A compatible companion
refresh, UI edit or repeat download can reuse it. The packager signs independent splits
concurrently and stores completed APKs without recompressing them. Only the named stored
original can use linked ZIP entries. The local header, bounds, CRC and expected SHA-256
must all match.

## Sharing the validator

The template owns the parser, checkout verification and publication monitor. From a clean,
committed copy of this template, run `python3 tools/pin-workshop.py /path/to/game/tools --host --notify`
to pin a consumer to this revision. Omit `--host` for projects without local packaging.
Omit `--notify` for private distribution. Review the generated client and lock together.
Only checkout-selected code runs. Each tool is verified by SHA-256 before use, including
cached files. For offline use set `WORKSHOP_TOOLS_DIR` to a checkout of the locked tools.
The local cache lives under `~/.cache/lsposed-workshop/<revision>`.

A release notification waits for a permanent, verified file. The initial response can
queue work. The monitor follows that exact edition and request key for up to 30 minutes.
A failed job, changed request or timeout fails the notification and leaves the previous
download available. Rerun the notification after resolving the build failure.

## Commit-pinned APKs

Before publishing, the [release identity check](../.github/actions/verify-release/action.yml)
compares the signed APK with the checkout. It checks the Android package, version name and
code against the packaged LSPosed properties, matches the module entry and scope to
source, and requires the embedded Git revision to equal the build commit. A flavor can
supply the `metadata` directory while sharing scope files with the main source set.
A changed release tag alone does not establish the origin of an APK. Build from the
clean commit and keep previous releases immutable.
