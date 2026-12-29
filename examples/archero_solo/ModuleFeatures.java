package com.template.lsposed;
import android.content.Context;
import io.github.libxposed.api.XposedModule;

/** Optional Archero scalar-feature example. Apply only to a configured copy. */
public final class ModuleFeatures {
    private ModuleFeatures() {}
    public static void register() {
        FeatureRegistry.register(FeatureRegistry.Feature.bool("god", "Godmode", false));
        FeatureRegistry.register(FeatureRegistry.Feature.number("damage", "Damage", 1, 1, 10, 1));
        FeatureRegistry.register(FeatureRegistry.Feature.number("defense", "Defense", 1, 1, 10, 1));
        FeatureRegistry.register(FeatureRegistry.Feature.number("player_size", "Player size", 1, 1, 3, 0.5f));
    }
    public static void onPackageLoaded(XposedModule module, XposedModule.PackageLoadedParam param) {}
    public static void onApplicationReady(Context app) {}
}
