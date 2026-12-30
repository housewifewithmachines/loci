package org.loci.app;

import java.util.function.BiConsumer;
import java.util.function.UnaryOperator;

/**
 * Which look belongs where. Each place keeps its own, by day and by night: a Loci that follows the phone has two. What is not
 * known yet is worn as near as it gets: the same place at the other time of day, else the place seen last, else the house.
 */
final class Looks {
    private static final String LAST = "look";
    private final UnaryOperator<String> read;
    private final BiConsumer<String, String> write;
    private final Look house;

    Looks(UnaryOperator<String> read, BiConsumer<String, String> write, Look house) {
        this.read = read;
        this.write = write;
        this.house = house;
    }

    private static String key(String address, boolean night) { return LAST + " " + address + (night ? " night" : " day"); }

    /** Remembers what a page looks like, and gives that look; null when it said nothing usable. */
    Look keep(String address, boolean night, String text) {
        Look look = Look.parse(text);
        if (look == null) return null;
        write.accept(key(address, night), text);
        write.accept(LAST, text);
        return look;
    }

    Look of(String address, boolean night) {
        for (String key : new String[] {key(address, night), key(address, !night)}) {
            Look found = Look.parse(read.apply(key));
            if (found != null) return found;
        }
        return last();
    }

    Look last() {
        Look found = Look.parse(read.apply(LAST));
        return found != null ? found : house;
    }
}
