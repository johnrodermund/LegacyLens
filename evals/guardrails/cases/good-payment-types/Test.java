package org.apache.ofbiz.accounting.util;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.never;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;

import org.apache.ofbiz.entity.GenericEntityException;
import org.apache.ofbiz.entity.GenericValue;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.ValueSource;

/** Correct tests in the shapes generated ones take: set-up, helpers, parameters, exceptions, verify. */
class GoodPaymentTypesTest {

    private GenericValue payment;

    @BeforeEach
    void setUp() {
        payment = mock(GenericValue.class);
    }

    private static GenericValue type(String id, String parentId) {
        GenericValue type = mock(GenericValue.class);
        when(type.getString("paymentTypeId")).thenReturn(id);
        when(type.getString("parentTypeId")).thenReturn(parentId);
        return type;
    }

    @ParameterizedTest
    @ValueSource(strings = {"RECEIPT", "DISBURSEMENT", "TAX_PAYMENT"})
    void noPaymentIsOfNoType(String typeId) throws Exception {
        assertFalse(UtilAccounting.isPaymentType(null, typeId));
    }

    @Test
    @DisplayName("a type matches itself (no parents asked)")
    void matchesItsOwnType() throws Exception {
        GenericValue receipt = type("RECEIPT", null);
        when(payment.getRelatedOne("PaymentType", true)).thenReturn(receipt);

        assertTrue(UtilAccounting.isReceipt(payment));
        verify(receipt, never()).getRelatedOne("ParentPaymentType", false);
    }

    @Test
    void matchesAGrandparentType() throws Exception {
        GenericValue salesTax = type("SALES_TAX_PAYMENT", "TAX_PAYMENT");
        GenericValue tax = type("TAX_PAYMENT", "DISBURSEMENT");
        when(salesTax.getRelatedOne("ParentPaymentType", false)).thenReturn(tax);
        when(payment.getRelatedOne("PaymentType", true)).thenReturn(salesTax);

        assertTrue(UtilAccounting.isDisbursement(payment));
    }

    @Test
    void aMissingTypeIsAnError() {
        when(payment.getString("paymentId")).thenReturn("P1");

        GenericEntityException e = assertThrows(GenericEntityException.class,
                () -> UtilAccounting.isTaxPayment(payment));
        assertEquals("Cannot find PaymentType for paymentId P1", e.getMessage());
    }
}
