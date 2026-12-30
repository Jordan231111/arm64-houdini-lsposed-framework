package com.template.lsposed;
import android.content.Context;
import io.github.libxposed.api.XposedModule;
public final class ModuleFeatures {
    private ModuleFeatures() {}
    public static void register() {
        FeatureRegistry.register(FeatureRegistry.Feature.bool("unreal_validate", "Validate Unreal runtime", false));
    }
    public static void onPackageLoaded(XposedModule module,XposedModule.PackageLoadedParam param) {}
    public static void onApplicationReady(Context app) {}
}
