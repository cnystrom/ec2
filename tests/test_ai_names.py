"""Computer-controlled empires draw unique names from the 20-name sci-fi pool."""
from __future__ import annotations

import random
from pathlib import Path

from tests.helpers import DataTest

from ec2.engine import (
    AI_EMPIRE_NAMES,
    GameSession,
    emblem_key,
    pick_ai_empire_names,
)
from ec2 import lobby


class PickAiEmpireNamesTests(DataTest):
    def test_excludes_used_names_and_is_deterministic(self):
        a = pick_ai_empire_names(3, used_names=["Stellar Concord"], rng=random.Random(2026))
        b = pick_ai_empire_names(3, used_names=["stellar concord"], rng=random.Random(2026))
        self.assertEqual(a, b)
        self.assertEqual(len(a), 3)
        self.assertEqual(len(set(a)), 3)
        self.assertTrue(all(n in AI_EMPIRE_NAMES for n in a))
        self.assertNotIn("Stellar Concord", a)
        other = pick_ai_empire_names(3, used_names=["Stellar Concord"], rng=random.Random(7))
        self.assertNotEqual(a, other)

    def test_overflow_appends_ii_within_limit(self):
        names = pick_ai_empire_names(24, used_names=["Hero"], rng=random.Random(1))
        self.assertEqual(len(names), 24)
        self.assertEqual(len({n.lower() for n in names}), 24)
        self.assertTrue(all(len(n) <= 20 for n in names))
        self.assertEqual(sum(n.endswith(" II") for n in names), 4)
        self.assertTrue(all(not n.startswith("Rogues") for n in names))


class EmblemMappingTests(DataTest):
    def test_named_factions_and_cycling(self):
        self.assertEqual(emblem_key(1, yours=True, name="Stellar Concord"), "player")
        self.assertEqual(emblem_key(2, name="Esterian Hegemony"), "enemy")
        self.assertEqual(emblem_key(3, name="Stellar Concord"), "stellar-concord")
        self.assertEqual(emblem_key(4, name="Iron Syndicate"), "iron-syndicate")
        self.assertEqual(emblem_key(5, name="Esterian Hegemon II"), "enemy")
        self.assertEqual(emblem_key(6, name="stellar concord"), "stellar-concord")
        # Other pooled names cycle through the four AI emblem slots.
        self.assertIn(
            emblem_key(7, name="Valkyrie Directorate"),
            ("rogue", "stellar-concord", "iron-syndicate", "enemy"),
        )


class SoloNewGameNamesTests(DataTest):
    def test_solo_assigns_unique_pool_names(self):
        sess = GameSession.new_game(
            "Crayon Empire", players=4, seed=2026, data_root=self.data,
        )
        names = [p.name for p in sess.g.players]
        self.assertEqual(names[0], "Crayon Empire")
        ai = names[1:]
        self.assertEqual(len(ai), 3)
        self.assertEqual(len(set(ai)), 3)
        self.assertTrue(all(n in AI_EMPIRE_NAMES for n in ai))
        self.assertTrue(all(not n.startswith("Rogues") for n in ai))

        # Deterministic for the same seed and human name.
        again = GameSession.new_game(
            "Crayon Empire", players=4, seed=2026, data_root=self.data,
        )
        self.assertEqual([p.name for p in again.g.players], names)

        # A human who takes a pool name keeps it; AI seats skip it.
        clash = GameSession.new_game(
            "Stellar Concord", players=4, seed=2026, data_root=self.data,
        )
        clash_names = [p.name for p in clash.g.players]
        self.assertEqual(clash_names[0], "Stellar Concord")
        self.assertNotIn("Stellar Concord", clash_names[1:])
        self.assertTrue(all(n in AI_EMPIRE_NAMES for n in clash_names[1:]))

        view = sess.view()
        for emp in view["empires"]:
            if emp["yours"]:
                self.assertEqual(emp["emblem"], "player")
            else:
                self.assertIn(emp["emblem"], ("rogue", "stellar-concord", "iron-syndicate", "enemy"))
                if emp["name"] == "Esterian Hegemony":
                    self.assertEqual(emp["emblem"], "enemy")
                elif emp["name"] == "Stellar Concord":
                    self.assertEqual(emp["emblem"], "stellar-concord")
                elif emp["name"] == "Iron Syndicate":
                    self.assertEqual(emp["emblem"], "iron-syndicate")


class LobbyStartNamesTests(DataTest):
    def test_unclaimed_ai_seats_get_pool_names(self):
        lb = lobby.create_lobby(
            self.data,
            name="Weekend War",
            players=4,
            mode="ready",
            seed=99,
            host_empire="Host Empire",
            host_homeworld="Hearth",
            host_pin="host-pin",
        )
        lobby.claim_or_login(
            self.data, lb["id"],
            seat=2, pin="guest-pin",
            empire_name="Visitor", homeworld_name="Haven",
        )
        started = lobby.start_game(self.data, lb["id"], seat=1)
        seats = list((started.get("seats") or {}).values())
        humans = [s for s in seats if s.get("claimed") and not s.get("rogue")]
        rogues = [s for s in seats if s.get("rogue")]
        self.assertEqual(len(humans), 2)
        self.assertEqual(len(rogues), 2)
        ai_names = [s["empire_name"] for s in rogues]
        self.assertEqual(len(set(ai_names)), 2)
        self.assertTrue(all(n in AI_EMPIRE_NAMES for n in ai_names))
        self.assertTrue(all(not n.startswith("Rogues") for n in ai_names))
        self.assertNotIn("Host Empire", ai_names)
        self.assertNotIn("Visitor", ai_names)
        all_names = [s["empire_name"] for s in seats]
        self.assertEqual(len(all_names), len(set(n.lower() for n in all_names)))

        # Same seed and human names yield the same AI names.
        import shutil
        other_root = str(Path(self.data) / "other-root")
        Path(other_root).mkdir()
        try:
            lb2 = lobby.create_lobby(
                other_root,
                name="Weekend War",
                players=4,
                mode="ready",
                seed=99,
                host_empire="Host Empire",
                host_homeworld="Hearth",
                host_pin="host-pin",
            )
            lobby.claim_or_login(
                other_root, lb2["id"],
                seat=2, pin="guest-pin",
                empire_name="Visitor", homeworld_name="Haven",
            )
            started2 = lobby.start_game(other_root, lb2["id"], seat=1)
            self.assertEqual(
                [s["empire_name"] for s in (started2.get("seats") or {}).values() if s.get("rogue")],
                ai_names,
            )
        finally:
            shutil.rmtree(other_root, ignore_errors=True)


class LargeGalaxyNamesTests(DataTest):
    def test_25_player_galaxy_assigns_24_unique_short_names(self):
        sess = GameSession.new_game("Hero", players=25, seed=42, data_root=self.data)
        names = [p.name for p in sess.g.players]
        self.assertEqual(names[0], "Hero")
        ai = names[1:]
        self.assertEqual(len(ai), 24)
        self.assertEqual(len({n.lower() for n in ai}), 24)
        self.assertTrue(all(len(n) <= 20 for n in ai))
        self.assertTrue(all(not n.startswith("Rogues") for n in ai))
        self.assertEqual(sum(n.endswith(" II") for n in ai), 4)
        # The 20 unsuffixed names should all appear (human name was not in the pool).
        self.assertEqual(set(n for n in ai if not n.endswith(" II")), set(AI_EMPIRE_NAMES))
