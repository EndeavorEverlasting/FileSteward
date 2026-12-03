"""P16: synthetic, path-free Git transport and return-receipt regressions."""
import unittest

from filesteward.ownership._git_probe import GitProbeResult
from filesteward.ownership.git_interop import (
    export_git_evidence, consume_workflow_assessment, canonical_digest,
)


def probe(**overrides):
    data = dict(root="/private/home/project", is_repository=True,
                clean_working_tree=True, has_staged=False, has_untracked=False,
                has_unpushed_or_unique_branch=False, remote_recoverable=True,
                is_current_worktree=False, branch="private-feature",
                remotes=("secret-remote",), detached=False, probe_errors=())
    data.update(overrides)
    return GitProbeResult(**data)


def packet(**overrides):
    return export_git_evidence(probe(**overrides),
                               repository_alias="repo-01", observed_at="2026-12-03T06:00:00Z")


class GitInteropTests(unittest.TestCase):
    def test_clean_evidence_is_advisory_and_private_fields_are_omitted(self):
        result = packet()
        self.assertTrue(result["coverage"]["complete"])
        self.assertIs(result["facts"]["dirty"], False)
        self.assertEqual(result["authority"], {"dispatch": False, "merge": False, "delete": False})
        self.assertNotIn("/private/home", str(result))
        self.assertNotIn("secret-remote", str(result))
        self.assertNotIn("private-feature", str(result))
        self.assertNotIn("root", result)

    def test_partial_probe_never_infers_clean_or_safe(self):
        result = packet(probe_errors=("status_failed",), clean_working_tree=True)
        self.assertFalse(result["coverage"]["complete"])
        self.assertTrue(all(value is None for key, value in result["facts"].items()
                            if key != "is_repository"))

    def test_not_a_repo_never_infers_stable(self):
        result = packet(is_repository=False)
        self.assertEqual(result["coverage"]["gaps"], ["not_a_git_work_tree"])
        self.assertIsNone(result["facts"]["remote_recoverable"])

    def test_probe_errors_are_redacted_without_changing_coverage(self):
        result = packet(probe_errors=("/Users/someone/secret.txt", "status_failed"))
        self.assertEqual(result["coverage"]["gaps"],
                         ["probe_error_redacted", "status_failed"])
        self.assertFalse(result["coverage"]["complete"])
        self.assertNotIn("secret.txt", str(result))

    def test_cli_is_explicit_and_read_only(self):
        import contextlib
        from io import StringIO
        from tempfile import TemporaryDirectory
        from unittest.mock import patch
        from filesteward.ownership.git_interop import main
        with TemporaryDirectory() as root:
            output = StringIO()
            with patch("filesteward.ownership.git_interop.probe_git_repository",
                       return_value=probe()), contextlib.redirect_stdout(output):
                self.assertEqual(main(["--root", root, "--alias", "repo-01"]), 0)
            import json
            result = json.loads(output.getvalue())
            self.assertEqual(result["repository_alias"], "repo-01")
            self.assertFalse(result["authority"]["delete"])
            self.assertNotIn(root, output.getvalue())

    def test_cli_recipient_requires_matching_digest_and_grants_nothing(self):
        import contextlib
        import json
        from io import StringIO
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from filesteward.ownership.git_interop import main
        source = packet()
        reply = {"schema_version": "moonwake.git-evidence-assessment/v1",
                 "repository_alias": source["repository_alias"],
                 "source_digest": canonical_digest(source),
                 "outcome": "VERIFY_CHECKOUT",
                 "authority": {"dispatch": False, "merge": False, "delete": False}}
        with TemporaryDirectory() as folder:
            evidence_path, reply_path = Path(folder) / "evidence.json", Path(folder) / "reply.json"
            evidence_path.write_text(json.dumps(source), encoding="utf-8")
            reply_path.write_text(json.dumps(reply), encoding="utf-8")
            output = StringIO()
            with contextlib.redirect_stdout(output):
                self.assertEqual(main(["--packet", str(evidence_path),
                                       "--assessment", str(reply_path)]), 0)
            self.assertEqual(json.loads(output.getvalue())["may_delete"], False)
            reply["source_digest"] = "0" * 64
            reply_path.write_text(json.dumps(reply), encoding="utf-8")
            with contextlib.redirect_stderr(StringIO()), self.assertRaises(SystemExit):
                main(["--packet", str(evidence_path), "--assessment", str(reply_path)])

    def test_receipt_rejects_missing_identity_and_integer_zero_authority(self):
        source = packet()
        feedback = dict(schema_version="moonwake.git-evidence-assessment/v1",
                        repository_alias="repo-01", source_digest=canonical_digest(source),
                        outcome="VERIFY_CHECKOUT",
                        authority={"dispatch": False, "merge": False, "delete": False})
        bad_source = dict(source)
        bad_source.pop("repository_alias")
        bad_feedback = dict(feedback, repository_alias=None,
                            source_digest=canonical_digest(bad_source))
        with self.assertRaisesRegex(ValueError, "REPOSITORY_IDENTITY"):
            consume_workflow_assessment(bad_source, bad_feedback)
        for bad_alias in ("", "../unsafe", 14):
            bad_source = dict(source, repository_alias=bad_alias)
            bad_feedback = dict(feedback, repository_alias=bad_alias,
                                source_digest=canonical_digest(bad_source))
            with self.subTest(alias=bad_alias), self.assertRaises(ValueError):
                consume_workflow_assessment(bad_source, bad_feedback)
        feedback["authority"] = {"dispatch": 0, "merge": 0, "delete": 0}
        with self.assertRaisesRegex(ValueError, "AUTHORITY_ESCALATION"):
            consume_workflow_assessment(source, feedback)

    def test_git_probe_optional_locks_disabled_only_for_interop(self):
        from unittest.mock import patch
        from filesteward.ownership.git_interop import _read_only_git
        with patch("filesteward.ownership.git_interop.default_git_command") as git:
            _read_only_git(["status", "--porcelain"], cwd="/tmp/project", env={"X": "Y"})
            self.assertEqual(git.call_args.kwargs["env"],
                             {"X": "Y", "GIT_OPTIONAL_LOCKS": "0"})
        from filesteward.ownership.git_interop import main
        import contextlib
        from io import StringIO
        from tempfile import TemporaryDirectory
        with TemporaryDirectory() as root:
            with patch("filesteward.ownership.git_interop.probe_git_repository",
                       return_value=probe()) as fake, contextlib.redirect_stdout(StringIO()):
                self.assertEqual(main(["--root", root, "--alias", "repo-01"]), 0)
            self.assertIs(fake.call_args.kwargs["run_git"], _read_only_git)

    def test_source_packet_authority_and_producer_cannot_be_forged(self):
        source = packet()
        feedback = dict(schema_version="moonwake.git-evidence-assessment/v1",
                        repository_alias="repo-01", source_digest=canonical_digest(source),
                        outcome="VERIFY_CHECKOUT",
                        authority={"dispatch": False, "merge": False, "delete": False})
        for field, replacement in (("authority", {"dispatch": 0, "merge": 0, "delete": 0}),
                                   ("authority", {"dispatch": True, "merge": False, "delete": False}),
                                   ("producer", "untrusted-agent")):
            bad = dict(source, **{field: replacement})
            attempt = dict(feedback, source_digest=canonical_digest(bad))
            with self.subTest(field=field, replacement=replacement), self.assertRaises(ValueError):
                consume_workflow_assessment(bad, attempt)

    def test_identity_and_timestamp_input_are_bounded(self):
        for alias, time in (("../outside", "2026-12-03T06:00:00Z"),
                            ("valid", "2026-12-03T06:00:00-05:00"),
                            ("", "2026-12-03T06:00:00Z")):
            with self.subTest(alias=alias, time=time), self.assertRaises(ValueError):
                export_git_evidence(probe(), repository_alias=alias, observed_at=time)

    def test_feedback_is_digest_bound_but_never_action_authority(self):
        source = packet()
        feedback = dict(schema_version="moonwake.git-evidence-assessment/v1",
                        repository_alias="repo-01", source_digest=canonical_digest(source),
                        outcome="VERIFY_CHECKOUT",
                        authority={"dispatch": False, "merge": False, "delete": False})
        output = consume_workflow_assessment(source, feedback)
        self.assertFalse(output["may_delete"])
        self.assertFalse(output["may_merge"])
        self.assertFalse(output["may_dispatch"])
        for key, value in (("source_digest", "0" * 64),
                           ("outcome", "DELETE_NOW"),
                           ("authority", {"dispatch": True, "merge": False, "delete": False})):
            bad = dict(feedback, **{key: value})
            with self.subTest(key=key), self.assertRaises(ValueError):
                consume_workflow_assessment(source, bad)


if __name__ == "__main__":
    unittest.main()
