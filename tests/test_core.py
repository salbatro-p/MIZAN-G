import hashlib
import json
import shutil
import subprocess
import sys
import threading
from pathlib import Path

import pytest
import psutil
from pydantic import ValidationError

from mizan.core import RunConfig, run_engine
from mizan.core.budget import Budget, BudgetExhausted, Cancelled
from mizan.core.models import TestProposal as Proposal
from mizan.inference import SimulationProvider, build_provider, ProviderUnavailable
from mizan.inference.fixtures import FIXTURES, validate_trusted_workspace
from mizan.tools.paths import safe_child, repository_files, write_snapshot, apply_patch_files, UnsafePath
from mizan.tools.runner import run_process, run_unittest, TestRunner as Runner, SandboxUnavailable
from mizan.verification import classify_check, qualify_test
from mizan.policies import choose_verification

ROOT = Path(__file__).resolve().parents[1]


def execute(tmp_path, fixture="zero_none", **config):
    events = []
    result = run_engine(ROOT / "examples" / fixture, FIXTURES[fixture]["issue"], RunConfig(**config),
                        tmp_path / "run", lambda kind, data: events.append((kind, data)), threading.Event())
    return result, events


@pytest.mark.parametrize("fixture", list(FIXTURES))
def test_end_to_end_real_processes_and_better_candidate_retained(tmp_path, fixture):
    before = repository_files(ROOT / "examples" / fixture)
    result, events = execute(tmp_path, fixture)
    assert result["status"] == "completed", result.get("message")
    assert result["mode"] == "SIMULATION"
    assert result["selected_candidate"] == "candidate-01"
    assert result["candidates"][1]["status"] == "rejected"
    assert result["verification"]["qualified"]
    assert result["verification"]["sha256"] == hashlib.sha256((tmp_path / "run/fixed_test.py").read_bytes()).hexdigest()
    assert before == repository_files(ROOT / "examples" / fixture)
    assert (tmp_path / "run/patch.diff").read_text() == result["diff"]
    assert any(kind == "candidate" for kind, data in events)
    assert result["provenance"]["source_sha256"]


@pytest.mark.parametrize("policy,expected", [("off", False), ("always", True), ("selective", True)])
def test_three_policies_execute(tmp_path, policy, expected):
    result, _ = execute(tmp_path, policy=policy, max_candidates=1)
    assert result["status"] == "completed"
    assert result["verification"]["requested"] is expected


def test_selective_skips_reproduced_focused_case():
    assert choose_verification("selective", reproduced=True, source_count=1,
                               issue="A detailed issue already reproduced by the existing tests", remaining=30)[0] is False


def test_budget_preserves_best_patch_and_log(tmp_path):
    result, events = execute(tmp_path, max_tool_calls=7)
    assert result["status"] == "budget_exhausted"
    assert result["selected_candidate"] == "candidate-01"
    assert result["diff"] and (tmp_path / "run/summary.json").exists()
    assert result["tool_calls"] == 7


def test_cancelled_engine_saves_evidence(tmp_path):
    cancel = threading.Event()
    cancel.set()
    result = run_engine(ROOT / "examples/zero_none", "Issue", RunConfig(), tmp_path, lambda *_: None, cancel)
    assert result["status"] == "cancelled"
    assert json.loads((tmp_path / "summary.json").read_text())["status"] == "cancelled"


def test_budget_bounds():
    budget = Budget(10, 1, threading.Event())
    assert 0 < budget.consume(100) <= 9
    with pytest.raises(BudgetExhausted):
        budget.consume(1)
    budget.cancel.set()
    with pytest.raises(Cancelled):
        budget.check()


@pytest.mark.parametrize("value", [0, -1, float("nan"), float("inf")])
def test_config_rejects_invalid_time(value):
    with pytest.raises(ValidationError):
        RunConfig(total_seconds=value)


@pytest.mark.parametrize("path", ["../secret", "a/../../x", "/abs", "C:/Windows/file", "..\\secret", "a\x00b"])
def test_paths_do_not_escape(tmp_path, path):
    with pytest.raises(UnsafePath):
        safe_child(tmp_path, path)


def test_repair_cannot_edit_tests(tmp_path):
    files = FIXTURES["zero_none"]["files"]
    write_snapshot(files, tmp_path / "copy")
    with pytest.raises(UnsafePath):
        apply_patch_files(tmp_path / "copy", files, {"tests/test_existing.py": "pass\n"})
    assert repository_files(tmp_path / "copy") == files


def test_no_final_newline_diff_applies_with_git(tmp_path):
    if not shutil.which("git"):
        pytest.skip("git not installed")
    root = tmp_path / "copy"
    write_snapshot({"a.py": "answer = 1"}, root)
    diff = apply_patch_files(root, {"a.py": "answer = 1"}, {"a.py": "answer = 2"})
    (root / "a.py").write_text("answer = 1")
    patch = tmp_path / "patch.diff"
    patch.write_text(diff, newline="\n")
    result = subprocess.run(["git", "apply", "--check", str(patch)], cwd=root, capture_output=True, text=True)
    assert result.returncode == 0, result.stderr


def test_host_allowlist_refuses_modified_fixture(tmp_path):
    files = dict(FIXTURES["zero_none"]["files"])
    files["settings.py"] = "import os\nos.remove('private')\n"
    with pytest.raises(ValueError, match="audited"):
        validate_trusted_workspace(files, "zero_none")
    with pytest.raises(SandboxUnavailable):
        Runner(RunConfig(provider="real"), Budget(10, 4, threading.Event()), "zero_none")


def test_unavailable_real_provider_never_simulates():
    with pytest.raises(ProviderUnavailable, match="requires"):
        build_provider(RunConfig(provider="real"))


def test_import_failure_is_not_behavioral_failure(tmp_path):
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests/__init__.py").write_text("")
    (tmp_path / "tests/test_missing.py").write_text("import mizan_dependency_deliberately_missing\n")
    result = run_unittest(tmp_path, "tests", 10, 8192, threading.Event())
    assert classify_check(result) == "environment_error"
    assert not qualify_test("import missing", result, semantic_source="fixture_contract")["qualified"]


def test_unsupported_semantic_claim_cannot_veto(tmp_path):
    fixture = FIXTURES["zero_none"]
    files = {**fixture["files"], "fixed_tests/__init__.py": "", "fixed_tests/test_requirements.py": fixture["test"]}
    write_snapshot(files, tmp_path / "copy")
    result = run_unittest(tmp_path / "copy", "fixed_tests", 10, 32768, threading.Event())
    assert classify_check(result) == "behavioral_failure"
    assert not qualify_test(fixture["test"], result, semantic_source="user_issue")["qualified"]


def test_invalid_generated_syntax_is_inconclusive_not_fatal(tmp_path, monkeypatch):
    class InvalidTest(SimulationProvider):
        def generate_test(self, context, timeout):
            return Proposal(code="def invalid(", source="fixture_contract", rationale="invalid syntax fixture")
    monkeypatch.setattr("mizan.core.engine.build_provider", lambda _: InvalidTest())
    result, _ = execute(tmp_path, max_candidates=1)
    assert result["status"] == "completed"
    assert not result["verification"]["qualified"]
    assert result["verification"]["classification"] == "validation_failed"


def test_test_context_never_sees_candidate(tmp_path, monkeypatch):
    seen = []
    class RecordingProvider(SimulationProvider):
        def generate_test(self, context, timeout):
            seen.append(context.model_dump())
            return super().generate_test(context, timeout)
    monkeypatch.setattr("mizan.core.engine.build_provider", lambda _: RecordingProvider())
    result, _ = execute(tmp_path, max_candidates=1)
    assert result["status"] == "completed"
    assert len(seen) == 1
    assert "qualified_evidence" not in seen[0] and "candidates" not in seen[0]
    assert seen[0]["original_files"]["settings.py"] == FIXTURES["zero_none"]["files"]["settings.py"]


def test_timeout_and_output_limits(tmp_path):
    result = run_process([sys.executable, "-c", "import time; time.sleep(15)"], tmp_path, .2, 1024, threading.Event())
    assert result["status"] == "timeout"
    result = run_process([sys.executable, "-c", "print('x'*100000)"], tmp_path, 10, 1024, threading.Event())
    assert result["status"] == "output_limit"
    assert len(result["output"].encode()) <= 1024


def test_cancel_terminates_process_descendants(tmp_path):
    cancel = threading.Event()
    pid_file = tmp_path / "child.pid"
    code = "import subprocess,sys,time,pathlib; p=subprocess.Popen([sys.executable,'-c','import time;time.sleep(60)']); pathlib.Path('child.pid').write_text(str(p.pid)); time.sleep(60)"
    timer = threading.Timer(1.0, cancel.set)
    timer.start()
    try:
        result = run_process([sys.executable, "-c", code], tmp_path, 20, 2048, cancel)
    finally:
        timer.cancel()
    assert result["status"] == "cancelled"
    assert pid_file.exists(), "Child must actually start for this check to count"
    assert not psutil.pid_exists(int(pid_file.read_text()))
