"""Auditable deterministic examples, not an evaluated model or benchmark."""

ZERO_ORIGINAL = '''def choose_timeout(value, default=30):
    """Use the default only when value is None. Zero disables waiting."""
    return value or default
'''
ZERO_CORRECT = '''def choose_timeout(value, default=30):
    """Use the default only when value is None. Zero disables waiting."""
    return default if value is None else value
'''
ZERO_PARTIAL = '''def choose_timeout(value, default=30):
    """Use the default only when value is None. Zero disables waiting."""
    return 0 if value == 0 else default
'''
ZERO_TESTS = '''import unittest
from settings import choose_timeout

class ExistingTests(unittest.TestCase):
    def test_none_uses_default(self):
        self.assertEqual(choose_timeout(None), 30)
    def test_explicit_positive_preserved(self):
        self.assertEqual(choose_timeout(7), 7)
'''
ZERO_GENERATED = '''import unittest
from settings import choose_timeout

class RequirementTests(unittest.TestCase):
    def test_zero_is_preserved(self):
        self.assertEqual(choose_timeout(0), 0)
    def test_negative_and_custom_default(self):
        self.assertEqual(choose_timeout(-1), -1)
        self.assertEqual(choose_timeout(None, 50), 50)
'''
BOUNDARY_ORIGINAL = '''def get_item(items, index):
    """Return the item for 0 <= index < len(items), otherwise None."""
    if 0 <= index <= len(items):
        return items[index]
    return None
'''
BOUNDARY_CORRECT = BOUNDARY_ORIGINAL.replace("index <= len(items)", "index < len(items)")
BOUNDARY_PARTIAL = BOUNDARY_ORIGINAL.replace("0 <= index <= len(items)", "0 < index < len(items)")
BOUNDARY_TESTS = '''import unittest
from sequence import get_item

class ExistingTests(unittest.TestCase):
    def test_first_and_last(self):
        self.assertEqual(get_item([10, 20], 0), 10)
        self.assertEqual(get_item([10, 20], 1), 20)
    def test_negative(self):
        self.assertIsNone(get_item([10], -1))
'''
BOUNDARY_GENERATED = '''import unittest
from sequence import get_item

class RequirementTests(unittest.TestCase):
    def test_upper_boundary(self):
        try:
            result = get_item([10], 1)
        except IndexError:
            self.fail("index equal to length must return None")
        self.assertIsNone(result)
    def test_empty(self):
        try:
            result = get_item([], 0)
        except IndexError:
            self.fail("empty input must return None")
        self.assertIsNone(result)
'''

FIXTURES = {
    "zero_none": {
        "files": {"settings.py": ZERO_ORIGINAL, "tests/__init__.py": "", "tests/test_existing.py": ZERO_TESTS,
                  "README.md": "# Zero versus None\nUse the default only when the value is None. Preserve zero, negative, and positive values.\n"},
        "source": "settings.py", "test": ZERO_GENERATED,
        "candidates": [ZERO_CORRECT, ZERO_PARTIAL],
        "issue": "Use the default only when timeout is None; preserve zero and every explicit numeric value.",
    },
    "index_boundary": {
        "files": {"sequence.py": BOUNDARY_ORIGINAL, "tests/__init__.py": "", "tests/test_existing.py": BOUNDARY_TESTS,
                  "README.md": "# Index boundary\nReturn the indexed value for 0 <= index < len(items); return None otherwise, including empty sequences.\n"},
        "source": "sequence.py", "test": BOUNDARY_GENERATED,
        "candidates": [BOUNDARY_CORRECT, BOUNDARY_PARTIAL],
        "issue": "Return None outside valid index bounds, including index equal to length and empty sequences; preserve valid items.",
    },
}


def identify_fixture(files: dict[str, str]) -> str | None:
    for name, fixture in FIXTURES.items():
        if files == fixture["files"]:
            return name
    return None


def validate_trusted_workspace(files: dict[str, str], fixture_name: str, *, generated_test: str | None = None) -> None:
    fixture = FIXTURES[fixture_name]
    expected = dict(fixture["files"])
    source = fixture["source"]
    if files.get(source) not in [expected[source], *fixture["candidates"]]:
        raise ValueError("Host runner only accepts audited fixture source and deterministic fixture candidates")
    expected[source] = files[source]
    if generated_test is not None:
        if generated_test != fixture["test"]:
            raise ValueError("Host runner only accepts the audited fixture verification test")
        expected["fixed_tests/__init__.py"] = ""
        expected["fixed_tests/test_requirements.py"] = generated_test
    if files != expected:
        raise ValueError("Workspace differs from the trusted fixture allowlist")
