# Your task: `classify_runs` (G3)

Each generated test runs 3 times, in a fresh JVM each time, with a different method order. You write the function that decides what those 3 results add up to. Expect an interviewer to ask "how do you know a generated test isn't flaky?". This is your answer.

The full brief is in the plan under **Task 6**: `docs/superpowers/plans/2026-11-02-legacylens-plan-1-sandbox-guardrails-scorer.md`. This page is the short version.

## What exists already

- `src/legacy_lens/guard/types.py`: `RunVerdict`, `Discard`, `GuardOutcome`, `SourceModified`.
- `tests/test_runs.py`: 12 tests, all failing right now because `runs.py` doesn't exist. Its `report()` helper shows the XML you'll be reading.

## What you write

In `src/legacy_lens/guard/runs.py`:

```python
def classify_runs(junit_reports: list[str | None], expected: list[str]) -> dict[str, RunVerdict]: ...
```

- `junit_reports` has one entry per run. `None` means the run left no report (it hung, or the JVM died).
- `expected` is the method names `lens-guard` found. The result has exactly these keys.
- Passed in every run is `PASSED`, failed in every run is `FAILING`, anything mixed is `FLAKY`.
- A run counts as passed for a method only if the method is in that run's report and nothing went wrong with it: no failure, no error, no skip.

## What the reports really look like

I ran a probe class through the sandbox and checked its report. Worth knowing:

| In the test class | In the report |
| --- | --- |
| `@Test void foo()` | one `<testcase name="foo()">` |
| `@Test void foo(TestInfo i)` | `name="foo(TestInfo)"` |
| `@ParameterizedTest`, `@RepeatedTest` | one testcase per invocation: `foo(String)[1]`, `foo(String)[2]` |
| `@TestFactory` | `foo()[1]` |
| `@DisplayName("...")` | ignored, the method name is used |
| `@Disabled`, or a failed `assumeTrue` | `<skipped>` |
| failed assertion / other exception | `<failure>` / `<error>` |
| broken `@MethodSource` | one testcase with `<error>`, no invocations |
| failing `@BeforeAll` or `@AfterAll` | `<error>` on every method |

Every testcase also has a `<system-out>` child, so "has children" does not mean "failed". The launcher replaces control characters, so a finished report always parses. A report cut off by the timeout doesn't, and has its own test (`test_truncated_report_fails_every_method_for_that_run`). That one isn't in the plan's list.

## Concepts and hints

Read up on: `xml.etree.ElementTree.fromstring` and the exception it raises on bad input, the `testsuite` and `testcase` elements, `StrEnum`.

1. Build `results[name] = [False, False, False]` first, one column per run. A report can then only turn cells `True`, so "missing means failed" needs no special case.
2. Cut the `name` attribute at the first `(` to get the method name.
3. Hint 1 has one trap: a parameterized method has several testcases in one run. Ask what happens if the first one fails and the second passes.

## Run the tests

From the repo root, in PowerShell:

```powershell
docker compose run --rm --no-deps tests pytest tests/test_runs.py -q
```

## When you're done

Tell me, and I'll review it like a pull request: why, idiom, edge cases, at most 5 points, worst first. You fix them, then commit it yourself (`feat: classify test methods across three runs`).

## Still open from Task 5

The sandbox settings at the top of `src/legacy_lens/sandbox/docker_exec.py` are waiting for your review. Tell me which ones you can't explain yet, or want changed.
