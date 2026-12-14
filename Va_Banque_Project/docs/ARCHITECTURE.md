# Architecture

- `app.py` loads the project `.env` (then the repository-root `.env` as a
  fallback), configures Streamlit, and registers native sidebar navigation.
  `app_run.py` starts FastAPI and Streamlit with the project interpreter and
  stops both processes when the launcher exits.
- `pages/` holds the navigation entry points. Paintings (World) calls its
  implementation under `features/paintings_world/`, and the Flexible GPT page
  under the Free Chat navigation group calls `features/free_chat/`.
  Placeholder pages use the shared
  `components/placeholder.py` renderer.
- User-provided CSV/XLSX sources and SQLite databases live in the repository-root
  `data/` directory, outside the Streamlit project and ignored by Git.
  `import_datasets.py` is an explicit one-time/maintenance command; app startup
  and reruns never import from or require source spreadsheets/CSVs. Runtime
  features query their SQLite databases. When an app workflow changes data, its
  human-readable CSV export in `data/` is updated with the database write.
- Chemical Elements Table imports the `elements_database.xlsx` workbook into
  `data/databases/elements_database.sqlite3` through its explicit importer.
  The importer preserves worksheet columns, adds verified primary/foreign keys
  and query indexes, and capitalizes element-name fields. The feature also
  queries SQLite databases imported from its Wikipedia and chemical-inventory
  CSVs. Its data module exposes element and relationship queries; its UI renders
  the 18-group periodic table and opens fixed-size element detail dialogs.
  Mineral-name buttons resolve normalized image filenames from `G:\Minerals`;
  opening an image temporarily replaces the element dialog, which reopens on
  the Minerals tab when the image closes. Bounded image loading and rendering
  are shared through `components/image_display.py`.
- Flexible GPT uses the shared OpenAI settings and Responses API with initially
  blank context and instructions. Its current conversation is session-scoped;
  each submitted prompt and completed response is persisted for browsing and
  deletion in `.data/free_chat_prompts.json`.
- Music Trivia queries its imported SQLite database and keeps answer matching
  in `features/music_trivia/data.py`, Spotify OAuth/search in `spotify.py`, and
  its quiz/chat UI in `ui.py`. A feature-owned browser component hosts the
  Spotify Web Playback SDK. OAuth tokens remain server-side except for the
  short-lived access token required by the browser player.
- Vabanque Game uses Streamlit only for the host controller. Host commands go
  through `api_client.py` to `api.py`; `game_service.py` applies game rules and
  publishes versioned events. `repository.py` is the persistence boundary,
  currently backed by SQLite and designed around a repository protocol. It
  atomically commits each state transition, event, and command receipt. The
  question and scoreboard pages are static HTML/CSS/JavaScript served by
  FastAPI; each uses a WebSocket for initial state synchronization and
  event-driven updates with reconnection and stale-event protection. The
  scoreboard is display-only. The question page accepts only mapped buzzer-key
  input during an open buzz window; the backend validates eligibility and
  applies that restricted transition. The controller also listens for backend
  events so server-owned timer and buzzer transitions update its controls
  without Streamlit polling. `state.py` defines the centralized state model
  and round-qualified question IDs; `commands.py` contains validated state
  transitions. Existing three player slots are presented as teams, existing
  buzzer timing is preserved, and later rounds reuse the placeholder board
  with unique question IDs. A new launcher run resets game state, while a
  temporary backend restart recovers it from SQLite.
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
- `features/paintings_world/data.py` reads the SQLite inventory and maps numeric
  IDs to image files. The explicit importer processes the original workbook
  once; uploads/deletions update SQLite and the external CSV export together.
  `history.py` persists quiz painting IDs in the ignored
  `.data` directory; overall display counts are derived from those quizzes, so
  deleting one quiz or clearing history resets the relevant counts.
- The Paintings (World) page has Quiz, Learn, Upload database, and Browse
  database tabs. Learn reads categories from the inventory's category column,
  shuffles each
  category into a no-repeat session, and persists progress and deletable
  browsing history through `features/paintings_world/learning_history.py`.
- The Upload database tab validates image content, checks Polish and English
  titles for duplicates or likely matches, and writes the new numbered image
  and SQLite row, then synchronizes the CSV export. Quiz matching and upload checks share
  `features/paintings_world/matching.py`. Its fixed OpenAI prompt receives only
  the user-entered painting title, never the uploaded image, and its six-string
  result populates the upload fields.
- Browse database filters the inventory and opens painting images in dialogs.
  Confirmed deletion updates SQLite and the CSV export, archives the six
  inventory values as a Python list under
  `G:\Paintings_World_Bin\Info`, moves the image to
  `G:\Paintings_World_Bin\Pictures`, compacts the inventory rows, and reindexes
  remaining image files. The service rolls file changes back if the database or
  CSV update fails.
- The paintings page calls OpenAI only after chat submission. Before answers are
  revealed, model instructions require non-identifying hints; afterward, the
  inventory is available as reference context. Model output is not verified
  factual evidence.
- Around the World Map has feature-owned navigation and game modes in
  `features/maps/`. Its data module queries the imported geography database and
  parses WKT only for requested layers into EPSG:4326 GeoDataFrames.
  Country names, Polish geographical names, continent membership, and quiz
  eligibility are joined by ISO-3 code from the imported country-metadata
  database; feature IDs remain the
  stable selection keys. The Europe quiz overrides matching country outlines
  with the simplified WKT polygons in the imported `world_coor.sqlite3`; the
  unified geography dataset supplies outlines for countries absent from that
  file. The supplied file has no recorded license, which the quiz identifies
  as unspecified. The country metadata groups Turkey, Israel, Cyprus, Armenia,
  Georgia, and Azerbaijan into Europe. `country_mosaic.py` clips the country
  geometries to a rectangular Europe view, trims far-northern areas, Norway's
  Jan Mayen, and Portuguese and Spanish outlying islands, projects them to
  EPSG:3035, assigns any overlapping areas to the smaller country, and
  coverage-simplifies the shared borders before a feature-owned Streamlit
  component renders each country as a clickable SVG shape. The source CSV
  remains an external archive. The quiz starts from a setup panel and then uses the wide
  app page;
  its component can request browser fullscreen and sizes the map to the
  viewport. The country quiz shuffles the selected continent's countries
  without repetition; incorrect clicks flash red, while correct clicks flash
  green, update progress, and advance automatically. Its toolbar shows the
  target and progress, with fullscreen and close controls alongside each
  other. Users can pan by dragging with the left mouse button and zoom with the
  mouse wheel. Quiz attempts, incorrect country guesses, and completion state
  are persisted in `.data/maps_country_quizzes.json`; the Guess Country
  sidebar exposes per-quiz statistics, deletion, and clear-history controls.
  The supplied master CSV has repeated IDs in its river, lake, and
  physical-region layers; uniqueness is checked per requested layer, so those
  layers must have their IDs corrected before they are used as quiz keys.
- This foundation assumes local, single-user use; it does not provide
  authentication or multiuser authorization.
