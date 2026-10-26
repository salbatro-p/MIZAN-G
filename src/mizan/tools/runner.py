"""Bounded processes; host execution is reserved for exact audited fixtures."""
from __future__ import annotations

import os
import json
from pathlib import Path
import signal
import subprocess
import sys
import threading
import time
import uuid

from mizan.core.budget import Budget
from mizan.core.models import RunConfig
from mizan.inference.fixtures import validate_trusted_workspace
from .paths import repository_files
from .sandbox import docker_command, docker_preflight, cleanup_container


class SandboxUnavailable(RuntimeError):
    pass


class _WindowsJob:
    """Start suspended, join a kill-on-close job, then resume without a child race."""
    def __init__(self):
        import ctypes
        from ctypes import wintypes
        self.ctypes = ctypes
        self.kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        self.kernel.CreateJobObjectW.restype = wintypes.HANDLE
        self.kernel.CreateJobObjectW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR]
        self.kernel.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
        self.kernel.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
        self.kernel.CloseHandle.argtypes = [wintypes.HANDLE]
        class Basic(ctypes.Structure):
            _fields_ = [("PerProcessUserTimeLimit", ctypes.c_int64), ("PerJobUserTimeLimit", ctypes.c_int64),
                        ("LimitFlags", wintypes.DWORD), ("MinimumWorkingSetSize", ctypes.c_size_t),
                        ("MaximumWorkingSetSize", ctypes.c_size_t), ("ActiveProcessLimit", wintypes.DWORD),
                        ("Affinity", ctypes.c_size_t), ("PriorityClass", wintypes.DWORD), ("SchedulingClass", wintypes.DWORD)]
        class IO(ctypes.Structure):
            _fields_ = [(name, ctypes.c_uint64) for name in ("ReadOperationCount", "WriteOperationCount", "OtherOperationCount", "ReadTransferCount", "WriteTransferCount", "OtherTransferCount")]
        class Extended(ctypes.Structure):
            _fields_ = [("BasicLimitInformation", Basic), ("IoInfo", IO), ("ProcessMemoryLimit", ctypes.c_size_t),
                        ("JobMemoryLimit", ctypes.c_size_t), ("PeakProcessMemoryUsed", ctypes.c_size_t), ("PeakJobMemoryUsed", ctypes.c_size_t)]
        self.handle = self.kernel.CreateJobObjectW(None, None)
        if not self.handle:
            raise OSError(ctypes.get_last_error(), "CreateJobObject failed")
        info = Extended()
        info.BasicLimitInformation.LimitFlags = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        if not self.kernel.SetInformationJobObject(self.handle, 9, ctypes.byref(info), ctypes.sizeof(info)):
            self.close()
            raise OSError(ctypes.get_last_error(), "Cannot configure process tree containment")

    def assign_and_resume(self, process):
        from ctypes import wintypes
        if not self.kernel.AssignProcessToJobObject(self.handle, wintypes.HANDLE(int(process._handle))):
            process.kill()
            raise OSError(self.ctypes.get_last_error(), "Cannot contain child processes; execution refused")
        native = self.ctypes.WinDLL("ntdll")
        native.NtResumeProcess.argtypes = [wintypes.HANDLE]
        native.NtResumeProcess.restype = wintypes.LONG
        if native.NtResumeProcess(wintypes.HANDLE(int(process._handle))) != 0:
            self.close()
            raise OSError("Cannot resume contained child process")

    def close(self):
        if self.handle:
            self.kernel.CloseHandle(self.handle)
            self.handle = None


def terminate_tree(process: subprocess.Popen) -> None:
    if os.name == "nt":
        job = getattr(process, "_mizan_job", None)
        if job:
            job.close()
        elif process.poll() is None:
            process.kill()
    else:
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
    try:
        process.wait(timeout=5)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait(timeout=5)


def run_process(command: list[str], cwd: Path, timeout: float, max_output_bytes: int,
                cancel: threading.Event) -> dict:
    """Internal argv-only primitive. Never expose command selection to the API."""
    started = time.monotonic()
    env = {key: value for key, value in os.environ.items() if key.upper() in {"PATH", "SYSTEMROOT", "WINDIR", "TEMP", "TMP"}}
    env.update({"PYTHONUTF8": "1", "PYTHONDONTWRITEBYTECODE": "1"})
    job = _WindowsJob() if os.name == "nt" else None
    kwargs = {"start_new_session": True} if os.name != "nt" else {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP | 0x4}
    try:
        process = subprocess.Popen(command, cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                   stdin=subprocess.DEVNULL, env=env, **kwargs)
        if job:
            process._mizan_job = job
            job.assign_and_resume(process)
    except BaseException:
        if job:
            job.close()
        raise
    captured = bytearray()
    exceeded = threading.Event()

    def drain() -> None:
        assert process.stdout is not None
        while True:
            # read() may wait to fill 4096 bytes while the child keeps the pipe
            # open. read1() returns currently available data so limits are prompt.
            chunk = process.stdout.read1(4096)
            if not chunk:
                return
            available = max(0, max_output_bytes - len(captured))
            captured.extend(chunk[:available])
            if len(chunk) > available:
                exceeded.set()

    reader = threading.Thread(target=drain, daemon=True)
    reader.start()
    status = "finished"
    try:
        while process.poll() is None:
            if cancel.is_set():
                status = "cancelled"
            elif exceeded.is_set():
                status = "output_limit"
            elif time.monotonic() - started >= timeout:
                status = "timeout"
            if status != "finished":
                terminate_tree(process)
                break
            time.sleep(0.01)
        # A parent can exit while its children still hold the pipe. Close the job/group first.
        terminate_tree(process)
        reader.join(timeout=2)
        if exceeded.is_set() and status == "finished":
            status = "output_limit"
        return {"status": status, "returncode": process.returncode, "output": captured.decode("utf-8", errors="replace"),
                "output_truncated": exceeded.is_set(), "duration_seconds": round(time.monotonic() - started, 4)}
    finally:
        terminate_tree(process)
        if process.stdout is not None:
            process.stdout.close()


def attach_test_report(result: dict, token: str) -> dict:
    """Separate this invocation's final structured record from ordinary logs."""
    prefix = "MIZAN_TEST_REPORT_" + token + "="
    lines = result.get("output", "").splitlines(keepends=True)
    records = [line for line in lines if line.startswith(prefix)]
    if len(records) == 1:
        try:
            result["test_report"] = json.loads(records[0][len(prefix):])
            result["output"] = "".join(line for line in lines if not line.startswith(prefix))
        except ValueError:
            result["report_error"] = "Invalid unittest completion record"
    else:
        result["report_error"] = "Missing or duplicate unittest completion record"
    return result


def run_unittest(workspace: Path, suite: str, timeout: float, max_output_bytes: int,
                 cancel: threading.Event) -> dict:
    """Internal primitive for trusted QA inputs; production uses TestRunner's guard."""
    if suite not in {"tests", "fixed_tests"}:
        raise ValueError("Unsupported suite")
    token = uuid.uuid4().hex
    harness = Path(__file__).with_name("unittest_harness.py").resolve(strict=True)
    result = run_process([sys.executable, "-I", "-B", str(harness), "--suite", suite, "--record-token", token],
                         workspace, timeout, max_output_bytes, cancel)
    return attach_test_report(result, token)


class TestRunner:
    def __init__(self, config: RunConfig, budget: Budget, fixture: str | None):
        self.config = config
        self.budget = budget
        self.fixture = fixture
        if config.runner == "trusted_fixture" and (config.provider != "simulation" or fixture is None):
            raise SandboxUnavailable("Host execution is permitted only for exact audited SIMULATION fixtures. Use an isolated Docker runner for repository or model code.")
        if config.runner == "docker":
            self.preflight = docker_preflight(config.docker_image, timeout=budget.consume(min(5, config.tool_timeout_seconds)), cancel=budget.cancel)
            if not self.preflight["available"]:
                raise SandboxUnavailable(self.preflight["message"])

    def run(self, workspace: Path, suite: str, *, generated_test: str | None = None) -> dict:
        if suite not in {"tests", "fixed_tests"}:
            raise ValueError("Unsupported suite")
        timeout = self.budget.consume(self.config.tool_timeout_seconds)
        if self.config.runner == "trusted_fixture":
            validate_trusted_workspace(repository_files(workspace), self.fixture, generated_test=generated_test)
            result = run_unittest(workspace, suite, timeout, self.config.max_output_bytes, self.budget.cancel)
            result["isolation"] = "TRUSTED_FIXTURE_HOST_ONLY_NOT_A_SANDBOX"
            return result
        name = "mizan-" + uuid.uuid4().hex
        token = uuid.uuid4().hex
        command = docker_command(workspace, self.config.docker_image, name,
                                 ["/mizan-harness.py", "--suite", suite, "--record-token", token], use_test_harness=True)
        result = None
        try:
            result = run_process(command, workspace, timeout, self.config.max_output_bytes, self.budget.cancel)
            attach_test_report(result, token)
            result["isolation"] = "DOCKER_RESTRICTED_RUNTIME_NOT_CERTIFIED"
            result["docker_image"] = self.config.docker_image
            result["docker_image_id"] = self.preflight["image_id"]
            result["container_name"] = name
            return result
        finally:
            cleanup = cleanup_container(name, workspace)
            if result is not None:
                result["container_cleanup"] = cleanup
                if not cleanup.get("confirmed"):
                    result["execution_status"] = result["status"]
                    result["status"] = "cleanup_failed"
            elif not cleanup.get("confirmed"):
                raise SandboxUnavailable(f"Container cleanup was not confirmed after process launch failure; stop and inspect owned container {name}")
