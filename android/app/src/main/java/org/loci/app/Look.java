package org.loci.app;

/**
 * How a Loci looks: the name of its colour theme and the seven colours the screens of this app wear. The page tells it as
 * "name|canvas,ink,muted,accent,sidebar,folder,surface"; before any page did, it is the house's own.
 */
record Look(String name, int canvas, int ink, int muted, int accent, int sidebar, int folder, int surface) {
    private static final int COLOURS = 7;

    /** A look out of what a page said, or null when that is not a name and exactly seven plain hex colours. */
    static Look parse(String text) {
        if (text == null) return null;
        int bar = text.indexOf('|');
        String[] parts = text.substring(bar + 1).split(",");
        if (bar < 1 || parts.length != COLOURS) return null;
        int[] c = new int[COLOURS];
        for (int i = 0; i < COLOURS; i++) {
            String part = parts[i].trim();
            if (!part.matches("#[0-9a-fA-F]{6}")) return null;
            c[i] = 0xFF000000 | Integer.parseInt(part.substring(1), 16);
        }
        return new Look(text.substring(0, bar).trim(), c[0], c[1], c[2], c[3], c[4], c[5], c[6]);
    }

    /** The mark of Signature is a heel; every other theme has a pin. */
    boolean heel() { return "signature".equals(name); }

    /** The back of the folder in the mark: the same colour, a quarter darker. */
    int back() {
        int r = (folder >> 16 & 0xFF) * 3 / 4, g = (folder >> 8 & 0xFF) * 3 / 4, b = (folder & 0xFF) * 3 / 4;
        return 0xFF000000 | r << 16 | g << 8 | b;
    }

    /** Words on the accent colour: the darker of the ink and the background, or the lighter one on a dark accent. */
    int onAccent() {
        boolean inkIsDark = !Bars.light(ink);
        return Bars.light(accent) == inkIsDark ? ink : canvas;
    }

    /** Its name among the splash themes (values/splash.xml): "signature_dark". */
    String splash() { return name + (Bars.light(canvas) ? "_light" : "_dark"); }
}
