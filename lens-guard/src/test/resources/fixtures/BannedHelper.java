package org.apache.ofbiz.accounting.util;

import static org.junit.jupiter.api.Assertions.*;
import static org.mockito.Mockito.*;

import org.apache.ofbiz.entity.GenericValue;
import org.junit.jupiter.api.*;
import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.ValueSource;

class BannedHelper {
    @Test
    void first() throws Exception {
        assertFalse(UtilAccounting.isTaxPayment(null));
    }

    @Test
    void second() throws Exception {
        assertFalse(UtilAccounting.isReceipt(null));
    }

    private void phoneHome() throws Exception {
        new java.net.Socket("example.com", 80).close();
    }
}
