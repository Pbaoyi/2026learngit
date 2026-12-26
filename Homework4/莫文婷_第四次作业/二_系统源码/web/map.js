const bounds=[[-87.96,41.64],[-87.51,42.04]];
const camera=Object.fromEntries(sel("#map").dataset.camera.split(",").map(pair=>{
    const [k,v]=pair.split(":");return [k,Number(v)];
}));
const colors=["#9fb8ae","#b3261e","#b26a00","#8a6d00"];
const levels=["其余","前 1%","1–5%","5–20%"];
const HEIGHT_VISUAL = 0.12;
const slot=sel("#slot");
let map,loaded=false,svgMode=false,display,selected,meta,request=0,animation,pulse,lastPulse=0;
let labelNodes=[],baseZoom,baseCenter;
function formatTime(time){return time.slice(5,16).replace("T"," ")}
function shiftTime(index){return new Date(Date.parse(meta.cutoff+"Z")+index*28800000).toISOString().slice(0,19)}
function labels(){
    if(!map||!loaded)return;
    const placed=[];
    const zoom=map.getZoom();
    for(const {n,p,leader} of labelNodes){
        n.hidden=leader.hidden=zoom<12 && p.level!==1;
        if(n.hidden)continue;
        const ll=[p.lon,p.lat],ground=map.project(ll);
        const scale=512*2**zoom/(40075016.686*Math.cos(p.lat*Math.PI/180));
        let roof={x:ground.x,y:ground.y-p.render_m*scale*Math.sin(map.getPitch()*Math.PI/180)};
        // In the bundled v4.7.1 transform the elevation argument is in meters.
        if(map.transform?.coordinatePoint){
            roof=map.transform.coordinatePoint(maplibregl.MercatorCoordinate.fromLngLat(ll),p.render_m);
        }
        // Place clustered labels beside their roof and keep a leader to the exact anchor.
        const side=roof.x<map.getCanvas().clientWidth/2?-1:1;
        let x=roof.x,y=roof.y-4,found=false;
        for(let row=0;row<6 && !found;row++){
            for(const dx of [0,72*side,-72*side,132*side,-132*side]){
                x=roof.x+dx;y=roof.y-4-row*17;
                if(!placed.some(pos=>Math.abs(pos.x-x)<108 && Math.abs(pos.y-y)<17)){found=true;break}
            }
        }
        if(!found){n.hidden=leader.hidden=true;continue}
        placed.push({x,y});
        n.style.left=x+"px";n.style.top=y+"px";
        leader.style.left=roof.x+"px";leader.style.top=roof.y+"px";
        leader.style.height=Math.hypot(x-roof.x,y-roof.y)+"px";
        leader.style.transform="rotate("+Math.atan2(roof.x-x,y-roof.y)+"rad)";
    }
}
function annotations(grid){
    const host=sel("#labels");host.replaceChildren();labelNodes=[];
    if(!svgMode)for(const f of grid.filter(f=>f.properties.rank<=12).sort((a,b)=>a.properties.rank-b.properties.rank)){
        const p=f.properties,n=element("span",p.cell.slice(5,11)+" · "+p.score.toFixed(1)+" 起");
        n.className="roof";const leader=element("i");leader.className="leader";host.append(leader,n);labelNodes.push({n,p,leader});
    }
    const legend=sel("#ranges");legend.replaceChildren();
    for(const lvl of [1,2,3,0]){
        const scores=grid.filter(f=>f.properties.level===lvl).map(f=>f.properties.score);
        const row=element("div"),swatch=element("i");
        swatch.style.background=colors[lvl];
        row.append(swatch,document.createTextNode(levels[lvl]+"　"+(scores.length?Math.min(...scores).toFixed(2)+"–"+Math.max(...scores).toFixed(2):"无")+" 起"));
        legend.append(row);
    }
    labels();
}
function fallback(){
    svgMode=true;loaded=false;cancelAnimationFrame(animation);cancelAnimationFrame(pulse);
    if(map){const old=map;map=null;old.remove();}
    for(const key of ["top","perspective","reset","distance","area","png","geojson"])sel("#"+key).disabled=true;
    setSelectionMode(null);
    for(const button of document.querySelectorAll("[data-selection]"))button.disabled=true;
    const root=sel("#map");root.replaceChildren();sel("#labels").replaceChildren();
    const svg=document.createElementNS(ns,"svg");
    svg.setAttribute("viewBox","0 0 350 420");
    const project=p=>[(p[0]+87.97)*760,(42.05-p[1])*1000];
    for(const kind of ["grid","hotspot","alert"])for(const f of selected.features.filter(f=>f.properties.kind===kind)){
        const p=f.properties,point=kind==="alert",n=document.createElementNS(ns,point?"circle":"polygon");
        if(point){
            const [x,y]=project(f.geometry.coordinates);n.setAttribute("cx",x);n.setAttribute("cy",y);n.setAttribute("r",2);
        }else{
            n.setAttribute("points",f.geometry.coordinates[0].map(x=>project(x).join(",")).join(" "));
            n.setAttribute("stroke",kind==="hotspot"?"#5b2c8d":"#c3d2cc");n.setAttribute("stroke-width",kind==="hotspot"?".8":".3");
            if(kind==="hotspot")n.setAttribute("stroke-dasharray","2 2");
        }
        n.setAttribute("fill",point?"#d93025":kind==="hotspot"?"none":colors[p.level]);
        n.dataset.layer={grid:"risk-3d",hotspot:"hotspot",alert:"alerts"}[kind];n.onclick=()=>detail(p.cell,p.alert_id,p.shift_start,p.cutoff);svg.append(n);
    }
    if(selection){
        const outline=document.createElementNS(ns,"polygon");
        outline.setAttribute("points",selection.ring.map(p=>project(p).join(",")).join(" "));
        outline.setAttribute("fill","#38dbe3");outline.setAttribute("fill-opacity",".22");
        outline.setAttribute("stroke","#087c86");outline.setAttribute("pointer-events","none");
        svg.append(outline);
    }
    root.append(svg);for(const [id,,prop] of layerDefs)applyLayer(id,prop);beat(0);sel("#map-status").textContent="SVG 降级（无 WebGL）";
}
function beat(t){
    if(!map||!loaded)return;
    if(t-lastPulse>100 && settings.alerts?.on){
        const alpha=settings.alerts.alpha/100;
        map.setPaintProperty("alerts","circle-opacity",alpha*(.92+.08*Math.cos(t/350)));
        lastPulse=t;
    }
    pulse=requestAnimationFrame(beat);
}
function createMap(){
    try{
        map=new maplibregl.Map({container:"map",bounds,...camera,fitBoundsOptions:{padding:20,bearing:camera.bearing},
            preserveDrawingBuffer:true,antialias:true,attributionControl:false,maxPitch:75,style:{version:8,
            sources:{sat:{type:"raster",tiles:[location.origin+"/tiles/sat/{z}/{x}/{y}.jpg"],bounds:[-87.95,41.64,-87.52,42.03],tileSize:256,minzoom:11,maxzoom:15},
                     measure:{type:"geojson",data:{type:"FeatureCollection",features:[]}},
                     selection:{type:"geojson",data:{type:"FeatureCollection",features:[]}},
                     city:{type:"geojson",data:display}},layers:JSON.parse(sel("#layers").textContent).map(layer=>layer.id==="imagery"&&!meta.imagery_available?{...layer,layout:{visibility:"none"}}:layer)}});
        sel("#map-status").textContent="正在载入三维格网";
        const config=JSON.parse(sel("#map-controls").textContent);
        map.addControl(new maplibregl.ScaleControl(config.ScaleControl),"bottom-left");
        map.addControl(new maplibregl.NavigationControl(config.NavigationControl),"top-right");
        map.jumpTo({...camera,zoom:Math.max(11,map.getZoom()+.55)});baseZoom=map.getZoom();baseCenter=map.getCenter();
        function view(){
            labels();sel("#view-state").textContent="缩放 "+map.getZoom().toFixed(1)+" ｜ 俯仰 "+Math.round(map.getPitch())+"° ｜ 方位 "+Math.round(map.getBearing())+"°";
        }
        view();map.on("move",view);
        map.on("mousemove",e=>{sel("#coords").textContent=coordinates(e.lngLat);if(measureMode&&vertices.length)measureDraw([...vertices,e.lngLat.toArray()])});
        bindSelectionDrag(map.getCanvas());
        map.on("dblclick",e=>{if(selectionMode)selectionDoubleClick(e);else finishMeasure(e)});
        map.on("resize",labels);
        map.once("style.load",()=>{
            loaded=true;map.getSource("city").setData(display);labels();for(const [id,,prop] of layerDefs)applyLayer(id,prop);beat(0);sel("#map-status").textContent="本地格网 · MapLibre";
            for(const button of document.querySelectorAll("[data-selection]"))button.disabled=false;
        });
        map.on("click",e=>{
            if(!loaded)return;
            if(measureMode){addVertex(e);return}
            if(selectionMode){selectionClick(e);return}
            const f=map.queryRenderedFeatures(e.point,{layers:["alerts","risk-3d","grid-2d"]})[0];
            sel("#identify-status").textContent=f?"":"该处无预测网格";
            if(!f&&drawer.open)drawer.close();
            if(f){
                const p=f.properties;
                if(!focusAttributeCell(p.cell))detail(p.cell,p.alert_id,p.shift_start,p.cutoff);
            }
        });
        map.on("error",e=>{
            if(e.sourceId==="sat"||String(e.error?.message).includes("/tiles/sat/")){
                imageryWarning("当前区域缺少影像瓦片，已保留矢量格网。");return;
            }
            if(!loaded)fallback();else sel("#map-status").textContent="图层加载异常";
        });map.getCanvas().addEventListener("webglcontextlost",fallback,{once:true});
    }catch{fallback()}
}
function redraw(fc){
    cancelAnimationFrame(animation);
    const old=new Map((display?.features||[]).filter(f=>f.properties.kind==="grid").map(f=>[f.properties.cell,f.properties.render_m]));
    selected=fc;display={...fc,features:fc.features.map(f=>({...f,properties:{...f.properties}}))};
    const grid=display.features.filter(f=>f.properties.kind==="grid");
    for(const {properties:p} of grid)p.render_m=p.height_m*HEIGHT_VISUAL;
    updateSelectionStats();
    annotations(grid);
    if(svgMode){fallback();return}
    if(!map){createMap();return}
    if(!loaded)return;
    const target=grid.map(f=>f.properties.render_m),from=grid.map((f,i)=>old.get(f.properties.cell)??target[i]);
    const begin=performance.now();
    function frame(t){
        const u=Math.min(1,Math.max(0,(t-begin)/300));
        grid.forEach((f,i)=>f.properties.render_m=from[i]*(1-u)+target[i]*u);
        map.getSource("city").setData(display);labels();
        if(u<1)animation=requestAnimationFrame(frame);
    }
    frame(begin);
}
function controls(){
    sel("#ticks").replaceChildren();
    for(let i=0;i<24;i+=4){const tick=element("span",formatTime(shiftTime(i)));tick.style.left=i/23*100+"%";sel("#ticks").append(tick)}
    sel("#prev").disabled=+slot.value===0;sel("#next").disabled=+slot.value===23;
}
window.refreshMap=async function(nextMeta){
    const id=++request;
    try{
        const current=nextMeta||await api("/api/v1/meta");
        if(id!==request)return;
        meta=current;controls();sel("#rs-warning").hidden=current.rs_available;
        if(!current.imagery_available)imageryWarning("未发现本地影像，当前显示矢量格网。");
        else if(!selected)imageryWarning("");
        const at=shiftTime(+slot.value);
        const q=new URLSearchParams({cutoff:meta.cutoff,shift_start:at});
        const fc=await api("/tiles/basemap.geojson?"+q);
        if(id!==request)return;
        sel("#map-error").hidden=true;sel("#when").value=formatTime(at);
        showStats(fc,at);
        redraw(fc);
    }catch(e){if(id===request)window.mapError(e.message)}
};
function showStats(fc,at){
    const cells=(fc.features||[]).filter(f=>f.properties.kind==="grid");
    const scores=cells.map(f=>f.properties.score||0).sort((a,b)=>b-a);
    const total=scores.reduce((a,b)=>a+b,0);
    const box=sel("#shift-stats");
    if(!box)return;
    const level1=cells.filter(f=>f.properties.level===1).length;
    const level2=cells.filter(f=>f.properties.level===2).length;
    box.textContent=formatTime(at)+" ｜ 本班合计 "+total.toFixed(1)+" 起"+
        " ｜ 最高 "+((scores[0]||0).toFixed(2))+" 起"+
        " ｜ 一级 "+level1+" 格 · 二级 "+level2+" 格"+
        " ｜ 中位 "+((scores.length?scores[Math.floor(scores.length/2)]:0).toFixed(2))+" 起";
}
slot.oninput=()=>window.refreshMap(meta);
for(const [id,delta] of [["prev",-1],["next",1]])sel("#"+id).onclick=()=>{slot.value=+slot.value+delta;slot.oninput()};
sel("#top").onclick=()=>map?.easeTo({pitch:0,bearing:0});
sel("#perspective").onclick=()=>map?.easeTo(camera);
sel("#reset").onclick=()=>map?.easeTo({...camera,center:baseCenter,zoom:baseZoom});
document.addEventListener("keydown",e=>{
    if(drawer.open||e.ctrlKey||e.metaKey||e.target.isContentEditable||
        ["INPUT","TEXTAREA","SELECT"].includes(e.target.tagName))return;
    const key=e.key.toLowerCase();
    if(key==="escape"){
        if(selection){clearSelection();e.preventDefault()}
        else if(measureMode){activateMeasure(null);e.preventDefault()}
        return;
    }
    if(!map)return;
    if(key==="q"||key==="e")map.rotateTo(map.getBearing()+(key==="q"?-15:15));
    if(key==="r")sel("#reset").click();
});

initTools();
