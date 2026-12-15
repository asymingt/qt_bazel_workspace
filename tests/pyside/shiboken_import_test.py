"""Checks that the shiboken6 package built from source imports and works."""

import unittest

import shiboken6
from shiboken6 import Shiboken


class ShibokenImportTest(unittest.TestCase):
    def test_version(self):
        self.assertEqual(shiboken6.__version__, "6.10.2")
        self.assertEqual(shiboken6.__version_info__[:3], (6, 10, 2))

    def test_extension_module(self):
        # Built for the limited API, as upstream wheels are.
        self.assertTrue(Shiboken.__file__.endswith("Shiboken.abi3.so"), Shiboken.__file__)
        for name in ("isValid", "wrapInstance", "getCppPointer", "delete",
                     "ownedByPython", "createdByPython", "dump"):
            self.assertTrue(hasattr(Shiboken, name), name)

    def test_is_valid_on_plain_object(self):
        # Non-wrapper objects are reported valid (shibokenmodule.cpp).
        self.assertTrue(Shiboken.isValid(object()))


if __name__ == "__main__":
    unittest.main()
