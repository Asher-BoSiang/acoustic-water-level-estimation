package org.waterlevel;

import android.animation.ValueAnimator;
import android.content.Context;
import android.graphics.Canvas;
import android.graphics.Color;
import android.graphics.Paint;
import android.graphics.Path;
import android.graphics.Typeface;
import android.view.View;
import java.util.Locale;

public final class CupView extends View {
    private final Paint paint = new Paint(Paint.ANTI_ALIAS_FLAG);
    private final Path shape = new Path();
    private final boolean tapered, preview;
    private float level, bottomRatio;
    private double percent = Double.NaN;
    private ValueAnimator animation;

    public CupView(Context context, boolean tapered, boolean preview) {
        super(context);
        this.tapered = tapered;
        this.preview = preview;
        bottomRatio = tapered ? .63f : 1;
        if (preview) setImportantForAccessibility(IMPORTANT_FOR_ACCESSIBILITY_NO);
    }
    public void setEstimate(double percent, double height, double ratio) {
        this.percent = percent;
        if (tapered && Double.isFinite(ratio)) bottomRatio = (float)Math.max(.1, Math.min(.98, ratio));
        if (animation != null) animation.cancel();
        if (Double.isFinite(percent) && Double.isFinite(height)) {
            animation = ValueAnimator.ofFloat(level, (float)Math.max(0, Math.min(1, height)));
            animation.setDuration(160);
            animation.addUpdateListener(a -> { level = (float)a.getAnimatedValue(); invalidate(); });
            animation.start();
        }
        setContentDescription(Double.isFinite(percent) ?
            String.format(Locale.US, "Estimated fill %.0f percent", percent) : "Fill estimate unavailable");
        invalidate();
    }
    public void reset() {
        if (animation != null) animation.cancel();
        level = 0;
        percent = Double.NaN;
        bottomRatio = tapered ? .63f : 1;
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
        float aspect = tapered ? 2*taper/(1-bottomRatio) : .62f;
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
        paint.setColor(Color.WHITE);
        paint.setStyle(Paint.Style.FILL);
        canvas.drawPath(shape, paint);
        int saved = canvas.save();
        canvas.clipPath(shape);
        if (level > 0) {
            paint.setColor(Theme.WATER);
            canvas.drawRect(left, bottom-height*level, right, bottom, paint);
        }
        if (!preview && Double.isFinite(percent)) {
            String label = String.format(Locale.US, "%.0f%%", percent);
            paint.setTypeface(Typeface.create("sans-serif-medium", Typeface.BOLD));
            paint.setTextAlign(Paint.Align.CENTER);
            paint.setTextSize(Math.min(width*.24f, Math.max(height*.07f, height*level*.5f)));
            float cy = bottom-height*Math.max(.08f, level/2);
            paint.setColor(Color.WHITE);
            canvas.drawText(label, cx, cy-(paint.ascent()+paint.descent())/2, paint);
        }
        canvas.restoreToCount(saved);
    }
}
