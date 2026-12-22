"""重画论文和投影用图件，使用本地 OSM 几何，米制等比例。"""
from analyze import *
import matplotlib as mpl
mpl.use('Agg')
from matplotlib import pyplot as plt,patheffects as pe
from matplotlib.collections import LineCollection
from matplotlib.lines import Line2D
from matplotlib import font_manager
mpl.rcParams.update({'font.family':['Microsoft YaHei','SimHei','DejaVu Sans'] if not any(f.name=='Microsoft YaHei' for f in font_manager.fontManager.ttflist) else ['Microsoft YaHei'],'font.size':14,'axes.unicode_minus':False})
purple='#650660';blue='#15769E';ink='#243344';orange='#D35019';green='#007768'
def read(file):
 with (O/(file+'.csv')).open(encoding='utf-8-sig') as fp:return list(csv.DictReader(fp))
rows=sample(50,25);ds=valid(rows);slots=candidates()
def saveplot(name):
 plt.savefig(F/(name+'.png'),dpi=155,facecolor='white');plt.close()
def label(ax,p,t,dx=0,dy=0,c=ink,size=13,ha='left'):
 ax.annotate(t,p,xytext=(dx,dy),textcoords='offset points',color=c,fontsize=size,ha=ha,va='center',weight='bold',path_effects=[pe.withStroke(linewidth=4,foreground='white')],zorder=10)
def draw(ax,g,c,w=3,style='-',z=6):
 ax.plot(*g.xy,lw=w,c=c,ls=style,zorder=z,solid_capstyle='round',path_effects=[pe.withStroke(linewidth=w+1.8,foreground='white')])
def point(ax,p,col,s=70):
 ax.scatter(*p,s=s,c=col,edgecolor='white',linewidth=1.2,zorder=9)
def basemap(ax,x,y,h,w,bar=200):
 ax.set(xlim=(x-w/2,x+w/2),ylim=(y-h/2,y+h/2),aspect='equal',facecolor='#F6F5F0',xticks=[],yticks=[])
 for sp in ax.spines.values():sp.set_visible(False)
 clip=box(x-w/2,y-h/2,x+w/2,y+h/2)
 for a in get_parts(water.intersection(clip)):
    if a.geom_type=='Polygon':
        ax.fill(*a.exterior.xy,color='#B2DCEB',lw=0)
        for hole in a.interiors:ax.fill(*hole.xy,color='#F6F5F0')
 for major in [False,True]:
    lines=[list(g.coords) for i,g in line.items() if allowed(tags[i]) and ((tags[i]['highway'] in ('tertiary','primary','secondary'))==major) and g.intersects(clip)]
    ax.add_collection(LineCollection(lines,linewidths=1.7 if major else .8,colors='#B6BCBE' if major else '#D1D2CF',zorder=2))
 x0=x-w*.45;y0=y-h*.45
 ax.plot([x0,x0+bar],[y0,y0],color=ink,lw=2,zorder=8)
 label(ax,(x0,y0),str(bar)+' m',0,10,size=10)
 label(ax,(x+w*.43,y+h*.425),'↑N',ha='center',size=12)
def places(ax,names=True):
 for p,t in zip(bridges,['相门桥','东吴桥','葑门桥','竹辉桥']):
    point(ax,p.coords[0],purple)
    if names:
        if t=='相门桥' and ax.get_xlim()[0]>274540 and ax.get_ylim()[0]>3465600:label(ax,p.coords[0],t,-12,8,purple,13,'right')
        else:label(ax,p.coords[0],t,9,0,purple)
def new():
 f=plt.figure(figsize=(8,6));return f.add_axes([.008,.008,.984,.984])
def pair(ax,s,mode=0):
 row=next(x for x in ds if x['s']==s)
 a,b=row['a'],row['b'];p,q=pos[a],pos[b]
 l=LineString([p,q]);r,_=route(G,a,b)
 if mode:draw(ax,r,orange,4)
 if mode==2:
    v=slots[1];g=G.copy();g.add_edge(v['a'],v['b'],w=v['link']*1.2,way=-1)
    draw(ax,route(g,a,b)[0],green,4.4,z=7)
    draw(ax,LineString([pos[v['a']],pos[v['b']]]),green,4,'--',8)
    label(ax,pos[v['a']],'A2',8,8,green)
 else:draw(ax,l,blue,2.5,'--')
 for pt,txt,dx in [(p,'A',12),(q,'B',-12)]:
    point(ax,pt,ink,85);label(ax,pt,txt,dx,-2,ink,15,'center')
for mode,name in enumerate(['直线','步行','增桥']):
 ax=new();basemap(ax,275223,3466450,970,1293,200);pair(ax,525,mode);places(ax)
 if mode==0:label(ax,(275262,3466144),'205 米',0,-18,blue,14,'center')
 saveplot(name)
for typ in ['范围','采样','候选','过河路径']:
 f=plt.figure(figsize=(8,6));a=f.add_axes([.005,.01,.482,.98]);b=f.add_axes([.51,.01,.482,.98])
 for ax in [a,b]:basemap(ax,275300,3465750,2200,1440)
 if typ=='范围':
    a.clear();basemap(a,273870,3466100,8200,5360,1000)
    for i in [620591004,741784743]:draw(a,line[i],blue,1.6)
    draw(a,river,orange,4)
    label(a,(273510,3466130),'苏州古城',ha='center',size=16)
    draw(b,substring(river,0,loc[2]),orange);draw(b,substring(river,loc[2],loc[3]),green)
    label(b,(275045,3466050),'苏大段',0,0,orange,14,'right')
    label(b,(275110,3465140),'二郎巷段',0,0,green,14,'right')
    places(b)
 if typ=='采样':
    for r in rows:
        s=r['s'];f0=cross(s)
        draw(a,LineString([f0(-205),f0(205)]),'#538DA4',1)
        point(b,f0(0).coords[0],{'可达':green,'缺落点':orange,'穿水异常':purple}[r['status']],35)
        if 'E' in r:
            for n in (r['a'],r['b']):point(a,pos[n],purple,15)
    for ax in [a,b]:places(ax)
 if typ=='候选':
    for v in slots:
        p=river.interpolate(v['s']).coords[0]
        point(a,p,purple,38);label(a,p,v['site'],-12,0,ha='right',size=11)
        if 'link' in v:
            draw(b,LineString([pos[v['a']],pos[v['b']]]),green if v['site']=='A2' else purple,4)
            label(b,pos[v['b']],v['site'],-9,0,ha='right',size=12)
    places(a);places(b)
 if typ=='过河路径':
    for ax,s in [(a,525),(b,575)]:pair(ax,s,1);places(ax)
 saveplot(typ)
# 典型同岸路线
ax=new();basemap(ax,275315,3466380,990,1320)
for t in read('同岸对照'):
 if int(t['s'])!=525:continue
 a,b=int(t['n1']),int(t['n2']);r,_=route(without(G,set(ids+[51229445,501926969])),a,b)
 col=purple if int(t['bank'])==1 else green;draw(ax,r,col,3)
 draw(ax,LineString([pos[a],pos[b]]),col,1.6,'--')
 for n in [a,b]:point(ax,pos[n],col)
 label(ax,r.interpolate(.6,normalized=True).coords[0],str(round(r.length))+' 米',5,-11,col)
saveplot('同岸')
def axes():
 f,ax=plt.subplots(figsize=(10,5.6));f.subplots_adjust(left=.11,right=.98,top=.89,bottom=.19)
 ax.grid(axis='y',color='#E5E4E8');ax.set_axisbelow(True);ax.spines[['top','right','left']].set_visible(False)
 return ax
ax=axes()
for t,c,name in [('E',orange,'相对直线多走'),('delta',purple,'扣除同岸对照后')]:
 ax.plot([int(r['s']) for r in read('断面清单')],[float(r[t] or 'nan') for r in read('断面清单')],'-o',color=c,label=name)
ax.axhline(0,color=ink,lw=1);ax.set(xlabel='自相门桥起的沿河里程（米）',ylabel='距离（米）')
ax.legend(ncol=2,frameon=False,loc='upper center',bbox_to_anchor=(.5,1.2));saveplot('沿河剖面')
ax=axes()
gains=[r for r in read('逐断面节省') if r['site']=='A2']
ax.bar([int(r['s']) for r in gains],[float(r['saved']) for r in gains],width=36,color=green)
ax.set(xlabel='沿河里程（米）',ylabel='节省距离（米）',xlim=(0,1850));saveplot('A2节省')
ax=axes();r=read('增桥排名');xx=[v['site'] for v in r];yy=[float(v['mean']) for v in r]
ax.bar(xx,yy,color=[green]+[purple]*4,width=.58)
for x,y in zip(xx,yy):ax.text(x,y+5,f'{y:.1f}',ha='center')
ax.set(ylabel='平均节省距离（米）',ylim=(0,360));saveplot('方案对比')

