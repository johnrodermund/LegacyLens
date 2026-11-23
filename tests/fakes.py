"""A Runner that replays scripted results, so pipeline tests need no Docker and no luck."""

import json

from legacy_lens.sandbox.models import PruneResult, SandboxResult

NO_COMPILE = "no compile"
TIMED_OUT = "timed out"


def method(name: str, *, asserts=True, calls_target=True, banned=()) -> dict:
    """One method as lens-guard reports it. Clean unless told otherwise."""
    return {"name": name, "asserts": asserts, "callsTarget": calls_target, "bannedApis": list(banned)}


def inspect_json(*methods: dict) -> str:
    return json.dumps({"testClass": "p.FooTest", "methods": list(methods)})


class FakeRunner:
    """The "source" is just the method names, e.g. "a b c", so pruning is visible in it.

    `tests` scripts one entry per `test` call: NO_COMPILE, TIMED_OUT, or what each method did
    in each run, e.g. {"a": "PPP", "b": "PFP"}; "-" is a run that left no report. A call that
    isn't scripted, or whose source does not hold exactly the scripted methods, fails the test.
    The first `slow_inspects` inspect calls time out. `measure` scripts the measure calls:
    TIMED_OUT, or the fields of the result. Every sandbox result carries `compiler_output`.
    """

    def __init__(self, inspect: str | None, tests=(), tamper: str | None = None, tamper_from: int = 1,
                 slow_inspects: int = 0, measure=(), compiler_output: str = ""):
        self._inspect = inspect
        self._compiler_output = compiler_output
        self._slow_inspects = slow_inspects
        self._tests = list(tests)
        self._measure = list(measure)
        self._tamper, self._tamper_from = tamper, tamper_from
        self.calls: list[tuple] = []  # (operation, source, drop list or seeds)

    def inspect(self, req) -> SandboxResult:
        after = self._record("inspect", req.source, None)
        if self._slow_inspects:
            self._slow_inspects -= 1
            return self._result(after, compiled=False, timed_out=True)
        return self._result(after, compiled=False, inspect_json=self._inspect)

    def prune(self, req) -> PruneResult:
        after = self._record("prune", req.source, req.drop)
        names = req.source.split()
        assert set(req.drop) <= set(names), f"pruning methods that are not there: {req.drop}"
        left = [n for n in names if n not in req.drop]
        assert left, "pruned every method away"
        return PruneResult(source=" ".join(left), manifest_before="m0", manifest_after=after)

    def test(self, req) -> SandboxResult:
        after = self._record("test", req.source, req.seeds)
        assert self._tests, "test was called more often than scripted"
        script = self._tests.pop(0)
        if script == NO_COMPILE:
            return self._result(after, compiled=False, junit_reports=[None] * len(req.seeds))
        if script == TIMED_OUT:  # some runs finished before the limit, as on a slow machine
            report = _report(dict.fromkeys(req.source.split(), "P"))
            return self._result(after, compiled=True, timed_out=True, junit_reports=[report, report, None])
        assert req.source.split() == list(script), "the tested source holds other methods than scripted"
        reports = [_report({n: runs[i] for n, runs in script.items()}) for i in range(len(req.seeds))]
        return self._result(after, compiled=True, junit_reports=reports)

    def measure(self, req) -> SandboxResult:
        after = self._record("measure", req.source, req.seeds)
        assert self._measure, "measure was called more often than scripted"
        script = self._measure.pop(0)
        if script == TIMED_OUT:
            return self._result(after, compiled=True, timed_out=True)
        return self._result(after, **script)

    def ops(self) -> list[str]:
        return [c[0] for c in self.calls]

    def sources(self, op: str) -> list[str]:
        return [c[1] for c in self.calls if c[0] == op]

    def _record(self, op: str, source: str, detail) -> str:
        """Notes the call and returns its manifest_after."""
        self.calls.append((op, source, detail))
        return "m1" if op == self._tamper and self.ops().count(op) >= self._tamper_from else "m0"

    def _result(self, after: str, **kw) -> SandboxResult:
        fields = {"compiler_output": self._compiler_output, "inspect_json": None, "junit_reports": [], "jacoco_xml": None,
                  "pit_mutations_xml": None, "timed_out": False, "manifest_before": "m0",
                  "manifest_after": after, "timings": {}}
        return SandboxResult(**{**fields, **kw})


def _report(outcomes: dict[str, str]) -> str | None:
    if "-" in outcomes.values():
        return None
    cases = "".join(f'<testcase name="{n}()">{"" if o == "P" else "<failure/>"}</testcase>'
                    for n, o in outcomes.items())
    return f"<testsuite>{cases}</testsuite>"
