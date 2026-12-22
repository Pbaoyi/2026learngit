"""分析主程序。全程本地，无在线导航或手工改数。"""
from model import *
from collections import Counter
def save(name,rows):
    if not rows:return
    with (O/(name+'.csv')).open('w',newline='',encoding='utf-8-sig') as fp:
        w=csv.DictWriter(fp,fieldnames=list(dict.fromkeys(k for r in rows for k in r)))
        w.writeheader()
        for row in rows:w.writerow({k:round(v,4) if isinstance(v,float) else v for k,v in row.items()})
def geo(name,rows):
    out=[dict(type='Feature',geometry=mapping(transform(back,g)),properties=p) for g,p in rows]
    (O/(name+'.geojson')).write_text(json.dumps(dict(type='FeatureCollection',features=out),ensure_ascii=False),encoding='utf8')
def span(l):
    return sum(g.length>0.5 for g in get_parts(water.intersection(l)))
def sample(step,offset,limit=50,graph=G):
    rows=[];seen=set()
    for s in range(offset,int(river.length),step):
        d=dict(s=s,section='苏大段' if s<loc[2] else '二郎巷段',status='无岸线')
        rows.append(d)
        bank=shore(s)
        if not bank:continue
        d['width']=bank[1]-bank[0]
        p=get_pair(s,50,limit)
        if not p:d.update(status='缺落点');continue
        a,b,da,db=p
        l=LineString([pos[a],pos[b]])
        d.update(a=a,b=b,snap1=da,snap2=db,d=l.length)
        if not 80<=l.length<=400:d.update(status='距离范围外');continue
        if span(l)!=1 or not l.crosses(river):d.update(status='穿水异常');continue
        if (a,b) in seen:d.update(status='重复');continue
        seen.add((a,b))
        r,rs=route(graph,a,b)
        if r is None:d.update(status='无路径');continue
        bid=next((i for i,w in enumerate([{44660543,51229445},{116730253},{44660549},{419912508,501926969}]) if w.intersection(rs)),None)
        d.update(status='可达',L=r.length,E=r.length-l.length,R=r.length/l.length,bridge=['相门桥','东吴桥','葑门桥','竹辉桥'][bid] if bid!=None else '其他')
    return rows
def valid(rows):return [r for r in rows if 'E' in r]
def summary(ds):
    return dict(n=len(ds),med_d=stats.median(r['d'] for r in ds),med_L=stats.median(r['L'] for r in ds),med_E=stats.median(r['E'] for r in ds),med_R=stats.median(r['R'] for r in ds))
# 同岸对照：从道路节点以40米最小间距系统稀疏化。匹配距离、方向、附近路口密度。
def controls(rows):
    pts=[]
    occupied=set()
    for j,n in enumerate(nodes):
        if n in occupied:continue
        pt=Point(pos[n])
        if river.distance(pt)>550:continue
        pts.append(n);occupied.update(nodes[k] for k in tree.query(pt,predicate='dwithin',distance=40))
    arr=np.asarray([pos[n] for n in pts]);side=np.array([sides[n] for n in pts])
    junctions=STRtree([Point(pos[n]) for n in G if G.degree(n)>=3])
    ctrl=without(G,set(ids+[51229445,501926969]))
    matches=[]
    for r in rows:
        a,b=r['a'],r['b'];vec=np.subtract(pos[a],pos[b]);mid=np.mean([pos[a],pos[b]],axis=0)
        count=len(junctions.query(Point(mid),predicate='dwithin',distance=250))
        for k in [-1,1]:
            ix=np.where((np.linalg.norm(arr-mid,axis=1)<720)&(side==k))[0]
            j,h=np.triu_indices(len(ix),1);j,h=ix[j],ix[h]
            dif=arr[j]-arr[h];dist=np.linalg.norm(dif,axis=1)
            gap=np.linalg.norm((arr[j]+arr[h])/2-mid,axis=1)
            angle=np.arccos(np.clip(abs(dif@vec)/(dist*r['d']),0,1))*180/math.pi
            rel=abs(dist/r['d']-1)
            rank=rel*10+gap/500+angle/45
            idx=np.where((rel<=.15)&(gap<=500)&(angle<=45))[0]
            options=[]
            for z in idx[np.argsort(rank[idx])]:
                if len(options)>=30 and any(q[0]<=.10 for q in options):break
                x,y=pts[j[z]],pts[h[z]]
                l=LineString([pos[x],pos[y]])
                if l.intersects(water):continue
                density=len(junctions.query(l.centroid,predicate='dwithin',distance=250))
                options.append((float(rel[z]),float(rank[z]+abs(count-density)/max(count,4)),x,y,l.length,float(gap[z]),float(angle[z]),density))
            for err,rank0,x,y,dist0,offset,az,density in sorted(options,key=lambda a:(a[0]>.1,a[1])):
                path,_=route(ctrl,x,y)
                if path is None or path.intersects(axis):continue
                matches.append(dict(s=r['s'],bank=k,n1=x,n2=y,d=dist0,L=path.length,E=path.length-dist0,error=err,midgap=offset,angle=az,cross_junction=count,control_junction=density))
                break
    for row in rows:
        for tol,key in [(.1,'delta'),(.15,'delta15')]:
            values=[m['E'] for m in matches if m['s']==row['s'] and m['error']<=tol]
            if len(values)==2:row[key]=row['E']-stats.mean(values)
    return matches
def candidates():
    slots=[]
    for i,(a,b) in enumerate(zip(loc,loc[1:])):
        for j in [1,2,3]:
            s=a+(b-a)*j/4
            v=dict(site='ABC'[i]+str(j),s=s,status='缺落点')
            slots.append(v)
            q=get_pair(s,20,50)
            if not q:continue
            x,y,*_=q
            l=LineString([pos[x],pos[y]])
            if span(l)!=1 or not l.crosses(river):v['status']='穿水异常';continue
            v.update(status='纳入',a=x,b=y,link=l.length)
    return slots
def experiment(rows,slots,g=G,mul=1.2):
    scores=[];benefits=[]
    for slot in slots:
        if 'link' not in slot:continue
        x,y=slot['a'],slot['b'];cost=mul*slot['link']
        X,Y=[nx.single_source_dijkstra_path_length(g,n,weight='w') for n in (x,y)]
        savings=[]
        for r in rows:
            a,b=r['a'],r['b']
            via=min(X.get(a,math.inf)+Y.get(b,math.inf),X.get(b,math.inf)+Y.get(a,math.inf))+cost
            gain=max(0.,r['L']-via)
            savings.append(gain)
            benefits.append(dict(site=slot['site'],s=r['s'],before=r['L'],after=r['L']-gain,saved=gain))
        scores.append(dict(site=slot['site'],s=slot['s'],factor=mul,link=cost,n=len(rows),mean=stats.mean(savings),max=max(savings),n100=sum(x>=100 for x in savings),benefited=sum(x>0 for x in savings)))
    return sorted(scores,key=lambda r:-r['mean']),benefits
if __name__=='__main__':
    rows=sample(50,25);ds=valid(rows)
    print(summary(ds),Counter(r['status'] for r in rows),Counter(r['bridge'] for r in ds))
    ctrl=controls(ds)
    save('断面清单',rows);save('同岸对照',ctrl)
    for r in rows:print(r['s'],r['status'],r.get('bridge',''),*[round(r.get(k,-1)) for k in ['d','L','E','delta']])
    slots=candidates();save('候选点',slots)
    scores,gain=experiment(ds,slots)
    print(scores)
    save('增桥排名',scores);save('逐断面节省',gain)

    sensitivity=[]; checks=[];tests=[]
    for step,start in [(50,25),(50,0),(100,50),(150,75),(100,25)]:
        sub=valid(sample(step,start));sc,_=experiment(sub,slots)
        sensitivity.append(dict(step=step,start=start,**summary(sub),**{v['site']:v['mean'] for v in sc}))
    save('采样敏感性',sensitivity)
    for mul in (1.,1.2,1.5):
        sc,_=experiment(ds,slots,G,mul);tests.extend(sc)
    save('接线敏感性',tests)
    restricted=without(G,{i for i,t in tags.items() if t.get('highway')=='service' and t.get('foot') not in ['yes','designated']})
    inside=river.buffer(1500);small=G.subgraph([n for n in G if inside.covers(Point(pos[n]))])
    for r in ds:
        out={'s':r['s'],'base':r['L']}; a,b=r['a'],r['b']
        path,rs=route(G,a,b)
        out['ways']=' '.join(str(i) for i in dict.fromkeys(rs))
        out['service']=any(tags[i].get('highway')=='service' for i in rs)
        for key,g in [('radius1500',small),('without_dongwu',closed),('no_service',restricted)]:
            path,_=route(g,a,b)
            out[key]=path.length if path else None
        checks.append(out)
    save('路网复核',checks)
    print('sampling',sensitivity)
    # 保存各方案的模拟最短路几何与优化前的路径以供 GIS 复核。
    sims=[]
    for v in scores:
        site=next(s for s in slots if s['site']==v['site'])
        h=G.copy()
        h.add_edge(site['a'],site['b'],way=-1,w=v['link'])
        for r in ds:
            newpath,rs=route(h,r['a'],r['b'])
            data=next(x for x in gain if x['s']==r['s'] and x['site']==v['site'])
            sims.append((newpath,dict(**data,cross_new=(-1 in rs))))
    geo('模拟路线',sims)
    print('risk',sum(r['service'] for r in checks),[(k,sum(r[k] is None for r in checks),sum(r[k]!=None and abs(r['base']-r[k])>.01 for r in checks)) for k in ('radius1500','without_dongwu','no_service')])
    # 完整移除未明确可步行的服务路后，重新选取端点并比较相同里程。主样本不变。
    import model
    backup=(model.G,model.nodes,model.tree)
    model.G=restricted;model.nodes=[n for n in nodes if restricted.degree(n)>0]
    model.tree=STRtree([Point(pos[n]) for n in model.nodes])
    try:
        sub=sample(50,25,graph=restricted)
        alt=candidates()
    finally:
        model.G,model.nodes,model.tree=backup
    save('排除服务路后重新落点',sub);save('排除服务路后候选点',alt)
    if valid(sub):
        sc,_=experiment(valid(sub),alt,restricted)
        save('排除服务路后排名',sc)
        print('restricted',summary(valid(sub)),[k['site'] for k in sc])
    geo('断面位置',[(river.interpolate(r['s']),r) for r in rows])
    geo('跨河路线',[(route(G,r['a'],r['b'])[0],r) for r in ds])
    geo('对照路线',[(route(without_graph,m['n1'],m['n2'])[0],m) for without_graph in [without(G,set(ids+[51229445,501926969]))] for m in ctrl])
    geo('模拟连接',[(LineString([pos[q['a']],pos[q['b']]]),q) for q in slots if 'link' in q])
    geo('河段',[(river,{'name':'相门桥至竹辉桥'})])
    geo('水面',[(water.intersection(river.buffer(800)),{'name':'OSM'})])
    print('ctrl',len(ctrl),len({(r['n1'],r['n2']) for r in ctrl}),np.percentile([r['delta'] for r in ds if 'delta' in r],[25,50,75]),sum(r.get('delta',0)>0 for r in ds))
    print('E',np.percentile([r['E'] for r in ds],[25,50,75]))
    assert all(r['L']>=r['d']-.01 for r in ds)
    for v in scores:
        site=next(r for r in slots if r['site']==v['site'])
        g2=G.copy()
        g2.add_edge(site['a'],site['b'],way=-1,w=v['link'])
        for r in ds:
            dist=nx.shortest_path_length(g2,r['a'],r['b'],weight='w')
            assert abs(dist-next(z['after'] for z in gain if z['s']==r['s'] and z['site']==site['site']))<1e-5
    print('PASS')

