# ikks-data-lab

Projet dbt analytique d'IKKS sur Google BigQuery.
Architecture **médaillon** (bronze / silver / gold) + modélisation **Kimball**
dans la couche gold, avec data quality, data observability et CI/CD intégrés
dès le bootstrap du projet.

---

## Stack

| Brique | Outil | Rôle |
|---|---|---|
| Transformation | **dbt-core** + `dbt-bigquery` | SQL versionné, testé, documenté |
| Identité / accès | **OAuth** (local) + **Workload Identity Federation** (CI) | Aucun JSON key, audit trail GCP |
| Tests métier | `dbt-utils` + `dbt_expectations` | Tests génériques riches |
| Tests architecture | `dbt_project_evaluator` | Lint architectural |
| Observabilité | **Elementary Data** + `edr` CLI | Anomalies volume / fraîcheur / schéma + report HTML + Slack |
| Documentation | **dbt-osmosis** | Propagation colonne -> couverture 100% en CI |
| Lineage colonne | **dbt-colibri** | Rapport HTML lineage colonne, publié sur GitHub Pages |
| Linting | `sqlfluff` + `dbt-checkpoint` | Style + hygiène |
| CI/CD | GitHub Actions | Slim CI sur PR, build prod planifié, docs, freshness |

---

## Architecture des couches

```
                +---------------------------+
   BigQuery     |        prod_raw           |  <- ingéré par Fivetran / Airbyte
   dataset:raw  |  (dotsoft_*, numberly_*,  |
                |   sfdc_*, one_*)          |
                +-------------+-------------+
                              | sources.yml
                              v
              +----------------------------------+
   BRONZE     |   sources dbt (bronze)           |
              +----------------+-----------------+
                               |
                               v
              +----------------------------------+
   SILVER     |   models/0_staging/<source>/        |  -> prod_staging
              |   models/1_intermediate/<domain>/   |  -> prod_intermediate
              +----------------+--------------------+
                               |
                               v
              +-------------------------------------+
   GOLD       |   models/2_marts/core/              |  -> prod_core         (dim_*)
              |   models/2_marts/retail/            |  -> prod_marts_retail (fct_*)
              |   models/2_marts/crm/               |  -> prod_marts_crm
              |   models/2_marts/marketing/         |  -> prod_marts_marketing
              +----------------------------------+
```

### Convention de nommage

- `stg_<source>__<entity>` : staging (vue, déduppée, typée).
- `int_<domain>__<purpose>` : intermédiaire (ephemeral, jamais consommé directement).
- `dim_<entity>` : dimensions conformes (gold/core).
- `fct_<entity>` : tables de faits par domaine (gold/<domain>).
- `snp_<source>__<entity>` : SCD2 (`snapshots/`).

### Stratégie de datasets

| Target | Dataset BigQuery |
|---|---|
| `dev` (local OAuth) | `dev_<user>` puis suffixe par couche : `dev_<user>_staging`, `dev_<user>_core`, … |
| `ci` (PR) | `ci_pr_<pr_number>_<layer>` (ephemère, supprimé en fin de job) |
| `prod` | `prod_staging`, `prod_intermediate`, `prod_core`, `prod_marts_retail`, `prod_marts_crm`, `prod_marts_marketing`, `prod_elementary`, `prod_snapshots`, `prod_dbt_test_failures` |

La logique de mapping vit dans `macros/utils/generate_schema_name.sql`.
Le choix d'un dataset par layer/domaine en prod permet :
- des IAM granulaires (un produit data peut être ouvert à un consommateur sans tout exposer),
- des coûts traçables par dataset,
- une migration future vers dbt Mesh sans réorganisation physique.

---

## Démarrage rapide

### 1. Pré-requis

- Python 3.11+
- `gcloud` CLI
- Accès au projet GCP `ikks-data-lab` (rôles BigQuery User + Data Editor sur ton dataset dev)

### 2. Installation

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

# Auth GCP OAuth
gcloud auth login
gcloud auth application-default login
gcloud config set project ikks-data-lab

# Profil dbt
mkdir -p ~/.dbt
cp profiles.example.yml ~/.dbt/profiles.yml

# Dépendances dbt
dbt deps
```

### 3. Smoke test

```bash
dbt debug --target dev
dbt parse --target dev
dbt build --select stg_dotsoft__tickets --target dev
```

### 4. Workflow quotidien

```bash
# Construire tout ce qui a changé + en aval
dbt build --select state:modified+ --defer --state ./state --target dev

# Propager les docs colonne
dbt-osmosis yaml refactor --target dev

# Linter le SQL
sqlfluff lint models/ tests/ snapshots/

# Générer le report Elementary local
edr report --profiles-dir ~/.dbt --profile-target dev
```

### 5. Lineage colonne (dbt-colibri)

```bash
dbt-colibri generate --output colibri_output
open colibri_output/index.html
```

---

## Data quality - 4 niveaux

1. **Schéma / typage** : staging force le type + dédupe.
2. **Tests dbt** (`not_null`, `unique`, `relationships`, `accepted_values`,
   `dbt_expectations.*`) déclarés YAML, exécutés à chaque `dbt build`.
3. **Tests singuliers** (`tests/singular/*`) pour les invariants business
   (réconciliation header / lignes, RGPD, identité).
4. **Tests Elementary** (`elementary.volume_anomalies`,
   `elementary.freshness_anomalies`, `elementary.schema_changes`) pour
   l'observabilité statistique - anomalies vs historique.

Toutes les failures sont stockées (`+store_failures: true`) dans
`prod_dbt_test_failures` pour analyse post-mortem.

### Couverture des tests basiques (revue initiale)

| Couche | Tests systématiques actuellement présents |
|---|---|
| Sources Dotsoft | `not_null`+`unique` sur PK (`ID_TICKET`, `ID_BA`, `ID_DISTRIB`, `CODE_CAMPAGNE_COMMERCIALE`, `id_client`), `not_null` sur référentiels (`CODE_RCT`, `CODE_MAGASIN`). `elementary.freshness_anomalies` + `elementary.volume_anomalies` sur `tickets`, `lignes_ticket`. `elementary.freshness_anomalies` sur `articles`, `consommateurs`. |
| Sources Salesforce | `not_null`+`unique` sur `Id` (consents, email_engagement, sms_engagement). `elementary.freshness_anomalies` (severity error) + `elementary.volume_anomalies` sur `email_engagement` et `sms_engagement`. |
| Sources Numberly | `not_null`+`unique` sur PK simples (`id_coupon`, `code_campagne_commerciale`), `unique_combination_of_columns` sur `consommateurs(id_client, id_marque)`. `elementary.volume_anomalies` sur `reactions`. |
| Sources Orce | `not_null`+`unique` sur `transaction_id`, `elementary.freshness_anomalies` (severity error) + `elementary.volume_anomalies` sur `transactions`. |
| Staging | `not_null`+`unique` sur la PK de chaque modèle staging, `pii_columns_are_hashed` sur toutes les colonnes hashées. |
| Dimensions (gold/core) | `not_null`+`unique` sur les surrogate keys (`customer_key`, `product_key`, `store_key`, `campaign_key`, `date_key`) et sur les business keys déduppées. `accepted_values` sur les enums (`marketing_optin_status`, `lifecycle_status`, `campaign_status`, `source_system`). |
| Faits (gold/domains) | `not_null`+`unique` sur les surrogate keys (`sales_key`, `sales_line_key`, `engagement_key`), `relationships` vers les dimensions, `accepted_values` sur les enums (`channel`, `source_system`). `elementary.volume_anomalies` + `elementary.freshness_anomalies` sur les trois faits tier-1. |

Cette base est volontairement minimaliste pour une mise en route rapide.
La roadmap des tests à venir :
- ajouter des `dbt_utils.expression_is_true` métier (réconciliation
  entête / lignes, marges >= 0, etc.) ;
- resserrer les `severity` Elementary à `error` sur les sources tier-1
  après 30 jours d'apprentissage statistique ;
- ajouter des tests `dbt_expectations.expect_column_values_to_match_regex`
  sur les codes (EAN, IBAN, numéro de fidélité).

## Data observability - Elementary

- Tests d'anomalie déclarés au niveau modèle (cf. `fct_sales`, `fct_sales_lines`,
  `fct_marketing_engagement`) et au niveau source (cf. `dotsoft.tickets`,
  `dotsoft.lignes_ticket`, `salesforce.*`, `orce.transactions`,
  `numberly.reactions`).
- Métadonnées collectées via le package `elementary-data/elementary`. Le
  hook `on-run-end` est auto-injecté par le package (depuis 0.13).
- Rapport HTML statique généré chaque nuit, hébergé sur GitHub Pages
  (workflow `docs_deploy.yml`).
- Alertes Slack en cas d'échec via `edr monitor` (workflow `cd_prod.yml`).
- Routage des alertes par canal : déclaré sous `meta.slack_channel` au
  niveau source (cf. `*_sources.yml`), validé contre l'allowlist
  `edr_config.yml > slack.allowed_channels`.

### Premier setup local (une fois par dev)

```bash
# 1) Installer les paquets dbt + le CLI edr
dbt deps                              # installe elementary-data
pip install -r requirements.txt       # installe edr

# 2) Premier run : créer le schéma obs_elementary
dbt run --select elementary --target dev

# 3) Smoke test sur un seul mart - les anomaly tests Elementary ne se
#    déclenchent que sur les marts/sources testés
dbt build --select fct_sales --target dev

# 4) Générer le rapport HTML local
edr report \
  --profile-target dev \
  --profiles-dir ~/.dbt \
  --file-path edr_target/elementary_report.html
open edr_target/elementary_report.html
```

### Commandes courantes

```bash
# Vérifier les anomalies depuis le dernier run dbt
edr monitor --profile-target dev --profiles-dir ~/.dbt

# Re-générer le rapport et le pousser sur Slack
edr monitor --profile-target prod --slack-webhook "$SLACK_DATA_WEBHOOK"

# Lister les tests Elementary actifs dans le projet
dbt ls --select "config.severity:warn,test_type:generic" \
       --resource-type test \
       --output name | grep elementary
```

### Calibrage des seuils

Tous les tests `elementary.volume_anomalies` et `elementary.freshness_anomalies`
sont en `severity: warn` au démarrage : on accepte d'avoir du bruit pendant
la phase d'apprentissage statistique (30 jours minimum d'historique). Au
bout d'un mois de retour terrain, resserrer en `severity: error` les tests
sur les sources tier-1 (`dotsoft.tickets`, `salesforce.email_engagement`,
`orce.transactions`).

Les seuils par défaut (60j d'apprentissage, sensibilité 3.0) sont
centralisés dans `edr_config.yml > anomaly_detection`. Ils peuvent être
surchargés ponctuellement dans chaque `*_models.yml` (cf. `fct_sales` qui
fournit son `training_period` explicite).

Le flag `exclude_detection_period_from_training: true` est posé sur tous
les anomaly tests pour éviter qu'une anomalie en cours pollue
l'apprentissage et masque les futures anomalies.

### Tests "à seuil absolu" (Elementary 0.23+)

En complément des anomaly tests statistiques (qui nécessitent 30j
d'historique avant d'être actionnables), on pose des tests à seuil absolu
qui sont opérationnels dès J0 :

| Test | Posé sur | Seuil |
|---|---|---|
| `elementary.execution_sla` | `fct_sales`, `fct_sales_lines`, `fct_marketing_engagement` | Build dbt avant 08:00 Europe/Paris (le cron prod tourne à 03:00 UTC = 05:00 Paris). |
| `elementary.data_freshness_sla` | `dotsoft.tickets`, `dotsoft.lignes_ticket` | `max(_ingested_at)` > 06:00 Europe/Paris ce matin (= ingestion fraîche depuis minuit). |

Ces tests sont taggués `sla` + `elementary` pour pouvoir les sélectionner
en une commande : `dbt test --select tag:sla`.

### Migration Elementary 0.18 → 0.23

Si tu reprends un environnement sur lequel Elementary 0.18.x tournait
déjà (anciens jobs CI, schéma `obs_elementary` existant), il faut
re-créer les tables Elementary une seule fois après le bump :

```bash
dbt deps                                                            # récupère 0.23.x
pip install -r requirements.txt --upgrade                           # bump CLI edr en lockstep
dbt run --select elementary --full-refresh --target dev             # recrée le schéma obs_elementary
dbt run --select elementary --full-refresh --target prod            # idem en prod (CD)
```

Raison : entre 0.18 et 0.21, les colonnes `failures` et `affected_rows`
sont passées en `bigint` dans `elementary_test_results`. Sans
`--full-refresh`, le merge incrémental dbt échoue.

---

## CI/CD

| Workflow | Trigger | Rôle |
|---|---|---|
| `ci_pr.yml`        | PR -> main | SQLFluff, `dbt parse/compile`, slim CI build, osmosis docs check, project_evaluator |
| `cd_prod.yml`      | push main + cron quotidien 03:00 UTC | seed + snapshot + build + Elementary monitor |
| `docs_deploy.yml`  | push main | docs dbt + lineage colonne (Colibri) -> GitHub Pages |
| `freshness_check.yml` | cron horaire | `dbt source freshness` + Slack |

### Auth en CI

OAuth seul ne marche pas en environnement non-interactif. Nous utilisons
**Workload Identity Federation** (toujours sans clé JSON) :

1. Créer un pool WIF + provider GitHub dans GCP.
2. Lier deux service accounts (`dbt-ci-runner@…`, `dbt-prod-runner@…`).
3. Ajouter les secrets GitHub : `GCP_WIF_PROVIDER`,
   `GCP_CI_SERVICE_ACCOUNT`, `GCP_PROD_SERVICE_ACCOUNT`,
   `DBT_CI_SERVICE_ACCOUNT`, `DBT_PROD_SERVICE_ACCOUNT`,
   `SLACK_DATA_WEBHOOK`.
4. Les jobs récupèrent un access_token via `google-github-actions/auth@v2`,
   puis dbt s'authentifie via `method: oauth` + `impersonate_service_account`.

Voir `docs/architecture.md` pour le pas-à-pas.

---

## Documentation

- Couverture **100%** des descriptions colonne enforced par `dbt-osmosis --check` dans la CI.
- Site dbt + lineage colonne publiés sur GitHub Pages à chaque merge.
- Blocs de doc partagés dans `models/3_docs/_doc_blocks.md`.
- Owners, channels Slack, niveaux SLA et flag PII renseignés dans `meta:`.

---

## Structure du repo

```
.
├── .github/workflows/             # CI/CD
├── analyses/
├── docs/
│   └── architecture.md            # Détails infra/auth/dataset layout
├── macros/
│   ├── grants/
│   ├── tests/                     # custom generic tests
│   └── utils/                     # generate_schema_name, surrogate_key, etc.
├── models/
│   ├── 0_staging/                 # silver/staging (1 modèle = 1 table source)
│   │   ├── dotsoft/
│   │   ├── numberly/
│   │   ├── salesforce/
│   │   └── orce/
│   ├── 1_intermediate/            # silver/intermediate (ephemeral)
│   ├── 2_marts/                   # gold (Kimball dimensional)
│   │   ├── core/                  # dim_* conformes
│   │   ├── retail/
│   │   ├── crm/
│   │   └── marketing/
│   └── 3_docs/_doc_blocks.md      # doc blocks réutilisables
├── seeds/
├── snapshots/
├── tests/singular/                # tests d'invariants business
├── .colibri.yml
├── .dbt-osmosis.yml
├── .pre-commit-config.yaml
├── .sqlfluff
├── dbt_project.yml
├── packages.yml
├── profiles.example.yml
├── requirements.txt
└── selectors.yml
```

---

## Roadmap

- Décliner `stg_*` pour le reste des tables `numberly_*` (squelette en place).
- Ajouter `mart_crm/fct_customer_loyalty` à partir de
  `numberly_comptes_fidelite` + `numberly_bons_achat`.
- Mettre en place une couche **semantic layer** (MetricFlow) sur les marts.
- Implémenter Row-Access Policies BigQuery pilotées via `on-run-end`.
- Évaluer le passage à dbt Mesh si plus de 2 équipes parallèles.
