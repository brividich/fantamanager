"""Shared helpers, decorators, and context builders for HTTP views."""
import re
from functools import wraps

from asgiref.sync import async_to_sync
from channels.layers import get_channel_layer
from django.conf import settings
from django.contrib.auth import get_user_model
from django.db.models import Q
from django.http import Http404, JsonResponse
from django.shortcuts import get_object_or_404, redirect
from django.urls import reverse
from django.utils.http import url_has_allowed_host_and_scheme

from .. import remote, services
from ..models import Auction, League, Participant, Player


def staff_member_required(view):
    """Enforces user authentication for administrative and regia views.

    1. Unauthenticated users are redirected to login (or receive HTTP 401 for AJAX/POST).
    2. Requests arriving through an internet tunnel additionally require the regia PIN gate.
    """
    @wraps(view)
    def wrapped(request, *args, **kwargs):
        if not getattr(request, "user", None) or not request.user.is_authenticated:
            if request.headers.get("X-Requested-With") == "XMLHttpRequest"                     or request.method == "POST":
                return JsonResponse({"ok": False, "error": "unauthenticated"}, status=401)
            return redirect(f"{reverse('login')}?next={request.get_full_path()}")

        if remote.request_is_remote(request) and not request.session.get("regia_unlocked"):
            if request.headers.get("X-Requested-With") == "XMLHttpRequest"                     or request.method == "POST":
                return JsonResponse({"ok": False, "error": "regia_locked"}, status=403)
            return redirect(f"{reverse('regia_unlock')}?next={request.get_full_path()}")
        return view(request, *args, **kwargs)
    return wrapped


def regia_pin_lockout_error(request=None):
    """The message to show while this client's PIN attempts are locked out, else ""."""
    remaining = remote.regia_pin_lockout_remaining(request)
    return f"Troppi tentativi. Riprova tra {int(remaining)} secondi." if remaining > 0 else ""


def try_regia_pin(request):
    """Check the posted ``pin`` against the one minted for the tunnel.

    Returns "" once the session is unlocked, else the error to show. Every PIN
    form goes through here so they all share the same per-client lockout (see
    ``remote.regia_pin_register_failure``). There is no fallback PIN: until a tunnel has minted one,
    nothing unlocks.
    """
    error = regia_pin_lockout_error(request)
    if error:
        return error
    given = re.sub(r"\D", "", request.POST.get("pin", ""))
    if given and given == remote.regia_pin():
        remote.regia_pin_register_success(request)
        request.session["regia_unlocked"] = True
        return ""
    remote.regia_pin_register_failure(request)
    return regia_pin_lockout_error(request) or "PIN errato: controllalo sul PC che ospita l'asta e riprova."


def safe_next(request, fallback):
    """The ``next`` target from GET or POST, or ``fallback`` if it leaves this site.

    Stops a crafted link (``?next=https://evil.example/`` or the protocol-relative
    ``//evil.example/``) from bouncing someone off-site right after they log in.
    """
    target = request.GET.get("next") or request.POST.get("next") or ""
    if target and url_has_allowed_host_and_scheme(
            target, allowed_hosts={request.get_host()}, require_https=request.is_secure()):
        return target
    return fallback


# --- Shared helpers ---------------------------------------------------------

def participant_join_url(request, participant, auction=None, base=None):
    """Absolute, tokenised join link that recognises the team automatically.

    Built on the most useful address available (see ``remote.best_base_url``):
    the public tunnel when it is open, otherwise this machine's LAN IP — the
    regia opens the console on ``localhost``, and a ``localhost`` link is useless
    on somebody else's phone.

    Naming an ``auction`` makes the link land straight on that auction's bidding
    page: scanning a team's QR should put that manager in the auction, not on a
    menu.
    """
    return (base or remote.best_base_url(request)) + _join_path(participant, auction)


def _join_path(participant, auction=None):
    """Senza asta: il link d'invito della squadra (/invito/<token>/), uno solo
    per email, pagina Squadre, QR e condivisione. Con un'asta: il link che
    porta dritto nell'asta, come la sera in sala."""
    if auction is None and participant.public_token:
        return reverse("invite", args=[participant.public_token])
    path = reverse("join") + "?t=" + (participant.public_token or "")
    if auction is not None:
        path += f"&a={auction.id if hasattr(auction, 'id') else auction}"
    return path


def participant_lan_join_url(request, participant, auction=None):
    """The same join link on the *wifi* address, or "" when it adds nothing.

    With the tunnel open every handed-out link points at the public address —
    correct for managers who are elsewhere, a needless detour for the phones in
    the room. This is the local twin to give them instead.
    """
    lan = remote.lan_url(request)
    if not lan or lan.rstrip("/") == remote.best_base_url(request).rstrip("/"):
        return ""
    return lan + _join_path(participant, auction)


def broadcast_state(auction):
    layer = get_channel_layer()
    if layer is None:
        return
    async_to_sync(layer.group_send)(
        f"auction_{auction.id}",
        {"type": "state.update", "state": services.serialize_state(auction)},
    )


def _refund_mode(request, default=Auction.RefundMode.PURCHASE):
    """Read+validate the svincolo refund policy from a POST (creation/edit)."""
    m = request.POST.get("release_refund_mode", default)
    return m if m in Auction.RefundMode.values else default


def _opening_price_mode(request, default=Auction.OpeningPriceMode.QUOTAZIONE):
    """Read+validate the per-player opening price policy from a POST."""
    m = request.POST.get("opening_price_mode", default)
    return m if m in Auction.OpeningPriceMode.values else default


def _flow_mode(request, default=Auction.FlowMode.CALL):
    m = request.POST.get("flow_mode", default)
    return m if m in Auction.FlowMode.values else default


def _call_order(request, default=Auction.CallOrder.PDCA):
    m = request.POST.get("call_order", default)
    return m if m in Auction.CallOrder.values else default


def _within_role(request, default=Auction.WithinRole.QUOTA):
    m = request.POST.get("within_role_order", default)
    return m if m in Auction.WithinRole.values else default


# --- Current auction (the console's thread through the whole product) -------

SESSION_AUCTION_KEY = "current_auction_id"
SESSION_LEAGUE_KEY  = "selected_league_id"


def _remember_auction(request, auction):
    """Pin the auction the console is working on to the browser session.

    An auction evening is one long task: once it is running, walking off to the
    listone or to the teams page and coming back must land on that auction, not
    on the start screen. The pin is dropped when the auction is closed (or gone),
    which is exactly when the start screen is the right place to be again.
    """
    if auction is None:
        request.session.pop(SESSION_AUCTION_KEY, None)
    elif auction.status == Auction.Status.CLOSED:
        request.session.pop(SESSION_AUCTION_KEY, None)
    else:
        request.session[SESSION_AUCTION_KEY] = auction.id
        if auction.league_id:
            request.session[SESSION_LEAGUE_KEY] = auction.league_id


def _outside_user_leagues(request, league):
    """True when an authenticated league admin doesn't run ``league`` — neither
    as its owner nor as one of its co-admins — so the console can't scope to it.
    """
    user = getattr(request, "user", None)
    if not (user and user.is_authenticated) or user.is_superuser:
        return False
    return not user_can_manage_league(user, league)


def target_league(request):
    """The league an action writes into or the console is scoped to.

    Resolution order:
    1. Explicit GET/POST: ?league=all, 0 or none resets the session tenant (returns None).
    2. Explicit GET/POST numeric id: updates session[SESSION_LEAGUE_KEY] and returns the League.
    3. Session: request.session[SESSION_LEAGUE_KEY].
    4. Auction pinned in session: its league (if still valid).
    5. Single league fallback: if and only if exactly 1 league exists in DB.
    6. Returns None (multi-tenant hub / unselected state).
    """
    for raw in (request.POST.get("league_id"), request.GET.get("league")):
        raw = (raw or "").strip()
        if raw.lower() in ("all", "0", "none"):
            request.session.pop(SESSION_LEAGUE_KEY, None)
            request.session.pop(SESSION_AUCTION_KEY, None)
            return None
        if raw.isdigit():
            league = League.objects.filter(pk=int(raw)).first()
            if league is not None:
                # A league admin only scopes the console to leagues they run.
                if _outside_user_leagues(request, league):
                    return None
                request.session[SESSION_LEAGUE_KEY] = league.id
                # Check if pinned auction belongs to a different league
                pinned = request.session.get(SESSION_AUCTION_KEY)
                if pinned:
                    auc = Auction.objects.filter(pk=pinned).first()
                    if auc is not None and auc.league_id != league.id:
                        request.session.pop(SESSION_AUCTION_KEY, None)
                return league

    sess_lg_id = request.session.get(SESSION_LEAGUE_KEY)
    if sess_lg_id:
        league = League.objects.filter(pk=sess_lg_id).first()
        if league is not None:
            if _outside_user_leagues(request, league):
                request.session.pop(SESSION_LEAGUE_KEY, None)
                return None
            return league
        request.session.pop(SESSION_LEAGUE_KEY, None)

    pinned = request.session.get(SESSION_AUCTION_KEY)
    if pinned:
        auction = Auction.objects.filter(pk=pinned).select_related("league").first()
        if auction is not None and auction.league_id:
            if _outside_user_leagues(request, auction.league):
                request.session.pop(SESSION_AUCTION_KEY, None)
                return None
            request.session[SESSION_LEAGUE_KEY] = auction.league_id
            return auction.league

    user = getattr(request, "user", None)
    if user and user.is_authenticated and not user.is_superuser:
        owned = list(manageable_leagues(user)[:2])
        if len(owned) == 1:
            request.session[SESSION_LEAGUE_KEY] = owned[0].id
            return owned[0]
        return None

    leagues = list(League.objects.all()[:2])
    if len(leagues) == 1:
        request.session[SESSION_LEAGUE_KEY] = leagues[0].id
        return leagues[0]
    return None


def user_can_manage_league(user, league):
    """True when ``user`` may administer ``league``.

    Superusers manage everything; a league admin manages the leagues they own
    or are listed in league.admins.
    """
    if league is None or user is None or not user.is_authenticated:
        return False
    if user.is_superuser:
        return True
    if league.owner_id is not None and league.owner_id == user.id:
        return True
    if hasattr(league, "admins") and league.admins.filter(id=user.id).exists():
        return True
    return False


def user_can_manage(user, obj):
    """True when ``user`` may administer ``obj`` — an auction, a team, a player:
    anything that hangs off a league.

    The object's league decides, as in ``user_can_manage_scope``: an object
    with no league is superuser-only.
    """
    return user_can_manage_scope(user, obj.league)


def forbidden_json():
    return JsonResponse({"ok": False, "error": "forbidden"}, status=403)


def mixed_leagues(*objs):
    """True when the given auction/team/player objects (``None`` skipped) do
    not all belong to one league.

    Managing each of them is not enough: an admin who runs two leagues could
    otherwise sell one league's player to the other's team, and the services
    below the views never compare leagues.
    """
    return len({o.league_id for o in objs if o is not None}) > 1


def league_mismatch_json():
    return JsonResponse({"ok": False, "error": "league_mismatch"}, status=400)


def managed_or_403(request, model, pk):
    """``(obj, None)`` when the user may administer ``model`` #``pk``, else
    ``(None, 403 response)``. A missing object (or a junk id) is a 404.

    ``staff_member_required`` only proves the user is logged in; every admin
    view acting on an object by id goes through this before touching it.
    """
    try:
        pk = int(pk)
    except (TypeError, ValueError):
        raise Http404
    obj = get_object_or_404(model.objects.select_related("league"), pk=pk)
    if not user_can_manage(request.user, obj):
        return None, forbidden_json()
    return obj, None


def form_int(raw, default, *, min_value=None, max_value=None):
    """An integer from a form or query field: blank or junk gives ``default``
    (never a 500), and the result is clamped to [min_value, max_value]."""
    try:
        value = int(str(raw).strip()) if raw is not None and str(raw).strip() != "" else int(default)
    except (TypeError, ValueError):
        value = int(default)
    if min_value is not None:
        value = max(min_value, value)
    if max_value is not None:
        value = min(max_value, value)
    return value


def manageable_leagues(user):
    """Leagues listed in the console pickers for ``user``."""
    qs = League.objects.all()
    if not user.is_superuser:
        qs = qs.filter(Q(owner=user) | Q(admins=user)).distinct()
    return qs.order_by("name")


def lists_every_league(request):
    """Whether the public pages (portal, app login, join) may list every league.

    On a trusted LAN everybody in the room plays, so they do, as always; and
    for the superadmin. Once the app is reachable from the internet
    (``PUBLIC_TOKENS_REQUIRED``: on in Docker, and while the tunnel is open) a
    stranger must not browse other people's leagues, teams and auctions.
    """
    user = getattr(request, "user", None)
    return not settings.PUBLIC_TOKENS_REQUIRED or bool(user and user.is_superuser)


def visible_leagues(request):
    """The leagues a public page may list to this visitor: all of them (see
    ``lists_every_league``), or only the ones the visitor is part of — owned,
    with one of their teams, or the team they came in with. A stranger: none.
    """
    qs = League.objects.all()
    if lists_every_league(request):
        return qs
    mine = Q(pk__in=[])
    user = getattr(request, "user", None)
    if user and user.is_authenticated:
        mine |= Q(owner=user) | Q(participants__user=user)
    pid = request.session.get("participant_id")
    if pid:
        mine |= Q(participants__pk=pid)
    return qs.filter(mine).distinct()


def linkable_users(user):
    """Accounts ``user`` may attach to a team from the console.

    A superuser picks from everyone. An organiser only from the accounts that
    already play in one of their leagues or that they created themselves:
    anyone can sign up, so the full list of usernames and emails is not theirs
    to browse. A newcomer links their own account with the team code.
    Never a platform admin (superuser, staff) nor the president or co-admin of
    a league the organiser does not run: those logins are not theirs to hold.
    """
    User = get_user_model()
    qs = User.objects.all()
    if not user.is_superuser:
        mine = League.objects.filter(Q(owner=user) | Q(admins=user)).values("pk")
        foreign = League.objects.exclude(pk__in=mine)
        foreign_admins = User.objects.filter(
            Q(leagues__in=foreign) | Q(managed_leagues__in=foreign)).values("pk")
        qs = qs.filter(Q(pk=user.pk) | Q(teams__league__owner=user)
                       | Q(teams__league__admins=user)
                       | Q(co_teams__league__owner=user)
                       | Q(co_teams__league__admins=user)
                       | Q(managed_account__created_by=user)).distinct()
        qs = qs.exclude(~Q(pk=user.pk) & (Q(is_superuser=True) | Q(is_staff=True)
                                          | Q(pk__in=foreign_admins)))
    return qs.order_by("username")


FORBIDDEN_LEAGUE_MSG = "Non hai i permessi per gestire questa lega."


def user_can_manage_scope(user, league):
    """``user_can_manage_league``, where ``league`` None means the global pool.

    Players and teams without a league (legacy single-league data, or left
    behind by a deleted league) have no owner to delegate them to, so only
    superusers may read or write them.
    """
    if league is None:
        return bool(user is not None and user.is_authenticated and user.is_superuser)
    return user_can_manage_league(user, league)


def league_scope_or_403(request, raw_id, fallback=None):
    """The league a form writes into, checked: ``(league, None)`` or
    ``(None, error response)``.

    ``raw_id`` is the posted league pk. A blank one means ``fallback`` — the
    global pool when that is None, which only a superuser may touch. A pk that
    names no league is a 404, never a silent fall back to the global pool.
    """
    raw_id = str(raw_id or "").strip()
    if raw_id:
        league = League.objects.filter(pk=int(raw_id)).first() if raw_id.isdigit() else None
        if league is None:
            return None, JsonResponse({"ok": False, "error": "Lega non trovata."}, status=404)
    else:
        league = fallback
    if not user_can_manage_scope(request.user, league):
        return None, JsonResponse({"ok": False, "error": FORBIDDEN_LEAGUE_MSG}, status=403)
    return league, None


def current_league(request):
    """The league the console is showing. In a multi-tenant setup with >1 league
    and no selection made, returns None so callers can display the tenant hub/picker."""
    return target_league(request)


def current_auction(request, league=None):
    """The auction the console is on: ?auction= wins, else the pinned one.

    Falls back to the league's live/ready auction only when a league is explicitly
    given or scoped, preventing cross-tenant auction bleed.
    """
    raw = (request.GET.get("auction") or "").strip()
    if raw.isdigit():
        auc = Auction.objects.filter(pk=int(raw)).first()
        if auc is not None and (league is None or auc.league_id == league.id):
            return auc

    pinned = request.session.get(SESSION_AUCTION_KEY)
    if pinned:
        auction = Auction.objects.filter(pk=pinned).exclude(
            status=Auction.Status.CLOSED).first()
        if auction is not None and (league is None or auction.league_id == league.id):
            return auction
        elif auction is not None and league is not None and auction.league_id != league.id:
            request.session.pop(SESSION_AUCTION_KEY, None)

    if league is not None:
        return (Auction.objects.filter(league=league, status=Auction.Status.LIVE).first()
                or Auction.objects.filter(league=league, status=Auction.Status.PAUSED).first())
    return None


def _session_participant(request):
    pid = request.session.get("participant_id")
    if pid:
        p = Participant.objects.filter(pk=pid, is_active=True).first()
        if p:
            return p
    user = getattr(request, "user", None)
    if user and user.is_authenticated:
        # Only an account with a single team gets it by default: with teams in
        # several leagues the login asks which one (never the database order).
        mine = list(Participant.objects.of_user(user).filter(is_active=True)[:2])
        p = mine[0] if len(mine) == 1 else None
        if p:
            request.session["participant_id"] = p.id
            request.session["display_name"] = p.display_name
            if p.league_id is not None:
                request.session[SESSION_LEAGUE_KEY] = p.league_id
            return p
    return None


_ROLE_LABELS = [("P", "Portieri"), ("D", "Difensori"), ("C", "Centrocampisti"), ("A", "Attaccanti")]


def _app_active_auction(league):
    """The auction a manager can jump into for this league: LIVE/PAUSED first,
    then READY. Returns None when there's nothing joinable."""
    qs = Auction.objects.all()
    if league is not None:
        qs = qs.filter(league=league)
    else:
        qs = qs.filter(league__isnull=True)
    order = {"LIVE": 0, "PAUSED": 1, "READY": 2}
    joinable = sorted(
        (a for a in qs if a.status in order),
        key=lambda a: (order[a.status], -a.id),
    )
    return joinable[0] if joinable else None


def _app_standings(league, me_id):
    """League teams ranked by roster size then remaining credits — a colpo
    d'occhio until real league scoring exists."""
    qs = Participant.objects.filter(is_active=True)
    qs = qs.filter(league=league) if league is not None else qs.filter(league__isnull=True)
    owned_counts = {}
    for pid in Player.objects.filter(owner__in=qs).values_list("owner_id", flat=True):
        owned_counts[pid] = owned_counts.get(pid, 0) + 1
    rows = [{
        "name": p.display_name,
        "owned": owned_counts.get(p.id, 0),
        "spent": p.spent_credits,
        "remaining": p.remaining_credits,
        "is_me": p.id == me_id,
    } for p in qs]
    rows.sort(key=lambda r: (-r["owned"], -float(r["remaining"]), r["name"].lower()))
    return rows


def app_admin_leagues(user):
    """Leagues ``user`` runs from the console — the same set /dashboard/ lists:
    every league for a superuser, the ones they own or co-administer for a
    league admin."""
    if user is None or not user.is_authenticated:
        return []
    return list(manageable_leagues(user))


def app_admin_league(request, admin_leagues, participant=None):
    """The league the app's Regia works on, or None when the user runs none.

    ``?league=`` wins and is remembered, so the console follows the app (and
    vice versa: both read the same session key). Then the league the console
    was last on, then the one of the team being viewed, then the first.
    """
    if not admin_leagues:
        return None
    by_id = {lg.id: lg for lg in admin_leagues}
    raw = (request.GET.get("league") or "").strip()
    if raw.isdigit() and int(raw) in by_id:
        request.session[SESSION_LEAGUE_KEY] = int(raw)
        return by_id[int(raw)]
    sess = request.session.get(SESSION_LEAGUE_KEY)
    if sess in by_id:
        return by_id[sess]
    if participant is not None and participant.league_id in by_id:
        return by_id[participant.league_id]
    return admin_leagues[0]


# Pagine della console che l'app (Regia) apre nella sua cornice: nome della
# pagina in console -> nome della stessa pagina nell'app. Stessa view, stesso
# template; cambia solo la cornice (``page_frame``).
APP_PAGES = {
    "admin_participants": "app_regia_teams",
    "admin_footballers": "app_footballers",
    "admin_giornate": "app_giornate",
    "admin_giornata_lock": "app_giornata_lock",
    "admin_market_trades": "app_regia_trades",
    "admin_contracts": "app_regia_contracts",
    "admin_season": "app_regia_season",
    # Lo storico nell'app è la pagina della Lega che vedono anche i manager.
    "admin_storico": "app_storico",
    # Anche il tabellone del budget: nell'app è la pagina della Lega per tutti.
    "admin_tabellone": "app_tabellone",
    "admin_fantapazz": "app_regia_import",
    "admin_export": "app_regia_export",
    "admin_config": "app_regia_config",
    "admin_league_settings": "app_regia_league_settings",
    "admin_regolamento": "app_regia_regolamento",
    "admin_lineup_import": "app_regia_lineup_import",
    "admin_competitions": "app_regia_competitions",
    "admin_calendar_import": "app_regia_calendar_import",
    "admin_market_dashboard": "app_regia_market",
    "admin_market_buste": "app_regia_buste",
    "admin_market_repair": "app_regia_market_auction",
    "admin_market_moves": "app_regia_moves",
    "admin_market_session": "app_regia_market_session",
    "admin_auction_wizard": "app_regia_auction_wizard",
    # La Dashboard della console nell'app è la Regia.
    "admin_dashboard": "app_regia",
    # Il mio account (privacy): per tutti, non solo per chi gestisce leghe.
    "account": "app_account",
    # «Nuova lega»: il wizard e la sua pagina «Lega pronta».
    "admin_setup": "app_regia_setup",
    "admin_setup_done": "app_regia_setup_done",
}


def in_app(request):
    """La richiesta arriva dall'app (/app/…), non dalla console."""
    return request is not None and request.path.startswith("/app/")


def app_page_url(request, name, *args):
    """L'indirizzo della pagina ``name``: quello dell'app se la richiesta
    viene dall'app e la pagina ce l'ha, altrimenti quello della console."""
    if in_app(request) and name in APP_PAGES:
        return reverse(APP_PAGES[name], args=args)
    return reverse(name, args=args)


def back_to_page(request, console_name, query=""):
    """Dove torna un form dopo l'azione: la pagina da cui parte (``next``,
    console o app, solo indirizzi del sito) senza la sua query, più ``query``;
    senza ``next`` la pagina ``console_name`` della console."""
    base = safe_next(request, "").split("#")[0].split("?")[0] or reverse(console_name)
    return base + query


def page_frame(request, league, own_messages=False):
    """La cornice di una pagina della console: la console stessa, o l'app
    (Regia) quando la pagina è aperta da /app/regia/….

    ``own_messages``: la pagina mostra già i messaggi, l'app non li ripete.
    """
    if not in_app(request):
        return {"page_frame": "auctions/_frame_console.html"}
    _participant, ctx = _app_ctx(request, "regia")
    ctx = dict(ctx or {})
    ctx.update({
        "page_frame": "auctions/_frame_app.html",
        "app_league": league,
        "active_auction": _app_active_auction(league),
        "manages_app_league": league is not None,
        "page_messages": own_messages,
    })
    return ctx


def _app_ctx(request, active_tab):
    """Shared shell context. Returns (participant, ctx).

    ``ctx`` is None only when there's nobody to show the app to (caller sends
    them to the login). A league admin without a team of their own still gets a
    context — with ``participant`` None — so the app can open on the Regia
    instead of asking them to log in as somebody's team.
    """
    participant = _session_participant(request)
    user = getattr(request, "user", None)
    admin_leagues = app_admin_leagues(user)
    if participant is None and not admin_leagues:
        return None, None
    if participant is not None:
        league = participant.league
    else:
        league = app_admin_league(request, admin_leagues)
    admin_ids = {lg.id for lg in admin_leagues}
    return participant, {
        "participant": participant,
        "app_league": league,
        "active_tab": active_tab,
        "active_auction": _app_active_auction(league),
        # The Regia tab and the "Console" door show up for league admins only.
        "is_app_admin": bool(admin_leagues),
        "admin_leagues": admin_leagues,
        "manages_app_league": league is not None and league.id in admin_ids,
        # An admin looking at the app through a team that isn't theirs: the
        # shell says so, and offers the way back to the Regia.
        "viewing_as": bool(
            admin_leagues and participant is not None
            and participant.league_id in admin_ids
            and not participant.has_account(user)
        ),
    }


def version_status_api(request):
    """Public API endpoint returning the running build version and active engine details."""
    from liveauction import __version__
    from django.db import connection
    from ..context_processors import build_info
    sha, date = build_info()
    return JsonResponse({
        "app": "FantaManager",
        "version": __version__,
        "build": sha,
        "build_date": date,
        "database_engine": connection.vendor,
        "features": [
            "hybrid_league_cockpit",
            "clean_league_urls",
            "roster_by_role_pdca",
            "team_quick_actions",
            "postgresql_support",
        ],
    })


def password_problem(password, user=None):
    """Django's password validators (length, common, all digits, too close to
    the account's name), as one Italian sentence; "" when it is fine. Every
    form that sets a password chosen by a person goes through this."""
    from django.contrib.auth.password_validation import validate_password
    from django.core.exceptions import ValidationError

    try:
        validate_password(password, user)
    except ValidationError as exc:
        parts = []
        for err in exc.error_list:
            if err.code == "password_too_short":
                # Django non ha questa frase in italiano: usciva in inglese.
                parts.append(f"La password è troppo corta: servono almeno {err.params['min_length']} caratteri.")
            else:
                parts.extend(err.messages)
        return " ".join(parts)
    return ""
