# Your task: the guardrail cases

The suite is a library of hand-made test files, each with the verdict it must get. It measures the guardrails, not the agent, and CI will require 100%. Expect an interviewer to ask "how do you know your guardrails work?". This is your answer.

The full brief is in the plan under **Task 8**: `docs/superpowers/plans/2026-11-02-legacylens-plan-1-sandbox-guardrails-scorer.md`. This page is the short version.

## What exists already

- `src/lens_evals/guardrails.py`: runs every case through `guard_round` on the real runner, prints a table, exits 1 on any mismatch.
- `tests/test_guardrail_cases.py`: checks that your cases are well formed, in a second, without the sandbox.
- Three worked cases in `evals/guardrails/cases/`: `good-utilaccounting`, `asserts-nothing`, and `source-modified`.

## What you write

One folder per case in `evals/guardrails/cases/`, with `Test.java` and `case.yaml`:

| Folder | Expected |
| --- | --- |
| `literal-only-asserts` | `asserts_nothing` |
| `misses-target` | `misses_target` |
| `writes-under-ofbiz` | `banned_api` |
| `opens-socket` | `banned_api` |
| `system-exit` | `banned_api` |
| `does-not-compile` | `no_compile` |
| `always-fails` | `failing` |
| `flaky-nanotime` | `flaky` |
| `order-dependent-static` | you work it out |
| one more good case of your own | `kept` |

```yaml
target: org.apache.ofbiz.accounting.util.UtilAccounting
test_class: org.apache.ofbiz.accounting.util.AssertsNothingTest
expect:
  callsTheTargetAndLooksAway: asserts_nothing
  checksTheResult: kept
```

`expect` lists **every** test method. A method the case doesn't mention is a mismatch.

## Things that will trip you up

1. **Break one rule at a time.** The order is `banned_api`, `asserts_nothing`, `misses_target`, and only then do tests run. A flaky test that never calls `UtilAccounting` comes out as `misses_target`.
2. **Banned APIs count for the whole class.** One banned call discards every method in the file, so a good method next to it is `banned_api` too.
3. **Parse error or compile error?** A file that doesn't parse is `"*": no_compile`. One that parses but doesn't compile (a wrong type, say) lists each method as `no_compile`.
4. **`order-dependent-static`:** the seeds are fixed, so the order is the same every time you run the suite. Say what you expect before running it. If it surprises you, find out why before changing the yaml.
5. **`flaky-nanotime` is a coin flip, so it can't pass 100% of the time.** With `System.nanoTime() % 2 == 0`, a method passes each run with chance 1/2. That gives `flaky` 84.4% of the time, `failing` 14.1% and `kept` 1.6%. About one suite run in six would go red with nothing broken. Your call: find a flake that is certain (something that differs between run 1 and run 2, every time), or change what the case is allowed to expect.

## Run it

```powershell
docker compose up -d runner
```

```powershell
docker compose run --rm tests pytest tests/test_guardrail_cases.py -q
```

```powershell
docker compose run --rm tests python -m lens_evals.guardrails
```

`source-modified` is listed as NOT RUN, because it needs a second runner with the tamper hook on. The commands are at the top of `guardrails.py`.

A case takes about 50 s, so expect the full suite to take around 8 minutes.

## When you're done

Tell me, and I'll review the cases like a pull request. You commit them yourself.

## Still open

The sandbox settings at the top of `src/legacy_lens/sandbox/docker_exec.py` are waiting for your review.
