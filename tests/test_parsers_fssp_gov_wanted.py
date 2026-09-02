"""Тесты парсера fssp.gov.ru/iss/wanted."""

from __future__ import annotations

from datetime import date

import pytest

from mcp_fssp.errors import ParseError
from mcp_fssp.parsers.fssp_gov_wanted import parse_wanted_response, unwrap_jsonp


class TestUnwrapJsonp:
    def test_plain_json(self) -> None:
        payload = unwrap_jsonp('{"data": [], "err": null}')
        assert payload["data"] == []

    def test_jsonp_callback(self) -> None:
        raw = 'jQuery123({"data": [], "err": null});'
        payload = unwrap_jsonp(raw)
        assert payload["data"] == []


class TestParseWantedResponse:
    def test_happy_path(self) -> None:
        payload = {
            "data": [
                {
                    "wanted_number": "13301/77/44/25",
                    "wanted_date": "12.02.2025",
                    "ip_number": "293775/24/77044-ИП",
                    "ip_date": "14.10.2024",
                    "debtor_name": "ИВАНОВА МАРИНА АЛЕКСЕЕВНА",
                    "debtor_birth_date": "25.06.1988",
                    "department": "СМО по ИДРЗ",
                    "department_address": "г. Москва",
                    "department_phone": "+7 495 000-00-00",
                }
            ],
            "err": None,
        }
        resp = parse_wanted_response(
            payload,
            query={"fio": "Иванова Марина", "birth_date": date(1988, 6, 25)},
        )
        assert resp.wanted is True
        assert resp.found == 1
        assert resp.not_found is False
        assert resp.records[0].search_case_number == "13301/77/44/25"
        assert resp.records[0].proceeding_id == "293775/24/77044-ИП"
        assert resp.source == "fssp_gov"

    def test_empty(self) -> None:
        resp = parse_wanted_response(
            {"data": [], "err": None},
            query={"fio": "Иванов Иван", "birth_date": date(1990, 1, 15)},
        )
        assert resp.wanted is False
        assert resp.found == 0
        assert resp.not_found is True

    def test_parser_api_format(self) -> None:
        payload = {
            "success": 1,
            "result": [
                {
                    "search_title": "13301/77/44/25",
                    "search_date": "2025-02-12",
                    "process_title": "293775/24/77044-ИП",
                    "process_date": "2024-10-14",
                    "debtor_name": "ИВАНОВА МАРИНА",
                    "debtor_dob": "1988-06-25",
                    "department_title": "СМО",
                }
            ],
        }
        resp = parse_wanted_response(
            payload,
            query={"fio": "Иванова Марина", "birth_date": date(1988, 6, 25)},
        )
        assert resp.found == 1

    def test_fssp_error(self) -> None:
        with pytest.raises(ParseError, match="капч"):
            parse_wanted_response(
                {"err": "Неверно указан код с картинки (капча)"},
                query={"fio": "X", "birth_date": date(1990, 1, 1)},
            )
