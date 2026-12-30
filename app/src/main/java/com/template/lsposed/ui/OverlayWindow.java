package com.template.lsposed.ui;

import android.graphics.PixelFormat;
import android.graphics.Rect;
import android.os.Build;
import android.view.Gravity;
import android.view.View;
import android.view.WindowManager;

/** A control-sized input region owned by one Activity. Outside taps stay with the host. */
final class OverlayWindow {
    private final WindowManager manager;
    private final WindowManager.LayoutParams layout;
    private final View child;
    final OverlayDrag drag;
    private boolean resized;

    @android.annotation.SuppressLint("RtlHardcoded") // Drag positions use physical window coordinates.
    OverlayWindow(WindowManager manager, View decor, View handle, View child, Rect bounds,
                  boolean bubble, OverlayDrag.Position position, int width, int height) {
        this.manager = manager;
        this.child = child;
        layout = new WindowManager.LayoutParams(width, height,
                WindowManager.LayoutParams.TYPE_APPLICATION_PANEL,
                WindowManager.LayoutParams.FLAG_NOT_FOCUSABLE
                        | WindowManager.LayoutParams.FLAG_NOT_TOUCH_MODAL,
                PixelFormat.TRANSLUCENT);
        layout.token = decor.getWindowToken();
        layout.gravity = Gravity.TOP | Gravity.LEFT;
        // OverlayController already accounts for bars, cutouts and the keyboard.
        if (Build.VERSION.SDK_INT >= 30) layout.setFitInsetsTypes(0);
        drag = new OverlayDrag(handle, child, bounds, bubble, position, this::moveTo);
        drag.place(width, height);
        manager.addView(child, layout);
    }

    private void moveTo(float x, float y) {
        int left = Math.round(x), top = Math.round(y);
        if (!resized && layout.x == left && layout.y == top) return;
        layout.x = left;
        layout.y = top;
        resized = false;
        if (child.getParent() != null) manager.updateViewLayout(child, layout);
    }

    void resize(int width, int height) {
        resized = layout.width != width || layout.height != height;
        layout.width = width;
        layout.height = height;
        drag.place(width, height);
    }

    void close() {
        if (child.getParent() != null) manager.removeView(child);
    }
}
