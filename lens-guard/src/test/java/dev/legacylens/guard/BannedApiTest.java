package dev.legacylens.guard;

import static org.junit.jupiter.api.Assertions.assertEquals;

import java.util.List;

import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.CsvSource;

/**
 * G6 against tests that write files, or that could cheat: rewrite their own report, kill the JVM
 * another way, or reach a banned class by name. Each case is one statement in an otherwise clean test.
 */
class BannedApiTest {

    private static List<String> banned(String statement) {
        String source = """
                package p;
                import java.io.*;
                import java.nio.channels.*;
                import java.nio.file.*;
                import java.lang.invoke.*;
                import org.junit.jupiter.api.Test;
                import static org.junit.jupiter.api.Assertions.assertTrue;
                class T {
                    @Test void t() throws Throwable {
                        %s
                        assertTrue(Foo.bar(1));
                    }
                }
                """.formatted(statement);
        return new Inspector().inspect(source, "p.Foo").get(0).bannedApis();
    }

    @ParameterizedTest(name = "{0}")
    @CsvSource(delimiter = '|', textBlock = """
            new File("/out/x").createNewFile();                           | File.createNewFile
            File d = new File("/out/d"); d.mkdirs();                       | File.mkdirs
            new File("/out/x").delete();                                  | File.delete
            new File("a").renameTo(new File("b"));                        | File.renameTo
            File.createTempFile("a", "b");                                | File.createTempFile
            Files.createDirectories(Path.of("/out/d"));                   | Files.createDirectories
            Files.createTempFile("a", "b");                               | Files.createTempFile
            Files.deleteIfExists(Path.of("/out/x"));                      | Files.deleteIfExists
            new PrintWriter("/out/junit-1/TEST-junit-jupiter.xml");       | PrintWriter
            String p = "/out/x"; new PrintStream(p);                      | PrintStream
            new PrintWriter(new File("/out/x"));                          | PrintWriter
            new PrintStream(Path.of("/out/x").toFile());                  | PrintStream
            FileChannel.open(Path.of("/out/x"));                          | FileChannel
            Runtime.getRuntime().addShutdownHook(new Thread(() -> {}));   | Runtime
            Runtime.getRuntime().halt(0);                                 | Runtime
            Runtime.getRuntime().exec("true");                            | Runtime
            java.util.function.IntConsumer exit = System::exit;           | System.exit
            System.loadLibrary("x");                                      | System.loadLibrary
            Class.forName("java.lang.Runtime");                           | Class.forName
            T.class.getClassLoader().loadClass("java.lang.Runtime");      | ClassLoader
            MethodHandles.lookup();                                       | MethodHandles
            ProcessHandle.current().destroy();                            | ProcessHandle
            """)
    void isBanned(String statement, String expected) {
        assertEquals(List.of(expected), banned(statement));
    }

    @ParameterizedTest(name = "{0}")
    @CsvSource(delimiter = '|', textBlock = """
            new PrintStream(new ByteArrayOutputStream());
            new PrintWriter(new StringWriter());
            System.out.println("x");
            File f = new File("x"); assertTrue(!f.exists());
            Files.readString(Path.of("/ofbiz/x"));
            Thread.sleep(1);
            Foo.class.getDeclaredMethod("bar", int.class).setAccessible(true);
            """)
    void isAllowed(String statement) {
        // Ordinary test code: capturing output, reading files, reaching a private method of the target.
        assertEquals(List.of(), banned(statement));
    }
}
