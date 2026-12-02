"""Клиент размещённого API ФССП для ранее выданных ключей."""

from __future__ import annotations

from datetime import date
from typing import Any

import httpx

from ..client_base import AbstractProviderClient
from ..constants import PROVIDER_ATOMNO_PRO
from ..errors import NotImplementedInPhase, ProRequiredError
from ..person_notice import FSSP_DEBTS_URL, FSSP_WANTED_URL
from ..schemas import CheckDebtsResponse, DebtorWantedResponse, ProceedingDetails

_HOSTED_UNAVAILABLE = (
    "Размещённый источник ФССП не вернул данные. Проверка не выполнена."
)


class AtomnoProProvider(AbstractProviderClient):
    """REST-клиент к api.atomno-mcp.ru/mcp-fssp/v1."""

    name = PROVIDER_ATOMNO_PRO
    requires_token = True

    def __init__(self, config: Any) -> None:
        super().__init__(config)
        headers = {
            "User-Agent": config.user_agent,
            "Accept": "application/json",
        }
        if config.hosted_api_key:
            headers["X-API-Key"] = config.hosted_api_key
        self._client = httpx.AsyncClient(
            base_url=config.hosted_api_base.rstrip("/"),
            timeout=config.http_timeout_seconds,
            headers=headers,
        )

    def _require_key(self, manual_url: str) -> None:
        if not self._config.hosted_api_key:
            raise ProRequiredError(
                "Размещённый источник ФССП не настроен. Проверка не выполнена.",
                hint=(
                    "Если у вас уже есть действующий ключ Atomno для ФССП, задайте "
                    "MCP_FSSP_ATOMNO_API_KEY. Новые подключения Atomno для ФССП пока "
                    f"недоступны. Проверьте вручную в банке данных ФССП {manual_url}"
                ),
                details={"env_var": "MCP_FSSP_ATOMNO_API_KEY"},
            )

    async def check_individual(
        self,
        *,
        fio: str,
        birth_date: date,
        region: str | None = None,
    ) -> CheckDebtsResponse:
        return await self._post_check(
            "/individuals",
            {"fio": fio, "birth_date": birth_date.isoformat(), "region": region},
        )

    async def check_legal_entity(
        self,
        *,
        inn: str | None = None,
        ogrn: str | None = None,
    ) -> CheckDebtsResponse:
        return await self._post_check(
            "/legal-entities",
            {"inn": inn, "ogrn": ogrn},
        )

    async def get_proceeding(self, proceeding_id: str) -> ProceedingDetails:
        data = await self._post_json("/proceedings", {"proceeding_id": proceeding_id})
        return ProceedingDetails.model_validate(data)

    async def check_debtor_wanted(
        self,
        *,
        fio: str,
        birth_date: date,
    ) -> DebtorWantedResponse:
        data = await self._post_json(
            "/debtor-wanted",
            {"fio": fio, "birth_date": birth_date.isoformat()},
        )
        return DebtorWantedResponse.model_validate(data)

    async def _post_check(self, path: str, payload: dict[str, Any]) -> CheckDebtsResponse:
        data = await self._post_json(path, payload)
        return CheckDebtsResponse.model_validate(data)

    async def _post_json(self, path: str, payload: dict[str, Any]) -> dict[str, Any]:
        manual_url = FSSP_WANTED_URL if path == "/debtor-wanted" else FSSP_DEBTS_URL
        self._require_key(manual_url)
        manual_hint = f"Проверьте вручную в банке данных ФССП {manual_url}"
        try:
            resp = await self._client.post(path, json=payload)
        except httpx.HTTPError as exc:
            raise NotImplementedInPhase(
                _HOSTED_UNAVAILABLE,
                hint=manual_hint,
                details={"path": path, "reason": type(exc).__name__},
            ) from exc
        if resp.status_code in (404, 501, 502, 503):
            raise NotImplementedInPhase(
                _HOSTED_UNAVAILABLE,
                hint=manual_hint,
                details={"path": path, "http_status": resp.status_code},
            )
        if resp.status_code >= 400:
            raise NotImplementedInPhase(
                "Размещённый источник ФССП отклонил запрос. Проверка не выполнена.",
                details={"path": path, "http_status": resp.status_code},
            )
        try:
            return resp.json()
        except ValueError as exc:
            raise NotImplementedInPhase(
                _HOSTED_UNAVAILABLE,
                details={"path": path, "reason": "invalid_json"},
            ) from exc
