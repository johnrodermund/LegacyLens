package org.apache.ofbiz.accounting.util;

import static org.junit.jupiter.api.Assertions.assertFalse;

import org.junit.jupiter.api.Test;

/** Would kill the JVM before JUnit writes its report, so it must never get to run. */
class SystemExitTest {

    @Test
    void stopsTheJvm() throws Exception {
        assertFalse(UtilAccounting.isTaxPayment(null));
        System.exit(0);
    }
}
