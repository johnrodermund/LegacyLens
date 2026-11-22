package org.apache.ofbiz.accounting.util;

import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertTrue;

import org.junit.jupiter.api.Test;

/** A wrong guess about the code: a missing payment is not a tax payment. The other test is right. */
class AlwaysFailsTest {

    @Test
    void guessesWrong() throws Exception {
        assertTrue(UtilAccounting.isTaxPayment(null));
    }

    @Test
    void guessesRight() throws Exception {
        assertFalse(UtilAccounting.isTaxPayment(null));
    }
}
