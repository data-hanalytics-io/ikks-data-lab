<!--
Merci de remplir ce template - il sera utilisé en revue et en post-mortem.
-->

## Contexte

<!-- Quel est le besoin business / la dette technique adressée ? -->

## Description du changement

<!-- Que change ce PR ? Sources / Staging / Marts / CI / Macros ? -->

## Checklist

- [ ] Le modèle est documenté (description + chaque colonne)
- [ ] Les tests (unique / not_null / relationships / accepted_values) sont en place
- [ ] La PII éventuelle est hashée en staging (SHA-256) et marquée `meta.contains_pii: true`
- [ ] `dbt parse` et `dbt build` passent en local sur `target=dev`
- [ ] `dbt-osmosis yaml refactor --check` passe (couverture docs 100%)
- [ ] `sqlfluff lint` passe sur les fichiers modifiés
- [ ] Lineage colonne vérifié (dbt-colibri ou dbt docs)
- [ ] Tests Elementary sur volume / freshness ajoutés si le modèle est tier-1
- [ ] Owners / Slack channel renseignés dans `meta:`

## Lien Linear / ticket

`PROJ-XXX`

## Notes pour la review

<!-- Décisions d'architecture, alternatives évaluées, points d'attention -->
