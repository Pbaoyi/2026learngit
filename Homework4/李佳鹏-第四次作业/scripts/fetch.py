"""Fetch a new sample into rebuild/ without replacing the submitted results."""
import argparse
import datetime as dt
import math
from pathlib import Path
import shutil
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor

import numpy as np
from PIL import Image
from pyproj import Transformer

from bootstrap import ROOT, BANDS, DNA, check_image, read_json, save_json, sha
from demo_cog import (make_circle_png, render_truecolor, render_veg_nir,
                      render_water_mndwi, render_dem_hillshade)
from earth import sentinel, dem, terrain_stats, spectral_stats, window
from roads import build_roads
from data.cities_config import BY_ID, CITIES, SENSITIVITY_IDS, validate
from coordtransform_utils import wgs_to_gcj

VERSION="citydna-1.1"
PILOT=("suzhou_gusu","xian_gaoxin")
OUT=ROOT/"rebuild"
LOGS=OUT/"logs"
PROFILE=ROOT/"cache"/"road_profiles"

def require(cond,message):
    if not cond:
        raise ValueError(message)

def check_road(city,r):
    src=r["road_source"]
    require(src["epsg"]==city["epsg"] and src["width_m"]==3600 and src["nodes"]>0,"invalid road coverage")
    require(len(r["rose"])==36 and abs(sum(r["rose"])-100)<1e-6,"invalid orientation distribution")
    require(r["road_density"]>0 and 0<=r["dead_end_pct"]<=100,"invalid network indicators")
    expected=1-(r["entropy"]-math.log(4))/(math.log(36)-math.log(4))
    require(abs(expected-r["grid_order"])<1e-9,"grid order formula mismatch")

def roads(city, *, offline=False):
    path=PROFILE/(city["id"]+".json")
    file=path.with_suffix(".png")
    key=[city["lon"],city["lat"],city["epsg"],VERSION]
    if path.exists() and file.exists():
        try:
            record=read_json(path)
            if record["identity"]==key and record["sha256"]==sha(file):
                check_road(city,record["metrics"])
                check_image(file,"PNG")
                return record["metrics"],file
        except (ValueError,KeyError,OSError):
            pass
    im,r=build_roads(city,offline=offline)
    check_road(city,r)
    path.parent.mkdir(exist_ok=True,parents=True)
    tmp=file.with_suffix(".part")
    im.save(tmp,format="PNG",optimize=True)
    check_image(tmp,"PNG")
    tmp.replace(file)
    save_json(path,dict(identity=key,sha256=sha(file),metrics=r))
    return r,file

def valid_record(city,folder):
    meta=read_json(folder/"meta.json")
    require(meta.get("phase1_version")==VERSION,"pending formal build")
    for k in ("id","lon","lat","epsg","date_window","name","aliases","fact","source"):
        require(meta[k]==city[k],f"configuration changed: {k}")
    require(meta["window_m"]==3600 and meta["s2"]["target_epsg"]==city["epsg"],"S2 projection")
    require(meta["dem"]["epsg"]==city["epsg"] and meta["dem"]["grid_m"]==30,"DEM projection")
    require(meta["s2"]["offset"]==(-1000 if meta["s2"]["pb"]>=4 else 0),"bad PB offset")
    require(meta["s2"]["valid_pct"]>=98 and meta["spectral_qa"]["valid_pct"]>=98,"poor SCL coverage")
    require(list(meta["tiles"])==list(BANDS),"invalid clue order")
    for b in BANDS:
        name=b+".png"
        check_image(folder/name,"PNG")
        require(sha(folder/name)==meta["hashes"][b],"inconsistent disc: "+b)
    dna=meta["raw_dna"]
    require(all(math.isfinite(dna[k]) for k in DNA),"invalid features")
    require(0<dna["water_pct"]<=100 and 0<=dna["built_pct"]<=100 and 0<=dna["slope_deg"]<90,"metric range")
    check_road(city,dict(**dna,rose=meta["rose"],road_source=meta["road_source"]))
    return meta

def ready(city):
    try:
        return valid_record(city,OUT/"tiles"/city["id"])
    except (ValueError,KeyError,TypeError,OSError,SyntaxError):
        return None

def render(folder,fields,dem_arr,street_png):
    original_bands=[]
    optical={"water": (render_water_mndwi(fields["mndwi"],fields["B08"]),(34,211,238)),
             "veg": (render_veg_nir(fields["B08"],fields["B04"],fields["B03"]),(244,114,182)),
             "truecolor": (render_truecolor(fields["B04"],fields["B03"],fields["B02"]),(245,238,226))}
    for b,(rgb,rim) in optical.items():
        rgb[~fields["good"]]=[26,28,34]
        make_circle_png(rgb,folder/(b+".png"),ring_color=rim)
    make_circle_png(render_dem_hillshade(dem_arr,30)[1:-1,1:-1],folder/"dem.png",ring_color=(217,165,114))
    shutil.copy2(street_png,folder/"streets.png")
    return original_bands

def build(city):
    cid=city["id"]
    target=OUT/"tiles"/cid
    prior=read_json(ROOT/"tiles"/cid/"meta.json")
    if ready(city):
        print("  HIT valid metadata and all five image hashes")
        return "cached"
    width=5000 if cid in SENSITIVITY_IDS else 3600
    # Finish and checkpoint independent data sources even when another service fails.
    def optical():
        date=prior["s2_date"] if prior else None
        try:
            return sentinel(city,width,date)
        except RuntimeError as e:
            if not date or "no accepted scene" not in str(e):
                raise
            print(f"  Original date {date} failed coverage or index QA. Searching original season.")
            return sentinel(city,width)
    tasks={"OSM":lambda:roads(city),"S2":optical,"DEM":lambda:dem(city)}
    errors={}
    done={}
    with ThreadPoolExecutor(max_workers=3) as pool:
        futures={key:pool.submit(fn) for key,fn in tasks.items()}
        for key,future in futures.items():
            try:
                done[key]=future.result()
                print(f"  {key} OK")
            except Exception as ex:
                errors[key]=safe_exception(ex)
                print(f"  {key} failed: {errors[key]}")
    if errors:
        raise RuntimeError(" | ".join(f"{k}: {e}" for k,e in errors.items()))
    r,street_png=done["OSM"]
    s2meta,arr=done["S2"]
    dem_meta,z=done["DEM"]
    water,fields=spectral_stats(arr)
    terrain=terrain_stats(z)
    features=water|terrain|r
    dna={k:features[k] for k in (*DNA,"entropy","elev_std")}
    with tempfile.TemporaryDirectory(dir=ROOT/"cache",prefix=cid+"-") as tmpdir:
        temp=Path(tmpdir)
        reused=render(temp,fields,z,street_png)
        meta=dict(**city,phase1_version=VERSION,window_m=3600,bounds_utm=window(city,3600),
                  s2=s2meta,s2_date=s2meta["date"],dem=dem_meta,road_source=r["road_source"],
                  spectral_qa={k:v for k,v in water.items() if k not in DNA},reused_png=reused,
                  gcj=list(wgs_to_gcj(city["lon"],city["lat"])),raw_dna=dna,rose=r["rose"],
                  tiles={b:f"tiles/{cid}/{b}.png" for b in BANDS},hashes={b:sha(temp/(b+".png")) for b in BANDS})
        save_json(temp/"meta.json",meta)
        valid_record(city,temp)
        target.mkdir(parents=True,exist_ok=True)
        names=[b+".png" for b in BANDS]+["meta.json"]
        # Commit metadata last. A power interruption always causes a recheck of all five files.
        for name in names:
            (temp/name).replace(target/name)
    valid_record(city,target)
    print(f"  PASS scene={s2meta['id']} valid={water['valid_pct']:.2f}% "
          f"slope={dna['slope_deg']:.2f}° order={dna['grid_order']:.4f} LSI={dna['water_lsi']:.3f}")
    return "built"

def safe_exception(exc):
    import re
    msg=str(exc)
    msg=re.sub(r"https?://\S+","[URL]",msg)
    msg=re.sub(r"(?i)(key|token|sig|signature)=\S+",r"\1=[redacted]",msg)
    return type(exc).__name__+": "+msg[:750]

def run_batch(mode,ids):
    path=LOGS/f"{mode}.json"
    rows={}
    report={"mode":mode,"start_utc":dt.datetime.now(dt.timezone.utc).isoformat(),
            "required":list(ids),"version":VERSION,"success":False,"windows":rows}
    save_json(path,report)
    for i,cid in enumerate(ids,1):
        print(f"[{i}/{len(ids)}] {cid} EPSG:{BY_ID[cid]['epsg']}",flush=True)
        try:
            state=build(BY_ID[cid])
            rows[cid]={"status":state}
        except Exception as ex:
            rows[cid]={"status":"failed","error":safe_exception(ex)}
            print("  FAIL",rows[cid]["error"],flush=True)
        save_json(path,report)
    n=sum(r["status"] in ("cached","built") for r in rows.values())
    report.update(success=n==len(ids),passed=n,failed=len(ids)-n)
    save_json(path,report)
    print(f"{mode}: PASS {n}/{len(ids)}, FAIL {len(ids)-n}; logs/{path.name}")
    return report["success"]

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    group=parser.add_mutually_exclusive_group()
    group.add_argument("--audit",action="store_true",help="verify submitted tiles and metrics without network access")
    group.add_argument("--pilot",action="store_true",help="verify one old and one new window")
    group.add_argument("--all",action="store_true",help="run 40 only when both pilot windows passed")
    group.add_argument("--ids",nargs="+",choices=list(BY_ID),help="small diagnostic batch of up to 3")
    args=parser.parse_args()
    if args.ids and len(args.ids)>3:
        parser.error("use --pilot and --all for production")
    validate()
    if args.audit:
        for city in CITIES:
            valid_record(city,ROOT/"tiles"/city["id"])
        print("PASS 40 windows, 200 PNG tiles")
        return 0
    if args.all:
        path=LOGS/"pilot.json"
        pilot=read_json(path) if path.exists() else {}
        if not (pilot.get("success") and pilot.get("version")==VERSION and pilot.get("required")==list(PILOT)
                and all(ready(BY_ID[k]) for k in PILOT)):
            print("STOP: pilot has not passed. No full-batch network requests made.")
            return 2
        return 0 if run_batch("phase1",[c["id"] for c in CITIES]) else 1
    if args.ids:
        return 0 if run_batch("subset",list(dict.fromkeys(args.ids))) else 1
    return 0 if run_batch("pilot",PILOT) else 1

if __name__=="__main__":
    sys.exit(main())
