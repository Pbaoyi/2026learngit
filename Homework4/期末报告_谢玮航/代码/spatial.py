"""基于断面和增桥实验输出，计算全局 Moran's I。"""
from pathlib import Path
import csv
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / '结果'
B, SEED = 9999, 20261214


def read(stem):
    with (OUT / (stem+'.csv')).open(encoding='utf-8-sig') as f:
        return list(csv.DictReader(f))

def write(stem, header, rows):
    with (OUT / (stem+'.csv')).open('w',encoding='utf-8-sig',newline='') as f:
        w=csv.writer(f)
        w.writerow(header)
        w.writerows(rows)

def moran(data):
    # 相邻有效断面之间一旦有采样缺口便断开，扩大距离时仍限同一连续段。
    km=np.array([int(r['s']) for r in data])
    e=np.array([float(r['E']) for r in data])
    assert np.all(np.diff(km)>0)
    block=np.cumsum(np.r_[0,np.diff(km)>50])
    dist=abs(km[:,None]-km)
    tests=[]
    for h in (50,100,150):
        adj=(dist>0)&(dist<=h)&(block[:,None]==block)
        keep=adj.any(axis=1)
        s=km[keep]
        y=e[keep]
        n=len(s)
        A=adj[keep][:,keep]
        W=A/A.sum(axis=1,keepdims=True)
        z=(y-y.mean())/y.std()
        lag=W@z
        I=float(n/W.sum()*(z@lag)/(z@z))
        # 先固定邻接关系，再对所有保留断面的 E 标签做随机置换。备择为正相关。
        rng=np.random.default_rng(SEED)
        perms=rng.permuted(np.broadcast_to(z,(B,n)),axis=1)
        null=np.einsum('ij,ij->i',perms@W.T,perms)/(z@z)
        exceed=int((null>=I-1e-12).sum())
        p=(1+exceed)/(1+B)
        tests.append([h,n,int(A.sum()//2),I,-1/(n-1),B,exceed,p,SEED,'、'.join(map(str,km[~keep]))])
        if h==50:
            write('Moran散点',['s','E','z','Wz','邻居数'],zip(s,y,z,lag,A.sum(axis=1)))
            write('Moran邻接权重',['from_s','to_s','w'],[(s[i],s[j],W[i,j]) for i,j in zip(*np.where(A))])
            write('Moran置换分布',['draw','I'],enumerate(null,1))
    write('空间自相关',['距离阈值_m','n','无向邻接对数','I','零假设期望','置换次数','大于等于实测次数','单侧伪p','随机种子','孤立断面_m'],tests)
    print('Moran',tests)

if __name__=='__main__':
    valid=sorted([r for r in read('断面清单') if r['status']=='可达'],key=lambda r:int(r['s']))
    moran(valid)

