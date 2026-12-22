"""La settimana (console e Regia dell'app), i numeretti del menu e i colori
delle squadre."""
import re
from decimal import Decimal

from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse

from ..models import League, Participant, Player
from ..services.team_colors import PALETTE, clean_color, ink_on, team_kit
from ..services.week import league_week, menu_counts


class WeekPageTests(TestCase):
    def setUp(self):
        self.owner = User.objects.create_user("presidente_wk", password="pw")
        self.league = League.objects.create(name="Lega Settimana", owner=self.owner)
        self.teams = [Participant.objects.create(league=self.league, display_name=n, credits=Decimal("500"))
                      for n in ("Alfa Real", "Beta United")]
        self.client.force_login(self.owner)

    def test_nobody_has_a_lineup_yet(self):
        # Senza calciatori non c'è niente da schierare: nessun avviso.
        self.assertEqual(menu_counts(self.league)["lineups"], 0)
        for i, team in enumerate(self.teams):
            Player.objects.create(league=self.league, name=f"Punta {i}", role="A", owner=team)
        week = league_week(self.league)
        self.assertEqual(week["step"], "formazioni")
        self.assertEqual(week["ready"], 0)
        self.assertEqual(len(week["missing"]), 2)
        self.assertFalse(week["has_played"])
        self.assertEqual(menu_counts(self.league)["lineups"], 2)

    def test_menu_without_a_league(self):
        self.assertEqual(menu_counts(None), {})
        self.assertEqual(menu_counts(""), {})

    def test_same_week_in_console_and_app(self):
        console = self.client.get(reverse("dashboard_league", args=[self.league.id])).content.decode()
        app = self.client.get(reverse("app_regia") + f"?league={self.league.id}").content.decode()
        blocks = []
        for html in (console, app):
            part = html[html.index('<ol class="wk-steps">'):html.index("<aside>", html.index('<ol class="wk-steps">'))]
            blocks.append(re.sub(r'href="[^"]*"', "", part))
        self.assertEqual(*blocks)
        self.assertIn(reverse("admin_giornata_lock"), console)
        self.assertIn(reverse("app_giornata_lock"), app)


class TeamColorsTests(TestCase):
    def setUp(self):
        self.owner = User.objects.create_user("presidente_tc", password="pw")
        self.manager = User.objects.create_user("mister_tc", password="pw")
        self.other = User.objects.create_user("altro_tc", password="pw")
        self.league = League.objects.create(name="Lega Colori", owner=self.owner)
        self.team = Participant.objects.create(league=self.league, display_name="Alfa Real",
                                               credits=Decimal("500"), user=self.manager)
        Participant.objects.create(league=self.league, display_name="Beta United",
                                   credits=Decimal("500"), user=self.other)
        self.url = reverse("team_colors", args=[self.team.id])

    def test_only_real_colours_are_kept(self):
        self.assertEqual(clean_color("#A1b2C3"), "#a1b2c3")
        for bad in ("red", "#fff", "#12345g", '#000000;"', None):
            self.assertEqual(clean_color(bad), "")

    def test_every_team_has_a_readable_kit(self):
        self.assertIn((team_kit(self.team)["a"], team_kit(self.team)["b"]), PALETTE)
        self.assertEqual(ink_on("#000000"), "#ffffff")
        self.assertEqual(ink_on("#ffffff"), "#000000")

    def test_manager_and_admin_can_change_them(self):
        self.client.force_login(self.manager)
        self.client.post(self.url, {"pair": "#7d1730,#68a9d6"})
        self.team.refresh_from_db()
        self.assertEqual((self.team.color_a, self.team.color_b), ("#7d1730", "#68a9d6"))
        self.assertContains(self.client.get(reverse("app_altro")), "--kit-a:#7d1730")
        self.client.force_login(self.owner)
        self.client.post(self.url, {"color_a": "#112233", "color_b": "#ffffff"})
        self.team.refresh_from_db()
        self.assertEqual(self.team.color_a, "#112233")

    def test_other_teams_and_bad_values_change_nothing(self):
        self.client.force_login(self.other)
        self.assertEqual(self.client.post(self.url, {"pair": "#7d1730,#68a9d6"}).status_code, 403)
        self.client.force_login(self.manager)
        self.client.post(self.url, {"color_a": "red", "color_b": "blue"})
        self.team.refresh_from_db()
        self.assertEqual(self.team.color_a, "")
