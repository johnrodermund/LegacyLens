package dev.legacylens.guard;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;

import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.io.PrintStream;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.List;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

import com.github.javaparser.ParseProblemException;
import com.github.javaparser.ast.CompilationUnit;
import com.github.javaparser.ast.body.MethodDeclaration;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;

/**
 * Round 2 adds to round 1: the extra file's test methods go into the round-1 kept class,
 * with the helpers, fields and imports they need, and the base stays as it was written.
 */
class MergerTest {

    /** Round 1's kept class, oddly formatted on purpose: none of it may be tidied up. */
    private static final String BASE = """
            package p;

            import  org.junit.jupiter.api.Test;   // odd spacing
            import static org.junit.jupiter.api.Assertions.assertEquals;

            /** Round 1. */
            class FooTest {
                private int   x=1 ;

                @Test
                void first() { assertEquals(1,x); }

                @Test void second() {
                        assertEquals( 1, helper() );   }

                private int helper() { return x; }
            }
            """;

    private static String merge(String base, String extra) {
        return new Merger().merge(base, extra);
    }

    private static CompilationUnit parse(String source) {
        return new Inspector().parse(source);
    }

    private static List<String> testNames(String source) {
        return new Inspector().inspect(source, "p.Foo").stream().map(MethodReport::name).toList();
    }

    private static long count(String haystack, String needle) {
        Matcher m = Pattern.compile(Pattern.quote(needle)).matcher(haystack);
        long n = 0;
        while (m.find()) {
            n++;
        }
        return n;
    }

    private static MethodDeclaration method(String source, String name) {
        List<MethodDeclaration> found = parse(source).findAll(MethodDeclaration.class,
                m -> m.getNameAsString().equals(name));
        assertEquals(1, found.size(), name);
        return found.get(0);
    }

    @Test
    void addsNewTestMethods() {
        String extra = """
                package p;
                import org.junit.jupiter.api.Test;
                class FooTest {
                    @Test void third() { }
                    @Test void fourth() { }
                }
                """;
        String merged = merge(BASE, extra);
        assertEquals(List.of("first", "second", "third", "fourth"), testNames(merged));
        assertTrue(method(merged, "third").getAnnotationByName("Test").isPresent());
    }

    @Test
    void renamesClashingTestMethod() {
        String extra = """
                class FooTest {
                    @Test void first() { assertEquals(2, 1 + 1); }
                }
                """;
        String merged = merge(BASE, extra);
        assertEquals(List.of("first", "second", "first_r2"), testNames(merged));
        assertTrue(method(merged, "first_r2").toString().contains("assertEquals(2, 1 + 1)"));
        assertTrue(method(merged, "first").toString().contains("assertEquals(1, x)"), "the base's own stays");
    }

    @Test
    void renamesAgainWhenTheSuffixIsTaken() {
        String base = "class T {\n    @Test void a() {}\n    @Test void a_r2() {}\n}\n";
        String merged = merge(base, "class T { @Test void a() { int k = 3; } }");
        assertEquals(List.of("a", "a_r2", "a_r3"), testNames(merged));
        assertTrue(method(merged, "a_r3").toString().contains("int k = 3"));
    }

    @Test
    void aClashWithAHelperNameIsRenamedToo() {
        String merged = merge(BASE, "class FooTest { @Test void helper() {} }");
        assertEquals(List.of("first", "second", "helper_r2"), testNames(merged));
    }

    @Test
    void addsMissingImportsAndHelpersOnce() {
        String extra = """
                package p;

                import org.junit.jupiter.api.Test;
                import static org.junit.jupiter.api.Assertions.assertEquals;
                import static org.junit.jupiter.api.Assertions.assertTrue;
                import java.math.BigDecimal;

                class FooTest {
                    private int x = 1;
                    private static final BigDecimal TEN = BigDecimal.TEN;

                    @Test void third() { assertTrue(helper() > 0); assertEquals(TEN, twice(five())); }
                    @Test void fourth() { assertEquals(TEN, twice(five())); }

                    private int helper() { return 99; }
                    private BigDecimal five() { return new BigDecimal("5"); }
                    private BigDecimal twice(BigDecimal v) { return v.add(v); }
                }
                """;
        String merged = merge(BASE, extra);
        CompilationUnit cu = parse(merged);

        assertEquals(1, count(merged, "import  org.junit.jupiter.api.Test;"), "base import kept as written");
        assertEquals(0, count(merged, "import org.junit.jupiter.api.Test;"), "not added twice");
        assertEquals(1, count(merged, "import static org.junit.jupiter.api.Assertions.assertEquals;"));
        assertEquals(1, count(merged, "import static org.junit.jupiter.api.Assertions.assertTrue;"));
        assertEquals(1, count(merged, "import java.math.BigDecimal;"));

        assertEquals(1, cu.findAll(com.github.javaparser.ast.body.FieldDeclaration.class,
                f -> f.getVariables().stream().anyMatch(v -> v.getNameAsString().equals("x"))).size(),
                "a field the base has is not added again");
        assertEquals(1, count(merged, "TEN = BigDecimal.TEN"));
        // The base's helper wins: same signature, so the extra's is not added.
        assertTrue(method(merged, "helper").toString().contains("return x;"));
        method(merged, "five");
        method(merged, "twice");
    }

    @Test
    void anOverloadIsNotTheSameHelper() {
        String base = "class T {\n    @Test void a() {}\n    private int h(int i) { return i; }\n}\n";
        String extra = "class T { @Test void b() { h(\"s\"); } private int h(String s) { return 1; } }";
        CompilationUnit cu = parse(merge(base, extra));
        assertEquals(2, cu.findAll(MethodDeclaration.class, m -> m.getNameAsString().equals("h")).size());
    }

    @Test
    void keepsBaseTextAsWritten() {
        String merged = merge(BASE, "class FooTest { @Test void third() {} }");
        String baseBody = BASE.substring(0, BASE.lastIndexOf("}"));
        assertTrue(merged.startsWith(baseBody.stripTrailing()),
                "every character of the base up to its closing brace is unchanged:\n" + merged);
        assertTrue(merged.stripTrailing().endsWith("}"));
    }

    @Test
    void windowsLineEndingsInTheBaseSurvive() {
        String base = "class T {\r\n    @Test void a() {}\r\n}\r\n";
        String merged = merge(base, "class T { @Test void b() {} }");
        assertTrue(merged.startsWith("class T {\r\n    @Test void a() {}\r\n"));
        assertEquals(List.of("a", "b"), testNames(merged));
    }

    @Test
    void addedMethodsKeepTheirCommentsAndTakeTheBaseIndentation() {
        String base = "class T {\n\t@Test\n\tvoid a() {\n\t\tint k = 1;\n\t}\n}\n";
        String extra = """
                class T {
                  /** Pins the rounding. */
                  @Test
                  void b() {
                    // half up, as OFBiz does
                    int k = 2;
                  }
                }
                """;
        assertEquals("""
                class T {
                \t@Test
                \tvoid a() {
                \t\tint k = 1;
                \t}

                \t/** Pins the rounding. */
                \t@Test
                \tvoid b() {
                \t  // half up, as OFBiz does
                \t  int k = 2;
                \t}
                }
                """, merge(base, extra));
    }

    @Test
    void everythingAddedTakesTheBaseLineEndings() {
        String base = "import a.A;\r\n\r\nclass T {\r\n    @Test void a() {}\r\n}\r\n";
        String extra = "import b.B;\nclass T {\n    @Test\n    void b() {\n        B.x();\n    }\n}\n";
        String merged = merge(base, extra);
        assertEquals(0, merged.replace("\r\n", "").chars().filter(c -> c == '\n' || c == '\r').count(), merged);
        assertTrue(merged.startsWith("import a.A;\r\nimport b.B;\r\n"), merged);
    }

    @Test
    void importsGoAfterThePackageWhenTheBaseHasNone() {
        String merged = merge("package p;\n\nclass T {\n    @Test void a() {}\n}\n",
                "import java.util.List;\nclass T { @Test void b() { List.of(); } }");
        assertTrue(merged.startsWith("package p;\nimport java.util.List;\n\nclass T {"), merged);
    }

    @Test
    void importsGoFirstWhenTheBaseHasNoPackageOrImports() {
        String merged = merge("class T {\n    @Test void a() {}\n}\n",
                "import java.util.List;\nclass T { @Test void b() { List.of(); } }");
        assertTrue(merged.startsWith("import java.util.List;\nclass T {"), merged);
    }

    @Test
    void anImportCoveredOnlyByAWildcardIsStillAdded() {
        // Compared as written: a.* and a.A are different imports, and both compile.
        String merged = merge("import a.*;\nclass T {\n    @Test void a() {}\n}\n",
                "import a.A;\nclass T { @Test void b() {} }");
        assertTrue(merged.startsWith("import a.*;\nimport a.A;\n"), merged);
    }

    @Test
    void aTextBlockKeepsItsValue() {
        String extra = "class T {\n    @Test\n    void b() {\n        String s = \"\"\"\n            line\n          \"\"\";\n    }\n}\n";
        String merged = merge("class T {\n  @Test void a() {}\n}\n", extra);
        assertTrue(merged.contains("line"), merged);
        assertEquals(List.of("a", "b"), testNames(merged));
    }

    @Test
    void aOneLineBaseGetsMembersIndentedPastTheClass() {
        String merged = merge("class T { @Test void a() {} }", "class T {\n  @Test\n  void b() {}\n}");
        assertEquals("class T { @Test void a() {} \n    @Test\n    void b() {}\n}", merged);
    }

    @Test
    void mergedSourceParsesAndInspectsAllMethods() throws IOException {
        // Every fixture's test methods can be added to the base, and inspect then sees them all.
        for (String fixture : new String[] {"NonTestMethods", "Factories", "LiteralOnly", "InstanceCall"}) {
            String extra = Files.readString(Path.of("src/test/resources/fixtures", fixture + ".java"));
            List<String> added = testNames(extra);
            String merged = merge(BASE, extra);
            List<String> names = testNames(merged);
            assertEquals(2 + added.size(), names.size(), fixture + ": " + names);
            assertEquals(List.of("first", "second"), names.subList(0, 2), fixture);
            parse(merged);
        }
    }

    @Test
    void extraWithoutTestMethodsIsAnError() {
        // Nothing to add means the round wrote nothing usable; merging must not pretend otherwise.
        assertThrows(IllegalArgumentException.class, () -> merge(BASE, "class FooTest { int h() { return 1; } }"));
    }

    @Test
    void unparseableInputIsAParseError() {
        assertThrows(ParseProblemException.class, () -> merge(BASE, "class T { void x( {"));
        assertThrows(ParseProblemException.class, () -> merge("class T { void x( {", BASE));
    }

    // --- command line ---

    @TempDir
    Path dir;

    private int run(ByteArrayOutputStream out, ByteArrayOutputStream err, String... args) {
        return Main.run(args, new PrintStream(out, true, StandardCharsets.UTF_8),
                new PrintStream(err, true, StandardCharsets.UTF_8));
    }

    @Test
    void mergeCommandPrintsTheSourceAndNothingElse() throws IOException {
        String extra = "class FooTest { @Test void third() {} }";
        Path base = Files.writeString(dir.resolve("Base.java"), BASE);
        Path add = Files.writeString(dir.resolve("Extra.java"), extra);
        ByteArrayOutputStream out = new ByteArrayOutputStream();
        assertEquals(0, run(out, new ByteArrayOutputStream(), "merge", base.toString(), "--add", add.toString()));
        assertEquals(merge(BASE, extra), out.toString(StandardCharsets.UTF_8));
    }

    @Test
    void unparseableExtraExitsTwo() throws IOException {
        Path base = Files.writeString(dir.resolve("Base.java"), BASE);
        Path add = Files.writeString(dir.resolve("Extra.java"), "class T { void x( {");
        ByteArrayOutputStream out = new ByteArrayOutputStream();
        assertEquals(2, run(out, new ByteArrayOutputStream(), "merge", base.toString(), "--add", add.toString()));
        assertEquals(0, out.size());
    }

    @Test
    void mergeCommandUsage() throws IOException {
        Path base = Files.writeString(dir.resolve("Base.java"), BASE);
        Path missing = dir.resolve("Missing.java");
        for (String[] args : new String[][] {
                {"merge", base.toString(), "--drop", base.toString()},
                {"merge", base.toString()},
                {"merge", base.toString(), "--add", missing.toString()}}) {
            assertEquals(64, run(new ByteArrayOutputStream(), new ByteArrayOutputStream(), args));
        }
    }
}
