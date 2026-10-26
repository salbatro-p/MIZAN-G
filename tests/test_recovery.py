"""Recovery of interrupted evidence and deterministic SQLite resource release."""
import gc
import json
import sqlite3
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from mizan.api.app import create_app
from mizan.core import RunConfig
from mizan.service import RunService
from mizan.storage import RunStore


def pending_record(root: Path):
    store = RunStore(root)
    run, _ = store.create("original-repository", "repair this issue", RunConfig().model_dump(), "recovery-test")
    store.append(run["id"], "running", {})
    store.update(run["id"], "running")
    return store, run, store.artifact_dir(run["id"])


def checkpoint(run):
    return {"status": "running", "mode": run["mode"], "config": run["config"], "selected_candidate": None,
            "diff": "", "checks": [], "candidates": [], "requirements": [], "verification": {},
            "limitations": [], "duration_seconds": 0.2, "tool_calls": 1}


def test_actual_process_exit_restores_checkpoint_api_exports_and_second_restart(tmp_path, monkeypatch):
    # Terminate after the first candidate checkpoint, without service or engine finalizers.
    code = textwrap.dedent("""
        import json, os, sys, threading
        from pathlib import Path
        from mizan.core import RunConfig, run_engine
        from mizan.service import fixtures
        from mizan.storage import RunStore
        from mizan.tools.paths import repository_files, snapshot_hash
        root = Path(sys.argv[1])
        store = RunStore(root)
        fixture = fixtures()[0]
        config = RunConfig()
        record, _ = store.create(fixture['path'], fixture['issue'], config.model_dump(), 'crash-test')
        store.update(record['id'], 'running')
        store.append(record['id'], 'running', {})
        (root / 'runid.txt').write_text(record['id'])
        output = store.artifact_dir(record['id'])
        (output / 'input.json').write_text(json.dumps({'repository_hash': snapshot_hash(repository_files(Path(fixture['path']))),
                                                     'source': fixture['path'], 'run_id': record['id']}))
        def emit(kind, data):
            if kind == 'phase' and data.get('candidate') == 'candidate-02':
                os._exit(23)
            store.append(record['id'], kind, data)
        run_engine(Path(fixture['path']), fixture['issue'], config, store.artifact_dir(record['id']), emit, threading.Event())
        raise RuntimeError('Crash checkpoint was not reached')
    """)
    result = subprocess.run([sys.executable, "-c", code, str(tmp_path)], capture_output=True, text=True, timeout=30)
    assert result.returncode == 23, result.stdout + result.stderr
    run_id = (tmp_path / "runid.txt").read_text()
    folder = tmp_path / "runs" / run_id
    original_patch = (folder / "patch.diff").read_bytes()
    saved = json.loads((folder / "summary.json").read_text())
    assert saved["status"] == "running" and saved["selected_candidate"] == "candidate-01"
    assert original_patch

    def no_rerun(*args, **kwargs):
        raise AssertionError("Recovery must not execute the engine")
    monkeypatch.setattr("mizan.service.run_engine", no_rerun)
    with TestClient(create_app(tmp_path)) as client:
        record = client.get(f"/api/runs/{run_id}").json()
        summary = record["summary"]
        assert record["status"] == summary["status"] == "error"
        assert summary["selected_candidate"] == "candidate-01"
        assert summary["checks"] == saved["checks"]
        recovery = summary["recovery"]
        assert recovery["interrupted"] is True and recovery["partial"] is True
        assert recovery["checkpoint"] == "loaded" and recovery["checkpoint_status"] == "running"
        assert recovery["export_pending"] is False and recovery["patch_synchronized"] is True
        assert recovery["identity"]["repository"] == "matched_input_metadata"
        assert recovery["identity"]["issue"] == "matched_recorded_requirement"
        exported = client.get(f"/api/runs/{run_id}/export").json()
        assert exported["run"] == record
        assert json.loads((folder / "run.json").read_text()) == record
        assert json.loads((folder / "summary.json").read_text()) == summary
        assert json.loads((folder / "events.json").read_text()) == exported["events"]
        assert client.get(f"/api/runs/{run_id}/patch").text == original_patch.decode()
        assert len([event for event in exported["events"] if event["type"] == "interrupted"]) == 1
    with TestClient(create_app(tmp_path)) as client:
        assert client.get(f"/api/runs/{run_id}/export").json() == exported
    assert (folder / "patch.diff").read_bytes() == original_patch


@pytest.mark.parametrize("kind", ["malformed", "oversized", "wrong_config", "duplicate_keys", "nonfinite", "selected_missing"])
def test_invalid_checkpoint_is_preserved_and_reported(tmp_path, monkeypatch, kind):
    store, run, folder = pending_record(tmp_path)
    value = checkpoint(run)
    if kind == "malformed":
        raw = b"not valid JSON"
    elif kind == "oversized":
        monkeypatch.setattr("mizan.storage.store.MAX_CHECKPOINT_BYTES", 128)
        raw = b"x" * 129
    elif kind == "wrong_config":
        value["config"] = {**value["config"], "policy": "off"}
        raw = json.dumps(value).encode()
    elif kind == "duplicate_keys":
        raw = b'{"status":"running","status":"completed"}'
    elif kind == "nonfinite":
        value["duration_seconds"] = float("nan")
        raw = json.dumps(value).encode()
    else:
        value.update(selected_candidate="candidate-01", diff="unconfirmed patch")
        raw = json.dumps(value).encode()
    (folder / "summary.json").write_bytes(raw)
    (folder / "patch.diff").write_text("partial original patch")
    service = RunService(tmp_path)
    service.close()
    record = store.get(run["id"])
    recovery = record["summary"]["recovery"]
    assert record["status"] == "error" and record["summary"]["selected_candidate"] is None
    assert recovery["checkpoint"].startswith("rejected:") and recovery["export_pending"] is False
    assert (folder / recovery["preserved_as"]).read_bytes() == raw
    assert (folder / recovery["preserved_patches"][0]).read_text() == "partial original patch"
    assert (folder / "patch.diff").read_text() == record["summary"]["diff"] == ""
    assert json.loads((folder / "run.json").read_text()) == record
    assert "rejected:" in store.events(run["id"])[-1]["data"]["checkpoint"]


def test_missing_checkpoint_recovers_queued_record_without_claiming_evidence(tmp_path):
    store = RunStore(tmp_path)
    run, _ = store.create("repo", "issue", RunConfig().model_dump(), "queued-only")
    service = RunService(tmp_path)
    service.close()
    result = store.get(run["id"])
    assert result["summary"]["recovery"]["checkpoint"] == "missing"
    assert result["summary"]["checks"] == [] and result["status"] == "error"
    assert (store.artifact_dir(run["id"]) / "events.json").is_file()


def test_recovery_export_failure_is_explicit_and_retried_without_duplicate_event(tmp_path, monkeypatch):
    store, run, folder = pending_record(tmp_path)
    (folder / "summary.json").write_text(json.dumps(checkpoint(run)))
    (folder / "patch.diff").write_bytes(b"displaced patch must survive export failure")
    real_write = RunService._write_json
    def fail_last(path, value):
        if path.name == "events.json":
            raise OSError("simulated disk interruption")
        real_write(path, value)
    with monkeypatch.context() as patch:
        patch.setattr(RunService, "_write_json", staticmethod(fail_last))
        with pytest.raises(RuntimeError, match="could not safely export"):
            RunService(tmp_path)
    assert store.get(run["id"])["summary"]["recovery"]["export_pending"] is True
    service = RunService(tmp_path)
    service.close()
    record = store.get(run["id"])
    assert record["summary"]["recovery"]["export_pending"] is False
    assert json.loads((folder / "run.json").read_text()) == record
    preserved = record["summary"]["recovery"]["preserved_patches"]
    assert len(preserved) == 1 and len(list(folder.glob("patch.orphan-*.diff"))) == 1
    assert (folder / preserved[0]).read_bytes() == b"displaced patch must survive export failure"
    assert (folder / "patch.diff").read_bytes() == b""
    assert len([event for event in store.events(run["id"]) if event["type"] == "interrupted"]) == 1


def test_checkpoint_file_symlink_is_not_read_or_overwritten(tmp_path):
    store, run, folder = pending_record(tmp_path / "data")
    outside = tmp_path / "outside.json"
    original = json.dumps(checkpoint(run))
    outside.write_text(original)
    try:
        (folder / "summary.json").symlink_to(outside)
    except OSError as error:
        pytest.skip(f"This host cannot create a symlink: {error}")
    service = RunService(store.root)
    service.close()
    summary = store.get(run["id"])["summary"]
    assert summary["recovery"]["checkpoint"].startswith("rejected:")
    assert summary["selected_candidate"] is None and outside.read_text() == original
    assert (folder / summary["recovery"]["preserved_as"]).is_symlink()
    assert not (folder / "summary.json").is_symlink()


def test_database_connections_commit_rollback_and_close_without_gc(tmp_path):
    enabled = gc.isenabled()
    gc.disable()
    try:
        store = RunStore(tmp_path)
        run, _ = store.create("repo", "original", RunConfig().model_dump(), "closed")
        for _ in range(30):
            assert store.get(run["id"])["issue"] == "original"
        with pytest.raises(RuntimeError, match="rollback"):
            with store.connect() as connection:
                connection.execute("UPDATE runs SET issue='changed' WHERE id=?", (run["id"],))
                raise RuntimeError("rollback")
        with pytest.raises(sqlite3.ProgrammingError, match="closed"):
            connection.execute("SELECT 1")
        assert store.get(run["id"])["issue"] == "original"
        with store.connect() as committed:
            committed.execute("UPDATE runs SET issue='committed' WHERE id=?", (run["id"],))
        with pytest.raises(sqlite3.ProgrammingError, match="closed"):
            committed.execute("SELECT 1")
        assert store.get(run["id"])["issue"] == "committed"
        moved = store.db.with_suffix(".moved")
        store.db.rename(moved)
        assert moved.exists()
    finally:
        if enabled:
            gc.enable()


@pytest.mark.parametrize("mismatch", ["repository_hash", "issue", "source", "run_id", "issue_sha256"])
def test_checkpoint_identity_mismatch_is_rejected(tmp_path, mismatch):
    store, run, folder = pending_record(tmp_path)
    value = checkpoint(run)
    value["requirements"] = [{"id": "R1", "source": "user_issue", "text": run["issue"]}]
    value["repository_hash"] = "sha256-v2:" + "a" * 64
    metadata = {"repository_hash": value["repository_hash"], "source": run["repo"], "run_id": run["id"]}
    if mismatch == "repository_hash":
        # Same configuration and issue, but a checkpoint copied from another repository.
        value["repository_hash"] = "sha256-v2:" + "b" * 64
    elif mismatch == "issue":
        value["requirements"][0]["text"] = "a different request"
    else:
        metadata[mismatch] = "different"
    (folder / "input.json").write_text(json.dumps(metadata))
    (folder / "summary.json").write_text(json.dumps(value))
    service = RunService(tmp_path)
    service.close()
    record = store.get(run["id"])
    assert record["status"] == "error"
    assert record["summary"]["recovery"]["checkpoint"].startswith("rejected:")
    assert record["summary"]["selected_candidate"] is None


def test_recovered_patch_matches_summary_and_displaced_patch_is_preserved(tmp_path):
    store, run, folder = pending_record(tmp_path)
    value = checkpoint(run)
    desired = "--- a/module.py\n+++ b/module.py\n@@ -1 +1 @@\n-old\n+saved\n"
    value.update(selected_candidate="candidate-01", diff=desired,
                 candidates=[{"id": "candidate-01", "diff": desired}])
    (folder / "summary.json").write_text(json.dumps(value))
    (folder / "patch.diff").write_bytes(b"newer patch written before summary replacement")
    with TestClient(create_app(tmp_path)) as client:
        record = client.get(f"/api/runs/{run['id']}").json()
        summary = record["summary"]
        assert client.get(f"/api/runs/{run['id']}/patch").text == summary["diff"] == desired
        assert summary["recovery"]["identity"]["repository"] == "unverified_legacy_metadata_missing"
        assert "identity is not fully verified" in " ".join(summary["limitations"])
        backups = summary["recovery"]["preserved_patches"]
        assert len(backups) == 1
        assert (folder / backups[0]).read_bytes() == b"newer patch written before summary replacement"
        assert json.loads((folder / "summary.json").read_text())["diff"] == desired
    service = RunService(tmp_path)
    service.close()
    assert store.get(run["id"]) == record
    assert len(list(folder.glob("patch.orphan-*.diff"))) == 1
