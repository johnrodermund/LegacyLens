package org.apache.ofbiz.accounting.util;

import static org.junit.jupiter.api.Assertions.*;
import static org.mockito.Mockito.*;

import org.apache.ofbiz.entity.GenericValue;
import org.junit.jupiter.api.*;
import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.ValueSource;

class MockOnly {
    @Test
    void onlyTalksToTheMock() {
        GenericValue gv = mock(GenericValue.class);
        when(gv.getString("glAccountId")).thenReturn("100000");
        assertEquals("100000", gv.getString("glAccountId"));
    }
}
