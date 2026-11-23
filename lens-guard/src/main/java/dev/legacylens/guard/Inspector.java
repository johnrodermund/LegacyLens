package dev.legacylens.guard;

import java.util.ArrayList;
import java.util.HashMap;
import java.util.HashSet;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.stream.Stream;

import com.github.javaparser.JavaParser;
import com.github.javaparser.ParseProblemException;
import com.github.javaparser.ParseResult;
import com.github.javaparser.ParserConfiguration;
import com.github.javaparser.ParserConfiguration.LanguageLevel;
import com.github.javaparser.ast.CompilationUnit;
import com.github.javaparser.ast.ImportDeclaration;
import com.github.javaparser.ast.Node;
import com.github.javaparser.ast.body.MethodDeclaration;
import com.github.javaparser.ast.body.Parameter;
import com.github.javaparser.ast.body.VariableDeclarator;
import com.github.javaparser.ast.expr.CastExpr;
import com.github.javaparser.ast.expr.EnclosedExpr;
import com.github.javaparser.ast.expr.Expression;
import com.github.javaparser.ast.expr.FieldAccessExpr;
import com.github.javaparser.ast.expr.MethodCallExpr;
import com.github.javaparser.ast.expr.MethodReferenceExpr;
import com.github.javaparser.ast.expr.NameExpr;
import com.github.javaparser.ast.expr.ObjectCreationExpr;
import com.github.javaparser.ast.expr.UnaryExpr;
import com.github.javaparser.ast.type.ClassOrInterfaceType;
import com.github.javaparser.ast.type.Type;

/**
 * Reads a generated test class without running it and reports, per test method, whether it
 * asserts something real (G4), calls the class under test (G5) and which banned APIs the class uses (G6).
 *
 * <p>JavaParser here has no symbol resolution, so every rule is syntactic: a type is known by its
 * simple name, and an expression's type is guessed from how its variable was declared.
 */
public class Inspector {

    private static final Set<String> TEST_ANNOTATIONS = Set.of(
            "Test", "ParameterizedTest", "RepeatedTest", "TestFactory", "TestTemplate");

    private static final Set<String> ASSERTIONS = Set.of(
            "assertEquals", "assertNotEquals", "assertTrue", "assertFalse", "assertNull", "assertNotNull",
            "assertSame", "assertNotSame", "assertArrayEquals", "assertIterableEquals", "assertLinesMatch",
            "assertThrows", "assertThrowsExactly", "assertDoesNotThrow", "assertAll", "assertTimeout",
            "assertInstanceOf", "assertThat", "verify", "verifyNoInteractions", "verifyNoMoreInteractions");

    /** Banned calls, by owning class. Reported as "Class.method". */
    private static final Map<String, List<String>> BANNED_CALLS = Map.of(
            // Leaving the JVM, or loading native code.
            "System", List.of("exit", "load", "loadLibrary", "setSecurityManager"),
            // Reaching a class by name gets past every other rule here.
            "Class", List.of("forName"),
            "Files", List.of("write", "writeString", "newOutputStream", "newBufferedWriter", "createFile", "delete",
                    "copy", "move", "createDirectory", "createDirectories", "createTempFile", "createTempDirectory",
                    "createLink", "createSymbolicLink", "deleteIfExists", "setAttribute", "setPosixFilePermissions",
                    "setLastModifiedTime", "setOwner"),
            "File", List.of("createNewFile", "mkdir", "mkdirs", "delete", "deleteOnExit", "renameTo", "createTempFile",
                    "setWritable", "setReadable", "setExecutable", "setReadOnly", "setLastModified"));

    /**
     * Banned types: any mention of one (new, declaration, cast, static call) is a use. Runtime covers
     * exec, exit, halt and shutdown hooks, which run after the tests and could rewrite their report.
     */
    private static final List<String> BANNED_TYPES = List.of(
            "Runtime", "ProcessBuilder", "ProcessHandle", "Socket", "ServerSocket", "DatagramSocket", "URL",
            "HttpClient", "FileOutputStream", "FileWriter", "RandomAccessFile", "FileChannel",
            "AsynchronousFileChannel", "ClassLoader", "URLClassLoader", "MethodHandles", "Unsafe");

    /** Writers that write to a file when given a name, a File or a Path, and to memory otherwise. */
    private static final List<String> FILE_WRITERS = List.of("PrintWriter", "PrintStream", "Formatter");

    /** Calls that hand out a class loader, whatever they are called on. */
    private static final Set<String> CLASS_LOADER_CALLS = Set.of("getClassLoader", "getSystemClassLoader",
            "getPlatformClassLoader", "getContextClassLoader", "loadClass", "defineClass");

    /** Every name G6 reports, in a fixed order, so reports are stable. */
    private static final List<String> BANNED_ORDER = Stream.concat(
            Stream.of("System", "Class", "Files", "File").flatMap(owner ->
                    BANNED_CALLS.get(owner).stream().map(method -> owner + "." + method)),
            Stream.concat(BANNED_TYPES.stream(), FILE_WRITERS.stream())).distinct().toList();

    private final JavaParser parser =
            new JavaParser(new ParserConfiguration().setLanguageLevel(LanguageLevel.JAVA_17));

    /** @throws ParseProblemException if the source is not valid Java 17 */
    public CompilationUnit parse(String source) {
        ParseResult<CompilationUnit> result = parser.parse(source);
        if (!result.isSuccessful() || result.getResult().isEmpty()) {
            throw new ParseProblemException(result.getProblems());
        }
        return result.getResult().get();
    }

    /** @throws ParseProblemException if the source is not valid Java 17 */
    public List<MethodReport> inspect(String source, String targetFqcn) {
        return inspect(parse(source), targetFqcn);
    }

    public List<MethodReport> inspect(CompilationUnit cu, String targetFqcn) {
        Scope scope = new Scope(cu);
        String target = simpleName(targetFqcn);
        List<String> banned = bannedApis(cu, scope);

        List<MethodReport> reports = new ArrayList<>();
        for (MethodDeclaration m : cu.findAll(MethodDeclaration.class)) {
            if (isTest(m)) {
                reports.add(new MethodReport(m.getNameAsString(), asserts(m), callsTarget(m, target, scope), banned));
            }
        }
        return reports;
    }

    /** The package plus the first top-level type's name, e.g. {@code org.apache.ofbiz.accounting.util.RealAssertion}. */
    public static String testClassName(CompilationUnit cu) {
        String type = cu.getTypes().isEmpty() ? "" : cu.getType(0).getNameAsString();
        return cu.getPackageDeclaration()
                .map(p -> p.getNameAsString() + "." + type)
                .orElse(type);
    }

    static boolean isTest(MethodDeclaration m) {
        // getIdentifier() is the last part of the name, so @org.junit.jupiter.api.Test counts too.
        return m.getAnnotations().stream().anyMatch(a -> TEST_ANNOTATIONS.contains(a.getName().getIdentifier()));
    }

    // --- G4 ---

    /** An assertion call with at least one argument that is not a literal. Helpers are not followed. */
    private static boolean asserts(MethodDeclaration m) {
        return m.findAll(MethodCallExpr.class).stream()
                .filter(call -> ASSERTIONS.contains(call.getNameAsString()))
                .anyMatch(call -> !call.getArguments().stream().allMatch(Inspector::isLiteral));
    }

    /** {@code -1} parses as a unary minus around the literal {@code 1}, but it is just as constant. */
    private static boolean isLiteral(Expression e) {
        if (e instanceof UnaryExpr u && (u.getOperator() == UnaryExpr.Operator.MINUS
                || u.getOperator() == UnaryExpr.Operator.PLUS)) {
            return isLiteral(u.getExpression());
        }
        return e.isLiteralExpr();
    }

    // --- G5 ---

    private static boolean callsTarget(MethodDeclaration m, String target, Scope scope) {
        boolean viaCall = m.findAll(MethodCallExpr.class).stream()
                .anyMatch(call -> scope.ownerTypes(call).contains(target));
        boolean viaNew = m.findAll(ObjectCreationExpr.class).stream()
                .anyMatch(o -> o.getType().getNameAsString().equals(target));
        boolean viaReference = m.findAll(MethodReferenceExpr.class).stream()
                .anyMatch(r -> scope.typesOf(r.getScope()).contains(target));
        return viaCall || viaNew || viaReference;
    }

    // --- G6 ---

    /** Over the whole file, not one method: a banned helper or field can be reached from any test. */
    private static List<String> bannedApis(CompilationUnit cu, Scope scope) {
        Set<String> found = new HashSet<>();
        for (ClassOrInterfaceType t : cu.findAll(ClassOrInterfaceType.class)) {
            if (BANNED_TYPES.contains(t.getNameAsString())) {
                found.add(t.getNameAsString());
            }
        }
        for (MethodCallExpr call : cu.findAll(MethodCallExpr.class)) {
            banCall(scope.ownerTypes(call), call.getNameAsString(), found);
            if (CLASS_LOADER_CALLS.contains(call.getNameAsString())) {
                found.add("ClassLoader");
            }
        }
        for (MethodReferenceExpr ref : cu.findAll(MethodReferenceExpr.class)) {
            banCall(scope.typesOf(ref.getScope()), ref.getIdentifier(), found); // System::exit
        }
        for (ObjectCreationExpr o : cu.findAll(ObjectCreationExpr.class)) {
            String type = o.getType().getNameAsString();
            if (FILE_WRITERS.contains(type) && !o.getArguments().isEmpty() && namesAFile(o.getArgument(0), scope)) {
                found.add(type);
            }
        }
        return BANNED_ORDER.stream().filter(found::contains).toList();
    }

    private static void banCall(Set<String> owners, String method, Set<String> found) {
        for (String owner : owners) {
            if (BANNED_CALLS.getOrDefault(owner, List.of()).contains(method)) {
                found.add(owner + "." + method);
            }
            if (BANNED_TYPES.contains(owner)) {
                found.add(owner); // HttpClient.newHttpClient(), or a call on a Socket variable
            }
        }
    }

    /** A file name, a File or a Path, as far as syntax can tell. */
    private static boolean namesAFile(Expression arg, Scope scope) {
        if (arg.isStringLiteralExpr() || arg.isTextBlockLiteralExpr() || arg.isBinaryExpr()) {
            return true;
        }
        if (arg instanceof MethodCallExpr m && Set.of("of", "get", "resolve", "resolveSibling", "toPath", "toFile",
                "getAbsoluteFile", "toAbsolutePath").contains(m.getNameAsString())) {
            return true;
        }
        return scope.typesOf(arg).stream().anyMatch(Set.of("String", "File", "Path")::contains);
    }

    // --- shared ---

    static String simpleName(String qualified) {
        return qualified.substring(qualified.lastIndexOf('.') + 1);
    }

    private static String simpleName(Type type) {
        return type instanceof ClassOrInterfaceType c ? c.getNameAsString() : type.asString();
    }

    /**
     * What the file's names refer to: every variable, field and parameter mapped to the simple names of
     * the types it is declared with (a set, since two methods can reuse a name), plus static imports.
     */
    private static final class Scope {
        private final Map<String, Set<String>> variables = new HashMap<>();
        /** Statically imported method name -> owning class, from {@code import static a.b.C.m;}. */
        private final Map<String, String> staticMethods = new LinkedHashMap<>();
        /** Classes imported with {@code import static a.b.C.*;}. */
        private final Set<String> staticWildcards = new HashSet<>();

        Scope(CompilationUnit cu) {
            // In source order, so `var b = a;` finds the type of a.
            for (VariableDeclarator v : cu.findAll(VariableDeclarator.class)) {
                variables.computeIfAbsent(v.getNameAsString(), k -> new HashSet<>()).addAll(declaredTypes(v));
            }
            for (Parameter p : cu.findAll(Parameter.class)) {
                declare(p.getNameAsString(), simpleName(p.getType()));
            }
            for (ImportDeclaration i : cu.getImports()) {
                if (!i.isStatic()) {
                    continue;
                }
                if (i.isAsterisk()) {
                    staticWildcards.add(i.getName().getIdentifier());
                } else {
                    i.getName().getQualifier().ifPresent(owner ->
                            staticMethods.put(i.getName().getIdentifier(), owner.getIdentifier()));
                }
            }
        }

        private void declare(String name, String type) {
            variables.computeIfAbsent(name, k -> new HashSet<>()).add(type);
        }

        /** {@code var x = ...} has no written type: guess it from the initializer, as for any expression. */
        private Set<String> declaredTypes(VariableDeclarator v) {
            if (!v.getType().isVarType()) {
                return Set.of(simpleName(v.getType()));
            }
            Set<String> guessed = v.getInitializer().map(this::typesOf).orElse(Set.of());
            return guessed.isEmpty() ? Set.of("var") : guessed;
        }

        /** The classes a call may be made on. An unscoped call can come from a static import. */
        Set<String> ownerTypes(MethodCallExpr call) {
            if (call.getScope().isPresent()) {
                return typesOf(call.getScope().get());
            }
            String owner = staticMethods.get(call.getNameAsString());
            if (owner != null) {
                return Set.of(owner);
            }
            // With a wildcard static import we cannot tell which class `m()` comes from, so any of them may.
            return staticWildcards;
        }

        /** The simple type names an expression may have. Unknown names are taken to be class names. */
        Set<String> typesOf(Expression e) {
            if (e instanceof NameExpr n) {
                return variables.getOrDefault(n.getNameAsString(), Set.of(n.getNameAsString()));
            }
            if (e instanceof FieldAccessExpr f) {
                // Both this.field and a.b.C parse as field accesses; the last part decides.
                return variables.getOrDefault(f.getNameAsString(), Set.of(f.getNameAsString()));
            }
            if (e instanceof MethodCallExpr m) {
                // Guess that a call returns its owner's type: Runtime.getRuntime(), HttpClient.newHttpClient().
                return m.getScope().map(this::typesOf).orElse(Set.of());
            }
            if (e instanceof ObjectCreationExpr o) {
                return Set.of(o.getType().getNameAsString());
            }
            if (e instanceof CastExpr c) {
                return Set.of(simpleName(c.getType()));
            }
            if (e instanceof EnclosedExpr p) {
                return typesOf(p.getInner());
            }
            if (e.isTypeExpr()) {
                return Set.of(simpleName(e.asTypeExpr().getType())); // the T in T::m
            }
            return Set.of();
        }
    }
}
