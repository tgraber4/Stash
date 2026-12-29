"""Run instructions: one batch file per project that starts it once it has been set up."""
import hashlib
import re
from pathlib import Path

FOLDER = "run files"
PROJECT_LINE = re.compile(r'^set "PROJECT=.*"$', re.M)


def digest(text: str) -> str:
    return hashlib.sha256(text.replace("\r\n", "\n").encode()).hexdigest()


def read(path) -> str | None:
    try:
        return Path(path).read_bytes().decode("utf-8-sig", errors="replace").replace("\r\n", "\n")
    except OSError:
        return None


def write(path, text: str):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text.replace("\r\n", "\n").rstrip("\n").replace("\n", "\r\n").encode() + b"\r\n")


def project_line(project_path) -> str:
    return 'set "PROJECT={}"'.format(str(project_path).replace("%", "%%"))


def build(project_path, body: str) -> str:
    """Wrap run commands so they start in the project folder from anywhere."""
    # Without this, cmd.exe misreads accented letters in paths.
    utf8 = "" if (str(project_path) + body).isascii() else "chcp 65001 >nul\n"
    return (f"@echo off\n{utf8}rem Starts the project. One-time setup does not belong here.\n"
            f'{project_line(project_path)}\ncd /d "%PROJECT%" || exit /b 1\n\n{body.strip()}\n')


def repoint(text: str, project_path) -> str:
    return PROJECT_LINE.sub(lambda _: project_line(project_path), text, count=1)


def free_name(folder, project_name: str, pid: int) -> str:
    """Readable file name, adding the project id when another project has that name."""
    base = re.sub(r"[^\w .-]", "_", project_name).strip(" .") or "project"
    name = f"{base}.bat"
    return f"{base} ({pid}).bat" if (Path(folder) / name).exists() else name
