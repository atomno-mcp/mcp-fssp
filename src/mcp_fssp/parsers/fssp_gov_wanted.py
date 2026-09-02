"""Парсер ответа банка розыска должников ФССП (fssp.gov.ru/iss/wanted).

Официальный web-сервис отдаёт JSON/JSONP через ``is.fssp.gov.ru/ajax_search``
с ``system=wanted``. Формат наблюдаемый (2026-04):

    {
        "data": [
            {
                "wanted_number": "13301/77/44/25",
                "wanted_date": "12.02.2025",
                "ip_number": "293775/24/77044-ИП",
                "ip_date": "14.10.2024",
                "debtor_name": "ИВАНОВА МАРИНА АЛЕКСЕЕВНА",
                "debtor_birth_date": "25.06.1988",
                "department": "СМО по ИДРЗ",
                "department_address": "г. Москва, ...",
                "department_phone": "+7 ..."
            }
        ],
        "err": null
    }

Провайдеры-агрегаторы (parser-api.com и др.) нормализуют те же поля под
другими ключами — см. ``_normalize_record``.
"""

from __future__ import annotations

import json
import re
from datetime import date, datetime, timezone
from typing import Any

from ..constants import PROVIDER_FSSP_GOV
from ..errors import ParseError
from ..schemas import DebtorWantedQueryEcho, DebtorWantedResponse, WantedRecord

_JSONP_PREFIX = re.compile(r"^[^(]+\(")
_JSONP_SUFFIX = re.compile(r"\)\s*;?\s*$")


def unwrap_jsonp(raw: str) -> dict[str, Any]:
    """Снять JSONP-обёртку ``jQuery123({...})`` → dict."""
    text = raw.strip()
    if text.startswith("{") or text.startswith("["):
        data = json.loads(text)
    else:
        text = _JSONP_PREFIX.sub("", text, count=1)
        text = _JSONP_SUFFIX.sub("", text)
        data = json.loads(text)
    if not isinstance(data, dict):
        raise ParseError(
            "Ответ ФССП (розыск) — JSON неожиданного типа (ожидался object).",
            details={"got_type": type(data).__name__},
        )
    return data


def _parse_date(value: Any) -> date | None:
    if value is None or value == "":
        return None
    if isinstance(value, date) and not isinstance(value, datetime):
        return value
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, str):
        for fmt in ("%d.%m.%Y", "%Y-%m-%d", "%d/%m/%Y"):
            try:
                return datetime.strptime(value.strip(), fmt).date()
            except ValueError:
                continue
    return None


def _normalize_record(item: dict[str, Any]) -> WantedRecord:
    search_number = (
        item.get("wanted_number")
        or item.get("search_title")
        or item.get("search_number")
        or item.get("rozysk_number")
        or ""
    )
    proceeding_id = (
        item.get("ip_number")
        or item.get("process_title")
        or item.get("proceeding_id")
        or item.get("nomer")
        or ""
    )
    debtor_name = (
        item.get("debtor_name")
        or item.get("name")
        or item.get("fio")
        or ""
    )
    if not search_number and not proceeding_id and not debtor_name:
        raise ParseError(
            "Запись розыска ФССП не содержит распознаваемых полей.",
            details={"item_keys": sorted(item.keys())},
        )

    return WantedRecord(
        search_case_number=str(search_number),
        search_date=_parse_date(
            item.get("wanted_date")
            or item.get("search_date")
            or item.get("rozysk_date")
        ),
        proceeding_id=str(proceeding_id),
        proceeding_date=_parse_date(
            item.get("ip_date") or item.get("process_date") or item.get("ip_rise_date")
        ),
        debtor_name=str(debtor_name),
        debtor_birth_date=_parse_date(
            item.get("debtor_birth_date")
            or item.get("birth_date")
            or item.get("debtor_dob")
        ),
        department_title=str(
            item.get("department")
            or item.get("department_title")
            or item.get("osp")
            or ""
        ),
        department_address=item.get("department_address") or item.get("osp_address"),
        department_phone=item.get("department_phone") or item.get("osp_phone"),
        fetched_at=datetime.now(tz=timezone.utc),
        source_provider=PROVIDER_FSSP_GOV,
    )


def _extract_rows(payload: dict[str, Any]) -> list[dict[str, Any]]:
    err = payload.get("err") or payload.get("error")
    if err:
        err_text = err if isinstance(err, str) else str(err)
        if "капч" in err_text.lower() or "captcha" in err_text.lower():
            raise ParseError(
                "ФССП отклонил запрос: неверная капча.",
                hint="Повторите запрос или настройте MCP_FSSP_CAPTCHA_API_KEY.",
                details={"fssp_error": err_text},
            )
        raise ParseError(
            f"ФССП вернула ошибку: {err_text}.",
            details={"fssp_error": err_text},
        )

    if payload.get("success") == 0:
        return []

    rows = payload.get("data")
    if rows is None and isinstance(payload.get("result"), list):
        rows = payload["result"]
    if rows is None:
        status = payload.get("status")
        if isinstance(status, str) and (
            "не найден" in status.lower() or "ничего" in status.lower()
        ):
            return []
        raise ParseError(
            "В ответе ФССП (розыск) не найдено поле 'data' или 'result'.",
            details={"top_keys": sorted(payload.keys())},
        )
    if not isinstance(rows, list):
        raise ParseError(
            "Поле 'data' в ответе ФССП должно быть массивом.",
            details={"data_type": type(rows).__name__},
        )
    return [row for row in rows if isinstance(row, dict)]


def parse_wanted_response(
    payload: dict[str, Any],
    *,
    query: dict[str, Any],
) -> DebtorWantedResponse:
    """Распарсить ответ поиска в розыске должников."""
    rows = _extract_rows(payload)
    records = [_normalize_record(row) for row in rows]
    return DebtorWantedResponse(
        query=DebtorWantedQueryEcho(
            fio=query.get("fio"),
            birth_date=query.get("birth_date"),
        ),
        wanted=len(records) > 0,
        found=len(records),
        not_found=len(records) == 0,
        records=records,
        source=PROVIDER_FSSP_GOV,
        source_url="https://fssp.gov.ru/iss/wanted",
    )
