"""Carica formazioni: dal testo incollato alle formazioni della giornata."""
from decimal import Decimal
from pathlib import Path

from django.contrib.auth.models import User
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.urls import reverse

from ..models import (Giornata, GiornataScore, League, MatchdayFormation, Participant, Player, RosterLog,
                      Season)
from ..providers import importers
from ..services.formation import admin_save_matchday_formation, formation_state
from ..services.lineup_import import read_lineups, save_lineups
from ..services.scoring import compute_giornata
from ..services.voti import import_voti_giornata
from ..services.week import lineup_states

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


CLUBS = {"Rom": "Roma", "Mon": "Monza", "Udi": "Udinese", "Fio": "Fiorentina", "Int": "Inter", "Gen": "Genoa",
         "Ven": "Venezia", "Bol": "Bologna", "Com": "Como", "Juv": "Juventus", "Tor": "Torino", "Laz": "Lazio",
         "Fro": "Frosinone", "Par": "Parma", "Cag": "Cagliari", "Mil": "Milan", "Sas": "Sassuolo", "Nap": "Napoli",
         "Lec": "Lecce", "Ata": "Atalanta"}


class FantapazzPageTests(TestCase):
    """Una partita vera copiata dalla pagina di Fantapazz (due squadre, 24 + 24)."""

    def setUp(self):
        self.text = (Path(__file__).parent / "data" / "formazioni_fantapazz.txt").read_text()
        self.league = League.objects.create(name="Lega", owner=User.objects.create_user("mister", password="pw"))
        season = Season.objects.create(league=self.league, is_current=True)
        self.g = Giornata.objects.create(season=season, number=13)
        self.home, self.away = (Participant.objects.create(league=self.league, display_name=n, credits=Decimal("500"))
                                for n in ("Maccabi Defeo", "Borussia Panieretta"))
        self.spec = []
        lines = self.text.split("\n")
        team = None
        for i, line in enumerate(lines):
            if line == "Titolari":
                team = self.home if team is None else self.away
            if line in ("P", "D", "C", "A") and "-" in lines[i + 2]:
                self.spec.append((team, lines[i + 1]))
                Player.objects.create(name=lines[i + 1], role=line, team=CLUBS[lines[i + 2][:3]], league=self.league, owner=team)

    def rows(self, text=None):
        rep = read_lineups(self.league, self.g, text or self.text)
        return {r["team"]: r for r in rep["rows"]}, rep

    def test_both_teams_whole_and_in_order(self):
        rows, rep = self.rows()
        self.assertEqual((rows[self.home]["module"], rows[self.away]["module"]), ("4-4-2", "3-5-2"))
        for team in (self.home, self.away):
            names = [p.name for p in rows[team]["starters"] + rows[team]["bench"]]
            self.assertEqual(names, [n for t, n in self.spec if t == team])
            self.assertEqual((len(rows[team]["starters"]), len(rows[team]["bench"]), rows[team]["note"]), (11, 13, ""))
        self.assertEqual(rep["unknown"], [])

    def test_the_two_vasquez_even_if_the_listone_writes_them_differently(self):
        Player.objects.filter(name="Vasquez").update(name="Vasquez J.")
        Player.objects.filter(name="Vasquez D.").update(name="Vasquez")
        rows, _rep = self.rows()
        self.assertEqual(rows[self.home]["starters"][3].name, "Vasquez J.")
        self.assertEqual(rows[self.home]["bench"][1].name, "Vasquez")

    def test_who_left_the_listone_waits_for_the_admin_then_plays(self):
        """Cancellato dal listone: la riga lo dice e arriva senza spunta; con la
        spunta resta fuori listone, prende il voto e non si compra."""
        Player.objects.filter(name="Paz").delete()
        rows, _rep = self.rows()
        self.assertEqual(rows[self.home]["state"], "ready")
        self.assertIn("Nel listone non c'è: Paz", rows[self.home]["confirm"])
        self.assertFalse(Player.objects.filter(name="Paz").exists())        # l'anteprima non scrive
        self.client.force_login(self.league.owner)
        data = {"league_id": self.league.id, "giornata": 13, "text": self.text}
        html = self.client.post(reverse("admin_lineup_import"), {**data, "action": "check"}).content.decode()
        self.assertInHTML(f'<input type="checkbox" name="team" value="{self.home.id}">', html)
        self.assertInHTML(f'<input type="checkbox" name="team" value="{self.away.id}" checked>', html)
        self.client.post(reverse("admin_lineup_import"), {**data, "action": "save", "team": [self.home.id]})
        paz = Player.objects.get(name="Paz")
        self.assertEqual((paz.in_listone, paz.owner, paz.is_free_agent), (False, None, False))
        import_voti_giornata([{"name": p.name, "role": p.role, "team": p.team or "Como", "vote": Decimal("6")}
                              for p in Player.objects.all()], self.g, league=self.league)
        mf = MatchdayFormation.objects.get(participant=self.home)
        self.assertIn(paz.id, mf.starter_ids)
        self.assertEqual(GiornataScore.objects.get(participant=self.home).breakdown["subs"], 0)
        self.assertEqual(self.rows()[0][self.home]["confirm"], "")          # confermato una volta
        importers.sync_players([{"name": "Nuovo", "role": "A", "team": "Roma"}], league=self.league, prune=True)
        self.assertTrue(Player.objects.filter(pk=paz.pk).exists())          # serve allo storico

    def test_who_changed_club_is_confirmed_unless_the_moves_tell_it(self):
        Player.objects.filter(name="Paz").update(owner=None, team="Lecce")
        row = self.rows()[0][self.home]
        self.assertEqual(row["state"], "ready")
        self.assertIn("Paz (Lecce)", row["confirm"])
        RosterLog.objects.create(participant=self.home, player_name="Paz", action=RosterLog.Action.RELEASE)
        row = self.rows()[0][self.home]
        self.assertEqual(row["confirm"], "")
        self.assertIn("Paz", row["note"])

    def test_a_new_roster_file_leaves_its_moves(self):
        def rose(home, away):
            importers.import_rose_data([{"name": t.display_name, "credits": 10, "players": [
                {"name": n, "role": "C", "cost": 5} for n in names]} for t, names in ((self.home, home), (self.away, away))],
                replace=True, league=self.league)
        moves = lambda: sorted((m.participant.display_name[:1], m.player_name, m.action, m.credits_delta) for m in RosterLog.objects.all())      # noqa: E731
        Player.objects.update(owner=None)
        rose(["Paz", "Sala"], ["Modric"])
        self.assertEqual(moves(), [])                             # il primo carico non è un movimento
        rose(["Paz", "Sala"], ["Modric"])
        self.assertEqual(moves(), [])
        rose(["Sala"], ["Modric", "Paz"])
        self.assertEqual(moves(), [("B", "Paz", "admin_assign", 0), ("M", "Paz", "admin_release", 0)])

    def test_who_was_in_the_roster_that_day_plays_even_if_sold_since(self):
        """Svincolato o passato a un'altra squadra: resta in campo in questa
        giornata, anche quando i voti arrivano dopo; la rosa di oggi non cambia."""
        starters = [n for t, n in self.spec if t == self.home][:11]
        free = Player.objects.get(name=starters[1])
        free.owner = None
        free.save()
        Player.objects.filter(name="Paz").update(owner=self.away)
        rows, _rep = self.rows()
        self.assertEqual(rows[self.home]["state"], "ready")
        self.assertIn(free.name, rows[self.home]["note"])
        self.assertIn("Paz (ora di Borussia Panieretta)", rows[self.home]["note"])
        save_lineups(self.league, self.g, self.text, [self.home.id, self.away.id])
        self.assertEqual(lineup_states(self.league, self.g)[self.home.id]["missing"], 0)
        self.assertEqual(len(formation_state(self.home, self.g)["starters"]), 11)
        admin_save_matchday_formation(self.home, self.g, "4-4-2", *self.lineup(self.home))    # ritocco a mano
        for p in Player.objects.all():
            self.g.performances.create(player=p, vote=Decimal("6"))
        compute_giornata(self.g)
        mf = MatchdayFormation.objects.get(participant=self.home)
        self.assertIn(free.id, mf.starter_ids)
        self.assertEqual((mf.vacant, None in mf.starter_ids), ([], False))
        self.assertNotIn(Player.objects.get(name="Paz").id, MatchdayFormation.objects.get(participant=self.away).starter_ids)
        score = GiornataScore.objects.get(participant=self.home)
        self.assertEqual((score.total >= 66, score.breakdown["subs"]), (True, 0))
        free.refresh_from_db()
        self.assertIsNone(free.owner)

    def lineup(self, team):
        mf = MatchdayFormation.objects.get(participant=team)
        return mf.starter_ids, mf.bench_ids

    def test_a_namesake_of_another_club_is_not_taken_for_who_left(self):
        Player.objects.filter(name="Paz").update(owner=None)
        paz = Player.objects.get(name="Paz")
        Player.objects.create(name="Paz", role=paz.role, team="Lecce", league=self.league, owner=self.home)
        rows, _rep = self.rows()
        self.assertIn("Paz (Com-Juv): più giocatori con questo nome", str(rows[self.home]["problem"] + rows[self.home]["note"]))

    def test_one_row_per_player_reads_the_same(self):
        flat, out = self.text.split("\n"), []
        for line in flat:
            if out and "-" in line and len(line) == 7:
                out[-2:] = [out[-2] + "\t" + out[-1] + "\t" + line]
            else:
                out.append(line)
        rows, _rep = self.rows("\n".join(out))
        self.assertEqual({r["state"] for r in rows.values()}, {"ready"})
