---
name: ikks-kpi
description: >-
  Comment calculer et communiquer un KPI IKKS sans le redéfinir. À utiliser dès
  qu'une question mentionne un indicateur (chiffre d'affaires, panier moyen,
  nombre de tickets, taux de retour, taux de remise, marge, churn, CLTV,
  rétention, opt-in, CA eshop, panier moyen web, taux de conversion, tunnel,
  ROAS, coût d'acquisition, stock valorisé, sell-through, rupture, ship from
  store, délai d'expédition) ou demande de comparer, expliquer ou reproduire un
  chiffre vu dans un dashboard.
---

# Calculer un KPI IKKS

Le catalogue de KPI du serveur MCP est la définition canonique partagée par toute
l'entreprise. Son intérêt est justement qu'il tranche : si deux personnes
obtiennent deux chiffres de CA différents, c'est que l'une des deux n'a pas suivi
la définition.

## Démarche

1. `kpi_list` pour repérer l'indicateur, `kpi_get` pour sa définition complète :
   formule, table de référence, colonne de partition, pièges connus.
2. Si le périmètre demandé correspond au SQL de référence, utiliser `kpi_run` :
   le calcul est exécuté tel quel, sans risque d'erreur de formule.
3. Si le périmètre diffère (autre période, autre segment, autre maille), partir du
   SQL retourné par `kpi_get` et l'adapter **sans toucher à la formule**, puis
   passer par `bq_query`.
4. Lire `kpi_conventions` au moins une fois par conversation qui produit des
   chiffres : c'est là que sont les règles TTC/HT, net des retours, devise, grain.

Ne jamais inventer une définition parce qu'elle « semble évidente ». Si un KPI
demandé n'est pas au catalogue, le dire explicitement, proposer un calcul, le
qualifier de non canonique, et suggérer de l'ajouter au catalogue.

## Les erreurs qui reviennent le plus souvent

**Moyenne de moyennes.** Le panier moyen est le CA divisé par le nombre de
tickets sur la même période, jamais une moyenne de valeurs déjà agrégées. La même
règle vaut pour les taux : sommer numérateur et dénominateur séparément, puis
diviser.

**Confondre deux colonnes homonymes.** `avg_basket_value_eur` existe dans
plusieurs marts CRM et désigne un panier moyen *par client sur sa vie entière*, ce
qui n'est pas le panier moyen par ticket. En cas de doute, `dbt_find_column`
montre tous les modèles qui portent la colonne, avec leur description.

**Oublier que les mesures sont nettes.** Les colonnes `net_*` incluent déjà les
retours et les remises. Retrancher `discount_incl_tax_eur` du CA net revient à
compter la remise deux fois.

**Mélanger les périmètres.** Le CA de `fct_sales` couvre toutes les ventes
magasin, identifiées ou non. Le CA des marts CRM ne couvre que les clients
identifiés. Le CA eshop est un troisième périmètre, et le CA GA4 un proxy attribué
en last click. Ces écarts sont structurels : les expliquer, jamais les corriger en
silence, et ne jamais additionner deux périmètres pour produire un « CA total ».

**Traiter un snapshot comme un flux.** Les KPI de stock (`stock_valorise`,
`stock_disponible`) sont des photographies à une date. Les cumuler sur plusieurs
dates additionne le même stock plusieurs fois. Afficher la date du snapshot à côté
du chiffre.

**Confondre dépense media et rentabilité.** Le ROAS rapporte un CA GA4 attribué à
une dépense facturée par les régies : c'est un indicateur de pilotage, pas une
mesure comptable. Et sans le filtre `has_media_spend`, les canaux gratuits
produisent un ROAS infini.

**Comparer des scores relatifs dans le temps.** Les scores RFM et les paliers VIP
sont des quintiles et des percentiles recalculés à chaque build : ils ne sont pas
comparables en absolu d'un rafraîchissement à l'autre. Le nombre de VIP est
mécaniquement stable ; ce qui bouge, c'est leur contribution au CA.

**Prendre la fenêtre de churn pour une règle universelle.** Un client est churné
après 180 jours sans achat (`churn_window_days`). C'est un paramètre projet : si
une analyse utilise une autre fenêtre, le dire explicitement.

## Contrôler avant de diffuser

Le modèle `dq_kpi_reconciliation` recalcule chaque KPI canonique depuis chaque
mart qui l'expose et signale les écarts au-delà de 0,5 %. Exécuter le KPI
`coherence_kpi` avant de communiquer un chiffre : un écart ouvert sur la période
analysée rend le chiffre suspect, et il vaut mieux le signaler que de le diffuser.

Vérifier aussi `data_freshness` : une table gold qui n'a pas bougé depuis plus de
24 heures indique un échec du build dbt quotidien, donc des chiffres incomplets.

Un total à zéro mérite toujours une vérification : la table peut être vide parce
que sa source n'est pas encore alimentée. `dbt_get_model` signale ce cas. Répondre
« zéro » sur une table vide, c'est présenter une panne comme un résultat.
