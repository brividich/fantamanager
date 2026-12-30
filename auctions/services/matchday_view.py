"""Quello che Home, Live e Lega mostrano della partita e del campionato:
la prossima sfida, la classifica vera (punti, non rose) e i premi di giornata."""
from django.db.models import Q

from ..models import Competition, Giornata, GiornataScore, Season
from ..scoring import _d, effective_rules, goals_from_total


def goal_progress(total, rules):
    """``{"missing"}``: i fantapunti che mancano al gol successivo."""
    rules = effective_rules(rules)
    base, step, total = _d(rules["conv_base"]), _d(rules["conv_step"]), _d(total)
    target = base + step * goals_from_total(total, rules)
    return {"missing": target - total}


def main_competition(season):
    """Il campionato della lega: la prima competizione attiva con una classifica
    a punti, se no la prima a somma di fantapunti."""
    if season is None:
        return None
    comps = [c for c in season.competitions.filter(is_active=True) if not (c.settings or {}).get("europe")]
    for kinds in ((Competition.Type.ROUND_ROBIN, Competition.Type.SEASON_SPLIT),
                  (Competition.Type.TOTAL_POINTS,)):
        for c in comps:
            if c.kind in kinds:
                return c
    return None


def league_table(season, me_id=None):
    """Classifica del campionato: ``{"competition", "kind", "rows", "started"}``
    o None se la lega non ha un campionato con classifica."""
    from .competitions import compute_competition_standings

    comp = main_competition(season)
    if comp is None:
        return None
    comp.season = season
    data = compute_competition_standings(comp)
    played = "played" if data["kind"] == "table" else "giornate_played"
    rows = [r for r in data["standings"] if r["team"].is_active or r[played]]
    for i, r in enumerate(rows, 1):
        r["pos"], r["is_me"] = i, r["team"].id == me_id
    return {"competition": comp, "kind": data["kind"], "rows": rows,
            "started": any(r[played] for r in rows)}


def short_table(table, size=5):
    """Le prime ``size`` righe, più quella di chi guarda se sta più sotto."""
    if not table:
        return []
    return [r for i, r in enumerate(table["rows"]) if i < size or r["is_me"]]


def next_match(participant, giornata, table=None):
    """La sfida di ``participant`` nella giornata: prima quella di campionato."""
    if giornata is None:
        return None
    fixtures = list(giornata.fixtures.filter(Q(home=participant) | Q(away=participant))
                    .select_related("home", "away", "competition").order_by("id"))
    if not fixtures:
        return None
    main_id = table["competition"].id if table else None
    fx = next((f for f in fixtures if f.competition_id == main_id), fixtures[0])
    rival = fx.away if fx.home_id == participant.id else fx.home
    pos = {r["team"].id: r["pos"] for r in table["rows"]} if table and table["started"] else {}
    return {"fixture": fx, "opponent": rival, "at_home": fx.home_id == participant.id,
            "my_pos": pos.get(participant.id), "opp_pos": pos.get(rival.id) if rival else None}


def matchday_awards(season):
    """Premi dell'ultima giornata calcolata: miglior punteggio, il peggiore e lo
    sfortunato (perde la sua partita di campionato col punteggio più alto fra
    chi ha perso)."""
    if season is None:
        return None
    g = season.giornate.filter(status=Giornata.Status.SCORED).order_by("-number").first()
    if g is None:
        return None
    scores = list(GiornataScore.objects.filter(giornata=g).select_related("participant").order_by("-total", "id"))
    if len(scores) < 2:
        return None
    comp = main_competition(season)
    losers = set()
    for f in g.fixtures.filter(computed=True, away__isnull=False, competition=comp) if comp else []:
        if f.home_goals != f.away_goals:
            losers.add(f.home_id if f.home_goals < f.away_goals else f.away_id)
    return {"giornata": g, "best": scores[0], "worst": scores[-1],
            "unlucky": next((s for s in scores if s.participant_id in losers), None)}


def current_season(league):
    return Season.objects.filter(league=league, is_current=True).first() if league else None
