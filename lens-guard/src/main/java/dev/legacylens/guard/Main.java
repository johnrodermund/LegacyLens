package dev.legacylens.guard;

import java.io.IOException;
import java.io.PrintStream;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

import com.fasterxml.jackson.core.JsonProcessingException;
import com.fasterxml.jackson.databind.ObjectMapper;
import com.github.javaparser.ParseProblemException;
import com.github.javaparser.ast.CompilationUnit;

/**
 * {@code java -jar lens-guard.jar inspect <file> --target <FQCN>}.
 * Exit codes: 0 report on stdout, 2 the source does not parse, 64 bad usage (sysexits EX_USAGE).
 */
public final class Main {

    static final int OK = 0;
    static final int PARSE_ERROR = 2;
    static final int USAGE = 64;

    private static final String USAGE_TEXT = "usage: lens-guard inspect <file> --target <FQCN>";

    private Main() {}

    public static void main(String[] args) {
        System.exit(run(args, System.out, System.err));
    }

    /** Returns the exit code instead of exiting, so tests can call it. */
    static int run(String[] args, PrintStream out, PrintStream err) {
        if (args.length != 4 || !args[0].equals("inspect") || !args[2].equals("--target")) {
            err.println(USAGE_TEXT);
            return USAGE;
        }
        String source;
        try {
            source = Files.readString(Path.of(args[1]), StandardCharsets.UTF_8);
        } catch (IOException e) {
            err.println("cannot read " + args[1] + ": " + e);
            return USAGE;
        }

        Inspector inspector = new Inspector();
        CompilationUnit cu;
        try {
            cu = inspector.parse(source);
        } catch (ParseProblemException e) {
            err.println("does not parse: " + e.getMessage());
            return PARSE_ERROR;
        }
        List<MethodReport> methods = inspector.inspect(cu, args[3]);

        Map<String, Object> report = new LinkedHashMap<>();
        report.put("testClass", Inspector.testClassName(cu));
        report.put("methods", methods);
        try {
            out.println(new ObjectMapper().writeValueAsString(report));
        } catch (JsonProcessingException e) {
            throw new IllegalStateException("a report of strings and booleans always serializes", e);
        }
        return OK;
    }
}
