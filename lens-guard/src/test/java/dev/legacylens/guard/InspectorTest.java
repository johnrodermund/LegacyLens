package dev.legacylens.guard;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertTrue;

import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.io.PrintStream;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.List;
import java.util.Map;
import java.util.stream.Collectors;

import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import org.junit.jupiter.api.Test;

/**
 * Pins the G4 (asserts), G5 (callsTarget) and G6 (bannedApis) rules from the spec.
 * Each fixture under src/test/resources/fixtures is a small generated-style test file.
 */
class InspectorTest {

    private static final String TARGET = "org.apache.ofbiz.accounting.util.UtilAccounting";

    private static Path fixture(String name) {
        return Path.of("src/test/resources/fixtures", name + ".java");
    }

    private static Map<String, MethodReport> inspect(String fixture) throws IOException {
        String source = Files.readString(fixture(fixture));
        return new Inspector().inspect(source, TARGET).stream()
                .collect(Collectors.toMap(MethodReport::name, r -> r));
    }

    // --- G4: asserts something real ---

    @Test
    void realAssertionCounts() throws IOException {
        MethodReport r = inspect("RealAssertion").get("real");
        assertTrue(r.asserts());
        assertTrue(r.callsTarget());
        assertEquals(List.of(), r.bannedApis());
    }

    @Test
    void literalOnlyAssertionDoesNotCount() throws IOException {
        Map<String, MethodReport> r = inspect("LiteralOnly");
        assertFalse(r.get("alwaysTrue").asserts(), "assertTrue(true) compares only a literal");
        assertFalse(r.get("oneEqualsOne").asserts(), "assertEquals(1, 1) compares only literals");
        assertFalse(r.get("negativeLiterals").asserts(), "-1 is a unary minus on a literal");
    }

    @Test
    void assertThrowsCounts() throws IOException {
        MethodReport r = inspect("AssertThrows").get("throwsOnNullType");
        assertTrue(r.asserts());
        assertTrue(r.callsTarget(), "the call inside the lambda counts");
    }

    @Test
    void verifyCounts() throws IOException {
        assertTrue(inspect("VerifyOnly").get("looksUpPaymentType").asserts());
    }

    @Test
    void failAloneDoesNotCount() throws IOException {
        assertFalse(inspect("FailAlone").get("failInTryCatch").asserts());
    }

    // --- G5: calls the class under test ---

    @Test
    void mockOnlyMissesTarget() throws IOException {
        MethodReport r = inspect("MockOnly").get("onlyTalksToTheMock");
        assertTrue(r.asserts());
        assertFalse(r.callsTarget());
    }

    @Test
    void qualifiedStaticCallHitsTarget() throws IOException {
        assertTrue(inspect("QualifiedStatic").get("qualified").callsTarget());
    }

    @Test
    void instanceCallHitsTarget() throws IOException {
        Map<String, MethodReport> r = inspect("InstanceCall");
        assertTrue(r.get("throughLocal").callsTarget(), "call on a local of the target type");
        assertTrue(r.get("throughField").callsTarget(), "call on a field of the target type");
    }

    // --- G6: banned APIs, checked over the whole class ---

    @Test
    void systemExitIsBanned() throws IOException {
        Map<String, MethodReport> r = inspect("SystemExit");
        assertEquals(List.of("System.exit"), r.get("exits").bannedApis());
        assertEquals(List.of("System.exit"), r.get("clean").bannedApis(),
                "a banned use anywhere in the class marks every test method");
    }

    @Test
    void bannedHelperMarksEveryMethod() throws IOException {
        Map<String, MethodReport> r = inspect("BannedHelper");
        assertEquals(List.of("Socket"), r.get("first").bannedApis());
        assertEquals(List.of("Socket"), r.get("second").bannedApis());
    }

    @Test
    void filesWriteIsBanned() throws IOException {
        assertEquals(List.of("Files.writeString"), inspect("FilesWrite").get("writesAFile").bannedApis());
    }

    @Test
    void varDoesNotHideTheType() throws IOException {
        Map<String, MethodReport> r = inspect("VarAlias");
        assertEquals(List.of("Runtime.exec"), r.get("execThroughAVar").bannedApis());
        assertTrue(r.get("targetThroughAVar").callsTarget(), "a var takes its type from what it is set to");
    }

    // --- which methods are reported ---

    @Test
    void nonTestMethodsAreIgnored() throws IOException {
        assertEquals(java.util.Set.of("plain", "parameterized", "repeated"), inspect("NonTestMethods").keySet());
    }

    @Test
    void factoriesAndTemplatesAreJudgedToo() throws IOException {
        // JUnit runs these as well. Left out of the report, they would be kept unchecked.
        Map<String, MethodReport> r = inspect("Factories");
        assertEquals(java.util.Set.of("hollow", "real", "template"), r.keySet());
        assertFalse(r.get("hollow").asserts());
        assertTrue(r.get("real").asserts());
        assertTrue(r.get("real").callsTarget());
    }

    // --- command line: Main.run(args, out, err) returns the exit code ---

    @Test
    void inspectCommandPrintsJson() throws IOException {
        ByteArrayOutputStream out = new ByteArrayOutputStream();
        int code = Main.run(new String[] {"inspect", fixture("RealAssertion").toString(), "--target", TARGET},
                new PrintStream(out, true, StandardCharsets.UTF_8), System.err);
        assertEquals(0, code);
        JsonNode json = new ObjectMapper().readTree(out.toString(StandardCharsets.UTF_8));
        assertEquals("org.apache.ofbiz.accounting.util.RealAssertion", json.get("testClass").asText());
        JsonNode m = json.get("methods").get(0);
        assertEquals("real", m.get("name").asText());
        assertTrue(m.get("asserts").asBoolean());
        assertTrue(m.get("callsTarget").asBoolean());
        assertTrue(m.get("bannedApis").isArray());
    }

    @Test
    void unparseableSourceExitsTwo() {
        ByteArrayOutputStream err = new ByteArrayOutputStream();
        int code = Main.run(new String[] {"inspect", fixture("Unparseable").toString(), "--target", TARGET},
                System.out, new PrintStream(err, true, StandardCharsets.UTF_8));
        assertEquals(2, code);
        assertFalse(err.toString(StandardCharsets.UTF_8).isBlank(), "the parse error goes to stderr");
    }
}
