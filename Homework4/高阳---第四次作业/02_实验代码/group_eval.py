"""Danube613 receiver-level tests for the DanubeA archive. Only NumPy is needed."""
import argparse, csv, hashlib, io, json, zipfile
from pathlib import Path
import numpy as np

SHA='ec5b6332006a4ee937388160ed1fecbc8df6cab5d02a442803d048eb197472c8'
MODELS=['lstm','geo','river','matched']

def check(value,msg):
    if not value: raise ValueError(msg)

def readcsv(f):
    with f.open(encoding='utf-8-sig', newline='') as h: return list(csv.DictReader(h))

def writecsv(f,rows):
    with f.open('w',newline='',encoding='utf-8-sig') as h:
        w=csv.DictWriter(h,fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)

def audit(data):
    check(hashlib.sha256((data/'series.npz').read_bytes()).hexdigest()==SHA,'Wrong training file')
    with np.load(data/'series.npz',allow_pickle=False) as f: d=dict(f)
    with np.load(data/'observations.npz',allow_pickle=False) as f: obs=dict(f)
    ids=d['ids']
    group=readcsv(data/'comparison_groups.csv')
    nodes=readcsv(data/'nodes.csv')
    for x in (group,nodes):
        check(np.array_equal(ids,[int(r['ID']) for r in x]),'Station order mismatch')
    check(np.array_equal(ids,obs['ids']) and np.array_equal(d['dates'],obs['dates']),'Station or calendar mismatch')
    check(np.array_equal(d['split'],[9131,10957]),'Split mismatch')
    check(list(obs['names'])==['prec','2m_temp_mean','total_et','qobs'],'Wrong input order')
    check(np.array_equal(obs['raw'][:,:,3],d['q'],equal_nan=True),'Inconsistent discharge')
    check(np.array_equal(np.isfinite(obs['raw']),d['x'][:,:,4:]),'Invalid feature masks')
    check(np.allclose(np.nan_to_num((obs['raw']-d['mu'])/d['sd']),d['x'][:,:,:4],atol=2e-6),'Feature mismatch')
    R=d['river']>0
    M=d['matched']>0
    edges={(int(r['up']),int(r['down'])) for r in readcsv(data/'edges.csv')}
    check(edges=={(ids[j],ids[i]) for i,j in zip(*np.nonzero(R))},'Upstream direction mismatch')
    for i,r in enumerate(group):
        for key,arr in [('actual_up',R),('matched_geo',M)]:
            listed={int(t) for t in r[key].split(',') if t}
            check(listed==set(ids[arr[i]]),f'Neighbor ID mismatch at {ids[i]}')
    receiver=R.any(1)
    changed=(R!=M).any(1)
    check(np.array_equal(R.sum(1),M.sum(1)),'Unmatched degree')
    check((len(ids),int(receiver.sum()),int(changed.sum()),int((R&~M).sum()))==(74,38,31,44),'Wrong network')
    def flag(k):return np.array([bool(int(r[k])) for r in group])
    groups={'receivers_38':receiver,'different_31':changed,'all_74':np.ones(len(ids),bool),
            'same_set_7':receiver&~changed,'no_upstream_36':~receiver,
            'receiver_no_cut':receiver&~flag('boundary'),'receiver_no_strong':receiver&~flag('strong_impact'),
            'receiver_complete':receiver&flag('complete_q')}
    b=int(d['split'][1])
    y=d['q'][b:].astype(float)
    prev=d['q'][b-1:-1].astype(float)
    ok=np.isfinite(y)&np.isfinite(prev)
    checked=ok&(obs['flags'][b:,:,list(obs['flag_names']).index('ckhs')]==1)
    tests={'common':ok,'checked_target':checked}
    return d,groups,tests,y,prev

def stats(y,p,ok):
    # Same target days for every model. All errors are in original discharge units.
    n=ok.sum(0)
    safe=np.maximum(n,1)
    err=np.where(ok,p-y,0.)
    mean=np.where(ok,y,0.).sum(0)/safe
    ss=np.where(ok,(y-mean)**2,0.).sum(0)
    sse=(err**2).sum(0)
    nse=1-np.divide(sse,ss,out=np.full(y.shape[1],np.nan),where=ss>0)
    pm=np.where(ok,p,0.).sum(0)/safe
    sp=np.where(ok,(p-pm)**2,0.).sum(0)
    cov=np.where(ok,(p-pm)*(y-mean),0.).sum(0)
    kge=np.full_like(nse,np.nan)
    m=(ss>0)&(sp>0)&(mean>0)
    kge[m]=1-np.sqrt((cov[m]/np.sqrt(ss[m]*sp[m])-1)**2+(np.sqrt(sp[m]/ss[m])-1)**2+(pm[m]/mean[m]-1)**2)
    return np.stack([nse,np.where(n>0,np.sqrt(sse/safe),np.nan),np.where(n>0,abs(err).sum(0)/safe,np.nan),kge],1)

def evaluate(pkg,out,inputs):
    d,groups,tests,y,prev=inputs
    b=int(d['split'][1])
    values={key:{'persistence':stats(y,prev,ok)[None]} for key,ok in tests.items()}
    with zipfile.ZipFile(pkg) as z:
        meta=json.loads(z.read('experiment.json'))
        check(meta['sha256']==SHA and not meta['smoke'] and meta['days']==30,'Wrong data or run')
        seeds=meta['seeds']
        check(seeds==[17,42,73] and set(meta['models'])==set(MODELS),'Unexpected experiment design')
        for model in MODELS:
            temp={key:[] for key in tests}
            for seed in seeds:
                with np.load(io.BytesIO(z.read(f'{model}_{seed}.npz')),allow_pickle=False) as f:
                    check(str(f['signature'])==meta['signature'] and np.array_equal(f['ids'],d['ids'])
                          and np.array_equal(f['dates'],d['dates'][b:]),'Mismatched IDs, dates or run')
                    pred=f['pred'].astype(float)
                    check(pred.shape==y.shape and np.isfinite(pred).all(),'Invalid predictions')
                    for key,ok in tests.items():temp[key].append(stats(y,pred,ok))
            for key in tests:values[key][model]=np.stack(temp[key])
    pairs=[]; summary=[]; detail=[]
    for key,models in values.items():
        scores={k:x.mean(0) for k,x in models.items()}
        for name,idx in groups.items():
            base={'seeds':len(seeds),'sample':key,'group':name,'n_sites':int(idx.sum()),
                  'station_days':int(tests[key][:,idx].sum())}
            for m,score in scores.items():
                valid=idx&np.isfinite(score[:,0])
                med=[np.nanmedian(col) if np.isfinite(col).any() else np.nan for col in score[valid].T]
                summary.append(dict(**base,model=m,n_scored=int(valid.sum()),median_NSE=med[0],
                                    median_RMSE=med[1],median_MAE=med[2],median_KGE=med[3]))
            for ref in ['matched','geo','lstm','persistence']:
                delta=scores['river'][:,0]-scores[ref][:,0]
                delta[np.abs(delta)<1e-12]=0.0  # Ignore floating-point roundoff of seed means.
                mask=idx&np.isfinite(delta)
                v=delta[mask]
                pairs.append(dict(**base,contrast='river_minus_'+ref,n_scored=len(v),
                     median_delta_NSE=np.median(v) if len(v) else np.nan,
                     mean_delta_NSE=v.mean() if len(v) else np.nan,
                     wins=int((v>0).sum()),ties=int((v==0).sum()),losses=int((v<0).sum())))
        for j,site in enumerate(d['ids']):
            row=dict(seeds=len(seeds),sample=key,ID=int(site),n_days=int(tests[key][:,j].sum()),
                     receiver=int(groups['receivers_38'][j]),different=int(groups['different_31'][j]))
            for m,s in scores.items():
                for col,metric in enumerate(['NSE','RMSE','MAE','KGE']):row[m+'_'+metric]=s[j,col]
            row['delta_NSE_river_matched']=row['river_NSE']-row['matched_NSE']
            for i,seed in enumerate(seeds):
                row['delta_seed_'+str(seed)]=models['river'][i,j,0]-models['matched'][i,j,0]
            detail.append(row)
    out.mkdir(parents=True,exist_ok=True)
    for name,rows in [('paired_gain',pairs),('group_metrics',summary),('station_detail',detail)]:
        writecsv(out/(name+'.csv'),rows)
    print('Seeds',seeds,' | Tables:',out)

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('results',type=Path,nargs='?')
    p.add_argument('--data',type=Path,default=Path('data'))
    p.add_argument('--out',type=Path)
    a=p.parse_args()
    inputs=audit(a.data)
    for name,idx in inputs[1].items():
        print(name,int(idx.sum()),{k:int(mask[:,idx].sum()) for k,mask in inputs[2].items()})
    if a.results:evaluate(a.results,a.out or a.results.parent/(a.results.stem+'_groups'),inputs)
