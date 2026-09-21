"""Tests des helpers BigQuery avec un client simulé.

`list_datasets` a réellement planté en production sur `DatasetListItem`, qui
n'expose pas `location` contrairement à un `Dataset` complet : le faux client
ci-dessous reproduit fidèlement cette différence pour éviter la régression.
"""

from __future__ import annotations

import datetime as dt
import decimal

import pytest

from ikks_bq_mcp.bigquery import QueryRejected, _to_jsonable, list_datasets, list_tables
from ikks_bq_mcp.config import Settings


class FauxDatasetListItem:
    """Ce que renvoie réellement `datasets.list` : ni région, ni description."""

    def __init__(self, dataset_id: str) -> None:
        self.dataset_id = dataset_id
        self.project = "ikks-data-lab"
        self.full_dataset_id = f"ikks-data-lab:{dataset_id}"


class FauxTableListItem:
    def __init__(self, table_id: str, table_type: str = "TABLE") -> None:
        self.table_id = table_id
        self.table_type = table_type


class FauxClient:
    def __init__(self, datasets: list[str], tables: list[str] | None = None) -> None:
        self._datasets = datasets
        self._tables = tables or []

    def list_datasets(self, project: str | None = None):
        return [FauxDatasetListItem(nom) for nom in self._datasets]

    def list_tables(self, reference: str):
        return [FauxTableListItem(nom) for nom in self._tables]


def test_liste_des_datasets_sans_attribut_region() -> None:
    client = FauxClient(["mart_gold_retail", "raw", "prod_silver_staging"])
    resultat = list_datasets(client, Settings())
    assert [item["dataset_id"] for item in resultat] == [
        "mart_gold_retail",
        "prod_silver_staging",
        "raw",
    ]
    assert all("friendly_name" in item for item in resultat)


def test_liste_des_datasets_filtree_par_allowlist() -> None:
    client = FauxClient(["mart_gold_retail", "raw", "quarantine"])
    settings = Settings(allowed_dataset_prefixes=("mart_gold_",))
    assert [item["dataset_id"] for item in list_datasets(client, settings)] == [
        "mart_gold_retail"
    ]


def test_liste_des_tables_refusee_hors_allowlist() -> None:
    client = FauxClient([], ["fct_sales"])
    settings = Settings(allowed_dataset_prefixes=("mart_gold_",))
    with pytest.raises(QueryRejected, match="raw"):
        list_tables(client, "raw", settings)


@pytest.mark.parametrize(
    ("valeur", "attendu"),
    [
        (None, None),
        ("texte", "texte"),
        (42, 42),
        (decimal.Decimal("1234.56"), 1234.56),
        (dt.date(2026, 9, 20), "2026-09-20"),
        (dt.datetime(2026, 9, 20, 4, 44, 11), "2026-09-20T04:44:11"),
        (dt.time(4, 44), "04:44:00"),
        (b"\x01\xff", "01ff"),
        ([decimal.Decimal("1")], [1.0]),
        ({"cle": dt.date(2026, 1, 1)}, {"cle": "2026-01-01"}),
    ],
)
def test_conversion_des_types_bigquery(valeur: object, attendu: object) -> None:
    # Les NUMERIC de `fct_sales` arrivent en Decimal et les dates en objets date :
    # sans conversion, la sérialisation de la réponse MCP échouerait.
    assert _to_jsonable(valeur) == attendu
