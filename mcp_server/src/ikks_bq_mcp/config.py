"""Configuration du serveur MCP, entièrement pilotée par variables d'environnement.

Toute valeur peut être surchargée dans la config Claude Desktop via le bloc `env`,
ce qui permet d'avoir des garde-fous différents par utilisateur (ex. un data
engineer avec un plafond d'octets plus élevé qu'un analyste métier).
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

ENV_PREFIX = "IKKS_BQ_"

# Scopes minimaux : créer des jobs BigQuery + identifier l'utilisateur dans les
# logs et les réponses du serveur.
BASE_SCOPES = (
    "https://www.googleapis.com/auth/bigquery",
    "openid",
    "https://www.googleapis.com/auth/userinfo.email",
)

# Scope supplémentaire requis uniquement pour lire les tables externes adossées
# à Google Sheets / Drive. Désactivé par défaut car Google le classe
# « restricted » et l'écran de consentement est bien plus intimidant.
DRIVE_SCOPE = "https://www.googleapis.com/auth/drive.readonly"

GIB = 1024**3
TIB = 1024**4


def human_bytes(num_bytes: int) -> str:
    """Formate un volume d'octets dans l'unité qui le rend lisible."""
    if num_bytes < 1024:
        return f"{num_bytes} o"
    for unit, size in (("Kio", 1024), ("Mio", 1024**2), ("Gio", GIB), ("Tio", TIB)):
        if num_bytes < size * 1024 or unit == "Tio":
            return f"{num_bytes / size:.2f} {unit}"
    return f"{num_bytes} o"


def _env(name: str, default: str | None = None) -> str | None:
    return os.environ.get(f"{ENV_PREFIX}{name}", default)


def _env_int(name: str, default: int) -> int:
    raw = _env(name)
    if raw is None or raw.strip() == "":
        return default
    try:
        return int(float(raw))
    except ValueError as exc:
        raise ValueError(f"{ENV_PREFIX}{name} doit être un entier, reçu {raw!r}") from exc


def _env_float(name: str, default: float) -> float:
    raw = _env(name)
    if raw is None or raw.strip() == "":
        return default
    try:
        return float(raw)
    except ValueError as exc:
        raise ValueError(f"{ENV_PREFIX}{name} doit être un nombre, reçu {raw!r}") from exc


def _env_bool(name: str, default: bool) -> bool:
    raw = _env(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on", "oui"}


def _env_list(name: str) -> tuple[str, ...]:
    raw = _env(name, "") or ""
    return tuple(item.strip() for item in raw.split(",") if item.strip())


@dataclass(frozen=True)
class Settings:
    # --- BigQuery ---------------------------------------------------------
    project: str = "ikks-data-lab"
    location: str = "EU"

    # --- Authentification -------------------------------------------------
    # "oauth" : flux navigateur embarqué, chaque utilisateur s'authentifie avec
    #           son compte Google et hérite de ses propres droits IAM.
    # "adc"   : Application Default Credentials (`gcloud auth application-default
    #           login`), pratique pour le développement et la CI.
    auth_mode: str = "oauth"
    oauth_client_id: str | None = None
    oauth_client_secret: str | None = None
    oauth_client_file: Path | None = None
    token_path: Path = field(default_factory=lambda: Path.home() / ".ikks-bq-mcp" / "token.json")
    enable_drive_scope: bool = False
    login_timeout_seconds: int = 180

    # --- Garde-fous coûts / volume ---------------------------------------
    max_bytes_billed: int = 20 * GIB
    max_rows: int = 500
    max_rows_hard_limit: int = 5_000
    query_timeout_seconds: int = 120
    price_per_tib_usd: float = 6.25
    # Si non vide, seuls les datasets dont le nom commence par un de ces
    # préfixes sont interrogeables (défense en profondeur ; l'IAM BigQuery
    # reste l'autorité en matière de droits).
    allowed_dataset_prefixes: tuple[str, ...] = ()

    # --- Contexte métier --------------------------------------------------
    dbt_context_path: Path | None = None
    kpi_catalog_path: Path | None = None

    @property
    def scopes(self) -> tuple[str, ...]:
        if self.enable_drive_scope:
            return (*BASE_SCOPES, DRIVE_SCOPE)
        return BASE_SCOPES

    @property
    def max_bytes_billed_human(self) -> str:
        return human_bytes(self.max_bytes_billed)

    @property
    def information_schema_region(self) -> str:
        """Préfixe de région pour les vues INFORMATION_SCHEMA (`region-eu`, `region-us`…)."""
        return f"region-{self.location.lower()}"

    def estimated_cost_usd(self, total_bytes: int) -> float:
        return (total_bytes / TIB) * self.price_per_tib_usd

    def dataset_allowed(self, dataset_id: str) -> bool:
        if not self.allowed_dataset_prefixes:
            return True
        return any(dataset_id.startswith(prefix) for prefix in self.allowed_dataset_prefixes)


def load_settings() -> Settings:
    client_file = _env("OAUTH_CLIENT_FILE")
    dbt_context = _env("DBT_CONTEXT_PATH")
    kpi_catalog = _env("KPI_CATALOG_PATH")
    token_path = _env("TOKEN_PATH")

    auth_mode = (_env("AUTH_MODE", "oauth") or "oauth").strip().lower()
    if auth_mode not in {"oauth", "adc"}:
        raise ValueError(f"{ENV_PREFIX}AUTH_MODE doit valoir 'oauth' ou 'adc', reçu {auth_mode!r}")

    max_rows = _env_int("MAX_ROWS", 500)
    hard_limit = _env_int("MAX_ROWS_HARD_LIMIT", 5_000)

    return Settings(
        project=_env("PROJECT", "ikks-data-lab") or "ikks-data-lab",
        location=_env("LOCATION", "EU") or "EU",
        auth_mode=auth_mode,
        oauth_client_id=_env("OAUTH_CLIENT_ID") or None,
        oauth_client_secret=_env("OAUTH_CLIENT_SECRET") or None,
        oauth_client_file=Path(client_file).expanduser() if client_file else None,
        token_path=(
            Path(token_path).expanduser()
            if token_path
            else Path.home() / ".ikks-bq-mcp" / "token.json"
        ),
        enable_drive_scope=_env_bool("ENABLE_DRIVE_SCOPE", False),
        login_timeout_seconds=_env_int("LOGIN_TIMEOUT_SECONDS", 180),
        max_bytes_billed=_env_int("MAX_BYTES_BILLED", 20 * GIB),
        max_rows=min(max_rows, hard_limit),
        max_rows_hard_limit=hard_limit,
        query_timeout_seconds=_env_int("QUERY_TIMEOUT_SECONDS", 120),
        price_per_tib_usd=_env_float("PRICE_PER_TIB_USD", 6.25),
        allowed_dataset_prefixes=_env_list("ALLOWED_DATASET_PREFIXES"),
        dbt_context_path=Path(dbt_context).expanduser() if dbt_context else None,
        kpi_catalog_path=Path(kpi_catalog).expanduser() if kpi_catalog else None,
    )
