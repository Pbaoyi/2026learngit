"""Sentinel-2 L2A and Copernicus DEM in city-specific metres. Pure Python remote I/O."""
from urllib.parse import urlsplit
import hashlib
import json
import math
import time
import re

import numpy as np
from pyproj import Transformer
import requests
from scipy.ndimage import map_coordinates
from shapely.geometry import Polygon, shape

from bootstrap import ROOT
from demo_cog import horn, read_cog_window_generic
from requests import Session as SourceSession

BASE = "https://planetarycomputer.microsoft.com/api/"
S2, DEM = "sentinel-2-l2a", "cop-dem-glo-30"
SPECTRAL = ("B02","B03","B04","B08","B11")
MIN_SCL = 0.98
SESSION = SourceSession()
SESSION.headers["User-Agent"] = "CityDNA/1.0 coursework"
TOKENS = {}

def request_json(endpoint, payload=None):
    for attempt in range(3):
        try:
            if payload is None:
                response = SESSION.get(BASE+endpoint, timeout=(6,30))
            elif attempt == 1:
                params = {k:",".join(map(str,v)) if isinstance(v,list) else
                          json.dumps(v) if isinstance(v,dict) else v for k,v in payload.items()}
                response = SESSION.get(BASE+endpoint,params=params,timeout=(6,40))
            else:
                response = SESSION.post(BASE+endpoint,json=payload,timeout=(6,40))
            response.raise_for_status()
            return response.json()
        except (requests.RequestException, ValueError) as exc:
            if attempt==2:
                status = getattr(getattr(exc,"response",None),"status_code",None)
                which = payload["collections"][0] if payload else "SAS token"
                raise RuntimeError(f"Planetary Computer {which} {type(exc).__name__} HTTP={status} after 3 attempts") from None
            time.sleep(1+attempt)

def signed(href, collection):
    u = urlsplit(href)
    if u.scheme != "https" or not (u.hostname or "").endswith(".blob.core.windows.net"):
        raise ValueError("unexpected asset host")
    cached = TOKENS.get(collection)
    if not cached or time.monotonic()-cached[0] > 900:
        TOKENS[collection]=(time.monotonic(),request_json("sas/v1/token/"+collection)["token"])
    return href.split("?")[0]+"?"+TOKENS[collection][1].lstrip("?")

def window(city, width):
    epsg = 32600+int((city["lon"]+180)/6)+1
    if epsg != city["epsg"]:
        raise ValueError("wrong UTM")
    tf = Transformer.from_crs(4326,epsg,always_xy=True)
    x,y = tf.transform(city["lon"],city["lat"])
    h=width/2
    return x-h,y-h,x+h,y+h

def wgs_box(city,width):
    return Transformer.from_crs(city["epsg"],4326,always_xy=True).transform_bounds(*window(city,width))

def coords(city,width,res,dest):
    left,bottom,right,top=window(city,width)
    if width%res:
        raise ValueError("nonintegral destination grid")
    steps = (np.arange(width//res)+0.5)*res
    u,v = np.meshgrid(left+steps,top-steps)
    if city["epsg"] == dest:
        return u,v
    return Transformer.from_crs(city["epsg"],dest,always_xy=True).transform(u,v)

def sample(a, geo, x, y, order=1):
    """Map destination pixel centres to fractional indices of the actual TIFF window."""
    x0,y0,dx,dy,_ = geo
    return map_coordinates(a.astype(np.float32),[(y0-y)/dy,(x-x0)/dx],order=order,
                           mode="constant",cval=np.nan,prefilter=False)

def fetch_asset(item, band, bbox, epsg, collection):
    href = item["assets"][band]["href"]
    pad = 0.001 if epsg==4326 else 45.
    lo,bot,hi,top = bbox
    for attempt in range(2):
        try:
            raw,geo=read_cog_window_generic(signed(href,collection),lo-pad,bot-pad,hi+pad,top+pad,SESSION)
            if geo[-1] != epsg:
                raise ValueError(f"CRS mismatch STAC={epsg}, COG={geo[-1]}")
            return raw,geo
        except RuntimeError as exc:
            if attempt or "403" not in str(exc):
                raise
            TOKENS.pop(collection,None)

def cache_path(city, name, width):
    identity = json.dumps([city["lon"],city["lat"],city["epsg"],width,city["date_window"],name,"v2"])
    key = hashlib.sha256(identity.encode()).hexdigest()[:14]
    folder = ROOT/"cache"/"raster"/city["id"]
    folder.mkdir(parents=True,exist_ok=True)
    return folder / f"{name}_{width}_{key}.npz"

def save_npz(path,meta,**arrays):
    tmp=path.with_suffix(".part")
    with tmp.open("wb") as f:
        np.savez_compressed(f,meta=json.dumps(meta,ensure_ascii=False,allow_nan=False),**arrays)
    tmp.replace(path)

def load_npz(path):
    with np.load(path,allow_pickle=False) as f:
        return json.loads(str(f["meta"])),{k:f[k] for k in f.files if k!="meta"}

def crop_centre(array,width):
    d=(array.shape[0]-width)//2
    if d<0 or array.shape[0]-width!=2*d or array.shape[0]!=array.shape[1]:
        raise ValueError("unaligned raster size")
    return array[d:d+width,d:d+width]

def _s2_search(city,width,date):
    if date:
        span=f"{date}T00:00:00Z/{date}T23:59:59Z"
    else:
        start,end=city["date_window"].split("/")
        span=f"{start}T00:00:00Z/{end}T23:59:59Z"
    bbox = wgs_box(city,width+60)
    payload={"collections":[S2],"bbox":list(bbox),"datetime":span,"limit":100}
    if not date:
        payload["query"]={"eo:cloud_cover":{"lt":25}}
    result = request_json("stac/v1/search",payload)["features"]
    box = Polygon([(bbox[0],bbox[1]),(bbox[2],bbox[1]),(bbox[2],bbox[3]),(bbox[0],bbox[3])])
    candidates=[f for f in result if shape(f["geometry"]).covers(box)
                and all(b in f["assets"] for b in (*SPECTRAL,"SCL"))]
    return sorted(candidates,key=lambda f:(f["properties"]["eo:cloud_cover"],f["id"]))

def baseline(item):
    p = item["properties"]
    pb = p.get("s2:processing_baseline")
    if pb is None:
        tag=re.search(r"_N(\d{4})_",p.get("s2:product_uri",""))
        if tag:
            pb=int(tag.group(1))/100
    if pb is None:
        raise ValueError("Missing processing baseline")
    return float(pb)

def _s2_cache_choices(city,width,date):
    """Look for a verified fixed-date scene first, then a previously accepted seasonal scene."""
    if date:
        yield cache_path(city,"S2"+date,width),date
    yield cache_path(city,"S2",width),None

def _s2_checkpoint(season_path,scene_id):
    """The same STAC item can be found in both searches. Keep its bands together."""
    digest=hashlib.sha256(scene_id.encode()).hexdigest()[:20]
    return season_path.with_name(f"{season_path.stem}_{digest}.pending")

def _s2_cached(city,width,path,date):
    if not path.is_file():
        return None
    try:
        meta,arr=load_npz(path)
        start,end=city["date_window"].split("/")
        if (not meta["id"] or meta["collection"]!=S2 or meta["target_epsg"]!=city["epsg"]
                or meta["width_m"]!=width or meta["scale"]!=0.0001
                or meta["offset"]!=(-1000 if meta["pb"]>=4 else 0)
                or (date and meta["date"]!=date)
                or (not date and not start<=meta["date"]<=end)):
            raise ValueError("source metadata mismatch")
        if any(arr[b].shape!=(width//10,width//10) for b in (*SPECTRAL,"good","SCL")):
            raise ValueError("incorrect band shape")
        good=np.isin(arr["SCL"],[2,4,5,6,7])
        good &= np.logical_and.reduce([np.isfinite(arr[b]) for b in SPECTRAL])
        if (good.mean()<MIN_SCL or arr["good"].dtype!=np.bool_ or not np.array_equal(good,arr["good"])
                or not math.isclose(float(good.mean()*100),meta["valid_pct"],abs_tol=1e-6)):
            raise ValueError("invalid mask or coverage")
        _validate_s2_scales(arr,width)
        return meta,arr
    except Exception as exc:
        print(f"  Invalid S2 cache {path.name} ({type(exc).__name__}); checking next source")
        return None

def _validate_s2_scales(arr,width):
    for w in ((3000,3600,5000) if width==5000 else (width,)):
        spectral_stats(arr,w)

def _from_scene(city, width, item, prev):
    props=item["properties"]
    epsg=props.get("proj:epsg") or props.get("proj:code") or item["assets"]["B02"].get("proj:epsg")
    if not epsg:
        raise ValueError("missing Sentinel-2 CRS")
    epsg=int(str(epsg).split(":")[-1])
    pb=baseline(item)
    offset=-1000 if pb>=4 else 0
    xx,yy=coords(city,width,10,epsg)
    bbox=(xx.min(),yy.min(),xx.max(),yy.max())
    arrays={}
    source={"id":item["id"],"date":props["datetime"][:10],"pb":pb,"offset":offset,
            "cloud_scene_pct":props["eo:cloud_cover"],"epsg":epsg,"target_epsg":city["epsg"],
            "width_m":width,"collection":S2,"scale":0.0001,"origin":"Planetary Computer"}
    # Accept old single-slot checkpoints too, but never merge bands across scenes.
    checkpoints=[prev]+[p.with_suffix(".pending") for p,_ in _s2_cache_choices(city,width,source["date"])]
    for checkpoint in checkpoints:
        if not checkpoint.is_file():
            continue
        try:
            old,done=load_npz(checkpoint)
            if (old==source and set(done)<=set((*SPECTRAL,"SCL")) and len(done)>len(arrays)
                    and all(a.shape==xx.shape for a in done.values())):
                arrays=done
        except Exception:
            print("  Invalid partial scene, refetching")
    for b in ("SCL",*SPECTRAL):
        if b not in arrays:
            data,geo=fetch_asset(item,b,bbox,epsg,S2)
            if b=="SCL":
                arrays[b]=sample(data,geo,xx,yy,0)
            else:
                sr=np.where(data==0,np.nan,(data.astype(np.float32)+offset)*0.0001)
                arrays[b]=sample(sr,geo,xx,yy)
            save_npz(prev,source,**arrays)
        if b=="SCL":
            good=np.isin(arrays[b],[2,4,5,6,7])
            if good.mean()<MIN_SCL:
                raise ValueError(f"SCL valid {good.mean():.2%}")
    good &= np.logical_and.reduce([np.isfinite(arrays[b]) for b in SPECTRAL])
    if good.mean()<MIN_SCL:
        raise ValueError(f"spectral valid {good.mean():.2%}")
    arrays["good"]=good
    source["valid_pct"]=float(good.mean()*100)
    return source,arrays

def sentinel(city,width=3600,date=None):
    """For the six sensitivity windows fetch 5 km once; 3 and 3.6 km use aligned crops."""
    choices=list(_s2_cache_choices(city,width,date))
    for candidate,fixed_date in choices:
        hit=_s2_cached(city,width,candidate,fixed_date)
        if hit is not None:
            print(f"  HIT S2 {hit[0]['id']} ({'fixed date' if fixed_date else 'season'})")
            return hit
    path,season_path=choices[0][0],choices[-1][0]
    features=_s2_search(city,width,date)
    errors=[]
    # Only reorder the usual shortlist; preserve cloud order within each group.
    shortlist=[(scene,_s2_checkpoint(season_path,scene["id"])) for scene in features[:12]]
    shortlist.sort(key=lambda entry:not entry[1].is_file())
    for scene,prev in shortlist:
        try:
            meta,arr=_from_scene(city,width,scene,prev)
            _validate_s2_scales(arr,width)
            save_npz(path,meta,**arr)
            prev.unlink(missing_ok=True)
            return meta,arr
        except ValueError as exc:
            errors.append([scene["id"],str(exc)[:120]])
        except RuntimeError as exc:
            if "404" not in str(exc):
                raise
            errors.append([scene["id"],"COG HTTP 404"])
    raise RuntimeError(f"S2 no accepted scene: full-footprint candidates={len(features)}, date={date}, rejected={errors[:4]}")

def dem(city):
    """Collect all intersecting GLO-30 tiles. Keep a one-cell halo for Horn's 3x3 operator."""
    path=cache_path(city,"DEM",3600)
    if path.exists():
        try:
            meta,a=load_npz(path)
            if a["dem"].shape==(122,122) and np.isfinite(a["dem"]).all():
                return meta,a["dem"]
        except Exception:
            print("  Invalid DEM cache, reloading")
    bbox=wgs_box(city,3660)
    items=request_json("stac/v1/search",{"collections":[DEM],"bbox":list(bbox),"limit":12})["features"]
    if not items:
        raise RuntimeError("GLO-30: no elevation data")
    x,y=coords(city,3660,30,4326)
    # Snap all tiles to the native geographic sample lattice before interpolation at seams.
    parts=[]
    for item in sorted(items,key=lambda f:f["id"]):
        a,g=fetch_asset(item,"data",bbox,4326,DEM)
        parts.append((a,g))
    x0=min(g[0] for a,g in parts)
    y0=max(g[1] for a,g in parts)
    dx,dy=parts[0][1][2:4]
    if any(not np.allclose(g[2:4],[dx,dy],rtol=1e-7,atol=1e-10) for a,g in parts):
        raise ValueError("incompatible DEM spacings")
    patches=[(round((y0-g[1])/dy),round((g[0]-x0)/dx),a) for a,g in parts]
    full=np.full((max(i+a.shape[0] for i,j,a in patches),max(j+a.shape[1] for i,j,a in patches)),np.nan,np.float32)
    for i,j,a in patches:
        full[i:i+a.shape[0],j:j+a.shape[1]]=a
    dst=sample(full,(x0,y0,dx,dy,4326),x,y)
    if not np.isfinite(dst).all() or dst.min() < -500 or dst.max()>9000 or np.ptp(dst) == 0:
        raise ValueError("missing or invalid elevation cells")
    meta={"collection":DEM,"ids":sorted(i["id"] for i in items),"grid_m":30,"epsg":city["epsg"],
          "method":"Horn 3x3 with 30 m halo","origin":"Planetary Computer"}
    save_npz(path,meta,dem=dst)
    return meta,dst

def terrain_stats(z):
    dx,dy=horn(z,30)
    slopes=np.degrees(np.arctan(np.hypot(dx,dy)))[1:-1,1:-1]
    if slopes.shape!=(120,120) or not np.isfinite(slopes).all():
        raise ValueError("invalid DEM grid")
    return {"slope_deg":float(slopes.mean()),"elev_std":float(z[1:-1,1:-1].std())}

def water_shape(water,valid,res=10):
    """Four-neighbour exposed cell sides. Include outer clip edges, exclude no-data seams."""
    wet=water & valid
    area=int(wet.sum())*res**2
    if not area:
        raise ValueError("no classified water; LSI undefined")
    w=np.pad(wet,1)
    v=np.pad(valid,1,constant_values=True)
    n=0
    for axis in (0,1):
        n+=int((np.diff(w,axis=axis) & ~np.diff(v,axis=axis)).sum())
    perimeter=n*res
    return dict(water_lsi=perimeter/(2*math.sqrt(math.pi*area)),water_area_m2=area,water_perimeter_m=perimeter)

def spectral_stats(arr,width=3600):
    if width not in (3000,3600,5000):
        raise ValueError("unsupported scale")
    fields={k:crop_centre(v,width//10) for k,v in arr.items()}
    good=fields["good"].copy()
    def index(a,b):
        z,t=fields[a],fields[b]
        # Negative reflectances are retained. The index is undefined for a zero denominator.
        return np.divide(z-t,z+t,out=np.full_like(z,np.nan),where=good&(np.abs(z+t)>1.e-7))
    ndvi=index("B08","B04")
    mndwi=index("B03","B11")
    ndbi=index("B11","B08")
    ok=good & np.isfinite(ndvi) & np.isfinite(mndwi) & np.isfinite(ndbi)
    if ok.mean()<MIN_SCL:
        raise ValueError(f"valid index coverage {ok.mean():.2%} below {MIN_SCL:.0%}")
    water=mndwi>0.02
    result=dict(ndvi=float(ndvi[ok].mean()),water_pct=float(water[ok].mean()*100),
                built_pct=float((ndbi[ok]>-0.05).mean()*100),valid_pct=float(ok.mean()*100),
                **water_shape(water,ok))
    fields["mndwi"]=mndwi
    fields["good"]=ok
    return result,fields
