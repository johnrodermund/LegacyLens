"""Starts one sandbox container per request, with settings no request can change.

What each setting stops (these lines are part of the guardrail, so read them as such):
- network_mode="none"     no network at all: a test cannot download, upload or call out.
- read_only=True          the container's own filesystem is read-only, so a test cannot
                          plant files or change the tools it runs with.
- tmpfs /work and /out    the only writable places, in memory, gone when it stops.
- volumes ofbiz mode=ro   OFBiz is mounted read-only: "never modify OFBiz source" is
                          enforced by the kernel, not by trusting the generated code.
- mem_limit="1536m"       a test that allocates without bound is killed, not the host.
- nano_cpus=2e9           at most 2 CPUs, so one runaway test can't starve the machine.
- pids_limit=256          caps processes and threads: no fork bombs.
- cap_drop=["ALL"]        no Linux capabilities, even the defaults Docker grants.
- security_opt no-new-privileges   setuid binaries can't raise privileges.
- user="10001:10001"      runs as an unprivileged user, never root.
Plus a time limit inside the container (job.sh) and a hard kill here as a backstop.

What it does not stop: the tests run as the same user as the tools, so a test written to
cheat could overwrite its own JUnit report in /out (a shutdown hook, say). The guardrails
assume tests that are wrong by mistake, not on purpose. Banning such tricks is G6's job.
"""

import base64
import io
import json
import os
import tarfile

import docker

SANDBOX_IMAGE = "legacylens-sandbox:local"
OFBIZ_VOLUME = "legacylens-ofbiz"
_START = b"@@LENS-OUT@@"
_END = b"@@LENS-END@@"


def container_kwargs(mode: str, env: dict[str, str]) -> dict:
    return {
        "image": SANDBOX_IMAGE,
        "command": ["sh", "/job.sh"],
        "entrypoint": [],
        "environment": {**env, "MODE": mode},
        "network_mode": "none",
        "read_only": True,
        "tmpfs": {"/work": "exec,uid=10001", "/out": "uid=10001"},
        "volumes": {OFBIZ_VOLUME: {"bind": "/ofbiz", "mode": "ro"}},
        "mem_limit": "1536m",
        "nano_cpus": 2_000_000_000,
        "pids_limit": 256,
        "cap_drop": ["ALL"],
        "security_opt": ["no-new-privileges"],
        "user": "10001:10001",
        "detach": True,
    }


def run_sandbox(mode: str, env: dict[str, str], source: str, timeout_s: int) -> dict[str, bytes]:
    """Runs one job and returns the files it wrote to /out, by relative path."""
    env = {**env, "LENS_SOURCE_B64": base64.b64encode(source.encode()).decode(),
           "LENS_TIMEOUT_S": str(timeout_s)}
    client = docker.from_env()
    container = client.containers.run(**container_kwargs(mode, env))
    try:
        try:
            container.wait(timeout=timeout_s + 60)
        except Exception:
            container.kill()
        logs = container.logs(stdout=True, stderr=False)
    finally:
        container.remove(force=True)
    return _unpack(logs)


def _unpack(logs: bytes) -> dict[str, bytes]:
    if _START not in logs or _END not in logs:
        return {}
    payload = logs.split(_START, 1)[1].split(_END, 1)[0].strip()
    files = {}
    with tarfile.open(fileobj=io.BytesIO(base64.b64decode(payload))) as tar:
        for m in tar.getmembers():
            if m.isfile():
                files[os.path.normpath(m.name).lstrip("./")] = tar.extractfile(m).read()
    return files


def timings(files: dict[str, bytes]) -> dict[str, float]:
    raw = files.get("timings.json")
    if not raw:
        return {}
    return {k: float(v) for k, v in json.loads(raw).items() if k != "done"}
