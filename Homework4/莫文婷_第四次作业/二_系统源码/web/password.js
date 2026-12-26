document.querySelector("#form").addEventListener("submit", async (event) => {
    event.preventDefault();
    const status = document.querySelector("#status");
    try {
        await api("/api/v1/password", {
            old: document.querySelector("#old").value,
            new: document.querySelector("#new").value,
            confirm: document.querySelector("#confirm").value,
        });
        status.textContent = "已保存，正在进入…";
        status.className = "";
        location.href = "/";
    } catch (error) {
        status.textContent = error.message;
        status.className = "error";
    }
});
