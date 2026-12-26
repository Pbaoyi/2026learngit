const showMerged = document.querySelector("#show-merged");
let latestRequest = 0;

function auditActionLabel(action) {
    // Automatic expiry is recorded as EXPIRED by the audit API.
    return actionLabel(action === "EXPIRED" ? "EXPIRE" : action);
}

async function load() {
    const request = ++latestRequest;
    const query = new URLSearchParams();
    const from = document.querySelector("#from").value;
    const to = document.querySelector("#to").value;
    const actor = document.querySelector("#actor").value.trim();
    const action = document.querySelector("#action").value;
    if (from) query.set("from", from + "T00:00:00");
    if (to) query.set("to", to + "T23:59:59");
    if (actor) query.set("actor", actor);
    if (action) query.set("action", action);
    if (showMerged.checked) query.set("include_merged", "1");
    const includesMerged = showMerged.checked || action === "MERGED";
    const data = await api("/api/v1/audit?" + query.toString().replace(/\+/g, "%20"));
    if (request !== latestRequest) return;
    const body = document.querySelector("#log tbody");
    body.replaceChildren();
    for (const row of data.items) {
        const tr = body.insertRow();
        tr.insertCell().textContent = row.at.replace("T", " ");
        tr.insertCell().textContent = row.actor;
        tr.insertCell().textContent = auditActionLabel(row.action);
        tr.insertCell().textContent = stateLabel(row.from_state) + " → " + stateLabel(row.to_state);
        tr.insertCell().textContent = (row.cell || "").slice(-6);
        const detail = tr.insertCell();
        detail.className = "mono";
        const displayDetail = row.detail?.action
            ? { ...row.detail, action: auditActionLabel(row.detail.action) } : row.detail;
        detail.textContent = (JSON.stringify(displayDetail) ?? "—").slice(0, 90);
    }
    const folded = !includesMerged && data.merged_count > 0
        ? `，另有 ${data.merged_count} 条合并记录已折叠` : "";
    document.querySelector("#count").textContent = `共 ${data.items.length} 条（最多 ${data.limit}）${folded}`;
}

showMerged.addEventListener("change", () => load().catch((error) => toast(error.message, "bad")));
document.querySelector("#filters").addEventListener("submit", (event) => {
    event.preventDefault();
    load().catch((error) => toast(error.message, "bad"));
});

(async () => {
    for (const option of document.querySelector("#action").options) {
        if (option.value) option.textContent = auditActionLabel(option.value);
    }
    const user = await guard();
    paintIdentity(user);
    await load();
})();
