from app.config import Settings, get_settings


def test_secrets_never_in_repr_or_safe_dict():
    s = Settings(
        azure_endpoint="https://x",
        azure_api_key="SUPER-SECRET-KEY",
        tavily_api_key="TVLY-SECRET",
    )
    assert "SUPER-SECRET" not in repr(s) and "TVLY-SECRET" not in repr(s)
    safe = s.safe_dict()
    assert safe["azure_api_key"] == "set" and "SUPER-SECRET" not in str(safe)


def test_settings_cached_once():
    assert get_settings() is get_settings()
    assert get_settings().fake_mode is True
