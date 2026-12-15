import tempfile
import unittest
from pathlib import Path

from token_harness.cli import main
from token_harness.config import ConfigError, HarnessConfig


class HarnessCliTests(unittest.TestCase):
    def test_init_generates_all_target_files_and_is_repeatable(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            self.assertEqual(main(["init", directory]), 0)
            self.assertTrue((root / "CLAUDE.md").is_file())
            self.assertTrue((root / "GEMINI.md").is_file())
            self.assertTrue((root / "AGENTS.md").is_file())
            self.assertTrue((root / ".cursor/rules/token-minimization.mdc").is_file())
            self.assertEqual(main(["init", directory]), 0)
            self.assertEqual(main(["doctor", directory]), 0)

    def test_init_does_not_overwrite_user_changes_without_force(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            self.assertEqual(main(["init", directory]), 0)
            (root / "CLAUDE.md").write_text("user content", encoding="utf-8")
            self.assertEqual(main(["init", directory]), 2)
            self.assertEqual((root / "CLAUDE.md").read_text(encoding="utf-8"), "user content")
            self.assertEqual(main(["init", directory, "--force"]), 0)
            self.assertIn(
                "Token-efficient project work",
                (root / "CLAUDE.md").read_text(encoding="utf-8"),
            )

    def test_doctor_fails_when_generated_file_is_missing(self):
        with tempfile.TemporaryDirectory() as directory:
            self.assertEqual(main(["init", directory]), 0)
            (Path(directory) / "CLAUDE.md").unlink()
            self.assertEqual(main(["doctor", directory]), 1)

    def test_manifest_rejects_unknown_targets(self):
        with tempfile.TemporaryDirectory() as directory:
            manifest = Path(directory) / "harness.toml"
            manifest.write_text(
                'schema_version = 1\nprofile = "balanced"\ntargets = ["unknown"]\n'
                "cache_safe = true\ninstruction_line_limit = 50\n",
                encoding="utf-8",
            )
            with self.assertRaises(ConfigError):
                HarnessConfig.load(manifest)

    def test_doctor_checks_antigravity_frontmatter(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            self.assertEqual(main(["init", directory]), 0)
            rule = root / ".agents/rules/token-minimization.md"
            rule.write_text("missing frontmatter", encoding="utf-8")
            self.assertEqual(main(["doctor", directory]), 1)

    def test_cursor_review_rule_is_opt_in(self):
        with tempfile.TemporaryDirectory() as directory:
            self.assertEqual(main(["init", directory]), 0)
            rule = (Path(directory) / ".cursor/rules/token-minimization-review.mdc")
            self.assertIn("alwaysApply: false", rule.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
