# AGENTS.md

Conventions for AI coding agents working on TraceGate.

## Layout

- `backend/tracegate/engine/` — deterministic gate core (requirements parser, diff parser, symbol index, sandbox, matrix scoring, probes, layered gate, pipeline). Must stay free of network calls and FastAPI imports.
- `backend/tracegate/engine/llm.py` — the only module that talks to a model. Models may only rank candidates (`align`) and draft probe tests (`write_probe`).
- `backend/tracegate/` (root files) — config, db models, auth, GitHub helpers, service orchestration, FastAPI app, worker, CLI, evaluation harness, demo.
- `backend/tests/` — pytest suite. `test_engine.py` covers the gate core; `test_api.py` covers HTTP, auth, webhook, worker and tenant isolation.
- `frontend/` — Next.js App Router + TypeScript + Tailwind UI. `tests/` = Vitest + Testing Library, `e2e/` = Playwright smoke.
- `docs/` — requirement format contract, architecture, evaluation report.

## Invariants

- A model output alone must never block a gate. Blocking findings are L0 (syntax/secret/suite) or L1 (probe diff / unimplemented requirement).
- `no_evidence` and `probe_error` probe verdicts are discarded, never treated as failures.
- L2 findings are warnings only.
- Every resource query is scoped by `org_id`; cross-tenant access returns 404.
- Tests must never call paid APIs or the network. Use `ScriptedModel` and `SubprocessSandbox`.
- Keep the `subprocess` sandbox for local/test only; Docker sandbox flags must stay restrictive.

## Commands

Backend (from `backend/`):

```bash
./.venv/Scripts/python.exe -m pytest -q          # Windows
ruff check tracegate tests
python -m tracegate.cli demo --workdir .tracegate-demo
python -m tracegate.cli eval --output eval-report.json   # full run ~6 min on Windows, zero cost
python -m tracegate.cli serve --port 8000
python -m tracegate.cli worker --once
```

Frontend (from `frontend/`):

```bash
npm test
npm run typecheck
npm run build
E2E_REPO_PATH=<local git repo> npx playwright test
```
