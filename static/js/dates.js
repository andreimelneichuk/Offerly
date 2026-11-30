// Группировка вакансий по времени, логотипы компаний и подписи фильтров/статусов
import { ic } from "./icons.js";
import { escapeHtml } from "./ui.js";

export function getCompanyLogoHtml(companyName, logoUrl) {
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

export function getJobTimeGroup(processedAtStr) {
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

export const TIME_GROUPS = [
    { id: "last_hour", title: "Последний час",  icon: "zap" },
    { id: "today",     title: "Сегодня",        icon: "calendar" },
    { id: "two_days",  title: "Последние 2 дня", icon: "clock" },
    { id: "week",      title: "За эту неделю",  icon: "calendar" },
    { id: "older",     title: "Ранее",          icon: "archive" }
];

export function parseJobDate(processedAtStr) {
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

export function getFilterLabel(filter) {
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

export function getStatusLabel(status) {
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
