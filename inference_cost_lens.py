"""Estimate inference spending from usage logs and user-supplied rates."""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation, localcontext
import json
from pathlib import Path
import sys
from typing import Iterable

MILLION = Decimal(1000000)


class ValidationError(ValueError):
    """Invalid or incomplete input."""


def strict_load(line: str):
    def pairs(items):
        result = {}
        for key, value in items:
            if key in result:
                raise ValidationError(f"duplicate key: {key}")
            result[key] = value
        return result

    def reject_constant(value):
        raise ValidationError(f"invalid JSON number: {value}")

    return json.loads(line, object_pairs_hook=pairs, parse_float=Decimal,
                      parse_constant=reject_constant)


def _object(value, label, required, optional=()):
    if not isinstance(value, dict):
        raise ValidationError(f"{label} must be an object")
    missing = set(required) - value.keys()
    unknown = value.keys() - set(required) - set(optional)
    if missing:
        raise ValidationError(f"{label} missing: {', '.join(sorted(missing))}")
    if unknown:
        raise ValidationError(f"{label} unknown: {', '.join(sorted(unknown))}")


def _name(value, name):
    if not isinstance(value, str) or not value.strip() or value != value.strip():
        raise ValidationError(f"{name} must be a nonempty trimmed string")
    return value


def _nonnegative_int(value, label):
    if type(value) is not int or value < 0 or value > 10**15:
        raise ValidationError(f"{label} must be an integer from 0 to 10^15")
    return value


def _rate(value, label):
    if type(value) not in (int, str, Decimal):
        raise ValidationError(f"{label} must be a decimal number or decimal string")
    try:
        d = Decimal(value)
    except (InvalidOperation, ValueError):
        raise ValidationError(f"{label} invalid decimal") from None
    if not d.is_finite() or d < 0 or d > Decimal(10**12) or not -12 <= d.as_tuple().exponent <= 12:
        raise ValidationError(f"{label} must be finite, 0..10^12, up to 12 decimal places")
    return d


@dataclass(frozen=True)
class Rate:
    input: Decimal
    output: Decimal
    cached_input: Decimal
    per_call: Decimal


@dataclass(frozen=True)
class Usage:
    request_id: str
    attempt: int
    model: str
    input_tokens: int
    output_tokens: int
    cached_input_tokens: int | None
    status: str


@dataclass(frozen=True)
class Range:
    low: Decimal = Decimal(0)
    high: Decimal = Decimal(0)

    def __add__(self, other):
        return Range(self.low + other.low, self.high + other.high)

    def report(self):
        return {"low": format(self.low, "f"), "high": format(self.high, "f")}


def parse_rates(obj) -> dict[str, Rate]:
    _object(obj, "price table", ("currency", "models"))
    if obj["currency"] != "USD":
        raise ValidationError("currency must be USD; convert rates before analysis")
    if not isinstance(obj["models"], dict) or not obj["models"]:
        raise ValidationError("models must be a nonempty object")
    result = {}
    for model, values in obj["models"].items():
        _name(model, "model")
        _object(values, model, ("input", "output", "cached_input"), ("per_call",))
        rate = Rate(*(_rate(values[k], f"{model}.{k}") for k in
                      ("input", "output", "cached_input")),
                    _rate(values.get("per_call", 0), f"{model}.per_call"))
        if rate.cached_input > rate.input:
            raise ValidationError(f"{model}: cached_input rate cannot exceed input rate")
        result[model] = rate
    return result


def parse_usage(obj) -> Usage:
    _object(obj, "usage row",
            ("request_id", "attempt", "model", "input_tokens", "output_tokens", "status"),
            ("cached_input_tokens",))
    request_id = _name(obj["request_id"], "request_id")
    attempt = _nonnegative_int(obj["attempt"], "attempt")
    model = _name(obj["model"], "model")
    i = _nonnegative_int(obj["input_tokens"], "input_tokens")
    o = _nonnegative_int(obj["output_tokens"], "output_tokens")
    c = obj.get("cached_input_tokens")
    if c is not None:
        c = _nonnegative_int(c, "cached_input_tokens")
        if c > i:
            raise ValidationError("cached_input_tokens cannot exceed input_tokens")
    if obj["status"] not in ("success", "error", "unknown"):
        raise ValidationError("status must be success, error, or unknown")
    return Usage(request_id, attempt, model, i, o, c, obj["status"])


def load_rates(path: Path):
    return parse_rates(strict_load(path.read_text(encoding="utf-8")))


def load_usage(path: Path):
    result = []
    with path.open(encoding="utf-8") as stream:
        for n, line in enumerate(stream, 1):
            if not line.strip():
                continue
            try:
                result.append(parse_usage(strict_load(line)))
            except (ValueError, TypeError) as exc:
                raise ValidationError(f"{path}:{n}: {exc}") from exc
    if not result:
        raise ValidationError("usage log is empty")
    return result


def validate_attempts(rows: Iterable[Usage]):
    seen = set()
    groups = defaultdict(list)
    for row in rows:
        key = (row.request_id, row.attempt)
        if key in seen:
            raise ValidationError(f"duplicate request attempt: {key!r}")
        seen.add(key)
        groups[row.request_id].append(row)
    for request, group in groups.items():
        ordered = sorted(group, key=lambda r: r.attempt)
        if [r.attempt for r in ordered] != list(range(len(group))):
            raise ValidationError(f"{request}: attempts must be contiguous from zero")
        if any(r.status == "success" for r in ordered[:-1]):
            raise ValidationError(f"{request}: retry after recorded success")
    return groups


def attempt_cost(row: Usage, price: Rate) -> tuple[Range, Range]:
    """Return (cost, cache savings) with a conservative cache-uncertainty interval."""
    with localcontext() as ctx:
        ctx.prec = 60
        undiscounted = (row.input_tokens * price.input +
                        row.output_tokens * price.output) / MILLION + price.per_call
        savings_per_token = (price.input - price.cached_input) / MILLION
        if row.cached_input_tokens is None:
            savings = Range(Decimal(0), row.input_tokens * savings_per_token)
        else:
            amount = row.cached_input_tokens * savings_per_token
            savings = Range(amount, amount)
        return Range(undiscounted - savings.high, undiscounted - savings.low), savings


def _bucket():
    return {"attempts": 0, "input_tokens": 0, "output_tokens": 0,
            "unknown_cache_attempts": 0, "cost": Range(),
            "retry_cost": Range(), "error_cost": Range(), "cache_savings": Range()}


def _record(bucket, row, cost, savings):
    bucket["attempts"] += 1
    bucket["input_tokens"] += row.input_tokens
    bucket["output_tokens"] += row.output_tokens
    bucket["unknown_cache_attempts"] += row.cached_input_tokens is None
    bucket["cost"] += cost
    bucket["cache_savings"] += savings
    if row.attempt > 0:
        bucket["retry_cost"] += cost
    if row.status == "error":
        bucket["error_cost"] += cost


def _serialize(bucket):
    return {k: v.report() if isinstance(v, Range) else v for k, v in bucket.items()}


def analyze(rows: Iterable[Usage], rates: dict[str, Rate]):
    rows = list(rows)
    if not rows:
        raise ValidationError("usage log is empty")
    groups = validate_attempts(rows)
    missing = sorted({row.model for row in rows} - rates.keys())
    if missing:
        raise ValidationError("missing model rates: " + ", ".join(missing))
    total = _bucket()
    by_model = defaultdict(_bucket)
    status_counts = Counter()
    with localcontext() as ctx:
        ctx.prec = 60
        for row in rows:
            cost, savings = attempt_cost(row, rates[row.model])
            _record(total, row, cost, savings)
            _record(by_model[row.model], row, cost, savings)
            status_counts[row.status] += 1
    terminal = Counter(max(g, key=lambda r: r.attempt).status for g in groups.values())
    return {"currency": "USD", "requests": len(groups),
            "retry_attempts": len(rows) - len(groups),
            "attempt_status": {k: status_counts[k] for k in ("success", "error", "unknown")},
            "terminal_status": {k: terminal[k] for k in ("success", "error", "unknown")},
            "total": _serialize(total),
            "by_model": {k: _serialize(v) for k, v in sorted(by_model.items())}}


def compare(rows: Iterable[Usage], baseline: dict[str, Rate],
            alternative: dict[str, Rate]):
    """Price-only counterfactual; both scenarios use the same token counts."""
    rows = list(rows)
    before = analyze(rows, baseline)
    after = analyze(rows, alternative)
    with localcontext() as ctx:
        ctx.prec = 60
        delta = Range()
        for row in rows:
            old, new = baseline[row.model], alternative[row.model]
            # Unknown cache count is the same in both scenarios. The extrema
            # of the linear savings difference occur at cache=0 or cache=input.
            counts = ([0, row.input_tokens] if row.cached_input_tokens is None
                      else [row.cached_input_tokens])
            differences = []
            for c in counts:
                same_row = Usage(row.request_id, row.attempt, row.model,
                                 row.input_tokens, row.output_tokens, c, row.status)
                differences.append(attempt_cost(same_row, new)[0].low -
                                   attempt_cost(same_row, old)[0].low)
            delta += Range(min(differences), max(differences))
    return {"baseline": before, "scenario": after,
            "scenario_minus_baseline_usd": delta.report(),
            "scope": "Same usage and cached token counts; prices only"}


def _reference_amount(value):
    if type(value) not in (int, str, Decimal):
        raise ValidationError("reference usd must be a decimal number or decimal string")
    try:
        amount = Decimal(value)
    except (InvalidOperation, ValueError):
        raise ValidationError("reference usd invalid decimal") from None
    if not amount.is_finite() or amount < 0 or amount > Decimal(10**24) or not -18 <= amount.as_tuple().exponent <= 24:
        raise ValidationError("reference usd must be finite, 0..10^24, up to 18 decimal places")
    return amount


def attempt_details(rows, rates):
    """Ordered, audit-friendly per-attempt ledger without prompts or responses."""
    rows = list(rows)
    analyze(rows, rates)  # validate all rows/rates before producing partial output
    result = []
    for row in sorted(rows, key=lambda r: (r.request_id, r.attempt)):
        cost, savings = attempt_cost(row, rates[row.model])
        result.append({"request_id": row.request_id, "attempt": row.attempt,
                       "model": row.model, "status": row.status,
                       "input_tokens": row.input_tokens, "output_tokens": row.output_tokens,
                       "cached_input_tokens": row.cached_input_tokens,
                       "cost_usd": cost.report(), "cache_savings_usd": savings.report()})
    return result


def reconcile(rows, rates, reference):
    """Reconcile every attempt against an independently supplied USD amount.

    This is strict interval comparison, not provider invoice authentication.
    A reference explicitly labeled hypothetical is never called a bill.
    """
    _object(reference, "reference", ("currency", "kind", "attempts"))
    if reference["currency"] != "USD" or reference["kind"] not in ("billed_charge", "independent_estimate"):
        raise ValidationError("reference must specify USD and kind billed_charge or independent_estimate")
    if not isinstance(reference["attempts"], list):
        raise ValidationError("reference attempts must be an array")
    refs = {}
    for item in reference["attempts"]:
        _object(item, "reference attempt", ("request_id", "attempt", "usd"))
        key = (_name(item["request_id"], "request_id"), _nonnegative_int(item["attempt"], "attempt"))
        if key in refs:
            raise ValidationError(f"duplicate reference attempt: {key!r}")
        refs[key] = _reference_amount(item["usd"])
    details = attempt_details(rows, rates)
    keys = {(item["request_id"], item["attempt"]) for item in details}
    findings = []
    with localcontext() as ctx:
        ctx.prec = 60
        for item in details:
            key = (item["request_id"], item["attempt"])
            if key not in refs:
                item["reference_status"] = "missing"
                findings.append({"request_id": key[0], "attempt": key[1], "code": "MISSING_REFERENCE"})
                continue
            amount = refs[key]
            low = Decimal(item["cost_usd"]["low"])
            high = Decimal(item["cost_usd"]["high"])
            item["reference_usd"] = format(amount, "f")
            item["reference_minus_estimate_usd"] = Range(amount-high, amount-low).report()
            if amount < low or amount > high:
                item["reference_status"] = "outside_interval"
                findings.append({"request_id": key[0], "attempt": key[1], "code": "OUTSIDE_INTERVAL"})
            else:
                item["reference_status"] = "exact" if low == high else "within_interval"
        for key in sorted(refs.keys() - keys):
            findings.append({"request_id": key[0], "attempt": key[1], "code": "EXTRA_REFERENCE"})
        total = sum(refs.values(), Decimal(0))
    return {"reference_kind": reference["kind"], "currency": "USD",
            "reference_rows": len(refs), "usage_rows": len(details),
            "matched_rows": len(keys & refs.keys()), "reference_total_usd": format(total, "f"),
            "status": "MISMATCH" if findings else "CONSISTENT",
            "findings": findings, "attempts": details,
            "limitation": "Compares exact supplied amounts to estimated intervals; does not authenticate bills or infer unlogged attempts. Within an interval is not an exact match."}


def check_budget(result, budget_usd, model_limits=None):
    """Classify spending against limits, preserving unknown-cache uncertainty."""
    analysis = result.get("scenario", result)
    checks = []

    def add(scope, model, bucket, raw_limit):
        limit = _rate(raw_limit, "budget for " + (model if model is not None else "total"))
        low = Decimal(bucket["cost"]["low"])
        high = Decimal(bucket["cost"]["high"])
        if high <= limit:
            status = "within_budget"
        elif low > limit:
            status = "exceeded"
        else:
            status = "uncertain"
        with localcontext() as ctx:
            ctx.prec = 60
            remaining = Range(limit - high, limit - low).report()
        checks.append({"scope": scope, "model": model,
                       "limit_usd": format(limit, "f"),
                       "cost_usd": bucket["cost"],
                       "remaining_usd": remaining, "status": status})

    if budget_usd is not None:
        add("total", None, analysis["total"], budget_usd)
    for model in sorted(model_limits or {}):
        _name(model, "budget model")
        bucket = analysis["by_model"].get(model, _serialize(_bucket()))
        add("model", model, bucket, model_limits[model])
    return {"passed": all(c["status"] == "within_budget" for c in checks),
            "priced_as": "scenario" if "scenario" in result else "baseline",
            "checks": checks}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("usage", type=Path, help="JSONL usage log")
    parser.add_argument("prices", type=Path, help="JSON price table (USD)")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--scenario", type=Path, help="Optional alternative price table")
    mode.add_argument("--reconcile", type=Path, help="Per-attempt independent reference amounts (USD)")
    parser.add_argument("--details", action="store_true", help="Include baseline per-attempt ledger")
    parser.add_argument("--budget-usd", help="Fail with exit 1 unless the upper estimated cost is within this USD budget")
    parser.add_argument("--model-budgets", type=Path, help="JSON object mapping model names to USD budget limits")
    args = parser.parse_args(argv)
    try:
        rows = load_usage(args.usage)
        rates = load_rates(args.prices)
        result = (compare(rows, rates, load_rates(args.scenario))
                  if args.scenario else analyze(rows, rates))
        if args.details:
            result["attempt_details"] = attempt_details(rows, rates)
        if args.reconcile:
            result["reconciliation"] = reconcile(rows, rates, strict_load(args.reconcile.read_text(encoding="utf-8")))
        if args.budget_usd is not None or args.model_budgets is not None:
            limits = None
            if args.model_budgets is not None:
                limits = strict_load(args.model_budgets.read_text(encoding="utf-8"))
                if not isinstance(limits, dict) or not limits:
                    raise ValidationError("model budgets must be a nonempty JSON object")
                unknown = sorted(set(limits) - rates.keys() -
                                 {row.model for row in rows})
                if unknown:
                    raise ValidationError("unknown budget model: " + ", ".join(unknown))
            result["budget"] = check_budget(result, args.budget_usd, limits)
        print(json.dumps(result, indent=2))
        if "budget" in result and not result["budget"]["passed"]:
            return 1
        if args.reconcile and result["reconciliation"]["findings"]:
            return 1
    except (OSError, ValueError, TypeError, UnicodeError) as exc:
        print(f"inference-cost-lens: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
