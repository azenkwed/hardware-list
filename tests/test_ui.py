import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QEventLoop, QTimer  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from hardware_list.app import HardwareWindow  # noqa: E402
from hardware_list.model import Report  # noqa: E402


def test_live_rates_use_elapsed_time_and_handle_counter_reset():
    from types import SimpleNamespace

    from hardware_list.app import throughput

    start = SimpleNamespace(read_bytes=100, write_bytes=0)
    end = SimpleNamespace(read_bytes=3000100, write_bytes=500000)
    result = throughput(start, end, 2)
    assert "1.50 MB/s" in result and "0.25 MB/s" in result
    assert "Measuring" in throughput(end, start, 1)


def test_device_tabs_filter_and_switch():
    app = QApplication.instance() or QApplication([])
    window = HardwareWindow(auto_scan=False)
    report = Report("Test")
    report.add("Storage", "Same model", Bus="SATA")
    report.add("Storage", "Same model", Bus="NVMe")
    window.loaded(report)
    window.tabs.setCurrentIndex(5)
    bar = window.device_tabs["Storage"]
    assert bar.count() == 2
    bar.setCurrentIndex(1)
    assert (
        window.pages["Storage"]
        .itemAt(1)
        .widget()
        .layout()
        .itemAt(1)
        .layout()
        .itemAt(1)
        .widget()
        .text()
        == "NVMe"
    )
    window.search.setText("SATA")
    assert bar.count() == 1 and bar.tabData(0)[0] == 0
    window.tabs.setCurrentIndex(1)
    assert not window.search.text()
    window.close()
    assert app


def test_tabs_filter_and_report_rendering():
    app = QApplication.instance() or QApplication([])
    window = HardwareWindow(auto_scan=False)
    report = Report("Test")
    report.add("Graphics", "Test GPU", Driver="123")
    window.loaded(report)
    assert window.tabs.tabText(7) == "Slot map"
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
