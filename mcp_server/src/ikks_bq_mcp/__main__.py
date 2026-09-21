"""Point d'entrée : `python -m ikks_bq_mcp` ou la commande `ikks-bq-mcp`."""

from __future__ import annotations

import sys

from .server import main


def cli() -> int:
    """Expose aussi une vérification d'installation utilisable hors de Claude Desktop."""
    if len(sys.argv) > 1 and sys.argv[1] in {"--check", "check"}:
        from .context import load_dbt_catalog, load_kpi_catalog

        catalog = load_dbt_catalog()
        kpis = load_kpi_catalog()
        print(
            f"Contexte dbt : {len(catalog.models)} modèles (cible {catalog.target_hint}, "
            f"généré le {catalog.generated_at})"
        )
        print(f"Catalogue KPI : {len(kpis.kpis)} indicateurs (v{kpis.version})")
        print("Installation fonctionnelle.")
        return 0
    main()
    return 0


if __name__ == "__main__":
    raise SystemExit(cli())
