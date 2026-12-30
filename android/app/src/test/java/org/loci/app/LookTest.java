package org.loci.app;

import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertFalse;
import static org.junit.Assert.assertNull;
import static org.junit.Assert.assertTrue;

import org.junit.Test;

public class LookTest {
    static final String NIGHT = "signature|#120d0b, #f7ecdf,#d2bfab,#FF7A8A,#0d0908,#ff7a8a,#1c1411";
    static final String DAY = "blue|#eef3f7,#20302b,#5b6861,#a4ccea,#1f3c52,#dfac57,#fffefa";

    @Test
    public void aNameAndSevenHexColours() {
        assertEquals(new Look("signature", 0xFF120D0B, 0xFFF7ECDF, 0xFFD2BFAB, 0xFFFF7A8A, 0xFF0D0908, 0xFFFF7A8A, 0xFF1C1411), Look.parse(NIGHT));
    }

    @Test
    public void anythingElseIsNoLook() {
        assertNull(Look.parse(null));
        assertNull(Look.parse(""));
        assertNull(Look.parse("#120d0b,#f7ecdf,#d2bfab,#ff7a8a,#0d0908,#ff7a8a,#1c1411"));
        assertNull(Look.parse("|#120d0b,#f7ecdf,#d2bfab,#ff7a8a,#0d0908,#ff7a8a,#1c1411"));
        assertNull(Look.parse("saffron|#120d0b,#f7ecdf,#d2bfab,#ff7a8a,#0d0908,#ff7a8a"));
        assertNull(Look.parse("saffron|#120d0b,#f7ecdf,#d2bfab,#ff7a8a,#0d0908,#ff7a8a,rgb(1 2 3)"));
    }

    @Test
    public void theMark() {
        assertEquals(0xFFA78141, Look.parse(DAY).back());  // a quarter darker than the folder
        assertTrue(Look.parse(NIGHT).heel());
        assertFalse(Look.parse(DAY).heel());
    }

    @Test
    public void wordsOnTheAccentCanBeRead() {
        for (String text : new String[] {NIGHT, DAY}) {
            Look look = Look.parse(text);
            assertFalse(text, Bars.light(look.accent()) == Bars.light(look.onAccent()));
        }
    }

    @Test
    public void theFirstPictureOfTheNextStart() {
        assertEquals("signature_dark", Look.parse(NIGHT).splash());
        assertEquals("blue_light", Look.parse(DAY).splash());
    }
}
