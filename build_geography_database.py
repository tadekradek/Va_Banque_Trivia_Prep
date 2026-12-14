#!/usr/bin/env python3
"""Build a unified, global geographic feature CSV for a Streamlit geography app.

The output is one row per geographic feature. Vector geometries are stored as
WKT in EPSG:4326 so that GeoPandas/Shapely can reconstruct them later.

Sources:
  - Natural Earth 1:10m cultural and physical vector datasets (public domain)
  - GeoNames cities15000 extract (CC BY 4.0; attribution required)

Example:
  python build_geography_database.py --out data/geography_database.csv --max-cities 15
"""
from __future__ import annotations

import argparse
import csv
import json
import math
import re
import sys
import unicodedata
import zipfile
from collections import defaultdict
from pathlib import Path
from typing import Any

import geopandas as gpd
import pandas as pd
import requests
from shapely.geometry.base import BaseGeometry
from shapely import to_wkt

NE_VERSION_CULTURAL = "5.1.1"
NE_VERSION_POPULATED = "5.1.2"
NE_VERSION_PHYSICAL = "5.0.0"
GEONAMES_LICENSE = "CC BY 4.0"
NE_LICENSE = "Public domain"
NE_BASE = "https://naturalearth.s3.amazonaws.com"
GN_BASE = "https://download.geonames.org/export/dump"

DOWNLOADS = {
    "countries": f"{NE_BASE}/10m_cultural/ne_10m_admin_0_countries.zip",
    "admin1": f"{NE_BASE}/10m_cultural/ne_10m_admin_1_states_provinces.zip",
    "populated_places": f"{NE_BASE}/10m_cultural/ne_10m_populated_places.zip",
    "rivers": f"{NE_BASE}/10m_physical/ne_10m_rivers_lake_centerlines.zip",
    "rivers_europe": f"{NE_BASE}/10m_physical/ne_10m_rivers_europe.zip",
    "rivers_north_america": f"{NE_BASE}/10m_physical/ne_10m_rivers_north_america.zip",
    "rivers_australia": f"{NE_BASE}/10m_physical/ne_10m_rivers_australia.zip",
    "lakes": f"{NE_BASE}/10m_physical/ne_10m_lakes.zip",
    "lakes_europe": f"{NE_BASE}/10m_physical/ne_10m_lakes_europe.zip",
    "lakes_north_america": f"{NE_BASE}/10m_physical/ne_10m_lakes_north_america.zip",
    "lakes_australia": f"{NE_BASE}/10m_physical/ne_10m_lakes_australia.zip",
    "elevation_points": f"{NE_BASE}/10m_physical/ne_10m_geography_regions_elevation_points.zip",
    "physical_regions": f"{NE_BASE}/10m_physical/ne_10m_geography_regions_polys.zip",
    "physical_region_points": f"{NE_BASE}/10m_physical/ne_10m_geography_regions_points.zip",
    "minor_islands": f"{NE_BASE}/10m_physical/ne_10m_minor_islands.zip",
    "geonames_cities": f"{GN_BASE}/cities15000.zip",
    "geonames_country_info": f"{GN_BASE}/countryInfo.txt",
    "geonames_admin1": f"{GN_BASE}/admin1CodesASCII.txt",
}

COLUMNS = [
    "feature_id", "feature_type", "feature_subtype", "name", "name_ascii", "name_local",
    "country_name", "country_iso_a2", "country_iso_a3", "country_iso_a3_list",
    "parent_feature_id", "parent_name", "admin_level", "admin1_name", "admin1_code",
    "is_capital", "capital_type", "population", "population_rank", "elevation_m",
    "area_km2", "length_km", "latitude", "longitude", "min_lon", "min_lat",
    "max_lon", "max_lat", "geometry_type", "geometry_wkt", "source_dataset",
    "source_version", "source_license", "source_url", "source_notes",
]


def norm_col(value: Any) -> str:
    return str(value).strip().lower() if value is not None else ""


def get_value(row: Any, *names: str, default: Any = None) -> Any:
    """Fetch a case-insensitive property from a pandas Series or dict."""
    keys = {norm_col(k): k for k in row.index} if hasattr(row, "index") else {norm_col(k): k for k in row.keys()}
    for name in names:
        key = keys.get(norm_col(name))
        if key is not None:
            value = row[key]
            if value is not None and not (isinstance(value, float) and math.isnan(value)):
                return value
    return default


def text_value(value: Any, default: str = "") -> str:
    if value is None:
        return default
    try:
        if pd.isna(value):
            return default
    except (TypeError, ValueError):
        pass
    return str(value).strip()


def int_value(value: Any) -> int | None:
    try:
        if value is None or pd.isna(value) or text_value(value) == "":
            return None
        return int(float(value))
    except (TypeError, ValueError, OverflowError):
        return None


def float_value(value: Any) -> float | None:
    try:
        if value is None or pd.isna(value) or text_value(value) == "":
            return None
        return float(value)
    except (TypeError, ValueError, OverflowError):
        return None


def normalise_name(name: str) -> str:
    s = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode("ascii")
    return re.sub(r"[^a-z0-9]+", " ", s.lower()).strip()


def download(url: str, path: Path) -> Path:
    if path.exists() and path.stat().st_size > 100:
        return path
    path.parent.mkdir(parents=True, exist_ok=True)
    print(f"Downloading {path.name} ...", flush=True)
    tmp = path.with_suffix(path.suffix + ".part")
    with requests.get(url, stream=True, timeout=(30, 180), headers={"User-Agent": "geography-database-builder/1.0"}) as response:
        response.raise_for_status()
        with open(tmp, "wb") as handle:
            for chunk in response.iter_content(chunk_size=1024 * 1024):
                if chunk:
                    handle.write(chunk)
    tmp.replace(path)
    return path


def download_all(cache_dir: Path) -> dict[str, Path]:
    result = {}
    for key, url in DOWNLOADS.items():
        name = url.rsplit("/", 1)[-1]
        result[key] = download(url, cache_dir / name)
    return result


def extract_shapefile(zip_path: Path, extract_root: Path) -> Path:
    target = extract_root / zip_path.stem
    marker = target / ".extracted"
    if marker.exists():
        shp = next(target.glob("*.shp"), None)
        if shp:
            return shp
    target.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(zip_path) as zf:
        zf.extractall(target)
    shp = next(target.glob("*.shp"), None)
    if shp is None:
        raise FileNotFoundError(f"No .shp file found inside {zip_path}")
    marker.write_text("ok", encoding="utf-8")
    return shp


def read_ne_layer(zip_path: Path, extract_root: Path) -> gpd.GeoDataFrame:
    shp = extract_shapefile(zip_path, extract_root)
    gdf = gpd.read_file(shp)
    if gdf.crs is None:
        gdf = gdf.set_crs("EPSG:4326")
    else:
        gdf = gdf.to_crs("EPSG:4326")
    gdf = gdf[gdf.geometry.notna()].copy()
    return gdf


def safe_geometry(geom: BaseGeometry | None) -> BaseGeometry | None:
    if geom is None or geom.is_empty:
        return None
    try:
        if not geom.is_valid:
            geom = geom.make_valid()
    except Exception:
        try:
            geom = geom.buffer(0)
        except Exception:
            return None
    return None if geom.is_empty else geom


def geometry_fields(geom: BaseGeometry) -> dict[str, Any]:
    geom = safe_geometry(geom)
    if geom is None:
        return {}
    minx, miny, maxx, maxy = geom.bounds
    # Label point is inside polygons; midpoint/centroid for lines.
    if geom.geom_type in ("Polygon", "MultiPolygon"):
        label = geom.representative_point()
    else:
        label = geom.centroid
    return {
        "geometry_type": geom.geom_type,
        "geometry_wkt": to_wkt(geom, rounding_precision=5, trim=True),
        "latitude": round(float(label.y), 6),
        "longitude": round(float(label.x), 6),
        "min_lon": round(float(minx), 6),
        "min_lat": round(float(miny), 6),
        "max_lon": round(float(maxx), 6),
        "max_lat": round(float(maxy), 6),
    }


def base_row(feature_id: str, feature_type: str, name: str, geom: BaseGeometry, **kwargs: Any) -> dict[str, Any]:
    out = {c: None for c in COLUMNS}
    out.update({"feature_id": feature_id, "feature_type": feature_type, "name": name})
    out.update(geometry_fields(geom))
    out.update(kwargs)
    return out


def make_country_maps(countries: gpd.GeoDataFrame):
    country_by_a3, country_by_a2 = {}, {}
    country_records = []
    for _, row in countries.iterrows():
        geom = safe_geometry(row.geometry)
        if geom is None:
            continue
        iso3 = text_value(get_value(row, "ADM0_A3", "ISO_A3", "SOV_A3"))
        if iso3 in ("", "-99", "None"):
            iso3 = text_value(get_value(row, "SOV_A3", "GU_A3"))
        iso2 = text_value(get_value(row, "ISO_A2"))
        name = text_value(get_value(row, "ADMIN", "NAME", "NAME_LONG"))
        rec = {"iso_a3": iso3, "iso_a2": iso2, "name": name, "geometry": geom}
        country_records.append(rec)
        if iso3:
            country_by_a3[iso3] = rec
        if iso2:
            country_by_a2[iso2] = rec
    return country_by_a3, country_by_a2, country_records


def country_codes_for_geometry(geom: BaseGeometry, country_records: list[dict[str, Any]], country_sindex) -> list[str]:
    if geom is None:
        return []
    try:
        candidates = country_sindex.query(geom, predicate="intersects")
        values = sorted({country_records[int(i)]["iso_a3"] for i in candidates if country_records[int(i)]["iso_a3"]})
        return values
    except Exception:
        return sorted({c["iso_a3"] for c in country_records if c["iso_a3"] and geom.intersects(c["geometry"])})


def add_country_rows(countries: gpd.GeoDataFrame, country_by_a3: dict, country_by_a2: dict) -> list[dict]:
    rows = []
    for _, src in countries.iterrows():
        geom = safe_geometry(src.geometry)
        if geom is None:
            continue
        iso3 = text_value(get_value(src, "ADM0_A3", "ISO_A3", "SOV_A3"))
        if iso3 in ("", "-99", "None"):
            iso3 = text_value(get_value(src, "SOV_A3", "GU_A3"))
        iso2 = text_value(get_value(src, "ISO_A2"))
        name = text_value(get_value(src, "ADMIN", "NAME", "NAME_LONG"), "Unknown country/area")
        feature_id = f"country:{iso3 or normalise_name(name).replace(' ', '-') }"
        row = base_row(
            feature_id, "country", name, geom,
            feature_subtype=text_value(get_value(src, "TYPE", "TYPE_EN", "FORMAL_EN")) or "country_or_area",
            country_name=name, country_iso_a2=iso2 or None, country_iso_a3=iso3 or None,
            country_iso_a3_list=json.dumps([iso3] if iso3 else []),
            parent_feature_id=None, parent_name=None, admin_level=0,
            source_dataset="Natural Earth Admin 0 countries", source_version=NE_VERSION_CULTURAL,
            source_license=NE_LICENSE,
            source_url="https://www.naturalearthdata.com/downloads/10m-cultural-vectors/",
            source_notes="Natural Earth default de facto worldview; contains countries and map areas, not only sovereign states.",
        )
        rows.append(row)
    return rows


def add_admin1_rows(admin1: gpd.GeoDataFrame, country_by_a3: dict, country_by_a2: dict) -> list[dict]:
    rows = []
    seen = set()
    for _, src in admin1.iterrows():
        geom = safe_geometry(src.geometry)
        if geom is None:
            continue
        name = text_value(get_value(src, "name", "name_en", "gn_name", "name_local"))
        parent_a3 = text_value(get_value(src, "adm0_a3", "sov_a3", "gu_a3"))
        country = country_by_a3.get(parent_a3, {})
        country_name = text_value(country.get("name")) or text_value(get_value(src, "admin", "sov0name"))
        iso2 = text_value(country.get("iso_a2"))
        admin_code = text_value(get_value(src, "iso_3166_2", "adm1_code", "postal", "code_hasc"))
        source_id = text_value(get_value(src, "adm1_code", "ne_id", "gn_id"))
        if not source_id:
            source_id = f"{parent_a3}:{normalise_name(name)}"
        fid = f"admin1:{source_id}"
        if fid in seen:
            fid = f"{fid}:{len(seen)}"
        seen.add(fid)
        row = base_row(
            fid, "admin1", name or "Unnamed administrative unit", geom,
            feature_subtype=text_value(get_value(src, "type_en", "type", "admin")) or "first_level_administrative_division",
            country_name=country_name or None, country_iso_a2=iso2 or None,
            country_iso_a3=parent_a3 or None,
            country_iso_a3_list=json.dumps([parent_a3] if parent_a3 else []),
            parent_feature_id=f"country:{parent_a3}" if parent_a3 else None,
            parent_name=country_name or None, admin_level=1,
            admin1_name=name or None, admin1_code=admin_code or None,
            source_dataset="Natural Earth Admin 1 states and provinces", source_version=NE_VERSION_CULTURAL,
            source_license=NE_LICENSE,
            source_url="https://www.naturalearthdata.com/downloads/10m-cultural-vectors/",
            source_notes="First-order internal divisions; coverage is not complete for every microstate or territory.",
        )
        rows.append(row)
    return rows


def read_geonames_country_info(path: Path) -> tuple[dict[str, dict], dict[str, str]]:
    by_iso2, capitals = {}, {}
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line or line.startswith("#"):
            continue
        parts = line.split("\t")
        if len(parts) < 6:
            continue
        iso2, iso3, country_name, capital = parts[0], parts[1], parts[4], parts[5]
        by_iso2[iso2] = {"iso_a2": iso2, "iso_a3": iso3, "name": country_name, "capital": capital}
        capitals[iso2] = capital
    return by_iso2, capitals


def read_admin1_names(path: Path) -> dict[str, str]:
    result = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        parts = line.split("\t")
        if len(parts) >= 2:
            result[parts[0]] = parts[1]
    return result


def read_geonames_cities(zip_path: Path, country_info: dict, admin1_names: dict) -> list[dict]:
    rows = []
    with zipfile.ZipFile(zip_path) as zf:
        txt_name = next(n for n in zf.namelist() if n.endswith(".txt"))
        with zf.open(txt_name) as raw:
            import io
            reader = csv.reader(io.TextIOWrapper(raw, encoding="utf-8"), delimiter="\t")
            for parts in reader:
                if len(parts) < 19 or parts[6] != "P":
                    continue
                feature_code = parts[7]
                if feature_code in {"PPLX", "PPLH"}:
                    continue
                geonameid = parts[0]
                country2 = parts[8]
                ctry = country_info.get(country2, {})
                admin1_code = parts[10]
                admin1_key = f"{country2}.{admin1_code}" if admin1_code else ""
                rows.append({
                    "feature_id": f"city:geonames:{geonameid}",
                    "name": parts[1], "name_ascii": parts[2], "latitude": float(parts[4]),
                    "longitude": float(parts[5]), "feature_code": feature_code,
                    "country_iso_a2": country2, "country_iso_a3": ctry.get("iso_a3", ""),
                    "country_name": ctry.get("name", ""), "admin1_code": admin1_code,
                    "admin1_name": admin1_names.get(admin1_key, ""),
                    "population": int_value(parts[14]) or 0,
                    "is_capital": feature_code == "PPLC",
                    "source_dataset": "GeoNames cities15000",
                })
    return rows


def city_rows(geonames: list[dict], populated: gpd.GeoDataFrame, country_by_a3: dict, country_by_a2: dict, max_cities: int) -> list[dict]:
    # GeoNames supplies population and stable geoname IDs. Natural Earth is used
    # to fill any missing national capital / major city records.
    candidates: dict[str, list[dict]] = defaultdict(list)
    known_name_coord: dict[str, set] = defaultdict(set)
    for city in geonames:
        iso3 = city.get("country_iso_a3") or ""
        if not iso3:
            continue
        key = normalise_name(city["name"])
        candidates[iso3].append(city)
        known_name_coord[iso3].add((key, round(city["latitude"], 1), round(city["longitude"], 1)))

    for _, src in populated.iterrows():
        geom = safe_geometry(src.geometry)
        if geom is None or geom.geom_type != "Point":
            continue
        iso3 = text_value(get_value(src, "adm0_a3", "sov_a3", "gu_a3"))
        if iso3 in ("", "-99"):
            continue
        name = text_value(get_value(src, "name", "nameascii"))
        if not name:
            continue
        is_capital = str(get_value(src, "adm0cap", default="0")).strip() in ("1", "1.0", "True", "true")
        lat, lon = float(geom.y), float(geom.x)
        dedupe = (normalise_name(name), round(lat, 1), round(lon, 1))
        # GeoNames is the primary population source so city ranks remain
        # comparable. Use Natural Earth only as a capital fallback, or when
        # GeoNames has no populated-place record at all for a country.
        existing = candidates.get(iso3, [])
        already_has_capital = any(p.get("is_capital") for p in existing)
        if dedupe in known_name_coord[iso3] or (existing and (not is_capital or already_has_capital)):
            continue
        country = country_by_a3.get(iso3, {})
        candidates[iso3].append({
            "feature_id": f"city:naturalearth:{normalise_name(name).replace(' ', '-')}-{lat:.3f}-{lon:.3f}",
            "name": name, "name_ascii": text_value(get_value(src, "nameascii")) or name,
            "latitude": lat, "longitude": lon, "country_iso_a2": country.get("iso_a2", ""),
            "country_iso_a3": iso3, "country_name": country.get("name", ""),
            "admin1_name": text_value(get_value(src, "adm1name", "adm1namealt")),
            "admin1_code": text_value(get_value(src, "adm1_code", "iso_3166_2")),
            "population": int_value(get_value(src, "pop_max")) or 0,
            "is_capital": is_capital, "feature_code": "NE_POPULATED_PLACE",
            "source_dataset": "Natural Earth populated places",
        })

    output = []
    for iso3, places in candidates.items():
        # Remove duplicates by stable ID, then by normalized name + nearby coords.
        deduped = {}
        spatial_names = set()
        for p in sorted(places, key=lambda x: (not x.get("is_capital", False), -(x.get("population") or 0))):
            name_key = normalise_name(p.get("name", ""))
            loc_key = (name_key, round(p.get("latitude", 0), 1), round(p.get("longitude", 0), 1))
            if loc_key in spatial_names:
                continue
            spatial_names.add(loc_key)
            deduped[p["feature_id"]] = p
        places = list(deduped.values())
        capitals = [p for p in places if p.get("is_capital")]
        ranked = sorted(places, key=lambda x: (-(x.get("population") or 0), not x.get("is_capital", False), x.get("name", "")))
        selected = ranked[:max_cities]
        if capitals and not any(p.get("is_capital") for p in selected):
            selected[-1] = sorted(capitals, key=lambda x: -(x.get("population") or 0))[0]
        selected = sorted({p["feature_id"]: p for p in selected}.values(), key=lambda x: (-(x.get("population") or 0), x.get("name", "")))
        for rank, p in enumerate(selected, start=1):
            geom = gpd.points_from_xy([p["longitude"]], [p["latitude"]])[0]
            row = base_row(
                p["feature_id"], "city", p["name"], geom,
                feature_subtype=p.get("feature_code") or "populated_place",
                name_ascii=p.get("name_ascii") or p["name"],
                country_name=p.get("country_name") or None,
                country_iso_a2=p.get("country_iso_a2") or None,
                country_iso_a3=iso3,
                country_iso_a3_list=json.dumps([iso3]),
                parent_feature_id=f"country:{iso3}", parent_name=p.get("country_name") or None,
                admin_level=None, admin1_name=p.get("admin1_name") or None,
                admin1_code=p.get("admin1_code") or None,
                is_capital=bool(p.get("is_capital")), capital_type="national" if p.get("is_capital") else None,
                population=p.get("population") or None, population_rank=rank,
                source_dataset=p.get("source_dataset") or "GeoNames cities15000",
                source_version="daily extract" if str(p.get("source_dataset", "")).startswith("GeoNames") else NE_VERSION_POPULATED,
                source_license=GEONAMES_LICENSE if str(p.get("source_dataset", "")).startswith("GeoNames") else NE_LICENSE,
                source_url="https://www.geonames.org/export/" if str(p.get("source_dataset", "")).startswith("GeoNames") else "https://www.naturalearthdata.com/downloads/10m-cultural-vectors/",
                source_notes=f"Population-based city shortlist; at most {max_cities} records per country. Capital is retained where identified.",
            )
            output.append(row)
    return output


def add_line_or_polygon_layer(gdf: gpd.GeoDataFrame, layer_name: str, feature_type: str, countries: list[dict], country_sindex, version: str, source_url: str, license_text: str = NE_LICENSE) -> list[dict]:
    rows = []
    seen = set()
    for idx, src in gdf.iterrows():
        geom = safe_geometry(src.geometry)
        if geom is None:
            continue
        name = text_value(get_value(src, "name", "name_en", "nameascii", "name_alt"))
        if not name:
            name = text_value(get_value(src, "featurecla", "featureclass")) or f"Unnamed {feature_type} {idx}"
        # Exact-geometry deduplication handles overlapping supplement files.
        geom_hash = geom.wkb_hex
        dedupe_key = (normalise_name(name), geom_hash)
        if dedupe_key in seen:
            continue
        seen.add(dedupe_key)
        codes = country_codes_for_geometry(geom, countries, country_sindex)
        first_country = countries[next((i for i, c in enumerate(countries) if c["iso_a3"] == codes[0]), 0)] if codes else {}
        source_id = text_value(get_value(src, "ne_id", "id")) or f"{idx}"
        fid = f"{feature_type}:{layer_name}:{source_id}"
        extra_elev = int_value(get_value(src, "elevation", "elev_m", "elev"))
        subtype = text_value(get_value(src, "featurecla", "feature_class", "type")) or layer_name
        row = base_row(
            fid, feature_type, name, geom,
            feature_subtype=subtype,
            country_name=first_country.get("name") if len(codes) == 1 else ("Multiple countries" if len(codes) > 1 else None),
            country_iso_a2=first_country.get("iso_a2") if len(codes) == 1 else None,
            country_iso_a3=codes[0] if len(codes) == 1 else None,
            country_iso_a3_list=json.dumps(codes),
            elevation_m=extra_elev,
            source_dataset=layer_name, source_version=version,
            source_license=license_text, source_url=source_url,
            source_notes="Country association is spatially inferred from intersection with Natural Earth country polygons; cross-border rivers can list multiple country codes.",
        )
        rows.append(row)
    return rows


def add_physical_point_rows(gdf: gpd.GeoDataFrame, layer_name: str, feature_type: str, countries: list[dict], country_sindex) -> list[dict]:
    rows = []
    for idx, src in gdf.iterrows():
        geom = safe_geometry(src.geometry)
        if geom is None or geom.geom_type != "Point":
            continue
        name = text_value(get_value(src, "name", "name_en", "nameascii"))
        if not name:
            continue
        codes = country_codes_for_geometry(geom, countries, country_sindex)
        first_country = next((c for c in countries if c["iso_a3"] in codes), {})
        elev = int_value(get_value(src, "elevation", "elev_m", "elev"))
        subtype = text_value(get_value(src, "featurecla", "feature_class", "type")) or layer_name
        ftype = feature_type
        if feature_type == "mountain_peak":
            subtype = subtype or "elevation_point"
        row = base_row(
            f"{ftype}:{layer_name}:{text_value(get_value(src, 'ne_id', 'id')) or idx}",
            ftype, name, geom,
            feature_subtype=subtype,
            country_name=first_country.get("name") if len(codes) == 1 else None,
            country_iso_a2=first_country.get("iso_a2") if len(codes) == 1 else None,
            country_iso_a3=codes[0] if len(codes) == 1 else None,
            country_iso_a3_list=json.dumps(codes), elevation_m=elev,
            source_dataset=layer_name, source_version=NE_VERSION_PHYSICAL,
            source_license=NE_LICENSE,
            source_url="https://www.naturalearthdata.com/downloads/10m-physical-vectors/",
            source_notes="Named physical/elevation point from Natural Earth; not a complete catalogue of all peaks.",
        )
        rows.append(row)
    return rows


def main() -> int:
    parser = argparse.ArgumentParser(description="Build one unified WKT-based world geography CSV.")
    parser.add_argument(
        "--out",
        default=str(Path("data") / "geography_database.csv"),
        help="Output CSV path",
    )
    parser.add_argument("--cache", default=".geography_cache", help="Download/extraction cache directory")
    parser.add_argument("--max-cities", type=int, default=15, help="Maximum city records per country (default: 15)")
    parser.add_argument("--skip-physical-regions", action="store_true", help="Skip named physical region polygons and label points")
    parser.add_argument("--skip-minor-islands", action="store_true", help="Skip Natural Earth minor island polygons")
    args = parser.parse_args()

    if args.max_cities < 1:
        parser.error("--max-cities must be at least 1")

    cache_dir = Path(args.cache)
    extract_root = cache_dir / "extracted"
    cache_dir.mkdir(parents=True, exist_ok=True)
    files = download_all(cache_dir)
    print("Reading Natural Earth layers ...", flush=True)

    countries_gdf = read_ne_layer(files["countries"], extract_root)
    admin1_gdf = read_ne_layer(files["admin1"], extract_root)
    populated_gdf = read_ne_layer(files["populated_places"], extract_root)
    country_by_a3, country_by_a2, country_records = make_country_maps(countries_gdf)
    country_geoms = gpd.GeoDataFrame(country_records, geometry="geometry", crs="EPSG:4326")
    country_sindex = country_geoms.sindex

    output_rows: list[dict] = []
    output_rows.extend(add_country_rows(countries_gdf, country_by_a3, country_by_a2))
    output_rows.extend(add_admin1_rows(admin1_gdf, country_by_a3, country_by_a2))

    print("Reading GeoNames city extract ...", flush=True)
    gn_country_info, _ = read_geonames_country_info(files["geonames_country_info"])
    gn_admin1 = read_admin1_names(files["geonames_admin1"])
    cities = read_geonames_cities(files["geonames_cities"], gn_country_info, gn_admin1)
    output_rows.extend(city_rows(cities, populated_gdf, country_by_a3, country_by_a2, args.max_cities))

    print("Combining rivers and lakes (including regional supplements) ...", flush=True)
    source_page = "https://www.naturalearthdata.com/downloads/10m-physical-vectors/"
    river_layers = ["rivers", "rivers_europe", "rivers_north_america", "rivers_australia"]
    lake_layers = ["lakes", "lakes_europe", "lakes_north_america", "lakes_australia"]

    rivers_all = []
    for key in river_layers:
        gdf = read_ne_layer(files[key], extract_root)
        if len(gdf):
            rivers_all.append(gdf)
    rivers = gpd.GeoDataFrame(pd.concat(rivers_all, ignore_index=True), crs="EPSG:4326")
    output_rows.extend(add_line_or_polygon_layer(rivers, "Natural Earth rivers and regional supplements", "river", country_records, country_sindex, NE_VERSION_PHYSICAL, source_page))

    lakes_all = []
    for key in lake_layers:
        gdf = read_ne_layer(files[key], extract_root)
        if len(gdf):
            lakes_all.append(gdf)
    lakes = gpd.GeoDataFrame(pd.concat(lakes_all, ignore_index=True), crs="EPSG:4326")
    output_rows.extend(add_line_or_polygon_layer(lakes, "Natural Earth lakes and regional supplements", "lake", country_records, country_sindex, NE_VERSION_PHYSICAL, source_page))

    print("Adding mountains, physical regions and islands ...", flush=True)
    peaks = read_ne_layer(files["elevation_points"], extract_root)
    output_rows.extend(add_physical_point_rows(peaks, "Natural Earth elevation points", "mountain_peak", country_records, country_sindex))

    if not args.skip_physical_regions:
        regions = read_ne_layer(files["physical_regions"], extract_root)
        output_rows.extend(add_line_or_polygon_layer(regions, "Natural Earth physical region polygons", "physical_region", country_records, country_sindex, NE_VERSION_PHYSICAL, source_page))
        region_points = read_ne_layer(files["physical_region_points"], extract_root)
        output_rows.extend(add_physical_point_rows(region_points, "Natural Earth physical region label points", "physical_feature_point", country_records, country_sindex))

    if not args.skip_minor_islands:
        islands = read_ne_layer(files["minor_islands"], extract_root)
        output_rows.extend(add_line_or_polygon_layer(islands, "Natural Earth minor islands", "island", country_records, country_sindex, NE_VERSION_PHYSICAL, source_page))

    df = pd.DataFrame(output_rows, columns=COLUMNS)
    # Normalize booleans and numeric columns for predictable CSV imports.
    df["is_capital"] = df["is_capital"].apply(lambda x: "true" if x is True else ("false" if x is False else ""))
    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    df.to_csv(out_path, index=False, encoding="utf-8", quoting=csv.QUOTE_MINIMAL, lineterminator="\n")

    counts = df.groupby("feature_type").size().sort_values(ascending=False)
    print("\nBuild complete")
    print(f"Output: {out_path.resolve()}")
    print(f"Total records: {len(df):,}")
    print(counts.to_string())
    print("\nGeometry CRS: EPSG:4326 (longitude/latitude); geometry_wkt is WKT.")
    print("Attribution: Natural Earth (public domain) + GeoNames (CC BY 4.0; attribution required).")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except requests.RequestException as exc:
        print(f"Download failed: {exc}", file=sys.stderr)
        raise SystemExit(2)
