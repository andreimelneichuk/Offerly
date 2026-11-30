"""Классификация ошибок обработки вакансий для фильтрации и контекстных действий в UI.

Единственный источник правил: используется и в SQLite-функции `error_category`, и при формировании ответа `/api/jobs`.
"""
import re
from typing import Dict, Optional

ERROR_CATEGORIES = ("llm", "apply", "session", "resume", "other")

ERROR_CATEGORY_META: Dict[str, Dict[str, str]] = {
    "llm": {"label": "Ошибка ИИ", "action": "reanalyze", "action_label": "Переоценить"},
    "apply": {"label": "Ошибка отклика", "action": "retry_apply", "action_label": "Повторить отклик"},
    "session": {"label": "Сессия / доступ", "action": "login", "action_label": "Войти"},
    "resume": {"label": "Нет резюме", "action": "select_resume", "action_label": "Выбрать резюме"},
    "other": {"label": "Другая ошибка", "action": "reanalyze", "action_label": "Переоценить"},
}

_PREFIX_RE = re.compile(r"^(?:Отклик не отправлен\s*[—:-]\s*|Ошибка\s+(?:LLM|ИИ)\s*:\s*)", re.I)


def classify_error_category(reason: Optional[str], match_score: Optional[int] = None) -> str:
    """Определяет категорию ошибки вакансии по тексту `analysis_reason` и `match_score`."""
    low = (reason or "").strip().lower()

    if any(k in low for k in ("капч", "captcha", "ddos-guard", "доступ ограничен")) or (
        "сессия" in low and any(w in low for w in ("истекла", "не активна", "войдите", "авториз"))
    ) or any(k in low for k in (" 401", "(401)", " 419", "(419)")):
        return "session"

    if any(k in low for k in ("резюме не найдено", "нет резюме", "выберите резюме")):
        return "resume"

    if any(k in low for k in (
        "отклик не отправлен", "отклонила отклик", "ошибка отклика",
        "не удалось отправить отклик", "кнопка отклика", "откликнуться",
    )):
        return "apply"

    if any(k in low for k in (
        "ошибка llm", "ошибка ии", "квот", "429", "лимит", "провайдер",
        "api-ключ", "невалидный ключ", "модель", "перегрузка сервера",
        "gemini", "mistral", "groq", "openrouter", "cerebras", "gigachat",
        "не подключён ни один ии",
    )):
        return "llm"

    if (match_score or 0) > 0:
        return "apply"

    return "other"


def summarize_error_reason(reason: Optional[str], max_len: int = 140) -> str:
    """Короткая однострочная причина ошибки для карточки вакансии."""
    first_line = ""
    for line in (reason or "").splitlines():
        s = line.strip()
        if s:
            first_line = s
            break
    if not first_line:
        return "Причина не указана — откройте карточку для подробностей"
    cleaned = _PREFIX_RE.sub("", first_line).strip() or first_line
    if len(cleaned) > max_len:
        return cleaned[: max_len - 1].rstrip() + "…"
    return cleaned


def describe_vacancy_error(reason: Optional[str], match_score: Optional[int] = None) -> Dict[str, str]:
    """Полное описание ошибки для карточки: категория, бейдж, краткий текст и рекомендуемое действие."""
    category = classify_error_category(reason, match_score)
    meta = ERROR_CATEGORY_META[category]
    return {
        "category": category,
        "label": meta["label"],
        "summary": summarize_error_reason(reason),
        "action": meta["action"],
        "action_label": meta["action_label"],
    }
