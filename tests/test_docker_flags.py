import inspect
from pathlib import Path

import yaml

from legacy_lens.sandbox import docker_exec

ROOT = Path(__file__).resolve().parent.parent


def test_sandbox_flags_are_fixed():
    kw = docker_exec.container_kwargs("test", {"TEST_CLASS": "a.B"})
    assert kw["network_mode"] == "none"
    assert kw["read_only"] is True
    assert kw["mem_limit"] == "1536m"
    assert kw["nano_cpus"] == 2_000_000_000
    assert kw["pids_limit"] == 256
    assert kw["cap_drop"] == ["ALL"]
    assert kw["security_opt"] == ["no-new-privileges"]
    assert kw["user"] == "10001:10001"
    assert kw["volumes"] == {"legacylens-ofbiz": {"bind": "/ofbiz", "mode": "ro"}}
    assert set(kw["tmpfs"]) == {"/work", "/out"}
    assert "privileged" not in kw and "devices" not in kw and "cap_add" not in kw


def test_request_cannot_set_flags():
    assert list(inspect.signature(docker_exec.container_kwargs).parameters) == ["mode", "env"]


def test_only_runner_mounts_docker_socket():
    services = yaml.safe_load((ROOT / "docker-compose.yml").read_text())["services"]
    with_socket = [name for name, svc in services.items()
                   if any("docker.sock" in str(v) for v in svc.get("volumes", []))]
    assert with_socket == ["runner"]


def test_compose_commit_matches_lock():
    lock = (ROOT / "ofbiz.lock").read_text().strip()
    services = yaml.safe_load((ROOT / "docker-compose.yml").read_text())["services"]
    assert services["ofbiz-build"]["build"]["args"]["OFBIZ_COMMIT"] == lock


def test_tamper_hook_is_not_set_in_compose():
    assert "LENS_TEST_TAMPER" not in (ROOT / "docker-compose.yml").read_text()


def test_db_is_reachable_only_inside_compose():
    # It uses trust auth, so publishing its port would open it to anyone who can reach the host.
    services = yaml.safe_load((ROOT / "docker-compose.yml").read_text())["services"]
    assert services["db"]["environment"]["POSTGRES_HOST_AUTH_METHOD"] == "trust"
    assert "ports" not in services["db"]
