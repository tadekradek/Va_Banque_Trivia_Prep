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

Paintings (World) reads `paintings_world_final.xlsx` from the repository root
and numbered image files from `G:\Paintings_World`. It saves quiz history in
this project's ignored `.data` directory. Its painting assistant uses the
OpenAI Responses API. Set `OPENAI_API_KEY` in this project's `.env` or the
repository-root `.env`; the repository-root value takes precedence. Learn
sessions and their browsing history are also saved in `.data`. Never commit
keys. The Upload database tab accepts JPG, PNG, and WEBP files and adds the
image and painting details to the same workbook and image folder. Once a valid
image is selected, its chat assistant searches public sources, shows citations,
and can fill requested painting details in the matching form fields. The app
has no authentication or multiuser access controls; use it locally.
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
