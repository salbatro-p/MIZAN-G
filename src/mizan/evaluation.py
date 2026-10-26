"""Calibration and policy smoke experiments, explicitly not a model benchmark."""
from __future__ import annotations

import csv
import hashlib
import json
import threading
import uuid
from pathlib import Path

from mizan.core import RunConfig, run_engine
from mizan.core.budget import Budget
from mizan.core.provenance import provenance
from mizan.inference.fixtures import FIXTURES
from mizan.service import PROJECT_ROOT
from mizan.tools.paths import snapshot_hash, write_snapshot
from mizan.tools.runner import TestRunner, run_unittest
from mizan.verification import classify_check


def validate_splits(manifest: dict) -> None:
    for name in ("development", "structural_holdout"):
        values = manifest.get(name)
        if not isinstance(values, list) or not values or any(not isinstance(value, str) for value in values):
            raise ValueError(f"{name} must be a nonempty list of fixture names")
        if len(set(values)) != len(values):
            raise ValueError(f"{name} contains duplicate fixture names")
    development = set(manifest["development"])
    holdout = set(manifest["structural_holdout"])
    if development & holdout:
        raise ValueError("Repository appears in both development and holdout")
    unknown = (development | holdout) - set(FIXTURES)
    if unknown:
        raise ValueError("Unknown fixture repository in split manifest")
    hashes = [snapshot_hash(FIXTURES[name]["files"]) for name in development | holdout]
    if len(set(hashes)) != len(hashes):
        raise ValueError("Identical repository snapshots cross split boundaries")


def run_calibration(folder: Path) -> list[dict]:
    """Check known outcomes independently of the six policy smoke runs."""
    folder.mkdir(parents=True, exist_ok=True)
    calibration = []
    fixture = FIXTURES["zero_none"]
    runner = TestRunner(RunConfig(), Budget(90, 10, threading.Event()), "zero_none")
    for label, source in (("no_patch", fixture["files"][fixture["source"]]),
                          ("known_correct", fixture["candidates"][0]),
                          ("known_partial", fixture["candidates"][1])):
        files = {**fixture["files"], fixture["source"]: source,
                 "fixed_tests/__init__.py": "", "fixed_tests/test_requirements.py": fixture["test"]}
        path = folder / ("calibration-" + label)
        write_snapshot(files, path)
        result = runner.run(path, "fixed_tests", generated_test=fixture["test"])
        calibration.append({"case": label, "classification": classify_check(result), "check": result})
    environment = folder / "calibration-environment_failure"
    write_snapshot({"tests/__init__.py": "", "tests/test_environment.py": "import mizan_deliberately_absent_dependency\n"}, environment)
    env = run_unittest(environment, "tests", 10, 4096, threading.Event())
    calibration.append({"case": "environment_failure", "classification": classify_check(env), "check": env})
    expected = ["behavioral_failure", "passed", "behavioral_failure", "environment_error"]
    if [row["classification"] for row in calibration] != expected:
        raise RuntimeError("Evaluator calibration failed; policy results must not be interpreted")
    return calibration


def run_evaluation(output_dir: Path) -> dict:
    output_dir = output_dir.resolve()
    output_dir.mkdir(parents=True, exist_ok=True)
    experiment_id = "simulation-" + uuid.uuid4().hex[:12]
    folder = output_dir / experiment_id
    folder.mkdir()
    manifest_bytes = (PROJECT_ROOT / "configs/splits.json").read_bytes()
    manifest = json.loads(manifest_bytes)
    validate_splits(manifest)
    (folder / "splits.json").write_bytes(manifest_bytes)
    calibration = run_calibration(folder)
    rows = []
    for split in ("development", "structural_holdout"):
        for fixture_name in manifest[split]:
            for policy in ("off", "always", "selective"):
                config = RunConfig(policy=policy)
                events = []
                run_dir = folder / (fixture_name + "-" + policy)
                summary = run_engine(PROJECT_ROOT / "examples" / fixture_name, FIXTURES[fixture_name]["issue"],
                                     config, run_dir, lambda kind, data: events.append({"type": kind, "data": data}), threading.Event())
                (run_dir / "events.json").write_text(json.dumps(events, indent=2), encoding="utf-8")
                rows.append({"fixture": fixture_name, "split": split, "policy": policy, "mode": "SIMULATION",
                             "status": summary["status"], "selected_candidate": summary["selected_candidate"],
                             "duration_seconds": summary["duration_seconds"], "tool_calls": summary["tool_calls"],
                             "additional_test_qualified": summary["verification"].get("qualified", False),
                             "repository_sha256": summary.get("repository_hash", "")})
    report = {"experiment_id": experiment_id, "mode": "SIMULATION", "model": "deterministic-fixtures-v1",
              "notice": "Structural smoke experiment only. Hard-coded repairs know both public fixtures. No inference about Gemma, generalization, superiority, or competition score is possible.",
              "provenance": provenance(), "split_sha256": hashlib.sha256(manifest_bytes).hexdigest(),
              "shared_budget": RunConfig().model_dump(), "calibration": calibration, "runs": rows,
              "limitations": ["Two toy repositories, one repetition, no confidence interval", "No official evaluator or real model", "Peak memory is not measured; do not infer GPU/VRAM usage", "No statistically valid performance comparison"]}
    (folder / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    with (folder / "results.csv").open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    return {"status": "completed", "experiment_id": experiment_id, "mode": "SIMULATION", "calibration_passed": True,
            "run_count": len(rows), "report": str(folder / "report.json"), "runs": rows}
