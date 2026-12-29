package org.template.guest;

import android.app.Activity;
import android.content.Context;
import android.os.Bundle;
import android.os.Process;
import android.os.SystemClock;
import android.util.Log;
import android.widget.TextView;

import java.lang.reflect.Method;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.atomic.AtomicReference;

import org.json.JSONObject;

/** Runs in a disposable APK with the built module's DEX and ARM64 library. */
public final class GuestChecks extends Activity {
    @Override protected void onCreate(Bundle state) {
        super.onCreate(state);
        TextView text = new TextView(this);
        text.setText("ARM64 JNI fixture");
        setContentView(text);
        new Thread(this::runChecks, "GuestChecks").start();
    }

    private static String awaitStatus(Method records, String marker) throws Exception {
        long end = SystemClock.elapsedRealtime() + 10_000;
        String state;
        do {
            state = (String) records.invoke(null);
            if (state.contains(marker)) return state;
            SystemClock.sleep(20);
        } while (SystemClock.elapsedRealtime() < end);
        throw new AssertionError("Expected " + marker + " in " + state);
    }

    private void runChecks() {
        String token = getIntent().getStringExtra("token");
        try {
            Class<?> bridge = Class.forName("com.template.lsposed.NativeBridge");
            Method install = bridge.getMethod("installNativeHooks", Context.class, String.class);
            Method records = bridge.getMethod("getNativeRecords");
            Context app = getApplicationContext();
            String pkg = getPackageName();
            boolean race = getIntent().getBooleanExtra("race", false);
            String before = (String) records.invoke(null);
            if (race && !before.equals("Java-only module")) {
                if ((int) install.invoke(null, null, pkg) != -14 ||
                        (int) install.invoke(null, app, pkg + ".other") != -14 ||
                        !before.equals(records.invoke(null))) {
                    throw new AssertionError("Invalid context changed native state");
                }
            }
            if (race) {
                CountDownLatch start = new CountDownLatch(1);
                AtomicReference<Throwable> error = new AtomicReference<>();
                Thread[] workers = new Thread[8];
                int expected = getIntent().getIntExtra("expected", 0);
                for (int i = 0; i < workers.length; ++i) {
                    workers[i] = new Thread(() -> {
                        try {
                            start.await();
                            for (int j = 0; j < 25; ++j) {
                                int code = (int) install.invoke(null, app, pkg);
                                if (code != expected || ((String) records.invoke(null)).isEmpty())
                                    throw new AssertionError("unexpected install result " + code);
                            }
                        } catch (Throwable t) {
                            error.compareAndSet(null, t);
                        }
                    });
                    workers[i].start();
                }
                start.countDown();
                for (Thread worker : workers) worker.join();
                if (error.get() != null) throw new AssertionError(error.get());
            }
            long start = System.nanoTime();
            int result = (int) install.invoke(null, app, pkg);
            long elapsed = System.nanoTime() - start;
            String status = (String) records.invoke(null);
            if (getIntent().getBooleanExtra("late", false)) {
                awaitStatus(records, "Awaiting owned library");
                System.loadLibrary("guest_late");
                if (!(boolean) bridge.getMethod("updateSettings").invoke(null))
                    throw new AssertionError("Settings refresh failed");
                status = awaitStatus(records, "late_image: active");
            }
            JSONObject row = new JSONObject().put("code", result).put("installUs", elapsed / 1000)
                    .put("vmArch", System.getProperty("os.arch")).put("bits", Process.is64Bit() ? 64 : 32)
                    .put("status", status).put("before", before).put("pid", Process.myPid());
            Log.i("GuestChecks", token + " " + row);
        } catch (Throwable t) {
            Log.e("GuestChecks", token + " failed", t);
        }
    }
}
