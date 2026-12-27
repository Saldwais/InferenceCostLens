# Case study: SQLite runtime capability audit with real local-model requests

Executed 2026-12-27 UTC. This applies InferenceCostLens to an independent software project's real runtime, not a fabricated billing trace. A documentation/configuration assistant extracts five capability facts for the actual [SQLite](https://sqlite.org/) build used by Python 3.12.16. Ground truth comes from direct SQL queries (`sqlite_version()` and [PRAGMA compile_options](https://www.sqlite.org/pragma.html#pragma_compile_options)); no production database or private data was accessed. SQLite 3.55.0 source ID: `2026-12-07 14:18:39 c63252be05c68d554991a6c822b67595ea358916c16f2c27d1c611000e56a985`.

CostLens revision tested: [9f6a339d8334771f5c9dc3f1ec932a3218fca00b](https://github.com/Saldwais/InferenceCostLens/tree/9f6a339d8334771f5c9dc3f1ec932a3218fca00b), source SHA256 `208c0740d82b680c9447f679a7253413ae1e4c70221ed0c4bb2be500109ca746`. Model [Qwen2.5-0.5B-Instruct-GGUF](https://huggingface.co/Qwen/Qwen2.5-0.5B-Instruct-GGUF/tree/9217f5db79a29953eb74d5343926648285ec7e67) Q4_K_M SHA256 `74a4da8c9fdbcd15bd1f6d01d621410d31c6fc00986f5eb687824e7b93d7a9db`, CPU-only llama.cpp [b6000](https://github.com/ggml-org/llama.cpp/releases/tag/b6000), build 4762ad73. Model was already cached.

## Actual results

The host required an exact single-value response (trimmed, case-insensitive). It allowed one retry after failed output validation, adding a stricter formatting instruction. The first five outputs all failed, and all five retries succeeded. These are actual inference calls; the application errors include formatting errors as well as a false FTS5 answer and incomplete max-column response. No transport failures or paid provider calls occurred.

| Request / expected | Attempt | Input | Output | Status | Independent estimate USD |
|---|---:|---:|---:|---|---:|
| version / 3.55.0 | 0 | 47 | 16 | error | 0.000290 |
| version / 3.55.0 | 1 | 58 | 7 | success | 0.000258 |
| page-size / 4096 | 0 | 55 | 15 | error | 0.000300 |
| page-size / 4096 | 1 | 66 | 5 | success | 0.000262 |
| max-column / 2000 | 0 | 53 | 16 | error | 0.000302 |
| max-column / 2000 | 1 | 64 | 5 | success | 0.000258 |
| fts5 / YES | 0 | 71 | 3 | error | 0.000260 |
| fts5 / YES | 1 | 82 | 2 | success | 0.000276 |
| rtree / YES | 0 | 50 | 3 | error | 0.000218 |
| rtree / YES | 1 | 61 | 2 | success | 0.000234 |
| **Total** | **10** | **607** | **74** | **5 accepted / 5 rejected** | **0.002658** |

The prices are explicitly hypothetical ($2 per million input tokens, $6 per million output tokens, $0.0001 per attempt), not model pricing or a real bill. Independent estimate in integer microdollars = 2 × input + 6 × output + 100. Cached-token counts weren't reported, so cache count is unknown; the cached rate equals the input rate. Every token count came from the actual runtime response's usage field, and prompt+completion=total was asserted.

- CLI `--reconcile exact.json`: CONSISTENT, 10/10 exact, total $0.002658, exit 0.
- 5 retries, hypothetical retry subtotal $0.001288 (48.46%); rejected attempts subtotal $0.001370 (51.54%).
- Deliberately omitted one reference: MISMATCH, 9/10, MISSING_REFERENCE for rtree attempt 1, exit 1.
- Total observed local request wall time 9.8352 seconds (includes local transport; not a throughput benchmark).

CostLens distinguishes the cost of failed application responses from retry overhead and finds missing ledger entries. It doesn't authenticate invoices, measure electricity or identify unobserved calls. This small extraction task does not establish production model quality or vendor savings. No affiliation with SQLite is implied.

## Reproduce the workload

Start the pinned runtime (see [local model validation](../local-model-reconciliation.md)) on localhost:

```sh
llama-server -m model.gguf --host 127.0.0.1 --port 18236 --jinja -ngl 0 -t 1 -tb 1 -c 1024 -np 1 --no-webui
```

Run the following Python snippet from the CostLens repository root. It generates local files in a new temporary directory, never sends prompts to external providers, and calculates the independent reference separately. Token counts may vary with model/runtime/build. The SQL queries derive the expected values without relying on model knowledge.

```python
import json, tempfile, sqlite3, urllib.request, subprocess, sys
from decimal import Decimal
from pathlib import Path
db = sqlite3.connect(':memory:')
v = db.execute('SELECT sqlite_version()').fetchone()[0]
opts = [r[0] for r in db.execute('PRAGMA compile_options')]
limits = dict(o.split('=', 1) for o in opts if '=' in o)
cases = [
    ('version', f'SQLite runtime reports version {v}. Return the version string only.', v),
    ('page-size', f'SQLite PRAGMA compile_options gives DEFAULT_PAGE_SIZE={limits["DEFAULT_PAGE_SIZE"]}. Return the default page size in bytes as digits only.', limits['DEFAULT_PAGE_SIZE']),
    ('max-column', f'SQLite PRAGMA compile_options gives MAX_COLUMN={limits["MAX_COLUMN"]}. Return the maximum number of columns as digits only.', limits['MAX_COLUMN']),
    ('fts5', f'SQLite PRAGMA compile_options includes {", ".join(o for o in opts if o.startswith("ENABLE_FTS"))}. Is FTS5 enabled? Return YES or NO only.', 'YES' if 'ENABLE_FTS5' in opts else 'NO'),
    ('rtree', f'SQLite PRAGMA compile_options includes {", ".join(o for o in opts if o.startswith("ENABLE_R"))}. Is RTree enabled? Return YES or NO only.', 'YES' if 'ENABLE_RTREE' in opts else 'NO'),
]
rows, ref = [], []
for rid, prompt, expected in cases:
    for attempt in range(2):
        p = prompt if attempt == 0 else prompt + ' Do not include prose or formatting; one plain value.'
        data = {'model':'local-model', 'messages':[{'role':'user','content':p}], 'temperature':0, 'max_tokens':16, 'seed':13}
        req = urllib.request.Request('http://127.0.0.1:18236/v1/chat/completions', json.dumps(data).encode(), {'Content-Type':'application/json'})
        with urllib.request.urlopen(req, timeout=45) as response:
            r = json.load(response)
        i, o = r['usage']['prompt_tokens'], r['usage']['completion_tokens']
        assert i + o == r['usage']['total_tokens']
        ok = r['choices'][0]['message']['content'].strip().upper() == expected.upper()
        rows.append(dict(request_id=rid, attempt=attempt, model='local-qwen', input_tokens=i, output_tokens=o, cached_input_tokens=None, status='success' if ok else 'error'))
        ref.append(dict(request_id=rid, attempt=attempt, usd=f'{Decimal(2*i+6*o+100)/Decimal(1000000):.6f}'))
        if ok: break
d = Path(tempfile.mkdtemp(prefix='costlens-sqlite-'))
(d/'usage.jsonl').write_text(''.join(json.dumps(r)+'\n' for r in rows))
(d/'prices.json').write_text(json.dumps({'currency':'USD','models':{'local-qwen':{'input':'2','cached_input':'2','output':'6','per_call':'0.0001'}}}))
for name, refs in [('exact', ref), ('missing', ref[:-1])]:
    f = d/(name+'.json')
    f.write_text(json.dumps({'currency':'USD','kind':'independent_estimate','attempts':refs}))
    r = subprocess.run([sys.executable,'-m','inference_cost_lens',str(d/'usage.jsonl'),str(d/'prices.json'),'--reconcile',str(f)])
    assert r.returncode == (0 if name=='exact' else 1)
```
