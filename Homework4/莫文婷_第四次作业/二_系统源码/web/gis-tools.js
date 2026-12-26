const earthRadius=6371008.8;
const radians=d=>d*Math.PI/180;
function distanceMeters(a,b){
    const h=Math.sin(radians(b[1]-a[1])/2)**2+
        Math.cos(radians(a[1]))*Math.cos(radians(b[1]))*Math.sin(radians(b[0]-a[0])/2)**2;
    return 2*earthRadius*Math.asin(Math.sqrt(Math.min(1,h)));
}
function sphericalArea(points){
    let sum=0;
    for(let i=0;i<points.length;i++){
        const a=points[i],b=points[(i+1)%points.length];
        const delta=radians((b[0]-a[0]+540)%360-180);
        sum+=delta*(Math.sin(radians(a[1]))+Math.sin(radians(b[1])));
    }
    return Math.abs(sum)*earthRadius**2/2;
}
const lengthText=n=>n<1000?n.toFixed(0)+" m":(n/1000).toFixed(2)+" km";
const coordinates=p=>Math.abs(p.lat).toFixed(4)+"°"+(p.lat<0?"S":"N")+", "+Math.abs(p.lng).toFixed(4)+"°"+(p.lng<0?"W":"E");
const layerDefs=[
    ["imagery","遥感影像","raster-opacity",85,"#537459",true],
    ["risk-3d","预测风险柱","fill-extrusion-opacity",72,"#b3261e",true],
    ["hotspot","显著热点轮廓","line-opacity",100,"#5b2c8d",true],
    ["alerts","待处置预警点","circle-opacity",90,"#d93025",true],
    ["kde","核密度热力（近 28 天）","fill-opacity",70,"#08519c",false],
    ["rs-brightness","遥感 · 建成亮度","fill-opacity",60,"#636363",false],
    ["rs-greenness","遥感 · 植被绿度","fill-opacity",60,"#238b45",false],
    ["rs-builtup","遥感 · 建成占比","fill-opacity",60,"#d94801",false]
];
let settings={};
try{settings=JSON.parse(localStorage.getItem("chicago-gis-layers"))||{}}catch{}
function persistLayers(){try{localStorage.setItem("chicago-gis-layers",JSON.stringify(settings))}catch{}}
function applyLayer(id,prop){
    const state=settings[id];
    if(map?.getLayer(id)){
        map.setLayoutProperty(id,"visibility",state.on&&(id!=="imagery"||meta?.imagery_available)?"visible":"none");
        map.setPaintProperty(id,prop,state.alpha/100);
        if(id==="alerts")map.setPaintProperty(id,"circle-stroke-opacity",state.alpha/100);
    }
    if(id==="risk-3d")sel("#labels").hidden=!state.on||state.alpha===0;
    if(id==="risk-3d"&&map?.getLayer("footprint")){
        map.setLayoutProperty("footprint","visibility",state.on&&state.alpha>0?"visible":"none");
    }
    if(svgMode)for(const n of sel("#map").querySelectorAll('[data-layer="'+id+'"]')){
        n.style.display=state.on?"":"none";n.style.opacity=state.alpha/100;
    }
}
function layerPanel(){
    const panel=sel(".layer-panel");panel.open=settings.panelOpen!==false;
    panel.ontoggle=()=>{settings.panelOpen=panel.open;persistLayers()};
    for(const [id,name,prop,initial,color,defaultOn] of layerDefs){
        const state=settings[id]||{};
        settings[id]={
            on:typeof state.on==="boolean"?state.on:defaultOn!==false,
            alpha:Number.isFinite(state.alpha)?Math.max(0,Math.min(100,state.alpha)):initial
        };
        const row=element("div"),dot=element("i"),check=element("input"),slider=element("input"),out=element("output");
        row.className="layer-row";dot.style.background=color;
        check.type="checkbox";check.checked=settings[id].on;check.ariaLabel=name;
        slider.type="range";slider.max=100;slider.value=settings[id].alpha;slider.ariaLabel=name+"透明度";
        out.value=slider.value+"%";
        check.onchange=slider.oninput=()=>{
            settings[id]={on:check.checked,alpha:+slider.value};out.value=slider.value+"%";applyLayer(id,prop);persistLayers();
        };
        row.append(dot,element("span",name),check,slider,out);sel("#layer-list").append(row);
    }
}
let measureMode=null,vertices=[];
function measureDraw(points=vertices){
    const features=[];
    function add(type,coordinates){features.push({type:"Feature",properties:{},geometry:{type,coordinates}})}
    for(const p of points)add("Point",p);
    if(measureMode==="area"&&points.length>=3){
        const ring=[...points,points[0]];add("Polygon",[ring]);add("LineString",ring);
    }else if(points.length>=2)add("LineString",points);
    map?.getSource("measure")?.setData({type:"FeatureCollection",features});
    const card=sel("#measurement");card.hidden=!measureMode;
    if(!measureMode)return;
    const segments=points.slice(1).map((p,i)=>distanceMeters(points[i],p));
    card.textContent=measureMode==="distance"?
        "测距 ｜ "+segments.map((v,i)=>(i+1)+"段 "+lengthText(v)).join(" · ")+" ｜ 总长 "+lengthText(segments.reduce((a,b)=>a+b,0)):
        "测面 ｜ "+(sphericalArea(points)/1e6).toFixed(3)+" km²";
    card.textContent+= "　双击结束";
}
function activateMeasure(mode){
    if(mode)setSelectionMode(null);
    vertices=[];measureMode=mode;measureDraw();
    syncMapTool();
    syncClearButton();
}
function addVertex(e){
    const p=e.lngLat.toArray(),last=vertices.at(-1);
    if(!last||distanceMeters(last,p)>.05)vertices.push(p);
    measureDraw();
}
function finishMeasure(e){
    if(!measureMode)return;
    e.preventDefault();addVertex(e);
    if(vertices.length<(measureMode==="area"?3:2))return;
    sel("#measurement").textContent=sel("#measurement").textContent.replace("双击结束","已完成");
    measureMode=null;syncMapTool();
}

const selectionHints={
    rect:"在地图上按住拖动，松开完成框选",
    circle:"点击圆心，设置半径后按回车",
    polygon:"逐点点击，双击闭合（至少 3 点）"
};
let selectionMode=null,selection=null,selectedCells=[];
let rectDrag=null,circleCenter=null,polygonPoints=[];
const attributeLimit=300;
const attributeLevels=["常规","一级","二级","三级"];
const attributeCollator=new Intl.Collator("zh-CN",{numeric:true});
let attributeSort={key:"score",direction:-1},attributeStart=0,activeAttributeCell=null;

function syncMapTool(){
    if(!map)return;
    const active=measureMode||selectionMode;
    if(active)map.doubleClickZoom.disable();else map.doubleClickZoom.enable();
    for(const handler of [map.dragPan,map.boxZoom]){
        if(selectionMode==="rect")handler.disable();else handler.enable();
    }
    map.getCanvas().style.cursor=active?"crosshair":"";
}

function setSelectionMode(mode){
    if(rectDrag){
        const {canvas,id}=rectDrag;rectDrag=null;
        if(canvas.hasPointerCapture(id))canvas.releasePointerCapture(id);
    }
    circleCenter=null;polygonPoints=[];
    selectionMode=mode;
    for(const button of document.querySelectorAll("[data-selection]")){
        button.setAttribute("aria-pressed",String(button.dataset.selection===mode));
    }
    sel("#selection-hint").textContent=selectionHints[mode]||"";
    sel("#selection-hint").hidden=!mode;
    sel("#selection-radius").hidden=mode!=="circle";
    drawSelection();
    syncMapTool();
}

function drawSelection(points=selection?.ring||[],closed=true){
    const features=[];
    if(points.length>=2){
        const geometry=closed&&points.length>=3
            ?{type:"Polygon",coordinates:[[...points,points[0]]]}
            :{type:"LineString",coordinates:points};
        features.push({type:"Feature",properties:{},geometry});
    }
    if(points===selection?.ring&&activeAttributeCell){
        const active=display.features.find(f=>f.properties.kind==="grid"&&f.properties.cell===activeAttributeCell);
        if(active)features.push({...active,properties:{active:true}});
    }
    map?.getSource("selection")?.setData({type:"FeatureCollection",features});
}

function rectRing(a,b){
    const [west,east]=[Math.min(a[0],b[0]),Math.max(a[0],b[0])];
    const [south,north]=[Math.min(a[1],b[1]),Math.max(a[1],b[1])];
    return [[west,south],[east,south],[east,north],[west,north]];
}

function circleRing(center,radius){
    const lon=radians(center[0]),lat=radians(center[1]),arc=radius/earthRadius;
    const sinLat=Math.sin(lat),cosLat=Math.cos(lat),sinArc=Math.sin(arc),cosArc=Math.cos(arc);
    return Array.from({length:72},(_,i)=>{
        const bearing=2*Math.PI*i/72;
        const y=Math.asin(sinLat*cosArc+cosLat*sinArc*Math.cos(bearing));
        const x=lon+Math.atan2(Math.sin(bearing)*sinArc*cosLat,cosArc-sinLat*Math.sin(y));
        return [x*180/Math.PI,y*180/Math.PI];
    });
}

function pointInRing([x,y],ring){
    let inside=false;
    for(let i=0,j=ring.length-1;i<ring.length;j=i++){
        const [ax,ay]=ring[j],[bx,by]=ring[i];
        const dx=bx-ax,dy=by-ay;
        // Include centers on an edge, as with rectangle and circle boundaries.
        if(Math.abs((x-ax)*dy-(y-ay)*dx)<=1e-10*Math.hypot(dx,dy)&&
            x>=Math.min(ax,bx)&&x<=Math.max(ax,bx)&&y>=Math.min(ay,by)&&y<=Math.max(ay,by))return true;
        if((ay>y)!==(by>y)&&x<ax+(y-ay)*dx/dy)inside=!inside;
    }
    return inside;
}

function selectionContains(point){
    const {mode,ring,center,radius}=selection;
    if(mode==="circle")return distanceMeters(center,point)<=radius;
    if(mode==="rect"){
        const [[west,south],,[east,north]]=ring,[x,y]=point;
        return west<=x&&x<=east&&south<=y&&y<=north;
    }
    return pointInRing(point,ring);
}

function sortRows(cells){
    const {key,direction}=attributeSort;
    cells.sort((a,b)=>{
        const left=key==="level"?a.level||4:a[key];
        const right=key==="level"?b.level||4:b[key];
        if(left==null&&right!=null)return 1;
        if(right==null&&left!=null)return -1;
        const order=typeof left==="number"&&typeof right==="number"
            ?left-right:attributeCollator.compare(left??"",right??"");
        return direction*order||a.rank-b.rank;
    });
}

function attributeValue(cell,key){
    return key==="level"?attributeLevels[cell.level]:cell[key]??"";
}

function renderAttributeTable(cells){
    const panel=sel("#attr-panel"),body=sel("#attr-table tbody");
    const scroll=sel("#attr-scroll");
    const {scrollTop,scrollLeft}=scroll;
    panel.hidden=cells.length===0;
    body.replaceChildren();
    if(panel.hidden)return;

    attributeStart=Math.min(attributeStart,Math.floor((cells.length-1)/attributeLimit)*attributeLimit);
    sortRows(cells);
    const headers=document.querySelectorAll("#attr-table [data-sort]");
    for(const button of headers){
        const th=button.parentElement;
        if(button.dataset.sort===attributeSort.key){
            th.setAttribute("aria-sort",attributeSort.direction===1?"ascending":"descending");
        }else th.removeAttribute("aria-sort");
    }
    const end=Math.min(attributeStart+attributeLimit,cells.length);
    for(let i=attributeStart;i<end;i++){
        const cell=cells[i],row=element("tr");
        row.classList.toggle("active",cell.cell===activeAttributeCell);
        row.onclick=()=>focusAttributeCell(cell.cell,true);
        for(const header of headers){
            const key=header.dataset.sort,value=attributeValue(cell,key),td=element("td");
            if(key==="cell"){
                const button=element("button",value);
                button.type="button";
                td.append(button);
            }else{
                td.textContent=value===""?"—":value;
            }
            row.append(td);
        }
        body.append(row);
    }
    const remaining=cells.length-(end-attributeStart);
    sel("#attr-footer").hidden=remaining===0;
    sel("#attr-first").hidden=attributeStart===0;
    sel("#attr-more").textContent=remaining
        ?(attributeStart?"第 "+(attributeStart+1)+"–"+end+" 行 · ":"")+"另有 "+remaining+" 行未显示":"";
    scroll.scrollTop=Math.min(scrollTop,Math.max(0,scroll.scrollHeight-scroll.clientHeight));
    scroll.scrollLeft=scrollLeft;
}

function focusAttributeCell(cellId,centerMap=false){
    const index=selectedCells.findIndex(cell=>cell.cell===cellId);
    if(index<0)return false;
    const cell=selectedCells[index];
    activeAttributeCell=cellId;
    const body=sel("#attr-table tbody");
    if(index<attributeStart||index>=attributeStart+attributeLimit){
        attributeStart=Math.floor(index/attributeLimit)*attributeLimit;
        renderAttributeTable(selectedCells);
    }
    body.querySelector(".active")?.classList.remove("active");
    const row=body.rows[index-attributeStart];
    row.classList.add("active");
    const scroll=sel("#attr-scroll");
    const headerHeight=sel("#attr-table thead").offsetHeight;
    if(row.offsetTop<scroll.scrollTop+headerHeight)scroll.scrollTop=row.offsetTop-headerHeight;
    else if(row.offsetTop+row.offsetHeight>scroll.scrollTop+scroll.clientHeight){
        scroll.scrollTop=row.offsetTop+row.offsetHeight-scroll.clientHeight;
    }
    drawSelection();
    if(centerMap&&map)map.easeTo({center:[cell.lon,cell.lat],zoom:Math.max(map.getZoom(),13)});
    return true;
}

function syncClearButton(){
    sel("#clear").disabled=!selection&&!measureMode;
}

function updateSelectionStats(){
    const bar=sel("#stats-bar");
    bar.hidden=!selection;
    syncClearButton();
    sel("#csv").textContent=selection?"选区 CSV":"当前班次 CSV";
    selectedCells=[];
    const exportButton=sel("#attr-export");
    if(!selection){
        exportButton.disabled=true;
        bar.textContent="";
        activeAttributeCell=null;
        renderAttributeTable(selectedCells);
        return;
    }
    let total=0,density=0,densityCount=0;
    const counts=[0,0,0,0];
    for(const {properties:p} of display.features){
        if(p.kind!=="grid"||!selectionContains([p.lon,p.lat]))continue;
        selectedCells.push(p);
        total+=p.score;
        counts[p.level]++;
        if(Number.isFinite(p.density)){density+=p.density;densityCount++}
    }
    const n=selectedCells.length;
    exportButton.disabled=n===0;
    bar.textContent="选区 "+n+" 格 ｜ 本班预测合计 "+total.toFixed(1)+" 起"+
        " ｜ 一级 "+counts[1]+" 格 · 二级 "+counts[2]+" 格 · 三级 "+counts[3]+" 格"+
        " ｜ 格均预测 "+(n?(total/n).toFixed(2)+" 起":"—")+
        " ｜ 近 28 天 KDE 均值 "+(densityCount?(density/densityCount).toFixed(4):"—");
    if(!selectedCells.some(cell=>cell.cell===activeAttributeCell))activeAttributeCell=null;
    renderAttributeTable(selectedCells);
    if(!selectionMode)drawSelection();
}

function clearSelection(){
    selection=null;
    setSelectionMode(null);
    activateMeasure(null);
    updateSelectionStats();
}

function completeSelection(region){
    selection=region;
    activeAttributeCell=null;
    attributeStart=0;
    attributeSort={key:"score",direction:-1};
    sel("#attr-scroll").scrollTop=0;
    setSelectionMode(null);
    updateSelectionStats();
}

function previewCircle(){
    const input=sel("#radius");
    if(circleCenter&&input.validity.valid)drawSelection(circleRing(circleCenter,input.valueAsNumber));
}

function selectionClick(e){
    const p=e.lngLat.toArray();
    if(selectionMode==="circle"){
        circleCenter=p;
        previewCircle();
        sel("#radius").focus();
    }else if(selectionMode==="polygon"){
        if(e.originalEvent?.detail>1)return;
        const last=polygonPoints.at(-1);
        if(!last||distanceMeters(last,p)>.05)polygonPoints.push(p);
        drawSelection(polygonPoints,false);
    }
}

function selectionDoubleClick(e){
    e.preventDefault();
    if(selectionMode!=="polygon")return;
    if(polygonPoints.length<3)return;
    const ring=polygonPoints;polygonPoints=[];
    completeSelection({mode:"polygon",ring});
}

function bindSelectionDrag(canvas){
    function pixel(e){
        const box=canvas.getBoundingClientRect();
        return [e.clientX-box.left,e.clientY-box.top];
    }
    canvas.addEventListener("pointerdown",e=>{
        if(!loaded||selectionMode!=="rect"||!e.isPrimary||e.button!==0)return;
        e.preventDefault();
        const start=pixel(e);
        canvas.setPointerCapture(e.pointerId);
        rectDrag={canvas,id:e.pointerId,start,corner:map.unproject(start).toArray()};
    });
    function ringAt(point){
        return rectRing(rectDrag.corner,map.unproject(point).toArray());
    }
    canvas.addEventListener("pointermove",e=>{
        if(rectDrag?.id===e.pointerId)drawSelection(ringAt(pixel(e)));
    });
    canvas.addEventListener("pointerup",e=>{
        if(rectDrag?.id!==e.pointerId)return;
        const point=pixel(e),ring=ringAt(point),[x,y]=rectDrag.start;
        rectDrag=null;
        if(Math.hypot(point[0]-x,point[1]-y)>=3&&ring[0][0]<ring[2][0]&&ring[0][1]<ring[2][1]){
            completeSelection({mode:"rect",ring});
        }else drawSelection();
    });
    function cancelDrag(e){
        if(rectDrag?.id===e.pointerId){rectDrag=null;drawSelection()}
    }
    canvas.addEventListener("pointercancel",cancelDrag);
    canvas.addEventListener("lostpointercapture",cancelDrag);
}
function saveURL(href,name){
    const a=document.createElement("a");a.href=href;a.download=name;a.click();
}
function saveBlob(blob,name){
    const url=URL.createObjectURL(blob);saveURL(url,name);setTimeout(()=>URL.revokeObjectURL(url),10000);
}
function exportSelectionCsv(){
    if(!selectedCells.length){
        const message="请先在地图上框选区域再导出";
        if(document.getElementById("toast")&&typeof toast==="function")toast(message,"bad");
        else window.mapError(message);
        return;
    }
    const headers=Array.from(document.querySelectorAll("#attr-table [data-sort]"));
    const quote=value=>'"'+String(value).replaceAll('"','""')+'"';
    const rows=[headers.map(button=>button.textContent)];
    for(const cell of selectedCells){
        rows.push(headers.map(button=>attributeValue(cell,button.dataset.sort)));
    }
    const csv=rows.map(row=>row.map(quote).join(",")).join("\r\n")+"\r\n";
    saveBlob(new Blob(["\ufeff",csv],{type:"text/csv;charset=utf-8"}),"selection-attributes.csv");
}

function initAttributeTable(){
    const headers=Array.from(document.querySelectorAll("#attr-table [data-sort]"));
    function showFirstRows(){
        attributeStart=0;
        renderAttributeTable(selectedCells);
        sel("#attr-scroll").scrollTop=0;
    }
    for(const button of headers)button.onclick=()=>{
        const key=button.dataset.sort;
        attributeSort={key,direction:attributeSort.key===key?-attributeSort.direction:1};
        showFirstRows();
    };
    sel("#attr-first").onclick=showFirstRows;
    sel("#attr-export").onclick=exportSelectionCsv;
    sel("#attr-close").onclick=clearSelection;
    sel("#attr-reselect").onclick=()=>{
        clearSelection();
        setSelectionMode("rect");
    };
}

function initTools(){
    layerPanel();
    initAttributeTable();
    for(const id of ["distance","area"])sel("#"+id).onclick=()=>activateMeasure(id);
    for(const button of document.querySelectorAll("[data-selection]"))button.onclick=()=>{
        const mode=selectionMode===button.dataset.selection?null:button.dataset.selection;
        if(mode)activateMeasure(null);
        setSelectionMode(mode);
    };
    const radius=sel("#radius");
    radius.oninput=previewCircle;
    radius.onkeydown=e=>{
        if(e.key!=="Enter"||selectionMode!=="circle"||!circleCenter)return;
        e.preventDefault();
        if(!radius.reportValidity())return;
        const center=circleCenter,value=radius.valueAsNumber;
        circleCenter=null;
        completeSelection({mode:"circle",ring:circleRing(center,value),center,radius:value});
    };
    sel("#clear").onclick=clearSelection;
    sel("#csv").onclick=async()=>{
        if(selection){
            exportSelectionCsv();
            return;
        }
        try{
            const q=new URLSearchParams({cutoff:selected.meta.cutoff,shift_start:selected.meta.shift_start,format:"csv"});
            const res=await fetch("/api/v1/risk?"+q);
            if(!res.ok)throw Error("当前班次 CSV 导出失败");
            saveBlob(await res.blob(),"shift-risk.csv");
        }catch(e){window.mapError(e.message)}
    };
    sel("#png").onclick=async()=>{
        if(!loaded)return;
        const src=map.getCanvas(),img=new Image();img.src=src.toDataURL("image/png");await img.decode();
        const canvas=document.createElement("canvas");canvas.width=src.width;canvas.height=src.height;
        const ctx=canvas.getContext("2d");ctx.drawImage(img,0,0);
        const note="Imagery © Esri, Maxar, Earthstar Geographics ｜ "+sel("#meta").textContent;
        ctx.font="16px sans-serif";ctx.fillStyle="white";ctx.fillRect(0,canvas.height-24,ctx.measureText(note).width+14,24);
        ctx.fillStyle="#153c35";ctx.fillText(note,6,canvas.height-6);saveURL(canvas.toDataURL("image/png"),"map.png");
    };
    sel("#geojson").onclick=()=>{
        if(!loaded)return;
        const keys=new Set(map.queryRenderedFeatures({layers:["grid-2d","risk-3d","hotspot","alerts"]})
            .map(f=>f.properties.kind+"/"+f.properties.cell));
        const features=selected.features.filter(f=>keys.has(f.properties.kind+"/"+f.properties.cell));
        saveBlob(new Blob([JSON.stringify({type:"FeatureCollection",features})],{type:"application/geo+json"}),"view.geojson");
    };
    sel("#retry").onclick=()=>refresh().catch(e=>window.mapError(e.message));
}
window.mapError=msg=>{sel("#map-error").hidden=false;sel("#map-error span").textContent="地图数据服务不可用："+msg};
function imageryWarning(text){const n=sel("#sat-warning");n.textContent=text;n.hidden=!text}
if("serviceWorker" in navigator)navigator.serviceWorker.register("/map-sw.js").catch(()=>{});
