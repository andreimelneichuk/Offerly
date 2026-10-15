"""Выбор площадки (hh.ru / Хабр Карьера) и создание соответствующего клиента."""
from typing import Optional

from src.db import database

PLATFORM_CONFIG_KEY = "platform"
PLATFORMS = {
    "hh": {"title": "hh.ru", "vacancy_url": "https://hh.ru/vacancy/{id}"},
    "habr": {"title": "Хабр Карьера", "vacancy_url": "https://career.habr.com/vacancies/{id}"},
}
DEFAULT_PLATFORM = "hh"


def get_platform() -> str:
    """Активная площадка из настроек; при неизвестном значении — hh."""
    value = (database.get_config_value(PLATFORM_CONFIG_KEY) or DEFAULT_PLATFORM).lower()
    return value if value in PLATFORMS else DEFAULT_PLATFORM


def client_class(platform: Optional[str] = None):
    """Класс клиента площадки (нужен для classmethod'ов вроде is_busy)."""
    if (platform or get_platform()) == "habr":
        from src.clients.habr import HabrCareerClient
        return HabrCareerClient
    from src.clients.browser import HHBrowserClient
    return HHBrowserClient


def create_client(platform: Optional[str] = None):
    """Новый клиент активной (или указанной) площадки с общим интерфейсом."""
    return client_class(platform)()
