"""Extract a lightweight offline basemap from the workspace OpenStreetMap PBF."""

import json
from pathlib import Path

from osgeo import gdal, ogr


ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "Shanghai_OSM_20261128" / "shanghai-261128.osm.pbf"
OUTPUT = ROOT / "data" / "basemap.json"
MAJOR = {"motorway", "trunk", "primary", "secondary", "motorway_link", "trunk_link"}
LOCAL = {"tertiary", "residential", "unclassified", "secondary_link", "primary_link"}
GREEN = {"park", "garden", "nature_reserve", "recreation_ground", "golf_course"}


def classify(feature, layer):
    field = feature.GetField
    if layer == "lines":
        if field("waterway") in {"river", "canal"}:
            return "river" if field("waterway") == "river" else "canal"
        highway = field("highway")
        if highway in MAJOR:
            return "road"
        if highway in LOCAL:
            return "street"
        return None
    tags = field("other_tags") or ""
    if field("natural") in {"water", "bay"} or '"waterway"=>"riverbank"' in tags:
        return "water"
    if field("leisure") in GREEN or field("landuse") in {"forest", "grass", "recreation_ground"}:
        return "park"
    return None


def round_coords(coords):
    if coords and isinstance(coords[0], (int, float)):
        return [round(x, 5) for x in coords[:2]]
    return [round_coords(part) for part in coords]


def main():
    gdal.UseExceptions()
    gdal.SetConfigOption("OGR_INTERLEAVED_READING", "YES")
    dataset = ogr.Open(str(SOURCE))
    layers = {kind: [] for kind in ("water", "park", "river", "canal", "road", "street")}
    while True:
        feature, layer = dataset.GetNextFeature()
        if feature is None:
            break
        name = layer.GetName()
        if name not in {"lines", "multipolygons"}:
            continue
        kind = classify(feature, name)
        geometry = feature.GetGeometryRef()
        if not kind or geometry is None:
            continue
        if name == "multipolygons" and geometry.GetArea() < 0.0000018:
            continue
        simplified = geometry.SimplifyPreserveTopology(0.00007)
        if simplified is not None and not simplified.IsEmpty():
            geom = json.loads(simplified.ExportToJson())
            coords = round_coords(geom["coordinates"])
            if geom["type"] in {"LineString", "Polygon"}:
                layers[kind].append(coords)
            elif geom["type"] in {"MultiLineString", "MultiPolygon"}:
                layers[kind].extend(coords)
    OUTPUT.write_text(json.dumps(layers, separators=(",", ":")), encoding="utf-8")
    print({kind: len(items) for kind, items in layers.items()})


if __name__ == "__main__":
    main()
