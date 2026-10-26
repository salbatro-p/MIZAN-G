import unittest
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
