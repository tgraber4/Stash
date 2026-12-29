"""Projects app: find, open, run and create projects."""
import time
from datetime import date, datetime

from PySide6.QtCore import QSize, Qt, QTimer
from PySide6.QtGui import QGuiApplication, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QApplication, QFileDialog, QFrame, QHBoxLayout, QLineEdit, QListWidget, QListWidgetItem,
    QMessageBox, QScrollArea, QStackedWidget, QVBoxLayout, QWidget)

from . import launch, summaries, theme
from .convert_dialog import ConvertProject
from .db import drop_old_commands
from .dialogs import AdvancedInfo, NewProject, RunInstructions, Settings, label
from .picker import FindProjects, Setup
from .ui import PATH, AppWindow, button, run_app, when

RESCAN_AFTER = 12 * 3600
RECENT = 12


def short_day(ts):
    """Today, Yesterday, Dec 22, or Dec 22, 2024 for other years."""
    if not ts:
        return ""
    day, today = datetime.fromtimestamp(ts).date(), date.today()
    if 0 <= (today - day).days < 2:
        return ("Today", "Yesterday")[(today - day).days]
    return f"{day:%b} {day.day}" + ("" if day.year == today.year else f", {day.year}")


def row(*widgets):
    box = QHBoxLayout()
    box.setSpacing(8)
    for w in widgets:
        box.addWidget(w)
    box.addStretch()
    return box


class SearchBox(QLineEdit):
    """Down moves into the list, Enter picks the first result and Escape clears."""

    def __init__(self, page):
        super().__init__(placeholderText="Search projects by name")
        self.page = page
        self.setClearButtonEnabled(True)

    def keyPressEvent(self, event):
        key, found = event.key(), self.page.list
        if key == Qt.Key.Key_Escape:
            self.clear()
        elif key in (Qt.Key.Key_Down, Qt.Key.Key_Return, Qt.Key.Key_Enter) and found.count():
            found.setCurrentRow(0)
            if key == Qt.Key.Key_Down:
                found.setFocus()
        else:
            super().keyPressEvent(event)


class ProjectsPage(QWidget):
    def __init__(self, win):
        super().__init__()
        self.win, self.db, self.current, self.items, self.shown = win, win.db, None, [], None
        self.asked = {}  # project id -> agent opened to write its summary

        # Top bar
        self.ai_search = button("", self._ai_search)
        self.new = button("New project", self._new)
        self.settings = button("", self._settings, "Settings")
        self.settings.setObjectName("settings")
        self.settings.setAccessibleName("Settings")
        self.settings.setIconSize(QSize(20, 20))
        bar = QFrame(objectName="bar")
        top = QHBoxLayout(bar)
        top.setContentsMargins(16, 10, 16, 10)
        top.setSpacing(8)
        top.addWidget(label("Project Index", "appTitle", wrap=False))
        top.addStretch()
        for b in (self.ai_search, self.new, self.settings):
            top.addWidget(b)

        # Projects section
        self.search = SearchBox(self)
        self.search.textChanged.connect(lambda: self.draw_list())
        self.list_title = label(name="listTitle")
        self.list = QListWidget()
        self.list.setMouseTracking(True)
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.rows = theme.ProjectRow(self.list)
        self.list.setItemDelegate(self.rows)
        self.list.itemSelectionChanged.connect(self._selected)
        self.none = label("No options found", "soft")
        self.none.setAlignment(Qt.AlignmentFlag.AlignTop)
        self.none.setContentsMargins(10, 8, 10, 8)
        side = QFrame(objectName="side")
        side.setFixedWidth(340)
        left = QVBoxLayout(side)
        left.setContentsMargins(8, 16, 8, 8)
        left.setSpacing(8)
        for w in (self.search, self.list_title):
            wrap = QHBoxLayout()
            wrap.setContentsMargins(8, 0, 8, 0)
            wrap.addWidget(w)
            left.addLayout(wrap)
        left.addWidget(self.list, 1)
        left.addWidget(self.none, 1)

        # Project info section
        self.name = label(name="projectName")
        self.badge = label("Temp", "badge", wrap=False)
        self.path = label(name="path", select=True)
        self.locate = button("Update folder path", self._locate)
        self.missing = label("This folder can't be found. It may have been moved or deleted.", "error")
        self.agent = button("", lambda: self.open_with(
            lambda path: launch.open_agent(self.db.setting("agent"), path)))
        self.open_buttons = [
            button("Open in VS Code", lambda: self.open_with(launch.open_vscode)), self.agent,
            button("Open terminal", lambda: self.open_with(launch.open_terminal)),
            button("Open folder", lambda: self.open_with(launch.open_folder))]
        self.run = button("Run", self._run)
        self.run.setObjectName("main")
        self.run.setMinimumWidth(120)
        self.view_run = button("", lambda: self._popup(RunInstructions))
        self.run_note = label(name="soft")
        self.advanced = button("Advanced info", lambda: self._popup(AdvancedInfo))
        self.convert = QFrame(objectName="convert")
        convert = QHBoxLayout(self.convert)
        convert.setContentsMargins(16, 16, 16, 16)
        convert.setSpacing(16)
        convert.addWidget(label("This project is in the temp folder. Convert it to move it "
                                "somewhere permanent."), 1)
        self.convert_button = button("Convert to regular project", self._convert)
        convert.addWidget(self.convert_button)

        self.no_summary = QFrame(objectName="convert")
        note = QHBoxLayout(self.no_summary)
        note.setContentsMargins(16, 16, 16, 16)
        note.setSpacing(16)
        self.summary_note = label()
        self.add_summary = button("", self._add_summary)
        note.addWidget(self.summary_note, 1)
        note.addWidget(self.add_summary)

        self.detail = QWidget()
        self.detail.setMaximumWidth(680)
        info = QVBoxLayout(self.detail)
        info.setContentsMargins(0, 0, 0, 0)
        info.setSpacing(8)
        title = QHBoxLayout()
        title.setSpacing(10)
        title.addWidget(self.name)
        title.addWidget(self.badge, 0, Qt.AlignmentFlag.AlignVCenter)
        title.addStretch()
        info.addLayout(title)
        info.addWidget(self.path)
        info.addWidget(self.missing)
        info.addLayout(row(self.locate))
        info.addSpacing(16)
        info.addWidget(label("Open project", "heading"))
        info.addLayout(row(*self.open_buttons))
        info.addSpacing(20)
        info.addLayout(row(self.run, self.view_run))
        info.addWidget(self.run_note)
        info.addSpacing(20)
        info.addLayout(row(self.advanced))
        info.addSpacing(20)
        info.addWidget(self.no_summary)
        info.addSpacing(8)
        info.addWidget(self.convert)
        self.empty = QWidget()
        none_yet = QVBoxLayout(self.empty)
        none_yet.setContentsMargins(0, 0, 0, 0)
        none_yet.setSpacing(16)
        none_yet.addWidget(label("No projects yet", "pageTitle"))
        none_yet.addWidget(label("Create one with New project, or add the ones you already have.", "soft"))
        find = button("Find projects on this computer", self.find_projects)
        find.setObjectName("main")
        none_yet.addLayout(row(find))
        panel = QWidget(objectName="info")
        right = QVBoxLayout(panel)
        right.setContentsMargins(48, 36, 48, 36)
        right.addWidget(self.detail)
        right.addWidget(self.empty)
        right.addStretch()
        scroll = QScrollArea()
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setWidgetResizable(True)
        scroll.setWidget(panel)

        body = QHBoxLayout()
        body.setSpacing(0)
        body.addWidget(side)
        body.addWidget(scroll, 1)
        page = QVBoxLayout(self)
        page.setContentsMargins(0, 0, 0, 0)
        page.setSpacing(0)
        page.addWidget(bar)
        page.addLayout(body, 1)
        QShortcut(QKeySequence.StandardKey.Find, self, self.search.setFocus)
        self.refresh()

    # ---- list ------------------------------------------------------------
    def refresh(self):
        """Reload everything from the database."""
        self.items = self.db.projects()
        if self.current not in [p["id"] for p in self.items]:
            self.current = self.items[0]["id"] if self.items else None
        self.ai_search.setText(f"Search with AI ({self.db.setting('search_agent')})")
        self.agent.setText(self.db.setting("agent"))
        self.draw_list()
        self.draw_info()

    def draw_list(self):
        text = self.search.text().strip().lower()
        found = [p for p in self.items if text in p["name"].lower()] if text else self.items[:RECENT]
        self.list_title.setText(f"Search results ({len(found)})" if text else "Recent projects")
        self.list.setVisible(bool(found))
        self.none.setVisible(bool(text) and not found)
        rows = [(p["id"], p["name"], short_day(p["last_opened"] or p["last_modified"]),
                 (f"Opened {when(p['last_opened'])}" if p["last_opened"]
                  else f"Modified {when(p['last_modified'])}") + f"\n{p['path']}") for p in found]
        self.list.blockSignals(True)
        if rows != self.shown:  # leave the list alone, and its scroll position, when nothing changed
            self.shown = rows
            self.list.clear()
            for pid, name, day, tip in rows:
                item = QListWidgetItem(name)
                item.setData(PATH, pid)
                item.setData(self.rows.DATE, day)
                item.setToolTip(tip)
                self.list.addItem(item)
        ids = [r[0] for r in rows]
        self.list.setCurrentRow(ids.index(self.current) if self.current in ids else -1)
        self.list.blockSignals(False)

    def _selected(self):
        picked = self.list.selectedItems()
        if picked:
            self.current = picked[0].data(PATH)
            self.draw_info()

    # ---- project info ----------------------------------------------------
    def draw_info(self):
        p = self.db.project(self.current) if self.current is not None else None
        self.detail.setVisible(bool(p))
        self.empty.setVisible(not p)
        if not p:
            return
        here, has_run = not p["missing"], p["run"]["text"] is not None
        self.name.setText(p["name"])
        self.name.setWordWrap(len(p["name"]) > 30)  # short names keep the tag right beside them
        self.path.setText(p["path"])
        temp = self.db.is_temp(p["path"])
        self.badge.setVisible(temp)
        self.convert.setVisible(temp)
        agent = self.db.setting("agent")
        self.no_summary.setVisible(here and not p["summary"].strip())
        self.add_summary.setText(f"Add summary with {agent}")
        self.summary_note.setText(
            f"{self.asked[p['id']]} is writing the summary in the terminal that opened. It will be in "
            "Advanced info when it is done." if p["id"] in self.asked else
            "This project has no summary. We recommend having AI add one, so the project is easier to find.")
        self.missing.setVisible(not here)
        self.locate.setVisible(not here)
        for b in (*self.open_buttons, self.convert_button):
            b.setEnabled(here)
        self.run.setEnabled(here and has_run)
        self.view_run.setText("View run instructions" if has_run else "Add run instructions")
        self.run_note.setVisible(not has_run)
        self.run_note.setText("This project has no run instructions yet. " + p["run"]["note"])

    def open_with(self, opener):
        if self._try("Could not open", lambda: opener(self.db.project(self.current)["path"])):
            self.db.touch(self.current)
            self.refresh()

    def _run(self):
        path = self.db.project(self.current)["run"]["path"]
        if path:
            self.open_with(lambda _: launch.run_file(path))
        else:  # the batch file was removed since it was shown
            self.refresh()

    def _try(self, title, action):
        try:
            action()
        except (OSError, ValueError) as e:
            QMessageBox.warning(self, title, str(e))
            return False
        return True

    def _popup(self, dialog):
        if dialog(self, self.db, self.db.project(self.current)).exec():
            self.refresh()
            self.win.statusBar().showMessage("Saved", 3000)

    def _add_summary(self):
        project, agent = self.db.project(self.current), self.db.setting("agent")
        if self._try(f"Could not open {agent}", lambda: summaries.start(self.db, agent, [project])):
            self.asked[self.current] = agent
            self.draw_info()

    def _locate(self):
        path = QFileDialog.getExistingDirectory(self, "Choose the project's current folder")
        if path and self._try("Could not update folder path", lambda: self.db.relocate(self.current, path)):
            self.win.start("scan", self.current)
            self.refresh()

    def _convert(self):
        pid = self.current
        dialog = ConvertProject(self, self.db, self.db.project(pid))
        dialog.exec()
        if dialog.moved:
            self.current = pid
            self.win.start("scan", pid)
            self.win.statusBar().showMessage("Converted to a regular project", 5000)
        elif dialog.cancelled:
            self.win.statusBar().showMessage("Conversion cancelled. The project was not moved.", 5000)
        self.refresh()

    # ---- top bar ---------------------------------------------------------
    def _new(self):
        dialog = NewProject(self, self.db)
        if dialog.exec():
            self.show_new(dialog.created)

    def show_new(self, pid):
        self.current = pid
        self.search.clear()
        self.refresh()
        self.win.start("scan", pid)
        self.win.statusBar().showMessage("Project created", 5000)

    def _settings(self):
        dialog = Settings(self, self.db)
        dialog.find.clicked.connect(lambda: self.find_projects(dialog))
        if dialog.exec():
            self.refresh()
            self.win.statusBar().showMessage("Settings saved", 3000)

    def find_projects(self, parent=None):
        FindProjects(parent or self, self.win).exec()
        self.refresh()
        self.win.show_scanning()

    def _ai_search(self):
        self._try("Could not open AI search", lambda: launch.open_ai_search(
            self.db.setting("search_agent"), self.db.projects(), self.db.path.parent / "ai search"))


class ProjectsWindow(AppWindow):
    def __init__(self, db_path=None):
        QApplication.setStyle("Fusion")  # draws the same in light and dark
        super().__init__("Project Index", db_path)
        drop_old_commands(self.db)
        self.setMinimumSize(940, 520)
        self.scanned, self.scanning, self.announce = set(), 0, False
        self.projects = ProjectsPage(self)
        self.screens = QStackedWidget()
        self.screens.addWidget(self.projects)
        self.setCentralWidget(self.screens)
        self.setup = None
        if not self.db.setting("setup_done"):
            self.setup = Setup(self)
            self.setup.finished.connect(self._setup_finished)
            self.screens.addWidget(self.setup)
            self.screens.setCurrentWidget(self.setup)
            self.statusBar().hide()
        self.set_theme()
        self.summary_timer = QTimer(self, interval=2000)
        self.summary_timer.timeout.connect(self.collect_summaries)
        self.summary_timer.start()
        QGuiApplication.styleHints().colorSchemeChanged.connect(self.set_theme)
        self.projects.search.setFocus()
        for p in self.db.projects():
            if not p["missing"] and time.time() - (p["scanned_at"] or 0) > RESCAN_AFTER:
                self.start("scan", p["id"])

    def collect_summaries(self):
        """Add summaries an AI agent has finished, including any from while the app was closed."""
        if QApplication.activeModalWidget():
            return  # an open popup could save over them
        added = summaries.collect(self.db)
        if added:
            self.projects.refresh()
            self.statusBar().showMessage(f"{added} summar{'y' if added == 1 else 'ies'} added", 5000)
            if self.setup:
                self.setup.show_progress()

    def _setup_finished(self):
        self.screens.setCurrentWidget(self.projects)
        self.statusBar().show()
        self.projects.refresh()
        self.projects.search.setFocus()
        self.show_scanning()

    def show_scanning(self):
        """Say how many scans are left, until they finish."""
        self.announce = self.scanning > 0
        if self.announce:
            self.statusBar().showMessage(f"Scanning {self.scanning} project{'s' * (self.scanning != 1)}...")

    def set_theme(self, scheme=None):
        dark = (scheme or QGuiApplication.styleHints().colorScheme()) == Qt.ColorScheme.Dark
        colors = theme.DARK if dark else theme.LIGHT
        self.projects.rows.colors = colors
        self.projects.settings.setIcon(theme.gear(colors["ink"]))
        self.setStyleSheet(theme.STYLE % colors)

    def refresh(self):
        self.projects.refresh()
        # Finish scans that the app was closed before doing.
        for p in self.db.projects():
            if not p["scanned_at"] and not p["missing"] and p["id"] not in self.scanned:
                self.start("scan", p["id"])

    def start(self, kind, pid):
        self.scanned.add(pid)
        self.scanning += 1
        super().start(kind, pid)

    def _done(self, kind, pid, error):
        self.scanning -= 1
        if self.announce:
            self.show_scanning()
            if not self.announce:
                self.statusBar().clearMessage()
        if error:  # routine background scans stay quiet
            super()._done(kind, pid, error)
        self.refresh_timer.start()  # groups many finished scans into one refresh


def main():
    run_app(ProjectsWindow)
