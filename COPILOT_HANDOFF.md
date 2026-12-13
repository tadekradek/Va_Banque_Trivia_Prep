# Copilot handoff — build the interactive geography game

We are building a Streamlit geography game using a unified geographic source CSV located at:

`data/geography_database.csv`

The CSV is a long-format feature database: **one row per geographic feature**, with a `feature_type` column and WKT geometry in `geometry_wkt`. All geometries use WGS84 / EPSG:4326 (longitude, latitude).

## Data layers and fields

Expected `feature_type` values:

- `country`: country / map-area polygons.
- `admin1`: first-level administrative polygons (states, provinces, voivodeships, regions, etc.).
- `city`: point locations, up to 15 population-ranked populated places per country, with identified capitals retained.
- `river`: named major river centerlines.
- `lake`: named lake / reservoir polygons.
- `mountain_peak`: named elevation/peak points.
- `physical_region`: named physical-geography polygons.
- `physical_feature_point`: physical-geography label points.
- `island`: minor island polygons.

Useful fields include `feature_id`, `feature_type`, `feature_subtype`, `name`, `country_iso_a2`, `country_iso_a3`, `country_iso_a3_list`, `parent_feature_id`, `admin1_name`, `is_capital`, `population`, `population_rank`, `elevation_m`, `latitude`, `longitude`, `geometry_type`, `geometry_wkt`, and `source_*` provenance fields.

## Implementation requirements

1. Create a data-access module (e.g. `data/geography.py`) that loads the CSV once with `st.cache_data` and parses WKT lazily by layer. Do not parse every geometry again on every rerun.
2. Treat `feature_id` as the key. Never use row number as a persistent feature identifier.
3. Use a single consistent geometry CRS: EPSG:4326.
4. Add helpers such as `get_layer(feature_type)`, `get_countries()`, `get_admin1(country_iso_a3)`, `get_cities(country_iso_a3)`, `get_rivers(country_iso_a3=None)`, and `get_lakes(country_iso_a3=None)`.
5. For `river` and `lake`, use `country_iso_a3_list` because a feature may cross multiple countries. Parse it as a JSON array.
6. Use Folium + `streamlit-folium` for the first interactive version. Render polygons/lines as GeoJSON and include `feature_id`, `name`, and `feature_type` in each GeoJSON feature's properties. Before conversion, drop the duplicate `geometry_wkt` property so the GeoJSON is not unnecessarily bloated. Add a hover tooltip and click selection.
7. Build the first game modes in this order:
   - Guess the country by clicking a country polygon.
   - Guess a first-level administrative unit after selecting a country.
   - Guess a capital / major city using point markers.
   - Identify a river by clicking its line.
   - Identify a lake by clicking its polygon.
8. For quiz mode, do not reveal the correct `name` in the map tooltip before the answer. Use hidden feature IDs internally and show the name only after submission.
9. Add a country/region filter so users can focus on Europe or one selected country; avoid rendering every layer simultaneously.
10. Show attribution in the app using `source_license`, `source_dataset`, and the `source_url` values. At minimum credit Natural Earth and GeoNames (CC BY 4.0).
11. Add a graceful message for absent features: some countries have no ADM1 subdivisions in Natural Earth, and the rivers/lakes/peaks collections are not exhaustive.

## Recommended initial app layout

- Sidebar: game mode, geographic region (World / Europe / country), difficulty, number of rounds.
- Main area: interactive map.
- Side/top area: question, answer controls, score, round counter.
- After answer: reveal name, country, optional facts (population / elevation), and highlight the selected feature.

## Important constraints

- CSV is a convenient master export, not the fastest spatial database. Cache layers and only parse the geometry type needed for the current game mode.
- Use `geometry_wkt` to reconstruct Shapely geometries. Do not try to treat WKT as GeoJSON.
- Country polygons include map areas / territories as well as sovereign states. Decide whether the game should show all map areas or only a selected country class.
- A river may span multiple countries; use the list in `country_iso_a3_list` rather than assuming one owning country.
- City rankings are approximate candidates from GeoNames `cities15000`, with a capital fallback, not official statistical rankings.
- Do not silently mix disputed-boundary worldviews from different providers.

## Source builder

The full CSV can be generated with:

```bash
pip install -r requirements.txt
python build_geography_database.py --out data/geography_database.csv --max-cities 15
```

See `README.md` and `DATA_SOURCES.md` for full source and coverage notes.
