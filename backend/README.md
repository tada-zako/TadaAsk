# TadaAsk Backend

See the [project README](../README.md) for setup and deployment. With the API running, use `/docs` for interactive examples and `/openapi.json` for the schema.

## Logging

Set `LOG_LEVEL` to control verbosity and `LOG_FORMAT` to `console` or `json`. File logging is off by default. Set `LOG_FILE_ENABLED=true` to also write to `LOG_FILE_PATH` (default `./data/logs/tadaask.log`).

## Tests

Run from `backend/`. Append a test path to target a specific suite.

```bash
uv sync --group dev
uv run pytest -m "not live"
uv run pytest -m "not live" --cov=app --cov-report=term-missing
```

Run `uv run pytest --run-live -m live` only with explicit approval. These tests can use real credentials and incur charges.
