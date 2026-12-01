"""Page privée du coach : compo conseillée pour le prochain match MPG (lancée par `coach_app.py`, en local)."""

import json
from datetime import datetime
from html import escape
from pathlib import Path

import pandas as pd
import streamlit as st

import build_fpl
from app.components import callout, hero, kpi_row, prob_bar, section, table_height
from app.state import data_signature, get_analysis
from mpg import fpl
from mpg.analysis import Analysis
from mpg.coach.bonus_plan import team_stock
from mpg.coach.projection import OVERRIDE_LEVELS
from mpg.coach.recommend import Recommendation, naive_lineup, recommend
from mpg.coach.rules import Lineup, slots_of
from mpg.forecast.bonus import F424, MCDO, MIROIR, TONTON
from mpg.loader import DEFAULT_DATA_DIR
from mpg.playing_time import split_history

STATE_DIR = Path(__file__).resolve().parents[2] / ".coach"
SETTINGS = "settings.json"
OVERRIDES = "overrides.json"
FPL_OVERRIDES = "fpl_overrides.csv"
AUTO = "auto"
ADVISED = "conseille"
OPPONENT_CHOICES = {True: "Compo type", False: "Compo optimale"}
LINE_ORDER = ("A", "M", "D", "G")


def _read_json(name: str, default):
    try:
        return json.loads((STATE_DIR / name).read_text())
    except (FileNotFoundError, json.JSONDecodeError):
        return default


def _write_json(name: str, data) -> Path:
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    path = STATE_DIR / name
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2))
    return path


@st.cache_resource(show_spinner=False, max_entries=2)
def _load_fpl(signature: tuple) -> dict:
    league = get_analysis().league
    if league.fpl_players is None or league.fpl_history is None:
        return {"players": None, "history": {}, "mapping": None, "fetched_at": None}
    players = league.fpl_players
    fetched = pd.to_datetime(players["recupere_le"], utc=True, errors="coerce").max()
    return {
        "players": players,
        "history": split_history(league.fpl_history),
        "mapping": players,
        "fetched_at": None if pd.isna(fetched) else fetched.to_pydatetime(),
    }


@st.cache_resource(show_spinner="Optimisation de la compo et du plan de bonus…", max_entries=10)
def _recommend(
    signature: tuple, team_id: int, overrides: str, typical: bool, _fpl: dict, opp_bonus: str | None = None
) -> Recommendation:
    return recommend(
        get_analysis(),
        team_id,
        _fpl["players"],
        _fpl["history"],
        json.loads(overrides),
        typical_opponent=typical,
        opponent_bonus=opp_bonus,
    )


def _fmt(x: float, digits: int = 2) -> str:
    return f"{x:.{digits}f}"


def _tone(p: float) -> str:
    return "tone-good" if p >= 0.85 else "tone-warn" if p >= 0.5 else "tone-bad"


def _short(name: str) -> str:
    parts = name.split()
    return name if len(name) <= 16 or len(parts) == 1 else f"{parts[0][0]}. {' '.join(parts[1:])}"


def _card(rec: Recommendation, r: int, lu: Lineup) -> str:
    row = rec.proj.loc[r]
    badges = ""
    if r == lu.captain:
        badges += '<span class="badge">C</span>'
    if lu.bonus == MCDO and r == lu.mcdo_target:
        badges += '<span class="badge mcdo">+1</span>'
    vs = (
        f"{row['club']} · {row['adversaire_pl']}"
        if isinstance(row["adversaire_pl"], str)
        else f"{row['club']} · sans match"
    )
    return (
        f'<div class="pp {_tone(row["p_joue"])}" title="{escape(str(row["joueur"]))}">{badges}'
        f'<div class="nm">{escape(_short(str(row["joueur"])))}</div><div class="mt">{escape(vs)}</div>'
        f'<div class="nb"><span class="nt">{_fmt(row["note_attendue"], 1)}</span>'
        f'<span class="pj">{row["p_joue"]:.0%}</span></div></div>'
    )


def _pitch(rec: Recommendation, lu: Lineup) -> str:
    slots = slots_of(lu.formation)
    lines = []
    for line in LINE_ORDER:
        cards = "".join(_card(rec, r, lu) for r, s in zip(lu.starters, slots) if s == line)
        lines.append(f'<div class="line">{cards}</div>')
    return f'<div class="pitch">{"".join(lines)}</div>'


def _bench(rec: Recommendation, lu: Lineup) -> str:
    rows = []
    for i, r in enumerate(lu.bench, start=1):
        p = rec.proj.loc[r]
        line = p["poste_groupe"]
        rows.append(
            f'<div class="b"><span class="ix">{i}</span>'
            f'<span class="ln {line}">{line}</span>'
            f'<span>{escape(str(p["joueur"]))}<div class="sub">{escape(str(p["club"]))}</div></span>'
            f'<span class="v">{_fmt(p["note_attendue"], 1)}</span>'
            f'<span class="v {_tone(p["p_joue"])}">{p["p_joue"]:.0%}</span></div>'
        )
    return f'<div class="bench">{"".join(rows)}</div>'


def _tactics(rec: Recommendation, lu: Lineup) -> str:
    if not lu.tactics:
        return '<div class="tac">Aucun remplacement tactique ne rapporte de points sur ce match.</div>'
    items = [
        f'<div class="tac">Si <b>{escape(rec.name(t.out))}</b> a moins de <b>{_fmt(t.threshold, 1)}</b> '
        f"(ou ne joue pas), <b>{escape(rec.name(t.inp))}</b> entre.</div>"
        for t in lu.tactics
    ]
    return "".join(items)


def _changes(rec: Recommendation, lu: Lineup, ref: Lineup) -> str:
    out_ = [rec.name(r) for r in ref.starters if r not in lu.starters]
    in_ = [rec.name(r) for r in lu.starters if r not in ref.starters]
    if not out_ and not in_:
        return "même 11"
    return f"+ {', '.join(in_)} / − {', '.join(out_)}"


def _lineup_change(rec: Recommendation, lu: Lineup, ref: Lineup) -> str:
    formation = "" if lu.formation == ref.formation else f" ({ref.formation} → {lu.formation})"
    return escape(_changes(rec, lu, ref)) + formation


def _bonus_label(rec: Recommendation, key: str | None) -> str:
    return "Aucun" if key is None else rec.bonus_names.get(key, key)


def _team_selector(a: Analysis) -> int:
    names = a.league.team_names
    order = sorted(names, key=lambda t: names[t].lower())
    saved = _read_json(SETTINGS, {}).get("team_id")
    default = order.index(saved) if saved in order else 0
    team_id = st.selectbox("Mon équipe", options=order, index=default, format_func=lambda t: names[t])
    if team_id != saved:
        _write_json(SETTINGS, {**_read_json(SETTINGS, {}), "team_id": int(team_id)})
    return int(team_id)


def _player_editor(rec: Recommendation, team_id: int, overrides: dict[str, float], key: str) -> dict[str, float]:
    p = rec.proj[rec.proj["team_id"] == team_id]
    level_of = {v: k for k, v in OVERRIDE_LEVELS.items()}
    df = pd.DataFrame(
        {
            "player_key": p["player_key"],
            "Joueur": p["joueur"],
            "Poste": p["poste_groupe"],
            "Match PL": [
                f"{c} – {o}" if isinstance(o, str) else f"{c} (pas de match)"
                for c, o in zip(p["club"], p["adversaire_pl"])
            ],
            "P(joue) auto": p["p_joue_auto"],
            "Surcharge": [level_of.get(overrides.get(k), AUTO) for k in p["player_key"]],
            "P(joue)": p["p_joue"],
            "Note attendue": p["note_attendue"],
            "Buts attendus": p["lambda_buts"] * p["p_joue"],
            "Source": p["source"],
            "News FPL": p.get("news", pd.Series("", index=p.index)).fillna(""),
        }
    ).sort_values(["Poste", "Note attendue"], key=lambda s: s.map("GDMA".index) if s.name == "Poste" else -s)
    edited = st.data_editor(
        df,
        key=key,
        hide_index=True,
        width="stretch",
        height=table_height(len(df)),
        disabled=[c for c in df.columns if c != "Surcharge"],
        column_order=[c for c in df.columns if c != "player_key"],
        column_config={
            "Surcharge": st.column_config.SelectboxColumn(options=[AUTO, *OVERRIDE_LEVELS], required=True),
            "P(joue) auto": st.column_config.ProgressColumn(format="percent", min_value=0, max_value=1),
            "P(joue)": st.column_config.ProgressColumn(format="percent", min_value=0, max_value=1),
            "Note attendue": st.column_config.NumberColumn(format="%.2f"),
            "Buts attendus": st.column_config.NumberColumn(format="%.2f", help="Buts réels attendus, P(joue) incluse."),
            "News FPL": st.column_config.TextColumn(width="large"),
        },
    )
    new = {k: v for k, v in overrides.items() if k not in set(p["player_key"])}
    for k, level in zip(edited["player_key"], edited["Surcharge"]):
        if level != AUTO:
            new[k] = OVERRIDE_LEVELS[level]
    return new


def _freeze(rec: Recommendation, a: Analysis, lu: Lineup, opponent: Lineup) -> Path:
    s = rec.summary(lu, opponent)
    payload = {
        "gele_le": datetime.now().isoformat(timespec="seconds"),
        "journee": rec.gw,
        "equipe": a.league.team_names[rec.team_id],
        "adversaire": a.league.team_names[rec.opp_id],
        "formation": lu.formation,
        "titulaires": [rec.name(r) for r in lu.starters],
        "banc": [rec.name(r) for r in lu.bench],
        "tactiques": rec.tactics_table(lu).to_dict(orient="records"),
        "capitaine": rec.name(lu.captain) if lu.captain is not None else None,
        "bonus": _bonus_label(rec, lu.bonus),
        "compo_adverse": OPPONENT_CHOICES[rec.typical_opponent],
        "bonus_adverse": team_stock(a.bonus_remaining, rec.opp_id)[1].get(rec.opponent_bonus, rec.opponent_bonus),
        "cible_mcdo": rec.name(lu.mcdo_target) if lu.mcdo_target is not None else None,
        "points_esperes": round(s["e_pts"], 3),
        "p_victoire": round(float(s["p_v"]), 3),
        "p_nul": round(float(s["p_n"]), 3),
        "p_defaite": round(float(s["p_d"]), 3),
    }
    return _write_json(f"reco_J{rec.gw:02d}.json", payload)


def render(a: Analysis) -> None:
    names = a.league.team_names
    with st.sidebar:
        team_id = _team_selector(a)
        typical = st.radio(
            "Compo adverse",
            options=list(OPPONENT_CHOICES),
            format_func=OPPONENT_CHOICES.get,
            horizontal=True,
            help="Type : sa dernière compo, corrigée des absences prévues. Optimale : la meilleure compo possible "
            "selon le moteur, que les adversaires alignent rarement.",
        )
        if st.button("Rafraîchir les données FPL", icon=":material/refresh:", width="stretch"):
            try:
                with st.spinner(f"Téléchargement des données FPL ({len(a.league.players)} joueurs)…"):
                    build_fpl.refresh(DEFAULT_DATA_DIR, STATE_DIR / FPL_OVERRIDES)
            except fpl.FplError as exc:
                st.warning(f"Rafraîchissement impossible, instantané conservé. {exc}")
        st.caption(f"Données MPG jusqu'à la J{a.league.last_gw}.")

    signature = data_signature()
    fpl_data = _load_fpl(signature)
    with st.sidebar:
        if fpl_data["players"] is None:
            st.warning(
                "Pas d'instantané FPL (lance `build_fpl.py` ou rafraîchis), projection sur les seules données MPG."
            )
        elif fpl_data["fetched_at"] is not None:
            st.caption(f"Instantané FPL du {fpl_data['fetched_at'].astimezone():%d/%m à %H:%M}.")

    overrides = {k: float(v) for k, v in _read_json(OVERRIDES, {}).items()}
    overrides_key = json.dumps(overrides, sort_keys=True)
    try:
        rec = _recommend(signature, team_id, overrides_key, typical, fpl_data)
    except ValueError as exc:
        st.info(str(exc))
        return
    opp_name = names[rec.opp_id]
    where = "à domicile" if rec.home else "à l'extérieur"
    # mode optimal : l'adversaire est la recommandation faite de son point de vue (mêmes joueurs, mêmes tirages), ce
    # qui donne les mêmes probabilités dans les deux vues du match
    opp_rec = None
    if not typical:
        try:
            opp_rec = _recommend(signature, rec.opp_id, overrides_key, False, fpl_data)
        except ValueError:
            opp_rec = None
        if opp_rec is not None and list(opp_rec.proj["player_key"]) != list(rec.proj["player_key"]):
            opp_rec = None

    hero(
        f"Coach · J{rec.gw}",
        f"{names[team_id]} contre {opp_name}",
        f"Match {where}. Les remplacements tactiques sont figés au coup d'envoi du premier match de la journée "
        f"{rec.pl_gw} de Premier League, le {rec.deadline:%d/%m à %H:%M}.",
    )
    opp_stock, opp_bonus_names = team_stock(a.bonus_remaining, rec.opp_id)
    no_bonus = rec
    my_bonus = ADVISED
    if typical:
        col_me, col_opp = st.columns(2)
        with col_opp:
            opp_bonus = st.selectbox(
                f"Bonus posé par {opp_name}",
                options=[None, *(k for k in opp_stock if k != F424)],
                format_func=lambda k: "Aucun" if k is None else opp_bonus_names.get(k, k),
                help="Fais poser à sa compo type un bonus de son stock : ta compo, ton bonus et le pronostic sont "
                "recalculés contre ce bonus.",
            )
        if opp_bonus is not None:
            rec = _recommend(signature, team_id, overrides_key, typical, fpl_data, opp_bonus)
        with col_me:
            my_bonus = st.selectbox(
                "Mon bonus",
                options=[ADVISED, None, *rec.gains_now["bonus"]],
                format_func=lambda k: (
                    f"Conseillé : {_bonus_label(rec, rec.bonus)}" if k == ADVISED else _bonus_label(rec, k)
                ),
                help="Pose un autre bonus que celui du plan pour voir ce match et ce que le plan y perd sur la saison.",
            )
    opp_bonus_label = opp_bonus_names.get(rec.opponent_bonus, rec.opponent_bonus)
    forced = my_bonus != ADVISED and my_bonus != rec.bonus
    with_bonus = opp_rec is None or st.toggle(
        "Bonus prévus des deux équipes",
        value=True,
        help="Désactivé : les deux compos optimales s'affrontent sans aucun bonus.",
    )
    if opp_rec is None:
        lu, opp_lu = (rec.with_bonus(my_bonus) if forced else rec.best), rec.opponent
    elif with_bonus:
        lu, opp_lu = rec.best, opp_rec.best
    else:
        lu, opp_lu = rec.lineups[0], opp_rec.lineups[0]
    s = rec.summary(lu, opp_lu)
    adv = rec.summary(rec.best, opp_lu) if forced else s
    if rec.opponent_bonus is not None:
        risk = f"{opp_name} pose : {opp_bonus_label}"
    elif opp_rec is None:
        risk = f"{_fmt(s['e_pts_bonus_adverses'])} si l'adversaire pose ses bonus au rythme attendu"
    elif with_bonus:
        risk = f"{opp_name} pose : {_bonus_label(opp_rec, opp_rec.bonus)}"
    else:
        risk = "sans bonus des deux côtés"
    base = rec.summary(rec.lineups[0], opp_lu)
    naive = rec.summary(naive_lineup(rec), opp_lu)
    if forced:
        bonus_sub = f"Tu poses : {_bonus_label(rec, my_bonus)}"
    elif not rec.bonus:
        bonus_sub = "Mieux vaut le garder"
    elif with_bonus:
        bonus_sub = f"+{_fmt(adv['e_pts'] - base['e_pts'])} pt espéré"
    else:
        bonus_sub = "Non compté dans cet affichage"
    kpi_row(
        [
            {
                "label": "Points espérés",
                "value": _fmt(s["e_pts"]),
                "sub": f"± {_fmt(1.96 * s['se'])} · {risk}",
                "me": True,
            },
            {
                "label": "Bonus conseillé",
                "value": _bonus_label(rec, rec.bonus),
                "small": True,
                "sub": bonus_sub,
            },
            {
                "label": "Gain de l'optimisation",
                "value": f"+{_fmt(base['e_pts'] - naive['e_pts'])}",
                "sub": "pt espéré contre le 11 des meilleures notes, sans tactiques",
            },
            {"label": "Formation", "value": lu.formation, "sub": f"Capitaine : {rec.name(lu.captain)}"},
        ]
    )
    st.html(prob_bar(s["p_v"], s["p_n"], s["p_d"], labels=("Toi", "Nul", "Adversaire")))
    if rec is not no_bonus:
        b = no_bonus.summary(no_bonus.best)
        callout(
            f"Si {escape(opp_name)} pose {escape(opp_bonus_label)}, par rapport à sa compo type sans bonus : points "
            f"espérés {_fmt(b['e_pts'])} → {_fmt(adv['e_pts'])}, P(victoire) {b['p_v']:.0%} → {adv['p_v']:.0%}. "
            f"Ta compo conseillée : {_lineup_change(rec, rec.best, no_bonus.best)}. Ton bonus conseillé : "
            f"{escape(_bonus_label(no_bonus, no_bonus.bonus))} → {escape(_bonus_label(rec, rec.bonus))}."
        )
    if forced:
        callout(
            f"{escape(_bonus_label(rec, my_bonus))} au lieu de {escape(_bonus_label(rec, rec.bonus))} : points "
            f"espérés {_fmt(adv['e_pts'])} → {_fmt(s['e_pts'])}, P(victoire) {adv['p_v']:.0%} → {s['p_v']:.0%}. "
            f"Ta compo : {_lineup_change(rec, lu, rec.best)}. Sur la saison, le plan de bonus perd "
            f"{_fmt(-rec.choice_cost(my_bonus))} pt espéré (ce match et les bonus restants replacés au mieux sur "
            "les suivants).",
            warn=True,
        )

    section("Feuille de match", "Note attendue si le joueur joue · probabilité qu'il joue (au moins une minute en PL).")
    left, right = st.columns([3, 2], gap="medium")
    with left:
        st.html(_pitch(rec, lu))
    with right:
        st.markdown("**Banc, dans l'ordre d'entrée**")
        st.html(_bench(rec, lu))
        st.markdown("**Remplacements tactiques**")
        st.html(_tactics(rec, lu))
        if lu.bonus == MCDO:
            st.caption(f"McDo+ sur {rec.name(lu.mcdo_target)}.")
        if lu.bonus == F424:
            st.caption("Le 424 impose le 4-2-4 : la feuille ci-contre est la meilleure compo dans ce dispositif.")

    section(
        "Bonus",
        "Gain en points espérés de chaque bonus sur chaque match restant. Le plan affecte au plus un bonus par match et "
        "pose chacun là où il rapporte le plus : poser un bonus maintenant coûte l'occasion qu'il aurait eue plus tard.",
    )
    plan = rec.plan.copy()
    plan["Adversaire"] = plan["adversaire_id"].map(names)
    plan["Bonus prévu"] = [_bonus_label(rec, k) for k in plan["bonus"]]
    gain_cols = [k for k in rec.stock if k in plan.columns]
    view = plan[["gw", "Adversaire", "Bonus prévu", "gain", *gain_cols]].rename(
        columns={"gw": "J", "gain": "Gain prévu", **{k: _bonus_label(rec, k) for k in gain_cols}}
    )
    st.dataframe(
        view,
        hide_index=True,
        width="stretch",
        height=table_height(len(view)),
        column_config={
            "Bonus prévu": st.column_config.TextColumn(width="medium"),
            **{c: st.column_config.NumberColumn(format="%.2f") for c in view.columns[3:]},
        },
    )
    if TONTON in rec.stock:
        st.caption(
            "Tonton Pat ne vaut que ce que rapportent les remplacements tactiques adverses : la compo type n'en prévoit "
            "aucun, son gain est donc nul. Passe en compo optimale pour l'estimer."
            if rec.typical_opponent
            else "Tonton Pat ne vaut que ce que rapportent les remplacements tactiques adverses : la compo adverse "
            "projetée n'en prévoit qu'au prochain match, son gain est donc nul ou presque sur les suivants."
        )
    if MIROIR in rec.stock and rec.opp_probs and rec.opponent_bonus is None:
        probs = ", ".join(
            f"{opp_bonus_names.get(k, k)} {p:.0%}" for k, p in sorted(rec.opp_probs.items(), key=lambda x: -x[1])
        )
        st.caption(f"Bonus possibles de {opp_name} à ce match (stock restant / matchs restants) : {probs}.")

    section("Autres compos", "Recalculées sur des tirages indépendants de ceux de l'optimisation.")
    ref = rec.lineups[0]
    alt = pd.DataFrame(
        [
            {
                "Formation": x.formation,
                "Points espérés": (sx := rec.summary(x, opp_lu))["e_pts"],
                "Écart": sx["e_pts"] - base["e_pts"],
                "P(victoire)": sx["p_v"],
                "Tactiques": len(x.tactics),
                "Changements dans le 11": _changes(rec, x, ref),
            }
            for x in rec.lineups
        ]
    )
    st.dataframe(
        alt,
        hide_index=True,
        width="stretch",
        column_config={
            "Points espérés": st.column_config.NumberColumn(format="%.3f"),
            "Écart": st.column_config.NumberColumn(format="%+.3f"),
            "P(victoire)": st.column_config.NumberColumn(format="percent"),
            "Changements dans le 11": st.column_config.TextColumn(width="large"),
        },
    )

    if rec.typical_opponent:
        opp_caption = "Sa dernière compo, corrigée des absences prévues par ses remplaçants habituels, " + (
            "sans remplacements tactiques ni bonus."
            if rec.opponent_bonus is None
            else f"sans remplacements tactiques, avec le bonus {opp_bonus_label}."
        )
    elif opp_rec is None:
        opp_caption = "Supposée optimale contre ma compo de référence, sans bonus."
    else:
        opp_caption = "Sa meilleure compo, calculée de son point de vue comme la tienne, tactiques comprises" + (
            f", avec le bonus que son propre plan lui conseille : {_bonus_label(opp_rec, opp_rec.bonus)}."
            if with_bonus
            else ", sans bonus."
        )
    section(f"Compo probable de {opp_name}", opp_caption)
    st.html(_pitch(rec, opp_lu))

    section(
        "Joueurs", "La surcharge remplace la probabilité de jouer calculée (sûr 100 %, probable 80 %, incertain 50 %)."
    )
    tab_me, tab_opp = st.tabs([names[team_id], opp_name])
    with tab_me:
        new_me = _player_editor(rec, team_id, overrides, key=f"edit_{team_id}")
    with tab_opp:
        new = _player_editor(rec, rec.opp_id, new_me, key=f"edit_{rec.opp_id}")
    if new != overrides:
        _write_json(OVERRIDES, new)
        st.rerun()
    if fpl_data["mapping"] is not None:
        unmatched = fpl_data["mapping"][fpl_data["mapping"]["methode"] == "non_apparie"]
        if not unmatched.empty:
            callout(
                "Joueurs sans correspondance FPL (projection sur les données MPG seules) : "
                + escape(", ".join(unmatched["joueur"]))
                + f". Pour forcer un appariement : <code>.coach/{FPL_OVERRIDES}</code> (player_key,element_id).",
                warn=True,
            )

    col_a, col_b = st.columns([1, 3])
    with col_a:
        if st.button("Geler la recommandation", icon=":material/lock:", width="stretch"):
            path = _freeze(rec, a, lu, opp_lu)
            st.toast(f"Recommandation enregistrée : {path.name}")
    with col_b:
        frozen = sorted(STATE_DIR.glob("reco_J*.json")) if STATE_DIR.exists() else []
        if frozen:
            st.caption("Gelées : " + ", ".join(p.stem.replace("reco_", "") for p in frozen))

    with st.expander("Comment c'est calculé"):
        m, pm = rec.model, rec.play_model
        play = (
            f"un logit estimé sur {pm.n_obs} journées FPL des joueurs de la ligue (Brier {pm.brier:.3f})"
            if pm is not None
            else "la part des 5 dernières journées jouées, rétrécie vers le taux de la saison"
        )
        notes = (
            "S'il est titulaire en PL (selon sa part de titularisations), il reçoit sa note estimée de titulaire, tirée "
            "vers celle des titulaires de son poste ; s'il entre en cours de match, la note des remplaçants de son "
            "poste, plus basse et plus resserrée. Le choc de club et le bruit sont estimés sur les titularisations de PL."
            if "p_titulaire_si_joue" in rec.proj
            else f"Note si le joueur joue : note rétrécie (k = {m.k_shrink:.1f})."
        )
        st.markdown(
            f"""
**Moteur de match.** Chaque compo est jouée selon les règles MPG : remplacements tactiques puis automatiques
(même poste, sinon poste inférieur avec −1 par poste sauté, sinon Rotaldo à 2,5), bonus défensif, capitaine,
bonus, buts réels, arrêt du gardien noté 8 ou plus, buts MPG (lignes franchies, −1 puis −0,5, égalité au
domicile), CSC et Rotaldos. Rejoué sur les notes réelles, il retrouve le score exact de tous les matchs déjà joués.

**Joueurs.** P(joue) = disponibilité FPL × {play}. MPG note tout joueur entré en jeu, même une minute. {notes}
Effet du match attendu du club (par but réel pour : A {m.beta_for.get("A", 0):+.2f},
M {m.beta_for.get("M", 0):+.2f}, D {m.beta_for.get("D", 0):+.2f} ; contre : D {m.beta_against.get("D", 0):+.2f},
G {m.beta_against.get("G", 0):+.2f}), multiplié par {m.adj_scale:.2f}, ce qu'un but attendu de plus a rapporté en
moyenne en buts réels cette saison (les prévisions de début de saison, faites sur peu de matchs, en annoncent
moins qu'elles ne promettent), choc commun au club (σ = {m.sigma_club:.2f}), bruit individuel
(σ = {m.sigma_player:.2f}), +{m.goal_bump:.2f} pour un buteur. Buts réels : xG/90 FPL rétréci × minutes attendues ×
difficulté de l'adversaire (Poisson attaque/défense sur les résultats de PL).

**Optimisation.** {rec.draws.n} tirages communs à toutes les compos ; toutes les valeurs affichées sont recalculées
sur {rec.holdout.n} autres tirages. Les remplacements tactiques qui ne rapportent rien sur ces tirages indépendants
sont retirés.

**Compo adverse.** La compo type reprend ses choix des journées passées, chacune pesant moitié moins tous les quarts
de journée d'écart : la dernière décide, les précédentes départagent ses remplaçants. Chaque joueur est pondéré par
sa probabilité de jouer. Rejouée sur trois saisons (`experiments/backtest_opponent.py`), elle retrouve 9,8 de ses 11
titulaires réels contre 8,0 pour la compo optimale, et prédit l'issue du match au moins aussi bien. La compo
optimale est la recommandation faite du point de vue de l'adversaire (compo, tactiques et bonus de son propre plan),
sur les mêmes tirages : les deux vues d'un match affichent les mêmes probabilités.

**Limite connue.** Rejoué sur J1-J5 sans information postérieure (`experiments/backtest_engine.py`), le moteur
simule 2,2 buts par équipe et par match contre 2,0 observés (2,3 avec les compos réellement posées), et prédit moins
bien l'issue des matchs que le modèle structurel de l'app principale. Les comparaisons entre compos d'un même match
restent valables (mêmes tirages, règles exactes) ; les probabilités affichées sont à lire comme des ordres de grandeur.
"""
        )
