"""SQLite storage. The UI, reviewer and MCP server all go through this module."""
import json
import os
import re
import shutil
import sqlite3
import time
from pathlib import Path

from . import runfiles

SCHEMA = """
CREATE TABLE IF NOT EXISTS folders (
    path TEXT PRIMARY KEY COLLATE NOCASE,
    status TEXT NOT NULL CHECK (status IN ('project', 'not_project'))
);
-- Folders whose direct children were all reviewed; unknown children there are "new".
CREATE TABLE IF NOT EXISTS reviewed_levels (
    path TEXT PRIMARY KEY COLLATE NOCASE
);
CREATE TABLE IF NOT EXISTS projects (
    id INTEGER PRIMARY KEY,
    path TEXT NOT NULL UNIQUE COLLATE NOCASE,
    name TEXT NOT NULL,
    active INTEGER NOT NULL DEFAULT 1,
    summary TEXT NOT NULL DEFAULT '',
    summary_edited INTEGER NOT NULL DEFAULT 0,
    keywords TEXT NOT NULL DEFAULT '',
    notes TEXT NOT NULL DEFAULT '',
    readme TEXT NOT NULL DEFAULT '',
    clues TEXT NOT NULL DEFAULT '{}',
    git TEXT NOT NULL DEFAULT '{}',
    last_modified REAL,
    last_opened REAL,
    scanned_at REAL,
    reviewed_at REAL,
    run_file TEXT NOT NULL DEFAULT '',      -- batch file name inside the "run files" folder
    run_status TEXT NOT NULL DEFAULT '',    -- '' (none), 'review' or 'accepted'
    run_source TEXT NOT NULL DEFAULT '',    -- 'ai' or 'user'
    run_hash TEXT NOT NULL DEFAULT '',      -- content last saved here; other edits need review
    run_note TEXT NOT NULL DEFAULT ''       -- why this command, or why there is none
);
CREATE TABLE IF NOT EXISTS tags (
    project_id INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    kind TEXT NOT NULL CHECK (kind IN ('language', 'framework', 'tool')),
    value TEXT NOT NULL COLLATE NOCASE,
    source TEXT NOT NULL CHECK (source IN ('scan', 'ai', 'user')),
    PRIMARY KEY (project_id, kind, value, source)
);
CREATE TABLE IF NOT EXISTS settings (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
CREATE VIRTUAL TABLE IF NOT EXISTS projects_fts USING fts5(
    name, summary, keywords, notes, readme, tags, tokenize = 'porter unicode61'
);
"""

RUN_COLUMNS = ("run_file", "run_status", "run_source", "run_hash", "run_note")

DEFAULTS = {
    "agent": "Claude",
    "search_agent": "Claude",
    "temp_folder": "",  # blank until one is chosen in Settings
    "new_folder": "",  # where the last regular project was created
    "setup_done": "",  # set once first-time setup is finished or skipped
    "ignore_file": "",  # blank uses temptoregular_ignore.txt in the data folder
}
IGNORE_FILE = Path(__file__).with_name("temptoregular_ignore.txt")  # the starting list
RESERVED = re.compile(r"(con|prn|aux|nul|com\d|lpt\d)(\..*)?", re.I)

STOPWORDS = set(
    "a an and app are code do does for from has have i in is it made me my of on or program "
    "project projects script that the thing this to uses using was what which with".split()
)


def default_path() -> Path:
    override = os.environ.get("PROJECT_INDEX_DB")
    if override:
        return Path(override)
    base = os.environ.get("LOCALAPPDATA") or str(Path.home())
    return Path(base) / "ProjectIndex" / "projects.db"


def norm(path) -> str:
    return os.path.normpath(os.path.abspath(str(path)))


def drop_old_commands(db):
    """Remove the table that batch files replaced, once it has been emptied."""
    old = db.con.execute("SELECT 1 FROM sqlite_master WHERE name = 'run_commands'").fetchone()
    if old and not db.con.execute("SELECT 1 FROM run_commands").fetchone():
        db.con.execute("DROP TABLE run_commands")


def is_inside(path: str, parent: str) -> bool:
    """True if path is strictly below parent."""
    p, q = os.path.normcase(norm(path)), os.path.normcase(norm(parent))
    return p != q and p.startswith(q.rstrip("\\/") + os.sep)


class Database:
    def __init__(self, path=None):
        self.path = Path(path) if path else default_path()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.con = sqlite3.connect(self.path, timeout=10)
        self.con.row_factory = sqlite3.Row
        self.con.execute("PRAGMA foreign_keys = ON")
        self.con.execute("PRAGMA journal_mode = WAL")
        self.con.executescript(SCHEMA)
        have = {r["name"] for r in self.con.execute("PRAGMA table_info(projects)")}
        for column in RUN_COLUMNS:
            if column not in have:
                self.con.execute(f"ALTER TABLE projects ADD COLUMN {column} TEXT NOT NULL DEFAULT ''")
        # Everything the user owns is beside the database, so replacing the app never touches it.
        self.folder = self.path.parent
        self.run_dir = self.folder / runfiles.FOLDER

    def close(self):
        self.con.close()

    # ---- settings --------------------------------------------------------
    def setting(self, key) -> str:
        row = self.con.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
        return row[0] if row else DEFAULTS[key]

    def set_setting(self, key, value):
        with self.con:
            self.con.execute("INSERT OR REPLACE INTO settings VALUES (?, ?)", (key, value))

    def default_ignore_file(self) -> str:
        """The user's own copy of the ignore list, made from the starting list when missing."""
        path = self.folder / IGNORE_FILE.name
        if not path.exists():
            shutil.copyfile(IGNORE_FILE, path)
        return str(path)

    def ignore_file(self) -> str:
        return self.setting("ignore_file") or self.default_ignore_file()

    def is_temp(self, path) -> bool:
        """True for projects directly inside the temp folder."""
        return bool(self.setting("temp_folder")) and os.path.normcase(os.path.dirname(norm(path))) == \
            os.path.normcase(norm(self.setting("temp_folder")))

    # ---- folders ---------------------------------------------------------
    def statuses(self) -> dict:
        """Map of normcased path -> status. A missing key means not reviewed."""
        return {os.path.normcase(r["path"]): r["status"]
                for r in self.con.execute("SELECT * FROM folders")}

    def set_project(self, path) -> int:
        path = norm(path)
        with self.con:
            self._set_status(path, "project")
            self.con.execute(
                "INSERT INTO projects (path, name) VALUES (?, ?) "
                "ON CONFLICT(path) DO UPDATE SET active = 1",
                (path, os.path.basename(path) or path))
            pid = self.con.execute("SELECT id FROM projects WHERE path = ?", (path,)).fetchone()[0]
            self._reindex(pid)
        return pid

    def create_project(self, folder, name) -> int:
        """Make an empty project folder and add it. Raises ValueError with a message to show."""
        name = name.strip()
        if not name:
            raise ValueError("Enter a project name.")
        if re.search(r'[<>:"/\\|?*\x00-\x1f]|\.$', name) or RESERVED.fullmatch(name):
            raise ValueError('That name cannot be used for a folder. Names cannot end with a period '
                             'or contain < > : " / \\ | ? *')
        if not os.path.isabs(folder) or not os.path.isdir(folder):
            raise ValueError(f"This location does not exist: {folder or '(blank)'}")
        path = norm(os.path.join(folder, name))
        if os.path.exists(path):
            raise ValueError("A file or folder with that name already exists there.")
        # A deleted project's notes and run instructions must not attach to a new one.
        if self.con.execute("SELECT 1 FROM projects WHERE path = ?", (path,)).fetchone():
            raise ValueError("The index already has a project at that location. Choose another name.")
        os.mkdir(path)
        pid = self.set_project(path)
        self.touch(pid)
        return pid

    def set_not_project(self, paths):
        """Reject folders. Existing project data is hidden, never deleted."""
        with self.con:
            for path in map(norm, paths):
                self._set_status(path, "not_project")
                self.con.execute("UPDATE projects SET active = 0 WHERE path = ?", (path,))

    def _set_status(self, path, status):
        self.con.execute(
            "INSERT INTO folders (path, status) VALUES (?, ?) "
            "ON CONFLICT(path) DO UPDATE SET status = excluded.status", (path, status))

    def mark_level_reviewed(self, folder, unchecked):
        """Reject the unchecked children of a folder and watch it for new ones."""
        self.set_not_project(unchecked)
        with self.con:
            self.con.execute("INSERT OR IGNORE INTO reviewed_levels VALUES (?)", (norm(folder),))

    def reviewed_levels(self) -> list:
        return [r["path"] for r in self.con.execute("SELECT path FROM reviewed_levels ORDER BY path")]

    def new_folders(self, subfolders) -> list:
        """Unknown folders in reviewed levels. `subfolders` lists a folder's children."""
        status = self.statuses()
        projects = [p for p, s in status.items() if s == "project"]
        return [child for level in self.reviewed_levels() for child in subfolders(level)
                if os.path.normcase(child) not in status
                and not any(is_inside(child, p) for p in projects)]

    def nested_projects(self, path) -> list:
        return [r["path"] for r in self.con.execute("SELECT path FROM projects WHERE active = 1")
                if is_inside(r["path"], path)]

    # ---- projects --------------------------------------------------------
    def project(self, pid):
        row = self.con.execute("SELECT * FROM projects WHERE id = ?", (pid,)).fetchone()
        return self._expand(row) if row else None

    def projects(self) -> list:
        """Active projects, most recently opened first, then most recently modified."""
        rows = self.con.execute(
            "SELECT * FROM projects WHERE active = 1 ORDER BY last_opened IS NULL, "
            "last_opened DESC, last_modified DESC, name")
        return [self._expand(r) for r in rows]

    def _expand(self, row) -> dict:
        p = dict(row)
        p["clues"], p["git"] = json.loads(p["clues"]), json.loads(p["git"])
        p["missing"] = not os.path.isdir(p["path"])
        p["tags"] = {"language": [], "framework": [], "tool": []}
        for t in self.con.execute(
                "SELECT DISTINCT kind, value FROM tags WHERE project_id = ? ORDER BY value",
                (p["id"],)):
            p["tags"][t["kind"]].append(t["value"])
        p["run"] = self._run_info(p)
        return p

    def save_scan(self, pid, scan: dict):
        with self.con:
            self.con.execute(
                "UPDATE projects SET clues=?, git=?, readme=?, last_modified=?, scanned_at=? "
                "WHERE id=?",
                (json.dumps(scan["clues"]), json.dumps(scan["git"]), scan["readme"],
                 scan["last_modified"], time.time(), pid))
            self._replace_tags(pid, "scan", scan["tags"])
            self._reindex(pid)

    def save_review(self, pid, review: dict):
        """Store AI output without touching anything the user wrote or accepted."""
        with self.con:
            self.con.execute(
                "UPDATE projects SET summary = CASE WHEN summary_edited THEN summary ELSE ? END, "
                "keywords = ?, reviewed_at = ? WHERE id = ?",
                (review["summary"].strip(), ", ".join(review["keywords"]), time.time(), pid))
            self._replace_tags(pid, "ai", [
                (kind, v) for kind, key in
                (("language", "languages"), ("framework", "frameworks"), ("tool", "tools"))
                for v in review[key]])
            self._reindex(pid)
        self._review_run(pid, review)

    def add_summary(self, pid, text) -> bool:
        """Store an AI summary, unless the project already has one."""
        with self.con:
            done = self.con.execute("UPDATE projects SET summary = ? WHERE id = ? AND trim(summary) = ''",
                                    (text, pid)).rowcount > 0
            if done:
                self._reindex(pid)
        return done

    def update_details(self, pid, *, name, summary, notes):
        """Save user edits. A changed summary is protected from later AI reviews."""
        with self.con:
            self.con.execute(
                "UPDATE projects SET summary_edited = CASE WHEN ? = '' THEN 0 "
                "WHEN summary <> ? THEN 1 ELSE summary_edited END, "
                "name = ?, summary = ?, notes = ? WHERE id = ?",
                (summary, summary, name, summary, notes, pid))
            self._reindex(pid)

    def set_user_tags(self, pid, tags):
        with self.con:
            self._replace_tags(pid, "user", tags)
            self._reindex(pid)

    def user_tags(self, pid) -> list:
        return [(r["kind"], r["value"]) for r in self.con.execute(
            "SELECT kind, value FROM tags WHERE project_id = ? AND source = 'user' "
            "ORDER BY kind, value", (pid,))]

    def touch(self, pid):
        with self.con:
            self.con.execute("UPDATE projects SET last_opened = ? WHERE id = ?",
                             (time.time(), pid))

    def relocate(self, pid, new_path):
        """Point a moved project at its new folder, keeping notes and commands."""
        new_path = norm(new_path)
        with self.con:
            clash = self.con.execute("SELECT id FROM projects WHERE path = ? AND id <> ?",
                                     (new_path, pid)).fetchone()
            if clash:
                raise ValueError("That folder is already recorded as another project.")
            old = self.con.execute("SELECT path FROM projects WHERE id = ?", (pid,)).fetchone()[0]
            self.con.execute("DELETE FROM folders WHERE path = ?", (old,))
            self.con.execute("UPDATE projects SET path = ? WHERE id = ?", (new_path, pid))
            self._set_status(new_path, "project")
        self._repoint_run(pid, new_path)

    def has_records_at(self, path) -> bool:
        """True if any project, even a hidden or deleted one, is recorded at or below path."""
        return any(os.path.normcase(r["path"]) == os.path.normcase(norm(path)) or is_inside(r["path"], path)
                   for r in self.con.execute("SELECT path FROM projects"))

    def move_project(self, pid, new_path):
        """Record that a project's folder moved, along with every folder and project inside it."""
        new_path = norm(new_path)
        with self.con:
            old = self.con.execute("SELECT path FROM projects WHERE id = ?", (pid,)).fetchone()[0]
            for table, update in (("projects", "UPDATE"), ("folders", "UPDATE OR REPLACE"),
                                  ("reviewed_levels", "UPDATE OR REPLACE")):
                for (path,) in self.con.execute(f"SELECT path FROM {table}").fetchall():
                    if os.path.normcase(path) == os.path.normcase(old) or is_inside(path, old):
                        self.con.execute(f"{update} {table} SET path = ? WHERE path = ?",
                                         (new_path + path[len(old):], path))
            self._set_status(new_path, "project")

    def repoint_runs(self, folder):
        """Update the project folder in the run files of a moved project and those inside it."""
        for r in self.con.execute("SELECT id, path FROM projects").fetchall():
            if os.path.normcase(r["path"]) == os.path.normcase(norm(folder)) or is_inside(r["path"], folder):
                self._repoint_run(r["id"], r["path"])

    def _repoint_run(self, pid, new_path):
        p = self.project(pid)
        if p["run"]["text"] is not None:
            self._write_run(pid, runfiles.repoint(p["run"]["text"], new_path), p["run"]["status"],
                            p["run_source"], p["run"]["note"])

    def _replace_tags(self, pid, source, tags):
        self.con.execute("DELETE FROM tags WHERE project_id = ? AND source = ?", (pid, source))
        self.con.executemany(
            "INSERT OR IGNORE INTO tags VALUES (?, ?, ?, ?)",
            [(pid, kind, value.strip(), source) for kind, value in tags if value.strip()])

    # ---- run files -------------------------------------------------------
    def _run_info(self, p) -> dict:
        """Current run instructions. A file changed outside the app goes back to review."""
        path = self.run_dir / p["run_file"] if p["run_file"] else None
        text = runfiles.read(path) if path else None
        if text is None:
            return {"path": None, "text": None, "status": "", "note": p["run_note"]}
        same = runfiles.digest(text) == p["run_hash"]
        return {"path": str(path), "text": text, "note": p["run_note"],
                "status": "accepted" if same and p["run_status"] == "accepted" else "review"}

    def _write_run(self, pid, text, status, source, note):
        name = self.con.execute("SELECT run_file FROM projects WHERE id = ?", (pid,)).fetchone()[0]
        self.run_dir.mkdir(parents=True, exist_ok=True)
        if not name:
            title = self.con.execute("SELECT name FROM projects WHERE id = ?", (pid,)).fetchone()[0]
            name = runfiles.free_name(self.run_dir, title, pid)
        runfiles.write(self.run_dir / name, text)
        saved = runfiles.digest(runfiles.read(self.run_dir / name))
        with self.con:
            self.con.execute(
                "UPDATE projects SET run_file=?, run_status=?, run_source=?, run_hash=?, run_note=? "
                "WHERE id=?", (name, status, source, saved, note, pid))

    def suggest_run(self, pid, body, note=""):
        """Store commands from a review. They always start out in review."""
        self._write_run(pid, runfiles.build(self.project(pid)["path"], body), "review", "ai", note)

    def save_run(self, pid, text, accepted):
        """Save exactly the text the user saw, with their decision on it."""
        p = self.project(pid)
        old = p["run"]["text"]
        same = old is not None and runfiles.digest(old.rstrip("\n")) == \
            runfiles.digest(text.rstrip("\n"))
        self._write_run(pid, text, "accepted" if accepted else "review",
                        p["run_source"] if same else "user", p["run_note"])

    def clear_run(self, pid, note=""):
        """Remove a project's run instructions, recording why there are none."""
        path = self.project(pid)["run"]["path"]
        if path:
            os.remove(path)
        with self.con:
            self.con.execute("UPDATE projects SET run_file='', run_status='', run_source='', "
                             "run_hash='', run_note=? WHERE id=?", (note, pid))

    def _review_run(self, pid, review):
        """Apply a review's run result unless the user accepted or edited the current file."""
        p = self.project(pid)
        text = p["run"]["text"]
        if text is not None and (p["run"]["status"] == "accepted" or p["run_source"] == "user"
                                 or runfiles.digest(text) != p["run_hash"]):
            return
        entries = [e.strip() for e in review["entry_points"] if e.strip()]
        if len(entries) > 1:
            self.clear_run(pid, "Multiple entry points: " + ", ".join(entries))
        elif review["run_batch"].strip():
            self.suggest_run(pid, review["run_batch"], review["run_reason"].strip())
        else:
            self.clear_run(pid, review["run_reason"].strip())

    # ---- search ----------------------------------------------------------
    def _reindex(self, pid):
        p = self.con.execute("SELECT * FROM projects WHERE id = ?", (pid,)).fetchone()
        tags = " ".join(r[0] for r in self.con.execute(
            "SELECT DISTINCT value FROM tags WHERE project_id = ?", (pid,)))
        self.con.execute("DELETE FROM projects_fts WHERE rowid = ?", (pid,))
        self.con.execute(
            "INSERT INTO projects_fts (rowid, name, summary, keywords, notes, readme, tags) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            (pid, p["name"], p["summary"], p["keywords"], p["notes"], p["readme"], tags))

    def search(self, text, limit=20) -> list:
        """Ranked full-text search. Any word may match; more and rarer matches rank higher."""
        words = re.findall(r"\w+", text.lower())
        words = [w for w in words if w not in STOPWORDS] or words
        if not words:
            return []
        query = " OR ".join(f'"{w}"*' for w in words)
        rows = self.con.execute(
            "SELECT p.* FROM projects_fts f JOIN projects p ON p.id = f.rowid "
            "WHERE projects_fts MATCH ? AND p.active = 1 "
            "ORDER BY bm25(projects_fts, 8, 5, 5, 4, 1, 4) LIMIT ?", (query, limit))
        return [self._expand(r) for r in rows]

    def find_by_tags(self, values) -> list:
        """Projects having every given tag (case-insensitive, exact)."""
        wanted = {v.strip().lower() for v in values if v.strip()}
        return [p for p in self.projects() if wanted and wanted <= {
            t.lower() for group in p["tags"].values() for t in group}]

    def tag_counts(self) -> list:
        return [dict(r) for r in self.con.execute(
            "SELECT t.kind, t.value, COUNT(DISTINCT t.project_id) AS projects FROM tags t "
            "JOIN projects p ON p.id = t.project_id WHERE p.active = 1 "
            "GROUP BY t.kind, t.value ORDER BY projects DESC, t.value")]
