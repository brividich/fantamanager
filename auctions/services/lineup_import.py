"""Formazioni da un testo incollato (o da un file): l'admin copia la pagina delle
formazioni di Fantapazz, un messaggio WhatsApp, un foglio, e qui si riconoscono
i giocatori dalle rose della lega.

Ogni giocatore sta in una rosa sola, quindi dice da sé di che squadra è: non
serve che il testo nomini le squadre, e due formazioni affiancate si separano da
sole. L'ordine è quello del testo: i primi undici (o quelli prima di «Panchina»)
sono titolari, gli altri la panchina. Niente viene indovinato: un nome incerto
resta fuori e lo si dice.

La pagina della partita di Fantapazz si copia sempre allo stesso modo: ruolo,
nome, partita («Rom-Mon») e voto su righe diverse, una squadra dopo l'altra. Lì
(``_blocks``) ruolo e partita distinguono gli omonimi e si sa a quale squadra
manca un giocatore. Chi quel giorno era in rosa e oggi no (ceduto, svincolato) si
trova nel resto del listone e vale per quella giornata (``former``). I gol e gli assist nel testo non ci sono: arrivano dai voti.
"""
import re
import unicodedata
from collections import defaultdict

from django.db import transaction

from .. import mantra
from ..models import Giornata, MatchdayFormation, Participant, Player, RosterLog
from .formation import (_is_mantra, _module_slots, _modules_for, _saved_lineup, _slot_accepts,
                        admin_save_matchday_formation, is_editable)
from .voti import _sheet_rows

MATCH = re.compile(r"^[A-Za-z]{3}\s*-\s*[A-Za-z]{3}$")
ROLE = re.compile(r"^(?:Por|[A-Z][a-z]?)(?:\s*[;,/ ]\s*[A-Z][a-z]?)*$")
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


def _blocks(text):
    """Le formazioni nel formato di Fantapazz: ``[{"starters": [...], "bench":
    [...]}]`` con ``(ruolo, nome, partita)``; vuoto se il testo è fatto diverso."""
    lines = [ln.strip() for ln in text.replace("\t", "\n").splitlines() if ln.strip()][:MAX_LINES * 4]
    blocks, part = [], "starters"
    for i, line in enumerate(lines):
        if line.lower() == "titolari":
            blocks.append({"starters": [], "bench": []})
            part = "starters"
        elif BENCH.fullmatch(line):
            part = "bench"
        elif i + 2 < len(lines) and ROLE.match(line) and MATCH.match(lines[i + 2]):
            if not blocks:
                blocks.append({"starters": [], "bench": []})
            blocks[-1][part].append((line, lines[i + 1], lines[i + 2]))
    return blocks if sum(len(b["starters"]) for b in blocks) >= 8 else []


def _plays_for(player, clubs):
    return any(_plain(player.team).replace(" ", "").startswith(c) for c in clubs)


def _narrow(players, role, match):
    """Fra gli omonimi, chi ha il ruolo e il club della riga (se qualcuno li ha)."""
    clubs = [_plain(c).strip() for c in match.split("-")]
    for test in (lambda p: _plays_for(p, clubs),
                 lambda p: p.role == role[0] or role in p.role_list):
        players = {p for p in players if test(p)} or players
    return players


def _former(names, team, name, role, match, left):
    """``(giocatori, sicuro)``: chi, fuori dalla rosa di oggi, porta quel nome e
    ruolo: a quel tempo giocava per ``team``. È sicuro se ha il club della riga o
    se i movimenti (``left``) dicono che è passato di lì; se no ha cambiato club,
    o è un omonimo: lo conferma l'admin."""
    clubs = [_plain(c).strip() for c in match.split("-")]
    found, _unsure = names.read(name)
    players = set.intersection(*found) if found else set()
    players = {p for p in players if (p.owner_id != team.id or p.abroad_list)
               and (p.role == role[0] or role in p.role_list)}
    for sure in (lambda p: _plays_for(p, clubs), lambda p: (team.id, p.name) in left,
                 lambda p: not p.in_listone and not p.team):        # già confermato in un'altra giornata
        if any(sure(p) for p in players):
            return {p for p in players if sure(p)}, True
    return players, False


def _absent(league, name, role):
    """Chi non è più da nessuna parte: un giocatore fuori listone, da salvare
    solo se l'admin conferma che non è scritto in un altro modo. Il club resta
    vuoto: la riga dice la partita, non da che parte stava."""
    code = re.split(r"[;,/ ]+", role)[0]
    classic = code if code in "PDCA" else mantra.ROLES.get(code, ("", "", "A"))[2]
    return Player(league=league, name=name[:120], role=classic, in_listone=False,
                  mantra_roles=role if league.is_mantra else "")


def _read_block(block, names, owner, everyone, left):
    """Riconosce un blocco: la squadra è quella della maggioranza dei suoi
    giocatori; chi non torna finisce in ``missing`` col perché."""
    picked = {}
    for entry in block["starters"] + block["bench"]:
        role, name, match = entry
        found, _unsure = names.read(name)
        players = set.intersection(*found) if found else set()
        picked[entry] = _narrow(players, role, match)
    votes = defaultdict(int)
    for players in picked.values():
        if len(players) == 1:
            votes[owner[next(iter(players))]] += 1
    if not votes:
        return None, {}, {}
    team = max(votes, key=votes.get)
    mine = [p for p in owner if owner[p] == team]
    out, missing, used = {"starters": [], "bench": [], "former": [], "doubtful": [], "absent": []}, {"starters": [], "bench": []}, set()
    for part in ("starters", "bench"):
        for entry in block[part]:
            role, name, match = entry
            clubs = [_plain(c).strip() for c in match.split("-")]
            players = {p for p in picked[entry] if owner[p] == team and p.id not in used}
            if not any(_plays_for(p, clubs) for p in players):
                # Scritto in un altro modo, o un omonimo di un altro club: nella
                # sua rosa stesso cognome, ruolo e club.
                words = {w for w, initial in _words(name) if not initial and len(w) > 2}
                players = {p for p in mine if p.id not in used and words & set(p._names) and p.role == role[0]
                           and _plays_for(p, clubs)} or players
                if not any(_plays_for(p, clubs) for p in players):
                    # Oggi non c'è, ma quel giorno sì. Se in rosa c'è anche un
                    # omonimo di un altro club, non si sceglie.
                    gone, sure = _former(everyone, team, name, role, match, left)
                    gone = {p for p in gone if p.id not in used}
                    if len(gone) == 1 and not players:
                        out["former" if sure else "doubtful"] += gone
                    if sure or not players:
                        players = players | gone
                    if not players and not picked[entry]:
                        player = _absent(team.league, name, role)
                        out["absent"].append(player)
                        out[part].append(player)
                        continue
            if len(players) == 1:
                player = next(iter(players))
                used.add(player.id)
                out[part].append(player)
                continue
            other = {owner[p].display_name for p in picked[entry] if owner[p] != team}
            why = ("più giocatori con questo nome" if players else
                   f"è nella rosa di {', '.join(sorted(other))}" if other else "non è nel listone con questo nome, ruolo e club")
            missing[part].append(f"{name} ({match}): {why}")
    return team, out, missing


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
    everyone, left = None, set()
    team_names = {_plain(t.display_name).strip() for t in teams}
    lineups = {t.id: {"team": t, "starters": [], "bench": [], "marked": False, "unsure": []} for t in teams}
    seen, unknown, waiting = set(), [], []
    text = str(text or "")[:MAX_TEXT]
    blocks = _blocks(text)
    for block in blocks:
        if everyone is None:
            everyone = _Names(dict.fromkeys(Player.objects.filter(league=league).select_related("owner")))
            left = set(RosterLog.objects.filter(participant__in=teams).values_list("participant_id", "player_name"))
        team, found, missing = _read_block(block, names, owner, everyone, left)
        if team is None:
            unknown.append(", ".join(name for _r, name, _m in block["starters"]))
            continue
        row = lineups[team.id]
        if row["starters"]:
            continue                    # la stessa squadra due volte: vale la prima
        row.update(found, missing=missing)
        seen.update(p.id for p in found["starters"] + found["bench"] if p.id)

    def put(player):
        if player.id in seen:
            return
        seen.add(player.id)
        row = lineups[owner[player].id]
        row["bench" if row["marked"] or len(row["starters"]) >= 11 else "starters"].append(player)

    for line in ([] if blocks else text.splitlines()[:MAX_LINES]):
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
        missing = row.get("missing") or {}
        row["note"] = ("In panchina non trovo " + "; ".join(missing["bench"]) + "."
                       if missing.get("bench") else "")
        if row.get("former"):
            row["note"] = ("Oggi non in rosa, ma quel giorno sì: " + ", ".join(
                p.name + (f" (ora di {p.owner.display_name})" if p.owner and p.owner_id != t.id else "")
                for p in row["former"]) + ". " + row["note"]).strip()
        # Da confermare: la riga arriva senza la spunta, col perché.
        row["confirm"] = ""
        if row.get("doubtful"):
            row["confirm"] += ("Oggi ha un altro club: " + ", ".join(
                f"{p.name} ({p.team or 'senza club'})" for p in row["doubtful"]) + ". Se è lui, metti la spunta. ")
        if row.get("absent"):
            row["confirm"] += ("Nel listone non c'è: " + ", ".join(p.name for p in row["absent"])
                               + ". Se è uscito dalla Serie A metti la spunta: resta fuori listone, solo per lo storico. "
                               "Se nel listone è scritto in un altro modo, correggi il testo.")
        if missing.get("starters"):
            problem = ("Non trovo " + "; ".join(missing["starters"]) + ". Correggilo in Calciatori, Listone (o qui nel testo) "
                       "e premi di nuovo «Controlla», oppure schiera a mano.")
        elif row["unsure"]:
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
    Ritorna ``(squadre salvate, punteggi ricalcolati)``. Chi non è più nel
    listone (``absent``, confermato dalla spunta) si crea fuori listone."""
    chosen = {str(t) for t in team_ids}
    saved = []
    for row in read_lineups(league, giornata, text)["ready"]:
        team = row["team"]
        if str(team.id) not in chosen:
            continue
        for p in row.get("absent", ()):
            # Lo stesso giocatore in due squadre dello stesso testo è uno solo.
            twin = Player.objects.filter(league=league, name=p.name, role=p.role, in_listone=False, owner=None).first()
            if twin is not None:
                p.pk = twin.pk
            else:
                p.save()
        before = _saved_lineup(team, giornata)
        admin_save_matchday_formation(
            team, giornata, row["module"], [p.id for p in row["starters"]], [p.id for p in row["bench"]],
            captain=before["captain_id"], vice=before["vice_id"],
            recompute=False, fill_bench=not row["bench"], former=[
                p for part in ("former", "doubtful", "absent") for p in row.get(part, ())])
        saved.append(team)
    recomputed = False
    if saved and giornata.status in (Giornata.Status.LIVE, Giornata.Status.SCORED) and giornata.performances.exists():
        from .scoring import compute_giornata
        compute_giornata(giornata, mark_scored=(giornata.status == Giornata.Status.SCORED))
        recomputed = True
    return saved, recomputed
