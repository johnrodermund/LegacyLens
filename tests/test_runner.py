"""Talks to a running `runner` service: `docker compose up -d runner` first."""

import json
import os
from pathlib import Path

import pytest

from legacy_lens.sandbox.client import RunnerClient
from legacy_lens.sandbox.models import InspectRequest, MeasureRequest, TestRequest

pytestmark = pytest.mark.docker

ROOT = Path(__file__).resolve().parent.parent
TARGET = "org.apache.ofbiz.accounting.util.UtilAccounting"
TEST_CLASS = "org.apache.ofbiz.accounting.util.UtilAccountingSmokeTest"
SPIKE = (ROOT / "spike" / "UtilAccountingSmokeTest.java").read_text()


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


def test_class_name_mismatch_is_compile_error(runner):
    src = SPIKE.replace("class UtilAccountingSmokeTest", "class Other")
    r = runner.test(TestRequest(source=src, test_class=TEST_CLASS, target=TARGET))
    assert not r.compiled
    assert "does not declare class" in r.compiler_output


@pytest.mark.skipif(os.environ.get("LENS_SANDBOX_TIMEOUT_S") != "20",
                    reason="needs the runner started with LENS_SANDBOX_TIMEOUT_S=20")
def test_timeout_returns_partial_result(runner):
    src = """package org.apache.ofbiz.accounting.util;
import static org.junit.jupiter.api.Assertions.assertTrue;
import org.junit.jupiter.api.Test;
class UtilAccountingSmokeTest {
    @Test void hangs() { while (System.nanoTime() > 0) { } assertTrue(UtilAccounting.class != null); }
}
"""
    r = runner.test(TestRequest(source=src, test_class=TEST_CLASS, target=TARGET))
    assert r.compiled
    assert r.timed_out
    assert None in r.junit_reports


def test_bad_test_class_is_rejected():
    import httpx

    url = os.environ.get("LENS_RUNNER_URL", "http://runner:8080")
    r = httpx.post(f"{url}/test", json={"source": SPIKE, "test_class": "../../etc/X", "target": TARGET})
    assert r.status_code == 422
