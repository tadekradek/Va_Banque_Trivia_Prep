# Va Banque Trivia Prep

A Streamlit app for personal trivia preparation, adapted from the local
`AI_Language_Platform` refactored branch. The Paintings (World) page is the
default landing page and first active trivia feature; the other pages remain
placeholders.

## Setup and launch

Use Python 3.14, matching the reference project. From this project's directory:

```powershell
py -3.14 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe app_run.py
```

The launcher selects the project's `.venv` when available. Keep its command
window open. If the project `.venv` is absent, it falls back to a
repository-root `.venv` when available. Alternatively, run
`.\.venv\Scripts\python.exe -m streamlit run app.py`.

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
in this project's ignored `.data` directory. The painting assistant uses the
OpenAI Responses API. Set `OPENAI_API_KEY` in this project's `.env` or the
repository-root `.env`; the repository-root value takes precedence. Never
commit keys. The app has no authentication or multiuser access controls; use
it locally.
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
