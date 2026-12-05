from pathlib import Path

import pandas as pd
import pytest

from predictorio.loaders import read_events_csv, read_portfolio_csv, read_prices_csv

ROOT = Path(__file__).resolve().parents[1]


def test_read_example_event_contract():
    events = read_events_csv(ROOT / "data/events.example.csv")
    assert len(events) == 1
    assert events[0].affected_tickers == ["GOOGL", "META", "MSFT"]
    assert events[0].source_kind == "synthetic_fixture"
    assert events[0].source_url.startswith("fixture://")


def test_read_example_portfolio():
    positions = read_portfolio_csv(ROOT / "data/portfolio.example.csv")
    assert sum(position.weight for position in positions) == pytest.approx(1.0)


def test_prices_reader_rejects_nonpositive_values(tmp_path):
    path = tmp_path / "prices.csv"
    pd.DataFrame([{"date": "2024-01-02", "ticker": "META", "adj_close": 0}]).to_csv(path, index=False)
    with pytest.raises(ValueError, match="strictly positive"):
        read_prices_csv(path)


def test_event_loader_rejects_naive_timestamp(tmp_path):
    path = tmp_path / "events.csv"
    frame = pd.read_csv(ROOT / "data/events.example.csv")
    frame.loc[0, "first_public_at"] = "2024-11-14T08:25:00"
    frame.to_csv(path, index=False)
    with pytest.raises(ValueError, match="timezone offset"):
        read_events_csv(path)


def test_event_loader_rejects_placeholder_evidence_without_fixture_kind(tmp_path):
    path = tmp_path / "events.csv"
    frame = pd.read_csv(ROOT / "data/events.example.csv")
    frame.loc[0, "source_kind"] = "sec_filing"
    frame.to_csv(path, index=False)
    with pytest.raises(ValueError, match="placeholder source evidence"):
        read_events_csv(path)
