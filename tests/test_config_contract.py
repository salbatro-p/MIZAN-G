"""The same configuration acceptance cases must pass Python and Lab validation."""
import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from mizan.core import RunConfig


CASES_FILE = Path(__file__).resolve().parents[1] / "configs" / "validation-cases.json"
CASES = json.loads(CASES_FILE.read_text(encoding="utf-8"))


@pytest.mark.parametrize("case", CASES, ids=lambda case: case["name"])
def test_shared_configuration_contract(case):
    # The fixture format is shared with scripts/lab-state-check.mjs.
    if case["valid"]:
        normalized = RunConfig(**case["input"]).model_dump()
        for key, expected in case.get("normalized", {}).items():
            assert normalized[key] == expected, case["name"]
    else:
        with pytest.raises(ValidationError):
            RunConfig(**case["input"])
