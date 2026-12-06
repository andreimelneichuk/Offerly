"""Фасад слоя работы с БД: сохраняет полный публичный API src.db.database и переменную DB_PATH."""
from .connection import APP_DB_PATH, DB_BUSY_TIMEOUT_SEC, _connect, db_session, format_db_error, get_db_path
from .defaults import (
    DEAD_MODELS,
    DEFAULT_PROVIDERS,
    DEFAULT_SYSTEM_PROMPT,
    MASK_CHAR,
    REMOVED_PROVIDERS,
    _clean_key,
    _env_provider_keys,
    _parse_keys_field,
    _split_keys,
    is_dead_model,
    mask_api_key,
    resolve_masked_keys,
)
from .providers import (
    create_custom_provider,
    delete_custom_provider,
    get_all_providers_config,
    get_provider_config,
    get_provider_models,
    prune_provider_models,
    save_provider_config,
    save_provider_models,
    set_active_provider_model,
)
from .resumes import (
    delete_resume_fact,
    get_resume_facts,
    get_tailored_resume,
    resume_fact_key,
    save_resume_fact,
    save_tailored_resume,
    update_tailored_resume_markdown,
)
from .schema import (
    _init_default_providers,
    _normalize_primary_provider,
    init_db,
    merge_from_db,
)
from .settings import (
    delete_user_profile_answer,
    get_all_system_settings,
    get_config_value,
    get_primary_provider,
    get_provider_order,
    get_system_setting,
    get_user_profile_answers,
    reset_system_prompt_to_default,
    set_config_value,
    set_primary_provider,
    set_provider_order,
    set_system_setting,
    set_user_profile_answer,
)
from .telegram import (
    delete_cached_resume,
    delete_tg_channel,
    get_cached_resume,
    get_cached_resumes,
    get_tg_channel,
    list_tg_channels,
    normalize_channel_handle,
    save_cached_resume,
    set_tg_channel_enabled,
    update_tg_channel_scan_state,
    upsert_tg_channel,
)
from .vacancies import (
    PLATFORM_ID_PREFIXES,
    _NO_SALARY,
    _filter_clause,
    _merge_answers_into_questions,
    clean_salary,
    get_all_counts,
    get_all_processed,
    get_all_vacancies,
    get_contact_type_counts,
    get_error_category_counts,
    get_processed_count,
    get_processed_paginated,
    get_vacancy,
    is_vacancy_processed,
    save_processed_vacancy,
    save_vacancy,
    update_vacancy_contacts,
    update_vacancy_status,
    update_vacancy_user_data,
    vacancy_platform,
)

# Рабочий путь к БД (тесты подменяют database.DB_PATH на временный файл)
DB_PATH = APP_DB_PATH
