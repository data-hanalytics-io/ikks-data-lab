#!/usr/bin/env python3
"""Construit le contexte dbt depuis les métadonnées de production, sans dépôt dbt local.

dbt publie à chaque run ses artefacts dans le dataset Elementary de production
(`dbt_models`, `dbt_columns`, `dbt_tests`, `dbt_sources`, `dbt_exposures`). Cette
source a deux avantages décisifs sur le manifest local : elle décrit la production
réellement déployée — noms de datasets compris — et elle ne suppose pas d'avoir une
copie à jour du projet dbt sur son poste.

L'existence de chaque table est vérifiée dans INFORMATION_SCHEMA : un modèle
documenté mais absent de l'entrepôt est marqué non interrogeable plutôt que
proposé à tort à l'agent.

Usage :
    python mcp_server/scripts/build_context_from_warehouse.py
    python mcp_server/scripts/build_context_from_warehouse.py \
        --elementary-dataset prod_obs_elementary

Le SQL des modèles n'est pas publié par Elementary : les entrées `sql` restent
vides, et seul `build_dbt_context.py` (manifest local) peut les remplir.
"""

from __future__ import annotations

import argparse
import dataclasses
import datetime as dt
import json
import sys
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[2]
SRC_DIR = REPO_ROOT / "mcp_server" / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from _context_common import (  # noqa: E402  (dépend de l'ajustement de sys.path)
    clean_relation,
    dedupe,
    domain_from,
    layer_from,
    load_business_params,
    short_name,
    squash,
    write_context,
)

from ikks_bq_mcp import bigquery as bq  # noqa: E402
from ikks_bq_mcp.auth import GoogleAuthManager  # noqa: E402
from ikks_bq_mcp.config import Settings, load_settings  # noqa: E402

DEFAULT_OUTPUT = REPO_ROOT / "mcp_server" / "src" / "ikks_bq_mcp" / "data" / "dbt_context.json"
DBT_PROJECT_FILE = REPO_ROOT / "dbt_project.yml"

PACKAGE = "ikks_data_lab"
# Les schémas `ci_*` (validation de PR) et `dev_*` (bacs à sable) ne doivent jamais
# servir de référence à une analyse : seule la production est retenue.
NON_PRODUCTION_PREFIXES = ("ci_", "dev_", "wip_")


def parse_json_field(value: Any) -> Any:
    """Elementary sérialise listes et dictionnaires en chaînes JSON."""
    if value is None or isinstance(value, (list, dict)):
        return value
    try:
        return json.loads(value)
    except (TypeError, ValueError):
        return None


def is_production(schema: str | None) -> bool:
    schema = schema or ""
    return bool(schema) and not schema.startswith(NON_PRODUCTION_PREFIXES)


def fetch(client: Any, sql: str, settings: Settings) -> list[dict[str, Any]]:
    job = client.query(sql, location=settings.location)
    return [dict(row) for row in job.result(timeout=settings.query_timeout_seconds)]


def partition_field(raw: Any) -> str | None:
    parsed = parse_json_field(raw)
    if isinstance(parsed, dict):
        return parsed.get("field")
    if isinstance(parsed, str):
        return parsed
    return None


def build_models(
    rows: list[dict[str, Any]],
    columns_by_parent: dict[str, list[dict[str, Any]]],
    tests_by_parent: dict[str, list[str]],
    children: dict[str, list[str]],
    live_relations: set[str],
    volumes: dict[str, dict[str, int]],
) -> list[dict[str, Any]]:
    models = []
    for row in rows:
        meta = parse_json_field(row.get("meta")) or {}
        tags = dedupe(parse_json_field(row.get("tags")) or [])
        path = row.get("path")
        relation = clean_relation(
            f"{row['database_name']}.{row['schema_name']}.{row.get('alias') or row['name']}"
        )
        materialized = row.get("materialization")
        models.append(
            {
                "name": row["name"],
                "unique_id": row["unique_id"],
                "layer": layer_from(path, meta),
                "domain": domain_from(tags, path, row.get("schema_name")),
                "materialized": materialized,
                "relation": relation,
                # L'entrepôt tranche : `ephemeral` n'existe pas physiquement, et un
                # modèle dont la table a disparu ne doit pas être proposé.
                "queryable": materialized != "ephemeral" and relation in live_relations,
                "description": squash(row.get("description")),
                "tags": tags,
                "path": f"models/{path}" if path else None,
                "owner": meta.get("owner") or meta.get("owner_email"),
                "tier": meta.get("tier"),
                "contains_pii": bool(meta.get("contains_pii")),
                "partition_by": partition_field(row.get("bigquery_partition_by")),
                "cluster_by": parse_json_field(row.get("bigquery_cluster_by")) or [],
                "row_count": volumes.get(relation, {}).get("rows"),
                "columns": columns_by_parent.get(row["unique_id"], []),
                "depends_on": sorted(
                    {
                        short_name(parent)
                        for parent in parse_json_field(row.get("depends_on_nodes")) or []
                    }
                ),
                "referenced_by": sorted(set(children.get(row["unique_id"], []))),
                "tests": tests_by_parent.get(row["unique_id"], []),
                "sql": "",
            }
        )
    return sorted(models, key=lambda item: item["name"])


def build_context(settings: Settings, elementary_dataset: str) -> dict[str, Any]:
    credentials = GoogleAuthManager(settings).credentials()
    client = bq.build_client(credentials, settings)
    prefix = f"`{settings.project}.{elementary_dataset}`"

    model_rows = [
        row
        for row in fetch(
            client,
            f"""
            select unique_id, name, alias, materialization, tags, meta, description,
                   database_name, schema_name, path, depends_on_nodes,
                   bigquery_partition_by, bigquery_cluster_by, package_name
            from {prefix}.dbt_models
            where package_name = '{PACKAGE}'
            """,
            settings,
        )
        if is_production(row.get("schema_name"))
    ]
    if not model_rows:
        raise SystemExit(
            f"Aucun modèle trouvé dans {prefix}.dbt_models pour le package `{PACKAGE}`. "
            "Vérifiez le dataset Elementary et vos droits de lecture."
        )
    known_ids = {row["unique_id"] for row in model_rows}

    column_rows = fetch(
        client,
        f"""
        select parent_unique_id, name, data_type, description
        from {prefix}.dbt_columns
        where resource_type = 'model'
        order by parent_unique_id, name
        """,
        settings,
    )
    columns_by_parent: dict[str, list[dict[str, Any]]] = {}
    for row in column_rows:
        entry: dict[str, Any] = {"name": row["name"]}
        if row.get("data_type"):
            entry["type"] = row["data_type"]
        if row.get("description"):
            entry["description"] = squash(row["description"])
        columns_by_parent.setdefault(row["parent_unique_id"], []).append(entry)

    test_rows = fetch(
        client,
        f"""
        select parent_model_unique_id, test_original_name, short_name, test_column_name
        from {prefix}.dbt_tests
        """,
        settings,
    )
    tests_by_parent: dict[str, list[str]] = {}
    for row in test_rows:
        parent = row.get("parent_model_unique_id")
        if not parent:
            continue
        name = row.get("test_original_name") or row.get("short_name") or "test"
        column = row.get("test_column_name")
        label = f"{name}({column})" if column else name
        tests_by_parent.setdefault(parent, []).append(label)
    tests_by_parent = {key: sorted(set(value)) for key, value in tests_by_parent.items()}

    source_rows = fetch(
        client,
        f"""
        select unique_id, source_name, name, relation_name, description, source_description,
               loaded_at_field, schema_name
        from {prefix}.dbt_sources
        """,
        settings,
    )
    exposure_rows = fetch(
        client,
        f"""
        select name, type, url, owner_name, owner_email, description, depends_on_nodes
        from {prefix}.dbt_exposures
        """,
        settings,
    )

    # Lineage descendant, restreint aux nœuds connus pour ne pas exposer de hash de test.
    children: dict[str, list[str]] = {}
    for row in model_rows:
        for parent in parse_json_field(row.get("depends_on_nodes")) or []:
            children.setdefault(parent, []).append(row["name"])
    for row in exposure_rows:
        for parent in parse_json_field(row.get("depends_on_nodes")) or []:
            children.setdefault(parent, []).append(row["name"])

    live_relations = {item["relation"] for item in bq.live_tables(client, settings)}
    volumes = bq.table_volumes(client, settings)
    models = build_models(
        model_rows, columns_by_parent, tests_by_parent, children, live_relations, volumes
    )

    sources = sorted(
        (
            {
                "name": f"{row['source_name']}.{row['name']}",
                "unique_id": row["unique_id"],
                "relation": clean_relation(row.get("relation_name")),
                "description": squash(row.get("description") or row.get("source_description")),
                "loaded_at_field": row.get("loaded_at_field"),
                "columns": columns_by_parent.get(row["unique_id"], []),
                "referenced_by": sorted(set(children.get(row["unique_id"], []))),
            }
            for row in source_rows
        ),
        key=lambda item: item["name"],
    )
    exposures = sorted(
        (
            {
                "name": row["name"],
                "type": row.get("type"),
                "url": row.get("url"),
                "owner": row.get("owner_name") or row.get("owner_email"),
                "description": squash(row.get("description")),
                "depends_on": sorted(
                    {
                        short_name(parent)
                        for parent in parse_json_field(row.get("depends_on_nodes")) or []
                        if parent in known_ids
                    }
                ),
            }
            for row in exposure_rows
        ),
        key=lambda item: item["name"],
    )

    absents = [model["name"] for model in models if not model["queryable"]]
    if absents:
        apercu = ", ".join(absents[:8]) + ("…" if len(absents) > 8 else "")
        print(
            f"Note : {len(absents)} modèle(s) documenté(s) n'ont pas de table dans l'entrepôt "
            f"et sont marqués non interrogeables ({apercu}).",
            file=sys.stderr,
        )

    vides = [model["name"] for model in models if model["queryable"] and model["row_count"] == 0]
    if vides:
        print(
            f"ATTENTION : {len(vides)} table(s) de production sont vides et donneront des "
            f"résultats à zéro sans erreur ({', '.join(vides)}).",
            file=sys.stderr,
        )

    return {
        "generated_at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
        "dbt_project": PACKAGE,
        "dbt_version": None,
        "manifest_generated_at": None,
        "source": f"{settings.project}.{elementary_dataset}",
        "target_hint": "prod",
        "business_params": load_business_params(DBT_PROJECT_FILE),
        "models": models,
        "sources": sources,
        "exposures": exposures,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--elementary-dataset", default="prod_obs_elementary")
    args = parser.parse_args()

    # Les mêmes variables d'environnement que le serveur (projet, région, mode
    # d'authentification), mais sans l'allowlist de datasets : le contexte doit
    # décrire tout le périmètre de production, quel que soit le filtrage d'usage.
    settings = dataclasses.replace(load_settings(), allowed_dataset_prefixes=())
    context = build_context(settings, args.elementary_dataset)
    write_context(context, args.output, REPO_ROOT)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
