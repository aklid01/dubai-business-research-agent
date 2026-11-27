# Dubai Business Setup Research Copilot

Research copilot for setting up a business in Dubai. It finds official UAE sources, extracts evidence, checks citation coverage, and writes a cited PDF report. It runs fully offline in fake mode or against Azure OpenAI.

## Quick start

```bash
python -m pip install -r requirements.txt
python -m playwright install chromium
python run_demo.py
```

The run prints a live event log and writes `artifacts/<session-id>/report.pdf`.

To serve the UI and API:

```bash
python -m uvicorn app.main:app --reload
```

Open http://127.0.0.1:8000.

## Configuration

Copy `.env.example` to `.env`. With no Azure key, the app runs offline in fake mode. Add `AZURE_OPENAI_ENDPOINT` and `AZURE_OPENAI_API_KEY`, then set `FAKE_MODE=0` to use the real model.

| Variable                                        | Purpose                                     |
| ----------------------------------------------- | ------------------------------------------- |
| `AZURE_OPENAI_ENDPOINT`, `AZURE_OPENAI_API_KEY` | Model credentials                           |
| `AZURE_OPENAI_DEPLOYMENT`                       | Model name, default `gpt-4o-mini`           |
| `TAVILY_API_KEY`                                | Optional live search provider               |
| `FAKE_MODE`                                     | `1` for offline, `0` with valid credentials |
| `DB_PATH`                                       | SQLite file, default `./research.db`        |
| `ARTIFACTS_DIR`                                 | Output folder, default `artifacts`          |

## Commands

| Command                              | What it does                                          |
| ------------------------------------ | ----------------------------------------------------- |
| `python run_demo.py`                 | Full pipeline with fake discovery                     |
| `python run_demo.py --demo-controls` | Injects pause, resume, instruction and block controls |
| `python run_demo.py --fresh`         | Deletes `research.db` before running                  |
| `python run_demo.py --module w2`     | Runs one stream demo: `w2`, `w3`, `w4` or `w5`        |
| `python -m pytest -q`                | Runs the test suite                                   |

## Development

```bash
python -m pip install -r requirements-dev.txt
npm ci
```

| Command                   | What it does                            |
| ------------------------- | --------------------------------------- |
| `python -m ruff check .`  | Lint Python                             |
| `python -m ruff format .` | Format Python                           |
| `npm run format`          | Format JS, CSS, JSON, Markdown and YAML |
| `npm run format:check`    | Check formatting without writing        |

CI runs lint, both format checks and tests on Python 3.12 and 3.13 for every push and pull request. A separate workflow scans commits for secrets. Jinja templates under `app/ui/templates/` are outside Prettier because it has no Jinja plugin.

## Layout

- `app/` FastAPI app, orchestrator, stages, discovery, retrieval, export and evaluation
- `tests/` test suites grouped by workstream
- `canned_cache/` saved official pages for offline runs and tests
- `artifacts/` generated reports and logs, not committed
- `.github/workflows/` CI and secret scanning
