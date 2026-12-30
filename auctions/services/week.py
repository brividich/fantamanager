"""La settimana della lega per chi la gestisce: la giornata in corso, chi non
ha schierato, le rose posto per posto. La stessa in console e nella Regia
dell'app (``_week.html``), più i numeretti del menu."""
from collections import Counter

from ..models import Formation, Giornata, MarketSession, Participant, Player, Season, Trade
from .formation import is_editable, target_giornata

ELEVEN = 11


def week_giornata(league):
    """La giornata di cui occuparsi: quella partita e non ancora calcolata, se
    no la prossima da schierare, se no l'ultima giocata."""
    target = target_giornata(league)          # blocca anche quelle scadute
    mine = Giornata.objects.filter(season__league=league, season__is_current=True)
    playing = mine.filter(status__in=[Giornata.Status.LOCKED, Giornata.Status.LIVE]).order_by("-number").first()
    return playing or target or mine.filter(status=Giornata.Status.SCORED).order_by("-number").first()


def lineup_states(league, giornata, teams=None):
    """``{team_id: {"missing", "label", "ok"}}``: a che punto è la formazione di
    ogni squadra. Prima del blocco un titolare ceduto conta come mancante."""
    if giornata is None:
        return {}
    teams = teams if teams is not None else list(Participant.objects.filter(league=league, is_active=True))
    copies = {m.participant_id: m for m in giornata.matchday_formations.all()}
    saved = {f.participant_id: f for f in Formation.objects.filter(participant__league=league)}
    owner = dict(Player.objects.filter(owner__league=league).values_list("id", "owner_id"))
    owned = Counter(owner.values())
    editable, out = is_editable(giornata), {}
    for team in teams:
        f = copies.get(team.id) or saved.get(team.id)
        ids = [pid for pid in (f.starter_ids if f else None) or [] if pid]
        if editable:
            former = getattr(f, "former_ids", None) or []
            ids = [pid for pid in ids if owner.get(pid) == team.id or pid in former]
        missing = max(0, ELEVEN - len(ids))
        if not ids and not owned[team.id]:
            out[team.id] = {"missing": 0, "label": "rosa vuota", "ok": False, "empty": True}
            continue
        label = "schierata" if not missing else ("non schierata" if not ids else f"{'manca' if missing == 1 else 'mancano'} {missing}")
        out[team.id] = {"missing": missing, "label": label, "ok": not missing, "empty": False}
    return out


def roster_dots(league, teams):
    """Le rose posto per posto: per squadra i posti presi e liberi di ogni ruolo."""
    count = Counter(Player.objects.filter(owner__league=league, abroad_list=False).values_list("owner_id", "role"))
    limits = bool(league.slot_limits) and not league.is_mantra
    rows = []
    for team in teams:
        roles = []
        for role in "PDCA":
            n, slots = count[(team.id, role)], league.slots_for(role) if limits else 0
            roles.append({"role": role, "n": n, "slots": slots, "full": range(min(n, slots or n)),
                          "free": range(max(0, slots - n)), "extra": max(0, n - slots) if slots else 0})
        rows.append({"team": team, "roles": roles, "n": sum(r["n"] for r in roles), "credits": team.remaining_credits})
    return rows


def league_week(league):
    """Tutto quello che serve a ``_week.html``."""
    from .competitions import ensure_league_season_and_competitions
    from .matchday_view import league_table

    ensure_league_season_and_competitions(league)
    season = Season.objects.filter(league=league, is_current=True).first()
    teams = list(Participant.objects.filter(league=league, is_active=True).order_by("display_name"))
    g = week_giornata(league)
    states = lineup_states(league, g, teams)
    # Le squadre non più attive giocano ancora le partite già in calendario.
    fixtures = []
    if g is not None:
        seen = {}
        for fx in g.fixtures.select_related("home", "away", "competition").order_by("competition_id", "id"):
            seen.setdefault(fx.competition_id or 0, []).append(fx)
        for group in seen.values():
            fixtures.append({"name": group[0].competition.name if group[0].competition_id else "Campionato",
                             "matches": [{"fx": fx, "home": states.get(fx.home_id), "away": states.get(fx.away_id)}
                                         for fx in group]})
    ready = sum(1 for s in states.values() if s["ok"])
    editable = g is not None and is_editable(g)
    scored = g is not None and g.status == Giornata.Status.SCORED
    votes = g.performances.count() if g is not None else 0
    has_scores = g is not None and g.scores.exists()
    return {
        "giornata": g, "season": season, "teams": teams, "fixtures": fixtures,
        "ready": ready, "missing": [t for t in teams if states[t.id]["missing"]] if states and editable else [],
        "states": [{"team": t, **states[t.id]} for t in teams if t.id in states],
        "editable": editable, "scored": scored, "votes": votes, "has_scores": has_scores,
        "has_played": season is not None and season.giornate.filter(status=Giornata.Status.SCORED).exists(),
        "step": "formazioni" if editable else ("risultati" if scored or has_scores else "voti"),
        "rosters": roster_dots(league, teams), "table": league_table(season),
    }


def menu_counts(league):
    """I numeretti gialli del menu: formazioni da sistemare, mercati da
    chiudere e scambi da ratificare. Vuoto senza una lega."""
    if not league:
        return {}
    g = week_giornata(league)
    missing = 0
    if g is not None and is_editable(g):
        missing = sum(1 for s in lineup_states(league, g).values() if s["missing"])
    return {
        "giornata": g, "lineups": missing,
        "market": MarketSession.objects.filter(league=league, status=MarketSession.Status.CLOSED).count(),
        "trades": Trade.objects.filter(league=league, status=Trade.Status.ACCEPTED).count(),
    }
