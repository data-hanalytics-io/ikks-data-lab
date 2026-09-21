"""Mise en forme des réponses pour un agent conversationnel.

Les résultats sont rendus en Markdown plutôt qu'en JSON brut : à volume de
jetons égal, un tableau Markdown est plus lisible pour le modèle comme pour
l'utilisateur qui voit la réponse de l'outil dans Claude Desktop.
"""

from __future__ import annotations

from typing import Any

from .config import Settings, human_bytes

MAX_CELL_WIDTH = 80

# Le formatage des volumes vit dans `config` pour que les messages de garde-fou
# puissent l'utiliser sans dépendre de la couche de présentation.
bytes_human = human_bytes


def _format_number(value: float) -> str:
    """Arrondit un flottant à une précision lisible, sans notation scientifique.

    Les NUMERIC de BigQuery deviennent des flottants et s'affichent sinon en
    précision binaire (`1829500.2599999998`), ce qui est illisible et invite à
    recopier un chiffre faux. Les ratios gardent assez de décimales pour rester
    exploitables.
    """
    if value != value or value in (float("inf"), float("-inf")):  # NaN / infinis
        return str(value)
    if value == int(value) and abs(value) < 1e15:
        return f"{int(value)}"
    # Formater directement à la précision voulue : arrondir puis afficher plus de
    # décimales que l'arrondi ferait ressurgir l'imprécision binaire.
    decimales = 2 if abs(value) >= 1000 else 6
    return f"{value:.{decimales}f}".rstrip("0").rstrip(".")


def _cell(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "vrai" if value else "faux"
    if isinstance(value, float):
        text = _format_number(value)
    else:
        text = str(value)
    if len(text) > MAX_CELL_WIDTH:
        text = text[: MAX_CELL_WIDTH - 1] + "…"
    return text.replace("|", "\\|").replace("\n", " ")


def markdown_table(columns: list[str], rows: list[list[Any]]) -> str:
    if not columns:
        return "_(aucune colonne)_"
    if not rows:
        return "_(aucune ligne)_"

    header = "| " + " | ".join(_cell(column) for column in columns) + " |"
    separator = "| " + " | ".join("---" for _ in columns) + " |"
    body = [
        "| " + " | ".join(_cell(value) for value in row) + " |"
        for row in rows
    ]
    return "\n".join([header, separator, *body])


def cost_line(total_bytes: int, settings: Settings, *, prefix: str = "Volume scanné") -> str:
    cost = settings.estimated_cost_usd(total_bytes)
    return (
        f"{prefix} : {bytes_human(total_bytes)} "
        f"(~{cost:.4f} $ au tarif on-demand, plafond {settings.max_bytes_billed_human})"
    )


def bullet_list(items: list[str], *, empty: str = "_(aucun)_") -> str:
    if not items:
        return empty
    return "\n".join(f"- {item}" for item in items)


def describe_model(model: dict[str, Any], *, include_sql: bool = False) -> str:
    """Rend une fiche modèle dbt lisible : identité, colonnes, lineage, tests."""
    lines: list[str] = []
    lines.append(f"## `{model['name']}`")
    relation = model.get("relation")
    if model.get("queryable") and relation:
        lines.append(f"Table BigQuery : `{relation}`")
    else:
        lines.append(
            "Modèle `ephemeral` : il n'existe pas comme table dans BigQuery, "
            "son SQL est inliné dans les modèles qui le consomment."
        )
    lines.append(
        f"Couche : **{model.get('layer')}** · Domaine : **{model.get('domain') or '-'}** · "
        f"Matérialisation : **{model.get('materialized')}**"
    )

    details: list[str] = []
    if model.get("partition_by"):
        details.append(
            f"Partitionnée sur `{model['partition_by']}` — filtrez cette colonne pour "
            "limiter le volume scanné"
        )
    if model.get("cluster_by"):
        details.append("Clustering : " + ", ".join(f"`{col}`" for col in model["cluster_by"]))
    if model.get("row_count") is not None:
        details.append(f"{model['row_count']:,} lignes au moment de la génération du contexte")
    if details:
        lines.append(" · ".join(details).replace(",", " "))

    if model.get("contains_pii"):
        lines.append(
            "**Données personnelles** : table marquée `contains_pii`. Les identifiants "
            "directs sont hachés ; ne pas exporter de données individuelles."
        )
    if model.get("queryable") and model.get("row_count") == 0:
        lines.append(
            "**Table vide** : elle existe mais ne contient aucune ligne. Toute agrégation "
            "renverra zéro sans lever d'erreur — ne pas interpréter ce zéro comme un résultat "
            "métier, et vérifier l'état du pipeline avec `data_freshness`."
        )

    if model.get("path"):
        lines.append(f"Source : `{model['path']}`")
    if model.get("owner"):
        lines.append(f"Responsable : {model['owner']}")
    if model.get("description"):
        lines.append(f"\n{model['description']}")

    columns = model.get("columns") or []
    if columns:
        lines.append(f"\n### Colonnes ({len(columns)})\n")
        lines.append(
            markdown_table(
                ["colonne", "type", "description"],
                [
                    [column["name"], column.get("type", ""), column.get("description", "")]
                    for column in columns
                ],
            )
        )

    upstream = model.get("depends_on") or []
    downstream = model.get("referenced_by") or []
    if upstream or downstream:
        lines.append("\n### Lineage\n")
        lines.append(f"En amont : {', '.join(f'`{item}`' for item in upstream) or '_(aucun)_'}")
        lines.append(f"En aval : {', '.join(f'`{item}`' for item in downstream) or '_(aucun)_'}")

    tests = model.get("tests") or []
    if tests:
        lines.append(f"\n### Tests dbt ({len(tests)})\n")
        lines.append(", ".join(f"`{test}`" for test in tests))

    if include_sql and model.get("sql"):
        lines.append("\n### SQL dbt (non compilé)\n")
        lines.append(f"```sql\n{model['sql']}\n```")

    return "\n".join(lines)


def describe_kpi(kpi: dict[str, Any], conventions: dict[str, str] | None = None) -> str:
    """Rend une fiche KPI : définition canonique, SQL de référence, pièges connus."""
    lines = [f"## {kpi.get('label', kpi['id'])} (`{kpi['id']}`)"]
    lines.append(
        f"Domaine : **{kpi.get('domain', '-')}** · Unité : **{kpi.get('unit', '-')}** · "
        f"Source de référence : `{kpi.get('primary_source', '-')}`"
    )
    if kpi.get("relation"):
        lines.append(f"Table BigQuery : `{kpi['relation']}`")
    if kpi.get("partition_column"):
        lines.append(
            f"**Filtrer obligatoirement sur `{kpi['partition_column']}`** "
            "(colonne de partition)."
        )

    lines.append(f"\n### Définition\n\n{kpi.get('definition', '')}")
    if kpi.get("formula"):
        lines.append(f"\nFormule : `{kpi['formula']}`")
    if kpi.get("grain_source"):
        lines.append(f"Grain de la source : {kpi['grain_source']}")

    if kpi.get("sql"):
        lines.append(f"\n### SQL de référence\n\n```sql\n{kpi['sql'].strip()}\n```")

    if kpi.get("pitfalls"):
        lines.append("\n### Pièges à éviter\n")
        lines.append(bullet_list(list(kpi["pitfalls"])))

    if kpi.get("validated_by"):
        lines.append(
            f"\nCohérence contrôlée par le modèle `{kpi['validated_by']}` "
            "(à consulter avant de communiquer le chiffre)."
        )
    if kpi.get("related"):
        lines.append(f"\nKPI liés : {', '.join(f'`{item}`' for item in kpi['related'])}")

    if conventions:
        lines.append("\n### Conventions applicables\n")
        lines.append(bullet_list([f"**{key}** : {value}" for key, value in conventions.items()]))

    return "\n".join(lines)
