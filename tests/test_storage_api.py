import time

import pytest
from fastapi.testclient import TestClient

from mizan.api.app import create_app, export_rows
from mizan.core import RunConfig
from mizan.service import RunService, fixtures, TERMINAL
from mizan.storage import RunStore


def test_idempotent_create_snapshot_order_and_recovery(tmp_path):
    store = RunStore(tmp_path)
    config = RunConfig().model_dump()
    record, created = store.create("repo", "issue", config, "same-key")
    again, created_again = store.create("repo", "issue", config, "same-key")
    assert created and not created_again and record["id"] == again["id"]
    with pytest.raises(ValueError):
        store.create("other", "issue", config, "same-key")
    config["policy"] = "off"
    assert store.get(record["id"])["config"]["policy"] == "selective"
    store.append(record["id"], "phase", {"stage": "testing"})
    store.append(record["id"], "phase", {"stage": "saving"})
    events = store.events(record["id"])
    assert [event["seq"] for event in events] == sorted(set(event["seq"] for event in events))
    assert store.events(record["id"], events[-2]["seq"]) == events[-1:]
    store.update(record["id"], "running")
    service = RunService(tmp_path)
    try:
        assert service.store.get(record["id"])["status"] == "error"
        assert service.store.events(record["id"])[-1]["type"] == "interrupted"
        with pytest.raises(RuntimeError, match="Another MIZAN"):
            RunService(tmp_path)
    finally:
        service.close()


def test_api_to_engine_export_refresh_and_idempotency(tmp_path):
    app = create_app(tmp_path)
    with TestClient(app) as client:
        fixture = client.get("/api/fixtures").json()[0]
        config = client.get("/api/config").json()
        body = {"repo": fixture["path"], "issue": fixture["issue"], "config": config, "request_id": "browser-start"}
        first = client.post("/api/runs", json=body)
        assert first.status_code == 202
        run_id = first.json()["id"]
        assert client.post("/api/runs", json=body).json()["id"] == run_id
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline:
            record = client.get(f"/api/runs/{run_id}").json()
            if record["status"] in TERMINAL:
                break
            time.sleep(.1)
        assert record["status"] == "completed", record
        assert record["mode"] == "SIMULATION"
        assert len(client.get("/api/runs").json()) == 1
        assert client.get(f"/api/runs/{run_id}/patch").text.startswith("--- a/")
        exported = client.get(f"/api/runs/{run_id}/export").json()
        assert exported["run"]["summary"]["selected_candidate"] == "candidate-01"
        assert exported["events"]
        assert client.post(f"/api/runs/{run_id}/cancel").json()["status"] == "completed"
        assert client.get(f"/api/compare?left={run_id}&right={run_id}").json()["left"]["id"] == run_id
        assert "SIMULATION" in client.get("/api/experiments/export?format=csv").text
    # A backend restart reconstructs the same completed record without rerunning.
    with TestClient(create_app(tmp_path)) as client:
        assert client.get(f"/api/runs/{run_id}").json()["status"] == "completed"
        assert client.get(f"/api/runs/{run_id}/events").json() == exported["events"]


def test_local_api_validation_and_origin_boundary(tmp_path):
    with TestClient(create_app(tmp_path)) as client:
        assert client.get("/api/runs/missing").status_code == 404
        assert client.get("/api/runs/missing/patch").status_code == 400
        assert client.post("/api/runs", json={"command": "whoami"}).status_code == 422
        assert client.post("/api/runs", json={}, headers={"Origin": "https://evil.example"}).status_code == 403
        assert client.get("/api/health", headers={"Host": "evil.example"}).status_code == 400
        config = RunConfig().model_dump()
        assert client.post("/api/provider/probe", json=config).json()["mode"] == "SIMULATION"
        assert client.get("/api/health").json()["real_provider"]["available"] is False
        config.update(provider="real", endpoint="", model="")
        assert client.post("/api/provider/probe", json=config).json()["available"] is False


def test_csv_formula_neutralized():
    record = {"id": "id", "mode": "REAL", "status": "error", "summary": None,
              "config": {"policy": "off", "model": "=1+1", "total_seconds": 90}}
    assert export_rows([record])[0]["model"] == "'=1+1"


def test_cancel_queued_and_running_preserves_records(tmp_path, monkeypatch):
    def slow_engine(repo, issue, config, artifact_dir, emit, cancel):
        cancel.wait(5)
        return {"status": "cancelled", "mode": "SIMULATION"}
    monkeypatch.setattr("mizan.service.run_engine", slow_engine)
    service = RunService(tmp_path)
    try:
        fixture = fixtures()[0]
        first = service.start(fixture["path"], fixture["issue"], RunConfig())
        second = service.start(fixture["path"], fixture["issue"], RunConfig())
        service.cancel(second["id"])
        service.cancel(second["id"])
        service.cancel(first["id"])
    finally:
        service.close()
    assert service.store.get(first["id"])["status"] == "cancelled"
    assert service.store.get(second["id"])["status"] == "cancelled"
    assert len([e for e in service.store.events(second["id"]) if e["type"] == "cancellation_requested"]) == 1
