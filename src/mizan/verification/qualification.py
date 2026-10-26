"""Decisions use completed structured unittest evidence, never log keywords."""
import hashlib
from collections import Counter


_OUTCOMES = {"success", "failure", "error", "skipped", "expected_failure", "unexpected_success", "incomplete"}
_EXCLUDED = {"skipped", "expected_failure"}


def _valid_outcome(item, *, subtest=False) -> bool:
    return (isinstance(item, dict) and isinstance(item.get("id"), str) and bool(item["id"])
            and item.get("outcome") in _OUTCOMES
            and item.get("phase", "test" if subtest else None) in {"test", "fixture", "discovery"}
            and (item.get("error_type") is None or isinstance(item["error_type"], str)))


def valid_report(report) -> bool:
    if not isinstance(report, dict) or report.get("version") != 1 or report.get("completed") is not True:
        return False
    discovered, outcomes = report.get("discovered"), report.get("outcomes")
    if (not isinstance(discovered, list) or not isinstance(outcomes, list)
            or not all(isinstance(item, str) and item for item in discovered)
            or len(set(discovered)) != len(discovered)):
        return False
    for item in outcomes:
        if not _valid_outcome(item):
            return False
        subtests = item.get("subtests", [])
        if not isinstance(subtests, list) or not all(_valid_outcome(subtest, subtest=True) for subtest in subtests):
            return False
    return len({item["id"] for item in outcomes}) == len(outcomes)


def _excluded(rows) -> Counter:
    # Include the category so replacing a known expected failure with a skip
    # does not silently disable the previously executed test.
    return Counter((row["id"], row["outcome"]) for row in rows if row["outcome"] in _EXCLUDED)


def _same_inventory(report, before) -> bool:
    if set(report["discovered"]) != set(before["discovered"]):
        return False
    rows, earlier = report["outcomes"], {row["id"]: row for row in before["outcomes"]}
    if not _excluded(rows) <= _excluded(before["outcomes"]):
        return False
    for row in rows:
        old = earlier.get(row["id"])
        if old is None:
            return False
        subtests, old_subtests = row.get("subtests", []), old.get("subtests", [])
        if (Counter(item["id"] for item in subtests) != Counter(item["id"] for item in old_subtests)
                or not _excluded(subtests) <= _excluded(old_subtests)):
            return False
    return True


def classify_check(result: dict, *, baseline: dict | None = None) -> str:
    if result.get("container_cleanup", {}).get("confirmed") is False:
        return "cleanup_failed"
    if result["status"] != "finished":
        return result["status"]
    report = result.get("test_report")
    if not valid_report(report):
        return "incomplete_report"
    rows = report["outcomes"]
    evidence = rows + [subtest for row in rows for subtest in row.get("subtests", [])]
    if any((item.get("phase", "test") != "test" and item["outcome"] != "success") or
           (item["outcome"] == "error" and item["error_type"] in {"ImportError", "ModuleNotFoundError", "SyntaxError"}) for item in evidence):
        return "environment_error"
    if not report["discovered"]:
        return "no_tests"
    if (set(report["discovered"]) != {item["id"] for item in rows}
            or any(item["outcome"] == "incomplete" for item in evidence)):
        return "incomplete_report"
    skipped = {item["id"] for item in rows if item["outcome"] == "skipped"}
    if len(skipped) == len(rows):
        return "all_skipped"
    if all(item["outcome"] in _EXCLUDED for item in rows):
        return "no_verified_tests"
    if baseline is not None:
        before = baseline.get("test_report")
        if not valid_report(before):
            return "incomplete_report"
        if not _same_inventory(report, before):
            return "test_inventory_changed"
    if any(item["outcome"] == "error" for item in rows):
        return "application_error"
    if any(item["outcome"] in {"failure", "unexpected_success"} for item in rows):
        return "behavioral_failure"
    return "passed" if result["returncode"] == 0 else "execution_error"


def qualify_test(code: str, result: dict, *, semantic_source: str) -> dict:
    classification = classify_check(result)
    # Generic model-produced semantic claims need human/repository-backed validation.
    supported = semantic_source == "fixture_contract"
    qualified = supported and classification == "behavioral_failure"
    return {
        "qualified": qualified,
        "sha256": hashlib.sha256(code.encode()).hexdigest(),
        "classification": classification,
        "semantic_source": semantic_source,
        "reason": "Behavioral assertion fails on original and is supported by fixture contract" if qualified else
                  "Test cannot veto candidates: missing trusted semantic grounding or not a behavioral failure",
    }
