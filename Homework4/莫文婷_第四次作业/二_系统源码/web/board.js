const NEXT = { TRIGGERED: "ASSIGN", ASSIGNED: "ACKNOWLEDGE", ACKNOWLEDGED: "ARRIVE", ARRIVED: "VERIFY", VERIFIED: "CLOSE" };
const LABEL = { ASSIGN: "分派", ACKNOWLEDGE: "签收", ARRIVE: "到场", VERIFY: "核验", CLOSE: "关闭" };
const BUCKET = { TRIGGERED: "TRIGGERED", ASSIGNED: "ACTIVE", ACKNOWLEDGED: "ACTIVE", ARRIVED: "ARRIVED",
                 VERIFIED: "DONE", CLOSED: "DONE", DISMISSED: "DONE", EXPIRED: "DONE" };
const LEVEL = { 1: "一级", 2: "二级", 3: "三级" };
let USER = null;

// Timestamps are Chicago wall-clock strings. Compare like with like:
// treat "now" as a Chicago wall-clock string too, otherwise the countdown
// is off by the host's UTC offset (5-6 hours).
function chicagoNow() {
    return new Date().toLocaleString("sv-SE", { timeZone: "America/Chicago" }).replace(" ", "T");
}

function minutes(due) {
    const diff = Math.round((Date.parse(due + "Z") - Date.parse(chicagoNow() + "Z")) / 60000);
    return diff < 0 ? "逾期 " + Math.abs(diff) + " 分" : "剩余 " + diff + " 分";
}

async function advance(alert, action) {
    const body = { action, expected_revision: alert.revision };
    if (action === "VERIFY") {
        const raw = prompt("本次到场持续分钟数", "15");
        if (raw === null) return;
        if (!/^\d+$/.test(raw)) { toast("请输入非负整数", "bad"); return; }
        Object.assign(body, { arrived: true, duration_min: Number(raw), finding: confirm("核验有发现吗？") });
    }
    try {
        const updated = await api("/api/v1/alerts/" + alert.id + "/transition", body);
        toast("已更新为 " + stateLabel(updated.state), "ok");
        await render();
    } catch (error) {
        toast(error.message, "bad");
    }
}

async function reassign(alert) {
    const owner = prompt("改派给（用户名或警区号）", alert.owner || "");
    if (!owner) return;
    try {
        await api("/api/v1/alerts/" + alert.id + "/reassign", { owner, reason: "看板改派" });
        toast("已改派给 " + owner, "ok");
        await render();
    } catch (error) {
        toast(error.message, "bad");
    }
}

function card(alert) {
    const node = document.createElement("article");
    node.className = "card lvl" + alert.level;
    node.dataset.alert = alert.id;
    node.innerHTML = '<b>' + alert.cell.slice(-6) + '</b>' +
        '<span class="badge l' + alert.level + '">' + (LEVEL[alert.level] || "") + '</span>' +
        '<span class="due">' + minutes(alert.due_at) + '</span>' +
        '<span class="owner">' + (alert.owner || "—") + '</span>';
    const next = NEXT[alert.state];
    if (next) {
        const button = document.createElement("button");
        button.textContent = LABEL[next];
        button.onclick = () => advance(alert, next);
        node.append(button);
    } else {
        const tag = document.createElement("span");
        tag.className = "state";
        tag.textContent = stateLabel(alert.state);
        node.append(tag);
    }
    if (USER && USER.role === "admin") {
        const move = document.createElement("button");
        move.className = "ghost";
        move.textContent = "改派";
        move.onclick = () => reassign(alert);
        node.append(move);
    }
    return node;
}

async function loadBell() {
    const bell = document.querySelector("#bell");
    const panel = document.querySelector("#bell-panel");
    const count = document.querySelector("#bell-count");
    let items = [];
    try {
        items = (await api("/api/v1/notifications")).items;
    } catch {
        count.textContent = "0";
        return;
    }
    const unread = items.filter((n) => !n.seen).length;
    count.textContent = String(unread);
    bell.classList.toggle("has-unread", unread > 0);
    panel.replaceChildren();
    if (!items.length) {
        const empty = document.createElement("p");
        empty.className = "hint";
        empty.textContent = "暂无通知";
        panel.append(empty);
    }
    for (const note of items.slice(0, 8)) {
        const line = document.createElement("button");
        line.className = "bell-item" + (note.seen ? "" : " unread");
        const label = note.kind === "new_alert" ? "新预警" : "指派";
        line.textContent = label + " · " + (note.payload.cell || "").slice(-6) +
            (note.seen ? "" : " · 未读");
        line.onclick = async () => {
            try { await api("/api/v1/notifications/" + note.id + "/seen", {}); } catch {}
            panel.hidden = true;
            const alertId = note.payload && note.payload.alert_id;
            location.href = "/board.html" +
                (alertId ? "?alert=" + encodeURIComponent(alertId) : "");
        };
        panel.append(line);
    }
}

function wireBell() {
    const bell = document.querySelector("#bell");
    const panel = document.querySelector("#bell-panel");
    bell.onclick = () => {
        panel.hidden = !panel.hidden;
        if (!panel.hidden) loadBell();
    };
    document.addEventListener("click", (event) => {
        if (!panel.contains(event.target) && event.target !== bell) panel.hidden = true;
    });
}

async function render() {
    const status = document.querySelector("#board-status");
    status.textContent = "加载中…";
    const data = await api("/api/v1/alerts");
    const kpi = await api("/api/v1/kpi");
    document.querySelector("#kpis").innerHTML =
        ['<div class="kpi"><span>今日新建</span><b>' + kpi.new_today + '</b></div>',
         '<div class="kpi"><span>待处置</span><b>' + kpi.pending + '</b></div>',
         '<div class="kpi"><span>已逾期</span><b>' + kpi.overdue + '</b></div>',
         responseKpi(kpi)].join("");
    document.querySelectorAll(".col .cards").forEach((box) => box.replaceChildren());
    const counts = {};
    for (const alert of data.items) {
        const column = document.querySelector('.col[data-col="' + (BUCKET[alert.state] || "DONE") + '"] .cards');
        if (!column) continue;
        column.append(card(alert));
        counts[alert.state] = (counts[alert.state] || 0) + 1;
    }
    document.querySelectorAll(".col").forEach((col) => {
        const n = col.querySelectorAll(".card").length;
        col.querySelector("h2").textContent = col.querySelector("h2").textContent.replace(/\s*\(\d+\)$/, "") + " (" + n + ")";
    });
    status.textContent = "共 " + data.items.length + " 条工单";
    await loadBell();
}

(async () => {
    USER = await guard();
    paintIdentity(USER);
    wireBell();
    await render();
    const focus = new URLSearchParams(location.search).get("alert");
    if (focus) {
        const node = document.querySelector('.board .card[data-alert="' + focus + '"]');
        if (node) {
            node.classList.add("focused");
            node.scrollIntoView({ block: "center", behavior: "smooth" });
        }
    }
})();
