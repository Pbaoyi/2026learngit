"use strict";

function dataStatus(status) {
    const badge = document.createElement("span");
    badge.className = "status-" + status;
    badge.textContent = {ok: "正常", warn: "注意", fail: "未达标"}[status] || "未知";
    return badge;
}

function renderCatalog({items, warnings}) {
    const select = importNode("dataset");
    select.replaceChildren();
    for (const item of items.filter(item => item.import)) {
        select.add(new Option(item.name + " · " + item.id + " (" + (item.import.format || "csv") + ")", item.id));
    }
    if (items.some(item => item.import && item.id === "chicago_crime")) select.value = "chicago_crime";
    syncImportControls();
    const body = document.querySelector("#data-catalog tbody");
    body.replaceChildren();
    for (const item of items) {
        const row = body.insertRow();
        row.insertCell().textContent = item.name;
        const source = row.insertCell();
        source.textContent = item.source;
        for (const value of [item.granularity, item.cadence, item.documented_lag_days ?? "—",
            Object.keys(item.quality_gates).length, item.serves.join("、")]) {
            row.insertCell().textContent = value;
        }
    }
    document.querySelector("#catalog-message").textContent =
        warnings.join("；") || (items.length ? "" : "暂无可用资产");
}

function renderQuality({freshness, checks, warnings}) {
    const {cutoff, snapshot_age_days, documented_lag_days, status} = freshness;
    document.querySelector("#meta").replaceChildren(
        `数据截止 ${cutoff} ｜ 快照距今 ${snapshot_age_days} 天 ｜ 新鲜度 `, dataStatus(status));
    const body = document.querySelector("#data-quality tbody");
    body.replaceChildren();
    for (const check of checks) {
        const format = value => check.name.endsWith("_rate")
            ? (value * 100).toFixed(2) + "%"
            : value.toLocaleString("zh-CN") + (check.name === "snapshot_age_days" ? " 天" : "");
        const row = body.insertRow();
        row.insertCell().textContent = check.note || check.name;
        row.insertCell().textContent = format(check.value);
        row.insertCell().textContent = (check.direction === "min" ? "≥ " : "≤ ") + format(check.threshold);
        row.insertCell().append(dataStatus(check.status));
    }
    document.querySelector("#quality-message").textContent =
        warnings.join("；") || (checks.length ? "" : "暂无可用质量门槛");
    if (documented_lag_days != null) {
        document.querySelector("#lag-note").textContent =
            `按芝加哥当地日期计算。报案来源通常滞后 ${documented_lag_days} 天，超过这一时长显示“注意”，超过目录上限显示“未达标”。`;
    }
}

let importAdmin = false;
let importBusy = false;
let stagedItem = null;

function importNode(id) {
    return document.getElementById("import-" + id);
}

function syncImportControls() {
    const blocked = !importAdmin || importBusy;
    const missing = !importNode("dataset").value || !importNode("file").files.length;
    importNode("check").disabled = blocked || missing;
    importNode("stage").disabled = blocked || missing;
    importNode("publish").disabled = blocked || !stagedItem;
    for (const input of importNode("wizard").querySelectorAll("input,select")) {
        input.disabled = importBusy || !importAdmin;
    }
}

me().then(user => {
    paintIdentity(user);
    importAdmin = user?.role === "admin" && !user.must_change;
    importNode("role").textContent = !user ? "请先登录管理员账号。" :
        user.role !== "admin" ? "导入需要管理员（admin）账号登录。" :
        user.must_change ? "请先修改初始密码。" : "";
    syncImportControls();
    loadImports();
});
api("/api/v1/catalog").then(renderCatalog).catch(error => {
    document.querySelector("#catalog-message").textContent = "数据目录加载失败：" + error.message;
});
function loadQuality() {
    api("/api/v1/quality").then(renderQuality).catch(error => {
        document.querySelector("#meta").textContent = "暂时无法获取数据新鲜度";
        document.querySelector("#quality-message").textContent = "数据质量加载失败：" + error.message;
    });
}
loadQuality();

function snapshotLabel(note) {
    return {staging: "暂存", published: "已发布"}[note] || (note || "—");
}

function actionButton(label, handler) {
    const button = document.createElement("button");
    button.type = "button";
    button.textContent = label;
    button.disabled = !importAdmin;
    button.addEventListener("click", handler);
    return button;
}

function refreshAfterChange() {
    loadImports();
    loadQuality();
}

function loadImports() {
    api("/api/v1/imports").then(({items}) => {
        const body = document.querySelector("#data-imports tbody");
        body.replaceChildren();
        for (const item of items) {
            const row = body.insertRow();
            const status = {ok: "完成", empty: "无新增", rejected: "拒收"}[item.status] || item.status;
            for (const value of [item.started_at, item.dataset_id, item.snapshot_at, item.rows_read,
                item.rows_imported, item.rows_duplicate, item.rows_rejected, status,
                snapshotLabel(item.snapshot_note)]) {
                row.insertCell().textContent = value;
            }
            const actions = row.insertCell();
            if (item.snapshot_note === "staging") {
                actions.append(
                    actionButton("发布", () => publishBatch(item)), " ",
                    actionButton("删除", () => discardBatch(item)));
            } else {
                actions.textContent = "—";
            }
        }
        document.querySelector("#imports-message").textContent = items.length ? "" : "暂无接入记录";
    }).catch(error => {
        document.querySelector("#imports-message").textContent = "接入记录加载失败：" + error.message;
    });
}
loadImports();

api("/api/v1/cursors").then(({items}) => {
    const body = document.querySelector("#data-cursors tbody");
    body.replaceChildren();
    for (const item of items) {
        const row = body.insertRow();
        for (const value of [item.dataset_id, item.cursor_field, item.cursor_value, item.updated_at]) {
            row.insertCell().textContent = value;
        }
        row.cells[0].title = item.ds;
    }
    document.querySelector("#cursors-message").textContent = items.length ? "" : "暂无游标";
}).catch(error => {
    document.querySelector("#cursors-message").textContent = "游标加载失败：" + error.message;
});

function importMessage(text, failed = false) {
    const status = importNode("status");
    status.textContent = text;
    status.className = failed ? "status-fail" : "status-ok";
}

function renderRejects(items) {
    const table = importNode("rejects");
    const body = table.tBodies[0];
    body.replaceChildren();
    table.hidden = !items.length;
    for (const item of items) {
        const row = body.insertRow();
        row.insertCell().textContent = item.line_no;
        row.insertCell().textContent = item.reason;
    }
}

function resetImport() {
    stagedItem = null;
    renderRejects([]);
    importMessage("");
    importNode("target").textContent = "";
    syncImportControls();
}

async function uploadImport(dry) {
    if (importBusy || !importAdmin) return;
    resetImport();
    const file = importNode("file").files[0];
    if (!file) return importMessage("请选择文件。", true);
    const limit = importNode("limit");
    if (!limit.checkValidity()) return importMessage("行数必须为正整数。", true);
    const params = new URLSearchParams({dataset: importNode("dataset").value, name: file.name});
    if (dry) params.set("dry_run", "1");
    if (limit.value) params.set("limit", limit.value);
    const snapshot = importNode("snapshot").value.trim();
    if (snapshot) params.set("snapshot_at", snapshot);
    importBusy = true;
    syncImportControls();
    importMessage("正在处理…（大文件可能需要几十秒）");
    try {
        const response = await fetch("/api/v1/import/upload?" + params, {method: "POST", body: file});
        const result = await response.json();
        if (!response.ok) throw new Error(result.message || String(response.status));
        const summary = ["读入 " + result.rows_read, (dry ? "预计写入 " : "写入 ") + result.rows_imported,
            "重复 " + result.rows_duplicate, "拒收 " + result.rows_rejected,
            "快照 " + result.snapshot_at,
            "状态 " + (dry ? result.note : result.note === "staging" ? "staging（未发布，不影响模型）" : result.note)];
        importMessage((dry ? "预检完成（未写库） ｜ " : "") + summary.join(" ｜ "), result.rows_imported === 0);
        renderRejects(result.rejects);
        if (!dry && result.note === "staging" && result.rows_imported > 0) {
            stagedItem = result;
            importNode("target").textContent =
                `待发布：快照 ${result.snapshot_at}（数据集 ${result.dataset_id}，写入 ${result.rows_imported} 行）。` +
                "「发布」只影响这一个快照；其它暂存记录保持原样。";
        }
        if (!dry) {
            importNode("file").value = "";   // 防手滑重复导入：再导同一份要重新选文件
            refreshAfterChange();
        }
    } catch (error) {
        importMessage(error.message, true);
    } finally {
        importBusy = false;
        syncImportControls();
    }
}

async function publishBatch(item) {
    if (importBusy || !importAdmin || !item) return;
    if (!confirm(`发布快照 ${item.snapshot_at}（${item.rows_imported} 行）后，模型与地图会切换到它；` +
            "若这是增量或不完整数据请不要发布。继续？")) return;
    importBusy = true;
    syncImportControls();
    const batch = {batch_id: item.batch_id};
    importMessage("正在发布…");
    try {
        try {
            await api("/api/v1/import/publish", batch);
        } catch (error) {
            if (error.status !== 409) throw error;
            importMessage(error.message, true);
            if (!confirm(error.message + "\n仍要发布？")) return;
            await api("/api/v1/import/publish", {...batch, force: true});
        }
        if (stagedItem && stagedItem.batch_id === item.batch_id) {
            stagedItem = null;
            importNode("target").textContent = "";
        }
        importMessage(`已发布快照 ${item.snapshot_at}。请运行 python run.py infer 与 python run.py alerts 重算预测与预警。`);
        refreshAfterChange();
    } catch (error) {
        importMessage(error.message, true);
    } finally {
        importBusy = false;
        syncImportControls();
    }
}

async function discardBatch(item) {
    if (importBusy || !importAdmin || !item) return;
    const related = item.rows_imported;
    if (!confirm(`将删除快照 ${item.snapshot_at} 的数据与接入记录（写入 ${related} 行；` +
            "共享同一快照的记录会一并删除），且不可恢复。" +
            "\n该快照是暂存状态，不影响当前模型与地图。继续？")) return;
    importBusy = true;
    syncImportControls();
    importMessage("正在删除…");
    try {
        const result = await api("/api/v1/import/discard", {batch_id: item.batch_id});
        if (stagedItem && stagedItem.batch_id === item.batch_id) {
            stagedItem = null;
            importNode("target").textContent = "";
        }
        importMessage(`已删除快照 ${result.snapshot_at}：${result.removed_rows} 行数据、${result.removed_batches} 条接入记录。`);
        refreshAfterChange();
    } catch (error) {
        importMessage(error.message, true);
    } finally {
        importBusy = false;
        syncImportControls();
    }
}

function publishImport() {
    return publishBatch(stagedItem);
}

importNode("wizard").addEventListener("input", resetImport);
importNode("wizard").addEventListener("change", resetImport);
importNode("check").addEventListener("click", () => uploadImport(true));
importNode("stage").addEventListener("click", () => uploadImport(false));
importNode("publish").addEventListener("click", publishImport);
