# adaptive-llm-router

Adaptive multi-model serving and cost optimization for LLM workloads.

The router chooses a model from a registry using task requirements, live latency,
error rate, and cost. It falls back across models on timeout, rate limit, provider
error, or invalid output, and records per-model telemetry for cost and latency
reporting.

## Features

- Model registry with per-model cost, latency, quality, capabilities, and context limit
- Task-aware routing: quality tier, cost ceiling, latency SLO, required capabilities, JSON output
- Four policies: `cost_first`, `latency_first`, `quality_first`, `balanced`
- Live telemetry feedback into routing scores
- Automatic fallback on timeout, rate limit, provider error, or invalid output
- Canary analysis with promote / hold / rollback decisions
- SQLite request log with per-model and aggregate cost/latency reports
- FastAPI service, OpenAI-compatible provider, and deterministic mock provider
- Browser dashboard for routing, model registry, telemetry, canary status, and recent attempts
- Docker / Docker Compose deployment

## Architecture

```text
POST /v1/route
  -> TaskRequirements
  -> eligibility filter
       capabilities · context · max cost · latency SLO
  -> policy score
       quality · cost · latency · reliability
  -> optional canary split
  -> provider call
       success -> validate -> telemetry -> response
       timeout / rate limit / invalid output / provider error
         -> next candidate
  -> all failed -> structured 502
```

## Quickstart

```bash
python3 -m venv .venv
.venv/bin/pip install -e ".[dev]"
.venv/bin/uvicorn adaptive_router.api:app --reload --port 8000
```

Open the dashboard at `http://127.0.0.1:8000/` or the API docs at
`http://127.0.0.1:8000/docs`.

The dashboard lets you submit a routing request with task constraints, inspect the
attempt timeline, and watch per-model telemetry, canary status, and recent attempts
update from the live API. If `ROUTER_API_KEY` is set, enter it in the dashboard's
API key field.

Example:

```bash
curl -s http://127.0.0.1:8000/v1/route \
  -H 'content-type: application/json' \
  -d '{
    "prompt": "Summarize this incident report.",
    "task": {
      "quality": "medium",
      "max_cost_usd": 0.002,
      "latency_slo_ms": 800,
      "max_output_tokens": 256
    }
  }'
```

The default registry uses the deterministic mock provider. Set
`OPENAI_API_KEY` and `OPENAI_BASE_URL` to register the OpenAI-compatible provider
for real calls.

## API

| Method | Path | Purpose |
| --- | --- | --- |
| `GET` | `/` / `/dashboard` | Browser dashboard |
| `GET` | `/healthz` | Liveness |
| `GET` | `/v1/models` | Registry |
| `POST` | `/v1/route` | Route, call, validate, fall back |
| `GET` | `/v1/metrics` | Per-model telemetry |
| `GET` | `/v1/report` | Aggregate cost/latency report |
| `GET` | `/v1/canary` | Canary promote/hold/rollback analysis |
| `GET` | `/v1/requests` | Recent attempts |

## Routing policies

| Policy | Emphasis |
| --- | --- |
| `cost_first` | Lowest estimated cost, with quality and latency guards |
| `latency_first` | Lowest effective p95 latency |
| `quality_first` | Highest model quality score |
| `balanced` | Weighted blend of quality, cost, latency, reliability |

Live telemetry raises the effective latency and lowers the reliability score when a
model has recent failures. A canary split can temporarily put the candidate ahead of
the baseline without changing the model registry.

## Fallback behavior

A fallback is attempted for:

- provider timeout
- HTTP 429 / rate limit
- provider error
- empty or invalid JSON output when JSON is required

Every attempt is written to SQLite with model, success flag, latency, cost, error
type, fallback index, and canary flag. A request succeeds only when one candidate
returns valid output.

## Benchmark

`benchmarks/evaluate.py` runs an 80-request synthetic workload with periodic
provider failures. Baselines call one model with no fallback. Adaptive policies use
the full candidate list.

| Policy | Request success | Total cost | Avg ms | P95 ms |
| --- | ---: | ---: | ---: | ---: |
| baseline:local-small | 86.25% | $0.0000 | 180.0 | 180.0 |
| baseline:hosted-fast | 80.00% | $0.0008 | 320.0 | 320.0 |
| baseline:hosted-strong | 100.00% | $0.0080 | 900.0 | 900.0 |
| baseline:canary-fast | 91.25% | $0.0015 | 420.0 | 420.0 |
| cost_first | 97.50% | $0.0004 | 233.1 | 420.0 |
| latency_first | 97.50% | $0.0004 | 233.1 | 420.0 |
| quality_first | 98.75% | $0.0017 | 414.4 | 468.0 |
| balanced | 97.50% | $0.0004 | 233.1 | 420.0 |

The headline trade-off: `cost_first` reaches 97.5% request success for $0.0004,
versus 100% for the always-strong baseline at $0.0080.

Run it with:

```bash
.venv/bin/python benchmarks/evaluate.py
```

## Docker

```bash
docker compose up --build
```

The service listens on `http://127.0.0.1:8000` and persists telemetry in the
`router-data` volume.

## Tests

```bash
.venv/bin/pytest -q
```

Current suite: 26 tests covering routing policies, eligibility constraints,
fallback paths, telemetry, canary decisions, and API behavior.

## Project layout

```text
config/models.json              model registry + canary settings
src/adaptive_router/
  api.py                        FastAPI app and endpoints
  canary.py                     canary comparison
  config.py                     registry/config models
  errors.py                     typed failure classes
  models.py                     domain models
  output.py                     output validation
  providers/                    mock + OpenAI-compatible providers
  router.py                     eligibility and policy scoring
  service.py                    fallback orchestration
  static/                       browser dashboard (HTML/CSS/JS)
  telemetry.py                  SQLite request log and summaries
tests/                          pytest suite
benchmarks/evaluate.py          routing vs baseline benchmark
```

## Security controls

- Optional API key: set `ROUTER_API_KEY` and send `X-API-Key` for `/v1/*`.
  The dashboard has a key field, and Docker Compose binds to loopback by default.
- Request bounds: prompt length, output tokens, capability list size, cost/SLO
  values, and model-registry numeric fields are validated.
- Abuse guards: `/v1/*` is rate-limited per client (120/min by default), oversized
  request bodies are rejected, and a server-side per-request cost cap applies even
  when the caller asks for a higher ceiling.
- Provider boundaries: `OPENAI_BASE_URL` must be an absolute HTTP(S) URL without
  embedded credentials, redirects are disabled, responses are size-capped, and
  upstream error bodies are not echoed to clients.
- Telemetry is bounded: `/v1/metrics` and `/v1/report` accept a `window_seconds`
  query (default 24h, max 30d), recent rows are capped, and the SQLite log retains
  the newest 100,000 rows by default.
- Security headers (`nosniff`, `DENY` framing, no-referrer, permissions policy,
  and a strict CSP on the dashboard) are applied by the API.
- `pip-audit` reports no known dependency vulnerabilities.

## Limitations

- The mock provider models latency and failures deterministically; it does not measure real model quality.
- Cost estimates assume the configured per-token prices and reported usage.
- Telemetry is request-local SQLite; a production deployment would use a shared metrics backend.
- Canary analysis uses simple threshold deltas, not a statistical significance test.
