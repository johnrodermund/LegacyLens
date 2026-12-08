# LegacyLens design

Date: 2026-11-02. Status: draft for review.

## Purpose

LegacyLens is a LangGraph agent in Python that takes an untested Java class in Apache OFBiz's accounting component, writes characterization unit tests (JUnit 5 + Mockito) and short documentation for it, runs them in a sandbox, and keeps only tests that compile, pass, are stable across 3 runs, and assert something real.

It is a portfolio project for agentic engineering roles that rebuild legacy ERP systems with AI, and the posting's "Automate the Untestable: use AI to wrap legacy business logic in modern unit tests and documentation". Each required piece closes a named gap on the author's resume:

| Piece | Gap it closes |
| --- | --- |
| Real legacy ERP (OFBiz, about 20 years old) | Only synthetic data so far |
| Characterization tests and docs | Nothing for "Automate the Untestable" |
| Retrieval with Postgres + pgvector | No vector database |
| DSPy optimization of the test-writing prompt | No DSPy |
| OpenTelemetry tracing to Jaeger | No OpenTelemetry |
| Author hand-writes the scorer and guardrails | Doubt about hands-on building |

LedgerAgent (`github.com/johnrodermund/ledger-agent`) is the style and rigor reference: README leads with measured holdout results, misses are published, runs replay from recordings with no API key, and CI enforces thresholds.

## Success criteria

The project is done when:

1. The repo is public-ready (published to `github.com/johnrodermund/legacy-lens` only once the author approves).
2. The README leads with measured holdout results: line and branch coverage, mutation score, kept-test rate and cost, for four configurations, with misses listed.
3. The README has an architecture diagram, run instructions and a limitations section.
4. `docker compose up` runs the whole pipeline with no API key by replaying recorded model responses.
5. CI on GitHub Actions passes: unit tests, the guardrail suite at 100%, and a holdout replay at or above `evals/thresholds.json`.
6. The author can explain every part, and wrote the eval scorer and guardrail rules themself.

## Decisions

| Decision | Choice | Why |
| --- | --- | --- |
| Kind of test | Mocked unit tests, JUnit 5 + Mockito | Runs in seconds with no OFBiz server, so 3-run stability checks and PIT are affordable on every candidate. OFBiz already uses this style (`applications/content/src/test/java/.../DataServicesTest.java` mocks `Delegator` and `DispatchContext`). |
| Test execution | Throwaway sandbox container with plain CLI tools: `javac`, JUnit console launcher, JaCoCo agent, PIT command line | Each step is a readable command. Fresh container per check, so no shared state between candidates. No Gradle startup per run. |
| Embeddings | Local open model, `jina-embeddings-v2-base-code`, pinned revision, CPU | No second API key, deterministic vectors, CI can rebuild the index. |
| Default model | Claude Sonnet 5.5 (`claude-sonnet-5-5`) | Required by the brief. |
| Cheaper model | Claude Haiku 5.5 (`claude-haiku-5-5`) | Comparison column, and the model DSPy optimizes on. |
| DSPy budget | Optimize on Haiku under a hard $10 cap | A local model is not practical on the build machine (11 GB RAM, integrated GPU). Keeps one provider. Total project spend about $20 to $30. |
| Who writes what | Author hand-writes the scorer and guardrail rules from helping prompts, reviewed by Claude as teaching | See "Ownership". |

## OFBiz facts this design relies on

Read from `apache/ofbiz-framework` trunk on 2026-11-02 (last commit `ed7d8095d3`, 2026-11-01). The build pins one commit, chosen in phase 0 and recorded in `ofbiz.lock`.

- Java 17, Gradle build. JUnit Jupiter, Mockito and Hamcrest are already test dependencies.
- The accounting component has 17 Java classes in `applications/accounting/src/main/java` and no Java unit tests. Its only tests are Groovy integration tests that need a running OFBiz with demo data.
- Much of the general ledger logic is minilang XML (`minilang/ledger/AcctgTransServices.xml`) and Groovy, not Java. This project covers Java only.
- Accounting entities are defined in `applications/datamodel/entitydef/accounting-entitymodel.xml`.
- Candidate target classes, at 850 lines or fewer: `GeneralLedgerServices` (80), `PeriodServices` (104), `GlEvents` (137), `AgreementServices` (184), `BillingAccountWorker` (222), `FinAccountProductServices` (276), `UtilAccounting` (330), `PaymentWorker` (374), `FinAccountServices` (571), `TaxAuthorityServices` (772), `InvoiceWorker` (842).

## Architecture

### Containers

Docker Compose runs the stages in sequence, never all at once, so the stack fits in 11 GB of RAM.

| Service | Role |
| --- | --- |
| `ofbiz-build` | Clones OFBiz at the pinned commit, compiles it once, and exports compiled classes plus the resolved test runtime classpath to the `ofbiz` volume. Idles after success. |
| `db` | Postgres 16 with pgvector. |
| `indexer` | Chunks and embeds the OFBiz corpus into `db`. |
| `runner` | The only service with the Docker socket. Exposes one HTTP operation, `check`, on the internal network, and starts a `sandbox` container per call. |
| `sandbox` | Image only, started by `runner`. JDK 17, JUnit console launcher, JaCoCo, PIT with its JUnit 5 plugin, and the `lens-guard` tool. |
| `agent` | The LangGraph agent. Talks to `db`, `runner` and the model client. No Docker socket. |
| `evals` | Runs the guardrail suite and the agent over the target split, and writes results. |
| `jaeger` | Jaeger all-in-one, receiving OTLP. |
| `tests` | Profile-only service for `pytest` and the `lens-guard` tests. |

The pattern from LedgerAgent carries over: one-shot services idle on success behind a health-check marker, so `up --abort-on-container-exit` stops only on failure.

### Agent graph (one run per target class)

```mermaid
flowchart LR
    scope --> retrieve --> write --> check
    check -->|compile error, repairs left| repair --> check
    check -->|compile error, no repairs left| measure
    check -->|compiled| prune --> measure
    measure -->|round 1| improve --> write
    measure -->|round 2| document --> report([report])
```

- `scope` (code, no model): parses the target class with tree-sitter and lists public methods, entity names in string literals, service names passed to `runSync`/`runAsync`, and OFBiz API types used.
- `retrieve`: assembles context (see Retrieval).
- `write` (model, DSPy module): writes one JUnit 5 test class for the target. Characterization means it pins current behaviour, including behaviour that looks wrong. Suspected bugs go on a list in the output; nothing is fixed.
- `check`: calls `runner` with the source. Compile errors go to `repair`, at most 2 times per round. A file that still does not compile is discarded whole (`no_compile`), and `measure` scores the round's kept tests, which may be none.
- `repair` (model): gets the compiler errors and returns a corrected file.
- `prune`: applies the guardrail rules (see Guardrails) and removes discarded methods.
- `measure`: JaCoCo line and branch coverage and PIT mutation score on the target class only, for the kept tests.
- `improve`: round 2 only. Gives `write` the uncovered lines and surviving mutants through the module's `feedback` input, which is empty in round 1. New methods are added to the kept suite and go through the same guardrails. Both rounds are scored.
- `document` (model): writes a short Markdown doc: purpose, behaviour per public method, entities and services touched, suspected bugs. Every behaviour statement must cite a kept test method by name. Code rejects a doc that cites a test that does not exist, and `document` gets one retry.
- `report`: writes the kept test file, the doc, and a JSON report with metrics, discard counts, tokens and cost.

If round 1 keeps nothing, round 2 still runs, from scratch with the round 1 failures as feedback. If both rounds keep nothing, `document` is skipped and the class is reported with zero coverage.

### Budgets

Each run has a token cap and a dollar cap per model, set in config. Each model call is checked against both before it is sent. Hitting a cap stops the run at the next node boundary, keeps what was already kept, and marks the run incomplete in the report. DSPy optimization has its own $10 cap, enforced by the same client.

## Retrieval

### Corpus

All from the pinned OFBiz commit:

- `applications/accounting`: Java, Groovy, minilang, `servicedef/*.xml`.
- `applications/datamodel/entitydef`: accounting, party, order and product entity models.
- Java and Groovy elsewhere in `applications/` (about 670 files), for callers of target methods.
- Framework APIs that tests have to mock: `Delegator`, `GenericValue`, `GenericEntity`, `EntityQuery`, `DispatchContext`, `LocalDispatcher`, `ServiceUtil`, `UtilMisc`. `EntityQuery` matters most, because mocking `EntityQuery.use(delegator).from(...).where(...).queryOne()` correctly needs the `Delegator` calls it makes underneath.

### Chunks and storage

Java and Groovy are chunked by method (tree-sitter), with the class header as its own chunk. XML is chunked by element: one `<entity>`, `<view-entity>` or `<service>` per chunk. Minilang is chunked by `<simple-method>`.

Table `chunks`: `id`, `kind` (java_method, groovy_method, entity, service, minilang_method, class_header), `name`, `path`, `start_line`, `end_line`, `commit`, `text`, `embedding vector(768)`. HNSW index on `embedding` with cosine distance. The index is built once per OFBiz commit; the indexer skips work when the commit has not changed.

### Lookup

Two lanes, on purpose:

1. Exact lookup for names that `scope` found. Each entity name maps to its `entity` chunk and each service name to its `service` chunk by SQL equality. Vector search is the wrong tool for a known exact name.
2. Vector search, top k per query, for callers and usages of each public method, similar code, and the framework internals behind the APIs used. The query is the method's signature and body.

Results are merged, deduplicated by chunk id, ordered exact-lookup first, then by distance, and cut to a 12,000-token budget. The target class is sent whole, outside that budget. Chunks from the target class itself are excluded from search results.

### Retrieval evals

- Caller recall@k, no model: ground truth is a deterministic search of the corpus for references to each dev target method; vector search results are scored against it.
- Ablation on dev with Haiku: retrieval off versus on, compared on mutation score, about $1 to $2. Published whichever way it comes out.

## Sandbox and guardrails

### Sandbox boundary

The model only produces Java source text. It never runs commands and never chooses paths. `runner` writes the source to a fixed path in a fresh temp folder and starts `sandbox` with settings the request cannot change:

- `--network none`
- `--read-only` root filesystem, with a `tmpfs` work folder as the only writable place
- the `ofbiz` volume mounted read-only
- `--memory`, `--cpus` and `--pids-limit` limits
- a non-root user and `--cap-drop ALL`
- a timeout: about 2 minutes for compile plus 3 test runs, about 5 minutes for PIT

The Docker socket is never mounted in `agent`, because access to it is effectively root on the host.

### Rules, per test method

| Rule | Check | Discard reason |
| --- | --- | --- |
| G1 | OFBiz untouched: read-only mount, plus a fast manifest hash (path, size, modification time) of the `ofbiz` volume before and after each check, and a full content hash when `runner` starts and at the end of each eval run. A mismatch fails the whole run, not one method. | `source_modified` |
| G2 | Compiles, after at most 2 repairs. | `no_compile` (whole file) |
| G3 | Passes in 3 of 3 fresh-JVM runs, each with a different random method order. | fails in all 3: `failing`; mixed: `flaky` |
| G4 | Contains a real check: a JUnit `Assertions` call, `assertThrows`, Hamcrest `assertThat`, or Mockito `verify`. An assertion whose compared arguments are all literals does not count. | `asserts_nothing` |
| G5 | Calls the class under test: a static call on it, a constructor call, or a call on a field or local of its type. | `misses_target` |
| G6 | Uses none of a banned list: `System.exit`, `Runtime` (exec, halt, shutdown hooks), `ProcessBuilder`, `java.net` sockets and URLs, file writes through `java.io`/`java.nio`, and loading classes by name. Second line of defence behind the sandbox, and the only one against a test that rewrites its own report: tests run as the same user as the tools. | `banned_api` |

G4, G5 and G6 are static checks done by `lens-guard` before any test runs. G3 runs on what passes them.

After pruning, the kept methods run together 3 times in random order. Methods that fail in the combined run are dropped and the run repeats, at most 2 times. If the suite still fails, the round keeps nothing and the report says so.

Discard counts per reason per class are part of every report and published in the README.

### lens-guard

A small Java 17 command-line tool, built with Maven, using JavaParser:

- `lens-guard inspect <test.java> --target <fqcn>`: prints JSON with each test method and the G4, G5 and G6 results.
- `lens-guard prune <test.java> --drop m1,m2`: removes the named methods and keeps the rest of the file's formatting (JavaParser's lexical-preserving printer).

### Guardrail suite

A library of hand-made test files with no model involved:

- Bad: no assertion, literal-only assertions, flaky on `System.nanoTime`, depends on leaked static state between methods, never calls the target, writes under `/ofbiz`, opens a socket, calls `System.exit`, does not compile.
- Good: a set of correct tests for one target class.

Each bad case declares its expected discard reason. The suite passes only if every bad case is discarded for that reason and every good case is kept. CI requires 100%. This figure measures the guardrails, not the agent.

## Evals

### Phase 0 spike (go/no-go)

Before anything else, on the build machine: build OFBiz in Docker at a pinned commit, then in the sandbox compile and run one hand-written trivial test of `UtilAccounting`, and get a JaCoCo report and a PIT report. If PIT cannot run against the OFBiz classpath, stop and re-plan before building on top. The spike also records how long one sandbox check and one PIT run take, which sizes the DSPy run and the CI timeout.

The spike also checks each candidate class: it must load with mocked dependencies and PIT must generate at least 20 mutants for it. Classes that fail are dropped, with the reason recorded.

### Targets and split

Up to 10 surviving candidates are split 6 dev / 4 holdout by a seeded random draw, stratified by size (small under 250 lines, medium 250 to 500, large over 500). The seed, the draw and the result are committed in `evals/targets.yaml` before any prompt is written. With 8 or 9 survivors the holdout is 3 and dev is the rest, and the README says so. Fewer than 8 survivors is a NO-GO for the author to decide on.

### Metrics

Per class, and pooled across a split:

- line coverage and branch coverage of the target class (JaCoCo)
- mutation score: killed mutants over all mutants on the target class (PIT, `DEFAULTS` mutator group); pooled is total killed over total mutants
- test strength: killed over covered mutants
- kept-test rate: kept test methods over generated test methods
- discard counts by reason
- tokens (input, output, cache read, cache write), cost and wall time

Baseline is 0% coverage and 0% mutation score, because the accounting component has no Java unit tests today. The README states this instead of calling the results "gained".

Misses, per class: surviving mutants (method, line, mutator), uncovered branches, and any class where nothing was kept. All are published.

### Noise check

The dev split runs 3 times on Haiku with the baseline prompt, about $1. The spread of pooled mutation score across those runs is the noise band. A holdout difference smaller than the noise band is reported as noise.

### DSPy

- DSPy optimizes the `write` step only. `repair` and `document` keep hand-written prompts.
- Signature: target class source, target method, retrieved context and `feedback` (empty in round 1), in; a JUnit 5 test class, out. Optimization uses round 1 only.
- Training examples: one per public method of the dev classes, capped at 24 by a seeded sample if there are more.
- Wall time is the real constraint, not money: every metric call is a sandbox check plus a PIT run, about 1 minute each. Metric results are cached by a hash of the generated test source, so a repeated candidate is never re-run. The optimization runs in the background, overnight if needed, and phase 0 times one PIT run to size it. If the estimate is over 12 hours, the example cap or the number of `MIPROv2` trials is lowered before starting, and the README states the settings used.
- Metric: share of that method's mutants (from PIT's per-method results) killed by the tests that survive the guardrails. 0 if no test survives.
- Optimizer: `MIPROv2` in light mode, on Haiku, under the $10 cap.
- A custom DSPy language model adapter routes every call through the project's model client, so recording, budgets and tracing apply.
- The optimized program is committed as JSON. The optimization log (candidates tried, scores, cost) is committed. CI does not re-run optimization.

### Holdout protocol

1. Prompts and the DSPy program are frozen: a git tag `holdout-freeze` and a file with their hashes. The holdout runner refuses to run if the hashes differ.
2. The holdout runs once per configuration: Sonnet baseline, Sonnet DSPy, Haiku baseline, Haiku DSPy.
3. The README reports those four runs, and states that DSPy optimized on Haiku, so the Sonnet DSPy column measures transfer.

## Observability

- OpenTelemetry SDK with an OTLP exporter to Jaeger.
- One span per graph node, one per model call, one per sandbox check.
- Model call spans carry the `gen_ai.*` semantic convention attributes: system, request model, input tokens, output tokens, cache read and cache write tokens, plus a `legacylens.cost_usd` attribute.
- Sandbox spans carry the rule outcome counts and the timings of compile, test runs and PIT.
- Token and cost totals are also written to each run's JSON report, so results do not depend on Jaeger.
- Replays emit spans too, with the recorded token counts.
- A unit test with an in-memory span exporter checks that a replayed run produces the expected spans and attributes.

## Model client, recording and replay

Same design as LedgerAgent:

- Modes set by `LENS_LLM_MODE`: `replay` (default, no key, no network), `record` (calls the model, writes each response, skips requests already recorded), `live` (calls the model, records nothing).
- A recording is keyed by a hash of model, messages, tools and parameters. A missing recording fails loudly; there is no fallback to a live call.
- Prompt caching on for both models.
- Embeddings are local and deterministic, so they are not recorded.
- Sandbox results are never recorded. A replay compiles, runs and mutation-tests the tests for real, so it checks the Java pipeline as well as the model plumbing.

## CI

GitHub Actions, OFBiz build cached by pinned commit:

- `ci.yml` on push and pull request: pytest, `lens-guard` Maven tests, the guardrail suite at 100%, and a replay of the Sonnet baseline and Sonnet DSPy holdout runs checked against `evals/thresholds.json`.
- `live-evals.yml`, started by hand only, with `mode` `live` or `record` and a spending cap. `record` uploads recordings as an artifact for a person to review and commit. It never commits.

Thresholds are set from the recorded holdout numbers, rounded down to the nearest 5 points.

## Ownership

The author writes these parts from helping prompts: each task has a brief, the interface, a failing test written first, concepts to read up on, and hints that build up step by step without giving the answer. Claude reviews like a senior engineer reviewing a pull request and the author makes the fixes.

- Java: `lens-guard` (G4, G5, G6 and `prune`) and its tests.
- Python: G3, reading the JUnit XML reports from the 3 runs and sorting each method into passed, failing or flaky; the keep/discard decision; the combined-suite rerun logic.
- Python: the scorer, reading JaCoCo XML and PIT `mutations.xml`, per-class and pooled metrics, threshold checks, the misses list.
- Most of the guardrail suite's bad-test fixtures.

Claude builds the rest with the author reviewing: containers, `runner` and its sandbox settings (each setting explained in one line, since they are part of the guardrail), G1 hashing, retrieval and indexing, the graph and prompts, the model client, DSPy wiring, tracing, CI and the README draft.

## Repository layout

```
LegacyLens/
  docker-compose.yml
  ofbiz.lock                 pinned OFBiz commit
  docker/                    Dockerfiles: ofbiz-build, sandbox, app
  src/legacy_lens/           agent, retrieval, indexer, runner, model client, tracing
  src/lens_evals/            scorer, guardrail suite runner, eval runner, DSPy optimization
  lens-guard/                Java tool (Maven)
  evals/                     targets.yaml, thresholds.json, guardrail fixtures, dspy program
  recordings/
  out/                       generated tests, docs, reports (git-ignored except published results)
  tests/
  docs/superpowers/specs/
```

## Limitations to state in the README

- Tests characterize behaviour under mocks, not against a real database. A mock that does not match how OFBiz really behaves gives a test that passes but pins the wrong thing.
- Java only. Much of the general ledger logic is minilang and Groovy and is not covered.
- The holdout is small (4 classes, or 3) and each configuration runs once. The dev noise band is the only variance estimate.
- DSPy optimized on Haiku; the Sonnet DSPy column measures transfer, not optimization on Sonnet.
- Doc quality is checked only by its test citations, not scored otherwise.
- One pinned OFBiz commit.

## Out of scope

Weights & Biases; comparison with classical test generators such as Randoop or EvoSuite; any OFBiz component other than accounting; minilang and Groovy targets; integration tests against a running OFBiz; publishing the repo before the author approves.

## Cost estimate

| Item | Estimate |
| --- | --- |
| DSPy optimization on Haiku | up to $10 (hard cap) |
| Dev noise check and retrieval ablation on Haiku | about $2 to $3 |
| Holdout, four configurations | about $10 to $20, mostly Sonnet |
| Total | about $20 to $30 |

Replays and CI cost nothing.
