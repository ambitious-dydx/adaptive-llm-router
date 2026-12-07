# adaptive-llm-router

Adaptive multi-model serving and cost optimization for LLM workloads.

The router chooses a model from a registry using task requirements, live latency,
error rate, and cost. It falls back across models on timeout, rate limit, provider
error, or invalid output, and records per-model telemetry for cost and latency
reporting.

## Architecture

```text
request
  -> task requirements (quality, cost ceiling, latency SLO, capabilities, JSON)
  -> eligibility filter (capabilities, context, cost, latency)
  -> policy score (quality / cost / latency / live telemetry)
  -> optional canary split
  -> provider call
       success -> telemetry -> response
       timeout / rate limit / invalid output / provider error
         -> next candidate -> ...
  -> all failed -> structured error
```

## Stack

- Python 3.11+
- FastAPI
- SQLite telemetry
- Docker / Docker Compose
- OpenAI-compatible HTTP provider plus a deterministic mock provider

## Status

Initial scaffold. See `config/models.json` for the model registry format.
