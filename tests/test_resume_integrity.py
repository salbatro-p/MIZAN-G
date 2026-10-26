"""Regression checks for queue snapshots, durable cancellation, and linked retries."""
import json
import shutil
import threading
import time

import pytest
from fastapi.testclient import TestClient

from mizan.api.app import create_app
from mizan.core import RunConfig
from mizan.service import RunService, TERMINAL, fixtures
from mizan.storage import RunStore


def wait_terminal(service, run_id):
    deadline = time.monotonic() + 15
    while time.monotonic() < deadline:
        record = service.store.get(run_id)
        if record["status"] in TERMINAL:
            return record
        time.sleep(.02)
    pytest.fail("Run did not terminate")


def test_queue_freezes_source_and_retry_takes_new_snapshot(tmp_path, monkeypatch):
    source = tmp_path / "repo"
    shutil.copytree(fixtures()[0]["path"], source)
    original = (source / "settings.py").read_text()
    entered, release = threading.Event(), threading.Event()
    observed = []

    def engine(repo, issue, config, artifacts, emit, cancel):
        if not observed:
            entered.set()
            assert release.wait(5)
        observed.append((repo / "settings.py").read_text())
        return {"status": "completed", "mode": "SIMULATION"}

    monkeypatch.setattr("mizan.service.run_engine", engine)
    service = RunService(tmp_path / "data")
    try:
        first = service.start(str(source), "fixture", RunConfig())
        assert entered.wait(5)
        queued = service.start(str(source), "fixture", RunConfig(), "queued-key")
        assert service.store.get(queued["id"])["started_at"] is None
        (source / "settings.py").write_text(original + "\n# edited while waiting\n")
        assert service.start(str(source), "fixture", RunConfig(), "queued-key")["id"] == queued["id"]
        release.set()
        wait_terminal(service, first["id"])
        finished = wait_terminal(service, queued["id"])
        assert observed == [original, original]
        assert finished["started_at"] is not None
        retry = service.retry(queued["id"], "retry-key")
        assert service.retry(queued["id"], "retry-key")["id"] == retry["id"]
        final = wait_terminal(service, retry["id"])
        assert final["parent_id"] == queued["id"]
        assert observed[-1].endswith("# edited while waiting\n")
        assert len(service.store.list()) == 3
    finally:
        release.set()
        service.close()


def test_cancelled_queue_exports_and_tampered_snapshot_rejected(tmp_path, monkeypatch):
    entered, release = threading.Event(), threading.Event()
    calls = []

    def engine(repo, issue, config, artifacts, emit, cancel):
        calls.append(str(repo))
        entered.set()
        assert release.wait(5)
        return {"status": "completed"}

    monkeypatch.setattr("mizan.service.run_engine", engine)
    service = RunService(tmp_path)
    fixture = fixtures()[0]
    try:
        first = service.start(fixture["path"], fixture["issue"], RunConfig())
        assert entered.wait(5)
        cancelled = service.start(fixture["path"], fixture["issue"], RunConfig())
        tampered = service.start(fixture["path"], fixture["issue"], RunConfig())
        service.cancel(cancelled["id"])
        path = tmp_path / "inputs" / tampered["id"] / "settings.py"
        path.write_text(path.read_text() + "\n# changed\n")
        release.set()
        assert wait_terminal(service, cancelled["id"])["status"] == "cancelled"
        failed = wait_terminal(service, tampered["id"])
        assert failed["status"] == "error" and "snapshot changed" in failed["error"]
    finally:
        release.set()
        service.close()
    assert len(calls) == 1
    exported = json.loads((service.store.artifact_dir(cancelled["id"]) / "run.json").read_text())
    assert exported["status"] == "cancelled" and exported["started_at"] is None
    assert not service.cancel_flags
    with pytest.raises(RuntimeError, match="closed"):
        service.start(fixture["path"], fixture["issue"], RunConfig())


def test_failed_initialization_releases_service_lease(tmp_path, monkeypatch):
    def fail(self):
        raise RuntimeError("test recovery error")
    with monkeypatch.context() as patch:
        patch.setattr(RunStore, "recover_interrupted", fail)
        with pytest.raises(RuntimeError, match="test recovery error"):
            RunService(tmp_path)
    service = RunService(tmp_path)
    service.close()


def test_probe_identity_and_issue_length_boundaries(tmp_path, monkeypatch):
    monkeypatch.setattr("mizan.api.app.invoke_real", lambda *args: {"status": "ready", "mode": "REAL", "model": "stub"})
    with TestClient(create_app(tmp_path)) as client:
        config = RunConfig(provider="real", model="stub", endpoint="http://localhost:9000/v1/").model_dump()
        probe = client.post("/api/provider/probe", json=config).json()
        assert probe["endpoint"] == "http://localhost:9000/v1"
        assert client.get("/api/health").json()["real_provider"] == probe
        fixture = fixtures()[0]
        assert client.post("/api/runs", json={"repo": fixture["path"], "issue": "x" * 16001}).status_code == 422
        assert client.post("/api/runs", json={"repo": fixture["path"], "issue": "   "}).status_code == 400
        sandbox = client.post("/api/sandbox/probe", json=RunConfig().model_dump()).json()
        assert sandbox["available"] is False
        assert sandbox["runtime_validated"] is False
