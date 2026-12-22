from docx import Document
from docx.shared import Inches,Pt,RGBColor
from docx.enum.text import WD_ALIGN_PARAGRAPH as A,WD_TAB_ALIGNMENT
from docx.enum.table import WD_TABLE_ALIGNMENT,WD_CELL_VERTICAL_ALIGNMENT
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.opc.constants import RELATIONSHIP_TYPE as RT
from pathlib import Path
from io import BytesIO
import zipfile
d=Document()
s=d.sections[0]
s.page_width=Inches(8.5); s.page_height=Inches(11)
s.left_margin=s.right_margin=s.top_margin=s.bottom_margin=Inches(1)
s.header_distance=Inches(.49);s.footer_distance=Inches(.52)
teal="08675F";gray="496071"; ink="182D3C"
def el(k,**attrs):
    e=OxmlElement('w:'+k)
    for x,y in attrs.items(): e.set(qn("w:"+x),str(y))
    return e
def fnt(o,sz,b=False,c=ink,ea='微软雅黑'):
    o.font.name='Times New Roman'
    o.font.size=Pt(sz);o.font.bold=b;o.font.color.rgb=RGBColor.from_string(c)
    f=o._element.get_or_add_rPr().rFonts
    for k in list(f.attrib):
        if 'theme' in k.lower(): del f.attrib[k]
    f.set(qn("w:eastAsia"),ea)
def fmt(p,bef=0,aft=5,line=18):
    pf=p.paragraph_format
    pf.space_before=Pt(bef);pf.space_after=Pt(aft);pf.line_spacing=Pt(line)
    pf.widow_control=True
    pp=p._p.get_or_add_pPr()
    pp.append(el('snapToGrid',val=0))
    return p
for name,sz,b,c in [('Normal',12,False,ink),('Title',19,True,'000000'),('Heading 1',17,True,'000000'),('Heading 2',13,True,'000000'),('Caption',9.5,False,gray)]:
    st=d.styles[name];fnt(st,sz,b,c)
    st.font.italic=False
    st.paragraph_format.line_spacing=1.1
    pp=st._element.get_or_add_pPr()
    for rule in pp.findall(qn('w:pBdr')):pp.remove(rule)
def tx(p,txt,sz=12,b=False,c=ink):
    r=p.add_run(txt);fnt(r,sz,b,c);return r
def link(p,txt,url):
    a=OxmlElement('w:hyperlink');a.set(qn('r:id'),p.part.relate_to(url,RT.HYPERLINK,is_external=True))
    r=tx(p,txt,10,False,teal);r.underline=True
    a.append(r._r);p._p.append(a)
def para(t,lead='',sz=11.5,bef=0,aft=5,line=18):
    p=fmt(d.add_paragraph(),bef,aft,line)
    if lead:tx(p,lead+'　',sz,True,teal)
    tx(p,t,sz)
    return p
def note(t,bef=3):
    p=fmt(d.add_paragraph(),bef,3,14.5)
    tx(p,t,10,False,gray);return p
def hd(t,new=False):
    p=fmt(d.add_paragraph(style='Heading 1' if new else 'Title'),0,7,27)
    if new:p.paragraph_format.page_break_before=True
    tx(p,t,17 if new else 19,True,'000000')
def sub(t):
    p=fmt(d.add_paragraph(style='Heading 2'),8,4,20)
    tx(p,t,13,True,'000000')
def pic(num,w,t):
    p=fmt(d.add_paragraph(),4,2,1);p.paragraph_format.line_spacing=1.0
    p.alignment=A.CENTER;p.paragraph_format.keep_with_next=True
    sh=p.add_run().add_picture(str(Path(__file__).resolve().parents[1]/'图件'/(num+'.png')),width=Inches(w))
    sh._inline.docPr.set('descr',t)
    p=fmt(d.add_paragraph(style='Caption'),0,4,14)
    p.alignment=A.CENTER;tx(p,t,9.5,False,gray)
def tbl(rows,ws,nums=(),size=10.5,pad=80):
    tb=d.add_table(rows=0,cols=len(ws));tb.autofit=False;tb.alignment=WD_TABLE_ALIGNMENT.CENTER
    assert abs(sum(ws)-6.5)<.001
    for c,w in zip(tb.columns,ws):c.width=Inches(w)
    prop=tb._tbl.tblPr
    br=el('tblBorders')
    for k in ['top','bottom','left','right','insideH','insideV']:br.append(el(k,val='single',sz='4',color='D6DFE2'))
    prop.append(br);mar=el('tblCellMar')
    for k,v in [('top',pad),('bottom',pad),('left',100),('right',100)]:mar.append(el(k,w=v,type='dxa'))
    prop.append(mar)
    for i,row in enumerate(rows):
        rw=tb.add_row()
        rp=rw._tr.get_or_add_trPr();rp.append(el('cantSplit'))
        if i==0:rp.append(el('tblHeader'))
        for j,(v,c,w) in enumerate(zip(row,rw.cells,ws)):
            c.width=Inches(w);c.vertical_alignment=WD_CELL_VERTICAL_ALIGNMENT.TOP
            c._tc.get_or_add_tcPr().append(el('shd',fill='DCECEB' if i==0 else ('FFFFFF' if i%2 else 'F4F8F8')))
            p=fmt(c.paragraphs[0],0,0,size+4.5)
            if j in nums:p.alignment=A.RIGHT
            if i==0:p.paragraph_format.keep_with_next=True
            tx(p,v,size,i==0 or j==0,teal if i==0 else ink)
    return tb
def band(p,txt,txt2,pg=False):
    p.style=d.styles['Normal'];fmt(p,0,0,14)
    p.paragraph_format.tab_stops.add_tab_stop(Inches(6.49),WD_TAB_ALIGNMENT.RIGHT)
    tx(p,txt,9.5,True,teal);tx(p,'\t'+txt2,9.5,False,gray)
    if pg:
        x=el('fldSimple',instr=' PAGE ');p._p.append(x)
band(s.header.paragraphs[0],'空间分析　／　课程大作业','苏州环古城河　　实证研究')
band(s.footer.paragraphs[0],'一河之隔有多远？','步行绕行与跨河可达性　　  ',True)
d.core_properties.title='一河之隔有多远？——苏州环古城河步行绕行与跨河可达性研究'
d.core_properties.author='空间分析课程项目'

hd('一河之隔有多远？')
p=fmt(d.add_paragraph(),0,8,21);tx(p,'苏州环古城河东段步行绕行与跨河可达性研究',14,True,teal)
para('在相门桥以南约 525 米的位置，河两岸两个地点直线相距 205 米。沿公开路网从一侧走到另一侧，模型给出的最短路线却长达 1,679 米。这个差距是局部现象，还是沿河普遍存在的问题？')
pic('范围',4.95,'图 1　左图为苏州环古城河，右图橙色和绿色分别标示苏大段与二郎巷段。')
sub('26 组跨河路线的主要发现')
para('相对直线，最短路多走的距离中位数为 950 米。扣除附近同岸路线的绕行后，跨河点对仍有 21 组多走，配对差值中位数为 386 米。')
para('五个模拟位置中，A2 的平均节省量最大，每组少走 311 米。改善集中在 10 组路线，另 16 组没有变化。该排序仅衡量样本内的步行路程。')
para('26 条路线中 23 条经过服务路。实际出入口和开放时段尚未现场核查。本文报告路网模型结果，不能据此估计居民每天的实际通勤负担。',lead='解释范围')
p=note('地图数据　');link(p,'© OpenStreetMap 贡献者','https://www.openstreetmap.org/copyright');tx(p,'，采用 ',10);link(p,'Geofabrik 江苏省摘录','https://download.geofabrik.de/asia/china/jiangsu.html');tx(p,'（2026 年 12 月 13 日）。河段划分参考',10);link(p,'苏州市体育局步道分段说明','https://tiyuju.suzhou.gov.cn/szsports/zhzx/201512/a014272c130a416d9901fdfc149fa7e2.shtml');tx(p,'。',10)
hd('一、沿河选取相互可比的起终点',True)
para('研究沿外城河中心线从相门桥到竹辉桥，共 1,849 米。将原始经纬度投影到 UTM 51N，按长度计算网络路径。道路只在共享节点处连接，桥上与桥下的交叉不自动视作平交。基准模型把未明确禁止步行的服务路及部分道路中心线视为步行通道。')
pic('采样',4.6,'图 2　左图表示断面与端点。右图绿色为有效断面，橙色缺少落点，紫色小点为穿水异常。')
sub('37 个断面中有 26 个通过筛选')
para('从里程 25 米处起每隔 50 米取样，按前后 25 米的中心线方向作垂线。距水边向陆地 50 米设目标点，在同岸 50 米内寻找道路节点。道路已细分至每段不超过 10 米。无落点的 7 处及穿水异常的 4 处单列，其他点对的直线距离均在 80 至 400 米内。')
para('每个有效断面在两岸各匹配一组同岸路线。直线长度误差限 10%，中点相距不超过 500 米，方向夹角不超过 45°。匹配兼顾周边 250 米内的路口数量，同岸路线不允许经过主河道。',lead='同岸对照')
note('方法细节　配对时允许复用符合条件的路线。52 次匹配涉及 38 组不同的同岸点对。各断面也可能共用过河通道，结果以描述统计为主。')
hd('二、多走的距离有多少与跨河有关？',True)
para('记直线距离为 d，最短步行距离为 L，绕行系数为 L / d，多走距离为 E = L − d。将跨河的 E 减去两岸对照 E 的均值，得到配对差值 ΔE。负值表示同岸对照更绕。')
pic('沿河剖面',6.15,'图 3　沿河多走距离与配对差值。断线处没有合格样本，未作插值。')
tbl([['河段','有效断面','多走距离中位数','ΔE 中位数'],['苏大段','20 / 25','824 米','351 米'],['二郎巷段','6 / 12','998 米','957 米'],['全部样本','26 / 37','950 米','386 米']],[1.4,1.32,2.08,1.7],nums=(1,2,3),pad=84)
sub('相距约 205 米，最短路却选择不同的桥')
para('里程 525 米处的点对沿相门桥绕行，最短路长 1,679 米。南移 50 米，另一组端点距离仍约 205 米，模型改走葑门桥，路程为 1,609 米。两岸步道与桥头的衔接方式会影响路线选择。')
para('第一组跨河多走 1,474 米，两组同岸对照分别多走约 214 米和 1,063 米。减去对照均值后，差值为 835 米。26 组中有 5 组差值为负，说明部分同岸街巷也会产生较大的绕行。')
note('二郎巷段有一半断面未纳入。围墙、单位出入口以及道路标注遗漏均可能影响结果，配对差异不能完全归因于河流。')
hd('三、增设一条连接，哪些路线受益？',True)
para('以相门桥、东吴桥、葑门桥、竹辉桥为参照，从北向南分为 A、B、C 三个区间。每个区间取 1/4、1/2、3/4 位置，在距水边向陆 20 米处的 50 米范围内搜索落点。9 处中有 5 处可接入。每轮只加入一条连接，长度取两端直线距离的 1.2 倍。')
pic('增桥',4.65,'图 4　开场案例中，橙色路线经相门桥，绿色路线使用 A2 模拟连接后缩短至 498 米。')
tbl([['方案','沿河里程','平均节省','至少节省 100 米','单组最大节省'],['A2','489 米','311 米','10 组','1,181 米'],['A3','733 米','177 米','10 组','751 米'],['C3','1,700 米','158 米','5 组','855 米'],['A1、B3','244、1,182 米','均为 0 米','均为 0 组','均为 0 米']],[1.0,1.38,1.1,1.57,1.45],nums=(1,2,3,4),pad=68)
para('A2 的受益点对集中在里程 225 至 675 米。均值包含全部 26 组，对无变化者计零。A1 与 B3 对固定样本没有改善，其他出行需求仍有待核实。',bef=7)
note('模型复核　用两端最短路与模拟边长计算节省量，再向图中直接加入该边重算。5 个方案共 130 条路径的计算结果一致。')
hd('四、哪些结果随路网假设改变？',True)
sub('抽样位置与模拟长度')
tbl([['间距','起始里程','样本量','A2 平均节省','前两名'],['50 米','25 米','26','311 米','A2、A3'],['50 米','0 米','24','326 米','A2、A3'],['100 米','50 米','13','314 米','A2、A3'],['100 米','25 米','13','306 米','A2、C3'],['150 米','75 米','8','363 米','A2、A3']],[1.08,1.25,1.0,1.72,1.45],nums=(1,2,3),pad=88)
para('五种采样设置中 A2 均列第一。固定原 26 组，将模拟连接长度从直线距离的 1 倍调到 1.5 倍，A2 的平均节省由 324 米降至 292 米。上述变化描述模型对参数的反应。',bef=8)
sub('服务路权限对结果影响最大')
para('路网向外保留范围从 3 公里缩到 1.5 公里，26 组距离均未改变。去掉东吴桥的道路记录，结果也未改变。这仅说明在所用图上存在等长或更短的其他路径。')
para('去掉没有明确步行许可的服务路后，原样本只有 3 组仍连通。部分端点就位于这类道路，删路后自然无法从原位置出发，不能据此判定居民无法过河。',lead='固定起终点')
para('在较严格的路网上重新选点，可用样本降至 18 组，E 中位数为 1,397 米。A2 仍在余下 4 个候选位置中排名第一。端点和样本组成同时变化，不能把两次中位数之差解释成封路造成的额外路程。',lead='重新选点')
sub('优先复核的地点')
para('先核实相门桥人行入口与西岸服务路能否连续步行，再实走东吴桥两端和二郎巷段的缺样位置。若要讨论实际建桥，还需补充人流、用地、历史风貌、通航和工程条件。')
p=note('数据与方法　附带项目保存了断面、同岸匹配、情景明细、GIS 图层与原始数据。最短路计算参见 ');link(p,'NetworkX 文档','https://networkx.org/documentation/stable/reference/algorithms/shortest_paths.html');tx(p,'，步行权限参见 ',10);link(p,'OSM 字段说明','https://wiki.openstreetmap.org/wiki/Key:foot');tx(p,'。',10)
d.save(Path(__file__).resolve().parents[1]/'一河之隔有多远_实证报告.docx')

