# Va Banque Trivia Prep

A small Streamlit foundation for personal trivia preparation, adapted from the
local `AI_Language_Platform` refactored branch. The sidebar contains twelve
placeholder pages for future trivia features. No trivia workflows or AI calls
are currently exposed through the pages.

## Setup and launch

Use Python 3.14, matching the reference project. From this project's directory:

```powershell
py -3.14 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe app_run.py
```

The launcher selects the project's `.venv` when available. Keep its command
window open. Alternatively, run `.\.venv\Scripts\python.exe -m streamlit run app.py`.

The reusable OpenAI client and earlier feature implementations remain in the
codebase for future use, but are not linked to the placeholder pages. If an AI
feature is enabled later, create a private `.env` in **this project directory**
using `.env.example` as a template, and set `OPENAI_API_KEY`. The app loads
this file explicitly and lets it override an inherited environment value, as in
the reference. The parent directory's `.env` is not loaded automatically.
Never commit keys. The app has no authentication or multiuser access controls;
use it locally.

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
and replace the placeholder call in the corresponding `pages/<name>.py`.
For a new area, add a thin page entry point and register it in `app.py`.
Add targeted tests and update the feature map. Do not import one page from another.
