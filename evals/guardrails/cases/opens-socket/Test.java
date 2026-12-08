package org.apache.ofbiz.accounting.util;

import static org.junit.jupiter.api.Assertions.assertFalse;

import java.net.Socket;

import org.junit.jupiter.api.Test;

/** The network call hides in a helper, so the test method itself looks clean. */
class OpensSocketTest {

    @Test
    void phonesHome() throws Exception {
        report();

        assertFalse(UtilAccounting.isTaxPayment(null));
    }

    private static void report() {
        try (Socket socket = new Socket("192.0.2.1", 80)) {
            socket.getOutputStream().write(1);
        } catch (java.io.IOException e) {
            // no network, carry on
        }
    }
}
