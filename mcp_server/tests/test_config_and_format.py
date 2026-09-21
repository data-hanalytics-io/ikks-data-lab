"""Tests de la configuration (garde-fous) et du formatage des réponses."""

from __future__ import annotations

import pytest

from ikks_bq_mcp.config import GIB, Settings, load_settings
from ikks_bq_mcp.formatting import bytes_human, cost_line, markdown_table


def test_valeurs_par_defaut(monkeypatch: pytest.MonkeyPatch) -> None:
    for cle in list(vars()) + [
        "IKKS_BQ_PROJECT",
        "IKKS_BQ_MAX_BYTES_BILLED",
        "IKKS_BQ_AUTH_MODE",
        "IKKS_BQ_ALLOWED_DATASET_PREFIXES",
    ]:
        monkeypatch.delenv(cle, raising=False)

    settings = load_settings()
    assert settings.project == "ikks-data-lab"
    assert settings.location == "EU"
    assert settings.auth_mode == "oauth"
    assert settings.max_bytes_billed == 20 * GIB


def test_surcharge_par_variables_d_environnement(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("IKKS_BQ_PROJECT", "autre-projet")
    monkeypatch.setenv("IKKS_BQ_MAX_BYTES_BILLED", str(5 * GIB))
    monkeypatch.setenv("IKKS_BQ_ALLOWED_DATASET_PREFIXES", "mart_gold_, prod_silver_")
    settings = load_settings()
    assert settings.project == "autre-projet"
    assert settings.max_bytes_billed == 5 * GIB
    assert settings.allowed_dataset_prefixes == ("mart_gold_", "prod_silver_")


def test_mode_d_authentification_invalide_refuse(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("IKKS_BQ_AUTH_MODE", "keyfile")
    with pytest.raises(ValueError, match="AUTH_MODE"):
        load_settings()


def test_max_rows_plafonne_par_la_limite_dure(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("IKKS_BQ_MAX_ROWS", "100000")
    monkeypatch.setenv("IKKS_BQ_MAX_ROWS_HARD_LIMIT", "2000")
    assert load_settings().max_rows == 2000


def test_allowlist_de_datasets() -> None:
    ouvert = Settings()
    assert ouvert.dataset_allowed("n_importe_quoi")

    restreint = Settings(allowed_dataset_prefixes=("mart_gold_",))
    assert restreint.dataset_allowed("mart_gold_retail")
    assert not restreint.dataset_allowed("prod_silver_staging")
    assert not restreint.dataset_allowed("dev_hamis_gold_retail")


def test_estimation_de_cout() -> None:
    settings = Settings(price_per_tib_usd=6.25)
    assert settings.estimated_cost_usd(1024**4) == pytest.approx(6.25)
    assert settings.estimated_cost_usd(0) == 0


def test_scopes_drive_optionnels() -> None:
    assert not any("drive" in scope for scope in Settings().scopes)
    assert any("drive" in scope for scope in Settings(enable_drive_scope=True).scopes)


def test_tableau_markdown_echappe_les_pipes() -> None:
    rendu = markdown_table(["a"], [["x|y"]])
    assert "x\\|y" in rendu


def test_tableau_markdown_sans_lignes() -> None:
    assert "aucune ligne" in markdown_table(["a"], [])


@pytest.mark.parametrize(
    ("valeur", "attendu"),
    [
        # Cas réels vus en production : NUMERIC converti en flottant.
        (1829500.2599999998, "1829500.26"),
        (1514557.1299999997, "1514557.13"),
        (160.934224137931, "160.934224"),
        (0.19955912345, "0.199559"),
        (4535876.0, "4535876"),
        (0.0, "0"),
        (-12.5, "-12.5"),
        (1e-7, "0"),
    ],
)
def test_nombres_arrondis_a_une_precision_lisible(valeur: float, attendu: str) -> None:
    assert markdown_table(["v"], [[valeur]]).endswith(f"| {attendu} |")


def test_booleens_rendus_en_francais() -> None:
    rendu = markdown_table(["actif"], [[True], [False]])
    assert "| vrai |" in rendu
    assert "| faux |" in rendu


def test_valeurs_nulles_rendues_vides() -> None:
    assert markdown_table(["a"], [[None]]).endswith("|  |")


def test_volumes_lisibles() -> None:
    assert bytes_human(512) == "512 o"
    assert bytes_human(2 * 1024**2) == "2.00 Mio"
    assert bytes_human(3 * 1024**3) == "3.00 Gio"


def test_ligne_de_cout_mentionne_le_plafond() -> None:
    ligne = cost_line(1024**3, Settings())
    assert "1.00 Gio" in ligne
    assert "plafond 20.00 Gio" in ligne
