# Feature map

| Capability | Page | Primary implementation | Important dependencies |
| --- | --- | --- | --- |
| General-purpose OpenAI chat with persistent prompt history | Free Chat → Flexible GPT | `features/free_chat/` | OpenAI Responses API, `.data/free_chat_prompts.json` |
| Placeholder | Polish Kings | `pages/polish_kings.py` | `components/placeholder.py` |
| Browse the periodic table and inspect element properties, applications, compounds, minerals and their images, alloys, isotopes, and records | Chemical Elements Table | `features/chemical_elements/`, `pages/chemical_elements_table.py` | `elements_database.xlsx`, SQLite cache in `.data/chemical_elements.sqlite3`, `G:\Minerals` |
| Placeholder | United States of America | `pages/united_states_of_america.py` | `components/placeholder.py` |
| Quiz paintings, browse a category in Learn, upload paintings with chat-assisted field entry, browse and filter inventory, archive deletions, save history, and chat about an artwork | Paintings (World) | `features/paintings_world/` | `paintings_world_final.xlsx`, `G:\Paintings_World`, `G:\Paintings_World_Bin`, OpenAI Responses API |
| Placeholder | Paintings (Poland) | `pages/paintings_poland.py` | `components/placeholder.py` |
| Spotify-backed randomized song quiz, browser playback, answer reveal, and song-aware GPT chat | Music Trivia | `features/music_trivia/`, `pages/music_trivia.py` | `music_trivia_world.csv`, Spotify Web API and Web Playback SDK, repository-root `.env`, OpenAI Responses API |
| Placeholder | Dates in Polish History | `pages/dates_in_polish_history.py` | `components/placeholder.py` |
| Placeholder | Around the World Map | `pages/around_the_world_map.py` | `components/placeholder.py` |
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
