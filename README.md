# Drop Link

A Windows workspace for architectural visualization projects. Send new renders to Dropbox, bring new references back to the PC and leave the working scene out of the transfer. Track ClickUp time and keep a local brief next to each project.

**[Download the interactive browser demo](https://github.com/rmatveichuk/Drop-Link/releases/download/v1.0.0-demo/Drop-Link-Preview.html)** · [Watch the 35-second walkthrough](https://github.com/rmatveichuk/Drop-Link/releases/download/v1.0.0-demo/Drop-Link-Walkthrough.mp4) · [Run the desktop demo](#run-the-desktop-demo) · [По-русски](docs/ru.md)

The HTML file opens locally and supports English and Russian. It simulates the folder rules in memory with no account or installation. The video uses screenshots from the desktop demo with English captions. The Windows interface is in Russian.

![The Courtyard House demo with folder directions, the latest image, tasks and a project brief](docs/workspace.png)

## What happens when you run it twice?

The sample project has a new drawing on the PC, new lighting notes in the cloud and two files that already exist at the destination. Some of those files have different contents. Drop Link skips an occupied path even when the contents differ.

| Folder | Direction | First run | Repeat |
| --- | --- | --- | --- |
| Output | PC → Dropbox | Add the artwork, skip existing notes | Skip both |
| Project | Off | Leave the working draft on the PC | Still off |
| Source | Dropbox → PC | Add lighting notes, skip existing materials | Skip both |

The first run adds two files. The second adds zero. The desktop worker checks paths again when the transfer starts. It never uses a preview as permission to overwrite an existing file. To send a revision, give it a new filename.

[Preview](docs/plan.png) · [First transfer](docs/result.png) · [Second transfer](docs/repeat.png) · [Project brief](docs/brief.png) · [Time report](docs/time-report.png)

## Run the desktop demo

Use Windows and Python 3.12. The first setup downloads the dependencies. From the directory containing `demo.py`, run these commands in PowerShell.

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe demo.py
```

1. Keep **Courtyard House** selected and open **План** (preview).
2. Choose **Синхронизировать** (sync), then **Итоги** (results).
3. Close the receipt and sync again. Compare the counts with the table above.
4. Try the timer on a sample task, open **Моё время** (my time) or expand **Развернуть ТЗ** (brief).

The demo uses the desktop UI and transfer worker. A temporary project directory and in-memory Dropbox and ClickUp adapters isolate it from your own projects. Automatic sync and the local MCP server are off. Closing the demo discards the session.

## How it works

- **File transfers.** [SyncWorker](droplink/sync.py) uses add-only uploads, block hashes, revision checks and temporary downloads. Disabled folders stay outside the transfer. [The preview](droplink/mcp_host.py) counts missing and existing paths.
- **Task tracking.** [ClickUp integration](droplink/clickup.py) uses the [authenticated user ID](https://developer.clickup.com/reference/getauthorizeduser), compares complete project numbers and reads [paginated task lists](https://developer.clickup.com/reference/getfilteredteamtasks). The [monthly report](droplink/time_report.py) groups time by project and keeps unmapped entries visible.
- **Project briefs.** [Local history](droplink/brief.py) records edits. The optional [MCP interface](droplink/mcp_protocol.py) separates file-transfer permissions from brief updates. A stale revision blocks an automated edit.
- **Live mode.** [Setup and limits](docs/desktop.md) explain the separate `app.py` entry point. Live mode can contact real services. No credentials or working configuration are included.

## Verification

The published source was checked on Windows with Python 3.12. All **104 offline tests** passed, including real Qt windows running offscreen, transfer conflicts, repeat runs, user filtering, project number collisions and brief revisions. This release used test services. Live Dropbox and ClickUp accounts were outside the test.

```powershell
.\.venv\Scripts\python.exe -B -m unittest discover -s tests -v
```

## Author

I’m [Roman Matveichuk](https://github.com/rmatveichuk), an architectural visualizer in Odesa. I designed the workflow around the handoffs I encounter in studio work, specified the behavior and checked it in practice. I used AI assistants to write and revise the code and tests.

[Architectural visualization portfolio](https://rmatveichuk.github.io/)
