"""Planet names in EC2: computer empires name their worlds to fit their empire
(from the EC1 engine), players name or rename theirs, and the API shows them."""
from __future__ import annotations

import json
import random

from tests.helpers import DataTest

from ec2 import lobby
from ec2.engine import EngineError, GameSession
from ec2.empires import name_computer_worlds
from estcon import config as ec_config
from estcon import planets as ec_planets

NN = "Not Named Yet"


def computer_worlds(sess):
    return [p for p in sess.g.planets if p.owner and sess.g.player(p.owner).active == 255]


class NewGameNamesTests(DataTest):
    def test_computer_homeworlds_fit_their_empire_and_never_repeat(self):
        sess = GameSession.new_game("Crayon Empire", players=9, seed=2026,
                                    homeworld_name="Nystromia", data_root=self.data)
        worlds = computer_worlds(sess)
        self.assertEqual(len(worlds), 8)
        for p in worlds:
            theme = ec_planets.theme_for(sess.g.player(p.owner).name)
            self.assertIn(p.name, ec_planets.EMPIRE_THEMES[theme], (p.owner, p.name))
            self.assertEqual(sess.g.intel_for(p.owner, sess.g.planet_no(p)).name, p.name)
        names = [p.name.lower() for p in sess.g.planets if p.owner]
        self.assertEqual(len(names), len(set(names)))
        # the player's own world keeps the name they gave it
        self.assertEqual(sess.g.planets[sess.me().home - 1].name, "Nystromia")

    def test_naming_is_on_in_every_ec2_game_whatever_the_difficulty(self):
        for level in ("classic", "hard"):
            sess = GameSession.new_game("A", players=4, seed=3, difficulty=level, data_root=self.data)
            cfg = ec_config.load(str(sess.game_path))
            self.assertIs(cfg["planet_names"], True)
            self.assertTrue(ec_config.planet_names(str(sess.game_path)))
            self.assertTrue(all(p.name != NN for p in computer_worlds(sess)))

    def test_same_seed_names_the_same_worlds(self):
        a = GameSession.new_game("A", players=4, seed=11, data_root=self.data)
        first = [(p.x, p.y, p.name) for p in computer_worlds(a)]
        b = GameSession.new_game("A", players=4, seed=11, data_root=self.data)
        self.assertEqual(first, [(p.x, p.y, p.name) for p in computer_worlds(b)])

    def test_lobby_start_names_the_computer_worlds(self):
        lb = lobby.create_lobby(self.data, name="Names Game", players=4, mode="ready",
                                host_empire="Host", host_homeworld="Hearth", host_pin="pin-host",
                                seed=5)
        lobby.start_game(self.data, lb["id"], 1)
        sess = lobby.open_session(self.data, lb["id"], 1)
        worlds = computer_worlds(sess)
        self.assertEqual(len(worlds), 3)
        self.assertTrue(all(p.name != NN for p in worlds))
        self.assertTrue(ec_config.planet_names(str(sess.game_path)))

    def test_helper_does_nothing_without_computer_empires(self):
        sess = GameSession.new_game("A", players=4, seed=3, data_root=self.data)
        for pl in sess.g.players:
            pl.active = 1
        self.assertEqual(name_computer_worlds(sess.g, seed=1), [])


class TurnTests(DataTest):
    def test_computer_colonies_get_names_on_the_turn_and_old_games_are_migrated(self):
        sess = GameSession.new_game("A", players=4, seed=2026, data_root=self.data)
        g = sess.g
        # an older EC2 game: no setting, and computer worlds still "Not Named Yet"
        ec_config.unset(str(sess.game_path), "planet_names")
        for p in computer_worlds(sess):
            p.name = NN
            g.intel_for(p.owner, g.planet_no(p)).name = NN
        sess.save()
        self.assertFalse(ec_config.planet_names(str(sess.game_path)))     # classic, no setting
        sess.end_turn(seed=1)
        self.assertIs(ec_config.load(str(sess.game_path))["planet_names"], True)
        worlds = computer_worlds(sess)
        self.assertTrue(worlds)
        for p in worlds:
            self.assertNotEqual(p.name, NN)
            theme = ec_planets.theme_for(sess.g.player(p.owner).name)
            self.assertIn(p.name, ec_planets.EMPIRE_THEMES[theme])

    def test_a_players_new_colony_waits_for_the_player(self):
        sess = GameSession.new_game("A", players=4, seed=2026, data_root=self.data)
        sess.set_order(1, "colonize", 4, 10)
        out = sess.end_turn(seed=1)
        self.assertEqual([(w["x"], w["y"]) for w in out["unnamed_worlds"]], [(4, 10)])


class RenameTests(DataTest):
    def setUp(self):
        super().setUp()
        self.sess = GameSession.new_game("A", players=4, seed=2026, homeworld_name="Homeworld",
                                         data_root=self.data)
        self.home = self.sess.g.planets[self.sess.me().home - 1]

    def test_rename_any_world_of_your_own(self):
        out = self.sess.name_world(self.home.x, self.home.y, "Second Light")
        self.assertEqual(out, {"x": self.home.x, "y": self.home.y, "name": "Second Light",
                               "previous": "Homeworld"})
        view = self.sess.view()
        mine = next(p for p in view["planets"] if p["x"] == self.home.x and p["y"] == self.home.y)
        self.assertEqual(mine["name"], "Second Light")
        self.assertTrue(mine["is_home"])

    def test_refuses_other_empires_worlds_and_unusable_names(self):
        other = next(p for p in computer_worlds(self.sess))
        with self.assertRaises(EngineError):
            self.sess.name_world(other.x, other.y, "Mine Now")
        for bad in ("Unowned", "not named yet", "   "):
            with self.assertRaises(EngineError):
                self.sess.name_world(self.home.x, self.home.y, bad)
        self.assertEqual(self.home.name, "Homeworld")

    def test_long_names_are_cut_to_twenty(self):
        out = self.sess.name_world(self.home.x, self.home.y, "A" * 40)
        self.assertEqual(out["name"], "A" * 20)


class ApiShowsNamesTests(DataTest):
    def test_rankings_and_standings_carry_known_capitals(self):
        sess = GameSession.new_game("A", players=4, seed=2026, data_root=self.data)
        rows = {r["id"]: r for r in sess.command_reports()["rankings"]}
        self.assertEqual(rows[1]["capital"], sess.g.planets[sess.me().home - 1].name)
        # nothing explored yet: other empires' capitals are not known
        self.assertTrue(all(rows[e]["capital"] is None for e in (2, 3, 4)))
        # once the database knows one, the name is shown
        g = sess.g
        e = 2
        home_no = g.player(e).capital
        it = g.intel_for(1, home_no)
        from estcon.state import fill_intel
        fill_intel(g, it, g.planets[home_no - 1], full=True, year=g.year)
        sess.save()
        rows = {r["id"]: r for r in sess.command_reports()["rankings"]}
        self.assertEqual(rows[2]["capital"], g.planets[home_no - 1].name)
        standings = {s["id"]: s for s in sess.diplomacy()["standings"]}
        self.assertEqual(standings[2]["capital"], rows[2]["capital"])

    def test_scouted_world_shows_the_computer_name_in_planet_entries(self):
        sess = GameSession.new_game("A", players=4, seed=2026, data_root=self.data)
        g = sess.g
        home_no = g.player(3).capital
        from estcon.state import fill_intel
        fill_intel(g, g.intel_for(1, home_no), g.planets[home_no - 1], full=True, year=g.year)
        sess.save()
        planet = next(p for p in sess.view()["planets"]
                      if p["x"] == g.planets[home_no - 1].x and p["y"] == g.planets[home_no - 1].y)
        self.assertEqual(planet["name"], g.planets[home_no - 1].name)
        self.assertEqual(planet["owner_name"], g.player(3).name)
        self.assertIn(planet["name"], ec_planets.EMPIRE_THEMES[ec_planets.theme_for(g.player(3).name)])


class FrontendTests(DataTest):
    def test_rename_form_and_capital_column_are_in_the_pages(self):
        from pathlib import Path
        js = Path(__file__).resolve().parent.parent / "public" / "js"
        panel = (js / "panel.js").read_text(encoding="utf-8")
        self.assertIn("rename-form", panel)
        self.assertIn("api.nameWorld", panel)
        self.assertIn("<th>Capital</th>", (js / "roster.js").read_text(encoding="utf-8"))
