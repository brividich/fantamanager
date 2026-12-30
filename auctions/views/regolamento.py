"""Il regolamento della lega a confronto con quello che il programma applica."""
from django.contrib import messages
from django.http import HttpResponseForbidden
from django.shortcuts import redirect, render
from django.views.decorators.http import require_POST

from ..models import Giornata
from ..services import regolamento
from ..services.scoring import recompute_season
from .common import (app_page_url, back_to_page, current_league, page_frame, staff_member_required,
                     target_league, user_can_manage_league)


@staff_member_required
def admin_regolamento(request):
    """Ogni articolo con un valore: com'è nella lega, com'è nel testo, dove si
    cambia a mano. Stessa view in console e app."""
    league = target_league(request) or current_league(request)
    if league is None:
        messages.info(request, "Non gestisci ancora nessuna lega: creane una e poi torna qui.")
        return redirect(app_page_url(request, "admin_setup"))
    if not user_can_manage_league(request.user, league):
        return HttpResponseForbidden("Non hai i permessi per gestire questa lega.")
    groups = regolamento.compare(league)
    for g in groups:
        g["different"] = sum(1 for r in g["rows"] if not r["same"])
    return render(request, "auctions/admin_regolamento.html", {
        **page_frame(request, league, own_messages=True),
        "current_league": league,
        "groups": groups,
        "different": sum(g["different"] for g in groups),
        "equal": sum(1 for g in groups for r in g["rows"] if r["same"]),
        "by_hand": regolamento.BY_HAND,
        "regolamento_name": regolamento.NAME,
        "played": Giornata.objects.filter(season__league=league, season__is_current=True,
                                          status=Giornata.Status.SCORED).count(),
        "console_section": "Impostazioni lega",
        "console_active": "league_settings",
    })


@staff_member_required
@require_POST
def admin_regolamento_apply(request):
    league = target_league(request) or current_league(request)
    if league is None or not user_can_manage_league(request.user, league):
        return HttpResponseForbidden("Non hai i permessi per gestire questa lega.")
    done, scoring_changed = regolamento.apply(league, request.POST.getlist("item"))
    if not done:
        messages.warning(request, "Nessuna voce scelta: metti la spunta su quelle da applicare e premi di nuovo.")
    else:
        messages.success(request, f"Applicate {len(done)} voci: " + ", ".join(done) + ".")
    if done and scoring_changed:
        season = league.seasons.filter(is_current=True).first()
        if request.POST.get("recompute") == "1":
            n = recompute_season(season)
            messages.info(request, f"Ricalcolate {n} giornate già giocate con le nuove regole.")
        elif season.giornate.filter(status=Giornata.Status.SCORED).exists():
            messages.info(request, "Le giornate già giocate restano com'erano. Se le vuoi con le nuove regole: "
                                   "Giornate, scheda Regole, «Ricalcola le giornate già giocate» e Salva.")
    return redirect(back_to_page(request, "admin_regolamento", f"?league={league.id}"))
