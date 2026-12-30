package org.loci.app;

import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertTrue;

import java.util.List;
import org.junit.Test;

public class PlacesTest {
    @Test
    public void twoPlacesInTheirOrder() {
        List<Places.Place> places = Places.parse("Home|https://home.example:9000/|In the attic;Office|office.example");
        assertEquals(2, places.size());
        assertEquals(new Places.Place("Home", "https://home.example:9000", "In the attic"), places.get(0));
        assertEquals(new Places.Place("Office", "https://office.example", ""), places.get(1));
    }

    @Test
    public void whatIsNotAPlaceIsLeftOut() {
        assertTrue(Places.parse(null).isEmpty());
        assertTrue(Places.parse("").isEmpty());
        assertEquals(1, Places.parse("No bar;|https://nameless.example;Plain|http://plain.example;Good|https://good.example").size());
    }

    @Test
    public void oneAddressOnlyOnce() {
        assertEquals(1, Places.parse("A|https://same.example;B|https://same.example/").size());
    }
}
