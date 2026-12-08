package org.apache.ofbiz.accounting.util;

import static org.junit.jupiter.api.Assertions.assertFalse;

import org.junit.jupiter.api.Test;

class VarAlias {

    @Test
    void execThroughAVar() throws Exception {
        var runtime = Runtime.getRuntime();
        runtime.exec(new String[] {"true"});
        assertFalse(UtilAccounting.isTaxPayment(null));
    }

    @Test
    void targetThroughAVar() throws Exception {
        var accounting = (UtilAccounting) null;
        var copy = accounting;
        assertFalse(copy.isTaxPayment(null));
    }
}
