import json
from pathlib import Path
import pytest
from mizan.evaluation import run_calibration, validate_splits


def test_repository_split_manifest_is_disjoint():
    path = Path(__file__).resolve().parents[1] / "configs/splits.json"
    validate_splits(json.loads(path.read_text()))


def test_split_leakage_is_rejected():
    with pytest.raises(ValueError, match="both"):
        validate_splits({"development": ["zero_none"], "structural_holdout": ["zero_none"]})


@pytest.mark.parametrize("development", [[], ["zero_none", "zero_none"], "zero_none", [None]])
def test_invalid_split_lists_are_rejected(development):
    with pytest.raises(ValueError):
        validate_splits({"development": development, "structural_holdout": ["index_boundary"]})


def test_calibration_uses_executed_structured_test_results(tmp_path):
    rows = run_calibration(tmp_path)
    assert [row["classification"] for row in rows] == ["behavioral_failure", "passed", "behavioral_failure", "environment_error"]
    assert all(row["check"]["test_report"]["completed"] for row in rows)
