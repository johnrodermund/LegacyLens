# LegacyLens Plan 1: Spike, sandbox, guardrails and scorer

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.
>
> **Tasks marked [AUTHOR] are written by the human author, not by an agent.** An agent working this plan stops at each [AUTHOR] task, hands the author the task's brief, waits for their code, then reviews it as a mentor: explain why, point to the idiom, name the missed edge case, and let the author make the fix. An agent never writes the body of an [AUTHOR] task. It may write the test files the task lists, since those are given to the author.

**Goal:** A hand-written JUnit test for an OFBiz accounting class goes in; out comes the kept, pruned test file, discard reasons per method, and coverage and mutation scores, all produced inside a locked-down sandbox.

**Architecture:** A one-time `ofbiz-build` container compiles OFBiz at a pinned commit into a read-only volume. A `runner` service, the only holder of the Docker socket, starts a fresh `sandbox` container per request, which runs `lens-guard`, `javac`, the JUnit console launcher, JaCoCo and PIT, and returns raw reports. Python guardrail code written by the author turns those reports into keep and discard decisions, and the author's scorer turns them into metrics.

**Tech Stack:** Docker Compose, Gradle 9.8.2 (OFBiz build only), Java 17, JUnit Jupiter, Mockito, JaCoCo, PIT with its JUnit 5 plugin, JavaParser, Maven (lens-guard), Python 3.12, FastAPI, the Docker SDK for Python, pydantic, pytest.

**Spec:** `docs/superpowers/specs/2026-11-02-legacylens-design.md`

**This is plan 1 of 3.** Plan 2 (model client, retrieval, agent graph, tracing) and plan 3 (evals over the split, DSPy, holdout, CI, README) are written after Task 2's go/no-go, because what the spike finds can change them. Their outline is at the end.

## Global Constraints

- OFBiz is pinned to `ed7d8095d378beb8f81285f69e8890bb8bc1fd74` (trunk, 2026-11-01), recorded in `ofbiz.lock`. Nothing in this repo ever writes to the OFBiz tree.
- OFBiz builds with Gradle 9.8.2, the version in its `gradle/wrapper/gradle-wrapper.properties` at that commit. Image `gradle:9.8.2-jdk17`.
- Java 17 everywhere: OFBiz sets `sourceCompatibility = JavaVersion.VERSION_17`.
- Python 3.12, image `python:3.12.16-slim` (same as LedgerAgent). Direct dependencies pinned exactly in `pyproject.toml`; everything they pull in pinned in `constraints.txt`.
- Every image tag and every downloaded jar has an exact version. Versions are chosen once, in Task 2, from the latest release on Maven Central at that time, and written to `docker/sandbox/versions.env`.
- Sandbox containers always run with `--network none`, `--read-only`, a tmpfs work folder, the `legacylens-ofbiz` volume read-only, `--memory 1536m`, `--cpus 2`, `--pids-limit 256`, `--cap-drop ALL`, `--security-opt no-new-privileges`, user `10001:10001`. No request can change these.
- Discard reasons are exactly these strings: `source_modified`, `no_compile`, `failing`, `flaky`, `asserts_nothing`, `misses_target`, `banned_api`.
- Each candidate test runs 3 times, in a fresh JVM each time, with a different random method order each time.
- The Docker socket is mounted only in `runner`.
- Commit messages end with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>` when an agent makes the commit.

## Review Focus

1. **A test that kills the JVM** (`System.exit`, infinite loop, out of memory). Expect: G6 catches `System.exit` statically. A hang or OOM hits the sandbox timeout or memory limit, and every method in that run counts as failed in that run, not as missing. Pinned by `test_missing_method_counts_as_failed_run` (Task 6) and `test_timeout_returns_partial_result` (Task 4).
2. **Generated source with a different package or class name than the request says.** Expect: the runner writes the file at the path derived from `test_class`, and `javac` reports the mismatch as a compile error, so the result is `no_compile`, not a crash. Pinned by `test_class_name_mismatch_is_compile_error` (Task 4).
3. **A test class whose methods all get discarded.** Expect: `guard_round` returns `kept_source=None` and never calls `check` on an empty class. Pinned by `test_all_static_discards_skip_check` (Task 7).
4. **A target with zero mutants or zero branches.** Expect: the ratio is `None` and the class is excluded from that pooled ratio, not counted as 0% or 100%. Pinned by `test_zero_branches_gives_none` and `test_pool_skips_none` (Task 9).
5. **Nested and anonymous classes inside the target** (`UtilAccounting$1`). Expect: their coverage and mutants count toward the target. Pinned by `test_nested_classes_count_toward_target` (Task 9) and the `--targetClasses` glob in Task 4.

---

## File Structure

```
LegacyLens/
  ofbiz.lock                          pinned commit, one line
  docker-compose.yml
  pyproject.toml, constraints.txt
  docker/
    ofbiz-build/Dockerfile            clones, compiles, exports the volume
    ofbiz-build/export-classpath.gradle   Gradle init script, OFBiz files untouched
    sandbox/Dockerfile                JDK + test tools + lens-guard
    sandbox/versions.env              every tool version
    sandbox/run.sh                    the commands run inside one sandbox container
    app/Dockerfile                    Python image for runner, tests and later the agent
  lens-guard/                         [AUTHOR] Maven project
    pom.xml
    src/main/java/dev/legacylens/guard/{Main,Inspector,Pruner,MethodReport}.java
    src/test/java/dev/legacylens/guard/{InspectorTest,PrunerTest}.java
    src/test/resources/fixtures/*.java
  src/legacy_lens/
    sandbox/models.py                 request and result types shared by runner and client
    sandbox/runner_app.py             FastAPI app holding the Docker socket
    sandbox/docker_exec.py            builds and runs the sandbox container
    sandbox/manifest.py               G1 hashing
    sandbox/client.py                 HTTP client the guardrails use
    guard/types.py                    Discard, RunVerdict, GuardOutcome, SourceModified
    guard/runs.py                     [AUTHOR] G3
    guard/static.py                   [AUTHOR] static discards from lens-guard output
    guard/round.py                    [AUTHOR] the per-round pipeline
    cli.py                            `legacy-lens check-file`
  src/lens_evals/
    score.py                          [AUTHOR] scorer
    guardrails.py                     guardrail suite runner
    screen.py                         candidate screening and the split
  evals/
    candidates.json, targets.yaml
    guardrails/cases/<case>/{Test.java,case.yaml}
  spike/UtilAccountingSmokeTest.java
  docs/spike.md                       spike findings and timings
  tests/                              pytest
```

---

### Task 1: Pinned OFBiz build volume

**Files:**
- Create: `ofbiz.lock`, `docker/ofbiz-build/Dockerfile`, `docker/ofbiz-build/export-classpath.gradle`, `docker-compose.yml`, `README.md` (one paragraph stub)

**Interfaces:**
- Produces: Docker volume `legacylens-ofbiz` (explicit `name:` in compose, so it has no project prefix), containing:
  - `/ofbiz/classes/` – compiled main classes and resources of every OFBiz component (`build/classes/java/main` and `build/resources/main` merged).
  - `/ofbiz/lib/` – every jar on OFBiz's `runtimeClasspath`, **minus** `junit-*`, `opentest4j-*`, `apiguardian-*` and `hamcrest-*` jars. The sandbox brings its own test libraries (see Task 2), and OFBiz's main classpath includes JUnit 6 API jars that would clash with them.
  - `/ofbiz/src/` – the OFBiz source tree at the pinned commit, for indexing in plan 2.
  - `/ofbiz/COMMIT` – the full commit SHA.
  - `/ofbiz/excluded-jars.txt` – the jars filtered out, so the filter is visible.

- [ ] **Step 1: Write `ofbiz.lock`** containing `ed7d8095d378beb8f81285f69e8890bb8bc1fd74`.

- [ ] **Step 2: Write `export-classpath.gradle`**, a Gradle init script that adds a task `exportLegacyLens` to the root project. It copies `runtimeClasspath` jars into a given directory and writes the excluded list. Passing it with `--init-script` leaves every OFBiz file untouched.

- [ ] **Step 3: Write `docker/ofbiz-build/Dockerfile`** on `gradle:9.8.2-jdk17`: shallow-fetch the pinned commit (`git init; git fetch --depth 1 origin <sha>; git checkout FETCH_HEAD`), run `gradle --no-daemon --init-script /export-classpath.gradle classes exportLegacyLens`, assemble the layout above under `/export`. The image's entrypoint copies `/export/.` into `/ofbiz` when `/ofbiz/COMMIT` is missing or differs, then touches `/tmp/done` and idles (LedgerAgent's `x-done` pattern).

- [ ] **Step 4: Add the `ofbiz-build` service** to `docker-compose.yml`, mounting `legacylens-ofbiz:/ofbiz`.

- [ ] **Step 5: Build and verify**

Run: `docker compose up --build ofbiz-build` in the background, then:
`docker run --rm -v legacylens-ofbiz:/ofbiz alpine sh -c "cat /ofbiz/COMMIT; ls /ofbiz/classes/org/apache/ofbiz/accounting/util; ls /ofbiz/lib | wc -l; cat /ofbiz/excluded-jars.txt"`
Expected: the pinned SHA, `UtilAccounting.class` listed, a jar count over 100, and the excluded list naming the `junit-jupiter-api` 6.1.3 jar. Record the build's wall time and peak memory (`docker stats`) for `docs/spike.md`.

- [ ] **Step 6: Commit** `feat: build OFBiz at a pinned commit into a read-only volume`.

---

### Task 2: Sandbox image and the go/no-go spike

**Files:**
- Create: `docker/sandbox/Dockerfile`, `docker/sandbox/versions.env`, `docker/sandbox/run.sh`, `spike/UtilAccountingSmokeTest.java`, `docs/spike.md`

**Interfaces:**
- Consumes: `legacylens-ofbiz` volume (Task 1).
- Produces: image `legacylens-sandbox:local`. `run.sh` contract, which the runner (Task 4) relies on:
  - Input: `/in/<package path>/<TestClass>.java` (read-only), env `MODE` (`inspect`, `prune`, `test`, `measure`), `TARGET` (FQCN), `TEST_CLASS` (FQCN), `SEEDS` (space-separated ints), `DROP` (comma-separated, prune only).
  - Output: everything under `/out` (the tmpfs): `inspect.json`, `pruned.java`, `compile.log`, `compile.ok` (present only on success), `junit-<seed>/TEST-junit-jupiter.xml`, `jacoco.xml`, `pit/mutations.xml`, `timings.json`.
  - `test`: compile, then one fresh JVM per seed running the JUnit console launcher with `--select-class $TEST_CLASS`, `--reports-dir /out/junit-<seed>`, `--config junit.jupiter.testmethod.order.default=org.junit.jupiter.api.MethodOrderer$Random` and `--config junit.jupiter.execution.order.random.seed=<seed>`.
  - `measure`: as `test`, with the JaCoCo agent on the first run only (then `jacoco report --xml /out/jacoco.xml --classfiles` limited to the target's class files, including `Target$*.class`), then PIT with `--targetClasses "$TARGET,$TARGET\$*"`, `--targetTests $TEST_CLASS`, `--outputFormats XML`, `--mutators DEFAULTS`, `--threads 2`, `--timestampedReports=false`.
  - Classpath for compile and run: `/work/test-classes:/ofbiz/classes:/ofbiz/lib/*:/tools/test-lib/*`.

- [ ] **Step 1: Pick versions.** Read the latest release of each artifact from its `maven-metadata.xml` on `repo1.maven.org`: `junit-platform-console-standalone`, `mockito-core` (also `byte-buddy`, `byte-buddy-agent`, `objenesis` at the versions its POM names), `hamcrest`, `org.jacoco.agent` (runtime classifier), `org.jacoco.cli` (nodeps classifier), `pitest-command-line` (also `pitest`, `pitest-entry`), and `pitest-junit5-plugin`. **Check `pitest-junit5-plugin`'s release notes for the JUnit Platform versions it supports, and pick the console-standalone version to match it, even if that's older than the latest.** Write every version to `versions.env`.

- [ ] **Step 2: Write the Dockerfile** on `eclipse-temurin:17-jdk` (pin the exact tag): download the jars named in `versions.env` into `/tools/test-lib` (JUnit console standalone, Mockito and its dependencies, Hamcrest) and `/tools/pit`, `/tools/jacoco`; verify each download against the `.sha1` file published next to it on Maven Central; add user `10001`; copy `run.sh`. The `lens-guard` stage is added in Task 5. Until then, `MODE=inspect` and `MODE=prune` exit with code 64 and the message `lens-guard not built`.

- [ ] **Step 3: Write `run.sh`** to the contract above, with `set -eu`, and time each stage into `timings.json`. A failed compile writes `compile.log`, omits `compile.ok` and exits 0, because a compile error is a result, not a sandbox failure.

- [ ] **Step 4: Write the smoke test** `spike/UtilAccountingSmokeTest.java` in package `org.apache.ofbiz.accounting.util`: two `@Test` methods that each call one public static method of `UtilAccounting` with a mocked `Delegator` and assert on the result. Read `UtilAccounting.java` at the pinned commit to pick two methods whose result can be pinned without a database.

- [ ] **Step 5: Run the spike by hand**

Run (from the repo root, PowerShell):
`docker run --rm --network none --read-only --tmpfs /work --tmpfs /out -v legacylens-ofbiz:/ofbiz:ro -v ${PWD}/spike:/in/org/apache/ofbiz/accounting/util:ro -e MODE=measure -e TARGET=org.apache.ofbiz.accounting.util.UtilAccounting -e TEST_CLASS=org.apache.ofbiz.accounting.util.UtilAccountingSmokeTest -e "SEEDS=1 2 3" legacylens-sandbox:local sh -c "/run.sh && cat /out/timings.json && head -c 2000 /out/pit/mutations.xml"`
Expected: `compile.ok`, three JUnit reports with 2 tests passed each, a `jacoco.xml` with a `UtilAccounting` class element, and a `mutations.xml` with at least one `KILLED` mutant.

- [ ] **Step 6: Write `docs/spike.md`**: versions used, the OFBiz build time and peak memory from Task 1, wall time of compile, of one test run and of PIT, and any classpath problems hit and how they were solved.

- [ ] **Step 7: GO/NO-GO, stop for the author.** Show the author `docs/spike.md`. GO means Step 5's expectations all held. On NO-GO, write the failure and the options into `docs/spike.md`, and stop the plan until the author picks one.

- [ ] **Step 8: Commit** `feat: add the sandbox image and record the go/no-go spike`.

---

### Task 3: Candidate screening and the dev/holdout split

**Files:**
- Create: `src/lens_evals/screen.py`, `evals/candidates.json`, `evals/targets.yaml`, `tests/test_screen.py`

**Interfaces:**
- Consumes: sandbox image and `run.sh` contract (Task 2).
- Produces: `evals/targets.yaml`:
  ```yaml
  ofbiz_commit: ed7d8095d378beb8f81285f69e8890bb8bc1fd74
  seed: 20261102
  dev: [<FQCN>, ...]
  holdout: [<FQCN>, ...]
  dropped: {<FQCN>: <reason>}
  ```
  and `split(candidates: list[Candidate], seed: int) -> tuple[list[str], list[str]]` in `screen.py`, where `Candidate` has `fqcn: str`, `lines: int`, `mutants: int`, `loads: bool`.

The 11 candidates are the spec's list: `GeneralLedgerServices`, `PeriodServices`, `GlEvents`, `AgreementServices`, `BillingAccountWorker`, `FinAccountProductServices`, `UtilAccounting`, `PaymentWorker`, `FinAccountServices`, `TaxAuthorityServices`, `InvoiceWorker`, all under `org.apache.ofbiz.accounting`.

- [ ] **Step 1: Write the failing tests** in `tests/test_screen.py`:
  - `test_split_is_six_four_when_ten_or_more_survive`: 11 eligible candidates give `len(dev) == 6`, `len(holdout) == 4`, and one candidate in neither list.
  - `test_split_sizes`: 9 eligible gives 6 dev and 3 holdout; 8 eligible gives 5 and 3.
  - `test_fewer_than_eight_raises`: 7 eligible raises `TooFewCandidates`, which is a NO-GO for the author to decide on.
  - `test_split_is_stratified`: with 4 small (under 250 lines), 4 medium (250 to 500), 3 large (over 500), holdout contains at least one of each stratum.
  - `test_split_is_deterministic`: same input and seed gives the same output twice; seed 1 and seed 2 differ on at least one of 20 random candidate sets.
  - `test_ineligible_are_excluded`: `loads=False` or `mutants < 20` never appears in either list.

- [ ] **Step 2: Run them, expect FAIL** (`pytest tests/test_screen.py -v`, `ModuleNotFoundError`).

- [ ] **Step 3: Implement `split`.** Use `random.Random(seed)`. Cap eligible candidates at 10 by dropping at random from the largest stratum first. Holdout size is 4 when 10 are left and 3 when 8 or 9; below 8, raise `TooFewCandidates`. Deal holdout slots round-robin across strata in the order large, medium, small, picking at random within each.

- [ ] **Step 4: Run them, expect PASS.**

- [ ] **Step 5: Implement `screen.py`'s `main`.** For each candidate, generate a smoke test from a template (one `@Test` doing `Class.forName(fqcn)` and `mock(Delegator.class)` with an `assertNotNull`), run the sandbox in `measure` mode, and record `loads` (the test passed) and `mutants` (count of `<mutation>` elements). `lines` comes from `/ofbiz/src`. Write `evals/candidates.json`, then `evals/targets.yaml` with seed `20261102`, and every dropped candidate with its reason (`does_not_load`, `fewer_than_20_mutants` or `over_cap`).

- [ ] **Step 6: Run it:** `docker compose run --rm tests python -m lens_evals.screen`. Expected: `evals/targets.yaml` with 6 dev and 4 holdout, or the smaller split. Show it to the author.

- [ ] **Step 7: Commit** `feat: screen the candidate classes and commit the dev/holdout split`. This commit comes before any prompt exists, and the README cites it later.

---

### Task 4: Runner service and G1

**Files:**
- Create: `src/legacy_lens/sandbox/{models.py,docker_exec.py,manifest.py,runner_app.py,client.py}`, `docker/app/Dockerfile`, `pyproject.toml`, `constraints.txt`, `tests/test_manifest.py`, `tests/test_runner.py`, `tests/test_docker_flags.py`
- Modify: `docker-compose.yml` (add `runner`, `tests`, and a build-only `sandbox` service under profile `build`)

**Interfaces:**
- Consumes: sandbox image and `run.sh` contract (Task 2).
- Produces, in `models.py` (pydantic):
  - `InspectRequest(source: str, test_class: str, target: str)`
  - `PruneRequest(source: str, test_class: str, drop: list[str])` → `PruneResult(source: str, manifest_before: str, manifest_after: str)`
  - `TestRequest(source: str, test_class: str, target: str, seeds: list[int] = [1, 2, 3])`
  - `MeasureRequest(source: str, test_class: str, target: str, seeds: list[int] = [11, 12, 13])`
  - `SandboxResult(compiled: bool, compiler_output: str, inspect_json: str | None, junit_reports: list[str | None], jacoco_xml: str | None, pit_mutations_xml: str | None, timed_out: bool, manifest_before: str, manifest_after: str, timings: dict[str, float])`. `junit_reports` has one entry per seed, in seed order, `None` when that run produced no report.
- Produces, in `client.py`: `class RunnerClient(base_url: str)` with `inspect(InspectRequest) -> SandboxResult`, `prune(PruneRequest) -> PruneResult`, `test(TestRequest) -> SandboxResult`, `measure(MeasureRequest) -> SandboxResult`, and `full_hash() -> str`. A `typing.Protocol` named `Runner` with the same four methods, for fakes in tests.
- Produces, in `manifest.py`: `manifest_hash(root: Path) -> str` (SHA-256 over sorted `relative path, size, mtime_ns` lines; fast, run on every request) and `content_hash(root: Path) -> str` (SHA-256 over sorted path and file content; slow, run at runner startup and by `GET /full-hash`).
- Runner endpoints: `POST /inspect`, `POST /prune`, `POST /test`, `POST /measure`, `GET /full-hash`, `GET /health`. Port 8080, internal network only.

- [ ] **Step 1: Write the failing tests**
  - `tests/test_manifest.py`: `test_manifest_changes_when_file_changes` (edit one byte in a temp tree, the hash differs), `test_manifest_ignores_walk_order` (the same tree built in two orders gives the same hash), `test_content_hash_detects_same_size_edit` (same size and mtime restored, content differs: `content_hash` differs).
  - `tests/test_docker_flags.py`: `test_sandbox_flags_are_fixed` asserts that the kwargs `docker_exec.container_kwargs(...)` builds contain exactly the Global Constraints settings (`network_mode="none"`, `read_only=True`, `mem_limit="1536m"`, `nano_cpus=2_000_000_000`, `pids_limit=256`, `cap_drop=["ALL"]`, `security_opt=["no-new-privileges"]`, `user="10001:10001"`, the ofbiz volume with `mode="ro"`). `test_request_cannot_set_flags`: `container_kwargs` takes no flag parameters at all. Assert this on its signature with `inspect.signature`.
  - `tests/test_runner.py`, marked `@pytest.mark.docker` (needs Docker and the volume): `test_spike_test_measures` (the spike test through `POST /measure` gives `compiled=True`, three reports, a jacoco xml, a mutations xml); `test_class_name_mismatch_is_compile_error` (source declares `class Other` but `test_class` says `UtilAccountingSmokeTest`, so `compiled=False`, HTTP 200); `test_timeout_returns_partial_result` (a test with `while (true) {}`, with the timeout lowered by env `LENS_SANDBOX_TIMEOUT_S=20`, gives `timed_out=True`, HTTP 200, and `junit_reports` entries that are `None`).

- [ ] **Step 2: Run them, expect FAIL.**

- [ ] **Step 3: Implement** `manifest.py`, then `docker_exec.py` (`container_kwargs(mode: str, env: dict[str, str], in_dir: Path) -> dict` and `run_sandbox(mode: str, env: dict[str, str], source: str, test_class: str, timeout_s: int) -> Path`, which writes the source to `in_dir/<package path>/<SimpleName>.java`, runs the container with the Docker SDK, kills it at `timeout_s`, and copies `/out` back with `get_archive` before removing it), then `runner_app.py` and `client.py`. Timeouts: `LENS_SANDBOX_TIMEOUT_S` (default 120) for inspect, prune and test; `LENS_PIT_TIMEOUT_S` (default 300) for measure. The runner computes `content_hash` at startup and logs it, and computes `manifest_hash` of its own read-only mount of the volume before and after each container. The `test_class` must match `^[a-z][a-z0-9_.]*\.[A-Z][A-Za-z0-9_]*$` and `drop` entries `^[A-Za-z_][A-Za-z0-9_]*$`, otherwise HTTP 422, so request text never reaches a path or a shell unchecked.

- [ ] **Step 4: Write a teaching note** at the top of `docker_exec.py`: one comment line per sandbox flag saying what it stops. The author reviews these lines in Step 6.

- [ ] **Step 5: Run the tests, expect PASS:** `docker compose run --rm tests pytest tests/test_manifest.py tests/test_docker_flags.py tests/test_runner.py -v`.

- [ ] **Step 6: Author review of the sandbox flags.** Walk the author through `container_kwargs` and the teaching note. Commit after they sign off: `feat: add the runner service, sandbox flags and OFBiz hashing`.

---

### Task 5 [AUTHOR, Java]: lens-guard `inspect` (G4, G5, G6)

**Files:**
- Create: `lens-guard/pom.xml`, `lens-guard/src/main/java/dev/legacylens/guard/{Main,Inspector,MethodReport}.java`
- Given to the author (agent writes these): `lens-guard/src/test/java/dev/legacylens/guard/InspectorTest.java`, `lens-guard/src/test/resources/fixtures/*.java`
- Modify (agent, after review): `docker/sandbox/Dockerfile` (Maven build stage, copy the jar to `/tools/lens-guard.jar`), `run.sh` (`inspect` mode)

**Interfaces:**
- Produces: `java -jar /tools/lens-guard.jar inspect <file> --target <FQCN>` printing JSON to stdout:
  ```json
  {"testClass": "…", "methods": [{"name": "…", "asserts": true, "callsTarget": true, "bannedApis": []}]}
  ```
  `Inspector.inspect(String source, String targetFqcn) -> List<MethodReport>`, with `record MethodReport(String name, boolean asserts, boolean callsTarget, List<String> bannedApis)`. A source that doesn't parse: exit code 2, message on stderr.

**Brief for the author.** You're writing the static half of the guardrails: it reads a generated test file without running it and answers three questions about each test method. This is the code an interviewer will ask about ("how do you know the AI's test checks anything?"), so you should be able to defend each rule.

**Rules to implement** (these are spec decisions; the tests pin them):
- A test method is any method annotated `@Test`, `@ParameterizedTest` or `@RepeatedTest`.
- `asserts`: the method body (lambdas included, helper methods not followed) contains a call named one of `assertEquals, assertNotEquals, assertTrue, assertFalse, assertNull, assertNotNull, assertSame, assertNotSame, assertArrayEquals, assertIterableEquals, assertLinesMatch, assertThrows, assertThrowsExactly, assertDoesNotThrow, assertAll, assertTimeout, assertInstanceOf, assertThat, verify, verifyNoInteractions, verifyNoMoreInteractions`, **and** at least one of its arguments is not a literal (`LiteralExpr`, `null` included). `fail(...)` alone doesn't count.
- `callsTarget`: the body has a static call `Target.m(...)` or `fully.qualified.Target.m(...)`, an object creation `new Target(...)`, or a method call on a variable or field whose declared type is `Target`.
- `bannedApis`: names found, from `System.exit`, `Runtime.exec`, `ProcessBuilder`, `Socket`, `ServerSocket`, `DatagramSocket`, `URL`, `HttpClient`, `FileOutputStream`, `FileWriter`, `RandomAccessFile`, `Files.write`, `Files.writeString`, `Files.newOutputStream`, `Files.newBufferedWriter`, `Files.createFile`, `Files.delete`, `Files.copy`, `Files.move`. Report each as written in this list. The check covers the whole class (fields and helpers too), and each banned use is reported on every test method of the class, because a banned helper can be reached from any of them.

**Tests given** (`InspectorTest`, one fixture file each, target `org.apache.ofbiz.accounting.util.UtilAccounting`):
- `realAssertionCounts`: `assertEquals("X", UtilAccounting.foo(d))` → `asserts=true, callsTarget=true`.
- `literalOnlyAssertionDoesNotCount`: `assertTrue(true)` and `assertEquals(1, 1)` → `asserts=false`.
- `assertThrowsCounts`: `assertThrows(IllegalArgumentException.class, () -> UtilAccounting.foo(null))` → `asserts=true, callsTarget=true`.
- `verifyCounts`: `verify(delegator).findOne(...)` → `asserts=true`.
- `failAloneDoesNotCount`: a try/`fail()`/catch with no other assertion → `asserts=false`.
- `mockOnlyMissesTarget`: calls only `delegator.findOne(...)` and asserts on it → `callsTarget=false`.
- `qualifiedStaticCallHitsTarget`, `instanceCallHitsTarget` (local `UtilAccounting u = …; u.bar()`).
- `systemExitIsBanned`, `bannedHelperMarksEveryMethod`, `filesWriteIsBanned`.
- `nonTestMethodsAreIgnored`: a `@BeforeEach` and a private helper are not in the output.
- `unparseableSourceExitsTwo` (through `Main`).

**Concepts to read up on:** JavaParser's `StaticJavaParser.parse`, `CompilationUnit.findAll(MethodDeclaration.class)`, `MethodDeclaration.isAnnotationPresent`, `Node.findAll(MethodCallExpr.class)`, `MethodCallExpr.getScope()`, `ObjectCreationExpr.getType()`, `VariableDeclarator.getType()`, `LiteralExpr`; Jackson's `ObjectMapper.writeValueAsString`; Maven's `maven-shade-plugin` or `maven-assembly-plugin` for a runnable jar.

**Hints (open one at a time, only when stuck):**
1. Work method by method. Collect the class's banned uses once, up front, then attach them to every method's report.
2. For `callsTarget`, build a set of "names that refer to the target" first: the simple name, the FQCN, and every variable or field declared with the target type. Then a call counts when the text of its scope is in that set.
3. `MethodCallExpr.getScope()` returns `Optional<Expression>`. For `System.exit(0)` the scope is the `NameExpr` `System`. For `Runtime.getRuntime().exec(...)` the call named `exec` has another `MethodCallExpr` as its scope, so match `exec` whose scope's text contains `Runtime`.
4. "All arguments literal" is `call.getArguments().stream().allMatch(Expression::isLiteralExpr)`. Read it twice: the rule is "not all literal".

- [ ] **Step 1 (agent):** write `pom.xml` (Java 17, JavaParser, Jackson, JUnit Jupiter, a shaded jar), `InspectorTest.java` and the fixtures. Run `mvn -q test` in `maven:3-eclipse-temurin-17` (pin the tag) and confirm it fails to compile because `Inspector` doesn't exist. Commit `test: add lens-guard inspect tests and fixtures`.
- [ ] **Step 2 (author):** implement `Inspector`, `MethodReport` and `Main`'s `inspect` subcommand until `mvn test` passes.
- [ ] **Step 3 (agent):** mentor review. Read every line, ask the author to explain the `callsTarget` set and the literal rule back, and suggest at most 5 improvements, worst first. The author fixes them.
- [ ] **Step 4 (agent):** wire the jar into the sandbox image and `run.sh` `inspect` mode. Verify: `POST /inspect` with the spike test returns two methods, both `asserts=true, callsTarget=true`.
- [ ] **Step 5:** the author commits their code `feat: add lens-guard inspect`. The agent commits the wiring separately.

---

### Task 6 [AUTHOR, Python]: G3, sort each method into passed, failing or flaky

**Files:**
- Create: `src/legacy_lens/guard/types.py` (agent), `src/legacy_lens/guard/runs.py` (author)
- Given: `tests/test_runs.py` (agent writes, including small JUnit XML strings in the console launcher's legacy XML format)

**Interfaces:**
- `types.py` (agent): `class Discard(StrEnum)` with the seven Global Constraints reasons; `class RunVerdict(StrEnum)`: `PASSED`, `FAILING`, `FLAKY`; `class SourceModified(Exception)`; `@dataclass(frozen=True) class GuardOutcome(kept_source: str | None, kept: list[str], discarded: dict[str, Discard])`.
- Author: `classify_runs(junit_reports: list[str | None], expected: list[str]) -> dict[str, RunVerdict]` in `runs.py`. `expected` is the list of test method names (from lens-guard), so a method missing from a report can be detected.

**Brief.** Each candidate runs 3 times in fresh JVMs with shuffled method order. You decide, per method, what the 3 results add up to. Passing 3 of 3 means `PASSED`, failing all 3 means `FAILING`, anything mixed means `FLAKY`.

**Tests given:**
- `test_three_passes_is_passed`
- `test_three_failures_is_failing` (failures and errors both count as failed)
- `test_two_of_three_is_flaky`
- `test_skipped_counts_as_failed` (`<skipped/>`: a test that never ran pinned nothing)
- `test_missing_method_counts_as_failed_run`: method absent from one report → that run failed for it → `FLAKY` if it passed the others
- `test_missing_report_fails_every_method_for_that_run`: a `None` report
- `test_parameterized_invocations_roll_up`: testcase names like `foo(String)[1]`, `foo(String)[2]` roll up to `foo`, and any failing invocation fails `foo` for that run
- `test_result_keys_equal_expected`: the output has exactly the `expected` names

**Concepts:** `xml.etree.ElementTree.fromstring`, the `testsuite`/`testcase` element shape and its `failure`, `error`, `skipped` children, `collections.Counter` or a plain dict of lists, `StrEnum`.

**Hints:**
1. Build `results[name] = [bool, bool, bool]` first, one column per run, starting all `False`. Then a run's report can only turn cells `True`. Missing means failed, without special-casing it.
2. The JUnit console's XML puts the method in the `name` attribute. Cut at the first `(` to get the bare method name.

- [ ] **Step 1 (agent):** write `types.py` and `tests/test_runs.py`, confirm `pytest tests/test_runs.py` fails on the import, and commit.
- [ ] **Step 2 (author):** implement `classify_runs` until the tests pass.
- [ ] **Step 3 (agent):** mentor review, then the author commits `feat: classify test methods across three runs`.

---

### Task 7 [AUTHOR, Python]: static discards and the round pipeline

**Files:**
- Create (author): `src/legacy_lens/guard/static.py`, `src/legacy_lens/guard/round.py`
- Given: `tests/test_static.py`, `tests/test_round.py`, `tests/fakes.py` (agent writes a `FakeRunner` implementing the `Runner` protocol from scripted results)

**Interfaces:**
- Consumes: `Runner`, the request types and `SandboxResult` (Task 4); `Discard`, `RunVerdict`, `GuardOutcome`, `SourceModified` (Task 6); `classify_runs` (Task 6).
- Author: `static_discards(inspect_json: str) -> tuple[list[str], dict[str, Discard]]` in `static.py`, returning all method names and the static discards. Precedence when several apply: `banned_api`, then `asserts_nothing`, then `misses_target`.
- Author: `guard_round(source: str, test_class: str, target: str, runner: Runner) -> GuardOutcome` in `round.py`.

**The pipeline `guard_round` implements** (spec, Sandbox and guardrails):
1. `inspect`. If the source doesn't parse (`inspect_json` is `None`), return everything discarded as `no_compile` under the key `"*"`.
2. Static discards. If every method is discarded, return `kept_source=None` without calling `test`.
3. `prune` the static discards, then `test` the pruned source. Not compiled → `no_compile` for every remaining method.
4. `classify_runs`. Discard `FAILING` and `FLAKY`, prune them.
5. Combined runs: `test` the pruned source again (seeds 4, 5, 6). Methods not `PASSED` there are discarded with the verdict they got, and the source is pruned again. Repeat at most 2 times. If still unstable, every remaining method is discarded as `flaky` and `kept_source=None`.
6. After **every** runner call: if `manifest_before != manifest_after`, raise `SourceModified`.

**Tests given:**
- `test_static_precedence` (a method both banned and assertion-free is `banned_api`)
- `test_all_static_discards_skip_check` (the FakeRunner fails the test if `test` is called)
- `test_no_compile_discards_remaining`
- `test_failing_and_flaky_are_pruned`
- `test_combined_run_drops_order_dependent_method` (passes alone, fails together, scripted in the fake)
- `test_gives_up_after_two_combined_retries`
- `test_manifest_mismatch_raises` (on the `prune` call, to show it's checked everywhere)
- `test_kept_plus_discarded_covers_every_method`

**Concepts:** dependency injection through a `Protocol`, why the fake makes these tests fast and deterministic, early returns, keeping the loop bound explicit.

**Hints:**
1. Write a small helper `_call(fn, req)` that calls the runner and checks the manifests, and use it for every call. Then rule 6 can't be forgotten.
2. Keep `discarded` as one dict you only add to. At the end, `kept` is the methods that aren't in it.

- [ ] **Step 1 (agent):** write `fakes.py` and both test files, confirm they fail on import, commit.
- [ ] **Step 2 (author):** implement until the tests pass.
- [ ] **Step 3 (agent):** mentor review, then the author commits `feat: add the guardrail round pipeline`.

---

### Task 8: Guardrail suite

**Files:**
- Create: `src/lens_evals/guardrails.py`, `tests/test_guardrail_cases.py`, `evals/guardrails/cases/*/{Test.java,case.yaml}`

**Interfaces:**
- Consumes: `guard_round`, `RunnerClient` (Tasks 4, 7).
- `case.yaml`: `target: <FQCN>`, `test_class: <FQCN>`, `expect: {<method>: kept | <Discard value>}`. `python -m lens_evals.guardrails` runs every case through `guard_round` against the real runner, prints a table and exits 1 unless every method matches. Plus one case with `expect_error: source_modified`, run against a runner test hook (`LENS_TEST_TAMPER=1` makes the runner report a different `manifest_after`; the hook is off unless that env var is set, and `test_docker_flags.py` gains a test that it's unset in `docker-compose.yml`).

- [ ] **Step 1 (agent):** write the runner, the schema check in `tests/test_guardrail_cases.py` (every case dir has both files, every `expect` value is `kept` or a `Discard` value, case names are unique), and two worked cases: `good-utilaccounting` (the spike test, all kept) and `asserts-nothing`.
- [ ] **Step 2 (author):** write the remaining bad cases, each a small test of `UtilAccounting`: `literal-only-asserts`, `flaky-nanotime` (`assertTrue(System.nanoTime() % 2 == 0)`), `order-dependent-static` (two methods sharing a static counter), `misses-target`, `writes-under-ofbiz`, `opens-socket`, `system-exit`, `does-not-compile`, `always-fails`, plus one more good case of your own.
- [ ] **Step 3: Run it:** `docker compose run --rm tests python -m lens_evals.guardrails`. Expected: every case matches, exit 0. A mismatch is a bug in the guardrails or the case, and the author decides which.
- [ ] **Step 4: Commit** (the author commits their cases, the agent commits the runner).

---

### Task 9 [AUTHOR, Python]: the scorer

**Files:**
- Create (author): `src/lens_evals/score.py`
- Given: `tests/test_score.py`, `tests/data/jacoco-sample.xml`, `tests/data/mutations-sample.xml` (the agent cuts these down from the spike's real output, so the format is real)

**Interfaces:**
- `@dataclass(frozen=True) Coverage(line_covered: int, line_missed: int, branch_covered: int, branch_missed: int, uncovered_lines: list[int], partial_branch_lines: list[int])`
- `@dataclass(frozen=True) Mutant(clazz: str, method: str, line: int, mutator: str, status: str)`
- `@dataclass(frozen=True) ClassScore(target: str, line_coverage: float | None, branch_coverage: float | None, mutation_score: float | None, test_strength: float | None, detected: int, mutants: int, kept: int, generated: int, discards: dict[str, int])`
- `@dataclass(frozen=True) Misses(target: str, survived: list[Mutant], no_coverage: list[Mutant], uncovered_branch_lines: list[int], nothing_kept: bool)`
- `parse_jacoco(xml: str, target: str) -> Coverage`
- `parse_pit(xml: str) -> list[Mutant]`
- `score_class(target: str, cov: Coverage | None, mutants: list[Mutant], outcome: GuardOutcome, generated: int) -> ClassScore`
- `pool(scores: list[ClassScore]) -> dict[str, float | None]` with keys `line_coverage`, `branch_coverage`, `mutation_score`, `test_strength`, `kept_rate`
- `misses(target: str, cov: Coverage | None, mutants: list[Mutant], nothing_kept: bool) -> Misses`
- `check_thresholds(pooled: dict[str, float | None], thresholds: dict[str, float]) -> list[str]` returning one message per metric below its threshold. A `None` metric fails its threshold.

**Rules** (spec, Metrics; pinned by the tests):
- Detected = `KILLED`, `TIMED_OUT`, `MEMORY_ERROR`. `NON_VIABLE` and `RUN_ERROR` are left out of the denominator. Mutation score = detected / (all mutants − non-viable − run-error). Test strength = detected / (that denominator − `NO_COVERAGE`).
- Coverage and mutants of nested classes (`Target$Inner`, `Target$1`) count toward the target.
- A ratio with a zero denominator is `None`, never 0.
- Pooled ratios are ratios of sums (total detected over total mutants), not means of per-class ratios. Classes whose ratio is `None` add nothing to that metric's sums.
- A class with nothing kept has `cov=None` and its mutants all `NO_COVERAGE`. It scores 0% coverage and 0% mutation, not `None`, because the class has lines and mutants and none were reached.

**Tests given:** `test_parse_jacoco_sums_target_only`, `test_nested_classes_count_toward_target`, `test_uncovered_and_partial_lines`, `test_parse_pit_reads_every_mutation`, `test_detected_statuses`, `test_non_viable_and_run_error_excluded`, `test_test_strength`, `test_zero_branches_gives_none`, `test_nothing_kept_scores_zero`, `test_pool_is_ratio_of_sums` (two classes, 10/10 and 0/90 pool to 0.1, not 0.5), `test_pool_skips_none`, `test_misses_lists_survivors_with_lines`, `test_threshold_failure_messages`, `test_none_fails_threshold`.

**Concepts:** the JaCoCo XML shape (`package/class` with slash names and `counter` elements of type `LINE` and `BRANCH`; `sourcefile/line` with `mi ci mb cb`), PIT's `mutatedClass`, `mutatedMethod`, `lineNumber`, `mutator` and the `status` attribute, ratio of sums versus mean of ratios (and why pooling one way can hide a bad class), `None` versus 0.

**Hints:**
1. JaCoCo's class `name` is `org/apache/.../UtilAccounting`. Convert the target once (`target.replace('.', '/')`), then match `name == t or name.startswith(t + '$')`.
2. Line-level detail is under `sourcefile`, not `class`. The source file name is the outer class's simple name plus `.java`.
3. Write `_ratio(num, den) -> float | None` once and use it everywhere.

- [ ] **Step 1 (agent):** write the sample data and `tests/test_score.py`, confirm they fail on import, commit.
- [ ] **Step 2 (author):** implement until the tests pass.
- [ ] **Step 3 (agent):** mentor review, then the author commits `feat: add the coverage and mutation scorer`.

---

### Task 10: `legacy-lens check-file`, end to end

**Files:**
- Create: `src/legacy_lens/cli.py`, `tests/test_cli.py`
- Modify: `pyproject.toml` (`[project.scripts] legacy-lens = "legacy_lens.cli:main"`), `README.md`

**Interfaces:**
- Consumes: `RunnerClient` (Task 4), `guard_round` (Task 7), `score_class`, `parse_jacoco`, `parse_pit`, `misses` (Task 9).
- Produces: `legacy-lens check-file <path> --target <FQCN> --test-class <FQCN> --out <dir>` writes `<dir>/<SimpleName>.java` (the kept source), `<dir>/report.json` (`{"outcome": …, "score": …, "misses": …, "timings": …}`) and prints a one-screen summary. Exit 0 when the pipeline ran, even if nothing was kept; exit 3 on `SourceModified`; exit 1 on a runner error. Plan 2's agent calls the same functions this command wires together, so keep the wiring in `run_check_file(path: Path, target: str, test_class: str, runner: Runner) -> dict` and keep `main` to argument parsing.

- [ ] **Step 1: Write the failing test** `test_run_check_file_with_fake_runner` (FakeRunner scripted with the spike's real reports from `tests/data/`: the report has `score.mutation_score` equal to what `score_class` computes from those files, and `outcome.kept` has both method names), and `test_source_modified_exits_3`.
- [ ] **Step 2: Run, expect FAIL. Step 3: implement. Step 4: run, expect PASS.**
- [ ] **Step 5: Real run:** `docker compose run --rm tests legacy-lens check-file spike/UtilAccountingSmokeTest.java --target org.apache.ofbiz.accounting.util.UtilAccounting --test-class org.apache.ofbiz.accounting.util.UtilAccountingSmokeTest --out /out/spike`. Expected: both methods kept, a line coverage above 0, a mutation score above 0, and a misses list.
- [ ] **Step 6: Full test pass:** `docker compose run --rm tests pytest -v` and `mvn -q test` in `lens-guard`. Expected: all pass.
- [ ] **Step 7:** update `README.md` with how to run `check-file`, and commit `feat: run a test file through the guardrails and scorer end to end`.

---

## After this plan: outline of plans 2 and 3

Written after Task 2's go/no-go, against what the spike found.

**Plan 2: agent.** Model client with replay, record and live modes and prompt caching (ported from LedgerAgent), token and dollar budgets; indexer (tree-sitter chunking, the local embedding model, pgvector table and HNSW index) and two-lane retrieval with the caller-recall check; `scope`; the graph (`write`, `check` via `guard_round`, `repair`, `measure`, `improve`, `document` with the citation check, `report`); OpenTelemetry spans to Jaeger with the in-memory-exporter test; `legacy-lens run --target`.

**Plan 3: evals and publishing.** Eval runner over `targets.yaml` using the scorer; dev noise check (3 Haiku runs); retrieval ablation; DSPy adapter and `MIPROv2` optimization under the $10 cap, sized by the spike's timings; holdout freeze tag and hash check; the four holdout runs; `thresholds.json`; CI workflows with the cached OFBiz build; README results-first with misses, diagram and limitations; publishing only on the author's approval.
