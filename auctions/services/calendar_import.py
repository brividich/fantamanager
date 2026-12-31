"""Carica calendario: dal testo incollato (la pagina «Calendario» di Fantapazz, un
foglio, un messaggio) alle partite di un campionato.

Il testo ha «Giornata N» e sotto le squadre a coppie, in casa la prima. Le
squadre si riconoscono dal nome senza badare a maiuscole, accenti, spazi e
punteggiatura. Una giornata entra solo se è completa: ogni squadra una volta.
Dove la pagina porta anche totali e gol (le giornate già giocate) si possono
caricare come punteggi a mano: i voti, se arrivano dopo, li sostituiscono.
"""
import re
from decimal import Decimal

from django.db import transaction

from ..models import Competition, Fixture, Giornata, GiornataScore
from .lineup_import import MAX_LINES, MAX_TEXT, _plain
from .scoring import _resolve_fixtures, set_manual_scores

HEADER = re.compile(r"\b(?:giornata|turno)\s*(?:n[.°]?\s*)?(\d{1,2})\b|\b(\d{1,2})\s*[ªa°^.]?\s*(?:giornata|turno)\b")
SERIE_A = re.compile(r"serie\s*a")
TOTAL = re.compile(r"^\d{1,3}(?:[.,]\d{1,2})?$")
SCORE = re.compile(r"^(\d{1,2})\s*[-–:]\s*(\d{1,2})$")
NOT_A_NAME = re.compile(r"^(?:\d{1,2}[/ .-]\S+(?:[/ .-]\d{2,4})?|(?:lun|mar|mer|gio|ven|sab|dom)\w*\b.*\d.*|"
                        r"[^a-z]*|vs?|riposa|casa|trasferta|risultato|tabellino|dettagli?|calendario)\s*:?$")
KINDS = (Competition.Type.ROUND_ROBIN, Competition.Type.SEASON_SPLIT)


def importable(season):
    """I campionati a scontri diretti della stagione, il principale per primo."""
    from .matchday_view import main_competition
    comps = [c for c in season.competitions.filter(kind__in=KINDS).order_by("id") if not (c.settings or {}).get("europe")]
    main = main_competition(season)
    return sorted(comps, key=lambda c: (main is None or c.id != main.id, c.id))


def enrolled(competition):
    teams = competition.season.league.participants.filter(is_active=True).order_by("display_name")
    ids = (competition.settings or {}).get("teams")
    return list(teams.filter(id__in=ids) if ids else teams)


def _team_pattern(teams):
    """``(espressione, {chiave: squadra})``; i nomi più lunghi per primi."""
    keys = {}
    for t in teams:
        key = re.sub(r"[^a-z0-9]", "", _plain(t.display_name))
        if key:
            keys.setdefault(key, t)
    if not keys:
        return None, keys
    alt = "|".join(r"[^a-z0-9]*".join(k) for k in sorted(keys, key=len, reverse=True))
    return re.compile(rf"(?<![a-z0-9])(?:{alt})(?![a-z0-9])"), keys


def _read(text, teams):
    """``{numero: {"teams": [...], "totals": {i: totale}, "goals": [(a, b)], "unknown": [...]}}``."""
    pattern, keys = _team_pattern(teams)
    days, columns = {}, []                      # columns: [(colonna, giornata)] dell'ultima riga di titoli
    if pattern is None:
        return days
    for line in str(text or "")[:MAX_TEXT].splitlines()[:MAX_LINES * 2]:
        cells = [_plain(c).strip() for c in line.split("\t")]
        heads = []
        for col, cell in enumerate(cells):
            hit = HEADER.search(cell)
            # «Giornata 1 (3ª giornata di Serie A)»: conta la prima, quella della lega.
            if hit and not SERIE_A.match(cell):
                heads.append((col, int(hit.group(1) or hit.group(2))))
                cells[col] = HEADER.sub(" ", cell) if pattern.search(cell) else ""
        if heads:
            columns = heads
        if not columns:
            continue
        for col, cell in enumerate(cells):
            if not cell:
                continue
            # Due giornate affiancate in un foglio: vale il titolo della colonna.
            number = next((n for c, n in reversed(columns) if c <= col), columns[0][1])
            day = days.setdefault(number, {"teams": [], "totals": {}, "goals": [], "unknown": []})
            if len(day["teams"]) >= len(teams) and pattern.search(cell):
                continue                        # la giornata è piena: sotto c'è altro (la classifica)
            found = [keys[re.sub(r"[^a-z0-9]", "", m.group(0))] for m in pattern.finditer(cell)]
            if found:
                day["teams"] += found
            elif TOTAL.match(cell):
                if day["teams"]:
                    day["totals"].setdefault(len(day["teams"]) - 1, Decimal(cell.replace(",", ".")))
            elif SCORE.match(cell):
                day["goals"].append(tuple(int(x) for x in SCORE.match(cell).groups()))
            elif not NOT_A_NAME.match(cell) and len(day["teams"]) < len(teams):
                day["unknown"].append(line.split("\t")[col].strip()[:60])
    return {n: d for n, d in days.items() if d["teams"] or d["unknown"]}


def read_calendar(competition, text):
    """L'anteprima: ``{"rows", "ready", "played", "missing", "tail"}``. Ogni riga ha
    ``number``, ``giornata``, ``pairs``, ``results`` e ``problem``."""
    teams = enrolled(competition)
    giornate = {g.number: g for g in competition.season.giornate.all()}
    scored = set(GiornataScore.objects.filter(giornata__season=competition.season).values_list("giornata_id", flat=True))
    rows = []
    for number, day in sorted(_read(text, teams).items()):
        got, giornata = day["teams"], giornate.get(number)
        absent = [t for t in teams if t not in got]
        twice = sorted({t.display_name for t in got if got.count(t) > 1})
        pairs = [(got[i], got[i + 1] if i + 1 < len(got) else None) for i in range(0, len(got), 2)]
        problem = ""
        if giornata is None:
            problem = f"La stagione ha {len(giornate)} giornate: questa non c'è."
        elif day["unknown"] and absent:
            problem = ("Non riconosco " + ", ".join(day["unknown"][:4]) + ". Mancano "
                       + ", ".join(t.display_name for t in absent)
                       + ": scrivi il nome come nella pagina Squadre e premi di nuovo «Controlla».")
        elif twice:
            problem = ", ".join(twice) + " compare due volte: correggi il testo e premi di nuovo «Controlla»."
        elif len(absent) == 1 and len(teams) % 2:
            pairs = [p for p in pairs if p[1]] + [(absent[0], None)]            # riposa
        elif len(absent) == len(teams) % 2 == 0 and len(got) == len(teams):
            pass
        elif not absent and len(teams) % 2 and pairs and pairs[-1][1] is None:
            pass                                                                # chi riposa è scritto da solo in fondo
        else:
            problem = ("Mancano " + ", ".join(t.display_name for t in absent)
                       + ": aggiungi la partita nel testo e premi di nuovo «Controlla».")
        games = [p for p in pairs if p[1]]
        results = None
        if not problem and len(day["goals"]) == len(games) and all(i in day["totals"] for i in range(2 * len(games))):
            results = {}
            for i, (home, away) in enumerate(games):
                results[home] = (day["totals"][2 * i], day["goals"][i][0])
                results[away] = (day["totals"][2 * i + 1], day["goals"][i][1])
        rows.append({
            "number": number, "giornata": giornata, "problem": problem, "results": results,
            "pairs": [{"home": h, "away": a, "home_result": (results or {}).get(h), "away_result": (results or {}).get(a)}
                      for h, a in pairs],
            "has_scores": giornata is not None and giornata.id in scored,
        })
    ready = [r for r in rows if not r["problem"]]
    numbers = {r["number"] for r in ready}
    missing = [n for n, g in sorted(giornate.items()) if n not in numbers and competition.fixtures.filter(giornata=g).exists()]
    return {"rows": rows, "ready": ready, "missing": missing,
            "played": [r for r in ready if r["results"] and not r["has_scores"]],
            # Mancano solo le ultime: il campionato finisce prima della Serie A.
            "tail": bool(missing and numbers and len(numbers) > 1 and min(missing) > max(numbers))}


@transaction.atomic
def save_calendar(competition, text, *, results=False, clear_rest=False):
    """Le giornate complete del testo prendono il posto delle partite di quelle
    giornate. ``results``: scrive anche totali e gol dove non ce ne sono ancora;
    ``clear_rest``: toglie le partite delle giornate che nel testo non ci sono (mai
    quelle già giocate). Ritorna ``{"days", "fixtures", "results"}``."""
    report = read_calendar(competition, text)
    done = {"days": 0, "fixtures": 0, "results": 0}
    for row in report["ready"]:
        giornata = row["giornata"]
        competition.fixtures.filter(giornata=giornata).delete()
        Fixture.objects.bulk_create([
            Fixture(giornata=giornata, competition=competition, stage=f"Turno {row['number']}", home=p["home"], away=p["away"])
            for p in row["pairs"]])
        done["days"] += 1
        done["fixtures"] += sum(1 for p in row["pairs"] if p["away"])
    if clear_rest and report["ready"]:
        competition.fixtures.filter(giornata__number__in=report["missing"]).exclude(
            giornata__status__in=(Giornata.Status.LIVE, Giornata.Status.SCORED)).delete()
        # Anche «Rigenera» e la stagione dopo restano su queste giornate.
        competition.settings = {**(competition.settings or {}), "end_giornata": max(r["number"] for r in report["ready"])}
        competition.save(update_fields=["settings"])
    played = {r["number"] for r in report["played"]} if results else set()
    for row in report["ready"]:
        if row["number"] in played:
            set_manual_scores(row["giornata"], row["results"])
            done["results"] += 1
        elif row["has_scores"]:
            _resolve_fixtures(row["giornata"])
    return done


def calendar_text(competition):
    """Il calendario di adesso come testo, da correggere a mano e ricaricare."""
    lines, number = [], None
    for fx in competition.fixtures.select_related("giornata", "home", "away").order_by("giornata__number", "id"):
        if fx.giornata.number != number:
            number = fx.giornata.number
            lines.append(f"Giornata {number}")
        lines.append(f"{fx.home.display_name}\t-\t{fx.away.display_name}" if fx.away else fx.home.display_name)
    return "\n".join(lines)
