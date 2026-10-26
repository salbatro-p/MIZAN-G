"""Headless repair orchestration with independent copies and durable evidence."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import threading
from typing import Callable

from .budget import Budget, BudgetExhausted, Cancelled
from .models import RunConfig, TestContext, RepairContext
from .localization import locate
from .provenance import provenance
from mizan.inference import build_provider
from mizan.inference.execution import invoke_real
from mizan.inference.providers import load_prompts
from mizan.inference.fixtures import identify_fixture
from mizan.policies import choose_verification
from mizan.tools.paths import repository_files, snapshot_hash, write_snapshot, apply_patch_files, is_source_path
from mizan.tools.runner import TestRunner
from mizan.verification import classify_check, qualify_test


def _atomic_json(path: Path, value: dict) -> None:
    temporary = path.with_suffix(".json.tmp")
    temporary.write_text(json.dumps(value, indent=2, ensure_ascii=False), encoding="utf-8")
    temporary.replace(path)


def run_engine(repo: Path, issue: str, config: RunConfig, artifact_dir: Path,
               emit: Callable[[str, dict], None], cancel: threading.Event) -> dict:
    """Run once. Original files are read only; all execution uses independent copies."""
    budget = Budget(config.total_seconds, config.max_tool_calls, cancel)
    artifact_dir = Path(artifact_dir).resolve()
    artifact_dir.mkdir(parents=True, exist_ok=True)
    summary = {
        "status": "running", "mode": "SIMULATION" if config.provider == "simulation" else "REAL",
        "selected_candidate": None, "diff": "", "checks": [], "candidates": [], "requirements": [],
        "limitations": ["Executed checks are evidence, not a proof of program correctness.",
                        "The external harness detects incomplete execution and test inventory drift; it is not tamper-proof against malicious code in the same Python interpreter.",
                        "This preview discovers standard-library unittest suites in tests/; other test frameworks and dependency installation are not automated.",
                        "Competition compatibility and model eligibility are unverified."],
        "duration_seconds": 0.0, "tool_calls": 0, "config": config.model_dump(), "verification": {},
        "selection_rule": "Only candidates passing every existing check and every qualified added test are eligible. Ties prefer fewer changed diff lines, then the earlier candidate.",
    }
    if config.provider == "simulation":
        summary["limitations"].append("SIMULATION: deterministic fixture patches and tests; no model inference or model performance claim.")
    if config.runner == "trusted_fixture":
        summary["limitations"].append("Audited fixture code executes on the host; this is explicitly not a sandbox.")
    else:
        summary["limitations"].append("Docker command construction is tested, but container execution has not been validated on this host.")
    best_score: tuple | None = None
    prompt_snapshot: dict[str, str] | None = None

    def save() -> None:
        summary["duration_seconds"] = round(budget.elapsed, 4)
        summary["tool_calls"] = budget.calls
        (artifact_dir / "patch.diff").write_text(summary["diff"], encoding="utf-8", newline="\n")
        _atomic_json(artifact_dir / "summary.json", summary)

    def event(name: str, data: dict) -> None:
        emit(name, data)

    def inference(method: str, *args):
        timeout = budget.consume(config.tool_timeout_seconds)
        if config.provider == "real":
            return invoke_real(config, method, timeout, cancel, *args, prompts=prompt_snapshot)
        return getattr(provider, method)(*args, timeout=timeout)

    def check(runner: TestRunner, workspace: Path, suite: str, label: str, generated: str | None = None,
              baseline_check: dict | None = None) -> dict:
        budget.check()
        result = runner.run(workspace, suite, generated_test=generated)
        result.update({"name": label, "suite": suite, "classification": classify_check(result, baseline=baseline_check)})
        summary["checks"].append(result)
        event("tool", result)
        if result["classification"] == "cleanup_failed":
            raise RuntimeError("Container cleanup was not confirmed; further execution stopped and saved evidence retained")
        if result["status"] == "cancelled":
            raise Cancelled("Test process and descendants stopped")
        if result["status"] == "timeout":
            raise BudgetExhausted("Test command exceeded its time allowance; partial evidence preserved")
        return result

    try:
        event("phase", {"phase": "preparing", "mode": summary["mode"]})
        budget.check()
        repo = Path(repo).resolve(strict=True)
        if artifact_dir.is_relative_to(repo) or repo.is_relative_to(artifact_dir):
            raise ValueError("Repository and artifact directory must be separate, non-overlapping directories")
        if not issue.strip() or len(issue) > 16000:
            raise ValueError("Issue must contain between 1 and 16000 characters")
        files = repository_files(repo)
        if config.provider == "real":
            prompt_snapshot = load_prompts()
            _atomic_json(artifact_dir / "prompts.json", prompt_snapshot)
        summary["provenance"] = provenance(prompt_snapshot)
        summary["localization"], context_files = locate(files, issue)
        fixture = identify_fixture(files)
        summary["repository_hash"] = snapshot_hash(files)
        summary["requirements"] = [{"id": "R1", "text": issue, "source": "user_issue", "kind": "requested_behavior"}]
        if fixture:
            summary["requirements"].append({"id": "R2", "text": files["README.md"], "source": "original:README.md", "kind": "fixture_contract"})
        if config.provider == "simulation" and fixture is None:
            raise ValueError("SIMULATION accepts only exact bundled fixtures; arbitrary repositories require REAL inference and Docker")
        runner = TestRunner(config, budget, fixture)
        provider = build_provider(config) if config.provider == "simulation" else None
        # Probe is its own evidence; REAL cannot silently fall back to the simulator.
        summary["provider"] = inference("probe")
        event("provider", summary["provider"])
        original_dir = artifact_dir / "original"
        write_snapshot(files, original_dir)
        _atomic_json(artifact_dir / "config.json", config.model_dump())
        event("phase", {"phase": "baseline"})
        baseline = check(runner, original_dir, "tests", "original_existing")
        if baseline["classification"] not in {"passed", "behavioral_failure", "application_error"}:
            raise RuntimeError("Original test environment did not qualify: " + baseline["classification"])
        verify, reason = choose_verification(config.policy, reproduced=baseline["classification"] in {"behavioral_failure", "application_error"},
                                             source_count=sum(is_source_path(name) for name in files), issue=issue, remaining=budget.remaining)
        summary["verification"] = {"requested": verify, "policy": config.policy, "decision_reason": reason, "qualified": False}
        event("verification", summary["verification"])
        generated: str | None = None
        qualified: dict | None = None
        generated_baseline: dict | None = None
        evidence: list[dict] = [{"name": "original_existing", "classification": baseline["classification"], "output": baseline["output"]}]
        if verify:
            event("phase", {"phase": "qualifying_test"})
            test_context = TestContext(issue=issue, original_files=context_files, requirements=tuple(summary["requirements"]), fixture=fixture)
            proposal = inference("generate_test", test_context)
            generated = proposal.code
            try:
                compile(generated, "test_requirements.py", "exec")
            except SyntaxError:
                result = {"status": "validation_failed", "returncode": None, "output": "SyntaxError: generated test does not compile"}
            else:
                qualification_files = {**files, "fixed_tests/__init__.py": "", "fixed_tests/test_requirements.py": generated}
                qualification_dir = artifact_dir / "qualification"
                write_snapshot(qualification_files, qualification_dir)
                result = check(runner, qualification_dir, "fixed_tests", "original_generated_qualification", generated)
                generated_baseline = result
            qualified = qualify_test(generated, result, semantic_source=proposal.source)
            qualified.update({"requirement_id": proposal.requirement_id, "rationale": proposal.rationale})
            summary["verification"].update(qualified)
            (artifact_dir / "fixed_test.py").write_text(generated, encoding="utf-8", newline="\n")
            event("verification", summary["verification"])
            if qualified["qualified"]:
                evidence.append({"name": "qualified_test", **qualified, "output": result["output"]})
            else:
                generated = None
        # New context, created only from original files and qualified observations.
        # No proposed candidate is ever present in TestContext.
        repair_context = RepairContext(issue=issue, original_files=context_files, requirements=tuple(summary["requirements"]),
                                       qualified_evidence=tuple(evidence), fixture=fixture)
        for index in range(config.max_candidates):
            budget.check()
            candidate_id = f"candidate-{index + 1:02d}"
            event("phase", {"phase": "repairing", "candidate": candidate_id})
            candidate = {"id": candidate_id, "status": "proposed", "checks": [], "diff": "", "score": 0, "rationale": ""}
            summary["candidates"].append(candidate)
            proposal = inference("generate_patch", repair_context, index)
            candidate["rationale"] = proposal.rationale
            candidate_dir = artifact_dir / candidate_id
            candidate_files = dict(files)
            if generated:
                candidate_files.update({"fixed_tests/__init__.py": "", "fixed_tests/test_requirements.py": generated})
            write_snapshot(candidate_files, candidate_dir)
            try:
                candidate["diff"] = apply_patch_files(candidate_dir, files, proposal.files)
            except (ValueError, SyntaxError) as error:
                candidate.update(status="rejected", reason=str(error))
                event("candidate", candidate)
                save()
                continue
            if not candidate["diff"]:
                candidate.update(status="no_change", reason="Candidate did not change any source")
                event("candidate", candidate)
                save()
                continue
            event("phase", {"phase": "verifying", "candidate": candidate_id})
            existing = check(runner, candidate_dir, "tests", candidate_id + "_existing", generated, baseline)
            candidate["checks"].append(existing)
            if generated:
                current = (candidate_dir / "fixed_tests" / "test_requirements.py").read_text(encoding="utf-8")
                if hashlib.sha256(current.encode()).hexdigest() != qualified["sha256"]:
                    raise RuntimeError("Frozen verification test changed")
                added = check(runner, candidate_dir, "fixed_tests", candidate_id + "_generated", generated, generated_baseline)
                candidate["checks"].append(added)
            eligible = all(item["classification"] == "passed" for item in candidate["checks"])
            candidate["status"] = "passed_executed_checks" if eligible else "rejected"
            candidate["score"] = sum(item["classification"] == "passed" for item in candidate["checks"])
            changed_lines = sum(line.startswith(("+", "-")) and not line.startswith(("+++", "---")) for line in candidate["diff"].splitlines())
            score = (candidate["score"], -changed_lines)
            if eligible and (best_score is None or score > best_score):
                best_score = score
                summary["selected_candidate"] = candidate_id
                summary["diff"] = candidate["diff"]
            event("candidate", candidate)
            save()
        summary["status"] = "completed" if summary["selected_candidate"] else "no_patch"
    except Cancelled as error:
        summary.update(status="cancelled", message=str(error))
    except BudgetExhausted as error:
        summary.update(status="budget_exhausted", message=str(error))
    except Exception as error:
        summary.update(status="error", message=f"{type(error).__name__}: {error}")
    finally:
        save()
        event("completed" if summary["status"] in {"completed", "no_patch"} else "error", {
            "status": summary["status"], "selected_candidate": summary["selected_candidate"],
            "message": summary.get("message", "Run finished; inspect executed checks"),
            "duration_seconds": summary["duration_seconds"], "tool_calls": summary["tool_calls"],
        })
    return summary
