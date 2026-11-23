"""`legacy-lens check-file`: guardrails and scorer wired together, on a fake runner."""

import json
from pathlib import Path

import httpx
import pytest

from fakes import TIMED_OUT, FakeRunner, inspect_json, method
from legacy_lens.cli import MeasureFailed, main, run_check_file
from legacy_lens.guard.types import GuardOutcome, SandboxTimeout, SourceModified
from lens_evals.score import misses, parse_jacoco, parse_pit, score_class

DATA = Path(__file__).resolve().parent / "data"
JACOCO = (DATA / "jacoco-sample.xml").read_text(encoding="utf-8")
PIT = (DATA / "mutations-sample.xml").read_text(encoding="utf-8")
TARGET = "org.apache.ofbiz.accounting.util.UtilAccounting"
TEST_CLASS = "org.apache.ofbiz.accounting.util.UtilAccountingSmokeTest"
A, B = "accountClassMatchesItsOwnId", "accountWhoseClassHasNoParentIsNotAnAsset"
MEASURED = {"compiled": True, "jacoco_xml": JACOCO, "pit_mutations_xml": PIT}


def spike_runner(measure=(MEASURED,), **kw) -> FakeRunner:
    """Keeps A and B, drops `hollow`, and measures what the spike really measured."""
    return FakeRunner(inspect_json(method(A), method("hollow", asserts=False), method(B)),
                      [{A: "PPP", B: "PPP"}] * 2, measure=measure, **kw)


def nothing_runner() -> FakeRunner:
    return FakeRunner(inspect_json(method(A, asserts=False), method("hollow", asserts=False), method(B, calls_target=False)))


@pytest.fixture
def source(tmp_path) -> Path:
    path = tmp_path / "in" / "UtilAccountingSmokeTest.java"
    path.parent.mkdir()
    path.write_text(f"{A} hollow {B}", encoding="utf-8")
    return path


# --- run_check_file ---

def test_run_check_file_with_fake_runner(source):
    runner = spike_runner()
    report = run_check_file(source, TARGET, TEST_CLASS, runner)

    outcome = GuardOutcome(f"{A} {B}", [A, B], {"hollow": "asserts_nothing"})
    expected = score_class(TARGET, parse_jacoco(JACOCO, TARGET), parse_pit(PIT), outcome, 3)
    assert report["outcome"]["kept"] == [A, B]
    assert report["outcome"]["discarded"] == {"hollow": "asserts_nothing"}
    assert report["score"]["mutation_score"] == expected.mutation_score == 5 / 85
    assert report["score"]["line_coverage"] == expected.line_coverage
    assert (report["score"]["kept"], report["score"]["generated"]) == (2, 3)
    assert len(report["misses"]["survived"]) == len(misses(TARGET, None, parse_pit(PIT), False).survived) == 6
    assert report["misses"]["nothing_kept"] is False


def test_only_the_kept_source_is_measured(source):
    runner = spike_runner()
    run_check_file(source, TARGET, TEST_CLASS, runner)
    assert runner.ops()[-1] == "measure"
    assert runner.sources("measure") == [f"{A} {B}"]


def test_timings_list_every_call(source):
    report = run_check_file(source, TARGET, TEST_CLASS, spike_runner())
    assert [c["call"] for c in report["timings"]["calls"]] == ["inspect", "prune", "test", "test", "measure"]
    assert all(c["seconds"] >= 0 for c in report["timings"]["calls"])
    assert report["timings"]["total_seconds"] >= 0


def test_report_is_plain_json(source):
    report = run_check_file(source, TARGET, TEST_CLASS, spike_runner())
    assert json.loads(json.dumps(report)) == report


def test_nothing_kept_is_not_measured(source):
    runner = nothing_runner()
    report = run_check_file(source, TARGET, TEST_CLASS, runner)
    assert "measure" not in runner.ops()
    assert report["outcome"]["kept_source"] is None
    assert (report["score"]["line_coverage"], report["score"]["mutation_score"]) == (0, 0)
    assert report["score"]["discards"] == {"asserts_nothing": 2, "misses_target": 1}
    assert report["misses"]["nothing_kept"] is True


def test_unparseable_file(source):
    report = run_check_file(source, TARGET, TEST_CLASS, FakeRunner(None))
    assert report["outcome"]["discarded"] == {"*": "no_compile"}
    assert report["score"]["kept"] == 0


def test_timed_out_measure_is_tried_again(source):
    report = run_check_file(source, TARGET, TEST_CLASS, spike_runner([TIMED_OUT, MEASURED]))
    assert report["score"]["mutation_score"] == 5 / 85


def test_timed_out_measure_is_not_zero_percent(source):
    with pytest.raises(SandboxTimeout, match="measure"):
        run_check_file(source, TARGET, TEST_CLASS, spike_runner([TIMED_OUT, TIMED_OUT]))


@pytest.mark.parametrize("missing", ["jacoco_xml", "pit_mutations_xml"])
def test_missing_report_is_not_zero_percent(source, missing):
    with pytest.raises(MeasureFailed, match=missing.split("_")[0]):
        run_check_file(source, TARGET, TEST_CLASS, spike_runner([{**MEASURED, missing: None}]))


def test_tampering_during_measure_is_noticed(source):
    with pytest.raises(SourceModified, match="measure"):
        run_check_file(source, TARGET, TEST_CLASS, spike_runner(tamper="measure"))


# --- main ---

def check(source: Path, out: Path, runner, target=TARGET) -> int:
    return main(["check-file", str(source), "--target", target, "--test-class", TEST_CLASS, "--out", str(out)], runner)


def test_main_writes_the_kept_source_and_the_report(source, tmp_path, capsys):
    out = tmp_path / "deep" / "out"
    assert check(source, out, spike_runner()) == 0
    assert (out / "UtilAccountingSmokeTest.java").read_text(encoding="utf-8") == f"{A} {B}"
    report = json.loads((out / "report.json").read_text(encoding="utf-8"))
    assert set(report) == {"outcome", "score", "misses", "timings"}
    text = capsys.readouterr().out
    for part in (f"kept       {A}", "asserts_nothing", "hollow", "9.8%", "5.9%", "169", "isAccountClassClass"):
        assert part in text
    assert len(text.splitlines()) <= 40, "one screen"


def test_nothing_kept_exits_0_and_leaves_no_old_result(source, tmp_path, capsys):
    out = tmp_path / "out"
    assert check(source, out, spike_runner()) == 0
    assert check(source, out, nothing_runner()) == 0
    assert not (out / "UtilAccountingSmokeTest.java").exists()
    assert json.loads((out / "report.json").read_text(encoding="utf-8"))["outcome"]["kept"] == []
    assert "nothing kept" in capsys.readouterr().out


def test_source_modified_exits_3(source, tmp_path, capsys):
    out = tmp_path / "out"
    check(source, out, spike_runner())
    assert check(source, out, spike_runner(tamper="test")) == 3
    assert "OFBiz changed" in capsys.readouterr().err
    assert list(out.iterdir()) == [], "no result, so no old result either"


class Down(FakeRunner):
    def inspect(self, req):
        raise httpx.ConnectError("connection refused")


@pytest.mark.parametrize("runner", [
    Down(None), spike_runner([TIMED_OUT, TIMED_OUT]), spike_runner([{**MEASURED, "jacoco_xml": None}]),
    spike_runner([{**MEASURED, "pit_mutations_xml": PIT.replace("SURVIVED", "STARTED")}]),
    spike_runner([{**MEASURED, "pit_mutations_xml": PIT[:500]}]),
], ids=["down", "timeout", "no report", "unfinished report", "truncated report"])
def test_runner_error_exits_1(source, tmp_path, capsys, runner):
    assert check(source, tmp_path / "out", runner) == 1
    err = capsys.readouterr().err
    assert err.startswith("legacy-lens: ") and "Traceback" not in err


def test_bad_class_name_exits_2(source, tmp_path, capsys):
    assert check(source, tmp_path / "out", spike_runner(), target="../../etc") == 2
    assert "target" in capsys.readouterr().err


def test_missing_input_exits_2(tmp_path, capsys):
    assert check(tmp_path / "nope.java", tmp_path / "out", spike_runner()) == 2
    assert "nope.java" in capsys.readouterr().err


def test_refuses_to_overwrite_its_input(source, capsys):
    before = source.read_text(encoding="utf-8")
    assert check(source, source.parent, spike_runner()) == 2
    assert source.read_text(encoding="utf-8") == before
    assert "overwrite" in capsys.readouterr().err


def test_bad_test_class_cannot_reach_outside_the_out_folder(source, tmp_path, capsys):
    victim = tmp_path / "victim.java"
    victim.write_text("precious", encoding="utf-8")
    (tmp_path / "out").mkdir()
    for name in (f"a.{tmp_path}/victim", "../victim", "a./../victim"):
        args = ["check-file", str(source), "--target", TARGET, "--test-class", name, "--out", str(tmp_path / "out")]
        assert main(args, spike_runner()) == 2
        assert victim.exists()
        assert "test-class" in capsys.readouterr().err
    assert victim.read_text(encoding="utf-8") == "precious"
