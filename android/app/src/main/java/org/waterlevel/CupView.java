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

public final class CupView extends View {
    private final Paint paint = new Paint(Paint.ANTI_ALIAS_FLAG);
    private final Path shape = new Path();
    private final Path surface = new Path();
    private final Path water = new Path();
    private final boolean tapered, preview;
    private final boolean motionAllowed;
    // Keep the cup outline steady while the fit updates the water height.
    private static final float DISPLAY_BOTTOM_RATIO = .63f;
    private static final long HANDOFF_MS = 420;
    private static final int EFFECT_FRAME_MS = 33;
    private static final int BUBBLE_COUNT = 6;
    private float density, left, bottom, width, height;
    private float level, startLevel, targetLevel;
    private long tweenStart, tweenEnd, handoffEnd;
    private String fillLabel;
    private int displayPercent = -1;
    private boolean provisional, loading, waterMoving, effectFramePending;
    private final Runnable effectFrame = () -> {
        effectFramePending = false;
        if (waterMoving || loading) invalidate();
    };

    public CupView(Context context, boolean tapered, boolean preview) {
        super(context);
        this.tapered = tapered;
        this.preview = preview;
        motionAllowed = Build.VERSION.SDK_INT < 26 || ValueAnimator.areAnimatorsEnabled();
        paint.setTypeface(Typeface.create("sans-serif-medium", Typeface.BOLD));
        paint.setTextAlign(Paint.Align.CENTER);
        if (preview) setImportantForAccessibility(IMPORTANT_FOR_ACCESSIBILITY_NO);
    }
    public void showPending() {
        if (!loading) setContentDescription("Listening for a fill estimate");
        loading = true;
        provisional = true;
        waterMoving = false;
        fillLabel = null;
        moveTo(0, 110, false);
    }
    public void showProvisionalLevel(double volumeFraction) {
        if (volumeFraction <= 0) {
            showPending();
            return;
        }
        if (loading || !provisional) setContentDescription("Previewing water level");
        loading = false;
        provisional = true;
        waterMoving = motionAllowed;
        fillLabel = "—";
        double base = DISPLAY_BOTTOM_RATIO;
        double baseCubed = base*base*base;
        // The preview is in volume units. For a tapered outline, convert it to a water height first.
        double visualHeight = tapered
            ? (Math.cbrt(baseCubed+volumeFraction*(1-baseCubed))-base)/(1-base)
            : volumeFraction;
        moveTo(visualHeight, 110, false);
    }
    public void setEstimate(double percent, double estimatedHeight, boolean tracking) {
        boolean firstEstimate = displayPercent < 0;
        loading = false;
        provisional = false;
        waterMoving = tracking && motionAllowed;
        int rounded = (int)Math.round(percent);
        if (rounded != displayPercent) {
            displayPercent = rounded;
            fillLabel = rounded+"%";
            setContentDescription("Estimated fill "+rounded+" percent");
        }
        // Blend from the preview height when the first real estimate comes in.
        moveTo(estimatedHeight, 115, firstEstimate);
    }
    public void holdEstimate() {
        if (waterMoving) {
            waterMoving = false;
            invalidate();
        }
    }
    String lastEstimateLabel() {
        return displayPercent < 0 ? null : fillLabel;
    }
    public void pauseEffects() {
        loading = false;
        waterMoving = false;
        targetLevel = level;
        tweenStart = tweenEnd = handoffEnd = 0;
        invalidate();
    }
    public void reset() {
        pauseEffects();
        level = targetLevel = 0;
        fillLabel = null;
        displayPercent = -1;
        provisional = false;
        setContentDescription("Empty cup. Waiting for an estimate.");
        invalidate();
    }
    private void moveTo(double newHeight, long duration, boolean handoff) {
        long now = SystemClock.uptimeMillis();
        if (handoff) handoffEnd = now+HANDOFF_MS;
        float next = (float)Math.max(0, Math.min(1, newHeight));
        if (next != targetLevel) {
            updateLevel(now);
            targetLevel = next;
            startLevel = level;
            tweenStart = now;
            tweenEnd = motionAllowed ? (handoffEnd>now ? handoffEnd : now+duration) : now;
        }
        invalidate();
    }
    private void updateLevel(long now) {
        if (now >= tweenEnd) level = targetLevel;
        else {
            float fraction = (float)(now-tweenStart)/(tweenEnd-tweenStart);
            level = startLevel + fraction*(targetLevel-startLevel);
        }
    }
    @Override protected void onDetachedFromWindow() {
        removeCallbacks(effectFrame);
        effectFramePending = false;
        super.onDetachedFromWindow();
    }
    @Override protected void onSizeChanged(int viewWidth,int viewHeight,int oldWidth,int oldHeight) {
        super.onSizeChanged(viewWidth,viewHeight,oldWidth,oldHeight);
        density = getResources().getDisplayMetrics().density;
        float taper = tapered ? (float)Math.tan(Math.toRadians(7)) : 0;
        float aspect = tapered ? 2*taper/(1-DISPLAY_BOTTOM_RATIO) : .62f;
        width = Math.min(viewWidth*.76f, viewHeight*.85f*aspect);
        height = width/aspect;
        float cx = viewWidth/2f, top = (viewHeight-height)/2;
        bottom = top+height;
        left = cx-width/2;
        float right = cx+width/2;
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
    }
    @Override protected void onDraw(Canvas canvas) {
        super.onDraw(canvas);
        long now = SystemClock.uptimeMillis();
        updateLevel(now);
        paint.setColor(Theme.TEXT);
        paint.setStyle(Paint.Style.FILL);
        canvas.drawPath(shape, paint);
        if (level > 0) {
            int saved = canvas.save();
            canvas.clipPath(shape);
            drawWater(canvas, now);
            canvas.restoreToCount(saved);
        }
        if (!preview && (loading || (provisional && fillLabel != null && level <= 0))) {
            drawLoading(canvas, now);
        } else if (!preview && fillLabel != null) {
            paint.setTextSize(Math.min(width*.24f, Math.max(height*.07f, height*level*.5f)));
            boolean labelInWater = level >= .16f && !provisional;
            float cy = labelInWater ? bottom-height*level/2 : bottom-height*.58f;
            paint.setColor(labelInWater ? Color.WHITE : Theme.SURFACE);
            canvas.drawText(fillLabel, left+width/2, cy-(paint.ascent()+paint.descent())/2, paint);
        }
        if (isShown()) {
            if (now < tweenEnd) postInvalidateOnAnimation();
            else if (((loading && motionAllowed) || (waterMoving && level > 0)) && !effectFramePending) {
                effectFramePending = true;
                postDelayed(effectFrame, EFFECT_FRAME_MS);
            }
        }
    }

    private void drawLoading(Canvas canvas, long now) {
        final int dotCount = 10;
        float centerWidth = tapered ? width*(1+DISPLAY_BOTTOM_RATIO)/2 : width;
        float outerRadius = centerWidth/6;
        float dotSize = outerRadius*.15f;
        float radius = outerRadius-dotSize;
        float cx = left+width/2, cy = bottom-height/2;
        double turn = motionAllowed ? (now%1100)/1100.0 : 0;
        paint.setColor(Theme.BUTTON);
        for (int i = 0; i < dotCount; i++) {
            double angle = (turn + (double)i/dotCount)*2*Math.PI-Math.PI/2;
            float strength = (i+1)/(float)dotCount;
            paint.setAlpha((int)(65+190*strength));
            canvas.drawCircle(cx+radius*(float)Math.cos(angle),cy+radius*(float)Math.sin(angle),
                dotSize*(.68f+.32f*strength),paint);
        }
        paint.setAlpha(255);
    }

    private void drawWater(Canvas canvas, long now) {
        float depth = height*level;
        float waterline = bottom-depth;
        int waterColor = provisional ? Theme.PREVIEW_WATER : Theme.WATER;
        if (!waterMoving) {
            paint.setColor(waterColor);
            canvas.drawRect(left, waterline, left+width, bottom, paint);
            paint.setColor(Theme.RIPPLE);
            paint.setStrokeWidth(1.5f*density);
            canvas.drawLine(left, waterline, left+width, waterline, paint);
            return;
        }
        // Limit the ripple on shallow fills and leave headroom below the rim.
        float amplitude = Math.min(6*density, width*.018f);
        amplitude = Math.min(amplitude, Math.min(depth, height-depth)*.18f);
        double phase = (now%2400)/2400.0*2*Math.PI;
        surface.rewind();
        for (int i = 0; i <= 16; i++) {
            float across = i/16f;
            float y = waterline + amplitude*(float)Math.sin(across*3*Math.PI-phase);
            if (i == 0) surface.moveTo(left, y);
            else surface.lineTo(left+width*across, y);
        }
        water.set(surface);
        water.lineTo(left+width, bottom);
        water.lineTo(left, bottom);
        water.close();
        paint.setColor(waterColor);
        canvas.drawPath(water, paint);
        paint.setColor(Theme.RIPPLE);
        paint.setStrokeWidth(2*density);
        paint.setStyle(Paint.Style.STROKE);
        canvas.drawPath(surface, paint);
        if (depth > 24*density) drawBubbles(canvas, now, waterline+amplitude);
        paint.setStyle(Paint.Style.FILL);
        paint.setAlpha(255);
    }

    private void drawBubbles(Canvas canvas, long now, float surfaceLimit) {
        float cx = left+width/2;
        float size = Math.min(4*density, width*.015f);
        paint.setColor(provisional ? Theme.BUTTON : Theme.RIPPLE);
        paint.setStrokeWidth(1.35f*density);
        for (int i = 0; i < BUBBLE_COUNT; i++) {
            int cycle = 2250+310*i;
            float travel = ((now+i*499L)%cycle)/(float)cycle;
            float radius = size*(.72f+.2f*(i%3));
            // Leave space for each bubble as it rises through the narrower part of the cup.
            float margin = radius+4*density;
            float y = bottom-margin-(bottom-surfaceLimit-2*margin)*travel;
            float horizontalPosition = (i+.5f)/BUBBLE_COUNT-.5f;
            float depthFraction = (bottom-y)/height;
            float widthAtBubble = tapered
                ? width*(DISPLAY_BOTTOM_RATIO+(1-DISPLAY_BOTTOM_RATIO)*depthFraction)
                : width;
            float drift = .045f*(float)Math.sin(travel*2*Math.PI+i);
            float x = cx+(widthAtBubble-2*margin)*(horizontalPosition+drift);
            paint.setAlpha((int)((provisional ? 106 : 205)*Math.sin(travel*Math.PI)));
            canvas.drawCircle(x, y, radius, paint);
        }
    }
}
