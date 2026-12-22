"""CityDNA demo 2026-12-19: reused Range TIFF decoder and spectral palettes.
The reader now returns pixel centres and checks partial responses before decoding.
"""
import math
import struct
import time
import zlib
from pathlib import Path
import requests
import numpy as np
from PIL import Image, ImageDraw
from scipy.ndimage import correlate

DISC_SIZE = 512

def get_with_retry(sess, url, headers, timeout=45, retries=3):
    """Allow a local TIFF for offline round-trip checks. Network reads are always HTTP Range."""
    start,end = map(int,headers["Range"].split("=")[1].split("-"))
    if isinstance(url,Path):
        with url.open("rb") as f:
            f.seek(start)
            return f.read(end+1-start)
    for attempt in range(retries):
        try:
            with sess.get(url, headers={**headers,"Accept-Encoding":"identity"}, timeout=(8, timeout), stream=True) as r:
                r.raise_for_status()
                if r.status_code != 206 or not r.headers.get("Content-Range","").startswith(f"bytes {start}-"):
                    raise ValueError("server did not honor HTTP Range")
                data = r.content
                if len(data)!=end+1-start and not (start==0 and r.headers["Content-Range"].endswith("/"+str(len(data)))):
                    raise ValueError("incomplete TIFF segment")
                return data
        except requests.RequestException as exc:
            if attempt+1 == retries:
                code = getattr(exc.response,"status_code",None)
                raise RuntimeError(f"COG: {type(exc).__name__} status={code}") from None
            time.sleep(attempt+1)


def horn(dem, res_m=30.0):
    """Horn 3x3 derivatives. Positive y points south along the raster rows."""
    k = np.asarray([[-1.,0.,1.],[-2.,0.,2.],[-1.,0.,1.]])/(8.0*res_m)
    return (correlate(dem,k,mode="nearest"),correlate(dem,k.T,mode="nearest"))


def read_cog_window_generic(signed_url: str, minx: float, miny: float, maxx: float, maxy: float, sess: requests.Session):
    """Generic pure-Python HTTP-Range COG reader supporting uint8, uint16 (15-bit packed), and float32 (predictor=3)."""
    r = get_with_retry(sess, signed_url, headers={"Range": "bytes=0-131071"}, timeout=45)
    buf = r

    if buf[:2] not in (b"II", b"MM"):
        raise ValueError("not TIFF")
    endian = "<" if buf[:2] == b"II" else ">"
    magic = struct.unpack(endian + "H", buf[2:4])[0]
    if magic == 42:
        ifd_off = struct.unpack(endian + "I", buf[4:8])[0]
        is_big = False
    elif magic == 43:
        ifd_off = struct.unpack(endian + "Q", buf[8:16])[0]
        is_big = True
    else:
        raise ValueError(f"Unsupported TIFF magic {magic}")

    def get_bytes(offset, length):
        if offset + length <= len(buf):
            return buf[offset:offset + length]
        rr = get_with_retry(sess, signed_url, headers={"Range": f"bytes={offset}-{offset + length - 1}"}, timeout=45)
        return rr

    TYPE_SIZES = {1: (1, "B"), 2: (1, "s"), 3: (2, "H"), 4: (4, "I"), 5: (8, "II"), 12: (8, "d"), 16: (8, "Q")}
    tags = {}
    if not is_big:
        n_entries = struct.unpack(endian + "H", get_bytes(ifd_off, 2))[0]
        ent_bytes = get_bytes(ifd_off + 2, n_entries * 12)
        for i in range(n_entries):
            tag, ttype, count = struct.unpack(endian + "HHI", ent_bytes[i*12:i*12+8])
            raw_val = ent_bytes[i*12+8:i*12+12]
            tsz, tfmt = TYPE_SIZES.get(ttype, (1, "B"))
            total_sz = tsz * count
            val_bytes = raw_val[:total_sz] if total_sz <= 4 else get_bytes(struct.unpack(endian + "I", raw_val)[0], total_sz)
            if ttype == 2:
                tags[tag] = val_bytes.decode("latin1").rstrip("\x00")
            else:
                vals = struct.unpack(endian + tfmt * count, val_bytes)
                tags[tag] = vals[0] if count == 1 else vals
    else:
        n_entries = struct.unpack(endian + "Q", get_bytes(ifd_off, 8))[0]
        ent_bytes = get_bytes(ifd_off + 8, n_entries * 20)
        for i in range(n_entries):
            tag, ttype, count = struct.unpack(endian + "HHQ", ent_bytes[i*20:i*20+12])
            raw_val = ent_bytes[i*20+12:i*20+20]
            tsz, tfmt = TYPE_SIZES.get(ttype, (1, "B"))
            total_sz = tsz * count
            val_bytes = raw_val[:total_sz] if total_sz <= 8 else get_bytes(struct.unpack(endian + "Q", raw_val)[0], total_sz)
            if ttype == 2:
                tags[tag] = val_bytes.decode("latin1").rstrip("\x00")
            else:
                vals = struct.unpack(endian + tfmt * count, val_bytes)
                tags[tag] = vals[0] if count == 1 else vals

    if tags.get(277,1)!=1 or 322 not in tags or 33550 not in tags or 33922 not in tags:
        raise ValueError("requires tiled, north-up, georeferenced, single-band COG")
    img_w, img_h = tags[256], tags[257]
    bits = tags[258]
    comp = tags[259]
    pred = tags.get(317, 1)
    sample_fmt = tags.get(339, 1)  # 1=uint, 2=int, 3=float
    tw, th = tags[322], tags[323]
    t_offsets = tags[324] if isinstance(tags[324], tuple) else (tags[324],)
    t_counts = tags[325] if isinstance(tags[325], tuple) else (tags[325],)
    sx, sy = tags[33550][0], tags[33550][1]
    tie = tags[33922]
    x0 = tie[3] - tie[0] * sx
    y0 = tie[4] + tie[1] * sy

    geo = tags.get(34735, ())
    keys = {geo[i]:geo[i+3] for i in range(4,len(geo)-3,4) if geo[i+1]==0}
    if keys.get(1025)==2:  # Convert PixelIsPoint centre tie point to edge origin.
        x0 -= sx/2
        y0 += sy/2
    col0 = max(0, int(round((minx - x0) / sx)))
    col1 = min(img_w, int(round((maxx - x0) / sx)))
    row0 = max(0, int(round((y0 - maxy) / sy)))
    row1 = min(img_h, int(round((y0 - miny) / sy)))

    if col1 <= col0 or row1 <= row0:
        raise ValueError("TIFF footprint does not intersect requested window")
    if sample_fmt == 3 and bits == 32:
        out_dtype = np.float32
    elif bits > 8:
        out_dtype = np.uint16
    else:
        out_dtype = np.uint8

    n_tx = (img_w + tw - 1) // tw
    tx0, tx1 = col0 // tw, max(col0, col1 - 1) // tw
    ty0, ty1 = row0 // th, max(row0, row1 - 1) // th

    out = np.zeros(((ty1 - ty0 + 1) * th, (tx1 - tx0 + 1) * tw), dtype=out_dtype)
    weights_n = (1 << np.arange(bits - 1, -1, -1, dtype=np.uint32)) if (sample_fmt != 3 and bits not in (8, 16)) else None

    for ty in range(ty0, ty1 + 1):
        for tx in range(tx0, tx1 + 1):
            tidx = ty * n_tx + tx
            toff, tcnt = t_offsets[tidx], t_counts[tidx]
            if tcnt == 0:
                raise ValueError("empty TIFF block")
            cbytes = get_bytes(toff, tcnt)
            if comp in (8, 32946):
                raw = zlib.decompress(cbytes)
            else:
                raise ValueError(f"Unsupported compression {comp}")

            if sample_fmt == 3 and bits == 32:
                if pred == 3:
                    # TIFF floating-point horizontal differencing predictor (byte planes)
                    arr_u8 = np.frombuffer(raw, dtype=np.uint8).reshape(th, tw * 4).copy()
                    np.cumsum(arr_u8, axis=1, out=arr_u8)
                    # Byte planes are ordered MSB..LSB for BE, reverse to LE if file is little-endian
                    planes = arr_u8.reshape(th, 4, tw)
                    planes = planes[:, ::-1, :]
                    interleaved = np.ascontiguousarray(planes.transpose(0, 2, 1))
                    tile = interleaved.view("<f4").reshape(th, tw)
                else:
                    tile = np.frombuffer(raw, dtype=endian + "f4").reshape(th, tw).astype(np.float32, copy=True)
            elif bits in (8, 16):
                tile = np.frombuffer(raw, dtype=endian + ("u2" if bits == 16 else "u1")).reshape(th, tw).astype(out_dtype, copy=True)
                if pred == 2:
                    tile = np.cumsum(tile, axis=1, dtype=out_dtype)
            else:
                b_arr = np.unpackbits(np.frombuffer(raw, dtype=np.uint8))[: th * tw * bits].reshape(th * tw, bits)
                tile = (b_arr @ weights_n).astype(np.uint16).reshape(th, tw)
                if pred == 2:
                    tile = np.cumsum(tile, axis=1, dtype=np.uint16)

            out[(ty - ty0)*th:(ty - ty0 + 1)*th, (tx - tx0)*tw:(tx - tx0 + 1)*tw] = tile

    r_start = row0 - ty0 * th
    c_start = col0 - tx0 * tw
    delta = 0.5
    a = out[r_start:r_start+row1-row0,c_start:c_start+col1-col0].copy()
    if sample_fmt == 3 and 42113 in tags:
        a[a == float(tags[42113])] = np.nan
    return a, (x0+(col0+delta)*sx, y0-(row0+delta)*sy, sx, sy, keys.get(3072,keys.get(2048)))


def make_circle_png(rgb_uint8: np.ndarray, out_path: Path, ring_color=(245, 240, 232), size=DISC_SIZE):
    """Apply smooth anti-aliased circular alpha mask with subtle border ring."""
    img = Image.fromarray(rgb_uint8).resize((size, size), Image.Resampling.LANCZOS)
    mask = Image.new("L", (size * 2, size * 2), 0)
    draw_m = ImageDraw.Draw(mask)
    draw_m.ellipse((6, 6, size * 2 - 6, size * 2 - 6), fill=255)
    mask = mask.resize((size, size), Image.Resampling.LANCZOS)
    rgba = img.convert("RGBA")
    rgba.putalpha(mask)
    # Subtle circular rim
    draw = ImageDraw.Draw(rgba)
    draw.ellipse((2, 2, size - 3, size - 3), outline=(*ring_color, 220), width=3)
    rgba.save(out_path, optimize=True)


def render_truecolor(b04, b03, b02):
    rgb = np.stack([b04, b03, b02], axis=-1)
    rgb = np.nan_to_num(rgb, nan=0.05)
    lo, hi = np.percentile(rgb, [2, 98])
    rgb = np.clip((rgb - lo) / max(1e-4, hi - lo), 0, 1)
    # Slight gamma lift for crisp vivid natural look
    rgb = np.power(rgb, 0.78)
    return (rgb * 255).astype(np.uint8)


def render_water_mndwi(mndwi, b08):
    # Dark obsidian urban ground + glowing neon-cyan water network
    base = np.nan_to_num(b08, nan=0.1)
    bn = np.clip((base - np.percentile(base, 5)) / max(1e-4, np.percentile(base, 95) - np.percentile(base, 5)), 0, 1)
    bg = np.stack([bn * 36 + 14, bn * 42 + 18, bn * 52 + 26], axis=-1)
    w_strength = np.clip((np.nan_to_num(mndwi, nan=-1) + 0.05) / 0.35, 0, 1)
    water_col = np.array([34, 211, 238], dtype=np.float32)  # crisp electric cyan
    out = bg * (1 - w_strength[..., None]) + water_col * w_strength[..., None]
    return np.clip(out, 0, 255).astype(np.uint8)


def render_veg_nir(b08, b04, b03):
    # Classic CIR infrared false color: NIR->R (lush veg pops coral-crimson!), R->G, G->B
    cir = np.stack([b08, b04, b03], axis=-1)
    cir = np.nan_to_num(cir, nan=0.05)
    lo, hi = np.percentile(cir, [2, 98])
    cir = np.clip((cir - lo) / max(1e-4, hi - lo), 0, 1)
    cir = np.power(cir, 0.85)
    return (cir * 255).astype(np.uint8)


def render_dem_hillshade(dem_arr, res_m=10.0):
    dem = np.nan_to_num(dem_arr, nan=float(np.nanmedian(dem_arr)))
    dx, dy = horn(dem, res_m)
    slope = np.arctan(np.hypot(dx, dy))
    aspect = np.arctan2(-dx, dy)
    alt = math.radians(42.0)
    az = math.radians(315.0)
    hs = np.sin(alt) * np.cos(slope) + np.cos(alt) * np.sin(slope) * np.cos(az - aspect)
    hs = np.clip(hs, 0.15, 1.0)

    # Hypsometric earthy relief ramp (low teal-cream -> mid warm sage/ochre -> high terracotta/ridge)
    lo, hi = np.percentile(dem, [2, 98])
    if hi - lo < 4.0:
        hi = lo + 4.0
    t = np.clip((dem - lo) / (hi - lo), 0, 1)
    c0 = np.array([224, 236, 232])
    c1 = np.array([237, 224, 198])
    c2 = np.array([186, 128, 86])
    col = np.where(
        t[..., None] < 0.5,
        c0 + (c1 - c0) * (t[..., None] * 2),
        c1 + (c2 - c1) * ((t[..., None] - 0.5) * 2),
    )
    out = col * (0.45 + 0.65 * hs[..., None])
    return np.clip(out, 0, 255).astype(np.uint8)
