"""Qt desktop interface. Hardware collection always runs outside the UI thread."""

import sys
import time
from datetime import datetime
from pathlib import Path

import psutil
from PySide6.QtCore import QObject, Qt, QThread, QTimer, Signal, Slot
from PySide6.QtGui import QAction, QKeySequence
from PySide6.QtWidgets import (
    QApplication,
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMenu,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QTabBar,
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
QTabBar#devices::tab { background: #1a2130; padding: 9px 13px; border: none; margin-right: 3px; }
QTabBar#devices::tab:selected { background: #294769; color: white; }
QTabBar#devices QToolButton { background: #344967; color: white; }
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


def slot_summary(devices):
    card = QFrame()
    card.setObjectName("card")
    grid = QGridLayout(card)
    grid.setContentsMargins(16, 14, 16, 14)
    grid.setHorizontalSpacing(14)
    grid.setVerticalSpacing(12)
    for column, title in enumerate(
        ("DEVICE", "CONNECTION", "CURRENT LINK", "SLOT LIMIT", "MAX READ", "MAX WRITE")
    ):
        grid.addWidget(label(title, "eyebrow"), 0, column)
        grid.setColumnStretch(column, (3, 2, 2, 2, 2, 2)[column])
    for row, d in enumerate(devices, 1):
        f = d.fields
        location = f["Connection"].split(" · ")[0]
        if "inferred" in f["Connection"]:
            location += " *"
        elif "controller port" in f["Connection"]:
            location = f["Connection"].split(" (")[0]
        values = [
            d.name,
            location,
            f.get("Current link", "—").split(" · ")[0],
            f.get("Slot maximum", f.get("Port maximum", "—")),
            f.get("Rated read", "—"),
            f.get("Rated write", "—"),
        ]
        for column, value in enumerate(values):
            if column == 5 and "Rated transfer" in f:
                continue
            shared = column == 4 and "Rated transfer" in f
            grid.addWidget(
                label(f["Rated transfer"].split(" · ")[0] if shared else value),
                row,
                column,
                1,
                2 if shared else 1,
            )
    grid.addWidget(
        label(
            "* Inferred from the PCIe connection. Drive speeds are manufacturer ratings. See Storage for live activity.",
            "muted",
        ),
        len(devices) + 1,
        0,
        1,
        6,
    )
    return card


def drive_key(device, system):
    fields = device.fields
    if system == "Windows":
        number = fields.get("Number", fields.get("Index"))
        if number is not None and number.isdigit():
            return "PhysicalDrive" + number
    if system == "Linux" and fields.get("Type") == "Physical disk":
        return fields["Device"].removeprefix("/dev/")
    if system == "Darwin" and fields.get("Disk identifier", "").startswith("disk"):
        return fields["Disk identifier"]
    return None


def throughput(previous, current, elapsed):
    if previous is None or elapsed <= 0:
        return "Measuring read and write speeds…"
    read = current.read_bytes - previous.read_bytes
    write = current.write_bytes - previous.write_bytes
    if min(read, write) < 0:
        return "Measuring read and write speeds…"

    def rate(delta):
        value = delta / elapsed / 1e6
        return "<0.01" if 0 < value < 0.005 else f"{value:,.2f}"

    return f"Read   {rate(read)} MB/s        Write   {rate(write)} MB/s"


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
        self.io_timer = QTimer(self)
        self.io_timer.setInterval(1000)
        self.io_timer.timeout.connect(self.update_io)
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
        self.device_tabs = {}
        self.pickers = {}
        self.scrolls = {}
        for category in CATEGORIES:
            panel = QWidget()
            panel_layout = QVBoxLayout(panel)
            panel_layout.setContentsMargins(0, 10, 0, 0)
            bar = QTabBar()
            bar.setObjectName("devices")
            bar.setAccessibleName(f"{category} devices")
            bar.setExpanding(False)
            bar.setDrawBase(False)
            bar.setUsesScrollButtons(True)
            bar.setElideMode(Qt.TextElideMode.ElideNone)
            bar.currentChanged.connect(self.render)
            bar.hide()
            navigation = QHBoxLayout()
            picker = QPushButton("Devices ▾")
            picker.setMenu(QMenu(picker))
            picker.menu().aboutToShow.connect(
                lambda b=bar, p=picker: self.populate_menu(b, p.menu())
            )
            picker.hide()
            self.pickers[category] = picker
            navigation.addWidget(bar, 1)
            navigation.addWidget(picker)
            panel_layout.addLayout(navigation)
            self.device_tabs[category] = bar
            scroll = QScrollArea()
            self.scrolls[category] = scroll
            scroll.setWidgetResizable(True)
            content = QWidget()
            page = QVBoxLayout(content)
            page.setContentsMargins(0, 22, 8, 8)
            page.setSpacing(14)
            page.setAlignment(Qt.AlignmentFlag.AlignTop)
            scroll.setWidget(content)
            panel_layout.addWidget(scroll, 1)
            self.tabs.addTab(panel, category)
            self.pages[category] = page
        self.tabs.currentChanged.connect(self.change_section)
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

    def populate_menu(self, bar, menu):
        menu.clear()
        for i in range(bar.count()):
            action = menu.addAction(f"{i + 1}  " + bar.tabToolTip(i).replace("&", "&&"))
            action.setCheckable(True)
            action.setChecked(i == bar.currentIndex())
            action.triggered.connect(lambda checked=False, index=i: bar.setCurrentIndex(index))

    def change_section(self, *_):
        self.search.blockSignals(True)
        self.search.clear()
        self.search.blockSignals(False)
        self.render()

    def update_io(self):
        try:
            sample = (psutil.disk_io_counters(perdisk=True, nowrap=False) or {}).get(self.io_key)
        except (OSError, psutil.Error, RuntimeError, NotImplementedError):
            sample = None
        now = time.monotonic()
        if sample is None:
            self.io_label.setText("Read and write counters unavailable")
        else:
            self.io_label.setText(throughput(self.io_sample, sample, now - self.io_time))
        self.io_sample, self.io_time = sample, now

    def render(self, *_):
        self.io_timer.stop()
        category = CATEGORIES[self.tabs.currentIndex()]
        self.scrolls[category].verticalScrollBar().setValue(0)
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
                        {
                            "Detected": ", ".join(d.name for d in found[:3])
                            + (f" (+{len(found) - 3} more)" if len(found) > 3 else "")
                            or "No details available"
                        },
                    )
                )
        matches = [
            (i, d)
            for i, d in enumerate(devices)
            if query in " ".join([d.name, *d.fields.keys(), *d.fields.values()]).casefold()
        ]
        use_tabs = category not in ("Overview", "Slot map")
        if category == "Slot map":
            summary = [
                d
                for _, d in matches
                if "Connection" in d.fields
                and any(k.startswith("Rated ") or k == "Slot maximum" for k in d.fields)
            ]
            if summary:
                layout.addWidget(slot_summary(summary))
        self.pickers[category].setVisible(use_tabs and len(matches) > 1)
        self.pickers[category].setText(f"Devices ({len(matches)})")
        if use_tabs and len(devices) > 1:
            bar = self.device_tabs[category]
            previous = bar.tabData(bar.currentIndex())
            bar.blockSignals(True)
            if [bar.tabData(i) for i in range(bar.count())] != [(i, d.name) for i, d in matches]:
                while bar.count():
                    bar.removeTab(0)
                for i, d in matches:
                    name = d.name if len(d.name) < 36 else d.name[:32] + "…"
                    index = bar.addTab(f"{i + 1}  {name.replace('&', '&&')}")
                    bar.setTabData(index, (i, d.name))
                    bar.setTabToolTip(index, d.name)
                    if previous == (i, d.name):
                        bar.setCurrentIndex(index)
            bar.blockSignals(False)
            bar.setVisible(bool(matches))
            if matches:
                matches = [matches[bar.currentIndex()]]
        else:
            self.device_tabs[category].hide()
        for _, device in matches:
            card = QFrame()
            card.setObjectName("card")
            card_layout = QVBoxLayout(card)
            card_layout.setContentsMargins(20, 17, 20, 17)
            card_layout.setSpacing(12)
            card_layout.addWidget(label(device.name, "device"))
            if category == "Storage" and (key := drive_key(device, self.report.platform)):
                self.io_key = key
                self.io_sample, self.io_time = None, 0
                card_layout.addWidget(label("LIVE DISK ACTIVITY   ·   1 SECOND", "eyebrow"))
                self.io_label = label("", "device")
                card_layout.addWidget(self.io_label)
                self.update_io()
                self.io_timer.start()
            for key, value in device.fields.items():
                row = QHBoxLayout()
                field_label = label(key, "field")
                field_label.setFixedWidth(225)
                row.addWidget(field_label, 0, Qt.AlignmentFlag.AlignTop)
                row.addWidget(label(value), 1)
                card_layout.addLayout(row)
            layout.addWidget(card)
        if not matches:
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
