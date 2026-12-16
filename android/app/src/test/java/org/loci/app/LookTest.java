package org.loci.app;

import static org.junit.Assert.assertArrayEquals;
import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertNull;

import org.junit.Test;

public class LookTest {
    private static final String NIGHT = "signature|#120d0b, #f7ecdf,#d2bfab,#FF7A8A,#0d0908,#ff7a8a,#1c1411";

    @Test
    public void aNameAndSevenHexColours() {
        assertArrayEquals(new int[] {0xFF120D0B, 0xFFF7ECDF, 0xFFD2BFAB, 0xFFFF7A8A, 0xFF0D0908, 0xFFFF7A8A, 0xFF1C1411}, Look.parse(NIGHT));
        assertEquals("signature", Look.name(NIGHT));
        assertEquals("", Look.name("|#000000"));
    }

    @Test
    public void anythingElseIsNoLook() {
        assertNull(Look.parse(null));
        assertNull(Look.parse(""));
        assertNull(Look.parse("#120d0b,#f7ecdf,#d2bfab,#ff7a8a,#0d0908,#ff7a8a,#1c1411"));
        assertNull(Look.parse("saffron|#120d0b,#f7ecdf,#d2bfab,#ff7a8a,#0d0908,#ff7a8a"));
        assertNull(Look.parse("saffron|#120d0b,#f7ecdf,#d2bfab,#ff7a8a,#0d0908,#ff7a8a,rgb(1 2 3)"));
    }

    @Test
    public void theBackIsAQuarterDarker() {
        assertEquals(0xFFBF8F48, Look.darker(0xFFFFBF60));
    }
}
