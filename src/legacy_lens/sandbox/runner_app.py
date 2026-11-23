"""The runner: the only service with the Docker socket.

It takes test source over HTTP on the internal network, runs it in a fresh sandbox
container (see docker_exec.py for the fixed settings) and returns the raw reports.
Deciding what to keep is not done here; that is the guardrail code's job.
"""

import base64
import logging
import os
from pathlib import Path

from fastapi import FastAPI, HTTPException

from legacy_lens.sandbox import docker_exec
from legacy_lens.sandbox.manifest import content_hash, manifest_hash
from legacy_lens.sandbox.models import (InspectRequest, MeasureRequest, MergeRequest, PruneRequest,
                                        PruneResult, SandboxResult, TestRequest)

log = logging.getLogger("runner")
OFBIZ = Path(os.environ.get("LENS_OFBIZ_DIR", "/ofbiz"))
# Room for compile plus 3 hanging runs of 30 s or more on a slow machine. A normal call takes about 10 s.
SANDBOX_TIMEOUT_S = int(os.environ.get("LENS_SANDBOX_TIMEOUT_S", "300"))
PIT_TIMEOUT_S = int(os.environ.get("LENS_PIT_TIMEOUT_S", "300"))
LENS_GUARD_MISSING = b"69"  # run.sh exits 69 (EX_UNAVAILABLE) when the jar is missing

app = FastAPI(title="legacy-lens runner")


@app.on_event("startup")
def _log_content_hash() -> None:
    log.warning("ofbiz content hash at startup: %s", content_hash(OFBIZ))


def _run(mode: str, req, extra_env: dict[str, str], timeout_s: int) -> tuple[dict[str, bytes], str, str]:
    env = {"TEST_CLASS": req.test_class, **extra_env}
    before = manifest_hash(OFBIZ)
    files = docker_exec.run_sandbox(mode, env, req.source, timeout_s)
    after = manifest_hash(OFBIZ)
    if os.environ.get("LENS_TEST_TAMPER") == "1":
        # Test hook for the guardrail suite: the sandbox cannot really change OFBiz. It can
        # only make a run fail, and docker-compose.yml never sets it.
        after = f"tampered-{after}"
    if not files:
        raise HTTPException(500, "sandbox produced no output")
    if files.get("exit_code", b"").strip() == LENS_GUARD_MISSING:
        raise HTTPException(503, "lens-guard not built into the sandbox image")
    return files, before, after


def _text(files: dict[str, bytes], name: str) -> str | None:
    raw = files.get(name)
    return raw.decode("utf-8", "replace") if raw else None


def _result(files: dict[str, bytes], seeds: list[int], before: str, after: str) -> SandboxResult:
    return SandboxResult(
        compiled="compile.ok" in files,
        compiler_output=_text(files, "compile.log") or "",
        inspect_json=_text(files, "inspect.json"),
        junit_reports=[_text(files, f"junit-{s}/TEST-junit-jupiter.xml") for s in seeds],
        jacoco_xml=_text(files, "jacoco.xml"),
        pit_mutations_xml=_text(files, "pit/mutations.xml"),
        timed_out="timed_out" in files,
        manifest_before=before,
        manifest_after=after,
        timings=docker_exec.timings(files),
    )


@app.get("/health")
def health() -> dict:
    return {"ok": True}


@app.get("/full-hash")
def full_hash() -> dict:
    return {"content_hash": content_hash(OFBIZ)}


@app.post("/inspect")
def inspect(req: InspectRequest) -> SandboxResult:
    files, before, after = _run("inspect", req, {"TARGET": req.target}, SANDBOX_TIMEOUT_S)
    return _result(files, [], before, after)


@app.post("/prune")
def prune(req: PruneRequest) -> PruneResult:
    files, before, after = _run("prune", req, {"DROP": ",".join(req.drop)}, SANDBOX_TIMEOUT_S)
    pruned = _text(files, "pruned.java")
    if pruned is None:
        raise HTTPException(500, "prune produced no source")
    return PruneResult(source=pruned, manifest_before=before, manifest_after=after)


@app.post("/merge")
def merge(req: MergeRequest) -> PruneResult:
    """422 when a file does not parse or `add` has no test methods: the caller's input, not a fault."""
    add = base64.b64encode(req.add.encode()).decode()
    files, before, after = _run("merge", req, {"LENS_ADD_B64": add}, SANDBOX_TIMEOUT_S)
    merged = _text(files, "merged.java")
    if merged is None:
        reason = _text(files, "merge.log") or _text(files, "run.log") or "merge produced no source"
        raise HTTPException(422, reason.strip())
    return PruneResult(source=merged, manifest_before=before, manifest_after=after)


@app.post("/test")
def test(req: TestRequest) -> SandboxResult:
    env = {"TARGET": req.target, "SEEDS": " ".join(map(str, req.seeds))}
    files, before, after = _run("test", req, env, SANDBOX_TIMEOUT_S)
    return _result(files, req.seeds, before, after)


@app.post("/measure")
def measure(req: MeasureRequest) -> SandboxResult:
    env = {"TARGET": req.target, "SEEDS": " ".join(map(str, req.seeds))}
    files, before, after = _run("measure", req, env, SANDBOX_TIMEOUT_S + PIT_TIMEOUT_S)
    return _result(files, req.seeds, before, after)
