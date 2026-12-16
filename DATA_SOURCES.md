# Data source inventory

| Layer | Source | Data / coverage | Licence / caveat | Official source |
|---|---|---|---|---|
| Countries | Natural Earth 1:10m Admin 0 | 258 country/map-area features; default de facto worldview | Public domain; includes more than sovereign countries and has disputed-boundary choices | https://www.naturalearthdata.com/downloads/10m-cultural-vectors/ |
| Europe quiz outlines | User-provided `data/world_coor.csv` | Simplified WKT outlines override 45 of the 51 Europe quiz countries; the remaining six use the Countries layer | Provenance and licence are not recorded in the supplied file; the app labels them as unspecified | Not recorded |
| Vabanque question domains | User-provided `data/vabanque_domains.csv` | 694 hierarchical domain records across levels 1–3; parent relationships use `parent_domain_id` | Provenance and licence are not recorded in the supplied file | Not recorded |
| Vabanque question types | User-provided `data/vabanque_question_types.csv` | 70 question types in 10 families; effective weights sum to 100% | Provenance and licence are not recorded in the supplied file | Not recorded |
| Vabanque answer types | User-provided `data/type_of_question.xlsx` | 114 category rows with 25 possible answer-type columns; column C matches level-2 domain names in the category database | Provenance and licence are not recorded in the supplied file | Not recorded |

These source files are kept outside the app folder in the git-ignored
repository-root `data/` directory. The Streamlit app reads imported SQLite
databases under `data/databases/`; `Va_Banque_Project/import_datasets.py`
performs the explicit import.
| First-level administrative units | Natural Earth 1:10m Admin 1 | More than 4,500 states, provinces and first-order divisions | Public domain; some microstates / territories have no ADM1 feature; not all subnational coverage is equally complete | https://www.naturalearthdata.com/downloads/10m-cultural-vectors/ |
| Cities | GeoNames `cities15000` | Populated places over 15,000 people plus capitals / administrative seats; at most 15 retained per country | CC BY 4.0; attribution required; population data are not perfectly comparable across national statistical systems | https://www.geonames.org/export/ |
| City fallback / labels | Natural Earth populated places | Admin-0 capitals and major cities/towns; used as a fallback where GeoNames is missing a capital/country city pool | Public domain; selection is cartographic, not a complete census ranking | https://www.naturalearthdata.com/downloads/10m-cultural-vectors/10m-populated-places/ |
| Rivers | Natural Earth 1:10m river/lake centerlines + regional supplements | Named, recognisable major river and drainage linework; includes Europe, North America and Australia supplements | Public domain; not every stream or watercourse | https://www.naturalearthdata.com/downloads/10m-physical-vectors/ |
| Lakes | Natural Earth 1:10m lakes/reservoirs + regional supplements | Named lakes/reservoir polygons | Public domain; not every lake; supplements improve regional detail | https://www.naturalearthdata.com/downloads/10m-physical-vectors/ |
| Mountain / elevation points | Natural Earth elevation points | Named elevation-point features | Public domain; not a full inventory of every peak | https://www.naturalearthdata.com/downloads/10m-physical-vectors/ |
| Physical-geography regions | Natural Earth geography regions | Named regional physical-geography polygons and points | Public domain; cartographic coverage | https://www.naturalearthdata.com/downloads/10m-physical-vectors/ |
| Minor islands | Natural Earth minor islands | Small island polygons (the source layer specifically targets small islands) | Public domain; not a replacement for full coastal / cadastral mapping | https://www.naturalearthdata.com/downloads/10m-physical-vectors/ |

## Optional high-detail hydrology (not part of the default CSV)

| Layer | Source | Scale | Licence / caveat | Official source |
|---|---|---|---|---|
| River network | HydroRIVERS / HydroSHEDS | About 8.5 million river reaches globally; catchment area >= 10 km² and/or average flow >= 0.1 m³/s | Free for scientific, educational and commercial use subject to the HydroSHEDS licence and attribution requirements; very large, and not a fully named river gazetteer | https://www.hydrosheds.org/products/hydrorivers |
| Lakes / reservoirs | HydroLAKES / HydroSHEDS | About 1.4 million lake/reservoir polygons, at least 10 ha | CC BY 4.0; global shapefile roughly 820 MB compressed, with much larger working/storage needs after extraction | https://www.hydrosheds.org/products/hydrolakes |
| More admin levels | geoBoundaries | Country-specific ADM0–ADM5 where available | Licence and attribution vary by boundary layer/source; review metadata for every layer | https://www.geoboundaries.org/api |

## Boundary worldview note

Natural Earth uses a default **de facto** display of many boundaries. Some political boundaries are disputed and different sources represent them differently. For a learning game, choose and document a consistent policy. Do not mix multiple boundary viewpoints silently.
