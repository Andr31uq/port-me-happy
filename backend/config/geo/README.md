# Geography data for Port Me Happy!

Generated files: `../geo_ro.yaml` (counties + municipalities/towns) and `ro_counties.geojson` (42 county outlines, WGS84).

## Sources (accessed 2026-12-09)
Raw downloads are kept unchanged in `source/`.

| File | Origin | License |
|---|---|---|
| `source/counties.json`, `source/localities.json` | https://github.com/Gabrieldevro/romania-geo-data (`data/`), built from INS SIRUTA (https://data.gov.ro/dataset/siruta) | Code MIT (`source/LICENSE_romania-geo-data`); data OGL-ROU-1.0 (https://data.gov.ro/base/images/logoinst/OGL-ROU-1.0.pdf) |
| `source/geoBoundaries-ROU-ADM1_simplified.geojson`, `source/geoboundaries_meta.json` | geoBoundaries gbOpen ROU ADM1 (https://www.geoboundaries.org/api/current/gbOpen/ROU/ADM1/), original source World Bank (boundary year 2017) | CC BY 4.0 (attribution required) |

County plate codes come from the same `counties.json` (no second source needed).

## Processing notes
- Cities = SIRUTA types `municipiu` and `oraș` (written `oras` in YAML). The source lists Bucharest only as 6 sectors, so the municipality "București" (county `B`) is added by the script.
- Variants are lowercase, diacritics stripped; hyphenated names also get a space variant.
- Geometry: coordinates rounded to 4 decimals and simplified with Douglas-Peucker (0.004 deg). Shared borders are simplified independently, so tiny gaps/overlaps are possible. Fine for a choropleth, not for analysis.
- Feature properties are replaced by `code` and `name`, matching the YAML.

## Regenerate
```
python -I -X utf8 backend/config/geo/build_geo.py
```
Requires only the stdlib and pyyaml.
