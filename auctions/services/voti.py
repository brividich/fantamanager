"""Voti and matchday performance management for FantaManager.

Parses official matchday vote sheets (Excel/CSV), synchronizes PlayerPerformance,
and computes matchday results and tournament formats (like Coppa Italia Battle Royale).
"""
import csv
import io
import logging
import re
from decimal import Decimal
from itertools import islice
from typing import Any, Dict, List, Optional

from django.db import transaction

from ..models import Giornata, GiornataScore, League, Player, PlayerPerformance
from ..providers.importers import _find_match
from ..uploads import MAX_IMPORT_ROWS
from .scoring import clubs_to_play, compute_giornata

logger = logging.getLogger(__name__)


def _clean_str(val: Any) -> str:
    if val is None:
        return ""
    return str(val).strip()


def _parse_dec(val: Any) -> Optional[Decimal]:
    if val is None:
        return None
    s = str(val).replace(",", ".").strip()
    if not s or s.lower() in ("s.v.", "sv", "-", "*", "null", "none"):
        return None
    # Voto d'ufficio: «6*» vale 6.
    s = s.rstrip("*").strip()
    try:
        return Decimal(s)
    except Exception:
        return None


def _parse_int(val: Any) -> int:
    d = _parse_dec(val)
    return int(d) if d is not None else 0


def _parse_bool(val: Any) -> bool:
    if not val:
        return False
    s = str(val).strip().lower()
    if s in ("true", "si", "sì", "x", "amm", "esp"):
        return True
    # I vecchi .xls danno i numeri con la virgola: 1.0, non 1.
    number = _parse_dec(s)
    return number is not None and number > 0


# Le redazioni che un file può contenere insieme: su un foglio ognuna o su una
# colonna ognuna. (chiave, nome, parole che la riconoscono)
VOTE_FILE_SOURCES = [
    ("fantapazz", "Fantapazz", ("fantapazz",)),
    ("statistico", "Statistico", ("statistico", "sofa", "alvin")),
    ("gazzetta", "Gazzetta dello Sport", ("gazzetta", "gds")),
    ("corriere", "Corriere dello Sport", ("corriere", "cds")),
    ("fantacalcio", "Fantacalcio.it", ("fantacalcio",)),
    ("italia", "Italia", ("italia",)),
]
FILE_SOURCE_NAMES = {key: label for key, label, _words in VOTE_FILE_SOURCES}
_SOURCE_WORDS = {key: words for key, _label, words in VOTE_FILE_SOURCES}


class VoteFileError(ValueError):
    """Il file non si può usare così com'è: il messaggio dice cosa fare."""


def _has_word(text, words) -> bool:
    text = _clean_str(text).lower()
    return any(re.search(rf"(?<![a-z]){re.escape(w)}", text) for w in words)


def file_round(file_bytes: bytes, filename: str) -> Optional[int]:
    """La giornata di Serie A scritta nel file (titolo o nome), o None."""
    texts = [re.sub(r"[_\-.]+", " ", filename)]
    for row in _sheet_rows(file_bytes, filename.lower())[:6]:
        filled = [c for c in row if c is not None and str(c).strip()]
        if len(filled) == 1 and isinstance(filled[0], str):
            texts.insert(0, filled[0])
    for text in texts:
        # Prima «Giornata 16», poi «16° giornata»: in «2026-27 Giornata 16» il 27
        # è l'anno.
        m = (re.search(r"giornata\s*n?[°.]?\s*(\d{1,2})(?!\d)", text, re.I)
             or re.search(r"(?<!\d)(\d{1,2})\s*[°ªa^]?\s*giornata", text, re.I))
        if m:
            return int(m.group(1))
    return None


def _sheet_index(names, words) -> int:
    """Il foglio della redazione scelta; il primo se i fogli non la nominano."""
    return next((i for i, n in enumerate(names) if words and _has_word(n, words)), 0)


def _sheet_rows(file_bytes: bytes, fname: str, words=()) -> List[tuple]:
    """Every row of a sheet (Excel .xlsx/.xls: the one named after ``words``,
    else the first) or of the CSV, as tuples."""
    if fname.endswith((".xlsx", ".xlsm")):
        import openpyxl
        from ..uploads import check_xlsx_bytes
        wb = openpyxl.load_workbook(io.BytesIO(check_xlsx_bytes(file_bytes)), data_only=True, read_only=True)
        rows = [tuple(r) for r in islice(wb.worksheets[_sheet_index(wb.sheetnames, words)].iter_rows(values_only=True), MAX_IMPORT_ROWS)]
        wb.close()
        return rows
    if fname.endswith(".xls"):
        import xlrd
        # I .xls di Fantapazz (scritti da PHPExcel) hanno un indice fuori standard:
        # Excel li apre, xlrd solo se gli si dice di non fermarsi lì.
        book = xlrd.open_workbook(file_contents=file_bytes, logfile=io.StringIO(),
                                  ignore_workbook_corruption=True)
        sheet = book.sheet_by_index(_sheet_index(book.sheet_names(), words) if words else 0)
        return [tuple(sheet.row_values(i)) for i in range(min(sheet.nrows, MAX_IMPORT_ROWS))]
    if fname.endswith(".csv"):
        text = file_bytes.decode("utf-8-sig", errors="replace")
        try:
            dialect = csv.Sniffer().sniff(text[:4096], delimiters=";,\t")
        except csv.Error:
            dialect = csv.excel
        return [tuple(r) for r in csv.reader(io.StringIO(text), dialect)]
    return []


_NAME_HEADERS = ("nome", "calciatore", "giocatore", "player")


def _is_header(cells: List[str]) -> bool:
    """A header row names the player column and at least one other known column."""
    if not any(c in _NAME_HEADERS for c in cells):
        return False
    if any(_has_word(c, words) for words in _SOURCE_WORDS.values() for c in cells if c not in _NAME_HEADERS):
        return True
    return any(c in ("voto", "ruolo", "r", "gf", "squadra") or c.startswith("voto") for c in cells)


def _club_row(row) -> str:
    """The club name of a per-club block («ATALANTA» on a row of its own), or ''."""
    filled = [c for c in row if c is not None and str(c).strip() != ""]
    if len(filled) != 1 or not isinstance(filled[0], str):
        return ""
    text = filled[0].strip()
    if any(ch.isdigit() for ch in text) or len(text) > 30:
        return ""                                    # a title like «Voti Giornata 5»
    return text


def _newsroom(text) -> str:
    return next((key for key, words in _SOURCE_WORDS.items() if _has_word(text, words)), "")


def _split_newsrooms(top, under) -> Optional[List[tuple]]:
    """I titoli su due righe dello «Scarica voti» di Fantapazz: sopra la redazione
    (una cella unita), sotto le sue colonne (Voto, Ammonizione, Gol segnati…).
    Una coppia ``(redazione, colonna)`` per colonna, o None se il file non è così."""
    if "voto" not in under or not any(_newsroom(c) for c in top):
        return None
    out, group = [], ""
    for i in range(max(len(top), len(under))):
        above = top[i] if i < len(top) else ""
        below = under[i] if i < len(under) else ""
        if above:
            group = _newsroom(above) if below else ""
        out.append((group, below) if below else ("", above))
    return out


def _source_names(keys) -> str:
    return ", ".join(FILE_SOURCE_NAMES[k] for k in FILE_SOURCE_NAMES if k in keys)


def _missing_source(source, there) -> str:
    return (f"nel file non ci sono i voti {FILE_SOURCE_NAMES[source]}, ma quelli di: {_source_names(there)}. "
            "Scegli una di queste in «Voti da usare» e ricarica il file")


def _choose_source(there) -> str:
    return (f"il file contiene i voti di più redazioni ({_source_names(there)}). "
            "Scegli quali usare in «Voti da usare» e ricarica il file")


def parse_voti_file(file_bytes: bytes, filename: str, source: str = "") -> List[Dict[str, Any]]:
    """Rows of a votes file: one sheet with a header row (Nome, Voto, Gf, Gs, Ass…)
    or the per-club layout, where each club's block starts with a row holding
    only its name and repeats the header. The club of the block fills the team
    of its players, so two players with the same name don't get mixed up.

    ``source`` (a key of ``VOTE_FILE_SOURCES``): which votes to take from a file
    that carries more than one newsroom, one per sheet or one per column."""
    words = _SOURCE_WORDS.get(source, ())
    if hasattr(file_bytes, "read"):
        file_bytes = file_bytes.read()

    rows: List[Dict[str, Any]] = []
    headers: List[str] = []
    club = ""
    vote_columns = set()
    grouped: List[tuple] = []            # titoli su due righe: (redazione, colonna)
    sheet = _sheet_rows(file_bytes, filename.lower(), words)
    lines = [[_clean_str(c).lower() for c in raw] for raw in sheet]
    skip = False
    for i, raw in enumerate(sheet):
        if skip:
            skip = False
            continue
        if not raw or all(c is None or str(c).strip() == "" for c in raw):
            continue
        cells = lines[i]
        if _is_header(cells):
            grouped = _split_newsrooms(cells, lines[i + 1]) if i + 1 < len(lines) else None
            if grouped:
                skip = True
                headers = cells
                there = {g for g, _c in grouped if g}
                if len(there) == 1:
                    group = next(iter(there))
                elif source in there:
                    group = source
                elif source:
                    raise VoteFileError(_missing_source(source, there))
                else:
                    raise VoteFileError(_choose_source(there))
                continue
            headers = cells
            vote_columns |= {c for c in cells for w in _SOURCE_WORDS.values() if _has_word(c, w)}
            vote_columns |= {c for c in cells if c.startswith("voto")}
            continue
        if _club_row(raw):
            club = _club_row(raw)
            continue
        if not headers:
            continue
        if grouped:
            row = {c: v for (g, c), v in zip(grouped, raw) if c and g in ("", group)}
            parsed = _normalize_vote_row(row)
            if parsed and parsed.get("name"):
                # Qui i rigori segnati non sono compresi nei gol segnati.
                parsed["goals"] += parsed["pen_scored"]
                rows.append(parsed)
            continue
        row = dict(zip(headers, raw))
        chosen = next((c for c in headers if words and _has_word(c, words)), "")
        parsed = _normalize_vote_row(row, chosen)
        if parsed and parsed.get("name"):
            if not parsed["team"] and club:
                parsed["team"] = club
            rows.append(parsed)
    named = {key for key, w in _SOURCE_WORDS.items() if any(_has_word(c, w) for c in vote_columns)}
    if words and source not in named and len(named) > 1:
        raise VoteFileError(_missing_source(source, named))
    if not words and len(named) > 1 and "voto" not in vote_columns:
        raise VoteFileError(_choose_source(named))
    return rows


def _normalize_vote_row(d: Dict[str, Any], vote_column: str = "") -> Optional[Dict[str, Any]]:
    """Map arbitrary column header variations to canonical fields.
    ``vote_column``: the header of the chosen newsroom's votes, if any."""
    def get_first(*keys, exclude=()):
        # 1. First pass: exact matches
        for k in keys:
            for actual_key, val in d.items():
                if k == actual_key:
                    if val is not None and str(val).strip() != "":
                        return val
        # La colonna c'è ed è vuota: vale zero, non si cerca altrove (con «Gol
        # segnati» vuoto un portiere prendeva i «Gol subiti»).
        if any(k in d for k in keys):
            return None
        # 2. Second pass: substring matches (skipping columns that only look
        #    like the one wanted, e.g. «Fantavoto» when looking for «Voto»)
        for k in keys:
            if len(k) < 3:
                continue                             # «r» o «as» stanno in troppe parole
            for actual_key, val in d.items():
                if k in actual_key and not any(x in actual_key for x in exclude):
                    if val is not None and str(val).strip() != "":
                        return val
        return None

    name = get_first("nome", "calciatore", "giocatore", "player")
    if not name:
        return None

    # Il voto puro, mai il fantavoto (voto + bonus/malus): «Fantavoto» contiene
    # «voto» e, senza una colonna intitolata esattamente così, vinceva lei.
    vote_val = d.get(vote_column) if vote_column else get_first("voto italia", "v.i.", "vi", "voto statistico", "voto puro", "voto",
                         exclude=("fanta", "fv"))
    vote = _parse_dec(vote_val)
    if vote is not None and vote.as_tuple().exponent < -2:
        vote = vote.quantize(Decimal("0.01"))        # 5.8999999999999995 è 5,9

    return {
        "name": _clean_str(name),
        "team": _clean_str(get_first("squadra", "sq", "club", "team")),
        "role": _clean_str(get_first("ruolo", "r", "role")),
        "vote": vote,
        "goals": _parse_int(get_first("gol", "gol fatti", "gol segnati", "gf", "goals", "reti",
                                      exclude=("subit", "conced", "auto", "own", "rigor"))),
        "assists": _parse_int(get_first("assist", "ass", "as")),
        "own_goals": _parse_int(get_first("autogol", "autoreti", "autorete", "au", "ag")),
        "pen_scored": _parse_int(get_first("rigori segnati", "rigore segnato", "rf")),
        "pen_missed": _parse_int(get_first("rigori sbagliati", "rigore sbagliato", "rs")),
        "pen_saved": _parse_int(get_first("rigori parati", "rigore parato", "rp")),
        "goals_conceded": _parse_int(get_first("gol subiti", "gs", "goals_conceded")),
        "yellow": _parse_bool(get_first("ammonizione", "amm", "giallo", "yellow")),
        "red": _parse_bool(get_first("espulsione", "esp", "rosso", "red")),
    }


def import_voti_giornata(
    parsed_rows: List[Dict[str, Any]],
    giornata: Giornata,
    *,
    league: Optional[League] = None,
    recompute: bool = True,
    final: Optional[bool] = True,
) -> Dict[str, Any]:
    """Persist parsed vote rows into PlayerPerformance for the specified Giornata.

    ``final``: True chiude la giornata, False la lascia in corso (chi deve
    ancora giocare aspetta), None decide dal file: si chiude quando ogni club
    del listone ha i suoi voti. Una giornata già calcolata resta tale."""
    pool_qs = Player.objects.all()
    if league:
        pool_qs = pool_qs.filter(league=league)

    existing_players = list(pool_qs)
    claimed_ids = set()
    created_count = 0
    updated_count = 0
    unmatched = []

    to_play = []
    with transaction.atomic():
        for row in parsed_rows:
            player = _find_match(row, existing_players, claimed_ids)
            if not player:
                unmatched.append(row)
                continue

            claimed_ids.add(player.pk)
            perf, created = PlayerPerformance.objects.update_or_create(
                giornata=giornata,
                player=player,
                defaults={
                    "vote": row.get("vote"),
                    "goals": row.get("goals", 0),
                    "assists": row.get("assists", 0),
                    "own_goals": row.get("own_goals", 0),
                    "pen_scored": row.get("pen_scored", 0),
                    "pen_missed": row.get("pen_missed", 0),
                    "pen_saved": row.get("pen_saved", 0),
                    "goals_conceded": row.get("goals_conceded", 0),
                    "yellow": row.get("yellow", False),
                    "red": row.get("red", False),
                    # Il voto ora è quello del file: niente più dettaglio dell'algoritmo.
                    "vote_detail": None,
                }
            )
            if created:
                created_count += 1
            else:
                updated_count += 1

        if recompute:
            to_play = clubs_to_play(giornata)
            if giornata.status == Giornata.Status.SCORED:
                final = True
            elif final is None:
                final = not to_play
            compute_giornata(giornata, mark_scored=final)

    return {
        "giornata": giornata.number,
        "created": created_count,
        "updated": updated_count,
        "unmatched": len(unmatched),
        "unmatched_names": [f"{r['name']} ({r['team']})" if r.get("team") else r["name"]
                            for r in unmatched if r.get("vote") is not None],
        "final": bool(final),
        "to_play": to_play,
        "total_imported": created_count + updated_count,
    }


def compute_coppa_italia_battle_royale(giornata: Giornata) -> List[Dict[str, Any]]:
    """Compute Battle Royale round for Coppa Italia as specified by Fantalugnano regulations.
    
    Every participant in the league faces all other participants simultaneously.
    For each pairing:
      - More goals: 3 points
      - Same goals: 1 point
      - Fewer goals: 0 points
    """
    scores = list(GiornataScore.objects.filter(giornata=giornata).select_related("participant"))
    results = []

    for i, s1 in enumerate(scores):
        pts = 0
        w, d, l = 0, 0, 0
        p1 = s1.participant
        g1 = s1.goals

        matchups = []
        for j, s2 in enumerate(scores):
            if i == j:
                continue
            g2 = s2.goals
            if g1 > g2:
                pts += 3
                w += 1
                outcome = "V"
            elif g1 == g2:
                pts += 1
                d += 1
                outcome = "P"
            else:
                l += 1
                outcome = "S"
            matchups.append({
                "opp_name": s2.participant.display_name,
                "my_goals": g1,
                "opp_goals": g2,
                "my_score": float(s1.total),
                "opp_score": float(s2.total),
                "outcome": outcome,
            })

        results.append({
            "participant": p1,
            "participant_id": p1.id,
            "team_name": p1.display_name,
            "fantapunti": s1.total,
            "goals": g1,
            "battle_points": pts,
            "record": f"{w}V-{d}P-{l}S",
            "won": w, "drawn": d, "lost": l,
            "max_possible": (len(scores) - 1) * 3 if len(scores) > 1 else 0,
            "matchups": matchups,
        })

    # Sort by battle points descending, then by total fantapunti
    results.sort(key=lambda x: (-x["battle_points"], -x["fantapunti"]))
    return results
