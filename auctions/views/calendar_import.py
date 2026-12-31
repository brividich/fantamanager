"""Carica calendario: le partite di un campionato da un testo incollato o da un file."""
from django.contrib import messages
from django.http import HttpResponseForbidden
from django.shortcuts import redirect, render

from ..services.calendar_import import calendar_text, importable, read_calendar, save_calendar
from ..services.competitions import ensure_league_season_and_competitions
from ..services.lineup_import import MAX_TEXT, text_from_file
from .common import (app_page_url, current_league, page_frame, staff_member_required, target_league,
                     user_can_manage_league)
from .lineup_import import MAX_FILE


@staff_member_required
def admin_calendar_import(request):
    """Due passi: «Controlla» mostra le giornate riconosciute senza salvare nulla,
    «Salva» scrive le partite. Stessa view in console e app."""
    league = target_league(request) or current_league(request)
    if league is None:
        messages.info(request, "Non gestisci ancora nessuna lega: creane una e poi torna qui.")
        return redirect(app_page_url(request, "admin_setup"))
    if not user_can_manage_league(request.user, league):
        return HttpResponseForbidden("Non hai i permessi per gestire questa lega.")

    season, _competitions = ensure_league_season_and_competitions(league)
    comps = importable(season) if season else []
    wanted = request.POST.get("comp") or request.GET.get("comp")
    comp = next((c for c in comps if str(c.id) == wanted), comps[0] if comps else None)
    page = app_page_url(request, "admin_competitions")

    text, report = "", None
    if request.method == "POST" and comp is not None:
        text = (request.POST.get("text") or "")[:MAX_TEXT]
        upload = request.FILES.get("file")
        if upload is not None:
            try:
                if upload.size > MAX_FILE:
                    raise ValueError("Il file è troppo grande (più di 5 MB): copia il calendario e incollalo nel riquadro.")
                text = text_from_file(upload.read(), upload.name)[:MAX_TEXT]
            except ValueError as exc:
                messages.error(request, str(exc).replace("le formazioni e incollale", "il calendario e incollalo"))
        if request.POST.get("action") == "save":
            done = save_calendar(comp, text, results=request.POST.get("results") == "1",
                                 clear_rest=request.POST.get("clear_rest") == "1")
            if done["days"]:
                messages.success(request, f"«{comp.name}»: calendario salvato, {done['days']} giornate e {done['fixtures']} partite"
                                 + (f". Risultati caricati per {done['results']} giornate: la classifica è aggiornata." if done["results"] else "."))
                return redirect(f"{page}?league={league.id}&comp={comp.id}")
            messages.warning(request, "Calendario non salvato: nessuna giornata è completa. Correggi il testo e premi «Controlla».")
        elif not text.strip() and upload is None:
            messages.warning(request, "Il riquadro è vuoto: incolla il calendario, o scegli un file, e premi «Controlla».")
        if text.strip():
            report = read_calendar(comp, text)
            if not report["rows"]:
                report = None
                messages.error(request, "Non ho riconosciuto nessuna giornata. Il testo deve avere «Giornata 1» e sotto le "
                                        "partite, coi nomi delle squadre come nella pagina Squadre.")
    elif comp is not None and request.GET.get("testo") == "attuale":
        text = calendar_text(comp)

    return render(request, "auctions/admin_calendar_import.html", {
        **page_frame(request, league, own_messages=True),
        "current_league": league,
        "comps": comps,
        "comp": comp,
        "text": text,
        "report": report,
        "problems": [r for r in report["rows"] if r["problem"]] if report else [],
        "competitions_url": f"{page}?league={league.id}" + (f"&comp={comp.id}" if comp else ""),
        "here": request.path,
        "console_section": "Competizioni & Calendari",
        "console_active": "competitions",
    })
