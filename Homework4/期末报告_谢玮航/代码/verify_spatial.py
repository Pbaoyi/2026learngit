"""独立核对新增实验。用沿线左右邻居列表复算 I，核对模拟桥位平均收益和汇报读数。"""
from spatial import read,ROOT
import json
from statistics import mean
from math import isclose

data={int(r['s']):float(r['E']) for r in read('断面清单') if r['status']=='可达'}
adj={k:[j for j in (k-50,k+50) if j in data] for k in data}
keep=[k for k in adj if adj[k]]
assert len(keep)==25 and set(data)-set(keep)=={25}
mu=mean(data[k] for k in keep)
resid={k:data[k]-mu for k in keep}
test=read('空间自相关')
for q in test:
    h=int(q['距离阈值_m'])
    neighbors={i:[j for j in keep if 0<abs(j-i)<=h and all(b in data for b in range(min(i,j),max(i,j)+1,50))] for i in keep}
    expected=sum(resid[i]*mean(resid[j] for j in neighbors[i]) for i in keep)/sum(z*z for z in resid.values())
    assert isclose(expected,float(q['I']),abs_tol=1e-10)
    assert int(q['无向邻接对数'])*2==sum(map(len,neighbors.values()))
draws=[float(r['I']) for r in read('Moran置换分布')]
assert len(draws)==9999 and max(draws)<float(test[0]['I'])
scores=read('增桥排名')
deck=json.loads((ROOT/'代码/汇报内容.json').read_text(encoding='utf-8-sig'))
assert [v['site'] for v in scores]==deck[15][5][1]
assert [round(float(v['mean'])) for v in scores]==deck[15][5][2]
assert len(read('逐断面节省'))==130
assert [round(float(r['I']),3) for r in test]==[.919,.872,.822]
assert all(float(r['单侧伪p'])==.0001 for r in test)
assert len(deck)==21 and sum(r[1] for r in deck)==1200
print('通过复核：3 组莫兰指数、9,999 次主检验置换、5 个桥位的平均节省量、21 页计时。')
