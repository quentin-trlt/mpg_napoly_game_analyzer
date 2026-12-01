import dataclasses

import numpy as np
import pandas as pd
import pytest

from mpg.analysis import run
from mpg.coach import optimizer as op
from mpg.coach import projection as pr
from mpg.coach.bonus_plan import assign, team_stock
from mpg.coach.recommend import naive_lineup, next_match, recommend
from mpg.coach.rules import BENCH_SIZE, FORMATIONS, slots_of
from mpg.forecast.bonus import MIROIR
from mpg.premier_league import LOCAL_TZ, mpg_gw_date, pl_gw_for


@pytest.fixture(scope="module")
def analysis():
    return run(n_sim=50)


@pytest.fixture(scope="module")
def rec(analysis):
    team = int(analysis.standings.iloc[0]["team_id"])
    return recommend(analysis, team, n_draws=600, seed=3, future_draws=300)


def test_pl_gameweek_mapping_follows_dates(analysis):
    league = analysis.league
    mapping = [pl_gw_for(league, g) for g in range(1, league.n_gw + 1)]
    assert mapping == sorted(mapping) and len(set(mapping)) == len(mapping)
    for g, pl in zip(range(1, league.n_gw + 1), mapping):
        first = league.club_results.loc[league.club_results["pl_gw"] == pl, "date"].min()
        gap = abs(first.tz_convert(LOCAL_TZ).tz_localize(None).normalize() - mpg_gw_date(league, g))
        assert gap <= pd.Timedelta(days=3)


def test_note_model_parameters_are_plausible(analysis):
    m = pr.fit_note_model(analysis)
    assert 0.3 < m.sigma_player < 1.5 and 0 <= m.sigma_club < 1.0
    assert 0.5 < m.goal_bump < 2.5
    assert m.beta_against["G"] < 0 and m.beta_for["A"] > 0


def test_forecast_calibration_is_a_bounded_slope(analysis):
    results = analysis.league.club_results
    assert 0 < pr.forecast_calibration(results) <= 1
    assert pr.forecast_calibration(results.assign(statut="a_venir")) == 0.0
    flat = results.assign(home_score=pd.array([1] * len(results), dtype="Int64"), away_score=1)
    assert pr.forecast_calibration(flat) == pytest.approx(0.0, abs=1e-9)


def test_opponent_adjustment_is_scaled(analysis):
    league = analysis.league
    model = pr.fit_note_model(analysis)
    strength = pr.fit_club_strength(league.club_results)
    pl_gw = pl_gw_for(league, league.last_gw + 1)
    full = pr.project_players(analysis, [0, 1], pl_gw, dataclasses.replace(model, adj_scale=1.0), strength)
    scaled = pr.project_players(analysis, [0, 1], pl_gw, model, strength)
    assert np.abs(full["ajustement_adversaire"]).max() > 0
    assert np.allclose(scaled["ajustement_adversaire"], model.adj_scale * full["ajustement_adversaire"])


def test_draws_are_consistent(analysis):
    league = analysis.league
    model = pr.fit_note_model(analysis)
    strength = pr.fit_club_strength(league.club_results)
    proj = pr.project_players(analysis, [0, 1], pl_gw_for(league, league.last_gw + 1), model, strength)
    d = pr.sample_draws(proj, model, n_draws=500, seed=1)
    assert d.note.shape == (len(proj), 500)
    assert np.all(np.mod(d.note * 2, 1) == 0)
    assert not (d.goals[~d.plays]).any() and not (d.goals[d.line == "G"]).any()
    injured = proj.index[proj["p_joue"] == 0]
    assert not d.plays[injured].any()


def _model() -> pr.NoteModel:
    return pr.NoteModel(
        sigma_player=0.7,
        sigma_club=0.6,
        goal_bump=1.5,
        own_goal_rate=0.0,
        beta_for={},
        beta_against={},
        goals_mean=1.3,
        k_shrink=1.0,
    )


def _titulaires(sigma: float | None) -> pd.DataFrame:
    n = 8
    proj = pd.DataFrame(
        {
            "player_key": [f"p{i}" for i in range(n)],
            "club": [f"c{i}" for i in range(n)],
            "poste_groupe": ["G", "D", "M", "A"] * 2,
            "p_joue": 1.0,
            "lambda_buts": [0.0, 0.05, 0.2, 0.4] * 2,
            "note_titulaire_attendue": 6.0,
            "note_sd_mean": 0.0,
            "p_titulaire": 1.0,
        }
    )
    if sigma is not None:
        proj["sigma_titulaire"] = sigma
    return proj


def test_starter_noise_matches_sigma_titulaire():
    model = _model()
    d = pr.sample_draws(_titulaires(1.1), model, n_draws=40000, seed=2)
    assert d.note.std(axis=1) == pytest.approx(1.1, abs=0.06)


def test_starter_noise_falls_back_without_sigma_titulaire():
    model = _model()
    d = pr.sample_draws(_titulaires(None), model, n_draws=40000, seed=2)
    assert d.note[0].std() == pytest.approx(np.hypot(model.sigma_player, model.sigma_club), abs=0.06)


def test_optimised_lineup_is_valid_and_beats_naive(rec):
    best = rec.lineups[0]
    best.validate(rec.draws.line)
    mine = set(rec.proj.index[rec.proj["team_id"] == rec.team_id])
    assert set(best.starters) | set(best.bench) <= mine
    assert len(best.bench) <= BENCH_SIZE
    assert rec.ev_holdout(best) >= rec.ev_holdout(naive_lineup(rec)) - 0.02
    assert best.formation in FORMATIONS
    assert [rec.draws.line[r] for r in best.starters] == list(slots_of(best.formation))


def test_recommendation_is_reproducible(analysis, rec):
    again = recommend(analysis, rec.team_id, n_draws=600, seed=3, with_plan=False)
    assert again.lineups[0] == rec.lineups[0]


def test_opponent_modes(analysis, rec):
    theirs = set(rec.proj.index[rec.proj["team_id"] == rec.opp_id])
    assert rec.typical_opponent and not rec.opponent.tactics
    optimal = recommend(analysis, rec.team_id, n_draws=600, seed=3, with_plan=False, typical_opponent=False)
    for lu, r in ((rec.opponent, rec), (optimal.opponent, optimal)):
        assert set(lu.starters) <= theirs
        assert [r.draws.line[x] for x in lu.starters] == list(slots_of(lu.formation))


def test_typical_opponent_with_bonus(analysis, rec):
    if not rec.opp_probs:
        pytest.skip("l'adversaire n'a plus de bonus")
    key = next(iter(rec.opp_probs))
    hit = recommend(analysis, rec.team_id, n_draws=600, seed=3, with_plan=False, opponent_bonus=key)
    assert hit.opponent_bonus == key and hit.opponent.bonus == key and hit.opp_probs == {key: 1.0}
    assert hit.opponent.starters == rec.opponent.starters
    s = hit.summary(hit.best)
    assert np.isclose(s["e_pts_bonus_adverses"], s["e_pts"])


def test_opponent_mirror_deters_my_bonus(analysis, rec):
    hit = recommend(analysis, rec.team_id, n_draws=600, seed=3, with_plan=False, opponent_bonus=MIROIR)
    assert hit.opponent.bonus == MIROIR
    assert hit.bonus in (None, MIROIR)


def test_choice_cost_against_plan(rec):
    assert np.isclose(rec.choice_cost(rec.bonus), 0)
    for key in [None, *rec.gains_now["bonus"]]:
        assert rec.choice_cost(key) <= 1e-9
    assert rec.with_bonus(None) == rec.lineups[0]


def test_optimal_views_are_mirrored(analysis, rec):
    kw = dict(n_draws=600, seed=3, with_plan=False, typical_opponent=False)
    mine = recommend(analysis, rec.team_id, **kw)
    theirs = recommend(analysis, mine.opp_id, **kw)
    assert theirs.opp_id == mine.team_id
    assert list(theirs.proj["player_key"]) == list(mine.proj["player_key"])
    a = mine.summary(mine.best, theirs.best)
    b = theirs.summary(theirs.best, mine.best)
    assert np.allclose([a["p_v"], a["p_n"], a["p_d"]], [b["p_d"], b["p_n"], b["p_v"]])


def test_summary_probabilities(rec):
    s = rec.summary(rec.best)
    assert np.isclose(s["p_v"] + s["p_n"] + s["p_d"], 1)
    assert 0 <= s["e_pts"] <= 3 and s["se"] > 0


def test_plan_respects_stock(rec):
    used = rec.plan["bonus"].dropna().value_counts()
    for key, n in used.items():
        assert n <= rec.stock[key]
    assert rec.plan["gw"].is_unique and rec.plan["gw"].min() == rec.gw


def test_assign_picks_best_matches_within_stock():
    gains = pd.DataFrame(
        [
            {"gw": 6, "bonus": "zahia", "gain": 0.1},
            {"gw": 7, "bonus": "zahia", "gain": 0.3},
            {"gw": 8, "bonus": "zahia", "gain": 0.2},
            {"gw": 6, "bonus": "suarez", "gain": 0.25},
            {"gw": 7, "bonus": "suarez", "gain": 0.28},
            {"gw": 8, "bonus": "suarez", "gain": -0.1},
        ]
    )
    plan = assign(gains, {"zahia": 1, "suarez": 1}).set_index("gw")["bonus"]
    assert plan.to_dict() == {6: "suarez", 7: "zahia", 8: None}
    plan = assign(gains, {"zahia": 2}).set_index("gw")["bonus"]
    assert plan.to_dict() == {6: None, 7: "zahia", 8: "zahia"}


def test_opponent_bonus_probabilities(analysis):
    team = int(analysis.standings.iloc[-1]["team_id"])
    probs = op.opponent_bonus_probs(analysis.bonus_remaining, team, matches_left=13)
    assert 0 < sum(probs.values()) <= 1 and MIROIR not in probs
    assert op.opponent_bonus_probs(analysis.bonus_remaining, team, matches_left=0) == {}


def test_team_stock_and_next_match(analysis):
    stock, names = team_stock(analysis.bonus_remaining, 0)
    assert all(q > 0 for q in stock.values()) and set(stock) <= set(names)
    gw, opp, _ = next_match(analysis, 0)
    assert gw == analysis.league.last_gw + 1 and opp != 0
