package com.template.lsposed;

import java.util.Arrays;
import java.util.Collections;
import java.util.List;

/**
 * Change these constants first when creating a new module.
 *
 * <p>The helper script in {@code tools/configure-template.py} rewrites the package name,
 * app name, module metadata, and static scope files for you.</p>
 */
public final class TemplateConfig {
    private TemplateConfig() {}

    /** Packages where the module is allowed to run. Keep this tight for stability. */
    public static final String[] TARGET_PACKAGES = {
            "com.example.target"
    };

    /**
     * Optional allow-list of process suffixes to hook. Empty string = the main process
     * (bare package name). Example: {@code {"", ":game"}} hooks both {@code com.example.target}
     * and {@code com.example.target:game}. Use {@code {"*"}} to hook every process.
     */
    public static final String[] TARGET_PROCESS_SUFFIXES = {""};

    /**
     * Process suffixes that are never hooked, even if {@link #TARGET_PROCESS_SUFFIXES} matches.
     * Common auxiliary processes are excluded initially. Review both lists for the target,
     * including engines or services that legitimately run outside the main process.
     */
    public static final String[] SKIP_PROCESS_SUFFIXES = {
            ":push", ":pushservice", ":pushcore",
            ":remote", ":service", ":core",
            ":msfcore", ":msf", ":mini",
            ":crashpad_handler", ":crash_handler", ":bugly", ":sentry",
            ":gameservice", ":anticheat", ":ac",
            ":sandboxed_process*", ":isolated_process*",
            ":privilege", ":stub"
    };

    public static final String MENU_BUBBLE_TEXT = "Nyx";
    public static final String MENU_TITLE = "ARM64 Houdini";
    public static final String MENU_SUBTITLE = "By YourName";

    /** Shows the floating button and movable rectangular menu inside the target Activity. */
    public static final boolean ENABLE_OVERLAY = true;

    /** Use separate activity windows if the host also handles touches on the menu. */
    public static final boolean ISOLATE_OVERLAY_INPUT = false;

    /** Universal-template compatibility flag for native startup, including the guest backend. */
    public static final boolean ENABLE_NATIVE_SHADOWHOOK = BuildConfig.HAS_NATIVE_RUNTIME;

    /** Start the selected native runtime. Java-only packages never request a library. */
    public static final boolean ENABLE_NATIVE_RUNTIME = ENABLE_NATIVE_SHADOWHOOK;

    /** Opt in for an IL2CPP target. No metadata APIs run until managed initialization is observed. */
    public static final boolean ENABLE_IL2CPP_RUNTIME = false;
    public static final String IL2CPP_LIBRARY_NAME = "libil2cpp.so";

    /** Pulled from BuildConfig so release builds strip verbose logs automatically. */
    public static final boolean VERBOSE_LOGS = BuildConfig.VERBOSE_LOGS;

    /** Enable verbose ShadowHook logs only while debugging. */
    public static final boolean SHADOWHOOK_DEBUG_LOGS = VERBOSE_LOGS;

    /** Operation records are useful while developing native hooks. */
    public static final boolean SHADOWHOOK_RECORDS = VERBOSE_LOGS;

    /**
     * Logcat tag for module diagnostics.
     */
    public static final String LOG_TAG = "AppRuntime";

    /** Thread name used for deferred module initialization inside target processes. */
    public static final String WORKER_THREAD_NAME = "AppRuntimeWorker";

    /**
     * Name of the native library loaded by {@link NativeBridge}. The tooling script can rename
     * this plus the CMake target and {@code System.loadLibrary} call with {@code --native-lib}.
     */
    public static final String NATIVE_LIBRARY_NAME = "template_native";

    /** Best-effort runtime toggle state filename under the target app's files directory. */
    public static final String FEATURE_STATE_FILE_NAME = "." + BuildConfig.APPLICATION_ID + ".settings.json";

    public static boolean shouldHook(String packageName) {
        if (packageName == null) return false;
        for (String target : TARGET_PACKAGES) {
            if (packageName.equals(target)) return true;
        }
        return false;
    }

    /**
     * Process-level filter applied after {@link #shouldHook(String)}. The {@code processName}
     * argument is the value returned by {@code ModuleLoadedParam.getProcessName()}
     * (e.g. {@code "com.example.target"}, {@code "com.example.target:push"}).
     */
    public static boolean shouldHookProcess(String packageName, String processName) {
        if (!shouldHook(packageName) || processName == null || processName.isEmpty()) return false;
        String suffix = processSuffix(packageName, processName);

        List<String> skip = Arrays.asList(SKIP_PROCESS_SUFFIXES);
        for (String excluded : skip) {
            if (excluded == null) continue;
            if (excluded.endsWith("*") ? suffix.startsWith(excluded.substring(0, excluded.length() - 1))
                    : excluded.equals(suffix)) return false;
        }

        List<String> allow = TARGET_PROCESS_SUFFIXES == null
                ? Collections.emptyList()
                : Arrays.asList(TARGET_PROCESS_SUFFIXES);
        if (allow.isEmpty()) return suffix.isEmpty();
        if (allow.contains("*")) return true;
        return allow.contains(suffix);
    }

    private static String processSuffix(String packageName, String processName) {
        if (processName == null || processName.isEmpty()) return "";
        if (packageName == null) return processName;
        if (!processName.startsWith(packageName)) return processName;
        return processName.substring(packageName.length());
    }
}
