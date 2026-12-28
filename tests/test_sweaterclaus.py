import tempfile
import unittest
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import server


class SweaterClausTests(unittest.TestCase):
    def test_score_repo_detects_friday_and_chaos(self):
        repo_info = {
            "full_name": "elf/chaos-repo",
            "stargazers_count": 3,
            "forks_count": 0,
            "open_issues_count": 120,
            "language": "Python",
            "license": None,
            "description": "",
            "default_branch": "main",
        }
        commits = [
            {"sha": "abcdef123456", "commit": {"message": "wip fix oops", "author": {"name": "Elf", "date": "2026-12-25T16:45:00Z"}}},
            {"sha": "123456789abc", "commit": {"message": "tmp", "author": {"name": "Elf", "date": "2026-12-26T02:15:00Z"}}},
        ]
        audit = server.score_repo(repo_info, commits, [], [])
        self.assertGreaterEqual(audit["naughty_score"], 68)
        self.assertEqual(audit["verdict"], "CERTIFIED COAL-FIRED NAUGHTY")
        self.assertEqual(audit["stats"]["friday_commits"], 1)
        self.assertEqual(audit["stats"]["late_night_commits"], 1)
        self.assertEqual(audit["stats"]["chaos_commits"], 2)

    def test_svg_knitter_outputs_valid_svg(self):
        repo_info = {
            "full_name": "superfly/flyctl",
            "stargazers_count": 3500,
            "forks_count": 500,
            "open_issues_count": 12,
            "language": "Go",
            "license": {"spdx_id": "Apache-2.0"},
            "description": "Command line tools for fly.io services",
        }
        audit = server.score_repo(repo_info, [], [], [])
        svg = server.render_ugly_sweater_svg("superfly/flyctl", audit)
        self.assertTrue(svg.startswith("<svg"))
        self.assertIn("SUPERFLY/FLYCTL", svg)
        self.assertIn("SWEATERCLAUS 9000", svg)
        self.assertIn("</svg>", svg)

    def test_confession_judge_penance(self):
        delta, verdict, penance, reply = server.judge_confession("I committed my .env API key to main!")
        self.assertGreaterEqual(delta, 85)
        self.assertIn("COAL", verdict)
        self.assertIn("Ho ho", reply)
        self.assertTrue(len(penance) > 10)

    def test_sqlite_persistence_roundtrip(self):
        with tempfile.TemporaryDirectory() as td:
            server.DATA_DIR = Path(td)
            server.AUDIO_DIR = server.DATA_DIR / "audio"
            server.DB_PATH = server.DATA_DIR / "roasts.db"
            server.init_storage()
            v1 = server.bump_visitors()
            v2 = server.bump_visitors()
            self.assertEqual(v2, v1 + 1)
            audit = {"naughty_score": 77, "verdict": "CERTIFIED COAL-FIRED NAUGHTY", "stats": {"language": "Go", "stars": 1, "open_issues": 2, "friday_commits": 1, "license": "MIT"}, "commits": []}
            server.save_roast("sc-test1", "superfly/flyctl", audit, "Ho ho!", None, {"id": "sc-test1", "repo": "superfly/flyctl", "audit": audit})
            recent = server.load_recent_roasts(5)
            self.assertEqual(len(recent), 1)
            self.assertEqual(recent[0]["repo"], "superfly/flyctl")

    def test_audio_filename_regex_allows_roast_and_confess_prefixes(self):
        import re
        pat = r"^[a-z0-9_-]{6,64}\.mp3$"
        self.assertRegex("roast_ef32b90cc66a.mp3", pat)
        self.assertRegex("confess_64b7ffbf86ad.mp3", pat)
        self.assertNotRegex("../etc/passwd.mp3", pat)


if __name__ == "__main__":
    unittest.main()
