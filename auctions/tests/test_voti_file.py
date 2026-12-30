"""Il file dei voti caricato a giornata in corso: chi deve giocare aspetta,
classifica e coppe pure; i voti al quarto e i cartellini si tengono."""
import io
from decimal import Decimal

from django.contrib.auth.models import User
from django.contrib.messages import get_messages
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import SimpleTestCase, TestCase
from django.urls import reverse

from .. import scoring
from ..models import (Competition, Fixture, Giornata, GiornataScore, League, MatchdayFormation, Participant, Player,
                      PlayerPerformance, Season)
from ..services.calendar import standings
from ..services.competitions import _compute_total_points_standings
from ..services.scoring import clubs_to_play, pending_ids
from ..services.voti import VoteFileError, _parse_bool, file_round, parse_voti_file
from ..services.voti_live import LiveSyncManager
from ..templatetags.fm_calcio import punti


def _csv(rows):
    head = "Nome;Squadra;Ruolo;Voto;Gf;Amm\n"
    return (head + "".join(";".join(map(str, r)) + "\n" for r in rows)).encode()


class ParserTests(SimpleTestCase):
    def test_cards_from_old_xls_numbers(self):
        self.assertTrue(_parse_bool(1.0))
        self.assertTrue(_parse_bool("1"))
        self.assertFalse(_parse_bool(0.0))
        self.assertFalse(_parse_bool("-"))

    def test_round_in_title_or_name(self):
        self.assertEqual(file_round(b"Voti Fantacalcio Giornata 16\nNome;Voto\n", "v.csv"), 16)
        self.assertEqual(file_round(b"Nome;Voto\nRossi;6\n", "voti_16_giornata_2026-27.csv"), 16)
        self.assertEqual(file_round("Voti ufficiali - 16°giornata\n".encode(), "v.csv"), 16)
        self.assertEqual(file_round(b"Nome;Voto\nRossi;6\n", "Voti_Serie_A_2026-27_Giornata_16.csv"), 16)
        self.assertIsNone(file_round(b"Nome;Voto\nRossi;6\n", "voti 2026-27.csv"))

    def test_columns_of_more_newsrooms(self):
        text = b"Calciatore;Squadra;Fantapazz;Statistico;GdS;CdS\nBellanova;Atalanta;5,25;6,1;5,5;SV\n"
        self.assertEqual(parse_voti_file(text, "v.csv", "fantapazz")[0]["vote"], Decimal("5.25"))
        self.assertEqual(parse_voti_file(text, "v.csv", "gazzetta")[0]["vote"], Decimal("5.5"))
        self.assertIsNone(parse_voti_file(text, "v.csv", "corriere")[0]["vote"])
        with self.assertRaisesMessage(VoteFileError, "più redazioni"):
            parse_voti_file(text, "v.csv")
        with self.assertRaisesMessage(VoteFileError, "non ci sono i voti Italia"):
            parse_voti_file(text, "v.csv", "italia")

    def _fantapazz(self):
        """Lo «Scarica voti» di Fantapazz: redazioni sopra, le loro colonne sotto."""
        import openpyxl
        cols = ["Voto", "Ammonizione", "Espulsione", "Assist", "Autogol", "Gol segnati", "Rigori segnati",
                "Gol subiti", "Rigori sbagliati", "Rigori parati", "Portiere imbattuto"]
        blank = [None] * 10
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.append(["ID_Calciatore", "Ruolo", "Calciatore", "Club", "Fantapazz", *blank, "Statistico", *blank])
        ws.append([None] * 4 + cols * 2)
        ws.append([1, "P", "Portiere", "Bologna", 6, *[None] * 6, 2, None, None, None,
                   6.3999999999999995, *[None] * 6, 2, None, None, None])
        ws.append([2, "C", "Kessie", "Atalanta", 6.25, 1, None, None, None, 1, 1, *[None] * 4,
                   6, 1, None, 1, None, 1, 1, *[None] * 4])
        ws.append([3, "D", "Kolasinac", "Atalanta", "SV", *blank, "SV", *blank])
        buf = io.BytesIO()
        wb.save(buf)
        return buf.getvalue()

    def test_fantapazz_two_header_rows(self):
        keeper, mid, bench = parse_voti_file(self._fantapazz(), "v.xlsx", "fantapazz")
        self.assertEqual((keeper["goals"], keeper["goals_conceded"], keeper["team"]), (0, 2, "Bologna"))
        self.assertEqual(mid["vote"], Decimal("6.25"))
        self.assertEqual((mid["goals"], mid["pen_scored"], mid["assists"]), (2, 1, 0))   # rigori a parte
        self.assertTrue(mid["yellow"])
        self.assertIsNone(bench["vote"])
        keeper, mid, _ = parse_voti_file(self._fantapazz(), "v.xlsx", "statistico")
        self.assertEqual(keeper["vote"], Decimal("6.40"))
        self.assertEqual(mid["assists"], 1)

    def test_fantapazz_asks_which_newsroom(self):
        with self.assertRaisesMessage(VoteFileError, "Fantapazz, Statistico"):
            parse_voti_file(self._fantapazz(), "v.xlsx")
        with self.assertRaisesMessage(VoteFileError, "non ci sono i voti Corriere"):
            parse_voti_file(self._fantapazz(), "v.xlsx", "corriere")

    def test_sheets_of_more_newsrooms(self):
        import openpyxl
        wb = openpyxl.Workbook()
        for title, vote in (("Fantacalcio", 6), ("Statistico", 7)):
            ws = wb.create_sheet(title)
            ws.append(["Nome", "Voto"])
            ws.append(["Barella", vote])
        wb.remove(wb.worksheets[0])
        buf = io.BytesIO()
        wb.save(buf)
        self.assertEqual(parse_voti_file(buf.getvalue(), "v.xlsx", "statistico")[0]["vote"], 7)
        self.assertEqual(parse_voti_file(buf.getvalue(), "v.xlsx")[0]["vote"], 6)

    def test_points_display(self):
        self.assertEqual(punti(Decimal("6.25")).replace(",", "."), "6.25")
        self.assertEqual(punti(Decimal("6.50")).replace(",", "."), "6.5")
        self.assertEqual(punti(None), "")


class PendingEngineTests(SimpleTestCase):
    def _score(self, perf, pending, **kw):
        starters = [{"id": 1, "role": "C"}, {"id": 2, "role": "C"}]
        bench = [{"id": 3, "role": "C"}, {"id": 4, "role": "C"}]
        return scoring.score_lineup(starters, bench, perf, {}, pending=pending, **kw)

    def test_pending_starter_is_not_replaced(self):
        res = self._score({1: {"vote": 6}, 3: {"vote": 7}}, {2})
        self.assertEqual(res["total"], 6)
        self.assertTrue(res["lines"][1]["pending"])
        self.assertIsNone(res["lines"][1]["sub_in"])

    def test_pending_bench_keeps_his_turn(self):
        res = self._score({1: {"vote": 6}, 4: {"vote": 7}}, {3})
        self.assertEqual(res["total"], 6)
        self.assertEqual(res["lines"][1]["sub_wait"], 3)
        self.assertEqual(self._score({1: {"vote": 6}, 4: {"vote": 7}}, ())["lines"][1]["sub_in"], 4)

    def test_captain_to_play_keeps_the_armband(self):
        rules = {1: {"vote": 7}}
        self.assertIsNone(self._score(rules, {2}, captain_id=2, vice_id=1)["captain"]["id"])
        self.assertEqual(self._score(rules, (), captain_id=2, vice_id=1)["captain"]["id"], 1)


class PartialUploadTests(TestCase):
    def setUp(self):
        self.owner = User.objects.create_user("o", password="pw", is_staff=True)
        self.league = League.objects.create(name="L", owner=self.owner)
        self.season = Season.objects.create(league=self.league, name="S", is_current=True)
        self.g = Giornata.objects.create(season=self.season, number=3, serie_a_matchday=16,
                                         status=Giornata.Status.LOCKED)
        self.a = Participant.objects.create(display_name="Alfa", league=self.league)
        self.b = Participant.objects.create(display_name="Beta", league=self.league)
        self.inter = [Player.objects.create(name=f"Nerazzurro{i}", role="C", team="Inter", league=self.league)
                      for i in range(11)]
        self.milan = [Player.objects.create(name=f"Rossonero{i}", role="C", team="Milan", league=self.league)
                      for i in range(11)]
        # Alfa: un titolare dell'Inter e uno del Milan, in panchina un altro dell'Inter.
        self.mine = [self.inter[0], self.milan[0], self.inter[1]]
        Player.objects.filter(pk__in=[p.pk for p in self.mine]).update(owner=self.a)
        MatchdayFormation.objects.create(giornata=self.g, participant=self.a, module="4-3-3",
                                         starter_ids=[self.inter[0].pk, self.milan[0].pk],
                                         bench_ids=[self.inter[1].pk])
        MatchdayFormation.objects.create(giornata=self.g, participant=self.b, module="4-3-3",
                                         starter_ids=[], bench_ids=[])
        comp = Competition.objects.create(season=self.season, name="Campionato", kind=Competition.Type.ROUND_ROBIN)
        self.fx = Fixture.objects.create(giornata=self.g, competition=comp, home=self.a, away=self.b)
        self.client.force_login(self.owner)

    def _upload(self, players, name="voti.csv", vote="6,25", **extra):
        rows = [(p.name, p.team, "C", vote, 0, 0) for p in players]
        resp = self.client.post(reverse("app_voti_import"), {
            "league_id": self.league.id, "giornata_number": 3,
            "voti_file": SimpleUploadedFile(name, _csv(rows)), **extra})
        self.g.refresh_from_db()
        return " ".join(str(m) for m in get_messages(resp.wsgi_request))

    def test_half_giornata_stays_open_then_closes(self):
        text = self._upload(self.inter)
        self.assertIn("mancano Milan", text)
        self.assertEqual(self.g.status, Giornata.Status.LIVE)
        self.assertEqual(clubs_to_play(self.g), ["Milan"])
        self.assertIn(self.milan[0].pk, pending_ids(self.g))
        row = GiornataScore.objects.get(giornata=self.g, participant=self.a)
        self.assertEqual(row.total, Decimal("6.25"))       # niente cambio al posto del milanista
        self.assertEqual(row.waiting, 1)
        self.assertEqual(standings(self.season), [r for r in standings(self.season) if not r["played"]])

        gp = Competition.objects.create(season=self.season, name="Gran Premio", kind=Competition.Type.TOTAL_POINTS)
        points = lambda: sum(r["total"] for r in _compute_total_points_standings(gp)["standings"])  # noqa: E731
        self.assertEqual(points(), 0)

        page = self.client.get(reverse("admin_giornate") + f"?league={self.league.id}&giornata=3").content.decode()
        self.assertIn("devono giocare Milan", page)
        self.assertIn("1 da giocare", page)
        self.assertIn("Chiudi la giornata", page)

        text = self._upload(self.inter + self.milan)
        self.assertEqual(self.g.status, Giornata.Status.SCORED)
        self.assertEqual(GiornataScore.objects.get(giornata=self.g, participant=self.a).total, Decimal("12.5"))
        self.assertEqual(sum(r["played"] for r in standings(self.season)), 2)
        self.assertEqual(points(), Decimal("12.5"))

    def test_close_by_hand_lets_the_bench_in(self):
        self._upload(self.inter)
        self.client.post(reverse("app_live_voti_consolidate"), {"giornata_number": 3})
        self.g.refresh_from_db()
        self.assertEqual(self.g.status, Giornata.Status.SCORED)
        self.assertEqual(GiornataScore.objects.get(giornata=self.g, participant=self.a).total, Decimal("12.5"))
        self.assertEqual(pending_ids(self.g), frozenset())

    def test_wrong_round_loads_nothing(self):
        text = self._upload(self.inter, name="voti_giornata_15.csv")
        self.assertIn("giornata 15 di Serie A, qui serve la 16", text)
        self.assertFalse(PlayerPerformance.objects.exists())

    def test_unknown_names_are_listed(self):
        ghost = Player(name="Fantasma", team="Inter")
        self.assertIn("Fantasma (Inter)", self._upload(self.inter + [ghost]))

    def test_choice_of_the_newsroom_is_kept(self):
        self._upload(self.inter, file_source="fantapazz")
        self.season.refresh_from_db()
        self.assertEqual(self.season.rules["file_source"], "fantapazz")

    def test_background_sync_leaves_the_file_alone(self):
        self._upload(self.inter)
        plan, skipped = LiveSyncManager()._plan(None, [self.league], None, True, True)
        self.assertEqual(plan, [])
        self.assertIn("voti dal file", skipped[0])

    def test_cup_waits_for_the_last_match(self):
        self.fx.competition.kind = Competition.Type.KNOCKOUT
        self.fx.competition.save()
        Fixture.objects.filter(pk=self.fx.pk).update(stage="Finale")
        self._upload(self.inter)
        self.fx.competition.refresh_from_db()
        self.assertNotIn("winner_id", self.fx.competition.settings or {})
        self._upload(self.inter + self.milan)
        self.fx.competition.refresh_from_db()
        self.assertEqual(self.fx.competition.settings["winner_id"], self.a.pk)

    def test_manual_scores_on_an_open_giornata_move_the_cup(self):
        """Punteggi scritti a mano dopo un file parziale: la coppa avanza."""
        from ..services.scoring import set_manual_scores
        self.fx.competition.kind = Competition.Type.KNOCKOUT
        self.fx.competition.save()
        Fixture.objects.filter(pk=self.fx.pk).update(stage="Finale")
        self._upload(self.inter)
        self.assertEqual(self.g.status, Giornata.Status.LIVE)
        set_manual_scores(self.g, {self.a: (Decimal("80"), None), self.b: (Decimal("60"), None)})
        self.fx.competition.refresh_from_db()
        self.assertEqual(self.fx.competition.settings.get("winner_id"), self.a.pk)

    def test_closing_leaves_past_seasons_and_manual_totals_alone(self):
        old = Season.objects.create(league=self.league, name="Vecchia", is_current=False)
        past = Giornata.objects.create(season=old, number=3, status=Giornata.Status.SCORED)
        GiornataScore.objects.create(giornata=past, participant=self.a, total=Decimal("77"), goals=2,
                                     breakdown={"manual": True})
        PlayerPerformance.objects.create(giornata=past, player=self.inter[5], vote=6)
        self._upload(self.inter)
        self.client.post(reverse("app_live_voti_consolidate"), {"giornata_number": 3})
        self.assertEqual(GiornataScore.objects.get(giornata=past, participant=self.a).total, Decimal("77"))
        typed = Giornata.objects.create(season=self.season, number=4, status=Giornata.Status.SCORED)
        GiornataScore.objects.create(giornata=typed, participant=self.a, total=Decimal("70"), goals=1,
                                     breakdown={"manual": True})
        resp = self.client.post(reverse("app_live_voti_consolidate"), {"giornata_number": 4})
        self.assertEqual(GiornataScore.objects.get(giornata=typed, participant=self.a).total, Decimal("70"))
        self.assertIn("non ha ancora voti", " ".join(str(m) for m in get_messages(resp.wsgi_request)))
