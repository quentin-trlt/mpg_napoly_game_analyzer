import math

import pytest

from mpg.analysis import Analysis, key_figures, run, team_card
from mpg.forecast.evaluation import season_dirs

SEASONS = list(season_dirs())
CURRENT = "en cours"
FINISHED = "2025-2026_SRMEG7VW"
MISSING_IN_PAST = ("valeur_actuelle", "valeur_effectif", "ratio_valeur_prix")
MISSING_PL_STATS = ("note_reelle_mediane", "disponibilite", "indisponibles", "ga_saison")


@pytest.fixture(scope="module")
def analyses() -> dict[str, Analysis]:
    return {name: run(path, n_sim=20) for name, path in season_dirs().items()}


def _is_nan(value: object) -> bool:
    return isinstance(value, float) and math.isnan(value)


@pytest.mark.parametrize("season", SEASONS)
def test_key_figures_never_fail(analyses, season):
    kf = key_figures(analyses[season])
    assert kf["buteur_mpg"]["joueurs"]
    assert kf["buteur_mpg"]["buts"] > 0
    assert kf["roi_rotaldos"]["equipes"]
    if season == CURRENT:
        assert kf["buteur_pl"]["joueurs"]
        assert kf["buteur_pl"]["buts"] > 0
    else:
        assert kf["buteur_pl"] is None


@pytest.mark.parametrize("season", SEASONS)
def test_meta_prix(analyses, season):
    assert analyses[season].meta["prix"] == ("cote" if season == CURRENT else "enchere")


@pytest.mark.parametrize("season", SEASONS)
def test_team_card_has_no_nan(analyses, season):
    a = analyses[season]
    for team_id in a.standings["team_id"]:
        card = team_card(a, int(team_id))
        assert not [k for k, v in card.items() if _is_nan(v)]
        if season == CURRENT:
            assert not [k for k, v in card.items() if v is None]
        else:
            for key in (*MISSING_IN_PAST, *MISSING_PL_STATS):
                assert card[key] is None, key


def test_team_card_incomplete_squad_hides_expected_rank(analyses):
    a = analyses[CURRENT]
    favourites = a.favourites.assign(effectif_incomplet=lambda d: d["team_id"] == 6)
    card = team_card(Analysis(**{**a.__dict__, "favourites": favourites}), 6)
    assert card["rang_attendu"] is None
    assert team_card(a, 6)["rang_attendu"] is not None


def test_finished_season_key_figures_unchanged(analyses):
    kf = key_figures(analyses[FINISHED])
    assert kf["leader"] == {"equipe": "ЦСКА", "coach": "stan#3ZZGV", "pts": 38, "ecart_2e": 0}
    assert kf["buteur_pl"] is None
    assert kf["buteur_mpg"] == {"joueurs": ["Erling Haaland"], "buts": 18}
    assert kf["roi_rotaldos"] == {"equipes": ["AS Ba"], "rotaldos": 51}


def test_finished_season_team_card_unchanged(analyses):
    card = team_card(analyses[FINISHED], 6)
    assert card["serie"] == "1D"
    for key, expected in {
        "rang": 1,
        "pts": 38,
        "budget_paye": 477.0,
        "part_top3": 0.39622641509433965,
        "note_mpg_moy": 5.1818181818181825,
        "rang_attendu": 7,
        "rang_mercato": 8,
    }.items():
        assert card[key] == pytest.approx(expected), key


def test_current_season_leader_heads_the_standings(analyses):
    a = analyses[CURRENT]
    first, second = a.standings.iloc[0], a.standings.iloc[1]
    leader = key_figures(a)["leader"]
    assert (leader["equipe"], leader["coach"], leader["pts"]) == (first["team_name"], first["coach"], first["pts"])
    assert leader["ecart_2e"] == first["pts"] - second["pts"] >= 0


def test_current_season_team_cards_are_consistent(analyses):
    a = analyses[CURRENT]
    for row in a.standings.itertuples():
        card = team_card(a, int(row.team_id))
        assert (card["rang"], card["pts"]) == (row.rang, row.pts)
        assert card["ratio_valeur_prix"] == pytest.approx(card["valeur_actuelle"] / card["budget_paye"])
        assert 0 <= card["part_top3"] <= 1 and 0 <= card["disponibilite"] <= 1
        assert 0 < card["note_reelle_mediane"] < 10 and 0 < card["note_mpg_moy"] < 10
        assert card["indisponibles"] >= 0 and card["ga_saison"] >= 0
        assert 1 <= card["rang_mercato"] <= len(a.standings)
