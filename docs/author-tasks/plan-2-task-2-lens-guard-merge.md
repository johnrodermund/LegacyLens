# Your task: `lens-guard merge` (round 2 adds to round 1)

Round 2 of the agent asks Claude for **new** test methods only, using the coverage and mutation feedback from round 1. Something has to put those methods into the round-1 kept class without breaking it. Plan 1 showed that editing Java as text is where bugs hide, so the merge goes through JavaParser, like `prune`. Expect the interview question: "how do you combine two generations without losing what already passed?" This is your answer.

The brief is in the plan under **Task 2**: `docs/superpowers/plans/2026-11-23-legacylens-plan-2-agent.md`. This page is the short version.

## What exists already

- `Pruner.java`: the model to copy. It parses with `Inspector.parse`, edits under `LexicalPreservingPrinter`, prints, then re-parses to check the printer wrote what was meant.
- `Inspector.isTest(MethodDeclaration)`: what counts as a test method (it includes `@ParameterizedTest`, `@TestFactory` and the others).
- `MergerTest.java`: 14 tests, all failing now because `Merger` doesn't exist.

## What you write

```java
public class Merger {
    /**
     * @throws ParseProblemException    if either source is not valid Java 17
     * @throws IllegalArgumentException if extra has no test methods
     */
    public String merge(String base, String extra) { ... }
}
```

In `Main`, add `merge <base.java> --add <extra.java>`: the merged source on stdout and exit 0, exit 2 if either file does not parse, exit 64 for bad usage or an unreadable file. It is the same pattern as `prune ... --drop`.

## The rules the tests pin

1. **Test methods first.** Every test method in the extra file's top-level class is added to the base class, in the extra file's order, after the base's own members.
2. **Clashes are renamed.** If a name is already used by any method in the base, test or helper, it becomes `<name>_r2`, or `_r3` if that is taken too, and so on.
3. **Then what they need, once.** These are added only when the base lacks them:
   - imports, compared by name, static and `.*`, not by spacing;
   - fields, compared by variable name;
   - helper methods, compared by name plus parameter types, so an overload is a different helper.

   When the base already has one, the base's version wins.
4. **The base is kept exactly as written,** up to its closing brace, including CRLF line endings. Use the lexical-preserving printer, the same as `prune`.
5. **An extra file with no test methods is an error,** not a silent no-op.

## Questions worth deciding as you go

- If a helper with the same signature has a different body in the extra file, the base's wins (rule 3), so a round-2 test that relies on its own version may fail. That's acceptable because `guard_round` checks the merged class. Do you want a warning on stderr?
- A test method calls an extra-file helper that clashes by signature: should it be renamed along with its callers? The tests don't require it.
- A `@Nested` class in the extra file isn't covered. Ignore it, or add it whole?

Once `mvn test` passes, tell me and I'll do the review and the wiring: `run.sh MODE=merge`, `MergeRequest` and `/merge` on the runner, `Runner.merge`, and a Docker test through the real sandbox.
