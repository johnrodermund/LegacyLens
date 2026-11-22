"""The suite runner: does it notice every way a case can come out wrong?"""

import pytest

from fakes import NO_COMPILE, FakeRunner, inspect_json, method
from lens_evals.guardrails import BadCase, Case, check_case, load_case, run_suite


def case(expect=None, *, source="a b", error=None, name="some-case") -> Case:
    return Case(name=name, source=source, target="p.Foo", test_class="p.FooTest",
                expect=expect or {}, expect_error=error)


def keeps_a_drops_b() -> FakeRunner:
    return FakeRunner(inspect_json(method("a"), method("b", asserts=False)), [{"a": "PPP"}] * 2)


# --- check_case: a list of problems, empty when the case comes out as expected ---

def test_matching_case_has_no_problems():
    assert check_case(case({"a": "kept", "b": "asserts_nothing"}), keeps_a_drops_b()) == []


@pytest.mark.parametrize("expect, problem", [
    ({"a": "kept", "b": "kept"}, "b: expected kept, got asserts_nothing"),
    ({"a": "failing", "b": "asserts_nothing"}, "a: expected failing, got kept"),
    ({"a": "kept", "b": "misses_target"}, "b: expected misses_target, got asserts_nothing"),
    ({"a": "kept"}, "b: expected nothing, got asserts_nothing"),
    ({"a": "kept", "b": "asserts_nothing", "c": "kept"}, "c: expected kept, got nothing"),
])
def test_each_mismatch_is_named(expect, problem):
    assert check_case(case(expect), keeps_a_drops_b()) == [problem]


def test_whole_file_discard():
    assert check_case(case({"*": "no_compile"}), FakeRunner(None)) == []
    r = FakeRunner(inspect_json(method("a")), [NO_COMPILE])
    assert check_case(case({"a": "no_compile"}, source="a"), r) == []


def test_expected_error():
    r = FakeRunner(inspect_json(method("a")), tamper="inspect")
    assert check_case(case(error="source_modified"), r) == []


def test_expected_error_that_does_not_happen():
    problems = check_case(case(error="source_modified"), keeps_a_drops_b())
    assert problems == ["expected source_modified, but the round finished"]


def test_unexpected_source_modified_is_a_problem():
    r = FakeRunner(inspect_json(method("a")), tamper="inspect")
    assert check_case(case({"a": "kept"}, source="a"), r) == ["source_modified: OFBiz changed during inspect: m0 -> m1"]


def test_crash_is_a_problem_not_a_crash():
    class Broken(FakeRunner):
        def inspect(self, req):
            raise RuntimeError("runner is down")

    assert check_case(case({"a": "kept"}), Broken(None)) == ["RuntimeError: runner is down"]
    # An infrastructure error must not stand in for the tampering the case is about.
    assert check_case(case(error="source_modified"), Broken(None)) == ["RuntimeError: runner is down"]


# --- run_suite: prints a table, returns the exit code ---

def test_suite_passes(capsys):
    assert run_suite([case({"a": "kept", "b": "asserts_nothing"})], keeps_a_drops_b()) == 0
    out = capsys.readouterr().out
    assert "ok" in out and "some-case" in out


def test_one_bad_case_fails_the_suite_but_all_run(capsys):
    cases = [case({"a": "failing", "b": "asserts_nothing"}, name="first"),
             case({"*": "no_compile"}, name="second")]
    runners = iter([keeps_a_drops_b(), FakeRunner(None)])

    class Both:
        def inspect(self, req):
            self.now = next(runners)
            return self.now.inspect(req)

        def prune(self, req):
            return self.now.prune(req)

        def test(self, req):
            return self.now.test(req)

    assert run_suite(cases, Both()) == 1
    out = capsys.readouterr().out
    assert "FAIL  first" in out and "a: expected failing, got kept" in out
    assert "ok    second" in out


def test_error_case_needs_the_tampered_runner(capsys):
    cases = [case({"a": "kept", "b": "asserts_nothing"}, name="plain"), case(error="source_modified", name="tampered")]
    assert run_suite(cases, keeps_a_drops_b()) == 0
    out = capsys.readouterr().out
    assert "NOT RUN  tampered" in out  # said out loud, not silently passed

    assert run_suite(cases, keeps_a_drops_b(), FakeRunner(inspect_json(method("a")), tamper="inspect")) == 0
    assert run_suite(cases, keeps_a_drops_b(), keeps_a_drops_b()) == 1  # the hook is not on


def test_empty_suite_fails():
    assert run_suite([], keeps_a_drops_b()) == 1
    assert run_suite([case(error="source_modified")], keeps_a_drops_b()) == 1  # nothing ran


# --- load_case ---

def write(tmp_path, yaml_text):
    d = tmp_path / "my-case"
    d.mkdir()
    (d / "Test.java").write_text("class T {}", encoding="utf-8")
    (d / "case.yaml").write_text(yaml_text, encoding="utf-8")
    return d


def test_load_case(tmp_path):
    c = load_case(write(tmp_path, "target: p.Foo\ntest_class: p.T\nexpect: {a: kept}\n"))
    assert c == Case("my-case", "class T {}", "p.Foo", "p.T", {"a": "kept"}, None)


@pytest.mark.parametrize("text", [
    "target: p.Foo\ntest_class: p.T\n",  # expects nothing
    "target: p.Foo\ntest_class: p.T\nexpect: {}\n",
    "target: p.Foo\ntest_class: p.T\nexpect: {a: kept}\nexpect_error: source_modified\n",  # both
    "target: p.Foo\ntest_class: p.T\nexpect_error: flaky\n",  # not an error
    "target: p.Foo\ntest_class: p.T\nexpect: {a: keep}\n",  # typo
    "target: p.Foo\ntest_class: p.T\nexpct: {a: kept}\n",
    "target: p.Foo\nexpect: {a: kept}\n",
    "just text",
])
def test_malformed_case_is_refused(tmp_path, text):
    with pytest.raises(BadCase, match="my-case"):
        load_case(write(tmp_path, text))
