import unittest

import timebox


class TestPackage(unittest.TestCase):
    def test_package_has_a_docstring(self) -> None:
        self.assertTrue(timebox.__doc__)
