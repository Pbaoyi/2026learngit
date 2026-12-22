"""环古城河交通模型。坐标均为 UTM 51N 米。"""
from pathlib import Path
import math, json, csv, statistics as stats, itertools, functools
import networkx as nx
import numpy as np
from pyproj import Transformer
from shapely import Point, LineString, STRtree, box, union_all, get_parts
from shapely.geometry import shape, mapping
from shapely.ops import substring
from shapely import transform as _transform
def transform(fn,geom):return _transform(geom,fn,interleaved=False)
P=Path(__file__).resolve().parents[1]
O=P/'结果'; F=P/'图件'
O.mkdir(exist_ok=True);F.mkdir(exist_ok=True)
proj=Transformer.from_crs(4326,32651,always_xy=True).transform
back=Transformer.from_crs(32651,4326,always_xy=True).transform
D=json.loads((P/'数据/suzhou.json').read_text(encoding='utf8'))
tags={i:t for i,t,n in D['ways']}
pos={k:proj(x,y) for i,t,ns in D['ways'] for k,x,y in ns}
ways={i:[n[0] for n in ns] for i,t,ns in D['ways'] if len(ns)>=2}
line={i:LineString([pos[k] for k in ns]) for i,ns in ways.items()}
axis=line[741784743]
ids=[44660543,116730253,44660549,419912508]
bridges=[line[i].intersection(axis) for i in ids]
base=axis.project(bridges[0])
river=substring(axis,base,axis.project(bridges[-1]))
loc=[river.project(z) for z in bridges]
water=union_all([transform(proj,shape(g)) for i,n,g in D['water'] if shape(g).intersects(box(120.605,31.267,120.675,31.342))])
def cross(s):
    p=river.interpolate(s)
    a,b=[river.interpolate(min(river.length,max(0,s+x))) for x in [-25,25]]
    u=(b.y-a.y)/a.distance(b);v=(a.x-b.x)/a.distance(b)
    return lambda d:Point(p.x+u*d,p.y+v*d)
def shore(s):
    f=cross(s);c=LineString([f(-200),f(200)])
    for g in get_parts(c.intersection(water)):
        if g.geom_type=='LineString' and g.distance(f(0))<1:
            return [c.project(Point(g.coords[i]))-200 for i in (0,-1)]

def allowed(t):
    return (t.get('highway') in ('residential','pedestrian','footway','path','service','primary','secondary','tertiary','unclassified','living_street','steps','road','primary_link','secondary_link','tertiary_link') or (t.get('highway')=='cycleway' and t.get('foot') in ('yes','designated'))) and t.get('foot',t.get('access')) not in ('no','private','customers','delivery','agricultural','military') and t.get('area')!='yes' and t.get('sidewalk')!='no'
block={int(k) for k,t in D['barriers'].items() if t.get('foot',t.get('access')) in ('private','no') or t.get('barrier') in ('wall','fence','planter')}
def build(radius=3000):
    g=nx.Graph()
    area=river.buffer(radius)
    for i,ns in ways.items():
        t=tags[i]
        if not allowed(t) or not area.intersects(line[i]):continue
        for a,b in zip(ns,ns[1:]):
            if a in block or b in block or a==b:continue
            if not (area.covers(Point(pos[a])) and area.covers(Point(pos[b]))):continue
            g.add_edge(a,b,w=math.dist(pos[a],pos[b]),way=i)
    return g
# 对道路加密，允许同一条边上的起终点分别接入，不跨越临近但不连通的道路。
def densify(g):
    serial=-1
    for a,b,d in list(g.edges(data=True)):
        if d['w']<=10 or river.distance(LineString([pos[a],pos[b]]))>800:continue
        steps=math.ceil(d['w']/10)
        g.remove_edge(a,b);u=a
        for j in range(1,steps+1):
            v=b if j==steps else serial
            if v!=b:
                pos[v]=tuple(x+(y-x)*j/steps for x,y in zip(pos[a],pos[b]));serial-=1
            g.add_edge(u,v,w=d['w']/steps,way=d['way']);u=v
def sign(pt):
    s=river.project(pt);f=cross(s);c=f(0);v=f(1)
    return 1 if (pt.x-c.x)*(v.x-c.x)+(pt.y-c.y)*(v.y-c.y)>0 else -1
G=build();densify(G)
# 跨河边全部在路由图中，落点限定在岸上。
def targets():
    for n in G:
        p=Point(pos[n])
        if p.distance(river)>730 or water.contains(p):continue
        if all(tags[d['way']].get('bridge')=='yes' for d in G[n].values()):continue
        yield n
nodes=sorted(targets())
tree=STRtree([Point(pos[n]) for n in nodes])
sides={n:sign(Point(pos[n])) for n in nodes}
def snap(p,side,limit=50):
    res=sorted((p.distance(Point(pos[nodes[j]])),nodes[j]) for j in tree.query(p,predicate='dwithin',distance=limit) if sides[nodes[j]]==side)
    for d,n in res:
        if LineString([p,pos[n]]).intersection(water).length<1:return n,d
    return None,None
def get_pair(s,offset=50,limit=50):
    banks=shore(s)
    if not banks:return None
    f=cross(s)
    (a,da),(b,db)=[snap(f(d+side*offset),side,limit) for d,side in zip(banks,[-1,1])]
    if a is None or b is None:return None
    return a,b,da,db
def route(g,a,b):
    try:
        ns=nx.shortest_path(g,a,b,weight='w')
        return LineString([pos[n] for n in ns]),[g[u][v]['way'] for u,v in zip(ns,ns[1:])]
    except (nx.NetworkXNoPath,nx.NodeNotFound):return None,[]
def without(g,ways_out):
    h=g.copy()
    h.remove_edges_from([(a,b) for a,b,d in g.edges(data=True) if d['way'] in ways_out])
    return h
closed=without(G,{116730253})

