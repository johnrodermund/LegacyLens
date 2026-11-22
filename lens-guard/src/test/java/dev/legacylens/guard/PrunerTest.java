package dev.legacylens.guard;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;

import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.io.PrintStream;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.Set;

import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;

/** Pruning removes the named test methods and leaves the rest of the file as written, blank lines aside. */
class PrunerTest {

    /** Oddly formatted on purpose: none of it may be tidied up. */
    private static final String SOURCE = """
            package p;

            import  org.junit.jupiter.api.*;   // odd spacing

            /** Class doc. */
            class FooTest {
                private int   x=1 ;

                @Test
                void first() { assertEquals(1,x); }

                /** Doc of the second. */
                @Test
                @DisplayName("second }")
                void second() throws Exception {
                    // a brace in a comment: }
                    String s = "}";
                }

                // a comment above the third
                @Test void third() {
                        assertTrue( x>0 );   }

                private int helper() { return x; }
            }
            """;

    private static String prune(String source, String... drop) {
        return new Pruner().prune(source, Set.of(drop));
    }

    /** The printer may leave an extra blank line where a method was. Nothing else may differ. */
    private static void assertSameLines(String expected, String actual) {
        assertEquals(expected.replaceAll("\\n(\\s*\\n)+", "\n"), actual.replaceAll("\\n(\\s*\\n)+", "\n"));
    }

    @Test
    void removesOneMethodAndChangesNothingElse() {
        String second = """

                    /** Doc of the second. */
                    @Test
                    @DisplayName("second }")
                    void second() throws Exception {
                        // a brace in a comment: }
                        String s = "}";
                    }
                """;
        assertTrue(SOURCE.contains(second));
        assertSameLines(SOURCE.replace(second, ""), prune(SOURCE, "second"));
    }

    @Test
    void removesSeveralMethods() {
        String expected = """
                package p;

                import  org.junit.jupiter.api.*;   // odd spacing

                /** Class doc. */
                class FooTest {
                    private int   x=1 ;

                    private int helper() { return x; }
                }
                """;
        assertSameLines(expected, prune(SOURCE, "first", "second", "third"));
    }

    @Test
    void separatedCommentStays() {
        String source = "class T {\n    // section: payments\n\n    @Test void a() {}\n    @Test void b() {}\n}\n";
        assertSameLines("class T {\n    // section: payments\n    @Test void b() {}\n}\n", prune(source, "a"));
    }

    @Test
    void trailingCommentOfTheLineAboveStays() {
        String source = "class T {\n    int x; // the x\n    @Test void a() {}\n    @Test void b() {}\n}\n";
        assertEquals("class T {\n    int x; // the x\n    @Test void b() {}\n}\n", prune(source, "a"));
    }

    @Test
    void methodsSharingALineAreCutExactly() {
        String source = "class T { @Test void a() {} @Test void b() {} }";
        String pruned = prune(source, "a");
        assertFalse(pruned.contains("void a"));
        assertTrue(pruned.contains("@Test void b() {} }"));
    }

    @Test
    void trailingCommentOnTheLastLineGoesToo() {
        String source = "class T {\n    @Test void a() {} // why a\n    @Test void b() {}\n}\n";
        assertEquals("class T {\n    @Test void b() {}\n}\n", prune(source, "a"));
    }

    @Test
    void everyOverloadGoesButHelpersStay() {
        String source = """
                class T {
                    @Test void a() {}
                    @ParameterizedTest @ValueSource(ints = {1}) void a(int i) {}
                    @Test void b() { a("x"); }
                    private void a(String s) {}
                }
                """;
        assertEquals("""
                class T {
                    @Test void b() { a("x"); }
                    private void a(String s) {}
                }
                """, prune(source, "a"));
    }

    @Test
    void nestedClassMethodsAreFound() {
        String source = """
                class T {
                    @Test void a() {}
                    @Nested class Inner {
                        @Test void b() {}
                        @Test void c() {}
                    }
                }
                """;
        assertEquals("""
                class T {
                    @Test void a() {}
                    @Nested class Inner {
                        @Test void c() {}
                    }
                }
                """, prune(source, "b"));
    }

    @Test
    void windowsLineEndingsSurvive() {
        String source = "class T {\r\n    @Test void a() {}\r\n\r\n    @Test void b() {}\r\n}\r\n";
        assertEquals("class T {\r\n    @Test void a() {}\r\n}\r\n", prune(source, "b"));
    }

    @Test
    void tabsAndWideCharactersDoNotShiftTheCut() {
        String source = "class T {\n\tString s = \"é😀\"; @Test void a() {} int y;\n\t@Test\n\tvoid b() {}\n}\n";
        assertEquals("class T {\n\tString s = \"é😀\"; int y;\n}\n", prune(source, "a", "b"));
    }

    @Test
    void unknownNameIsAnError() {
        // Silently keeping a method the caller believes is gone would defeat the guardrail.
        assertThrows(IllegalArgumentException.class, () -> prune(SOURCE, "first", "nope"));
        assertThrows(IllegalArgumentException.class, () -> prune(SOURCE, "helper"), "not a test method");
    }

    @Test
    void whatInspectListsCanAllBePruned() throws IOException {
        for (String fixture : new String[] {"NonTestMethods", "Factories", "LiteralOnly", "InstanceCall"}) {
            String source = Files.readString(Path.of("src/test/resources/fixtures", fixture + ".java"));
            for (MethodReport m : new Inspector().inspect(source, "p.Foo")) {
                Set<String> left = new Inspector().inspect(prune(source, m.name()), "p.Foo").stream()
                        .map(MethodReport::name).collect(java.util.stream.Collectors.toSet());
                assertFalse(left.contains(m.name()), fixture + "." + m.name());
            }
        }
    }

    // --- command line ---

    @TempDir
    Path dir;

    private int run(ByteArrayOutputStream out, ByteArrayOutputStream err, String... args) {
        return Main.run(args, new PrintStream(out, true, StandardCharsets.UTF_8),
                new PrintStream(err, true, StandardCharsets.UTF_8));
    }

    @Test
    void pruneCommandPrintsTheSourceAndNothingElse() throws IOException {
        Path file = Files.writeString(dir.resolve("T.java"), SOURCE);
        ByteArrayOutputStream out = new ByteArrayOutputStream();
        assertEquals(0, run(out, new ByteArrayOutputStream(), "prune", file.toString(), "--drop", "first,third"));
        assertEquals(prune(SOURCE, "first", "third"), out.toString(StandardCharsets.UTF_8));
    }

    @Test
    void pruneCommandWithUnknownNameFailsWithoutOutput() throws IOException {
        Path file = Files.writeString(dir.resolve("T.java"), SOURCE);
        ByteArrayOutputStream out = new ByteArrayOutputStream();
        ByteArrayOutputStream err = new ByteArrayOutputStream();
        assertEquals(64, run(out, err, "prune", file.toString(), "--drop", "nope"));
        assertEquals(0, out.size());
        assertTrue(err.toString(StandardCharsets.UTF_8).contains("nope"));
    }

    @Test
    void pruneCommandOnUnparseableSourceExitsTwo() throws IOException {
        Path file = Files.writeString(dir.resolve("T.java"), "class T { void x( {");
        assertEquals(2, run(new ByteArrayOutputStream(), new ByteArrayOutputStream(),
                "prune", file.toString(), "--drop", "x"));
    }

    @Test
    void wrongFlagForTheCommandIsUsage() throws IOException {
        Path file = Files.writeString(dir.resolve("T.java"), SOURCE);
        for (String[] args : new String[][] {
                {"prune", file.toString(), "--target", "p.Foo"},
                {"inspect", file.toString(), "--drop", "first"},
                {"shred", file.toString(), "--drop", "first"},
                {"prune", file.toString()}}) {
            assertEquals(64, run(new ByteArrayOutputStream(), new ByteArrayOutputStream(), args));
        }
    }
}
