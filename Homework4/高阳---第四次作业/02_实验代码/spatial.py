"""Descriptive spatial analysis. All flow statistics in this file use training dates only."""
from pathlib import Path
import argparse, os
import numpy as np
import pandas as pd
import networkx as nx
from scipy.spatial.distance import cdist
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt

BLUE='#226d89'
CORAL='#ca5639'
INK='#193646'
MUTED='#78939d'
plt.rcParams.update({'font.size':10,'axes.spines.top':False,'axes.spines.right':False,
    'text.color':INK,'axes.labelcolor':INK,'axes.titlecolor':INK,'axes.titleweight':'bold',
    'axes.spines.left':False,'axes.spines.bottom':False,'axes.grid':True,'axes.axisbelow':True,
    'grid.color':'#e4ebef','axes.titlepad':12,'pdf.fonttype':42})

def save(fig,out,name):
    out.mkdir(parents=True,exist_ok=True)
    for ext in ['png','pdf']:fig.savefig(out/(name+'.'+ext),dpi=210,bbox_inches='tight',facecolor='white')
    plt.close(fig)

def base(ax,xy,river):
    for j,i in zip(*np.nonzero(river)):
        ax.annotate('',xy=xy[j],xytext=xy[i],arrowprops=dict(arrowstyle='-|>',lw=.85,
                    mutation_scale=9,color='#839ba7',shrinkA=1.5,shrinkB=3),zorder=1)
    ax.set_aspect('equal')
    ax.set_xlabel('Easting (km)')
    ax.set_ylabel('Northing (km)')
    ax.margins(.08)

def load(data):
    nodes=pd.read_csv(data/'nodes.csv',index_col='ID')
    edges=pd.read_csv(data/'edges.csv')
    with np.load(data/'series.npz') as f:d=dict(f)
    assert (nodes.index.values==d['ids']).all()
    xy=nodes[['x_m','y_m']].to_numpy()/1000
    return nodes,edges,d,xy

def row(w):
    s=w.sum(1,keepdims=True)
    return w/np.where(s>0,s,1)

def bh(p):
    order=np.argsort(p)
    q=np.empty(len(p))
    q[order]=np.minimum(1,np.minimum.accumulate((p[order]*len(p)/np.arange(1,len(p)+1))[::-1])[::-1])
    return q

def spatial_tests(values,w,reps=4999,seed=207):
    """Global random labels; local conditional permutations; Gi* random labels with self."""
    rng=np.random.default_rng(seed)
    n=len(w)
    if np.std(values)<1e-12 or n<4: raise ValueError('No spatial variance or too few sites')
    z=(np.asarray(values)-np.mean(values))/np.std(values)
    w=w.copy().astype(float)
    np.fill_diagonal(w,0)
    w=row(w)
    lag=w@z
    local=z*lag
    I=local.sum()/w.sum()
    expected=-1/(n-1)
    perm=rng.permuted(np.tile(z,(reps,1)),axis=1)
    sim=(perm*(perm@w.T)).sum(1)/w.sum()
    p=(1+np.sum(np.abs(sim-expected)>=abs(I-expected)))/(1+reps)
    lp=np.ones(n)
    label=np.array(['HH','HL','LH','LL'])[(z<0).astype(int)*2+(lag<0)]
    for i in range(n):
        a=w[i,w[i]>0]
        if not a.size: continue
        # Fix the focal site. Randomly allocate other values, without replacement.
        other=np.delete(z,i)
        draws=rng.permuted(np.tile(other,(reps,1)),axis=1)[:,:len(a)]
        ref=z[i]*(draws@a)
        center=-z[i]**2/(n-1)
        lp[i]=(1+(abs(ref-center)>=abs(local[i]-center)).sum())/(reps+1)
    star=(w>0).astype(float)+np.eye(n)
    norm=np.sqrt(np.maximum((n*(star**2).sum(1)-star.sum(1)**2)/(n-1),1e-20))
    gi=star@z/norm
    gp=(1+(np.abs(perm@star.T/norm)>=abs(gi)).sum(0))/(reps+1)
    lq=bh(lp)
    gq=bh(gp)
    return dict(I=I,expected=expected,p=p,permutations=reps),pd.DataFrame(dict(
        z=z,lag=lag,local_I=local,lisa_p=lp,lisa_q=lq,lisa=np.where(lq<.05,label,'NS'),
        gi_z=gi,gi_p=gp,gi_q=gq,hotspot=np.where(gq<.05,np.where(gi>0,'hot','cold'),'NS')))

def run(data,out):
    nodes,edges,d,xy=load(data)
    out.mkdir(parents=True,exist_ok=True)
    a=int(d['split'][0])
    flow=pd.DataFrame(d['q'][:a].astype('d'),columns=nodes.index)
    month=d['dates'][:a]//100%100
    anom=flow-flow.groupby(month).transform('mean')
    corr=flow.corr(min_periods=365)
    cc=anom.corr(min_periods=365)
    graph=nx.from_pandas_edgelist(edges,'up','down',edge_attr='km',create_using=nx.DiGraph)
    paths=dict(nx.all_pairs_dijkstra_path_length(graph,weight='km'))
    rows=[]
    for i,u in enumerate(nodes.index):
        for j in range(i):
            v=nodes.index[j]
            src,dst=(u,v) if v in paths[u] else (v,u)
            rows.append((src,dst,np.linalg.norm(xy[i]-xy[j]),paths[src].get(dst,np.nan),
                          corr.loc[u,v],cc.loc[u,v]))
    pairs=pd.DataFrame(rows,columns=['a','b','straight_km','river_km','raw_r','anomaly_r'])
    pairs['connected']=pairs.river_km.notna()
    pairs.to_csv(out/'pairs_train.csv',index=False)
    reach=edges.copy()
    lagcols=[]
    for t in range(8):
        name='r_lag_'+str(t)
        lagcols.append(name)
        reach[name]=[anom[u].shift(t).corr(anom[v],min_periods=365) for u,v in zip(edges.up,edges.down)]
    reach['peak_days']=np.nanargmax(reach[lagcols].values,axis=1)
    reach['peak_r']=reach[lagcols].max(axis=1)
    reach.to_csv(out/'lags_train.csv',index=False)
    fig,axs=plt.subplots(1,2,figsize=(12,5),layout='constrained')
    for ax,key,title in zip(axs,['upstream_n','betweenness'],['Upstream stations','Directed betweenness']):
        base(ax,xy,d['river'])
        pts=ax.scatter(*xy.T,c=nodes[key],s=31,cmap='viridis',zorder=3,ec='white',lw=.5)
        fig.colorbar(pts,ax=ax,shrink=.68)
        ax.set_title(title,loc='left')
    save(fig,out,'01_network')
    fig,axs=plt.subplots(1,2,figsize=(11,4.5),layout='constrained')
    for connected,g in pairs.groupby('connected'):
        c=CORAL if connected else BLUE
        axs[0].scatter(g.straight_km,g.anomaly_r,s=6,alpha=.32,color=c,
                       label='Upstream / downstream' if connected else 'Separate branches')
        if connected:axs[1].scatter(g.river_km,g.anomaly_r,s=8,color=CORAL,alpha=.55)
    axs[0].legend(frameon=False,fontsize=8)
    for ax,title in zip(axs,['Projected distance (km)','Channel distance (km)']):
        ax.set(xlabel=title,ylabel='Pearson r of monthly anomalies',ylim=(-1,1))
    fig.suptitle('Daily flow after removing monthly means  |  Training period',fontweight='bold')
    save(fig,out,'02_distance')
    fig,axs=plt.subplots(1,2,figsize=(11,4.5),layout='constrained')
    z=axs[0].scatter(reach.km,reach.peak_days,c=reach.peak_r,cmap='viridis',s=38)
    fig.colorbar(z,ax=axs[0],label='Peak r')
    axs[0].set(xlabel='Channel distance (km)',ylabel='Lag at peak correlation (days)')
    quant=reach[lagcols].quantile([.25,.5,.75])
    axs[1].fill_between(range(8),quant.iloc[0],quant.iloc[2],color=BLUE,alpha=.15,label='Interquartile range')
    axs[1].plot(range(8),quant.iloc[1],color=BLUE,marker='o',label='Median')
    axs[1].set(xlabel='Upstream lead (days)',ylabel='Anomaly correlation')
    axs[1].legend(frameon=False)
    fig.suptitle('Directly connected station pairs  |  Training period',fontweight='bold')
    save(fig,out,'03_lags')
    fig,axs=plt.subplots(1,3,figsize=(11,4),layout='constrained')
    order=np.argsort(nodes.outlet_km.values)
    for ax,key in zip(axs,['geo','river','matched']):
        ax.grid(False)
        im=ax.imshow(d[key][np.ix_(order,order)],cmap='Blues',vmin=0,vmax=1,interpolation='nearest')
        ax.set_title(key.capitalize())
        ax.set_xlabel('Source')
    axs[0].set_ylabel('Receiver')
    fig.colorbar(im,ax=axs,shrink=.52,label='Incoming weight')
    save(fig,out,'04_graphs')
    print('Pairs:',len(pairs),'Connected:',pairs.connected.sum(),'Reaches:',len(reach))

if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('--data',type=Path,default=Path('data'))
    p.add_argument('--out',type=Path,default=Path('analysis'))
    args=p.parse_args()
    run(args.data,args.out)
