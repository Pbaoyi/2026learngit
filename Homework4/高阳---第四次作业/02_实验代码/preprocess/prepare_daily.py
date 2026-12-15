"""可选预处理，已有 data/ 时可直接复算评分，无需再次下载原始数据。

在 02_实验代码 下依次执行
    python preprocess/prepare_daily.py --raw <解压后的日尺度数据根目录>
    python preprocess/groups.py
原始目录应包含 A_basins_total_upstrm、B_basins_intermediate_all、D_gauges。
输出保存在 preprocess/data/，便于与正式 data/ 比较。正式实验的校验清单按
文件字节核验，重新压缩的 npz 可能校验值不同，需按数组内容核对。
"""
from pathlib import Path
import argparse, json
import numpy as np
import pandas as pd
import networkx as nx
from pyproj import CRS, Transformer
from scipy.spatial.distance import cdist

DATES=pd.date_range("1981-01-01","2017-12-31",freq="D")
DKEY=(DATES.year*10000+DATES.month*100+DATES.day).to_numpy()
A,B=np.searchsorted(DKEY,[20060101,20110101])
P,S,T=slice(0,A),slice(A,B),slice(B,None)
MET=['prec','2m_temp_mean','total_et']
def daily(path,cols):
    d=pd.read_csv(path,sep=';',usecols=['YYYY','MM','DD']+cols,na_values=['-999','-999.0'])
    # B-series meteorology extends through 2019. Discharge ends in 2017.
    d=d.loc[d.YYYY.between(DATES[0].year,DATES[-1].year)]
    key=(d.YYYY*10000+d.MM*100+d.DD).to_numpy()
    k=np.searchsorted(DKEY,key)
    if (k>=len(DKEY)).any() or not np.array_equal(DKEY[k],key) or (np.diff(k)<=0).any():
        raise ValueError('Noncalendar or repeated dates in '+str(path))
    out=np.full((len(DATES),len(cols)),np.nan,np.float32)
    out[k]=d[cols].to_numpy(dtype=np.float32)
    out[out==-999]=np.nan
    return out

def weights(w):
    z=w.sum(axis=1,keepdims=True)
    return w/np.where(z>0,z,1)

def neighbors(scores,k):
    s=scores.copy()
    np.fill_diagonal(s,-np.inf)
    order=np.argsort(-s,axis=1,kind='stable')
    rank=np.argsort(order,axis=1)
    return weights(np.where(rank<np.broadcast_to(k,len(s))[:,None],np.maximum(0,s),0))

def matrices(xy,edges,k):
    n=len(xy)
    dist=cdist(xy,xy)/1000
    scale=np.median(np.sort(dist,axis=1)[:,k])
    geo=np.exp(-dist/max(scale,1e-6))
    # Pairwise complete observations; training dates only.
    river=np.zeros((n,n))
    for u,v in edges: river[v,u]=1
    return dict(river=weights(river),geo=neighbors(geo,k),
                matched=neighbors(geo,river.sum(1).astype(int)))

def build(cache,out,root=None,k=3):
    out.mkdir(parents=True,exist_ok=True)
    ga=cache/'D_gauges'
    b=cache/'B_basins_intermediate_all'
    paths=dict(stations=ga/'1_attributes/Gauge_attributes.csv',
               hierarchy=b/'1_attributes/Gauge_hierarchy.csv',reach=b/'1_attributes/Stream_dist.csv',
               upstream=cache/'A_basins_total_upstrm/1_attributes/Catchment_attributes.csv')
    def table(name):
        return pd.read_csv(paths[name],sep=';',encoding='cp1252',index_col='ID')
    stations=table('stations')
    topo=table('hierarchy')
    reaches=table('reach')
    area=table('upstream')[['area_calc','elev_mean','slope_mean','forest_fra']]
    df=stations.loc[topo.index,['name','river','lon','lat','region','degimpact']].join(topo).join(area)
    df.index.name='ID'
    prj=ga/'3_shapefiles/Gauges.prj'
    crs=CRS.from_wkt(prj.read_text()) if prj.exists() else CRS.from_epsg(3035)
    if not crs.is_projected or crs.axis_info[0].unit_conversion_factor!=1:
        raise ValueError('Expected projected metres; inspect stations.prj first')
    df=df.rename(columns={'lon':'x_m','lat':'y_m'})
    df['lon'],df['lat']=Transformer.from_crs(crs,4326,always_xy=True).transform(df.x_m.values,df.y_m.values)
    if not (df.lon.between(4,21)&df.lat.between(43,53)).all(): raise ValueError('Unexpected positions')
    g=nx.DiGraph()
    g.add_nodes_from(df.index)
    for i,j in topo.NEXTDOWNID.items():
        if j>0:
            if int(reaches.loc[i,'NEXTDOWNID'])!=j: raise ValueError(f'Conflicting reach for {i}')
            g.add_edge(int(i),int(j),km=float(reaches.loc[i,'dist_hdn']))
    if not nx.is_directed_acyclic_graph(g): raise ValueError('Cycle in river topology')
    print('Checking daily observations at',len(df),'stations',flush=True)
    Q={}; flags={}
    for i in df.index:
        z=daily(ga/f'2_timeseries/daily/ID_{i}.csv',['qobs','ckhs','qceq','qcol'])
        q=z[:,0].copy()
        q[q<0]=np.nan
        Q[i]=q
        flags[i]=z[:,1:].copy()
        for seg,sl in [('train',P),('val',S),('test',T)]:
            valid_obs=np.isfinite(q[sl])
            df.loc[i,'checked_'+seg]=float(np.mean(z[sl,1][valid_obs]==1)) if valid_obs.any() else 0
        runs=np.diff(np.flatnonzero(np.r_[True,np.isfinite(q),True]))-1
        df.loc[i,'max_gap_days']=int(runs.max())
        df.loc[i,'missing_days']=int(np.isnan(q).sum())
        for seg,sl in [('train',P),('val',S),('test',T)]:
            df.loc[i,'coverage_'+seg]=np.isfinite(q[sl]).mean()
        df.loc[i,'checked_fraction']=np.mean(z[np.isfinite(q),1]==1) if np.isfinite(q).any() else 0
        for f,col in enumerate(['qceq','qcol'],2): df.loc[i,col+'_positive']=np.sum(z[:,f]>0)
    # Only coverage, not model performance or test discharge magnitude, drives selection.
    eligible=(df.coverage_train>=.8)&(df.coverage_val>=.9)&(df.coverage_test>=.9)
    df['eligible']=eligible
    df.to_csv(out/'station_screen.csv',encoding='utf-8-sig')
    valid=g.subgraph(df.index[eligible])
    candidates=[]
    for i in valid:
        nodes=nx.ancestors(valid,i)|{i}
        candidates.append((i,len(nodes),len(nx.ancestors(g,i))+1))
    cat=pd.DataFrame(candidates,columns=['outlet','usable','all_upstream'])
    cat.to_csv(out/'candidate_outlets.csv',index=False)
    opt=cat[cat.usable.between(50,100)].copy()
    for idx,i in opt.outlet.items():
        members=sorted(nx.ancestors(valid,i)|{i})
        subset=df.loc[members]
        opt.loc[idx,'station']=df.loc[i,'name']
        opt.loc[idx,'river']=df.loc[i,'river']
        opt.loc[idx,'retention']=len(members)/(1+len(nx.ancestors(g,i)))
        opt.loc[idx,'receivers']=sum(valid.in_degree(j)>0 for j in members)
        opt.loc[idx,'junctions']=sum(valid.in_degree(j)>1 for j in members)
        opt.loc[idx,'strong_impact']=(subset.degimpact=='s').mean()
        for col in ['coverage_train','coverage_val','coverage_test','checked_fraction','checked_test']:
            opt.loc[idx,col]=subset[col].mean()
    opt=opt.sort_values(['coverage_train','retention'],ascending=False)
    opt.to_csv(out/'shortlist.csv',index=False,encoding='utf-8-sig')
    if not root:
        opts=[(i,n,total) for i,n,total in candidates if 50<=n<=100]
        if not opts: raise ValueError('No 50-100 station network. Inspect candidate_outlets.csv and set --outlet.')
        root=int(opt.iloc[0].outlet)
    if root not in valid: raise ValueError('Outlet is not eligible')
    ids=sorted(nx.ancestors(valid,root)|{root})
    graph=valid.subgraph(ids).copy()
    if len(ids)<=k or not nx.is_weakly_connected(graph):raise ValueError('Network too small or disconnected')
    index={i:j for j,i in enumerate(ids)}
    excl=df.loc[sorted(nx.ancestors(g,root)-set(ids))].copy()
    excl['reason']=np.where(excl['eligible'],'disconnected_after_screen','coverage')
    excl.to_csv(out/'excluded.csv',encoding='utf-8-sig')
    df=df.loc[ids].copy()
    df['cut_inputs']=[g.in_degree(i)-graph.in_degree(i) for i in ids]
    df['is_outlet']=df.index==root
    df['input_position']=np.arange(len(ids))
    df['in_network_down']=[next(iter(graph.successors(i)),0) for i in ids]
    df['in_network_up']=[','.join(map(str,sorted(graph.predecessors(i)))) for i in ids]
    for u,v in graph.edges:
        if str(u) not in str(topo.loc[v,'NEXTUPID']).split(','): raise ValueError('Invalid upstream reference')
    df['indegree']=[graph.in_degree(i) for i in ids]
    df['upstream_n']=[len(nx.ancestors(graph,i)) for i in ids]
    df['betweenness']=pd.Series(nx.betweenness_centrality(graph))
    df['outlet_km']=[nx.shortest_path_length(graph,i,root,weight='km') for i in ids]
    df.to_csv(out/'nodes.csv',encoding='utf-8-sig')
    e=pd.DataFrame([(u,v,d['km']) for u,v,d in graph.edges(data=True)],columns=['up','down','km'])
    if e.km.isna().any() or (e.km<0).any(): raise ValueError('Invalid reach lengths')
    e['slope']=reaches.loc[e.up,'strm_slope'].values
    e['drop_m']=reaches.loc[e.up,'elev_diff'].values
    e.to_csv(out/'edges.csv',index=False)
    q=np.column_stack([Q[i] for i in ids])
    met=np.stack([daily(b/f'2_timeseries/daily/ID_{i}.csv',MET) for i in ids],axis=1)
    raw=np.concatenate([met,q[...,None]],axis=2)
    mask=np.isfinite(raw)
    mu=np.nanmean(raw[P].astype('d'),axis=0)
    sd=np.nanstd(raw[P].astype('d'),axis=0)
    if not np.isfinite(sd).all() or (sd[:,-1]<1e-6).any(): raise ValueError('Missing or constant training flow')
    sd[sd<1e-6]=1
    # The observation masks are explicit; no future-day interpolation.
    x=np.concatenate([np.where(mask,(raw-mu)/sd,0),mask],axis=2).astype('f')
    graphs=matrices(df[['x_m','y_m']].values,[(index[u],index[v]) for u,v in graph.edges],k)
    np.savez_compressed(out/'series.npz',x=x,q=q,mu=mu,sd=sd,dates=DKEY,ids=ids,split=[A,B],
                        **{name:w.astype('f') for name,w in graphs.items()})
    np.savez_compressed(out/'observations.npz',raw=raw,flags=np.stack([flags[i] for i in ids],axis=1),
                        names=MET+['qobs'],flag_names=['ckhs','qceq','qcol'],dates=DKEY,ids=ids)
    features=[]
    for i,r in df.iterrows():
        features.append(dict(type='Feature',properties=dict(id=int(i),name=r['name'],river=r.river,indegree=int(r.indegree),outlet=i==root),
                             geometry=dict(type='Point',coordinates=[r.lon,r.lat])))
    (out/'gauges.geojson').write_text(json.dumps(dict(type='FeatureCollection',features=features),ensure_ascii=False),encoding='utf-8')
    meta=dict(outlet=int(root),name=df.loc[root,'name'],river=df.loc[root,'river'],stations=len(ids),
              edges=len(e),crs='ETRS89 / LAEA Europe (EPSG:3035)',k=k,train_end=20051231,validation_end=20101231,
              start=19810101,end=20171231,variables=MET+['qobs'],source='https://doi.org/10.5281/zenodo.5153305',
              upstream_total=len(nx.ancestors(g,root))+1,met_missing=int(np.isnan(met).sum()),
              coverage_min=[float(df['coverage_'+x].min()) for x in ['train','val','test']])
    (out/'metadata.json').write_text(json.dumps(meta,ensure_ascii=False,indent=2),encoding='utf-8')
    if int(root)==613:
        from basin import extract_boundary
        extract_boundary(cache,out/'basin_613.npz')
    rows=[]
    for period,sl in [('Train',P),('Validation',S),('Test',T),('All',slice(None))]:
        ok=np.isfinite(q[sl])
        checked=np.stack([flags[i] for i in ids],axis=1)[sl,:,0]
        rows.append(dict(period=period,days=len(ok),missing=ok.size-ok.sum(),coverage=ok.mean(),
                       min_coverage=ok.mean(0).min(),checked_share=(checked[ok]==1).mean(),
                       complete_stations=ok.all(0).sum()))
    pd.DataFrame(rows).to_csv(out/'quality.csv',encoding='utf-8-sig',index=False)
    print(json.dumps(meta))

if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('--raw',type=Path,required=True,help='已解压的 LamaH-CE 日尺度目录')
    p.add_argument('--out',type=Path,default=Path(__file__).resolve().parent/'data')
    p.add_argument('--outlet',type=int)
    p.add_argument('--k',type=int,default=3)
    a=p.parse_args()
    if a.out.resolve()==Path(__file__).resolve().parents[1]/'data':
        p.error('请输出到独立目录，保留正式训练数据的校验值。')
    build(a.raw,a.out,a.outlet,a.k)
