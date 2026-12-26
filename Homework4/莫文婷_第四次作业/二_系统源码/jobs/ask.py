"""Local Chinese questions. Rule order breaks ties between equal hit counts."""
import re
import unicodedata
from math import fsum

from db.conn import DS
from jobs import catalog, deploy, scan

CELL = r"(?<![0-9a-f])([0-9a-f]{15})(?![0-9a-f])"
DISTRICT = r"(?:警区|district)\s*(\d+)"
RULES = {
    "cell_risk": (CELL,),
    "district": (DISTRICT,),
    "deploy": ("布防", "驻点", "怎么摆", "部署", "单位", "警力"),
    "model": ("模型", "上线", "版本", "pai", "准确", "回测"),
    "quality": ("数据质量", "质量", "滞后", "新鲜", "更新到", "截止", "重复率", "可疑率"),
    "alerts": ("待处置", "工单", "预警", "逾期", "多少单", "签收"),
    "scan": ("热点", "异常", "升温", "扫描", "新兴", "聚集簇"),
    "top_risk": ("最危险", "高风险", "风险最高", "哪些格子", "风险排名", "风险前", "风险排行"),
    "help": ("能做什么", "帮助", "怎么用", "你是谁", "可以问", "会什么"),
}
EXAMPLES = ["当前风险最高的格子有哪些？", "数据质量怎么样？", "有多少待处置工单？", "最新扫描发现了哪些热点？"]


def _number(q, pattern, default):
    match = re.search(pattern, q)
    return int(match[1]) if match else default


def _risk_row(row):
    return {key: row[key] for key in ("rank", "cell", "district", "score", "lower", "upper", "shift_start")}


def _prediction(row):
    return (f"{row['cell']} 预测 {row['score']:.2f} 起，"
            f"80% 区间 [{row['lower']:.2f}, {row['upper']:.2f}]。")


def answer(db, question):
    from api.app import risk, cell_detail, kpi

    if len(question) > 300:
        raise ValueError("问题太长")
    q = unicodedata.normalize("NFKC", question).lower()
    q = re.sub(r"[\s，。！？、,!?;:：.（）()“”]+", " ", q).strip()
    if len(q) < 2:
        raise ValueError("问题太短")
    scores = {name: sum(bool(re.search(word, q)) for word in words)
              for name, words in RULES.items()}
    intent = max(scores, key=scores.get) if any(scores.values()) else "unknown"
    suggestions = [s for s in EXAMPLES if not any(re.search(w, s) for w in RULES.get(intent, ()))]
    data, sources = [], []
    if intent in ("help", "unknown"):
        prefix = "我暂时只会回答这几类问题" if intent == "unknown" else "我能查询本机数据库"
        count = db.execute("SELECT count(*) FROM grid_cells WHERE ds=?", (DS,)).fetchone()[0]
        text = (f"{prefix}：风险排名、单格风险、警区汇总、布防、热点扫描、数据质量、工单和模型。"
                f"当前格网共 {count} 个格子。")
        sources = ["grid_cells"]
    elif intent == "top_risk":
        n = _number(q, r"前\s*(\d+)", _number(q, r"(\d+)\s*(?:个|名)", 5))
        if n < 1:
            raise ValueError("格子数应大于零")
        data = [_risk_row(r) for r in risk(db, {"limit": n})]
        sources = ["shift_risk", "grid_cells"]
        if data:
            first = data[0]
            at = first["shift_start"][:16].replace("T", " ")
            text = f"当前班次（{at}）风险排名前 {len(data)} 的格子见下表。排名第一的格子 " + _prediction(first)
            suggestions.insert(0, f"{first['cell']} 的风险如何？")
        else:
            text = f"当前班次查到 {len(data)} 条预测。"
    elif intent == "cell_risk":
        cell = re.search(CELL, q)[1]
        sources = ["grid_cells"]
        try:
            detail = cell_detail(db, cell, {})
        except KeyError:
            text = f"库中没有这个格子（{cell}）。"
        else:
            sources += ["shift_risk", "incidents", "snapshots"]
            trend = detail["trend"]
            text = (f"警区 {detail['district']}，近 {len(trend)} 天报案 {sum(r['count'] for r in trend)} 起。")
            if detail["risk"]:
                data = [_risk_row(detail["risk"])]
                text = _prediction(data[0]) + text
            else:
                text += "本班次暂无预测。"
    elif intent == "district":
        district = str(int(re.search(DISTRICT, q)[1]))
        rows = [r for r in risk(db, {"limit": 2000}) if str(r["district"]) == district]
        total = fsum(r["score"] for r in rows)
        high = sum(r["level"] == 1 for r in rows)
        data = dict(district=district, cells=len(rows), score=total, level1=high)
        sources = ["shift_risk", "grid_cells"]
        text = (f"当前班次警区 {district} 有 {len(rows)} 个格子，其中一级 {high} 个，预测合计 {total:.2f} 起。"
                if rows else f"当前班次警区 {district} 查到 {len(rows)} 条格网预测。")
    elif intent == "deploy":
        units = _number(q, r"(\d+)\s*个?\s*(?:单位|警力|驻点|组|人)", 12)
        radius = _number(q, r"(\d+)\s*米", 800)
        plan = deploy.run(units, radius)
        methods = plan["methods"]
        data = [dict(method=label, covered=methods[key]["covered"]) for key, label in
                (("greedy", "贪心"), ("rank", "排名"), ("random", "随机均值"))]
        sources = ["shift_risk", "grid_cells"]
        text = (f"按 {units} 个单位、{radius} 米半径，贪心覆盖 {data[0]['covered']:.2f} 起，"
                f"按排名覆盖 {data[1]['covered']:.2f} 起，随机平均覆盖 {data[2]['covered']:.2f} 起。"
                f"贪心比排名提升 {plan['improvement']['greedy_vs_rank_pct']:.2f}%。")
    elif intent == "scan":
        batch = scan.latest_clusters(db)
        data = [{k: r[k] for k in ("cluster_id", "observed", "expected", "p_value")} for r in batch["items"]]
        sources = ["job_runs", "scan_clusters"]
        text = (f"最新扫描（{batch['run_at']}）发现 {len(data)} 个簇。" if batch["run_at"]
                else f"库中有 {len(data)} 个扫描簇，尚无成功扫描记录。")
        if data:
            r = data[0]
            text += f"第一个簇观测 {r['observed']} 起，期望 {r['expected']:.2f} 起，p 值 {r['p_value']:.4f}。"
    elif intent == "quality":
        report = catalog.quality(db)
        f, events = report["freshness"], report["incidents"]
        data = dict(freshness=f, incidents=events)
        sources = ["snapshots", "incidents"]
        text = (f"数据截止 {f['cutoff']}，距今 {f['snapshot_age_days']} 天，新鲜度状态 {f['status']}。"
                f"全表共 {events['rows']:,} 条，时间可疑率 {events['time_suspect_rate']:.2%}，"
                f"重复率 {events['duplicate_rate']:.2%}。")
    elif intent == "alerts":
        data = kpi(db)
        sources = ["alerts", "alert_events"]
        text = f"今日新增 {data['new_today']} 单，当前待处置 {data['pending']} 单，逾期 {data['overdue']} 单。"
        if data["response_samples"]:
            text += f"签收响应时间中位数为 {data['median_response_minutes']} 分钟。"
    else:
        sources = ["model_registry"]
        data = [dict(r) for r in db.execute("""SELECT version, family, active,
                json_extract(metrics,'$.pai10') AS pai10 FROM model_registry
                WHERE ds=? ORDER BY active DESC, version""", (DS,))]
        text = f"已登记 {len(data)} 个模型版本。"
        if data and data[0]["active"]:
            text += f"当前上线版本为 {data[0]['version']}。"
            if data[0]["pai10"] is not None:
                text += f"回测 PAI@10% 为 {data[0]['pai10']:.4f}，该指标衡量风险集中程度。"
        else:
            text += "当前没有上线模型。"
    return dict(question=question, intent=intent, answer=text, data=data, sources=sources,
                suggestions=suggestions[:4 if intent in ("help", "unknown") else 3])
