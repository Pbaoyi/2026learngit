"""CityDNA 1.0: local game API, serving only public fields from the verified bundle."""
from __future__ import annotations
from dataclasses import dataclass,field
import hashlib
import json
import math
import os
from pathlib import Path
import re
import secrets
import sys
import threading
import time
import unicodedata

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import HTMLResponse, Response, FileResponse
from pydantic import BaseModel, Field, ConfigDict
from pyproj import Geod
import requests

ROOT=Path(__file__).resolve().parents[1]
PROJECT=ROOT
sys.path.insert(0,str(ROOT))
from coordtransform_utils import gcj_to_wgs
VERSION="1.0"
GEOD=Geod(ellps="WGS84")
BANDS=("water","veg","dem","streets","truecolor")
ASSETS={"echarts.min.js","maplibre-gl.js","maplibre-gl.css"}
LIMIT=256
TTL=7200
NETWORK_DISABLED=os.environ.get("CITYDNA_OFFLINE","").lower() in {"true","1","yes"}

def load_data():
    hashes=json.loads((PROJECT/"data/checksums.json").read_text(encoding="utf-8"))
    result=[]
    for rel in ("data/citydna_bundle.json","data/stats_report.json"):
        raw=(PROJECT/rel).read_bytes()
        if hashlib.sha256(raw).hexdigest()!=hashes[rel]:
            raise RuntimeError("统计数据校验失败，请还原 data 目录")
        data=json.loads(raw)
        if not data.get("phase3_complete"):
            raise RuntimeError("尺度实验未完成")
        result.append(data)
    if len(result[0]["cities"])!=40 or result[0]["ids"]!=result[1]["ids"]:
        raise RuntimeError("分析样本索引不一致")
    return result

BUNDLE,STATS=load_data()
CITIES={c["id"]:c for c in BUNDLE["cities"]}
FEATURES=BUNDLE["features"]

def norm(value):
    return re.sub(r"[\s·•，,。/（）()、_\-—]","",unicodedata.normalize("NFKC",value).casefold())

by_name={}
for cid,c in CITIES.items():
    by_name.setdefault(c["city"],[]).append(cid)
PARTIAL={norm(city+suffix):ids for city,ids in by_name.items() if len(ids)>1 for suffix in ("","市")}
ALIASES={}
for cid,c in CITIES.items():
    words=set(c["aliases"]+[c["name"],c["district"],c["poi"],c["city"]+"市"+c["district"]])
    for v in c["aliases"]:
        if v.startswith(c["city"]):
            words.add(c["city"]+"市"+v[len(c["city"]):])
    for word in words:
        k=norm(word)
        if not k or k in PARTIAL:
            continue
        if k in ALIASES and ALIASES[k]!=cid:
            raise ValueError("配置中的别名发生冲突")
        ALIASES[k]=cid

def key_from_file():
    path=ROOT/"private"/".env"
    try:
        for ln in path.read_text(encoding="utf-8-sig").splitlines():
            name,_,value=ln.partition("=")
            if name.strip()=="AMAP_API_KEY":
                return value.strip().strip("'\"")
    except (OSError,UnicodeError):
        pass
    return ""

KEY=key_from_file()
GEO_CACHE={}
GEO_LOCK=threading.Lock()
GEO_STATE="network_disabled" if NETWORK_DISABLED else ("configured" if KEY else "not_configured")

def geocode(q):
    """Never log a provider URL, request, exception or key. Use v3 only after a cache miss."""
    global GEO_STATE
    if not (2<=len(q)<=30 and re.fullmatch(r"[\u3400-\u9fff]{2,30}",q)):
        return None,"invalid"
    with GEO_LOCK:
        saved=GEO_CACHE.get(q)
        if saved and time.monotonic()-saved[0]<86400:
            return saved[1],"cached"
        if NETWORK_DISABLED or not KEY:
            return None,"unavailable"
        try:
            with requests.get("https://restapi.amap.com/v3/geocode/geo",
                    params={"key":KEY,"address":q,"output":"JSON"},allow_redirects=False,timeout=(4,7)) as r:
                r.raise_for_status()
                data=r.json()
            if data.get("status")!="1":
                GEO_STATE="provider_error"
                return None,"unavailable"
            GEO_STATE="available"
            hits=data.get("geocodes") or []
            if not hits:
                return None,"not_found"
            hit=hits[0]
            if hit.get("level") in ("国家","省","未知"):
                return None,"not_found"
            lng,lat=map(float,hit["location"].split(","))
            if not (72<lng<138 and 0.5<lat<56):
                return None,"not_found"
            xy=gcj_to_wgs(lng,lat)
            if len(GEO_CACHE)>=512:
                GEO_CACHE.pop(next(iter(GEO_CACHE)))
            GEO_CACHE[q]=(time.monotonic(),xy)
            return xy,"amap"
        except (requests.RequestException,KeyError,ValueError,AttributeError,TypeError,IndexError):
            GEO_STATE="unavailable"
            return None,"unavailable"

def position(lon,lat,target):
    az,_,m=GEOD.inv(lon,lat,target["lon"],target["lat"])
    direction=az%360
    compass=("北","东北","东","东南","南","西南","西","西北")
    return dict(distance_km=round(m/1000,3),bearing_deg=round(direction,2)%360 if m>0.01 else None,
                direction=compass[int((direction+22.5)//45)%8] if m>0.01 else "同一位置")

def clues(guess,answer):
    res=[]
    for f in FEATURES:
        k=f["key"]
        delta=answer["pct_dna"][k]-guess["pct_dna"][k]
        state="higher" if delta>15 else "lower" if delta< -15 else "close"
        res.append(dict(key=k,label=f["label"],state=state,guess_value=guess["raw_dna"][k],unit=f["unit"]))
    return res

def hint(target,n):
    if n not in (2,4):
        return None
    ranked=sorted(FEATURES,key=lambda f:abs(target["pct_dna"][f["key"]]-50),reverse=True)
    f=ranked[0 if n==2 else 1]
    v=target["pct_dna"][f["key"]]
    level="较高" if v>50 else "较低"
    return f"目标的{f['label']}在样本中{level}，约处于第 {v:.0f} 百分位。"

def public_city(c):
    row={k:c[k] for k in ("id","name","city","district","fact","lon","lat","gcj","s2_date","epsg",
        "raw_dna","pct_dna","z_dna","rose","pca","cluster_id","twins")}
    row["tiles"]={band:f"/tiles/{c['id']}/{band}.png" for band in BANDS}
    return row

PUBLIC={cid:public_city(c) for cid,c in CITIES.items()}

@dataclass
class Round:
    target:str
    attempts:int=0
    wrong:int=0
    closed:str=""
    created:float=field(default_factory=time.monotonic)
    lock:threading.Lock=field(default_factory=threading.Lock)

ROUNDS={}
LOCK=threading.Lock()

def prune():
    now=time.monotonic()
    for rid,r in list(ROUNDS.items()):
        if now-r.created>TTL:
            ROUNDS.pop(rid,None)

def current(rid):
    with LOCK:
        prune()
        item=ROUNDS.get(rid)
    if item is None:
        raise HTTPException(404,"本轮不存在或已过期，请开始新一轮。")
    return item

def disclosed(r):
    return dict(status=r.closed,answer=PUBLIC[r.target],attempts=r.attempts,wrong=r.wrong,
                **(position(CITIES[r.target]["lon"],CITIES[r.target]["lat"],CITIES[r.target]) if r.closed=="win" else {}))

class Guess(BaseModel):
    model_config=ConfigDict(extra="forbid")
    query:str=Field(max_length=48,description="城市名、片区或地标")

app=FastAPI(title="CityDNA · 城市空间指纹",version=VERSION,docs_url=None,redoc_url=None)

@app.middleware("http")
async def privacy(request:Request,call_next):
    response=await call_next(request)
    response.headers["X-Content-Type-Options"]="nosniff"
    response.headers["Referrer-Policy"]="no-referrer"
    response.headers["X-Frame-Options"]="SAMEORIGIN"
    if request.url.path.startswith("/api/round/"):
        response.headers["Cache-Control"]="no-store, private"
    return response

@app.get("/api/health",summary="查看已验收的样本数与地理编码状态")
def health():
    return {"version":VERSION,"samples":len(CITIES),"cities":len(by_name),"geocoding":GEO_STATE,
            "geocoding_configured":bool(KEY),"phase3_complete":True}

@app.get("/api/catalog",summary="读取公开样本与统计结果，不关联盲盒回合")
def catalog():
    data={k:v for k,v in BUNDLE.items() if k not in ("raw","z","cities")}
    data.update(cities=list(PUBLIC.values()),rankings={k:v for k,v in STATS["rankings"].items() if k!="by_window"},
                sensitivity=STATS["sensitivity"]["spearman"])
    return data

@app.get("/api/round/new",summary="新建匿名回合，可排除上个回合或上次揭晓的片区")
def new_round(exclude:str=Query(default="",max_length=80)):
    with LOCK:
        prune()
        omit=ROUNDS[exclude].target if exclude in ROUNDS else exclude
        previous_city=CITIES.get(omit,{}).get("city")
        target=secrets.choice([k for k,c in CITIES.items() if c["city"]!=previous_city])
        if len(ROUNDS)>=LIMIT:
            ROUNDS.pop(next(iter(ROUNDS)))
        rid=secrets.token_hex(16)
        ROUNDS[rid]=Round(target)
        c=CITIES[target]
        return dict(round_id=rid,entropy=c["raw_dna"]["entropy"],grid_order=c["raw_dna"]["grid_order"],
                    rose=c["rose"],tile_urls={band:f"/api/round/{rid}/tile/{band}" for band in BANDS})

def tile_bytes(cid,band):
    if cid not in CITIES or band not in BANDS:
        raise HTTPException(404,"没有对应切片")
    raw=(PROJECT/"tiles"/cid/(band+".png")).read_bytes()
    if hashlib.sha256(raw).hexdigest()!=CITIES[cid]["hashes"][band]:
        raise HTTPException(503,"切片校验失败")
    return raw

@app.get("/api/round/{round_id}/tile/{band}",summary="读取匿名线索 PNG")
def round_image(round_id:str,band:str):
    return Response(tile_bytes(current(round_id).target,band),media_type="image/png")

@app.post("/api/round/{round_id}/guess",summary="自由输入判题和库外城市测距")
def guess(round_id:str,body:Guess):
    r=current(round_id)
    with r.lock:
        if r.closed:
            return disclosed(r)
        q=norm(body.query)
        if q in PARTIAL:
            return dict(status="partial_city",options=[CITIES[i]["district"] for i in PARTIAL[q]],
                        message="这座城市有两个样本，请再选一个片区。",attempts=r.attempts)
        cid=ALIASES.get(q)
        target=CITIES[r.target]
        if cid==r.target:
            r.attempts+=1
            r.closed="win"
            return disclosed(r)
        if cid:
            other=CITIES[cid]
            result=dict(status="wrong_in_lib",clues=clues(other,target),
                        **position(other["lon"],other["lat"],target))
        else:
            xy,source=geocode(q)
            if xy is None:
                unavailable=source=="unavailable"
                return dict(status="not_found",attempts=r.attempts,reason=source,
                    message="高德定位暂不可用，仍可猜样本内的城市。" if unavailable else "未识别这个地名，请输入城市全名或具体片区。")
            result=dict(status="outside_library",source=source,**position(*xy,target))
        r.wrong+=1
        r.attempts+=1
        result.update(attempts=r.attempts,hint=hint(target,r.wrong))
        return result

@app.post("/api/round/{round_id}/reveal",summary="揭晓本轮答案和片区线索")
def reveal(round_id:str):
    r=current(round_id)
    with r.lock:
        if not r.closed:
            r.closed="reveal"
        return disclosed(r)

@app.get("/tiles/{cid}/{band}.png",include_in_schema=False)
def public_tile(cid:str,band:str):
    return Response(tile_bytes(cid,band),media_type="image/png",headers={"Cache-Control":"private, max-age=3600"})

@app.get("/assets/{name}",include_in_schema=False)
def asset(name:str):
    if name not in ASSETS:
        raise HTTPException(404)
    return FileResponse(PROJECT/"assets"/name,media_type="text/css" if name.endswith(".css") else "text/javascript")

@app.get("/docs",response_class=HTMLResponse,include_in_schema=False)
def docs():
    return HTMLResponse((ROOT/"backend"/"docs.html").read_text(encoding="utf8"))

@app.get("/",include_in_schema=False)
def homepage():
    page=ROOT/"web/index.html"
    if not page.is_file():
        return docs()
    return FileResponse(page,media_type="text/html",headers={"Cache-Control":"no-cache"})

@app.get("/web/{asset_name}",include_in_schema=False)
def ui_asset(asset_name:str):
    if asset_name not in {"app.js","app.css","charts.js","charts.css","atlas.js","atlas.css","mark.svg"}:
        raise HTTPException(404)
    path=ROOT/"web"/asset_name
    if not path.is_file():
        raise HTTPException(404)
    mime={".js":"text/javascript",".css":"text/css",".svg":"image/svg+xml"}[path.suffix]
    return FileResponse(path,media_type=mime,headers={"Cache-Control":"no-cache"})
