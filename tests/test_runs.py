"""G3: what a method's three runs add up to.

The XML mirrors what JUnit console 1.14.4 writes to TEST-junit-jupiter.xml in the sandbox.
"""

from legacy_lens.guard.runs import classify_runs
from legacy_lens.guard.types import RunVerdict

PASSED, FAILING, FLAKY = RunVerdict.PASSED, RunVerdict.FAILING, RunVerdict.FLAKY

PASS = ""
FAIL = ('<failure message="expected: &lt;1> but was: &lt;2>" type="org.opentest4j.AssertionFailedError">'
        "<![CDATA[org.opentest4j.AssertionFailedError: expected: <1> but was: <2>]]></failure>")
ERROR = ('<error message="boom" type="java.lang.IllegalStateException">'
         "<![CDATA[java.lang.IllegalStateException: boom]]></error>")
SKIP = "<skipped><![CDATA[not today]]></skipped>"


def report(*cases: tuple[str, str]) -> str:
    """One run's report. Each case is (testcase name, outcome), e.g. ("foo()", FAIL)."""
    body = "".join(
        f'<testcase name="{name}" classname="p.FooTest" time="0.001">\n{outcome}\n'
        f"<system-out><![CDATA[unique-id: {name}]]></system-out>\n</testcase>\n"
        for name, outcome in cases
    )
    return (
        "<?xml version='1.0' encoding='UTF-8'?>\n"
        f'<testsuite name="JUnit Jupiter" tests="{len(cases)}" time="0.1">\n'
        '<properties><property name="java.version" value="17"/></properties>\n'
        f"{body}<system-out><![CDATA[unique-id: root]]></system-out>\n</testsuite>\n"
    )


def test_three_passes_is_passed():
    runs = [report(("foo()", PASS))] * 3
    assert classify_runs(runs, ["foo"]) == {"foo": PASSED}


def test_three_failures_is_failing():
    runs = [report(("foo()", FAIL)), report(("foo()", ERROR)), report(("foo()", FAIL))]
    assert classify_runs(runs, ["foo"]) == {"foo": FAILING}


def test_two_of_three_is_flaky():
    runs = [report(("foo()", PASS)), report(("foo()", FAIL)), report(("foo()", PASS))]
    assert classify_runs(runs, ["foo"]) == {"foo": FLAKY}


def test_one_of_three_is_flaky():
    runs = [report(("foo()", FAIL)), report(("foo()", FAIL)), report(("foo()", PASS))]
    assert classify_runs(runs, ["foo"]) == {"foo": FLAKY}


def test_methods_are_judged_separately():
    runs = [
        report(("good()", PASS), ("bad()", FAIL), ("mixed()", PASS)),
        report(("mixed()", FAIL), ("good()", PASS), ("bad()", FAIL)),
        report(("bad()", FAIL), ("mixed()", PASS), ("good()", PASS)),
    ]
    assert classify_runs(runs, ["good", "bad", "mixed"]) == {"good": PASSED, "bad": FAILING, "mixed": FLAKY}


def test_skipped_counts_as_failed():
    runs = [report(("foo()", SKIP))] * 3
    assert classify_runs(runs, ["foo"]) == {"foo": FAILING}


def test_missing_method_counts_as_failed_run():
    runs = [report(("foo()", PASS), ("bar()", PASS)), report(("bar()", PASS)), report(("foo()", PASS), ("bar()", PASS))]
    assert classify_runs(runs, ["foo", "bar"]) == {"foo": FLAKY, "bar": PASSED}


def test_method_in_no_report_is_failing():
    runs = [report(("bar()", PASS))] * 3
    assert classify_runs(runs, ["foo", "bar"]) == {"foo": FAILING, "bar": PASSED}


def test_missing_report_fails_every_method_for_that_run():
    ok = report(("foo()", PASS), ("bar()", FAIL))
    assert classify_runs([ok, None, ok], ["foo", "bar"]) == {"foo": FLAKY, "bar": FAILING}
    assert classify_runs([None, None, None], ["foo"]) == {"foo": FAILING}


def test_truncated_report_fails_every_method_for_that_run():
    # The sandbox timeout can kill the JVM while it is still writing the report.
    ok = report(("foo()", PASS), ("bar()", FAIL))
    cut = ok[: ok.rindex("</testsuite>")]
    assert classify_runs([ok, cut, ok], ["foo", "bar"]) == {"foo": FLAKY, "bar": FAILING}


def test_parameterized_invocations_roll_up():
    all_pass = report(("foo(String)[1]", PASS), ("foo(String)[2]", PASS))
    first_fails = report(("foo(String)[1]", FAIL), ("foo(String)[2]", PASS))
    last_fails = report(("foo(String)[1]", PASS), ("foo(String)[2]", FAIL))
    assert classify_runs([all_pass] * 3, ["foo"]) == {"foo": PASSED}
    assert classify_runs([first_fails] * 3, ["foo"]) == {"foo": FAILING}
    assert classify_runs([last_fails] * 3, ["foo"]) == {"foo": FAILING}
    assert classify_runs([all_pass, last_fails, all_pass], ["foo"]) == {"foo": FLAKY}


def test_result_keys_equal_expected():
    # fooBar shares a prefix with foo, and extra was never asked about.
    runs = [report(("foo()", FAIL), ("fooBar()", PASS), ("extra()", PASS))] * 3
    assert classify_runs(runs, ["foo", "fooBar"]) == {"foo": FAILING, "fooBar": PASSED}


def test_no_reports_is_failing():
    assert classify_runs([], ["foo"]) == {"foo": FAILING}
