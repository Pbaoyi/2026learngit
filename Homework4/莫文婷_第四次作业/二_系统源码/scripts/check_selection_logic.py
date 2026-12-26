"""在 QuickJS 里真跑选区统计 + CSV 导出，用实际 geojson 数据。"""
import json
import urllib.request

import quickjs

geo = json.load(urllib.request.urlopen("http://127.0.0.1:8000/tiles/basemap.geojson"))
grid = [f for f in geo["features"] if f["properties"].get("kind") == "grid"]
print(f"格网要素 {len(grid)} 个")

src = open("web/gis-tools.js", encoding="utf8").read()

PRELUDE = r"""
var out = {bar:"", csv:null, rows:0};
function stub(){
  return {style:{}, dataset:{}, hidden:false, textContent:"", value:"", checked:false,
          children:[], classList:{add(){},remove(){},toggle(){}},
          append(){}, prepend(){}, replaceChildren(){}, contains(){return false},
          setAttribute(){}, removeAttribute(){}, querySelector(){return null},
          querySelectorAll(){return [];}};
}
function element(tag, text){ var n=stub(); n.textContent=text||""; n.tagName=tag||"div"; return n; }
function sel(id){
  if(id==="#stats-bar"){ return out.barNode || (out.barNode = stub()); }
  if(id==="#csv"){ return out.csvBtn || (out.csvBtn = stub()); }
  return stub();
}
var HEADERS = ["cell","district","beat","score","level","density","rank"];
var HEADERTEXT = ["格子","警区","片区","本班预测","等级","近28天密度","排名"];
function headerButtons(){
  return HEADERS.map(function(k,i){
    return {textContent:HEADERTEXT[i], dataset:{sort:k}, parentElement:stub()};
  });
}
var document = {
  querySelectorAll:function(sel){
    if(String(sel).indexOf("[data-sort]")>=0) return headerButtons();
    return [];
  },
  querySelector:function(){return null;},
  createElement:function(tag){ var n=stub(); n.tagName=tag; n.click=function(){}; return n; },
  addEventListener:function(){},
  getElementById:function(){return stub();}
};
function Blob(parts){ this.parts=parts; out.csv=parts.join(""); }
var URL = {createObjectURL:function(){return "blob:mock"}, revokeObjectURL:function(){}};
var localStorage = {getItem:function(){return null}, setItem:function(){}};
var Intl = {Collator: function(){ this.compare = function(a,b){
    a=String(a); b=String(b); return a<b?-1:(a>b?1:0); };}};
var navigator = {clipboard:{writeText:function(){return {then:function(){}};}}};
var window = {mapError:function(msg){ out.error = msg; }};
var setTimeout = function(fn){ try{fn();}catch(e){} return 0; };
"""

ctx = quickjs.Context()
ctx.eval(PRELUDE)
ctx.eval(src)
ctx.eval("map = null;")
ctx.eval("display = JSON.parse(%s);" % json.dumps(json.dumps(geo)))
print("gis-tools.js 求值成功")

CASES = [
    ("市中心矩形", "selection = {mode:'rect', ring:[[-87.72,41.83],[-87.72,41.83],[-87.55,41.94],[-87.72,41.94]]};"),
    ("全城矩形", "selection = {mode:'rect', ring:[[-87.96,41.64],[-87.96,41.64],[-87.51,42.04],[-87.96,42.04]]};"),
    ("半径 2000 米圆", "selection = {mode:'circle', center:[-87.6298,41.8781], radius:2000};"),
    ("半径 5 米圆", "selection = {mode:'circle', center:[-87.6298,41.8781], radius:5};"),
]

for label, setup in CASES:
    ctx.eval(setup)
    ctx.eval("out.csv=null; updateSelectionStats();")
    n = ctx.eval("selectedCells.length")
    bar = ctx.eval("out.barNode ? out.barNode.textContent : ''")
    print(f"\n  [{label}] 命中={n} 格")
    print(f"    统计条: {bar[:80]}")
    if n:
        ctx.eval("exportSelectionCsv();")
        csv = ctx.eval("out.csv || ''")
        lines = [l for l in csv.replace("\ufeff", "").split("\r\n") if l]
        print(f"    导出 CSV 行数={len(lines)}（含表头）")
        print(f"    第 2 行: {(lines[1] if len(lines) > 1 else '（无数据行）')[:90]}")
    else:
        print("    导出 CSV: 无数据，跳过")


ctx.eval(CASES[0][1])
ctx.eval("out.csv=null; updateSelectionStats(); exportSelectionCsv();")
hits = ctx.eval("selectedCells.length")
captured = ctx.eval("out.csv")
line_count = len(captured.splitlines()) if captured is not None else 0
assert hits >= 100 and line_count == hits + 1, (hits, line_count)
print(f"  PASS 市中心矩形命中={hits} 格，CSV 行数={line_count}（含表头）")

ctx.eval(CASES[-1][1])
ctx.eval("out.csv=null; updateSelectionStats(); exportSelectionCsv();")
hits = ctx.eval("selectedCells.length")
captured = ctx.eval("out.csv")
assert hits == 0 and captured is None, (hits, captured)
print(f"  PASS 半径 5 米圆命中={hits} 格，captured CSV={captured}")
