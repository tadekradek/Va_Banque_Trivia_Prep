# Feature map

| Capability | Page | Primary implementation | Important dependencies |
| --- | --- | --- | --- |
| General-purpose OpenAI chat with persistent prompt history | Free Chat → Flexible GPT | `features/free_chat/` | OpenAI Responses API, `.data/free_chat_prompts.json` |
| Placeholder | Polish Kings | `pages/polish_kings.py` | `components/placeholder.py` |
| Learn & Study element properties, applications, compounds, minerals and their images, alloys, isotopes, and records; Guess the element and Identify the element quizzes by symbol, name, or atomic number use distinct questions from the full element set and keep separate persistent histories | Chemical Elements Table → Learn & Study / Guess the element / Identify the element | `features/chemical_elements/navigation.py`, `features/chemical_elements/learn_and_study.py`, `features/chemical_elements/guess_the_element.py`, `features/chemical_elements/identify_the_element.py`, `features/chemical_elements/quiz_history.py`, `features/chemical_elements/quiz_history_ui.py`, `features/chemical_elements/ui.py`, `pages/chemical_elements_table.py` | `data/databases/elements_database.sqlite3`, `data/databases/118_elements_wikipedia.sqlite3`, `data/databases/pierwiastki_chemiczne_118.sqlite3`, `.data/chemical_elements_quizzes.json`, `.data/chemical_elements_identify_quizzes.json`, `G:\Minerals` |
| Placeholder | United States of America | `pages/united_states_of_america.py` | `components/placeholder.py` |
| Quiz paintings, browse a category in Learn, upload paintings with chat-assisted field entry, browse and filter inventory, archive deletions, save history, and chat about an artwork | Paintings (World) | `features/paintings_world/` | `data/databases/paintings_world_final.sqlite3`, CSV export `data/paintings_world_final.csv`, `G:\Paintings_World`, `G:\Paintings_World_Bin`, OpenAI Responses API |
| Placeholder | Paintings (Poland) | `pages/paintings_poland.py` | `components/placeholder.py` |
| Spotify-backed randomized song quiz, browser playback, answer reveal, and song-aware GPT chat | Music Trivia | `features/music_trivia/`, `pages/music_trivia.py` | `data/databases/music_trivia_world.sqlite3`, Spotify Web API and Web Playback SDK, repository-root `.env`, OpenAI Responses API |
| Event-driven Vabanque controller, question/scoreboard displays, first-to-buzz player flow, round-based question history, and host score controls | Vabanque Game | `features/vabanque_game/ui.py`, `features/vabanque_game/api.py`, `features/vabanque_game/game_service.py`, `features/vabanque_game/repository.py`, `features/vabanque_game/displays/`, `pages/vabanque_game.py` | FastAPI, WebSockets, SQLite event/state repository in repository-root `data/vabanque_game_state.sqlite3`, bundled warning sound |
| Placeholder | Dates in Polish History | `pages/dates_in_polish_history.py` | `components/placeholder.py` |
| Start a full-screen, zoomable and pannable Europe country quiz with SVG country buttons, Polish country names, and persistent quiz history and statistics; includes Turkey, Israel, Cyprus, Armenia, Georgia, and Azerbaijan. Guess Capitals is a placeholder | Around the World Map → Guess Country / Guess Capitals | `features/maps/navigation.py`, `features/maps/guess_country.py`, `features/maps/country_mosaic.py`, `features/maps/quiz_history.py`, `features/maps/quiz_history_ui.py`, `features/maps/country_polygon_buttons/`, `features/maps/guess_capitals.py`, `features/maps/data.py`, `pages/around_the_world_map.py` | `data/databases/geography_database.sqlite3`, `data/databases/world_coor.sqlite3`, `data/databases/country_metadata.sqlite3`, `.data/maps_country_quizzes.json`, GeoPandas, Shapely |
| Placeholder | Day in Calendar in Polish History | `pages/day_in_calendar_in_polish_history.py` | `components/placeholder.py` |
| Placeholder | II World War | `pages/ii_world_war.py` | `components/placeholder.py` |
| Placeholder | Greek Mythology | `pages/greek_mythology.py` | `components/placeholder.py` |
| Placeholder | Opera | `pages/opera.py` | `components/placeholder.py` |
| Placeholder | Classical Music | `pages/classical_music.py` | `components/placeholder.py` |
| Placeholder | Which book is that? (World) | `pages/which_book_world.py` | `components/placeholder.py` |
| Placeholder | Which book is that? (Poland) | `pages/which_book_poland.py` | `components/placeholder.py` |
| Start app and choose a page | All | `app_run.py`, `app.py`, `pages/` | Python 3.14, Streamlit |

The practice and study assistant implementations remain under `features/` for
potential reuse. The paintings assistant reuses the study assistant's bounded
conversation context and the shared OpenAI service. Tests: `tests/test_app.py`
covers page navigation, and `tests/test_study_assistant.py` checks the retained
assistant's context and API boundaries.
