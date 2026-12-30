"""I movimenti di un import delle rose: chi è arrivato e chi è partito.

Mercati, scambi e svincoli scrivono da sé la loro riga nel registro
(``RosterLog``). Un import delle rose, invece, sostituisce i proprietari e
basta: qui si confrontano prima e dopo, così anche un mercato fatto altrove
lascia la sua traccia in Mercato → Movimenti."""
from ..models import Participant, Player, RosterLog

IMPORT_NOTE = "Import rose"


def owners_now(league):
    """``{giocatore: squadra}`` prima dell'import."""
    return dict(Player.objects.filter(league=league, owner__isnull=False).values_list("id", "owner_id"))


def log_import(league, before, *, releases=True):
    """Scrive le differenze da ``before``. Il primo carico di una squadra vuota
    non è un movimento. I crediti restano a zero: il budget lo dice il file."""
    if league is None or not before:
        return 0
    had = set(before.values())
    teams = {t.id: t for t in Participant.objects.filter(league=league)}
    rows = []

    def add(team_id, player, action, note):
        team = teams.get(team_id)
        if team is not None:
            rows.append(RosterLog(participant=team, participant_name=team.display_name, player_name=player.name,
                                  player_role=player.role, action=action, by_admin=True, note=note[:200]))

    for p in Player.objects.filter(league=league).order_by("name"):
        old, new = before.get(p.id), p.owner_id
        if old == new:
            continue
        if old and (new or releases):
            to = f": va a {teams[new].display_name}" if new in teams else ""
            add(old, p, RosterLog.Action.ADMIN_RELEASE, IMPORT_NOTE + to)
        if new in had:
            frm = f": arriva da {teams[old].display_name}" if old in teams else ""
            add(new, p, RosterLog.Action.ADMIN_ASSIGN, IMPORT_NOTE + frm)
    RosterLog.objects.bulk_create(rows)
    return len(rows)
