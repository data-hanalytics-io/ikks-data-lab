#!/usr/bin/env python3
"""
generate_sources_and_staging.py
================================

Régénère les fichiers `_<source>__sources.yml`, `_<source>__models.yml` et tous
les modèles `stg_<source>__<entity>.sql` à partir d'un dump
INFORMATION_SCHEMA.COLUMNS de BigQuery.

Comment regénérer le dump :

    bq --project_id=ikks-data-lab query --use_legacy_sql=false \\
       --format=csv --max_rows=100000 '
       SELECT table_name, ordinal_position, column_name, data_type, is_nullable
       FROM `ikks-data-lab.raw.INFORMATION_SCHEMA.COLUMNS`
       WHERE table_name NOT IN (
         "dotsoft_consommateurs_backup_corrupted",
         "tmp_schema_consommateurs",
         "sample"
       )
       ORDER BY table_name, ordinal_position
    ' > scripts/raw_columns.csv

Puis :

    python scripts/generate_sources_and_staging.py

Ce script est idempotent : il écrase entièrement les fichiers générés.
"""

from __future__ import annotations

import csv
import re
import textwrap
from collections import defaultdict
from pathlib import Path

# ---------------------------------------------------------------------------
# Config
# ---------------------------------------------------------------------------
ROOT = Path(__file__).resolve().parent.parent
CSV_PATH = ROOT / "scripts" / "raw_columns.csv"
STAGING_ROOT = ROOT / "models" / "0_staging"

# Source-system → (dbt source name, folder, prefix in table name)
SOURCE_MAP = {
    "dotsoft":    ("dotsoft",    "dotsoft",    "dotsoft_"),
    "numberly":   ("numberly",   "numberly",   "numberly_"),
    "sfdc":       ("salesforce", "salesforce", "sfdc_"),
    "orce":       ("orce",       "orce",       "orce_"),
}

# Domains for tagging
DOMAIN_TAGS = {
    "dotsoft":    ["domain:retail",    "source:dotsoft"],
    "numberly":   ["domain:crm",       "source:numberly"],
    "salesforce": ["domain:marketing", "source:salesforce"],
    "orce":       ["domain:retail",    "source:orce"],
}

# Source-level metadata
SOURCE_META = {
    "dotsoft": {
        "description":
            "Système caisse historique Dotsoft. Tables ingérées en `raw` par le "
            "loader Dotsoft (dépose ZIP -> BigQuery). Toutes les colonnes "
            "métier sont en STRING dans la couche bronze ; les casts numériques "
            "et temporels sont effectués au staging.",
        "loader": "dotsoft_loader",
        "owner": "data-platform@ikks.com",
        "slack_channel": "#data-alerts-retail",
        "sla_hours": 24,
        "freshness_warn_hours": 24,
        "freshness_error_hours": 48,
    },
    "numberly": {
        "description":
            "Plateforme CRM Numberly : consommateurs, comptes fidélité, "
            "campagnes, envois et reactions. Tables principalement "
            "**externes** (CSV / Parquet sur GCS) avec typage natif.",
        "loader": "numberly_export",
        "owner": "crm-team@ikks.com",
        "slack_channel": "#data-alerts-crm",
        "sla_hours": 24,
        "freshness_warn_hours": 24,
        "freshness_error_hours": 48,
    },
    "salesforce": {
        "description":
            "Salesforce Marketing Cloud : consentements RGPD et événements "
            "d'engagement (email, SMS). Tables alimentées par le connecteur "
            "Salesforce -> BigQuery.",
        "loader": "salesforce_connector",
        "owner": "marketing-ops@ikks.com",
        "slack_channel": "#data-alerts-marketing",
        "sla_hours": 6,
        "freshness_warn_hours": 6,
        "freshness_error_hours": 24,
    },
    "orce": {
        "description":
            "Plateforme transactionnelle Orce (e-commerce + omnicanal). "
            "Flux temps réel via Pub/Sub -> BigQuery.",
        "loader": "orce_pubsub",
        "owner": "ecom-data@ikks.com",
        "slack_channel": "#data-alerts-retail",
        "sla_hours": 6,
        "freshness_warn_hours": 6,
        "freshness_error_hours": 24,
    },
}

# ---------------------------------------------------------------------------
# Heuristics for column description, casting and PII detection
#
# These work on the column name LOWERCASED. The patterns are deliberately
# anchored to avoid false positives (DEVISE -> date was a real bug).
# ---------------------------------------------------------------------------

# Tokens that, when found in the lowercased column name as standalone words
# (preceded by start/underscore and followed by end/underscore), indicate a
# DATE column. Order matters: more specific first.
_DATE_TOKENS = (
    "date", "fdate", "dnaissance", "dcreationcompte", "dmodificationcompte",
    "dpremiereentreebasecrm", "dpremierecommande", "ddernierecommande",
    "ddernierereactionemail", "ddernieinteraction", "dderniereinteraction",
    "ddernieroutverture_consolidee", "ddernierclic_consolidee",
    "dpremieresourcecollecteacquisition_client", "dpremieresourcecollecteacquisition",
    "ddebut", "dfin", "ouverture", "fermeture", "naissance",
)

# Lowercased column-name SUFFIXES that indicate a TIMESTAMP / DATETIME column
_TS_SUFFIXES = ("_ts", "_at", "_tm", "_datetime", "datetm")
# Lowercased column-name PREFIXES (Numberly Hungarian: dXxx)
_TS_HUNGARIAN = ("dcreationcompte", "dmodificationcompte", "dpremiere",
                 "dderniere", "dnaissance", "dcommande", "dfacturation",
                 "dentree", "ddebut", "dfin")

# Lowercased prefixes that indicate a numeric (money/quantity/count) column
_NUM_PREFIXES = (
    "montant_", "prix_", "ca_", "chiffre_", "amount_", "price_", "taux_",
    "marge_", "nb_", "nombre_", "quantite_", "quantity_", "points_",
    "solde_", "ligne_montant", "ligne_quantite",
)

# Lowercased exact column names (or prefixes) that are 0/1 boolean-as-int
_FLAG_NAMES_PREFIX = (
    "estclient", "estfichemaster", "estservice", "estmagasinweb",
    "estouvertdimanche", "compteweb", "consentement_", "hardbounce",
    "softbounce", "spamtrap", "blacklist", "plainte", "feedbackloop",
    "actif", "reaction_3_mois", "reaction_6_mois", "reaction_12_mois",
    "client_valide", "client_acheteur", "commande_valide", "produit_valide",
    "ticket_avec_", "dernier_ticket_entite", "eticket", "ordre_achat",
    "aenfant", "annule", "consomme", "brule", "soldes",
    "promotion_hors_solde", "contient_produits_",
)

# Lowercased prefixes/exact-names that are integer IDs / numbers
_INT_PREFIXES = (
    "id_", "id", "num_", "numcommande", "isoweekofyear", "validite",
    "appartenance_affilie", "optin_", "code_client_groupe",
)


def _name(col: str) -> str:
    return col.lower()


def _is_hungarian_d(col: str) -> bool:
    """True for Numberly columns like `dCreationCompte` (lower-d + UpperCase).
    Importantly, this must NOT match Dotsoft ALL-CAPS columns like `DEVISE`."""
    return col[:1] == "d" and col[1:2].isupper()


def is_date_like(col: str) -> bool:
    c = _name(col)
    if _is_hungarian_d(col):
        # Hungarian columns are handled as TIMESTAMP first; only treat as DATE
        # when no time component is implied by the name.
        return False
    for token in ("date", "fdate"):
        if c == token or c.startswith(token + "_") or c.endswith("_" + token):
            return True
    for token in ("debut", "fin", "naissance", "ouverture", "fermeture",
                  "utilisation", "validite", "saison", "creation",
                  "modification", "expir", "echeance"):
        if c == token or ("_" + token) in c or c.startswith(token + "_"):
            return True
    return False


def is_timestamp_like(col: str) -> bool:
    c = _name(col)
    if any(c.endswith(suf) for suf in _TS_SUFFIXES):
        return True
    if _is_hungarian_d(col):
        return True
    for token in ("ts", "engagementdatetm", "consolidee", "interaction"):
        if c == token or c.endswith("_" + token):
            return True
    return False


def is_numeric_like(col: str) -> bool:
    c = _name(col)
    if any(c.startswith(p) for p in _NUM_PREFIXES):
        return True
    return False


def is_int_like(col: str) -> bool:
    c = _name(col)
    if any(c == p.rstrip("_") or c.startswith(p) for p in _INT_PREFIXES):
        return True
    if any(c == p.rstrip("_") or c.startswith(p) for p in _FLAG_NAMES_PREFIX):
        return True
    return False

# Columns we consider PII and must hash at staging
PII_PLAINTEXT_RE = re.compile(
    r"^(email|sha256email|md5email|emailaddress|sendtimeemailaddress|email_ret|"
    r"telmobile|telephone|telfixe|fixe|mobile|sendtimephonenumber|phone|"
    r"nom|prenom|nom_enfant|prenom_enfant|adresse1|adresse2|adresse3|adresse4|"
    r"adresse|ipaddress|useragenttext|messagetext|contact)$",
    re.IGNORECASE,
)

# Lookup-style descriptions for tokens at the start of a column name.
# Each entry is (case-insensitive prefix, template). The template uses "{tail}"
# placeholder for the humanized tail of the column name.
TOKEN_DESC = [
    ("libelle_",          "Libellé : {tail}."),
    ("nom_",              "Nom : {tail}."),
    ("code_",             "Code : {tail}."),
    ("id_",               "Identifiant : {tail}."),
    ("num_",              "Numéro : {tail}."),
    ("montant_",          "Montant : {tail}."),
    ("quantite_",         "Quantité : {tail}."),
    ("date_",             "Date : {tail}."),
    ("fdate_",            "Date (format brut Dotsoft 'YYYY-MM-DD') : {tail}."),
    ("nb_",               "Nombre : {tail}."),
    ("nombre_",           "Nombre : {tail}."),
    ("consentement_",     "Consentement : {tail}."),
    ("statut_",           "Statut : {tail}."),
    ("type_",             "Type : {tail}."),
    ("ca_",               "Chiffre d'affaires : {tail}."),
    ("ligne_",            "Ligne : {tail}."),
    ("ordre_achat_",      "Rang d'achat : {tail}."),
    ("ticket_avec_",      "Indicateur (0/1) ticket contenant article {tail}."),
    ("actif_",            "Indicateur (0/1) actif : {tail}."),
    ("reaction_",         "Indicateur (0/1) réaction : {tail}."),
    ("client_",           "Indicateur (0/1) client : {tail}."),
    ("dpremiere",         "Date de la première {tail}."),
    ("dderniere",         "Date de la dernière {tail}."),
    ("dcreation",         "Date de création {tail}."),
    ("dmodification",     "Date de modification {tail}."),
    ("dnaissance",        "Date de naissance{tail_opt}."),
    ("dcommande",         "Date de commande{tail_opt}."),
    ("dfacturation",      "Date de facturation{tail_opt}."),
    ("dentree",           "Date d'entrée {tail}."),
    ("ddebut",            "Date de début {tail}."),
    ("dfin",              "Date de fin {tail}."),
    ("hardbounce_",       "Indicateur hardbounce {tail}."),
    ("softbounce_",       "Indicateur softbounce {tail}."),
    ("blacklist_",        "Indicateur blacklist {tail}."),
    ("spamtrap_",         "Indicateur spamtrap {tail}."),
    ("plainte_",          "Indicateur plainte {tail}."),
]

# Audit / lineage columns documented uniformly across all stg models
AUDIT_DOCS = {
    "_ingested_at": "Horodatage d'ingestion brut par le loader (UTC).",
    "_source_zip":  "Nom du fichier ZIP source ayant alimenté la ligne (audit Dotsoft).",
    "_source_file": "Fichier source d'ingestion.",
}


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def to_snake(name: str) -> str:
    """`MONTANT_NET_TTC_EURO` / `dPremiereCommande` -> `montant_net_ttc_euro`."""
    s = re.sub(r"([a-z])([A-Z])", r"\1_\2", name)
    s = re.sub(r"[^a-zA-Z0-9_]", "_", s)
    s = re.sub(r"_{2,}", "_", s)
    return s.lower().strip("_")


def describe_column(name: str) -> str:
    """Best-effort French description from the column name."""
    if name in AUDIT_DOCS:
        return AUDIT_DOCS[name]
    if name.startswith("_"):
        return "Colonne technique d'audit (ingestion)."

    lower = name.lower()
    for prefix, template in TOKEN_DESC:
        if lower.startswith(prefix):
            tail = name[len(prefix):]
            tail_h = re.sub(r"[_-]", " ", to_snake(tail)).strip()
            tail_opt = (" – " + tail_h) if tail_h else ""
            if "{tail_opt}" in template:
                return template.format(tail_opt=tail_opt)
            return template.format(tail=tail_h or "(non précisé)")

    pretty = re.sub(r"[_-]", " ", to_snake(name)).strip()
    return f"Champ source : {pretty}."


def is_pii(name: str) -> bool:
    return bool(PII_PLAINTEXT_RE.match(name))


def cast_expression(col: str, bq_type: str) -> str:
    """Return the SQL expression to use in staging for this column."""
    snake = to_snake(col)
    bq_type = bq_type.upper()
    quoted = f"`{col}`"

    # Audit columns
    if col == "_ingested_at":
        return f"safe_cast({quoted} as timestamp) as _ingested_at"
    if col == "_source_zip":
        return f"{quoted} as _source_zip"

    # PII → hash to SHA-256 hex
    if is_pii(col):
        if "email" in col.lower():
            expr = f"to_hex(sha256(lower(trim(cast({quoted} as string)))))"
        elif any(t in col.lower() for t in ("mobile", "phone", "tel", "fixe")):
            expr = (f"to_hex(sha256(regexp_replace(coalesce(cast({quoted} as string), ''), "
                    f"r'\\\\D', '')))")
        else:
            expr = f"to_hex(sha256(lower(trim(cast({quoted} as string)))))"
        return f"{expr} as {snake}_hash"

    # Natively-typed columns keep their type, just rename
    if bq_type in ("INT64", "FLOAT64", "NUMERIC", "BIGNUMERIC", "BOOL",
                   "DATE", "TIMESTAMP", "DATETIME", "TIME", "JSON", "BYTES"):
        return f"{quoted} as {snake}"

    # STRING: try to coerce to the most useful type based on the column name.
    # Order matters: timestamp first (longer pattern), then date, then numeric.
    if is_timestamp_like(col):
        return f"safe_cast({quoted} as timestamp) as {snake}"
    if is_date_like(col):
        return f"safe_cast({quoted} as date) as {snake}"
    if is_numeric_like(col):
        return f"safe_cast({quoted} as numeric) as {snake}"
    if is_int_like(col):
        return f"safe_cast({quoted} as int64) as {snake}"

    # Default: trim, collapse spaces, null-out empty strings
    return (
        f"nullif(regexp_replace(trim(cast({quoted} as string)), r'\\s+', ' '), '') "
        f"as {snake}"
    )


def staged_column_name(col: str) -> str:
    """Name that ends up in the staging model."""
    if col.startswith("_"):
        return col
    if is_pii(col):
        return f"{to_snake(col)}_hash"
    return to_snake(col)


def staged_meta(col: str, bq_type: str) -> dict:
    meta = {}
    if is_pii(col):
        meta["contains_pii"] = True
        meta["hash"] = "sha256"
    return meta


# ---------------------------------------------------------------------------
# Generation
# ---------------------------------------------------------------------------
def load_columns() -> dict:
    """Returns {source: {entity: [{name, type, nullable}, ...]}}."""
    sources: dict = defaultdict(lambda: defaultdict(list))
    with CSV_PATH.open() as f:
        for row in csv.DictReader(f):
            tbl = row["table_name"]
            for source_key, (source_name, _folder, prefix) in SOURCE_MAP.items():
                if tbl.startswith(prefix):
                    entity = tbl[len(prefix):]
                    sources[source_name][entity].append({
                        "name": row["column_name"],
                        "type": row["data_type"],
                        "nullable": row["is_nullable"] == "YES",
                        "original_table": tbl,
                    })
                    break
    return sources


def render_sources_yaml(source_name: str, entities: dict) -> str:
    meta = SOURCE_META[source_name]
    domain_tags = DOMAIN_TAGS[source_name]
    tag_line = ", ".join(f'"{t}"' for t in (["bronze"] + domain_tags))

    out = [
        "version: 2",
        "",
        "sources:",
        f"  - name: {source_name}",
        "    description: |",
    ]
    for line in textwrap.wrap(meta["description"], width=78):
        out.append(f"      {line}")
    out += [
        f'    database: "{{{{ var(\'gcp_project\') }}}}"',
        f'    schema: "{{{{ var(\'raw_dataset\') }}}}"',
        f'    loader: {meta["loader"]}',
        "    loaded_at_field: _ingested_at",
        "    meta:",
        f'      owner: "{meta["owner"]}"',
        f'      slack_channel: "{meta["slack_channel"]}"',
        f"      sla_hours: {meta['sla_hours']}",
        "      medallion_layer: bronze",
        f"    tags: [{tag_line}]",
        "    freshness:",
        f"      warn_after:  {{ count: {meta['freshness_warn_hours']}, period: hour }}",
        f"      error_after: {{ count: {meta['freshness_error_hours']}, period: hour }}",
        "",
        "    tables:",
    ]

    for entity, cols in sorted(entities.items()):
        original = cols[0]["original_table"]
        out += [
            f"      - name: {entity}",
            f"        identifier: {original}",
            f'        description: "Source `{original}` - couche bronze."',
            "        columns:",
        ]
        for c in cols:
            desc = describe_column(c["name"]).replace('"', '\\"')
            out.append(f"          - name: {c['name']}")
            out.append(f'            description: "{desc}"')
            out.append(f"            data_type: {c['type'].lower()}")
            if is_pii(c["name"]):
                out.append("            meta: { contains_pii: true, raw_plaintext: true }")
        out.append("")

    return "\n".join(out).rstrip() + "\n"


def render_staging_sql(source_name: str, entity: str, cols: list) -> str:
    domain_tags = DOMAIN_TAGS[source_name]
    pii_flag = any(is_pii(c["name"]) for c in cols)
    tags = ["silver", "staging"] + domain_tags
    if pii_flag:
        tags.append("pii")
    tags_list = ", ".join(f"'{t}'" for t in tags)

    business_cols = [c for c in cols if not c["name"].startswith("_")]
    audit_cols = [c for c in cols if c["name"].startswith("_")]

    select_lines = []
    for c in business_cols:
        select_lines.append("        " + cast_expression(c["name"], c["type"]) + ",")
    for c in audit_cols:
        select_lines.append("        " + cast_expression(c["name"], c["type"]) + ",")
    select_lines.append("        '{{ invocation_id }}' as _dbt_invocation_id,")
    select_lines.append("        current_timestamp()   as _stg_loaded_at")

    body = "\n".join(select_lines)

    lines = [
        "{{ config(",
        "    materialized = 'view',",
        f"    tags = [{tags_list}]",
        ") }}",
        "",
        "{# ------------------------------------------------------------------",
        "   Couche SILVER / staging",
        f"   Source bronze : `{{{{ source('{source_name}', '{entity}') }}}}`",
        "   Règles : types castés (safe_cast), colonnes en snake_case,",
        "            PII hashées (SHA-256), colonnes d'audit conservées.",
        "   ------------------------------------------------------------------ #}",
        "",
        "with source as (",
        f"    select * from {{{{ source('{source_name}', '{entity}') }}}}",
        "),",
        "",
        "renamed as (",
        "    select",
        body,
        "    from source",
        ")",
        "",
        "select * from renamed",
        "",
    ]
    return "\n".join(lines)


def render_models_yaml(source_name: str, entities: dict) -> str:
    out = ["version: 2", "", "models:"]
    for entity, cols in sorted(entities.items()):
        model_name = f"stg_{source_name}__{entity}"
        original = cols[0]["original_table"]
        pii_flag = any(is_pii(c["name"]) for c in cols)
        out += [
            f"  - name: {model_name}",
            f"    description: |",
            f"      Couche **silver / staging** de `{original}`.",
            f"      Types castés, colonnes renommées en snake_case, PII hashées en SHA-256.",
            f"    meta:",
            f"      medallion_layer: silver",
            f"      source_table: {original}",
            f"      contains_pii: {str(pii_flag).lower()}",
            f"    columns:",
        ]

        # First non-audit non-pii col is the most likely PK candidate
        primary_key_candidate = None
        for c in cols:
            if c["name"].startswith("_"):
                continue
            lc = c["name"].lower()
            if lc.startswith("id_") or lc == "id" or lc.endswith("_id"):
                primary_key_candidate = staged_column_name(c["name"])
                break

        for c in cols:
            staged = staged_column_name(c["name"])
            desc = describe_column(c["name"]).replace('"', '\\"')
            block = [
                f"      - name: {staged}",
                f"        description: \"{desc}\"",
            ]
            meta = staged_meta(c["name"], c["type"])
            if meta:
                meta_str = "{ " + ", ".join(f"{k}: {str(v).lower() if isinstance(v, bool) else v}" for k, v in meta.items()) + " }"
                block.append(f"        meta: {meta_str}")
            # Generic tests
            tests = []
            if staged == primary_key_candidate:
                tests.extend(["not_null", "unique"])
            if is_pii(c["name"]):
                tests.append("pii_columns_are_hashed")
            if tests:
                test_lines = "        data_tests:"
                block.append(test_lines)
                for t in tests:
                    block.append(f"          - {t}")
            out.extend(block)
        out.append("")
    return "\n".join(out).rstrip() + "\n"


def main():
    sources = load_columns()

    for source_name, entities in sources.items():
        folder = STAGING_ROOT / source_name
        folder.mkdir(parents=True, exist_ok=True)

        # ---- sources YAML
        sources_yaml = folder / f"_{source_name}__sources.yml"
        sources_yaml.write_text(render_sources_yaml(source_name, entities))
        print(f"WRITE {sources_yaml.relative_to(ROOT)}")

        # ---- staging SQL per entity
        for entity, cols in sorted(entities.items()):
            sql_path = folder / f"stg_{source_name}__{entity}.sql"
            sql_path.write_text(render_staging_sql(source_name, entity, cols))
            print(f"WRITE {sql_path.relative_to(ROOT)}")

        # ---- models YAML
        models_yaml = folder / f"_{source_name}__models.yml"
        models_yaml.write_text(render_models_yaml(source_name, entities))
        print(f"WRITE {models_yaml.relative_to(ROOT)}")

    print("\nDone.")


if __name__ == "__main__":
    main()
