"""Lecture du catalogue de KPI (`data/kpis.yml`).

Ce catalogue est la définition canonique des indicateurs IKKS. L'agent doit s'y
référer avant d'écrire du SQL : cela évite qu'une conversation redéfinisse le
« CA » ou le « churn » à sa façon et produise un chiffre qui ne correspond à rien
de ce qui est affiché en BI.
"""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml

DEFAULT_KPI_PATH = Path(__file__).resolve().parent.parent / "data" / "kpis.yml"


class KpiCatalogUnavailable(RuntimeError):
    """Le catalogue de KPI est absent ou invalide."""


@dataclass
class KpiCatalog:
    version: int
    updated_at: str
    owner: str
    conventions: dict[str, str]
    kpis: list[dict[str, Any]]

    def get(self, kpi_id: str) -> dict[str, Any] | None:
        wanted = kpi_id.strip().lower().replace("-", "_")
        for kpi in self.kpis:
            if kpi["id"].lower() == wanted:
                return kpi
        for kpi in self.kpis:
            if wanted in kpi.get("label", "").lower():
                return kpi
        return None

    def search(self, query: str, *, domain: str | None = None) -> list[dict[str, Any]]:
        terms = [term for term in query.lower().split() if term]
        results: list[tuple[int, dict[str, Any]]] = []
        for kpi in self.kpis:
            if domain and kpi.get("domain") != domain:
                continue
            haystack = " ".join(
                [
                    kpi["id"],
                    kpi.get("label", ""),
                    kpi.get("definition", ""),
                    kpi.get("formula", ""),
                    kpi.get("primary_source", ""),
                ]
            ).lower()
            score = sum(
                20 if term in kpi["id"].lower() else 5 for term in terms if term in haystack
            )
            if not terms:
                score = 1
            if score:
                results.append((score, kpi))
        results.sort(key=lambda item: (-item[0], item[1]["id"]))
        return [kpi for _, kpi in results]

    def summary(self) -> list[dict[str, str]]:
        return [
            {
                "id": kpi["id"],
                "label": kpi.get("label", ""),
                "domain": kpi.get("domain", ""),
                "unit": str(kpi.get("unit", "")),
                "primary_source": kpi.get("primary_source", ""),
            }
            for kpi in self.kpis
        ]

    def domains(self) -> list[str]:
        return sorted({kpi.get("domain", "") for kpi in self.kpis if kpi.get("domain")})


@lru_cache(maxsize=4)
def load_kpi_catalog(path: Path | None = None) -> KpiCatalog:
    kpi_path = path or DEFAULT_KPI_PATH
    if not kpi_path.exists():
        raise KpiCatalogUnavailable(f"Catalogue de KPI introuvable ({kpi_path}).")
    try:
        payload = yaml.safe_load(kpi_path.read_text(encoding="utf-8")) or {}
    except yaml.YAMLError as exc:
        raise KpiCatalogUnavailable(f"Catalogue de KPI invalide ({kpi_path}) : {exc}") from exc

    kpis = payload.get("kpis") or []
    missing_id = [index for index, kpi in enumerate(kpis) if not kpi.get("id")]
    if missing_id:
        raise KpiCatalogUnavailable(
            f"Entrées de KPI sans `id` aux positions {missing_id} dans {kpi_path}."
        )

    return KpiCatalog(
        version=int(payload.get("version", 1)),
        updated_at=str(payload.get("updated_at", "inconnu")),
        owner=str(payload.get("owner", "")),
        conventions=payload.get("conventions") or {},
        kpis=kpis,
    )
