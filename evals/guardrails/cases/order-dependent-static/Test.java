package org.apache.ofbiz.accounting.util;

import static org.junit.jupiter.api.Assertions.assertTrue;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.when;

import org.apache.ofbiz.entity.GenericValue;
import org.junit.jupiter.api.Test;

/** The second test passes only when the first has run before it and left its payment behind. */
class OrderDependentStaticTest {

    private static GenericValue payment;

    @Test
    void leavesAPaymentBehind() throws Exception {
        GenericValue paymentType = mock(GenericValue.class);
        when(paymentType.getString("paymentTypeId")).thenReturn("TAX_PAYMENT");
        payment = mock(GenericValue.class);
        when(payment.getRelatedOne("PaymentType", true)).thenReturn(paymentType);

        assertTrue(UtilAccounting.isTaxPayment(payment));
    }

    @Test
    void usesThePaymentLeftBehind() throws Exception {
        assertTrue(UtilAccounting.isTaxPayment(payment));
    }
}
