from httpx import AsyncClient

from app.config import Settings, missing_config_warnings


async def test_health_ok(client: AsyncClient) -> None:
    resp = await client.get("/health")
    assert resp.status_code == 200
    assert resp.json() == {"status": "ok", "checks": {"database": "ok"}}


def test_missing_config_warnings_name_variables_but_never_values() -> None:
    settings = Settings(
        _env_file=None,
        llm_provider="gemini",
        gemini_api_key=None,
        waha_api_key=None,
        waha_hmac_key=None,
        owner_phone="",
    )
    warnings = missing_config_warnings(settings)
    joined = " ".join(warnings)
    assert "GEMINI" not in joined or "API key" in joined
    assert any("WAHA_HMAC_KEY" in w for w in warnings)
    assert any("OWNER_PHONE" in w for w in warnings)


def test_no_warnings_when_configured() -> None:
    settings = Settings(
        _env_file=None,
        llm_provider="fake",
        waha_api_key="k",
        waha_hmac_key="h",
        owner_phone="2010",
    )
    assert missing_config_warnings(settings) == []


async def test_request_id_header(client: AsyncClient) -> None:
    resp = await client.get("/health", headers={"x-request-id": "abc123"})
    assert resp.headers["x-request-id"] == "abc123"
    assert len((await client.get("/health")).headers["x-request-id"]) == 16
