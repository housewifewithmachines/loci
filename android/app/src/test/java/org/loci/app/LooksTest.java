package org.loci.app;

import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertNull;
import static org.junit.Assert.assertTrue;

import java.util.HashMap;
import java.util.Map;
import org.junit.Test;

public class LooksTest {
    private static final String ONE = "https://one.example", TWO = "https://two.example";
    private static final Look HOUSE = new Look("house", 1, 2, 3, 4, 5, 6, 7);
    private final Map<String, String> kept = new HashMap<>();
    private final Looks looks = new Looks(key -> kept.getOrDefault(key, ""), kept::put, HOUSE);

    @Test
    public void beforeAnythingWasSeenItIsTheHouse() {
        assertEquals(HOUSE, looks.of(ONE, true));
        assertEquals(HOUSE, looks.last());
    }

    @Test
    public void eachPlaceKeepsItsOwn() {
        assertEquals("signature", looks.keep(ONE, true, LookTest.NIGHT).name());
        assertEquals("blue", looks.keep(TWO, true, LookTest.DAY).name());
        assertEquals("signature", looks.of(ONE, true).name());
        assertEquals("blue", looks.of(TWO, true).name());
        assertEquals("blue", looks.last().name());
    }

    @Test
    public void byDayAndByNight() {
        looks.keep(ONE, true, LookTest.NIGHT);
        assertEquals("the other time of day is nearer than another place", "signature", looks.of(ONE, false).name());
        looks.keep(ONE, false, LookTest.DAY);
        assertEquals("blue", looks.of(ONE, false).name());
        assertEquals("signature", looks.of(ONE, true).name());
    }

    @Test
    public void aPlaceNeverSeenWearsTheLastOne() {
        looks.keep(ONE, true, LookTest.NIGHT);
        assertEquals("signature", looks.of(TWO, true).name());
    }

    @Test
    public void whatAnEarlierAppKeptStillCounts() {
        kept.put("look", LookTest.NIGHT);
        assertEquals("signature", looks.of(ONE, true).name());
    }

    @Test
    public void nonsenseIsNotKept() {
        assertNull(looks.keep(ONE, true, "null"));
        assertTrue(kept.isEmpty());
    }
}
