package org.waterlevel;

import android.animation.ValueAnimator;
import android.content.Context;
import android.graphics.Canvas;
import android.graphics.Color;
import android.graphics.Paint;
import android.graphics.Path;
import android.graphics.Typeface;
import android.os.Build;
import android.os.SystemClock;
import android.view.View;
import java.util.Locale;

public final class CupView extends View {
    private final Paint paint = new Paint(Paint.ANTI_ALIAS_FLAG);
    private final Path shape = new Path();
    private final Path surface = new Path();
    private final Path water = new Path();
    private final boolean tapered, preview;
    // Display geometry stays fixed; the estimator's radius ratio only affects its model.
    private static final float DISPLAY_BOTTOM_RATIO = .63f;
    private float level;
    private String fillLabel;
    private boolean waterMoving;
    private ValueAnimator animation;

    public CupView(Context context, boolean tapered, boolean preview) {
        super(context);
        this.tapered = tapered;
        this.preview = preview;
        if (preview) setImportantForAccessibility(IMPORTANT_FOR_ACCESSIBILITY_NO);
    }
    public void setEstimate(double percent, double height) {
        fillLabel = String.format(Locale.US, "%.0f%%", percent);
        waterMoving = Build.VERSION.SDK_INT < 26 || ValueAnimator.areAnimatorsEnabled();
        if (animation != null) animation.cancel();
        float target = (float)Math.max(0, Math.min(1, height));
        if (waterMoving && level != target) {
            animation = ValueAnimator.ofFloat(level, target);
            animation.setDuration(160);
            animation.addUpdateListener(a -> { level = (float)a.getAnimatedValue(); invalidate(); });
            animation.start();
        } else level = target;
        setContentDescription(String.format(Locale.US, "Estimated fill %.0f percent", percent));
        invalidate();
    }
    public void showSignalLost(boolean clearWater) {
        pauseEffects();
        if (clearWater) level = 0;
        fillLabel = "—";
        setContentDescription("Fill estimate unavailable");
        invalidate();
    }
    public void pauseEffects() {
        waterMoving = false;
        if (animation != null) animation.cancel();
        invalidate();
    }
    public void reset() {
        pauseEffects();
        level = 0;
        fillLabel = null;
        setContentDescription("Empty cup. Waiting for an estimate.");
        invalidate();
    }
    @Override protected void onDetachedFromWindow() {
        if (animation != null) animation.cancel();
        super.onDetachedFromWindow();
    }
    @Override protected void onDraw(Canvas canvas) {
        super.onDraw(canvas);
        float density = getResources().getDisplayMetrics().density;
        float taper = tapered ? (float)Math.tan(Math.toRadians(7)) : 0;
        float aspect = tapered ? 2*taper/(1-DISPLAY_BOTTOM_RATIO) : .62f;
        float height = getHeight()*.85f;
        float width = Math.min(getWidth()*.76f, height*aspect);
        height = width/aspect;
        float cx = getWidth()/2f, top = (getHeight()-height)/2, bottom = top+height;
        float left = cx-width/2, right = cx+width/2;
        float halfBottom = width/2-height*taper;
        float bl = cx-halfBottom, br = cx+halfBottom;
        float round = Math.min(10*density, width*.06f);
        shape.reset();
        shape.moveTo(left+round, top);
        shape.lineTo(right-round, top);
        shape.quadTo(right, top, right-taper*round, top+round);
        shape.lineTo(br+taper*round, bottom-round);
        shape.quadTo(br, bottom, br-round, bottom);
        shape.lineTo(bl+round, bottom);
        shape.quadTo(bl, bottom, bl-taper*round, bottom-round);
        shape.lineTo(left+taper*round, top+round);
        shape.quadTo(left, top, left+round, top);
        shape.close();
        paint.setColor(Theme.TEXT);
        paint.setStyle(Paint.Style.FILL);
        canvas.drawPath(shape, paint);
        int saved = canvas.save();
        canvas.clipPath(shape);
        if (level > 0) drawWater(canvas, left, bottom, width, height, density);
        if (!preview && fillLabel != null) {
            paint.setTypeface(Typeface.create("sans-serif-medium", Typeface.BOLD));
            paint.setTextAlign(Paint.Align.CENTER);
            paint.setTextSize(Math.min(width*.24f, Math.max(height*.07f, height*level*.5f)));
            boolean labelInWater = level >= .16f;
            float cy = labelInWater ? bottom-height*level/2 : top + height*.42f;
            paint.setColor(labelInWater ? Color.WHITE : Theme.SURFACE);
            canvas.drawText(fillLabel, cx, cy-(paint.ascent()+paint.descent())/2, paint);
        }
        canvas.restoreToCount(saved);
    }

    private void drawWater(Canvas canvas, float left, float bottom, float width, float height, float density) {
        float depth = height*level;
        float waterline = bottom-depth;
        float seconds = waterMoving ? (SystemClock.uptimeMillis()%12000)/1000f : 0;
        float amplitude = waterMoving ? Math.min(2*density, depth*.12f) : 0;
        surface.rewind();
        for (int i = 0; i <= 16; i++) {
            float across = i/16f;
            float y = waterline + amplitude*(float)Math.sin((across*1.25f-seconds/3)*2*Math.PI);
            if (i == 0) surface.moveTo(left, y);
            else surface.lineTo(left+width*across, y);
        }
        water.set(surface);
        water.lineTo(left+width, bottom);
        water.lineTo(left, bottom);
        water.close();
        paint.setColor(Theme.WATER);
        canvas.drawPath(water, paint);
        paint.setColor(Theme.RIPPLE);
        paint.setStrokeWidth(1.5f*density);
        paint.setStyle(Paint.Style.STROKE);
        canvas.drawPath(surface, paint);
        if (waterMoving && depth > 16*density) {
            int saved = canvas.save();
            canvas.clipPath(water);
            for (int i = 0; i < 3; i++) {
                float travel = (seconds/4+i/3f)%1;
                float x = left+width*(i == 1 ? .72f : .28f+i*.05f);
                paint.setAlpha((int)(120*Math.sin(travel*Math.PI)));
                canvas.drawCircle(x, bottom-depth*(.12f+.8f*travel), density*(1.5f+i*.45f), paint);
            }
            canvas.restoreToCount(saved);
        }
        paint.setStyle(Paint.Style.FILL);
        paint.setAlpha(255);
        if (waterMoving && isShown()) postInvalidateDelayed(33);
    }
}
