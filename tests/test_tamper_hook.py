"""The runner's test hook: it can only make a run fail, and only when switched on."""

import pytest

from legacy_lens.sandbox import runner_app
from legacy_lens.sandbox.models import InspectRequest

REQ = InspectRequest(source="class T {}", test_class="p.T", target="p.Foo")


@pytest.fixture(autouse=True)
def no_docker(monkeypatch):
    monkeypatch.setattr(runner_app, "manifest_hash", lambda root: "real")
    monkeypatch.setattr(runner_app.docker_exec, "run_sandbox", lambda *a: {"exit_code": b"0"})


def test_off_by_default(monkeypatch):
    monkeypatch.delenv("LENS_TEST_TAMPER", raising=False)
    r = runner_app.inspect(REQ)
    assert (r.manifest_before, r.manifest_after) == ("real", "real")


@pytest.mark.parametrize("value", ["", "0", "false"])
def test_only_1_switches_it_on(monkeypatch, value):
    monkeypatch.setenv("LENS_TEST_TAMPER", value)
    assert runner_app.inspect(REQ).manifest_after == "real"


def test_on_reports_a_changed_manifest(monkeypatch):
    monkeypatch.setenv("LENS_TEST_TAMPER", "1")
    r = runner_app.inspect(REQ)
    assert r.manifest_before == "real"
    assert r.manifest_after != "real"
