# Architecture

- `app.py` loads the project `.env` (then the repository-root `.env` as a
  fallback), configures Streamlit, and registers native sidebar navigation.
  `app_run.py` starts Streamlit with the project interpreter.
- `pages/` holds the navigation entry points. Paintings (World) calls its
  implementation under `features/paintings_world/`, and the Flexible GPT page
  under the Free Chat navigation group calls `features/free_chat/`.
  Placeholder pages use the shared
  `components/placeholder.py` renderer.
- Chemical Elements Table imports the root `elements_database.xlsx` workbook
  into a feature-owned SQLite database under `.data/`. The importer preserves
  worksheet columns, adds verified primary/foreign keys and query indexes, and
  capitalizes element-name fields and rebuilds the database when the workbook
  content or importer schema changes. Its data module exposes element and
  relationship queries; its UI renders the 18-group periodic table and opens
  fixed-size element detail dialogs. Mineral-name buttons resolve normalized
  image filenames from `G:\Minerals`; opening an image temporarily replaces
  the element dialog, which reopens on the Minerals tab when the image closes.
  Bounded image
  loading and rendering are shared through `components/image_display.py`.
- Flexible GPT uses the shared OpenAI settings and Responses API with initially
  blank context and instructions. Its current conversation is session-scoped;
  each submitted prompt and completed response is persisted for browsing and
  deletion in `.data/free_chat_prompts.json`.
- Music Trivia keeps CSV parsing and answer matching in
  `features/music_trivia/data.py`, Spotify OAuth/search in `spotify.py`, and
  its quiz/chat UI in `ui.py`. A feature-owned browser component hosts the
  Spotify Web Playback SDK. OAuth tokens remain server-side except for the
  short-lived access token required by the browser player.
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
- The Paintings (World) page has Quiz, Learn, Upload database, and Browse
  database tabs. Learn reads categories from workbook column F, shuffles each
  category into a no-repeat session, and persists progress and deletable
  browsing history through `features/paintings_world/learning_history.py`.
- The Upload database tab validates image content, checks Polish and English
  titles for duplicates or likely matches, and writes the new numbered image
  and workbook row. Quiz matching and upload checks share
  `features/paintings_world/matching.py`. Its fixed OpenAI prompt receives only
  the user-entered painting title, never the uploaded image, and its six-string
  result populates the upload fields.
- Browse database filters the inventory and opens painting images in dialogs.
  Confirmed deletion archives the six inventory values as a Python list under
  `G:\Paintings_World_Bin\Info`, moves the image to
  `G:\Paintings_World_Bin\Pictures`, compacts the workbook rows, and reindexes
  remaining image files. The service rolls file changes back if workbook commit
  fails.
- The paintings page calls OpenAI only after chat submission. Before answers are
  revealed, model instructions require non-identifying hints; afterward, the
  inventory is available as reference context. Model output is not verified
  factual evidence.
- This foundation assumes local, single-user use; it does not provide
  authentication or multiuser authorization.
