import json
import os
import subprocess
import sys

import pytest

from projindex import launch, review, scan
from projindex.db import Database


@pytest.fixture
def db(tmp_path):
    d = Database(tmp_path / "db" / "t.db")
    yield d
    d.close()


def make(root, files):
    for rel, text in files.items():
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")
    return root


def ai(**kw):
    return {"summary": "Collects rainfall readings.", "keywords": ["weather"], "languages": ["Python"],
            "frameworks": [], "tools": [], "entry_points": ["a.py"],
            "run_batch": "python a.py", "run_reason": "README"} | kw


def test_scan_plain_python_and_html_without_git(tmp_path):
    p = make(tmp_path / "p", {
        "main.py": "import flask\nif __name__ == '__main__':\n    pass\n", "web/index.html": "<p>",
        "README.md": "Hello", ".env": "KEY=1", "node_modules/x/a.ts": "x",
        "start.bat": "python main.py", "requirements.txt": "pandas>=2\n# note\n"})
    r = scan.scan(p)
    assert {("language", "Python"), ("language", "HTML"), ("framework", "Flask"),
            ("tool", "pandas")} <= set(r["tags"])
    assert ("language", "TypeScript") not in r["tags"]
    assert r["git"] == {} and r["readme"] == "Hello"
    assert ".env" not in r["clues"]["files"]
    assert r["clues"]["scripts"] == ["start.bat"]
    assert r["clues"]["python_entry_points"][0]["has_main"]


def test_scan_ignores_noise_dates_and_nested_projects(tmp_path):
    p = make(tmp_path / "p", {"a.py": "", "node_modules/new.js": "", "inner/b.js": ""})
    os.utime(p / "a.py", (1000, 1000))
    r = scan.scan(p, exclude=[str(p / "inner")])
    assert r["last_modified"] == 1000
    assert r["tags"] == [("language", "Python")]


@pytest.mark.parametrize("bad", ["{", "[]", '{"scripts": []}', '{"dependencies": 3}'])
def test_scan_survives_bad_manifest(tmp_path, bad):
    scan.scan(make(tmp_path / "p", {"package.json": bad, "pyproject.toml": "x = ["}))


def test_scan_git(tmp_path):
    p = make(tmp_path / "p", {"a.py": ""})
    for args in (["init", "-q", "-b", "main"], ["add", "."],
                 ["-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "first|x"],
                 ["remote", "add", "origin", "https://tok:en@example.com/r.git"]):
        subprocess.run(["git", "-C", str(p), *args], check=True)
    g = scan.scan(p)["git"]
    assert (g["branch"], g["last_message"], g["uncommitted"]) == ("main", "first|x", 0)
    assert g["remote"] == "https://example.com/r.git"


def test_new_folder_detection(tmp_path, db):
    root = tmp_path / "root"
    for d in ("proj/src", "old", "temp/x"):
        (root / d).mkdir(parents=True)
    db.set_project(root / "proj")
    assert db.new_folders(scan.subfolders) == []  # level not reviewed yet
    db.mark_level_reviewed(root, [root / "old", root / "temp"])
    assert db.new_folders(scan.subfolders) == []
    (root / "added").mkdir()
    (root / "temp" / "y").mkdir()  # temp itself was never reviewed inside
    assert db.new_folders(scan.subfolders) == [str(root / "added")]


def test_uncheck_hides_and_recheck_restores(tmp_path, db):
    pid = db.set_project(tmp_path / "p")
    db.update_details(pid, name="p", summary="", notes="keep me")
    db.set_not_project([tmp_path / "p"])
    assert db.projects() == [] and db.search("keep") == []
    assert db.set_project(tmp_path / "p") == pid
    assert db.project(pid)["notes"] == "keep me"


def test_review_never_replaces_accepted_or_edited_run_file(tmp_path, db):
    pid = db.set_project(tmp_path / "p")
    db.save_review(pid, ai())
    run = db.project(pid)["run"]
    assert run["status"] == "review" and "python a.py" in run["text"]
    db.save_review(pid, ai(run_batch="python b.py"))  # still ours, so it is replaced
    run = db.project(pid)["run"]
    assert "python b.py" in run["text"]
    db.save_run(pid, run["text"], True)
    db.update_details(pid, name="p", summary="My words", notes="n")
    db.save_review(pid, ai(summary="Other", entry_points=["a", "b"]))
    p = db.project(pid)
    assert (p["summary"], p["run"]["status"], p["run"]["text"]) == ("My words", "accepted", run["text"])


def test_run_file_changed_outside_app_needs_review_again(tmp_path, db):
    pid = db.set_project(tmp_path / "p")
    db.save_review(pid, ai())
    db.save_run(pid, db.project(pid)["run"]["text"], True)
    path = db.project(pid)["run"]["path"]
    with open(path, "a") as f:
        f.write("echo extra")
    assert db.project(pid)["run"]["status"] == "review"
    db.save_review(pid, ai())
    assert "echo extra" in db.project(pid)["run"]["text"]
    os.remove(path)
    assert db.project(pid)["run"]["status"] == ""


def test_multiple_entry_points_remove_run_file(tmp_path, db):
    pid = db.set_project(tmp_path / "p")
    db.save_review(pid, ai())
    path = db.project(pid)["run"]["path"]
    db.save_review(pid, ai(entry_points=["a.py", "b.py"]))
    run = db.project(pid)["run"]
    assert not os.path.exists(path) and run["text"] is None
    assert run["note"] == "Multiple entry points: a.py, b.py"


def test_same_named_projects_get_separate_run_files(tmp_path, db):
    a, b = db.set_project(tmp_path / "x" / "test"), db.set_project(tmp_path / "y" / "Test")
    db.save_review(a, ai())
    db.save_review(b, ai())
    pa, pb = db.project(a)["run"]["path"], db.project(b)["run"]["path"]
    assert os.path.normcase(pa) != os.path.normcase(pb) and "y" in db.project(b)["run"]["text"]


def test_saving_notes_only_does_not_lock_summary(tmp_path, db):
    pid = db.set_project(tmp_path / "p")
    db.save_review(pid, ai())
    db.update_details(pid, name="p", summary=db.project(pid)["summary"], notes="n")
    db.save_review(pid, ai(summary="Newer"))
    assert db.project(pid)["summary"] == "Newer"


def test_search(tmp_path, db):
    a, b = db.set_project(tmp_path / "a"), db.set_project(tmp_path / "b")
    db.save_review(a, ai())
    db.save_review(b, ai(summary="A chess game", keywords=["board"], languages=["C++"]))
    assert [p["id"] for p in db.search("the project that collected weather data")] == [a]
    assert [p["id"] for p in db.find_by_tags(["c++"])] == [b]
    assert db.search('"') == [] and db.search("c++ OR (") is not None


def test_relocate(tmp_path, db):
    pid, other = db.set_project(tmp_path / "a"), db.set_project(tmp_path / "b")
    with pytest.raises(ValueError):
        db.relocate(pid, tmp_path / "b")
    db.save_review(pid, ai())
    db.save_run(pid, db.project(pid)["run"]["text"], True)
    db.relocate(pid, tmp_path / "c")
    run = db.project(pid)["run"]
    assert run["status"] == "accepted" and f'PROJECT={tmp_path / "c"}"' in run["text"]
    assert db.project(pid)["path"] == str(tmp_path / "c") and other != pid


@pytest.mark.parametrize("folder", ["my proj & (x) 100%", "caf\u00e9"])
def test_run_file_really_runs(tmp_path, db, monkeypatch, folder):
    """Run a real batch file, using /c in a hidden window instead of /k."""
    p = make(tmp_path / folder, {"a b.py": "import sys; open('out.txt','w').write(sys.argv[1])"})
    pid = db.set_project(p)
    db.suggest_run(pid, f'"{sys.executable}" "a b.py" "x & y"')
    real, seen = subprocess.Popen, []
    monkeypatch.setattr(launch.subprocess, "Popen", lambda c, **k: seen.append(
        real(c.replace(" /k ", " /c "), cwd=k["cwd"], creationflags=launch.NO_WINDOW)))
    launch.run_file(db.project(pid)["run"]["path"])
    seen[0].wait(30)
    assert (p / "out.txt").read_text() == "x & y"


def test_review_parse_and_restrictions():
    assert review.parse(json.dumps({"structured_output": ai()}))["keywords"] == ["weather"]
    for bad in ({"is_error": True, "result": "limit"}, {"structured_output": {}}):
        with pytest.raises(RuntimeError):
            review.parse(json.dumps(bad))
    cmd = review.build_command("claude")
    assert "--restricted" in cmd and cmd[cmd.index("--tools") + 1] == "Read,Glob,Grep"


def test_login_files_are_secret():
    assert all(map(scan.is_secret, ["token.json", ".env.local", "client_secret_1.json", "id_rsa"]))
    assert not scan.is_secret("tokenizer.py") and "Read(**/token*.json)" in review.SECRET_RULES


@pytest.mark.parametrize("name", ["", "a/b", "..", "dot.", "CON", "nul.txt", "a:b"])
def test_create_project_rejects_bad_names(tmp_path, db, name):
    with pytest.raises(ValueError):
        db.create_project(str(tmp_path), name)
    assert db.projects() == []


def test_create_project_does_not_revive_a_deleted_one(tmp_path, db):
    pid = db.create_project(str(tmp_path), "x")
    os.rmdir(tmp_path / "x")
    with pytest.raises(ValueError):
        db.create_project(str(tmp_path), "x")
    assert not (tmp_path / "x").exists() and [p["id"] for p in db.projects()] == [pid]


def test_is_temp_only_directly_inside(tmp_path, db):
    db.set_setting("temp_folder", str(tmp_path))
    assert db.is_temp(str(tmp_path / "a").upper()) and not db.is_temp(tmp_path / "a" / "b")
    assert not db.is_temp(tmp_path)


def test_ai_search_starts_agent_with_index_and_prompt(tmp_path, db, monkeypatch):
    """Runs a stand-in agent for real, to check the command line, folder and prompt."""
    bin_dir = make(tmp_path / "my bin", {
        "agent.py": "import sys; open('got.txt','w').write('|'.join(sys.argv[1:]))",
        "gemini.cmd": f'@"{sys.executable}" "%~dp0agent.py" %*'})
    monkeypatch.setattr(launch.shutil, "which", lambda n: str(bin_dir / f"{n}.cmd"))
    db.set_project(tmp_path / "caf\u00e9")
    real, seen = subprocess.Popen, []
    monkeypatch.setattr(launch.subprocess, "Popen", lambda c, **k: seen.append(
        real(c.replace(" /k ", " /c "), cwd=k["cwd"], creationflags=launch.NO_WINDOW)))
    launch.open_ai_search("Gemini", db.projects(), tmp_path / "ai search")
    seen[0].wait(30)
    assert (tmp_path / "ai search" / "got.txt").read_text() == launch.SEARCH_PROMPT
    listing = json.loads((tmp_path / "ai search" / "projects.json").read_text(encoding="utf-8"))
    assert listing[0]["name"] == "caf\u00e9"


def test_user_data_stays_beside_the_database(tmp_path, monkeypatch):
    monkeypatch.delenv("PROJECT_INDEX_DB", raising=False)
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    d = Database()
    home = tmp_path / "ProjectIndex"
    assert d.path == home / "projects.db" and d.run_dir == home / "run files"
    own = home / "temptoregular_ignore.txt"
    assert d.ignore_file() == str(own) and ".venv/" in own.read_text()
    own.write_text("mine/")
    assert d.ignore_file() == str(own) and own.read_text() == "mine/"  # edits are never replaced
    d.close()


def test_no_temp_folder_until_one_is_chosen(tmp_path, db, monkeypatch):
    monkeypatch.chdir(tmp_path)  # a blank path must not mean the current folder
    assert db.setting("temp_folder") == "" and not db.is_temp(tmp_path / "p")


def test_packaged_app_does_not_leak_its_libraries(monkeypatch):
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "_MEIPASS", r"C:\App\_internal", raising=False)
    monkeypatch.setenv("PATH", os.pathsep.join(
        [r"C:\App\_internal", r"C:\App\_internal\PySide6", r"C:\Tools"]))
    monkeypatch.setenv("QT_PLUGIN_PATH", "x")
    monkeypatch.setenv("QML2_IMPORT_PATH", "x")
    monkeypatch.setenv("_PYI_ARCHIVE_FILE", "x")
    launch.clean_environment()
    assert os.environ["PATH"] == r"C:\Tools"
    assert not {"QT_PLUGIN_PATH", "QML2_IMPORT_PATH", "_PYI_ARCHIVE_FILE"} & set(os.environ)
