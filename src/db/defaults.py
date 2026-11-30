"""Дефолтные настройки, системный промпт, каталог провайдеров и утилиты работы с API-ключами."""
import json
import os
import re
from typing import Any, Dict, List, Optional

from src.core.config import Config

from .connection import APP_DB_PATH, get_db_path


DEFAULT_SYSTEM_PROMPT = """Вы — профессиональный IT-рекрутер и эксперт. Оцените соответствие резюме вакансии по 5 шкалам и при совпадении составьте лаконичное сопроводительное письмо.

РЕЗЮМЕ КАНДИДАТА:
{resume_text}

ВАКАНСИЯ:
{vacancy_title} | {company}
Зарплата: {salary} | Опыт: {experience} | Формат: {employment}, {schedule}, {location}
Навыки: {skills}
Описание:
{description}

ОЦЕНКА СООТВЕТСТВИЯ (краткий разбор в reasoning перед выставлением scores):
1. СТЕК И КЛЮЧЕВЫЕ ТЕХНОЛОГИИ (stack_score, 0–30):
   - СТРОГИЙ ЗАПРЕТ: Если вакансия требует ДРУГОЙ ключевой язык, фреймворк или основной стек, которого нет в резюме кандидата:
     СТРОГО ставьте stack_score: 0–5, match_score < 40, is_match: false и cover_letter: "". Откликаться на такие вакансии КАТЕГОРИЧЕСКИ ЗАПРЕЩЕНО.
   - 25-30 идеал, 15-24 частичный, 0-14 нет ключевого стека.
2. РЕЛЕВАНТНЫЙ ОПЫТ И СТАЖ В ГОДАХ (experience_score, 0–25): оценивайте именно РЕЛЕВАНТНЫЙ коммерческий опыт под задачи вакансии (20-25 закрывает требование, 10-19 чуть меньше; для непрофильных ролей ставьте 0-5).
3. ГРЕЙД И УРОВЕНЬ ОТВЕТСТВЕННОСТИ (grade_score, 0–20): Junior/Middle/Senior/Lead (16-20 точное, 8-15 смежный, 0-7 сильный разрыв, включая явный Overqualified).
4. ЗАДАЧИ И ДОМЕННАЯ СПЕЦИФИКА (domain_score, 0–15): соответствие предметной области и типа задач опыту кандидата (12-15 идентично, 6-11 смежно, 0-5 чуждый домен).
5. ФОРМАТ РАБОТЫ, ЛОКАЦИЯ И УСЛОВИЯ (format_score, 0–10): 10 удаленка или город проживания кандидата (из резюме/профиля), 5-8 гибрид, 0-2 офис в чужом городе.
6. БЛОКИРУЮЩИЕ ФАКТОРЫ (has_hard_blocker, blocker_reason):
   - ВНИМАНИЕ: Локация, город и формат работы (офис, гибрид) СТРОГО НЕ ЯВЛЯЮТСЯ блокерами! По ним просто выставляется низкий format_score (0-2), чтобы при высоком совпадении стека кандидат мог откликнуться и договориться об удаленке на собеседовании. has_hard_blocker из-за офиса или города ставить ЗАПРЕЩЕНО.
   - has_hard_blocker = true допустимо ТОЛЬКО при абсолютной юридической/технической невозможности: строгое иностранное гражданство, закрытая гостайна.

ПРАВИЛА СОПРОВОДИТЕЛЬНОГО ПИСЬМА (3–5 предложений, до 500 символов, ТОЛЬКО если is_match = true, иначе СТРОГО пустая строка ""):
- СТРОГИЙ ЗАПРЕТ: НЕ писать название позиции («Откликаюсь на...»), НЕ использовать штампы («мой опыт решает задачи», «прошу рассмотреть», «Обратил внимание на задачу по...»), НЕ писать имя компании в лоб.
- СТРУКТУРА:
  1. Приветствие и вход в техническую суть (своими словами, без клише «Обратил внимание на...»).
  2. Фактура и инструмент из РЕЗЮМЕ кандидата (1–2 предложения с подтвержденным кейсом под задачу работодателя).
  3. Партнерское приглашение к диалогу («Буду рад созвониться и обсудить технические задачи команды. С уважением, {candidate_name}»).
- ПОДПИСЬ: СТРОГО «С уважением, {candidate_name}» (НЕ писать «Кандидат»).
- ТОН: уверенный диалог сильного инженера с нанимающим тимлидом, только факты из резюме.

Верните строго JSON:
{{
  "reasoning": "string (краткий разбор совпадения стека, стажа, грейда и формата)",
  "scores": {{
    "stack_score": int,
    "experience_score": int,
    "grade_score": int,
    "domain_score": int,
    "format_score": int
  }},
  "has_hard_blocker": bool,
  "blocker_reason": "string или null",
  "match_score": int,
  "is_match": bool,
  "cover_letter": "string"
}}"""

# Модели, которые провайдеры убрали: выбранная мёртвая модель заменяется моделью по умолчанию,
# а сама она удаляется из каталога. Пополнять при очередном «model_not_found».
DEAD_MODELS = {
    "openrouter": {
        "meta-llama/llama-3.3-70b-instruct:free",
        "google/gemini-2.0-flash-exp:free",
        "google/gemini-2.0-pro-exp-02-05:free",
        "qwen/qwen-2.5-72b-instruct:free",
        "deepseek/deepseek-r1:free",
        "mistralai/mistral-7b-instruct:free",
        "z-ai/glm-5.2:free",
        "meta-llama/llama-3.2-1b-instruct:free",
        "meta-llama/llama-3.2-3b-instruct:free",
    },
    "groq": {"llama-3.3-70b-versatile", "deepseek-r1-distill-llama-70b", "llama-3.1-8b-instant", "gemma2-9b-it"},
    "cerebras": {"llama-3.3-70b", "llama3.1-8b"},
}


def is_dead_model(provider_id: str, model_id: Optional[str]) -> bool:
    return bool(model_id) and model_id in DEAD_MODELS.get(provider_id, ())


# Порядок в списке — порядок провайдеров по умолчанию (основной, затем резервные)
DEFAULT_PROVIDERS = [
    {
        "id": "gemini",
        "name": "Google Gemini",
        "protocol": "gemini",
        "base_url": "",
        "get_key_url": "https://aistudio.google.com/app/apikey",
        "description": "Мультимодальные модели Google высокой скорости и точности для анализа вакансий.",
        "active_model": "gemini-3.6-flash",
        "temperature": 0.2,
        "legacy_key_names": ["gemini_api_keys", "gemini_api_key", "google_api_keys"],
        "legacy_model_name": "gemini_model",
    },
    {
        "id": "mistral",
        "name": "Mistral AI",
        "protocol": "mistral",
        "base_url": "https://api.mistral.ai/v1",
        "get_key_url": "https://console.mistral.ai/api-keys/",
        "description": "Европейский провайдер моделей Mistral для анализа стека и генерации писем.",
        "active_model": "ministral-8b-latest",
        "temperature": 0.2,
        "legacy_key_names": ["mistral_api_keys", "mistral_api_key"],
        "legacy_model_name": "mistral_model",
    },
    {
        "id": "groq",
        "name": "Groq LPU",
        "protocol": "openai",
        "base_url": "https://api.groq.com/openai/v1",
        "get_key_url": "https://console.groq.com/keys",
        "description": "Сверхбыстрый LPU-инференс открытых моделей (Qwen, GPT-OSS) с мгновенным откликом.",
        "active_model": "qwen/qwen3.8-27b",
        "temperature": 0.2,
        "legacy_key_names": ["groq_api_keys", "groq_api_key"],
        "legacy_model_name": "groq_model",
    },
    {
        "id": "openrouter",
        "name": "OpenRouter",
        "protocol": "openai",
        "base_url": "https://openrouter.ai/api/v1",
        "get_key_url": "https://openrouter.ai/keys",
        "description": "Единый API-шлюз ко множеству современных нейросетей с автоматической маршрутизацией моделей.",
        "active_model": "openrouter/free",
        "temperature": 0.2,
        "legacy_key_names": ["openrouter_api_keys"],
        "legacy_model_name": "openrouter_model",
    },
    {
        "id": "cerebras",
        "name": "Cerebras Cloud",
        "protocol": "openai",
        "base_url": "https://api.cerebras.ai/v1",
        "get_key_url": "https://cloud.cerebras.ai/",
        "description": "Аппаратный инференс открытых моделей (Qwen, GPT-OSS) на чипах Wafer-Scale Engine.",
        "active_model": "qwen-3.8-27b",
        "temperature": 0.2,
        "legacy_key_names": ["cerebras_api_keys", "cerebras_api_key"],
        "legacy_model_name": "cerebras_model",
    },
    {
        "id": "gigachat",
        "name": "GigaChat (Сбер)",
        "protocol": "gigachat",
        "base_url": "https://api.giga.chat/v1",
        "get_key_url": "https://developers.sber.ru/studio/workspaces",
        "description": "Российские модели Сбера с родным русским языком. Freemium для физлиц, работает без VPN.",
        "active_model": "GigaChat-2-Pro",
        "temperature": 0.2,
        "legacy_key_names": ["gigachat_api_keys"],
        "legacy_model_name": "gigachat_model",
    }
]

def _clean_key(key: Any) -> str:
    """Очищает строку ключа от случайных кавычек, скобок и пробелов."""
    if not key:
        return ""
    s = str(key).strip()
    # Удаляем обрамляющие квадратные скобки и кавычки, если они попали в строку при некорректном парсинге
    s = s.strip("[]\"' \t\r\n")
    return s

def _split_keys(raw: Any) -> List[str]:
    """Разбивает поле ключей (JSON-массив, строка через запятую/перенос или список) без дедупликации."""
    if not raw:
        return []
    items = []
    if isinstance(raw, list):
        items = raw
    elif isinstance(raw, str):
        trimmed = raw.strip()
        if trimmed.startswith("[") and trimmed.endswith("]"):
            try:
                parsed = json.loads(trimmed)
                if isinstance(parsed, list):
                    items = parsed
                else:
                    items = [parsed]
            except Exception:
                items = trimmed.replace(",", "\n").splitlines()
        else:
            items = trimmed.replace(",", "\n").splitlines()
    else:
        items = [raw]
    return [c for c in (_clean_key(item) for item in items) if c and not c.lower().startswith("your_")]

def _parse_keys_field(raw: Any) -> List[str]:
    """Универсально парсит ключи из JSON-массива, строки через запятую/перенос или списка."""
    seen = set()
    result = []
    for cleaned in _split_keys(raw):
        if cleaned not in seen:
            seen.add(cleaned)
            result.append(cleaned)
    return result

def _env_provider_keys(prov: Dict[str, Any]) -> List[str]:
    """Ключи провайдера из переменных окружения (.env) — для первичного заполнения рабочей БД."""
    if os.path.abspath(get_db_path()) != os.path.abspath(APP_DB_PATH):
        return []
    if prov["protocol"] == "gemini":
        return list(Config.GEMINI_API_KEYS)
    if prov["protocol"] == "mistral":
        return list(Config.MISTRAL_API_KEYS)
    if prov["id"] == (Config.OPENAI_PROVIDER_PRESET or "groq"):
        return list(Config.OPENAI_API_KEYS)
    return []

# Встроенные провайдеры, которые больше не работают: их строки и модели удаляются из БД при запуске
REMOVED_PROVIDERS = ("github",)  # GitHub Models закрыт 30.07.2026



def mask_api_key(key: str) -> str:
    """Маскирует ключ для безопасного отображения в интерфейсе."""
    if not key:
        return ""
    k = _clean_key(key)
    if len(k) <= 10:
        return k[:2] + "••••••••" + k[-2:] if len(k) >= 4 else "••••••••"
    return k[:6] + "••••••••" + k[-4:]

MASK_CHAR = "•"

def resolve_masked_keys(incoming: Any, existing: Any) -> List[str]:
    """Возвращает маскированные ключи из UI к настоящим значениям.

    API отдаёт ключи только в маскированном виде, а интерфейс присылает список обратно целиком.
    Маска, совпадающая с сохранённым ключом, заменяется на него; новые ключи передаются как есть;
    маска, которой нет среди сохранённых ключей, отбрасывается, чтобы не сохранить её вместо ключа.
    """
    by_mask: Dict[str, List[str]] = {}
    for key in _parse_keys_field(existing):
        by_mask.setdefault(mask_api_key(key), []).append(key)
    resolved = []
    for key in _split_keys(incoming):
        if MASK_CHAR not in key:
            resolved.append(key)
        elif by_mask.get(key):
            # Одинаковые маски у разных ключей разбираем по порядку, чтобы не потерять ни один
            resolved.append(by_mask[key].pop(0))
    return _parse_keys_field(resolved)
