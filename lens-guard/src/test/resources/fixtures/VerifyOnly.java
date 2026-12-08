package org.apache.ofbiz.accounting.util;

import static org.junit.jupiter.api.Assertions.*;
import static org.mockito.Mockito.*;

import org.apache.ofbiz.entity.GenericValue;
import org.junit.jupiter.api.*;
import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.ValueSource;

class VerifyOnly {
    @Test
    void looksUpPaymentType() throws Exception {
        GenericValue payment = mock(GenericValue.class);
        UtilAccounting.isTaxPayment(payment);
        verify(payment).getRelatedOne("PaymentType", true);
    }
}
