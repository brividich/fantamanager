"""Formazioni da un testo incollato (o da un file): l'admin copia la pagina delle
formazioni di Fantapazz, un messaggio WhatsApp, un foglio, e qui si riconoscono
i giocatori dalle rose della lega.

Ogni giocatore sta in una rosa sola, quindi dice da sé di che squadra è: non
serve che il testo nomini le squadre, e due formazioni affiancate si separano da
sole. L'ordine è quello del testo: i primi undici (o quelli prima di «Panchina»)
sono titolari, gli altri la panchina. Niente viene indovinato: un nome incerto
resta fuori e lo si dice.
"""
import re
import unicodedata
from collections import defaultdict

from django.db import transaction

from ..models import Giornata, MatchdayFormation, Participant, Player
from .formation import (_is_mantra, _module_slots, _modules_for, _saved_lineup, _slot_accepts,
                        admin_save_matchday_formation, is_editable)
from .voti import _sheet_rows

MAX_TEXT = 200_000
MAX_LINES = 3000
BENCH = re.compile(r"\b(panchina|panchinari|riserve|a disposizione)\b", re.I)
# Le parole che stanno attorno ai nomi e non sono nomi.
NOISE = set("""titolari titolare formazione formazioni modulo capitano vice voto voti fantavoto totale giornata
    portiere portieri difensore difensori centrocampista centrocampisti attaccante attaccanti allenatore
    gol assist ammonito espulso entrato uscito subentrato sostituito casa fuori punti serie panchina
    panchinari riserve disposizione por dif cen cent att pt min""".split())
PARTICLES = {"de", "di", "da", "del", "della", "van", "von", "der", "den", "el", "al", "le", "la", "lo", "dos", "dal"}


def _plain(text):
    text = unicodedata.normalize("NFKD", str(text or ""))
    text = "".join(c for c in text if not unicodedata.combining(c)).lower()
    text = text.replace("ø", "o").replace("đ", "d").replace("ł", "l").replace("ß", "ss").replace("ı", "i")
    return re.sub(r"['’`´]", "", text)


def _words(text):
    """``[(parola, è un'iniziale)]``: «Martinez L.» → martinez, l (iniziale)."""
    text = re.sub(r"\.(?=\S)", ". ", _plain(text))
    out = []
    for raw in re.findall(r"[a-z0-9]+\.?", text):
        word = raw.rstrip(".")
        if word.isdigit():
            continue
        out.append((word, len(word) == 1 or (raw.endswith(".") and len(word) <= 3)))
    return out


def _fragments(line):
    """I pezzi di una riga che possono essere nomi: si taglia su colonne,
    virgole, trattini e numeri (i voti)."""
    line = re.sub(r"(?<![^\W_])\d+(?:[.,]\d+)?(?![^\W_])", "\t", line)
    return [p for p in re.split(r"[\t,;|/•·()\[\]:+*]|\s[-–—]\s|\s{2,}", line) if p.strip()]


class _Names:
    """L'indice dei nomi delle rose: chiave di parole → giocatori."""

    def __init__(self, owner_of):
        self.full, self.part = defaultdict(set), defaultdict(set)
        self.clubs = set()
        self.owner_of = owner_of
        for p in owner_of:
            words = _words(p.name)
            names = tuple(w for w, initial in words if not initial)
            p._names, p._initials = names, [w for w, initial in words if initial]
            self.clubs.update(w for w, _i in _words(p.team))
            if not names:
                self.full[tuple(w for w, _i in words)].add(p)
            elif len(names) == 1 or p._initials:
                self.part[names].add(p)
                if not p._initials:
                    self.full[names].add(p)
            if len(names) > 1:
                self.full[names].add(p)
                self.full[names[1:] + names[:1]].add(p)
                self.full[names[-1:] + names[:-1]].add(p)
                for part in (names[1:], names[:1], names[:-1], names[-1:]):
                    if not all(w in PARTICLES for w in part) and len("".join(part)) >= 3:
                        self.part[part].add(p)
        self.longest = max([len(k) for k in list(self.full) + list(self.part)] or [1])

    def _with_initial(self, players, key, initials):
        """Chi, fra ``players``, ha un nome che comincia con una delle iniziali."""
        rest = {p: [w for w in p._names if w not in key] + p._initials for p in players}
        return {p for p in players if any(w.startswith(i) or i.startswith(w) for w in rest[p] for i in initials)}

    def read(self, fragment):
        """``(trovati, incerti)``: i giocatori nell'ordine, e i nomi che non lo
        sono con le squadre possibili."""
        words = _words(fragment)
        found, unsure, i, stray = [], [], 0, []
        while i < len(words):
            hit = None
            for n in range(min(self.longest, len(words) - i), 0, -1):
                key = tuple(w for w, _ in words[i:i + n])
                near = [w for w, initial in words[max(0, i - 1):i] + words[i + n:i + n + 1] if initial]
                for index, sure in ((self.full, True), (self.part, False)):
                    players = index.get(key)
                    if not players:
                        continue
                    confirmed = self._with_initial(players, key, near)
                    # Un'iniziale con un'altra lettera: è un omonimo che non è in
                    # nessuna rosa. P, D, C, A possono essere il ruolo.
                    others = [w for w in near if w not in "pdca"]
                    if confirmed:
                        # «Lautaro Martinez» per chi in rosa è «Martinez L.».
                        players, sure = confirmed, True
                    elif others and not sure:
                        continue
                    elif others and sure and any(p._initials for p in players):
                        continue
                    hit = (n, players, sure)
                    break
                if hit:
                    break
            if hit is None:
                word, initial = words[i]
                if not initial and len(word) > 2 and word not in NOISE and word not in self.clubs:
                    stray.append(word)
                i += 1
                continue
            n, players, sure = hit
            found.append((players, sure, " ".join(w for w, _ in words[i:i + n])))
            i += n
        # Un cognome da solo accanto a una parola sconosciuta non basta:
        # «Lorenzo Insigne» non è Lorenzo Pellegrini. Vale se la parola è il
        # nome che in rosa è scritto con l'iniziale.
        out = []
        for players, sure, text in found:
            if stray and not sure:
                match = {p for p in players if any(s.startswith(i) for s in stray for i in p._initials)}
                if not match:
                    unsure.append((fragment.strip(), set()))
                    continue
                players = match
            if len(players) > 1:
                clubs = {w for w, _ in words}
                same = {p for p in players if clubs & {w for w, _ in _words(p.team)}}
                players = same or players
            out.append(players)
        if stray and not found:
            unsure.append((fragment.strip(), set()))
        return out, unsure


def _owners(league, giornata):
    """``{giocatore: squadra}``. Per una giornata già partita conta prima chi
    aveva il giocatore in quella formazione, poi la rosa di adesso."""
    teams = list(Participant.objects.filter(league=league, is_active=True).order_by("display_name"))
    owner = {}
    players = {}
    if not is_editable(giornata):
        ids = {}
        for mf in MatchdayFormation.objects.filter(giornata=giornata, participant__in=teams).select_related("participant"):
            for pid in list(mf.starter_ids or []) + list(mf.bench_ids or []):
                if pid:
                    ids[pid] = mf.participant
        for p in Player.objects.filter(league=league, id__in=ids):
            owner[p], players[p.id] = ids[p.id], p
    by_id = {t.id: t for t in teams}
    for p in Player.objects.filter(league=league, owner__in=teams, abroad_list=False):
        if p.id not in players:
            owner[p] = by_id[p.owner_id]
    return teams, owner


def text_from_file(content, filename):
    """Il testo di un file (.txt, .csv, .xlsx, .xls): una riga per riga, le celle
    separate da tabulazioni. ValueError se non si può leggere."""
    name = (filename or "").lower()
    if name.endswith(".txt"):
        return content.decode("utf-8-sig", errors="replace")
    if not name.endswith((".csv", ".xlsx", ".xlsm", ".xls")):
        raise ValueError("Questo tipo di file non si legge: usa .xlsx, .xls, .csv o .txt, oppure copia le formazioni e incollale nel riquadro.")
    try:
        rows = _sheet_rows(content, name)
    except Exception as exc:
        raise ValueError("Il file non si apre: riscaricalo, oppure copia le formazioni e incollale nel riquadro.") from exc
    return "\n".join("\t".join("" if c is None else str(c) for c in row) for row in rows)


def _place(team, starters):
    """``(modulo, undici posti)`` per i titolari riconosciuti, o None se nessun
    modulo li tiene tutti. Fra più moduli possibili (Mantra) vince quello che la
    squadra usa già."""
    is_mantra = _is_mantra(team)
    modules = _modules_for(is_mantra)
    mine = _saved_lineup(team)["module"]
    if mine in modules:
        modules = [mine] + [m for m in modules if m != mine]
    for module in modules:
        slots = _module_slots(module, is_mantra)
        if len(slots) != len(starters):
            continue
        seat = {}

        def fit(k, tried):
            for i, slot in enumerate(slots):
                if i in tried or not _slot_accepts(slot, starters[k], is_mantra):
                    continue
                tried.add(i)
                if i not in seat or fit(seat[i], tried):
                    seat[i] = k
                    return True
            return False

        if all(fit(k, set()) for k in range(len(starters))):
            if not is_mantra:           # nel Classic i posti di un reparto seguono il testo
                order = sorted(range(len(starters)), key=lambda k: ("PDCA".find(starters[k].role), k))
                return module, [starters[k] for k in order]
            return module, [starters[seat[i]] for i in range(len(slots))]
    return None


def read_lineups(league, giornata, text):
    """L'anteprima: ``{"rows": [...], "unknown": [...], "found": n}``.

    Ogni riga ha ``team``, ``module``, ``starters`` e ``bench`` (giocatori),
    ``problem`` (cosa non va e cosa fare, vuoto se si può salvare)."""
    teams, owner = _owners(league, giornata)
    names = _Names(owner)
    team_names = {_plain(t.display_name).strip() for t in teams}
    lineups = {t.id: {"team": t, "starters": [], "bench": [], "marked": False, "unsure": []} for t in teams}
    seen, unknown, waiting = set(), [], []

    def put(player):
        if player.id in seen:
            return
        seen.add(player.id)
        row = lineups[owner[player].id]
        row["bench" if row["marked"] or len(row["starters"]) >= 11 else "starters"].append(player)

    for line in str(text or "")[:MAX_TEXT].splitlines()[:MAX_LINES]:
        if _plain(line).strip() in team_names:
            continue
        for fragment in _fragments(line):
            if BENCH.search(fragment):
                # Chi è già comparso passa alla panchina; una squadra che arriva
                # dopo comincia dai suoi titolari.
                for row in lineups.values():
                    if row["starters"]:
                        row["marked"] = True
            if _plain(fragment).strip() in team_names:
                continue
            found, unsure = names.read(fragment)
            for label, _p in unsure:
                if label not in unknown:
                    unknown.append(label)
            for players in found:
                if len(players) == 1:
                    put(next(iter(players)))
                else:
                    waiting.append((fragment.strip(), players))

    for label, players in waiting:
        # Un nome che vale per più giocatori: è una squadra fra quelle, e va
        # detto lì, perché senza di lui i titolari slittano.
        left = [p for p in players if p.id not in seen and (lineups[owner[p].id]["starters"])]
        for p in left:
            row = lineups[owner[p].id]
            note = f"{label} ({p.name})"
            if note not in row["unsure"]:
                row["unsure"].append(note)

    rows = []
    for t in teams:
        row = lineups[t.id]
        n = len(row["starters"])
        row["module"], problem = "", ""
        if not n:
            row["state"] = "none"
            row["problem"] = ""
            rows.append(row)
            continue
        if row["unsure"]:
            problem = ("Nome che vale per più giocatori: " + ", ".join(row["unsure"])
                       + ". Nel testo scrivilo col nome intero, poi premi «Controlla».")
        elif n < 11:
            problem = (f"Riconosciuti {n} titolari su 11: guarda i nomi non riconosciuti qui sotto, "
                       "correggili nel testo e premi «Controlla».")
        else:
            placed = _place(t, row["starters"])
            if placed is None:
                roles = [sum(1 for p in row["starters"] if p.role == r) for r in "PDCA"]
                problem = (f"Con {roles[0]} portieri e {roles[1]}-{roles[2]}-{roles[3]} non c'è un modulo valido: "
                           "manca un titolare o ce n'è uno di troppo. Correggi il testo, o schiera a mano.")
            else:
                row["module"], row["starters"] = placed
        row["problem"] = problem
        row["state"] = "problem" if problem else "ready"
        rows.append(row)
    return {"rows": rows, "unknown": unknown[:60], "found": len(seen),
            "ready": [r for r in rows if r["state"] == "ready"]}


@transaction.atomic
def save_lineups(league, giornata, text, team_ids):
    """Salva per questa giornata le formazioni complete delle squadre scelte.
    Ritorna ``(squadre salvate, punteggi ricalcolati)``."""
    chosen = {str(t) for t in team_ids}
    saved = []
    for row in read_lineups(league, giornata, text)["ready"]:
        team = row["team"]
        if str(team.id) not in chosen:
            continue
        before = _saved_lineup(team, giornata)
        admin_save_matchday_formation(
            team, giornata, row["module"], [p.id for p in row["starters"]], [p.id for p in row["bench"]],
            captain=before["captain_id"], vice=before["vice_id"],
            recompute=False, fill_bench=not row["bench"])
        saved.append(team)
    recomputed = False
    if saved and giornata.status in (Giornata.Status.LIVE, Giornata.Status.SCORED) and giornata.performances.exists():
        from .scoring import compute_giornata
        compute_giornata(giornata, mark_scored=(giornata.status == Giornata.Status.SCORED))
        recomputed = True
    return saved, recomputed
