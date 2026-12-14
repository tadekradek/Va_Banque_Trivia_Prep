import csv
from pathlib import Path

import geopandas as gpd
import pytest
from shapely.geometry import Polygon
from streamlit.testing.v1 import AppTest

from features.maps import country_mosaic, guess_country, quiz_history
from features.maps.data import (
    COUNTRY_METADATA_DATABASE_PATH,
    find_country_id_at_point,
    get_layer,
    get_quiz_countries,
    load_country_metadata,
)
from shared.tabular_database import import_csv


APP_PATH = Path(__file__).resolve().parents[1] / "app.py"


def test_country_metadata_has_polish_geographical_names_for_all_features():
    metadata = load_country_metadata()

    assert len(metadata) == 258
    assert metadata["country_iso_a3"].is_unique
    assert metadata["name_en"].notna().all()
    assert metadata["name_pl"].notna().all()
    assert metadata["continent"].notna().all()
    polish = metadata.set_index("country_iso_a3")["name_pl"]
    assert polish["POL"] == "Polska"
    assert polish["USA"] == "Stany Zjednoczone"
    assert polish["CHN"] == "Chińska Republika Ludowa"
    europe = metadata.set_index("country_iso_a3")["continent"]
    assert all(
        europe[code] == "Europe"
        for code in ("ARM", "AZE", "CYP", "GEO", "ISR", "TUR")
    )


def test_country_layer_joins_polish_names_and_selects_by_continent(tmp_path):
    geography_path = tmp_path / "geography.csv"
    fields = (
        "feature_id",
        "feature_type",
        "feature_subtype",
        "name",
        "country_iso_a3",
        "geometry_wkt",
    )
    rows = (
        {
            "feature_id": "country:POL",
            "feature_type": "country",
            "feature_subtype": "Sovereign country",
            "name": "Poland",
            "country_iso_a3": "POL",
            "geometry_wkt": "POLYGON ((14 49, 25 49, 25 55, 14 55, 14 49))",
        },
        {
            "feature_id": "city:sample",
            "feature_type": "city",
            "feature_subtype": "Populated place",
            "name": "Sample City",
            "country_iso_a3": "POL",
            "geometry_wkt": "POINT (19 52)",
        },
        {
            "feature_id": "river:repeated",
            "feature_type": "river",
            "feature_subtype": "River",
            "name": "Sample River",
            "country_iso_a3": "POL",
            "geometry_wkt": "LINESTRING (14 50, 25 54)",
        },
        {
            "feature_id": "river:repeated",
            "feature_type": "river",
            "feature_subtype": "River",
            "name": "Sample River segment",
            "country_iso_a3": "POL",
            "geometry_wkt": "LINESTRING (15 50, 24 54)",
        },
    )
    with geography_path.open("w", encoding="utf-8", newline="") as csv_file:
        writer = csv.DictWriter(csv_file, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)
    geography_database_path = tmp_path / "geography.sqlite3"
    import_csv(geography_path, geography_database_path, indexes=("feature_type",))

    countries = get_quiz_countries(
        "Europe",
        database_path=geography_database_path,
        metadata_database_path=COUNTRY_METADATA_DATABASE_PATH,
        country_shapes_database_path=None,
    )

    assert len(countries) == 1
    assert countries.iloc[0]["feature_id"] == "country:POL"
    assert countries.iloc[0]["name_pl"] == "Polska"
    assert countries.iloc[0]["continent"] == "Europe"
    assert bool(countries.iloc[0]["quiz_eligible"])
    assert countries.crs.to_epsg() == 4326
    assert find_country_id_at_point(countries, longitude=19, latitude=52) == "country:POL"
    assert find_country_id_at_point(countries, longitude=0, latitude=0) is None
    with pytest.raises(ValueError, match="must be unique within the layer"):
        get_layer("river", database_path=geography_database_path)


def test_quiz_countries_use_supplied_shapes_and_keep_fallbacks(tmp_path):
    geography_path = tmp_path / "geography.csv"
    fields = (
        "feature_id",
        "feature_type",
        "feature_subtype",
        "name",
        "country_iso_a3",
        "geometry_wkt",
        "source_dataset",
        "source_license",
        "source_url",
    )
    base_polygons = {
        "POL": Polygon(((14, 49), (25, 49), (25, 55), (14, 55), (14, 49))),
        "CZE": Polygon(((12, 48), (18, 48), (18, 52), (12, 52), (12, 48))),
        "AND": Polygon(((1, 42), (2, 42), (2, 43), (1, 43), (1, 42))),
    }
    country_names = {
        "POL": "Poland",
        "CZE": "Czechia",
        "AND": "Andorra",
    }
    with geography_path.open("w", encoding="utf-8", newline="") as csv_file:
        writer = csv.DictWriter(csv_file, fieldnames=fields)
        writer.writeheader()
        for country_iso_a3, name in country_names.items():
            writer.writerow(
                {
                    "feature_id": f"country:{country_iso_a3}",
                    "feature_type": "country",
                    "feature_subtype": "Sovereign country",
                    "name": name,
                    "country_iso_a3": country_iso_a3,
                    "geometry_wkt": base_polygons[country_iso_a3].wkt,
                    "source_dataset": "Existing country source",
                    "source_license": "Public domain",
                    "source_url": "https://example.com/",
                }
            )
    geography_database_path = tmp_path / "geography.sqlite3"
    import_csv(geography_path, geography_database_path)

    supplied_polygons = {
        "Poland": "POLYGON ((15 50, 24 50, 24 54, 15 54, 15 50))",
        "Czech Republic": "POLYGON ((13 49, 17 49, 17 51, 13 51, 13 49))",
    }
    country_shapes_path = tmp_path / "world_coor.csv"
    with country_shapes_path.open(
        "w",
        encoding="utf-8",
        newline="",
    ) as csv_file:
        writer = csv.writer(
            csv_file,
            delimiter=" ",
            quoting=csv.QUOTE_MINIMAL,
        )
        writer.writerow(("name_en", "name_pl", "continent", "geometry"))
        for name, geometry_wkt in supplied_polygons.items():
            writer.writerow((name, name, "Europe", geometry_wkt))
    country_shapes_database_path = tmp_path / "country-shapes.sqlite3"
    import_csv(
        country_shapes_path,
        country_shapes_database_path,
        delimiter=" ",
    )

    countries = get_quiz_countries(
        "Europe",
        database_path=geography_database_path,
        metadata_database_path=COUNTRY_METADATA_DATABASE_PATH,
        country_shapes_database_path=country_shapes_database_path,
    ).set_index("country_iso_a3")

    assert countries.loc["POL", "geometry"].equals(
        Polygon(((15, 50), (24, 50), (24, 54), (15, 54), (15, 50)))
    )
    assert countries.loc["CZE", "geometry"].equals(
        Polygon(((13, 49), (17, 49), (17, 51), (13, 51), (13, 49)))
    )
    assert countries.loc["AND", "geometry"].equals(base_polygons["AND"])
    assert countries.loc["POL", "source_dataset"] == (
        "User-provided world_coor.csv"
    )
    assert countries.loc["POL", "source_license"] == "not specified"
    assert countries.loc["AND", "source_dataset"] == "Existing country source"


def test_country_query_rejects_unknown_continent():
    with pytest.raises(ValueError, match="Unsupported continent"):
        get_quiz_countries("Atlantis")


def test_country_quiz_history_persists_incorrect_guesses_and_statistics(
    monkeypatch,
    tmp_path,
):
    history_path = tmp_path / "country-quizzes.json"
    monkeypatch.setattr(
        quiz_history.random,
        "sample",
        lambda population, count: list(population),
    )
    history = quiz_history.start_quiz(
        "Europe",
        ("country:POL", "country:CZE"),
        history_path,
    )
    quiz_id = history.active_quiz_id
    assert quiz_id is not None

    history = quiz_history.record_guess(
        quiz_id,
        "country:CZE",
        history_path,
    )
    assert history.quizzes[0].current_index == 0
    assert history.quizzes[0].results[0].incorrect_guesses == ("country:CZE",)

    history = quiz_history.record_guess(
        quiz_id,
        "country:POL",
        history_path,
    )
    history = quiz_history.record_guess(
        quiz_id,
        "country:CZE",
        history_path,
    )
    quiz = history.quizzes[0]
    statistics = quiz_history.quiz_statistics(quiz)

    assert quiz.status == "completed"
    assert history.active_quiz_id is None
    assert statistics.countries_completed == 2
    assert statistics.correct_first_try == 1
    assert statistics.solved_after_incorrect_guesses == 1
    assert statistics.incorrect_attempts == 1
    assert quiz_history.load_quiz_history(history_path) == history


def test_prepare_europe_countries_removes_overlaps_and_keeps_small_country():
    countries = gpd.GeoDataFrame(
        [
            {
                "feature_id": "country:LARGE",
                "name": "Larger country",
                "country_iso_a3": "LAR",
            },
            {
                "feature_id": "country:SMALL",
                "name": "Smaller country",
                "country_iso_a3": "SMA",
            },
        ],
        geometry=[
            Polygon(((10, 40), (20, 40), (20, 50), (10, 50), (10, 40))),
            Polygon(((15, 44), (17, 44), (17, 46), (15, 46), (15, 44))),
        ],
        crs="EPSG:4326",
    )

    prepared = country_mosaic.prepare_europe_countries(countries).set_index(
        "country_iso_a3"
    )
    larger = prepared.loc["LAR", "geometry"]
    smaller = prepared.loc["SMA", "geometry"]

    assert len(prepared) == 2
    assert not larger.is_empty
    assert not smaller.is_empty
    assert larger.is_valid
    assert smaller.is_valid
    assert larger.intersection(smaller).area == pytest.approx(0.0, abs=1e-6)
    assert larger.boundary.intersection(smaller.boundary).length > 0


def test_correct_map_click_advances_and_finishes_quiz(
    monkeypatch,
    tmp_path,
):
    countries = gpd.GeoDataFrame(
        [
            {
                "feature_id": "country:POL",
                "feature_type": "country",
                "name": "Poland",
                "country_iso_a3": "POL",
                "name_pl": "Polska",
                "continent": "Europe",
                "quiz_eligible": True,
                "source_dataset": "Natural Earth Admin 0 countries",
                "source_license": "Public domain",
                "source_url": "https://www.naturalearthdata.com/",
            }
        ],
        geometry=[Polygon(((14, 49), (25, 49), (25, 55), (14, 55), (14, 49)))],
        crs="EPSG:4326",
    )

    def get_europe_countries(continent):
        assert continent == "Europe"
        return countries

    def render_country_mosaic(
        map_countries,
        target_feature_id,
        target_country_name,
        progress,
        total,
        is_complete,
        key,
        scale,
        horizontal_pan,
        vertical_pan,
    ):
        assert map_countries.crs.to_epsg() == 3035
        assert map_countries.iloc[0]["feature_id"] == "country:POL"
        assert target_feature_id in (None, "country:POL")
        assert target_country_name in ("Polska", "Quiz complete")
        assert progress in (0, 1)
        assert total == 1
        assert is_complete == (progress == 1)
        assert key == "maps-country-mosaic-europe"
        assert scale == 1.0
        assert horizontal_pan == 0
        assert vertical_pan == 0
        if not is_complete:
            return {
                "event_type": "correct",
                "event_sequence": 1,
                "event_token": "test-instance:1",
                "feature_id": "country:POL",
                "scale": 1.0,
                "horizontal_pan": 0,
                "vertical_pan": 0,
            }
        return None

    monkeypatch.setattr(guess_country, "get_quiz_countries", get_europe_countries)
    history_path = tmp_path / "country-quizzes.json"
    monkeypatch.setattr(guess_country, "HISTORY_PATH", history_path)
    monkeypatch.setattr(
        guess_country,
        "render_country_mosaic",
        render_country_mosaic,
    )

    app = (
        AppTest.from_file(APP_PATH)
        .run()
        .switch_page("pages/around_the_world_map.py")
        .run()
    )
    app.button[0].click().run()

    assert not app.exception
    assert app.session_state[guess_country._TARGET_FEATURE_ID_KEY] is None
    history = quiz_history.load_quiz_history(history_path)
    assert history.active_quiz_id is None
    assert len(history.quizzes) == 1
    assert history.quizzes[0].status == "completed"
    assert history.quizzes[0].current_index == 1


def test_quiz_shuffles_all_countries_without_repetition(
    monkeypatch,
    tmp_path,
):
    countries = gpd.GeoDataFrame(
        [
            {
                "feature_id": "country:POL",
                "feature_type": "country",
                "name": "Poland",
                "country_iso_a3": "POL",
            },
            {
                "feature_id": "country:CZE",
                "feature_type": "country",
                "name": "Czechia",
                "country_iso_a3": "CZE",
            },
            {
                "feature_id": "country:AND",
                "feature_type": "country",
                "name": "Andorra",
                "country_iso_a3": "AND",
            },
        ],
        geometry=[
            Polygon(((14, 52), (15, 52), (15, 53), (14, 53), (14, 52))),
            Polygon(((16, 49), (17, 49), (17, 50), (16, 50), (16, 49))),
            Polygon(((1, 42), (2, 42), (2, 43), (1, 43), (1, 42))),
        ],
        crs="EPSG:4326",
    )
    monkeypatch.setattr(
        guess_country,
        "get_quiz_countries",
        lambda continent: countries,
    )
    monkeypatch.setattr(
        quiz_history.random,
        "sample",
        lambda population, count: list(reversed(population)),
    )
    history_path = tmp_path / "country-quizzes.json"
    monkeypatch.setattr(guess_country, "HISTORY_PATH", history_path)
    monkeypatch.setattr(
        guess_country,
        "render_country_mosaic",
        lambda *args, **kwargs: None,
    )

    app = (
        AppTest.from_file(APP_PATH)
        .run()
        .switch_page("pages/around_the_world_map.py")
        .run()
    )
    app.button[0].click().run()

    history = quiz_history.load_quiz_history(history_path)
    assert len(history.quizzes) == 1
    order = history.quizzes[0].country_order
    assert order == ("country:AND", "country:CZE", "country:POL")
    assert len(set(order)) == 3
    assert history.quizzes[0].current_index == 0


def test_map_view_event_updates_saved_view_state(monkeypatch, tmp_path):
    countries = gpd.GeoDataFrame(
        [
            {
                "feature_id": "country:POL",
                "feature_type": "country",
                "country_iso_a3": "POL",
                "name": "Poland",
                "name_pl": "Polska",
                "continent": "Europe",
                "quiz_eligible": True,
                "source_dataset": "Natural Earth Admin 0 countries",
                "source_license": "Public domain",
                "source_url": "https://www.naturalearthdata.com/",
            }
        ],
        geometry=[Polygon(((14, 49), (25, 49), (25, 55), (14, 55), (14, 49)))],
        crs="EPSG:4326",
    )
    event = {
        "event_type": "view",
        "event_sequence": 1,
        "event_token": "test-instance:1",
        "feature_id": None,
        "scale": 1.4,
        "horizontal_pan": 120,
        "vertical_pan": -60,
    }
    monkeypatch.setattr(
        guess_country,
        "get_quiz_countries",
        lambda continent: countries,
    )
    monkeypatch.setattr(
        guess_country,
        "HISTORY_PATH",
        tmp_path / "country-quizzes.json",
    )
    monkeypatch.setattr(
        guess_country,
        "render_country_mosaic",
        lambda *args, **kwargs: event,
    )

    app = (
        AppTest.from_file(APP_PATH)
        .run()
        .switch_page("pages/around_the_world_map.py")
        .run()
    )
    app.button[0].click().run()

    assert not app.exception
    assert app.session_state["maps_guess_country_map_scale"] == 1.4
    assert app.session_state["maps_guess_country_map_horizontal_pan"] == 120
    assert app.session_state["maps_guess_country_map_vertical_pan"] == -60
