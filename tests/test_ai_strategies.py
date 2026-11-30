"""Computer empires get hidden, seeded AI strategies in EC2.CFG; no API leaks them."""
from __future__ import annotations

import json
import random
import shutil
from pathlib import Path

from tests.helpers import DataTest
from tests.test_phase3 import CookieClient

from ec2 import lobby, paths
from ec2.empires import AI_STRATEGY_SWITCH_CHANCE, assign_ai_strategies
from ec2.engine import GameSession

from estcon import ai


def cfg(game_path) -> dict:
    return json.loads((Path(game_path) / "EC2.CFG").read_text(encoding="utf-8"))


def assert_hidden(test, body):
    blob = json.dumps(body) if not isinstance(body, (str, bytes)) else body
    if isinstance(blob, bytes):
        blob = blob.decode("utf-8", "replace")
    test.assertNotIn("ai_strateg", blob)
    test.assertNotIn("strategy", blob.lower())
    for key in ai.AI_STRATEGIES:
        test.assertNotIn(f'"{key}"', blob)


class SeededAssignmentTests(DataTest):
    def test_solo_new_game_deals_seeded_strategies(self):
        sess = GameSession.new_game("Crayon Empire", players=4, seed=2026,
                                    difficulty="normal", data_root=self.data)
        c = cfg(sess.game_path)
        self.assertEqual(sorted(c["ai_strategies"]), ["2", "3", "4"])
        self.assertTrue(all(v in ai.AI_STRATEGIES for v in c["ai_strategies"].values()))
        self.assertEqual(len(set(c["ai_strategies"].values())), 3)
        self.assertEqual(c["ai_strategy_switch_chance"], AI_STRATEGY_SWITCH_CHANCE)
        self.assertEqual(c["difficulty"], "normal")
        first = c["ai_strategies"]

        again = GameSession.new_game("Crayon Empire", players=4, seed=2026,
                                     difficulty="normal", data_root=self.data)
        self.assertEqual(cfg(again.game_path)["ai_strategies"], first)

        deals = set()
        for seed in range(1, 8):
            s = GameSession.new_game("Crayon Empire", players=9, seed=seed, data_root=self.data)
            deals.add(tuple(sorted(cfg(s.game_path)["ai_strategies"].items())))
        self.assertGreater(len(deals), 1)

    def test_lobby_start_deals_seeded_strategies(self):
        def start(root):
            lb = lobby.create_lobby(root, name="Weekend War", players=4, mode="ready", seed=99,
                                    host_empire="Host Empire", host_homeworld="Hearth",
                                    host_pin="host-pin")
            lobby.claim_or_login(root, lb["id"], seat=2, pin="guest-pin",
                                 empire_name="Visitor", homeworld_name="Haven")
            lobby.start_game(root, lb["id"], seat=1)
            return cfg(paths.game_dir(root, lb["id"]))

        a = start(self.data)
        self.assertEqual(sorted(a["ai_strategies"]), ["3", "4"])   # humans have none
        self.assertEqual(a["ai_strategy_switch_chance"], AI_STRATEGY_SWITCH_CHANCE)
        other = str(Path(self.data) / "other-root")
        Path(other).mkdir()
        try:
            self.assertEqual(start(other)["ai_strategies"], a["ai_strategies"])
        finally:
            shutil.rmtree(other, ignore_errors=True)

    def test_engine_reads_back_what_ec2_wrote(self):
        sess = GameSession.new_game("Crayon Empire", players=4, seed=5, data_root=self.data)
        self.assertEqual(ai.strategies(str(sess.game_path)),
                         {int(k): v for k, v in cfg(sess.game_path)["ai_strategies"].items()})

    def test_helper_only_deals_to_computer_seats(self):
        class P:
            def __init__(self, active):
                self.active = active
        path = Path(self.data) / "g"
        path.mkdir()
        dealt = assign_ai_strategies(path, [P(1), P(255), P(0), P(255)], rng=random.Random(1))
        self.assertEqual(sorted(dealt), [2, 4])


class HiddenFromApiTests(CookieClient):
    def test_solo_api_never_shows_strategies(self):
        status, _, state = self.post("/api/game/new", {
            "empire_name": "Crayon Empire", "homeworld_name": "Nystromia",
            "players": 4, "seed": 2026, "difficulty": "normal",
        })
        self.assertEqual(status, 201, state)
        game_path = paths.solo_path(paths.data_dir(self.data))
        self.assertEqual(len(cfg(game_path)["ai_strategies"]), 3)
        assert_hidden(self, state)
        for route in ("/api/status", "/api/game/state", "/api/game", "/api/game/diplomacy",
                      "/api/game/battles", "/api/game/reports", "/api/lobbies"):
            status, _, body = self.get(route)
            self.assertEqual(status, 200, route)
            assert_hidden(self, body)
        status, _, body = self.post("/api/game/end-turn", {"seed": 3})
        self.assertEqual(status, 200)
        assert_hidden(self, body)
        self.assertEqual(len(cfg(game_path)["ai_strategies"]), 3)

    def test_lobby_api_never_shows_strategies(self):
        lb = self.create_host("Hidden Minds")
        gid = lb["id"]
        status, _, data = self.post("/api/lobbies/%s/start" % gid, {})
        self.assertEqual(status, 200, data)
        assert_hidden(self, data)
        self.assertEqual(len(cfg(paths.game_dir(paths.data_dir(self.data), gid))["ai_strategies"]), 3)
        for route in ("/api/lobbies", "/api/lobbies/%s" % gid, "/api/lobbies/%s/game" % gid,
                      "/api/status"):
            status, _, body = self.get(route)
            self.assertIn(status, (200, 404), route)
            assert_hidden(self, body)
