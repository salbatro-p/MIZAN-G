"""SQLite metadata with ordered, append-only events and separate run artifacts."""
from __future__ import annotations

import hashlib
import json
import math
import re
import sqlite3
import stat
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from mizan.tools.paths import safe_child

MAX_CHECKPOINT_BYTES = 16_000_000
RECOVERY_MESSAGE = "Service stopped before completion. Saved evidence is partial; create a new linked retry."


def now() -> str:
    return datetime.now(timezone.utc).isoformat()


class RunStore:
    def __init__(self, root: Path):
        self.root = root.resolve()
        self.root.mkdir(parents=True, exist_ok=True)
        (self.root / "runs").mkdir(exist_ok=True)
        self.db = self.root / "mizan.sqlite3"
        with self.connect() as con:
            version = con.execute("PRAGMA user_version").fetchone()[0]
            if version > 1:
                raise RuntimeError("Database schema is newer than this MIZAN version")
            con.executescript("""
                CREATE TABLE IF NOT EXISTS runs (
                    id TEXT PRIMARY KEY, request_id TEXT UNIQUE NOT NULL,
                    fingerprint TEXT NOT NULL, status TEXT NOT NULL,
                    created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
                    repo TEXT NOT NULL, issue TEXT NOT NULL, config TEXT NOT NULL,
                    mode TEXT NOT NULL, summary TEXT, error TEXT,
                    parent_id TEXT REFERENCES runs(id));
                CREATE TABLE IF NOT EXISTS events (
                    seq INTEGER PRIMARY KEY AUTOINCREMENT,
                    run_id TEXT NOT NULL REFERENCES runs(id),
                    type TEXT NOT NULL, data TEXT NOT NULL, created_at TEXT NOT NULL);
                CREATE INDEX IF NOT EXISTS events_run ON events(run_id, seq);
                PRAGMA user_version=1;
            """)

    @contextmanager
    def connect(self):
        con = sqlite3.connect(self.db, timeout=10)
        try:
            con.row_factory = sqlite3.Row
            con.execute("PRAGMA journal_mode=WAL")
            con.execute("PRAGMA foreign_keys=ON")
            with con:
                yield con
        finally:
            con.close()

    @staticmethod
    def decode(row) -> dict[str, Any]:
        result = dict(row)
        result.pop("fingerprint", None)
        result["config"] = json.loads(result["config"])
        result["summary"] = json.loads(result["summary"]) if result["summary"] else None
        return result

    def create(self, repo: str, issue: str, config: dict, request_id: str,
               parent_id: str | None = None) -> tuple[dict, bool]:
        raw = json.dumps({"repo": repo, "issue": issue, "config": config,
                          "parent_id": parent_id}, sort_keys=True)
        fingerprint = hashlib.sha256(raw.encode()).hexdigest()
        run_id, timestamp = uuid.uuid4().hex, now()
        with self.connect() as con:
            con.execute("BEGIN IMMEDIATE")
            existing = con.execute("SELECT * FROM runs WHERE request_id=?", (request_id,)).fetchone()
            if existing:
                if existing["fingerprint"] != fingerprint:
                    raise ValueError("request_id already belongs to a different request")
                return self.decode(existing), False
            con.execute("""INSERT INTO runs
                (id,request_id,fingerprint,status,created_at,updated_at,repo,issue,config,mode,parent_id)
                VALUES (?,?,?,?,?,?,?,?,?,?,?)""", (
                    run_id, request_id, fingerprint, "queued", timestamp, timestamp, repo,
                    issue, json.dumps(config), "SIMULATION" if config["provider"] == "simulation" else "REAL",
                    parent_id))
            con.execute("INSERT INTO events(run_id,type,data,created_at) VALUES (?,?,?,?)",
                        (run_id, "queued", "{}", timestamp))
        return self.get(run_id), True

    def get(self, run_id: str) -> dict:
        with self.connect() as con:
            row = con.execute("""SELECT runs.*, (SELECT MIN(created_at) FROM events
                WHERE run_id=runs.id AND type='running') AS started_at
                FROM runs WHERE id=?""", (run_id,)).fetchone()
        if not row:
            raise KeyError(run_id)
        return self.decode(row)

    def list(self) -> list[dict]:
        with self.connect() as con:
            return [self.decode(row) for row in con.execute("""SELECT runs.*,
                (SELECT MIN(created_at) FROM events WHERE run_id=runs.id AND type='running') AS started_at
                FROM runs ORDER BY created_at DESC""")]

    def update(self, run_id: str, status: str, summary: dict | None = None,
               error: str | None = None):
        with self.connect() as con:
            con.execute("UPDATE runs SET status=?,updated_at=?,summary=?,error=? WHERE id=?",
                        (status, now(), json.dumps(summary) if summary is not None else None, error, run_id))

    def append(self, run_id: str, event_type: str, data: dict):
        with self.connect() as con:
            con.execute("INSERT INTO events(run_id,type,data,created_at) VALUES (?,?,?,?)",
                        (run_id, event_type, json.dumps(data, ensure_ascii=False), now()))

    def events(self, run_id: str, after: int = 0) -> list[dict]:
        self.get(run_id)
        with self.connect() as con:
            rows = con.execute("SELECT seq,type,data,created_at FROM events WHERE run_id=? AND seq>? ORDER BY seq",
                               (run_id, after)).fetchall()
        return [{**dict(row), "data": json.loads(row["data"])} for row in rows]

    def artifact_dir(self, run_id: str) -> Path:
        if not re.fullmatch(r"[0-9a-f]{32}", run_id):
            raise ValueError("Invalid run identifier")
        self.get(run_id)
        path = safe_child(self.root, f"runs/{run_id}")
        path.mkdir(exist_ok=True)
        return path

    def _checkpoint(self, run: dict) -> tuple[dict | None, str, dict]:
        """Read bounded local evidence, not a serialized object or a correctness proof."""
        identity = {"repository": "unverified_legacy_metadata_missing", "issue": "unverified_requirement_missing",
                    "limitation": "Local consistency checks only; not tamper-proof authentication."}
        try:
            path = safe_child(self.root, f"runs/{run['id']}/summary.json")
            if not path.exists():
                return None, "missing", identity
            if not stat.S_ISREG(path.stat().st_mode):
                raise ValueError("Checkpoint must be a regular file")
            with path.open("rb") as stream:
                raw = stream.read(MAX_CHECKPOINT_BYTES + 1)
            if len(raw) > MAX_CHECKPOINT_BYTES:
                raise ValueError("Checkpoint exceeds the recovery size limit")

            def unique_object(pairs):
                result = {}
                for key, value in pairs:
                    if key in result:
                        raise ValueError("Checkpoint contains duplicate JSON keys")
                    result[key] = value
                return result

            def reject_constant(value):
                raise ValueError("Checkpoint contains a non-finite number")

            summary = json.loads(raw, object_pairs_hook=unique_object, parse_constant=reject_constant)
            if not isinstance(summary, dict):
                raise ValueError("Checkpoint must be a JSON object")
            if summary.get("mode") != run["mode"] or summary.get("config") != run["config"]:
                raise ValueError("Checkpoint does not match the recorded mode and configuration")
            if summary.get("status") not in {"running", "completed", "no_patch", "error", "cancelled", "budget_exhausted"}:
                raise ValueError("Checkpoint has an unknown execution status")
            for name in ("checks", "candidates", "requirements"):
                if not isinstance(summary.get(name), list) or any(not isinstance(item, dict) for item in summary[name]):
                    raise ValueError(f"Checkpoint has an invalid {name} list")
            if not isinstance(summary.get("verification"), dict) or not isinstance(summary.get("diff"), str):
                raise ValueError("Checkpoint has invalid verification or patch data")
            if not isinstance(summary.get("limitations"), list) or any(not isinstance(item, str) for item in summary["limitations"]):
                raise ValueError("Checkpoint has invalid limitations")
            duration, calls = summary.get("duration_seconds"), summary.get("tool_calls")
            if type(duration) not in (int, float) or not math.isfinite(duration) or duration < 0:
                raise ValueError("Checkpoint has an invalid duration")
            if type(calls) is not int or not 0 <= calls <= run["config"]["max_tool_calls"]:
                raise ValueError("Checkpoint has an invalid tool count")
            candidates = summary["candidates"]
            ids = [item.get("id") for item in candidates]
            if any(not isinstance(value, str) or not re.fullmatch(r"candidate-\d{2}", value) for value in ids) or len(set(ids)) != len(ids):
                raise ValueError("Checkpoint has invalid candidate identities")
            selected = summary.get("selected_candidate")
            if selected is not None:
                chosen = next((item for item in candidates if item["id"] == selected), None)
                if chosen is None or chosen.get("diff") != summary["diff"]:
                    raise ValueError("Checkpoint selected candidate and patch disagree")
            elif summary["diff"]:
                raise ValueError("Checkpoint has a patch without a selected candidate")
            issues = [item for item in summary["requirements"] if item.get("id") == "R1"]
            if issues:
                if len(issues) != 1 or issues[0].get("source") != "user_issue" or issues[0].get("text") != run["issue"]:
                    raise ValueError("Checkpoint issue does not match the recorded request")
                identity["issue"] = "matched_recorded_requirement"
            metadata_path = safe_child(self.root, f"runs/{run['id']}/input.json")
            if metadata_path.exists():
                if not stat.S_ISREG(metadata_path.stat().st_mode):
                    raise ValueError("Input metadata must be a regular file")
                with metadata_path.open("rb") as stream:
                    metadata_raw = stream.read(65_537)
                if len(metadata_raw) > 65_536:
                    raise ValueError("Input metadata exceeds the recovery size limit")
                metadata = json.loads(metadata_raw, object_pairs_hook=unique_object, parse_constant=reject_constant)
                if not isinstance(metadata, dict):
                    raise ValueError("Input metadata must be a JSON object")
                expected_hash = metadata.get("repository_hash")
                if (not isinstance(expected_hash, str) or not re.fullmatch(r"(?:sha256-v2:)?[0-9a-f]{64}", expected_hash)
                        or summary.get("repository_hash") != expected_hash):
                    raise ValueError("Checkpoint repository does not match the recorded input hash")
                if metadata.get("source") != run["repo"]:
                    raise ValueError("Input metadata source does not match the recorded repository")
                if "run_id" in metadata and metadata["run_id"] != run["id"]:
                    raise ValueError("Input metadata belongs to another run")
                if "issue_sha256" in metadata and metadata["issue_sha256"] != hashlib.sha256(run["issue"].encode()).hexdigest():
                    raise ValueError("Input metadata issue does not match the recorded request")
                identity["repository"] = "matched_input_metadata"
            return summary, "loaded", identity
        except (OSError, ValueError, TypeError, RecursionError) as error:
            return None, f"rejected: {error}", identity

    def _preserve_rejected_checkpoint(self, run_id: str) -> str | None:
        # Validate the parent, then rename the entry itself; never follow a file link.
        parent = safe_child(self.root, f"runs/{run_id}")
        source = parent / "summary.json"
        if source.exists() or source.is_symlink():
            name = f"summary.rejected-{uuid.uuid4().hex}.json"
            source.rename(parent / name)
            return name
        return None

    def recover_interrupted(self):
        pending = []
        for run in self.list():
            if run["status"] in {"running", "queued"}:
                summary, checkpoint, identity = self._checkpoint(run)
                recovery = {"interrupted": True, "partial": True, "checkpoint": checkpoint, "export_pending": True,
                            "identity": identity}
                if checkpoint.startswith("rejected:"):
                    try:
                        recovery["preserved_as"] = self._preserve_rejected_checkpoint(run["id"])
                    except (OSError, ValueError) as error:
                        recovery["preservation_error"] = str(error)
                if summary is None:
                    summary = {"mode": run["mode"], "config": run["config"], "selected_candidate": None,
                               "diff": "", "checks": [], "candidates": [], "requirements": [], "verification": {},
                               "limitations": [], "duration_seconds": 0.0, "tool_calls": 0}
                recovery["checkpoint_status"] = summary.get("status")
                summary.update(status="error", message=RECOVERY_MESSAGE, recovery=recovery)
                summary["limitations"].append("Interrupted run: saved checks and patches are partial evidence, not a completed repair.")
                if any(value.startswith("unverified_") for value in (identity["repository"], identity["issue"])):
                    summary["limitations"].append("Checkpoint identity is not fully verified: legacy input metadata or the issue requirement is missing.")
                timestamp = now()
                # State and event move together; retrying export must not append another interruption.
                with self.connect() as con:
                    con.execute("UPDATE runs SET status='error',updated_at=?,summary=?,error=? WHERE id=?",
                                (timestamp, json.dumps(summary), RECOVERY_MESSAGE, run["id"]))
                    con.execute("INSERT INTO events(run_id,type,data,created_at) VALUES (?,?,?,?)",
                                (run["id"], "interrupted", json.dumps({"message": RECOVERY_MESSAGE, "checkpoint": checkpoint}), timestamp))
                pending.append(run["id"])
            elif (run["summary"] or {}).get("recovery", {}).get("export_pending") is True:
                pending.append(run["id"])
        return pending

    def save_recovery_summary(self, run_id: str, summary: dict):
        # Preserve updated_at while journaling file preservation or completing export.
        with self.connect() as con:
            con.execute("UPDATE runs SET summary=? WHERE id=?", (json.dumps(summary), run_id))
