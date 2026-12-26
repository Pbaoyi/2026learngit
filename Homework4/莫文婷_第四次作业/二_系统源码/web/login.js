document.querySelector("#form").addEventListener("submit", async (event) => {
    event.preventDefault();
    const button = document.querySelector("#submit");
    const status = document.querySelector("#status");
    button.disabled = true;
    status.textContent = "登录中…";
    try {
        const data = await api("/api/v1/login", {
            name: document.querySelector("#name").value.trim(),
            password: document.querySelector("#password").value,
        });
        const next = new URLSearchParams(location.search).get("next");
        location.href = data.user.must_change ? "/password.html" : (next || "/");
    } catch (error) {
        status.textContent = error.message;
        status.className = "error";
        button.disabled = false;
    }
});
