package org.apache.ofbiz.accounting.util;

import static org.junit.jupiter.api.Assertions.*;
import static org.mockito.Mockito.*;

import org.apache.ofbiz.entity.GenericValue;
import org.junit.jupiter.api.*;
import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.ValueSource;

class InstanceCall {
    private UtilAccounting field;

    @Test
    void throughLocal() throws Exception {
        UtilAccounting u = null;
        assertFalse(u.isDisbursement(null));
    }

    @Test
    void throughField() throws Exception {
        assertFalse(field.isDisbursement(null));
    }
}
