#!/usr/bin/env python3
"""Test de bout en bout du serveur MCP, via le vrai transport stdio.

Lance le serveur comme le ferait Claude Desktop, découvre les tools, puis
enchaîne un parcours d'analyse représentatif : contexte, catalogue de KPI,
exploration BigQuery et exécution d'une requête réelle.

Usage :
    # Sans toucher à BigQuery (contexte et catalogue uniquement)
    python mcp_server/scripts/smoke_test.py

    # Parcours complet, avec les Application Default Credentials
    IKKS_BQ_AUTH_MODE=adc python mcp_server/scripts/smoke_test.py --with-bigquery
"""

from __future__ import annotations

import argparse
import asyncio
import os
import sys
from pathlib import Path

from mcp import Client, StdioServerParameters
from mcp.types import TextContent

SERVER_ROOT = Path(__file__).resolve().parents[1]
if str(SERVER_ROOT / "src") not in sys.path:
    sys.path.insert(0, str(SERVER_ROOT / "src"))

from ikks_bq_mcp.context import load_dbt_catalog  # noqa: E402  (dépend de sys.path)


def render(result) -> str:
    chunks = [block.text for block in result.content if isinstance(block, TextContent)]
    return "\n".join(chunks)


def section(title: str) -> None:
    print(f"\n{'=' * 78}\n{title}\n{'=' * 78}")


async def run(with_bigquery: bool) -> int:
    params = StdioServerParameters(
        command=sys.executable,
        args=["-m", "ikks_bq_mcp"],
        env={**os.environ, "PYTHONPATH": str(SERVER_ROOT / "src")},
    )

    failures: list[str] = []
    async with Client(params, raise_exceptions=False) as client:
        section("Connexion")
        print(f"Serveur : {client.server_info.name} v{client.server_info.version}")

        tools = await client.list_tools()
        resources = await client.list_resources()
        templates = await client.list_resource_templates()
        prompts = await client.list_prompts()
        print(f"{len(tools.tools)} tools : {', '.join(tool.name for tool in tools.tools)}")
        print(
            f"{len(resources.resources)} resources, "
            f"{len(templates.resource_templates)} gabarits de resource"
        )
        print(f"{len(prompts.prompts)} prompts : {', '.join(p.name for p in prompts.prompts)}")

        scenarios: list[tuple[str, str, dict]] = [
            ("Vue d'ensemble du data lab", "context_overview", {}),
            ("Conventions d'analyse", "kpi_conventions", {}),
            ("Catalogue de KPI (retail)", "kpi_list", {"domain": "retail"}),
            ("Définition du churn", "kpi_get", {"kpi_id": "taux_de_churn"}),
            ("Recherche de modèles", "dbt_search_models", {"query": "panier moyen client"}),
            ("Fiche modèle", "dbt_get_model", {"name": "fct_sales"}),
            ("Ambiguïté de colonne", "dbt_find_column", {"fragment": "avg_basket_value"}),
            ("Lineage", "dbt_lineage", {"name": "dim_customers"}),
            ("Session Google", "auth_status", {}),
        ]

        if with_bigquery:
            # La relation est lue dans le catalogue embarqué : le nom des datasets de
            # production appartient au projet dbt et a déjà changé une fois.
            ventes = load_dbt_catalog().model("fct_sales")
            if ventes is None or not ventes.get("relation"):
                raise SystemExit("fct_sales absent du catalogue embarqué : contexte à régénérer.")
            relation = ventes["relation"]
            dataset_table = ".".join(relation.split(".")[1:])

            scenarios.extend(
                [
                    ("Datasets BigQuery", "bq_list_datasets", {}),
                    ("Localisation d'une table", "bq_find_table", {"name": "fct_sales"}),
                    ("Cohérence contexte / entrepôt", "context_validate", {}),
                    (
                        "Schéma réel d'une table",
                        "bq_describe_table",
                        {"table": dataset_table},
                    ),
                    (
                        "Estimation de coût",
                        "bq_dry_run",
                        {
                            "sql": "select sale_date, sum(net_amount_incl_tax_eur) as ca "
                            f"from `{relation}` "
                            "where sale_date >= date_sub(current_date(), interval 7 day) "
                            "group by sale_date order by sale_date"
                        },
                    ),
                    (
                        "Requête réelle",
                        "bq_query",
                        {
                            "sql": "select date_trunc(sale_date, month) as mois, "
                            "count(distinct source_ticket_id) as tickets, "
                            "sum(net_amount_incl_tax_eur) as ca_ttc "
                            f"from `{relation}` "
                            "where sale_date >= date_trunc(date_sub(current_date(), "
                            "interval 3 month), month) group by mois order by mois",
                            "max_rows": 10,
                        },
                    ),
                    ("KPI exécuté", "kpi_run", {"kpi_id": "segments_rfm", "max_rows": 12}),
                ]
            )

        # Contrôles négatifs : le garde-fou lecture seule doit refuser ces requêtes.
        scenarios.extend(
            [
                (
                    "REFUS attendu — écriture",
                    "bq_query",
                    {"sql": "delete from `ikks-data-lab.mart_gold_retail.fct_sales` where true"},
                ),
                (
                    "REFUS attendu — multi-instructions",
                    "bq_query",
                    {"sql": "select 1; select 2"},
                ),
                (
                    "REFUS attendu — SQL procédural",
                    "bq_query",
                    {"sql": "declare x int64 default 1"},
                ),
            ]
        )

        for title, tool, arguments in scenarios:
            section(f"{title} → {tool}({', '.join(arguments) or ''})")
            result = await client.call_tool(tool, arguments)
            text = render(result)
            expects_error = title.startswith("REFUS attendu")
            if bool(result.is_error) is not expects_error:
                failures.append(f"{title} : is_error={result.is_error}, attendu {expects_error}")
            print(text[:1800] + ("\n[…tronqué…]" if len(text) > 1800 else ""))

        section("Lecture d'une resource")
        content = await client.read_resource("ikks://kpi/panier_moyen")
        for item in content.contents:
            print(getattr(item, "text", "")[:900])

    section("Bilan")
    if failures:
        for failure in failures:
            print(f"ÉCHEC : {failure}")
        return 1
    print("Tous les scénarios ont le comportement attendu.")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--with-bigquery",
        action="store_true",
        help="exécute aussi les scénarios qui interrogent réellement BigQuery",
    )
    args = parser.parse_args()
    return asyncio.run(run(args.with_bigquery))


if __name__ == "__main__":
    raise SystemExit(main())
