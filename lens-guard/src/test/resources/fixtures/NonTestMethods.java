package org.apache.ofbiz.accounting.util;

import static org.junit.jupiter.api.Assertions.*;
import static org.mockito.Mockito.*;

import org.apache.ofbiz.entity.GenericValue;
import org.junit.jupiter.api.*;
import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.ValueSource;

class NonTestMethods {
    private GenericValue payment;

    @BeforeEach
    void setUp() {
        payment = mock(GenericValue.class);
    }

    @Test
    void plain() throws Exception {
        assertFalse(UtilAccounting.isTaxPayment(null));
    }

    @ParameterizedTest
    @ValueSource(strings = {"RECEIPT", "DISBURSEMENT"})
    void parameterized(String type) throws Exception {
        assertFalse(UtilAccounting.isPaymentType(null, type));
    }

    @RepeatedTest(2)
    void repeated() throws Exception {
        assertFalse(UtilAccounting.isReceipt(null));
    }

    private boolean helper() {
        return true;
    }
}
