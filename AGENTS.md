# TadaAsk

TadaAsk is a self-hosted knowledge base that answers questions with citations through an embeddable website widget.

## Development and testing

Run commands from the directory indicated below.

| Task | Backend (`backend/`) | Frontend (`frontend/`) |
| --- | --- | --- |
| Install | `uv sync --group dev` | `pnpm install` |
| Develop | `uv run uvicorn app.main:app --reload` | `pnpm dev` (console) or `pnpm dev:widget` (widget) |
| Test | `uv run pytest -m "not live"` | `pnpm test:run` |

- Run tests relevant to the change. Use isolated data and mock providers by default.
- After Python changes, run `uv run ruff format` on the changed Python files only, then `uv run ruff check app tests`.
- Use `pnpm typecheck` for frontend type checks. `pnpm build` includes type checking and builds both the console and widget.
- When the API contract changes, run `pnpm update-api` in `frontend/` against the updated local API on port 8000.

## Safety and Git

- Live tests (`uv run pytest --run-live -m live`), real provider calls and paid services require explicit opt-in.
- Never hardcode, log or commit secrets. Get explicit approval before deploying, changing production data or credentials, or performing destructive storage operations.
- Preserve unrelated worktree changes. Commit only when explicitly requested. Follow Conventional Commits with an English type and optional scope.
