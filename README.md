# Project Index

Tracks the coding projects on this computer, and lets Claude search them.

The first launch asks which existing folders are projects and where temp projects go, then offers to have
an AI agent write summaries. To add several more
later, use *Settings > Find projects on this computer*.

`Project Index.bat` starts it from this source folder instead of the installed app, with the same data,
creating `.venv` if it is missing (needs Python 3.12).

## Desktop app

    uv pip install pyinstaller
    winget install JRSoftware.InnoSetup
    powershell -ExecutionPolicy Bypass -File desktop\build.ps1 -Install

This builds `desktop\dist\Project-Index-Setup.exe`, the one file to share, and installs it here. Leave out
`-Install` to only build it. The installer needs no Python or admin rights and holds none of your data.
For each release, raise `Version` in `desktop\installer.iss`; running a newer installer updates the app.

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

## Search from any Claude session

Register the read-only MCP server once, in PowerShell:

    claude mcp add --scope user project-index -- "$env:LOCALAPPDATA\Programs\Project Index\Project Index MCP.exe"

Then ask Claude things like "which of my projects scraped weather data?"

## Data

Everything is in `%LOCALAPPDATA%\ProjectIndex`, which *Settings > Open folder* opens: the index and settings
(`projects.db`), run instructions (`run files`) and `temptoregular_ignore.txt`. Updating the app leaves it
alone, and uninstalling asks whether to delete it (No by default). Set `PROJECT_INDEX_DB` to use another database; its files are kept beside it.

## Tests

    uv pip install pytest pytest-xdist
    .venv\Scripts\python.exe -m pytest -n 3 tests
