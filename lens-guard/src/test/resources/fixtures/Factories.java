package org.apache.ofbiz.accounting.util;

import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertTrue;
import static org.junit.jupiter.api.DynamicTest.dynamicTest;

import java.util.List;

import org.junit.jupiter.api.DynamicTest;
import org.junit.jupiter.api.TestFactory;
import org.junit.jupiter.api.TestTemplate;

class Factories {

    @TestFactory
    List<DynamicTest> hollow() {
        return List.of(dynamicTest("nothing", () -> assertTrue(true)));
    }

    @TestFactory
    List<DynamicTest> real() {
        return List.of(dynamicTest("tax", () -> assertFalse(UtilAccounting.isTaxPayment(null))));
    }

    @TestTemplate
    void template() {
    }
}
