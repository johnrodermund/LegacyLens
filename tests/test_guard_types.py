import dataclasses

import pytest

from legacy_lens.guard.types import Discard, GuardOutcome, RunVerdict


def test_discard_reasons_are_the_agreed_strings():
    # Reports and the README use these strings, so renaming one is a breaking change.
    assert {str(d) for d in Discard} == {
        "source_modified", "no_compile", "failing", "flaky",
        "asserts_nothing", "misses_target", "banned_api",
    }


def test_run_verdicts():
    assert {v.name for v in RunVerdict} == {"PASSED", "FAILING", "FLAKY"}


def test_guard_outcome_is_frozen():
    outcome = GuardOutcome(kept_source=None, kept=[], discarded={"*": Discard.NO_COMPILE})
    with pytest.raises(dataclasses.FrozenInstanceError):
        outcome.kept_source = "class X {}"
