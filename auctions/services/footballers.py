"""Anagrafica comune dei calciatori: aggiornata da API-Football, collegata ai listoni.

L'anagrafica (:class:`Footballer`) è una sola per tutto FantaManager: si
aggiorna con una richiesta per club di Serie A (``/players/squads``, che non
dipende dalla stagione e quindi va bene anche col piano gratuito) e ogni lega
vi collega i giocatori del proprio listone. Il collegamento è per club e nome
("Martinez L." dell'Inter è "Lautaro Martínez" dell'Inter); nei casi dubbi
non si collega nulla, meglio un giocatore senza scheda che quella sbagliata.
"""
import logging
from decimal import Decimal
import threading
import time
from datetime import timedelta

from django.core.cache import cache
from django.db import connection
from django.db.models import F, Q
from django.utils import timezone

from ..models import Footballer, MatchdayFormation, Player
from ..providers.apifootball import _ascii
from ..providers import importers
from .sala import ensure_unlocked as _sala_guard

logger = logging.getLogger("auctions.footballers")

SYNC_KEY = "footballers:sync"
SYNC_STALE = timedelta(minutes=30)
_sync_lock = threading.Lock()
_sync_running = set()


# --- Aggiornamento da API-Football --------------------------------------------------

def _clubs(af, get, sleep, report):
    """[(id, nome, logo)] dei club da scaricare e se l'elenco è quello ufficiale."""
    teams = af.paced(af.serie_a_teams, get=get, sleep=sleep)
    if teams:
        return teams, True
    # Il piano non concede l'elenco della Serie A: si riconoscono i club
    # dalle squadre dei listoni delle leghe.
    # Le leghe di prova hanno club inventati o vecchi: non contano.
    names = sorted(set(Player.objects.exclude(team="").exclude(league__created_via="demo")
                       .values_list("team", flat=True)))
    mapping = af.paced(af.italian_clubs, names, get=get, sleep=sleep) if names else {}
    report["unmatched_clubs"] = [n for n in names if n not in mapping]
    return sorted({(tid, tname, "") for tid, tname in mapping.values()}, key=lambda t: t[1]), False


# Un giro che farebbe uscire dalla Serie A più di così (un terzo, almeno 40)
# è una risposta sbagliata dell'API, non il mercato: nessuno esce.
MAX_LEFT_SHARE = 0.33
MAX_LEFT_MIN = 40
# Aggiornamenti completi di fila senza un calciatore prima che esca dalla Serie A.
MISSES_TO_LEAVE = 2


def sync_registry(*, get=None, sleep=time.sleep, progress=None):
    """Aggiorna l'anagrafica con le rose attuali dei club di Serie A.

    Chi non compare più in nessuna rosa resta in anagrafica ma esce dalla
    Serie A (``in_serie_a=False``) solo dopo due giri completi di fila senza di
    lui (``MISSES_TO_LEAVE``): un aggiornamento interrotto, una rosa vuota o
    una risposta a metà dell'API non fanno sparire nessuno.
    """
    import requests

    from ..providers import apifootball as af

    get = get or requests.get
    report = {"clubs": 0, "players": 0, "created": 0, "updated": 0, "left": 0, "missing": 0,
              "linked": 0, "leagues": 0,
              "unmatched_clubs": [], "empty_clubs": [], "error": ""}
    if not af.is_configured():
        report["error"] = "API-Football non configurata: imposta APIFOOTBALL_KEY sul server e riavvia"
        return report
    complete = False
    try:
        teams, official = _clubs(af, get, sleep, report)
        if not teams:
            raise af.ApiFootballError("nessun club di Serie A trovato su API-Football")
        left_today = af._limits["day"]
        if left_today is not None and left_today < len(teams):
            raise af.ApiFootballError(
                f"restano solo {left_today} richieste API-Football per oggi, ne servono {len(teams)}: riprova domani")
        existing = {f.api_id: f for f in Footballer.objects.all()}
        seen = set()
        for i, (club_id, club_name, club_logo) in enumerate(teams):
            if progress:
                progress(i, len(teams))
            players = af.paced(af.squad, club_id, get=get, sleep=sleep)
            if not players:
                # Una rosa vuota è una risposta sbagliata (piano, limite), non
                # un club senza giocatori: il giro non vale come completo.
                report["empty_clubs"].append(club_name)
            now = timezone.now()
            new, changed = [], []
            for p in players:
                if p["id"] in seen:  # in due rose (prestito appena registrato): vale la prima
                    continue
                seen.add(p["id"])
                values = {
                    "name": p["name"][:120], "position": p["position"], "age": p["age"],
                    "number": p["number"], "photo_url": p["photo"][:200],
                    "club_api_id": club_id, "club_name": club_name[:120],
                    "club_logo": club_logo[:200], "in_serie_a": True, "seen_at": now, "missed_syncs": 0,
                }
                f = existing.get(p["id"])
                if f is None:
                    new.append(Footballer(api_id=p["id"], role=p["position"], **values))
                    continue
                for field, value in values.items():
                    setattr(f, field, value)
                # Il ruolo corretto a mano dal superuser non si tocca più.
                if not f.role_edited and p["position"]:
                    f.role = p["position"]
                changed.append(f)
            # Salvato club per club: se il giro si ferma a metà, quel che ha preso resta.
            Footballer.objects.bulk_create(new)
            Footballer.objects.bulk_update(changed, ["name", "position", "role", "age", "number", "photo_url",
                                                     "club_api_id", "club_name", "club_logo",
                                                     "in_serie_a", "seen_at", "missed_syncs"])
            for f in new:
                existing[f.api_id] = f
            report["clubs"] += 1
            report["players"] += len(players)
            report["created"] += len(new)
            report["updated"] += len(changed)
        complete = (official or not report["unmatched_clubs"]) and not report["empty_clubs"]
    except af.ApiFootballError as exc:
        report["error"] = str(exc)
    if complete:
        _mark_missing(report, seen)
    if report["players"]:
        report["linked"] = link_players()
        report["leagues"] = apply_default_listoni()
    logger.info("Anagrafica calciatori: %s club, %s giocatori (%s nuovi), %s usciti, %s collegati, "
                "%s leghe sulla lista generale (%s)", report["clubs"], report["players"], report["created"],
                report["left"], report["linked"], report["leagues"], report["error"])
    return report


def _mark_missing(report, seen):
    """Dopo un giro completo: chi non era in nessuna rosa conta un'assenza;
    alla seconda di fila esce dalla Serie A. Se mancano troppi calciatori in
    un colpo solo è l'API che ha risposto a metà: non si conta niente."""
    missing = Footballer.objects.filter(in_serie_a=True).exclude(api_id__in=seen)
    before = Footballer.objects.filter(in_serie_a=True).count()
    n_missing = missing.count()
    if before and n_missing > max(MAX_LEFT_MIN, before * MAX_LEFT_SHARE):
        report["error"] = (f"{n_missing} calciatori su {before} non sono in nessuna rosa: è una risposta "
                           "incompleta di API-Football, l'anagrafica non è stata cambiata. Riprova più tardi; "
                           "intanto i listoni delle leghe restano com'erano")
        return
    missing.update(missed_syncs=F("missed_syncs") + 1)
    report["left"] = missing.filter(missed_syncs__gte=MISSES_TO_LEAVE).update(in_serie_a=False, missed_syncs=0)
    report["missing"] = n_missing - report["left"]


def sync_summary(report):
    """Il resoconto di :func:`sync_registry` in una riga."""
    parts = []
    if report["clubs"]:
        parts.append(f"{report['players']} calciatori da {report['clubs']} club di Serie A "
                     f"({report['created']} nuovi)")
        if report["left"]:
            parts.append(f"{report['left']} non sono più in Serie A")
        if report.get("missing"):
            parts.append(f"{report['missing']} non trovati in nessuna rosa: escono dalla Serie A "
                         "se mancano anche al prossimo aggiornamento")
        parts.append(f"{report['linked']} giocatori dei listoni collegati")
        if report["leagues"]:
            parts.append(f"lista generale aggiornata in {report['leagues']} leghe")
    if report["unmatched_clubs"]:
        parts.append("club non riconosciuti su API-Football: " + ", ".join(report["unmatched_clubs"]))
    if report.get("empty_clubs"):
        parts.append("rose vuote da API-Football (nessuno è uscito dalla Serie A, riprova più tardi): "
                     + ", ".join(report["empty_clubs"]))
    if report["error"]:
        parts.append(report["error"])
    return " · ".join(parts) or "nessun calciatore scaricato"


# --- Collegamento dei listoni ---------------------------------------------------------

def _name_parts(name):
    """Come nel listone, dopo aver ridotto le lettere che API-Football scrive
    in originale ("Yıldız", "Højlund") a lettere latine semplici."""
    return importers._name_parts(_ascii(name))


def _initials_ok(p_short, f_tokens):
    """Le iniziali del listone ("L." di "Martinez L.") non smentiscono il nome API."""
    if not p_short or not f_tokens:
        return True
    return any(o.startswith(s) or s.startswith(o) for s in p_short for o in f_tokens)


def name_match_score(name_a, role_a, name_b, role_b):
    """Quanto il nome ``name_b`` (fonte ufficiale: API-Football, un campione)
    somiglia a ``name_a`` (listone, file di voti). None = non è lui.

    Puro: gestisce accenti, iniziali («Martinez L.» contro «L. Martínez») e
    premia lo stesso ruolo quando ``role_b`` è noto."""
    if importers._norm(_ascii(name_a)) == importers._norm(_ascii(name_b)):
        return 100
    p_long, p_short = _name_parts(name_a)
    f_long, f_short = _name_parts(name_b)
    common = p_long & f_long
    if not common:
        return None
    # Le iniziali si confrontano col resto del nome API: "L." va con "Lautaro"
    # o con "L.", non con "Josep".
    if not _initials_ok(p_short, (f_long - common) | f_short):
        return None
    score = 3 * len(common)
    if p_short and (f_long - common) | f_short:
        score += 1
    if role_b and role_b == role_a:
        score += 2
    return score


def _score(player, footballer):
    """Quanto ``footballer`` somiglia a ``player`` (None = non è lui)."""
    return name_match_score(player.name, player.role, footballer.name, footballer.position)


def _best(player, candidates):
    """Il candidato migliore, solo se non ce n'è un altro altrettanto buono."""
    scored = sorted(((s, f) for f in candidates if (s := _score(player, f)) is not None),
                    key=lambda sf: -sf[0])
    if not scored or (len(scored) > 1 and scored[1][0] == scored[0][0]):
        return None
    return scored[0][1]


def _match_footballer(player, registry, by_team):
    """Il calciatore dell'anagrafica che è ``player``, o None se è in dubbio.

    Prima fra i calciatori dello stesso club; chi non si trova lì (ha cambiato
    squadra e il listone non lo sa ancora) solo se in tutta la Serie A c'è un
    unico calciatore col suo cognome e il suo ruolo. ``by_team`` è la cache
    dei candidati per club, riempita qui."""
    from ..providers.apifootball import same_club

    if player.team not in by_team:
        by_team[player.team] = [f for f in registry if player.team and same_club(f.club_name, player.team)]
    match = _best(player, by_team[player.team])
    if match is None:
        p_long, p_short = _name_parts(player.name)
        same = [f for f in registry if p_long and f.position == player.role
                and (f_parts := _name_parts(f.name))[0] >= p_long
                and _initials_ok(p_short, (f_parts[0] - p_long) | f_parts[1])]
        match = same[0] if len(same) == 1 else None
    return match


def link_players(players=None):
    """Collega all'anagrafica i giocatori dei listoni che non lo sono ancora
    (vedi :func:`_match_footballer`). Riempie anche la foto, se il giocatore
    non ne ha. Ritorna quanti ne ha collegati.
    """
    registry = list(Footballer.objects.filter(in_serie_a=True))
    if not registry:
        return 0
    qs = Player.objects.all() if players is None else players
    todo = list(qs.filter(footballer__isnull=True))
    by_team = {}
    linked = 0
    for player in todo:
        match = _match_footballer(player, registry, by_team)
        if match is None:
            continue
        fields = {"footballer": match}
        if not player.photo_url and match.photo_url:
            fields["photo_url"] = match.photo_url
        Player.objects.filter(pk=player.pk).update(**fields)
        linked += 1
    return linked


# --- Doppioni: lo stesso calciatore in rosa e fra gli svincolati ------------------------

def _has_history():
    """I giocatori con voti, buste o liste: non si cancellano (lo storico)."""
    return Q(performances__isnull=False) | Q(market_bids__isnull=False) | Q(release_intents__isnull=False)


def history_ids(league):
    """I giocatori della lega che servono allo storico: voti, buste, liste o
    una formazione in cui c'erano."""
    ids = set(Player.objects.filter(league=league).filter(_has_history()).values_list("id", flat=True))
    for starters, bench in MatchdayFormation.objects.filter(
            participant__league=league).values_list("starter_ids", "bench_ids"):
        ids.update(pid for pid in list(starters or []) + list(bench or []) if pid)
    return ids


def find_twins(league):
    """I doppioni della lega: coppie ``(resta, togli)`` che sono lo stesso
    calciatore. ``togli`` è sempre un giocatore senza squadra e nel listone,
    cioè uno svincolato che si comprerebbe una seconda volta; ``resta`` è il
    giocatore in rosa o, fra due svincolati, il primo arrivato.

    Nascono quando le rose arrivano da un file («Pulisic», MIL) e il listone
    dall'anagrafica («C. Pulisic», AC Milan) senza riconoscersi, o quando lo
    stesso listone si importa due volte insieme. Sono lo stesso calciatore se
    sono collegati (o il collegamento li collegherebbe) allo stesso calciatore
    dell'anagrafica con nomi che si somigliano, oppure se hanno lo stesso nome
    e lo stesso club. Solo lettura: la usa anche la pagina per contarli.
    """
    players = list(Player.objects.filter(league=league).order_by("pk"))
    free = [p for p in players if p.owner_id is None and p.in_listone]
    if not free:
        return []
    owned = [p for p in players if p.owner_id is not None]
    fb = {p.pk: p.footballer_id for p in players if p.footballer_id}
    unlinked = [p for p in owned if p.footballer_id is None]
    if unlinked:
        registry = list(Footballer.objects.filter(in_serie_a=True))
        by_team = {}
        for p in unlinked:
            f = _match_footballer(p, registry, by_team) if registry else None
            if f is not None:
                fb[p.pk] = f.id
    norm = {p.pk: importers._norm(_ascii(p.name)) for p in players}
    by_fb, by_name = {}, {}
    for p in free:
        if fb.get(p.pk):
            by_fb.setdefault(fb[p.pk], []).append(p)
        by_name.setdefault(norm[p.pk], []).append(p)

    def same(a, b):
        fa, fb_ = fb.get(a.pk), fb.get(b.pk)
        if fa and fb_:
            # L'anagrafica decide: due calciatori diversi non sono mai doppioni,
            # anche col nome uguale (un portiere e un attaccante «Martinez»).
            return fa == fb_ and name_match_score(a.name, a.role, b.name, b.role) is not None
        # Senza l'anagrafica di tutti e due, solo stesso nome, club e ruolo
        # (lo stesso listone importato due volte).
        return norm[a.pk] == norm[b.pk] and a.role == b.role and importers._same_team(a.team, b.team)

    twins, gone, kept = [], set(), set()

    def pair(keep, after_pk=0):
        for other in by_fb.get(fb.get(keep.pk), []) + by_name.get(norm[keep.pk], []):
            if other.pk == keep.pk or other.pk in gone or other.pk in kept or other.pk <= after_pk:
                continue
            if same(keep, other):
                twins.append((keep, other))
                gone.add(other.pk)

    for p in owned:
        pair(p)
    for p in free:
        if p.pk in gone:
            continue
        kept.add(p.pk)
        pair(p, after_pk=p.pk)
    return twins


# I dati del listone che la copia svincolata può avere e quella in rosa no
# (la rosa da file porta solo nome, ruolo, club e costo).
_LISTONE_FIELDS = ("ext_id", "photo_url", "mantra_roles", "fvm", "price_m", "fvm_m",
                   "presences", "avg_vote", "fanta_avg", "goals", "assists")


def _listone_fields(keep, extra):
    """Cosa passa dalla copia che se ne va a quella che resta: i dati del
    listone che chi resta non ha, e la quotazione ufficiale se chi resta ha
    solo quella messa dall'import delle rose (il costo, o 1). Proprietario,
    costo e contratto restano quelli di chi resta."""
    fields = {}
    for name in _LISTONE_FIELDS:
        mine, theirs = getattr(keep, name), getattr(extra, name)
        if theirs not in (None, "") and mine in (None, ""):
            fields[name] = theirs
    if (extra.initial_price and extra.initial_price != keep.initial_price
            and keep.initial_price in (keep.cost, Decimal("1"))):
        fields["initial_price"] = extra.initial_price
    if extra.in_listone:
        # La copia stava nel listone: chi resta c'è ancora. Se l'import l'aveva
        # appena segnalato come uscito dalla Serie A (senza una destinazione
        # rilevata), la segnalazione cade, come in abroad.flag_missing.
        flagged = keep.left_serie_a_at is not None
        if flagged and not keep.left_club and not keep.left_rank_kind:
            fields.update(left_serie_a_at=None, left_rank_pos=None)
            flagged = False
        if not flagged and not keep.in_listone:
            fields["in_listone"] = True
    return fields


def merge_twins(league):
    """Toglie dal listone i doppioni (:func:`find_twins`). Quello che resta
    (in rosa, o il primo dei due svincolati) prende il collegamento
    all'anagrafica se non l'aveva; la copia svincolata si cancella oppure, se
    ha già voti, buste o liste, resta per lo storico ma fuori listone. Ritorna
    quante copie ha tolto."""
    from ..models import Auction
    from .queue import drop_from_queues

    twins = find_twins(league)
    if not twins:
        return 0
    _sala_guard(league)
    linked = set(Player.objects.filter(league=league, footballer__isnull=False).values_list("pk", flat=True))
    for keep, extra in twins:
        fields = _listone_fields(keep, extra)
        if keep.pk not in linked and extra.footballer_id:
            fields["footballer_id"] = extra.footballer_id
            linked.add(keep.pk)
        if fields:
            Player.objects.filter(pk=keep.pk).update(**fields)
            for name, value in fields.items():
                setattr(keep, name, value)
    ids = [extra.pk for _keep, extra in twins]
    drop_from_queues(ids)
    on_block = Auction.objects.exclude(player__isnull=True).values("player_id")
    keep = Player.objects.filter(pk__in=ids).filter(_has_history()).values("id")
    Player.objects.filter(pk__in=ids).exclude(id__in=on_block).exclude(id__in=keep).delete()
    Player.objects.filter(pk__in=ids).update(in_listone=False)
    return len(ids)


# --- La lista generale come listone di default ----------------------------------------

def default_role(footballer):
    return footballer.role or footballer.position or "A"


def apply_default_listone(league):
    """Porta la lista generale nel listone di ``league``, se la lega non ne ha
    caricato uno suo (``own_listone``). Chi è già in rosa resta di chi è.

    Ogni calciatore della lista generale diventa (o resta) un giocatore della
    lega con nome, ruolo, ruoli Mantra e club della lista. Chi è uscito dalla
    Serie A lascia il listone se è svincolato; se è in una rosa viene segnalato
    come per un listone caricato (5.05). Ritorna None se non c'è niente da
    fare, altrimenti ``{"created", "updated", "removed"}``.
    """
    _sala_guard(league)
    from ..models import Auction
    from .abroad import flag_missing

    if league is None or league.own_listone:
        return None
    registry = list(Footballer.objects.filter(in_serie_a=True))
    if not registry:
        return None
    pool = Player.objects.filter(league=league)
    link_players(pool)
    merged = merge_twins(league)
    # Due giocatori collegati allo stesso calciatore: conta quello in rosa,
    # poi quello nel listone.
    by_footballer = {}
    for p in pool.filter(footballer__isnull=False).order_by("pk"):
        held = by_footballer.get(p.footballer_id)
        if held is None or (p.owner_id is not None, p.in_listone) > (held.owner_id is not None, held.in_listone):
            by_footballer[p.footballer_id] = p
    new, changed = [], []
    for f in registry:
        values = {"name": f.name, "role": default_role(f), "mantra_roles": f.mantra_roles,
                  "team": f.club_name, "in_listone": True}
        p = by_footballer.get(f.id)
        if p is None:
            new.append(Player(league=league, footballer=f, photo_url=f.photo_url, **values))
        elif any(getattr(p, k) != v for k, v in values.items()):
            for k, v in values.items():
                setattr(p, k, v)
            changed.append(p)
    Player.objects.bulk_create(new)
    Player.objects.bulk_update(changed, ["name", "role", "mantra_roles", "team", "in_listone"])

    gone = pool.filter(footballer__in_serie_a=False)
    on_block = Auction.objects.exclude(player__isnull=True).values("player_id")
    # Chi ha già voti, buste o liste di questa lega non si cancella (si
    # porterebbe via lo storico): resta, segnalato, ma fuori dal listone.
    keep = gone.filter(_has_history()).values("id")
    removed, _ = gone.filter(owner__isnull=True).exclude(id__in=on_block).exclude(id__in=keep).delete()
    # Chi non è nella lista generale (uscito dalla Serie A, o rimasto da un
    # listone caricato prima) non è uno svincolato: resta solo per la rosa o
    # lo storico.
    out = list(pool.exclude(footballer__in_serie_a=True).filter(in_listone=True).values_list("id", flat=True))
    Player.objects.filter(pk__in=out).update(in_listone=False)
    from .queue import drop_from_queues
    drop_from_queues(out)
    flag_missing(league, list(gone.filter(owner__isnull=False).values_list("name", flat=True)))
    return {"created": len(new), "updated": len(changed), "removed": removed, "merged": merged}


def apply_default_listoni():
    """La lista generale in tutte le leghe che la usano. Ritorna quante."""
    from ..models import League

    done = 0
    from .sala import is_locked
    for league in League.objects.filter(own_listone=False):
        if is_locked(league):      # asta in sala: il listone si aggiorna dopo
            continue
        if apply_default_listone(league) is not None:
            done += 1
    return done


def edit_roles(footballer, role, mantra_roles):
    """Il superuser corregge i ruoli della lista generale: valgono subito in
    tutte le leghe che la usano, e gli aggiornamenti da API-Football non li
    toccano più. Ritorna ``(ok, messaggio)``."""
    from .. import mantra

    roles = mantra.parse_roles(mantra_roles)
    role = (role or "").strip().upper()[:1] or mantra.classic_role(roles)
    if role not in Footballer.Position.values:
        return False, "Ruolo non valido: scegli P, D, C o A."
    footballer.role = role
    footballer.mantra_roles = ";".join(roles)
    footballer.role_edited = True
    footballer.save(update_fields=["role", "mantra_roles", "role_edited", "updated_at"])
    Player.objects.filter(footballer=footballer, league__own_listone=False).update(
        role=role, mantra_roles=footballer.mantra_roles)
    shown = f"{role}" + (f" ({footballer.roles_display})" if roles else "")
    return True, f"{footballer.name}: ruolo {shown} nella lista generale."


def use_default_listone(league):
    """La lega lascia la sua lista e torna a quella generale."""
    league.own_listone = False
    league.save(update_fields=["own_listone"])
    return apply_default_listone(league)


def on_league_created(sender, instance, created, raw=False, **kwargs):
    """Una lega nuova parte con la lista generale, senza caricare file."""
    if created and not raw:
        apply_default_listone(instance)


# --- Aggiornamento in background --------------------------------------------------------

def sync_state():
    """Stato dell'ultimo aggiornamento: None, in corso o concluso."""
    state = cache.get(SYNC_KEY)
    if state and state.get("status") == "running" and timezone.now() - state["started_at"] > SYNC_STALE:
        state = {**state, "status": "interrupted"}
    return state


def start_sync():
    """Avvia l'aggiornamento in background (una ventina di richieste al ritmo
    del piano gratuito: qualche minuto). False se ce n'è già uno in corso."""
    with _sync_lock:
        if _sync_running:
            return False
        _sync_running.add(True)
    started = timezone.now()
    cache.set(SYNC_KEY, {"status": "running", "started_at": started, "done": 0, "total": 0}, 86400)

    def progress(done, total):
        cache.set(SYNC_KEY, {"status": "running", "started_at": started, "done": done, "total": total}, 86400)

    def run():
        try:
            report = sync_registry(progress=progress)
            cache.set(SYNC_KEY, {"status": "done", "started_at": started, "finished_at": timezone.now(),
                                 "error": report["error"], "summary": sync_summary(report)}, 30 * 86400)
        except Exception:
            logger.exception("Aggiornamento anagrafica calciatori non riuscito")
            cache.set(SYNC_KEY, {"status": "done", "started_at": started, "finished_at": timezone.now(),
                                 "error": "errore interno",
                                 "summary": "Aggiornamento non riuscito: errore interno (vedi i log)."}, 30 * 86400)
        finally:
            connection.close()  # la connessione di questo thread
            with _sync_lock:
                _sync_running.clear()

    threading.Thread(target=run, daemon=True).start()
    return True
