"""Lecture et interrogation du catalogue dbt embarqué (`data/dbt_context.json`).

L'artefact est produit par `scripts/build_context_from_warehouse.py` (métadonnées
publiées par la production, source de référence) ou par `scripts/build_dbt_context.py`
(manifest dbt local). Il est chargé une fois au démarrage : moins d'un mégaoctet de
JSON, donc négligeable, et cela évite de dépendre de la présence du répertoire
`target/` sur le poste de l'utilisateur.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any

DEFAULT_CONTEXT_PATH = Path(__file__).resolve().parent.parent / "data" / "dbt_context.json"


class CatalogUnavailable(RuntimeError):
    """L'artefact de contexte dbt est absent ou illisible."""


@dataclass
class DbtCatalog:
    generated_at: str
    dbt_project: str
    target_hint: str
    business_params: dict[str, Any]
    models: list[dict[str, Any]]
    sources: list[dict[str, Any]]
    exposures: list[dict[str, Any]]

    # ------------------------------------------------------------- recherche

    def model(self, name: str) -> dict[str, Any] | None:
        wanted = name.strip().lower()
        for model in self.models:
            if model["name"].lower() == wanted:
                return model
        # Tolère qu'on passe une relation complète ou un `dataset.table`.
        for model in self.models:
            relation = (model.get("relation") or "").lower()
            if relation and (relation == wanted or relation.endswith(f".{wanted}")):
                return model
        return None

    def source(self, name: str) -> dict[str, Any] | None:
        wanted = name.strip().lower()
        for source in self.sources:
            if source["name"].lower() == wanted:
                return source
            relation = (source.get("relation") or "").lower()
            if relation and (relation == wanted or relation.endswith(f".{wanted}")):
                return source
        return None

    def search(
        self,
        query: str,
        *,
        layer: str | None = None,
        domain: str | None = None,
        limit: int = 15,
    ) -> list[dict[str, Any]]:
        """Recherche par nom, tag, description et nom de colonne, avec un score simple."""
        terms = [term for term in query.lower().split() if term]
        results: list[tuple[int, dict[str, Any]]] = []

        for model in self.models:
            if layer and (model.get("layer") or "").lower() != layer.lower():
                continue
            if domain and (model.get("domain") or "").lower() != domain.lower():
                continue

            score = 0
            name = model["name"].lower()
            description = (model.get("description") or "").lower()
            tags = " ".join(model.get("tags") or []).lower()
            columns = " ".join(column["name"].lower() for column in model.get("columns") or [])

            for term in terms:
                if term == name:
                    score += 100
                elif term in name:
                    score += 40
                if term in tags:
                    score += 15
                if term in description:
                    score += 8
                if term in columns:
                    score += 5

            if not terms:
                score = 1
            if score > 0:
                results.append((score, model))

        results.sort(key=lambda item: (-item[0], item[1]["name"]))
        return [model for _, model in results[:limit]]

    def columns_matching(self, fragment: str, limit: int = 40) -> list[dict[str, str]]:
        """Trouve dans quels modèles apparaît une colonne, pour lever une ambiguïté de nommage."""
        wanted = fragment.strip().lower()
        matches: list[dict[str, str]] = []
        for model in self.models:
            for column in model.get("columns") or []:
                if wanted in column["name"].lower():
                    matches.append(
                        {
                            "model": model["name"],
                            "column": column["name"],
                            "type": column.get("type", ""),
                            "description": column.get("description", ""),
                            "relation": model.get("relation") or "",
                        }
                    )
                    if len(matches) >= limit:
                        return matches
        return matches

    def lineage(self, name: str, depth: int = 1) -> dict[str, Any] | None:
        """Retourne les ascendants et descendants d'un modèle jusqu'à `depth` niveaux."""
        model = self.model(name)
        if model is None:
            return None

        by_name = {item["name"]: item for item in self.models}

        def walk(start: str, key: str, level: int) -> list[str]:
            if level <= 0:
                return []
            node = by_name.get(start)
            if node is None:
                return []
            direct = list(node.get(key) or [])
            collected = list(direct)
            for child in direct:
                collected.extend(walk(child, key, level - 1))
            return sorted(set(collected))

        return {
            "model": model["name"],
            "relation": model.get("relation"),
            "upstream": walk(model["name"], "depends_on", depth),
            "downstream": walk(model["name"], "referenced_by", depth),
            "exposures": [
                exposure["name"]
                for exposure in self.exposures
                if model["name"] in (exposure.get("depends_on") or [])
            ],
        }

    def overview(self) -> dict[str, Any]:
        """Vue d'ensemble compacte, pensée pour être chargée en début de conversation."""
        by_layer: dict[str, list[str]] = {}
        for model in self.models:
            if not model.get("queryable"):
                continue
            key = f"{model.get('layer')}/{model.get('domain') or '-'}"
            by_layer.setdefault(key, []).append(model["name"])
        return {
            "dbt_project": self.dbt_project,
            "target": self.target_hint,
            "generated_at": self.generated_at,
            "business_params": self.business_params,
            "models_by_layer": {key: sorted(value) for key, value in sorted(by_layer.items())},
            "counts": {
                "models": len(self.models),
                "sources": len(self.sources),
                "exposures": len(self.exposures),
            },
        }


@lru_cache(maxsize=4)
def load_dbt_catalog(path: Path | None = None) -> DbtCatalog:
    context_path = path or DEFAULT_CONTEXT_PATH
    if not context_path.exists():
        raise CatalogUnavailable(
            f"Catalogue dbt introuvable ({context_path}). Régénérez-le avec "
            "`python mcp_server/scripts/build_context_from_warehouse.py` depuis la racine "
            "du repo."
        )
    try:
        payload = json.loads(context_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise CatalogUnavailable(f"Catalogue dbt illisible ({context_path}) : {exc}") from exc

    return DbtCatalog(
        generated_at=payload.get("generated_at", "inconnu"),
        dbt_project=payload.get("dbt_project", "ikks_data_lab"),
        target_hint=payload.get("target_hint", "prod"),
        business_params=payload.get("business_params") or {},
        models=payload.get("models") or [],
        sources=payload.get("sources") or [],
        exposures=payload.get("exposures") or [],
    )
