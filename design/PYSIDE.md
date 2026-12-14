# PySide6 from Source (Qt for Python 6.10.2)

## 1. Executive Summary

Consumers that use PySide6 today install the prebuilt manylinux wheels from PyPI
(`PySide6_Essentials`, `PySide6_Addons`, `shiboken6`). These wheels bundle their own Qt and
assume a desktop distribution underneath it. As a result, they are the only reason a container
image has to install xkbcommon, the xcb/X11 extension libraries, Wayland, PulseAudio/ALSA and
NSS.

This plan builds **Shiboken6 and PySide6 from source with Bazel**, against the hermetic Qt
modules in this repository rather than a bundled Qt. A PySide6 module then uses the same
`libcore_shared.so`, `libgui_shared.so`, … as the C++ code, and the same Bazel-built
xkbcommon, libxcb, Wayland and PulseAudio. The only system libraries it needs at run time are
the glibc family and the glvnd/GPU driver libraries.

This is **not** part of the BCR module update PR. It is a separate project, staged so that the
largest risks (the generator, the export surface of our Qt shared libraries, and the declared
generator outputs) are retired first, on the smallest possible slice.

| Component | Upstream location (`pyside-setup`) | What it is |
|---|---|---|
| **ApiExtractor** | `sources/shiboken6_generator/ApiExtractor` | Parses C++ headers through libclang and applies the typesystem XML |
| **shiboken6 generator** | `sources/shiboken6_generator/generator` | Host tool that writes the CPython wrapper sources |
| **libshiboken** | `sources/shiboken6/libshiboken` | Runtime support library for generated bindings |
| **Shiboken module** | `sources/shiboken6/shibokenmodule` | The `shiboken6` Python module |
| **libpyside / libpysideqml** | `sources/pyside6/libpyside`, `libpysideqml` | Signals/slots, properties and QML registration glue |
| **PySide6 modules** | `sources/pyside6/PySide6/<Module>` | Typesystem XML, glue code and per-module CMake source lists |

The upstream paths above are from memory. Phase 0 confirms them against the 6.10.2 sources.

---

## 2. Scope & Sources

**Version**: PySide6 **6.10.2**, the same release as our Qt modules. PySide supports only the
Qt release it was built for, so the two versions move together.

**Sources**: the `pyside-setup-everywhere-src-6.10.2` tarball under
`download.qt.io/official_releases/QtForPython/`, or GitHub's `v6.10.2` tag archive of
`qt/pyside-setup` as a fallback. Phase 0 confirms the URL and pins it in `source.json`.

**Platforms**: Linux x86_64 and aarch64 first (Phases 0–6). macOS and Windows come later
(Phase 7), because the generator must parse headers for the *target* platform, which is a
separate piece of work (§4.4).

**Dependencies**:

| Need | Source |
|---|---|
| libclang (generator only) | `@llvm-project//clang:libclang_static`, from the `llvm` module extension that `@llvm` already uses (LLVM 23.1.2), together with clang's built-in headers (`//clang:builtin_headers_files`). The root module reaches it with `use_extension("@llvm//extensions:llvm.bzl", "llvm")` and `use_repo(llvm, "llvm-project")`, so there is no second LLVM download. |
| Qt | The `<name>_shared` libraries and the public and private headers of our `@qtbase`, `@qtdeclarative`, … modules |
| Python | The `rules_python` hermetic interpreter and `@rules_python//python/cc:current_py_cc_headers`. Modules are built against the **limited API** (`Py_LIMITED_API`, `abi3`), so one build serves every supported Python version. |

**Licenses**: PySide6, libshiboken and libpyside are `LGPL-3.0-only OR GPL-2.0-only OR
GPL-3.0-only`. The shiboken6 generator is GPL-3.0 with the Qt GPL exception: it is a build tool,
and the generated code is not covered by its license. Phase 0 confirms these from the source
headers and records them in `license()` targets, the same way as every other module.

**Out of scope**: QtWebEngine bindings (they need qtwebengine, which this repository does not
build; see PHASE5 §1), and the commercial-only modules.

---

## 3. Design

### 3.1 Modules

Two local-registry modules, following the overlay style of the Qt modules:

- **`@shiboken6`**:
  - `:apiextractor` (static, QtCore plus `libclang_static`)
  - `:shiboken6_generator` (a `cc_binary` that runs as an exec tool)
  - `:libshiboken` (`cc_library` plus `cc_shared_library`, limited API)
  - `:shiboken_module` (`shiboken6.Shiboken`)
  - the `shiboken_bindings` rule (§3.2)
- **`@pyside6`**: `:libpyside`, `:libpysideqml`, one target per PySide6 module (`:QtCore`,
  `:QtGui`, …), and a `:pyside6` `py_library` that assembles the `PySide6/` package
  (`__init__.py`, `_config.py`, `_git_pyside_version.py` and the extension modules).

### 3.2 The `shiboken_bindings` rule

```
shiboken_bindings(
    name = "QtCore_gen",
    typesystem = "PySide6/QtCore/typesystem_core.xml",
    global_header = "PySide6/pyside6_global.h",
    typesystem_deps = [...],   # included typesystems and glue/*.cpp snippets
    deps = ["@qtbase//:core"], # headers come from CcInfo.compilation_context
    flags = ["--enable-pyside-extensions", ...],
)
```

- **Inputs**: the typesystem XML and everything it includes, the global header, the
  transitive Qt headers (taken from `CcInfo`), and clang's built-in headers. Every one is a
  declared input. Remote execution only sends declared inputs, as the `qtmultimedia` shader
  header showed (`qrhitextureformats_p.h`).
- **Parse flags**: the generator must parse the headers exactly as the compiler does.
  `--include-paths`, the defines and the system includes come from the Qt deps'
  `compilation_context`, and the target triple and sysroot from the C++ toolchain (§4.4).
- **Outputs**: one `<class>_wrapper.cpp`/`.h` per wrapped class, plus
  `<module>_module_wrapper.cpp` and `<module>_python.h`. Phase 1 chooses between two options:
  1. **A tree artifact** (`declare_directory`), passed to `cc_library` `srcs`. Bazel expands
     it into one compile action per file, so there is no file list to maintain.
  2. **Explicit lists**, extracted by a script from upstream's per-module CMake `<Module>_SRC`
     lists, with a check that fails when the generator writes an undeclared file or misses a
     declared one.

  Option 1 is preferred. Option 2 is the fallback if tree artifacts cause trouble with remote
  caching or `cc_library`.

### 3.3 Extension modules

The `pyside_module` macro wraps `shiboken_bindings`, a `cc_library` for the generated code and
the module's glue, and a `cc_shared_library` named `<Module>.abi3.so`:

- `dynamic_deps` contains only shared libraries: the Qt `<name>_shared` libraries,
  `libshiboken`, `libpyside` and the extension modules of the modules it depends on. A static
  Qt inside an extension module would give each module its own copy of `QCoreApplication`, of
  the metatype registry and of every other global, so this must be a hard rule (§4.2).
- At run time, Bazel's solib RUNPATH resolves those libraries inside the runfiles of a
  `py_binary`/`py_test`. Relocatable wheels are Phase 6.

### 3.4 Platform plugins and QML modules

Our Qt links plugins in through `qt_static_plugin` importers (for example
`libxcb_qpa_shared.so`); it does not load them at run time from `QT_PLUGIN_PATH`. A Python
process has no C++ `main` that could import them, so:

- `PySide6.QtGui` links an importer for the platform plugins (`xcb`, `wayland`, `offscreen`,
  `minimal`), the image formats and the input-context plugins. This reuses `qt_bazel`'s
  importer pattern, with `linkstatic = True` as in the `qt_static_plugin` fix.
- `PySide6.QtQml`/`QtQuick` likewise link the QML module plugins and their `qmldir` resources,
  so that `import QtQuick` works in a `QQmlApplicationEngine` created from Python.

How a consumer selects which plugins are linked (all of them, or a subset per binary) is an
open question for Phase 3.

---

## 4. Cross-Cutting Decisions and Risks

### 4.1 Export surface of the Qt shared libraries

Generated wrappers subclass Qt classes. On Linux they reach protected members through the
"protected hack" (`#define protected public`), and they call exported, inline and template
code, including `QMetaTypeInterfaceWrapper<T>::metaType` for every wrapped type. They therefore
need roughly the same exported symbols as upstream's `libQt6*.so`.

- Our `_shared` libraries are linked with a `Qt_6` version script and
  `-Bsymbolic-functions`, like upstream, and C++ applications already link against them. That
  is a good sign, but it is not proof.
- **Phase 0 check**: compare `nm -DC --defined-only` of `libcore_shared.so` and
  `libgui_shared.so` against the matching upstream `libQt6Core.so.6` and `libQt6Gui.so.6`, and
  list every missing public or protected symbol.
- If something is missing, fix it in `qt_bazel`, not with workarounds in PySide.

### 4.2 Shared-only linking

Every extension module, `libpyside` and `libshiboken` links Qt only through `dynamic_deps`. A
build test (§6) checks that no Qt object files appear twice in the runtime closure.

### 4.3 libclang version

`@llvm` provides clang 23.1.2, which is newer than any libclang PySide 6.10 was tested
against. Shiboken uses libclang's stable C API, so this will most likely work. Newer clang
releases do sometimes parse templates, defaulted members or attributes differently, and the
generator then reports rejected functions. Phase 0 generates QtCore and compares the
generator's warnings, and the set of wrapped classes and functions, against the upstream
`PySide6_Essentials` wheel. If the differences are not acceptable, the fallback is an older
`llvm-project` built through the same extension.

### 4.4 Target versus exec configuration

The generator runs on the exec platform but must parse headers for the target. On a
Linux→Linux build that is the same, apart from the CPU. Cross builds pass
`--clang-option=--target=<triple>` and the target sysroot and defines from the toolchain.
That is why macOS and Windows are deferred to Phase 7.

### 4.5 Remote execution and determinism

- The generator is a pure function of its declared inputs. It must not embed timestamps or
  absolute paths, or it defeats the remote cache. Phase 0 checks this by building twice in
  different output bases and comparing the outputs byte for byte.
- `libclang_static` is a large one-off compile that the remote cache absorbs, and it is only
  built for the exec platform.

### 4.6 Local registry caching

As in PHASE5 §4.3: run `bazel shutdown` after editing anything under `modules/shiboken6/` or
`modules/pyside6/`.

---

## 5. Phases

Each phase ends with an exit criterion that a CI job checks.

### Phase 0: Feasibility spike

- Pin the 6.10.2 sources and confirm the upstream layout and licenses (§1, §2).
- Build `:apiextractor` and `:shiboken6_generator` against `@qtbase//:core` and
  `libclang_static`.
- Run the generator on a trivial typesystem, then on `PySide6.QtCore`, and only keep the
  output (nothing is compiled yet).
- Run the export-surface comparison (§4.1), the libclang comparison (§4.3) and the
  determinism check (§4.5).

**Exit**: the generator runs on a remote executor and produces byte-identical QtCore wrappers
on two machines. A written list of missing Qt exports and rejected functions exists, even if it
is empty.

### Phase 1: Shiboken runtime and its own tests

- Build `:libshiboken` and `:shiboken_module` (limited API), and the `shiboken_bindings` rule
  with the output strategy decided in §3.2.
- Port Shiboken's own binding tests (the `minimal`, `sample` and `other` libraries), which
  exercise the whole generate→compile→import pipeline without Qt.

**Exit**: `import shiboken6` works and the ported Shiboken tests pass as `py_test`s on the
hermetic Python.

### Phase 2: libpyside and PySide6.QtCore

- Build `:libpyside`, the `pyside_module` macro and `PySide6.QtCore`, together with the
  `PySide6` package skeleton.
- Port the relevant `sources/pyside6/tests/QtCore` tests.

**Exit**: from Python, the tests can:
- subclass `QObject`;
- use signals and slots, including cross-thread connections;
- use `Property`, enums and flags;
- run `QTimer` on a `QCoreApplication` event loop;
- use `QSettings`, `QJsonDocument` and `QRegularExpression`.

### Phase 3: GUI stack

- Build `QtGui`, `QtWidgets`, `QtOpenGL`, `QtOpenGLWidgets`, `QtSvg`, `QtNetwork`, `QtDBus`,
  `QtConcurrent`, `QtXml`, `QtSql`, `QtPrintSupport` and `QtTest`.
- Add the platform plugin importer (§3.4).
- Run widget and painting tests with `QT_QPA_PLATFORM=offscreen`, plus one test per real
  platform plugin (`xcb` against Xvfb, `wayland` against a headless compositor) where CI can
  provide one.

**Exit**:
- The runtime closure check (§6) passes: nothing outside glibc and glvnd is loaded from the
  system.
- A Widgets smoke test runs in the bare `rbe-ubuntu24-04` image, with only the glvnd runtime
  added.

### Phase 4: QML and Quick

- Build `:libpysideqml`, `QtQml`, `QtQuick`, `QtQuickControls2`, `QtQuickWidgets` and
  `QtQuick3D`, plus the QML plugin and resource linking (§3.4).

**Exit**:
- Python-defined types registered with `@QmlElement` are usable from QML.
- A `QQmlApplicationEngine` loads a QML file that imports `QtQuick` and `QtQuick.Controls`,
  offscreen.

### Phase 5: Remaining modules, driven by demand

Build the modules that consumers actually import first, for example `QtMultimedia` (which uses
our PulseAudio, ALSA and FFmpeg), `QtCharts`, `QtDataVisualization`, `QtGraphs`, `Qt3D*`,
`QtSerialPort`, `QtPositioning`, `QtWebSockets` and `QtRemoteObjects`. Each one needs a typesystem,
a target and its ported tests.

**Exit**: every module the consuming projects use is built and tested.

### Phase 6: Packaging and adoption

- **Bazel consumers**: `bazel_dep(name = "pyside6")` and a `py_library` dependency.
- **pip consumers** (optional): a `py_wheel` that places the extension modules and their Qt
  `_shared` libraries in one directory with `$ORIGIN` RUNPATHs, like upstream's wheel layout.
- **Type stubs**: generate the `.pyi` files with Shiboken's stub generator, which imports the
  built modules at build time.
- **Adopt**: switch a consuming project to these targets and remove xkbcommon, xcb/X11,
  Wayland, PulseAudio/ALSA and NSS from its image.

**Exit**: one consuming project runs on the slimmed image.

### Phase 7: macOS and Windows

Target-platform parsing (§4.4), frameworks on macOS, and on Windows: `.pyd` naming, MinGW, and
avoiding the protected hack (`--avoid-protected-hack`, as upstream does with MSVC).

**Exit**: the Phase 2–4 tests pass on the Phase 3 platform matrix.

### Phase 8: BCR upstreaming

Once `qt_bazel` and the Qt modules are in the BCR, submit `shiboken6` and `pyside6` (see the
BCR upstreaming plan).

---

## 6. Verification Strategy

| Check | What it proves |
|---|---|
| Ported upstream tests (`shiboken6/tests`, `pyside6/tests/<Module>`) as `py_test` | The bindings behave like upstream's, module by module |
| **Runtime closure test** | Walks `DT_NEEDED` of every `.so` in a test's runfiles and fails if any library outside an allow-list (the glibc family and `libGL`/`libEGL`/`libGLX`/`libOpenGL`) would come from the system. The C++ runtime (`libc++`, `libc++abi`, `libunwind`) comes from `@llvm` in the runfiles, so it is not on the list. This is the test that actually proves the image no longer needs xkbcommon, xcb, Wayland, PulseAudio or NSS. |
| **Single-Qt test** | Imports several PySide6 modules and checks that they share one `QCoreApplication` and one metatype registry: `id()`s and registered type ids agree across modules |
| Generator determinism | Two clean builds produce byte-identical wrappers (§4.5) |
| Wrap-coverage diff | The classes and functions wrapped here match the upstream wheel for each module, apart from documented exceptions (§4.3) |

---

## 7. Open Questions

1. Generator outputs: a tree artifact or explicit lists (§3.2). Decided in Phase 1.
2. Plugin selection for Python consumers: link every plugin, or let each consumer choose
   (§3.4). Decided in Phase 3.
3. Whether the clang 23 differences in wrap coverage are acceptable (§4.3). Measured in
   Phase 0.
4. Missing Qt exports found in Phase 0 (§4.1), each fixed in `qt_bazel`.
5. Whether a pip wheel is needed at all, or only Bazel consumers matter (Phase 6).
