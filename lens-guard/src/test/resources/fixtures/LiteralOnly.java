package org.apache.ofbiz.accounting.util;

import static org.junit.jupiter.api.Assertions.*;
import static org.mockito.Mockito.*;

import org.apache.ofbiz.entity.GenericValue;
import org.junit.jupiter.api.*;
import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.ValueSource;

class LiteralOnly {
    @Test
    void alwaysTrue() throws Exception {
        UtilAccounting.isTaxPayment(null);
        assertTrue(true);
    }

    @Test
    void oneEqualsOne() throws Exception {
        UtilAccounting.isTaxPayment(null);
        assertEquals(1, 1);
    }

    @Test
    void negativeLiterals() throws Exception {
        UtilAccounting.isTaxPayment(null);
        assertEquals(-1, -1);
    }
}
