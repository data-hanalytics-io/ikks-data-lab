"""Accès BigQuery : dry-run systématique, plafond de coût, exécution lecture seule."""

from __future__ import annotations

import datetime as dt
import decimal
import re
from dataclasses import dataclass, field
from typing import Any

from google.api_core.exceptions import BadRequest, Forbidden, GoogleAPICallError, NotFound
from google.cloud import bigquery
from google.oauth2.credentials import Credentials

from .config import Settings, human_bytes
from .sql_guard import referenced_datasets, validate_read_only

LABEL_SANITIZER = re.compile(r"[^a-z0-9_-]+")


class QueryRejected(RuntimeError):
    """La requête a été refusée par un garde-fou local (coût, dataset, lecture seule)."""


class BigQueryFailure(RuntimeError):
    """BigQuery a renvoyé une erreur, reformulée pour l'utilisateur."""


@dataclass
class DryRunResult:
    statement_type: str | None
    total_bytes_processed: int
    referenced_tables: list[str]
    columns: list[dict[str, str]] = field(default_factory=list)

    @property
    def is_select(self) -> bool:
        return (self.statement_type or "").upper() == "SELECT"


@dataclass
class QueryResult:
    columns: list[str]
    rows: list[list[Any]]
    total_rows: int
    truncated: bool
    total_bytes_processed: int
    total_bytes_billed: int
    cache_hit: bool
    job_id: str
    elapsed_ms: int


def build_client(credentials: Credentials, settings: Settings) -> bigquery.Client:
    return bigquery.Client(
        project=settings.project,
        credentials=credentials,
        location=settings.location,
    )


def _job_labels(tool: str, email: str | None) -> dict[str, str]:
    """Labels de job BigQuery, pour tracer l'usage et le coût du MCP dans INFORMATION_SCHEMA."""
    labels = {"app": "ikks-bq-mcp", "mcp_tool": LABEL_SANITIZER.sub("-", tool.lower())[:63]}
    if email:
        local_part = email.split("@")[0].lower()
        labels["mcp_user"] = LABEL_SANITIZER.sub("-", local_part)[:63]
    return labels


def _check_datasets_allowed(sql: str, settings: Settings) -> None:
    if not settings.allowed_dataset_prefixes:
        return
    for qualified in referenced_datasets(sql, settings.project):
        dataset = qualified.split(".", 1)[-1]
        if not settings.dataset_allowed(dataset):
            raise QueryRejected(
                f"Le dataset `{qualified}` n'est pas accessible via ce serveur MCP "
                f"(préfixes autorisés : {', '.join(settings.allowed_dataset_prefixes)})."
            )


def dry_run(
    client: bigquery.Client,
    sql: str,
    settings: Settings,
    *,
    email: str | None = None,
    tool: str = "bq_dry_run",
) -> DryRunResult:
    """Valide et estime une requête sans l'exécuter ni facturer d'octets."""
    cleaned = validate_read_only(sql)
    _check_datasets_allowed(cleaned, settings)

    config = bigquery.QueryJobConfig(
        dry_run=True,
        use_query_cache=False,
        labels=_job_labels(tool, email),
    )
    try:
        job = client.query(cleaned, job_config=config, location=settings.location)
    except (BadRequest, NotFound, Forbidden) as exc:
        raise BigQueryFailure(_humanize_bq_error(exc)) from exc
    except GoogleAPICallError as exc:  # pragma: no cover - réseau / quota
        raise BigQueryFailure(_humanize_bq_error(exc)) from exc

    columns: list[dict[str, str]] = []
    schema = getattr(job, "schema", None) or []
    for field_ in schema:
        columns.append(
            {
                "name": field_.name,
                "type": field_.field_type,
                "mode": field_.mode or "NULLABLE",
            }
        )

    referenced = [
        f"{ref.project}.{ref.dataset_id}.{ref.table_id}"
        for ref in (job.referenced_tables or [])
    ]

    return DryRunResult(
        statement_type=job.statement_type,
        total_bytes_processed=job.total_bytes_processed or 0,
        referenced_tables=referenced,
        columns=columns,
    )


def execute(
    client: bigquery.Client,
    sql: str,
    settings: Settings,
    *,
    max_rows: int | None = None,
    email: str | None = None,
    tool: str = "bq_query",
) -> tuple[QueryResult, DryRunResult]:
    """Exécute une requête de lecture après validation, estimation et plafonnement."""
    cleaned = validate_read_only(sql)
    estimate = dry_run(client, cleaned, settings, email=email, tool=tool)

    if not estimate.is_select:
        raise QueryRejected(
            f"BigQuery qualifie cette instruction de `{estimate.statement_type}` alors que "
            "seules les requêtes SELECT sont autorisées."
        )

    if estimate.total_bytes_processed > settings.max_bytes_billed:
        raise QueryRejected(
            "Requête refusée : elle scannerait "
            f"{human_bytes(estimate.total_bytes_processed)} alors que le plafond est "
            f"de {settings.max_bytes_billed_human} "
            f"(coût estimé {settings.estimated_cost_usd(estimate.total_bytes_processed):.4f} $). "
            "Ajoutez un filtre sur la colonne de partition (souvent `sale_date` ou "
            "`event_date`), restreignez les colonnes sélectionnées, ou visez une table "
            "`agg_*` / `fct_*` déjà agrégée."
        )

    limit = max_rows if max_rows is not None else settings.max_rows
    limit = max(1, min(limit, settings.max_rows_hard_limit))

    config = bigquery.QueryJobConfig(
        use_query_cache=True,
        maximum_bytes_billed=settings.max_bytes_billed,
        labels=_job_labels(tool, email),
        priority=bigquery.QueryPriority.INTERACTIVE,
    )

    started = dt.datetime.now(dt.timezone.utc)
    try:
        job = client.query(cleaned, job_config=config, location=settings.location)
        iterator = job.result(timeout=settings.query_timeout_seconds, max_results=limit + 1)
    except (BadRequest, NotFound, Forbidden) as exc:
        raise BigQueryFailure(_humanize_bq_error(exc)) from exc
    except GoogleAPICallError as exc:
        raise BigQueryFailure(_humanize_bq_error(exc)) from exc
    except TimeoutError as exc:
        raise BigQueryFailure(
            f"Requête interrompue après {settings.query_timeout_seconds}s. Réduisez la "
            "période analysée ou pré-agrégez les données."
        ) from exc

    columns = [field_.name for field_ in iterator.schema]
    rows: list[list[Any]] = []
    for row in iterator:
        if len(rows) >= limit:
            break
        rows.append([_to_jsonable(value) for value in row.values()])

    total_rows = iterator.total_rows if iterator.total_rows is not None else len(rows)
    elapsed = (dt.datetime.now(dt.timezone.utc) - started).total_seconds() * 1000

    result = QueryResult(
        columns=columns,
        rows=rows,
        total_rows=total_rows,
        truncated=total_rows > len(rows),
        total_bytes_processed=job.total_bytes_processed or 0,
        total_bytes_billed=job.total_bytes_billed or 0,
        cache_hit=bool(job.cache_hit),
        job_id=job.job_id or "",
        elapsed_ms=int(elapsed),
    )
    return result, estimate


def list_datasets(client: bigquery.Client, settings: Settings) -> list[dict[str, Any]]:
    """Liste les datasets visibles.

    L'API `datasets.list` renvoie des `DatasetListItem`, qui ne portent ni la
    région ni la description : les obtenir demanderait un appel `datasets.get`
    par dataset, coûteux et inutile ici puisque la région est celle du serveur.
    """
    datasets = []
    for dataset in client.list_datasets(project=settings.project):
        if not settings.dataset_allowed(dataset.dataset_id):
            continue
        datasets.append(
            {
                "dataset_id": dataset.dataset_id,
                "friendly_name": getattr(dataset, "friendly_name", None) or "",
            }
        )
    return sorted(datasets, key=lambda item: item["dataset_id"])


def list_tables(
    client: bigquery.Client, dataset_id: str, settings: Settings
) -> list[dict[str, Any]]:
    if not settings.dataset_allowed(dataset_id):
        raise QueryRejected(f"Le dataset `{dataset_id}` n'est pas accessible via ce serveur MCP.")
    try:
        tables = list(client.list_tables(f"{settings.project}.{dataset_id}"))
    except (NotFound, Forbidden) as exc:
        raise BigQueryFailure(_humanize_bq_error(exc)) from exc
    return [
        {"table_id": table.table_id, "type": table.table_type}
        for table in sorted(tables, key=lambda item: item.table_id)
    ]


def _metadata_query(
    client: bigquery.Client, sql: str, settings: Settings, email: str | None
) -> Any:
    config = bigquery.QueryJobConfig(
        use_query_cache=True,
        labels=_job_labels("inventory", email),
    )
    try:
        job = client.query(sql, job_config=config, location=settings.location)
        return job.result(timeout=settings.query_timeout_seconds)
    except (BadRequest, NotFound, Forbidden) as exc:
        raise BigQueryFailure(_humanize_bq_error(exc)) from exc
    except GoogleAPICallError as exc:
        raise BigQueryFailure(_humanize_bq_error(exc)) from exc


def is_transient_table(table_name: str) -> bool:
    """Tables de travail créées par dbt pendant un build incrémental.

    Elles apparaissent dans INFORMATION_SCHEMA, sont souvent vides, et les
    proposer à l'agent revient à lui offrir une source de chiffres faux.
    """
    return table_name.endswith(("__dbt_tmp", "__dbt_backup", "__dbt_new"))


def live_tables(
    client: bigquery.Client, settings: Settings, *, email: str | None = None
) -> list[dict[str, str]]:
    """Inventaire des tables réellement présentes dans le projet, via INFORMATION_SCHEMA.

    C'est la seule source de vérité sur les noms de datasets : le catalogue dbt
    embarqué peut avoir été généré depuis un manifest plus ancien que la
    production. La requête ne lit que des métadonnées, donc elle est gratuite.
    """
    sql = f"""
        select table_schema, table_name, table_type
        from `{settings.project}.{settings.information_schema_region}`.INFORMATION_SCHEMA.TABLES
        order by table_schema, table_name
    """
    tables = []
    for row in _metadata_query(client, sql, settings, email):
        dataset = row["table_schema"]
        if not settings.dataset_allowed(dataset) or is_transient_table(row["table_name"]):
            continue
        tables.append(
            {
                "dataset": dataset,
                "table": row["table_name"],
                "type": row["table_type"],
                "relation": f"{settings.project}.{dataset}.{row['table_name']}",
            }
        )
    return tables


def table_volumes(
    client: bigquery.Client, settings: Settings, *, email: str | None = None
) -> dict[str, dict[str, int]]:
    """Nombre de lignes et taille de chaque table, indexés par relation complète.

    Sert à repérer les tables vides : un modèle documenté mais sans données
    produit des réponses « zéro » que l'on prendrait pour un résultat métier.
    """
    sql = f"""
        select table_schema, table_name, total_rows, total_logical_bytes
        from `{settings.project}.{settings.information_schema_region}`
             .INFORMATION_SCHEMA.TABLE_STORAGE
    """
    volumes: dict[str, dict[str, int]] = {}
    for row in _metadata_query(client, sql, settings, email):
        dataset = row["table_schema"]
        if not settings.dataset_allowed(dataset) or is_transient_table(row["table_name"]):
            continue
        relation = f"{settings.project}.{dataset}.{row['table_name']}"
        volumes[relation] = {
            "rows": int(row["total_rows"] or 0),
            "bytes": int(row["total_logical_bytes"] or 0),
        }
    return volumes


def describe_table(client: bigquery.Client, reference: str, settings: Settings) -> dict[str, Any]:
    """Retourne schéma, partitionnement, taille et fraîcheur d'une table."""
    table_ref = reference.replace("`", "").strip()
    parts = table_ref.split(".")
    if len(parts) == 2:
        table_ref = f"{settings.project}.{table_ref}"
    elif len(parts) != 3:
        raise QueryRejected(
            f"Référence de table invalide : `{reference}`. Format attendu "
            "`dataset.table` ou `projet.dataset.table`."
        )

    dataset_id = table_ref.split(".")[1]
    if not settings.dataset_allowed(dataset_id):
        raise QueryRejected(f"Le dataset `{dataset_id}` n'est pas accessible via ce serveur MCP.")

    try:
        table = client.get_table(table_ref)
    except (NotFound, Forbidden, BadRequest) as exc:
        raise BigQueryFailure(_humanize_bq_error(exc)) from exc

    partitioning = None
    if table.time_partitioning is not None:
        partitioning = {
            "type": table.time_partitioning.type_,
            "field": table.time_partitioning.field,
            "require_filter": bool(table.require_partition_filter),
        }
    elif table.range_partitioning is not None:
        partitioning = {"type": "RANGE", "field": table.range_partitioning.field}

    return {
        "table": table_ref,
        "type": table.table_type,
        "description": table.description,
        "num_rows": table.num_rows,
        "size_bytes": table.num_bytes,
        "created": table.created.isoformat() if table.created else None,
        "last_modified": table.modified.isoformat() if table.modified else None,
        "partitioning": partitioning,
        "clustering_fields": table.clustering_fields,
        "columns": [_flatten_field(field_) for field_ in table.schema],
    }


def _flatten_field(field_: bigquery.SchemaField, prefix: str = "") -> dict[str, Any]:
    entry: dict[str, Any] = {
        "name": f"{prefix}{field_.name}",
        "type": field_.field_type,
        "mode": field_.mode or "NULLABLE",
    }
    if field_.description:
        entry["description"] = field_.description
    if field_.fields:
        entry["fields"] = [
            _flatten_field(child, prefix=f"{prefix}{field_.name}.") for child in field_.fields
        ]
    return entry


def _to_jsonable(value: Any) -> Any:
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if isinstance(value, decimal.Decimal):
        return float(value)
    if isinstance(value, (dt.datetime, dt.date, dt.time)):
        return value.isoformat()
    if isinstance(value, dt.timedelta):
        return value.total_seconds()
    if isinstance(value, bytes):
        return value.hex()
    if isinstance(value, dict):
        return {key: _to_jsonable(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_to_jsonable(item) for item in value]
    return str(value)


def _humanize_bq_error(exc: Exception) -> str:
    message = getattr(exc, "message", None) or str(exc)
    if isinstance(exc, Forbidden):
        return (
            f"Accès refusé par BigQuery : {message}\n\n"
            "Votre compte Google n'a pas les droits sur cette ressource. Demandez "
            "`roles/bigquery.jobUser` sur le projet et `roles/bigquery.dataViewer` sur le "
            "dataset concerné à l'équipe data."
        )
    if isinstance(exc, NotFound):
        return (
            f"Ressource introuvable : {message}\n\n"
            "Vérifiez le nom du dataset et de la table avec `bq_list_datasets` / "
            "`bq_list_tables`, ou cherchez le modèle dbt avec `dbt_search_models`."
        )
    if "maximum bytes billed" in message.lower():
        return (
            f"Requête arrêtée par le plafond d'octets facturés : {message}\n\n"
            "Filtrez sur la colonne de partition ou visez une table déjà agrégée."
        )
    return f"Erreur BigQuery : {message}"
