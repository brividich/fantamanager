"""Le regole della giornata viste da chi gioca: posto lasciato vuoto da un
ceduto, cambi del Mantra, formazioni degli altri prima del via, classifica
Battle Royale. In fondo: ogni pagina, app e console, su una lega che ha già
giocato sei giornate con le competizioni predefinite."""
from decimal import Decimal

from django.contrib.auth.models import User
from django.test import SimpleTestCase, TestCase
from django.urls import get_resolver, reverse

from .. import scoring, services
from ..models import (Fixture, Formation, Giornata, GiornataScore, League, MatchdayFormation, Participant,
                      Player, PlayerPerformance)
from ..services.competitions import (compute_competition_standings, ensure_league_season_and_competitions,
                                     get_fixture_details)
from ..services.formation import admin_save_matchday_formation, formation_state, lock_formations, save_formation

CLASSIC = (("P", 2), ("D", 5), ("C", 4), ("A", 4))


class Base(TestCase):
    TEAMS = 2

    def setUp(self):
        self.owner = User.objects.create_user("presidente_gr", password="pw", is_staff=True)
        self.league = League.objects.create(name="Lega Regole", owner=self.owner, game_mode=self.MODE)
        self.teams = [Participant.objects.create(display_name=f"Squadra {i}", league=self.league,
                                                 credits=Decimal("500")) for i in range(self.TEAMS)]
        self.season, _ = ensure_league_season_and_competitions(self.league)
        self.g = self.season.giornate.get(number=1)
        self.squads = {t.id: self.squad(t) for t in self.teams}

    MODE = "CLASSIC"

    def squad(self, team):
        """Rosa e 4-3-3 salvato: in panchina P1, D4, C3, A3."""
        out = {}
        for role, n in CLASSIC:
            out[role] = [Player.objects.create(name=f"{role}{i} {team.display_name}", role=role, team="Inter",
                                               league=self.league, owner=team, cost=Decimal("5")) for i in range(n)]
        xi = out["P"][:1] + out["D"][:4] + out["C"][:3] + out["A"][:3]
        save_formation(team, "4-3-3", [p.id for p in xi])
        return out

    def votes(self, giornata=None, **by_name):
        for p in Player.objects.filter(league=self.league):
            PlayerPerformance.objects.create(giornata=giornata or self.g, player=p,
                                             vote=by_name.get(p.name.split()[0], Decimal("6")))

    def play_as(self, team):
        s = self.client.session
        s["participant_id"] = team.id
        s.save()

    def lines(self, team, giornata=None):
        return GiornataScore.objects.get(participant=team, giornata=giornata or self.g).breakdown["lines"]


class DepartedStarterTests(Base):
    def setUp(self):
        super().setUp()
        self.me = self.teams[0]
        self.mine = self.squads[self.me.id]
        self.sold = self.mine["D"][1]

    def sell(self):
        self.sold.owner = None
        self.sold.save()

    def test_the_bench_covers_a_starter_sold_after_the_save(self):
        self.sell()
        self.votes()
        services.compute_giornata(self.g)
        self.assertEqual([l["id"] for l in self.lines(self.me) if l["sub_in"]], [None])
        self.assertEqual(self.lines(self.me)[2]["sub_in"], self.mine["D"][4].id)
        self.assertEqual(sum(l["has_vote"] for l in self.lines(self.me)), 11)

    def test_the_covered_slot_uses_up_a_substitution(self):
        self.season.rules = {"max_subs": 1}
        self.season.save()
        self.sell()
        self.votes(C0=None)
        services.compute_giornata(self.g)
        self.assertEqual(sum(l["has_vote"] for l in self.lines(self.me)), 10)

    def test_a_slot_the_manager_left_empty_stays_empty(self):
        ids = list(Formation.objects.get(participant=self.me).starter_ids)
        ids[2] = None
        save_formation(self.me, "4-3-3", ids)
        self.votes()
        services.compute_giornata(self.g)
        self.assertEqual(sum(l["has_vote"] for l in self.lines(self.me)), 10)

    def test_saving_something_else_keeps_the_cover(self):
        """Chi tocca solo la panchina non perde la riserva al posto del ceduto."""
        self.sell()
        ids = Formation.objects.get(participant=self.me).starter_ids
        save_formation(self.me, "4-3-3", ids, [self.mine["A"][3].id], giornata=self.g)
        self.votes()
        services.compute_giornata(self.g)
        self.assertEqual(sum(l["has_vote"] for l in self.lines(self.me)), 11)

    def test_filling_the_slot_ends_it(self):
        self.sell()
        ids = [self.mine["D"][4].id if i == self.sold.id else i
               for i in Formation.objects.get(participant=self.me).starter_ids]
        save_formation(self.me, "4-3-3", ids, giornata=self.g)
        self.assertEqual(MatchdayFormation.objects.get(participant=self.me, giornata=self.g).vacant, [])

    def test_an_admin_correction_keeps_the_cover(self):
        self.sell()
        self.votes()
        services.compute_giornata(self.g)
        mf = MatchdayFormation.objects.get(participant=self.me, giornata=self.g)
        admin_save_matchday_formation(self.me, self.g, mf.module, mf.starter_ids, mf.bench_ids)
        self.assertEqual(sum(l["has_vote"] for l in self.lines(self.me)), 11)

    def test_a_giornata_already_scored_does_not_change(self):
        """Le copie di prima (nessun posto segnato) si ricalcolano uguali."""
        self.sell()
        self.votes()
        services.compute_giornata(self.g)
        MatchdayFormation.objects.update(vacant=[], slot_subs=False)      # com'erano prima
        services.compute_giornata(self.g)
        self.assertEqual(sum(l["has_vote"] for l in self.lines(self.me)), 10)

    def test_the_manager_is_told_in_home_and_in_the_lineup_page(self):
        self.play_as(self.me)
        self.assertNotContains(self.client.get(reverse("app_home")), "più in rosa")
        self.sell()
        self.assertEqual(formation_state(self.me)["gone_starters"], [self.sold.name])
        for page in ("app_home", "app_formazione"):
            resp = self.client.get(reverse(page))
            self.assertContains(resp, "più in rosa")
            self.assertContains(resp, self.sold.name)

    def test_live_and_match_sheet_show_who_came_on(self):
        self.sell()
        self.votes()
        services.compute_giornata(self.g)
        self.play_as(self.me)
        self.assertContains(self.client.get(reverse("app_live"), {"giornata": 1}), "Entra per un titolare ceduto")
        fx = Fixture.objects.filter(giornata=self.g).first()
        side = "home" if fx.home_id == self.me.id else "away"
        starters = get_fixture_details(fx, viewer=self.me)[side]["starters"]
        self.assertEqual([p["starter_name"] for p in starters if p["is_subbed"]], ["un titolare ceduto"])

    def test_live_with_nobody_to_cover_the_slot(self):
        self.sell()
        self.votes(D4=None)
        services.compute_giornata(self.g)
        self.play_as(self.me)
        self.assertContains(self.client.get(reverse("app_live"), {"giornata": 1}), "Posto vuoto")


class MantraEngineTests(SimpleTestCase):
    def play(self, slot, roles, role="C"):
        res = scoring.score_lineup([{"id": 1, "role": "C", "slot": slot}], [{"id": 2, "role": role, "roles": roles}],
                                   {2: {"vote": 6}})
        return res["lines"][0]["sub_in"]

    def test_the_substitute_must_fit_the_slot(self):
        self.assertIsNone(self.play(("T",), ["M"]))
        self.assertEqual(self.play(("T",), ["C", "T"]), 2)
        self.assertEqual(self.play(("E", "W"), ["Ds", "E"], role="D"), 2)      # altro ruolo classico, slot giusto

    def test_without_detailed_roles_the_classic_role_decides(self):
        self.assertEqual(self.play(("T",), []), 2)
        self.assertIsNone(self.play(("T",), [], role="A"))


class MantraGiornataTests(Base):
    MODE = "MANTRA"
    XI = ["Por", "Dd", "Dc", "Dc", "Ds", "M", "C", "M", "W", "Pc", "W"]

    def squad(self, team):
        classic = {"Por": "P", "Dd": "D", "Dc": "D", "Ds": "D", "M": "C", "C": "C", "W": "C", "Pc": "A"}

        def make(i, role):
            return Player.objects.create(name=f"{role}{i} {team.display_name}", role=classic[role], mantra_roles=role,
                                         team="Inter", league=self.league, owner=team)
        xi = [make(i, r) for i, r in enumerate(self.XI)]
        bench = [make(20, "M"), make(21, "W")]
        save_formation(team, "4-3-3", [p.id for p in xi], [p.id for p in bench])
        return {"xi": xi, "bench": bench}

    def test_a_winger_is_replaced_by_a_winger(self):
        self.votes(W8=None)
        services.compute_giornata(self.g)
        me = self.teams[0]
        self.assertEqual(self.lines(me)[8]["sub_in"], self.squads[me.id]["bench"][1].id)

    def test_old_giornate_keep_the_old_substitutions(self):
        self.votes(W8=None)
        services.compute_giornata(self.g)
        MatchdayFormation.objects.update(slot_subs=False)
        services.compute_giornata(self.g)
        me = self.teams[0]
        self.assertEqual(self.lines(me)[8]["sub_in"], self.squads[me.id]["bench"][0].id)


class HiddenLineupTests(Base):
    def setUp(self):
        super().setUp()
        self.me, self.rival = self.teams
        self.secret = self.squads[self.rival.id]["A"][0].name
        self.own = self.squads[self.me.id]["A"][0].name
        self.fixture = Fixture.objects.filter(giornata=self.g).first()
        self.play_as(self.me)

    def pages(self):
        return [self.client.get(reverse("app_live"), {"giornata": 1}).content.decode(),
                self.client.get(reverse("app_fixture_detail", args=[self.fixture.id])).content.decode()]

    def test_the_rival_lineup_is_hidden_until_the_giornata_starts(self):
        for html in self.pages():
            self.assertNotIn(self.secret, html)
            self.assertIn(self.own, html)
        lock_formations(self.g)
        for html in self.pages():
            self.assertIn(self.secret, html)

    def test_the_league_can_keep_them_public(self):
        self.league.lineups_public = True
        self.league.save()
        for html in self.pages():
            self.assertIn(self.secret, html)

    def test_who_runs_the_league_sees_the_match_sheet(self):
        self.client.logout()
        self.client.force_login(self.owner)
        resp = self.client.get(reverse("admin_fixture_detail", args=[self.fixture.id]))
        self.assertContains(resp, self.secret)

    def test_the_option_is_saved_from_the_league_settings(self):
        self.client.force_login(self.owner)
        page = self.client.get(reverse("admin_league_settings"), {"league": self.league.id})
        self.assertContains(page, 'name="lineups_public"')
        self.client.post(reverse("admin_config_action"), {
            "action": "update_league", "league_id": self.league.id, "name": self.league.name,
            "rules_present": "1", "lineups_public": "1"})
        self.league.refresh_from_db()
        self.assertTrue(self.league.lineups_public)


class PlayedLeaguePagesTests(Base):
    """Le pagine su una lega vera: sei giornate calcolate."""
    TEAMS = 4
    # Agiscono invece di mostrare (chiamano servizi esterni, il tunnel o chiudono l'app).
    SKIP = {"admin_quit", "admin_remote_start", "admin_remote_stop", "admin_remote_qr", "admin_remote_status",
            "admin_remote_page", "app_logout", "app_view_as_exit", "admin_footballers_sync", "admin_apply_photos"}

    def setUp(self):
        super().setUp()
        for n in range(1, 7):
            g = self.season.giornate.get(number=n)
            self.votes(g, **{f"A{n % 3}": Decimal("8")})
            services.compute_giornata(g)

    def test_battle_royale_standings_add_up(self):
        comp = self.season.competitions.get(kind="BATTLE_ROYALE")
        for row in compute_competition_standings(comp)["standings"]:
            self.assertEqual(row["won"] + row["drawn"] + row["lost"], 6 * (self.TEAMS - 1))
            self.assertEqual(row["battle_points"], 3 * row["won"] + row["drawn"])

    def test_every_page_opens(self):
        names = []
        for p in get_resolver("auctions.urls").url_patterns:
            name = getattr(p, "name", None)
            if (name and "<" not in str(p.pattern) and name not in self.SKIP
                    and name.startswith(("app_", "admin_", "dashboard", "home_portal", "account", "league_search"))):
                names.append(name)
        self.client.force_login(self.owner)
        opened = set()
        for name in names:
            self.play_as(self.teams[0])
            with self.subTest(page=name):
                resp = self.client.get(reverse(name), {"league": self.league.id})
                self.assertLess(resp.status_code, 500)
                if resp.status_code == 200:
                    opened.add(name)
        must = {"app_home", "app_live", "app_lega", "app_storico", "app_formazione", "app_giornate",
                "app_regia_competitions", "admin_competitions", "admin_storico", "admin_giornate", "admin_season"}
        self.assertEqual(must - opened, set())
        for comp in self.season.competitions.all():
            with self.subTest(competition=comp.name):
                self.assertEqual(self.client.get(reverse("app_lega"), {"comp": comp.id}).status_code, 200)
