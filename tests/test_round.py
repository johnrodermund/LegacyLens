"""guard_round: the pipeline that turns sandbox results into a kept test file."""

import pytest

from fakes import NO_COMPILE, TIMED_OUT, FakeRunner, inspect_json, method
from legacy_lens.guard.round import COMBINED_SEEDS, FIRST_SEEDS, guard_round
from legacy_lens.guard.types import Discard, GuardOutcome, SandboxTimeout, SourceModified


def clean(*names: str) -> str:
    return inspect_json(*(method(n) for n in names))


def run(runner: FakeRunner, source: str) -> GuardOutcome:
    return guard_round(source, "p.FooTest", "p.Foo", runner)


def test_clean_class_is_kept_whole():
    r = FakeRunner(clean("a", "b"), [{"a": "PPP", "b": "PPP"}] * 2)
    assert run(r, "a b") == GuardOutcome("a b", ["a", "b"], {})
    assert r.ops() == ["inspect", "test", "test"]  # nothing to prune


def test_combined_run_uses_new_seeds():
    r = FakeRunner(clean("a"), [{"a": "PPP"}] * 2)
    run(r, "a")
    assert [detail for op, _, detail in r.calls if op == "test"] == [FIRST_SEEDS, COMBINED_SEEDS]
    assert not set(FIRST_SEEDS) & set(COMBINED_SEEDS)


def test_unparseable_source_is_no_compile():
    r = FakeRunner(None)
    assert run(r, "x") == GuardOutcome(None, [], {"*": Discard.NO_COMPILE})
    assert r.ops() == ["inspect"]


def test_class_without_test_methods_keeps_nothing():
    r = FakeRunner(clean())
    assert run(r, "helper") == GuardOutcome(None, [], {})
    assert r.ops() == ["inspect"]


def test_all_static_discards_skip_check():
    r = FakeRunner(inspect_json(method("a", asserts=False), method("b", calls_target=False)))
    assert run(r, "a b") == GuardOutcome(
        None, [], {"a": Discard.ASSERTS_NOTHING, "b": Discard.MISSES_TARGET})
    assert r.ops() == ["inspect"]


def test_static_discards_are_pruned_before_anything_runs():
    r = FakeRunner(inspect_json(method("a"), method("bad", banned=["System.exit"])), [{"a": "PPP"}] * 2)
    assert run(r, "a bad") == GuardOutcome("a", ["a"], {"bad": Discard.BANNED_API})
    assert r.sources("test") == ["a", "a"]


def test_no_compile_discards_remaining():
    r = FakeRunner(inspect_json(method("a"), method("b"), method("c", asserts=False)), [NO_COMPILE])
    assert run(r, "a b c") == GuardOutcome(
        None, [], {"a": Discard.NO_COMPILE, "b": Discard.NO_COMPILE, "c": Discard.ASSERTS_NOTHING})


def test_no_compile_carries_compiler_output():
    # repair (plan 2) needs the errors, from either place a check can fail to compile.
    errors = "FooTest.java:3: error: cannot find symbol"
    parse = FakeRunner(None, compiler_output=errors)
    assert run(parse, "x").compiler_output == errors
    javac = FakeRunner(clean("a"), [NO_COMPILE], compiler_output=errors)
    assert run(javac, "a") == GuardOutcome(None, [], {"a": Discard.NO_COMPILE}, compiler_output=errors)


def test_compiler_output_is_empty_when_it_compiles():
    r = FakeRunner(clean("a"), [{"a": "PPP"}] * 2, compiler_output="a warning")
    assert run(r, "a").compiler_output == ""


def test_failing_and_flaky_are_pruned():
    r = FakeRunner(clean("a", "bad", "mixed"), [{"a": "PPP", "bad": "FFF", "mixed": "PFP"}, {"a": "PPP"}])
    assert run(r, "a bad mixed") == GuardOutcome(
        "a", ["a"], {"bad": Discard.FAILING, "mixed": Discard.FLAKY})
    assert r.sources("test") == ["a bad mixed", "a"]


def test_every_method_failing_skips_combined_run():
    r = FakeRunner(clean("a", "b"), [{"a": "FFF", "b": "PFF"}])
    assert run(r, "a b") == GuardOutcome(None, [], {"a": Discard.FAILING, "b": Discard.FLAKY})
    assert r.ops() == ["inspect", "test"]


def test_combined_run_drops_order_dependent_method():
    # b leaned on state that c left behind, and c is pruned.
    r = FakeRunner(clean("a", "b", "c"), [
        {"a": "PPP", "b": "PPP", "c": "FFF"},
        {"a": "PPP", "b": "FFF"},
        {"a": "PPP"},
    ])
    assert run(r, "a b c") == GuardOutcome("a", ["a"], {"b": Discard.FAILING, "c": Discard.FAILING})


def test_kept_source_is_the_last_one_that_passed_whole():
    r = FakeRunner(clean("a", "b", "c"), [
        {"a": "PPP", "b": "PPP", "c": "PPP"},
        {"a": "PPP", "b": "PPP", "c": "PPF"},
        {"a": "PPP", "b": "PFP"},
        {"a": "PPP"},
    ])
    outcome = run(r, "a b c")
    assert outcome == GuardOutcome("a", ["a"], {"c": Discard.FLAKY, "b": Discard.FLAKY})
    assert outcome.kept_source == r.sources("test")[-1]


def test_combined_run_can_empty_the_class():
    r = FakeRunner(clean("a", "b"), [{"a": "PPP", "b": "PPP"}, {"a": "FFF", "b": "PFP"}])
    assert run(r, "a b") == GuardOutcome(None, [], {"a": Discard.FAILING, "b": Discard.FLAKY})
    assert r.ops() == ["inspect", "test", "test"]


def test_gives_up_after_two_combined_retries():
    r = FakeRunner(clean("a", "b", "c", "d", "e"), [
        {n: "PPP" for n in "abcde"},
        {"a": "PPP", "b": "PPP", "c": "PPP", "d": "PPP", "e": "FFF"},
        {"a": "PPP", "b": "PPP", "c": "PPP", "d": "FFF"},  # retry 1
        {"a": "PPP", "b": "PPP", "c": "FFF"},  # retry 2: still unstable
    ])
    assert run(r, "a b c d e") == GuardOutcome(None, [], {
        "e": Discard.FAILING, "d": Discard.FAILING, "c": Discard.FAILING,  # the verdict they got
        "a": Discard.FLAKY, "b": Discard.FLAKY})
    assert r.ops().count("test") == 4
    assert r.ops()[-1] == "test"  # no prune for a source that is thrown away


def test_combined_run_that_no_longer_compiles_is_no_compile():
    # Pruning by name can take away something the rest of the class needed.
    r = FakeRunner(clean("a", "b"), [{"a": "PPP", "b": "FFF"}, NO_COMPILE])
    assert run(r, "a b") == GuardOutcome(None, [], {"a": Discard.NO_COMPILE, "b": Discard.FAILING})


def test_manifest_mismatch_raises():
    r = FakeRunner(inspect_json(method("a"), method("b", asserts=False)), [{"a": "PPP"}] * 2, tamper="prune")
    with pytest.raises(SourceModified, match="prune"):
        run(r, "a b")


@pytest.mark.parametrize("op, nth", [("inspect", 1), ("test", 1), ("test", 2), ("test", 3),
                                     ("prune", 1), ("prune", 2), ("prune", 3)])
def test_manifest_is_checked_on_every_call(op, nth):
    # Untampered, this script makes one inspect, three test and three prune calls.
    r = FakeRunner(inspect_json(*(method(n) for n in "abc"), method("s", asserts=False)), [
        {"a": "PPP", "b": "PPP", "c": "FFF"}, {"a": "PPP", "b": "FFF"}, {"a": "PPP"},
    ], tamper=op, tamper_from=nth)
    with pytest.raises(SourceModified):
        run(r, "a b c s")
    assert r.ops()[-1] == op and r.ops().count(op) == nth  # stopped right there


def test_modified_source_beats_no_compile():
    for r in (FakeRunner(None, tamper="inspect"), FakeRunner(clean("a"), [NO_COMPILE], tamper="test")):
        with pytest.raises(SourceModified):
            run(r, "a")


def test_kept_plus_discarded_covers_every_method():
    methods = [method("a"), method("b"), method("c"), method("d", banned=["URL"])]
    r = FakeRunner(inspect_json(*methods), [
        {"a": "PPP", "b": "PFP", "c": "PPP"}, {"a": "PPP", "c": "FFF"}, {"a": "PPP"},
    ])
    outcome = run(r, "a b c d")
    assert sorted(outcome.kept + list(outcome.discarded)) == ["a", "b", "c", "d"]
    assert not set(outcome.kept) & set(outcome.discarded)


# --- a slow machine is not a bad test ---

def test_timed_out_check_is_tried_again():
    r = FakeRunner(clean("a", "b"), [TIMED_OUT, {"a": "PPP", "b": "PPP"}, TIMED_OUT, {"a": "PPP", "b": "PPP"}])
    assert run(r, "a b") == GuardOutcome("a b", ["a", "b"], {})


def test_timed_out_twice_gives_no_verdict():
    for script in ([TIMED_OUT, TIMED_OUT], [{"a": "PPP"}, TIMED_OUT, TIMED_OUT]):
        r = FakeRunner(clean("a"), script)
        with pytest.raises(SandboxTimeout, match="test"):
            run(r, "a")
        assert r.ops()[-2:] == ["test", "test"]


def test_timed_out_inspect_is_not_no_compile():
    r = FakeRunner(clean("a"), [{"a": "PPP"}] * 2, slow_inspects=1)
    assert run(r, "a").kept == ["a"]
    with pytest.raises(SandboxTimeout, match="inspect"):
        run(FakeRunner(clean("a"), slow_inspects=2), "a")


def test_hanging_run_is_still_a_failed_run():
    # The sandbox stops a hanging run by itself: no report for it, but the check did not time out.
    r = FakeRunner(clean("a", "b"), [{"a": "---", "b": "---"}])
    assert run(r, "a b") == GuardOutcome(None, [], {"a": Discard.FAILING, "b": Discard.FAILING})
    r = FakeRunner(clean("a", "b"), [{"a": "P-P", "b": "P-P"}])
    assert run(r, "a b") == GuardOutcome(None, [], {"a": Discard.FLAKY, "b": Discard.FLAKY})


def test_modified_source_beats_a_timeout():
    r = FakeRunner(clean("a"), [TIMED_OUT, TIMED_OUT], tamper="test")
    with pytest.raises(SourceModified):
        run(r, "a")
    assert r.ops().count("test") == 1
