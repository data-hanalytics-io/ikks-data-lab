#!/usr/bin/env python3
"""Compile `target/manifest.json` en un artefact de contexte léger, embarqué dans le package.

Cette variante lit le manifest dbt local. Elle n'est pertinente que si l'on
dispose d'une copie à jour du projet dbt de production : sinon le contexte décrit
des tables qui n'existent plus, et `build_context_from_warehouse.py` — qui lit les
métadonnées publiées par la production — est le bon outil.

Son intérêt propre : le manifest contient le SQL des modèles, qu'Elementary ne
publie pas.

Usage :
    python mcp_server/scripts/build_dbt_context.py
    python mcp_server/scripts/build_dbt_context.py --manifest target/manifest.json

À relancer après tout `dbt docs generate` / `dbt compile --target prod` qui
modifie la documentation des modèles.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import sys
from pathlib import Path
from typing import Any

from _context_common import (
    clean_relation,
    dedupe,
    domain_from,
    layer_from,
    load_business_params,
    short_name,
    squash,
    write_context,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_MANIFEST = REPO_ROOT / "target" / "manifest.json"
DEFAULT_OUTPUT = REPO_ROOT / "mcp_server" / "src" / "ikks_bq_mcp" / "data" / "dbt_context.json"
DBT_PROJECT_FILE = REPO_ROOT / "dbt_project.yml"

PACKAGE = "ikks_data_lab"


def build_columns(node: dict[str, Any]) -> list[dict[str, Any]]:
    columns = []
    for name, column in (node.get("columns") or {}).items():
        entry: dict[str, Any] = {"name": name}
        if column.get("data_type"):
            entry["type"] = column["data_type"]
        if column.get("description"):
            entry["description"] = squash(column["description"])
        columns.append(entry)
    return columns


def partition_field(config: dict[str, Any]) -> str | None:
    raw = config.get("partition_by")
    if isinstance(raw, dict):
        return raw.get("field")
    if isinstance(raw, str):
        return raw
    return None


def collect_tests(manifest: dict[str, Any]) -> dict[str, list[str]]:
    """Associe à chaque modèle la liste lisible de ses tests dbt."""
    tests: dict[str, list[str]] = {}
    for node in manifest["nodes"].values():
        if node.get("resource_type") != "test":
            continue
        test_meta = node.get("test_metadata") or {}
        name = test_meta.get("name") or node.get("name", "")
        column = node.get("column_name")
        label = f"{name}({column})" if column else name
        for parent in node.get("depends_on", {}).get("nodes", []):
            tests.setdefault(parent, []).append(label)
    return {key: sorted(set(value)) for key, value in tests.items()}


def build_context(manifest_path: Path) -> dict[str, Any]:
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    tests_by_node = collect_tests(manifest)

    # Lineage descendant : qui consomme quoi. Les nœuds de test sont exclus, leur
    # `unique_id` étant un hash illisible qui polluerait le lineage présenté.
    children: dict[str, list[str]] = {}
    for unique_id, node in {**manifest["nodes"], **manifest.get("exposures", {})}.items():
        if node.get("resource_type") not in {"model", "snapshot", "exposure"}:
            continue
        for parent in node.get("depends_on", {}).get("nodes", []):
            children.setdefault(parent, []).append(short_name(unique_id))

    models: list[dict[str, Any]] = []
    for unique_id, node in manifest["nodes"].items():
        if node.get("resource_type") != "model" or node.get("package_name") != PACKAGE:
            continue
        config = node.get("config", {}) or {}
        meta = config.get("meta") or {}
        materialized = config.get("materialized")
        tags = dedupe(node.get("tags", []))
        entry: dict[str, Any] = {
            "name": node["name"],
            "unique_id": unique_id,
            "layer": layer_from(node.get("path"), meta),
            "domain": domain_from(tags, node.get("path"), node.get("schema")),
            "materialized": materialized,
            "relation": clean_relation(node.get("relation_name")),
            "queryable": materialized != "ephemeral",
            "description": squash(node.get("description")),
            "tags": tags,
            "path": node.get("original_file_path"),
            "owner": meta.get("owner") or meta.get("owner_email"),
            "tier": meta.get("tier"),
            "contains_pii": bool(meta.get("contains_pii")),
            "partition_by": partition_field(config),
            "cluster_by": config.get("cluster_by") or [],
            "columns": build_columns(node),
            "depends_on": sorted(
                {
                    short_name(parent)
                    for parent in node.get("depends_on", {}).get("nodes", [])
                }
            ),
            "referenced_by": sorted(set(children.get(unique_id, []))),
            "tests": tests_by_node.get(unique_id, []),
            "sql": node.get("raw_code") or "",
        }
        models.append(entry)

    sources: list[dict[str, Any]] = []
    for unique_id, node in manifest.get("sources", {}).items():
        sources.append(
            {
                "name": f"{node['source_name']}.{node['name']}",
                "unique_id": unique_id,
                "relation": clean_relation(node.get("relation_name")),
                "description": squash(node.get("description")),
                "loaded_at_field": node.get("loaded_at_field"),
                "columns": build_columns(node),
                "referenced_by": sorted(set(children.get(unique_id, []))),
            }
        )

    exposures: list[dict[str, Any]] = []
    for node in manifest.get("exposures", {}).values():
        exposures.append(
            {
                "name": node["name"],
                "type": node.get("type"),
                "url": node.get("url"),
                "owner": (node.get("owner") or {}).get("name")
                or (node.get("owner") or {}).get("email"),
                "description": squash(node.get("description")),
                "depends_on": sorted(
                    {short_name(parent) for parent in node.get("depends_on", {}).get("nodes", [])}
                ),
            }
        )

    relations = [model["relation"] or "" for model in models]
    target_hint = (
        "prod" if any(".prod_" in rel or ".mart_" in rel for rel in relations) else "dev"
    )

    return {
        "generated_at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
        "dbt_project": manifest["metadata"].get("project_name", PACKAGE),
        "dbt_version": manifest["metadata"].get("dbt_version"),
        "manifest_generated_at": manifest["metadata"].get("generated_at"),
        "source": str(manifest_path),
        "target_hint": target_hint,
        "business_params": load_business_params(DBT_PROJECT_FILE),
        "models": sorted(models, key=lambda item: item["name"]),
        "sources": sorted(sources, key=lambda item: item["name"]),
        "exposures": sorted(exposures, key=lambda item: item["name"]),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    args = parser.parse_args()

    if not args.manifest.exists():
        print(
            f"manifest introuvable : {args.manifest}\n"
            "Lancez d'abord `dbt compile --target prod` (ou `dbt docs generate --target prod`).",
            file=sys.stderr,
        )
        return 1

    context = build_context(args.manifest)
    write_context(context, args.output, REPO_ROOT)
    if context["target_hint"] != "prod":
        print(
            "ATTENTION : les relations pointent vers un dataset de dev. Régénérez le "
            "manifest avec `--target prod` pour que les collaborateurs interrogent la prod.",
            file=sys.stderr,
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
