# Documentation map

[First module](../README.md#build-your-first-module) · [App inputs](APP_RECORD.md) · [Run checks](VALIDATION.md)

[ARM64 guest runtime](ARM64_HOUDINI_FRAMEWORK.md) · [Compatibility matrix](COMPATIBILITY.md)

[Universal-template alignment and release scope](UNIVERSAL_ALIGNMENT.md)

[Unreal reflection, owned plugin reload and live JIT observations](ADVANCED_GUEST.md)

[Pinned JIT entry lifetimes, eviction observations and interpreter transitions](JIT_LIFETIME.md)

[Optional custom-native, IL2CPP and Unreal starters](../examples/README.md)

## How the template works

| Stage | Source | What happens |
| --- | --- | --- |
| Configure | [Configuration tool](../tools/configure-template.py) | Renames the module and writes app scope into the Java configuration and packaged metadata. |
| Select a process | [TemplateConfig](../app/src/main/java/com/template/lsposed/TemplateConfig.java) · [ModuleEntry](../app/src/main/java/com/template/lsposed/ModuleEntry.java) | Checks package and process before invoking the module's package callbacks. Those callbacks can repeat. |
| Load preferences | [Bootstrap](../app/src/main/java/com/template/lsposed/Bootstrap.java) · [FeatureRegistry](../app/src/main/java/com/template/lsposed/FeatureRegistry.java) | Registers controls, merges saved values and calls `onApplicationReady` once per process. |
| Display controls | [OverlayController](../app/src/main/java/com/template/lsposed/ui/OverlayController.java) · [OverlayFeatures](../app/src/main/java/com/template/lsposed/ui/OverlayFeatures.java) | Attaches to the resumed Activity. Live settings and visible controls survive separate lifetimes. |
| Report engine evidence | [EngineDetector](../app/src/main/java/com/template/lsposed/engine/EngineDetector.java) | Checks known library names on a background thread. Several engine families can be present. |
| Publish native settings | [NativeBridge](../app/src/main/java/com/template/lsposed/NativeBridge.java) · [JNI entry](../app/src/main/cpp/template_native.cpp) | Sends a coherent snapshot before native startup and publishes changed revisions afterward. |
| Manage native work | [Module groups](../app/src/main/cpp/module_features.cpp) · [Runtime](../app/src/main/cpp/feature_runtime.h) | A worker reconciles requested groups and dependencies. The stock group list is empty and starts no feature worker. |

The overlay, engine report and optional native startup proceed independently. Seeing the menu confirms that the Activity UI attached. Check **Status** and the actual feature outcome separately.

## Guides by task

| Question | Start here |
| --- | --- |
| Which files belong together? | [App APK, splits and optional dump](APP_RECORD.md) |
| How do I rename a module? | [Template tools](../tools/README.md#configure-a-module) |
| Where do I register and read a setting? | [Menu controls](MOD_MENU_STYLE.md) · [Java extension points](../app/src/main/java/com/template/lsposed/ModuleFeatures.java) |
| When is a component available and who cleans it up? | [Feature adapters](FEATURE_ADAPTERS.md) · [Native lifecycle](SHADOWHOOK_NOTES.md) |
| How does engine choice affect the design? | [Unreal](ENGINE_UNREAL.md) · [Unity IL2CPP](ENGINE_IL2CPP.md) · [Other engines](ENGINE_NATIVE_WORKFLOWS.md) |
| How do I verify the result? | [Test procedures](VALIDATION.md) · [Host and device tests](../tests/README.md) · [Optional instrumentation notes](FRIDA_EMULATOR_QUICKSTART.md) |
| Which file do I install? | [Shared signing](../SIGNING.md) · [Non-root bundle](LSPATCH_NONROOT.md) |
| How do I report a problem? | [Contributing](../CONTRIBUTING.md) · [Security](../SECURITY.md) |

## Version references

- [Version catalog](../gradle/libs.versions.toml) and [wrapper properties](../gradle/wrapper/gradle-wrapper.properties) specify the Android plugin, libraries and Gradle distribution.
- [App build](../app/build.gradle.kts) defines the Android API range, ABIs, module version, NDK and CMake. [CI](../.github/workflows/android.yml) lists the SDK packages installed for verification.
- [Module metadata](../app/src/main/resources/META-INF/xposed/module.prop) defines the loader API and module version. [Scope](../app/src/main/resources/META-INF/xposed/scope.list) and [entry point](../app/src/main/resources/META-INF/xposed/java_init.list) are packaged as resources.

Android API 28 is the module's minimum platform. The separate number 102 refers to the libxposed API. Neither number identifies the engine in the app.
