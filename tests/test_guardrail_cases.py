"""Checks the committed guardrail cases themselves: no Docker, so a typo fails in a second."""

import re

import pytest

from legacy_lens.guard.types import Discard
from legacy_lens.sandbox.models import TEST_CLASS_PATTERN
from lens_evals.guardrails import CASES_DIR, load_case, load_cases

CASE_DIRS = sorted(p for p in CASES_DIR.iterdir() if p.is_dir())


def test_there_are_cases():
    assert CASE_DIRS


@pytest.mark.parametrize("path", CASE_DIRS, ids=lambda p: p.name)
def test_case_is_well_formed(path):
    assert {p.name for p in path.iterdir()} == {"Test.java", "case.yaml"}
    assert re.fullmatch(r"[a-z0-9]+(-[a-z0-9]+)*", path.name), "case names are lower-case words joined by dashes"
    case = load_case(path)
    assert re.fullmatch(TEST_CLASS_PATTERN, case.target)
    assert re.fullmatch(TEST_CLASS_PATTERN, case.test_class)
    assert set(case.expect.values()) <= {"kept"} | {str(d) for d in Discard}


@pytest.mark.parametrize("path", CASE_DIRS, ids=lambda p: p.name)
def test_source_declares_the_test_class(path):
    # Otherwise the sandbox calls it no_compile, and a bad case could pass for the wrong reason.
    case = load_case(path)
    package, simple = case.test_class.rsplit(".", 1)
    assert f"package {package};" in case.source
    assert re.search(rf"\bclass {simple}\b", case.source)


@pytest.mark.parametrize("path", CASE_DIRS, ids=lambda p: p.name)
def test_expected_methods_are_in_the_source(path):
    case = load_case(path)
    for name in set(case.expect) - {"*"}:
        assert re.search(rf"\b{name}\s*\(", case.source), f"{name} is not a method of Test.java"


def test_case_names_are_unique():
    names = [c.name for c in load_cases()]
    assert len(names) == len(set(names))
