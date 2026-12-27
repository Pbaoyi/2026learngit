"""Convert the curated dining export into the app's WGS84 POI format."""

import csv


def dining_points(source, project):
    result = []
    with open(source, encoding="utf-8-sig", newline="") as stream:
        for row in csv.DictReader(stream):
            category = row["dining_category"]
            lon, lat = project(*map(float, row["location"].split(",")))
            result.append({
                "n": row["name"], "c": category, "lon": round(lon, 6), "lat": round(lat, 6),
                "d": row["adname"], "address": row["address"], "cuisine": row["cuisine"],
                "s": int(row["importance_score"]),
                "visitMin": 35 if category == "cafe" or row["type"].startswith("餐饮服务;快餐厅;") else 45,
            })
    return result
