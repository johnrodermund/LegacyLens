"""HTTP client for the runner, and the protocol the guardrail code depends on."""

import time
from typing import Protocol

import httpx

from legacy_lens.sandbox.models import (InspectRequest, MeasureRequest, MergeRequest, PruneRequest,
                                        PruneResult, SandboxResult, TestRequest)


class Runner(Protocol):
    def inspect(self, req: InspectRequest) -> SandboxResult: ...
    def prune(self, req: PruneRequest) -> PruneResult: ...
    def merge(self, req: MergeRequest) -> PruneResult: ...
    def test(self, req: TestRequest) -> SandboxResult: ...
    def measure(self, req: MeasureRequest) -> SandboxResult: ...


class RunnerClient:
    def __init__(self, base_url: str, timeout_s: float = 900.0):
        self._http = httpx.Client(base_url=base_url, timeout=timeout_s)

    def _post(self, path: str, req) -> dict:
        r = self._http.post(path, json=req.model_dump())
        r.raise_for_status()
        return r.json()

    def inspect(self, req: InspectRequest) -> SandboxResult:
        return SandboxResult(**self._post("/inspect", req))

    def prune(self, req: PruneRequest) -> PruneResult:
        return PruneResult(**self._post("/prune", req))

    def merge(self, req: MergeRequest) -> PruneResult:
        return PruneResult(**self._post("/merge", req))

    def test(self, req: TestRequest) -> SandboxResult:
        return SandboxResult(**self._post("/test", req))

    def measure(self, req: MeasureRequest) -> SandboxResult:
        return SandboxResult(**self._post("/measure", req))

    def full_hash(self) -> str:
        r = self._http.get("/full-hash")
        r.raise_for_status()
        return r.json()["content_hash"]


def connect(url: str, wait_s: float = 300) -> RunnerClient:
    """Waits for the runner: it hashes all of OFBiz before it listens, which can take minutes."""
    deadline = time.monotonic() + wait_s
    while True:
        try:
            httpx.get(f"{url}/health", timeout=5).raise_for_status()
            return RunnerClient(url)
        except httpx.HTTPError:
            if time.monotonic() > deadline:
                raise
            time.sleep(1)
