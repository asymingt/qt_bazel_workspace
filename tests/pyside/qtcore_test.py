"""Phase 2 acceptance test (design/PYSIDE.md): PySide6.QtCore built from source."""

import os
import threading
import unittest

from PySide6 import QtCore
from PySide6.QtCore import (
    Property,
    QCoreApplication,
    QJsonDocument,
    QObject,
    QRegularExpression,
    QSettings,
    QThread,
    QTimer,
    Qt,
    Signal,
    Slot,
)


class Counter(QObject):
    valueChanged = Signal(int)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._value = 0

    def _get_value(self):
        return self._value

    def _set_value(self, value):
        if value != self._value:
            self._value = value
            self.valueChanged.emit(value)

    value = Property(int, _get_value, _set_value, notify=valueChanged)

    @Slot(int)
    def add(self, n):
        self.value = self._value + n


class Worker(QObject):
    # Thread idents do not fit a C int.
    done = Signal(object)

    @Slot()
    def work(self):
        # Runs in the worker thread; the emission is queued back to the
        # receiver's (main) thread.
        self.done.emit(threading.get_ident())


class Receiver(QObject):
    """Lives in the main thread, so queued slots run there."""

    def __init__(self, app):
        super().__init__()
        self.app = app
        self.received = []

    @Slot(object)
    def on_done(self, thread_ident):
        self.received.append((thread_ident, threading.get_ident()))
        self.app.quit()


class QtCoreTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QCoreApplication.instance() or QCoreApplication([])

    def test_versions_match_the_qt_build(self):
        self.assertEqual(QtCore.__version_info__[0], 6)
        self.assertEqual(
            QtCore.qVersion(),
            ".".join(str(x) for x in QtCore.__version_info__[:3]),
        )

    def test_subclass_property_signal_slot(self):
        counter = Counter()
        seen = []
        counter.valueChanged.connect(seen.append)
        counter.add(3)
        counter.setProperty("value", 5)
        self.assertEqual(counter.value, 5)
        self.assertEqual(counter.property("value"), 5)
        self.assertEqual(seen, [3, 5])
        meta = counter.metaObject()
        prop = meta.property(meta.indexOfProperty("value"))
        self.assertTrue(prop.hasNotifySignal())
        self.assertGreaterEqual(meta.indexOfSlot("add(int)"), 0)

    def test_enums_and_flags(self):
        flags = Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop
        self.assertTrue(flags & Qt.AlignmentFlag.AlignTop)
        self.assertFalse(flags & Qt.AlignmentFlag.AlignRight)
        self.assertEqual(Qt.CaseSensitivity.CaseInsensitive.value, 0)

    def test_timer_on_event_loop(self):
        fired = []
        QTimer.singleShot(10, lambda: fired.append(True))
        QTimer.singleShot(50, self.app.quit)
        self.app.exec()
        self.assertEqual(fired, [True])

    def test_cross_thread_queued_connection(self):
        thread = QThread()
        worker = Worker()
        worker.moveToThread(thread)
        receiver = Receiver(self.app)
        worker.done.connect(receiver.on_done, Qt.ConnectionType.QueuedConnection)
        thread.started.connect(worker.work)
        thread.start()
        QTimer.singleShot(5000, self.app.quit)  # Safety net.
        self.app.exec()
        thread.quit()
        self.assertTrue(thread.wait(5000))
        self.assertEqual(len(receiver.received), 1)
        worker_ident, slot_ident = receiver.received[0]
        self.assertNotEqual(worker_ident, threading.get_ident())
        self.assertEqual(slot_ident, threading.get_ident())

    def test_settings_json_regex(self):
        path = os.path.join(os.environ.get("TEST_TMPDIR", "."), "settings.ini")
        settings = QSettings(path, QSettings.Format.IniFormat)
        settings.setValue("answer", 42)
        settings.sync()
        self.assertEqual(settings.status(), QSettings.Status.NoError)
        self.assertEqual(int(QSettings(path, QSettings.Format.IniFormat).value("answer")), 42)

        doc = QJsonDocument.fromJson(b'{"a": [1, 2, 3], "b": "x"}')
        self.assertFalse(doc.isNull())
        self.assertEqual(doc.object()["b"], "x")
        self.assertEqual(doc.object()["a"], [1, 2, 3])

        match = QRegularExpression(r"(\d+)-(\d+)").match("range 10-20")
        self.assertTrue(match.hasMatch())
        self.assertEqual((match.captured(1), match.captured(2)), ("10", "20"))


if __name__ == "__main__":
    unittest.main()
