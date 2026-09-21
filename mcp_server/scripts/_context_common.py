"""Règles partagées par les deux générateurs de contexte dbt.

Le contexte peut être construit depuis deux sources : le manifest dbt local
(`build_dbt_context.py`) ou les métadonnées de production exposées par Elementary
(`build_context_from_warehouse.py`). Les deux doivent produire exactement la même
structure, sinon `DbtCatalog` et les tests divergent : les conventions de couche,
de domaine et de nommage vivent donc ici.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import yaml

# Variables métier de `dbt_project.yml` : elles portent la définition canonique du
# churn, des paliers VIP, etc. et doivent être visibles par l'agent.
BUSINESS_VARS = (
    "analysis_start_date",
    "churn_window_days",
    "vip_platinum_percentile",
    "vip_gold_percentile",
    "vip_silver_percentile",
    "incremental_lookback_days",
    "ml_forecast_horizon_days",
    "start_date",
    "gcp_project",
)

LAYER_BY_PATH_PREFIX = {
    "0_staging": "silver",
    "1_intermediate": "silver",
    "2_marts": "gold",
}


def clean_relation(relation: str | None) -> str | None:
    if not relation:
        return None
    return relation.replace("`", "")


def squash(text: str | None) -> str:
    """Normalise les blancs d'une description multi-lignes."""
    return " ".join((text or "").split())


def dedupe(values: list[str]) -> list[str]:
    """Préserve l'ordre en supprimant les doublons (les tags dbt héritent en cascade)."""
    seen: set[str] = set()
    out: list[str] = []
    for value in values:
        if value not in seen:
            seen.add(value)
            out.append(value)
    return out


def short_name(unique_id: str) -> str:
    return unique_id.split(".")[-1]


def layer_from(path: str | None, meta: dict[str, Any] | None) -> str:
    """Couche médaillon, déduite du `meta` déclaré sinon de l'arborescence."""
    if meta and meta.get("medallion_layer"):
        return str(meta["medallion_layer"])
    first = (path or "").split("/")[0]
    return LAYER_BY_PATH_PREFIX.get(first, "unknown")


def domain_from(tags: list[str] | None, path: str | None, schema: str | None = None) -> str | None:
    """Domaine métier : tag `domain:<x>`, sinon dossier parent, sinon suffixe du schéma.

    Le dossier ne renseigne rien pour un modèle posé à la racine d'une couche
    (`2_marts/ml_store_clusters.sql`) : le schéma de destination (`mart_gold_ml`)
    est alors le seul indice disponible.
    """
    for tag in tags or []:
        if tag.startswith("domain:"):
            return tag.split(":", 1)[1]

    directories = [part for part in (path or "").split("/") if part][:-1]
    if len(directories) >= 2:
        return directories[-1]

    if schema and "_" in schema:
        return schema.rsplit("_", 1)[-1]
    return None


def load_business_params(dbt_project_file: Path) -> dict[str, Any]:
    if not dbt_project_file.exists():
        return {}
    project = yaml.safe_load(dbt_project_file.read_text(encoding="utf-8")) or {}
    project_vars = project.get("vars") or {}
    return {key: project_vars[key] for key in BUSINESS_VARS if key in project_vars}


def write_context(context: dict[str, Any], output: Path, repo_root: Path) -> None:
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(
        json.dumps(context, ensure_ascii=False, indent=1, sort_keys=False), encoding="utf-8"
    )
    size_kb = output.stat().st_size / 1024
    queryable = sum(1 for model in context["models"] if model.get("queryable"))
    print(
        f"Contexte écrit dans {output.relative_to(repo_root)} "
        f"({size_kb:.0f} Ko, {len(context['models'])} modèles dont {queryable} interrogeables, "
        f"{len(context['sources'])} sources, {len(context['exposures'])} exposures, "
        f"cible détectée : {context['target_hint']})"
    )
