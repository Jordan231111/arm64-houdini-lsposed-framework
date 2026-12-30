plugins {
    alias(libs.plugins.android.application)
}

val javaOnly = providers.gradleProperty("template.javaOnly").map { it.toBooleanStrict() }.orElse(false).get()

// A translated app can report aarch64 even when native linker instrumentation is unavailable.
val houdini = !javaOnly && providers.gradleProperty("template.houdini")
    .map { it.toBooleanStrict() }.orElse(true).get()

android {
    namespace = "com.template.lsposed"
    compileSdk = 37
    ndkVersion = "30.0.16248370"
    // The module is Java and JNI only. Avoid packaging Kotlin's runtime in an embedded APK.
    enableKotlin = false

    // Each build carries exactly one descriptor, including Java-only builds.
    sourceSets.getByName("main").assets.directories += if (javaOnly) "src/javaOnly/assets" else "src/native/assets"

    defaultConfig {
        applicationId = "com.template.lsposed"
        // Match Vector/LSPatch's Android 9 runtime floor; compileSdk is a build-time requirement.
        minSdk = 28
        targetSdk = 37
        versionCode = 2
        versionName = "0.2.0"

        buildConfigField("boolean", "HAS_NATIVE_RUNTIME", (!javaOnly).toString())
        buildConfigField("boolean", "HOUDINI", houdini.toString())
        if (!javaOnly) {
            ndk {
                abiFilters += if (houdini) listOf("arm64-v8a") else listOf("arm64-v8a", "armeabi-v7a")
            }
            externalNativeBuild {
                cmake {
                    arguments += listOf("-DANDROID_STL=c++_static", "-DTEMPLATE_HOUDINI=$houdini")
                    cppFlags += listOf("-std=c++20", "-fno-rtti", "-fexceptions", "-fvisibility=hidden")
                }
            }
        }
    }

    buildTypes {
        debug {
            isMinifyEnabled = false
            buildConfigField("boolean", "VERBOSE_LOGS", "true")
            if (!javaOnly) externalNativeBuild {
                cmake { arguments += "-DTEMPLATE_VERBOSE_LOGS=1" }
            }
        }
        release {
            isMinifyEnabled = true
            isShrinkResources = true
            proguardFiles(getDefaultProguardFile("proguard-android-optimize.txt"), "proguard-rules.pro")
            buildConfigField("boolean", "VERBOSE_LOGS", "false")
            if (!javaOnly) externalNativeBuild {
                cmake { arguments += "-DTEMPLATE_VERBOSE_LOGS=0" }
            }
        }
    }

    if (!javaOnly) externalNativeBuild {
        cmake {
            path = file("src/main/cpp/CMakeLists.txt")
            version = "4.4.5"
        }
    }

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }

    buildFeatures {
        prefab = !javaOnly && !houdini
        buildConfig = true
    }

    lint {
        // Lint also inspects the ARM filter in Java-only builds. The APK check enforces
        // the selected payload, including the complete absence of native code in that mode.
        disable += "ChromeOsAbiSupport"
    }

    packaging {
        resources {
            merges += "META-INF/xposed/*"
        }
        jniLibs {
            useLegacyPackaging = false
            pickFirsts += listOf("**/libshadowhook.so", "**/libshadowhook_nothing.so")
        }
    }
}

dependencies {
    // Vector 2.2 and LSPatch 1.2 provide libxposed API 102 at runtime. Keep the API out of the APK.
    compileOnly(libs.libxposed.api)
    compileOnly(libs.androidx.annotation)
    if (javaOnly || houdini) compileOnly(libs.shadowhook) else implementation(libs.shadowhook)
}
