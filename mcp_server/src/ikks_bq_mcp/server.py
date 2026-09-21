"""Serveur MCP IKKS : BigQuery en lecture seule + contexte dbt + définitions de KPI.

Chaque utilisateur exécute ce serveur sur son poste et s'authentifie avec son
propre compte Google : les droits BigQuery appliqués sont les siens, et les jobs
sont tracés sous son identité dans les audit logs GCP.
"""

from __future__ import annotations

import functools
import logging
import sys
from collections.abc import Callable
from typing import Any

import anyio
from google.cloud import bigquery
from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ResourceError, ToolError
from mcp.server.mcpserver.prompts import base as prompt_base

from . import __version__
from . import bigquery as bq
from .auth import AuthError, GoogleAuthManager
from .config import Settings, load_settings
from .context import load_dbt_catalog, load_kpi_catalog
from .context.dbt_catalog import CatalogUnavailable, DbtCatalog
from .context.kpis import KpiCatalog, KpiCatalogUnavailable
from .formatting import (
    bullet_list,
    cost_line,
    describe_kpi,
    describe_model,
    markdown_table,
)
from .sql_guard import SqlNotAllowed, validate_read_only

# Le transport stdio utilise stdout pour le JSON-RPC : tous les logs vont sur stderr.
logging.basicConfig(
    level=logging.INFO,
    stream=sys.stderr,
    format="%(asctime)s %(levelname)s [ikks-bq-mcp] %(message)s",
)
logger = logging.getLogger(__name__)

INSTRUCTIONS = """\
Serveur d'analyse du data lab IKKS (BigQuery, projet `ikks-data-lab`).

Méthode de travail attendue :

1. Commencer par `context_overview` pour connaître les modèles disponibles et les
   paramètres métier du projet (fenêtre de churn, seuils VIP, date de référence).
2. Avant d'écrire du SQL sur un indicateur, vérifier sa définition canonique avec
   `kpi_list` puis `kpi_get`. Ces définitions font autorité : ne pas réinventer un
   calcul de CA, de churn ou de panier moyen.
3. Privilégier systématiquement les tables gold (`fct_*`, `agg_*`, `dim_*`) aux
   tables de staging : elles sont testées, documentées et déjà dédupliquées.
4. Toujours filtrer `fct_sales` et `fct_sales_lines` sur `sale_date`, et
   `fct_marketing_engagement` sur `event_date` : ces tables sont partitionnées et
   une requête sans filtre scanne tout l'historique.
5. En cas de doute sur le volume, appeler `bq_dry_run` avant `bq_query`.
6. Restituer les chiffres avec leur périmètre (période, devise, TTC ou HT,
   clients identifiés ou non) et signaler les limites connues du KPI utilisé.

Seules les requêtes SELECT sont autorisées. Toute modification du modèle de
données passe par une pull request sur le projet dbt `ikks-data-lab`.
"""

settings: Settings = load_settings()
auth_manager = GoogleAuthManager(settings)

mcp = MCPServer(
    name="ikks-bigquery",
    title="Data lab IKKS (BigQuery)",
    instructions=INSTRUCTIONS,
    version=__version__,
)

_client_cache: dict[str, Any] = {"credentials": None, "client": None}


# --------------------------------------------------------------------- outillage


def _catalog() -> DbtCatalog:
    return load_dbt_catalog(settings.dbt_context_path)


def _kpis() -> KpiCatalog:
    return load_kpi_catalog(settings.kpi_catalog_path)


def _client() -> tuple[bigquery.Client, str | None]:
    """Retourne un client BigQuery authentifié avec les credentials de l'utilisateur."""
    credentials = auth_manager.credentials()
    if _client_cache["credentials"] is not credentials:
        _client_cache["credentials"] = credentials
        _client_cache["client"] = bq.build_client(credentials, settings)
    return _client_cache["client"], auth_manager.current_email()


async def _offload(func: Callable[..., Any], *args: Any, **kwargs: Any) -> Any:
    """Exécute un appel bloquant dans un thread, pour ne pas figer la boucle d'événements."""
    return await anyio.to_thread.run_sync(functools.partial(func, *args, **kwargs))


ANTICIPATED_FAILURES = (
    AuthError,
    SqlNotAllowed,
    bq.QueryRejected,
    bq.BigQueryFailure,
    CatalogUnavailable,
    KpiCatalogUnavailable,
)


def friendly_errors(func):
    """Convertit nos exceptions internes en `ToolError`.

    Le SDK ne transmet le message au modèle que pour les échecs déclarés comme
    anticipés : toute autre exception est considérée comme un crash et le client
    ne reçoit qu'un « Error executing tool ». Nos messages sont justement conçus
    pour être lus et suivis par l'agent (relancer `auth_login`, filtrer sur la
    colonne de partition, demander un rôle IAM), donc ils passent par `ToolError`.
    """

    @functools.wraps(func)
    async def wrapper(*args: Any, **kwargs: Any) -> Any:
        try:
            return await func(*args, **kwargs)
        except ANTICIPATED_FAILURES as exc:
            raise ToolError(str(exc)) from exc

    return wrapper


# ---------------------------------------------------------------- authentification


@mcp.tool()
@friendly_errors
async def auth_status() -> str:
    """Indique quel compte Google est connecté et si la session BigQuery est active."""
    state = await _offload(auth_manager.state)
    lines = [
        "## Session Google",
        f"Mode d'authentification : **{settings.auth_mode}**",
        f"Projet BigQuery : `{settings.project}` (région {settings.location})",
    ]
    if state.email:
        lines.append(f"Compte connecté : **{state.email}** (source : {state.source})")
        lines.append("Les requêtes sont exécutées avec les droits IAM de ce compte.")
    else:
        lines.append(
            "Aucun compte connecté. Lancez `auth_login` : le navigateur s'ouvrira pour "
            "que vous vous authentifiiez avec votre compte Google IKKS."
        )
    lines.append(
        f"\nGarde-fous actifs : plafond de {settings.max_bytes_billed_human} scannés par "
        f"requête, {settings.max_rows} lignes retournées par défaut, "
        f"délai d'exécution de {settings.query_timeout_seconds}s, lecture seule."
    )
    if settings.allowed_dataset_prefixes:
        lines.append(
            f"Datasets autorisés : {', '.join(settings.allowed_dataset_prefixes)}"
        )
    return "\n".join(lines)


@mcp.tool()
@friendly_errors
async def auth_login() -> str:
    """Ouvre le navigateur pour s'authentifier à Google et accéder à BigQuery.

    À utiliser au premier usage, ou quand une requête échoue parce que la session
    a expiré. Le jeton est mis en cache sur le poste de l'utilisateur.
    """
    state = await _offload(auth_manager.login)
    who = state.email or "compte Google"
    return (
        f"Authentification réussie pour **{who}**.\n\n"
        f"Les requêtes BigQuery sur `{settings.project}` utiliseront désormais les droits "
        "IAM de ce compte. Si un accès est refusé, demandez `roles/bigquery.jobUser` sur "
        "le projet et `roles/bigquery.dataViewer` sur les datasets concernés."
    )


@mcp.tool()
@friendly_errors
async def auth_logout() -> str:
    """Supprime le jeton Google mis en cache sur ce poste."""
    removed = await _offload(auth_manager.logout)
    if removed:
        return "Jeton supprimé. Relancez `auth_login` pour vous reconnecter."
    return "Aucun jeton en cache à supprimer."


# --------------------------------------------------------------------- contexte


@mcp.tool()
@friendly_errors
async def context_overview() -> str:
    """Vue d'ensemble du data lab : modèles disponibles par couche, paramètres métier, KPI.

    À appeler en début d'analyse pour savoir où chercher l'information.
    """
    catalog = _catalog()
    kpis = _kpis()
    overview = catalog.overview()

    lines = [
        f"# Data lab IKKS — projet dbt `{overview['dbt_project']}`",
        f"Environnement interrogé : **{overview['target']}** · "
        f"Contexte généré le {overview['generated_at']}",
        f"{overview['counts']['models']} modèles, {overview['counts']['sources']} sources, "
        f"{overview['counts']['exposures']} exposures BI.",
        "",
        "## Architecture",
        "Médaillon : sources brutes (bronze) → `stg_*` / `int_*` (silver) → "
        "`dim_*`, `fct_*`, `agg_*` (gold, modélisation Kimball). "
        "**Les analyses se font sur la couche gold.**",
        "",
        "## Modèles par couche et domaine",
    ]
    for key, models in overview["models_by_layer"].items():
        lines.append(f"- **{key}** : {', '.join(f'`{name}`' for name in models)}")

    if overview["business_params"]:
        lines.append("\n## Paramètres métier du projet")
        lines.append(
            bullet_list(
                [f"`{key}` = **{value}**" for key, value in overview["business_params"].items()]
            )
        )
        lines.append(
            "\nCes valeurs sont la définition officielle des règles métier "
            "(fenêtre de churn, seuils VIP, date de début des analyses)."
        )

    lines.append(f"\n## KPI documentés ({len(kpis.kpis)})")
    lines.append(
        markdown_table(
            ["id", "libellé", "domaine", "source de référence"],
            [
                [kpi["id"], kpi["label"], kpi["domain"], kpi["primary_source"]]
                for kpi in kpis.summary()
            ],
        )
    )
    lines.append("\nDétail d'un KPI : `kpi_get`. Conventions transverses : `kpi_conventions`.")
    return "\n".join(lines)


@mcp.tool()
@friendly_errors
async def kpi_conventions() -> str:
    """Conventions d'analyse à respecter : TTC ou HT, net des retours, grain, devise."""
    kpis = _kpis()
    lines = [
        f"# Conventions d'analyse IKKS (catalogue v{kpis.version}, "
        f"mis à jour le {kpis.updated_at}, référent {kpis.owner})",
        "",
    ]
    for key, value in kpis.conventions.items():
        lines.append(f"## {key}\n\n{value}\n")
    return "\n".join(lines)


@mcp.tool()
@friendly_errors
async def kpi_list(domain: str | None = None) -> str:
    """Liste les KPI documentés, éventuellement filtrés par domaine (retail, crm, marketing, dq)."""
    kpis = _kpis()
    entries = [kpi for kpi in kpis.summary() if domain is None or kpi["domain"] == domain]
    if not entries:
        return (
            f"Aucun KPI pour le domaine `{domain}`. Domaines disponibles : "
            f"{', '.join(kpis.domains())}."
        )
    return "\n".join(
        [
            f"# KPI documentés ({len(entries)})",
            "",
            markdown_table(
                ["id", "libellé", "domaine", "unité", "source de référence"],
                [
                    [kpi["id"], kpi["label"], kpi["domain"], kpi["unit"], kpi["primary_source"]]
                    for kpi in entries
                ],
            ),
            "",
            "Utilisez `kpi_get` pour la définition complète et le SQL de référence.",
        ]
    )


@mcp.tool()
@friendly_errors
async def kpi_get(kpi_id: str) -> str:
    """Définition canonique d'un KPI : formule, SQL de référence, pièges à éviter.

    À consulter avant d'écrire du SQL sur un indicateur, pour garantir que le
    chiffre produit correspond à celui affiché en BI.
    """
    kpis = _kpis()
    kpi = kpis.get(kpi_id)
    if kpi is None:
        candidates = [item["id"] for item in kpis.search(kpi_id)[:5]]
        if candidates:
            suggestion = " Peut-être : " + ", ".join(f"`{item}`" for item in candidates) + "."
        else:
            available = ", ".join(item["id"] for item in kpis.summary())
            suggestion = f" KPI disponibles : {available}."
        return f"KPI `{kpi_id}` inconnu.{suggestion}"
    return describe_kpi(kpi)


@mcp.tool()
@friendly_errors
async def kpi_run(kpi_id: str, max_rows: int | None = None) -> str:
    """Exécute le SQL de référence d'un KPI sur BigQuery et retourne le résultat.

    Raccourci fiable pour obtenir un indicateur sans risque d'erreur de formule.
    Pour un périmètre différent (autre période, autre filtre), partir du SQL
    retourné par `kpi_get` et l'adapter avant de passer par `bq_query`.
    """
    kpi = _kpis().get(kpi_id)
    if kpi is None:
        return f"KPI `{kpi_id}` inconnu. Appelez `kpi_list` pour la liste complète."
    sql = (kpi.get("sql") or "").strip()
    if not sql:
        return f"Le KPI `{kpi['id']}` n'a pas de SQL de référence défini."

    client, email = await _offload(_client)
    result, _ = await _offload(
        bq.execute, client, sql, settings, max_rows=max_rows, email=email, tool="kpi_run"
    )
    header = f"# {kpi.get('label', kpi['id'])} (`{kpi['id']}`)\n\nSQL de référence du catalogue :\n"
    return header + f"\n```sql\n{sql}\n```\n\n" + _render_result(result)


@mcp.tool()
@friendly_errors
async def dbt_search_models(
    query: str,
    layer: str | None = None,
    domain: str | None = None,
    limit: int = 10,
) -> str:
    """Cherche des modèles dbt par nom, tag, description ou colonne.

    `layer` : silver ou gold. `domain` : retail, crm, marketing, ml, dq, core.
    """
    catalog = _catalog()
    results = catalog.search(query, layer=layer, domain=domain, limit=max(1, min(limit, 40)))
    if not results:
        return (
            f"Aucun modèle ne correspond à « {query} ». Essayez un terme plus large, ou "
            "`context_overview` pour la liste complète."
        )
    rows = [
        [
            model["name"],
            model.get("layer", ""),
            model.get("domain") or "",
            model.get("materialized", ""),
            (model.get("description") or "")[:120],
        ]
        for model in results
    ]
    return "\n".join(
        [
            f"# {len(results)} modèle(s) pour « {query} »",
            "",
            markdown_table(["modèle", "couche", "domaine", "matérialisation", "description"], rows),
            "",
            "Détail complet d'un modèle : `dbt_get_model`.",
        ]
    )


@mcp.tool()
@friendly_errors
async def dbt_get_model(name: str, include_sql: bool = False) -> str:
    """Fiche complète d'un modèle dbt : table BigQuery, colonnes documentées, lineage, tests.

    `include_sql` ajoute le SQL dbt du modèle, utile pour comprendre comment une
    métrique est calculée.
    """
    catalog = _catalog()
    model = catalog.model(name)
    if model is None:
        source = catalog.source(name)
        if source is not None:
            return _describe_source(source)
        suggestions = [item["name"] for item in catalog.search(name, limit=5)]
        hint = ""
        if suggestions:
            hint = " Modèles proches : " + ", ".join(f"`{item}`" for item in suggestions) + "."
        return f"Modèle `{name}` inconnu dans le catalogue dbt.{hint}"
    return describe_model(model, include_sql=include_sql)


@mcp.tool()
@friendly_errors
async def dbt_find_column(fragment: str) -> str:
    """Trouve dans quels modèles apparaît une colonne, pour lever une ambiguïté de nommage.

    Utile quand plusieurs tables portent une colonne de même nom avec des sens
    différents (par exemple `avg_basket_value_eur` par client contre panier moyen
    par ticket).
    """
    matches = _catalog().columns_matching(fragment)
    if not matches:
        return f"Aucune colonne ne contient « {fragment} »."
    return "\n".join(
        [
            f"# {len(matches)} colonne(s) contenant « {fragment} »",
            "",
            markdown_table(
                ["modèle", "colonne", "type", "description"],
                [
                    [item["model"], item["column"], item["type"], item["description"]]
                    for item in matches
                ],
            ),
        ]
    )


@mcp.tool()
@friendly_errors
async def dbt_lineage(name: str, depth: int = 1) -> str:
    """Lineage d'un modèle : ce qu'il consomme, ce qui le consomme, et les dashboards impactés."""
    lineage = _catalog().lineage(name, depth=max(1, min(depth, 3)))
    if lineage is None:
        return f"Modèle `{name}` inconnu dans le catalogue dbt."
    return "\n".join(
        [
            f"# Lineage de `{lineage['model']}`",
            f"Table : `{lineage['relation'] or 'ephemeral'}`",
            "",
            f"## En amont ({len(lineage['upstream'])})",
            bullet_list([f"`{item}`" for item in lineage["upstream"]]),
            "",
            f"## En aval ({len(lineage['downstream'])})",
            bullet_list([f"`{item}`" for item in lineage["downstream"]]),
            "",
            f"## Exposures BI ({len(lineage['exposures'])})",
            bullet_list([f"`{item}`" for item in lineage["exposures"]]),
        ]
    )


# --------------------------------------------------------------------- BigQuery


@mcp.tool()
@friendly_errors
async def bq_list_datasets() -> str:
    """Liste les datasets BigQuery visibles par le compte Google connecté."""
    client, _ = await _offload(_client)
    datasets = await _offload(bq.list_datasets, client, settings)
    if not datasets:
        return (
            f"Aucun dataset visible dans `{settings.project}`. Votre compte n'a peut-être "
            "pas encore de droits : demandez `roles/bigquery.dataViewer` à l'équipe data."
        )
    # Avec plusieurs dizaines de datasets, un regroupement par préfixe est bien
    # plus lisible qu'une liste à plat : il fait ressortir les couches.
    groupes: dict[str, list[str]] = {}
    for item in datasets:
        prefixe = item["dataset_id"].split("_")[0]
        groupes.setdefault(prefixe, []).append(item["dataset_id"])

    lignes = [
        f"# {len(datasets)} dataset(s) dans `{settings.project}` (région {settings.location})",
        "",
    ]
    for prefixe, noms in sorted(groupes.items()):
        lignes.append(f"- **{prefixe}** : {', '.join(f'`{nom}`' for nom in sorted(noms))}")
    lignes.extend(
        [
            "",
            "Pour une analyse, viser les marts gold (`dim_*`, `fct_*`, `agg_*`). Les datasets "
            "`raw*`, `stg`, `quarantine` et `wip_*` ne sont pas des sources fiables pour un "
            "chiffre communiqué. Contenu d'un dataset : `bq_list_tables`.",
        ]
    )
    return "\n".join(lignes)


@mcp.tool()
@friendly_errors
async def bq_list_tables(dataset: str) -> str:
    """Liste les tables et vues d'un dataset BigQuery."""
    client, _ = await _offload(_client)
    tables = await _offload(bq.list_tables, client, dataset, settings)
    if not tables:
        return f"Le dataset `{dataset}` est vide ou inaccessible."
    return "\n".join(
        [
            f"# {len(tables)} table(s) dans `{settings.project}.{dataset}`",
            "",
            markdown_table(
                ["table", "type"], [[item["table_id"], item["type"]] for item in tables]
            ),
        ]
    )


@mcp.tool()
@friendly_errors
async def bq_find_table(name: str) -> str:
    """Trouve dans quel dataset se trouve réellement une table, par recherche sur son nom.

    Interroge INFORMATION_SCHEMA, donc gratuit et toujours à jour. À utiliser quand
    une table documentée n'est pas là où le catalogue dbt l'annonce, ou pour
    localiser une table dont on ne connaît que le nom.
    """
    fragment = name.replace("`", "").strip().lower()
    if not fragment:
        raise ToolError("Indiquez un fragment de nom de table à rechercher.")

    client, email = await _offload(_client)
    tables = await _offload(bq.live_tables, client, settings, email=email)
    correspondances = [item for item in tables if fragment in item["table"].lower()]
    if not correspondances:
        return (
            f"Aucune table ne contient « {name} » dans `{settings.project}`. "
            "Vérifiez l'orthographe, ou listez les datasets avec `bq_list_datasets`."
        )

    return "\n".join(
        [
            f"# {len(correspondances)} table(s) nommée(s) comme « {name} »",
            "",
            markdown_table(
                ["dataset", "table", "type", "référence complète"],
                [
                    [item["dataset"], item["table"], item["type"], item["relation"]]
                    for item in correspondances
                ],
            ),
            "",
            "Plusieurs environnements coexistent : `mart_*` et `prod_*` sont la production, "
            "`ci_*` sont des builds de validation et `dev_*` des bacs à sable personnels. "
            "Pour une analyse, n'utiliser que la production.",
        ]
    )


@mcp.tool()
@friendly_errors
async def context_validate() -> str:
    """Compare le catalogue dbt embarqué à l'entrepôt réel et signale les écarts.

    Le contexte est figé au moment de sa génération : si la production a évolué
    depuis, les tables annoncées peuvent ne plus exister. Ce contrôle, gratuit, dit
    si l'on peut faire confiance au catalogue et où sont passées les tables
    manquantes.
    """
    catalog = _catalog()
    client, email = await _offload(_client)
    tables = await _offload(bq.live_tables, client, settings, email=email)

    reelles = {item["relation"] for item in tables}
    par_nom: dict[str, list[str]] = {}
    for item in tables:
        par_nom.setdefault(item["table"].lower(), []).append(item["dataset"])

    attendus = [
        model for model in catalog.models if model.get("queryable") and model.get("relation")
    ]
    presents = [model for model in attendus if model["relation"] in reelles]
    manquants = [model for model in attendus if model["relation"] not in reelles]

    lignes = [
        "# Cohérence du catalogue dbt avec l'entrepôt",
        f"Contexte généré le {catalog.generated_at} · cible annoncée : `{catalog.target_hint}`",
        f"{len(presents)}/{len(attendus)} modèles interrogeables existent bien dans "
        f"`{settings.project}`.",
        "",
    ]

    if not manquants:
        lignes.append(
            "Aucun écart : toutes les tables documentées existent. Le catalogue est fiable."
        )
        return "\n".join(lignes)

    rows = []
    for model in manquants:
        ailleurs = [
            dataset
            for dataset in par_nom.get(model["name"].lower(), [])
            if not dataset.startswith(("ci_", "dev_"))
        ]
        rows.append(
            [
                model["name"],
                model["relation"],
                ", ".join(ailleurs) if ailleurs else "introuvable",
            ]
        )

    lignes.extend(
        [
            f"**{len(manquants)} table(s) annoncée(s) par le catalogue n'existent pas.** "
            "Le catalogue a été généré depuis un manifest dbt plus ancien que la production.",
            "",
            markdown_table(["modèle", "relation annoncée", "dataset(s) réel(s)"], rows),
            "",
            "Conséquence pratique : les définitions de colonnes et les formules de KPI "
            "restent valables, mais le nom du dataset doit être corrigé avant d'exécuter "
            "une requête. Utilisez `bq_find_table` pour la référence exacte.",
            "",
            "Correction durable : régénérer le contexte avec "
            "`python mcp_server/scripts/build_context_from_warehouse.py`, qui lit les "
            "métadonnées publiées par la production, puis rediffuser le serveur.",
        ]
    )
    return "\n".join(lignes)


@mcp.tool()
@friendly_errors
async def bq_describe_table(table: str) -> str:
    """Schéma réel d'une table BigQuery : colonnes, partitionnement, volume, fraîcheur.

    Accepte `dataset.table` ou `projet.dataset.table`. Complète la description avec
    la documentation dbt du modèle correspondant quand elle existe.
    """
    client, _ = await _offload(_client)
    info = await _offload(bq.describe_table, client, table, settings)

    num_rows = f"{info['num_rows']:,}".replace(",", " ") if info.get("num_rows") else "inconnu"
    lines = [
        f"# `{info['table']}`",
        f"Type : **{info['type']}** · Lignes : **{num_rows}** · "
        f"Taille : **{(info['size_bytes'] or 0) / 1024**3:.2f} Gio**",
        f"Dernière modification : {info['last_modified'] or 'inconnue'}",
    ]
    if info.get("partitioning"):
        part = info["partitioning"]
        required = " (filtre obligatoire)" if part.get("require_filter") else ""
        lines.append(
            f"Partitionnement : **{part.get('type')}** sur `{part.get('field')}`{required} — "
            "filtrez sur cette colonne pour limiter le volume scanné."
        )
    if info.get("clustering_fields"):
        lines.append(f"Clustering : {', '.join(f'`{f}`' for f in info['clustering_fields'])}")
    if info.get("description"):
        lines.append(f"\n{info['description']}")

    table_name = info["table"].split(".")[-1]
    model = _catalog().model(table_name)
    if model is not None:
        lines.append(f"\nModèle dbt correspondant : `{model['name']}` (`{model.get('path')}`)")
        if model.get("tests"):
            lines.append(f"Tests dbt : {len(model['tests'])} contrôles actifs.")

    doc_by_column = {
        column["name"]: column.get("description", "")
        for column in ((model or {}).get("columns") or [])
    }
    lines.append(f"\n## Colonnes ({len(info['columns'])})\n")
    lines.append(
        markdown_table(
            ["colonne", "type", "mode", "description"],
            [
                [
                    column["name"],
                    column["type"],
                    column["mode"],
                    column.get("description") or doc_by_column.get(column["name"], ""),
                ]
                for column in info["columns"]
            ],
        )
    )
    return "\n".join(lines)


@mcp.tool()
@friendly_errors
async def bq_dry_run(sql: str) -> str:
    """Valide une requête et estime son volume scanné sans l'exécuter ni rien facturer.

    À utiliser avant `bq_query` dès qu'un doute existe sur le volume, typiquement
    sur `fct_sales` ou `fct_sales_lines` sans filtre de date.
    """
    # Validé avant toute authentification : une requête interdite est refusée
    # immédiatement, sans déclencher de connexion Google inutile.
    validate_read_only(sql)
    client, email = await _offload(_client)
    estimate = await _offload(bq.dry_run, client, sql, settings, email=email)

    verdict = (
        "Requête dans les limites autorisées."
        if estimate.total_bytes_processed <= settings.max_bytes_billed
        else f"**Requête au-delà du plafond de {settings.max_bytes_billed_human} : elle sera "
        "refusée. Ajoutez un filtre sur la colonne de partition ou ciblez une table agrégée.**"
    )
    lines = [
        "# Estimation (dry run)",
        f"Type d'instruction : **{estimate.statement_type}**",
        cost_line(estimate.total_bytes_processed, settings, prefix="Volume estimé"),
        verdict,
        "",
        f"## Tables référencées ({len(estimate.referenced_tables)})",
        bullet_list([f"`{item}`" for item in estimate.referenced_tables]),
    ]
    if estimate.columns:
        lines.extend(
            [
                "",
                f"## Colonnes retournées ({len(estimate.columns)})",
                markdown_table(
                    ["colonne", "type", "mode"],
                    [
                        [column["name"], column["type"], column["mode"]]
                        for column in estimate.columns
                    ],
                ),
            ]
        )
    return "\n".join(lines)


@mcp.tool()
@friendly_errors
async def bq_query(sql: str, max_rows: int | None = None) -> str:
    """Exécute une requête SELECT sur BigQuery avec les droits du compte Google connecté.

    Lecture seule. La requête est validée puis estimée avant exécution, et refusée
    si elle dépasse le plafond de volume scanné. Rappel : filtrer sur `sale_date`
    (ventes) ou `event_date` (marketing), qui sont les colonnes de partition.
    """
    validate_read_only(sql)
    client, email = await _offload(_client)
    result, estimate = await _offload(
        bq.execute, client, sql, settings, max_rows=max_rows, email=email
    )
    return _render_result(result, estimate)


@mcp.tool()
@friendly_errors
async def data_freshness(layer: str = "gold") -> str:
    """Date de dernière mise à jour des tables d'une couche, pour savoir si les données sont à jour.

    Lecture de métadonnées uniquement : aucun octet scanné, donc gratuit.
    """
    catalog = _catalog()
    client, _ = await _offload(_client)

    models = [
        model
        for model in catalog.models
        if model.get("queryable")
        and model.get("relation")
        and (model.get("layer") or "").lower() == layer.lower()
    ]
    if not models:
        return f"Aucun modèle interrogeable dans la couche `{layer}`."

    def collect() -> list[list[Any]]:
        rows: list[list[Any]] = []
        for model in models:
            try:
                info = bq.describe_table(client, model["relation"], settings)
            except (bq.BigQueryFailure, bq.QueryRejected) as exc:
                rows.append([model["name"], "—", "—", str(exc).split("\n")[0][:60]])
                continue
            rows.append(
                [
                    model["name"],
                    (info["last_modified"] or "")[:16].replace("T", " "),
                    f"{info['num_rows']:,}".replace(",", " ") if info["num_rows"] else "0",
                    "",
                ]
            )
        return rows

    rows = await _offload(collect)
    rows.sort(key=lambda row: row[1], reverse=True)
    return "\n".join(
        [
            f"# Fraîcheur des tables — couche `{layer}` ({len(rows)} tables)",
            "",
            markdown_table(["modèle", "dernière modification (UTC)", "lignes", "note"], rows),
            "",
            "Une table gold non rafraîchie depuis plus de 24 h signale probablement un "
            "échec du build dbt quotidien : prévenez l'équipe data avant de conclure.",
        ]
    )


# --------------------------------------------------------------------- resources


async def _as_resource(coroutine) -> str:
    """Traduit un échec anticipé de tool en `ResourceError`, dont le message est transmis."""
    try:
        return await coroutine
    except ToolError as exc:
        raise ResourceError(str(exc)) from exc


@mcp.resource("ikks://contexte/apercu", mime_type="text/markdown")
async def resource_overview() -> str:
    """Aperçu du data lab IKKS : modèles, couches, paramètres métier, KPI."""
    return await _as_resource(context_overview())


@mcp.resource("ikks://kpi/catalogue", mime_type="text/markdown")
async def resource_kpi_catalog() -> str:
    """Catalogue complet des KPI IKKS avec leurs conventions."""
    conventions = await _as_resource(kpi_conventions())
    listing = await _as_resource(kpi_list())
    return f"{conventions}\n\n{listing}"


@mcp.resource("ikks://kpi/{kpi_id}", mime_type="text/markdown")
async def resource_kpi(kpi_id: str) -> str:
    """Définition canonique d'un KPI IKKS."""
    return await _as_resource(kpi_get(kpi_id))


@mcp.resource("ikks://modele/{name}", mime_type="text/markdown")
async def resource_model(name: str) -> str:
    """Documentation dbt d'un modèle du data lab."""
    return await _as_resource(dbt_get_model(name))


# ----------------------------------------------------------------------- prompts


@mcp.prompt(title="Analyse ad hoc sur le data lab")
def analyse_ad_hoc(question: str) -> list[prompt_base.Message]:
    """Cadre une question métier en analyse rigoureuse sur les données IKKS."""
    return [
        prompt_base.UserMessage(
            f"Question métier : {question}\n\n"
            "Procède ainsi :\n"
            "1. Appelle `context_overview` pour identifier les modèles pertinents.\n"
            "2. Vérifie avec `kpi_list` et `kpi_get` si un KPI canonique répond déjà à la "
            "question, et respecte sa définition.\n"
            "3. Écris le SQL en te limitant aux tables gold et en filtrant sur les colonnes "
            "de partition, puis valide-le avec `bq_dry_run`.\n"
            "4. Exécute avec `bq_query`.\n"
            "5. Présente le résultat avec son périmètre exact (période, devise, TTC ou HT, "
            "clients identifiés ou non) et mentionne les limites du KPI utilisé.\n"
            "Si un chiffre de CA est communiqué, vérifie d'abord le KPI `coherence_kpi`."
        )
    ]


@mcp.prompt(title="Expliquer un KPI")
def explication_kpi(kpi: str) -> list[prompt_base.Message]:
    """Explique un indicateur, sa formule, ses pièges et son SQL de référence."""
    return [
        prompt_base.UserMessage(
            f"Explique-moi le KPI « {kpi} » du data lab IKKS : récupère sa définition "
            "canonique avec `kpi_get`, puis reformule-la pour un profil métier en "
            "précisant la formule, le périmètre, les pièges d'interprétation, et le "
            "modèle dbt qui le produit. Termine par un exemple de chiffre réel obtenu "
            "via `kpi_run`."
        )
    ]


@mcp.prompt(title="Contrôle de cohérence avant diffusion")
def controle_coherence() -> list[prompt_base.Message]:
    """Vérifie fraîcheur et réconciliation des KPI avant de diffuser des chiffres."""
    return [
        prompt_base.UserMessage(
            "Avant que je diffuse des chiffres, contrôle la santé des données : "
            "appelle `data_freshness` sur la couche gold pour repérer les tables non "
            "rafraîchies, puis `kpi_run` sur `coherence_kpi` pour lister les écarts de "
            "réconciliation en cours. Conclus par un verdict clair : les chiffres sont-ils "
            "diffusables, et si non, lesquels sont suspects et pourquoi."
        )
    ]


# ------------------------------------------------------------------------ interne


def _render_result(result: bq.QueryResult, estimate: bq.DryRunResult | None = None) -> str:
    lines = [
        f"## Résultat — {len(result.rows)} ligne(s) affichée(s)"
        + (f" sur {result.total_rows} au total" if result.truncated else ""),
        "",
        markdown_table(result.columns, result.rows),
        "",
    ]
    if result.truncated:
        lines.append(
            f"**Résultat tronqué** : {result.total_rows} lignes disponibles, "
            f"{len(result.rows)} retournées. Agrégez davantage ou augmentez `max_rows` "
            f"(maximum {settings.max_rows_hard_limit})."
        )
    lines.append(
        cost_line(result.total_bytes_processed, settings)
        + (" · résultat servi par le cache BigQuery (gratuit)" if result.cache_hit else "")
    )
    lines.append(f"Job `{result.job_id}` · {result.elapsed_ms} ms")
    if estimate is not None and estimate.referenced_tables:
        lines.append(
            "Tables lues : " + ", ".join(f"`{item}`" for item in estimate.referenced_tables)
        )
    return "\n".join(lines)


def _describe_source(source: dict[str, Any]) -> str:
    lines = [
        f"## Source `{source['name']}`",
        f"Table BigQuery : `{source.get('relation')}`",
        "**Couche bronze : données brutes non nettoyées.** Pour une analyse, préférez le "
        "modèle `stg_*` correspondant, qui est typé, dédupliqué et testé.",
    ]
    if source.get("description"):
        lines.append(f"\n{source['description']}")
    if source.get("referenced_by"):
        lines.append(
            f"\nConsommée par : {', '.join(f'`{item}`' for item in source['referenced_by'])}"
        )
    columns = source.get("columns") or []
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
    return "\n".join(lines)


def main() -> None:
    logger.info(
        "Démarrage du serveur MCP ikks-bigquery (projet=%s, auth=%s, plafond=%s)",
        settings.project,
        settings.auth_mode,
        settings.max_bytes_billed_human,
    )
    mcp.run()
