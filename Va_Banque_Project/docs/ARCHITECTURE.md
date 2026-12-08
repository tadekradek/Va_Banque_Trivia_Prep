# Architecture

- `app.py` loads the project `.env` (then the repository-root `.env` as a
  fallback), configures Streamlit, and registers native sidebar navigation.
  `app_run.py` starts Streamlit with the project interpreter.
- `pages/` holds the navigation entry points. Paintings (World) calls its
  implementation under `features/paintings_world/`; the remaining pages use
  the shared `components/placeholder.py` renderer.
- `features/practice/` and `features/study_assistant/` contain the earlier
  implementations, retained for possible reuse but not reachable from navigation.
  The assistant's `context.py` selects messages independently of the API call.
- `services/ai.py` wraps the OpenAI Responses API and extracts response status
  and token statistics. `shared/config.py` contains model defaults and paths.
  Chatbot prompts are maintained as UTF-8 files in `chatbot_instructions/`
  and loaded by `shared/chatbot_instructions.py`; conversation context remains
  assembled by each feature. The Study Assistant keeps its editable UI override.
- If reused, `practice_*` and `study_assistant_*` session-state keys belong to
  their respective features. No page imports another page.
- `features/paintings_world/data.py` reads the Excel inventory and maps numeric
  IDs to image files. `history.py` persists quiz painting IDs in the ignored
  `.data` directory; overall display counts are derived from those quizzes, so
  deleting one quiz or clearing history resets the relevant counts.
- The Paintings (World) page has Quiz and Learn tabs. Learn reads categories
  from workbook column F, shuffles each category into a no-repeat session, and
  persists progress and deletable browsing history through
  `features/paintings_world/learning_history.py`.
- The Upload database tab validates image content, checks Polish and English
  titles for duplicates or likely matches, and writes the new numbered image
  and workbook row. Quiz matching and upload checks share
  `features/paintings_world/matching.py`. After a valid image is selected, its
  OpenAI chat uses web search for artwork lookups and can populate requested
  form fields from a fixed JSON string list. Each request includes only the
  current user question, not the form data or earlier messages. Search citations
  are displayed as source links.
- The paintings page calls OpenAI only after chat submission. Before answers are
  revealed, model instructions require non-identifying hints; afterward, the
  inventory is available as reference context. Model output is not verified
  factual evidence.
- This foundation assumes local, single-user use; it does not provide
  authentication or multiuser authorization.
