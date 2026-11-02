// Токен приложения: сервер выдаёт его в index.html и требует в каждом запросе к /api/*
(function installAppTokenFetch() {
    const meta = document.querySelector('meta[name="app-token"]');
    const token = meta ? meta.getAttribute("content") : "";
    const nativeFetch = window.fetch.bind(window);
    window.fetch = (input, init = {}) => {
        const url = typeof input === "string" ? input : (input && input.url) || "";
        const isApi = url.startsWith("/api/") || url.startsWith(`${window.location.origin}/api/`);
        if (!isApi || !token) return nativeFetch(input, init);
        const headers = new Headers(init.headers || (input instanceof Request ? input.headers : undefined));
        headers.set("X-App-Token", token);
        return nativeFetch(input, { ...init, headers });
    };
})();

// Иконки интерфейса: один набор контурных SVG, цвет берут от текста (currentColor).
// Спрайт вставляется в начало <body>, разметка ссылается на него через <use href="#i-имя">.
const ICON_PATHS = {
    list: '<path d="M8 6h13M8 12h13M8 18h13M3 6h.01M3 12h.01M3 18h.01"/>',
    "check-circle": '<circle cx="12" cy="12" r="10"/><path d="m9 12 2 2 4-4"/>',
    "x-circle": '<circle cx="12" cy="12" r="10"/><path d="m15 9-6 6M9 9l6 6"/>',
    help: '<circle cx="12" cy="12" r="10"/><path d="M9.1 9a3 3 0 0 1 5.8 1c0 2-3 3-3 3M12 17h.01"/>',
    info: '<circle cx="12" cy="12" r="10"/><path d="M12 16v-4M12 8h.01"/>',
    alert: '<path d="m21.7 18-8-14a2 2 0 0 0-3.4 0l-8 14A2 2 0 0 0 4 21h16a2 2 0 0 0 1.7-3"/><path d="M12 9v4M12 17h.01"/>',
    ban: '<circle cx="12" cy="12" r="10"/><path d="m4.9 4.9 14.2 14.2"/>',
    send: '<path d="m22 2-7 20-4-9-9-4z"/><path d="M22 2 11 13"/>',
    refresh: '<path d="M3 12a9 9 0 1 0 9-9 9.75 9.75 0 0 0-6.74 2.74L3 8"/><path d="M3 3v5h5"/>',
    sync: '<path d="M21 12a9 9 0 1 1-9-9c2.52 0 4.93 1 6.74 2.74L21 8"/><path d="M21 3v5h-5"/>',
    zap: '<path d="M13 2 3 14h9l-1 8 10-12h-9l1-8z"/>',
    sparkles: '<path d="m12 3 1.9 5.1L19 10l-5.1 1.9L12 17l-1.9-5.1L5 10l5.1-1.9z"/><path d="M19 3v4M17 5h4M5 17v4M3 19h4"/>',
    flask: '<path d="M9 3h6M10 3v6L4.6 18.5A1.7 1.7 0 0 0 6 21h12a1.7 1.7 0 0 0 1.4-2.5L14 9V3M7.5 15h9"/>',
    clipboard: '<rect x="8" y="2" width="8" height="4" rx="1"/><path d="M16 4h2a2 2 0 0 1 2 2v14a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2V6a2 2 0 0 1 2-2h2M12 11h4M12 16h4M8 11h.01M8 16h.01"/>',
    settings: '<circle cx="12" cy="12" r="3"/><path d="M19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 1 1-2.83 2.83l-.06-.06a1.65 1.65 0 0 0-1.82-.33 1.65 1.65 0 0 0-1 1.51V21a2 2 0 1 1-4 0v-.09A1.65 1.65 0 0 0 9 19.4a1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 1 1-2.83-2.83l.06-.06A1.65 1.65 0 0 0 4.68 15a1.65 1.65 0 0 0-1.51-1H3a2 2 0 1 1 0-4h.09A1.65 1.65 0 0 0 4.6 9a1.65 1.65 0 0 0-.33-1.82l-.06-.06a2 2 0 1 1 2.83-2.83l.06.06A1.65 1.65 0 0 0 9 4.68a1.65 1.65 0 0 0 1-1.51V3a2 2 0 1 1 4 0v.09a1.65 1.65 0 0 0 1 1.51 1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 1 1 2.83 2.83l-.06.06A1.65 1.65 0 0 0 19.4 9a1.65 1.65 0 0 0 1.51 1H21a2 2 0 1 1 0 4h-.09a1.65 1.65 0 0 0-1.51 1z"/>',
    stop: '<rect x="6" y="6" width="12" height="12" rx="2"/>',
    building: '<rect x="4" y="2" width="16" height="20" rx="2"/><path d="M9 22v-4h6v4M8 6h.01M12 6h.01M16 6h.01M8 10h.01M12 10h.01M16 10h.01M8 14h.01M12 14h.01M16 14h.01"/>',
    layers: '<path d="m12 2 10 5-10 5L2 7z"/><path d="m2 17 10 5 10-5M2 12l10 5 10-5"/>',
    phone: '<path d="M22 16.9v3a2 2 0 0 1-2.2 2 19.8 19.8 0 0 1-8.6-3.1 19.5 19.5 0 0 1-6-6A19.8 19.8 0 0 1 2.1 4.2 2 2 0 0 1 4.1 2h3a2 2 0 0 1 2 1.7c.1 1 .4 1.9.7 2.8a2 2 0 0 1-.5 2.1L8.1 9.9a16 16 0 0 0 6 6l1.3-1.3a2 2 0 0 1 2.1-.4c.9.3 1.8.6 2.8.7a2 2 0 0 1 1.7 2Z"/>',
    clock: '<circle cx="12" cy="12" r="10"/><path d="M12 6v6l4 2"/>',
    target: '<circle cx="12" cy="12" r="10"/><circle cx="12" cy="12" r="6"/><circle cx="12" cy="12" r="2"/>',
    pin: '<path d="M20 10c0 6-8 12-8 12s-8-6-8-12a8 8 0 0 1 16 0Z"/><circle cx="12" cy="10" r="3"/>',
    mail: '<rect x="2" y="4" width="20" height="16" rx="2"/><path d="m22 7-10 5L2 7"/>',
    chart: '<path d="M3 3v18h18M7 16v-4M12 16V8M17 16v-7"/>',
    plus: '<path d="M12 5v14M5 12h14"/>',
    gauge: '<path d="m12 14 4-4M3.34 19a10 10 0 1 1 17.32 0"/>',
    save: '<path d="M19 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h11l5 5v11a2 2 0 0 1-2 2z"/><path d="M17 21v-8H7v8M7 3v5h8"/>',
    pen: '<path d="M12 20h9"/><path d="M16.5 3.5a2.1 2.1 0 0 1 3 3L7 19l-4 1 1-4Z"/>',
    trash: '<path d="M3 6h18M19 6v14a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V6M8 6V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2"/>',
    link: '<path d="M10 13a5 5 0 0 0 7.54.54l3-3a5 5 0 0 0-7.07-7.07l-1.72 1.71"/><path d="M14 11a5 5 0 0 0-7.54-.54l-3 3a5 5 0 0 0 7.07 7.07l1.71-1.71"/>',
    key: '<circle cx="7.5" cy="15.5" r="5.5"/><path d="m21 2-9.6 9.6M15.5 7.5l3 3L22 7l-3-3"/>',
    search: '<circle cx="11" cy="11" r="8"/><path d="m21 21-4.3-4.3"/>',
    bulb: '<path d="M9 18h6M10 22h4M15.1 14c.2-1 .7-1.7 1.4-2.5A4.7 4.7 0 0 0 18 8 6 6 0 0 0 6 8c0 1 .2 2.2 1.5 3.5.7.8 1.2 1.5 1.4 2.5"/>',
    eye: '<path d="M2 12s3-7 10-7 10 7 10 7-3 7-10 7-10-7-10-7Z"/><circle cx="12" cy="12" r="3"/>',
    lock: '<rect x="3" y="11" width="18" height="11" rx="2"/><path d="M7 11V7a5 5 0 0 1 10 0v4"/>',
    copy: '<rect x="9" y="9" width="13" height="13" rx="2"/><path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1"/>',
    file: '<path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><path d="M14 2v6h6M16 13H8M16 17H8M10 9H8"/>',
    cpu: '<rect x="4" y="4" width="16" height="16" rx="2"/><rect x="9" y="9" width="6" height="6"/><path d="M15 2v2M15 20v2M2 15h2M2 9h2M20 15h2M20 9h2M9 2v2M9 20v2"/>',
    calendar: '<rect x="3" y="4" width="18" height="18" rx="2"/><path d="M16 2v4M8 2v4M3 10h18"/>',
    archive: '<rect x="2" y="3" width="20" height="5" rx="1"/><path d="M4 8v11a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8M10 12h4"/>',
    grip: '<path d="M9 5h.01M9 12h.01M9 19h.01M15 5h.01M15 12h.01M15 19h.01"/>',
    chevron: '<path d="m6 9 6 6 6-6"/>',
    external: '<path d="M15 3h6v6M10 14 21 3M18 13v6a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h6"/>',
    wallet: '<path d="M19 7V5a2 2 0 0 0-2-2H5a2 2 0 0 0 0 4h14a2 2 0 0 1 2 2v10a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V5"/><path d="M17 14h.01"/>',
    telegram: '<path d="m21.5 3-19 8.2c-1.3.5-1.3 1.3-.2 1.6l4.9 1.5 1.7 5.3c.2.6.5.6.8.3l2.5-2.4 5.2 3.8c1 .5 1.6.3 1.9-.8l3.4-16c.3-1.4-.5-2-1.2-1.5zM8.8 13.9l9.6-6.1c.5-.3.9-.1.5.2l-8 7.3-.3 3.6-1.8-5z" fill="currentColor" stroke="none"/>',
    globe: '<circle cx="12" cy="12" r="10"/><path d="M2 12h20M12 2a15.3 15.3 0 0 1 4 10 15.3 15.3 0 0 1-4 10 15.3 15.3 0 0 1-4-10 15.3 15.3 0 0 1 4-10z"/>',
    user: '<circle cx="12" cy="7" r="4"/><path d="M5 21v-2a7 7 0 0 1 14 0v2"/>',
};

function ic(name, cls = "") {
    return `<svg class="ic${cls ? " " + cls : ""}" aria-hidden="true"><use href="#i-${name}"/></svg>`;
}

(function installIconSprite() {
    const symbols = Object.entries(ICON_PATHS)
        .map(([name, body]) => `<symbol id="i-${name}" viewBox="0 0 24 24">${body}</symbol>`)
        .join("");
    document.body.insertAdjacentHTML("afterbegin",
        `<svg xmlns="http://www.w3.org/2000/svg" style="position:absolute;width:0;height:0;overflow:hidden" aria-hidden="true">${symbols}</svg>`);
})();

// Метка провайдера ИИ: первая буква названия в кружке вместо эмодзи
function providerMark(p, cls = "") {
    const name = providerCleanName(p);
    return `<span class="pv-mark${cls ? " " + cls : ""}">${escapeHtml((name[0] || "?").toUpperCase())}</span>`;
}

function providerCleanName(p) {
    return (p && (p.name || "").replace(/^[\p{Extended_Pictographic}☀-➿️\s]+/u, "").trim()) || (p && (p.name || p.id)) || "";
}

// Глобальное состояние
let currentJobs = [];
let userSettings = {};
let isPolling = false;
let pollInterval = null;
let statusInterval = null;
let currentFilter = "all";
let currentOffset = 0;
const itemsPerPage = 50;

// Единые провайдеры и модели
let unifiedProvidersMap = {}; // provider_id -> provider object
let vacancyModalRefit = null;
let loadMoreWrapperEl = null; // «Показать ещё» живёт в конце списка; список перерисовывается через innerHTML — держим ссылку // пересчёт раскладки письма/разбора открытой модалки вакансии
let cachedCatalogModels = []; // all models for catalog
let currentCatalogProviderFilter = "all";
let currentDetailProviderId = null;
let currentDetailKeys = [];
let currentDetailKeysData = []; // [{ key, masked, status, reason, detail, latency_ms }]
let expandedProviderId = null; // провайдер, чья строка раскрыта в окне настроек
const motionOk = () => !window.matchMedia("(prefers-reduced-motion: reduce)").matches;

let currentDetailIsCustom = false;

// Универсальный парсер API ключей (очищает от кавычек, скобок, поддерживает JSON-массивы и списки через запятую)
// Сохранённые ключи сервер отдаёт только в маскированном виде; открыть или скопировать их нельзя
function isMaskedKey(key) {
    return String(key || "").includes("•");
}

// Статус ключа с сервера ("ok"/"error" + reason) → состояние бейджа в модалке провайдера
const RATE_LIMIT_REASONS = ["rate_limit_or_quota", "rate_limited", "quota_exceeded"];
function normalizeKeyStatus(status, reason) {
    if (status === "rate_limited" || RATE_LIMIT_REASONS.includes(reason)) return "rate_limited";
    if (status === "ok" || status === "valid") return "valid";
    if (status === "error" || status === "invalid") return "error";
    return "untested";
}

// Та же маска, что у сервера (database.mask_api_key): по ней сопоставляются статусы ключей
function maskApiKey(key) {
    const k = String(key || "").trim();
    if (!k || isMaskedKey(k)) return k;
    if (k.length <= 10) return k.length >= 4 ? `${k.slice(0, 2)}••••••••${k.slice(-2)}` : "••••••••";
    return `${k.slice(0, 6)}••••••••${k.slice(-4)}`;
}

function parseKeysList(raw) {
    if (!raw) return [];
    if (Array.isArray(raw)) {
        const res = [];
        raw.forEach(item => {
            if (Array.isArray(item)) {
                res.push(...parseKeysList(item));
            } else if (typeof item === 'string') {
                const s = item.trim();
                if (s.startsWith("[") && s.endsWith("]")) {
                    try {
                        const parsed = JSON.parse(s);
                        if (Array.isArray(parsed)) {
                            res.push(...parseKeysList(parsed));
                            return;
                        }
                    } catch (e) {}
                }
                const cleaned = s.replace(/^["'\[]+|["'\]]+$/g, '').trim();
                if (cleaned && !cleaned.toLowerCase().includes("your_")) {
                    res.push(cleaned);
                }
            }
        });
        return Array.from(new Set(res));
    }
    const str = String(raw).trim();
    if (str.startsWith("[") && str.endsWith("]")) {
        try {
            const parsed = JSON.parse(str);
            if (Array.isArray(parsed)) {
                return parseKeysList(parsed);
            }
        } catch (e) {}
    }
    const parts = str.split(/[\n,;]+/);
    const res = [];
    parts.forEach(p => {
        const cleaned = p.trim().replace(/^["'\[]+|["'\]]+$/g, '').trim();
        if (cleaned && !cleaned.toLowerCase().includes("your_")) {
            res.push(cleaned);
        }
    });
    return Array.from(new Set(res));
}

// Инициализация при загрузке
document.addEventListener("DOMContentLoaded", () => {
    initApp();
    initLiquidGlassInteractivity();
});

// ===== Площадка (hh.ru / Хабр Карьера) и оформление =====
const PLATFORM_UI = {
    hh: {
        name: "hh.ru",
        login: "Войти в hh.ru",
        user: "Пользователь hh.ru",
        resumeLabel: "Резюме",
        queries: "Пусто — все рекомендации hh.ru",
        quick: "Вставьте ссылку на вакансию hh.ru — ИИ разберёт её и напишет письмо",
        vacancyUrl: id => `https://hh.ru/vacancy/${id}`,
    },
    hirify: {
        name: "Hirify",
        login: "Войти в Hirify",
        user: "Пользователь Hirify",
        resumeLabel: "Профиль",
        queries: "Пусто — общая лента Hirify",
        quick: "Вставьте ссылку на вакансию hirify.me — ИИ разберёт её и напишет письмо",
        vacancyUrl: id => `https://hirify.me/jobs/${String(id).replace(/^hirify_/, "")}`,
    },
    habr: {
        name: "Хабр Карьера",
        login: "Войти через Хабр",
        user: "Пользователь Хабра",
        resumeLabel: "Профиль",
        queries: "Пусто — по навыкам профиля",
        quick: "Вставьте ссылку на вакансию career.habr.com — ИИ разберёт её и напишет письмо",
        vacancyUrl: id => `https://career.habr.com/vacancies/${String(id).replace(/^habr_/, "")}`,
    },
};
let currentPlatform = ["habr", "hirify"].includes(document.documentElement.dataset.platform) ? document.documentElement.dataset.platform : "hh";
let platformSwitching = false;

function pfUi(platform = currentPlatform) {
    return PLATFORM_UI[platform] || PLATFORM_UI.hh;
}

// Ссылка на вакансию по её id: у вакансий Хабра id с префиксом habr_
function vacancyUrl(id) {
    const site = Object.keys(PLATFORM_UI).find(p => p !== "hh" && String(id).startsWith(`${p}_`)) || "hh";
    return pfUi(site).vacancyUrl(id);
}

// Источники агрегатора Hirify
const HIRIFY_SOURCES = {
    hh: { title: "HeadHunter", cls: "source-hh", icon: "building" },
    telegram: { title: "Telegram", cls: "source-telegram", icon: "telegram" },
    "ru-global": { title: "Ru-global", cls: "source-ru_global", icon: "globe" },
    "ru_global": { title: "Ru-global", cls: "source-ru_global", icon: "globe" },
    global: { title: "Global", cls: "source-global", icon: "globe" },
    ru: { title: "Российские", cls: "source-ru", icon: "building" },
    hirify_recruiter: { title: "Hirify", cls: "source-hirify", icon: "user" },
    hirify: { title: "Hirify", cls: "source-hirify", icon: "sparkles" },
};

function getSourceMeta(source) {
    if (!source) return null;
    const raw = String(source).trim().toLowerCase();
    if (HIRIFY_SOURCES[raw]) return HIRIFY_SOURCES[raw];
    const norm = raw.replace(/_/g, "-");
    if (HIRIFY_SOURCES[norm]) return HIRIFY_SOURCES[norm];
    if (raw.includes("tg") || raw.includes("telegram")) return HIRIFY_SOURCES.telegram;
    if (raw.includes("hh") || raw.includes("headhunter")) return HIRIFY_SOURCES.hh;
    if (raw.includes("ru-global") || raw.includes("ru_global")) return HIRIFY_SOURCES["ru-global"];
    if (raw.includes("global")) return HIRIFY_SOURCES.global;
    if (raw.includes("hirify")) return HIRIFY_SOURCES.hirify;
    return { title: source, cls: "source-ru", icon: "globe" };
}

// Типы контакта вакансии: определяет сервер по содержимому контактов, вакансия может иметь несколько
const CONTACT_TYPE_META = {
    direct: { title: "Отклик на сайте", icon: "send" },
    telegram: { title: "Telegram", icon: "telegram" },
    email: { title: "Почта", icon: "mail" },
    link: { title: "Ссылка", icon: "external" },
    phone: { title: "Телефон", icon: "phone" },
    hidden: { title: "Контакт скрыт", icon: "eye" },
    none: { title: "Контакт недоступен", icon: "x-circle" },
};

// Фильтр списка по типам контакта: выбор запоминается в браузере
const CONTACT_FILTER_KEY = "hirify_contact_filter";
const contactFilter = loadContactFilter();
let sourceSettings = {};
let lastContactCounts = {};
let lastStatusTotal = 0;

function loadContactFilter() {
    try {
        const saved = JSON.parse(localStorage.getItem(CONTACT_FILTER_KEY) || "[]");
        return new Set(saved.filter(t => CONTACT_TYPE_META[t]));
    } catch (e) {
        return new Set();
    }
}

function saveContactFilter() {
    try {
        localStorage.setItem(CONTACT_FILTER_KEY, JSON.stringify([...contactFilter]));
    } catch (e) {}
}

function isApplyableSource(key) {
    return sourceSettings[key] ? sourceSettings[key].applicable : ["hh", "hirify"].includes(key);
}

// Типы контакта для запроса /api/jobs; пустой список — без фильтра
function activeContactTypes() {
    return currentPlatform === "hirify" ? [...contactFilter] : [];
}

async function loadSourceSettings() {
    try {
        const response = await fetch("/api/sources");
        if (!response.ok) return;
        const { sources } = await response.json();
        sourceSettings = Object.fromEntries(sources.map(s => [s.key, s]));
    } catch (e) {}
}

// statusTotal — все вакансии под текущим статусом; вакансия с двумя контактами считается в обоих чипах
function renderContactChips(counts, statusTotal = lastStatusTotal) {
    lastContactCounts = counts || {};
    lastStatusTotal = statusTotal;
    const box = document.getElementById("contact-chips");
    if (!box) return;
    const chip = (key, label, icon, count, active) =>
        `<button type="button" class="contact-chip${active ? " active" : ""}" data-type="${key}">` +
        `${icon ? ic(icon) : ""}${escapeHtml(label)} <span class="n">${count}</span></button>`;
    const keys = Object.keys(CONTACT_TYPE_META).filter(k => lastContactCounts[k] || contactFilter.has(k));
    box.innerHTML = chip("", "Все", "", statusTotal, !contactFilter.size) + keys.map(k =>
        chip(k, CONTACT_TYPE_META[k].title, CONTACT_TYPE_META[k].icon, lastContactCounts[k] || 0, contactFilter.has(k))
    ).join("");
}

function reloadForContactFilter() {
    saveContactFilter();
    renderContactChips(lastContactCounts);
    renderSkeletons();
    loadJobs(true);
}

// Решение о прямом отклике принимает сервер (can_apply); старые записи без флага — только вручную
function canAutoApply(job, contactsObj) {
    if (currentPlatform !== "hirify") return true;
    const flag = contactsObj && contactsObj.can_apply !== undefined ? contactsObj.can_apply : job.can_apply;
    return Boolean(flag);
}

function getContactBadgesHtml(types) {
    return (types || []).map(t => {
        const meta = CONTACT_TYPE_META[t];
        return meta ? `<span class="source-tag contact-tag-${t}" title="Контакт: ${escapeHtml(meta.title)}">${ic(meta.icon)} ${escapeHtml(meta.title)}</span>` : "";
    }).join("");
}

function getSourceBadgeHtml(source) {
    const meta = getSourceMeta(source);
    if (!meta) return "";
    return `<span class="source-tag ${meta.cls}" title="Источник: ${escapeHtml(meta.title)}">${ic(meta.icon)} ${escapeHtml(meta.title)}</span>`;
}

function parseContacts(raw) {
    if (!raw) return null;
    if (typeof raw === "object") return raw;
    try {
        return JSON.parse(raw);
    } catch (e) {
        return null;
    }
}

const CONTACT_ICONS = { telegram: "telegram", email: "mail", link: "external", phone: "phone" };

// Ссылки открывает сервер: window.open в окне pywebview ничего не делает
async function openExternal(url) {
    const response = await fetch("/api/open-url", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ url })
    });
    if (!response.ok) {
        const result = await response.json().catch(() => ({}));
        throw new Error(result.detail || "неизвестная ошибка");
    }
}

// Контакты рекрутера одним списком: Telegram, затем почта, ссылки на анкеты и телефоны
function contactEntries(contactsObj) {
    if (!contactsObj) return [];
    const pick = (list, kind) => (Array.isArray(list) ? list : [])
        .filter(c => c && c.value && c.url)
        .filter(c => kind !== "link" || /^https?:\/\//i.test(c.url))
        .map(c => ({ kind, value: c.value, url: c.url }));
    return [
        ...pick(contactsObj.telegram, "telegram"),
        ...pick(contactsObj.emails, "email"),
        ...pick(contactsObj.links, "link"),
        ...pick(contactsObj.phones, "phone"),
    ];
}

// Бегунок сегментного переключателя переезжает под активную кнопку
function moveSegThumb(seg) {
    const btn = seg && seg.querySelector("button.active");
    const thumb = seg && seg.querySelector(".seg-thumb");
    if (!btn || !thumb || !btn.offsetWidth) return;
    thumb.style.width = `${btn.offsetWidth}px`;
    thumb.style.transform = `translateX(${btn.offsetLeft}px)`;
}

function allSegs() {
    return document.querySelectorAll(".seg");
}

function applyPlatform(platform) {
    currentPlatform = PLATFORM_UI[platform] ? platform : "hh";
    document.documentElement.dataset.platform = currentPlatform;
    try { localStorage.setItem("platform", currentPlatform); } catch (e) {}
    const ui = pfUi();
    document.querySelectorAll("#platform-switch button").forEach(b => {
        const on = b.dataset.p === currentPlatform;
        b.classList.toggle("active", on);
        b.setAttribute("aria-selected", on);
    });
    moveSegThumb(document.getElementById("platform-switch"));
    document.getElementById("queries-input").placeholder = ui.queries;
    if (currentPlatform === "hirify") {
        loadHirifySpecializations();
        loadSourceSettings();
    }
    document.getElementById("quick-apply-url-input").placeholder = ui.quick;
    document.getElementById("resume-label").textContent = ui.resumeLabel;
    const loginBtn = document.getElementById("login-btn");
    if (!loginBtn.hasAttribute("disabled")) loginBtn.textContent = ui.login;
    // На Хабре нет вопросов работодателя — уходим со скрытой вкладки «Вопросы»
    if (currentPlatform !== "hh" && currentFilter === "needs_answers") {
        document.querySelector('.stat-filter-btn[data-filter="all"]')?.click();
    }
}

// Площадка хранится на сервере; локальная копия нужна только чтобы не мигали цвета при загрузке
async function syncPlatform() {
    try {
        const response = await fetch("/api/platform");
        if (!response.ok) return;
        const data = await response.json();
        applyPlatform(data.platform);
        document.getElementById("remote-toggle").checked = !!(data.habr && data.habr.remote_only);
    } catch (e) {
        console.error("Error loading platform:", e);
    }
}

function jobsCacheKey(name) {
    return `${name}_${currentPlatform}`;
}

function restoreJobsCache() {
    const cachedJobs = localStorage.getItem(jobsCacheKey("cached_jobs"));
    const cachedStats = localStorage.getItem(jobsCacheKey("cached_stats"));
    if (cachedJobs && cachedStats && currentFilter === "all") {
        try {
            currentJobs = JSON.parse(cachedJobs);
            renderJobsList(false); // рендерим без очистки
            renderStatsDom(JSON.parse(cachedStats));
            return true;
        } catch (e) {
            console.error("Error parsing cached state", e);
        }
    }
    renderSkeletons();
    setStatsLoading(true);
    return false;
}

async function switchPlatform(platform) {
    if (platform === currentPlatform || platformSwitching) return;
    platformSwitching = true;
    const switchEl = document.getElementById("platform-switch");
    switchEl.querySelectorAll("button").forEach(b => b.setAttribute("disabled", "true"));
    try {
        const response = await fetch("/api/platform", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ platform }),
        });
        if (!response.ok) {
            const data = await response.json().catch(() => ({}));
            showToast(data.detail || "Не удалось переключить площадку", "error");
            return;
        }
        applyPlatform(platform);
        // Аккаунт и вакансии у каждой площадки свои — показываем их заново
        document.getElementById("user-info").classList.add("hide");
        document.getElementById("login-btn").classList.add("hide");
        const statusText = document.getElementById("auth-status-text");
        statusText.textContent = "Проверка подключения…";
        statusText.classList.remove("hide");
        const resumeSelect = document.getElementById("resume-select");
        resumeSelect.innerHTML = '<option value="">Загрузка резюме...</option>';
        resumeSelect.disabled = true;
        currentOffset = 0;
        const hasCache = restoreJobsCache();
        await Promise.all([
            checkStatus(),
            loadJobs(!hasCache),
            refreshResumeSetting().then(() => loadResumesDropdown(userSettings.resume_id)),
        ]);
    } catch (e) {
        console.error("Error switching platform:", e);
        showToast("Не удалось переключить площадку", "error");
    } finally {
        switchEl.querySelectorAll("button").forEach(b => b.removeAttribute("disabled"));
        platformSwitching = false;
    }
}

async function saveHabrOptions() {
    const toggle = document.getElementById("remote-toggle");
    try {
        const response = await fetch("/api/habr/options", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ remote_only: toggle.checked }),
        });
        if (!response.ok) throw new Error(`HTTP ${response.status}`);
    } catch (e) {
        console.error("Error saving Habr options:", e);
        toggle.checked = !toggle.checked;
        showToast("Не удалось сохранить фильтр удалёнки", "error");
    }
}

// Оформление: светлая / тёмная / как в системе. Выбор хранится в браузере.
const systemLightQuery = matchMedia("(prefers-color-scheme: light)");
let appearanceMode = "system";

function applyAppearance(animate) {
    const resolved = appearanceMode === "system" ? (systemLightQuery.matches ? "light" : "dark") : appearanceMode;
    const root = document.documentElement;
    if (animate && root.dataset.theme !== resolved) {
        root.classList.add("theme-anim");
        setTimeout(() => root.classList.remove("theme-anim"), 350);
    }
    root.dataset.theme = resolved;
    document.querySelectorAll("#theme-switch button").forEach(b => {
        const on = b.dataset.v === appearanceMode;
        b.classList.toggle("active", on);
        b.setAttribute("aria-checked", on);
    });
    moveSegThumb(document.getElementById("theme-switch"));
}

function initAppearance() {
    try { appearanceMode = localStorage.getItem("appearance") || "system"; } catch (e) {}
    if (!["light", "dark", "system"].includes(appearanceMode)) appearanceMode = "system";
    applyAppearance(false);
    document.querySelectorAll("#theme-switch button").forEach(b => b.addEventListener("click", () => {
        appearanceMode = b.dataset.v;
        try { localStorage.setItem("appearance", appearanceMode); } catch (e) {}
        applyAppearance(true);
    }));
    systemLightQuery.addEventListener("change", () => {
        if (appearanceMode === "system") applyAppearance(true);
    });
    document.querySelectorAll("#platform-switch button").forEach(b => {
        b.addEventListener("click", () => switchPlatform(b.dataset.p));
    });
    document.getElementById("remote-toggle").addEventListener("change", saveHabrOptions);
    window.addEventListener("resize", () => allSegs().forEach(moveSegThumb));
    // Шрифты меняют ширину кнопок — выставляем бегунки после загрузки, затем включаем анимации
    document.fonts.ready.then(() => {
        allSegs().forEach(moveSegThumb);
        requestAnimationFrame(() => {
            allSegs().forEach(sg => sg.classList.remove("no-anim"));
            document.documentElement.classList.remove("boot");
        });
    });
}

let settingsLoaded = false;
let settingsLoading = null; // промис идущей загрузки настроек, чтобы не запускать её параллельно

async function initApp() {
    setupEventListeners();
    initAppearance();
    applyPlatform(currentPlatform);
    // Кэш вакансий раньше был общим, теперь он свой у каждой площадки
    localStorage.removeItem("cached_jobs");
    localStorage.removeItem("cached_stats");
    await syncPlatform();
    
    // Мгновенно восстанавливаем закэшированное состояние
    const hasCache = restoreJobsCache();
    
    // Вакансии и статус не ждут настроек: loadSettings тянет модели у провайдеров и резюме
    // через браузер, это может занимать десятки секунд
    await Promise.all([
        loadSettings(),
        loadJobs(!hasCache), // если кэша нет, сбрасываем, иначе тихо обновляем
        checkStatus(),
    ]);
    
    // Периодическая проверка статуса и фоновое обновление счетчиков
    statusInterval = setInterval(async () => {
        await checkStatus();
        if (!isPolling) {
            await loadJobs(false, false, true);
        }
    }, 10000);
}

// Установка обработчиков событий
function setupEventListeners() {
    // Кнопка авторизации
    const loginBtn = document.getElementById("login-btn");
    if (loginBtn) {
        loginBtn.addEventListener("click", triggerBrowserLogin);
    }

    // Изменение ползунка порога
    const range = document.getElementById("threshold-range");
    const valBadge = document.getElementById("threshold-val");
    if (range && valBadge) {
        range.addEventListener("input", (e) => {
            valBadge.textContent = `${e.target.value}%`;
        });
    }

    // Переключатель Dry Run
    const dryRunToggle = document.getElementById("dryrun-toggle");
    if (dryRunToggle) {
        dryRunToggle.addEventListener("change", (e) => {
            updateDryRunBadge(e.target.checked);
        });
    }

    // Слушатели для модального окна лимитов и автоостановки
    initLimitsModalListeners();

    // Настройки подбора сохраняются сами при каждом изменении
    const form = document.getElementById("settings-form");
    if (form) {
        form.addEventListener("submit", (e) => {
            e.preventDefault();
            saveSettings();
        });
        form.addEventListener("change", () => scheduleSettingsSave(0));
        const queriesInput = document.getElementById("queries-input");
        if (queriesInput) queriesInput.addEventListener("input", () => scheduleSettingsSave(800));
    }

    // Кнопка запуска сканирования
    const scanBtn = document.getElementById("start-scan-btn");
    if (scanBtn) {
        scanBtn.addEventListener("click", startScanning);
    }

    // Кнопка остановки сканирования
    const stopBtn = document.getElementById("stop-scan-btn");
    if (stopBtn) {
        stopBtn.addEventListener("click", stopScanning);
    }

    document.getElementById("contact-chips")?.addEventListener("click", (e) => {
        const btn = e.target.closest(".contact-chip");
        if (!btn) return;
        const key = btn.dataset.type;
        if (!key) contactFilter.clear();
        else if (contactFilter.has(key)) contactFilter.delete(key);
        else contactFilter.add(key);
        reloadForContactFilter();
    });

    // Карточки статистики как интерактивные вкладки фильтрации вакансий
    const filterCards = document.querySelectorAll(".stat-filter-btn");
    filterCards.forEach(card => {
        card.addEventListener("click", async (e) => {
            const targetCard = e.currentTarget;
            const filterType = targetCard.dataset.filter;
            if (filterType === currentFilter) return;
            
            filterCards.forEach(c => c.classList.remove("active"));
            targetCard.classList.add("active");
            
            currentFilter = filterType;
            currentOffset = 0;
            currentJobs = [];
            
            // Обновляем заголовок секции
            const titleEl = document.getElementById("current-filter-title");
            if (titleEl) {
                const labelText = targetCard.querySelector(".stat-label")?.textContent?.trim() || "Все";
                titleEl.textContent = `Обработанные вакансии: ${labelText}`;
            }
            
            // Сразу скрываем кнопку групповой обработки, чтобы не моргала
            const reanalyzeBtn = document.getElementById("reanalyze-all-failed-btn");
            if (reanalyzeBtn) reanalyzeBtn.classList.add("hide");
            
            renderSkeletons();
            await loadJobs(true);
        });
    });

    document.getElementById("sys-resume-dir-pick").addEventListener("click", async () => {
        try {
            const response = await fetch("/api/system-settings/pick-folder", { method: "POST" });
            const result = await response.json().catch(() => ({}));
            if (!response.ok) throw new Error(result.detail || "неизвестная ошибка");
            if (result.path) document.getElementById("sys-resume-dir").value = result.path;
        } catch (e) {
            showToast(e.message, "info");
        }
    });

    // Кнопка "Переоценить все ошибки"
    const reanalyzeAllBtn = document.getElementById("reanalyze-all-failed-btn");
    if (reanalyzeAllBtn) {
        reanalyzeAllBtn.addEventListener("click", async () => {
            const confirmed = await showConfirm("Запустить переоценку всех вакансий с ошибками? Это может занять некоторое время.");
            if (!confirmed) {
                return;
            }
            
            reanalyzeAllBtn.setAttribute("disabled", "true");
            reanalyzeAllBtn.textContent = "Запуск переоценки...";
            
            try {
                const response = await fetch("/api/reanalyze-all-failed", { method: "POST" });
                const data = await response.json();
                
                if (response.ok && data.status === "started") {
                    window.hasReportedCompletion = false;
                    setScanningState(true);
                    showToast(data.message || "Переоценка запущена в фоновом режиме", "info");
                } else if (response.ok && data.status === "ok") {
                    showToast(data.message || "Нет вакансий для переоценки", "info");
                    reanalyzeAllBtn.removeAttribute("disabled");
                    reanalyzeAllBtn.innerHTML = `${ic("refresh")} Переоценить все ошибки`;
                } else {
                    showToast("Ошибка: " + (data.detail || data.message || "не удалось запустить переоценку."), "error");
                    reanalyzeAllBtn.removeAttribute("disabled");
                    reanalyzeAllBtn.innerHTML = `${ic("refresh")} Переоценить все ошибки`;
                }
            } catch (e) {
                console.error("Error reanalyzing all failed:", e);
                showToast("Сетевая ошибка при запуске переоценки.", "error");
                reanalyzeAllBtn.removeAttribute("disabled");
                reanalyzeAllBtn.innerHTML = `${ic("refresh")} Переоценить все ошибки`;
            }
        });
    }

    // Кнопка "Показать ещё"
    const loadMoreBtn = document.getElementById("load-more-btn");
    if (loadMoreBtn) {
        loadMoreBtn.addEventListener("click", async () => {
            currentOffset += itemsPerPage;
            loadMoreBtn.setAttribute("disabled", "true");
            loadMoreBtn.textContent = "Загрузка...";
            await loadJobs(false, true); // догружаем к текущему списку
            loadMoreBtn.removeAttribute("disabled");
            loadMoreBtn.textContent = "Показать ещё";
        });
    }

    // Закрытие модального окна вакансии
    const closeBtn = document.getElementById("modal-close-btn");
    const modal = document.getElementById("vacancy-modal");
    if (closeBtn && modal) {
        closeBtn.addEventListener("click", () => {
            modal.classList.add("hide");
        });
        
        // Закрытие по клику вне модалки
        window.addEventListener("click", (e) => {
            if (e.target === modal) {
                modal.classList.add("hide");
            }
        });
    }

    // Быстрый отклик по ссылке / ID
    const quickApplyBtn = document.getElementById("quick-apply-btn");
    const quickApplyInput = document.getElementById("quick-apply-url-input");

    if (quickApplyBtn && quickApplyInput) {
        quickApplyBtn.addEventListener("click", () => {
            handleQuickApply(quickApplyInput.value.trim());
        });
        quickApplyInput.addEventListener("keydown", (e) => {
            if (e.key === "Enter") {
                e.preventDefault();
                handleQuickApply(quickApplyInput.value.trim());
            }
        });
    }

    // Системные настройки LLM
    const openSystemSettingsBtn = document.getElementById("open-system-settings-btn");
    const aiPopoverSettingsBtn = document.getElementById("ai-popover-settings-btn");
    const systemSettingsModal = document.getElementById("system-settings-modal");
    const closeSystemSettingsBtn = document.getElementById("system-settings-close-btn");
    const cancelSystemSettingsBtn = document.getElementById("system-settings-cancel-btn");
    const saveSystemSettingsBtn = document.getElementById("system-settings-save-btn");
    const resetPromptBtn = document.getElementById("sys-reset-prompt-btn");
    const promptEditor = document.getElementById("sys-prompt-editor");

    if (openSystemSettingsBtn) {
        openSystemSettingsBtn.addEventListener("click", () => {
            openSystemSettings();
        });
    }

    if (aiPopoverSettingsBtn) {
        aiPopoverSettingsBtn.addEventListener("click", () => {
            openSystemSettings();
        });
    }

    // Статус ИИ в верхней панели: по клику — краткая таблица провайдеров
    const dashboardAiStatusPill = document.getElementById("dashboard-ai-status-pill");
    const aiStatusPopover = document.getElementById("ai-status-popover");
    if (dashboardAiStatusPill && aiStatusPopover) {
        const setAiPopover = (open) => {
            aiStatusPopover.classList.toggle("hide", !open);
            dashboardAiStatusPill.setAttribute("aria-expanded", String(open));
        };
        dashboardAiStatusPill.addEventListener("click", (e) => {
            e.stopPropagation();
            setAiPopover(aiStatusPopover.classList.contains("hide"));
        });
        document.addEventListener("click", (e) => {
            if (!aiStatusPopover.contains(e.target)) setAiPopover(false);
        });
        document.addEventListener("keydown", (e) => {
            if (e.key === "Escape") setAiPopover(false);
        });
        if (aiPopoverSettingsBtn) {
            aiPopoverSettingsBtn.addEventListener("click", () => setAiPopover(false));
        }
    }

    // Вкладки окна настроек — сегментный переключатель, как площадка и тема
    document.querySelectorAll("#settings-tabs button").forEach(btn => {
        btn.addEventListener("click", () => switchSettingsTab(btn.dataset.tab));
    });

    if (closeSystemSettingsBtn) closeSystemSettingsBtn.addEventListener("click", closeSystemSettings);
    if (cancelSystemSettingsBtn) cancelSystemSettingsBtn.addEventListener("click", closeSystemSettings);

    const postfixPreviewInput = document.getElementById("sys-cover-letter-postfix");
    if (postfixPreviewInput) postfixPreviewInput.addEventListener("input", updatePostfixPreview);

    if (resetPromptBtn) {
        resetPromptBtn.addEventListener("click", async () => {
            await resetSystemPrompt();
        });
    }

    const quickSavePromptBtn = document.getElementById("sys-quick-save-prompt-btn");
    if (quickSavePromptBtn) {
        quickSavePromptBtn.addEventListener("click", async () => {
            await saveSystemSettings(false);
        });
    }

    // Горячие клавиши Ctrl+S / Cmd+S для сохранения промпта и постфикса
    const postfixEl = document.getElementById("sys-cover-letter-postfix");
    [promptEditor, postfixEl].forEach(el => {
        if (el) {
            el.addEventListener("keydown", async (e) => {
                if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "s") {
                    e.preventDefault();
                    await saveSystemSettings(false);
                }
            });
        }
    });

    if (saveSystemSettingsBtn) {
        saveSystemSettingsBtn.addEventListener("click", async () => {
            await saveSystemSettings(true);
        });
    }

    // Модальное окно каталога всех моделей
    const openCatalogBtn = document.getElementById("open-catalog-modal-btn");
    const catalogModal = document.getElementById("models-catalog-modal");
    const catalogCloseBtn = document.getElementById("models-catalog-close-btn");
    const catalogDoneBtn = document.getElementById("models-catalog-done-btn");
    const catalogSyncAllBtn = document.getElementById("catalog-sync-all-btn");
    const catalogSearchInput = document.getElementById("catalog-search-input");

    if (openCatalogBtn) {
        openCatalogBtn.addEventListener("click", () => {
            openModelsCatalogModal("all");
        });
    }
    if (catalogCloseBtn && catalogModal) {
        catalogCloseBtn.addEventListener("click", () => {
            catalogModal.classList.add("hide");
        });
    }
    if (catalogDoneBtn && catalogModal) {
        catalogDoneBtn.addEventListener("click", () => {
            catalogModal.classList.add("hide");
        });
    }
    if (catalogSyncAllBtn) {
        catalogSyncAllBtn.addEventListener("click", () => {
            syncProviderModels("all");
        });
    }
    if (catalogSearchInput) {
        catalogSearchInput.addEventListener("input", (e) => {
            renderCatalogCards();
        });
    }

    // Добавление кастомного OpenAI провайдера
    const openAddCustomBtn = document.getElementById("open-add-custom-provider-btn");
    const acpCloseBtn = document.getElementById("acp-close-btn");
    const acpCancelBtn = document.getElementById("acp-cancel-btn");
    const acpModal = document.getElementById("add-custom-provider-modal");
    const acpSaveBtn = document.getElementById("acp-save-btn");

    if (openAddCustomBtn) {
        openAddCustomBtn.addEventListener("click", () => openAddCustomProviderModal());
    }
    if (acpCloseBtn && acpModal) {
        acpCloseBtn.addEventListener("click", () => acpModal.classList.add("hide"));
    }
    if (acpCancelBtn && acpModal) {
        acpCancelBtn.addEventListener("click", () => acpModal.classList.add("hide"));
    }
    if (acpSaveBtn) {
        acpSaveBtn.addEventListener("click", () => saveCustomProvider());
    }

    // Панель провайдера, раскрытая в его строке
    const pdmCancelBtn = document.getElementById("pdm-cancel-btn");
    const pdmSaveBtn = document.getElementById("pdm-save-btn");
    const pdmDeleteBtn = document.getElementById("pdm-delete-btn");
    const pdmTempSlider = document.getElementById("pdm-temperature");
    const pdmTempVal = document.getElementById("pdm-temp-value");
    const pdmAddKeyBtn = document.getElementById("pdm-add-key-btn");
    const pdmNewKeyInput = document.getElementById("pdm-new-key-input");
    const pdmSyncBtn = document.getElementById("pdm-sync-models-btn");

    if (pdmCancelBtn) {
        pdmCancelBtn.addEventListener("click", () => {
            collapseProviderPanel();
            updateDashboardAiStatus();
        });
    }
    if (pdmSaveBtn) {
        pdmSaveBtn.addEventListener("click", () => saveProviderDetailSettings());
    }

    // Fallback сохраняется сразу, как и порядок провайдеров
    const sysFallbackToggle = document.getElementById("sys-fallback-toggle");
    if (sysFallbackToggle) {
        sysFallbackToggle.addEventListener("change", async () => {
            renderProvidersCards();
            try {
                const res = await fetch("/api/system-settings", {
                    method: "POST",
                    headers: { "Content-Type": "application/json" },
                    body: JSON.stringify({ fallback_enabled: sysFallbackToggle.checked })
                });
                if (!res.ok) throw new Error(`HTTP ${res.status}`);
                updateDashboardAiStatus();
            } catch (e) {
                showToast("Не удалось сохранить настройку Fallback", "error");
            }
        });
    }
    if (pdmDeleteBtn) {
        pdmDeleteBtn.addEventListener("click", () => deleteCustomProvider(currentDetailProviderId));
    }
    if (pdmTempSlider && pdmTempVal) {
        pdmTempSlider.addEventListener("input", (e) => {
            pdmTempVal.textContent = parseFloat(e.target.value).toFixed(2);
        });
    }

    async function handleAddDetailKey() {
        if (!pdmNewKeyInput) return;
        const keyVal = pdmNewKeyInput.value.trim();
        if (!keyVal) {
            showToast("Введите API-ключ", "error");
            return;
        }
        const parsed = parseKeysList(keyVal);
        if (parsed.length === 0) {
            showToast("Не удалось извлечь валидный ключ", "error");
            return;
        }
        let addedCount = 0;
        parsed.forEach(k => {
            if (!currentDetailKeys.includes(k)) {
                currentDetailKeys.push(k);
                addedCount++;
            }
        });
        if (addedCount === 0) {
            showToast("Указанные ключи уже есть в пуле", "warning");
        } else {
            showToast(`Добавлено ключей: ${addedCount}. Нажмите «Сохранить», чтобы применить`, "success");
        }
        pdmNewKeyInput.value = "";
        renderProviderDetailKeys();
    }

    if (pdmAddKeyBtn) pdmAddKeyBtn.addEventListener("click", handleAddDetailKey);
    if (pdmNewKeyInput) {
        pdmNewKeyInput.addEventListener("keydown", (e) => {
            if (e.key === "Enter") {
                e.preventDefault();
                handleAddDetailKey();
            }
        });
    }

    if (pdmSyncBtn) {
        pdmSyncBtn.addEventListener("click", async () => {
            const syncIcon = document.getElementById("pdm-sync-icon");
            if (syncIcon) syncIcon.classList.add("spinning");
            try {
                const res = await fetch("/api/models/sync", {
                    method: "POST",
                    headers: { "Content-Type": "application/json" },
                    body: JSON.stringify({ provider: currentDetailProviderId || "all" })
                });
                if (res.ok) {
                    const data = await res.json();
                    showToast(`Синхронизировано моделей: ${data.total || 0}`, "success");
                    const pRes = await fetch(`/api/providers/${encodeURIComponent(currentDetailProviderId)}`);
                    if (pRes.ok) {
                        const pData = await pRes.json();
                        const models = pData.models || [];
                        const modelSelect = document.getElementById("pdm-model-select");
                        if (modelSelect) {
                            // Сохраняем выбор пользователя, если модель осталась у провайдера
                            const currentSelected = models.some(m => m.model_id === modelSelect.value)
                                ? modelSelect.value
                                : ((pData.provider || {}).active_model || "");
                            modelSelect.innerHTML = "";
                            models.forEach(m => {
                                const opt = document.createElement("option");
                                opt.value = m.model_id;
                                let label = m.display_name || m.model_id;
                                if (m.context_window) label += ` [${m.context_window}]`;
                                opt.textContent = label;
                                if (m.model_id === currentSelected) opt.selected = true;
                                modelSelect.appendChild(opt);
                            });
                            if (currentSelected && models.some(m => m.model_id === currentSelected)) {
                                modelSelect.value = currentSelected;
                            }
                        }
                    }
                } else {
                    showToast("Ошибка синхронизации моделей", "error");
                }
            } catch (err) {
                showToast("Сетевая ошибка при синхронизации", "error");
            } finally {
                if (syncIcon) syncIcon.classList.remove("spinning");
            }
        });
    }

    // Проверка всех ключей текущего провайдера
    const pdmProbeAllKeysBtn = document.getElementById("pdm-probe-all-keys-btn");
    if (pdmProbeAllKeysBtn) {
        pdmProbeAllKeysBtn.addEventListener("click", () => probeAllDetailKeys());
    }

    // Проверка всех настроенных провайдеров
    const probeAllProvidersBtn = document.getElementById("probe-all-providers-btn");
    if (probeAllProvidersBtn) {
        probeAllProvidersBtn.addEventListener("click", () => probeAllProviders());
    }

    wireFilterModals();

    // База ответов профиля (FAQ)
    const openProfileAnswersBtn = document.getElementById("open-profile-answers-btn");
    const profileAnswersModal = document.getElementById("profile-answers-modal");
    const closeProfileAnswersBtn = document.getElementById("profile-answers-close-btn");
    const cancelProfileAnswersBtn = document.getElementById("profile-answers-cancel-btn");

    if (openProfileAnswersBtn) {
        openProfileAnswersBtn.addEventListener("click", () => {
            openProfileAnswersModal();
        });
    }

    if (closeProfileAnswersBtn && profileAnswersModal) {
        closeProfileAnswersBtn.addEventListener("click", () => {
            profileAnswersModal.classList.add("hide");
        });
    }

    if (cancelProfileAnswersBtn && profileAnswersModal) {
        cancelProfileAnswersBtn.addEventListener("click", () => {
            profileAnswersModal.classList.add("hide");
        });
    }

    // Обработчик вставки переменных в промпт по клику на тег
    const varTags = document.querySelectorAll(".prompt-var-tag");
    varTags.forEach(tag => {
        tag.addEventListener("click", () => {
            const varText = tag.getAttribute("data-var");
            if (promptEditor && varText) {
                insertAtCursor(promptEditor, varText);
            }
        });
    });

    // Все окна закрываются одинаково: по фону и Escape закрывается только верхнее,
    // через его собственную кнопку — чтобы сработала его логика закрытия
    const topModal = () => {
        let top = null, topZ = -Infinity;
        document.querySelectorAll(".modal:not(.hide)").forEach(m => {
            const z = parseInt(getComputedStyle(m).zIndex, 10) || 0;
            if (z >= topZ) { top = m; topZ = z; }
        });
        return top;
    };
    const closeModal = (m) => {
        if (!m || m.id === "confirm-modal") return; // у подтверждения свои обработчики
        const btn = m.querySelector(".close-btn:not(a), [id$='-close-btn']");
        if (btn) btn.click();
        else m.classList.add("hide");
    };
    document.querySelectorAll(".modal").forEach(m => {
        let downOnBackdrop = false;
        m.addEventListener("mousedown", (e) => { downOnBackdrop = e.target === m; });
        m.addEventListener("click", (e) => {
            // Выделение текста, отпущенное за краем окна, — не клик по фону
            if (e.target === m && downOnBackdrop && topModal() === m) closeModal(m);
        });
    });
    document.addEventListener("keydown", (e) => {
        if (e.key !== "Escape" || e.defaultPrevented) return;
        const m = topModal();
        if (m) closeModal(m);
    });
}

// Запуск браузера авторизации
async function triggerBrowserLogin() {
    const loginBtn = document.getElementById("login-btn");
    loginBtn.setAttribute("disabled", "true");
    loginBtn.textContent = "Запуск браузера...";
    
    try {
        const response = await fetch("/api/browser/login", { method: "POST" });
        const data = await response.json();
        
        if (data.status === "opened" || data.status === "already_open") {
            loginBtn.title = "Пройдите вход в открывшемся окне браузера и закройте его";
            loginBtn.textContent = "Браузер входа открыт...";
        } else {
            showToast("Не удалось запустить браузер.", "error");
            loginBtn.removeAttribute("disabled");
            loginBtn.textContent = pfUi().login;
        }
    } catch (e) {
        console.error("Error triggering browser login:", e);
        loginBtn.removeAttribute("disabled");
        loginBtn.textContent = pfUi().login;
    }
}

// Проверка статуса подключения к площадке (hh.ru или Хабр Карьера)
async function checkStatus() {
    try {
        const response = await fetch("/api/status");
        const data = await response.json();
        // Ответ, пришедший во время переключения, относится к прежней площадке
        if (data.platform && data.platform !== currentPlatform) return;
        
        if (!settingsLoaded && !settingsLoading) {
            await loadSettings();
        }
        
        const loginBtn = document.getElementById("login-btn");
        const userInfo = document.getElementById("user-info");
        const botStatusDot = document.getElementById("bot-status-dot");
        const startBtn = document.getElementById("start-scan-btn");
        const statusText = document.getElementById("auth-status-text");
        
        // Статус AI — из того же источника, что карточки провайдеров и бейдж в шапке
        await loadUnifiedProviders();
        const aiState = aiStartState();
        const aiCanStart = aiState.canStart;
        if (aiState.mock) {
            const pillText = document.getElementById("dashboard-ai-status-text");
            if (pillText) pillText.textContent = "ИИ: mock-режим";
        }
        statusText.classList.add("hide");

        if (data.authorized) {
            // Пользователь вошел
            loginBtn.classList.add("hide");
            userInfo.classList.remove("hide");
            botStatusDot.classList.add("active");
            
            if (aiCanStart) {
                startBtn.removeAttribute("disabled");
                startBtn.removeAttribute("title");
            } else {
                startBtn.setAttribute("disabled", "true");
                startBtn.title = aiState.reason;
                if (window.wasAiAvailable !== false) {
                    showToast(aiState.reason, "error");
                    window.wasAiAvailable = false;
                }
            }
            if (aiCanStart) window.wasAiAvailable = true;
            
            // Наполняем ФИО
            const u = data.user;
            const fullName = [u.first_name, u.last_name].filter(Boolean).join(" ") || pfUi().user;
            document.getElementById("user-fullname").textContent = fullName;
            document.getElementById("user-email-addr").textContent = u.email || "";
            userInfo.title = [fullName, u.email].filter(Boolean).join(" · ");
            
            // Инициалы
            const initials = fullName.split(" ").slice(0, 2).map(w => w[0] || "").join("").toUpperCase();
            document.getElementById("user-initials").textContent = initials || "?";

            // Аватар площадки поверх инициалов, если он есть
            const avatarBox = document.querySelector("#user-info .user-avatar");
            let avatarImg = avatarBox.querySelector("img");
            if (typeof u.avatar === "string" && u.avatar.startsWith("data:image/")) {
                if (!avatarImg) {
                    avatarImg = document.createElement("img");
                    avatarImg.alt = "";
                    avatarImg.onerror = () => avatarImg.remove();
                    avatarBox.appendChild(avatarImg);
                }
                if (avatarImg.src !== u.avatar) avatarImg.src = u.avatar;
            } else if (avatarImg) {
                avatarImg.remove();
            }
            
            // Подгружаем настройки только при первой загрузке
            if (!settingsLoaded) {
                await loadSettings();
            }
            
            // Синхронизируем состояние сканирования UI
            if (data.pipeline && data.pipeline.is_running) {
                setScanningState(true);
                if (!isPolling) {
                    startRealtimePolling();
                }
            } else if (isPolling) {
                setScanningState(false);
                await loadJobs(true);
            }
            
            // Обновляем плашку текущей обработки
            updateProcessingStatus(data.pipeline);
        } else {
            // Требуется вход
            loginBtn.classList.remove("hide");
            userInfo.classList.add("hide");
            botStatusDot.classList.remove("active");
            startBtn.setAttribute("disabled", "true");
            startBtn.title = `Для запуска необходимо войти в аккаунт ${pfUi().name}`;
            
            if (data.login_error) showToast(data.login_error, "error");
            if (data.login_active) {
                loginBtn.setAttribute("disabled", "true");
                loginBtn.textContent = "Браузер входа открыт...";
                loginBtn.title = "Пройдите вход в открывшемся окне браузера и закройте его";
            } else {
                loginBtn.removeAttribute("disabled");
                loginBtn.textContent = pfUi().login;
                loginBtn.title = "Авторизация отсутствует. Нажмите, чтобы открыть браузер для входа";
            }
        }
    } catch (e) {
        console.error("Error checking status:", e);
    }
}

// Загрузка настроек поиска
function loadSettings() {
    if (!settingsLoading) {
        settingsLoading = loadSettingsImpl().finally(() => { settingsLoading = null; });
    }
    return settingsLoading;
}

async function loadSettingsImpl() {
    try {
        const response = await fetch("/api/settings");
        userSettings = await response.json();
        renderSourcesGrid();
        
        document.getElementById("queries-input").value = userSettings.queries.join(", ");
        // Подгоняем высоту после раскладки, иначе поле меряется в нулевой ширине
        requestAnimationFrame(() => autoFitTextarea(document.getElementById("queries-input")));
        document.getElementById("area-select").value = userSettings.area_id;
        document.getElementById("threshold-range").value = userSettings.threshold;
        document.getElementById("threshold-val").textContent = `${userSettings.threshold}%`;
        
        const dryRunToggle = document.getElementById("dryrun-toggle");
        dryRunToggle.checked = userSettings.dry_run;
        updateDryRunBadge(userSettings.dry_run);
        
        // Загрузка условий автоостановки в модальное окно и бейдж
        updateLimitsModalUIFromSettings();
        
        // Подгружаем единые провайдеры
        await loadUnifiedProviders();
        
        // Подгружаем список резюме
        await loadResumesDropdown(userSettings.resume_id);
        settingsLoaded = true;
    } catch (e) {
        console.error("Error loading settings:", e);
    }
}

// ----------------------------------------------------
// Единая система LLM-провайдеров и динамический каталог моделей
// ----------------------------------------------------

// Загрузка метаданных всех доступных провайдеров
// Можно ли запускать анализ: нужен хотя бы один включённый провайдер с доступным ключом.
// Без ключей вообще работает эвристический mock-анализ.
function aiStartState() {
    const enabled = Object.values(unifiedProvidersMap).filter(p => p.is_enabled !== false);
    const configured = enabled.filter(p => p.operational_status && p.operational_status !== "unconfigured");
    if (configured.length === 0) {
        return { canStart: true, mock: true, reason: "" };
    }
    if (configured.some(p => p.operational_status === "active")) {
        return { canStart: true, mock: false, reason: "" };
    }
    const limited = configured.filter(p => p.operational_status === "rate_limited");
    if (limited.length > 0) {
        const until = limited.map(p => p.status_info && p.status_info.retry_at).filter(Boolean).sort((a, b) => a - b)[0];
        return {
            canStart: false, mock: false,
            reason: until ? `У всех AI-провайдеров исчерпаны лимиты (ближайший освободится в ${formatRetryTime(until)}).`
                          : "У всех AI-провайдеров исчерпаны лимиты."
        };
    }
    return { canStart: false, mock: false, reason: "Нет рабочих API-ключей: проверьте ключи в настройках AI-провайдеров." };
}

async function loadUnifiedProviders() {
    try {
        const response = await fetch("/api/providers");
        if (response.ok) {
            const data = await response.json();
            if (data.providers && Array.isArray(data.providers)) {
                unifiedProvidersMap = {};
                data.providers.forEach(p => {
                    unifiedProvidersMap[p.id] = p;
                });
            }
            updateDashboardAiStatus();
        }
    } catch (e) {
        console.error("Error loading unified providers:", e);
    }
}

function providerDisplayName(p) {
    if (!p) return "AI";
    const raw = p.name || p.id || "AI";
    return raw.replace(/^[^\wа-яА-ЯёЁ]+/, '').trim() || raw;
}

function formatRetryTime(retryAt) {
    if (!retryAt) return "";
    return new Date(retryAt * 1000).toLocaleTimeString("ru-RU", { hour: "2-digit", minute: "2-digit" });
}

// Короткое состояние провайдера: «(2/2)», «лимит до 07:15», «ошибка»
function providerStateText(p) {
    const info = p.status_info || {};
    const total = info.keys_count !== undefined ? info.keys_count : (p.keys_count || 0);
    switch (p.operational_status) {
        case "active": {
            const avail = info.available_keys_count !== undefined ? info.available_keys_count : total;
            return `(${avail}/${total})`;
        }
        case "rate_limited": {
            const until = formatRetryTime(info.retry_at);
            return until ? `лимит до ${until}` : "лимит исчерпан";
        }
        case "error":
        case "unavailable":
            return "ошибка ключей";
        case "disabled":
            return "отключен";
        default:
            return "не настроен";
    }
}

// Статус ИИ в верхней панели: одно слово на чипе, подробности — в таблице по клику
function updateDashboardAiStatus() {
    const pill = document.getElementById("dashboard-ai-status-pill");
    const dot = document.getElementById("dashboard-ai-status-dot");
    const text = document.getElementById("dashboard-ai-status-text");
    const table = document.getElementById("ai-status-table");
    if (!pill || !dot || !text) return;

    const providers = Object.values(unifiedProvidersMap);
    const enabled = providers.filter(p => p.is_enabled !== false);
    const activeList = enabled.filter(p => p.operational_status === "active");
    // Основной провайдер отмечает бэкенд (is_primary) — по той же настройке, что использует пайплайн
    const primaryProvider = providers.find(p => p.is_primary) || activeList[0];
    const primaryActive = !!primaryProvider && activeList.includes(primaryProvider);

    let state, label, hint;
    if (primaryActive) {
        state = "active"; label = "ИИ работает";
        hint = `Анализирует ${providerDisplayName(primaryProvider)}`;
    } else if (activeList.length > 0) {
        state = "rate_limited"; label = "ИИ на резерве";
        hint = `${providerDisplayName(primaryProvider)} недоступен — анализирует ${providerDisplayName(activeList[0])}`;
    } else if (enabled.some(p => p.operational_status !== "unconfigured")) {
        state = "disabled"; label = "ИИ недоступен";
        hint = "Ни один провайдер сейчас не отвечает: лимиты или ошибки ключей";
    } else {
        state = "unconfigured"; label = "ИИ не настроен";
        hint = "Нет добавленных API-ключей";
    }
    const dotColor = { active: "green", rate_limited: "amber", disabled: "red", unconfigured: "gray" }[state];
    pill.className = `ai-status-pill status-${state}`;
    dot.className = `status-dot ${dotColor}`;
    text.textContent = label;
    pill.title = hint;

    if (!table) return;
    const rows = enabled
        .filter(p => p.operational_status !== "unconfigured")
        .sort((x, y) => (x.priority || 99) - (y.priority || 99));
    if (rows.length === 0) {
        table.innerHTML = `<p class="ai-table-empty">${escapeHtml(hint)}</p>`;
        return;
    }
    table.innerHTML = rows.map(p => {
        const info = p.status_info || {};
        const total = info.keys_count !== undefined ? info.keys_count : (p.keys_count || 0);
        const avail = info.available_keys_count !== undefined ? info.available_keys_count : (p.operational_status === "active" ? total : 0);
        let cls, role;
        if (p.operational_status === "active") {
            cls = "green"; role = p === primaryProvider ? "основной" : "резерв";
        } else if (p.operational_status === "rate_limited") {
            const until = formatRetryTime(info.retry_at);
            cls = "amber"; role = until ? `лимит до ${until}` : "лимит";
        } else {
            cls = "red"; role = "ошибка";
        }
        return `<span class="ai-table-name"><span class="status-dot ${cls}"></span>${escapeHtml(providerDisplayName(p))}</span>`
            + `<span class="ai-table-keys" title="Рабочих ключей из добавленных">${avail}/${total}</span>`
            + `<span class="ai-table-role ${cls}">${escapeHtml(role)}</span>`;
    }).join("");
}

// Проверка всех настроенных провайдеров
async function probeAllProviders() {
    const btn = document.getElementById("probe-all-providers-btn");
    const icon = document.getElementById("probe-all-icon");
    if (btn) btn.disabled = true;
    if (icon) icon.className = "spin-icon";

    try {
        const res = await fetch("/api/providers/probe-all", { method: "POST" });
        if (res.ok) {
            const data = await res.json();
            if (data.providers && Array.isArray(data.providers)) {
                unifiedProvidersMap = {};
                data.providers.forEach(p => {
                    unifiedProvidersMap[p.id] = p;
                });
            }
            renderProvidersCards();
            updateDashboardAiStatus();
            const activeCount = Object.values(unifiedProvidersMap).filter(p => p.operational_status === "active").length;
            const rateLimitedCount = Object.values(unifiedProvidersMap).filter(p => p.operational_status === "rate_limited").length;
            showToast(`Проверка завершена: ${activeCount} активны, ${rateLimitedCount} исчерпали лимит`, activeCount > 0 ? "success" : "warning");
        } else {
            showToast("Не удалось проверить статус провайдеров", "error");
        }
    } catch (e) {
        console.error("Error probing all providers:", e);
        showToast("Ошибка сети при проверке провайдеров", "error");
    } finally {
        if (btn) btn.disabled = false;
        if (icon) icon.className = "";
    }
}

// Список провайдеров в окне настроек: подключённые — очередью строк, остальные — свёрнутыми чипами
function providerKeysCount(p) {
    return p.keys_count !== undefined ? p.keys_count : (p.api_keys ? p.api_keys.length : 0);
}

// Подключён — есть ключи; свой провайдер считается подключённым и без ключа (локальным моделям он не нужен)
function providerIsConnected(p) {
    return providerKeysCount(p) > 0 || !!p.is_custom;
}

function pluralKeys(n) {
    const m10 = n % 10, m100 = n % 100;
    if (m10 === 1 && m100 !== 11) return `${n} ключ`;
    if (m10 >= 2 && m10 <= 4 && (m100 < 12 || m100 > 14)) return `${n} ключа`;
    return `${n} ключей`;
}

// Роль и состояние в очереди: основной / резерв / лимит / ошибка / отключён
function providerRowTag(p, idx, fallbackOn) {
    const info = p.status_info || {};
    if (p.is_enabled === false) return { text: "отключён", cls: "" };
    if (idx > 0 && !fallbackOn) return { text: "не используется", cls: "", title: "Fallback выключен — работает только первый в очереди" };
    switch (p.operational_status) {
        case "active":
            return { text: idx === 0 ? "основной" : "резерв", cls: "ok" };
        case "rate_limited": {
            const until = formatRetryTime(info.retry_at);
            return { text: until ? `лимит до ${until}` : "лимит", cls: "warn" };
        }
        case "error":
        case "unavailable":
            return { text: "ошибка", cls: "err", title: info.message || "" };
        default:
            return { text: "не проверен", cls: "" };
    }
}

function createProviderRow(p, idx, connected, fallbackOn) {
    const open = expandedProviderId === p.id;
    const queued = idx >= 0;
    const tag = queued ? providerRowTag(p, idx, fallbackOn) : null;
    const keys = providerKeysCount(p);
    const muted = queued && (p.is_enabled === false || (idx > 0 && !fallbackOn));

    const row = document.createElement("div");
    row.className = "pv-row" + (open ? " open" : "") + (idx === 0 ? " primary" : "") + (muted ? " muted" : "");
    row.dataset.id = p.id;
    row.innerHTML = `
        <div class="pv-row-head" role="button" tabindex="0" aria-expanded="${open}" ${queued ? 'draggable="true"' : ""}>
            ${queued ? `<span class="pv-grip" title="Перетащите, чтобы поменять порядок">${ic("grip")}</span><span class="pv-num">${idx + 1}</span>` : ""}
            ${providerMark(p)}
            <span class="pv-row-main">
                <span class="pv-row-name">${escapeHtml(providerCleanName(p))}</span>
                <span class="pv-row-model">${escapeHtml(p.active_model || p.default_model || "")}</span>
            </span>
            ${tag ? `<span class="pv-tag ${tag.cls}"${tag.title ? ` title="${escapeHtml(tag.title)}"` : ""}>${escapeHtml(tag.text)}</span>` : ""}
            ${keys > 0 ? `<span class="pv-tag">${pluralKeys(keys)}</span>` : ""}
            <span class="pv-chevron">${ic("chevron")}</span>
        </div>
        <div class="pv-row-body"></div>`;

    const head = row.querySelector(".pv-row-head");
    head.addEventListener("click", () => toggleProviderRow(p.id));
    head.addEventListener("keydown", (e) => {
        if (e.key === "Enter" || e.key === " ") {
            e.preventDefault();
            toggleProviderRow(p.id);
        }
    });
    if (!queued) return row;

    // Перетаскивание меняет очередь; сохраняется сразу
    const list = document.getElementById("providers-list");
    head.addEventListener("dragstart", (e) => {
        row.classList.add("dragging");
        e.dataTransfer.effectAllowed = "move";
        e.dataTransfer.setData("text/plain", p.id);
    });
    head.addEventListener("dragend", () => {
        row.classList.remove("dragging");
        list.querySelectorAll(".drop-before, .drop-after").forEach(el => el.classList.remove("drop-before", "drop-after"));
    });
    row.addEventListener("dragover", (e) => {
        e.preventDefault();
        const rect = row.getBoundingClientRect();
        const after = e.clientY > rect.top + rect.height / 2;
        row.classList.toggle("drop-after", after);
        row.classList.toggle("drop-before", !after);
    });
    row.addEventListener("dragleave", () => row.classList.remove("drop-before", "drop-after"));
    row.addEventListener("drop", (e) => {
        e.preventDefault();
        const draggedId = e.dataTransfer.getData("text/plain");
        const after = row.classList.contains("drop-after");
        row.classList.remove("drop-before", "drop-after");
        if (!draggedId || draggedId === p.id) return;
        const ids = connected.map(x => x.id).filter(id => id !== draggedId);
        if (!ids.includes(p.id)) return;
        ids.splice(ids.indexOf(p.id) + (after ? 1 : 0), 0, draggedId);
        // Неподключённые остаются в хвосте очереди в прежнем порядке
        const rest = Object.values(unifiedProvidersMap)
            .sort((a, b) => (a.priority || 999) - (b.priority || 999))
            .map(x => x.id)
            .filter(id => !ids.includes(id));
        saveProviderOrder(ids.concat(rest));
    });
    return row;
}

// flip: false — перерисовка из-за раскрытия строки, её высоту анимирует animateRowBody
function renderProvidersCards({ flip = true } = {}) {
    const list = document.getElementById("providers-list");
    if (!list) return;
    const panel = document.getElementById("pdm-panel");
    const home = document.getElementById("pdm-home");
    // Панель уносим из списка до перерисовки, чтобы не потерять введённое
    if (panel && home && panel.parentElement !== home) home.appendChild(panel);

    // FLIP: запоминаем, где стояли строки и чипы, чтобы после перерисовки плавно довезти их на новые места
    const before = new Map();
    const live = !!list.offsetParent && motionOk();
    if (flip && live) {
        list.querySelectorAll("[data-id]:not(.pv-chip)").forEach(el => before.set(el.dataset.id + el.className.split(" ")[0], el.getBoundingClientRect()));
    }
    // Чипы запоминаем относительно их блока: блок может ехать вниз вместе с раскрывающейся строкой,
    // а сами чипы — переезжать по строкам, когда один из них превратился в плашку
    const oldChips = live && list.querySelector(".pv-chips");
    const chipPos = new Map();
    if (oldChips) {
        const box = oldChips.getBoundingClientRect();
        oldChips.querySelectorAll(".pv-chip").forEach(c => {
            const r = c.getBoundingClientRect();
            chipPos.set(c.dataset.id, { x: r.left - box.left, y: r.top - box.top });
        });
    }

    const fallbackToggle = document.getElementById("sys-fallback-toggle");
    const fallbackOn = !fallbackToggle || fallbackToggle.checked;
    const all = Object.values(unifiedProvidersMap).sort((a, b) => (a.priority || 999) - (b.priority || 999));
    const connected = all.filter(providerIsConnected);
    const idle = all.filter(p => !providerIsConnected(p));

    list.innerHTML = "";
    const label = (text) => {
        const el = document.createElement("div");
        el.className = "pv-group-label";
        el.textContent = text;
        return el;
    };

    list.appendChild(label(`В работе · ${connected.length}`));
    if (connected.length === 0) {
        const empty = document.createElement("div");
        empty.className = "pv-empty";
        empty.textContent = "Пока ни одного провайдера: выберите любой ниже и добавьте API-ключ.";
        list.appendChild(empty);
    }
    connected.forEach((p, idx) => list.appendChild(createProviderRow(p, idx, connected, fallbackOn)));

    if (idle.length > 0) {
        list.appendChild(label(`Не подключены · ${idle.length} — нажмите, чтобы добавить ключ`));
        const opened = idle.find(p => p.id === expandedProviderId);
        if (opened) list.appendChild(createProviderRow(opened, -1, connected, fallbackOn));
        const chips = document.createElement("div");
        chips.className = "pv-chips";
        idle.filter(p => p !== opened).forEach(p => {
            const chip = document.createElement("button");
            chip.type = "button";
            chip.className = "pv-chip";
            chip.dataset.id = p.id;
            chip.innerHTML = `${providerMark(p)}<span>${escapeHtml(providerCleanName(p))}</span>`;
            chip.title = p.description || "";
            chip.addEventListener("click", () => toggleProviderRow(p.id));
            chips.appendChild(chip);
        });
        list.appendChild(chips);
    }

    if (expandedProviderId && panel) {
        const body = list.querySelector(`.pv-row[data-id="${CSS.escape(expandedProviderId)}"] .pv-row-body`);
        if (body) body.appendChild(panel);
    }

    const newChips = oldChips && list.querySelector(".pv-chips");
    if (newChips) {
        const box = newChips.getBoundingClientRect();
        newChips.querySelectorAll(".pv-chip").forEach(c => {
            const prev = chipPos.get(c.dataset.id);
            if (!prev) {
                // Свернули неподключённого провайдера — его чип возвращается на место
                c.animate([{ opacity: 0, transform: "scale(.8)" }, { opacity: 1, transform: "none" }],
                    { duration: 260, easing: PV_EASE });
                return;
            }
            const r = c.getBoundingClientRect();
            const dx = prev.x - (r.left - box.left), dy = prev.y - (r.top - box.top);
            if (Math.abs(dx) < 1 && Math.abs(dy) < 1) return;
            c.animate([{ transform: `translate(${dx}px, ${dy}px)` }, { transform: "none" }],
                { duration: 320, easing: PV_EASE });
        });
    }

    if (before.size) {
        list.querySelectorAll("[data-id]:not(.pv-chip)").forEach(el => {
            const prev = before.get(el.dataset.id + el.className.split(" ")[0]);
            if (!prev) return;
            const now = el.getBoundingClientRect();
            const dx = prev.left - now.left, dy = prev.top - now.top;
            if (Math.abs(dx) < 1 && Math.abs(dy) < 1) return;
            el.animate([{ transform: `translate(${dx}px, ${dy}px)` }, { transform: "none" }],
                { duration: 320, easing: "cubic-bezier(.2, .8, .2, 1)" });
        });
    }
}

function toggleProviderRow(providerId) {
    if (expandedProviderId === providerId) collapseProviderPanel();
    else openProviderDetailModal(providerId);
}

// Плавно раскрыть/свернуть тело строки по измеренной высоте
const PV_EASE = "cubic-bezier(.4, 0, .2, 1)";
function animateRowBody(row, open, fromHeight = 0, { chevron = true } = {}) {
    const body = row && row.querySelector(".pv-row-body");
    if (!body) return Promise.resolve(null);
    const h = open ? body.scrollHeight : fromHeight;
    body.style.overflow = "hidden";
    const frames = [{ height: "0px", opacity: 0 }, { height: `${h}px`, opacity: 1 }];
    const anim = body.animate(open ? frames : frames.reverse(),
        { duration: 320, easing: PV_EASE, fill: open ? "none" : "forwards" });
    const chev = chevron && row.querySelector(".pv-chevron");
    if (chev) {
        const turn = [{ transform: "none" }, { transform: "rotate(180deg)" }];
        chev.animate(open ? turn : turn.reverse(), { duration: 320, easing: PV_EASE });
    }
    return anim.finished.catch(() => null).then(() => {
        body.style.overflow = "";
        return anim;
    });
}

// Чип неподключённого провайдера вырастает в плашку настроек: едет на место строки
// и раскрывается из своего размера до полной ширины
function morphRowFromChip(row, from) {
    const to = row.getBoundingClientRect();
    const dx = from.left - to.left, dy = from.top - to.top;
    row.animate([
        {
            transform: `translate(${dx}px, ${dy}px)`,
            clipPath: `inset(0 calc(100% - ${from.width}px) calc(100% - ${from.height}px) 0 round ${from.height / 2}px)`,
        },
        { transform: "none", clipPath: "inset(0 0 0 0 round 10px)" },
    ], { duration: 340, easing: PV_EASE });
}

// Обратное превращение: плашка настроек сжимается и уезжает на место своего чипа
function collapseRowToChip(row, id, finish) {
    const list = document.getElementById("providers-list");
    const modal = document.querySelector("#system-settings-modal .settings-modal");
    const from = row.getBoundingClientRect();
    const ghost = row.cloneNode(true);
    ghost.removeAttribute("data-id");
    ghost.querySelectorAll("[id]").forEach(el => el.removeAttribute("id"));
    ghost.inert = true;
    ghost.classList.add("pv-ghost");
    ghost.classList.remove("closing");
    Object.assign(ghost.style, { left: `${row.offsetLeft}px`, top: `${row.offsetTop}px`, width: `${from.width}px` });
    const oldBox = list.querySelector(".pv-chips");
    const boxTopBefore = oldBox ? oldBox.getBoundingClientRect().top : null;
    const modalHeight = modal ? modal.offsetHeight : 0;

    finish();
    const chip = list.querySelector(`.pv-chip[data-id="${CSS.escape(id)}"]`);
    if (!chip) return;
    list.appendChild(ghost);
    chip.getAnimations().forEach(a => a.cancel());
    const box = chip.parentElement;
    const to = chip.getBoundingClientRect();
    const opts = { duration: 340, easing: PV_EASE };

    // Строка ушла из потока: блок чипов и само окно доезжают до новых мест плавно
    const shift = boxTopBefore !== null ? boxTopBefore - box.getBoundingClientRect().top : 0;
    if (Math.abs(shift) >= 1) box.animate([{ transform: `translateY(${shift}px)` }, { transform: "none" }], opts);
    if (modal && Math.abs(modal.offsetHeight - modalHeight) > 1) {
        modal.animate([{ height: `${modalHeight}px` }, { height: `${modal.offsetHeight}px` }], opts);
    }
    ghost.animate([
        { transform: "none", clipPath: "inset(0 0 0 0 round 10px)", opacity: 1 },
        { opacity: 1, offset: 0.75 },
        {
            transform: `translate(${to.left - from.left}px, ${to.top - from.top}px)`,
            clipPath: `inset(0 calc(100% - ${to.width}px) calc(100% - ${to.height}px) 0 round ${to.height / 2}px)`,
            opacity: 0,
        },
    ], opts).finished.catch(() => null).then(() => ghost.remove());
    chip.animate([{ opacity: 0 }, { opacity: 0, offset: 0.6 }, { opacity: 1 }], opts);
}

// Свернуть панель провайдера: несохранённые правки отбрасываются
function collapseProviderPanel(animated = true) {
    const id = expandedProviderId;
    const row = id && document.querySelector(`#providers-list .pv-row[data-id="${CSS.escape(id)}"]`);
    const finish = () => {
        // Пока строка сворачивалась, могли раскрыть другую — её не трогаем
        if (expandedProviderId !== id) return;
        expandedProviderId = null;
        currentDetailProviderId = null;
        renderProvidersCards({ flip: false });
    };
    if (!animated || !row || !row.offsetParent || !motionOk()) return finish();
    if (row.classList.contains("closing")) return;
    // Неподключённый провайдер сворачивается обратно в свой чип
    const prov = unifiedProvidersMap[id];
    if (prov && !providerIsConnected(prov)) return collapseRowToChip(row, id, finish);
    const fromHeight = row.querySelector(".pv-row-body").offsetHeight;
    row.classList.add("closing");
    row.classList.remove("open");
    row.querySelector(".pv-row-head").setAttribute("aria-expanded", "false");
    animateRowBody(row, false, fromHeight, { chevron: false }).then(finish);
}

// Вкладки окна настроек
function switchSettingsTab(tab) {
    const tabs = document.getElementById("settings-tabs");
    if (!tabs) return;
    tabs.querySelectorAll("button").forEach(b => {
        const on = b.dataset.tab === tab;
        b.classList.toggle("active", on);
        b.setAttribute("aria-selected", String(on));
    });
    const modal = document.querySelector("#system-settings-modal .settings-modal");
    const animate = modal && modal.offsetParent && motionOk();
    const fromH = animate ? modal.offsetHeight : 0;
    let shown = null;
    document.querySelectorAll("#system-settings-modal .settings-pane").forEach(pane => {
        const on = pane.dataset.pane === tab;
        if (on && pane.hidden) shown = pane;
        pane.hidden = !on;
    });
    moveSegThumb(tabs);
    // Окно подстраивается под вкладку: плавно меняем высоту, новая вкладка проявляется
    if (animate && shown) {
        const toH = modal.offsetHeight;
        if (Math.abs(toH - fromH) > 1) {
            modal.animate([{ height: `${fromH}px` }, { height: `${toH}px` }],
                { duration: 320, easing: "cubic-bezier(.2, .8, .2, 1)" });
        }
        shown.animate([{ opacity: 0, transform: "translateY(6px)" }, { opacity: 1, transform: "none" }],
            { duration: 260, easing: "ease-out" });
    }
    if (tab === "letter") updatePostfixPreview();
}

function closeSystemSettings() {
    const modal = document.getElementById("system-settings-modal");
    if (modal) modal.classList.add("hide");
    if (expandedProviderId) collapseProviderPanel(false);
}

// Предпросмотр концовки письма с подписью
function updatePostfixPreview() {
    const input = document.getElementById("sys-cover-letter-postfix");
    const preview = document.getElementById("sys-postfix-preview");
    if (!input || !preview) return;
    const postfix = input.value.trim();
    preview.textContent = "…Спасибо, что рассмотрели мой отклик!" + (postfix ? `\n\n${postfix}` : "");
}

async function saveProviderOrder(order) {
    // Сразу показываем новый порядок, затем подтягиваем его с сервера
    order.forEach((id, i) => {
        if (unifiedProvidersMap[id]) {
            unifiedProvidersMap[id].priority = i + 1;
            unifiedProvidersMap[id].is_primary = i === 0;
        }
    });
    renderProvidersCards();
    try {
        const res = await fetch("/api/providers/order", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ order })
        });
        if (!res.ok) throw new Error(`HTTP ${res.status}`);
        showToast("Порядок провайдеров сохранён", "success");
    } catch (e) {
        console.error("Error saving provider order:", e);
        showToast("Не удалось сохранить порядок провайдеров", "error");
    }
    await loadUnifiedProviders();
    renderProvidersCards();
}

// Фоновое обновление статуса текущего открытого провайдера
// Параметры теста из формы: модель (и URL своего провайдера) проверяются до сохранения
function pdmProbeOptions() {
    const opts = {};
    const modelSelect = document.getElementById("pdm-model-select");
    if (modelSelect && modelSelect.value) opts.model = modelSelect.value;
    const baseUrlInput = document.getElementById("pdm-base-url-input");
    if (currentDetailIsCustom && baseUrlInput && baseUrlInput.value.trim()) opts.base_url = baseUrlInput.value.trim();
    return opts;
}

// keepKeyStatuses: оставить результаты только что выполненной проверки (несохранённые настройки на сервер не пишутся)
async function refreshCurrentDetailProviderStatus(keepKeyStatuses = false) {
    if (!currentDetailProviderId) return;
    try {
        const res = await fetch(`/api/providers/${encodeURIComponent(currentDetailProviderId)}`);
        if (res.ok) {
            const data = await res.json();
            const p = data.provider || data || {};
            if (!keepKeyStatuses) currentDetailKeysData = p.keys_detail || [];
            unifiedProvidersMap[p.id] = p;
            updateDashboardAiStatus();
            renderProvidersCards();
        }
    } catch (e) {
        console.error("Error refreshing provider status:", e);
    }
}

// Раскрытие строки провайдера с его настройками (модель, температура, ключи)
async function openProviderDetailModal(providerId) {
    const prevId = expandedProviderId !== providerId ? expandedProviderId : null;
    const isNew = expandedProviderId !== providerId;
    currentDetailProviderId = providerId;
    switchSettingsTab("providers");
    const panel = document.getElementById("pdm-panel");
    const home = document.getElementById("pdm-home");
    const providersList = document.getElementById("providers-list");
    const animate = isNew && motionOk() && !!(providersList && providersList.offsetParent);

    // Старая строка сворачивается со снимком своей панели, а настоящая панель
    // тем временем загружает новый провайдер и раскрывается уже с готовым содержимым
    let ghost = null;
    if (animate && prevId && panel && home && panel.parentElement !== home && panel.offsetParent) {
        const prevRow = panel.closest(".pv-row");
        if (prevRow && prevRow.classList.contains("closing")) {
            home.appendChild(panel);
        } else {
            ghost = panel.cloneNode(true);
            ghost.removeAttribute("id");
            ghost.querySelectorAll("[id]").forEach(el => el.removeAttribute("id"));
            ghost.inert = true;
            panel.replaceWith(ghost);
            home.appendChild(panel);
        }
    }

    const reveal = () => {
        if (currentDetailProviderId !== providerId) {
            if (ghost) ghost.remove();
            return;
        }
        const prevRowEl = ghost && ghost.closest(".pv-row");
        const ghostHeight = prevRowEl ? prevRowEl.querySelector(".pv-row-body").offsetHeight : 0;
        const chipEl = animate && providersList.querySelector(`.pv-chip[data-id="${CSS.escape(providerId)}"]`);
        const chipRect = chipEl ? chipEl.getBoundingClientRect() : null;
        const chipsBoxTop = chipEl ? chipEl.parentElement.getBoundingClientRect().top : null;
        expandedProviderId = providerId;
        renderProvidersCards({ flip: !animate });
        const row = document.querySelector(`#providers-list .pv-row[data-id="${CSS.escape(providerId)}"]`);
        if (!animate) {
            if (row) requestAnimationFrame(() => row.scrollIntoView({ block: "nearest", behavior: "smooth" }));
            return;
        }
        const oldRow = prevId && document.querySelector(`#providers-list .pv-row[data-id="${CSS.escape(prevId)}"]`);
        if (ghost && oldRow && ghostHeight) {
            oldRow.querySelector(".pv-row-body").appendChild(ghost);
            animateRowBody(oldRow, false, ghostHeight).then(anim => {
                ghost.remove();
                if (anim) anim.cancel();
            });
        } else if (ghost) {
            ghost.remove();
        }
        if (row) {
            animateRowBody(row, true).then(() => row.scrollIntoView({ block: "nearest", behavior: "smooth" }));
            if (chipRect) {
                morphRowFromChip(row, chipRect);
                // Заголовок новой строки сразу занимает место — блок чипов уезжает вниз плавно, а не скачком
                const box = providersList.querySelector(".pv-chips");
                const dy = box ? chipsBoxTop - box.getBoundingClientRect().top : 0;
                if (Math.abs(dy) >= 1) {
                    box.animate([{ transform: `translateY(${dy}px)` }, { transform: "none" }],
                        { duration: 340, easing: PV_EASE });
                }
            }
        }
    };
    // Повторное открытие той же строки — просто обновляем данные на месте
    if (!isNew) reveal();

    const deleteBtn = document.getElementById("pdm-delete-btn");
    const getKeyLink = document.getElementById("pdm-get-key-link");
    const enabledToggle = document.getElementById("pdm-enabled-toggle");
    const modelSelect = document.getElementById("pdm-model-select");
    const tempSlider = document.getElementById("pdm-temperature");
    const tempVal = document.getElementById("pdm-temp-value");
    const baseUrlContainer = document.getElementById("pdm-base-url-container");
    const baseUrlInput = document.getElementById("pdm-base-url-input");

    try {
        const res = await fetch(`/api/providers/${encodeURIComponent(providerId)}`);
        if (!res.ok) throw new Error("Failed to load provider details");
        const data = await res.json();
        const p = data.provider || data || {};
        const models = data.models || p.models || [];

        currentDetailKeysData = p.keys_detail || [];

        // Пока грузились данные, пользователь мог раскрыть другую строку
        if (currentDetailProviderId !== providerId) {
            if (isNew) reveal();
            return;
        }
        if (deleteBtn) deleteBtn.style.display = p.is_custom ? "inline-flex" : "none";

        if (getKeyLink) {
            if (p.get_key_url) {
                getKeyLink.style.display = "inline-flex";
                getKeyLink.href = p.get_key_url;
                getKeyLink.innerHTML = `Где взять ключ ${ic("external")}`;
            } else {
                getKeyLink.style.display = "none";
            }
        }

        if (enabledToggle) enabledToggle.checked = p.is_enabled !== false;

        const currentTemp = p.temperature !== undefined ? p.temperature : 0.2;
        if (tempSlider) tempSlider.value = currentTemp;
        if (tempVal) tempVal.textContent = parseFloat(currentTemp).toFixed(2);

        // Адреса встроенных провайдеров зашиты в код, менять можно только у своих
        currentDetailIsCustom = !!p.is_custom;
        if (baseUrlContainer) {
            baseUrlContainer.style.display = p.is_custom ? "block" : "none";
        }
        if (baseUrlInput) {
            baseUrlInput.value = p.base_url || "";
        }

        // Заполняем модели
        if (modelSelect) {
            modelSelect.innerHTML = "";
            const filteredModels = models;
            const activeModel = p.active_model || p.default_model || (filteredModels[0] ? filteredModels[0].model_id : "");
            
            if (filteredModels.length === 0 && activeModel) {
                const opt = document.createElement("option");
                opt.value = activeModel;
                opt.textContent = activeModel;
                modelSelect.appendChild(opt);
            } else {
                filteredModels.forEach(m => {
                    const opt = document.createElement("option");
                    opt.value = m.model_id;
                    let label = m.display_name || m.model_id;
                    if (m.context_window) label += ` [${m.context_window}]`;
                    opt.textContent = label;
                    if (m.model_id === activeModel) opt.selected = true;
                    modelSelect.appendChild(opt);
                });
            }
            if (activeModel) modelSelect.value = activeModel;
        }

        // Загружаем ключи
        currentDetailKeys = parseKeysList(p.api_keys);
        renderProviderDetailKeys();

    } catch (e) {
        console.error("Error opening provider detail modal:", e);
        showToast("Ошибка загрузки данных провайдера", "error");
    }
    if (isNew) reveal();
}

// Проверка всех ключей в модалке текущего провайдера
async function probeAllDetailKeys() {
    if (!currentDetailProviderId || currentDetailKeys.length === 0) {
        showToast("Нет ключей для проверки", "warning");
        return;
    }
    const btn = document.getElementById("pdm-probe-all-keys-btn");
    const origText = btn ? btn.innerHTML : "";
    if (btn) {
        btn.disabled = true;
        btn.innerHTML = `<span>${ic("clock")} Проверка...</span>`;
    }

    let successCount = 0;
    let rateLimitedCount = 0;
    let errorCount = 0;
    let modelError = null;

    for (let i = 0; i < currentDetailKeys.length; i++) {
        const cleanKey = String(currentDetailKeys[i] || "").trim().replace(/^["'\[]+|["'\]]+$/g, '');
        try {
            const res = await fetch(`/api/providers/${encodeURIComponent(currentDetailProviderId)}/probe`, {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({ api_key: cleanKey, ...pdmProbeOptions() })
            });
            const result = await res.json();
            if (result.reason === "model_not_found") {
                // Модель недоступна — проверять остальные ключи бессмысленно
                modelError = result.detail || result.error;
                break;
            }

            const status = result.success ? "valid" : normalizeKeyStatus("error", result.reason);
            if (status === "valid") {
                successCount++;
            } else if (status === "rate_limited") {
                rateLimitedCount++;
            } else {
                errorCount++;
            }

            const maskedProbeKey = maskApiKey(cleanKey);
            const existingIdx = currentDetailKeysData.findIndex(kd => kd.key === maskedProbeKey);
            const entry = {
                key: maskedProbeKey,
                masked: maskedProbeKey,
                status: status,
                reason: result.reason || result.error || null,
                detail: result.detail || result.error || null,
                latency_ms: result.latency_ms || 0
            };
            if (existingIdx >= 0) {
                currentDetailKeysData[existingIdx] = entry;
            } else {
                currentDetailKeysData.push(entry);
            }
        } catch (err) {
            errorCount++;
        }
    }

    renderProviderDetailKeys();
    await refreshCurrentDetailProviderStatus(true);

    if (btn) {
        btn.disabled = false;
        btn.innerHTML = origText;
    }

    if (modelError) {
        showToast(modelError, "error");
        return;
    }
    showToast(`Проверено ключей: ${successCount} активны, ${rateLimitedCount} лимит 429, ${errorCount} ошибок`, successCount > 0 ? "success" : "warning");
}

// Отрисовка списка ключей внутри модалки провайдера
function renderProviderDetailKeys() {
    const container = document.getElementById("pdm-keys-list");
    const countEl = document.getElementById("pdm-keys-count");
    if (countEl) countEl.textContent = currentDetailKeys.length;
    if (!container) return;

    container.innerHTML = "";

    if (currentDetailKeys.length === 0) {
        container.innerHTML = `<div class="pdm-keys-empty">Ключей пока нет — вставьте ключ ниже.</div>`;
        return;
    }

    currentDetailKeys.forEach((key, idx) => {
        const card = document.createElement("div");

        const cleanKey = String(key || "").trim().replace(/^["'\[]+|["'\]]+$/g, '');
        const maskedKey = maskApiKey(cleanKey);
        const kd = (currentDetailKeysData || []).find(k => k.key === maskedKey) || {};
        const keyHidden = isMaskedKey(cleanKey);
        const kStatus = normalizeKeyStatus(kd.status, kd.reason);

        // Ключ — одна строка: точка статуса, маска, короткий статус; подробности ошибки — в подсказке
        let dot = "gray", statusText = "не проверен";
        if (kStatus === "valid") {
            dot = "green";
            statusText = kd.latency_ms ? `работает · ${(kd.latency_ms / 1000).toFixed(1).replace(".", ",")} с` : "работает";
        } else if (kStatus === "rate_limited") {
            dot = "amber"; statusText = "лимит 429";
        } else if (kStatus === "invalid" || kStatus === "error") {
            dot = "red";
            const code = String(kd.detail || "").match(/\b(4\d\d|5\d\d)\b/);
            statusText = code ? `ошибка ${code[1]}` : "ошибка";
        }
        card.className = `pdm-key st-${dot}`;
        if (kd.detail && dot !== "green") card.title = kd.detail;

        card.innerHTML = `
            <span class="status-dot ${dot}"></span>
            <span class="pdm-key-text">${escapeHtml(maskedKey)}</span>
            <span class="pdm-key-status">${escapeHtml(statusText)}</span>
            <span class="pdm-key-actions">
                ${keyHidden ? "" : `<button type="button" class="pdm-icon-btn pdm-key-reveal" title="Показать или скрыть" aria-label="Показать ключ">${ic("eye")}</button>
                <button type="button" class="pdm-icon-btn pdm-key-copy" title="Скопировать" aria-label="Скопировать ключ">${ic("copy")}</button>`}
                <button type="button" class="pdm-icon-btn pdm-key-probe" title="Проверить ключ" aria-label="Проверить ключ #${idx + 1}">${ic("zap")}</button>
                <button type="button" class="pdm-icon-btn pdm-key-edit" title="${keyHidden ? "Заменить ключ" : "Изменить ключ"}" aria-label="Изменить ключ #${idx + 1}">${ic("pen")}</button>
                <button type="button" class="pdm-icon-btn pdm-danger pdm-key-delete" title="Удалить ключ" aria-label="Удалить ключ #${idx + 1}">${ic("trash")}</button>
            </span>
        `;

        let revealed = false;
        const textSpan = card.querySelector(".pdm-key-text");
        const revealBtn = card.querySelector(".pdm-key-reveal");
        const copyBtn = card.querySelector(".pdm-key-copy");
        const editBtn = card.querySelector(".pdm-key-edit");
        const probeBtn = card.querySelector(".pdm-key-probe");
        const delBtn = card.querySelector(".pdm-key-delete");

        if (revealBtn) revealBtn.addEventListener("click", () => {
            revealed = !revealed;
            if (revealed) {
                textSpan.textContent = cleanKey;
                revealBtn.innerHTML = ic("lock");
            } else {
                textSpan.textContent = maskedKey;
                revealBtn.innerHTML = ic("eye");
            }
        });

        if (copyBtn) copyBtn.addEventListener("click", async () => {
            try {
                if (navigator.clipboard && navigator.clipboard.writeText) {
                    await navigator.clipboard.writeText(cleanKey);
                } else {
                    const ta = document.createElement("textarea");
                    ta.value = cleanKey;
                    document.body.appendChild(ta);
                    ta.select();
                    document.execCommand("copy");
                    document.body.removeChild(ta);
                }
                showToast("Ключ скопирован в буфер обмена", "success");
            } catch (err) {
                showToast("Не удалось скопировать ключ", "error");
            }
        });

        editBtn.addEventListener("click", async () => {
            const updated = keyHidden
                ? prompt(`Сохранённый ключ скрыт (${maskedKey}). Вставьте новый ключ, чтобы заменить #${idx + 1}:`, "")
                : prompt(`Редактировать API-ключ #${idx + 1}:`, cleanKey);
            if (updated !== null) {
                const cleanedUpdated = String(updated).trim().replace(/^["'\[]+|["'\]]+$/g, '');
                if (!cleanedUpdated) {
                    showToast("Ключ не может быть пустым", "error");
                    return;
                }
                currentDetailKeys[idx] = cleanedUpdated;
                renderProviderDetailKeys();
                showToast("Ключ изменён. Нажмите «Сохранить», чтобы применить", "success");
            }
        });

        probeBtn.addEventListener("click", async () => {
            probeBtn.classList.add("busy");
            probeBtn.disabled = true;
            try {
                const res = await fetch(`/api/providers/${encodeURIComponent(currentDetailProviderId)}/probe`, {
                    method: "POST",
                    headers: { "Content-Type": "application/json" },
                    body: JSON.stringify({ api_key: cleanKey, ...pdmProbeOptions() })
                });
                const result = await res.json();
                
                const status = result.success ? "valid" : normalizeKeyStatus("error", result.reason);
                if (result.reason === "model_not_found") {
                    showToast(result.detail || result.error, "error");
                    return;
                }
                if (status === "valid") {
                    showToast(`Ключ #${idx + 1} работает с ${result.model || "моделью"} (${result.latency_ms || 0} ms)`, "success");
                } else if (status === "rate_limited") {
                    showToast(`Ключ #${idx + 1}: Лимит запросов исчерпан (429)`, "warning");
                } else {
                    showToast(`Ошибка ключа: ${result.error || result.detail || result.reason || 'Невалидный ключ'}`, "error");
                }

                const maskedProbeKey = maskApiKey(cleanKey);
                const existingIdx = currentDetailKeysData.findIndex(kd => kd.key === maskedProbeKey);
                const entry = {
                    key: maskedProbeKey,
                    masked: maskedProbeKey,
                    status: status,
                    reason: result.reason || result.error || null,
                    detail: result.detail || result.error || null,
                    latency_ms: result.latency_ms || 0
                };
                if (existingIdx >= 0) {
                    currentDetailKeysData[existingIdx] = entry;
                } else {
                    currentDetailKeysData.push(entry);
                }

                renderProviderDetailKeys();
                await refreshCurrentDetailProviderStatus(true);

            } catch (err) {
                showToast("Ошибка сетевого запроса проверки", "error");
            } finally {
                probeBtn.classList.remove("busy");
                probeBtn.disabled = false;
            }
        });

        delBtn.addEventListener("click", async () => {
            currentDetailKeys.splice(idx, 1);
            if (currentDetailKeysData) {
                currentDetailKeysData = currentDetailKeysData.filter(kd => kd.key !== maskedKey);
            }
            renderProviderDetailKeys();
            showToast("Ключ убран. Нажмите «Сохранить», чтобы применить", "info");
        });

        container.appendChild(card);
    });
}

// Сохранение настроек провайдера из модалки
async function saveProviderDetailSettings() {
    if (!currentDetailProviderId) return;

    const saveBtn = document.getElementById("pdm-save-btn");
    if (saveBtn) {
        saveBtn.disabled = true;
        saveBtn.textContent = "Сохранение...";
    }

    try {
        const modelSelect = document.getElementById("pdm-model-select");
        const tempSlider = document.getElementById("pdm-temperature");
        const baseUrlInput = document.getElementById("pdm-base-url-input");
        const enabledToggle = document.getElementById("pdm-enabled-toggle");

        const payload = {
            active_model: modelSelect ? modelSelect.value : undefined,
            temperature: tempSlider ? parseFloat(tempSlider.value) : 0.2,
            base_url: (currentDetailIsCustom && baseUrlInput) ? baseUrlInput.value.trim() : undefined,
            is_enabled: enabledToggle ? enabledToggle.checked : true,
            api_keys: currentDetailKeys
        };

        const res = await fetch(`/api/providers/${encodeURIComponent(currentDetailProviderId)}`, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify(payload)
        });

        if (res.ok) {
            showToast("Настройки провайдера сохранены", "success");
            expandedProviderId = null;
            currentDetailProviderId = null;
            await loadUnifiedProviders();
            renderProvidersCards();
            updateDashboardAiStatus();
        } else {
            const err = await res.json().catch(() => ({}));
            showToast(`Ошибка сохранения: ${err.detail || 'Не удалось сохранить'}`, "error");
        }
    } catch (e) {
        console.error("Error saving provider settings:", e);
        showToast("Сетевая ошибка при сохранении", "error");
    } finally {
        if (saveBtn) {
            saveBtn.disabled = false;
            saveBtn.textContent = "Сохранить";
        }
    }
}

// Открытие модального окна добавления кастомного OpenAI провайдера
function openAddCustomProviderModal() {
    const modal = document.getElementById("add-custom-provider-modal");
    if (!modal) return;
    const nameIn = document.getElementById("acp-name-input");
    const urlIn = document.getElementById("acp-url-input");
    const modelIn = document.getElementById("acp-model-input");
    const keyIn = document.getElementById("acp-key-input");
    const tempIn = document.getElementById("acp-temp-input");
    const linkIn = document.getElementById("acp-link-input");

    if (nameIn) nameIn.value = "";
    if (urlIn) urlIn.value = "";
    if (modelIn) modelIn.value = "";
    if (keyIn) keyIn.value = "";
    if (tempIn) tempIn.value = "0.2";
    if (linkIn) linkIn.value = "";

    modal.classList.remove("hide");
}

// Сохранение нового кастомного OpenAI провайдера
async function saveCustomProvider() {
    const nameInput = document.getElementById("acp-name-input");
    const urlInput = document.getElementById("acp-url-input");
    const modelInput = document.getElementById("acp-model-input");
    const keyInput = document.getElementById("acp-key-input");
    const tempInput = document.getElementById("acp-temp-input");
    const linkInput = document.getElementById("acp-link-input");
    const saveBtn = document.getElementById("acp-save-btn");
    const modal = document.getElementById("add-custom-provider-modal");

    const name = nameInput ? nameInput.value.trim() : "";
    const baseUrl = urlInput ? urlInput.value.trim() : "";
    const defaultModel = modelInput ? modelInput.value.trim() : "";
    const initialKey = keyInput ? keyInput.value.trim() : "";
    const temp = tempInput ? parseFloat(tempInput.value) : 0.2;
    const getKeyUrl = linkInput ? linkInput.value.trim() : "";

    if (!name) {
        showToast("Введите название провайдера", "error");
        if (nameInput) nameInput.focus();
        return;
    }
    if (!baseUrl) {
        showToast("Введите Base URL эндпоинта", "error");
        if (urlInput) urlInput.focus();
        return;
    }
    if (!defaultModel) {
        showToast("Укажите имя модели по умолчанию", "error");
        if (modelInput) modelInput.focus();
        return;
    }

    if (saveBtn) {
        saveBtn.disabled = true;
        saveBtn.textContent = "Создание...";
    }

    try {
        const payload = {
            name: name,
            base_url: baseUrl,
            default_model: defaultModel,
            initial_key: initialKey || undefined,
            temperature: isNaN(temp) ? 0.2 : temp,
            get_key_url: getKeyUrl || undefined
        };

        const res = await fetch("/api/providers/custom", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify(payload)
        });

        if (res.ok) {
            const data = await res.json();
            showToast(`Провайдер «${name}» успешно создан!`, "success");
            if (modal) modal.classList.add("hide");

            await loadUnifiedProviders();
            renderProvidersCards();

            // Открываем детальную настройку нового провайдера
            if (data.provider && data.provider.id) {
                openProviderDetailModal(data.provider.id);
            }
        } else {
            const err = await res.json().catch(() => ({}));
            showToast(`Ошибка создания: ${err.detail || 'Не удалось создать провайдер'}`, "error");
        }
    } catch (e) {
        console.error("Error creating custom provider:", e);
        showToast("Сетевая ошибка при создании провайдера", "error");
    } finally {
        if (saveBtn) {
            saveBtn.disabled = false;
            saveBtn.textContent = "Создать провайдер";
        }
    }
}

// Удаление кастомного провайдера
async function deleteCustomProvider(providerId) {
    if (!providerId) return;
    const provider = unifiedProvidersMap[providerId];
    const name = provider ? provider.name : providerId;

    const confirmed = await showConfirm(`Удалить кастомный провайдер «${name}» и все его настройки?`);
    if (!confirmed) return;

    try {
        const res = await fetch(`/api/providers/custom/${encodeURIComponent(providerId)}`, {
            method: "DELETE"
        });

        if (res.ok) {
            showToast(`Провайдер «${name}» удален`, "success");
            expandedProviderId = null;
            currentDetailProviderId = null;
            await loadUnifiedProviders();
            renderProvidersCards();
        } else {
            const err = await res.json().catch(() => ({}));
            showToast(`Ошибка удаления: ${err.detail || 'Не удалось удалить'}`, "error");
        }
    } catch (e) {
        console.error("Error deleting custom provider:", e);
        showToast("Сетевая ошибка при удалении", "error");
    }
}

// Запуск динамической синхронизации моделей через API провайдера
async function syncProviderModels(provider = "all") {
    const syncIcons = [document.getElementById("catalog-sync-icon")].filter(Boolean);
    const btnTexts = [document.getElementById("catalog-sync-btn-text")].filter(Boolean);

    syncIcons.forEach(icon => icon.classList.add("spinning"));
    btnTexts.forEach(btn => {
        btn.dataset.orig = btn.textContent;
        btn.textContent = "Обновляем…";
    });

    try {
        const response = await fetch("/api/models/sync", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ provider: provider || "all" })
        });

        if (response.ok) {
            const data = await response.json();
            const total = data.total || 0;
            showToast(`Синхронизировано моделей: ${total}`, "success");

            // Если открыт каталог, обновляем и его
            const catalogModal = document.getElementById("models-catalog-modal");
            if (catalogModal && !catalogModal.classList.contains("hide")) {
                await loadAndRenderCatalog(currentCatalogProviderFilter);
            }
        } else {
            const err = await response.json().catch(() => ({}));
            showToast(`Ошибка синхронизации: ${err.detail || 'Не удалось получить модели'}`, "error");
        }
    } catch (e) {
        console.error("Error syncing models:", e);
        showToast("Сетевая ошибка при синхронизации моделей с API", "error");
    } finally {
        syncIcons.forEach(icon => icon.classList.remove("spinning"));
        btnTexts.forEach(btn => {
            if (btn.dataset.orig) btn.textContent = btn.dataset.orig;
        });
    }
}

// ----------------------------------------------------
// Модальное окно: Каталог моделей LLM
// ----------------------------------------------------

async function openModelsCatalogModal(providerFilter = "all") {
    const modal = document.getElementById("models-catalog-modal");
    if (!modal) return;
    modal.classList.remove("hide");
    await loadAndRenderCatalog(providerFilter);
}

async function loadAndRenderCatalog(providerFilter = "all") {
    currentCatalogProviderFilter = providerFilter || "all";
    const grid = document.getElementById("models-catalog-grid");
    if (grid && !cachedCatalogModels.length) grid.innerHTML = '<div class="pv-empty">Загружаем каталог…</div>';

    try {
        const res = await fetch("/api/models?catalog=true");
        if (res.ok) {
            const data = await res.json();
            cachedCatalogModels = data.catalog || [];
        }
    } catch (e) {
        console.error("Error loading catalog models:", e);
    }

    renderCatalogTabs();
    renderCatalogCards();
}

// Контекст в коротком виде: 1000000 → 1M, 128000 → 128K
function formatContextWindow(v) {
    const n = Number(String(v || "").replace(/[^\d]/g, ""));
    if (!n) return v ? String(v) : "";
    if (n >= 1e6) return `${+(n / 1e6).toFixed(1)}M`;
    if (n >= 1e3) return `${Math.round(n / 1e3)}K`;
    return String(n);
}

function catalogProviderConnected(prov) {
    return !!prov && prov.is_enabled !== false && (prov.keys_count || 0) > 0;
}

function renderCatalogTabs() {
    const container = document.getElementById("catalog-provider-tabs");
    if (!container) return;
    container.innerHTML = "";

    const counts = {};
    cachedCatalogModels.forEach(m => { counts[m.provider] = (counts[m.provider] || 0) + 1; });
    const providers = Object.values(unifiedProvidersMap)
        .filter(p => counts[p.id])
        .sort((a, b) => (catalogProviderConnected(b) - catalogProviderConnected(a)) || ((a.priority || 999) - (b.priority || 999)));
    const tabs = [{ id: "all", name: "Все", count: cachedCatalogModels.length }, ...providers.map(p => ({ ...p, count: counts[p.id] }))];

    tabs.forEach(t => {
        const btn = document.createElement("button");
        btn.type = "button";
        btn.className = "catalog-filter" + (t.id === currentCatalogProviderFilter ? " active" : "");
        btn.innerHTML = `${t.id === "all" ? "" : providerMark(t)}<span>${escapeHtml(t.id === "all" ? t.name : providerCleanName(t))}</span><span class="catalog-filter-count">${t.count}</span>`;
        btn.addEventListener("click", () => {
            currentCatalogProviderFilter = t.id;
            renderCatalogTabs();
            renderCatalogCards();
        });
        container.appendChild(btn);
    });
}

function renderCatalogCards() {
    const grid = document.getElementById("models-catalog-grid");
    const statsInfo = document.getElementById("catalog-stats-info");
    const searchInput = document.getElementById("catalog-search-input");
    if (!grid) return;

    const searchVal = searchInput ? searchInput.value.toLowerCase().trim() : "";
    const filtered = cachedCatalogModels.filter(m => {
        if (currentCatalogProviderFilter !== "all" && m.provider !== currentCatalogProviderFilter) return false;
        if (!searchVal) return true;
        return `${m.provider} ${m.model_id} ${m.display_name || ""} ${m.description || ""}`.toLowerCase().includes(searchVal);
    });

    const synced = cachedCatalogModels.map(m => m.last_synced).filter(Boolean).sort().pop();
    if (statsInfo) {
        const when = synced ? ` · обновлено ${synced.replace("T", " ").slice(0, 16)}` : "";
        statsInfo.textContent = `${filtered.length} из ${cachedCatalogModels.length} моделей${when}`;
    }

    if (filtered.length === 0) {
        grid.innerHTML = '<div class="pv-empty">Ничего не нашлось — попробуйте другой запрос.</div>';
        return;
    }

    // Группы по провайдерам: сначала подключённые (в порядке очереди), внутри — выбранная модель первой
    const groups = new Map();
    filtered.forEach(m => {
        if (!groups.has(m.provider)) groups.set(m.provider, []);
        groups.get(m.provider).push(m);
    });
    const order = [...groups.keys()].sort((a, b) => {
        const pa = unifiedProvidersMap[a], pb = unifiedProvidersMap[b];
        return (catalogProviderConnected(pb) - catalogProviderConnected(pa))
            || (((pa && pa.priority) || 999) - ((pb && pb.priority) || 999));
    });

    grid.innerHTML = "";
    order.forEach(pid => {
        const prov = unifiedProvidersMap[pid];
        const info = prov || { id: pid, name: pid };
        const connected = catalogProviderConnected(prov);
        const models = groups.get(pid).sort((a, b) =>
            ((prov && prov.active_model === b.model_id) - (prov && prov.active_model === a.model_id)));

        if (currentCatalogProviderFilter === "all") {
            const label = document.createElement("div");
            label.className = "pv-group-label catalog-group";
            label.innerHTML = `${providerMark(info)}<span>${escapeHtml(providerCleanName(info))}</span>`
                + `<span class="catalog-group-note">${connected ? "" : (prov && prov.is_enabled === false ? "отключён" : "нет ключей")}</span>`;
            grid.appendChild(label);
        }

        models.forEach(m => {
            const isSelected = !!prov && prov.active_model === m.model_id;
            const isActive = isSelected && connected;
            const name = m.display_name || m.model_id;
            const ctx = formatContextWindow(m.context_window);
            const desc = m.description && m.description !== "Модель провайдера" ? m.description : "";

            const row = document.createElement("div");
            row.className = "catalog-row" + (isSelected ? " selected" : "");
            if (desc) row.title = desc;
            row.innerHTML = `
                <span class="catalog-row-main">
                    <span class="catalog-row-name">${escapeHtml(name)}</span>
                    ${name !== m.model_id ? `<span class="catalog-row-id">${escapeHtml(m.model_id)}</span>` : ""}
                </span>
                ${ctx ? `<span class="catalog-meta" title="Контекстное окно, токенов">${escapeHtml(ctx)}</span>` : ""}
                ${m.is_free ? '<span class="catalog-meta free">free</span>' : ""}
                ${isSelected
                    ? `<span class="pv-tag ${isActive ? "ok" : ""}"${isActive ? "" : ' title="Модель выбрана, но провайдер не используется: добавьте ключ в настройках"'}>${isActive ? "используется" : "выбрана"}</span>`
                    : '<button type="button" class="btn btn-secondary btn-sm catalog-pick">Выбрать</button>'}`;
            const pick = row.querySelector(".catalog-pick");
            if (pick) pick.addEventListener("click", () => selectModelFromCatalog(m.provider, m.model_id));
            grid.appendChild(row);
        });
    });
}

async function selectModelFromCatalog(providerId, modelId) {
    try {
        const res = await fetch("/api/models/select", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ provider: providerId, model_id: modelId })
        });

        if (res.ok) {
            showToast(`Модель ${modelId} выбрана активной!`, "success");
            await loadUnifiedProviders();
            renderProvidersCards();
            await loadAndRenderCatalog(currentCatalogProviderFilter);
        } else {
            showToast("Не удалось активировать модель", "error");
        }
    } catch (e) {
        console.error("Error selecting model:", e);
        showToast("Ошибка при выборе модели", "error");
    }
}

function updateDryRunBadge(isDryRun) {
    const badge = document.getElementById("dryrun-badge");
    if (badge) {
        if (isDryRun) {
            badge.classList.remove("hide");
        } else {
            badge.classList.add("hide");
        }
    }
}

// Подгрузка резюме в выпадающий список
async function loadResumesDropdown(selectedResumeId) {
    const select = document.getElementById("resume-select");
    const resumeGroup = document.getElementById("resume-group");
    
    try {
        const response = await fetch("/api/resumes");
        const data = response.ok ? await response.json() : { resumes: [] };
        
        select.innerHTML = "";
        select.disabled = currentPlatform === "habr";
        
        // На Хабр Карьере резюме одно — профиль аккаунта; у Hirify анкет может быть несколько
        if (currentPlatform === "habr") {
            const profile = (data.resumes || [])[0];
            const opt = document.createElement("option");
            opt.value = profile ? profile.id : "";
            opt.textContent = profile ? profile.title : (response.ok ? "Войдите, чтобы загрузить профиль" : "Профиль сейчас недоступен");
            select.appendChild(opt);
            resumeGroup.classList.remove("hide");
            return;
        }
        
        // Добавляем пункт "Все резюме (Автовыбор ИИ)"
        const allOpt = document.createElement("option");
        allOpt.value = "all";
        allOpt.textContent = "Все резюме (автовыбор ИИ)";
        select.appendChild(allOpt);
        
        if (!response.ok) {
            // Список недоступен (например, браузер занят сканированием) — не теряем сохранённый выбор
            keepSavedResumeOption(select, selectedResumeId);
            resumeGroup.classList.remove("hide");
        } else if (data.resumes && data.resumes.length > 0) {
            data.resumes.forEach(r => {
                const opt = document.createElement("option");
                opt.value = r.id;
                opt.dataset.title = r.title;
                opt.textContent = r.title;
                select.appendChild(opt);
            });
            
            if (selectedResumeId && selectedResumeId !== "all") {
                let matched = false;
                for (let opt of select.options) {
                    if (opt.value === selectedResumeId || opt.dataset.title === selectedResumeId) {
                        select.value = opt.value;
                        matched = true;
                        break;
                    }
                }
                if (!matched) {
                    select.value = "all";
                }
            } else {
                select.value = "all";
            }
            resumeGroup.classList.remove("hide");
        } else {
            select.value = "all";
            resumeGroup.classList.remove("hide");
        }
    } catch (e) {
        console.error("Error loading resumes:", e);
        select.innerHTML = '<option value="all">Все резюме (автовыбор ИИ)</option>';
        keepSavedResumeOption(select, selectedResumeId);
    }
}

// Выбранное резюме сервер хранит отдельно для hh.ru и Hirify — после смены площадки берём её значение
async function refreshResumeSetting() {
    try {
        const response = await fetch("/api/settings");
        if (response.ok) userSettings.resume_id = (await response.json()).resume_id;
    } catch (e) {
        console.error("Error loading resume setting:", e);
    }
}

function keepSavedResumeOption(select, selectedResumeId) {
    if (!selectedResumeId || selectedResumeId === "all") {
        select.value = "all";
        return;
    }
    const opt = document.createElement("option");
    opt.value = selectedResumeId;
    opt.textContent = "Сохранённое резюме (список сейчас недоступен)";
    select.appendChild(opt);
    select.value = selectedResumeId;
}

let settingsSaveTimer = null;
function scheduleSettingsSave(delay) {
    clearTimeout(settingsSaveTimer);
    settingsSaveTimer = setTimeout(saveSettings, delay);
}

// Сохранение настроек поиска
async function saveSettings() {
    clearTimeout(settingsSaveTimer);
    
    const queries = document.getElementById("queries-input").value
        .split(",")
        .map(q => q.trim())
        .filter(Boolean);
        
    const modalAppsInput = document.getElementById("modal-limit-apps-input");
    const modalProcInput = document.getElementById("modal-limit-proc-input");

    const payload = {
        queries: queries,
        source_modes: currentSourceModes(),
        hirify_specializations: hirifyTreeLoaded ? [...hirifySpecSelected] : null,
        area_id: document.getElementById("area-select").value,
        threshold: parseInt(document.getElementById("threshold-range").value, 10),
        // На Хабре в списке один профиль аккаунта — выбор резюме hh.ru не трогаем
        resume_id: currentPlatform === "habr" ? (userSettings.resume_id || "all") : document.getElementById("resume-select").value,
        dry_run: document.getElementById("dryrun-toggle").checked,
        stop_condition: currentSelectedLimitMode || userSettings.stop_condition || "both",
        limit_applications: modalAppsInput ? (parseInt(modalAppsInput.value, 10) || 10) : (userSettings.limit_applications || 10),
        limit_processed: modalProcInput ? (parseInt(modalProcInput.value, 10) || 20) : (userSettings.limit_processed || 20),
        freshness_mode: userSettings.freshness_mode || "off",
        freshness_max_days: userSettings.freshness_max_days || 7
    };
    
    try {
        const response = await fetch("/api/settings", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify(payload)
        });
        
        if (response.ok) {
            flashSettingsSaved();
            // null — поле не трогали (дерево или источники ещё не отрисованы), в настройках оставляем прежнее
            userSettings = { ...userSettings, ...Object.fromEntries(Object.entries(payload).filter(([, v]) => v !== null)) };
            updateLimitsModalUIFromSettings();
        }
    } catch (e) {
        console.error("Error saving settings:", e);
    }
}

// ==========================================================================
// Источники вакансий и фильтр специализаций Hirify
// ==========================================================================
let hirifyTreeLoaded = false;
const hirifySpecSelected = new Set();
let hirifyActiveGroup = null;
const SOURCE_MODE_LABELS = { off: "Выкл", eval: "Оценка", apply: "Отклик" };

// Источники Hirify: три режима на каждый — выкл / только оценка / оценка и отклик
function renderSourcesGrid() {
    const grid = document.getElementById("sources-grid");
    if (!grid) return;
    fetch("/api/sources").then(r => r.json()).then(({ sources }) => {
        grid.innerHTML = "";
        sources.forEach(src => {
            const row = document.createElement("div");
            row.className = "source-row" + (src.applicable ? "" : " locked");
            row.dataset.source = src.key;
            row.dataset.mode = src.mode;
            const info = document.createElement("div");
            const title = document.createElement("strong");
            title.textContent = src.title;
            const note = document.createElement("small");
            note.textContent = src.applicable ? "Оценка и отклик доступны" : "Пока только оценка — отклик скоро";
            info.append(title, note);
            const seg = document.createElement("div");
            seg.className = "seg mode-seg no-anim";
            const thumb = document.createElement("span");
            thumb.className = "seg-thumb";
            thumb.setAttribute("aria-hidden", "true");
            seg.appendChild(thumb);
            ["off", "eval", "apply"].forEach(mode => {
                const btn = document.createElement("button");
                btn.type = "button";
                btn.dataset.mode = mode;
                btn.textContent = mode === "apply" && !src.applicable ? "Отклик · скоро" : SOURCE_MODE_LABELS[mode];
                btn.classList.toggle("active", src.mode === mode);
                btn.disabled = mode === "apply" && !src.applicable;
                btn.addEventListener("click", () => {
                    if (row.dataset.mode === mode) return;
                    seg.querySelectorAll("button").forEach(b => b.classList.toggle("active", b === btn));
                    moveSegThumb(seg);
                    reorderSourceRows(grid, () => { row.dataset.mode = mode; });
                    updateSourcesCount();
                    scheduleSettingsSave(400);
                });
                seg.appendChild(btn);
            });
            row.append(info, seg);
            grid.appendChild(row);
        });
        updateSourcesCount();
        syncSourceThumbs();
    }).catch(e => console.error("Не удалось загрузить источники:", e));
}

// Бегунки ставим без анимации: пока окно скрыто, у кнопок нет размеров
function syncSourceThumbs() {
    const segs = document.querySelectorAll("#sources-grid .mode-seg");
    segs.forEach(seg => { seg.classList.add("no-anim"); moveSegThumb(seg); });
    requestAnimationFrame(() => segs.forEach(seg => seg.classList.remove("no-anim")));
}

// Смена режима переставляет строку (CSS order) — плавно переносим строки со старых мест на новые (FLIP)
function reorderSourceRows(grid, change) {
    const rows = [...grid.querySelectorAll(".source-row")];
    const before = new Map(rows.map(r => [r, r.getBoundingClientRect().top]));
    change();
    if (window.matchMedia("(prefers-reduced-motion: reduce)").matches) return;
    rows.forEach(r => {
        const dy = before.get(r) - r.getBoundingClientRect().top;
        if (!dy) return;
        r.animate([{ transform: `translateY(${dy}px)` }, { transform: "translateY(0)" }],
            { duration: 420, easing: "cubic-bezier(.2, .8, .2, 1)" });
    });
}

// null — строки ещё не отрисованы; тогда сохранение не трогает режимы
function currentSourceModes() {
    const rows = document.querySelectorAll("#sources-grid .source-row");
    if (!rows.length) return null;
    return Object.fromEntries([...rows].map(r => [r.dataset.source, r.dataset.mode]));
}

function updateSourcesCount() {
    const modes = currentSourceModes();
    const label = document.getElementById("sources-count");
    if (!label || !modes) return;
    const values = Object.values(modes);
    const active = values.filter(m => m !== "off").length;
    label.textContent = active === values.length ? "Все" : `${active} из ${values.length}`;
}

// Специализации: слева группы с числом выбранных, справа — специализации выбранной группы
function specializationCodes(spec) {
    return [spec.code, ...(spec.children || []).flatMap(specializationCodes)];
}

async function loadHirifySpecializations() {
    if (hirifyTreeLoaded) return;
    const groupsEl = document.getElementById("hirify-spec-groups");
    try {
        const response = await fetch("/api/hirify/specializations");
        if (!response.ok) throw new Error(`HTTP ${response.status}`);
        const data = await response.json();
        hirifySpecSelected.clear();
        data.selected.forEach(code => hirifySpecSelected.add(code));
        hirifyTreeLoaded = true;
        hirifyGroups = data.tree.groups;
        hirifyActiveGroup = hirifyGroups[0]?.code || null;
        renderSpecializationGroups();
    } catch (e) {
        groupsEl.textContent = "Не удалось загрузить специализации Hirify.";
        console.error("Не удалось загрузить специализации Hirify:", e);
    }
    updateHirifySpecSummary();
}

let hirifyGroups = [];

function renderSpecializationGroups() {
    const groupsEl = document.getElementById("hirify-spec-groups");
    groupsEl.innerHTML = "";
    hirifyGroups.forEach(group => {
        const codes = group.specializations.flatMap(specializationCodes);
        const count = codes.filter(c => hirifySpecSelected.has(c)).length;
        const btn = document.createElement("button");
        btn.type = "button";
        btn.className = "spec-group-btn" + (group.code === hirifyActiveGroup ? " on" : "");
        const name = document.createElement("span");
        name.textContent = group.header;
        const badge = document.createElement("b");
        badge.textContent = count ? String(count) : "";
        btn.append(name, badge);
        btn.addEventListener("click", () => {
            hirifyActiveGroup = group.code;
            renderSpecializationGroups();
        });
        groupsEl.appendChild(btn);
    });
    renderSpecializationList();
}

function renderSpecializationList() {
    const list = document.getElementById("hirify-spec-list");
    list.innerHTML = "";
    const group = hirifyGroups.find(g => g.code === hirifyActiveGroup);
    if (!group) return;
    const head = document.createElement("div");
    head.className = "spec-list-head";
    head.textContent = group.header;
    list.appendChild(head);
    group.specializations.forEach(spec => list.appendChild(specializationNode(spec, 0)));
}

function specializationNode(spec, depth) {
    const wrap = document.createElement("div");
    wrap.className = "spec-node";
    wrap.style.paddingLeft = `${depth * 18}px`;
    const label = document.createElement("label");
    label.className = "spec-row";
    const input = document.createElement("input");
    input.type = "checkbox";
    input.dataset.code = spec.code;
    input.checked = hirifySpecSelected.has(spec.code);
    input.addEventListener("change", () => {
        if (input.checked) hirifySpecSelected.add(spec.code);
        else hirifySpecSelected.delete(spec.code);
        updateHirifySpecSummary();
        renderSpecializationGroups();
        scheduleSettingsSave(400);
    });
    const text = document.createElement("span");
    text.textContent = spec.name;
    label.append(input, text);
    wrap.appendChild(label);
    (spec.children || []).forEach(child => wrap.appendChild(specializationNode(child, depth + 1)));
    return wrap;
}

function specializationNames() {
    const names = new Map();
    const walk = spec => { names.set(spec.code, spec.name); (spec.children || []).forEach(walk); };
    hirifyGroups.forEach(group => group.specializations.forEach(walk));
    return names;
}

function updateHirifySpecSummary() {
    const names = specializationNames();
    const selected = [...hirifySpecSelected].map(code => [code, names.get(code) || code]);
    const summary = document.getElementById("hirify-spec-summary");
    if (summary) {
        summary.textContent = !selected.length ? "Вся лента"
            : selected.length <= 2 ? selected.map(([, name]) => name).join(", ") : `Выбрано: ${selected.length}`;
    }
    // Над деревом — выбранные специализации; клик по метке снимает выбор
    const chips = document.getElementById("hirify-spec-chips");
    if (!chips) return;
    chips.innerHTML = "";
    selected.forEach(([code, name]) => {
        const chip = document.createElement("button");
        chip.type = "button";
        chip.className = "spec-chip";
        chip.title = "Убрать";
        const x = document.createElement("span");
        x.textContent = "×";
        chip.append(name, x);
        chip.addEventListener("click", () => {
            hirifySpecSelected.delete(code);
            renderSpecializationGroups();
            updateHirifySpecSummary();
            scheduleSettingsSave(400);
        });
        chips.appendChild(chip);
    });
}

// Окна фильтров Hirify открываются и закрываются так же, как остальные окна настроек
function openFilterModal(id) {
    document.getElementById(id)?.classList.remove("hide");
}

function closeFilterModal(id) {
    document.getElementById(id)?.classList.add("hide");
}

function wireFilterModals() {
    document.getElementById("open-spec-modal-btn")?.addEventListener("click", () => {
        openFilterModal("hirify-spec-modal");
        loadHirifySpecializations();
    });
    document.getElementById("open-sources-modal-btn")?.addEventListener("click", () => {
        openFilterModal("sources-modal");
        syncSourceThumbs();
    });
    ["spec-modal-close-btn", "spec-modal-done-btn"].forEach(id => {
        document.getElementById(id)?.addEventListener("click", () => closeFilterModal("hirify-spec-modal"));
    });
    ["sources-modal-close-btn", "sources-modal-done-btn"].forEach(id => {
        document.getElementById(id)?.addEventListener("click", () => closeFilterModal("sources-modal"));
    });
    document.getElementById("spec-modal-reset-btn")?.addEventListener("click", () => {
        hirifySpecSelected.clear();
        renderSpecializationGroups();
        updateHirifySpecSummary();
        scheduleSettingsSave(400);
    });
}

function flashSettingsSaved() {
    const hint = document.getElementById("settings-saved-hint");
    if (!hint) return;
    hint.textContent = "Сохранено ✓";
    hint.classList.add("saved");
    clearTimeout(flashSettingsSaved.timer);
    flashSettingsSaved.timer = setTimeout(() => {
        hint.textContent = "Настройки сохраняются автоматически";
        hint.classList.remove("saved");
    }, 1600);
}

// ==========================================================================
// Логика модального окна лимитов и автоостановки (Dedicated Limits Modal)
// ==========================================================================
let currentSelectedLimitMode = "both";

function initLimitsModalListeners() {
    const modeCards = document.querySelectorAll(".limit-mode-card");
    const appsInput = document.getElementById("modal-limit-apps-input");
    const procInput = document.getElementById("modal-limit-proc-input");
    const presetPills = document.querySelectorAll(".preset-pill");

    // Клик по карточкам режима
    modeCards.forEach(card => {
        card.addEventListener("click", () => {
            const mode = card.dataset.mode;
            setLimitMode(mode, true);
        });
        card.addEventListener("keydown", (e) => {
            if (e.key === "Enter" || e.key === " ") {
                e.preventDefault();
                setLimitMode(card.dataset.mode, true);
            }
        });
    });

    // Изменение значений в инпутах
    if (appsInput) {
        appsInput.addEventListener("input", () => {
            syncPresetPillActiveState("modal-limit-apps-input", appsInput.value);
            updateLimitsSummaryText();
        });
    }
    if (procInput) {
        procInput.addEventListener("input", () => {
            syncPresetPillActiveState("modal-limit-proc-input", procInput.value);
            updateLimitsSummaryText();
        });
    }

    const freshnessToggle = document.getElementById("modal-freshness-toggle");
    if (freshnessToggle) {
        freshnessToggle.addEventListener("change", () => {
            setFreshnessFieldVisibility(freshnessToggle.checked);
            updateLimitsSummaryText();
        });
    }

    // Быстрые пресеты (5, 10, 20, 25, 50, 100)
    presetPills.forEach(pill => {
        pill.addEventListener("click", (e) => {
            e.preventDefault();
            const targetId = pill.dataset.target;
            const val = pill.dataset.val;
            const targetInput = document.getElementById(targetId);
            if (targetInput) {
                targetInput.value = val;
                syncPresetPillActiveState(targetId, val);
                updateLimitsSummaryText();
            }
        });
    });

}

function setLimitMode(mode, animated = true) {
    currentSelectedLimitMode = mode;
    const modeCards = document.querySelectorAll(".limit-mode-card");
    modeCards.forEach(c => {
        c.classList.toggle("active", c.dataset.mode === mode);
        c.setAttribute("aria-checked", String(c.dataset.mode === mode));
    });

    const appsWrapper = document.getElementById("limit-applications-wrapper");
    const procWrapper = document.getElementById("limit-processed-wrapper");

    if (mode === "applications") {
        if (appsWrapper) appsWrapper.classList.remove("collapsed");
        if (procWrapper) procWrapper.classList.add("collapsed");
    } else if (mode === "processed") {
        if (appsWrapper) appsWrapper.classList.add("collapsed");
        if (procWrapper) procWrapper.classList.remove("collapsed");
    } else {
        // both
        if (appsWrapper) appsWrapper.classList.remove("collapsed");
        if (procWrapper) procWrapper.classList.remove("collapsed");
    }

    updateLimitsSummaryText();
}

function updateLimitsSummaryText() {
    const summaryText = document.getElementById("modal-limit-summary-text");
    const appsInput = document.getElementById("modal-limit-apps-input");
    const procInput = document.getElementById("modal-limit-proc-input");

    const nApps = appsInput ? (parseInt(appsInput.value, 10) || 10) : 10;
    const nProc = procInput ? (parseInt(procInput.value, 10) || 20) : 20;

    let text = "";

    if (currentSelectedLimitMode === "applications") {
        text = `Запуск остановится после ${nApps} отправленных откликов, сколько бы вакансий ни пришлось просмотреть.`;
    } else if (currentSelectedLimitMode === "processed") {
        text = `Запуск остановится после оценки ${nProc} вакансий, сколько бы откликов ни получилось.`;
    } else {
        text = `Запуск остановится после ${nApps} откликов или ${nProc} оценённых вакансий — что наступит раньше.`;
    }

    const freshnessToggle = document.getElementById("modal-freshness-toggle");
    const daysInput = document.getElementById("modal-freshness-days-input");
    if (freshnessToggle && freshnessToggle.checked) {
        const days = parseInt(daysInput ? daysInput.value : "7", 10) || 7;
        text += days === 1
            ? " Обрабатываются только вакансии, созданные за последние 24 ч, от новых к старым."
            : ` Вакансии обходятся от новых к старым: сначала созданные за 24 ч, затем окно расширяется до ${days} дней.`;
    }

    if (summaryText) summaryText.textContent = text;
}

function syncPresetPillActiveState(targetId, currentVal) {
    const pills = document.querySelectorAll(`.preset-pill[data-target="${targetId}"]`);
    pills.forEach(p => {
        if (String(p.dataset.val) === String(currentVal)) {
            p.classList.add("active");
        } else {
            p.classList.remove("active");
        }
    });
}

function updateLimitsModalUIFromSettings() {
    const mode = userSettings.stop_condition || "both";
    currentSelectedLimitMode = mode;

    const appsInput = document.getElementById("modal-limit-apps-input");
    const procInput = document.getElementById("modal-limit-proc-input");

    const nApps = userSettings.limit_applications !== undefined ? userSettings.limit_applications : 10;
    const nProc = userSettings.limit_processed !== undefined ? userSettings.limit_processed : 20;

    if (appsInput) {
        appsInput.value = nApps;
        syncPresetPillActiveState("modal-limit-apps-input", nApps);
    }
    if (procInput) {
        procInput.value = nProc;
        syncPresetPillActiveState("modal-limit-proc-input", nProc);
    }

    const freshnessToggle = document.getElementById("modal-freshness-toggle");
    const daysInput = document.getElementById("modal-freshness-days-input");
    const freshDays = userSettings.freshness_max_days || 7;
    if (freshnessToggle) freshnessToggle.checked = userSettings.freshness_mode === "fresh_first";
    if (daysInput) {
        daysInput.value = freshDays;
        syncPresetPillActiveState("modal-freshness-days-input", freshDays);
    }
    setFreshnessFieldVisibility(userSettings.freshness_mode === "fresh_first");

    setLimitMode(mode, false);
    updateLimitsSummaryText();
}

function setFreshnessFieldVisibility(enabled) {
    const wrapper = document.getElementById("freshness-days-wrapper");
    if (wrapper) wrapper.classList.toggle("collapsed", !enabled);
}

// Сохранение лимитов из вкладки «Лимиты» (вызывается общей кнопкой «Сохранить»)
async function saveLimitsSettings() {
    const appsInput = document.getElementById("modal-limit-apps-input");
    const procInput = document.getElementById("modal-limit-proc-input");

    const nApps = appsInput ? (parseInt(appsInput.value, 10) || 10) : 10;
    const nProc = procInput ? (parseInt(procInput.value, 10) || 20) : 20;
    const freshnessToggle = document.getElementById("modal-freshness-toggle");
    const daysInput = document.getElementById("modal-freshness-days-input");

    const updatedSettings = {
        ...userSettings,
        stop_condition: currentSelectedLimitMode,
        limit_applications: nApps,
        limit_processed: nProc,
        freshness_mode: freshnessToggle && freshnessToggle.checked ? "fresh_first" : "off",
        freshness_max_days: parseInt(daysInput ? daysInput.value : "7", 10) || 7
    };
    const unchanged = ["stop_condition", "limit_applications", "limit_processed", "freshness_mode", "freshness_max_days"]
        .every(k => String(updatedSettings[k]) === String(userSettings[k]));
    if (unchanged) return true;

    try {
        const response = await fetch("/api/settings", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify(updatedSettings)
        });
        if (!response.ok) throw new Error(`HTTP ${response.status}`);
        userSettings = updatedSettings;
        updateLimitsModalUIFromSettings();
        return true;
    } catch (e) {
        console.error("Error saving limits settings:", e);
        return false;
    }
}

// Запуск сканирования
async function startScanning() {
    const btn = document.getElementById("start-scan-btn");
    if (btn && btn.hasAttribute("disabled")) {
        const reason = btn.getAttribute("title") || `Запуск анализа недоступен: проверьте авторизацию на ${pfUi().name} и статус AI провайдеров.`;
        showToast(`${reason}`, "warning");
        return;
    }
    if (isPolling) return;
    
    // Блокируем кнопку на время запроса, чтобы двойной клик не отправил два запуска
    if (btn) btn.setAttribute("disabled", "true");
    let started = false;
    try {
        const response = await fetch("/api/search", { method: "POST" });
        const data = await response.json();
        
        if (data.status === "started") {
            started = true;
            window.hasReportedCompletion = false;
            setScanningState(true);
            showToast("Сканирование и анализ вакансий запущены", "info");
        } else {
            showToast("Ошибка при запуске: " + (data.message || "попробуйте еще раз."), "error");
        }
    } catch (e) {
        console.error("Error starting search:", e);
        showToast("Сетевая ошибка при запуске сканирования", "error");
    } finally {
        if (!started && btn) btn.removeAttribute("disabled");
    }
}

// Остановка сканирования
async function stopScanning() {
    const stopBtn = document.getElementById("stop-scan-btn");
    
    if (stopBtn) {
        stopBtn.setAttribute("disabled", "true");
        const loader = stopBtn.querySelector(".loader");
        const text = stopBtn.querySelector(".btn-text");
        if (loader) loader.classList.remove("hide");
        if (text) text.textContent = "Останавливаем...";
    }
    
    showToast("Запрос на остановку отправлен. Завершаем текущий шаг...", "info");
    
    try {
        const response = await fetch("/api/stop", { method: "POST" });
        const data = await response.json();
        if (data.status === "stopping") {
            // Ожидаем в polling
        }
    } catch (e) {
        console.error("Error stopping search:", e);
        showToast("Ошибка связи при попытке остановить сканирование", "error");
    }
}

// Визуальное состояние сканирования / переоценки
function setScanningState(running) {
    const startBtn = document.getElementById("start-scan-btn");
    const stopBtn = document.getElementById("stop-scan-btn");
    const reanalyzeAllBtn = document.getElementById("reanalyze-all-failed-btn");
    const startLoader = startBtn ? startBtn.querySelector(".loader") : null;
    const startText = startBtn ? startBtn.querySelector(".btn-text") : null;
    const stopLoader = stopBtn ? stopBtn.querySelector(".loader") : null;
    const stopText = stopBtn ? stopBtn.querySelector(".btn-text") : null;
    
    if (running) {
        if (startBtn) startBtn.classList.add("hide");
        if (stopBtn) {
            stopBtn.classList.remove("hide");
            stopBtn.removeAttribute("disabled");
            if (stopLoader) stopLoader.classList.add("hide");
            if (stopText) stopText.innerHTML = `${ic("stop")} Остановить анализ`;
        }
        if (reanalyzeAllBtn) {
            reanalyzeAllBtn.setAttribute("disabled", "true");
            reanalyzeAllBtn.textContent = "Идет анализ...";
        }
        
        startRealtimePolling();
    } else {
        if (stopBtn) {
            stopBtn.classList.add("hide");
            if (stopLoader) stopLoader.classList.add("hide");
        }
        if (startBtn) {
            startBtn.classList.remove("hide");
            startBtn.removeAttribute("disabled");
            if (startLoader) startLoader.classList.add("hide");
            if (startText) startText.textContent = "Запустить сканирование";
        }
        if (reanalyzeAllBtn) {
            reanalyzeAllBtn.removeAttribute("disabled");
            reanalyzeAllBtn.innerHTML = `${ic("refresh")} Переоценить все ошибки`;
        }
        
        stopRealtimePolling();
    }
}

// Запуск частого опроса (раз в 1.5 секунды)
function startRealtimePolling() {
    if (!isPolling) {
        isPolling = true;
        // Опрашиваем часто для плавной реалтайм статистики
        if (pollInterval) clearInterval(pollInterval);
        pollInterval = setInterval(pollScanStatus, 1500);
    }
}

// Остановка частого опроса
function stopRealtimePolling() {
    if (isPolling) {
        clearInterval(pollInterval);
        pollInterval = null;
        isPolling = false;
    }
}

// Опрос статуса фоновой задачи
async function pollScanStatus() {
    try {
        const response = await fetch("/api/status");
        const statusData = await response.json();
        
        // Во время сканирования регулярно подгружаем актуальные вакансии и обновляем счетчики
        const currentId = statusData.pipeline?.currently_processing?.id || null;
        if (window.lastProcessingId !== currentId || !window.lastJobsPolledTime || (Date.now() - window.lastJobsPolledTime) > 3000) {
            window.lastProcessingId = currentId;
            window.lastJobsPolledTime = Date.now();
            await loadJobs(false, false, true);
        }
        
        // Обновляем плашку текущей обработки
        updateProcessingStatus(statusData.pipeline);
        
        if (statusData.pipeline && !statusData.pipeline.is_running && !statusData.pipeline.currently_processing) {
            setScanningState(false);
            await loadJobs(true);
            
            // Финальный сброс уведомления (показываем ровно один раз за запуск)
            if (!window.hasReportedCompletion) {
                window.hasReportedCompletion = true;
                if (statusData.pipeline.last_error) {
                    showToast(`Анализ завершен с ошибкой:\n${statusData.pipeline.last_error}`, "error");
                } else if (statusData.pipeline.last_run_stats) {
                    const s = statusData.pipeline.last_run_stats;
                    const stoppedByUser = statusData.pipeline.last_status === "stopped";
                    const limitNote = {
                        limit_applications: "Достигнут лимит откликов",
                        limit_processed: "Достигнут лимит оценённых вакансий"
                    }[s.stopped_reason];
                    const lines = [
                        stoppedByUser ? "Анализ остановлен пользователем" : (limitNote ? `Анализ завершен: ${limitNote.toLowerCase()}` : `Анализ завершен`),
                        `Обработано: ${s.processed || 0}`,
                        `Подошли: ${s.matched || 0}`,
                        `Откликов: ${s.applied || 0}`,
                        `Ошибок: ${s.failed || 0}`
                    ];
                    if (s.skipped) lines.push(`Недоступны на ${pfUi().name}: ${s.skipped}`);
                    const msg = lines.join("\n");
                    showToast(msg, stoppedByUser ? "info" : "success");
                } else if (statusData.pipeline.last_status === "stopped") {
                    showToast("Анализ остановлен пользователем", "info");
                }
            }
        }
    } catch (e) {
        console.error("Error polling status:", e);
    }
}

let currentFetchId = 0;

function hasJobsChanged(oldList, newList, append) {
    if (append) return true;
    if (!oldList || !newList) return true;
    if (oldList.length !== newList.length) return true;
    for (let i = 0; i < newList.length; i++) {
        if (oldList[i]?.id !== newList[i]?.id || 
            oldList[i]?.status !== newList[i]?.status || 
            oldList[i]?.match_score !== newList[i]?.match_score ||
            String(oldList[i]?.contact_types) !== String(newList[i]?.contact_types)) {
            return true;
        }
    }
    return false;
}

// Загрузка обработанных вакансий из БД (с пагинацией и защитой от race conditions)
async function loadJobs(reset = false, append = false, isSilent = false) {
    if (reset) {
        currentOffset = 0;
        currentJobs = [];
    }
    
    const fetchId = ++currentFetchId;
    const requestedFilter = currentFilter;
    const requestedPlatform = currentPlatform;
    const requestedTypes = activeContactTypes().join(",");
    // Догрузка берёт следующую страницу; обычное/фоновое обновление перезапрашивает всё уже загруженное
    // с начала, иначе после «Показать ещё» список заменялся бы одной последней страницей
    const requestedOffset = append ? currentOffset : 0;
    const requestedLimit = append ? itemsPerPage : currentOffset + itemsPerPage;
    
    try {
        if (!isSilent && !append) {
            setStatsLoading(true);
        }
        const response = await fetch(`/api/jobs?status=${requestedFilter}&limit=${requestedLimit}&offset=${requestedOffset}&contact_filter=${encodeURIComponent(requestedTypes)}`);
        if (!response.ok) {
            if (append) currentOffset = Math.max(0, currentOffset - itemsPerPage);
            if (fetchId === currentFetchId && !isSilent) {
                setStatsLoading(false);
            }
            return;
        }
        const data = await response.json();
        
        // Отбрасываем устаревший ответ, если пользователь уже переключился на другую вкладку
        if (fetchId !== currentFetchId || requestedFilter !== currentFilter || requestedPlatform !== currentPlatform
            || requestedTypes !== activeContactTypes().join(",")) {
            return;
        }
        
        const newJobs = data.jobs || [];
        const changed = hasJobsChanged(currentJobs, newJobs, append);
        
        if (append) {
            currentJobs = [...currentJobs, ...newJobs];
        } else {
            currentJobs = newJobs;
        }
        
        // Кэшируем только первую страницу вкладки "Все" (её и показываем при старте)
        if (requestedFilter === "all" && !requestedTypes && !append && currentOffset === 0) {
            localStorage.setItem(jobsCacheKey("cached_jobs"), JSON.stringify(currentJobs));
            localStorage.setItem(jobsCacheKey("cached_stats"), JSON.stringify(data.stats));
        }
        
        if (!isSilent) {
            setStatsLoading(false);
        }
        renderStatsDom(data.stats);
        if (data.contact_counts) {
            const stats = data.stats || {};
            renderContactChips(data.contact_counts, requestedFilter === "all" ? stats.total : stats[requestedFilter]);
        }
        
        if (changed || reset) {
            renderJobsList(append);
        }
        
        // Управляем кнопкой "Переоценить все ошибки"
        const reanalyzeAllBtn = document.getElementById("reanalyze-all-failed-btn");
        if (reanalyzeAllBtn) {
            if (currentFilter === "failed" && data.stats && data.stats.failed > 0) {
                reanalyzeAllBtn.classList.remove("hide");
            } else {
                reanalyzeAllBtn.classList.add("hide");
            }
        }
        
        // Управляем видимостью кнопки "Показать ещё"
        const loadMoreWrapper = getLoadMoreWrapper();
        if (loadMoreWrapper) {
            if (newJobs.length < requestedLimit) {
                loadMoreWrapper.classList.add("hide");
            } else {
                loadMoreWrapper.classList.remove("hide");
            }
        }
    } catch (e) {
        console.error("Error loading jobs:", e);
        if (append) currentOffset = Math.max(0, currentOffset - itemsPerPage);
        if (fetchId === currentFetchId && !isSilent) {
            setStatsLoading(false);
        }
    }
}

// Показ пульсирующих скелетонов вместо списка
function renderSkeletons() {
    const container = document.getElementById("vacancies-container");
    container.innerHTML = "";
    
    for (let i = 0; i < 3; i++) {
        const skeleton = document.createElement("div");
        skeleton.className = "skeleton-card skeleton-pulse";
        skeleton.style.marginBottom = "12px";
        skeleton.innerHTML = `
            <div>
                <div class="skeleton-text-1"></div>
                <div class="skeleton-text-2"></div>
            </div>
            <div class="skeleton-badge"></div>
        `;
        container.appendChild(skeleton);
    }
}

// Добавление/удаление класса загрузки счетчикам
function setStatsLoading(isLoading) {
    const statValues = document.querySelectorAll(".stat-value");
    statValues.forEach(val => {
        if (isLoading) {
            val.classList.add("loading");
        } else {
            val.classList.remove("loading");
        }
    });
}

// Обновление карточек статистики
// matched = ИИ сказал "подходит" (new + applied + already_applied)
// applied = реально откликнулись
// ignored = ИИ сказал "не подходит"
// failed  = техническая ошибка анализа или отклика
// Рендеринг статистики на DOM
function renderStatsDom(stats) {
    if (!stats) return;
    document.getElementById("stat-total").textContent   = stats.total || 0;
    document.getElementById("stat-matched").textContent  = stats.matched || 0;
    const needsAnsEl = document.getElementById("stat-needs-answers");
    if (needsAnsEl) needsAnsEl.textContent = stats.needs_answers || 0;
    document.getElementById("stat-applied").textContent  = stats.applied || 0;
    document.getElementById("stat-ignored").textContent  = stats.ignored || 0;
    document.getElementById("stat-unsent").textContent   = stats.unsent || 0;
    document.getElementById("stat-rejected").textContent = stats.rejected || 0;
    document.getElementById("stat-failed").textContent   = stats.failed || 0;
    // Полоска под числом — доля от общего количества
    const total = stats.total || 0;
    document.querySelectorAll(".stat-bar i[data-bar]").forEach(bar => {
        const key = bar.dataset.bar;
        const value = key === "all" ? total : (stats[key] || 0);
        bar.style.width = total ? `${Math.min(100, Math.round(value / total * 100))}%` : "0%";
    });
}

// Логотип компании: картинка с площадки поверх заглушки-градиента с первой буквой (если картинка не загрузится — останется буква)
function getCompanyLogoHtml(companyName, logoUrl) {
    if (!companyName) return `<div class="company-logo-placeholder">${ic("building")}</div>`;
    const firstLetter = companyName.trim().charAt(0).toUpperCase();
    
    // Генерируем уникальный градиент на основе буквы
    const colors = [
        ['#3b82f6', '#1d4ed8'], // Blue
        ['#10b981', '#047857'], // Green
        ['#a855f7', '#6b21a8'], // Purple
        ['#f59e0b', '#b45309'], // Orange
        ['#ec4899', '#be185d'], // Pink
        ['#06b6d4', '#0891b2']  // Cyan
    ];
    const idx = firstLetter.charCodeAt(0) % colors.length;
    const grad = colors[idx];
    const img = /^https:\/\//.test(logoUrl || "")
        ? `<img class="company-logo-img" src="${escapeHtml(logoUrl)}" alt="" loading="lazy" referrerpolicy="no-referrer" onerror="this.remove()">`
        : "";
    
    return `<div class="company-logo-placeholder" style="background: linear-gradient(135deg, ${grad[0]}, ${grad[1]});">${escapeHtml(firstLetter)}${img}</div>`;
}

// Определение временной группы вакансии
function getJobTimeGroup(processedAtStr) {
    if (!processedAtStr) return "older";
    
    // SQLite пишется в локальном времени: 'YYYY-MM-DD HH:MM:SS'
    let dateObj;
    if (processedAtStr.includes("T")) {
        dateObj = new Date(processedAtStr);
    } else {
        const parts = processedAtStr.split(/[- :]/);
        if (parts.length >= 6) {
            dateObj = new Date(
                parseInt(parts[0], 10),
                parseInt(parts[1], 10) - 1,
                parseInt(parts[2], 10),
                parseInt(parts[3], 10),
                parseInt(parts[4], 10),
                parseInt(parts[5], 10)
            );
        } else {
            dateObj = new Date(processedAtStr);
        }
    }
    
    if (isNaN(dateObj.getTime())) return "older";
    
    const now = new Date();
    const diffMs = now.getTime() - dateObj.getTime();
    const diffHours = diffMs / (1000 * 60 * 60);
    
    // Последний час (до 60 минут)
    if (diffHours <= 1.0 && diffHours >= -0.1) {
        return "last_hour";
    }
    
    // Сегодня (по календарной дате)
    const isToday = now.getFullYear() === dateObj.getFullYear() &&
                    now.getMonth() === dateObj.getMonth() &&
                    now.getDate() === dateObj.getDate();
    if (isToday) {
        return "today";
    }
    
    // До 2 дней
    const diffDays = diffMs / (1000 * 60 * 60 * 24);
    if (diffDays <= 2) {
        return "two_days";
    }
    
    // До недели (до 7 дней)
    if (diffDays <= 7) {
        return "week";
    }
    
    // Все остальное
    return "older";
}

// Заголовки временных групп
const TIME_GROUPS = [
    { id: "last_hour", title: "Последний час",  icon: "zap" },
    { id: "today",     title: "Сегодня",        icon: "calendar" },
    { id: "two_days",  title: "Последние 2 дня", icon: "clock" },
    { id: "week",      title: "За эту неделю",  icon: "calendar" },
    { id: "older",     title: "Ранее",          icon: "archive" }
];

// Парсинг даты вакансии в миллисекунды
function parseJobDate(processedAtStr) {
    if (!processedAtStr) return 0;
    if (processedAtStr.includes("T")) return new Date(processedAtStr).getTime();
    const parts = processedAtStr.split(/[- :]/);
    if (parts.length >= 6) {
        return new Date(
            parseInt(parts[0], 10),
            parseInt(parts[1], 10) - 1,
            parseInt(parts[2], 10),
            parseInt(parts[3], 10),
            parseInt(parts[4], 10),
            parseInt(parts[5], 10)
        ).getTime();
    }
    return new Date(processedAtStr).getTime();
}

// Рендеринг списка вакансий на основе currentJobs с группировкой по времени
function renderJobsList(append = false) {
    const container = document.getElementById("vacancies-container");
    
    if (currentJobs.length === 0) {
        container.innerHTML = `
            <div class="empty-state">
                <p>Нет вакансий в категории "${getFilterLabel(currentFilter)}"</p>
            </div>
        `;
        return;
    }
    
    // Всегда сортируем вакансии по дате (самые свежие вверху)
    currentJobs.sort((a, b) => {
        return parseJobDate(b.processed_at) - parseJobDate(a.processed_at);
    });

    container.innerHTML = "";
    
    // Группируем вакансии по интервалам
    const grouped = {
        last_hour: [],
        today: [],
        two_days: [],
        week: [],
        older: []
    };
    
    currentJobs.forEach(job => {
        const grp = getJobTimeGroup(job.processed_at);
        if (grouped[grp]) {
            grouped[grp].push(job);
        } else {
            grouped.older.push(job);
        }
    });
    
    // Рендерим только те группы, где есть хотя бы одна вакансия
    const fragment = document.createDocumentFragment();
    TIME_GROUPS.forEach(g => {
        const jobsInGroup = grouped[g.id];
        if (!jobsInGroup || jobsInGroup.length === 0) return;
        
        // Создаем заголовок секции
        const header = document.createElement("div");
        header.className = "timeline-section-header";
        header.innerHTML = `
            <span class="timeline-title">${ic(g.icon)} ${g.title}</span>
            <span class="timeline-badge">${jobsInGroup.length}</span>
            <div class="timeline-divider"></div>
        `;
        fragment.appendChild(header);
        
        // Рендерим карточки группы
        jobsInGroup.forEach(job => {
            const card = document.createElement("div");
            card.className = "vacancy-card";
            card.dataset.id = job.id;
            card.dataset.status = job.status;
            
            let scoreClass = "score-low";
            if (job.match_score >= 80) scoreClass = "score-high";
            else if (job.match_score >= 60) scoreClass = "score-mid";
            
            let statusLabel = getStatusLabel(job.status);
            const logoHtml = getCompanyLogoHtml(job.company, job.logo_url);
            const salaryHtml = job.salary
                ? `<span class="v-salary" title="${escapeHtml(job.salary)}">${ic("wallet")}${escapeHtml(job.salary)}</span>`
                : "";
            const contactBadgesHtml = getContactBadgesHtml(job.contact_types);
            
            let scoreTooltip = `${job.match_score}% Match`;
            if (job.scores_data) {
                try {
                    const s = typeof job.scores_data === "string" ? JSON.parse(job.scores_data) : job.scores_data;
                    if (s) {
                        const blocker = s.has_hard_blocker ? `\nБлокер: ${s.blocker_reason || 'Есть'}` : '';
                        scoreTooltip = `Стек: ${s.stack_score || 0}/30 • Опыт: ${s.experience_score || 0}/25 • Грейд: ${s.grade_score || 0}/20 • Домен: ${s.domain_score || 0}/15 • Формат: ${s.format_score || 0}/10 = ${job.match_score}%${blocker}`;
                    }
                } catch (e) {}
            }

            card.innerHTML = `
                <div class="v-main">
                    ${logoHtml}
                    <div class="v-info" style="flex: 1; min-width: 0;">
                        <h4 class="v-title" style="margin-bottom: 3px; font-weight: 600; line-height: 1.3; color: white;">${escapeHtml(job.title)}</h4>
                        <span class="v-company-salary"><span class="v-company">${escapeHtml(job.company)}</span>${salaryHtml}${contactBadgesHtml}</span>
                    </div>
                </div>
                <div class="v-actions">
                    <span class="score-badge ${scoreClass}" title="${escapeHtml(scoreTooltip)}">${job.match_score}% Match</span>
                    <span class="status-badge status-${job.status}">${statusLabel}</span>
                </div>
            `;
            
            card.addEventListener("click", () => openModal(job));
            fragment.appendChild(card);
        });
    });
    container.appendChild(fragment);
    // Кнопка «Показать ещё» — последним элементом списка, видна только при прокрутке до конца
    const loadMoreWrapper = getLoadMoreWrapper();
    if (loadMoreWrapper) container.appendChild(loadMoreWrapper);
}

function getLoadMoreWrapper() {
    if (!loadMoreWrapperEl) loadMoreWrapperEl = document.getElementById("load-more-wrapper");
    return loadMoreWrapperEl;
}

function getFilterLabel(filter) {
    switch(filter) {
        case "matched": return "Релевантные";
        case "needs_answers": return "Требуют ответа";
        case "applied": return "Отправленные";
        case "unsent": return "Не отправлены";
        case "rejected": return "Отсеяно вручную";
        case "ignored": return "Не подошли";
        case "failed": return "Ошибки";
        default: return "Все";
    }
}

function getStatusLabel(status) {
    switch(status) {
        case "new":            return "Ожидает отклика";
        case "needs_answers":  return "Вопросы";
        case "applied":        return "Откликнут";
        case "already_applied":return "Уже откликнут";
        case "ignored":        return "Не подошёл";
        case "deferred":       return "Отложено";
        case "rejected":       return "Отсеяно";
        case "failed":         return "Ошибка";
        default:               return status || "Новый";
    }
}

// Открытие модального окна просмотра / редактирования вакансии
// Резюме под вакансию: нужно только внешним источникам Hirify, куда отклик уходит не вашей анкетой
function needsTailoredResume(job) {
    return currentPlatform === "hirify" && !!job.source && !isApplyableSource(job.source);
}

// Построчный дифф исходного и итогового резюме (LCS), как в git: удалённые строки — красным, добавленные — зелёным
function diffLines(before, after) {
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

// Внутри пары «удалённая → добавленная» строка подсвечиваем изменившиеся слова, чтобы правку было видно сразу
function diffWords(before, after) {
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

function renderResumeDiff(before, after) {
    const sign = { same: " ", del: "−", add: "+" };
    const lines = diffLines(before, after).map(d => ({ ...d, html: escapeHtml(d.text) }));
    for (let k = 0; k < lines.length - 1; k++) {
        if (lines[k].type === "del" && lines[k + 1].type === "add") [lines[k].html, lines[k + 1].html] = diffWords(lines[k].text, lines[k + 1].text);
    }
    return lines.map(d =>
        `<div class="tr-diff-line ${d.type}"><span class="tr-diff-sign">${sign[d.type]}</span><span>${d.html || "&nbsp;"}</span></div>`
    ).join("");
}

// Уточняющие вопросы перед генерацией: опыт, который по резюме правдоподобен, но не написан
function renderResumeQuestions(container, payload) {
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

async function renderResumeFacts() {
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

// Отдельное окно резюме под вакансию: генерация → (вопросы) → правки и итоговый текст
function openResumeModal(job, data, onChange, autostart = false) {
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

function renderTailoredResume(container, data, jobId) {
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

function openModal(job) {
    const modal = document.getElementById("vacancy-modal");
    
    document.getElementById("modal-vacancy-title").textContent = job.title;
    document.getElementById("modal-vacancy-company").textContent = job.company || "";
    const salaryEl = document.getElementById("modal-vacancy-salary");
    salaryEl.innerHTML = job.salary ? `${ic("wallet")}${escapeHtml(job.salary)}` : "";
    salaryEl.classList.toggle("hide", !job.salary);
    document.getElementById("modal-vacancy-logo").innerHTML = getCompanyLogoHtml(job.company, job.logo_url);
    // Резюме и модель — чипами в блоке «ключ — значение»; полное значение в подсказке
    const metaRows = [];
    const metaRow = (icon, label, value) =>
        `<span class="vm-meta-key">${icon}${label}</span><span class="vm-chip" title="${escapeHtml(value)}">${escapeHtml(value)}</span>`;
    if (job.source) {
        const sm = getSourceMeta(job.source);
        if (sm) {
            metaRows.push(`<span class="vm-meta-key">${ic(sm.icon)}Источник</span><span class="vm-chip source-tag ${sm.cls}">${escapeHtml(sm.title)}</span>`);
        }
    }
    const contactsObj = parseContacts(job.contacts);
    const autoApply = canAutoApply(job, contactsObj);
    const contacts = contactEntries(contactsObj);
    // Hirify скрыл контакт — раскрываем только по клику пользователя (сайт считает раскрытия)
    const contactHidden = Boolean(contactsObj && contactsObj.hidden);
    const revealContacts = async (btn) => {
        btn.setAttribute("disabled", "true");
        try {
            const response = await fetch(`/api/vacancies/${job.id}/reveal-contacts`, { method: "POST" });
            const result = await response.json().catch(() => ({}));
            if (!response.ok) throw new Error(result.detail || "неизвестная ошибка");
            job.contacts = result.contacts;
            if (!contactEntries(result.contacts).length) showToast("Контакт недоступен: Hirify его не вернула", "info");
            openModal(job);
            loadJobs(false, false, true);  // на карточке и в счётчиках — новый тип контакта
        } catch (e) {
            showToast("Не удалось показать контакт: " + e.message, "error");
            btn.removeAttribute("disabled");
        }
    };
    if (contactHidden) {
        metaRows.push(`<span class="vm-meta-key">${ic("user")}Контакт</span><button type="button" class="vm-chip vm-contact" data-reveal>${ic("eye")}Показать</button>`);
    }
    if (contacts.length) {
        const [first, ...rest] = contacts;
        const more = rest.length
            ? `<span class="vm-chip vm-contact-more" title="${escapeHtml(rest.map(c => c.value).join("\n"))}">+${rest.length}</span>`
            : "";
        // Ссылка открывается: скопировать из неё можно было бы только домен
        const chipAction = first.kind === "link"
            ? `data-open="${escapeHtml(first.url)}" title="Открыть ${escapeHtml(first.url)}"`
            : `data-copy="${escapeHtml(first.value)}" title="Скопировать ${escapeHtml(first.value)}"`;
        metaRows.push(`<span class="vm-meta-key">${ic("user")}Контакт</span><span class="vm-contact-row"><button type="button" class="vm-chip vm-contact ${first.kind}" ${chipAction}>${ic(CONTACT_ICONS[first.kind])}${escapeHtml(first.value)}</button>${more}</span>`);
    }
    if (currentPlatform === "hirify" && !autoApply && !contactHidden && !contacts.length) {
        metaRows.push(`<span class="vm-meta-key">${ic("user")}Контакт</span><span class="vm-chip vm-contact-none">${ic("x-circle")}Недоступен</span>`);
    }
    if (job.applied_resume_title) metaRows.push(metaRow(ic("file"), "Резюме", job.applied_resume_title));
    if (job.analyzed_by_provider || job.analyzed_by_model) {
        const provStr = job.analyzed_by_provider
            ? job.analyzed_by_provider + (job.analyzed_by_model ? ` · ${job.analyzed_by_model}` : "")
            : job.analyzed_by_model;
        metaRows.push(metaRow(ic("cpu"), "Анализ", provStr));
    }
    const metaEl = document.getElementById("modal-vacancy-meta");
    metaEl.innerHTML = metaRows.map(row => `<span class="vm-meta-item">${row}</span>`).join("");
    metaEl.classList.toggle("hide", metaRows.length === 0);
    metaEl.querySelectorAll("[data-reveal]").forEach(el => { el.onclick = () => revealContacts(el); });
    metaEl.querySelectorAll("[data-open]").forEach(el => {
        el.onclick = () => openExternal(el.dataset.open)
            .catch(e => showToast("Не удалось открыть ссылку: " + e.message, "error"));
    });
    metaEl.querySelectorAll("[data-copy]").forEach(el => {
        el.onclick = () => navigator.clipboard.writeText(el.dataset.copy)
            .then(() => showToast(`Скопировано: ${el.dataset.copy}`, "success"))
            .catch(() => showToast("Не удалось скопировать в буфер обмена", "error"));
    });
    document.getElementById("modal-vacancy-link").setAttribute("href", vacancyUrl(job.id));
    document.getElementById("modal-reasoning-text").innerHTML = escapeHtml(job.reasoning || "Обоснование отсутствует.")
        .replace(/\*\*(.+?)\*\*/g, "<b>$1</b>")
        .replace(/\n/g, "<br>");
    
    const textarea = document.getElementById("modal-cover-letter-input");
    textarea.value = job.cover_letter || "";
    requestAnimationFrame(() => autoFitTextarea(textarea));
    
    document.getElementById("modal-score-val").textContent = `${job.match_score}%`;
    const circle = document.getElementById("modal-progress-bar");
    const strokeOffset = 220 - (220 * job.match_score) / 100;
    circle.style.strokeDashoffset = strokeOffset;

    // Отображение 5 шкал соответствия (Multifactor Breakdown)
    const breakdownCard = document.getElementById("modal-scores-breakdown-card");
    const totalPill = document.getElementById("modal-scores-total-pill");
    const blockerAlert = document.getElementById("modal-blocker-alert");
    const blockerText = document.getElementById("modal-blocker-text");

    let scores = null;
    if (job.scores_data) {
        try {
            scores = typeof job.scores_data === "string" ? JSON.parse(job.scores_data) : job.scores_data;
        } catch (e) {
            console.error("Error parsing scores_data:", e);
        }
    }

    if (scores && typeof scores === "object") {
        if (breakdownCard) breakdownCard.classList.remove("hide");
        if (totalPill) totalPill.textContent = `${job.match_score} / 100`;

        const stack = scores.stack_score !== undefined ? scores.stack_score : 0;
        const exp = scores.experience_score !== undefined ? scores.experience_score : 0;
        const grade = scores.grade_score !== undefined ? scores.grade_score : 0;
        const domain = scores.domain_score !== undefined ? scores.domain_score : 0;
        const format = scores.format_score !== undefined ? scores.format_score : 0;

        const setScale = (valId, fillId, val, max) => {
            const valEl = document.getElementById(valId);
            const fillEl = document.getElementById(fillId);
            if (valEl) valEl.textContent = `${val}/${max}`;
            if (fillEl) fillEl.style.width = `${Math.min(100, Math.round((val / max) * 100))}%`;
        };

        setScale("scale-stack-val", "scale-stack-fill", stack, 30);
        setScale("scale-exp-val", "scale-exp-fill", exp, 25);
        setScale("scale-grade-val", "scale-grade-fill", grade, 20);
        setScale("scale-domain-val", "scale-domain-fill", domain, 15);
        setScale("scale-format-val", "scale-format-fill", format, 10);

        if (scores.has_hard_blocker && scores.blocker_reason) {
            if (blockerAlert) blockerAlert.classList.remove("hide");
            if (blockerText) blockerText.textContent = `Блокирующий фактор: ${scores.blocker_reason}`;
        } else {
            if (blockerAlert) blockerAlert.classList.add("hide");
        }
    } else {
        if (breakdownCard) breakdownCard.classList.add("hide");
        if (blockerAlert) blockerAlert.classList.add("hide");
    }
    
    const applyBtn = document.getElementById("modal-apply-btn");
    const ignoreBtn = document.getElementById("modal-ignore-btn");
    const reanalyzeBtn = document.getElementById("modal-reanalyze-btn");

    
    // Обработка вопросов работодателя
    const qContainer = document.getElementById("modal-questions-container");
    const qList = document.getElementById("modal-questions-list");
    const qBadge = document.getElementById("modal-questions-count-badge");
    
    let questions = [];
    if (job.questions_data) {
        try {
            questions = typeof job.questions_data === "string" ? JSON.parse(job.questions_data) : job.questions_data;
        } catch (e) {
            console.error("Error parsing questions_data:", e);
        }
    }
    
    if (questions && Array.isArray(questions) && questions.length > 0) {
        if (qContainer) qContainer.classList.remove("hide");
        if (qBadge) qBadge.textContent = `${questions.length} вопр.`;
        if (qList) {
            qList.innerHTML = "";
            questions.forEach((q, idx) => {
                const item = document.createElement("div");
                item.className = "question-item-card";
                item.style.cssText = "background: rgba(0,0,0,0.3); border: 1px solid rgb(var(--ink) / 0.08); border-radius: 8px; padding: 10px 12px;";
                
                const isUserReq = q.requires_user_input;
                let badgeHtml;
                if (isUserReq) {
                    badgeHtml = `<span class="badge" style="background: rgba(239,68,68,0.2); color: #f87171; font-size: 10px; padding: 2px 6px; white-space: nowrap; flex-shrink: 0;">${ic("alert")} Требуется ваш ответ</span>`;
                } else if (q.answered_by_user) {
                    badgeHtml = `<span class="badge" style="background: rgba(56,189,248,0.2); color: #7dd3fc; font-size: 10px; padding: 2px 6px; white-space: nowrap; flex-shrink: 0;">${ic("pen")} Ваш ответ</span>`;
                } else {
                    badgeHtml = `<span class="badge" style="background: rgba(16,185,129,0.2); color: #34d399; font-size: 10px; padding: 2px 6px; white-space: nowrap; flex-shrink: 0;">${ic("sparkles")} ИИ уверен (${q.confidence || 90}%)</span>`;
                }
                
                item.innerHTML = `
                    <div style="display: flex; justify-content: space-between; align-items: flex-start; gap: 8px; margin-bottom: 6px;">
                        <label style="font-size: 12px; font-weight: 600; color: white; line-height: 1.3;">
                            ${idx + 1}. ${escapeHtml(q.question_text || q.text || "Вопрос")}
                        </label>
                        ${badgeHtml}
                    </div>
                    <textarea class="question-answer-input" data-qid="${escapeHtml(q.id || `q_${idx}`)}" data-qtext="${escapeHtml(q.question_text || q.text || '')}" rows="1" style="width: 100%; box-sizing: border-box; padding: 6px 10px; font-size: 12px; background: rgba(0,0,0,0.4); border: 1px solid ${isUserReq ? 'rgba(239,68,68,0.5)' : 'rgb(var(--ink) / 0.15)'}; border-radius: 6px; color: white; resize: none; overflow: hidden;">${escapeHtml(q.answer || '')}</textarea>
                `;
                qList.appendChild(item);
                const ta = item.querySelector("textarea");
                ta.addEventListener("input", () => autoFitTextarea(ta));
                requestAnimationFrame(() => autoFitTextarea(ta));
            });
        }
    } else {
        if (qContainer) qContainer.classList.add("hide");
        if (qList) qList.innerHTML = "";
    }
    
    // Сбрасываем состояние кнопок
    reanalyzeBtn.classList.add("hide");
    applyBtn.classList.remove("hide");
    ignoreBtn.classList.remove("hide");
    
    const genLetterBtn = document.getElementById("modal-generate-letter-btn");
    const genLetterText = document.getElementById("modal-generate-letter-text");
    const genLetterIcon = document.getElementById("modal-generate-letter-icon");
    const rightCol = document.querySelector("#vacancy-modal .modal-right");
    const letterToggle = document.getElementById("modal-letter-toggle");
    const reasoningToggle = document.getElementById("modal-reasoning-toggle");
    const letterPreview = document.getElementById("modal-letter-preview");
    const reasoningPreview = document.getElementById("modal-reasoning-preview");
    const oneLine = (text) => String(text || "").replace(/\*\*/g, "").replace(/\s+/g, " ").trim();

    // Вопросы, письмо и разбор — аккордеон. Если все непустые блоки помещаются целиком (data-mode="all"),
    // открыты все; иначе (data-mode="single") открыт один, остальные свёрнуты в строку с превью.
    // Письма нет — его блок пустой: только заголовок с кнопкой генерации.
    const letterPanel = document.getElementById("modal-letter-panel");
    const reasoningPanel = document.getElementById("modal-reasoning-panel");
    const resumePanel = document.getElementById("modal-resume-panel");
    const resumeToggle = document.getElementById("modal-resume-toggle");
    const genResumeBtn = document.getElementById("modal-generate-resume-btn");
    const genResumeText = document.getElementById("modal-generate-resume-text");
    const genResumeIcon = document.getElementById("modal-generate-resume-icon");
    const resumePreview = document.getElementById("modal-resume-preview");
    const showResume = needsTailoredResume(job);
    let tailoredResume = null;
    if (resumePanel) resumePanel.classList.toggle("hide", !showResume);
    const questionsPanel = qContainer;
    const questionsToggle = document.getElementById("modal-questions-toggle");
    const questionsPreview = document.getElementById("modal-questions-preview");
    const modalContent = rightCol ? rightCol.closest(".modal-content") : null;
    const modalBody = rightCol ? rightCol.closest(".modal-body") : null;
    const hasQuestions = !!(questionsPanel && !questionsPanel.classList.contains("hide"));
    const needsInputCount = hasQuestions ? questions.filter(q => q.requires_user_input).length : 0;

    // Непустые блоки в порядке на экране
    const contentPanels = () => [
        hasQuestions ? questionsPanel : null,
        textarea.value.trim() ? letterPanel : null,
        reasoningPanel
    ].filter(Boolean);
    const allFit = () => {
        if (!rightCol || !modalContent || !modalBody) return false;
        autoFitTextarea(textarea);
        if (qList) qList.querySelectorAll("textarea").forEach(autoFitTextarea);
        // Высота модалки без тела (шапка, кнопки, отступы) не зависит от того, что раскрыто
        const chrome = modalContent.offsetHeight - modalBody.clientHeight;
        const available = Math.floor(window.innerHeight * 0.88) - chrome;
        const visible = [questionsPanel, letterPanel, resumePanel, reasoningPanel]
            .filter(p => p && getComputedStyle(p).display !== "none");
        const open = contentPanels();
        const gap = parseFloat(getComputedStyle(rightCol).rowGap) || 0;
        const needed = visible.reduce((sum, p) =>
            sum + p.querySelector(".acc-head").offsetHeight + 2
                + (open.includes(p) ? p.querySelector(".acc-pad").offsetHeight : 0), 0)
            + gap * Math.max(0, visible.length - 1) + 8;
        return needed <= available;
    };
    const refreshPreviews = () => {
        if (letterPreview) letterPreview.textContent = oneLine(textarea.value);
        if (reasoningPreview) reasoningPreview.textContent = oneLine(job.reasoning);
        if (resumePreview) {
            resumePreview.textContent = tailoredResume ? `Правок: ${(tailoredResume.applied || []).length}` : "Ещё не создано";
        }
        if (questionsPreview) {
            questionsPreview.textContent = needsInputCount > 0
                ? `Нужен ваш ответ: ${needsInputCount}`
                : "Ответы ИИ готовы";
            questionsPreview.classList.toggle("needs-input", needsInputCount > 0);
        }
    };
    // openPanel === null — открыты все непустые блоки
    const applyAccordion = (openPanel) => {
        if (!rightCol) return;
        const open = contentPanels();
        rightCol.dataset.mode = openPanel ? "single" : "all";
        if (letterPanel) letterPanel.classList.toggle("acc-empty", !textarea.value.trim());
        [questionsPanel, letterPanel, reasoningPanel].forEach(p => {
            if (p) p.classList.toggle("collapsed", !!openPanel && open.includes(p) && p !== openPanel);
        });
        refreshPreviews();
        requestAnimationFrame(() => autoFitTextarea(textarea));
    };
    const currentOpen = () => contentPanels().find(p => !p.classList.contains("collapsed")) || null;
    // Пользователь сам сворачивал/разворачивал блоки — при пересчёте по размеру окна не сбрасываем его выбор
    let userTouched = false;
    // Выбор раскладки по месту: при открытии, появлении письма и изменении размера окна
    const fitAccordion = (preferred) => {
        if (!rightCol) return;
        const open = contentPanels();
        const fits = open.length <= 1 || allFit();
        if (userTouched && !preferred) {
            rightCol.dataset.mode = fits ? "all" : "single";
            // Места стало мало — оставляем раскрытым только первый из открытых
            const opened = open.filter(p => !p.classList.contains("collapsed"));
            if (!fits && opened.length > 1) applyAccordion(opened[0]);
            return;
        }
        userTouched = false;
        if (fits) return applyAccordion(null);
        let target = preferred && open.includes(preferred) ? preferred : null;
        if (!target && rightCol.dataset.mode === "single") target = currentOpen();
        if (!target) {
            // По умолчанию: вопросы, если нужен ответ; затем письмо; затем разбор
            target = needsInputCount > 0 ? questionsPanel
                : open.includes(letterPanel) ? letterPanel
                : open[0];
        }
        applyAccordion(target);
    };
    // Клик по заголовку сворачивает/разворачивает блок. Если всё не помещается,
    // раскрытие одного блока сворачивает остальные; свернуть можно и все сразу.
    const onToggle = (panel) => () => {
        if (!rightCol || !panel || panel.classList.contains("acc-empty")) return;
        userTouched = true;
        if (!panel.classList.contains("collapsed")) {
            panel.classList.add("collapsed");
        } else if (rightCol.dataset.mode === "single") {
            applyAccordion(panel);
        } else {
            panel.classList.remove("collapsed");
            requestAnimationFrame(() => autoFitTextarea(textarea));
        }
    };
    if (letterToggle) letterToggle.onclick = onToggle(letterPanel);
    if (reasoningToggle) reasoningToggle.onclick = onToggle(reasoningPanel);
    if (questionsToggle) questionsToggle.onclick = onToggle(questionsPanel);

    const setResumeBtn = () => {
        if (genResumeIcon) genResumeIcon.innerHTML = ic(tailoredResume ? "file" : "sparkles");
        if (genResumeText) genResumeText.textContent = tailoredResume ? "Открыть" : "Сгенерировать резюме";
    };
    // Резюме живёт в отдельном окне: здесь только строка со статусом
    const onResumeChange = (data) => {
        if (resumePanel.dataset.jobId !== String(job.id)) return;
        tailoredResume = data;
        setResumeBtn();
        refreshPreviews();
    };
    if (showResume) {
        setResumeBtn();
        fetch(`/api/vacancies/${job.id}/tailored-resume`).then(r => r.ok ? r.json() : null).then(data => {
            if (data) onResumeChange(data);
        }).catch(() => {});
    }
    if (resumePanel) resumePanel.dataset.jobId = String(job.id);
    const openResume = () => openResumeModal(job, tailoredResume, onResumeChange, !tailoredResume);
    if (genResumeBtn) genResumeBtn.onclick = openResume;
    if (resumeToggle) resumeToggle.onclick = openResume;
    if (rightCol) {
        rightCol.classList.add("acc-instant");
        delete rightCol.dataset.mode;
    }
    // Первый расчёт — после показа модалки (см. конец openModal): скрытая она не имеет размеров
    vacancyModalRefit = () => fitAccordion();

    const updateLetterBtnState = () => {
        if (!genLetterBtn) return;
        if (job.status === "applied" || job.status === "already_applied") {
            genLetterBtn.classList.add("hide");
        } else {
            genLetterBtn.classList.remove("hide");
            genLetterBtn.removeAttribute("disabled");
            if (genLetterIcon) genLetterIcon.innerHTML = ic("sparkles");
            if (genLetterText) {
                genLetterText.textContent = textarea.value.trim() ? "Перегенерировать с ИИ" : "Сгенерировать письмо с ИИ";
            }
        }
    };
    updateLetterBtnState();
    textarea.oninput = updateLetterBtnState;

    // Автосохранение черновика: письмо и ответы на вопросы работодателя
    let lastSavedDraft = JSON.stringify({ cover_letter: (job.cover_letter || "").trim(), answers: collectModalAnswers() });
    const saveDraft = async () => {
        if (job.status === "applied" || job.status === "already_applied") return;
        const draft = { cover_letter: textarea.value.trim(), answers: collectModalAnswers() };
        const serialized = JSON.stringify(draft);
        if (serialized === lastSavedDraft) return;
        try {
            const res = await fetch(`/api/vacancies/${job.id}/save-draft`, {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: serialized
            });
            if (!res.ok) return;
            lastSavedDraft = serialized;
            job.cover_letter = draft.cover_letter;
            applyAnswersToJob(job, draft.answers);
        } catch (e) {
            console.error("Auto-save draft error:", e);
        }
    };
    textarea.onblur = saveDraft;
    if (qList) {
        qList.onfocusout = (e) => {
            if (e.target && e.target.classList.contains("question-answer-input")) saveDraft();
        };
    }

    if (genLetterBtn) {
        genLetterBtn.onclick = async () => {
            await doGenerateCoverLetter(job, textarea, genLetterBtn, genLetterText, genLetterIcon, null);
            fitAccordion(letterPanel);
        };
    }
    
    const defaultApplyText = "Откликнуться сейчас";
    const isSent = job.status === "applied" || job.status === "already_applied";
    document.querySelectorAll("#modal-questions-list .question-answer-input").forEach(inp => {
        if (isSent) inp.setAttribute("readonly", "true");
        else inp.removeAttribute("readonly");
    });
    
    // Площадка без прямого отклика: главная кнопка пишет по контакту, затем отмечает отправку
    const primaryContact = contacts[0] || { kind: "link", value: "", url: vacancyUrl(job.id) };
    const writeLabel = { telegram: "Написать", email: "Написать на почту", link: "Открыть анкету", phone: "Скопировать телефон" }[primaryContact.kind];
    let contactOpened = false;
    const setManualLabel = () => {
        if (contactHidden) {
            applyBtn.innerHTML = `${ic("eye")} Показать контакт`;
            return;
        }
        applyBtn.innerHTML = contactOpened
            ? `${ic("check-circle")} Отметить как отправленный`
            : `${ic(CONTACT_ICONS[primaryContact.kind])} ${contacts.length ? writeLabel : "Открыть вакансию"}`;
    };

    if (job.status === "applied" || job.status === "already_applied") {
        applyBtn.setAttribute("disabled", "true");
        applyBtn.textContent = job.status === "already_applied" ? "Откликнут ранее" : "Уже отправлено";
        textarea.setAttribute("readonly", "true");
    } else if (job.status === "failed") {
        // Для ошибочных вакансий показываем кнопку переоценки
        reanalyzeBtn.classList.remove("hide");
        applyBtn.removeAttribute("disabled");
        applyBtn.textContent = defaultApplyText;
        textarea.removeAttribute("readonly");
    } else {
        applyBtn.removeAttribute("disabled");
        if (autoApply) applyBtn.textContent = defaultApplyText;
        else setManualLabel();
        textarea.removeAttribute("readonly");
        ignoreBtn.classList.remove("hide");
    }

    const contactManually = async () => {
        if (contactHidden) return revealContacts(applyBtn);
        const letter = textarea.value.trim();
        if (!contactOpened) {
            if (primaryContact.kind === "phone") {
                // Телефон не открыть ссылкой — в буфер идёт номер, а не письмо
                const copied = await navigator.clipboard.writeText(primaryContact.value).then(() => true, () => false);
                showToast(copied ? `Номер скопирован: ${primaryContact.value}` : `Телефон: ${primaryContact.value}`, copied ? "success" : "info");
            } else {
                // Письмо в буфер — вставить в чат/письмо рекрутеру
                if (letter) await navigator.clipboard.writeText(letter).catch(() => {});
                try {
                    await openExternal(primaryContact.url);
                } catch (e) {
                    showToast("Не удалось открыть ссылку: " + e.message, "error");
                    return;
                }
                showToast(letter ? "Письмо скопировано — вставьте его в сообщение" : "Ссылка открыта в браузере", "info");
            }
            contactOpened = true;
            setManualLabel();
            return;
        }
        applyBtn.setAttribute("disabled", "true");
        applyBtn.textContent = "Сохранение...";
        try {
            const response = await fetch(`/api/vacancies/${job.id}/mark-applied`, {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({ cover_letter: letter })
            });
            const result = await response.json().catch(() => ({}));
            if (!response.ok) throw new Error(result.detail || "неизвестная ошибка");
            modal.classList.add("hide");
            showToast("Вакансия отмечена как отправленная", "success");
            await loadJobs();
        } catch (e) {
            showToast("Ошибка при сохранении статуса: " + e.message, "error");
            applyBtn.removeAttribute("disabled");
            setManualLabel();
        }
    };

    applyBtn.onclick = async () => {
        if (!autoApply) return contactManually();
        let coverLetter = textarea.value.trim();
        if (!coverLetter) {
            showToast("Сопроводительное письмо отсутствует. Запускаем генерацию с ИИ...", "info");
            await doGenerateCoverLetter(job, textarea, genLetterBtn, genLetterText, genLetterIcon, null);
            coverLetter = textarea.value.trim();
            if (!coverLetter) {
                showToast("Пожалуйста, напишите сопроводительное письмо перед отправкой.", "error");
                return;
            }
            showToast("Письмо сгенерировано! Проверьте текст и нажмите «Откликнуться сейчас».", "info");
            return;
        }
        
        // Сбор ответов на вопросы
        const answersDict = collectModalAnswers();

        applyBtn.setAttribute("disabled", "true");
        applyBtn.textContent = "Отправка...";
        
        const applyResumeId = job.applied_resume_id || userSettings.resume_id;

        try {
            const response = await fetch("/api/apply", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({
                    vacancy_id: job.id,
                    resume_id: applyResumeId,
                    cover_letter: coverLetter,
                    answers: Object.keys(answersDict).length > 0 ? answersDict : null
                })
            });
            
            const result = await response.json().catch(() => ({}));
            if (response.ok) {
                modal.classList.add("hide");
                if (result.vacancy_status === "already_applied") {
                    showToast("Вы уже откликались на эту вакансию ранее — статус обновлён.", "info");
                } else {
                    showToast("Отклик успешно отправлен!", "success");
                }
                await loadJobs();
            } else {
                showToast("Ошибка при отклике: " + (result.detail || result.message || "неизвестная ошибка."), "error");
                applyBtn.removeAttribute("disabled");
                applyBtn.textContent = defaultApplyText;
            }
        } catch (e) {
            console.error("Error applying:", e);
            showToast("Сетевая ошибка при отклике.", "error");
            applyBtn.removeAttribute("disabled");
            applyBtn.textContent = defaultApplyText;
        }
    };
    
    reanalyzeBtn.onclick = async () => {
        reanalyzeBtn.setAttribute("disabled", "true");
        reanalyzeBtn.textContent = "Анализ...";
        
        // Одиночная переоценка отчитывается сама — итоговый тост пакетного анализа здесь не нужен
        window.hasReportedCompletion = true;
        startRealtimePolling();
        
        try {
            const response = await fetch(`/api/reanalyze/${job.id}`, { method: "POST" });
            const data = await response.json();
            if (response.ok && data.status !== "error") {
                modal.classList.add("hide");
                showToast(`Переоценка завершена: ${getStatusLabel(data.new_status)}, ${data.score}%`, "success");
                await loadJobs(true);
            } else {
                showToast("Ошибка при переоценке: " + (data.detail || data.message || "неизвестная ошибка."), "error");
                reanalyzeBtn.removeAttribute("disabled");
                reanalyzeBtn.innerHTML = `${ic("refresh")} Переоценить`;
            }
        } catch (e) {
            console.error("Error reanalyzing:", e);
            showToast("Сетевая ошибка при переоценке.", "error");
            reanalyzeBtn.removeAttribute("disabled");
            reanalyzeBtn.innerHTML = `${ic("refresh")} Переоценить`;
        }
    };
    
    ignoreBtn.onclick = () => {
        modal.classList.add("hide");
    };

    // Ручная сортировка: отложить и отсеять; уже разобранную вакансию можно вернуть
    const deferBtn = document.getElementById("modal-defer-btn");
    const rejectBtn = document.getElementById("modal-reject-btn");
    const triage = async (action, doneText) => {
        deferBtn.setAttribute("disabled", "true");
        rejectBtn.setAttribute("disabled", "true");
        try {
            const response = await fetch(`/api/vacancies/${job.id}/triage`, {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({ action })
            });
            const result = await response.json().catch(() => ({}));
            if (!response.ok) throw new Error(result.detail || "неизвестная ошибка");
            modal.classList.add("hide");
            showToast(doneText, "success");
            await loadJobs(true);
        } catch (e) {
            showToast("Не удалось изменить статус: " + e.message, "error");
        } finally {
            deferBtn.removeAttribute("disabled");
            rejectBtn.removeAttribute("disabled");
        }
    };
    deferBtn.classList.toggle("hide", isSent || job.status === "rejected");
    rejectBtn.classList.toggle("hide", isSent);
    deferBtn.textContent = job.status === "deferred" ? "Вернуть из отложенных" : "Отложить";
    rejectBtn.textContent = job.status === "rejected" ? "Вернуть из отсеянных" : "Отсеять";
    deferBtn.onclick = () => job.status === "deferred"
        ? triage("restore", "Вакансия возвращена")
        : triage("defer", "Вакансия отложена");
    rejectBtn.onclick = () => job.status === "rejected"
        ? triage("restore", "Вакансия возвращена")
        : triage("reject", "Вакансия отсеяна");
    // Отсеянная вакансия не должна уйти в отклик случайно — сначала её нужно вернуть
    if (job.status === "rejected") applyBtn.classList.add("hide");
    
    modal.classList.remove("hide");
    // Раскладка аккордеона считается по реальным размерам — только когда модалка видна
    if (vacancyModalRefit) vacancyModalRefit();
    requestAnimationFrame(() => requestAnimationFrame(() => {
        const rightCol = modal.querySelector(".modal-right");
        if (rightCol) rightCol.classList.remove("acc-instant");
    }));
}

// Ответы на вопросы работодателя из модального окна вакансии: { question_id: answer }
function collectModalAnswers() {
    const answers = {};
    document.querySelectorAll("#modal-questions-list textarea, #modal-questions-list input").forEach(inp => {
        const qid = inp.getAttribute("data-qid") || inp.getAttribute("data-qtext");
        if (qid) answers[qid] = inp.value.trim();
    });
    return answers;
}

// Обновляет ответы в локальной копии вакансии, чтобы при повторном открытии модалки не показывались старые
function applyAnswersToJob(job, answers) {
    if (!job.questions_data || !answers) return;
    let questions;
    try {
        questions = typeof job.questions_data === "string" ? JSON.parse(job.questions_data) : job.questions_data;
    } catch (e) {
        return;
    }
    if (!Array.isArray(questions)) return;
    questions.forEach((q, idx) => {
        const key = [q.id, `q_${idx}`, q.question_text || q.text].find(k => k && k in answers);
        if (key && answers[key] !== (q.answer || "")) {
            q.answer = answers[key];
            q.answered_by_user = true;
            q.requires_user_input = !answers[key];
        }
    });
    job.questions_data = questions;
    const found = currentJobs.find(j => String(j.id) === String(job.id));
    if (found && found !== job) found.questions_data = questions;
}

function updateProcessingStatus(pipeline) {
    const panel = document.getElementById("processing-status-panel");
    if (!panel) return;
    const job = pipeline && pipeline.currently_processing;
    if (!job) {
        panel.classList.add("hide");
        return;
    }
    panel.classList.remove("hide");
    document.getElementById("processing-job-title").textContent = job.title || "Обработка...";
    const companyEl = document.getElementById("processing-job-company");
    companyEl.innerHTML = job.company ? `${ic("building")} ${escapeHtml(job.company)}` : "";
    companyEl.style.display = job.company ? "" : "none";

    // Прогресс по лимитам автоостановки (есть только у сканирования, у переоценки — нет)
    const p = job.progress;
    const counterEl = document.getElementById("processing-counter");
    const limitsEl = document.getElementById("processing-limits");
    const progressEl = document.getElementById("processing-progress");
    const fillEl = document.getElementById("processing-progress-fill");
    const parts = [];
    let ratio = 0;
    if (p && p.limit_processed > 0) {
        parts.push(`Оценено ${p.processed} из ${p.limit_processed}`);
        ratio = Math.max(ratio, p.processed / p.limit_processed);
    } else if (p) {
        parts.push(`Оценено ${p.processed}`);
    }
    if (p && p.limit_applications > 0) {
        parts.push(`откликов ${p.applied} из ${p.limit_applications}`);
        ratio = Math.max(ratio, p.applied / p.limit_applications);
    }
    counterEl.textContent = p ? `№ ${p.processed}` : "";
    limitsEl.textContent = parts.join(" · ");
    limitsEl.style.display = parts.length ? "" : "none";
    const hasLimit = p && (p.limit_processed > 0 || p.limit_applications > 0);
    progressEl.classList.toggle("indeterminate", !hasLimit);
    fillEl.style.width = hasLimit ? `${Math.min(100, Math.round(ratio * 100))}%` : "";
}

// Утилита для защиты от XSS
function escapeHtml(unsafe) {
    if (unsafe === null || unsafe === undefined) return "";
    return String(unsafe)
         .replace(/&/g, "&amp;")
         .replace(/</g, "&lt;")
         .replace(/>/g, "&gt;")
         .replace(/"/g, "&quot;")
         .replace(/'/g, "&#039;");
}

// Система Toast уведомлений
function showToast(message, type = "info") {
    const container = document.getElementById("toast-container");
    if (!container) return;
    
    const toast = document.createElement("div");
    toast.className = `toast ${type}`;
    toast.style.whiteSpace = "pre-line";
    toast.style.cursor = "pointer";
    toast.setAttribute("title", "Нажмите, чтобы скрыть");
    
    let icon = ic("info", "toast-ic");
    if (type === "success") icon = ic("check-circle", "toast-ic");
    if (type === "error") icon = ic("x-circle", "toast-ic");
    if (type === "warning") icon = ic("alert", "toast-ic");
    
    const cleanMsg = escapeHtml(message).replace(/&lt;br\s*\/?&gt;/gi, "\n");
    toast.innerHTML = `${icon}<span style="line-height: 1.4; flex: 1;">${cleanMsg}</span>`;
    
    const dismiss = () => {
        toast.classList.add("toast-fade-out");
        setTimeout(() => toast.remove(), 300);
    };

    toast.addEventListener("click", dismiss);
    container.appendChild(toast);
    
    setTimeout(dismiss, 5000);
}

// Кастомный confirm с безопасной очисткой обработчиков
function showConfirm(message) {
    return new Promise((resolve) => {
        const modal = document.getElementById("confirm-modal");
        const msgEl = document.getElementById("confirm-message");
        const okBtn = document.getElementById("confirm-ok-btn");
        const cancelBtn = document.getElementById("confirm-cancel-btn");
        
        if (!modal || !msgEl || !okBtn || !cancelBtn) {
            resolve(confirm(message));
            return;
        }

        msgEl.textContent = message;
        modal.classList.remove("hide");
        
        let resolved = false;
        const cleanup = (result) => {
            if (resolved) return;
            resolved = true;
            modal.classList.add("hide");
            okBtn.removeEventListener("click", onOk);
            cancelBtn.removeEventListener("click", onCancel);
            document.removeEventListener("keydown", onKeyDown);
            modal.removeEventListener("click", onBackdrop);
            resolve(result);
        };
        
        const onOk = () => cleanup(true);
        const onCancel = () => cleanup(false);
        const onKeyDown = (e) => {
            if (e.key === "Escape") cleanup(false);
            else if (e.key === "Enter") cleanup(true);
        };
        const onBackdrop = (e) => {
            if (e.target === modal) cleanup(false);
        };
        
        okBtn.addEventListener("click", onOk, { once: true });
        cancelBtn.addEventListener("click", onCancel, { once: true });
        document.addEventListener("keydown", onKeyDown);
        modal.addEventListener("click", onBackdrop);
    });
}
// Вспомогательная функция вставки текста в позицию курсора
function insertAtCursor(textarea, text) {
    if (!textarea) return;
    const start = textarea.selectionStart || 0;
    const end = textarea.selectionEnd || 0;
    const val = textarea.value;
    textarea.value = val.substring(0, start) + text + val.substring(end);
    textarea.selectionStart = textarea.selectionEnd = start + text.length;
    textarea.focus();
}

// Открытие модального окна Системных настроек
async function openSystemSettings() {
    const modal = document.getElementById("system-settings-modal");
    if (!modal) return;

    modal.classList.remove("hide");
    expandedProviderId = null;
    updateLimitsModalUIFromSettings();
    switchSettingsTab("providers");
    // Бегунок вкладок ставим без анимации: до показа окна у кнопок не было размеров
    const tabs = document.getElementById("settings-tabs");
    if (tabs) {
        tabs.classList.add("no-anim");
        requestAnimationFrame(() => {
            moveSegThumb(tabs);
            requestAnimationFrame(() => tabs.classList.remove("no-anim"));
        });
    }

    try {
        const response = await fetch("/api/system-settings");
        if (response.ok) {
            const data = await response.json();
            
            const promptEditor = document.getElementById("sys-prompt-editor");
            const postfixInput = document.getElementById("sys-cover-letter-postfix");
            const fallbackToggle = document.getElementById("sys-fallback-toggle");
            if (promptEditor) promptEditor.value = data.system_prompt || data.default_system_prompt || "";
            if (postfixInput) postfixInput.value = data.cover_letter_postfix || "";
            if (fallbackToggle) fallbackToggle.checked = data.fallback_enabled !== false;
            document.getElementById("sys-resume-dir").value = data.resume_save_dir || "";
            updatePostfixPreview();

            await loadUnifiedProviders();
            renderProvidersCards();
        }
    } catch (e) {
        console.error("Error loading system settings:", e);
        showToast("Не удалось загрузить системные настройки.", "error");
    }
}

// Сохранение системных настроек
async function saveSystemSettings(closeModal = true) {
    const saveBtn = document.getElementById("system-settings-save-btn");
    const quickSaveBtn = document.getElementById("sys-quick-save-prompt-btn");
    if (saveBtn) {
        saveBtn.setAttribute("disabled", "true");
        saveBtn.textContent = "Сохранение...";
    }
    if (quickSaveBtn) {
        quickSaveBtn.setAttribute("disabled", "true");
        quickSaveBtn.innerHTML = `${ic("clock")}<span>Сохранение...</span>`;
    }

    try {
        // Общая кнопка сохраняет и раскрытого провайдера, и лимиты
        if (closeModal && expandedProviderId) await saveProviderDetailSettings();
        const limitsOk = closeModal ? await saveLimitsSettings() : true;

        const promptEditor = document.getElementById("sys-prompt-editor");
        const fallbackToggle = document.getElementById("sys-fallback-toggle");
        const postfixInput = document.getElementById("sys-cover-letter-postfix");

        const payload = {
            system_prompt: promptEditor ? promptEditor.value : "",
            cover_letter_postfix: postfixInput ? postfixInput.value : "",
            fallback_enabled: fallbackToggle ? fallbackToggle.checked : true,
            resume_save_dir: document.getElementById("sys-resume-dir").value
        };

        const response = await fetch("/api/system-settings", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify(payload)
        });
        if (response.status === 400) {
            const result = await response.json().catch(() => ({}));
            showToast(result.detail || "Ошибка при сохранении настроек", "error");
            return;
        }

        if (response.ok && limitsOk) {
            showToast("Настройки сохранены", "success");
            if (closeModal) closeSystemSettings();
            await loadUnifiedProviders();
            renderProvidersCards();
            await checkStatus();
        } else {
            showToast(limitsOk ? "Ошибка при сохранении настроек" : "Не удалось сохранить лимиты", "error");
        }
    } catch (e) {
        console.error("Error saving system settings:", e);
        showToast("Сетевая ошибка при сохранении системных настроек.", "error");
    } finally {
        if (saveBtn) {
            saveBtn.removeAttribute("disabled");
            saveBtn.textContent = "Сохранить";
        }
        if (quickSaveBtn) {
            quickSaveBtn.removeAttribute("disabled");
            quickSaveBtn.innerHTML = `${ic("save")}<span>Сохранить</span>`;
        }
    }
}

// Сброс промпта к дефолтному
async function resetSystemPrompt() {
    const confirmed = await showConfirm("Сбросить системный промпт к заводскому шаблону по умолчанию?");
    if (!confirmed) return;

    try {
        const response = await fetch("/api/system-settings/reset-prompt", {
            method: "POST"
        });
        if (response.ok) {
            const data = await response.json();
            const promptEditor = document.getElementById("sys-prompt-editor");
            if (promptEditor && data.system_prompt) {
                promptEditor.value = data.system_prompt;
            }
            showToast("Системный промпт сброшен к заводскому.", "info");
        }
    } catch (e) {
        console.error("Error resetting system prompt:", e);
        showToast("Ошибка при сбросе промпта.", "error");
    }
}

// ----------------------------------------------------
// База ответов профиля кандидата (FAQ)
// ----------------------------------------------------

async function openProfileAnswersModal() {
    const modal = document.getElementById("profile-answers-modal");
    if (!modal) return;
    modal.classList.remove("hide");
    await loadProfileAnswers();
}

// Частые вопросы работодателей: чипы-шаблоны над списком и подсказки в пустых ответах
const FAQ_TEMPLATES = [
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

function faqTemplate(key) {
    return FAQ_TEMPLATES.find(t => t.key === key) || null;
}

// Ключ для своего вопроса: латиница из текста вопроса, без повторов
function faqKeyFromHint(hint) {
    const map = { а: "a", б: "b", в: "v", г: "g", д: "d", е: "e", ё: "e", ж: "zh", з: "z", и: "i", й: "y", к: "k", л: "l", м: "m", н: "n", о: "o", п: "p", р: "r", с: "s", т: "t", у: "u", ф: "f", х: "h", ц: "c", ч: "ch", ш: "sh", щ: "sch", ы: "y", э: "e", ю: "yu", я: "ya" };
    const base = hint.toLowerCase().split("").map(ch => map[ch] ?? ch).join("")
        .replace(/[^a-z0-9]+/g, "_").replace(/^_+|_+$/g, "").split("_").slice(0, 4).join("_") || "custom";
    let key = base, n = 2;
    while (faqAnswers.some(a => a.key === key)) key = `${base}_${n++}`;
    return key;
}

function setFaqStatus(text, busy = false) {
    const el = document.getElementById("faq-status");
    if (!el) return;
    el.classList.toggle("busy", busy);
    el.querySelector("span").textContent = text;
}

async function loadProfileAnswers() {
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

function renderFaqTemplates() {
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

function autosizeFaq(textarea) {
    textarea.style.height = "auto";
    textarea.style.height = `${textarea.scrollHeight + 2}px`;
}

function createFaqItem(item) {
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

function renderProfileAnswers() {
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

// Новый вопрос появляется первым в списке и сразу получает фокус
function addFaqItem(item) {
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

// ----------------------------------------------------
// Быстрый ИИ-отклик по ссылке или ID
// ----------------------------------------------------

// Вакансии, по которым сейчас идёт быстрый отклик (защита от двойного клика)
const quickApplyInFlight = new Set();

async function requestQuickApply(body) {
    const response = await fetch("/api/quick-apply", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body)
    });
    const data = await response.json().catch(() => ({ detail: `Ошибка сервера (${response.status})` }));
    return { response, data };
}

async function handleQuickApply(urlOrId) {
    if (!urlOrId) {
        showToast("Пожалуйста, вставьте ссылку на вакансию или её ID.", "error");
        return;
    }
    const key = String(urlOrId).trim();
    if (quickApplyInFlight.has(key)) return;

    const isDryRun = !!userSettings.dry_run;
    if (!isDryRun) {
        const confirmed = await showConfirm(
            `Отправить настоящий отклик на эту вакансию на ${pfUi().name}?\n\nИИ проанализирует вакансию, ответит на вопросы работодателя и отправит отклик. Отменить отправку будет нельзя.`
        );
        if (!confirmed) return;
    }

    quickApplyInFlight.add(key);

    const btn = document.getElementById("quick-apply-btn");
    const btnText = document.getElementById("quick-apply-btn-text");
    const loader = document.getElementById("quick-apply-loader");
    const input = document.getElementById("quick-apply-url-input");

    if (btn) {
        btn.setAttribute("disabled", "true");
        if (btnText) btnText.textContent = "Анализ и отклик...";
        if (loader) loader.classList.remove("hide");
    }

    showToast("Запущен анализ вакансии, подготовка письма и ответов на вопросы...", "info");

    try {
        const body = {
            url_or_id: urlOrId,
            resume_id: userSettings.resume_id,
            cover_letter: null,
            force: false
        };
        let { response, data } = await requestQuickApply(body);

        if (response.ok && data.status === "not_eligible") {
            const blocker = data.has_hard_blocker && data.blocker_reason ? `\nБлокирующий фактор: ${data.blocker_reason}` : "";
            const forceConfirmed = await showConfirm(
                `«${data.title}»: совпадение ${data.match_score}% при пороге ${data.threshold}%.${blocker}\n\nВсё равно отправить отклик?`
            );
            if (!forceConfirmed) {
                showToast("Отклик не отправлен: вакансия не прошла порог и помечена как «Не подошёл».", "info");
                await loadJobs(true);
                return;
            }
            // Отправляем уже подготовленное письмо, чтобы не генерировать его заново
            ({ response, data } = await requestQuickApply({ ...body, cover_letter: data.cover_letter || body.cover_letter, force: true }));
        }

        if (!response.ok || data.status === "error") {
            showToast("Ошибка быстрого отклика: " + (data.message || data.detail || "не удалось обработать вакансию"), "error");
            return;
        }

        if (input) input.value = "";
        await loadJobs(true);

        if (data.status === "applied") {
            showToast(`Отклик успешно отправлен на ${pfUi().name}!\n${data.title} (${data.company})`, "success");
        } else if (data.status === "already_applied") {
            showToast(`Вы уже откликались на эту вакансию ранее:\n${data.title} (${data.company})`, "info");
        } else if (data.status === "needs_answers") {
            showToast(`ИИ подготовил сопроводительное и ответы, но требуется ваша проверка перед отправкой.`, "info");
            const jobObj = {
                id: data.vacancy_id,
                title: data.title,
                company: data.company,
                status: "needs_answers",
                match_score: data.match_score,
                reasoning: data.reasoning,
                cover_letter: data.cover_letter,
                questions_data: data.questions_data,
                scores_data: data.scores_data,
                applied_resume_id: data.applied_resume_id,
                applied_resume_title: data.applied_resume_title
            };
            openModal(jobObj);
        } else if (data.status === "manual") {
            showToast(data.message || `Вакансия добавлена. Прямой отклик не поддерживается для этого источника.`, "info");
            const jobObj = {
                id: data.vacancy_id,
                title: data.title,
                company: data.company,
                status: "new",
                match_score: data.match_score,
                reasoning: data.reasoning,
                cover_letter: data.cover_letter,
                questions_data: data.questions_data,
                scores_data: data.scores_data,
                applied_resume_id: data.applied_resume_id,
                applied_resume_title: data.applied_resume_title,
                source: data.source,
                source_title: data.source_title,
                can_apply: data.can_apply,
                contacts: data.contacts
            };
            openModal(jobObj);
        } else if (data.status === "dry_run") {
            showToast(`[Dry Run] Вакансия сохранена: ${data.title}. Отклик не отправлялся.`, "info");
            const jobObj = {
                id: data.vacancy_id,
                title: data.title,
                company: data.company,
                status: "new",
                match_score: data.match_score,
                reasoning: data.reasoning,
                cover_letter: data.cover_letter,
                questions_data: data.questions_data,
                scores_data: data.scores_data,
                applied_resume_id: data.applied_resume_id,
                applied_resume_title: data.applied_resume_title,
                source: data.source,
                source_title: data.source_title,
                can_apply: data.can_apply,
                contacts: data.contacts
            };
            openModal(jobObj);
        }
    } catch (e) {
        console.error("Error in quick apply:", e);
        showToast("Сетевая ошибка при быстром отклике.", "error");
    } finally {
        quickApplyInFlight.delete(key);
        if (btn) {
            btn.removeAttribute("disabled");
            if (btnText) btnText.textContent = "Откликнуться с ИИ";
            if (loader) loader.classList.add("hide");
        }
    }
}
window.handleQuickApply = handleQuickApply;

async function doGenerateCoverLetter(job, textarea, btn, btnText, btnIcon, hintElem) {
    if (btn) btn.setAttribute("disabled", "true");
    if (btnIcon) btnIcon.innerHTML = ic("clock");
    if (btnText) btnText.textContent = "Генерация ИИ...";
    showToast("ИИ составляет персонализированное сопроводительное письмо...", "info");

    try {
        const response = await fetch(`/api/generate-cover-letter/${job.id}`, {
            method: "POST"
        });
        const data = await response.json();
        if (response.ok && data.status === "ok") {
            textarea.value = data.cover_letter;
            autoFitTextarea(textarea);
            job.cover_letter = data.cover_letter;
            const found = currentJobs.find(j => String(j.id) === String(job.id));
            if (found) found.cover_letter = data.cover_letter;
            showToast("Сопроводительное письмо успешно составлено!", "success");
            if (hintElem) hintElem.classList.add("hide");
        } else {
            showToast("Ошибка генерации письма: " + (data.message || data.detail || "не удалось сгенерировать"), "error");
        }
    } catch (e) {
        console.error("Error generating cover letter:", e);
        showToast("Сетевая ошибка при генерации письма.", "error");
    } finally {
        if (btn) btn.removeAttribute("disabled");
        if (btnIcon) btnIcon.innerHTML = ic("sparkles");
        if (btnText) btnText.textContent = textarea.value.trim() ? "Перегенерировать с ИИ" : "Сгенерировать письмо с ИИ";
    }
}


/**
 * Liquid Glass Dynamic Specular Highlights & Pointer Morphology
 */
function initLiquidGlassInteractivity() {
    let lastMove = 0;
    document.addEventListener("pointermove", (e) => {
        const now = performance.now();
        if (now - lastMove < 32) return; // ~30fps throttle is visually seamless & zero CPU load
        lastMove = now;
        
        const target = (e.target && typeof e.target.closest === "function") 
            ? e.target.closest(".stat-card, .btn-primary, .modal-content, .auth-box") 
            : null;
        if (target) {
            target.style.setProperty("--mouse-x", `${e.offsetX}px`);
            target.style.setProperty("--mouse-y", `${e.offsetY}px`);
        }
    }, { passive: true });
}

// Растягивает textarea под текст, чтобы внутри модалки не было вложенных скроллов
function autoFitTextarea(el) {
    if (!el) return;
    el.style.height = "auto";
    el.style.height = (el.scrollHeight + 2) + "px";
}

document.addEventListener("input", (e) => {
    if (e.target && (e.target.id === "modal-cover-letter-input" || e.target.id === "queries-input")) autoFitTextarea(e.target);
});
window.addEventListener("resize", () => {
    autoFitTextarea(document.getElementById("queries-input"));
    const vm = document.getElementById("vacancy-modal");
    if (vacancyModalRefit && vm && !vm.classList.contains("hide")) vacancyModalRefit();
});
