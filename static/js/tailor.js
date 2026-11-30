// Окно адаптации резюме под вакансию: дифф, уточняющие вопросы, факты и экспорт PDF/MD
import { ic } from "./icons.js";
import { autoFitTextarea, escapeHtml, showToast } from "./ui.js";

export function diffLines(before, after) {
    const a = (before || "").split("\n"), b = (after || "").split("\n");
    const dp = Array.from({ length: a.length + 1 }, () => new Uint16Array(b.length + 1));
    for (let i = a.length - 1; i >= 0; i--)
        for (let j = b.length - 1; j >= 0; j--)
            dp[i][j] = a[i] === b[j] ? dp[i + 1][j + 1] + 1 : Math.max(dp[i + 1][j], dp[i][j + 1]);
    const out = [];
    let i = 0, j = 0;
    while (i < a.length && j < b.length) {
        if (a[i] === b[j]) { out.push({ type: "same", text: a[i] }); i++; j++; }
        else if (dp[i + 1][j] >= dp[i][j + 1]) out.push({ type: "del", text: a[i++] });
        else out.push({ type: "add", text: b[j++] });
    }
    while (i < a.length) out.push({ type: "del", text: a[i++] });
    while (j < b.length) out.push({ type: "add", text: b[j++] });
    return out;
}

export function diffWords(before, after) {
    const a = before.split(/(\s+)/), b = after.split(/(\s+)/);
    const dp = Array.from({ length: a.length + 1 }, () => new Uint16Array(b.length + 1));
    for (let i = a.length - 1; i >= 0; i--)
        for (let j = b.length - 1; j >= 0; j--)
            dp[i][j] = a[i] === b[j] ? dp[i + 1][j + 1] + 1 : Math.max(dp[i + 1][j], dp[i][j + 1]);
    let i = 0, j = 0, del = "", add = "";
    const mark = (w) => /^\s+$/.test(w) ? escapeHtml(w) : `<mark>${escapeHtml(w)}</mark>`;
    while (i < a.length || j < b.length) {
        if (i < a.length && j < b.length && a[i] === b[j]) { del += escapeHtml(a[i]); add += escapeHtml(b[j]); i++; j++; }
        else if (j >= b.length || (i < a.length && dp[i + 1][j] >= dp[i][j + 1])) del += mark(a[i++]);
        else add += mark(b[j++]);
    }
    return [del, add];
}

export function renderResumeDiff(before, after) {
    const sign = { same: " ", del: "−", add: "+" };
    const lines = diffLines(before, after).map(d => ({ ...d, html: escapeHtml(d.text) }));
    for (let k = 0; k < lines.length - 1; k++) {
        if (lines[k].type === "del" && lines[k + 1].type === "add") [lines[k].html, lines[k + 1].html] = diffWords(lines[k].text, lines[k + 1].text);
    }
    return lines.map(d =>
        `<div class="tr-diff-line ${d.type}"><span class="tr-diff-sign">${sign[d.type]}</span><span>${d.html || "&nbsp;"}</span></div>`
    ).join("");
}

export function renderResumeQuestions(container, payload) {
    const places = [{ id: "", header: "О себе" }, ...(payload.blocks || [])];
    container.innerHTML = `
        <p class="tr-note rq-intro">Прежде чем править резюме, ИИ хочет уточнить: по резюме этот опыт у вас может быть, но он не написан.
        Ответы запомнятся и больше не будут спрашиваться — они попадут в резюме вашими словами, без приукрашивания.</p>
        ${(payload.questions || []).map((q, i) => `
            <div class="rq-item" data-index="${i}">
                <div class="rq-req">${escapeHtml(q.requirement)}</div>
                <div class="rq-question">${escapeHtml(q.question)}</div>
                <div class="tr-view-switch rq-choice">
                    <button type="button" class="tr-view" data-choice="yes">Было</button>
                    <button type="button" class="tr-view" data-choice="no">Не было</button>
                    <button type="button" class="tr-view active" data-choice="skip">Пропустить</button>
                </div>
                <div class="rq-details" hidden>
                    <textarea rows="2" placeholder="Где и что именно делали — эти слова попадут в резюме"></textarea>
                    <label class="rq-where">Куда добавить
                        <select>${places.map(p => `<option value="${escapeHtml(p.id)}"${p.id === q.where ? " selected" : ""}>${escapeHtml(p.header)}</option>`).join("")}</select>
                    </label>
                </div>
            </div>`).join("")}`;
    container.querySelectorAll(".rq-item").forEach(item => {
        item.querySelectorAll("[data-choice]").forEach(btn => btn.onclick = () => {
            item.querySelectorAll("[data-choice]").forEach(b => b.classList.toggle("active", b === btn));
            item.querySelector(".rq-details").hidden = btn.dataset.choice !== "yes";
            if (btn.dataset.choice === "yes") item.querySelector("textarea").focus();
        });
    });
    // Пропущенные и «было» без описания не сохраняем — их спросят в следующий раз
    return () => [...container.querySelectorAll(".rq-item")].map(item => {
        const q = payload.questions[+item.dataset.index];
        const choice = item.querySelector("[data-choice].active").dataset.choice;
        const answer = item.querySelector("textarea").value.trim();
        if (choice === "skip" || (choice === "yes" && !answer)) return null;
        return { requirement: q.requirement, question: q.question, answer: choice === "yes" ? answer : "",
                 has_experience: choice === "yes", where: item.querySelector("select").value };
    }).filter(Boolean);
}

export async function renderResumeFacts() {
    const box = document.getElementById("resume-modal-facts");
    const list = document.getElementById("resume-modal-facts-list");
    let facts = [];
    try { facts = (await (await fetch("/api/resume-facts")).json()).facts || []; } catch (e) { /* список не критичен */ }
    box.hidden = !facts.length;
    document.getElementById("resume-modal-facts-title").textContent = `Ваши ответы на уточняющие вопросы: ${facts.length}`;
    list.innerHTML = facts.map(f => `
        <div class="tr-fact">
            <div><b>${escapeHtml(f.requirement)}</b> — ${f.has_experience ? escapeHtml(f.answer) : '<span class="tr-note">не было</span>'}</div>
            <button type="button" class="btn btn-secondary btn-sm" data-key="${escapeHtml(f.key)}" title="Забыть ответ — вопрос зададут снова">${ic("trash")}</button>
        </div>`).join("");
    list.querySelectorAll("[data-key]").forEach(btn => btn.onclick = async () => {
        await fetch(`/api/resume-facts?key=${encodeURIComponent(btn.dataset.key)}`, { method: "DELETE" });
        renderResumeFacts();
    });
}

export function openResumeModal(job, data, onChange, autostart = false) {
    const modal = document.getElementById("resume-modal");
    const content = document.getElementById("resume-modal-content");
    const genBtn = document.getElementById("resume-modal-generate-btn");
    const genIcon = document.getElementById("resume-modal-generate-icon");
    const genText = document.getElementById("resume-modal-generate-text");
    const status = document.getElementById("resume-modal-status");
    const session = String(Date.now());
    modal.dataset.session = session;
    document.getElementById("resume-modal-subtitle").textContent = [job.title, job.company].filter(Boolean).join(" · ");
    let current = data;
    let collectAnswers = null;

    const setIdle = () => {
        genBtn.disabled = false;
        // Перегенерация — второстепенное действие; файлы доступны только при готовом резюме
        const regenerate = Boolean(current && !collectAnswers);
        genBtn.classList.toggle("btn-primary", !regenerate);
        genBtn.classList.toggle("btn-secondary", regenerate);
        modal.querySelectorAll(".resume-file-action").forEach(btn => { btn.hidden = !regenerate; });
        genIcon.innerHTML = ic(collectAnswers ? "check-circle" : current ? "refresh" : "sparkles");
        genText.textContent = collectAnswers ? "Учесть ответы и сгенерировать" : current ? "Сгенерировать заново" : "Сгенерировать";
        status.textContent = collectAnswers ? "Пропущенные вопросы не сохраняются" : current?.provider ? `${current.provider} · ${current.model || ""}` : "";
    };
    const showResult = (res) => {
        current = res;
        collectAnswers = null;
        renderTailoredResume(content, res, job.id);
        onChange(res);
        setIdle();
    };
    const run = async (body) => {
        genBtn.disabled = true;
        genIcon.innerHTML = '<span class="loader"></span>';
        genText.textContent = "Генерирую…";
        status.textContent = body.answers ? "Учитываю ваши ответы и правлю резюме" : "ИИ разбирает требования вакансии";
        try {
            const res = await fetch(`/api/vacancies/${job.id}/tailored-resume`, {
                method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body)
            });
            const out = await res.json().catch(() => ({}));
            if (modal.dataset.session !== session) return;
            if (!res.ok) throw new Error(out.detail || res.status);
            if (out.status === "questions") {
                collectAnswers = renderResumeQuestions(content, out);
                setIdle();
            } else {
                showResult(out);
            }
            renderResumeFacts();
        } catch (e) {
            if (modal.dataset.session !== session) return;
            showToast("Не удалось сгенерировать резюме: " + e.message, "error");
            setIdle();
        }
    };
    genBtn.onclick = () => {
        if (collectAnswers) {
            const answers = collectAnswers();
            run(answers.length ? { answers } : { force: true, skip_questions: true });
        } else {
            run({ force: !!current });
        }
    };
    document.getElementById("resume-modal-close-btn").onclick = () => modal.classList.add("hide");

    if (current) renderTailoredResume(content, current, job.id);
    else content.innerHTML = `<p class="tr-note">ИИ разберёт требования вакансии и спросит про опыт, который у вас может быть, но не написан.
        Потом аккуратно поправит существующее резюме: вынесет нужное вперёд, переставит места работы, добавит смежные навыки — без приписанного опыта.</p>`;
    setIdle();
    renderResumeFacts();
    modal.classList.remove("hide");
    if (autostart) genBtn.click();
}

export function renderTailoredResume(container, data, jobId) {
    const covIcon = { ok: "check-circle", partial: "help", adjacent: "link", missing: "x-circle" };
    const covLabel = { ok: "есть", partial: "частично", adjacent: "смежный навык", missing: "нет" };
    const coverage = (data.coverage || []).map(c => {
        const extra = c.status === "adjacent" ? ` · есть ${c.adjacent_to}` : "";
        const hint = [covLabel[c.status], c.evidence && c.status !== "adjacent" ? `в резюме: ${c.evidence}` : "", c.why].filter(Boolean).join(" — ");
        return `<span class="tr-cov ${c.status}" title="${escapeHtml(hint)}">${ic(covIcon[c.status] || "info")}${escapeHtml(c.requirement + extra)}</span>`;
    }).join("");
    const editHtml = (e, rejected = false) => {
        let body;
        if (e.op === "replace") {
            body = (e.old_text ? `<div class="tr-old">${escapeHtml(e.old_text)}</div>` : "") + `<div class="tr-new">${escapeHtml(e.new_text || "")}</div>`;
        } else if (e.op === "move") {
            body = `<div class="tr-new">${ic("layers")}«${escapeHtml(e.title || e.target_id)}» — на ${e.position} место</div>`;
        } else if (e.op === "add_line") {
            body = `<div class="tr-answer">Ваш ответ: ${escapeHtml(e.answer || "")}</div><div class="tr-new">${ic("plus")}${escapeHtml(e.new_text || "")}</div>`;
        } else {
            body = `<div class="tr-new">${ic("plus")}Навык ${escapeHtml(e.skill || "")}${e.adjacent_to && !e.fact ? ` — смежный с ${escapeHtml(e.adjacent_to)}` : ""}</div>`;
        }
        const reason = rejected ? `Отклонено: ${e.reject_reason}` : e.reason;
        return `<div class="tr-edit ${escapeHtml(e.op || "")}${rejected ? " rejected" : ""}">${body}${reason ? `<div class="tr-reason">${escapeHtml(reason)}</div>` : ""}</div>`;
    };
    const applied = data.applied || [];
    const rejected = data.rejected || [];
    container.innerHTML = `
        ${coverage ? `<div class="tr-label">Требования вакансии${data.used_ai ? " — разбор ИИ, наведите для пояснения" : ""}</div><div class="tr-coverage">${coverage}</div>` : ""}
        <div class="tr-label">Правки к резюме «${escapeHtml(data.base_resume_title || "")}»: ${applied.length}</div>
        <div class="tr-edits">${applied.map(e => editHtml(e)).join("") || '<p class="tr-note">ИИ не нашёл, что улучшить: резюме и так подходит.</p>'}</div>
        ${rejected.length ? `<details class="tr-rejected"><summary>Отклонённые правки: ${rejected.length}</summary><div class="tr-edits">${rejected.map(e => editHtml(e, true)).join("")}</div></details>` : ""}
        ${data.used_ai ? "" : '<p class="tr-note">ИИ недоступен — только перестановка блоков по стеку вакансии.</p>'}
        <div class="tr-label tr-label-row">
            <span>Итоговое резюме${data.edited ? " (с вашими правками)" : ""}</span>
            <span class="tr-view-switch">
                <button type="button" class="tr-view active" data-view="diff">Изменения</button>
                <button type="button" class="tr-view" data-view="edit">Редактировать</button>
            </span>
        </div>
        <div class="tr-diff" id="modal-resume-diff"></div>
        <textarea id="modal-resume-text" hidden rows="12">${escapeHtml(data.markdown || "")}</textarea>`;
    const textEl = container.querySelector("#modal-resume-text");
    const diffEl = container.querySelector("#modal-resume-diff");
    const showDiff = () => {
        diffEl.innerHTML = data.original_markdown ? renderResumeDiff(data.original_markdown, textEl.value)
            : renderResumeDiff(textEl.value, textEl.value);
    };
    showDiff();
    container.querySelectorAll(".tr-view").forEach(btn => btn.onclick = () => {
        const edit = btn.dataset.view === "edit";
        container.querySelectorAll(".tr-view").forEach(b => b.classList.toggle("active", b === btn));
        textEl.hidden = !edit;
        diffEl.hidden = edit;
        if (edit) { autoFitTextarea(textEl); textEl.focus(); } else showDiff();
    });
    let savedText = textEl.value;
    textEl.onblur = async () => {
        if (textEl.value === savedText) return;
        try {
            const res = await fetch(`/api/vacancies/${jobId}/tailored-resume`, {
                method: "PUT", headers: { "Content-Type": "application/json" },
                body: JSON.stringify({ markdown: textEl.value })
            });
            if (res.ok) {
                savedText = textEl.value;
                data.markdown = textEl.value;
                data.edited = true;
            }
        } catch (e) {
            console.error("Tailored resume save error:", e);
        }
    };
    document.getElementById("modal-resume-copy").onclick = async () => {
        try {
            await navigator.clipboard.writeText(textEl.value);
            showToast("Резюме скопировано", "success");
        } catch (e) {
            textEl.select();
            document.execCommand("copy");
        }
    };
    const saveFile = (format, label) => async (ev) => {
        const btn = ev.currentTarget;
        if (textEl.value !== savedText) await textEl.onblur();  // в файл — последняя версия текста
        btn.disabled = true;
        try {
            const res = await fetch(`/api/vacancies/${jobId}/tailored-resume/${format}`, { method: "POST" });
            const out = await res.json().catch(() => ({}));
            if (!res.ok) throw new Error(out.detail || res.status);
            showToast(`${label} сохранён: ${out.path}`, "success");
        } catch (e) {
            showToast(`Не удалось сохранить ${label}: ` + e.message, "error");
        } finally {
            btn.disabled = false;
        }
    };
    document.getElementById("modal-resume-pdf").onclick = saveFile("pdf", "PDF");
    document.getElementById("modal-resume-download").onclick = saveFile("md", "Файл .md");
}
