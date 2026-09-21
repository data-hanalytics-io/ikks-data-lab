# ikks-bq-mcp — serveur MCP BigQuery pour Claude Desktop

Permet à chaque collaborateur d'interroger le data lab IKKS depuis Claude Desktop,
**avec son propre compte Google** et donc ses propres droits BigQuery, tout en
partageant le même contexte métier : documentation dbt, définitions canoniques de
KPI et méthodologies d'analyse.

```
┌─────────────────┐   stdio/MCP   ┌──────────────────┐   OAuth utilisateur   ┌──────────┐
│  Claude Desktop │ ◄───────────► │   ikks-bq-mcp    │ ◄───────────────────► │ BigQuery │
│  (poste local)  │               │  (poste local)   │  identité réelle      │  EU      │
└─────────────────┘               └──────────────────┘                       └──────────┘
                                          │
                                          ├── contexte dbt embarqué (41 modèles documentés)
                                          ├── catalogue de KPI (définitions canoniques)
                                          └── garde-fous : lecture seule, plafond de coût
```

Le serveur tourne sur le poste de chaque utilisateur. Aucun compte de service
partagé, aucune clé JSON, aucune infrastructure à héberger : l'IAM BigQuery
s'applique nativement et les audit logs GCP tracent la vraie personne derrière
chaque requête.

---

## Ce que le serveur expose

### Tools d'analyse

| Tool | Rôle |
|---|---|
| `context_overview` | Vue d'ensemble : modèles par couche, paramètres métier, KPI disponibles |
| `kpi_list` / `kpi_get` | Catalogue et définition canonique d'un indicateur (formule, SQL, pièges) |
| `kpi_run` | Exécute le SQL de référence d'un KPI, sans risque d'erreur de formule |
| `kpi_conventions` | Conventions transverses : TTC/HT, net des retours, grain, devise |
| `dbt_search_models` | Recherche un modèle par nom, tag, description ou colonne |
| `dbt_get_model` | Fiche complète d'un modèle : colonnes documentées, lineage, tests |
| `dbt_find_column` | Dans quels modèles apparaît une colonne (lève les ambiguïtés de nommage) |
| `dbt_lineage` | Amont, aval et dashboards impactés |
| `bq_list_datasets` / `bq_list_tables` | Exploration de l'entrepôt |
| `bq_find_table` | Localise une table par son nom, où qu'elle soit (gratuit) |
| `context_validate` | Confronte le catalogue embarqué à l'entrepôt et chiffre la dérive |
| `bq_describe_table` | Schéma réel, partitionnement, volume, fraîcheur |
| `bq_dry_run` | Validation et estimation de coût sans exécution |
| `bq_query` | Exécution d'une requête SELECT |
| `data_freshness` | Dernière mise à jour des tables d'une couche (gratuit, métadonnées) |
| `auth_status` / `auth_login` / `auth_logout` | Gestion de la session Google |

### Resources et prompts

Resources : `ikks://contexte/apercu`, `ikks://kpi/catalogue`, `ikks://kpi/{id}`,
`ikks://modele/{nom}`.

Prompts : « Analyse ad hoc sur le data lab », « Expliquer un KPI »,
« Contrôle de cohérence avant diffusion ».

---

## Installation — administrateur (une seule fois)

### 1. Créer le client OAuth dans GCP

L'écran de consentement doit être **interne** pour éviter toute procédure de
vérification Google, et le client de type **application de bureau** (le flux de
boucle locale, seul flux recommandé par la RFC 8252 pour une app installée).

Dans la console GCP, projet `ikks-data-lab` :

1. **API et services → Écran de consentement OAuth** : type d'utilisateur
   *Interne*, nom de l'application « IKKS Data Lab — Claude ».
2. **Identifiants → Créer des identifiants → ID client OAuth** : type
   *Application de bureau*, nom « ikks-bq-mcp ».
3. Récupérer `client_id` et `client_secret`.

Le secret d'un client de bureau n'est pas un secret au sens cryptographique (il
est nécessairement distribué avec l'application), mais il ne doit pas être
committé pour autant : diffusez-le par le gestionnaire de mots de passe de
l'équipe.

### 2. Donner les droits BigQuery aux collaborateurs

Le serveur n'accorde aucun droit : il ne fait que porter l'identité de
l'utilisateur. Chaque collaborateur a besoin de :

```bash
# Droit de lancer des jobs de requête (facturés au projet)
gcloud projects add-iam-policy-binding ikks-data-lab \
  --member="user:prenom.nom@ikks.com" \
  --role="roles/bigquery.jobUser"

# Droit de lecture sur les datasets d'analyse (à répéter par dataset)
bq add-iam-policy-binding \
  --member="user:prenom.nom@ikks.com" \
  --role="roles/bigquery.dataViewer" \
  ikks-data-lab:mart_gold_retail
```

Pour un groupe, préférer `group:data-analysts@ikks.com`. Le projet dispose aussi
de la macro `grant_select_to_readers` pour industrialiser ces grants côté dbt.

Restreindre les analystes à la couche gold est une bonne pratique : ajoutez
`IKKS_BQ_ALLOWED_DATASET_PREFIXES=mart_gold_` dans leur configuration.

### 3. Publier le contexte métier à jour

L'artefact `src/ikks_bq_mcp/data/dbt_context.json` est versionné et embarqué dans
le package : c'est lui qui donne au serveur la connaissance du modèle de données.
Deux générateurs le produisent, dans le même format.

**Depuis la production (recommandé).** dbt publie ses artefacts dans le dataset
Elementary à chaque run : ce générateur les lit, donc il décrit la production
réellement déployée, sans supposer une copie à jour du projet dbt sur le poste. Il
confronte en plus chaque modèle à `INFORMATION_SCHEMA` et marque non interrogeable
ce qui n'existe pas dans l'entrepôt.

```bash
python mcp_server/scripts/build_context_from_warehouse.py
```

**Depuis un manifest dbt local.** Utile si l'on veut embarquer le SQL des modèles,
qu'Elementary ne publie pas. À n'utiliser que depuis une copie à jour du projet de
production, sinon le contexte décrit des tables qui n'existent plus.

```bash
dbt compile --target prod          # produit target/manifest.json
python mcp_server/scripts/build_dbt_context.py
```

Dans les deux cas, valider avant de diffuser, puis committer :

```bash
python mcp_server/scripts/validate_kpis.py   # dry run de chaque KPI, gratuit
git add mcp_server/src/ikks_bq_mcp/data/dbt_context.json && git commit
```

Une fois le serveur déployé, le tool `context_validate` mesure à tout moment
l'écart entre le contexte embarqué et l'entrepôt : c'est le signal qu'il est temps
de régénérer.

---

## Installation — collaborateur

### 1. Prérequis

[Claude Desktop](https://claude.ai/download) et `uv` :

```bash
brew install uv          # ou : curl -LsSf https://astral.sh/uv/install.sh | sh
```

### 2. Déclarer le serveur dans Claude Desktop

Éditer `~/Library/Application Support/Claude/claude_desktop_config.json`
(macOS) ou `%APPDATA%\Claude\claude_desktop_config.json` (Windows) :

```json
{
  "mcpServers": {
    "ikks-bigquery": {
      "command": "uvx",
      "args": [
        "--from",
        "git+https://github.com/data-hanalytics-io/ikks-data-lab.git@main#subdirectory=mcp_server",
        "ikks-bq-mcp"
      ],
      "env": {
        "IKKS_BQ_OAUTH_CLIENT_ID": "<client_id fourni par l'équipe data>",
        "IKKS_BQ_OAUTH_CLIENT_SECRET": "<client_secret fourni par l'équipe data>",
        "IKKS_BQ_ALLOWED_DATASET_PREFIXES": "mart_gold_"
      }
    }
  }
}
```

Cette méthode suppose un accès en lecture au dépôt GitHub. Sans accès Git,
l'équipe data distribue un wheel (`uv build` dans `mcp_server/`) à installer avec
`uv tool install ikks_bq_mcp-0.1.0-py3-none-any.whl`, puis `"command":
"ikks-bq-mcp"` et `"args": []`.

### 3. Redémarrer Claude Desktop et s'authentifier

Dans une conversation, demander « connecte-toi à BigQuery » : Claude appelle
`auth_login`, le navigateur s'ouvre, vous validez avec votre compte Google IKKS.
Le jeton est mis en cache dans `~/.ikks-bq-mcp/token.json` (permissions 600) et
rafraîchi automatiquement ensuite.

Vérifier l'installation hors de Claude :

```bash
uvx --from git+https://github.com/data-hanalytics-io/ikks-data-lab.git@main#subdirectory=mcp_server \
  ikks-bq-mcp --check
```

---

## Configuration

Toutes les variables sont optionnelles sauf le client OAuth, et se règlent dans
le bloc `env` de la configuration Claude Desktop.

| Variable | Défaut | Rôle |
|---|---|---|
| `IKKS_BQ_OAUTH_CLIENT_ID` | — | Client OAuth (obligatoire en mode `oauth`) |
| `IKKS_BQ_OAUTH_CLIENT_SECRET` | — | Secret du client OAuth |
| `IKKS_BQ_OAUTH_CLIENT_FILE` | — | Alternative : fichier JSON téléchargé depuis GCP |
| `IKKS_BQ_AUTH_MODE` | `oauth` | `oauth` (navigateur) ou `adc` (`gcloud auth application-default login`) |
| `IKKS_BQ_PROJECT` | `ikks-data-lab` | Projet GCP facturé et interrogé |
| `IKKS_BQ_LOCATION` | `EU` | Région des datasets |
| `IKKS_BQ_MAX_BYTES_BILLED` | `21474836480` (20 Gio) | Plafond de volume scanné par requête |
| `IKKS_BQ_MAX_ROWS` | `500` | Lignes retournées par défaut |
| `IKKS_BQ_MAX_ROWS_HARD_LIMIT` | `5000` | Plafond absolu de lignes |
| `IKKS_BQ_QUERY_TIMEOUT_SECONDS` | `120` | Délai d'exécution maximal |
| `IKKS_BQ_ALLOWED_DATASET_PREFIXES` | *(vide)* | Allowlist de datasets, ex. `mart_gold_,prod_silver_` |
| `IKKS_BQ_PRICE_PER_TIB_USD` | `6.25` | Tarif on-demand pour l'estimation de coût |
| `IKKS_BQ_ENABLE_DRIVE_SCOPE` | `false` | Nécessaire uniquement pour les tables externes Google Sheets |
| `IKKS_BQ_TOKEN_PATH` | `~/.ikks-bq-mcp/token.json` | Emplacement du jeton en cache |

---

## Modèle de sécurité

**Lecture seule, sur trois barrières indépendantes.**

1. Analyse syntaxique du SQL avec sqlglot avant tout envoi : une seule
   instruction, aucun `INSERT`, `UPDATE`, `DELETE`, `MERGE`, `CREATE`, `DROP`,
   `ALTER`, `GRANT`, ni SQL procédural (`DECLARE`, `BEGIN`, `CALL`, `EXPORT DATA`).
2. Contrôle du `statement_type` renvoyé par le dry-run BigQuery, qui vient du
   moteur lui-même et ne peut pas être contourné par une astuce de parsing.
3. L'IAM BigQuery de l'utilisateur, qui reste l'autorité finale : avec
   `roles/bigquery.dataViewer`, aucune écriture n'est possible même si les deux
   premières barrières tombaient.

**Maîtrise des coûts.** Chaque requête est estimée par un dry-run gratuit, puis
refusée si elle dépasse le plafond ; l'exécution porte en plus un
`maximum_bytes_billed` qui la fait échouer côté BigQuery. Les jobs sont labellisés
(`app=ikks-bq-mcp`, `mcp_user`, `mcp_tool`), ce qui permet de suivre l'usage et le
coût par personne dans `INFORMATION_SCHEMA.JOBS`.

**Données personnelles.** Les colonnes d'identité de `dim_customers` sont hachées
en amont (`email_hash`, `nom_hash`, `tel_mobile_hash`) : le serveur n'expose
aucune donnée personnelle en clair, et le test dbt `pii_columns_are_hashed` le
garantit en continu.

**Jeton local.** Stocké en 0600 dans un répertoire 0700 du profil utilisateur.
`auth_logout` le supprime ; une révocation côté Google (Compte → Sécurité → Accès
tiers) invalide immédiatement l'accès.

---

## Skills Claude

Le dossier `skills/` contient les méthodologies d'analyse versionnées avec le
projet. Elles complètent les tools : le serveur fournit les données et les
définitions, les skills fournissent la démarche.

| Skill | Usage |
|---|---|
| `ikks-analyse-bigquery` | Démarche d'analyse : choix des tables, coûts, restitution |
| `ikks-kpi` | Comment calculer et communiquer un KPI sans le redéfinir |
| `ikks-segmentation-client` | RFM, VIP, churn, CLTV : quel outil pour quelle question |

Installation dans Claude Desktop : Réglages → Capacités → Skills, puis importer
les archives produites par :

```bash
python mcp_server/scripts/package_skills.py
```

Le même contenu est aussi accessible sans installation via les prompts MCP du
serveur, pour les collaborateurs qui ne veulent rien configurer de plus.

---

## Développement

```bash
cd mcp_server
uv venv && uv pip install -e ".[dev]"

# Vérification rapide du contexte embarqué
.venv/bin/ikks-bq-mcp --check

# Tests unitaires (n'appellent pas BigQuery)
.venv/bin/python -m pytest

# Parcours de bout en bout via le vrai transport stdio, comme Claude Desktop
.venv/bin/python scripts/smoke_test.py
IKKS_BQ_AUTH_MODE=adc .venv/bin/python scripts/smoke_test.py --with-bigquery

# Validation du catalogue de KPI contre BigQuery (dry run, aucun octet facturé)
IKKS_BQ_AUTH_MODE=adc .venv/bin/python scripts/validate_kpis.py

# Inspecteur MCP officiel, pratique pour tester les tools à la main
npx @modelcontextprotocol/inspector .venv/bin/ikks-bq-mcp
```

En développement, `IKKS_BQ_AUTH_MODE=adc` évite de créer un client OAuth et
réutilise `gcloud auth application-default login`.

Le workflow `.github/workflows/ci_mcp_server.yml` rejoue le lint, les tests, la
construction du wheel et la vérification que le contexte métier y est bien
embarqué. Les tests les plus utiles sont ceux qui comparent le catalogue de KPI au
catalogue dbt : si un modèle est renommé sans mettre à jour `kpis.yml`, la CI
échoue avant que la définition devienne fausse pour les collaborateurs.

La CI n'a pas accès à BigQuery : elle valide la cohérence interne du contexte, pas
sa correspondance avec l'entrepôt. Cette vérification-là est
`scripts/validate_kpis.py` et le tool `context_validate`, à lancer avant chaque
diffusion d'une nouvelle version aux collaborateurs.

---

## Dépannage

| Symptôme | Cause et remède |
|---|---|
| « Aucune session Google active » | Lancer `auth_login`. |
| « Votre session Google a expiré » | Jeton révoqué : relancer `auth_login`. |
| « Accès refusé par BigQuery » | Droits IAM manquants : demander `bigquery.jobUser` + `bigquery.dataViewer`. |
| « Requête refusée : elle scannerait N Gio » | Filtrer sur `sale_date` / `event_date`, ou viser une table `agg_*`. |
| « Client OAuth non configuré » | `IKKS_BQ_OAUTH_CLIENT_ID` / `_SECRET` absents de la config Claude Desktop. |
| Le serveur n'apparaît pas dans Claude | Vérifier le JSON de configuration, puis les logs : `~/Library/Logs/Claude/mcp-server-ikks-bigquery.log`. |
| Contexte dbt périmé | Diagnostiquer avec `context_validate`, régénérer avec `build_context_from_warehouse.py`, redéployer. |
| Table documentée introuvable | `bq_find_table` donne sa localisation réelle ; le catalogue a probablement pris du retard. |
| Un KPI renvoie zéro | Vérifier avec `dbt_get_model` que la table n'est pas vide, puis `data_freshness`. |
