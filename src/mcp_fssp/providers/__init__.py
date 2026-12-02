"""Фабрика адаптеров размещённого API Atomno и прежнего API-ФССП DaMIA."""

from __future__ import annotations

from ..client_base import AbstractProviderClient
from ..config import Config
from ..constants import (
    PROVIDER_API_CLOUD,
    PROVIDER_ATOMNO_PRO,
    PROVIDER_CHECKO,
    PROVIDER_DAMIA,
    PROVIDER_NEWDB,
    PROVIDER_SELF_PARSER,
)
from ..errors import NotImplementedInPhase
from ..person_notice import FSSP_DEBTS_URL
from .atomno_pro import AtomnoProProvider
from .damia import DamiaProvider


def make_provider(config: Config) -> AbstractProviderClient:
    """Фабрика провайдера по `config.provider`."""
    if config.provider == PROVIDER_DAMIA:
        return DamiaProvider(config)

    if config.provider == PROVIDER_ATOMNO_PRO:
        return AtomnoProProvider(config)

    if config.provider in (
        PROVIDER_CHECKO,
        PROVIDER_NEWDB,
        PROVIDER_API_CLOUD,
        PROVIDER_SELF_PARSER,
    ):
        raise NotImplementedInPhase(
            f"Адаптер провайдера '{config.provider}' в этом клиенте отсутствует.",
            hint=f"Проверьте вручную в банке данных ФССП {FSSP_DEBTS_URL}",
            details={"provider": config.provider, "phase": 2},
        )

    raise NotImplementedInPhase(
        f"Неизвестный провайдер '{config.provider}'.",
        details={"provider": config.provider},
    )


__all__ = ["AtomnoProProvider", "DamiaProvider", "make_provider"]
