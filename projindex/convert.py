"""Turns a temp project into a regular one: copy it, check the copy, update the index, then recycle
the original. The original is not touched until the copy is complete and the index points to it."""
import ctypes
import os
import re
import shutil
import stat
import time
import uuid
import winreg
from dataclasses import dataclass, field
from pathlib import Path

from PySide6.QtCore import QFile

from . import runfiles
from .db import is_inside, norm
from .scan import is_link

BIN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Explorer\BitBucket\Volume"
BIN_PATH = 259  # longest file path Windows can move to the Recycle Bin
LISTED = 40  # ignored items named in a message before the rest are only counted


class Cancelled(Exception):
    pass


# ---- ignore list ---------------------------------------------------------
def read_rules(path) -> list:
    """Rules as (pattern, folders only, top level only). Raises ValueError with a message to show."""
    try:
        text = Path(path).read_bytes().decode("utf-8-sig")
    except OSError:
        raise ValueError(f"The ignore list could not be opened: {path}\n"
                         "Restore the file or choose another one in Settings.") from None
    except UnicodeDecodeError:
        raise ValueError(f"The ignore list is not a UTF-8 text file: {path}") from None
    rules = []
    for line in text.splitlines():
        line = line.strip().replace("\\", "/")
        name = line.strip("/")
        if name and not line.startswith("#"):
            # A name containing a slash is a path, which can only start at the top level.
            pattern = re.compile(re.escape(name).replace(r"\*", "[^/]*"), re.I)
            rules.append((pattern, line.endswith("/"), line.startswith("/") or "/" in name))
    return rules


def is_ignored(rel, is_dir, rules) -> bool:
    rel = rel.replace("\\", "/")
    name = rel.rpartition("/")[2]
    return any(folder == is_dir and pattern.fullmatch(rel if top else name)
               for pattern, folder, top in rules)


# ---- preview -------------------------------------------------------------
@dataclass
class Preview:
    files: dict = field(default_factory=dict)    # relative path -> (size, modified time)
    folders: list = field(default_factory=list)  # relative paths, parents first
    ignored: list = field(default_factory=list)  # relative paths; folders end with a backslash
    links: set = field(default_factory=set)      # the ignored items that are links

    def copied_top(self) -> list:
        """Top-level items that will be copied, folders first."""
        return [f + "\\" for f in self.folders if os.sep not in f] + \
            [f for f in self.files if os.sep not in f]

    def ignored_top(self) -> list:
        return [i for i in self.ignored if os.sep not in i.rstrip("\\")]

    def ignored_below(self) -> list:
        return [i for i in self.ignored if os.sep in i.rstrip("\\")]


def long(path) -> str:
    """Form of a path that Windows accepts beyond 260 characters."""
    path = norm(path)
    if path.startswith("\\\\?\\"):
        return path
    return "\\\\?\\UNC\\" + path[2:] if path.startswith("\\\\") else "\\\\?\\" + path


def preview(root, rules) -> Preview:
    """Sort a project's contents into copied and ignored. Unreadable folders raise OSError, because
    skipping them would lose files."""
    found, queue = Preview(), [""]
    while queue:
        parent = queue.pop(0)
        with os.scandir(long(os.path.join(root, parent))) as it:
            entries = sorted(it, key=lambda e: e.name.lower())
        for e in entries:
            rel, link = os.path.join(parent, e.name), is_link(e)
            is_dir = e.is_dir()
            if link or is_ignored(rel, is_dir, rules):
                shown = rel + "\\" if is_dir else rel
                found.ignored.append(shown)
                if link:
                    found.links.add(shown)
            elif is_dir:
                found.folders.append(rel)
                queue.append(rel)
            else:
                info = os.stat(e.path)
                found.files[rel] = (info.st_size, info.st_mtime_ns)
    return found


def destination(db, source, folder) -> str:
    """Full new path for a project moved into folder. Raises ValueError with a message to show."""
    if not folder:
        raise ValueError("Choose a folder.")
    if not os.path.isabs(folder) or not os.path.isdir(folder):
        raise ValueError(f"This folder does not exist: {folder}")
    real, temp, project = map(os.path.realpath, (folder, db.setting("temp_folder"), source))
    if os.path.normcase(real) == os.path.normcase(temp) or is_inside(real, temp):
        raise ValueError("That is in the temp folder. Choose a folder outside it.")
    if os.path.normcase(real) == os.path.normcase(project) or is_inside(real, project):
        raise ValueError("That is inside the project. Choose a folder outside it.")
    new = norm(os.path.join(folder, os.path.basename(norm(source))))
    if os.path.lexists(new):
        raise ValueError(f"A file or folder already exists at {new}")
    if db.has_records_at(new):
        raise ValueError("The index already has a project at that location. Choose another folder.")
    return new


# ---- conversion ----------------------------------------------------------
def retry(action, tries=5):
    """Antivirus and indexing can hold a new or finished folder for a moment."""
    for left in reversed(range(tries)):
        try:
            return action()
        except PermissionError:
            if not left:
                raise
            time.sleep(0.3)


def remove_copy(path):
    """Delete a copy made here. Git marks its files read-only, which blocks deleting them."""
    def writable(func, name, _):
        os.chmod(name, stat.S_IWRITE)
        func(name)
    if os.path.lexists(long(path)):
        retry(lambda: shutil.rmtree(long(path), onexc=writable))


def copy_checked(source, target, rules, plan, progress, cancelled):
    """Copy the planned files to target, then check them and that the source has not changed."""
    os.mkdir(long(target))
    for rel in plan.folders:
        os.mkdir(long(os.path.join(target, rel)))
    for n, rel in enumerate(plan.files):
        if cancelled():
            raise Cancelled
        progress(n, rel)
        shutil.copy2(long(os.path.join(source, rel)), long(os.path.join(target, rel)))
    progress(len(plan.files), "")
    for rel, (size, _) in plan.files.items():
        copy = long(os.path.join(target, rel))
        if not os.path.isfile(copy) or os.path.getsize(copy) != size:
            raise OSError(f"This file did not copy correctly: {rel}")
    now = preview(source, rules)
    if now.files != plan.files or now.folders != plan.folders:
        raise OSError("The project changed while it was being copied. Close anything using it, "
                      "check the lists again, then press Next.")
    if cancelled():
        raise Cancelled


def convert(db, pid, new, rules, plan, progress=lambda n, name: None, cancelled=lambda: False,
            committing=lambda: None) -> str:
    """Move a project to `new`. Returns a warning about run instructions, or ''.

    Any exception means the copy was removed and the original and index are unchanged.
    """
    source = db.project(pid)["path"]
    partial = f"{new}.converting-{uuid.uuid4().hex[:8]}"
    made = partial
    try:
        copy_checked(source, partial, rules, plan, progress, cancelled)
        committing()
        retry(lambda: os.rename(long(partial), long(new)))
        made = new
        db.move_project(pid, new)
    except BaseException as error:
        try:
            remove_copy(made)
        except OSError:
            raise OSError(f"{error}\nThe original is unchanged, but an incomplete copy could not be "
                          f"removed: {made}") from error
        raise
    try:
        db.repoint_runs(new)
    except OSError as e:
        return f"The run instructions could not be updated: {e}"
    return ""


# ---- Recycle Bin ---------------------------------------------------------
def bin_limit(path):
    """Largest size in bytes the Recycle Bin takes from this drive. 0 if it is off, None if unknown."""
    kernel, mount, volume = ctypes.windll.kernel32, *(ctypes.create_unicode_buffer(1024) for _ in "12")
    if not kernel.GetVolumePathNameW(str(path), mount, 1024) or \
            not kernel.GetVolumeNameForVolumeMountPointW(mount, volume, 1024):
        return None
    guid = re.search(r"\{.*\}", volume.value)
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, f"{BIN_KEY}\\{guid.group()}") as key:
            if winreg.QueryValueEx(key, "NukeOnDelete")[0]:
                return 0
            return winreg.QueryValueEx(key, "MaxCapacity")[0] * 1024 * 1024
    except (OSError, AttributeError):
        return None


def measure(path) -> tuple:
    """A folder's size in bytes and the length of its longest file path."""
    total, longest, queue = 0, 0, [long(path)]
    extra = len(long(path)) - len(norm(path))
    while queue:
        with os.scandir(queue.pop()) as it:
            for e in it:
                if is_link(e):
                    continue
                if e.is_dir():
                    queue.append(e.path)
                else:
                    total += e.stat().st_size
                    longest = max(longest, len(e.path) - extra)
    return total, longest


def recycle(path) -> str:
    """Move a folder to the Recycle Bin. Returns why it was left in place, or '' when it is gone.

    Windows permanently deletes what the bin cannot hold, so that is checked first.
    """
    if not os.path.lexists(path):
        return ""
    try:
        limit = bin_limit(path)
        if limit is None:
            return "Windows did not confirm that this drive has a Recycle Bin."
        if limit == 0:
            return "The Recycle Bin is turned off for this drive."
        size, longest = measure(path)
        if size >= limit:
            return "It is too large for the Recycle Bin."
        if longest > BIN_PATH:
            return (f"It contains file paths longer than {BIN_PATH} characters, which Windows cannot "
                    "move to the Recycle Bin.")
    except OSError as e:
        return f"It could not be checked: {e}"
    for _ in range(3):  # Windows moves the whole folder or none of it
        QFile.moveToTrash(str(path))
        if not os.path.lexists(path):
            return ""
        time.sleep(0.3)
    return "It may be open in an editor, terminal or other program."


# ---- messages ------------------------------------------------------------
NOTE = ("Check both lists before continuing. The ignore list may not cover everything in your project. "
        "After the copy is checked, the original folder, including ignored items, goes to the Recycle "
        "Bin. Close any editor, terminal or program using this project first.")
MOVED = "Your project was moved. Finish setting it up before you use it."
RUN_UPDATED = "the project folder was updated for you. Check any other paths, then test Run."
RUN_NOT_UPDATED = "the project folder in them was not updated. Change it yourself, then test Run."
STEPS = [
    ("Environment and packages", "recreate .venv and reinstall packages such as node_modules."),
    ("Absolute paths", "update any that use the old location in code, configs, .env, scripts and "
                       "notebooks."),
    ("Relative paths outside the project", "paths such as ..\\other-folder now point somewhere else."),
    ("Run instructions", RUN_UPDATED),
    ("Things outside the project that point to it", "shortcuts, scheduled tasks, startup items, PATH "
     "entries, MCP servers, Docker mounts, and other projects that use this one."),
    ("Editor and AI tools", "reopen the folder in VS Code and reselect the Python interpreter. Past AI "
                            "chats and saved memory may stay linked to the old path."),
    ("Git", "linked worktrees may need git worktree repair."),
]
RECOMMEND = "We recommend having AI check for these. Copy the message below into your AI agent."
AI_MESSAGE = r"""This project was moved. Check what the move broke and help me set it up.

Old location: {old}
New location: {new}
Not copied: {ignored}

Do not rely on the old folder. It was removed or is about to be.

First, inspect without changing anything:
1. Search for the old location, including forward-slash, escaped (\\) and
   file:/// versions. Include configs, scripts, notebooks and hidden files.
2. Find other absolute paths, and relative paths that leave the project folder.
3. Work out what setup is needed: environment, packages, builds, .env values.
4. Check for needed files that are missing, including ones that were not copied.
5. Check Git, editor, Docker and MCP settings for location problems.
6. List things outside this folder I should check, such as shortcuts,
   scheduled tasks and other projects that use this one.

Do not show passwords or keys. Tell me what you found, with files and lines,
and the fixes you suggest. Wait for my approval before changing or installing
anything. Afterwards, run the project or its tests to confirm it works."""


def ignored_text(plan) -> str:
    items = plan.ignored_top() + plan.ignored_below()
    more = f", and {len(items) - LISTED} more" if len(items) > LISTED else ""
    return ", ".join(items[:LISTED]) + more if items else "nothing, everything was copied"


def steps(run_text, new) -> list:
    """The setup steps, matched to what happened to the project's run instructions."""
    if run_text is None:
        return [s for s in STEPS if s[0] != "Run instructions"]
    updated = runfiles.project_line(new) in run_text
    return [(lead, RUN_NOT_UPDATED if text is RUN_UPDATED and not updated else text)
            for lead, text in STEPS]


def ai_message(old, new, plan) -> str:
    return AI_MESSAGE.format(old=old, new=new, ignored=ignored_text(plan))
