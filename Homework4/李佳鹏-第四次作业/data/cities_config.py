"""CityDNA 的 40 个固定研究窗口。经纬度均按 WGS84（经度、纬度）保存。

旧样本保留原型 SAMPLES 的中心与起始检索期。其余中心于 2026-12-19 查自
Mapcarta 公开地标页，每行末的编号与 source 可复查。数据来自 © OpenStreetMap
contributors、Wikidata 等，见各地标页及 https://www.openstreetmap.org/copyright 。
坐标保留来源的小数精度，不代表测量精度。anchor 为实际中心，poi 为拟查询
的实景地标，两者可能不同。group 仅表示抽样分组，与统计聚类结果独立。
"""

from collections import Counter, defaultdict
from math import isfinite
import re


def utm_epsg(lon: float) -> int:
    return 32600 + int((lon + 180) / 6) + 1


PAIRS = {
    "苏州": ("suzhou_gusu", "suzhou_sip"),
    "西安": ("xian_wall", "xian_gaoxin"),
    "北京": ("beijing_hutong", "beijing_guomao"),
    "上海": ("shanghai_yuyuan", "shanghai_ljz"),
}
SENSITIVITY_IDS = ("suzhou_gusu", "xian_wall", "chongqing_yz",
                   "shanghai_ljz", "qingdao_old", "tekesi_bagua")
LEGACY_IDS = frozenset((*SENSITIVITY_IDS, "suzhou_sip", "beijing_hutong"))
GROUPS = ("同城古今双面", "礼制/规划正交棋盘系", "放射/环形/奇观拓扑系",
          "江南/江湖水网系", "山海/河谷/自由曲街系")


def _window(sid, group, city, district, lon, lat, aliases, poi, fact, ref=None, anchor=None):
    if sid in LEGACY_IDS:
        if ref is not None:
            raise ValueError(sid)
        source = f"citydna_demo/build_citydna_demo.py#SAMPLES/{sid}"
        anchor = "原型固定窗口中心"
    else:
        if not ref or not re.fullmatch(r"(?:zh/)?[WN]?\d+", ref):
            raise ValueError(f"缺失中心来源 {sid}")
        source = f"https://mapcarta.com/{ref}"
    start = {"chongqing_yz": "2024-05-01", "tekesi_bagua": "2025-05-01"}.get(sid, "2025-04-01")
    end = "2025-09-30" if sid in PAIRS["苏州"] else "2025-10-31"
    terms = [district, city + district, *aliases.split()]
    # 同城组的城市裸名由判题端统一追问，永不指向某个片区。
    if city not in PAIRS:
        terms.extend((city, city + ("县" if city == "特克斯" else "市")))
    return dict(id=sid, group=GROUPS[group], city=city, district=district,
                name=f"{city} · {district}", lon=lon, lat=lat, epsg=utm_epsg(lon),
                aliases=list(dict.fromkeys(terms)), poi=poi, fact=fact,
                anchor=anchor or poi, source=source, date_window=f"{start}/{end}")


CITIES = [
    _window("suzhou_gusu", 0, "苏州", "姑苏古城", 120.6265, 31.3095,
            "姑苏 姑苏区 苏州古城 苏州老城 平江路", "平江路历史街区",
            "沿平江路观察河道和街巷，能看到水陆两套通道相伴延伸。"),
    _window("suzhou_sip", 0, "苏州", "工业园区", 120.6780, 31.3180,
            "苏州工业园区 苏州园区 园区 金鸡湖 东方之门 SIP", "东方之门",
            "金鸡湖西岸是观察现代宽街区与滨水空间如何衔接的好位置。"),
    _window("xian_wall", 0, "西安", "明城墙内", 108.9402, 34.2655,
            "明城墙 西安城墙 西安古城 西安老城 钟楼 西安钟楼 城墙内", "西安钟楼",
            "钟楼是东西南北四条大街的交汇点，可在路网图里寻找这组十字轴线。"),
    _window("xian_gaoxin", 0, "西安", "高新CBD", 108.87602, 34.19650,
            "高新 高新区 西安高新区 西安高新 锦业路 绿地中心", "西安绿地中心",
            "把锦业路一带的街区尺度与城墙内比较，可以区分道路朝向和街区大小。",
            "W986974316", "西安绿地中心一号楼"),
    _window("beijing_hutong", 0, "北京", "故宫中轴线", 116.3972, 39.9182,
            "故宫 紫禁城 北京故宫 中轴线 北京中轴线 北京老城", "故宫博物院",
            "筒子河环绕紫禁城，在水系图中寻找转角接近直角的封闭轮廓。"),
    _window("beijing_guomao", 0, "北京", "国贸CBD", 116.45355, 39.90977,
            "国贸 北京国贸 北京CBD 国贸桥 中国国际贸易中心", "中国国际贸易中心",
            "东三环与建国门外大街在国贸附近交会，立交匝道会在路网中留下弧线。",
            "W233523264"),
    _window("shanghai_yuyuan", 0, "上海", "老城厢豫园", 121.48775, 31.22892,
            "老城厢 豫园 上海豫园 城隍庙 上海老城 上海老城厢", "豫园",
            "人民路和中华路勾勒出老城厢的轮廓。这个窗口与陆家嘴样本有部分重叠。",
            "W40036584"),
    _window("shanghai_ljz", 0, "上海", "陆家嘴外滩", 121.4980, 31.2397,
            "陆家嘴 上海陆家嘴 外滩 上海外滩 东方明珠", "东方明珠广播电视塔",
            "沿黄浦江转弯处观察两岸街区，不同路网方向在同一张切片中相遇。"),

    _window("taiyuan_yingze", 1, "太原", "迎泽老城", 112.55531, 37.85343,
            "迎泽 迎泽公园 龙城", "迎泽公园",
            "迎泽公园的水面和树冠为辨认老城连续建成区提供了参照。", "W182057470"),
    _window("jinan_quancheng", 1, "济南", "泉城广场", 117.01603, 36.66098,
            "泉城 趵突泉 济南泉城", "泉城广场",
            "广场邻近护城河与趵突泉，可沿水系追踪泉城老城区的边界。", "zh/W591478174"),
    _window("zhengzhou_erqi", 1, "郑州", "二七广场", 113.66040, 34.75333,
            "二七 二七塔 二七纪念塔", "二七纪念塔",
            "二七广场靠近铁路枢纽，铁路走廊在真彩影像与车行路网中呈现方式不同。",
            "W730973930"),
    _window("changchun_renmin", 1, "长春", "人民广场", 125.31812, 43.88551,
            "长春人民广场 北国春城", "长春人民广场",
            "注意人民大街与人民广场环路的衔接，局部放射路口可以嵌入较大的方格网。",
            "zh/N6520150650", "人民广场站"),
    _window("hohhot_dazhao", 1, "呼和浩特", "大召", 111.64702, 40.79873,
            "呼市 呼和浩特大召 大召寺 青城", "大召寺",
            "大召与塞上老街相邻，步行街巷在车行路网中可能只留下部分痕迹。",
            "W351281717"),
    _window("luoyang_shizi", 1, "洛阳", "老城十字街", 112.47699, 34.68383,
            "洛阳老城 洛阳十字街 十字街 丽景门", "洛阳老城十字街",
            "从鼓楼沿老城街道向西寻找十字街，可比较传统街巷与外围干路的间距。",
            "W980574996", "洛阳老城鼓楼"),
    _window("kaifeng_gulou", 1, "开封", "鼓楼", 114.34726, 34.79809,
            "汴梁 汴京 开封鼓楼", "开封鼓楼",
            "鼓楼附近的街巷和老城湖泊同处一个窗口，水面会打断部分街道的延伸。", "W1321406536"),

    _window("tekesi_bagua", 2, "特克斯", "八卦城", 81.8403, 43.2149,
            "特克斯八卦城 特克斯县八卦城 伊犁八卦城", "特克斯八卦城",
            "放射道路和多层环路组合出八卦城的形态，多种道路朝向也可以来自规则规划。"),
    _window("harbin_sophia", 2, "哈尔滨", "中央大街/索菲亚", 126.62129, 45.76819,
            "冰城 哈尔滨中央大街 中央大街 索菲亚教堂", "圣索菲亚教堂",
            "从索菲亚教堂向中央大街和松花江方向观察，可对比街道与江岸的夹角。",
            "W338425563"),
    _window("dalian_zhongshan", 2, "大连", "中山广场", 121.63883, 38.92077,
            "大连中山广场 滨城", "大连中山广场",
            "多条街道汇向圆形中山广场，路网图能直接显示它们的放射关系。", "W219328608"),
    _window("chengdu_tianfu", 2, "成都", "天府广场", 104.06329, 30.65979,
            "蓉城 锦城 芙蓉城", "天府广场",
            "天府广场周围的城市轴线与外围环路属于不同尺度，局部窗口只展示其中一部分。",
            "37329778"),
    _window("tianjin_wudadao", 2, "天津", "五大道/海河", 117.19867, 39.11122,
            "五大道 津门 津城 天津五大道", "民园广场",
            "民园广场周边可见斜向街道。两组道路即使偏离正南北，也可能彼此正交。",
            "zh/W1352895262"),

    _window("hangzhou_hubin", 3, "杭州", "西湖湖滨", 120.16593, 30.25792,
            "西湖 杭州西湖 湖滨 湖滨步行街", "湖滨步行街",
            "在西湖东岸，大片连续湖面与密集街区相邻，平移窗口就可能改变水体占比。",
            "N5289271244", "湖滨街道"),
    _window("shaoxing_luxun", 3, "绍兴", "鲁迅故里", 120.58185, 29.99481,
            "鲁迅故居 越城 三味书屋", "鲁迅故里",
            "绍兴老城的窄河道容易与两侧建筑混合在同一像元里，水系图可能出现间断。",
            "N10561425888", "绍兴鲁迅纪念馆"),
    _window("nanjing_fuzimiao", 3, "南京", "夫子庙秦淮河", 118.78397, 32.02239,
            "夫子庙 秦淮河 金陵 南京夫子庙", "南京夫子庙",
            "在夫子庙附近可以沿秦淮河寻找河湾，再对照桥梁把哪些街区连在了一起。",
            "W371535526", "夫子庙大成殿"),
    _window("wuhan_jianghan", 3, "武汉", "两江三镇(江汉路)", 114.28603, 30.58272,
            "江汉路 汉口 武汉三镇 武汉江汉路", "江汉路步行街",
            "窗口以汉口江汉路为中心，仅覆盖三镇的一部分。沿江道路可帮助辨认长江岸线。",
            "N4054001770", "江汉路站"),
    _window("changsha_wuyi", 3, "长沙", "五一广场湘江", 112.97175, 28.19995,
            "五一广场 星城 橘子洲 长沙五一广场", "长沙五一广场",
            "从五一广场向西寻找湘江，观察橘子洲如何把水面分隔成两条水道。",
            "W268748336"),
    _window("nanchang_tengwang", 3, "南昌", "滕王阁赣江", 115.87518, 28.68443,
            "滕王阁 洪城 赣江", "滕王阁",
            "滕王阁临赣江而建，宽阔江面与老城小尺度水体会共同影响水系形状指数。",
            "W482592826"),
    _window("yangzhou_dongguan", 3, "扬州", "东关街运河", 119.44770, 32.39985,
            "东关街 东关古渡 广陵", "东关古渡",
            "东关街通向古运河渡口，比较沿河道路和通向渡口的街巷各自的方向。",
            "N2430289602"),
    _window("wuxi_nanchang", 3, "无锡", "南长街古运河", 120.30878, 31.56183,
            "南长街 清名桥 锡城", "无锡南长街",
            "南长街沿古运河展开，水系和街道在相邻地段可能呈现相似的弯曲轨迹。",
            "N12710530201", "南长街夜景观景点"),

    _window("chongqing_yz", 4, "重庆", "渝中半岛", 106.5665, 29.5585,
            "山城 渝中 解放碑 洪崖洞 重庆渝中", "解放碑",
            "长江和嘉陵江围出渝中半岛。把河岸与地形晕渲叠看，可以辨认山脊和岸坡。"),
    _window("qingdao_old", 4, "青岛", "栈桥老城", 120.3240, 36.0660,
            "青岛栈桥 栈桥 青岛老城 岛城", "青岛栈桥",
            "从栈桥附近的曲折海岸向内陆观察，滨海街道和山坡道路受不同地形约束。"),
    _window("xiamen_lujiang", 4, "厦门", "鹭江鼓浪屿", 118.06821, 24.45737,
            "鹭岛 鼓浪屿 鹭江 厦门鼓浪屿", "鹭江道",
            "鹭江隔开厦门岛与鼓浪屿，鼓浪屿的步行巷道在车行路网图中容易被低估。",
            "W732161916", "厦门轮渡码头"),
    _window("fuzhou_sanfang", 4, "福州", "三坊七巷", 119.29160, 26.08559,
            "三坊七巷 榕城 南后街", "三坊七巷",
            "南后街串联坊巷，窄巷常被两侧屋顶和树冠遮挡，可以用路网辅助判读。",
            "36863584"),
    _window("guangzhou_yuexiu", 4, "广州", "越秀老城", 113.25885, 23.12810,
            "羊城 穗城 越秀 北京路 广州越秀", "广州北京路步行街",
            "公园前一带连接老城商业街与主要干道，向南可寻找珠江北岸。",
            "W511132894", "公园前站"),
    _window("shenzhen_futian", 4, "深圳", "福田中心", 114.05586, 22.54443,
            "鹏城 福田 深圳福田 市民中心", "深圳市民中心",
            "从市民中心向莲花山方向观察，绿色开放空间与主干道共同组织城市中轴。",
            "N9062016302", "市民中心站"),
    _window("lanzhou_zhongshan", 4, "兰州", "中山桥黄河谷", 103.80974, 36.07040,
            "中山桥 黄河铁桥 兰州中山桥 金城", "兰州中山桥",
            "黄河与山体限定了兰州河谷中的建设空间，比较沿河干道和跨河桥梁的方向。",
            "W409963603", "中山桥北岸白塔山公园"),
    _window("guiyang_jiaxiu", 4, "贵阳", "甲秀楼", 106.71593, 26.57494,
            "林城 南明河 贵阳甲秀楼", "甲秀楼",
            "甲秀楼位于南明河上，沿河湾观察道路如何在水道和坡地之间穿行。",
            "W1058249912"),
    _window("kunming_cuihu", 4, "昆明", "翠湖老城", 102.70258, 25.05147,
            "春城 翠湖 昆明翠湖 翠湖公园", "翠湖公园",
            "翠湖的堤岸和小岛增加了水陆交界线，窄堤能否被识别取决于影像分辨率。",
            "W24044964"),
    _window("guilin_liangjiang", 4, "桂林", "两江四湖", 110.29043, 25.27441,
            "日月双塔 象鼻山 桂林两江四湖", "日月双塔",
            "从杉湖出发比对城内湖泊与漓江，再从地形晕渲寻找散布的山峰。", "W674587990", "杉湖日塔"),
    _window("lhasa_barkhor", 4, "拉萨", "八廓街", 91.13200, 29.65306,
            "八角街 大昭寺 拉萨八廓街 日光城", "大昭寺",
            "八廓街围绕大昭寺展开。高海拔描述地面高度，坡度描述局地高差的变化。",
            "25440116"),
    _window("lijiang_dayan", 4, "丽江", "大研古城", 100.23571, 26.87389,
            "丽江古城 大研 大研镇 四方街", "丽江古城",
            "古城中的水渠和步行巷道尺度很小，卫星像元与车行路网都可能漏掉它们。",
            "W995072106", "丽江古城"),
]

BY_ID = {item["id"]: item for item in CITIES}


def validate():
    from pyproj import Geod, Transformer

    assert len(CITIES) == len(BY_ID) == 40
    counts = Counter(c["city"] for c in CITIES)
    assert len(counts) == 36 and {k for k, n in counts.items() if n > 1} == set(PAIRS)
    assert Counter(c["group"] for c in CITIES) == dict(zip(GROUPS, (8, 7, 5, 8, 12)))
    assert len(set(SENSITIVITY_IDS)) == 6 and LEGACY_IDS <= BY_ID.keys()
    aliases = defaultdict(set)
    geod = Geod(ellps="WGS84")
    for c in CITIES:
        assert re.fullmatch("[a-z]+_[a-z]+", c["id"])
        x, y = c["lon"], c["lat"]
        assert 73 < x < 136 and 18 < y < 54 and c["fact"] and c["poi"]
        assert c["epsg"] == utm_epsg(x)
        tr = Transformer.from_crs(4326, c["epsg"], always_xy=True)
        east, north = tr.transform(x, y)
        assert isfinite(east) and isfinite(north)
        xx, yy = tr.transform(east, north, direction="INVERSE")
        assert geod.inv(x, y, xx, yy)[2] < 0.01
        for term in c["aliases"]:
            aliases[term.casefold()].add(c["id"])
    assert all(len(ids) == 1 for ids in aliases.values())
    for city, ids in PAIRS.items():
        assert tuple(c["id"] for c in CITIES if c["city"] == city) == ids
        assert city not in aliases and city + "市" not in aliases
        a, b = (BY_ID[i] for i in ids)
        assert a["epsg"] == b["epsg"]
        tr = Transformer.from_crs(4326, a["epsg"], always_xy=True)
        ax, ay = tr.transform(a["lon"], a["lat"])
        bx, by = tr.transform(b["lon"], b["lat"])
        overlap = max(0, 3600-abs(ax-bx))*max(0, 3600-abs(ay-by))/3600**2
        dist = geod.inv(a["lon"], a["lat"], b["lon"], b["lat"])[2]
        assert dist > 0
        print(f"{city} 中心间距 {dist/1000:.2f} km，3.6 km 方窗重叠 {overlap:.1%}")
    print(f"PASS: {len(CITIES)} 窗口 / {len(counts)} 城 / {len(aliases)} 条唯一别名 / "
          f"{len(LEGACY_IDS)} 原型 / {len(SENSITIVITY_IDS)} MAUP 样本")
    print("UTM:", dict(sorted(Counter(c["epsg"] for c in CITIES).items())))


if __name__ == "__main__":
    validate()
