package com.template.lsposed.ui;

import android.content.Context;
import android.content.res.ColorStateList;
import android.graphics.Color;
import android.text.TextUtils;
import android.util.TypedValue;
import android.view.Gravity;
import android.view.View;
import android.view.ViewGroup;
import android.widget.BaseAdapter;
import android.widget.Button;
import android.widget.LinearLayout;
import android.widget.ListView;
import android.widget.SeekBar;
import android.widget.Space;
import android.widget.TextView;

import com.template.lsposed.FeatureRegistry;
import com.template.lsposed.FeatureRegistry.Feature;
import com.template.lsposed.TemplateConfig;

import java.util.List;
import java.util.function.Consumer;

import static android.view.ViewGroup.LayoutParams.MATCH_PARENT;
import static android.view.ViewGroup.LayoutParams.WRAP_CONTENT;

/** One or two controls per recycled list row. Each row measures its tallest control. */
final class OverlayFeatures extends BaseAdapter {
    private final ListView list;
    private final Context context;
    private final Consumer<Feature> editNumber;
    private long catalogRevision = FeatureRegistry.catalogRevision();
    private List<Feature> features = FeatureRegistry.features();
    private int columns;

    OverlayFeatures(ListView list, int columns, Consumer<Feature> editNumber) {
        this.list = list;
        this.columns = columns;
        context = list.getContext();
        this.editNumber = editNumber;
    }

    private void setColumns(int count) {
        if (columns == count) return;
        int anchor = firstFeature(), offset = firstOffset();
        columns = count;
        notifyDataSetChanged();
        restoreScroll(anchor, offset);
    }

    int firstFeature() {
        View first = list.getChildAt(0);
        if (first == null) return 0;
        // Read the feature bound to this recycled row. A footer anchors at the end of the list.
        return first.getTag() instanceof Integer index ? index : features.size();
    }
    int firstOffset() { return list.getChildCount() == 0 ? 0 : list.getChildAt(0).getTop() - list.getPaddingTop(); }
    void restoreScroll(int feature, int offset) {
        int row = feature >= features.size() ? getCount() : feature / columns;
        list.setSelectionFromTop(row, offset);
    }
    void showStatus() { list.setSelection(getCount()); } // Status is the list footer.

    static int columnsForWidth(Context context, int available) {
        float labelSize = TypedValue.applyDimension(TypedValue.COMPLEX_UNIT_SP, 13,
                context.getResources().getDisplayMetrics());
        int extra = Math.round(4 * Math.max(0f, labelSize - OverlayController.dp(context, 13)));
        int minCell = OverlayController.dp(context, 220) + extra;
        return available >= 2 * minCell + OverlayController.dp(context, 12) ? 2 : 1;
    }

    void fitToList() {
        int width = list.getWidth();
        int height = list.getHeight();
        if (width == 0 || height == 0) return;
        // Keep the thumb visible when even the shortest rows fill two viewports.
        boolean keepThumb = (long) getCount() * dp(48) >= 2L * height;
        if (list.isFastScrollAlwaysVisible() != keepThumb) list.setFastScrollAlwaysVisible(keepThumb);
        // The native fast scroller intercepts a touch target wider than its visible thumb.
        int gutter = list.isFastScrollEnabled() ? Math.max(dp(48), list.getVerticalScrollbarWidth()) : 0;
        if (list.getPaddingEnd() != gutter) list.setPaddingRelative(0, 0, gutter, 0);
        // ListView saves its old row index during a resize. Reflow after it measures the new width.
        setColumns(columnsForWidth(context, width - list.getPaddingLeft() - list.getPaddingRight()));
    }

    @Override public int getCount() { return (features.size() + columns - 1) / columns; }
    @Override public Feature getItem(int row) { return features.get(row * columns); }
    @Override public long getItemId(int row) { return row; }
    // Recycle only matching cell types: a single, a half-filled row, or an ordered pair.
    @Override public int getViewTypeCount() { return 8; }

    private static int kind(Feature feature) {
        return feature.type == FeatureRegistry.Type.BOOL ? 0 : 1;
    }

    @Override public int getItemViewType(int row) {
        int first = kind(getItem(row));
        if (columns == 1) return first;
        int next = row * columns + 1;
        if (next == features.size()) return 2 + first;
        return 4 + 2 * first + kind(features.get(next));
    }

    @Override public View getView(int row, View recycled, ViewGroup parent) {
        Feature first = getItem(row);
        int next = row * columns + 1;
        Feature second = columns == 2 && next < features.size() ? features.get(next) : null;
        LinearLayout line = (LinearLayout) recycled;
        if (line == null) {
            line = new LinearLayout(context);
            line.setOrientation(LinearLayout.HORIZONTAL);
            line.addView(cell(first), new LinearLayout.LayoutParams(0, WRAP_CONTENT, 1));
            if (columns == 2) {
                LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(0, WRAP_CONTENT, 1);
                lp.setMarginStart(dp(12));
                line.addView(second == null ? new Space(context) : cell(second), lp);
            }
        }
        line.setTag(row * columns);
        ((Cell) line.getChildAt(0)).bind(first);
        if (second != null) ((Cell) line.getChildAt(1)).bind(second);
        return line;
    }

    void refreshVisible() {
        long revision = FeatureRegistry.catalogRevision();
        if (catalogRevision != revision) {
            int anchor = firstFeature(), offset = firstOffset();
            catalogRevision = revision;
            features = FeatureRegistry.features();
            notifyDataSetChanged();
            restoreScroll(anchor, offset);
            return;
        }
        for (int i = 0; i < list.getChildCount(); ++i) {
            View child = list.getChildAt(i);
            if (!(child instanceof LinearLayout line)) continue;
            for (int j = 0; j < line.getChildCount(); ++j)
                if (line.getChildAt(j) instanceof Cell cell) cell.refresh();
        }
    }

    private int dp(float value) { return OverlayController.dp(context, value); }
    private Cell cell(Feature f) { return kind(f) == 0 ? new ToggleCell() : new NumberCell(); }

    private abstract class Cell extends LinearLayout {
        Feature feature;
        final TextView label;
        Cell() {
            super(context);
            label = new TextView(context);
            label.setTextColor(Color.WHITE);
            label.setTextSize(TypedValue.COMPLEX_UNIT_SP, 13);
            label.setGravity(Gravity.CENTER_VERTICAL);
        }
        abstract void bind(Feature f);
        abstract void refresh();
    }

    private final class ToggleCell extends Cell {
        final Button toggle = OverlayController.menuButton(context, "");
        ToggleCell() {
            setGravity(Gravity.CENTER_VERTICAL);
            setPadding(0, dp(2), 0, dp(2));
            toggle.setId(View.generateViewId());
            label.setLabelFor(toggle.getId());
            addView(label, new LinearLayout.LayoutParams(0, WRAP_CONTENT, 1));
            toggle.setMinWidth(dp(60));
            addView(toggle, new LinearLayout.LayoutParams(WRAP_CONTENT, WRAP_CONTENT));
            toggle.setOnClickListener(v -> FeatureRegistry.setBool(feature.key, !FeatureRegistry.getBool(feature.key)));
        }
        @Override void bind(Feature f) {
            if (feature != f) { feature = f; label.setText(f.label); }
            refresh();
        }
        @Override void refresh() {
            boolean available = TemplateConfig.ENABLE_NATIVE_SHADOWHOOK
                    || !FeatureRegistry.KEY_NATIVE_HOOKS.equals(feature.key);
            if (toggle.isEnabled() != available) toggle.setEnabled(available);
            String text = !available ? "N/A" : FeatureRegistry.getBool(feature.key) ? "ON" : "OFF";
            if (!TextUtils.equals(toggle.getText(), text)) toggle.setText(text);
        }
    }

    @android.annotation.SuppressLint("SetTextI18n")
    private final class NumberCell extends Cell {
        final SeekBar bar = new SeekBar(context);
        final Button minus = OverlayController.menuButton(context, "−"), plus = OverlayController.menuButton(context, "+");
        double step;
        float displayed = Float.NaN;
        NumberCell() {
            setOrientation(VERTICAL);
            label.setMinHeight(dp(48));
            label.setFocusable(true);
            label.setOnClickListener(v -> editNumber.accept(feature));
            addView(label, new LinearLayout.LayoutParams(MATCH_PARENT, WRAP_CONTENT));
            LinearLayout controls = new LinearLayout(context);
            controls.setGravity(Gravity.CENTER_VERTICAL);
            controls.addView(minus, new LinearLayout.LayoutParams(dp(48), WRAP_CONTENT));
            controls.addView(bar, new LinearLayout.LayoutParams(0, dp(48), 1));
            controls.addView(plus, new LinearLayout.LayoutParams(dp(48), WRAP_CONTENT));
            addView(controls);
            ColorStateList tint = ColorStateList.valueOf(0xFFB89AFF);
            bar.setProgressTintList(tint);
            bar.setThumbTintList(tint);
            bar.setProgressBackgroundTintList(ColorStateList.valueOf(0xFF3A3550));
            minus.setOnClickListener(v -> stepBy(-1));
            plus.setOnClickListener(v -> stepBy(1));
            bar.setOnSeekBarChangeListener(new SeekBar.OnSeekBarChangeListener() {
                @Override public void onProgressChanged(SeekBar seekBar, int progress, boolean fromUser) {
                    if (fromUser) FeatureRegistry.previewFloat(feature.key, valueAt(progress));
                }
                @Override public void onStartTrackingTouch(SeekBar seekBar) {}
                @Override public void onStopTrackingTouch(SeekBar seekBar) { FeatureRegistry.commitAsync(); }
            });
        }
        private int positionOf(float value) {
            if (feature.hasChoices()) return feature.choiceIndex(value);
            if (value <= feature.min) return 0;
            if (value >= feature.max) return bar.getMax();
            return (int) Math.round(((double) value - feature.min) / step);
        }
        private float valueAt(int position) {
            if (feature.hasChoices()) return feature.choiceAt(position);
            return position == bar.getMax() ? feature.max : (float) (feature.min + position * step);
        }
        private void stepBy(int direction) {
            float current = FeatureRegistry.getFloat(feature.key);
            if (!feature.hasChoices() && feature.step == 0) {
                FeatureRegistry.setFloat(feature.key, (float) (current + direction * step));
                return;
            }
            int position = positionOf(current);
            int end = direction > 0 ? bar.getMax() : 0;
            // The last interval may be shorter than a step. Also skip ticks equal at float precision.
            while (position != end) {
                position += direction;
                float next = valueAt(position);
                if (next != current) {
                    FeatureRegistry.setFloat(feature.key, next);
                    return;
                }
            }
        }
        @Override void bind(Feature f) {
            if (feature != f) {
                feature = f;
                step = f.step > 0 ? f.step : ((double) f.max - f.min) / 1000;
                bar.setMax(f.hasChoices() ? f.choiceCount() - 1
                        : (int) Math.ceil(((double) f.max - f.min) / step));
                minus.setContentDescription("Decrease " + f.label);
                plus.setContentDescription("Increase " + f.label);
                displayed = Float.NaN;
            }
            refresh();
        }
        @Override void refresh() {
            float value = FeatureRegistry.getFloat(feature.key);
            if (Float.compare(value, displayed) == 0) return;
            displayed = value;
            String text = feature.label + ": " + feature.formatValue(value);
            label.setText(text);
            label.setContentDescription("Edit " + text);
            bar.setContentDescription(text);
            int progress = positionOf(value);
            if (bar.getProgress() != progress) bar.setProgress(progress);
        }
    }
}
