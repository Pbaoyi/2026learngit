"""Recompute spatial statistics offline using the 40 measured windows."""
import argparse
import csv
import itertools
import math
import os
import sys

import numpy as np
from pyproj import Geod
from scipy.cluster.hierarchy import cut_tree, linkage
from scipy.spatial.distance import pdist, squareform
from scipy.stats import rankdata, false_discovery_control

from bootstrap import ROOT, DNA, save_json, read_json
from data.cities_config import CITIES, PAIRS, SENSITIVITY_IDS
from scipy.stats import spearmanr
from itertools import combinations, permutations

WIDTHS = (3000,3600,5000)
METRICS = ("grid_order","water_lsi")

SEED=42
FEATURES=[dict(key=key,label=label,unit=unit) for key,label,unit in zip(DNA,
          ["植被绿度","水体占比","水系形状指数","建成硬化率","地表坡度","路网规整度","车行路网密度","断头路节点占比"],
          ["NDVI","%","LSI","%","°","Φ","km/km²","%"])]
G=Geod(ellps="WGS84")

def ensure(ok,msg):
    if not ok:
        raise ValueError(msg)

def _paired(rows, metric, left, right):
    """Two-sided exact permutation p with midranks for ties. No imputation."""
    values = {(r["id"], r["width_m"]): r[metric] for r in rows}
    ids = [cid for cid in SENSITIVITY_IDS if all(values[cid,w] is not None for w in (left,right))]
    result = dict(metric=metric, width_a_m=left, width_b_m=right, n=len(ids),
                  paired_ids=ids, rho=None, p_exact=None, permutations=0)
    if len(ids) != len(SENSITIVITY_IDS):
        result["reason"] = "缺少完整的六窗配对，未计算相关系数"
        return result
    a, b = ([values[cid,w] for cid in ids] for w in (left,right))
    if len(set(a)) < 2 or len(set(b)) < 2:
        result["reason"] = "该尺度下指标为常数，秩相关无定义"
        return result
    # Centred, doubled midranks are integers. All permutations have the same denominator.
    x, y = ((2*rankdata(v, method="average")-len(ids)-1).astype(np.int64) for v in (a,b))
    exact = np.abs(np.asarray(list(permutations(y))) @ x)
    score = int(x @ y)
    rho = float(spearmanr(a,b).statistic)
    if not math.isclose(rho, score / math.sqrt(int(x@x) * int(y@y)), abs_tol=1e-12):
        raise ValueError("Spearman 双重校验失败")
    result.update(rho=rho, p_exact=float(np.mean(exact >= abs(score))), permutations=len(exact))
    return result


def read_scales(cities):
    with (ROOT/"data/sensitivity.csv").open(encoding="utf-8-sig",newline="") as stream:
        rows=list(csv.DictReader(stream))
    index={c["id"]:c for c in cities}
    for row in rows:
        for k in ("epsg","width_m","water_perimeter_m","water_area_m2","clipped_segments"):
            row[k]=int(row[k])
        for k in (*METRICS,"valid_pct"):
            row[k]=float(row[k])
            ensure(math.isfinite(row[k]),"尺度数据不完整")
        row["road_timestamp"]=row["road_timestamp"] or None
        city=index[row["id"]]
        ensure(row["s2_id"]==city["s2"]["id"] and row["epsg"]==city["epsg"],"尺度影像或投影不符")
        if row["width_m"]==3600:
            for key in METRICS:
                ensure(math.isclose(city["raw_dna"][key],row[key],abs_tol=1e-9),"尺度基准不符")
    ensure(len(rows)==18 and {(r["id"],r["width_m"]) for r in rows}==
           set(itertools.product(SENSITIVITY_IDS,WIDTHS)),"尺度组合不完整")
    pairs=[_paired(rows,m,a,b) for m in METRICS for a,b in combinations(WIDTHS,2)]
    ensure(all(p["rho"] is not None for p in pairs),"秩相关无定义")
    return dict(complete=True,missing=[],widths_m=list(WIDTHS),sample_ids=list(SENSITIVITY_IDS),
                rows=rows,spearman=pairs,baseline_verified=6,
                method="同景、同中心、同 UTM 的嵌套方窗。全六窗配对，双侧精确置换，平秩用平均秩。",
                caveat="路网查询时间可能随范围而异，详见 road_timestamp。六个定向样本只作尺度敏感性诊断。")


def distances(z):
    cov=np.cov(z,rowvar=False,ddof=1)
    rank=int(np.linalg.matrix_rank(cov))
    cond=float(np.linalg.cond(cov))
    ridge=0.05 if rank<z.shape[1] or cond>1e6 else 0.
    stabilized=cov+ridge*np.eye(z.shape[1])
    inv=np.linalg.inv(stabilized)
    ensure(np.isfinite(inv).all() and np.allclose(inv@stabilized,np.eye(len(cov))),"协方差求逆失败")
    dm=squareform(pdist(z,metric="mahalanobis",VI=inv))
    de=squareform(pdist(z,metric="euclidean"))
    whitened=np.linalg.solve(np.linalg.cholesky(stabilized),z.T).T
    np.testing.assert_allclose(dm,squareform(pdist(whitened)),rtol=1e-10,atol=1e-10)
    return dm,de,dict(rank=rank,condition_number=cond if math.isfinite(cond) else None,
                      ridge=ridge,ridge_threshold=1e6,covariance=cov.tolist(),precision=inv.tolist())

def geo_matrix(cities):
    lon=np.array([c["lon"] for c in cities])
    lat=np.array([c["lat"] for c in cities])
    a,b=np.triu_indices(len(cities),k=1)
    fwd,back,m=G.inv(lon[a],lat[a],lon[b],lat[b])
    bearing=np.zeros((len(cities),len(cities)))
    bearing[a,b],bearing[b,a]=fwd%360,back%360
    return squareform(m/1000),bearing

def compare_ranks(cities,dm,de,exclude_city=True):
    rows={}
    ids=[c["id"] for c in cities]
    for i,c in enumerate(cities):
        def top(matrix):
            return [ids[j] for j in np.argsort(matrix[i],kind="stable")
                    if j!=i and (not exclude_city or cities[j]["city"]!=c["city"])][:3]
        m,e=top(dm),top(de)
        rows[c["id"]]=dict(mahalanobis=m,euclidean=e,overlap=len(set(m)&set(e)),
                            same_first=m[0]==e[0],same_set=set(m)==set(e))
    n=len(rows)
    hits=sum(x["overlap"] for x in rows.values())
    return dict(exclude_same_city=exclude_city,hits=hits,total=3*n,overlap_rate=hits/(3*n),
                same_first=sum(x["same_first"] for x in rows.values()),
                same_set=sum(x["same_set"] for x in rows.values()),by_window=rows)

def pca_ward(z,ids):
    # Full PCA on the sample correlation matrix. Orient the largest coefficient positively.
    _,s,vt=np.linalg.svd(z,full_matrices=False)
    vt*=np.where(vt[np.arange(len(vt)),np.abs(vt).argmax(1)]<0,-1.,1.)[:,None]
    ev=s*s/(len(z)-1)
    scores=z@vt.T
    loadings=vt.T*np.sqrt(ev)
    np.testing.assert_allclose(scores@vt,z,atol=1e-10)
    np.testing.assert_allclose(np.corrcoef(np.column_stack((z,scores)),rowvar=False)[:8,8:],loadings,atol=1e-9)
    tree=linkage(z,method="ward",metric="euclidean")
    raw=cut_tree(tree,n_clusters=[4])[:,0]
    order=sorted(np.unique(raw),key=lambda label:float(scores[raw==label,0].mean()))
    labels=np.array([order.index(i)+1 for i in raw])
    clusters=[]
    for k in range(1,5):
        idx=np.flatnonzero(labels==k)
        centroid=z[idx].mean(axis=0)
        clusters.append(dict(id=k,n=len(idx),ids=[ids[i] for i in idx],
                             centroid_z=dict(zip(DNA,centroid.tolist()))))
    return scores,labels,dict(eigenvalues=ev.tolist(),variance_ratio=(ev/ev.sum()).tolist(),
        coefficients=vt.T.tolist(),loadings=loadings.tolist(),scores=scores.tolist(),
        orientation="每个主成分绝对值最大的系数取正，载荷为原始变量与主成分得分的相关系数。"),dict(
        k=4,input="8 维标准化特征，Ward 最小方差法，按 PC1 均值升序编号",labels=labels.tolist(),
        clusters=clusters,linkage=tree.tolist())

def mantel(geo,dm,perms=9999):
    n=len(dm)
    i,j=np.triu_indices(n,1)
    x,y=geo[i,j],dm[i,j]
    dx,dy=x-x.mean(),y-y.mean()
    den=float(np.linalg.norm(dx)*np.linalg.norm(dy))
    ensure(den>0,"常量距离矩阵")
    observed=float((dx@dy)/den)
    # Each row is one permutation of window labels. Both axes share the same permutation.
    rng=np.random.default_rng(SEED)
    null=np.empty(perms)
    for start in range(0,perms,200):
        perm=np.array([rng.permutation(n) for _ in range(min(200,perms-start))])
        shuffled=dm[perm[:,i],perm[:,j]]
        null[start:start+len(perm)]=np.sum((shuffled-y.mean())*dx,axis=1)/den
    n_abs=int((np.abs(null)>=abs(observed)-1e-14).sum())
    n_right=int((null>=observed-1e-14).sum())
    slope=float(dx@dy/(dx@dx))
    return dict(method="Pearson，上三角无对角元，按窗口同步置换行和列，双侧加一校正",
                r=observed,p=(1+n_abs)/(perms+1),p_greater=(1+n_right)/(perms+1),
                exceedances=n_abs,permutations=perms,seed=SEED,pairs=len(i),
                null_quantiles=np.quantile(null,[.025,.5,.975]).tolist(),
                fit=dict(intercept=float(y.mean()-slope*x.mean()),slope_per_km=slope,r2=observed**2))

def moran(z,geo,ids):
    n=len(z)
    k=5
    neighbors=np.argsort(geo,axis=1,kind="stable")[:,1:k+1]
    w=np.zeros_like(geo)
    w[np.arange(n)[:,None],neighbors]=1/k
    ensure(not np.diag(w).any() and np.allclose(w.sum(1),1),"地理近邻权重无效")
    def statistic(x):
        return (x*(w@x)).sum(axis=0)/(x*x).sum(axis=0)*n/w.sum()
    obs=statistic(z)
    expected=-1/(n-1)
    rng=np.random.default_rng(SEED)
    null=np.array([statistic(z[rng.permutation(n)]) for _ in range(999)])
    p=(1+(np.abs(null-expected)>=np.abs(obs-expected)-1e-14).sum(axis=0))/1000
    q=false_discovery_control(p,method="bh")
    return dict(k=k,weights="按地理距离选择 5 个最近窗口，有向邻接，每行和为 1",
                permutations=999,seed=SEED,expected=expected,
                tail="按与随机期望的绝对偏差做双侧检验，p 值加一校正，另报 BH 校正 q 值",
                neighbors={ids[i]:[ids[j] for j in row] for i,row in enumerate(neighbors)},
                features={key:dict(I=float(obs[j]),p=float(p[j]),q_bh=float(q[j]))
                          for j,key in enumerate(DNA)})

def city_subsets(cities,x,geo):
    # Robustness diagnostic for nonindependence of the four paired cities.
    ix={c["id"]:i for i,c in enumerate(cities)}
    single=[i for i,c in enumerate(cities) if c["city"] not in PAIRS]
    rows=[]
    for choice in itertools.product(*PAIRS.values()):
        sel=single+[ix[cid] for cid in choice]
        sub=x[sel]
        z=(sub-sub.mean(axis=0))/sub.std(axis=0,ddof=1)
        d,_,_=distances(z)
        tri=np.triu_indices(len(sel),1)
        corr=float(np.corrcoef(geo[np.ix_(sel,sel)][tri],d[tri])[0,1])
        rows.append(dict(chosen=list(choice),r=corr))
    return dict(n=len(sel),combinations=rows,r_min=min(v["r"] for v in rows),
                r_max=max(v["r"] for v in rows),note="同城每组仅留一窗，重算标准化与协方差。仅描述相关系数范围，不将组合视为独立重复实验。")

def compute(cities):
    ids=[c["id"] for c in cities]
    x=np.array([[c["raw_dna"][k] for k in DNA] for c in cities],dtype=float)
    mu=x.mean(axis=0)
    sd=x.std(axis=0,ddof=1)
    ensure(x.shape==(40,8) and np.isfinite(x).all() and min(sd)>0,"原始矩阵异常")
    z=(x-mu)/sd
    pct=(rankdata(x,axis=0)-1)*100/(len(x)-1)
    np.testing.assert_allclose(z.mean(axis=0),0,atol=1e-12)
    dm,de,cov=distances(z)
    geo,bearing=geo_matrix(cities)
    scores,labels,pca,ward=pca_ward(z,ids)
    tri=np.triu_indices(len(x),1)
    for mat in (geo,dm,de):
        ensure(np.isfinite(mat).all() and (mat[tri]>0).all() and np.allclose(mat,mat.T)
               and not np.diag(mat).any(),"距离矩阵异常")
    # Rank relative to all unordered pairs. High scores mean smaller distances, not probabilities.
    sim=squareform((len(tri[0])-rankdata(dm[tri]))*100/(len(tri[0])-1))
    np.fill_diagonal(sim,100.)
    comparisons=compare_ranks(cities,dm,de)
    incl=compare_ranks(cities,dm,de,False)
    ix={cid:i for i,cid in enumerate(ids)}
    for i,c in enumerate(cities):
        c["z_dna"]=dict(zip(DNA,z[i].tolist()))
        c["pct_dna"]=dict(zip(DNA,pct[i].tolist()))
        c["pca"]=scores[i,:2].tolist()
        c["cluster_id"]=int(labels[i])
        c["twins"]=[]
        for other in comparisons["by_window"][c["id"]]["mahalanobis"]:
            j=ix[other]
            c["twins"].append(dict(id=other,name=cities[j]["name"],geo_km=float(geo[i,j]),
                mahalanobis=float(dm[i,j]),euclidean=float(de[i,j]),similarity_pct=float(sim[i,j])))
    pairs=[dict(a=ids[i],b=ids[j],same_city=cities[i]["city"]==cities[j]["city"],
                geo_km=float(geo[i,j]),mahalanobis=float(dm[i,j]),euclidean=float(de[i,j]),
                similarity_pct=float(sim[i,j])) for i,j in zip(*tri)]
    far=sorted((r for r in pairs if r["geo_km"]>1000 and not r["same_city"]),key=lambda r:r["mahalanobis"])[:5]
    near=sorted((r for r in pairs if r["geo_km"]<=100),key=lambda r:-r["mahalanobis"])[:5]
    paired=sorted((r for r in pairs if r["same_city"]),key=lambda r:-r["mahalanobis"])
    ensure(len(far)==len(near)==5 and len(paired)==4 and len(pairs)==780,"点对数量异常")
    test=mantel(geo,dm)
    autocorr=moran(z,geo,ids)
    test["euclidean_r"]=float(np.corrcoef(geo[tri],de[tri])[0,1])
    test["one_per_city"]=city_subsets(cities,x,geo)
    ensure(test["permutations"]==9999 and 0<test["p"]<=1 and -1<=test["r"]<=1,"Mantel 检验异常")
    ensure(autocorr["permutations"]==999 and len(autocorr["features"])==8 and
           all(0<f["p"]<=f["q_bh"]+1e-12 and f["q_bh"]<=1 for f in autocorr["features"].values()),"Moran 检验异常")
    report=dict(version=3,n=len(cities),distinct_cities=len(set(c["city"] for c in cities)),
                ids=ids,keys=list(DNA),z_ddof=1,mean=mu.tolist(),sd=sd.tolist(),covariance=cov,
                rankings=comparisons,rankings_including_same_city=incl,pca=pca,ward=ward,
                moran=autocorr,mantel=test,far_twins=far,near_strangers=near,same_city=paired,
                criteria={"far":"不同城市且间距大于 1,000 km，取马氏距离最小的 5 对",
                          "near":"地理距离不超过 100 km，按马氏距离降序取 5 对，同城 4 对另列",
                          "similarity":"马氏距离在全部无序点对中的反向百分位，数值越大越相似，不是概率。"},
                caveats=["窗口代表指定核心片区，不代表整座城市。","上海两窗重叠，四组同城样本并非独立抽样。",
                         "遥感日期、物候、OSM 完整度和地表模型中的建筑影响跨城比较。","Mantel 检验反映相关性，不能证明因果。"])
    bundle=dict(version=3,ids=ids,features=FEATURES,cities=cities,raw=x.tolist(),z=z.tolist(),
                geo_km=geo.tolist(),azimuth_deg=bearing.tolist(),mahalanobis=dm.tolist(),euclidean=de.tolist(),
                similarity_pct=sim.tolist(),pairs=pairs,pca=pca,ward=ward,moran=autocorr,mantel=test,
                far_twins=far,near_strangers=near,same_city=paired)
    return bundle,report

def figure(output):
    """Generate the display figure by re-reading the two analysis products."""
    data=output/"data"
    bundle=read_json(data/"citydna_bundle.json")
    report=read_json(data/"stats_report.json")
    os.environ.setdefault("MPLCONFIGDIR",str(output/"cache"/"mpl"))
    import matplotlib
    matplotlib.use("Agg")
    from matplotlib import pyplot as plt, font_manager
    from matplotlib.ticker import StrMethodFormatter
    from PIL import Image
    chosen=next((f for f in ("Microsoft YaHei","Noto Sans CJK SC","SimHei") if any(
        item.name==f for item in font_manager.fontManager.ttflist)),None)
    if not chosen:
        raise RuntimeError("重绘图表需要 Microsoft YaHei、Noto Sans CJK SC 或 SimHei 中文字体")
    plt.rcParams.update({"font.sans-serif":[chosen,"DejaVu Sans"],"font.family":"sans-serif",
                         "axes.unicode_minus":False,"font.size":11})
    ink="#152f42";muted="#4f6976";teal="#007e78";gold="#ba501f";gray="#dce4e6"
    fig=plt.figure(figsize=(15,8.3),facecolor="#fbfcfa")
    fig.text(.061,.93,"CITYDNA     /     03       空间统计",color=teal,weight="bold",fontsize=12)
    fig.text(.059,.854,"城市相隔越远，空间形态差异就越大吗？",color=ink,weight="bold",fontsize=24)
    mt=report["mantel"]
    fig.text(.061,.797,f'{report["n"]} 个窗口 · {mt["pairs"]} 对比较     |     Mantel r = {mt["r"]:.3f}     '
             f'p = {mt["p"]:.4f}（双侧，{mt["permutations"]:,} 次置换）',color=muted,fontsize=13)
    ax=fig.add_axes([.077,.196,.517,.510],facecolor="none")
    right=fig.add_axes([.686,.222,.254,.418],facecolor="none")
    pairs=bundle["pairs"]
    x=[p["geo_km"] for p in pairs]
    y=[p["mahalanobis"] for p in pairs]
    ax.scatter(x,y,s=23,color="#668fa9",alpha=.40,edgecolors="none",zorder=2)
    xx=np.array([0,max(x)])
    fit=mt["fit"]
    ax.plot(xx,fit["intercept"]+fit["slope_per_km"]*xx,color=ink,lw=2,label="线性拟合",zorder=3)
    def mark(which,color,marker,label):
        rows=report[which]
        ax.scatter([p["geo_km"] for p in rows],[p["mahalanobis"] for p in rows],
                   c=color,marker=marker,s=76,edgecolors="white",linewidths=.9,label=label,zorder=4)
    mark("far_twins",teal,"o","千公里外最相似的 5 对")
    mark("same_city",gold,"D","同城 4 对")
    ax.set_xlabel("窗口中心间的地理距离（km）",color=muted,labelpad=8)
    ax.set_ylabel("空间形态差异（马氏距离）",color=muted,labelpad=10)
    ax.xaxis.set_major_formatter(StrMethodFormatter("{x:,.0f}"))
    ax.set_xlim(-65,max(x)*1.03)
    ax.set_ylim(0,max(y)*1.11)
    ax.legend(loc="lower left",ncols=3,frameon=False,bbox_to_anchor=(-.02,1.012),
              borderaxespad=0,handletextpad=.55,columnspacing=1.7,fontsize=10.6,labelcolor=ink)
    index={c["id"]:c for c in bundle["cities"]}
    fig.text(.658,.716,"同一城市内的形态差异",color=ink,fontsize=16,weight="bold")
    fig.text(.659,.667,"左侧为中心间距，右侧为马氏距离",color=muted,fontsize=11)
    same=report["same_city"]
    for i,p in enumerate(same):
        d=p["mahalanobis"]
        right.plot([0,d],[i,i],lw=6,solid_capstyle="round",color="#e7bdac",zorder=2)
        right.scatter(d,i,color=gold,s=78,edgecolor="white",lw=1,zorder=3)
        right.text(d+.20,i,f"{d:.2f}",color=gold,va="center",weight="bold",fontsize=12)
        a=index[p["a"]]
        right.text(0,i-.29,f'{a["city"]}   ·   {p["geo_km"]:.2f} km',ha="left",va="center",color=ink,fontsize=12)
    right.set_ylim(len(same)-.65,-.6)
    right.set_yticks([])
    right.set_xlim(0,max(p["mahalanobis"] for p in same)*1.24)
    right.set_xlabel("马氏距离",color=muted,labelpad=8)
    for ax1,axis in ((ax,"y"),(right,"x")):
        ax1.set_axisbelow(True)
        ax1.grid(axis=axis,lw=.8,color=gray)
        ax1.tick_params(length=0,pad=6,colors=muted,labelsize=10.5)
        ax1.spines[:].set_visible(False)
        ax1.spines["bottom"].set_visible(True)
        ax1.spines["bottom"].set_color(gray)
    fig.text(.061,.061,"马氏距离越小，窗口越相似。拟合线仅展示趋势，显著性来自窗口标签置换。四组同城样本中，上海两个方窗有部分重叠。",
             fontsize=10.7,color=muted)
    dest=output/"figures"/"mantel_distance.png"
    dest.parent.mkdir(parents=True,exist_ok=True)
    fig.savefig(dest,dpi=160,facecolor=fig.get_facecolor())
    plt.close(fig)
    with Image.open(dest) as im:
        im.verify()
    print("PASS figure",dest.name,flush=True)

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--figure",action="store_true",help="同时绘制中文统计图")
    args=parser.parse_args()
    output=ROOT/"reproduced"
    data=output/"data"
    cities=[]
    for cfg in CITIES:
        raw=read_json(ROOT/"tiles"/cfg["id"]/"meta.json")
        ensure(all(raw[k]==cfg[k] for k in ("id","lon","lat","epsg","city","name")),"窗口元数据不符")
        cities.append(raw)
    bundle,report=compute(cities)
    print("PASS 40x8 matrix, rank",report["covariance"]["rank"],
          "condition",round(report["covariance"]["condition_number"],5),"ridge",report["covariance"]["ridge"])
    print("PCA explained variance (%)",np.round(100*np.array(report["pca"]["variance_ratio"][:2]),3),
          "Ward K=4",[c["n"] for c in report["ward"]["clusters"]])
    print("Mahalanobis vs Euclidean, cross-city Top3 common:",report["rankings"]["hits"],"/",report["rankings"]["total"])
    test=report["mantel"]
    print(f"PASS Mantel r={test['r']:.8f} p={test['p']:.4f}, {test['permutations']} permutations",
          "| one per city r range",round(test["one_per_city"]["r_min"],4),round(test["one_per_city"]["r_max"],4))
    for k,row in report["moran"]["features"].items():
        print(f"  Moran {k:16s} I={row['I']:.6f} p={row['p']:.3f} qBH={row['q_bh']:.4f}")
    print("Top 5 >1000 km",flush=True)
    for row in report["far_twins"]:
        print(f"  {row['a']} -- {row['b']}   {row['geo_km']:.2f} km  D={row['mahalanobis']:.6f}",flush=True)
    report["sensitivity"]=read_scales(cities)
    report["phase3_complete"]=bundle["phase3_complete"]=True
    for name,content in (("citydna_bundle.json",bundle),("stats_report.json",report)):
        save_json(data/name,content)
        ensure(read_json(data/name)==content,"结果序列化核验失败")
        compare(content,read_json(ROOT/"data"/name),name)
    if args.figure:
        figure(output)
    print("PASS 统计结果与提交版一致，复算文件位于 reproduced/ 下。")
    return 0


def compare(value,reference,path):
    """Compare the full outputs, tolerating floating-point roundoff across systems."""
    if isinstance(value,dict):
        ensure(value.keys()==reference.keys(),path+" 字段不同")
        for key,v in value.items():
            compare(v,reference[key],path+"."+key)
    elif isinstance(value,list):
        ensure(len(value)==len(reference),path+" 长度不同")
        for i,v in enumerate(value):
            compare(v,reference[i],f"{path}[{i}]")
    elif isinstance(value,float):
        ensure(math.isclose(value,reference,abs_tol=1e-9,rel_tol=1e-9),path+" 数值不同")
    else:
        ensure(value==reference,path+" 不同")


if __name__=="__main__":
    sys.exit(main())
