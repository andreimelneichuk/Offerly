import asyncio
import copy
import os
import threading
from typing import List, Dict, Any, Optional
from fastapi import HTTPException
from pydantic import BaseModel
from src.db import database

RESUME_DIR_KEY = "resume_save_dir"


def resume_save_dir() -> str:
    """Папка для файлов резюме из настроек; по умолчанию — «Загрузки»."""
    return database.get_system_setting(RESUME_DIR_KEY) or os.path.join(os.path.expanduser("~"), "Downloads")


# Глобальный статус выполнения фонового поиска
pipeline_status = {
    "is_running": False,
    "stop_requested": False,
    "last_run_stats": None,
    "last_error": None,
    "last_status": None,
    "currently_processing": None
}

# Состояние меняют фоновые потоки (сканирование, переоценка) и обработчики запросов одновременно,
# поэтому все изменения и чтения для ответа API идут через эти функции под одной блокировкой
_pipeline_lock = threading.RLock()
_stop_event = threading.Event()

def try_claim_pipeline() -> bool:
    """Атомарно помечает фоновую задачу как запущенную. False — если уже что-то выполняется."""
    with _pipeline_lock:
        if pipeline_status["is_running"]:
            return False
        _stop_event.clear()
        pipeline_status.update(
            is_running=True,
            stop_requested=False,
            currently_processing=None,
            # Итоги прошлого запуска сбрасываем сразу, чтобы UI не принял их за результат нового
            last_run_stats=None,
            last_error=None,
            last_status=None
        )
        return True

def release_pipeline():
    """Снимает отметку о выполнении фоновой задачи."""
    with _pipeline_lock:
        _stop_event.clear()
        pipeline_status.update(is_running=False, stop_requested=False, currently_processing=None)

def update_pipeline(**fields):
    with _pipeline_lock:
        pipeline_status.update(fields)

def request_stop() -> bool:
    """Просит остановить текущую задачу. False — если ничего не выполняется (флаг не остаётся висеть)."""
    with _pipeline_lock:
        if not pipeline_status["is_running"]:
            return False
        pipeline_status["stop_requested"] = True
        _stop_event.set()
        return True

def is_stop_requested() -> bool:
    return _stop_event.is_set() or bool(pipeline_status.get("stop_requested"))

# Позволяет sleep_interruptible использовать мгновенный Event.wait() вместо polling
is_stop_requested.event = _stop_event

def pipeline_snapshot() -> Dict[str, Any]:
    """Согласованная копия состояния для ответа API."""
    with _pipeline_lock:
        return copy.deepcopy(pipeline_status)

# Флаг открытия браузера для входа
login_browser_active = False
# Почему окно входа не открылось — отдаётся в /api/status один раз, чтобы показать пользователю
login_error = None

# Кэширование статуса входа
last_login_check_time = 0.0
cached_login_status = False
cached_user_info = None

def ensure_browser_available():
    """Отклоняет запрос (409), если браузер сейчас занят сканированием или окном входа."""
    if pipeline_status.get("is_running"):
        raise HTTPException(status_code=409, detail="Идёт сканирование или переоценка — дождитесь завершения или остановите его.")
    if login_browser_active:
        raise HTTPException(status_code=409, detail="Открыто окно входа на площадку — завершите вход и закройте его.")


def ensure_ai_provider_configured():
    """Отклоняет запрос (400), если не подключён ни один ИИ-провайдер."""
    from src.clients.llm import LLMAnalyzer, NO_AI_PROVIDER_ERROR
    if not LLMAnalyzer.has_configured_providers():
        raise HTTPException(status_code=400, detail=NO_AI_PROVIDER_ERROR)

class SearchSettings(BaseModel):
    queries: List[str] = []
    area_id: str
    threshold: int
    resume_id: str
    dry_run: bool
    stop_condition: Optional[str] = "both"
    limit_applications: Optional[int] = 10
    limit_processed: Optional[int] = 20
    freshness_mode: Optional[str] = None
    freshness_max_days: Optional[int] = None
    # None — «не менять»: старые клиенты не должны сбрасывать эти поля
    source_modes: Optional[Dict[str, str]] = None
    hirify_specializations: Optional[List[str]] = None

class SystemSettingsPayload(BaseModel):
    # None — «не менять»: частичное сохранение не должно сбрасывать остальные настройки
    system_prompt: Optional[str] = None
    cover_letter_postfix: Optional[str] = None
    primary_provider: Optional[str] = None
    fallback_enabled: Optional[bool] = None
    resume_save_dir: Optional[str] = None

class UserProfileAnswerPayload(BaseModel):
    key: str
    question_hint: str
    answer: str

class ModelSyncPayload(BaseModel):
    provider: Optional[str] = "all"

class ModelSelectPayload(BaseModel):
    provider: str
    model_id: str

class ProviderConfigPayload(BaseModel):
    name: Optional[str] = None
    base_url: Optional[str] = None
    api_keys: Optional[Any] = None  # List[str] or multiline/comma string
    active_model: Optional[str] = None
    temperature: Optional[float] = None
    is_enabled: Optional[bool] = None
    description: Optional[str] = None
    get_key_url: Optional[str] = None
    is_primary: Optional[bool] = None  # True — поставить первым в порядке использования

class ProviderProbePayload(BaseModel):
    """Проверка того, что сейчас выбрано в окне провайдера, без сохранения."""
    api_key: Optional[str] = None  # проверить один ключ
    api_keys: Optional[List[str]] = None  # текущий список ключей окна (маски — сохранённые ключи)
    model: Optional[str] = None
    base_url: Optional[str] = None  # только для своих провайдеров

class ProviderOrderPayload(BaseModel):
    order: List[str]

class CustomProviderCreatePayload(BaseModel):
    name: str
    base_url: str = "http://localhost:11434/v1"
    api_keys: Optional[Any] = []
    active_model: Optional[str] = ""
    temperature: Optional[float] = 0.2
    is_enabled: Optional[bool] = True
    description: Optional[str] = "Пользовательский OpenAI-совместимый провайдер"
    get_key_url: Optional[str] = ""


class QuickApplyPayload(BaseModel):
    url_or_id: str
    resume_id: Optional[str] = None
    # Письмо, уже отредактированное пользователем: используется вместо генерации нового
    cover_letter: Optional[str] = None
    # Отправить отклик даже при совпадении ниже порога или блокирующем факторе
    force: bool = False

class ApplyPayload(BaseModel):
    vacancy_id: str
    resume_id: str
    cover_letter: str
    answers: Optional[Dict[str, Any]] = None

class ResumeFactAnswer(BaseModel):
    requirement: str
    question: str = ""
    answer: str = ""
    has_experience: bool = False
    where: str = ""


class TailoredResumePayload(BaseModel):
    force: bool = False
    answers: List[ResumeFactAnswer] = []  # ответы на уточняющие вопросы — сохраняются и больше не задаются
    skip_questions: bool = False


class TailoredResumeTextPayload(BaseModel):
    markdown: str


class SaveDraftPayload(BaseModel):
    cover_letter: str
    answers: Optional[Dict[str, Any]] = None

class MarkAppliedPayload(BaseModel):
    cover_letter: Optional[str] = None

class TriagePayload(BaseModel):
    action: str

class OpenUrlPayload(BaseModel):
    url: str

async def run_in_clean_thread(func, *args, **kwargs):
    """Выполняет синхронную функцию в чистом потоке без asyncio-окружения."""
    loop = asyncio.get_running_loop()
    future = loop.create_future()

    def worker():
        try:
            res = func(*args, **kwargs)
        except BaseException as err:
            if not future.done():
                loop.call_soon_threadsafe(future.set_exception, err)
        else:
            if not future.done():
                loop.call_soon_threadsafe(future.set_result, res)

    threading.Thread(target=worker, daemon=True).start()
    return await future
