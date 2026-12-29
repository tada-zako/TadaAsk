# TadaAsk

TadaAsk is a self-hosted knowledge base that answers questions with citations through an embeddable website widget.

## Development and testing

Run commands from the directory indicated below.

| Task    | Backend (`backend/`)                   | Frontend (`frontend/`)                             |
| ------- | -------------------------------------- | -------------------------------------------------- |
| Install | `uv sync --group dev`                  | `pnpm install`                                     |
| Develop | `uv run uvicorn app.main:app --reload` | `pnpm dev` (console) or `pnpm dev:widget` (widget) |
| Test    | `uv run pytest -m "not live"`          | `pnpm test:run`                                    |

- Run tests relevant to the change. Use isolated data and mock providers by default.
- After Python changes, run `uv run ruff format` on the changed Python files only, then `uv run ruff check app tests`.
- Use `pnpm typecheck` for frontend type checks. `pnpm build` includes type checking and builds both the console and widget.
- When the API contract changes, run `pnpm update-api` in `frontend/` against the updated local API on port 8000.

## Rules for preventing regressions

Record verified constraints here when the same mistake could recur across project phases. Examples include version-specific library behavior, transaction boundaries, and concurrency rules. State what to avoid and what to use instead. Keep investigation details in `PLAN.md` or `PROGRESS.md`.

### Async sessions in SQLAlchemy 2.0.49

- Never open a write session with `async with session_factory.begin() as session:`, even when the factory is aliased.
- Open the session first and nest the transaction inside it using `async with self.session_factory() as session, session.begin():`.
- For read-only access, use `async with self.session_factory() as session:`. Leave borrowed sessions and transactions under the caller's control.
- Keep worker waits, parsing, embedding, and external storage I/O outside transactions.

### Cancellation of threaded storage operations

- Cancelling an await on `asyncio.to_thread` does not stop a running worker. Use `wait_for_storage` for vector operations that must finish before cleanup or shutdown.
- For parallel queries, cancel queued tasks and wait for all active operations before propagating cancellation or a sibling failure. Preserve source order when collecting results.

## Safety and Git

- Live tests (`uv run pytest --run-live -m live`), real provider calls and paid services require explicit opt-in.
- Never hardcode, log or commit secrets. Get explicit approval before deploying, changing production data or credentials, or performing destructive storage operations.
- Preserve unrelated worktree changes. Follow Conventional Commits with an English type and optional scope.
- Do not push directly to `main`. Create a new branch for each feature or change (if not already on one).
- Name branches with a type prefix such as `feat/<slug>`, `fix/<slug>`, `refactor/<slug>`, or `docs/<slug>`.
