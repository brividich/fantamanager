"""Maglie dei club e figurine dei calciatori, disegnate dal sito (SVG in linea).

``{% maglia player.team %}``: la maglia coi colori del club di Serie A (nome o
sigla del listone); un club sconosciuto ha la maglia grigia.
``{% figura player %}``: la foto del calciatore o, se non c'è, la maglia.
``{% divisa team %}``: i colori della squadra come variabili CSS (per ``style``).
``{% divisa_maglia team %}``: la maglia della squadra coi suoi colori.
"""
from django import template
from django.template.defaultfilters import floatformat
from django.utils.html import format_html
from django.utils.safestring import mark_safe

from ..providers.apifootball import _norm_club
from ..services.team_colors import palette, team_kit
from ..views.images import local_url

register = template.Library()

# club -> (disegno, colore di base, secondo colore)
KITS = {
    "atalanta": ("strisce", "#1c5fb0", "#14161a"), "bari": ("maniche", "#f4f4f0", "#c8202e"),
    "bologna": ("strisce", "#a51d2a", "#1b2c55"), "cagliari": ("meta", "#a3172b", "#17295a"),
    "como": ("tinta", "#1b55a8", "#ffffff"), "cremonese": ("strisce", "#c4202e", "#b9bec4"),
    "empoli": ("tinta", "#1c6cc4", "#ffffff"), "fiorentina": ("tinta", "#5b2d8e", "#ffffff"),
    "frosinone": ("tinta", "#f6cf1f", "#17479e"), "genoa": ("meta", "#b01c2e", "#16284f"),
    "inter": ("strisce", "#1654b8", "#101216"), "juventus": ("strisce", "#f7f7f4", "#16181b"),
    "lazio": ("tinta", "#93cdf0", "#ffffff"), "lecce": ("strisce", "#f5c518", "#c4202e"),
    "milan": ("strisce", "#c91a2b", "#141416"), "monza": ("tinta", "#cf1f30", "#ffffff"),
    "napoli": ("tinta", "#1a9bdc", "#ffffff"), "palermo": ("maniche", "#f2a6c0", "#17181b"),
    "parma": ("croce", "#f7f7f4", "#17181b"), "pisa": ("strisce", "#17479e", "#14161a"),
    "roma": ("maniche", "#8e1f2f", "#f0a81c"), "salernitana": ("tinta", "#7c1f2f", "#ffffff"),
    "sampdoria": ("fascia", "#1a56b0", "#ffffff"), "sassuolo": ("strisce", "#1f9a4c", "#14161a"),
    "spezia": ("maniche", "#f7f7f4", "#17181b"), "torino": ("tinta", "#7a1e2c", "#ffffff"),
    "udinese": ("meta", "#f7f7f4", "#17181b"), "venezia": ("maniche", "#17181b", "#e8702a"),
    "verona": ("maniche", "#18408f", "#f5cf1d"),
}
_NO_KIT = ("tinta", "#8b97a3", "#dfe4e8")

_BODY = "M16 5 4 11l4 11 6-2v23h20V20l6 2 4-11-12-6q-8 6-16 0z"
_SLEEVES = '<path fill="{0}" d="M16 5 4 11l4 11 6-2V6zM32 5l12 6-4 11-6-2V6z"/>'
_DRAWING = {
    "tinta": '<path fill="none" stroke="{0}" stroke-width="2" d="M16 5q8 6 16 0"/>',
    "strisce": '<path fill="{0}" d="M17 8h4v35h-4zM27 8h4v35h-4z"/>',
    "meta": '<path fill="{0}" d="M24 8q4 0 8-3l12 6-4 11-6-2v23H24z"/>',
    "maniche": _SLEEVES,
    "croce": '<path fill="{0}" d="M22 8h4v10h8v4h-8v21h-4V22h-8v-4h8z"/>',
    "fascia": '<path fill="{0}" d="M14 20h20v7H14z"/>',
}

def kit_for(club):
    name = _norm_club(club)
    if not name:
        return _NO_KIT
    if name in KITS:
        return KITS[name]
    if len(name) <= 3:   # sigla: INT, JUV…
        return next((k for c, k in KITS.items() if c.startswith(name)), _NO_KIT)
    words = set(name.split())
    return next((k for c, k in KITS.items() if c in words), _NO_KIT)


@register.filter
def punti(value):
    """Un voto o un totale: un decimale (6,5), due se è al quarto (6,25)."""
    try:
        quarter = round(float(value) * 100) % 10
    except (TypeError, ValueError):
        return ""
    return floatformat(value, 2 if quarter else 1)


@register.simple_tag
def maglia(club):
    drawing, base, second = kit_for(club)
    # Solo colori e disegni di questo file: il nome del club non entra nell'SVG.
    return mark_safe(
        '<svg class="fc-kit" viewBox="0 0 48 48" aria-hidden="true" focusable="false">'
        f'<path fill="{base}" d="{_BODY}"/>{_DRAWING[drawing].format(second)}'
        f'<path fill="none" stroke="#000" stroke-opacity=".35" d="{_BODY}"/></svg>')


@register.simple_tag
def figura(player):
    """La faccia della figurina: la foto del calciatore (dal sito, mai dal server
    di terzi) o la maglia del suo club."""
    if player is not None and player.photo_url:
        return format_html('<img class="fc-face" src="{}" alt="" loading="lazy">', local_url(player.photo_url))
    return maglia(getattr(player, "team", ""))


@register.simple_tag
def divisa(team):
    """I colori della squadra per un attributo ``style`` (solo #rrggbb)."""
    kit = team_kit(team)
    return mark_safe(f"--kit-a:{kit['a']};--kit-b:{kit['b']};--kit-ink:{kit['ink']}")


@register.simple_tag
def divisa_maglia(team):
    kit = team_kit(team)
    return mark_safe(
        '<svg class="fc-kit" viewBox="0 0 48 48" aria-hidden="true" focusable="false">'
        f'<path fill="{kit["a"]}" d="{_BODY}"/>{_DRAWING["strisce"].format(kit["b"])}'
        f'<path fill="none" stroke="#000" stroke-opacity=".35" d="{_BODY}"/></svg>')


@register.simple_tag
def colori_squadra(team):
    return team_kit(team)


@register.simple_tag
def colori_pronti(team=None):
    return palette(team)


@register.simple_tag
def squadre_europee(season):
    """Le 8 squadre proposte per le coppe europee (services/europa.py)."""
    from ..services.europa import qualified
    return qualified(season.league, season) if season and season.league else []


@register.simple_tag
def menu_lega(league):
    """I numeretti del menu della console (services/week.py)."""
    from ..services.week import menu_counts
    return menu_counts(league)
