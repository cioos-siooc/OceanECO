# Basemap land fill

The map draws its land fill (`country-boundaries`) above the model raster, to give the raster a clean coastline. Mapbox's own country polygons have no rivers or lakes cut out, so they hide the Fraser and the model's values in it.

`basemap_land.py` builds a replacement: OSM land with the rivers and lakes of BC and Washington cut out, so the basemap's water and the model raster show through.

## Build

```bash
cd scripts && uv run python basemap_land.py      # work dir defaults to data/basemap_land
```

**Requirements:** Docker, with the `ghcr.io/osgeo/gdal:ubuntu-full-latest` and `metacollin/tippecanoe:latest` images, and about 5 GB free.

The first run downloads about 2.6 GB; after that a build takes about 2 minutes. Downloads are kept in `src/` and skipped when present; delete a file to refresh it. `--min-lake-ha` (default 10) is the smallest lake cut out.

**Output:** two tilesets, which meet at a zoom-6 tile edge:

| File | Covers | Zooms |
|---|---|---|
| `land_region.mbtiles` | 45.1–61.6°N, 140.6–112.5°W: detailed coast, water cut out in BC and Washington | 0–11 |
| `land_world.mbtiles` | Everywhere else: simplified coast, no water cut out | 0–8 |

## Swap it into the Mapbox style

The style in `MAP_STYLE` (`front/app/config/app.ts`) already has both layers. After a rebuild, replace the two tilesets in Studio; the steps below are for a new style.

Work on a duplicate of the style until it looks right.

1. In Mapbox Studio, upload both `.mbtiles` files as tilesets.
2. Point the `country-boundaries` layer at the `land_region` tileset. **Keep the layer's name**: the app inserts the model raster and satellite imagery beneath the layer with that id.
3. Add a fill layer named `land-world` from the `land_world` tileset, directly above `country-boundaries`.
4. **Publish** the style (the app never loads a draft) and point `MAP_STYLE` at it. `BASEMAP_PAINT`, in the same file, colours both layers by id and hides them under satellite imagery.
5. Keep the credits on the About page (`front/app/components/about/basemap.vue`) in step with the sources below.

## Sources

- Land: [OSM land polygons](https://osmdata.openstreetmap.de/data/land-polygons.html), © OpenStreetMap contributors, ODbL.
- River mouths: OSM river polygons from the [Geofabrik](https://download.geofabrik.de/north-america.html) BC and Washington extracts (ODbL). The Freshwater Atlas rivers stop short of OSM's coastline, which left a wedge of land across the Fraser at Steveston.
- BC: [Freshwater Atlas](https://www2.gov.bc.ca/gov/content/data/geographic-data-services/topographic-data/freshwater) rivers, lakes and man-made waterbodies. "Contains information licensed under the Open Government Licence – British Columbia."
- Washington: USGS National Hydrography Dataset, large scale; perennial rivers, lakes and reservoirs (public domain).

Streams the sources map as a single line, not two banks, are not cut out. Alberta, Alaska, Idaho and Oregon keep solid land, apart from water within about half a degree of Washington's southern border.
