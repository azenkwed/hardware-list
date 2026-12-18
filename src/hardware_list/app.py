"""Qt desktop interface. Hardware collection always runs outside the UI thread."""

import sys
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QObject, Qt, QThread, QTimer, Signal, Slot
from PySide6.QtGui import QAction, QKeySequence
from PySide6.QtWidgets import (
    QApplication,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from . import __version__
from .collectors import collect
from .model import CATEGORIES

STYLE = """
QMainWindow, QWidget#root { background: #10141d; color: #e7edf8; }
QWidget { font-size: 13px; }
QLabel { color: #e7edf8; background: transparent; }
QLabel#eyebrow { color: #79b8ff; font-weight: 700; font-size: 11px; }
QLabel#title { font-size: 30px; font-weight: 700; }
QLabel#muted { color: #9daac0; }
QLabel#section { font-size: 21px; font-weight: 600; }
QLabel#device { font-size: 16px; font-weight: 600; }
QLabel#field { color: #9daac0; }
QFrame#card { background: #1a2130; border: 1px solid #2d3749; border-radius: 12px; }
QPushButton { background: #253147; color: #e7edf8; border: 1px solid #3b4960;
              padding: 10px 18px; border-radius: 7px; font-weight: 600; }
QPushButton:hover { background: #334560; }
QPushButton#primary { background: #80baff; color: #101b2c; border: none; }
QPushButton#primary:hover { background: #a4cfff; }
QPushButton:disabled { background: #202636; color: #78859b; }
QPushButton:focus, QLineEdit:focus { border: 2px solid #80baff; }
QLineEdit { background: #1a2130; color: #e7edf8; padding: 11px;
            border: 1px solid #3b4960; border-radius: 7px; }
QTabWidget::pane { border: none; }
QTabBar::tab { background: #10141d; color: #9daac0; padding: 13px 15px;
              border-bottom: 2px solid #283247; }
QTabBar::tab:selected { color: #a4cfff; border-bottom: 2px solid #80baff; }
QTabBar::tab:hover { color: #e7edf8; background: #1a2130; }
QScrollArea { border: none; background: transparent; }
QScrollArea > QWidget > QWidget { background: #10141d; }
QStatusBar { background: #151b27; color: #9daac0; }
QToolTip { color: #e7edf8; background: #253147; border: 1px solid #3b4960; }
"""


def label(text, name=None):
    widget = QLabel(str(text))
    widget.setTextFormat(Qt.TextFormat.PlainText)
    widget.setWordWrap(True)
    widget.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
    if name:
        widget.setObjectName(name)
    return widget


class Worker(QObject):
    finished = Signal(object)
    failed = Signal(str)

    @Slot()
    def run(self):
        try:
            self.finished.emit(collect())
        except Exception as error:
            self.failed.emit(str(error))


class HardwareWindow(QMainWindow):
    def __init__(self, auto_scan=True):
        super().__init__()
        self.report = None
        self.thread = None
        self.setWindowTitle("Hardware List")
        self.resize(1120, 800)
        self.setMinimumSize(780, 560)
        root = QWidget()
        root.setObjectName("root")
        self.setCentralWidget(root)
        layout = QVBoxLayout(root)
        layout.setContentsMargins(32, 28, 32, 16)
        layout.setSpacing(18)
        header = QHBoxLayout()
        heading = QVBoxLayout()
        heading.addWidget(label("HARDWARE LIST  /  DEVICE EXPLORER", "eyebrow"))
        heading.addWidget(label("Know your machine.", "title"))
        heading.addWidget(
            label("Your hardware, in detail. Everything stays on this device.", "muted")
        )
        header.addLayout(heading, 1)
        self.export_button = QPushButton("Export JSON")
        self.export_button.setEnabled(False)
        self.export_button.clicked.connect(self.export)
        header.addWidget(self.export_button)
        self.refresh_button = QPushButton("Refresh")
        self.refresh_button.setObjectName("primary")
        self.refresh_button.clicked.connect(self.refresh)
        header.addWidget(self.refresh_button)
        layout.addLayout(header)
        self.search = QLineEdit()
        self.search.setPlaceholderText("Filter this tab by device, property, or value…")
        self.search.setClearButtonEnabled(True)
        self.search.setAccessibleName("Filter hardware in the selected tab")
        self.search.textChanged.connect(self.render)
        layout.addWidget(self.search)
        self.tabs = QTabWidget()
        self.tabs.setDocumentMode(True)
        self.tabs.tabBar().setDrawBase(False)
        self.pages = {}
        for category in CATEGORIES:
            scroll = QScrollArea()
            scroll.setWidgetResizable(True)
            content = QWidget()
            page = QVBoxLayout(content)
            page.setContentsMargins(0, 22, 8, 8)
            page.setSpacing(14)
            page.setAlignment(Qt.AlignmentFlag.AlignTop)
            scroll.setWidget(content)
            self.tabs.addTab(scroll, category)
            self.pages[category] = page
        self.tabs.currentChanged.connect(self.render)
        layout.addWidget(self.tabs, 1)
        layout.addWidget(
            label("Read-only inspection · No account · No telemetry · Open source", "muted")
        )
        refresh_action = QAction("Refresh", self)
        refresh_action.setShortcut(QKeySequence("Ctrl+R"))
        refresh_action.triggered.connect(self.refresh)
        self.addAction(refresh_action)
        find_action = QAction("Filter", self)
        find_action.setShortcut(QKeySequence.StandardKey.Find)
        find_action.triggered.connect(self.search.setFocus)
        self.addAction(find_action)
        self.render()
        if auto_scan:
            QTimer.singleShot(0, self.refresh)

    @Slot()
    def refresh(self):
        if self.thread is not None:
            return
        self.refresh_button.setEnabled(False)
        self.refresh_button.setText("Scanning…")
        self.statusBar().showMessage(
            "Reading hardware information. Some OS queries can take a minute…"
        )
        self.thread = QThread(self)
        self.worker = Worker()
        self.worker.moveToThread(self.thread)
        self.thread.started.connect(self.worker.run)
        self.worker.finished.connect(self.loaded)
        self.worker.failed.connect(self.failed)
        self.worker.finished.connect(self.thread.quit)
        self.worker.failed.connect(self.thread.quit)
        self.worker.finished.connect(self.worker.deleteLater)
        self.worker.failed.connect(self.worker.deleteLater)
        self.thread.finished.connect(self.scan_finished)
        self.thread.finished.connect(self.thread.deleteLater)
        self.thread.start()

    @Slot(object)
    def loaded(self, report):
        self.report = report
        self.export_button.setEnabled(True)
        scanned = datetime.fromisoformat(report.collected_at).astimezone().strftime("%H:%M:%S")
        self.statusBar().showMessage(
            f"{report.platform} · Updated {scanned} · {len(report.warnings)} collection notes"
        )
        self.render()

    @Slot(str)
    def failed(self, message):
        self.statusBar().showMessage("Hardware scan failed. Use Refresh to try again.")
        QMessageBox.warning(self, "Scan failed", message)

    @Slot()
    def scan_finished(self):
        self.thread = None
        self.refresh_button.setEnabled(True)
        self.refresh_button.setText("Refresh")

    def render(self, *_):
        category = CATEGORIES[self.tabs.currentIndex()]
        layout = self.pages[category]
        while layout.count():
            item = layout.takeAt(0)
            if item.widget():
                item.widget().hide()
                item.widget().deleteLater()
        layout.addWidget(label(category, "section"))
        if self.report is None:
            layout.addWidget(label("Scanning your hardware…", "muted"))
            return
        query = self.search.text().strip().casefold()
        devices = self.report.categories[category]
        if category == "Overview":
            from .model import Device

            devices = list(devices)
            for name in CATEGORIES[1:]:
                found = self.report.categories[name]
                devices.append(
                    Device(
                        name,
                        {"Detected": ", ".join(d.name for d in found) or "No details available"},
                    )
                )
        shown = 0
        for device in devices:
            haystack = " ".join([device.name, *device.fields.keys(), *device.fields.values()])
            if query not in haystack.casefold():
                continue
            card = QFrame()
            card.setObjectName("card")
            card_layout = QVBoxLayout(card)
            card_layout.setContentsMargins(20, 17, 20, 17)
            card_layout.setSpacing(12)
            card_layout.addWidget(label(device.name, "device"))
            for key, value in device.fields.items():
                row = QHBoxLayout()
                field_label = label(key, "field")
                field_label.setFixedWidth(175)
                row.addWidget(field_label, 0, Qt.AlignmentFlag.AlignTop)
                row.addWidget(label(value), 1)
                card_layout.addLayout(row)
            layout.addWidget(card)
            shown += 1
        if not shown:
            layout.addWidget(
                label(
                    "No matching hardware."
                    if query
                    else "No device details were exposed by this operating system.",
                    "muted",
                )
            )
        if category == "Overview" and not query:
            for note in self.report.warnings:
                layout.addWidget(label(f"Collection note: {note}", "muted"))
        layout.addWidget(
            label(
                "Details reflect the last scan. Unavailable fields depend on OS support and permissions.",
                "muted",
            )
        )

    @Slot()
    def export(self):
        if self.report is None:
            return
        path, _ = QFileDialog.getSaveFileName(
            self, "Export hardware report", "hardware-report.json", "JSON files (*.json)"
        )
        if path:
            try:
                Path(path).write_text(self.report.to_json() + "\n", encoding="utf-8")
                self.statusBar().showMessage(f"Report saved to {path}")
            except OSError as error:
                QMessageBox.warning(self, "Export failed", str(error))

    def closeEvent(self, event):
        # A QThread must outlive the collector. Keep the event loop responsive
        # until bounded subprocesses finish instead of terminating a running thread.
        if self.thread is not None:
            self.statusBar().showMessage("Finishing the hardware scan before closing…")
            self.hide()
            self.thread.finished.connect(self.close)
            event.ignore()
        else:
            event.accept()


def main():
    app = QApplication(sys.argv)
    app.setApplicationName("Hardware List")
    app.setApplicationVersion(__version__)
    app.setStyle("Fusion")
    app.setStyleSheet(STYLE)
    smoke_test = "--smoke-test" in sys.argv
    window = HardwareWindow(auto_scan=not smoke_test)
    if smoke_test:
        window.loaded(collect())
        for index in range(window.tabs.count()):
            window.tabs.setCurrentIndex(index)
            if window.grab().isNull():
                sys.exit(1)
        return
    window.show()
    sys.exit(app.exec())
