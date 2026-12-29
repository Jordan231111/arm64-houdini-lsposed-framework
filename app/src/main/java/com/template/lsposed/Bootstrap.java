package com.template.lsposed;

import android.content.Context;
import android.os.Handler;
import android.os.Looper;
import android.util.Log;

import com.template.lsposed.engine.EngineDetector;
import com.template.lsposed.ui.OverlayController;

/**
 * Framework-neutral initialization called by the API-102 {@link ModuleEntry} once per process.
 *
 * <p>A static guard makes it idempotent. It initializes the feature registry, detects the engine,
 * wires the native-hook toggle listener, starts native hooks if enabled, and attaches the overlay
 * once the target's {@link Context} is available.</p>
 */
public final class Bootstrap {
    private static final int ENGINE_DETECTION_RETRIES = 3;
    private static final long ENGINE_DETECTION_RETRY_MS = 1_000L;
    private static volatile boolean started;
    private static volatile boolean nativeStarted;

    private Bootstrap() {}

    public static synchronized void start(Context context) {
        if (started || context == null) return;
        started = true;
        final Context app = context.getApplicationContext() != null
                ? context.getApplicationContext() : context;

        FeatureRegistry.initialize(app);
        try {
            ModuleFeatures.onApplicationReady(app);
        } catch (Throwable failure) {
            FeatureState.setLastMessage("Application adapter failed: " + failure.getClass().getSimpleName());
            if (TemplateConfig.VERBOSE_LOGS) Log.e(TemplateConfig.LOG_TAG, "Application adapter failed", failure);
        }

        // Mirror the enable/native toggles into the native worker so users can flip them live.
        FeatureRegistry.addListener(key -> {
            if (FeatureRegistry.KEY_ENABLED.equals(key) || FeatureRegistry.KEY_NATIVE_HOOKS.equals(key)) {
                maybeStartNative(app);
            }
            NativeBridge.updateSettingsIfChanged();
        });

        maybeStartNative(app);

        if (TemplateConfig.ENABLE_OVERLAY) {
            // Application.attach normally runs on the main thread. Register lifecycle callbacks
            // synchronously there so the first Activity.onResume cannot race ahead of us.
            if (Looper.myLooper() == Looper.getMainLooper()) {
                OverlayController.attach(app);
            } else {
                new Handler(Looper.getMainLooper()).post(() -> OverlayController.attach(app));
            }
        }
        Thread detector = new Thread(() -> detectEngine(app), "TemplateEngineScan");
        detector.setDaemon(true);
        detector.start();
    }

    private static void detectEngine(Context app) {
        EngineDetector.Session session = new EngineDetector.Session();
        try {
            for (int attempt = 0; ; attempt++) {
                EngineDetector.Detection result = session.inspect(app);
                FeatureState.setEngineLabel(result.label());
                boolean retry = !result.archivesComplete || result.engine == EngineDetector.Engine.NATIVE
                        || result.engine == EngineDetector.Engine.UNKNOWN;
                if (!retry || attempt == ENGINE_DETECTION_RETRIES) {
                    if (TemplateConfig.VERBOSE_LOGS) {
                        Log.i(TemplateConfig.LOG_TAG, "Engine=" + result.label() + " packaged="
                                + result.packagedByAbi + " mapped=" + result.mapped);
                    }
                    return;
                }
                Thread.sleep(ENGINE_DETECTION_RETRY_MS);
            }
        } catch (InterruptedException interrupted) {
            Thread.currentThread().interrupt();
        } catch (RuntimeException | LinkageError failure) {
            if (TemplateConfig.VERBOSE_LOGS) Log.w(TemplateConfig.LOG_TAG, "Engine detection failed", failure);
        }
    }

    private static synchronized void maybeStartNative(Context app) {
        if (!TemplateConfig.ENABLE_NATIVE_RUNTIME || nativeStarted) return;
        if (!FeatureRegistry.getBool(FeatureRegistry.KEY_NATIVE_HOOKS)) return;
        try {
            Thread worker = new Thread(() -> {
                try {
                    NativeBridge.installNativeHooks(app, app.getPackageName());
                } catch (Throwable failure) {
                    FeatureState.setLastMessage("Native bootstrap failed");
                    if (TemplateConfig.VERBOSE_LOGS) Log.e(TemplateConfig.LOG_TAG, "Native bootstrap failed", failure);
                }
            }, TemplateConfig.WORKER_THREAD_NAME);
            worker.setDaemon(true);
            worker.start();
            nativeStarted = true;
        } catch (RuntimeException | OutOfMemoryError failure) {
            FeatureState.setLastMessage("Native worker unavailable");
            if (TemplateConfig.VERBOSE_LOGS) Log.w(TemplateConfig.LOG_TAG, "Native worker failed", failure);
        }
    }
}
