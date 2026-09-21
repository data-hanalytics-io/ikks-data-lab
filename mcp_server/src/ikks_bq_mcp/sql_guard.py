"""Validation lecture seule du SQL soumis par l'agent.

Deux barrières indépendantes protègent l'entrepôt :

1. ici, une analyse syntaxique avec sqlglot avant d'envoyer quoi que ce soit ;
2. côté BigQuery, le `statement_type` renvoyé par le dry-run (cf. `bigquery.py`),
   qui est l'autorité finale puisqu'il vient du moteur lui-même.

La troisième barrière, la vraie, reste l'IAM BigQuery de l'utilisateur : si son
compte n'a que `roles/bigquery.dataViewer`, aucune écriture n'est possible même
si ces contrôles étaient contournés.
"""

from __future__ import annotations

import sqlglot
from sqlglot import exp

DIALECT = "bigquery"

# Nœuds explicitement interdits, même imbriqués dans une sous-requête.
FORBIDDEN_NODES: tuple[type[exp.Expression], ...] = (
    exp.Insert,
    exp.Update,
    exp.Delete,
    exp.Merge,
    exp.Create,
    exp.Drop,
    exp.Alter,
    exp.TruncateTable,
    exp.Grant,
)

# Expressions de plus haut niveau autorisées.
ALLOWED_ROOT_NODES: tuple[type[exp.Expression], ...] = (
    exp.Select,
    exp.Union,
    exp.Intersect,
    exp.Except,
    exp.Subquery,
    exp.With,
    exp.Describe,
)


class SqlNotAllowed(ValueError):
    """Le SQL soumis n'est pas une requête de lecture."""


def validate_read_only(sql: str) -> str:
    """Valide que `sql` est une unique requête de lecture et la retourne nettoyée.

    Lève `SqlNotAllowed` avec un message actionnable sinon.
    """
    cleaned = sql.strip().rstrip(";").strip()
    if not cleaned:
        raise SqlNotAllowed("Requête vide.")

    try:
        statements = [stmt for stmt in sqlglot.parse(cleaned, dialect=DIALECT) if stmt is not None]
    except sqlglot.ParseError as exc:
        raise SqlNotAllowed(f"SQL invalide (parseur BigQuery) : {exc}") from exc

    if len(statements) == 0:
        raise SqlNotAllowed("Aucune instruction SQL détectée.")
    if len(statements) > 1:
        raise SqlNotAllowed(
            "Une seule instruction SQL par appel. Envoyez les requêtes une par une "
            "(les scripts multi-instructions et le SQL procédural ne sont pas autorisés)."
        )

    statement = statements[0]

    # sqlglot représente tout ce qu'il ne sait pas modéliser par `Command` :
    # DECLARE, BEGIN, CALL, EXPORT DATA, CREATE PROCEDURE, etc.
    if isinstance(statement, exp.Command):
        keyword = str(statement.this).upper()
        raise SqlNotAllowed(
            f"Instruction `{keyword}` non autorisée : ce serveur n'accepte que des "
            "requêtes SELECT en lecture seule."
        )

    for node_type in FORBIDDEN_NODES:
        if isinstance(statement, node_type) or list(statement.find_all(node_type)):
            raise SqlNotAllowed(
                f"Instruction `{node_type.__name__.upper()}` détectée : seules les requêtes "
                "SELECT sont autorisées. Pour matérialiser un résultat, passez par un "
                "modèle dbt et une pull request."
            )

    if not isinstance(statement, ALLOWED_ROOT_NODES):
        raise SqlNotAllowed(
            f"Type d'instruction non supporté ({type(statement).__name__}) : seules les "
            "requêtes SELECT sont autorisées."
        )

    return cleaned


def referenced_datasets(sql: str, default_project: str) -> set[str]:
    """Extrait les datasets (`project.dataset`) référencés, pour les contrôles d'allowlist."""
    datasets: set[str] = set()
    try:
        statement = sqlglot.parse_one(sql, dialect=DIALECT)
    except sqlglot.ParseError:
        return datasets

    for table in statement.find_all(exp.Table):
        dataset = table.text("db")
        if not dataset:
            continue
        project = table.text("catalog") or default_project
        datasets.add(f"{project}.{dataset}")
    return datasets


def apply_row_limit(sql: str, limit: int) -> str:
    """Ajoute un `LIMIT` de sécurité si la requête n'en définit pas déjà un plus petit.

    On ne touche pas aux requêtes ensemblistes (UNION et co.) ni à celles qui ont
    déjà une limite : `bigquery.execute` tronque de toute façon les résultats côté
    client, ce garde-fou sert surtout à alléger les gros scans de test.
    """
    try:
        statement = sqlglot.parse_one(sql, dialect=DIALECT)
    except sqlglot.ParseError:
        return sql

    if not isinstance(statement, exp.Select):
        return sql

    existing = statement.args.get("limit")
    if existing is not None:
        return sql

    return statement.limit(limit).sql(dialect=DIALECT, pretty=True)
