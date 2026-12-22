"""La lega giocata nelle pagine: prossima sfida, classifica vera, premi di
giornata, maglie dei club e carattere dell'app serviti dal sito."""
import re
from decimal import Decimal
from pathlib import Path

from django.conf import settings
from django.contrib.auth.models import User
from django.test import SimpleTestCase, TestCase
from django.urls import reverse

from auctions.models import Competition, Giornata, League, Participant, Player, Season
from auctions.services.competitions import setup_round_robin_competition
from auctions.services.matchday_view import (
    goal_progress, league_table, matchday_awards, next_match, short_table)
from auctions.services.scoring import set_manual_scores
from auctions.templatetags.fm_calcio import figura, maglia


class KitTests(SimpleTestCase):
    def test_same_club_same_shirt_whatever_the_spelling(self):
        self.assertEqual(maglia("Inter"), maglia("INTER"))
        self.assertNotEqual(maglia("Inter"), maglia("Milan"))

    def test_unknown_club_gets_a_shirt_and_no_injected_markup(self):
        html = maglia('"><script>x</script>')
        self.assertIn("<svg", html)
        self.assertNotIn("<script", html)

    def test_photo_goes_through_the_site(self):
        html = figura(Player(name="X", team="Inter", photo_url="https://media.esempio.it/1.png"))
        self.assertIn("<img", html)
        self.assertNotIn("media.esempio.it", html)
        self.assertIn("<svg", figura(Player(name="X", team="Inter")))

    def test_fonts_are_served_by_the_site(self):
        fonts = Path(settings.BASE_DIR) / "static" / "fonts"
        for name in re.findall(r'url\("([^"]+)"\)', (fonts / "fonts.css").read_text()):
            self.assertTrue((fonts / name).exists(), name)


class GoalProgressTests(SimpleTestCase):
    def test_missing_points_to_the_next_goal(self):
        self.assertEqual(goal_progress(Decimal("64.5"), {})["missing"], Decimal("1.5"))
        self.assertEqual(goal_progress(Decimal("66"), {})["missing"], Decimal("6"))


class MatchdayPagesTests(TestCase):
    def setUp(self):
        self.owner = User.objects.create_user("presidente_md", password="pw", is_staff=True)
        self.league = League.objects.create(name="Lega Giocata", owner=self.owner)
        self.season = Season.objects.create(league=self.league, name="2026/27", matchdays=3, is_current=True)
        self.teams = [Participant.objects.create(display_name=f"Club {i}", league=self.league) for i in range(4)]
        for n in range(1, 4):
            Giornata.objects.create(season=self.season, number=n)
        self.comp = Competition.objects.create(season=self.season, name="Campionato",
                                               kind=Competition.Type.ROUND_ROBIN)
        setup_round_robin_competition(self.comp)
        totals = ["80", "72", "66", "50"]
        self.g1 = self.season.giornate.get(number=1)
        set_manual_scores(self.g1, {t: (Decimal(v), None) for t, v in zip(self.teams, totals)})
        self.me = self.teams[3]

    def _app(self, name, **params):
        self.client.force_login(self.owner)
        session = self.client.session
        session["participant_id"] = self.me.id
        session.save()
        r = self.client.get(reverse(name), params)
        self.assertEqual(r.status_code, 200)
        return r

    def test_table_has_points_and_form(self):
        rows = league_table(self.season, self.me.id)["rows"]
        self.assertEqual(rows[0]["team"], self.teams[0])
        self.assertEqual((rows[0]["points"], list(rows[0]["form"])), (3, ["V"]))
        mine = next(r for r in rows if r["is_me"])
        self.assertEqual(list(mine["form"]), ["S"])

    def test_form_follows_the_matchdays(self):
        set_manual_scores(self.season.giornate.get(number=2),
                          {t: (Decimal(v), None) for t, v in zip(self.teams, ["50", "60", "61", "90"])})
        rows = league_table(self.season, self.me.id)["rows"]
        self.assertEqual(list(next(r for r in rows if r["is_me"])["form"]), ["S", "V"])

    def test_short_table_keeps_my_row(self):
        table = league_table(self.season, self.me.id)
        short = short_table(table, size=2)
        self.assertEqual(len(short), 3)
        self.assertTrue(short[-1]["is_me"])

    def test_next_match_and_awards(self):
        table = league_table(self.season, self.me.id)
        m = next_match(self.me, self.season.giornate.get(number=2), table)
        self.assertIn(m["opponent"], self.teams[:3])
        self.assertEqual(m["my_pos"], 4)
        awards = matchday_awards(self.season)
        self.assertEqual((awards["best"].participant, awards["worst"].participant),
                         (self.teams[0], self.teams[3]))
        self.assertNotEqual(awards["unlucky"].participant, self.teams[0])

    def test_no_season_no_crash(self):
        self.assertIsNone(league_table(None))
        self.assertIsNone(matchday_awards(None))
        self.assertIsNone(next_match(self.me, None))

    def test_home_shows_match_and_table(self):
        r = self._app("app_home")
        self.assertContains(r, 'class="fc-sides"')
        self.assertContains(r, r.context["match"]["opponent"].display_name)
        self.assertContains(r, "Classifica lampo")

    def test_live_shows_the_official_result(self):
        r = self._app("app_live", giornata=1)
        self.assertContains(r, 'class="fc-sides"')
        self.assertContains(r, "Sconfitta")

    def test_same_table_in_app_and_console(self):
        def table(r):
            html = re.search(r'<table class="fc-table">.*?</table>', r.content.decode(), re.S).group(0)
            return re.sub(r"\s+", " ", html.replace('class="me"', 'class=""').replace(" (tu)", ""))
        self.client.force_login(self.owner)
        console = self.client.get(reverse("admin_competitions"), {"league": self.league.id})
        app = self._app("app_lega")
        self.assertContains(app, "Miglior punteggio")
        self.assertEqual(app.context["active_tab"], "lega")
        self.assertEqual(table(console), table(app))
