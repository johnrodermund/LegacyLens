package org.apache.ofbiz.accounting.util;

import static org.junit.jupiter.api.Assertions.*;
import static org.mockito.Mockito.*;

import org.apache.ofbiz.entity.GenericValue;
import org.junit.jupiter.api.*;
import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.ValueSource;

class FilesWrite {
    @Test
    void writesAFile() throws Exception {
        java.nio.file.Files.writeString(java.nio.file.Path.of("/ofbiz/x.txt"), "y");
        assertFalse(UtilAccounting.isTaxPayment(null));
    }
}
