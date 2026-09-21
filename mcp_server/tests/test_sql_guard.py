"""Le garde-fou lecture seule est la barrière la plus critique : il est testé exhaustivement."""

from __future__ import annotations

import pytest

from ikks_bq_mcp.sql_guard import (
    SqlNotAllowed,
    apply_row_limit,
    referenced_datasets,
    validate_read_only,
)

TABLE = "`ikks-data-lab.mart_gold_retail.fct_sales`"

AUTORISE = [
    f"select 1 from {TABLE}",
    f"select * from {TABLE} where sale_date = current_date()",
    f"with base as (select * from {TABLE}) select count(*) from base",
    f"select sum(net_amount_incl_tax_eur) from {TABLE} union all select 0",
    f"select (select max(sale_date) from {TABLE}) as derniere_vente",
    f"select * from {TABLE} qualify row_number() over (order by sale_date) = 1",
    f"select 1 from {TABLE};",  # point-virgule final toléré
]

INTERDIT = [
    f"delete from {TABLE} where true",
    f"insert into {TABLE} (sales_key) values ('x')",
    f"update {TABLE} set net_quantity = 0 where true",
    f"merge {TABLE} t using {TABLE} s on t.sales_key = s.sales_key when matched then delete",
    "create table foo.bar as select 1",
    "create or replace view foo.bar as select 1",
    "drop table foo.bar",
    "alter table foo.bar add column x int64",
    "truncate table foo.bar",
    "grant `roles/bigquery.dataViewer` on schema foo to 'user:a@b.com'",
    "declare x int64 default 1",
    "begin select 1; end",
    "call my_dataset.my_procedure()",
    f"export data options(uri='gs://x/*.csv') as select 1 from {TABLE}",
    f"create procedure p() begin select 1 from {TABLE}; end",
    f"select 1; delete from {TABLE} where true",  # injection par multi-instructions
    "",
    "   ",
]


@pytest.mark.parametrize("sql", AUTORISE)
def test_requetes_de_lecture_acceptees(sql: str) -> None:
    assert validate_read_only(sql)


@pytest.mark.parametrize("sql", INTERDIT)
def test_requetes_non_lecture_refusees(sql: str) -> None:
    with pytest.raises(SqlNotAllowed):
        validate_read_only(sql)


def test_le_message_de_refus_est_actionnable() -> None:
    with pytest.raises(SqlNotAllowed) as erreur:
        validate_read_only(f"delete from {TABLE} where true")
    message = str(erreur.value)
    assert "DELETE" in message
    assert "SELECT" in message


def test_ecriture_imbriquee_dans_une_sous_requete_refusee() -> None:
    # Une écriture dissimulée ne doit pas passer au prétexte que la racine est un SELECT.
    with pytest.raises(SqlNotAllowed):
        validate_read_only(
            f"select * from (select 1 from {TABLE}) where exists "
            "(create table x as select 1)"
        )


def test_datasets_references_extraits() -> None:
    sql = (
        "select * from `ikks-data-lab.mart_gold_retail.fct_sales` a "
        "join `ikks-data-lab.mart_gold_core.dim_stores` b using (store_key) "
        "join mart_gold_crm.agg_customer_rfm c using (customer_key)"
    )
    datasets = referenced_datasets(sql, default_project="ikks-data-lab")
    assert datasets == {
        "ikks-data-lab.mart_gold_retail",
        "ikks-data-lab.mart_gold_core",
        "ikks-data-lab.mart_gold_crm",
    }


def test_limite_ajoutee_si_absente() -> None:
    assert "LIMIT 10" in apply_row_limit(f"select * from {TABLE}", 10)


def test_limite_existante_preservee() -> None:
    sql = f"select * from {TABLE} limit 3"
    assert apply_row_limit(sql, 10) == sql
