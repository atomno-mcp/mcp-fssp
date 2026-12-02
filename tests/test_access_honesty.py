"""Подсказки доступа не подменяют данные источника или результат поиска."""

import atexit
from datetime import date
from json import loads

import httpx
import pytest
import pytest_asyncio
import respx

from mcp_fssp import server
from mcp_fssp.config import Config
from mcp_fssp.constants import DAMIA_BASE_URL, HOSTED_API_BASE_DEFAULT
from mcp_fssp.errors import AuthFailedError, NotImplementedInPhase, ProRequiredError
from mcp_fssp.person_notice import FSSP_DEBTS_URL, FSSP_WANTED_URL
from mcp_fssp.providers import make_provider

INN = "1234567894"
HOSTED_KEY = "test-hosted-credential"
PARTY = {"fio": "Условный Тестовый Пример", "birth_date": "1990-01-01"}
PROCEEDING_ID = "12345/22/74033-ИП"
LEGACY_HOSTED_FIXTURE = "https://hosted-fssp.example.test/mcp-fssp/v1"


@pytest_asyncio.fixture
async def isolated_mcp(clean_env, monkeypatch, tmp_path):
    monkeypatch.setenv("MCP_FSSP_AUDIT_DB", str(tmp_path / "access-audit.sqlite"))
    monkeypatch.setattr(server, "_ctx", None)
    yield
    if server._ctx is not None:
        await server._ctx.__aexit__(None, None, None)
        atexit.unregister(server._close_ctx_atexit)


async def test_default_no_key_preserves_error_and_suggests_manual_search(clean_env) -> None:
    provider = make_provider(Config.from_env())
    with respx.mock(assert_all_called=False) as router:
        route = router.post(f"{HOSTED_API_BASE_DEFAULT}/legal-entities").respond(200)
        with pytest.raises(ProRequiredError) as mistake:
            await provider.check_legal_entity(inn=INN)
    assert not route.called
    error = mistake.value.to_dict()
    assert set(error) == {"error", "code", "message", "hint", "details"}
    assert error["code"] == "pro_required"
    assert error["details"] == {"env_var": "MCP_FSSP_ATOMNO_API_KEY"}
    assert "Проверка не выполнена" in error["message"]
    assert FSSP_DEBTS_URL in error["hint"]
    assert "pricing" not in error["hint"]


async def test_wanted_no_key_points_to_the_wanted_registry(clean_env) -> None:
    provider = make_provider(Config.from_env())
    with pytest.raises(ProRequiredError) as mistake:
        await provider.check_debtor_wanted(fio="Условный Тестовый Пример", birth_date=date(1990, 1, 1))
    assert FSSP_WANTED_URL in mistake.value.hint


def test_damia_no_key_only_offers_existing_access_or_manual_search(clean_env, monkeypatch) -> None:
    monkeypatch.setenv("MCP_FSSP_PROVIDER", "damia")
    with pytest.raises(AuthFailedError) as mistake:
        make_provider(Config.from_env())
    error = mistake.value.to_dict()
    assert error["code"] == "auth_failed"
    assert error["details"] == {"env_var": "MCP_FSSP_DAMIA_KEY"}
    assert "прежнего API-ФССП" in error["hint"]
    assert FSSP_DEBTS_URL in error["hint"]


@pytest.mark.parametrize("http_status", [200, 503])
async def test_configured_hosted_route_and_failure_remain_distinct(
    clean_env, monkeypatch, http_status,
) -> None:
    monkeypatch.setenv("MCP_FSSP_ATOMNO_API_KEY", HOSTED_KEY)
    provider = make_provider(Config.from_env())
    with respx.mock as router:
        route = router.post(f"{HOSTED_API_BASE_DEFAULT}/legal-entities").mock(
            return_value=httpx.Response(http_status, json={
                "query": {"inn": INN}, "found": 0, "not_found": True,
                "proceedings": [], "source": "atomno_pro",
            }),
        )
        if http_status == 200:
            response = await provider.check_legal_entity(inn=INN)
            assert response.not_found and response.found == 0
        else:
            with pytest.raises(NotImplementedInPhase) as mistake:
                await provider.check_legal_entity(inn=INN)
            error = mistake.value.to_dict()
            assert error["code"] == "not_implemented"
            assert error["details"]["http_status"] == 503
            assert "not_found" not in error
            assert FSSP_DEBTS_URL in error["hint"]
        request = route.calls.last.request
        assert request.headers["X-API-Key"] == HOSTED_KEY
        assert loads(request.content) == {"inn": INN, "ogrn": None}


async def test_keyless_mcp_tools_offer_manual_lookup_without_contacting_sources(
    isolated_mcp,
) -> None:
    with respx.mock(assert_all_called=False) as router:
        ping = await server.ping()
        assert ping["provider"] == "atomno_pro"
        assert ping["provider_configured"] is False
        checks = (
            (server.check_individual_debts, PARTY, FSSP_DEBTS_URL),
            (server.check_legal_entity_debts, {"inn": INN}, FSSP_DEBTS_URL),
            (server.check_debtor_wanted, PARTY, FSSP_WANTED_URL),
            (server.get_proceeding_details, {"proceeding_id": PROCEEDING_ID}, FSSP_DEBTS_URL),
        )
        for tool, arguments, manual_url in checks:
            result = await tool(**arguments)
            assert result["code"] == "pro_required"
            assert result["error"] is True and "not_found" not in result
            assert manual_url in result["hint"]
        assert not router.calls

    ctx = await server._get_ctx()
    assert await ctx.audit.get_byok_daily_count(date.today().isoformat()) == 0


@pytest.mark.parametrize(
    ("provider_name", "problem", "alternative"),
    [
        ("checko", "Адаптер провайдера", FSSP_DEBTS_URL),
        ("damia", "Источник DaMIA не настроен", "MCP_FSSP_DAMIA_KEY"),
    ],
)
async def test_unavailable_adapter_diagnostic_and_cli_agree(
    isolated_mcp, monkeypatch, caplog, provider_name, problem, alternative,
) -> None:
    monkeypatch.setenv("MCP_FSSP_PROVIDER", provider_name)
    with respx.mock(assert_all_called=False) as router:
        diagnostic = await server.ping()
        assert diagnostic["error"] is True
        assert diagnostic["code"] == (
            "not_implemented" if provider_name == "checko" else "auth_failed"
        )
        assert problem in diagnostic["message"]
        assert alternative in diagnostic["hint"]
        with pytest.raises(SystemExit) as exc:
            server.main(["--check-config"])
        assert exc.value.code == 2
        assert problem in caplog.text and alternative in caplog.text
        assert not router.calls


async def test_legacy_atomno_credentials_keep_hosted_routes_and_do_not_spend_byok(
    isolated_mcp, monkeypatch,
) -> None:
    monkeypatch.setenv("ATOMNO_API_KEY", HOSTED_KEY)
    monkeypatch.setenv("ATOMNO_API_BASE", LEGACY_HOSTED_FIXTURE)
    proceeding = {
        "id": PROCEEDING_ID,
        "subject_text": "Синтетическое производство",
        "amount_rub": "145.75",
        "executor_office": "Тестовое подразделение",
        "fetched_at": "2026-12-02T00:00:00Z",
        "source_provider": "atomno_pro",
    }

    with respx.mock as router:
        individual = router.post(f"{LEGACY_HOSTED_FIXTURE}/individuals").respond(200, json={
            "query": PARTY, "found": 1, "source": "atomno_pro", "proceedings": [proceeding],
        })
        wanted = router.post(f"{LEGACY_HOSTED_FIXTURE}/debtor-wanted").respond(200, json={
            "query": PARTY, "found": 0, "source": "atomno_pro", "wanted": False,
            "not_found": True,
        })
        details = router.post(f"{LEGACY_HOSTED_FIXTURE}/proceedings").respond(200, json={
            "query": {"proceeding_id": PROCEEDING_ID},
            "source": "atomno_pro",
            "proceeding": proceeding,
        })

        assert (await server.ping())["provider_configured"] is True
        personal_result = await server.check_individual_debts(**PARTY, region=" 77 ")
        assert personal_result["proceedings"][0]["id"] == PROCEEDING_ID
        assert personal_result["source_url"] == FSSP_DEBTS_URL
        wanted_result = await server.check_debtor_wanted(**PARTY)
        assert wanted_result["not_found"] is True and wanted_result["wanted"] is False
        assert wanted_result["source_url"] == FSSP_WANTED_URL
        detail_result = await server.get_proceeding_details(proceeding_id=PROCEEDING_ID)
        assert detail_result["proceeding"]["amount_rub"] == "145.75"

        assert len(router.calls) == 3
        for route, payload in (
            (individual, PARTY | {"region": "77"}),
            (wanted, PARTY),
            (details, {"proceeding_id": PROCEEDING_ID}),
        ):
            request = route.calls.last.request
            assert request.headers["X-API-Key"] == HOSTED_KEY
            assert loads(request.content) == payload

    ctx = await server._get_ctx()
    assert await ctx.audit.get_byok_daily_count(date.today().isoformat()) == 0


@pytest.mark.parametrize(
    ("upstream", "expected_details", "manual_hint"),
    [
        (httpx.Response(403), {"http_status": 403}, False),
        (httpx.Response(200, text="<html>unavailable</html>"), {"reason": "invalid_json"}, False),
        (httpx.ReadTimeout("fixture timeout"), {"reason": "ReadTimeout"}, True),
    ],
)
async def test_hosted_refusal_is_distinct_from_no_records_and_has_no_fallback(
    isolated_mcp, monkeypatch, upstream, expected_details, manual_hint,
) -> None:
    monkeypatch.setenv("MCP_FSSP_ATOMNO_API_KEY", HOSTED_KEY)
    monkeypatch.setenv("MCP_FSSP_DAMIA_KEY", "unused-legacy-fixture")
    endpoint = "/debtor-wanted"
    with respx.mock as router:
        route = router.post(f"{HOSTED_API_BASE_DEFAULT}{endpoint}")
        if isinstance(upstream, httpx.Response):
            route.mock(return_value=upstream)
        else:
            route.mock(side_effect=upstream)
        result = await server.check_debtor_wanted(**PARTY)
        assert len(router.calls) == 1
    assert result["error"] is True and result["code"] == "not_implemented"
    assert "not_found" not in result
    assert result["details"] == {"path": endpoint} | expected_details
    assert "Проверка не выполнена" in result["message"]
    assert (FSSP_WANTED_URL in result.get("hint", "")) is manual_hint


async def test_legacy_damia_limit_refuses_before_sending_request_or_spending_again(
    isolated_mcp, monkeypatch,
) -> None:
    monkeypatch.setenv("MCP_FSSP_PROVIDER", "damia")
    monkeypatch.setenv("MCP_FSSP_DAMIA_KEY", "legacy-fixture")
    monkeypatch.setenv("MCP_FSSP_BYOK_DAILY_LIMIT", "1")
    today = date.today().isoformat()
    assert (await server.ping())["provider"] == "damia"
    ctx = await server._get_ctx()

    with respx.mock(assert_all_called=False) as router:
        route = router.get(DAMIA_BASE_URL).respond(200, json={"status": "Ничего не найдено"})
        invalid = await server.check_legal_entity_debts(inn="bad")
        assert invalid["code"] == "invalid_input"
        assert await ctx.audit.get_byok_daily_count(today) == 0
        assert not router.calls

        assert await ctx.audit.increment_byok_daily_count(today) == 1
        blocked = await server.check_legal_entity_debts(inn=INN)
        assert not route.called and not router.calls
    assert await ctx.audit.get_byok_daily_count(today) == 1
    assert blocked["error"] is True and blocked["code"] == "rate_limited"
    assert blocked["details"] == {"limit": 1, "used": 1, "date": today}
    assert FSSP_DEBTS_URL in blocked["hint"] and "pricing" not in blocked["hint"]
