package org.loci.app;

import java.util.ArrayList;
import java.util.List;

/**
 * The places this app can open, when there is more than one Loci: "Name|https://address|a line;Name|https://address".
 * Built in with -Pplaces; a place without a good https address, or without a name, is left out.
 */
final class Places {
    record Place(String name, String address, String line) {}

    private Places() {}

    static List<Place> parse(String text) {
        List<Place> found = new ArrayList<>();
        if (text == null) return found;
        for (String part : text.split(";")) {
            String[] bits = part.split("\\|", 3);
            if (bits.length < 2) continue;
            String name = bits[0].trim(), address = Address.origin(bits[1]), line = bits.length > 2 ? bits[2].trim() : "";
            if (name.isEmpty() || address.isEmpty() || found.stream().anyMatch(place -> place.address().equals(address))) continue;
            found.add(new Place(name, address, line));
        }
        return found;
    }
}
