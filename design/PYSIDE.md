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
| **ApiExtractor** | `sources/shiboken6/ApiExtractor` | Parses C++ headers through libclang and applies the typesystem XML |
| **shiboken6 generator** | `sources/shiboken6/generator` | Host tool that writes the CPython wrapper sources |
| **libshiboken** | `sources/shiboken6/libshiboken` | Runtime support library for generated bindings |
| **Shiboken module** | `sources/shiboken6/shibokenmodule` | The `shiboken6` Python module |
| **libpyside / libpysideqml** | `sources/pyside6/libpyside`, `libpysideqml` | Signals/slots, properties and QML registration glue |
| **PySide6 modules** | `sources/pyside6/PySide6/<Module>` | Typesystem XML, glue code and per-module CMake source lists |

The paths above are confirmed against the 6.10.2 source tarball.

---

## 2. Scope & Sources

**Version**: PySide6 **6.10.2**, the same release as our Qt modules. PySide supports only the
Qt release it was built for, so the two versions move together.

**Sources**: `download.qt.io/official_releases/QtForPython/pyside6/PySide6-6.10.2-src/pyside-setup-everywhere-src-6.10.2.tar.xz`
(SHA-256 `05eec38b…cb7400`, matching Qt's published hash), pinned in
`modules/shiboken6/6.10.2/source.json`.

**Platforms**: Linux x86_64 and aarch64 first (Phases 0–6). macOS and Windows come later
(Phase 7), because the generator must parse headers for the *target* platform, which is a
separate piece of work (§4.4).

**Dependencies**:

| Need | Source |
|---|---|
| libclang (generator only) | `@llvm-project//clang:libclang_static`, from the `llvm` module extension that `@llvm` already uses (LLVM 21.1.8, pinned by the root module's `llvm.version`), together with clang's built-in headers (`//clang:builtin_headers_files`). The root module reaches it with `use_extension("@llvm//extensions:llvm.bzl", "llvm")` and `use_repo(llvm, "llvm-project")`, so there is no second LLVM download. |
| Qt | The `<name>_shared` libraries and the public and private headers of our `@qtbase`, `@qtdeclarative`, … modules |
| Python | The `rules_python` hermetic interpreter and `@rules_python//python/cc:current_py_cc_headers`. Modules are built against the **limited API** (`Py_LIMITED_API`, `abi3`), so one build serves every supported Python version. |

**Licenses** (confirmed from the SPDX headers): PySide6, libshiboken and libpyside are
`LicenseRef-Qt-Commercial OR LGPL-3.0-only OR GPL-2.0-only OR GPL-3.0-only`. ApiExtractor and
the shiboken6 generator are `LicenseRef-Qt-Commercial OR GPL-3.0-only WITH
Qt-GPL-exception-1.0`: they are build tools, and the generated code is not covered by their
license. Both are recorded as `license()` targets.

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

The root module pins LLVM 21.1.8 (`llvm.version`), so libclang is the same release as the
toolchain's clang. That is newer than the libclang PySide 6.10's wheels are built with. Shiboken uses libclang's stable C API, so this will most likely work. Newer clang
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

#### Phase 0 results (2026-12-14)

What was built:

- `modules/shiboken6`: `:apiextractor` and `:shiboken6_generator`, plus the
  `shiboken_generate` rule in `shiboken.bzl`.
- `modules/pyside6`: the `QtCore_global.h` genrule and `:QtCore_generated`.
- `//tests/pyside:minimal_generated` and `//tests/pyside:qtcore_generated`. Both are `manual`,
  so CI's `//...` does not build libclang yet.

Results:

- **Generator.** It runs on the remote executor and links only `libcore_shared.so` and glibc.
  It parses with the hermetic toolchain's include directories only, with no host
  `/usr/include`.
- **QtCore.** All 190 `*_wrapper.cpp` files that upstream's `QtCore/CMakeLists.txt` lists for
  Linux are generated: no files are missing and there are no extras. The rejected classes are
  Qt internals (`QPrivateSignal`, atomics, `QArrayData`, ...).
- **Wrap coverage (§4.3).** This compares the methods in the generated method tables with the
  upstream `PySide6_Essentials` 6.10.2 wheel's `QtCore.pyi`. The result is 2,936 methods in
  175 classes, plus the 5 `QtCoreHelper` classes, and they are identical. libclang 21 causes no
  differences, which answers Open Question 3.
- **Determinism (§4.5).** Generation was not deterministic as shipped, for two reasons:
  - Opaque-container registrations were emitted in QHash order, and that hash is keyed by
    type-entry pointers.
  - The "Wrappers providing overrides" includes came from a `QSet`. Its order follows
    insertion order, which in turn depends on pointer-keyed data.

  `QT_HASH_SEED=0` does not fix either problem. `patches/deterministic_output.patch` sorts
  both. After the patch, three uncached remote runs of QtCore are byte-identical. This is
  worth reporting upstream.
- **Export surface (§4.1).** `libcore_shared.so` and `libgui_shared.so` were compared against
  the wheel's `libQt6Core.so.6` and `libQt6Gui.so.6`, after normalising libstdc++ names to
  libc++ names. No `typeinfo` or `vtable` symbols are missing, and no public API is missing.
  The differences are:
  - lambda thunks, guard variables and `inline constexpr` template statics that GCC exports
    and clang emits in each user;
  - the `qt_version_tag*` symbols (we define `QT_NO_VERSION_TAGGING`);
  - two private-private functions: `QObjectPrivate::ConnectionData::deleteOrphaned` and
    `QFactoryLoader::Private::updateSinglePath`. PySide does not include their headers.

  Nothing needs fixing in `qt_bazel` for QtCore or QtGui.
- **New risk: the C++ runtime is static and re-exported.** `libcore_shared.so` statically
  links libc++ and libc++abi and exports them under `Qt_6`: `operator new`, `__cxa_throw` and
  about 970 `std::__1` symbols. It also exports about 6,100 ICU symbols. Every `_shared`
  library and every extension module will therefore carry its own copy of the C++ runtime.
  §6's runtime-closure test assumed a shared libc++ in the runfiles. Phase 1 must decide
  between two options:
  - a shared libc++ for the whole closure, if `@llvm` can provide one;
  - static per-DSO copies with hidden visibility, plus a test that throws a C++ exception
    across `libshiboken`/`libcore_shared` and catches it in the other.

  Upstream wheels avoid this because they use the system libstdc++.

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

#### Phases 1–3 results (2026-12-14)

All tests below run on RBE, in an image that is `rbe-ubuntu24-04` plus the glvnd runtime
(`libegl1`, `libgl1`, `libglx0`, `libopengl0`) and Mesa's software driver.

| Phase | Tests | Result |
|---|---|---|
| 1 | `@shiboken6//sources/shiboken6/tests` (minimal, sample, smart, other), `//tests/pyside:shiboken_import_test` | 154/154 + 1 pass |
| 2 | `//tests/pyside:qtcore_test` | pass |
| 3 | `@pyside6//sources/pyside6/tests`: QtCore, QtDBus, QtGui, QtNetwork, QtOpenGL, QtPrintSupport, QtSql, QtSvg, QtTest, QtWidgets, QtXml, registry, signals, support | 398/398 pass |
| 3 | `//tests/pyside:widgets_test` (offscreen widgets, QTest input, painting, JPEG, SVG, SQLite, XML), `//tests/pyside:runtime_closure_test` | pass |

Findings:
- **Test bindings need default visibility.** libsample, libother and the other test libraries
  use an empty `*_IMPORT` macro. With `-fvisibility=hidden`, a binding gets its own private
  copy of their typeinfo, and with libc++, which compares `type_info` by address,
  `dynamic_cast` across the DSOs fails. The Shiboken test bindings are built with
  `-fvisibility=default`. PySide is unaffected because `Q_DECL_IMPORT` is
  `visibility("default")`.
- **GL libraries are declared by the modules.** `@qtbase//:gui_shared` links the glvnd stubs
  with `--as-needed`. It never records `DT_NEEDED` on `libEGL.so.1` or `libGL.so.1`, and
  relies on lazy binding. Python `dlopen`s extension modules with `RTLD_NOW`, so every
  module that loads QtGui records those two libraries itself, exactly as upstream's
  `libQt6Gui` does. The stubs come from `@libglvnd//:libdir` and are used only at link time.
- **Plugins are linked statically.** `PySide6.QtGui` links the offscreen, xcb, Wayland and
  image format plugins, and `PySide6.QtSql` links `qsqlite`.
- **Tests that need a real windowing system** (an X display, native events or a GL context)
  are tagged `manual` in `EXPECTED_FAILURES`. So is `registry/existence_test`, which needs
  the PyPI `distro` package. The Xvfb and headless-Wayland variants are still to do.
- **Platform-conditional tests** (`if(WIN32)` and similar in upstream's CMake) use
  `target_compatible_with`.

### Phase 4: QML and Quick

- Build `:libpysideqml`, `QtQml`, `QtQuick`, `QtQuickControls2`, `QtQuickWidgets` and
  `QtQuick3D`, plus the QML plugin and resource linking (§3.4).

**Exit**:
- Python-defined types registered with `@QmlElement` are usable from QML.
- A `QQmlApplicationEngine` loads a QML file that imports `QtQuick` and `QtQuick.Controls`,
  offscreen.

#### Phase 4 results (2026-12-14)

- `libpysideqml` (`libpyside6qml.abi3.so.6.10`) builds, and so do `QtQml`, `QtQuick`,
  `QtQuickControls2`, `QtQuickWidgets` and `QtQuick3D`.
- `//tests/pyside:qml_test` passes. A Python `@QmlElement` type is created by QML that
  imports `QtQuick`, `QtQuick.Controls` and `QtQuick.Layouts`, loaded by a
  `QQmlApplicationEngine` offscreen. Only `QtGui` and `QtQml` are imported.
- Upstream's `tests/QtQml` passes: 35/35. In total, `//tests/pyside:pyside_tests` gives
  436/436, with 1 platform skip.

Findings:
- **All QML module plugins are linked into `PySide6.QtQml`.** That covers QtQml, QtQuick and
  its add-ons, QtQuick.Controls with its portable styles, Dialogs, Qt.labs and QtQuick3D.
  - A static plugin registers when the shared object containing it is loaded. Typical
    programs import only `QtGui` and `QtQml` before loading QML.
  - A static plugin must be linked into exactly one shared object. The QtQuick3D plugins
    depend statically on the QtQuick ones, so linking them into `PySide6.QtQuick3D` as well
    aborts with "Cannot add multiple registrations for QtQuick.Window".
  - The cost is that `import PySide6.QtQml` loads the Quick and Quick3D libraries. The
    platform-specific styles (macOS, iOS, Windows, native) are left out.
  - This settles the plugin-selection question for the default configuration (§3.4).
    Letting consumers choose a subset of plugins is still open.
- **Any module that links plugins records the glvnd libraries.** It declares `libEGL.so.1`
  and `libGL.so.1`, because the plugins load QtGui.
- **Glue sources go through `link_deps`.** They include the generated headers of their own
  module (`pyside6_qtqml_python.h`), so they are linked into the module but not parsed by the
  generator.
- **A QML property typed as a Python-defined class (`Counter*`) can't be read from Python.**
  It fails with "Can't find converter". This is upstream behaviour; use `findChild` instead.

### Phase 5: Remaining modules, driven by demand

Build the modules that consumers actually import first, for example `QtMultimedia` (which uses
our PulseAudio, ALSA and FFmpeg), `QtCharts`, `QtDataVisualization`, `QtGraphs`, `Qt3D*`,
`QtSerialPort`, `QtPositioning`, `QtWebSockets` and `QtRemoteObjects`. Each one needs a typesystem,
a target and its ported tests.

**Exit**: every module the consuming projects use is built and tested.

#### Phase 5 results (2026-12-14)

**Built (32 add-on modules)**: Qt3DCore, Qt3DRender, Qt3DInput, Qt3DLogic, Qt3DAnimation,
Qt3DExtras, QtBluetooth, QtNfc, QtCharts, QtDataVisualization, QtGraphs, QtGraphsWidgets,
QtHelp, QtUiTools, QtHttpServer, QtPositioning, QtLocation, QtMultimedia, QtMultimediaWidgets,
QtSpatialAudio, QtTextToSpeech, QtNetworkAuth, QtQuickTest, QtRemoteObjects, QtScxml,
QtStateMachine, QtSensors, QtSerialPort, QtSerialBus, QtSvgWidgets, QtWebChannel and
QtWebSockets. That makes 50 modules in total.

**Not built**:

| Module | Reason |
|---|---|
| QtDesigner | `@qttools//:designer_shared` links designercomponents and the Quick libraries statically while they are also reachable as `_shared` libraries, which `cc_shared_library` rejects. Needs a fix in qttools. |
| QtPdf, QtPdfWidgets, QtWebEngine* | No Qt module in this workspace. |
| QtWebView | Needs QtWebEngine on Linux. |
| QtAxContainer | Windows only. |

**Tests**:
- The upstream suites for all built modules pass on RBE: 478 tests, with 1 platform skip.
- `//tests/pyside:addons_test` checks every module's plugins: FFmpeg backend, NMEA/GeoClue2
  position sources, OSM and the other geo services, the virtual and SocketCAN buses, sensor
  backends, speech-dispatcher, the SCXML ECMAScript data model, `QUiLoader`, the `RepFile`
  parser, WebSockets and HttpServer.
- The Qt3DExtras and DataVisualization upstream tests need an OpenGL context. They crash
  offscreen, so they are in `EXPECTED_FAILURES`.

Findings:
- **qt_bazel generates empty `<Module>Depends` headers** outside qtbase (for example
  `QtMultimediaDepends`). `<QtMultimedia/QtMultimedia>` therefore does not pull in QtGui, and
  classes such as `QMatrix4x4` are missing from the generator's code model. `pyside_module`
  includes the dependency modules' headers in the module header explicitly. This should be
  fixed in qt_bazel.
- **Generated `*_python.h` headers include Qt headers by bare name**
  (`#include <qabstractanimation.h>`), and Qt3DAnimation has a header with the same name as
  QtCore's. Qt libraries are ordered from QtCore outwards on the include path, as in
  upstream's CMake.
- **qthttpserver bug**: its BUILD did not moc `qhttpserverresponder.h`, which declares a
  `Q_GADGET`. Fixed in `modules/qthttpserver`.
- **Plugins built with `qt_plugin`** (position sources, geo services, the SCXML data model) are
  linked like the `qt_static_plugin` ones.
- **Add-on QML plugins** (Charts, Multimedia, Sensors, Qt3D and others) are linked into their
  PySide module (`qml_plugins`), which links `PySide6.QtQml` dynamically. The QtQuick plugins
  they depend on therefore stay in one shared object. QML that imports `QtCharts` needs
  `import PySide6.QtCharts` first.
- **Every module that loads QtGui links `PySide6.QtGui` dynamically**, whether directly, through
  QML plugins, or through its Qt libraries (QtLocation, QtQml). The platform plugins are then
  registered even when only C++ creates the `QGuiApplication` (QtQuickTest's
  `QUICK_TEST_MAIN`).
- **Upstream support code** is built from the sources:
  - `libpysideremoteobjects`, with qtremoteobjects' qlalr parser output, is linked into
    `PySide6.QtRemoteObjects`.
  - `plugins/uitools` (`PyCustomWidgets`), which lets `QUiLoader` create Python widgets, is
    linked into `PySide6.QtUiTools`.

### Phase 6: Packaging and adoption

- **Bazel consumers**: `bazel_dep(name = "pyside6")` and a `py_library` dependency.
- **pip consumers** (optional): a `py_wheel` that places the extension modules and their Qt
  `_shared` libraries in one directory with `$ORIGIN` RUNPATHs, like upstream's wheel layout.
- **Type stubs**: generate the `.pyi` files with Shiboken's stub generator, which imports the
  built modules at build time.
- **Adopt**: switch a consuming project to these targets and remove xkbcommon, xcb/X11,
  Wayland, PulseAudio/ALSA and NSS from its image.

**Exit**: one consuming project runs on the slimmed image.

#### Phase 6 status (2026-12-14)

- **Bazel consumers: done.** This workspace consumes the modules the way a project would:
  `bazel_dep(name = "pyside6")` plus `@pyside6//:PySide6`, or `@pyside6//:PySide6_typed`
  with stubs. `//tests/pyside` runs on the RBE image, which is `rbe-ubuntu24-04` plus the
  glvnd runtime and Mesa.
- **Type stubs: done.**
  - `@pyside6//:pyi` runs upstream's `generate_pyi.py` once per module, as upstream does.
    Generating all modules in one process resolves class names shared by two modules (for
    example `QBarDataProxy`) to the wrong one.
  - The generator is a target-configuration binary, so stubs are not available when
    cross-compiling, as upstream.
  - 48 of the 50 stub files are byte-identical to the 6.10.2 wheel's:
    - QtHttpServer has extra WebSocket API because our qthttpserver is built with
      WebSockets.
    - In QtTest, one `wheelEvent` overload also lists `QPainterPath.Element` among the types
      convertible to `QPointF`.
  - `//tests/pyside:stubs_test` checks the stubs.
- **A stub comparison found a real bug.** libpyside exported `QT_NO_CAST_FROM_ASCII` and
  `QT_NO_CAST_TO_ASCII` to every module. That removed API such as `QByteArray + str` and
  implicit `bytes` → `QByteArray` conversion. Upstream scopes them to libpyside, and so do we
  now.
- **Per-module generation exposed a gap the single-process tests hid.** `PySide6.QtNetworkAuth`
  loads QtGui through qtnetworkauth, but did not record the glvnd libraries.
  `runtime_closure_test` now imports each module in a fresh interpreter, and checks that every
  module whose closure contains `libgui_shared.so` records `libEGL.so.1`.
- **pip wheel: done.** `@qt//shiboken6/shiboken6:wheel` and `@qt//pyside6:wheel` package
  standalone PEP 427 `.whl` archives (pure Python builder, zero external tools) with all
  transitive Qt / Shiboken / PySide shared libraries collected into the package directory
  and Linux ELF `DT_RUNPATH` entries rewritten in-place to `$ORIGIN`. Verified by
  `//tests/pyside:wheel_test`, which unpacks both wheels into an isolated `site-packages`
  directory and imports `shiboken6` + `PySide6.QtWidgets` in a clean Python subprocess.
- **Adoption: not done.** It needs a consuming project outside this workspace.

### Phase 7: macOS and Windows

Target-platform parsing (§4.4), frameworks on macOS, and on Windows: `.pyd` naming, MinGW, and
avoiding the protected hack (`--avoid-protected-hack`, as upstream does with MSVC).

**Exit**: the Phase 2–4 tests pass on the Phase 3 platform matrix.

**Status (2026-12-17): implemented & cross-compiled for macOS arm64 and Windows amd64; pending native macOS/Windows CI runtime verification.**
- **Target-platform parsing (`shiboken.bzl`)**: forwards `--target=`, `-mmacosx-version-min=` / `-mtargetos=`, `--platform=darwin|windows`, `-stdlib++-isystem`, `-resource-dir=.../include`, `<sysroot>/usr/include`, and `<sysroot>/System/Library/Frameworks` (`--framework-include-paths`) from the C++ toolchain to `libclang`, and uses `ctx.configuration.host_path_separator` for path lists.
- **Shared library naming & Python symbol linking (`shiboken6`, `pyside6`)**:
  - Extension modules use `.abi3.so` on Linux/macOS and `.pyd` on Windows.
  - `libshiboken_shared`, `libpyside_shared`, and `libpysideqml_shared` use `.so.<M>.<m>` (Linux), `.<M>.<m>.dylib` (macOS), and `.dll` (Windows); Shiboken test libraries use `.so`/`.dylib`/`.dll`.
  - macOS passes `-Wl,-undefined,dynamic_lookup` so Python symbols resolve from the interpreter at load time.
  - Windows links `python3.lib` (preserving abi3 compatibility) via a `py_abi3_import_lib` helper rule reading `current_py_cc_headers_abi3`.
- **Per-OS plugins (`pyside6`)**: `QtGui` uses a `:gui_platform_plugins` umbrella (`GUI_PLUGINS_LINUX` on Linux, `@qtbase//:cocoa` on macOS, `@qtbase//:windows` on Windows); `QtPositioning`, `QtMultimedia`, `QtTextToSpeech`, `QtSensors`, and `QtSerialBus` use Qt's existing per-OS `*_plugins` umbrella targets (`position_plugins`, `multimedia_plugins`, `tts_plugins`, `sensors_plugins`, `canbus_plugins`).
- **Verified**:
  - `--nobuild` analysis of all 155 targets (all 50 PySide6 modules + Shiboken6 tests) passes on both `macos_arm64` and `windows_amd64`.
  - Full cross-compilation of `shiboken6`, `QtCore`, `QtGui`, `QtWidgets`, `QtQml`, and `QtQuick` passes on both `macos_arm64` (plus all Shiboken6 test bindings) and `windows_amd64`.
  - Linux PySide6 acceptance tests (`//tests/pyside:*`) continue to pass.
  - Native macOS & Windows test execution remains to be verified on CI runners once pushed.

### Phase 8: BCR upstreaming

Once `qt_bazel` and the Qt modules are in the BCR, submit `shiboken6` and `pyside6` (see the
BCR upstreaming plan).

**Status (2026-12-14): prepared, not submitted.**
- Both modules have `metadata.json`, `source.json` and a Linux-only `presubmit.yml`. Their
  targets build.
- They depend on the local Qt modules and on two fixes that are not upstream yet: qt_bazel's
  empty `<Module>Depends` headers, and qthttpserver's moc of `qhttpserverresponder.h`.
- They also depend on qt_bazel's uncommitted `linkstatic` fix (`--override_module=qt`).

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
3. Whether the libclang 21 differences in wrap coverage are acceptable (§4.3). Answered in
   Phase 0: there are no differences for QtCore.
4. Missing Qt exports found in Phase 0 (§4.1), each fixed in `qt_bazel`. None were found for
   QtCore or QtGui. Recheck the other modules as they are added.
5. Whether a pip wheel is needed at all, or only Bazel consumers matter (Phase 6).
6. How the C++ runtime is linked across the Qt `_shared` libraries, `libshiboken` and the
   extension modules: static and re-exported today (see the Phase 0 results).
