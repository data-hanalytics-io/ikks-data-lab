# Architecture - ikks-data-lab

## 1. Vue d'ensemble

Un seul projet GCP (`ikks-data-lab`), un seul projet dbt, plusieurs datasets
BigQuery pilotés par dbt. Architecture **médaillon** sur 3 couches avec
modélisation **dimensionnelle Kimball** dans la couche gold.

```
┌─────────────────────────────────────────────────────────────────────┐
│                    GCP project: ikks-data-lab                       │
│                                                                     │
│  ┌─────────────┐    ┌──────────────┐    ┌────────────────────────┐  │
│  │   raw       │ -> │ prod_staging │ -> │ prod_core              │  │
│  │   raw_crm   │    │ prod_inter…  │    │ prod_marts_retail      │  │
│  │ (bronze)    │    │ (silver)     │    │ prod_marts_crm         │  │
│  └─────────────┘    └──────────────┘    │ prod_marts_marketing   │  │
│        ^                  ^             │ (gold)                 │  │
│        |                  |             └────────────────────────┘  │
│   Fivetran/Airbyte        |                       |                 │
│   (out-of-scope)          |                       v                 │
│                           |             ┌─────────────────┐         │
│                           +-------------┤  dbt project    │         │
│                                         │  ikks-data-lab  │         │
│                                         └─────────────────┘         │
└─────────────────────────────────────────────────────────────────────┘
```

## 2. Architecture médaillon

### Bronze
- Datasets : `raw`, `raw_crm` déjà alimentés par les pipelines d'ingestion.
- Représentés dans dbt comme `sources:` avec `freshness:` actif.
- Aucune transformation, aucune écriture côté dbt.

### Silver
- `models/0_staging/<source>/` : un modèle 1:1 par table source, en vue,
  produit la version typée/déduppée/normalisée (PII hashée).
- `models/1_intermediate/<domain>/` : enrichissements et résolution d'identité
  inter-sources, en `ephemeral` (jamais matérialisé).

### Gold
- `models/2_marts/core/` : dimensions conformes Kimball (clés surrogate SHA-256,
  réutilisables par tous les marts).
- `models/2_marts/<domain>/` : tables de faits incrémentales par domaine
  (`fct_sales`, `fct_marketing_engagement`, `fct_customer_consents`).
- Matérialisation : `incremental` (merge) avec partitioning par date
  d'événement et clustering sur les FKs majeures.

## 3. Identité et accès

### En local (dev)

```bash
gcloud auth login
gcloud auth application-default login
gcloud config set project ikks-data-lab
```

Profil `dev` : `method: oauth` -> dbt utilise les ADCs (Application
Default Credentials) de l'utilisateur. Chaque développeur écrit dans son
propre dataset `dev_<user>_*`.

### En CI/CD - Workload Identity Federation

Plus jamais de clé JSON. Setup à faire une seule fois côté GCP :

```bash
# 1. Pool d'identités fédérées
gcloud iam workload-identity-pools create "github" \
  --location="global" \
  --display-name="GitHub Actions"

# 2. Provider OIDC GitHub
gcloud iam workload-identity-pools providers create-oidc "github-provider" \
  --location="global" \
  --workload-identity-pool="github" \
  --display-name="GitHub OIDC" \
  --attribute-mapping="google.subject=assertion.sub,attribute.repository=assertion.repository,attribute.repository_owner=assertion.repository_owner" \
  --attribute-condition="assertion.repository_owner == 'ikks-org'" \
  --issuer-uri="https://token.actions.githubusercontent.com"

# 3. Service accounts dbt (CI + PROD)
gcloud iam service-accounts create dbt-ci-runner --display-name="dbt CI runner"
gcloud iam service-accounts create dbt-prod-runner --display-name="dbt PROD runner"

# 4. Bind du repo GitHub -> SA
PROJECT_NUMBER=$(gcloud projects describe ikks-data-lab --format='value(projectNumber)')

for SA in dbt-ci-runner dbt-prod-runner; do
  gcloud iam service-accounts add-iam-policy-binding \
    "${SA}@ikks-data-lab.iam.gserviceaccount.com" \
    --role="roles/iam.workloadIdentityUser" \
    --member="principalSet://iam.googleapis.com/projects/${PROJECT_NUMBER}/locations/global/workloadIdentityPools/github/attribute.repository/ikks-org/ikks-data-lab"
done

# 5. Rôles BigQuery sur le projet
for SA in dbt-ci-runner dbt-prod-runner; do
  gcloud projects add-iam-policy-binding ikks-data-lab \
    --member="serviceAccount:${SA}@ikks-data-lab.iam.gserviceaccount.com" \
    --role="roles/bigquery.dataEditor"
  gcloud projects add-iam-policy-binding ikks-data-lab \
    --member="serviceAccount:${SA}@ikks-data-lab.iam.gserviceaccount.com" \
    --role="roles/bigquery.jobUser"
done
```

Secrets GitHub à renseigner :

| Secret | Valeur |
|---|---|
| `GCP_WIF_PROVIDER` | `projects/<PROJECT_NUMBER>/locations/global/workloadIdentityPools/github/providers/github-provider` |
| `GCP_CI_SERVICE_ACCOUNT` | `dbt-ci-runner@ikks-data-lab.iam.gserviceaccount.com` |
| `GCP_PROD_SERVICE_ACCOUNT` | `dbt-prod-runner@ikks-data-lab.iam.gserviceaccount.com` |
| `DBT_CI_SERVICE_ACCOUNT` | `dbt-ci-runner@ikks-data-lab.iam.gserviceaccount.com` |
| `DBT_PROD_SERVICE_ACCOUNT` | `dbt-prod-runner@ikks-data-lab.iam.gserviceaccount.com` |
| `SLACK_DATA_WEBHOOK` | Webhook Slack pour alertes |

## 4. Stratégie d'environnements et de datasets

| Environnement | Dataset(s) | Auth | Quota / Cap |
|---|---|---|---|
| dev (local) | `dev_<user>` + suffixes par layer | OAuth user | `maximum_bytes_billed: 1 GB` |
| ci (PR)     | `ci_pr_<pr_number>_<layer>`        | WIF + impersonation | `5 GB` + dataset détruit en fin de job |
| prod        | `prod_<layer>` / `prod_marts_<domain>` | WIF + impersonation | `100 GB`, planifié |

Le routage est entièrement piloté par `macros/utils/generate_schema_name.sql`
+ les configs `+schema:` dans `dbt_project.yml`.

### Pourquoi des datasets prod par domaine ?

1. **IAM granulaire** : on peut ouvrir `prod_marts_marketing` à l'équipe
   campagnes sans exposer `prod_marts_retail`.
2. **Suivi des coûts** : `INFORMATION_SCHEMA.JOBS_BY_PROJECT` + labels
   permettent d'attribuer le coût par produit data.
3. **Row-Access Policies** plus simples à appliquer.
4. **Préparation à dbt Mesh** : si on passe en multi-projets dbt plus tard,
   chaque mart est déjà isolé physiquement.

## 5. Data quality - défense en profondeur

```
   ┌───────────────────────────────────────────────────────────────┐
   │  L1: type+rename+dedupe au staging                            │
   ├───────────────────────────────────────────────────────────────┤
   │  L2: tests dbt génériques (not_null, unique, FK, accepted)    │
   ├───────────────────────────────────────────────────────────────┤
   │  L3: tests singulier (RGPD, réconciliation, identité)         │
   ├───────────────────────────────────────────────────────────────┤
   │  L4: Elementary anomaly detection (volume, freshness, schema) │
   └───────────────────────────────────────────────────────────────┘
```

- `+store_failures: true` global : les lignes en échec sont écrites dans
  `prod_dbt_test_failures` pour investigation.
- Sévérité `warn` par défaut sur les tests d'engagement, `error` sur les
  marts tier-1 (cf. `dbt_project.yml > tests > marts`).

## 6. Data observability - Elementary

- Package : `elementary-data/elementary` (collecte metadata).
- CLI : `edr` (génération report + alerting).
- Tests d'anomalie déclarés au niveau modèle (cf. `fct_sales`).
- Slack : `edr monitor` envoie les anomalies dans `#data-alerts-*`
  (configurable par source via `meta.slack_channel`).
- Report HTML hébergé sur GitHub Pages (intégré au site dbt + colibri).

## 7. Documentation - obligation enforced

- Chaque modèle a une `description:`.
- Chaque colonne a une `description:`.
- `dbt-osmosis yaml refactor --check` échoue la CI si une seule colonne
  n'est pas documentée (héritage colonne `parent -> enfant` automatique).
- Blocs Markdown réutilisables : `models/3_docs/_doc_blocks.md`.

## 8. Lineage colonne - dbt-colibri

- `dbt-colibri generate` crée un site HTML statique du lineage colonne.
- Publié sur GitHub Pages aux côtés de `dbt docs` (`/lineage/`).
- Complète `dbt docs` qui s'arrête au lineage modèle.

## 9. Roadmap technique

1. Row-Access Policies sur `dim_customers` (PII).
2. Column-level encryption pour `email_hash` (BigQuery AEAD).
3. Semantic Layer (MetricFlow) sur les marts tier-1.
4. dbt Mesh quand >2 équipes contributrices (un projet par domaine,
   `dependencies.yml` cross-projects).
