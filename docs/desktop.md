# Connected desktop mode

For a local demonstration, run [demo.py](../demo.py). The separate [app.py](../app.py) entry point is intended for a configured Windows workstation.

## Setup

1. Create the virtual environment and install the dependencies as described in the [README](../README.md).
2. Start with `.\.venv\Scripts\python.exe app.py --no-auto-sync` to keep periodic transfers off for this session. This option does not block manual actions or network requests.
3. Open **Настройки → Настройки приложения**. Use your own Dropbox app credentials and accessible project folders. ClickUp is optional. Its key and workspace ID belong in the settings dialog.
4. Start with disposable folders. Add a project using a Dropbox folder link. Review the local folder, the exact cloud path, folder switches, project activity and transfer directions before running anything. Linking a project can create missing directories.
5. Choose **План** to count candidate paths without transferring files. The list is recomputed on execution. The summary under **Итоги** reflects the most recent run.

Normal startup with a configured account can start automatic transfers. The group action and timer include active projects across years, even when filters hide some of them. Closing the ordinary window can leave the program running in the tray. Choose **Выход** to quit.

## Local data

The live app saves settings, including credentials, in a local plaintext `config.json` beside the entry point or packaged application. Local briefs and their history are stored under `briefs/`. Keep the working directory and backups private. Never use a working installation as a distribution archive. The [example configuration](../config.example.json) contains no accounts.

An optional local MCP bridge starts with `python mcp_server.py` and connects to the running desktop app. Read operations can include project paths and brief text. Authorize only trusted local clients. Writes require project-specific grants in the UI. Brief updates have a separate grant and require the latest revision. The offline demo disables this channel.

## Limits

- Existing destination paths are skipped even when the source is newer or different. There is no mirroring, deletion or conflict resolution.
- The per-project transfer summary counts completed additions, occupied paths and errors. A failed operation is not a rollback of prior successful additions.
- The test services exercise expected responses. Network behavior, permissions and live account settings need separate validation before operational use.
- The browser simulation illustrates folder selection and repeat runs. Use the Python demo to try the desktop interface, sample timer and brief editor.
