"""Обязательная тройка в ответах про человека: источник, дата, однофамилец."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import TypeVar

from pydantic import BaseModel

HOMONYM_WARNING_RU = (
    "Совпадение по имени не доказывает, что это тот самый человек "
    "(возможен однофамилец). Нужна проверка по документам."
)

REGISTRY_DATE_UNPUBLISHED_RU = "Реестр свою дату обновления не публикует."

FSSP_DEBTS_REGISTRY_RU = "Банк данных исполнительных производств ФССП России"
FSSP_DEBTS_URL = "https://fssp.gov.ru/iss/ip"

FSSP_WANTED_REGISTRY_RU = "Банк данных розыска должников ФССП России"
FSSP_WANTED_URL = "https://fssp.gov.ru/iss/wanted"

T = TypeVar("T", bound=BaseModel)

_MONTHS_RU = {
    1: "января",
    2: "февраля",
    3: "марта",
    4: "апреля",
    5: "мая",
    6: "июня",
    7: "июля",
    8: "августа",
    9: "сентября",
    10: "октября",
    11: "ноября",
    12: "декабря",
}


def format_queried_at_ru(when: datetime | str | None) -> str:
    if when is None:
        return "время запроса не сохранено"
    if isinstance(when, str):
        text = when.replace("Z", "+00:00")
        try:
            dt = datetime.fromisoformat(text)
        except ValueError:
            return when
    else:
        dt = when
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    dt = dt.astimezone(timezone.utc)
    return f"{dt.day} {_MONTHS_RU[dt.month]} {dt.year}, {dt:%H:%M} UTC"


def build_notice_ru(
    *,
    source_registry_ru: str,
    source_url: str,
    queried_at: datetime | str | None,
    data_as_of: str | None,
    has_match: bool,
    registry_date_note: str | None = None,
) -> str:
    when = format_queried_at_ru(queried_at)
    if data_as_of:
        registry_part = f"Данные перечня на {data_as_of}."
    elif registry_date_note:
        registry_part = f"Даты перечней: {registry_date_note}."
    else:
        registry_part = REGISTRY_DATE_UNPUBLISHED_RU
    text = (
        f"Запрошено в реестре «{source_registry_ru}» {when} "
        f"({source_url}). {registry_part}"
    )
    if has_match:
        text = f"{text} {HOMONYM_WARNING_RU}"
    return text


def attach_person_notice(
    response: T,
    *,
    source_registry_ru: str,
    source_url: str,
    data_as_of: str | None,
    has_match: bool,
) -> T:
    """Дописать тройку в конец ответа, не трогая старые поля."""
    queried_at = getattr(response, "fetched_at", None)
    return response.model_copy(
        update={
            "source_registry_ru": source_registry_ru,
            "source_url": source_url,
            "data_as_of": data_as_of,
            "data_as_of_note_ru": (
                None if data_as_of else REGISTRY_DATE_UNPUBLISHED_RU
            ),
            "homonym_warning_ru": HOMONYM_WARNING_RU if has_match else None,
            "notice_ru": build_notice_ru(
                source_registry_ru=source_registry_ru,
                source_url=source_url,
                queried_at=queried_at,
                data_as_of=data_as_of,
                has_match=has_match,
            ),
        }
    )
