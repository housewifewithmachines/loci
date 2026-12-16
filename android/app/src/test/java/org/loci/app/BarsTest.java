package org.loci.app;

import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertFalse;
import static org.junit.Assert.assertTrue;

import org.junit.Test;

public class BarsTest {
    /** Three tiles along the bottom edge cover more of the row than the background does. */
    @Test public void doorsAlongTheEdgeDoNotCount() {
        int[] row = new int[64];
        for (int i = 0; i < 64; i++) row[i] = i < 8 || i > 55 || i % 16 < 2 ? 0xFF1C181E : 0xFF3F2F35;
        assertEquals(0xFF1C181E, Bars.background(row));
    }

    @Test public void oneOddPixelInACornerDoesNotCount() {
        int[] row = new int[64];
        java.util.Arrays.fill(row, 0xFF1E273C);
        row[0] = 0xFF000000;
        assertEquals(0xFF1E273C, Bars.background(row));
    }

    @Test public void lettersFollowTheColour() {
        assertTrue(Bars.light(0xFFFAF8F4));
        assertTrue(Bars.light(0xFFFFD59A));
        assertFalse(Bars.light(0xFF141A2C));
        assertFalse(Bars.light(0xFF2F6B5B));
    }
}
