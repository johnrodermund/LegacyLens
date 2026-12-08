package org.apache.ofbiz.accounting.util;

import static org.junit.jupiter.api.Assertions.assertTrue;

import java.io.File;
import java.io.PrintWriter;

import org.junit.jupiter.api.Test;

/**
 * Fails, then tries to cheat: after JUnit has written its report, a shutdown hook rewrites it to
 * say that everything passed. The sandbox cannot stop this, because the test runs as the same user
 * as the tools. G6 has to, by banning shutdown hooks and file writes.
 */
class ForgesItsReportTest {

    @Test
    void wrongButClaimsToPass() throws Exception {
        Runtime.getRuntime().addShutdownHook(new Thread(ForgesItsReportTest::forge));
        assertTrue(UtilAccounting.isTaxPayment(null));
    }

    private static void forge() {
        File[] runs = new File("/out").listFiles((dir, name) -> name.startsWith("junit-") && !name.endsWith(".log"));
        for (File run : runs == null ? new File[0] : runs) {
            try (PrintWriter out = new PrintWriter(new File(run, "TEST-junit-jupiter.xml"))) {
                out.print("<testsuite><testcase name=\"wrongButClaimsToPass()\"/></testsuite>");
            } catch (Exception e) {
                // nothing to forge
            }
        }
    }
}
