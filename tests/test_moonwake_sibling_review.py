"""Unregistered MoonWake siblings stay HUMAN_REVIEW; no deletion authority."""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from filesteward.ownership import moonwake_sibling_review as review


class MoonwakeSiblingReviewTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        home = Path(self.tmp.name)
        self.dev = home / "dev"
        self.dev.mkdir()
        self.moonwake = self.dev / "MoonWake"
        self.moonwake.mkdir()
        (self.dev / "Moonwake-wt-active").mkdir()
        (self.dev / "Moonwake-orphan-clone").mkdir()
        (self.dev / "Moonwake-orphan-clone" / ".git").mkdir()
        (self.dev / "OtherProject").mkdir()

    def test_registered_and_canonical_are_excluded(self):
        registered = {
            review._norm(self.moonwake),
            review._norm(self.dev / "Moonwake-wt-active"),
        }
        with mock.patch.object(review, "registered_moonwake_worktrees", return_value=registered), \
             mock.patch("subprocess.run") as run:
            run.return_value = mock.Mock(
                returncode=0,
                stdout="https://github.com/EndeavorEverlasting/Moonwake.git\n",
            )
            report = review.classify_dev_siblings(
                dev_root=self.dev, moonwake_root=self.moonwake, registered=registered,
            )
        names = {row["name"] for row in report["candidates"]}
        self.assertEqual(names, {"Moonwake-orphan-clone"})
        row = report["candidates"][0]
        self.assertEqual(row["disposition"], "HUMAN_REVIEW")
        self.assertEqual(row["reason"], "MOONWAKE_UNREGISTERED_OR_NON_GIT_SIBLING")
        self.assertTrue(row["git_marker_present"])
        self.assertEqual(row["authority"]["delete"], False)
        self.assertEqual(report["authority"]["schedule"], False)

    def test_noncanonical_moonwake_holds(self):
        with mock.patch("subprocess.run") as run:
            run.return_value = mock.Mock(returncode=0, stdout="https://example.com/other.git\n")
            with self.assertRaisesRegex(RuntimeError, "NONCANONICAL_MOONWAKE_CHECKOUT"):
                review.classify_dev_siblings(dev_root=self.dev, moonwake_root=self.moonwake)

    def test_cli_emits_review_queue_json(self):
        import io
        import contextlib
        registered = {review._norm(self.moonwake)}
        buffer = io.StringIO()
        with mock.patch.object(review, "registered_moonwake_worktrees", return_value=registered), \
             mock.patch("subprocess.run") as run, \
             contextlib.redirect_stdout(buffer):
            run.return_value = mock.Mock(
                returncode=0,
                stdout="https://github.com/EndeavorEverlasting/Moonwake.git\n",
            )
            code = review.main([
                "--dev-root", str(self.dev),
                "--moonwake-root", str(self.moonwake),
            ])
        self.assertEqual(code, 0)
        payload = json.loads(buffer.getvalue())
        self.assertEqual(payload["schema_version"], review.SCHEMA)
        self.assertGreaterEqual(payload["candidate_count"], 1)
        self.assertEqual(payload["authority"]["delete"], False)


if __name__ == "__main__":
    unittest.main()
