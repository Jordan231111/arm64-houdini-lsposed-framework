package com.template.lsposed;

import android.content.Context;
import io.github.libxposed.api.XposedModule;

/** Target-specific integration points. Package callbacks can repeat and must be idempotent. */
public final class ModuleFeatures {
    private ModuleFeatures() {}

    public static void register() {
        // Register target controls here. Persisted values are loaded after this method returns.
    }

    public static void onPackageLoaded(XposedModule module, XposedModule.PackageLoadedParam param) {
        // Install validated Java hooks that must precede Application.attach/providers here.
    }

    public static void onApplicationReady(Context app) {
        // Application context and persisted settings are available, before native installation.
    }
}
