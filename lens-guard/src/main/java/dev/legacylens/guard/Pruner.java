package dev.legacylens.guard;

import java.util.List;
import java.util.Set;
import java.util.TreeSet;

import com.github.javaparser.ParseProblemException;
import com.github.javaparser.ast.CompilationUnit;
import com.github.javaparser.ast.body.MethodDeclaration;
import com.github.javaparser.ast.visitor.NoCommentEqualsVisitor;
import com.github.javaparser.printer.lexicalpreservation.LexicalPreservingPrinter;

/**
 * Cuts test methods out of a test class and leaves the rest as it was written.
 *
 * <p>Methods go by name, so all overloads that are tests go together. Helpers are never removed,
 * even one that shares a test's name.
 */
public class Pruner {

    /**
     * @throws ParseProblemException if the source is not valid Java 17
     * @throws IllegalArgumentException if a name in {@code drop} is not a test method of the source
     */
    public String prune(String source, Set<String> drop) {
        Inspector inspector = new Inspector();
        CompilationUnit cu = inspector.parse(source);
        List<MethodDeclaration> doomed = cu.findAll(MethodDeclaration.class,
                m -> Inspector.isTest(m) && drop.contains(m.getNameAsString()));

        Set<String> unknown = new TreeSet<>(drop);
        doomed.forEach(m -> unknown.remove(m.getNameAsString()));
        if (!unknown.isEmpty()) {
            throw new IllegalArgumentException("not test methods of this class: " + unknown);
        }

        LexicalPreservingPrinter.setup(cu);
        doomed.forEach(MethodDeclaration::remove);
        String pruned = LexicalPreservingPrinter.print(cu);

        // The printer patches text, which it can get wrong. What it wrote must be the class we meant.
        if (!NoCommentEqualsVisitor.equals(cu, inspector.parse(pruned))) {
            throw new IllegalStateException("pruning " + drop + " changed other code");
        }
        return pruned;
    }
}
