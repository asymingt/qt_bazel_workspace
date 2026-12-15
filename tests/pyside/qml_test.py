"""Phase 4 acceptance test: QML and Quick (design/PYSIDE.md).

A Python type registered with @QmlElement is created from QML that a
QQmlApplicationEngine loads offscreen, together with QtQuick and
QtQuick.Controls. Only QtGui and QtQml are imported: the QML module plugins
are linked into PySide6.QtQml.
"""

import os
import tempfile
import unittest

from PySide6.QtCore import Property, QObject, QTimer, QUrl, Signal, Slot
from PySide6.QtGui import QGuiApplication
from PySide6.QtQml import QmlElement, QQmlApplicationEngine

QML_IMPORT_NAME = "Test.Backend"
QML_IMPORT_MAJOR_VERSION = 1


@QmlElement
class Counter(QObject):
    countChanged = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self._count = 0

    @Property(int, notify=countChanged)
    def count(self):
        return self._count

    @Slot()
    def increment(self):
        self._count += 1
        self.countChanged.emit()


_QML = """
import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import Test.Backend

ApplicationWindow {
    id: window
    objectName: "window"
    width: 200
    height: 100
    visible: true

    property alias buttonText: button.text

    Counter {
        id: counter
        objectName: "counter"
    }

    ColumnLayout {
        Button {
            id: button
            objectName: "button"
            text: "count: " + counter.count
            onClicked: counter.increment()
        }
    }

    Component.onCompleted: {
        counter.increment()
        button.clicked()
    }
}
"""


class QmlTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QGuiApplication.instance() or QGuiApplication([])

    def test_qml_element_from_quick_controls(self):
        tmpdir = os.environ.get("TEST_TMPDIR") or tempfile.mkdtemp()
        path = os.path.join(tmpdir, "main.qml")
        with open(path, "w") as f:
            f.write(_QML)

        engine = QQmlApplicationEngine()
        warnings = []
        engine.warnings.connect(lambda ws: warnings.extend(w.toString() for w in ws))
        engine.load(QUrl.fromLocalFile(path))
        self.assertEqual(warnings, [])
        roots = engine.rootObjects()
        self.assertEqual(len(roots), 1, warnings)
        window = roots[0]

        QTimer.singleShot(0, self.app.quit)
        self.app.exec()

        counter = window.findChild(QObject, "counter")
        self.assertIsInstance(counter, Counter)
        self.assertEqual(counter.count, 2)
        self.assertEqual(window.property("buttonText"), "count: 2")
        # A styled Controls button, from the controls and style plugins.
        button = window.findChild(QObject, "button")
        self.assertIsNotNone(button)
        self.assertIn("Button", button.metaObject().className())
        engine.deleteLater()


if __name__ == "__main__":
    unittest.main()
