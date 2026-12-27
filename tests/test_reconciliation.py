import json
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path
from decimal import Decimal
from inference_cost_lens import Usage, Rate, reconcile, attempt_details, ValidationError, main

RATES = {"small": Rate(Decimal(2), Decimal(6), Decimal(".5"), Decimal(".0001"))}

def row(id="r", attempt=0, cached=500, status="success"):
    return Usage(id, attempt, "small", 1000, 200, cached, status)

def reference(*pairs, kind="independent_estimate"):
    return {"currency": "USD", "kind": kind, "attempts": [dict(request_id=id, attempt=a, usd=v) for id,a,v in pairs]}

class ReconcileTests(unittest.TestCase):
    def test_exact(self):
        r = reconcile([row()], RATES, reference(("r",0,".00255")))
        self.assertEqual((r["status"],r["attempts"][0]["reference_status"]), ("CONSISTENT","exact"))
    def test_exact_retry_keys_not_aggregate(self):
        r = reconcile([row(status="error"),row(attempt=1)], RATES, reference(("r",0,".00260"),("r",1,".00250")))
        self.assertEqual(len(r["findings"]), 2)
        self.assertEqual(r["status"], "MISMATCH")
    def test_unknown_inside(self):
        r = reconcile([row(cached=None)], RATES, reference(("r",0,".00255")))
        self.assertEqual(r["attempts"][0]["reference_status"],"within_interval")
    def test_unknown_bounds_inclusive(self):
        for amount in [".0018", ".0033"]:
            with self.subTest(amount=amount):
                self.assertEqual(reconcile([row(cached=None)], RATES, reference(("r",0,amount)))["status"], "CONSISTENT")
    def test_unknown_outside(self):
        r = reconcile([row(cached=None)], RATES, reference(("r",0,".003300000001")))
        self.assertEqual(r["findings"][0]["code"],"OUTSIDE_INTERVAL")
    def test_missing_extra(self):
        r = reconcile([row()],RATES,reference(("z",0,"0")))
        self.assertEqual({f["code"] for f in r["findings"]},{"MISSING_REFERENCE","EXTRA_REFERENCE"})
    def test_duplicate_reference(self):
        with self.assertRaises(ValidationError):
            reconcile([row()],RATES,reference(("r",0,"0"),("r",0,"0")))
    def test_invalid_reference_kind(self):
        with self.assertRaises(ValidationError):
            reconcile([row()],RATES,reference(("r",0,"0"),kind="verified_invoice"))
    def test_reference_amount_precision(self):
        with self.assertRaises(ValidationError):
            reconcile([row()],RATES,reference(("r",0,"NaN")))
    def test_baseline_details_sorted(self):
        r = attempt_details([row("z"),row("a",1),row("a",status="error")],RATES)
        self.assertEqual([(x["request_id"],x["attempt"]) for x in r],[("a",0),("a",1),("z",0)])
    def test_reconciliation_cli_exit_codes(self):
        with tempfile.TemporaryDirectory() as tmp:
            base=Path(tmp)
            (base/"usage").write_text(json.dumps(dict(row().__dict__))+"\n")
            (base/"rates").write_text(json.dumps({"currency":"USD","models":{"small":{"input":"2","output":"6","cached_input":".5","per_call":".0001"}}}))
            for amount,expected in [(".00255",0),(".00254",1)]:
                (base/"ref").write_text(json.dumps(reference(("r",0,amount))))
                with redirect_stdout(StringIO()): self.assertEqual(main([str(base/"usage"),str(base/"rates"),"--reconcile",str(base/"ref")]),expected)
    def test_no_partial_details_invalid_log(self):
        with self.assertRaises(ValidationError): attempt_details([row(attempt=1)],RATES)

    def test_reference_all_calculator_decimal_places(self):
        rates={"small":Rate(Decimal("0.000000000001"),Decimal(0),Decimal(0),Decimal(0))}
        tiny=Usage("r",0,"small",1,0,0,"success")
        r=reconcile([tiny],rates,reference(("r",0,"0.000000000000000001")))
        self.assertEqual(r["status"],"CONSISTENT")
    def test_reference_rejects_more_than_18_places(self):
        with self.assertRaises(ValidationError):
            reconcile([row()],RATES,reference(("r",0,"0.0000000000000000001")))
