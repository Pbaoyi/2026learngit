// Shared helpers. NOTE: `sel` is intentionally not declared here —
// web/app.js already declares it, and two global `const sel` would be a SyntaxError.

async function api(url, body) {
    const response = await fetch(url, body
        ? { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) }
        : {});
    let data = {};
    try { data = await response.json(); } catch { data = {}; }
    if (!response.ok) {
        const error = new Error(data.message || String(response.status));
        error.status = response.status;
        throw error;
    }
    return data;
}

function toast(message, kind) {
    let box = document.getElementById("toast");
    if (!box) {
        box = document.createElement("div");
        box.id = "toast";
        document.body.append(box);
    }
    box.hidden = false;
    box.textContent = message;
    box.className = "toast show " + (kind || "ok");
    clearTimeout(box._timer);
    box._timer = setTimeout(() => {
        box.hidden = true;
        box.textContent = "";
        box.className = "toast";
    }, 2600);
}

async function me() {
    try {
        return (await api("/api/v1/me")).user;
    } catch {
        return null;
    }
}

async function guard(roles) {
    const user = await me();
    if (!user) {
        location.href = "/login.html?next=" + encodeURIComponent(location.pathname);
        throw new Error("需要登录");
    }
    if (user.must_change) {
        location.href = "/password.html";
        throw new Error("需要修改密码");
    }
    if (roles && !roles.includes(user.role)) {
        document.body.innerHTML = '<main><h1>403 权限不足</h1>' +
            '<p>当前角色 <b>' + user.role + '</b> 不能访问此页。</p>' +
            '<p><a href="/">返回工作台</a></p></main>';
        throw new Error("权限不足");
    }
    return user;
}

function paintIdentity(user) {
    const slot = document.querySelector("#who");
    if (!slot || !user) return;
    slot.textContent = user.name + " · " +
        ({ admin: "管理员", dispatcher: "处置", analyst: "分析" }[user.role] || user.role);
    const out = document.querySelector("#logout");
    if (out) out.onclick = async () => {
        await api("/api/v1/logout", {});
        location.href = "/login.html";
    };
}

function fmt(value, digits) {
    return value === null || value === undefined ? "—" : Number(value).toFixed(digits === undefined ? 2 : digits);
}
