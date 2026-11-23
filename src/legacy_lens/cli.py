"""Command line: run one test file through the guardrails and the scorer.

    legacy-lens check-file Test.java --target <FQCN> --test-class <FQCN> --out <dir>

Exit codes: 0 the pipeline ran, even if nothing was kept; 1 the runner or a measurement failed;
2 bad arguments; 3 OFBiz was modified.
"""

import argparse
import json
import os
import re
import sys
import time
import xml.etree.ElementTree as ET
from dataclasses import asdict
from pathlib import Path

import httpx
from pydantic import ValidationError

from legacy_lens.guard.round import call_sandbox, guard_round
from legacy_lens.guard.types import GuardOutcome, SandboxTimeout, SourceModified
from legacy_lens.sandbox.client import Runner, connect
from legacy_lens.sandbox.models import TEST_CLASS_PATTERN, MeasureRequest
from lens_evals.score import Coverage, Mutant, misses, parse_jacoco, parse_pit, score_class

OK, FAILED, USAGE, MODIFIED = 0, 1, 2, 3
MAX_LISTED = 10  # survivors in the summary, so it stays on one screen


class MeasureFailed(Exception):
    """The kept tests could not be measured. There is no score, which is not a score of 0."""


def run_check_file(path: Path, target: str, test_class: str, runner: Runner) -> dict:
    """Guardrails, then scores, as one JSON-ready report."""
    start = time.monotonic()
    timed = _Timed(runner)
    outcome = guard_round(path.read_text(encoding="utf-8"), test_class, target, timed)
    cov, mutants = _measure(outcome, test_class, target, timed)
    generated = len(outcome.kept) + len(outcome.discarded)
    return {
        "outcome": asdict(outcome),
        "score": asdict(score_class(target, cov, mutants, outcome, generated)),
        "misses": asdict(misses(target, cov, mutants, nothing_kept=not outcome.kept)),
        "timings": {"calls": timed.calls, "total_seconds": round(time.monotonic() - start, 2)},
    }


def _measure(outcome: GuardOutcome, test_class: str, target: str,
             runner: Runner) -> tuple[Coverage | None, list[Mutant]]:
    if outcome.kept_source is None:
        return None, []
    result = call_sandbox(runner.measure, MeasureRequest(source=outcome.kept_source, test_class=test_class, target=target))
    for report in ("jacoco_xml", "pit_mutations_xml"):
        if getattr(result, report) is None:
            raise MeasureFailed(f"the sandbox returned no {report}")
    try:
        return parse_jacoco(result.jacoco_xml, target), parse_pit(result.pit_mutations_xml)
    except (ET.ParseError, ValueError) as e:
        raise MeasureFailed(f"cannot read the reports: {e}") from e


class _Timed:
    """A Runner that notes how long each call takes."""

    def __init__(self, runner: Runner):
        self._runner = runner
        self.calls: list[dict] = []

    def _time(self, name: str, req):
        start = time.monotonic()
        result = getattr(self._runner, name)(req)
        self.calls.append({"call": name, "seconds": round(time.monotonic() - start, 2),
                           "sandbox_ms": getattr(result, "timings", {})})
        return result

    def inspect(self, req):
        return self._time("inspect", req)

    def prune(self, req):
        return self._time("prune", req)

    def merge(self, req):
        return self._time("merge", req)

    def test(self, req):
        return self._time("test", req)

    def measure(self, req):
        return self._time("measure", req)


def summary(report: dict) -> str:
    """The report on one screen."""
    outcome, score, missed = report["outcome"], report["score"], report["misses"]
    lines = [f"{score['target']}: kept {score['kept']} of {score['generated']} test methods"]
    lines += [f"  kept       {name}" for name in outcome["kept"][:MAX_LISTED]]
    lines += [f"  discarded  {name}  {reason}" for name, reason in list(outcome["discarded"].items())[:MAX_LISTED]]
    if not outcome["kept"]:
        return "\n".join([*lines, "nothing kept, so nothing was measured"])
    lines += [f"  {label:<16} {_percent(score[key])}" for label, key in (
        ("line coverage", "line_coverage"), ("branch coverage", "branch_coverage"),
        ("mutation score", "mutation_score"), ("test strength", "test_strength"))]
    survived = missed["survived"]
    lines.append(f"missed: {len(survived)} surviving mutants, {len(missed['no_coverage'])} never reached, "
                 f"{len(missed['uncovered_branch_lines'])} lines with an untaken branch")
    lines += [f"  survived   line {m['line']}  {m['method']}  {m['mutator']}" for m in survived[:MAX_LISTED]]
    if len(survived) > MAX_LISTED:
        lines.append(f"  and {len(survived) - MAX_LISTED} more in report.json")
    return "\n".join(lines)


def _percent(ratio: float | None) -> str:
    return "none" if ratio is None else f"{ratio:.1%}"


def main(argv: list[str] | None = None, runner: Runner | None = None) -> int:
    parser = argparse.ArgumentParser(prog="legacy-lens")
    commands = parser.add_subparsers(dest="command", required=True)
    check = commands.add_parser("check-file", help="run one test file through the guardrails and the scorer")
    check.add_argument("path", type=Path, help="the Java test file")
    check.add_argument("--target", required=True, help="class under test, fully qualified")
    check.add_argument("--test-class", required=True, help="the test class, fully qualified")
    check.add_argument("--out", required=True, type=Path, help="folder for the kept source and report.json")
    args = parser.parse_args(argv)

    # Before anything else: the class name becomes part of a path.
    for option, value in (("--target", args.target), ("--test-class", args.test_class)):
        if not re.fullmatch(TEST_CLASS_PATTERN, value):
            return _fail(USAGE, f"{option}: not a fully qualified class name: {value}")
    kept_path = args.out / f"{args.test_class.rpartition('.')[2]}.java"
    report_path = args.out / "report.json"
    if not args.path.is_file():
        return _fail(USAGE, f"no such file: {args.path}")
    if args.path.resolve() in (kept_path.resolve(), report_path.resolve()):
        return _fail(USAGE, f"--out would overwrite {args.path}")

    args.out.mkdir(parents=True, exist_ok=True)
    for old in (kept_path, report_path):  # a failed run must not leave an earlier result behind
        old.unlink(missing_ok=True)
    try:
        runner = runner or connect(os.environ.get("LENS_RUNNER_URL", "http://runner:8080"))
        report = run_check_file(args.path, args.target, args.test_class, runner)
    except SourceModified as e:
        return _fail(MODIFIED, str(e))
    except ValidationError as e:
        return _fail(USAGE, "; ".join(f"{'.'.join(map(str, x['loc']))}: {x['msg']}" for x in e.errors()))
    except (httpx.HTTPError, SandboxTimeout, MeasureFailed) as e:
        return _fail(FAILED, f"{type(e).__name__}: {e}")

    if report["outcome"]["kept_source"] is not None:
        kept_path.write_text(report["outcome"]["kept_source"], encoding="utf-8", newline="")
    report_path.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(summary(report))
    return OK


def _fail(code: int, message: str) -> int:
    print(f"legacy-lens: {message}", file=sys.stderr)
    return code


if __name__ == "__main__":
    sys.exit(main())
