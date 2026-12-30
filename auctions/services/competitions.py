"""Service for multi-format competition management:
- Classic Round Robin 1vs1 (Calendario a girone all'italiana)
- Total Points Gran Premio (Formula 1)
- Knockout Cup Bracket (Tabellone a eliminazione diretta)
- Groups + Knockout (Fase a gironi + tabellone finale)
- Phase Tournaments (Apertura / Clausura)
- Supercoppa di Lega (Gara secca)
"""
import math
from collections import defaultdict
from decimal import Decimal

from django.db import transaction

from ..models import Competition, Fixture, Giornata, GiornataScore, Player, PlayerPerformance, Season
from .. import scoring
from .formation import lineup_visible
from .knockout import is_final
from .scoring import lineup_captains, lineup_io, giornata_perf_map, pending_ids
from .voti import compute_coppa_italia_battle_royale


def generate_round_robin_schedule(team_ids):
    """Generate round-robin pairings using the circle method (Berger algorithm).

    Returns a list of rounds, where each round is a list of (home_id, away_id) tuples.
    If team_ids length is odd, a dummy None is added for byes.
    """
    teams = list(team_ids)
    if len(teams) % 2 != 0:
        teams.append(None)

    n = len(teams)
    rounds_count = n - 1
    schedule = []

    for round_idx in range(rounds_count):
        round_matches = []
        for i in range(n // 2):
            t1 = teams[i]
            t2 = teams[n - 1 - i]
            if t1 is not None and t2 is not None:
                # Alternate home/away based on round index to balance venues
                if round_idx % 2 == 1:
                    round_matches.append((t2, t1))
                else:
                    round_matches.append((t1, t2))
            elif t1 is not None:
                round_matches.append((t1, None))
            elif t2 is not None:
                round_matches.append((t2, None))

        schedule.append(round_matches)
        # Rotate teams keeping first fixed
        teams = [teams[0]] + [teams[-1]] + teams[1:-1]

    return schedule


@transaction.atomic
def setup_round_robin_competition(competition, team_ids=None, start_giornata=1, end_giornata=None):
    """Generate calendar fixtures for a round-robin or season split competition."""
    season = competition.season
    if not team_ids:
        # ``teams``: solo quelle iscritte (il girone delle coppe europee).
        team_ids = (competition.settings or {}).get("teams") or (
            list(season.league.participants.values_list("id", flat=True)) if season.league else [])

    if len(team_ids) < 2:
        return []

    giornate_qs = season.giornate.filter(number__gte=start_giornata)
    if end_giornata:
        giornate_qs = giornate_qs.filter(number__lte=end_giornata)
    giornate = list(giornate_qs.order_by("number"))

    if not giornate:
        return []

    base_schedule = generate_round_robin_schedule(team_ids)
    cycle_len = len(base_schedule)

    # Clean existing fixtures for this competition
    competition.fixtures.all().delete()

    created_fixtures = []
    for g_idx, g in enumerate(giornate):
        round_matches = base_schedule[g_idx % cycle_len]
        cycle_number = (g_idx // cycle_len) + 1
        # In alternate cycles (e.g. girone di ritorno), invert home and away
        invert = (cycle_number % 2 == 0)

        for match in round_matches:
            h_id, a_id = match
            if invert and a_id is not None:
                h_id, a_id = a_id, h_id

            fix = Fixture.objects.create(
                giornata=g,
                competition=competition,
                stage=f"Turno {g_idx + 1}",
                home_id=h_id,
                away_id=a_id,
            )
            created_fixtures.append(fix)

    return created_fixtures


@transaction.atomic
def setup_knockout_competition(competition, team_ids=None, start_giornata=1, two_legged=False):
    """Generate a single or two-legged knockout cup tournament bracket."""
    season = competition.season
    if not team_ids:
        team_ids = list(season.league.participants.values_list("id", flat=True)) if season.league else []

    num_teams = len(team_ids)
    if num_teams < 2:
        return []

    # Round up to next power of 2
    bracket_size = 2 ** math.ceil(math.log2(num_teams))
    seeds = list(team_ids)
    while len(seeds) < bracket_size:
        seeds.append(None)  # Byes for top seeds

    competition.fixtures.all().delete()
    if (competition.settings or {}).get("seed_after"):
        # Il primo turno esce dalla classifica: adesso se la giornata è già
        # calcolata, se no da solo appena lo è (advance_season_cups).
        from .knockout import advance_knockout
        return advance_knockout(competition)

    # Determine rounds: e.g. Quarti (8), Semifinali (4), Finale (2)
    stage_names = {2: "Finale", 4: "Semifinale", 8: "Quarti di finale", 16: "Ottavi di finale"}

    giornate = list(season.giornate.filter(number__gte=start_giornata).order_by("number"))
    g_pointer = 0

    created_fixtures = []
    current_teams = seeds
    round_count = bracket_size

    # Set up first round
    if g_pointer < len(giornate):
        g = giornate[g_pointer]
        stage_title = stage_names.get(round_count, f"Turno {round_count}")

        pairings = []
        for i in range(round_count // 2):
            h = current_teams[i]
            a = current_teams[round_count - 1 - i]
            if h is not None:
                pairings.append((h, a))

        for h_id, a_id in pairings:
            fix = Fixture.objects.create(
                giornata=g,
                competition=competition,
                stage=f"{stage_title}" + (" (Andata)" if two_legged else ""),
                home_id=h_id,
                away_id=a_id,
            )
            created_fixtures.append(fix)

            if two_legged and a_id is not None and (g_pointer + 1) < len(giornate):
                g_ret = giornate[g_pointer + 1]
                fix_ret = Fixture.objects.create(
                    giornata=g_ret,
                    competition=competition,
                    stage=f"{stage_title} (Ritorno)",
                    home_id=a_id,
                    away_id=h_id,
                )
                created_fixtures.append(fix_ret)

    return created_fixtures


@transaction.atomic
def setup_groups_knockout_competition(competition, team_ids=None, start_giornata=1, end_giornata=None):
    """Generate group stage fixtures for groups + playoff cup."""
    season = competition.season
    if not team_ids:
        team_ids = list(season.league.participants.values_list("id", flat=True)) if season.league else []

    if len(team_ids) < 4:
        return setup_round_robin_competition(competition, team_ids=team_ids, start_giornata=start_giornata, end_giornata=end_giornata)

    mid = len(team_ids) // 2
    group_a = team_ids[:mid]
    group_b = team_ids[mid:]

    competition.fixtures.all().delete()

    giornate_qs = season.giornate.filter(number__gte=start_giornata)
    if end_giornata:
        giornate_qs = giornate_qs.filter(number__lte=end_giornata)
    giornate = list(giornate_qs.order_by("number"))
    if not giornate:
        return []

    sched_a = generate_round_robin_schedule(group_a)
    sched_b = generate_round_robin_schedule(group_b)
    cycle_a = len(sched_a)
    cycle_b = len(sched_b)

    created_fixtures = []
    for g_idx, g in enumerate(giornate):
        # Girone A
        matches_a = sched_a[g_idx % cycle_a]
        inv_a = ((g_idx // cycle_a) + 1) % 2 == 0
        for h, a in matches_a:
            if inv_a and a is not None:
                h, a = a, h
            created_fixtures.append(Fixture.objects.create(
                giornata=g, competition=competition,
                stage=f"Girone A · Turno {g_idx + 1}", home_id=h, away_id=a,
            ))
        # Girone B
        matches_b = sched_b[g_idx % cycle_b]
        inv_b = ((g_idx // cycle_b) + 1) % 2 == 0
        for h, a in matches_b:
            if inv_b and a is not None:
                h, a = a, h
            created_fixtures.append(Fixture.objects.create(
                giornata=g, competition=competition,
                stage=f"Girone B · Turno {g_idx + 1}", home_id=h, away_id=a,
            ))

    return created_fixtures


@transaction.atomic
def setup_supercoppa(competition, home_id, away_id, giornata_num=1):
    """Set up a single head-to-head match for Supercoppa."""
    season = competition.season
    giornata = season.giornate.filter(number=giornata_num).first()
    if not giornata:
        giornata = Giornata.objects.create(season=season, number=giornata_num)

    competition.fixtures.all().delete()
    fix = Fixture.objects.create(
        giornata=giornata,
        competition=competition,
        stage="Finale Secca",
        home_id=home_id,
        away_id=away_id,
    )
    return [fix]


def compute_competition_standings(competition):
    """Compute and return standings/results data for any competition type."""
    kind = competition.kind

    if kind in (Competition.Type.ROUND_ROBIN, Competition.Type.SEASON_SPLIT):
        return _compute_round_robin_standings(competition)
    elif kind == Competition.Type.FORMULA_1:
        return _compute_formula_1_standings(competition)
    elif kind == Competition.Type.SURVIVAL:
        return _compute_survival_standings(competition)
    elif kind == Competition.Type.SWISS_LEAGUE:
        return _compute_swiss_league_standings(competition)
    elif kind == Competition.Type.FANTA_DAVIS:
        return _compute_fanta_davis_standings(competition)
    elif kind == Competition.Type.GROUPS_KNOCKOUT:
        return _compute_groups_standings(competition)
    elif kind == Competition.Type.TOTAL_POINTS:
        return _compute_total_points_standings(competition)
    elif kind == Competition.Type.BATTLE_ROYALE:
        return _compute_battle_royale_standings(competition)
    elif kind in (Competition.Type.KNOCKOUT, Competition.Type.SUPERCOPPA):
        return _compute_bracket_standings(competition)
    else:
        return _compute_round_robin_standings(competition)


F1_POINTS_SCALE = [25, 18, 15, 12, 10, 8, 6, 4, 2, 1]


def _compute_formula_1_standings(competition):
    """Standings based on Formula 1 Grand Prix points awarded in each matchday."""
    season = competition.season
    settings = competition.settings or {}
    start_g = int(settings.get("start_giornata", 1) or 1)
    end_g = int(settings.get("end_giornata", season.matchdays or 38) or (season.matchdays or 38))

    participants = list(season.league.participants.filter(is_active=True)) if season.league else []
    data_by_team = {
        p.id: {
            "team": p,
            "gp_points": 0,
            "wins": 0,
            "podiums": 0,
            "best_score": Decimal("0"),
            "total_fantapunti": Decimal("0"),
            "giornate_played": 0,
            "last_points": 0,
        }
        for p in participants
    }

    giornate = season.giornate.filter(
        number__gte=start_g,
        number__lte=end_g,
        status=Giornata.Status.SCORED,
    ).order_by("number")

    for g in giornate:
        scores = list(GiornataScore.objects.filter(giornata=g, participant_id__in=data_by_team.keys()).order_by("-total"))
        for rank, sc in enumerate(scores):
            team_data = data_by_team[sc.participant_id]
            team_data["total_fantapunti"] += sc.total
            team_data["giornate_played"] += 1
            if sc.total > team_data["best_score"]:
                team_data["best_score"] = sc.total

            pts = F1_POINTS_SCALE[rank] if rank < len(F1_POINTS_SCALE) else 0
            team_data["gp_points"] += pts
            team_data["last_points"] = pts
            if rank == 0:
                team_data["wins"] += 1
            if rank < 3:
                team_data["podiums"] += 1

    table = list(data_by_team.values())
    table.sort(key=lambda x: (x["gp_points"], x["wins"], x["podiums"], x["total_fantapunti"]), reverse=True)
    return {
        "kind": "formula_1",
        "standings": table,
        "scale": F1_POINTS_SCALE,
    }


def _compute_survival_standings(competition):
    """Survival Cup (L'Uomo Morto): lowest scoring alive team eliminated each matchday."""
    season = competition.season
    settings = competition.settings or {}
    start_g = int(settings.get("start_giornata", 1) or 1)
    end_g = int(settings.get("end_giornata", season.matchdays or 38) or (season.matchdays or 38))

    participants = list(season.league.participants.filter(is_active=True)) if season.league else []
    alive_ids = {p.id for p in participants}
    data_by_team = {
        p.id: {
            "team": p,
            "is_alive": True,
            "status_text": "In gara",
            "eliminated_at": None,
            "eliminated_score": None,
            "total_fantapunti": Decimal("0"),
            "giornate_survived": 0,
        }
        for p in participants
    }

    giornate = season.giornate.filter(
        number__gte=start_g,
        number__lte=end_g,
        status=Giornata.Status.SCORED,
    ).order_by("number")

    for g in giornate:
        scores = list(GiornataScore.objects.filter(giornata=g, participant_id__in=data_by_team.keys()))
        score_by_pid = {sc.participant_id: sc.total for sc in scores}

        for pid, sc_tot in score_by_pid.items():
            if pid in data_by_team:
                data_by_team[pid]["total_fantapunti"] += sc_tot

        if len(alive_ids) > 1:
            alive_scores = [(pid, score_by_pid.get(pid, Decimal("0"))) for pid in alive_ids]
            if alive_scores:
                alive_scores.sort(key=lambda x: x[1])
                lowest_pid, lowest_score = alive_scores[0]
                alive_ids.remove(lowest_pid)
                data_by_team[lowest_pid]["is_alive"] = False
                data_by_team[lowest_pid]["eliminated_at"] = g.number
                data_by_team[lowest_pid]["eliminated_score"] = lowest_score
                data_by_team[lowest_pid]["status_text"] = f"Eliminato G.{g.number}"

        for pid in alive_ids:
            data_by_team[pid]["giornate_survived"] += 1

    if len(alive_ids) == 1 and giornate.exists():
        winner_id = list(alive_ids)[0]
        data_by_team[winner_id]["status_text"] = "👑 Ultimo Sopravvissuto"

    table = list(data_by_team.values())
    table.sort(key=lambda x: (
        1 if x["is_alive"] else 0,
        x["eliminated_at"] or 999 if not x["is_alive"] else 0,
        x["total_fantapunti"]
    ), reverse=True)

    alive_count = len(alive_ids)
    return {
        "kind": "survival",
        "standings": table,
        "alive_count": alive_count,
        "eliminated_count": len(participants) - alive_count,
    }


def _compute_swiss_league_standings(competition):
    """Standings for Swiss League / UEFA-style single table with qualification tiers."""
    base = _compute_round_robin_standings(competition)
    standings = base.get("standings", [])
    for idx, row in enumerate(standings, 1):
        if idx <= 8:
            row["tier"] = "top8"
            row["tier_label"] = "Qualificazione Diretta (Top 8)"
        elif idx <= 24:
            row["tier"] = "playoff"
            row["tier_label"] = "Fase Play-off (9°-24°)"
        else:
            row["tier"] = "out"
            row["tier_label"] = "Eliminazione"
    return {
        "kind": "swiss_league",
        "standings": standings,
    }


def _compute_fanta_davis_standings(competition):
    """Standings for Fanta-Davis (Pairs / Doppio): groups participants in pairs."""
    base = _compute_round_robin_standings(competition)
    standings = base.get("standings", [])
    pairs = []
    for i in range(0, len(standings), 2):
        t1 = standings[i]
        t2 = standings[i + 1] if i + 1 < len(standings) else None
        pair_pts = t1["points"] + (t2["points"] if t2 else 0)
        pair_fantapunti = t1["total_fantapunti"] + (t2["total_fantapunti"] if t2 else Decimal("0"))
        pairs.append({
            "pair_name": f"{t1['team'].display_name} & {t2['team'].display_name}" if t2 else t1['team'].display_name,
            "team_1": t1["team"],
            "team_2": t2["team"] if t2 else None,
            "points": pair_pts,
            "total_fantapunti": pair_fantapunti,
            "t1_pts": t1["points"],
            "t2_pts": t2["points"] if t2 else 0,
        })
    pairs.sort(key=lambda x: (x["points"], x["total_fantapunti"]), reverse=True)
    return {
        "kind": "fanta_davis",
        "standings": standings,
        "pairs": pairs,
    }


def _compute_groups_standings(competition):
    """Standings for Groups + Knockout (Girone A e Girone B)."""
    fixtures = competition.fixtures.select_related("home", "away", "giornata")
    groups = {
        "Girone A": defaultdict(lambda: {"team": None, "played": 0, "won": 0, "drawn": 0, "lost": 0, "goals_for": 0, "goals_against": 0, "goal_diff": 0, "points": 0, "total_fantapunti": Decimal("0")}),
        "Girone B": defaultdict(lambda: {"team": None, "played": 0, "won": 0, "drawn": 0, "lost": 0, "goals_for": 0, "goals_against": 0, "goal_diff": 0, "points": 0, "total_fantapunti": Decimal("0")}),
    }

    for f in fixtures:
        gname = "Girone A" if "Girone A" in (f.stage or "") else ("Girone B" if "Girone B" in (f.stage or "") else None)
        if not gname:
            continue
        table_dict = groups[gname]
        if f.home:
            table_dict[f.home_id]["team"] = f.home
        if f.away:
            table_dict[f.away_id]["team"] = f.away
        if not is_final(f) or not f.away:
            continue
        h = table_dict[f.home_id]
        a = table_dict[f.away_id]
        h["played"] += 1
        a["played"] += 1
        h["goals_for"] += f.home_goals
        h["goals_against"] += f.away_goals
        a["goals_for"] += f.away_goals
        a["goals_against"] += f.home_goals
        h["points"] += f.home_points
        a["points"] += f.away_points
        if f.home_goals > f.away_goals:
            h["won"] += 1
            a["lost"] += 1
        elif f.home_goals < f.away_goals:
            a["won"] += 1
            h["lost"] += 1
        else:
            h["drawn"] += 1
            a["drawn"] += 1

    fantapunti = _fantapunti(competition, fixtures.filter(stage__startswith="Girone"))
    grouped_tables = {}
    for gname, table_dict in groups.items():
        tbl = []
        for tid, data in table_dict.items():
            if data["team"]:
                data["goal_diff"] = data["goals_for"] - data["goals_against"]
                tbl.append(data)
        tbl.sort(reverse=True, key=lambda x: scoring.table_key(
            competition.season.rules, x["points"], x["goal_diff"], x["goals_for"], x["goals_against"],
            fantapunti.get(x["team"].id, 0)))
        grouped_tables[gname] = tbl

    return {
        "kind": "groups_knockout",
        "groups": grouped_tables,
        "standings": grouped_tables.get("Girone A", []) + grouped_tables.get("Girone B", []),
    }


def _fantapunti(competition, fixtures):
    """``{squadra: fantapunti}`` nelle giornate giocate di ``fixtures``."""
    totals = defaultdict(Decimal)
    rows = (GiornataScore.objects.filter(giornata_id__in=list(fixtures.values_list("giornata_id", flat=True)))
            .exclude(giornata__status=Giornata.Status.LIVE))
    for pid, total in rows.values_list("participant_id", "total"):
        totals[pid] += total
    return totals


def penalties(competition):
    """Le penalità in classifica scritte dall'admin: ``[{"team", "points", "note"}]``."""
    return list((competition.settings or {}).get("penalties") or [])


def seed_cup(competition):
    """Coppa con ``seed_after``: le prime ``seed_teams`` del campionato dopo
    quella giornata, dalla prima all'ultima (1ª contro 8ª, 2ª contro 7ª…).
    None finché la giornata non è calcolata o il campionato non c'è."""
    from .matchday_view import main_competition

    settings = competition.settings or {}
    if settings.get("europe"):
        from .europa import seeds
        return seeds(competition)
    after = int(settings.get("seed_after") or 0)
    season = competition.season
    if not season.giornate.filter(number=after, status=Giornata.Status.SCORED).exists():
        return None
    championship = main_competition(season)
    if championship is None or championship.kind == Competition.Type.TOTAL_POINTS:
        return None
    championship.season = season
    rows = [r["team"].id for r in _compute_round_robin_standings(championship, up_to=after)["standings"]
            if r["played"] and r["team"].is_active]
    wanted = min(len(rows), int(settings.get("seed_teams") or 8))
    if wanted < 2:
        return None
    return rows[:2 ** int(math.log2(wanted))]


def _compute_round_robin_standings(competition, up_to=None):
    """Standings table for classic head-to-head fixtures."""
    fixtures = competition.fixtures.select_related("home", "away", "giornata")
    if up_to:
        fixtures = fixtures.filter(giornata__number__lte=up_to)
    teams = defaultdict(lambda: {
        "team": None, "played": 0, "won": 0, "drawn": 0, "lost": 0,
        "goals_for": 0, "goals_against": 0, "goal_diff": 0, "points": 0,
        "total_fantapunti": Decimal("0"), "results": [],
    })

    # Initialize all league participants
    if competition.season.league:
        enrolled = (competition.settings or {}).get("teams")
        for p in competition.season.league.participants.all():
            if enrolled and p.id not in enrolled:
                continue
            teams[p.id]["team"] = p

    # Collect fantapunti from matchdays associated with this competition
    giornate_ids = list(fixtures.values_list("giornata_id", flat=True).distinct())
    scores = (GiornataScore.objects.filter(giornata_id__in=giornate_ids)
              .exclude(giornata__status=Giornata.Status.LIVE).select_related("participant"))
    for sc in scores:
        if sc.participant_id in teams:
            teams[sc.participant_id]["total_fantapunti"] += sc.total

    for f in sorted(fixtures, key=lambda f: (f.giornata.number, f.id)):
        if not is_final(f) or not f.away:
            continue
        h = teams[f.home_id]
        a = teams[f.away_id]
        h["team"] = f.home
        a["team"] = f.away
        h["played"] += 1
        a["played"] += 1
        h["goals_for"] += f.home_goals
        h["goals_against"] += f.away_goals
        a["goals_for"] += f.away_goals
        a["goals_against"] += f.home_goals
        h["points"] += f.home_points
        a["points"] += f.away_points

        if f.home_goals > f.away_goals:
            h["won"] += 1
            a["lost"] += 1
            h["results"].append("V")
            a["results"].append("S")
        elif f.home_goals < f.away_goals:
            a["won"] += 1
            h["lost"] += 1
            h["results"].append("S")
            a["results"].append("V")
        else:
            h["drawn"] += 1
            a["drawn"] += 1
            h["results"].append("P")
            a["results"].append("P")

    table = []
    for tid, data in teams.items():
        if data["team"]:
            data["goal_diff"] = data["goals_for"] - data["goals_against"]
            data["form"] = data["results"][-6:]     # andamento: le ultime sei (V, P, S)
            table.append(data)

    for p in penalties(competition):
        for data in table:
            if data["team"].id == p["team"]:
                data["points"] -= p["points"]
                data["penalty"] = data.get("penalty", 0) + p["points"]
    table.sort(reverse=True, key=lambda x: scoring.table_key(
        competition.season.rules, x["points"], x["goal_diff"], x["goals_for"], x["goals_against"],
        x["total_fantapunti"]))
    return {"kind": "table", "standings": table}


def _compute_total_points_standings(competition):
    """Standings sorted purely by total fantapunti sum (Gran Premio / F1)."""
    season = competition.season
    settings = competition.settings or {}
    start_g = settings.get("start_giornata", 1)
    end_g = settings.get("end_giornata", season.matchdays)

    scores = GiornataScore.objects.filter(
        giornata__season=season,
        giornata__number__gte=start_g,
        giornata__number__lte=end_g,
    ).exclude(giornata__status=Giornata.Status.LIVE).select_related("participant", "giornata")

    totals = defaultdict(lambda: {"team": None, "total": Decimal("0"), "giornate_played": 0, "scores_list": []})
    if season.league:
        for p in season.league.participants.all():
            totals[p.id]["team"] = p

    for sc in scores:
        t = totals[sc.participant_id]
        t["team"] = sc.participant
        t["total"] += sc.total
        t["giornate_played"] += 1
        t["scores_list"].append({"giornata": sc.giornata.number, "total": sc.total})

    table = [d for d in totals.values() if d["team"]]
    table.sort(key=lambda x: x["total"], reverse=True)
    return {"kind": "points", "standings": table}


def _compute_battle_royale_standings(competition):
    """Aggregate standings for Battle Royale (cumulative across all matchdays)."""
    season = competition.season
    cum_standings = defaultdict(lambda: {
        "team": None, "battle_points": 0, "won": 0, "drawn": 0, "lost": 0,
        "total_fantapunti": Decimal("0")
    })

    if season.league:
        for p in season.league.participants.all():
            cum_standings[p.id]["team"] = p

    for g in season.giornate.filter(status=Giornata.Status.SCORED).order_by("number"):
        day_results = compute_coppa_italia_battle_royale(g)
        for res in day_results:
            pid = res.get("participant_id") or (res["participant"].id if "participant" in res else None)
            if pid and pid in cum_standings:
                c = cum_standings[pid]
                c["battle_points"] += res["battle_points"]
                c["total_fantapunti"] += res["fantapunti"]
                for key in ("won", "drawn", "lost"):
                    c[key] += res[key]

    table = [d for d in cum_standings.values() if d["team"]]
    table.sort(key=lambda x: (x["battle_points"], x["total_fantapunti"]), reverse=True)
    return {"kind": "battle_royale", "standings": table}


def _compute_bracket_standings(competition):
    """Match results and bracket structure for knockout and supercoppa."""
    fixtures = list(competition.fixtures.select_related("home", "away", "giornata").order_by("giornata__number", "id"))
    return {"kind": "bracket", "fixtures": fixtures}


def season_name(today=None):
    """«Stagione 2026/27»: the football season running on ``today`` (it turns in July)."""
    from django.utils import timezone
    today = today or timezone.localdate()
    start = today.year if today.month >= 7 else today.year - 1
    return f"Stagione {start}/{(start + 1) % 100:02d}"


def next_season_name(name, today=None):
    """«Stagione 2026/27» → «Stagione 2027/28»; any other name gets the
    football season running ``today``."""
    import re
    m = re.search(r"(\d{4})/(\d{2})\s*$", name or "")
    if m:
        start = int(m.group(1)) + 1
        return f"{name[:m.start()]}{start}/{(start + 1) % 100:02d}"
    return season_name(today)


def build_schedule(competition):
    """The calendar of a competition from its own settings (start/end
    giornata, andata e ritorno). Formats without a calendar (total points,
    Formula 1, …) and a Supercoppa without its two teams get none."""
    s = competition.settings or {}
    start = int(s.get("start_giornata") or 1)
    end = s.get("end_giornata") or None
    kind = competition.kind
    if kind in (Competition.Type.ROUND_ROBIN, Competition.Type.SEASON_SPLIT):
        return setup_round_robin_competition(competition, start_giornata=start, end_giornata=end)
    if kind == Competition.Type.KNOCKOUT:
        return setup_knockout_competition(competition, start_giornata=start, two_legged=bool(s.get("two_legged")))
    if kind == Competition.Type.GROUPS_KNOCKOUT:
        return setup_groups_knockout_competition(competition, start_giornata=start, end_giornata=end)
    return []


@transaction.atomic
def roll_season(league):
    """Close the league's current Season and open the next one.

    The old season stays as it is — giornate, scores, fixtures, standings —
    and becomes the league's history. The new one has fresh giornate, the same
    scoring rules and the same competitions (same names, formats and
    settings), their calendars drawn again for the teams active now.
    Returns the new Season (None when the league had none yet)."""
    old = Season.objects.select_for_update().filter(league=league, is_current=True).order_by("-id").first()
    if old is None:
        return None
    Season.objects.filter(league=league, is_current=True).update(is_current=False)
    new = Season.objects.create(
        league=league, name=next_season_name(old.name), matchdays=old.matchdays or 38,
        rules=dict(old.rules or {}), is_current=True,
    )
    Giornata.objects.bulk_create([Giornata(season=new, number=n) for n in range(1, new.matchdays + 1)])
    from . import europa
    eight = europa.qualified(league, new)
    for comp in old.competitions.filter(is_active=True).order_by("id"):
        if europa.part(comp) and len(eight) < europa.TEAMS:
            continue                    # le coppe europee si giocano in otto
        # Vincitrice e penalità sono dell'anno finito.
        clone = Competition.objects.create(season=new, name=comp.name, kind=comp.kind, settings={
            k: v for k, v in (comp.settings or {}).items() if k not in ("winner_id", "penalties")})
        if europa.part(clone) == "girone":          # si qualificano le prime 8 dell'anno finito
            clone.settings = {**clone.settings, "teams": eight}
            clone.save(update_fields=["settings"])
        build_schedule(clone)
    return new


@transaction.atomic
def ensure_league_season_and_competitions(league):
    """Ensure active Season, matchdays (1..38), and standard competitions exist for a league."""
    if not league:
        return None, []
    season, _ = Season.objects.get_or_create(
        league=league,
        is_current=True,
        defaults={"name": season_name(), "matchdays": 38}
    )
    if season.giornate.count() == 0:
        for num in range(1, (season.matchdays or 38) + 1):
            Giornata.objects.create(season=season, number=num)

    competitions = list(season.competitions.filter(is_active=True).order_by("id"))
    if not competitions and league.participants.count() >= 2:
        c1 = Competition.objects.create(
            season=season, name="Campionato 1vs1", kind=Competition.Type.ROUND_ROBIN
        )
        setup_round_robin_competition(c1)
        c2 = Competition.objects.create(
            season=season, name="Coppa Italia Battle Royale", kind=Competition.Type.BATTLE_ROYALE
        )
        c3 = Competition.objects.create(
            season=season, name="Gran Premio Punti", kind=Competition.Type.TOTAL_POINTS
        )
        competitions = [c1, c2, c3]

    return season, competitions


def get_fixture_details(fixture, viewer=None, manages=False):
    """Retrieve full match sheet details for a fixture:
    - Starters with votes, fantavoti, bonuses, subentri
    - Bench with votes, subbed-in flags
    - Defensive modifier, total fantapunti, converted goals
    - Scorers & cards list
    A lineup that ``viewer`` (a team) can't see yet comes back empty, ``hidden``.
    """
    giornata = fixture.giornata
    season = giornata.season
    rules = scoring.effective_rules(season.rules if season else None)
    perf_map = giornata_perf_map(giornata)
    pending = pending_ids(giornata)
    settings = (fixture.competition.settings or {}) if fixture.competition_id else {}
    try:
        home_bonus = float(settings.get("home_bonus") or 0)
    except (TypeError, ValueError):
        home_bonus = 0.0
    # «Perché questo voto» per i voti dell'algoritmo (None per le altre fonti).
    from .voto_algo import vote_why
    why_map = {pid: vote_why(detail, vote) for pid, detail, vote in
               PlayerPerformance.objects.filter(giornata=giornata, vote_detail__isnull=False)
               .values_list("player_id", "vote_detail", "vote")}

    def _team_detail(part, fx_total=None, fx_goals=None, bonus=0.0):
        if not part:
            return None
        if not lineup_visible(part, giornata, viewer, manages):
            return {"participant_id": part.id, "name": part.display_name, "hidden": True,
                    "total": None, "goals": 0, "modificatore": 0, "home_bonus": bonus,
                    "captain_id": None, "captain_bonus": 0, "subs_count": 0, "scorers": [],
                    "assists": [], "yellows": [], "reds": [], "starters": [], "bench": []}
        starters, bench = lineup_io(part, giornata=giornata)
        captain_id, vice_id = lineup_captains(part, giornata)
        res = scoring.score_lineup(starters, bench, perf_map, rules,
                                   captain_id=captain_id, vice_id=vice_id, pending=pending)

        player_ids = set()
        for l in res["lines"]:
            player_ids.add(l["id"])
            if l.get("sub_in"):
                player_ids.add(l["sub_in"])
        for b in bench:
            player_ids.add(b["id"])

        players_dict = {p.id: p for p in Player.objects.filter(id__in=player_ids)}

        detailed_starters = []
        scorers = []
        assists = []
        yellows = []
        reds = []

        for l in res["lines"]:
            starter_p = players_dict.get(l["id"])
            sub_p = players_dict.get(l.get("sub_in")) if l.get("sub_in") else None
            active_p = sub_p if sub_p else starter_p
            active_perf = perf_map.get(active_p.id if active_p else l["id"], {})

            goals = active_perf.get("goals", 0)
            ast = active_perf.get("assists", 0)
            yel = bool(active_perf.get("yellow", False))
            red = bool(active_perf.get("red", False))

            if active_p:
                if goals > 0:
                    scorers.append({"name": active_p.name, "goals": goals})
                if ast > 0:
                    assists.append({"name": active_p.name, "assists": ast})
                if yel:
                    yellows.append(active_p.name)
                if red:
                    reds.append(active_p.name)

            detailed_starters.append({
                "id": active_p.id if active_p else l["id"],
                "name": active_p.name if active_p else "Posto vuoto",
                "team": active_p.team if active_p else "",
                "role": l["role"],
                "vote": float(l["vote"]) if l["vote"] is not None else None,
                "fantavoto": float(l["fantavoto"]) if l["fantavoto"] is not None else None,
                "has_vote": l["has_vote"],
                "pending": l["pending"],
                "sub_wait": bool(l["sub_wait"]),
                "is_subbed": bool(sub_p),
                "starter_name": starter_p.name if starter_p else "un titolare ceduto",
                "why": why_map.get(active_p.id) if (active_p and l["has_vote"]) else None,
                "goals": goals,
                "assists": ast,
                "yellow": yel,
                "red": red,
            })

        subbed_in_pids = {l["sub_in"] for l in res["lines"] if l.get("sub_in")}
        detailed_bench = []
        for b in bench:
            bp = players_dict.get(b["id"])
            if not bp:
                continue
            b_perf = perf_map.get(b["id"], {})
            b_fv, b_has = scoring.player_fantavoto(b_perf, b["role"], rules)
            detailed_bench.append({
                "id": bp.id,
                "name": bp.name,
                "team": bp.team,
                "role": b["role"],
                "vote": float(b_perf.get("vote")) if b_perf.get("vote") is not None else None,
                "fantavoto": float(b_fv) if b_fv is not None else None,
                "has_vote": b_has,
                "pending": not b_has and b["id"] in pending,
                "subbed_in": b["id"] in subbed_in_pids,
                "why": why_map.get(bp.id) if b_has else None,
                "goals": b_perf.get("goals", 0),
                "assists": b_perf.get("assists", 0),
                "yellow": bool(b_perf.get("yellow", False)),
                "red": bool(b_perf.get("red", False)),
            })

        gs = GiornataScore.objects.filter(giornata=giornata, participant=part).first()
        total_val = float(gs.total) if gs else float(res["total"])
        goals_val = gs.goals if gs else res["goals"]
        # The match itself: the total with the home bonus and the goals it gave.
        if fixture.computed and fx_total is not None:
            total_val, goals_val = float(fx_total), fx_goals
        mod_val = float(gs.modificatore) if gs else float(res["modificatore"])

        return {
            "participant_id": part.id,
            "name": part.display_name,
            "total": total_val,
            "goals": goals_val,
            "modificatore": mod_val,
            "home_bonus": bonus,
            "captain_id": res["captain"]["id"],
            "captain_bonus": float(res["captain"]["bonus"]),
            "subs_count": res["subs"],
            "scorers": scorers,
            "assists": assists,
            "yellows": yellows,
            "reds": reds,
            "starters": detailed_starters,
            "bench": detailed_bench,
        }

    return {
        "fixture_id": fixture.id,
        "giornata": giornata.number,
        "stage": fixture.stage,
        "is_computed": fixture.computed,
        "status": giornata.status,
        "status_display": giornata.get_status_display(),
        "home": _team_detail(fixture.home, fixture.home_total, fixture.home_goals, home_bonus),
        "away": (_team_detail(fixture.away, fixture.away_total, fixture.away_goals)
                 if fixture.away else None),
    }


def get_competition_matchdays(competition, participant_id=None):
    """Retrieve full matchday-by-matchday schedule and results for any competition.

    Returns a list of dicts ordered by giornata number:
    - For Round Robin / Bracket / Knockout: match fixtures with teams, scores, fantavoti,
      defensive modifiers, scorers recap, and user highlight.
    - For Total Points: ranked managers with fantapunti, converted goals, and scorers per giornata.
    - For Battle Royale: matchday battle results, records, and head-to-head match details.
    """
    season = competition.season
    giornate = list(season.giornate.all().order_by("number"))
    matchdays = []

    kind = competition.kind

    if (
        kind in (Competition.Type.ROUND_ROBIN, Competition.Type.SEASON_SPLIT, Competition.Type.KNOCKOUT, Competition.Type.SUPERCOPPA)
        or competition.fixtures.exists()
    ):
        fixtures = list(
            competition.fixtures.select_related("home", "away", "giornata")
            .order_by("giornata__number", "id")
        )
        if fixtures:
            # Map of scores, modifiers, and substitutions
            g_ids = list({f.giornata_id for f in fixtures})
            scores = list(GiornataScore.objects.filter(giornata_id__in=g_ids))
            score_map = {}
            mod_map = {}
            subs_map = {}
            pids_by_g_team = {}
            for s in scores:
                key = (s.giornata_id, s.participant_id)
                score_map[key] = s.total
                mod_map[key] = s.modificatore
                bd = s.breakdown or {}
                subs_map[key] = bd.get("subs", 0)
                lines = bd.get("lines", [])
                contrib_pids = set()
                for l in lines:
                    if l.get("has_vote"):
                        contrib_pids.add(l.get("sub_in") or l.get("id"))
                pids_by_g_team[key] = contrib_pids

            goal_perfs = (
                PlayerPerformance.objects.filter(giornata_id__in=g_ids, goals__gt=0)
                .select_related("player")
            )
            goals_by_g_player = defaultdict(int)
            player_name_map = {}
            for gp in goal_perfs:
                goals_by_g_player[(gp.giornata_id, gp.player_id)] = gp.goals
                player_name_map[gp.player_id] = gp.player.name

            scorers_map = defaultdict(list)
            for (g_id, part_id), contrib_pids in pids_by_g_team.items():
                for pid in contrib_pids:
                    g_cnt = goals_by_g_player.get((g_id, pid), 0)
                    if g_cnt > 0:
                        p_name = player_name_map.get(pid, "Giocatore")
                        scorers_map[(g_id, part_id)].append({
                            "name": p_name,
                            "goals": g_cnt,
                        })

            grouped = defaultdict(list)
            for f in fixtures:
                h_key = (f.giornata_id, f.home_id)
                a_key = (f.giornata_id, f.away_id) if f.away_id else None

                f.home_score = score_map.get(h_key)
                f.away_score = score_map.get(a_key) if a_key else None
                f.home_mod = mod_map.get(h_key)
                f.away_mod = mod_map.get(a_key) if a_key else None
                f.home_subs = subs_map.get(h_key, 0)
                f.away_subs = subs_map.get(a_key, 0) if a_key else 0
                f.home_scorers = scorers_map.get(h_key, [])
                f.away_scorers = scorers_map.get(a_key, []) if a_key else []
                f.is_user_match = bool(participant_id and (f.home_id == participant_id or f.away_id == participant_id))
                grouped[f.giornata].append(f)

            for g in sorted(grouped.keys(), key=lambda x: x.number):
                fix_list = grouped[g]
                matchdays.append({
                    "giornata": g,
                    "kind": "fixtures",
                    "fixtures": fix_list,
                    "has_user_match": any(f.is_user_match for f in fix_list),
                    "is_scored": g.status == Giornata.Status.SCORED,
                    "is_live": g.status == Giornata.Status.LIVE,
                })
            return matchdays

    if kind == Competition.Type.TOTAL_POINTS:
        settings = competition.settings or {}
        start_g = settings.get("start_giornata", 1)
        end_g = settings.get("end_giornata", season.matchdays or 38)
        comp_giornate = [g for g in giornate if start_g <= g.number <= end_g]

        all_scores = list(
            GiornataScore.objects.filter(giornata__in=comp_giornate)
            .select_related("participant", "giornata")
        )
        scores_by_g = defaultdict(list)
        g_ids = [g.id for g in comp_giornate]

        goal_perfs = (
            PlayerPerformance.objects.filter(giornata_id__in=g_ids, goals__gt=0)
            .select_related("player")
        )
        goals_by_g_player = defaultdict(int)
        player_name_map = {}
        for gp in goal_perfs:
            goals_by_g_player[(gp.giornata_id, gp.player_id)] = gp.goals
            player_name_map[gp.player_id] = gp.player.name

        scorers_map = defaultdict(list)
        for s in all_scores:
            scores_by_g[s.giornata_id].append(s)
            bd = s.breakdown or {}
            lines = bd.get("lines", [])
            contrib_pids = set()
            for l in lines:
                if l.get("has_vote"):
                    contrib_pids.add(l.get("sub_in") or l.get("id"))
            for pid in contrib_pids:
                g_cnt = goals_by_g_player.get((s.giornata_id, pid), 0)
                if g_cnt > 0:
                    scorers_map[(s.giornata_id, s.participant_id)].append({
                        "name": player_name_map.get(pid, "Giocatore"),
                        "goals": g_cnt,
                    })

        for g in comp_giornate:
            day_scores = sorted(scores_by_g[g.id], key=lambda x: x.total, reverse=True)
            formatted_scores = []
            for rank, s in enumerate(day_scores, start=1):
                key = (s.giornata_id, s.participant_id)
                formatted_scores.append({
                    "rank": rank,
                    "participant": s.participant,
                    "total": s.total,
                    "goals": s.goals,
                    "modificatore": s.modificatore,
                    "scorers": scorers_map.get(key, []),
                    "is_user": bool(participant_id and s.participant_id == participant_id),
                })
            matchdays.append({
                "giornata": g,
                "kind": "points",
                "scores": formatted_scores,
                "is_scored": len(formatted_scores) > 0,
                "is_live": g.status == Giornata.Status.LIVE,
            })
        return matchdays

    if kind == Competition.Type.BATTLE_ROYALE:
        for g in giornate:
            if g.status == Giornata.Status.SCORED:
                day_res = compute_coppa_italia_battle_royale(g)
                for r in day_res:
                    r["is_user"] = bool(participant_id and r["participant"].id == participant_id)
                matchdays.append({
                    "giornata": g,
                    "kind": "battle_royale",
                    "results": day_res,
                    "is_scored": True,
                    "is_live": False,
                })
            else:
                matchdays.append({
                    "giornata": g,
                    "kind": "battle_royale",
                    "results": [],
                    "is_scored": False,
                    "is_live": g.status == Giornata.Status.LIVE,
                })
        return matchdays

    return matchdays


