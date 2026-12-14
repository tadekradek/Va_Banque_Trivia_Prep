import sqlite3
from contextlib import closing
from pathlib import Path

import geopandas as gpd
import pandas as pd
import streamlit as st
from shapely import from_wkt
from shapely.errors import GEOSException
from shapely.geometry import Point

from shared.config import DATABASE_DIR


GEOGRAPHY_DATABASE_PATH = DATABASE_DIR / "geography_database.sqlite3"
COUNTRY_METADATA_DATABASE_PATH = DATABASE_DIR / "country_metadata.sqlite3"
COUNTRY_SHAPES_DATABASE_PATH = DATABASE_DIR / "world_coor.sqlite3"
GEOMETRY_CRS = "EPSG:4326"
_COUNTRY_SHAPE_NAME_ALIASES = {
    "Czechia": "Czech Republic",
    "Republic of Serbia": "Serbia",
    "Russia": "Russian Federation",
}
_COUNTRY_SHAPE_COLUMNS = ("name_en", "name_pl", "continent", "geometry")
CONTINENTS = (
    "Africa",
    "Asia",
    "Europe",
    "North America",
    "Oceania",
    "South America",
)
FEATURE_TYPES = frozenset(
    {
        "country",
        "admin1",
        "city",
        "river",
        "lake",
        "mountain_peak",
        "physical_region",
        "physical_feature_point",
        "island",
    }
)


def _file_signature(path: Path) -> tuple[str, int]:
    resolved_path = path.resolve()
    if not resolved_path.is_file():
        raise FileNotFoundError(f"Dataset database not found: {resolved_path}")
    return str(resolved_path), resolved_path.stat().st_mtime_ns


@st.cache_data(show_spinner=False, max_entries=1)
def _load_features(
    database_path: str,
    modified_at: int,
    feature_type: str | None = None,
) -> pd.DataFrame:
    del modified_at
    query = 'SELECT * FROM "records"'
    parameters: tuple[str, ...] = ()
    if feature_type is not None:
        query += ' WHERE "feature_type" = ?'
        parameters = (feature_type,)
    with closing(sqlite3.connect(database_path)) as connection:
        features = pd.read_sql_query(query, connection, params=parameters)
    required_columns = {"feature_id", "feature_type", "name", "geometry_wkt"}
    missing_columns = required_columns.difference(features.columns)
    if missing_columns:
        raise ValueError(
            "Geography data is missing required columns: "
            + ", ".join(sorted(missing_columns))
        )
    if features["feature_id"].isna().any():
        raise ValueError("Every geography feature must have a feature_id.")
    return features


def load_features(
    database_path: Path = GEOGRAPHY_DATABASE_PATH,
) -> pd.DataFrame:
    path, modified_at = _file_signature(database_path)
    return _load_features(path, modified_at)


@st.cache_data(show_spinner=False, max_entries=9)
def _load_layer(
    feature_type: str,
    database_path: str,
    modified_at: int,
) -> gpd.GeoDataFrame:
    layer = _load_features(
        database_path,
        modified_at,
        feature_type,
    ).copy()
    if layer["feature_id"].duplicated().any():
        raise ValueError(
            f"{feature_type} feature_id values must be unique within the layer."
        )
    layer["geometry"] = layer["geometry_wkt"].map(from_wkt)
    return gpd.GeoDataFrame(layer, geometry="geometry", crs=GEOMETRY_CRS)


def get_layer(
    feature_type: str,
    database_path: Path = GEOGRAPHY_DATABASE_PATH,
) -> gpd.GeoDataFrame:
    if feature_type not in FEATURE_TYPES:
        raise ValueError(f"Unsupported geography feature type: {feature_type}")
    path, modified_at = _file_signature(database_path)
    return _load_layer(feature_type, path, modified_at).copy()


@st.cache_data(show_spinner=False, max_entries=1)
def _load_country_metadata(
    database_path: str,
    modified_at: int,
) -> pd.DataFrame:
    del modified_at
    with closing(sqlite3.connect(database_path)) as connection:
        metadata = pd.read_sql_query('SELECT * FROM "records"', connection)
    required_columns = {
        "country_iso_a3",
        "name_en",
        "name_pl",
        "continent",
        "quiz_eligible",
    }
    missing_columns = required_columns.difference(metadata.columns)
    if missing_columns:
        raise ValueError(
            "Country metadata is missing required columns: "
            + ", ".join(sorted(missing_columns))
        )
    if metadata["country_iso_a3"].isna().any():
        raise ValueError("Every country metadata row must have an ISO-3 code.")
    if metadata["country_iso_a3"].duplicated().any():
        raise ValueError("Country metadata ISO-3 codes must be unique.")
    if metadata[["name_en", "name_pl", "continent"]].isna().any().any():
        raise ValueError("Country metadata names and continents must be present.")
    eligible_values = metadata["quiz_eligible"].astype(str).str.strip().str.casefold()
    if not eligible_values.isin({"true", "false", "1", "0"}).all():
        raise ValueError("Country metadata quiz_eligible values must be boolean.")
    metadata["quiz_eligible"] = eligible_values.map(
        {"true": True, "false": False, "1": True, "0": False}
    )
    return metadata


def load_country_metadata(
    database_path: Path = COUNTRY_METADATA_DATABASE_PATH,
) -> pd.DataFrame:
    path, modified_at = _file_signature(database_path)
    return _load_country_metadata(path, modified_at).copy()


@st.cache_data(show_spinner=False, max_entries=1)
def _load_country_shapes(
    database_path: str,
    modified_at: int,
) -> gpd.GeoDataFrame:
    del modified_at
    with closing(sqlite3.connect(database_path)) as connection:
        records = pd.read_sql_query('SELECT * FROM "records"', connection).to_dict(
            orient="records"
        )
    if not records:
        raise ValueError("Country shape database is empty.")

    missing_columns = set(_COUNTRY_SHAPE_COLUMNS).difference(records[0])
    if missing_columns:
        raise ValueError(
            "Country shape database is missing required columns: "
            + ", ".join(sorted(missing_columns))
        )
    for row_number, row in enumerate(records, start=2):
        if not row["name_en"] or not row["geometry"]:
            raise ValueError(
                f"Country shape data has an incomplete row at line {row_number}."
            )
        try:
            geometry = from_wkt(row["geometry"])
        except GEOSException as error:
            raise ValueError(
                f"Country shape data has invalid WKT at line {row_number}."
            ) from error
        if geometry.is_empty or geometry.geom_type not in {"Polygon", "MultiPolygon"}:
            raise ValueError(
                "Country shape data must contain polygon geometries "
                f"(line {row_number})."
            )
        if not geometry.is_valid:
            raise ValueError(
                f"Country shape data has an invalid polygon at line {row_number}."
            )
        row["geometry"] = geometry

    shapes = gpd.GeoDataFrame(
        records,
        geometry="geometry",
        crs=GEOMETRY_CRS,
    )
    if shapes["name_en"].duplicated().any():
        raise ValueError("Country shape English names must be unique.")
    return shapes


def _apply_country_shape_overrides(
    countries: gpd.GeoDataFrame,
    shapes: gpd.GeoDataFrame,
    source_name: str,
) -> gpd.GeoDataFrame:
    shapes_by_name = shapes.set_index("name_en").geometry
    updated = countries.copy()
    updated_geometries = updated.geometry.copy()
    overridden_indexes = []
    for index, name in updated["name_en"].items():
        shape_name = _COUNTRY_SHAPE_NAME_ALIASES.get(str(name), str(name))
        if shape_name in shapes_by_name.index:
            updated_geometries.at[index] = shapes_by_name[shape_name]
            overridden_indexes.append(index)

    updated = updated.set_geometry(updated_geometries)
    if overridden_indexes:
        updated.loc[overridden_indexes, "source_dataset"] = source_name
        updated.loc[overridden_indexes, "source_license"] = "not specified"
        updated.loc[overridden_indexes, "source_url"] = ""
    return updated


@st.cache_data(show_spinner=False, max_entries=1)
def _load_countries(
    database_path: str,
    modified_at: int,
    metadata_database_path: str,
    metadata_modified_at: int,
) -> gpd.GeoDataFrame:
    countries = _load_layer("country", database_path, modified_at)
    metadata = _load_country_metadata(
        metadata_database_path,
        metadata_modified_at,
    )
    metadata_by_iso3 = metadata.set_index("country_iso_a3")
    country_codes = countries["country_iso_a3"]
    missing_metadata = country_codes[~country_codes.isin(metadata_by_iso3.index)]
    if not missing_metadata.empty:
        raise ValueError(
            "Country metadata is missing ISO-3 codes: "
            + ", ".join(sorted(missing_metadata.astype(str).unique()))
        )

    for column in ("name_en", "name_pl", "continent", "quiz_eligible"):
        countries[column] = country_codes.map(metadata_by_iso3[column])

    mismatched_names = countries.loc[
        countries["name"].ne(countries["name_en"]),
        ["feature_id", "name", "name_en"],
    ]
    if not mismatched_names.empty:
        raise ValueError(
            "English country names do not match the Natural Earth metadata: "
            + ", ".join(mismatched_names["feature_id"].astype(str))
        )
    return countries


def get_countries(
    database_path: Path = GEOGRAPHY_DATABASE_PATH,
    metadata_database_path: Path = COUNTRY_METADATA_DATABASE_PATH,
) -> gpd.GeoDataFrame:
    resolved_database_path, database_modified_at = _file_signature(database_path)
    resolved_metadata_database_path, metadata_modified_at = _file_signature(
        metadata_database_path
    )
    return _load_countries(
        resolved_database_path,
        database_modified_at,
        resolved_metadata_database_path,
        metadata_modified_at,
    ).copy()


def get_quiz_countries(
    continent: str,
    database_path: Path = GEOGRAPHY_DATABASE_PATH,
    metadata_database_path: Path = COUNTRY_METADATA_DATABASE_PATH,
    country_shapes_database_path: Path | None = COUNTRY_SHAPES_DATABASE_PATH,
) -> gpd.GeoDataFrame:
    if continent not in CONTINENTS:
        raise ValueError(f"Unsupported continent: {continent}")
    countries = get_countries(database_path, metadata_database_path)
    quiz_countries = countries.loc[
        countries["continent"].eq(continent) & countries["quiz_eligible"]
    ]
    quiz_countries = quiz_countries.copy()
    if country_shapes_database_path is None:
        return quiz_countries

    resolved_shapes_path, shapes_modified_at = _file_signature(
        country_shapes_database_path
    )
    shapes = _load_country_shapes(
        resolved_shapes_path,
        shapes_modified_at,
    )
    return _apply_country_shape_overrides(
        quiz_countries,
        shapes,
        "User-provided world_coor.csv",
    )


def find_country_id_at_point(
    countries: gpd.GeoDataFrame,
    longitude: float,
    latitude: float,
) -> str | None:
    point = Point(longitude, latitude)
    matching_indexes = countries.sindex.query(point, predicate="intersects")
    if len(matching_indexes) == 0:
        return None
    matching_ids = countries.iloc[matching_indexes]["feature_id"].astype(str)
    return min(matching_ids)
