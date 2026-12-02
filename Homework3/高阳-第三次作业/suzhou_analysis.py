"""绘制苏州水体比例与地表温度的二维密度图、昼夜温度范围图。

依赖：numpy、pandas、Pillow。
安装：python -m pip install numpy pandas Pillow
运行：python suzhou_analysis.py Suzhou_2021_grid_zonal_v6.csv --out .
省略 CSV 参数时读取脚本旁的同名数据；省略 --out 时输出到脚本目录。
密度图使用共享的对数样本数色阶；范围图使用组内均值。
"""

import argparse
from pathlib import Path
import numpy as np
import pandas as pd
from PIL import Image, ImageDraw, ImageFont

parser=argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
parser.add_argument('csv', nargs='?', type=Path,
                    default=Path(__file__).resolve().with_name('Suzhou_2021_grid_zonal_v6.csv'))
parser.add_argument('--out', type=Path, default=Path(__file__).resolve().parent,
                    help='输出目录，默认脚本所在目录')
args=parser.parse_args()
out=args.out.resolve()
out.mkdir(parents=True, exist_ok=True)
df=pd.read_csv(args.csv)
cols=['lst_day_c','lst_night_c','delta_lst_c']
required=['water_fraction','eligible']+cols
missing=set(required)-set(df.columns)
if missing:
    raise ValueError(f'CSV缺少必要字段：{sorted(missing)}')
for c in required:
    df[c]=pd.to_numeric(df[c], errors='coerce')
if 'grid_id' in df and df.grid_id.duplicated().any():
    raise ValueError('CSV存在重复的MODIS网格ID')
df=df.loc[df.eligible.eq(1)].dropna(subset=required).copy()
if df.empty or not np.isfinite(df[['water_fraction']+cols].to_numpy()).all():
    raise ValueError('有效样本为空，或含非有限数值')
if not df.water_fraction.between(0,1).all():
    raise ValueError('水体比例必须在0到1之间')
if not np.allclose(df.lst_day_c-df.lst_night_c,df.delta_lst_c,atol=1e-4,rtol=0):
    raise ValueError('昼温减夜温与温差字段不一致')
df['pct']=df.water_fraction*100
S=2
def select_font(candidates):
    for candidate in candidates:
        if Path(candidate).is_file():
            return candidate
    raise FileNotFoundError('未找到中文字体；请修改脚本的字体候选路径')
FONT=select_font(['C:/Windows/Fonts/msyh.ttc','C:/Windows/Fonts/simhei.ttf',
                 '/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc',
                 '/System/Library/Fonts/PingFang.ttc'])
FONT_BOLD=next((f for f in ['C:/Windows/Fonts/msyhbd.ttc',
                 '/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc'] if Path(f).is_file()),FONT)
INK,MUTED,GRID='#25343D','#6A7982','#E8EDF0'
ORANGE,BLUE,TEAL='#BF6C4B','#497CA8','#258B80'
def canvas(title,subtitle):
    global im,draw
    im=Image.new('RGB',(1600*S,760*S),'white')
    draw=ImageDraw.Draw(im,'RGBA')
    text(65,33,title,29,INK,bold=True)
    text(65,86,subtitle,14)
def text(x,y,t,size=14,color=MUTED,anchor='la',bold=False):
    f=FONT_BOLD if bold else FONT
    draw.text((round(x*S),round(y*S)),t,font=ImageFont.truetype(f,round(size*S)),fill=color,anchor=anchor)
def line(points,color,width=1):
    draw.line([(round(x*S),round(y*S)) for x,y in points],fill=color,width=round(width*S))
def rect(box,color):
    draw.rectangle(tuple(round(v*S) for v in box),fill=color)
def dot(x,y,color,r=6):
    draw.ellipse(((x-r)*S,(y-r)*S,(x+r)*S,(y+r)*S),fill=color,outline='white',width=round(1.5*S))
def finish(name,foot1,foot2):
    line([(65,677),(1535,677)],GRID)
    text(65,694,foot1,12)
    text(65,721,foot2,12)
    im.save(out/name,dpi=(240,240))

# One shared frequency scale for cells of equal size: 2.5 percentage points by 0.5 C.
specs=[('白天地表温度',cols[0],(24,44),[25,30,35,40],ORANGE),
       ('夜间地表温度',cols[1],(19,28),[20,22,24,26,28],BLUE),
       ('昼夜地表温差',cols[2],(-1,21),[0,5,10,15,20],TEAL)]
histograms=[]
for title,c,ylim,ticks,color in specs:
    xedges=np.linspace(0,100,41)
    yedges=np.arange(ylim[0],ylim[1]+.001,.5)
    h,_,_=np.histogram2d(df.pct,df[c],bins=[xedges,yedges])
    if int(h.sum())!=len(df):
        raise ValueError(f'{c}存在超出图示温度范围的样本，请先调整specs中的范围')
    histograms.append((h,xedges,yedges))
vmax=max(h.max() for h,_,_ in histograms)
stops=[(0,(228,241,246)),(.35,(152,198,215)),(.7,(64,132,169)),(1,(23,63,96))]
def freq_color(n):
    t=np.log(n)/np.log(max(vmax,2)) if n>=1 else 0
    for (a,ca),(b,cb) in zip(stops[:-1],stops[1:]):
        if a<=t<=b:
            w=(t-a)/(b-a)
            return tuple(round(ca[j]*(1-w)+cb[j]*w) for j in range(3))
    return stops[-1][1]

canvas('用颜色看清水体比例与温度的分布',
       f'苏州 · 2021年6—8月 · {len(df):,}个网格  |  颜色越深，落在该区间内的网格越多')
for i,((title,c,ylim,ticks,color),(h,xe,ye)) in enumerate(zip(specs,histograms)):
    left,width,top,bottom=85+i*500,440,210,546
    text(left,145,title,19,INK,bold=True)
    text(left,182,'温差（°C）' if i==2 else '温度（°C）',12)
    def mx(x):return left+x/100*width
    def my(y):return bottom-(y-ylim[0])/(ylim[1]-ylim[0])*(bottom-top)
    for ix,iy in zip(*np.nonzero(h)):
        rect((mx(xe[ix]),my(ye[iy+1]),mx(xe[ix+1]),my(ye[iy])),freq_color(h[ix,iy]))
    for y in ticks:
        text(left-12,my(y),str(y),12,anchor='rm')
        line([(left-4,my(y)),(left,my(y))],'#B7C2CA')
    line([(left,top),(left,bottom),(left+width,bottom)],'#B7C2CA')
    for x in [0,20,40,60,80,100]:
        line([(mx(x),bottom),(mx(x),bottom+4)],'#B7C2CA')
        text(mx(x),bottom+14,str(x),12,anchor='mt')
    text(left+width/2,591,'永久水体面积比例（%）',14,anchor='mt')
text(600,638,'每格样本数',12,anchor='ra')
cbx,cbw=620,330
for j in range(330):
    n=np.exp(j/329*np.log(max(vmax,2)))
    rect((cbx+j,632,cbx+j+1,644),freq_color(n))
for n in sorted(set([1,3,10,30,100,int(vmax)])):
    if n<=vmax:
        x=cbx+np.log(n)/np.log(max(vmax,2))*cbw
        text(x,651,str(n),10,anchor='mt')
text(980,636,'对数色阶',11)
finish('suzhou_density_heatmap.png',
       '每个色块对应水体比例2.5个百分点 × 温度0.5°C；三个面板使用相同的样本数色阶。空白处无样本。',
       '数据：MODIS Aqua、ESA WorldCover 2021。温差为昼夜两次过境观测之差。')

# Means preserve the exact day - night = difference identity within each group.
groups=np.minimum((df.pct/20).astype(int),4)
summary=[]
for j in range(5):
    part=df.loc[groups.eq(j)]
    if part.empty:
        raise ValueError(f'水体比例{j*20}—{(j+1)*20}%分组无有效样本')
    means=part[cols].mean()
    assert abs(means[cols[0]]-means[cols[1]]-means[cols[2]])<1e-9
    summary.append((len(part),*means.to_list()))
assert sum(s[0] for s in summary)==len(df)
canvas('从少水到多水，昼夜温度差距逐渐收窄',
       f'苏州 · 2021年6—8月 · {len(df):,}个网格  |  每20个百分点分组，比较昼夜温度均值')
text(67,151,'永久水体比例',15,INK,bold=True)
dot(1224,160,BLUE,5)
text(1239,151,'夜间',14,BLUE)
dot(1351,160,ORANGE,5)
text(1366,151,'白天',14,ORANGE)
left,right,top,bottom=280,1490,207,560
def tx(t):return left+(t-20)/18*(right-left)
for t in [20,22,24,26,28,30,32,34,36,38]:
    x=tx(t)
    line([(x,top),(x,bottom)],GRID)
    text(x,bottom+16,str(t),12,anchor='mt')
for j,(n,day,night,delta) in enumerate(summary):
    y=242+j*65
    text(67,y-10,f'{20*j}–{20*(j+1)}%',19,INK,bold=True)
    text(67,y+19,f'n = {n:,}',11)
    line([(tx(night),y),(tx(day),y)],'#B5C9D2',4)
    dot(tx(night),y,BLUE,7)
    dot(tx(day),y,ORANGE,7)
    text(tx(night)-16,y,f'{night:.1f}°',15,BLUE,anchor='rm')
    text(tx(day)+16,y,f'{day:.1f}°',15,ORANGE,anchor='lm')
    mid=(tx(night)+tx(day))/2
    # Label is placed above the connector, without obscuring short ranges.
    text(mid,y-18,f'温差 {delta:.1f}°C',13,TEAL,anchor='mb',bold=True)
line([(left,bottom),(right,bottom)],'#B7C2CA')
text((left+right)/2,613,'地表温度（°C）',15,anchor='mt')
finish('suzhou_day_night_ranges.png',
       '圆点为组内昼、夜地表温度均值；连接线长度即组内平均昼夜温差。分组左闭右开，最后一组含100%。',
       '数据：MODIS Aqua、ESA WorldCover 2021。温差为两次过境观测之差；分组结果表示关联。')
print(f'有效样本：{len(df):,}；密度图单格样本数最大值：{int(vmax)}')
print('分组统计（样本量、白天均温、夜间均温、平均温差）：',summary)
print('已保存：',out/'suzhou_density_heatmap.png')
print('已保存：',out/'suzhou_day_night_ranges.png')
