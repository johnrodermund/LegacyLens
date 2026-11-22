"""G3: what a method's repeated runs add up to."""

import xml.etree.ElementTree as ET

from legacy_lens.guard.types import RunVerdict

_NOT_PASSED = ("failure", "error", "skipped")


def classify_runs(junit_reports: list[str | None], expected: list[str]) -> dict[str, RunVerdict]:
    """Sorts each expected method by its runs, one report per run.

    A method passes a run only if that run's report says so. Absent from the report, or no
    usable report at all, counts as a failed run.
    """
    passed_per_run = [_passed_methods(r) for r in junit_reports]
    return {name: _verdict([name in passed for passed in passed_per_run]) for name in expected}


def _verdict(results: list[bool]) -> RunVerdict:
    # any() first: with no runs at all, all() is true and nothing was shown to pass.
    if not any(results):
        return RunVerdict.FAILING
    return RunVerdict.PASSED if all(results) else RunVerdict.FLAKY


def _passed_methods(report: str | None) -> set[str]:
    """Methods that ran and passed. A method with several testcases must pass all of them."""
    if report is None:
        return set()
    try:
        suite = ET.fromstring(report)
    except ET.ParseError:  # cut off when the timeout killed the JVM mid-write
        return set()
    seen, not_passed = set(), set()
    for case in suite.iter("testcase"):
        # "foo()", "foo(String)[1]" and "foo()[2]" are all the method foo.
        name = case.get("name", "").split("(", 1)[0]
        seen.add(name)
        if any(case.find(tag) is not None for tag in _NOT_PASSED):
            not_passed.add(name)
    return seen - not_passed
