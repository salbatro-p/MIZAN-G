import unittest
from settings import choose_timeout

class RequirementTests(unittest.TestCase):
    def test_zero_is_preserved(self):
        self.assertEqual(choose_timeout(0), 0)
    def test_negative_and_custom_default(self):
        self.assertEqual(choose_timeout(-1), -1)
        self.assertEqual(choose_timeout(None, 50), 50)
