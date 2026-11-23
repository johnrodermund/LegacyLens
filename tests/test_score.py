"""The scorer: JaCoCo and PIT reports in, the numbers the README publishes out.

tests/data holds the sandbox's real reports for the spike test (PIT's without the fields we don't read).
"""

from pathlib import Path

import pytest

from legacy_lens.guard.types import Discard, GuardOutcome
from lens_evals.score import (ClassScore, Coverage, Mutant, check_thresholds, misses, parse_jacoco, parse_pit, pool,
                              score_class)

DATA = Path(__file__).resolve().parent / "data"
JACOCO = (DATA / "jacoco-sample.xml").read_text(encoding="utf-8")
PIT = (DATA / "mutations-sample.xml").read_text(encoding="utf-8")
PKG = "org.apache.ofbiz.accounting.util"
TARGET = f"{PKG}.UtilAccounting"
KEPT = GuardOutcome("class T {}", ["a"], {})
NOTHING = GuardOutcome(None, [], {"a": Discard.FLAKY})


def cov(lines=(0, 0), branches=(0, 0), **kw) -> Coverage:
    """Coverage from (covered, missed) pairs."""
    detail = {"uncovered_lines": [], "partial_branch_lines": [], "missed_branch_lines": [], **kw}
    return Coverage(line_covered=lines[0], line_missed=lines[1],
                    branch_covered=branches[0], branch_missed=branches[1], **detail)


def mutants(**counts: int) -> list[Mutant]:
    return [Mutant(TARGET, "m", i, "Math", status) for status, n in counts.items() for i in range(n)]


def score(coverage=None, muts=(), outcome=KEPT, generated=1) -> ClassScore:
    return score_class(TARGET, coverage or cov((1, 1), (1, 1)), list(muts), outcome, generated)


def jacoco_with(class_xml: str) -> str:
    assert JACOCO.count("\n<sourcefile") == 1
    return JACOCO.replace("\n<sourcefile", f"\n{class_xml}\n<sourcefile")


def class_xml(name: str, line: tuple[int, int], branch: tuple[int, int] | None = None) -> str:
    """A JaCoCo class element. Its method repeats the counters, as JaCoCo's own does."""
    counters = '<counter type="INSTRUCTION" missed="999" covered="999"/>'
    if branch:
        counters += f'<counter type="BRANCH" missed="{branch[1]}" covered="{branch[0]}"/>'
    counters += f'<counter type="LINE" missed="{line[1]}" covered="{line[0]}"/>'
    return (f'<class name="{name.replace(".", "/")}" sourcefilename="UtilAccounting.java">'
            f'<method name="m" desc="()V" line="1">{counters}</method>{counters}</class>')


# --- parse_jacoco ---

def test_parse_jacoco_sums_target_only():
    c = parse_jacoco(jacoco_with(class_xml(f"{PKG}.UtilAccountingHelper", (50, 50), (50, 50))), TARGET)
    assert (c.line_covered, c.line_missed) == (11, 101)
    assert (c.branch_covered, c.branch_missed) == (6, 68)


def test_nested_classes_count_toward_target():
    xml = jacoco_with(class_xml(f"{TARGET}$1", (2, 3)) + class_xml(f"{TARGET}$Inner", (4, 1), (1, 1)))
    c = parse_jacoco(xml, TARGET)
    assert (c.line_covered, c.line_missed) == (11 + 2 + 4, 101 + 3 + 1)
    assert (c.branch_covered, c.branch_missed) == (6 + 1, 68 + 1)
    nested = [Mutant(f"{TARGET}$1", "run", 5, "Math", "KILLED"), Mutant(TARGET, "m", 1, "Math", "SURVIVED")]
    assert score(muts=nested).mutation_score == 0.5


def test_uncovered_and_partial_lines():
    c = parse_jacoco(JACOCO, TARGET)
    assert len(c.uncovered_lines) == 101
    assert c.uncovered_lines[:3] == [57, 60, 61]
    # Reached, but a branch was not taken. On 181 no branch was: only part of the line ran.
    assert c.partial_branch_lines == [169, 180, 181, 189, 194]
    # Every line with a branch to cover, reached or not: what `misses` reports.
    assert len(c.missed_branch_lines) == 25
    assert set(c.partial_branch_lines) < set(c.missed_branch_lines)
    assert 69 in c.missed_branch_lines and 69 in c.uncovered_lines


def test_target_missing_from_the_report_is_an_error():
    # Reading it as "no lines" would quietly drop the class from the pooled coverage.
    with pytest.raises(ValueError, match="Nope"):
        parse_jacoco(JACOCO, f"{PKG}.Nope")


def test_same_source_name_in_another_package_is_not_the_target():
    other = ('<package name="other"><class name="other/UtilAccounting" sourcefilename="UtilAccounting.java"/>'
             '<sourcefile name="UtilAccounting.java"><line nr="9999" mi="1" ci="0" mb="1" cb="0"/></sourcefile></package>')
    c = parse_jacoco(JACOCO.replace('<package name="org', other + '<package name="org', 1), TARGET)
    assert 9999 not in c.uncovered_lines


# --- parse_pit ---

def test_parse_pit_reads_every_mutation():
    ms = parse_pit(PIT)
    assert len(ms) == 85
    assert {s: sum(m.status == s for m in ms) for s in ("KILLED", "SURVIVED", "NO_COVERAGE")} == {
        "KILLED": 5, "SURVIVED": 6, "NO_COVERAGE": 74}
    assert ms[0] == Mutant(TARGET, "getDefaultAccountId", 100, "EmptyObjectReturnValsMutator", "NO_COVERAGE")


@pytest.mark.parametrize("status", ["NOT_STARTED", "STARTED", "BRAND_NEW"])
def test_unfinished_or_unknown_status_is_an_error(status):
    # It must not slip into the numbers as a survivor.
    with pytest.raises(ValueError, match=status):
        parse_pit(PIT.replace("NO_COVERAGE", status, 1))


def test_truncated_report_is_an_error():
    with pytest.raises(Exception):
        parse_pit(PIT[: len(PIT) // 2])


# --- score_class ---

def test_score_of_the_real_reports():
    s = score_class(TARGET, parse_jacoco(JACOCO, TARGET), parse_pit(PIT),
                    GuardOutcome("src", ["a", "b"], {"c": Discard.FLAKY, "d": Discard.FLAKY, "e": Discard.FAILING}), 5)
    assert s.target == TARGET
    assert s.line_coverage == pytest.approx(11 / 112)
    assert s.branch_coverage == pytest.approx(6 / 74)
    assert (s.detected, s.mutants) == (5, 85)
    assert s.mutation_score == pytest.approx(5 / 85)
    assert s.test_strength == pytest.approx(5 / 11)
    assert (s.kept, s.generated) == (2, 5)
    assert s.discards == {"flaky": 2, "failing": 1}


def test_detected_statuses():
    s = score(muts=mutants(KILLED=1, TIMED_OUT=1, MEMORY_ERROR=1, SURVIVED=1))
    assert (s.detected, s.mutants, s.mutation_score) == (3, 4, 0.75)


def test_non_viable_and_run_error_excluded():
    s = score(muts=mutants(KILLED=1, SURVIVED=1, NON_VIABLE=5, RUN_ERROR=7))
    assert (s.detected, s.mutants, s.mutation_score) == (1, 2, 0.5)
    assert s.test_strength == 0.5


def test_test_strength():
    s = score(muts=mutants(KILLED=3, SURVIVED=1, NO_COVERAGE=4))
    assert s.mutation_score == 3 / 8
    assert s.test_strength == 3 / 4


def test_zero_branches_gives_none():
    s = score(cov((5, 5), (0, 0)))
    assert (s.line_coverage, s.branch_coverage) == (0.5, None)


def test_zero_mutants_gives_none():
    s = score(muts=mutants(NON_VIABLE=3))
    assert (s.mutation_score, s.test_strength) == (None, None)
    assert score(muts=[]).mutation_score is None  # PIT found nothing to change
    assert score(muts=mutants(NON_VIABLE=3), outcome=NOTHING).mutation_score is None


def test_nothing_covered_has_no_test_strength():
    s = score(muts=mutants(NO_COVERAGE=3))
    assert (s.mutation_score, s.test_strength) == (0, None)


def test_nothing_kept_scores_zero():
    s = score_class(TARGET, None, mutants(NO_COVERAGE=4), NOTHING, 3)
    assert (s.line_coverage, s.branch_coverage, s.mutation_score) == (0, 0, 0)
    assert s.test_strength is None
    assert (s.kept, s.generated, s.discards) == (0, 3, {"flaky": 1})


def test_nothing_kept_and_nothing_measured_still_scores_zero():
    s = score_class(TARGET, None, [], NOTHING, 1)
    assert (s.line_coverage, s.branch_coverage, s.mutation_score) == (0, 0, 0)


def test_kept_tests_without_coverage_are_an_error():
    # The measurement failed or timed out. That is not 0%.
    with pytest.raises(ValueError, match="not measured"):
        score_class(TARGET, None, mutants(KILLED=1), KEPT, 1)


def test_baseline_coverage_of_a_class_with_nothing_kept():
    s = score_class(TARGET, cov((0, 10), (0, 0)), mutants(NO_COVERAGE=4), NOTHING, 1)
    assert (s.line_coverage, s.branch_coverage, s.mutation_score) == (0, None, 0)


# --- pool ---

def test_pool_is_ratio_of_sums():
    small = score(cov((10, 0), (10, 0)), mutants(KILLED=10), generated=10)
    large = score(cov((0, 90), (0, 90)), mutants(SURVIVED=90), generated=10)
    pooled = pool([small, large])
    assert pooled == {"line_coverage": 0.1, "branch_coverage": 0.1, "mutation_score": 0.1, "test_strength": 0.1,
                      "kept_rate": 0.1}


def test_pool_skips_none():
    no_branches = score(cov((1, 0), (0, 0)), mutants(NO_COVERAGE=2))
    other = score(cov((0, 1), (1, 3)), mutants(KILLED=1, SURVIVED=1, NO_COVERAGE=1))
    pooled = pool([no_branches, other])
    assert pooled["branch_coverage"] == 0.25
    assert pooled["line_coverage"] == 0.5
    assert pooled["mutation_score"] == 0.2
    assert pooled["test_strength"] == 0.5  # nothing was covered in the first


def test_pool_counts_classes_with_nothing_kept():
    good = score(cov((10, 0), (2, 0)), mutants(KILLED=10))
    nothing = score_class(TARGET, cov((0, 30), (0, 2)), mutants(NO_COVERAGE=30), NOTHING, 3)
    pooled = pool([good, nothing])
    assert (pooled["line_coverage"], pooled["branch_coverage"], pooled["mutation_score"]) == (0.25, 0.5, 0.25)
    assert pooled["test_strength"] == 1
    assert pooled["kept_rate"] == 0.25


def test_pool_refuses_to_leave_out_a_class_of_unknown_size():
    # 0% of how many lines? Dropping it would make the pooled coverage look better than it is.
    good = score(cov((10, 0), (2, 0)), mutants(KILLED=10))
    pooled = pool([good, score_class(TARGET, None, mutants(NO_COVERAGE=30), NOTHING, 3)])
    assert (pooled["line_coverage"], pooled["branch_coverage"]) == (None, None)
    assert pooled["mutation_score"] == 0.25  # its mutants are known
    assert pool([good, score_class(TARGET, None, [], NOTHING, 3)])["mutation_score"] is None


def test_pool_of_nothing_is_none():
    assert pool([]) == dict.fromkeys(
        ["line_coverage", "branch_coverage", "mutation_score", "test_strength", "kept_rate"])


# --- misses ---

def test_misses_lists_survivors_with_lines():
    m = misses(TARGET, parse_jacoco(JACOCO, TARGET), parse_pit(PIT), nothing_kept=False)
    assert m.target == TARGET
    assert [(x.method, x.line) for x in m.survived] == [
        ("isAccountClassClass", 169), ("isAccountClassClass", 180), ("isAccountClass", 189),
        ("isAccountClass", 194), ("isAccountClass", 198), ("isAssetAccount", 211)]
    assert len(m.no_coverage) == 74
    assert len(m.uncovered_branch_lines) == 25
    assert m.nothing_kept is False


def test_misses_of_a_class_with_nothing_kept():
    m = misses(TARGET, None, mutants(NO_COVERAGE=2), nothing_kept=True)
    assert (m.survived, len(m.no_coverage), m.uncovered_branch_lines, m.nothing_kept) == ([], 2, [], True)


# --- check_thresholds ---

def test_threshold_failure_messages():
    pooled = {"line_coverage": 0.7, "mutation_score": 0.391, "kept_rate": 0.5}
    assert check_thresholds(pooled, {"line_coverage": 0.65, "mutation_score": 0.4, "kept_rate": 0.5}) == [
        "mutation_score: 0.391 is below 0.400"]


def test_none_fails_threshold():
    assert check_thresholds({"mutation_score": None}, {"mutation_score": 0}) == [
        "mutation_score: no value, needs 0.000"]


def test_threshold_for_an_unknown_metric_fails():
    assert check_thresholds({}, {"mutaton_score": 0.1}) == ["mutaton_score: no value, needs 0.100"]
