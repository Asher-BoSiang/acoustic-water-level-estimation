package org.waterlevel;

import android.content.Context;
import android.graphics.Canvas;
import android.graphics.Color;
import android.graphics.Paint;
import android.graphics.Path;
import android.view.View;

public final class HomeView extends View {
    private final Paint paint = new Paint(Paint.ANTI_ALIAS_FLAG);
    public HomeView(Context context) {
        super(context);
        setContentDescription("Home");
        setClickable(true);
        setFocusable(true);
    }
    @Override protected void onDraw(Canvas canvas) {
        super.onDraw(canvas);
        float size = Math.min(getWidth(), getHeight()) * .48f;
        float x = (getWidth() - size) / 2, y = (getHeight() - size) / 2;
        Path house = new Path();
        house.moveTo(x, y + size * .43f);
        house.lineTo(x + size * .5f, y);
        house.lineTo(x + size, y + size * .43f);
        house.moveTo(x + size * .13f, y + size * .32f);
        house.lineTo(x + size * .13f, y + size);
        house.lineTo(x + size * .40f, y + size);
        house.lineTo(x + size * .40f, y + size * .64f);
        house.lineTo(x + size * .60f, y + size * .64f);
        house.lineTo(x + size * .60f, y + size);
        house.lineTo(x + size * .87f, y + size);
        house.lineTo(x + size * .87f, y + size * .32f);
        paint.setColor(Color.WHITE);
        paint.setStyle(Paint.Style.STROKE);
        paint.setStrokeWidth(getResources().getDisplayMetrics().density * 2);
        paint.setStrokeCap(Paint.Cap.ROUND);
        paint.setStrokeJoin(Paint.Join.ROUND);
        canvas.drawPath(house, paint);
    }
}
