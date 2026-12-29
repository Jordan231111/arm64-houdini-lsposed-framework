package com.template.lsposed;

import android.content.Context;
import android.util.Log;

import com.bytedance.shadowhook.ShadowHook;

import java.util.Locale;

/**
 * Shared entry for the ARM64 guest and the universal template native runtime.
 *
 * <p>All public methods catch failures and return status text/codes instead of crashing the target app.
 * Keep that pattern in your own module: hooks should fail closed and leave the original app behavior intact.</p>
 */
public final class NativeBridge {
    private static boolean libraryLoadTried;
    private static volatile boolean libraryLoaded;
    private static volatile String loadStatus = "Native helpers have not started";
    private static boolean shadowHookInitTried;
    private static int shadowHookErrno = Integer.MIN_VALUE;
    private static final Object SETTINGS_LOCK = new Object();
    private static volatile long publishedRevision = -1;

    private NativeBridge() {}

    public static synchronized boolean isArmProcess() {
        // This hint is used only by the direct ARM build. A bridge can report aarch64 too.
        String arch = System.getProperty("os.arch", "").toLowerCase(Locale.US);
        return arch.equals("aarch64") || arch.startsWith("arm") || arch.contains("arm64");
    }

    public static synchronized int initShadowHook() {
        if (!BuildConfig.HAS_NATIVE_RUNTIME || BuildConfig.HOUDINI) return -10;
        if (shadowHookInitTried) return shadowHookErrno;
        shadowHookInitTried = true;
        try {
            shadowHookErrno = ShadowHook.init(new ShadowHook.ConfigBuilder()
                    .setMode(ShadowHook.Mode.SHARED)
                    .setDebuggable(TemplateConfig.SHADOWHOOK_DEBUG_LOGS)
                    .setRecordable(TemplateConfig.SHADOWHOOK_RECORDS)
                    .setDisable(false)
                    .build());
            if (shadowHookErrno == 0) {
                if (TemplateConfig.VERBOSE_LOGS) {
                    Log.i(TemplateConfig.LOG_TAG, "ShadowHook ready: version=" + ShadowHook.getVersion()
                            + ", arch=" + ShadowHook.getArch());
                }
            } else if (TemplateConfig.VERBOSE_LOGS) {
                Log.w(TemplateConfig.LOG_TAG, "ShadowHook init failed: " + shadowHookErrno
                        + " / " + ShadowHook.toErrmsg(shadowHookErrno));
            }
        } catch (Throwable t) {
            shadowHookErrno = -1;
            if (TemplateConfig.VERBOSE_LOGS) Log.e(TemplateConfig.LOG_TAG, "ShadowHook init exception", t);
        }
        return shadowHookErrno;
    }

    public static synchronized boolean loadTemplateNative() {
        if (!BuildConfig.HAS_NATIVE_RUNTIME) return false;
        if (libraryLoadTried) return libraryLoaded;
        if (!BuildConfig.HOUDINI && (!isArmProcess() || initShadowHook() != 0)) return false;
        libraryLoadTried = true;
        loadStatus = "Loading native library";
        try {
            System.loadLibrary(TemplateConfig.NATIVE_LIBRARY_NAME);
            libraryLoaded = true;
            if (TemplateConfig.VERBOSE_LOGS) {
                Log.i(TemplateConfig.LOG_TAG, "Loaded lib" + TemplateConfig.NATIVE_LIBRARY_NAME + ".so");
            }
        } catch (Throwable t) {
            loadStatus = "Native library unavailable (" + t.getClass().getSimpleName() + ")";
            if (TemplateConfig.VERBOSE_LOGS) {
                Log.e(TemplateConfig.LOG_TAG, "Could not load lib" + TemplateConfig.NATIVE_LIBRARY_NAME + ".so", t);
            }
        }
        return libraryLoaded;
    }

    public static int installNativeHooks(Context context, String packageName) {
        FeatureState.bumpNativeInstallAttempts();
        if (!TemplateConfig.ENABLE_NATIVE_RUNTIME) return -10;
        if (context == null || !TemplateConfig.shouldHook(packageName)
                || !packageName.equals(context.getPackageName())) return -14;
        if (BuildConfig.HOUDINI) {
            if (TemplateConfig.ENABLE_IL2CPP_RUNTIME) {
                FeatureState.setLastMessage("IL2CPP observer requires the direct ARM build");
                return -20;
            }
        } else {
            if (!isArmProcess()) {
                FeatureState.setLastMessage("Native hooks skipped: ShadowHook supports arm/arm64 only");
                return -11;
            }
            int init = initShadowHook();
            if (init != 0) {
                FeatureState.setLastMessage("ShadowHook init failed: " + init);
                return init;
            }
        }
        if (!loadTemplateNative()) {
            FeatureState.setLastMessage("Native library load failed");
            return -12;
        }
        try {
            if (!publishSettings(false)) return -22;
            var info = context.getApplicationInfo();
            String dataDir = info == null ? "" : info.dataDir;
            int result = nativeInstallHooks(packageName, dataDir,
                    TemplateConfig.ENABLE_IL2CPP_RUNTIME, TemplateConfig.IL2CPP_LIBRARY_NAME);
            FeatureState.setLastMessage(result == 0 ? "Native startup accepted; see Status for readiness"
                    : "Native install returned " + result);
            return result;
        } catch (Throwable t) {
            if (TemplateConfig.VERBOSE_LOGS) Log.e(TemplateConfig.LOG_TAG, "nativeInstallHooks failed", t);
            FeatureState.setLastMessage("nativeInstallHooks exception: " + t.getClass().getSimpleName());
            return -13;
        }
    }

    public static String getNativeRecords() {
        try {
            if (!BuildConfig.HAS_NATIVE_RUNTIME) return "Java-only module";
            if (!libraryLoaded) return loadStatus;
            String records = nativeGetRecords();
            return records == null || records.isEmpty() ? "No native records yet" : records;
        } catch (Throwable t) {
            return "Records unavailable: " + t.getMessage();
        }
    }

    public static boolean updateSettings() {
        return publishSettings(true);
    }

    static void updateSettingsIfChanged() {
        publishSettings(false);
    }

    private static boolean publishSettings(boolean force) {
        if (!libraryLoaded) return false;
        try {
            FeatureRegistry.NativeSnapshot snapshot = force ? FeatureRegistry.nativeSnapshot()
                    : FeatureRegistry.nativeSnapshotSince(publishedRevision);
            if (snapshot == null) return true;
            synchronized (SETTINGS_LOCK) {
                // Another caller may have published a newer snapshot while this one was waiting.
                if (snapshot.revision < publishedRevision || (!force && snapshot.revision == publishedRevision)) return true;
                if (!nativeUpdateSettings(snapshot.enabled, snapshot.keys, snapshot.values))
                    throw new IllegalStateException("Native settings rejected");
                publishedRevision = snapshot.revision;
                return true;
            }
        } catch (Throwable failure) {
            FeatureState.setLastMessage("Native settings failed: " + failure.getClass().getSimpleName());
            if (TemplateConfig.VERBOSE_LOGS) Log.e(TemplateConfig.LOG_TAG, "Native settings failed", failure);
            return false;
        }
    }

    // Registered in C++ via JNI_OnLoad / RegisterNatives. Do not rename without updating the
    // method table in app/src/main/cpp/template_native.cpp.
    private static native int nativeInstallHooks(String packageName, String dataDir,
                                                boolean il2cppEnabled, String il2cppLibrary);
    private static native String nativeGetRecords();
    private static native boolean nativeUpdateSettings(boolean enabled, String[] keys, double[] values);
}
