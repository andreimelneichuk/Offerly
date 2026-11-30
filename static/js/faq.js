// База ответов профиля кандидата (FAQ)
import { ic } from "./icons.js";
import { PV_EASE, escapeHtml, motionOk, showToast } from "./ui.js";

export async function openProfileAnswersModal() {
    const modal = document.getElementById("profile-answers-modal");
    if (!modal) return;
    modal.classList.remove("hide");
    await loadProfileAnswers();
}

export const FAQ_TEMPLATES = [
    { key: "location_city", label: "Город", hint: "Город проживания / Локация", ph: "Россия, г. Пермь, готов к удалённой работе" },
    { key: "relocation_cities", label: "Релокация", hint: "Города для переезда / релокации", ph: "Москва или Санкт-Петербург при компенсации переезда" },
    { key: "salary_min", label: "Зарплата", hint: "Зарплатные ожидания", ph: "От 150 000 ₽ на руки, в зависимости от задач" },
    { key: "work_format", label: "Формат работы", hint: "Формат работы", ph: "Удалёнка или гибрид" },
    { key: "employment_type", label: "Оформление", hint: "Форма оформления", ph: "ТК РФ, ИП или самозанятость" },
    { key: "it_accreditation", label: "IT-аккредитация", hint: "Критична ли IT-аккредитация работодателя?", ph: "Нет, не критична" },
    { key: "test_task", label: "Тестовое", hint: "Готовность к выполнению тестового задания", ph: "Да, если оно занимает до 2–4 часов" },
    { key: "notice_period", label: "Дата выхода", hint: "Когда готовы выйти на работу?", ph: "Через две недели после оффера" },
    { key: "english_level", label: "Английский", hint: "Уровень английского", ph: "B1: читаю документацию, общаюсь письменно" },
    { key: "business_trips", label: "Командировки", hint: "Готовность к командировкам", ph: "Да, до двух раз в месяц" },
    { key: "candidate_name", label: "Имя", hint: "Имя соискателя (если не указано в резюме)", ph: "Андрей" },
    { key: "candidate_gender", label: "Пол", hint: "Пол соискателя (если не указано в резюме: Мужской или Женский)", ph: "Мужской" },
];
let faqAnswers = [];
const faqTimers = new Map();

export function faqTemplate(key) {
    return FAQ_TEMPLATES.find(t => t.key === key) || null;
}

export function faqKeyFromHint(hint) {
    const map = { а: "a", б: "b", в: "v", г: "g", д: "d", е: "e", ё: "e", ж: "zh", з: "z", и: "i", й: "y", к: "k", л: "l", м: "m", н: "n", о: "o", п: "p", р: "r", с: "s", т: "t", у: "u", ф: "f", х: "h", ц: "c", ч: "ch", ш: "sh", щ: "sch", ы: "y", э: "e", ю: "yu", я: "ya" };
    const base = hint.toLowerCase().split("").map(ch => map[ch] ?? ch).join("")
        .replace(/[^a-z0-9]+/g, "_").replace(/^_+|_+$/g, "").split("_").slice(0, 4).join("_") || "custom";
    let key = base, n = 2;
    while (faqAnswers.some(a => a.key === key)) key = `${base}_${n++}`;
    return key;
}

export function setFaqStatus(text, busy = false) {
    const el = document.getElementById("faq-status");
    if (!el) return;
    el.classList.toggle("busy", busy);
    el.querySelector("span").textContent = text;
}

export async function loadProfileAnswers() {
    const container = document.getElementById("profile-answers-list");
    if (!container) return;
    if (!faqAnswers.length) container.innerHTML = '<div class="pv-empty">Загружаем ответы…</div>';
    try {
        const response = await fetch("/api/user-profile-answers");
        if (!response.ok) throw new Error(String(response.status));
        const data = await response.json();
        faqAnswers = (data.answers || []).map(a => ({ key: a.key, hint: a.question_hint || a.key, answer: a.answer || "" }));
        renderProfileAnswers();
        setFaqStatus("Сохраняется автоматически");
    } catch (e) {
        console.error("Error loading profile answers:", e);
        container.innerHTML = '<div class="pv-empty">Не удалось загрузить ответы. Проверьте, что приложение запущено.</div>';
    }
}

export function renderFaqTemplates() {
    const box = document.getElementById("faq-templates");
    if (!box) return;
    box.innerHTML = '<span class="faq-templates-label">Добавить вопрос</span>';
    FAQ_TEMPLATES.filter(t => !faqAnswers.some(a => a.key === t.key)).forEach(t => {
        const chip = document.createElement("button");
        chip.type = "button";
        chip.className = "pv-chip faq-chip";
        chip.innerHTML = `${ic("plus")}<span>${escapeHtml(t.label)}</span>`;
        chip.title = t.hint;
        chip.addEventListener("click", () => addFaqItem({ key: t.key, hint: t.hint, answer: "" }));
        box.appendChild(chip);
    });
    const custom = document.createElement("button");
    custom.type = "button";
    custom.className = "pv-chip faq-chip faq-chip-custom";
    custom.innerHTML = `${ic("pen")}<span>Свой вопрос</span>`;
    custom.addEventListener("click", () => addFaqItem({ key: "", hint: "", answer: "", custom: true }));
    box.appendChild(custom);
}

export function autosizeFaq(textarea) {
    textarea.style.height = "auto";
    textarea.style.height = `${textarea.scrollHeight + 2}px`;
}

export function createFaqItem(item) {
    const tpl = faqTemplate(item.key);
    const el = document.createElement("div");
    el.className = "faq-item" + (item.answer.trim() ? "" : " empty");
    el.innerHTML = `
        <div class="faq-q">
            ${item.custom && !item.key
                ? '<input type="text" class="faq-q-input" placeholder="Как звучит вопрос? Например: Есть ли у вас ИП?">'
                : `<span class="faq-q-text">${escapeHtml(item.hint)}</span>`}
            <span class="faq-key">${escapeHtml(item.key)}</span>
            <span class="faq-item-status"></span>
            <button type="button" class="pdm-icon-btn pdm-danger faq-del" title="Удалить вопрос" aria-label="Удалить вопрос">${ic("trash")}</button>
        </div>
        <textarea class="faq-a" rows="1" placeholder="${escapeHtml(tpl ? tpl.ph : "Ваш ответ работодателю")}"></textarea>`;
    const textarea = el.querySelector(".faq-a");
    const hintInput = el.querySelector(".faq-q-input");
    const status = el.querySelector(".faq-item-status");
    textarea.value = item.answer;

    const save = async () => {
        faqTimers.delete(el);
        if (hintInput) item.hint = hintInput.value.trim();
        item.answer = textarea.value.trim();
        if (!item.hint) {
            if (item.answer) status.textContent = "Сначала сформулируйте вопрос";
            return;
        }
        if (!item.key) {
            item.key = faqKeyFromHint(item.hint);
            el.querySelector(".faq-key").textContent = item.key;
        }
        status.textContent = "Сохраняю…";
        setFaqStatus("Сохраняю…", true);
        try {
            const res = await fetch("/api/user-profile-answers", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({ key: item.key, question_hint: item.hint, answer: item.answer }),
            });
            if (!res.ok) throw new Error(String(res.status));
            status.textContent = "Сохранено";
            el.classList.toggle("empty", !item.answer);
            if (!faqTimers.size) setFaqStatus("Все изменения сохранены");
            setTimeout(() => { if (status.textContent === "Сохранено") status.textContent = ""; }, 1600);
        } catch (e) {
            console.error("Error saving profile answer:", e);
            status.textContent = "Не сохранилось";
            setFaqStatus("Не удалось сохранить — проверьте соединение");
        }
    };
    const schedule = () => {
        clearTimeout(faqTimers.get(el));
        faqTimers.set(el, setTimeout(save, 700));
        status.textContent = "";
        setFaqStatus("Есть несохранённые правки…", true);
    };
    const flush = () => {
        if (!faqTimers.has(el)) return;
        clearTimeout(faqTimers.get(el));
        save();
    };
    textarea.addEventListener("input", () => { autosizeFaq(textarea); schedule(); });
    textarea.addEventListener("blur", flush);
    if (hintInput) {
        hintInput.addEventListener("input", schedule);
        hintInput.addEventListener("blur", flush);
    }

    el.querySelector(".faq-del").addEventListener("click", async () => {
        const label = item.hint || "этот вопрос";
        if (item.answer && !(await showConfirm(`Удалить ответ на «${label}»?`))) return;
        clearTimeout(faqTimers.get(el));
        faqTimers.delete(el);
        if (item.key) {
            try {
                const res = await fetch(`/api/user-profile-answers/${encodeURIComponent(item.key)}`, { method: "DELETE" });
                if (!res.ok) throw new Error(String(res.status));
            } catch (e) {
                console.error("Error deleting answer:", e);
                showToast("Не удалось удалить ответ", "error");
                return;
            }
        }
        faqAnswers = faqAnswers.filter(a => a !== item);
        const done = () => { renderProfileAnswers(); };
        if (!motionOk()) return done();
        el.style.overflow = "hidden";
        el.animate([{ height: `${el.offsetHeight}px`, opacity: 1 }, { height: "0px", opacity: 0, paddingTop: 0, paddingBottom: 0 }],
            { duration: 240, easing: PV_EASE, fill: "forwards" }).finished.then(done);
    });
    return el;
}

export function renderProfileAnswers() {
    const container = document.getElementById("profile-answers-list");
    if (!container) return;
    renderFaqTemplates();
    container.innerHTML = "";
    if (!faqAnswers.length) {
        container.innerHTML = '<div class="pv-empty">Пока пусто. Добавьте частые вопросы чипами выше — ИИ будет отвечать на них за вас.</div>';
        return;
    }
    const filled = faqAnswers.filter(a => a.answer.trim());
    const empty = faqAnswers.filter(a => !a.answer.trim());
    filled.forEach(item => container.appendChild(createFaqItem(item)));
    if (empty.length) {
        const label = document.createElement("div");
        label.className = "pv-group-label";
        label.textContent = `Не заполнены · ${empty.length} — ИИ ответит на них сам или пропустит`;
        container.appendChild(label);
        empty.forEach(item => container.appendChild(createFaqItem(item)));
    }
    requestAnimationFrame(() => container.querySelectorAll(".faq-a").forEach(autosizeFaq));
}


export function addFaqItem(item) {
    faqAnswers.unshift(item);
    const container = document.getElementById("profile-answers-list");
    renderFaqTemplates();
    if (!container) return;
    if (container.querySelector(".pv-empty")) container.innerHTML = "";
    const el = createFaqItem(item);
    container.prepend(el);
    autosizeFaq(el.querySelector(".faq-a"));
    if (motionOk()) {
        el.animate([{ opacity: 0, transform: "translateY(-6px)" }, { opacity: 1, transform: "none" }], { duration: 260, easing: PV_EASE });
    }
    container.closest(".settings-body").scrollTo({ top: 0, behavior: "smooth" });
    (el.querySelector(".faq-q-input") || el.querySelector(".faq-a")).focus();
}
