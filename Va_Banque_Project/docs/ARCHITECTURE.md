# Architecture

- `app.py` loads the project `.env`, configures Streamlit, and registers native
  sidebar navigation. `app_run.py` starts Streamlit with the project interpreter.
- `pages/` holds twelve thin placeholder entry points. They call the shared
  `components/placeholder.py` renderer and do not yet implement trivia features.
- `features/practice/` and `features/study_assistant/` contain the earlier
  implementations, retained for possible reuse but not reachable from navigation.
  The assistant's `context.py` selects messages independently of the API call.
- `services/ai.py` wraps the OpenAI Responses API and extracts response status
  and token statistics. `shared/config.py` contains model defaults and paths.
  Model instructions are owned by the assistant feature.
- If reused, `practice_*` and `study_assistant_*` session-state keys belong to
  their respective features. No page imports another page.
- There is no persistent trivia data yet. A future feature requiring durability
  should choose an authoritative store and expose its access separately.
- The current placeholder pages do not call OpenAI. The retained assistant sends
  instructions, the current question and bounded recent conversation only upon
  explicit submission. Model output is not verified factual evidence.
- This foundation assumes local, single-user use; it does not provide
  authentication or multiuser authorization.
