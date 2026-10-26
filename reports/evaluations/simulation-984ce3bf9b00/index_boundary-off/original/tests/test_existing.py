import unittest
from sequence import get_item

class ExistingTests(unittest.TestCase):
    def test_first_and_last(self):
        self.assertEqual(get_item([10, 20], 0), 10)
        self.assertEqual(get_item([10, 20], 1), 20)
    def test_negative(self):
        self.assertIsNone(get_item([10], -1))
