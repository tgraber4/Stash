"""Popups of the Projects app: New project, Settings, Advanced info and Run instructions."""
import os

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QButtonGroup, QDialog, QFileDialog, QHBoxLayout, QLabel, QLineEdit, QPlainTextEdit,
    QRadioButton, QVBoxLayout, QWidget)

from . import convert, launch, runfiles
from .ui import button


def label(text="", name="", wrap=True, select=False):
    w = QLabel(text)
    w.setObjectName(name)
    w.setTextFormat(Qt.TextFormat.PlainText)
    w.setWordWrap(wrap)
    if select:
        w.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
    return w


def check_temp_folder(path) -> str:
    """The temp folder to save. Blank means none. Raises ValueError with a message to show."""
    if path and (not os.path.isabs(path) or not os.path.isdir(path)):
        raise ValueError("The temp folder does not exist. Choose an existing folder.")
    return os.path.normpath(path) if path else ""


class Choice(QWidget):
    """A row of options where one is picked."""

    def __init__(self, options, picked):
        super().__init__()
        self.group = QButtonGroup(self)
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        for text in options:
            b = QRadioButton(text)
            b.setChecked(text == picked)
            self.group.addButton(b)
            row.addWidget(b, 1)

    def value(self):
        return self.group.checkedButton().text()

    def pick(self, text):
        next(b for b in self.group.buttons() if b.text() == text).setChecked(True)


class FolderField(QWidget):
    def __init__(self, path):
        super().__init__()
        self.edit = QLineEdit(path)
        self.edit.setObjectName("code")
        browse = button("Browse", self._browse)
        browse.setAutoDefault(False)
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.addWidget(self.edit, 1)
        row.addWidget(browse)

    def _browse(self):
        path = QFileDialog.getExistingDirectory(self, "Choose a folder", self.path())
        if path:
            self.edit.setText(os.path.normpath(path))

    def path(self):
        return self.edit.text().strip().strip('"')


class FileField(FolderField):
    def _browse(self):
        path, _ = QFileDialog.getOpenFileName(self, "Choose a file", self.path(),
                                              "Text files (*.txt);;All files (*)")
        if path:
            self.edit.setText(os.path.normpath(path))


class Popup(QDialog):
    """A titled popup. Subclasses add fields and define save(), which raises ValueError or OSError
    with a message to show when something needs fixing."""

    def __init__(self, parent, title, done="Save"):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setMinimumWidth(560)
        self.box = QVBoxLayout(self)
        self.box.setContentsMargins(24, 24, 24, 24)
        self.box.setSpacing(6)
        self.box.addWidget(label(title, "popupTitle"))
        self.error = label(name="error")
        self.error.hide()
        self.done_text = done

    def field(self, title, *widgets):
        self.box.addSpacing(12)
        heading = label(title, "heading")
        self.box.addWidget(heading)
        for w in widgets:
            self.box.addWidget(w)
        return heading

    def finish(self):
        """Add the error line and buttons, once all fields are in place."""
        cancel, done = button("Cancel", self.reject), button(self.done_text, self.accept)
        cancel.setAutoDefault(False)
        done.setObjectName("main")
        done.setDefault(True)
        row = QHBoxLayout()
        row.addStretch()
        row.addWidget(cancel)
        row.addWidget(done)
        self.box.addSpacing(8)
        self.box.addWidget(self.error)
        self.box.addSpacing(8)
        self.box.addLayout(row)
        self.done_button = done

    def showEvent(self, event):
        """Qt opens tall popups squashed, so make room for everything that fits on the screen."""
        super().showEvent(event)
        room = self.screen().availableGeometry().height() - 60
        needed = max(self.box.totalHeightForWidth(self.width()), self.box.totalSizeHint().height())
        if self.height() < min(needed, room):
            self.resize(self.width(), min(needed, room))

    def save(self):
        raise NotImplementedError

    def accept(self):
        try:
            self.save()
        except (ValueError, OSError) as e:
            self.error.setText(str(e))
            self.error.show()
            return
        super().accept()


class NewProject(Popup):
    REGULAR, TEMP = "Regular project", "Temp project"

    def __init__(self, parent, db):
        super().__init__(parent, "New project", "Create project")
        self.db, self.created = db, None
        self.kind = Choice([self.REGULAR, self.TEMP], self.REGULAR)
        self.name = QLineEdit()
        self.folder = FolderField(db.setting("new_folder") or os.path.dirname(db.setting("temp_folder")))
        self.target = label(name="path", select=True)
        self.field("Type", self.kind)
        self.field("Name", self.name)
        self.folder_heading = self.field("Location", self.folder)
        self.target_heading = self.field("Will be created at", self.target)
        self.no_temp = label("Temp projects need a temp folder. Choose one in Settings first.", "error")
        self.box.addWidget(self.no_temp)
        self.finish()
        self.kind.group.buttonToggled.connect(lambda *_: self._show_target())
        self.name.textChanged.connect(self._show_target)
        self.folder.edit.textChanged.connect(self._show_target)
        self._show_target()
        self.name.setFocus()

    def _parent_folder(self):
        return self.db.setting("temp_folder") if self.kind.value() == self.TEMP else self.folder.path()

    def _show_target(self):
        regular = self.kind.value() == self.REGULAR
        self.folder.setVisible(regular)
        self.folder_heading.setVisible(regular)
        blocked = not regular and not self.db.setting("temp_folder")
        self.no_temp.setVisible(blocked)
        self.target_heading.setVisible(not blocked)
        self.target.setVisible(not blocked)
        self.done_button.setEnabled(not blocked)
        self.target.setText(os.path.join(self._parent_folder(), self.name.text().strip()))

    def save(self):
        folder = self._parent_folder()
        if not folder and self.kind.value() == self.TEMP:
            raise ValueError(self.no_temp.text())
        self.created = self.db.create_project(folder, self.name.text())
        if self.kind.value() == self.REGULAR:
            self.db.set_setting("new_folder", folder)


class Settings(Popup):
    def __init__(self, parent, db):
        super().__init__(parent, "Settings")
        self.db = db
        self.agent = Choice(launch.AGENTS, db.setting("agent"))
        self.search_agent = Choice(launch.AGENTS, db.setting("search_agent"))
        self.temp = FolderField(db.setting("temp_folder"))
        self.field("Default AI agent for projects", self.agent)
        self.field("Default AI for searching projects", self.search_agent)
        self.field("Temp folder location", self.temp, label(
            "New temp projects are created here. Changing this does not move existing projects.", "soft"))
        self.find = button("Find projects on this computer", lambda: None)
        self.find.setAutoDefault(False)
        self._beside("Existing projects", label("Add several projects at once.", "soft"), self.find)
        self.old_ignore = db.ignore_file()
        self.ignore = FileField(self.old_ignore)
        self.field("Ignore list location", self.ignore, label(
            "Lists what is not copied when a temp project becomes a regular project.", "soft"))
        show = button("Open folder", self._open_index)
        show.setAutoDefault(False)
        self._beside("Data folder", label(str(db.folder), "path", select=True), show)
        self.finish()

    def _beside(self, title, text, action):
        """A field with its button on the right, which keeps this popup short enough for small screens."""
        self.field(title)
        row = QHBoxLayout()
        row.addWidget(text, 1)
        row.addWidget(action)
        self.box.addLayout(row)

    def _open_index(self):
        launch.open_folder(self.db.folder)

    def save(self):
        temp = check_temp_folder(self.temp.path())
        ignore = self.ignore.path()
        if ignore != self.old_ignore:  # a list that went missing must not block other settings
            if not os.path.isabs(ignore) or not os.path.isfile(ignore):
                raise ValueError("The ignore list does not exist. Choose an existing text file.")
            convert.read_rules(ignore)
            default = os.path.normcase(os.path.normpath(ignore)) == os.path.normcase(self.db.default_ignore_file())
            self.db.set_setting("ignore_file", "" if default else os.path.normpath(ignore))
        self.db.set_setting("temp_folder", temp)
        self.db.set_setting("agent", self.agent.value())
        self.db.set_setting("search_agent", self.search_agent.value())


class AdvancedInfo(Popup):
    def __init__(self, parent, db, project):
        super().__init__(parent, "Advanced info")
        self.db, self.project = db, project
        self.name = QLineEdit(project["name"])
        self.tags = QLineEdit(", ".join(
            v if k == "tool" else f"{k}:{v}" for k, v in db.user_tags(project["id"])))
        self.tags.setPlaceholderText("Add your own, separated by commas")
        self.summary, self.notes = QPlainTextEdit(project["summary"]), QPlainTextEdit(project["notes"])
        for w in (self.summary, self.notes):
            w.setTabChangesFocus(True)
            w.setMinimumHeight(110)
        own = {v.lower() for _, v in db.user_tags(project["id"])}
        found = [t for group in project["tags"].values() for t in group if t.lower() not in own]
        self.field("Project name", self.name)
        self.field("Tags", self.tags)
        if found:
            self.box.addWidget(label("Found automatically: " + ", ".join(found), "soft"))
        self.field("Summary", self.summary)
        self.field("Notes", self.notes)
        self.finish()

    def save(self):
        name = self.name.text().strip()
        if not name:
            raise ValueError("Enter a project name.")
        pid, tags = self.project["id"], []
        for part in filter(None, map(str.strip, self.tags.text().split(","))):
            kind, sep, value = part.partition(":")
            known = sep and kind.strip().lower() in ("language", "framework", "tool")
            tags.append((kind.strip().lower(), value) if known else ("tool", part))
        self.db.update_details(pid, name=name, summary=self.summary.toPlainText().strip(),
                               notes=self.notes.toPlainText().strip())
        self.db.set_user_tags(pid, tags)


class RunInstructions(Popup):
    def __init__(self, parent, db, project):
        super().__init__(parent, f"Run instructions: {project['name']}")
        self.db, self.project = db, project
        run = project["run"]
        self.text = QPlainTextEdit(run["text"] if run["text"] is not None else
                                   runfiles.build(project["path"], "rem Add the start command here"))
        self.text.setObjectName("code")
        self.text.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        self.text.setMinimumSize(680, 240)
        self.field("Batch file", self.text)
        if run["path"]:
            self.box.addWidget(label(run["path"], "path", select=True))
        self.finish()

    def save(self):
        if not self.text.toPlainText().strip():
            raise ValueError("The batch file cannot be empty.")
        self.db.save_run(self.project["id"], self.text.toPlainText(), True)
