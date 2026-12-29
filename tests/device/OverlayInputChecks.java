package org.example.menucheck;

import android.app.Activity;
import android.app.Instrumentation;
import android.content.Intent;
import android.os.Bundle;
import android.os.SystemClock;
import android.view.InputDevice;
import android.view.MotionEvent;
import android.view.View;
import android.view.ViewGroup;
import android.view.inspector.WindowInspector;
import android.widget.TextView;

import com.template.lsposed.FeatureRegistry;
import com.template.lsposed.TemplateConfig;
import com.template.lsposed.ui.OverlayController;

/** Records touches before the Activity delegates to its decor children. */
public final class OverlayInputChecks extends Instrumentation {
    public static final class Host extends Activity {
        volatile int downs;

        @Override protected void onCreate(Bundle state) {
            super.onCreate(state);
            setContentView(new View(this));
            OverlayController.attach(this);
        }

        @Override public boolean dispatchTouchEvent(MotionEvent e) {
            if (e.getActionMasked() == MotionEvent.ACTION_DOWN) ++downs;
            return super.dispatchTouchEvent(e);
        }
    }

    @Override public void onCreate(Bundle args) { start(); }

    private Host launch() {
        return (Host) startActivitySync(new Intent(getTargetContext(), Host.class)
                .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK));
    }

    private void check(boolean ok, String message) {
        if (!ok) throw new AssertionError(message);
    }

    private View find(View v, String label) {
        if (!v.isShown() || v.getWidth() == 0 || v.getHeight() == 0) return null;
        if (label.equals(v.getContentDescription()) ||
                (v instanceof TextView t && label.contentEquals(t.getText()))) return v;
        if (v instanceof ViewGroup group) {
            for (int i = 0; i < group.getChildCount(); i++) {
                View hit = find(group.getChildAt(i), label);
                if (hit != null) return hit;
            }
        }
        return null;
    }

    private int[] center(String label) {
        int[] xy = {-1, -1};
        for (int i = 0; i < 50 && xy[0] < 0; i++) {
            SystemClock.sleep(50);
            runOnMainSync(() -> {
                for (View root : WindowInspector.getGlobalWindowViews()) {
                    View v = find(root, label);
                    if (v == null) continue;
                    v.getLocationOnScreen(xy);
                    xy[0] += v.getWidth() / 2;
                    xy[1] += v.getHeight() / 2;
                    return;
                }
            });
        }
        check(xy[0] >= 0, "Missing " + label);
        return xy;
    }

    private void gesture(int[] xy, int dx, int dy) {
        long start = SystemClock.uptimeMillis();
        for (int i = 0; i <= 5; i++) {
            int action = i == 0 ? MotionEvent.ACTION_DOWN
                    : i == 5 ? MotionEvent.ACTION_UP : MotionEvent.ACTION_MOVE;
            MotionEvent e = MotionEvent.obtain(start, SystemClock.uptimeMillis(), action,
                    xy[0] + dx * i / 5f, xy[1] + dy * i / 5f, 0);
            e.setSource(InputDevice.SOURCE_TOUCHSCREEN);
            try { sendPointerSync(e); }
            finally { e.recycle(); }
            SystemClock.sleep(28);
        }
        waitForIdleSync();
    }

    private void expectWindows(int expected) {
        int[] count = {-1};
        for (int i = 0; i < 50; ++i) {
            SystemClock.sleep(50);
            runOnMainSync(() -> count[0] = WindowInspector.getGlobalWindowViews().size());
            if (count[0] == expected) return;
        }
        throw new AssertionError("Expected " + expected + " windows, found " + count[0]);
    }

    private void tap(String label) { gesture(center(label), 0, 0); }

    @Override public void onStart() {
        Bundle result = new Bundle();
        try {
            Host host = launch();
            for (int i = 0; i < 3; i++) {
                tap("Toggle feature menu");
                tap("Increase Text scale");
                check(FeatureRegistry.getFloat("scale") == 1.25f, "Increment");
                tap("Decrease Text scale");
                check(FeatureRegistry.getFloat("scale") == 1f, "Decrement");
                tap("Close menu");
                expectWindows(2);
            }
            int[] before = center("Toggle feature menu");
            gesture(before, 130, 80);
            int[] moved = center("Toggle feature menu");
            check(Math.abs(moved[0] - before[0] - 130) <= 2, "Bubble drag");
            tap("Toggle feature menu");
            expectWindows(3);
            int[] title = center(TemplateConfig.MENU_TITLE);
            gesture(title, 60, 0);
            check(Math.abs(center(TemplateConfig.MENU_TITLE)[0] - title[0] - 60) <= 2, "Panel drag");
            tap("Edit Text scale: 1x");
            tap("1.5x");
            center("Edit Text scale: 1.5x");
            tap("hide");
            expectWindows(2);
            tap("Show menu");
            expectWindows(3);
            check(host.downs == 0, "Menu gesture reached the host");
            gesture(new int[]{12, 220}, 0, 0);
            check(host.downs == 1, "Outside gesture lost");
            runOnMainSync(host::finish);
            expectWindows(0);
            Host second = launch();
            expectWindows(3);
            center("Edit Text scale: 1.5x");
            tap("Close menu");
            check(Math.abs(center("Toggle feature menu")[0] - moved[0]) <= 2, "Position lost");
            check(second.downs == 0, "Replacement host received a menu tap");
            runOnMainSync(second::finish);
            expectWindows(0);
            result.putString("check", "passed");
            finish(Activity.RESULT_OK, result);
        } catch (Throwable failure) {
            result.putString("check", failure.toString());
            finish(Activity.RESULT_CANCELED, result);
        }
    }
}
