---
name: Data quality incident
about: Signaler une anomalie de qualité ou de fraîcheur de données
title: "[DQ] "
labels: ["data-quality", "needs-triage"]
assignees: []
---

## Modèle concerné

- Modèle dbt : `ref('...')`
- Couche : bronze / silver / gold
- Domaine : retail / crm / marketing / ...

## Description de l'anomalie

<!-- Quelle est l'erreur observée ? Test dbt ? Alerte Elementary ? Métrique métier ? -->

## Reproduction

```sql
-- Requête de reproduction sur prod
```

## Impact

- Consommateurs aval : dashboards / API / activation
- Sévérité : P0 / P1 / P2

## Hypothèses

<!-- Source en retard ? Schema change ? Bug de modélisation ? -->
