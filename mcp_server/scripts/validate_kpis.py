#!/usr/bin/env python3
"""Valide le catalogue de KPI contre BigQuery, sans exécuter une seule requête payante.

Un KPI dont le SQL de référence ne compile pas est un piège : l'agent le
proposera, la requête échouera devant l'utilisateur. Ce script passe chaque SQL en
dry run (gratuit) et vérifie en plus que `primary_source` et `relation` existent
dans le catalogue dbt embarqué.

Usage :
    python mcp_server/scripts/validate_kpis.py
    python mcp_server/scripts/validate_kpis.py --kpi ca_net_ttc
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
SRC_DIR = REPO_ROOT / "mcp_server" / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from ikks_bq_mcp import bigquery as bq  # noqa: E402
from ikks_bq_mcp.auth import GoogleAuthManager  # noqa: E402
from ikks_bq_mcp.config import human_bytes, load_settings  # noqa: E402
from ikks_bq_mcp.context.dbt_catalog import load_dbt_catalog  # noqa: E402
from ikks_bq_mcp.context.kpis import load_kpi_catalog  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--kpi", action="append", help="limiter à un ou plusieurs identifiants")
    args = parser.parse_args()

    settings = load_settings()
    kpis = load_kpi_catalog(settings.kpi_catalog_path)
    catalog = load_dbt_catalog(settings.dbt_context_path)
    client = bq.build_client(GoogleAuthManager(settings).credentials(), settings)

    selection = [kpi for kpi in kpis.kpis if not args.kpi or kpi["id"] in args.kpi]
    if not selection:
        print("Aucun KPI sélectionné.", file=sys.stderr)
        return 1

    echecs: list[tuple[str, str]] = []
    alertes: list[str] = []
    total_bytes = 0

    for kpi in selection:
        kpi_id = kpi["id"]
        problemes: list[str] = []

        source = kpi.get("primary_source")
        model = catalog.model(source) if source else None
        if source and model is None:
            problemes.append(f"`primary_source` inconnu du catalogue dbt : {source}")
        elif model and kpi.get("relation") and model.get("relation") != kpi["relation"]:
            problemes.append(
                f"relation divergente : KPI={kpi['relation']} vs catalogue={model['relation']}"
            )
        elif model and not model.get("queryable"):
            problemes.append(f"le modèle {source} n'est pas interrogeable")
        elif model and model.get("row_count") == 0:
            # Pas une erreur de catalogue, mais le KPI renverra zéro : à signaler
            # pour que la définition porte l'avertissement.
            alertes.append(f"{kpi_id} : la table {source} est vide, le KPI renverra zéro")

        sql = (kpi.get("sql") or "").strip()
        if not sql:
            problemes.append("aucun SQL de référence")
        else:
            try:
                estimate = bq.dry_run(client, sql, settings)
                total_bytes += estimate.total_bytes_processed
                volume = human_bytes(estimate.total_bytes_processed)
            except Exception as exc:  # noqa: BLE001 - on veut le message BigQuery brut
                problemes.append(f"dry run en échec : {' '.join(str(exc).split())[:220]}")
                volume = "-"

        if problemes:
            for probleme in problemes:
                echecs.append((kpi_id, probleme))
            print(f"[ÉCHEC] {kpi_id}")
            for probleme in problemes:
                print(f"         {probleme}")
        else:
            print(f"[OK]    {kpi_id:<28} {volume:>10} scannés")

    print(
        f"\n{len(selection) - len({kpi for kpi, _ in echecs})}/{len(selection)} KPI valides · "
        f"{human_bytes(total_bytes)} auraient été scannés à l'exécution "
        f"(~{settings.estimated_cost_usd(total_bytes):.4f} $)"
    )
    for alerte in alertes:
        print(f"[ALERTE] {alerte}")
    if echecs:
        print(f"{len(echecs)} problème(s) à corriger dans le catalogue.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
