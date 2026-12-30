"""Il regolamento Lugnanese: confronto, applicazione, e le regole che aggiunge
(gol decisivi, panchina, ordine a pari punti, coppa dalla classifica, penalità)."""
from decimal import Decimal

from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse

from .. import scoring, services
from ..models import Competition, Fixture, Giornata, GiornataScore, League, MatchdayFormation, Participant, Player, Season
from ..services import knockout, regolamento, salary
from ..services.competitions import compute_competition_standings, roll_season, setup_knockout_competition, setup_round_robin_competition
from ..services.formation import lock_formations


class Base(TestCase):
    TEAMS = 10

    def setUp(self):
        self.owner = User.objects.create_user("lugnano", password="pw")
        self.league = League.objects.create(name="Lugnanese", owner=self.owner)
        self.season = Season.objects.create(league=self.league, is_current=True)
        self.g = [Giornata.objects.create(season=self.season, number=n) for n in range(1, 16)]
        self.teams = [Participant.objects.create(league=self.league, display_name=f"T{i:02d}", credits=Decimal("500"))
                      for i in range(1, self.TEAMS + 1)]
        self.champ = Competition.objects.create(season=self.season, name="Campionato", kind="ROUND_ROBIN")

    def play(self, giornata, totals):
        services.set_manual_scores(giornata, {t: (Decimal(str(v)), None) for t, v in totals.items()})

    def rows(self):
        self.season.refresh_from_db()
        self.champ.refresh_from_db()
        self.champ.season = self.season
        return compute_competition_standings(self.champ)["standings"]


class RegolamentoPageTests(Base):
    def row(self, key):
        return next(r for g in regolamento.compare(self.league) for r in g["rows"] if r["key"] == key)

    def test_apply_only_what_is_chosen_and_keep_the_rest(self):
        self.season.rules = {"max_subs": 4, "vote_source": "rating", "off": ["yellow", "fair_play"]}
        self.season.save()
        self.client.force_login(self.owner)
        self.client.post(reverse("admin_regolamento_apply"), {
            "league_id": self.league.id, "item": ["roster", "conv", "bonus", "decree_mid", "same_roles"]})
        self.league.refresh_from_db()
        self.season.refresh_from_db()
        self.assertEqual((self.league.slots_p, self.league.slots_d, self.league.slots_c, self.league.slots_a), (4, 10, 10, 6))
        self.assertTrue(self.league.trades_same_roles)
        self.assertEqual(self.season.rules["conv_step"], 5)
        self.assertEqual(self.season.rules["max_subs"], 4)                 # non scelta
        self.assertEqual(self.season.rules["vote_source"], "rating")
        self.assertEqual(self.season.rules["off"], ["fair_play"])           # l'ammonizione torna a contare
        self.assertTrue(self.row("conv")["same"])
        self.assertFalse(self.row("subs")["same"])

    def test_everything_applied_is_everything_equal(self):
        keys = [r["key"] for g in regolamento.compare(self.league) for r in g["rows"]]
        regolamento.apply(self.league, keys)
        self.league.refresh_from_db()
        self.assertEqual([r["key"] for g in regolamento.compare(self.league) for r in g["rows"] if not r["same"]], [])
        self.assertEqual(scoring.goals_from_total(Decimal("71"), self.season_rules()), 2)

    def season_rules(self):
        self.season.refresh_from_db()
        return self.season.rules

    def test_played_giornate_change_only_when_asked(self):
        self.play(self.g[0], {self.teams[0]: 71})
        self.client.force_login(self.owner)
        url = reverse("admin_regolamento_apply")
        self.client.post(url, {"league_id": self.league.id, "item": ["conv"]})
        self.assertEqual(GiornataScore.objects.get().goals, 1)
        self.client.post(url, {"league_id": self.league.id, "item": ["subs"], "recompute": "1"})
        self.assertEqual(GiornataScore.objects.get().goals, 2)

    def test_a_value_changed_by_hand_stays_and_shows_as_different(self):
        regolamento.apply(self.league, ["decree_final"])
        self.league.refresh_from_db()
        self.league.salary_rules = {**self.league.salary_rules, "decree_final": [1, 2, 3]}
        self.league.save()
        self.assertEqual(salary.rules(self.league)["decree_final"], [1, 2, 3])
        self.assertFalse(self.row("decree_final")["same"])

    def test_the_scoring_form_keeps_the_new_rules(self):
        self.client.force_login(self.owner)
        regolamento.apply(self.league, ["bench", "order", "decisive"])
        html = self.client.get(reverse("admin_giornate"), {"league": self.league.id}).content.decode()
        self.assertIn('name="bench_P" value="2"', html)
        data = {f"rule_{k}": str(v) for k, v in scoring.DEFAULTS.items() if isinstance(v, (int, float)) and not isinstance(v, bool)}
        data.update({"league_id": self.league.id, "rule_goal_win": "1", "rule_goal_draw": "0,5",
                     "on_goal_win": "1", "on_goal_draw": "1", "bench_P": "2", "bench_D": "4", "table_order": "total"})
        self.client.post(reverse("admin_scoring_rules"), data)
        rules = self.season_rules()
        self.assertEqual(rules["bench_limits"], {"P": 2, "D": 4})
        self.assertEqual(rules["table_order"], "total")
        self.assertEqual(rules["goal_draw"], 0.5)

    def test_not_your_league(self):
        self.client.force_login(User.objects.create_user("altro", password="pw"))
        self.client.post(reverse("admin_regolamento_apply"), {"league_id": self.league.id, "item": ["roster"]})
        self.league.refresh_from_db()
        self.assertEqual(self.league.slots_p, 3)


class DecisiveGoalTests(Base):
    TEAMS = 2

    def test_marked_by_hand_and_kept_by_a_new_votes_file(self):
        self.season.rules = {"goal_win": 1, "goal_draw": 0.5}
        self.season.save()
        p = Player.objects.create(name="Lautaro", role="A", team="Inter", league=self.league, owner=self.teams[0])
        services.save_formation(self.teams[0], "3-4-3", [""] * 8 + [str(p.id)], giornata=self.g[0])
        lock_formations(self.g[0])
        perf = self.g[0].performances.create(player=p, vote=Decimal("7"), goals=1)
        services.compute_giornata(self.g[0])
        score = lambda: GiornataScore.objects.get(participant=self.teams[0]).total      # noqa: E731
        self.assertEqual(score(), Decimal("10"))
        self.client.force_login(self.owner)
        html = self.client.get(reverse("admin_giornate"), {"league": self.league.id, "giornata": 1}).content.decode()
        self.assertIn(f'name="decisive_{p.id}"', html)
        self.client.post(reverse("admin_giornata_decisive"),
                         {"league_id": self.league.id, "giornata_number": 1, f"decisive_{p.id}": "win"})
        self.assertEqual(score(), Decimal("11"))
        perf.refresh_from_db()
        self.assertEqual((perf.goals_win, perf.goals_draw), (1, 0))


class BenchLimitTests(Base):
    TEAMS = 1

    def setUp(self):
        super().setUp()
        self.t = self.teams[0]
        self.d = [Player.objects.create(name=f"D{i}", role="D", team="Roma", league=self.league, owner=self.t) for i in range(5)]

    def test_new_lineups_are_cut_and_locked_ones_are_not(self):
        ids = [p.id for p in self.d]
        services.save_formation(self.t, "3-4-3", [""] * 11, ids[::-1], giornata=self.g[0])
        lock_formations(self.g[0])
        self.season.rules = {"bench_limits": {"D": 2}}
        self.season.save()
        services.save_formation(self.t, "3-4-3", [""] * 11, ids[::-1], giornata=self.g[1])
        lock_formations(self.g[1])
        bench = lambda g: MatchdayFormation.objects.get(giornata=g).bench_ids     # noqa: E731
        self.assertEqual(bench(self.g[0]), ids[::-1])
        self.assertEqual(bench(self.g[1]), ids[::-1][:2])                  # nell'ordine scelto
        services.admin_save_matchday_formation(self.t, self.g[0], "3-4-3", [""] * 11, ids)
        self.assertEqual(len(bench(self.g[0])), 5)                         # giocata con la panchina intera

    def test_3_6_1(self):
        module = services.save_formation(self.t, "3-6-1", [""] * 11).module
        self.assertEqual(module, "3-6-1")


class TableTests(Base):
    TEAMS = 4

    def setUp(self):
        super().setUp()
        a, b, c, d = self.teams
        for g, h, w in ((0, a, c), (0, b, d)):
            Fixture.objects.create(giornata=self.g[g], competition=self.champ, home=h, away=w)
        # a vince 3-0 con 78, b vince 1-0 con 80 (gol scritti a mano).
        services.set_manual_scores(self.g[0], {a: (Decimal("78"), 3), c: (Decimal("50"), 0),
                                               b: (Decimal("80"), 1), d: (Decimal("60"), 0)})

    def test_total_before_goal_difference_only_when_chosen(self):
        a, b = self.teams[:2]
        self.assertEqual([r["team"] for r in self.rows()[:2]], [a, b])
        self.season.rules = {"table_order": "total"}
        self.season.save()
        self.assertEqual([r["team"] for r in self.rows()[:2]], [b, a])

    def test_penalty_moves_the_table_and_the_decree_and_can_be_removed(self):
        a, b = self.teams[:2]
        self.client.force_login(self.owner)
        url = reverse("admin_competition_penalty", args=[self.champ.id])
        self.client.post(url, {"team": a.id, "points": "2", "note": "Formazione"})
        self.assertEqual(self.rows()[0]["team"], b)
        self.assertEqual(salary.app_ranking(self.league)[0], b.id)
        html = self.client.get(reverse("admin_competitions"), {"league": self.league.id, "comp": self.champ.id}).content.decode()
        self.assertIn("(−2)", html)
        self.client.post(url, {"team": a.id, "points": "-3"})              # non valida
        self.client.post(url, {"remove": "0"})
        self.assertEqual(self.rows()[0]["team"], a)

    def test_penalties_and_winner_stay_in_their_season(self):
        self.champ.settings = {"penalties": [{"team": self.teams[0].id, "points": 1, "note": ""}], "winner_id": 1, "win_points": 3}
        self.champ.save()
        new = roll_season(self.league).competitions.get(name="Campionato")
        self.assertEqual(new.settings, {"win_points": 3})

    def test_cup_games_do_not_count_for_the_decree_ranking(self):
        a, b, _c, d = self.teams
        cup = Competition.objects.create(season=self.season, name="Coppa", kind="SUPERCOPPA")
        for g in (1, 2):
            Fixture.objects.create(giornata=self.g[g], competition=cup, home=d, away=b)
            self.play(self.g[g], {d: 90, b: 50})
        self.assertEqual(salary.app_ranking(self.league)[0], a.id)


class SeededCupTests(Base):
    """6.02: le prime 8 dopo l'ottava giornata, 1ª-8ª, 2ª-7ª…, finale secca."""

    def setUp(self):
        super().setUp()
        setup_round_robin_competition(self.champ)
        self.cup = Competition.objects.create(season=self.season, name="Coppa Lugnanese", kind="KNOCKOUT", settings={
            "seed_after": 8, "seed_teams": 8, "two_legged": True, "final_single": True})
        self.assertEqual(setup_knockout_competition(self.cup, two_legged=True), [])

    def everyone(self):
        return {t: 100 - 6 * i for i, t in enumerate(self.teams)}

    def test_from_the_table_to_a_single_final(self):
        for g in self.g[:7]:
            self.play(g, self.everyone())
        self.assertFalse(self.cup.fixtures.exists())
        self.play(self.g[7], self.everyone())
        order = [r["team"].id for r in self.rows()][:8]
        first = [(f.home_id, f.away_id) for f in self.cup.fixtures.filter(giornata=self.g[8]).order_by("id")]
        self.assertEqual(first, [(order[i], order[7 - i]) for i in range(4)])
        self.assertEqual(self.cup.fixtures.filter(giornata=self.g[9]).count(), 4)
        for g in self.g[8:13]:
            self.play(g, self.everyone())
        final = self.cup.fixtures.filter(stage__startswith="Finale")
        self.assertEqual([f.stage for f in final], ["Finale"])
        self.cup.refresh_from_db()
        self.assertEqual(self.cup.settings["winner_id"], self.teams[0].id)

    def test_a_corrected_giornata_redraws_the_cup_not_yet_played(self):
        for g in self.g[:8]:
            self.play(g, self.everyone())
        Competition.objects.filter(pk=self.champ.pk).update(
            settings={"penalties": [{"team": self.teams[0].id, "points": 99, "note": ""}]})
        self.play(self.g[7], self.everyone())
        self.assertFalse(knockout._rounds(self.cup)[0][1][0].home_id == self.teams[0].id)
        self.assertEqual(self.cup.fixtures.count(), 8)

    def test_the_wizard_creates_it(self):
        self.client.force_login(self.owner)
        self.client.post(reverse("admin_competition_create"), {
            "league_id": self.league.id, "name": "Coppa bis", "kind": "KNOCKOUT", "two_legged": "1", "final_single": "1",
            "seed_mode": "standings", "seed_after": "8", "seed_teams": "8"})
        comp = Competition.objects.get(name="Coppa bis")
        self.assertEqual((comp.settings["seed_after"], comp.settings["seed_teams"], comp.settings["final_single"]), (8, 8, True))
        self.assertFalse(comp.fixtures.exists())


class EuropeanCupsTests(Base):
    """6.03: girone a 8, le prime 4 in Champions, le altre 4 in Europa League."""

    def everyone(self):
        return {t: 100 - 6 * i for i, t in enumerate(self.teams)}

    def create(self, **extra):
        self.client.force_login(self.owner)
        data = {"league_id": self.league.id, "name": "Coppe europee", "kind": "EUROPE", "start_giornata": "2",
                "europe_team": [t.id for t in self.teams[:8]]}
        self.client.post(reverse("admin_competition_create"), {**data, **extra})
        return {(c.settings or {}).get("europe"): c for c in self.season.competitions.all()}

    def test_from_the_group_to_the_two_finals(self):
        comps = self.create()
        eight = {t.id for t in self.teams[:8]}
        group = comps["girone"].fixtures.all()
        self.assertEqual((group.count(), {f.giornata.number for f in group}), (28, set(range(2, 9))))
        self.assertEqual({t for f in group for t in (f.home_id, f.away_id)}, eight)
        self.assertEqual(len(compute_competition_standings(comps["girone"])["standings"]), 8)
        for g in self.g[1:7]:
            self.play(g, self.everyone())
        self.assertFalse(comps["champions"].fixtures.exists())
        self.play(self.g[7], self.everyone())
        order = [r["team"].id for r in compute_competition_standings(comps["girone"])["standings"]]
        for key, four in (("champions", order[:4]), ("europa", order[4:])):
            semis = list(comps[key].fixtures.filter(giornata=self.g[8]).order_by("id"))
            self.assertEqual([(f.home_id, f.away_id) for f in semis], [(four[0], four[3]), (four[1], four[2])])
        for g in self.g[8:11]:
            self.play(g, self.everyone())
        for key, winner in (("champions", self.teams[0]), ("europa", self.teams[4])):
            comps[key].refresh_from_db()
            self.assertEqual(comps[key].settings["winner_id"], winner.id)
            self.assertEqual(comps[key].fixtures.filter(stage="Finale").count(), 1)
        self.assertEqual(comps["champions"].settings["prizes"], {"credits": [300, 150, 100], "euro": [100]})

    def test_the_group_is_never_the_championship(self):
        from ..services.matchday_view import main_competition
        self.create()
        self.assertEqual(main_competition(self.season), self.champ)
        self.champ.delete()
        self.assertIsNone(main_competition(self.season))

    def test_wrong_number_twice_or_too_late_creates_nothing(self):
        self.create(europe_team=[t.id for t in self.teams[:7]])
        self.create(start_giornata="7")
        self.play(self.g[2], self.everyone())
        self.create()                                   # la 3 è già giocata
        Giornata.objects.filter(pk=self.g[2].pk).update(status=Giornata.Status.SCHEDULED)
        self.assertEqual(self.season.competitions.count(), 1)
        self.create()
        self.create()
        self.assertEqual(self.season.competitions.count(), 4)

    def test_next_season_takes_the_first_eight_of_the_old_championship(self):
        self.create()
        services_pairs = [(self.teams[i], self.teams[9 - i]) for i in range(5)]
        for h, a in services_pairs:
            Fixture.objects.create(giornata=self.g[0], competition=self.champ, home=h, away=a)
        self.play(self.g[0], {t: 60 + 6 * i for i, t in enumerate(self.teams)})      # vincono le ultime
        first = [r["team"].id for r in self.rows()][:8]
        new = roll_season(self.league)
        group = next(c for c in new.competitions.all() if c.settings.get("europe") == "girone")
        self.assertEqual(group.settings["teams"], first)
        self.assertEqual({t for f in group.fixtures.all() for t in (f.home_id, f.away_id)}, set(first))

    def test_the_wizard_proposes_eight_teams_in_console_and_app(self):
        self.client.force_login(self.owner)
        for page in ("admin_competitions", "app_lega"):
            html = self.client.get(reverse(page), {"league": self.league.id, "tab": "competizioni"}).content.decode()
            self.assertEqual(html.count('name="europe_team"'), 10, page)
            self.assertEqual(sum("checked" in p.split(">")[0] for p in html.split('name="europe_team"')[1:]), 8, page)


class SeedFromAnEarlierTableTests(Base):
    TEAMS = 4

    def test_later_giornate_do_not_move_the_seeds(self):
        from ..services.competitions import seed_cup
        a, b, c, d = self.teams
        for g, h, w in ((0, a, c), (0, b, d), (1, d, a), (1, c, b)):
            Fixture.objects.create(giornata=self.g[g], competition=self.champ, home=h, away=w)
        self.play(self.g[0], {a: 90, b: 80, c: 50, d: 40})
        self.play(self.g[1], {a: 40, b: 40, c: 90, d: 100})
        cup = Competition(season=self.season, kind="KNOCKOUT", settings={"seed_after": 1, "seed_teams": 2})
        self.assertEqual(seed_cup(cup), [a.id, b.id])
