"""Check the daily experiment and plot the observed subnetwork. Run after prepare_daily.py."""
import numpy as np, pandas as pd, networkx as nx
from pathlib import Path
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from matplotlib.font_manager import FontProperties
from matplotlib.patches import PathPatch
from matplotlib.path import Path as MPath
from matplotlib.lines import Line2D
base_dir=Path(__file__).resolve().parents[1]
out=base_dir/'redrawn'/'A_汇报图'
out.mkdir(parents=True,exist_ok=True)
d=base_dir/'data'
s=pd.read_csv(d/'nodes.csv',index_col='ID')
edges=pd.read_csv(d/'edges.csv')
cut=pd.read_csv(d/'excluded.csv',index_col='ID')
a=np.load(d/'series.npz',allow_pickle=False)
b=np.load(d/'observations.npz',allow_pickle=False)
t1,t2=a['split']
raw,flags=b['raw'],b['flags']
q=a['q']; x=a['x']; ids=a['ids']
G=nx.from_pandas_edgelist(edges,'up','down','km',create_using=nx.DiGraph)
assert G.number_of_edges()==len(s)-1 and nx.is_directed_acyclic_graph(G)
assert set(nx.ancestors(G,613))==set(s.index)-{613}
assert all((edges.km>0)) and np.array_equal(ids,s.index) and np.array_equal(ids,b['ids'])
assert np.array_equal(a['dates'],b['dates']) and np.all(np.diff(pd.to_datetime(a['dates'].astype(str))).astype('timedelta64[D]').astype(int)==1)
assert np.allclose(q,raw[:,:,3],equal_nan=True) and np.isfinite(x).all()
assert np.array_equal(x[:,:,4:],np.isfinite(raw)) and np.all(x[:,:,:4][~np.isfinite(raw)]==0)
assert np.allclose(a['mu'],np.nanmean(raw[:t1].astype(float),axis=0))
assert np.allclose(a['sd'],np.nanstd(raw[:t1].astype(float),axis=0))
assert np.allclose((x[:,:,:4]*a['sd']+a['mu'])[np.isfinite(raw)],raw[np.isfinite(raw)],atol=.0001)
for key in ['river','matched','geo']:
    w=a[key]
    assert np.isfinite(w).all() and (w>=0).all() and w.shape==(len(s),len(s))
    assert np.allclose(w.sum(1), (s.indegree>0).astype(int) if key in ['river','matched'] else 1)
assert np.array_equal((a['river']>0).sum(1),(a['matched']>0).sum(1))
assert set((int(ids[j]),int(ids[i])) for i,j in zip(*np.where(a['river']>0)))==set(G.edges)
mask=np.isfinite(q)
rows=[]
for name,sl in [('Train',slice(0,t1)),('Validation',slice(t1,t2)),('Test',slice(t2,None)),('All',slice(None))]:
    ok=mask[sl]
    rows.append(dict(period=name,days=len(ok),missing=ok.size-ok.sum(),coverage=ok.mean(),min_coverage=ok.mean(0).min(),
                     checked_share=(flags[sl,:,0][ok]==1).mean(),complete_stations=ok.all(0).sum()))
quality=pd.DataFrame(rows)

with np.load(d/'basin_613.npz') as basin:
    xy,parts=basin['xy'],basin['parts']
paths=[MPath(v,closed=True) for v in np.split(xy,parts[1:])]
ink='#12334A'; teal='#007E78'; blue='#146394'; gray='#587285'; orange='#CE5B25'
font=Path('C:/Windows/Fonts/msyh.ttc')
if font.exists(): plt.rcParams['font.family']=FontProperties(fname=str(font)).get_name()
else: plt.rcParams['font.family']=['Noto Sans CJK SC','DejaVu Sans']
plt.rcParams['axes.unicode_minus']=False
fig=plt.figure(figsize=(12,8),facecolor='white')
def txt(x,y,st,sz=11,c=ink,bold=False):
    fig.text(x,y,st,fontsize=sz,color=c,weight='bold' if bold else 'normal',va='center')
txt(.045,.942,'多瑙河上游  /  英戈尔施塔特子河网',21,ink,True)
ax=fig.add_axes([.025,.075,.682,.797])
ax.add_patch(PathPatch(MPath.make_compound_path(*paths),facecolor='#E6F1F2',edgecolor='#8DABAD',lw=.7))
def pos(i):return s.loc[i,['x_m','y_m']].to_numpy(float)/1000
for u,v in G.edges:
    p1=pos(u);p2=pos(v)
    ax.plot(*np.stack([p1,p2]).T,color='#438B9E',lw=1+np.log1p(s.at[u,'upstream_n'])*.27,zorder=2)
    if np.linalg.norm(p1-p2)>11:
        mid=p1+(p2-p1)*.53
        ax.annotate('',xy=mid,xytext=mid-(p2-p1)*.25,arrowprops=dict(arrowstyle='-|>',lw=1,color='#276E87',shrinkA=0,shrinkB=0,mutation_scale=9))
ax.scatter(cut.x_m/1000,cut.y_m/1000,s=24,marker='x',lw=1.2,color='#98A0A8',zorder=3)
for count,col,size in [(0,teal,30),(1,blue,40),(2,ink,63)]:
    f=s[(s.indegree.clip(upper=2)==count)&(s.index!=613)]
    ax.scatter(f.x_m/1000,f.y_m/1000,s=size,c=col,ec='white',lw=.85,zorder=4)
ax.scatter(*pos(613),c=orange,s=105,marker='D',ec='white',zorder=6)
for i,label,offset in [(613,'613  英戈尔施塔特',(-63,26)),(612,'612  多瑙沃特',(-82,5)),(610,'610  新乌尔姆',(-65,28)),(639,'639  奥格斯堡',(13,-6)),(33,'33  莱希',(18,-5))]:
    ax.annotate(label,xy=pos(i),xytext=offset,textcoords='offset points',fontsize=9.5,color=orange if i==613 else ink,zorder=8,arrowprops=dict(arrowstyle='-',color=gray,lw=.8,shrinkB=5),bbox=dict(boxstyle='round,pad=.18',facecolor='white',edgecolor='none',alpha=.9))
ax.set(xlim=(min(4180,xy[:,0].min()-9),max(4465,xy[:,0].max()+9)),ylim=(min(2656,xy[:,1].min()-9),max(2888,xy[:,1].max()+9)),aspect='equal'); ax.axis('off')
ax.plot([4205,4255],[2678,2678],c=ink,lw=2,marker='|',ms=7)
ax.text(4230,2682,'50 km',ha='center',fontsize=9,color=ink)
ax.annotate('N',(4209,2848),ha='center',color=ink,weight='bold')
ax.annotate('',(4209,2846),(4209,2834),arrowprops=dict(arrowstyle='-|>',color=ink))
fig.add_artist(Line2D([.714,.714],[.09,.871],lw=1,color='#D6E3E6'))
txt(.745,.819,'74 站  /  73 条有向边',16,ink,True)
txt(.745,.75,'出口集水面积约 20,161 km²',10,gray)
for y,color,mark,label in [(.679,teal,'o','36 个无入边站'),(.633,blue,'o','19 个单一上游站'),(.587,ink,'o','18 个汇合站（不含出口）'),(.541,orange,'D','1 个出口站'),(.495,'#98A0A8','x','22 个未纳入站')]:
    fig.add_artist(Line2D([.752],[y],marker=mark,markersize=7,color=color,transform=fig.transFigure,ls='none'))
    txt(.771,y,label,10.5)
txt(.745,.411,'流量记录覆盖率',13,ink,True)
for i,(period,val) in enumerate(zip(['训练期  1981–2005','验证期  2006–2010','测试期  2011–2017'],quality.coverage)):
    txt(.745,.353-.056*i,period,10,gray); txt(.912,.353-.056*i,f'{val:.2%}',10,teal,True)
fig.savefig(out/'A0_研究区与测站筛选.png',dpi=175)
plt.close(fig)
