import os
import subprocess
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QApplication

from projindex import convert, launch
from projindex.convert_dialog import ConvertProject
from projindex.db import IGNORE_FILE, Database
from projindex.dialogs import Settings
from projindex.file_tree import COPIED, IGNORED, KIND, PARENT, FileTree, copied_tree, ignored_tree
from projindex.projects import ProjectsWindow


@pytest.fixture(autouse=True)
def bin_(tmp_path, monkeypatch):
    """Stands in for the Recycle Bin, so tests never put anything in the real one."""
    folder = tmp_path / "bin"
    folder.mkdir()

    class FakeFile:
        @staticmethod
        def moveToTrash(path):
            try:
                os.rename(path, folder / os.path.basename(path))
                return True
            except OSError:
                return False
    monkeypatch.setattr(convert, "QFile", FakeFile)
    monkeypatch.setattr(convert, "bin_limit", lambda path: 10**9)
    return folder


@pytest.fixture
def temp(tmp_path):
    files = {"main.py": "print(1)", ".env": "KEY=1", "src/util.py": "x", "build/keep.txt": "k",
             ".git/HEAD": "ref", ".venv/pyvenv.cfg": "v", "node_modules/a/index.js": "j",
             "src/__pycache__/util.pyc": "c", "web/node_modules/b.js": "b"}
    for rel, text in files.items():
        p = tmp_path / "Temp" / "idea" / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)
    (tmp_path / "Temp" / "idea" / "empty").mkdir()
    (tmp_path / "Real").mkdir()
    return tmp_path / "Temp"


@pytest.fixture
def db(tmp_path, temp):
    d = Database(tmp_path / "db" / "t.db")
    d.set_setting("temp_folder", str(temp))
    yield d
    d.close()


def rules(tmp_path, text):
    f = tmp_path / "rules.txt"
    f.write_text(text)
    return convert.read_rules(f)


def tree(root):
    return sorted(os.path.relpath(os.path.join(d, n), root).replace("\\", "/")
                  for d, folders, files in os.walk(root) for n in folders + files)


def run(db, pid, new, **kw):
    default = convert.read_rules(IGNORE_FILE)
    return convert.convert(db, pid, str(new), default,
                           convert.preview(db.project(pid)["path"], default), **kw)


# ---- ignore list ---------------------------------------------------------
def test_rules(tmp_path):
    r = rules(tmp_path, "# note\n\n# off/\nDeps/\n*.pyc\n/top.txt\ndocs/out/\nplain\n/\n")
    yes = [("deps", True), ("a\\deps", True), ("a\\x.PYC", False), ("top.txt", False),
           ("docs\\out", True), ("a\\plain", False)]
    no = [("deps", False), ("off", True), ("a\\top.txt", False), ("a\\docs\\out", True),
          ("plain", True), ("x.pyc", True), ("mydeps", True), ("deps2", True)]
    assert all(convert.is_ignored(*i, r) for i in yes)
    assert not any(convert.is_ignored(*i, r) for i in no)


def test_default_list(tmp_path):
    r = convert.read_rules(IGNORE_FILE)
    for name in (".venv", "venv", "__pycache__", "node_modules", ".pytest_cache", ".next"):
        assert convert.is_ignored(name, True, r)
    for name in ("env", "build", "dist", "out", "target", "bin", "obj", ".git", ".vscode", ".claude"):
        assert not convert.is_ignored(name, True, r)
    assert not convert.is_ignored(".env", False, r)


def test_unusable_lists_stop_instead_of_ignoring_nothing(tmp_path):
    with pytest.raises(ValueError, match="could not be opened"):
        convert.read_rules(tmp_path / "gone.txt")
    (tmp_path / "u16.txt").write_text(".venv/", encoding="utf-16")
    with pytest.raises(ValueError, match="UTF-8"):
        convert.read_rules(tmp_path / "u16.txt")


def test_preview_lists_and_links(tmp_path, temp):
    (tmp_path / "outside").mkdir()
    (tmp_path / "outside" / "big.txt").write_text("x")
    subprocess.run(["cmd", "/c", "mklink", "/J", str(temp / "idea" / "link"), str(tmp_path / "outside")],
                   check=True, capture_output=True)
    p = convert.preview(temp / "idea", convert.read_rules(IGNORE_FILE))
    assert set(p.copied_top()) == {".git\\", "build\\", "empty\\", "src\\", "web\\", ".env", "main.py"}
    assert set(p.ignored_top()) == {".venv\\", "node_modules\\", "link\\"} and p.links == {"link\\"}
    assert set(p.ignored_below()) == {"src\\__pycache__\\", "web\\node_modules\\"}


# ---- destination ---------------------------------------------------------
def test_destination_checks(tmp_path, temp, db):
    source, real = str(temp / "idea"), tmp_path / "Real"
    assert convert.destination(db, source, str(real)) == str(real / "idea")
    for folder, why in (("", "Choose a folder"), ("Real", "does not exist"),
                        (str(tmp_path / "no"), "does not exist"), (str(temp).upper(), "temp folder"),
                        (str(temp / "idea" / "src"), "temp folder")):
        with pytest.raises(ValueError, match=why):
            convert.destination(db, source, folder)
    db.set_setting("temp_folder", str(tmp_path / "Elsewhere"))
    with pytest.raises(ValueError, match="inside the project"):
        convert.destination(db, source, str(temp / "idea" / "src"))
    db.set_project(real / "idea")  # recorded, though its folder was deleted
    with pytest.raises(ValueError, match="index already has"):
        convert.destination(db, source, str(real))
    (real / "idea").mkdir()
    with pytest.raises(ValueError, match="already exists"):
        convert.destination(db, source, str(real))


# ---- conversion ----------------------------------------------------------
def test_convert_keeps_details_and_moves_nested_projects(tmp_path, temp, db, bin_):
    old, new = temp / "idea", tmp_path / "Real" / "idea"
    os.chmod(old / ".git" / "HEAD", 0o444)
    pid, inner = db.set_project(old), db.set_project(old / "src")
    other = db.set_project(temp / "idea2")  # similar name, must not move
    db.mark_level_reviewed(old, [str(old / "web")])
    db.update_details(pid, name="My idea", summary="S", notes="N")
    db.set_user_tags(pid, [("tool", "robots")])
    db.suggest_run(pid, "python main.py")
    db.save_run(pid, db.project(pid)["run"]["text"], True)
    db.suggest_run(inner, "python util.py")
    assert run(db, pid, new) == ""
    assert tree(new) == sorted([".env", ".git", ".git/HEAD", "build", "build/keep.txt", "empty", "main.py",
                                "src", "src/util.py", "web"])
    assert (new / "main.py").stat().st_mtime == (old / "main.py").stat().st_mtime
    p = db.project(pid)
    assert (p["path"], p["name"], p["summary"], p["notes"]) == (str(new), "My idea", "S", "N")
    assert p["tags"]["tool"] == ["robots"] and p["run"]["status"] == "accepted"
    assert f'set "PROJECT={new}"' in p["run"]["text"] and not db.is_temp(p["path"])
    q = db.project(inner)
    assert q["path"] == str(new / "src") and f'set "PROJECT={new / "src"}"' in q["run"]["text"]
    assert db.project(other)["path"] == str(temp / "idea2")
    assert db.reviewed_levels() == [str(new)]
    assert db.statuses()[os.path.normcase(new / "web")] == "not_project"
    assert not any(k.startswith(os.path.normcase(old) + os.sep) for k in db.statuses())
    assert old.is_dir()  # recycling is a separate, later step
    assert convert.recycle(str(old)) == "" and not old.exists() and (bin_ / "idea" / ".venv").is_dir()


def unchanged(db, pid, temp, tmp_path, before):
    return (tree(temp / "idea") == before and os.listdir(tmp_path / "Real") == []
            and db.project(pid)["path"] == str(temp / "idea"))


def test_cancel_and_failures_leave_everything_alone(tmp_path, temp, db, monkeypatch):
    pid, new, before = db.set_project(temp / "idea"), tmp_path / "Real" / "idea", tree(temp / "idea")
    os.chmod(temp / "idea" / ".git" / "HEAD", 0o444)  # copied read-only, so cleanup must cope
    seen = []
    with pytest.raises(convert.Cancelled):
        run(db, pid, new, progress=lambda n, f: seen.append(n), cancelled=lambda: len(seen) > 2)
    assert len(seen) == 3 and unchanged(db, pid, temp, tmp_path, before)

    copy = convert.shutil.copy2

    def short(a, b):
        copy(a, b)
        if a.endswith("util.py"):
            open(b, "w").close()

    def full(a, b):
        raise OSError("disk full")
    for bad, why in ((short, "did not copy correctly"), (full, "disk full")):
        monkeypatch.setattr(convert.shutil, "copy2", bad)
        with pytest.raises(OSError, match=why):
            run(db, pid, new)
        assert unchanged(db, pid, temp, tmp_path, before)
    monkeypatch.setattr(convert.shutil, "copy2", copy)

    def broken(*a):
        raise ValueError("index problem")
    monkeypatch.setattr(db, "move_project", broken)
    with pytest.raises(ValueError, match="index problem"):
        run(db, pid, new)
    assert unchanged(db, pid, temp, tmp_path, before)


def test_source_changed_while_copying(tmp_path, temp, db):
    pid, new = db.set_project(temp / "idea"), tmp_path / "Real" / "idea"
    with pytest.raises(OSError, match="changed while"):
        run(db, pid, new, progress=lambda n, f: (temp / "idea" / "late.txt").write_text("x"))
    assert os.listdir(tmp_path / "Real") == [] and (temp / "idea" / "late.txt").exists()


def test_long_paths(tmp_path, temp, db):
    deep = convert.long(temp / "idea" / ("d" * 120) / ("e" * 120))
    os.makedirs(deep)
    with open(deep + "\\f.txt", "w") as f:
        f.write("x")
    pid, new = db.set_project(temp / "idea"), tmp_path / "Real" / "idea"
    run(db, pid, new)
    assert os.path.isfile(convert.long(new / ("d" * 120) / ("e" * 120) / "f.txt"))


# ---- Recycle Bin ---------------------------------------------------------
def test_never_recycles_what_windows_would_delete_for_good(temp, monkeypatch):
    for limit, why in ((None, "did not confirm"), (0, "turned off"), (10, "too large")):
        monkeypatch.setattr(convert, "bin_limit", lambda path, limit=limit: limit)
        assert why in convert.recycle(str(temp / "idea")) and (temp / "idea").is_dir()


def test_long_file_paths_are_named_as_the_reason(temp):
    folder = temp / "idea" / ("d" * 60)
    os.makedirs(convert.long(folder))
    room = convert.BIN_PATH - len(str(folder)) - 1
    open(convert.long(folder / ("f" * room)), "w").close()
    assert convert.measure(temp / "idea")[1] == convert.BIN_PATH
    open(convert.long(folder / ("g" * (room + 1))), "w").close()
    why = convert.recycle(str(temp / "idea"))
    assert "longer than 259 characters" in why and "open in" not in why and (temp / "idea").is_dir()
    os.remove(convert.long(folder / ("g" * (room + 1))))
    assert convert.recycle(str(temp / "idea")) == ""


def test_locked_original_stays(temp):
    before = tree(temp / "idea")
    with open(temp / "idea" / "main.py"):
        assert "may be open" in convert.recycle(str(temp / "idea"))
        assert tree(temp / "idea") == before
    assert convert.recycle(str(temp / "idea")) == ""


# ---- popup ---------------------------------------------------------------
@pytest.fixture
def win(tmp_path, temp):
    app = QApplication.instance() or QApplication([])
    w = ProjectsWindow(tmp_path / "db" / "t.db")
    w.app = app
    w.db.set_setting("temp_folder", str(temp))
    w.pid = w.db.set_project(temp / "idea")
    w.projects.refresh()
    yield w
    w.close()
    w.db.close()


def popup(win):
    return ConvertProject(win.projects, win.db, win.db.project(win.pid))


def rows(item):
    """An item's children as {text: item}. Pass a tree for its top level."""
    item = item.invisibleRootItem() if isinstance(item, FileTree) else item
    return {item.child(i).text(0): item.child(i) for i in range(item.childCount())}


def wait(win, d):
    end = time.time() + 15
    while d.work and time.time() < end:
        win.app.processEvents()
        time.sleep(0.01)
    assert d.work is None


def test_popup_whole_flow(win, tmp_path, temp, monkeypatch):
    assert win.projects.convert_button.isEnabled() and not win.projects.convert.isHidden()
    win.db.suggest_run(win.pid, "python main.py")
    d = popup(win)
    assert d.folder.path() == "" and not d.to_review.isEnabled()  # nothing is picked for the user
    d.folder.edit.setText(str(temp))
    d.to_review.click()
    assert d.pages.currentWidget() is d.destination and "temp folder" in d.destination.error.text()
    d.folder.edit.setText(str(tmp_path / "Real"))
    assert d.target.text() == str(tmp_path / "Real" / "idea")
    d.to_review.click()
    assert d.pages.currentWidget() is d.review
    assert list(rows(d.ignored)) == [".venv", "node_modules", "src", "web"]
    assert list(rows(d.copied)) == [".git", "build", "empty", "src", "web", ".env", "main.py"]
    assert d.ignored_title.text() == "Will be ignored (4)" and os.listdir(tmp_path / "Real") == []
    d.start.click()
    wait(win, d)
    assert d.moved and d.pages.currentWidget() is d.finish and d.again.isHidden()
    assert not (temp / "idea").exists() and (tmp_path / "Real" / "idea" / "main.py").exists()
    text = d.details.text()
    assert "updated for you" in text and ".venv\\" in text and "git worktree repair" in text
    d.copy.click()
    message = QGuiApplication.clipboard().text()
    for part in (f"Old location: {temp / 'idea'}\n", f"New location: {tmp_path / 'Real' / 'idea'}\n",
                 "web\\node_modules\\", r"escaped (\\)", "Wait for my approval"):
        assert part in message
    calls = []
    monkeypatch.setattr(launch, "open_agent", lambda *a: calls.append(a))
    d.open_agent.click()
    assert calls == [("Claude", str(tmp_path / "Real" / "idea"))]
    win.projects.refresh()
    assert win.projects.badge.isHidden() and win.projects.convert.isHidden()


def test_popup_refresh_uses_edited_and_missing_list(win, tmp_path):
    own = tmp_path / "own.txt"
    own.write_text("build/\n")
    win.db.set_setting("ignore_file", str(own))
    d = popup(win)
    d.folder.edit.setText(str(tmp_path / "Real"))
    d.to_review.click()
    assert list(rows(d.ignored)) == ["build"]
    own.write_text("build/\nsrc/\n")
    d._refresh()
    assert list(rows(d.ignored)) == ["build", "src"]
    own.unlink()
    d._refresh()
    assert not rows(d.ignored) and not rows(d.copied)
    assert not d.start.isEnabled() and "could not be opened" in d.review.error.text()


def test_trees_show_only_their_own_items(win, tmp_path):
    d = popup(win)
    d.folder.edit.setText(str(tmp_path / "Real"))
    d.to_review.click()
    red, src = d.ignored.colors["ignored"], rows(d.copied)["src"]
    assert src.childCount() == 0  # not listed until it is opened
    d.copied.itemClicked.emit(src, 0)
    assert list(rows(src)) == ["util.py"]  # without the ignored __pycache__
    top = rows(d.ignored)
    assert top["src"].isExpanded() and list(rows(top["src"])) == ["__pycache__"]
    for item in (top[".venv"], rows(top["src"])["__pycache__"]):
        assert item.data(0, KIND) == IGNORED and item.foreground(0).color().name() == red
        d.ignored.itemClicked.emit(item, 0)
        assert item.childCount() == 0  # ignored folders do not open
    assert top["src"].data(0, KIND) == PARENT and top["src"].foreground(0).color().name() != red


def test_large_folders_are_listed_in_steps(win):
    plan = convert.Preview(files={f"big\\f{n:03}": (0, 0) for n in range(230)}, folders=["big"],
                           ignored=[f"d{n:03}\\x.pyc" for n in range(120)] + ["link\\"], links={"link\\"})
    tree = FileTree("", win.projects.rows.colors)
    tree.show_tree(copied_tree(plan))
    big = rows(tree)["big"]
    tree.itemClicked.emit(big, 0)
    seen = []
    while (last := big.child(big.childCount() - 1)).data(0, KIND) != COPIED:
        seen.append((big.childCount() - 1, last.text(0)))
        tree.itemClicked.emit(last, 0)
    assert seen == [(100, "Show 50 more (130 not shown)"), (150, "Show 50 more (80 not shown)"),
                    (200, "Show 30 more (30 not shown)")]
    assert list(rows(big)) == [f"f{n:03}" for n in range(230)]
    tree.show_tree(ignored_tree(plan), plan.links)  # the top level is limited too
    assert len(rows(tree)) == 101
    tree.itemClicked.emit(rows(tree)["Show 21 more (21 not shown)"], 0)
    assert len(rows(tree)) == 121 and "link (link, not followed)" in rows(tree)
    assert rows(tree)["d119"].isExpanded() and list(rows(rows(tree)["d119"])) == ["x.pyc"]


def test_popup_cancel_during_copy(win, tmp_path, temp, monkeypatch):
    copy = convert.shutil.copy2
    monkeypatch.setattr(convert.shutil, "copy2", lambda a, b: (time.sleep(0.1), copy(a, b)))
    d = popup(win)
    d.folder.edit.setText(str(tmp_path / "Real"))
    d.to_review.click()
    d.start.click()
    d.show()
    d.close()  # the window's close button must stop the copy before the popup goes
    assert d.work and not d.cancelled
    wait(win, d)
    assert d.cancelled and not d.moved and os.listdir(tmp_path / "Real") == []
    assert (temp / "idea" / "main.py").exists()


def test_popup_locked_original_can_be_tried_again(win, tmp_path, temp):
    d = popup(win)
    d.folder.edit.setText(str(tmp_path / "Real"))
    d.to_review.click()
    with open(temp / "idea" / ".venv" / "pyvenv.cfg"):  # in use, but not needed for the copy
        d.start.click()
        wait(win, d)
        assert d.moved and not d.again.isHidden() and str(temp / "idea") in d.left.text()
    d.again.click()
    assert d.again.isHidden() and d.left.isHidden() and not (temp / "idea").exists()


def test_popup_failure_returns_to_review(win, tmp_path, monkeypatch):
    def full(a, b):
        raise OSError("disk full")
    monkeypatch.setattr(convert.shutil, "copy2", full)
    d = popup(win)
    d.folder.edit.setText(str(tmp_path / "Real"))
    d.to_review.click()
    d.start.click()
    wait(win, d)
    assert d.pages.currentWidget() is d.review and "disk full" in d.review.error.text()
    assert not d.moved and d.start.isEnabled()


def test_run_step_matches_what_happened():
    lead = "Run instructions"
    new = r"C:\Real\idea"
    assert lead not in dict(convert.steps(None, new))
    assert "was not updated" in dict(convert.steps("echo hi\n", new))[lead]
    assert "updated for you" in dict(convert.steps(f'set "PROJECT={new}"\n', new))[lead]


def test_setting_for_list_location(win, tmp_path):
    d = Settings(win.projects, win.db)
    assert d.ignore.path() == win.db.default_ignore_file()
    d.ignore.edit.setText(str(tmp_path / "gone.txt"))
    d.accept()
    assert "does not exist" in d.error.text() and win.db.setting("ignore_file") == ""
    (tmp_path / "own.txt").write_text("a/\n")
    d.ignore.edit.setText(str(tmp_path / "own.txt"))
    d.accept()
    assert win.db.setting("ignore_file") == str(tmp_path / "own.txt")
    d = Settings(win.projects, win.db)
    d.ignore.edit.setText(win.db.default_ignore_file())
    d.accept()
    assert win.db.setting("ignore_file") == ""  # so it still works if this app moves
