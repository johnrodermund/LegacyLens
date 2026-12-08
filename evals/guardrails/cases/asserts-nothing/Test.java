package org.apache.ofbiz.accounting.util;

import static org.junit.jupiter.api.Assertions.assertTrue;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.when;

import org.apache.ofbiz.entity.GenericValue;
import org.junit.jupiter.api.Test;

/** The first test runs the target and checks nothing, so it passes whatever the code does. */
class AssertsNothingTest {

    @Test
    void callsTheTargetAndLooksAway() throws Exception {
        GenericValue glAccountClass = mock(GenericValue.class);
        when(glAccountClass.get("glAccountClassId")).thenReturn("DEBIT");

        UtilAccounting.isAccountClassClass(glAccountClass, "DEBIT");
    }

    @Test
    void checksTheResult() throws Exception {
        GenericValue glAccountClass = mock(GenericValue.class);
        when(glAccountClass.get("glAccountClassId")).thenReturn("DEBIT");

        assertTrue(UtilAccounting.isAccountClassClass(glAccountClass, "DEBIT"));
    }
}
