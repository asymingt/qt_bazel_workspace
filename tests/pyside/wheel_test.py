"""Phase 6 acceptance test: standalone shiboken6 and PySide6 PEP 427 wheels.

Unpacks both built wheels into a clean temporary site-packages directory and
imports shiboken6 + PySide6.QtCore / QtGui / QtWidgets from a fresh Python
subprocess with no Bazel runfiles on sys.path or LD_LIBRARY_PATH.
"""

import os
import subprocess
import sys
import tempfile
import unittest
import zipfile


def _find_wheel(env_var: str) -> str:
    rel = os.environ[env_var]
    for base in (os.environ.get("RUNFILES_DIR"), os.environ.get("TEST_SRCDIR"), "."):
        if not base:
            continue
        for candidate in (os.path.join(base, rel), os.path.join(base, "_main", rel)):
            if os.path.exists(candidate):
                return candidate
    if os.path.exists(rel):
        return rel
    raise FileNotFoundError(f"Could not locate wheel for {env_var}={rel!r}")


class WheelTest(unittest.TestCase):
    def test_wheels_unpack_and_import_standalone(self):
        shiboken_whl = _find_wheel("SHIBOKEN_WHEEL")
        pyside_whl = _find_wheel("PYSIDE_WHEEL")

        with tempfile.TemporaryDirectory(dir=os.environ.get("TEST_TMPDIR")) as tmp:
            for whl in (shiboken_whl, pyside_whl):
                with zipfile.ZipFile(whl) as zf:
                    names = zf.namelist()
                    self.assertTrue(any(n.endswith(".dist-info/METADATA") for n in names), whl)
                    self.assertTrue(any(n.endswith(".dist-info/WHEEL") for n in names), whl)
                    self.assertTrue(any(n.endswith(".dist-info/RECORD") for n in names), whl)
                    zf.extractall(tmp)

            env = {
                "PATH": os.environ.get("PATH", ""),
                "PYTHONPATH": tmp,
                "PYTHONNOUSERSITE": "1",
                "QT_QPA_PLATFORM": "offscreen",
            }
            if sys.platform == "win32":
                for var in ("SYSTEMROOT", "WINDIR", "TEMP", "TMP"):
                    if var in os.environ:
                        env[var] = os.environ[var]

            code = (
                "import os, shiboken6, PySide6\n"
                "from shiboken6 import Shiboken\n"
                "from PySide6.QtCore import QCoreApplication, qVersion\n"
                "from PySide6.QtWidgets import QApplication, QPushButton\n"
                "assert shiboken6.__file__.startswith(os.environ['PYTHONPATH']), shiboken6.__file__\n"
                "assert PySide6.__file__.startswith(os.environ['PYTHONPATH']), PySide6.__file__\n"
                "app = QApplication([])\n"
                "btn = QPushButton('ok')\n"
                "assert btn.text() == 'ok'\n"
                "assert qVersion().startswith('6.')\n"
            )
            res = subprocess.run(
                [sys.executable, "-s", "-c", code],
                env=env,
                capture_output=True,
                text=True,
            )
            self.assertEqual(res.returncode, 0, f"stdout:\n{res.stdout}\nstderr:\n{res.stderr}")


if __name__ == "__main__":
    unittest.main()
