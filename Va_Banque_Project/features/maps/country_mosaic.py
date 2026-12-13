import hashlib
import math
from pathlib import Path
from typing import Literal, TypedDict

import geopandas as gpd
import streamlit as st
import streamlit.components.v1 as components
from shapely.geometry import MultiPolygon, Polygon, box


_COUNTRY_POLYGON_BUTTONS = components.declare_component(
    "maps_country_polygon_buttons",
    path=str(Path(__file__).with_name("country_polygon_buttons")),
)
_EUROPE_BOUNDS = (-26.0, 29.0, 56.0, 72.0)
_EUROPE_CRS = "EPSG:3035"
_SVG_WIDTH = 1400
_SVG_HEIGHT = 850
_SVG_PADDING = 12
_SIMPLIFICATION_METRES = 8000
_PORTUGAL_MAINLAND_WESTERN_LIMIT = -12.0
_NORWAY_MAINLAND_WESTERN_LIMIT = 0.0
_SPAIN_MAINLAND_WESTERN_LIMIT = -10.0
MAP_SCALE_MIN = 0.5
MAP_SCALE_MAX = 3.0
HORIZONTAL_PAN_LIMIT = 500
VERTICAL_PAN_LIMIT = 350


class CountryMosaicEvent(TypedDict):
    event_type: Literal[
        "correct",
        "incorrect",
        "view",
        "close",
        "restart",
    ]
    event_sequence: int
    event_token: str
    feature_id: str | None
    scale: float
    horizontal_pan: int
    vertical_pan: int


def _geodataframe_cache_key(countries: gpd.GeoDataFrame) -> str:
    digest = hashlib.sha256()
    geometry_column = countries.geometry.name
    digest.update(str(countries.crs).encode("utf-8"))
    digest.update(repr(tuple(countries.index)).encode("utf-8"))
    for column in countries.columns:
        digest.update(str(column).encode("utf-8"))
        digest.update(b"\0")
    for row in countries.itertuples(index=False, name=None):
        for column, value in zip(countries.columns, row):
            if column == geometry_column:
                encoded_value = b"" if value is None else value.wkb
            else:
                encoded_value = str(value).encode("utf-8")
            digest.update(len(encoded_value).to_bytes(8, byteorder="big"))
            digest.update(encoded_value)
    return digest.hexdigest()


def _polygon_parts(geometry) -> list[Polygon]:
    if isinstance(geometry, Polygon):
        return [geometry]
    if hasattr(geometry, "geoms"):
        return [
            polygon
            for part in geometry.geoms
            for polygon in _polygon_parts(part)
        ]
    return []


def _polygonal_geometry(geometry, country_iso_a3: str):
    polygons = _polygon_parts(geometry)
    if country_iso_a3 == "PRT":
        polygons = [
            polygon
            for polygon in polygons
            if polygon.centroid.x >= _PORTUGAL_MAINLAND_WESTERN_LIMIT
        ]
    elif country_iso_a3 == "NOR":
        polygons = [
            polygon
            for polygon in polygons
            if polygon.centroid.x >= _NORWAY_MAINLAND_WESTERN_LIMIT
        ]
    elif country_iso_a3 == "ESP":
        polygons = [
            polygon
            for polygon in polygons
            if polygon.centroid.x >= _SPAIN_MAINLAND_WESTERN_LIMIT
        ]
    if not polygons:
        return None
    if len(polygons) == 1:
        return polygons[0]
    return MultiPolygon(polygons)


def _resolve_country_overlaps(countries: gpd.GeoDataFrame) -> gpd.GeoDataFrame:
    if countries.empty:
        return countries

    ordered = countries.assign(
        _mosaic_area=countries.geometry.area
    ).sort_values(
        ["_mosaic_area", "country_iso_a3"],
        kind="stable",
    )
    resolved_geometries = {}
    claimed_geometry = None
    for index, country in ordered.iterrows():
        geometry = country.geometry
        if claimed_geometry is not None:
            geometry = geometry.difference(claimed_geometry)
        if geometry.is_empty:
            raise ValueError(
                f"Overlap cleanup removed {country['name']} from the map."
            )
        if not geometry.is_valid:
            raise ValueError(
                f"Overlap cleanup produced invalid geometry for {country['name']}."
            )
        resolved_geometries[index] = geometry
        claimed_geometry = (
            geometry
            if claimed_geometry is None
            else claimed_geometry.union(geometry)
        )

    return countries.set_geometry(
        gpd.GeoSeries(
            [resolved_geometries[index] for index in countries.index],
            index=countries.index,
            crs=countries.crs,
        )
    )


@st.cache_data(show_spinner=False, max_entries=1)
def _prepare_europe_countries(
    _countries: gpd.GeoDataFrame,
    cache_key: str,
) -> gpd.GeoDataFrame:
    del cache_key
    countries = _countries
    if countries.crs is None:
        raise ValueError(
            "Country geometries must define a coordinate reference system."
        )

    clipped = countries.to_crs("EPSG:4326").copy()
    region = box(*_EUROPE_BOUNDS)
    clipped_geometries = gpd.GeoSeries(
        [
            _polygonal_geometry(
                geometry.intersection(region),
                country_iso_a3,
            )
            for geometry, country_iso_a3 in zip(
                clipped.geometry,
                clipped["country_iso_a3"],
            )
        ],
        index=clipped.index,
        crs="EPSG:4326",
    )
    visible_indexes = clipped_geometries[clipped_geometries.notna()].index
    clipped = clipped.loc[visible_indexes].copy()
    clipped = clipped.set_geometry(
        gpd.GeoSeries(
            clipped_geometries.loc[visible_indexes],
            index=visible_indexes,
            crs="EPSG:4326",
        )
    )
    projected = clipped.to_crs(_EUROPE_CRS)
    projected = _resolve_country_overlaps(projected)
    projected.geometry = projected.geometry.simplify_coverage(
        _SIMPLIFICATION_METRES
    )
    return projected


def prepare_europe_countries(countries: gpd.GeoDataFrame) -> gpd.GeoDataFrame:
    return _prepare_europe_countries(
        countries,
        _geodataframe_cache_key(countries),
    )


def _svg_point(
    longitude: float,
    latitude: float,
    min_x: float,
    min_y: float,
    scale: float,
    offset_x: float,
    offset_y: float,
) -> tuple[float, float]:
    x = offset_x + (longitude - min_x) * scale
    y = _SVG_HEIGHT - offset_y - (latitude - min_y) * scale
    return x, y


def _ring_to_svg_path(
    coordinates,
    min_x: float,
    min_y: float,
    scale: float,
    offset_x: float,
    offset_y: float,
) -> str:
    points = list(coordinates)
    if len(points) > 1 and points[0] == points[-1]:
        points.pop()
    if len(points) < 3:
        return ""

    first_x, first_y = _svg_point(
        points[0][0], points[0][1], min_x, min_y, scale, offset_x, offset_y
    )
    commands = [f"M{first_x:.1f},{first_y:.1f}"]
    for longitude, latitude, *_ in points[1:]:
        x, y = _svg_point(
            longitude, latitude, min_x, min_y, scale, offset_x, offset_y
        )
        commands.append(f"L{x:.1f},{y:.1f}")
    commands.append("Z")
    return " ".join(commands)


def _polygon_to_svg_path(
    polygon: Polygon,
    min_x: float,
    min_y: float,
    scale: float,
    offset_x: float,
    offset_y: float,
) -> str:
    rings = [polygon.exterior, *polygon.interiors]
    return " ".join(
        path
        for path in (
            _ring_to_svg_path(
                ring.coords,
                min_x,
                min_y,
                scale,
                offset_x,
                offset_y,
            )
            for ring in rings
        )
        if path
    )


@st.cache_data(show_spinner=False, max_entries=1)
def _country_svg_paths(
    _countries: gpd.GeoDataFrame,
    cache_key: str,
) -> list[dict[str, str]]:
    del cache_key
    countries = _countries
    if countries.empty:
        return []

    min_x, min_y, max_x, max_y = (
        float(value) for value in countries.total_bounds
    )
    if not all(math.isfinite(value) for value in (min_x, min_y, max_x, max_y)):
        raise ValueError("Europe country geometries have invalid map bounds.")
    if min_x >= max_x or min_y >= max_y:
        raise ValueError("Europe country geometries have empty map bounds.")

    scale = min(
        (_SVG_WIDTH - 2 * _SVG_PADDING) / (max_x - min_x),
        (_SVG_HEIGHT - 2 * _SVG_PADDING) / (max_y - min_y),
    )
    offset_x = (_SVG_WIDTH - (max_x - min_x) * scale) / 2
    offset_y = (_SVG_HEIGHT - (max_y - min_y) * scale) / 2

    ordered_countries = countries.assign(
        _mosaic_area=countries.geometry.area
    ).sort_values("_mosaic_area", ascending=False)
    paths = []
    for country in ordered_countries.itertuples(index=False):
        path = " ".join(
            _polygon_to_svg_path(
                polygon,
                min_x,
                min_y,
                scale,
                offset_x,
                offset_y,
            )
            for polygon in _polygon_parts(country.geometry)
        )
        if path:
            paths.append(
                {
                    "feature_id": str(country.feature_id),
                    "name": str(country.name),
                    "path": path,
                }
            )
    return paths


def render_country_mosaic(
    countries: gpd.GeoDataFrame,
    target_feature_id: str | None,
    target_country_name: str,
    progress: int,
    total: int,
    is_complete: bool,
    key: str,
    scale: float,
    horizontal_pan: int,
    vertical_pan: int,
) -> CountryMosaicEvent | None:
    path_source = countries[["feature_id", "name", "geometry"]]
    paths = _country_svg_paths(
        path_source,
        _geodataframe_cache_key(path_source),
    )
    click_event = _COUNTRY_POLYGON_BUTTONS(
        countries=paths,
        target_feature_id=target_feature_id,
        target_country_name=target_country_name,
        progress=progress,
        total=total,
        is_complete=is_complete,
        scale=scale,
        horizontal_pan=horizontal_pan,
        vertical_pan=vertical_pan,
        default=None,
        key=key,
    )
    if click_event is None:
        return None

    valid_ids = {country["feature_id"] for country in paths}
    if not isinstance(click_event, dict):
        raise ValueError("The country mosaic returned an invalid click event.")

    event_type = click_event.get("event_type")
    if not isinstance(event_type, str) or event_type not in {
        "correct",
        "incorrect",
        "view",
        "close",
        "restart",
    }:
        raise ValueError("The country mosaic returned an unknown event type.")
    event_sequence = click_event.get("event_sequence")
    if (
        not isinstance(event_sequence, int)
        or isinstance(event_sequence, bool)
        or event_sequence < 1
    ):
        raise ValueError("The country mosaic returned an invalid event sequence.")
    event_token = click_event.get("event_token")
    if not isinstance(event_token, str) or not event_token:
        raise ValueError("The country mosaic returned an invalid event token.")

    feature_id = click_event.get("feature_id")
    if event_type in {"correct", "incorrect"}:
        if not isinstance(feature_id, str) or feature_id not in valid_ids:
            raise ValueError(
                "The country mosaic returned an unknown country feature ID."
            )
    elif feature_id is not None and (
        not isinstance(feature_id, str) or feature_id not in valid_ids
    ):
        raise ValueError("The country mosaic returned an unknown country feature ID.")

    event_scale = click_event.get("scale")
    if (
        isinstance(event_scale, bool)
        or not isinstance(event_scale, (int, float))
        or not math.isfinite(event_scale)
        or not MAP_SCALE_MIN <= event_scale <= MAP_SCALE_MAX
    ):
        raise ValueError("The country mosaic returned an invalid map scale.")

    event_horizontal_pan = click_event.get("horizontal_pan")
    event_vertical_pan = click_event.get("vertical_pan")
    if (
        not isinstance(event_horizontal_pan, int)
        or isinstance(event_horizontal_pan, bool)
        or abs(event_horizontal_pan) > HORIZONTAL_PAN_LIMIT
        or not isinstance(event_vertical_pan, int)
        or isinstance(event_vertical_pan, bool)
        or abs(event_vertical_pan) > VERTICAL_PAN_LIMIT
    ):
        raise ValueError("The country mosaic returned invalid map pan values.")

    return {
        "event_type": event_type,
        "event_sequence": event_sequence,
        "event_token": event_token,
        "feature_id": feature_id,
        "scale": float(event_scale),
        "horizontal_pan": event_horizontal_pan,
        "vertical_pan": event_vertical_pan,
    }
