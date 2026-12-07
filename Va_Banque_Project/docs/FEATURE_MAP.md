# Feature map

| Capability | Page | Primary implementation | Important dependencies |
| --- | --- | --- | --- |
| Placeholder | Polish Kings | `pages/polish_kings.py` | `components/placeholder.py` |
| Placeholder | Chemical Elements Table | `pages/chemical_elements_table.py` | `components/placeholder.py` |
| Placeholder | United States of America | `pages/united_states_of_america.py` | `components/placeholder.py` |
| Placeholder | Paintings (World) | `pages/paintings_world.py` | `components/placeholder.py` |
| Placeholder | Paintings (Poland) | `pages/paintings_poland.py` | `components/placeholder.py` |
| Placeholder | Dates in Polish History | `pages/dates_in_polish_history.py` | `components/placeholder.py` |
| Placeholder | Around the World Map | `pages/around_the_world_map.py` | `components/placeholder.py` |
| Placeholder | Day in Calendar in Polish History | `pages/day_in_calendar_in_polish_history.py` | `components/placeholder.py` |
| Placeholder | II World War | `pages/ii_world_war.py` | `components/placeholder.py` |
| Placeholder | Music Trivia | `pages/music_trivia.py` | `components/placeholder.py` |
| Placeholder | Which book is that? (World) | `pages/which_book_world.py` | `components/placeholder.py` |
| Placeholder | Which book is that? (Poland) | `pages/which_book_poland.py` | `components/placeholder.py` |
| Start app and choose a page | All | `app_run.py`, `app.py`, `pages/` | Python 3.14, Streamlit |

The earlier practice and study assistant implementations remain under `features/`
for potential reuse, but are not active pages. Tests: `tests/test_app.py` covers
placeholder navigation, and `tests/test_study_assistant.py` checks the retained
assistant's context and API boundaries.
