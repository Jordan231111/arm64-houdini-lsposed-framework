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
            if (state.contains(marker) && !state.contains("settings pending")) return state;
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
                Class<?> utils = Class.forName("com.template.lsposed.NativeUtils");
                Method symbol = utils.getMethod("resolveSymbol", String.class, String.class);
                long data = (long) symbol.invoke(null, "libguest_late.so", "template_fixture_value");
                long code = (long) symbol.invoke(null, "libguest_late.so", "template_fixture_add");
                long absent = (long) symbol.invoke(null, "libguest_late.so", "missing_export");
                Method read = utils.getMethod("readMemory", long.class, int.class);
                Method write = utils.getMethod("writeMemory", long.class, byte[].class);
                if (data == 0 || code == 0 || absent != 0) throw new AssertionError("Guest export lookup failed");
                byte[] beforeData = (byte[]) read.invoke(null, data, 4);
                byte[] beforeCode = (byte[]) read.invoke(null, code, 4);
                if (beforeData == null || beforeData[0] != 7 || beforeCode == null)
                    throw new AssertionError("Guest read failed");
                long textSlot = (long) symbol.invoke(null, "libguest_late.so", "template_fixture_text_pointer");
                byte[] pointer = (byte[]) read.invoke(null, textSlot, 8);
                long textAddress = 0;
                for (int i=0;i<8;i++) textAddress |= ((long)pointer[i] & 255) << (i*8);
                long[] references = (long[]) utils.getMethod("findStringXRefs", String.class, long.class, int.class)
                        .invoke(null, "libguest_late.so", textAddress, 10);
                if (references.length == 0) throw new AssertionError("Guest string cross-reference scan failed");
                try {
                    if (!(boolean) write.invoke(null, data, new byte[]{19, 0, 0, 0}) ||
                            ((byte[]) read.invoke(null, data, 4))[0] != 19)
                        throw new AssertionError("Guest data write failed");
                    long match = (long) utils.getMethod("patternScan", long.class, long.class, String.class)
                            .invoke(null, data, 4L, "13 00 00 00");
                    if (match != data) throw new AssertionError("Guest scan failed");
                    if ((boolean) write.invoke(null, code, beforeCode))
                        throw new AssertionError("Raw guest code write was accepted");
                    if (!java.util.Arrays.equals(beforeCode, (byte[])read.invoke(null, code, 4)))
                        throw new AssertionError("Rejected code write changed instructions");
                } finally {
                    if (!(boolean) write.invoke(null, data, beforeData))
                        throw new AssertionError("Guest data restoration failed");
                }
            }
            if (getIntent().getBooleanExtra("observer", false)) {
                status = awaitStatus(records, "waiting for guest library");
            }
            JSONObject row = new JSONObject().put("code", result).put("installUs", elapsed / 1000)
                    .put("guestHelpersVerified", getIntent().getBooleanExtra("late", false))
                    .put("vmArch", System.getProperty("os.arch")).put("bits", Process.is64Bit() ? 64 : 32)
                    .put("status", status).put("before", before).put("pid", Process.myPid());
            Log.i("GuestChecks", token + " " + row);
        } catch (Throwable t) {
            Log.e("GuestChecks", token + " failed", t);
        }
    }
}
