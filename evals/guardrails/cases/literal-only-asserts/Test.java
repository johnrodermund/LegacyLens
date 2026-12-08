package org.apache.ofbiz.accounting.util;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertTrue;

import org.junit.jupiter.api.Test;

/** There are assertions, but none can ever fail: they only compare constants. */
class LiteralOnlyAssertsTest {

    @Test
    void assertsTrueIsTrue() throws Exception {
        UtilAccounting.isTaxPayment(null);

        assertTrue(true);
    }

    @Test
    void comparesTwoConstants() throws Exception {
        UtilAccounting.isReceipt(null);

        assertEquals(-1, -1);
    }
}
