"""Phase 3 acceptance test: the PySide6 GUI stack (design/PYSIDE.md).

Runs with QT_QPA_PLATFORM=offscreen, whose plugin is linked into
PySide6.QtGui, like the image format and SQLite plugins used here.
"""

import unittest

from PySide6.QtCore import QBuffer, QByteArray, QIODevice, QPoint, QSize, Qt
from PySide6.QtGui import QColor, QGuiApplication, QImage, QPainter
from PySide6.QtSql import QSqlDatabase, QSqlQuery
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtTest import QSignalSpy, QTest
from PySide6.QtWidgets import (
    QApplication,
    QLineEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)
from PySide6.QtXml import QDomDocument

_SVG = b"""<svg xmlns="http://www.w3.org/2000/svg" width="10" height="10">
<rect width="10" height="10" fill="#00ff00"/></svg>"""


class WidgetsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_platform(self):
        self.assertEqual(QGuiApplication.platformName(), "offscreen")

    def test_widgets_and_input(self):
        window = QWidget()
        layout = QVBoxLayout(window)
        edit = QLineEdit()
        button = QPushButton("OK")
        layout.addWidget(edit)
        layout.addWidget(button)
        window.show()
        self.assertTrue(QTest.qWaitForWindowExposed(window))

        clicked = QSignalSpy(button.clicked)
        QTest.mouseClick(button, Qt.MouseButton.LeftButton)
        self.assertEqual(clicked.count(), 1)

        QTest.keyClicks(edit, "hello")
        self.assertEqual(edit.text(), "hello")
        window.close()

    def test_painting_and_image_formats(self):
        image = QImage(QSize(8, 8), QImage.Format.Format_ARGB32)
        image.fill(Qt.GlobalColor.white)
        with QPainter(image) as painter:
            painter.fillRect(0, 0, 4, 4, QColor("red"))
        self.assertEqual(image.pixelColor(QPoint(1, 1)), QColor("red"))
        self.assertEqual(image.pixelColor(QPoint(6, 6)), QColor("white"))

        # PNG is built into QtGui; JPEG and GIF come from static plugins.
        for fmt in (b"PNG", b"JPEG"):
            data = QByteArray()
            buf = QBuffer(data)
            buf.open(QIODevice.OpenModeFlag.WriteOnly)
            self.assertTrue(image.save(buf, fmt.decode()), fmt)
            self.assertTrue(QImage.fromData(data, fmt.decode()).size() == QSize(8, 8))

    def test_svg(self):
        renderer = QSvgRenderer(QByteArray(_SVG))
        self.assertTrue(renderer.isValid())
        image = QImage(QSize(10, 10), QImage.Format.Format_ARGB32)
        image.fill(Qt.GlobalColor.transparent)
        with QPainter(image) as painter:
            renderer.render(painter)
        self.assertEqual(image.pixelColor(QPoint(5, 5)), QColor("#00ff00"))

    def test_sqlite(self):
        self.assertIn("QSQLITE", QSqlDatabase.drivers())
        db = QSqlDatabase.addDatabase("QSQLITE", "widgets_test")
        db.setDatabaseName(":memory:")
        self.assertTrue(db.open())
        query = QSqlQuery(db)
        self.assertTrue(query.exec("CREATE TABLE t (v INTEGER)"))
        self.assertTrue(query.exec("INSERT INTO t VALUES (42)"))
        self.assertTrue(query.exec("SELECT v FROM t"))
        self.assertTrue(query.next())
        self.assertEqual(query.value(0), 42)

    def test_xml(self):
        doc = QDomDocument()
        doc.setContent("<a><b x='1'/></a>")
        self.assertEqual(doc.documentElement().firstChildElement("b").attribute("x"), "1")


if __name__ == "__main__":
    unittest.main()
