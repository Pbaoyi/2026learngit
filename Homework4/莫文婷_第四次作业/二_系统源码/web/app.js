const sel=s=>document.querySelector(s);
const finalStates=["CLOSED","DISMISSED","EXPIRED"];
const actions=[["ASSIGN","分派","TRIGGERED"],["ACKNOWLEDGE","签收","ASSIGNED"],["ARRIVE","到场","ACKNOWLEDGED"],["VERIFY","核验","ARRIVED"],["CLOSE","关闭","VERIFIED"],["DISMISS","驳回","*"]];
const ns="http://www.w3.org/2000/svg";
function element(tag,text){
    const n=document.createElement(tag);
    if(text!==undefined)n.textContent=text;
    return n;
}
async function api(url,body){
    const response=await fetch(url,body?{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(body)}:{});
    const data=await response.json();
    if(!response.ok)throw Error(data.message||String(response.status));
    return data;
}
const drawer=element("dialog");
drawer.className="drawer";document.body.append(drawer);
function timer(){
    const now=new Date().toLocaleString("sv-SE",{timeZone:"America/Chicago"}).replace(" ","T");
    for(const label of document.querySelectorAll("[data-due]")){
        const minutes=Math.ceil((Date.parse(label.dataset.due+"Z")-Date.parse(now+"Z"))/60000);
        label.textContent=(minutes<0?"逾期 ":"剩余 ")+Math.abs(minutes)+" 分钟";
    }
}
async function board(){
    if(!sel("#risk"))return;
    const [rs,as]=await Promise.all([api("/api/v1/risk"),api("/api/v1/alerts")]);
    sel("#risk").replaceChildren();sel("#alerts").replaceChildren();
    rs.items.forEach(r=>{
        const tr=element("tr"),td=element("td"),b=element("button",r.cell);
        td.append(b);tr.append(td,element("td",r.district),element("td",r.score.toFixed(2)),element("td",["常规","一级","二级","三级"][r.level]));
        tr.onclick=()=>detail(r.cell,null,r.shift_start,r.cutoff);sel("#risk").append(tr);
    });
    const pending=as.items.filter(a=>!finalStates.includes(a.state));
    for(const a of pending){
        const b=element("button",stateLabel(a.state)+" · "+a.cell+" · "+a.level+" 级 · "),time=element("span");
        time.dataset.due=a.due_at;b.append(time);b.onclick=()=>detail(a.cell,a.id);sel("#alerts").append(b);
    }
    sel("#risk-status").textContent=rs.items.length?"":"暂无班次预测";
    sel("#alert-status").textContent=pending.length?"":"暂无进行中或待处置的预警";
    timer();
}
async function detail(cell,id,at,origin){
    try{
        const q=new URLSearchParams();
        if(at)q.set("shift_start",at);if(origin)q.set("cutoff",origin);
        const d=await api("/api/v1/cells/"+encodeURIComponent(cell)+"?"+q);
        const r=d.risk,a=id?d.alerts.find(v=>v.id===id):d.alerts.find(v=>!finalStates.includes(v.state))||d.alerts[0];
        drawer.replaceChildren();
        const close=element("button","关闭");close.onclick=()=>drawer.close();
        drawer.append(close,element("h2",cell),element("h3","位置"),element("p",`纬度 ${d.lat.toFixed(4)} ｜ 经度 ${d.lon.toFixed(4)} ｜ 面积 ${(d.area_m2/1e6).toFixed(2)} km² ｜ 警区 ${d.district} ｜ 巡区 ${d.beat}`));
        if(r){
            const bar=element("div"),legend=element("p");bar.className="stack";
            drawer.append(element("h3","预测报案 "+r.score.toFixed(2)+" 起"),element("p",r.shift_start+" ｜ 80% 区间 "+r.lower+"–"+r.upper+" 起"));
            for(const [name,v] of [["静态",r.reason.static],["近重复",r.reason.near_repeat],["时段",r.reason.shift]]){
                const part=element("span");part.style.flexGrow=Math.abs(v);part.title=name+" "+v.toFixed(3);
                bar.append(part);legend.append(document.createTextNode(name+" "+v.toFixed(3)+"　"));
            }
            drawer.append(element("p","该班次预测 "+r.score.toFixed(2)+" 起 ｜ 全场最高 "+r.max_score.toFixed(2)+" 起"),bar,legend,element("p",r.reason.text));
        }
        const svg=document.createElementNS(ns,"svg"),line=document.createElementNS(ns,"polyline");
        svg.setAttribute("viewBox","0 0 280 55");
        const max=Math.max(1,...d.trend.map(x=>x.count));
        line.setAttribute("points",d.trend.map((x,i)=>[4+i*10,50-46*x.count/max].join(",")).join(" "));
        line.setAttribute("fill","none");line.setAttribute("stroke","currentColor");svg.append(line);
        drawer.append(element("h3","近 28 天报案趋势"),svg,element("p",a?"工单 "+stateLabel(a.state)+" ｜ revision "+a.revision:"该格尚无工单"));
        for(const [action,label,from] of actions){
            const b=element("button",label);b.disabled=!a||finalStates.includes(a.state)||(from!=="*"&&a.state!==from);
            b.onclick=async()=>{
                const body={action,expected_revision:a.revision};
                if(action==="DISMISS"){body.reason=prompt("驳回原因");if(!body.reason?.trim())return;}
                if(action==="VERIFY"){
                    const raw=prompt("本次到场持续分钟数");
                    if(raw===null)return;
                    if(!/^\d+$/.test(raw)){alert("请输入非负整数");return;}
                    Object.assign(body,{arrived:true,duration_min:Number(raw),finding:confirm("本次核验有发现吗？")});
                }
                b.disabled=true;
                try{const updated=await api("/api/v1/alerts/"+a.id+"/transition",body);toast(label+"成功 · "+stateLabel(updated.state));}
                catch(e){alert(e.message);}
                await detail(cell,a.id,at,origin);await board();if(window.refreshMap)await window.refreshMap();
            };
            drawer.append(b);
        }
        if(!drawer.open)drawer.showModal();
    }catch(e){alert(e.message);}
}
async function init(){
    const notice=sel("#notice");
    if(notice&&!localStorage.getItem("planning-notice")){
        notice.showModal();notice.onclose=()=>localStorage.setItem("planning-notice","1");
    }
    subscribe();
    await refresh();
    try{
        const k=await api("/api/v1/kpi");
        sel("#kpis").innerHTML=
            '<div class="kpi"><span>今日新建</span><b>'+k.new_today+'</b></div>'+
            '<div class="kpi"><span>待处置</span><b>'+k.pending+'</b></div>'+
            '<div class="kpi"><span>已逾期</span><b>'+k.overdue+'</b></div>'+
            responseKpi(k);
    }catch(e){}
    paintIdentity(await me());
}
let lastRevision="",source,poll,lease,toastTimer,refreshTimer,refreshId=0;
function toast(message){
    const n=sel("#toast");n.textContent=message;n.hidden=false;
    if(n.showPopover && !n.matches(":popover-open"))n.showPopover();
    clearTimeout(toastTimer);toastTimer=setTimeout(()=>{if(n.hidePopover)n.hidePopover();n.hidden=true},3500);
}
async function refresh(polling=false){
    const id=++refreshId,m=await api("/api/v1/meta");
    if(id!==refreshId)return;
    sel("#meta").textContent="数据截至 "+m.data_through+" ｜ 滞后 "+m.lag_days+" 天 ｜ "+(m.demo?"演示推演 ":"预测起点 ")+m.cutoff.replace("T"," ");
    if(polling && lastRevision===m.revision)return;
    lastRevision=m.revision;
    await Promise.all([board(),window.refreshMap?.(m)]);
    if(polling&&!source)subscribe();
}
function queueRefresh(){
    clearTimeout(refreshTimer);refreshTimer=setTimeout(()=>refresh().catch(e=>toast(e.message)),60);
}
function link(ok,note=""){
    const n=sel("#link-state");
    n.textContent=ok?"实时已连接":"实时已断开（轮询中）"+note;
    n.classList.toggle("online",ok);
    if(ok){clearInterval(poll);poll=null}
    else if(!poll)poll=setInterval(()=>refresh(true).catch(()=>{}),15000);
}
function stopDemo(){
    source?.close();source=null;clearTimeout(lease);link(false," · 推演已停止");
    // Consume the stop marker so polling reconnects on the next actual change.
    queueRefresh();
}
function subscribe(){
    const Transport=window[document.body.dataset.transport||"EventSource"];
    if(!Transport){link(false);return}
    source=new Transport("/api/v1/stream");
    source.onopen=()=>link(true);
    source.onerror=()=>link(false);
    for(const kind of ["snapshot","risk","alert"])source.addEventListener(kind,e=>{
        const data=JSON.parse(e.data);
        if(kind==="risk"){
            clearTimeout(lease);
            if(data.demo)lease=setTimeout(stopDemo,Math.max(30000,(data.interval+10)*1000));
            if(!data.initial)toast("数据已更新：cutoff "+data.cutoff.slice(0,16));
        }
        queueRefresh();
    });
    source.addEventListener("watch-stop",stopDemo);
}
document.addEventListener("DOMContentLoaded",()=>init().catch(e=>window.mapError ? window.mapError(e.message) : toast(e.message)));
setInterval(timer,30000);
