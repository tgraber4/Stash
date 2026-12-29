# PyInstaller recipe: two programs that share one folder of libraries. Run it with build.ps1.
from PyInstaller.utils.hooks import copy_metadata

DATA = [("../projindex/icon.ico", "projindex"), ("../projindex/temptoregular_ignore.txt", "projindex")]


def program(script, name, console=False, datas=DATA):
    a = Analysis([script], pathex=[".."], datas=datas, excludes=["tkinter", "pytest"])
    exe = EXE(PYZ(a.pure), a.scripts, exclude_binaries=True, name=name, console=console,
              icon="../projindex/icon.ico", upx=False)
    return exe, a.binaries, a.datas


COLLECT(*program("project_index.py", "Project Index"),
        *program("mcp_server.py", "Project Index MCP", console=True, datas=DATA + copy_metadata("mcp")),
        name="Project Index", upx=False)
