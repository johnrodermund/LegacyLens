"""Chunking the OFBiz corpus. The files under tests/data/chunk are copied from the pinned OFBiz
commit (the XML ones cut down to a few elements); line numbers here were counted by hand."""

from pathlib import Path

import pytest

from legacy_lens.retrieval.chunk import Chunk, chunk_file, chunk_groovy, chunk_java, chunk_xml, corpus_files

DATA = Path(__file__).parent / "data" / "chunk"


def read(name: str) -> str:
    return (DATA / name).read_text(encoding="utf-8")


def by_name(chunks: list[Chunk]) -> dict[str, Chunk]:
    return {c.name: c for c in chunks}


def lines(text: str, start: int, end: int) -> str:
    return "\n".join(text.split("\n")[start - 1:end])


def test_java_methods_and_header():
    text = read("GeneralLedgerServices.java")
    chunks = chunk_java("applications/accounting/GeneralLedgerServices.java", text)
    assert [(c.kind, c.name) for c in chunks] == [
        ("class_header", "GeneralLedgerServices"),
        ("java_method", "GeneralLedgerServices.createUpdateCostCenter"),
        ("java_method", "GeneralLedgerServices.calculateCostCenterTotal"),
    ]
    header = chunks[0]
    assert (header.start_line, header.end_line) == (1, 36)
    assert "package org.apache.ofbiz.accounting.ledger;" in header.text
    assert "import org.apache.ofbiz.service.ServiceUtil;" in header.text
    assert "public class GeneralLedgerServices {" in header.text
    assert "private static final String MODULE" in header.text
    assert "dispatcher.runSync" not in header.text, "method bodies are not in the header"
    assert all(c.path == "applications/accounting/GeneralLedgerServices.java" for c in chunks)


def test_lines_are_one_based_and_inclusive():
    text = read("GeneralLedgerServices.java")
    total = by_name(chunk_java("G.java", text))["GeneralLedgerServices.calculateCostCenterTotal"]
    assert (total.start_line, total.end_line) == (70, 79)
    assert total.text == lines(text, 70, 79).strip()


def test_java_overloads_are_separate_chunks():
    text = read("AccountingException.java")
    chunks = chunk_java("A.java", text)
    ctors = [c for c in chunks if c.kind == "java_method"]
    assert [c.name for c in ctors] == ["AccountingException.AccountingException"] * 4
    assert [(c.start_line, c.end_line) for c in ctors] == [(34, 36), (38, 40), (42, 44), (46, 48)]
    header = chunks[0]
    assert header.kind == "class_header" and (header.start_line, header.end_line) == (1, 32)
    assert "Accounting Exceptions are to be distinguished" in header.text


def test_javadoc_belongs_to_its_method():
    text = "class T {\n    /** Adds. */\n    @Deprecated\n    int add(int a) { return a; }\n}\n"
    method = by_name(chunk_java("T.java", text))["T.add"]
    assert (method.start_line, method.end_line) == (2, 4)
    assert method.text.startswith("/** Adds. */")


def test_nested_and_interface_methods():
    text = ("public interface Delegator {\n    String getDelegatorName();\n"
            "    class Inner {\n        void run() {}\n    }\n}\n")
    names = [c.name for c in chunk_java("Delegator.java", text) if c.kind == "java_method"]
    assert names == ["Delegator.getDelegatorName", "Inner.run"]


def test_entity_and_view_entity():
    text = read("accounting-entitymodel.xml")
    chunks = chunk_xml("applications/datamodel/entitydef/accounting-entitymodel.xml", text)
    assert [(c.kind, c.name, c.start_line, c.end_line) for c in chunks] == [
        ("entity", "Budget", 24, 41),
        ("entity", "BudgetAttribute", 42, 57),
        ("entity", "FinAccountAndRole", 58, 69),
        ("entity", "FinAccountTransSum", 70, 78),
    ]
    assert chunks[2].text.startswith("<view-entity entity-name=\"FinAccountAndRole\"")
    assert chunks[2].text.endswith("</view-entity>")


def test_service_definitions():
    chunks = chunk_xml("applications/accounting/servicedef/services_ledger.xml", read("services_ledger.xml"))
    assert [(c.kind, c.name, c.start_line, c.end_line) for c in chunks] == [
        ("service", "createGlAccount", 24, 33),
        ("service", "updateGlAccount", 34, 39),
        ("service", "deleteGlAccount", 40, 44),
    ]


def test_minilang_simple_methods():
    chunks = chunk_xml("applications/accounting/minilang/ledger/GeneralLedgerServices.xml",
                       read("GeneralLedgerServices.xml"))
    assert [(c.kind, c.name, c.start_line, c.end_line) for c in chunks] == [
        ("minilang_method", "quickCreateAcctgTransAndEntries", 24, 55),
        ("minilang_method", "calculateGlJournalTrialBalance", 56, 89),
    ]


def test_minilang_map_processors():
    text = ('<simple-map-processors>\n    <simple-map-processor name="createCreditCard">\n'
            '        <process field="cardNumber"><copy/></process>\n    </simple-map-processor>\n'
            '</simple-map-processors>\n')
    assert [(c.kind, c.name, c.start_line, c.end_line) for c in chunk_xml("m.xml", text)] == [
        ("minilang_method", "createCreditCard", 2, 4)]


def test_xml_comments_and_self_closing_elements():
    text = ('<services>\n'
            '    <!-- <service name="commentedOut"> </service> -->\n'
            '    <service name="short" engine="java" location="x" invoke="y"/>\n'
            '    <service name="long">\n        <description>d</description>\n    </service>\n'
            '</services>\n')
    assert [(c.name, c.start_line, c.end_line) for c in chunk_xml("s.xml", text)] == [
        ("short", 3, 3), ("long", 4, 6)]


def test_groovy_methods():
    text = read("AcctgAdminServices.groovy")
    chunks = chunk_groovy("applications/accounting/AcctgAdminServices.groovy", text)
    methods = [(c.name, c.start_line, c.end_line) for c in chunks if c.kind == "groovy_method"]
    assert methods == [
        ("AcctgAdminServices.createPartyAcctgPreference", 35, 48),
        ("AcctgAdminServices.getPartyAccountingPreferences", 50, 91),
        ("AcctgAdminServices.setAcctgCompany", 93, 104),
        ("AcctgAdminServices.updateFXConversion", 106, 141),
        ("AcctgAdminServices.getFXConversion", 143, 176),
        ("AcctgAdminServices.createFuturePeriod", 178, 273),
    ]
    assert by_name(chunks)["AcctgAdminServices.setAcctgCompany"].text == lines(text, 93, 104)


def test_groovy_class_methods_take_their_annotations():
    text = read("AutoAcctgPaymentGatewayTests.groovy")
    chunks = chunk_groovy("AutoAcctgPaymentGatewayTests.groovy", text)
    [method] = [c for c in chunks if c.kind == "groovy_method"]
    assert (method.name, method.start_line, method.end_line) == (
        "AutoAcctgPaymentGatewayTests.testUpdatePaymentGatewayConfig", 30, 44)
    assert method.text.startswith("    @Test\n    void testUpdatePaymentGatewayConfig() {")


def test_groovy_signature_over_several_lines():
    text = ("class Q {\n    static List rows(Delegator delegator, Map filters,\n"
            "            boolean all) {\n        return []\n    }\n}\n")
    [method] = [c for c in chunk_groovy("Q.groovy", text) if c.kind == "groovy_method"]
    assert (method.name, method.start_line, method.end_line) == ("Q.rows", 2, 5)


def test_groovy_header_holds_the_code_outside_methods():
    # Many OFBiz scripts have no methods at all: their callers must still be found.
    text = "package p\n\nimport a.B\n\ncontext.total = B.sum(1, 2)\n"
    [header] = chunk_groovy("applications/x/Screen.groovy", text)
    assert (header.kind, header.name, header.start_line, header.end_line) == ("class_header", "Screen", 1, 5)
    assert "B.sum(1, 2)" in header.text


def test_chunk_file_picks_by_extension():
    assert {c.kind for c in chunk_file("x/A.java", read("AccountingException.java"))} == {
        "class_header", "java_method"}
    assert {c.kind for c in chunk_file("x/s.xml", read("services_ledger.xml"))} == {"service"}
    assert chunk_file("x/readme.txt", "hello") == []


def test_corpus_has_the_spec_folders(tmp_path):
    files = [
        "applications/accounting/src/main/java/org/apache/ofbiz/accounting/A.java",
        "applications/accounting/src/main/groovy/org/apache/ofbiz/accounting/B.groovy",
        "applications/accounting/minilang/ledger/GeneralLedgerServices.xml",
        "applications/accounting/servicedef/services_ledger.xml",
        "applications/order/src/main/java/org/apache/ofbiz/order/C.java",
        "applications/product/src/main/groovy/D.groovy",
        "applications/datamodel/entitydef/accounting-entitymodel.xml",
        "applications/datamodel/entitydef/party-entitymodel.xml",
        "applications/datamodel/entitydef/order-entitymodel.xml",
        "applications/datamodel/entitydef/product-entitymodel.xml",
        "framework/entity/src/main/java/org/apache/ofbiz/entity/Delegator.java",
        "framework/entity/src/main/java/org/apache/ofbiz/entity/GenericValue.java",
        "framework/entity/src/main/java/org/apache/ofbiz/entity/GenericEntity.java",
        "framework/entity/src/main/java/org/apache/ofbiz/entity/util/EntityQuery.java",
        "framework/service/src/main/java/org/apache/ofbiz/service/DispatchContext.java",
        "framework/service/src/main/java/org/apache/ofbiz/service/LocalDispatcher.java",
        "framework/service/src/main/java/org/apache/ofbiz/service/ServiceUtil.java",
        "framework/base/src/main/java/org/apache/ofbiz/base/util/UtilMisc.java",
    ]
    left_out = [
        "applications/datamodel/entitydef/humanres-entitymodel.xml",
        "applications/accounting/widget/AccountingMenus.xml",
        "applications/order/servicedef/services.xml",
        "framework/entity/src/main/java/org/apache/ofbiz/entity/GenericDelegator.java",
        "plugins/x/src/E.java",
        "applications/accounting/README.md",
    ]
    for f in files + left_out:
        (tmp_path / f).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / f).write_text("x")
    assert [p.relative_to(tmp_path).as_posix() for p in corpus_files(tmp_path)] == sorted(files)


def test_corpus_lists_framework_api_that_is_missing(tmp_path):
    # A pinned commit without one of the APIs tests must mock is a broken corpus, not a smaller one.
    (tmp_path / "applications").mkdir()
    with pytest.raises(FileNotFoundError, match="Delegator"):
        corpus_files(tmp_path)
