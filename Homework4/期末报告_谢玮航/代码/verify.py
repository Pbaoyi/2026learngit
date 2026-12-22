"""对冻结样本中的统计量、对照复用、方案排名与路径几何做独立复核。"""
import csv,json,math,statistics as st
from pathlib import Path
P=Path(__file__).resolve().parents[1]
O=P/'结果'
def read(name):
    with (O/(name+'.csv')).open(encoding='utf-8-sig') as f:return list(csv.DictReader(f))
rows=read('断面清单')
ds=[r for r in rows if r['status']=='可达']
controls=read('同岸对照'); benefits=read('逐断面节省'); rankings=read('增桥排名')
assert (len(rows),len(ds),len(controls),len(rankings),len(benefits))==(37,26,52,5,130)
for r in ds:
    ctrl=[v for v in controls if v['s']==r['s']]
    assert len(ctrl)==2 and {c['bank'] for c in ctrl}=={'-1','1'}
    assert all(float(c['error'])<=.1 and float(c['angle'])<=45 and float(c['midgap'])<=500 for c in ctrl)
    assert abs(float(r['L'])-float(r['d'])-float(r['E']))<.001
    assert abs(float(r['delta'])-float(r['E'])+st.mean(float(v['E']) for v in ctrl))<.001
for rank in rankings:
    rr=[v for v in benefits if v['site']==rank['site']]
    assert len(rr)==len(ds)
    assert all(abs(float(x['before'])-float(x['after'])-float(x['saved']))<.001 for x in rr)
    assert abs(st.mean(float(x['saved']) for x in rr)-float(rank['mean']))<.001
def med(key,seq=ds):return st.median(float(x[key]) for x in seq)
stats=dict(total=len(rows),kept=len(ds),medians={k:med(k) for k in ('d','L','R','E','delta')},positive=sum(float(x['delta'])>0 for x in ds),distinct_controls=len({tuple(sorted((x['n1'],x['n2']))) for x in controls}),top=rankings[0]['site'],avg_saved=float(rankings[0]['mean']))
assert (round(med('E')),round(med('delta')),stats['positive'],stats['top'],stats['distinct_controls'])==(950,386,21,'A2',38)
assert all(float(r['A2'])==max(float(r[k]) for k in ['A1','A2','A3','B3','C3']) for r in read('采样敏感性'))
for name,n in [('断面位置',37),('跨河路线',26),('模拟连接',5),('对照路线',52)]:
    assert len(json.loads((O/(name+'.geojson')).read_text(encoding='utf8'))['features'])==n
(O/'summary.json').write_text(json.dumps(stats,indent=2,ensure_ascii=False),encoding='utf8')
print('核验通过',stats)

