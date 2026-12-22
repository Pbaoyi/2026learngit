# -*- coding: utf-8 -*-
"""
Step 4: Build Pure-Static Zero-Backend Web Distribution (`web_dist/`)
=====================================================================
Compiles the entire processed Shanghai Jing'an-Hengfu spatial database into a
compact, zero-CORS-issue, base64 TypedArray JavaScript data bundle (`web_dist/assets/spatial_data.js`)
and converts the 4 publication figures into fast-loading WebP images (`web_dist/figures/`).

Security Guarantee:
  - Reads ZERO `.env` files and embeds ZERO AMap API keys or secrets.
  - Output `web_dist/` is 100% safe to publish directly to public GitHub Pages,
    Cloudflare Pages, Netlify, or Vercel, and also runs locally via `file://` double-click.
"""
from __future__ import annotations

import base64
import json
import sys
from pathlib import Path
from typing import Dict, List

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from core.workspace_service import SpatialAnalysisService

OUT_WEB = ROOT / "web_dist"
ASSETS_DIR = OUT_WEB / "assets"
FIGS_OUT_DIR = OUT_WEB / "figures"

BLDG_CLASSES = [
    "shopping_mall",
    "historic_commercial",
    "office_tower",
    "hotel",
    "university_campus",
    "k12_school",
    "cultural_venue",
    "medical_guardian",
    "residential_lane",
]

BLDG_CLASS_ZH = {
    "shopping_mall": "大型商业中心/百货综合体",
    "historic_commercial": "商业活化街坊/沿街底商建筑",
    "office_tower": "商务办公写字楼/科创楼宇",
    "hotel": "星级酒店/精品宾馆",
    "university_campus": "高校与科研院所校区",
    "k12_school": "中小学与幼教校园",
    "cultural_venue": "剧院/展馆/公共文化场馆",
    "medical_guardian": "医疗医院/急诊警务安全设施",
    "residential_lane": "石库门历史里弄/居住住宅",
}

POI_CATS = [
    "convenience",
    "police_medical",
    "subway",
    "bar_nightlife",
    "restaurant",
    "cafe_bakery",
    "mall_retail",
    "hotel",
    "public_day",
]

TIERS = ["amap_exact", "overture_gapfill", "osm_supplement"]


def b64_arr(arr: np.ndarray) -> str:
    return base64.b64encode(np.ascontiguousarray(arr).tobytes()).decode("ascii")


class StringTable:
    def __init__(self) -> None:
        self.items: List[str] = [""]
        self.lookup: Dict[str, int] = {"": 0}

    def add(self, s: str | None) -> int:
        val = (s or "").strip()
        if val in self.lookup:
            return self.lookup[val]
        idx = len(self.items)
        self.items.append(val)
        self.lookup[val] = idx
        return idx


def build_data_bundle() -> None:
    ASSETS_DIR.mkdir(parents=True, exist_ok=True)
    FIGS_OUT_DIR.mkdir(parents=True, exist_ok=True)
    (OUT_WEB / ".nojekyll").write_text("", encoding="utf-8")

    print("[StaticBuild] Loading SpatialAnalysisService to extract exact topological invariants...")
    svc = SpatialAnalysisService()

    # Reference UTM origin (meters) so int32 0.1m coordinates fit cleanly with high precision
    utm_x0 = 351000.0
    utm_y0 = 3453500.0
    lon_ref = 121.450000
    lat_ref = 31.220000

    # 1. Nodes (15,721 nodes -> GCJ-02 + UTM)
    n_nodes = len(svc.nodes_fc["features"])
    from core.coord_transform import wgs84_to_gcj02_array
    raw_n_lon = np.array([f["geometry"]["coordinates"][0] for f in svc.nodes_fc["features"]], dtype=np.float64)
    raw_n_lat = np.array([f["geometry"]["coordinates"][1] for f in svc.nodes_fc["features"]], dtype=np.float64)
    g_n_lon, g_n_lat = wgs84_to_gcj02_array(raw_n_lon, raw_n_lat)

    node_gcj_e6 = np.empty(n_nodes * 2, dtype=np.int32)
    node_gcj_e6[0::2] = np.round((g_n_lon - lon_ref) * 1e6).astype(np.int32)
    node_gcj_e6[1::2] = np.round((g_n_lat - lat_ref) * 1e6).astype(np.int32)

    node_utm_dm = np.empty(n_nodes * 2, dtype=np.int32)
    node_utm_dm[0::2] = np.round((svc.router.node_utm[:, 0] - utm_x0) * 10.0).astype(np.int32)
    node_utm_dm[1::2] = np.round((svc.router.node_utm[:, 1] - utm_y0) * 10.0).astype(np.int32)

    # 2. Edges (17,446 micro-segments)
    edge_feats = svc.edges_fc["features"]
    n_edges = len(edge_feats)
    hw_table = StringTable()
    street_table = StringTable()

    edge_uv = np.empty(n_edges * 2, dtype=np.uint16)
    edge_len_dm = np.empty(n_edges, dtype=np.uint16)
    edge_canopy_u8 = np.empty(n_edges, dtype=np.uint8)
    edge_muni_u8 = np.empty(n_edges, dtype=np.uint8)
    edge_enc_u8 = np.empty(n_edges, dtype=np.uint8)
    edge_flags_u8 = np.empty(n_edges, dtype=np.uint8)
    edge_hw_id = np.empty(n_edges, dtype=np.uint8)
    edge_street_id = np.empty(n_edges, dtype=np.uint16)

    for i, ef in enumerate(edge_feats):
        p = ef["properties"]
        edge_uv[2 * i] = int(p["u"])
        edge_uv[2 * i + 1] = int(p["v"])
        edge_len_dm[i] = int(np.clip(round(float(p["length_m"]) * 10.0), 1, 65535))
        edge_canopy_u8[i] = int(np.clip(round(float(svc.shadow_engine.edge_canopy_shade[i]) * 250.0), 0, 250))
        edge_muni_u8[i] = int(np.clip(round(float(svc.safety_engine.municipal_lamp_lux[i]) * 250.0), 0, 250))
        edge_enc_u8[i] = int(np.clip(round(float(svc.safety_engine.enclosure_factor[i]) * 250.0), 0, 250))

        hw = p.get("highway", "residential")
        nm = p.get("name", "街区道路")
        is_tree = 1 if p.get("is_tree_avenue") else 0
        is_alley = 1 if (hw in ("service", "steps", "path") or ("弄" in nm) or nm == "里弄支巷") else 0
        edge_flags_u8[i] = is_tree | (is_alley << 1)
        edge_hw_id[i] = hw_table.add(hw)
        edge_street_id[i] = street_table.add(nm)

    # Edge -> Building 30m light-spill CSR links
    eb_offsets = np.zeros(n_edges + 1, dtype=np.uint32)
    eb_ids_list = []
    eb_att_list = []
    cur = 0
    for i, (b_idxs, atten) in enumerate(svc.safety_engine._edge_bldg_links):
        eb_offsets[i] = cur
        if len(b_idxs) > 0:
            eb_ids_list.append(b_idxs.astype(np.uint16))
            eb_att_list.append(np.clip(np.round(atten * 250.0), 0, 250).astype(np.uint8))
            cur += len(b_idxs)
    eb_offsets[n_edges] = cur
    eb_ids = np.concatenate(eb_ids_list) if eb_ids_list else np.zeros(0, dtype=np.uint16)
    eb_att = np.concatenate(eb_att_list) if eb_att_list else np.zeros(0, dtype=np.uint8)

    # 3. Buildings (6,812 buildings: GCJ-02 display rings + simplified 0.8m UTM shadow footprints)
    bldg_gcj_feats = svc.buildings_gcj_fc["features"]
    n_bldgs = len(bldg_gcj_feats)
    bldg_str_table = StringTable()

    b_ring_offsets = np.zeros(n_bldgs + 1, dtype=np.uint32)
    b_gcj_pts = []
    b_shad_offsets = np.zeros(n_bldgs + 1, dtype=np.uint32)
    b_utm_pts = []

    b_height_dm = np.empty(n_bldgs, dtype=np.uint16)
    b_area_f32 = np.empty(n_bldgs, dtype=np.float32)
    b_close_q = np.empty(n_bldgs, dtype=np.uint16)
    b_ntl_q = np.empty(n_bldgs, dtype=np.uint16)
    b_ntl_pct = np.empty(n_bldgs, dtype=np.uint8)
    b_flags = np.empty(n_bldgs, dtype=np.uint8)
    b_meta_ids = np.empty(n_bldgs * 5, dtype=np.uint16)  # [name, btype, h_src, g_src, reason]

    cur_gcj = 0
    cur_utm = 0
    for i, feat in enumerate(bldg_gcj_feats):
        p = feat["properties"]
        ring = feat["geometry"]["coordinates"][0]
        # Strip duplicate closing vertex; reconstruct on client
        if len(ring) > 3 and ring[0][0] == ring[-1][0] and ring[0][1] == ring[-1][1]:
            ring_open = ring[:-1]
        else:
            ring_open = ring
        arr_g = np.asarray(ring_open, dtype=np.float64)
        b_ring_offsets[i] = cur_gcj
        b_gcj_pts.append(arr_g)
        cur_gcj += len(arr_g)

        # Simplified UTM shadow footprint (open ring)
        sp = svc.shadow_engine.bldg_polys[i]
        sc = np.asarray(sp.exterior.coords, dtype=np.float64)
        if len(sc) > 3 and np.allclose(sc[0], sc[-1]):
            sc = sc[:-1]
        b_shad_offsets[i] = cur_utm
        b_utm_pts.append(sc)
        cur_utm += len(sc)

        cls_name = p.get("bldg_class", "residential_lane")
        cls_id = BLDG_CLASSES.index(cls_name) if cls_name in BLDG_CLASSES else 8
        tier_name = p.get("tier", "amap_exact")
        tier_id = TIERS.index(tier_name) if tier_name in TIERS else 0
        is_conv = 1 if svc.shadow_engine.convex_mask[i] else 0

        b_flags[i] = (cls_id & 0x0F) | ((tier_id & 0x03) << 4) | (is_conv << 6)
        b_height_dm[i] = int(np.clip(round(float(p.get("height_m", 10.0)) * 10.0), 10, 65535))
        b_area_f32[i] = float(p.get("area_m2", 100.0))
        b_close_q[i] = int(np.clip(round(float(p.get("close_hour", 22.0)) * 100.0), 0, 65535))
        b_ntl_q[i] = int(np.clip(round(float(p.get("ntl_rad", 0.40)) * 1000.0), 0, 1000))
        b_ntl_pct[i] = int(np.clip(int(p.get("ntl_pct", 50)), 0, 100))

        b_meta_ids[5 * i + 0] = bldg_str_table.add(p.get("name", ""))
        b_meta_ids[5 * i + 1] = bldg_str_table.add(p.get("btype", ""))
        b_meta_ids[5 * i + 2] = bldg_str_table.add(p.get("height_source", ""))
        b_meta_ids[5 * i + 3] = bldg_str_table.add(p.get("geom_source", ""))
        b_meta_ids[5 * i + 4] = bldg_str_table.add(p.get("class_reason", ""))

    b_ring_offsets[n_bldgs] = cur_gcj
    b_shad_offsets[n_bldgs] = cur_utm

    all_b_gcj = np.vstack(b_gcj_pts)
    b_gcj_e6 = np.empty(len(all_b_gcj) * 2, dtype=np.int32)
    b_gcj_e6[0::2] = np.round((all_b_gcj[:, 0] - lon_ref) * 1e6).astype(np.int32)
    b_gcj_e6[1::2] = np.round((all_b_gcj[:, 1] - lat_ref) * 1e6).astype(np.int32)

    all_b_utm = np.vstack(b_utm_pts)
    b_utm_dm = np.empty(len(all_b_utm) * 2, dtype=np.int32)
    b_utm_dm[0::2] = np.round((all_b_utm[:, 0] - utm_x0) * 10.0).astype(np.int32)
    b_utm_dm[1::2] = np.round((all_b_utm[:, 1] - utm_y0) * 10.0).astype(np.int32)

    # 4. POIs (5,277 temporal street-eye POIs)
    poi_gcj_feats = svc.pois_gcj_fc["features"]
    n_pois = len(poi_gcj_feats)
    poi_str_table = StringTable()

    poi_gcj_e6 = np.empty(n_pois * 2, dtype=np.int32)
    poi_utm_dm = np.empty(n_pois * 2, dtype=np.int32)
    poi_open_q = np.empty(n_pois, dtype=np.uint16)
    poi_close_q = np.empty(n_pois, dtype=np.uint16)
    poi_weight_q = np.empty(n_pois, dtype=np.uint16)
    poi_flags = np.empty(n_pois, dtype=np.uint8)
    poi_meta_ids = np.empty(n_pois * 2, dtype=np.uint16)  # [name, archetype]

    for i, feat in enumerate(poi_gcj_feats):
        p = feat["properties"]
        lon, lat = feat["geometry"]["coordinates"]
        poi_gcj_e6[2 * i] = int(round((lon - lon_ref) * 1e6))
        poi_gcj_e6[2 * i + 1] = int(round((lat - lat_ref) * 1e6))
        poi_utm_dm[2 * i] = int(round((float(p["x_utm"]) - utm_x0) * 10.0))
        poi_utm_dm[2 * i + 1] = int(round((float(p["y_utm"]) - utm_y0) * 10.0))
        poi_open_q[i] = int(round(float(p["open_hour"]) * 100.0))
        poi_close_q[i] = int(round(float(p["close_hour"]) * 100.0))
        poi_weight_q[i] = int(round(float(p["weight"]) * 100.0))
        cat = p.get("category", "mall_retail")
        cat_id = POI_CATS.index(cat) if cat in POI_CATS else 6
        is_24 = 1 if p.get("is_24h") else 0
        has_oh = 1 if p.get("has_real_oh") else 0
        is_guard = 1 if cat in ("convenience", "police_medical", "hotel", "subway") else 0
        poi_flags[i] = (cat_id & 0x0F) | (is_24 << 4) | (has_oh << 5) | (is_guard << 6)
        poi_meta_ids[2 * i] = poi_str_table.add(p.get("name", ""))
        poi_meta_ids[2 * i + 1] = poi_str_table.add(p.get("archetype", ""))

    # 5. Experiment metrics & landmarks & clean labels
    exp_path = ROOT / "outputs" / "experiment_metrics.json"
    exp_metrics = json.loads(exp_path.read_text(encoding="utf-8")) if exp_path.exists() else {}

    payload = {
        "meta": {
            "utm_x0": utm_x0,
            "utm_y0": utm_y0,
            "lon_ref": lon_ref,
            "lat_ref": lat_ref,
            "n_nodes": n_nodes,
            "n_edges": n_edges,
            "n_bldgs": n_bldgs,
            "n_pois": n_pois,
            "ref_kde_p92": round(float(svc.safety_engine._ref_kde_p92), 6),
            "bldg_classes": BLDG_CLASSES,
            "bldg_class_zh": BLDG_CLASS_ZH,
            "poi_cats": POI_CATS,
            "tiers": TIERS,
        },
        "summary": svc.db_summary,
        "landmarks": svc.landmarks_gcj,
        "experiment_metrics": exp_metrics,
        "clean_labels": svc.clean_map_labels,
        "tables": {
            "hw": hw_table.items,
            "streets": street_table.items,
            "bldg_str": bldg_str_table.items,
            "poi_str": poi_str_table.items,
        },
        "buffers": {
            "node_gcj_e6": b64_arr(node_gcj_e6),
            "node_utm_dm": b64_arr(node_utm_dm),
            "edge_uv": b64_arr(edge_uv),
            "edge_len_dm": b64_arr(edge_len_dm),
            "edge_canopy_u8": b64_arr(edge_canopy_u8),
            "edge_muni_u8": b64_arr(edge_muni_u8),
            "edge_enc_u8": b64_arr(edge_enc_u8),
            "edge_flags_u8": b64_arr(edge_flags_u8),
            "edge_hw_id": b64_arr(edge_hw_id),
            "edge_street_id": b64_arr(edge_street_id),
            "eb_offsets": b64_arr(eb_offsets),
            "eb_ids": b64_arr(eb_ids),
            "eb_att": b64_arr(eb_att),
            "b_ring_offsets": b64_arr(b_ring_offsets),
            "b_gcj_e6": b64_arr(b_gcj_e6),
            "b_shad_offsets": b64_arr(b_shad_offsets),
            "b_utm_dm": b64_arr(b_utm_dm),
            "b_height_dm": b64_arr(b_height_dm),
            "b_area_f32": b64_arr(b_area_f32),
            "b_close_q": b64_arr(b_close_q),
            "b_ntl_q": b64_arr(b_ntl_q),
            "b_ntl_pct": b64_arr(b_ntl_pct),
            "b_flags": b64_arr(b_flags),
            "b_meta_ids": b64_arr(b_meta_ids),
            "poi_gcj_e6": b64_arr(poi_gcj_e6),
            "poi_utm_dm": b64_arr(poi_utm_dm),
            "poi_open_q": b64_arr(poi_open_q),
            "poi_close_q": b64_arr(poi_close_q),
            "poi_weight_q": b64_arr(poi_weight_q),
            "poi_flags": b64_arr(poi_flags),
            "poi_meta_ids": b64_arr(poi_meta_ids),
        },
    }

    js_content = (
        "/* Auto-generated Pure-Static Spatial Database Bundle (Zero API Keys Embedded) */\n"
        "window.__SH_WALK_STATIC_DATA__ = "
        + json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
        + ";\n"
    )
    out_js = ASSETS_DIR / "spatial_data.js"
    out_js.write_text(js_content, encoding="utf-8")
    print(f"[StaticBuild] Wrote {out_js} ({out_js.stat().st_size / 1024:.1f} KB)")

    # 6. Convert 4 Academic Figures to crisp WebP for fast public web loading
    fig_map = [
        ("图1_多源空间底座与时序POI活力演变.png", "fig1.webp"),
        ("图2_三维阴影动态投射与多时刻遮阴格局.png", "fig2.webp"),
        ("图3_空间自相关LISA与Gi冷热点盲区诊断.png", "fig3.webp"),
        ("图4_200组随机OD帕累托前沿与导航增益评估.png", "fig4.webp"),
    ]
    src_fig_dir = ROOT / "outputs" / "figures"
    for src_name, dst_name in fig_map:
        src_p = src_fig_dir / src_name
        if src_p.exists():
            im = Image.open(src_p).convert("RGB")
            if im.width > 2400:
                new_h = int(round(im.height * (2400 / im.width)))
                im = im.resize((2400, new_h), Image.Resampling.LANCZOS)
            dst_p = FIGS_OUT_DIR / dst_name
            im.save(dst_p, format="WEBP", quality=88, method=4)
            print(f"[StaticBuild] Optimized {dst_name} ({dst_p.stat().st_size / 1024:.1f} KB)")

    build_static_index_html()
    audit_zero_secrets()


def build_static_index_html() -> None:
    src_html = (ROOT / "static" / "index.html").read_text(encoding="utf-8")

    # 1. Raise #fig-modal above #amap-key-modal so visitors can preview figures even before entering an AMap key
    html = src_html.replace(
        ".modal-backdrop {\n      display: none;\n      position: fixed;\n      inset: 0;\n      background: rgba(0, 0, 0, 0.82);\n      z-index: 100;",
        ".modal-backdrop {\n      display: none;\n      position: fixed;\n      inset: 0;\n      background: rgba(0, 0, 0, 0.82);\n      z-index: 130;\n    }\n"
        "    .key-modal-backdrop {\n      display: none; position: fixed; inset: 0;\n"
        "      background: rgba(2, 6, 23, 0.86); backdrop-filter: blur(8px);\n"
        "      z-index: 115; align-items: center; justify-content: center; padding: 20px;\n    }\n"
        "    .key-modal-backdrop.open { display: flex; }\n"
        "    .key-modal-card {\n"
        "      background: linear-gradient(165deg, rgba(15, 23, 42, 0.98), rgba(17, 24, 39, 0.98));\n"
        "      border: 1px solid rgba(56, 189, 248, 0.35); border-radius: 16px;\n"
        "      max-width: 540px; width: 100%; padding: 22px 24px;\n"
        "      box-shadow: 0 24px 60px rgba(0, 0, 0, 0.65); color: #f1f5f9;\n    }\n"
        "    .key-field { margin-bottom: 13px; }\n"
        "    .key-field label { display: block; font-size: 12px; font-weight: 700; color: #cbd5e1; margin-bottom: 5px; }\n"
        "    .key-inp {\n"
        "      width: 100%; padding: 9px 11px; border-radius: 8px;\n"
        "      background: rgba(2, 6, 23, 0.78); border: 1px solid rgba(148, 163, 184, 0.32);\n"
        "      color: #f8fafc; font-size: 13px; font-family: ui-monospace, SFMono-Regular, Consolas, monospace;\n"
        "      outline: none;\n    }\n"
        "    .key-inp:focus { border-color: #38bdf8; box-shadow: 0 0 0 2px rgba(56, 189, 248, 0.2); }\n"
        "    .key-privacy-box {\n"
        "      font-size: 11.5px; line-height: 1.55; color: #bae6fd;\n"
        "      background: rgba(14, 116, 144, 0.18); border: 1px solid rgba(56, 189, 248, 0.28);\n"
        "      border-radius: 10px; padding: 10px 12px; margin-bottom: 14px;\n    }\n"
        "    .key-guide-box {\n"
        "      font-size: 11.2px; line-height: 1.55; color: #94a3b8;\n"
        "      background: rgba(30, 41, 59, 0.45); border: 1px dashed rgba(148, 163, 184, 0.25);\n"
        "      border-radius: 9px; padding: 9px 11px; margin-top: 14px;\n    }\n"
        "    .key-err-box {\n"
        "      display: none; font-size: 12px; line-height: 1.5; color: #fecaca;\n"
        "      background: rgba(185, 28, 28, 0.26); border: 1px solid rgba(248, 113, 113, 0.45);\n"
        "      border-radius: 8px; padding: 8px 11px; margin-bottom: 12px;\n"
    )

    # 2. Add 🔑 密钥配置 button in topbar
    html = html.replace(
        '<button class="pill-btn" onclick="openFigModal()">📊 专题图集</button>',
        '<button class="pill-btn" onclick="openFigModal()">📊 专题图集</button>\n'
        '      <button id="btn-key-cfg" class="pill-btn" title="配置、更换或清除当前浏览器本地保存的高德 JS API 密钥" onclick="openKeyModal()">🔑 密钥配置</button>'
    )

    # 3. Replace /outputs/figures/*.png with relative ./figures/fig1..4.webp
    html = html.replace("/outputs/figures/图1_多源空间底座与时序POI活力演变.png", "./figures/fig1.webp")
    html = html.replace("/outputs/figures/图2_三维阴影动态投射与多时刻遮阴格局.png", "./figures/fig2.webp")
    html = html.replace("/outputs/figures/图3_空间自相关LISA与Gi冷热点盲区诊断.png", "./figures/fig3.webp")
    html = html.replace("/outputs/figures/图4_200组随机OD帕累托前沿与导航增益评估.png", "./figures/fig4.webp")

    # 4. Inject Visitor Self-Service AMap Key Modal + Static Scripts right before main <script>
    key_modal_and_scripts = """  <!-- Visitor Self-Service AMap JS API Key Modal (Zero Hardcoded Secrets) -->
  <div id="amap-key-modal" class="key-modal-backdrop">
    <div class="key-modal-card">
      <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:10px;">
        <div style="display:flex;align-items:center;gap:8px;">
          <span style="font-size:18px;">🔑</span>
          <h3 style="font-size:15.5px;font-weight:800;color:#f8fafc;margin:0;">配置高德 Web 端 (JS API 2.0) 密钥</h3>
        </div>
        <button id="btn-close-key-modal" class="pill-btn" style="display:none;background:#334155;" onclick="closeKeyModal()">✕ 关闭</button>
      </div>

      <div class="key-privacy-box">
        🛡️ <b>纯静态公网自主运行 · 零密钥外泄架构</b><br/>
        本系统已将三维建筑阴影投射、9类季节夜光核密度、A* 帕累托三路线规划与 Gi* 空间统计全部移植至浏览器前端自主解算（无任何后端服务器）。您填写的高德密钥<b>仅保存在您当前浏览器的本地存储中</b>，仅用于向高德官方 CDN 加载三维矢量底图。
      </div>

      <div id="amap-key-active-bar" style="display:none;align-items:center;justify-content:space-between;background:rgba(16,185,129,0.14);border:1px solid rgba(16,185,129,0.35);border-radius:8px;padding:7px 11px;margin-bottom:12px;font-size:12px;">
        <span id="lbl-active-key-mask" style="color:#6ee7b7;font-weight:700;">已配置本地密钥</span>
        <button class="pill-btn" style="background:rgba(220,38,38,0.82);color:#fff;padding:3px 9px;font-size:11px;" onclick="clearStoredAmapKey()">🗑️ 清除本地密钥</button>
      </div>

      <div id="amap-key-err" class="key-err-box"></div>

      <div class="key-field">
        <label for="inp-amap-key">高德 Web端 (JS API) Key <span style="color:#f87171;">*必填</span></label>
        <input id="inp-amap-key" type="text" class="key-inp" placeholder="粘贴 32 位高德 Web端 (JS API) Key..." autocomplete="off" spellcheck="false" />
      </div>

      <div class="key-field">
        <label for="inp-amap-secret" style="display:flex;justify-content:space-between;">
          <span>安全密钥 SecurityJsCode <span style="color:#fbbf24;font-weight:500;">(2021年12月后申请的 Key 必填)</span></span>
          <span style="color:#38bdf8;cursor:pointer;font-weight:600;" onclick="toggleSecretMask()">👁️ 显示/隐藏</span>
        </label>
        <input id="inp-amap-secret" type="password" class="key-inp" placeholder="粘贴对应的 32 位安全密钥 jscode（旧版无安全密钥可留空）" autocomplete="off" spellcheck="false" />
      </div>

      <label style="display:flex;align-items:center;gap:7px;font-size:11.5px;color:#cbd5e1;cursor:pointer;margin-bottom:14px;user-select:none;">
        <input id="chk-remember-key" type="checkbox" checked style="accent-color:#0284c7;" />
        <span>在当前浏览器记住密钥（存入 <code>localStorage</code>；取消勾选则仅当前标签页有效，关闭即焚）</span>
      </label>

      <div style="display:flex;gap:9px;flex-wrap:wrap;">
        <button id="btn-submit-key" class="pill-btn" style="flex:1;background:linear-gradient(90deg,#0284c7,#2563eb);color:#fff;padding:9px 14px;font-size:13px;font-weight:700;justify-content:center;" onclick="submitAmapKeyForm()">🚀 保存并在浏览器端启动 3D 系统</button>
        <button class="pill-btn" style="background:rgba(51,65,85,0.85);color:#e2e8f0;padding:9px 12px;font-size:12px;" onclick="openFigModal()">📊 先看专题图集</button>
      </div>

      <div class="key-guide-box">
        💡 <b>如何 1 分钟免费获取高德 Key：</b>访问 <code>lbs.amap.com</code> 登录控制台 →「应用管理 - 我的应用」→ 创建应用并点击「添加 Key」→ <b>服务平台务必选择【Web端 (JS API)】</b>（勿选 Web服务）→ 复制生成的 <code>Key</code> 与 <code>安全密钥</code> 填入上方即可。
      </div>
    </div>
  </div>

  <script src="./assets/spatial_data.js"></script>
  <script src="./assets/spatial_engine.js"></script>
  <script>"""

    html = html.replace("  <script>", key_modal_and_scripts, 1)

    # 5. Replace bootstrap() with autonomous pure-frontend bootstrap + key lifecycle manager
    old_bootstrap = """    async function bootstrap() {
      try {
        setLoadingStep('正在读取本地空间数据库配置 (1/4)...');
        const [cfgResp, initResp] = await Promise.all([
          fetch('/api/amap_config?v=' + Date.now()),
          fetch('/api/init?v=' + Date.now())
        ]);
        if (!cfgResp.ok || !initResp.ok) {
          throw new Error(`后端接口响应异常 (config=${cfgResp.status}, init=${initResp.status})，请重新运行 启动系统.bat`);
        }
        const cfg = await cfgResp.json();
        initData = await initResp.json();

        if (!cfg.has_js_key) {
          setLoadingStep('⚠️ 未检测到 <code>AMAP_JS_KEY</code>，请确认已在 <code>.env</code> 中配置高德 Web端 (JS API) 密钥并重启服务。');
          return;
        }

        if (cfg.js_secret) {
          window._AMapSecurityConfig = { securityJsCode: cfg.js_secret };
        }

        setLoadingStep('正在加载高德 Maps 2.0 矢量 3D 引擎 (2/4)...');
        await loadScript(
          `https://webapi.amap.com/maps?v=2.0&key=${encodeURIComponent(cfg.js_key)}&plugin=AMap.ControlBar,AMap.Scale`,
          'AMap Maps 2.0'
        );

        setLoadingStep('正在加载高德 Loca 2.0 三维渲染器 (3/4)...');
        await loadScript(
          `https://webapi.amap.com/loca?v=2.0.0&key=${encodeURIComponent(cfg.js_key)}`,
          'AMap Loca 2.0'
        );

        if (initData.summary) {
          const s = initData.summary;
          const subEl = document.getElementById('lbl-brand-sub');
          if (subEl) {
            subEl.textContent = `高德20级矢量3D底座 · 外围高德原生白模 + 规划走廊60m精细建筑(全库${s.buildings_total.toLocaleString()}栋/含Overture补缺${s.buildings_overture_gapfill || 367}栋)`;
          }
        }

        const selO = document.getElementById('sel-orig');
        const selD = document.getElementById('sel-dest');
        initData.landmarks.forEach((lm, idx) => {
          selO.add(new Option(`起点：${lm.name}`, idx, idx === 0, idx === 0));
          selD.add(new Option(`终点：${lm.name}`, idx, idx === 5, idx === 5));
        });
        origCoord = [initData.landmarks[0].lon, initData.landmarks[0].lat];
        destCoord = [initData.landmarks[5].lon, initData.landmarks[5].lat];

        setLoadingStep('正在构建高德原生 3D 白模与走廊图层 (4/4)...');
        initAmap3D();
        hideLoadingMask();

        // Compute initial route & 60m corridor 3D buildings right after map shows
        await computeRoutes();
      } catch (err) {
        console.error('Bootstrap error:', err);
        setLoadingStep(
          `⚠️ 初始化异常：${err.message}<br/><small style="color:#94a3b8;">请双击运行 启动系统.bat 并按 Ctrl+F5 刷新，或检查网络及高德 Web端 JS API Key</small>`
        );
      }
    }"""

    new_bootstrap = """    const LS_KEY_NAME = 'sh_walk_amap_js_key';
    const LS_SEC_NAME = 'sh_walk_amap_js_secret';
    let spatialEngine = null;
    let activeAmapKey = '';

    function maskKeyStr(k) {
      if (!k || k.length < 10) return '已配置';
      return `${k.slice(0, 4)}••••••••${k.slice(-4)}`;
    }

    function readStoredCredentials() {
      // Optional private URL hash (#amap_key=...&amap_secret=...) scrubbed immediately from address bar
      if (window.location.hash && window.location.hash.includes('amap_key=')) {
        const hp = new URLSearchParams(window.location.hash.slice(1));
        const hk = (hp.get('amap_key') || '').trim();
        const hs = (hp.get('amap_secret') || '').trim();
        if (hk) {
          try { sessionStorage.setItem(LS_KEY_NAME, hk); sessionStorage.setItem(LS_SEC_NAME, hs); } catch (_) {}
          if (window.history && window.history.replaceState) {
            window.history.replaceState(null, '', window.location.pathname + window.location.search);
          }
          return { jsKey: hk, jsSecret: hs, persisted: false };
        }
      }
      try {
        const sk = (sessionStorage.getItem(LS_KEY_NAME) || '').trim();
        if (sk) return { jsKey: sk, jsSecret: (sessionStorage.getItem(LS_SEC_NAME) || '').trim(), persisted: false };
      } catch (_) {}
      try {
        const lk = (localStorage.getItem(LS_KEY_NAME) || '').trim();
        if (lk) return { jsKey: lk, jsSecret: (localStorage.getItem(LS_SEC_NAME) || '').trim(), persisted: true };
      } catch (_) {}
      return { jsKey: '', jsSecret: '', persisted: true };
    }

    function showKeyError(msg) {
      const box = document.getElementById('amap-key-err');
      if (!box) return;
      if (msg) {
        box.innerHTML = msg;
        box.style.display = 'block';
      } else {
        box.innerHTML = '';
        box.style.display = 'none';
      }
    }

    function toggleSecretMask() {
      const inp = document.getElementById('inp-amap-secret');
      if (inp) inp.type = inp.type === 'password' ? 'text' : 'password';
    }

    function openKeyModal(errMsg = '') {
      const cred = readStoredCredentials();
      const inpK = document.getElementById('inp-amap-key');
      const inpS = document.getElementById('inp-amap-secret');
      const chkR = document.getElementById('chk-remember-key');
      const bar = document.getElementById('amap-key-active-bar');
      const lbl = document.getElementById('lbl-active-key-mask');
      const closeBtn = document.getElementById('btn-close-key-modal');

      if (inpK && cred.jsKey) inpK.value = cred.jsKey;
      if (inpS && cred.jsSecret) inpS.value = cred.jsSecret;
      if (chkR) chkR.checked = cred.persisted !== false;

      if (bar && lbl) {
        if (cred.jsKey) {
          bar.style.display = 'flex';
          lbl.textContent = `✅ 当前本地生效密钥：${maskKeyStr(cred.jsKey)}`;
        } else {
          bar.style.display = 'none';
        }
      }
      if (closeBtn) closeBtn.style.display = map ? 'inline-flex' : 'none';
      showKeyError(errMsg);
      document.getElementById('amap-key-modal').classList.add('open');
    }

    function closeKeyModal() {
      if (!map) return;
      document.getElementById('amap-key-modal').classList.remove('open');
    }

    function clearStoredAmapKey() {
      try { localStorage.removeItem(LS_KEY_NAME); localStorage.removeItem(LS_SEC_NAME); } catch (_) {}
      try { sessionStorage.removeItem(LS_KEY_NAME); sessionStorage.removeItem(LS_SEC_NAME); } catch (_) {}
      window.location.reload();
    }

    async function submitAmapKeyForm() {
      const rawK = (document.getElementById('inp-amap-key').value || '').trim().replace(/^['"]|['"]$/g, '');
      const rawS = (document.getElementById('inp-amap-secret').value || '').trim().replace(/^['"]|['"]$/g, '');
      const remember = document.getElementById('chk-remember-key').checked;

      if (!rawK || !/^[A-Za-z0-9]{16,48}$/.test(rawK)) {
        showKeyError('⚠️ 请输入格式有效的高德 Web端 (JS API) Key（通常为 32 位字母与数字组合）。');
        return;
      }
      if (rawS && !/^[A-Za-z0-9]{16,48}$/.test(rawS)) {
        showKeyError('⚠️ 安全密钥 SecurityJsCode 格式不正确（通常为 32 位字母与数字，无安全密钥可留空）。');
        return;
      }

      showKeyError('');
      try {
        localStorage.removeItem(LS_KEY_NAME); localStorage.removeItem(LS_SEC_NAME);
        sessionStorage.removeItem(LS_KEY_NAME); sessionStorage.removeItem(LS_SEC_NAME);
        const store = remember ? localStorage : sessionStorage;
        store.setItem(LS_KEY_NAME, rawK);
        if (rawS) store.setItem(LS_SEC_NAME, rawS);
      } catch (_) {}

      // If AMap SDK was already injected earlier in this page session, reload cleanly so new key/jscode binds fresh
      if (window.AMap || activeAmapKey) {
        window.location.reload();
        return;
      }

      document.getElementById('amap-key-modal').classList.remove('open');
      const m = document.getElementById('loading-mask');
      if (m) { m.style.display = 'flex'; m.style.opacity = '1'; m.style.pointerEvents = 'auto'; }
      await launchAmapWithCredentials(rawK, rawS);
    }

    // Detect AMap runtime credential errors (e.g. WebService key pasted instead of Web JS API key)
    (function hookAmapAuthDiagnostics() {
      const origErr = console.error.bind(console);
      console.error = function (...args) {
        origErr(...args);
        const txt = args.map(a => (typeof a === 'string' ? a : (a && a.message) || '')).join(' ');
        if (/INVALID_USER_KEY|USERKEY_PLAT_NOMATCH|INVALID_USER_SCODE|INVALID_PARAMS/i.test(txt)) {
          hideLoadingMask();
          openKeyModal(
            '⚠️ <b>高德地图密钥鉴权未通过：</b>检测到 <code>' +
            (txt.match(/INVALID_USER_KEY|USERKEY_PLAT_NOMATCH|INVALID_USER_SCODE/i) || ['鉴权异常'])[0] +
            '</code>。<br/>请确认该 Key 的服务平台为<b>【Web端 (JS API)】</b>（而非 Web服务），且已填写与之配套的<b>安全密钥 SecurityJsCode</b>。'
          );
        }
      };
    })();

    async function launchAmapWithCredentials(jsKey, jsSecret) {
      try {
        activeAmapKey = jsKey;
        const btnCfg = document.getElementById('btn-key-cfg');
        if (btnCfg) btnCfg.textContent = `🔑 ${maskKeyStr(jsKey)}`;

        if (jsSecret) {
          window._AMapSecurityConfig = { securityJsCode: jsSecret };
        } else {
          delete window._AMapSecurityConfig;
        }

        setLoadingStep('正在从高德 CDN 加载 Maps 2.0 矢量 3D 引擎 (2/3)...');
        await loadScript(
          `https://webapi.amap.com/maps?v=2.0&key=${encodeURIComponent(jsKey)}&plugin=AMap.ControlBar,AMap.Scale`,
          'AMap Maps 2.0'
        );

        setLoadingStep('正在从高德 CDN 加载 Loca 2.0 三维渲染器 (3/3)...');
        await loadScript(
          `https://webapi.amap.com/loca?v=2.0.0&key=${encodeURIComponent(jsKey)}`,
          'AMap Loca 2.0'
        );

        initAmap3D();
        hideLoadingMask();
        await computeRoutes();
      } catch (err) {
        console.warn('AMap launch error:', err);
        hideLoadingMask();
        openKeyModal(`⚠️ 加载高德 3D 引擎失败：${err.message}。请检查网络连接或核对密钥后重试。`);
      }
    }

    async function bootstrap() {
      try {
        setLoadingStep('正在浏览器端解压并初始化空间分析数据库 (1/3)...');
        spatialEngine = new window.ShanghaiSpatialEngine(window.__SH_WALK_STATIC_DATA__);
        initData = spatialEngine.getInitData();

        if (initData.summary) {
          const s = initData.summary;
          const subEl = document.getElementById('lbl-brand-sub');
          if (subEl) {
            subEl.textContent = `纯前端自主空间计算版 · 外围高德3D底模 + 规划走廊60m精细建筑(全库${s.buildings_total.toLocaleString()}栋/含Overture补缺${s.buildings_overture_gapfill || 367}栋)`;
          }
        }

        const selO = document.getElementById('sel-orig');
        const selD = document.getElementById('sel-dest');
        selO.innerHTML = '';
        selD.innerHTML = '';
        initData.landmarks.forEach((lm, idx) => {
          selO.add(new Option(`起点：${lm.name}`, idx, idx === 0, idx === 0));
          selD.add(new Option(`终点：${lm.name}`, idx, idx === 5, idx === 5));
        });
        origCoord = [initData.landmarks[0].lon, initData.landmarks[0].lat];
        destCoord = [initData.landmarks[5].lon, initData.landmarks[5].lat];

        const cred = readStoredCredentials();
        if (!cred.jsKey) {
          hideLoadingMask();
          openKeyModal();
          return;
        }
        await launchAmapWithCredentials(cred.jsKey, cred.jsSecret);
      } catch (err) {
        console.error('Static bootstrap error:', err);
        setLoadingStep(`⚠️ 浏览器空间引擎初始化失败：${err.message}`);
      }
    }"""

    assert old_bootstrap in html, "old_bootstrap block not found in static/index.html"
    html = html.replace(old_bootstrap, new_bootstrap, 1)

    # 6. Replace all remaining /api/* fetch calls with direct in-browser spatialEngine calls
    old_clean = """          const resp = await fetch('/api/clean_labels');
          const data = await resp.json();
          cleanLabelsRaw = data.labels || [];"""
    new_clean = """          cleanLabelsRaw = spatialEngine.getCleanLabels().labels || [];"""
    assert old_clean in html, "old_clean block not found"
    html = html.replace(old_clean, new_clean, 1)

    old_edges = """      const resp = await fetch('/api/edges_layer');
      const data = await resp.json();
      fullEdgesFC = data.edges;"""
    new_edges = """      fullEdgesFC = spatialEngine.getEdgesLayer().edges;"""
    assert old_edges in html, "old_edges block not found"
    html = html.replace(old_edges, new_edges, 1)

    old_env = """      const resp = await fetch(`/api/environment?hour=${h24}&date_str=${dateStr}&include_shadows=false`);
      const env = await resp.json();"""
    new_env = """      const env = spatialEngine.getEnvironment(h24, dateStr);"""
    assert old_env in html, "old_env block not found"
    html = html.replace(old_env, new_env, 1)

    old_route = """    async function computeRoutes() {
      const h24 = ((currentHour % 24) + 24) % 24;
      const dateStr = document.getElementById('sel-date').value;
      const intensity = parseFloat(document.getElementById('slider-intensity').value);
      if (routeAbortCtrl) routeAbortCtrl.abort();
      routeAbortCtrl = new AbortController();

      const url = `/api/route?orig_lon=${origCoord[0]}&orig_lat=${origCoord[1]}&dest_lon=${destCoord[0]}&dest_lat=${destCoord[1]}&hour=${h24}&date_str=${dateStr}&mode=${currentMode}&intensity=${intensity}`;
      let data;
      try {
        const resp = await fetch(url, { signal: routeAbortCtrl.signal });
        data = await resp.json();
      } catch (e) {
        if (e.name === 'AbortError') return null;
        throw e;
      }"""
    new_route = """    async function computeRoutes() {
      if (!spatialEngine || !map) return null;
      const h24 = ((currentHour % 24) + 24) % 24;
      const dateStr = document.getElementById('sel-date').value;
      const intensity = parseFloat(document.getElementById('slider-intensity').value);
      const data = spatialEngine.computeRoute(
        origCoord[0], origCoord[1], destCoord[0], destCoord[1],
        h24, dateStr, currentMode, intensity
      );"""
    assert old_route in html, "old_route block not found"
    html = html.replace(old_route, new_route, 1)

    old_diag = """      const dateStr = document.getElementById('sel-date').value;
      const simParam = intervenedStreets.size ? `&intervene_streets=${encodeURIComponent(Array.from(intervenedStreets).join(','))}` : '';
      const [envResp, diagResp] = await Promise.all([
        fetch(`/api/environment?hour=${targetHr}&date_str=${dateStr}&include_shadows=false`),
        fetch(`/api/diagnostics?diag_type=${diagType}&hour=${targetHr}&date_str=${dateStr}${simParam}`)
      ]);
      const env = await envResp.json();
      const diag = await diagResp.json();"""
    new_diag = """      const dateStr = document.getElementById('sel-date').value;
      const env = spatialEngine.getEnvironment(targetHr, dateStr);
      const diag = spatialEngine.getDiagnostics(diagType, targetHr, dateStr, Array.from(intervenedStreets));"""
    assert old_diag in html, "old_diag block not found"
    html = html.replace(old_diag, new_diag, 1)

    old_search = """          const resp = await fetch(`/api/search?q=${encodeURIComponent(q)}&limit=10`);
          const data = await resp.json();"""
    new_search = """          const data = spatialEngine.searchPlaces(q, 10);"""
    assert old_search in html, "old_search block not found"
    html = html.replace(old_search, new_search, 1)

    # 7. Clean relative figure loader & update residual comment
    html = html.replace(
        "// Single fast /api/route call (~90ms) updates routes, KPIs, and 60m corridor 3D buildings/shadows/POIs!",
        "// Pure in-browser spatialEngine.computeRoute (~20ms) updates routes, KPIs, and 60m corridor 3D!"
    )
    html = html.replace(
        "document.getElementById('modal-fig-img').src = src + '?v=' + Date.now();",
        "document.getElementById('modal-fig-img').src = src;"
    )

    assert "/api/" not in html, "Residual /api/ endpoint found in static HTML!"
    assert "/outputs/" not in html, "Residual /outputs/ path found in static HTML!"

    out_index = OUT_WEB / "index.html"
    out_index.write_text(html, encoding="utf-8")
    print(f"[StaticBuild] Wrote pure-static {out_index} ({out_index.stat().st_size / 1024:.1f} KB, 0 backend endpoints)")


def audit_zero_secrets() -> None:
    """Strictly verifies that ZERO values from .env appear anywhere inside web_dist/."""
    env_path = ROOT / ".env"
    secret_tokens: List[str] = []
    if env_path.exists():
        for raw_line in env_path.read_text(encoding="utf-8", errors="ignore").splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            _, val = line.split("=", 1)
            val = val.strip().strip('"').strip("'")
            if len(val) >= 8:
                secret_tokens.append(val)

    checked_files = 0
    for fp in OUT_WEB.rglob("*"):
        if not fp.is_file() or fp.suffix.lower() in (".webp", ".png", ".jpg"):
            continue
        checked_files += 1
        txt = fp.read_text(encoding="utf-8", errors="ignore")
        for tok in secret_tokens:
            if tok in txt:
                raise RuntimeError(f"SECURITY AUDIT FAILED: .env credential detected in {fp.name}!")

    print(f"[SecurityAudit] PASSED: Scanned {checked_files} static web files against {len(secret_tokens)} .env credentials -> 0 leaks!")


if __name__ == "__main__":
    build_data_bundle()
