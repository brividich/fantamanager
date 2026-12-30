"""Carica formazioni: dal testo incollato alle formazioni della giornata."""
from decimal import Decimal

from django.contrib.auth.models import User
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.urls import reverse

from ..models import Giornata, GiornataScore, League, MatchdayFormation, Participant, Player, Season
from ..services.lineup_import import read_lineups

A = ("P Maignan|D Theo Hernandez|D Bastoni|D Di Lorenzo|C Barella|C Koné|C Pellegrini Lorenzo|C Calhanoglu|"
     "A Martinez L.|A Leao|A Dybala|P Terracciano|D Pavlovic|C Fofana|A Pio Esposito")
B = ("P Sommer|D Dimarco|D N'Dicka|D Mancini|D Buongiorno|C McTominay|C Frattesi|C Lobotka|"
     "A Lukaku|A Pulisic|A Kean|P Meret|D Acerbi|C Martinez Jo.|A Politano")
NAMES_A = ["Maignan", "Hernandez T.", "Bastoni", "Di Lorenzo", "Barella", "Kone M.", "Pellegrini", "Çalhanoğlu",
           "Lautaro Martinez", "Leao", "Dybala"]
BENCH_A = ["Terracciano", "Pavlovic", "Fofana", "Esposito Pio"]
NAMES_B = ["Sommer", "Dimarco", "Ndicka", "Mancini", "Buongiorno", "McTominay", "Frattesi", "Lobotka",
           "Lukaku", "Pulisic", "Kean"]
BENCH_B = ["Meret", "Acerbi", "Martinez Jo.", "Politano"]


class LineupImportTests(TestCase):
    def setUp(self):
        self.owner = User.objects.create_user("mister", password="pw")
        self.league = League.objects.create(name="Lega", owner=self.owner)
        self.season = Season.objects.create(league=self.league, is_current=True)
        self.g = Giornata.objects.create(season=self.season, number=1)
        self.a, self.b = (Participant.objects.create(league=self.league, display_name=n, credits=Decimal("500"))
                          for n in ("Alfa", "Beta"))
        for team, spec in ((self.a, A), (self.b, B)):
            for item in spec.split("|"):
                role, name = item.split(" ", 1)
                Player.objects.create(name=name, role=role, team="Inter", league=self.league, owner=team)
        self.client.force_login(self.owner)
        self.url = reverse("admin_lineup_import")

    def names(self, ids):
        by_id = dict(Player.objects.values_list("id", "name"))
        return [by_id[i] for i in ids]

    def row(self, text, team):
        return next(r for r in read_lineups(self.league, self.g, text)["rows"] if r["team"] == team)

    def one(self, starters, bench):
        return "\n".join(starters) + "\nPanchina\n" + "\n".join(bench)

    def test_one_team_after_the_other_with_votes_and_titles(self):
        votes = lambda names: [f"{n}\t6,5" for n in names]                        # noqa: E731
        text = "Alfa 4-4-2\n" + self.one(votes(NAMES_A), votes(BENCH_A)) + "\nBeta\n" + self.one(votes(NAMES_B), votes(BENCH_B))
        rep = read_lineups(self.league, self.g, text)
        self.assertEqual([(r["team"].display_name, r["state"], r["module"]) for r in rep["rows"]],
                         [("Alfa", "ready", "3-4-3"), ("Beta", "ready", "4-3-3")])
        a, b = rep["rows"]
        self.assertEqual([p.name for p in a["starters"]], [i.split(" ", 1)[1] for i in A.split("|")][:11])
        self.assertEqual([p.name for p in a["bench"]], ["Terracciano", "Pavlovic", "Fofana", "Pio Esposito"])
        self.assertEqual([p.name for p in b["bench"]], ["Meret", "Acerbi", "Martinez Jo.", "Politano"])

    def test_two_teams_side_by_side(self):
        lines = ["Alfa\t-\tBeta"] + [f"{x} 6 \t {y} 7.5" for x, y in zip(NAMES_A, NAMES_B)]
        lines += ["Panchina\tPanchina"] + [f"{x}\t{y}" for x, y in zip(BENCH_A, BENCH_B)]
        rep = read_lineups(self.league, self.g, "\n".join(lines))
        self.assertEqual([(r["state"], len(r["bench"])) for r in rep["rows"]], [("ready", 4), ("ready", 4)])
        self.assertEqual(rep["unknown"], [])

    def test_a_message_on_one_line(self):
        row = self.row("Alfa: " + ", ".join(NAMES_A) + "; panchina: " + ", ".join(BENCH_A), self.a)
        self.assertEqual((row["state"], len(row["bench"])), ("ready", 4))
        row = self.row("Maignan; Theo Hernandez Bastoni Di Lorenzo; Barella Kone Pellegrini Calhanoglu; Lautaro Martinez Leao Dybala", self.a)
        self.assertEqual(row["state"], "ready")

    def test_a_name_with_digits_is_not_cut(self):
        Player.objects.filter(name="Leao").update(name="Leao A19")
        names = [n if n != "Leao" else "Leao A19" for n in NAMES_A]
        self.assertEqual(self.row("\n".join(f"{n} 6.5" for n in names), self.a)["state"], "ready")

    def test_a_doubtful_name_is_never_guessed(self):
        lines = list(NAMES_A)
        lines[8] = "Martinez"                                     # Lautaro o Josep?
        text = self.one(lines, BENCH_A) + "\n" + self.one(NAMES_B, BENCH_B[:2])
        row = self.row(text, self.a)
        self.assertEqual(row["state"], "problem")
        self.assertIn("Martinez (Martinez L.)", row["problem"])
        lines[8] = "Lorenzo Insigne"                              # non è Lorenzo Pellegrini
        rep = read_lineups(self.league, self.g, self.one(lines, BENCH_A))
        self.assertIn("Lorenzo Insigne", rep["unknown"])
        self.assertIn("10 titolari su 11", rep["rows"][0]["problem"])

    def test_check_saves_nothing_then_save_writes_only_this_giornata(self):
        text = self.one(NAMES_A, BENCH_A) + "\n" + self.one(NAMES_B[:9], BENCH_B)
        data = {"league_id": self.league.id, "giornata": 1, "text": text}
        html = self.client.post(self.url, {**data, "action": "check"}).content.decode()
        self.assertFalse(MatchdayFormation.objects.exists())
        self.assertIn("Alfa, 3-4-3", html)
        self.assertIn("9 titolari su 11", html)
        resp = self.client.post(self.url, {**data, "action": "save", "team": [self.a.id, self.b.id]})
        self.assertIn("giornata=1", resp["Location"])
        mf = MatchdayFormation.objects.get()                     # Beta è incompleta
        self.assertEqual(mf.participant, self.a)
        self.assertEqual(self.names(mf.bench_ids), ["Terracciano", "Pavlovic", "Fofana", "Pio Esposito"])
        self.assertFalse(hasattr(self.a, "formation") and self.a.formation is not None
                         if hasattr(Participant, "formation") else False)

    def test_a_scored_giornata_is_scored_again(self):
        for p in Player.objects.all():
            self.g.performances.create(player=p, vote=Decimal("6"))
        self.g.status = Giornata.Status.SCORED
        self.g.save()
        self.client.post(self.url, {"league_id": self.league.id, "giornata": 1, "action": "save", "team": [self.a.id],
                                    "text": self.one(NAMES_A, BENCH_A)})
        self.assertGreaterEqual(GiornataScore.objects.get(participant=self.a).total, Decimal("66"))

    def test_a_player_sold_since_counts_for_the_team_that_lined_him_up(self):
        self.client.post(self.url, {"league_id": self.league.id, "giornata": 1, "action": "save", "team": [self.a.id],
                                    "text": self.one(NAMES_A, BENCH_A)})
        Giornata.objects.update(status=Giornata.Status.LOCKED)
        self.g.refresh_from_db()
        Player.objects.filter(name="Dybala").update(owner=self.b)
        self.assertEqual(self.row(self.one(NAMES_A, BENCH_A), self.a)["state"], "ready")

    def test_file_and_errors_say_what_to_do(self):
        up = lambda name, body: self.client.post(self.url, {"league_id": self.league.id, "giornata": 1, "action": "check",     # noqa: E731
                                                            "file": SimpleUploadedFile(name, body)}).content.decode()
        self.assertIn("Alfa, 3-4-3", up("formazioni.csv", "\n".join(f"{n};6" for n in NAMES_A).encode()))
        self.assertIn("incollale nel riquadro", up("formazioni.pdf", b"%PDF"))
        self.assertIn("incollale nel riquadro", up("rotto.xlsx", b"non un excel"))
        self.assertIn("nessun giocatore", up("x.txt", b"ciao a tutti"))

    def test_not_your_league(self):
        self.client.force_login(User.objects.create_user("altro", password="pw"))
        self.client.post(self.url, {"league_id": self.league.id, "giornata": 1, "action": "save", "team": [self.a.id],
                                    "text": self.one(NAMES_A, BENCH_A)})
        self.assertFalse(MatchdayFormation.objects.exists())

    def test_the_giornate_page_links_here(self):
        for page, target in (("admin_giornate", "admin_lineup_import"), ("app_giornate", "app_regia_lineup_import")):
            html = self.client.get(reverse(page), {"league": self.league.id}).content.decode()
            self.assertIn(reverse(target), html)
