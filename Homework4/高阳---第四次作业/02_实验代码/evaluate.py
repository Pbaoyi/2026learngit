"""Analyse the numeric outputs returned by train.py. No model loading is needed."""
import argparse, io, hashlib, json, zipfile
from pathlib import Path
import numpy as np
import pandas as pd
from scipy.stats import t as student
from spatial import load,spatial_tests,save,base,plt,CORAL,BLUE,INK,MUTED

def metrics(y,p,threshold):
    ok=np.isfinite(y)&np.isfinite(p)
    y,p=y[ok].astype('d'),p[ok].astype('d')
    err=p-y
    vals={'n':len(y),'MAE':abs(err).mean(),'RMSE':np.sqrt(np.mean(err**2))}
    denom=((y-y.mean())**2).sum()
    vals['NSE']=1-err@err/denom if denom>0 else np.nan
    if y.std()>0 and y.mean()>0 and p.std()>0:
        vals['KGE']=1-np.linalg.norm([np.corrcoef(y,p)[0,1]-1,p.std()/y.std()-1,p.mean()/y.mean()-1])
    else:vals['KGE']=np.nan
    lo,hi,top=threshold
    for name,mask in [('low',y<=lo),('mid',(y>lo)&(y<hi)),('high',y>=hi),('extreme',y>=top)]:
        vals[name+'_n']=int(mask.sum())
        vals[name+'_MAE']=np.abs(err[mask]).mean() if mask.any() else np.nan
        vals[name+'_bias_pct']=100*err[mask].sum()/y[mask].sum() if y[mask].sum()>0 else np.nan
    return vals

def regression(nodes,delta,out):
    x=nodes[['area_calc','slope_mean','forest_fra','indegree']].copy()
    x['area_calc']=np.log1p(x.area_calc)
    x=x.rename(columns={'area_calc':'log1p_area'})
    x=(x-x.mean())/x.std(ddof=0)
    x.insert(0,'intercept',1.)
    xx=x.to_numpy()
    if not np.isfinite(xx).all() or np.linalg.matrix_rank(xx)<xx.shape[1]:return None
    inv=np.linalg.inv(xx.T@xx)
    beta=inv@xx.T@delta
    residual=delta-xx@beta
    h=((xx@inv)*xx).sum(1)
    meat=xx*(residual/np.maximum(1-h,1e-8))[:,None]
    se=np.diag(inv@meat.T@meat@inv).clip(0)**.5
    df=len(xx)-xx.shape[1]
    radius=student.ppf(.975,df)*se
    result=pd.DataFrame(dict(variable=x.columns,beta=beta,hc3_se=se,lo=beta-radius,hi=beta+radius))
    result.to_csv(out/'ols_hc3.csv',index=False)
    fig,ax=plt.subplots(figsize=(7,3.4),layout='constrained')
    ax.axvline(0,color=MUTED,ls='--')
    ax.errorbar(beta[1:],x.columns[1:],xerr=radius[1:],fmt='o',color=BLUE,capsize=4)
    ax.set(title='Exploratory associations with river minus matched gain',xlabel='Change in NSE (river - matched) per predictor SD  |  HC3 95% interval')
    save(fig,out,'11_associations')
    return residual

def evaluate(data,path,out):
    nodes,edges,d,xy=load(data)
    out.mkdir(parents=True,exist_ok=True)
    a,b=d['split']
    y=d['q'][b:]
    previous=d['q'][b-1:-1]
    dates=pd.to_datetime(d['dates'][b:].astype(str))
    thresholds=np.nanquantile(d['q'][:a],[.1,.9,.98],axis=0)
    pred={'persistence':[previous]}
    histories=[]
    with zipfile.ZipFile(path) as zipf:
        cfg=json.loads(zipf.read('experiment.json'))
        if cfg['smoke'] or cfg['sha256']!=hashlib.sha256((data/'series.npz').read_bytes()).hexdigest():
            raise ValueError('Use the same dataset and a full run.')
        for key in cfg['models']:
            pred[key]=[]
            for seed in cfg['seeds']:
                with np.load(io.BytesIO(zipf.read(f'{key}_{seed}.npz')),allow_pickle=False) as z:
                    if not (np.array_equal(d['ids'],z['ids']) and np.array_equal(d['dates'][b:],z['dates'])
                            and str(z['signature'])==cfg['signature'] and np.isfinite(z['pred']).all()):
                        raise ValueError('Invalid run or inconsistent split.')
                    pred[key].append(z['pred'])
                    for epoch,tr,val,sec in z['history']:
                        histories.append([key,seed,int(epoch),tr,val,sec])
    if not {'geo','river','lstm','matched'}.issubset(pred):raise ValueError('Run all models.')
    hist=pd.DataFrame(histories,columns=['model','seed','epoch','train','val','seconds'])
    hist.to_csv(out/'history.csv',index=False)
    # Common support across models, including persistence.
    y=np.where(np.isfinite(previous),y,np.nan)
    rows=[]
    for key,replicas in pred.items():
        for seed,p in zip([0] if key=='persistence' else cfg['seeds'],replicas):
            for j,site in enumerate(d['ids']):
                rows.append(dict(ID=site,model=key,seed=seed,**metrics(y[:,j],p[:,j],thresholds[:,j])))
    raw=pd.DataFrame(rows)
    raw.to_csv(out/'station_seed_scores.csv',index=False)
    mean=raw.drop(columns='seed').groupby(['model','ID']).mean(numeric_only=True)
    mean.to_csv(out/'station_mean_scores.csv')
    mean.groupby(level=0).median().to_csv(out/'median_summary.csv')
    score=mean.NSE.unstack('model').loc[nodes.index,list(pred)]
    delta=(score.river-score.matched).values
    if not np.isfinite(delta).all():raise ValueError('NSE undefined for at least one gauge.')
    gains=pd.DataFrame({'river_minus_matched':delta,'river_minus_geo':score.river-score.geo,
                        'river_minus_lstm':score.river-score.lstm},index=nodes.index)
    gains.to_csv(out/'gains.csv')
    colors=[MUTED,INK,BLUE,CORAL,'#b18c32']
    fig,ax=plt.subplots(figsize=(10,4),layout='constrained')
    bp=ax.boxplot([score[c].dropna() for c in score],patch_artist=True,showfliers=True,
                  flierprops={'markersize':3},medianprops={'color':'white'})
    for box,c in zip(bp['boxes'],colors):box.set_facecolor(c)
    ax.set_xticks(np.arange(1,len(score.columns)+1),score.columns)
    ax.set(title='Day-ahead skill by station  |  Test period',ylabel='NSE, mean over seeds')
    save(fig,out,'05_skill')
    # Predefined example: outlet, first 180 days of the final test year.
    j=nodes.index.get_loc(int(nodes.outlet_km.idxmin()))
    seg=np.flatnonzero(dates.year==dates.year.max())[:180]
    fig,ax=plt.subplots(figsize=(11,4),layout='constrained')
    for name,c in [('persistence',MUTED),('matched',BLUE),('river',CORAL)]:
        ax.plot(dates[seg],np.mean(pred[name],axis=0)[seg,j],label=name,color=c,lw=1.5)
    ax.plot(dates[seg],y[seg,j],label='observed',color=INK,lw=1.1)
    ax.legend(frameon=False,ncol=3)
    ax.set(ylabel='Daily flow (m³/s)',title=f'Outlet station {nodes.index[j]}  |  Seed-mean forecasts')
    save(fig,out,'06_outlet')
    fig,axs=plt.subplots(1,3,figsize=(14,4.5),layout='constrained')
    cap=max(np.max(abs(gains.values)),1e-6)
    for ax,k in zip(axs,gains):
        base(ax,xy,d['river'])
        im=ax.scatter(*xy.T,c=gains[k],cmap='RdBu_r',vmin=-cap,vmax=cap,s=42,ec='white',lw=.5,zorder=4)
        ax.set_title(k.replace('_minus_',' − '))
    fig.colorbar(im,ax=axs,shrink=.7,label='ΔNSE')
    save(fig,out,'07_gain')
    if delta.std()>1e-12:
        residual=regression(nodes,delta,out)
        global_rows=[]
        for name,mat in [('geo',d['geo']),('river',d['river'])]:
            w=((mat+mat.T)>0).astype(float)
            for field,vec in [('gain',delta),('residual',residual)]:
                if vec is None or np.std(vec)<1e-12:continue
                global_row,local=spatial_tests(vec,w)
                global_rows.append(dict(graph=name,variable=field,**global_row))
                local.index=nodes.index
                local.to_csv(out/f'{field}_{name}_local.csv')
                if field!='gain' or name!='geo':continue
                fig,ax=plt.subplots(figsize=(5,4),layout='constrained')
                ax.scatter(local.z,local.lag,c=BLUE,s=22)
                ax.axhline(0,c=MUTED,lw=.8)
                ax.axvline(0,c=MUTED,lw=.8)
                xx=np.array([local.z.min(),local.z.max()])
                ax.plot(xx,xx*global_row['I'],color=CORAL)
                ax.set(xlabel='Standardized gain',ylabel='Spatial lag',title=f"Moran I = {global_row['I']:.3f}   |   p = {global_row['p']:.4f}")
                save(fig,out,'08_moran')
                fig,axs=plt.subplots(1,2,figsize=(12,5),layout='constrained')
                for ax,col,title in zip(axs,['lisa','hotspot'],['Local Moran','Getis–Ord Gi*']):
                    base(ax,xy,d['river'])
                    for label,c in [('NS','#bdc7cc'),('HH','#b83223'),('HL','#ed9579'),('LL','#185e90'),('LH','#7abedf'),('hot',CORAL),('cold',BLUE)]:
                        pos=(local[col]==label).values
                        if pos.any():ax.scatter(*xy[pos].T,s=39,color=c,ec='white',lw=.5,label=label,zorder=4)
                    ax.set_title(title+'  |  BH q < 0.05')
                    ax.legend(frameon=False)
                save(fig,out,'09_clusters')
        pd.DataFrame(global_rows).to_csv(out/'global_moran.csv',index=False)
    fig,axs=plt.subplots(1,4,figsize=(13,4.2),layout='constrained')
    for ax,stratum in zip(axs,['low','mid','high','extreme']):
        vals=mean[stratum+'_MAE'].groupby(level=0).median().reindex(list(pred))
        ax.barh(list(pred),vals,color=colors)
        ax.set_title(stratum.capitalize())
        ax.set_xlabel('Median MAE (m³/s)')
    save(fig,out,'10_regimes')
    fig,ax=plt.subplots(figsize=(8,4),layout='constrained')
    for name,g in hist.groupby('model'):
        avg=g.groupby('epoch').val.mean()
        ax.plot(avg.index,avg,label=name)
    ax.legend(frameon=False,ncol=2)
    ax.set(title='Validation loss  |  Active seeds only',xlabel='Epoch',ylabel='Standardized MSE')
    save(fig,out,'12_learning')
    print('Completed:',out)

if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('zipfile',type=Path)
    p.add_argument('--data',type=Path,default=Path('data'))
    p.add_argument('--out',type=Path,default=Path('evaluation'))
    a=p.parse_args()
    evaluate(a.data,a.zipfile,a.out)
