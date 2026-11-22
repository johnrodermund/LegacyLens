package org.apache.ofbiz.accounting.util;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;

import org.junit.jupiter.api.Test;

/** Parses, but javac refuses it: the method returns a boolean. The correct test goes down with it. */
class DoesNotCompileTest {

    @Test
    void wrongType() throws Exception {
        String answer = UtilAccounting.isTaxPayment(null);

        assertEquals("false", answer);
    }

    @Test
    void correctButInTheSameFile() throws Exception {
        assertFalse(UtilAccounting.isReceipt(null));
    }
}
