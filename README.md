# InferenceCostLens

[![InferenceCostLens project showcase and documented evidence](docs/marketing/project-evidence.jpg)](https://github.com/Saldwais/InferenceCostLens/blob/main/validation/new-case-study/sqlite-runtime-audit.md)

**[Explore the documented evidence](https://github.com/Saldwais/InferenceCostLens/blob/main/validation/new-case-study/sqlite-runtime-audit.md)** · [View original project artwork](docs/marketing/project-cover.jpg)

An offline, zero-runtime-dependency analyzer for inference usage costs, retries, and cache uncertainty. Created by Saleh Aldwais.

Teams operating AI models may record token counts without understanding the financial impact of retries, cache accounting, failed attempts, or hypothetical price changes. InferenceCostLens puts these quantities in one reproducible JSON report. It uses user-supplied prices, not undocumented live pricing.

## Quick start

Python 3.10+; no API keys, network access, or runtime packages needed.

```bash
git clone https://github.com/Saldwais/InferenceCostLens.git
cd InferenceCostLens
python -m inference_cost_lens examples/usage.jsonl examples/prices.json
python -m inference_cost_lens examples/usage.jsonl examples/prices.json --scenario examples/scenario.json
python -m unittest discover -s tests -v
```

Optional local package installation: `python -m pip install .`, then use `inference-cost-lens` instead of `python -m inference_cost_lens`.

## Inputs

A JSONL usage log, one billed attempt per line; omit private prompts, responses, keys, or personal information. Fields:

| Field | Meaning |
| --- | --- |
| request_id | Stable logical request ID |
| attempt | Zero-based attempt; contiguous within each request |
| model | Exact key in price table (can change on retry) |
| input_tokens | Total input tokens, including cached input |
| output_tokens | Output tokens |
| cached_input_tokens | Cached subset of input, or null/missing when unknown |
| status | `success`, `error`, or `unknown` |

```json
{"request_id":"demo","attempt":0,"model":"synthetic-small","input_tokens":1200,"output_tokens":400,"cached_input_tokens":1000,"status":"success"}
```

A JSON price table specifies USD per **million tokens** and optional USD per billed attempt. All rates must be provided explicitly, finite, nonnegative, and the cached input rate must not exceed ordinary input. Decimal strings are recommended. All example models and prices are **synthetic, not provider quotes**.

```json
{
  "currency": "USD",
  "models": {
    "synthetic-small": {
      "input": "2", "output": "6", "cached_input": "0.50",
      "per_call": "0.0001"
    }
  }
}
```

## Method

```text
cost = ((input_tokens - cached_input_tokens) * input_rate
        + cached_input_tokens * cached_input_rate
        + output_tokens * output_rate) / 1,000,000
        + per_call
```

With unknown cached token counts, the report uses the exact interval for this price model assuming anywhere from zero to all input tokens were cached. Estimates are computed using decimal arithmetic and returned as decimal strings, not binary floats. Duplicate attempt IDs, gaps, retries after success, missing rate entries, invalid data and extra fields fail closed rather than silently undercount. Lines may arrive out of order. Each request is counted once; the retry subtotal covers attempts with index > 0; error subtotal covers all error attempts. These categories overlap and must **not** be added to total cost.

Each scenario holds logged usage, model selection and cached counts fixed; only price rates change. The delta is calculated using the same unknown cache count in both scenarios, so an identical price table yields exactly zero difference. Negative delta is savings, positive is additional spending.

## Per-attempt reconciliation (optional)

The estimate can now be reconciled with one independently supplied amount per attempt, rather than only comparing totals (which can hide compensating errors). Run:

```sh
python -m inference_cost_lens examples/usage.jsonl examples/prices.json --details
python -m inference_cost_lens usage.jsonl prices.json --reconcile reference.json
```

`--details` adds a sorted per-attempt ledger, without prompts or responses. `--reconcile` uses this JSON shape:

```json
{"currency":"USD","kind":"independent_estimate","attempts":[{"request_id":"demo","attempt":0,"usd":"0.000250"}]}
```

Choose `independent_estimate` for separately calculated estimates, or `billed_charge` only for supplied billed charges. The label is a user claim, not authenticated by the application. The exact decimal comparison (up to 18 decimal places) marks an amount `exact`, `within_interval`, or `outside_interval`. Missing and extra reference rows are findings; duplicate reference keys are invalid input. An in-range amount does not prove exact cache usage, and no rounding tolerance is silently applied. A reference should identify per-attempt charges in the same units and same fee scope as the price model; taxes, subscriptions, credits or invoice rounding can cause expected discrepancies. Exit 0 means consistent, 1 means mismatch, and 2 means malformed input. `--reconcile` cannot be combined with `--scenario`, avoiding ambiguous price comparisons. Ordinary CLI results are otherwise unchanged.

The [live local-model validation](validation/local-model-reconciliation.md) tests actual per-request usage, failed response validation and retries, using separately calculated hypothetical rates (not a bill).

## Reproducible synthetic example

The supplied three-attempt fixture represents two requests and one retry. The baseline report estimates total cost between **$0.0162 and $0.0225**, depending on the unknown cached input count. The hypothetical alternative reduces this estimated cost; its price-only delta is bounded by the joint cache uncertainty. Run the example above to inspect per-model breakdown and the scenario difference. These figures describe only the synthetic fixture.

## Limits

- Input logs must cover all billed attempts; unlogged failed calls or missing usage cannot be recovered.
- Costs are estimates; not invoices. Provide the actual applicable rates and adapt provider-specific usage fields before analysis.
- No flat subscription pricing, tier thresholds, cache-write tokens, audio/image token rates, discounts, taxes, credits, latency modeling, or throughput benchmarks.
- A price-only counterfactual does not establish equivalent model quality, feasibility, speed, or lower real-world costs.
- The program loads records in memory; use a bounded batch for very large logs.

## Development

Tests cover exact decimal math, cache boundaries, attempt tracking, per-model totals, missing rates, input validation, correlated scenario bounds, a synthetic example and CLI error handling. The CI matrix runs tests and both CLI examples on Python 3.10–3.13. No provider calls occur. Contributions should include reproducible tests and distinguish synthetic examples from observed invoices.

MIT License.

## Budget checks for CI

```sh
python -m inference_cost_lens examples/usage.jsonl examples/prices.json --budget-usd 0.03
```

The command exits with 1 if the upper estimated cost exceeds the budget. It distinguishes `exceeded` (even the lower estimate is too high) from `uncertain` (only some cache assumptions fit). `--model-budgets limits.json` accepts an object such as `{"synthetic-large": "0.02"}`. With `--scenario`, the budget applies to the alternative prices. Spending exactly equal to the limit passes. This checks recorded usage; it does not stop live API requests.

## Latest verification

On December 30, 2026, `python3 -m unittest discover -s tests -v`: **59/59 tests passed**. See [verification results](validation/2026-12-30-development.md). Budgets use supplied prices and recorded usage. No model provider was called.
