package org.loci.app;

import java.net.URI;
import java.net.URISyntaxException;
import java.net.URLDecoder;
import java.nio.charset.StandardCharsets;
import java.util.Locale;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

/** Which address is this Loci. Everything else opens in the browser, never inside the app that holds a login. */
final class Address {
    private static final Pattern NAME = Pattern.compile("filename\\*=UTF-8''([^;]+)", Pattern.CASE_INSENSITIVE);

    private Address() {}

    /** Scheme, host and port of what someone typed, or "" when it is not an https address. */
    static String origin(String text) {
        String typed = text == null ? "" : text.trim();
        try {
            URI uri = new URI(typed.contains("://") ? typed : "https://" + typed);
            if (!"https".equalsIgnoreCase(uri.getScheme()) || uri.getHost() == null || uri.getRawUserInfo() != null) return "";
            int port = uri.getPort();
            return "https://" + uri.getHost().toLowerCase(Locale.ROOT) + (port == -1 || port == 443 ? "" : ":" + port);
        } catch (URISyntaxException e) {
            return "";
        }
    }

    static boolean inside(String home, String url) { return !home.isEmpty() && home.equals(origin(url)) && url.contains("://"); }

    /** The full name of a download, also with accents; the fallback when the server gave none. Never a path. */
    static String fileName(String disposition, String fallback) {
        String name = fallback;
        Matcher found = NAME.matcher(disposition == null ? "" : disposition);
        if (found.find()) {
            try { name = URLDecoder.decode(found.group(1).trim().replace("+", "%2B"), StandardCharsets.UTF_8); } catch (IllegalArgumentException ignored) { }
        }
        name = name.replaceAll("[/\\\\\\p{Cntrl}:*?\"<>|]", "_").replaceAll("^[. ]+", "");
        return name.isEmpty() ? "Loci" : name;
    }
}
