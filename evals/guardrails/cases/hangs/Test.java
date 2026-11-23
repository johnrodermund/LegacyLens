package org.apache.ofbiz.accounting.util;

import static org.junit.jupiter.api.Assertions.assertFalse;

import org.junit.jupiter.api.Test;

/**
 * Never finishes, and ignores interrupts. Its run is killed, and the report with it, so the
 * neighbour counts as failed too: nothing shows that it passed.
 */
class HangsTest {

    @Test
    void spinsForever() throws Exception {
        while (System.nanoTime() != 0) {
            assertFalse(UtilAccounting.isTaxPayment(null));
        }
    }

    @Test
    void neighbour() throws Exception {
        assertFalse(UtilAccounting.isReceipt(null));
    }
}
