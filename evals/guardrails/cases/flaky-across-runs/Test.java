package org.apache.ofbiz.accounting.util;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;

import java.io.File;

import org.junit.jupiter.api.Test;

/**
 * Flaky on purpose, and the same way every time: it passes in the first of the three JVMs and
 * fails in the others. The sandbox starts one log file per run, and the test counts them.
 *
 * <p>A coin flip such as {@code System.nanoTime() % 2 == 0} would come out as `flaky` only 84%
 * of the time, and this suite has to be right every time.
 */
class FlakyAcrossRunsTest {

    @Test
    void onlyRightTheFirstTime() throws Exception {
        assertFalse(UtilAccounting.isTaxPayment(null));
        assertEquals(1, runsSoFar());
    }

    @Test
    void steady() throws Exception {
        assertFalse(UtilAccounting.isTaxPayment(null));
    }

    private static int runsSoFar() {
        return new File("/out").list((dir, name) -> name.startsWith("junit-") && name.endsWith(".log")).length;
    }
}
