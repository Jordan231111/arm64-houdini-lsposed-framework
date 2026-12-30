# Shared Android signing

[First module](README.md#build-your-first-module) · [Verification](docs/VALIDATION.md)

Debug, release, Java-only, native and sample APKs use **`jordan-modules`**. The [certificate pin](gradle/signing-certificate.sha256) identifies the signer. The private key stays outside Git. Missing or inconsistent credentials stop the build.

## Local setup

Use the existing profile at `~/.android/signing/jordan-modules.json`, or set `ANDROID_SIGNING_PROFILE` to its absolute path. The default location of the PKCS12 keystore is `~/.android/signing/jordan-modules.p12`. The profile may point elsewhere on another machine.

This profile uses example paths and the repository’s public certificate digest.

```json
{
  "schema": 1,
  "storeType": "PKCS12",
  "keystore": "/absolute/private/jordan-modules.p12",
  "passwordFile": "/absolute/private/jordan-modules.password",
  "alias": "jordan-modules",
  "certificateSha256": "5486b776291d98b9bc5a70586b9af89afce8674fd462889238c0ebd99786a1c1"
}
```

The profile uses one password for the store and key. The password file contains a single line and preserves spaces. An alternative is the complete environment below. Providing just part of it prevents profile fallback.

| Value | Local environment | GitHub Actions on a main push |
| --- | --- | --- |
| Key material | `TEMPLATE_KS_PATH` (absolute path) | Secret `TEMPLATE_KS_BASE64` |
| Store password | `TEMPLATE_KS_PASS` | Secret with the same name |
| Alias | `TEMPLATE_KEY_ALIAS` | Secret with the same name |
| Key password | `TEMPLATE_KEY_PASS` | Secret with the same name |
| Certificate digest | `TEMPLATE_CERT_SHA256` | Repository variable with the same name |

## Verify

```sh
./gradlew verifySharedAndroidSigning
./gradlew :app:assembleDebug :app:assembleRelease
python3 tests/device/check_module_apks.py --java-only false
```

For Java-only builds use `-Ptemplate.javaOnly=true` and check with `--java-only true`. The [Gradle verifier](gradle/shared-signing.gradle) checks the private key entry, digest and certificate validity, including on cached builds. The APK check reads the finished files.

## CI and tests

[Pull requests](.github/workflows/android.yml) run host checks without the shared key. On pushes to main, CI stages the verified key, builds and checks both modes, then removes the staged file. There is no temporary APK signer. Isolated signing unit tests create short-lived certificates to verify rejection and cache behavior. They produce no installable app.

For permission to distribute a modified build, see the [license](LICENSE).
