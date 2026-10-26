"""Trusted unittest entry point, executed outside the candidate checkout.

The completion record detects interrupted discovery/execution and records actual
test identities/outcomes. It is not a security boundary against malicious code
that can introspect and modify this same Python interpreter.
"""
from __future__ import annotations

import argparse
import json
import sys
import unittest


def identities(suite):
    for test in suite:
        if isinstance(test, unittest.TestSuite):
            yield from identities(test)
        else:
            yield test.id()


def error_phase(test, error) -> str:
    if isinstance(test, unittest.loader._FailedTest):
        return "discovery"
    frames = []
    traceback = error[2]
    while traceback is not None:
        frames.append(traceback.tb_frame.f_code.co_name)
        traceback = traceback.tb_next
    if "_callTestMethod" in frames:
        return "test"
    # subTest handles its exception before unwinding the outer TestCase call,
    # so its exception traceback alone lacks _callTestMethod/_callSetUp.
    return active_phase()


def active_phase() -> str:
    frame = sys._getframe(1)
    while frame is not None:
        if frame.f_globals.get("__name__") == "unittest.case":
            name = frame.f_code.co_name
            if name == "_callTestMethod":
                return "test"
            if name in {"_callSetUp", "_callTearDown", "_callCleanup"}:
                return "fixture"
        frame = frame.f_back
    return "fixture"


class RecordedResult(unittest.TextTestResult):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.records = {}
        self.subrecords = {}

    def record(self, test, outcome, phase="test", error=None):
        self.records[test.id()] = {"id": test.id(), "outcome": outcome, "phase": phase,
                                   "error_type": error[0].__name__ if error else None,
                                   "subtests": self.subrecords.get(test.id(), [])}

    def record_subtest(self, test, subtest, outcome, error=None):
        records = self.subrecords.setdefault(test.id(), [])
        records.append({"id": subtest.id(), "outcome": outcome, "phase": active_phase(),
                        "error_type": error[0].__name__ if error else None})
        self.records[test.id()]["subtests"] = records

    def startTest(self, test):
        self.record(test, "incomplete")
        super().startTest(test)

    def addSuccess(self, test):
        self.record(test, "success")
        super().addSuccess(test)

    def addFailure(self, test, error):
        self.record(test, "failure", error_phase(test, error), error)
        super().addFailure(test, error)

    def addError(self, test, error):
        self.record(test, "error", error_phase(test, error), error)
        super().addError(test, error)

    def addSkip(self, test, reason):
        if isinstance(test, unittest.case._SubTest):
            self.record_subtest(test.test_case, test, "skipped")
        else:
            self.record(test, "skipped")
        super().addSkip(test, reason)

    def addExpectedFailure(self, test, error):
        self.record(test, "expected_failure", error=error)
        super().addExpectedFailure(test, error)

    def addUnexpectedSuccess(self, test):
        self.record(test, "unexpected_success")
        super().addUnexpectedSuccess(test)

    def addSubTest(self, test, subtest, error):
        outcome = "success" if error is None else ("failure" if issubclass(error[0], test.failureException) else "error")
        self.record_subtest(test, subtest, outcome, error)
        if error is not None:
            if self.records.get(test.id(), {}).get("outcome") != "error":
                self.record(test, outcome, error_phase(test, error), error)
        super().addSubTest(test, subtest, error)

    def stopTest(self, test):
        # unittest omits addSuccess when a subtest was skipped. Preserve the
        # parent identity and distinguish mixed successful/skipped subtests.
        row = self.records.get(test.id(), {})
        subtests = self.subrecords.get(test.id(), [])
        if row.get("outcome") == "incomplete" and subtests:
            if all(item["phase"] == "fixture" for item in subtests):
                self.record(test, "skipped", "fixture")
            else:
                self.record(test, "skipped" if all(item["outcome"] == "skipped" for item in subtests) else "success")
        super().stopTest(test)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--suite", choices=("tests", "fixed_tests"), required=True)
    parser.add_argument("--record-token", required=True)
    args = parser.parse_args()
    if len(args.record_token) != 32 or any(c not in "0123456789abcdef" for c in args.record_token):
        raise ValueError("Invalid completion token")
    # Capture the emitter before importing target code. The nonce separates the
    # record from ordinary log output; it is not an anti-tampering secret.
    write, flush, encode = sys.__stdout__.write, sys.__stdout__.flush, json.dumps
    report = {"version": 1, "completed": True, "discovered": [], "outcomes": []}
    try:
        suite = unittest.defaultTestLoader.discover(args.suite, top_level_dir=".")
        report["discovered"] = list(identities(suite))
        result = unittest.TextTestRunner(verbosity=2, resultclass=RecordedResult).run(suite)
        report["outcomes"] = list(result.records.values())
        code = 0 if result.wasSuccessful() else 1
    except BaseException as error:
        report["outcomes"] = [{"id": "__harness__", "outcome": "error", "phase": "discovery",
                               "error_type": type(error).__name__}]
        code = 1
    write("\nMIZAN_TEST_REPORT_" + args.record_token + "=" + encode(report, separators=(",", ":")) + "\n")
    flush()
    return code


if __name__ == "__main__":
    raise SystemExit(main())
