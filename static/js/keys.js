// Парсинг, маскирование, статусы API-ключей и форматирование параметров моделей
export function isMaskedKey(key) {
    return String(key || "").includes("•");
}

export const RATE_LIMIT_REASONS = ["rate_limit_or_quota", "rate_limited", "quota_exceeded"];
export function normalizeKeyStatus(status, reason) {
    if (status === "rate_limited" || RATE_LIMIT_REASONS.includes(reason)) return "rate_limited";
    if (status === "ok" || status === "valid") return "valid";
    if (status === "error" || status === "invalid") return "error";
    return "untested";
}

export function maskApiKey(key) {
    const k = String(key || "").trim();
    if (!k || isMaskedKey(k)) return k;
    if (k.length <= 10) return k.length >= 4 ? `${k.slice(0, 2)}••••••••${k.slice(-2)}` : "••••••••";
    return `${k.slice(0, 6)}••••••••${k.slice(-4)}`;
}

export function parseKeysList(raw) {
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

export function formatRetryTime(retryAt) {
    if (!retryAt) return "";
    return new Date(retryAt * 1000).toLocaleTimeString("ru-RU", { hour: "2-digit", minute: "2-digit" });
}

export function pluralKeys(n) {
    const m10 = n % 10, m100 = n % 100;
    if (m10 === 1 && m100 !== 11) return `${n} ключ`;
    if (m10 >= 2 && m10 <= 4 && (m100 < 12 || m100 > 14)) return `${n} ключа`;
    return `${n} ключей`;
}

export function formatContextWindow(v) {
    const n = Number(String(v || "").replace(/[^\d]/g, ""));
    if (!n) return v ? String(v) : "";
    if (n >= 1e6) return `${+(n / 1e6).toFixed(1)}M`;
    if (n >= 1e3) return `${Math.round(n / 1e3)}K`;
    return String(n);
}
