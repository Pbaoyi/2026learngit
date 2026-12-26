let ROWS = [];
let USER = null;

function pitChart(counts) {
    const total = counts.reduce((a, b) => a + b, 0) || 1;
    const bars = counts.map((c, i) => 100 * c / total);
    const w = 46, gap = 8, h = 160;
    const width = counts.length * (w + gap) - gap;
    const svg = ['<svg viewBox="0 0 ' + width + ' ' + (h + 30) + '" class="pit">'];
    bars.forEach((v, i) => {
        const bh = Math.min(h, v * h / 20);
        svg.push('<rect x="' + (i * (w + gap)) + '" y="' + (h - bh) + '" width="' + w +
            '" height="' + bh + '" rx="3" fill="#2f6f5e"></rect>');
        svg.push('<text x="' + (i * (w + gap) + w / 2) + '" y="' + (h + 16) +
            '" text-anchor="middle" font-size="10" fill="#4a5d59">' + (i + 1) + '</text>');
        svg.push('<text x="' + (i * (w + gap) + w / 2) + '" y="' + (h - bh - 4) +
            '" text-anchor="middle" font-size="9" fill="#2f6f5e">' + v.toFixed(1) + '</text>');
    });
    const ideal = h - (10 * h / 20);
    svg.push('<line x1="0" y1="' + ideal + '" x2="' + width + '" y2="' + ideal +
        '" stroke="#b9c6c2" stroke-dasharray="4 4"></line>');
    svg.push('</svg>');
    return svg.join('');
}

function showPit(row) {
    const box = document.querySelector("#pit");
    if (!row || !row.pit) { box.innerHTML = '<p class="hint">该版本没有 PIT 记录</p>'; return; }
    box.innerHTML = pitChart(row.pit);
    document.querySelector("#pit-status").textContent =
        row.version + " ｜ PIT 最大偏离 " + fmt(row.pit_max_pp, 2) + " 个百分点（门槛 1.0）";
}

async function activate(version, button) {
    const controls = document.querySelectorAll("#models [data-model-change]");
    for (const control of controls) control.disabled = true;
    button.textContent = "重算中…";
    const endpoint = "/api/v1/models/" + encodeURIComponent(version) + "/activate";
    try {
        let result;
        try {
            result = await api(endpoint, { recompute: true });
        } catch (error) {
            if (error.status !== 409) throw error;
            if (!confirm(error.message + "\n\n仍要强制上线吗？")) return;
            result = await api(endpoint, { recompute: true, force: true });
        }
        toast("已上线并已按新模型重算 · " + result.model_version, "ok");
        await load();
    } catch (error) {
        toast(error.message, "bad");
    } finally {
        button.textContent = "设为上线";
        for (const control of controls) control.disabled = false;
    }
}

async function rollback() {
    try {
        const data = await api("/api/v1/models/rollback/rollback", {});
        toast("已回滚到 " + data.activated, "ok");
        await load();
    } catch (error) {
        toast(error.message, "bad");
    }
}

async function load() {
    const data = await api("/api/v1/models");
    ROWS = data.items;
    document.querySelector("#active-line").textContent =
        "当前上线：" + (data.active || "未设置") + " ｜ 共 " + ROWS.length + " 个版本";
    const body = document.querySelector("#models tbody");
    body.replaceChildren();
    for (const row of ROWS) {
        const tr = document.createElement("tr");
        tr.innerHTML = '<td>' + row.version + '</td><td>' + row.family + '</td><td>' +
            (row.alpha === null ? "—" : fmt(row.alpha, 4)) + '</td><td>' + fmt(row.pai10, 4) +
            '</td><td>' + (row.coverage80 === null ? "—" : (100 * row.coverage80).toFixed(2) + "%") +
            '</td><td>' + (row.active ? '<span class="badge l1">上线中</span>' : "") + '</td>';
        const actions = document.createElement("td");
        if (!row.active) {
            const on = document.createElement("button");
            on.textContent = "设为上线";
            on.dataset.modelChange = "";
            on.onclick = () => activate(row.version, on);
            actions.append(on);
        }
        const pit = document.createElement("button");
        pit.className = "ghost";
        pit.textContent = "PIT";
        pit.onclick = () => showPit(row);
        actions.append(pit);
        const back = document.createElement("button");
        back.className = "ghost";
        back.textContent = "回滚";
        back.dataset.modelChange = "";
        back.onclick = rollback;
        actions.append(back);
        tr.append(actions);
        tr.onclick = (event) => { if (event.target.tagName !== "BUTTON") showPit(row); };
        body.append(tr);
    }
    showPit(ROWS.find((r) => r.active) || ROWS[0]);
}

(async () => {
    USER = await guard(["admin"]);
    paintIdentity(USER);
    await load();
})();
