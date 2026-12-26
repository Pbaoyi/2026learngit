"use strict";

const chatLog = document.getElementById("chat-log");
const askForm = document.getElementById("ask-form");
const askInput = document.getElementById("ask-input");
const askColumns = {
    rank: "排名", cell: "格号", district: "警区", score: "预测（起）",
    lower: "区间下限", upper: "区间上限", shift_start: "班次",
    method: "方案", covered: "覆盖（起）", cluster_id: "簇编号", observed: "观测（起）",
    expected: "期望（起）", p_value: "p 值", version: "版本", family: "模型",
    active: "已上线", pai10: "PAI@10%"
};

function chatElement(parent, tag, text, style) {
    const node = document.createElement(tag);
    node.textContent = text;
    if (style) node.className = style;
    parent.append(node);
    return node;
}

function renderAnswer(bubble, result) {
    bubble.textContent = result.answer;
    const rows = result.data;
    if (Array.isArray(rows) && rows.length && rows.every(row => row && typeof row === "object")) {
        const wrap = chatElement(bubble, "div", "", "ask-table");
        const table = chatElement(wrap, "table", "");
        const header = table.createTHead().insertRow();
        const keys = Object.keys(rows[0]);
        for (const key of keys) chatElement(header, "th", askColumns[key] || key);
        const body = table.createTBody();
        for (const row of rows) {
            const tr = body.insertRow();
            for (const key of keys) {
                let value = row[key];
                if (key === "active") value = value ? "是" : "否";
                if (key === "shift_start") value = value.slice(0, 16).replace("T", " ");
                if (typeof value === "number" && !Number.isInteger(value)) {
                    value = value.toFixed(["pai10", "p_value"].includes(key) ? 4 : 2);
                }
                tr.insertCell().textContent = value ?? "—";
            }
        }
    }
    if (result.sources?.length) chatElement(bubble, "small", "来源：" + result.sources.join("、"));
    const choices = chatElement(bubble, "div", "", "ask-choices");
    for (const question of result.suggestions.slice(0, result.intent ? 3 : 4)) {
        const button = chatElement(choices, "button", question);
        button.type = "button";
        button.addEventListener("click", () => {
            askInput.value = question;
            askForm.requestSubmit();
        });
    }
}

async function askQuestion(question) {
    if (!question.trim() || askForm.querySelector("button").disabled) return;
    chatElement(chatLog, "div", question, "bubble user");
    askInput.value = "";
    const bubble = chatElement(chatLog, "div", "思考中…", "bubble bot");
    chatLog.scrollTop = chatLog.scrollHeight;
    document.querySelectorAll(".chat button").forEach(button => button.disabled = true);
    try {
        const result = await api("/api/v1/ask?q=" + encodeURIComponent(question));
        renderAnswer(bubble, result);
    } catch (error) {
        bubble.classList.add("ask-error");
        bubble.textContent = "提问失败：" + error.message;
    } finally {
        document.querySelectorAll(".chat button").forEach(button => button.disabled = false);
        bubble.scrollIntoView({block: "nearest"});
        askInput.focus({preventScroll: true});
    }
}

me().then(paintIdentity);
askForm.addEventListener("submit", event => {
    event.preventDefault();
    askQuestion(askInput.value);
});
renderAnswer(chatElement(chatLog, "div", "", "bubble bot"), {
    answer: "你好！可以问我本班风险、警区概况、布防方案或数据质量。也可以直接输入格号。",
    suggestions: ["现在最危险的 5 个格子是哪些？", "警区 18 的风险如何？",
                  "12 个单位 800 米怎么布防？", "数据质量怎么样？"]
});
