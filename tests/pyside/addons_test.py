"""Phase 5 acceptance test: the add-on modules (design/PYSIDE.md).

Checks that each add-on module imports and that the plugins linked into it
are registered: there is no plugin directory at run time, so a plugin that
is missing from the module is simply not there.
"""

import sys
import unittest

from PySide6.QtCore import QByteArray, QCoreApplication, QTimer, QUrl
from PySide6.QtWidgets import QApplication


class AddOnsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_charts(self):
        from PySide6.QtCharts import QChart, QChartView, QLineSeries

        series = QLineSeries()
        series.append(0, 1)
        series.append(1, 2)
        chart = QChart()
        chart.addSeries(series)
        chart.createDefaultAxes()
        view = QChartView(chart)
        self.assertEqual(len(view.chart().series()), 1)

    def test_multimedia_ffmpeg_backend(self):
        from PySide6.QtMultimedia import QMediaPlayer

        # A media player is only available with a backend (the FFmpeg plugin
        # linked into PySide6.QtMultimedia). Which formats it decodes depends
        # on how @ffmpeg is configured, so that is not checked here.
        self.assertTrue(QMediaPlayer().isAvailable())

    def test_positioning_plugins(self):
        from PySide6.QtPositioning import QGeoCoordinate, QGeoPositionInfoSource

        self.assertIn("nmea", QGeoPositionInfoSource.availableSources())
        a = QGeoCoordinate(51.5, -0.12)
        b = QGeoCoordinate(48.85, 2.35)
        self.assertAlmostEqual(a.distanceTo(b) / 1000, 343, delta=5)

    def test_location_plugins(self):
        from PySide6.QtLocation import QGeoServiceProvider

        self.assertIn("osm", QGeoServiceProvider.availableServiceProviders())

    def test_serialbus_plugins(self):
        from PySide6.QtSerialBus import QCanBus

        plugins = QCanBus.instance().plugins()
        self.assertIn("virtualcan", plugins)
        if sys.platform.startswith("linux"):
            self.assertIn("socketcan", plugins)

    def test_sensors_plugins(self):
        from PySide6.QtSensors import QSensor

        self.assertTrue(QSensor.sensorTypes())

    def test_texttospeech_plugins(self):
        from PySide6.QtTextToSpeech import QTextToSpeech

        engines = QTextToSpeech.availableEngines()
        self.assertIn("mock", engines)
        if sys.platform.startswith("linux"):
            self.assertIn("speechd", engines)
        elif sys.platform == "darwin":
            self.assertIn("darwin", engines)
        elif sys.platform == "win32":
            self.assertIn("sapi", engines)

    def test_scxml_ecmascript(self):
        from PySide6.QtScxml import QScxmlStateMachine

        scxml = b"""<?xml version="1.0" encoding="UTF-8"?>
<scxml xmlns="http://www.w3.org/2005/07/scxml" version="1.0"
       datamodel="ecmascript" initial="a">
  <datamodel><data id="n" expr="41"/></datamodel>
  <state id="a">
    <onentry><assign location="n" expr="n + 1"/></onentry>
    <transition event="go" target="b"/>
  </state>
  <final id="b"/>
</scxml>"""
        import os
        import tempfile

        path = os.path.join(os.environ.get("TEST_TMPDIR") or tempfile.mkdtemp(), "m.scxml")
        with open(path, "wb") as f:
            f.write(scxml)
        machine = QScxmlStateMachine.fromFile(path)
        self.assertEqual([e.description() for e in machine.parseErrors()], [])
        machine.start()
        QTimer.singleShot(0, QCoreApplication.quit)
        QCoreApplication.exec()
        self.assertEqual(machine.activeStateNames(), ["a"])
        self.assertEqual(machine.dataModel().scxmlProperty("n"), 42)

    def test_uitools(self):
        from PySide6.QtCore import QBuffer, QIODevice
        from PySide6.QtUiTools import QUiLoader

        ui = QByteArray(b"""<ui version="4.0"><class>Form</class>
<widget class="QWidget" name="Form">
  <layout class="QVBoxLayout"><item>
    <widget class="QPushButton" name="button"><property name="text">
      <string>Hi</string></property></widget>
  </item></layout>
</widget></ui>""")
        buf = QBuffer(ui)
        buf.open(QIODevice.OpenModeFlag.ReadOnly)
        form = QUiLoader().load(buf)
        self.assertIsNotNone(form)
        from PySide6.QtWidgets import QPushButton

        self.assertEqual(form.findChild(QPushButton, "button").text(), "Hi")

    def test_websockets_and_httpserver(self):
        from PySide6.QtHttpServer import QHttpServer
        from PySide6.QtNetwork import QHostAddress, QTcpServer
        from PySide6.QtWebSockets import QWebSocketServer

        ws = QWebSocketServer("test", QWebSocketServer.SslMode.NonSecureMode)
        self.assertTrue(ws.listen(QHostAddress.SpecialAddress.LocalHost, 0))
        self.assertGreater(ws.serverPort(), 0)
        ws.close()

        server = QHttpServer()
        tcp = QTcpServer()
        self.assertTrue(tcp.listen(QHostAddress.SpecialAddress.LocalHost, 0))
        self.assertTrue(server.bind(tcp))

    def test_remoteobjects_repfile(self):
        # RepFile parses .rep source with the RepParser compiled into
        # libpysideremoteobjects.
        from PySide6.QtRemoteObjects import QRemoteObjectHost, RepFile

        rep = RepFile("class Simple\n{\n    PROP(int i = 2);\n    SLOT(void reset());\n};\n")
        self.assertEqual(str(rep), "RepFile(Classes: [Simple], PODs: [])")
        url = QUrl("local:pyside_addons_test")
        host = QRemoteObjectHost(url)
        self.assertEqual(host.hostUrl(), url)

    def test_imports(self):
        import importlib

        for name in ["Qt3DCore", "Qt3DRender", "Qt3DInput", "Qt3DLogic", "Qt3DAnimation",
                     "Qt3DExtras", "QtBluetooth", "QtNfc", "QtDataVisualization", "QtGraphs",
                     "QtGraphsWidgets", "QtHelp", "QtMultimediaWidgets", "QtSpatialAudio",
                     "QtNetworkAuth", "QtQuickTest", "QtSerialPort", "QtStateMachine",
                     "QtSvgWidgets", "QtWebChannel"]:
            with self.subTest(module=name):
                importlib.import_module("PySide6." + name)


if __name__ == "__main__":
    unittest.main()
