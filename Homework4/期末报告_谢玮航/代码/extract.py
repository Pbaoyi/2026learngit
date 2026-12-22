"""将原始 PBF 裁剪为路网、入口、河道中心线与水面。保留 OSM 共享节点。"""
from pathlib import Path
import osmium as o, shapely as sh, json, hashlib
from shapely.geometry import mapping
P=Path(__file__).resolve().parents[1]/'数据'
f=P/'jiangsu-261213.osm.pbf'
print('SHA256',hashlib.sha256(f.read_bytes()).hexdigest())
factory=o.geom.WKBFactory()
B=sh.box(120.586,31.255,120.693,31.355)
D=dict(ways=[],barriers={},water=[])
class Clip(o.SimpleHandler):
 def node(self,n):
    if 'barrier' in n.tags or 'access' in n.tags or 'foot' in n.tags:
        if 120.586<n.location.lon<120.693 and 31.255<n.location.lat<31.355:
            D['barriers'][n.id]=dict(n.tags)
 def way(self,w):
    if 'highway' not in w.tags and 'waterway' not in w.tags:return
    if len(w.nodes)<2 or not w.nodes[0].location.valid():return
    if any(a.location.valid() and 120.586<a.lon<120.693 and 31.255<a.lat<31.355 for a in w.nodes):
        D['ways'].append([w.id,dict(w.tags),[(n.ref,n.lon,n.lat) for n in w.nodes if n.location.valid()]])
 def area(self,a):
    if a.tags.get('natural')!='water' and a.tags.get('waterway')!='riverbank':return
    try:g=sh.from_wkb(factory.create_multipolygon(a))
    except (RuntimeError,ValueError):return
    if B.intersects(g):
        D['water'].append([a.orig_id(),a.tags.get('name'),mapping(sh.make_valid(g).intersection(B))])
import os
os.chdir(P)
Clip().apply_file(f.name,locations=True,idx='flex_mem')
print({k:len(v) for k,v in D.items()})
(P/'suzhou.json').write_text(json.dumps(D,ensure_ascii=False),encoding='utf8')

