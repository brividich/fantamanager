"""I due colori di ogni squadra: la divisa che l'app mette in testata e sulle
schede. Chi non li ha scelti ne ha due suoi lo stesso, sempre gli stessi."""
import re

HEX = re.compile(r"^#[0-9a-f]{6}$")

# Coppie già viste sui campi: buone da scegliere con un tocco e come divisa di
# chi non ha ancora scelto.
PALETTE = [
    ("#7d1730", "#68a9d6"), ("#17479e", "#101820"), ("#c81e2c", "#14161a"), ("#1d6b3b", "#ffffff"),
    ("#14161a", "#f7f7f4"), ("#8e1f2f", "#f0a81c"), ("#1b55a8", "#ffffff"), ("#5b2d8e", "#ffffff"),
    ("#f2c318", "#17479e"), ("#0f6f73", "#f4a62a"), ("#d8501f", "#1b2c55"), ("#1b2c55", "#c8202e"),
]


def clean_color(raw):
    """``#rrggbb`` minuscolo, o "" se non è un colore."""
    raw = str(raw or "").strip().lower()
    return raw if HEX.match(raw) else ""


def _luminance(color):
    parts = [int(color[i:i + 2], 16) / 255 for i in (1, 3, 5)]
    r, g, b = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in parts]
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def ink_on(color):
    """Bianco o nero: quello che si legge meglio sopra ``color``."""
    lum = _luminance(color)
    return "#ffffff" if 1.05 / (lum + 0.05) >= (lum + 0.05) / 0.05 else "#000000"


def team_kit(team):
    """``{"a", "b", "ink"}``: i colori della squadra e il testo da metterci sopra."""
    a, b = clean_color(getattr(team, "color_a", "")), clean_color(getattr(team, "color_b", ""))
    if not a or not b:
        pair = PALETTE[(getattr(team, "id", None) or 0) % len(PALETTE)]
        a, b = a or pair[0], b or pair[1]
    return {"a": a, "b": b, "ink": ink_on(a)}


def palette(team=None):
    """Le coppie da scegliere con un tocco, con quella in uso segnata."""
    now = team_kit(team) if team is not None else None
    return [{"a": a, "b": b, "on": bool(now and now["a"] == a and now["b"] == b)} for a, b in PALETTE]
