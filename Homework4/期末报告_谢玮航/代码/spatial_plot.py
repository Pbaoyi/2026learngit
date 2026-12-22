"""在 spatial.py 之后运行，生成莫兰散点图。"""
import matplotlib as mpl
mpl.use('Agg')
from matplotlib import pyplot as plt
from spatial import ROOT,read,np
mpl.rcParams.update({'font.family':'Microsoft YaHei','font.size':13,'axes.unicode_minus':False})
violet,teal,ink,grey='#630561','#007768','#222B35','#536174'
def canvas(title,caption):
    fig,ax=plt.subplots(figsize=(11.6,7.2))
    fig.subplots_adjust(left=.12,right=.95,top=.79,bottom=.21)
    fig.text(.056,.905,title,fontsize=22,weight='bold',color=violet)
    fig.text(.058,.843,caption,fontsize=13,color=grey)
    ax.spines[:].set_visible(False)
    ax.grid(axis='y',color='#E3E6EB')
    ax.set_axisbelow(True)
    ax.tick_params(length=0,pad=8,colors=ink)
    return fig,ax

def save(fig,name,caption):
    fig.text(.058,.045,caption,fontsize=11,color=grey)
    fig.savefig(ROOT/'图件'/(name+'.png'),dpi=175,facecolor='white')
    plt.close(fig)

def scatter():
    rows=read('Moran散点')
    tests=read('空间自相关')
    z,lag=np.array([[float(r['z']),float(r['Wz'])] for r in rows]).T
    I=float(tests[0]['I'])
    fig,ax=canvas('相邻断面的绕行距离呈正空间自相关',f'全局 莫兰指数 = {I:.3f}      25 个断面，22 对邻居      9,999 次置换，单侧伪 p = 0.0001')
    ax.axhline(0,c='#A0A6AE',lw=1)
    ax.axvline(0,c='#A0A6AE',lw=1)
    ax.set(xlim=(-2.3,2),ylim=(-2.1,1.8),xlabel='本断面多走距离的标准化值（z）',ylabel='邻居的平均标准化值（Wz）')
    x=np.array([-2.2,1.8])
    ax.plot(x,I*x,color=teal,lw=2)
    ax.scatter(z,lag,s=78,c=violet,zorder=5,edgecolors='white',lw=.8)
    for s in [175,525,1275]:
        i=next(i for i,r in enumerate(rows) if int(r['s'])==s)
        ax.annotate(f'{s} 米断面',(z[i],lag[i]),xytext={175:(10,10),525:(-45,19),1275:(38,-3)}[s],textcoords='offset points',fontsize=11,color=ink)
    save(fig,'绕行距离空间自相关','以相门桥为起点。沿河相隔 50 米的有效断面互为邻居，缺口断开，25 米处的孤立断面未纳入检验。绿线斜率为全局莫兰指数。')

if __name__=='__main__':
    scatter()
