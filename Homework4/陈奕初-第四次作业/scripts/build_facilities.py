"""Build station/line facility and entrance records from the local workbook."""

from collections import defaultdict
import json
from pathlib import Path, PurePosixPath
import re
import unicodedata
from xml.etree import ElementTree as ET
from zipfile import ZipFile

from build_walking import DATA, ROOT, blocks, deltas, dense_tags, fields, packed, signed, strings, tags_of, zigzag

WORKBOOK = ROOT / "Shanghai_metro_data" / "上海地铁车站服务设施_出入口信息.xlsx"
NS = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
REL = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id"
STATION_ALIASES = {"蟠祥路·国家会计学院": "国家会展中心",
                   "黄陂南路": "一大会址·黄陂南路", "新天地": "一大会址·新天地"}
CODE = r"(?:[东南西北]{0,2}[0-9]+[A-Z]?|[A-Z][0-9]*|[东南西北]{1,2})"
GATE_LIST = re.compile(rf"(?<![A-Z0-9])({CODE}(?:\s*[、和及/，]\s*{CODE})*)\s*(?:号)?(?:出入口|出口|入口|口)")


def normalized(value):
    return unicodedata.normalize("NFKC", value).strip()


def station_name(value):
    name = re.sub(r"\([0-9]+号线\)$", "", normalized(value)).removesuffix("地铁站")
    return STATION_ALIASES.get(name, name)


def line_ids(value):
    return set(re.findall(r"(\d+)号线", value)) | ({"PJ"} if "浦江线" in value else set())


def gate_code(value):
    text = re.sub(r"\s+", "", normalized(value)).upper()
    text = re.sub(r"(?:(?:号)?(?:出入口|出口|入口|口))(?:\([^)]*\))?$", "", text)
    return text if re.fullmatch(CODE, text) else ""


def mentioned_gates(value):
    text = normalized(value).upper()
    return {code.strip() for match in GATE_LIST.findall(text) for code in re.split(r"[、和及/，]", match)}


def workbook_sheets():
    with ZipFile(WORKBOOK) as archive:
        core = ET.fromstring(archive.read("xl/workbook.xml"))
        relationships = ET.fromstring(archive.read("xl/_rels/workbook.xml.rels"))
        targets = {element.get("Id"): element.get("Target") for element in relationships}
        shared = []
        if "xl/sharedStrings.xml" in archive.namelist():
            shared = ["".join(text.text or "" for text in cell.findall(".//m:t", NS))
                      for cell in ET.fromstring(archive.read("xl/sharedStrings.xml"))]
        result = {}
        for sheet in core.findall(".//m:sheet", NS):
            target = targets[sheet.get(REL)]
            path = target.lstrip("/") if target.startswith("/") else str(PurePosixPath("xl") / target)
            rows = []
            for row in ET.fromstring(archive.read(path)).findall(".//m:row", NS):
                cells = {}
                for cell in row.findall("m:c", NS):
                    value = cell.findtext("m:v", "", NS)
                    if cell.get("t") == "s" and value:
                        value = shared[int(value)]
                    if cell.get("t") == "inlineStr":
                        value = "".join(text.text or "" for text in cell.findall(".//m:t", NS))
                    if value:
                        cells[re.match(r"[A-Z]+", cell.get("r")).group()] = value.strip()
                if cells:
                    rows.append(cells)
            result[sheet.get("name")] = rows
    return result


def osm_entrances(stations):
    """Use named entrance nodes only when a matching OSM stop-area relation contains them."""
    points, memberships = {}, defaultdict(set)
    for block in blocks():
        table = strings(block)
        entrances = b"subway_entrance" in table
        stop_areas = b"stop_area" in table
        if not (entrances or stop_areas):
            continue
        parts = list(fields(block))
        meta = {key: item for key, item in parts if key in {17, 19, 20}}
        scale = meta.get(17, 100)
        dx, dy = signed(meta.get(20, 0)), signed(meta.get(19, 0))
        for group in (item for key, item in parts if key == 2):
            for kind, body in fields(group):
                if kind == 4 and stop_areas:
                    record = dict(fields(body))
                    tags = tags_of(record, table)
                    if tags.get(b"public_transport") != b"stop_area":
                        continue
                    name = station_name((tags.get(b"name:zh") or tags.get(b"name") or b"").decode())
                    if name in stations:
                        for node, typ in zip(deltas(record.get(9, b"")), packed(record.get(10, b""))):
                            if typ == 0:
                                memberships[node].add(name)
                if not entrances or kind not in {1, 2}:
                    continue
                record = dict(fields(body))
                rows = [(zigzag(record[1]), zigzag(record[9]), zigzag(record[8]), tags_of(record, table))] if kind == 1 else zip(
                    deltas(record[1]), deltas(record[9]), deltas(record[8]), dense_tags(record.get(10, b""), table))
                for node, x, y, tags in rows:
                    if tags.get(b"railway") != b"subway_entrance":
                        continue
                    code = gate_code((tags.get(b"ref") or tags.get(b"name:zh") or tags.get(b"name") or b"").decode())
                    if code:
                        points[node] = (code, round((x * scale + dx) / 1e9, 7), round((y * scale + dy) / 1e9, 7))
    for node, (code, lon, lat) in points.items():
        if len(memberships[node]) == 1:
            yield next(iter(memberships[node])), code, lon, lat


def build(graph, sheets):
    stations = graph["stations"]
    services = {name: {line.split("-")[0] for line in item["lines"]} for name, item in stations.items()}
    output = defaultdict(lambda: {"gates": {}, "lines": {}})

    def rows(sheet):
        for row in sheets[sheet][1:]:
            name = station_name(row.get("B", ""))
            lines = sorted(services.get(name, set()) & line_ids(row.get("C", "")))
            if lines:
                yield name, lines, row

    def line_records(name, lines):
        for line in lines:
            yield output[name]["lines"].setdefault(line, {"toilets": [], "lifts": []})

    for name, lines, row in rows("车站总览"):
        list(line_records(name, lines))
    for name, _, row in rows("出入口明细"):
        code = gate_code(row.get("D", ""))
        if not code:
            continue
        opened = row["F"] == "开放"
        current = output[name]["gates"].get(code)
        if current:
            current["open"] = current["open"] and opened
        else:
            label = re.sub(r"\(.*\)$", "", normalized(row["D"]))
            output[name]["gates"][code] = {"name": label, "open": opened, "locations": []}
    for name, lines, row in rows("卫生间明细"):
        if row["G"] != "开放":
            continue
        zone, location = row["E"], row["D"]
        record = {"name": location, "zone": zone, "accessible": row["F"].startswith("有"),
                  "gates": sorted(mentioned_gates(location) & output[name]["gates"].keys()) if zone != "费区内" else []}
        for line in line_records(name, lines):
            if record not in line["toilets"]:
                line["toilets"].append(record)
    closed = set()
    lifts = list(rows("无障碍电梯明细"))
    for name, lines, row in lifts:
        text = normalized(row["E"])
        number = re.match(r"^\d+\s*#", text)
        if row["F"] != "开放":
            for line in lines:
                closed.add((name, line, number.group() if number else text))
    for name, lines, row in lifts:
        text = normalized(row["E"])
        number = re.match(r"^\d+\s*#", text)
        if row["F"] != "开放" or "电梯" not in text or re.search("斜挂梯|爬楼机|扶梯", text.split("——")[0]):
            continue
        role = re.split(r"——|---|（|\(", text, maxsplit=1)[0]
        ground, platform = "地面" in role and ("站厅" in role or "站台" in role), "站台" in role and ("站厅" in role or "地面" in role)
        record = {"name": row["E"], "ground": ground, "platform": platform, "staff": "非自助" in text,
                  "gates": sorted(mentioned_gates(text) & output[name]["gates"].keys()) if ground else []}
        for line in lines:
            if (name, line, number.group() if number else text) not in closed:
                target = next(line_records(name, [line]))["lifts"]
                if record not in target:
                    target.append(record)
    for name, gates in graph.get("entrances", {}).items():
        for gate in gates:
            record = output[name]["gates"].get(gate_code(gate["name"]))
            if record is not None:
                record["locations"].append({key: gate[key] for key in ("lon", "lat", "entry", "exit")})
    osm_loaded = 0
    for name, code, lon, lat in osm_entrances(stations):
        record = output[name]["gates"].get(code)
        if record is not None and not record["locations"]:
            record["locations"].append({"lon": lon, "lat": lat, "entry": True, "exit": True})
            osm_loaded += 1
    return {name: record for name, record in output.items() if record["lines"] or record["gates"]}, osm_loaded


if __name__ == "__main__":
    graph = json.loads((DATA / "metro_graph.json").read_text(encoding="utf8"))
    sheets = workbook_sheets()
    output, osm_loaded = build(graph, sheets)
    as_of = next(re.search(r"\d{4}-\d{2}-\d{2}", row.get("A", "")).group() for row in sheets["图例说明"]
                 if re.search(r"\d{4}-\d{2}-\d{2}", row.get("A", "")))
    (DATA / "accessibility.json").write_text(json.dumps({"asOf": as_of, "stations": output},
        ensure_ascii=False, separators=(",", ":")), encoding="utf8")
    print(f"Stations {len(output)}; gates with coordinates {sum(bool(g['locations']) for s in output.values() for g in s['gates'].values())}; OSM additions {osm_loaded}")
