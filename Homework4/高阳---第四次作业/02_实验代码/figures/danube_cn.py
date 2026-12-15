"""Replot the archived Danube experiment, using original predictions and no training."""
from pathlib import Path
import os,io,zipfile,sys
import numpy as np,pandas as pd
from matplotlib import use
use("Agg")
import matplotlib as mpl
import matplotlib.pyplot as plt
import matplotlib.dates as mdates
from matplotlib.ticker import MaxNLocator,FormatStrFormatter,MultipleLocator
from matplotlib.lines import Line2D
from matplotlib.patches import Rectangle,Patch
from matplotlib.colors import LinearSegmentedColormap
from matplotlib.font_manager import FontProperties
F=Path(__file__).resolve().parents[1]
G=F/'redrawn'
for sub in ('A_汇报图','B_专题图','B_矢量图'):
    (G/sub).mkdir(exist_ok=True,parents=True)
A_FILES=['A0_研究区与测站筛选.png', 'A1_真实上游与等入度近邻.png', 'A2_流量相关性与上下游时滞.png', 'A3_38个接收站的五种方法对比.png', 'A4_增益分布与空间自相关.png', 'A5_613号出口站的流量过程.png', 'A6_随机种子与站点子集检验.png']
B_FILES=['', 'B01_上游测站数与有向介数中心性', 'B02_直线距离、河道距离与流量相关', 'B03_河段长度与峰值相关时滞', 'B04_Geo、River与Matched权重矩阵', 'B05_全网74站的NSE分布', 'B06_出口站实测与预报流量曲线', 'B07_River相对三种参照模型的增益', 'B08_全局Moran散点图', 'B09_局部Moran与Gi星冷热点', 'B10_不同流量条件下的预测误差', 'B11_流域属性与预测增益的关联', 'B12_四种模型的验证误差曲线']
A=F/'results/analysis'
T=F/'results/tables'
N=pd.read_csv(F/'data/nodes.csv',index_col='ID')
ids=N.index
d=dict(np.load(F/'data/series.npz',allow_pickle=False))
assert np.array_equal(d['ids'],ids)
xy=N[['x_m','y_m']].values/1000
pos=xy-xy.min(axis=0)
scores=pd.read_csv(A/'station_mean_scores.csv')
sd=pd.read_csv(T/'station_detail.csv').query("sample=='common'").set_index('ID').loc[ids]
pairs=pd.read_csv(A/'pairs_train.csv')
lag=pd.read_csv(A/'lags_train.csv')
cv=lag[[f'r_lag_{i}' for i in range(8)]].quantile([.25,.50,.75]).values
peakcounts=lag.peak_days.value_counts().sort_index().to_list()
assert peakcounts==[58,14,1]
gains=pd.read_csv(A/'gains.csv',index_col='ID').loc[ids]
stats=pd.read_csv(A/'global_moran.csv').query("variable=='gain'").set_index('graph')
gain=pd.read_csv(T/'paired_gain.csv').query("contrast=='river_minus_matched'").set_index(['sample','group'])
delta=sd.delta_NSE_river_matched.values
rec=sd.receiver.to_numpy()==1
assert np.allclose(gains.river_minus_matched.values,delta)
assert rec.sum()==38
wins=int((delta[rec]>0).sum())
losses=int((delta[rec]<0).sum())
names={'river':'River-GCN-LSTM','matched':'Matched-GCN-LSTM','lstm':'LSTM','geo':'Geo-GCN-LSTM','persistence':'Persistence'}
models=list(names)
ink='#123346'; muted='#476478'; grid='#D7E3E9'; teal='#00796E'; warm='#C74720';blue='#2266A4';grey='#768B9A';pale='#EAF3F4'
colors=dict(zip(models,[teal,warm,ink,blue,grey]))
cmap=LinearSegmentedColormap.from_list('gain',[warm,'#F9E3D9','#FAFCFC','#CCE9E4',teal])
from matplotlib import font_manager
available={font.name for font in font_manager.fontManager.ttflist}
cn_font=next((name for name in ['Microsoft YaHei','Noto Sans CJK SC','Source Han Sans SC','PingFang SC','SimHei'] if name in available),None)
if cn_font is None:
    raise RuntimeError('请先安装中文字体，如微软雅黑或 Noto Sans CJK SC。')
def theme():
    mpl.rcParams.update({'font.family':cn_font,'font.size':12,'axes.spines.top':False,'axes.spines.right':False,'axes.spines.left':False,'axes.spines.bottom':False,
      'text.color':ink,'axes.titleweight':'bold','axes.labelcolor':muted,'xtick.color':muted,'ytick.color':muted,'axes.grid':True,
      'axes.axisbelow':True,'grid.color':grid,'grid.linewidth':.65,'xtick.major.size':0,'ytick.major.size':0,'axes.titlepad':10,
      'legend.frameon':False,'axes.unicode_minus':False,'axes.labelpad':8,'xtick.major.pad':7,'ytick.major.pad':7,
      'pdf.fonttype':42,'axes.formatter.useoffset':False,'savefig.facecolor':'white','figure.facecolor':'white'})
theme()
b=int(d['split'][1])
ts=pd.to_datetime(d['dates'][b:].astype(str))
ix=np.flatnonzero(ts.year==2017)[:180]
t=ts[ix]
j=ids.get_loc(613)
obs=d['q'][b:,j][ix]
lines={'persistence':d['q'][b-1:-1,j][ix]}
with zipfile.ZipFile(F/'results/RiverResults.zip') as z:
    for k in ['river','matched']:
        lines[k]=np.mean([np.load(io.BytesIO(z.read(f'{k}_{seed}.npz')))['pred'][ix,j] for seed in [17,42,73]],axis=0)
def hydro(ax,detail=False):
    styles={'river':'-','matched':(0,(5,2)),'persistence':(0,(1,2))}
    for k in ['river','matched','persistence']:
        ax.plot(t,lines[k],label=names[k],color=colors[k],ls=styles[k],lw=2.2 if not detail else 1.8,zorder={'river':3,'matched':4,'persistence':2}[k])
    ax.plot(t,obs,label='实测流量',color=ink,lw=1.3,alpha=.92,zorder=5)
    ax.set(xlim=(t[0],t[-1]),ylim=(0,max(obs)*1.09),ylabel='日均流量（m³/s）')
    ax.yaxis.set_major_locator(MultipleLocator(200))
    ax.xaxis.set_major_locator(mdates.MonthLocator())
    ax.xaxis.set_major_formatter(mdates.DateFormatter('%m 月'))
    ax.grid(axis='x',visible=False)
    ax.legend(loc='lower center',ncol=4,bbox_to_anchor=(.5,1.005),fontsize=11 if detail else 12)
def connect(ax,key='river',highlight=False,pts=None,alpha=.88):
    loc=pos if pts is None else pts
    for i,j in zip(*np.nonzero(d[key])):
        shared=(d['matched'][i,j]>0) and (d['river'][i,j]>0)
        col=('#869DAE' if shared else colors[key]) if highlight else '#96B0BF'
        ax.annotate('',loc[i],loc[j],arrowprops=dict(arrowstyle='-|>',shrinkA=2,shrinkB=3,color=col,alpha=alpha,lw=1.25 if highlight else .85,mutation_scale=10 if highlight else 7),zorder=1)
def frame(ax):
    ax.set(xlim=(-12,235),ylim=(-10,218),aspect='equal')
    ax.axis('off')
    ax.plot([1,51],[11,11],color=ink,lw=1.4,marker='|',markersize=7)
    ax.text(26,18,'50 km',ha='center',fontsize=10)
    ax.annotate('',(8,207),(8,185),arrowprops={'arrowstyle':'-|>','color':ink,'lw':1.4})
    ax.text(8,207,'N',ha='center',va='bottom',fontsize=10)
def ann(x,y,s,z=12,c=ink,bold=False,ha='left'):
    return fig.text(x,y,s,fontsize=z,va='center',ha=ha,color=c,weight='bold' if bold else 'normal')
def start(no,cat,title):
    global fig
    fig=plt.figure(figsize=(16,9),dpi=100)
    fig.add_artist(Rectangle((.052,.926),.028,.009,transform=fig.transFigure,fc=teal))
    ann(.091,.931,'多瑙河上游     /     '+cat,12,teal,True)
    ann(.948,.93,f'LamaH-CE     /     {no:02d}',12,muted,True,'right')
    ann(.05,.848,title,25,ink,True)
def hline(x1,x2,y,col=grid):
    fig.add_artist(Line2D([x1,x2],[y,y],lw=.75,color=col,transform=fig.transFigure))
def saveA(i):
    p=Path(A_FILES[i])
    fig.canvas.draw()
    boxes=[(a.get_text(),a.get_window_extent())for a in fig.texts]
    for j,(s,box) in enumerate(boxes):
        assert box.x0>=0 and box.x1<fig.bbox.x1,(s,box)
        for s1,b1 in boxes[:j]:
            if b1.overlaps(box):print('Overlap',i,s,s1)
    fig.savefig(G/'A_汇报图'/p.name,dpi=160)
    plt.close(fig)
def inter(ax):
    ax.fill_between(range(8),cv[0],cv[2],color=teal,alpha=.15,label='四分位区间')
    ax.plot(cv[1],lw=2.5,c=teal,marker='o',label='中位数')
    ax.set(xlim=(-.3,7.3),ylim=(.2,1.0),xticks=np.arange(8),xlabel='上游提前天数',ylabel='Pearson 相关系数 r')
    ax.grid(axis='x',visible=False)
def chart_scores():
    """A3. Match each site's three-seed score before comparing medians."""
    global fig
    tables=T;analysis=A
    from matplotlib.font_manager import FontProperties as FP
    model_names={'river':'River-GCN-LSTM','matched':'Matched-GCN-LSTM','geo':'Geo-GCN-LSTM','lstm':'LSTM','persistence':'Persistence'}
    mask="sample=='common' and group=='receivers_38'"
    group=pd.read_csv(tables/'group_metrics.csv').query(mask).set_index('model')
    contrasts=pd.read_csv(tables/'paired_gain.csv').query(mask).set_index('contrast')
    detail=pd.read_csv(tables/'station_detail.csv').query("sample=='common' and receiver==1").set_index('ID')
    raw=pd.read_csv(analysis/'station_seed_scores.csv')
    raw=raw[raw.ID.isin(detail.index)]
    assert detail.index.is_unique and len(detail)==38 and detail.n_days.sum()==96946
    assert len(raw)==38*13 and not raw.duplicated(['ID','model','seed']).any()
    metrics=['NSE','KGE','MAE']
    means=raw.groupby(['model','ID'])[metrics].mean()
    scores=means.groupby(level='model').median().sort_values('NSE',ascending=False)
    compare={}
    for k in scores.index:
        v=means.loc[k].loc[detail.index]
        expected=detail[[k+'_'+col for col in metrics]].to_numpy()
        np.testing.assert_allclose(v.to_numpy(),expected,atol=1e-10,rtol=0)
        np.testing.assert_allclose(scores.loc[k].values,[group.loc[k,'median_'+col] for col in metrics],atol=1e-10,rtol=0)
        if k=='river': continue
        diff=means.loc['river','NSE']-means.loc[k,'NSE']
        assert len(diff)==38 and diff.notna().all()
        wins=int((diff>1e-12).sum());ties=int((diff.abs()<=1e-12).sum());losses=int((diff< -1e-12).sum())
        delta=float(diff.median())
        check=contrasts.loc['river_minus_'+k]
        assert (wins,ties,losses)==(check.wins,check.ties,check.losses)
        assert abs(check.median_delta_NSE-delta)<1e-10 and wins+ties+losses==38
        compare[k]=(delta,wins,ties,losses)
        print(model_names[k],'change',round(delta,5),'W/T/L',wins,ties,losses,'rate',round(100*wins/38,1))
    print(scores.round(6).to_string())
    fig=plt.figure(figsize=(16,9),dpi=160,facecolor='white')
    fonts={'r':'msyh.ttc','m':'msyh.ttc','b':'msyhbd.ttc'}
    def txt(x,y,s,sz,wt='r',col=ink,ha='left'):
        face=Path('C:/Windows/Fonts')/fonts[wt]
        fp=FP(fname=str(face),size=sz) if face.exists() else FP(family=cn_font,weight='bold' if wt=='b' else 'normal',size=sz)
        return fig.text(x,y,s,fontproperties=fp,ha=ha,va='center',color=col)
    def rect(x,y,w,h,fill):
        fig.add_artist(Rectangle((x,y),w,h,facecolor=fill,edgecolor='none',lw=0,zorder=0,transform=fig.transFigure))
    def lin(x,x2,y,color=grid,lw=.75):
        fig.add_artist(Line2D([x,x2],[y,y],transform=fig.transFigure,color=color,lw=lw,solid_capstyle='butt'))
    rect(.052,.926,.028,.009,teal)
    txt(.091,.931,'多瑙河上游     /     模型评价     /     2011–2017 年',12,'b',teal)
    txt(.948,.931,'LamaH-CE     /     03',12,'b',muted,'right')
    txt(.05,.846,'38 个接收站的次日流量预测表现',25,'b')
    txt(.052,.731,'各模型的站点指标中位数',17,'b')
    txt(.525,.731,'River-GCN-LSTM 与各基准模型的逐站比较',17,'b')
    lin(.052,.492,.682,teal,1.4)
    lin(.525,.948,.682,teal,1.4)
    txt(.052,.64,'模型',12,'b',muted)
    left=[(.286,'NSE ↑','NSE'),(.368,'KGE ↑','KGE'),(.485,'MAE ↓ (m³/s)','MAE')]
    for x,h,_ in left: txt(x,.64,h,12,'b',muted,'right')
    txt(.581,.64,'配对 ΔNSE 中位数',12,'b',muted,'center')
    locs=[.676,.733,.79]
    for x,h,col in zip(locs,['胜','平','负'],[teal,muted,warm]):txt(x,.64,h,12,'b',col,'center')
    txt(.948,.64,'River 胜率',12,'b',muted,'right')
    for i,(k,r) in enumerate(scores.iterrows()):
        y=.550-i*.105
        first=(k=='river')
        if first:
            rect(.044,y-.047,.912,.094,pale)
        txt(.052,y,model_names[k],14,'b' if first else 'm',teal if first else ink)
        for x,_,metric in left:txt(x,y,format(r[metric],'.3f' if metric=='MAE' else '.4f'),14,'b' if first else 'r',ink,'right')
        if first:
            txt(.525,y,'ΔNSE = NSE(River-GCN-LSTM) − NSE(基准模型)',13.5,'m',ink)
            continue
        d,w,t,l=compare[k]
        txt(.581,y,f'{d:+.4f}',14,'b',teal if d>0 else warm,'center')
        for x,v,col in zip(locs,[w,t,l],[teal,muted,warm]):
            txt(x,y,str(v),14,'m',col,'center')
        rect(.834,y-.007,.052,.014,'#DFE8EC')
        rect(.834,y-.007,.052*w/38,.014,teal)
        txt(.948,y,f'{w/38:.1%}',13.4,'m',ink,'right')
        lin(.052,.948,y-.0525,grid,.68)
    fig.canvas.draw()
    bounds=[(a.get_text(),a.get_window_extent(fig.canvas.get_renderer())) for a in fig.texts]
    for i,(s,b) in enumerate(bounds):
        assert b.x0>0 and b.y0>0 and b.x1<fig.bbox.width and b.y1<fig.bbox.height,(s,b)
        for s1,b1 in bounds[:i]:assert not b.overlaps(b1),(s,s1)
    saveA(3)

def presentation():
    start(1,'空间网络','邻居数量相同时，两种网络分别连接哪些测站？')
    common=np.count_nonzero((d['river']>0)&(d['matched']>0))
    assert common==29
    for i,(k,label) in enumerate([('river','River-GCN-LSTM'),('matched','Matched-GCN-LSTM')]):
        x=.268+.465*i
        ann(x,.748,label+('   /   上游等权' if not i else '   /   地理近邻按距离加权'),15,colors[k],True,'center')
        ax=fig.add_axes([x-.213,.070,.426,.545])
        frame(ax);connect(ax,k,True)
        ax.scatter(*pos.T,s=28,c=ink,ec='white',lw=.7,zorder=3)
        pp=pos[ids.get_loc(613)]
        ax.scatter(*pp,s=64,c=colors[k],ec='white',lw=1,zorder=4)
        ax.text(pp[0]-4,pp[1]+9,'出口 613',ha='right',color=ink,fontsize=10)
        ls=[Line2D([0],[0],color=colors[k],lw=2.6,label='44 条独有连边'),Line2D([0],[0],color='#869DAE',lw=2.6,label='29 条共有连边')]
        fig.legend(handles=ls,bbox_to_anchor=(x,.653),loc='center',ncol=2,fontsize=11.6,handlelength=1.8,columnspacing=1.35)
    saveA(1)
    start(2,'空间分析     /     1981–2005 年','日流量距平的相关性与上下游时滞')
    ann(.058,.744,'200 km 内的 2,690 对测站',16,ink,True)
    ann(.546,.744,'上游提前天数   /   73 条直接连边',16,ink,True)
    bins=[0,25,50,75,100,150,200]
    x=pd.cut(pairs.straight_km,bins,include_lowest=True)
    summary=pairs.groupby([x,'connected'],observed=True).anomaly_r.agg(['size','median'])
    assert summary['size'].sum()==2690
    ax=fig.add_axes([.087,.173,.369,.451])
    ax.grid(axis='x',visible=False)
    for connected,c,lab,mark in [(True,teal,'有上下游关系','o'),(False,grey,'无上下游关系','s')]:
        v=summary.xs(connected,level=1)['median']
        ax.plot(range(6),v,lw=2.4,marker=mark,color=c,label=lab)
        for j,val in enumerate(v):ax.text(j,val+(.045 if connected else -.067),f'{val:.2f}',color=c,ha='center',fontsize=11)
    ax.set_xticks(range(6),[str(x)+'–'+str(y) for x,y in zip(bins,bins[1:])],fontsize=11)
    ax.set(ylim=(.15,1),xlim=(-.35,5.35),ylabel='Pearson 相关系数中位数',xlabel='直线距离（km）')
    ax.legend(loc='lower center',bbox_to_anchor=(.5,1.018),fontsize=11,ncol=2,columnspacing=1.4,handlelength=2)
    ax=fig.add_axes([.574,.173,.367,.451])
    inter(ax)
    hh,tt=ax.get_legend_handles_labels()
    ax.legend(hh[::-1],tt[::-1],loc='lower center',bbox_to_anchor=(.5,1.018),ncol=2,fontsize=11)
    ax.text(.50,.90,'相关性最高时的上游提前天数',transform=ax.transAxes,va='top',weight='bold',fontsize=12)
    ax.text(.50,.79,'同日            58 条\n提前 1 天    14 条\n提前 2 天      1 条',transform=ax.transAxes,va='top',linespacing=1.5,fontsize=11.5)
    saveA(2)
    chart_scores()
    start(4,'空间分析     /     2011–2017 年','ΔNSE 的空间分布    /    River-GCN-LSTM − Matched-GCN-LSTM')
    ann(.052,.74,'38 个接收站的增益分布',16,ink,True)
    ax=fig.add_axes([.048,.07,.408,.55]);frame(ax);connect(ax)
    ax.scatter(*pos[~rec].T,s=34,facecolor='white',edgecolor='#839BAB',linewidth=1.05,zorder=3)
    ax.scatter(*pos[rec].T,s=76,c=np.where(delta[rec]>0,teal,warm),edgecolor='white',lw=1.0,zorder=4)
    for x,s,c in [(.053,f'●  {wins} 站提升',teal),(.164,f'●  {losses} 站下降',warm),(.271,'○  36 站无直接上游测站',muted)]:ann(x,.673,s,11.7,c,True)
    ann(.517,.74,'全局 Moran\'s I   /   全网 74 站',16,ink,True)
    for x,graph,term in [(.518,'geo','地理 3 近邻'),(.733,'river','河网邻接')]:
        r=stats.loc[graph]
        ann(x,.671,f'{term}    I = {r.I:.4f}    p = {r.p:.4f}',11.4,muted,True)
    ann(.517,.577,'逐站 ΔNSE   /   38 个接收站',16,ink,True)
    ax=fig.add_axes([.561,.161,.383,.361])
    v=np.sort(delta[rec])
    ax.grid(axis='x',visible=False);ax.axhline(0,lw=.9,c=muted,zorder=1)
    ax.bar(np.arange(1,39),v,color=np.where(v>0,teal,warm),width=.78,zorder=2)
    ax.set(xlim=(0,39),xticks=[1,7,15,23,31,38],ylabel='ΔNSE',xlabel='按 ΔNSE 从小到大排列的测站序号')
    ax.yaxis.set_major_locator(MaxNLocator(5))
    saveA(4)
    start(5,'模型评价     /     613 号出口站','英戈尔施塔特出口站次日流量预报    /    2017 年前 180 天')
    pk=int(np.argmax(obs))
    ann(.054,.739,f'实测峰值    {obs[pk]:.1f} m³/s  ·  {t[pk]:%m 月 %d 日}',12.4,ink,True)
    for x,k in [(.392,'river'),(.665,'matched')]:
        ann(x,.739,f'{names[k]}   MAE  {np.mean(abs(lines[k]-obs)):.2f} m³/s',12.1,colors[k],True)
    hydro(fig.add_axes([.10,.14,.84,.48]))
    saveA(5)
    start(6,'稳健性检验     /     2011–2017 年','不同随机种子与站点子集下的 ΔNSE')
    ann(.052,.734,'随机种子   /   38 个接收站',16,ink,True)
    ax=fig.add_axes([.088,.189,.292,.42])
    ax.grid(axis='y',visible=False);ax.axvline(0,c=muted,lw=1,ls='--')
    rng=np.random.default_rng(613)
    for i,seed in enumerate([17,42,73]):
        v=sd.loc[rec,'delta_seed_'+str(seed)].values
        y=2-i
        ax.scatter(v,y+rng.uniform(-.21,.21,len(v)),s=30,color=np.where(v>0,teal,warm),alpha=.7,linewidths=0)
        ax.scatter(np.median(v),y,s=85,color=ink,marker='D',ec='white',lw=.9,zorder=6)
    handles=[Line2D([],[],marker=m,ls='',color=c,label=lab,ms=6) for m,c,lab in [('o',teal,'提升'),('o',warm,'下降'),('D',ink,'中位数')]]
    ax.legend(handles=handles,loc='lower center',bbox_to_anchor=(.5,1.025),ncol=3,fontsize=11.5,handlelength=.8,columnspacing=1.7)
    ax.set(xlim=(-.029,.033),ylim=(-.6,2.6),yticks=[2,1,0],yticklabels=['17','42','73'],xlabel='逐站 ΔNSE',ylabel='随机种子')
    ax.xaxis.set_major_locator(MultipleLocator(.015))
    ann(.433,.734,'River-GCN-LSTM − Matched-GCN-LSTM',16,ink,True)
    for x,term in [(.433,'样本范围'),(.696,'有效站数'),(.829,'ΔNSE 中位数'),(.947,'River 胜出站数')]:ann(x,.642,term,11.6,muted,True,'left' if x<.5 else 'right')
    hline(.433,.947,.607,teal)
    groups=['receivers_38','different_31','receiver_no_cut','receiver_no_strong','receiver_complete','receivers_38']
    labels=['全部接收站','邻居集合不同','剔除上游连接被截断的站点','剔除受强人为干扰的站点','流量记录完整','仅保留目标日流量已核验的记录']
    for i,(group,term) in enumerate(zip(groups,labels)):
        row=gain.loc[('checked_target' if i==5 else 'common',group)]
        y=.559-i*.084
        ann(.433,y,term,12.3,ink,i==0)
        ann(.696,y,str(int(row.n_scored)),12.5,ink,i==0,'right')
        ann(.829,y,f'{row.median_delta_NSE:+.4f}',13,teal,True,'right')
        ann(.947,y,str(int(row.wins)),12.5,ink,i==0,'right')
        hline(.433,.947,y-.041)
    saveA(6)
    print('Validated A1–A6.')
if __name__=='__main__':presentation()

