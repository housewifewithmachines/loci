package org.loci.app;

import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertFalse;
import static org.junit.Assert.assertTrue;

import org.junit.Test;

public class AddressTest {
    private static final String HOME = "https://loci.example:8443";

    @Test public void whatSomeoneTypesBecomesAnAddress() {
        assertEquals(HOME, Address.origin("  loci.example:8443 "));
        assertEquals(HOME, Address.origin("https://Loci.Example:8443/#/files"));
        assertEquals("https://loci.example", Address.origin("https://loci.example:443/"));
        for (String wrong : new String[] {"", "http://loci.example", "ftp://loci.example", "https://a:b@loci.example", "file:///etc/hosts", "javascript:alert(1)", "two words", "https://"})
            assertEquals(wrong, "", Address.origin(wrong));
        assertEquals("", Address.origin(null));
    }

    @Test public void onlyThisLociIsInside() {
        assertTrue(Address.inside(HOME, "https://loci.example:8443/api/v1/download?ref=x"));
        for (String url : new String[] {"https://loci.example/", "https://loci.example:1000/", "http://loci.example:8443/", "https://loci.example.evil.com:8443/", "https://loci.example:8443@evil.com/",
                "https://x@loci.example:8443/", "javascript:alert(1)", "blob:https://loci.example:8443/x", "data:text/html,x", "", "loci.example:8443"})
            assertFalse(url, Address.inside(HOME, url));
        assertFalse(Address.inside("", ""));
    }

    @Test public void aDownloadKeepsItsNameAndIsNeverAPath() {
        assertEquals("Caf\u00e9 + thee.pdf", Address.fileName("attachment; filename=\"Caf_.pdf\"; filename*=UTF-8''Caf%C3%A9%20%2B%20thee.pdf", "x"));
        assertEquals("plain.bin", Address.fileName("attachment; filename=\"a.pdf\"", "plain.bin"));
        assertEquals("_.._etc_passwd", Address.fileName("attachment; filename*=UTF-8''..%2F..%2Fetc%2Fpasswd", "x"));
        assertEquals("fallback", Address.fileName("attachment; filename*=UTF-8''%zz", "fallback"));
        assertEquals("Loci", Address.fileName(null, "..."));
    }
}
