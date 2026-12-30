import json
import tempfile
import unittest
from pathlib import Path

from token_harness.cli import main
from token_harness.compressor import compress_payload
from token_harness.filters import filter_text
from token_harness.indexer import build_index, lookup_symbol


class PhaseTests(unittest.TestCase):
    def test_filter_text_condenses_passing_tests_and_keeps_failures(self):
        lines = [f"test_ok_{i} ... ok" for i in range(60)]
        lines.append("FAIL: test_broken")
        lines.append("AssertionError: boom")
        res = filter_text("\n".join(lines))
        self.assertLess(res.filtered_tokens, res.raw_tokens)
        self.assertIn("AssertionError: boom", res.filtered_text)
        self.assertIn("FAIL: test_broken", res.filtered_text)

    def test_filter_preserves_multiline_traceback_and_silent_failure_context(self):
        noise_before = [f"step_{i}: compiling module_{i}" for i in range(60)]
        failure_block = [
            '  File "app.py", line 42, in compute',
            "    return total / count",
            "ZeroDivisionError: division by zero",
            "Expected: 42",
            "Actual: 0",
        ]
        noise_after = [f"cleanup_{i}: done" for i in range(60)]
        res = filter_text("\n".join(noise_before + failure_block + noise_after), max_lines=30)
        self.assertLess(res.filtered_tokens, res.raw_tokens)
        for expected in failure_block:
            self.assertIn(expected, res.filtered_text)

    def test_compress_payload_summarizes_large_json(self):
        data = {"items": [{"id": i, "msg": "hello " * 30} for i in range(25)]}
        res = compress_payload(json.dumps(data), cache_safe=True)
        self.assertTrue(res.cache_safe)
        self.assertLess(res.compressed_tokens, res.raw_tokens)
        self.assertIn("more item(s)", res.compressed_text)

    def test_ast_indexer_and_lookup_slice(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "sample.py").write_text(
                "class Demo:\n"
                "    def greet(self, name):\n"
                "        return f'hi {name}'\n\n"
                "def helper(x):\n"
                "    return x * 2\n",
                encoding="utf-8",
            )
            entries = build_index(root)
            qualnames = {e.qualname for e in entries}
            self.assertIn("Demo", qualnames)
            self.assertIn("Demo.greet", qualnames)
            self.assertIn("helper", qualnames)

            hits = lookup_symbol(root, "Demo.greet", include_source=True)
            self.assertEqual(len(hits), 1)
            self.assertIn("return f'hi {name}'", hits[0]["source"])
            self.assertNotIn("def helper", hits[0]["source"])

    def test_cli_bench_writes_reports_and_lazy_skills(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            self.assertEqual(main(["init", directory]), 0)
            self.assertTrue((root / ".agents/skills/caveman/SKILL.md").is_file())
            self.assertTrue((root / ".claude/skills/caveman/SKILL.md").is_file())
            self.assertTrue((root / ".cursor/rules/caveman.mdc").is_file())

            out_dir = root / "benchmarks"
            self.assertEqual(
                main(["bench", directory, "--trials", "3", "--output-dir", str(out_dir)]),
                0,
            )
            report_json = out_dir / "report.json"
            report_md = out_dir / "report.md"
            self.assertTrue(report_json.is_file())
            self.assertTrue(report_md.is_file())
            parsed = json.loads(report_json.read_text(encoding="utf-8"))
            self.assertGreater(parsed["summary"]["overall_token_reduction_pct"], 0.0)
            self.assertEqual(parsed["summary"]["overall_pass_rate_pct"], 100.0)


if __name__ == "__main__":
    unittest.main()
