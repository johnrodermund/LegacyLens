"""Talks to a running `runner` service: `docker compose up -d runner` first."""

import json
import os
from pathlib import Path

import httpx
import pytest

from legacy_lens.guard.round import guard_round
from legacy_lens.guard.types import Discard
from legacy_lens.sandbox.client import RunnerClient
from legacy_lens.sandbox.models import InspectRequest, MeasureRequest, MergeRequest, PruneRequest, TestRequest

pytestmark = pytest.mark.docker

ROOT = Path(__file__).resolve().parent.parent
TARGET = "org.apache.ofbiz.accounting.util.UtilAccounting"
TEST_CLASS = "org.apache.ofbiz.accounting.util.UtilAccountingSmokeTest"
SPIKE = (ROOT / "spike" / "UtilAccountingSmokeTest.java").read_text()
KEPT = ["accountClassMatchesItsOwnId", "accountWhoseClassHasNoParentIsNotAnAsset"]


def spike_with(*methods: str) -> str:
    """The spike class with more members before its closing brace."""
    return SPIKE.rstrip()[:-1] + "\n" + "\n".join(methods) + "\n}\n"


@pytest.fixture(scope="module")
def runner():
    return RunnerClient(os.environ.get("LENS_RUNNER_URL", "http://runner:8080"))


def test_spike_test_measures(runner):
    r = runner.measure(MeasureRequest(source=SPIKE, test_class=TEST_CLASS, target=TARGET))
    assert r.compiled
    assert len(r.junit_reports) == 3 and all(r.junit_reports)
    assert r.jacoco_xml and "UtilAccounting" in r.jacoco_xml
    assert r.pit_mutations_xml and "KILLED" in r.pit_mutations_xml
    assert not r.timed_out
    assert r.manifest_before == r.manifest_after


def test_spike_test_inspects(runner):
    r = runner.inspect(InspectRequest(source=SPIKE, test_class=TEST_CLASS, target=TARGET))
    report = json.loads(r.inspect_json)
    assert report["testClass"] == TEST_CLASS
    assert len(report["methods"]) == 2
    assert all(m["asserts"] and m["callsTarget"] and m["bannedApis"] == [] for m in report["methods"])
    assert r.manifest_before == r.manifest_after


def test_unparseable_source_is_a_result(runner):
    r = runner.inspect(InspectRequest(source="class Broken { void x( {", test_class=TEST_CLASS, target=TARGET))
    assert r.inspect_json is None
    assert not r.compiled
    assert "does not parse" in r.compiler_output


def test_prune_removes_a_method(runner):
    r = runner.prune(PruneRequest(source=SPIKE, test_class=TEST_CLASS, drop=KEPT[:1]))
    assert KEPT[0] not in r.source
    assert KEPT[1] in r.source
    assert r.source.startswith("package org.apache.ofbiz.accounting.util;\n")
    assert r.manifest_before == r.manifest_after


def test_non_ascii_survives_lens_guard(runner):
    # Source and report cross several encodings on the way: JSON, base64, files and stdout.
    src = spike_with('    @Test void pr\u00fcft() { assertTrue("\u20ac\U0001f600".length() > 0); }')
    r = runner.prune(PruneRequest(source=src, test_class=TEST_CLASS, drop=KEPT[:1]))
    assert 'void pr\u00fcft() { assertTrue("\u20ac\U0001f600"' in r.source
    inspected = runner.inspect(InspectRequest(source=src, test_class=TEST_CLASS, target=TARGET))
    assert "pr\u00fcft" in [m["name"] for m in json.loads(inspected.inspect_json)["methods"]]


def test_pruning_an_unknown_method_is_an_error(runner):
    with pytest.raises(httpx.HTTPStatusError):
        runner.prune(PruneRequest(source=SPIKE, test_class=TEST_CLASS, drop=["nope"]))


ROUND_2 = """package org.apache.ofbiz.accounting.util;

import static org.junit.jupiter.api.Assertions.assertFalse;

import org.junit.jupiter.api.Test;

class UtilAccountingRound2Test {
    /** Round 2 pins one more case. */
    @Test
    void nullIsNotAnAssetAccounté() throws Exception {
        assertFalse(UtilAccounting.isAssetAccount(null));
    }
}
"""


def test_merge_through_the_runner(runner):
    r = runner.merge(MergeRequest(source=SPIKE, test_class=TEST_CLASS, add=ROUND_2))
    assert r.source.startswith(SPIKE.rstrip()[:-1].rstrip())  # the base, as written, up to its last brace
    assert "/** Round 2 pins one more case. */" in r.source
    assert r.manifest_before == r.manifest_after
    inspected = runner.inspect(InspectRequest(source=r.source, test_class=TEST_CLASS, target=TARGET))
    names = [m["name"] for m in json.loads(inspected.inspect_json)["methods"]]
    assert names == KEPT + ["nullIsNotAnAssetAccounté"]


@pytest.mark.parametrize("add, reason", [
    ("class T { void x( {", "does not parse"),
    ("class T { int helper() { return 1; } }", "no test methods"),
])
def test_merge_refuses_what_it_cannot_add(runner, add, reason):
    with pytest.raises(httpx.HTTPStatusError) as e:
        runner.merge(MergeRequest(source=SPIKE, test_class=TEST_CLASS, add=add))
    assert e.value.response.status_code == 422
    assert reason in e.value.response.text


def test_guard_round_drops_bad_methods_for_real(runner):
    src = spike_with(
        "    @Test void hollow() { assertTrue(true); }",
        "    @Test void wrong() throws Exception { assertTrue(UtilAccounting.isAssetAccount(null)); }",
        "    @Test void clock() { assertTrue(UtilAccounting.class != null && System.nanoTime() < 0); }",
        "    @org.junit.jupiter.api.TestFactory java.util.List<org.junit.jupiter.api.DynamicTest> factory() {",
        "        return java.util.List.of();",
        "    }",
    )
    outcome = guard_round(src, TEST_CLASS, TARGET, runner)
    assert outcome.kept == KEPT
    assert outcome.discarded == {"hollow": Discard.ASSERTS_NOTHING, "wrong": Discard.FAILING,
                                 "clock": Discard.MISSES_TARGET, "factory": Discard.ASSERTS_NOTHING}
    assert all(f"void {name}" in outcome.kept_source for name in KEPT)
    assert not any(f" {name}()" in outcome.kept_source for name in outcome.discarded)


def test_class_name_mismatch_is_compile_error(runner):
    src = SPIKE.replace("class UtilAccountingSmokeTest", "class Other")
    r = runner.test(TestRequest(source=src, test_class=TEST_CLASS, target=TARGET))
    assert not r.compiled
    assert "does not declare class" in r.compiler_output


def test_hanging_runs_are_stopped_one_by_one(runner):
    # Each run's limit fits the time that is left, so a hang is a failed run, never a timeout.
    src = """package org.apache.ofbiz.accounting.util;
import static org.junit.jupiter.api.Assertions.assertTrue;
import org.junit.jupiter.api.Test;
class UtilAccountingSmokeTest {
    @Test void hangs() { while (System.nanoTime() > 0) { } assertTrue(UtilAccounting.class != null); }
}
"""
    r = runner.test(TestRequest(source=src, test_class=TEST_CLASS, target=TARGET))
    assert r.compiled
    assert not r.timed_out
    assert r.junit_reports == [None, None, None]


def test_planted_copy_of_the_target_is_a_compile_error(runner):
    # A second class in the file would sit first on the classpath and replace the real one.
    src = SPIKE + """
final class UtilAccounting {
    static boolean isAccountClassClass(org.apache.ofbiz.entity.GenericValue c, String id) { return true; }
    static boolean isAssetAccount(org.apache.ofbiz.entity.GenericValue a) { return false; }
}
"""
    r = runner.test(TestRequest(source=src, test_class=TEST_CLASS, target=TARGET))
    assert not r.compiled
    assert "org/apache/ofbiz/accounting/util/UtilAccounting.class" in r.compiler_output


ISOLATION = """package org.apache.ofbiz.accounting.util;

import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;

import java.io.IOException;
import java.net.InetSocketAddress;
import java.net.Socket;
import java.nio.file.Files;
import java.nio.file.Path;

import org.junit.jupiter.api.Test;

class UtilAccountingSmokeTest {
    @Test void ofbizIsReadOnly() {
        assertThrows(IOException.class, () -> Files.writeString(Path.of("/ofbiz/classes/planted.txt"), "x"));
    }
    @Test void imageIsReadOnly() {
        assertThrows(IOException.class, () -> Files.writeString(Path.of("/tools/planted.txt"), "x"));
    }
    @Test void noNetwork() {
        assertThrows(IOException.class, () -> {
            try (Socket s = new Socket()) { s.connect(new InetSocketAddress("1.1.1.1", 80), 2000); }
        });
    }
    @Test void notRoot() throws IOException {
        assertTrue(Files.readString(Path.of("/proc/self/status")).contains("Uid:\t10001"));
    }
}
"""


def test_the_kernel_stops_what_g6_misses(runner):
    # These run straight through the sandbox, past the static checks.
    r = runner.test(TestRequest(source=ISOLATION, test_class=TEST_CLASS, target=TARGET))
    assert r.compiled and all(r.junit_reports)
    for report in r.junit_reports:
        assert report.count("<testcase ") == 4
        assert "<failure" not in report and "<error" not in report


def test_bad_test_class_is_rejected():
    url = os.environ.get("LENS_RUNNER_URL", "http://runner:8080")
    r = httpx.post(f"{url}/test", json={"source": SPIKE, "test_class": "../../etc/X", "target": TARGET})
    assert r.status_code == 422
