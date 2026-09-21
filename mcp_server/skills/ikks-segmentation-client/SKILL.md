---
name: ikks-segmentation-client
description: >-
  Choisir et interpréter la bonne segmentation client IKKS (RFM, paliers VIP,
  ABC/Pareto, churn, CLTV, cohortes de rétention). À utiliser pour toute question
  de ciblage marketing, de fidélisation, de valeur client, de réactivation, ou
  quand il faut décider quelle segmentation répond à un besoin métier.
---

# Segmenter les clients IKKS

Cinq segmentations coexistent dans la couche gold, chacune répondant à une
question différente. Le premier réflexe est de choisir la bonne, pas d'en
recalculer une.

| Question métier | Modèle | Ce qu'il donne |
|---|---|---|
| Quel est le comportement d'achat du client ? | `agg_customer_rfm` | 11 segments (CHAMPIONS, LOYAL, AT_RISK, LOST…) depuis les scores R, F, M |
| Qui sont mes meilleurs clients en valeur ? | `agg_customer_vip` | Paliers VIP_PLATINUM / GOLD / SILVER / REGULAR par percentile de CA |
| Quels clients concentrent le CA ? | `agg_customer_abc` | Classes A / B / C selon le CA cumulé (logique Pareto) |
| Qui risque de partir, et qui est déjà parti ? | `agg_customer_churn` | Statut de churn, score et bucket de risque |
| Combien vaut un client dans le temps ? | `fct_customer_cltv` | CLTV historique, projetée et totale |
| La fidélisation s'améliore-t-elle ? | `agg_customer_retention_cohort` | Taux de rétention par cohorte mensuelle |

Toutes ces tables sont à la maille client (`customer_key`), sauf les cohortes
(maille cohorte × ancienneté). Elles se joignent directement entre elles et à
`dim_customers` pour les attributs, ou à `fct_customer_metrics` pour les mesures
de base.

Côté eshop, la segmentation vit ailleurs : `fct_sfcc_customers` est à la maille
`customer_id` SFCC, avec ses propres composantes RFM et son segment de fréquence.
C'est un référentiel client distinct du CRM magasin : ne pas joindre les deux sur
un identifiant supposé commun sans passer par `fct_crm__rcu`, qui porte la
réconciliation des identités.

## Comportement ou valeur : ne pas confondre

`rfm_segment` décrit un **comportement** : à quand remonte le dernier achat, à
quelle fréquence, pour quel montant. `vip_tier` décrit une **valeur** : la place du
client dans la distribution du CA. Un client peut être VIP_PLATINUM et AT_RISK en
même temps — c'est précisément la population la plus urgente à travailler.

Croiser les deux est souvent la bonne réponse à une question de ciblage :

- VIP_PLATINUM + AT_RISK : priorité absolue de rétention, fort enjeu de CA.
- CHAMPIONS + REGULAR : bons clients à faible panier, cible d'upsell.
- NEW avec un seul achat : cible d'activation vers le deuxième achat, le moment
  le plus déterminant de la vie d'un client.
- HIBERNATING ou LOST en classe ABC A : anciens gros clients, cible de
  réactivation à forte valeur potentielle.

## Interpréter sans se tromper

**Le score R se lit à l'envers de l'intuition.** `r_score = 5` signifie un achat
très récent, pas un client ancien.

**Les seuils VIP sont des percentiles.** Le top 5 % reste le top 5 % quelle que
soit la conjoncture : une variation du *nombre* de VIP ne dit rien. Ce qui compte
est leur part du CA. Par ailleurs `revenue_percentile_inv` vaut 0 pour le meilleur
client, le rang étant inversé.

**Le churn est une inactivité, pas une résiliation.** 180 jours sans achat
(`churn_window_days`). Un client churné peut revenir et sortir du statut au
prochain build. Les clients recrutés depuis moins de 180 jours n'ont pas eu le
temps de churner : les inclure dans un taux global le tire artificiellement vers
le bas.

**La CLTV projetée est un modèle déterministe**, fondé sur la fréquence, le panier
moyen et une durée de vie ajustée par le palier VIP. Elle est utilisable pour
prioriser des segments, pas pour promettre une valeur individuelle. Les clients
churnés conservent une projection : filtrer sur `is_churned = false` pour un
potentiel réellement actionnable.

**Pareto n'est pas automatique.** Les tables ABC exposent
`is_pareto_validated` : si la distribution ne suit pas une loi de Pareto, ne pas
parler de « règle 80/20 ». La colonne `pct_customers_to_80` donne la part réelle
de clients nécessaires pour atteindre 80 % du CA.

**Les cohortes ne se comparent qu'à ancienneté égale.** Une cohorte récente n'a
pas encore de recul sur les mois élevés, et le mois 0 vaut 100 % par construction.

## Périmètre commun à toutes ces tables

Elles ne couvrent que les **clients identifiés**. Les ventes anonymes de
`fct_sales` en sont absentes, donc le CA vu depuis ces tables est
structurellement inférieur au CA total. C'est normal : l'expliquer plutôt que de
chercher à réconcilier.

Les colonnes YTD (`revenue_ytd_eur`, `orders_ytd`) partent de
`analysis_start_date`, pas du 1er janvier courant. Vérifier sa valeur dans
`context_overview` avant d'interpréter un cumul.
