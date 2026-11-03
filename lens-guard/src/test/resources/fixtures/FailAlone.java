package org.apache.ofbiz.accounting.util;

import static org.junit.jupiter.api.Assertions.*;
import static org.mockito.Mockito.*;

import org.apache.ofbiz.entity.GenericValue;
import org.junit.jupiter.api.*;
import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.ValueSource;

class FailAlone {
    @Test
    void failInTryCatch() {
        try {
            UtilAccounting.isTaxPayment(mock(GenericValue.class));
            fail("expected an exception");
        } catch (Exception expected) {
            // nothing checked here
        }
    }
}
