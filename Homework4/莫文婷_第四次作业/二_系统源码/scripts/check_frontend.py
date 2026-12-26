"""前端静态检查：用 QuickJS 或 Node.js 解析 JS，并校验脚本引用与声明冲突。

用法： python scripts/check_frontend.py
"""
import hashlib
import json
import re
import shutil
import subprocess
import sys
import unittest
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "web"

if __name__ == "__main__":
    sys.path.insert(0, str(ROOT))

# Must stay in sync with tests/test_system.py::test_10_offline
VENDOR = {
    "maplibre-gl.js": "be9633c4d870e26fb37f1cfe5c5a77181667114003ea16207ac7850d8da8add1",
    "maplibre-gl.css": "576b085fdd9487a65a19215328c1e086c07ce5bf6da09b666b3806d3d008dae9",
}


def declared(path):
    source = path.read_text(encoding="utf8")
    names = {}
    for m in re.finditer(r"^(?:const|let|var)\s+([A-Za-z_$][\w$]*)", source, re.M):
        names[m.group(1)] = "lexical"
    for m in re.finditer(r"^(?:async\s+)?function\s+([A-Za-z_$][\w$]*)", source, re.M):
        names[m.group(1)] = "function"
    return names


def script_sources(html):
    return re.findall(r"""<script\b[^>]*\s+src=["'](/web/[^"']+\.js)["']""", html)


def check_selection_ui():
    tools = (WEB / "gis-tools.js").read_text(encoding="utf8")
    map_html = (WEB / "map.html").read_text(encoding="utf8")
    missing = [mode for mode in ("rect", "circle", "polygon")
               if not re.search(rf"""(["']){mode}\1""", tools)]
    if not re.search(r"""<\w+\b[^>]*\s+id=(["'])stats-bar\1""", map_html):
        missing.append("#stats-bar")
    if missing:
        raise AssertionError(f"缺少 {', '.join(missing)}")


def check_label_coverage():
    from jobs.alerts import FINAL, STEPS

    states = set(FINAL).union(*STEPS.values())
    actions = set(STEPS) | {"TRIGGER", "MERGED", "REASSIGNED", "DISMISS", "EXPIRE", "OUTCOME"}
    path = WEB / "labels.js"
    source = path.read_text(encoding="utf8") if path.is_file() else ""
    problems = []
    entry_pattern = re.compile(
        r"""\s*(['"]?)([\w$]+)\1\s*:\s*(['"])((?:\\.|(?!\3)[^\\])*)\3\s*(?:,|$)"""
    )
    for name, expected in (("STATE_LABEL", states), ("ACTION_LABEL", actions)):
        block = re.search(rf"\bconst\s+{name}\s*=\s*\{{([^}}]*)\}}", source)
        entries = block[1] if block else ""
        if entry_pattern.sub("", entries).strip():
            problems.append(f"{name} 有无法解析的条目")
        labels = {}
        for match in entry_pattern.finditer(entries):
            key, label = match[2], match[4]
            if key in labels:
                problems.append(f"{name} 重复键 {key}")
            labels[key] = label
        missing = sorted(expected - labels.keys())
        extra = sorted(labels.keys() - expected)
        invalid = sorted(key for key, label in labels.items()
                         if not re.search(r"[\u4e00-\u9fff]", label))
        if missing:
            problems.append(f"{name} 缺失键 {', '.join(missing)}")
        if extra:
            problems.append(f"{name} 多余键 {', '.join(extra)}")
        if invalid:
            problems.append(f"{name} 标签为空或不含中文 {', '.join(invalid)}")

    label_script = "/web/labels.js"
    for page, entry_script in (("index.html", "/web/app.js"),
                               ("board.html", "/web/board.js"),
                               ("audit.html", "/web/audit.js")):
        srcs = script_sources((WEB / page).read_text(encoding="utf8"))
        if label_script not in srcs or entry_script not in srcs or srcs.index(label_script) >= srcs.index(entry_script):
            problems.append(f"{page} 必须在 {entry_script} 前加载 {label_script}")

    if problems:
        raise AssertionError("\n  ".join(problems))
    return len(states), len(actions)



def analysis_checks():
    page = WEB / "analysis.html"
    script = WEB / "analysis.js"
    html = page.read_text(encoding="utf8") if page.is_file() else ""
    source = script.read_text(encoding="utf8") if script.is_file() else ""
    ids = ("deploy-units", "deploy-radius", "deploy-shift", "deploy-cards",
           "deploy-table", "scan-table", "analysis-map")
    scripts = script_sources(html)
    required = ("/web/auth.js", "/web/labels.js", "/web/analysis.js")
    yield page.is_file(), "研判分析页 analysis.html 存在"
    yield (all(re.search(rf'\bid="{name}"', html) for name in ids),
           "研判分析页节点 " + " / ".join("#" + name for name in ids))
    yield (all(re.search(rf"\bfunction\s+{name}\s*\(", source)
               for name in ("renderDeploy", "renderScan")),
           "研判分析函数 renderDeploy / renderScan")
    yield ([name for name in scripts if name in required] == list(required),
           "研判分析脚本顺序 auth.js → labels.js → analysis.js")


def main():
    ok = True
    try:
        states, actions = check_label_coverage()
        print(f"  OK    标签完整性 labels states={states} actions={actions}")
    except AssertionError as exc:
        ok = False
        print(f"  FAIL  标签完整性 {exc}")
    try:
        check_selection_ui()
        print("  OK    选区工具 rect / circle / polygon，#stats-bar")
    except AssertionError as exc:
        ok = False
        print(f"  FAIL  选区工具 {exc}")

    map_html = (WEB / "map.html").read_text(encoding="utf8")
    tools_js = (WEB / "gis-tools.js").read_text(encoding="utf8")
    map_js = (WEB / "map.js").read_text(encoding="utf8")
    keydown = re.search(r'(?ms)\bdocument\.addEventListener\("keydown",.*?^}\);', map_js)
    attribute_checks = (
        (all(re.search(rf'\bid="{name}"', map_html) for name in ("attr-close", "attr-reselect")),
         "属性表操作 #attr-close / #attr-reselect"),
        (bool(re.search(r"\bfunction\s+clearSelection\s*\(", tools_js)),
         "选区清理函数 clearSelection"),
        (bool(re.search(r"\bfunction\s+syncClearButton\s*\(", tools_js)),
         "清除按钮状态函数 syncClearButton"),
        (bool(keydown and '"escape"' in keydown[0]),
         "地图 keydown 支持 escape"),
        (all(re.search(rf'\bid="{name}"', map_html) for name in ("attr-table", "attr-panel")),
         "属性表结构 #attr-table / #attr-panel"),
        (all(re.search(rf"\bfunction\s+{name}\s*\(", tools_js)
             for name in ("renderAttributeTable", "sortRows")),
         "属性表函数 renderAttributeTable / sortRows"),
    )
    for passed, detail in attribute_checks:
        print(f"  {'OK  ' if passed else 'FAIL'}  {detail}")
        ok &= passed

    loader = unittest.TestLoader()
    test_count = loader.discover(str(ROOT / "tests")).countTestCases()
    readme = (ROOT / "README.md").read_text(encoding="utf8")
    documented = re.findall(r"(?m)^- `python run\.py test`\s*→\s*(\d+)/(\d+)\s*通过", readme)
    count_ok = not loader.errors and documented == [(str(test_count), str(test_count))]
    print(f"  {'OK  ' if count_ok else 'FAIL'}  README 测试数量：unittest 发现 {test_count} 项")
    if not count_ok:
        print(f"        README 通过数/总数：{documented or '未找到'}")
        for error in loader.errors:
            print(error)
    ok &= count_ok

    page, script = WEB / "ask.html", WEB / "ask.js"
    html = page.read_text(encoding="utf8") if page.is_file() else ""
    js = script.read_text(encoding="utf8") if script.is_file() else ""
    srcs = script_sources(html)
    for passed, detail in (
        (page.is_file() and all(f'id="{key}"' in html for key in ("chat-log", "ask-form", "ask-input")),
         "问答页 ask.html 含 chat-log、ask-form、ask-input"),
        (script.is_file() and all(re.search(rf"\bfunction\s+{name}\s*\(", js)
                                  for name in ("askQuestion", "renderAnswer")),
         "问答脚本 ask.js 含 askQuestion 与 renderAnswer"),
        ("/web/ask.js" in srcs and all(dep in srcs[:srcs.index("/web/ask.js")]
                                      for dep in ("/web/auth.js", "/web/labels.js")),
         "问答页 auth.js、labels.js 在 ask.js 之前"),
        (script.is_file() and not re.search(r"https?://", js, re.I), "问答脚本无外部网址"),
    ):
        print(f"  {'OK  ' if passed else 'FAIL'}  {detail}")
        ok &= passed

    for passed, detail in analysis_checks():
        print(f"  {'OK  ' if passed else 'FAIL'}  {detail}")
        ok &= passed

    try:
        import quickjs
    except ImportError:
        ctx = None
        node = shutil.which("node")
        if not node:
            print("需要 QuickJS 或 Node.js：python -m pip install quickjs", file=sys.stderr)
            return 2
        engine = "Node.js"
    else:
        ctx = quickjs.Context()
        engine = "QuickJS"

    print(f"=== 语法（{engine} 解析，不执行） ===")
    # The vendored MapLibre bundle is ~800 KB of minified code; QuickJS aborts on it
    # with "unconsistent stack size" (an engine limit, not a syntax error).
    # Its integrity is pinned by SHA-256 instead.
    for path in sorted(WEB.rglob("*.js")):
        if "vendor" in path.parts:
            digest = hashlib.sha256(path.read_bytes()).hexdigest()
            pinned = VENDOR.get(path.name)
            status = "OK   " if pinned == digest else "FAIL "
            if pinned != digest:
                ok = False
            print(f"  {status} {path.relative_to(WEB)} (sha256)"
                  + ("" if pinned == digest else f"  期望 {pinned} 实得 {digest}"))
            continue
        try:
            wrapped = "(function(){\n" + path.read_text(encoding="utf8") + "\n})"
            if ctx is not None:
                ctx.eval(wrapped)
            else:
                result = subprocess.run((node, "--check"), input=wrapped,
                                        capture_output=True, encoding="utf8")
                if result.returncode:
                    lines = result.stderr.splitlines()
                    detail = next((line for line in lines if "SyntaxError:" in line), result.stderr.strip())
                    raise ValueError(detail or f"Node.js 返回 {result.returncode}")
            print(f"  OK    {path.relative_to(WEB)}")
        except Exception as exc:  # noqa: BLE001
            ok = False
            print(f"  FAIL  {path.relative_to(WEB)}: {str(exc).splitlines()[0][:120]}")

    print("\n=== 页面脚本引用与同页声明冲突 ===")
    for page in sorted(WEB.glob("*.html")):
        html = page.read_text(encoding="utf8")
        srcs = script_sources(html)
        names = defaultdict(list)
        missing = []
        for src in srcs:
            path = WEB / src[len("/web/"):]
            if not path.is_file():
                missing.append(src)
                continue
            for name, kind in declared(path).items():
                names[name].append((path.name, kind))
        clashes = {n: v for n, v in names.items()
                   if len(v) > 1 and any(k != "function" for _, k in v)}
        if missing:
            ok = False
        print(f"  {'OK ' if not (missing or clashes) else 'BANG'} {page.name:<16} "
              f"{len(srcs)} 脚本"
              + (f"  缺失 {missing}" if missing else "")
              + (f"  冲突 {clashes}" if clashes else ""))

    print("\n=== data.html 数据页 ===")
    page, script = WEB / "data.html", WEB / "data.js"
    html = page.read_text(encoding="utf8") if page.is_file() else ""
    js = script.read_text(encoding="utf8") if script.is_file() else ""
    functions = declared(script) if script.is_file() else {}
    sources = script_sources(html)
    expected = ["/web/auth.js", "/web/labels.js", "/web/data.js"]
    for passed, detail in (
        (all(f'id="{key}"' in html for key in ("data-catalog", "data-quality")),
         "data.html 含 data-catalog、data-quality"),
        (all(functions.get(name) == "function" for name in ("renderCatalog", "renderQuality")),
         "data.js 含 renderCatalog、renderQuality"),
        (all(f'id="{key}"' in html for key in
             ("data-imports", "imports-message", "data-cursors", "cursors-message")),
         "data.html 含最近接入与增量游标区块"),
        ("/api/v1/imports" in js and "/api/v1/cursors" in js,
         "data.js 已接入 /api/v1/imports 与 /api/v1/cursors"),
        ("http://" not in js and "https://" not in js,
         "data.js 不含外网地址"),
        (all(f'id="import-{key}"' in html for key in
             ("wizard", "dataset", "file", "snapshot", "limit", "check", "stage", "publish",
              "status", "target", "rejects")),
         "data.html 导入向导 11 个节点齐全"),
        ("/api/v1/import/upload" in js and "/api/v1/import/publish" in js,
         "data.js 已接入上传与发布接口"),
        ("/api/v1/import/discard" in js and "publishBatch" in js and "discardBatch" in js,
         "data.js 已接入逐条发布与删除"),
        (not re.search(r"https?://", js, re.I), "导入向导无外部网址"),
        (sources == expected, "脚本顺序 auth.js → labels.js → data.js"),
    ):
        print(f"  {'OK' if passed else 'FAIL'}  {detail}")
        ok &= passed

    print("\n=== map.html 图层 JSON（MapLibre 样式合法性） ===")
    map_html = (WEB / "map.html").read_text(encoding="utf8")
    block = re.search(r'id="layers">(.*?)</script>', map_html, re.S)
    if not block:
        ok = False
        print("  FAIL 找不到 #layers 块")
    else:
        try:
            layers = json.loads(block.group(1))
        except ValueError as exc:
            ok = False
            layers = []
            print(f"  FAIL 图层 JSON 解析失败: {exc}")
        ids = [layer["id"] for layer in layers]
        print(f"  {len(layers)} 个图层: {ids}")
        print("\n=== 三维柱高与格网轮廓断言 ===")
        paint = {layer["id"]: layer.get("paint", {}) for layer in layers}
        height = paint.get("risk-3d", {}).get("fill-extrusion-height")
        opacity = paint.get("grid-outline", {}).get("line-opacity")
        map_js = (WEB / "map.js").read_text(encoding="utf8")
        match = re.search(r"(?m)^[ \t]*const\s+HEIGHT_VISUAL\s*=\s*(\d*\.?\d+)\s*;", map_js)
        visual = float(match[1]) if match else None
        camera = re.search(r'<div\b[^>]*\bid="map"[^>]*\bdata-camera="([^"]+)"', map_html)
        match = re.search(r'(?:^|,)\s*pitch:\s*(-?\d+(?:\.\d+)?)\s*(?:,|$)', camera[1]) if camera else None
        pitch = float(match[1]) if match else None
        footprint = next((layer for layer in layers if layer["id"] == "footprint"), {})
        has_footprint = footprint.get("type") == "line" and "render_m" in str(footprint.get("filter"))
        checks = (
            (height == ["get", "render_m"], f"risk-3d.fill-extrusion-height = {height}"),
            (has_footprint, "footprint 图层存在于 map.html" if has_footprint
             else "map.html 的 footprint 必须是 line 图层且 filter 包含 render_m"),
            (type(opacity) in (int, float) and opacity == 1.0, f"grid-outline.line-opacity = {opacity}"),
            (visual == 0.12, f"HEIGHT_VISUAL = {visual}" + ("" if visual == 0.12 else "，期望 0.12")),
            (visual is not None and 0.05 <= visual <= 0.15, f"0.05 ≤ HEIGHT_VISUAL ({visual}) ≤ 0.15"),
            (pitch is not None and pitch <= 50,
             f"pitch = {format(pitch, 'g') if pitch is not None else '未找到'}"
             + ("" if pitch is not None and pitch <= 50 else "，要求 pitch ≤ 50")),
        )
        for passed, detail in checks:
            print(f"  {'OK  ' if passed else 'FAIL'}  {detail}")
            ok &= passed

        for layer in layers:
            for key, expr in (layer.get("paint") or {}).items():
                if not isinstance(expr, list) or expr[0] != "step":
                    continue
                # ["step", input, output0, stop1, output1, ...] — output0 must be a colour.
                problems = []
                if len(expr) < 3 or not isinstance(expr[2], str):
                    problems.append("第三个元素必须是颜色")
                tail = expr[3:]
                if len(tail) % 2:
                    problems.append("stop/output 未成对")
                for i in range(0, len(tail) - 1, 2):
                    if not isinstance(tail[i], (int, float)):
                        problems.append(f"stop 位置 {i} 不是数值: {tail[i]!r}")
                        break
                if problems:
                    ok = False
                    print(f"  FAIL {layer['id']}.{key}: {'; '.join(problems)}")
        tools = (WEB / "gis-tools.js").read_text(encoding="utf8")
        panel_ids = re.findall(r'^\s*\["([a-z0-9-]+)",', tools, re.M)
        missing = [pid for pid in panel_ids if pid not in ids]
        print(f"  图层面板 {len(panel_ids)} 项，缺失定义: {missing or '无'}")
        if missing:
            ok = False

    print("\n结论:", "通过" if ok else "有问题")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
