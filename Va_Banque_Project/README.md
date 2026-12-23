# Va Banque Trivia Prep

A Streamlit app for personal trivia preparation, adapted from the local
`AI_Language_Platform` refactored branch. Vabanque Game is the default landing
page; other trivia features are available through the sidebar.

## Setup and launch

Use Python 3.14, matching the reference project. From this project's directory:

```powershell
py -3.14 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe app_run.py
```

The launcher starts the FastAPI game backend and Streamlit controller together;
keep its command window open. The passive question and scoreboard displays are
served by FastAPI on port `8765`. For displays on another device, set
`VABANQUE_DISPLAY_BASE_URL` in `.env` to the host's reachable address, such as
`http://192.168.1.20:8765`. If the project `.venv` is absent, the launcher
falls back to a repository-root `.venv` when available. Launching Streamlit
directly does not start the Vabanque backend.

Dataset source files and SQLite databases live in the repository-root `data/`
directory, outside this project and ignored by Git. Each source file is imported
once; app features query SQLite databases and do not read workbooks or CSVs at
startup. After placing the supplied source files in `../data/`, initialize or
refresh the databases from this project directory with:

```powershell
.\.venv\Scripts\python.exe import_datasets.py
```

The importer skips existing databases. Add `--force` only when intentionally
refreshing static datasets; the app-managed painting database is never
overwritten by that option and can be restored from its CSV export if needed.
Painting uploads and deletions update
the SQLite inventory and `../data/paintings_world_final.csv` together; that CSV
is an easy-to-open export, not an app input. Numbered image files remain in
`G:\Paintings_World`. Quiz history and other session-persistent app data remain
in this project's ignored `.data` directory. Vabanque state and its event log
are stored in `../data/vabanque_game_state.sqlite3`; host commands require a
per-run token, while the separate displays are read-only WebSocket clients.
The painting assistant uses the OpenAI Responses API. Set `OPENAI_API_KEY` in
this project's `.env` or the repository-root `.env`; the repository-root value
takes precedence. Chat and Vabanque AI features default to GPT-6 Luna
(`gpt-6-luna`) with a 1200-token output limit. They can also use Anthropic's
`claude-haiku-5-5`, which requires `ANTHROPIC_API_KEY` in the same `.env`
locations. Haiku settings include max output tokens, chatbot instructions
(sent as `system`), history turns, and reasoning level (extended thinking and
effort). Never commit keys. Other app pages have no authentication; use the app
locally.
Chatbot system instructions are stored in the project's `chatbot_instructions/`
directory as individual UTF-8 `.txt` files, named by page, tab, and chat number.

## Tests

From the project directory:

```powershell
.\.venv\Scripts\python.exe -m pytest -q
```

The tests mock OpenAI and do not need a real API key.

## Extend the app

See [docs/FEATURE_MAP.md](docs/FEATURE_MAP.md) to locate features and
[docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) for the data and state flow.
To develop an existing area, create its implementation under `features/<name>/`
and replace the placeholder call in the corresponding `pages/<name>.py` when
that page is not already active.
For a new area, add a thin page entry point and register it in `app.py`.
Add targeted tests and update the feature map. Do not import one page from another.
