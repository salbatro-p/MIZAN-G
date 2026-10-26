"""Portable SIMULATION check with parent-process socket connections disabled."""
import json
from pathlib import Path
import socket
import sys
import tempfile
import threading

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))


def deny_network(*args, **kwargs):
    raise RuntimeError("Network disabled by offline smoke check")


socket.create_connection = deny_network
socket.socket.connect = deny_network
from mizan.core import RunConfig, run_engine
from mizan.inference.fixtures import FIXTURES

with tempfile.TemporaryDirectory(prefix="mizan-offline-") as temporary:
    summary = run_engine(ROOT / "examples/zero_none", FIXTURES["zero_none"]["issue"],
                         RunConfig(max_candidates=1), Path(temporary), lambda *_: None, threading.Event())
    assert summary["status"] == "completed", summary
    assert summary["mode"] == "SIMULATION"
    assert summary["verification"]["qualified"]
    assert summary["selected_candidate"] == "candidate-01"
    print(json.dumps({"status": "passed", "mode": "SIMULATION", "source_root": str(ROOT),
                      "source_sha256": summary["provenance"]["source_sha256"],
                      "executed_checks": len(summary["checks"]),
                      "parent_socket_guard": True, "docker_network_isolation_tested": False,
                      "clean_dependency_install_tested": False}, indent=2))
