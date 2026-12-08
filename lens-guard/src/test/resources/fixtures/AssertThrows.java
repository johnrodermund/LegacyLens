package org.apache.ofbiz.accounting.util;

import static org.junit.jupiter.api.Assertions.*;
import static org.mockito.Mockito.*;

import org.apache.ofbiz.entity.GenericValue;
import org.junit.jupiter.api.*;
import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.ValueSource;

class AssertThrows {
    @Test
    void throwsOnNullType() {
        GenericValue payment = mock(GenericValue.class);
        assertThrows(NullPointerException.class, () -> UtilAccounting.isPaymentType(payment, null));
    }
}
