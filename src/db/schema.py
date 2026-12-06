"""Инициализация схемы SQLite, миграции колонок и слияние баз данных."""
import json
import os
import shutil
import sqlite3
from datetime import datetime
from typing import Optional

from src.core.config import Config
from src.core.paths import get_bundle_dir

from .connection import get_db_path
from .settings import set_primary_provider
from .defaults import (
    DEAD_MODELS,
    DEFAULT_PROVIDERS,
    DEFAULT_SYSTEM_PROMPT,
    REMOVED_PROVIDERS,
    _env_provider_keys,
    _parse_keys_field,
    is_dead_model,
)


def _init_default_providers(cursor):
    """Инициализирует дефолтные провайдеры; ключи новой строки берутся из старых записей app_config, иначе из .env."""
    placeholders = ",".join("?" * len(REMOVED_PROVIDERS))
    cursor.execute(f"DELETE FROM providers_config WHERE is_custom = 0 AND id IN ({placeholders})", REMOVED_PROVIDERS)
    cursor.execute(f"DELETE FROM provider_models WHERE provider IN ({placeholders})", REMOVED_PROVIDERS)

    global_temp = 0.2
    try:
        cursor.execute("SELECT value FROM system_settings WHERE key = 'temperature'")
        t_row = cursor.fetchone()
        if t_row and t_row[0]:
            global_temp = float(t_row[0])
    except Exception:
        pass

    for prov in DEFAULT_PROVIDERS:
        p_id = prov["id"]
        cursor.execute("SELECT id, api_keys, active_model, get_key_url, description, base_url FROM providers_config WHERE id = ?", (p_id,))
        row = cursor.fetchone()
        if not row:
            keys_list = []
            for lk in prov["legacy_key_names"]:
                cursor.execute("SELECT value FROM app_config WHERE key = ?", (lk,))
                r = cursor.fetchone()
                if r and r[0]:
                    keys_list.extend(_parse_keys_field(r[0]))
            final_keys = _parse_keys_field(keys_list or _env_provider_keys(prov))

            # Проверяем модель в app_config
            cursor.execute("SELECT value FROM app_config WHERE key = ?", (prov["legacy_model_name"],))
            mr = cursor.fetchone()
            active_model = mr[0].strip() if (mr and mr[0] and mr[0].strip()) else prov["active_model"]

            cursor.execute("""
                INSERT INTO providers_config (
                    id, name, protocol, base_url, api_keys, active_model, temperature, is_enabled, is_custom, description, get_key_url, metadata
                ) VALUES (?, ?, ?, ?, ?, ?, ?, 1, 0, ?, ?, '{}')
            """, (
                p_id, prov["name"], prov["protocol"], prov["base_url"],
                json.dumps(final_keys), active_model, global_temp,
                prov["description"], prov["get_key_url"]
            ))
        else:
            cur_keys, cur_model, cur_url, cur_desc, cur_base = row[1], row[2], row[3], row[4], row[5]
            existing_keys = _parse_keys_field(cur_keys)
            updates = []
            params = []
            # Очищаем поврежденные ключи (например, если в базе были кавычки/скобки)
            if existing_keys:
                cleaned_json = json.dumps(existing_keys)
                if cur_keys != cleaned_json:
                    updates.append("api_keys = ?")
                    params.append(cleaned_json)

            if not cur_url and prov["get_key_url"]:
                updates.append("get_key_url = ?")
                params.append(prov["get_key_url"])
            if prov["description"] and (not cur_desc or cur_desc != prov["description"]):
                updates.append("description = ?")
                params.append(prov["description"])
            # Адрес API встроенного провайдера задаётся в коде и в интерфейсе не меняется
            if (cur_base or "") != prov["base_url"]:
                updates.append("base_url = ?")
                params.append(prov["base_url"])
            if not cur_model or is_dead_model(p_id, cur_model):
                updates.append("active_model = ?")
                params.append(prov["active_model"])
            dead = sorted(DEAD_MODELS.get(p_id, ()))
            if dead:
                cursor.execute(
                    f"DELETE FROM provider_models WHERE provider = ? AND model_id IN ({','.join('?' * len(dead))})",
                    (p_id, *dead)
                )
            if updates:
                params.append(p_id)
                cursor.execute(f"UPDATE providers_config SET {', '.join(updates)} WHERE id = ?", tuple(params))

def _normalize_primary_provider(cursor, value: str) -> Optional[str]:
    pid = (value or "").strip().lower()
    if pid == "google":
        pid = "gemini"
    elif pid == "openai":
        cursor.execute("SELECT value FROM app_config WHERE key = 'openai_provider_preset'")
        r = cursor.fetchone()
        pid = (r[0] if r and r[0] else "") or Config.OPENAI_PROVIDER_PRESET or "groq"
    cursor.execute("SELECT 1 FROM providers_config WHERE id = ?", (pid,))
    return pid if cursor.fetchone() else None

def init_db():
    """Инициализирует базу данных SQLite и создает таблицы, если они не существуют."""
    os.makedirs(os.path.dirname(os.path.abspath(get_db_path())), exist_ok=True)
    conn = sqlite3.connect(get_db_path(), timeout=30.0)
    try:
        cursor = conn.cursor()
        cursor.execute("PRAGMA journal_mode=WAL")
        cursor.execute("PRAGMA busy_timeout=30000")
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS processed_vacancies (
                id TEXT PRIMARY KEY,
                title TEXT NOT NULL,
                company TEXT NOT NULL,
                status TEXT NOT NULL,
                match_score INTEGER,
                analysis_reason TEXT,
                cover_letter TEXT,
                questions_data TEXT,
                applied_resume_id TEXT,
                applied_resume_title TEXT,
                scores_data TEXT,
                analyzed_by_provider TEXT,
                analyzed_by_model TEXT,
                salary TEXT,
                logo_url TEXT,
                source TEXT,
                contacts TEXT,
                processed_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)
        # Миграция: проверяем наличие колонок questions_data, applied_resume_id, applied_resume_title, scores_data, analyzed_by_provider, analyzed_by_model
        cursor.execute("PRAGMA table_info(processed_vacancies)")
        columns = [col[1] for col in cursor.fetchall()]
        if "questions_data" not in columns:
            cursor.execute("ALTER TABLE processed_vacancies ADD COLUMN questions_data TEXT")
        if "applied_resume_id" not in columns:
            cursor.execute("ALTER TABLE processed_vacancies ADD COLUMN applied_resume_id TEXT")
        if "applied_resume_title" not in columns:
            cursor.execute("ALTER TABLE processed_vacancies ADD COLUMN applied_resume_title TEXT")
        if "scores_data" not in columns:
            cursor.execute("ALTER TABLE processed_vacancies ADD COLUMN scores_data TEXT")
        if "analyzed_by_provider" not in columns:
            cursor.execute("ALTER TABLE processed_vacancies ADD COLUMN analyzed_by_provider TEXT")
        if "analyzed_by_model" not in columns:
            cursor.execute("ALTER TABLE processed_vacancies ADD COLUMN analyzed_by_model TEXT")
        if "salary" not in columns:
            cursor.execute("ALTER TABLE processed_vacancies ADD COLUMN salary TEXT")
        if "logo_url" not in columns:
            cursor.execute("ALTER TABLE processed_vacancies ADD COLUMN logo_url TEXT")
        if "source" not in columns:
            cursor.execute("ALTER TABLE processed_vacancies ADD COLUMN source TEXT")
        if "contacts" not in columns:
            cursor.execute("ALTER TABLE processed_vacancies ADD COLUMN contacts TEXT")

        cursor.execute("""
            CREATE TABLE IF NOT EXISTS app_config (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS system_settings (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS user_profile_answers (
                key TEXT PRIMARY KEY,
                question_hint TEXT NOT NULL,
                answer TEXT NOT NULL,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS tailored_resumes (
                vacancy_id TEXT PRIMARY KEY,
                base_resume_id TEXT NOT NULL,
                base_hash TEXT NOT NULL,
                data_json TEXT NOT NULL,
                markdown TEXT NOT NULL,
                edited BOOLEAN DEFAULT 0,
                provider TEXT,
                model TEXT,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS resume_facts (
                key TEXT PRIMARY KEY,
                requirement TEXT NOT NULL,
                question TEXT NOT NULL,
                answer TEXT NOT NULL,
                has_experience BOOLEAN DEFAULT 0,
                where_id TEXT,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS provider_models (
                id TEXT PRIMARY KEY,
                provider TEXT NOT NULL,
                model_id TEXT NOT NULL,
                display_name TEXT NOT NULL,
                description TEXT DEFAULT '',
                context_window INTEGER DEFAULT 0,
                is_free BOOLEAN DEFAULT 0,
                is_default BOOLEAN DEFAULT 0,
                last_synced TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS providers_config (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                protocol TEXT NOT NULL,
                base_url TEXT DEFAULT '',
                api_keys TEXT DEFAULT '[]',
                active_model TEXT DEFAULT '',
                temperature REAL DEFAULT 0.2,
                is_enabled BOOLEAN DEFAULT 1,
                is_custom BOOLEAN DEFAULT 0,
                description TEXT DEFAULT '',
                get_key_url TEXT DEFAULT '',
                metadata TEXT DEFAULT '{}',
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS telegram_channels (
                id TEXT PRIMARY KEY,
                title TEXT NOT NULL DEFAULT '',
                url TEXT NOT NULL DEFAULT '',
                avatar_url TEXT DEFAULT '',
                is_enabled BOOLEAN DEFAULT 1,
                last_post_id INTEGER DEFAULT 0,
                last_scanned_at TIMESTAMP,
                posts_found INTEGER DEFAULT 0,
                vacancies_matched INTEGER DEFAULT 0,
                last_error TEXT DEFAULT '',
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS cached_resumes (
                id TEXT PRIMARY KEY,
                platform TEXT NOT NULL,
                title TEXT NOT NULL,
                data_json TEXT NOT NULL DEFAULT '{}',
                text TEXT NOT NULL DEFAULT '',
                is_manual BOOLEAN DEFAULT 0,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_status ON processed_vacancies(status)")
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_processed_at ON processed_vacancies(processed_at)")
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_provider_models_provider ON provider_models(provider)")
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_providers_config_custom ON providers_config(is_custom)")
    
        # Инициализация дефолтных системных настроек, если они еще не созданы
        default_settings = {
            "system_prompt": DEFAULT_SYSTEM_PROMPT,
            "fallback_enabled": "true",
            "temperature": "0.2"
        }
        for k, v in default_settings.items():
            cursor.execute("SELECT 1 FROM system_settings WHERE key = ?", (k,))
            if not cursor.fetchone():
                cursor.execute("INSERT INTO system_settings (key, value) VALUES (?, ?)", (k, v))

        # Проверяем, содержит ли сохраненный промпт актуальные правила и шкалы
        cursor.execute("SELECT value FROM system_settings WHERE key = 'system_prompt'")
        current_prompt_row = cursor.fetchone()
        if current_prompt_row:
            current_prompt = current_prompt_row[0] or ""
            if "stack_score" not in current_prompt or "format_score" not in current_prompt or "ПРАВИЛА СОПРОВОДИТЕЛЬНОГО ПИСЬМА" not in current_prompt or "{candidate_name}" not in current_prompt:
                cursor.execute("UPDATE system_settings SET value = ? WHERE key = 'system_prompt'", (DEFAULT_SYSTEM_PROMPT,))

        # Инициализация типовых профильных ответов
        default_profile_answers = [
            ("candidate_name", "Имя соискателя (если не указано в резюме)", ""),
            ("candidate_gender", "Пол соискателя (если не указано в резюме: Мужской или Женский)", ""),
            ("location_city", "Город проживания / Локация", ""),
            ("relocation_cities", "Города для переезда / релокации", ""),
            ("salary_min", "Зарплатные ожидания", ""),
            ("it_accreditation", "Критична ли IT-аккредитация работодателя?", "Нет, IT-аккредитация не критична"),
            ("test_task", "Готовность к выполнению тестового задания", "Да, готов выполнить адекватное тестовое задание (до 2-4 часов)"),
            ("work_format", "Формат работы", ""),
            ("employment_type", "Форма оформления", "ТК РФ, ИП, самозанятость или ГПХ")
        ]
        for key, hint, ans in default_profile_answers:
            cursor.execute("SELECT 1 FROM user_profile_answers WHERE key = ?", (key,))
            if not cursor.fetchone():
                cursor.execute("INSERT INTO user_profile_answers (key, question_hint, answer) VALUES (?, ?, ?)", (key, hint, ans))

        # Инициализация провайдеров
        _init_default_providers(cursor)

        # Раньше основной провайдер хранился отдельно (бывали "google" и "openai" + пресет) — переносим его в начало порядка
        cursor.execute("SELECT value FROM system_settings WHERE key = 'primary_provider'")
        row = cursor.fetchone()
        legacy_primary = _normalize_primary_provider(cursor, row[0]) if row else None
        cursor.execute("DELETE FROM system_settings WHERE key = 'primary_provider'")

        conn.commit()
    finally:
        conn.close()
    if legacy_primary:
        set_primary_provider(legacy_primary)

def merge_from_db(source_db_path: str, target_db_path: str = None) -> int:
    """
    Безопасно объединяет данные из другой БД SQLite в целевую БД приложения без перезаписи данных.
    Возвращает количество добавленных новых вакансий.
    """
    if not source_db_path or not os.path.exists(source_db_path):
        return 0
        
    target_path = target_db_path or get_db_path()
    if os.path.abspath(source_db_path) == os.path.abspath(target_path):
        return 0
        
    src_conn = sqlite3.connect(source_db_path)
    src_cur = src_conn.cursor()
    
    tgt_conn = sqlite3.connect(target_path)
    tgt_cur = tgt_conn.cursor()
    
    added_vacancies = 0
    try:
        # 1. Объединяем processed_vacancies
        src_cur.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='processed_vacancies'")
        if src_cur.fetchone():
            src_cur.execute("PRAGMA table_info(processed_vacancies)")
            src_cols = [c[1] for c in src_cur.fetchall()]
            
            src_cur.execute("SELECT * FROM processed_vacancies")
            rows = src_cur.fetchall()
            for r in rows:
                row_dict = dict(zip(src_cols, r))
                v_id = row_dict.get("id")
                if not v_id:
                    continue
                tgt_cur.execute("SELECT 1 FROM processed_vacancies WHERE id = ?", (v_id,))
                if not tgt_cur.fetchone():
                    tgt_cur.execute("""
                        INSERT INTO processed_vacancies (
                            id, title, company, status, match_score, analysis_reason, 
                            cover_letter, questions_data, applied_resume_id, applied_resume_title, 
                            scores_data, analyzed_by_provider, analyzed_by_model, salary, logo_url,
                            source, contacts, processed_at
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """, (
                        row_dict.get("id"),
                        row_dict.get("title", ""),
                        row_dict.get("company", ""),
                        row_dict.get("status", "new"),
                        row_dict.get("match_score", 0),
                        row_dict.get("analysis_reason"),
                        row_dict.get("cover_letter"),
                        row_dict.get("questions_data"),
                        row_dict.get("applied_resume_id"),
                        row_dict.get("applied_resume_title"),
                        row_dict.get("scores_data"),
                        row_dict.get("analyzed_by_provider"),
                        row_dict.get("analyzed_by_model"),
                        row_dict.get("salary"),
                        row_dict.get("logo_url"),
                        row_dict.get("source"),
                        row_dict.get("contacts"),
                        row_dict.get("processed_at") or datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                    ))
                    added_vacancies += 1
                    
        # 2. Объединяем app_config (если ключа нет в целевой БД)
        src_cur.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='app_config'")
        if src_cur.fetchone():
            src_cur.execute("SELECT key, value FROM app_config")
            for k, v in src_cur.fetchall():
                tgt_cur.execute("SELECT 1 FROM app_config WHERE key = ?", (k,))
                if not tgt_cur.fetchone():
                    tgt_cur.execute("INSERT INTO app_config (key, value) VALUES (?, ?)", (k, v))
                    
        # 3. Объединяем system_settings
        src_cur.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='system_settings'")
        if src_cur.fetchone():
            src_cur.execute("SELECT key, value FROM system_settings")
            for k, v in src_cur.fetchall():
                tgt_cur.execute("SELECT 1 FROM system_settings WHERE key = ?", (k,))
                if not tgt_cur.fetchone():
                    tgt_cur.execute("INSERT INTO system_settings (key, value) VALUES (?, ?)", (k, v))
                    
        # 4. Объединяем user_profile_answers
        src_cur.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='user_profile_answers'")
        if src_cur.fetchone():
            src_cur.execute("SELECT key, question_hint, answer FROM user_profile_answers")
            for k, qh, ans in src_cur.fetchall():
                tgt_cur.execute("SELECT 1 FROM user_profile_answers WHERE key = ?", (k,))
                if not tgt_cur.fetchone():
                    tgt_cur.execute("INSERT INTO user_profile_answers (key, question_hint, answer) VALUES (?, ?, ?)", (k, qh, ans))

        tgt_conn.commit()
    except Exception as e:
        tgt_conn.rollback()
        raise e
    finally:
        src_conn.close()
        tgt_conn.close()
        
    return added_vacancies
