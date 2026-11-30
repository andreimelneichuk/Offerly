"""Подключение к SQLite, безопасный контекстный менеджер и перевод ошибок БД в понятный текст."""
from contextlib import contextmanager
import os
import sqlite3
import sys
from typing import Iterator, Tuple

from src.core.contacts import contact_types
from src.core.errors import classify_error_category
from src.core.paths import get_app_data_dir

APP_DB_PATH = os.getenv("HH_DB_PATH", os.path.join(get_app_data_dir(), "jobs.db"))
DB_BUSY_TIMEOUT_SEC = 30.0


def get_db_path() -> str:
    """Возвращает актуальный путь к БД (учитывает подмену database.DB_PATH в тестах)."""
    db_mod = sys.modules.get("src.db.database")
    if db_mod is not None and hasattr(db_mod, "DB_PATH"):
        return db_mod.DB_PATH
    return APP_DB_PATH


def _connect() -> sqlite3.Connection:
    """Открывает соединение с БД с ожиданием блокировки.

    Пайплайн пишет в БД из фонового потока параллельно с запросами UI — без таймаута
    конкурирующая запись сразу падает с "database is locked".
    """
    conn = sqlite3.connect(get_db_path(), timeout=DB_BUSY_TIMEOUT_SEC)
    conn.row_factory = sqlite3.Row
    # Правила разбора контактов и категорий ошибок одни на Python: SQL-фильтр и карточки не расходятся
    conn.create_function("contact_types", 2, lambda raw, source: "," + ",".join(contact_types(raw, source)) + ",")
    conn.create_function("error_category", 2, classify_error_category)
    return conn


@contextmanager
def db_session() -> Iterator[sqlite3.Connection]:
    """Открывает соединение с SQLite и гарантированно закрывает его даже при исключении."""
    conn = _connect()
    try:
        yield conn
    except Exception:
        try:
            conn.rollback()
        except sqlite3.Error:
            pass
        raise
    finally:
        conn.close()


def format_db_error(exc: BaseException) -> Tuple[int, str]:
    """Переводит техническую ошибку SQLite в (HTTP-код, понятное пользователю сообщение)."""
    msg = str(exc or "").lower()
    if "locked" in msg or "busy" in msg:
        return 503, "База данных временно занята другой операцией — повторите через пару секунд."
    if "readonly" in msg or "read-only" in msg or "permission" in msg:
        return 500, "Нет прав на запись в базу данных. Проверьте права доступа к папке данных приложения."
    if "full" in msg or "no space" in msg or "disk i/o" in msg:
        return 507, "Не удалось сохранить данные: недостаточно места на диске или сбой записи."
    if "malformed" in msg or "not a database" in msg or "corrupt" in msg:
        return 500, "Файл локальной базы данных повреждён. Сделайте копию jobs.db и перезапустите приложение."
    return 500, "Ошибка локальной базы данных — подробности записаны в журнал приложения."
