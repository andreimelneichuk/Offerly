import os
import sys
import re
import json
import time
import uuid
import logging
import threading
from typing import Dict, Any, List, Tuple, Optional, NamedTuple, Callable
from pydantic import BaseModel, Field, field_validator
import requests

def _coerce_to_str(v: Any) -> str:
    """Преобразует строку, словарь или список от LLM в валидную строку для Pydantic."""
    if v is None:
        return ""
    if isinstance(v, str):
        return v
    if isinstance(v, dict):
        # Если модель вложила текст под типичными ключами
        for key in ["text", "cover_letter", "letter", "content", "body", "suggestion", "summary", "answer", "reasoning", "note"]:
            if key in v and isinstance(v[key], str) and v[key].strip():
                return v[key].strip()
        # Иначе формируем читаемый текст из полей словаря
        lines = []
        for k, val in v.items():
            if isinstance(val, dict):
                sub = "; ".join(f"{sk}: {sv}" for sk, sv in val.items())
                lines.append(f"{k}: {sub}")
            elif isinstance(val, list):
                sub = ", ".join(str(item) for item in val)
                lines.append(f"{k}: {sub}")
            else:
                lines.append(f"{k}: {val}")
        return "\n".join(lines).strip()
    if isinstance(v, list):
        return "\n".join(str(item) for item in v if item is not None).strip()
    return str(v)

try:
    from google import genai
    from google.genai import types
except ImportError:
    genai = None
    class _DummyTypes:
        class GenerateContentConfig:
            def __init__(self, *args, **kwargs):
                pass
    types = _DummyTypes

from src.core.config import Config
from src.core.paths import get_bundle_dir
from src.db import database

logger = logging.getLogger("LLMAnalyzer")

class QuotaExceededError(Exception):
    """Исключение при исчерпании лимитов / квот всех настроенных LLM провайдеров."""
    pass

class EvaluationScores(BaseModel):
    stack_score: int = Field(default=0, ge=0, le=30, description="Совпадение стека технологий (от 0 до 30 баллов)")
    experience_score: int = Field(default=0, ge=0, le=25, description="Релевантный профильный опыт и стаж в годах (от 0 до 25 баллов)")
    grade_score: int = Field(default=0, ge=0, le=20, description="Соответствие грейду и уровню ответственности (от 0 до 20 баллов)")
    domain_score: int = Field(default=0, ge=0, le=15, description="Совпадение задач и специфики домена (от 0 до 15 баллов)")
    format_score: int = Field(default=0, ge=0, le=10, description="Формат работы, локация и условия (от 0 до 10 баллов)")

    @property
    def total(self) -> int:
        return self.stack_score + self.experience_score + self.grade_score + self.domain_score + self.format_score

class VacancyAnalysis(BaseModel):
    reasoning: str = Field(description="Подробный критический разбор (рассуждение вслух, Chain of Thought): сопоставление стека, стажа в годах, грейда, домена и формата работы ПЕРЕД выставлением оценок")
    scores: Optional[EvaluationScores] = Field(default=None, description="Оценки по 5 шкалам соответствия (суммарно от 0 до 100)")
    has_hard_blocker: bool = Field(default=False, description="True, если есть критическое непреодолимое противоречие (очный офис без переезда, гражданство/гостайна, полное несовпадение направления)")
    blocker_reason: Optional[str] = Field(default=None, description="Описание блокирующего фактора, если has_hard_blocker = True")
    match_score: int = Field(default=0, description="Суммарная оценка соответствия от 0 до 100")
    is_match: bool = Field(default=False, description="Подходит ли вакансия для отклика (True/False)")
    cover_letter: str = Field(default="", description="Краткое (3-5 предложений), персонализированное сопроводительное письмо на русском языке на основе выбранного резюме. Заполняется только если нет блокеров и кандидат подходит.")
    selected_resume_id: Optional[str] = Field(default=None, description="ID выбранного лучшего резюме (если передано несколько резюме)")
    selected_resume_title: Optional[str] = Field(default=None, description="Название/должность выбранного лучшего резюме")
    analyzed_by_provider: Optional[str] = Field(default=None, description="ID или имя провайдера LLM, выполнившего анализ")
    analyzed_by_model: Optional[str] = Field(default=None, description="Название модели LLM, выполнившей анализ")

    @field_validator("reasoning", "cover_letter", mode="before")
    @classmethod
    def _coerce_analysis_strings(cls, v: Any) -> str:
        return _coerce_to_str(v)

    @field_validator("blocker_reason", mode="before")
    @classmethod
    def _coerce_blocker_reason(cls, v: Any) -> Optional[str]:
        if v is None:
            return None
        res = _coerce_to_str(v)
        return res if res.strip() and res.lower() != "null" and res.lower() != "none" else None

    @field_validator("scores", mode="before")
    @classmethod
    def _coerce_scores(cls, v: Any) -> Optional[EvaluationScores]:
        if isinstance(v, EvaluationScores):
            return v
        if isinstance(v, dict):
            return EvaluationScores(
                stack_score=max(0, min(30, int(v.get("stack_score", 0)))),
                experience_score=max(0, min(25, int(v.get("experience_score", 0)))),
                grade_score=max(0, min(20, int(v.get("grade_score", 0)))),
                domain_score=max(0, min(15, int(v.get("domain_score", 0)))),
                format_score=max(0, min(10, int(v.get("format_score", 0))))
            )
        return None

    def calculate_total_score(self) -> int:
        """Пересчитывает match_score как сумму баллов по 5 шкалам, если scores задан."""
        if self.scores:
            calculated = self.scores.total
            self.match_score = max(0, min(100, calculated))
            if self.scores.stack_score < 15:
                self.is_match = False
                self.cover_letter = ""
        return self.match_score

class QuestionAnswer(BaseModel):
    id: str = Field(description="Уникальный идентификатор вопроса (или имя поля формы, например task_335457717_text)")
    question_text: str = Field(description="Текст вопроса работодателя")
    answer: str = Field(description="Точный, профессиональный и емкий ответ на русском языке (или выбранный вариант ответа из вариантов options)")
    confidence: int = Field(description="Уверенность модели в правильности/соответствии ответа от 0 до 100")
    requires_user_input: bool = Field(description="True, если вопрос требует индивидуального решения пользователя (например, редкие личные условия, не указанные в резюме/профиле); False, если ответ понятен и уверенно следует из резюме или профиля")
    reasoning: str = Field(description="Краткое обоснование выбранного ответа")

    @field_validator("answer", "reasoning", mode="before")
    @classmethod
    def _coerce_answer_strings(cls, v: Any) -> str:
        return _coerce_to_str(v)

class QuestionsAnalysisResult(BaseModel):
    answers: List[QuestionAnswer] = Field(description="Список ответов на каждый заданный вопрос")
    all_confident: bool = Field(description="True, если все вопросы закрыты уверенно и не требуют ручного ввода")

class CoverLetterResult(BaseModel):
    cover_letter: str = Field(description="Краткое (3-5 предложений), персонализированное сопроводительное письмо на русском языке на основе выбранного резюме.")

    @field_validator("cover_letter", mode="before")
    @classmethod
    def _coerce_cover_letter(cls, v: Any) -> str:
        return _coerce_to_str(v)

class ResumeRequirement(BaseModel):
    requirement: str = Field(default="", description="Требование вакансии")
    status: str = Field(default="нет", description="есть / частично / близко / нет — по резюме",
                        json_schema_extra={"enum": ["есть", "частично", "близко", "нет"]})
    evidence: str = Field(default="", description="id строки или навык из резюме, подтверждающий статус")
    why: str = Field(default="", description="Коротко: почему такой статус")
    add_skill: str = Field(default="", description="Для «близко»: одно название требуемого инструмента из вакансии")
    where: str = Field(default="", description="id мест работы (exp:N), где требование видно")
    question: str = Field(default="", description="Вопрос кандидату, если такой опыт мог быть, но в резюме не написан")

    @field_validator("requirement", "status", "evidence", "why", "add_skill", "where", "question", mode="before")
    @classmethod
    def _coerce_requirement_strings(cls, v: Any) -> str:
        return _coerce_to_str(v)


class ResumeHighlight(BaseModel):
    target_id: str = Field(default="", description="id строки summary:N или exp:N:M")
    parts: List[int] = Field(default_factory=list, description="Номера частей строки {N}, которые нужно вынести вперёд")
    requirement: str = Field(default="", description="Требование вакансии со статусом «есть», ради которого правка")

    @field_validator("target_id", "requirement", mode="before")
    @classmethod
    def _coerce_highlight_strings(cls, v: Any) -> str:
        return _coerce_to_str(v)

    @field_validator("parts", mode="before")
    @classmethod
    def _coerce_parts(cls, v: Any) -> List[int]:
        """Номера частей: [2, 3], "2,3", "{2}" — слабые модели пишут по-разному."""
        return [int(n) for n in re.findall(r"\d+", str(v if not isinstance(v, list) else " ".join(map(str, v))))]


class ResumeAnalysisResult(BaseModel):
    requirements: List[ResumeRequirement] = Field(default_factory=list)
    highlights: List[ResumeHighlight] = Field(default_factory=list)


class ResumeLineRewrite(BaseModel):
    target_id: str = ""
    new_text: str = ""

    @field_validator("target_id", "new_text", mode="before")
    @classmethod
    def _coerce_rewrite_strings(cls, v: Any) -> str:
        return _coerce_to_str(v)


class ResumeRewriteResult(BaseModel):
    lines: List[ResumeLineRewrite] = Field(default_factory=list)


UNIFIED_PROVIDERS = {
    "gemini": {
        "id": "gemini",
        "name": "🔵 Google Gemini API",
        "icon": "✨",
        "protocol": "gemini",
        "base_url": "https://generativelanguage.googleapis.com",
        "default_model": "gemini-3.6-flash",
        "is_free": True,
        "models": [
            {"id": "gemini-3.6-flash", "name": "gemini-3.6-flash (Рекомендуемая, актуальная)", "is_free": True, "is_default": True, "context_window": 1000000},
            {"id": "gemini-2.5-flash", "name": "gemini-2.5-flash", "is_free": True, "context_window": 1000000},
            {"id": "gemini-2.0-flash", "name": "gemini-2.0-flash", "is_free": True, "context_window": 1000000},
            {"id": "gemini-3.5-flash", "name": "gemini-3.5-flash", "is_free": True, "context_window": 1000000},
            {"id": "gemini-flash-latest", "name": "gemini-flash-latest", "is_free": True, "context_window": 1000000},
            {"id": "gemini-3.1-pro-preview", "name": "gemini-3.1-pro-preview", "is_free": True, "context_window": 2000000}
        ],
        "get_key_url": "https://aistudio.google.com/app/apikey",
        "key_prefix_hint": "AIzaSy...",
        "description": "Мультимодальные модели Google Gemini с длинным контекстом для детального анализа резюме.",
        "badge": "Gemini Flash"
    },
    "mistral": {
        "id": "mistral",
        "name": "🟠 Mistral AI",
        "icon": "🌊",
        "protocol": "mistral",
        "base_url": "https://api.mistral.ai/v1",
        "default_model": "ministral-8b-latest",
        "is_free": True,
        "models": [
            {"id": "ministral-8b-latest", "name": "ministral-8b-latest (8B, быстрая и точная)", "is_free": True, "is_default": True, "context_window": 128000},
            {"id": "open-mistral-nemo", "name": "open-mistral-nemo (12B)", "is_free": True, "context_window": 128000},
            {"id": "ministral-3b-latest", "name": "ministral-3b-latest (3B)", "is_free": True, "context_window": 128000},
            {"id": "codestral-latest", "name": "codestral-latest (IT и код)", "is_free": False, "context_window": 256000},
            {"id": "mistral-small-latest", "name": "mistral-small-latest", "is_free": False, "context_window": 128000},
            {"id": "mistral-large-latest", "name": "mistral-large-latest (Макс. качество)", "is_free": False, "context_window": 128000}
        ],
        "get_key_url": "https://console.mistral.ai/api-keys/",
        "key_prefix_hint": "mistral_...",
        "description": "Европейский провайдер моделей Mistral для анализа стека и генерации писем.",
        "badge": "Mistral AI"
    },
    "groq": {
        "id": "groq",
        "name": "⚡ Groq",
        "icon": "⚡",
        "protocol": "openai",
        "base_url": "https://api.groq.com/openai/v1",
        "default_model": "qwen/qwen3.8-27b",
        "is_free": True,
        "models": [
            {"id": "qwen/qwen3.8-27b", "name": "qwen3.8-27b (Рекомендуемая)", "is_free": True, "is_default": True, "context_window": 131072},
            {"id": "openai/gpt-oss-120b", "name": "gpt-oss-120b (120B, рассуждающая)", "is_free": True, "context_window": 131072},
            {"id": "openai/gpt-oss-20b", "name": "gpt-oss-20b (быстрая)", "is_free": True, "context_window": 131072}
        ],
        "get_key_url": "https://console.groq.com/keys",
        "key_prefix_hint": "gsk_...",
        "description": "Сверхбыстрый LPU-инференс открытых моделей (Qwen, GPT-OSS) с мгновенным откликом.",
        "badge": "Groq LPU"
    },
    "openrouter": {
        "id": "openrouter",
        "name": "🌐 OpenRouter",
        "icon": "🌐",
        "protocol": "openai",
        "base_url": "https://openrouter.ai/api/v1",
        "default_model": "openrouter/free",
        "is_free": True,
        "models": [
            {"id": "openrouter/free", "name": "Free Models Router (Авто-выбор)", "is_free": True, "is_default": True, "context_window": 200000},
            {"id": "nvidia/nemotron-3-super-120b-a12b:free", "name": "NVIDIA Nemotron 3 Super 120B", "is_free": True, "context_window": 262144},
            {"id": "minimax/minimax-m2.7:free", "name": "MiniMax M2.7", "is_free": True, "context_window": 196608},
            {"id": "minimax/minimax-m3:free", "name": "MiniMax M3", "is_free": True, "context_window": 1048576},
            {"id": "google/gemma-4-31b-it:free", "name": "Google Gemma 4 31B", "is_free": True, "context_window": 262144},
            {"id": "liquid/lfm-2.5-2.6b:free", "name": "LiquidAI LFM 2.5 2.6B", "is_free": True, "context_window": 65536},
            {"id": "cohere/north-mini-code:free", "name": "Cohere North Mini Code", "is_free": True, "context_window": 256000}
        ],
        "get_key_url": "https://openrouter.ai/keys",
        "key_prefix_hint": "sk-or-v1-...",
        "description": "Единый API-шлюз ко множеству нейросетей с автоматической маршрутизацией моделей.",
        "badge": "OpenRouter"
    },
    "cerebras": {
        "id": "cerebras",
        "name": "🧠 Cerebras Cloud",
        "icon": "🧠",
        "protocol": "openai",
        "base_url": "https://api.cerebras.ai/v1",
        "default_model": "qwen-3.8-27b",
        "is_free": True,
        "models": [
            {"id": "qwen-3.8-27b", "name": "qwen-3.8-27b (Рекомендуемая)", "is_free": True, "is_default": True, "context_window": 65536},
            {"id": "gpt-oss-120b", "name": "gpt-oss-120b (120B, рассуждающая)", "is_free": True, "context_window": 131072}
        ],
        "get_key_url": "https://cloud.cerebras.ai/",
        "key_prefix_hint": "csk-...",
        "description": "Аппаратный инференс моделей Llama на специализированных чипах Wafer-Scale Engine.",
        "badge": "Cerebras WSE"
    },
    "gigachat": {
        "id": "gigachat",
        "name": "🟢 GigaChat (Сбер)",
        "icon": "🟢",
        "protocol": "gigachat",
        "base_url": "https://api.giga.chat/v1",
        "default_model": "GigaChat-2-Pro",
        "is_free": True,
        "models": [
            {"id": "GigaChat-2-Pro", "name": "GigaChat-2-Pro (Рекомендуемая)", "is_free": True, "is_default": True, "context_window": 131072},
            {"id": "GigaChat-2-Max", "name": "GigaChat-2-Max (Макс. качество)", "is_free": True, "context_window": 131072},
            {"id": "GigaChat-2", "name": "GigaChat-2 Lite (быстрая, самая большая квота)", "is_free": True, "context_window": 131072},
            {"id": "GigaChat-3-Ultra", "name": "GigaChat-3-Ultra", "is_free": True, "context_window": 131072}
        ],
        "get_key_url": "https://developers.sber.ru/studio/workspaces",
        "key_prefix_hint": "Authorization key (Base64)",
        "description": "Российские модели Сбера с родным русским языком. Freemium для физлиц, работает без VPN.",
        "badge": "GigaChat"
    },
    "custom": {
        "id": "custom",
        "name": "🛠️ Пользовательский OpenAI / Ollama",
        "icon": "🛠️",
        "protocol": "openai",
        "base_url": "http://localhost:11434/v1",
        "default_model": "llama3.2",
        "is_free": True,
        "models": [
            {"id": "llama3.2", "name": "llama3.2 (локальная)", "is_free": True, "is_default": True, "context_window": 128000},
            {"id": "qwen2.5:14b", "name": "qwen2.5:14b (локальная)", "is_free": True, "context_window": 32768},
            {"id": "gpt-4o-mini", "name": "gpt-4o-mini", "is_free": False, "context_window": 128000}
        ],
        "get_key_url": "https://platform.openai.com/api-keys",
        "key_prefix_hint": "sk-...",
        "description": "Любой совместимый с OpenAI API сервер (локальный Ollama, LM Studio, vLLM или прокси).",
        "badge": "Custom API"
    }
}

PROTOCOL_DEFAULT_MODELS = {"gemini": "gemini-2.5-flash", "mistral": "open-mistral-nemo", "openai": "llama-3.3-70b-versatile",
                           "gigachat": "GigaChat-2-Pro"}

# GigaChat авторизуется в два шага: Authorization key обменивается на Access token, который живёт 30 минут
GIGACHAT_OAUTH_URL = "https://ngw.devices.sberbank.ru:9443/api/v2/oauth"
GIGACHAT_SCOPE = "GIGACHAT_API_PERS"
# Серверы GigaChat подписаны НУЦ Минцифры, которого нет в стандартном наборе сертификатов.
# Ему доверяют только запросы к GigaChat, остальные провайдеры проверяются как обычно.
GIGACHAT_CA_BUNDLE = os.path.join(get_bundle_dir(), "assets", "certs", "russian_trusted_root_ca.pem")
OPENROUTER_HEADERS = {"HTTP-Referer": "https://github.com/andreimelneichuk/hh_job_applier", "X-Title": "HH Job Applier"}


class KeyCallError(Exception):
    """Сбой запроса с конкретным ключом.

    kind: rate_limit (429/квота) | auth (ключ невалиден) | unavailable (5xx/перегрузка, повторяется)
          | network (сеть/таймаут) | error (некорректный запрос — другие ключи не помогут).
    """

    def __init__(self, kind: str, detail: str = "", retry_after: Optional[float] = None):
        super().__init__(detail)
        self.kind = kind
        self.detail = detail
        self.retry_after = retry_after


class LLMTask(NamedTuple):
    label: str          # для логов
    schema: Any         # pydantic-схема ответа (structured output Gemini)
    system_prompt: str  # системное сообщение для chat/completions


ANALYSIS_TASK = LLMTask(
    "анализ вакансии", VacancyAnalysis,
    "You are a professional HR recruiter evaluating candidate resumes against job vacancy. Always respond strictly in valid JSON format."
)
QUESTIONS_TASK = LLMTask(
    "ответы на вопросы", QuestionsAnalysisResult,
    "You are a professional career assistant answering job applicant screening questions in Russian. Always return valid JSON matching schema: "
    "{\"answers\": [{\"id\": str, \"question_text\": str, \"answer\": str, \"confidence\": int, \"requires_user_input\": bool, \"reasoning\": str}], \"all_confident\": bool}."
)
COVER_LETTER_TASK = LLMTask(
    "сопроводительное письмо", CoverLetterResult,
    "You are a professional career consultant writing a personalized cover letter in Russian. Return valid JSON matching schema: {\"cover_letter\": str}."
)


RESUME_ANALYSIS_TASK = LLMTask(
    "разбор резюме под вакансию", ResumeAnalysisResult,
    "You are a careful career consultant. Compare an EXISTING resume with a job vacancy honestly: what is there, "
    "what has an equivalent substitute, what is missing, and which resume lines show the matching requirements. "
    "You do not edit anything. Return valid JSON matching schema: {\"requirements\": [{\"requirement\": str, "
    "\"status\": \"есть|частично|близко|нет\", \"evidence\": str, \"where\": str, \"why\": str, \"add_skill\": str, "
    "\"question\": str}], "
    "\"highlights\": [{\"target_id\": str, \"parts\": [int], \"requirement\": str}]}."
)
RESUME_FACTS_TASK = LLMTask(
    "оформление ответов кандидата", ResumeRewriteResult,
    "You are an editor. You turn a candidate's own short answer into one resume line, using only the facts of the "
    "answer. You add nothing. Return valid JSON matching schema: {\"lines\": [{\"target_id\": str, \"new_text\": str}]}."
)
RESUME_REWRITE_TASK = LLMTask(
    "переформулировка строк резюме", ResumeRewriteResult,
    "You are an editor. You rephrase resume lines so that a given point comes first, using only the words and facts "
    "of the line itself. You add nothing. Return valid JSON matching schema: {\"lines\": [{\"target_id\": str, \"new_text\": str}]}."
)


def _strip_code_fence(text: str) -> str:
    """Убирает markdown-обёртку ```json ... ``` вокруг ответа модели."""
    raw = (text or "").strip()
    if raw.startswith("```"):
        lines = raw.splitlines()[1:]
        if lines and lines[-1].startswith("```"):
            lines = lines[:-1]
        raw = "\n".join(lines).strip()
    return raw


def _parse_analysis(text: str) -> VacancyAnalysis:
    return VacancyAnalysis.model_validate_json(_strip_code_fence(text))


def _parse_questions(text: str) -> QuestionsAnalysisResult:
    """Разбирает ответы на вопросы, допуская типичные отклонения моделей от схемы."""
    parsed = json.loads(_strip_code_fence(text))
    if isinstance(parsed, list):
        parsed = {"answers": parsed}
    elif isinstance(parsed, dict) and "answers" not in parsed:
        alt = next((parsed[k] for k in ("questions_analysis", "questions", "results", "items", "data")
                    if isinstance(parsed.get(k), list)), None)
        parsed = {**parsed, "answers": alt} if alt is not None else {"answers": [parsed]}
    if "all_confident" not in parsed:
        parsed["all_confident"] = all(
            isinstance(a, dict) and a.get("confidence", 100) >= 85 and not a.get("requires_user_input", False)
            for a in parsed.get("answers", [])
        )
    return QuestionsAnalysisResult.model_validate(parsed)


RESUME_ID_RE = re.compile(r"^\[?(\w+(?::\d+)*)\]?((?::\d+)*)\]?$")
REQUIREMENT_STATUS_RE = re.compile(r"\s*\((есть|частично|близко|нет)\)\s*$", re.I)


def _resume_id(value: Any) -> str:
    """Слабые модели пишут id как в резюме: [exp:1], [summary]:1 — приводим к exp:1."""
    raw = re.sub(r"\s+", "", _coerce_to_str(value)).strip("«»\"'")
    m = RESUME_ID_RE.match(raw)
    return m.group(1) + m.group(2) if m else raw


def _loose_json(text: str) -> Any:
    """JSON из ответа модели: без обёртки ```, без текста до и после объекта."""
    raw = _strip_code_fence(text)
    raw = raw[min((i for i in (raw.find("{"), raw.find("[")) if i >= 0), default=0):]
    return json.JSONDecoder().raw_decode(raw)[0]


def _parse_resume_analysis(text: str) -> ResumeAnalysisResult:
    parsed = _loose_json(text)
    if isinstance(parsed, list):
        parsed = {"requirements": parsed}
    highlights = [{**h, "target_id": _resume_id(h.get("target_id"))}
                  for h in parsed.get("highlights") or [] if isinstance(h, dict)]
    return ResumeAnalysisResult.model_validate({"requirements": _requirements(parsed.get("requirements")),
                                                "highlights": highlights})


def _parse_resume_rewrite(text: str) -> ResumeRewriteResult:
    parsed = _loose_json(text)
    if isinstance(parsed, list):
        parsed = {"lines": parsed}
    lines = [{**l, "target_id": _resume_id(l.get("target_id"))} for l in parsed.get("lines") or [] if isinstance(l, dict)]
    return ResumeRewriteResult.model_validate({"lines": lines})


def _requirements(items: Any) -> List[Dict[str, Any]]:
    """Требования из ответа модели; слабые модели пишут их строкой «Python 5+ лет (есть)»."""
    out = []
    for r in items or []:
        if isinstance(r, str):
            m = REQUIREMENT_STATUS_RE.search(r)
            r = {"requirement": REQUIREMENT_STATUS_RE.sub("", r), "status": m.group(1).lower() if m else "нет"}
        if isinstance(r, dict):
            out.append(r)
    return out


def _parse_cover_letter(text: str) -> str:
    """Текст письма из JSON {"cover_letter": ...}; если модель вернула не JSON — сам текст."""
    raw = _strip_code_fence(text)
    try:
        parsed = json.loads(raw)
    except ValueError:
        letter = raw
    else:
        if isinstance(parsed, dict):
            letter = _coerce_to_str(parsed["cover_letter"] if "cover_letter" in parsed else next(iter(parsed.values()), ""))
        else:
            letter = _coerce_to_str(parsed)
    letter = letter.strip()
    if not letter:
        raise ValueError("Модель вернула пустое сопроводительное письмо")
    return letter


class LLMAnalyzer:
    # Статусы ключей всех провайдеров:
    # key -> {"status": "ok"|"error", "reason", "detail", "last_checked", "provider_id", "latency_ms", "retry_at"?}
    _key_statuses: Dict[str, dict] = {}
    # С какого ключа начинать ротацию: id провайдера -> индекс последнего сработавшего ключа
    _key_cursor: Dict[str, int] = {}

    RATE_LIMIT_DEFAULT_SEC = 60
    RATE_LIMIT_REASONS = ("rate_limit_or_quota", "rate_limited", "quota_exceeded")
    PERMANENT_KEY_ERRORS = ("invalid_api_key", "client_init_failed")

    OVERLOAD_RETRIES = 3        # повторы на том же ключе при 5xx/503 «high demand»
    OVERLOAD_BACKOFF_SEC = 3.0
    REQUEST_TIMEOUT_SEC = 90     # GigaChat Ultra на длинном разборе резюме отвечает от 10 до 60 с

    # Access token GigaChat по Authorization key: key -> (token, истекает в unix-секундах)
    _gigachat_tokens: Dict[str, Tuple[str, float]] = {}
    GIGACHAT_TOKEN_MARGIN_SEC = 60
    # Freemium GigaChat обслуживает запросы в один поток — параллельные получили бы 429
    _gigachat_lock = threading.Lock()

    @classmethod
    def get_key_statuses(cls) -> Dict[str, dict]:
        return dict(cls._key_statuses)

    @classmethod
    def record_key_status(cls, key: str, status: str, reason: str = "", detail: str = "", provider_id: str = "", latency_ms: int = 0,
                          retry_after: Optional[float] = None):
        """Записывает актуальный статус API-ключа. retry_after — через сколько секунд снимется лимит 429."""
        if not key:
            return
        now = time.time()
        info = {
            "status": status,
            "reason": reason,
            "detail": detail,
            "last_checked": now,
            "provider_id": provider_id,
            "latency_ms": latency_ms
        }
        if retry_after is not None:
            info["retry_at"] = now + retry_after
        cls._key_statuses[key] = info

    @classmethod
    def remove_key_status(cls, key: str):
        """Удаляет статус удаленного API-ключа из кэша."""
        if key:
            cls._key_statuses.pop(key, None)

    @staticmethod
    def _parse_retry_delay(detail: Any) -> Optional[float]:
        """Достаёт retryDelay из ответа 429 (Gemini пишет, например, 'retryDelay': '67478s')."""
        m = re.search(r"retryDelay['\"]?\s*:\s*['\"]?(\d+(?:\.\d+)?)s", str(detail or ""))
        return float(m.group(1)) if m else None

    @classmethod
    def key_state(cls, st: Optional[dict], now: Optional[float] = None) -> Tuple[str, Optional[float]]:
        """Состояние ключа по последнему статусу: ("ok"|"rate_limited"|"error", время снятия лимита).

        Лимит действует столько, сколько сказал провайдер (retryDelay): дневная квота Gemini
        снимается через часы, а не через минуту. Без подсказки — RATE_LIMIT_DEFAULT_SEC.
        """
        if not st:
            return "ok", None
        now = now if now is not None else time.time()
        if st.get("status") == "rate_limited" or st.get("reason") in cls.RATE_LIMIT_REASONS:
            retry_at = st.get("retry_at")
            if not retry_at:
                delay = cls._parse_retry_delay(st.get("detail"))
                retry_at = st.get("last_checked", 0) + (delay if delay is not None else cls.RATE_LIMIT_DEFAULT_SEC)
            return ("rate_limited", retry_at) if now < retry_at else ("ok", None)
        if st.get("status") in ("error", "invalid"):
            return "error", None
        return "ok", None

    @classmethod
    def _key_selectable(cls, st: Optional[dict]) -> bool:
        """Можно ли отправлять запрос с ключом: не под действующим лимитом и не заведомо невалидный.

        Временные сбои (сеть, 5xx) не исключают ключ — следующий запрос может пройти.
        """
        state, _ = cls.key_state(st)
        if state == "rate_limited":
            return False
        return not (state == "error" and (st or {}).get("reason") in cls.PERMANENT_KEY_ERRORS)

    @classmethod
    def _retry_hint(cls, provider_id: str) -> str:
        """« до HH:MM» — когда освободится ближайший ключ провайдера под лимитом (для логов)."""
        times = [t for st in cls._key_statuses.values() if st.get("provider_id") == provider_id
                 for state, t in [cls.key_state(st)] if state == "rate_limited" and t]
        return f" до {time.strftime('%H:%M', time.localtime(min(times)))}" if times else ""

    @classmethod
    def get_provider_status(cls, provider_id: str, keys: List[str], is_enabled: bool = True) -> dict:
        """
        Возвращает операционный статус провайдера:
        - active: готов к работе, ключи настроены и не исчерпаны
        - rate_limited: ключи настроены, но вендор вернул 429 Quota Exceeded
        - unconfigured: вообще нет ключей в пуле (0 ключей)
        - disabled: выключен пользователем
        """
        keys_list = [k for k in (keys or []) if k and not k.lower().startswith("your_")]
        if not is_enabled:
            return {
                "status": "disabled",
                "label": "Отключен",
                "color": "gray",
                "badge_class": "status-badge-disabled",
                "ready": False,
                "rate_limited": False,
                "unconfigured": False,
                "keys_count": len(keys_list),
                "available_keys_count": 0,
                "rate_limited_keys_count": 0,
                "message": "Провайдер выключен в настройках"
            }
        if not keys_list:
            return {
                "status": "unconfigured",
                "label": "Не настроен",
                "color": "neutral",
                "badge_class": "status-badge-neutral",
                "ready": False,
                "rate_limited": False,
                "unconfigured": True,
                "keys_count": 0,
                "available_keys_count": 0,
                "rate_limited_keys_count": 0,
                "message": "API-ключи не добавлены. Нажмите для настройки."
            }

        all_statuses = cls.get_key_statuses()
        rate_limited_count = 0
        error_count = 0
        ok_count = 0
        retry_times = []
        now = time.time()

        for k in keys_list:
            state, retry_at = cls.key_state(all_statuses.get(k), now)
            if state == "rate_limited":
                rate_limited_count += 1
                retry_times.append(retry_at)
            elif state == "error":
                error_count += 1
            else:
                ok_count += 1
        # Ближайший момент, когда освободится хотя бы один ключ под лимитом
        retry_at = min(retry_times) if retry_times else None

        # Рабочих ключей нет, но часть освободится по истечении лимита — это «лимит», а не «ошибка»
        if rate_limited_count > 0 and ok_count == 0:
            until = time.strftime("%H:%M", time.localtime(retry_at)) if retry_at else ""
            return {
                "status": "rate_limited",
                "label": f"Лимит исчерпан до {until}" if until else "Лимит исчерпан (429)",
                "retry_at": retry_at,
                "color": "amber",
                "badge_class": "status-badge-warning",
                "ready": False,
                "rate_limited": True,
                "unconfigured": False,
                "keys_count": len(keys_list),
                "available_keys_count": 0,
                "rate_limited_keys_count": rate_limited_count,
                "message": "Исчерпаны лимиты запросов (429). Включен автоматический Fallback."
                           + (f" Невалидных ключей: {error_count}." if error_count else "")
            }
        elif error_count > 0 and (error_count + rate_limited_count == len(keys_list)):
            return {
                "status": "error",
                "label": "Ошибка ключей",
                "color": "red",
                "badge_class": "status-badge-danger",
                "ready": False,
                "rate_limited": False,
                "unconfigured": False,
                "keys_count": len(keys_list),
                "available_keys_count": 0,
                "rate_limited_keys_count": rate_limited_count,
                "retry_at": retry_at,
                "message": "Ключи не прошли валидацию. Проверьте правильность ключей."
            }
        else:
            avail = len(keys_list) - rate_limited_count - error_count
            return {
                "status": "active",
                "label": "Активен",
                "color": "green",
                "badge_class": "status-badge-active",
                "ready": True,
                "rate_limited": False,
                "unconfigured": False,
                "keys_count": len(keys_list),
                "available_keys_count": avail,
                "rate_limited_keys_count": rate_limited_count,
                "retry_at": retry_at,
                "message": f"Готов к работе. В пуле {len(keys_list)} {('ключ' if len(keys_list) == 1 else 'ключа' if len(keys_list) in (2,3,4) else 'ключей')}."
            }

    def __init__(self, gemini_api_keys: List[str] = None, mistral_api_keys: List[str] = None, openai_api_keys: List[str] = None):
        """Источник ключей — providers_config. Явно переданные ключи (скрипты, тесты) подставляются
        провайдерам этого протокола, у которых своих ключей нет; OpenAI-совместимые — провайдеру
        OPENAI_PROVIDER_PRESET (по умолчанию Groq)."""
        self._key_overrides: Dict[str, List[str]] = {
            "gemini": database._parse_keys_field(gemini_api_keys or []),
            "mistral": database._parse_keys_field(mistral_api_keys or []),
            "openai": database._parse_keys_field(openai_api_keys or []),
        }
        self._gemini_clients: Dict[str, Any] = {}

    @staticmethod
    def _key_tag(key: str) -> str:
        return f"...{key[-6:]}" if len(key) > 6 else key

    def _provider_keys(self, cfg: Dict[str, Any]) -> List[str]:
        """Ключи провайдера с учётом ключей, переданных в конструктор."""
        keys = [k for k in cfg.get("api_keys") or [] if k]
        if keys:
            return keys
        protocol = cfg.get("protocol")
        if protocol == "openai" and cfg.get("id") != (Config.OPENAI_PROVIDER_PRESET or "groq"):
            return []
        return list(self._key_overrides.get(protocol) or [])

    def _pick_key(self, keys: List[str]) -> Optional[str]:
        """Первый пригодный ключ (для служебных запросов вроде списка моделей), иначе первый вообще."""
        keys = [k for k in keys or [] if k]
        return next((k for k in keys if self._key_selectable(self._key_statuses.get(k))), keys[0] if keys else None)

    def sync_provider_models(self, provider: str = "all") -> List[Dict[str, Any]]:
        """
        Запрашивает актуальный список моделей из API провайдера и сохраняет в SQLite БД.
        Поддерживает 'all', 'gemini', 'mistral', 'groq', 'openrouter', 'cerebras', 'gigachat', 'custom'.
        """
        target_providers = list(UNIFIED_PROVIDERS.keys()) if provider in ("all", "*", None) else [provider]
        all_synced = []

        for p in target_providers:
            info = UNIFIED_PROVIDERS.get(p)
            db_cfg = database.get_provider_config(p)
            if not info and not db_cfg:
                continue
            if not info and db_cfg:
                info = {
                    "id": db_cfg["id"],
                    "name": db_cfg["name"],
                    "protocol": db_cfg["protocol"],
                    "base_url": db_cfg["base_url"],
                    "default_model": db_cfg["active_model"],
                    "models": []
                }

            key = self._pick_key(self._provider_keys(db_cfg or {"id": p, "protocol": info.get("protocol")}))
            fetched_models = []
            try:
                if p == "gemini":
                    # Запрос моделей Gemini через SDK
                    if key and genai:
                        try:
                            models = self._gemini_client(key).models.list()
                            for m in models:
                                name = m.name.replace("models/", "").strip()
                                if any(k in name.lower() for k in ["flash", "pro", "gemma"]) and not any(k in name.lower() for k in ["tts", "audio", "image", "embedding", "veo", "robotics", "banana"]):
                                    desc = getattr(m, "description", "") or "Google Gemini multimodal model"
                                    ctx = getattr(m, "input_token_limit", 1000000) or 1000000
                                    is_def = (name == info.get("default_model"))
                                    label = f"{name} (Flash, быстрая)" if "flash" in name.lower() else f"{name} (Pro)"
                                    fetched_models.append({
                                        "id": name,
                                        "name": label,
                                        "description": desc,
                                        "context_window": ctx,
                                        "is_free": True,
                                        "is_default": is_def
                                    })
                        except Exception as e:
                            logger.warning(f"Ошибка получения моделей Gemini через SDK: {e}")

                elif p == "mistral":
                    # Запрос к Mistral API /v1/models
                    if key:
                        try:
                            resp = requests.get(f"{info['base_url']}/models", headers={"Authorization": f"Bearer {key}"}, timeout=10)
                            if resp.status_code == 200:
                                data = resp.json().get("data", [])
                                for m in data:
                                    m_id = m.get("id", "")
                                    if not any(bad in m_id.lower() for bad in ["embed", "moderation", "tts", "ocr"]):
                                        is_free = "nemo" in m_id.lower() or "8b" in m_id.lower() or "3b" in m_id.lower()
                                        is_def = (m_id == info.get("default_model"))
                                        label = m_id
                                        if is_free: label += " (Бесплатная)"
                                        fetched_models.append({
                                            "id": m_id,
                                            "name": label,
                                            "description": m.get("description", "Mistral AI foundation model"),
                                            "context_window": m.get("max_context_length", 128000),
                                            "is_free": is_free,
                                            "is_default": is_def
                                        })
                        except Exception as e:
                            logger.warning(f"Ошибка запроса моделей Mistral: {e}")

                elif p == "groq":
                    # Запрос к Groq API /v1/models
                    if key:
                        try:
                            resp = requests.get(f"{info['base_url']}/models", headers={"Authorization": f"Bearer {key}"}, timeout=10)
                            if resp.status_code == 200:
                                data = resp.json().get("data", [])
                                for m in data:
                                    m_id = m.get("id", "")
                                    if not any(bad in m_id.lower() for bad in ["whisper", "guard", "audio", "embed", "orpheus", "tts"]):
                                        is_def = (m_id == info.get("default_model"))
                                        ctx = m.get("context_window", 128000) or 128000
                                        fetched_models.append({
                                            "id": m_id,
                                            "name": m_id + (" (Рекомендуемая)" if is_def else ""),
                                            "description": f"Groq LPU инференс. Контекст: {ctx} токенов.",
                                            "context_window": ctx,
                                            "is_free": True,
                                            "is_default": is_def
                                        })
                        except Exception as e:
                            logger.warning(f"Ошибка запроса моделей Groq: {e}")

                elif p == "openrouter":
                    # Запрос к OpenRouter API
                    headers = {"Authorization": f"Bearer {key}"} if key else {}
                    try:
                        resp = requests.get(f"{info['base_url']}/models", headers=headers, timeout=15)
                        if resp.status_code == 200:
                            data = resp.json().get("data", [])
                            has_free_router = False
                            for m in data:
                                m_id = m.get("id", "")
                                if database.is_dead_model("openrouter", m_id):
                                    continue
                                pricing = m.get("pricing", {}) or {}
                                prompt_price = str(pricing.get("prompt", "")).strip()
                                is_free = m_id == "openrouter/free" or m_id.endswith(":free") or m_id.endswith("/free") or prompt_price in ("0", "0.0", "0.000000", "0.00")
                                if is_free or any(pop in m_id.lower() for pop in ["nemotron", "gemma", "minimax", "qwen", "liquid", "cohere", "llama-3"]):
                                    is_def = (m_id == "openrouter/free")
                                    if is_def:
                                        has_free_router = True
                                    ctx = m.get("context_length", 128000) or 128000
                                    fetched_models.append({
                                        "id": m_id,
                                        "name": m.get("name") or m_id,
                                        "description": (m.get("description", "") or "OpenRouter model")[:180],
                                        "context_window": ctx,
                                        "is_free": is_free,
                                        "is_default": is_def
                                    })
                            if not has_free_router:
                                fetched_models.insert(0, {
                                    "id": "openrouter/free",
                                    "name": "Free Models Router (Авто-выбор)",
                                    "description": "Автоматическая маршрутизация к доступным бесплатным моделям",
                                    "context_window": 200000,
                                    "is_free": True,
                                    "is_default": True
                                })
                    except Exception as e:
                        logger.warning(f"Ошибка запроса моделей OpenRouter: {e}")

                elif info.get("protocol") == "gigachat":
                    if key:
                        try:
                            token = self._gigachat_token(key)
                            resp = requests.get(f"{info['base_url']}/models", headers={"Authorization": f"Bearer {token}"},
                                                timeout=10, verify=GIGACHAT_CA_BUNDLE)
                            if resp.status_code == 200:
                                for m in resp.json().get("data", []):
                                    m_id = m.get("id", "")
                                    if not m_id or "embed" in m_id.lower():
                                        continue
                                    is_def = (m_id == info.get("default_model"))
                                    fetched_models.append({
                                        "id": m_id,
                                        "name": m_id + (" (Рекомендуемая)" if is_def else ""),
                                        "description": "Модель GigaChat (Сбер)",
                                        "context_window": 131072,
                                        "is_free": True,
                                        "is_default": is_def
                                    })
                        except Exception as e:
                            logger.warning(f"Ошибка запроса моделей GigaChat: {e}")

                elif p in ("cerebras", "custom") or info.get("protocol") == "openai":
                    base = (db_cfg or {}).get("base_url") or info.get("base_url", "")
                    headers = {"Authorization": f"Bearer {key}"} if key else {}
                    try:
                        resp = requests.get(f"{base.rstrip('/')}/models", headers=headers, timeout=10)
                        if resp.status_code == 200:
                            data = resp.json()
                            model_list = data.get("data", []) if isinstance(data, dict) else []
                            if not model_list and isinstance(data, dict) and "models" in data:
                                model_list = data["models"]
                            for m in model_list:
                                m_id = m.get("id") or m.get("name") or str(m)
                                is_def = (m_id == info.get("default_model"))
                                fetched_models.append({
                                    "id": m_id,
                                    "name": m_id,
                                    "description": f"{info['name']} model",
                                    "context_window": 128000,
                                    "is_free": True,
                                    "is_default": is_def
                                })
                    except Exception as e:
                        logger.warning(f"Ошибка запроса моделей для {p}: {e}")

            except Exception as e:
                logger.error(f"Не удалось синхронизировать модели для {p}: {e}")

            # Если API не вернул данные, сохраняем стандартные зашитые модели
            if fetched_models:
                # Модели, которых провайдер больше не отдаёт, убираем из каталога — иначе их можно выбрать и получить 404
                database.prune_provider_models(p, [m.get("id") or m.get("model_id") for m in fetched_models])
            else:
                fetched_models = info.get("models", [])

            database.save_provider_models(p, fetched_models)
            all_synced.extend(fetched_models)

        return all_synced

    @staticmethod
    def get_model_catalog(provider: Optional[str] = None, free_only: bool = False) -> List[Dict[str, Any]]:
        """Каталог моделей настроенных провайдеров. Провайдеры, у которых в каталоге ещё нет моделей
        (не синхронизировались), получают встроенные пресеты — иначе после синхронизации одного провайдера
        остальные пропадали из каталога. Шаблон "custom" и удалённые провайдеры в каталог не попадают."""
        known = {c["id"] for c in database.get_all_providers_config()}
        present = {m["provider"] for m in database.get_provider_models(None)}
        for p in known - present:
            database.save_provider_models(p, UNIFIED_PROVIDERS.get(p, {}).get("models", []))
        return [m for m in database.get_provider_models(provider, is_free_only=free_only) if m["provider"] in known]

    @staticmethod
    def _extract_candidate_meta(resume_text: str = "", resumes: List[Dict[str, Any]] = None, user_saved_answers: List[Dict[str, Any]] = None) -> Dict[str, str]:
        """Извлекает имя (first_name, full_name) и пол кандидата из резюме или ответов профиля."""
        from unittest.mock import MagicMock
        first_name = ""
        full_name = ""
        gender = ""

        # 1. Из структурированного списка резюме
        if resumes and isinstance(resumes, list):
            for r in resumes:
                if isinstance(r, dict):
                    f = r.get("first_name")
                    if f and not isinstance(f, MagicMock):
                        first_name = str(f).strip()
                    l = r.get("last_name")
                    if l and not isinstance(l, MagicMock):
                        full_name = f"{first_name} {str(l).strip()}".strip()
                    g = r.get("gender")
                    if g and not isinstance(g, MagicMock):
                        gender = str(g).strip()
                    if first_name or gender:
                        break

        # 2. Из текста резюме (по меткам ФИО: и Пол:)
        if resume_text and (not first_name or not gender):
            match_fio = re.search(r'ФИО:\s*([^\n]+)', resume_text)
            if match_fio and not first_name:
                fio = match_fio.group(1).strip()
                full_name = fio
                parts = fio.split()
                if parts:
                    first_name = parts[0]

            match_gender = re.search(r'Пол:\s*(Мужской|Женский|Мужчина|Женщина)', resume_text, re.IGNORECASE)
            if match_gender and not gender:
                g_raw = match_gender.group(1).lower()
                gender = "Женский" if "жен" in g_raw else "Мужской"

        # 3. Из ответов профиля (user_saved_answers или БД)
        if not first_name or not gender:
            answers = user_saved_answers
            if answers is None:
                try:
                    answers = database.get_user_profile_answers()
                except Exception:
                    answers = []
            if answers:
                for item in answers:
                    k = (item.get("key") or "").lower()
                    ans = str(item.get("answer") or "").strip()
                    if k in ("candidate_name", "first_name", "name") and ans and not first_name:
                        first_name = ans.split()[0]
                        full_name = ans
                    elif k in ("candidate_gender", "gender", "пол") and ans and not gender:
                        gender = "Женский" if "жен" in ans.lower() else "Мужской"

        return {
            "first_name": first_name,
            "full_name": full_name or first_name,
            "gender": gender
        }

    def _build_prompt(self, resume_text: str, vacancy: Dict[str, Any], match_threshold: int, resumes: List[Dict[str, Any]] = None) -> str:
        """Формирует промпт для анализа вакансии на основе системного шаблона из БД."""
        template = database.get_system_setting("system_prompt") or database.DEFAULT_SYSTEM_PROMPT
        skills_raw = vacancy.get('skills', [])
        skills_str = ', '.join(skills_raw) if isinstance(skills_raw, list) else str(skills_raw or '')
        
        final_resume_text = str(resume_text or "")
        multi_resume_instructions = ""
        
        if resumes and len(resumes) > 1:
            res_blocks = []
            for idx, r in enumerate(resumes, 1):
                r_id = r.get("id", f"resume_{idx}")
                r_title = r.get("title", f"Резюме {idx}")
                r_text = r.get("text", "")
                res_blocks.append(f"=== [РЕЗЮМЕ #{idx}] ID: {r_id} | Должность: {r_title} ===\n{r_text}\n")
            
            final_resume_text = "\n".join(res_blocks)
            multi_resume_instructions = (
                "\n\nВНИМАНИЕ (КАНДИДАТ ИМЕЕТ НЕСКОЛЬКО РЕЗЮМЕ):\n"
                "1. Сравните требования вакансии со ВСЕМИ представленными выше резюме кандидата.\n"
                "2. Выберите ТОЛЬКО ТО резюме, которое РЕАЛЬНО соответствует технологическому стеку и специализации вакансии.\n"
                "3. КРИТИЧЕСКОЕ ПРАВИЛО: Если НИ ОДНО резюме кандидата НЕ соответствует ключевому стеку вакансии "
                "(например, вакансия требует C/C++, Linux Kernel, Embedded, Oracle PL/SQL, 1С, биоинформатику NGS, геймдев/видеодизайн, преподавание, "
                "а в резюме только Python Backend / Data Engineering / LLM / ML):\n"
                "   - НЕ ПЫТАЙТЕСЬ искусственно привязать неподходящее резюме!\n"
                "   - Обязательно укажите: stack_score: 0-5, match_score < 40, is_match: false, cover_letter: \"\"\n"
                "   - В reasoning напишите: 'Ни одно резюме не содержит требуемого стека'\n"
                "4. Если подходящее резюме найдено, укажите его точный ID в поле `selected_resume_id` и должность в `selected_resume_title`.\n"
                "5. Рассчитайте `match_score` (0-100) и `is_match` строго на основе выбранного резюме.\n"
                "6. Составьте `cover_letter`, опираясь ТОЛЬКО на факты, опыт и стек из выбранного резюме. Категорически запрещено выдумывать опыт, которого нет в резюме.\n"
                "7. В `reasoning` укажите, почему выбрано именно это резюме и как оно подходит."
            )
        elif resumes and len(resumes) == 1:
            if resumes[0].get("text"):
                final_resume_text = resumes[0].get("text")

        meta = self._extract_candidate_meta(final_resume_text, resumes)
        candidate_name = meta.get("first_name") or ""

        prompt = template
        if candidate_name:
            prompt = prompt.replace("{candidate_name}", candidate_name)
        else:
            # Если имя неизвестно, заменяем связку ", {candidate_name}" на пустую строку, чтобы осталось просто "С уважением"
            prompt = prompt.replace(", {candidate_name}", "").replace("{candidate_name}", "")

        replacements = {
            "{resume_text}": final_resume_text,
            "{resume}": final_resume_text,
            "{vacancy_title}": str(vacancy.get('title', '')),
            "{title}": str(vacancy.get('title', '')),
            "{company}": str(vacancy.get('company', '')),
            "{salary}": str(vacancy.get('salary', 'Не указана') or 'Не указана'),
            "{skills}": skills_str,
            "{description}": str(vacancy.get('description', '')),
            "{experience_required}": str(vacancy.get('experience', 'Не указан') or 'Не указан'),
            "{experience}": str(vacancy.get('experience', 'Не указан') or 'Не указан'),
            "{employment}": str(vacancy.get('employment', 'Не указана') or 'Не указана'),
            "{schedule}": str(vacancy.get('schedule', 'Не указан') or 'Не указан'),
            "{location}": str(vacancy.get('location', 'Не указана') or 'Не указана'),
            "{threshold}": str(match_threshold),
            "{match_threshold}": str(match_threshold)
        }
        for tag, val in replacements.items():
            prompt = prompt.replace(tag, val)
            
        if multi_resume_instructions:
            prompt += multi_resume_instructions
            
        return prompt

    @staticmethod
    def _classify_error(text: str, status_code: Optional[int] = None) -> str:
        """Вид сбоя по HTTP-коду ответа, а для ошибок SDK без кода — по тексту исключения.
        "model" — модель недоступна (убрана провайдером или платная): ключ при этом исправен."""
        low = text.lower()
        model_missing = "model_not_found" in low or "does not exist" in low or "no endpoints found" in low or (
            "not found" in low and "model" in low)
        if status_code is not None:
            if status_code == 429:
                return "rate_limit"
            if status_code in (401, 403):
                return "auth"
            if status_code in (402, 404) or (status_code == 400 and model_missing):
                return "model"
            return "unavailable" if status_code >= 500 else "error"
        if model_missing or "NOT_FOUND" in text:
            return "model"
        if "429" in text or "RESOURCE_EXHAUSTED" in text or "quota" in low or "rate limit" in low:
            return "rate_limit"
        if any(m in text for m in ("401", "403", "UNAUTHENTICATED", "PERMISSION_DENIED", "API_KEY_INVALID", "API key not valid")):
            return "auth"
        if "503" in text or "UNAVAILABLE" in text or "INTERNAL" in text or "high demand" in low or "overloaded" in low:
            return "unavailable"
        return "error"

    @classmethod
    def _key_error(cls, text: str, status_code: Optional[int] = None, retry_after_header: Any = None) -> KeyCallError:
        kind = cls._classify_error(text, status_code)
        retry_after = None
        if kind == "rate_limit":
            retry_after = cls._parse_retry_delay(text)
            if retry_after is None and isinstance(retry_after_header, (str, int, float)):
                try:
                    retry_after = float(retry_after_header)
                except ValueError:
                    retry_after = None
        return KeyCallError(kind, text, retry_after)

    def _gemini_client(self, key: str) -> Any:
        client = self._gemini_clients.get(key)
        if client is None:
            if not genai:
                raise KeyCallError("error", "Пакет google-genai не установлен")
            try:
                client = genai.Client(api_key=key)
            except Exception as e:
                raise KeyCallError("auth", f"Не удалось создать клиент Gemini: {e}")
            self._gemini_clients[key] = client
        return client

    def _gemini_request(self, key: str, model: str, prompt: str, schema: Any = None, temperature: Optional[float] = None) -> str:
        client = self._gemini_client(key)
        config_kwargs: Dict[str, Any] = {}
        if schema is not None:
            config_kwargs.update(response_mime_type="application/json", response_schema=schema)
        if temperature is not None:
            config_kwargs["temperature"] = temperature
        config = types.GenerateContentConfig(**config_kwargs) if config_kwargs else None
        try:
            response = client.models.generate_content(model=model, contents=prompt, config=config)
        except Exception as e:
            code = getattr(e, "code", None)
            raise self._key_error(str(e), code if isinstance(code, int) else None)
        return response.text or ""

    @classmethod
    def _gigachat_token(cls, auth_key: str, force: bool = False) -> str:
        """Access token GigaChat: кешируется и запрашивается заново за минуту до истечения."""
        cached = cls._gigachat_tokens.get(auth_key)
        if cached and not force and cached[1] - time.time() > cls.GIGACHAT_TOKEN_MARGIN_SEC:
            return cached[0]
        headers = {"Authorization": f"Basic {auth_key.removeprefix('Basic ').strip()}", "RqUID": str(uuid.uuid4()),
                   "Accept": "application/json", "Content-Type": "application/x-www-form-urlencoded"}
        try:
            resp = requests.post(GIGACHAT_OAUTH_URL, headers=headers, data={"scope": GIGACHAT_SCOPE}, timeout=15,
                                 verify=GIGACHAT_CA_BUNDLE)
        except requests.RequestException as e:
            raise KeyCallError("network", f"GigaChat OAuth: {e}")
        if resp.status_code in (400, 401, 403):
            # OAuth отвечает 400 и на ключ, который не удалось декодировать (например, вставлен Access token)
            raise KeyCallError("auth", f"GigaChat OAuth отклонил Authorization key (нужен именно он, не Access token): "
                                       f"{resp.text or ''}")
        if resp.status_code != 200:
            raise cls._key_error(f"GigaChat OAuth: {resp.text or ''}", resp.status_code)
        try:
            data = resp.json()
            token = data["access_token"]
            expires_at = float(data.get("expires_at") or 0) / 1000 or time.time() + 1800
        except (ValueError, KeyError, TypeError):
            raise KeyCallError("error", f"Некорректный ответ GigaChat OAuth: {str(resp.text or '')[:200]}")
        cls._gigachat_tokens[auth_key] = (token, expires_at)
        return token

    @staticmethod
    def _function_schema(schema: Any) -> Dict[str, Any]:
        """JSON-схема pydantic-модели без $ref и title: так её принимает function calling GigaChat."""
        raw = schema.model_json_schema()
        defs = raw.pop("$defs", {})

        def walk(x):
            if isinstance(x, dict):
                if "$ref" in x:
                    return walk(dict(defs[x["$ref"].rsplit("/", 1)[-1]]))
                return {k: walk(v) for k, v in x.items() if k != "title"}
            return [walk(v) for v in x] if isinstance(x, list) else x
        return walk(raw)

    def _gigachat_request(self, base_url: str, key: str, model: str, messages: List[Dict[str, str]],
                          temperature: Optional[float] = None, max_tokens: Optional[int] = None, schema: Any = None) -> str:
        """Запрос к GigaChat по Authorization key. response_format GigaChat не поддерживает — структурированный
        ответ берётся через обязательный вызов функции, параметры которой и есть схема ответа."""
        extra = {"functions": [{"name": "submit_result", "description": "Вернуть результат задачи",
                                "parameters": self._function_schema(schema)}],
                 "function_call": {"name": "submit_result"}} if schema is not None else None
        with self._gigachat_lock:
            try:
                return self._chat_request(base_url, self._gigachat_token(key), model, messages, temperature, max_tokens,
                                          json_mode=False, verify=GIGACHAT_CA_BUNDLE, extra=extra)
            except KeyCallError as e:
                if e.kind != "auth":
                    raise
                # Токен мог стать недействительным раньше срока — получаем новый и повторяем один раз
                return self._chat_request(base_url, self._gigachat_token(key, force=True), model, messages, temperature,
                                          max_tokens, json_mode=False, verify=GIGACHAT_CA_BUNDLE, extra=extra)

    def _chat_request(self, base_url: str, key: str, model: str, messages: List[Dict[str, str]],
                      temperature: Optional[float] = None, max_tokens: Optional[int] = None, json_mode: bool = True,
                      verify: Any = True, extra: Optional[Dict[str, Any]] = None) -> str:
        """Запрос к /chat/completions (Mistral, OpenAI-совместимые API и GigaChat)."""
        url = f"{base_url.rstrip('/')}/chat/completions"
        headers = {"Authorization": f"Bearer {key}", "Content-Type": "application/json"}
        if "openrouter.ai" in url:
            headers.update(OPENROUTER_HEADERS)
        payload: Dict[str, Any] = {"model": model, "messages": messages}
        if json_mode:
            payload["response_format"] = {"type": "json_object"}
        payload.update(extra or {})
        if temperature is not None:
            payload["temperature"] = temperature
        if max_tokens:
            payload["max_tokens"] = max_tokens
        try:
            resp = requests.post(url, headers=headers, json=payload, timeout=self.REQUEST_TIMEOUT_SEC, verify=verify)
        except requests.RequestException as e:
            raise KeyCallError("network", str(e))
        if resp.status_code != 200:
            raise self._key_error(str(resp.text or ""), resp.status_code, (resp.headers or {}).get("retry-after"))
        try:
            message = resp.json()["choices"][0]["message"]
        except (ValueError, KeyError, IndexError, TypeError):
            raise KeyCallError("error", f"Некорректный ответ API: {str(resp.text or '')[:200]}")
        call = message.get("function_call") or {}
        if call.get("arguments") is not None:  # структурированный ответ через вызов функции (GigaChat)
            args = call["arguments"]
            return args if isinstance(args, str) else json.dumps(args, ensure_ascii=False)
        return message.get("content") or message.get("reasoning") or ""

    def _send(self, cfg: Dict[str, Any], key: str, model: str, prompt: str, task: Optional[LLMTask] = None,
              max_tokens: Optional[int] = None, retry: bool = True) -> str:
        """Один запрос к провайдеру с ключом. task=None — проверочный запрос без схемы ответа.

        При перегрузке (5xx/503) запрос повторяется на том же ключе: она обычно кратковременна,
        а без повтора при одном ключе запрос сразу уходил на резервного провайдера."""
        temperature = cfg.get("temperature", 0.2) if task else None
        if cfg.get("protocol") == "gemini":
            def call():
                return self._gemini_request(key, model, prompt, task.schema if task else None, temperature)
        else:
            base_url = cfg.get("base_url") or UNIFIED_PROVIDERS.get(cfg.get("id"), {}).get("base_url")
            if not base_url:
                raise KeyCallError("error", f"У провайдера {cfg.get('name', cfg.get('id'))} не задан base_url")
            messages = ([{"role": "system", "content": task.system_prompt}] if task else []) + [{"role": "user", "content": prompt}]

            def call():
                if cfg.get("protocol") == "gigachat":
                    return self._gigachat_request(base_url, key, model, messages, temperature, max_tokens,
                                                  task.schema if task else None)
                return self._chat_request(base_url, key, model, messages, temperature, max_tokens, json_mode=task is not None)

        attempts = self.OVERLOAD_RETRIES + 1 if retry else 1
        for attempt in range(attempts):
            try:
                return call()
            except KeyCallError as e:
                if e.kind != "unavailable" or attempt + 1 >= attempts:
                    raise
                delay = self.OVERLOAD_BACKOFF_SEC * (attempt + 1)
                logger.warning(f"Сервер {cfg.get('name', cfg.get('id'))} перегружен на ключе {self._key_tag(key)}. "
                               f"Повтор {attempt + 1}/{self.OVERLOAD_RETRIES} через {delay:.0f} сек...")
                time.sleep(delay)

    @staticmethod
    def _resolve_model(cfg: Dict[str, Any]) -> str:
        model = (cfg.get("active_model") or UNIFIED_PROVIDERS.get(cfg.get("id"), {}).get("default_model")
                 or PROTOCOL_DEFAULT_MODELS.get(cfg.get("protocol"), ""))
        if database.is_dead_model(cfg.get("id"), model):
            model = UNIFIED_PROVIDERS.get(cfg.get("id"), {}).get("default_model") or model
        return model

    def _complete(self, cfg: Dict[str, Any], model: str, prompt: str, task: LLMTask) -> str:
        """Выполняет запрос к провайдеру, перебирая его ключи начиная с последнего сработавшего.

        Ключи под действующим лимитом и невалидные пропускаются без запроса. 429 и невалидность
        запоминаются в статусе ключа, временные сбои (5xx, сеть) — нет."""
        pid = cfg["id"]
        name = cfg.get("name", pid)
        keys = [k for k in cfg.get("api_keys") or [] if k]
        if not keys:
            raise QuotaExceededError(f"Ключи {name} не настроены.")

        start = LLMAnalyzer._key_cursor.get(pid, 0) % len(keys)
        last_reason = ""
        sent = False
        for i in range(len(keys)):
            idx = (start + i) % len(keys)
            key = keys[idx]
            if not self._key_selectable(self._key_statuses.get(key)):
                continue
            sent = True
            tag = self._key_tag(key)
            logger.info(f"Запрос к {name} [{model}, ключ {tag}, temp={cfg.get('temperature', 0.2)}]: {task.label}...")
            t0 = time.time()
            try:
                text = self._send(cfg, key, model, prompt, task)
            except KeyCallError as e:
                if e.kind == "rate_limit":
                    self.record_key_status(key, "error", reason="rate_limit_or_quota", detail=e.detail[:500], provider_id=pid,
                                           retry_after=e.retry_after)
                    quota = re.search(r"quotaId'?\"?:\s*'?\"?([\w-]+)", e.detail)
                    logger.warning(f"Исчерпан лимит квоты {name} на ключе {tag} (429{', ' + quota.group(1) if quota else ''}), "
                                   f"ключ отложен{self._retry_hint(pid)}. Переключаемся на следующий...")
                    last_reason = "исчерпана квота (429)"
                elif e.kind == "auth":
                    self.record_key_status(key, "error", reason="invalid_api_key", detail=e.detail[:500], provider_id=pid)
                    logger.warning(f"Невалидный ключ {name} {tag}. Переключаемся...")
                    last_reason = "невалидный ключ"
                elif e.kind == "unavailable":
                    logger.warning(f"{name} недоступен на ключе {tag} и после повторов. Пробуем следующий ключ...")
                    last_reason = "перегрузка сервера (503)"
                elif e.kind == "network":
                    logger.warning(f"Сетевая ошибка {name} на ключе {tag}: {e.detail[:200]}")
                    last_reason = f"сетевая ошибка ({e.detail[:120]})"
                elif e.kind == "model":
                    # Модель недоступна для всех ключей — перебирать их бессмысленно
                    raise QuotaExceededError(self.model_unavailable_message(name, model))
                else:
                    # Некорректный запрос — другие ключи не помогут
                    raise QuotaExceededError(f"{name}: ошибка запроса: {e.detail[:300]}")
                continue
            LLMAnalyzer._key_cursor[pid] = idx
            self.record_key_status(key, "ok", provider_id=pid, latency_ms=max(1, int((time.time() - t0) * 1000)))
            return text

        if not sent:
            if any(self.key_state(self._key_statuses.get(k))[0] == "rate_limited" for k in keys):
                raise QuotaExceededError(f"Все ключи {name} под лимитом квоты{self._retry_hint(pid)} — запрос не отправлялся.")
            raise QuotaExceededError(f"Все ключи {name} невалидны — запрос не отправлялся.")
        raise QuotaExceededError(f"{name} недоступен: {last_reason}.")

    def _run_task(self, task: LLMTask, prompt: str, parse: Callable[[str], Any]) -> Optional[Tuple[Any, Dict[str, Any], str]]:
        """Выполняет задачу на провайдерах по порядку (основной, затем резервные).

        Возвращает (результат, конфиг провайдера, модель); None — если ни один провайдер не настроен.
        Если все провайдеры отказали — QuotaExceededError."""
        providers = self._get_execution_providers()
        if not providers:
            return None
        last_error: Optional[Exception] = None
        for cfg in providers:
            model = self._resolve_model(cfg)
            try:
                return parse(self._complete(cfg, model, prompt, task)), cfg, model
            except Exception as e:
                last_error = e
                logger.warning(f"Провайдер {cfg.get('name', cfg['id'])} не выполнил задачу «{task.label}» ({e}). Переходим к следующему провайдеру...")
        raise QuotaExceededError(f"Все настроенные LLM провайдеры исчерпали квоты или недоступны: {last_error}")

    @staticmethod
    def model_unavailable_message(provider_name: str, model: str) -> str:
        return (f"Модель «{model}» недоступна у {provider_name}: провайдер её убрал или она платная. "
                f"Выберите другую модель в настройках провайдера.")

    def probe_key(self, cfg: Dict[str, Any], key: str, model: Optional[str] = None,
                  record: bool = True) -> Tuple[str, str, str, int]:
        """Проверяет ключ коротким запросом: (status, reason, detail, latency_ms). Настройки не меняет.

        model — модель, выбранная в окне провайдера (может быть ещё не сохранена).
        record=False — не записывать статус ключа (проверялась несохранённая конфигурация)."""
        pid = cfg["id"]
        model = model or self._resolve_model(cfg)
        status, reason, detail, retry_after = "ok", "", "", None
        t0 = time.time()
        try:
            self._send(cfg, key, model, "Hi", max_tokens=5, retry=False)
        except KeyCallError as e:
            status = "error"
            reason = {"rate_limit": "rate_limit_or_quota", "auth": "invalid_api_key", "network": "network_error",
                      "model": "model_not_found"}.get(e.kind, "api_error")
            detail = (self.model_unavailable_message(cfg.get("name", pid), model) if e.kind == "model" else e.detail)[:300]
            retry_after = e.retry_after
        latency_ms = max(1, int((time.time() - t0) * 1000))
        if record:
            self.record_key_status(key, status, reason=reason, detail=detail, provider_id=pid, latency_ms=latency_ms,
                                   retry_after=retry_after)
        return status, reason, detail, latency_ms

    def _get_execution_providers(self, fallback_enabled: bool = None) -> List[Dict[str, Any]]:
        """Провайдеры с ключами в порядке использования (первый — основной). Без fallback — только первый из них."""
        if fallback_enabled is None:
            fb_str = database.get_system_setting("fallback_enabled", "true")
            fallback_enabled = fb_str.lower() in ("true", "1", "yes") if fb_str else True

        configs = {c["id"]: c for c in database.get_all_providers_config()}
        ordered = []
        for pid in database.get_provider_order():
            c = configs.get(pid)
            if not c or not c.get("is_enabled", True):
                continue
            c["api_keys"] = self._provider_keys(c)
            if c["api_keys"]:
                ordered.append(c)
        return ordered if fallback_enabled else ordered[:1]

    def analyze_vacancy(self, resume_text: Any = "", vacancy: Dict[str, Any] = None, threshold: int = None, resumes: List[Dict[str, Any]] = None) -> VacancyAnalysis:
        """
        Анализирует вакансию на соответствие резюме (или списку резюме кандидата).
        Учитывает индивидуальные настройки модели и температуры каждого настроенного провайдера.
        Если передан список resumes, LLM выбирает наиболее подходящее резюме.
        """
        if isinstance(resume_text, list):
            resumes = resume_text
            resume_text = ""

        actual_resumes = resumes if (resumes and isinstance(resumes, list)) else []
        match_threshold = threshold if threshold is not None else Config.MATCH_THRESHOLD
        prompt = self._build_prompt(resume_text, vacancy, match_threshold, resumes=actual_resumes)

        outcome = self._run_task(ANALYSIS_TASK, prompt, _parse_analysis)
        if outcome is None:
            logger.warning("API-ключи LLM не настроены. Использование эвристического mock-анализа.")
            return self._mock_analysis(vacancy, match_threshold, resumes=actual_resumes)

        result, prov_cfg, model = outcome
        result.analyzed_by_provider = prov_cfg.get("name", prov_cfg["id"])
        result.analyzed_by_model = model
        logger.info(f"Анализ {result.analyzed_by_provider} завершен для вакансии '{vacancy.get('title')}' ({vacancy.get('company')}). "
                    f"Совпадение: {result.match_score}%, Подходит: {result.is_match}, "
                    f"Резюме: {result.selected_resume_title or result.selected_resume_id or 'По умолчанию'}")


        # Сбрасываем блокировку по локации/офису (политика пользователя: по локации только штраф по баллам, но не блокировать)
        if result.has_hard_blocker and result.blocker_reason:
            b_low = result.blocker_reason.lower()
            if any(w in b_low for w in ("локаци", "город", "офис", "удаленк", "релокац", "переезд", "москв", "петербург", "спб")):
                logger.info(f"Сброшен hard blocker по локации ('{result.blocker_reason}'): разрешен отклик для дальнейшего обсуждения.")
                result.has_hard_blocker = False
                result.blocker_reason = None

        # Строгий пересчет итогового балла и флага is_match
        result.calculate_total_score()
        if result.has_hard_blocker:
            result.is_match = False
        else:
            result.is_match = (result.match_score >= match_threshold)

        # Программный предохранитель: если стек не подходит (< 15 из 30), отклик запрещен
        if result.scores and result.scores.stack_score < 15:
            logger.info(f"Программный фильтр: stack_score={result.scores.stack_score} < 15 — стек не подходит, отклик отклонен.")
            result.is_match = False

        if not result.is_match:
            result.cover_letter = ""

        # Постобработка: автодополнение selected_resume_id и selected_resume_title
        if actual_resumes:
            if len(actual_resumes) == 1:
                result.selected_resume_id = actual_resumes[0].get("id")
                result.selected_resume_title = actual_resumes[0].get("title")
            else:
                found = False
                if result.selected_resume_id:
                    for r in actual_resumes:
                        if str(r.get("id")).lower() == str(result.selected_resume_id).lower():
                            result.selected_resume_id = r.get("id")
                            result.selected_resume_title = r.get("title")
                            found = True
                            break
                if not found and result.selected_resume_title:
                    for r in actual_resumes:
                        r_title = r.get("title", "")
                        if r_title and (r_title.lower() in result.selected_resume_title.lower() or result.selected_resume_title.lower() in r_title.lower()):
                            result.selected_resume_id = r.get("id")
                            result.selected_resume_title = r.get("title")
                            found = True
                            break
                if not found and actual_resumes:
                    result.selected_resume_id = actual_resumes[0].get("id")
                    result.selected_resume_title = actual_resumes[0].get("title")

        # Применение постфикса сопроводительного письма (если настроен)
        postfix = database.get_system_setting("cover_letter_postfix") or ""
        if postfix and postfix.strip() and result.is_match and result.cover_letter:
            clean_letter = result.cover_letter.strip()
            clean_postfix = postfix.strip()
            if not clean_letter.endswith(clean_postfix):
                result.cover_letter = f"{clean_letter}\n\n{clean_postfix}"

        return result

    def _mock_analysis(self, vacancy: Dict[str, Any], match_threshold: int, resumes: List[Dict[str, Any]] = None) -> VacancyAnalysis:
        """Временный заглушечный анализатор для работы без API ключа."""
        title_lower = vacancy.get('title', '').lower()
        desc_lower = vacancy.get('description', '').lower()
        skills = [s.lower() for s in vacancy.get('skills', [])]

        has_python = 'python' in title_lower or 'python' in desc_lower or 'python' in skills
        has_ai = any(x in title_lower or x in desc_lower or x in skills for x in ['ai', 'llm', 'rag', 'agent', 'nlp'])

        stack_score = 0
        if has_python: stack_score += 20
        if has_ai: stack_score += 10

        exp_score = 15 if (has_python or has_ai) else 5
        grade_score = 15
        domain_score = 12 if has_ai else 8
        format_score = 10

        scores = EvaluationScores(
            stack_score=stack_score,
            experience_score=exp_score,
            grade_score=grade_score,
            domain_score=domain_score,
            format_score=format_score
        )
        total_score = scores.total
        is_match = total_score >= match_threshold

        selected_id = None
        selected_title = None
        if resumes and len(resumes) > 0:
            target_text = f"{vacancy.get('title', '')} {' '.join(vacancy.get('skills', []))}".lower()
            best_res = resumes[0]
            best_score = -1
            for r in resumes:
                r_title = (r.get("title") or "").lower()
                score = sum(1 for word in re.findall(r'\w+', r_title) if len(word) > 2 and word in target_text)
                if score > best_score:
                    best_score = score
                    best_res = r
            selected_id = best_res.get("id")
            selected_title = best_res.get("title")

        reasoning = (
            f"[MOCK] Детальный разбор: Стек Python={has_python} (+{stack_score}/30), "
            f"AI/LLM={has_ai} (домен +{domain_score}/15). Релевантный опыт: {exp_score}/25, "
            f"Грейд: {grade_score}/20, Формат: {format_score}/10. Итоговый балл: {total_score}%."
        )

        cover_letter = ""
        if is_match:
            candidate_meta = self._extract_candidate_meta(resume_text=None, resumes=resumes)
            cand_name = candidate_meta.get("first_name") or "Кандидат"
            cand_gender = candidate_meta.get("gender")
            glad_word = "рада" if cand_gender == "Женский" else "рад"
            cover_letter = (
                f"Здравствуйте!\n\n"
                f"Меня заинтересовала вакансия {vacancy.get('title')} в компании {vacancy.get('company')}.\n"
                f"У меня есть релевантный опыт, который, как мне кажется, будет полезен вашей команде.\n\n"
                f"Буду {glad_word} обсудить подробности на интервью.\n\n"
                f"С уважением,\n{cand_name}"
            )
            postfix = database.get_system_setting("cover_letter_postfix") or ""
            if postfix and postfix.strip():
                clean_letter = cover_letter.strip()
                clean_postfix = postfix.strip()
                if not clean_letter.endswith(clean_postfix):
                    cover_letter = f"{clean_letter}\n\n{clean_postfix}"

        return VacancyAnalysis(
            match_score=total_score,
            is_match=is_match,
            reasoning=reasoning,
            cover_letter=cover_letter,
            selected_resume_id=selected_id,
            selected_resume_title=selected_title,
            analyzed_by_provider="heuristic",
            analyzed_by_model="heuristic"
        )

    def _build_questions_prompt(self, resume_text: str, vacancy: Dict[str, Any], questions: List[Dict[str, Any]], user_saved_answers: List[Dict[str, Any]] = None) -> str:
        """Формирует промпт для генерации ответов на вопросы работодателя."""
        faq_parts = []
        if user_saved_answers:
            for item in user_saved_answers:
                hint = item.get("question_hint") or item.get("key")
                ans = item.get("answer")
                if hint and ans:
                    faq_parts.append(f"- {hint}: {ans}")
        faq_text = "\n".join(faq_parts) if faq_parts else "Не задано"

        questions_formatted = []
        for i, q in enumerate(questions, 1):
            q_id = q.get("id", f"q_{i}")
            q_text = q.get("text", "")
            q_type = q.get("type", "text")
            options = q.get("options", [])
            opt_str = f" (Варианты выбора: {', '.join(options)})" if options else ""
            questions_formatted.append(f"{i}. [ID: {q_id}] [Тип: {q_type}] Вопрос: \"{q_text}\"{opt_str}")
        questions_str = "\n".join(questions_formatted)

        meta = self._extract_candidate_meta(resume_text, None, user_saved_answers)
        gender = meta.get("gender", "").lower()
        if "жен" in gender:
            gender_rule = (
                "1. ПОЛ КАНДИДАТА — ЖЕНСКИЙ: Все глаголы, местоимения и формулировки ответов формулируйте СТРОГО в женском роде "
                "(например: «разрабатывала», «настраивала», «применяла», «готова», «изучала»). КАТЕГОРИЧЕСКИ ЗАПРЕЩЕНО "
                "использовать формы со скобками вроде «(а)» или слэшами («разрабатывал(а)», «готов/а»)."
            )
            exp_gender_note = " строго в женском роде"
        elif "муж" in gender:
            gender_rule = (
                "1. ПОЛ КАНДИДАТА — МУЖСКОЙ: Все глаголы, местоимения и формулировки ответов формулируйте СТРОГО в мужском роде "
                "(например: «разрабатывал», «настраивал», «применял», «готов», «изучал»). КАТЕГОРИЧЕСКИ ЗАПРЕЩЕНО "
                "использовать формы со скобками вроде «(а)» или слэшами («разрабатывал(а)», «готов/а»)."
            )
            exp_gender_note = " строго в мужском роде"
        else:
            gender_rule = (
                "1. СТИЛЬ ОТВЕТОВ: Формулируйте ответы от первого лица в естественном стиле, "
                "категорически избегая скобок вроде «(а)» и слэшей («разрабатывал(а)», «готов/а»)."
            )
            exp_gender_note = ""

        return f"""Вы — профессиональный карьерный ассистент кандидата. Ваша задача — подготовить точные, емкие и выверенные ответы на вопросы работодателя при отклике на вакансию на hh.ru.

РЕЗЮМЕ КАНДИДАТА:
{resume_text}

---
БАЗОВЫЕ ПРЕДПОЧТЕНИЯ И ПРОФИЛЬ КАНДИДАТА (FAQ):
{faq_text}

---
ВАКАНСИЯ:
Название: {vacancy.get('title', '')}
Компания: {vacancy.get('company', '')}
Зарплата: {vacancy.get('salary', 'Не указана')}
Описание:
{vacancy.get('description', '')[:2500]}

---
СПИСОК ВОПРОСОВ РАБОТОДАТЕЛЯ:
{questions_str}

---
ПРАВИЛА И ИНСТРУКЦИИ ДЛЯ ОТВЕТОВ:
{gender_rule}
2. ПРЕЗУМПЦИЯ ОТСУТСТВИЯ ОПЫТА: Если конкретная технология, инструмент, архитектурный паттерн или библиотека (например, Row-Level Security / RLS, Data Lineage, Data Contracts, SDF, Parquet-пайплайны, конкретная БД) ПРЯМО НЕ УКАЗАНЫ в резюме кандидата или в FAQ — КАТЕГОРИЧЕСКИ ЗАПРЕЩЕНО утверждать о наличии коммерческого опыта или применения в проде!
   - В вопросах с вариантами выбора (single_choice / multi_choice): выбирайте вариант об отсутствии опыта («Не использовал», «Слышал в теории, но на практике не применял», «Нет опыта», «Не работал»).
   - В открытых вопросах: честно укажите, что в коммерческих проектах с этой конкретной технологией пока не сталкивались, но готовы быстро освоить.
3. Используйте ТОЛЬКО достоверную информацию из резюме и базовых предпочтений кандидата. Не выдумывайте факты, которых нет.
4. Для вопросов о локации/городе/гражданстве: используйте город и страну из резюме или профиля кандидата.
5. Для вопросов об IT-аккредитации, тестовом задании, формате работы: опирайтесь на базовые предпочтения кандидата. Если в профиле указано «не критична» или «готов выполнить тестовое», формулируйте вежливый и четкий ответ.
6. Для открытых технических/опытных вопросов: кратко (1-3 емких предложения) опишите реальный опыт кандидата с релевантными технологиями{exp_gender_note}.
7. Для вопросов с вариантами выбора (single_choice / multi_choice): выберите наиболее подходящий точный вариант из предложенных.
8. Флаг `requires_user_input`:
   - Установите `requires_user_input = False` (confidence 85-100%), если ответ однозначно следует из резюме, базы ответов кандидата (FAQ) или стандартных правил вежливости.
   - Установите `requires_user_input = True` (confidence < 85%), ТОЛЬКО если вопрос требует индивидуального личного решения кандидата, которого нет ни в резюме, ни в профиле (например: «Готовы ли вы выйти в офис в другом городе с понедельника?», «Какой размер опциона вас интересует?»).
9. Поле `all_confident`:
   - Должно быть `True`, ТОЛЬКО ЕСЛИ по ВСЕМ вопросам confidence >= 85% и `requires_user_input = False` для каждого вопроса. Если хотя бы на один вопрос ИИ не уверен — установите `all_confident = False`.

Верните строго валидный JSON в следующем формате (без лишнего текста вокруг):
{{
  "answers": [
    {{
      "id": "ID_вопроса",
      "question_text": "Текст вопроса",
      "answer": "Сформулированный ответ",
      "confidence": 95,
      "requires_user_input": false,
      "reasoning": "Пояснение"
    }}
  ],
  "all_confident": true
}}"""

    def _mock_questions_analysis(self, questions: List[Dict[str, Any]], user_saved_answers: List[Dict[str, Any]] = None) -> QuestionsAnalysisResult:
        """Эвристическая генерация ответов на вопросы при отсутствии LLM ключей."""
        answers = []
        user_faq = {item.get("key", ""): item.get("answer", "") for item in (user_saved_answers or [])}
        user_faq.update({(item.get("question_hint", "") or "").lower(): item.get("answer", "") for item in (user_saved_answers or [])})

        for q in questions:
            q_id = q.get("id", "")
            q_text = q.get("text", "")
            q_lower = q_text.lower()
            ans_text = ""
            confidence = 85
            req_user = False
            reason = "Эвристический ответ на основе профиля"

            if any(w in q_lower for w in ["город", "прожива", "локаци", "где вы", "рф"]):
                ans_text = user_faq.get("location_city") or ""
            elif any(w in q_lower for w in ["сумм", "зарплат", "доход", "оплат", "денег", "руб"]):
                ans_text = user_faq.get("salary_min") or ""
            elif any(w in q_lower for w in ["аккредит", "ит-аккредит", "it"]):
                ans_text = user_faq.get("it_accreditation") or "Нет, IT-аккредитация не критична"
            elif any(w in q_lower for w in ["тестов", "задани"]):
                ans_text = user_faq.get("test_task") or "Да, готов выполнить небольшое тестовое задание"
            elif any(w in q_lower for w in ["формат", "удален", "офис", "гибрид"]):
                ans_text = user_faq.get("work_format") or ""
            elif any(w in q_lower for w in ["оформлен", "ип", "самозанят", "тк", "гпх"]):
                ans_text = user_faq.get("employment_type") or "ТК РФ, ИП, самозанятость"
            else:
                ans_text = ""

            if not ans_text:
                ans_text = "Готов обсудить подробности на интервью."
                confidence = 50
                req_user = True
                reason = "Заполните ответ в разделе «Профиль» настроек"

            answers.append(QuestionAnswer(
                id=q_id,
                question_text=q_text,
                answer=ans_text,
                confidence=confidence,
                requires_user_input=req_user,
                reasoning=reason
            ))

        all_conf = all(not a.requires_user_input for a in answers)
        return QuestionsAnalysisResult(answers=answers, all_confident=all_conf)

    def answer_questions(self, resume_text: str, vacancy: Dict[str, Any], questions: List[Dict[str, Any]], user_saved_answers: List[Dict[str, Any]] = None) -> QuestionsAnalysisResult:
        """
        Генерирует профессиональные ответы на вопросы работодателя на основе резюме и базы ответов пользователя.
        Учитывает индивидуальные настройки модели и температуры каждого настроенного провайдера.
        """
        if not questions:
            return QuestionsAnalysisResult(answers=[], all_confident=True)

        if not user_saved_answers:
            try:
                user_saved_answers = database.get_user_profile_answers()
            except Exception:
                user_saved_answers = []

        prompt = self._build_questions_prompt(resume_text, vacancy, questions, user_saved_answers)
        try:
            outcome = self._run_task(QUESTIONS_TASK, prompt, _parse_questions)
        except QuotaExceededError as e:
            logger.warning(f"Не удалось получить ответы на вопросы от LLM ({e}). Переход на эвристические ответы.")
            return self._mock_questions_analysis(questions, user_saved_answers)
        if outcome is None:
            logger.warning("API ключи не настроены. Использование эвристического автоответа на вопросы.")
            return self._mock_questions_analysis(questions, user_saved_answers)

        result, prov_cfg, _ = outcome
        logger.info(f"Ответы на вопросы от {prov_cfg.get('name', prov_cfg['id'])} получены: {len(result.answers)} шт., all_confident={result.all_confident}")
        return result

    def _build_cover_letter_prompt(self, resume_text: str, vacancy: Dict[str, Any], resumes: List[Dict[str, Any]] = None) -> str:
        """Формирует целевой промпт для генерации сопроводительного письма."""
        skills_raw = vacancy.get('skills', [])
        skills_str = ', '.join(skills_raw) if isinstance(skills_raw, list) else str(skills_raw or '')
        
        final_resume_text = str(resume_text or "")
        multi_info = ""
        if resumes and len(resumes) > 1:
            res_blocks = []
            for idx, r in enumerate(resumes, 1):
                r_id = r.get("id", f"resume_{idx}")
                r_title = r.get("title", f"Резюме {idx}")
                r_text = r.get("text", "")
                res_blocks.append(f"=== [РЕЗЮМЕ #{idx}] ID: {r_id} | Должность: {r_title} ===\n{r_text}\n")
            final_resume_text = "\n".join(res_blocks)
            multi_info = "\nВыберите факты и стек из наиболее подходящего резюме кандидата."
        elif resumes and len(resumes) == 1:
            final_resume_text = resumes[0].get("text", "")

        meta = self._extract_candidate_meta(final_resume_text, resumes)
        candidate_name = meta.get("first_name") or ""
        sign_str = f"«С уважением, {candidate_name}»" if candidate_name else "«С уважением»"

        return f"""Напишите живое персонализированное сопроводительное письмо от имени кандидата на hh.ru (3–5 предложений, до 500 символов).

РЕЗЮМЕ:
{final_resume_text}
{multi_info}

ВАКАНСИЯ:
{vacancy.get('title', 'Вакансия')} | {vacancy.get('company', '')}
З/П: {vacancy.get('salary', 'Не указана')} | Опыт: {vacancy.get('experience', 'Не указан')} | Формат: {vacancy.get('employment', '')}, {vacancy.get('schedule', '')}, {vacancy.get('location', '')}
Навыки: {skills_str}
Описание:
{vacancy.get('description', '')}

ПРАВИЛА:
- СТРОГИЙ ЗАПРЕТ: НЕ писать название позиции («Откликаюсь на позицию...»), НЕ использовать штампы («мой опыт решает задачи», «прошу рассмотреть», «с интересом ознакомился»), НЕ писать название компании в лоб.
- СТРУКТУРА:
  1. Вход сразу в суть и инженерный вызов проекта (например: «Здравствуйте! Обратил внимание на задачу по оптимизации пайплайнов и снижению latency: как раз недавно переводил сервис на асинхронный стек...»).
  2. Фактура и инструмент из РЕЗЮМЕ (1–2 предложения с подтвержденным кейсом под задачу компании).
  3. Партнерское приглашение к диалогу («Буду рад созвониться и обсудить технические решения. {sign_str}»).
- ПОДПИСЬ: СТРОГО {sign_str} (НЕ писать «Кандидат»).
- ТОН: уверенный диалог сильного инженера с нанимающим тимлидом, только реальные факты из резюме.

Верните строго JSON в формате:
{{
  "cover_letter": "текст сопроводительного письма"
}}
"""

    def _mock_cover_letter(self, resume_text: str, vacancy: Dict[str, Any]) -> str:
        """Эвристическая генерация письма при отсутствии или сбое LLM API."""
        title = vacancy.get('title', 'позицию разработчика')
        company = vacancy.get('company', '')
        skills = vacancy.get('skills', [])
        skills_str = ', '.join(skills[:4]) if isinstance(skills, list) and skills else ""
        
        name = "Кандидат"
        for line in (resume_text or "").splitlines()[:5]:
            clean_l = line.strip()
            if clean_l and len(clean_l.split()) in (2, 3) and not any(ch in clean_l for ch in [":", "@", "/", "\\", "{", "}"]):
                name = clean_l
                break

        stack_sentence = f"Имею опыт решения прикладных задач с использованием {skills_str} и готов быстро включиться в работу над вашими проектами." if skills_str else "Мой практический опыт в разработке позволяет быстро погружаться в новые задачи и проектный контекст."
        
        letter = (
            f"Здравствуйте!\n\n"
            f"Меня заинтересовала вакансия {title}. {stack_sentence}\n\n"
            f"Буду рад подробнее обсудить задачи и требования на интервью.\n\n"
            f"С уважением,\n{name}"
        )
        return letter

    def generate_cover_letter(self, resume_text: str = "", vacancy: Dict[str, Any] = None, resumes: List[Dict[str, Any]] = None) -> str:
        """
        Генерирует качественное персонализированное сопроводительное письмо на основе вакансии и резюме.
        Учитывает индивидуальные настройки модели и температуры каждого настроенного провайдера.
        Применяет настроенный постфикс (cover_letter_postfix).
        """
        if not vacancy:
            vacancy = {}

        if resumes and not resume_text:
            resume_text = resumes[0].get("text", "")

        prompt = self._build_cover_letter_prompt(resume_text, vacancy, resumes)
        try:
            outcome = self._run_task(COVER_LETTER_TASK, prompt, _parse_cover_letter)
        except QuotaExceededError as e:
            logger.warning(f"Не удалось сгенерировать письмо через LLM ({e}). Используется эвристическое письмо.")
            outcome = None
        if outcome is None:
            letter = self._mock_cover_letter(resume_text, vacancy)
        else:
            letter = outcome[0]

        # Применение постфикса
        postfix = database.get_system_setting("cover_letter_postfix") or ""
        if postfix and postfix.strip():
            clean_letter = letter.strip()
            clean_postfix = postfix.strip()
            if not clean_letter.endswith(clean_postfix):
                letter = f"{clean_letter}\n\n{clean_postfix}"

        return letter

    def _build_resume_analysis_prompt(self, resume_doc: str, vacancy: Dict[str, Any], facts: str = "") -> str:
        skills_raw = vacancy.get('skills', [])
        skills_str = ', '.join(skills_raw) if isinstance(skills_raw, list) else str(skills_raw or '')
        return f"""Задача: дотянуть СУЩЕСТВУЮЩЕЕ резюме до этой вакансии, насколько это честно возможно, — без перегибов.
Дотянуть = показать работодателю в первую очередь то, что у кандидата уже есть и что важно вакансии, и назвать
равноценные замены нужных инструментов. Перегиб = приписать опыт, навык, масштаб или уровень, которого в резюме нет.
Сейчас только разбор: по нему код переставит места работы, добавит смежные навыки, а отдельный шаг вынесет
нужное в начало выбранных строк. Кандидат и вакансия могут быть из любой профессии.

РЕЗЮМЕ (в квадратных скобках — id строк и блоков; {{N}} — номера частей строки; строки **жирным** без id — подзаголовки):
{resume_doc}

ВАКАНСИЯ:
{vacancy.get('title', 'Вакансия')} | {vacancy.get('company', '')}
Ключевые навыки: {skills_str or '(не указаны — возьмите из описания)'}
Описание:
{(vacancy.get('description') or '')[:4000]}
{f"""
УТОЧНЕНИЯ КАНДИДАТА (ответы на прошлые вопросы; это правда о кандидате, хотя в резюме этого нет):
{facts}
""" if facts else ""}
1. requirements — до 12 требований вакансии. ОДНО требование = ОДИН навык, инструмент, обязанность или условие.
   Каждый навык из «Ключевых навыков» — отдельное требование, requirement — ровно как он написан в списке
   (по смыслу, а не по буквам: «ai agents» = «AI-агенты» в резюме — это "есть").
   Перечисления разбивайте: «Linux, cloud (AWS/GCP)» → «Linux», «AWS или GCP»; «ML: tree-based, transformers» →
   «tree-based модели», «transformers». Альтернативы из вакансии («LangGraph или AutoGen») — одно требование.
   Для каждого статус:
- "есть" — прямо видно в резюме. evidence — id строки или навык из резюме; where — id всех мест работы
  (exp:N через запятую), где это видно; нет такого места работы — пусто.
- "частично" — в резюме есть что-то родственное, но не это (другая часть области, тот же уровень без нужного
  инструмента, опыт без нужного масштаба). Ничего не добавляется. evidence — что есть.
- "близко" — только для конкретного инструмента (программа, библиотека, фреймворк, сервис, стандарт). Ответьте
  на вопрос: «Какой КОНКРЕТНЫЙ инструмент из резюме работодатель примет вместо требуемого, потому что он того
  же класса и решает ту же задачу?» evidence — название этого инструмента, буквально как в резюме (одно слово
  или название, не строка и не описание). Ответа нет — это "частично" или "нет".
  add_skill — требуемый инструмент из вакансии, ровно одно название.
  Проверка: «Revit → ArchiCAD», «СБИС → Контур.Экстерн», «RabbitMQ → Kafka» — близко.
  «PostgreSQL → AWS», «Langfuse → drift detection», «Python → tree-based модели», «агенты → MARL» — НЕ близко:
  другой класс задач; это "частично" или "нет".
  Стаж, масштаб, образование, языки, качества, предметная область, тип данных, обязанности — никогда не «близко»,
  даже если в резюме есть похожее: это "есть" или "частично".
- "нет" — в резюме ничего родственного; evidence пусто.
   Уточнение кандидата, подтверждающее требование, — это "есть", evidence — его id (fact:N). Уточнение
   «нет опыта» — статус по резюме, вопрос повторно не задавайте.
   question — для "нет" и "частично", когда по резюме такой опыт ПРАВДОПОДОБЕН, но не написан (смежная работа,
   те же задачи, тот же стек рядом): короткий конкретный вопрос кандидату, на который можно ответить фактом,
   например «Писали ли вы Helm-чарты для деплоя сервисов в Kubernetes? Где и что именно?». Если опыта по
   резюме быть не может или требование уже "есть" — пусто. Не больше 4 вопросов на всю вакансию.
   Не спрашивайте про стаж, образование, языки и уровень — это видно из резюме; только про конкретный опыт.

2. highlights — до 6 строк резюме (id вида summary:N или exp:N:M), где требование со статусом "есть" уже написано,
   но теряется среди второстепенного, и его стоит вынести вперёд. parts — номера частей {{N}} этой строки, где
   видно требование (обычно 1–2 номера), requirement — это требование из списка выше. Текст не пишите — только
   номера. Если нужное уже в части {{1}}, строку не берите. Нечего подсвечивать — пустой список.

Верните строго JSON:
{{"requirements": [{{"requirement": "...", "status": "есть|частично|близко|нет", "evidence": "...", "where": "exp:1", "why": "...", "add_skill": "...", "question": ""}}],
 "highlights": [{{"target_id": "exp:1:2", "parts": [3], "requirement": "..."}}]}}
"""

    def _build_resume_rewrite_prompt(self, items: List[Dict[str, str]]) -> str:
        blocks = "\n".join(f"[{i['target_id']}] {i['text']}\n   вынести вперёд: {i['phrase']}" for i in items)
        return f"""Переформулируйте каждую строку резюме так, чтобы указанное было в начале строки.
Начинайте с самого названия или сути, без предлога; строка должна читаться естественно, как в резюме.

{blocks}

Правила:
- ничего не выбрасывайте: каждая часть исходной строки остаётся, меняются только порядок и связки
  (в том числе начало строки — если оно уходит со своего места, поставьте его дальше);
- только слова и факты самой строки: все числа, названия, аббревиатуры остаются; новых чисел, инструментов,
  результатов и оценок («эксперт», «высоконагруженный») нет;
- можно переставить части, заменить глагол на существительное («Готовлю документацию» → «Подготовка документации»),
  убрать служебные слова; смысл и длина примерно те же;
- язык — язык строки.
Примеры: «Вёл закупки упаковки у 12 поставщиков, договоры в 1С», вынести «1С»
  → «1С: закупки упаковки у 12 поставщиков и договоры».
  «Перевёл учёт с бумаги на складскую систему», вынести «складскую систему»
  → «Складская система: перевод учёта с бумаги» — направление «с … на …» не менять.
Строку нельзя улучшить без новых слов — верните её как есть.

Верните строго JSON: {{"lines": [{{"target_id": "...", "new_text": "..."}}]}}
"""

    def _build_resume_facts_prompt(self, items: List[Dict[str, str]]) -> str:
        blocks = "\n".join(f"[{i['target_id']}] требование: {i['requirement']}\n   ответ кандидата: {i['answer']}" for i in items)
        return f"""Оформите каждый ответ кандидата как одну строку резюме (пункт в описании места работы).

{blocks}

Правила:
- только факты из ответа: все названия, числа и детали из него остаются; новых инструментов, чисел, результатов,
  масштаба и оценок («эксперт», «успешно») нет;
- уберите разговорное («да», «было дело», «немного»), начните с сути — действия или названия;
- если из ответа не следует, что опыт был, верните пустой new_text;
- язык — язык ответа, длина — одна строка.
Пример: требование «Helm», ответ «да, писал чарты для пары своих сервисов в гриндате»
  → «Helm-чарты для деплоя своих сервисов».

Верните строго JSON: {{"lines": [{{"target_id": "...", "new_text": "..."}}]}}
"""

    def phrase_resume_facts(self, items: List[Dict[str, str]]) -> Optional[List[Dict[str, str]]]:
        """Ответы кандидата (target_id, requirement, answer) → строки резюме. None — ИИ недоступен."""
        if not items:
            return []
        try:
            outcome = self._run_task(RESUME_FACTS_TASK, self._build_resume_facts_prompt(items), _parse_resume_rewrite)
        except QuotaExceededError as e:
            logger.warning(f"Не удалось оформить ответы кандидата через LLM ({e}).")
            return None
        if outcome is None:
            return None
        return [l.model_dump() for l in outcome[0].lines]

    def analyze_resume_fit(self, resume_doc: str, vacancy: Dict[str, Any], facts: str = ""
                           ) -> Optional[Tuple[List[Dict[str, Any]], List[Dict[str, Any]], str, str]]:
        """Разбор резюме под вакансию: (требования, строки для подсветки, провайдер, модель). None — ИИ недоступен.
        facts — уточнения кандидата из прошлых ответов, по одному на строку с id fact:N."""
        try:
            outcome = self._run_task(RESUME_ANALYSIS_TASK, self._build_resume_analysis_prompt(resume_doc, vacancy or {}, facts),
                                     _parse_resume_analysis)
        except QuotaExceededError as e:
            logger.warning(f"Не удалось разобрать резюме через LLM ({e}).")
            return None
        if outcome is None:
            return None
        result, cfg, model = outcome
        return ([r.model_dump() for r in result.requirements], [h.model_dump() for h in result.highlights],
                cfg.get("name") or cfg.get("id", ""), model)

    def rewrite_resume_lines(self, items: List[Dict[str, str]]) -> Optional[List[Dict[str, str]]]:
        """Переформулирует строки (target_id, text, phrase) — вакансию модель не видит. None — ИИ недоступен."""
        if not items:
            return []
        try:
            outcome = self._run_task(RESUME_REWRITE_TASK, self._build_resume_rewrite_prompt(items), _parse_resume_rewrite)
        except QuotaExceededError as e:
            logger.warning(f"Не удалось переформулировать строки резюме через LLM ({e}).")
            return None
        if outcome is None:
            return None
        return [l.model_dump() for l in outcome[0].lines]
