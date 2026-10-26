"""Execute bounded isolation checks only against an explicitly selected local image.

Exit 0 = checks passed, 1 = checks failed, 2 = Docker/image unavailable (not a pass).
No images, dependencies, models, or network resources are downloaded.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import sys
import tempfile
import threading
import uuid

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from mizan.tools.runner import run_process
from mizan.tools.sandbox import docker_preflight, docker_command, cleanup_container


PROBE = r'''
import json, os, pathlib, socket
checks = {}
checks["non_root"] = os.getuid() == 65534
checks["network_namespace"] = set(os.listdir("/sys/class/net")) == {"lo"}
try:
    socket.create_connection(("1.1.1.1", 53), timeout=1).close()
    checks["outbound_blocked"] = False
except OSError:
    checks["outbound_blocked"] = True
checks["host_secret_not_inherited"] = "MIZAN_SANDBOX_HOST_SECRET" not in os.environ
checks["daemon_socket_absent"] = not any(pathlib.Path(p).exists() for p in ["/var/run/docker.sock", "/run/docker.sock"])
checks["root_readonly"] = bool(os.statvfs("/").f_flag & os.ST_RDONLY)
checks["workspace_readonly"] = bool(os.statvfs("/workspace").f_flag & os.ST_RDONLY)
try:
    pathlib.Path("/workspace/should-not-exist").write_text("bad")
    checks["workspace_write_denied"] = False
except OSError:
    checks["workspace_write_denied"] = True
temp = os.statvfs("/tmp")
checks["temporary_disk_bounded"] = temp.f_blocks * temp.f_frsize <= 64 * 1024 * 1024
status = pathlib.Path("/proc/self/status").read_text()
checks["no_new_privileges"] = "NoNewPrivs:\t1" in status
checks["capabilities_removed"] = "CapEff:\t0000000000000000" in status
cgroup = pathlib.Path("/sys/fs/cgroup")
if (cgroup / "cgroup.controllers").exists():
    memory = int((cgroup / "memory.max").read_text())
    pids = int((cgroup / "pids.max").read_text())
    quota, period = map(int, (cgroup / "cpu.max").read_text().split())
else:
    memory = int((cgroup / "memory/memory.limit_in_bytes").read_text())
    pids = int((cgroup / "pids/pids.max").read_text())
    quota = int((cgroup / "cpu/cpu.cfs_quota_us").read_text())
    period = int((cgroup / "cpu/cpu.cfs_period_us").read_text())
checks["memory_bounded"] = 0 < memory <= 512 * 1024 * 1024
checks["pids_bounded"] = 0 < pids <= 64
checks["cpu_bounded"] = 0 < quota / period <= 1
print(json.dumps(checks), flush=True)
raise SystemExit(0 if all(checks.values()) else 1)
'''
CHILD = "import subprocess,sys,time; subprocess.Popen([sys.executable,'-c','import time;time.sleep(60)']); print('CHILD_STARTED',flush=True); time.sleep(60)"


def run_check(workspace: Path, image: str, code: str, timeout: float,
              cancel: threading.Event | None = None) -> dict:
    name = "mizan-" + uuid.uuid4().hex
    result = {}
    try:
        result = run_process(docker_command(workspace, image, name, ["-c", code]),
                             workspace, timeout, 16384, cancel or threading.Event())
    except Exception as error:
        result = {"status": "error", "output": str(error), "returncode": None}
    finally:
        result["cleanup"] = cleanup_container(name, workspace)
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--image", default="", help="Existing reviewed Linux Python image, repository@sha256:<digest>")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    preflight = docker_preflight(args.image)
    report = {"created_at": datetime.now(timezone.utc).isoformat(), "status": "UNAVAILABLE",
              "preflight": preflight, "checks": {}, "runtime_validated": False,
              "scope": "Finite acceptance probes on this host/image; not a proof against all escapes."}
    if preflight["available"]:
        old_sentinel = os.environ.get("MIZAN_SANDBOX_HOST_SECRET")
        os.environ["MIZAN_SANDBOX_HOST_SECRET"] = "acceptance-marker-not-a-real-secret"
        try:
            with tempfile.TemporaryDirectory(prefix="mizan-sandbox-") as temporary:
                workspace = Path(temporary)
                workspace.chmod(0o755)  # The unprivileged container user must be able to read its fixture.
                (workspace / "marker.txt").write_text("isolated checkout", encoding="utf-8")
                probe = run_check(workspace, args.image, PROBE, 15)
                report["processes"] = {"isolation_probe": probe}
                try:
                    checks = json.loads(probe["output"])
                    if not isinstance(checks, dict) or not checks or not all(isinstance(value, bool) for value in checks.values()):
                        raise ValueError("Unexpected check result")
                    report["checks"].update(checks)
                except (ValueError, KeyError):
                    report["checks"]["probe_output_valid"] = False
                report["checks"]["probe_finished"] = probe["status"] == "finished" and probe["returncode"] == 0
                report["checks"]["probe_cleanup"] = probe["cleanup"]["confirmed"]
                timed = run_check(workspace, args.image, CHILD, 5)
                report["processes"]["timeout"] = timed
                report["checks"]["timeout_descendants_removed"] = (
                    timed["status"] == "timeout" and "CHILD_STARTED" in timed["output"] and timed["cleanup"]["confirmed"])
                cancel = threading.Event()
                timer = threading.Timer(5, cancel.set)
                timer.start()
                try:
                    cancelled = run_check(workspace, args.image, CHILD, 12, cancel)
                finally:
                    timer.cancel()
                report["processes"]["cancellation"] = cancelled
                report["checks"]["cancel_descendants_removed"] = (
                    cancelled["status"] == "cancelled" and "CHILD_STARTED" in cancelled["output"] and cancelled["cleanup"]["confirmed"])
                report["runtime_validated"] = all(report["checks"].values())
                report["status"] = "PASSED" if report["runtime_validated"] else "FAILED"
        finally:
            if old_sentinel is None:
                os.environ.pop("MIZAN_SANDBOX_HOST_SECRET", None)
            else:
                os.environ["MIZAN_SANDBOX_HOST_SECRET"] = old_sentinel
    output = json.dumps(report, ensure_ascii=False, indent=2)
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(output + "\n", encoding="utf-8")
    print(output)
    return {"PASSED": 0, "FAILED": 1, "UNAVAILABLE": 2}[report["status"]]


if __name__ == "__main__":
    raise SystemExit(main())
