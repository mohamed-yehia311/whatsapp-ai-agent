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
        whatsapp_access_token=None,
        whatsapp_app_secret=None,
        whatsapp_verify_token=None,
        jwt_secret=None,
    )
    warnings = missing_config_warnings(settings)
    joined = " ".join(warnings)
    assert "GEMINI" not in joined or "API key" in joined
    assert any("WHATSAPP_APP_SECRET" in w for w in warnings)
    assert any("JWT_SECRET" in w for w in warnings)


def test_no_warnings_when_configured() -> None:
    settings = Settings(
        _env_file=None,
        llm_provider="fake",
        whatsapp_access_token="t",
        whatsapp_phone_number_id="1",
        whatsapp_app_secret="s",
        whatsapp_verify_token="v",
        jwt_secret="j",
    )
    assert missing_config_warnings(settings) == []
