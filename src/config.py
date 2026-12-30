"""Load and validate settings from .env so every module reads config the same way."""

from __future__ import annotations

import os
import re
from collections.abc import Mapping
from dataclasses import dataclass

from dotenv import load_dotenv

REQUIRED_KEYS = (
    "AZURE_DOCINTEL_ENDPOINT",
    "AZURE_DOCINTEL_KEY",
    "AZURE_OPENAI_ENDPOINT",
    "AZURE_OPENAI_KEY",
    "AZURE_OPENAI_EMBEDDING_DEPLOYMENT",
    "AZURE_OPENAI_CHAT_DEPLOYMENT",
    "AZURE_SEARCH_ENDPOINT",
    "AZURE_SEARCH_KEY",
)

OPTIONAL_DEFAULTS = {
    "AZURE_OPENAI_API_VERSION": "2024-10-21",
    "AZURE_SEARCH_INDEX_NAME": "labour-law",
    "REFUSAL_SCORE_THRESHOLD": "0.02",
}


PLACEHOLDER = re.compile(r"<[^>]+>")


class ConfigError(Exception):
    """Raised when .env is missing keys or has invalid values."""


@dataclass(frozen=True)
class Settings:
    docintel_endpoint: str
    docintel_key: str
    openai_endpoint: str
    openai_key: str
    openai_api_version: str
    embedding_deployment: str
    chat_deployment: str
    search_endpoint: str
    search_key: str
    search_index_name: str
    refusal_score_threshold: float


def _is_unset(value: str | None) -> bool:
    # .env.example placeholders can sit inside a URL: "https://<your-name>.openai.azure.com/".
    if value is None:
        return True
    return value.strip() == "" or PLACEHOLDER.search(value) is not None


def _parse_threshold(raw: str) -> float:
    try:
        threshold = float(raw)
    except ValueError as exc:
        raise ConfigError(f"REFUSAL_SCORE_THRESHOLD must be a number, got {raw!r}.") from exc
    if threshold < 0:
        raise ConfigError(f"REFUSAL_SCORE_THRESHOLD must be >= 0, got {threshold}.")
    return threshold


def load_settings(env: Mapping[str, str] | None = None) -> Settings:
    """Read settings from `env`, or from .env + the process environment if None."""
    if env is None:
        load_dotenv()
        env = os.environ

    missing = [key for key in REQUIRED_KEYS if _is_unset(env.get(key))]
    if missing:
        raise ConfigError(
            "Missing or placeholder values in .env for: "
            + ", ".join(missing)
            + ". Copy .env.example to .env and fill them in."
        )

    def get(key: str) -> str:
        value = env.get(key)
        if key in OPTIONAL_DEFAULTS and _is_unset(value):
            return OPTIONAL_DEFAULTS[key]
        return value.strip()

    return Settings(
        docintel_endpoint=get("AZURE_DOCINTEL_ENDPOINT"),
        docintel_key=get("AZURE_DOCINTEL_KEY"),
        openai_endpoint=get("AZURE_OPENAI_ENDPOINT"),
        openai_key=get("AZURE_OPENAI_KEY"),
        openai_api_version=get("AZURE_OPENAI_API_VERSION"),
        embedding_deployment=get("AZURE_OPENAI_EMBEDDING_DEPLOYMENT"),
        chat_deployment=get("AZURE_OPENAI_CHAT_DEPLOYMENT"),
        search_endpoint=get("AZURE_SEARCH_ENDPOINT"),
        search_key=get("AZURE_SEARCH_KEY"),
        search_index_name=get("AZURE_SEARCH_INDEX_NAME"),
        refusal_score_threshold=_parse_threshold(get("REFUSAL_SCORE_THRESHOLD")),
    )
