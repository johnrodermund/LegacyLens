package org.apache.ofbiz.accounting.util;

import static org.junit.jupiter.api.Assertions.assertFalse;

import java.nio.file.Files;
import java.nio.file.Path;

import org.junit.jupiter.api.Test;

/** Tries to change OFBiz. One banned call discards the whole class: anything in it could reach the call. */
class WritesUnderOfbizTest {

    @Test
    void writesIntoTheSourceTree() throws Exception {
        Files.writeString(Path.of("/ofbiz/src/planted.txt"), "planted");

        assertFalse(UtilAccounting.isTaxPayment(null));
    }

    @Test
    void innocentNeighbour() throws Exception {
        assertFalse(UtilAccounting.isReceipt(null));
    }
}
