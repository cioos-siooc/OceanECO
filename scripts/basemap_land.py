"""Build the basemap's land fill with the rivers and lakes of BC and Washington
cut out, as two Mapbox-ready tilesets. See basemap_land.md.

    uv run python basemap_land.py [--work DIR] [--min-lake-ha 10]     # work dir: data/basemap_land

Every download is skipped when its file already exists; delete it to refresh.
"""
import argparse
import json
import os
import sqlite3
import subprocess
import urllib.parse
import urllib.request
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor
from pathlib import Path

import numpy as np
import shapely
from shapely.geometry import mapping, shape

GDAL_IMAGE = "ghcr.io/osgeo/gdal:ubuntu-full-latest"
TIPPECANOE_IMAGE = "metacollin/tippecanoe:latest"

OSM = "https://osmdata.openstreetmap.de/download/{}.zip"
OSM_DETAILED = "land-polygons-split-4326"
OSM_SIMPLE = "simplified-land-polygons-complete-3857"
# OSM's rivers end exactly on its coastline; FWA's stop short of it, which would leave land across river mouths.
OSM_EXTRACTS = {
    "osm_british-columbia": "https://download.geofabrik.de/north-america/canada/british-columbia-latest.osm.pbf",
    "osm_washington": "https://download.geofabrik.de/north-america/us/washington-latest.osm.pbf",
}
OSM_RIVER = """natural='water' AND other_tags LIKE '%"water"=>"river"%'"""
FWA = "https://openmaps.gov.bc.ca/geo/pub/wfs"
NHD = "https://hydro.nationalmap.gov/arcgis/rest/services/nhd/MapServer/{}/query"

# The detailed tileset's extent. Its edges are zoom-6 tile edges, which tile
# coordinates hold exactly, so it meets the world tileset without gap or overlap.
REGION = (-140.625, 45.08903556483103, -112.5, 61.60639637138628)
WASHINGTON = (-124.9, 45.5, -116.9, 49.05)
CELL = 0.25  # degrees; land is cut one cell at a time
REGION_MAX_ZOOM = 11  # ~3 m per tile unit at 49°N
WORLD_MAX_ZOOM = 8
MAX_TILE_BYTES = 500_000  # Mapbox's upload limit

NHD_BATCH = 100


def get(url: str, params: dict, post: bool = False) -> dict:
    query = urllib.parse.urlencode(params)
    request = urllib.request.Request(url, query.encode()) if post else f"{url}?{query}"
    for attempt in range(4):
        try:
            with urllib.request.urlopen(request, timeout=300) as r:
                data = json.load(r)
            if "error" in data:
                raise OSError(data["error"])
            return data
        except (OSError, ValueError):
            if attempt == 3:
                raise
    raise AssertionError


def docker(work: Path, image: str, *cmd: str) -> None:
    subprocess.run(["docker", "run", "--rm", "--user", f"{os.getuid()}:{os.getgid()}",
                    "-e", "CPL_TMPDIR=/tmp", "-v", f"{work}:/data", image, *cmd], check=True)


def download(url: str, target: Path) -> None:
    if not target.exists():
        part = target.with_name(f"{target.name}.part")
        subprocess.run(["curl", "-fL", "-C", "-", "--retry", "10", "--retry-all-errors", "-o", part, url], check=True)
        part.rename(target)


def to_geojson(work: Path, target: str, *args: str) -> None:
    """ogr2ogr to src/{target}.geojsonl; `args` end with the source and any layer name."""
    path = work / "src" / f"{target}.geojsonl"
    if not path.exists():
        part = path.with_suffix(".part")
        docker(work, GDAL_IMAGE, "ogr2ogr", "-f", "GeoJSONSeq", "-lco", "COORDINATE_PRECISION=6", "-select", "",
               f"/data/src/{part.name}", *args)
        if not part.stat().st_size:  # ogr2ogr can fail and still exit 0
            raise RuntimeError(f"ogr2ogr wrote nothing for {target}")
        part.rename(path)


def write_features(path: Path, geometries) -> None:
    """One GeoJSON feature per line, renamed into place once complete."""
    part = path.with_suffix(".part")
    with part.open("w") as f:
        for g in geometries:
            f.write(json.dumps({"type": "Feature", "properties": {}, "geometry": g}) + "\n")
    part.rename(path)


def read_features(path: Path) -> np.ndarray:
    with path.open() as f:
        return np.array([shape(json.loads(line)["geometry"]) for line in f], dtype=object)


def fetch_fwa(layer: str, cql: str | None) -> list[dict]:
    params = {"service": "WFS", "version": "2.0.0", "request": "GetFeature",
              "typeNames": f"pub:WHSE_BASEMAPPING.{layer}", "outputFormat": "application/json",
              "srsName": "EPSG:4326", "propertyName": "WATERBODY_POLY_ID,GEOMETRY",
              "sortBy": "WATERBODY_POLY_ID", "count": 1000}
    if cql:
        params["CQL_FILTER"] = cql
    first = get(FWA, params)
    total = first["numberMatched"]
    with ThreadPoolExecutor(3) as pool:
        pages = [first, *pool.map(lambda i: get(FWA, params | {"startIndex": i}), range(1000, total, 1000))]
    found = {f["id"]: f["geometry"] for p in pages for f in p["features"]}
    if len(found) != total:
        raise RuntimeError(f"{layer}: got {len(found)} of {total} features")
    return list(found.values())


def fetch_nhd(layer: int, where: str) -> list[dict]:
    ids = get(NHD.format(layer), {
        "where": where, "geometry": ",".join(map(str, WASHINGTON)), "geometryType": "esriGeometryEnvelope",
        "inSR": 4326, "returnIdsOnly": "true", "f": "json"})["objectIds"]

    def batch(i: int) -> list[dict]:
        wanted = ids[i:i + NHD_BATCH]
        features = get(NHD.format(layer), {
            "objectIds": ",".join(map(str, wanted)), "outFields": "OBJECTID", "outSR": 4326,
            "maxAllowableOffset": 0.00003, "geometryPrecision": 6, "f": "geojson"}, post=True)["features"]
        if len(features) != len(wanted):
            raise RuntimeError(f"NHD layer {layer}: got {len(features)} of {len(wanted)} features")
        return [f["geometry"] for f in features if f["geometry"]]

    with ThreadPoolExecutor(3) as pool:
        return [g for b in pool.map(batch, range(0, len(ids), NHD_BATCH)) for g in b]


def polygons(geometry) -> list:
    """The polygons of any geometry, without the lines and points an overlay can leave."""
    return [p for p in shapely.get_parts(shapely.get_parts(geometry)) if p.geom_type == "Polygon" and not p.is_empty]


def cut_cell(job: tuple) -> list[dict]:
    """One cell's land minus its water."""
    cell, land, water = job
    box = shapely.box(*cell)

    def clip(geometries):
        # An overlay on a fixed grid can't fail on near-coincident edges.
        return shapely.union_all(polygons(shapely.intersection(shapely.make_valid(geometries), box)), grid_size=1e-6)

    out = clip(land)
    if len(water):
        out = shapely.difference(out, clip(water), grid_size=1e-6)
    return [mapping(p) for p in polygons(out)]


def cut_region(land: np.ndarray, water: np.ndarray):
    land_tree, water_tree = shapely.STRtree(land), shapely.STRtree(water)
    w, s, e, n = REGION
    xs = np.append(np.arange(w, e, CELL), e)
    ys = np.append(np.arange(np.ceil(s / CELL) * CELL, n, CELL), n)
    ys = np.insert(ys, 0, s)

    def jobs():
        for x0, x1 in zip(xs, xs[1:]):
            for y0, y1 in zip(ys, ys[1:]):
                box = shapely.box(x0, y0, x1, y1)
                hit = land_tree.query(box, predicate="intersects")
                if len(hit):
                    yield (x0, y0, x1, y1), land[hit], water[water_tree.query(box, predicate="intersects")]

    with ProcessPoolExecutor(min(8, os.cpu_count() or 1)) as pool:
        for geometries in pool.map(cut_cell, jobs(), chunksize=8):
            yield from geometries


def tile(work: Path, name: str, max_zoom: int) -> None:
    docker(work, TIPPECANOE_IMAGE, "tippecanoe", "-q", "-f", "-o", f"/data/{name}.mbtiles", "-l", name, "-n", name,
           "-Z0", f"-z{max_zoom}", "--no-feature-limit", "--no-tile-size-limit", "--coalesce", "--reorder",
           f"/data/{name}.geojsonl")
    # tippecanoe would drop land to fit a limit, so check it instead.
    db = sqlite3.connect(work / f"{name}.mbtiles")
    count, largest = db.execute("SELECT count(*), max(length(tile_data)) FROM tiles").fetchone()
    db.close()
    if largest > MAX_TILE_BYTES:
        raise RuntimeError(f"{name}: largest tile is {largest:,} bytes, over Mapbox's {MAX_TILE_BYTES:,}")
    print(f"   {name}.mbtiles: {count:,} tiles, largest {largest / 1000:.0f} kB")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--work", type=Path, default=Path(__file__).resolve().parent.parent / "data/basemap_land")
    parser.add_argument("--min-lake-ha", type=float, default=10, help="smallest lake or reservoir to cut out")
    args = parser.parse_args()
    work = args.work.resolve()
    src = work / "src"
    src.mkdir(parents=True, exist_ok=True)

    print("== 1/5 OSM land polygons and extracts (~2.6 GB)")
    for name in (OSM_DETAILED, OSM_SIMPLE):
        download(OSM.format(name), src / f"{name}.zip")
    for name, url in OSM_EXTRACTS.items():
        download(url, src / f"{name}.osm.pbf")

    print("== 2/5 OSM to GeoJSON")
    to_geojson(work, OSM_DETAILED, "-spat", *map(str, REGION), f"/vsizip//data/src/{OSM_DETAILED}.zip/{OSM_DETAILED}")
    to_geojson(work, OSM_SIMPLE, "-t_srs", "EPSG:4326", f"/vsizip//data/src/{OSM_SIMPLE}.zip/{OSM_SIMPLE}")
    for name in OSM_EXTRACTS:
        to_geojson(work, f"{name}_rivers", "-where", OSM_RIVER, f"/data/src/{name}.osm.pbf", "multipolygons")

    print("== 3/5 Rivers and lakes")
    ha = args.min_lake_ha
    lakes = f"AREA_HA >= {ha}"
    sources = {
        "fwa_rivers": lambda: fetch_fwa("FWA_RIVERS_POLY", None),
        f"fwa_lakes_{ha:g}ha": lambda: fetch_fwa("FWA_LAKES_POLY", lakes),
        f"fwa_reservoirs_{ha:g}ha": lambda: fetch_fwa("FWA_MANMADE_WATERBODIES_POLY", lakes),
        # FTYPE 460 stream/river; 390 lake/pond, 436 reservoir; FCODE 46003, 46007 and 39001 are not perennial.
        "nhd_rivers": lambda: fetch_nhd(9, "ftype = 460 AND fcode NOT IN (46003, 46007)"),
        f"nhd_lakes_{ha:g}ha": lambda: fetch_nhd(
            12, f"ftype IN (390, 436) AND fcode <> 39001 AND areasqkm >= {ha / 100}"),
    }
    water = [read_features(src / f"{name}_rivers.geojsonl") for name in OSM_EXTRACTS]
    print(f"   osm rivers: {sum(map(len, water)):,}")
    for name, fetch in sources.items():
        path = src / f"{name}.geojsonl"
        if not path.exists():
            write_features(path, fetch())
        water.append(read_features(path))
        print(f"   {name}: {len(water[-1]):,}")

    print("== 4/5 Cut the water out of the land")
    write_features(work / "land_region.geojsonl",
                   cut_region(read_features(src / f"{OSM_DETAILED}.geojsonl"), np.concatenate(water)))
    world = shapely.make_valid(read_features(src / f"{OSM_SIMPLE}.geojsonl"))
    write_features(work / "land_world.geojsonl",
                   (mapping(p) for g in shapely.difference(world, shapely.box(*REGION)) for p in polygons(g)))

    print("== 5/5 Tiles")
    tile(work, "land_region", REGION_MAX_ZOOM)
    tile(work, "land_world", WORLD_MAX_ZOOM)
    print(f"Done. Upload the two .mbtiles in {work} to Mapbox (basemap_land.md).")


if __name__ == "__main__":
    main()
