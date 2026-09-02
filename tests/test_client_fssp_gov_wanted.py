"""Тесты FsspGovWantedClient через respx."""

from __future__ import annotations

from datetime import date

import httpx
import pytest
import respx

from mcp_fssp.clients.fssp_gov_wanted import FsspGovWantedClient
from mcp_fssp.constants import FSSP_GOV_CAPTCHA_URL, FSSP_GOV_WANTED_AJAX_URL
from mcp_fssp.errors import (
    CaptchaFailedError,
    ProviderUnavailableError,
    ValidationError,
)


class _FixedCaptcha:
    async def solve(self, image_bytes: bytes) -> str:
        return "abcd1"


def _make_client(damia_config, monkeypatch: pytest.MonkeyPatch) -> FsspGovWantedClient:
    monkeypatch.setenv("MCP_FSSP_WANTED_TEST_CAPTCHA", "")
    return FsspGovWantedClient(damia_config, captcha_solver=_FixedCaptcha())


class TestCheckDebtorWanted:
    @pytest.mark.asyncio
    async def test_happy_path(self, damia_config, monkeypatch) -> None:
        client = _make_client(damia_config, monkeypatch)
        with respx.mock(assert_all_called=False) as mock:
            mock.get(FSSP_GOV_CAPTCHA_URL).mock(
                return_value=httpx.Response(200, content=b"fake-captcha-image")
            )
            route = mock.get(FSSP_GOV_WANTED_AJAX_URL).mock(
                return_value=httpx.Response(
                    200,
                    json={
                        "data": [
                            {
                                "wanted_number": "13301/77/44/25",
                                "wanted_date": "12.02.2025",
                                "ip_number": "293775/24/77044-ИП",
                                "debtor_name": "ИВАНОВ ИВАН ИВАНОВИЧ",
                                "debtor_birth_date": "15.01.1990",
                                "department": "Тверской РОСП",
                            }
                        ],
                        "err": None,
                    },
                )
            )
            resp = await client.check_debtor_wanted(
                fio="Иванов Иван Иванович",
                birth_date=date(1990, 1, 15),
            )
            assert resp.wanted is True
            assert resp.found == 1
            assert route.called
            req = route.calls.last.request
            assert "system=wanted" in str(req.url)
            assert "is%5Blast_name%5D=%D0%98%D0%B2%D0%B0%D0%BD%D0%BE%D0%B2" in str(req.url)
            assert "is%5Bdate%5D=15.01.1990" in str(req.url)
            assert "code=abcd1" in str(req.url)

    @pytest.mark.asyncio
    async def test_empty(self, damia_config, monkeypatch) -> None:
        client = _make_client(damia_config, monkeypatch)
        with respx.mock(assert_all_called=False) as mock:
            mock.get(FSSP_GOV_CAPTCHA_URL).mock(
                return_value=httpx.Response(200, content=b"img")
            )
            mock.get(FSSP_GOV_WANTED_AJAX_URL).mock(
                return_value=httpx.Response(200, json={"data": [], "err": None})
            )
            resp = await client.check_debtor_wanted(
                fio="Иванов Иван", birth_date="1990-01-15"
            )
            assert resp.wanted is False
            assert resp.not_found is True

    @pytest.mark.asyncio
    async def test_validation_error_no_http(self, damia_config, monkeypatch) -> None:
        client = _make_client(damia_config, monkeypatch)
        with respx.mock(assert_all_called=False) as mock:
            route = mock.get(FSSP_GOV_WANTED_AJAX_URL).mock(
                return_value=httpx.Response(200, json={"data": []})
            )
            with pytest.raises(ValidationError):
                await client.check_debtor_wanted(fio="X", birth_date="1990-01-15")
            assert not route.called

    @pytest.mark.asyncio
    async def test_429_rate_limited(self, damia_config, monkeypatch) -> None:
        client = _make_client(damia_config, monkeypatch)
        with respx.mock(assert_all_called=False) as mock:
            mock.get(FSSP_GOV_CAPTCHA_URL).mock(
                return_value=httpx.Response(200, content=b"img")
            )
            mock.get(FSSP_GOV_WANTED_AJAX_URL).mock(
                return_value=httpx.Response(429, text="Too Many Requests")
            )
            with pytest.raises(ProviderUnavailableError):
                await client.check_debtor_wanted(
                    fio="Иванов Иван", birth_date=date(1990, 1, 15)
                )

    @pytest.mark.asyncio
    async def test_timeout(self, damia_config, monkeypatch) -> None:
        client = _make_client(damia_config, monkeypatch)
        with respx.mock(assert_all_called=False) as mock:
            mock.get(FSSP_GOV_CAPTCHA_URL).mock(
                return_value=httpx.Response(200, content=b"img")
            )
            mock.get(FSSP_GOV_WANTED_AJAX_URL).mock(
                side_effect=httpx.TimeoutException("timed out")
            )
            with pytest.raises(ProviderUnavailableError):
                await client.check_debtor_wanted(
                    fio="Иванов Иван", birth_date=date(1990, 1, 15)
                )

    @pytest.mark.asyncio
    async def test_captcha_missing_solver(self, damia_config, monkeypatch) -> None:
        monkeypatch.delenv("MCP_FSSP_WANTED_TEST_CAPTCHA", raising=False)
        monkeypatch.delenv("MCP_FSSP_CAPTCHA_API_KEY", raising=False)
        client = FsspGovWantedClient(damia_config)
        with respx.mock(assert_all_called=False) as mock:
            mock.get(FSSP_GOV_CAPTCHA_URL).mock(
                return_value=httpx.Response(200, content=b"img")
            )
            with pytest.raises(CaptchaFailedError):
                await client.check_debtor_wanted(
                    fio="Иванов Иван", birth_date=date(1990, 1, 15)
                )
