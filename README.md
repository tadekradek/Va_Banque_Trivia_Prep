# Language Learning

A Streamlit app skeleton for learning Spanish or German.

## Start the app

This project uses Python 3.14 only. Create the project environment and install
its dependencies once:

```powershell
py -3.14 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

Start the app with:

```powershell
.\.venv\Scripts\python.exe app_run.py
```

You can also double-click `app_run.py` on Windows after setting up `.venv`; the
launcher will use the project environment. Keep the command window open while
using the app; closing it stops the app.

The `.env` file in the project folder must contain your `OPENAI_API_KEY`. Keep
that file private; it is excluded from Git. The app loads this file explicitly
and gives its key precedence over any inherited `OPENAI_API_KEY` environment
value.

The sidebar lets you choose Spanish or German and navigate to Learning,
Memory, Words Only, or Free Talk. Memory presents Polish–German flashcards in
six columns; flipping a card records it as trained, and clicking its German
side reveals compact audio controls. Free Talk lets
you choose an OpenAI model, set the maximum response tokens, reasoning effort,
and text verbosity, edit or restore the default tutor instructions, and chat
while tracking response status, incomplete
reason, reasoning tokens, and output tokens. Chat 2 defaults to `gpt-6-luna`
and automatically saves each request and response to
`saved_conversations.txt`; saved conversations are available in its settings.
Learning presents every word in a selected level/category in sequence, with its
German text and Polish translation, audio, AI-generated example sentences, and
a sidebar history of the last word studied in each category/level. The history
shows trained-items progress and can be deleted. Learning also lets you edit a
word's Polish translations using the dictionary's semicolon format.
Words Only
provides level/category practice with randomized no-repeat rounds, article-aware
typo feedback, persistent per-word statistics, audio, and AI-generated example
sentences for all six CEFR levels. Choose a level, category, and translation
direction before starting a quiz. Polish alternatives are randomized per word;
assessed entries can be saved to the persistent
“Ważne słówka” inventory, and “Nie wiem” answers are stored separately in
“Słówka, których nie wiedziałem”. Both lists are grouped by category and provide
German audio buttons, Polish translations, and removal controls. The answer
form supports Enter to check a translation. Example-sentence instructions are
collapsible, editable in the app, and restored from `example_sentence.txt`;
generated responses are saved without prompts or context to
`saved_example_sentences.txt`.

The German dictionary is imported from `german_dictionary.csv` into a local
SQLite database at `.data/german_dictionary.sqlite3`. The database is refreshed
automatically when the CSV changes and is available through
`repositories/dictionary.py`. It retains the audio paths and indexes categories,
levels, and word translations. The root-level `dictionary_db.py` remains as a
compatibility import.

The application uses a feature-first layout with thin page entry points. See
[docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) for ownership and data flow, and
[docs/FEATURE_MAP.md](docs/FEATURE_MAP.md) to find the implementation and tests
for each visible capability. Streamlit 1.36 or newer is required for native
sidebar page navigation.
