package org.loci.app;

import android.graphics.Canvas;
import android.graphics.ColorFilter;
import android.graphics.Paint;
import android.graphics.PixelFormat;
import android.graphics.Rect;
import android.graphics.drawable.Drawable;

import java.util.Arrays;

/** The strips behind the clock and the gesture bar, in the colours the page really shows at its top and bottom edge. */
final class Bars extends Drawable {
    private final Paint paint = new Paint();
    private int top, bottom;

    Bars(int color) { top = bottom = color; }

    int top() { return top; }

    int bottom() { return bottom; }

    void set(int top, int bottom) {
        if (top == this.top && bottom == this.bottom) return;
        this.top = top;
        this.bottom = bottom;
        invalidateSelf();
    }

    /**
     * The background along one edge of the page, read from the outermost pixels left and right. Tiles and doors leave a margin
     * there, also when together they are wider than the background between them.
     */
    static int background(int[] row) {
        int last = row.length - 1;
        return middle(new int[] {row[0], row[1], row[last - 1], row[last]});
    }

    /** The middle value of each channel. */
    private static int middle(int[] row) {
        int[][] channels = new int[3][row.length];
        for (int i = 0; i < row.length; i++) for (int c = 0; c < 3; c++) channels[c][i] = (row[i] >> (16 - 8 * c)) & 255;
        int color = 0xFF;
        for (int[] channel : channels) {
            Arrays.sort(channel);
            color = color << 8 | channel[channel.length / 2];
        }
        return color;
    }

    /** Dark letters belong on this colour. */
    static boolean light(int color) {
        return 299 * ((color >> 16) & 255) + 587 * ((color >> 8) & 255) + 114 * (color & 255) > 150_000;
    }

    @Override
    public void draw(Canvas canvas) {
        Rect b = getBounds();
        paint.setColor(top);
        canvas.drawRect(b.left, b.top, b.right, b.centerY(), paint);
        paint.setColor(bottom);
        canvas.drawRect(b.left, b.centerY(), b.right, b.bottom, paint);
    }

    @Override public void setAlpha(int alpha) { }
    @Override public void setColorFilter(ColorFilter filter) { }
    @Override public int getOpacity() { return PixelFormat.OPAQUE; }
}
