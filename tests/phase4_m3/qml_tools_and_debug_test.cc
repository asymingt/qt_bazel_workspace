#include <QtCore/QPluginLoader>
#include <QtCore/QProcess>
#include <QtCore/QSet>
#include <QtTest/QtTest>

#include "rules_cc/cc/runfiles/runfiles.h"

using rules_cc::cc::runfiles::Runfiles;

class QmlToolsAndDebugTest : public QObject {
    Q_OBJECT
private slots:
    void qmlDebugAndLottiePluginsRegistered() {
        QSet<QString> classes;
        for (const QStaticPlugin &plugin : QPluginLoader::staticPlugins()) {
            classes.insert(plugin.metaData().value(QStringLiteral("className")).toString());
        }
        const QStringList expected = {
            QStringLiteral("QQmlDebuggerServiceFactory"),
            QStringLiteral("QQmlInspectorServiceFactory"),
            QStringLiteral("QLocalClientConnectionFactory"),
            QStringLiteral("QDebugMessageServiceFactory"),
            QStringLiteral("QQmlNativeDebugConnectorFactory"),
            QStringLiteral("QQmlNativeDebugServiceFactory"),
            QStringLiteral("QQmlPreviewServiceFactory"),
            QStringLiteral("QQmlProfilerServiceFactory"),
            QStringLiteral("QQuickProfilerAdapterFactory"),
            QStringLiteral("QQmlDebugServerFactory"),
            QStringLiteral("QTcpServerConnectionFactory"),
            QStringLiteral("QLottieVectorImagePlugin"),
        };
        for (const QString &cls : expected) {
            QVERIFY2(classes.contains(cls), qPrintable("Missing static plugin class: " + cls));
        }
    }

    void developerToolsExecute() {
        std::string error;
        std::unique_ptr<Runfiles> runfiles(
            Runfiles::CreateForTest(BAZEL_CURRENT_REPOSITORY, &error));
        QVERIFY2(runfiles != nullptr, error.c_str());

        const QList<QPair<const char *, QStringList>> tools = {
            {"TOOL_QMLLINT", {QStringLiteral("--version")}},
            {"TOOL_QMLFORMAT", {QStringLiteral("--version")}},
            {"TOOL_QMLIMPORTSCANNER", {QStringLiteral("-help")}},
            {"TOOL_QMLLS", {QStringLiteral("--version")}},
            {"TOOL_QML_TOOL", {QStringLiteral("--version")}},
            {"TOOL_SVGTOQML", {QStringLiteral("--version")}},
            {"TOOL_LOTTIE_TO_QML", {QStringLiteral("--version")}},
        };

        for (const auto &entry : tools) {
            const QString rlocation = qEnvironmentVariable(entry.first);
            QVERIFY2(!rlocation.isEmpty(), entry.first);
            std::string path = runfiles->Rlocation(rlocation.toStdString());
            QVERIFY2(!path.empty() && QFileInfo::exists(QString::fromStdString(path)),
                     qPrintable(QStringLiteral("Missing tool binary: ") + QString::fromLatin1(entry.first)));
            QProcess proc;
            proc.start(QString::fromStdString(path), entry.second);
            QVERIFY2(proc.waitForFinished(10000),
                     qPrintable(QStringLiteral("Tool timed out: ") + QString::fromLatin1(entry.first)));
            QCOMPARE(proc.exitStatus(), QProcess::NormalExit);
        }
    }
};

QTEST_MAIN(QmlToolsAndDebugTest)
#include "qml_tools_and_debug_test.moc"
