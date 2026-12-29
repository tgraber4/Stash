import json
import os
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication

from projindex import launch, summaries
from projindex.db import Database
from projindex.dialogs import AdvancedInfo, NewProject, RunInstructions, Settings
from projindex.picker import FindProjects
from projindex.projects import RECENT, ProjectsWindow


@pytest.fixture
def root(tmp_path):
    root = tmp_path / "root"
    for d in ("alpha/src", "beta", "gamma"):
        (root / d).mkdir(parents=True)
    (root / "alpha" / "main.py").write_text("import pygame")
    return root


def opened(window_class, root):
    app = QApplication.instance() or QApplication([])
    w = window_class(root.parent / "t.db")
    w.root_dir, w.app = root, app
    return w


@pytest.fixture
def win(root):
    w = opened(ProjectsWindow, root)
    w.setup.skip.click()
    yield w
    w.close()
    w.db.close()


@pytest.fixture
def fresh(root):
    """A first launch, still in setup."""
    w = opened(ProjectsWindow, root)
    yield w
    w.close()
    w.db.close()


def settle(w):
    w.pools["scan"].waitForDone(10000)
    w.app.processEvents()
    w.refresh()


def child(picker, name):
    return next(i for i in picker._walk() if i.text(0) == name)


def test_first_launch_setup(fresh, root):
    s, p = fresh.setup, fresh.setup.picker
    assert fresh.screens.currentWidget() is s and s.pages.currentWidget() is s.welcome
    s.start.click()
    assert p.left.currentWidget() is not p.tree and p.mark.isHidden()
    p.open_root(str(root))
    assert [i.text(0) for i in p._walk()] == ["alpha", "beta", "gamma"]
    child(p, "alpha").setCheckState(0, Qt.CheckState.Checked)
    child(p, "beta").setCheckState(0, Qt.CheckState.Checked)
    child(p, "beta").setCheckState(0, Qt.CheckState.Unchecked)
    assert s.count.text() == "1 project selected"
    p.tree.setCurrentItem(child(p, "alpha"))
    assert [p.contents.item(i).text() for i in range(p.contents.count())] == ["src\\", "main.py"]
    s.next.click()
    s.temp.edit.setText(str(root / "nope"))
    s.done.click()
    assert not s.error.isHidden() and not fresh.db.setting("setup_done")
    s.temp.edit.setText(str(root / "gamma"))
    s.done.click()
    assert s.pages.currentWidget() is s.summary_page and s.end.text() == "Skip and finish"
    s.end.click()
    assert fresh.screens.currentWidget() is fresh.projects and names(fresh) == ["alpha"]
    assert fresh.db.setting("setup_done") and fresh.db.setting("temp_folder") == str(root / "gamma")
    settle(fresh)
    assert fresh.db.projects()[0]["tags"]["framework"] == ["Pygame"]
    assert fresh.scanning == 0 and fresh.statusBar().currentMessage() == ""


def test_setup_returns_until_finished_and_keeps_choices(root):
    w = opened(ProjectsWindow, root)
    w.setup.picker.open_root(str(root))
    child(w.setup.picker, "alpha").setCheckState(0, Qt.CheckState.Checked)
    w.close()
    w.db.close()
    w = opened(ProjectsWindow, root)
    assert w.screens.currentWidget() is w.setup and w.setup.count.text() == "1 project selected"
    w.setup.picker.open_root(str(root))
    assert child(w.setup.picker, "alpha").checkState(0) == Qt.CheckState.Checked
    w.setup.skip.click()
    w.close()
    w.db.close()
    w = opened(ProjectsWindow, root)
    assert w.setup is None and w.screens.currentWidget() is w.projects
    w.close()
    w.db.close()


def test_find_projects_reviews_and_detects_new(win, root):
    d = FindProjects(win.projects, win)
    p = d.picker
    p.open_root(str(root))
    child(p, "alpha").setCheckState(0, Qt.CheckState.Checked)
    child(p, "alpha").setExpanded(True)
    assert child(p, "src").text(1) == "Part of the project above"
    p.tree.setCurrentItem(child(p, "alpha"))
    assert not p.mark.isEnabled()  # what is inside a project is not reviewed
    p.tree.setCurrentItem(child(p, "beta"))
    p.mark.click()
    assert d.new.isHidden() and child(p, "beta").text(1) == ""
    (root / "delta").mkdir()
    d = FindProjects(win.projects, win)
    assert "1 new folder since" in d.new.text() and not d.new.isHidden()
    d.new_list.itemActivated.emit(d.new_list.item(0))
    assert child(d.picker, "delta").text(1) == "New"
    child(d.picker, "delta").setCheckState(0, Qt.CheckState.Checked)
    assert d.new.isHidden()
    child(d.picker, "alpha").setCheckState(0, Qt.CheckState.Unchecked)
    assert [x["name"] for x in win.db.projects()] == ["delta"]
    settle(win)


def test_find_projects_buttons(win, monkeypatch):
    seen = []
    monkeypatch.setattr(FindProjects, "exec", lambda self: seen.append(self.parent()))
    assert not win.projects.empty.isHidden()
    win.projects.find_projects()
    monkeypatch.setattr(Settings, "exec", lambda self: self.find.click())
    win.projects._settings()
    assert seen[0] is win.projects and isinstance(seen[1], Settings)


def test_changes_from_another_connection_are_noticed(win, root):
    win._version()
    win.check_outside_changes()
    win.refresh_timer.stop()
    other = Database(win.db.path)
    other.set_project(root / "alpha")
    other.close()
    win.check_outside_changes()
    assert win.refresh_timer.isActive()


def test_projects_app_scans_what_was_left_unscanned(win):
    pid = win.db.set_project(win.root_dir / "alpha")
    win.refresh()
    settle(win)
    assert win.db.project(pid)["tags"]["framework"] == ["Pygame"]


def names(win):
    return [win.projects.list.item(i).text() for i in range(win.projects.list.count())]


def test_search_replaces_recent_and_clearing_restores_it(win):
    for i in range(RECENT + 3):
        win.db.set_project(win.root_dir / f"item {i:02}")
    win.db.set_project(win.root_dir / "Weather")
    page = win.projects
    page.refresh()
    recent = names(win)
    assert len(recent) == RECENT and page.list_title.text() == "Recent projects"
    page.search.setText("WEATH")
    assert names(win) == ["Weather"]
    page.search.setText("zzz")
    assert names(win) == [] and not page.none.isHidden() and page.none.text() == "No options found"
    page.search.clear()
    assert names(win) == recent and page.none.isHidden() and not page.list.isHidden()


def test_searching_keeps_shown_project_until_one_is_picked(win):
    a, b = win.db.set_project(win.root_dir / "alpha"), win.db.set_project(win.root_dir / "beta")
    page = win.projects
    page.current = a
    page.refresh()
    page.search.setText("beta")
    assert page.current == a and page.name.text() == "alpha"
    page.list.setCurrentRow(0)
    assert page.current == b and page.name.text() == "beta"


def test_new_temp_and_regular_projects(win):
    root, page = win.root_dir, win.projects
    (root / "tmp").mkdir()
    win.db.set_setting("temp_folder", str(root / "tmp"))
    d = NewProject(page, win.db)
    d.kind.pick(d.TEMP)
    assert d.folder.isHidden()
    d.accept()
    assert d.created is None and "Enter a project name" in d.error.text()
    d.name.setText("idea")
    assert d.target.text() == str(root / "tmp" / "idea")
    d.accept()
    page.show_new(d.created)
    assert (root / "tmp" / "idea").is_dir() and page.name.text() == "idea"
    assert not page.badge.isHidden() and not page.convert.isHidden() and names(win)[0] == "idea"

    d = NewProject(page, win.db)
    d.folder.edit.setText(str(root))
    d.name.setText("alpha")  # already a folder
    d.accept()
    assert d.created is None and "already exists" in d.error.text()
    d.name.setText("real")
    d.accept()
    page.show_new(d.created)
    assert (root / "real").is_dir() and page.badge.isHidden() and page.convert.isHidden()
    assert NewProject(page, win.db).folder.path() == str(root)
    settle(win)


def test_settings_change_temp_folder_and_agents(win):
    win.db.set_setting("temp_folder", str(win.root_dir))
    page = win.projects
    d = Settings(page, win.db)
    d.agent.pick("Codex")
    d.search_agent.pick("Gemini")
    d.temp.edit.setText(str(win.root_dir / "nope"))
    d.accept()
    assert "does not exist" in d.error.text() and win.db.setting("agent") == "Claude"
    d.temp.edit.setText(str(win.root_dir / "beta"))
    d.accept()
    page.refresh()
    assert win.db.setting("temp_folder") == str(win.root_dir / "beta")
    assert page.agent.text() == "Codex" and page.ai_search.text() == "Search with AI (Gemini)"


def test_project_buttons(win, monkeypatch):
    pid = win.db.set_project(win.root_dir / "alpha")
    page, calls = win.projects, []
    page.refresh()
    for name in ("open_vscode", "open_agent", "open_terminal", "open_folder", "run_file"):
        monkeypatch.setattr(launch, name, lambda *a, name=name: calls.append((name, *a)))
    # The buttons look the functions up when built, so build the page again.
    page = type(page)(win)
    for b in page.open_buttons:
        b.click()
    path = win.db.project(pid)["path"]
    assert calls == [("open_vscode", path), ("open_agent", "Claude", path),
                     ("open_terminal", path), ("open_folder", path)]
    assert win.db.project(pid)["last_opened"]
    assert not page.run.isEnabled() and page.view_run.text() == "Add run instructions"
    win.db.suggest_run(pid, "echo 1")
    page.refresh()
    page.run.click()  # runs straight away, without asking
    assert calls[-1] == ("run_file", win.db.project(pid)["run"]["path"])


def test_edit_run_instructions_and_advanced_info(win):
    pid = win.db.set_project(win.root_dir / "alpha")
    d = RunInstructions(win.projects, win.db, win.db.project(pid))
    d.text.setPlainText("echo mine")
    d.accept()
    assert win.db.project(pid)["run"]["text"] == "echo mine\n"
    d = AdvancedInfo(win.projects, win.db, win.db.project(pid))
    d.name.setText("New name")
    d.tags.setText("language:Rust, robots")
    d.summary.setPlainText("S")
    d.notes.setPlainText("N")
    d.accept()
    p = win.db.project(pid)
    assert (p["name"], p["summary"], p["notes"]) == ("New name", "S", "N")
    assert p["tags"]["language"] == ["Rust"] and p["tags"]["tool"] == ["robots"]
    assert AdvancedInfo(win.projects, win.db, p).tags.text() == "language:Rust, robots"


def test_missing_folder_disables_opening(win):
    win.db.set_project(win.root_dir / "gone")
    win.projects.refresh()
    assert not win.projects.locate.isHidden()
    assert not any(b.isEnabled() for b in win.projects.open_buttons)


def test_first_use_without_a_temp_folder(win):
    page = win.projects
    d = NewProject(page, win.db)
    d.name.setText("idea")
    assert d.done_button.isEnabled() and d.no_temp.isHidden()
    d.kind.pick(d.TEMP)
    assert not d.done_button.isEnabled() and not d.no_temp.isHidden() and d.target.isHidden()
    d.accept()  # Enter must not get round the disabled button
    assert d.created is None and "Settings" in d.error.text()
    d.kind.pick(d.REGULAR)
    assert d.done_button.isEnabled() and d.no_temp.isHidden()
    s = Settings(page, win.db)
    s.agent.pick("Codex")
    s.accept()
    assert win.db.setting("agent") == "Codex" and win.db.setting("temp_folder") == ""


def written(w, pid, data):
    """What an agent would leave behind, finished a while ago."""
    path = w.db.folder / summaries.FOLDER / "summaries" / f"{pid}.txt"
    path.write_bytes(data)
    os.utime(path, (time.time() - 60,) * 2)
    return path


def test_setup_has_an_agent_write_summaries(fresh, root, monkeypatch):
    calls, s = [], fresh.setup
    a, b = fresh.db.set_project(root / "alpha"), fresh.db.set_project(root / "beta")
    s.done.click()
    s.agent.pick("Codex")
    monkeypatch.setattr(launch.shutil, "which", lambda name: None)
    s.open.click()
    assert "not found" in s.agent_error.text() and not s.wanted
    monkeypatch.setattr(launch, "open_agent", lambda *args: calls.append(args))
    s.open.click()
    (agent, folder, prompt, args), = calls
    assert agent == "Codex" and folder == fresh.db.folder / "ai summaries" and "workspace-write" in args
    assert "projects.json" in prompt and not set(prompt) & set('"%\n')
    assert {p["id"] for p in json.loads((folder / "projects.json").read_text())} == {a, b}
    assert fresh.db.setting("agent") == fresh.db.setting("search_agent") == "Codex"
    assert s.progress.text() == "0 of 2 summaries added" and s.end.text() == "Finish setup"
    path = written(fresh, a, b"Plays caf\xe9 music.")
    fresh.collect_summaries()
    assert s.progress.text() == "1 of 2 summaries added" and not path.exists()
    assert fresh.db.project(a)["summary"] == "Plays caf\u00e9 music."
    assert fresh.db.search("music")[0]["id"] == a
    written(fresh, b, "Second.".encode("utf-16"))
    fresh.collect_summaries()
    assert s.progress.text().startswith("All summaries added") and s.open.isHidden()
    s.end.click()
    assert fresh.screens.currentWidget() is fresh.projects


def test_collecting_leaves_user_text_and_unfinished_files(win, root):
    pid = win.db.set_project(root / "alpha")
    win.db.update_details(pid, name="alpha", summary="Mine", notes="")
    (win.db.folder / summaries.FOLDER / "summaries").mkdir(parents=True)
    written(win, pid, b"Theirs")
    written(win, 999, b"Unknown project")
    written(win, "notes", b"Not a summary")
    other = win.db.set_project(root / "beta")
    fresh_file = written(win, other, b"Half a sen")
    os.utime(fresh_file)
    assert summaries.collect(win.db) == 0
    assert win.db.project(pid)["summary"] == "Mine" and win.db.project(other)["summary"] == ""
    assert fresh_file.exists()


def test_missing_summary_note(win, root, monkeypatch):
    calls, page = [], win.projects
    monkeypatch.setattr(launch, "open_agent", lambda *args: calls.append(args))
    pid = win.db.set_project(root / "alpha")
    page.refresh()
    assert not page.no_summary.isHidden() and page.add_summary.text() == "Add summary with Claude"
    page.add_summary.click()
    assert f"project-{pid}.json" in calls[0][2] and "Claude is writing" in page.summary_note.text()
    settings = json.loads((calls[0][1] / f"claude-{pid}.json").read_text())["permissions"]
    assert settings["additionalDirectories"] == [str(root / "alpha")] and "Read(**/.env*)" in settings["deny"]
    assert f"--settings claude-{pid}.json" in calls[0][3]
    written(win, pid, b"Moves blocks.")
    win.collect_summaries()
    assert page.no_summary.isHidden() and win.db.project(pid)["summary"] == "Moves blocks."
