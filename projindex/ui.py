"""Window, background jobs and small helpers that the screens are built on."""
import sys
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QEvent, QObject, QRunnable, Qt, QThreadPool, QTimer, Signal
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication, QMainWindow, QPushButton

from . import launch, review, scan
from .db import Database

PATH = Qt.ItemDataRole.UserRole


def when(ts):
    return datetime.fromtimestamp(ts).strftime("%b %d, %Y") if ts else "unknown"


def button(text, slot, tip=""):
    b = QPushButton(text)
    b.clicked.connect(lambda: slot())
    b.setToolTip(tip)
    return b


class Signals(QObject):
    done = Signal(str, int, str)  # job kind, project id, error text


class Job(QRunnable):
    """Scans or reviews one project with its own database connection."""

    def __init__(self, kind, pid, db_path, signals):
        super().__init__()
        self.kind, self.pid, self.db_path, self.signals = kind, pid, db_path, signals

    def run(self):
        error, db = "", None
        try:
            db = Database(self.db_path)
            p = db.project(self.pid)
            db.save_scan(self.pid, scan.scan(p["path"], db.nested_projects(p["path"])))
            if self.kind == "review":
                db.save_review(self.pid, review.review(db.project(self.pid)))
        except Exception as e:  # shown in the UI
            error = str(e) or type(e).__name__
        finally:
            if db:
                db.close()
        try:
            self.signals.done.emit(self.kind, self.pid, error)
        except RuntimeError:
            pass  # the window has already closed


class AppWindow(QMainWindow):
    """A window with the database and background jobs. Subclasses define refresh()."""

    def __init__(self, title, db_path=None, kinds=("scan",)):
        super().__init__()
        self.setWindowTitle(title)
        self.resize(1150, 760)
        self.db = Database(db_path)
        self.signals = Signals()
        self.signals.done.connect(self._done)
        # Separate pools, so slow AI reviews never hold up scans.
        self.pools = {kind: QThreadPool() for kind in kinds}
        for pool in self.pools.values():
            pool.setMaxThreadCount(2)
        self.refresh_timer = QTimer(self, singleShot=True, interval=300)
        self.refresh_timer.timeout.connect(self.refresh)
        self.seen = self._version()

    def refresh(self):
        raise NotImplementedError

    def _version(self):
        """A number that changes when another connection, such as the other app, writes."""
        return self.db.con.execute("PRAGMA data_version").fetchone()[0]

    def check_outside_changes(self):
        version = self._version()
        if version != self.seen:
            self.seen = version
            self.refresh_timer.start()

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() == QEvent.Type.ActivationChange and self.isActiveWindow():
            self.check_outside_changes()

    def start(self, kind, pid):
        self.pools[kind].start(Job(kind, pid, self.db.path, self.signals))

    def _done(self, kind, pid, error):
        name = self.db.project(pid)["name"]
        if error:
            self.statusBar().showMessage(f"{name}: {kind} failed: {error}")
        else:
            self.statusBar().showMessage(f"{name}: {kind} finished", 5000)

    def closeEvent(self, event):
        for pool in self.pools.values():
            pool.clear()
        for pool in self.pools.values():
            pool.waitForDone(5000)
        super().closeEvent(event)


def run_app(window_class):
    app = QApplication(sys.argv)
    launch.clean_environment()
    app.setWindowIcon(QIcon(str(Path(__file__).with_name("icon.ico"))))
    win = window_class()
    win.show()
    sys.exit(app.exec())
