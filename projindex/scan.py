"""Reads facts from a folder. It gathers clues for the AI and never guesses run commands."""
import json
import os
import re
import subprocess
import tomllib
from collections import Counter
from pathlib import Path

NOISE = {
    "node_modules", ".venv", "venv", "env", "__pycache__", ".git", ".hg", ".svn", "dist", "build",
    ".next", ".nuxt", ".idea", ".vs", ".vscode", ".pytest_cache", ".mypy_cache", ".ruff_cache",
    ".tox", "site-packages", "$recycle.bin", "system volume information", ".gradle", "target",
    "bin", "obj", ".cache", ".ipynb_checkpoints", ".claude",
}
LANGUAGES = {
    ".py": "Python", ".ipynb": "Jupyter Notebook", ".js": "JavaScript", ".mjs": "JavaScript",
    ".cjs": "JavaScript", ".jsx": "JavaScript", ".ts": "TypeScript", ".tsx": "TypeScript",
    ".html": "HTML", ".htm": "HTML", ".css": "CSS", ".scss": "CSS", ".java": "Java",
    ".kt": "Kotlin", ".cs": "C#", ".cpp": "C++", ".cc": "C++", ".hpp": "C++", ".c": "C",
    ".go": "Go", ".rs": "Rust", ".rb": "Ruby", ".php": "PHP", ".swift": "Swift", ".r": "R",
    ".m": "MATLAB", ".lua": "Lua", ".dart": "Dart", ".sql": "SQL", ".sh": "Shell",
    ".ps1": "PowerShell", ".bat": "Batch", ".cmd": "Batch", ".ahk": "AutoHotkey", ".gd": "GDScript",
    ".vue": "Vue", ".svelte": "Svelte", ".ino": "Arduino", ".vb": "Visual Basic",
}
# Package or import name -> (kind, display name)
KNOWN = {
    "flask": ("framework", "Flask"), "django": ("framework", "Django"),
    "fastapi": ("framework", "FastAPI"), "streamlit": ("framework", "Streamlit"),
    "gradio": ("framework", "Gradio"), "tkinter": ("framework", "Tkinter"),
    "customtkinter": ("framework", "CustomTkinter"), "pyqt5": ("framework", "PyQt"),
    "pyqt6": ("framework", "PyQt"), "pyside6": ("framework", "PySide6"),
    "pygame": ("framework", "Pygame"), "kivy": ("framework", "Kivy"),
    "torch": ("framework", "PyTorch"), "tensorflow": ("framework", "TensorFlow"),
    "sklearn": ("tool", "scikit-learn"), "scikit-learn": ("tool", "scikit-learn"),
    "pandas": ("tool", "pandas"), "numpy": ("tool", "NumPy"), "matplotlib": ("tool", "Matplotlib"),
    "cv2": ("tool", "OpenCV"), "opencv-python": ("tool", "OpenCV"),
    "selenium": ("tool", "Selenium"), "playwright": ("tool", "Playwright"),
    "bs4": ("tool", "Beautiful Soup"), "beautifulsoup4": ("tool", "Beautiful Soup"),
    "requests": ("tool", "Requests"), "scrapy": ("framework", "Scrapy"),
    "sqlalchemy": ("tool", "SQLAlchemy"), "sqlite3": ("tool", "SQLite"),
    "discord": ("tool", "discord.py"), "openai": ("tool", "OpenAI API"),
    "anthropic": ("tool", "Claude API"), "@anthropic-ai/sdk": ("tool", "Claude API"),
    "transformers": ("tool", "Transformers"), "react": ("framework", "React"),
    "next": ("framework", "Next.js"), "vue": ("framework", "Vue"),
    "svelte": ("framework", "Svelte"), "@angular/core": ("framework", "Angular"),
    "express": ("framework", "Express"), "electron": ("framework", "Electron"),
    "three": ("tool", "Three.js"), "d3": ("tool", "D3"), "phaser": ("framework", "Phaser"),
    "vite": ("tool", "Vite"), "tailwindcss": ("tool", "Tailwind CSS"),
    "puppeteer": ("tool", "Puppeteer"), "discord.js": ("tool", "discord.js"),
}
MANIFESTS = {
    "package.json", "pyproject.toml", "requirements.txt", "cargo.toml", "go.mod", "pom.xml", "build.gradle",
    "makefile", "dockerfile", "manifest.json", "cmakelists.txt", "docker-compose.yml",
    "docker-compose.yaml", "compose.yaml", "pipfile", "environment.yml"}
MAX_FILES = 5000        # stop walking enormous folders
LISTED_FILES = 150      # file names kept as clues
READ_LIMIT = 200_000    # bytes read from any one file
IMPORT = re.compile(r"^\s*(?:from|import)\s+([A-Za-z_]\w*)", re.M)
MAIN = re.compile(r"^if\s+__name__\s*==\s*['\"]__main__['\"]", re.M)


def is_secret(name: str) -> bool:
    n = name.lower()
    return bool(n.startswith(".env") or n.endswith((".pem", ".key", ".pfx", ".p12"))
            or n.startswith("id_rsa") or re.fullmatch(r"token.*\.(json|pickle)", n)
            or "credential" in n or "secret" in n)


def is_link(entry) -> bool:
    """Symlinks and Windows junctions are skipped so walks cannot loop."""
    try:
        return entry.is_symlink() or entry.is_junction()
    except OSError:
        return True


def subfolders(path, show_hidden=False) -> list:
    try:
        with os.scandir(path) as it:
            found = [e.path for e in it if e.is_dir() and not is_link(e) and
                     (show_hidden or not (e.name.lower() in NOISE or e.name.startswith(".")))]
    except OSError:
        return []
    return sorted(found, key=lambda p: os.path.basename(p).lower())


def read_text(path) -> str:
    try:
        with open(path, "rb") as f:
            return f.read(READ_LIMIT).decode("utf-8-sig", errors="replace")
    except OSError:
        return ""


def walk(root, exclude=()):
    """Yield (relative path, stat) breadth-first, so top-level files always come first."""
    skip = {os.path.normcase(os.path.normpath(p)) for p in exclude}
    queue = [str(root)]
    while queue:
        folder, children = queue.pop(0), []
        try:
            with os.scandir(folder) as it:
                entries = sorted(it, key=lambda e: e.name.lower())
        except OSError:
            continue
        for e in entries:
            try:
                if is_link(e):
                    continue
                if e.is_dir():
                    if e.name.lower() not in NOISE and os.path.normcase(e.path) not in skip:
                        children.append(e.path)
                else:
                    yield os.path.relpath(e.path, root), e.stat()
            except OSError:
                continue
        queue += children


def git_info(root) -> dict:
    if not (Path(root) / ".git").exists():
        return {}

    def git(*args):
        try:
            r = subprocess.run(
                ["git", "--no-optional-locks", "-c", "core.fsmonitor=false", "-C", str(root), *args],
                capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=15,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            return r.stdout.strip() if r.returncode == 0 else ""
        except (OSError, subprocess.TimeoutExpired):
            return ""

    remote = re.sub(r"(://)[^/@]+@", r"\1", git("remote", "get-url", "origin"))  # drop any token
    when, _, message = git("log", "-1", "--format=%ct|%s").partition("|")
    return {"branch": git("branch", "--show-current"), "remote": remote,
            "last_commit": float(when) if when.isdigit() else None, "last_message": message,
            "uncommitted": len(git("status", "--porcelain").splitlines())}


def package_names(rel, text) -> set:
    name = os.path.basename(rel).lower()
    try:
        if name == "package.json":
            data = json.loads(text)
            return {d.lower() for k in ("dependencies", "devDependencies")
                    for d in (data.get(k) or {})}
        if name == "pyproject.toml":
            data = tomllib.loads(text)
            lines = list(data.get("project", {}).get("dependencies", []))
            lines += data.get("tool", {}).get("poetry", {}).get("dependencies", {})
        elif re.fullmatch(r"requirements.*\.txt", name):
            lines = text.splitlines()
        else:
            return set()
    except (ValueError, AttributeError, TypeError):
        return set()
    return {m.group(0).lower() for line in lines if (m := re.match(r"[A-Za-z0-9][\w.\-]*", line))}


def scan(root, exclude=()) -> dict:
    """Scan one project. `exclude` holds nested folders that are projects themselves."""
    root = Path(root)
    if not root.is_dir():
        raise FileNotFoundError(f"Folder not found: {root}")
    langs, packages, files = Counter(), set(), []
    manifests, scripts, entry_points, npm_scripts = [], [], [], {}
    readme, newest, total, truncated = "", 0.0, 0, False

    for rel, st in walk(root, exclude):
        if total >= MAX_FILES:
            truncated = True
            break
        total += 1
        name, ext = os.path.basename(rel).lower(), os.path.splitext(rel)[1].lower()
        newest = max(newest, st.st_mtime)
        if len(files) < LISTED_FILES and not is_secret(name):
            files.append(rel)
        if ext in LANGUAGES:
            langs[LANGUAGES[ext]] += 1
        if name in MANIFESTS or name.endswith((".sln", ".csproj")) or \
                re.fullmatch(r"requirements.*\.txt", name):
            manifests.append(rel)
            text = read_text(root / rel)
            packages |= package_names(rel, text)
            if name == "package.json":
                try:
                    found = json.loads(text).get("scripts")
                    if isinstance(found, dict):
                        npm_scripts[rel] = found
                except (ValueError, AttributeError):
                    pass
        elif ext in (".bat", ".cmd", ".ps1"):
            scripts.append(rel)
        elif ext == ".py":
            text = read_text(root / rel)
            imports = {m.lower() for m in IMPORT.findall(text)}
            packages |= imports
            if MAIN.search(text) or imports & {"streamlit", "flask", "fastapi", "gradio"}:
                entry_points.append({"file": rel, "has_main": bool(MAIN.search(text)),
                                     "uses": sorted(imports & KNOWN.keys())})
        elif not readme and name.startswith("readme") and ext in ("", ".md", ".txt", ".rst"):
            readme = read_text(root / rel)[:8000]

    git = git_info(root)
    tags = [("language", lang) for lang in langs]
    tags += sorted({KNOWN[p] for p in packages if p in KNOWN})
    if any(os.path.basename(m).lower() in ("dockerfile", "docker-compose.yml",
                                           "docker-compose.yaml", "compose.yaml") for m in manifests):
        tags.append(("tool", "Docker"))
    if git:
        tags.append(("tool", "Git"))
    return {
        "tags": tags, "git": git, "readme": readme,
        "last_modified": max(newest, git.get("last_commit") or 0) or None,
        "clues": {
            "files": files, "file_count": total, "truncated": truncated,
            "languages": dict(langs.most_common()), "manifests": manifests[:30],
            "npm_scripts": npm_scripts, "scripts": scripts[:30],
            "python_entry_points": entry_points[:30],
            "python_env": next((d for d in (".venv", "venv", "env")
                                if (root / d / "Scripts" / "python.exe").exists()), None),
            "node_modules": (root / "node_modules").is_dir(),
        },
    }
