# LegacyLens

A LangGraph agent that writes characterization unit tests and short docs for untested Java classes in Apache OFBiz accounting, and keeps only tests that compile, pass three times and assert something real. Work in progress: see `docs/superpowers/specs/` for the design.

What works today: the sandbox, the guardrails and the scorer. A JUnit test file goes in; the kept tests, a discard reason for every other method, and coverage and mutation scores come out. The agent that writes the tests is not built yet.

## Check a test file

You need Docker with Compose. The first run builds OFBiz at the commit in `ofbiz.lock`, which takes about 6 minutes.

```powershell
docker compose up -d runner
```

```powershell
docker compose run --rm tests legacy-lens check-file spike/UtilAccountingSmokeTest.java --target org.apache.ofbiz.accounting.util.UtilAccounting --test-class org.apache.ofbiz.accounting.util.UtilAccountingSmokeTest --out /out/spike
```

```
org.apache.ofbiz.accounting.util.UtilAccounting: kept 2 of 2 test methods
  kept       accountClassMatchesItsOwnId
  kept       accountWhoseClassHasNoParentIsNotAnAsset
  line coverage    9.8%
  branch coverage  8.1%
  mutation score   5.9%
  test strength    45.5%
missed: 6 surviving mutants, 74 never reached, 25 lines with an untaken branch
  survived   line 169  isAccountClassClass  RemoveConditionalMutator_EQUAL_ELSE
  ...
```

`/out` is the `out/` folder of this repo. The command writes the kept tests and `report.json` there, replacing an earlier result. Give it a file under `spike/` or `evals/`, the folders the container can see.

| Exit code | Meaning |
| --- | --- |
| 0 | The pipeline ran, even if nothing was kept |
| 1 | The runner or a measurement failed, so there is no score |
| 2 | Bad arguments |
| 3 | OFBiz was modified during the run |

## Why a test is discarded

| Reason | Meaning |
| --- | --- |
| `no_compile` | The file does not compile |
| `failing` | Failed in all 3 runs, or never finished |
| `flaky` | Passed in some runs only, or depends on the other tests |
| `asserts_nothing` | No assertion, or only on constants |
| `misses_target` | Never calls the class under test |
| `banned_api` | Uses the network, starts processes, writes files or exits the JVM |
| `source_modified` | OFBiz changed. This fails the whole run, not one test |

## Tests

```powershell
docker compose run --rm tests pytest -q
```

The guardrail suite runs hand-made good and bad test files through the real sandbox, with no model involved, and takes about 10 minutes:

```powershell
docker compose run --rm tests python -m lens_evals.guardrails
```
