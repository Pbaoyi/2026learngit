from danube_cn import *
import matplotlib.ticker as mt
mpl.rcParams.update({'font.size':11.2,'axes.labelsize':11,'axes.titlesize':13,
   'xtick.labelsize':10,'ytick.labelsize':10,'figure.titlesize':16,'figure.titleweight':'bold','axes.unicode_minus':False})
out=G/'B_专题图'
def make(i,fig):
    n=B_FILES[i]
    if i not in (1,3,7):
        fig.set_layout_engine('constrained')
        fig.get_layout_engine().set(w_pad=.20,h_pad=.16,wspace=.045,hspace=.04)
    fig.canvas.draw()
    for ax in fig.axes:
        labs=[a.get_window_extent(fig.canvas.get_renderer()) for a in ax.get_xticklabels() if a.get_visible() and a.get_text()]
        if any(a.overlaps(b) for a,b in zip(labs,labs[1:])):print('Tick spacing',n)
    fig.savefig(out/(n+'.png'),dpi=225,facecolor='white')
    fig.savefig(G/'B_矢量图'/(n+'.pdf'),dpi=225,facecolor='white',metadata={'Title':n,'Creator':'Danube statistical graphics'})
    plt.close(fig)
def base(ax):
    connect(ax,pts=xy,alpha=.7)
    ax.set(xlabel='东向坐标（km）',ylabel='北向坐标（km）',aspect='equal',xlim=(4192,4440),ylim=(2658,2898))
    assert ax.get_xlim()[0]<xy[:,0].min()<=xy[:,0].max()<ax.get_xlim()[1]
    assert ax.get_ylim()[0]<xy[:,1].min()<=xy[:,1].max()<ax.get_ylim()[1]
    ax.xaxis.set_major_locator(MultipleLocator(50))
    ax.yaxis.set_major_locator(MultipleLocator(50))
    ax.grid(lw=.55,alpha=.65)
def first():
    fig,axes=plt.subplots(1,2,figsize=(13,5.8))
    for j,ax in enumerate(axes):ax.set_position([.078+.497*j,.15,.334,.75])
    for ax,k,h,unit in zip(axes,['upstream_n','betweenness'],['直接与间接上游测站总数','有向介数中心性'],['上游站数','介数中心性']):
        base(ax)
        sc=ax.scatter(*xy.T,c=N[k],s=43,cmap='viridis',ec='white',lw=.55,zorder=3)
        cb=fig.colorbar(sc,cax=fig.add_axes([.421 if k=='upstream_n' else .913,.20,.012,.64]))
        cb.outline.set_visible(False)
        if k=='upstream_n':cb.set_ticks([0,15,30,45,60,73])
        ax.set_title(h,loc='left')
    make(1,fig)
    fig,axes=plt.subplots(1,2,figsize=(13.5,5.35))
    for c,subset in pairs.groupby('connected'):
        axes[0].scatter(subset.straight_km,subset.anomaly_r,c=teal if c else grey,s=13 if c else 9,alpha=.67 if c else .32,lw=0,label='有上下游关系' if c else '无上下游关系')
        if c:axes[1].scatter(subset.river_km,subset.anomaly_r,c=teal,s=14,alpha=.67,lw=0)
    handles,labs=axes[0].get_legend_handles_labels()
    axes[0].legend(handles[::-1],labs[::-1],loc='lower right',fontsize=9.1,ncol=2,markerscale=1.8,columnspacing=.85,handletextpad=.35,bbox_to_anchor=(1.02,1.0))
    for ax,term,lbl in zip(axes,['全部 2,701 对测站','有上下游关系的 362 对测站'],['直线距离（km）','河道距离（km）']):
        ax.set(xlabel=lbl,ylabel='Pearson 相关系数 r',ylim=(0,1.04))
        ax.set_title(term,loc='left')
        ax.set_xlim(left=0)
    fig.suptitle('日流量距平相关性随距离的变化    /    1981–2005 年')
    make(2,fig)
    fig,axes=plt.subplots(1,2,figsize=(13.5,5.3))
    axes[0].set_position([.074,.172,.342,.664])
    axes[1].set_position([.602,.172,.365,.664])
    sc=axes[0].scatter(lag.km,lag.peak_days,c=lag.peak_r,cmap='viridis',s=54,ec='white',lw=.5,zorder=4)
    cb=fig.colorbar(sc,cax=fig.add_axes([.439,.205,.013,.598]),label='最大相关系数 r');cb.outline.set_visible(False)
    axes[0].set(xlabel='直接相连测站间的河道距离（km）',ylabel='相关性最高时的上游提前天数',yticks=[0,1,2],ylim=(-.26,2.25),xlim=(0,max(lag.km)+4))
    inter(axes[1])
    hh,tt=axes[1].get_legend_handles_labels()
    axes[1].legend(hh[::-1],tt[::-1],loc='upper right')
    fig.suptitle('73 条直接连边的时滞相关分析    /    1981–2005 年')
    make(3,fig)
    fig,axes=plt.subplots(1,3,figsize=(14.8,5.65))
    rank=np.argsort(N.outlet_km.values)
    for ax,k in zip(axes,['river','matched','geo']):
        ax.grid(False)
        im=ax.imshow(d[k][np.ix_(rank,rank)],cmap='Blues',vmin=0,vmax=1,interpolation='nearest',extent=(.5,74.5,74.5,.5))
        ax.set_title(names[k],fontsize=13,color=colors[k])
        ax.set(xlabel='信息来源站序号',xticks=[1,15,30,45,60,74],yticks=[1,15,30,45,60,74])
    axes[0].set_ylabel('信息接收站序号')
    cb=fig.colorbar(im,ax=axes,shrink=.67,label='邻居权重');cb.outline.set_visible(False)
    fig.suptitle('空间权重矩阵    /    74 站按距出口的河道距离从近到远排列')
    make(4,fig)
    frame=scores.pivot(index='ID',columns='model',values='NSE').loc[ids,models]
    assert np.isfinite(frame.values).all()
    fig,ax=plt.subplots(figsize=(12.4,5.3))
    bp=ax.boxplot([frame[k] for k in models],patch_artist=True,widths=.57,showfliers=True,
        flierprops={'markersize':4,'markeredgewidth':.9},medianprops={'color':'white','linewidth':2.1},whiskerprops={'lw':1.2})
    for i,k in enumerate(models):
        box=bp['boxes'][i];box.set(facecolor=colors[k],edgecolor=colors[k])
        bp['fliers'][i].set(markeredgecolor=colors[k])
        for kk in ['whiskers','caps']:
            for line in bp[kk][2*i:2*i+2]:line.set_color(colors[k])
    ax.set_xticks(range(1,6),[names[k] for k in models])
    ax.set_ylabel('逐站 NSE')
    ax.set_title('全网 74 站的次日预测表现    /    2011–2017 年',fontsize=16)
    ax.grid(axis='x',visible=False)
    make(5,fig)
    fig,ax=plt.subplots(figsize=(12.9,5.2))
    hydro(ax,detail=True)
    fig.suptitle('613 号出口站的实测与预报流量    /    2017 年前 180 天')
    make(6,fig)
def second():
    fig,axes=plt.subplots(1,3,figsize=(15.7,5.95))
    for j,ax in enumerate(axes):ax.set_position([.055+.300*j,.16,.228,.655])
    maxv=.04
    for ax,k in zip(axes,['matched','lstm','geo']):
        base(ax)
        val=gains['river_minus_'+k]
        assert np.max(abs(val))<=maxv
        np.testing.assert_allclose(val,sd.river_NSE-sd[k+'_NSE'],atol=1e-10)
        sc=ax.scatter(*xy.T,c=val,s=55,cmap=cmap,vmin=-maxv,vmax=maxv,zorder=3,edgecolors='#657F90',linewidth=.52)
        ax.set_title('对比 '+names[k],fontsize=12)
    cb=fig.colorbar(sc,cax=fig.add_axes([.903,.194,.011,.583]),label='ΔNSE',ticks=[-.04,-.02,0,.02,.04]);cb.outline.set_visible(False)
    fig.suptitle('全网 74 站的 ΔNSE    /    River-GCN-LSTM 减去各基准模型')
    make(7,fig)
    loc=pd.read_csv(A/'gain_geo_local.csv').set_index('ID').loc[ids]
    glob=stats.loc['geo']
    assert abs((loc.z@loc.lag)/(loc.z@loc.z)-glob.I)<1e-10
    fig,ax=plt.subplots(figsize=(10.8,5.9))
    ax.scatter(loc.z,loc.lag,c=blue,s=44,edgecolors='white',lw=.65,zorder=4)
    ax.axhline(0,lw=.85,c=muted);ax.axvline(0,lw=.85,c=muted)
    r=np.array([loc.z.min()-.2,loc.z.max()+.2])
    ax.plot(r,r*glob.I,color=ink,lw=1.7)
    ax.set(xlabel='标准化 ΔNSE（River-GCN-LSTM − Matched-GCN-LSTM）',ylabel='标准化 ΔNSE 的空间滞后值',xlim=(r[0],r[1]),ylim=(-1.48,1.67))
    ax.set_title("全局 Moran's I    /    74 站地理 3 近邻权重",fontsize=15)
    ax.text(.03,.933,f"I = {glob.I:.4f}       p = {glob.p:.4f}",transform=ax.transAxes,fontsize=12,color=ink,weight='bold')
    make(8,fig)
    assert (loc.lisa_q.min()>.05 and loc.gi_q.min()>.05)
    fig,axes=plt.subplots(1,2,figsize=(12.7,6.4))
    for ax,title in zip(axes,["局部 Moran's I","Getis–Ord Gi*"]):
        base(ax)
        ax.scatter(*xy.T,color='#A3B6C1',s=44,ec='white',lw=.6,zorder=4,label='BH 校正后未达显著水平（74 站）')
        ax.set_title(title+'   /   显著性阈值 q < 0.05',fontsize=12.5)
        ax.legend(loc='lower left',fontsize=10,handletextpad=.3)
    fig.suptitle('ΔNSE 局部检验（地理 3 近邻）    /    River-GCN-LSTM − Matched-GCN-LSTM',fontsize=14)
    make(9,fig)
    fig,axes=plt.subplots(1,4,figsize=(15.6,5.45),sharey=True)
    for i,(ax,regime,title) in enumerate(zip(axes,['low','mid','high','extreme'],['低流量 ≤ P10','P10 < 中流量 < P90','高流量 ≥ P90','极端流量 ≥ P98'])):
        col=regime+'_MAE'
        vals=scores.pivot(index='ID',columns='model',values=col).loc[ids,models]
        n=[72,74,74,71][i]
        assert (vals.notna().sum().values==n).all()
        med=vals.median()
        assert np.allclose(med,pd.read_csv(A/'median_summary.csv',index_col='model').loc[models,col])
        ys=np.arange(5)
        ax.set_axisbelow(True);ax.grid(axis='y',visible=False)
        ax.barh(ys,med.values,height=.51,color=[colors[k] for k in models])
        ax.set(xlim=(0,med.max()*1.44),ylim=(4.58,-.58),xlabel='MAE 中位数（m³/s）')
        ax.set_yticks(ys,[names[k] for k in models])
        ax.xaxis.set_major_locator(MaxNLocator(4))
        for y,v in zip(ys,med):ax.text(v+med.max()*.035,y,f'{v:.3f}',va='center',fontsize=9.8,color=ink,weight='bold' if v==med.min() else 'normal')
        ax.set_title(title+f'  ·  {n} 站',fontsize=11.7)
    fig.suptitle('不同流量条件下的次日预测误差    /    按各站训练期流量分位数划分',fontsize=15.5)
    make(10,fig)
    reg=pd.read_csv(A/'ols_hc3.csv',index_col='variable').drop(index='intercept')
    assert list(reg.index)==['log1p_area','slope_mean','forest_fra','indegree']
    fig,ax=plt.subplots(figsize=(12,5.4))
    ax.axvline(0,color=muted,lw=1.25,ls='--')
    ax.grid(axis='y',visible=False)
    ax.errorbar(reg.beta,np.arange(4),xerr=(reg.hi-reg.lo)/2,fmt='o',color=blue,capsize=5,lw=2,ms=7,label='回归系数与 95% 置信区间（HC3）')
    ax.set_yticks(range(4),['ln(1 + 集水面积)','平均坡度','森林覆盖率','直接上游站数'])
    ax.set_ylim(3.58,-.95)
    ax.legend(loc='upper right',fontsize=10)
    ax.xaxis.set_major_formatter(FormatStrFormatter('%.3f'))
    ax.set_xlabel('流域属性每增加 1 个标准差对应的 ΔNSE 变化量')
    ax.set_title('流域属性与 ΔNSE 的关系    /    River-GCN-LSTM − Matched-GCN-LSTM',fontsize=14.5)
    make(11,fig)
    hist=pd.read_csv(A/'history.csv')
    fig,ax=plt.subplots(figsize=(11.7,5.25))
    for k,ls in zip(models[:4],['-','--','-.',(0,(2,1))]):
        tab=hist[hist.model==k].groupby('epoch').val.mean()
        ax.plot(tab.index,tab.values,color=colors[k],label=names[k],lw=2,ls=ls)
    ax.set(xlabel='训练轮次（epoch）',ylabel='验证集 MSE（标准化流量）',xlim=(1,max(hist.epoch)+.7))
    ax.grid(axis='x',visible=False)
    ax.legend(loc='upper right',ncol=2,fontsize=10.5)
    ax.set_title('各模型的验证误差    /    每轮只对尚未早停的训练结果取均值',fontsize=14.7)
    make(12,fig)
if __name__=='__main__':
    first()
    second()
    print('All 12 B plots generated from archived predictions and original analysis tables.')

