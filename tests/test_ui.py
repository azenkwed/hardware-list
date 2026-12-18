import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QEventLoop, QTimer  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from hardware_list.app import HardwareWindow  # noqa: E402
from hardware_list.model import Report  # noqa: E402


def test_tabs_filter_and_report_rendering():
    app = QApplication.instance() or QApplication([])
    window = HardwareWindow(auto_scan=False)
    report = Report("Test")
    report.add("Graphics", "Test GPU", Driver="123")
    window.loaded(report)
    assert window.tabs.count() == 7
    window.tabs.setCurrentIndex(4)
    assert window.pages["Graphics"].count() == 3
    window.search.setText("missing")
    assert window.pages["Graphics"].itemAt(1).widget().text() == "No matching hardware."
    window.close()
    assert app is not None


def test_background_scan_lifecycle(monkeypatch):
    app = QApplication.instance() or QApplication([])
    report = Report("Test")
    monkeypatch.setattr("hardware_list.app.collect", lambda: report)
    window = HardwareWindow(auto_scan=False)
    loop = QEventLoop()
    window.refresh()
    window.thread.finished.connect(loop.quit)
    deadline = QTimer()
    deadline.setSingleShot(True)
    deadline.timeout.connect(loop.quit)
    deadline.start(5000)
    loop.exec()
    deadline.stop()
    assert window.report is report
    assert window.thread is None
    assert window.refresh_button.isEnabled()
    assert window.export_button.isEnabled()
    window.close()
    assert app is not None
