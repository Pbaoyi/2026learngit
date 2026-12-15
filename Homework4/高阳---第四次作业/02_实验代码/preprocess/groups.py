"""Identify meaningful contrasts before comparing prediction errors."""
from pathlib import Path
import csv
root=Path(__file__).resolve().parent/'data'
with (root/'nodes.csv').open(encoding='utf-8-sig') as f:
    rows=list(csv.DictReader(f))
with (root/'comparison_groups.csv').open('w',encoding='utf-8-sig',newline='') as f:
    w=csv.writer(f)
    w.writerow(['ID','name','has_upstream','in_degree','same_neighbors','n_different_upstream','boundary','complete_q','test_checked_share','strong_impact','actual_up','matched_geo'])
    totals=[0]*5
    for r in rows:
        def dist(other):
            return sum((float(other[c])-float(r[c]))**2 for c in ['x_m','y_m'])
        actual={int(i) for i in r['in_network_up'].split(',') if i}
        match={int(u['ID']) for u in sorted((e for e in rows if e!=r), key=dist)[:len(actual)]}
        counts=[bool(actual),bool(actual-match),bool(actual) and not int(r['cut_inputs']),bool(actual) and float(r['missing_days'])==0,bool(actual) and r['degimpact']!='s']
        totals=[a+int(b) for a,b in zip(totals,counts)]
        w.writerow([r['ID'],r['name'],int(bool(actual)),len(actual),int(match==actual),len(actual-match),int(int(r['cut_inputs'])>0),int(float(r['missing_days'])==0),r['checked_test'],int(r['degimpact']=='s'),','.join(map(str,sorted(actual))),','.join(map(str,sorted(match)))])
print('receivers, different, uncut receivers, complete receivers, receivers excluding s', totals)
