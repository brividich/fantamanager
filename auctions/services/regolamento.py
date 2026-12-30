"""Il regolamento del Fantacalcio Lugnanese (agosto 2026) come modello: le voci
che la lega può applicare, com'è ora ognuna e dove si cambia a mano.

Applicare una voce scrive il valore nelle regole della lega; da lì in poi
comanda la lega: se negli anni il regolamento cambia, il valore si corregge a
mano nella sua pagina e qui la voce risulta solo «diversa dal testo».
"""
from django.db import transaction

from .. import scoring
from ..models import League, Season
from .contracts import contract_rules
from .salary import rules as salary_rules

NAME = "Regolamento Lugnanese, agosto 2026"

LEAGUE, SCORING, SALARY, CONTRACTS = "league", "scoring", "salary", "contracts"

# Pagina dove la voce si cambia a mano: (nome, ancora).
_SETTINGS, _SCORES = ("admin_league_settings", ""), ("admin_giornate", "#gv-regole")
_SEASON, _CONTRACTS = ("admin_season", ""), ("admin_contracts", "")

_ROLES = {"P": "portieri", "D": "difensori", "C": "centrocampisti", "A": "attaccanti"}


def _num(v):
    if v is None:
        return "—"
    return f"{float(v):g}".replace(".", ",")


def _yes(v):
    return "sì" if v else "no"


def _list(v):
    return " · ".join(_num(x) for x in v or []) or "—"


def _by_role(v):
    if not v:
        return "tutta la rosa"
    return ", ".join(f"{_list(v[r]) if isinstance(v[r], (list, tuple)) else _num(v[r])} {r}" for r in "PDCA" if r in v)


def _bands(v):
    return ", ".join(f"da {_num(a)}: +{_num(b)}" for a, b in sorted(v or [])) or "—"


def _order(v):
    return ("punti, fantapunti, differenza reti, gol fatti, gol subiti" if v == "total"
            else "punti, differenza reti, gol fatti, fantapunti")


# (chiave, articolo, nome, dove sta, {campo: valore}, come si scrive, pagina)
# Più campi: la voce si applica tutta insieme.
ITEMS = [
    ("Rosa e formazioni", [
        ("roster", "2.01", "Posti in rosa (P, D, C, A)", LEAGUE,
         {"slot_limits": True, "slots_p": 4, "slots_d": 10, "slots_c": 10, "slots_a": 6}, None, _SETTINGS),
        ("gk_clubs", "2.02", "Portieri: squadre di Serie A al massimo", LEAGUE, {"gk_max_clubs": 2}, _num, _SETTINGS),
        ("bench", "2.03", "Riserve in panchina che contano", SCORING,
         {"bench_limits": {"P": 2, "D": 4, "C": 4, "A": 3}}, _by_role, _SCORES),
        ("subs", "2.03", "Cambi dalla panchina", SCORING, {"max_subs": 5}, _num, _SCORES),
    ]),
    ("Punteggi", [
        ("conv", "6.05", "Primo gol, poi un gol ogni", SCORING, {"conv_base": 66, "conv_step": 5}, None, _SCORES),
        ("bonus", "1.03", "Gol, assist, autogol, ammonizione, espulsione, gol subito", SCORING,
         {"goal": 3, "assist": 1, "own_goal": -2, "yellow": -0.5, "red": -1, "goal_conceded": -1}, None, _SCORES),
        ("decisive", "1.03", "Gol vittoria e gol pareggio", SCORING, {"goal_win": 1, "goal_draw": 0.5}, None, _SCORES),
        ("modif_on", "1.04", "Modificatore di difesa", SCORING, {"modificatore_difesa": True}, _yes, _SCORES),
        ("modif", "1.04", "Fasce del modificatore (media)", SCORING,
         {"modif_table": [[6.0, 1], [6.5, 2], [7.0, 3]]}, _bands, _SCORES),
        ("order", "1.01", "Classifica a pari punti", SCORING, {"table_order": "total"}, _order, _SCORES),
    ]),
    ("Economia", [
        ("budget_max", "3.01", "Budget massimo (FM), il resto si brucia", SALARY, {"budget_max": 4500}, _num, _SEASON),
        ("cap_on", "3.02", "Tetto salariale", LEAGUE, {"salary_cap_enabled": True}, _yes, _SEASON),
        ("cap_base", "3.02", "Tetto a inizio anno, dal 1° al 10°", SALARY,
         {"base_by_rank": [1000, 1200, 1200, 1200, 1300, 1300, 1400, 1500, 1800, 1800]}, _list, _SEASON),
        ("cap_winter", "3.02", "Tetto in più al girone di ritorno", SALARY,
         {"winter_by_rank": [100, 100, 100, 200, 200, 200, 300, 300, 400, 500]}, _list, _SEASON),
        ("lost_points", "3.02", "Giocatori persi: punti per ruolo", SALARY,
         {"lost_points": {"P": 0.5, "D": 0.5, "C": 0.75, "A": 1}}, _by_role, _SEASON),
        ("lost_bonus", "3.02", "Giocatori persi: tetto in più (punti)", SALARY,
         {"lost_bonus": [[2.5, 100], [4, 200], [6, 300], [8, 500]]}, _bands, _SEASON),
        ("renewal", "3.02", "Tetto in più per ogni non rinnovato", SALARY, {"renewal_lost_bonus": 50}, _num, _SEASON),
        ("max_year", "3.02", "Spesa massima nell'anno (FM)", SALARY, {"max_per_year": 2500}, _num, _SEASON),
        ("extra", "3.03", "Extra salary cap: FM di budget, FM di tetto", SALARY,
         {"extra_cap_cost": 400, "extra_cap_gain": 100}, None, _SEASON),
        ("decree_mid_on", "3.04", "Decreto Salvacalcio invernale", LEAGUE, {"decree_mid_enabled": True}, _yes, _SEASON),
        ("decree_final_on", "3.04", "Decreto Salvacalcio estivo", LEAGUE, {"decree_final_enabled": True}, _yes, _SEASON),
        ("decree_mid", "3.04", "Decreto a metà stagione, dal 1° al 10°", SALARY,
         {"decree_mid": [50, 50, 50, 100, 100, 100, 100, 200, 200, 200]}, _list, _SEASON),
        ("decree_final", "3.04", "Decreto a fine stagione, dal 1° al 10°", SALARY,
         {"decree_final": [300, 300, 300, 400, 400, 400, 500, 500, 800, 800]}, _list, _SEASON),
        ("euro", "3.05", "Premi in euro del campionato", SALARY, {"prize_euro": [350, 200, 100, 50]}, _list, _SEASON),
    ]),
    ("Contratti e scambi", [
        ("contracts_on", "4.01", "Contratti di permanenza", LEAGUE, {"contracts_enabled": True}, _yes, _CONTRACTS),
        ("faces", "4.02", "Facce del dado contratti (anni)", CONTRACTS, {"faces": [1, 1, 2, 2, 3, 3]}, _list, _CONTRACTS),
        ("rescind", "4.02", "Incasso massimo da un rescisso", CONTRACTS,
         {"rescind_proceeds_cap": {"P": 150, "D": 150, "C": 400, "A": 600}}, _by_role, _CONTRACTS),
        ("clause", "4.03", "Clausola: prezzo per 2 e per 3 anni", CONTRACTS,
         {"thresholds": {"P": [100, 150], "D": [100, 150], "C": [300, 500], "A": [600, 1000]}}, _by_role, _CONTRACTS),
        ("u21", "5.10", "Scommessa Under 21 (anni)", CONTRACTS, {"u21_years": 3}, _num, _CONTRACTS),
        ("same_roles", "5.04", "Scambi alla pari: stessi ruoli da una parte e dall'altra", LEAGUE,
         {"trades_same_roles": True}, _yes, _SETTINGS),
    ]),
]

# Quello che il programma non fa da solo: (articolo, regola, cosa fare).
BY_HAND = [
    ("1.03", "Gol vittoria e gol pareggio", "Nessun file di voti li riporta: segnali in Giornate, scheda Voti."),
    ("6.02", "Coppa Lugnanese", "Nuova Competizione, Coppa a Eliminazione: scegli «prime 8 dopo la giornata 8», "
                                "andata e ritorno, finale secca. Il tabellone esce da solo."),
    ("6.03", "Coppe europee", "Nuova Competizione, Coppe europee: crea il girone a 8, la Champions e l'Europa League "
                              "insieme, coi premi del testo. I tabelloni escono da soli."),
    ("7", "Formazione non consegnata", "Il programma usa sempre l'ultima formazione salvata. Alla seconda volta togli i punti "
                                       "in Competizioni, riquadro Penalità."),
    ("7", "Mancato pagamento", "50 punti in meno: Competizioni, riquadro Penalità."),
    ("7", "6 politico", "Non è automatico: scrivi i totali delle squadre in Giornate, Voti, Punteggi a mano."),
    ("7", "Modulo d'asta sbagliato", "Multa di 200 FM di tetto: Stagione, Rettifica tetto."),
]


def _season(league):
    return Season.objects.filter(league=league, is_current=True).first()


def _now(league):
    season = _season(league)
    return {
        SCORING: scoring.effective_rules(season.rules if season else None),
        SALARY: salary_rules(league),
        CONTRACTS: contract_rules(league),
    }


def _plain(v):
    """Per confrontare: 3 e 3.0, liste e tuple, l'ordine delle fasce."""
    if isinstance(v, dict):
        return {k: _plain(x) for k, x in v.items() if x not in (None, "")}
    if isinstance(v, (list, tuple)):
        rows = [_plain(x) for x in v]
        return sorted(rows) if rows and isinstance(rows[0], list) else rows
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else v


def _text(values, fmt):
    if fmt is not None:
        return fmt(next(iter(values.values())))
    return " · ".join(_yes(v) if isinstance(v, bool) else _num(v) for k, v in values.items() if k != "slot_limits")


def compare(league):
    """Le voci a gruppi: ``now``, ``wanted`` (testi) e ``same``."""
    now = _now(league)
    groups = []
    for title, items in ITEMS:
        rows = []
        for key, article, label, store, wanted, fmt, page in items:
            if key in ("roster", "bench") and league.is_mantra:
                continue                    # regole per ruolo: solo Classic
            have = {f: getattr(league, f) if store == LEAGUE else now[store].get(f) for f in wanted}
            text = _text(have, fmt)
            if key == "roster" and not league.slot_limits:
                text = "nessun limite"
            rows.append({"key": key, "article": article, "label": label, "now": text, "wanted": _text(wanted, fmt),
                         "same": _plain(have) == _plain(wanted), "page": page[0], "anchor": page[1]})
        groups.append({"title": title, "rows": rows})
    return groups


@transaction.atomic
def apply(league, keys):
    """Scrive nella lega le voci scelte che sono diverse. Ritorna le etichette
    applicate. I punteggi già calcolati restano: li rifà ``recompute_season``."""
    league = League.objects.select_for_update().get(pk=league.pk)
    different = {r["key"] for g in compare(league) for r in g["rows"] if not r["same"]}
    chosen = [i for _t, items in ITEMS for i in items if i[0] in set(keys) & different]
    season = _season(league)
    if season is None and any(i[3] == SCORING for i in chosen):
        from .competitions import ensure_league_season_and_competitions
        season, _comps = ensure_league_season_and_competitions(league)
    rules = {SCORING: dict(season.rules or {}) if season else {}, SALARY: dict(league.salary_rules or {}),
             CONTRACTS: dict(league.contract_rules or {})}
    for _key, _article, _label, store, wanted, _fmt, _page in chosen:
        if store == LEAGUE:
            for field, value in wanted.items():
                setattr(league, field, value)
            continue
        rules[store].update(wanted)
        if store == SCORING and rules[store].get("off"):        # una voce spenta si riaccende
            rules[store]["off"] = [k for k in rules[store]["off"] if k not in wanted]
    if chosen:
        league.salary_rules, league.contract_rules = rules[SALARY], rules[CONTRACTS]
        league.save()
        if season is not None:
            season.rules = rules[SCORING]
            season.save(update_fields=["rules"])
    return [i[2] for i in chosen], any(i[3] == SCORING for i in chosen)
