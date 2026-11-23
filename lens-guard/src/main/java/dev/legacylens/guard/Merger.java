package dev.legacylens.guard;

import java.util.ArrayList;
import java.util.HashSet;
import java.util.IdentityHashMap;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Optional;
import java.util.Set;

import com.github.javaparser.JavaToken;
import com.github.javaparser.ParseProblemException;
import com.github.javaparser.TokenRange;
import com.github.javaparser.ast.CompilationUnit;
import com.github.javaparser.ast.ImportDeclaration;
import com.github.javaparser.ast.Node;
import com.github.javaparser.ast.body.BodyDeclaration;
import com.github.javaparser.ast.body.CallableDeclaration;
import com.github.javaparser.ast.body.ClassOrInterfaceDeclaration;
import com.github.javaparser.ast.body.FieldDeclaration;
import com.github.javaparser.ast.body.MethodDeclaration;
import com.github.javaparser.ast.visitor.NoCommentEqualsVisitor;

/**
 * Adds round 2's test methods to round 1's kept class and leaves the kept class as it was written.
 *
 * <p>Only the extra file's top-level class is read. Its test methods go in first, in order, a name
 * already used by any method of the base renamed {@code <name>_r2} (then {@code _r3}, ...). Then the
 * fields and helper methods they may need, and the imports, each only when the base lacks it: the
 * base's version always wins, and the guardrails check the merged class again anyway.
 *
 * <p>What is added keeps its own text, comments included, re-indented to the base's members and
 * given the base's line endings. The merge is decided on the syntax tree and written as text, and
 * the text must parse back to exactly the tree that was decided, or nothing is returned.
 */
public class Merger {

    /**
     * @throws ParseProblemException if either source is not valid Java 17
     * @throws IllegalArgumentException if the extra file has no test methods, or a file has no class
     */
    public String merge(String base, String extra) {
        Inspector inspector = new Inspector();
        CompilationUnit baseCu = inspector.parse(base);
        CompilationUnit extraCu = inspector.parse(extra);
        ClassOrInterfaceDeclaration baseClass = topClass(baseCu, "base");
        ClassOrInterfaceDeclaration extraClass = topClass(extraCu, "extra");

        List<MethodDeclaration> tests = extraClass.getMethods().stream().filter(Inspector::isTest).toList();
        if (tests.isEmpty()) {
            throw new IllegalArgumentException("the extra file has no test methods to add");
        }

        // Decide what goes in, on the tree.
        Set<String> used = new HashSet<>();
        Set<CallableDeclaration.Signature> signatures = new HashSet<>();
        baseClass.getMethods().forEach(m -> {
            used.add(m.getNameAsString());
            signatures.add(m.getSignature());
        });
        Set<String> fields = new HashSet<>();
        baseClass.getFields().forEach(f -> f.getVariables().forEach(v -> fields.add(v.getNameAsString())));
        Set<String> imports = new HashSet<>();
        baseCu.getImports().forEach(i -> imports.add(importKey(i)));

        // One new name per old name, so the overloads of a parameterized test stay together.
        Map<String, String> renamed = new LinkedHashMap<>();
        tests.forEach(t -> renamed.computeIfAbsent(t.getNameAsString(), name -> freeName(name, used)));

        List<BodyDeclaration<?>> members = new ArrayList<>(tests);
        for (FieldDeclaration field : extraClass.getFields()) {
            if (field.getVariables().stream().noneMatch(v -> fields.contains(v.getNameAsString()))) {
                field.getVariables().forEach(v -> fields.add(v.getNameAsString()));
                members.add(field);
            }
        }
        for (MethodDeclaration helper : extraClass.getMethods()) {
            if (!Inspector.isTest(helper) && signatures.add(helper.getSignature())) {
                members.add(helper);
            }
        }
        List<ImportDeclaration> newImports = extraCu.getImports().stream()
                .filter(i -> imports.add(importKey(i))).toList();

        // The tree the merged text must parse to.
        CompilationUnit expected = baseCu.clone();
        ClassOrInterfaceDeclaration expectedClass = topClass(expected, "base");
        for (BodyDeclaration<?> member : members) {
            BodyDeclaration<?> copy = member.clone();
            if (copy instanceof MethodDeclaration m && Inspector.isTest(m)) {
                m.setName(renamed.get(m.getNameAsString()));
            }
            expectedClass.addMember(copy);
        }
        // Not addImport, which quietly skips java.lang and same-package imports the text still has.
        newImports.forEach(i -> expected.getImports().add(i.clone()));

        // Write it as text: the base token by token, the additions spliced in.
        String eol = base.contains("\r\n") ? "\r\n" : "\n";
        String indent = memberIndent(base, baseClass);
        Map<JavaToken, String> before = new IdentityHashMap<>();
        Map<JavaToken, String> after = new IdentityHashMap<>();

        StringBuilder body = new StringBuilder();
        for (BodyDeclaration<?> member : members) {
            Map<JavaToken, String> rename = new IdentityHashMap<>();
            if (member instanceof MethodDeclaration m && Inspector.isTest(m)) {
                rename.put(firstToken(m.getName()), renamed.get(m.getNameAsString()));
            }
            body.append(eol).append(indent).append(reindent(extra, member, rename, indent, eol)).append(eol);
        }
        before.put(lastToken(baseClass), body.toString());

        if (!newImports.isEmpty()) {
            StringBuilder lines = new StringBuilder();
            newImports.forEach(i -> lines.append(eol).append(reindent(extra, i, Map.of(), "", eol)));
            Optional<Node> anchor = baseCu.getImports().isEmpty()
                    ? baseCu.getPackageDeclaration().map(Node.class::cast)
                    : Optional.of(baseCu.getImports().get(baseCu.getImports().size() - 1));
            if (anchor.isPresent()) {
                after.put(lastToken(anchor.get()), lines.toString());
            } else {
                before.put(firstOf(baseCu), lines.substring(eol.length()) + eol);
            }
        }

        String merged = render(baseCu, before, after);
        if (!render(baseCu, Map.of(), Map.of()).equals(base)) {
            throw new IllegalStateException("the parser's tokens do not give back the base source");
        }
        if (!NoCommentEqualsVisitor.equals(expected, inspector.parse(merged))) {
            throw new IllegalStateException("the merged text does not parse to the merged class");
        }
        return merged;
    }

    private static ClassOrInterfaceDeclaration topClass(CompilationUnit cu, String which) {
        return cu.getTypes().stream().findFirst()
                .filter(BodyDeclaration::isClassOrInterfaceDeclaration)
                .map(BodyDeclaration::asClassOrInterfaceDeclaration)
                .orElseThrow(() -> new IllegalArgumentException("the " + which + " file declares no class"));
    }

    private static String freeName(String name, Set<String> used) {
        String candidate = name;
        for (int n = 2; used.contains(candidate); n++) {
            candidate = name + "_r" + n;
        }
        used.add(candidate);
        return candidate;
    }

    private static String importKey(ImportDeclaration i) {
        return (i.isStatic() ? "static " : "") + i.getNameAsString() + (i.isAsterisk() ? ".*" : "");
    }

    // --- text ---

    private static JavaToken firstToken(Node node) {
        return node.getTokenRange().map(TokenRange::getBegin).orElseThrow();
    }

    private static JavaToken lastToken(Node node) {
        return node.getTokenRange().map(TokenRange::getEnd).orElseThrow();
    }

    /** The node's first token, or its comment's when it has one, so a method keeps its javadoc. */
    private static JavaToken startWithComment(Node node) {
        return node.getComment().flatMap(Node::getTokenRange).map(TokenRange::getBegin).orElse(firstToken(node));
    }

    private static JavaToken firstOf(CompilationUnit cu) {
        JavaToken t = firstToken(cu);
        while (t.getPreviousToken().isPresent()) {
            t = t.getPreviousToken().get();
        }
        return t;
    }

    /** Every token of the file in order, with text inserted before or after some of them. */
    private static String render(CompilationUnit cu, Map<JavaToken, String> before, Map<JavaToken, String> after) {
        StringBuilder sb = new StringBuilder();
        for (Optional<JavaToken> t = Optional.of(firstOf(cu)); t.isPresent(); t = t.get().getNextToken()) {
            JavaToken token = t.get();
            sb.append(before.getOrDefault(token, "")).append(token.getText()).append(after.getOrDefault(token, ""));
        }
        return sb.toString();
    }

    /**
     * The node's text, comment included, with its own indentation swapped for {@code indent} and
     * every line break written as {@code eol}. Works on tokens: the whitespace that starts a line
     * and the lines inside a comment are re-indented, a text block is copied as it is (its raw
     * text is part of the tree the result is checked against), and a line that does not start
     * with the old indentation keeps what it has.
     */
    private static String reindent(String source, Node node, Map<JavaToken, String> rename, String indent,
            String eol) {
        int line = startWithComment(node).getRange().orElseThrow().begin.line;
        String old = leadingWhitespace(source.split("\\r?\\n", -1)[line - 1]);
        StringBuilder sb = new StringBuilder();
        JavaToken end = lastToken(node);
        for (JavaToken t = startWithComment(node); ; t = t.getNextToken().orElseThrow()) {
            if (t.getCategory().isEndOfLine()) {
                sb.append(eol);
                // The parser gives each space its own token: gather the line's indentation.
                StringBuilder ws = new StringBuilder();
                JavaToken next = t.getNextToken().orElseThrow();
                while (t != end && next.getCategory().isWhitespaceButNotEndOfLine()) {
                    ws.append(next.getText());
                    t = next;
                    next = t.getNextToken().orElseThrow();
                }
                String w = ws.toString();
                if (!next.getCategory().isEndOfLine()) {  // a blank line keeps no spaces
                    sb.append(w.startsWith(old) ? indent + w.substring(old.length()) : w);
                }
            } else {
                String text = rename.getOrDefault(t, t.getText());
                sb.append(t.getCategory().isComment() ? reindentComment(text, old, indent, eol) : text);
            }
            if (t == end) {
                return sb.toString();
            }
        }
    }

    /** A comment's continuation lines, re-indented like code. Comments are not part of the check. */
    private static String reindentComment(String comment, String old, String indent, String eol) {
        String[] lines = comment.split("\\r?\\n", -1);
        StringBuilder sb = new StringBuilder(lines[0]);
        for (int i = 1; i < lines.length; i++) {
            String l = lines[i];
            sb.append(eol).append(l.startsWith(old) ? indent + l.substring(old.length()) : l);
        }
        return sb.toString();
    }

    /** How the base indents its class members: as its first member, else four spaces past the class. */
    private static String memberIndent(String base, ClassOrInterfaceDeclaration baseClass) {
        String[] lines = base.split("\r?\n", -1);
        int classLine = firstToken(baseClass).getRange().orElseThrow().begin.line;
        if (!baseClass.getMembers().isEmpty()) {
            int line = startWithComment(baseClass.getMember(0)).getRange().orElseThrow().begin.line;
            if (line != classLine) {  // a one-line class says nothing about indentation
                return leadingWhitespace(lines[line - 1]);
            }
        }
        return leadingWhitespace(lines[classLine - 1]) + "    ";
    }

    private static String leadingWhitespace(String line) {
        int i = 0;
        while (i < line.length() && (line.charAt(i) == ' ' || line.charAt(i) == '\t')) {
            i++;
        }
        return line.substring(0, i);
    }
}
