import unittest
from settings import choose_timeout

class ExistingTests(unittest.TestCase):
    def test_none_uses_default(self):
        self.assertEqual(choose_timeout(None), 30)
    def test_explicit_positive_preserved(self):
        self.assertEqual(choose_timeout(7), 7)
