package com.template.lsposed.ui;

import android.graphics.Rect;
import android.view.MotionEvent;
import android.view.View;

import static android.view.MotionEvent.*;

public class OverlayGestureChecks {
    private static void touch(View view, int action, int pointer, float x, float y) {
        view.listener.onTouch(view, new MotionEvent(action, 0,
                new int[]{pointer}, new float[]{x}, new float[]{y}));
    }

    private static void check(boolean condition, String message) {
        if (!condition) throw new AssertionError(message);
    }

    private static void at(View view, float x, float y) {
        check(Math.abs(view.getX() - x) < 0.01f && Math.abs(view.getY() - y) < 0.01f,
                "Expected (" + x + ", " + y + ") but got (" + view.getX() + ", " + view.getY() + ")");
    }

    private static void bubbleGestures() {
        Rect bounds = new Rect(20, 30, 320, 430);
        View bubble = new View();
        OverlayDrag.Position position = new OverlayDrag.Position();
        OverlayDrag drag = new OverlayDrag(bubble, bubble, bounds, true, position);
        drag.place();
        at(bubble, 32, 150);

        touch(bubble, ACTION_DOWN, 7, 10, 10);
        touch(bubble, ACTION_MOVE, 7, 14, 12);
        touch(bubble, ACTION_UP, 7, 14, 12);
        check(bubble.clicks == 1, "A tap within touch slop must click once");
        at(bubble, 32, 150);

        touch(bubble, ACTION_DOWN, 7, 10, 10);
        touch(bubble, ACTION_CANCEL, 7, 10, 10);
        touch(bubble, ACTION_DOWN, 7, 10, 10);
        touch(bubble, ACTION_UP, 7, 500, 1000);
        check(bubble.clicks == 1, "Cancellation and a distant release must not click");
        at(bubble, 272, 382);

        drag.setMovementEnabled(false);
        touch(bubble, ACTION_DOWN, 7, 100, 100);
        touch(bubble, ACTION_UP, 7, 5, 9);
        check(bubble.clicks == 1, "Swiping the hidden bubble must not reopen it");
        at(bubble, 272, 382);
        touch(bubble, ACTION_DOWN, 7, 15, 15);
        touch(bubble, ACTION_UP, 7, 15, 15);
        check(bubble.clicks == 2, "A tap must reopen the hidden bubble");

        bounds.right = 180;
        bounds.bottom = 220;
        drag.place();
        at(bubble, 132, 172);
        View replacement = new View();
        new OverlayDrag(replacement, replacement, bounds, true, position).place();
        at(replacement, 132, 172);
    }

    private static void panelPointerHandoff() {
        Rect bounds = new Rect(20, 30, 180, 220);
        View header = new View();
        View panel = new View();
        panel.width = 80;
        panel.height = 100;
        new OverlayDrag(header, panel, bounds, false, new OverlayDrag.Position()).place();
        at(panel, 60, 75);
        touch(header, ACTION_DOWN, 1, 100, 100);
        touch(header, ACTION_MOVE, 1, 112, 115);
        at(panel, 72, 90);

        int[] ids = {1, 9};
        float[] xs = {112, 180};
        float[] ys = {115, 190};
        header.listener.onTouch(header, new MotionEvent(ACTION_POINTER_DOWN, 1, ids, xs, ys));
        header.listener.onTouch(header, new MotionEvent(ACTION_POINTER_UP, 0, ids, xs, ys));
        touch(header, ACTION_MOVE, 9, 185, 187);
        touch(header, ACTION_UP, 9, 185, 187);
        at(panel, 77, 87);
        check(header.clicks == 0 && panel.clicks == 0, "Dragging the header must not click");
    }

    public static void main(String[] args) {
        bubbleGestures();
        panelPointerHandoff();
        View rtl = new View();
        rtl.direction = View.LAYOUT_DIRECTION_RTL;
        new OverlayDrag(rtl, rtl, new Rect(20, 30, 180, 220), true, new OverlayDrag.Position()).place();
        at(rtl, 120, 150);
    }
}
