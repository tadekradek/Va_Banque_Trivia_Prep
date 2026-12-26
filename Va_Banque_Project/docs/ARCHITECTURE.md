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
- Engines → Vabanque Engine v1 queries `vabanque_domains.sqlite3` and
  `vabanque_question_types.sqlite3`, imported from their repository-root CSV
  sources, and `calibration_ladders.sqlite3`, imported from
  `data/calibration_ladders.xlsx`. Domain records retain parent-domain IDs for
  level-by-level lookup. When a category is sent to the question agents, each
  agent independently samples up to ten unique calibration rows, excluding
  the original level-1 category, and receives the examples as JSON in its
  difficulty-specific prompt.
  Phase 1 initializes level-1 probabilities proportionally from each root
  domain's imported `waga`, defaults both descent probabilities to 100%, and
  keeps edited settings in session state; generation samples unique level-1
  domains and conditionally selects level-2 and level-3 descendants. Phase 2
  starts from the imported
  `effective_weight_pct` values and keeps question-type weights session-scoped,
  returning to those defaults for a new app session. Below Phase 2, the page
  renders a Category Tweaker expander, a Type of Answers Generator GPT expander,
  and a separate Question Generator GPT expander containing the five
  difficulty-specific agents. They start collapsed in a fresh session and can
  be opened from their title arrows; the Question Generator GPT remains open
  once an agent has conversation messages. Phase 2 remains between category
  selection and the Category Tweaker. After category generation, the category
  can be sent to the tweaker,
  which has independent OpenAI settings, blank chatbot instructions, prompt/chat
  history, and a 0–1 twist-probability slider. The “Perform twist” action draws
  against that probability; only a selected twist calls the GPT, otherwise the
  original category is retained. The tweaker's initial context is imported from
  the repository-root `prompt_agent_twist.txt` and saved to its own versioned
  context history, accessible from the sidebar navigation. The context can be
  restored and saved as new versions. The response and token summary appear
  under “Perform twist” only for a successful twist. If the probability draw
  skips the GPT or it returns `bez_twistu`, the original category is routed to
  the Type of Answers generator, with no GPT response or token information
  displayed. For `ok`, the new category and `dla_generatora.zasada`/`zakazy`
  are routed directly to the question agents, bypassing the Type of Answers
  generator. Twisted agent prompts replace the answer-type field with those
  two constraints. The shared question-generator context stays constant and
  explains how to apply the optional fields when present. The Type of Answers
  generator is a collapsible panel with independent OpenAI settings, versioned
  model context, blank chatbot instructions, and prompt/chat history. Its
  initial context is imported from the repository-root
  `type_of_answers_context.txt` and saved to its own context history; that
  history is accessible from the sidebar navigation. Its context can be
  restored and saved as new versions.
  The external “Generate types of answers by GPT” action sends the category
  prompt to this GPT and displays its response outside the panel. After a
  valid answer-type pool is generated, “Draw 5 types of answers” selects
  groups by their percentage probabilities and types uniformly within each
  group. The results are displayed before the separate “Send types to Question
  Generator GPT” action populates Questions 1/5–5/5 respectively. The five
  question-generation agents retain their existing shared OpenAI settings and
  versioned Model Context. Sidebar context-history labels are “Category Tweaker
  Context Versions,” “Type of Answers Generator Context Versions,” and
  “Questions Generator Context Versions.” Each of the first four agents can pass its JSON
  output and inherited prior questions to the next agent, whose prompt carries
  them in a `Poprzednie Pytania` field. The agents' shared model context loads
  from the latest tracked version in
  `features/vabanque_engine/model_context_versions.json`; edits can be saved as
  new versions and older versions restored from the Question 5/5 history panel.
  Clearing an agent conversation also clears its prompt history and incoming
  `Poprzednie Pytania` state. Category transfers to the tweaker or question
  agents display an adjacent success indicator after sending.
  After Question 5/5 responds, the user can save the final category and five
  clue/answer JSON records in level-specific columns in
  `data/databases/vabanque_saved_categories.sqlite3`; each save updates
  `data/vabanque_saved_categories.csv` in the same operation. The shared save
  boundary stores the deepest category name from any `>`-separated hierarchy,
  per-request token usage, aggregate input/output/reasoning token totals, and
  the supported GPT-6 Luna API cost. Manual, automatic, batch, and full-round
  saves include the usage records for that category. V2 category comparisons
  also persist each matched saved category, its similarity score, and the
  answers marked as forbidden in the SQLite record and CSV export.
  The Question
  graph expander renders the category, tweaker, answer-type groups and draws,
  and five generated questions only after “Generate question flow” is clicked.
  Beneath the graph, aggregate token usage reports recorded input, output,
  reasoning, and total counts across the tweaker, answer-type generator, and
  five question agents; reasoning is included in output and total is input plus
  output.
  “Clear generator” resets the in-progress category, agent conversations,
  graph, and type/tweaker results without deleting saved categories or prompt
  history.
  The Automatic Population container chooses current, equal, default, or
  freshly randomized Level 1 weights and shared Level 2/3 descent
  probabilities. Its single action skips the tweaker, generates answer types
  and independent calibration samples, runs the five question agents in order
  while passing previous responses forward, saves the completed category, and
  records processing time. Its response chaining stays local to the automatic
  run and its token records use automatic-specific state; it does not write
  manual-agent conversations, drafts, or previous-question state. Automatic
  results, including the graph and token summary, are rendered inside that
  container; “Clear generator” is directly below it, and automatic completion
  keeps the manual output expanders closed. The final sidebar “Saved Category
  Inventory” expander presents a button for each saved category; each button
  opens a detail dialog with its hierarchy, forbidden-category matches and
  answers, and five clue/answer pairs.
- Engines → Vabanque Engine v2 reads the 1,876 category-distribution records
  from `data/databases/vabanque_answer_class_distributions.sqlite3`. Its
  explicit importer validates the source hierarchy against the V1 domain CSV
  and adds that file's `waga` values as
  `waga_prawdopodobienstwa_wylosowania`; only Level-1 weights initialize from
  that column. Level-2 and Level-3 descent probabilities default to 100% in
  Phase 1, Automatic Population, and batch generation, and remain adjustable.
  Both V2 AI settings default to 1,500 output tokens. After Phase 1, users can
  use the Custom Category container to send a proposed title with ten exact
  database-row JSON examples to its own GPT context and model settings. The
  examples contain three Level-1, four Level-2, and three Level-3 records,
  each from a distinct Level-1 branch. The generated row is validated before
  transfer to the Type of Answers Generator; its class distribution remains
  attached to the in-session category context for downstream question logging,
  without adding the generated category to the static distribution database.
  Users can also send a selected database category to the V2 Type of
  Answers Generator, whose prompt reads the category leaf, full
  `domain_path`, Level-1 root, validated hierarchy depth, `ocena`, and
  `rozklad` from the same database. This generator has independent Streamlit state,
  prompt history, and Model Context version history initialized from the
  repository-root `prompt_b.txt`; it can generate answer-type groups and draw
  five answer types. Sending a category displays a success notification.
  “Draw types and send” parses the returned JSON into the nested group and type
  schema, requiring a category brief, 2–4 avoidance items, an answer shape
  for each type, positive integer weights that sum to 100 at each level, and
  forms from the 15-value dictionary. Invalid output is surfaced without
  automatic regeneration. Raw responses, including the model's `analysis`
  field, are appended to
  `data/vabanque_engine_v2_type_generation_log.jsonl`; validated category
  metadata and groups are persisted by `domain_id` in the
  app-independent `data/types_db.json` static data file, which Clear generator
  never changes. Validated pools are drawn and sent to the five question
  agents. Their five prompt panels remain visible before types arrive, with
  sending disabled until the category and five draws are available. The five
  V2 question agents share a versioned system-context
  prefix loaded from repository-root `prompt_generatora_pytań.txt`; their
  dynamic category leaf, full hierarchy, selected depth, category brief,
  avoidance items, perspective, answer type and shape, difficulty, calibration
  ladder, and previous-question text is sent in each user message. Legacy
  saved answer-type records remain loadable with explicit “no data” prompt
  values for metadata they predate. Each agent samples
  up to ten unique calibration rows, excluding rows whose mapped root matches
  the current level-1 domain ID and distributing the sample across available
  roots; previous questions
  default to answers plus short topics. Agent prompt histories and chat state
  are separate per agent. Valid generated questions are appended to
  `data/vabanque_engine_v2_question_log.jsonl`; the
  `scripts/report_v2_answer_class_distribution.py` script compares logged
  classes with `rozklad_json` for a selected `domain_id`, and reports
  unclassified answer types rather than silently assigning them. Clear
  generator clears only the V2 in-progress session data, preserving the
  static type database and prompt/context histories. After Question 5/5
  finishes, the manual question flow compares the category with saved-category
  history before sending it to agents. Matches at similarity 0.6 or higher are
  shown with their answers; those answers are added after `Unikaj` in each
  agent message. Automatic population uses the same check, including for each
  category generated in a full round. The lookup reads answers from the shared
  saved-category inventory; because it stores only the leaf name and Level-1
  root, historical comparison paths are reconstructed from those two fields.
  Users can save the five clue/answer
  pairs under the leaf category name in the shared V1 saved-category SQLite
  database and CSV export; the shared save boundary applies this name
  consistently to all save flows. Users can also generate the horizontal
  question graph on demand. The V2 graph omits the V1
  tweaker stage and includes each
  question's `Perspektywa` from its agent message alongside category, type,
  clue, and answer. Manual graph output includes accumulated input, output,
  reasoning, and total tokens.
  V2 Automatic Population supports current, equal, default, or random Level-1
  weights and Level-2/3 descent probabilities defaulting to 100%. Automatic Population
  and batch generation parse each generated type response once, draw the types,
  and proceed without validation retries. Automatic Population, batch
  generation, and full rounds compare each deepest category name against the
  shared saved-category inventory before generating questions, pass answers
  from matches to the agents, and preserve the category paths, scores, and
  answers with each saved category. They run the five question agents
  sequentially with independent calibration samples, save categories to the
  shared inventory, and display their graph, token summary, forbidden matches,
  warnings, and processing time inside their own containers. Their run state
  remains separate from manual agent conversations. Generate Full Round runs six
  categories using distinct random Level-1 roots with per-slot Level-2/3
  probabilities and all-slot add/deduct controls, or six user-suggested titles
  enriched by the Custom Category GPT before using the same answer-type and
  question-agent pipeline.   Both modes expose a shared maximum-output-token
  control defaulting to 2,500. Random mode retries failed categories with
  unused Level-1 roots. Suggested mode reports its completed count and offers
  additional inputs for missing categories while retaining the ability to
  adjust the token limit. Each category is checked for exactly five non-empty
  clue/answer pairs before it is saved to the shared category inventory; a
  failed category remains eligible for retry. Save Round writes all six
  categories, their five clue/answer pairs, per-category token usage/totals,
  forbidden-category matches and answers, and supported GPT-6 Luna cost
  estimates to
  `data/databases/vabanque_saved_rounds.sqlite3` and synchronizes
  `data/vabanque_saved_rounds.csv`. The save boundary normalizes compatible
  clue/answer objects to the shared question format. Engines → Saved Rounds
  inventory lists saved rounds and opens all six categories with their
  questions, usage summaries, and per-category forbidden matches. The page entry point is
  `pages/vabanque_engine_v2.py`.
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
- Flexible GPT uses the shared AI settings with initially blank context and
  instructions. GPT-6 Luna (`gpt-6-luna`) is the default model, with a default
  maximum output of 1200 tokens. `services/ai.py` dispatches by model: OpenAI
  models use the Responses API (`OPENAI_API_KEY`); `claude-haiku-5-5` uses the
  Anthropic Messages API (`ANTHROPIC_API_KEY`), mapping instructions to
  `system`, history turns to `messages`, and reasoning level to `thinking` and
  `output_config.effort`. `shared/openai_ui.py` shows Haiku or GPT controls
  for the selected model, including GPT-6 Luna's prompt-cache mode below the
  output-token limit. Explicit is the default for other GPT components;
  question-generation agents default to implicit. Explicit mode requires
  cache-breakpoint markers, which are not inserted automatically; implicit
  mode delegates cache-prefix selection to the API. Hidden values persist for
  other models. Its current conversation is session-scoped;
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
  setup lets the host choose six individual records from the shared Saved
  Category Inventory or one complete round from
  `data/databases/vabanque_saved_rounds.sqlite3`. Both choices are projected
  into the same six-category, five-question game-state snapshot, including
  clues and host-only answers, so the board and gameplay remain unchanged.
  The host configures and validates Round 1, Round 2, and Final before starting
  play. Each stage can use saved categories or generate categories randomly,
  from selected Level 1 roots, or from a customized full round; Round 2's
  random and root-selected generation excludes the Level 1 roots used in
  Round 1. Full-round category positions receive stable internal IDs distinct
  from individual inventory IDs, and questions use round-qualified IDs.
  Round 2 doubles board point values. Final uses one prepared category and a
  probability-weighted question draw; eligible players with positive balances
  enter wagers capped at their balance, then answer during a 30-second timer
  before the host awards or deducts each wager.
  Round 1 draws one hidden Premia cell. Round 2 draws two distinct cells in
  sequence, sampling from the host-configured question-row weights and
  normalizing over the cells remaining after each draw.
  The host selects the player and validated wager before revealing its clue;
  the designated player gets the normal answer interval plus the existing
  warning-sound interval, without opening buzzers. Resolving the wager atomically
  updates the selected player's score and cancels any pending timeout sound.
  question, scoreboard, and animation pages are static HTML/CSS/JavaScript
  served by FastAPI; each uses a WebSocket for initial state synchronization
  and event-driven updates with reconnection and stale-event protection. Their
  WebSocket state projection omits saved answers; answers remain in the
  authenticated host controller only. Within the app's browser pages, Enter
  activation and Ctrl+wheel zoom are suppressed. The host controller and
  question page capture `ControlLeft`, `Space`, and `NumpadEnter`, prevent
  their browser defaults, and forward key codes without deciding whether a
  press counts.
  `state.py` configures the key-to-player mapping and persists the
  `CLOSED`/`OPEN`/`LOCKED` buzzer state. The backend validates eligibility,
  applies first-received-wins transitions, and owns the question-plus-sound
  deadline. Versioned events update the host, question/animation board, and
  scoreboard with the current buzzer state and answering player. The controller
  also listens for backend events so server-owned timer and buzzer transitions
  update its controls without Streamlit polling. `state.py` defines the
  centralized state model and
  round-qualified question IDs; `commands.py` contains validated state
  transitions. Score changes are persisted with a current-game-only history;
  the host can revert the latest score delta, while Final wager setup keeps an
  undo history for wager edits and save/lock actions. Question awards use the
  selected clue's value. Award and deduct controls are available for every
  player throughout an active game. Scoreboard columns remain in configured
  player order; only the answering player's column runs the
  server-timestamp-driven countdown, and the scoreboard omits buzzer status
  text. Host font-size settings are persisted in game state and applied only
  by the Animation Display. That display uses selected category names on its
  board and intro, then mirrors only the host-selected clue, expanding it from
  its board cell without changing game state. Premia instead expands and rotates
  the selected cell into a branded PREMIA! screen without category or point
  headers, then fades to the clue alone on host command; the selected player's
  scoreboard timer and brief volunteer
  highlight start with the Premia response window. Existing three player slots
  are presented as teams and existing buzzer timing is preserved. The host
  controller plays the bundled Premia entrance audio when the hidden cell is
  selected. Before relying
  on the buzzer in a live game,
  manually press all three keys together, including the Ctrl+Space and
  Ctrl+Enter combinations, and verify default actions are suppressed and only
  the server's first eligible press wins. A new launcher run resets game
  state, while a temporary backend restart recovers it from SQLite.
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
