"""The Convert to regular project popup: destination, review, copying, then finishing setup."""
import html
import os
import threading

from PySide6.QtCore import QObject, QRunnable, Qt, QThreadPool, Signal
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import (
    QDialog, QHBoxLayout, QLabel, QPlainTextEdit, QProgressBar, QScrollArea,
    QStackedWidget, QVBoxLayout, QWidget)

from . import convert, launch
from .db import Database
from .dialogs import FolderField, label
from .file_tree import FileTree, copied_tree, ignored_tree
from .ui import button


class Signals(QObject):
    progress = Signal(int, str)       # files copied, file being copied
    committing = Signal()             # too late to cancel
    done = Signal(bool, str, str)     # moved, error or run file warning, why the original is still there


class Work(QRunnable):
    """Converts a project with its own database connection."""

    def __init__(self, db_path, *job):
        super().__init__()
        self.db_path, self.job = db_path, job
        self.signals, self.cancel = Signals(), threading.Event()

    def run(self):
        moved, message, left, db = False, "", "", None
        pid, old, new, rules, plan = self.job
        try:
            db = Database(self.db_path)
            message = convert.convert(db, pid, new, rules, plan, self.signals.progress.emit,
                                      self.cancel.is_set, self.signals.committing.emit)
            moved = True
            left = convert.recycle(old)
        except convert.Cancelled:
            pass
        except Exception as e:  # shown in the popup
            if moved:
                left = str(e) or type(e).__name__
            else:
                message = str(e) or type(e).__name__
        finally:
            if db:
                db.close()
        self.signals.done.emit(moved, message, left)


class Page(QWidget):
    """One screen, with its buttons along the bottom."""

    def __init__(self, title):
        super().__init__()
        self.box = QVBoxLayout(self)
        self.box.setContentsMargins(24, 24, 24, 24)
        self.box.setSpacing(8)
        self.box.addWidget(label(title, "popupTitle"))
        self.error = label(name="error", select=True)
        self.error.hide()

    def show_error(self, text):
        self.error.setText(text)
        self.error.setVisible(bool(text))

    def finish(self, *buttons, left=()):
        """Add the error line and buttons. The last button is the main one."""
        row = QHBoxLayout()
        for b in left:
            row.addWidget(b)
        row.addStretch()
        for b in buttons:
            row.addWidget(b)
        for b in (*left, *buttons):
            b.setAutoDefault(False)
        self.box.addWidget(self.error)
        self.box.addSpacing(8)
        self.box.addLayout(row)


class ConvertProject(QDialog):
    def __init__(self, parent, db, project):
        super().__init__(parent)
        self.db, self.project, self.old = db, project, project["path"]
        self.new, self.rules, self.plan, self.work = "", [], None, None
        self.moved = self.cancelled = False
        self.setWindowTitle("Convert to regular project")
        self.resize(760, 640)
        self.pages = QStackedWidget()
        box = QVBoxLayout(self)
        box.setContentsMargins(0, 0, 0, 0)
        box.addWidget(self.pages)
        for build in (self._destination, self._review, self._copying, self._finish):
            self.pages.addWidget(build())
        self._show_target()

    # ---- 1. destination --------------------------------------------------
    def _destination(self):
        page = self.destination = Page("Choose where to move this project")
        self.folder = FolderField("")
        self.folder.edit.setPlaceholderText("Choose a folder")
        self.target = label(name="path", select=True)
        self.to_review = button("Next", self._open_review)
        self.to_review.setObjectName("main")
        page.box.addSpacing(8)
        page.box.addWidget(label("Move into this folder", "heading"))
        page.box.addWidget(self.folder)
        page.box.addSpacing(12)
        page.box.addWidget(label("New project location", "heading"))
        page.box.addWidget(self.target)
        page.box.addStretch()
        page.finish(button("Cancel", self.reject), self.to_review)
        self.folder.edit.textChanged.connect(self._show_target)
        self.folder.edit.returnPressed.connect(self.to_review.click)
        return page

    def _show_target(self):
        folder = self.folder.path()
        self.to_review.setEnabled(bool(folder))
        self.target.setText(os.path.join(folder, os.path.basename(self.old)) if folder
                            else "Choose a folder to see the full path.")
        self.destination.show_error("")

    def _open_review(self):
        try:
            self.new = convert.destination(self.db, self.old, self.folder.path())
        except (ValueError, OSError) as e:
            self.destination.show_error(str(e))
            return
        self.review.show_error("")
        self._load()
        self.pages.setCurrentWidget(self.review)

    # ---- 2. review -------------------------------------------------------
    def _review(self):
        page = self.review = Page("Review what will be copied")
        colors = self.parent().rows.colors
        self.copied, self.ignored = FileTree("Will be copied", colors), FileTree("Will be ignored", colors)
        self.copied_title = label(name="heading", wrap=False)
        self.ignored_title = label(name="heading", wrap=False)
        lists = QHBoxLayout()
        lists.setSpacing(24)
        for title, items in ((self.copied_title, self.copied), (self.ignored_title, self.ignored)):
            column = QVBoxLayout()
            column.setSpacing(6)
            column.addWidget(title)
            column.addWidget(items, 1)
            lists.addLayout(column, 1)
        key = label(name="soft")
        key.setTextFormat(Qt.TextFormat.RichText)
        key.setText(f"<span style='color:{colors['ignored']}'>Red</span> = ignored")
        self.route = label(name="path", select=True)
        self.start = button("Next", self._start)
        self.start.setObjectName("main")
        page.box.addWidget(self.route)
        page.box.addSpacing(8)
        page.box.addLayout(lists, 1)
        page.box.addWidget(key)
        page.box.addSpacing(8)
        page.box.addWidget(label(convert.NOTE))
        page.finish(button("Cancel", self.reject), self.start, left=(
            button("Open ignore list", self._open_list), button("Refresh", self._refresh)))
        return page

    def _list_path(self):
        return self.db.ignore_file()

    def _open_list(self):
        try:
            launch.open_file(self._list_path())
        except OSError as e:
            self.review.show_error(str(e))

    def _refresh(self):
        self.review.show_error("")
        self._load()

    def _load(self):
        """Fill both trees from the ignore list and the project as they are now."""
        self.route.setText(f"From: {self.old}\nTo: {self.new}")
        self.plan = None
        QGuiApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            self.rules = convert.read_rules(self._list_path())
            self.plan = convert.preview(self.old, self.rules)
        except (ValueError, OSError) as e:
            self.review.show_error(str(e))
        finally:
            QGuiApplication.restoreOverrideCursor()
        plan = self.plan or convert.Preview()
        self.copied.show_tree(copied_tree(plan))
        self.ignored.show_tree(ignored_tree(plan), plan.links)
        self.copied_title.setText(f"Will be copied ({len(plan.copied_top())})")  # at the top level
        self.ignored_title.setText(f"Will be ignored ({len(plan.ignored)})")  # at every level
        self.start.setEnabled(self.plan is not None)

    # ---- 3. copying ------------------------------------------------------
    def _copying(self):
        page = self.copying = Page("Copying project")
        self.bar = QProgressBar()
        self.bar.setTextVisible(False)
        self.status = label(name="path", wrap=False)
        self.cancel = button("Cancel", self.reject)
        page.box.addSpacing(8)
        page.box.addWidget(self.bar)
        page.box.addWidget(self.status)
        page.box.addStretch()
        page.finish(self.cancel)
        return page

    def _start(self):
        try:  # the folder may have changed since it was chosen
            self.new = convert.destination(self.db, self.old, self.folder.path())
        except (ValueError, OSError) as e:
            self.review.show_error(str(e))
            return
        self.bar.setRange(0, max(len(self.plan.files), 1))
        self.bar.setValue(0)
        self.status.setText("Starting")
        self.cancel.setEnabled(True)
        self.pages.setCurrentWidget(self.copying)
        self.work = Work(self.db.path, self.project["id"], self.old, self.new, self.rules, self.plan)
        self.work.setAutoDelete(False)
        self.work.signals.progress.connect(self._progress)
        self.work.signals.committing.connect(self._committing)
        self.work.signals.done.connect(self._done)
        QThreadPool.globalInstance().start(self.work)

    def _progress(self, count, name):
        self.bar.setValue(count)
        if not self.work.cancel.is_set():
            name = self.status.fontMetrics().elidedText(  # long names must not widen the popup
                name or "Checking the copy", Qt.TextElideMode.ElideMiddle, self.bar.width() - 8)
            self.status.setText(f"{count} of {len(self.plan.files)} files\n{name}")

    def _committing(self):
        self.cancel.setEnabled(False)
        self.status.setText("Updating the index and recycling the original")

    def _done(self, moved, message, left):
        cancelled, self.work = self.work.cancel.is_set(), None
        if moved:
            self.moved = True
            self._show_finish(message, left)
        elif message:
            self._load()  # show what is there now, ready for another try
            self.review.show_error(f"The project was not moved. {message}")
            self.pages.setCurrentWidget(self.review)
        elif cancelled:
            self.reject()

    def reject(self):
        """Cancel, Escape and the window's close button. A running copy is stopped and cleaned up first."""
        if self.work:
            if self.cancel.isEnabled():
                self.work.cancel.set()
                self.cancel.setEnabled(False)
                self.status.setText("Cancelling and removing the partial copy")
            return
        self.cancelled = not self.moved
        super().reject()

    # ---- 4. finish setup -------------------------------------------------
    def _finish(self):
        page = self.finish = Page(convert.MOVED)
        self.details = QLabel()
        self.details.setTextFormat(Qt.TextFormat.RichText)
        self.details.setWordWrap(True)
        self.details.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.details.setAlignment(Qt.AlignmentFlag.AlignTop)
        scroll = QScrollArea()
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        scroll.setWidgetResizable(True)
        scroll.setWidget(self.details)
        self.details.setObjectName("info")
        self.message = QPlainTextEdit(readOnly=True)
        self.message.setObjectName("code")
        self.message.setFixedHeight(130)
        self.again = button("Try again", self._recycle_again)
        self.again.setAutoDefault(False)
        self.again.hide()
        self.left = label(name="error", select=True)
        self.left.hide()
        kept = QHBoxLayout()
        kept.addWidget(self.left, 1)
        kept.addWidget(self.again)
        self.copy = button("Copy AI message", self._copy)
        self.open_agent = button("", self._open_agent)
        done = button("Done", self.accept)
        done.setObjectName("main")
        page.box.addLayout(kept)
        page.box.addWidget(scroll, 1)
        page.box.addWidget(self.message)
        page.finish(done, left=(self.copy, self.open_agent))
        return page

    def _show_finish(self, warning, left):
        run = self.db.project(self.project["id"])["run"]["text"]
        esc = html.escape
        items = "".join(f"<li style='margin-bottom:6px'><b>{esc(lead)}:</b> {esc(text)}</li>"
                        for lead, text in convert.steps(run, self.new))
        self.details.setText(
            f"<p><b>New location:</b> {esc(self.new)}<br><b>Not copied:</b> "
            f"{esc(convert.ignored_text(self.plan))}</p><ul style='margin-left:-20px'>{items}</ul>"
            f"<p>{esc(convert.RECOMMEND)}</p>")
        self.message.setPlainText(convert.ai_message(self.old, self.new, self.plan))
        self.open_agent.setText(f"Open {self.db.setting('agent')}")
        self.finish.show_error(warning)
        self._show_left(left)
        self.pages.setCurrentWidget(self.finish)

    def _show_left(self, why):
        self.left.setText(f"The original folder was not recycled. {why}\nIt is still at {self.old}")
        self.left.setVisible(bool(why))
        self.again.setVisible(bool(why))

    def _recycle_again(self):
        QGuiApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            why = convert.recycle(self.old)
        finally:
            QGuiApplication.restoreOverrideCursor()
        self._show_left(why)

    def _copy(self):
        QGuiApplication.clipboard().setText(self.message.toPlainText())
        self.copy.setText("Copied")

    def _open_agent(self):
        try:
            launch.open_agent(self.db.setting("agent"), self.new)
        except (OSError, ValueError) as e:
            self.finish.show_error(str(e))
