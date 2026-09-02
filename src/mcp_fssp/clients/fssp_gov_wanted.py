"""Клиент банка розыска должников ФССП (fssp.gov.ru/iss/wanted).

Первоисточник — публичный web-сервис ``https://fssp.gov.ru/iss/wanted`` с
CAPTCHA. Программный доступ идёт через ``https://is.fssp.gov.ru/ajax_search``
(``system=wanted``), аналогично банку ИП ``/iss/ip``.

Официальный API ``api-ip.fssp.gov.ru`` отключён с 10.03.2022 — прямой scrape
единственный бесплатный канал; коммерческие провайдеры (Damia, parser-api.com)
оборачивают тот же источник.

CAPTCHA: для production нужен ``MCP_FSSP_CAPTCHA_API_KEY`` (CapSolver /
Anti-Captcha). Без ключа клиент вернёт ``CaptchaFailedError``.
"""

from __future__ import annotations

import json
import logging
import os
import time
from datetime import date
from typing import Any, Protocol

import httpx

from ..config import Config
from ..constants import (
    ENV_CAPTCHA_API_KEY,
    FSSP_GOV_CAPTCHA_URL,
    FSSP_GOV_WANTED_AJAX_URL,
    FSSP_GOV_WANTED_PAGE_URL,
)
from ..errors import CaptchaFailedError, ParseError, ProviderUnavailableError
from ..normalize import (
    format_birth_date_damia,
    fio_parts,
    normalize_fio,
    parse_birth_date,
)
from ..parsers.fssp_gov_wanted import parse_wanted_response, unwrap_jsonp
from ..schemas import DebtorWantedResponse

logger = logging.getLogger("mcp_fssp.clients.fssp_gov_wanted")


class CaptchaSolver(Protocol):
    async def solve(self, image_bytes: bytes) -> str: ...


class _TestCaptchaSolver:
    """Dev/test: фиксированный код из MCP_FSSP_WANTED_TEST_CAPTCHA."""

    def __init__(self, code: str) -> None:
        self._code = code

    async def solve(self, image_bytes: bytes) -> str:
        return self._code


class FsspGovWantedClient:
    """HTTP-клиент розыска должников через is.fssp.gov.ru."""

    name = "fssp_gov"

    def __init__(
        self,
        config: Config,
        *,
        captcha_solver: CaptchaSolver | None = None,
    ) -> None:
        self._config = config
        self._captcha_solver = captcha_solver

    def _make_client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(
            timeout=self._config.http_timeout_seconds,
            headers={
                "User-Agent": self._config.user_agent,
                "Referer": FSSP_GOV_WANTED_PAGE_URL,
                "Accept": "application/json, text/javascript, */*; q=0.01",
            },
            follow_redirects=True,
        )

    async def check_debtor_wanted(
        self,
        *,
        fio: str,
        birth_date: date | str,
    ) -> DebtorWantedResponse:
        normalized_fio = normalize_fio(fio)
        parsed_dob = (
            birth_date if isinstance(birth_date, date) else parse_birth_date(birth_date)
        )
        surname, first_name, patronymic = fio_parts(normalized_fio)

        async with self._make_client() as client:
            captcha_code, cookies = await self._fetch_captcha(client)
            params = self._build_search_params(
                surname=surname,
                first_name=first_name,
                patronymic=patronymic,
                birth_date=parsed_dob,
                captcha_code=captcha_code,
            )
            payload = await self._ajax_search(client, params=params, cookies=cookies)

        return parse_wanted_response(
            payload,
            query={"fio": normalized_fio, "birth_date": parsed_dob},
        )

    def _build_search_params(
        self,
        *,
        surname: str,
        first_name: str,
        patronymic: str | None,
        birth_date: date,
        captcha_code: str,
    ) -> dict[str, str]:
        params: dict[str, str] = {
            "system": "wanted",
            "is[variant]": "1",
            "is[last_name]": surname,
            "is[first_name]": first_name,
            "is[date]": format_birth_date_damia(birth_date),
            "nocache": "1",
            "code": captcha_code,
        }
        if patronymic:
            params["is[patronymic]"] = patronymic
        return params

    async def _fetch_captcha(
        self, client: httpx.AsyncClient
    ) -> tuple[str, httpx.Cookies]:
        try:
            response = await client.get(
                FSSP_GOV_CAPTCHA_URL,
                params={"nocache": str(int(time.time() * 1000))},
            )
            response.raise_for_status()
        except httpx.HTTPError as exc:
            raise ProviderUnavailableError(
                "Не удалось получить CAPTCHA с is.fssp.gov.ru.",
                hint="Повторите позже или используйте hosted Pro-backend.",
                details={"error_class": exc.__class__.__name__},
            ) from exc

        solver = self._captcha_solver or self._default_captcha_solver()
        if solver is None:
            raise CaptchaFailedError(
                "Для розыска ФССП нужна CAPTCHA, но MCP_FSSP_CAPTCHA_API_KEY не задан.",
                hint=(
                    "Задайте MCP_FSSP_CAPTCHA_API_KEY (CapSolver/Anti-Captcha) "
                    "или используйте hosted backend api.atomno-mcp.ru/mcp-fssp/v1."
                ),
                details={"env_var": ENV_CAPTCHA_API_KEY},
            )

        try:
            code = await solver.solve(response.content)
        except Exception as exc:
            raise CaptchaFailedError(
                f"Не удалось решить CAPTCHA ФССП: {exc.__class__.__name__}.",
                hint="Проверьте баланс и ключ MCP_FSSP_CAPTCHA_API_KEY.",
            ) from exc

        if not code or not str(code).strip():
            raise CaptchaFailedError(
                "CAPTCHA-solver вернул пустой код.",
                hint="Проверьте MCP_FSSP_CAPTCHA_API_KEY.",
            )
        return str(code).strip(), response.cookies

    def _default_captcha_solver(self) -> CaptchaSolver | None:
        test_code = os.environ.get("MCP_FSSP_WANTED_TEST_CAPTCHA", "").strip()
        if test_code:
            return _TestCaptchaSolver(test_code)
        if os.environ.get(ENV_CAPTCHA_API_KEY, "").strip():
            # Phase 3: интеграция CapSolver — пока явный test/env hook.
            logger.warning(
                "MCP_FSSP_CAPTCHA_API_KEY задан, но CapSolver-адаптер ещё не подключён."
            )
        return None

    async def _ajax_search(
        self,
        client: httpx.AsyncClient,
        *,
        params: dict[str, str],
        cookies: httpx.Cookies,
    ) -> dict[str, Any]:
        try:
            response = await client.get(
                FSSP_GOV_WANTED_AJAX_URL,
                params=params,
                cookies=cookies,
            )
            response.raise_for_status()
        except httpx.TimeoutException as exc:
            raise ProviderUnavailableError(
                f"Таймаут запроса к ФССП (розыск) "
                f"(>{self._config.http_timeout_seconds} сек).",
                hint="Увеличьте MCP_FSSP_HTTP_TIMEOUT или повторите запрос.",
                details={"timeout": True},
            ) from exc
        except httpx.HTTPStatusError as exc:
            status = exc.response.status_code
            if status == 429:
                raise ProviderUnavailableError(
                    "ФССП вернула 429 (rate-limit).",
                    hint="Подождите и повторите запрос.",
                    details={"http_status": 429},
                ) from exc
            if 400 <= status < 500:
                raise ProviderUnavailableError(
                    f"ФССП ответила HTTP {status}.",
                    details={"http_status": status},
                ) from exc
            raise ProviderUnavailableError(
                f"ФССП (розыск) вернула HTTP {status}.",
                details={"http_status": status},
            ) from exc
        except httpx.RequestError as exc:
            raise ProviderUnavailableError(
                f"Сетевая ошибка при запросе к ФССП (розыск): {exc.__class__.__name__}.",
                details={"error_class": exc.__class__.__name__},
            ) from exc

        try:
            return unwrap_jsonp(response.text)
        except (json.JSONDecodeError, ParseError) as exc:
            if isinstance(exc, ParseError):
                raise
            raise ParseError(
                "ФССП (розыск) вернула невалидный JSON.",
                details={"body_preview": response.text[:200]},
            ) from exc
