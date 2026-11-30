"""Выбор площадки (hh.ru / Хабр Карьера / Hirify) и создание соответствующего клиента."""
from typing import Optional, Type

from src.clients.base import JobPlatformClient
from src.db import database

PLATFORM_CONFIG_KEY = "platform"
PLATFORMS = {
    "hh": {"title": "hh.ru", "vacancy_url": "https://hh.ru/vacancy/{id}"},
    "habr": {"title": "Хабр Карьера", "vacancy_url": "https://career.habr.com/vacancies/{id}"},
    "hirify": {"title": "Hirify", "vacancy_url": "https://hirify.me/jobs/{id}"},
}
DEFAULT_PLATFORM = "hh"


def get_platform() -> str:
    """Активная площадка из настроек; при неизвестном значении — hh."""
    value = (database.get_config_value(PLATFORM_CONFIG_KEY) or DEFAULT_PLATFORM).lower()
    return value if value in PLATFORMS else DEFAULT_PLATFORM


def resume_config_key(platform: Optional[str] = None) -> str:
    """Ключ настройки выбранного резюме: у Hirify свои анкеты, их id не должны затирать выбор резюме hh.ru."""
    return "hirify_resume_id" if (platform or get_platform()) == "hirify" else "resume_id"


def client_class(platform: Optional[str] = None) -> Type[JobPlatformClient]:
    """Класс клиента площадки (нужен для classmethod'ов вроде is_busy)."""
    active = platform or get_platform()
    if active == "habr":
        from src.clients.habr import HabrCareerClient
        return HabrCareerClient
    if active == "hirify":
        from src.clients.hirify import HirifyClient
        return HirifyClient
    from src.clients.browser import HHBrowserClient
    return HHBrowserClient


def create_client(platform: Optional[str] = None) -> JobPlatformClient:
    """Новый клиент активной (или указанной) площадки с общим интерфейсом."""
    return client_class(platform)()
