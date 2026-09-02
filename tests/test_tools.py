"""Интеграционные тесты на уровне tools (`tools/*.py`).

Прогоняют end-to-end: tool → ServiceContext → DamiaProvider → respx-мок.
Проверяют что в audit-DB пишется правильный лог.
"""

from __future__ import annotations

import httpx
import pytest
import respx

from mcp_fssp.audit_db import AuditDb
from mcp_fssp.constants import DAMIA_BASE_URL, FSSP_GOV_CAPTCHA_URL, FSSP_GOV_WANTED_AJAX_URL
from mcp_fssp.context import ServiceContext
from mcp_fssp.errors import AuthFailedError, ValidationError
from mcp_fssp.providers.damia import DamiaProvider
from mcp_fssp.tools import (
    check_debtor_wanted,
    check_individual_debts,
    check_legal_entity_debts,
    get_proceeding_details,
)


@pytest.fixture
def damia_ctx(damia_config, audit_db: AuditDb) -> ServiceContext:
    provider = DamiaProvider(damia_config)
    return ServiceContext(config=damia_config, audit=audit_db, provider=provider)


class TestCheckIndividualDebts:
    @pytest.mark.asyncio
    async def test_happy_path_logs_to_audit(self, damia_ctx: ServiceContext) -> None:
        with respx.mock(assert_all_called=False) as mock:
            mock.get(DAMIA_BASE_URL).mock(
                return_value=httpx.Response(
                    200,
                    json={
                        "Петров Пётр": {
                            "ip": [
                                {
                                    "nomer": "9/9/9-ИП",
                                    "predmet": "Алименты",
                                    "summa": "1000",
                                    "isporg": "x",
                                }
                            ]
                        }
                    },
                )
            )
            r = await check_individual_debts(
                damia_ctx, fio="Петров Пётр", birth_date="1990-01-15"
            )
            assert r.found == 1
            assert r.source == "damia"
            assert r.source_registry_ru == "Банк данных исполнительных производств ФССП России"
            assert r.source_url == "https://fssp.gov.ru/iss/ip"
            assert r.data_as_of is None
            assert r.data_as_of_note_ru is not None and "не публикует" in r.data_as_of_note_ru
            assert r.homonym_warning_ru is not None
            assert "однофамилец" in r.notice_ru
            assert "Запрошено в реестре" in r.notice_ru
            assert "UTC" in r.notice_ru
            assert "не публикует" in r.notice_ru
            keys = list(r.model_dump())
            assert keys[:6] == [
                "query",
                "found",
                "not_found",
                "proceedings",
                "fetched_at",
                "source",
            ]
            count = await damia_ctx.audit.count()
            assert count == 1

    @pytest.mark.asyncio
    async def test_no_match_has_source_and_date_without_homonym(
        self, damia_ctx: ServiceContext
    ) -> None:
        with respx.mock(assert_all_called=False) as mock:
            mock.get(DAMIA_BASE_URL).mock(
                return_value=httpx.Response(200, json={"status": "Ничего не найдено"})
            )
            r = await check_individual_debts(
                damia_ctx, fio="Петров Пётр", birth_date="1990-01-15"
            )
            assert r.found == 0
            assert r.source_url == "https://fssp.gov.ru/iss/ip"
            assert r.data_as_of is None
            assert "не публикует" in (r.data_as_of_note_ru or "")
            assert r.homonym_warning_ru is None
            assert "однофамилец" not in (r.notice_ru or "")
            assert "Запрошено в реестре" in (r.notice_ru or "")
            assert "не публикует" in (r.notice_ru or "")

    @pytest.mark.asyncio
    async def test_validation_error_logs_too(self, damia_ctx: ServiceContext) -> None:
        # Невалидный ФИО — должен бросить ДО HTTP. Но проверим что ошибка
        # пробрасывается. Лога не будет, потому что ошибка ДО старта таймера.
        with pytest.raises(ValidationError):
            await check_individual_debts(
                damia_ctx, fio="X", birth_date="1990-01-15"
            )

    @pytest.mark.asyncio
    async def test_provider_error_logs(self, damia_ctx: ServiceContext) -> None:
        with respx.mock(assert_all_called=False) as mock:
            mock.get(DAMIA_BASE_URL).mock(
                return_value=httpx.Response(401, text="bad token")
            )
            with pytest.raises(AuthFailedError):
                await check_individual_debts(
                    damia_ctx, fio="Петров Пётр", birth_date="1990-01-15"
                )
            count = await damia_ctx.audit.count()
            assert count == 1


class TestCheckLegalEntityDebts:
    @pytest.mark.asyncio
    async def test_inn(self, damia_ctx: ServiceContext) -> None:
        with respx.mock(assert_all_called=False) as mock:
            mock.get(DAMIA_BASE_URL).mock(
                return_value=httpx.Response(200, json={"ip": []})
            )
            r = await check_legal_entity_debts(damia_ctx, inn="7707083893")
            assert r.found == 0
            assert r.query.inn == "7707083893"

    @pytest.mark.asyncio
    async def test_ogrn(self, damia_ctx: ServiceContext) -> None:
        with respx.mock(assert_all_called=False) as mock:
            mock.get(DAMIA_BASE_URL).mock(
                return_value=httpx.Response(200, json={"ip": []})
            )
            r = await check_legal_entity_debts(damia_ctx, ogrn="1027700132195")
            assert r.query.ogrn == "1027700132195"

    @pytest.mark.asyncio
    async def test_neither(self, damia_ctx: ServiceContext) -> None:
        with pytest.raises(ValidationError):
            await check_legal_entity_debts(damia_ctx)

    @pytest.mark.asyncio
    async def test_invalid_inn(self, damia_ctx: ServiceContext) -> None:
        with pytest.raises(ValidationError):
            await check_legal_entity_debts(damia_ctx, inn="123")


class TestCheckDebtorWanted:
    @pytest.mark.asyncio
    async def test_happy_path_logs_to_audit(
        self, damia_ctx: ServiceContext, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from mcp_fssp.clients.fssp_gov_wanted import FsspGovWantedClient

        class _Solver:
            async def solve(self, image_bytes: bytes) -> str:
                return "test"

        monkeypatch.setattr(
            FsspGovWantedClient,
            "_default_captcha_solver",
            lambda self: _Solver(),
        )
        with respx.mock(assert_all_called=False) as mock:
            mock.get(FSSP_GOV_CAPTCHA_URL).mock(
                return_value=httpx.Response(200, content=b"img")
            )
            mock.get(FSSP_GOV_WANTED_AJAX_URL).mock(
                return_value=httpx.Response(
                    200,
                    json={
                        "data": [
                            {
                                "wanted_number": "1/1/1",
                                "ip_number": "9/9/9-ИП",
                                "debtor_name": "ПЕТРОВ ПЁТР",
                                "department": "x",
                            }
                        ],
                        "err": None,
                    },
                )
            )
            r = await check_debtor_wanted(
                damia_ctx, fio="Петров Пётр", birth_date="1990-01-15"
            )
            assert r.wanted is True
            assert r.found == 1
            assert r.source_url == "https://fssp.gov.ru/iss/wanted"
            assert r.source_registry_ru == "Банк данных розыска должников ФССП России"
            assert r.data_as_of is None
            assert r.homonym_warning_ru is not None
            assert "однофамилец" in (r.notice_ru or "")
            assert "Запрошено в реестре" in (r.notice_ru or "")
            assert "не публикует" in (r.notice_ru or "")
            count = await damia_ctx.audit.count()
            assert count == 1


class TestGetProceedingDetails:
    @pytest.mark.asyncio
    async def test_happy(self, damia_ctx: ServiceContext) -> None:
        with respx.mock(assert_all_called=False) as mock:
            mock.get(DAMIA_BASE_URL).mock(
                return_value=httpx.Response(
                    200,
                    json={
                        "1/1/1-ИП": {
                            "ip": [
                                {
                                    "nomer": "1/1/1-ИП",
                                    "predmet": "x",
                                    "summa": "100",
                                    "isporg": "x",
                                }
                            ]
                        }
                    },
                )
            )
            r = await get_proceeding_details(damia_ctx, proceeding_id="1/1/1-ИП")
            assert r.proceeding.id == "1/1/1-ИП"

    @pytest.mark.asyncio
    async def test_invalid_format(self, damia_ctx: ServiceContext) -> None:
        with pytest.raises(ValidationError):
            await get_proceeding_details(damia_ctx, proceeding_id="not-a-valid-id")
