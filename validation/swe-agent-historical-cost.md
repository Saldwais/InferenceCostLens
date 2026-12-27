# External-data validation: historical SWE-agent inference usage

Executed December 27, 2026 UTC, with the read-only public source snapshot [InferenceCostLens 838f4cf](https://github.com/Saldwais/InferenceCostLens/commit/838f4cf46fa51f5eb3ee9a2c1c94598c43bda67f). This is an actual external-record replay, not a live API run, a current tariff, or a paid invoice.

## Data and method

[SWE-bench/experiments submission metadata](https://github.com/SWE-bench/experiments/blob/40f164d5b8f1d249bf95a6df8b74b577fd8e519d/evaluation/verified/20240402_sweagent_gpt4/metadata.yaml) identifies model `gpt-4-1106-preview`, with trajectories archived at `s3://swe-bench-submissions/verified/20240402_sweagent_gpt4/trajs`. We selected the first six Astropy trajectories by lexicographically listed issue number (all unresolved in the official results) and all six resolved Astropy instances in the [published evaluation results](https://github.com/SWE-bench/experiments/blob/40f164d5b8f1d249bf95a6df8b74b577fd8e519d/evaluation/verified/20240402_sweagent_gpt4/results/results.json). This small deliberately balanced sample is not a representative benchmark estimate.

Inputs were extracted from the real archive's per-instance aggregate `info.model_stats` fields (`tokens_sent`, `tokens_received`, `api_calls`, `instance_cost`). SHA-256 hashes pin externally hosted objects. Because only aggregate usage is available in these traces, each instance maps to one **aggregate ledger row**, with attempt 0, status unknown, caching unknown. The count of 12 rows is not the source's count of 205 model API calls. Attempt/retry/call-status and cache-savings accuracy cannot be assessed from these data, and no per-call fees are assumed.

The [OpenAI DevDay announcement of November 6, 2023](https://openai.com/index/new-models-and-developer-products-announced-at-devday/) published GPT-4 Turbo token prices equivalent to $10 input and $30 output per million tokens. We used those historic flat input/output rates; cached-input rate is deliberately set equal to input rate so unspecified historical cache counts have no effect. No rates for current providers or separate cache discount are assumed.

## Observed result

| Issue | Input tokens | Output tokens | Source model calls | Published instance estimate (USD, rounded to five decimals) | File SHA-256 |
|---:|---:|---:|---:|---:|---|
| 12907 | 400361 | 3199 | 36 | 4.09958 | `a5e793f1ae461352e2b85fcbf144fc8faecdc44a7be5c27e6ebc29a6b3237975` |
| 13033 | 135841 | 1444 | 14 | 1.40173 | `24d7a220656509f64d18658ec659120144137ab13679e3a33766828544ff4abf` |
| 13236 | 77042 | 1240 | 8 | 0.80762 | `269bc7f4c1b6e209b5ae7103b21107c95887fc2ad0d3791305d20f819665f41f` |
| 13398 | 334269 | 5311 | 24 | 3.50202 | `f6dda70239aa73409c2a3229f038f5297bac036d57728dca44e48738d003a28a` |
| 13453 | 270274 | 2667 | 21 | 2.78275 | `5f1117dc5f19cb447f947b428d7a544823eb603affa7760aea525de7228a182f` |
| 13579 | 398279 | 4366 | 32 | 4.11377 | `1baf94e96ca35ca67e6f86ae2f59bd508d7891c1b18ae5a3267003240ad8a5fe` |
| 14995 | 179657 | 2268 | 17 | 1.86461 | `2bb11a019c8dbc8499270489c9705bc532a6954427e3e0a86af741c7aed48285` |
| 7336 | 113292 | 901 | 13 | 1.15995 | `598e06214b7e5ee3c32fbcf40c9850eced96f3ae94bb69c5a7b2ec83a923a9ac` |
| 7671 | 88862 | 1096 | 10 | 0.92150 | `32d7b25f15326a95b298d7c82174a9797523976b1b345c0a3649ef1cec17ab7c` |
| 7166 | 99796 | 1278 | 11 | 1.03630 | `179cef746a148611f92e9ebf26efba61daef1eaaf3b7c64a399658c04d61f863` |
| 14309 | 83305 | 714 | 9 | 0.85447 | `2ff8e07c57fdf37aae2f79a24fa4ff4dbbcbbf1502d61bb7ad06647348f03eda` |
| 7606 | 87100 | 790 | 10 | 0.89470 | `dd90dad882dacb10daf7c8ce68eaec80f85b1c530a0d40db6c3da73f5e6d7e02` |

| Metric | Result |
|---|---:|
| Actual logged source model calls | 205 |
| Aggregate input tokens | 2,268,078 |
| Aggregate output tokens | 25,274 |
| Summed archive instance estimates | $23.43900 |
| InferenceCostLens CLI estimate low and high | $23.43900 |
| Difference | $0.00000 |

The published tool source was executed via its actual CLI entry point (exit 0). Independent Decimal arithmetic matched every one of the 12 source instance estimates exactly when rounded to five decimal places. This demonstrates correct linear cost aggregation on records from genuine model executions; the archive itself estimates costs and is not an invoice. Actual paid usage in this experiment: $0. Not a live API test.

## Reproduce

Clone the pinned source version, then run the following script in the root of a fresh checkout. It fetches only the referenced public trajectories, verifies each SHA-256 hash, and writes aggregate usage (no prompts/outputs copied into the generated ledger) plus rate data. Python 3.10+ standard library is sufficient.

```python
import hashlib, json, subprocess, sys, urllib.request
from decimal import Decimal
from pathlib import Path

samples = [
  [
    12907,
    "a5e793f1ae461352e2b85fcbf144fc8faecdc44a7be5c27e6ebc29a6b3237975"
  ],
  [
    13033,
    "24d7a220656509f64d18658ec659120144137ab13679e3a33766828544ff4abf"
  ],
  [
    13236,
    "269bc7f4c1b6e209b5ae7103b21107c95887fc2ad0d3791305d20f819665f41f"
  ],
  [
    13398,
    "f6dda70239aa73409c2a3229f038f5297bac036d57728dca44e48738d003a28a"
  ],
  [
    13453,
    "5f1117dc5f19cb447f947b428d7a544823eb603affa7760aea525de7228a182f"
  ],
  [
    13579,
    "1baf94e96ca35ca67e6f86ae2f59bd508d7891c1b18ae5a3267003240ad8a5fe"
  ],
  [
    14995,
    "2bb11a019c8dbc8499270489c9705bc532a6954427e3e0a86af741c7aed48285"
  ],
  [
    7336,
    "598e06214b7e5ee3c32fbcf40c9850eced96f3ae94bb69c5a7b2ec83a923a9ac"
  ],
  [
    7671,
    "32d7b25f15326a95b298d7c82174a9797523976b1b345c0a3649ef1cec17ab7c"
  ],
  [
    7166,
    "179cef746a148611f92e9ebf26efba61daef1eaaf3b7c64a399658c04d61f863"
  ],
  [
    14309,
    "2ff8e07c57fdf37aae2f79a24fa4ff4dbbcbbf1502d61bb7ad06647348f03eda"
  ],
  [
    7606,
    "dd90dad882dacb10daf7c8ce68eaec80f85b1c530a0d40db6c3da73f5e6d7e02"
  ]
]
base = "https://swe-bench-submissions.s3.amazonaws.com/verified/20240402_sweagent_gpt4/trajs/"
rows, source_costs = [], []
calls = 0
for issue, digest in samples:
    instance = f"astropy__astropy-{issue}"
    raw = urllib.request.urlopen(base + instance + ".traj", timeout=60).read()
    assert hashlib.sha256(raw).hexdigest() == digest
    stats = json.loads(raw)["info"]["model_stats"]
    inp, out = stats["tokens_sent"], stats["tokens_received"]
    calls += stats["api_calls"]
    estimated = (Decimal(inp)*10 + Decimal(out)*30)/1_000_000
    source = Decimal(str(stats["instance_cost"])).quantize(Decimal("0.00001"))
    assert estimated == source
    source_costs.append(source)
    rows.append({"request_id":f"aggregate-{instance}", "attempt":0,
                 "model":"gpt-4-1106-preview", "input_tokens":inp, "output_tokens":out,
                 "cached_input_tokens":None, "status":"unknown"})
prices={"currency":"USD","models":{"gpt-4-1106-preview":{"input":"10","output":"30",
        "cached_input":"10","per_call":"0"}}}
with Path("external_usage.jsonl").open("x") as f:
    f.write("\n".join(json.dumps(row) for row in rows)+"\n")
with Path("external_prices.json").open("x") as f:
    json.dump(prices, f)
report = json.loads(subprocess.check_output([sys.executable,"-m","inference_cost_lens",
    "external_usage.jsonl","external_prices.json"],text=True))
assert Decimal(report["total"]["cost"]["low"]) == sum(source_costs)
assert Decimal(report["total"]["cost"]["high"]) == sum(source_costs)
assert calls == 205
print(json.dumps(report, indent=2))
```

The raw data, private material, model messages, and source patches are not redistributed here. Do not infer the API-call count, actual billing, individual attempts or cache discounts from the aggregate rows.
