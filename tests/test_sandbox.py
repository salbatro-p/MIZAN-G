import json
import threading
import sys

import pytest
from pydantic import ValidationError

from mizan.core.models import RunConfig
from mizan.core.budget import Budget
from mizan.tools import sandbox
from mizan.tools.runner import TestRunner as Runner, SandboxUnavailable

IMAGE = "python@sha256:" + "a" * 64
IMAGE_ID = "sha256:" + "b" * 64
NAME = "mizan-" + "c" * 32


@pytest.mark.parametrize("image", ["", "python:3.12-slim", "python@sha256:abcd", "-flag@sha256:" + "a" * 64,
                                  "python@sha256:" + "A" * 64, "python@sha256:" + "a" * 64 + "\n"])
def test_docker_refuses_missing_mutable_or_invalid_image(image):
    with pytest.raises(ValidationError):
        RunConfig(runner="docker", docker_image=image)


def test_simulation_default_and_pinned_image_config():
    assert RunConfig().docker_image == ""
    assert RunConfig(runner="docker", docker_image=IMAGE).docker_image == IMAGE


def test_hardened_command_has_only_reviewed_mount_and_fixed_limits(tmp_path):
    command = sandbox.docker_command(tmp_path, IMAGE, NAME, ["-m", "unittest"])
    for value in ["--pull=never", "--rm", "--network=none", "--read-only", "--cap-drop=ALL",
                  "--security-opt=no-new-privileges", "--pids-limit=64", "--memory=512m",
                  "--memory-swap=512m", "--cpus=1", "--user=65534:65534", "--ipc=none",
                  "--entrypoint=python", "--log-driver=none", "--ulimit=nofile=128:128"]:
        assert value in command
    assert command[1:3] == ["--context", "default"]
    assert command.count("--mount") == 1
    assert command[command.index("--mount") + 1] == f"type=bind,source={tmp_path.resolve()},target=/workspace,readonly"
    assert command[command.index("--tmpfs") + 1] == "/tmp:rw,noexec,nosuid,nodev,size=64m,mode=1777"
    assert command[command.index(IMAGE):] == [IMAGE, "-I", "-B", "-m", "unittest"]
    assert not any("docker.sock" in item or "--privileged" in item or "--env-file" in item for item in command)


def test_mount_parser_cannot_be_injected(tmp_path):
    workspace = tmp_path / "comma,readonly=false"
    workspace.mkdir()
    with pytest.raises(ValueError, match="safe Docker"):
        sandbox.docker_command(workspace, IMAGE, NAME, [])
    with pytest.raises(ValueError, match="owned container"):
        sandbox.cleanup_container("another-project", tmp_path)


def test_test_harness_mount_is_fixed_external_and_readonly(tmp_path):
    command = sandbox.docker_command(tmp_path, IMAGE, NAME, ["/mizan-harness.py"], use_test_harness=True)
    mounts = [command[index + 1] for index, item in enumerate(command) if item == "--mount"]
    harness = sandbox.Path(sandbox.__file__).with_name("unittest_harness.py").resolve()
    assert len(mounts) == 2
    assert mounts[1] == f"type=bind,source={harness},target=/mizan-harness.py,readonly"
    assert not harness.is_relative_to(tmp_path)


def test_unavailable_or_unconfigured_preflight_never_runs_command(monkeypatch):
    monkeypatch.setattr("mizan.tools.runner.run_process", lambda *args: pytest.fail("Must not launch a command"))
    monkeypatch.setattr(sandbox.shutil, "which", lambda _: None)
    result = sandbox.docker_preflight(IMAGE)
    assert result["status"] == "docker_unavailable" and not result["available"]
    assert not result["runtime_available"]
    monkeypatch.setattr(sandbox.shutil, "which", lambda _: "docker")
    result = sandbox.docker_preflight()
    assert result["runtime_available"] and result["status"] == "image_not_configured"
    assert not result["available"]


@pytest.mark.parametrize("status,returncode,metadata,expected", [
    ("finished", 0, {"id": IMAGE_ID, "os": "linux", "repo_digests": [IMAGE]}, True),
    ("finished", 0, {"id": IMAGE_ID, "os": "windows", "repo_digests": [IMAGE]}, False),
    ("finished", 0, {"id": IMAGE_ID, "os": "linux", "repo_digests": []}, False),
    ("finished", 0, {}, False), ("timeout", None, {}, False), ("finished", 1, {}, False),
])
def test_preflight_inspects_exact_digest_without_pull(monkeypatch, status, returncode, metadata, expected):
    monkeypatch.setattr(sandbox.shutil, "which", lambda _: "docker")
    calls = []
    def execute(command, cwd, timeout, maximum, cancel):
        calls.append(command)
        assert timeout == 2 and maximum == 16384
        return {"status": status, "returncode": returncode, "output": json.dumps(metadata)}
    monkeypatch.setattr("mizan.tools.runner.run_process", execute)
    result = sandbox.docker_preflight(IMAGE, timeout=2)
    assert result["available"] is expected
    assert result["runtime_validated"] is False
    assert calls[0][-1] == IMAGE and calls[0][3:5] == ["image", "inspect"]


def test_runner_consumes_preflight_budget_and_keeps_cleanup_evidence(tmp_path, monkeypatch):
    from mizan.tools import runner
    seen = []
    monkeypatch.setattr(runner, "docker_preflight", lambda image, **kwargs: {"available": True, "image_id": IMAGE_ID})
    monkeypatch.setattr(runner, "run_process", lambda *args: {"status": "cancelled", "returncode": -1, "output": ""})
    monkeypatch.setattr(runner, "cleanup_container", lambda name, path: seen.append((name, path)) or {"confirmed": True})
    budget = Budget(30, 10, threading.Event())
    tested = Runner(RunConfig(runner="docker", docker_image=IMAGE), budget, None)
    result = tested.run(tmp_path, "tests")
    assert budget.calls == 2 and len(seen) == 1
    assert result["docker_image_id"] == IMAGE_ID and result["docker_image"] == IMAGE
    assert result["container_cleanup"]["confirmed"]


def test_runner_cleans_up_even_when_launch_raises(tmp_path, monkeypatch):
    from mizan.tools import runner
    seen = []
    monkeypatch.setattr(runner, "docker_preflight", lambda *a, **k: {"available": True, "image_id": IMAGE_ID})
    def fail(*args):
        raise OSError("launch failure")
    monkeypatch.setattr(runner, "run_process", fail)
    monkeypatch.setattr(runner, "cleanup_container", lambda *a: seen.append(a) or {"confirmed": True})
    tested = Runner(RunConfig(runner="docker", docker_image=IMAGE), Budget(30, 10, threading.Event()), None)
    with pytest.raises(OSError, match="launch failure"):
        tested.run(tmp_path, "tests")
    assert len(seen) == 1


def test_runner_marks_failed_cleanup_and_identifies_owned_container(tmp_path, monkeypatch):
    from mizan.tools import runner
    monkeypatch.setattr(runner, "docker_preflight", lambda *a, **k: {"available": True, "image_id": IMAGE_ID})
    monkeypatch.setattr(runner, "run_process", lambda *a: {"status": "finished", "returncode": 0, "output": ""})
    monkeypatch.setattr(runner, "cleanup_container", lambda *a: {"confirmed": False})
    tested = Runner(RunConfig(runner="docker", docker_image=IMAGE), Budget(30, 10, threading.Event()), None)
    result = tested.run(tmp_path, "tests")
    assert result["status"] == "cleanup_failed" and result["execution_status"] == "finished"
    assert result["container_name"].startswith("mizan-") and len(result["container_name"]) == 38
    def fail(*args):
        raise OSError("launch failure")
    monkeypatch.setattr(runner, "run_process", fail)
    with pytest.raises(SandboxUnavailable, match=r"owned container mizan-[0-9a-f]{32}"):
        tested.run(tmp_path, "tests")


@pytest.mark.parametrize("remaining,expected", [("", True), ("container-id", False)])
def test_cleanup_confirms_absence_after_auto_remove(tmp_path, monkeypatch, remaining, expected):
    calls = []
    def execute(command, cwd, timeout, maximum, cancel):
        calls.append(command)
        assert timeout <= 5 and not cancel.is_set()
        return {"status": "finished", "returncode": 1 if "rm" in command else 0,
                "output": "already removed" if "rm" in command else remaining}
    monkeypatch.setattr("mizan.tools.runner.run_process", execute)
    result = sandbox.cleanup_container(NAME, tmp_path)
    assert result["confirmed"] is expected
    assert len(calls) == 2 and f"name=^/{NAME}$" in calls[1]


def test_unavailable_sandbox_does_not_execute_repository(monkeypatch):
    from mizan.tools import runner
    monkeypatch.setattr(runner, "docker_preflight", lambda *a, **k: {"available": False, "message": "Docker unavailable"})
    monkeypatch.setattr(runner, "run_process", lambda *a: pytest.fail("No host fallback"))
    with pytest.raises(SandboxUnavailable, match="unavailable"):
        Runner(RunConfig(runner="docker", docker_image=IMAGE), Budget(30, 10, threading.Event()), None)


def test_process_launcher_does_not_inherit_host_secrets(tmp_path, monkeypatch):
    from mizan.tools.runner import run_process
    monkeypatch.setenv("MIZAN_API_KEY", "test-marker-not-a-real-key")
    monkeypatch.setenv("DOCKER_HOST", "tcp://example.invalid:2375")
    result = run_process([sys.executable, "-I", "-c",
                          "import os; assert 'MIZAN_API_KEY' not in os.environ; assert 'DOCKER_HOST' not in os.environ; print('ENV_CLEAN')"],
                         tmp_path, 10, 1024, threading.Event())
    assert result["status"] == "finished" and result["returncode"] == 0
    assert result["output"].strip() == "ENV_CLEAN"
