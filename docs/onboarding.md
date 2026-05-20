# Onboarding contributeur - ikks-data-lab

Bienvenue. Ce guide t'amène à ton premier `dbt build` en local en ~15 min.

## 1. Pré-requis

- Python 3.11+
- `gcloud` CLI (`brew install --cask google-cloud-sdk`)
- `bq` CLI (inclus avec `gcloud`)
- Accès au projet GCP `ikks-data-lab` avec au minimum les rôles :
  - `roles/bigquery.user` sur le projet
  - `roles/bigquery.dataEditor` sur **ton** dataset dev `dev_<user>_*`
  - `roles/bigquery.dataViewer` sur `raw` et `raw_crm`

## 2. Setup local

```bash
git clone git@github.com:ikks-org/ikks-data-lab.git
cd ikks-data-lab

python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

gcloud auth login
gcloud auth application-default login
gcloud config set project ikks-data-lab

mkdir -p ~/.dbt
cp profiles.example.yml ~/.dbt/profiles.yml

dbt deps
dbt debug --target dev
```

`dbt debug` doit afficher `All checks passed!`.

## 3. Convention de branchage

```
main                  <- protégée, merge via PR uniquement
└── feat/<scope>      <- ex: feat/retail-fct-returns
└── fix/<scope>
└── chore/<scope>
```

## 4. Workflow PR

1. Crée ta branche, écris ton/tes modèle(s) avec leurs `_models.yml`.
2. Lance localement :
   ```bash
   dbt build --select +my_model+ --target dev
   sqlfluff lint models/ tests/
   dbt-osmosis yaml refactor --target dev --check
   ```
3. Pousse, ouvre la PR -> la CI vérifiera :
   - lint SQL
   - parse + compile dbt
   - slim CI build sur le dataset éphémère `ci_pr_<PR>`
   - couverture docs colonne (osmosis)
   - règles `dbt_project_evaluator`
4. Reviewer approuve, tu merges via squash -> déclenche le déploiement
   prod (workflow `cd_prod.yml`).

## 5. Convention de commit (Conventional Commits)

```
feat(retail): add fct_returns mart
fix(crm): correct null handling in customer unification
chore(ci): bump dbt-bigquery to 1.9.2
docs(architecture): clarify dataset strategy
```

## 6. Checklist nouveau modèle

- [ ] Fichier SQL dans la bonne couche (`0_staging/`, `intermediate/`, `marts/<domain>/`)
- [ ] Préfixe respecté (`stg_`, `int_`, `dim_`, `fct_`)
- [ ] Description du modèle + de **toutes** ses colonnes
- [ ] Tests `unique` + `not_null` sur les PK
- [ ] Tests `relationships` sur les FK
- [ ] `accepted_values` sur les colonnes catégorielles
- [ ] `meta.owner` + `meta.contains_pii` renseignés
- [ ] Si PII : colonne hashée SHA-256, test `pii_columns_are_hashed`
- [ ] Tag de couche (`silver`/`gold`) + tag de domaine (`domain:retail`...)
- [ ] Incremental ? Stratégie + clé d'unicité + partitioning
- [ ] PR ouverte, CI verte
