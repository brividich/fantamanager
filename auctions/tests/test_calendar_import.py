"""Carica calendario: dal testo di Fantapazz alle partite del campionato."""
from decimal import Decimal
from pathlib import Path

from django.contrib.auth.models import User
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.urls import reverse

from ..models import Fixture, Giornata, GiornataScore, League, Participant
from ..services.calendar_import import calendar_text, read_calendar, save_calendar
from ..services.competitions import _compute_round_robin_standings, ensure_league_season_and_competitions
from ..services.scoring import set_manual_scores

TEAMS = ["Dinamo Viaritta", "Deportivo Zozzifanti", "Maccabi DeFeo", "Spartak Noce", "Gelsi United",
         "Calcinaia Sporting Club", "Atletico Cimitero", "Real Seravezza", "Slavia Viafonda", "Borussia Panieretta"]


class CalendarImportTests(TestCase):
    def setUp(self):
        self.text = (Path(__file__).parent / "data" / "calendario_fantapazz.txt").read_text()
        self.league = League.objects.create(name="Lega", owner=User.objects.create_user("mister", password="pw"))
        self.make(TEAMS)

    def make(self, names):
        self.t = {n: Participant.objects.create(league=self.league, display_name=n, credits=Decimal("500")) for n in names}
        self.season, comps = ensure_league_season_and_competitions(self.league)
        self.comp = comps[0]

    def pairs(self, number):
        return [(f.home.display_name, f.away.display_name if f.away else None)
                for f in self.comp.fixtures.filter(giornata__number=number).order_by("id")]

    def test_the_real_page_with_results(self):
        rep = read_calendar(self.comp, self.text)
        self.assertEqual((len(rep["ready"]), len(rep["rows"]), len(rep["played"])), (36, 36, 14))
        self.assertEqual((rep["missing"], rep["tail"]), ([37, 38], True))
        done = save_calendar(self.comp, self.text, results=True, clear_rest=True)
        self.assertEqual(done, {"days": 36, "fixtures": 180, "results": 14})
        self.assertEqual(self.comp.fixtures.count(), 180)
        self.assertEqual(self.pairs(6)[0], ("Atletico Cimitero", "Gelsi United"))
        self.assertEqual(self.pairs(36)[-1], ("Slavia Viafonda", "Spartak Noce"))
        fx = self.comp.fixtures.get(giornata__number=14, home=self.t["Atletico Cimitero"])
        self.assertEqual((fx.home_goals, fx.away_goals, fx.home_total, fx.away_total), (6, 2, Decimal("94"), Decimal("73.5")))
        self.assertEqual(set(self.season.giornate.filter(status=Giornata.Status.SCORED).values_list("number", flat=True)),
                         set(range(1, 15)))
        table = _compute_round_robin_standings(self.comp)["standings"]
        self.assertEqual({r["played"] for r in table}, {14})
        self.assertEqual(sum(r["goals_for"] for r in table), sum(r["goals_against"] for r in table))
        self.assertEqual(self.comp.settings["end_giornata"], 36)

    def test_only_the_pairings_and_the_scores_already_there_stay(self):
        g1 = self.season.giornate.get(number=1)
        set_manual_scores(g1, {t: (Decimal("66"), None) for t in self.t.values()})
        self.assertTrue(read_calendar(self.comp, self.text)["rows"][0]["has_scores"])
        save_calendar(self.comp, self.text, results=True)
        self.assertEqual(set(GiornataScore.objects.filter(giornata=g1).values_list("total", flat=True)), {Decimal("66")})
        self.assertTrue(all(f.computed and f.home_goals == 1 for f in self.comp.fixtures.filter(giornata=g1)))
        self.assertTrue(self.comp.fixtures.filter(giornata__number=38).exists())       # senza la spunta restano

    def test_an_incomplete_giornata_is_said_and_not_saved(self):
        text = self.text.replace("GELSI UNITED", "GELSI UTD", 1).replace("Giornata 2\n11 Set 2026\nSPARTAK NOCE", "Giornata 2\n11 Set 2026\nREAL SERAVEZZA")
        rep = read_calendar(self.comp, text)
        self.assertIn("Non riconosco GELSI UTD. Mancano Gelsi United", rep["rows"][0]["problem"])
        self.assertTrue(rep["rows"][1]["problem"])
        self.assertEqual(len(rep["ready"]), 34)
        before = self.pairs(1)
        save_calendar(self.comp, text)
        self.assertEqual(self.pairs(1), before)

    def test_other_layouts(self):
        a, b, c, d = "Alfa", "Beta", "Inter", "Inter Nos"
        Participant.objects.all().delete()
        self.season.delete()
        self.make([a, b, c, d])
        want = [[(a, b), (c, d)], [(d, a), (b, c)]]
        for text in (
            "1ª Giornata (3ª Serie A)\nAlfa - Beta\nInter - Inter Nos\n2ª Giornata\nInter Nos vs Alfa\nBeta 2-1 Inter\nClassifica\nAlfa 3\nBeta 1",
            "Giornata 1\t\t\t\tGiornata 2\nAlfa\t66\tBeta\t\tInter Nos\t70\tAlfa\nInter\t\tInter Nos\t\tBeta\t\tInter",
        ):
            rep = read_calendar(self.comp, text)
            self.assertEqual([[(p["home"].display_name, p["away"].display_name) for p in r["pairs"]] for r in rep["ready"]], want)
            self.assertEqual(rep["played"], [])
        self.assertEqual(read_calendar(self.comp, "ciao")["rows"], [])

    def test_who_rests_with_an_odd_number_of_teams(self):
        self.t["Gelsi United"].delete()
        text = "Giornata 1\n" + "\n".join(f"{TEAMS[i]} - {TEAMS[i + 1]}" for i in (0, 2, 6, 8)) + "\nRiposa: Calcinaia Sporting Club"
        for t in (text, text.rsplit("\n", 1)[0]):
            save_calendar(self.comp, t)
            self.assertEqual(self.pairs(1)[-1], ("Calcinaia Sporting Club", None))
            self.assertEqual(len(self.pairs(1)), 5)

    def test_the_text_of_today_reads_back_the_same(self):
        save_calendar(self.comp, self.text)
        before = [self.pairs(n) for n in range(1, 39)]
        save_calendar(self.comp, calendar_text(self.comp))
        self.assertEqual([self.pairs(n) for n in range(1, 39)], before)

    def test_page_checks_then_saves(self):
        self.client.force_login(self.league.owner)
        for name, back in (("admin_calendar_import", "admin_competitions"), ("app_regia_calendar_import", "app_regia_competitions")):
            url = reverse(name)
            self.assertContains(self.client.get(reverse(back), {"league": self.league.id}), url)
            first = Fixture.objects.order_by("id").first().id
            data = {"league_id": self.league.id, "comp": self.comp.id}
            html = self.client.post(url, {**data, "action": "check", "text": self.text}).content.decode()
            self.assertIn("36 giornate pronte", html)
            self.assertEqual(Fixture.objects.order_by("id").first().id, first)         # l'anteprima non scrive
            resp = self.client.post(url, {**data, "action": "save", "text": self.text, "results": "1", "clear_rest": "1"})
            self.assertTrue(resp["Location"].startswith(reverse(back)))
            self.assertEqual(self.comp.fixtures.count(), 180)
            self.assertContains(self.client.get(url, {"league": self.league.id, "testo": "attuale"}), "Giornata 36")
        up = self.client.post(url, {**data, "action": "check", "file": SimpleUploadedFile("c.pdf", b"%PDF")}).content.decode()
        self.assertIn("incollalo nel riquadro", up)
        self.client.force_login(User.objects.create_user("altro", password="pw"))
        self.client.post(url, {**data, "action": "save", "text": "Giornata 1\nAlfa - Beta"})
        self.assertEqual(self.comp.fixtures.count(), 180)
