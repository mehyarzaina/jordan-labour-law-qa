import pytest

from src.config import REQUIRED_KEYS, ConfigError, load_settings


def full_env(**overrides: str) -> dict[str, str]:
    env = {key: f"value-for-{key.lower()}" for key in REQUIRED_KEYS}
    env.update(overrides)
    return env


def test_all_required_keys_present_loads_settings():
    settings = load_settings(full_env())
    assert settings.search_key == "value-for-azure_search_key"


def test_optional_keys_fall_back_to_defaults():
    settings = load_settings(full_env())
    assert settings.openai_api_version == "2024-10-21"
    assert settings.search_index_name == "labour-law"
    assert settings.refusal_score_threshold == pytest.approx(0.55)


def test_missing_key_is_named_in_error():
    env = full_env()
    del env["AZURE_OPENAI_KEY"]
    with pytest.raises(ConfigError, match="AZURE_OPENAI_KEY"):
        load_settings(env)


def test_empty_value_counts_as_missing():
    with pytest.raises(ConfigError, match="AZURE_SEARCH_KEY"):
        load_settings(full_env(AZURE_SEARCH_KEY="   "))


def test_placeholder_from_env_example_counts_as_missing():
    with pytest.raises(ConfigError, match="AZURE_DOCINTEL_KEY"):
        load_settings(full_env(AZURE_DOCINTEL_KEY="<your-docintel-key>"))


def test_placeholder_inside_url_counts_as_missing():
    with pytest.raises(ConfigError, match="AZURE_SEARCH_ENDPOINT"):
        load_settings(full_env(AZURE_SEARCH_ENDPOINT="https://<your-name>.search.windows.net"))


def test_all_missing_keys_listed_together():
    with pytest.raises(ConfigError) as excinfo:
        load_settings({})
    for key in REQUIRED_KEYS:
        assert key in str(excinfo.value)


def test_values_are_stripped():
    settings = load_settings(full_env(AZURE_SEARCH_ENDPOINT="  https://x.search.windows.net \n"))
    assert settings.search_endpoint == "https://x.search.windows.net"


def test_custom_threshold_is_parsed():
    settings = load_settings(full_env(REFUSAL_SCORE_THRESHOLD="0.5"))
    assert settings.refusal_score_threshold == pytest.approx(0.5)


@pytest.mark.parametrize("bad_value", ["abc", "0", "4000", "-5"])
def test_invalid_embedding_dimensions_raise(bad_value):
    with pytest.raises(ConfigError, match="EMBEDDING_DIMENSIONS"):
        load_settings(full_env(EMBEDDING_DIMENSIONS=bad_value))


@pytest.mark.parametrize("bad_value", ["abc", "-0.1", "nan"])
def test_invalid_threshold_raises(bad_value):
    with pytest.raises(ConfigError, match="REFUSAL_SCORE_THRESHOLD"):
        load_settings(full_env(REFUSAL_SCORE_THRESHOLD=bad_value))
