"""Тулз `check_debtor_wanted` — розыск должника по ФИО+ДР.

Банк данных: https://fssp.gov.ru/iss/wanted (розыск по исполнительным
произведениям). Отличается от `check_individual_debts`, который ищет
открытые ИП в банке /iss/ip.
"""

from __future__ import annotations

import time
from typing import TYPE_CHECKING

from ..clients.fssp_gov_wanted import FsspGovWantedClient
from ..constants import ERROR_CODE_INTERNAL, PROVIDER_ATOMNO_PRO
from ..errors import McpFsspError
from ..normalize import hash_person, normalize_fio, parse_birth_date
from ..person_notice import (
    FSSP_WANTED_REGISTRY_RU,
    FSSP_WANTED_URL,
    attach_person_notice,
)
from ..schemas import DebtorWantedResponse

if TYPE_CHECKING:
    from ..context import ServiceContext


async def check_debtor_wanted(
    ctx: "ServiceContext",
    *,
    fio: str,
    birth_date: str,
) -> DebtorWantedResponse:
    """Проверить, числится ли физ.лицо в банке розыска должников ФССП."""
    normalized_fio = normalize_fio(fio)
    parsed_dob = parse_birth_date(birth_date)
    query_hash = hash_person(normalized_fio, parsed_dob)

    started = time.perf_counter()
    provider_name = ctx.provider.name
    try:
        if ctx.config.provider == PROVIDER_ATOMNO_PRO:
            response = await ctx.provider.check_debtor_wanted(
                fio=normalized_fio,
                birth_date=parsed_dob,
            )
        else:
            client = FsspGovWantedClient(ctx.config)
            response = await client.check_debtor_wanted(
                fio=normalized_fio,
                birth_date=parsed_dob,
            )
            provider_name = client.name
    except McpFsspError as exc:
        latency_ms = int((time.perf_counter() - started) * 1000)
        await ctx.audit.log(
            tool_name="check_debtor_wanted",
            query_hash=query_hash,
            provider=provider_name,
            status="error",
            latency_ms=latency_ms,
            error_code=exc.code,
            error_message=exc.message_ru,
        )
        raise
    except Exception as exc:
        latency_ms = int((time.perf_counter() - started) * 1000)
        await ctx.audit.log(
            tool_name="check_debtor_wanted",
            query_hash=query_hash,
            provider=provider_name,
            status="error",
            latency_ms=latency_ms,
            error_code=ERROR_CODE_INTERNAL,
            error_message=str(exc),
        )
        raise

    latency_ms = int((time.perf_counter() - started) * 1000)
    await ctx.audit.log(
        tool_name="check_debtor_wanted",
        query_hash=query_hash,
        provider=provider_name,
        status="ok",
        found_count=response.found,
        latency_ms=latency_ms,
    )
    return attach_person_notice(
        response,
        source_registry_ru=FSSP_WANTED_REGISTRY_RU,
        source_url=FSSP_WANTED_URL,
        data_as_of=None,
        has_match=response.found > 0,
    )
