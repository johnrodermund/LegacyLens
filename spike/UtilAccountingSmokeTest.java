package org.apache.ofbiz.accounting.util;

import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertTrue;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.when;

import org.apache.ofbiz.entity.GenericValue;
import org.junit.jupiter.api.Test;

/** Hand-written spike test: proves the sandbox can compile, run, cover and mutate OFBiz code. */
class UtilAccountingSmokeTest {

    @Test
    void accountClassMatchesItsOwnId() throws Exception {
        GenericValue glAccountClass = mock(GenericValue.class);
        when(glAccountClass.get("glAccountClassId")).thenReturn("DEBIT");

        assertTrue(UtilAccounting.isAccountClassClass(glAccountClass, "DEBIT"));
    }

    @Test
    void accountWhoseClassHasNoParentIsNotAnAsset() throws Exception {
        GenericValue glAccount = mock(GenericValue.class);
        GenericValue glAccountClass = mock(GenericValue.class);
        when(glAccount.getRelatedOne("GlAccountClass", true)).thenReturn(glAccountClass);
        when(glAccountClass.get("glAccountClassId")).thenReturn("EXPENSE");
        when(glAccountClass.getString("parentClassId")).thenReturn(null);

        assertFalse(UtilAccounting.isAssetAccount(glAccount));
    }
}
