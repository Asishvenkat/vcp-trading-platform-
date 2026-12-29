# Development guide

PivotFlow is a single-operator Indian equity trading lab. Keep it paper only.
Never add a network order route, send a trade to a broker, store credentials in Git, or deploy from this branch. Keep simulated quotes, fills and results visibly labelled.

- Work from the repository root. Use Python 3.12+ and Node 22.12+.
- Backend modules live under `backend/app`. Run `cd backend && .venv/bin/python -m pytest` and `.venv/bin/ruff check .`.
- Frontend is in `frontend/src`. Run `cd frontend && npm run lint && npm run build && npm test && npm run e2e`.
- Use percentage points, rupees, whole shares and Asia/Kolkata sessions. Only expose candles as of the replay clock. Keep indicators and execution deterministic, with no provider dependencies.
- Create a migration for persisted schema changes. Use separate temporary databases in tests. Never alter a user's trading history while testing.
- Keep progress and verification evidence current. Commit coherent changes on a feature branch. Stage only the paths you own when collaborating.
