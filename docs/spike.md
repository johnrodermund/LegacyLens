# Phase 0 spike: can the sandbox test and mutate OFBiz code?

Date: 2026-11-03. Result: **all expectations met**, so the recommendation is GO.

## What ran

`spike/UtilAccountingSmokeTest.java` has two hand-written tests of `UtilAccounting` that mock `GenericValue` with Mockito. It ran through `docker/sandbox/run.sh` in `measure` mode, in a container with the planned sandbox settings: `--network none`, `--read-only`, tmpfs `/work` and `/out`, OFBiz volume read-only, `--memory 1536m`, `--cpus 2`, `--pids-limit 256`, `--cap-drop ALL`, `--security-opt no-new-privileges`, user `10001`.

| Check | Result |
| --- | --- |
| Compiles against the OFBiz classpath | yes |
| 3 runs, fresh JVM each, shuffled order | 2 of 2 passed in every run |
| JaCoCo report for `UtilAccounting` | 11 of 113 lines, 6 of 74 branches |
| PIT report | 85 mutants: 5 killed, 6 survived, 74 no coverage |

## Versions

From `docker/sandbox/versions.env`: JUnit Platform console 1.14.4 (Jupiter 5.14.4), Mockito 5.24.0 with Byte Buddy 1.17.7 and Objenesis 3.3, Hamcrest 3.0, JaCoCo 0.8.16, PIT 1.30.1, pitest-junit5-plugin 1.2.3, JavaParser 3.28.2, image `eclipse-temurin:17.0.20_8-jdk-noble`.

JUnit stays on 5.x on purpose. OFBiz itself ships JUnit 6.1.3, but pitest-junit5-plugin 1.2.3 is built against Platform 1.9.2. The OFBiz build removes these jars from `/ofbiz/lib` and lists them in `/ofbiz/excluded-jars.txt`: `junit-jupiter-api/engine`, `junit-platform-commons/engine/launcher` (all 6.1.3), `opentest4j-1.3.0`, `junit-4.13.2` and `hamcrest-core-1.3`.

## Timings

| Stage | Time |
| --- | --- |
| OFBiz image build, first time (clone + `gradle classes` + export) | 352 s (Gradle itself 3 min 16 s) |
| OFBiz volume | 39 MB classes, 173 MB jars (307), 617 MB source |
| `test` mode, whole container | 6.2 s (compile 1.1 s, each run about 1.5 s) |
| `measure` mode, whole container | 10.5 s (PIT 4.1 s) |

Peak memory of the OFBiz build was not sampled. Gradle runs with OFBiz's own `-Xmx2g` and finished on the 11 GB machine without trouble.

These are for a 2-test suite that covers 10% of the class. A full generated suite covers more mutants, and PIT time grows with covered mutants. A fair guess for one class is 15 to 60 s per `measure`, which is under the 1 minute the spec assumed for sizing DSPy.

## Problems hit and how they were solved

1. **`NoClassDefFoundError: org/mockito/Mockito`.** The JUnit console's `--class-path` does not expand `dir/*` wildcards the way `java -cp` does. `run.sh` now lists every jar explicitly.
2. **`Could not initialize inline Byte Buddy mock maker`.** Mockito's inline mock maker attaches an agent at runtime, which on Linux needs a writable `/tmp`. The container is read-only. `run.sh` now loads `byte-buddy-agent` with `-javaagent` in every test JVM and in PIT's minion JVMs (`--jvmArgs`), so nothing attaches later. This is also what Mockito recommends for newer JDKs.
3. **Method order looked fixed in the XML reports.** The legacy XML reporter sorts test cases by name. The console's own output shows the random order works (seed 1 ran `e c a b f d`, seed 2 `f a b d c e`). So guardrail code must never infer run order from the XML.

## Notes for later tasks

- PIT marks `mutations.xml` with `partial="true"` and prints a note about an Arcmutate Spring plugin. Neither affects the results.
- The JVM prints `Picked up JAVA_TOOL_OPTIONS` to stderr on every start. Harmless, but don't read stderr as an error signal.
- OFBiz's classpath carries ASM 9.10.1. PIT and JaCoCo use their own shaded copies, and no conflict showed up.
