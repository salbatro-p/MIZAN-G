"""Shared application service used by CLI and API; no repair logic here."""
from __future__ import annotations

import hashlib
import json
import stat
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from mizan.core import RunConfig, run_engine
from mizan.storage import RunStore
from mizan.storage.lease import ServiceLease
from mizan.tools.paths import repository_files, safe_child, snapshot_hash, write_snapshot

TERMINAL = {"completed", "no_patch", "error", "cancelled", "budget_exhausted"}
PROJECT_ROOT = Path(__file__).resolve().parents[2]


def fixtures() -> list[dict]:
    from mizan.inference.fixtures import FIXTURES
    return [{"id": name, "name": name.replace("_", " ").title(),
             "path": str(PROJECT_ROOT / "examples" / name), "issue": spec["issue"]}
            for name, spec in FIXTURES.items()]


class RunService:
    def __init__(self, root: Path):
        self.lease = ServiceLease(root)
        try:
            self.store = RunStore(root)
            for run_id in self.store.recover_interrupted():
                self._export_recovered(run_id)
            self.pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="mizan")
        except Exception:
            self.lease.close()
            raise
        self.cancel_flags: dict[str, threading.Event] = {}
        self.lock = threading.RLock()
        self.closed = False

    def start(self, repo: str, issue: str, config: RunConfig,
              request_id: str | None = None, parent_id: str | None = None) -> dict:
        source = Path(repo).resolve()
        if not source.is_dir():
            raise ValueError("Repository directory does not exist")
        if not issue.strip() or len(issue) > 16000:
            raise ValueError("Issue must contain between 1 and 16000 characters")
        with self.lock:
            if self.closed:
                raise RuntimeError("MIZAN service is closed")
            record, created = self.store.create(str(source), issue.strip(), config.model_dump(),
                                                request_id or uuid.uuid4().hex, parent_id)
            if created:
                run_id = record["id"]
                try:
                    # Snapshot at submission, before queuing; later edits cannot change this run.
                    files = repository_files(source)
                    snapshot = self.store.root / "inputs" / run_id
                    write_snapshot(files, snapshot)
                    output = self.store.artifact_dir(run_id)
                    self._write_json(output / "input.json", {"repository_hash": snapshot_hash(files),
                        "file_count": len(files), "source": str(source), "run_id": run_id,
                        "issue_sha256": hashlib.sha256(record["issue"].encode()).hexdigest()})
                    self._write_json(output / "config.json", config.model_dump())
                    self.store.append(run_id, "input_snapshot", {"repository_hash": snapshot_hash(files), "file_count": len(files)})
                    self.cancel_flags[run_id] = threading.Event()
                    self.pool.submit(self._execute, run_id, config)
                except Exception as exc:
                    self.store.update(run_id, "error", error=str(exc))
                    self.store.append(run_id, "error", {"stage": "submission", "message": str(exc)})
                    self.cancel_flags.pop(run_id, None)
                    self._export_artifacts(run_id)
                    return self.store.get(run_id)
            return record

    @staticmethod
    def _write_json(path: Path, value):
        safe_child(path.parent, path.name)
        temporary = path.with_name(path.name + "." + uuid.uuid4().hex + ".tmp")
        try:
            with temporary.open("x", encoding="utf-8") as stream:
                json.dump(value, stream, ensure_ascii=False, indent=2, allow_nan=False)
            temporary.replace(path)
        finally:
            temporary.unlink(missing_ok=True)

    def _export_recovered(self, run_id: str):
        record = self.store.get(run_id)
        try:
            output = self.store.artifact_dir(run_id)
            self._synchronize_recovered_patch(output, record)
            record["summary"]["recovery"]["export_pending"] = False
            self._write_json(output / "summary.json", record["summary"])
            self._write_json(output / "run.json", record)
            self._write_json(output / "events.json", self.store.events(run_id))
            self.store.save_recovery_summary(run_id, record["summary"])
        except (OSError, ValueError) as error:
            # The pending marker survives startup failure and is retried next time.
            raise RuntimeError(f"Interrupted run {run_id} could not safely export its evidence: {error}") from error

    def _synchronize_recovered_patch(self, output: Path, record: dict):
        """Keep the downloadable patch equal to restored evidence; retain every displaced entry."""
        patch = output / "patch.diff"
        desired = record["summary"]["diff"].encode("utf-8")
        recovery = record["summary"]["recovery"]
        exists = patch.exists() or patch.is_symlink()
        matches = False
        if exists and not patch.is_symlink() and not patch.is_junction() and stat.S_ISREG(patch.stat().st_mode):
            with patch.open("rb") as stream:
                matches = stream.read(len(desired) + 1) == desired
        if exists and not matches:
            preserved = recovery.setdefault("preserved_patches", [])
            name = preserved[-1] if preserved else None
            backup = safe_child(output, name) if name else None
            if backup is None or backup.exists():
                name = f"patch.orphan-{uuid.uuid4().hex}.diff"
                backup = safe_child(output, name)
                preserved.append(name)
            # Journal the destination before moving the entry, so a failed export is recoverable.
            self.store.save_recovery_summary(record["id"], record["summary"])
            patch.rename(backup)
        if not matches:
            safe_child(output, "patch.diff")
            temporary = output / ("patch.diff." + uuid.uuid4().hex + ".tmp")
            try:
                with temporary.open("xb") as stream:
                    stream.write(desired)
                temporary.replace(patch)
            finally:
                temporary.unlink(missing_ok=True)
        recovery["patch_synchronized"] = True

    def _export_artifacts(self, run_id: str):
        output = self.store.artifact_dir(run_id)
        self._write_json(output / "run.json", self.store.get(run_id))
        self._write_json(output / "events.json", self.store.events(run_id))

    def _execute(self, run_id: str, config: RunConfig):
        flag = self.cancel_flags[run_id]
        try:
            record = self.store.get(run_id)
            output = self.store.artifact_dir(run_id)
            if flag.is_set():
                self.store.update(run_id, "cancelled")
                self.store.append(run_id, "cancelled", {"stage": "queued"})
                return
            self.store.append(run_id, "running", {"mode": record["mode"]})
            self.store.update(run_id, "running")
            snapshot = self.store.root / "inputs" / run_id
            expected = json.loads((output / "input.json").read_text(encoding="utf-8"))
            if snapshot_hash(repository_files(snapshot)) != expected["repository_hash"]:
                raise RuntimeError("Queued input snapshot changed; evidence cannot be reused")
            result = run_engine(snapshot, record["issue"], config, output,
                                lambda kind, data: self.store.append(run_id, kind, data), flag)
            self.store.update(run_id, result["status"], result,
                              result.get("error") or (result.get("message") if result["status"] == "error" else None))
        except Exception as exc:
            # Provider errors must not fall back to the simulation provider.
            self.store.update(run_id, "error", error=str(exc))
            self.store.append(run_id, "error", {"message": str(exc)})
        finally:
            try:
                self._export_artifacts(run_id)
            finally:
                with self.lock:
                    self.cancel_flags.pop(run_id, None)

    def cancel(self, run_id: str) -> dict:
        with self.lock:
            record = self.store.get(run_id)
            if record["status"] not in TERMINAL:
                if flag := self.cancel_flags.get(run_id):
                    if not flag.is_set():
                        flag.set()
                        self.store.append(run_id, "cancellation_requested", {})
            return self.store.get(run_id)

    def retry(self, run_id: str, request_id: str | None = None) -> dict:
        previous = self.store.get(run_id)
        if previous["status"] not in TERMINAL:
            raise ValueError("An active run cannot be retried")
        # Every retry has a new immutable input snapshot. It never merges old evidence.
        return self.start(previous["repo"], previous["issue"], RunConfig(**previous["config"]),
                          request_id, parent_id=run_id)

    def close(self):
        with self.lock:
            if self.closed:
                return
            self.closed = True
            for flag in self.cancel_flags.values():
                flag.set()
        self.pool.shutdown(wait=True, cancel_futures=False)
        self.lease.close()
