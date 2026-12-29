# Stash

A Windows desktop app that keeps track of the coding projects on your computer. Search them by name, open or
run them in a click, or have an AI agent find the one you are thinking of and write summaries for you.

**Works with these AI agents:** Claude Code, Gemini CLI and Codex CLI

![The main window, with recent projects on the left and buttons to open or run the selected one](docs/images/main-window.png)

![Search with AI: Claude sorting all projects into categories in a terminal](docs/images/ai-search.webp)

## Requirements

- **OS:** 64-bit Windows 10 (version 1809 or later) or Windows 11. Mac and Linux are not supported.
- **For the AI features:** at least one of the agents above, installed and signed in. Its command (`claude`,
  `gemini` or `codex`) must work in a terminal. The rest of the app works without one.
- **Optional:** VS Code, to open projects in it from the app.

You do not need Python or admin rights.

## Install

1. Download `Stash-Setup.exe` from the [most recent release](https://github.com/tgraber4/Stash/releases/latest).
2. Open it. If Windows shows a warning, click **More info**, then **Run anyway**.
3. Follow the installer, then open Stash.

To update, run the newest installer. Your data is kept.

### Optional: search from any Claude session (MCP)

Lets Claude Code search your projects from any session. Run this once in PowerShell:

    claude mcp add --scope user project-index -- "$env:LOCALAPPDATA\Programs\Stash\Stash MCP.exe"

Then ask Claude things like "which of my projects scraped weather data?"

## Using it

- **Search:** recent projects are listed until you type a name in the search bar.
- **Search with AI:** opens Claude, Gemini or Codex in a terminal with a list of your projects (names,
  paths, summaries, tags and notes), which it can read. Choose the agent in Settings.
- **New project:** makes an empty folder. Temp projects go in the temp folder, which
  must be set in Settings first. Any
  project directly inside that folder is shown as Temp.
- **Run:** starts the project's batch file straight away. Use *View run instructions*
  to see or change it first; many were written by AI.
- **Advanced info:** name, tags, summary and notes.
- **Summaries:** the last step of setup, and a note on any project without one, open an AI agent to write
  them. It works in `ai summaries` in the data folder and writes one text file per project, which the app
  adds to the index. It never replaces a summary you wrote. Tags are found without AI.

## Convert a temp project to a regular one

Pick a temp project, then *Convert to regular project*:

1. Choose the folder to move it into.
2. Review what will be copied and what will be ignored.
3. The project is copied and checked, and the index is updated. Then the original goes to the Recycle
   Bin. If it is in use, or the bin cannot hold it, it stays where it is and the app says so.
4. Follow the setup list, or copy the ready-made message into an AI agent.

`temptoregular_ignore.txt` lists what is not copied. It is in the data folder, and
another file can be chosen in Settings. Links to
other folders are never followed or copied.

## Data

Everything is in `%LOCALAPPDATA%\Stash`, which *Settings > Open folder* opens: the index and settings
(`projects.db`), run instructions (`run files`) and `temptoregular_ignore.txt`. Updating the app leaves it
alone, and uninstalling asks whether to delete it (No by default). Set `PROJECT_INDEX_DB` to use another database; its files are kept beside it.

## Run from source

`Stash.bat` starts it from this source folder instead of the installed app, with the same data,
creating `.venv` if it is missing (needs Python 3.12).

## Build the installer

    uv pip install pyinstaller
    winget install JRSoftware.InnoSetup
    powershell -ExecutionPolicy Bypass -File desktop\build.ps1 -Install

This builds `desktop\dist\Stash-Setup.exe`, the one file to share, and installs it here. Leave out
`-Install` to only build it. The installer needs no Python or admin rights and holds none of your data.
For each release, raise `Version` in `desktop\installer.iss`; running a newer installer updates the app.

## Tests

    uv pip install pytest pytest-xdist
    .venv\Scripts\python.exe -m pytest -n 3 tests
