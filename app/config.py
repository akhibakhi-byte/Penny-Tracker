from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
ENV_PATH = ROOT / ".env"
CATEGORIES_PATH = ROOT / "categories.yaml"


@dataclass(frozen=True)
class Category:
    name: str
    keywords: list[str]


@dataclass(frozen=True)
class Settings:
    retailer: str
    categories: tuple[Category, ...]
    poll_interval: int
    telegram_token: str
    telegram_chat_id: str


def _load_env() -> dict[str, str]:
    env: dict[str, str] = {}
    if not ENV_PATH.exists():
        return env
    for line in ENV_PATH.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        if "=" not in line:
            continue
        key, _, value = line.partition("=")
        env[key.strip()] = value.strip()
    return env


def _load_categories() -> tuple[str, tuple[Category, ...]]:
    if not CATEGORIES_PATH.exists():
        raise SystemExit(
            f"Missing {CATEGORIES_PATH.name}. Copy categories.yaml from the repo or create one."
        )
    try:
        raw = yaml.safe_load(CATEGORIES_PATH.read_text(encoding="utf-8"))
    except yaml.YAMLError as exc:
        raise SystemExit(f"Malformed {CATEGORIES_PATH.name}: {exc}") from exc
    if not isinstance(raw, dict):
        raise SystemExit(f"Malformed {CATEGORIES_PATH.name}: expected a mapping at top level.")
    retailer = raw.get("retailer")
    cats = raw.get("categories")
    if not retailer or not isinstance(cats, list):
        raise SystemExit(f"Malformed {CATEGORIES_PATH.name}: need retailer and categories.")
    categories: list[Category] = []
    for item in cats:
        if not isinstance(item, dict):
            raise SystemExit(f"Malformed {CATEGORIES_PATH.name}: invalid category entry.")
        name = item.get("name")
        keywords = item.get("keywords")
        if not name or not isinstance(keywords, list):
            raise SystemExit(f"Malformed {CATEGORIES_PATH.name}: category needs name and keywords.")
        categories.append(Category(name=str(name), keywords=[str(k) for k in keywords]))
    return str(retailer), tuple(categories)


def load_settings() -> Settings:
    env = _load_env()
    retailer, categories = _load_categories()
    try:
        interval = int(env.get("POLL_INTERVAL_MINUTES", "60"))
    except ValueError:
        interval = 60
    interval = max(30, interval)
    return Settings(
        retailer=retailer,
        categories=categories,
        poll_interval=interval,
        telegram_token=env.get("TELEGRAM_BOT_TOKEN", ""),
        telegram_chat_id=env.get("TELEGRAM_CHAT_ID", ""),
    )


settings = load_settings()
