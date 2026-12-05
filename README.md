# Predictorio Event Risk

Private repository for the Predictorio hackathon project.

The repository is currently being prepared for development.

## Current status

- GitHub repository initialized
- Local Git workflow configured
- Deterministic event-study MVP implemented (see `README_MVP.md`)
- Synthetic fixtures and example CSV schemas added; no real market dataset yet
- MVP remains exploratory and inconclusive

## Development Workflow

- Development work is performed in separate Git branches.
- Changes are reviewed before merging.
- Pull Requests are used to merge changes into main.

## MVP: first vertical slice

The repository now includes a deterministic event-study MVP: sourced event records are mapped to eligible XNYS sessions, a market model is estimated, and abnormal returns/CARs are summarized for tickers and a sample portfolio. See [README_MVP.md](README_MVP.md) for the full specification, input contracts and limitations, and [PROJECT_SCOPE.md](PROJECT_SCOPE.md) for the scope lock.

The MVP is a retrospective pooled event study, not a historical decision simulation. Demo data are synthetic fixtures, not real announcements or market data, and all verdicts remain `inconclusive`.

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -e '.[dev]'
pytest
python -m predictorio.demo
python -m predictorio.cli --help
```
