"""The scorer: JaCoCo and PIT reports in, coverage, mutation and kept-test metrics out."""

import xml.etree.ElementTree as ET
from collections import Counter
from dataclasses import dataclass

from legacy_lens.guard.types import GuardOutcome

DETECTED = {"KILLED", "TIMED_OUT", "MEMORY_ERROR"}
NOT_COUNTED = {"NON_VIABLE", "RUN_ERROR"}  # PIT could not try them, so they say nothing about the tests
KNOWN = DETECTED | NOT_COUNTED | {"SURVIVED", "NO_COVERAGE"}


@dataclass(frozen=True)
class Coverage:
    line_covered: int
    line_missed: int
    branch_covered: int
    branch_missed: int
    uncovered_lines: list[int]  # never reached
    partial_branch_lines: list[int]  # reached, with a branch not taken
    missed_branch_lines: list[int]  # every line with a branch not taken, reached or not


@dataclass(frozen=True)
class Mutant:
    clazz: str
    method: str
    line: int
    mutator: str
    status: str


@dataclass(frozen=True)
class ClassScore:
    """One class. The counts behind the ratios are kept, because pooling needs them."""

    target: str
    line_coverage: float | None
    branch_coverage: float | None
    mutation_score: float | None
    test_strength: float | None
    detected: int
    mutants: int  # without the ones PIT could not try
    kept: int
    generated: int
    discards: dict[str, int]
    covered_mutants: int
    coverage: Coverage | None  # None: nothing kept, and the size of the class was not measured


@dataclass(frozen=True)
class Misses:
    target: str
    survived: list[Mutant]
    no_coverage: list[Mutant]
    uncovered_branch_lines: list[int]
    nothing_kept: bool


def parse_jacoco(xml: str, target: str) -> Coverage:
    """Coverage of the target and its nested classes. ValueError if the target is not in the report."""
    name = target.replace(".", "/")
    package_name, _, _ = name.rpartition("/")
    package = next((p for p in ET.fromstring(xml).iter("package") if p.get("name") == package_name), None)
    classes = [] if package is None else [
        c for c in package.findall("class") if c.get("name") == name or c.get("name", "").startswith(name + "$")]
    outer = next((c for c in classes if c.get("name") == name), None)
    if outer is None:
        raise ValueError(f"{target} is not in the JaCoCo report")

    covered, missed = Counter(), Counter()
    for c in classes:
        for counter in c.findall("counter"):  # its own: each method inside it has counters too
            covered[counter.get("type")] += int(counter.get("covered"))
            missed[counter.get("type")] += int(counter.get("missed"))

    lines = [{k: int(v) for k, v in line.attrib.items()}
             for source in package.findall("sourcefile") if source.get("name") == outer.get("sourcefilename")
             for line in source.findall("line")]
    return Coverage(
        line_covered=covered["LINE"], line_missed=missed["LINE"],
        branch_covered=covered["BRANCH"], branch_missed=missed["BRANCH"],
        uncovered_lines=[x["nr"] for x in lines if not x["ci"]],
        partial_branch_lines=[x["nr"] for x in lines if x["ci"] and x["mb"]],
        missed_branch_lines=[x["nr"] for x in lines if x["mb"]],
    )


def parse_pit(xml: str) -> list[Mutant]:
    """Every mutant in the report. ValueError on a status that is not a final, known one."""
    mutants = []
    for m in ET.fromstring(xml).iter("mutation"):
        status = m.get("status")
        if status not in KNOWN:
            raise ValueError(f"PIT status {status!r} is not a result the scorer knows")
        mutants.append(Mutant(
            clazz=m.findtext("mutatedClass"), method=m.findtext("mutatedMethod"), line=int(m.findtext("lineNumber")),
            mutator=m.findtext("mutator").rpartition(".")[2], status=status))
    return mutants


def score_class(target: str, cov: Coverage | None, mutants: list[Mutant], outcome: GuardOutcome,
                generated: int) -> ClassScore:
    """Scores one class. `cov` may only be None when nothing was kept: then nothing was reached, and it scores 0."""
    if cov is None and outcome.kept:
        raise ValueError(f"{target}: tests were kept but coverage was not measured")
    counted = [m for m in mutants if m.status not in NOT_COUNTED]
    detected = sum(m.status in DETECTED for m in counted)
    covered = sum(m.status != "NO_COVERAGE" for m in counted)
    mutation_score = _ratio(detected, len(counted))
    if not outcome.kept and not mutants:  # not measured, but the class has mutants and none were killed
        mutation_score = 0.0
    return ClassScore(
        target=target,
        line_coverage=_ratio(cov.line_covered, cov.line_covered + cov.line_missed) if cov else 0.0,
        branch_coverage=_ratio(cov.branch_covered, cov.branch_covered + cov.branch_missed) if cov else 0.0,
        mutation_score=mutation_score,
        test_strength=_ratio(detected, covered),
        detected=detected,
        mutants=len(counted),
        kept=len(outcome.kept),
        generated=generated,
        discards=dict(Counter(str(d) for d in outcome.discarded.values())),
        covered_mutants=covered,
        coverage=cov,
    )


def pool(scores: list[ClassScore]) -> dict[str, float | None]:
    """Ratios of sums over the classes, so a large class weighs more than a small one."""
    def lines(s):
        return (s.coverage.line_covered, s.coverage.line_covered + s.coverage.line_missed) if s.coverage else (0, 0)

    def branches(s):
        return (s.coverage.branch_covered, s.coverage.branch_covered + s.coverage.branch_missed) if s.coverage else (0, 0)

    return {
        "line_coverage": _pooled([(s.line_coverage, *lines(s)) for s in scores]),
        "branch_coverage": _pooled([(s.branch_coverage, *branches(s)) for s in scores]),
        "mutation_score": _pooled([(s.mutation_score, s.detected, s.mutants) for s in scores]),
        "test_strength": _pooled([(s.test_strength, s.detected, s.covered_mutants) for s in scores]),
        "kept_rate": _ratio(sum(s.kept for s in scores), sum(s.generated for s in scores)),
    }


def misses(target: str, cov: Coverage | None, mutants: list[Mutant], nothing_kept: bool) -> Misses:
    by_line = sorted(mutants, key=lambda m: (m.line, m.method, m.mutator))
    return Misses(
        target=target,
        survived=[m for m in by_line if m.status == "SURVIVED"],
        no_coverage=[m for m in by_line if m.status == "NO_COVERAGE"],
        uncovered_branch_lines=cov.missed_branch_lines if cov else [],
        nothing_kept=nothing_kept,
    )


def check_thresholds(pooled: dict[str, float | None], thresholds: dict[str, float]) -> list[str]:
    """One message per metric below its threshold. A metric without a value is below any."""
    messages = []
    for metric, minimum in thresholds.items():
        value = pooled.get(metric)
        if value is None:
            messages.append(f"{metric}: no value, needs {minimum:.3f}")
        elif value < minimum:
            messages.append(f"{metric}: {value:.3f} is below {minimum:.3f}")
    return messages


def _ratio(num: int, den: int) -> float | None:
    return num / den if den else None


def _pooled(parts: list[tuple[float | None, int, int]]) -> float | None:
    """Pools (ratio, numerator, denominator) parts. A class without a ratio adds nothing.

    A class with a ratio but no denominator scored 0 of an unknown size. Leaving it out would
    flatter the result, so there is no result.
    """
    known = [(num, den) for ratio, num, den in parts if ratio is not None]
    if any(den == 0 for _, den in known):
        return None
    return _ratio(sum(num for num, _ in known), sum(den for _, den in known))
