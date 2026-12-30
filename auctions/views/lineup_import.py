"""Carica formazioni: da un testo incollato o da un file, per tutte le squadre."""
from django.contrib import messages
from django.http import HttpResponseForbidden
from django.shortcuts import redirect, render
from django.urls import reverse

from ..models import Giornata
from ..services.formation import is_editable, target_giornata
from ..services.lineup_import import MAX_TEXT, read_lineups, save_lineups, text_from_file
from .common import (app_page_url, current_league, form_int, in_app, page_frame, staff_member_required,
                     target_league, user_can_manage_league)

MAX_FILE = 5 * 1024 * 1024


@staff_member_required
def admin_lineup_import(request):
    """Due passi: «Controlla» mostra che cosa è stato riconosciuto senza salvare
    nulla, «Salva» scrive le formazioni complete. Stessa view in console e app."""
    league = target_league(request) or current_league(request)
    if league is None:
        messages.info(request, "Non gestisci ancora nessuna lega: creane una e poi torna qui.")
        return redirect(app_page_url(request, "admin_setup"))
    if not user_can_manage_league(request.user, league):
        return HttpResponseForbidden("Non hai i permessi per gestire questa lega.")

    giornate = list(Giornata.objects.filter(season__league=league, season__is_current=True).order_by("number"))
    number = form_int(request.POST.get("giornata") or request.GET.get("giornata"), 0)
    giornata = next((g for g in giornate if g.number == number), None) or target_giornata(league) or (
        giornate[-1] if giornate else None)
    page = reverse("app_giornate" if in_app(request) else "admin_giornate")

    text, report = "", None
    if request.method == "POST" and giornata is not None:
        text = (request.POST.get("text") or "")[:MAX_TEXT]
        upload = request.FILES.get("file")
        if upload is not None:
            try:
                if upload.size > MAX_FILE:
                    raise ValueError("Il file è troppo grande (più di 5 MB): copia le formazioni e incollale nel riquadro.")
                text = text_from_file(upload.read(), upload.name)[:MAX_TEXT]
            except ValueError as exc:
                messages.error(request, str(exc))
        if request.POST.get("action") == "save":
            saved, recomputed = save_lineups(league, giornata, text, request.POST.getlist("team"))
            if saved:
                messages.success(request, f"Giornata {giornata.number}: salvate {len(saved)} formazioni ("
                                 + ", ".join(t.display_name for t in saved) + ")"
                                 + (", punteggi ricalcolati." if recomputed else "."))
                return redirect(f"{page}?league={league.id}&giornata={giornata.number}#gv-formazioni")
            messages.warning(request, "Nessuna formazione salvata: lascia la spunta su almeno una squadra e premi di nuovo «Salva».")
        elif not text.strip() and upload is None:
            messages.warning(request, "Il riquadro è vuoto: incolla le formazioni, o scegli un file, e premi «Controlla».")
        if text.strip():
            report = read_lineups(league, giornata, text)
            if not report["found"]:
                messages.error(request, "Non ho riconosciuto nessun giocatore delle rose. Controlla che nel testo ci siano "
                                        "i nomi e che le rose della lega siano caricate (Importa rose).")

    formation_page = "app_formation_edit" if in_app(request) else "admin_formation_edit"
    if report:
        for row in report["rows"]:
            row["edit_url"] = f"{reverse(formation_page, args=[row['team'].id])}?giornata={giornata.id}"
    return render(request, "auctions/admin_lineup_import.html", {
        **page_frame(request, league, own_messages=True),
        "current_league": league,
        "giornate": giornate,
        "giornata": giornata,
        "editable": giornata is not None and is_editable(giornata),
        "text": text,
        "report": report if report and report["found"] else None,
        "missing": [r for r in report["rows"] if r["state"] == "none"] if report else [],
        "giornate_url": f"{page}?league={league.id}" + (f"&giornata={giornata.number}#gv-formazioni" if giornata else ""),
        "console_section": "Giornate e voti",
        "console_active": "giornate",
    })
