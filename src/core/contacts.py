"""Типы контактов вакансии: определяются по тому, что реально лежит в контактах, а не по заявленному площадкой."""
import json
from typing import Any, Dict, List, Optional

APPLYABLE_SOURCES = ("hh", "hirify")
APPLY_SUPPORTED = True
CONTACT_KEYS = ("telegram", "emails", "links", "phones")
# Порядок — как в фильтре и на карточке вакансии
CONTACT_TYPES = ("direct", "telegram", "email", "link", "phone", "hidden", "none")
_LIST_TYPES = (("telegram", "telegram"), ("email", "emails"), ("link", "links"), ("phone", "phones"))


def normalize_contacts(contacts: Dict[str, Any], source: Optional[str]) -> Dict[str, Any]:
    """Приводит сохранённые контакты к текущим правилам: записи в базе переживают смену логики."""
    contacts = dict(contacts)
    is_telegram = bool(source and str(source).startswith("tg:")) or bool(
        contacts.get("channel_username") or contacts.get("post_url")
    )
    # can_apply считаем заново: у старых записей флаг мог остаться от времён без прямого отклика
    direct = contacts.get("can_apply_directly", source == "hh")
    contacts["can_apply"] = bool(APPLY_SUPPORTED and source in APPLYABLE_SOURCES and direct and not is_telegram)
    # Контакта не видно и откликнуться нельзя: узнать, есть ли он, можно только раскрытием. Hirify ставит
    # %contact_placeholder% не всегда. Запись раскрытия без ключа phones — старая, там телефон терялся.
    empty = not any(contacts.get(key) for _, key in _LIST_TYPES)
    finally_empty = contacts.get("revealed") and "phones" in contacts
    if empty and not contacts["can_apply"] and not finally_empty and not is_telegram:
        contacts["hidden"] = True
    elif is_telegram:
        contacts["hidden"] = False
    return contacts


def _parse(raw: Optional[str]) -> Optional[Dict[str, Any]]:
    try:
        parsed = json.loads(raw) if raw else None
    except (TypeError, ValueError):
        return None
    return parsed if isinstance(parsed, dict) else None


def refresh_stored_contacts(raw: Optional[str], source: Optional[str]) -> Optional[str]:
    """Контакты из базы в виде JSON-строки после normalize_contacts; пустые и битые записи — как без контактов."""
    return json.dumps(normalize_contacts(_parse(raw) or {}, source), ensure_ascii=False)


def contact_types(raw: Optional[str], source: Optional[str]) -> List[str]:
    """Все способы связаться по вакансии; вакансия может относиться сразу к нескольким типам."""
    contacts = normalize_contacts(_parse(raw) or {}, source)
    found = {kind for kind, key in _LIST_TYPES if contacts.get(key)}
    if contacts["can_apply"]:
        found.add("direct")
    if contacts.get("hidden"):
        found.add("hidden")
    return [t for t in CONTACT_TYPES if t in found] or ["none"]
