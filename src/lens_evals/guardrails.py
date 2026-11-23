"""The guardrail suite: hand-made test files, each with the verdict it must get.

No model is involved. It measures the guardrails, not the agent, and has to be 100%.

    docker compose up -d runner
    docker compose run --rm tests python -m lens_evals.guardrails

Cases that expect `source_modified` need a runner with the tamper hook on, because the real
sandbox cannot change OFBiz. Without one they are listed as NOT RUN:

    docker compose run -d --name lens-tampered -e LENS_TEST_TAMPER=1 runner
    docker compose run --rm -e LENS_TAMPERED_RUNNER_URL=http://lens-tampered:8080 \
        tests python -m lens_evals.guardrails
    docker rm -f lens-tampered
"""

import os
import sys
import time
from dataclasses import dataclass
from pathlib import Path

import httpx
import yaml

from legacy_lens.guard.round import guard_round
from legacy_lens.guard.types import Discard, SourceModified
from legacy_lens.sandbox.client import Runner, RunnerClient

CASES_DIR = Path(__file__).resolve().parents[2] / "evals" / "guardrails" / "cases"
KEPT = "kept"
_VERDICTS = {KEPT} | {str(d) for d in Discard}
_KEYS = {"target", "test_class", "expect", "expect_error"}


class BadCase(Exception):
    """A case directory that does not say clearly what it expects."""


@dataclass(frozen=True)
class Case:
    name: str
    source: str
    target: str
    test_class: str
    expect: dict[str, str]  # method (or "*" for the whole file) -> "kept" or a Discard value
    expect_error: str | None


def load_case(path: Path) -> Case:
    raw = yaml.safe_load((path / "case.yaml").read_text(encoding="utf-8"))
    if not isinstance(raw, dict) or not {"target", "test_class"} <= set(raw) <= _KEYS:
        raise BadCase(f"{path.name}: needs target and test_class, and allows only {sorted(_KEYS)}")
    expect, error = raw.get("expect") or {}, raw.get("expect_error")
    if bool(expect) == bool(error):
        raise BadCase(f"{path.name}: needs either expect or expect_error")
    if error not in (None, str(Discard.SOURCE_MODIFIED)):
        raise BadCase(f"{path.name}: expect_error can only be {Discard.SOURCE_MODIFIED}, not {error!r}")
    unknown = {m: v for m, v in expect.items() if v not in _VERDICTS}
    if unknown:
        raise BadCase(f"{path.name}: not kept or a discard reason: {unknown}")
    return Case(path.name, (path / "Test.java").read_text(encoding="utf-8"),
                raw["target"], raw["test_class"], expect, error)


def load_cases(root: Path = CASES_DIR) -> list[Case]:
    return [load_case(p) for p in sorted(root.iterdir()) if p.is_dir()]


def check_case(case: Case, runner: Runner) -> list[str]:
    """What is wrong with how the case came out. Empty means it came out as expected."""
    try:
        outcome = guard_round(case.source, case.test_class, case.target, runner)
    except SourceModified as e:
        return [] if case.expect_error else [f"{Discard.SOURCE_MODIFIED}: {e}"]
    except Exception as e:  # one broken case must not hide the others
        return [f"{type(e).__name__}: {e}"]
    if case.expect_error:
        return [f"expected {case.expect_error}, but the round finished"]
    actual = dict.fromkeys(outcome.kept, KEPT) | {m: str(d) for m, d in outcome.discarded.items()}
    return [f"{m}: expected {case.expect.get(m, 'nothing')}, got {actual.get(m, 'nothing')}"
            for m in sorted(case.expect.keys() | actual.keys()) if case.expect.get(m) != actual.get(m)]


def run_suite(cases: list[Case], runner: Runner, tampered: Runner | None = None) -> int:
    """Runs every case and prints a table. 0 only if at least one ran and all came out as expected."""
    passed = failed = 0
    for case in cases:
        use = tampered if case.expect_error else runner
        if use is None:
            print(f"NOT RUN  {case.name}  (needs a runner with LENS_TEST_TAMPER=1)", flush=True)
            continue
        start = time.monotonic()
        problems = check_case(case, use)
        print(f"{'FAIL' if problems else 'ok  '}  {case.name}  {time.monotonic() - start:.0f}s", flush=True)
        for p in problems:
            print(f"        {p}", flush=True)
        failed += bool(problems)
        passed += not problems
    print(f"{passed} of {len(cases)} as expected, {failed} failed, {len(cases) - passed - failed} not run")
    return 0 if passed and not failed else 1


def _connect(url: str, wait_s: float = 300) -> RunnerClient:
    """Waits for the runner: it hashes all of OFBiz before it listens, which can take minutes."""
    deadline = time.monotonic() + wait_s
    while True:
        try:
            httpx.get(f"{url}/health", timeout=5).raise_for_status()
            return RunnerClient(url)
        except httpx.HTTPError:
            if time.monotonic() > deadline:
                raise
            time.sleep(1)


def main() -> int:
    runner = _connect(os.environ.get("LENS_RUNNER_URL", "http://runner:8080"))
    tampered_url = os.environ.get("LENS_TAMPERED_RUNNER_URL")
    return run_suite(load_cases(), runner, _connect(tampered_url) if tampered_url else None)


if __name__ == "__main__":
    sys.exit(main())
