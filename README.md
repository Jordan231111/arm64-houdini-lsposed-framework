# LSPosed Universal Template

Build an Android module with a floating settings menu for an app you own or have permission to mod. The template handles package scope, saved preferences, Activity changes and optional native startup. Your module supplies the behavior behind each control.

[First module](#build-your-first-module) · [Add a setting](#add-a-setting) · [Unreal Engine](docs/ENGINE_UNREAL.md) · [All guides](docs/README.md)

## What you need

- **The app APK you're modding**, including its splits when present. A matching dump is optional. [Keep track of your inputs](docs/APP_RECORD.md).
- **Python 3.11+, JDK 21, Android SDK Platform 37 and Build Tools 37.0.0.** Set `ANDROID_HOME` or configure `sdk.dir` in `local.properties`. [Android SDK setup](https://developer.android.com/tools/sdkmanager)
- **The shared signing profile** for `jordan-modules`. Debug and release APKs use the same certificate. [Signing setup](SIGNING.md)

The module supports Android 9 (API 28) and later. For the menu and Java callbacks, start with the Java-only build. For C++, also install the NDK and CMake versions pinned in [app/build.gradle.kts](app/build.gradle.kts). The native build targets ARM64 and ARM32.

## Build your first module

Run these commands from a copy of the template, in the directory containing `gradlew`. Save any local changes first. The configuration command renames sources in place.

**1. Name the module and select the app.** `--package` identifies your new module. `--target` identifies the app where the menu should appear. They must differ. Repeat `--target` for additional apps.

```sh
python3 tools/configure-template.py \
  --package com.example.readertools --name "Reader Tools" \
  --target com.example.reader --author "Your Name"
```

The tool updates Java paths, Gradle, JNI names and module metadata together. Only the main process is selected by default. [Configuration options](tools/README.md#configure-a-module)

**2. Build the module.** Choose one command. Both write `app/build/outputs/apk/debug/app-debug.apk`.

```sh
# Java only
./gradlew -Ptemplate.javaOnly=true :app:assembleDebug

# Java and C++
./gradlew :app:assembleDebug
```

**3. Load it in the app.**

| Environment | Next step |
| --- | --- |
| Rooted, [Vector 2.2](https://github.com/JingMatrix/Vector) | Install the module APK. Enable the module for the app in Vector. Restart the app. |
| Non-root, LSPatch 1.2 | Follow the [bundle guide](docs/LSPATCH_NONROOT.md) with the original app APKs. Install the resulting bundle. |

**4. Check the result.** Open the app you're modding. Tap **Nyx**, change **Example multiplier**, close the panel, then reopen the app after a cold restart. The saved number should return. The example demonstrates persistence. It has no effect on the app until you connect it to behavior.

## Add a setting

In [ModuleFeatures.java](app/src/main/java/com/template/lsposed/ModuleFeatures.java), add this line inside `register()`. The link follows the Java package when you configure the template.

```java
FeatureRegistry.register(FeatureRegistry.Feature.choice(
        "text_scale", "Text scale", 1f, "x", 0.75f, 1f, 1.25f, 1.5f));
```

Rebuild and update the module or bundle. Tap the text scale label to pick a preset. Selecting **1.25x** publishes `1.25` to Java and native settings. The suffix is for display.

Read the setting when your own UI renders. This example returns the original scale when the module is disabled.

```java
public static float textScale() {
    return FeatureState.isEnabled() ? FeatureRegistry.getFloat("text_scale") : 1f;
}
```

[Switches, sliders and presets](docs/MOD_MENU_STYLE.md) · [Feature lifecycle](docs/FEATURE_ADAPTERS.md) · [Troubleshooting](docs/VALIDATION.md#troubleshooting)

## Where to go next

| Task | Guide |
| --- | --- |
| Understand startup and find the right source file | [Architecture and documentation map](docs/README.md) |
| Work with an Unreal app | [Unreal Engine 4 and 5](docs/ENGINE_UNREAL.md) |
| Work with Unity or another runtime | [IL2CPP](docs/ENGINE_IL2CPP.md) · [Engine overview](docs/ENGINE_NATIVE_WORKFLOWS.md) |
| Verify a build or try the optional sample app | [Validation](docs/VALIDATION.md) · [Test fixtures](tests/README.md) |
| Prepare a change | [Contributing](CONTRIBUTING.md) · [Security](SECURITY.md) |

The repository uses [CC BY-NC-ND 4.0](LICENSE). The license does not itself grant permission to distribute modified versions. See the [license terms](https://creativecommons.org/licenses/by-nc-nd/4.0/).

[Host requirements and Workshop publication](docs/LSPATCH_NONROOT.md#declaring-what-the-host-needs)
