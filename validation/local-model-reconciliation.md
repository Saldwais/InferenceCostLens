# Actual per-call localhost token accounting and reconciliation

Executed December 27, 2026 UTC, Python 3.12.16, CPU-only [llama.cpp b6000 build 4762ad73](https://github.com/ggml-org/llama.cpp/releases/tag/b6000) and [Qwen2.5-0.5B-Instruct-GGUF](https://huggingface.co/Qwen/Qwen2.5-0.5B-Instruct-GGUF/tree/9217f5db79a29953eb74d5343926648285ec7e67), Q4_K_M SHA-256 `74a4da8c9fdbcd15bd1f6d01d621410d31c6fc00986f5eb687824e7b93d7a9db`. One CPU thread, fixed 1024 context, no GPU. Pin the actual inference artifact and engine, not an unverified model name. All requests are harmless benchmark prompts sent only to a loopback server. No actual API spending or billed invoice.

## Real results

Unlike the earlier historical aggregate test, this harness records every actual model response usage field and a measured wall-clock request duration. A host validates exact JSON integer responses and retries failed application validation once. This strict review failed on all six arithmetic/controlled-output attempts in the observed final run; one separately defined nonempty transport response succeeded. We do not count the unsuccessful model outputs as correct or rewrite status with fabricated success. The prior strict-only run was a separate execution, not added to the final count.

| Attempt | Measured input tokens | Measured output tokens | Application status | Independent hypothetical cost (USD) |
|---|---:|---:|---|---:|
| addition 0 | 42 | 15 | error | .000274 |
| addition 1 | 44 | 5 | error | .000218 |
| retry 0 | 38 | 10 | error | .000236 |
| retry 1 | 44 | 8 | error | .000236 |
| multiplication 0 | 42 | 15 | error | .000274 |
| multiplication 1 | 44 | 5 | error | .000218 |
| transport 0 | 32 | 10 | success | .000224 |
| **Total** | **286** | **68** | **7 actual calls** | **.001680** |

Actual host wall-clock durations (seconds, same sequence): 1.6266, 0.8385, 0.8046, 0.7474, 1.3445, 0.6069, 0.6687. These include local transport and generation; not a serving benchmark. Independent reference uses integer microdollars and rational arithmetic: $2 per million input tokens, $6 per million output tokens, plus $0.0001 attempt fee. Cached-token count is unavailable; cached input rate equals normal input, so unknown cache does not change this hypothetical price. The rate schedule is explicitly illustrative, not a real vendor quote or bill.

| New CLI check | Actual outcome |
|---|---|
| Per-attempt reconciliation | 7/7 exact, $0.001680, exit 0 |
| Retry accounting | 3 retries, $0.000672 estimated retry subtotal; error subtotal $0.001456 (retry and error overlap, never sum them) |
| Equal and opposite alterations of one microdollar | Aggregate total unchanged, both rows detected, exit 1 |
| Omit one reference | One MISSING_REFERENCE, exit 1 |

This is an actual local runtime response-log validation and independent price arithmetic, with deliberately corrupted reference controls; it is not actual provider billing, cache-discount validation on observed cached token counts, production throughput, model correctness, or invoice authentication. Unknown cache interval and exact 18-decimal boundary checks are tested separately in unit tests. All model outputs are omitted from the cost ledger.

## Reproduction

Download and verify the pinned model and engine using the [AgentBoss local validation instructions](https://github.com/Saldwais/AgentBoss/blob/main/validation/local-model.md) in a new folder. Start a local CPU server in a terminal, binding only to loopback, and stop it after the test:

```sh
llama-server -m model.gguf --host 127.0.0.1 --port 18144 --jinja -ngl 0 -t 1 -tb 1 -c 1024 -np 1 --no-webui
```

In a separate terminal in this repository (fresh output directory):

```sh
python validation/run_local_reconciliation.py /tmp/costlens-fresh-output --port 18144
python -m unittest discover -s tests -v
```

Actual token counts and response validity can vary on other engine builds; the independent reconciliation regenerates reference amounts from actual usage each run and does not hard-code expected model answers or counts. The original historical GPT-4 report remains separate. No model weights, user logs, prompts from external trajectories or financial account records are redistributed here.
