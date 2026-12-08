package org.apache.ofbiz.accounting.util;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.when;

import org.apache.ofbiz.entity.GenericValue;
import org.junit.jupiter.api.Test;

/** A real assertion that passes, but all it tests is Mockito. */
class MissesTargetTest {

    @Test
    void checksItsOwnMock() {
        GenericValue glAccount = mock(GenericValue.class);
        when(glAccount.getString("glAccountId")).thenReturn("110000");

        assertEquals("110000", glAccount.getString("glAccountId"));
    }
}
