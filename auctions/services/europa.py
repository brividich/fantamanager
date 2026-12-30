"""Coppe europee: le prime 8 del campionato dell'anno prima giocano un girone di
sola andata; le prime 4 vanno alle semifinali di Champions League, le altre 4 a
quelle di Europa League (andata e ritorno, finale secca).

Sono tre competizioni normali legate da ``settings["europe"]`` (``girone``,
``champions``, ``europa``): calendario, premi e correzioni si gestiscono come per
le altre, in Competizioni. I due tabelloni escono da soli a girone finito.
"""
from django.db import transaction

from ..models import Competition, Giornata

TEAMS = 8
ROUNDS = TEAMS - 1
GIORNATE = ROUNDS + 3                       # girone, due semifinali, finale
NAMES = {"girone": "Girone europeo", "champions": "Champions League", "europa": "Europa League"}
PRIZES = {"champions": {"credits": [300, 150, 100], "euro": [100]},
          "europa": {"credits": [150, 75, 50], "euro": [50]}}


def part(competition):
    return (competition.settings or {}).get("europe") or ""


def girone(season):
    return next((c for c in season.competitions.filter(is_active=True) if part(c) == "girone"), None)


def last_table(league, season):
    """Le squadre attive nell'ordine del campionato della stagione prima."""
    from .competitions import _compute_round_robin_standings
    from .matchday_view import main_competition

    for old in league.seasons.exclude(pk=season.pk).filter(pk__lt=season.pk).order_by("-id")[:1]:
        comp = main_competition(old)
        if comp is None or comp.kind == Competition.Type.TOTAL_POINTS:
            return []
        comp.season = old
        return [r["team"].id for r in _compute_round_robin_standings(comp)["standings"]
                if r["played"] and r["team"].is_active]
    return []


def qualified(league, season):
    """Le 8 squadre proposte: quelle del campionato scorso, poi le altre."""
    order = last_table(league, season)
    rest = league.participants.filter(is_active=True).exclude(pk__in=order).order_by("id").values_list("id", flat=True)
    return (order + list(rest))[:TEAMS]


@transaction.atomic
def create(season, team_ids, start, *, settings=None):
    """Crea le tre competizioni. ValueError con il rimedio se non si può."""
    from .competitions import setup_round_robin_competition

    active = set(season.league.participants.filter(is_active=True).values_list("id", flat=True))
    teams = [t for t in dict.fromkeys(team_ids) if t in active]
    if len(teams) != TEAMS:
        raise ValueError(f"Servono {TEAMS} squadre, ne hai scelte {len(teams)}: mettile a posto al passo Calendario.")
    if girone(season) is not None:
        raise ValueError("Le coppe europee di questa stagione ci sono già: per rifarle elimina prima "
                         "Girone europeo, Champions League ed Europa League.")
    last = season.giornate.order_by("-number").values_list("number", flat=True).first() or 0
    if start + GIORNATE - 1 > last:
        raise ValueError(f"Servono {GIORNATE} giornate (7 di girone, 2 di semifinale, 1 di finale): "
                         f"falle partire entro la giornata {max(1, last - GIORNATE + 1)}.")
    if season.giornate.filter(number__gte=start, status=Giornata.Status.SCORED).exists():
        raise ValueError(f"La giornata {start} è già stata giocata: falle partire da una ancora da giocare.")
    base = {k: v for k, v in (settings or {}).items() if k in (
        "win_points", "draw_points", "loss_points", "home_bonus", "knockout_tiebreak", "description")}
    end = start + ROUNDS - 1
    out = [Competition.objects.create(
        season=season, name=NAMES["girone"], kind=Competition.Type.ROUND_ROBIN,
        settings={**base, "europe": "girone", "teams": teams, "start_giornata": start, "end_giornata": end})]
    setup_round_robin_competition(out[0], start_giornata=start, end_giornata=end)
    for key in ("champions", "europa"):
        out.append(Competition.objects.create(
            season=season, name=NAMES[key], kind=Competition.Type.KNOCKOUT,
            settings={**base, "europe": key, "seed_after": end, "seed_teams": 4, "start_giornata": end + 1,
                      "two_legged": True, "final_single": True, "prizes": PRIZES[key]}))
    return out


def seeds(competition):
    """Le 4 squadre di una delle due coppe, dal girone finito; None prima."""
    from .competitions import _compute_round_robin_standings
    from .knockout import is_final

    source = girone(competition.season)
    if source is None:
        return None
    fixtures = list(source.fixtures.select_related("giornata"))
    if not fixtures or not all(is_final(f) for f in fixtures):
        return None
    rows = [r["team"].id for r in _compute_round_robin_standings(source)["standings"] if r["played"]]
    if len(rows) < TEAMS:
        return None
    return rows[:4] if part(competition) == "champions" else rows[4:8]
