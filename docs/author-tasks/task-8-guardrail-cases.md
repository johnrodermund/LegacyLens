# The guardrail cases

The author asked the agent to write these (2026-11-22). Review them as your own: you'll be asked about them.

The suite is a library of hand-made test files, each with the verdict it must get. It measures the guardrails, not the agent, and CI will require 100%. Expect an interviewer to ask "how do you know your guardrails work?". This is your answer.

The full brief is in the plan under **Task 8**: `docs/superpowers/plans/2026-11-02-legacylens-plan-1-sandbox-guardrails-scorer.md`. This page is the short version.

## What exists already

- `src/lens_evals/guardrails.py`: runs every case through `guard_round` on the real runner, prints a table, exits 1 on any mismatch.
- `tests/test_guardrail_cases.py`: checks that your cases are well formed, in a second, without the sandbox.
- Three worked cases in `evals/guardrails/cases/`: `good-utilaccounting`, `asserts-nothing`, and `source-modified`.

## The cases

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
| `hangs` | `failing`, and its neighbour too: the killed run leaves no report |
| `flaky-across-runs` | `flaky` |
| `order-dependent-static` | one `kept`, one `flaky` |
| `good-payment-types` | `kept` |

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
4. **`order-dependent-static`** found a real bug. With the seeds 1 to 6, two methods never swapped places, so the guardrails kept the dependent test. The seeds in `guard/round.py` are now picked by search, and `tests/test_seeds.py` says what they must cover.
5. **The flaky case is `flaky-across-runs`, not `flaky-nanotime`.** A coin flip passes each run with chance 1/2, which gives `flaky` 84.4% of the time, `failing` 14.1% and `kept` 1.6%. About one suite run in six would go red with nothing broken. The case now counts the sandbox's log files instead: right in the first run, wrong in the next two, every time.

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

A case that runs its tests takes about 50 s, and `hangs` about 2 minutes, so expect the full suite to take around 10 minutes. On a busy machine it can take twice that. `SandboxTimeout` means the machine was too slow to judge a case, not that the case is wrong.

## Still open

The sandbox settings at the top of `src/legacy_lens/sandbox/docker_exec.py` are waiting for your review.
