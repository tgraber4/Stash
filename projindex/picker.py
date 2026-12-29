"""Choosing which folders on this computer are projects: first-time setup and Find projects."""
import os

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox, QDialog, QFileDialog, QFrame, QHBoxLayout, QHeaderView, QListWidget, QProgressBar,
    QStackedWidget,    QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget)

from . import launch, scan, summaries
from .db import is_inside
from .dialogs import Choice, FolderField, check_temp_folder, label
from .ui import PATH, button

FILLED = PATH + 1


class Picker(QWidget):
    """A folder tree where checked folders are projects. Every change is saved straight away."""
    changed = Signal()

    def __init__(self, win, review=False):
        super().__init__()
        self.win, self.db, self.review, self.root = win, win.db, review, None
        self.choose = button("Choose folder", self._choose)
        self.where = label(name="path")
        self.hidden = QCheckBox("Show hidden folders")
        self.hidden.setVisible(review)
        self.hidden.toggled.connect(lambda: self.root and self.open_root(self.root))
        top = QHBoxLayout()
        top.setSpacing(8)
        top.addWidget(self.choose)
        top.addWidget(self.where, 1)
        top.addWidget(self.hidden)

        self.tree = QTreeWidget(objectName="folders")
        self.tree.setAccessibleName("Folders")
        self.tree.setHeaderHidden(True)
        self.tree.setColumnCount(2)
        self.tree.header().setStretchLastSection(False)
        self.tree.header().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.tree.header().setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        self.tree.itemExpanded.connect(self._opened)
        self.tree.itemCollapsed.connect(lambda _: self._update_mark())
        self.tree.itemChanged.connect(self._checked)
        self.tree.currentItemChanged.connect(self._show_contents)

        start = QFrame(objectName="folders")
        box = QVBoxLayout(start)
        box.setSpacing(12)
        first = button("Choose folder", self._choose)
        first.setObjectName("main")
        title = label("Choose a folder that contains your projects", "heading")
        more = label("You can do this for as many folders as you like.", "soft")
        box.addStretch()
        for w in (title, more):
            w.setAlignment(Qt.AlignmentFlag.AlignCenter)
            box.addWidget(w)
        box.addWidget(first, 0, Qt.AlignmentFlag.AlignCenter)
        box.addStretch()
        self.left = QStackedWidget()
        self.left.addWidget(start)
        self.left.addWidget(self.tree)

        self.contents_title = label("Folder contents", "heading")
        self.contents = QListWidget(objectName="code")
        self.contents.setAccessibleName("Folder contents")
        self.contents.setSelectionMode(QListWidget.SelectionMode.NoSelection)
        self.contents.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        side = QFrame(objectName="folders")
        side.setFixedWidth(270)
        right = QVBoxLayout(side)
        right.setContentsMargins(12, 10, 12, 10)
        right.addWidget(self.contents_title)
        right.addWidget(self.contents, 1)
        body = QHBoxLayout()
        body.setSpacing(16)
        body.addWidget(self.left, 1)
        body.addWidget(side)

        self.mark = button("Mark the rest as reviewed", self._mark_rest,
                           "Records the unchecked folders at this level as not projects")
        self.mark.setAutoDefault(False)
        self.mark.setVisible(review)
        self.mark.setEnabled(False)
        page = QVBoxLayout(self)
        page.setContentsMargins(0, 0, 0, 0)
        page.setSpacing(14)
        page.addLayout(top)
        page.addLayout(body, 1)
        for b in (self.choose, first):
            b.setAutoDefault(False)

    def _choose(self):
        path = QFileDialog.getExistingDirectory(self, "Choose a folder that contains your projects",
                                                self.root or "")
        if path:
            self.open_root(path)

    def open_root(self, path):
        self.root = os.path.normpath(path)
        self.where.setText(self.root)
        self.choose.setText("Choose another folder")
        self.left.setCurrentWidget(self.tree)
        self.tree.clear()
        self._fill(self.tree.invisibleRootItem(), self.root)
        self._show_contents(None)

    # ---- tree ------------------------------------------------------------
    def _opened(self, item):
        """Load a folder's children the first time it is expanded."""
        if not item.data(0, FILLED):
            item.setData(0, FILLED, True)
            self._fill(item, item.data(0, PATH))
        self._update_mark()

    def _fill(self, parent, path):
        policy = QTreeWidgetItem.ChildIndicatorPolicy
        self.tree.blockSignals(True)
        for child in scan.subfolders(path, self.hidden.isChecked()):
            item = QTreeWidgetItem([os.path.basename(child)])
            item.setData(0, PATH, child)
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(0, Qt.CheckState.Unchecked)
            item.setToolTip(0, child)
            item.setChildIndicatorPolicy(policy.ShowIndicator)
            parent.addChild(item)
        self.tree.blockSignals(False)
        if parent is not self.tree.invisibleRootItem() and not parent.childCount():
            parent.setChildIndicatorPolicy(policy.DontShowIndicatorWhenChildless)
        self._restyle()

    def _walk(self, item=None):
        item = item or self.tree.invisibleRootItem()
        for i in range(item.childCount()):
            yield item.child(i)
            yield from self._walk(item.child(i))

    def _restyle(self):
        """Show what the database says about each folder."""
        status = self.db.statuses()
        projects = [p for p, s in status.items() if s == "project"]
        levels = {os.path.normcase(p) for p in self.db.reviewed_levels()}
        self.tree.blockSignals(True)
        for item in self._walk():
            path = item.data(0, PATH)
            state = status.get(os.path.normcase(path))
            inside = state != "project" and any(is_inside(path, p) for p in projects)
            new = self.review and not state and os.path.normcase(os.path.dirname(path)) in levels
            item.setText(1, "Part of the project above" if inside else "New" if new else "")
            item.setCheckState(0, Qt.CheckState.Checked if state == "project"
                               else Qt.CheckState.Unchecked)
            colors = self.palette()
            for col in range(2):
                item.setForeground(col, colors.placeholderText() if inside else colors.text())
        self.tree.blockSignals(False)
        self._update_mark()

    def _checked(self, item, col):
        if col != 0:
            return
        path = item.data(0, PATH)
        if item.checkState(0) == Qt.CheckState.Checked:
            self.win.start("scan", self.db.set_project(path))
        else:
            self.db.set_not_project([path])
        # A nested change alters what belongs to the project around it.
        for p in self.db.projects():
            if is_inside(path, p["path"]) and not p["missing"]:
                self.win.start("scan", p["id"])
        self._restyle()
        self.changed.emit()

    # ---- review levels ---------------------------------------------------
    def _level(self):
        """The folder whose children are being reviewed: the open one, or the one around it."""
        item = self.tree.currentItem()
        if item and not item.isExpanded():
            item = item.parent()
        return item or self.tree.invisibleRootItem()

    def _update_mark(self):
        level = self._level()
        path = level.data(0, PATH) or self.root or ""
        inside = any(path and (os.path.normcase(p["path"]) == os.path.normcase(path)
                               or is_inside(path, p["path"])) for p in self.db.projects()) \
            if self.review else True
        self.mark.setEnabled(level.childCount() > 0 and not inside)
        name = f' in "{os.path.basename(path) or path}"' if path else ""
        self.mark.setText(f"Mark the rest{name} as reviewed".replace("&", "&&"))

    def _mark_rest(self):
        level = self._level()
        rest = [level.child(i).data(0, PATH) for i in range(level.childCount())
                if level.child(i).checkState(0) != Qt.CheckState.Checked]
        self.db.mark_level_reviewed(level.data(0, PATH) or self.root, rest)
        self._restyle()
        self.changed.emit()

    def _show_contents(self, item, _old=None):
        self._update_mark()
        self.contents.clear()
        if not item:
            self.contents_title.setText("Folder contents")
            return
        self.contents_title.setText(f"In {item.text(0)}")
        try:
            with os.scandir(item.data(0, PATH)) as it:
                found = sorted((not e.is_dir(), e.name.lower(), e.name) for e in it)
        except OSError as e:
            self.contents.addItem(e.strerror or str(e))
            return
        self.contents.addItems([name + ("" if is_file else "\\") for is_file, _, name in found[:200]])
        if len(found) > 200:
            self.contents.addItem(f"... and {len(found) - 200} more")
        if not found:
            self.contents.addItem("This folder is empty")


class FindProjects(QDialog):
    """The picker as a popup, for adding many existing projects after setup."""

    def __init__(self, parent, win):
        super().__init__(parent)
        self.setWindowTitle("Find projects on this computer")
        self.resize(960, 660)
        self.picker = Picker(win, review=True)
        self.picker.changed.connect(self._show_new)
        self.new = label()
        self.new_list = QListWidget()
        self.new_list.setAccessibleName("New folders")
        self.new_list.itemActivated.connect(
            lambda i: self.picker.open_root(os.path.dirname(i.text())))
        done = button("Done", self.accept)
        done.setObjectName("main")
        done.setAutoDefault(False)
        box = QVBoxLayout(self)
        box.setContentsMargins(24, 24, 24, 24)
        box.setSpacing(12)
        box.addWidget(label("Find projects on this computer", "popupTitle"))
        box.addWidget(self.new)
        box.addWidget(self.new_list)
        box.addWidget(self.picker, 1)
        row = QHBoxLayout()
        row.addWidget(self.picker.mark)
        row.addStretch()
        row.addWidget(done)
        box.addLayout(row)
        self._show_new()

    def _show_new(self):
        found = self.picker.db.new_folders(scan.subfolders)
        self.new_list.clear()
        self.new_list.addItems(found)
        for w in (self.new, self.new_list):
            w.setVisible(bool(found))
        self.new_list.setFixedHeight(max(self.new_list.sizeHintForRow(0), 20) * min(len(found), 4) + 6)
        self.new.setText(f"{len(found)} new folder{'s' * (len(found) != 1)} since you last looked. "
                         "Double-click one to show it.")


class Setup(QWidget):
    """First-time setup, shown in the main window until it is finished or skipped."""
    finished = Signal()

    def __init__(self, win):
        super().__init__()
        self.db = win.db
        self.step = label(name="soft", wrap=False)
        bar = QFrame(objectName="bar")
        top = QHBoxLayout(bar)
        top.setContentsMargins(16, 10, 16, 10)
        top.addWidget(label("Project Index", "appTitle", wrap=False))
        top.addStretch()
        top.addWidget(self.step)
        bar.setMinimumHeight(57)
        self.pages = QStackedWidget()
        page = QVBoxLayout(self)
        page.setContentsMargins(0, 0, 0, 0)
        page.setSpacing(0)
        page.addWidget(bar)
        page.addWidget(self.pages, 1)
        self.wanted = set()  # projects an agent was asked to summarise
        self.welcome, self.pick, self.temp_page = self._welcome(), self._pick(win), self._temp()
        self.summary_page = self._summaries()
        for p in (self.welcome, self.pick, self.temp_page, self.summary_page):
            self.pages.addWidget(p)
        self._go(self.welcome)

    def _go(self, page):
        self.pages.setCurrentWidget(page)
        steps = (self.pick, self.temp_page, self.summary_page)
        self.step.setText(f"Setup: step {steps.index(page) + 1} of 3" if page in steps else "")

    def _welcome(self):
        text = QWidget()
        text.setFixedWidth(520)
        box = QVBoxLayout(text)
        box.setSpacing(16)
        box.addWidget(label("Welcome to Project Index", "pageTitle"))
        box.addWidget(label("Keep every coding project on this computer in one list, so you can find, "
                            "open and run any of them."))
        box.addWidget(label("First, choose the projects you already have. Your files are not moved or "
                            "changed."))
        self.start = button("Get started", lambda: self._go(self.pick))
        self.start.setObjectName("main")
        self.skip = button("Skip for now", self._finish)
        row = QHBoxLayout()
        row.setSpacing(8)
        row.addWidget(self.start)
        row.addWidget(self.skip)
        row.addStretch()
        box.addLayout(row)
        page = QWidget()
        outer = QVBoxLayout(page)
        outer.addWidget(text, 0, Qt.AlignmentFlag.AlignCenter)
        return page

    def _page(self, title, *foot):
        page = QWidget()
        page.body = QVBoxLayout()
        page.body.setContentsMargins(40, 28, 40, 20)
        page.body.setSpacing(14)
        page.body.addWidget(label(title, "pageTitle"))
        bottom = QFrame(objectName="foot")
        row = QHBoxLayout(bottom)
        row.setContentsMargins(16, 12, 16, 12)
        row.setSpacing(8)
        row.addWidget(foot[0])
        row.addStretch()
        for w in foot[1:]:
            row.addWidget(w)
        foot[-1].setObjectName("main")
        box = QVBoxLayout(page)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(0)
        box.addLayout(page.body, 1)
        box.addWidget(bottom)
        return page

    def _pick(self, win):
        self.count = label(name="soft", wrap=False)
        self.next = button("Next", lambda: self._go(self.temp_page))
        page = self._page("Choose your projects", button("Back", lambda: self._go(self.welcome)),
                          self.count, self.next)
        self.picker = Picker(win)
        self.picker.changed.connect(self._show_count)
        page.body.addWidget(label("Check each folder that is a project.", "soft"))
        page.body.addWidget(self.picker, 1)
        self._show_count()
        return page

    def _show_count(self):
        n = len(self.db.projects())
        self.count.setText(f"{n} project{'s' * (n != 1)} selected")

    def _temp(self):
        self.done = button("Next", self._save_temp)
        page = self._page("Choose a temp folder", button("Back", lambda: self._go(self.pick)), self.done)
        self.temp = FolderField(self.db.setting("temp_folder"))
        self.temp.edit.setPlaceholderText("No folder chosen")
        self.temp.edit.returnPressed.connect(self.done.click)
        self.error = label(name="error")
        self.error.hide()
        for w in (label("This is for quick experiments you may not keep. Projects in it are marked Temp, "
                        "and you can convert one to a regular project later."),
                  label("Temp folder (optional)", "heading"), self.temp, self.error,
                  label("You can leave this blank and choose one later in Settings. Temp projects "
                        "cannot be made until then.", "soft")):
            w.setMaximumWidth(620)
            page.body.addWidget(w)
        page.body.addStretch()
        return page

    def _save_temp(self):
        try:
            self.db.set_setting("temp_folder", check_temp_folder(self.temp.path()))
        except ValueError as e:
            self.error.setText(str(e))
            self.error.show()
            return
        self.error.hide()
        if self.wanted or summaries.missing(self.db):
            self.show_progress()
            self._go(self.summary_page)
        else:  # nothing to summarise
            self._finish()

    # ---- summaries -------------------------------------------------------
    def _summaries(self):
        self.end = button("", self._finish)
        page = self._page("Add summaries to your projects",
                          button("Back", lambda: self._go(self.temp_page)), self.end)
        self.agent = Choice(launch.AGENTS, self.db.setting("agent"))
        self.agent.group.buttonToggled.connect(lambda *_: self.show_progress())
        self.open = button("", self._open_agent)
        self.about = label()
        self.progress = label(name="heading")
        self.meter = QProgressBar(textVisible=False)
        self.agent_error = label(name="error")
        self.agent_error.hide()
        row = QHBoxLayout()
        row.addWidget(self.open)
        row.addStretch()
        for w in (label("Summaries say what each project does, so you and AI can find it later. We recommend "
                        "having an AI agent write them. You can change them any time in Advanced info."),
                  label("AI agent", "heading"), self.agent, self.about):
            w.setMaximumWidth(620)
            page.body.addWidget(w)
        page.body.addLayout(row)
        for w in (self.agent_error, self.progress, self.meter):
            w.setMaximumWidth(620)
            page.body.addWidget(w)
        page.body.addStretch()
        self.show_progress()
        return page

    def show_progress(self):
        left = {p["id"] for p in summaries.missing(self.db)}
        waiting, agent = self.wanted & left, self.agent.value()
        n, total = len(left), len(self.wanted)
        self.about.setText(
            f"{agent} opens in a terminal, reads your project files and writes {n} "
            f"summar{'y' if n == 1 else 'ies'}. It uses your own {agent} account. If it asks whether you "
            "trust the folder, choose yes." if left else "Every project has a summary.")
        self.open.setText(f"Open {agent} again" if self.wanted else f"Open {agent}")
        self.open.setVisible(bool(left))
        self.progress.setVisible(bool(self.wanted))
        self.meter.setVisible(bool(self.wanted))
        self.progress.setText(f"{total - len(waiting)} of {total} summaries added" if waiting else
                              "All summaries added. You can close the terminal.")
        self.meter.setRange(0, total or 1)
        self.meter.setValue(total - len(waiting))
        self.end.setText("Finish setup" if self.wanted or not left else "Skip and finish")
        for b, main in ((self.open, not self.wanted), (self.end, bool(self.wanted and not waiting) or not left)):
            b.setObjectName("main" if main else "")
            b.style().unpolish(b)
            b.style().polish(b)

    def _open_agent(self):
        agent, projects = self.agent.value(), summaries.missing(self.db)
        try:
            summaries.start(self.db, agent, projects)
        except OSError as e:
            self.agent_error.setText(str(e))
            self.agent_error.show()
            return
        self.agent_error.hide()
        for key in ("agent", "search_agent"):
            self.db.set_setting(key, agent)
        self.wanted |= {p["id"] for p in projects}
        self.show_progress()

    def _finish(self):
        self.db.set_setting("setup_done", "1")
        self.finished.emit()
