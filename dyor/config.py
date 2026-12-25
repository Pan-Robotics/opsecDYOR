"""Configuration loading.

Two sources, kept separate on purpose:
  * `config.yaml`  — non-secret tuning (weights, thresholds, endpoints). Versioned.
  * `.env`         — secrets (API keys). Never committed.

`load_config()` returns the parsed YAML as a plain dict (cached). `Settings`
reads API keys from the environment with a `DYOR_` prefix.
"""

from __future__ import annotations

import functools
import os
from pathlib import Path
from typing import Any

import yaml
from pydantic_settings import BaseSettings, SettingsConfigDict


def _resolve_project_root() -> Path:
    """Locate the project root holding config.yaml, data/, and .cache/.

    Works for both an editable/source checkout (this file at <root>/dyor/config.py)
    and a non-editable `pip install .` (code copied into site-packages, while the
    data/config live in the run directory). Resolution order:
      1. $DYOR_HOME if set — explicit override for production/containers.
      2. the package parent, if it actually contains config.yaml (source layout).
      3. the current working directory, if it contains config.yaml (installed
         layout — pm2/systemd run with cwd set to the project dir).
      4. the package parent as a last resort (preserves the original behaviour).
    """
    env_home = os.environ.get("DYOR_HOME")
    if env_home:
        return Path(env_home).resolve()
    pkg_parent = Path(__file__).resolve().parent.parent
    if (pkg_parent / "config.yaml").is_file():
        return pkg_parent
    cwd = Path.cwd()
    if (cwd / "config.yaml").is_file():
        return cwd
    return pkg_parent


PROJECT_ROOT = _resolve_project_root()
DEFAULT_CONFIG_PATH = PROJECT_ROOT / "config.yaml"


class Settings(BaseSettings):
    """Secrets + runtime overrides, read from environment / `.env`.

    All keys are optional — the free core runs with none of them (a GitHub
    token is merely recommended for higher rate limits).
    """

    model_config = SettingsConfigDict(
        env_prefix="DYOR_",
        # Anchored to the project, not the CWD — `dyor` run from any directory
        # (or a cron with a different cwd) must still see the same secrets.
        env_file=str(PROJECT_ROOT / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    github_token: str | None = None
    coingecko_api_key: str | None = None
    # "demo" (free key: public host, x-cg-demo-api-key) or "pro" (pro-api host,
    # x-cg-pro-api-key). Both key formats look alike, so this can't be inferred.
    coingecko_api_tier: str = "demo"
    santiment_api_key: str | None = None
    defillama_api_key: str | None = None  # Pro — unlocks emissions/unlocks endpoints
    alert_webhook: str | None = None      # Slack/Discord-compatible URL for `dyor refresh`
    # Required (as X-Admin-Token) to trigger a screener rebuild over the API.
    # Unset = the endpoint is disabled; the weekly cron is the normal path.
    admin_token: str | None = None

    # CryptoOpsec Accounts (accounts.cryptoopsec.com): who signed the access
    # cookie, for whom, and the cookie's name. Verification is offline via JWKS.
    accounts_issuer: str = "https://accounts.cryptoopsec.com"
    accounts_audience: str = "cryptoopsec"
    accounts_cookie: str = "__Secure-cos_at"
    # Plan limits: API keys are verified against the accounts service over loopback with
    # this shared secret (the same INTERNAL_SECRET is set on accounts). Unset = keys are rejected.
    accounts_internal_url: str = "http://127.0.0.1:3020"
    internal_secret: str | None = None

    # Site analytics: where to push API / MCP call counts (accounts service, loopback) and
    # the shared token. Unset token = counting is off.
    analytics_url: str = "http://127.0.0.1:3020/analytics/server"
    analytics_token: str | None = None

    # Stage 2 paid add-ons
    tokenterminal_api_key: str | None = None
    coinglass_api_key: str | None = None
    cryptorank_api_key: str | None = None
    glassnode_api_key: str | None = None
    nansen_api_key: str | None = None
    messari_api_key: str | None = None


@functools.lru_cache(maxsize=4)
def load_config(path: str | Path | None = None) -> dict[str, Any]:
    """Parse and cache `config.yaml`."""
    cfg_path = Path(path) if path else DEFAULT_CONFIG_PATH
    with open(cfg_path, encoding="utf-8") as fh:
        return yaml.safe_load(fh)


@functools.lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()


def collect_lock_path() -> Path:
    """The ONE lock every live collector takes (cron wrapper, API build job).

    DuckDB is single-writer across processes and every collector shares the same
    upstream rate limits, so collections must never overlap. Override with
    $DYOR_COLLECT_LOCK; the cron wrapper flocks the same file.
    """
    return Path(os.environ.get("DYOR_COLLECT_LOCK") or (PROJECT_ROOT / "data" / ".collect.lock"))


def redact_secrets(text: str) -> str:
    """Mask every configured secret that appears in `text` (URLs, error messages).

    Some providers take the key in the URL path (DefiLlama Pro), and httpx puts
    the URL in its exception text — so anything that logs an error string must
    pass it through here first.
    """
    for value in get_settings().model_dump().values():
        if isinstance(value, str) and len(value) >= 8 and value in text:
            text = text.replace(value, "***")
    return text
