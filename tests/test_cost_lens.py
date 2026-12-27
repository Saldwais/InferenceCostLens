import contextlib
from decimal import Decimal, localcontext
import io
import json
from pathlib import Path
import unittest

from inference_cost_lens import (ValidationError, Rate, Usage, Range, _rate,
                                 analyze, attempt_cost, compare, load_usage,
                                 load_rates, main, parse_rates, parse_usage, strict_load)


BASE = Path(__file__).resolve().parents[1]
EXAMPLES = BASE / "examples"
RATE = Rate(Decimal(2), Decimal(6), Decimal("0.5"), Decimal("0.0001"))


def row(**kw):
    data = dict(request_id="r", attempt=0, model="small", input_tokens=1000,
                output_tokens=200, cached_input_tokens=500, status="success")
    data.update(kw)
    return Usage(**data)


class CostTests(unittest.TestCase):
    def test_exact_cost(self):
        cost, savings = attempt_cost(row(), RATE)
        self.assertEqual(cost, Range(Decimal("0.00255"), Decimal("0.00255")))
        self.assertEqual(savings.low, Decimal("0.00075"))

    def test_unknown_cache_cost_bounds(self):
        cost, savings = attempt_cost(row(cached_input_tokens=None), RATE)
        self.assertEqual(cost.low, Decimal("0.0018"))
        self.assertEqual(cost.high, Decimal("0.0033"))
        self.assertEqual(savings.high, Decimal("0.0015"))

    def test_zero_cache(self):
        cost, savings = attempt_cost(row(cached_input_tokens=0), RATE)
        self.assertEqual(cost.low, Decimal("0.0033"))
        self.assertEqual(savings, Range())

    def test_all_cache(self):
        cost, savings = attempt_cost(row(cached_input_tokens=1000), RATE)
        self.assertEqual(cost.low, Decimal("0.0018"))
        self.assertEqual(savings.low, Decimal("0.0015"))

    def test_zero_tokens_still_charges_fee(self):
        self.assertEqual(attempt_cost(row(input_tokens=0, output_tokens=0, cached_input_tokens=0), RATE)[0].low,
                         Decimal("0.0001"))

    def test_large_precision(self):
        with localcontext() as ctx:
            ctx.prec = 5
            cost, _ = attempt_cost(row(input_tokens=10**15, output_tokens=0, cached_input_tokens=1),
                                    Rate(Decimal("100000000000.123456789012"), Decimal(0), Decimal(0), Decimal(0)))
        self.assertEqual(cost.low, Decimal("100000000000123356789.011999876543210988"))


class ReportTests(unittest.TestCase):
    def test_retry_success_and_error_costs(self):
        report = analyze([row(status="error"), row(attempt=1)], {"small": RATE})
        self.assertEqual(report["requests"], 1)
        self.assertEqual(report["retry_attempts"], 1)
        self.assertEqual(Decimal(report["total"]["cost"]["low"]), Decimal("0.00510"))
        self.assertEqual(Decimal(report["total"]["retry_cost"]["low"]), Decimal("0.00255"))
        self.assertEqual(Decimal(report["total"]["error_cost"]["low"]), Decimal("0.00255"))
        self.assertEqual(report["terminal_status"]["success"], 1)

    def test_model_groups(self):
        report = analyze([row(), row(request_id="b", model="other")],
                         {"small": RATE, "other": RATE})
        self.assertEqual(report["by_model"]["other"]["attempts"], 1)
        self.assertEqual(report["by_model"]["small"]["input_tokens"], 1000)

    def test_unknown_status(self):
        report = analyze([row(status="unknown")], {"small": RATE})
        self.assertEqual(report["terminal_status"]["unknown"], 1)

    def test_duplicate_attempt_rejected(self):
        with self.assertRaisesRegex(ValidationError, "duplicate request"):
            analyze([row(), row()], {"small": RATE})

    def test_gap_in_attempts_rejected(self):
        with self.assertRaisesRegex(ValidationError, "contiguous"):
            analyze([row(attempt=1)], {"small": RATE})

    def test_retry_after_success_rejected(self):
        with self.assertRaisesRegex(ValidationError, "retry after"):
            analyze([row(), row(attempt=1)], {"small": RATE})

    def test_out_of_order_rows(self):
        report = analyze([row(attempt=1), row(status="error")], {"small": RATE})
        self.assertEqual(report["retry_attempts"], 1)

    def test_unknown_model_rejected(self):
        with self.assertRaisesRegex(ValidationError, "missing model"):
            analyze([row()], {})

    def test_empty_rows_rejected(self):
        with self.assertRaises(ValidationError):
            analyze([], {"small": RATE})

    def test_identical_scenario_has_zero_delta(self):
        rates = {"small": RATE}
        result = compare([row(cached_input_tokens=None)], rates, rates)
        self.assertEqual(Decimal(result["scenario_minus_baseline_usd"]["low"]), 0)
        self.assertEqual(Decimal(result["scenario_minus_baseline_usd"]["high"]), 0)

    def test_scenario_unknown_cache_correlated_bounds(self):
        alternative = Rate(Decimal(3), Decimal(6), Decimal("0.25"), Decimal("0.0001"))
        result = compare([row(cached_input_tokens=None)], {"small": RATE}, {"small": alternative})
        self.assertEqual(Decimal(result["scenario_minus_baseline_usd"]["low"]), Decimal("-0.00025"))
        self.assertEqual(Decimal(result["scenario_minus_baseline_usd"]["high"]), Decimal("0.001"))

    def test_synthetic_fixture_report(self):
        result = compare(load_usage(EXAMPLES / "usage.jsonl"),
                         load_rates(EXAMPLES / "prices.json"), load_rates(EXAMPLES / "scenario.json"))
        self.assertEqual(result["baseline"]["requests"], 2)
        self.assertEqual(result["baseline"]["retry_attempts"], 1)
        self.assertEqual(Decimal(result["baseline"]["total"]["cost"]["low"]), Decimal("0.0162"))
        self.assertEqual(Decimal(result["baseline"]["total"]["cost"]["high"]), Decimal("0.0225"))
        self.assertLess(Decimal(result["scenario_minus_baseline_usd"]["high"]), 0)


class ParserTests(unittest.TestCase):
    def test_valid_usage(self):
        self.assertEqual(parse_usage(row().__dict__), row())

    def test_missing_cache_is_unknown(self):
        data = row().__dict__.copy()
        del data["cached_input_tokens"]
        self.assertIsNone(parse_usage(data).cached_input_tokens)

    def test_cache_gt_input_rejected(self):
        with self.assertRaises(ValidationError):
            parse_usage(row(cached_input_tokens=1001).__dict__)

    def test_boolean_tokens_rejected(self):
        with self.assertRaises(ValidationError):
            parse_usage(row(input_tokens=True).__dict__)

    def test_negative_tokens_rejected(self):
        with self.assertRaises(ValidationError):
            parse_usage(row(output_tokens=-1).__dict__)

    def test_fractional_tokens_rejected(self):
        with self.assertRaises(ValidationError):
            parse_usage(row(input_tokens=1.5).__dict__)

    def test_unexpected_usage_field_rejected(self):
        with self.assertRaises(ValidationError):
            parse_usage({**row().__dict__, "prompt": "private"})

    def test_invalid_status_rejected(self):
        with self.assertRaises(ValidationError):
            parse_usage(row(status="done").__dict__)

    def test_blank_model_rejected(self):
        with self.assertRaises(ValidationError):
            parse_usage(row(model=" ").__dict__)

    def test_negative_attempt_rejected(self):
        with self.assertRaises(ValidationError):
            parse_usage(row(attempt=-1).__dict__)

    def test_extreme_token_count_rejected(self):
        with self.assertRaises(ValidationError):
            parse_usage(row(input_tokens=10**16).__dict__)

    def test_duplicate_json_keys_rejected(self):
        with self.assertRaises(ValidationError):
            strict_load('{"k":1,"k":2}')

    def test_json_nan_rejected(self):
        with self.assertRaises(ValidationError):
            strict_load('{"r":NaN}')

    def test_json_decimal_preserved(self):
        self.assertEqual(strict_load('{"r":0.1}')["r"], Decimal("0.1"))

    def test_invalid_rates(self):
        for invalid in ("NaN", "-1", "Infinity", "0.0000000000001", True, 10**13, "invalid"):
            with self.subTest(invalid=invalid), self.assertRaises(ValidationError):
                _rate(invalid, "invalid")

    def test_missing_cached_rate(self):
        with self.assertRaises(ValidationError):
            parse_rates({"currency":"USD", "models":{"a":{"input":"1","output":"1"}}})

    def test_rate_cache_discount_constraint(self):
        with self.assertRaisesRegex(ValidationError, "cannot exceed"):
            parse_rates({"currency":"USD", "models":{"a":{"input":"1","output":"1","cached_input":"2"}}})

    def test_currency_rejected(self):
        with self.assertRaises(ValidationError):
            parse_rates({"currency":"EUR", "models":{"a":{"input":"1","output":"1","cached_input":"0"}}})

    def test_per_call_defaults_zero(self):
        result = parse_rates({"currency":"USD", "models":{"a":{"input":"1","output":"1","cached_input":"0"}}})
        self.assertEqual(result["a"].per_call, Decimal(0))

    def test_model_table_empty(self):
        with self.assertRaises(ValidationError):
            parse_rates({"currency":"USD", "models":{}})

    def test_rate_is_decimal_string_or_number(self):
        result = parse_rates(strict_load('{"currency":"USD","models":{"a":{"input":2.01,"output":3,"cached_input":"0.125"}}}'))
        self.assertEqual(result["a"].input, Decimal("2.01"))

    def test_cli_json_success(self):
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            result = main([str(EXAMPLES/"usage.jsonl"), str(EXAMPLES/"prices.json")])
        self.assertEqual(result, 0)
        self.assertEqual(json.loads(output.getvalue())["requests"], 2)

    def test_cli_invalid_file_error(self):
        output = io.StringIO()
        with contextlib.redirect_stderr(output):
            result = main([str(EXAMPLES/"does-not-exist.jsonl"), str(EXAMPLES/"prices.json")])
        self.assertEqual(result, 2)
        self.assertIn("inference-cost-lens", output.getvalue())


if __name__ == "__main__":
    unittest.main()
