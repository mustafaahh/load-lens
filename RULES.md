# Rules

- Project: Load Lens. Stack: Python 3.12, FastAPI, SQLAlchemy with SQLite, WebSockets, React + Vite + TypeScript + Tailwind + Recharts, Docker Compose, HAProxy.
- The engine (engine\loadlens) must never import FastAPI, SQLAlchemy, or any web or database code.
- Every number shown to the user must be computed by the engine or measured from real containers. Never hardcode or fake statistics.
- Use a seeded random.Random(seed) instance for all randomness. Never use the global random module.
- Use type hints and dataclasses. Keep functions small.
- Every module gets pytest tests. Run the tests after every task and report the result.
- Algorithm ids are exactly: round_robin, weighted_round_robin, least_connections, random.
- JSON field names use snake_case.
- Do not add features that are not in the current prompt.
- After every task, append one line to PROGRESS.md saying what was completed.
