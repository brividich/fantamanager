"""The league's history: every season with its winners (albo d'oro) and the
all-time table. A dynasty league lasts years: this is what it remembers."""
import re
from collections import Counter
from decimal import Decimal

from django.db.models import Count, Sum

from ..models import Competition, Giornata, GiornataScore, Participant, PastWinner, Season
from .teams import team_key


def competition_winner(competition):
    """Who won it (a finished season) or leads it (the current one); None
    before anything was played. A cup names its winner only after the final."""
    from .competitions import compute_competition_standings

    if competition.kind in (Competition.Type.KNOCKOUT, Competition.Type.GROUPS_KNOCKOUT,
                            Competition.Type.SUPERCOPPA):
        wid = (competition.settings or {}).get("winner_id")
        return Participant.objects.filter(pk=wid).first() if wid else None
    standings = compute_competition_standings(competition).get("standings") or []
    return standings[0].get("team") if standings else None


def season_key(text):
    """«2024/25» da «2024-2025», «24/25», «Stagione 2024/25» o «2024»; vuoto se
    non c'è un anno. Due scritture della stessa stagione danno la stessa chiave."""
    m = re.search(r"(?<!\d)((?:19|20)\d\d)(?:\s*[/\-–]\s*(\d{4}|\d{2}))?(?!\d)", text or "")
    first = int(m.group(1)) if m else None
    if m is None:
        m = re.search(r"(?<!\d)(\d\d)\s*[/\-–]\s*(\d\d)(?!\d)", text or "")
        if m is None:
            return ""
        first = 2000 + int(m.group(1))
    if m.group(2) and int(m.group(2)) % 100 != (first + 1) % 100:
        return ""
    return f"{first}/{(first + 1) % 100:02d}"


def past_winners(league):
    """I titoli scritti a mano; chi era senza squadra e oggi ce n'è una con quel
    nome le viene contato."""
    by_name = {team_key(t.display_name): t for t in league.participants.all()}
    rows = list(league.past_winners.select_related("team"))
    for row in rows:
        row.team = row.team or by_name.get(team_key(row.winner_name))
    return rows


def save_past_winner(league, season, competition, winner):
    """Scrive un titolo nell'albo d'oro; la stessa competizione dello stesso anno
    si corregge. Ritorna ``(titolo, nuovo)``; ``ValueError`` dice cosa sistemare."""
    key, competition, winner = season_key(season), " ".join((competition or "").split())[:80], " ".join((winner or "").split())[:120]
    if not key:
        raise ValueError("Stagione non valida: scrivila come 2024/25 e premi «Aggiungi».")
    if not competition or not winner:
        raise ValueError("Mancano la competizione o la squadra: scrivile tutte e due e premi «Aggiungi».")
    for s in league.seasons.all():
        if season_key(s.name) != key:
            continue
        comp = next((c for c in s.competitions.filter(is_active=True) if c.name.casefold() == competition.casefold()), None)
        if comp is not None and GiornataScore.objects.filter(giornata__season=s).exists():
            raise ValueError(f"«{comp.name}» {key} si gioca già qui: il vincitore lo mette il programma. "
                             "Se è un'altra competizione, scrivi un nome diverso.")
    wanted = team_key(winner)
    team = next((t for t in league.participants.all() if team_key(t.display_name) == wanted), None) if wanted else None
    row = league.past_winners.filter(season=key, competition__iexact=competition).first()
    new = row is None
    row = row or PastWinner(league=league, season=key)
    row.competition, row.winner_name, row.team = competition, winner, team
    row.save()
    return row, new


def league_history(league):
    """``{"seasons": [...], "alltime": [...]}`` for the history page."""
    seasons = []
    titles = Counter()
    for season in Season.objects.filter(league=league).order_by("-is_current", "-id"):
        played = GiornataScore.objects.filter(giornata__season=season).exists()
        rows = []
        for comp in season.competitions.filter(is_active=True).order_by("id"):
            if (comp.settings or {}).get("europe") == "girone":
                continue                # porta alle due coppe, non è un titolo
            winner = competition_winner(comp) if played else None
            rows.append({"competition": comp, "winner": winner})
            if winner is not None and not season.is_current:
                titles[winner.id] += 1
        seasons.append({"season": season, "name": season.name, "current": season.is_current, "played": played,
                        "competitions": rows, "past": []})

    # I titoli scritti a mano: nella stagione del programma se c'è, se no in una
    # loro, dopo le altre (dalla più recente).
    by_key, gone = {}, {}
    for s in reversed(seasons):
        by_key[season_key(s["name"])] = s
    for row in past_winners(league):
        entry = by_key.get(row.season)
        if entry is None:
            entry = by_key[row.season] = {"season": None, "name": row.season, "current": False, "played": False,
                                          "competitions": [], "past": []}
            seasons.append(entry)
        entry["past"].append(row)
        if row.team_id:
            titles[row.team_id] += 1
        else:
            name = gone.setdefault(team_key(row.winner_name) or row.winner_name, {"name": row.winner_name, "titles": 0})
            name["titles"] += 1

    totals = (GiornataScore.objects.filter(giornata__season__league=league)
              .exclude(giornata__status=Giornata.Status.LIVE)
              .values("participant").annotate(fantapunti=Sum("total"), giornate=Count("id")))
    teams = {p.id: p for p in Participant.objects.filter(league=league)}
    alltime = []
    for row in totals:
        team = teams.get(row["participant"])
        if team is None:
            continue
        n = row["giornate"] or 0
        fp = row["fantapunti"] or Decimal("0")
        alltime.append({"team": team, "name": team.display_name, "titles": titles.get(team.id, 0), "giornate": n,
                        "fantapunti": fp, "media": (fp / n) if n else Decimal("0")})
    # Chi ha vinto ma qui non ha ancora giocato (o non c'è più).
    seen = {r["team"].id for r in alltime}
    nothing = {"giornate": 0, "fantapunti": Decimal("0"), "media": Decimal("0")}
    alltime += [{"team": teams[pid], "name": teams[pid].display_name, "titles": n, **nothing}
                for pid, n in titles.items() if pid in teams and pid not in seen]
    alltime += [{"team": None, **g, **nothing} for g in gone.values()]
    alltime.sort(key=lambda r: (r["titles"], r["fantapunti"]), reverse=True)
    return {"seasons": seasons, "alltime": alltime}
