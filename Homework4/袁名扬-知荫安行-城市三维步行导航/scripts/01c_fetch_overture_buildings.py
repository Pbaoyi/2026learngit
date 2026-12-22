# -*- coding: utf-8 -*-
"""
Step 1c: Precision HTTP-Range GeoParquet Extractor for Overture Maps (2026-10-21.0)
===================================================================================
Extracts 100% complete satellite-ML + multi-source 3D building footprints (`building`)
and 3D sub-structures (`building_part`) for Shanghai Jing'an - JuFuChang - Hengfu
directly from Overture Maps Azure Blob Storage using Parquet footer bbox pruning.

Downloads ONLY the ~1-2 matching row-groups (~3-8 MB) instead of the 200 GB planet!
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
import io
import json
import re
import time
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import pyarrow as pa
import pyarrow.parquet as pq
import shapely
from shapely.geometry import mapping

ROOT = Path(__file__).resolve().parent.parent
RAW_DIR = ROOT / "data" / "raw"
RAW_DIR.mkdir(parents=True, exist_ok=True)

RELEASE = "2026-10-21.0"
AZURE_CONTAINER = "https://overturemapswestus2.blob.core.windows.net/release"

# Fetch window (+200m buffer around 121.440..121.466, 31.212..31.232)
LON_MIN, LAT_MIN, LON_MAX, LAT_MAX = 121.4380, 31.2100, 121.4680, 31.2340


class HTTPRangeFile(io.RawIOBase):
    """Seekable read-only HTTP Range wrapper with 512 KB tail cache for instant Parquet footers."""

    def __init__(self, url: str, size: int, tail_bytes: int = 98304):
        self.url = url
        self.size = size
        self.pos = 0
        self._tail_start = max(0, size - tail_bytes)
        self._tail_buf = self._fetch_range(self._tail_start, size - 1)
        if len(self._tail_buf) >= 8 and self._tail_buf[-4:] == b"PAR1":
            footer_len = int.from_bytes(self._tail_buf[-8:-4], "little")
            needed = footer_len + 8
            if needed > len(self._tail_buf) and needed <= size:
                self._tail_start = size - needed
                self._tail_buf = self._fetch_range(self._tail_start, size - 1)
        self._block_start = -1
        self._block_buf = b""

    def _fetch_range(self, start: int, end: int) -> bytes:
        for attempt in range(3):
            try:
                req = urllib.request.Request(
                    self.url,
                    headers={"Range": f"bytes={start}-{end}", "User-Agent": "ShanghaiSpatialAnalysis/1.0"},
                )
                with urllib.request.urlopen(req, timeout=30) as resp:
                    return resp.read()
            except Exception:
                if attempt == 2:
                    raise
                time.sleep(0.5 * (attempt + 1))
        return b""

    def readable(self) -> bool:
        return True

    def seekable(self) -> bool:
        return True

    def seek(self, offset: int, whence: int = io.SEEK_SET) -> int:
        if whence == io.SEEK_SET:
            self.pos = offset
        elif whence == io.SEEK_CUR:
            self.pos += offset
        elif whence == io.SEEK_END:
            self.pos = self.size + offset
        self.pos = max(0, min(self.pos, self.size))
        return self.pos

    def tell(self) -> int:
        return self.pos

    def read(self, n: int = -1) -> bytes:
        if self.pos >= self.size:
            return b""
        if n is None or n < 0:
            n = self.size - self.pos
        end = min(self.size, self.pos + n) - 1
        length = end - self.pos + 1

        # Serve from pre-fetched tail buffer if completely inside tail
        if self.pos >= self._tail_start:
            off = self.pos - self._tail_start
            data = self._tail_buf[off : off + length]
            self.pos += len(data)
            return data

        # Serve from read-ahead block buffer if covered
        if self._block_start >= 0 and self._block_start <= self.pos and end < self._block_start + len(self._block_buf):
            off = self.pos - self._block_start
            data = self._block_buf[off : off + length]
            self.pos += len(data)
            return data

        # Fetch range (read at least 1 MB read-ahead for column chunks)
        fetch_end = min(self.size - 1, max(end, self.pos + 1048576 - 1))
        buf = self._fetch_range(self.pos, fetch_end)
        self._block_start = self.pos
        self._block_buf = buf
        data = buf[:length]
        self.pos += len(data)
        return data


def list_azure_parquet_blobs(prefix: str) -> List[Tuple[str, int]]:
    blobs = []
    marker = ""
    while True:
        q = f"{AZURE_CONTAINER}?restype=container&comp=list&prefix={prefix}"
        if marker:
            q += f"&marker={marker}"
        req = urllib.request.Request(q, headers={"User-Agent": "ShanghaiSpatialAnalysis/1.0"})
        with urllib.request.urlopen(req, timeout=25) as r:
            xml_bytes = r.read()
        root = ET.fromstring(xml_bytes)
        for b in root.findall(".//Blob"):
            name = b.findtext("Name") or ""
            clen = int(b.findtext("Properties/Content-Length") or "0")
            if name.endswith(".parquet") and clen > 0:
                blobs.append((f"{AZURE_CONTAINER}/{name}", clen))
        next_m = root.findtext("NextMarker")
        if not next_m:
            break
        marker = next_m
    return blobs


def inspect_blob_bbox(idx_url_size: Tuple[int, str, int]) -> Tuple[int, float, float, float, float, List[Tuple[str, int, int]]]:
    idx, url, size = idx_url_size
    hf = HTTPRangeFile(url, size, tail_bytes=98304)
    pf = pq.ParquetFile(pa.PythonFile(hf, mode="r"))
    md = pf.metadata

    col_map: Dict[str, int] = {}
    schema = md.schema
    for ci in range(len(schema)):
        path = schema.column(ci).path
        if path == "bbox.xmin":
            col_map["xmin"] = ci
        elif path == "bbox.xmax":
            col_map["xmax"] = ci
        elif path == "bbox.ymin":
            col_map["ymin"] = ci
        elif path == "bbox.ymax":
            col_map["ymax"] = ci

    hits = []
    f_xmin, f_xmax, f_ymin, f_ymax = 999.0, -999.0, 999.0, -999.0
    for rgi in range(md.num_row_groups):
        rg = md.row_group(rgi)
        if len(col_map) == 4:
            st_xmin = rg.column(col_map["xmin"]).statistics
            st_xmax = rg.column(col_map["xmax"]).statistics
            st_ymin = rg.column(col_map["ymin"]).statistics
            st_ymax = rg.column(col_map["ymax"]).statistics
            if st_xmin and st_xmax and st_ymin and st_ymax and st_xmin.has_min_max:
                f_xmin = min(f_xmin, st_xmin.min)
                f_xmax = max(f_xmax, st_xmax.max)
                f_ymin = min(f_ymin, st_ymin.min)
                f_ymax = max(f_ymax, st_ymax.max)
                if (
                    st_xmin.min <= LON_MAX
                    and st_xmax.max >= LON_MIN
                    and st_ymin.min <= LAT_MAX
                    and st_ymax.max >= LAT_MIN
                ):
                    hits.append((url, size, rgi))
    return idx, f_xmin, f_xmax, f_ymin, f_ymax, hits


def extract_overture_type(ov_type: str) -> List[dict]:
    out_file = RAW_DIR / f"overture_{ov_type}.geojson"
    if out_file.exists() and out_file.stat().st_size > 20_000:
        print(f"[SKIP] {out_file.name} already cached ({out_file.stat().st_size/1024:.1f} KB)")
        return json.loads(out_file.read_text(encoding="utf-8"))["features"]

    prefix = f"{RELEASE}/theme=buildings/type={ov_type}/"
    t0 = time.time()
    blobs = list_azure_parquet_blobs(prefix)
    n_blobs = len(blobs)
    print(f"[{ov_type}] Found {n_blobs} GeoParquet files on Azure. Running Hilbert coarse-to-fine search...")

    matching_rgs: List[Tuple[str, int, int]] = []
    checked = set()

    if n_blobs <= 64:
        probe_indices = list(range(n_blobs))
    else:
        stride = 12
        probe_indices = sorted(set(list(range(0, n_blobs, stride)) + [n_blobs - 1]))

    near_indices = set()
    with ThreadPoolExecutor(max_workers=24) as pool:
        futs = [pool.submit(inspect_blob_bbox, (i, blobs[i][0], blobs[i][1])) for i in probe_indices]
        for f in as_completed(futs):
            idx, xmin, xmax, ymin, ymax, hits = f.result()
            checked.add(idx)
            if hits:
                matching_rgs.extend(hits)
            # Check if within East Asia Hilbert neighborhood (+/- 12 deg)
            if xmin <= 133.0 and xmax >= 110.0 and ymin <= 42.0 and ymax >= 20.0:
                for nb in range(max(0, idx - 12), min(n_blobs, idx + 13)):
                    if nb not in checked:
                        near_indices.add(nb)

        if near_indices:
            print(f"[{ov_type}] Narrowed Hilbert window to {len(near_indices)} adjacent East-China files...")
            futs2 = [pool.submit(inspect_blob_bbox, (i, blobs[i][0], blobs[i][1])) for i in sorted(near_indices)]
            for f in as_completed(futs2):
                _, _, _, _, _, hits = f.result()
                if hits:
                    matching_rgs.extend(hits)

    print(f"[{ov_type}] Matched {len(matching_rgs)} row-group(s) in {time.time() - t0:.1f}s! Downloading slice...")

    features = []
    wanted_cols = ["id", "geometry", "bbox", "names", "subtype", "class", "height", "num_floors", "min_height", "sources"]
    for url, size, rgi in matching_rgs:
        hf = HTTPRangeFile(url, size, tail_bytes=524288)
        pf = pq.ParquetFile(pa.PythonFile(hf, mode="r"))
        avail = set(pf.schema_arrow.names)
        cols = [c for c in wanted_cols if c in avail]
        tbl = pf.read_row_group(rgi, columns=cols)

        # Fast Arrow/Python bbox filter before WKB decoding
        bboxes = tbl["bbox"].to_pylist()
        keep_indices = [
            i
            for i, bb in enumerate(bboxes)
            if bb
            and bb.get("xmin", 999) <= LON_MAX
            and bb.get("xmax", -999) >= LON_MIN
            and bb.get("ymin", 999) <= LAT_MAX
            and bb.get("ymax", -999) >= LAT_MIN
        ]
        if not keep_indices:
            continue

        sub = tbl.take(keep_indices)
        rows = sub.to_pylist()
        for row in rows:
            wkb = row.get("geometry")
            if not wkb:
                continue
            geom = shapely.from_wkb(wkb)
            if geom is None or geom.is_empty:
                continue
            names_obj = row.get("names") or {}
            primary_name = names_obj.get("primary", "") if isinstance(names_obj, dict) else ""
            srcs = row.get("sources") or []
            dataset_names = ",".join(sorted({s.get("dataset", "") for s in srcs if isinstance(s, dict)}))

            features.append({
                "type": "Feature",
                "properties": {
                    "id": row.get("id", ""),
                    "ov_type": ov_type,
                    "name": primary_name or "",
                    "subtype": row.get("subtype") or "",
                    "class": row.get("class") or "",
                    "height": row.get("height"),
                    "num_floors": row.get("num_floors"),
                    "min_height": row.get("min_height"),
                    "sources": dataset_names,
                },
                "geometry": mapping(geom),
            })

    fc = {"type": "FeatureCollection", "features": features}
    out_file.write_text(json.dumps(fc, ensure_ascii=False), encoding="utf-8")
    print(f"[{ov_type}] Extracted {len(features)} footprints ({out_file.stat().st_size/1024:.1f} KB) total in {time.time()-t0:.1f}s!")
    return features


def main():
    b_feats = extract_overture_type("building")
    bp_feats = extract_overture_type("building_part")
    print(f"Done! Overture buildings={len(b_feats)}, building_parts={len(bp_feats)}")


if __name__ == "__main__":
    main()
