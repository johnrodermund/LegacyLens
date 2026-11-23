package dev.legacylens.guard;

import java.io.FileDescriptor;
import java.io.FileOutputStream;
import java.io.IOException;
import java.io.PrintStream;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Set;

import com.fasterxml.jackson.core.JsonProcessingException;
import com.fasterxml.jackson.databind.ObjectMapper;
import com.github.javaparser.ParseProblemException;
import com.github.javaparser.ast.CompilationUnit;

/**
 * {@code java -jar lens-guard.jar inspect <file> --target <FQCN>} prints a JSON report.
 * {@code java -jar lens-guard.jar prune <file> --drop m1,m2} prints the source without those test methods.
 * {@code java -jar lens-guard.jar merge <base> --add <extra>} prints base with extra's test methods added.
 * Exit codes: 0 result on stdout, 2 the source does not parse, 64 bad usage (sysexits EX_USAGE).
 */
public final class Main {

    static final int OK = 0;
    static final int PARSE_ERROR = 2;
    static final int USAGE = 64;

    private static final String USAGE_TEXT = """
            usage: lens-guard inspect <file> --target <FQCN>
                   lens-guard prune <file> --drop <method>[,<method>...]
                   lens-guard merge <base> --add <extra>""";

    private Main() {}

    public static void main(String[] args) {
        // System.out uses the platform charset. Sources are UTF-8 whatever the locale says.
        PrintStream out = new PrintStream(new FileOutputStream(FileDescriptor.out), true, StandardCharsets.UTF_8);
        System.exit(run(args, out, System.err));
    }

    /** Returns the exit code instead of exiting, so tests can call it. */
    static int run(String[] args, PrintStream out, PrintStream err) {
        String command = args.length == 4 ? args[0] + " " + args[2] : "";
        if (!command.equals("inspect --target") && !command.equals("prune --drop")
                && !command.equals("merge --add")) {
            err.println(USAGE_TEXT);
            return USAGE;
        }
        String source;
        String extra = null;
        try {
            source = read(args[1]);
            if (args[0].equals("merge")) {
                extra = read(args[3]);
            }
        } catch (IOException e) {
            err.println("cannot read: " + e);
            return USAGE;
        }

        try {
            if (args[0].equals("inspect")) {
                out.println(inspect(source, args[3]));
            } else if (args[0].equals("merge")) {
                out.print(new Merger().merge(source, extra));
                out.flush();
            } else {
                out.print(new Pruner().prune(source, Set.copyOf(List.of(args[3].split(",")))));
                out.flush();
            }
            return OK;
        } catch (ParseProblemException e) {
            err.println("does not parse: " + e.getMessage());
            return PARSE_ERROR;
        } catch (IllegalArgumentException e) {
            err.println(e.getMessage());
            return USAGE;
        }
    }

    private static String read(String path) throws IOException {
        return Files.readString(Path.of(path), StandardCharsets.UTF_8);
    }

    private static String inspect(String source, String target) {
        Inspector inspector = new Inspector();
        CompilationUnit cu = inspector.parse(source);
        Map<String, Object> report = new LinkedHashMap<>();
        report.put("testClass", Inspector.testClassName(cu));
        report.put("methods", inspector.inspect(cu, target));
        try {
            return new ObjectMapper().writeValueAsString(report);
        } catch (JsonProcessingException e) {
            throw new IllegalStateException("a report of strings and booleans always serializes", e);
        }
    }
}
