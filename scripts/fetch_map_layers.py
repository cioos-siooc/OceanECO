"""Build the map's reference layers as small static GeoJSON files the frontend
serves from front/public/layers/. Re-run to refresh; `--only NAME` builds one.

- protected_areas: marine protected and conserved areas, Canadian and US.
  ECCC's Canadian Protected and Conserved Areas Database (CPCAD), marine biome
  only (Open Government Licence - Canada), and NOAA's Marine Protected Areas
  Inventory (NOAA chart-tools mirror, one layer per agency; US public domain).
- aquaculture: DFO's current BC aquaculture licences, shellfish and marine
  finfish sites as points (Open Government Licence - Canada). Licence-holder
  names are left out: many are private individuals and the map doesn't need them.

    uv run python fetch_map_layers.py [--only protected_areas|aquaculture]

Protected-area outlines are repaired to valid (Multi)Polygons: the Area tab
offers them as named areas, and ClickHouse's pointInPolygon refuses invalid ones.
"""
import argparse
import csv
import io
import json
import re
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

import shapely
from shapely.geometry import mapping, shape

# config/app.ts MAP_BOUNDS
BBOX = (-126.4, 46.85, -121.3, 51.1)
OUT_DIR = Path(__file__).resolve().parent.parent / "front/public/layers"

CPCAD = "https://maps-cartes.ec.gc.ca/arcgis/rest/services/CWS_SCF/CPCAD/MapServer/0/query"
NOAA = "https://gis.charttools.noaa.gov/arcgis/rest/services/survey_priorities2_national/MPA_Inventory_Separates/MapServer/{}/query"
# NOAA layer id -> designation (the per-agency layers carry no type field).
NOAA_LAYERS = {
    0: "State marine protected area",
    1: "National Estuarine Research Reserve",
    4: "National Marine Sanctuary",
    5: "National park",
    6: "National Wildlife Refuge",
    7: "Federal fishery conservation area",
}
# Inventory entries whose polygon is mostly land; their marine strip lies in
# Olympic Coast National Marine Sanctuary, which is kept.
LAND_SITES = {"Olympic National Park"}
CPCAD_NO_TAKE = {1: "No-take", 2: "Partly no-take", 3: "Fishing not prohibited"}

AQUA = "https://api-proxy.edh-cde.dfo-mpo.gc.ca/catalogue/records/522d1b67-30d8-4a34-9b62-5da99b1035e6/attachments/{}"
AQUA_FILES = {
    "shellfish": "licence-permis-shell-conch-rpt-pac-dfo-mpo-aquaculture-eng.csv",
    "finfish": "license-permis-mer-mar-rpt-pac-dfo-mpo-aquaculture-eng.csv",
}


def get(url: str) -> bytes:
    with urllib.request.urlopen(url, timeout=300) as r:
        return r.read()


def query(url: str, **params) -> dict:
    base = {"outSR": 4326, "maxAllowableOffset": 0.0005, "geometryPrecision": 5, "f": "geojson",
            "geometry": ",".join(map(str, BBOX)), "geometryType": "esriGeometryEnvelope",
            "inSR": 4326, "spatialRel": "esriSpatialRelIntersects"}
    data = json.loads(get(f"{url}?{urllib.parse.urlencode(base | params)}"))
    if "error" in data or data.get("exceededTransferLimit") or data.get("properties", {}).get("exceededTransferLimit"):
        raise RuntimeError(f"{url}: {data.get('error') or 'truncated result'}")
    return data


def year(y) -> int | None:
    return int(y) if y and int(y) > 0 else None


def feature(geom, **props) -> dict:
    return {"type": "Feature", "geometry": geom, "properties": {k: v for k, v in props.items() if v not in (None, "")}}


def valid(geom: dict) -> dict:
    """The ArcGIS-generalized outline made valid on the 5-decimal grid it is written at."""
    g = shapely.set_precision(shapely.make_valid(shape(geom)), 1e-5)
    g = shapely.union_all([p for p in shapely.get_parts(g) if p.geom_type in ("Polygon", "MultiPolygon")])
    assert g.is_valid and not g.is_empty, geom
    return json.loads(json.dumps(mapping(g)), parse_float=lambda x: round(float(x), 5))


def common_names(species: str) -> str:
    """'Pacific oyster (Crassostrea gigas), Manila clam (…)' -> 'Pacific oyster, Manila clam'."""
    return re.sub(r"\s*\([^)]*\)", "", species or "").strip(" ,")


def protected_areas() -> list[dict]:
    out = []
    for f in query(CPCAD, where="BIOME='M'", outFields="NAME_E,TYPE_E,MGMT_E,NO_TAKE,ESTYEAR")["features"]:
        p = f["properties"]
        out.append(feature(
            valid(f["geometry"]), name=p["NAME_E"], designation=(p["TYPE_E"] or "").removeprefix("A - "),
            manager=p["MGMT_E"], fishing=CPCAD_NO_TAKE.get(p["NO_TAKE"]), year=year(p["ESTYEAR"]), country="CA",
        ))
    for layer, designation in NOAA_LAYERS.items():
        for f in query(NOAA.format(layer), where="1=1", outFields="site_name,mgmt_agen,fish_rstr,estab_yr")["features"]:
            p = f["properties"]
            if p["site_name"] in LAND_SITES:
                continue
            out.append(feature(
                valid(f["geometry"]), name=p["site_name"], designation=designation, manager=p["mgmt_agen"],
                fishing=None if p["fish_rstr"] in (None, "Restrictions Unknown") else p["fish_rstr"],
                year=year(p["estab_yr"]), country="US",
            ))
    return out


def aquaculture() -> list[dict]:
    out = []
    for kind, name in AQUA_FILES.items():
        for r in csv.DictReader(io.StringIO(get(AQUA.format(name)).decode("utf-8-sig"))):
            lon, lat = float(r["Longitude"]), float(r["Latitude"])
            if not (BBOX[0] <= lon <= BBOX[2] and BBOX[1] <= lat <= BBOX[3]):
                continue
            out.append(feature(
                {"type": "Point", "coordinates": [lon, lat]},
                name=r["Site Common Name"], kind=kind, species=common_names(r["Licensed Species"]),
                method=r.get("Culture Methods"), expires=r.get("Expiry Date") or r.get("Licence Expiry Date"),
            ))
    return out


LAYERS = {"protected_areas": protected_areas, "aquaculture": aquaculture}


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--only", choices=LAYERS)
    args = ap.parse_args()
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    for name, build in LAYERS.items():
        if args.only and name != args.only:
            continue
        features = build()
        assert features and all(f["properties"].get("name") for f in features), f"{name}: empty or unnamed features"
        out = OUT_DIR / f"{name}.geojson"
        # `fetched` is a GeoJSON foreign member recording the data's age.
        fc = {"type": "FeatureCollection", "fetched": datetime.now(timezone.utc).isoformat(timespec="seconds"), "features": features}
        out.write_text(json.dumps(fc, separators=(",", ":")))
        print(f"{name}: {len(features)} features -> {out} ({out.stat().st_size // 1024} KB)")


if __name__ == "__main__":
    main()
