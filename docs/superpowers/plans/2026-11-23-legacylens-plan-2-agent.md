# LegacyLens Plan 2: the agent

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.
>
> **Tasks marked [AUTHOR] are written by the human author** (spec, Ownership), unless the author hands one to the agent in chat. An agent working this plan writes the task's tests, stops, and hands over the brief.

**Goal:** `legacy-lens run --target <FQCN>` runs the whole agent on one OFBiz accounting class: it retrieves context, has Claude write characterization tests, keeps only what passes the plan 1 guardrails, improves once from coverage and mutation feedback, writes a cited doc, and reports metrics and cost. With no API key it replays recorded model responses and still runs the sandbox for real.

**Architecture:** A LangGraph state machine in the `agent` service calls three things: the model client (ported from LedgerAgent, with replay, record and live modes, budgets and caching), retrieval over a pgvector table built by the `indexer`, and the plan 1 runner through `guard_round` and `measure`. Every node, model call and sandbox call is an OpenTelemetry span sent to Jaeger.

**Tech Stack:** Python 3.12, LangGraph, the `anthropic` SDK, Postgres 16 with pgvector, psycopg 3, tree-sitter with the Java grammar, sentence-transformers on CPU with `jinaai/jina-embeddings-v2-base-code`, OpenTelemetry SDK and OTLP exporter, Jaeger all-in-one, and plan 1's stack.

**Spec:** `docs/superpowers/specs/2026-11-02-legacylens-design.md`. **Builds on:** plan 1 (`docs/superpowers/plans/2026-11-02-legacylens-plan-1-sandbox-guardrails-scorer.md`) and its ledger.

## Global Constraints

- Everything in plan 1's Global Constraints still holds: the pinned OFBiz commit, Python 3.12, exact pins in `pyproject.toml` and `constraints.txt`, the sandbox flags, the seven discard reasons, and the socket only in `runner`.
- Models: `claude-sonnet-5-5` (default) and `claude-haiku-5-5`, chosen by `LENS_MODEL`. Model ids exactly as written, no date suffix.
- Prices in USD per million tokens, for budgets and reports: Sonnet 5.5 input 2.00, output 10.00, cache write 2.50, cache read 0.10. Haiku 5.5 input 0.10, output 0.50, cache write 0.125, cache read 0.01, for prompts up to 100K tokens; 0.50 and 2.50 above that.
- Thinking: Sonnet 5.5 `{"type": "between_tools"}`; Haiku 5.5 `{"type": "disabled"}`. Forced `tool_choice` is a 400 on Sonnet 5.5: steer from the prompt. No assistant prefill.
- `LENS_LLM_MODE` is `replay` (default), `record` or `live`. Replay needs no key and never touches the network. A missing recording fails loudly; there is no fallback to a live call.
- The API key is read from the environment only (`ANTHROPIC_API_KEY`), never written to a recording, log, span or report.
- Embeddings: `jinaai/jina-embeddings-v2-base-code`, revision pinned in `constraints.txt`'s comment and in code, 768 dimensions, CPU.
- Retrieval budget 12,000 tokens; the target class is sent whole, outside it. At most 2 repairs per round. 2 rounds.
- No commits by the agent to `main`; plan 2 work happens on its own branch.

## Review Focus

1. **The model's reply has no Java code, two code blocks, or prose around the code.** Expect: the first fenced ```java block is the source; none means the round's write produced nothing, recorded as `no_compile` for `"*"`, not a crash. Pinned by `test_extract_java_*` (Task 6).
2. **The model refuses** (`stop_reason == "refusal"`) or stops at `max_tokens`. Expect: treated like a reply with no code, and the reason is in the report. Pinned by `test_refusal_is_an_empty_write` (Task 6).
3. **A budget runs out halfway.** Expect: the call that would cross a cap is not sent, the run stops at the next node boundary, kept tests stay kept, and the report says `incomplete: budget`. Pinned by `test_budget_stops_at_node_boundary` (Task 7).
4. **Replay with a missing recording.** Expect: `RecordingMissing` names the namespace and key and exits 1, with no network call. Pinned by `test_replay_never_calls_the_provider` (Task 1) and `test_run_fails_loudly_without_recording` (Task 9).
5. **`document` cites a test that was discarded or never existed.** Expect: rejected by code, one retry with the bad names listed, then the doc is left out and the report says why. Pinned by `test_citation_check_*` (Task 6).

## Decisions this plan makes (for the author to confirm)

- **One test class per round, all public methods at once.** The spec's `write` signature also takes a target method, which plan 3's DSPy uses for one-method training examples. Here `write` gets the full list of public methods. Same module, two uses.
- **Round 2 adds to round 1 through `lens-guard merge`.** The model returns a class with only new methods (plus imports and helpers they need). `merge` adds them to the round-1 kept class, renaming a clashing method with a `_r2` suffix, and `guard_round` checks the merged class. Plan 1 showed that text surgery on Java is where bugs hide, so this goes through JavaParser. It is lens-guard, so it is [AUTHOR].
- **Repairs need the compiler output.** `GuardOutcome` gains `compiler_output: str = ""`, set when a check does not compile, so `repair` can see the errors.
- **Refusals:** Sonnet 5.5 requests send `fallbacks: "default"` with the server-side fallback beta, as Anthropic recommends; cost is priced at the model that answered (`response.model`). Haiku 5.5 has no server-side fallback.

---

## File Structure

```
src/legacy_lens/
  llm/client.py          model client: modes, retries, caching, refusal fallback (port of LedgerAgent)
  llm/recording.py       request keys and recording files (port)
  llm/budget.py          prices, cost, per-model token and dollar caps
  retrieval/chunk.py     tree-sitter and XML chunking
  retrieval/embed.py     the local embedding model
  retrieval/index.py     `indexer` entry: build the chunks table once per OFBiz commit
  retrieval/lookup.py    two-lane retrieval and the token budget
  retrieval/recall.py    caller recall@k, no model
  agent/scope.py         public methods, entity and service names, OFBiz types used
  agent/prompts.py       prompt text and reply parsing
  agent/nodes.py         write, repair, improve, document, report
  agent/graph.py         the LangGraph graph and its state
  tracing.py             OpenTelemetry setup and span helpers
  cli.py                 + `legacy-lens run`
lens-guard/.../Merger.java   [AUTHOR] `merge`
db/init.sql              pgvector extension and the chunks table
recordings/<model>/<namespace>/<key>.json
```

---

### Task 1: Model client, recordings and budgets

**Files:**
- Create: `src/legacy_lens/llm/{__init__,client,recording,budget}.py`, `tests/test_llm.py`, `tests/test_budget.py`
- Modify: `pyproject.toml`, `constraints.txt` (add `anthropic` at the latest 1.x release, exact pin)

**Interfaces:**
- Produces: `ModelRequest(model, system, messages, tools, max_tokens)`, `ModelResponse(text, tool_calls, input_tokens, output_tokens, cache_write_tokens, cache_read_tokens, stop_reason, model, content)`; `ModelClient(provider, mode, recordings: Path, namespace: str, budget: Budget)` with `complete(req) -> ModelResponse`; `client_from_env(namespace: str, budget: Budget) -> ModelClient`; `RecordingMissing`; `Budget(caps: dict[str, Cap])`, `Cap(tokens: int, dollars: float)`, `Budget.check(req)` raising `BudgetExceeded`, `Budget.add(model, resp)`, `Budget.spent() -> dict[str, dict]`; `cost(model: str, resp: ModelResponse) -> float`.

**Port, don't rewrite:** start from `LedgerAgent/src/ledger_agent/llm/client.py` and `recording.py`. Keep: request hashing over model, system, messages, tools, `max_tokens`; deterministic files written through a `.partial` rename; record mode resuming from existing files; retries owned by the client (SDK `max_retries=0`), backoff `5 * 2**n` s up to 600 s, honouring `retry-after`; one cache breakpoint on the system block plus top-level `cache_control`. Change: env names `LENS_*`; recordings under `recordings/<model>/<namespace>/`; the thinking table from Global Constraints; `fallbacks: "default"` on Sonnet 5.5; the budget check before every send, also in replay, so replays report the same cost.

- [ ] **Step 1: Write the failing tests.** `test_llm.py`: `test_request_key_ignores_dict_order`, `test_replay_never_calls_the_provider` (a provider that raises if called; replay of an existing file works; a missing one raises `RecordingMissing` naming namespace and key), `test_record_resumes` (existing file reused, provider called only for new requests), `test_recording_has_no_key_or_headers` (save with `ANTHROPIC_API_KEY=sk-test` set; the file does not contain `sk-test`), `test_retries_transient_then_succeeds` (fake sleep records waits `[5, 10]`), `test_retry_after_wins`, `test_refusal_is_returned_not_raised`. `test_budget.py`: `test_cost_uses_cache_prices` (Sonnet: 1M input, 1M output, 1M cache write, 1M cache read → 2 + 10 + 2.5 + 0.1 = 14.60), `test_haiku_long_prompt_price` (a 150K-token prompt prices input at 0.50), `test_check_refuses_the_call_that_would_cross_the_cap` (spent 0.99 of 1.00, a request whose `max_tokens` could cost 0.02 raises `BudgetExceeded`), `test_check_counts_tokens_too`, `test_priced_at_the_answering_model` (response `model` Haiku prices at Haiku).
- [ ] **Step 2: Run, expect FAIL** on import: `docker compose run --rm --no-deps tests pytest tests/test_llm.py tests/test_budget.py -q`.
- [ ] **Step 3: Implement** the four modules. The worst case for the check is `spent + max_tokens * output_price`, plus the prompt priced as uncached input when its size is known from the previous call in the same namespace, else the output term alone.
- [ ] **Step 4: Run, expect PASS.** Then a live smoke test, only with the author's go-ahead because it costs money: one tiny Haiku request in `live` mode, checking `cache_read_tokens` on a repeat.
- [ ] **Step 5: Commit** `feat: add the model client with record, replay and budgets`.

---

### Task 2 [AUTHOR, Java and Python]: compiler output for repair, and `lens-guard merge`

**Files:**
- Modify (agent): `src/legacy_lens/guard/types.py` (`GuardOutcome.compiler_output: str = ""`), `src/legacy_lens/guard/round.py` (fill it on `no_compile`), `tests/test_round.py`
- Create (author): `lens-guard/src/main/java/dev/legacylens/guard/Merger.java`, `Main` `merge` subcommand; agent writes `MergerTest.java`, `run.sh` `MODE=merge`, `MergeRequest`/`/merge`, `Runner.merge`

**Interfaces:**
- `java -jar lens-guard.jar merge <base.java> --add <extra.java>` prints the merged source. Adds the extra file's test methods, then any of its helper methods, fields and imports the base lacks. A test method whose name is taken is renamed `<name>_r2` (then `_r3`, …). The base's text is kept as written (lexical-preserving printer). Exit 2 if either file does not parse.
- `MergeRequest(source: str, test_class: str, add: str) -> PruneResult` on the runner, through `call_sandbox`.

- [ ] **Step 1 (agent):** tests: `test_no_compile_carries_compiler_output` (FakeRunner gains a `compiler_output` field on NO_COMPILE); `MergerTest`: `addsNewTestMethods`, `renamesClashingTestMethod`, `addsMissingImportsAndHelpersOnce`, `keepsBaseTextAsWritten`, `mergedSourceParsesAndInspectsAllMethods`, `unparseableExtraExitsTwo`. Confirm they fail; commit.
- [ ] **Step 2 (author):** `Merger` until `mvn test` passes. **Step 3 (agent):** mentor review; wire `merge` into `run.sh`, the runner and the client; docker test `test_merge_through_the_runner`. Commits as in plan 1.

---

### Task 3: Postgres, chunking and the indexer's input

**Files:**
- Create: `db/init.sql`, `src/legacy_lens/retrieval/{__init__,chunk}.py`, `tests/test_chunk.py`, `tests/data/chunk/*`
- Modify: `docker-compose.yml` (`db`: `pgvector/pgvector:0.8.x-pg16`, exact tag, volume `legacylens-db`, health check), `pyproject.toml` (`tree-sitter`, `tree-sitter-java`, `psycopg[binary]`)

**Interfaces:**
- Produces: `Chunk(kind: str, name: str, path: str, start_line: int, end_line: int, text: str)`; `chunk_java(path: str, text: str) -> list[Chunk]`, `chunk_xml(path: str, text: str) -> list[Chunk]`, `chunk_groovy(path: str, text: str) -> list[Chunk]`, `corpus_files(ofbiz_src: Path) -> list[Path]` (the spec's corpus list).
- Table `chunks(id bigserial, kind text, name text, path text, start_line int, end_line int, commit text, text text, embedding vector(768))`, HNSW index on `embedding` with `vector_cosine_ops`, plus `index_state(commit text primary key, chunks int, built_at timestamptz)`.

Kinds: `java_method`, `class_header` (package, imports, class declaration and fields), `groovy_method`, `entity`, `service`, `minilang_method`. Java method names are `Class.method`. Groovy has no pinned tree-sitter grammar on PyPI at writing time: check; if there is none, chunk Groovy by top-level `def`/method declarations with a regex and record the ruling.

- [ ] **Step 1: Write the failing tests** on small files copied from OFBiz into `tests/data/chunk/`: `test_java_methods_and_header`, `test_java_overloads_are_separate_chunks`, `test_lines_are_one_based_and_inclusive`, `test_entity_and_view_entity`, `test_service_definitions`, `test_minilang_simple_methods`, `test_groovy_methods`, `test_corpus_has_the_spec_folders` (against a fake tree).
- [ ] **Step 2: Run, expect FAIL. Step 3: Implement. Step 4: Run, expect PASS.**
- [ ] **Step 5: Commit** `feat: chunk the OFBiz corpus and add the pgvector table`.

---

### Task 4: Embeddings and the index build

**Files:**
- Create: `src/legacy_lens/retrieval/{embed,index}.py`, `tests/test_index.py`, `docker/indexer/Dockerfile` (CPU torch wheel, model downloaded at build time into the image)
- Modify: `docker-compose.yml` (`indexer`: one-shot, idles on success like `ofbiz-build`, depends on `db` and `ofbiz-build`)

**Interfaces:**
- Produces: `Embedder` protocol `embed(texts: list[str]) -> list[list[float]]`; `JinaEmbedder(revision: str)`; `build_index(conn, ofbiz: Path, commit: str, embedder: Embedder) -> int` (chunk count), a no-op returning the stored count when `index_state` already holds `commit`.

- [ ] **Step 1: Write the failing tests** with a fake embedder (hash of text into 768 floats) and a real `db` service (`pytest.mark.docker`): `test_build_writes_every_chunk`, `test_second_build_for_same_commit_is_a_noop`, `test_new_commit_rebuilds`, `test_embeddings_are_768_and_normalised`, and one real-model test `test_jina_is_deterministic` (same text twice, identical vectors; marked `slow`).
- [ ] **Step 2: Run, expect FAIL. Step 3: Implement**, batching 32 texts, truncating at the model's 8,192-token limit (record how many chunks were truncated). **Step 4: Run, expect PASS**, then a real build: `docker compose up indexer`; record chunk count, build time and peak memory in `docs/spike.md`.
- [ ] **Step 5: Commit** `feat: embed and index the OFBiz corpus`.

---

### Task 5: `scope`, two-lane retrieval and caller recall

**Files:**
- Create: `src/legacy_lens/agent/scope.py`, `src/legacy_lens/retrieval/{lookup,recall}.py`, `tests/test_scope.py`, `tests/test_lookup.py`, `tests/test_recall.py`

**Interfaces:**
- Produces: `Scope(target: str, public_methods: list[MethodSig], entities: list[str], services: list[str], api_types: list[str])`, `MethodSig(name, signature, body, start_line)`; `scope(target: str, source: str) -> Scope`; `retrieve(conn, scope: Scope, embedder, budget_tokens: int = 12_000, k: int = 8) -> Context`, `Context(chunks: list[RetrievedChunk], tokens: int, dropped: int)`; `caller_recall(conn, embedder, scope, k: int) -> float`.

Rules (spec, Lookup): lane 1 is SQL equality on `entity` and `service` names; lane 2 is vector search per public method (query: signature plus body) and per OFBiz API type; results merged, deduplicated by chunk id, exact-lookup first then by distance, chunks from the target's own file left out, cut to the budget. Token counts use a fixed 4-characters-per-token estimate, the same everywhere, so budgets are reproducible offline.

- [ ] **Step 1: Write the failing tests.** `test_scope_utilaccounting` (real source copied into `tests/data/`: `public_methods` equals the file's `public static` methods, counted by hand when writing the test; entities include `ProductGlAccount` and `GlAccountTypeDefault`, the names passed to `EntityQuery...from`), `test_exact_lane_first`, `test_target_file_excluded`, `test_dedup_by_id`, `test_budget_cut_and_dropped_count`, `test_empty_lanes_give_empty_context`, `test_recall_against_grep_truth` (fake corpus where callers are known).
- [ ] **Step 2: Run, expect FAIL. Step 3: Implement. Step 4: Run, expect PASS**, then measure caller recall@8 on the dev targets and write the number to `docs/spike.md`.
- [ ] **Step 5: Commit** `feat: add scope and two-lane retrieval`.

---

### Task 6: Prompts and the model nodes

**Files:**
- Create: `src/legacy_lens/agent/{prompts,nodes}.py`, `tests/test_prompts.py`, `tests/test_nodes.py`

**Interfaces:**
- Produces: `extract_java(text: str) -> str | None`; `WriteInputs(target_source: str, methods: list[str], context: Context, feedback: str, kept_source: str | None)`; `write(client, inputs) -> WriteResult(source: str | None, suspected_bugs: list[str], stop_reason: str)`; `repair(client, source: str, compiler_output: str, inputs) -> WriteResult`; `document(client, target_source: str, kept_source: str, kept: list[str]) -> DocResult(markdown: str | None, attempts: int, rejected: list[str])`; `cited_tests(markdown: str) -> set[str]`.

Prompt rules (spec, Agent graph): characterization pins current behaviour, including behaviour that looks wrong; suspected bugs go in a `## Suspected bugs` list after the code, never fixed; JUnit 5 and Mockito only; the test class name and package are given. The system prompt is frozen text (it is the cache prefix). `document` must cite a kept test by name in backticks for every behaviour statement; code rejects any cited name not in `kept`, retries once with the bad names listed, then gives up.

- [ ] **Step 1: Write the failing tests** with a scripted fake client: `test_extract_java_first_fence`, `test_extract_java_none_without_fence`, `test_extract_java_ignores_other_languages`, `test_refusal_is_an_empty_write`, `test_max_tokens_is_an_empty_write`, `test_suspected_bugs_parsed`, `test_round2_prompt_carries_feedback_and_kept_source`, `test_system_prompt_is_stable` (byte-identical across targets), `test_citation_check_rejects_unknown_test`, `test_citation_check_retries_once_then_gives_up`, `test_citation_check_accepts_all_kept`.
- [ ] **Step 2: Run, expect FAIL. Step 3: Implement. Step 4: Run, expect PASS.**
- [ ] **Step 5: Commit** `feat: add prompts and the model nodes`.

---

### Task 7: The graph

**Files:**
- Create: `src/legacy_lens/agent/graph.py`, `tests/test_graph.py`
- Modify: `pyproject.toml` (`langgraph`, latest release, exact pin)

**Interfaces:**
- Consumes: Tasks 1, 2, 5, 6; plan 1's `guard_round`, `call_sandbox`, `score_class`, `misses`.
- Produces: `RunState` (target, scope, context, rounds: list[RoundResult], doc, incomplete: str | None, budget); `build_graph(deps: Deps) -> CompiledGraph`; `Deps(client, runner, conn, embedder)`; `run_target(target: str, deps: Deps) -> RunReport`, where `RunReport` is a JSON-ready dict with `rounds` (each: outcome, score, misses, repairs), `doc`, `suspected_bugs`, `tokens` and `cost` per model, `timings`, `incomplete`.

Flow (spec, Agent graph): `scope → retrieve → write → check`; on no compile with repairs left, `repair → check` (at most 2 per round); then `measure` (skipped when nothing is kept); round 1 → `improve → write` with feedback (uncovered lines and surviving mutants from `misses`); round 2's kept source is `merge(round-1 kept, round-2 new)` checked again; then `document` (skipped if both rounds kept nothing) → `report`. If round 1 keeps nothing, round 2 starts from scratch with round 1's discard reasons as feedback. `BudgetExceeded` raised inside a node ends the run at that boundary with `incomplete="budget"`; `SandboxTimeout` and runner errors end it with `incomplete="sandbox"`; `SourceModified` propagates.

- [ ] **Step 1: Write the failing tests** with FakeRunner, a scripted model client and a fake retriever: `test_happy_path_two_rounds`, `test_repairs_at_most_twice`, `test_round2_from_scratch_when_round1_keeps_nothing`, `test_round2_merges_with_round1_kept`, `test_document_skipped_when_nothing_kept`, `test_budget_stops_at_node_boundary`, `test_sandbox_timeout_marks_incomplete`, `test_source_modified_propagates`, `test_report_has_cost_per_model`.
- [ ] **Step 2: Run, expect FAIL. Step 3: Implement. Step 4: Run, expect PASS.**
- [ ] **Step 5: Commit** `feat: add the agent graph`.

---

### Task 8: Tracing

**Files:**
- Create: `src/legacy_lens/tracing.py`, `tests/test_tracing.py`
- Modify: `docker-compose.yml` (`jaeger`: `jaegertracing/all-in-one`, exact tag, OTLP on 4317, UI on 16686 bound to localhost), `pyproject.toml` (`opentelemetry-sdk`, `opentelemetry-exporter-otlp`)

**Interfaces:**
- Produces: `setup_tracing(service: str, exporter=None)`; context managers `node_span(name)`, `model_span(req)` and `sandbox_span(op)`. Model spans carry `gen_ai.system="anthropic"`, `gen_ai.request.model`, `gen_ai.usage.input_tokens`, `gen_ai.usage.output_tokens`, cache read and write token attributes, and `legacylens.cost_usd`. Sandbox spans carry outcome counts per discard reason and the sandbox timings. Nothing in a span holds prompt text, source code or the key.

- [ ] **Step 1: Write the failing test** `test_replayed_run_spans` (in-memory exporter, one replayed `run_target` on fakes: one span per node, one per model call with the token attributes equal to the recording's, one per sandbox call) and `test_spans_hold_no_prompt_or_key`.
- [ ] **Step 2: Run, expect FAIL. Step 3: Implement**, wrapping the client, the runner (beside `_Timed`) and each node. **Step 4: Run, expect PASS.**
- [ ] **Step 5: Commit** `feat: trace nodes, model calls and sandbox calls`.

---

### Task 9: `legacy-lens run`, end to end

**Files:**
- Modify: `src/legacy_lens/cli.py` (`run --target <FQCN> --out <dir>`), `docker-compose.yml` (`agent` service: no socket, depends on `db`, `indexer`, `runner`, `jaeger`; `LENS_LLM_MODE` default `replay`), `README.md`, `tests/test_docker_flags.py` (`agent` has no socket and no `ANTHROPIC_API_KEY` default)
- Create: `tests/test_run.py`, `recordings/claude-sonnet-5-5/UtilAccounting/*.json` (recorded once, see Step 4)

**Interfaces:**
- `legacy-lens run` writes `<out>/<Target>Test.java`, `<out>/<Target>.md` and `<out>/report.json` (the `RunReport`), prints a summary in the `check-file` style, and exits 0 when the pipeline ran (even if incomplete), 1 on a runner or recording error, 3 on `SourceModified`.

- [ ] **Step 1: Write the failing tests:** `test_run_fails_loudly_without_recording` (replay, empty recordings dir: exit 1, message names the namespace), `test_agent_has_no_socket`.
- [ ] **Step 2: Run, expect FAIL. Step 3: Implement.**
- [ ] **Step 4: Record once, only with the author's go-ahead and key:** `LENS_LLM_MODE=record` on `UtilAccounting` with Sonnet 5.5 and a $3 cap. Commit the recordings after the author has read a sample of them.
- [ ] **Step 5: Replay end to end:** `docker compose run --rm agent legacy-lens run --target org.apache.ofbiz.accounting.util.UtilAccounting --out /out/run`. Expected: exit 0 with no key set, kept tests, a mutation score above the spike's 5.9%, a doc whose citations all exist, and the same token counts and cost as the recorded run. Jaeger shows the trace.
- [ ] **Step 6: Full test pass** (pytest, `mvn test`, guardrail suite) and **commit** `feat: run the agent on a target end to end`.

---

## After this plan

Plan 3 (unchanged from plan 1's outline): the eval runner over `targets.yaml`, the noise check, the retrieval ablation, DSPy on `write` under the $10 cap, the holdout freeze and the four holdout runs, `thresholds.json`, CI, and the README. Two plan-1 findings belong there: the baseline measurement for classes with nothing kept, and the end-of-run full content hash.
