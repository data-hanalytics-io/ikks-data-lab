"""Tests du contexte embarqué : catalogue dbt et catalogue de KPI.

Le test central est `test_chaque_kpi_pointe_vers_un_modele_existant` : il garantit
que le catalogue de KPI ne dérive pas du modèle de données réel. Si un modèle dbt
est renommé, c'est ici que ça casse, avant que la définition devienne fausse pour
les collaborateurs.
"""

from __future__ import annotations

import re

import pytest

from ikks_bq_mcp.context import load_dbt_catalog, load_kpi_catalog
from ikks_bq_mcp.sql_guard import validate_read_only

catalogue = load_dbt_catalog()
kpis = load_kpi_catalog()


# ------------------------------------------------------------------ catalogue dbt


def test_catalogue_pointe_vers_la_production() -> None:
    assert catalogue.target_hint == "prod"
    assert catalogue.models


def test_parametres_metier_presents() -> None:
    params = catalogue.business_params
    assert params["churn_window_days"] == 180
    assert params["vip_platinum_percentile"] == 0.05
    assert "analysis_start_date" in params


def test_recherche_de_modele_par_nom_et_par_relation() -> None:
    # Le nom du dataset de production est une décision du projet dbt et a déjà
    # changé : on vérifie la mécanique de résolution, pas une valeur figée.
    par_nom = catalogue.model("fct_sales")
    assert par_nom is not None
    relation = par_nom["relation"]
    assert re.fullmatch(r"[\w-]+\.[\w]+\.fct_sales", relation), relation

    _, dataset, table = relation.split(".")
    assert catalogue.model(f"{dataset}.{table}") is par_nom
    assert catalogue.model(relation) is par_nom


def test_recherche_textuelle_privilegie_la_correspondance_exacte() -> None:
    resultats = catalogue.search("fct_sales")
    assert resultats[0]["name"] == "fct_sales"


def test_recherche_filtrable_par_couche_et_domaine() -> None:
    resultats = catalogue.search("client", layer="gold", domain="crm")
    assert resultats
    assert all(model["layer"] == "gold" and model["domain"] == "crm" for model in resultats)


def test_colonnes_homonymes_identifiees() -> None:
    correspondances = catalogue.columns_matching("avg_basket_value")
    modeles = {item["model"] for item in correspondances}
    # L'ambiguïté que le tool sert à lever : plusieurs marts portent ce nom.
    assert len(modeles) > 1


def test_lineage_sans_noeuds_de_test() -> None:
    lineage = catalogue.lineage("dim_customers")
    assert lineage is not None
    assert "fct_sales" in lineage["downstream"]
    assert lineage["upstream"], "dim_customers doit avoir au moins une source en amont"
    # Les identifiants de tests dbt sont des hash hexadécimaux : ils ne doivent
    # pas apparaître dans un lineage présenté à un humain.
    hashes = [
        name
        for name in lineage["downstream"] + lineage["upstream"]
        if re.fullmatch(r"[0-9a-f]{8,}", name) is not None
    ]
    assert hashes == []


def test_modeles_ephemeres_marques_non_interrogeables() -> None:
    ephemeres = [model for model in catalogue.models if model["materialized"] == "ephemeral"]
    assert ephemeres, "le projet utilise des modèles ephemeral, ils doivent être au catalogue"
    assert all(model["queryable"] is False for model in ephemeres)


def test_les_modeles_interrogeables_existent_dans_lentrepot() -> None:
    # `queryable` n'est pas une déduction sur la matérialisation : le générateur
    # l'établit en confrontant le catalogue à l'entrepôt.
    interrogeables = [model for model in catalogue.models if model["queryable"]]
    assert interrogeables
    assert all(model["relation"] for model in interrogeables)

    # Le volume permet de repérer une table vide, qui renverrait zéro sans erreur.
    # Une vue n'a pas de stockage propre, donc pas de compte de lignes.
    materialisees = [model for model in interrogeables if model["materialized"] != "view"]
    assert materialisees
    assert all(model.get("row_count") is not None for model in materialisees)


def test_apercu_expose_les_modeles_par_couche() -> None:
    apercu = catalogue.overview()
    assert apercu["counts"]["models"] == len(catalogue.models)
    assert any(cle.startswith("gold/") for cle in apercu["models_by_layer"])


# ---------------------------------------------------------------- catalogue KPI


def test_catalogue_kpi_non_vide_et_documente() -> None:
    assert len(kpis.kpis) >= 15
    assert kpis.conventions


@pytest.mark.parametrize("kpi", kpis.kpis, ids=lambda kpi: kpi["id"])
def test_chaque_kpi_est_complet(kpi: dict) -> None:
    for champ in ("label", "domain", "definition", "formula", "primary_source", "sql"):
        assert kpi.get(champ), f"champ `{champ}` manquant sur le KPI `{kpi['id']}`"
    assert kpi.get("pitfalls"), f"aucun piège documenté sur le KPI `{kpi['id']}`"


@pytest.mark.parametrize("kpi", kpis.kpis, ids=lambda kpi: kpi["id"])
def test_chaque_kpi_pointe_vers_un_modele_existant(kpi: dict) -> None:
    modele = catalogue.model(kpi["primary_source"])
    assert modele is not None, (
        f"le KPI `{kpi['id']}` référence le modèle `{kpi['primary_source']}` "
        "qui n'existe pas dans le catalogue dbt"
    )
    assert modele["queryable"], f"le KPI `{kpi['id']}` cible un modèle non matérialisé"
    if kpi.get("relation"):
        assert kpi["relation"] == modele["relation"], (
            f"le KPI `{kpi['id']}` pointe vers `{kpi['relation']}` alors que le modèle "
            f"est matérialisé en `{modele['relation']}`"
        )


@pytest.mark.parametrize("kpi", kpis.kpis, ids=lambda kpi: kpi["id"])
def test_le_sql_de_reference_est_une_lecture_valide(kpi: dict) -> None:
    # Le SQL du catalogue est exécuté tel quel par `kpi_run` : il doit passer le
    # garde-fou et être analysable par le parseur BigQuery.
    validate_read_only(kpi["sql"])


@pytest.mark.parametrize("kpi", kpis.kpis, ids=lambda kpi: kpi["id"])
def test_les_tables_partitionnees_sont_filtrees(kpi: dict) -> None:
    colonne = kpi.get("partition_column")
    if not colonne:
        return
    assert colonne in kpi["sql"], (
        f"le SQL de référence du KPI `{kpi['id']}` ne filtre pas sur la colonne de "
        f"partition `{colonne}`, il scannerait tout l'historique"
    )


@pytest.mark.parametrize("kpi", kpis.kpis, ids=lambda kpi: kpi["id"])
def test_les_kpi_lies_existent(kpi: dict) -> None:
    for lie in kpi.get("related") or []:
        assert kpis.get(lie) is not None, (
            f"le KPI `{kpi['id']}` renvoie vers `{lie}`, qui n'est pas au catalogue"
        )


def test_recherche_de_kpi() -> None:
    assert [kpi["id"] for kpi in kpis.search("churn")][0] == "taux_de_churn"
    assert kpis.get("panier_moyen") is not None
    assert kpis.get("inconnu_xyz") is None
