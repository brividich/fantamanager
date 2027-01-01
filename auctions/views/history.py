"""Storico della lega: console e app mostrano lo stesso partial
(_season_history.html) con i dati di ``services.history.league_history``."""
from urllib.parse import urlencode

from django.contrib import messages
from django.http import HttpResponseForbidden
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from ..models import League
from ..services.history import league_history, past_winners, save_past_winner, season_key
from .common import (_app_ctx, back_to_page, current_league, manageable_leagues, staff_member_required,
                     user_can_manage_league)


def _history_ctx(request, league, can_edit):
    """I dati di ``_season_history.html``; per chi gestisce la lega anche il
    riquadro «Vincitori degli anni passati»."""
    ctx = {"history": league_history(league), "can_edit_history": can_edit}
    if can_edit:
        past = past_winners(league)
        names = [c.name for s in league.seasons.all() for c in s.competitions.all()] + [p.competition for p in past]
        ctx.update({
            "history_league": league, "past_winners": past,
            "past_season": season_key(request.GET.get("stagione")),       # si aggiunge un titolo dopo l'altro
            "past_competitions": sorted(set(names)),
            "past_teams": sorted({t.display_name for t in league.participants.all()} | {p.winner_name for p in past}),
        })
    return ctx


@require_POST
def past_winner_save(request):
    """Aggiunge, corregge o toglie (``remove``) un titolo scritto a mano; lo
    stesso indirizzo per console e app."""
    raw = request.POST.get("league_id") or ""
    league = get_object_or_404(League, pk=int(raw) if raw.isdigit() else 0)
    if not request.user.is_authenticated or not user_can_manage_league(request.user, league):
        return HttpResponseForbidden("Solo chi gestisce la lega può cambiare l'albo d'oro.")
    season = season_key(request.POST.get("season"))
    remove = request.POST.get("remove") or ""
    if remove.isdigit():
        row = league.past_winners.filter(pk=int(remove)).first()
        if row is not None:
            row.delete()
            messages.success(request, f"Tolto dall'albo d'oro: {row.competition} {row.season}, {row.winner_name}.")
    else:
        try:
            row, new = save_past_winner(league, request.POST.get("season"), request.POST.get("competition"), request.POST.get("winner"))
            messages.success(request, f"{'Aggiunto all' if new else 'Corretto nell'}'albo d'oro: {row.competition} {row.season}, {row.winner_name}.")
        except ValueError as exc:
            messages.error(request, str(exc))
    return redirect(back_to_page(request, "admin_storico", f"?{urlencode({'stagione': season})}#passati" if season else "#passati"))


@staff_member_required
def admin_storico(request):
    league = current_league(request)
    if league is None:
        return redirect("dashboard")
    if not user_can_manage_league(request.user, league):
        return HttpResponseForbidden("Non hai i permessi per gestire questa lega.")
    return render(request, "auctions/admin_storico.html", {
        **_history_ctx(request, league, can_edit=True),
        "current_league": league,
        "leagues": manageable_leagues(request.user),
        "console_section": "Storico",
        "console_active": "storico",
    })


def app_storico(request):
    _participant, ctx = _app_ctx(request, "lega")
    if ctx is None:
        from .app import _redirect_login
        return _redirect_login(request, ctx)
    league = ctx["app_league"]
    if league is None:
        return redirect("app_home")
    can_edit = (request.user.is_authenticated and not ctx.get("viewing_as")
                and user_can_manage_league(request.user, league))
    ctx.update(_history_ctx(request, league, can_edit))
    return render(request, "auctions/app_storico.html", ctx)
