"""Runtime closure check for PySide6 (design/PYSIDE.md §6).

Starting from every extension module (*.abi3.so) in this test's runfiles,
follows DT_NEEDED and checks that each entry is either another shared object
in the runfiles or on a small allow-list of system libraries: the glibc
family and the glvnd libraries (whose vendor driver must come from the
system). Anything else
(xkbcommon, xcb, Wayland, fontconfig, the C++ runtime, ...) would have to be
installed on the host, which is what the Bazel build is meant to avoid.

Then imports every PySide6 module, so the loader resolves the closure for
real.
"""

import importlib
import os
import struct
import unittest

ALLOWED_SYSTEM_LIBS = {
    # glibc
    "ld-linux-x86-64.so.2",
    "ld-linux-aarch64.so.1",
    "libc.so.6",
    "libdl.so.2",
    "libm.so.6",
    "libpthread.so.0",
    "libresolv.so.2",
    "librt.so.1",
    "libutil.so.1",
    # glvnd
    "libEGL.so.1",
    "libGL.so.1",
    "libGLX.so.0",
    "libOpenGL.so.0",
}

_DT_NEEDED = 1
_DT_SONAME = 14
_SHT_DYNAMIC = 6


def _read_dynamic(path):
    """Returns (soname, [needed]) of a 64-bit little-endian ELF file, or None
    if `path` is not one."""
    with open(path, "rb") as f:
        data = f.read()
    if data[:4] != b"\x7fELF" or data[4] != 2 or data[5] != 1:
        return None
    shoff, = struct.unpack_from("<Q", data, 0x28)
    shentsize, shnum = struct.unpack_from("<HH", data, 0x3A)
    sections = [
        struct.unpack_from("<IIQQQQIIQQ", data, shoff + i * shentsize)
        for i in range(shnum)
    ]
    for sh in sections:
        if sh[1] != _SHT_DYNAMIC:
            continue
        dyn_off, dyn_size, strtab = sh[4], sh[5], sections[sh[6]]
        str_off = strtab[4]

        def string(offset):
            end = data.index(b"\0", str_off + offset)
            return data[str_off + offset:end].decode()

        soname, needed = None, []
        for i in range(0, dyn_size, 16):
            tag, val = struct.unpack_from("<qQ", data, dyn_off + i)
            if tag == _DT_NEEDED:
                needed.append(string(val))
            elif tag == _DT_SONAME:
                soname = string(val)
        return soname, needed
    return None, []


def _runfiles_dir():
    for var in ("RUNFILES_DIR", "TEST_SRCDIR"):
        if os.environ.get(var):
            return os.environ[var]
    raise unittest.SkipTest("not run under Bazel")


class RuntimeClosureTest(unittest.TestCase):
    def test_needed_libraries_are_in_runfiles_or_allowed(self):
        libs = {}
        for root, _, files in os.walk(_runfiles_dir(), followlinks=True):
            for name in files:
                if ".so" not in name:
                    continue
                path = os.path.join(root, name)
                info = _read_dynamic(path)
                if info is not None:
                    libs[path] = info

        provided = {}
        for path, (soname, _) in sorted(libs.items()):
            provided.setdefault(os.path.basename(path), path)
            if soname:
                provided.setdefault(soname, path)

        # The Python interpreter's own libraries are not followed: only what
        # the PySide6 and Shiboken modules load.
        todo = sorted(p for p in libs if p.endswith(".abi3.so"))
        self.assertGreater(len(todo), 10, "PySide6 modules not in runfiles")

        seen, missing = set(), {}
        while todo:
            path = todo.pop()
            if path in seen:
                continue
            seen.add(path)
            for lib in libs[path][1]:
                if lib in provided:
                    todo.append(provided[lib])
                elif lib not in ALLOWED_SYSTEM_LIBS:
                    missing.setdefault(lib, []).append(os.path.basename(path))
        self.assertEqual(missing, {}, "libraries that would come from the system")

    def test_modules_loading_qtgui_record_glvnd(self):
        # Python loads extension modules with RTLD_NOW, and libgui_shared.so
        # leaves its EGL/GL symbols to whoever loads it: every module whose
        # closure contains it must record libEGL.so.1 itself.
        libs = {}
        for root, _, files in os.walk(_runfiles_dir(), followlinks=True):
            for name in files:
                if ".so" in name:
                    info = _read_dynamic(os.path.join(root, name))
                    if info is not None:
                        libs.setdefault(name, info)
                        if info[0]:
                            libs.setdefault(info[0], info)

        def closure(name):
            seen, todo = set(), [name]
            while todo:
                n = todo.pop()
                if n in seen or n not in libs:
                    continue
                seen.add(n)
                todo += libs[n][1]
            return seen

        missing = []
        for name, (_, needed) in sorted(libs.items()):
            if name.endswith(".abi3.so") and "libgui_shared.so" in closure(name):
                if "libEGL.so.1" not in needed:
                    missing.append(name)
        self.assertEqual(missing, [])

    def test_each_module_imports_alone(self):
        # In a fresh interpreter each: importing every module in one process
        # hides a module that only works after another one was imported.
        import subprocess
        import sys

        import PySide6

        for name in PySide6.__all__:
            with self.subTest(module=name):
                result = subprocess.run(
                    [sys.executable, "-c", "import PySide6." + name],
                    capture_output=True,
                    text=True,
                    # The py_test launcher's import path is not inherited.
                    env=dict(os.environ, PYTHONPATH=os.pathsep.join(sys.path)),
                )
                self.assertEqual(result.returncode, 0, result.stderr[-2000:])

    def test_all_modules_import(self):
        import PySide6

        for name in PySide6.__all__:
            with self.subTest(module=name):
                importlib.import_module("PySide6." + name)


if __name__ == "__main__":
    unittest.main()
