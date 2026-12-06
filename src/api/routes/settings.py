import os
from typing import Optional
from fastapi import APIRouter, HTTPException
from src.core.config import Config
from src.db import database
from src.clients.factory import create_client, get_platform, resume_config_key
from src.clients.llm import LLMAnalyzer, UNIFIED_PROVIDERS
from src.clients.hirify import HirifyClient, SOURCES_CONFIG_KEY, SPECIALIZATIONS_CONFIG_KEY
from src.pipeline.runner import FRESHNESS_MODES, FRESHNESS_TIERS
from src.api.state import (
    SearchSettings, SystemSettingsPayload, UserProfileAnswerPayload, resume_save_dir,
    ModelSyncPayload, ModelSelectPayload, ProviderConfigPayload, CustomProviderCreatePayload,
    ProviderProbePayload, ProviderOrderPayload, ensure_browser_available, RESUME_DIR_KEY
)

router = APIRouter(tags=["Settings"])


def _validated_resume_dir(raw: str) -> str:
    """Абсолютный путь папки для резюме; пустая строка — вернуться к «Загрузкам»."""
    raw = raw.strip()
    if not raw:
        return ""
    path = os.path.expanduser(raw)
    if not os.path.isabs(path):
        raise HTTPException(status_code=400, detail="Укажите полный путь к папке для резюме")
    try:
        os.makedirs(path, exist_ok=True)
    except OSError as e:
        raise HTTPException(status_code=400, detail=f"Не удалось создать папку для резюме: {e}")
    if not os.access(path, os.W_OK):
        raise HTTPException(status_code=400, detail="Нет прав на запись в папку для резюме")
    return path


def _mask_provider(cfg: dict) -> dict:
    """Копия конфигурации провайдера без открытых ключей (для ответа API)."""
    masked = dict(cfg)
    if "api_keys" in masked:
        masked["api_keys"] = [database.mask_api_key(k) for k in masked.get("api_keys") or []]
    return masked

# Источники вакансий Hirify: ключ — значение параметра sources в API ленты, название — как в интерфейсе Hirify
SOURCES = {
    "hh": "HeadHunter",
    "telegram": "Telegram",
    "ru_global": "Ru-global",
    "global": "Global",
    "ru": "Российские",
    "hirify": "Hirify",
}
# Откликаться пока умеем только на HeadHunter и Hirify; у остальных режим «Отклик» заблокирован
APPLYABLE_SOURCES = ("hh", "hirify")
SOURCE_MODES = ("off", "eval", "apply")


def _read_source_modes() -> dict:
    modes = dict(HirifyClient.source_modes())
    return {key: (modes[key] if key in APPLYABLE_SOURCES or modes[key] != "apply" else "eval") for key in SOURCES}


def _save_source_modes(modes: dict) -> None:
    clean = {}
    for key, mode in modes.items():
        if key not in SOURCES or mode not in SOURCE_MODES:
            continue
        clean[key] = "eval" if mode == "apply" and key not in APPLYABLE_SOURCES else mode
    if clean:
        current = _read_source_modes()
        current.update(clean)
        database.set_config_value(SOURCES_CONFIG_KEY, ",".join(f"{k}:{v}" for k, v in current.items()))


@router.get("/api/sources")
def get_sources():
    """Источники Hirify и режим каждого: off — не смотрим, eval — только оценка, apply — оценка и отклик."""
    modes = _read_source_modes()
    return {"sources": [
        {"key": key, "title": title, "mode": modes[key], "applicable": key in APPLYABLE_SOURCES}
        for key, title in SOURCES.items()
    ]}


@router.get("/api/settings")
def get_settings():
    """Возвращает текущие настройки поиска из базы данных."""
    queries_str = database.get_config_value("search_queries")
    if queries_str is not None:
        queries = [q.strip() for q in queries_str.split(",") if q.strip()]
    else:
        queries = [q.strip() for q in Config.SEARCH_QUERIES if q.strip()] if Config.SEARCH_QUERIES else []
        
    area_id = database.get_config_value("search_area") or Config.SEARCH_AREA
    
    threshold_str = database.get_config_value("match_threshold")
    threshold = int(threshold_str) if threshold_str else Config.MATCH_THRESHOLD
    
    resume_id = database.get_config_value(resume_config_key()) or Config.HH_RESUME_ID
    if resume_id.startswith("your_"):
        resume_id = ""
        
    dry_run_str = database.get_config_value("dry_run")
    if dry_run_str:
        dry_run = dry_run_str.lower() in ("true", "1", "yes")
    else:
        dry_run = Config.DRY_RUN
        
    stop_condition = database.get_config_value("stop_condition") or "both"
    limit_apps_str = database.get_config_value("limit_applications")
    try:
        limit_applications = int(limit_apps_str) if limit_apps_str is not None else 10
    except ValueError:
        limit_applications = 10

    limit_proc_str = database.get_config_value("limit_processed")
    try:
        limit_processed = int(limit_proc_str) if limit_proc_str is not None else 20
    except ValueError:
        limit_processed = 20

    freshness_mode = database.get_config_value("freshness_mode") or "off"
    if freshness_mode not in FRESHNESS_MODES:
        freshness_mode = "off"
    try:
        freshness_max_days = int(database.get_config_value("freshness_max_days") or 7)
    except ValueError:
        freshness_max_days = 7
    if freshness_max_days not in FRESHNESS_TIERS:
        freshness_max_days = 7

    sources = _read_source_modes()
    hirify_specializations = [c for c in (database.get_config_value(SPECIALIZATIONS_CONFIG_KEY) or "").split(",") if c]

    return {
        "source_modes": sources,
        "hirify_specializations": hirify_specializations,
        "queries": queries,
        "area_id": area_id,
        "threshold": threshold,
        "resume_id": resume_id,
        "dry_run": dry_run,
        "stop_condition": stop_condition,
        "limit_applications": limit_applications,
        "limit_processed": limit_processed,
        "freshness_mode": freshness_mode,
        "freshness_max_days": freshness_max_days
    }

@router.post("/api/settings")
def save_settings(settings: SearchSettings):
    """Сохраняет настройки в базу данных."""
    database.set_config_value("search_queries", ",".join(settings.queries))
    database.set_config_value("search_area", settings.area_id)
    database.set_config_value("match_threshold", str(settings.threshold))
    database.set_config_value(resume_config_key(), settings.resume_id)
    database.set_config_value("dry_run", str(settings.dry_run))
    if settings.stop_condition is not None:
        database.set_config_value("stop_condition", settings.stop_condition)
    if settings.limit_applications is not None:
        database.set_config_value("limit_applications", str(settings.limit_applications))
    if settings.limit_processed is not None:
        database.set_config_value("limit_processed", str(settings.limit_processed))
    if settings.freshness_mode in FRESHNESS_MODES:
        database.set_config_value("freshness_mode", settings.freshness_mode)
    if settings.freshness_max_days in FRESHNESS_TIERS:
        database.set_config_value("freshness_max_days", str(settings.freshness_max_days))
    if settings.source_modes is not None:
        _save_source_modes(settings.source_modes)
    if settings.hirify_specializations is not None:
        database.set_config_value(SPECIALIZATIONS_CONFIG_KEY, ",".join(settings.hirify_specializations))
    return {"status": "ok"}

@router.get("/api/system-settings")
def get_system_settings():
    """Возвращает системные настройки LLM: промпт, постфикс письма, основной провайдер и fallback."""
    all_settings = database.get_all_system_settings()
    fallback_str = all_settings.get("fallback_enabled", "true")
    return {
        "system_prompt": all_settings.get("system_prompt", database.DEFAULT_SYSTEM_PROMPT),
        "default_system_prompt": database.DEFAULT_SYSTEM_PROMPT,
        "cover_letter_postfix": all_settings.get("cover_letter_postfix", ""),
        "primary_provider": database.get_primary_provider(),
        "provider_order": database.get_provider_order(),
        "fallback_enabled": fallback_str.lower() in ("true", "1", "yes") if fallback_str else True,
        "resume_save_dir": resume_save_dir(),
    }


@router.get("/api/providers")
def get_all_providers():
    """Возвращает единый список всех провайдеров из базы данных с актуальными статусами."""
    order = database.get_provider_order()
    rank = {pid: i for i, pid in enumerate(order)}
    providers_list = sorted(database.get_all_providers_config(), key=lambda c: rank.get(c["id"], len(rank)))
    # Обогащаем метаданными из пресетов и операционным статусом
    for item in providers_list:
        item["priority"] = rank.get(item["id"], len(rank)) + 1
        item["is_primary"] = item["priority"] == 1
        preset = UNIFIED_PROVIDERS.get(item["id"], {})
        if preset:
            if not item.get("description"):
                item["description"] = preset.get("description", "")
            if not item.get("get_key_url"):
                item["get_key_url"] = preset.get("get_key_url", "")
            item["badge"] = preset.get("badge", "")
            item["icon"] = preset.get("icon", "⚡")
            item["key_prefix_hint"] = preset.get("key_prefix_hint", "")

        status_info = LLMAnalyzer.get_provider_status(item["id"], item.get("api_keys", []), item.get("is_enabled", True))
        item["status_info"] = status_info
        item["operational_status"] = status_info["status"]
        item["status_label"] = status_info["label"]
        item["status_color"] = status_info["color"]
        item["active_model"] = LLMAnalyzer._resolve_model(item)
    return {"providers": [_mask_provider(item) for item in providers_list]}


@router.post("/api/providers/order")
def save_provider_order(payload: ProviderOrderPayload):
    """Сохраняет порядок использования провайдеров: первый — основной, остальные — резерв по очереди."""
    return {"status": "ok", "order": database.set_provider_order(payload.order)}

@router.get("/api/providers/{provider_id}")
def get_provider_detail(provider_id: str):
    """Возвращает детальные настройки конкретного провайдера и список доступных моделей."""
    cfg = database.get_provider_config(provider_id)
    if not cfg:
        raise HTTPException(status_code=404, detail="Provider not found")
    
    preset = UNIFIED_PROVIDERS.get(cfg["id"], {})
    if preset:
        if not cfg.get("description"):
            cfg["description"] = preset.get("description", "")
        if not cfg.get("get_key_url"):
            cfg["get_key_url"] = preset.get("get_key_url", "")
        cfg["badge"] = preset.get("badge", "")
        cfg["icon"] = preset.get("icon", "⚡")
        cfg["key_prefix_hint"] = preset.get("key_prefix_hint", "")

    cfg["active_model"] = LLMAnalyzer._resolve_model(cfg)

    # Загружаем сохраненные модели из БД
    models = [m for m in database.get_provider_models(cfg["id"])
              if not database.is_dead_model(cfg["id"], m.get("model_id") or m.get("id"))]
    if not models and preset and preset.get("models"):
        models = preset["models"]
    cfg["models"] = models

    status_info = LLMAnalyzer.get_provider_status(cfg["id"], cfg.get("api_keys", []), cfg.get("is_enabled", True))
    cfg["status_info"] = status_info
    cfg["operational_status"] = status_info["status"]
    cfg["status_label"] = status_info["label"]
    cfg["status_color"] = status_info["color"]
    cfg["is_primary"] = cfg["id"] == database.get_primary_provider()

    key_statuses = LLMAnalyzer.get_key_statuses()
    cfg["keys_detail"] = [
        {
            "key": database.mask_api_key(k),
            "status": key_statuses.get(k, {}).get("status", "unknown"),
            "reason": key_statuses.get(k, {}).get("reason", ""),
            "detail": key_statuses.get(k, {}).get("detail", ""),
            "latency_ms": key_statuses.get(k, {}).get("latency_ms", 0)
        }
        for k in cfg.get("api_keys", [])
    ]

    res = _mask_provider(cfg)
    res["provider"] = _mask_provider(cfg)
    res["models"] = models
    return res

@router.post("/api/providers/custom")
def add_custom_provider(payload: CustomProviderCreatePayload):
    """Создает новый пользовательский OpenAI-совместимый провайдер."""
    data = payload.model_dump() if hasattr(payload, "model_dump") else payload.dict()
    created = database.create_custom_provider(data)
    return {"status": "ok", "provider": _mask_provider(created)}

@router.delete("/api/providers/custom/{provider_id}")
def remove_custom_provider(provider_id: str):
    """Удаляет пользовательский провайдер."""
    try:
        ok = database.delete_custom_provider(provider_id)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    if not ok:
        raise HTTPException(status_code=404, detail="Provider not found")
    return {"status": "ok"}

@router.post("/api/providers/probe-all")
def probe_all_providers():
    """Тестирует работоспособность всех настроенных провайдеров и возвращает их обновленные статусы."""
    providers_list = database.get_all_providers_config()
    for p in providers_list:
        keys = p.get("api_keys", [])
        if keys and p.get("is_enabled", True):
            try:
                probe_provider_keys(p["id"])
            except Exception:
                pass
    return get_all_providers()

@router.post("/api/providers/{provider_id}")
def update_provider_settings(provider_id: str, payload: ProviderConfigPayload):
    """Обновляет настройки провайдера (ключи, модель, температуру, base_url, активность)."""
    data = payload.model_dump(exclude_unset=True) if hasattr(payload, "model_dump") else payload.dict(exclude_unset=True)
    make_primary = data.pop("is_primary", None)
    old_cfg = database.get_provider_config(provider_id)
    if "api_keys" in data:
        data["api_keys"] = database.resolve_masked_keys(data["api_keys"], (old_cfg or {}).get("api_keys", []))
    try:
        updated = database.save_provider_config(provider_id, data)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))
    
    # Очищаем кэш статусов для ключей, которых больше нет в пуле
    if old_cfg and "api_keys" in data:
        old_keys = set(old_cfg.get("api_keys", []))
        new_keys = set(updated.get("api_keys", []))
        removed_keys = old_keys - new_keys
        for rk in removed_keys:
            LLMAnalyzer.remove_key_status(rk)

    if make_primary:
        database.set_primary_provider(updated["id"])
    return {"status": "ok", "provider": _mask_provider(updated)}

@router.post("/api/providers/{provider_id}/probe")
def probe_provider_keys(provider_id: str, payload: Optional[ProviderProbePayload] = None):
    """Тестирует работоспособность ключей конкретного провайдера или одного указанного ключа."""
    cfg = database.get_provider_config(provider_id)
    if not cfg:
        raise HTTPException(status_code=404, detail="Provider not found")

    saved_keys = cfg.get("api_keys", [])
    saved_model = LLMAnalyzer._resolve_model(cfg)
    model = (payload.model or "").strip() if payload else ""
    model = model or saved_model
    probe_cfg = dict(cfg)
    if payload and payload.base_url and cfg.get("is_custom"):
        probe_cfg["base_url"] = payload.base_url.strip()
    # Статус ключа записываем, только если проверялась сохранённая конфигурация
    record = model == saved_model and probe_cfg.get("base_url") == cfg.get("base_url")

    target_key = payload.api_key.strip() if (payload and payload.api_key) else None
    if target_key and database.MASK_CHAR in target_key:
        resolved = database.resolve_masked_keys([target_key], saved_keys)
        if not resolved:
            raise HTTPException(status_code=404, detail="Ключ не найден среди сохранённых")
        target_key = resolved[0]

    analyzer = LLMAnalyzer()

    def _test_single_key(k: str) -> tuple[str, str, str, int]:
        k = database._clean_key(k)
        return analyzer.probe_key(probe_cfg, k, model=model, record=record and k in saved_keys)

    if target_key:
        st, reas, det, lat = _test_single_key(target_key)
        is_ok = (st == "ok")
        prov_status = LLMAnalyzer.get_provider_status(provider_id, cfg.get("api_keys", [target_key]), cfg.get("is_enabled", True))
        return {
            "status": "ok" if is_ok else "error",
            "success": is_ok,
            "latency_ms": lat,
            "provider": provider_id,
            "key": database.mask_api_key(target_key),
            "available": 1 if is_ok else 0,
            "total": 1,
            "error": (det or reas) if not is_ok else None,
            "reason": reas,
            "detail": det,
            "status_info": prov_status,
            "keys": [{
                "key": database.mask_api_key(target_key),
                "status": st,
                "reason": reas,
                "detail": det,
                "latency_ms": lat
            }]
        }

    keys = saved_keys
    if payload and payload.api_keys is not None:
        keys = database.resolve_masked_keys(payload.api_keys, saved_keys)
    if not keys:
        prov_status = LLMAnalyzer.get_provider_status(provider_id, [], cfg.get("is_enabled", True))
        return {
            "status": "no_keys",
            "success": False,
            "provider": provider_id,
            "available": 0,
            "total": 0,
            "status_info": prov_status,
            "keys": []
        }

    key_statuses = []
    available = 0
    total_lat = 0
    for k in keys:
        st, reas, det, lat = _test_single_key(k)
        if st == "ok":
            available += 1
        total_lat += lat
        key_statuses.append({
            "key": database.mask_api_key(k),
            "status": st,
            "reason": reas,
            "detail": det,
            "latency_ms": lat
        })

    avg_lat = int(total_lat / len(keys)) if keys else 0
    prov_status = LLMAnalyzer.get_provider_status(provider_id, keys, cfg.get("is_enabled", True))
    return {
        "status": "ok" if available > 0 else "error",
        "success": available > 0,
        "latency_ms": avg_lat,
        "provider": provider_id,
        "model": model,
        "available": available,
        "total": len(keys),
        "status_info": prov_status,
        "keys": key_statuses
    }

@router.post("/api/models/sync")
def sync_models(payload: ModelSyncPayload):
    """Синхронизирует актуальный список моделей напрямую из API провайдера и сохраняет в БД."""
    analyzer = LLMAnalyzer()
    target_prov = payload.provider or "all"
    synced = analyzer.sync_provider_models(provider=target_prov)
    return {
        "status": "ok",
        "provider": target_prov,
        "synced_count": len(synced),
        "total": len(synced),
        "synced": {target_prov: len(synced)},
        "models": synced
    }

@router.post("/api/models/select")
def select_active_model(payload: ModelSelectPayload):
    """Фиксирует выбранную модель для провайдера в базе данных."""
    database.set_active_provider_model(payload.provider, payload.model_id)
    return {
        "status": "ok",
        "provider": payload.provider,
        "model_id": payload.model_id,
        "active_model": payload.model_id
    }

@router.post("/api/system-settings")
def save_system_settings(payload: SystemSettingsPayload):
    """Сохраняет измененные системные настройки LLM."""
    if payload.system_prompt is not None:
        database.set_system_setting("system_prompt", payload.system_prompt)
    if payload.cover_letter_postfix is not None:
        database.set_system_setting("cover_letter_postfix", payload.cover_letter_postfix)
    if payload.primary_provider is not None:
        provider_id = payload.primary_provider.strip().lower()
        if not database.get_provider_config(provider_id):
            raise HTTPException(status_code=400, detail=f"Неизвестный провайдер: {payload.primary_provider}")
        database.set_primary_provider(provider_id)
    if payload.fallback_enabled is not None:
        database.set_system_setting("fallback_enabled", str(payload.fallback_enabled).lower())
    if payload.resume_save_dir is not None:
        database.set_system_setting(RESUME_DIR_KEY, _validated_resume_dir(payload.resume_save_dir))
    return {"status": "ok"}

@router.post("/api/system-settings/pick-folder")
def pick_resume_folder():
    """Системный диалог выбора папки; есть только в окне приложения, в браузере путь вводят вручную."""
    import webview
    if not webview.windows:
        raise HTTPException(status_code=409, detail="Диалог доступен только в приложении — впишите путь вручную")
    picked = webview.windows[0].create_file_dialog(webview.FileDialog.FOLDER, directory=resume_save_dir())
    return {"path": picked[0] if picked else None}

@router.post("/api/system-settings/reset-prompt")
def reset_system_prompt():
    """Сбрасывает системный промпт к дефолтному заводскому виду."""
    default_prompt = database.reset_system_prompt_to_default()
    return {"status": "ok", "system_prompt": default_prompt}

@router.get("/api/user-profile-answers")
def get_user_profile_answers():
    """Возвращает список сохраненных ответов пользователя на частые вопросы работодателей."""
    answers = database.get_user_profile_answers()
    return {"answers": answers}

@router.post("/api/user-profile-answers")
def save_user_profile_answer(payload: UserProfileAnswerPayload):
    """Сохраняет или обновляет ответ в профиле пользователя."""
    database.set_user_profile_answer(payload.key, payload.question_hint, payload.answer)
    return {"status": "ok"}

@router.delete("/api/user-profile-answers/{key}")
def delete_user_profile_answer(key: str):
    """Удаляет сохраненный ответ из профиля пользователя."""
    database.delete_user_profile_answer(key)
    return {"status": "ok"}

@router.get("/api/models")
def get_available_models(provider: str = "all", free_only: bool = False):
    """Каталог моделей всех провайдеров (или одного провайдера)."""
    models = LLMAnalyzer.get_model_catalog(None if provider in ("all", "catalog") else provider, free_only=free_only)
    return {"catalog": models, "models": models}

@router.get("/api/resumes")
def get_resumes():
    """Возвращает список резюме со страницы пользователя."""
    if get_platform() != "telegram":
        ensure_browser_available()
    hh_client = create_client()
    try:
        resumes = hh_client.get_my_resumes()
    finally:
        hh_client.stop()
    return {"resumes": resumes}
