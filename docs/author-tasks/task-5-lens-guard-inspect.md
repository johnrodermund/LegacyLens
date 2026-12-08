# Your task: `lens-guard inspect` (G4, G5, G6)

You're writing the static half of the guardrails. It reads a generated test file without running it and answers three questions about each test method. Expect an interviewer to ask "how do you know the AI's test checks anything?". This is your answer, so be ready to defend each rule.

The full brief, with the rules, concepts and hints, is in the plan under **Task 5**: `docs/superpowers/plans/2026-11-02-legacylens-plan-1-sandbox-guardrails-scorer.md`. This page is the short version.

## What exists already

- `lens-guard/pom.xml`: Java 17, JavaParser 3.28.2, Jackson 2.22.4, JUnit 5.14.4. It builds a runnable `target/lens-guard.jar`.
- `lens-guard/src/test/java/dev/legacylens/guard/InspectorTest.java`: 14 tests, all failing right now because the classes don't exist.
- `lens-guard/src/test/resources/fixtures/*.java`: one small test file per case. Read them. They show what generated tests will look like.

## What you write

In `lens-guard/src/main/java/dev/legacylens/guard/`:

```java
public record MethodReport(String name, boolean asserts, boolean callsTarget, List<String> bannedApis) {}

public class Inspector {
    public List<MethodReport> inspect(String source, String targetFqcn) { ... }
}

public final class Main {
    public static void main(String[] args) { System.exit(run(args, System.out, System.err)); }
    // inspect <file> --target <FQCN>  → JSON on out, exit 0
    // a source that does not parse     → message on err, exit 2
    // anything else wrong with args    → usage on err, exit 64
    static int run(String[] args, PrintStream out, PrintStream err) { ... }
}
```

JSON shape:

```json
{"testClass": "org.apache.ofbiz.accounting.util.RealAssertion",
 "methods": [{"name": "real", "asserts": true, "callsTarget": true, "bannedApis": []}]}
```

`testClass` is the package plus the first top-level class's name.

## Run the tests

From the repo root, in PowerShell:

```powershell
docker run --rm -v "${PWD}/lens-guard:/src" -v legacylens-m2:/root/.m2 -w /src maven:3.9.16-eclipse-temurin-17 mvn -q -B test
```

Or open `lens-guard/` in IntelliJ as a Maven project and run `InspectorTest`. You have JDK 17 locally.

## When you're done

Tell me, and I'll review it like a pull request: why, idiom, edge cases, at most 5 points, worst first. You fix them, then commit your code yourself (`feat: add lens-guard inspect`). I'll then wire the jar into the sandbox image.

## Also review: the sandbox settings (Task 4)

`src/legacy_lens/sandbox/docker_exec.py` starts with one line per sandbox setting, saying what it stops. They're part of the guardrail, so read them and tell me which ones you can't explain yet, or want changed.
