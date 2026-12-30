import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]

class BudgetTests(unittest.TestCase):
    def run_cli(self, *args):
        p = subprocess.run([sys.executable, "-m", "inference_cost_lens",
                            "examples/usage.jsonl", "examples/prices.json", *args],
                           cwd=ROOT, capture_output=True, text=True)
        return p, json.loads(p.stdout) if p.stdout else None

    def test_distinguishes_within_uncertain_and_exceeded(self):
        for limit, code, status in [
            ("0.0225", 0, "within_budget"),
            ("0.020", 1, "uncertain"),
            ("0.0162", 1, "uncertain"),
            ("0.0161", 1, "exceeded"),
            ("0", 1, "exceeded"),
        ]:
            with self.subTest(limit=limit):
                p, out = self.run_cli("--budget-usd", limit)
                self.assertEqual(p.returncode, code, p.stderr)
                self.assertEqual(out["budget"]["checks"][0]["status"], status)
                self.assertEqual(out["budget"]["passed"], code == 0)

    def test_model_budget_can_fail_when_total_passes(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "limits.json"
            path.write_text(json.dumps({"synthetic-large": "0.005"}))
            p, out = self.run_cli("--budget-usd", "1", "--model-budgets", str(path))
            self.assertEqual(p.returncode, 1, p.stderr)
            self.assertEqual([c["status"] for c in out["budget"]["checks"]],
                             ["within_budget", "exceeded"])
            path.write_text(json.dumps({"misspelled-model": "10"}))
            p, out = self.run_cli("--model-budgets", str(path))
            self.assertEqual(p.returncode, 2)
            self.assertIsNone(out)

    def test_scenario_budget_uses_alternative_prices(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "prices.json"
            prices = json.loads((ROOT / "examples/prices.json").read_text())
            for rate in prices["models"].values():
                for key in rate:
                    rate[key] = "0"
            path.write_text(json.dumps(prices))
            p, out = self.run_cli("--scenario", str(path), "--budget-usd", "0")
            self.assertEqual(p.returncode, 0, p.stderr)
            self.assertEqual(out["budget"]["priced_as"], "scenario")

    def test_invalid_budget_is_input_error(self):
        for value in ("-1", "NaN", "Infinity", "abc"):
            with self.subTest(value=value):
                p, out = self.run_cli("--budget-usd", value)
                self.assertEqual(p.returncode, 2)
                self.assertIsNone(out)
