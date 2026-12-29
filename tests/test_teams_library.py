import sqlite3
import tempfile
import unittest
from pathlib import Path

import app as flask_app
import engine.history_store as history_store
from engine.teams_store import (
    delete_team,
    export_library,
    get_team,
    import_library,
    list_teams,
    rename_team,
    save_team,
    update_team_meta,
)


def _sample_team():
    return [
        {
            "name": "Great Tusk",
            "species": "Great Tusk",
            "ability": "Protosynthesis",
            "item": "Heavy-Duty Boots",
            "nature": "Jolly",
            "level": 100,
            "tera": "Steel",
            "moves": ["Headlong Rush", "Rapid Spin", "Ice Spinner", "Stealth Rock"],
            "evs": {"hp": 0, "atk": 252, "def": 4, "spa": 0, "spd": 0, "spe": 252},
            "ivs": {"hp": 31, "atk": 31, "def": 31, "spa": 31, "spd": 31, "spe": 31},
        },
        {
            "name": "Gholdengo",
            "species": "Gholdengo",
            "ability": "Good as Gold",
            "item": "Leftovers",
            "nature": "Bold",
            "level": 100,
            "tera": "Fairy",
            "moves": ["Make It Rain", "Shadow Ball", "Recover", "Nasty Plot"],
            "evs": {"hp": 252, "atk": 0, "def": 196, "spa": 0, "spd": 0, "spe": 60},
            "ivs": {"hp": 31, "atk": 0, "def": 31, "spa": 31, "spd": 31, "spe": 31},
        },
    ]


class TestTeamsLibrary(unittest.TestCase):
    def setUp(self):
        self._tmpdir = tempfile.TemporaryDirectory()
        self._orig_db = history_store.DB_PATH
        history_store.DB_PATH = Path(self._tmpdir.name) / "test_history.db"
        self.client = flask_app.app.test_client()

    def tearDown(self):
        history_store.DB_PATH = self._orig_db
        self._tmpdir.cleanup()

    def test_store_crud_and_filtering(self):
        created = save_team("Tusk Balance", "gen9ou", _sample_team(), notes="Core test")
        self.assertEqual(created["name"], "Tusk Balance")
        self.assertEqual(created["format"], "gen9ou")
        self.assertEqual(created["count"], 2)
        self.assertEqual(len(created["preview"]), 2)
        self.assertEqual(created["preview"][0]["sprite"], "greattusk")

        nd_created = save_team("NatDex Test", "nationaldex", _sample_team()[:1])
        self.assertEqual(nd_created["format"], "gen9nationaldex")

        self.assertEqual(len(list_teams()), 2)
        self.assertEqual(len(list_teams("gen9ou")), 1)
        self.assertEqual(len(list_teams("gen9nationaldex")), 1)

        updated = save_team(
            "Tusk Balance v2",
            "gen9ou",
            _sample_team(),
            notes="Updated",
            team_id=created["id"],
        )
        self.assertEqual(updated["id"], created["id"])
        self.assertEqual(updated["name"], "Tusk Balance v2")
        self.assertEqual(updated["notes"], "Updated")

        renamed = rename_team(created["id"], "Renamed Balance")
        self.assertEqual(renamed["name"], "Renamed Balance")

        deleted = delete_team(created["id"])
        self.assertIsNotNone(deleted)
        self.assertEqual(deleted["name"], "Renamed Balance")
        self.assertEqual(len(deleted["team"]), 2)
        self.assertIsNone(get_team(created["id"]))
        self.assertIsNone(delete_team(created["id"]))

    def test_store_validation(self):
        with self.assertRaises(ValueError):
            save_team("", "gen9ou", _sample_team())
        with self.assertRaises(ValueError):
            save_team("Empty", "gen9ou", [])
        with self.assertRaises(ValueError):
            save_team("Too Big", "gen9ou", _sample_team() * 4)
        with self.assertRaises(ValueError):
            rename_team(1, "   ")

    def test_api_routes_crud(self):
        # Bad payloads
        r_bad = self.client.post("/api/teams", json={"name": "", "team": _sample_team()})
        self.assertEqual(r_bad.status_code, 400)

        # Create
        r_create = self.client.post(
            "/api/teams",
            json={"name": "OU Core", "format": "gen9ou", "team": _sample_team(), "notes": "Ladder"},
        )
        self.assertEqual(r_create.status_code, 201)
        data = r_create.get_json()
        tid = data["id"]
        self.assertEqual(data["name"], "OU Core")

        # Update existing
        r_upd = self.client.post(
            "/api/teams",
            json={"id": tid, "name": "OU Core v2", "format": "gen9ou", "team": _sample_team()},
        )
        self.assertEqual(r_upd.status_code, 200)
        self.assertEqual(r_upd.get_json()["name"], "OU Core v2")

        # List + filter
        r_nd = self.client.post(
            "/api/teams",
            json={"name": "ND Core", "format": "gen9nationaldex", "team": _sample_team()[:1]},
        )
        self.assertEqual(r_nd.status_code, 201)
        self.assertEqual(len(self.client.get("/api/teams").get_json()["teams"]), 2)
        self.assertEqual(len(self.client.get("/api/teams?format=gen9ou").get_json()["teams"]), 1)
        self.assertEqual(len(self.client.get("/api/teams?format=gen9nationaldex").get_json()["teams"]), 1)

        # Get 200 & 404
        self.assertEqual(self.client.get(f"/api/teams/{tid}").status_code, 200)
        self.assertEqual(self.client.get("/api/teams/999999").status_code, 404)

        # Rename 200, 400, 404
        r_ren = self.client.patch(f"/api/teams/{tid}", json={"name": "OU Renamed"})
        self.assertEqual(r_ren.status_code, 200)
        self.assertEqual(r_ren.get_json()["name"], "OU Renamed")
        self.assertEqual(self.client.patch(f"/api/teams/{tid}", json={"name": ""}).status_code, 400)
        self.assertEqual(self.client.patch("/api/teams/999999", json={"name": "X"}).status_code, 404)

        # Delete 200 & 404
        r_del = self.client.delete(f"/api/teams/{tid}")
        self.assertEqual(r_del.status_code, 200)
        self.assertEqual(r_del.get_json()["deleted"]["name"], "OU Renamed")
        self.assertEqual(self.client.delete(f"/api/teams/{tid}").status_code, 404)

    def test_favorites_tags_search_migration_and_backup(self):
        # Simulate an older saved_teams table without tags/is_favorite
        conn = sqlite3.connect(str(history_store.DB_PATH))
        conn.execute("""
            CREATE TABLE saved_teams (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                format TEXT NOT NULL,
                notes TEXT DEFAULT '',
                team_json TEXT NOT NULL,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
        """)
        conn.commit()
        conn.close()

        t1 = save_team("Alpha Rain", "gen9ou", _sample_team(), notes="Swift swim", tags="rain, Ladder, rain")
        t2 = save_team("Beta Stall", "gen9ou", _sample_team()[:1], tags="stall,tournament", is_favorite=True)
        self.assertEqual(t1["tags"], ["rain", "ladder"])
        self.assertTrue(t2["is_favorite"])

        # Favorites ordered first
        listed = list_teams()
        self.assertEqual(listed[0]["id"], t2["id"])
        self.assertEqual(len(list_teams(favorites_only=True)), 1)
        self.assertEqual(len(list_teams(tag="ladder")), 1)
        self.assertEqual(len(list_teams(query="gholdengo")), 1)
        self.assertEqual(len(list_teams(query="swift swim")), 1)

        # Update metadata via PATCH
        r_patch = self.client.patch(
            f"/api/teams/{t1['id']}",
            json={"is_favorite": True, "tags": "ladder,favorite", "notes": "Updated note"},
        )
        self.assertEqual(r_patch.status_code, 200)
        p_data = r_patch.get_json()
        self.assertTrue(p_data["is_favorite"])
        self.assertEqual(p_data["tags"], ["ladder", "favorite"])
        self.assertEqual(p_data["notes"], "Updated note")

        # API query filters & tags list
        r_q = self.client.get("/api/teams?favorites=1&tag=favorite&q=alpha").get_json()
        self.assertEqual(len(r_q["teams"]), 1)
        self.assertIn("stall", r_q["tags"])
        self.assertIn("favorite", r_q["tags"])

        # Export & import backup round-trip
        backup = self.client.get("/api/teams/export").get_json()
        self.assertEqual(backup["version"], 1)
        self.assertEqual(backup["count"], 2)
        history_store.DB_PATH.unlink(missing_ok=True)
        r_imp = self.client.post(
            "/api/teams/import",
            json={"teams": backup["teams"] + [{"name": "Broken", "team": []}]},
        )
        self.assertEqual(r_imp.status_code, 200)
        imp_res = r_imp.get_json()
        self.assertEqual(imp_res["imported"], 2)
        self.assertEqual(imp_res["skipped"], 1)
        self.assertEqual(len(list_teams()), 2)

        # Direct helper sanity
        self.assertEqual(update_team_meta(999999, name="Nope"), None)
        self.assertEqual(export_library("gen9nationaldex")["count"], 0)
        with self.assertRaises(ValueError):
            import_library({"teams": "not-a-list"})

    def test_templates_wire_teams_library(self):
        team_html = self.client.get("/team").get_data(as_text=True)
        for token in (
            'id="libraryModal"',
            "/api/teams",
            "openLibraryModal()",
            "libSearch",
            "libTagFilter",
            "libFavOnly",
            "exportLibraryBackup",
            "importLibraryBackup",
            "copyLibraryPaste",
            "/static/library.js",
        ):
            self.assertIn(token, team_html)

        gen_html = self.client.get("/generator").get_data(as_text=True)
        self.assertIn("Save to Library", gen_html)
        self.assertIn("/api/teams", gen_html)
        self.assertIn("saveToLibrary(", gen_html)


if __name__ == "__main__":
    unittest.main()
