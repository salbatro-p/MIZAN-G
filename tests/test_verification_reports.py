"""Behavioral regressions for trusted harness evidence, using owned local inputs."""
import json
import sys
import threading
import time

import pytest

from mizan.core import RunConfig, run_engine
from mizan.core.models import PatchProposal
from mizan.inference.fixtures import FIXTURES
from mizan.tools.paths import write_snapshot
from mizan.tools.runner import run_unittest, run_process
from mizan.verification import classify_check


TEST = """import unittest
import sample
class Check(unittest.TestCase):
    def test_value(self):
        self.assertEqual(sample.value(), 1)
"""


def run_case(tmp_path, source, tests=TEST, *, name="case"):
    root = tmp_path / name
    write_snapshot({"sample.py": source, "tests/__init__.py": "", "tests/test_sample.py": tests}, root)
    return run_unittest(root, "tests", 10, 32768, threading.Event())


@pytest.mark.parametrize("source,classification", [
    ("import os\nos._exit(0)\n", "incomplete_report"),
    ("def value():\n import os\n os._exit(0)\n", "incomplete_report"),
    ("import unittest\nraise unittest.SkipTest('missing optional fixture')\n", "all_skipped"),
    ("def value():\n import unittest\n raise unittest.SkipTest('bypass')\n", "all_skipped"),
    ("def value(): return [][0]\n", "application_error"),
    ("def value(): return 0\n", "behavioral_failure"),
    ("def value(): return 1\n", "passed"),
])
def test_completed_test_evidence_is_required(tmp_path, source, classification):
    result = run_case(tmp_path, source)
    assert classify_check(result) == classification, result
    if classification == "passed":
        assert result["test_report"]["discovered"] == ["tests.test_sample.Check.test_value"]


def test_assertion_text_cannot_impersonate_import_failure(tmp_path):
    tests = TEST.replace("sample.value(), 1", "sample.value(), 1, 'ImportError ERROR: SyntaxError'")
    result = run_case(tmp_path, "def value(): return 0\n", tests)
    assert classify_check(result) == "behavioral_failure"
    assert result["test_report"]["outcomes"][0]["error_type"] == "AssertionError"


def test_successful_fixture_subtest_does_not_invalidate_completed_test(tmp_path):
    tests = TEST.replace("    def test_value", "    def setUp(self):\n        with self.subTest(part=1):\n            self.assertTrue(True)\n    def test_value")
    result = run_case(tmp_path, "def value(): return 1\n", tests)
    assert result["test_report"]["outcomes"][0]["outcome"] == "success"
    assert classify_check(result) == "passed"


@pytest.mark.parametrize("tests", [
    "import mizan_dependency_deliberately_missing\n",
    TEST.replace("    def test_value", "    def setUp(self):\n        raise RuntimeError('fixture unavailable')\n    def test_value"),
    TEST.replace("    def test_value", "    def setUp(self):\n        self.assertTrue(False, 'fixture unavailable')\n    def test_value"),
    TEST.replace("    def test_value", "    def setUp(self):\n        with self.subTest(part=1):\n            self.assertTrue(False, 'fixture unavailable')\n    def test_value"),
    TEST.replace("    def test_value", "    def setUp(self):\n        with self.subTest(part=1):\n            self.assertTrue(True)\n        with self.subTest(part=2):\n            self.skipTest('fixture unavailable')\n    def test_value"),
    TEST.replace("class Check", "def setUpModule():\n    raise RuntimeError('fixture unavailable')\n\nclass Check"),
])
def test_import_and_fixture_errors_remain_environment_errors(tmp_path, tests):
    result = run_case(tmp_path, "def value(): return 1\n", tests)
    assert classify_check(result) == "environment_error", result


@pytest.mark.parametrize("body,expected", [("self.assertEqual(0, 1)", "behavioral_failure"), ("[][0]", "application_error")])
def test_subtest_failure_retains_structured_error(tmp_path, body, expected):
    tests = TEST.replace("self.assertEqual(sample.value(), 1)", "with self.subTest(value=1):\n            " + body)
    assert classify_check(run_case(tmp_path, "def value(): return 1\n", tests)) == expected


def test_empty_suite_and_ordinary_process_are_not_test_success(tmp_path):
    empty = run_case(tmp_path, "def value(): return 1\n", "import unittest\n")
    assert classify_check(empty) == "no_tests"
    ordinary = run_process([sys.executable, "-I", "-c", "print('OK')"], tmp_path, 5, 4096, threading.Event())
    assert classify_check(ordinary) == "incomplete_report"


@pytest.mark.parametrize("change", ["decrease", "replace", "skip"])
def test_candidate_must_preserve_baseline_test_inventory(tmp_path, change):
    tests = TEST + """
    if sample.extra:
        def test_extra(self):
            self.assertEqual(sample.value(), 1)
    if sample.replacement:
        def test_replacement(self):
            self.assertEqual(sample.value(), 1)
"""
    source = "extra = True\nreplacement = False\ndef value(): return 1\n"
    baseline = run_case(tmp_path, source, tests, name="original")
    if change == "skip":
        changed = source.replace("def value(): return 1", "def value():\n import unittest\n raise unittest.SkipTest('disabled')")
    else:
        changed = source.replace("extra = True", "extra = False")
        if change == "replace":
            changed = changed.replace("replacement = False", "replacement = True")
    candidate = run_case(tmp_path, changed, tests, name="candidate")
    assert classify_check(candidate, baseline=baseline) == ("all_skipped" if change == "skip" else "test_inventory_changed")


def test_candidate_cannot_skip_additional_test_but_may_keep_baseline_skip(tmp_path):
    tests = TEST + """
    @unittest.skipIf(sample.skip_extra, 'optional check')
    def test_extra(self):
        self.assertEqual(sample.value(), 1)
"""
    before = "skip_extra = False\ndef value(): return 1\n"
    after = before.replace("False", "True")
    baseline = run_case(tmp_path, before, tests, name="original")
    candidate = run_case(tmp_path, after, tests, name="candidate")
    assert classify_check(candidate, baseline=baseline) == "test_inventory_changed"
    assert classify_check(candidate, baseline=candidate) == "passed"


@pytest.mark.parametrize("mode,expected", [("pass", "passed"), ("mixed_skip", "passed"), ("all_skip", "all_skipped"),
                                           ("failure", "behavioral_failure"), ("error", "application_error")])
def test_subtest_success_skip_and_failure_keep_parent_identity(tmp_path, mode, expected):
    tests = """import unittest
import sample
class Check(unittest.TestCase):
    def test_subtests(self):
        for number in (1, 2):
            with self.subTest(number=number):
                if sample.mode == 'all_skip' or (sample.mode == 'mixed_skip' and number == 2):
                    self.skipTest('optional')
                if sample.mode == 'failure' and number == 2:
                    self.assertEqual(1, 2)
                if sample.mode == 'error' and number == 2:
                    [][0]
                self.assertEqual(number, number)
"""
    result = run_case(tmp_path, f"mode = {mode!r}\n", tests)
    assert classify_check(result) == expected, result
    assert len(result["test_report"]["outcomes"]) == 1
    assert len(result["test_report"]["outcomes"][0]["subtests"]) == 2
    if expected == "passed":
        assert classify_check(result, baseline=result) == "passed"


@pytest.mark.parametrize("change", ["skip", "remove", "replace"])
def test_subtest_inventory_and_skips_cannot_change_after_patch(tmp_path, change):
    tests = """import unittest
import sample
class Check(unittest.TestCase):
    def test_subtests(self):
        for number in sample.numbers:
            with self.subTest(number=number):
                if number == 2 and sample.skip_second:
                    self.skipTest('optional')
                self.assertEqual(number, number)
"""
    original = "numbers = (1, 2)\nskip_second = False\n"
    changed = original.replace("False", "True") if change == "skip" else original.replace("(1, 2)", "(1,)" if change == "remove" else "(1, 3)")
    baseline = run_case(tmp_path, original, tests, name="original")
    candidate = run_case(tmp_path, changed, tests, name="candidate")
    assert classify_check(candidate, baseline=baseline) == "test_inventory_changed"


def test_expected_failure_is_known_exclusion_not_blanket_success(tmp_path):
    tests = TEST + """
    @unittest.expectedFailure
    def test_known_failure(self):
        self.assertEqual(1, 2)
"""
    result = run_case(tmp_path, "def value(): return 1\n", tests)
    assert classify_check(result) == "passed"
    assert classify_check(result, baseline=result) == "passed"
    only_expected = tests.replace("    def test_value(self):\n        self.assertEqual(sample.value(), 1)\n", "")
    all_excluded = run_case(tmp_path, "def value(): return 1\n", only_expected, name="excluded")
    assert classify_check(all_excluded) == "no_verified_tests"


def test_candidate_cannot_add_expected_failure(tmp_path):
    tests = TEST + """
    @sample.mark
    def test_optional(self):
        self.assertEqual(sample.optional_value, 1)
"""
    baseline = run_case(tmp_path, "mark = lambda f: f\noptional_value = 1\ndef value(): return 1\n", tests, name="original")
    candidate = run_case(tmp_path, "import unittest\nmark = unittest.expectedFailure\noptional_value = 0\ndef value(): return 1\n", tests, name="candidate")
    assert classify_check(candidate, baseline=baseline) == "test_inventory_changed"


def test_partial_output_limit_is_enforced_before_child_exit(tmp_path):
    started = time.monotonic()
    result = run_process([sys.executable, "-I", "-c", "import sys,time; sys.stdout.write('x'*2048); sys.stdout.flush(); time.sleep(15)"],
                         tmp_path, 8, 1024, threading.Event())
    assert result["status"] == "output_limit", result
    assert len(result["output"].encode()) == 1024
    assert time.monotonic() - started < 3


def install_owned_test_adapters(monkeypatch, patch):
    """Only this integration test substitutes adapters; production guards stay intact."""
    class OwnedRunner:
        def __init__(self, config, budget, fixture):
            self.config, self.budget = config, budget

        def run(self, workspace, suite, *, generated_test=None):
            return run_unittest(workspace, suite, self.budget.consume(10), 32768, self.budget.cancel)

    def inference(config, method, timeout, cancel, *args, **kwargs):
        if method == "probe":
            return {"mode": "REAL", "model": "owned-protocol-test", "tool_calling": True}
        assert method == "generate_patch"
        return PatchProposal(files={"sample.py": patch})

    monkeypatch.setattr("mizan.core.engine.TestRunner", OwnedRunner)
    monkeypatch.setattr("mizan.core.engine.invoke_real", inference)


@pytest.mark.parametrize("patch,expected", [("def value(): return 1\n", "completed"), ("import os\nos._exit(0)\n", "no_patch")])
def test_engine_repairs_application_exception_but_rejects_early_exit(tmp_path, monkeypatch, patch, expected):
    original = tmp_path / "original"
    write_snapshot({"sample.py": "def value(): return [][0]\n", "tests/__init__.py": "", "tests/test_sample.py": TEST}, original)
    install_owned_test_adapters(monkeypatch, patch)
    summary = run_engine(original, "Return one instead of raising IndexError", RunConfig(provider="real", policy="off", max_candidates=1),
                         tmp_path / "artifacts", lambda *_: None, threading.Event())
    assert summary["status"] == expected, summary.get("message")
    assert summary["checks"][0]["classification"] == "application_error"
    assert summary["candidates"][0]["status"] == ("passed_executed_checks" if expected == "completed" else "rejected")


def test_engine_stops_after_cleanup_failure_and_preserves_best(tmp_path, monkeypatch):
    from mizan.tools.runner import TestRunner
    real_run = TestRunner.run
    calls = []

    def run_with_cleanup_failure(self, workspace, suite, **kwargs):
        calls.append((workspace.name, suite))
        result = real_run(self, workspace, suite, **kwargs)
        if workspace.name == "candidate-02":
            result["container_cleanup"] = {"confirmed": False}
        return result

    monkeypatch.setattr(TestRunner, "run", run_with_cleanup_failure)
    original = tmp_path / "original"
    write_snapshot(FIXTURES["zero_none"]["files"], original)
    summary = run_engine(original, FIXTURES["zero_none"]["issue"], RunConfig(policy="off", max_candidates=3),
                         tmp_path / "artifacts", lambda *_: None, threading.Event())
    assert summary["status"] == "error" and "cleanup" in summary["message"]
    assert summary["selected_candidate"] == "candidate-01" and summary["diff"]
    assert len(summary["candidates"]) == 2 and calls[-1] == ("candidate-02", "tests")
    assert summary["checks"][-1]["classification"] == "cleanup_failed"
    saved = json.loads((tmp_path / "artifacts/summary.json").read_text())
    assert saved["selected_candidate"] == "candidate-01"
