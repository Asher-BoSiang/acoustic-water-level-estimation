package org.waterlevel;

import android.animation.Animator;
import android.animation.AnimatorListenerAdapter;
import android.animation.ValueAnimator;
import android.content.Context;
import android.graphics.Canvas;
import android.graphics.Paint;
import android.graphics.Path;
import android.graphics.PathMeasure;
import android.graphics.RectF;
import android.view.View;
import android.view.animation.DecelerateInterpolator;

public final class SuccessView extends View {
    public static final long ANIMATION_MS = 850;
    private final Paint paint = new Paint(Paint.ANTI_ALIAS_FLAG);
    private float progress;
    private ValueAnimator animator;
    private boolean cancelled;
    public SuccessView(Context context) {
        super(context);
        setContentDescription("Near-full threshold reached");
    }
    public void play(Runnable finished) {
        cancel();
        cancelled = false;
        animator = ValueAnimator.ofFloat(0, 1);
        animator.setDuration(ANIMATION_MS);
        animator.setInterpolator(new DecelerateInterpolator());
        animator.addUpdateListener(a -> { progress = (float) a.getAnimatedValue(); invalidate(); });
        animator.addListener(new AnimatorListenerAdapter() {
            @Override public void onAnimationEnd(Animator animation) {
                if (!cancelled) finished.run();
            }
        });
        animator.start();
    }
    public void cancel() {
        cancelled = true;
        if (animator != null) animator.cancel();
    }
    @Override protected void onDetachedFromWindow() { cancel(); super.onDetachedFromWindow(); }
    @Override protected void onDraw(Canvas canvas) {
        super.onDraw(canvas);
        float density = getResources().getDisplayMetrics().density;
        float r = Math.min(78 * density, Math.min(getWidth(), getHeight()) * .32f);
        float cx = getWidth() / 2f, cy = getHeight() / 2f;
        float bounce = progress > .85f ? 1 + .025f * (float) Math.sin((progress - .85f) / .15f * Math.PI) : 1;
        canvas.save(); canvas.scale(bounce, bounce, cx, cy);
        paint.setColor(Theme.GREEN);
        paint.setStyle(Paint.Style.STROKE);
        paint.setStrokeWidth(4 * density);
        paint.setStrokeCap(Paint.Cap.ROUND);
        paint.setStrokeJoin(Paint.Join.ROUND);
        canvas.drawArc(new RectF(cx-r, cy-r, cx+r, cy+r), -90, 360 * Math.min(1, progress / .55f), false, paint);
        if (progress > .45f) {
            Path check = new Path();
            check.moveTo(cx-r*.43f, cy+r*.03f);
            check.lineTo(cx-r*.12f, cy+r*.33f);
            check.lineTo(cx+r*.46f, cy-r*.31f);
            PathMeasure length = new PathMeasure(check, false);
            Path drawn = new Path();
            length.getSegment(0, length.getLength() * Math.min(1, (progress-.45f)/.40f), drawn, true);
            canvas.drawPath(drawn, paint);
        }
        canvas.restore();
    }
}
