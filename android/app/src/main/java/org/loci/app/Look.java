package org.loci.app;

/**
 * A Loci theme as the page gives it: "name|canvas,ink,muted,accent,sidebar,folder,surface", seven plain hex colours.
 * The name is the chosen colour theme ("signature", "saffron", …); the choice and its marks wear these colours.
 */
final class Look {
    static final int COLOURS = 7;

    private Look() {}

    /** The seven colours as opaque ARGB, or null when the text is not a name and exactly seven plain hex colours. */
    static int[] parse(String text) {
        if (text == null) return null;
        int bar = text.indexOf('|');
        String[] parts = text.substring(bar + 1).split(",");
        if (bar < 0 || parts.length != COLOURS) return null;
        int[] colours = new int[COLOURS];
        for (int i = 0; i < COLOURS; i++) {
            String part = parts[i].trim();
            if (!part.matches("#[0-9a-fA-F]{6}")) return null;
            colours[i] = 0xFF000000 | Integer.parseInt(part.substring(1), 16);
        }
        return colours;
    }

    static String name(String text) {
        int bar = text == null ? -1 : text.indexOf('|');
        return bar < 0 ? "" : text.substring(0, bar).trim();
    }

    /** The back of the folder: the same colour, a quarter darker. */
    static int darker(int colour) {
        int r = (colour >> 16 & 0xFF) * 3 / 4, g = (colour >> 8 & 0xFF) * 3 / 4, b = (colour & 0xFF) * 3 / 4;
        return 0xFF000000 | r << 16 | g << 8 | b;
    }
}
