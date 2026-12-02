"""Дневной fair-use лимит BYOK Damia без корпоративного Atomno API-ключа."""

from __future__ import annotations

from datetime import date

from .audit_db import AuditDb
from .config import Config
from .errors import RateLimitedError
from .person_notice import FSSP_DEBTS_URL

DEFAULT_BYOK_DAILY_LIMIT = 10


async def enforce_byok_daily_limit(
    audit: AuditDb,
    config: Config,
) -> None:
    if config.hosted_mode_enabled or config.provider != "damia":
        return
    limit = config.byok_daily_limit
    if limit <= 0:
        return
    today = date.today().isoformat()
    count = await audit.get_byok_daily_count(today)
    if count >= limit:
        raise RateLimitedError(
            f"Дневной лимит запросов клиента через DaMIA исчерпан ({limit} запросов/сутки).",
            hint=f"Повторите в другой день или проверьте вручную на {FSSP_DEBTS_URL}",
            details={"limit": limit, "used": count, "date": today},
        )
    await audit.increment_byok_daily_count(today)
